#!/bin/bash
# InvoicePilot AI - start with Docker on macOS (double-click in Finder).
set -euo pipefail
cd "$(dirname "$0")"

echo ""
echo " InvoicePilot AI - starting with Docker"
echo " -------------------------------------"

if ! command -v docker >/dev/null 2>&1; then
  echo " Docker Desktop is required: https://www.docker.com/products/docker-desktop/"
  read -r -p " Press Enter to close..." _; exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo " Docker is installed but not running. Start Docker Desktop, then run this again."
  read -r -p " Press Enter to close..." _; exit 1
fi

if [ ! -f .env ]; then
  echo " Creating .env with random secrets..."
  rand() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 48; }
  umask 077
  printf 'JWT_SECRET_KEY=%s\nPOSTGRES_PASSWORD=%s\nIP_PORT=8096\n' "$(rand)" "$(rand)" > .env
fi

IP_PORT=$(grep -E '^IP_PORT=' .env | cut -d= -f2 || true)
IP_PORT=${IP_PORT:-8096}

echo " Building and starting containers (the first run takes a few minutes)..."
docker compose up -d --build

echo " Waiting for the app to become ready..."
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:${IP_PORT}/api/health/ready" >/dev/null 2>&1; then
    echo ""
    echo " InvoicePilot AI is running at http://localhost:${IP_PORT}"
    echo " Stop it with:  docker compose down"
    open "http://localhost:${IP_PORT}"
    exit 0
  fi
  sleep 2
done
echo " The app did not become ready. Check: docker compose logs app"
read -r -p " Press Enter to close..." _
exit 1
