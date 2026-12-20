# Linux deployment

Two supported ways. Both keep the SQLite file and the backups on the host, and
both survive a reboot.

## 1. Docker Compose (recommended)

```bash
cd /opt/it-helpdesk          # the project copied to the VM
docker compose up -d --build
docker compose logs -f
```

- The database is `./data/helpdesk.db`, the backups go to `./backups`.
- On first boot the container creates an empty database and prints the admin
  password once: `docker compose logs helpdesk | grep -A2 "Admin account"`.
- `restart: unless-stopped` is the restart policy: the container comes back
  after a VM reboot, and stays down if you stopped it on purpose.
- Uncomment `DEMO_DATA: "1"` in `docker-compose.yml` for the demo dataset.
- Upgrade: `git pull` (or copy the new files) and `docker compose up -d --build`.

Plain `docker run`, same volumes:

```bash
docker build -t it-helpdesk .
docker run -d --name it-helpdesk --restart unless-stopped \
  -p 8080:8080 \
  -v /opt/it-helpdesk/data:/data \
  -v /opt/it-helpdesk/backups:/backups \
  it-helpdesk
```

## 2. Bare metal with systemd

```bash
cd /opt/it-helpdesk
./deploy/linux/install.sh /opt/it-helpdesk
sudo useradd -r -s /usr/sbin/nologin helpdesk
sudo chown -R helpdesk:helpdesk /opt/it-helpdesk
sudo cp deploy/linux/it-helpdesk.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now it-helpdesk
sudo systemctl status it-helpdesk
```

`Restart=always` in the unit keeps the app running, and `enable` starts it at
boot. Logs: `journalctl -u it-helpdesk -f`.

## Nightly backup

Either path, one cron line on the host (see `deploy/linux/backup.cron`):

```cron
15 2 * * * cd /opt/it-helpdesk && docker compose exec -T helpdesk python backup_db.py >> /var/log/helpdesk-backup.log 2>&1
```

For a bare-metal install use `.venv/bin/python backup_db.py` instead. Each run
writes `backups/helpdesk-YYYYMMDD-HHMMSS.db` and keeps the newest 30.

## Firewall

```bash
sudo ufw allow 8080/tcp
# or firewalld
sudo firewall-cmd --add-port=8080/tcp --permanent && sudo firewall-cmd --reload
```

## Restore

```bash
sudo systemctl stop it-helpdesk        # or: docker compose stop
cp backups/helpdesk-20261220-020000.db helpdesk.db
sudo systemctl start it-helpdesk
```
