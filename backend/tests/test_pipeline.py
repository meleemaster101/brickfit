"""Comprehensive automated verification suite for the BrickFit backend pipeline."""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from core.config import (
    DEFAULT_FIT_SETTINGS,
    ZONE_AXLE,
    ZONE_AXLE_HOLE,
    ZONE_BALL,
    ZONE_CLIP,
    ZONE_HINGE_FINGER,
    ZONE_INNER_WALL,
    ZONE_OUTER_WALL,
    ZONE_PIN,
    ZONE_PIN_HOLE,
    ZONE_STUD,
    ZONE_UNDERSIDE_TUBE,
)
from core.exporter_stl import write_binary_stl
from core.fit_engine import build_compensated_part
from core.fit_test_generator import generate_fit_test
from core.ldraw_manager import ldraw_manager
from core.ldraw_parser import ldraw_parser
from core.packer import _rects_overlap, pack_build_plates
import pyotp
from core.auth import AuthManager
import main as main_mod
from main import app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("auth_pipe")
    mgr = AuthManager(db_path=tmp / "auth.sqlite", secret_path=tmp / ".secret")
    mgr.initialize(force=True)
    orig = main_mod.auth_manager
    main_mod.auth_manager = mgr
    try:
        with TestClient(app) as c:
            r1 = c.post("/api/auth/setup/start", json={"username": "pipeadmin", "password": "PipelineTestPassword!1"})
            assert r1.status_code == 200
            d1 = r1.json()
            code = pyotp.TOTP(d1["totp_secret"]).now()
            r2 = c.post("/api/auth/setup/complete", json={"challenge_token": d1["challenge_token"], "totp_code": code})
            assert r2.status_code == 200
            c.headers.update({"X-CSRF-Token": r2.json()["csrf_token"]})
            yield c
    finally:
        main_mod.auth_manager = orig


def test_ldraw_library_loaded(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ldraw_ready"] is True
    rc = client.get("/api/config")
    assert rc.status_code == 200
    data = rc.json()["stats"]
    assert data["ready"] is True
    assert data["parts_count"] > 10000
    assert data["colors_count"] > 50
    assert data["printers_count"] == 122


def test_3001_compensation_and_zones():
    parsed = ldraw_parser.parse_part("3001")
    verts, faces, fz, meta = build_compensated_part(parsed, DEFAULT_FIT_SETTINGS, 100.0)
    zone_ids = {z["zone_id"] for z in meta["active_zones"]}
    assert {ZONE_STUD, ZONE_OUTER_WALL, ZONE_INNER_WALL, ZONE_UNDERSIDE_TUBE}.issubset(zone_ids)
    dx, dy, dz = meta["dimensions_exact_mm"]
    # 32.0 - 2*0.135 = 31.73, 16.0 - 2*0.135 = 15.73
    assert abs(dx - 31.73) < 0.05
    assert abs(dy - 15.73) < 0.05
    assert abs(dz - 11.2) < 0.05


def test_key_technic_and_joint_zones():
    expectations = {
        "3700": {ZONE_STUD, ZONE_PIN_HOLE},
        "32013": {ZONE_AXLE_HOLE, ZONE_PIN_HOLE},
        "32062": {ZONE_AXLE},
        "2780": {ZONE_PIN},
        "2555": {ZONE_CLIP},
        "14417": {ZONE_BALL},
        "30383": {ZONE_HINGE_FINGER},
    }
    for pid, required in expectations.items():
        parsed = ldraw_parser.parse_part(pid)
        _v, _f, _z, meta = build_compensated_part(parsed, DEFAULT_FIT_SETTINGS, 100.0)
        got = {z["zone_id"] for z in meta["active_zones"]}
        assert required.issubset(got), f"Part {pid}: expected {required}, got {got}"


def test_fit_test_generator_watertight_and_scaled():
    for mode in ("quick", "full"):
        for scale in (100.0, 200.0):
            v, f, _z, meta = generate_fit_test(mode=mode, scale_percent=scale)
            assert len(v) > 0 and len(f) > 0
            assert len(meta["samples"]) == 5
            tm = trimesh.Trimesh(vertices=v, faces=f, process=False)
            assert len(tm.faces) == len(f)
            if scale == 200.0:
                v1, _f1, _z1, m1 = generate_fit_test(mode=mode, scale_percent=100.0)
                ratio = meta["dimensions_mm"][0] / m1["dimensions_mm"][0]
                assert 1.9 < ratio < 2.1


def test_refit_stl_detection_and_export(client):
    r_up = client.post("/api/refit/upload", data={"sample_id": "raw-3001"})
    assert r_up.status_code == 200
    body = r_up.json()
    rid = body["refit_id"]
    raw_dx = body["meta"]["raw_dimensions_mm"][0]
    comp_dx = body["meta"]["dimensions_exact_mm"][0]
    assert comp_dx < raw_dx - 0.15  # outer walls shrunk inward
    zone_ids = {z["zone_id"] for z in body["meta"]["active_zones"]}
    assert ZONE_OUTER_WALL in zone_ids and ZONE_STUD in zone_ids

    r_exp = client.post(
        f"/api/refit/{rid}/export",
        json={"fit_settings": DEFAULT_FIT_SETTINGS, "scale_percent": 100.0},
    )
    assert r_exp.status_code == 200
    tm = trimesh.load(io.BytesIO(r_exp.content), file_type="stl", force="mesh")
    assert abs((tm.bounds[1][0] - tm.bounds[0][0]) - comp_dx) < 0.05


def test_importer_csv_xml_ldraw(client):
    csv_txt = "Part,Color,Quantity,Is Spare\n3001,4,2,False\n3040,1,3,False\n3626c,15,1,False\n"
    r1 = client.post("/api/import/text", json={"content": csv_txt, "filename": "test.csv"})
    assert r1.status_code == 200
    s1 = r1.json()["summary"]
    assert s1["printable_pieces"] >= 2
    assert s1["similar_pieces"] >= 3  # 3040 -> 3040b
    assert s1["unsupported_pieces"] >= 1  # 3626c minifig head

    xml_txt = "<INVENTORY><ITEM><ITEMID>3700</ITEMID><COLOR>86</COLOR><MINQTY>4</MINQTY></ITEM></INVENTORY>"
    r2 = client.post("/api/import/text", json={"content": xml_txt, "filename": "want.xml"})
    assert r2.status_code == 200
    assert r2.json()["summary"]["printable_pieces"] == 4

    ldr_txt = "0 Test\n1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat\n1 1 0 0 0 1 0 0 0 1 0 0 0 1 3069bp01.dat\n"
    r3 = client.post("/api/import/text", json={"content": ldr_txt, "filename": "model.ldr"})
    assert r3.status_code == 200
    s3 = r3.json()["summary"]
    assert s3["printable_pieces"] == 1
    assert s3["similar_pieces"] == 1


def test_packer_respects_excludes_and_color_sort():
    printer = ldraw_manager.printer_by_id["bambu-x1c"]
    items = []
    for _ in range(25):
        items.append({"part_id": "3001", "name": "Brick 2 x 4", "color_code": 4, "color_name": "Red", "color_hex": "#C91A09", "width_mm": 31.7, "depth_mm": 15.7, "height_mm": 11.2, "weight_g": 3.5, "time_min": 14})
        items.append({"part_id": "3004", "name": "Brick 1 x 2", "color_code": 1, "color_name": "Blue", "color_hex": "#0055BF", "width_mm": 15.7, "depth_mm": 7.7, "height_mm": 11.2, "weight_g": 1.1, "time_min": 8})
    plan = pack_build_plates(printer, items, sort_by_color=True, spacing_mm=2.5, margin_mm=4.0)
    assert plan["summary"]["plate_count"] >= 2
    excludes = [tuple(e) for e in printer["exclude"]]
    for plate in plan["plates"]:
        # One color per plate
        assert len(plate["colors_used"]) == 1
        for p in plate["placements"]:
            r = (p["x"], p["y"], p["x"] + p["width"], p["y"] + p["depth"])
            for ex in excludes:
                assert not _rects_overlap(r, ex), f"Placement {r} overlaps exclude {ex}"


def test_3mf_and_stl_zip_exports(client):
    payload = {
        "printer_id": "bambu-p1s",
        "project_name": "verify-build",
        "sort_by_color": True,
        "items": [
            {"part_id": "3001", "color_code": 4, "quantity": 3},
            {"part_id": "3004", "color_code": 1, "quantity": 4},
        ],
    }
    r_3mf = client.post("/api/export/3mf", json=payload)
    assert r_3mf.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(r_3mf.content))
    names = set(zf.namelist())
    for required in (
        "[Content_Types].xml",
        "_rels/.rels",
        "3D/3dmodel.model",
        "Metadata/model_settings.config",
        "Metadata/project_settings.config",
        "Metadata/plate_1.png",
        "Metadata/plate_2.png",
    ):
        assert required in names, f"Missing {required} in 3MF: {names}"
    assert any(n.startswith("3D/Objects/object_") and n.endswith(".model") for n in names)
    proj_cfg = json.loads(zf.read("Metadata/project_settings.config"))
    assert proj_cfg["printer_model"] == "Bambu Lab P1S"
    assert len(proj_cfg["filament_colour"]) == 2
    # Check 1-based extruder in model_settings.config
    ms_xml = zf.read("Metadata/model_settings.config").decode("utf-8")
    assert 'key="extruder" value="1"' in ms_xml
    assert 'key="extruder" value="2"' in ms_xml

    r_zip = client.post("/api/export/stl-zip", json=payload)
    assert r_zip.status_code == 200
    szf = zipfile.ZipFile(io.BytesIO(r_zip.content))
    stl_names = [n for n in szf.namelist() if n.endswith(".stl")]
    assert len(stl_names) == 2
    assert "README_print_guide.txt" in szf.namelist()
    tm = trimesh.load(io.BytesIO(szf.read(stl_names[0])), file_type="stl", force="mesh")
    assert len(tm.faces) > 50


def test_binary_mesh_header_and_stl(client):
    r = client.post("/api/parts/3001/mesh", json={"scale_percent": 100.0})
    assert r.status_code == 200
    assert r.content[:4] == b"BKFT"
    meta = json.loads(r.headers["X-BrickFit-Meta"])
    assert meta["part_id"] == "3001"
    assert len(meta["active_zones"]) >= 4

    r_stl = client.post("/api/parts/3001/export/stl", json={"scale_percent": 100.0})
    assert r_stl.status_code == 200
    tm = trimesh.load(io.BytesIO(r_stl.content), file_type="stl", force="mesh")
    assert len(tm.faces) == meta["triangle_count"]
