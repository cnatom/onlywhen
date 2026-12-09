#!/usr/bin/env bash
# OnlyWhen — macOS / Linux One-Line Installer & Remote Link Setup
# Usage: curl -fsSL https://onlywhen.atengmu.top/install.sh | bash

set -euo pipefail

REPO_URL="${ONLYWHEN_REPO_URL:-https://github.com/cnatom/onlywhen.git}"
RELEASE_API="https://api.github.com/repos/cnatom/onlywhen/releases/latest"
RELAY_URL="${ONLYWHEN_DEFAULT_RELAY_URL:-https://onlywhen-relay.atengmu.top}"
HOME_DIR="${ONLYWHEN_HOME:-$HOME/.onlywhen}"
VENV_DIR="$HOME_DIR/venv"
SRC_DIR="$HOME_DIR/src"
LOG_FILE="$HOME_DIR/install.log"
PORT=18790

mkdir -p "$HOME_DIR"
printf "=== OnlyWhen Install Log %s ===\n" "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" > "$LOG_FILE"

# ---------------------------------------------------------------------------
# Terminal UI helpers (zero-dependency ANSI, Clack / Bun / Claude Code style)
# ---------------------------------------------------------------------------
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  C_RST=$'\033[0m'
  C_BLD=$'\033[1m'
  C_DIM=$'\033[2m'
  C_GRN=$'\033[32m'
  C_RED=$'\033[31m'
  C_CYN=$'\033[36m'
  CLR=$'\033[2K'
  IS_TTY=1
else
  C_RST="" C_BLD="" C_DIM="" C_GRN="" C_RED="" C_CYN="" CLR=""
  IS_TTY=0
fi

SPINNER_PID=""
stop_spinner() {
  if [ -n "$SPINNER_PID" ]; then
    kill "$SPINNER_PID" 2>/dev/null || true
    wait "$SPINNER_PID" 2>/dev/null || true
    SPINNER_PID=""
  fi
}
trap stop_spinner EXIT

run_step() {
  local label="$1"
  shift
  local start_ts end_ts elapsed
  start_ts=$(date +%s)
  if [ "$IS_TTY" -eq 1 ]; then
    (
      local frames='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
      local i=0
      while true; do
        local ch="${frames:$((i % 10)):1}"
        printf "\r%s  %s%s%s %s..." "$CLR" "$C_CYN" "$ch" "$C_RST" "$label"
        i=$((i + 1))
        sleep 0.08
      done
    ) &
    SPINNER_PID=$!
  else
    printf "  - %s...\n" "$label"
  fi

  if "$@" >>"$LOG_FILE" 2>&1; then
    stop_spinner
    end_ts=$(date +%s)
    elapsed=$((end_ts - start_ts))
    printf "\r%s  %s✓%s %s  %s%ss%s\n" "$CLR" "$C_GRN" "$C_RST" "$label" "$C_DIM" "$elapsed" "$C_RST"
  else
    stop_spinner
    printf "\r%s  %s✗%s %s\n" "$CLR" "$C_RED" "$C_RST" "$label"
    printf "  %s│%s\n" "$C_DIM" "$C_RST"
    printf "  %s安装失败%s，请检查网络或查看日志：%s\n\n" "$C_RED" "$C_RST" "$LOG_FILE"
    exit 1
  fi
}

# ---------------------------------------------------------------------------
# Banner & OS detection
# ---------------------------------------------------------------------------
printf "\n  %s%s◆ OnlyWhen%s %s· 一键安装与跨设备连接%s\n" "$C_BLD" "$C_CYN" "$C_RST" "$C_DIM" "$C_RST"
printf "  %s│%s\n" "$C_DIM" "$C_RST"

OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"
printf "  %s✓%s 检测系统环境 %s(%s · %s)%s\n" "$C_GRN" "$C_RST" "$C_DIM" "$OS_NAME" "$ARCH_NAME" "$C_RST"

# ---------------------------------------------------------------------------
# Optional: Install native macOS Desktop App if a Release .dmg is published
# ---------------------------------------------------------------------------
INSTALLED_MAC_APP=0
if [ "$OS_NAME" = "Darwin" ]; then
  DMG_URL="$(curl -fsSL --max-time 6 -H "User-Agent: OnlyWhen-Installer/0.3" "$RELEASE_API" 2>/dev/null \
    | grep -Eo 'https://[^"]+OnlyWhen[^"]*\.dmg' | head -n 1 || true)"
  if [ -n "$DMG_URL" ]; then
    install_mac_dmg() {
      local dmg="/tmp/OnlyWhen-latest.dmg"
      local mnt="/tmp/onlywhen_dmg_mnt"
      curl -fSL "$DMG_URL" -o "$dmg"
      mkdir -p "$mnt"
      hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$dmg"
      rm -rf "/Applications/OnlyWhen.app"
      cp -R "$mnt/OnlyWhen.app" "/Applications/OnlyWhen.app"
      hdiutil detach "$mnt" || true
      rm -f "$dmg"
    }
    if run_step "下载并安装 OnlyWhen 桌面端 (.app)" install_mac_dmg; then
      INSTALLED_MAC_APP=1
    fi
  fi
fi

# ---------------------------------------------------------------------------
# Install OnlyWhen Core Runtime via uv (zero-restart Python 3.12)
# ---------------------------------------------------------------------------
if [ "$INSTALLED_MAC_APP" -eq 0 ]; then
  ensure_uv() {
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    if command -v uv >/dev/null 2>&1; then
      return 0
    fi
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    command -v uv >/dev/null 2>&1
  }
  run_step "准备运行环境 (uv)" ensure_uv

  install_onlywhen_core() {
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    if [ ! -x "$VENV_DIR/bin/python" ]; then
      uv venv --python 3.12 "$VENV_DIR"
    fi
    if command -v git >/dev/null 2>&1; then
      if [ -d "$SRC_DIR/.git" ]; then
        git -C "$SRC_DIR" pull --ff-only
      else
        rm -rf "$SRC_DIR"
        git clone --depth 1 "$REPO_URL" "$SRC_DIR"
      fi
      uv pip install --python "$VENV_DIR/bin/python" --upgrade "$SRC_DIR"
    else
      uv pip install --python "$VENV_DIR/bin/python" --upgrade "https://github.com/cnatom/onlywhen/archive/refs/heads/main.tar.gz"
    fi
    mkdir -p "$HOME/.local/bin"
    ln -sf "$VENV_DIR/bin/owhen" "$HOME/.local/bin/owhen"
  }
  run_step "安装 Python 3.12 与 OnlyWhen 核心服务" install_onlywhen_core
fi

# ---------------------------------------------------------------------------
# Start background service & register user-level logon autostart
# ---------------------------------------------------------------------------
start_and_enable_autostart() {
  if [ "$INSTALLED_MAC_APP" -eq 1 ]; then
    open -a "/Applications/OnlyWhen.app"
    osascript -e 'tell application "System Events" to make login item at end with properties {path:"/Applications/OnlyWhen.app", hidden:false}' 2>/dev/null || true
  elif [ "$OS_NAME" = "Darwin" ]; then
    local plist="$HOME/Library/LaunchAgents/com.onlywhen.server.plist"
    mkdir -p "$HOME/Library/LaunchAgents"
    cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.onlywhen.server</string>
  <key>ProgramArguments</key>
  <array>
    <string>$VENV_DIR/bin/owhen</string>
    <string>action-server</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME_DIR/server.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/server.log</string>
</dict>
</plist>
PLIST
    launchctl unload "$plist" 2>/dev/null || true
    launchctl load -w "$plist"
  else
    # Linux systemd --user or nohup fallback
    if command -v systemctl >/dev/null 2>&1 && systemctl --user status >/dev/null 2>&1; then
      local unit_dir="$HOME/.config/systemd/user"
      mkdir -p "$unit_dir"
      cat > "$unit_dir/onlywhen.service" <<UNIT
[Unit]
Description=OnlyWhen Local Engine
After=network-online.target

[Service]
Type=simple
ExecStart=$VENV_DIR/bin/owhen action-server
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
UNIT
      systemctl --user daemon-reload
      systemctl --user enable --now onlywhen.service
    else
      pkill -f "owhen action-server" 2>/dev/null || true
      nohup "$VENV_DIR/bin/owhen" action-server >"$HOME_DIR/server.log" 2>&1 &
    fi
  fi

  local ok=0
  for _ in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
      ok=1
      break
    fi
    sleep 0.5
  done
  [ "$ok" -eq 1 ]
}
run_step "启动后台服务并注册开机自启 (127.0.0.1:$PORT)" start_and_enable_autostart

# ---------------------------------------------------------------------------
# Generate E2EE link code & copy to clipboard
# ---------------------------------------------------------------------------
LINK_URI=""
generate_link() {
  local resp
  resp="$(curl -fsS -X POST "http://127.0.0.1:$PORT/api/link/init" \
    -H "Content-Type: application/json" \
    -d "{\"relay_url\":\"$RELAY_URL\"}")"
  LINK_URI="$(printf "%s" "$resp" | sed -n 's/.*"link_uri"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
  [ -n "$LINK_URI" ]
  if command -v pbcopy >/dev/null 2>&1; then
    printf "%s" "$LINK_URI" | pbcopy || true
  elif command -v xclip >/dev/null 2>&1; then
    printf "%s" "$LINK_URI" | xclip -selection clipboard || true
  fi
}
run_step "生成端到端加密连接码" generate_link

# ---------------------------------------------------------------------------
# Completion Card
# ---------------------------------------------------------------------------
printf "  %s│%s\n" "$C_DIM" "$C_RST"
printf "  %s╭──────────────────────────────────────────────────────────────────╮%s\n" "$C_GRN" "$C_RST"
printf "  %s│%s  %s%s✓ 安装完成！连接码已生成（macOS 已自动复制到剪贴板）%s              %s│%s\n" "$C_GRN" "$C_RST" "$C_BLD" "$C_GRN" "$C_RST" "$C_GRN" "$C_RST"
printf "  %s│%s                                                                  %s│%s\n" "$C_GRN" "$C_RST" "$C_GRN" "$C_RST"
printf "  %s│%s  %s在另一台电脑打开 OnlyWhen →「+ 连接新设备」直接粘贴下方连接码：%s   %s│%s\n" "$C_GRN" "$C_RST" "$C_DIM" "$C_RST" "$C_GRN" "$C_RST"
printf "  %s╰──────────────────────────────────────────────────────────────────╯%s\n\n" "$C_GRN" "$C_RST"
printf "  %s%s%s%s\n\n" "$C_BLD" "$C_CYN" "$LINK_URI" "$C_RST"
printf "  %s本机控制台：http://127.0.0.1:%s   ·   已配置开机自动启动%s\n\n" "$C_DIM" "$PORT" "$C_RST"
