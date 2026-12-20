#!/usr/bin/env python3
"""Import a GLPI export (Users, Computers, Printers, Network devices, Tickets).

    python import_glpi.py --users glpi_users.csv
    python import_glpi.py --computers glpi_computers.csv --printers glpi_printers.csv
    python import_glpi.py --network glpi_network.csv --locations glpi_locations.csv
    python import_glpi.py --tickets glpi_tickets.csv

GLPI exports ids, not names: `locations_id = 3`, `users_id = 12`, `states_id = 1`.
Pass the matching GLPI exports as lookups and the ids are translated:

    --locations FILE   id,name        (GLPI: Setup > Dropdowns > Locations)
    --states FILE      id,name        (Setup > Dropdowns > States)
    --user-map FILE    id,email       (a Users export: id + email/login/realname)
    --groups FILE      id,name        (Setup > Dropdowns > Groups)
    --type-map FILE    id,name        (Computer/Printer/Network types)

Columns are matched by name, case-insensitively, so a renamed header can be
fixed either in the CSV or by passing the lookup that matches it. The importer
accepts the column names GLPI actually produces (name, serial, otherserial,
users_id, contact, locations_id, states_id, manufacturers_id, comment, buy_date,
itemtype, ...) and also the plain names used in samples/.

Everything is matched so a second run updates instead of duplicating: employees
on email (or full name), assets on otherserial (the inventory number / asset
tag), then serial, then name + type. Tickets are matched on subject + creation
date. Old tickets are imported as closed history.
"""

import argparse
import csv
import html
import os
import re
import sys
from datetime import datetime, timedelta

import db
import settings
from app import ASSET_STATUSES, ASSET_TYPES, PRIORITIES, SLA_HOURS

DEFAULT_DEPARTMENT = "غير محدد"

# GLPI state names (English, French, Arabic) -> our status keys.
STATE_KEYWORDS = (
    ("retired", ("retired", "hors service", "out of service", "rebut", "scrapped", "مستبعد", "خارج الخدمة")),
    ("repair", ("repair", "réparation", "reparation", "maintenance", "broken", "صيانة", "إصلاح", "تحت الصيانة")),
    ("in_stock", ("stock", "new", "neuf", "in stock", "spare", "مخزن", "جديد", "في المخزن")),
    ("in_use", ("in use", "in_service", "deployed", "installed", "attributed", "attribué", "مستعمل", "قيد الاستخدام")),
)

# Item type names -> our type keys.
TYPE_KEYWORDS = (
    ("laptop", ("laptop", "notebook", "portable", "لابتوب", "محمول")),
    ("printer", ("printer", "imprimante", "multifunction", "طابعة")),
    ("network", ("switch", "router", "firewall", "access point", "network", "سويتش", "راوتر", "جدار ناري", "شبكة")),
    ("monitor", ("monitor", "screen", "écran", "ecran", "شاشة")),
    ("phone", ("phone", "telephone", "téléphone", "ip phone", "هاتف")),
    ("ups", ("ups", "onduleur", "مزود طاقة")),
    ("desktop", ("desktop", "workstation", "tower", "كمبيوتر", "مكتبي")),
)

ITEMTYPE_TO_KIND = {
    "computer": "laptop",
    "printer": "printer",
    "networkequipment": "network",
    "monitor": "monitor",
    "phone": "phone",
    "peripheral": "ups",
}


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def normalise(header):
    return (header or "").strip().lower().replace(" ", "_").replace("-", "_")


def pick(row, *names, default=""):
    """First non-empty value among the given column names."""
    for name in names:
        value = row.get(name)
        if value:
            return value.strip()
    return default


def clean_text(value):
    """GLPI content columns are HTML."""
    text = re.sub(r"<br\s*/?>", "\n", value or "", flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


def parse_date(value):
    """GLPI dates look like '2024-03-12 09:15:00'; also accept plain dates."""
    value = (value or "").strip()
    if not value or value.startswith("0000-00-00"):
        return ""
    for text in (value, value[:19], value[:10]):
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(text, fmt).replace(microsecond=0).isoformat(sep=" ")
            except ValueError:
                continue
    return ""


def check_columns(path, expected, minimum, what):
    """Refuse a file that does not look like the export it is passed as.

    Without this, exporting the wrong thing (a dropdown export, for example)
    would quietly create junk employees or assets.
    """
    with open(path, newline="", encoding="utf-8-sig") as handle:
        header = next(csv.reader(handle), [])
    present = {normalise(name) for name in header}
    if len(present & set(expected)) < minimum:
        raise SystemExit(
            f"{path} does not look like a GLPI {what} export.\n"
            f"  expected at least {minimum} of: {', '.join(sorted(expected))}\n"
            f"  found: {', '.join(sorted(present)) or '(no header row)'}\n"
            "  Fix: export again from GLPI with those columns, or rename the headers in the CSV."
        )


def read_csv(path):
    if not os.path.exists(path):
        raise SystemExit(f"File not found: {path}")
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = {normalise(name): name for name in (reader.fieldnames or [])}
        rows = []
        for line_number, raw in enumerate(reader, start=2):
            row = {key: (raw.get(original) or "").strip() for key, original in headers.items()}
            if any(row.values()):
                rows.append((line_number, row))
    return rows


def load_lookup(path):
    """Read a GLPI dropdown export (id + name) into {id: name}."""
    rows = read_csv(path)
    lookup = {}
    for _line, row in rows:
        identifier = pick(row, "id", "id_", "value")
        label = pick(row, "name", "completename", "label", "email", "login", "realname")
        if not identifier:
            # No id column: use the first two columns as id + name.
            values = [value for value in row.values() if value]
            if len(values) >= 2:
                identifier, label = values[0], values[1]
        if identifier:
            lookup[str(identifier)] = label
    return lookup


def load_user_lookup(path):
    """Users export -> {id: (email, full name)} so users_id can be resolved."""
    rows = read_csv(path)
    lookup = {}
    for _line, row in rows:
        identifier = pick(row, "id")
        email = pick(row, "email", "user_email", "mail").lower()
        firstname = pick(row, "firstname", "first_name")
        realname = pick(row, "realname", "lastname", "last_name", "surname")
        full_name = " ".join(part for part in (firstname, realname) if part) or pick(row, "name", "login")
        if identifier:
            lookup[str(identifier)] = (email, full_name)
    return lookup


def keyword_lookup(value, table, fallback):
    text = (value or "").lower()
    for key, words in table:
        for word in words:
            if word in text:
                return key
    return fallback


def now_text():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


# --------------------------------------------------------------------------- #
# Importers
# --------------------------------------------------------------------------- #
def import_users(conn, rows, groups, default_department, dry_run):
    created = updated = 0
    errors = []

    for line, row in rows:
        firstname = pick(row, "firstname", "first_name")
        realname = pick(row, "realname", "lastname", "last_name", "surname")
        login = pick(row, "name", "login", "user_name", "username")
        full_name = " ".join(part for part in (firstname, realname) if part) or pick(row, "full_name", "display_name") or login
        email = pick(row, "email", "user_email", "mail").lower() or None
        phone = pick(row, "phone", "mobile", "phone2", "tel")

        department = pick(row, "department", "completename")
        if not department:
            group_id = pick(row, "groups_id", "usercategories_id", "groups_id_default")
            department = groups.get(group_id, "") if group_id else ""
        department = department or default_department

        # GLPI marks disabled accounts with is_active = 0; skip them.
        if pick(row, "is_active") == "0":
            continue

        if not full_name:
            errors.append(f"line {line}: no name, login or realname - row skipped")
            continue

        existing = None
        if email:
            existing = conn.execute("SELECT id FROM employees WHERE lower(email) = ?", (email,)).fetchone()
        if existing is None:
            existing = conn.execute(
                "SELECT id FROM employees WHERE full_name = ?", (full_name,)
            ).fetchone()

        if existing:
            if not dry_run:
                conn.execute(
                    "UPDATE employees SET full_name = ?, department = ?, email = ?, phone = ? WHERE id = ?",
                    (full_name, department, email, phone, existing["id"]),
                )
            updated += 1
        else:
            if not dry_run:
                conn.execute(
                    "INSERT INTO employees (full_name, department, email, phone, created_at) VALUES (?, ?, ?, ?, ?)",
                    (full_name, department, email, phone, now_text()),
                )
            created += 1

    if not dry_run:
        conn.commit()
    return {"created": created, "updated": updated, "errors": errors}


def resolve_employee(conn, row, users, warnings, line, warn=True):
    """Find the employee an item belongs to: users_id -> email, or the contact text."""
    users_id = pick(row, "users_id", "user_id", "users_id_tech")
    email, name = users.get(users_id, ("", "")) if users_id else ("", "")

    if not email:
        contact = pick(row, "contact", "contact_num", "user_name")
        if contact and "@" in contact:
            email = contact.lower()
        elif contact:
            name = contact

    if email:
        found = conn.execute("SELECT id FROM employees WHERE lower(email) = ?", (email,)).fetchone()
        if found:
            return found["id"]
    if name:
        found = conn.execute("SELECT id FROM employees WHERE full_name = ?", (name,)).fetchone()
        if found:
            return found["id"]
    if warn and (users_id or name):
        warnings.append(f"line {line}: no matching employee for '{name or users_id}' - asset left unassigned")
    return None


def import_assets(conn, rows, default_type, users, locations, states, types, dry_run, warn=True):
    created = updated = 0
    errors = []
    warnings = []

    for line, row in rows:
        name = pick(row, "name", "item_name")
        if not name:
            errors.append(f"line {line}: no item name - row skipped")
            continue

        item_type = pick(row, "itemtype", "item_type").lower()
        kind = ITEMTYPE_TO_KIND.get(item_type, default_type)

        type_id = pick(row, "computertypes_id", "printertypes_id", "networkequipmenttypes_id",
                       "monitortypes_id", "phonetypes_id")
        type_name = types.get(type_id, "") if type_id else ""
        if not type_name and type_id and not type_id.isdigit():
            type_name = type_id  # the export already carries the type name
        asset_type = keyword_lookup(type_name, TYPE_KEYWORDS, None) or keyword_lookup(name, TYPE_KEYWORDS, None)
        if asset_type is None:
            asset_type = kind if kind in ASSET_TYPES else "desktop"

        state_id = pick(row, "states_id", "state")
        state_name = states.get(state_id, "") if state_id else ""
        if not state_name and state_id and not state_id.isdigit():
            state_name = state_id  # the export already carries the state name
        employee_id = resolve_employee(conn, row, users, warnings, line, warn=warn)

        status = keyword_lookup(state_name, STATE_KEYWORDS, None)
        if status is None:
            status = "in_use" if employee_id else "in_stock"

        location_id = pick(row, "locations_id", "location")
        location = locations.get(location_id, "") if location_id else ""
        if not location and location_id and not location_id.isdigit():
            location = location_id

        serial = pick(row, "serial")
        asset_tag = pick(row, "otherserial", "inventory_number", "asset_tag").upper()

        manufacturer = pick(row, "manufacturers_id", "manufacturer")
        comment = clean_text(pick(row, "comment", "notes"))
        note_parts = [comment] if comment else []
        if manufacturer:
            note_parts.append(f"Manufacturer: {manufacturer}")
        glpi_id = pick(row, "id")
        if glpi_id:
            note_parts.append(f"GLPI id: {glpi_id}")
        notes = " | ".join(note_parts)

        existing = None
        if asset_tag:
            existing = conn.execute("SELECT id FROM assets WHERE asset_tag = ?", (asset_tag,)).fetchone()
        if existing is None and serial:
            existing = conn.execute("SELECT id FROM assets WHERE serial = ?", (serial,)).fetchone()
        if existing is None:
            existing = conn.execute(
                "SELECT id FROM assets WHERE name = ? AND type = ?", (name, asset_type)
            ).fetchone()

        if existing:
            if not dry_run:
                conn.execute(
                    """
                    UPDATE assets SET name = ?, type = ?, serial = ?, employee_id = ?, location = ?,
                                      status = ?, notes = ?, updated_at = ?
                     WHERE id = ?
                    """,
                    (name, asset_type, serial, employee_id, location, status, notes, now_text(), existing["id"]),
                )
            updated += 1
        else:
            if not dry_run:
                if not asset_tag:
                    asset_tag = _next_asset_tag(conn)
                conn.execute(
                    """
                    INSERT INTO assets (asset_tag, name, type, serial, employee_id, location, status,
                                        purchase_date, notes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_tag, name, asset_type, serial, employee_id, location, status,
                        parse_date(pick(row, "buy_date", "purchase_date", "date_achat"))[:10],
                        notes, now_text(), now_text(),
                    ),
                )
            created += 1

    if not dry_run:
        conn.commit()
    return {"created": created, "updated": updated, "errors": errors, "warnings": warnings}


def _next_asset_tag(conn):
    count = conn.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"]
    while True:
        count += 1
        tag = f"AST-{count:04d}"
        if conn.execute("SELECT 1 FROM assets WHERE asset_tag = ?", (tag,)).fetchone() is None:
            return tag


def import_tickets(conn, rows, users, default_priority, dry_run):
    """Old GLPI tickets are imported as closed history: they keep their subject,
    text, dates and requester, and they do not show up in the open queue."""
    created = skipped = 0
    errors = []

    for line, row in rows:
        subject = pick(row, "name", "title", "subject")
        if not subject:
            errors.append(f"line {line}: no subject - row skipped")
            continue

        description = clean_text(pick(row, "content", "description", "text")) or "(imported from GLPI)"
        created_at = parse_date(pick(row, "date", "date_creation", "created_at")) or now_text()
        resolved_at = (
            parse_date(pick(row, "closedate", "solvedate", "date_mod", "date"))
            or created_at
        )
        if resolved_at < created_at:
            resolved_at = created_at

        users_id = pick(row, "users_id_recipient", "users_id", "recipient")
        email, name = users.get(users_id, ("", "")) if users_id else ("", "")
        requester_id = None
        if email:
            found = conn.execute("SELECT id FROM employees WHERE lower(email) = ?", (email,)).fetchone()
            requester_id = found["id"] if found else None
        if requester_id is None and name:
            found = conn.execute("SELECT id FROM employees WHERE full_name = ?", (name,)).fetchone()
            requester_id = found["id"] if found else None

        existing = conn.execute(
            "SELECT id FROM tickets WHERE subject = ? AND created_at = ?", (subject, created_at)
        ).fetchone()
        if existing:
            skipped += 1
            continue

        priority = default_priority
        sla_due = (datetime.fromisoformat(created_at) + timedelta(hours=SLA_HOURS[priority])).isoformat(sep=" ")

        if not dry_run:
            cursor = conn.execute(
                """
                INSERT INTO tickets (ref, subject, description, category, priority, status,
                                     requester_id, technician_id, created_at, updated_at, sla_due_at, resolved_at)
                VALUES (?, ?, ?, 'other', ?, 'closed', ?, NULL, ?, ?, ?, ?)
                """,
                (
                    "pending", subject, description, priority, requester_id,
                    created_at, resolved_at, sla_due, resolved_at,
                ),
            )
            conn.execute(
                "UPDATE tickets SET ref = ? WHERE id = ?",
                (f"HD-{1000 + cursor.lastrowid}", cursor.lastrowid),
            )
        created += 1

    if not dry_run:
        conn.commit()
    return {"created": created, "skipped": skipped, "errors": errors}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    parser = argparse.ArgumentParser(description="Import a GLPI CSV export.")
    parser.add_argument("--users", metavar="FILE", help="GLPI Users export -> employees")
    parser.add_argument("--computers", metavar="FILE", help="GLPI Computers export -> assets")
    parser.add_argument("--printers", metavar="FILE", help="GLPI Printers export -> assets")
    parser.add_argument("--network", metavar="FILE", help="GLPI Network devices export -> assets")
    parser.add_argument("--tickets", metavar="FILE", help="GLPI Tickets export -> closed history")
    parser.add_argument("--locations", metavar="FILE", help="id,name lookup for locations_id")
    parser.add_argument("--states", metavar="FILE", help="id,name lookup for states_id")
    parser.add_argument("--user-map", metavar="FILE", help="Users export used to resolve users_id")
    parser.add_argument("--groups", metavar="FILE", help="id,name lookup for groups_id (department)")
    parser.add_argument("--type-map", metavar="FILE", help="id,name lookup for item types")
    parser.add_argument("--default-department", default=DEFAULT_DEPARTMENT,
                        help=f"department for users with no group (default: {DEFAULT_DEPARTMENT})")
    parser.add_argument("--default-type", default="desktop", choices=sorted(ASSET_TYPES),
                        help="type used when an item has no recognisable type")
    parser.add_argument("--ticket-priority", default="low", choices=sorted(PRIORITIES),
                        help="priority for imported historical tickets (default: low)")
    parser.add_argument("--db", default=None, help="database file (default: from config.ini)")
    parser.add_argument("--dry-run", action="store_true", help="check the files without writing")
    args = parser.parse_args(argv)

    if not any((args.users, args.computers, args.printers, args.network, args.tickets)):
        parser.error("pass at least one of --users, --computers, --printers, --network, --tickets")

    db_path = args.db or settings.load().database
    if not os.path.exists(db_path):
        raise SystemExit(f"No database at {db_path}. Run: python init_db.py")

    USER_COLUMNS = {"name", "login", "username", "firstname", "realname", "lastname",
                    "email", "user_email", "mail", "phone", "mobile", "groups_id", "is_active"}
    ASSET_COLUMNS = {"name", "item_name", "serial", "otherserial", "users_id", "contact",
                     "locations_id", "states_id", "itemtype", "manufacturers_id", "comment", "buy_date"}
    TICKET_COLUMNS = {"name", "title", "subject", "content", "description", "date",
                      "date_creation", "closedate", "solvedate", "users_id_recipient"}

    if args.users:
        check_columns(args.users, USER_COLUMNS, 2, "Users")
    for path in (args.computers, args.printers, args.network):
        if path:
            check_columns(path, ASSET_COLUMNS, 3, "asset")
    if args.tickets:
        check_columns(args.tickets, TICKET_COLUMNS, 2, "Tickets")

    conn = db.connect(db_path)
    users = load_user_lookup(args.user_map) if args.user_map else {}
    locations = load_lookup(args.locations) if args.locations else {}
    states = load_lookup(args.states) if args.states else {}
    groups = load_lookup(args.groups) if args.groups else {}
    types = load_lookup(args.type_map) if args.type_map else {}

    failed = False

    if args.users:
        result = import_users(conn, read_csv(args.users), groups, args.default_department, args.dry_run)
        print(f"Users: {result['created']} new, {result['updated']} updated, {len(result['errors'])} failed")
        for message in result["errors"]:
            print(f"  ! {message}")
        failed = failed or bool(result["errors"])
        if not args.user_map:
            print("  tip: pass the same export as --user-map so item users_id values resolve to these people")

    for kind, path in (("computers", args.computers), ("printers", args.printers), ("network", args.network)):
        if not path:
            continue
        default_type = {"computers": args.default_type, "printers": "printer", "network": "network"}[kind]
        result = import_assets(
            conn, read_csv(path), default_type, users, locations, states, types,
            args.dry_run, warn=not args.dry_run,
        )
        print(f"{kind.title()}: {result['created']} new, {result['updated']} updated, {len(result['errors'])} failed")
        for message in result["errors"]:
            print(f"  ! {message}")
        for message in result["warnings"]:
            print(f"  ~ {message}")
        failed = failed or bool(result["errors"])

    if args.tickets:
        result = import_tickets(conn, read_csv(args.tickets), users, args.ticket_priority, args.dry_run)
        print(
            f"Tickets: {result['created']} imported as closed history, "
            f"{result['skipped']} already there, {len(result['errors'])} failed"
        )
        for message in result["errors"]:
            print(f"  ! {message}")
        failed = failed or bool(result["errors"])

    conn.close()

    if args.dry_run:
        print("Dry run: nothing was written.")
    else:
        print("Done. Open the app and check a few employees and assets before going further.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
