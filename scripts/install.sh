#!/usr/bin/env bash
# OnlyWhen — macOS / Linux One-Line Installer & Remote Link Setup
# Usage: curl -fsSL https://onlywhen.atengmu.top/install.sh | bash

set -euo pipefail

REPO_URL="${ONLYWHEN_REPO_URL:-https://github.com/cnatom/onlywhen.git}"
MANIFEST_URL="https://onlywhen.atengmu.top/latest.json"
SOURCE_ZIP_PRIMARY="https://onlywhen.atengmu.top/onlywhen-main.zip"
SOURCE_ZIP_FALLBACK="https://github.com/cnatom/onlywhen/archive/refs/heads/main.zip"
RELAY_URL="${ONLYWHEN_DEFAULT_RELAY_URL:-https://onlywhen-relay.atengmu.top}"
HOME_DIR="${ONLYWHEN_HOME:-$HOME/.onlywhen}"
VENV_DIR="$HOME_DIR/venv"
SRC_DIR="$HOME_DIR/src"
LOG_FILE="$HOME_DIR/install.log"
PORT=18790

mkdir -p "$HOME_DIR"
printf "=== OnlyWhen Install Log %s ===\n" "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" > "$LOG_FILE"

# ---------------------------------------------------------------------------
# Terminal UI helpers (zero-dependency Clack / npx skills add style)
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

HAS_TTY_IN=0
if [ "$IS_TTY" -eq 1 ] && [ "${CI:-}" != "true" ] && [ -r /dev/tty ]; then
  HAS_TTY_IN=1
fi

SPINNER_PID=""
stop_spinner() {
  if [ -n "$SPINNER_PID" ]; then
    kill "$SPINNER_PID" 2>/dev/null || true
    wait "$SPINNER_PID" 2>/dev/null || true
    SPINNER_PID=""
  fi
}
trap 'stop_spinner; [ "$IS_TTY" -eq 1 ] && printf "\033[?25h" || true' EXIT

# read_menu_choice <title> <default_value> <env_override> <item_specs...>
# item_spec format: "H:<header>" or "O:<value>|<short>|<label>"
MENU_RESULT=""
read_menu_choice() {
  local title="$1" default_val="$2" env_override="$3"
  shift 3
  local items=("$@")
  local count="${#items[@]}"

  if [ -n "$env_override" ]; then
    for spec in "${items[@]}"; do
      if [[ "$spec" == O:* ]]; then
        local body="${spec#O:}"
        local val="${body%%|*}"
        local rest="${body#*|}"
        local short="${rest%%|*}"
        if [ "$val" = "$env_override" ]; then
          printf "  %s✓%s %s：%s%s%s\n" "$C_GRN" "$C_RST" "$title" "$C_DIM" "$short" "$C_RST"
          MENU_RESULT="$val"
          return 0
        fi
      fi
    done
  fi

  local sel_indices=()
  local pos=0
  local i=0
  for spec in "${items[@]}"; do
    if [[ "$spec" == O:* ]]; then
      local body="${spec#O:}"
      local val="${body%%|*}"
      if [ "$val" = "$default_val" ]; then
        pos="${#sel_indices[@]}"
      fi
      sel_indices+=("$i")
    fi
    i=$((i + 1))
  done

  if [ "$HAS_TTY_IN" -eq 0 ]; then
    local chosen="${items[${sel_indices[$pos]}]#O:}"
    local val="${chosen%%|*}"
    local rest="${chosen#*|}"
    local short="${rest%%|*}"
    printf "  %s✓%s %s：%s%s%s\n" "$C_GRN" "$C_RST" "$title" "$C_DIM" "$short" "$C_RST"
    MENU_RESULT="$val"
    return 0
  fi

  local total_lines=$((count + 1))
  draw_menu() {
    local cur="$1" first="$2"
    if [ "$first" -eq 0 ]; then
      printf "\033[%dA" "$total_lines"
    fi
    printf "%s  %s◇%s %s%s%s %s(↑↓ 移动，回车确认)%s\n" "$CLR" "$C_CYN" "$C_RST" "$C_BLD" "$title" "$C_RST" "$C_DIM" "$C_RST"
    local idx=0
    for spec in "${items[@]}"; do
      if [[ "$spec" == H:* ]]; then
        printf "%s  %s│  %s%s\n" "$CLR" "$C_DIM" "${spec#H:}" "$C_RST"
      else
        local body="${spec#O:}"
        local rest="${body#*|}"
        local label="${rest#*|}"
        if [ "$idx" -eq "$cur" ]; then
          printf "%s  %s│%s  %s● %s%s\n" "$CLR" "$C_DIM" "$C_RST" "$C_CYN" "$label" "$C_RST"
        else
          printf "%s  %s│%s  %s○ %s%s\n" "$CLR" "$C_DIM" "$C_RST" "$C_DIM" "$label" "$C_RST"
        fi
      fi
      idx=$((idx + 1))
    done
  }

  printf "\033[?25l"
  draw_menu "${sel_indices[$pos]}" 1
  local nsel="${#sel_indices[@]}"
  while true; do
    local key=""
    IFS= read -rsn1 key </dev/tty || break
    if [ -z "$key" ]; then
      break
    elif [ "$key" = $'\x1b' ]; then
      local seq=""
      IFS= read -rsn2 -t 0.05 seq </dev/tty || true
      if [ "$seq" = "[A" ]; then
        pos=$(((pos - 1 + nsel) % nsel))
        draw_menu "${sel_indices[$pos]}" 0
      elif [ "$seq" = "[B" ]; then
        pos=$(((pos + 1) % nsel))
        draw_menu "${sel_indices[$pos]}" 0
      fi
    elif [ "$key" = "k" ]; then
      pos=$(((pos - 1 + nsel) % nsel))
      draw_menu "${sel_indices[$pos]}" 0
    elif [ "$key" = "j" ]; then
      pos=$(((pos + 1) % nsel))
      draw_menu "${sel_indices[$pos]}" 0
    fi
  done
  printf "\033[?25h"

  printf "\033[%dA" "$total_lines"
  local l
  for ((l = 0; l < total_lines; l++)); do
    printf "%s\n" "$CLR"
  done
  printf "\033[%dA" "$total_lines"

  local chosen="${items[${sel_indices[$pos]}]#O:}"
  local val="${chosen%%|*}"
  local rest="${chosen#*|}"
  local short="${rest%%|*}"
  printf "  %s✓%s %s：%s%s%s\n" "$C_GRN" "$C_RST" "$title" "$C_DIM" "$short" "$C_RST"
  MENU_RESULT="$val"
}

run_step() {
  local label="$1"
  shift
  local start_ts end_ts elapsed
  start_ts=$(date +%s)
  if [ "$IS_TTY" -eq 1 ]; then
    (
      local frames=(⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏)
      local i=0
      while true; do
        local ch="${frames[$((i % 10))]}"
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
# Banner, OS detection & Upfront 3-step interactive selection
# ---------------------------------------------------------------------------
printf "\n  %s%s◆ OnlyWhen%s %s· 一键安装与跨设备连接%s\n" "$C_BLD" "$C_CYN" "$C_RST" "$C_DIM" "$C_RST"
printf "  %s│%s\n" "$C_DIM" "$C_RST"

OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"
printf "  %s✓%s 检测系统环境 %s(%s · %s)%s\n" "$C_GRN" "$C_RST" "$C_DIM" "$OS_NAME" "$ARCH_NAME" "$C_RST"

# Question 1: Desktop client (macOS only; Linux skips automatically)
WANT_DESKTOP="core"
if [ "$OS_NAME" = "Darwin" ]; then
  env_desk=""
  [ "${ONLYWHEN_INSTALL_DESKTOP:-}" = "0" ] && env_desk="core"
  [ "${ONLYWHEN_INSTALL_DESKTOP:-}" = "1" ] && env_desk="desktop"
  read_menu_choice "安装方式" "desktop" "$env_desk" \
    "O:desktop|完整桌面客户端|完整桌面客户端（含图形界面与后台服务）" \
    "O:core|仅后台服务|仅安装后台服务（轻量 · 适合作为被远程连接的电脑）"
  WANT_DESKTOP="$MENU_RESULT"
fi

# Question 2: Default AI Engine (grouped: Installed vs Uninstalled)
INSTALLED_ENGINES=()
MISSING_ENGINES=()
check_bin() {
  local b="$1"
  command -v "$b" >/dev/null 2>&1 || [ -x "$HOME_DIR/tools/bin/$b" ] || [ -x "$HOME_DIR/tools/npm-global/bin/$b" ]
}
for spec in \
  "opencode|OpenCode|OpenCode 免费模型（推荐 · 免登录 / 免 API Key，即开即用）" \
  "claude|Claude Code|Claude Code（需要 Claude 账号）" \
  "codex|Codex|Codex（需要 ChatGPT / OpenAI 账号）" \
  "hermes|Hermes|Hermes（本地开源 Agent）"; do
  b="${spec%%|*}"
  if check_bin "$b"; then
    INSTALLED_ENGINES+=("$spec")
  else
    MISSING_ENGINES+=("$spec")
  fi
done

ENGINE_MENU=()
DEFAULT_ENG="opencode"
if [ "${#INSTALLED_ENGINES[@]}" -gt 0 ]; then
  ENGINE_MENU+=("H:已安装")
  DEFAULT_ENG="${INSTALLED_ENGINES[0]%%|*}"
  for spec in "${INSTALLED_ENGINES[@]}"; do
    b="${spec%%|*}"; rest="${spec#*|}"; plain="${rest%%|*}"
    ENGINE_MENU+=("O:${b}|${plain}|${plain}")
  done
fi
if [ "${#MISSING_ENGINES[@]}" -gt 0 ]; then
  ENGINE_MENU+=("H:未安装（自动安装）")
  if [ "${#INSTALLED_ENGINES[@]}" -eq 0 ]; then
    DEFAULT_ENG="${MISSING_ENGINES[0]%%|*}"
  fi
  for spec in "${MISSING_ENGINES[@]}"; do
    b="${spec%%|*}"; rest="${spec#*|}"; plain="${rest%%|*}"; desc="${rest#*|}"
    ENGINE_MENU+=("O:${b}|${plain}|${desc}")
  done
fi
if [ "${WANT_DESKTOP:-core}" = "desktop" ]; then
  SKIP_ENGINE_LABEL="暂不配置（稍后在 OnlyWhen「引擎」页配置）"
else
  SKIP_ENGINE_LABEL="暂不配置（稍后可在已连接设备或本机控制台配置）"
fi
ENGINE_MENU+=("O:skip|暂不配置|${SKIP_ENGINE_LABEL}")

read_menu_choice "默认 AI 引擎" "$DEFAULT_ENG" "${ONLYWHEN_ENGINE:-}" "${ENGINE_MENU[@]}"
SELECTED_ENGINE="$MENU_RESULT"

# Question 3: Autostart
env_auto=""
[ "${ONLYWHEN_AUTOSTART:-}" = "0" ] && env_auto="no"
[ "${ONLYWHEN_AUTOSTART:-}" = "1" ] && env_auto="yes"
read_menu_choice "开机自动启动" "yes" "$env_auto" \
  "O:yes|已开启|是，登录系统后自动后台运行（推荐）" \
  "O:no|暂不开启|否，需要时手动运行 owhen start"
WANT_AUTOSTART="$MENU_RESULT"

printf "  %s│%s\n" "$C_DIM" "$C_RST"

# ---------------------------------------------------------------------------
# Step 1: Optional native macOS Desktop App via latest.json
# ---------------------------------------------------------------------------
INSTALLED_MAC_APP=0
if [ "$OS_NAME" = "Darwin" ] && [ "$ARCH_NAME" = "arm64" ] && [ "$WANT_DESKTOP" = "desktop" ]; then
  MANIFEST_JSON="$(curl -fsSL --max-time 4 -H "User-Agent: OnlyWhen-Installer/0.3" "$MANIFEST_URL" 2>/dev/null || true)"
  DMG_URL=""
  DMG_SHA256=""
  if [ -n "$MANIFEST_JSON" ] && command -v python3 >/dev/null 2>&1; then
    DMG_URL="$(printf "%s" "$MANIFEST_JSON" | python3 -c "import sys,json; d=json.load(sys.stdin); print((d.get('macos_arm64') or {}).get('url',''))" 2>/dev/null || true)"
    DMG_SHA256="$(printf "%s" "$MANIFEST_JSON" | python3 -c "import sys,json; d=json.load(sys.stdin); print((d.get('macos_arm64') or {}).get('sha256',''))" 2>/dev/null || true)"
  fi
  if [ -n "$DMG_URL" ]; then
    install_mac_dmg() {
      local dmg="/tmp/OnlyWhen-latest.dmg"
      local mnt="/tmp/onlywhen_dmg_mnt"
      curl -fSL "$DMG_URL" -o "$dmg"
      if [ -n "$DMG_SHA256" ] && command -v shasum >/dev/null 2>&1; then
        local actual
        actual="$(shasum -a 256 "$dmg" | awk '{print $1}')"
        [ "$actual" = "$DMG_SHA256" ]
      fi
      mkdir -p "$mnt"
      hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$dmg"
      rm -rf "/Applications/OnlyWhen.app"
      cp -R "$mnt/OnlyWhen.app" "/Applications/OnlyWhen.app"
      xattr -cr "/Applications/OnlyWhen.app" 2>/dev/null || true
      hdiutil detach "$mnt" || true
      rm -f "$dmg"
    }
    if run_step "下载并安装 OnlyWhen 桌面端 (.app)" install_mac_dmg; then
      INSTALLED_MAC_APP=1
    fi
  fi
fi

# ---------------------------------------------------------------------------
# Step 2: Install OnlyWhen CLI & Core Runtime via uv (skip if macOS .app bundled engine exists)
# ---------------------------------------------------------------------------
OWHEN_BIN=""
if [ "$INSTALLED_MAC_APP" -eq 1 ] && [ -x "/Applications/OnlyWhen.app/Contents/MacOS/owhen-engine" ]; then
  mkdir -p "$HOME/.local/bin"
  ln -sf "/Applications/OnlyWhen.app/Contents/MacOS/owhen-engine" "$HOME/.local/bin/owhen"
  OWHEN_BIN="/Applications/OnlyWhen.app/Contents/MacOS/owhen-engine"
  printf "  %s✓%s 复用桌面端内置引擎 %s(跳过 Python 环境)%s\n" "$C_GRN" "$C_RST" "$C_DIM" "$C_RST"
fi

if [ -z "$OWHEN_BIN" ]; then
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

  resolve_pypi_index() {
    if [ -n "${UV_DEFAULT_INDEX:-}" ]; then printf "%s" "$UV_DEFAULT_INDEX"; return; fi
    if [ -n "${PIP_INDEX_URL:-}" ]; then printf "%s" "$PIP_INDEX_URL"; return; fi
    for idx in "https://pypi.org/simple/" "https://mirrors.aliyun.com/pypi/simple/" "https://pypi.tuna.tsinghua.edu.cn/simple/"; do
      if curl -fsSI --max-time 2.5 "$idx" >/dev/null 2>&1; then
        printf "%s" "$idx"
        return
      fi
    done
    printf "%s" "https://mirrors.aliyun.com/pypi/simple/"
  }

  install_onlywhen_core() {
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    if [ ! -x "$VENV_DIR/bin/python" ]; then
      uv venv --python 3.12 "$VENV_DIR"
    fi
    local pypi_idx
    pypi_idx="$(resolve_pypi_index)"
    echo "[INFO] Using PyPI index: $pypi_idx"
    local zip_tmp="/tmp/onlywhen-main-$$.zip"
    if curl -fsSL --max-time 30 "$SOURCE_ZIP_PRIMARY" -o "$zip_tmp" || curl -fsSL --max-time 30 "$SOURCE_ZIP_FALLBACK" -o "$zip_tmp"; then
      rm -rf "$SRC_DIR"
      "$VENV_DIR/bin/python" -c "import zipfile,sys,shutil,pathlib; z=zipfile.ZipFile(sys.argv[1]); tmp=pathlib.Path(sys.argv[2]+'.tmp'); shutil.rmtree(tmp,True); z.extractall(tmp); inner=next(tmp.iterdir()); shutil.rmtree(sys.argv[2],True); shutil.move(str(inner), sys.argv[2]); shutil.rmtree(tmp,True)" "$zip_tmp" "$SRC_DIR"
      rm -f "$zip_tmp"
      uv pip install --python "$VENV_DIR/bin/python" --default-index "$pypi_idx" --upgrade "$SRC_DIR"
    else
      return 1
    fi
    mkdir -p "$HOME/.local/bin"
    ln -sf "$VENV_DIR/bin/owhen" "$HOME/.local/bin/owhen"
  }
  run_step "安装 Python 3.12 与 OnlyWhen 核心服务" install_onlywhen_core

  OWHEN_BIN="$VENV_DIR/bin/owhen"
fi

# ---------------------------------------------------------------------------
# Step 3: Start service & optionally enable autostart via single source (owhen)
# ---------------------------------------------------------------------------
start_service() {
  "$OWHEN_BIN" --home "$HOME_DIR" start
  if [ "$INSTALLED_MAC_APP" -eq 1 ]; then
    open -a "/Applications/OnlyWhen.app" 2>/dev/null || true
  fi
}
run_step "启动后台服务 (127.0.0.1:$PORT)" start_service

if [ "$WANT_AUTOSTART" = "yes" ]; then
  run_step "配置登录开机自启" "$OWHEN_BIN" --home "$HOME_DIR" autostart on
fi

# ---------------------------------------------------------------------------
# Step 4: Configure / auto-install selected default AI engine
# ---------------------------------------------------------------------------
if [ -n "$SELECTED_ENGINE" ] && [ "$SELECTED_ENGINE" != "skip" ]; then
  NEEDS_INST=1
  if [ "${#INSTALLED_ENGINES[@]}" -gt 0 ]; then
    for spec in "${INSTALLED_ENGINES[@]}"; do
      if [ "${spec%%|*}" = "$SELECTED_ENGINE" ]; then NEEDS_INST=0; break; fi
    done
  fi
  configure_engine() {
    if [ "$NEEDS_INST" -eq 1 ]; then
      local init_resp
      init_resp="$(curl -fsS -X POST "http://127.0.0.1:$PORT/api/harnesses/install" \
        -H "Content-Type: application/json" \
        -d "{\"name\":\"$SELECTED_ENGINE\"}")"
      if printf "%s" "$init_resp" | grep -q '"status"[[:space:]]*:[[:space:]]*"running"'; then
        local i
        for ((i = 0; i < 150; i++)); do
          sleep 2
          local st
          st="$(curl -fsS "http://127.0.0.1:$PORT/api/harnesses/upgrade/status?name=$SELECTED_ENGINE")"
          if printf "%s" "$st" | grep -q '"status"[[:space:]]*:[[:space:]]*"done"'; then break; fi
          if printf "%s" "$st" | grep -q '"status"[[:space:]]*:[[:space:]]*"error"'; then
            echo "$st"
            return 1
          fi
        done
      fi
    fi
    curl -fsS -X POST "http://127.0.0.1:$PORT/api/harnesses/use" \
      -H "Content-Type: application/json" \
      -d "{\"provider\":\"$SELECTED_ENGINE\"}" >/dev/null
  }
  if [ "$NEEDS_INST" -eq 1 ]; then
    run_step "安装并启用默认引擎 ($SELECTED_ENGINE)" configure_engine
  else
    run_step "启用本机默认引擎 ($SELECTED_ENGINE)" configure_engine
  fi
fi

# ---------------------------------------------------------------------------
# Step 5: Generate E2EE link code & copy to clipboard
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
# Restrained Completion Card (Claude Code / Bun style)
# ---------------------------------------------------------------------------
printf "  %s│%s\n" "$C_DIM" "$C_RST"
printf "  %s╭──────────────────────────────────────────────────────────────────╮%s\n" "$C_GRN" "$C_RST"
printf "  %s│%s  %s%s✓ OnlyWhen 安装完成，连接码已生成（macOS 已自动复制到剪贴板）%s   %s│%s\n" "$C_GRN" "$C_RST" "$C_BLD" "$C_GRN" "$C_RST" "$C_GRN" "$C_RST"
printf "  %s╰──────────────────────────────────────────────────────────────────╯%s\n\n" "$C_GRN" "$C_RST"
printf "  %s%s%s%s\n\n" "$C_BLD" "$C_CYN" "$LINK_URI" "$C_RST"
printf "  %s下一步：%s在另一台电脑打开 OnlyWhen →「+ 连接新设备」粘贴上方连接码\n\n" "$C_BLD" "$C_RST"
if [ "$WANT_AUTOSTART" = "yes" ]; then
  printf "  %s已配置开机自动运行 · 随时可运行 owhen --help 查看管理命令%s\n\n" "$C_DIM" "$C_RST"
else
  printf "  %s之后需要手动启动或开启自启：%s\n" "$C_DIM" "$C_RST"
  printf "    %sowhen start%s            %s启动后台服务%s\n" "$C_CYN" "$C_RST" "$C_DIM" "$C_RST"
  printf "    %sowhen autostart on%s     %s开启开机自动启动%s\n\n" "$C_CYN" "$C_RST" "$C_DIM" "$C_RST"
fi
