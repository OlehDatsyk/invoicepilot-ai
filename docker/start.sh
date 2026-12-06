#!/bin/sh
# Container entrypoint: apply database migrations, then start the API (which also serves the SPA and,
# with EMBEDDED_WORKER=true, processes the extraction queue) or, with the "worker" argument, a
# dedicated extraction worker.
set -eu
cd /app/backend

if [ "${SKIP_MIGRATIONS:-false}" != "true" ]; then
  echo "Applying database migrations..."
  python -m alembic upgrade head
fi

if [ "${1:-}" = "worker" ]; then
  exec python -m app.worker
fi

# --proxy-headers trusts X-Forwarded-* only from FORWARDED_ALLOW_IPS (Render: "*", its proxy is the only client).
exec python -m uvicorn app.main:get_app --factory \
  --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
  --workers 1 --no-server-header
