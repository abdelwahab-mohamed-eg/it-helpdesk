#!/usr/bin/env python3
"""Back up the SQLite database and keep the newest copies.

    python backup_db.py                 # backups/helpdesk-20261220-113000.db, keeps 30
    python backup_db.py --keep 60
    python backup_db.py --out D:\\backups

The copy uses sqlite3's backup API, so it is safe to run while the helpdesk is
being used: it takes a consistent snapshot instead of copying a file that is
being written to.

Restore: stop the service, copy the chosen backup over the database file
(helpdesk.db), then start the service again.
"""

import argparse
import os
import sqlite3
import sys
from datetime import datetime

import settings


def prune(out_dir, keep):
    files = [
        os.path.join(out_dir, name)
        for name in os.listdir(out_dir)
        if name.lower().endswith(".db") and os.path.isfile(os.path.join(out_dir, name))
    ]
    files.sort(key=os.path.getmtime, reverse=True)
    removed = []
    for path in files[keep:]:
        os.remove(path)
        removed.append(path)
    return removed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Back up the helpdesk database.")
    parser.add_argument("--db", default=None, help="database file (default: from config.ini)")
    parser.add_argument("--out", default=None, help="backup folder (default: backups next to the app)")
    parser.add_argument("--keep", type=int, default=30, help="how many backups to keep (default 30)")
    args = parser.parse_args(argv)

    if args.keep < 1:
        raise SystemExit("--keep must be 1 or more.")

    db_path = args.db or settings.load().database
    if not os.path.exists(db_path):
        raise SystemExit(f"No database at {db_path} - nothing to back up.")

    out_dir = (
        args.out
        or os.environ.get("IT_HELPDESK_BACKUP_DIR")
        or os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    )
    os.makedirs(out_dir, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    stem = os.path.splitext(os.path.basename(db_path))[0]
    target = os.path.join(out_dir, f"{stem}-{stamp}.db")
    # Two runs inside the same second must not overwrite each other.
    counter = 1
    while os.path.exists(target):
        counter += 1
        target = os.path.join(out_dir, f"{stem}-{stamp}-{counter}.db")

    source = sqlite3.connect(db_path)
    destination = sqlite3.connect(target)
    try:
        with destination:
            source.backup(destination)
    finally:
        destination.close()
        source.close()

    size_kb = round(os.path.getsize(target) / 1024, 1)
    print(f"Backup written: {target} ({size_kb} KB)")

    removed = prune(out_dir, args.keep)
    for path in removed:
        print(f"Removed old backup: {os.path.basename(path)}")
    print(f"Keeping the newest {args.keep} backup(s) in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
