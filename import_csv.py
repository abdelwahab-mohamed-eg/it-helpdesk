#!/usr/bin/env python3
"""Import employees and assets from CSV files.

    python import_csv.py --employees samples/employees.csv --assets samples/assets.csv
    python import_csv.py --employees samples/employees.csv --dry-run

Employee columns : full_name, department, email, phone
Asset columns    : asset_tag, name, type, serial, employee_email, location,
                   status, purchase_date, notes

- Header names are case-insensitive; spaces and dashes are ignored.
- `type` and `status` accept the English key (laptop, in_use) or the Arabic
  label used in the interface (لابتوب, قيد الاستخدام).
- Employees are matched on email (or on name + department when the row has no
  email), assets on asset_tag, so running the same file twice updates rows
  instead of duplicating them.
- Bad rows are reported with their line number and skipped; the rest still
  imports. The command exits with status 1 when any row failed.
"""

import argparse
import csv
import os
import sys
from datetime import datetime

import db
import settings
from app import ASSET_STATUSES, ASSET_TYPES

EMPLOYEE_REQUIRED = ["full_name", "department"]
ASSET_REQUIRED = ["name", "type"]

TYPE_LOOKUP = {key: key for key in ASSET_TYPES}
TYPE_LOOKUP.update({label: key for key, label in ASSET_TYPES.items()})
STATUS_LOOKUP = {key: key for key in ASSET_STATUSES}
STATUS_LOOKUP.update({label: key for key, label in ASSET_STATUSES.items()})


def now_text():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def normalise(header):
    return (header or "").strip().lower().replace(" ", "_").replace("-", "_")


def parse_date(text):
    """Accept 2026-03-15, 15/03/2026 or 15-03-2026 and return ISO format."""
    text = text.strip()
    if not text:
        return ""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date '{text}' (use YYYY-MM-DD)")


def read_csv(path, required):
    if not os.path.exists(path):
        raise SystemExit(f"File not found: {path}")
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = {normalise(name): name for name in (reader.fieldnames or [])}
        missing = [column for column in required if column not in headers]
        if missing:
            raise SystemExit(
                f"{path}: missing column(s): {', '.join(missing)}\n"
                f"Columns found: {', '.join(headers) or '(none)'}"
            )
        rows = []
        for line_number, raw in enumerate(reader, start=2):
            row = {key: (raw.get(original) or "").strip() for key, original in headers.items()}
            if any(row.values()):
                rows.append((line_number, row))
    return rows


def import_employees(conn, rows, dry_run):
    created = updated = 0
    errors = []

    for line, row in rows:
        name = row.get("full_name", "")
        department = row.get("department", "")
        email = row.get("email", "").lower() or None
        phone = row.get("phone", "")

        if not name or not department:
            errors.append(f"line {line}: full_name and department are required")
            continue

        existing = None
        if email:
            existing = conn.execute(
                "SELECT id FROM employees WHERE lower(email) = ?", (email,)
            ).fetchone()
        if existing is None and not email:
            existing = conn.execute(
                "SELECT id FROM employees WHERE full_name = ? AND department = ?",
                (name, department),
            ).fetchone()

        if existing:
            if not dry_run:
                conn.execute(
                    "UPDATE employees SET full_name = ?, department = ?, email = ?, phone = ? WHERE id = ?",
                    (name, department, email, phone, existing["id"]),
                )
            updated += 1
        else:
            if not dry_run:
                conn.execute(
                    "INSERT INTO employees (full_name, department, email, phone, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (name, department, email, phone, now_text()),
                )
            created += 1

    if not dry_run:
        conn.commit()
    return {"created": created, "updated": updated, "errors": errors}


def next_asset_tag(conn):
    count = conn.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"]
    while True:
        count += 1
        tag = f"AST-{count:04d}"
        taken = conn.execute("SELECT 1 FROM assets WHERE asset_tag = ?", (tag,)).fetchone()
        if taken is None:
            return tag


def import_assets(conn, rows, dry_run):
    created = updated = 0
    errors = []
    warnings = []

    for line, row in rows:
        name = row.get("name", "")
        type_text = row.get("type", "")
        if not name or not type_text:
            errors.append(f"line {line}: name and type are required")
            continue

        asset_type = TYPE_LOOKUP.get(type_text) or TYPE_LOOKUP.get(type_text.lower())
        if asset_type is None:
            errors.append(
                f"line {line}: unknown type '{type_text}' (use one of: {', '.join(ASSET_TYPES)})"
            )
            continue

        status_text = row.get("status", "") or "in_stock"
        status = STATUS_LOOKUP.get(status_text) or STATUS_LOOKUP.get(status_text.lower())
        if status is None:
            errors.append(
                f"line {line}: unknown status '{status_text}' (use one of: {', '.join(ASSET_STATUSES)})"
            )
            continue

        try:
            purchase_date = parse_date(row.get("purchase_date", ""))
        except ValueError as error:
            errors.append(f"line {line}: {error}")
            continue

        employee_id = None
        employee_email = row.get("employee_email", "").lower()
        if employee_email:
            match = conn.execute(
                "SELECT id FROM employees WHERE lower(email) = ?", (employee_email,)
            ).fetchone()
            if match:
                employee_id = match["id"]
            elif not dry_run:
                # In a dry run the employees file has not been written yet, so this
                # lookup would fail for every row and say nothing useful.
                warnings.append(
                    f"line {line}: no employee with email {employee_email} - asset left unassigned"
                )

        asset_tag = row.get("asset_tag", "").upper()
        existing = None
        if asset_tag:
            existing = conn.execute(
                "SELECT id FROM assets WHERE asset_tag = ?", (asset_tag,)
            ).fetchone()
        else:
            existing = conn.execute(
                "SELECT id FROM assets WHERE name = ? AND serial = ?",
                (name, row.get("serial", "")),
            ).fetchone()

        if existing:
            if not dry_run:
                conn.execute(
                    """
                    UPDATE assets SET name = ?, type = ?, serial = ?, employee_id = ?, location = ?,
                                      status = ?, purchase_date = ?, notes = ?, updated_at = ?
                     WHERE id = ?
                    """,
                    (
                        name, asset_type, row.get("serial", ""), employee_id,
                        row.get("location", ""), status, purchase_date,
                        row.get("notes", ""), now_text(), existing["id"],
                    ),
                )
            updated += 1
        else:
            if not dry_run:
                if not asset_tag:
                    asset_tag = next_asset_tag(conn)
                conn.execute(
                    """
                    INSERT INTO assets (asset_tag, name, type, serial, employee_id, location, status,
                                        purchase_date, notes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_tag, name, asset_type, row.get("serial", ""), employee_id,
                        row.get("location", ""), status, purchase_date, row.get("notes", ""),
                        now_text(), now_text(),
                    ),
                )
            created += 1

    if not dry_run:
        conn.commit()
    return {"created": created, "updated": updated, "errors": errors, "warnings": warnings}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Import employees and assets from CSV.")
    parser.add_argument("--employees", metavar="FILE", help="employees CSV")
    parser.add_argument("--assets", metavar="FILE", help="assets CSV")
    parser.add_argument("--db", default=None, help="database file (default: from config.ini)")
    parser.add_argument("--dry-run", action="store_true", help="check the files without writing")
    args = parser.parse_args(argv)

    if not args.employees and not args.assets:
        parser.error("pass --employees and/or --assets")

    db_path = args.db or settings.load().database
    if not os.path.exists(db_path):
        raise SystemExit(f"No database at {db_path}. Run: python init_db.py")

    conn = db.connect(db_path)
    failed = False

    if args.employees:
        rows = read_csv(args.employees, EMPLOYEE_REQUIRED)
        result = import_employees(conn, rows, args.dry_run)
        print(
            f"Employees from {args.employees}: {result['created']} new, "
            f"{result['updated']} updated, {len(result['errors'])} failed"
        )
        for message in result["errors"]:
            print(f"  ! {message}")
        failed = failed or bool(result["errors"])

    if args.assets:
        rows = read_csv(args.assets, ASSET_REQUIRED)
        result = import_assets(conn, rows, args.dry_run)
        print(
            f"Assets from {args.assets}: {result['created']} new, "
            f"{result['updated']} updated, {len(result['errors'])} failed"
        )
        for message in result["errors"]:
            print(f"  ! {message}")
        for message in result["warnings"]:
            print(f"  ~ {message}")
        failed = failed or bool(result["errors"])

    conn.close()

    if args.dry_run:
        print("Dry run: nothing was written.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
