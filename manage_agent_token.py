#!/usr/bin/env python3
"""Print or rotate the token the asset agent posts with.

    python manage_agent_token.py --show
    python manage_agent_token.py --rotate

In the Docker deployment the app lives in a container, so run it there:

    docker exec it-helpdesk python manage_agent_token.py --show

The token is kept in the database (table app_meta), so it survives a rebuild
and travels with the backups. It is created automatically the first time the
app starts; --rotate replaces it, and every PC needs the new value afterwards.
"""

import argparse
import os
import sys

import db
import settings


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Show or rotate the token used by deploy/agent/IT-Asset-Report.bat."
    )
    parser.add_argument("--db", default=None, help="database file (default: from config.ini)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--show", action="store_true", help="print the current token (default)")
    group.add_argument("--rotate", action="store_true", help="replace it with a new one")
    args = parser.parse_args(argv)

    db_path = args.db or settings.load().database
    if not os.path.exists(db_path):
        raise SystemExit(f"No database at {db_path}. Run: python init_db.py")

    conn = db.connect(db_path)
    try:
        if args.rotate:
            token = db.rotate_agent_token(conn)
            print("New asset token:")
        else:
            token = db.agent_token(conn)
            print("Asset token:")
    finally:
        conn.close()

    print()
    print(f"  {token}")
    print()
    print("Put it in deploy/agent/IT-Asset-Report.bat on this line:")
    print(f'  set "ASSET_TOKEN={token}"')
    print()
    if args.rotate:
        print("The old token stopped working: every PC has to get the new one.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
