# One-line installer for OnlyWhen (Windows PowerShell)
# Usage: irm https://raw.githubusercontent.com/cnatom/onlywhen/main/install.ps1 | iex
$ErrorActionPreference = "Stop"

$RepoUrl = if ($env:ONLYWHEN_REPO) { $env:ONLYWHEN_REPO } else { "https://github.com/cnatom/onlywhen.git" }
$InstallDir = if ($env:ONLYWHEN_HOME) { $env:ONLYWHEN_HOME } else { Join-Path $HOME "onlywhen" }

Write-Host "Installing OnlyWhen into $InstallDir ..." -ForegroundColor Cyan

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "git is required. Install Git for Windows first: https://git-scm.com/download/win"
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv package manager..."
    irm https://astral.sh/uv/install.ps1 | iex
    $env:Path = "$HOME\.local\bin;$HOME\.cargo\bin;$env:Path"
}

if (Test-Path (Join-Path $InstallDir ".git")) {
    Write-Host "Updating existing checkout..."
    git -C $InstallDir pull --ff-only origin main
} else {
    git clone $RepoUrl $InstallDir
}

Set-Location $InstallDir
uv venv --python 3.13
uv pip install --python (Join-Path $InstallDir ".venv\Scripts\python.exe") -e ".[caldav]"

Write-Host ""
Write-Host "OnlyWhen installed! Launching the 3-input browser Setup Wizard..." -ForegroundColor Green
& (Join-Path $InstallDir ".venv\Scripts\owhen.exe") --home $InstallDir setup
