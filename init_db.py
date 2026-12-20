#!/usr/bin/env python3
"""Create an empty database and the first admin account (the production start).

    python init_db.py
    python init_db.py --admin-user admin --admin-password "a-long-password"
    python init_db.py --reset-admin-password admin
    python init_db.py --force            # delete the current database first

Demo data is never loaded here: run `python seed.py` if you want the sample
data for a trial or a demo.
"""

import argparse
import os
import secrets
import sqlite3
import sys
from datetime import datetime

from werkzeug.security import generate_password_hash

import db
import settings

MIN_PASSWORD_LENGTH = 8


def _now():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _generate_password():
    # Readable, strong enough, and easy to type once from a screen.
    return secrets.token_urlsafe(9)


def _create_admin(conn, username, password, full_name):
    conn.execute(
        "INSERT INTO users (username, full_name, password_hash, role, created_at) "
        "VALUES (?, ?, ?, 'admin', ?)",
        (username, full_name, generate_password_hash(password), _now()),
    )
    conn.commit()


def _reset_password(conn, username, password):
    try:
        row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    except sqlite3.OperationalError:
        raise SystemExit("This database has no users table yet. Run: python init_db.py")
    if row is None:
        raise SystemExit(f"No user called '{username}' in this database.")
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), row["id"]),
    )
    conn.commit()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create an empty helpdesk database.")
    parser.add_argument("--db", default=None, help="database file (default: from config.ini)")
    parser.add_argument("--admin-user", default="admin", help="username for the first admin")
    parser.add_argument("--admin-password", default="", help="password (generated if omitted)")
    parser.add_argument("--admin-name", default="مدير النظام", help="display name for the admin")
    parser.add_argument("--reset-admin-password", metavar="USERNAME", default=None,
                        help="set a new password for an existing user and exit")
    parser.add_argument("--force", action="store_true", help="delete an existing database first")
    args = parser.parse_args(argv)

    db_path = args.db or settings.load().database

    if args.reset_admin_password:
        if not os.path.exists(db_path):
            raise SystemExit(f"No database at {db_path}. Run: python init_db.py first.")
        conn = db.connect(db_path)
        password = args.admin_password or _generate_password()
        _reset_password(conn, args.reset_admin_password, password)
        conn.close()
        print(f"New password for '{args.reset_admin_password}': {password}")
        print("Write it down now; it is not shown again.")
        return 0

    if args.admin_password and len(args.admin_password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"The admin password must be at least {MIN_PASSWORD_LENGTH} characters.")

    if args.force:
        if os.path.exists(db_path):
            os.remove(db_path)
            print(f"Deleted the existing database: {db_path}")

    db.init_db(db_path)
    conn = db.connect(db_path)

    existing = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if existing:
        try:
            demo = conn.execute("SELECT value FROM app_meta WHERE key = 'demo_data'").fetchone()
        except sqlite3.OperationalError:
            demo = None
        conn.close()
        print(f"{db_path} already has {existing} user account(s) - nothing to do.")
        if demo:
            print()
            print("WARNING: this database holds the DEMO dataset (it was created with seed.py).")
            print("For the real deployment start clean:")
            print("  python init_db.py --force      (deletes every ticket, asset and account)")
        print("To set a new password: python init_db.py --reset-admin-password <username>")
        return 0

    password = args.admin_password or _generate_password()
    try:
        _create_admin(conn, args.admin_user, password, args.admin_name)
    except sqlite3.IntegrityError:
        conn.close()
        raise SystemExit(f"A user called '{args.admin_user}' already exists.")
    conn.close()

    print(f"Created an empty database: {db_path}")
    print(f"Admin account: {args.admin_user}")
    if args.admin_password:
        print("Password: the one you passed on the command line.")
    else:
        print(f"Password: {password}")
        print("Write it down now; it is not shown again.")
    print()
    print("Next steps:")
    print("  python manage_users.py --add <username> --role technician --name \"<full name>\"")
    print("  python import_csv.py --employees samples/employees.csv --assets samples/assets.csv")
    print("  python serve.py")
    print("For demo data instead: python seed.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
