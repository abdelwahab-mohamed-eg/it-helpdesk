#!/usr/bin/env bash
# Install the nightly backup timer. One line, safe to run again.
#
#   cd /opt/it-helpdesk && sudo bash scripts/install-backup-timer.sh
#
# It writes a systemd service and timer that run scripts/backup.sh every day at
# 02:30, enables them, and prints the schedule. Running it twice changes nothing
# beyond rewriting the same two files.
set -Eeuo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
AT="${AT:-02:30}"
SERVICE_NAME="it-helpdesk-backup"

say() { printf '%s\n' "$*"; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[ -f "$APP_DIR/scripts/backup.sh" ] || fail "scripts/backup.sh is missing from $APP_DIR."
chmod +x "$APP_DIR/scripts/backup.sh" "$APP_DIR/scripts/restore.sh" \
    "$APP_DIR/scripts/upload-drive.sh" 2>/dev/null || true
mkdir -p "$APP_DIR/backups"
chmod 700 "$APP_DIR/backups"

# UNIT_DIR writes the two unit files there and stops, without touching systemd.
# The test suite uses it, and so does anyone who wants to read them first.
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
if [ "$UNIT_DIR" = "/etc/systemd/system" ]; then
    [ "$(id -u)" = "0" ] || fail "run this with sudo: sudo bash scripts/install-backup-timer.sh"
    command -v systemctl >/dev/null 2>&1 || fail "systemd is not available on this machine."
else
    mkdir -p "$UNIT_DIR"
fi

# The backup needs docker, and docker needs the daemon up: ordering is explicit.
cat >"$UNIT_DIR/$SERVICE_NAME.service" <<EOF
[Unit]
Description=IT Helpdesk nightly backup
Documentation=file://$APP_DIR/README.md
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
WorkingDirectory=$APP_DIR
ExecStart=/bin/bash $APP_DIR/scripts/backup.sh
# The Drive copy runs straight after a good backup, in the same job: one timer.
# It exits 0 while the remote is not configured yet, so a missing Drive setup
# never marks the nightly backup as failed.
ExecStartPost=/bin/bash $APP_DIR/scripts/upload-drive.sh
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
TimeoutStartSec=30min
EOF

cat >"$UNIT_DIR/$SERVICE_NAME.timer" <<EOF
[Unit]
Description=IT Helpdesk backup every day at $AT

[Timer]
OnCalendar=*-*-* $AT:00
Persistent=true
RandomizedDelaySec=5min
Unit=$SERVICE_NAME.service

[Install]
WantedBy=timers.target
EOF

if [ "$UNIT_DIR" != "/etc/systemd/system" ]; then
    say ""
    say "Nightly backup configured: every day at $AT (systemd timer, catches up if the VM was off)."
    say "Unit files written to $UNIT_DIR (systemd not touched)."
    ls -1 "$UNIT_DIR/$SERVICE_NAME".* | sed 's/^/  /'
    exit 0
fi

systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME.timer" >/dev/null 2>&1 || true
systemctl restart "$SERVICE_NAME.timer" || fail "the timer could not be started."

say ""
say "Nightly backup installed: every day at $AT (systemd timer, catches up if the VM was off)."
say ""
systemctl list-timers --all "$SERVICE_NAME.timer" --no-pager 2>/dev/null | sed 's/^/  /' || true
say ""
say "Run one now:      sudo bash $APP_DIR/scripts/backup.sh && sudo bash $APP_DIR/scripts/upload-drive.sh"
say "Watch the log:    tail -f $APP_DIR/backups/backup.log"
say "Check an archive: bash $APP_DIR/scripts/restore.sh --verify <archive>"
