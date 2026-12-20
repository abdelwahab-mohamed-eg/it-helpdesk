"""Production entry point: serves the app with waitress instead of the Flask dev server.

    python serve.py

Host, port and database come from config.ini (see config.ini.example) or from the
IT_HELPDESK_HOST / IT_HELPDESK_PORT / IT_HELPDESK_DB environment variables.
"""

import os
import sys

from waitress import serve

import settings
from app import create_app


def main():
    cfg = settings.load()

    if not os.path.exists(cfg.database):
        print(f"No database at {cfg.database}")
        print("Create one first:")
        print("  python seed.py       # demo data (trials and demos only)")
        print("  python init_db.py    # empty database with the first admin account")
        return 1

    app = create_app()
    print(f"IT Helpdesk serving on http://{cfg.host}:{cfg.port}", flush=True)
    print(f"Database: {cfg.database}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        serve(app, host=cfg.host, port=cfg.port, threads=8, ident="IT Helpdesk")
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
