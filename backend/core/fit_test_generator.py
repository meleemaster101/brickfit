"""Procedural watertight Fit Test calibration generator (Quick & Full 13-zone suites)."""

from __future__ import annotations

from typing import Any

import numpy as np

from .config import (
    DEFAULT_FIT_SETTINGS,
    FIT_BY_ZONE_ID,
    ZONE_AXLE,
    ZONE_AXLE_HOLE,
    ZONE_BALL,
    ZONE_BAR,
    ZONE_CLIP,
    ZONE_COLORS,
    ZONE_HINGE_FINGER,
    ZONE_INNER_WALL,
    ZONE_NEUTRAL,
    ZONE_OUTER_WALL,
    ZONE_PIN,
    ZONE_PIN_HOLE,
    ZONE_STUD,
    ZONE_UNDERSIDE_TUBE,
    format_zone_delta,
    normalize_fit_settings,
)


class _MeshBuilder:
    """Lightweight helper to append closed watertight primitives with zone IDs."""

    def __init__(self) -> None:
        self.verts: list[np.ndarray] = []
        self.faces: list[np.ndarray] = []
        self.zones: list[np.ndarray] = []
        self._v_offset = 0

    def add_box(
        self,
        x0: float,
        y0: float,
        z0: float,
        x1: float,
        y1: float,
        z1: float,
        zone_sides: int = ZONE_NEUTRAL,
        zone_caps: int = ZONE_NEUTRAL,
    ) -> None:
        v = np.array(
            [
                [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
            ],
            dtype=np.float64,
        )
        o = self._v_offset
        f = np.array(
            [
                # bottom (-Z)
                [o + 0, o + 2, o + 1], [o + 0, o + 3, o + 2],
                # top (+Z)
                [o + 4, o + 5, o + 6], [o + 4, o + 6, o + 7],
                # front (-Y)
                [o + 0, o + 1, o + 5], [o + 0, o + 5, o + 4],
                # right (+X)
                [o + 1, o + 2, o + 6], [o + 1, o + 6, o + 5],
                # back (+Y)
                [o + 2, o + 3, o + 7], [o + 2, o + 7, o + 6],
                # left (-X)
                [o + 3, o + 0, o + 4], [o + 3, o + 4, o + 7],
            ],
            dtype=np.int32,
        )
        z = np.array(
            [zone_caps, zone_caps, zone_caps, zone_caps] + [zone_sides] * 8,
            dtype=np.uint8,
        )
        self.verts.append(v)
        self.faces.append(f)
        self.zones.append(z)
        self._v_offset += 8

    def add_cylinder_z(
        self,
        cx: float,
        cy: float,
        z0: float,
        z1: float,
        radius: float,
        segments: int = 24,
        zone_side: int = ZONE_STUD,
        zone_caps: int = ZONE_NEUTRAL,
    ) -> None:
        angles = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)
        xs = cx + radius * np.cos(angles)
        ys = cy + radius * np.sin(angles)
        bot = np.column_stack([xs, ys, np.full(segments, z0)])
        top = np.column_stack([xs, ys, np.full(segments, z1)])
        cb = np.array([[cx, cy, z0]])
        ct = np.array([[cx, cy, z1]])
        v = np.vstack([bot, top, cb, ct])
        o = self._v_offset
        cb_i = o + 2 * segments
        ct_i = o + 2 * segments + 1
        fl = []
        zl = []
        for i in range(segments):
            j = (i + 1) % segments
            b0, b1 = o + i, o + j
            t0, t1 = o + segments + i, o + segments + j
            fl.append([b0, b1, t1]); zl.append(zone_side)
            fl.append([b0, t1, t0]); zl.append(zone_side)
            fl.append([cb_i, b1, b0]); zl.append(zone_caps)
            fl.append([ct_i, t0, t1]); zl.append(zone_caps)
        self.verts.append(v)
        self.faces.append(np.array(fl, dtype=np.int32))
        self.zones.append(np.array(zl, dtype=np.uint8))
        self._v_offset += len(v)

    def add_tube_z(
        self,
        cx: float,
        cy: float,
        z0: float,
        z1: float,
        r_out: float,
        r_in: float,
        segments: int = 24,
        zone_out: int = ZONE_UNDERSIDE_TUBE,
        zone_in: int = ZONE_UNDERSIDE_TUBE,
    ) -> None:
        angles = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)
        ca, sa = np.cos(angles), np.sin(angles)
        ob = np.column_stack([cx + r_out * ca, cy + r_out * sa, np.full(segments, z0)])
        ot = np.column_stack([cx + r_out * ca, cy + r_out * sa, np.full(segments, z1)])
        ib = np.column_stack([cx + r_in * ca, cy + r_in * sa, np.full(segments, z0)])
        it = np.column_stack([cx + r_in * ca, cy + r_in * sa, np.full(segments, z1)])
        v = np.vstack([ob, ot, ib, it])
        o = self._v_offset
        fl = []
        zl = []
        for i in range(segments):
            j = (i + 1) % segments
            ob0, ob1 = o + i, o + j
            ot0, ot1 = o + segments + i, o + segments + j
            ib0, ib1 = o + 2 * segments + i, o + 2 * segments + j
            it0, it1 = o + 3 * segments + i, o + 3 * segments + j
            # Outer wall
            fl.append([ob0, ob1, ot1]); zl.append(zone_out)
            fl.append([ob0, ot1, ot0]); zl.append(zone_out)
            # Inner wall (faces inward)
            fl.append([ib1, ib0, it0]); zl.append(zone_in)
            fl.append([ib1, it0, it1]); zl.append(zone_in)
            # Bottom ring (-Z)
            fl.append([ob1, ob0, ib0]); zl.append(ZONE_NEUTRAL)
            fl.append([ob1, ib0, ib1]); zl.append(ZONE_NEUTRAL)
            # Top ring (+Z)
            fl.append([ot0, ot1, it1]); zl.append(ZONE_NEUTRAL)
            fl.append([ot0, it1, it0]); zl.append(ZONE_NEUTRAL)
        self.verts.append(v)
        self.faces.append(np.array(fl, dtype=np.int32))
        self.zones.append(np.array(zl, dtype=np.uint8))
        self._v_offset += len(v)

    def add_sphere(
        self,
        cx: float,
        cy: float,
        cz: float,
        radius: float,
        rings: int = 12,
        segs: int = 20,
        zone_id: int = ZONE_BALL,
    ) -> None:
        pts = [[cx, cy, cz + radius]]
        for r in range(1, rings):
            phi = np.pi * r / rings
            sp, cp = np.sin(phi), np.cos(phi)
            for s in range(segs):
                theta = 2.0 * np.pi * s / segs
                pts.append([cx + radius * sp * np.cos(theta), cy + radius * sp * np.sin(theta), cz + radius * cp])
        pts.append([cx, cy, cz - radius])
        v = np.array(pts, dtype=np.float64)
        o = self._v_offset
        top_i = o
        bot_i = o + len(pts) - 1
        fl = []
        for s in range(segs):
            ns = (s + 1) % segs
            fl.append([top_i, o + 1 + s, o + 1 + ns])
        for r in range(rings - 2):
            r0 = o + 1 + r * segs
            r1 = o + 1 + (r + 1) * segs
            for s in range(segs):
                ns = (s + 1) % segs
                fl.append([r0 + s, r1 + s, r1 + ns])
                fl.append([r0 + s, r1 + ns, r0 + ns])
        last_r = o + 1 + (rings - 2) * segs
        for s in range(segs):
            ns = (s + 1) % segs
            fl.append([bot_i, last_r + ns, last_r + s])
        self.verts.append(v)
        self.faces.append(np.array(fl, dtype=np.int32))
        self.zones.append(np.full(len(fl), zone_id, dtype=np.uint8))
        self._v_offset += len(pts)

    def add_hollow_brick_2x2(
        self,
        cx: float,
        cy: float,
        stud_d: float,
        outer_wall_d: float,
        inner_wall_d: float,
        tube_d: float,
        pip_count: int,
        scale: float,
    ) -> None:
        """Add a watertight 2x2 stepped calibration brick with numbered pip markers (1..5)."""
        s = scale
        # Nominal 2x2 brick = 16x16x9.6 mm (walls 1.5mm thick)
        half_w = max(4.0, (8.0 + outer_wall_d)) * s
        h = 9.6 * s
        roof_t = 1.6 * s
        wall_t = max(0.8, (1.5 + outer_wall_d - inner_wall_d)) * s
        # 4 solid perimeter walls + top deck (manifold overlapping closed boxes)
        # Front wall
        self.add_box(cx - half_w, cy - half_w, 0.0, cx + half_w, cy - half_w + wall_t, h - roof_t, ZONE_OUTER_WALL, ZONE_NEUTRAL)
        # Back wall
        self.add_box(cx - half_w, cy + half_w - wall_t, 0.0, cx + half_w, cy + half_w, h - roof_t, ZONE_OUTER_WALL, ZONE_NEUTRAL)
        # Left wall
        self.add_box(cx - half_w, cy - half_w, 0.0, cx - half_w + wall_t, cy + half_w, h - roof_t, ZONE_OUTER_WALL, ZONE_NEUTRAL)
        # Right wall
        self.add_box(cx + half_w - wall_t, cy - half_w, 0.0, cx + half_w, cy + half_w, h - roof_t, ZONE_OUTER_WALL, ZONE_NEUTRAL)
        # Inner cavity lining accent (thin visible indicator ring at bottom)
        self.add_box(cx - half_w + wall_t, cy - half_w + wall_t, 0.0, cx - half_w + wall_t + 0.12 * s, cy + half_w - wall_t, h - roof_t, ZONE_INNER_WALL, ZONE_NEUTRAL)
        # Top deck
        self.add_box(cx - half_w, cy - half_w, h - roof_t, cx + half_w, cy + half_w, h, ZONE_OUTER_WALL, ZONE_NEUTRAL)
        # Underside center tube (nominal OD 6.51mm, ID 4.8mm)
        r_out = max(2.2, (6.51 + tube_d) * 0.5) * s
        r_in = max(1.2, (4.80 - tube_d * 0.25) * 0.5) * s
        if r_in >= r_out - 0.35 * s:
            r_in = r_out - 0.5 * s
        self.add_tube_z(cx, cy, 0.0, h - roof_t, r_out, r_in, segments=24, zone_out=ZONE_UNDERSIDE_TUBE, zone_in=ZONE_UNDERSIDE_TUBE)
        # 4 studs on top (nominal OD 4.8mm, height 1.8mm)
        stud_r = max(1.6, (4.80 + stud_d) * 0.5) * s
        stud_h = 1.8 * s
        pitch = 4.0 * s
        for sx in (-pitch, pitch):
            for sy in (-pitch, pitch):
                self.add_cylinder_z(cx + sx, cy + sy, h, h + stud_h, stud_r, segments=24, zone_side=ZONE_STUD, zone_caps=ZONE_NEUTRAL)
        # Embossed identification pips (1..5) along front face tab so user knows which sample clutched best
        tab_y0 = cy - half_w - 2.6 * s
        tab_y1 = cy - half_w
        self.add_box(cx - half_w, tab_y0, 0.0, cx + half_w, tab_y1, 1.8 * s, ZONE_NEUTRAL, ZONE_NEUTRAL)
        pip_span = 11.0 * s
        if pip_count == 1:
            xs = [cx]
        else:
            xs = np.linspace(cx - pip_span * 0.45, cx + pip_span * 0.45, pip_count).tolist()
        for px in xs:
            self.add_cylinder_z(px, 0.5 * (tab_y0 + tab_y1), 1.8 * s, 2.8 * s, 0.85 * s, segments=12, zone_side=ZONE_STUD, zone_caps=ZONE_NEUTRAL)

    def add_technic_strip(
        self,
        cx: float,
        cy: float,
        pin_hole_d: float,
        axle_hole_d: float,
        scale: float,
    ) -> None:
        """Add a 5-step Technic Pin/Axle hole calibration strip."""
        s = scale
        deltas = [-0.10, -0.05, 0.0, 0.05, 0.10]
        bar_w = 56.0 * s
        bar_d = 12.0 * s
        bar_h = 7.6 * s
        # Main carrier bar
        self.add_box(cx - bar_w * 0.5, cy - bar_d * 0.5, 0.0, cx + bar_w * 0.5, cy + bar_d * 0.5, bar_h, ZONE_OUTER_WALL, ZONE_NEUTRAL)
        xs = np.linspace(cx - 21.0 * s, cx + 21.0 * s, 5)
        for idx, (x, off) in enumerate(zip(xs, deltas), start=1):
            # Raised Pin Hole collar bushing
            r_in_pin = max(1.8, (4.80 + pin_hole_d + off) * 0.5) * s
            self.add_tube_z(x, cy - 2.6 * s, bar_h, bar_h + 2.2 * s, r_in_pin + 1.2 * s, r_in_pin, 20, ZONE_OUTER_WALL, ZONE_PIN_HOLE)
            # Raised Axle Hole collar
            r_in_ax = max(1.8, (4.80 + axle_hole_d + off) * 0.5) * s
            self.add_tube_z(x, cy + 2.8 * s, bar_h, bar_h + 2.2 * s, r_in_ax + 1.2 * s, r_in_ax, 8, ZONE_OUTER_WALL, ZONE_AXLE_HOLE)
            # Sample pip indicator on front rim
            self.add_box(x - 0.6 * s * idx * 0.35, cy - bar_d * 0.5 - 1.2 * s, 0.0, x + 0.6 * s * idx * 0.35, cy - bar_d * 0.5, 2.0 * s, ZONE_PIN_HOLE, ZONE_NEUTRAL)

    def add_joint_bar_sample(
        self,
        cx: float,
        cy: float,
        fit: dict[str, float],
        scale: float,
    ) -> None:
        """Add Bar, Clip, Pin, Axle, Ball & Hinge finger reference specimens."""
        s = scale
        # Base plate tray
        self.add_box(cx - 28.0 * s, cy - 7.0 * s, 0.0, cx + 28.0 * s, cy + 7.0 * s, 2.0 * s, ZONE_NEUTRAL, ZONE_NEUTRAL)
        # 1. Bar (Zone 9)
        r_bar = max(1.0, (3.18 + fit["bars"]) * 0.5) * s
        self.add_cylinder_z(cx - 20.0 * s, cy, 2.0 * s, 14.0 * s, r_bar, 20, ZONE_BAR, ZONE_NEUTRAL)
        # 2. Pin (Zone 7)
        r_pin = max(1.5, (4.80 + fit["pins"]) * 0.5) * s
        self.add_cylinder_z(cx - 10.0 * s, cy, 2.0 * s, 12.0 * s, r_pin, 20, ZONE_PIN, ZONE_NEUTRAL)
        # 3. Axle (Zone 5)
        r_ax = max(1.5, (4.80 + fit["axles"]) * 0.5) * s
        self.add_cylinder_z(cx, cy, 2.0 * s, 14.0 * s, r_ax, 8, ZONE_AXLE, ZONE_NEUTRAL)
        # 4. Clip ring (Zone 10)
        r_clip_in = max(1.1, (3.18 - fit["clips"]) * 0.5) * s
        self.add_tube_z(cx + 9.5 * s, cy, 2.0 * s, 8.0 * s, r_clip_in + 1.5 * s, r_clip_in, 20, ZONE_CLIP, ZONE_CLIP)
        # 5. Ball on pedestal (Zone 11)
        r_ball = max(1.8, (5.90 + fit["balls"]) * 0.5) * s
        self.add_cylinder_z(cx + 18.5 * s, cy, 2.0 * s, 5.5 * s, 1.8 * s, 16, ZONE_NEUTRAL, ZONE_NEUTRAL)
        self.add_sphere(cx + 18.5 * s, cy, 7.0 * s + r_ball * 0.4, r_ball, rings=10, segs=18, zone_id=ZONE_BALL)
        # 6. Hinge finger tab (Zone 13)
        th = max(1.0, (2.2 + fit["hinge_fingers"])) * s
        self.add_box(cx + 24.5 * s - th * 0.5, cy - 3.8 * s, 2.0 * s, cx + 24.5 * s + th * 0.5, cy + 3.8 * s, 10.5 * s, ZONE_HINGE_FINGER, ZONE_NEUTRAL)

    def build(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        v = np.vstack(self.verts)
        f = np.vstack(self.faces)
        z = np.concatenate(self.zones)
        vmin = v.min(axis=0)
        vmax = v.max(axis=0)
        v -= np.array([(vmin[0] + vmax[0]) * 0.5, (vmin[1] + vmax[1]) * 0.5, vmin[2]])
        return v, f, z


def generate_fit_test(
    mode: str = "quick",
    fit_settings: dict[str, Any] | None = None,
    scale_percent: float = 100.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    """Generate a calibration Fit Test mesh (quick: 5 stepped 2x2 bricks; full: adds Technic & Joint strips)."""
    fit = normalize_fit_settings(fit_settings)
    scale = max(50.0, min(500.0, float(scale_percent))) / 100.0
    builder = _MeshBuilder()

    step_offsets = [-0.050, -0.025, 0.000, 0.025, 0.050]
    pitch_x = 22.0 * scale
    samples: list[dict[str, Any]] = []

    row_y = 0.0 if mode == "quick" else 16.0 * scale
    for idx, off in enumerate(step_offsets, start=1):
        cx = (idx - 3) * pitch_x
        stud_d = round(fit["studs"] + off, 4)
        tube_d = round(fit["underside_tubes"] + off, 4)
        builder.add_hollow_brick_2x2(
            cx=cx,
            cy=row_y,
            stud_d=stud_d,
            outer_wall_d=fit["outer_walls"],
            inner_wall_d=fit["inner_walls"],
            tube_d=tube_d,
            pip_count=idx,
            scale=scale,
        )
        samples.append(
            {
                "sample_number": idx,
                "label": f"#{idx} ({'+' if off >= 0 else ''}{off:.3f} mm)",
                "offset_mm": off,
                "studs_mm": stud_d,
                "underside_tubes_mm": tube_d,
                "pin_holes_mm": round(fit["pin_holes"] + off * 2.0, 4),
                "axle_holes_mm": round(fit["axle_holes"] + off * 2.0, 4),
            }
        )

    if mode == "full":
        builder.add_technic_strip(0.0, -4.0 * scale, fit["pin_holes"], fit["axle_holes"], scale)
        builder.add_joint_bar_sample(0.0, -20.0 * scale, fit, scale)

    verts, faces, face_zones = builder.build()
    dims = verts.max(axis=0) - verts.min(axis=0)
    dx, dy, dz = float(dims[0]), float(dims[1]), float(dims[2])

    unique_z = sorted(int(z) for z in np.unique(face_zones) if 1 <= int(z) <= 13)
    active_zones = []
    for zid in unique_z:
        spec = FIT_BY_ZONE_ID.get(zid)
        if spec:
            active_zones.append(
                {
                    "zone_id": zid,
                    "key": spec["key"],
                    "name": spec["name"],
                    "color": ZONE_COLORS[zid],
                    "delta_mm": fit[spec["key"]],
                    "description": format_zone_delta(zid, fit[spec["key"]]),
                }
            )

    est_weight = round((14.5 if mode == "quick" else 29.0) * (scale ** 2.4), 1)
    est_time = int(round((48 if mode == "quick" else 92) * (scale ** 1.5)))

    meta = {
        "mode": mode,
        "part_id": f"fit-test-{mode}",
        "name": f"BrickFit Calibration Test ({'Quick 5-Step' if mode == 'quick' else 'Full 13-Zone Suite'})",
        "category": "Calibration",
        "dimensions_mm": [round(dx, 1), round(dy, 1), round(dz, 1)],
        "estimated_weight_g": est_weight,
        "estimated_time_min": est_time,
        "orientation_note": "Studs up, no supports",
        "supports_needed": False,
        "active_zones": active_zones,
        "samples": samples,
        "triangle_count": int(len(faces)),
        "vertex_count": int(len(verts)),
        "is_watertight": True,
        "scale_percent": round(float(scale_percent), 1),
    }
    return verts, faces, face_zones, meta
