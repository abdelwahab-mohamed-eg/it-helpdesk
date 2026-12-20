#Requires -Version 5.1
<#
.SYNOPSIS
    Installs the IT Helpdesk on a Windows Server (or Windows 10/11) machine.

.DESCRIPTION
    Checks Python 3.10+, creates the virtual environment, installs the
    requirements, writes config.ini, creates an empty database with the first
    admin account, opens the firewall port, installs the service and registers
    the nightly backup task.

    Run it from an elevated PowerShell ("Run as administrator"):
        powershell -ExecutionPolicy Bypass -File C:\ITHelpdesk\deploy\windows\install.ps1

.PARAMETER Port
    TCP port the app listens on. Default 8080.

.PARAMETER AdminUser
    Username of the first admin account. Default "admin".

.PARAMETER AdminPassword
    Password for that account. A random one is generated and printed when omitted.

.PARAMETER DemoData
    Load the demo dataset (70 employees, 60 assets, 40 tickets) instead of an
    empty database. For a trial only - never for the real thing.

.EXAMPLE
    .\install.ps1 -Port 8080
#>
[CmdletBinding()]
param(
    [int]$Port = 8080,
    [string]$AdminUser = "admin",
    [string]$AdminPassword = "",
    [switch]$SkipFirewall,
    [switch]$SkipService,
    [switch]$SkipBackupTask,
    [switch]$DemoData
)

$ErrorActionPreference = "Stop"

function Step([string]$Text) { Write-Host ""; Write-Host "== $Text" -ForegroundColor Cyan }
function Fail([string]$Text) { Write-Host ""; Write-Host "ERROR: $Text" -ForegroundColor Red; exit 1 }

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Write-Host "Project folder: $ProjectDir"

Step "Checking administrator rights"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Fail "Run PowerShell with 'Run as administrator' and try again."
}

Step "Checking Python"
$pythonExe = $null
$pythonArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonExe = (Get-Command py).Source
    $pythonArgs = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonExe = (Get-Command python).Source
} 

if (-not $pythonExe) {
    Write-Host "Python was not found. Trying to install it with winget..."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install --id Python.Python.3.12 --exact --silent --accept-source-agreements --accept-package-agreements
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $pythonExe = (Get-Command py).Source
            $pythonArgs = @("-3")
        } elseif (Get-Command python -ErrorAction SilentlyContinue) {
            $pythonExe = (Get-Command python).Source
        } else {
            Fail "Python was installed but this window cannot see it yet. Close PowerShell, open it again as administrator, and re-run this script."
        }
    } else {
        Fail "Python 3.10 or newer is required. Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH'), then re-run this script."
    }
}

$versionText = & $pythonExe @pythonArgs -c "import sys; print(str(sys.version_info.major) + '.' + str(sys.version_info.minor))"
if ($LASTEXITCODE -ne 0) { Fail "Could not run Python ($pythonExe)." }
Write-Host "Python $versionText found: $pythonExe"
if ([version]$versionText -lt [version]"3.10") {
    Fail "Python 3.10 or newer is required (found $versionText)."
}

$venvDir = Join-Path $ProjectDir ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Step "Creating the virtual environment"
    & $pythonExe @pythonArgs -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the virtual environment in $venvDir." }
} else {
    Write-Host "Virtual environment already exists: $venvDir"
}

Step "Installing the requirements"
& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -r (Join-Path $ProjectDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "pip install failed. Check the internet connection and try again." }

Step "Writing config.ini"
$configPath = Join-Path $ProjectDir "config.ini"
if (-not (Test-Path $configPath)) {
    $template = Get-Content (Join-Path $ProjectDir "config.ini.example") -Raw
    $template = $template -replace "(?m)^port = 8080", "port = $Port"
    Set-Content -Path $configPath -Value $template -Encoding UTF8
    Write-Host "Created config.ini with port $Port."
} else {
    Write-Host "config.ini already exists - leaving it as it is."
}

Step "Creating the database"
Push-Location $ProjectDir
try {
    if ($DemoData) {
        & $venvPython seed.py --force
        if ($LASTEXITCODE -ne 0) { Fail "Could not create the demo database." }
    } else {
        $initArgs = @("init_db.py", "--admin-user", $AdminUser)
        if ($AdminPassword -ne "") { $initArgs += @("--admin-password", $AdminPassword) }
        & $venvPython @initArgs
        if ($LASTEXITCODE -ne 0) { Fail "Could not create the database." }
    }
} finally {
    Pop-Location
}

if (-not $SkipFirewall) {
    Step "Opening TCP port $Port in Windows Firewall"
    $ruleName = "IT Helpdesk (TCP $Port)"
    if (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue) {
        Write-Host "Firewall rule already exists: $ruleName"
    } else {
        New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -Profile Domain,Private | Out-Null
        Write-Host "Firewall rule created: $ruleName (Domain and Private networks)"
    }
} else {
    Write-Host "Skipped the firewall rule (-SkipFirewall)."
}

if (-not $SkipService) {
    Step "Installing the Windows service"
    & (Join-Path $PSScriptRoot "install-service.ps1") -ProjectDir $ProjectDir -Port $Port
} else {
    Write-Host "Skipped the service. Start the app by hand with:"
    Write-Host "  `"$venvPython`" serve.py"
}

if (-not $SkipBackupTask) {
    Step "Registering the nightly backup task (02:00)"
    & (Join-Path $PSScriptRoot "register-backup-task.ps1") -ProjectDir $ProjectDir
} else {
    Write-Host "Skipped the backup task (-SkipBackupTask)."
}

$lanIp = $null
try {
    $lanIp = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up" } |
              Select-Object -First 1).IPv4Address.IPAddress
} catch { }

Step "Done"
Write-Host "On this server:  http://localhost:$Port"
if ($lanIp) { Write-Host "From the LAN:    http://${lanIp}:$Port" }
Write-Host "Service:         ITHelpdesk (automatic, starts on boot)"
Write-Host "Backups:         $(Join-Path $ProjectDir 'backups')  (nightly task ITHelpdeskBackup)"
Write-Host "Admin guide:     $(Join-Path $ProjectDir 'docs\admin-guide-ar.md')"
if (-not $AdminPassword -and -not $DemoData) {
    Write-Host ""
    Write-Host "The generated admin password was printed above - write it down now." -ForegroundColor Yellow
}
