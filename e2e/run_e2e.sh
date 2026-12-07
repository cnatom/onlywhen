#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

if ! docker info >/dev/null 2>&1; then
  if command -v colima >/dev/null 2>&1; then
    echo "Starting colima Docker runtime..."
    colima start --cpu 2 --memory 2
  else
    echo "Error: Docker daemon is not running. Start OrbStack, Docker Desktop, or Colima first." >&2
    exit 1
  fi
fi

echo "Building fresh-user OnlyWhen sandbox image..."
docker compose -f e2e/docker-compose.yml up -d --build --force-recreate

echo "Waiting for sandbox at http://127.0.0.1:18899/health ..."
for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:18899/health >/dev/null; then
    break
  fi
  sleep 0.5
done

echo ""
echo "================================================================"
echo "  OnlyWhen Fresh-User Sandbox is LIVE!"
echo "  Open in your browser:  http://127.0.0.1:18899"
echo "  To tear down & wipe:   docker compose -f e2e/docker-compose.yml down"
echo "================================================================"
