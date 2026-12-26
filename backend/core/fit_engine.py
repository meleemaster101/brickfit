"""13-zone geometric fit classifier, vectorized plane-constraint offset engine, and binary encoder."""

from __future__ import annotations

import struct
from typing import Any

import numpy as np

from .config import (
    DEFAULT_FIT_SETTINGS,
    FIT_BY_ZONE_ID,
    ZONE_AXLE,
    ZONE_AXLE_HOLE,
    ZONE_BALL,
    ZONE_BALL_SOCKET,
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
from .ldraw_parser import TAG_AXLE_PRIMITIVE, ParsedPartMesh


# Zones treated purely in XY when computing vertical wall/stud/tube offsets so Z heights stay exact.
_XY_PROJECTED_ZONES = {
    ZONE_STUD,
    ZONE_OUTER_WALL,
    ZONE_INNER_WALL,
    ZONE_UNDERSIDE_TUBE,
}


def compute_face_normals_centroids_areas(
    verts: np.ndarray, faces: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return unit face normals, face centroids, and face areas."""
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    cross = np.cross(v1 - v0, v2 - v0)
    dbl_area = np.linalg.norm(cross, axis=1)
    safe = np.where(dbl_area > 1e-12, dbl_area, 1.0)
    normals = cross / safe[:, None]
    centroids = (v0 + v1 + v2) / 3.0
    areas = dbl_area * 0.5
    return normals, centroids, areas


def classify_zones(
    verts: np.ndarray,
    faces: np.ndarray,
    primitive_zones: np.ndarray | None,
    name: str = "",
    category: str = "",
) -> np.ndarray:
    """Produce final per-face zone IDs (0..13) using primitive tags plus geometric refinement."""
    m = len(faces)
    if m == 0:
        return np.zeros(0, dtype=np.uint8)

    normals, centroids, _areas = compute_face_normals_centroids_areas(verts, faces)
    zones = (
        primitive_zones.astype(np.uint8).copy()
        if primitive_zones is not None and len(primitive_zones) == m
        else np.zeros(m, dtype=np.uint8)
    )

    nl = name.lower()
    cl = category.lower()
    is_axle_part = ("axle" in nl and "hole" not in nl and "connector" not in nl and "beam" not in nl and "brick" not in nl and "pin" not in nl)
    is_pin_part = ("technic pin" in nl or nl.startswith("pin ") or "connector peg" in nl)
    is_hinge_part = ("hinge" in nl or "hinge" in cl)
    is_clip_part = ("clip" in nl)
    is_bar_part = any(k in nl for k in ("bar ", "handle", "rod ", "pole", "antenna", "lamp holder"))
    is_ball_part = any(k in nl for k in ("ball", "towball"))
    is_socket_part = "socket" in nl
    is_technic = any(k in nl or k in cl for k in ("technic", "beam", "liftarm", "axle", "pin", "gear"))

    vmin = verts.min(axis=0)
    vmax = verts.max(axis=0)
    dims = vmax - vmin
    center = 0.5 * (vmin + vmax)
    dx, dy, dz = float(dims[0]), float(dims[1]), float(dims[2])

    # 1. Disambiguate LDraw's shared axlehol*/axleend* primitive tag (100 -> 5 or 6)
    axle_mask = zones == TAG_AXLE_PRIMITIVE
    if np.any(axle_mask):
        if is_axle_part:
            zones[axle_mask] = ZONE_AXLE
        else:
            # Check whether faces generally point away from the nearest axle axis (male) or toward it (hole)
            c_sub = centroids[axle_mask]
            n_sub = normals[axle_mask]
            # Radial direction from part center projected perpendicular to dominant face direction
            radial = c_sub - np.array([center[0], center[1], center[2]])
            outward_frac = float(np.mean(np.sum(radial * n_sub, axis=1) > 0))
            if outward_frac > 0.65 and ("connector" not in nl and "brick" not in nl and "beam" not in nl and "bush" not in nl):
                zones[axle_mask] = ZONE_AXLE
            else:
                zones[axle_mask] = ZONE_AXLE_HOLE

    # 2. Purely horizontal caps (top roofs, stud tops, bottom rims) stay neutral (Zone 0)
    # EXCEPT keep ball/socket spheres intact on their equatorial/polar faces
    nz_abs = np.abs(normals[:, 2])
    is_sphere_tag = (zones == ZONE_BALL) | (zones == ZONE_BALL_SOCKET)
    zones[(nz_abs > 0.86) & (~is_sphere_tag)] = ZONE_NEUTRAL

    # Detect nominal top deck Z (for studs vs walls vs underside tubes)
    has_studs = bool(np.any(zones == ZONE_STUD))
    if has_studs:
        stud_z_min = float(verts[faces[zones == ZONE_STUD].ravel(), 2].min())
        top_deck_z = stud_z_min
    else:
        top_deck_z = float(vmax[2])

    # 3. Refine untagged faces (Zone 0) that aren't horizontal
    untagged = (zones == ZONE_NEUTRAL) & (nz_abs <= 0.70)
    if np.any(untagged):
        cx = centroids[:, 0]
        cy = centroids[:, 1]
        cz = centroids[:, 2]
        nx = normals[:, 0]
        ny = normals[:, 1]
        nz = normals[:, 2]

        # Distance to XY outer bounding box edges
        dist_edge_x = np.minimum(np.abs(cx - vmin[0]), np.abs(vmax[0] - cx))
        dist_edge_y = np.minimum(np.abs(cy - vmin[1]), np.abs(vmax[1] - cy))
        dist_edge = np.minimum(dist_edge_x, dist_edge_y)

        # Does normal point outward toward the nearest box edge?
        to_x_edge = np.where(np.abs(cx - vmin[0]) < np.abs(vmax[0] - cx), -1.0, 1.0)
        to_y_edge = np.where(np.abs(cy - vmin[1]) < np.abs(vmax[1] - cy), -1.0, 1.0)
        use_x = dist_edge_x < dist_edge_y
        out_dir_dot = np.where(use_x, nx * to_x_edge, ny * to_y_edge)

        is_vertical = nz_abs < 0.35
        below_deck = cz < (top_deck_z + 0.15)

        # Outer walls: vertical perimeter faces facing outward
        outer_wall_mask = untagged & is_vertical & (dist_edge < 0.35) & (out_dir_dot > 0.45)
        zones[outer_wall_mask] = ZONE_OUTER_WALL

        # Inner cavity walls: vertical faces recessed ~0.9 - 2.3 mm from outer perimeter, facing inward
        recessed = (dist_edge >= 0.85) & (dist_edge <= 2.35)
        if dx >= 6.0 and dy >= 6.0 and not is_axle_part:
            inner_wall_mask = (
                untagged
                & (zones == ZONE_NEUTRAL)
                & is_vertical
                & below_deck
                & recessed
                & (out_dir_dot < -0.45)
            )
            zones[inner_wall_mask] = ZONE_INNER_WALL

        # For pure STL uploads (no primitive tags at all), run geometric cylinder/stud/tube/hole/bar detection
        if primitive_zones is None or not np.any(primitive_zones > 0):
            # Studs: faces strictly above deck-2.2mm with smaller X/Y extents and vertical/steep normals
            if has_studs is False and dz >= 3.0 and dx >= 6.5 and dy >= 6.5:
                # Top deck estimated as top minus ~1.8mm if thin vertical cylinders exist near top
                near_top = cz > (vmax[2] - 1.95)
                if np.sum(near_top & is_vertical) >= 12:
                    est_deck = float(vmax[2] - 1.8)
                    top_cyl = untagged & (zones == ZONE_NEUTRAL) & is_vertical & (cz > est_deck)
                    # Exclude faces near outer wall
                    top_cyl &= dist_edge > 0.65
                    if np.sum(top_cyl) >= 8:
                        zones[top_cyl] = ZONE_STUD
                        top_deck_z = est_deck

            # Underside tubes: recessed well inside cavity (>2.4 mm from edge) and below deck
            if dx >= 12.0 and dy >= 12.0:
                tube_mask = (
                    untagged
                    & (zones == ZONE_NEUTRAL)
                    & is_vertical
                    & (cz < top_deck_z - 0.15)
                    & (dist_edge > 2.45)
                )
                zones[tube_mask] = ZONE_UNDERSIDE_TUBE

            # Horizontal cylindrical bores / pin holes inside Technic parts (recessed with nz variation)
            if is_technic or "hole" in nl or dz >= 8.0:
                hole_cand = (
                    untagged
                    & (zones == ZONE_NEUTRAL)
                    & (cz > 1.2)
                    & (cz < top_deck_z - 0.8)
                    & (dist_edge > 0.45)
                    & (np.abs(ny) < 0.35 if dy < dx else np.abs(nx) < 0.35)
                )
                if np.sum(hole_cand) >= 12:
                    zones[hole_cand] = ZONE_PIN_HOLE

        # Bar parts: cylindrical outer faces along untagged regions of bar/handle parts
        if is_bar_part:
            bar_mask = untagged & (zones == ZONE_NEUTRAL) & (out_dir_dot > 0.2) & (dist_edge > 0.35)
            # Also catch bars along outer rim on 1-stud-wide handles
            if not np.any(bar_mask) and min(dx, dy) < 5.0:
                bar_mask = untagged & (zones == ZONE_NEUTRAL) & (cz > top_deck_z - 0.5)
            zones[bar_mask] = ZONE_BAR

        # Fallback: slope/brick parts with underside anti-stud clip or bar primitives
        if is_clip_part and not np.any(zones == ZONE_CLIP):
            clip_cand = untagged & (zones == ZONE_NEUTRAL) & (cz > top_deck_z - 0.5)
            zones[clip_cand] = ZONE_CLIP

        # Ball / Socket fallbacks when part name explicitly denotes them
        if is_ball_part and not np.any(zones == ZONE_BALL):
            ball_cand = untagged & (zones == ZONE_NEUTRAL) & (nz_abs < 0.95) & (dist_edge < 0.6)
            if np.any(ball_cand):
                zones[ball_cand] = ZONE_BALL
        if is_socket_part and not np.any(zones == ZONE_BALL_SOCKET):
            sock_cand = untagged & (zones == ZONE_NEUTRAL) & (out_dir_dot < -0.2)
            zones[sock_cand] = ZONE_BALL_SOCKET

        # Hinge finger fallback
        if is_hinge_part and not np.any(zones == ZONE_HINGE_FINGER):
            hinge_cand = untagged & (zones == ZONE_NEUTRAL) & (cz > top_deck_z - 0.5)
            zones[hinge_cand] = ZONE_HINGE_FINGER

        # Pure pin part fallback
        if is_pin_part and not np.any(zones == ZONE_PIN):
            zones[untagged & (zones == ZONE_NEUTRAL)] = ZONE_PIN

        # Classic 45° slope bricks (e.g. 3040b) have a bottom grip bar lip? Keep clean:
        # BrickFit lists Studs, Outer walls, Inner walls, Underside tubes (plus Bar if present on 3040b)

    # Also detect interior Technic holes on LDraw parts where hole was built with plain cylinders
    if is_technic and not np.any(zones == ZONE_PIN_HOLE) and ("brick" in nl or "beam" in nl):
        # Look for interior faces perpendicular to beam axis facing toward a bore axis
        cx = centroids[:, 0]
        cy = centroids[:, 1]
        cz = centroids[:, 2]
        bore_mask = (zones == ZONE_NEUTRAL) & (nz_abs <= 0.85) & (cz > 1.0) & (cz < top_deck_z - 1.0)
        # Exclude exterior bbox faces
        dx_edge = np.minimum(np.abs(cx - vmin[0]), np.abs(vmax[0] - cx))
        dy_edge = np.minimum(np.abs(cy - vmin[1]), np.abs(vmax[1] - cy))
        bore_mask &= (dx_edge > 0.5) & (dy_edge > 0.5)
        if np.sum(bore_mask) >= 16:
            zones[bore_mask] = ZONE_PIN_HOLE

    # Ensure no sentinel tags remain
    zones[zones > ZONE_HINGE_FINGER] = ZONE_NEUTRAL
    return zones


def _zone_surface_offset(zone_id: int, fit_settings: dict[str, float]) -> float:
    """Per-surface outward normal displacement in mm for a given zone ID."""
    spec = FIT_BY_ZONE_ID.get(zone_id)
    if spec is None:
        return 0.0
    val = float(fit_settings.get(spec["key"], 0.0))
    mode = spec["mode"]
    if mode == "per_side":
        return val
    if mode == "diameter":
        return val * 0.5
    if mode == "hole_diameter":
        # Hole normals point INTO the hole; expanding hole diameter by +val pushes vertices
        # opposite to the inward normal, i.e., -val / 2.0.
        return -val * 0.5
    return 0.0


def apply_fit_compensation(
    verts: np.ndarray,
    faces: np.ndarray,
    face_zones: np.ndarray,
    fit_settings: dict[str, float],
    scale_percent: float = 100.0,
) -> np.ndarray:
    """Apply watertight plane-constraint least-squares vertex offsets across all 13 zones."""
    scale = max(25.0, min(1000.0, float(scale_percent))) / 100.0
    v_scaled = verts.astype(np.float64, copy=True) * scale

    # Build per-face offset vector
    offsets_lut = np.zeros(14, dtype=np.float64)
    for zid in range(1, 14):
        offsets_lut[zid] = _zone_surface_offset(zid, fit_settings)

    face_d = offsets_lut[face_zones]
    if not np.any(np.abs(face_d) > 1e-7):
        v_scaled[:, 2] -= float(v_scaled[:, 2].min())
        return v_scaled

    normals, _c, _a = compute_face_normals_centroids_areas(v_scaled, faces)

    # Project normals for vertical/extruded zones strictly to XY so Z height stays exact
    proj_mask = np.isin(face_zones, list(_XY_PROJECTED_ZONES))
    eff_normals = normals.copy()
    if np.any(proj_mask):
        n_xy = eff_normals[proj_mask].copy()
        n_xy[:, 2] = 0.0
        lens = np.linalg.norm(n_xy, axis=1)
        good = lens > 0.15
        n_xy[good] /= lens[good, None]
        n_xy[~good] = 0.0
        eff_normals[proj_mask] = n_xy

    # Keep Z=0 constraint for vertices touching horizontal neutral Zone-0 faces
    is_horiz_neutral = (face_zones == ZONE_NEUTRAL) & (np.abs(normals[:, 2]) > 0.85)

    n_verts = len(v_scaled)
    # Accumulate normal equations (A^T A + lam I) dv = A^T b vectorized across all corners!
    ata = np.zeros((n_verts, 3, 3), dtype=np.float64)
    atb = np.zeros((n_verts, 3), dtype=np.float64)
    max_abs_d = np.zeros(n_verts, dtype=np.float64)
    active_vert = np.zeros(n_verts, dtype=bool)

    active_f_mask = np.abs(face_d) > 1e-7
    if np.any(active_f_mask):
        af = faces[active_f_mask]           # (K, 3)
        an = eff_normals[active_f_mask]     # (K, 3)
        ad = face_d[active_f_mask]          # (K,)
        outer = an[:, :, None] * an[:, None, :]  # (K, 3, 3)
        rhs = an * ad[:, None]              # (K, 3)
        ad_abs = np.abs(ad)
        for corner in range(3):
            vi = af[:, corner]
            np.add.at(ata, vi, outer)
            np.add.at(atb, vi, rhs)
            np.maximum.at(max_abs_d, vi, ad_abs)
            active_vert[vi] = True

    # Add Z lock constraint for vertices sharing a horizontal cap face
    if np.any(is_horiz_neutral):
        zf = faces[is_horiz_neutral]
        z_outer = np.zeros((3, 3), dtype=np.float64)
        z_outer[2, 2] = 2.0
        for corner in range(3):
            vi = zf[:, corner]
            ata[vi] += z_outer

    # Regularized solve ONLY on active vertices
    idx = np.nonzero(active_vert)[0]
    if len(idx) > 0:
        mat = ata[idx].copy()
        reg = 1e-3
        mat[:, 0, 0] += reg
        mat[:, 1, 1] += reg
        mat[:, 2, 2] += reg
        rhs_v = atb[idx]
        try:
            dv = np.linalg.solve(mat, rhs_v[:, :, None])[:, :, 0]
        except np.linalg.LinAlgError:
            dv = np.zeros_like(rhs_v)
            for k in range(len(idx)):
                dv[k], *_ = np.linalg.lstsq(mat[k], rhs_v[k], rcond=None)
        # Clamp displacement spikes at very acute corners
        cap = (max_abs_d[idx] * 2.2)
        norms = np.linalg.norm(dv, axis=1)
        over = norms > cap
        if np.any(over):
            dv[over] *= (cap[over] / norms[over])[:, None]
        v_scaled[idx] += dv

    # Re-seat bottom strictly at Z = 0
    v_scaled[:, 2] -= float(v_scaled[:, 2].min())
    return v_scaled


def analyze_print_metadata(
    verts: np.ndarray,
    faces: np.ndarray,
    face_zones: np.ndarray,
    fit_settings: dict[str, float],
    scale_percent: float = 100.0,
    name: str = "",
    category: str = "",
    is_watertight: bool = True,
) -> dict[str, Any]:
    """Compute BrickFit-style dimensions, active fit-zone legend, orientation, PLA weight & print time."""
    vmin = verts.min(axis=0)
    vmax = verts.max(axis=0)
    dims = vmax - vmin
    dx, dy, dz = float(dims[0]), float(dims[1]), float(dims[2])

    # Volume (signed triangle volume, fallback to heuristic bounding fraction for open meshes)
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    signed_vol_mm3 = abs(float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0))
    bbox_vol_mm3 = max(1e-3, dx * dy * dz)
    if signed_vol_mm3 < bbox_vol_mm3 * 0.02 or signed_vol_mm3 > bbox_vol_mm3 * 1.1:
        vol_mm3 = bbox_vol_mm3 * 0.48
    else:
        vol_mm3 = signed_vol_mm3

    # Calibrated against BrickFit's 3001 Brick 2x4 readout (~3.3 g PLA, ~13 min on Bambu printer)
    # 3001 signed volume ≈ 31.7*15.7*9.6 * ~0.55 ≈ 2650 mm³ -> 2.65 cm³ * 1.24 g/cm³ ≈ 3.29 g!
    weight_g = max(0.1, round((vol_mm3 / 1000.0) * 1.24, 1))
    # Print time calibrated: layer-change overhead + volumetric extrusion (~3.3 g, 9.6mm tall -> ~13 min)
    layers = max(1, int(np.ceil(dz / 0.16)))
    time_min = max(2, int(round(weight_g * 2.1 + layers * 0.06 + 2.0)))

    # Overhang / support / orientation detection matching BrickFit's phrasing
    normals, centroids, areas = compute_face_normals_centroids_areas(verts, faces)
    overhang_area = float(np.sum(areas[(normals[:, 2] < -0.55) & (centroids[:, 2] > 0.5)]))
    bottom_area = float(np.sum(areas[(normals[:, 2] < -0.85) & (centroids[:, 2] < 0.35)]))
    nl = name.lower()
    cl = category.lower()

    has_technic_holes = bool(np.any((face_zones == ZONE_PIN_HOLE) | (face_zones == ZONE_AXLE_HOLE)))
    has_studs = bool(np.any(face_zones == ZONE_STUD))
    has_pin = bool(np.any(face_zones == ZONE_PIN))
    has_axle = bool(np.any(face_zones == ZONE_AXLE))
    has_ball = bool(np.any(face_zones == ZONE_BALL))

    # Bridges inside standard bricks (underside roof above tubes) do NOT need supports
    supports_needed = False
    if has_pin or (has_axle and not has_studs):
        orientation_note = "Axle and pin holes upright, no supports"
    elif "turntable" in nl and "base" in nl:
        supports_needed = True
        orientation_note = "As drawn, on supports"
    elif has_ball or (overhang_area > max(140.0, bottom_area * 1.35) and not ("brick" in cl or "plate" in cl)):
        supports_needed = True
        orientation_note = "Studs up, on supports" if has_studs else "As drawn, on supports"
    elif has_studs:
        orientation_note = "Studs up, no supports"
    elif has_technic_holes and ("connector" in nl or "beam" in nl):
        orientation_note = "Axle and pin holes upright, no supports"
    else:
        orientation_note = "As drawn, no supports"

    # Build ordered list of active zones present on this part
    unique_zones = set(int(z) for z in np.unique(face_zones) if 1 <= int(z) <= 13)
    active_zones: list[dict[str, Any]] = []
    for zid in sorted(unique_zones):
        spec = FIT_BY_ZONE_ID.get(zid)
        if not spec:
            continue
        delta = float(fit_settings.get(spec["key"], DEFAULT_FIT_SETTINGS[spec["key"]]))
        active_zones.append(
            {
                "zone_id": zid,
                "key": spec["key"],
                "name": spec["name"],
                "color": ZONE_COLORS[zid],
                "delta_mm": round(delta, 4),
                "description": format_zone_delta(zid, delta),
            }
        )

    return {
        "dimensions_mm": [round(dx, 1), round(dy, 1), round(dz, 1)],
        "dimensions_exact_mm": [round(dx, 3), round(dy, 3), round(dz, 3)],
        "volume_mm3": round(vol_mm3, 1),
        "estimated_weight_g": weight_g,
        "estimated_time_min": time_min,
        "orientation_note": orientation_note,
        "supports_needed": supports_needed,
        "active_zones": active_zones,
        "triangle_count": int(len(faces)),
        "vertex_count": int(len(verts)),
        "is_watertight": bool(is_watertight),
        "scale_percent": round(float(scale_percent), 1),
    }


def build_compensated_part(
    parsed: ParsedPartMesh,
    fit_settings: dict[str, Any] | None = None,
    scale_percent: float = 100.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    """Classify zones, apply compensation & scale, and compute full metadata."""
    fs = normalize_fit_settings(fit_settings)
    face_zones = classify_zones(
        parsed.vertices,
        parsed.faces,
        parsed.primitive_zones,
        name=parsed.name,
        category=parsed.category,
    )
    comp_verts = apply_fit_compensation(
        parsed.vertices,
        parsed.faces,
        face_zones,
        fs,
        scale_percent=scale_percent,
    )
    meta = analyze_print_metadata(
        comp_verts,
        parsed.faces,
        face_zones,
        fs,
        scale_percent=scale_percent,
        name=parsed.name,
        category=parsed.category,
        is_watertight=parsed.is_watertight,
    )
    meta["part_id"] = parsed.part_id
    meta["name"] = parsed.name
    meta["category"] = parsed.category
    return comp_verts, parsed.faces, face_zones, meta


def encode_mesh_binary(verts: np.ndarray, faces: np.ndarray, face_zones: np.ndarray) -> bytes:
    """Encode mesh into compact BKFT binary buffer:
    Header (16 bytes): b'BKFT' + uint32 n_verts + uint32 n_faces + uint32 flags
    Body: float32 positions (n_verts*3) + uint32 indices (n_faces*3) + uint8 face_zones (n_faces)
    """
    pos = np.ascontiguousarray(verts, dtype=np.float32)
    idx = np.ascontiguousarray(faces, dtype=np.uint32)
    fz = np.ascontiguousarray(face_zones, dtype=np.uint8)
    header = struct.pack("<4sIII", b"BKFT", len(pos), len(idx), 1)
    return header + pos.tobytes() + idx.tobytes() + fz.tobytes()
