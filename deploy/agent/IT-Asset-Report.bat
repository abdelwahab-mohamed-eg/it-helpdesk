@echo off
setlocal
rem ===========================================================================
rem  IT Helpdesk - تسجيل بيانات الجهاز على السيرفر (asset report)
rem
rem  عدّل السطرين اللي تحت بس، وبعدين احفظ الملف.
rem  Edit only the two lines below, then save the file.
rem ===========================================================================

set "ASSET_SERVER=http://YOUR-SERVER:8080"
set "ASSET_TOKEN="

rem ===========================================================================
rem  من هنا لتحت مش محتاج تعدّل حاجة.  Nothing below this line needs editing.
rem
rem  The Arabic on screen comes from the echo lines below (cmd prints it). The
rem  PowerShell part is English only, on purpose: Windows PowerShell 5.1 reads a
rem  .ps1 without a BOM in the system code page, so non-ASCII text in it would
rem  break the parse on some machines.
rem ===========================================================================

set "__SELF=%~f0"
if "%TEMP%"=="" set "TEMP=%SystemRoot%\Temp"
set "PSFILE=%TEMP%\it-asset-report.ps1"
set "POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "PAUSE_AT_END=1"
if /i "%~1"=="/quiet" set "PAUSE_AT_END=0"

if not exist "%POWERSHELL%" (
  echo [X] Windows PowerShell مش موجود على الجهاز ده.
  echo     Windows PowerShell was not found on this PC.
  goto :fail
)

if "%ASSET_TOKEN%"=="" (
  echo [X] سطر التوكن فاضي في الملف.
  echo     Token is empty: open this file in Notepad and fill the ASSET_TOKEN line.
  goto :fail
)

rem  The PowerShell part below is copied out of this same file and run, so there
rem  is only one file to put on a PC. It is written as UTF-8 with a BOM, so
rem  Windows PowerShell reads it the same way whatever the console code page is.
rem  The marker is built from two pieces so this line does not match itself.
"%POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -Command "$s=[System.IO.File]::ReadAllText($env:__SELF,[System.Text.Encoding]::UTF8);$m=('#'+'__PS1_PAYLOAD__');$i=$s.IndexOf($m);if($i -lt 0){exit 91};[System.IO.File]::WriteAllText($env:PSFILE,$s.Substring($i+$m.Length),(New-Object -TypeName System.Text.UTF8Encoding -ArgumentList @($true)));exit 0"
if errorlevel 1 (
  echo [X] الملف ناقص: مش لاقي الجزء الداخلي بتاعه.
  echo     The embedded script is missing; download the file again.
  goto :fail
)

"%POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -File "%PSFILE%"
set "RC=%ERRORLEVEL%"
del "%PSFILE%" >nul 2>&1

rem  0 = registered, 5 = already registered and updated, 2 = token rejected,
rem  3 = server refused the request, 4 = server unreachable.
if "%RC%"=="0" goto :say_created
if "%RC%"=="5" goto :say_updated
if "%RC%"=="2" goto :say_token
if "%RC%"=="3" goto :say_refused
if "%RC%"=="4" goto :say_offline
goto :say_other

:say_created
echo [OK] تم تسجيل الجهاز على السيرفر وظهر في قائمة الأجهزة.
goto :end

:say_updated
echo [OK] الجهاز مسجّل قبل كده، وتم تحديث بياناته.
goto :end

:say_token
echo [X] التوكن مش مقبول - راجع سطر ASSET_TOKEN في أول الملف.
goto :end

:say_refused
echo [X] السيرفر رفض الطلب - شوف الكود والرسالة اللي فوق.
goto :end

:say_offline
echo [X] مش قادر أوصل للسيرفر - اتأكد إن الجهاز على شبكة الشركة والسيرفر شغال.
goto :end

:say_other
echo [X] حصل خطأ غير متوقع - شوف الرسالة اللي فوق.

:end
if "%PAUSE_AT_END%"=="1" pause
exit /b %RC%

:fail
del "%PSFILE%" >nul 2>&1
if "%PAUSE_AT_END%"=="1" pause
exit /b 1

#__PS1_PAYLOAD__
# ===========================================================================
#  PowerShell: reads this PC's hardware details and posts them to the helpdesk.
#  Runs without admin rights and without internet access.
#
#  ASCII only. Windows PowerShell 5.1 reads a .ps1 that has no BOM in the system
#  code page, so any non-ASCII text here would break the parse on some PCs.
#  The Arabic messages are printed by the .bat from the exit code below.
#
#  Exit codes: 0 registered, 5 already registered and updated,
#              2 token rejected, 3 server refused, 4 server unreachable.
# ===========================================================================
$ProgressPreference = 'SilentlyContinue'

$server = $env:ASSET_SERVER
if (-not $server) { $server = 'http://YOUR-SERVER:8080' }
$server = $server.Trim()
while ($server.EndsWith('/')) { $server = $server.Substring(0, $server.Length - 1) }
$token = $env:ASSET_TOKEN

function Get-WmiSafe([string] $class) {
    try { return Get-CimInstance -ClassName $class -ErrorAction Stop }
    catch {
        try { return Get-WmiObject -Class $class -ErrorAction Stop }
        catch { return $null }
    }
}

function Get-Text($value) {
    if ($null -eq $value) { return '' }
    return ([string] $value).Trim()
}

$hostname = $env:COMPUTERNAME
if (-not $hostname) { try { $hostname = [System.Net.Dns]::GetHostName() } catch { $hostname = '' } }

$cs     = Get-WmiSafe 'Win32_ComputerSystem'
$bios   = Get-WmiSafe 'Win32_BIOS'
$osInfo = Get-WmiSafe 'Win32_OperatingSystem'
$cpuAll = Get-WmiSafe 'Win32_Processor'
$encAll = Get-WmiSafe 'Win32_SystemEnclosure'
$disks  = Get-WmiSafe 'Win32_LogicalDisk'
$nets   = Get-WmiSafe 'Win32_NetworkAdapterConfiguration'

$cpu = $null
if ($cpuAll) { $cpu = @($cpuAll)[0] }
$enclosure = $null
if ($encAll) { $enclosure = @($encAll)[0] }

$serial = ''
if ($bios) { $serial = Get-Text $bios.SerialNumber }

$manufacturer = ''
if ($cs) { $manufacturer = Get-Text $cs.Manufacturer }
$model = ''
if ($cs) { $model = Get-Text $cs.Model }

$chassis = $null
if ($enclosure -and $enclosure.ChassisTypes) {
    $firstType = @($enclosure.ChassisTypes)[0]
    if ($null -ne $firstType) { $chassis = [int] $firstType }
}

$ram = $null
if ($cs -and $cs.TotalPhysicalMemory) {
    $ram = [math]::Round(([double] $cs.TotalPhysicalMemory / 1GB), 1)
}

$cpuName = ''
if ($cpu) { $cpuName = Get-Text $cpu.Name }

$osName = ''
if ($osInfo) {
    $osName = Get-Text $osInfo.Caption
    $build = Get-Text $osInfo.Version
    if ($build) { $osName = ($osName + ' ' + $build).Trim() }
}

$diskGb = $null
$systemDrive = $env:SystemDrive
if (-not $systemDrive) { $systemDrive = 'C:' }
foreach ($disk in @($disks)) {
    if ($disk -and $disk.DeviceID -eq $systemDrive -and $disk.Size) {
        $diskGb = [math]::Round(([double] $disk.Size / 1GB), 0)
    }
}

# --- every fixed volume, and the physical disk it sits on -------------------
function Get-RefId($ref) {
    # An association hands back either a CIM instance or a plain WMI path.
    if ($null -eq $ref) { return '' }
    if ($ref -is [string]) {
        $match = [regex]::Match($ref, 'DeviceID="([^"]+)"')
        if ($match.Success) { return $match.Groups[1].Value }
        return $ref
    }
    return (Get-Text $ref.DeviceID)
}

$diskModels = @{}
foreach ($drive in @(Get-WmiSafe 'Win32_DiskDrive')) {
    if (-not $drive) { continue }
    $key = (Get-Text $drive.DeviceID).ToLower()
    if ($key) { $diskModels[$key] = @{ index = $drive.Index; model = (Get-Text $drive.Model) } }
}

# --- the physical disks themselves: capacity, interface and media type ------
# Get-PhysicalDisk is the only source that really knows SSD from HDD; the WMI
# drive object does not carry it. When the storage provider is missing or says
# nothing useful the field stays empty and the server shows "unknown" - it is
# never guessed from the model name.
$mediaBySerial = @{}
$mediaByIndex = @{}
$busByIndex = @{}
try {
    foreach ($physical in @(Get-PhysicalDisk -ErrorAction Stop)) {
        if (-not $physical) { continue }
        $media = (Get-Text $physical.MediaType).ToUpper()
        if ($media -ne 'SSD' -and $media -ne 'HDD') { $media = '' }
        $bus = (Get-Text $physical.BusType)
        $serialKey = (Get-Text $physical.SerialNumber).Trim().ToUpper()
        $deviceId = (Get-Text $physical.DeviceId)
        if ($serialKey) { $mediaBySerial[$serialKey] = $media }
        if ($deviceId -match '^\d+$') {
            $mediaByIndex[[int] $deviceId] = $media
            if ($bus) { $busByIndex[[int] $deviceId] = $bus }
        }
    }
} catch { }

$physicalDisks = @()
foreach ($drive in @(Get-WmiSafe 'Win32_DiskDrive')) {
    if (-not $drive) { continue }
    # A memory stick is not part of the machine's storage.
    if ((Get-Text $drive.MediaType) -match 'Removable') { continue }
    $diskIndex = $null
    if ($null -ne $drive.Index) { $diskIndex = [int] $drive.Index }
    $media = ''
    $serialKey = (Get-Text $drive.SerialNumber).Trim().ToUpper()
    if ($serialKey -and $mediaBySerial.ContainsKey($serialKey)) { $media = $mediaBySerial[$serialKey] }
    if (-not $media -and $null -ne $diskIndex -and $mediaByIndex.ContainsKey($diskIndex)) {
        $media = $mediaByIndex[$diskIndex]
    }
    $bus = Get-Text $drive.InterfaceType
    if ($null -ne $diskIndex -and $busByIndex.ContainsKey($diskIndex)) { $bus = $busByIndex[$diskIndex] }
    $diskSizeGb = $null
    if ($drive.Size) { $diskSizeGb = [math]::Round(([double] $drive.Size / 1GB), 1) }
    $physicalDisks += [ordered] @{
        index      = $diskIndex
        model      = (Get-Text $drive.Model)
        interface  = $bus
        media_type = $media
        size_gb    = $diskSizeGb
    }
}

$partitionToDisk = @{}
try {
    foreach ($link in @(Get-CimInstance -ClassName Win32_DiskDriveToDiskPartition -ErrorAction Stop)) {
        $partition = (Get-RefId $link.Dependent).ToLower()
        $disk = (Get-RefId $link.Antecedent).ToLower()
        if ($partition) { $partitionToDisk[$partition] = $disk }
    }
} catch { $partitionToDisk = @{} }

$volumeToPartition = @{}
try {
    foreach ($link in @(Get-CimInstance -ClassName Win32_LogicalDiskToPartition -ErrorAction Stop)) {
        $volume = (Get-RefId $link.Dependent).ToUpper()
        $partition = (Get-RefId $link.Antecedent).ToLower()
        if ($volume) { $volumeToPartition[$volume] = $partition }
    }
} catch { $volumeToPartition = @{} }

$volumes = @()
foreach ($logical in @(Get-WmiSafe 'Win32_LogicalDisk')) {
    if (-not $logical -or $logical.DriveType -ne 3) { continue }   # 3 = a fixed disk
    $letter = (Get-Text $logical.DeviceID).ToUpper()
    if (-not $letter) { continue }
    $volumeSize = $null
    if ($logical.Size) { $volumeSize = [math]::Round(([double] $logical.Size / 1GB), 1) }
    $volumeFree = $null
    if ($null -ne $logical.FreeSpace) { $volumeFree = [math]::Round(([double] $logical.FreeSpace / 1GB), 1) }
    $diskIndex = $null
    $diskModel = ''
    $partition = $volumeToPartition[$letter]
    if ($partition) {
        $diskPath = $partitionToDisk[$partition]
        if ($diskPath -and $diskModels.ContainsKey($diskPath)) {
            $diskIndex = $diskModels[$diskPath].index
            $diskModel = $diskModels[$diskPath].model
        }
    }
    $volumes += [ordered] @{
        letter     = $letter
        label      = (Get-Text $logical.VolumeName)
        filesystem = (Get-Text $logical.FileSystem)
        size_gb    = $volumeSize
        free_gb    = $volumeFree
        disk_index = $diskIndex
        disk_model = $diskModel
    }
}

$ipAddress = ''
$macAddress = ''
foreach ($net in @($nets)) {
    if (-not $net -or -not $net.IPEnabled) { continue }
    $v4 = $null
    foreach ($address in @($net.IPAddress)) {
        if ($address -match '^\d{1,3}(\.\d{1,3}){3}$') { $v4 = $address; break }
    }
    if (-not $v4) { continue }
    $hasGateway = $false
    if ($net.DefaultIPGateway) { if (@($net.DefaultIPGateway).Count -gt 0) { $hasGateway = $true } }
    if ($hasGateway -or -not $ipAddress) {
        $ipAddress = $v4
        $macAddress = Get-Text $net.MACAddress
    }
    if ($hasGateway) { break }
}

$currentUser = ''
if ($cs) { $currentUser = Get-Text $cs.UserName }
if (-not $currentUser) { $currentUser = Get-Text $env:USERNAME }
if (-not $currentUser -or $currentUser -eq 'SYSTEM' -or $currentUser.EndsWith('$')) {
    # Started by a GPO as SYSTEM: there is no user on the machine account, so
    # take the owner of the running explorer.exe when somebody is logged in.
    $currentUser = ''
    try {
        $explorers = Get-CimInstance -ClassName Win32_Process -Filter "Name='explorer.exe'" -ErrorAction Stop
        $firstExplorer = @($explorers)[0]
        if ($firstExplorer) {
            $owner = Invoke-CimMethod -InputObject $firstExplorer -MethodName GetOwner -ErrorAction Stop
            if ($owner -and $owner.User) { $currentUser = (Get-Text $owner.Domain) + '\' + (Get-Text $owner.User) }
        }
    } catch { $currentUser = '' }
}

$payload = [ordered] @{
    hostname     = $hostname
    serial       = $serial
    manufacturer = $manufacturer
    model        = $model
    chassis_type = $chassis
    cpu          = $cpuName
    ram_gb       = $ram
    disk_gb      = $diskGb
    os_name      = $osName
    ip_address   = $ipAddress
    mac_address  = $macAddress
    current_user = $currentUser
}
# Only send the lists when the machine really has them: a WMI hiccup must not
# wipe what the server already knows about this PC.
if ($physicalDisks.Count -gt 0) { $payload['disks'] = @($physicalDisks) }
if ($volumes.Count -gt 0) { $payload['volumes'] = @($volumes) }

$json = $payload | ConvertTo-Json -Compress
$body = [System.Text.Encoding]::UTF8.GetBytes($json)
$url = $server + '/api/asset/report'

Write-Host ''
Write-Host ('  IT Helpdesk - asset report: ' + $hostname)
if ($ipAddress) { Write-Host ('  IP: ' + $ipAddress) }
if ($volumes.Count -gt 0) {
    $volumeLines = @()
    foreach ($volume in $volumes) {
        if ($volume.size_gb) { $volumeLines += ($volume.letter + ' ' + [math]::Round([double] $volume.size_gb) + ' GB') }
        else { $volumeLines += $volume.letter }
    }
    Write-Host ('  Disks: ' + ($volumeLines -join ', '))
}
Write-Host ''

$result = $null
$status = 0
try {
    $result = Invoke-RestMethod -Uri $url -Method Post -Body $body -ContentType 'application/json; charset=utf-8' -Headers @{ 'X-Asset-Token' = $token } -TimeoutSec 25 -ErrorAction Stop
    $status = 200
} catch {
    $response = $_.Exception.Response
    if ($response) {
        try { $status = [int] $response.StatusCode } catch { $status = -1 }
    } else {
        $status = 0
    }
}

if ($status -eq 200 -and $result -and $result.ok) {
    if ($result.action -eq 'created') {
        Write-Host ('[OK] Registered as ' + $result.asset_tag) -ForegroundColor Green
        exit 0
    }
    Write-Host ('[OK] Already registered, details updated: ' + $result.asset_tag) -ForegroundColor Green
    exit 5
}

if ($status -eq 401) {
    Write-Host '[X] Token rejected by the server.' -ForegroundColor Red
    Write-Host '    Get the current one on the server with:'
    Write-Host '    docker exec it-helpdesk python manage_agent_token.py --show'
    exit 2
}

if ($status -eq 0) {
    Write-Host ('[X] Cannot reach ' + $server) -ForegroundColor Red
    Write-Host '    Check the PC is on the company network and the server is running.'
    exit 4
}

Write-Host ('[X] The server refused the request (HTTP ' + $status + ').') -ForegroundColor Red
exit 3
