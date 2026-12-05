# Deploying OnlyWhen

OnlyWhen runs locally with zero external databases or cloud lock-in.

## 1. Install

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/cnatom/onlywhen/main/install.sh | sh

# Windows PowerShell
irm https://raw.githubusercontent.com/cnatom/onlywhen/main/install.ps1 | iex
```

## 2. Connect Your Harness (Zero API Key)

```bash
owhen harness list
owhen harness use codex     # or: opencode | hermes | claude | direct-api | auto
```

## 3. Toggle Your Outputs

```bash
owhen output list
owhen output enable html
owhen output enable email   # optional
owhen output test html
```

## 4. Register Background Services

```bash
owhen service install
owhen service status
```

This registers native OS background tasks (LaunchAgents on macOS, windowless Scheduled Tasks via `pythonw.exe` on Windows, systemd user units on Linux):
- **Tick Runner (`owhen run`)**: Runs every 5 minutes under a process lock.
- **Local Console & Action Server (`owhen action-server`)**: Serves `/ui` and `/feed` on `127.0.0.1` only (reverse-proxy headers are rejected with `403`).
- **Mail Watcher (`owhen watch`)**: Optional IMAP inbox & reply sentinel when email input is enabled.

## 5. Docker (Optional)

```bash
cp config/config.example.toml config/config.toml
docker compose up -d
```
