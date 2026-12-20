#!/bin/sh
# Container entry point: create the database on first boot, then serve the app.
set -e

DB="${IT_HELPDESK_DB:-/data/helpdesk.db}"
mkdir -p "$(dirname "$DB")" "${IT_HELPDESK_BACKUP_DIR:-/backups}"

if [ ! -f "$DB" ]; then
    if [ "${DEMO_DATA:-0}" = "1" ]; then
        echo "Creating the database with the demo dataset."
        python seed.py --db "$DB"
    else
        echo "Creating an empty database with the first admin account."
        python init_db.py --db "$DB" --admin-user "${ADMIN_USER:-admin}"
    fi
fi

exec python serve.py
