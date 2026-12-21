#!/usr/bin/env bash
# Nightly backup of the helpdesk: one archive, database and data together.
#
#   sudo bash scripts/backup.sh
#
# What it does, in order:
#   1. Takes a *consistent* snapshot of the SQLite database with sqlite3's
#      backup API - never a raw copy of a file that is being written to.
#   2. Copies the data directory (report logo, profile photos, anything else the
#      app wrote beside the database), leaving the live database files out.
#   3. Packs both into one timestamped archive in ./backups and keeps the last
#      14. A run that fails leaves no archive behind: the archive is written
#      under a temporary name and only renamed once it is complete and readable.
#
# Safe to run twice, and safe to run while the helpdesk is in use.
set -Eeuo pipefail
umask 077

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
DATA_DIR="${DATA_DIR:-$APP_DIR/data}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
DB_FILE="${DB_FILE:-$DATA_DIR/helpdesk.db}"
SERVICE="${SERVICE:-helpdesk}"
KEEP="${KEEP:-14}"
LOG_FILE="${LOG_FILE:-$BACKUP_DIR/backup.log}"

STAMP="$(date +%Y%m%d-%H%M%S)"
NAME="helpdesk-backup-$STAMP"
ARCHIVE="$BACKUP_DIR/$NAME.tar.gz"
# Two runs inside the same second must not overwrite each other: the timer and a
# person running it by hand can collide.
suffix=1
while [ -e "$ARCHIVE" ]; do
    suffix=$((suffix + 1))
    NAME="helpdesk-backup-$STAMP-$suffix"
    ARCHIVE="$BACKUP_DIR/$NAME.tar.gz"
done
PARTIAL="$BACKUP_DIR/.partial-$STAMP-$$.tar.gz"
STAGING="$BACKUP_DIR/.staging-$STAMP-$$"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR" 2>/dev/null || true
: >>"$LOG_FILE"

log() {
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"
}

cleanup() {
    rm -rf "$STAGING"
    rm -f "$PARTIAL"
}

on_error() {
    local code=$?
    log "ERROR: backup failed (line $1, exit $code). No archive was written."
    cleanup
    exit "$code"
}
trap 'on_error $LINENO' ERR
trap cleanup EXIT

have_docker() {
    command -v docker >/dev/null 2>&1 || return 1
    docker compose version >/dev/null 2>&1 || return 1
}

container_running() {
    have_docker || return 1
    ( cd "$APP_DIR" && docker compose ps --status running --services 2>/dev/null ) \
        | grep -qx "$SERVICE"
}

# --- 1. a consistent database snapshot ---------------------------------------
mkdir -p "$STAGING/db" "$STAGING/data"
STAGING_NAME="$(basename "$STAGING")"

if container_running; then
    log "Snapshotting the database from the running container ($SERVICE)."
    ( cd "$APP_DIR" && docker compose exec -T "$SERVICE" \
        python backup_db.py --out "/backups/$STAGING_NAME" --keep 1 ) >>"$LOG_FILE" 2>&1 \
        || { log "ERROR: the container could not write the database snapshot."; exit 1; }
    snapshot="$(find "$STAGING" -maxdepth 2 -type f -name '*.db' | head -n 1)"
else
    log "The container is not running; snapshotting the database file directly."
    command -v python3 >/dev/null 2>&1 \
        || { log "ERROR: neither a running container nor python3 is available."; exit 1; }
    [ -f "$DB_FILE" ] || { log "ERROR: no database at $DB_FILE - nothing to back up."; exit 1; }
    python3 - "$DB_FILE" "$STAGING/db/helpdesk.db" <<'PY' >>"$LOG_FILE" 2>&1
import sqlite3
import sys

source_path, target_path = sys.argv[1], sys.argv[2]
source = sqlite3.connect("file:%s?mode=ro" % source_path, uri=True)
target = sqlite3.connect(target_path)
try:
    with target:
        source.backup(target)
finally:
    target.close()
    source.close()
PY
    snapshot="$STAGING/db/helpdesk.db"
fi

[ -n "${snapshot:-}" ] && [ -s "$snapshot" ] \
    || { log "ERROR: the database snapshot came out empty."; exit 1; }
if [ "$snapshot" != "$STAGING/db/helpdesk.db" ]; then
    mv -f "$snapshot" "$STAGING/db/helpdesk.db"
fi
log "Database snapshot: $(du -h "$STAGING/db/helpdesk.db" | cut -f1)"

# --- 2. the data directory, without the live database files -------------------
if [ -d "$DATA_DIR" ]; then
    tar -C "$DATA_DIR" \
        --exclude='*.db' --exclude='*.db-wal' --exclude='*.db-shm' \
        -cf - . 2>>"$LOG_FILE" | tar -C "$STAGING/data" -xf - \
        || { log "ERROR: could not copy the data directory $DATA_DIR."; exit 1; }
    data_files="$(find "$STAGING/data" -type f | wc -l | tr -d ' ')"
    log "Data directory copied: $data_files file(s) from $DATA_DIR"
else
    data_files=0
    log "WARNING: no data directory at $DATA_DIR; the archive carries the database only."
fi

# --- 3. a manifest, so a restore can say what it is looking at ----------------
{
    echo "format: 1"
    echo "created: $(date '+%Y-%m-%d %H:%M:%S %Z')"
    echo "host: $(hostname 2>/dev/null || echo unknown)"
    echo "app_dir: $APP_DIR"
    echo "database: db/helpdesk.db ($(stat -c %s "$STAGING/db/helpdesk.db" 2>/dev/null || echo 0) bytes)"
    echo "data_files: ${data_files:-0}"
    if command -v git >/dev/null 2>&1 && [ -d "$APP_DIR/.git" ]; then
        echo "version: $(git -C "$APP_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    fi
} >"$STAGING/MANIFEST.txt"

# --- 4. one archive, written under a temporary name first ---------------------
log "Packing $NAME.tar.gz ..."
tar -czf "$PARTIAL" -C "$STAGING" . || { log "ERROR: tar failed."; exit 1; }
tar -tzf "$PARTIAL" >/dev/null 2>&1 || { log "ERROR: the archive is not readable."; exit 1; }
mv -f "$PARTIAL" "$ARCHIVE"
chmod 600 "$ARCHIVE"
size="$(du -h "$ARCHIVE" | cut -f1)"
log "Archive written: $ARCHIVE ($size)"

# --- 5. keep the newest 14 ---------------------------------------------------
removed=0
mapfile -t old < <(ls -1t "$BACKUP_DIR"/helpdesk-backup-*.tar.gz 2>/dev/null | tail -n "+$((KEEP + 1))" || true)
for path in "${old[@]:-}"; do
    [ -n "$path" ] || continue
    rm -f "$path" && removed=$((removed + 1))
done
kept="$(ls -1 "$BACKUP_DIR"/helpdesk-backup-*.tar.gz 2>/dev/null | wc -l | tr -d ' ')"
log "Keeping the newest $KEEP archive(s): $kept on disk, $removed removed."

# Leftover staging folders from an interrupted run are useless; clear the old ones.
find "$BACKUP_DIR" -maxdepth 1 -type d -name '.staging-*' -mtime +1 -exec rm -rf {} + 2>/dev/null || true

echo "$ARCHIVE"
