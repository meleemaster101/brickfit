"""Recursive BFC-aware LDraw .dat mesh parser with primitive-aware zone tagging."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import threading

import numpy as np

from .config import (
    LDU_TO_MM,
    ZONE_AXLE,
    ZONE_AXLE_HOLE,
    ZONE_BALL,
    ZONE_BALL_SOCKET,
    ZONE_CLIP,
    ZONE_HINGE_FINGER,
    ZONE_NEUTRAL,
    ZONE_PIN,
    ZONE_PIN_HOLE,
    ZONE_STUD,
    ZONE_UNDERSIDE_TUBE,
)
from .ldraw_manager import ldraw_manager


# Sentinel tag for LDraw axle cross-section primitives (axlehol*, axleend*)
# Disambiguated in fit_engine.py between male AXLE (5) and female AXLE_HOLE (6).
TAG_AXLE_PRIMITIVE = 100


@dataclass
class ParsedPartMesh:
    """Cached raw welded LDraw part mesh in Z-up print millimeters."""

    part_id: str
    name: str
    category: str
    vertices: np.ndarray       # (N, 3) float64 in mm, Z-up, min Z = 0, XY centered
    faces: np.ndarray          # (M, 3) int32
    primitive_zones: np.ndarray  # (M,) uint8 (0..13 or TAG_AXLE_PRIMITIVE=100)
    is_watertight: bool
    raw_bounds_mm: tuple[float, float, float]


def _classify_primitive_tag(subfile_ref: str, inherited_tag: int) -> int:
    """Return a semantic zone tag based on the LDraw primitive/subfile name."""
    base = subfile_ref.replace("\\", "/").lower().rsplit("/", 1)[-1]
    if base.endswith(".dat"):
        base = base[:-4]

    # Underside anti-stud tubes / hollow studs MUST be checked before generic 'stud*'
    if base.startswith(("stud3", "stud4", "stud6", "stud15", "studel")):
        return ZONE_UNDERSIDE_TUBE
    if base.startswith(("stud", "stug", "stu2")):
        return ZONE_STUD

    # Ball joints & sockets
    if "socket" in base and ("joint" in base or "ball" in base):
        return ZONE_BALL_SOCKET
    if "ball" in base and ("joint" in base or "tow" in base):
        return ZONE_BALL

    # Hinge fingers (e.g. clh2.dat, clh3.dat, hng*, hinge*)
    if base.startswith(("clh", "hng", "hinge")):
        return ZONE_HINGE_FINGER

    # Clips
    if base.startswith("clip") or base.startswith("cclip"):
        return ZONE_CLIP

    # Axle cross-section primitives (used for both male axles and female axle holes in LDraw)
    if base.startswith(("axlehol", "axleend", "axl2ho", "axl2en", "axlhol", "axle2", "axle")):
        return TAG_AXLE_PRIMITIVE

    # Pin holes vs male pins
    if base.startswith(("connhol", "peghol", "phole")):
        return ZONE_PIN_HOLE
    if base.startswith(("confric", "conne", "conn", "pegs", "peg")) and "hol" not in base:
        return ZONE_PIN

    return inherited_tag


# LDraw coordinate conversion: (x, y, z)_LDU -> (x, z, -y)_mm * 0.4
# Determinant of [[1,0,0],[0,0,1],[0,-1,0]] is +1 (proper right-handed rotation).
_LDRAW_TO_PRINT = np.array(
    [
        [LDU_TO_MM, 0.0, 0.0, 0.0],
        [0.0, 0.0, LDU_TO_MM, 0.0],
        [0.0, -LDU_TO_MM, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ],
    dtype=np.float64,
)


class LDrawParser:
    """Thread-safe recursive LDraw parser with an LRU cache of base meshes."""

    def __init__(self, cache_size: int = 256) -> None:
        self._cache_size = cache_size
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, ParsedPartMesh] = OrderedDict()
        self._lines_cache: dict[Path, list[str]] = {}

    def _read_lines(self, path: Path) -> list[str]:
        cached = self._lines_cache.get(path)
        if cached is not None:
            return cached
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return []
        lines = text.splitlines()
        if len(self._lines_cache) < 4096:
            self._lines_cache[path] = lines
        return lines

    def _recurse(
        self,
        path: Path,
        matrix: np.ndarray,
        winding_flip: bool,
        inherited_tag: int,
        out_tris: list[np.ndarray],
        out_tags: list[int],
        depth: int,
    ) -> None:
        if depth > 14:
            return
        lines = self._read_lines(path)
        if not lines:
            return

        # Determine file BFC winding certification
        file_cw = False
        invert_next = False

        for raw in lines:
            line = raw.strip()
            if not line:
                continue
            code = line[0]
            if code == "0":
                if line.startswith("0 BFC "):
                    upper = line.upper()
                    if "INVERTNEXT" in upper:
                        invert_next = True
                    elif "CERTIFY CW" in upper:
                        file_cw = True
                    elif "CERTIFY CCW" in upper:
                        file_cw = False
                continue

            parts = line.split()
            if code == "1" and len(parts) >= 15:
                sub_ref = " ".join(parts[14:])
                local_flip = invert_next
                invert_next = False
                sub_path = ldraw_manager.resolve_ldraw_file(sub_ref)
                if sub_path is None:
                    continue
                try:
                    x, y, z, a, b, c, d, e, f, g, h, i = map(float, parts[2:14])
                except ValueError:
                    continue
                m = np.array(
                    [
                        [a, b, c, x],
                        [d, e, f, y],
                        [g, h, i, z],
                        [0.0, 0.0, 0.0, 1.0],
                    ],
                    dtype=np.float64,
                )
                det = float(np.linalg.det(m[:3, :3]))
                if abs(det) < 1e-10:
                    continue
                next_mat = matrix @ m
                # Flip winding if determinant negative, INVERTNEXT set, or file declared CW
                next_flip = winding_flip ^ (det < 0.0) ^ local_flip ^ file_cw
                next_tag = _classify_primitive_tag(sub_ref, inherited_tag)
                self._recurse(
                    sub_path, next_mat, next_flip, next_tag, out_tris, out_tags, depth + 1
                )
            elif code == "3" and len(parts) >= 11:
                invert_next = False
                try:
                    coords = np.fromiter((float(v) for v in parts[2:11]), dtype=np.float64, count=9).reshape(3, 3)
                except ValueError:
                    continue
                world = coords @ matrix[:3, :3].T + matrix[:3, 3]
                if winding_flip ^ file_cw:
                    world = world[[0, 2, 1]]
                out_tris.append(world)
                out_tags.append(inherited_tag)
            elif code == "4" and len(parts) >= 14:
                invert_next = False
                try:
                    coords = np.fromiter((float(v) for v in parts[2:14]), dtype=np.float64, count=12).reshape(4, 3)
                except ValueError:
                    continue
                w = coords @ matrix[:3, :3].T + matrix[:3, 3]
                if winding_flip ^ file_cw:
                    w = w[[0, 3, 2, 1]]
                # Split along shorter diagonal to avoid folded concave quads
                d02 = float(np.sum((w[0] - w[2]) ** 2))
                d13 = float(np.sum((w[1] - w[3]) ** 2))
                if d02 <= d13:
                    t1 = w[[0, 1, 2]]
                    t2 = w[[0, 2, 3]]
                else:
                    t1 = w[[0, 1, 3]]
                    t2 = w[[1, 2, 3]]
                out_tris.append(t1)
                out_tris.append(t2)
                out_tags.append(inherited_tag)
                out_tags.append(inherited_tag)
            else:
                invert_next = False

    def parse_part(self, raw_part_id: str) -> ParsedPartMesh:
        """Parse an official LDraw part into a welded Z-up mesh in mm (cached)."""
        info = ldraw_manager.get_part_info(raw_part_id)
        if info is None:
            raise FileNotFoundError(f"LDraw part not found: {raw_part_id}")
        part_id = info["part_id"]

        with self._lock:
            cached = self._cache.get(part_id)
            if cached is not None:
                self._cache.move_to_end(part_id)
                return cached

        path = Path(info["file_path"])
        out_tris: list[np.ndarray] = []
        out_tags: list[int] = []

        # Base tag hint from part title for parts where primitives live in subparts without tag
        self._recurse(
            path=path,
            matrix=_LDRAW_TO_PRINT,
            winding_flip=False,
            inherited_tag=ZONE_NEUTRAL,
            out_tris=out_tris,
            out_tags=out_tags,
            depth=0,
        )

        if not out_tris:
            raise ValueError(f"Part {part_id} produced no geometry")

        tris = np.stack(out_tris, axis=0)  # (M, 3, 3)
        tags = np.asarray(out_tags, dtype=np.uint8)

        # Drop degenerate triangles (area < 1e-6 mm^2)
        e1 = tris[:, 1] - tris[:, 0]
        e2 = tris[:, 2] - tris[:, 0]
        area2 = np.linalg.norm(np.cross(e1, e2), axis=1)
        valid = area2 > 1e-6
        tris = tris[valid]
        tags = tags[valid]
        if len(tris) == 0:
            raise ValueError(f"Part {part_id} contains only degenerate faces")

        # Center XY and rest bottom at Z = 0
        flat_v = tris.reshape(-1, 3)
        vmin = flat_v.min(axis=0)
        vmax = flat_v.max(axis=0)
        shift = np.array(
            [(vmin[0] + vmax[0]) * 0.5, (vmin[1] + vmax[1]) * 0.5, vmin[2]],
            dtype=np.float64,
        )
        tris = tris - shift

        # Weld vertices within 0.001 mm so adjacent faces move smoothly without cracking
        verts_raw = tris.reshape(-1, 3)
        quant = np.round(verts_raw * 1000.0).astype(np.int64)
        _, uniq_idx, inv_idx = np.unique(quant, axis=0, return_index=True, return_inverse=True)
        # Average positions per unique bucket for numerical precision
        counts = np.bincount(inv_idx).astype(np.float64)
        verts = np.zeros((len(uniq_idx), 3), dtype=np.float64)
        np.add.at(verts, inv_idx, verts_raw)
        verts /= counts[:, None]
        faces = inv_idx.reshape(-1, 3).astype(np.int32)

        # Remove any face that collapsed after welding
        f_ok = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
        faces = faces[f_ok]
        tags = tags[f_ok]

        # Re-normalize Z=0 after welding
        z_min = float(verts[:, 2].min())
        verts[:, 2] -= z_min

        # Verify signed volume — if net volume is negative, flip all faces outward
        v0 = verts[faces[:, 0]]
        v1 = verts[faces[:, 1]]
        v2 = verts[faces[:, 2]]
        signed_vol = float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)
        if signed_vol < -1e-4:
            faces = faces[:, [0, 2, 1]].copy()

        # Quick watertight edge check (every undirected edge shared by an even number of faces)
        edges = np.concatenate(
            [faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]], axis=0
        )
        edges_sorted = np.sort(edges, axis=1)
        _, edge_counts = np.unique(edges_sorted, axis=0, return_counts=True)
        is_watertight = bool(np.all(edge_counts == 2))

        dims = verts.max(axis=0) - verts.min(axis=0)
        mesh = ParsedPartMesh(
            part_id=part_id,
            name=info["name"],
            category=info["category"],
            vertices=verts,
            faces=faces,
            primitive_zones=tags,
            is_watertight=is_watertight,
            raw_bounds_mm=(float(dims[0]), float(dims[1]), float(dims[2])),
        )

        with self._lock:
            self._cache[part_id] = mesh
            self._cache.move_to_end(part_id)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

        return mesh


ldraw_parser = LDrawParser()
