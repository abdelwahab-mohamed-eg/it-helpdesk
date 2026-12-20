#Requires -Version 5.1
<#
.SYNOPSIS
    Registers the nightly database backup in Task Scheduler.

.DESCRIPTION
    Runs backup_db.py every day at the given time as SYSTEM. Each run writes
    backups\helpdesk-YYYYMMDD-HHMMSS.db and keeps the newest 30 files.

.PARAMETER Time
    Time of day to run, 24-hour "HH:mm". Default 02:00.
#>
[CmdletBinding()]
param(
    [string]$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [string]$TaskName = "ITHelpdeskBackup",
    [string]$Time = "02:00"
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

$action = New-ScheduledTaskAction -Execute $python -Argument "backup_db.py" -WorkingDirectory $ProjectDir
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description "Nightly backup of the helpdesk SQLite database (keeps 30)" -User "SYSTEM" -RunLevel Highest -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Start-Sleep -Seconds 3

$info = Get-ScheduledTask -TaskName $TaskName | Get-ScheduledTaskInfo
Write-Host "Task $TaskName registered: every day at $Time."
Write-Host "First run started now - result code: $($info.LastTaskResult) (0 = success)"
Write-Host "Backups folder: $(Join-Path $ProjectDir 'backups')"
