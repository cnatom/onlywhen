#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "[e2e] Starting dual-persona Docker sandboxes (fresh:18899 + veteran:18900)..."
docker compose -f e2e/docker-compose.yml down --remove-orphans >/dev/null 2>&1 || true
docker compose -f e2e/docker-compose.yml up -d --build

for port in 18899 18900; do
  echo -n "[e2e] Waiting for http://127.0.0.1:${port}/health ..."
  for _ in $(seq 1 40); do
    if curl -sf "http://127.0.0.1:${port}/health" >/dev/null 2>&1; then
      echo " ready"
      break
    fi
    sleep 0.5
  done
  curl -sf "http://127.0.0.1:${port}/health" >/dev/null
done

echo "[e2e] Running dual-persona Playwright E2E suite..."
E2E_SKIP_DIRECT_PROBE=1 node e2e/test_e2e.mjs
