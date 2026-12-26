# Stage 1: Build React + TypeScript + Three.js frontend
FROM node:22-slim AS frontend-build
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Minimal non-root Python runtime
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    BRICKFIT_DATA_DIR=/data \
    BRICKFIT_AUTO_DOWNLOAD_LDRAW=true \
    BRICKFIT_TRUST_PROXY=true \
    BRICKFIT_COOKIE_SECURE=auto

WORKDIR /app/backend

COPY backend/requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy backend code and static JSON catalogs (printers.json, default_filaments.json, part_aliases.json)
COPY backend/ ./
# Remove any local runtime artifacts if present
RUN rm -rf /app/backend/data/ldraw /app/backend/data/*.sqlite* /app/backend/data/.secret_key

# Copy built SPA
COPY --from=frontend-build /build/frontend/dist /app/frontend/dist

# Run strictly as non-root user
RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin brickfit \
    && mkdir -p /data \
    && chown -R brickfit:brickfit /app /data

USER brickfit
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).read()" || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
