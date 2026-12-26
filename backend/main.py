"""BrickFit Web App — Hardened FastAPI backend serving the official LDraw parts library,
13-zone fit engine, .3mf/.stl exporters, and invite-only Argon2id + TOTP authentication.
"""

from __future__ import annotations

import hmac
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.auth import AuthContext, AuthError, RateLimitError, auth_manager
from core.config import (
    ALLOWED_ORIGINS,
    BACKEND_DIR,
    COOKIE_SECURE,
    DEFAULT_FIT_SETTINGS,
    ENABLE_DOCS,
    FIT_PRESETS,
    FIT_SETTINGS_SCHEMA,
    MAX_EXPORT_PIECES,
    MAX_IMPORT_BYTES,
    MAX_STL_BYTES,
    PUBLIC_ORIGIN,
    SESSION_COOKIE_NAME,
    SESSION_MAX_DAYS,
    TRUST_PROXY,
    ZONE_COLORS,
    normalize_fit_settings,
)
from core.exporter_3mf import export_3mf_project
from core.exporter_stl import export_stl_zip, write_binary_stl
from core.filament_matcher import match_filaments
from core.fit_engine import build_compensated_part, encode_mesh_binary
from core.fit_test_generator import generate_fit_test
from core.importer import SAMPLE_PROJECTS, parse_and_classify_import
from core.ldraw_manager import ldraw_manager
from core.ldraw_parser import ldraw_parser
from core.packer import pack_build_plates
from core.refit_engine import REFIT_SAMPLES, refit_manager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    auth_manager.initialize()
    ldraw_manager.initialize()
    yield


app = FastAPI(
    title="BrickFit API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)

# Only enable CORS when explicitly configured (no wildcard origins in production).
if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
        expose_headers=["X-BrickFit-Meta", "Content-Disposition"],
    )


def _client_ip(request: Request) -> str:
    if TRUST_PROXY:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
        xri = request.headers.get("x-real-ip")
        if xri:
            return xri.strip()
    return request.client.host if request.client else "unknown"


def _is_https_request(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    if TRUST_PROXY:
        xfp = request.headers.get("x-forwarded-proto", "")
        if xfp.split(",")[0].strip().lower() == "https":
            return True
    return False


def _cookie_secure_flag(request: Request) -> bool:
    if COOKIE_SECURE == "true":
        return True
    if COOKIE_SECURE == "false":
        return False
    return _is_https_request(request)


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=int(SESSION_MAX_DAYS * 86400),
        httponly=True,
        secure=_cookie_secure_flag(request),
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=_cookie_secure_flag(request),
        samesite="lax",
    )


def _check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if not origin:
        return
    origin_norm = origin.rstrip("/")
    if PUBLIC_ORIGIN and origin_norm == PUBLIC_ORIGIN:
        return
    if ALLOWED_ORIGINS and origin_norm in ALLOWED_ORIGINS:
        return
    parsed = urlparse(origin_norm)
    host_hdr = request.headers.get("x-forwarded-host") if TRUST_PROXY else None
    expected_host = (host_hdr or request.headers.get("host") or "").split(",")[0].strip().lower()
    if parsed.netloc.lower() != expected_host:
        raise HTTPException(status_code=403, detail="Cross-origin request rejected.")


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: blob:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "object-src 'none'; "
        "base-uri 'self'",
    )
    if _is_https_request(request):
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(AuthError)
async def auth_error_handler(_request: Request, exc: AuthError):
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.exception_handler(RateLimitError)
async def rate_limit_handler(_request: Request, exc: RateLimitError):
    return JSONResponse(
        status_code=429,
        content={"detail": str(exc)},
        headers={"Retry-After": str(exc.retry_after)},
    )


@app.exception_handler(ValueError)
async def value_error_handler(_request: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# ---------------- Auth & Readiness Dependencies ----------------

def get_current_user(request: Request) -> AuthContext:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    ctx = auth_manager.get_session(token)
    if ctx is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return ctx


def require_csrf(request: Request, auth: AuthContext = Depends(get_current_user)) -> AuthContext:
    _check_origin(request)
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.headers.get("x-csrf-token", "")
        if not sent or not hmac.compare_digest(sent, auth.csrf_token):
            raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")
    return auth


def require_admin(auth: AuthContext = Depends(get_current_user)) -> AuthContext:
    if auth.user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return auth


def require_admin_csrf(request: Request, auth: AuthContext = Depends(require_csrf)) -> AuthContext:
    if auth.user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return auth


def require_ldraw_ready() -> None:
    if ldraw_manager.ldraw_status != "ready":
        raise HTTPException(
            status_code=503,
            detail=f"LDraw library is {ldraw_manager.ldraw_status} ({ldraw_manager.download_pct}%). Please wait a moment.",
        )


def _safe_slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", s).strip("-") or "brickfit"


# ---------------- Request Models ----------------

class SetupStartRequest(BaseModel):
    setup_token: str | None = None
    username: str
    password: str


class TotpCompleteRequest(BaseModel):
    challenge_token: str
    totp_code: str


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginTotpRequest(BaseModel):
    challenge_token: str
    code: str
    use_recovery: bool = False


class RegisterStartRequest(BaseModel):
    invite_token: str
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    totp_code: str
    new_password: str


class RegenerateRecoveryRequest(BaseModel):
    password: str
    totp_code: str


class CreateInviteRequest(BaseModel):
    role: str = Field(default="user", pattern="^(user|admin)$")
    label: str = Field(default="", max_length=80)
    expires_hours: int = Field(default=24, ge=1, le=720)


class MeshRequest(BaseModel):
    fit_settings: dict[str, float] | None = None
    scale_percent: float = Field(default=100.0, ge=25.0, le=1000.0)


class FitTestRequest(BaseModel):
    mode: str = Field(default="quick", pattern="^(quick|full)$")
    fit_settings: dict[str, float] | None = None
    scale_percent: float = Field(default=100.0, ge=50.0, le=500.0)
    format: str = Field(default="3mf", pattern="^(3mf|stl)$")
    printer_id: str | None = "bambu-p1s"


class ImportTextRequest(BaseModel):
    content: str
    filename: str = "pasted.txt"
    include_spares: bool = False


class PlateItemInput(BaseModel):
    part_id: str
    color_code: int = 71
    quantity: int = Field(default=1, ge=1, le=500)


class CustomBedInput(BaseModel):
    width: float = Field(default=220.0, ge=80.0, le=1000.0)
    depth: float = Field(default=220.0, ge=80.0, le=1000.0)
    name: str = "Custom Printer"
    slicer: str = "orca"


class FilamentInput(BaseModel):
    id: str
    brand: str
    name: str
    material: str = "PLA"
    hex: str
    weight_g: float = 1000.0


class PackPlatesRequest(BaseModel):
    printer_id: str | None = "bambu-p1s"
    custom_bed: CustomBedInput | None = None
    items: list[PlateItemInput]
    fit_settings: dict[str, float] | None = None
    scale_percent: float = Field(default=100.0, ge=25.0, le=1000.0)
    sort_by_color: bool = True
    spacing_mm: float = Field(default=2.5, ge=0.5, le=20.0)
    margin_mm: float = Field(default=4.0, ge=0.0, le=25.0)
    filaments: list[FilamentInput] | None = None
    color_overrides: dict[str, str] | None = None
    project_name: str = "brickfit-project"


class FilamentMatchRequest(BaseModel):
    color_codes: list[int]
    filaments: list[FilamentInput]
    overrides: dict[str, str] | None = None


def _resolve_printer(printer_id: str | None, custom_bed: CustomBedInput | None) -> dict[str, Any]:
    if custom_bed is not None:
        return {
            "id": "custom",
            "brand": "Custom",
            "model": custom_bed.name,
            "slicer": custom_bed.slicer,
            "area": [0.0, 0.0, custom_bed.width, custom_bed.depth],
            "exclude": [],
        }
    if printer_id and printer_id in ldraw_manager.printer_by_id:
        return ldraw_manager.printer_by_id[printer_id]
    if "bambu-p1s" in ldraw_manager.printer_by_id:
        return ldraw_manager.printer_by_id["bambu-p1s"]
    return ldraw_manager.printers[0]


def _prepare_pack_data(req: PackPlatesRequest):
    total_qty = sum(i.quantity for i in req.items)
    if total_qty > MAX_EXPORT_PIECES:
        raise HTTPException(
            status_code=413,
            detail=f"Project exceeds max allowed export size ({MAX_EXPORT_PIECES} pieces).",
        )
    printer = _resolve_printer(req.printer_id, req.custom_bed)
    fit = normalize_fit_settings(req.fit_settings)
    instances: list[dict[str, Any]] = []
    meshes_by_part: dict[str, tuple[Any, Any]] = {}
    meta_cache: dict[str, dict[str, Any]] = {}

    for item in req.items:
        pid = item.part_id.strip().lower()
        if pid not in meta_cache:
            try:
                parsed = ldraw_parser.parse_part(pid)
                verts, faces, _zones, meta = build_compensated_part(
                    parsed, fit_settings=fit, scale_percent=req.scale_percent
                )
            except (FileNotFoundError, ValueError):
                continue
            meta_cache[pid] = meta
            meshes_by_part[parsed.part_id] = (verts, faces)
        meta = meta_cache[pid]
        col = ldraw_manager.resolve_color(item.color_code, source="ldraw")
        dims = meta["dimensions_mm"]
        for _ in range(item.quantity):
            instances.append(
                {
                    "part_id": meta["part_id"],
                    "name": meta["name"],
                    "color_code": col["code"],
                    "color_name": col["name"],
                    "color_hex": col["hex"],
                    "width_mm": max(1.0, float(dims[0])),
                    "depth_mm": max(1.0, float(dims[1])),
                    "height_mm": max(0.5, float(dims[2])),
                    "weight_g": float(meta["estimated_weight_g"]),
                    "time_min": float(meta["estimated_time_min"]),
                    "supports_needed": bool(meta["supports_needed"]),
                    "orientation_note": meta["orientation_note"],
                }
            )

    filaments_dicts = (
        [f.model_dump() for f in req.filaments]
        if req.filaments is not None
        else ldraw_manager.default_filaments
    )
    plan = pack_build_plates(
        printer=printer,
        part_instances=instances,
        sort_by_color=req.sort_by_color,
        spacing_mm=req.spacing_mm,
        margin_mm=req.margin_mm,
        filaments=filaments_dicts,
        color_overrides=req.color_overrides,
    )
    return plan, meshes_by_part, fit


# ---------------- Public Health & Auth Endpoints ----------------

@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "ldraw_ready": ldraw_manager.ldraw_status == "ready",
        "ldraw_status": ldraw_manager.ldraw_status,
        "download_pct": ldraw_manager.download_pct,
    }


@app.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    ctx = auth_manager.get_session(token)
    needs = auth_manager.needs_setup()
    return {
        "authenticated": ctx is not None,
        "needs_setup": needs,
        "setup_token_required": needs and auth_manager.setup_token_required(),
        "user": ctx.user if ctx else None,
        "csrf_token": ctx.csrf_token if ctx else None,
    }


@app.post("/api/auth/setup/start")
def auth_setup_start(req: SetupStartRequest, request: Request) -> dict[str, Any]:
    _check_origin(request)
    return auth_manager.start_setup(req.username, req.password, req.setup_token, _client_ip(request))


@app.post("/api/auth/setup/complete")
def auth_setup_complete(req: TotpCompleteRequest, request: Request) -> Response:
    _check_origin(request)
    ua = request.headers.get("user-agent", "")
    res = auth_manager.complete_setup(req.challenge_token, req.totp_code, _client_ip(request), ua)
    resp = JSONResponse(
        content={
            "user": res["user"],
            "csrf_token": res["csrf_token"],
            "recovery_codes": res["recovery_codes"],
        }
    )
    _set_session_cookie(resp, request, res["session_token"])
    return resp


@app.post("/api/auth/login")
def auth_login(req: LoginRequest, request: Request) -> dict[str, Any]:
    _check_origin(request)
    return auth_manager.login_password(req.username, req.password, _client_ip(request))


@app.post("/api/auth/login/totp")
def auth_login_totp(req: LoginTotpRequest, request: Request) -> Response:
    _check_origin(request)
    ua = request.headers.get("user-agent", "")
    res = auth_manager.login_totp(
        req.challenge_token, req.code, req.use_recovery, _client_ip(request), ua
    )
    resp = JSONResponse(
        content={
            "user": res["user"],
            "csrf_token": res["csrf_token"],
            "remaining_recovery_codes": res["remaining_recovery_codes"],
        }
    )
    _set_session_cookie(resp, request, res["session_token"])
    return resp


@app.get("/api/auth/invite/{token}")
def auth_inspect_invite(token: str) -> dict[str, Any]:
    return auth_manager.inspect_invite(token)


@app.post("/api/auth/register/start")
def auth_register_start(req: RegisterStartRequest, request: Request) -> dict[str, Any]:
    _check_origin(request)
    return auth_manager.start_invite_registration(
        req.invite_token, req.username, req.password, _client_ip(request)
    )


@app.post("/api/auth/register/complete")
def auth_register_complete(req: TotpCompleteRequest, request: Request) -> Response:
    _check_origin(request)
    ua = request.headers.get("user-agent", "")
    res = auth_manager.complete_invite_registration(
        req.challenge_token, req.totp_code, _client_ip(request), ua
    )
    resp = JSONResponse(
        content={
            "user": res["user"],
            "csrf_token": res["csrf_token"],
            "recovery_codes": res["recovery_codes"],
        }
    )
    _set_session_cookie(resp, request, res["session_token"])
    return resp


@app.post("/api/auth/logout")
def auth_logout(request: Request, auth: AuthContext = Depends(require_csrf)) -> Response:
    auth_manager.logout(auth.session_token_hash, auth.user["username"], _client_ip(request))
    resp = JSONResponse(content={"ok": True})
    _clear_session_cookie(resp, request)
    return resp


@app.post("/api/auth/logout-all")
def auth_logout_all(request: Request, auth: AuthContext = Depends(require_csrf)) -> Response:
    auth_manager.logout_all(auth.user["id"], auth.user["username"], _client_ip(request))
    resp = JSONResponse(content={"ok": True})
    _clear_session_cookie(resp, request)
    return resp


@app.post("/api/auth/change-password")
def auth_change_password(
    req: ChangePasswordRequest, request: Request, auth: AuthContext = Depends(require_csrf)
) -> Response:
    ua = request.headers.get("user-agent", "")
    res = auth_manager.change_password(
        auth.user["id"], req.current_password, req.totp_code, req.new_password, _client_ip(request), ua
    )
    resp = JSONResponse(content={"ok": True, "csrf_token": res["csrf_token"]})
    _set_session_cookie(resp, request, res["session_token"])
    return resp


@app.post("/api/auth/recovery-codes/regenerate")
def auth_regen_recovery(
    req: RegenerateRecoveryRequest, request: Request, auth: AuthContext = Depends(require_csrf)
) -> dict[str, Any]:
    codes = auth_manager.regenerate_recovery_codes(
        auth.user["id"], req.password, req.totp_code, _client_ip(request)
    )
    return {"recovery_codes": codes}


# ---------------- Admin Endpoints ----------------

@app.get("/api/admin/overview")
def admin_overview(_auth: AuthContext = Depends(require_admin)) -> dict[str, Any]:
    return {
        "users": auth_manager.list_users(),
        "invites": auth_manager.list_invites(),
        "audit_log": auth_manager.list_audit(60),
        "ldraw": ldraw_manager.get_stats(),
    }


@app.post("/api/admin/invites")
def admin_create_invite(
    req: CreateInviteRequest, request: Request, auth: AuthContext = Depends(require_admin_csrf)
) -> dict[str, Any]:
    return auth_manager.create_invite(
        role=req.role,
        label=req.label,
        expires_hours=req.expires_hours,
        created_by=auth.user["username"],
        ip=_client_ip(request),
    )


@app.delete("/api/admin/invites/{invite_id}")
def admin_revoke_invite(
    invite_id: int, request: Request, auth: AuthContext = Depends(require_admin_csrf)
) -> dict[str, Any]:
    auth_manager.revoke_invite(invite_id, auth.user["username"], _client_ip(request))
    return {"ok": True}


@app.post("/api/admin/users/{user_id}/toggle-active")
def admin_toggle_user(
    user_id: int, request: Request, auth: AuthContext = Depends(require_admin_csrf)
) -> dict[str, Any]:
    return auth_manager.toggle_user_active(user_id, auth.user["username"], _client_ip(request))


@app.post("/api/admin/users/{user_id}/revoke-sessions")
def admin_revoke_sessions(
    user_id: int, request: Request, auth: AuthContext = Depends(require_admin_csrf)
) -> dict[str, Any]:
    cnt = auth_manager.revoke_user_sessions(user_id, auth.user["username"], _client_ip(request))
    return {"revoked": cnt}


@app.delete("/api/admin/users/{user_id}")
def admin_delete_user(
    user_id: int, request: Request, auth: AuthContext = Depends(require_admin_csrf)
) -> dict[str, Any]:
    auth_manager.delete_user(user_id, auth.user["id"], auth.user["username"], _client_ip(request))
    return {"ok": True}


@app.post("/api/admin/ldraw/retry")
def admin_retry_ldraw(_auth: AuthContext = Depends(require_admin_csrf)) -> dict[str, Any]:
    started = ldraw_manager.trigger_retry_download()
    return {"started": started, "ldraw": ldraw_manager.get_stats()}


# ---------------- Protected BrickFit Application Endpoints ----------------

@app.get("/api/config")
def get_config(_auth: AuthContext = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "zone_colors": ZONE_COLORS,
        "fit_settings_schema": FIT_SETTINGS_SCHEMA,
        "default_fit_settings": DEFAULT_FIT_SETTINGS,
        "fit_presets": FIT_PRESETS,
        "colors": ldraw_manager.colors,
        "default_filaments": ldraw_manager.default_filaments,
        "stats": ldraw_manager.get_stats(),
    }


@app.get("/api/printers")
def get_printers(_auth: AuthContext = Depends(get_current_user)) -> dict[str, Any]:
    brands: dict[str, list[dict[str, Any]]] = {}
    for p in ldraw_manager.printers:
        brands.setdefault(p["brand"], []).append(p)
    return {
        "count": len(ldraw_manager.printers),
        "printers": ldraw_manager.printers,
        "brands": [{"brand": b, "printers": plist} for b, plist in brands.items()],
    }


@app.get("/api/parts/categories")
def get_part_categories(
    printable_only: bool = True,
    include_patterned: bool = False,
    _auth: AuthContext = Depends(get_current_user),
) -> dict[str, Any]:
    require_ldraw_ready()
    return {
        "categories": ldraw_manager.get_categories(
            printable_only=printable_only, include_patterned=include_patterned
        )
    }


@app.get("/api/parts")
def list_parts(
    q: str = "",
    category: str = "",
    printable_only: bool = True,
    include_patterned: bool = False,
    limit: int = Query(default=48, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _auth: AuthContext = Depends(get_current_user),
) -> dict[str, Any]:
    require_ldraw_ready()
    return ldraw_manager.search_parts(
        q=q,
        category=category,
        printable_only=printable_only,
        include_patterned=include_patterned,
        limit=limit,
        offset=offset,
    )


@app.get("/api/parts/{part_id}")
def get_part(part_id: str, _auth: AuthContext = Depends(get_current_user)) -> dict[str, Any]:
    require_ldraw_ready()
    info = ldraw_manager.get_part_info(part_id)
    if info is None:
        raise HTTPException(status_code=404, detail=f"Part '{part_id}' not found")
    similar = ldraw_manager.get_similar_parts(info["part_id"], limit=6)
    return {"part": info, "similar": similar}


@app.post("/api/parts/{part_id}/mesh")
def get_part_mesh(
    part_id: str, req: MeshRequest, _auth: AuthContext = Depends(require_csrf)
) -> Response:
    require_ldraw_ready()
    try:
        parsed = ldraw_parser.parse_part(part_id)
        verts, faces, face_zones, meta = build_compensated_part(
            parsed, fit_settings=req.fit_settings, scale_percent=req.scale_percent
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    payload = encode_mesh_binary(verts, faces, face_zones)
    return Response(
        content=payload,
        media_type="application/octet-stream",
        headers={"X-BrickFit-Meta": json.dumps(meta)},
    )


@app.post("/api/parts/{part_id}/export/stl")
def export_single_part_stl(
    part_id: str, req: MeshRequest, auth: AuthContext = Depends(require_csrf)
) -> Response:
    require_ldraw_ready()
    auth_manager.limiter.check("heavy_export", auth.user["username"], max_hits=30, window_sec=60)
    try:
        parsed = ldraw_parser.parse_part(part_id)
        verts, faces, _face_zones, meta = build_compensated_part(
            parsed, fit_settings=req.fit_settings, scale_percent=req.scale_percent
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    stl_bytes = write_binary_stl(verts, faces, f"BrickFit {meta['part_id']} {meta['name']}")
    fname = _safe_slug(f"brickfit-{meta['part_id']}-{int(req.scale_percent)}pct") + ".stl"
    return Response(
        content=stl_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/samples")
def get_samples(_auth: AuthContext = Depends(get_current_user)) -> dict[str, Any]:
    require_ldraw_ready()
    out = []
    for s in SAMPLE_PROJECTS:
        parsed = parse_and_classify_import(s["content"], s["filename"])
        out.append(
            {
                "id": s["id"],
                "name": s["name"],
                "filename": s["filename"],
                "format": s["format"],
                "description": s["description"],
                "summary": parsed["summary"],
                "items": parsed["items"],
            }
        )
    return {"samples": out}


@app.post("/api/import")
async def import_parts(
    file: UploadFile | None = File(default=None),
    content: str | None = Form(default=None),
    filename: str | None = Form(default=None),
    include_spares: bool = Form(default=False),
    _auth: AuthContext = Depends(require_csrf),
) -> dict[str, Any]:
    require_ldraw_ready()
    if file is not None:
        raw = await file.read(MAX_IMPORT_BYTES + 1)
        if len(raw) > MAX_IMPORT_BYTES:
            raise HTTPException(status_code=413, detail="Imported file exceeds 5 MB limit.")
        text = raw.decode("utf-8", errors="ignore")
        fn = file.filename or "upload.txt"
    elif content is not None:
        if len(content.encode("utf-8")) > MAX_IMPORT_BYTES:
            raise HTTPException(status_code=413, detail="Pasted list exceeds 5 MB limit.")
        text = content
        fn = filename or "pasted.txt"
    else:
        raise HTTPException(status_code=400, detail="Provide a file upload or text content")
    if not text.strip():
        raise HTTPException(status_code=400, detail="Imported content is empty")
    return parse_and_classify_import(text, filename=fn, include_spares=include_spares)


@app.post("/api/import/text")
def import_parts_text(
    req: ImportTextRequest, _auth: AuthContext = Depends(require_csrf)
) -> dict[str, Any]:
    require_ldraw_ready()
    if len(req.content.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Pasted list exceeds 5 MB limit.")
    if not req.content.strip():
        raise HTTPException(status_code=400, detail="Imported content is empty")
    return parse_and_classify_import(
        req.content, filename=req.filename, include_spares=req.include_spares
    )


@app.post("/api/fit-test/mesh")
def fit_test_mesh(
    req: FitTestRequest, _auth: AuthContext = Depends(require_csrf)
) -> Response:
    verts, faces, face_zones, meta = generate_fit_test(
        mode=req.mode, fit_settings=req.fit_settings, scale_percent=req.scale_percent
    )
    payload = encode_mesh_binary(verts, faces, face_zones)
    return Response(
        content=payload,
        media_type="application/octet-stream",
        headers={"X-BrickFit-Meta": json.dumps(meta)},
    )


@app.post("/api/fit-test/export")
def fit_test_export(
    req: FitTestRequest, auth: AuthContext = Depends(require_csrf)
) -> Response:
    auth_manager.limiter.check("heavy_export", auth.user["username"], max_hits=30, window_sec=60)
    fit = normalize_fit_settings(req.fit_settings)
    verts, faces, _zones, meta = generate_fit_test(
        mode=req.mode, fit_settings=fit, scale_percent=req.scale_percent
    )
    if req.format == "stl":
        stl_bytes = write_binary_stl(verts, faces, meta["name"])
        fname = f"brickfit-fit-test-{req.mode}-{int(req.scale_percent)}pct.stl"
        return Response(
            content=stl_bytes,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    printer = _resolve_printer(req.printer_id, None)
    dims = meta["dimensions_mm"]
    plan = pack_build_plates(
        printer=printer,
        part_instances=[
            {
                "part_id": meta["part_id"],
                "name": meta["name"],
                "color_code": 71,
                "color_name": "Light Bluish Gray",
                "color_hex": "#2EE6A6",
                "width_mm": dims[0],
                "depth_mm": dims[1],
                "height_mm": dims[2],
                "weight_g": meta["estimated_weight_g"],
                "time_min": meta["estimated_time_min"],
                "supports_needed": False,
                "orientation_note": "Studs up, no supports",
            }
        ],
        sort_by_color=True,
        spacing_mm=2.5,
        margin_mm=4.0,
        filaments=ldraw_manager.default_filaments,
    )
    data = export_3mf_project(
        plate_plan=plan,
        meshes_by_part_id={meta["part_id"]: (verts, faces)},
        fit_settings=fit,
        scale_percent=req.scale_percent,
        project_name=meta["name"],
    )
    fname = f"brickfit-fit-test-{req.mode}-{int(req.scale_percent)}pct.3mf"
    return Response(
        content=data,
        media_type="application/vnd.ms-package.3dmanufacturing-3dmodel+xml",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/plates/pack")
def api_pack_plates(
    req: PackPlatesRequest, _auth: AuthContext = Depends(require_csrf)
) -> dict[str, Any]:
    require_ldraw_ready()
    plan, _meshes, _fit = _prepare_pack_data(req)
    return plan


@app.post("/api/export/3mf")
def api_export_3mf(
    req: PackPlatesRequest, auth: AuthContext = Depends(require_csrf)
) -> Response:
    require_ldraw_ready()
    auth_manager.limiter.check("heavy_export", auth.user["username"], max_hits=30, window_sec=60)
    plan, meshes, fit = _prepare_pack_data(req)
    if not plan["plates"]:
        raise HTTPException(status_code=400, detail="No printable parts fit on the selected build plate")
    data = export_3mf_project(
        plate_plan=plan,
        meshes_by_part_id=meshes,
        fit_settings=fit,
        scale_percent=req.scale_percent,
        project_name=req.project_name,
    )
    fname = _safe_slug(req.project_name) + ".3mf"
    return Response(
        content=data,
        media_type="application/vnd.ms-package.3dmanufacturing-3dmodel+xml",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/export/stl-zip")
def api_export_stl_zip(
    req: PackPlatesRequest, auth: AuthContext = Depends(require_csrf)
) -> Response:
    require_ldraw_ready()
    auth_manager.limiter.check("heavy_export", auth.user["username"], max_hits=30, window_sec=60)
    plan, meshes, fit = _prepare_pack_data(req)
    if not plan["plates"]:
        raise HTTPException(status_code=400, detail="No printable parts to export")
    data = export_stl_zip(
        plate_plan=plan,
        meshes_by_part_id=meshes,
        fit_settings=fit,
        scale_percent=req.scale_percent,
    )
    fname = _safe_slug(req.project_name) + "-stls.zip"
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/filaments/match")
def api_match_filaments(
    req: FilamentMatchRequest, _auth: AuthContext = Depends(require_csrf)
) -> dict[str, Any]:
    colors = [ldraw_manager.resolve_color(cc, source="ldraw") for cc in req.color_codes]
    matches = match_filaments(
        colors=colors,
        filaments=[f.model_dump() for f in req.filaments],
        overrides=req.overrides,
    )
    return {"matches": matches}


@app.get("/api/refit/samples")
def api_refit_samples(_auth: AuthContext = Depends(get_current_user)) -> dict[str, Any]:
    return {"samples": REFIT_SAMPLES}


@app.post("/api/refit/upload")
async def api_refit_upload(
    file: UploadFile | None = File(default=None),
    sample_id: str | None = Form(default=None),
    _auth: AuthContext = Depends(require_csrf),
) -> dict[str, Any]:
    try:
        if sample_id:
            require_ldraw_ready()
            session = refit_manager.ingest_sample(sample_id)
        elif file is not None:
            raw = await file.read(MAX_STL_BYTES + 1)
            if len(raw) > MAX_STL_BYTES:
                raise HTTPException(status_code=413, detail="STL upload exceeds 25 MB limit.")
            if not raw:
                raise HTTPException(status_code=400, detail="Uploaded STL file is empty")
            session = refit_manager.ingest_stl_bytes(raw, file.filename or "upload.stl")
        else:
            raise HTTPException(status_code=400, detail="Provide an STL file or sample_id")
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Failed to parse STL: {exc}") from exc

    _v, _f, _z, meta = refit_manager.compute(session.refit_id)
    return {"refit_id": session.refit_id, "meta": meta}


@app.post("/api/refit/{refit_id}/mesh")
def api_refit_mesh(
    refit_id: str, req: MeshRequest, _auth: AuthContext = Depends(require_csrf)
) -> Response:
    try:
        verts, faces, face_zones, meta = refit_manager.compute(
            refit_id, fit_settings=req.fit_settings, scale_percent=req.scale_percent
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = encode_mesh_binary(verts, faces, face_zones)
    return Response(
        content=payload,
        media_type="application/octet-stream",
        headers={"X-BrickFit-Meta": json.dumps(meta)},
    )


@app.post("/api/refit/{refit_id}/export")
def api_refit_export(
    refit_id: str, req: MeshRequest, auth: AuthContext = Depends(require_csrf)
) -> Response:
    auth_manager.limiter.check("heavy_export", auth.user["username"], max_hits=30, window_sec=60)
    try:
        verts, faces, _face_zones, meta = refit_manager.compute(
            refit_id, fit_settings=req.fit_settings, scale_percent=req.scale_percent
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    stl_bytes = write_binary_stl(verts, faces, f"BrickFit Refit {meta['filename']}")
    stem = Path(meta["filename"]).stem
    fname = _safe_slug(f"{stem}-refit-{int(req.scale_percent)}pct") + ".stl"
    return Response(
        content=stl_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# Serve built Vite SPA from frontend/dist
FRONTEND_DIST = BACKEND_DIR.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if not ENABLE_DOCS and full_path.rstrip("/") in ("docs", "redoc", "openapi.json"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and str(candidate).startswith(str(FRONTEND_DIST.resolve()) + "/") and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
else:
    @app.get("/")
    def root_info():
        return JSONResponse({"service": "BrickFit API", "status": "Frontend not yet built"})
