#Requires -Version 5.1
<#
.SYNOPSIS
    Stops and removes the IT Helpdesk service (and the startup task, if used).

.DESCRIPTION
    The database, the backups and the code are left untouched: only the service
    or scheduled task is removed.

.PARAMETER RemoveFirewallRule
    Also delete the Windows Firewall rule created by install.ps1.
#>
[CmdletBinding()]
param(
    [string]$ServiceName = "ITHelpdesk",
    [switch]$RemoveFirewallRule
)

$ErrorActionPreference = "Stop"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "ERROR: run PowerShell with 'Run as administrator'." -ForegroundColor Red
    exit 1
}

$service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if ($service) {
    if ($service.Status -ne "Stopped") {
        Stop-Service -Name $ServiceName -Force
        Start-Sleep -Seconds 2
    }
    $serviceExe = Join-Path $PSScriptRoot "tools\$ServiceName.exe"
    if (Test-Path $serviceExe) {
        & $serviceExe uninstall
    } else {
        sc.exe delete $ServiceName | Out-Null
    }
    Write-Host "Service $ServiceName removed."
} else {
    Write-Host "No service called $ServiceName."
}

if (Get-ScheduledTask -TaskName $ServiceName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $ServiceName -Confirm:$false
    Write-Host "Startup task $ServiceName removed."
}

if (Get-ScheduledTask -TaskName "ITHelpdeskBackup" -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName "ITHelpdeskBackup" -Confirm:$false
    Write-Host "Backup task ITHelpdeskBackup removed."
}

if ($RemoveFirewallRule) {
    $ruleName = "IT Helpdesk (TCP 8080)"
    if (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue) {
        Remove-NetFirewallRule -DisplayName $ruleName
        Write-Host "Firewall rule removed."
    }
}

Write-Host "Done. The database, backups and code were not touched."
