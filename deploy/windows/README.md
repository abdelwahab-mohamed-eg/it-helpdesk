# Windows deployment kit

Everything here is run from an **elevated PowerShell** ("Run as administrator")
on the Windows Server that will host the app.

| Script | What it does |
| --- | --- |
| `install.ps1` | Checks Python 3.10+ (installs it with winget if missing), creates `.venv`, installs `requirements.txt`, writes `config.ini`, creates an empty database with the first admin account, opens the firewall port, installs the service and registers the nightly backup task. |
| `install-service.ps1` | Installs the app as a Windows service with [WinSW](https://github.com/winsw/winsw) (downloaded into `deploy\windows\tools`), start mode Automatic, restart on crash, logs in `logs\`. |
| `register-startup-task.ps1` | No-download alternative: starts the app at boot through Task Scheduler as SYSTEM. Use it if the WinSW download is blocked. |
| `register-backup-task.ps1` | Nightly `backup_db.py` at 02:00 as SYSTEM; keeps the newest 30 copies in `backups\`. |
| `uninstall-service.ps1` | Stops and removes the service, the startup task and the backup task. The database and backups are left alone. |

## Typical run

```powershell
cd C:\ITHelpdesk
powershell -ExecutionPolicy Bypass -File .\deploy\windows\install.ps1
```

Useful switches: `-Port 8080`, `-AdminUser admin`, `-AdminPassword "..."`,
`-SkipFirewall`, `-SkipService`, `-SkipBackupTask`, `-DemoData` (trial only).

## Requirements

- Windows Server 2019/2022 or Windows 10/11.
- Python 3.10+ (the script installs 3.12 with winget when Python is missing).
- WinSW needs .NET Framework 4.6.1+, which those Windows versions ship with.
- Internet access during installation (Python, pip packages, WinSW).

## Firewall

`install.ps1` creates the inbound rule `IT Helpdesk (TCP <port>)` for the Domain
and Private profiles. By hand:

```powershell
New-NetFirewallRule -DisplayName "IT Helpdesk (TCP 8080)" -Direction Inbound `
  -Protocol TCP -LocalPort 8080 -Action Allow -Profile Domain,Private
```

## Logs and management

```powershell
Get-Service ITHelpdesk
Restart-Service ITHelpdesk
Get-Content .\logs\*.log -Tail 40
```

With the scheduled-task option, replace those with
`Get-ScheduledTask -TaskName ITHelpdesk`, `Start-ScheduledTask`,
`Stop-ScheduledTask`.
