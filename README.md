# BrickFit — Self-Hosted 3D-Printed Brick Studio

> [!WARNING]
> **AI-Generated Code & Security Audit Disclosure**
>
> This repository — including the backend geometry and fit-compensation solver, frontend UI, authentication and session layer, and Docker configuration — was **created with AI assistance**. It has **not undergone an independent third-party security audit or penetration test**.
>
> Before exposing a BrickFit instance to the public internet, review the security-critical files yourself ([`backend/core/auth.py`](backend/core/auth.py), [`backend/main.py`](backend/main.py), [`Dockerfile`](Dockerfile), and [`docker-compose.yml`](docker-compose.yml)). For higher-assurance deployments, consider keeping BrickFit behind a VPN (such as Tailscale or WireGuard) or placing an external identity proxy (such as Authelia, Authentik, or Cloudflare Access) in front of it.

## About BrickFit

BrickFit is a self-hosted web studio that turns parts lists (**Rebrickable CSV**, **BrickLink XML**, **LDraw `.ldr`/`.mpd`**, or plain text) and official **LDraw Parts Library (CC BY 4.0)** models into dimensionally compensated, ready-to-slice **Bambu Studio** and **OrcaSlicer** `.3mf` projects and `.stl` archives.

### Key Features

- **Official LDraw Parts Library (CC BY 4.0):** Automatically downloads `complete.zip` (~131 MB) into the persistent `/data` volume on first boot, extracts it with ZipSlip protection, and builds a SQLite search index (~25,000+ indexed `.dat` parts, ~9,000 printable parts, and 320 colors).
- **13-Zone Fit Compensation Engine:** A primitive-aware, BFC-aware LDraw parser and vectorized plane-constraint least-squares vertex solver that independently adjusts **studs**, **outer walls**, **inner walls**, **underside tubes**, **axles**, **axle holes**, **pins**, **pin holes**, **bars**, **clips**, **balls**, **ball sockets**, and **hinge fingers**. Includes built-in presets (*Bambu PLA*, *Prusa PLA*, *PETG*, and *Raw LDraw*).
- **Interactive 3D Fit Zones Viewer:** Streams a compact binary mesh format (`BKFT`) to a Three.js viewer with per-zone color highlighting and live dimensional offset inspection.
- **Calibration Fit Test Generator:** Produces printable test swatches to dial in clutch power and Technic tolerances for each printer and filament.
- **Plate Layout & 122 Printer Profiles:** Color-sorted MaxRects plate packing across 17 printer brands with bed keep-out zones and a 3D build-plate preview.
- **Filament Shelf & CIEDE2000 Matching:** Perceptual color matching between official LDraw colors and the filament spools you own.
- **STL Refit Engine:** Import third-party `.stl` meshes, inspect dimensions, and apply dimensional fit compensation.
- **Built-In Invite-Only Authentication:** Argon2id passwords, mandatory TOTP 2FA, single-use recovery codes, an admin **Users / Invites / Audit Log** UI, and a server-side CLI (`core.auth_cli`).

### Tech Stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, NumPy, SciPy, Trimesh, Pillow, SQLite (`WAL`), `argon2-cffi`, `cryptography` (Fernet), `pyotp`, `qrcode`
- **Frontend:** React 18, TypeScript, Vite 6, Three.js, Lucide icons
- **Packaging:** Multi-stage Docker image (`node:22-slim` → `python:3.12-slim`), non-root runtime user

---

## Security Warnings, Advisories & Architecture

> [!CAUTION]
> BrickFit is provided **"as is"** without warranty. It handles authentication, file uploads, and geometry processing — **do not expose plain HTTP port `8000` directly to the internet** and **do not skip configuring strong random secrets before first boot**.

### Security Advisories

1. **Not Independently Audited:** This codebase has not been professionally audited. Review [`backend/core/auth.py`](backend/core/auth.py) and [`backend/main.py`](backend/main.py) before relying on it for internet-facing exposure, and keep your host OS, Docker Engine, and reverse proxy patched.
2. **Mandatory HTTPS Reverse Proxy & Header-Spoofing Risk:** Keep `BRICKFIT_BIND_HOST=127.0.0.1` (or an internal-only Docker network) behind an HTTPS-terminating reverse proxy. Because `BRICKFIT_TRUST_PROXY=true` and `uvicorn` runs with `--forwarded-allow-ips "*"`, BrickFit trusts `X-Forwarded-For`, `X-Real-IP`, and `X-Forwarded-Proto` for client IP rate limiting, `Secure` cookie flags, and HSTS headers. **Your reverse proxy must overwrite/sanitize these headers from external clients** so attackers cannot spoof their IP address to bypass rate limits.
3. **Protect `BRICKFIT_SECRET_KEY` and Set `BRICKFIT_SETUP_TOKEN`:** Generate strong random values (`openssl rand -hex 32`) before starting the container for the first time.
   - Without `BRICKFIT_SETUP_TOKEN`, the **first visitor** to a fresh public instance can register the administrator account.
   - Losing or rotating `BRICKFIT_SECRET_KEY` permanently invalidates all Fernet-encrypted TOTP secrets and HMAC-SHA256 recovery codes stored in `/data/auth.sqlite`.
4. **In-Memory Rate Limiter & Single-Worker Assumption:** `SlidingWindowLimiter` keeps hit counters in process memory (it resets on container restart and assumes a **single** Uvicorn worker). Progressive account lockouts (5 failed attempts → 1 min, 7 → 5 min, 9+ → 15 min) are persisted in SQLite, **but you should also enable edge/proxy-level rate limiting** (e.g. Nginx `limit_req`, Caddy/Traefik rate limits, Fail2ban, or a WAF) for defense-in-depth against distributed brute force, heavy `.3mf` exports, or STL upload abuse.
5. **External Google Fonts Request (Privacy Note):** [`frontend/index.html`](frontend/index.html) loads the `Archivo` font from Google Fonts (`fonts.googleapis.com` and `fonts.gstatic.com`, permitted in the CSP). If your deployment requires zero third-party network requests, self-host the font files and tighten the `Content-Security-Policy` header in [`backend/main.py`](backend/main.py).
6. **3D-Printed Parts Safety Disclaimer:** 3D-printed bricks are **not certified toys**. FDM prints can snap or delaminate along layer lines, producing small sharp fragments that pose a **choking hazard** for young children. Do not use printed parts in safety-critical or load-bearing applications.

### Built-In Security Controls

- **Password hashing:** Argon2id (`time_cost=3`, `memory_cost=64 MiB`, `parallelism=2`) with constant-time dummy verification for unknown usernames. Policy enforces 12–128 characters and at least 2 character classes (or a 16+ character passphrase).
- **Mandatory TOTP 2FA:** RFC 6238 6-digit codes with Fernet-encrypted secrets at rest (derived from `BRICKFIT_SECRET_KEY`) and per-time-step replay prevention (`last_totp_step`). QR codes are rendered locally as SVG data URLs (never sent to an external QR service).
- **Recovery codes:** 10 single-use 12-character recovery codes per account, stored only as keyed HMAC-SHA256 digests.
- **Revocable server-side sessions:** Stored as SHA-256 token hashes in SQLite (default 12 h idle / 7 d max lifetime) and delivered via `HttpOnly; SameSite=Lax; Secure` cookies (never `localStorage`).
- **CSRF & Origin enforcement:** Every mutating API call requires a matching per-session `X-CSRF-Token` header and passes `Origin`/`Host` validation. Public routes are restricted strictly to `/api/health` and `/api/auth/*`.
- **Invite-only access & audit log:** Public registration is disabled. Only admins can issue single-use, expiring invite links. Authentication and admin actions are recorded in a SQLite audit log.
- **HTTP hardening & disabled API docs:** Sets `Content-Security-Policy`, `Strict-Transport-Security` (over HTTPS), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, and `Cache-Control: no-store` on `/api/*`. Swagger/OpenAPI endpoints (`/docs`, `/redoc`, `/openapi.json`) return `404` unless `BRICKFIT_ENABLE_DOCS=true`.
- **Container & upload hardening:** Non-root container user (`brickfit`, UID `1000`), `cap_drop: [ALL]`, `no-new-privileges:true`, upload/export caps (`25 MiB` STL, `5 MiB` parts-list import, `1000` export pieces), and ZipSlip path-traversal checks when extracting LDraw archives.

---

## First-Time Setup Instructions

### Prerequisites

- **Docker** and **Docker Compose v2** (`docker compose`)
- An **HTTPS-terminating reverse proxy** (Caddy, Nginx, Traefik, etc.) pointing at BrickFit
- At least **1.5 GB of free disk space** (for the Docker image, LDraw download archive, extracted parts library, and SQLite indexes)
- Outbound HTTPS access to `library.ldraw.org` on first boot (for automatic LDraw download)

### Step 1: Clone & Configure `.env`

```bash
git clone https://github.com/meleemaster101/brickfit.git
cd brickfit
cp .env.example .env
chmod 600 .env
```

Generate two independent 64-hex-character secrets:

```bash
openssl rand -hex 32   # use for BRICKFIT_SECRET_KEY
openssl rand -hex 32   # use for BRICKFIT_SETUP_TOKEN
```

Edit `.env` and set at least:

- `BRICKFIT_SECRET_KEY` — required; encrypts TOTP secrets and signs recovery-code HMACs
- `BRICKFIT_SETUP_TOKEN` — strongly recommended; guards the one-time First-Run Admin Setup screen
- `BRICKFIT_PUBLIC_ORIGIN` — your public HTTPS origin, e.g. `https://brickfit.example.com`
- `BRICKFIT_BIND_HOST` — keep `127.0.0.1` so only your local reverse proxy can reach port `8000`

#### Configuration Reference

| Variable | Default | Description |
| --- | --- | --- |
| `BRICKFIT_SECRET_KEY` | *(required in Compose)* | Master secret used to derive the Fernet key for TOTP secrets and HMAC key for recovery codes. Do not lose or rotate without backing up/re-enrolling users. |
| `BRICKFIT_SETUP_TOKEN` | *(empty)* | One-time secret required to complete First-Run Admin Setup when no users exist yet. |
| `BRICKFIT_PUBLIC_ORIGIN` | *(empty)* | Canonical public origin (e.g. `https://brickfit.example.com`) used for `Origin` CSRF checks and CLI invite links. |
| `BRICKFIT_BIND_HOST` | `127.0.0.1` | Host interface bound by Docker Compose. Only change to `0.0.0.0` if your proxy runs on an isolated private network (not recommended on public hosts). |
| `BRICKFIT_PORT` | `8000` | Host port mapped to container port `8000`. |
| `BRICKFIT_TRUST_PROXY` | `true` | Trusts `X-Forwarded-For`, `X-Real-IP`, `X-Forwarded-Host`, and `X-Forwarded-Proto` from your reverse proxy. |
| `BRICKFIT_COOKIE_SECURE` | `auto` | Session cookie `Secure` flag: `auto` (based on HTTPS/`X-Forwarded-Proto=https`), `true`, or `false` (local HTTP dev only). |
| `BRICKFIT_AUTO_DOWNLOAD_LDRAW` | `true` | Automatically downloads and indexes the official LDraw Parts Library into `/data` on first boot. |
| `BRICKFIT_LDRAW_URL` | `https://library.ldraw.org/library/updates/complete.zip` | Download URL for the LDraw archive (only change if mirroring internally). |
| `BRICKFIT_SESSION_IDLE_HOURS` | `12` | Inactivity timeout before a session is invalidated. |
| `BRICKFIT_SESSION_MAX_DAYS` | `7` | Absolute maximum lifetime for a session. |
| `BRICKFIT_ENABLE_DOCS` | `false` | Enables `/docs`, `/redoc`, and `/openapi.json` when `true`. Keep `false` on public servers. |
| `BRICKFIT_ALLOWED_ORIGINS` | *(empty)* | Comma-separated extra CORS origins. Leave empty when frontend and API share the same origin. |
| `BRICKFIT_MAX_STL_BYTES` | `26214400` (`25 MiB`) | Maximum allowed STL upload size in bytes. |
| `BRICKFIT_MAX_IMPORT_BYTES` | `5242880` (`5 MiB`) | Maximum allowed parts-list import size in bytes. |
| `BRICKFIT_MAX_EXPORT_PIECES` | `1000` | Maximum number of pieces permitted in a single export request. |

### Step 2: Configure Your HTTPS Reverse Proxy

Point your proxy at `http://127.0.0.1:8000` and make sure it overwrites forwarding headers with the real client address.

#### Caddy

```caddy
brickfit.example.com {
    reverse_proxy 127.0.0.1:8000 {
        # Overwrite any client-supplied forwarding headers
        header_up X-Real-IP {remote_host}
        header_up X-Forwarded-For {remote_host}
        header_up X-Forwarded-Proto {scheme}
    }
    request_body {
        max_size 30MB
    }
}
```

#### Nginx

```nginx
# Recommended: define a rate-limit zone in your http{} block
# limit_req_zone $binary_remote_addr zone=brickfit_auth:10m rate=10r/m;

server {
    listen 443 ssl http2;
    server_name brickfit.example.com;

    # ... your TLS certificate configuration ...

    client_max_body_size 30m;

    location /api/auth/ {
        # limit_req zone=brickfit_auth burst=10 nodelay;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
```

#### Traefik (Docker Network)

If Traefik runs in Docker alongside BrickFit, remove the `ports:` mapping in `docker-compose.yml` (or attach BrickFit only to an internal Traefik network without exposing port `8000` on `0.0.0.0`), route to container port `8000` with TLS termination on the `websecure` entrypoint, and ensure Traefik is configured to overwrite client-supplied `X-Forwarded-*` headers from untrusted sources.

### Step 3: Build & Start

```bash
docker compose up -d --build
docker compose logs -f brickfit
```

Verify the container is healthy:

```bash
curl -s http://127.0.0.1:8000/api/health
```

On first boot, BrickFit downloads the official LDraw Parts Library (~131 MB zip) in the background into the persistent `brickfit_data` Docker volume (`/data`), extracts it, and builds `parts_index.sqlite`. You can check progress in the health response or inside the UI after signing in.

### Step 4: Browser First-Run Admin Setup

1. Open `https://brickfit.example.com` in your browser.
2. Enter your `BRICKFIT_SETUP_TOKEN` (from `.env`), choose an admin username (`3–40` chars), and set a strong password (`12+` chars).
3. Scan the locally generated QR code with your authenticator app (e.g. Bitwarden, 1Password, Aegis, Ente Auth, or Authy) and verify the 6-digit code.
4. Download and store your **10 single-use recovery codes** somewhere safe (password manager or offline backup).
5. *(Optional)* After creating your admin account, you can clear `BRICKFIT_SETUP_TOKEN` from `.env` and restart — first-run setup is permanently locked once any user exists in `auth.sqlite`.

### Step 5: Inviting Users & Admin CLI

Admins can generate single-use expiring invite links, disable/enable accounts, revoke sessions, retry an LDraw library download, and inspect the security audit log from the **Users** tab in the web UI — or via the CLI inside the container:

```bash
docker compose exec brickfit python -m core.auth_cli create-invite --role user --hours 24 --label "Alex"
docker compose exec brickfit python -m core.auth_cli list-users
docker compose exec brickfit python -m core.auth_cli disable-user alex
docker compose exec brickfit python -m core.auth_cli enable-user alex
docker compose exec brickfit python -m core.auth_cli revoke-sessions alex
docker compose exec brickfit python -m core.auth_cli reset-totp alex
docker compose exec brickfit python -m core.auth_cli audit --limit 30
```

### Step 6: Backups, Updates & Local Development (Non-Docker)

#### Backups

Back up both:

1. Your **`.env`** file (especially `BRICKFIT_SECRET_KEY`).
2. **`/data/auth.sqlite`** from the `brickfit_data` volume (contains users, encrypted TOTP secrets, recovery-code HMACs, invites, sessions, and audit log).

```bash
# Example SQLite-safe hot backup from the running container
docker compose exec brickfit python -c "
import sqlite3
src = sqlite3.connect('/data/auth.sqlite')
dst = sqlite3.connect('/data/auth-backup.sqlite')
src.backup(dst)
dst.close()
src.close()
"
docker cp brickfit:/data/auth-backup.sqlite ./auth-backup.sqlite
chmod 600 ./auth-backup.sqlite
```

`/data/ldraw` and `/data/parts_index.sqlite` do not need to be backed up — BrickFit regenerates them automatically if missing.

#### Updating

```bash
git pull
docker compose up -d --build
```

#### Local Development (Without Docker)

Requires Python 3.12+ and Node.js 22+:

```bash
# 1. Backend virtualenv & dependencies
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Build frontend static bundle
cd ../frontend
npm ci
npm run build

# 3. Start locally over HTTP (loopback only!)
cd ../backend
BRICKFIT_COOKIE_SECURE=false uvicorn main:app --host 127.0.0.1 --port 8000
```

Run the test suite:

```bash
cd backend
.venv/bin/pytest -v tests/
```

---

## License, Attribution & Trademarks

- **BrickFit Source Code:** Licensed under the [MIT License](LICENSE).
- **LDraw Parts Library:** Copyright © LDraw.org Contributors, licensed under the [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/) license. The parts library is **not** bundled in this repository; BrickFit downloads it directly from [library.ldraw.org](https://library.ldraw.org/) on first boot.
- **Trademarks:** BrickFit is an independent, community-oriented project and is **not** affiliated with, sponsored by, or endorsed by the LEGO Group, LDraw.org, BrickLink, Rebrickable, Bambu Lab, or Prusa Research. LEGO® is a trademark of the LEGO Group of companies.
