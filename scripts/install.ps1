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
$PathModified = $false

New-Item -ItemType Directory -Force -Path $HomeDir | Out-Null
[System.IO.File]::WriteAllText($LogFile, "=== OnlyWhen Install Log $(Get-Date -Format o) ===`r`n", [System.Text.UTF8Encoding]::new($false))

# ---------------------------------------------------------------------------
# Terminal UI helpers (zero-dependency Clack style via [Console]::Write)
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

$ESC    = [char]27
$C_RST  = if ($UseColor) { "$ESC[0m" } else { '' }
$C_BLD  = if ($UseColor) { "$ESC[1m" } else { '' }
$C_DIM  = if ($UseColor) { "$ESC[2m" } else { '' }
$C_GRN  = if ($UseColor) { "$ESC[32m" } else { '' }
$C_RED  = if ($UseColor) { "$ESC[31m" } else { '' }
$C_CYN  = if ($UseColor) { "$ESC[36m" } else { '' }
$CLR    = if ($UseColor) { "$ESC[2K" } else { '' }
$FRAMES = @('⠋','⠙','⠹','⠸','⠼','⠴','⠦','⠧','⠇','⠏')

function Out-Raw([string]$Text) {
    try { [Console]::Write($Text) } catch { Write-Host -NoNewline $Text }
}

function Out-Line([string]$Text = '') {
    Out-Raw ($Text + "`r`n")
}

function Write-Banner {
    Out-Line ""
    Out-Line "  ${C_BLD}${C_CYN}◆ OnlyWhen${C_RST} ${C_DIM}· 一键安装与跨设备连接${C_RST}"
    Out-Line "  ${C_DIM}│${C_RST}"
}

function Write-StepDone([string]$Label, [double]$Seconds, [string]$Detail = '') {
    $timeTxt = "{0:F1}s" -f $Seconds
    $extra   = if ($Detail) { " ${C_DIM}($Detail)${C_RST}" } else { '' }
    Out-Line "`r${CLR}  ${C_GRN}✓${C_RST} ${Label}${extra}  ${C_DIM}${timeTxt}${C_RST}"
}

function Write-StepFail([string]$Label, [string]$Reason) {
    Out-Line "`r${CLR}  ${C_RED}✗${C_RST} ${Label}"
    Out-Line "  ${C_DIM}│${C_RST}"
    Out-Line "  ${C_RED}错误：${C_RST}${Reason}"
    Out-Line "  ${C_DIM}详细日志已保存至：${LogFile}${C_RST}"
    Out-Line ""
}

function Get-DisplayCols([string]$Text) {
    $cols = 0
    foreach ($c in $Text.ToCharArray()) {
        $cols += if ([int]$c -gt 127) { 2 } else { 1 }
    }
    return $cols
}

function Trim-ToCols([string]$Text, [int]$MaxCols) {
    if ($MaxCols -le 3) { return '' }
    $sb = [System.Text.StringBuilder]::new()
    $cols = 0
    foreach ($c in $Text.ToCharArray()) {
        $w = if ([int]$c -gt 127) { 2 } else { 1 }
        if (($cols + $w) -gt ($MaxCols - 3)) {
            [void]$sb.Append('...')
            return $sb.ToString()
        }
        [void]$sb.Append($c)
        $cols += $w
    }
    return $sb.ToString()
}

function Write-SpinnerFrame {
    param(
        [int]$Tick,
        [string]$Label,
        [double]$Seconds,
        [string]$SubStatus = '',
        [int]$Percent = -1
    )
    if (-not $UseColor) { return }
    $winW = 80
    try { if ([Console]::WindowWidth -gt 24) { $winW = [Console]::WindowWidth } } catch {}
    $ch = $FRAMES[$Tick % $FRAMES.Count]
    $t  = "{0:F1}s" -f $Seconds

    $barPart = ''
    $barCols = 0
    if ($Percent -ge 0) {
        $pct = [math]::Min(100, [math]::Max(0, $Percent))
        $filled = [math]::Floor(($pct * 12) / 100)
        $bar = ('█' * $filled) + ('░' * (12 - $filled))
        $pctTxt = "{0,3}%" -f $pct
        $barPart = "  ${C_CYN}${bar}${C_RST} ${pctTxt}"
        $barCols = 19
    }

    $usedCols = 5 + (Get-DisplayCols $Label) + $barCols + $t.Length + 5
    $maxSub = $winW - $usedCols - 2
    $tail = ''
    if ($SubStatus -and $maxSub -ge 6) {
        $clean = ($SubStatus -replace '[\r\n\t]+', ' ').Trim()
        if ((Get-DisplayCols $clean) -gt $maxSub) {
            $clean = Trim-ToCols $clean $maxSub
        }
        $tail = " ${C_DIM}· $clean ($t)${C_RST}"
    } else {
        $tail = " ${C_DIM}($t)${C_RST}"
    }
    Out-Raw "`r${CLR}  ${C_CYN}${ch}${C_RST} ${Label}${barPart}${tail}"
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
                Out-Line "  ${C_GRN}✓${C_RST} ${Title}：${C_DIM}$($it.Short)${C_RST}"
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
        Out-Line "  ${C_GRN}✓${C_RST} ${Title}：${C_DIM}$($chosen.Short)${C_RST}"
        return $chosen.Value
    }

    $totalLines = $Items.Count + 1
    $render = {
        param([int]$curIdx, [bool]$first)
        if (-not $first) { Out-Raw "$ESC[${totalLines}A" }
        Out-Line "`r${CLR}  ${C_CYN}◇${C_RST} ${C_BLD}${Title}${C_RST} ${C_DIM}(↑↓ 移动，回车确认)${C_RST}"
        for ($i = 0; $i -lt $Items.Count; $i++) {
            $it = $Items[$i]
            if ($it.Header) {
                Out-Line "`r${CLR}  ${C_DIM}│  $($it.Label)${C_RST}"
            } elseif ($i -eq $curIdx) {
                Out-Line "`r${CLR}  ${C_DIM}│${C_RST}  ${C_CYN}● $($it.Label)${C_RST}"
            } else {
                Out-Line "`r${CLR}  ${C_DIM}│${C_RST}  ${C_DIM}○ $($it.Label)${C_RST}"
            }
        }
    }

    Out-Raw "$ESC[?25l"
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
                Out-Raw "$ESC[?25h`r`n"
                exit 130
            }
        }
    } finally {
        Out-Raw "$ESC[?25h"
    }

    Out-Raw "$ESC[${totalLines}A"
    for ($l = 0; $l -lt $totalLines; $l++) { Out-Line "`r${CLR}" }
    Out-Raw "$ESC[${totalLines}A"
    $chosen = $Items[$selectable[$pos]]
    Out-Line "`r${CLR}  ${C_GRN}✓${C_RST} ${Title}：${C_DIM}$($chosen.Short)${C_RST}"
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

function Format-ArgString([string[]]$Arguments) {
    ($Arguments | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }) -join ' '
}

function Invoke-Logged {
    param(
        [string]$Exe,
        [string[]]$Arguments,
        [string]$SpinnerLabel = '',
        [System.Diagnostics.Stopwatch]$Stopwatch = $null,
        [int]$InitialPct = -1,
        [string]$InitialMsg = '',
        [scriptblock]$StageMapper = $null
    )
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $Exe
    $psi.Arguments = Format-ArgString $Arguments
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $psi.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $psi.StandardErrorEncoding  = [System.Text.UTF8Encoding]::new($false)

    $proc = [System.Diagnostics.Process]::new()
    $proc.StartInfo = $psi
    [void]$proc.Start()

    $outTask = $proc.StandardOutput.ReadLineAsync()
    $errTask = $proc.StandardError.ReadLineAsync()
    $curPct  = $InitialPct
    $curMsg  = $InitialMsg
    $tick = 0
    $localSw = if ($Stopwatch) { $Stopwatch } else { [System.Diagnostics.Stopwatch]::StartNew() }

    $onLine = {
        param([string]$ln)
        [System.IO.File]::AppendAllText($LogFile, $ln + "`r`n", [System.Text.UTF8Encoding]::new($false))
        $trimmed = $ln.Trim()
        if (-not $trimmed) { return }
        if ($StageMapper) {
            $mapped = & $StageMapper $trimmed
            if ($mapped) {
                if ($null -ne $mapped.Pct -and $mapped.Pct -gt $curPct) { $script:_mPct = $mapped.Pct }
                if ($mapped.Msg) { $script:_mMsg = $mapped.Msg }
            }
        } else {
            $script:_mMsg = $trimmed
        }
    }
    $script:_mPct = $curPct
    $script:_mMsg = $curMsg

    while (-not $proc.HasExited -or $outTask -ne $null -or $errTask -ne $null) {
        if ($outTask -ne $null -and $outTask.IsCompleted) {
            $ln = $outTask.Result
            if ($null -eq $ln) { $outTask = $null }
            else {
                & $onLine $ln
                $outTask = $proc.StandardOutput.ReadLineAsync()
            }
        }
        if ($errTask -ne $null -and $errTask.IsCompleted) {
            $ln = $errTask.Result
            if ($null -eq $ln) { $errTask = $null }
            else {
                & $onLine $ln
                $errTask = $proc.StandardError.ReadLineAsync()
            }
        }
        if ($SpinnerLabel) {
            Write-SpinnerFrame -Tick $tick -Label $SpinnerLabel -Seconds $localSw.Elapsed.TotalSeconds -SubStatus $script:_mMsg -Percent $script:_mPct
            $tick++
        }
        Start-Sleep -Milliseconds 100
    }
    $proc.WaitForExit()
    $rc = $proc.ExitCode
    $proc.Dispose()
    return $rc
}

function Invoke-Step {
    param([string]$Label, [scriptblock]$Action)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    if ($UseColor) {
        Write-SpinnerFrame -Tick 0 -Label $Label -Seconds 0
    } else {
        Out-Line "  - ${Label}..."
    }
    try {
        $result = & $Action $sw
        $sw.Stop()
        $detail = if ($result -is [string] -and $result.Length -gt 0 -and $result.Length -lt 64) { $result } else { '' }
        Write-StepDone -Label $Label -Seconds $sw.Elapsed.TotalSeconds -Detail $detail
        return $result
    } catch {
        $sw.Stop()
        [System.IO.File]::AppendAllText($LogFile, "`r`n[ERROR][$Label] $($_.Exception.Message)`r`n$($_.ScriptStackTrace)`r`n", [System.Text.UTF8Encoding]::new($false))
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
                    $filled = [math]::Floor(($pct * 12) / 100)
                    $bar = ('█' * $filled) + ('░' * (12 - $filled))
                    $pctTxt = "{0,3}%" -f $pct
                    Out-Raw "`r${CLR}  ${C_CYN}↓${C_RST} ${Label}  ${C_CYN}${bar}${C_RST} ${pctTxt} ${C_DIM}(${mb})${C_RST}"
                } else {
                    Out-Raw "`r${CLR}  ${C_CYN}↓${C_RST} ${Label}  ${C_DIM}${mb}${C_RST}"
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
        $script:PathModified = $true
    }
    if (($env:Path -split ';') -notcontains $Dir) {
        $env:Path = "$Dir;$env:Path"
    }
}

function Broadcast-EnvChange {
    try {
        Add-Type -Namespace Win32 -Name NativeMethods -MemberDefinition @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Auto)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@ -ErrorAction SilentlyContinue
        $r = [UIntPtr]::Zero
        [void][Win32.NativeMethods]::SendMessageTimeout([IntPtr]0xffff, 0x001A, [UIntPtr]::Zero, 'Environment', 2, 1000, [ref]$r)
    } catch {}
}

# ---------------------------------------------------------------------------
# Upfront 3-step interactive selection
# ---------------------------------------------------------------------------
Write-Banner

$ArchInfo = Invoke-Step -Label '检测系统环境' -Action {
    param($sw)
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

$WantDesktopChoice = Read-MenuChoice -Title '安装方式' -DefaultIndex 0 -EnvOverride $(if ($env:ONLYWHEN_INSTALL_DESKTOP -eq '0') { 'core' } elseif ($env:ONLYWHEN_INSTALL_DESKTOP -eq '1') { 'desktop' } else { '' }) -Items @(
    @{ Header = $false; Value = 'desktop'; Label = '完整桌面客户端（含图形界面与后台服务）'; Short = '完整桌面客户端' },
    @{ Header = $false; Value = 'core';    Label = '仅安装后台服务（轻量 · 适合作为被远程连接的电脑）'; Short = '仅后台服务' }
)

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
$SkipEngineLabel = if ($WantDesktopChoice -eq 'desktop') {
    '暂不配置（稍后在 OnlyWhen「引擎」页配置）'
} else {
    '暂不配置（稍后可在已连接设备或本机控制台配置）'
}
$EngineMenu += @{ Header = $false; Value = 'skip'; Label = $SkipEngineLabel; Short = '暂不配置' }

$SelectedEngine = Read-MenuChoice -Title '默认 AI 引擎' -DefaultIndex $DefaultEngineIdx -EnvOverride ($env:ONLYWHEN_ENGINE) -Items $EngineMenu

$WantAutostartChoice = Read-MenuChoice -Title '开机自动启动' -DefaultIndex 0 -EnvOverride $(if ($env:ONLYWHEN_AUTOSTART -eq '0') { 'no' } elseif ($env:ONLYWHEN_AUTOSTART -eq '1') { 'yes' } else { '' }) -Items @(
    @{ Header = $false; Value = 'yes'; Label = '是，登录系统后自动后台运行（推荐）'; Short = '已开启' },
    @{ Header = $false; Value = 'no';  Label = '否，需要时手动运行 owhen start'; Short = '暂不开启' }
)

Out-Line "  ${C_DIM}│${C_RST}"

# ---------------------------------------------------------------------------
# Step 1: Optional native Desktop Installer (fast-path: reuses bundled owhen-engine.exe!)
# ---------------------------------------------------------------------------
$InstalledDesktop = $false
$DesktopExePath   = $null
$OwhenExe         = $null

if ($WantDesktopChoice -eq 'desktop') {
    try {
        $manifest = Invoke-RestMethod -Uri $ManifestUrl -Headers @{ 'User-Agent' = 'OnlyWhen-Installer/0.3' } -TimeoutSec 4 -ErrorAction Stop
        $winAsset = $manifest.windows_x64
        if ($winAsset -and $winAsset.url) {
            $installerTmp = Join-Path $env:TEMP 'OnlyWhen-Setup.exe'
            Download-WithProgress -Url ([string]$winAsset.url) -DestPath $installerTmp -Label '下载 OnlyWhen 桌面端'
            Invoke-Step -Label '安装 OnlyWhen 桌面端' -Action {
                param($sw)
                if ($winAsset.sha256) {
                    $actual = (Get-FileHash -Path $installerTmp -Algorithm SHA256).Hash.ToLowerInvariant()
                    if ($actual -ne ([string]$winAsset.sha256).ToLowerInvariant()) {
                        throw "安装包校验失败 (SHA256 mismatch)"
                    }
                }
                $rc = Invoke-Logged -Exe $installerTmp -Arguments @('/S') -SpinnerLabel '安装 OnlyWhen 桌面端' -Stopwatch $sw
                if ($rc -ne 0) { throw "安装程序返回退出码 $rc" }
                Remove-Item -Force $installerTmp -ErrorAction SilentlyContinue
                foreach ($dirCand in @(
                    (Join-Path $env:LOCALAPPDATA 'OnlyWhen'),
                    (Join-Path $env:LOCALAPPDATA 'Programs\OnlyWhen'),
                    (Join-Path $env:ProgramFiles 'OnlyWhen')
                )) {
                    foreach ($exeName in @('onlywhen-desktop.exe', 'OnlyWhen.exe')) {
                        $cand = Join-Path $dirCand $exeName
                        if (Test-Path $cand) { $script:DesktopExePath = $cand; break }
                    }
                    if ($script:DesktopExePath) { break }
                }
                if ($script:DesktopExePath) {
                    $script:InstalledDesktop = $true
                    $bundledEngine = Join-Path (Split-Path $script:DesktopExePath -Parent) 'owhen-engine.exe'
                    if (Test-Path $bundledEngine) {
                        $binDir = Join-Path $HomeDir 'bin'
                        New-Item -ItemType Directory -Force -Path $binDir | Out-Null
                        $shimCmd = Join-Path $binDir 'owhen.cmd'
                        [System.IO.File]::WriteAllText($shimCmd, "@echo off`r`n`"$bundledEngine`" %*`r`n", [System.Text.UTF8Encoding]::new($false))
                        Add-ToUserPath $binDir
                        $script:OwhenExe = $bundledEngine
                    }
                }
                '已内置引擎，跳过 Python 环境'
            } | Out-Null
        }
    } catch {
        [System.IO.File]::AppendAllText($LogFile, "[INFO] Desktop release unavailable or skipped ($($_.Exception.Message)); falling back to uv runtime.`r`n", [System.Text.UTF8Encoding]::new($false))
    }
}

# ---------------------------------------------------------------------------
# Step 2: Core Runtime via uv (ONLY when Desktop bundled engine is not installed)
# ---------------------------------------------------------------------------
if (-not $OwhenExe) {
    $UvExe = Invoke-Step -Label '准备运行环境 (uv)' -Action {
        param($sw)
        $found = Get-Command uv -ErrorAction SilentlyContinue
        if ($found) { return $found.Source }
        $uvLocal = Join-Path $HOME '.local\bin\uv.exe'
        if (-not (Test-Path $uvLocal)) {
            Write-SpinnerFrame -Tick 1 -Label '准备运行环境 (uv)' -Seconds $sw.Elapsed.TotalSeconds -SubStatus '拉取 uv 安装脚本' -Percent 20
            $uvScript = (Invoke-RestMethod -Uri 'https://astral.sh/uv/install.ps1' -TimeoutSec 20).TrimStart([char]0xFEFF)
            $uvTmpPs1 = Join-Path $env:TEMP 'onlywhen-install-uv.ps1'
            [System.IO.File]::WriteAllText($uvTmpPs1, $uvScript, [System.Text.UTF8Encoding]::new($false))
            try {
                $uvExit = Invoke-Logged -Exe 'powershell.exe' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $uvTmpPs1) -SpinnerLabel '准备运行环境 (uv)' -Stopwatch $sw -InitialPct 45 -InitialMsg '下载并安装 uv' -StageMapper {
                    param($ln)
                    if ($ln -match 'downloading') { return @{ Pct = 60; Msg = '下载 uv 二进制' } }
                    if ($ln -match 'installing')  { return @{ Pct = 85; Msg = '解压并安装 uv' } }
                    return $null
                }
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

    # Step 2a: Python 3.12 virtual environment (dedicated step & progress bar)
    Invoke-Step -Label '配置 Python 3.12 环境' -Action {
        param($sw)
        if (-not (Test-Path (Join-Path $VenvDir 'Scripts\python.exe'))) {
            $rc = Invoke-Logged -Exe $UvExe -Arguments @('venv', '--python', '3.12', $VenvDir) -SpinnerLabel '配置 Python 3.12 环境' -Stopwatch $sw -InitialPct 15 -InitialMsg '检查 Python 3.12' -StageMapper {
                param($ln)
                if ($ln -match 'Downloading cpython') { return @{ Pct = 35; Msg = '下载 Python 3.12' } }
                if ($ln -match 'Downloaded cpython')  { return @{ Pct = 65; Msg = '解压 Python 3.12' } }
                if ($ln -match 'Creating virtual')    { return @{ Pct = 85; Msg = '创建隔离虚拟环境' } }
                return $null
            }
            if ($rc -ne 0) { throw '创建 Python 3.12 虚拟环境失败，详见日志' }
        }
        'Python 3.12'
    } | Out-Null

    # Step 2b: Download OnlyWhen source bundle (real byte-level progress bar!)
    $zipPath = Join-Path $env:TEMP 'onlywhen-main.zip'
    $downloaded = $false
    foreach ($zUrl in $RepoZipUrls) {
        try {
            Download-WithProgress -Url $zUrl -DestPath $zipPath -Label '下载 OnlyWhen 源码'
            $downloaded = $true
            break
        } catch {
            [System.IO.File]::AppendAllText($LogFile, "[WARN] Failed to fetch ${zUrl}: $($_.Exception.Message)`r`n", [System.Text.UTF8Encoding]::new($false))
        }
    }
    if (-not $downloaded) { throw '下载 OnlyWhen 源码包失败，请检查网络连接' }

    # Step 2c: Install OnlyWhen dependencies (dedicated step & progress bar)
    Invoke-Step -Label '安装 OnlyWhen 依赖包' -Action {
        param($sw)
        Write-SpinnerFrame -Tick 1 -Label '安装 OnlyWhen 依赖包' -Seconds $sw.Elapsed.TotalSeconds -SubStatus '解压源码包' -Percent 10
        Remove-Item -Recurse -Force $SrcDir -ErrorAction SilentlyContinue
        $extractTmp = Join-Path $env:TEMP 'onlywhen-extract'
        Remove-Item -Recurse -Force $extractTmp -ErrorAction SilentlyContinue
        Expand-Archive -Path $zipPath -DestinationPath $extractTmp -Force
        $inner = Get-ChildItem -Path $extractTmp -Directory | Select-Object -First 1
        Move-Item -Path $inner.FullName -Destination $SrcDir
        Remove-Item -Force $zipPath -ErrorAction SilentlyContinue
        Remove-Item -Recurse -Force $extractTmp -ErrorAction SilentlyContinue

        $venvPy = Join-Path $VenvDir 'Scripts\python.exe'
        $pypiIdx = Resolve-PypiIndex
        [System.IO.File]::AppendAllText($LogFile, "[INFO] Using PyPI index: $pypiIdx`r`n", [System.Text.UTF8Encoding]::new($false))
        Get-Process -Name 'owhen' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 300

        $rc = Invoke-Logged -Exe $UvExe -Arguments @('pip', 'install', '--python', $venvPy, '--default-index', $pypiIdx, '--upgrade', $SrcDir) -SpinnerLabel '安装 OnlyWhen 依赖包' -Stopwatch $sw -InitialPct 25 -InitialMsg '解析依赖' -StageMapper {
            param($ln)
            if ($ln -match 'Resolved (\d+)')  { return @{ Pct = 45; Msg = "已解析 $($Matches[1]) 个依赖" } }
            if ($ln -match 'Building onlywhen') { return @{ Pct = 60; Msg = '构建 OnlyWhen 包' } }
            if ($ln -match 'Prepared (\d+)')  { return @{ Pct = 80; Msg = "准备安装 $($Matches[1]) 个依赖" } }
            if ($ln -match 'Installed (\d+)') { return @{ Pct = 95; Msg = "已安装 $($Matches[1]) 个依赖" } }
            return $null
        }
        if ($rc -ne 0) { throw '安装 OnlyWhen 依赖失败，请查看日志' }
        Add-ToUserPath (Join-Path $VenvDir 'Scripts')
        '核心服务就绪'
    } | Out-Null

    $OwhenExe = Join-Path $VenvDir 'Scripts\owhen.exe'
    if (-not (Test-Path $OwhenExe)) {
        throw "未找到 owhen.exe：$OwhenExe"
    }
}

if ($PathModified) { Broadcast-EnvChange }

# ---------------------------------------------------------------------------
# Step 3: Start service & optionally enable autostart via single source (owhen)
# ---------------------------------------------------------------------------
Invoke-Step -Label '启动后台服务' -Action {
    param($sw)
    $rc = Invoke-Logged -Exe $OwhenExe -Arguments @('--home', $HomeDir, 'start') -SpinnerLabel '启动后台服务' -Stopwatch $sw
    if ($rc -ne 0) { throw "本地服务启动失败，详见 $LogFile" }
    if ($InstalledDesktop -and $DesktopExePath) {
        Start-Process -FilePath $DesktopExePath
    }
    "127.0.0.1:$Port"
} | Out-Null

if ($WantAutostartChoice -eq 'yes') {
    Invoke-Step -Label '配置登录开机自启' -Action {
        param($sw)
        $rc = Invoke-Logged -Exe $OwhenExe -Arguments @('--home', $HomeDir, 'autostart', 'on') -SpinnerLabel '配置登录开机自启' -Stopwatch $sw
        if ($rc -ne 0) { throw '注册开机自启失败，详见日志' }
        '已开启'
    } | Out-Null
}

# ---------------------------------------------------------------------------
# Step 4: Configure / auto-install selected default AI engine (with live spinner!)
# ---------------------------------------------------------------------------
if ($SelectedEngine -and $SelectedEngine -ne 'skip') {
    $needsInstall = $true
    foreach ($ie in $InstalledEngines) {
        if ($ie.Name -eq $SelectedEngine) { $needsInstall = $false; break }
    }
    if ($needsInstall) {
        Invoke-Step -Label "安装默认引擎 ($SelectedEngine)" -Action {
            param($sw)
            $body = @{ name = $SelectedEngine } | ConvertTo-Json -Compress
            $st = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/harnesses/install" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 20
            if ($st.status -eq 'running') {
                $curPct = 15
                $curMsg = '检测运行环境'
                $tick = 0
                $lastPoll = 0
                while ($sw.Elapsed.TotalSeconds -lt 300) {
                    Write-SpinnerFrame -Tick $tick -Label "安装默认引擎 ($SelectedEngine)" -Seconds $sw.Elapsed.TotalSeconds -SubStatus $curMsg -Percent $curPct
                    $tick++
                    if (($sw.ElapsedMilliseconds - $lastPoll) -ge 1500) {
                        $lastPoll = $sw.ElapsedMilliseconds
                        try {
                            $cur = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/harnesses/upgrade/status?name=$SelectedEngine" -TimeoutSec 8
                            if ($cur.message) {
                                $m = [string]$cur.message
                                if ($m -match 'Node|uv|运行环境') { $curPct = 35; $curMsg = '下载便携版运行时' }
                                elseif ($m -match '正在安装')      { $curPct = 70; $curMsg = "安装 $SelectedEngine" }
                                else                               { $curMsg = $m }
                            }
                            if ($cur.status -eq 'done') {
                                Write-SpinnerFrame -Tick $tick -Label "安装默认引擎 ($SelectedEngine)" -Seconds $sw.Elapsed.TotalSeconds -SubStatus '校验并设为默认' -Percent 95
                                break
                            }
                            if ($cur.status -eq 'error') { throw ($cur.message) }
                        } catch {
                            if ($_.Exception.Message -and $_.Exception.Message -notmatch 'timed out') { throw }
                        }
                    }
                    Start-Sleep -Milliseconds 100
                }
            }
            $useBody = @{ provider = $SelectedEngine } | ConvertTo-Json -Compress
            Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/harnesses/use" -Method Post -ContentType 'application/json' -Body $useBody -TimeoutSec 10 | Out-Null
            '已就绪'
        } | Out-Null
    } else {
        Invoke-Step -Label "启用本机默认引擎 ($SelectedEngine)" -Action {
            param($sw)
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
    param($sw)
    $payload = @{ relay_url = $RelayUrl } | ConvertTo-Json -Compress
    $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/link/init" -Method Post -ContentType 'application/json' -Body $payload -TimeoutSec 10
    if (-not $resp.ok -or -not $resp.link_uri) {
        throw '未能生成连接码'
    }
    try { Set-Clipboard -Value ([string]$resp.link_uri) } catch {}
    [string]$resp.link_uri
}

# ---------------------------------------------------------------------------
# Restrained Completion Card (Claude Code / Bun style)
# ---------------------------------------------------------------------------
$parentName = ''
try {
    $selfProc = Get-CimInstance Win32_Process -Filter "ProcessId=$PID" -ErrorAction Stop
    $parentProc = Get-CimInstance Win32_Process -Filter "ProcessId=$($selfProc.ParentProcessId)" -ErrorAction Stop
    $parentName = [string]$parentProc.Name
} catch {}

Out-Line "  ${C_DIM}│${C_RST}"
Out-Line "  ${C_GRN}╭──────────────────────────────────────────────────────────────────╮${C_RST}"
Out-Line "  ${C_GRN}│${C_RST}  ${C_BLD}${C_GRN}✓ OnlyWhen 安装完成，连接码已复制到剪贴板${C_RST}                       ${C_GRN}│${C_RST}"
Out-Line "  ${C_GRN}╰──────────────────────────────────────────────────────────────────╯${C_RST}"
Out-Line ""
Out-Line "  ${C_BLD}${C_CYN}${LinkUri}${C_RST}"
Out-Line ""
Out-Line "  ${C_BLD}下一步：${C_RST}在另一台电脑打开 OnlyWhen →「+ 连接新设备」粘贴上方连接码"
Out-Line ""
if ($WantAutostartChoice -eq 'yes') {
    Out-Line "  ${C_DIM}已配置开机自动运行 · 随时可运行 owhen --help 查看管理命令${C_RST}"
} else {
    Out-Line "  ${C_DIM}之后需要手动启动或开启自启：${C_RST}"
    Out-Line "    ${C_CYN}owhen start${C_RST}            ${C_DIM}启动后台服务${C_RST}"
    Out-Line "    ${C_CYN}owhen autostart on${C_RST}     ${C_DIM}开启开机自动启动${C_RST}"
}
if ($PathModified -and $parentName -ieq 'cmd.exe') {
    Out-Line "  ${C_DIM}提示：如当前窗口无法识别 owhen，重新打开终端即可${C_RST}"
}
Out-Line ""

if ($parentName -ieq 'explorer.exe') {
    Out-Line "  ${C_DIM}按回车键关闭此窗口...${C_RST}"
    [void](Read-Host)
}
