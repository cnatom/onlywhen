#!/usr/bin/env sh
# One-line installer for Tom Cat (macOS & Linux)
# Usage: curl -fsSL https://raw.githubusercontent.com/cnatom/tomcat/main/install.sh | sh
set -eu

REPO_URL="${TOMCAT_REPO:-https://github.com/cnatom/tomcat.git}"
INSTALL_DIR="${TOMCAT_HOME:-$HOME/tomcat}"

echo "🐱 Installing Tom Cat into $INSTALL_DIR ..."

if ! command -v git >/dev/null 2>&1; then
    echo "Error: git is required. Please install git first." >&2
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv package manager..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

if [ -d "$INSTALL_DIR/.git" ]; then
    echo "Updating existing checkout..."
    git -C "$INSTALL_DIR" pull --ff-only origin main
else
    git clone "$REPO_URL" "$INSTALL_DIR"
fi

cd "$INSTALL_DIR"
uv venv --python 3.13
uv pip install --python "$INSTALL_DIR/.venv/bin/python" -e ".[caldav]"

echo ""
echo "✅ Tom Cat installed! Launching the 3-input browser Setup Wizard..."
exec "$INSTALL_DIR/.venv/bin/tomcat" --home "$INSTALL_DIR" setup
