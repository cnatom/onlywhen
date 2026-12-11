# OnlyWhen - Windows One-Line Installer & Remote Link Setup
# Usage (CMD / PowerShell / Git Bash / Win+R):
#   powershell -c "irm https://onlywhen.atengmu.top/install.ps1 | iex"

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

try { chcp.com 65001 | Out-Null } catch {}
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    [Console]::InputEncoding  = [System.Text.UTF8Encoding]::new($false)
} catch {}

$RepoUrl      = if ($env:ONLYWHEN_REPO_URL) { $env:ONLYWHEN_REPO_URL } else { 'https://github.com/cnatom/onlywhen.git' }
$RepoZipUrls  = @(
    'https://onlywhen.atengmu.top/onlywhen-main.zip',
    'https://github.com/cnatom/onlywhen/archive/refs/heads/main.zip'
)
$ManifestUrl  = 'https://onlywhen.atengmu.top/latest.json'
$RelayUrl     = if ($env:ONLYWHEN_DEFAULT_RELAY_URL) { $env:ONLYWHEN_DEFAULT_RELAY_URL } else { 'https://onlywhen-relay.atengmu.top' }
$HomeDir      = if ($env:ONLYWHEN_HOME) { $env:ONLYWHEN_HOME } else { Join-Path $HOME '.onlywhen' }
$VenvDir      = Join-Path $HomeDir 'venv'
$SrcDir       = Join-Path $HomeDir 'src'
$LogFile      = Join-Path $HomeDir 'install.log'
$Port         = 18790

New-Item -ItemType Directory -Force -Path $HomeDir | Out-Null
Set-Content -Path $LogFile -Value ("=== OnlyWhen Install Log $(Get-Date -Format o) ===`r`n") -Encoding UTF8

# ---------------------------------------------------------------------------
# Terminal UI helpers (zero-dependency Clack / npx skills add style)
# ---------------------------------------------------------------------------
$UseColor = $false
try {
    if (-not $env:NO_COLOR -and (($Host.UI -and $Host.UI.SupportsVirtualTerminal) -or $env:WT_SESSION -or $env:TERM_PROGRAM)) {
        $UseColor = $true
    }
} catch {}

$IsInteractive = $false
try {
    if (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected -and $env:CI -ne 'true') {
        $IsInteractive = $true
    }
} catch {}

$ESC   = [char]27
$C_RST = if ($UseColor) { "$ESC[0m" } else { '' }
$C_BLD = if ($UseColor) { "$ESC[1m" } else { '' }
$C_DIM = if ($UseColor) { "$ESC[2m" } else { '' }
$C_GRN = if ($UseColor) { "$ESC[32m" } else { '' }
$C_RED = if ($UseColor) { "$ESC[31m" } else { '' }
$C_CYN = if ($UseColor) { "$ESC[36m" } else { '' }
$CLR   = if ($UseColor) { "$ESC[2K" } else { '' }

function Write-Banner {
    Write-Host ""
    Write-Host "  ${C_BLD}${C_CYN}◆ OnlyWhen${C_RST} ${C_DIM}· 一键安装与跨设备连接${C_RST}"
    Write-Host "  ${C_DIM}│${C_RST}"
}

function Write-StepDone([string]$Label, [double]$Seconds, [string]$Detail = '') {
    $timeTxt = "{0:F1}s" -f $Seconds
    $extra   = if ($Detail) { " ${C_DIM}($Detail)${C_RST}" } else { '' }
    Write-Host "`r${CLR}  ${C_GRN}✓${C_RST} ${Label}${extra}  ${C_DIM}${timeTxt}${C_RST}"
}

function Write-StepFail([string]$Label, [string]$Reason) {
    Write-Host "`r${CLR}  ${C_RED}✗${C_RST} ${Label}"
    Write-Host "  ${C_DIM}│${C_RST}"
    Write-Host "  ${C_RED}错误：${C_RST}${Reason}"
    Write-Host "  ${C_DIM}详细日志已保存至：${LogFile}${C_RST}"
    Write-Host ""
}

function Read-MenuChoice {
    param(
        [string]$Title,
        [array]$Items,
        [int]$DefaultIndex = 0,
        [string]$EnvOverride = ''
    )
    if ($EnvOverride) {
        foreach ($it in $Items) {
            if (-not $it.Header -and $it.Value -eq $EnvOverride) {
                Write-Host "  ${C_GRN}✓${C_RST} ${Title}：${C_DIM}$($it.Short)${C_RST}"
                return $it.Value
            }
        }
    }
    $selectable = @()
    for ($i = 0; $i -lt $Items.Count; $i++) {
        if (-not $Items[$i].Header) { $selectable += $i }
    }
    $pos = 0
    for ($k = 0; $k -lt $selectable.Count; $k++) {
        if ($selectable[$k] -eq $DefaultIndex) { $pos = $k; break }
    }
    if (-not $IsInteractive -or -not $UseColor) {
        $chosen = $Items[$selectable[$pos]]
        Write-Host "  ${C_GRN}✓${C_RST} ${Title}：${C_DIM}$($chosen.Short)${C_RST}"
        return $chosen.Value
    }

    $totalLines = $Items.Count + 1
    $render = {
        param([int]$curIdx, [bool]$first)
        if (-not $first) {
            Write-Host -NoNewline "$ESC[${totalLines}A"
        }
        Write-Host "${CLR}  ${C_CYN}◇${C_RST} ${C_BLD}${Title}${C_RST} ${C_DIM}(↑↓ 移动，回车确认)${C_RST}"
        for ($i = 0; $i -lt $Items.Count; $i++) {
            $it = $Items[$i]
            if ($it.Header) {
                Write-Host "${CLR}  ${C_DIM}│  $($it.Label)${C_RST}"
            } elseif ($i -eq $curIdx) {
                Write-Host "${CLR}  ${C_DIM}│${C_RST}  ${C_CYN}● $($it.Label)${C_RST}"
            } else {
                Write-Host "${CLR}  ${C_DIM}│${C_RST}  ${C_DIM}○ $($it.Label)${C_RST}"
            }
        }
    }

    Write-Host -NoNewline "$ESC[?25l"
    try {
        & $render $selectable[$pos] $true
        while ($true) {
            $key = [Console]::ReadKey($true)
            if ($key.Key -eq [ConsoleKey]::UpArrow -or $key.KeyChar -eq 'k') {
                $pos = ($pos - 1 + $selectable.Count) % $selectable.Count
                & $render $selectable[$pos] $false
            } elseif ($key.Key -eq [ConsoleKey]::DownArrow -or $key.KeyChar -eq 'j') {
                $pos = ($pos + 1) % $selectable.Count
                & $render $selectable[$pos] $false
            } elseif ($key.Key -eq [ConsoleKey]::Enter) {
                break
            } elseif ($key.Key -eq [ConsoleKey]::Escape) {
                Write-Host -NoNewline "$ESC[?25h"
                Write-Host ""
                exit 130
            }
        }
    } finally {
        Write-Host -NoNewline "$ESC[?25h"
    }

    # Collapse menu into single confirmed line
    Write-Host -NoNewline "$ESC[${totalLines}A"
    for ($l = 0; $l -lt $totalLines; $l++) {
        Write-Host "${CLR}"
    }
    Write-Host -NoNewline "$ESC[${totalLines}A"
    $chosen = $Items[$selectable[$pos]]
    Write-Host "  ${C_GRN}✓${C_RST} ${Title}：${C_DIM}$($chosen.Short)${C_RST}"
    return $chosen.Value
}

function Resolve-PypiIndex {
    if ($env:UV_DEFAULT_INDEX) { return $env:UV_DEFAULT_INDEX }
    if ($env:PIP_INDEX_URL)    { return $env:PIP_INDEX_URL }
    foreach ($idx in @(
        'https://pypi.org/simple/',
        'https://mirrors.aliyun.com/pypi/simple/',
        'https://pypi.tuna.tsinghua.edu.cn/simple/'
    )) {
        try {
            $req = [System.Net.HttpWebRequest]::Create($idx)
            $req.Method = 'HEAD'
            $req.Timeout = 2500
            $resp = $req.GetResponse()
            $resp.Dispose()
            return $idx
        } catch {}
    }
    return 'https://mirrors.aliyun.com/pypi/simple/'
}

function Invoke-Logged([string]$Exe, [string[]]$Arguments) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } | Out-File -FilePath $LogFile -Append -Encoding UTF8
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Invoke-Step {
    param([string]$Label, [scriptblock]$Action)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    if ($UseColor) {
        Write-Host -NoNewline "  ${C_CYN}⠋${C_RST} ${Label}..."
    } else {
        Write-Host "  - ${Label}..."
    }
    try {
        $result = & $Action
        $sw.Stop()
        $detail = if ($result -is [string] -and $result.Length -gt 0 -and $result.Length -lt 64) { $result } else { '' }
        Write-StepDone -Label $Label -Seconds $sw.Elapsed.TotalSeconds -Detail $detail
        return $result
    } catch {
        $sw.Stop()
        Add-Content -Path $LogFile -Value ("`r`n[ERROR][$Label] " + $_.Exception.Message + "`r`n" + $_.ScriptStackTrace) -Encoding UTF8
        Write-StepFail -Label $Label -Reason $_.Exception.Message
        exit 1
    }
}

function Download-WithProgress([string]$Url, [string]$DestPath, [string]$Label) {
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.UserAgent = 'OnlyWhen-Installer/0.3'
    $req.Timeout = 30000
    $resp = $req.GetResponse()
    $total = $resp.ContentLength
    $inStream = $resp.GetResponseStream()
    $outStream = [System.IO.File]::Create($DestPath)
    try {
        $buf = New-Object byte[] 65536
        [long]$done = 0
        $lastDraw = 0
        while (($read = $inStream.Read($buf, 0, $buf.Length)) -gt 0) {
            $outStream.Write($buf, 0, $read)
            $done += $read
            $ms = $sw.ElapsedMilliseconds
            if ($UseColor -and ($ms - $lastDraw -ge 80 -or ($total -gt 0 -and $done -ge $total))) {
                $lastDraw = $ms
                $mb = "{0:F1} MB" -f ($done / 1MB)
                if ($total -gt 0) {
                    $pct = [math]::Min(100, [math]::Floor(($done * 100.0) / $total))
                    $filled = [math]::Floor($pct / 5)
                    $bar = ('█' * $filled) + ('░' * (20 - $filled))
                    Write-Host -NoNewline "`r${CLR}  ${C_CYN}↓${C_RST} ${Label}  ${C_CYN}${bar}${C_RST} ${pct}% ${C_DIM}(${mb})${C_RST}"
                } else {
                    Write-Host -NoNewline "`r${CLR}  ${C_CYN}↓${C_RST} ${Label}  ${C_DIM}${mb}${C_RST}"
                }
            }
        }
    } finally {
        $outStream.Dispose()
        $inStream.Dispose()
        $resp.Dispose()
    }
    $sw.Stop()
    $sizeMb = "{0:F1} MB" -f ((Get-Item $DestPath).Length / 1MB)
    Write-StepDone -Label $Label -Seconds $sw.Elapsed.TotalSeconds -Detail $sizeMb
}

function Add-ToUserPath([string]$Dir) {
    if (-not (Test-Path $Dir)) { return }
    $cur = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $cur) { $cur = '' }
    $parts = $cur -split ';' | Where-Object { $_ }
    if ($parts -notcontains $Dir) {
        $next = ($parts + $Dir) -join ';'
        [Environment]::SetEnvironmentVariable('Path', $next, 'User')
    }
    if (($env:Path -split ';') -notcontains $Dir) {
        $env:Path = "$Dir;$env:Path"
    }
}

# ---------------------------------------------------------------------------
# Upfront 3-step interactive selection (Clack / npx skills add style)
# ---------------------------------------------------------------------------
Write-Banner

$ArchInfo = Invoke-Step -Label '检测系统环境' -Action {
    $arch = $env:PROCESSOR_ARCHITECTURE
    if (-not $arch) { $arch = 'AMD64' }
    $osCaption = 'Windows'
    try {
        $cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction Stop
        $build = [int]$cv.CurrentBuildNumber
        $verName = if ($build -ge 22000) { 'Windows 11' } else { 'Windows 10' }
        $ed = if ($cv.EditionID) { " $($cv.EditionID)" } else { '' }
        $osCaption = "$verName$ed"
    } catch {}
    "$osCaption · $arch"
}

# Question 1: Desktop App vs Core Service (default: Desktop App)
$WantDesktopChoice = Read-MenuChoice -Title '安装方式' -DefaultIndex 0 -EnvOverride $(if ($env:ONLYWHEN_INSTALL_DESKTOP -eq '0') { 'core' } elseif ($env:ONLYWHEN_INSTALL_DESKTOP -eq '1') { 'desktop' } else { '' }) -Items @(
    @{ Header = $false; Value = 'desktop'; Label = '完整桌面客户端（含图形界面与后台服务）'; Short = '完整桌面客户端' },
    @{ Header = $false; Value = 'core';    Label = '仅安装后台服务（轻量 · 适合作为被远程连接的电脑）'; Short = '仅后台服务' }
)

# Scan already-installed CLI harnesses for grouped engine picker
$EngineDefs = @(
    @{ Name = 'opencode'; Bin = 'opencode'; Plain = 'OpenCode';    UninstLabel = 'OpenCode 免费模型（推荐 · 免登录 / 免 API Key，即开即用）' },
    @{ Name = 'claude';   Bin = 'claude';   Plain = 'Claude Code'; UninstLabel = 'Claude Code（需要 Claude 账号）' },
    @{ Name = 'codex';    Bin = 'codex';    Plain = 'Codex';       UninstLabel = 'Codex（需要 ChatGPT / OpenAI 账号）' },
    @{ Name = 'hermes';   Bin = 'hermes';   Plain = 'Hermes';      UninstLabel = 'Hermes（本地开源 Agent）' }
)
$InstalledEngines = @()
$MissingEngines   = @()
foreach ($edef in $EngineDefs) {
    $foundBin = Get-Command $edef.Bin -ErrorAction SilentlyContinue
    if (-not $foundBin) {
        $cand1 = Join-Path $HomeDir ("tools\bin\" + $edef.Bin + ".exe")
        $cand2 = Join-Path $HomeDir ("tools\npm-global\" + $edef.Bin + ".cmd")
        if ((Test-Path $cand1) -or (Test-Path $cand2)) { $foundBin = $true }
    }
    if ($foundBin) { $InstalledEngines += $edef } else { $MissingEngines += $edef }
}

$EngineMenu = @()
$DefaultEngineIdx = 0
if ($InstalledEngines.Count -gt 0) {
    $EngineMenu += @{ Header = $true; Label = '已安装' }
    $DefaultEngineIdx = $EngineMenu.Count
    foreach ($e in $InstalledEngines) {
        $EngineMenu += @{ Header = $false; Value = $e.Name; Label = $e.Plain; Short = $e.Plain }
    }
}
if ($MissingEngines.Count -gt 0) {
    $EngineMenu += @{ Header = $true; Label = '未安装（自动安装）' }
    if ($InstalledEngines.Count -eq 0) { $DefaultEngineIdx = $EngineMenu.Count }
    foreach ($e in $MissingEngines) {
        $EngineMenu += @{ Header = $false; Value = $e.Name; Label = $e.UninstLabel; Short = $e.Plain }
    }
}
$EngineMenu += @{ Header = $false; Value = 'skip'; Label = '暂不配置（稍后在桌面端「引擎」页选择）'; Short = '暂不配置' }

$SelectedEngine = Read-MenuChoice -Title '默认 AI 引擎' -DefaultIndex $DefaultEngineIdx -EnvOverride ($env:ONLYWHEN_ENGINE) -Items $EngineMenu

# Question 3: Autostart
$WantAutostartChoice = Read-MenuChoice -Title '开机自动启动' -DefaultIndex 0 -EnvOverride $(if ($env:ONLYWHEN_AUTOSTART -eq '0') { 'no' } elseif ($env:ONLYWHEN_AUTOSTART -eq '1') { 'yes' } else { '' }) -Items @(
    @{ Header = $false; Value = 'yes'; Label = '是，登录系统后自动后台运行（推荐）'; Short = '已开启' },
    @{ Header = $false; Value = 'no';  Label = '否，需要时手动运行 owhen start'; Short = '暂不开启' }
)

Write-Host "  ${C_DIM}│${C_RST}"

# ---------------------------------------------------------------------------
# Step 1: Optional native Desktop Installer via latest.json
# ---------------------------------------------------------------------------
$InstalledDesktop = $false
$DesktopExePath   = $null
if ($WantDesktopChoice -eq 'desktop') {
    try {
        $manifest = Invoke-RestMethod -Uri $ManifestUrl -Headers @{ 'User-Agent' = 'OnlyWhen-Installer/0.3' } -TimeoutSec 4 -ErrorAction Stop
        $winAsset = $manifest.windows_x64
        if ($winAsset -and $winAsset.url) {
            $installerTmp = Join-Path $env:TEMP 'OnlyWhen-Setup.exe'
            Download-WithProgress -Url ([string]$winAsset.url) -DestPath $installerTmp -Label '下载 OnlyWhen 桌面端'
            Invoke-Step -Label '安装 OnlyWhen 桌面端' -Action {
                if ($winAsset.sha256) {
                    $actual = (Get-FileHash -Path $installerTmp -Algorithm SHA256).Hash.ToLowerInvariant()
                    if ($actual -ne ([string]$winAsset.sha256).ToLowerInvariant()) {
                        throw "安装包校验失败 (SHA256 mismatch)"
                    }
                }
                $p = Start-Process -FilePath $installerTmp -ArgumentList '/S' -Wait -PassThru
                if ($p.ExitCode -ne 0) { throw "安装程序返回退出码 $($p.ExitCode)" }
                Remove-Item -Force $installerTmp -ErrorAction SilentlyContinue
                foreach ($cand in @(
                    (Join-Path $env:LOCALAPPDATA 'Programs\OnlyWhen\OnlyWhen.exe'),
                    (Join-Path $env:LOCALAPPDATA 'OnlyWhen\OnlyWhen.exe'),
                    (Join-Path $env:ProgramFiles 'OnlyWhen\OnlyWhen.exe')
                )) {
                    if (Test-Path $cand) { $script:DesktopExePath = $cand; break }
                }
                $script:InstalledDesktop = $true
                '桌面端已安装'
            } | Out-Null
        }
    } catch {
        Add-Content -Path $LogFile -Value "[INFO] Desktop release unavailable or skipped ($($_.Exception.Message)); installing core CLI.`r`n" -Encoding UTF8
    }
}

# ---------------------------------------------------------------------------
# Step 2: Install OnlyWhen CLI & Core Runtime via uv (zero-restart Python 3.12)
# ---------------------------------------------------------------------------
$UvExe = Invoke-Step -Label '准备运行环境 (uv)' -Action {
    $found = Get-Command uv -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    $uvLocal = Join-Path $HOME '.local\bin\uv.exe'
    if (-not (Test-Path $uvLocal)) {
        $uvScript = (Invoke-RestMethod -Uri 'https://astral.sh/uv/install.ps1' -TimeoutSec 20).TrimStart([char]0xFEFF)
        $uvTmpPs1 = Join-Path $env:TEMP 'onlywhen-install-uv.ps1'
        [System.IO.File]::WriteAllText($uvTmpPs1, $uvScript, [System.Text.UTF8Encoding]::new($false))
        try {
            $uvExit = Invoke-Logged 'powershell.exe' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $uvTmpPs1)
        } finally {
            Remove-Item -Force $uvTmpPs1 -ErrorAction SilentlyContinue
        }
        if ($uvExit -ne 0) { throw "uv 安装失败 (退出码 $uvExit)，详见 $LogFile" }
    }
    Add-ToUserPath (Join-Path $HOME '.local\bin')
    Add-ToUserPath (Join-Path $HOME '.cargo\bin')
    $found2 = Get-Command uv -ErrorAction SilentlyContinue
    if ($found2) { return $found2.Source }
    if (Test-Path $uvLocal) { return $uvLocal }
    throw '未能自动安装 uv，请检查网络连接'
}

Invoke-Step -Label '安装 Python 3.12 与 OnlyWhen 核心服务' -Action {
    if (-not (Test-Path (Join-Path $VenvDir 'Scripts\python.exe'))) {
        $rc = Invoke-Logged $UvExe @('venv', '--python', '3.12', $VenvDir)
        if ($rc -ne 0) { throw '创建 Python 3.12 虚拟环境失败，详见日志' }
    }
    $venvPy = Join-Path $VenvDir 'Scripts\python.exe'
    $pypiIdx = Resolve-PypiIndex
    Add-Content -Path $LogFile -Value "[INFO] Using PyPI index: $pypiIdx" -Encoding UTF8
    $zipPath = Join-Path $env:TEMP 'onlywhen-main.zip'
    $downloaded = $false
    foreach ($zUrl in $RepoZipUrls) {
        try {
            Invoke-WebRequest -Uri $zUrl -OutFile $zipPath -UseBasicParsing -TimeoutSec 30 -ErrorAction Stop
            $downloaded = $true
            break
        } catch {
            Add-Content -Path $LogFile -Value "[WARN] Failed to fetch ${zUrl}: $($_.Exception.Message)" -Encoding UTF8
        }
    }
    if (-not $downloaded) { throw '下载 OnlyWhen 源码包失败，请检查网络连接' }
    Remove-Item -Recurse -Force $SrcDir -ErrorAction SilentlyContinue
    $extractTmp = Join-Path $env:TEMP 'onlywhen-extract'
    Remove-Item -Recurse -Force $extractTmp -ErrorAction SilentlyContinue
    Expand-Archive -Path $zipPath -DestinationPath $extractTmp -Force
    $inner = Get-ChildItem -Path $extractTmp -Directory | Select-Object -First 1
    Move-Item -Path $inner.FullName -Destination $SrcDir
    Remove-Item -Force $zipPath -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $extractTmp -ErrorAction SilentlyContinue
    Get-Process -Name 'owhen' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 300
    $rc = Invoke-Logged $UvExe @('pip', 'install', '--python', $venvPy, '--default-index', $pypiIdx, '--upgrade', $SrcDir)
    if ($rc -ne 0) { throw '安装 OnlyWhen 依赖失败，请查看日志' }
    Add-ToUserPath (Join-Path $VenvDir 'Scripts')
    'Python 3.12'
} | Out-Null

$OwhenExe = Join-Path $VenvDir 'Scripts\owhen.exe'
if (-not (Test-Path $OwhenExe)) {
    throw "未找到 owhen.exe：$OwhenExe"
}

# ---------------------------------------------------------------------------
# Step 3: Start service & optionally enable autostart via single source (owhen)
# ---------------------------------------------------------------------------
Invoke-Step -Label '启动后台服务' -Action {
    $rc = Invoke-Logged $OwhenExe @('--home', $HomeDir, 'start')
    if ($rc -ne 0) { throw "本地服务启动失败，详见 $LogFile" }
    if ($InstalledDesktop -and $DesktopExePath) {
        Start-Process -FilePath $DesktopExePath
    }
    "127.0.0.1:$Port"
} | Out-Null

if ($WantAutostartChoice -eq 'yes') {
    Invoke-Step -Label '配置登录开机自启' -Action {
        $rc = Invoke-Logged $OwhenExe @('--home', $HomeDir, 'autostart', 'on')
        if ($rc -ne 0) { throw '注册开机自启失败，详见日志' }
        '已开启'
    } | Out-Null
}

# ---------------------------------------------------------------------------
# Step 4: Configure / auto-install selected default AI engine
# ---------------------------------------------------------------------------
if ($SelectedEngine -and $SelectedEngine -ne 'skip') {
    $needsInstall = $true
    foreach ($ie in $InstalledEngines) {
        if ($ie.Name -eq $SelectedEngine) { $needsInstall = $false; break }
    }
    if ($needsInstall) {
        Invoke-Step -Label "安装并启用默认引擎 ($SelectedEngine)" -Action {
            $body = @{ name = $SelectedEngine } | ConvertTo-Json -Compress
            $st = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/harnesses/install" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 20
            if ($st.status -eq 'running') {
                for ($i = 0; $i -lt 150; $i++) {
                    Start-Sleep -Seconds 2
                    $cur = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/harnesses/upgrade/status?name=$SelectedEngine" -TimeoutSec 10
                    if ($cur.status -eq 'done') { break }
                    if ($cur.status -eq 'error') { throw ($cur.message) }
                }
            }
            $useBody = @{ provider = $SelectedEngine } | ConvertTo-Json -Compress
            Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/harnesses/use" -Method Post -ContentType 'application/json' -Body $useBody -TimeoutSec 10 | Out-Null
            '已就绪'
        } | Out-Null
    } else {
        Invoke-Step -Label "启用本机默认引擎 ($SelectedEngine)" -Action {
            $useBody = @{ provider = $SelectedEngine } | ConvertTo-Json -Compress
            Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/harnesses/use" -Method Post -ContentType 'application/json' -Body $useBody -TimeoutSec 10 | Out-Null
            '已启用'
        } | Out-Null
    }
}

# ---------------------------------------------------------------------------
# Step 5: Generate E2EE link code & copy to clipboard
# ---------------------------------------------------------------------------
$LinkUri = Invoke-Step -Label '生成端到端加密连接码' -Action {
    $payload = @{ relay_url = $RelayUrl } | ConvertTo-Json -Compress
    $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/link/init" -Method Post -ContentType 'application/json' -Body $payload -TimeoutSec 10
    if (-not $resp.ok -or -not $resp.link_uri) {
        throw '未能生成连接码'
    }
    try { Set-Clipboard -Value ([string]$resp.link_uri) } catch {}
    [string]$resp.link_uri
}

# ---------------------------------------------------------------------------
# Completion Card
# ---------------------------------------------------------------------------
$WebUrl = "http://127.0.0.1:$Port"
Write-Host "  ${C_DIM}│${C_RST}"
Write-Host "  ${C_GRN}╭──────────────────────────────────────────────────────────────────╮${C_RST}"
Write-Host "  ${C_GRN}│${C_RST}  ${C_BLD}${C_GRN}✓ 安装完成！连接码已自动复制到剪贴板${C_RST}                            ${C_GRN}│${C_RST}"
Write-Host "  ${C_GRN}│${C_RST}                                                                  ${C_GRN}│${C_RST}"
Write-Host "  ${C_GRN}│${C_RST}  ${C_DIM}在另一台电脑打开 OnlyWhen →「+ 连接新设备」直接粘贴下方连接码：${C_RST}   ${C_GRN}│${C_RST}"
Write-Host "  ${C_GRN}╰──────────────────────────────────────────────────────────────────╯${C_RST}"
Write-Host ""
Write-Host "  ${C_BLD}${C_CYN}${LinkUri}${C_RST}"
Write-Host ""
if ($WantAutostartChoice -eq 'yes') {
    Write-Host "  ${C_DIM}本机控制台：${WebUrl}   ·   已开启开机自启${C_RST}"
} else {
    Write-Host "  ${C_DIM}本机控制台：${WebUrl}   ·   未开启开机自启${C_RST}"
    Write-Host "  ${C_DIM}手动启动：owhen start   ·   后续开启自启：owhen autostart on${C_RST}"
}
Write-Host "  ${C_DIM}常用命令：owhen status | owhen stop | owhen link | owhen uninstall${C_RST}"
Write-Host ""

# If launched standalone from Win+R (parent is explorer.exe), pause before closing
try {
    $selfProc = Get-CimInstance Win32_Process -Filter "ProcessId=$PID" -ErrorAction Stop
    $parentProc = Get-CimInstance Win32_Process -Filter "ProcessId=$($selfProc.ParentProcessId)" -ErrorAction Stop
    if ($parentProc.Name -ieq 'explorer.exe') {
        Write-Host "  ${C_DIM}按回车键关闭此窗口...${C_RST}"
        [void](Read-Host)
    }
} catch {}
