#!/usr/bin/env bash
set -euo pipefail

# Unified OnlyWhen Desktop build script.
# Always rebuilds the PyInstaller owhen-engine sidecar BEFORE bundling Tauri
# so the desktop shell and embedded Python engine can never drift out of sync.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="debug"
if [[ "${1:-}" == "--release" ]]; then
  MODE="release"
fi

PYTHON="${ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON}" ]]; then
  PYTHON="$(command -v python3)"
fi

echo "==> [1/2] Rebuilding owhen-engine sidecar (${MODE})..."
"${PYTHON}" "${ROOT}/scripts/build_sidecar.py"

echo "==> [2/2] Building OnlyWhen Desktop (${MODE})..."
cd "${ROOT}/desktop"
if [[ "${MODE}" == "release" ]]; then
  if [[ -z "${TAURI_SIGNING_PRIVATE_KEY:-}" && -z "${TAURI_SIGNING_PRIVATE_KEY_PATH:-}" ]]; then
    npm run tauri build -- --config '{"bundle":{"createUpdaterArtifacts":false}}'
  else
    npm run tauri build
  fi
else
  npm run tauri build -- --debug --bundles app --config '{"bundle":{"createUpdaterArtifacts":false}}'
fi

echo "==> Done! App bundle ready."
