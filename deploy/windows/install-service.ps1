#Requires -Version 5.1
<#
.SYNOPSIS
    Installs the helpdesk as a Windows service with WinSW.

.DESCRIPTION
    WinSW is a single-file service wrapper (one .exe plus a small XML file). It
    needs .NET Framework 4.6.1+, which Windows Server 2019/2022 and Windows
    10/11 already have. The script downloads WinSW-x64.exe into
    deploy\windows\tools, writes the service definition next to it, installs the
    service as Automatic and starts it.

    If the download is blocked by the network, use register-startup-task.ps1
    instead: it needs nothing extra and starts the app at boot through Task
    Scheduler.

.PARAMETER ProjectDir
    Folder that contains app.py and serve.py. Defaults to this repository.
#>
[CmdletBinding()]
param(
    [string]$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [string]$ServiceName = "ITHelpdesk",
    [int]$Port = 8080,
    [string]$WinSWVersion = "v2.12.0"
)

$ErrorActionPreference = "Stop"

function Fail([string]$Text) { Write-Host ""; Write-Host "ERROR: $Text" -ForegroundColor Red; exit 1 }

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Fail "Run PowerShell with 'Run as administrator' and try again."
}

$venvPython = Join-Path $ProjectDir ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Fail "No virtual environment found at $venvPython. Run install.ps1 first."
}

$toolsDir = Join-Path $PSScriptRoot "tools"
New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
$serviceExe = Join-Path $toolsDir "$ServiceName.exe"
$serviceXml = Join-Path $toolsDir "$ServiceName.xml"
$logsDir = Join-Path $ProjectDir "logs"
New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

if (-not (Test-Path $serviceExe)) {
    Write-Host "Downloading WinSW $WinSWVersion ..."
    $url = "https://github.com/winsw/winsw/releases/download/$WinSWVersion/WinSW-x64.exe"
    try {
        Invoke-WebRequest -Uri $url -OutFile $serviceExe -UseBasicParsing
    } catch {
        Fail "Could not download WinSW from $url. Use register-startup-task.ps1 instead (it needs no download)."
    }
    Write-Host "WinSW saved to $serviceExe"
}

$xmlContent = @"
<service>
  <id>$ServiceName</id>
  <name>IT Helpdesk</name>
  <description>IT helpdesk and asset manager (Flask + SQLite) on port $Port</description>
  <executable>$venvPython</executable>
  <arguments>serve.py</arguments>
  <workingdirectory>$ProjectDir</workingdirectory>
  <startmode>Automatic</startmode>
  <onfailure action="restart" delay="10 sec"/>
  <resetfailure>1 hour</resetfailure>
  <stoptimeout>15 sec</stoptimeout>
  <env name="PYTHONUNBUFFERED" value="1"/>
  <env name="IT_HELPDESK_CONFIG" value="$ProjectDir\config.ini"/>
  <env name="IT_HELPDESK_PORT" value="$Port"/>
  <log mode="roll-by-size">
    <logpath>$logsDir</logpath>
    <sizeThreshold>10240</sizeThreshold>
    <keepFiles>8</keepFiles>
  </log>
</service>
"@
Set-Content -Path $serviceXml -Value $xmlContent -Encoding UTF8
Write-Host "Service definition written: $serviceXml"

$existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Service $ServiceName already exists - stopping it to apply the new configuration."
    if ($existing.Status -ne "Stopped") {
        Stop-Service -Name $ServiceName -Force
        Start-Sleep -Seconds 2
    }
}

& $serviceExe install
if ($LASTEXITCODE -ne 0) {
    Fail "WinSW could not install the service. Check that no other service is called $ServiceName."
}

Set-Service -Name $ServiceName -StartupType Automatic
Start-Service -Name $ServiceName
Start-Sleep -Seconds 3

$service = Get-Service -Name $ServiceName
Write-Host "Service $ServiceName is $($service.Status) and set to start automatically on boot."
Write-Host "Logs: $logsDir"
if ($service.Status -ne "Running") {
    Write-Host "The service did not start. Look at the logs above, or run it by hand:" -ForegroundColor Yellow
    Write-Host "  `"$venvPython`" serve.py"
    exit 1
}
