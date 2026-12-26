"""Refit engine: upload any brick STL, geometrically detect fit zones, and apply 13-zone compensation."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import io
import threading
import uuid
from typing import Any

import numpy as np
import trimesh

from .config import normalize_fit_settings
from .fit_engine import (
    analyze_print_metadata,
    apply_fit_compensation,
    classify_zones,
)
from .ldraw_parser import ldraw_parser


@dataclass
class RefitSession:
    refit_id: str
    filename: str
    vertices: np.ndarray
    faces: np.ndarray
    face_zones: np.ndarray
    is_watertight: bool
    raw_bounds_mm: tuple[float, float, float]


REFIT_SAMPLES = [
    {
        "id": "raw-3001",
        "name": "Raw Brick 2 × 4 (uncompensated 3001)",
        "part_id": "3001",
        "description": "Unadjusted 32.0 × 16.0 × 11.2 mm brick STL — outer walls come out too fat if printed raw.",
    },
    {
        "id": "raw-3700",
        "name": "Raw Technic Brick 1 × 2 w/ Hole (3700)",
        "part_id": "3700",
        "description": "Includes studs, walls, underside tube, and a pin hole that prints tight without compensation.",
    },
    {
        "id": "raw-3040b",
        "name": "Raw Slope 45° 2 × 1 (3040b)",
        "part_id": "3040b",
        "description": "Classic roof slope with nominal walls and stud needing per-surface offsets.",
    },
]


class RefitManager:
    """Thread-safe LRU cache of uploaded STL sessions for interactive 13-zone Refit."""

    def __init__(self, max_sessions: int = 16) -> None:
        self._max_sessions = max_sessions
        self._lock = threading.Lock()
        self._sessions: OrderedDict[str, RefitSession] = OrderedDict()

    def _store(self, session: RefitSession) -> RefitSession:
        with self._lock:
            self._sessions[session.refit_id] = session
            self._sessions.move_to_end(session.refit_id)
            while len(self._sessions) > self._max_sessions:
                self._sessions.popitem(last=False)
        return session

    def get(self, refit_id: str) -> RefitSession | None:
        with self._lock:
            s = self._sessions.get(refit_id)
            if s is not None:
                self._sessions.move_to_end(refit_id)
            return s

    def ingest_stl_bytes(self, raw_bytes: bytes, filename: str) -> RefitSession:
        loaded = trimesh.load(io.BytesIO(raw_bytes), file_type="stl", force="mesh")
        if isinstance(loaded, trimesh.Scene):
            loaded = trimesh.util.concatenate(tuple(loaded.geometry.values()))
        if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
            raise ValueError("Uploaded file did not contain valid STL triangles")

        verts = np.asarray(loaded.vertices, dtype=np.float64)
        faces = np.asarray(loaded.faces, dtype=np.int32)

        # Normalize XY center and Z=0
        vmin = verts.min(axis=0)
        vmax = verts.max(axis=0)
        shift = np.array([(vmin[0] + vmax[0]) * 0.5, (vmin[1] + vmax[1]) * 0.5, vmin[2]])
        verts = verts - shift

        # Weld vertices within 0.001 mm
        quant = np.round(verts * 1000.0).astype(np.int64)
        _, uniq_idx, inv_idx = np.unique(quant, axis=0, return_index=True, return_inverse=True)
        counts = np.bincount(inv_idx).astype(np.float64)
        wverts = np.zeros((len(uniq_idx), 3), dtype=np.float64)
        np.add.at(wverts, inv_idx, verts)
        wverts /= counts[:, None]
        wfaces = inv_idx[faces].astype(np.int32)
        valid = (wfaces[:, 0] != wfaces[:, 1]) & (wfaces[:, 1] != wfaces[:, 2]) & (wfaces[:, 0] != wfaces[:, 2])
        wfaces = wfaces[valid]

        # Run pure geometric zone detection (no LDraw primitive tags)
        face_zones = classify_zones(wverts, wfaces, primitive_zones=None, name=filename, category="Brick")
        dims = wverts.max(axis=0) - wverts.min(axis=0)
        session = RefitSession(
            refit_id=uuid.uuid4().hex[:12],
            filename=filename or "uploaded.stl",
            vertices=wverts,
            faces=wfaces,
            face_zones=face_zones,
            is_watertight=bool(loaded.is_watertight),
            raw_bounds_mm=(float(dims[0]), float(dims[1]), float(dims[2])),
        )
        return self._store(session)

    def ingest_sample(self, sample_id: str) -> RefitSession:
        sample = next((s for s in REFIT_SAMPLES if s["id"] == sample_id), None)
        if not sample:
            raise FileNotFoundError(f"Unknown refit sample: {sample_id}")
        parsed = ldraw_parser.parse_part(sample["part_id"])
        # Convert to pure uncompensated STL bytes, then run through the SAME geometric detector!
        mesh = trimesh.Trimesh(vertices=parsed.vertices, faces=parsed.faces, process=False)
        stl_bytes = mesh.export(file_type="stl")
        return self.ingest_stl_bytes(stl_bytes, f"{sample['id']}.stl")

    def compute(
        self,
        refit_id: str,
        fit_settings: dict[str, Any] | None = None,
        scale_percent: float = 100.0,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
        session = self.get(refit_id)
        if session is None:
            raise FileNotFoundError(f"Refit session not found: {refit_id}")
        fs = normalize_fit_settings(fit_settings)
        comp_verts = apply_fit_compensation(
            session.vertices,
            session.faces,
            session.face_zones,
            fs,
            scale_percent=scale_percent,
        )
        meta = analyze_print_metadata(
            comp_verts,
            session.faces,
            session.face_zones,
            fs,
            scale_percent=scale_percent,
            name=session.filename,
            category="Brick",
            is_watertight=session.is_watertight,
        )
        meta["refit_id"] = session.refit_id
        meta["filename"] = session.filename
        meta["raw_dimensions_mm"] = [round(x, 2) for x in session.raw_bounds_mm]
        return comp_verts, session.faces, session.face_zones, meta


refit_manager = RefitManager()
