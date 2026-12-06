# syntax=docker/dockerfile:1
# Single image: builds the React app, then serves it and the API (plus the embedded extraction worker)
# from one FastAPI process. The same image runs a dedicated worker with `/app/start.sh worker`.

# ---- 1. Frontend build ----
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. Python runtime ----
FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FRONTEND_DIST=/app/frontend/dist \
    PORT=8000

WORKDIR /app/backend

# Install only the runtime dependencies declared in pyproject.toml (plus boto3 for optional S3 storage).
COPY backend/pyproject.toml ./pyproject.toml
RUN python -c "import tomllib; p=tomllib.load(open('pyproject.toml','rb'))['project']; print('\n'.join(p['dependencies'] + p['optional-dependencies']['s3']))" > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY docker/start.sh /app/start.sh
COPY --from=web /web/dist /app/frontend/dist

# Unprivileged user. With STORAGE_BACKEND=database (default) or s3 the app writes nothing to disk;
# STORAGE_BACKEND=local needs a mounted volume at LOCAL_STORAGE_DIR owned by uid 10001.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser \
    && sed -i 's/\r$//' /app/start.sh \
    && chmod 0755 /app/start.sh
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8000'), timeout=4)" || exit 1

CMD ["/app/start.sh"]
