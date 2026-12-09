<#
.SYNOPSIS
    Register Windows Scheduled Tasks for Tom Cat (5-minute heartbeat + login daemons).
.EXAMPLE
    .\deploy\windows\install_tasks.ps1 -RepoPath "C:\Users\you\onlywhen"
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$RepoPath
)

$ErrorActionPreference = "Stop"
$PythonwExe = Join-Path $RepoPath ".venv\Scripts\pythonw.exe"
$PythonExe = if (Test-Path $PythonwExe) { $PythonwExe } else { Join-Path $RepoPath ".venv\Scripts\python.exe" }
if (-not (Test-Path $PythonExe)) {
    throw "Virtualenv python not found at $PythonExe. Run 'uv venv && uv pip install -e .' first."
}

$Env:ONLYWHEN_HOME = $RepoPath

# 1. Every 5 minutes: onlywhen run
$RunAction = New-ScheduledTaskAction -Execute $PythonExe -Argument "-m onlywhen.cli --home `"$RepoPath`" run" -WorkingDirectory $RepoPath
$RunTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName "OnlyWhen-Run" -Action $RunAction -Trigger $RunTrigger -Settings $Settings -Force | Out-Null

# 2. At logon: onlywhen watch (inbox + reply sentinel)
$WatchAction = New-ScheduledTaskAction -Execute $PythonExe -Argument "-m onlywhen.cli --home `"$RepoPath`" watch" -WorkingDirectory $RepoPath
$LogonTrigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "OnlyWhen-Watch" -Action $WatchAction -Trigger $LogonTrigger -Settings $Settings -Force | Out-Null

# 3. At logon: onlywhen action-server (email button HTTP callback)
$ServerAction = New-ScheduledTaskAction -Execute $PythonExe -Argument "-m onlywhen.cli --home `"$RepoPath`" action-server" -WorkingDirectory $RepoPath
Register-ScheduledTask -TaskName "OnlyWhen-ActionServer" -Action $ServerAction -Trigger $LogonTrigger -Settings $Settings -Force | Out-Null

Write-Host "Registered OnlyWhen-Run (every 5m), OnlyWhen-Watch, and OnlyWhen-ActionServer."
