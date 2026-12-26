"""MaxRects 2D build-plate bin packer with keep-out exclusion zones, color sorting, and plate centering."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .filament_matcher import match_filaments
from .ldraw_manager import ldraw_manager


def _rects_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    eps: float = 1e-6,
) -> bool:
    return not (
        a[2] <= b[0] + eps
        or a[0] >= b[2] - eps
        or a[3] <= b[1] + eps
        or a[1] >= b[3] - eps
    )


def _subtract_rect(
    free: tuple[float, float, float, float],
    used: tuple[float, float, float, float],
) -> list[tuple[float, float, float, float]]:
    if not _rects_overlap(free, used):
        return [free]
    fx0, fy0, fx1, fy1 = free
    ux0, uy0, ux1, uy1 = used
    out: list[tuple[float, float, float, float]] = []
    if ux0 > fx0 + 1e-4:
        out.append((fx0, fy0, ux0, fy1))
    if ux1 < fx1 - 1e-4:
        out.append((ux1, fy0, fx1, fy1))
    if uy0 > fy0 + 1e-4:
        out.append((fx0, fy0, fx1, uy0))
    if uy1 < fy1 - 1e-4:
        out.append((fx0, uy1, fx1, fy1))
    return out


def _prune_contained(rects: list[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
    if len(rects) <= 1:
        return rects
    keep: list[tuple[float, float, float, float]] = []
    for i, a in enumerate(rects):
        contained = False
        for j, b in enumerate(rects):
            if i == j:
                continue
            if (
                a[0] >= b[0] - 1e-5
                and a[1] >= b[1] - 1e-5
                and a[2] <= b[2] + 1e-5
                and a[3] <= b[3] + 1e-5
            ):
                contained = True
                break
        if not contained:
            keep.append(a)
    return keep


class MaxRectsPlate:
    """Packs rectangular footprints onto a single 3D-printer bed respecting keep-out zones."""

    def __init__(
        self,
        area: tuple[float, float, float, float],
        excludes: list[tuple[float, float, float, float]],
        margin: float,
        spacing: float,
    ) -> None:
        x0, y0, x1, y1 = area
        self.raw_area = area
        self.excludes = excludes
        self.margin = margin
        self.spacing = spacing
        self.usable = (x0 + margin, y0 + margin, x1 - margin, y1 - margin)
        self.free_rects: list[tuple[float, float, float, float]] = [self.usable]
        # Carve out printer keep-out rectangles (padded slightly by spacing/2)
        pad = max(0.5, spacing * 0.5)
        for ex in excludes:
            padded_ex = (ex[0] - pad, ex[1] - pad, ex[2] + pad, ex[3] + pad)
            self._split_free(padded_ex)
        self.placements: list[dict[str, Any]] = []

    def _split_free(self, rect: tuple[float, float, float, float]) -> None:
        next_free: list[tuple[float, float, float, float]] = []
        for fr in self.free_rects:
            next_free.extend(_subtract_rect(fr, rect))
        self.free_rects = _prune_contained(next_free)

    def try_place(self, item: dict[str, Any]) -> bool:
        w = float(item["width_mm"])
        d = float(item["depth_mm"])
        pad_w = w + self.spacing
        pad_d = d + self.spacing

        best_score: tuple[float, float] | None = None
        best_pos: tuple[float, float, float, float, bool] | None = None

        for fr in self.free_rects:
            fw = fr[2] - fr[0]
            fd = fr[3] - fr[1]
            # Unrotated
            if fw + 1e-4 >= pad_w and fd + 1e-4 >= pad_d:
                cand = (fr[0], fr[1], fr[0] + w, fr[1] + d)
                if not any(_rects_overlap(cand, ex) for ex in self.excludes):
                    short_s = min(fw - pad_w, fd - pad_d)
                    long_s = max(fw - pad_w, fd - pad_d)
                    score = (short_s, long_s)
                    if best_score is None or score < best_score:
                        best_score = score
                        best_pos = (cand[0], cand[1], w, d, False)
            # Rotated 90 deg
            if abs(w - d) > 0.1 and fw + 1e-4 >= pad_d and fd + 1e-4 >= pad_w:
                cand = (fr[0], fr[1], fr[0] + d, fr[1] + w)
                if not any(_rects_overlap(cand, ex) for ex in self.excludes):
                    short_s = min(fw - pad_d, fd - pad_w)
                    long_s = max(fw - pad_d, fd - pad_w)
                    score = (short_s, long_s)
                    if best_score is None or score < best_score:
                        best_score = score
                        best_pos = (cand[0], cand[1], d, w, True)

        if best_pos is None:
            return False

        px, py, pw, pd, rotated = best_pos
        used_padded = (px, py, px + pw + self.spacing, py + pd + self.spacing)
        self._split_free(used_padded)
        self.placements.append(
            {
                "part_id": item["part_id"],
                "name": item["name"],
                "color_code": item["color_code"],
                "color_name": item["color_name"],
                "color_hex": item["color_hex"],
                "x": px,
                "y": py,
                "width": pw,
                "depth": pd,
                "height": float(item["height_mm"]),
                "rotated": rotated,
                "weight_g": float(item["weight_g"]),
                "time_min": float(item["time_min"]),
                "supports_needed": bool(item.get("supports_needed", False)),
                "orientation_note": item.get("orientation_note", "Studs up, no supports"),
            }
        )
        return True

    def center_placements(self) -> None:
        """Shift all placed parts toward the bed center while staying strictly clear of excludes and bounds."""
        if not self.placements:
            return
        ux0, uy0, ux1, uy1 = self.usable
        gx0 = min(p["x"] for p in self.placements)
        gy0 = min(p["y"] for p in self.placements)
        gx1 = max(p["x"] + p["width"] for p in self.placements)
        gy1 = max(p["y"] + p["depth"] for p in self.placements)

        bed_cx = 0.5 * (ux0 + ux1)
        bed_cy = 0.5 * (uy0 + uy1)
        grp_cx = 0.5 * (gx0 + gx1)
        grp_cy = 0.5 * (gy0 + gy1)

        desired_dx = bed_cx - grp_cx
        desired_dy = bed_cy - grp_cy

        # Clamp to usable bed rectangle
        desired_dx = max(ux0 - gx0, min(ux1 - gx1, desired_dx))
        desired_dy = max(uy0 - gy0, min(uy1 - gy1, desired_dy))

        def is_safe(dx: float, dy: float) -> bool:
            for p in self.placements:
                r = (p["x"] + dx, p["y"] + dy, p["x"] + p["width"] + dx, p["y"] + p["depth"] + dy)
                if r[0] < ux0 - 1e-4 or r[1] < uy0 - 1e-4 or r[2] > ux1 + 1e-4 or r[3] > uy1 + 1e-4:
                    return False
                for ex in self.excludes:
                    if _rects_overlap(r, ex):
                        return False
            return True

        # Try full shift, then X-only/Y-only, then fractional backoff
        chosen = (0.0, 0.0)
        for frac in (1.0, 0.75, 0.5, 0.25):
            tdx, tdy = desired_dx * frac, desired_dy * frac
            if is_safe(tdx, tdy):
                chosen = (tdx, tdy)
                break
        if chosen == (0.0, 0.0):
            for frac in (1.0, 0.5):
                if is_safe(desired_dx * frac, 0.0):
                    chosen = (desired_dx * frac, 0.0)
                    break
                if is_safe(0.0, desired_dy * frac):
                    chosen = (0.0, desired_dy * frac)
                    break

        sdx, sdy = chosen
        for p in self.placements:
            p["x"] = round(p["x"] + sdx, 3)
            p["y"] = round(p["y"] + sdy, 3)
            p["cx"] = round(p["x"] + p["width"] * 0.5, 3)
            p["cy"] = round(p["y"] + p["depth"] * 0.5, 3)
            p["width"] = round(p["width"], 3)
            p["depth"] = round(p["depth"], 3)
            p["height"] = round(p["height"], 3)


def pack_build_plates(
    printer: dict[str, Any],
    part_instances: list[dict[str, Any]],
    sort_by_color: bool = True,
    spacing_mm: float = 2.5,
    margin_mm: float = 4.0,
    filaments: list[dict[str, Any]] | None = None,
    color_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Pack expanded part instances onto one or more build plates."""
    area_list = printer.get("area") or [0, 0, 256, 256]
    area = (float(area_list[0]), float(area_list[1]), float(area_list[2]), float(area_list[3]))
    excludes = [
        (float(e[0]), float(e[1]), float(e[2]), float(e[3]))
        for e in (printer.get("exclude") or [])
        if len(e) == 4
    ]

    # Collect unique project colors and match spools
    unique_colors_map: dict[int, dict[str, Any]] = {}
    for inst in part_instances:
        cc = int(inst["color_code"])
        if cc not in unique_colors_map:
            col = ldraw_manager.resolve_color(cc, source="ldraw")
            unique_colors_map[cc] = col
    spool_matches = {}
    if filaments is not None:
        matched_list = match_filaments(list(unique_colors_map.values()), filaments, color_overrides)
        spool_matches = {int(m["color_code"]): m for m in matched_list}

    groups: list[tuple[int | None, list[dict[str, Any]]]] = []
    if sort_by_color:
        by_color: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for inst in part_instances:
            by_color[int(inst["color_code"])].append(inst)
        # Largest color group first
        for cc, items in sorted(by_color.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            items_sorted = sorted(
                items,
                key=lambda x: (-max(x["width_mm"], x["depth_mm"]), -(x["width_mm"] * x["depth_mm"]), x["part_id"]),
            )
            groups.append((cc, items_sorted))
    else:
        items_sorted = sorted(
            part_instances,
            key=lambda x: (-max(x["width_mm"], x["depth_mm"]), -(x["width_mm"] * x["depth_mm"]), int(x["color_code"]), x["part_id"]),
        )
        groups.append((None, items_sorted))

    plates_out: list[dict[str, Any]] = []
    oversized: list[dict[str, Any]] = []

    for group_color, items in groups:
        active_plates: list[MaxRectsPlate] = []
        for item in items:
            placed = False
            for pl in active_plates:
                if pl.try_place(item):
                    placed = True
                    break
            if not placed:
                new_pl = MaxRectsPlate(area, excludes, margin=margin_mm, spacing=spacing_mm)
                if new_pl.try_place(item):
                    active_plates.append(new_pl)
                else:
                    oversized.append(
                        {
                            "part_id": item["part_id"],
                            "name": item["name"],
                            "width_mm": item["width_mm"],
                            "depth_mm": item["depth_mm"],
                            "reason": f"Part ({item['width_mm']:.1f} × {item['depth_mm']:.1f} mm) exceeds usable bed area",
                        }
                    )

        for pl in active_plates:
            pl.center_placements()
            plate_idx = len(plates_out) + 1
            colors_on_plate = sorted({int(p["color_code"]) for p in pl.placements})
            primary_color_code = group_color if group_color is not None else colors_on_plate[0]
            col_info = ldraw_manager.resolve_color(primary_color_code, source="ldraw")
            spool_match = spool_matches.get(primary_color_code)
            weight_g = round(sum(p["weight_g"] for p in pl.placements), 1)
            # Batch print efficiency: parallel layer transitions reduce per-part overhead slightly
            raw_time = sum(p["time_min"] for p in pl.placements)
            n = len(pl.placements)
            time_min = max(2, int(round(raw_time * (0.78 if n > 1 else 1.0) + 2.0)))

            plates_out.append(
                {
                    "plate_index": plate_idx,
                    "name": (
                        f"Plate {plate_idx} · {col_info['name']}"
                        if sort_by_color
                        else f"Plate {plate_idx} · Mixed ({len(colors_on_plate)} colors)"
                    ),
                    "color_code": primary_color_code,
                    "color_name": col_info["name"] if sort_by_color else "Mixed colors",
                    "color_hex": col_info["hex"] if sort_by_color else "#6C4BE8",
                    "colors_used": [
                        {
                            "code": cc,
                            "name": ldraw_manager.resolve_color(cc)["name"],
                            "hex": ldraw_manager.resolve_color(cc)["hex"],
                        }
                        for cc in colors_on_plate
                    ],
                    "matched_spool": spool_match,
                    "piece_count": len(pl.placements),
                    "weight_g": weight_g,
                    "time_min": time_min,
                    "supports_needed": any(p["supports_needed"] for p in pl.placements),
                    "placements": pl.placements,
                }
            )

    total_weight = round(sum(p["weight_g"] for p in plates_out), 1)
    total_time = int(sum(p["time_min"] for p in plates_out))
    total_pieces = int(sum(p["piece_count"] for p in plates_out))

    return {
        "printer": printer,
        "area": list(area),
        "exclude": [list(e) for e in excludes],
        "sort_by_color": sort_by_color,
        "spacing_mm": spacing_mm,
        "margin_mm": margin_mm,
        "plates": plates_out,
        "oversized": oversized,
        "summary": {
            "plate_count": len(plates_out),
            "piece_count": total_pieces,
            "unique_colors": len(unique_colors_map),
            "total_weight_g": total_weight,
            "total_time_min": total_time,
        },
        "filament_matches": list(spool_matches.values()),
    }
