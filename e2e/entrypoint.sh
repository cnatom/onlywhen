#!/usr/bin/env sh
set -eu
mkdir -p "${ONLYWHEN_HOME:-/data/onlywhen-fresh}"
if [ "${ONLYWHEN_E2E_PERSONA:-fresh}" = "veteran" ]; then
  python3 /app/e2e/seed_veteran.py
fi
exec owhen --home "${ONLYWHEN_HOME:-/data/onlywhen-fresh}" start --foreground --host 0.0.0.0 --port 18899
