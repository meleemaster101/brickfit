"""Hardened authentication, TOTP 2FA (encrypted at rest + replay prevention), invite-only registration,
revocable server-side sessions, CSRF protection, rate limiting, and audit logging for BrickFit.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyotp
import qrcode
import qrcode.image.svg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import Fernet

from .config import (
    AUTH_DB_PATH,
    SECRET_KEY_PATH,
    SESSION_IDLE_HOURS,
    SESSION_MAX_DAYS,
    SETUP_TOKEN,
)

logger = logging.getLogger("brickfit.auth")

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,40}$")
_RECOVERY_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # unambiguous, no 0/O/1/I
_VALID_ROLES = {"admin", "user"}
_CHALLENGE_TTL_SEC = 600  # 10 min for TOTP setup/login step 2

# OWASP-recommended Argon2id parameters
_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)
# Precomputed dummy hash so non-existent usernames still pay Argon2id cost
_DUMMY_HASH = _HASHER.hash("brickfit-dummy-constant-time-check-!9")


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalize_code(code: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", (code or "")).upper()


def _load_or_create_secret(secret_path: Path) -> bytes:
    env_key = os.environ.get("BRICKFIT_SECRET_KEY", "").strip()
    if env_key:
        return hashlib.sha256(env_key.encode("utf-8")).digest()
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    if secret_path.exists():
        raw = secret_path.read_text(encoding="utf-8").strip()
        if raw:
            return hashlib.sha256(raw.encode("utf-8")).digest()
    generated = secrets.token_hex(32)
    fd = os.open(str(secret_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, generated.encode("utf-8"))
    finally:
        os.close(fd)
    logger.warning(
        "BRICKFIT_SECRET_KEY is unset; generated persistent key at %s (mode 0600). "
        "Set BRICKFIT_SECRET_KEY explicitly in production.",
        secret_path,
    )
    return hashlib.sha256(generated.encode("utf-8")).digest()


def validate_username(username: str) -> str:
    u = (username or "").strip()
    if not _USERNAME_RE.match(u):
        raise ValueError("Username must be 3–40 characters using letters, numbers, '.', '_', or '-'.")
    return u


def validate_password(password: str, username: str = "") -> str:
    pw = password or ""
    if len(pw) < 12:
        raise ValueError("Password must be at least 12 characters long.")
    if len(pw) > 128:
        raise ValueError("Password must be at most 128 characters long.")
    if username and pw.lower() == username.strip().lower():
        raise ValueError("Password must not match your username.")
    classes = sum(
        [
            any(c.islower() for c in pw),
            any(c.isupper() for c in pw),
            any(c.isdigit() for c in pw),
            any(not c.isalnum() for c in pw),
        ]
    )
    if classes < 2 and len(pw) < 16:
        raise ValueError("Use at least 2 character types (letters, numbers, symbols) or a 16+ char passphrase.")
    return pw


def make_qr_svg_data_url(otpauth_uri: str) -> str:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
        image_factory=qrcode.image.svg.SvgPathImage,
    )
    qr.add_data(otpauth_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#17191C", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


@dataclass
class AuthContext:
    user: dict[str, Any]
    session_token_hash: str
    csrf_token: str


class RateLimitError(Exception):
    def __init__(self, message: str, retry_after: int = 60) -> None:
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


class SlidingWindowLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, bucket: str, key: str, max_hits: int, window_sec: float) -> None:
        now = time.monotonic()
        cutoff = now - window_sec
        with self._lock:
            dq = self._hits[(bucket, key)]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= max_hits:
                retry = int(max(1, window_sec - (now - dq[0])))
                raise RateLimitError("Too many requests. Please wait before trying again.", retry_after=retry)
            dq.append(now)

    def reset_all(self) -> None:
        with self._lock:
            self._hits.clear()


class AuthManager:
    """SQLite-backed Argon2id + mandatory TOTP + invite-only auth manager."""

    def __init__(
        self,
        db_path: Path = AUTH_DB_PATH,
        secret_path: Path = SECRET_KEY_PATH,
    ) -> None:
        self.db_path = db_path
        self.secret_path = secret_path
        self._lock = threading.RLock()
        self._secret: bytes | None = None
        self._fernet: Fernet | None = None
        self.limiter = SlidingWindowLimiter()
        self._initialized = False

    def initialize(self, force: bool = False) -> None:
        with self._lock:
            if self._initialized and not force:
                return
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._secret = _load_or_create_secret(self.secret_path)
            fkey = base64.urlsafe_b64encode(hashlib.sha256(b"brickfit-totp-v1:" + self._secret).digest())
            self._fernet = Fernet(fkey)
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT NOT NULL,
                        username_lower TEXT NOT NULL UNIQUE,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
                        totp_secret_enc TEXT NOT NULL,
                        totp_enabled INTEGER NOT NULL DEFAULT 1,
                        last_totp_step INTEGER NOT NULL DEFAULT 0,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        failed_attempts INTEGER NOT NULL DEFAULT 0,
                        locked_until REAL NOT NULL DEFAULT 0,
                        created_at REAL NOT NULL,
                        last_login_at REAL
                    );

                    CREATE TABLE IF NOT EXISTS recovery_codes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        code_hmac TEXT NOT NULL,
                        used_at REAL
                    );
                    CREATE INDEX IF NOT EXISTS idx_recovery_user ON recovery_codes(user_id);

                    CREATE TABLE IF NOT EXISTS sessions (
                        token_hash TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        csrf_token TEXT NOT NULL,
                        ip_address TEXT NOT NULL,
                        user_agent TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        last_seen_at REAL NOT NULL,
                        expires_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

                    CREATE TABLE IF NOT EXISTS pending_challenges (
                        token_hash TEXT PRIMARY KEY,
                        kind TEXT NOT NULL CHECK (kind IN ('login_totp', 'setup_admin', 'invite_enroll')),
                        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                        invite_id INTEGER REFERENCES invites(id) ON DELETE CASCADE,
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        ip_address TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        expires_at REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS invites (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        token_hash TEXT NOT NULL UNIQUE,
                        role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
                        label TEXT NOT NULL DEFAULT '',
                        created_by TEXT NOT NULL DEFAULT 'system',
                        created_at REAL NOT NULL,
                        expires_at REAL NOT NULL,
                        used_by TEXT,
                        used_at REAL,
                        revoked_at REAL
                    );

                    CREATE TABLE IF NOT EXISTS audit_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        event TEXT NOT NULL,
                        actor_username TEXT NOT NULL DEFAULT '',
                        target TEXT NOT NULL DEFAULT '',
                        ip_address TEXT NOT NULL DEFAULT '',
                        detail TEXT NOT NULL DEFAULT ''
                    );
                    CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts DESC);
                    """
                )
                conn.commit()
            finally:
                conn.close()
            self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 10000")
        return conn

    def _encrypt_secret(self, plain_b32: str) -> str:
        assert self._fernet is not None
        return self._fernet.encrypt(plain_b32.encode("utf-8")).decode("ascii")

    def _decrypt_secret(self, token: str) -> str:
        assert self._fernet is not None
        return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")

    def _hash_recovery_code(self, user_id: int, code: str) -> str:
        assert self._secret is not None
        norm = _normalize_code(code)
        msg = f"{user_id}:{norm}".encode("utf-8")
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def _generate_recovery_codes(self, conn: sqlite3.Connection, user_id: int, count: int = 10) -> list[str]:
        conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
        codes: list[str] = []
        for _ in range(count):
            raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(12))
            formatted = f"{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"
            code_hmac = self._hash_recovery_code(user_id, raw)
            conn.execute(
                "INSERT INTO recovery_codes (user_id, code_hmac, used_at) VALUES (?, ?, NULL)",
                (user_id, code_hmac),
            )
            codes.append(formatted)
        return codes

    def _audit(
        self,
        conn: sqlite3.Connection,
        event: str,
        actor: str = "",
        target: str = "",
        ip: str = "",
        detail: str = "",
    ) -> None:
        conn.execute(
            "INSERT INTO audit_log (ts, event, actor_username, target, ip_address, detail) VALUES (?, ?, ?, ?, ?, ?)",
            (time.time(), event, actor[:64], target[:128], ip[:64], detail[:300]),
        )

    def _prune_expired(self, conn: sqlite3.Connection, now: float) -> None:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        conn.execute("DELETE FROM pending_challenges WHERE expires_at <= ?", (now,))

    def _verify_password(self, stored_hash: str, password: str) -> bool:
        try:
            return _HASHER.verify(stored_hash, password)
        except (VerifyMismatchError, InvalidHashError):
            return False

    def _check_totp_step(self, secret_b32: str, code: str, last_step: int) -> int | None:
        """Verify 6-digit TOTP with valid_window=1 and reject any replayed time step."""
        norm = _normalize_code(code)
        if len(norm) != 6 or not norm.isdigit():
            return None
        totp = pyotp.TOTP(secret_b32)
        now_step = int(time.time() // 30)
        for offset in (0, -1, 1):
            step = now_step + offset
            expected = totp.at(step * 30)
            if hmac.compare_digest(expected, norm):
                if step <= last_step:
                    return -1  # explicitly signal replay
                return step
        return None

    def _create_session(
        self, conn: sqlite3.Connection, user_id: int, ip: str, user_agent: str
    ) -> tuple[str, str]:
        now = time.time()
        raw_token = secrets.token_urlsafe(32)
        tok_hash = _sha256_hex(raw_token)
        csrf_token = secrets.token_urlsafe(24)
        expires_at = now + SESSION_MAX_DAYS * 86400.0
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, csrf_token, ip_address, user_agent, created_at, last_seen_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (tok_hash, user_id, csrf_token, ip[:64], user_agent[:240], now, now, expires_at),
        )
        return raw_token, csrf_token

    def _record_failure(self, conn: sqlite3.Connection, user_row: sqlite3.Row, ip: str, reason: str) -> None:
        now = time.time()
        fails = int(user_row["failed_attempts"]) + 1
        lock_sec = 0.0
        if fails >= 9:
            lock_sec = 900.0  # 15 min
        elif fails >= 7:
            lock_sec = 300.0  # 5 min
        elif fails >= 5:
            lock_sec = 60.0   # 1 min
        locked_until = max(float(user_row["locked_until"]), now + lock_sec) if lock_sec > 0 else float(user_row["locked_until"])
        conn.execute(
            "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
            (fails, locked_until, user_row["id"]),
        )
        self._audit(conn, "auth_failure", user_row["username"], user_row["username"], ip, f"{reason} (count={fails})")

    def _ensure_not_locked(self, user_row: sqlite3.Row) -> None:
        now = time.time()
        locked_until = float(user_row["locked_until"])
        if locked_until > now:
            retry = int(max(1, locked_until - now))
            raise RateLimitError(
                f"Account temporarily locked after repeated failures. Retry in {retry}s.",
                retry_after=retry,
            )

    def _get_setup_token(self) -> str:
        # Read dynamically so tests can set BRICKFIT_SETUP_TOKEN via monkeypatch
        val = os.environ.get("BRICKFIT_SETUP_TOKEN", SETUP_TOKEN)
        return (val or "").strip()

    def needs_setup(self) -> bool:
        self.initialize()
        conn = self._connect()
        try:
            cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            return cnt == 0
        finally:
            conn.close()

    def setup_token_required(self) -> bool:
        return bool(self._get_setup_token())

    def get_session(self, raw_token: str | None) -> AuthContext | None:
        if not raw_token:
            return None
        self.initialize()
        tok_hash = _sha256_hex(raw_token)
        now = time.time()
        idle_cutoff = now - SESSION_IDLE_HOURS * 3600.0
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    """
                    SELECT s.token_hash, s.csrf_token, s.last_seen_at, s.expires_at,
                           u.id, u.username, u.role, u.is_active
                    FROM sessions s
                    JOIN users u ON u.id = s.user_id
                    WHERE s.token_hash = ?
                    """,
                    (tok_hash,),
                ).fetchone()
                if row is None:
                    return None
                if (
                    int(row["is_active"]) != 1
                    or float(row["expires_at"]) <= now
                    or float(row["last_seen_at"]) <= idle_cutoff
                ):
                    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (tok_hash,))
                    conn.commit()
                    return None
                conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (now, tok_hash))
                conn.commit()
                return AuthContext(
                    user={"id": row["id"], "username": row["username"], "role": row["role"]},
                    session_token_hash=row["token_hash"],
                    csrf_token=row["csrf_token"],
                )
            finally:
                conn.close()

    # ---------------- First-Run Admin Setup ----------------

    def start_setup(self, username: str, password: str, setup_token: str | None, ip: str) -> dict[str, Any]:
        self.initialize()
        self.limiter.check("auth_setup", ip, max_hits=10, window_sec=900)
        required_tok = self._get_setup_token()
        if required_tok:
            if not setup_token or not hmac.compare_digest(required_tok, setup_token.strip()):
                raise AuthError("Invalid setup token.", status_code=403)
        uname = validate_username(username)
        pw = validate_password(password, uname)
        pw_hash = _HASHER.hash(pw)
        totp_secret = pyotp.random_base32()
        uri = pyotp.TOTP(totp_secret).provisioning_uri(name=uname, issuer_name="BrickFit")
        challenge_raw = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                self._prune_expired(conn, now)
                if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
                    raise AuthError("Initial admin setup has already been completed.", status_code=409)
                payload = {
                    "username": uname,
                    "password_hash": pw_hash,
                    "totp_secret_enc": self._encrypt_secret(totp_secret),
                }
                conn.execute(
                    """
                    INSERT INTO pending_challenges (token_hash, kind, user_id, invite_id, payload_json, ip_address, created_at, expires_at)
                    VALUES (?, 'setup_admin', NULL, NULL, ?, ?, ?, ?)
                    """,
                    (_sha256_hex(challenge_raw), json.dumps(payload), ip[:64], now, now + _CHALLENGE_TTL_SEC),
                )
                conn.commit()
            finally:
                conn.close()
        return {
            "challenge_token": challenge_raw,
            "totp_secret": totp_secret,
            "otpauth_uri": uri,
            "qr_svg_data_url": make_qr_svg_data_url(uri),
        }

    def complete_setup(self, challenge_token: str, totp_code: str, ip: str, user_agent: str) -> dict[str, Any]:
        self.initialize()
        self.limiter.check("auth_totp", ip, max_hits=12, window_sec=900)
        ch_hash = _sha256_hex(challenge_token or "")
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                self._prune_expired(conn, now)
                if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
                    conn.rollback()
                    raise AuthError("Initial admin setup has already been completed.", status_code=409)
                ch = conn.execute(
                    "SELECT * FROM pending_challenges WHERE token_hash = ? AND kind = 'setup_admin'",
                    (ch_hash,),
                ).fetchone()
                if ch is None:
                    conn.rollback()
                    raise AuthError("Setup session expired or invalid. Please start again.", status_code=401)
                payload = json.loads(ch["payload_json"])
                secret_b32 = self._decrypt_secret(payload["totp_secret_enc"])
                step = self._check_totp_step(secret_b32, totp_code, 0)
                if step is None or step < 0:
                    conn.rollback()
                    raise AuthError("Invalid 6-digit authenticator code. Check your clock and try again.", status_code=401)
                cur = conn.execute(
                    """
                    INSERT INTO users (username, username_lower, password_hash, role, totp_secret_enc, totp_enabled, last_totp_step, is_active, created_at, last_login_at)
                    VALUES (?, ?, ?, 'admin', ?, 1, ?, 1, ?, ?)
                    """,
                    (
                        payload["username"],
                        payload["username"].lower(),
                        payload["password_hash"],
                        payload["totp_secret_enc"],
                        step,
                        now,
                        now,
                    ),
                )
                uid = int(cur.lastrowid)
                recovery_codes = self._generate_recovery_codes(conn, uid)
                raw_sess, csrf = self._create_session(conn, uid, ip, user_agent)
                conn.execute("DELETE FROM pending_challenges WHERE token_hash = ?", (ch_hash,))
                self._audit(conn, "admin_setup_completed", payload["username"], payload["username"], ip, "Initial admin created with TOTP")
                conn.commit()
                return {
                    "user": {"id": uid, "username": payload["username"], "role": "admin"},
                    "session_token": raw_sess,
                    "csrf_token": csrf,
                    "recovery_codes": recovery_codes,
                }
            finally:
                conn.close()

    # ---------------- 2-Step Sign In ----------------

    def login_password(self, username: str, password: str, ip: str) -> dict[str, Any]:
        self.initialize()
        self.limiter.check("auth_login", ip, max_hits=10, window_sec=900)
        uname_l = (username or "").strip().lower()
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                self._prune_expired(conn, now)
                user_row = conn.execute(
                    "SELECT * FROM users WHERE username_lower = ?", (uname_l,)
                ).fetchone()
                if user_row is None:
                    # Constant-time dummy check
                    self._verify_password(_DUMMY_HASH, password or "")
                    self._audit(conn, "login_failed", uname_l, "", ip, "unknown username")
                    conn.commit()
                    raise AuthError("Invalid username or password.", status_code=401)
                self._ensure_not_locked(user_row)
                if int(user_row["is_active"]) != 1:
                    self._verify_password(user_row["password_hash"], password or "")
                    self._audit(conn, "login_blocked", user_row["username"], user_row["username"], ip, "account disabled")
                    conn.commit()
                    raise AuthError("Account is disabled. Contact your administrator.", status_code=403)
                if not self._verify_password(user_row["password_hash"], password or ""):
                    self._record_failure(conn, user_row, ip, "invalid password")
                    conn.commit()
                    raise AuthError("Invalid username or password.", status_code=401)

                challenge_raw = secrets.token_urlsafe(32)
                conn.execute(
                    """
                    INSERT INTO pending_challenges (token_hash, kind, user_id, invite_id, payload_json, ip_address, created_at, expires_at)
                    VALUES (?, 'login_totp', ?, NULL, '{}', ?, ?, ?)
                    """,
                    (_sha256_hex(challenge_raw), user_row["id"], ip[:64], now, now + 300),
                )
                conn.commit()
                return {"challenge_token": challenge_raw, "username": user_row["username"]}
            finally:
                conn.close()

    def login_totp(
        self, challenge_token: str, code: str, use_recovery: bool, ip: str, user_agent: str
    ) -> dict[str, Any]:
        self.initialize()
        self.limiter.check("auth_totp", ip, max_hits=12, window_sec=900)
        ch_hash = _sha256_hex(challenge_token or "")
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                self._prune_expired(conn, now)
                ch = conn.execute(
                    "SELECT * FROM pending_challenges WHERE token_hash = ? AND kind = 'login_totp'",
                    (ch_hash,),
                ).fetchone()
                if ch is None:
                    conn.rollback()
                    raise AuthError("Verification session expired. Please sign in again.", status_code=401)
                user_row = conn.execute("SELECT * FROM users WHERE id = ?", (ch["user_id"],)).fetchone()
                if user_row is None or int(user_row["is_active"]) != 1:
                    conn.execute("DELETE FROM pending_challenges WHERE token_hash = ?", (ch_hash,))
                    conn.commit()
                    raise AuthError("Account is disabled or no longer exists.", status_code=403)
                try:
                    self._ensure_not_locked(user_row)
                except RateLimitError:
                    conn.rollback()
                    raise

                remaining_recovery: int | None = None
                if use_recovery:
                    rec_hmac = self._hash_recovery_code(user_row["id"], code)
                    rec_row = conn.execute(
                        "SELECT id FROM recovery_codes WHERE user_id = ? AND code_hmac = ? AND used_at IS NULL",
                        (user_row["id"], rec_hmac),
                    ).fetchone()
                    if rec_row is None:
                        self._record_failure(conn, user_row, ip, "invalid recovery code")
                        conn.commit()
                        raise AuthError("Invalid or already-used recovery code.", status_code=401)
                    conn.execute("UPDATE recovery_codes SET used_at = ? WHERE id = ?", (now, rec_row["id"]))
                    remaining_recovery = conn.execute(
                        "SELECT COUNT(*) FROM recovery_codes WHERE user_id = ? AND used_at IS NULL",
                        (user_row["id"],),
                    ).fetchone()[0]
                    self._audit(
                        conn,
                        "recovery_code_used",
                        user_row["username"],
                        user_row["username"],
                        ip,
                        f"{remaining_recovery} remaining",
                    )
                else:
                    secret_b32 = self._decrypt_secret(user_row["totp_secret_enc"])
                    step = self._check_totp_step(secret_b32, code, int(user_row["last_totp_step"]))
                    if step == -1:
                        self._record_failure(conn, user_row, ip, "replayed TOTP code")
                        conn.commit()
                        raise AuthError("That code was already used. Wait for the next 30-second code.", status_code=401)
                    if step is None:
                        self._record_failure(conn, user_row, ip, "invalid TOTP code")
                        conn.commit()
                        raise AuthError("Invalid 6-digit authenticator code.", status_code=401)
                    conn.execute("UPDATE users SET last_totp_step = ? WHERE id = ?", (step, user_row["id"]))

                conn.execute(
                    "UPDATE users SET failed_attempts = 0, locked_until = 0, last_login_at = ? WHERE id = ?",
                    (now, user_row["id"]),
                )
                conn.execute("DELETE FROM pending_challenges WHERE token_hash = ?", (ch_hash,))
                raw_sess, csrf = self._create_session(conn, user_row["id"], ip, user_agent)
                self._audit(conn, "login_success", user_row["username"], user_row["username"], ip, "recovery" if use_recovery else "totp")
                conn.commit()
                return {
                    "user": {"id": user_row["id"], "username": user_row["username"], "role": user_row["role"]},
                    "session_token": raw_sess,
                    "csrf_token": csrf,
                    "remaining_recovery_codes": remaining_recovery,
                }
            finally:
                conn.close()

    # ---------------- Invite-Only Onboarding ----------------

    def create_invite(
        self, role: str = "user", label: str = "", expires_hours: int = 24, created_by: str = "admin", ip: str = ""
    ) -> dict[str, Any]:
        self.initialize()
        if role not in _VALID_ROLES:
            raise ValueError("Role must be 'user' or 'admin'.")
        hours = max(1, min(720, int(expires_hours)))
        raw_token = secrets.token_urlsafe(24)
        now = time.time()
        expires_at = now + hours * 3600.0
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO invites (token_hash, role, label, created_by, created_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (_sha256_hex(raw_token), role, (label or "").strip()[:80], created_by, now, expires_at),
                )
                inv_id = int(cur.lastrowid)
                self._audit(conn, "invite_created", created_by, f"invite:{inv_id}", ip, f"role={role}, label={label[:40]}")
                conn.commit()
                row = conn.execute("SELECT * FROM invites WHERE id = ?", (inv_id,)).fetchone()
                return {
                    "invite": self._format_invite(row),
                    "invite_token": raw_token,
                }
            finally:
                conn.close()

    def _validate_invite_row(self, conn: sqlite3.Connection, invite_token: str) -> sqlite3.Row:
        tok_hash = _sha256_hex((invite_token or "").strip())
        row = conn.execute("SELECT * FROM invites WHERE token_hash = ?", (tok_hash,)).fetchone()
        now = time.time()
        if row is None or row["revoked_at"] is not None or row["used_at"] is not None or float(row["expires_at"]) <= now:
            raise AuthError("Invite link is invalid, expired, revoked, or already used.", status_code=400)
        return row

    def inspect_invite(self, invite_token: str) -> dict[str, Any]:
        self.initialize()
        conn = self._connect()
        try:
            row = self._validate_invite_row(conn, invite_token)
            return {
                "valid": True,
                "role": row["role"],
                "label": row["label"],
                "expires_at": row["expires_at"],
            }
        finally:
            conn.close()

    def start_invite_registration(self, invite_token: str, username: str, password: str, ip: str) -> dict[str, Any]:
        self.initialize()
        self.limiter.check("auth_setup", ip, max_hits=10, window_sec=900)
        uname = validate_username(username)
        pw = validate_password(password, uname)
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                self._prune_expired(conn, now)
                inv = self._validate_invite_row(conn, invite_token)
                if conn.execute("SELECT 1 FROM users WHERE username_lower = ?", (uname.lower(),)).fetchone():
                    raise AuthError("That username is already taken.", status_code=409)
                pw_hash = _HASHER.hash(pw)
                totp_secret = pyotp.random_base32()
                uri = pyotp.TOTP(totp_secret).provisioning_uri(name=uname, issuer_name="BrickFit")
                challenge_raw = secrets.token_urlsafe(32)
                payload = {
                    "username": uname,
                    "password_hash": pw_hash,
                    "totp_secret_enc": self._encrypt_secret(totp_secret),
                    "role": inv["role"],
                }
                conn.execute(
                    """
                    INSERT INTO pending_challenges (token_hash, kind, user_id, invite_id, payload_json, ip_address, created_at, expires_at)
                    VALUES (?, 'invite_enroll', NULL, ?, ?, ?, ?, ?)
                    """,
                    (_sha256_hex(challenge_raw), inv["id"], json.dumps(payload), ip[:64], now, now + _CHALLENGE_TTL_SEC),
                )
                conn.commit()
                return {
                    "challenge_token": challenge_raw,
                    "totp_secret": totp_secret,
                    "otpauth_uri": uri,
                    "qr_svg_data_url": make_qr_svg_data_url(uri),
                    "role": inv["role"],
                }
            finally:
                conn.close()

    def complete_invite_registration(
        self, challenge_token: str, totp_code: str, ip: str, user_agent: str
    ) -> dict[str, Any]:
        self.initialize()
        self.limiter.check("auth_totp", ip, max_hits=12, window_sec=900)
        ch_hash = _sha256_hex(challenge_token or "")
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                self._prune_expired(conn, now)
                ch = conn.execute(
                    "SELECT * FROM pending_challenges WHERE token_hash = ? AND kind = 'invite_enroll'",
                    (ch_hash,),
                ).fetchone()
                if ch is None:
                    conn.rollback()
                    raise AuthError("Registration session expired. Please open your invite again.", status_code=401)
                inv = conn.execute("SELECT * FROM invites WHERE id = ?", (ch["invite_id"],)).fetchone()
                if inv is None or inv["revoked_at"] is not None or inv["used_at"] is not None or float(inv["expires_at"]) <= now:
                    conn.execute("DELETE FROM pending_challenges WHERE token_hash = ?", (ch_hash,))
                    conn.commit()
                    raise AuthError("This invite is no longer valid.", status_code=400)
                payload = json.loads(ch["payload_json"])
                if conn.execute("SELECT 1 FROM users WHERE username_lower = ?", (payload["username"].lower(),)).fetchone():
                    conn.rollback()
                    raise AuthError("That username is already taken.", status_code=409)
                secret_b32 = self._decrypt_secret(payload["totp_secret_enc"])
                step = self._check_totp_step(secret_b32, totp_code, 0)
                if step is None or step < 0:
                    conn.rollback()
                    raise AuthError("Invalid 6-digit authenticator code.", status_code=401)

                cur = conn.execute(
                    """
                    INSERT INTO users (username, username_lower, password_hash, role, totp_secret_enc, totp_enabled, last_totp_step, is_active, created_at, last_login_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, 1, ?, ?)
                    """,
                    (
                        payload["username"],
                        payload["username"].lower(),
                        payload["password_hash"],
                        inv["role"],
                        payload["totp_secret_enc"],
                        step,
                        now,
                        now,
                    ),
                )
                uid = int(cur.lastrowid)
                conn.execute(
                    "UPDATE invites SET used_by = ?, used_at = ? WHERE id = ?",
                    (payload["username"], now, inv["id"]),
                )
                recovery_codes = self._generate_recovery_codes(conn, uid)
                raw_sess, csrf = self._create_session(conn, uid, ip, user_agent)
                conn.execute("DELETE FROM pending_challenges WHERE token_hash = ?", (ch_hash,))
                self._audit(conn, "invite_redeemed", payload["username"], f"invite:{inv['id']}", ip, f"role={inv['role']}")
                conn.commit()
                return {
                    "user": {"id": uid, "username": payload["username"], "role": inv["role"]},
                    "session_token": raw_sess,
                    "csrf_token": csrf,
                    "recovery_codes": recovery_codes,
                }
            finally:
                conn.close()

    # ---------------- Account Self-Service ----------------

    def logout(self, token_hash: str, username: str = "", ip: str = "") -> None:
        self.initialize()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                self._audit(conn, "logout", username, username, ip, "")
                conn.commit()
            finally:
                conn.close()

    def logout_all(self, user_id: int, username: str = "", ip: str = "") -> None:
        self.initialize()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                self._audit(conn, "logout_all", username, username, ip, "all sessions revoked")
                conn.commit()
            finally:
                conn.close()

    def _verify_user_stepup(self, conn: sqlite3.Connection, user_id: int, password: str, totp_code: str, ip: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None or int(row["is_active"]) != 1:
            raise AuthError("Account not available.", status_code=403)
        self._ensure_not_locked(row)
        if not self._verify_password(row["password_hash"], password or ""):
            self._record_failure(conn, row, ip, "step-up wrong password")
            conn.commit()
            raise AuthError("Current password is incorrect.", status_code=401)
        secret_b32 = self._decrypt_secret(row["totp_secret_enc"])
        step = self._check_totp_step(secret_b32, totp_code, int(row["last_totp_step"]))
        if step is None or step < 0:
            self._record_failure(conn, row, ip, "step-up bad totp")
            conn.commit()
            raise AuthError("Invalid or replayed 6-digit authenticator code.", status_code=401)
        conn.execute("UPDATE users SET last_totp_step = ?, failed_attempts = 0, locked_until = 0 WHERE id = ?", (step, user_id))
        return row

    def change_password(
        self, user_id: int, current_password: str, totp_code: str, new_password: str, ip: str, user_agent: str
    ) -> dict[str, Any]:
        self.initialize()
        self.limiter.check("auth_totp", ip, max_hits=12, window_sec=900)
        with self._lock:
            conn = self._connect()
            try:
                row = self._verify_user_stepup(conn, user_id, current_password, totp_code, ip)
                new_pw = validate_password(new_password, row["username"])
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (_HASHER.hash(new_pw), user_id))
                # Rotate all sessions on password change
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                raw_sess, csrf = self._create_session(conn, user_id, ip, user_agent)
                self._audit(conn, "password_changed", row["username"], row["username"], ip, "sessions rotated")
                conn.commit()
                return {"session_token": raw_sess, "csrf_token": csrf}
            finally:
                conn.close()

    def regenerate_recovery_codes(self, user_id: int, password: str, totp_code: str, ip: str) -> list[str]:
        self.initialize()
        self.limiter.check("auth_totp", ip, max_hits=12, window_sec=900)
        with self._lock:
            conn = self._connect()
            try:
                row = self._verify_user_stepup(conn, user_id, password, totp_code, ip)
                codes = self._generate_recovery_codes(conn, user_id)
                self._audit(conn, "recovery_codes_regenerated", row["username"], row["username"], ip, "10 new codes")
                conn.commit()
                return codes
            finally:
                conn.close()

    # ---------------- Admin Operations ----------------

    def _format_invite(self, row: sqlite3.Row) -> dict[str, Any]:
        now = time.time()
        if row["revoked_at"] is not None:
            status = "revoked"
        elif row["used_at"] is not None:
            status = "used"
        elif float(row["expires_at"]) <= now:
            status = "expired"
        else:
            status = "active"
        return {
            "id": row["id"],
            "role": row["role"],
            "label": row["label"],
            "status": status,
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "used_by": row["used_by"],
            "used_at": row["used_at"],
            "revoked_at": row["revoked_at"],
        }

    def list_users(self) -> list[dict[str, Any]]:
        self.initialize()
        now = time.time()
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT u.id, u.username, u.role, u.is_active, u.totp_enabled, u.locked_until,
                       u.created_at, u.last_login_at,
                       (SELECT COUNT(*) FROM sessions s WHERE s.user_id = u.id AND s.expires_at > ?) AS active_sessions,
                       (SELECT COUNT(*) FROM recovery_codes rc WHERE rc.user_id = u.id AND rc.used_at IS NULL) AS recovery_left
                FROM users u
                ORDER BY u.role ASC, u.created_at ASC
                """,
                (now,),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "username": r["username"],
                    "role": r["role"],
                    "is_active": bool(r["is_active"]),
                    "totp_enabled": bool(r["totp_enabled"]),
                    "locked": float(r["locked_until"]) > now,
                    "created_at": r["created_at"],
                    "last_login_at": r["last_login_at"],
                    "active_sessions": int(r["active_sessions"]),
                    "recovery_codes_left": int(r["recovery_left"]),
                }
                for r in rows
            ]
        finally:
            conn.close()

    def list_invites(self) -> list[dict[str, Any]]:
        self.initialize()
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM invites ORDER BY created_at DESC LIMIT 100").fetchall()
            return [self._format_invite(r) for r in rows]
        finally:
            conn.close()

    def list_audit(self, limit: int = 60) -> list[dict[str, Any]]:
        self.initialize()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, ts, event, actor_username, target, ip_address, detail FROM audit_log ORDER BY ts DESC LIMIT ?",
                (max(1, min(200, int(limit))),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def revoke_invite(self, invite_id: int, actor: str, ip: str = "") -> None:
        self.initialize()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "UPDATE invites SET revoked_at = ? WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL",
                    (time.time(), invite_id),
                )
                if cur.rowcount == 0:
                    raise AuthError("Invite not found or already used/revoked.", status_code=404)
                self._audit(conn, "invite_revoked", actor, f"invite:{invite_id}", ip, "")
                conn.commit()
            finally:
                conn.close()

    def toggle_user_active(self, user_id: int, actor: str, ip: str = "") -> dict[str, Any]:
        self.initialize()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                if row is None:
                    raise AuthError("User not found.", status_code=404)
                new_state = 0 if int(row["is_active"]) == 1 else 1
                if new_state == 0 and row["role"] == "admin":
                    admins = conn.execute(
                        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1"
                    ).fetchone()[0]
                    if admins <= 1:
                        raise AuthError("Cannot disable the last active admin account.", status_code=400)
                conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (new_state, user_id))
                if new_state == 0:
                    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                self._audit(
                    conn,
                    "user_enabled" if new_state else "user_disabled",
                    actor,
                    row["username"],
                    ip,
                    "sessions revoked" if not new_state else "",
                )
                conn.commit()
                return {"id": user_id, "username": row["username"], "is_active": bool(new_state)}
            finally:
                conn.close()

    def revoke_user_sessions(self, user_id: int, actor: str, ip: str = "") -> int:
        self.initialize()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
                if row is None:
                    raise AuthError("User not found.", status_code=404)
                cur = conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                self._audit(conn, "sessions_revoked", actor, row["username"], ip, f"count={cur.rowcount}")
                conn.commit()
                return int(cur.rowcount)
            finally:
                conn.close()

    def delete_user(self, user_id: int, actor_id: int, actor: str, ip: str = "") -> None:
        self.initialize()
        if user_id == actor_id:
            raise AuthError("You cannot delete your own account while signed in.", status_code=400)
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                if row is None:
                    raise AuthError("User not found.", status_code=404)
                if row["role"] == "admin" and int(row["is_active"]) == 1:
                    admins = conn.execute(
                        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1"
                    ).fetchone()[0]
                    if admins <= 1:
                        raise AuthError("Cannot delete the last active admin account.", status_code=400)
                conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
                self._audit(conn, "user_deleted", actor, row["username"], ip, f"role={row['role']}")
                conn.commit()
            finally:
                conn.close()

    def reset_user_totp(self, username: str, actor: str = "cli") -> dict[str, Any]:
        """Revoke sessions and issue a replacement invite so a locked-out user can re-enroll safely."""
        self.initialize()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM users WHERE username_lower = ?", (username.strip().lower(),)
                ).fetchone()
                if row is None:
                    raise AuthError(f"User '{username}' not found.", status_code=404)
                role = row["role"]
                old_name = row["username"]
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
                conn.execute("DELETE FROM users WHERE id = ?", (row["id"],))
                self._audit(conn, "user_totp_reset", actor, old_name, "cli", "removed user & issuing re-enroll invite")
                conn.commit()
            finally:
                conn.close()
        return self.create_invite(role=role, label=f"Re-enroll {old_name}", expires_hours=24, created_by=actor, ip="cli")


auth_manager = AuthManager()
