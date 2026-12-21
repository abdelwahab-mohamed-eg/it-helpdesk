#!/usr/bin/env bash
# Upload the newest backup archive to Google Drive, and keep the Drive tidy.
#
#   sudo bash scripts/upload-drive.sh              # newest local archive
#   sudo bash scripts/upload-drive.sh <archive>    # one specific archive
#
# The remote is rclone's `gdrive` (see README: "Off-server copy"). The archive
# goes into the `it-helpdesk-backups` folder, and the folder is pruned to the
# newest 14 - the same retention as the local folder - so the Drive never fills
# with old copies.
#
# Safe to run twice: an archive that is already there is not uploaded again, and
# a second run with nothing to do changes nothing. If rclone or the remote is
# not set up, it says so in the log and exits 0, so the nightly job keeps
# working while the Drive side is still being configured.
set -Eeuo pipefail
umask 077

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
LOG_FILE="${LOG_FILE:-$BACKUP_DIR/backup.log}"
REMOTE="${RCLONE_REMOTE:-gdrive}"
REMOTE_DIR="${REMOTE_DIR:-it-helpdesk-backups}"
KEEP="${KEEP:-14}"
PATTERN='helpdesk-backup-*.tar.gz'

mkdir -p "$BACKUP_DIR"
: >>"$LOG_FILE"

log() {
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"
}

fail() {
    log "ERROR: $*"
    exit 1
}

# rclone keeps its configuration per user: the timer runs as root, so the remote
# has to exist for root. RCLONE_CONFIG points somewhere else when it does not.
RCLONE_CONFIG="${RCLONE_CONFIG:-}"
if [ -n "$RCLONE_CONFIG" ]; then
    export RCLONE_CONFIG
fi

if ! command -v rclone >/dev/null 2>&1; then
    log "rclone is not installed; skipping the off-server copy."
    exit 0
fi

if ! rclone listremotes 2>/dev/null | grep -qx "$REMOTE:"; then
    log "The rclone remote '$REMOTE' is not configured for this user; skipping the off-server copy."
    log "Configure it once with: sudo rclone config create $REMOTE drive config_is_local=false"
    exit 0
fi

# Which archive: the one given, or the newest one on disk.
ARCHIVE="${1:-}"
if [ -z "$ARCHIVE" ]; then
    # The names are timestamps, so the last one in name order is the newest -
    # the same order the pruning below uses.
    ARCHIVE="$(ls -1 "$BACKUP_DIR"/$PATTERN 2>/dev/null | sort | tail -n 1 || true)"
fi
[ -n "$ARCHIVE" ] || fail "there is no archive in $BACKUP_DIR to upload; run scripts/backup.sh first."
[ -f "$ARCHIVE" ] || fail "no such archive: $ARCHIVE"

NAME="$(basename "$ARCHIVE")"
SIZE="$(stat -c %s "$ARCHIVE")"
TARGET="$REMOTE:$REMOTE_DIR/$NAME"

# A drive remote can skip its trash, so pruned archives do not keep using quota.
TRASH_FLAG=()
if rclone config show "$REMOTE:" 2>/dev/null | grep -qi '^type = drive$'; then
    TRASH_FLAG=(--drive-use-trash=false)
fi

log "Uploading $NAME ($((SIZE / 1024)) KB) to $REMOTE:$REMOTE_DIR ..."
rclone mkdir "$REMOTE:$REMOTE_DIR" >>"$LOG_FILE" 2>&1 || fail "could not create $REMOTE:$REMOTE_DIR."
# copyto skips the transfer when the destination already has the same size and
# modification time, which is what makes a second run free.
rclone copyto "$ARCHIVE" "$TARGET" >>"$LOG_FILE" 2>&1 || fail "the upload of $NAME failed."

# Prove it landed with the right size instead of trusting the exit code.
REMOTE_SIZE="$(rclone lsf --files-only --separator ';' --format sp "$REMOTE:$REMOTE_DIR" 2>/dev/null \
    | awk -F';' -v name="$NAME" '$2 == name { print $1 }' | head -n 1)"
if [ "$REMOTE_SIZE" != "$SIZE" ]; then
    fail "the copy on the remote is not the right size (local $SIZE, remote ${REMOTE_SIZE:-missing})."
fi
log "Uploaded and verified: $TARGET"

# --- keep the newest 14 on the remote ---------------------------------------
mapfile -t remote_files < <(
    rclone lsf --files-only --include "$PATTERN" "$REMOTE:$REMOTE_DIR" 2>/dev/null | sort
)
count=${#remote_files[@]}
removed=0
if [ "$count" -gt "$KEEP" ]; then
    for ((i = 0; i < count - KEEP; i++)); do
        old="${remote_files[$i]}"
        rclone deletefile "${TRASH_FLAG[@]}" "$REMOTE:$REMOTE_DIR/$old" >>"$LOG_FILE" 2>&1 \
            || fail "could not remove the old archive $old from the remote."
        removed=$((removed + 1))
    done
fi
log "Remote keeps the newest $KEEP archive(s): $((count - removed)) on the Drive, $removed removed."

echo "Drive folder: $REMOTE:$REMOTE_DIR"
rclone lsf --separator '  ' --format "tp" "$REMOTE:$REMOTE_DIR" 2>/dev/null | sort | sed 's/^/  /'
