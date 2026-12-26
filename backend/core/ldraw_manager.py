"""Official LDraw Parts Library manager: LDConfig colors, SQLite index, and fast file resolution."""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from .config import (
    AUTO_DOWNLOAD_LDRAW,
    DEFAULT_FILAMENTS_PATH,
    INDEX_DB_PATH,
    LDRAW_DIR,
    LDRAW_DOWNLOAD_URL,
    PART_ALIASES_PATH,
    PRINTERS_PATH,
)

logger = logging.getLogger("brickfit.ldraw")

# Common Rebrickable color ID -> LDraw color code mapping (for CSV/XML imports).
# For standard solid colors, Rebrickable IDs largely match LDraw codes with a few notable diffs.
REBRICKABLE_TO_LDRAW_COLOR: dict[int, int] = {
    0: 0,     # Black
    1: 1,     # Blue
    2: 2,     # Green
    3: 3,     # Dark Turquoise
    4: 4,     # Red
    5: 5,     # Dark Pink
    6: 6,     # Brown
    7: 7,     # Light Gray
    8: 8,     # Dark Gray
    9: 9,     # Light Blue
    10: 10,   # Bright Green
    11: 11,   # Light Turquoise
    12: 12,   # Salmon
    13: 13,   # Pink
    14: 14,   # Yellow
    15: 15,   # White
    17: 17,   # Light Green
    18: 18,   # Light Yellow
    19: 19,   # Tan
    20: 20,   # Light Violet
    22: 22,   # Purple
    23: 23,   # Dark Blue-Violet
    25: 25,   # Orange
    26: 26,   # Magenta
    27: 27,   # Lime
    28: 28,   # Dark Tan
    29: 29,   # Bright Pink
    30: 30,   # Medium Lavender
    31: 31,   # Lavender
    33: 33,   # Trans-Dark Blue
    34: 34,   # Trans-Green
    36: 36,   # Trans-Red
    40: 40,   # Trans-Black / Brown
    41: 41,   # Trans-Light Blue
    42: 42,   # Trans-Neon Green
    46: 46,   # Trans-Yellow
    47: 47,   # Trans-Clear
    57: 57,   # Trans-Neon Orange
    68: 68,   # Very Light Orange
    69: 69,   # Bright Light Blue / Light Purple
    70: 70,   # Reddish Brown
    71: 71,   # Light Bluish Gray
    72: 72,   # Dark Bluish Gray
    73: 73,   # Medium Blue
    74: 74,   # Medium Green
    77: 77,   # Light Pink
    78: 78,   # Light Flesh / Nougat
    84: 84,   # Medium Nougat
    85: 85,   # Dark Purple
    92: 92,   # Flesh / Nougat
    110: 110, # Violet
    112: 112, # Medium Bluish Violet
    115: 115, # Medium Lime
    135: 135, # Pearl Light Gray
    148: 148, # Pearl Dark Gray
    151: 151, # Very Light Bluish Gray
    179: 179, # Flat Silver
    182: 182, # Trans-Orange
    191: 191, # Bright Light Orange
    212: 212, # Bright Light Blue
    226: 226, # Bright Light Yellow
    272: 272, # Dark Blue
    288: 288, # Dark Green
    297: 297, # Pearl Gold
    308: 308, # Dark Brown
    313: 313, # Maersk Blue
    320: 320, # Dark Red
    321: 321, # Dark Azure
    322: 322, # Medium Azure
    323: 323, # Light Aqua
    326: 326, # Yellowish Green
    334: 334, # Chrome Gold
    335: 335, # Sand Red
    351: 351, # Medium Dark Pink
    366: 366, # Earth Orange
    373: 373, # Sand Purple
    378: 378, # Sand Green
    379: 379, # Sand Blue
    383: 383, # Chrome Silver
    450: 450, # Fabuland Brown
    462: 462, # Medium Orange
    484: 484, # Dark Orange
    503: 503, # Very Light Gray
    9999: 71,
}

# BrickLink color ID -> LDraw color code for common colors
BRICKLINK_TO_LDRAW_COLOR: dict[int, int] = {
    1: 15,    # White
    2: 19,    # Tan
    3: 14,    # Yellow
    4: 25,    # Orange
    5: 4,     # Red
    6: 2,     # Green
    7: 1,     # Blue
    8: 6,     # Brown
    9: 7,     # Light Gray
    10: 8,    # Dark Gray
    11: 0,    # Black
    12: 47,   # Trans-Clear
    13: 40,   # Trans-Black
    14: 33,   # Trans-Dark Blue
    15: 41,   # Trans-Light Blue
    17: 36,   # Trans-Red
    19: 46,   # Trans-Yellow
    20: 34,   # Trans-Green
    23: 13,   # Pink
    24: 22,   # Purple
    28: 92,   # Nougat
    34: 27,   # Lime
    36: 10,   # Bright Green
    37: 74,   # Medium Green
    42: 73,   # Medium Blue
    47: 29,   # Dark Pink
    48: 378,  # Sand Green
    55: 379,  # Sand Blue
    59: 320,  # Dark Red
    63: 272,  # Dark Blue
    68: 484,  # Dark Orange
    69: 28,   # Dark Tan
    71: 26,   # Magenta
    80: 288,  # Dark Green
    85: 72,   # Dark Bluish Gray
    86: 71,   # Light Bluish Gray
    88: 70,   # Reddish Brown
    89: 85,   # Dark Purple
    95: 179,  # Flat Silver
    98: 182,  # Trans-Orange
    103: 226, # Bright Light Yellow
    104: 29,  # Bright Pink
    105: 212, # Bright Light Blue
    110: 191, # Bright Light Orange
    115: 297, # Pearl Gold
    120: 308, # Dark Brown
    150: 84,  # Medium Nougat
    152: 323, # Light Aqua
    153: 321, # Dark Azure
    154: 31,  # Lavender
    156: 322, # Medium Azure
    157: 30,  # Medium Lavender
    158: 326, # Yellowish Green
}

_COLOR_LINE_RE = re.compile(
    r"^0\s+!COLOUR\s+(\S+)\s+CODE\s+(\d+)\s+VALUE\s+(#[0-9A-Fa-f]{6})\s+EDGE\s+(#[0-9A-Fa-f]{6})(.*)$"
)
_PATTERN_RE = re.compile(r"^([0-9]+[a-z]?)(?:p[0-9a-z]{2,}|d[0-9a-z]{2,})$", re.IGNORECASE)


def _normalize_ref(ref: str) -> str:
    return ref.strip().replace("\\", "/").lower()


def _humanize_color_name(raw: str) -> str:
    return raw.replace("_", " ").strip()


def _derive_category(name: str, explicit_cat: str) -> str:
    if explicit_cat:
        return explicit_cat.strip()
    if not name:
        return "Other"
    first = name.lstrip("~=|_ ").split(" ", 1)[0].strip()
    return first if first else "Other"


class LDrawManager:
    """Thread-safe manager for the official LDraw parts library and SQLite metadata index."""

    def __init__(self, ldraw_dir: Path = LDRAW_DIR, db_path: Path = INDEX_DB_PATH) -> None:
        self.ldraw_dir = ldraw_dir
        self.db_path = db_path
        self._lock = threading.Lock()
        self._file_map: dict[str, Path] = {}
        self.colors: list[dict[str, Any]] = []
        self.color_by_code: dict[int, dict[str, Any]] = {}
        self.color_by_name: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, str] = {}
        self.popular_rank: dict[str, int] = {}
        self.non_printable_categories: set[str] = set()
        self.non_printable_keywords: list[str] = []
        self.printers: list[dict[str, Any]] = []
        self.printer_by_id: dict[str, dict[str, Any]] = {}
        self.default_filaments: list[dict[str, Any]] = []
        self._parts_count = 0
        self._printable_count = 0
        self._ready = False
        self._static_loaded = False
        self._download_thread: threading.Thread | None = None
        self.ldraw_status: str = "missing"  # ready | downloading | extracting | indexing | missing | error
        self.download_pct: int = 0
        self.ldraw_error: str | None = None

    def _has_ldraw_files(self) -> bool:
        return (self.ldraw_dir / "parts").is_dir() and (self.ldraw_dir / "LDConfig.ldr").is_file()

    def _safe_extract_zip(self, zip_path: Path, target_dir: Path) -> None:
        target_resolved = target_dir.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                dest = (target_resolved / member.filename).resolve()
                if not str(dest).startswith(str(target_resolved) + "/") and dest != target_resolved:
                    raise ValueError(f"Unsafe zip member path blocked: {member.filename}")
            zf.extractall(target_resolved)

    def _download_and_bootstrap_ldraw(self) -> None:
        tmp_zip = self.ldraw_dir.parent / "complete.zip.tmp"
        tmp_dir = self.ldraw_dir.parent / "ldraw_tmp"
        try:
            self.ldraw_dir.parent.mkdir(parents=True, exist_ok=True)
            self.ldraw_status = "downloading"
            self.download_pct = 0
            self.ldraw_error = None
            logger.info("Downloading official LDraw Parts Library from %s ...", LDRAW_DOWNLOAD_URL)
            req = urllib.request.Request(
                LDRAW_DOWNLOAD_URL,
                headers={"User-Agent": "BrickFit/1.0 (+self-hosted)"},
            )
            with urllib.request.urlopen(req, timeout=180) as resp, tmp_zip.open("wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        self.download_pct = min(99, int(downloaded * 100 / total))
            self.download_pct = 100

            self.ldraw_status = "extracting"
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
            tmp_dir.mkdir(parents=True, exist_ok=True)
            logger.info("Extracting LDraw Parts Library safely...")
            self._safe_extract_zip(tmp_zip, tmp_dir)
            tmp_zip.unlink(missing_ok=True)

            nested = tmp_dir / "ldraw"
            src_dir = nested if (nested / "parts").is_dir() else tmp_dir
            if self.ldraw_dir.exists():
                shutil.rmtree(self.ldraw_dir, ignore_errors=True)
            shutil.move(str(src_dir), str(self.ldraw_dir))
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)

            self.ldraw_status = "indexing"
            logger.info("Indexing official LDraw Parts Library into SQLite...")
            with self._lock:
                self._load_colors()
                self._build_file_map()
                self._ensure_sqlite_index()
                self._ready = True
                self.ldraw_status = "ready"
                self.ldraw_error = None
            logger.info("LDraw library ready: %d parts (%d printable).", self._parts_count, self._printable_count)
        except Exception as exc:
            logger.exception("Failed to download or bootstrap LDraw library")
            self.ldraw_status = "error"
            self.ldraw_error = str(exc)
            tmp_zip.unlink(missing_ok=True)
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)

    def trigger_retry_download(self) -> bool:
        with self._lock:
            if self._ready and self.ldraw_status == "ready":
                return False
            if self._download_thread and self._download_thread.is_alive():
                return False
            self.ldraw_status = "downloading"
            self.download_pct = 0
            self.ldraw_error = None
            t = threading.Thread(target=self._download_and_bootstrap_ldraw, name="ldraw-bootstrap", daemon=True)
            self._download_thread = t
            t.start()
            return True

    def initialize(self) -> None:
        with self._lock:
            if not self._static_loaded:
                self._load_static_configs()
                self._static_loaded = True
            if self._ready:
                return
            if self._has_ldraw_files():
                self.ldraw_status = "indexing"
                self._load_colors()
                self._build_file_map()
                self._ensure_sqlite_index()
                self._ready = True
                self.ldraw_status = "ready"
                self.download_pct = 100
                self.ldraw_error = None
                return
            if AUTO_DOWNLOAD_LDRAW:
                if not (self._download_thread and self._download_thread.is_alive()):
                    self.ldraw_status = "downloading"
                    self.download_pct = 0
                    self.ldraw_error = None
                    t = threading.Thread(target=self._download_and_bootstrap_ldraw, name="ldraw-bootstrap", daemon=True)
                    self._download_thread = t
                    t.start()
            else:
                self.ldraw_status = "missing"

    def _load_static_configs(self) -> None:
        if PART_ALIASES_PATH.exists():
            data = json.loads(PART_ALIASES_PATH.read_text(encoding="utf-8"))
            self.aliases = {k.lower(): v.lower() for k, v in data.get("aliases", {}).items()}
            self.popular_rank = {
                pid.lower(): idx + 1 for idx, pid in enumerate(data.get("popular_parts", []))
            }
            self.non_printable_categories = {
                c.lower() for c in data.get("non_printable_categories", [])
            }
            self.non_printable_keywords = [
                kw.lower() for kw in data.get("non_printable_keywords", [])
            ]
        if PRINTERS_PATH.exists():
            self.printers = json.loads(PRINTERS_PATH.read_text(encoding="utf-8"))
            self.printer_by_id = {p["id"]: p for p in self.printers}
        if DEFAULT_FILAMENTS_PATH.exists():
            self.default_filaments = json.loads(DEFAULT_FILAMENTS_PATH.read_text(encoding="utf-8"))

    def _load_colors(self) -> None:
        cfg_path = self.ldraw_dir / "LDConfig.ldr"
        if not cfg_path.exists():
            return
        colors: list[dict[str, Any]] = []
        by_code: dict[int, dict[str, Any]] = {}
        by_name: dict[str, dict[str, Any]] = {}
        for line in cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = _COLOR_LINE_RE.match(line.strip())
            if not m:
                continue
            raw_name, code_s, hex_val, edge_hex, rest = m.groups()
            code = int(code_s)
            if code in (16, 24):
                continue
            alpha_m = re.search(r"\bALPHA\s+(\d+)", rest)
            alpha = int(alpha_m.group(1)) if alpha_m else 255
            material = "solid"
            rest_u = rest.upper()
            if alpha < 255 or raw_name.startswith("Trans_"):
                material = "transparent"
            elif "CHROME" in rest_u or raw_name.startswith("Chrome_"):
                material = "chrome"
            elif "PEARLESCENT" in rest_u or raw_name.startswith("Pearl_"):
                material = "pearl"
            elif "METAL" in rest_u or raw_name.startswith("Metallic_"):
                material = "metallic"
            elif "RUBBER" in rest_u or raw_name.startswith("Rubber_"):
                material = "rubber"
            elif "SPECKLE" in raw_name.upper():
                material = "speckle"
            entry = {
                "code": code,
                "name": _humanize_color_name(raw_name),
                "raw_name": raw_name,
                "hex": hex_val.upper(),
                "edge": edge_hex.upper(),
                "alpha": alpha,
                "material": material,
            }
            colors.append(entry)
            by_code[code] = entry
            by_name[entry["name"].lower()] = entry
            by_name[raw_name.lower()] = entry
        # Put most popular building colors first
        preferred_order = [
            4, 1, 14, 2, 15, 0, 71, 72, 25, 70, 19, 27, 73, 272, 288, 320,
            28, 322, 321, 323, 29, 26, 22, 85, 30, 31, 191, 212, 226, 378, 379,
            308, 484, 84, 92, 179, 297, 326, 10, 13,
        ]
        pref_map = {c: i for i, c in enumerate(preferred_order)}
        colors.sort(key=lambda c: (pref_map.get(c["code"], 9999), c["material"] != "solid", c["code"]))
        self.colors = colors
        self.color_by_code = by_code
        self.color_by_name = by_name

    def _build_file_map(self) -> None:
        """Build exact case-insensitive lookup preserving p/48/ vs p/ paths."""
        file_map: dict[str, Path] = {}
        # Index primitives and subparts carefully with their relative subdirectory keys.
        search_roots = [
            ("p/48", self.ldraw_dir / "p" / "48", "48/"),
            ("p/8", self.ldraw_dir / "p" / "8", "8/"),
            ("p", self.ldraw_dir / "p", ""),
            ("parts/s", self.ldraw_dir / "parts" / "s", "s/"),
            ("parts", self.ldraw_dir / "parts", ""),
        ]
        for label, directory, key_prefix in search_roots:
            if not directory.exists():
                continue
            for entry in directory.iterdir():
                if not entry.is_file() or entry.suffix.lower() != ".dat":
                    continue
                lname = entry.name.lower()
                # Store exact prefixed key (e.g. "48/4-4cyli.dat", "s/3001s01.dat")
                file_map[f"{key_prefix}{lname}"] = entry
                file_map[f"{label}/{lname}"] = entry
                # For bare filename, only set if not already set from higher-priority bucket
                if key_prefix == "":
                    file_map.setdefault(lname, entry)
        self._file_map = file_map

    def resolve_ldraw_file(self, ref: str) -> Path | None:
        """Resolve an LDraw subfile reference preserving exact 48/ vs p/ resolution."""
        key = _normalize_ref(ref)
        if not key:
            return None
        if not key.endswith(".dat"):
            key_dat = key + ".dat"
        else:
            key_dat = key
        p = self._file_map.get(key_dat)
        if p is not None:
            return p
        # Handle "parts/foo.dat" or "p/foo.dat" or "./foo.dat"
        trimmed = key_dat.lstrip("./")
        p = self._file_map.get(trimmed)
        if p is not None:
            return p
        # If reference specifies 48/ or s/ or 8/, do NOT silently fall back to standard p/
        if trimmed.startswith(("48/", "8/", "s/")):
            return None
        # Bare primitive/part lookup
        base = trimmed.rsplit("/", 1)[-1]
        return self._file_map.get(base)

    def _classify_printability(
        self, part_id: str, name: str, category: str
    ) -> tuple[bool, str | None]:
        nl = name.lower()
        cl = category.lower()
        if nl.startswith(("~moved to ", "=moved to ")):
            return False, "Moved alias in LDraw"
        if nl.startswith("_") or cl.startswith("_"):
            return False, "Internal / non-standard LDraw part"
        if cl in self.non_printable_categories:
            return False, f"Non-clutch category: {category}"
        for kw in self.non_printable_keywords:
            if kw in nl:
                return False, f"Non-printable part type ({kw.strip()})"
        if "baseplate" in nl:
            m = re.search(r"(\d+)\s*x\s*(\d+)", nl)
            if m and max(int(m.group(1)), int(m.group(2))) > 48:
                return False, "Oversized baseplate (> 384 mm)"
        if "minifig" in cl or "minifig " in nl:
            return False, "Minifigure element"
        return True, None

    def _parse_part_header(self, path: Path) -> dict[str, Any]:
        part_id = path.stem.lower()
        display_id = path.stem
        name = display_id
        explicit_cat = ""
        keywords: list[str] = []
        moved_to: str | None = None
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as f:
                for i in range(40):
                    line = f.readline()
                    if not line:
                        break
                    s = line.strip()
                    if not s:
                        continue
                    if s.startswith("1 ") or s.startswith("3 ") or s.startswith("4 "):
                        break
                    if i == 0 and s.startswith("0 "):
                        name = s[2:].strip()
                        if name.lower().startswith("~moved to "):
                            moved_to = name.split()[-1].lower().replace(".dat", "")
                    elif s.startswith("0 !CATEGORY "):
                        explicit_cat = s[len("0 !CATEGORY "):].strip()
                    elif s.startswith("0 !KEYWORDS "):
                        keywords.append(s[len("0 !KEYWORDS "):].strip())
                    elif s.startswith("0 Name:"):
                        # Keep stem as part_id
                        pass
        except OSError:
            pass

        category = _derive_category(name, explicit_cat)
        is_patterned = False
        base_part_id: str | None = moved_to

        pm = _PATTERN_RE.match(part_id)
        if pm and not moved_to:
            candidate = pm.group(1).lower()
            if (self.ldraw_dir / "parts" / f"{candidate}.dat").exists():
                is_patterned = True
                base_part_id = candidate
            elif (self.ldraw_dir / "parts" / f"{candidate}b.dat").exists():
                is_patterned = True
                base_part_id = f"{candidate}b"
        elif "with " in name.lower() and "pattern" in name.lower():
            is_patterned = True

        # Exclude subparts/moved aliases/physical color shortcuts
        is_moved = moved_to is not None
        is_printable, reason = self._classify_printability(part_id, name, category)
        if is_moved:
            is_printable = False
            reason = f"Moved to {moved_to}"

        # Exclude very obscure/composite virtual parts (`=`, `~`) from primary browsing
        is_alias_or_sub = name.startswith(("~", "="))
        if is_alias_or_sub and not is_moved:
            is_printable = False
            reason = "Virtual / internal LDraw sub-assembly"

        pop = self.popular_rank.get(part_id, 999999)
        return {
            "part_id": part_id,
            "display_id": display_id,
            "name": name,
            "category": category,
            "keywords": ", ".join(keywords),
            "is_patterned": 1 if is_patterned else 0,
            "base_part_id": base_part_id,
            "is_printable": 1 if is_printable else 0,
            "non_printable_reason": reason,
            "file_path": str(path),
            "popularity_rank": pop,
        }

    def _ensure_sqlite_index(self) -> None:
        parts_dir = self.ldraw_dir / "parts"
        needs_build = not self.db_path.exists()
        if not needs_build:
            try:
                conn = sqlite3.connect(self.db_path)
                cnt = conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0]
                pcnt = conn.execute("SELECT COUNT(*) FROM parts WHERE is_printable = 1").fetchone()[0]
                conn.close()
                if cnt < 1000:
                    needs_build = True
                else:
                    self._parts_count = cnt
                    self._printable_count = pcnt
            except sqlite3.Error:
                needs_build = True

        if not needs_build or not parts_dir.exists():
            return

        if self.db_path.exists():
            self.db_path.unlink()

        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute(
            """
            CREATE TABLE parts (
                part_id TEXT PRIMARY KEY,
                display_id TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                keywords TEXT NOT NULL,
                is_patterned INTEGER NOT NULL,
                base_part_id TEXT,
                is_printable INTEGER NOT NULL,
                non_printable_reason TEXT,
                file_path TEXT NOT NULL,
                popularity_rank INTEGER NOT NULL
            )
            """
        )
        rows = []
        for entry in parts_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".dat":
                meta = self._parse_part_header(entry)
                rows.append(
                    (
                        meta["part_id"],
                        meta["display_id"],
                        meta["name"],
                        meta["category"],
                        meta["keywords"],
                        meta["is_patterned"],
                        meta["base_part_id"],
                        meta["is_printable"],
                        meta["non_printable_reason"],
                        meta["file_path"],
                        meta["popularity_rank"],
                    )
                )
        conn.executemany(
            """
            INSERT OR REPLACE INTO parts (
                part_id, display_id, name, category, keywords,
                is_patterned, base_part_id, is_printable, non_printable_reason,
                file_path, popularity_rank
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.execute("CREATE INDEX idx_parts_cat ON parts(category)")
        conn.execute("CREATE INDEX idx_parts_pop ON parts(popularity_rank, is_patterned)")
        conn.execute("CREATE INDEX idx_parts_print ON parts(is_printable)")
        conn.commit()
        self._parts_count = conn.execute("SELECT COUNT(*) FROM parts").fetchone()[0]
        self._printable_count = conn.execute(
            "SELECT COUNT(*) FROM parts WHERE is_printable = 1"
        ).fetchone()[0]
        conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def get_stats(self) -> dict[str, Any]:
        return {
            "ready": self._ready and self._parts_count > 0,
            "ldraw_status": self.ldraw_status,
            "download_pct": self.download_pct,
            "ldraw_error": self.ldraw_error,
            "parts_count": self._parts_count,
            "printable_count": self._printable_count,
            "colors_count": len(self.colors),
            "printers_count": len(self.printers),
        }

    def get_categories(self, printable_only: bool = True, include_patterned: bool = False) -> list[dict[str, Any]]:
        where = []
        if printable_only:
            where.append("is_printable = 1")
        if not include_patterned:
            where.append("is_patterned = 0")
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT category, COUNT(*) as count FROM parts {clause} "
                "GROUP BY category ORDER BY count DESC, category ASC"
            ).fetchall()
            return [{"name": r["category"], "count": r["count"]} for r in rows]
        finally:
            conn.close()

    def search_parts(
        self,
        q: str = "",
        category: str = "",
        printable_only: bool = True,
        include_patterned: bool = False,
        limit: int = 48,
        offset: int = 0,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if printable_only:
            clauses.append("is_printable = 1")
        if not include_patterned and not q.strip():
            clauses.append("is_patterned = 0")
        elif not include_patterned and q.strip():
            # Allow explicit patterned lookup when user types full id like 3001p01
            if "p" not in q.lower() and "d" not in q.lower():
                clauses.append("is_patterned = 0")
        if category.strip():
            clauses.append("LOWER(category) = LOWER(?)")
            params.append(category.strip())
        q_clean = q.strip().lower()
        order_prefix = ""
        order_params: list[Any] = []
        if q_clean:
            tokens = [t for t in re.split(r"[\s×x]+", q_clean) if t]
            if re.match(r"^[0-9]+[a-z]?$", q_clean):
                clauses.append("(part_id LIKE ? OR name LIKE ? OR keywords LIKE ?)")
                params.extend([f"%{q_clean}%", f"%{q_clean}%", f"%{q_clean}%"])
                order_prefix = (
                    "CASE WHEN part_id = ? THEN 0 "
                    "WHEN part_id LIKE ? THEN 1 "
                    "WHEN popularity_rank < 999999 THEN 2 ELSE 3 END, "
                )
                order_params.extend([q_clean, f"{q_clean}%"])
            else:
                for tok in tokens[:6]:
                    clauses.append("(part_id LIKE ? OR LOWER(name) LIKE ? OR LOWER(keywords) LIKE ? OR LOWER(category) LIKE ?)")
                    like = f"%{tok}%"
                    params.extend([like, like, like, like])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = self._connect()
        try:
            total = conn.execute(
                f"SELECT COUNT(*) FROM parts {where_sql}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT part_id, display_id, name, category, keywords,
                       is_patterned, base_part_id, is_printable,
                       non_printable_reason, popularity_rank
                FROM parts {where_sql}
                ORDER BY {order_prefix}popularity_rank ASC, is_patterned ASC,
                         LENGTH(part_id) ASC, part_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, *order_params, limit, offset],
            ).fetchall()
            items = [dict(r) for r in rows]
            return {"items": items, "total": total, "limit": limit, "offset": offset}
        finally:
            conn.close()

    def get_part_info(self, raw_part_id: str) -> dict[str, Any] | None:
        pid = raw_part_id.strip().lower().replace(".dat", "")
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM parts WHERE part_id = ?", (pid,)).fetchone()
            if row is not None:
                return dict(row)
            # Check alias mapping
            mapped = self.aliases.get(pid)
            if mapped:
                row = conn.execute("SELECT * FROM parts WHERE part_id = ?", (mapped,)).fetchone()
                if row is not None:
                    d = dict(row)
                    d["aliased_from"] = pid
                    return d
            # Try stripping trailing mold variant letter
            base_num = re.sub(r"[a-z]+$", "", pid)
            if base_num and base_num != pid:
                row = conn.execute(
                    "SELECT * FROM parts WHERE part_id = ? OR part_id LIKE ? "
                    "ORDER BY is_patterned ASC, is_printable DESC LIMIT 1",
                    (base_num, f"{base_num}%"),
                ).fetchone()
                if row is not None:
                    d = dict(row)
                    d["aliased_from"] = pid
                    return d
            return None
        finally:
            conn.close()

    def resolve_import_part(self, raw_part_id: str) -> dict[str, Any]:
        """Classify an imported part ID as printable, similar, or unsupported."""
        pid = raw_part_id.strip().lower().replace(".dat", "")
        conn = self._connect()
        try:
            # 1. Exact match
            row = conn.execute("SELECT * FROM parts WHERE part_id = ?", (pid,)).fetchone()
            if row is not None:
                d = dict(row)
                # Follow ~moved to aliases
                if d["base_part_id"] and d["name"].lower().startswith("~moved to "):
                    target = conn.execute(
                        "SELECT * FROM parts WHERE part_id = ?", (d["base_part_id"],)
                    ).fetchone()
                    if target is not None:
                        td = dict(target)
                        if td["is_printable"]:
                            return {
                                "status": "similar",
                                "original_part_id": raw_part_id,
                                "resolved_part_id": td["part_id"],
                                "name": td["name"],
                                "category": td["category"],
                                "reason": f"Moved LDraw alias → {td['part_id']}",
                                "included": True,
                            }
                if d["is_patterned"] and d["base_part_id"]:
                    base_row = conn.execute(
                        "SELECT * FROM parts WHERE part_id = ? AND is_printable = 1",
                        (d["base_part_id"],),
                    ).fetchone()
                    if base_row is not None:
                        bd = dict(base_row)
                        return {
                            "status": "similar",
                            "original_part_id": raw_part_id,
                            "resolved_part_id": bd["part_id"],
                            "name": bd["name"],
                            "category": bd["category"],
                            "reason": f"Printed/patterned part prints as unprinted {bd['part_id']}",
                            "included": True,
                        }
                if d["is_printable"]:
                    return {
                        "status": "printable",
                        "original_part_id": raw_part_id,
                        "resolved_part_id": d["part_id"],
                        "name": d["name"],
                        "category": d["category"],
                        "reason": None,
                        "included": True,
                    }
                return {
                    "status": "unsupported",
                    "original_part_id": raw_part_id,
                    "resolved_part_id": d["part_id"],
                    "name": d["name"],
                    "category": d["category"],
                    "reason": d["non_printable_reason"] or "Not supported for 3D printing",
                    "included": False,
                }

            # 2. Alias / mold variant lookup
            alias_target = self.aliases.get(pid)
            if alias_target:
                row = conn.execute("SELECT * FROM parts WHERE part_id = ?", (alias_target,)).fetchone()
                if row is not None and row["is_printable"]:
                    return {
                        "status": "similar",
                        "original_part_id": raw_part_id,
                        "resolved_part_id": row["part_id"],
                        "name": row["name"],
                        "category": row["category"],
                        "reason": f"Mold/catalog variant prints as {row['part_id']}",
                        "included": True,
                    }

            # 3. Strip Rebrickable print/pattern suffix (e.g. 3001pr0001 -> 3001)
            stripped = re.sub(r"(?:pr|pat|pb|p)\w*$", "", pid)
            if stripped and stripped != pid:
                for cand in (stripped, self.aliases.get(stripped, "")):
                    if not cand:
                        continue
                    row = conn.execute(
                        "SELECT * FROM parts WHERE part_id = ? AND is_printable = 1", (cand,)
                    ).fetchone()
                    if row is not None:
                        return {
                            "status": "similar",
                            "original_part_id": raw_part_id,
                            "resolved_part_id": row["part_id"],
                            "name": row["name"],
                            "category": row["category"],
                            "reason": f"Printed variant prints as plain {row['part_id']}",
                            "included": True,
                        }

            # 4. Strip trailing letter (e.g. 3040a -> 3040b)
            base_num = re.sub(r"[a-z]+$", "", pid)
            if base_num and base_num != pid:
                row = conn.execute(
                    "SELECT * FROM parts WHERE (part_id = ? OR part_id LIKE ?) "
                    "AND is_printable = 1 AND is_patterned = 0 "
                    "ORDER BY popularity_rank ASC, LENGTH(part_id) ASC LIMIT 1",
                    (base_num, f"{base_num}%"),
                ).fetchone()
                if row is not None:
                    return {
                        "status": "similar",
                        "original_part_id": raw_part_id,
                        "resolved_part_id": row["part_id"],
                        "name": row["name"],
                        "category": row["category"],
                        "reason": f"Similar mold prints as {row['part_id']}",
                        "included": True,
                    }

            return {
                "status": "unsupported",
                "original_part_id": raw_part_id,
                "resolved_part_id": None,
                "name": f"Unknown part {raw_part_id}",
                "category": "Unknown",
                "reason": "Part number not found in LDraw library",
                "included": False,
            }
        finally:
            conn.close()

    def get_similar_parts(self, part_id: str, limit: int = 6) -> list[dict[str, Any]]:
        info = self.get_part_info(part_id)
        if not info:
            return []
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT part_id, display_id, name, category, is_patterned, is_printable
                FROM parts
                WHERE category = ? AND part_id != ? AND is_printable = 1 AND is_patterned = 0
                ORDER BY popularity_rank ASC, LENGTH(part_id) ASC, part_id ASC
                LIMIT ?
                """,
                (info["category"], info["part_id"], limit),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def resolve_color(self, color_ref: int | str | None, source: str = "ldraw") -> dict[str, Any]:
        """Resolve an LDraw/Rebrickable/BrickLink color code or name to an LDConfig entry."""
        fallback = self.color_by_code.get(71) or (self.colors[0] if self.colors else {
            "code": 71, "name": "Light Bluish Gray", "hex": "#A0A5A9", "alpha": 255, "material": "solid"
        })
        if color_ref is None or str(color_ref).strip() == "":
            return fallback
        if isinstance(color_ref, str):
            s = color_ref.strip()
            if s.isdigit() or (s.startswith("-") and s[1:].isdigit()):
                color_ref = int(s)
            else:
                found = self.color_by_name.get(s.lower())
                if found:
                    return found
                # Fuzzy substring match
                sl = s.lower()
                for c in self.colors:
                    if sl in c["name"].lower():
                        return c
                return fallback
        code = int(color_ref)
        if source == "rebrickable":
            mapped = REBRICKABLE_TO_LDRAW_COLOR.get(code, code)
            return self.color_by_code.get(mapped, fallback)
        if source == "bricklink":
            mapped = BRICKLINK_TO_LDRAW_COLOR.get(code, code)
            return self.color_by_code.get(mapped, fallback)
        return self.color_by_code.get(code, fallback)


ldraw_manager = LDrawManager()
