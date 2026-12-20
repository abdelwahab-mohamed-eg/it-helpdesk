#!/usr/bin/env python3
"""Create and manage login accounts (admin / technician).

    python manage_users.py --list
    python manage_users.py --add sara --role technician --name "سارة أحمد"
    python manage_users.py --add admin2 --role admin --name "مدير ثانٍ"
    python manage_users.py --reset-password sara

When no password is given, a random one is generated and printed once.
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

ROLES = ("admin", "technician")


def _now():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manage helpdesk login accounts.")
    parser.add_argument("--db", default=None, help="database file (default: from config.ini)")
    parser.add_argument("--list", action="store_true", help="show the existing accounts")
    parser.add_argument("--add", metavar="USERNAME", help="create an account")
    parser.add_argument("--role", choices=ROLES, default="technician")
    parser.add_argument("--name", default="", help="display name shown in the app")
    parser.add_argument("--password", default="", help="password (generated if omitted)")
    parser.add_argument("--reset-password", metavar="USERNAME", help="set a new password")
    args = parser.parse_args(argv)

    db_path = args.db or settings.load().database
    if not os.path.exists(db_path):
        raise SystemExit(f"No database at {db_path}. Run: python init_db.py")
    conn = db.connect(db_path)

    if args.list or (not args.add and not args.reset_password):
        rows = conn.execute("SELECT username, full_name, role, created_at FROM users ORDER BY role, username").fetchall()
        if not rows:
            print("No accounts yet. Run: python init_db.py")
            return 0
        print(f"{'username':<16}{'role':<12}{'name':<28}created")
        for row in rows:
            print(f"{row['username']:<16}{row['role']:<12}{row['full_name']:<28}{row['created_at']}")
        return 0

    if args.add:
        name = args.name.strip() or args.add
        password = args.password or secrets.token_urlsafe(9)
        if len(password) < 8:
            raise SystemExit("The password must be at least 8 characters.")
        try:
            conn.execute(
                "INSERT INTO users (username, full_name, password_hash, role, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (args.add, name, generate_password_hash(password), args.role, _now()),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise SystemExit(f"Could not create '{args.add}' - the username is already taken.")
        print(f"Created {args.role} account '{args.add}' ({name}).")
        print(f"Password: {password if not args.password else 'the one you passed'}")
        if not args.password:
            print("Write it down now; it is not shown again.")
        return 0

    if args.reset_password:
        row = conn.execute("SELECT id FROM users WHERE username = ?", (args.reset_password,)).fetchone()
        if row is None:
            raise SystemExit(f"No user called '{args.reset_password}'.")
        password = args.password or secrets.token_urlsafe(9)
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), row["id"]),
        )
        conn.commit()
        print(f"New password for '{args.reset_password}': {password}")
        print("Write it down now; it is not shown again.")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
