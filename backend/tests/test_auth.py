"""Comprehensive security & workflow tests for BrickFit auth, TOTP replay guard, recovery codes, CSRF, invites, rate limiting, and headers."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import pyotp
import pytest
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from core.auth import AuthManager, auth_manager
import main as main_mod


@pytest.fixture()
def isolated_client(monkeypatch, tmp_path):
    """TestClient backed by a fresh temporary auth SQLite DB & secret key."""
    temp_db = tmp_path / "auth_test.sqlite"
    temp_key = tmp_path / ".secret_test"
    mgr = AuthManager(db_path=temp_db, secret_path=temp_key)
    mgr.initialize(force=True)
    monkeypatch.setenv("BRICKFIT_SETUP_TOKEN", "test-setup-tok-999")
    monkeypatch.setenv("BRICKFIT_SECRET_KEY", "test-secret-key-hex-1234567890")
    # Rebind module-level auth_manager reference used by main.py
    monkeypatch.setattr(main_mod, "auth_manager", mgr)
    with TestClient(main_mod.app) as c:
        yield c, mgr


def _complete_admin_setup(client: TestClient, username="admin", password="StrongBrickPassword!1", setup_token="test-setup-tok-999"):
    r1 = client.post("/api/auth/setup/start", json={"setup_token": setup_token, "username": username, "password": password})
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["qr_svg_data_url"].startswith("data:image/svg+xml;base64,")
    secret = d1["totp_secret"]
    code = pyotp.TOTP(secret).now()
    r2 = client.post("/api/auth/setup/complete", json={"challenge_token": d1["challenge_token"], "totp_code": code})
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert len(d2["recovery_codes"]) == 10
    assert d2["user"]["role"] == "admin"
    return secret, d2["csrf_token"], d2["recovery_codes"]


def test_unauthenticated_endpoints_blocked_and_headers(isolated_client):
    client, _mgr = isolated_client
    # Public health is minimal and includes security headers
    rh = client.get("/api/health", headers={"X-Forwarded-Proto": "https"})
    assert rh.status_code == 200
    assert rh.headers["x-content-type-options"] == "nosniff"
    assert rh.headers["x-frame-options"] == "DENY"
    assert rh.headers["referrer-policy"] == "no-referrer"
    assert "content-security-policy" in rh.headers
    assert "strict-transport-security" in rh.headers
    assert "cache-control" in rh.headers

    # Docs disabled by default
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    # Protected APIs strictly return 401
    for path in ("/api/config", "/api/printers", "/api/parts", "/api/samples", "/api/admin/overview", "/api/refit/samples"):
        assert client.get(path).status_code == 401, f"{path} should be 401"
    for path in ("/api/parts/3001/mesh", "/api/export/3mf", "/api/plates/pack"):
        assert client.post(path, json={}).status_code == 401, f"{path} should be 401"


def test_setup_token_password_policy_and_single_admin(isolated_client):
    client, _mgr = isolated_client
    # Wrong setup token rejected
    r_bad_tok = client.post("/api/auth/setup/start", json={"setup_token": "wrong", "username": "admin", "password": "StrongBrickPassword!1"})
    assert r_bad_tok.status_code == 403

    # Weak password rejected
    r_weak = client.post("/api/auth/setup/start", json={"setup_token": "test-setup-tok-999", "username": "admin", "password": "short"})
    assert r_weak.status_code == 400

    _complete_admin_setup(client)

    # Second setup attempt blocked with 409
    r_again = client.post("/api/auth/setup/start", json={"setup_token": "test-setup-tok-999", "username": "admin2", "password": "StrongBrickPassword!2"})
    assert r_again.status_code == 409


def test_csrf_enforced_on_mutations(isolated_client):
    client, _mgr = isolated_client
    _secret, csrf, _codes = _complete_admin_setup(client)
    # GET succeeds with cookie
    assert client.get("/api/config").status_code == 200
    # POST without CSRF token fails with 403
    assert client.post("/api/parts/3001/mesh", json={"scale_percent": 100.0}).status_code == 403
    # POST with wrong CSRF token fails with 403
    assert client.post("/api/parts/3001/mesh", json={"scale_percent": 100.0}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    # POST with valid CSRF token succeeds!
    r_ok = client.post("/api/parts/3001/mesh", json={"scale_percent": 100.0}, headers={"X-CSRF-Token": csrf})
    assert r_ok.status_code == 200
    assert r_ok.content[:4] == b"BKFT"


def test_totp_replay_prevention_and_recovery_code(isolated_client):
    client, _mgr = isolated_client
    secret, csrf, codes = _complete_admin_setup(client)
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})

    # Attempt login using the exact same TOTP step that was just used during setup -> MUST BE REJECTED as replay!
    r1 = client.post("/api/auth/login", json={"username": "admin", "password": "StrongBrickPassword!1"})
    assert r1.status_code == 200
    ch = r1.json()["challenge_token"]
    replayed_code = pyotp.TOTP(secret).now()
    r_rep = client.post("/api/auth/login/totp", json={"challenge_token": ch, "code": replayed_code, "use_recovery": False})
    assert r_rep.status_code == 401
    assert "already used" in r_rep.json()["detail"].lower()

    # Use a single-use recovery code -> SUCCEEDS!
    rec = codes[0]
    r_rec = client.post("/api/auth/login/totp", json={"challenge_token": ch, "code": rec, "use_recovery": True})
    assert r_rec.status_code == 200
    assert r_rec.json()["remaining_recovery_codes"] == 9
    csrf2 = r_rec.json()["csrf_token"]
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf2})

    # Reusing the same recovery code -> REJECTED!
    r_l2 = client.post("/api/auth/login", json={"username": "admin", "password": "StrongBrickPassword!1"})
    ch2 = r_l2.json()["challenge_token"]
    r_rec2 = client.post("/api/auth/login/totp", json={"challenge_token": ch2, "code": rec, "use_recovery": True})
    assert r_rec2.status_code == 401


def test_invite_lifecycle_admin_rbac_and_disable_revokes_session(isolated_client):
    client, _mgr = isolated_client
    _admin_secret, admin_csrf, _codes = _complete_admin_setup(client)

    # Create invite for regular user
    r_inv = client.post("/api/admin/invites", json={"role": "user", "label": "Alex", "expires_hours": 24}, headers={"X-CSRF-Token": admin_csrf})
    assert r_inv.status_code == 200
    inv_tok = r_inv.json()["invite_token"]
    inv_id = r_inv.json()["invite"]["id"]

    # Create and revoke a second invite
    r_inv2 = client.post("/api/admin/invites", json={"role": "user", "label": "Revoked", "expires_hours": 24}, headers={"X-CSRF-Token": admin_csrf})
    tok2 = r_inv2.json()["invite_token"]
    id2 = r_inv2.json()["invite"]["id"]
    assert client.delete(f"/api/admin/invites/{id2}", headers={"X-CSRF-Token": admin_csrf}).status_code == 200
    assert client.get(f"/api/auth/invite/{tok2}").status_code == 400

    # Sign out admin, register invited user
    client.post("/api/auth/logout", headers={"X-CSRF-Token": admin_csrf})
    assert client.get(f"/api/auth/invite/{inv_tok}").status_code == 200

    rs = client.post("/api/auth/register/start", json={"invite_token": inv_tok, "username": "alex", "password": "AlexSecurePassword!1"})
    assert rs.status_code == 200
    alex_secret = rs.json()["totp_secret"]
    alex_code = pyotp.TOTP(alex_secret).now()
    rc = client.post("/api/auth/register/complete", json={"challenge_token": rs.json()["challenge_token"], "totp_code": alex_code})
    assert rc.status_code == 200
    alex_id = rc.json()["user"]["id"]
    alex_csrf = rc.json()["csrf_token"]

    # Used invite cannot be reused
    assert client.get(f"/api/auth/invite/{inv_tok}").status_code == 400

    # Regular user is blocked from admin endpoints (403)
    assert client.get("/api/admin/overview").status_code == 403
    assert client.post("/api/admin/invites", json={"role": "admin"}, headers={"X-CSRF-Token": alex_csrf}).status_code == 403

    # Regular user CAN use BrickFit parts API
    assert client.get("/api/config").status_code == 200
    assert client.post("/api/parts/3001/mesh", json={}, headers={"X-CSRF-Token": alex_csrf}).status_code == 200

    # Use a second client to act as admin and disable alex -> alex's cookie must immediately fail!
    alex_cookie = client.cookies.get("brickfit_session")
    with TestClient(main_mod.app) as admin_client:
        # Admin uses a recovery code since we are in same 30s TOTP window
        rl = admin_client.post("/api/auth/login", json={"username": "admin", "password": "StrongBrickPassword!1"})
        rt = admin_client.post("/api/auth/login/totp", json={"challenge_token": rl.json()["challenge_token"], "code": _codes[0], "use_recovery": True})
        assert rt.status_code == 200
        a_csrf = rt.json()["csrf_token"]
        rtog = admin_client.post(f"/api/admin/users/{alex_id}/toggle-active", headers={"X-CSRF-Token": a_csrf})
        assert rtog.status_code == 200
        assert rtog.json()["is_active"] is False

    # Alex's existing session is immediately invalidated
    client.cookies.set("brickfit_session", alex_cookie)
    assert client.get("/api/config").status_code == 401


def test_account_lockout_on_repeated_bad_passwords(isolated_client):
    client, _mgr = isolated_client
    _secret, csrf, _codes = _complete_admin_setup(client)
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})

    for i in range(5):
        r = client.post("/api/auth/login", json={"username": "admin", "password": f"WrongPassword!{i}"})
        assert r.status_code == 401
    # 6th attempt hits progressive account lockout -> 429
    r_lock = client.post("/api/auth/login", json={"username": "admin", "password": "StrongBrickPassword!1"})
    assert r_lock.status_code == 429
    assert "retry-after" in r_lock.headers


def test_upload_and_piece_caps(isolated_client):
    client, _mgr = isolated_client
    _secret, csrf, _codes = _complete_admin_setup(client)
    r_big = client.post(
        "/api/plates/pack",
        json={"items": [{"part_id": "3001", "color_code": 4, "quantity": 500}, {"part_id": "3002", "color_code": 1, "quantity": 500}, {"part_id": "3003", "color_code": 2, "quantity": 1}]},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_big.status_code == 413
