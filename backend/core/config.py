"""Central configuration, paths, exact 14 ZONE_COLORS, and 13 fit-setting definitions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


BACKEND_DIR = Path(__file__).resolve().parent.parent
# Static catalog/printer JSON shipped inside the image
STATIC_DATA_DIR = BACKEND_DIR / "data"
# Persistent writable volume (LDraw download, SQLite indexes, auth DB, generated secret key)
RUNTIME_DATA_DIR = Path(os.environ.get("BRICKFIT_DATA_DIR", str(STATIC_DATA_DIR))).resolve()
RUNTIME_DATA_DIR.mkdir(parents=True, exist_ok=True)

DATA_DIR = RUNTIME_DATA_DIR
LDRAW_DIR = RUNTIME_DATA_DIR / "ldraw"
INDEX_DB_PATH = RUNTIME_DATA_DIR / "parts_index.sqlite"
AUTH_DB_PATH = RUNTIME_DATA_DIR / "auth.sqlite"
SECRET_KEY_PATH = RUNTIME_DATA_DIR / ".secret_key"
PRINTERS_PATH = STATIC_DATA_DIR / "printers.json"
DEFAULT_FILAMENTS_PATH = STATIC_DATA_DIR / "default_filaments.json"
PART_ALIASES_PATH = STATIC_DATA_DIR / "part_aliases.json"

# Security & runtime configuration (read dynamically so tests/env changes behave cleanly)
TRUST_PROXY: bool = _env_bool("BRICKFIT_TRUST_PROXY", True)
COOKIE_SECURE: str = os.environ.get("BRICKFIT_COOKIE_SECURE", "auto").strip().lower()
PUBLIC_ORIGIN: str = os.environ.get("BRICKFIT_PUBLIC_ORIGIN", "").strip().rstrip("/")
ALLOWED_ORIGINS: list[str] = [
    o.strip().rstrip("/")
    for o in os.environ.get("BRICKFIT_ALLOWED_ORIGINS", "").split(",")
    if o.strip()
]
SETUP_TOKEN: str = os.environ.get("BRICKFIT_SETUP_TOKEN", "").strip()
AUTO_DOWNLOAD_LDRAW: bool = _env_bool("BRICKFIT_AUTO_DOWNLOAD_LDRAW", True)
LDRAW_DOWNLOAD_URL: str = os.environ.get(
    "BRICKFIT_LDRAW_URL", "https://library.ldraw.org/library/updates/complete.zip"
).strip()
SESSION_IDLE_HOURS: float = float(os.environ.get("BRICKFIT_SESSION_IDLE_HOURS", "12"))
SESSION_MAX_DAYS: float = float(os.environ.get("BRICKFIT_SESSION_MAX_DAYS", "7"))
ENABLE_DOCS: bool = _env_bool("BRICKFIT_ENABLE_DOCS", False)
MAX_STL_BYTES: int = int(os.environ.get("BRICKFIT_MAX_STL_BYTES", str(25 * 1024 * 1024)))
MAX_IMPORT_BYTES: int = int(os.environ.get("BRICKFIT_MAX_IMPORT_BYTES", str(5 * 1024 * 1024)))
MAX_EXPORT_PIECES: int = int(os.environ.get("BRICKFIT_MAX_EXPORT_PIECES", "1000"))
SESSION_COOKIE_NAME: str = "brickfit_session"

# Exact LDraw Unit (LDU) to millimeter scale: 1 LDU = 0.4 mm (1 stud pitch = 20 LDU = 8.0 mm)
LDU_TO_MM = 0.4

# Exact 14-entry ZONE_COLORS palette matching BrickFit's viewer.js
ZONE_COLORS: list[str] = [
    "#C5CBD0",  # 0: Neutral / unadjusted base
    "#C91A09",  # 1: Studs
    "#8FA6C8",  # 2: Outer walls
    "#F2B705",  # 3: Inner walls
    "#2FA35B",  # 4: Underside tubes
    "#F37A1F",  # 5: Axles
    "#8E44AD",  # 6: Axle holes
    "#1BB0E0",  # 7: Pins
    "#E0478E",  # 8: Pin holes
    "#8A5A33",  # 9: Bars
    "#B693E8",  # 10: Clips
    "#17A398",  # 11: Balls
    "#2E3F73",  # 12: Ball sockets
    "#A4AE34",  # 13: Hinge fingers
]

ZONE_NEUTRAL = 0
ZONE_STUD = 1
ZONE_OUTER_WALL = 2
ZONE_INNER_WALL = 3
ZONE_UNDERSIDE_TUBE = 4
ZONE_AXLE = 5
ZONE_AXLE_HOLE = 6
ZONE_PIN = 7
ZONE_PIN_HOLE = 8
ZONE_BAR = 9
ZONE_CLIP = 10
ZONE_BALL = 11
ZONE_BALL_SOCKET = 12
ZONE_HINGE_FINGER = 13

FIT_SETTINGS_SCHEMA: list[dict[str, Any]] = [
    {
        "zone_id": ZONE_STUD,
        "key": "studs",
        "name": "Studs",
        "group": "Brick Clutch",
        "default": 0.085,
        "min": -0.15,
        "max": 0.25,
        "step": 0.005,
        "pos_label": "fatter",
        "neg_label": "thinner",
        "help": "Adjusts top stud diameter. Positive makes studs grip tighter inside bricks above.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_OUTER_WALL,
        "key": "outer_walls",
        "name": "Outer walls",
        "group": "Brick Clutch",
        "default": -0.135,
        "min": -0.30,
        "max": 0.10,
        "step": 0.005,
        "pos_label": "fatter",
        "neg_label": "thinner",
        "help": "Moves exterior side walls inward (negative) so adjacent bricks never collide.",
        "mode": "per_side",
    },
    {
        "zone_id": ZONE_INNER_WALL,
        "key": "inner_walls",
        "name": "Inner walls",
        "group": "Brick Clutch",
        "default": 0.015,
        "min": -0.15,
        "max": 0.15,
        "step": 0.005,
        "pos_label": "tighter",
        "neg_label": "looser",
        "help": "Shifts underside cavity walls to tune edge grip on studs beneath.",
        "mode": "per_side",
    },
    {
        "zone_id": ZONE_UNDERSIDE_TUBE,
        "key": "underside_tubes",
        "name": "Underside tubes",
        "group": "Brick Clutch",
        "default": 0.100,
        "min": -0.15,
        "max": 0.25,
        "step": 0.005,
        "pos_label": "fatter",
        "neg_label": "thinner",
        "help": "Changes the diameter of underside anti-stud tubes and center posts.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_AXLE,
        "key": "axles",
        "name": "Axles",
        "group": "Technic",
        "default": 0.040,
        "min": -0.15,
        "max": 0.20,
        "step": 0.005,
        "pos_label": "fatter",
        "neg_label": "thinner",
        "help": "Tunes cross-axle shaft thickness for firm engagement in wheels and gears.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_AXLE_HOLE,
        "key": "axle_holes",
        "name": "Axle holes",
        "group": "Technic",
        "default": 0.220,
        "min": -0.10,
        "max": 0.40,
        "step": 0.005,
        "pos_label": "wider",
        "neg_label": "tighter",
        "help": "Opens up cross-shaped axle bores that FDM printers tend to shrink heavily.",
        "mode": "hole_diameter",
    },
    {
        "zone_id": ZONE_PIN,
        "key": "pins",
        "name": "Pins",
        "group": "Technic",
        "default": -0.070,
        "min": -0.25,
        "max": 0.15,
        "step": 0.005,
        "pos_label": "fatter",
        "neg_label": "thinner",
        "help": "Shrinks male Technic friction/connector pins so they slide in by hand.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_PIN_HOLE,
        "key": "pin_holes",
        "name": "Pin holes",
        "group": "Technic",
        "default": 0.100,
        "min": -0.10,
        "max": 0.30,
        "step": 0.005,
        "pos_label": "wider",
        "neg_label": "tighter",
        "help": "Widens round Technic pin bores for smooth snap and free spin.",
        "mode": "hole_diameter",
    },
    {
        "zone_id": ZONE_BAR,
        "key": "bars",
        "name": "Bars",
        "group": "Connectors & Joints",
        "default": 0.075,
        "min": -0.15,
        "max": 0.25,
        "step": 0.005,
        "pos_label": "fatter",
        "neg_label": "thinner",
        "help": "Adjusts 3.18 mm bars, handles, and rods so clips grab securely.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_CLIP,
        "key": "clips",
        "name": "Clips",
        "group": "Connectors & Joints",
        "default": 0.050,
        "min": -0.15,
        "max": 0.20,
        "step": 0.005,
        "pos_label": "tighter",
        "neg_label": "looser",
        "help": "Tightens or loosens C-clip jaws around 3.18 mm bars.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_BALL,
        "key": "balls",
        "name": "Balls",
        "group": "Connectors & Joints",
        "default": -0.200,
        "min": -0.35,
        "max": 0.10,
        "step": 0.005,
        "pos_label": "bigger",
        "neg_label": "smaller",
        "help": "Shrinks towballs and joint spheres so they snap into sockets without cracking.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_BALL_SOCKET,
        "key": "ball_sockets",
        "name": "Ball sockets",
        "group": "Connectors & Joints",
        "default": 0.050,
        "min": -0.15,
        "max": 0.20,
        "step": 0.005,
        "pos_label": "tighter",
        "neg_label": "looser",
        "help": "Adjusts socket cup clearance for smooth ball-joint friction.",
        "mode": "diameter",
    },
    {
        "zone_id": ZONE_HINGE_FINGER,
        "key": "hinge_fingers",
        "name": "Hinge fingers",
        "group": "Connectors & Joints",
        "default": 0.050,
        "min": -0.15,
        "max": 0.20,
        "step": 0.005,
        "pos_label": "thicker",
        "neg_label": "thinner",
        "help": "Tunes interlocking hinge finger thickness for crisp detent holding.",
        "mode": "diameter",
    },
]

DEFAULT_FIT_SETTINGS: dict[str, float] = {
    item["key"]: float(item["default"]) for item in FIT_SETTINGS_SCHEMA
}

FIT_BY_ZONE_ID: dict[int, dict[str, Any]] = {
    item["zone_id"]: item for item in FIT_SETTINGS_SCHEMA
}

FIT_BY_KEY: dict[str, dict[str, Any]] = {
    item["key"]: item for item in FIT_SETTINGS_SCHEMA
}

# Built-in printer/filament presets
FIT_PRESETS: list[dict[str, Any]] = [
    {
        "id": "bambu-pla",
        "name": "Bambu PLA (Default)",
        "description": "Tuned on Bambu Lab X2D & P1S with Bambu Basic PLA",
        "settings": dict(DEFAULT_FIT_SETTINGS),
    },
    {
        "id": "prusa-pla",
        "name": "Prusa PLA",
        "description": "Slightly relaxed tolerances for Prusa MK4S / CORE One",
        "settings": {
            **DEFAULT_FIT_SETTINGS,
            "studs": 0.070,
            "outer_walls": -0.125,
            "underside_tubes": 0.085,
            "axle_holes": 0.200,
            "pin_holes": 0.090,
        },
    },
    {
        "id": "petg",
        "name": "PETG (Flexible)",
        "description": "Accounts for PETG stringing/swell and softer clip flexion",
        "settings": {
            **DEFAULT_FIT_SETTINGS,
            "studs": 0.060,
            "outer_walls": -0.155,
            "inner_walls": 0.005,
            "underside_tubes": 0.075,
            "axles": 0.020,
            "axle_holes": 0.260,
            "pins": -0.095,
            "pin_holes": 0.130,
            "clips": 0.025,
            "balls": -0.230,
        },
    },
    {
        "id": "raw-nominal",
        "name": "Raw LDraw (0.000 mm)",
        "description": "Zero compensation — nominal CAD dimensions for comparison",
        "settings": {item["key"]: 0.0 for item in FIT_SETTINGS_SCHEMA},
    },
]


def normalize_fit_settings(raw: dict[str, Any] | None) -> dict[str, float]:
    """Return a clean dict with all 13 fit keys clamped to schema bounds."""
    out = dict(DEFAULT_FIT_SETTINGS)
    if not raw:
        return out
    for item in FIT_SETTINGS_SCHEMA:
        key = item["key"]
        if key in raw and raw[key] is not None:
            try:
                val = float(raw[key])
            except (TypeError, ValueError):
                continue
            out[key] = round(max(item["min"], min(item["max"], val)), 4)
    return out


def format_zone_delta(zone_id: int, delta_mm: float) -> str:
    """Format a zone delta matching BrickFit's wording, e.g. '0.085 mm fatter'."""
    spec = FIT_BY_ZONE_ID.get(zone_id)
    if not spec:
        return "Unadjusted"
    if abs(delta_mm) < 1e-6:
        return "0 mm (nominal)"
    word = spec["pos_label"] if delta_mm > 0 else spec["neg_label"]
    mag = f"{abs(delta_mm):.3f}".rstrip("0").rstrip(".")
    return f"{mag} mm {word}"
