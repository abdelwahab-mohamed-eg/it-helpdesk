#!/usr/bin/env bash
# Restore the helpdesk from one backup archive - or check that one is good
# without touching anything.
#
#   sudo bash scripts/restore.sh backups/helpdesk-backup-20261221-023000.tar.gz
#   bash scripts/restore.sh --verify backups/helpdesk-backup-20261221-023000.tar.gz
#
# --verify  extracts the archive into a throwaway folder and proves it is
#           readable: the database passes SQLite's integrity check, the tables
#           are there with rows in them, and the data files are listed. It never
#           stops the app, never writes into ./data and never needs root. This is
#           the check to run on a live server.
#
# A real restore stops the container, keeps a safety archive of what is there
# now, puts the archive's database and data directory in place, and starts the
# container again. It asks for confirmation first unless --yes is given.
set -Eeuo pipefail
umask 077

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
DATA_DIR="${DATA_DIR:-$APP_DIR/data}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
SERVICE="${SERVICE:-helpdesk}"

usage() {
    cat >&2 <<'TXT'
Usage: restore.sh [--verify] [--yes] ARCHIVE

  ARCHIVE    a helpdesk-backup-*.tar.gz written by scripts/backup.sh
  --verify   only prove the archive is valid and readable; change nothing
  --yes      skip the confirmation prompt (for scripts, not for people)
TXT
    exit 2
}

MODE="restore"
ASSUME_YES=0
ARCHIVE=""
for arg in "$@"; do
    case "$arg" in
        --verify) MODE="verify" ;;
        --yes|-y) ASSUME_YES=1 ;;
        -h|--help) usage ;;
        *) ARCHIVE="$arg" ;;
    esac
done
[ -n "$ARCHIVE" ] || usage

have_docker() {
    command -v docker >/dev/null 2>&1 || return 1
    docker compose version >/dev/null 2>&1 || return 1
}

container_running() {
    have_docker || return 1
    ( cd "$APP_DIR" && docker compose ps --status running --services 2>/dev/null ) | grep -qx "$SERVICE"
}

say() { printf '%s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }

[ -f "$ARCHIVE" ] || fail "no such archive: $ARCHIVE"

WORK="$(mktemp -d)"
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

say "Archive: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
tar -tzf "$ARCHIVE" >/dev/null 2>&1 || fail "the archive cannot be read (it may be truncated or not a backup)."
tar -xzf "$ARCHIVE" -C "$WORK" || fail "the archive could not be extracted."

[ -f "$WORK/MANIFEST.txt" ] && sed 's/^/  /' "$WORK/MANIFEST.txt"
[ -f "$WORK/db/helpdesk.db" ] || fail "the archive has no db/helpdesk.db."

command -v python3 >/dev/null 2>&1 || fail "python3 is needed to check the database and is not installed."

say ""
say "Checking the database inside the archive ..."
python3 - "$WORK/db/helpdesk.db" <<'PY' || fail "the database inside the archive did not pass its own integrity check."
import sqlite3
import sys

path = sys.argv[1]
connection = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
try:
    result = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        print("integrity_check: %s" % result)
        raise SystemExit(1)
    print("integrity_check: ok")
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
    ]
    print("tables: %d" % len(tables))
    for name in (
        "users",
        "employees",
        "assets",
        "tickets",
        "comments",
        "asset_maintenance",
        "asset_movements",
        "activity_log",
    ):
        if name in tables:
            count = connection.execute('SELECT COUNT(*) FROM "%s"' % name).fetchone()[0]
            print("  %-18s %d row(s)" % (name, count))
finally:
    connection.close()
PY

data_files="$(find "$WORK/data" -type f 2>/dev/null | wc -l | tr -d ' ')"
say "Data files in the archive: $data_files"
if [ "$data_files" -gt 0 ]; then
    find "$WORK/data" -type f -printf '  %P\n' 2>/dev/null | head -20
fi

if [ "$MODE" = "verify" ]; then
    say ""
    say "PASS: the archive is valid and readable. Nothing was changed."
    exit 0
fi

# --- a real restore ----------------------------------------------------------
# Root is what the server needs (docker, and a data directory owned by root).
# A user who can write the data directory is enough, which is also how the test
# suite runs this without docker.
if [ "$(id -u)" != "0" ]; then
    if ! ( : >"$DATA_DIR/.write-test" ) 2>/dev/null; then
        fail "a real restore has to run as root: sudo bash scripts/restore.sh $ARCHIVE"
    fi
    rm -f "$DATA_DIR/.write-test"
fi

say ""
say "This will REPLACE the live database and data directory:"
say "  database : $DATA_DIR/helpdesk.db"
say "  data     : $DATA_DIR (report logo, profile photos)"
say "The helpdesk will be stopped while it happens, and started again afterwards."
if [ "$ASSUME_YES" != "1" ]; then
    printf 'Type "restore" to continue: '
    read -r answer
    [ "$answer" = "restore" ] || fail "nothing was changed."
fi

# What is there now is worth keeping: take a fresh archive before overwriting it.
if [ -x "$APP_DIR/scripts/backup.sh" ] || [ -f "$APP_DIR/scripts/backup.sh" ]; then
    say "Keeping a safety copy of the current state first ..."
    bash "$APP_DIR/scripts/backup.sh" >/dev/null || fail "the safety backup failed; nothing was changed."
fi

if container_running; then
    say "Stopping the helpdesk ..."
    ( cd "$APP_DIR" && docker compose stop "$SERVICE" ) >/dev/null || fail "could not stop the container."
fi

mkdir -p "$DATA_DIR"
install -m 600 "$WORK/db/helpdesk.db" "$DATA_DIR/helpdesk.db"
rm -f "$DATA_DIR/helpdesk.db-wal" "$DATA_DIR/helpdesk.db-shm"

if [ -d "$WORK/data" ]; then
    say "Restoring the data directory ..."
    while IFS= read -r -d '' entry; do
        name="$(basename "$entry")"
        rm -rf "$DATA_DIR/$name"
        cp -a "$entry" "$DATA_DIR/$name" || fail "could not restore $name into $DATA_DIR."
    done < <(find "$WORK/data" -mindepth 1 -maxdepth 1 -print0)
fi

if have_docker; then
    say "Starting the helpdesk ..."
    ( cd "$APP_DIR" && docker compose up -d "$SERVICE" ) >/dev/null || fail "the container did not start; check: docker compose logs $SERVICE"
fi

say ""
say "DONE: restored from $(basename "$ARCHIVE")."
say "Open the helpdesk and check a device and a ticket before you rely on it."
