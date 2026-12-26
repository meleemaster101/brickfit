"""Binary STL writer and organized multi-plate STL ZIP archive exporter."""

from __future__ import annotations

import io
import re
import struct
import zipfile
from collections import Counter
from typing import Any

import numpy as np


def _safe_filename(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", text).strip("_") or "part"


def write_binary_stl(verts: np.ndarray, faces: np.ndarray, header_text: str = "BrickFit Fit-Compensated STL") -> bytes:
    """Encode triangles into little-endian binary STL bytes."""
    v = np.asarray(verts, dtype=np.float32)
    f = np.asarray(faces, dtype=np.int32)
    tri_v = v[f]  # (M, 3, 3)
    e1 = tri_v[:, 1] - tri_v[:, 0]
    e2 = tri_v[:, 2] - tri_v[:, 0]
    n = np.cross(e1, e2)
    lens = np.linalg.norm(n, axis=1)
    safe = np.where(lens > 1e-12, lens, 1.0)
    n /= safe[:, None]

    header = header_text.encode("ascii", errors="ignore")[:80].ljust(80, b"\x00")
    num_tris = len(f)

    dtype = np.dtype(
        [
            ("normal", "<f4", (3,)),
            ("v0", "<f4", (3,)),
            ("v1", "<f4", (3,)),
            ("v2", "<f4", (3,)),
            ("attr", "<u2"),
        ]
    )
    records = np.empty(num_tris, dtype=dtype)
    records["normal"] = n
    records["v0"] = tri_v[:, 0]
    records["v1"] = tri_v[:, 1]
    records["v2"] = tri_v[:, 2]
    records["attr"] = 0

    return header + struct.pack("<I", num_tris) + records.tobytes()


def export_stl_zip(
    plate_plan: dict[str, Any],
    meshes_by_part_id: dict[str, tuple[np.ndarray, np.ndarray]],
    fit_settings: dict[str, float],
    scale_percent: float = 100.0,
) -> bytes:
    """Create a ZIP organized by color plate with individual fit-compensated STL files + print guide."""
    buf = io.BytesIO()
    printer = plate_plan.get("printer", {})
    guide_lines = [
        "BrickFit STL Project Pack",
        "========================",
        f"Printer: {printer.get('brand', '')} {printer.get('model', '')}",
        f"Scale: {scale_percent:.1f}%",
        f"Plates: {plate_plan['summary']['plate_count']}",
        f"Pieces: {plate_plan['summary']['piece_count']}",
        f"Estimated filament: {plate_plan['summary']['total_weight_g']:.1f} g PLA",
        "",
        "Recommended Slicer Settings:",
        "- Filament: PLA",
        "- Layer height: 0.16 mm (0.20 mm first layer)",
        "- Wall loops: 2 (or 3 for Technic load parts)",
        "- Infill: 15% gyroid",
        "- Supports: only on plates marked 'Supports recommended'",
        "",
        "Active 13 Fit Settings (mm):",
    ]
    for k, v in fit_settings.items():
        guide_lines.append(f"  {k}: {v:+.3f} mm")
    guide_lines.append("")
    guide_lines.append("Plates:")

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for plate in plate_plan.get("plates", []):
            p_idx = plate["plate_index"]
            folder = _safe_filename(f"Plate_{p_idx:02d}_{plate['color_name']}")
            spool = (plate.get("matched_spool") or {}).get("spool")
            spool_txt = f" | Load spool: {spool['brand']} {spool['name']}" if spool else ""
            guide_lines.append(
                f"- {folder}: {plate['piece_count']} pcs, {plate['weight_g']} g, ~{plate['time_min']} min{spool_txt}"
                + (" [Supports recommended]" if plate.get("supports_needed") else "")
            )
            counts = Counter((p["part_id"], p["name"]) for p in plate.get("placements", []))
            for (pid, pname), qty in sorted(counts.items()):
                mesh = meshes_by_part_id.get(pid)
                if mesh is None:
                    continue
                stl_bytes = write_binary_stl(
                    mesh[0], mesh[1], f"BrickFit {pid} {pname} ({scale_percent:.0f}%)"
                )
                fname = _safe_filename(f"{pid}_{pname[:28]}_x{qty}") + ".stl"
                zf.writestr(f"{folder}/{fname}", stl_bytes)

        zf.writestr("README_print_guide.txt", "\n".join(guide_lines))

    return buf.getvalue()
