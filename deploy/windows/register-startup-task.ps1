#Requires -Version 5.1
<#
.SYNOPSIS
    Starts the helpdesk at boot through Task Scheduler - no service wrapper, no download.

.DESCRIPTION
    Use this instead of install-service.ps1 when you cannot (or do not want to)
    run a service wrapper. The task runs as SYSTEM at startup and restarts the
    app if it crashes. Windows shows it under Task Scheduler Library > ITHelpdesk.

    The difference from a real service: you manage it with
    Get-ScheduledTask / Start-ScheduledTask / Stop-ScheduledTask instead of
    Get-Service, and the output is not written to the service log folder.
#>
[CmdletBinding()]
param(
    [string]$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [string]$TaskName = "ITHelpdesk",
    [int]$Port = 8080
)

$ErrorActionPreference = "Stop"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "ERROR: run PowerShell with 'Run as administrator'." -ForegroundColor Red
    exit 1
}

$python = Join-Path $ProjectDir ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "ERROR: no virtual environment at $python. Run install.ps1 first." -ForegroundColor Red
    exit 1
}

$action = New-ScheduledTaskAction -Execute $python -Argument "serve.py" -WorkingDirectory $ProjectDir
$trigger = New-ScheduledTaskTrigger -AtStartup
$principalObject = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principalObject -Settings $settings -Description "IT Helpdesk web app (port $Port)" -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Start-Sleep -Seconds 3

$info = Get-ScheduledTask -TaskName $TaskName | Get-ScheduledTaskInfo
Write-Host "Task $TaskName registered (starts at boot, runs as SYSTEM)."
Write-Host "Last run: $($info.LastRunTime)  Result: $($info.LastTaskResult)"
Write-Host "Manage it with: Get-ScheduledTask -TaskName $TaskName | Start-ScheduledTask"
Write-Host "                Get-ScheduledTask -TaskName $TaskName | Stop-ScheduledTask"
