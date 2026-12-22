"""SQLite access helpers.

The project deliberately avoids an ORM: the schema is small, so plain SQL keeps
the data flow easy to read for anyone opening the repository.
"""

import os
import secrets
import sqlite3

import click
from flask import current_app, g

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    full_name     TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'technician')),
    created_at    TEXT NOT NULL,
    -- The theme this account last chose: 'light' or 'dark'. NULL means the
    -- account never chose one, and the app falls back to light.
    theme         TEXT
);

CREATE TABLE IF NOT EXISTS employees (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name  TEXT NOT NULL,
    department TEXT NOT NULL,
    email      TEXT,
    phone      TEXT,
    created_at TEXT NOT NULL,
    -- Filled by hand or by the import: the staff number the company uses, the
    -- job title and the branch. The number and the email are what a duplicate
    -- is matched on.
    employee_number TEXT,
    job_title  TEXT,
    branch     TEXT
);

CREATE TABLE IF NOT EXISTS assets (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_tag     TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    type          TEXT NOT NULL,
    serial        TEXT,
    employee_id   INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    location      TEXT,
    status        TEXT NOT NULL,
    purchase_date TEXT,
    notes         TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    -- Hardware details reported by the asset agent (deploy/agent). They are
    -- only ever written by the agent: a person's assignment, location, status
    -- and notes are left exactly as they are.
    hostname      TEXT,
    manufacturer  TEXT,
    model         TEXT,
    chassis_type  INTEGER,
    cpu           TEXT,
    ram_gb        REAL,
    disk_gb       REAL,
    os_name       TEXT,
    ip_address    TEXT,
    mac_address   TEXT,
    current_user  TEXT,
    last_report_at TEXT,
    -- The handover: when the device was given to the employee and whether the
    -- receipt was signed. "received" / "not_received" (see HANDOVER_STATES).
    delivered_at  TEXT,
    handover_state TEXT NOT NULL DEFAULT 'not_received'
);

CREATE TABLE IF NOT EXISTS tickets (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ref           TEXT NOT NULL UNIQUE,
    subject       TEXT NOT NULL,
    description   TEXT NOT NULL,
    category      TEXT NOT NULL,
    priority      TEXT NOT NULL,
    status        TEXT NOT NULL,
    requester_id  INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    technician_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    sla_due_at    TEXT NOT NULL,
    resolved_at   TEXT,
    -- What the employee typed on the public request page. It is kept next to
    -- requester_id so a ticket from someone who is not in the employee list
    -- still shows a name, and so a technician can see the two differ.
    reported_name       TEXT,
    reported_department TEXT,
    contact_phone       TEXT,
    device_label        TEXT,
    source              TEXT NOT NULL DEFAULT 'staff'
);

CREATE TABLE IF NOT EXISTS comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id   INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    author_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    author_name TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

-- Small key/value table: it records whether this database holds demo data.
CREATE TABLE IF NOT EXISTS app_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One row per volume the asset agent finds on a machine, so a PC with a second
-- disk or an extra partition shows the whole picture and not just C:.
CREATE TABLE IF NOT EXISTS asset_volumes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id    INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    letter      TEXT NOT NULL,
    label       TEXT,
    filesystem  TEXT,
    size_gb     REAL,
    free_gb     REAL,
    disk_index  INTEGER,
    disk_model  TEXT,
    reported_at TEXT NOT NULL
);

-- One row per physical disk the agent found (Win32_DiskDrive), so the page can
-- show the disk's real capacity above the partitions it is divided into.
CREATE TABLE IF NOT EXISTS asset_disks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id    INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    disk_index  INTEGER,
    model       TEXT,
    interface   TEXT,
    media_type  TEXT,
    size_gb     REAL,
    reported_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tickets_status     ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_tickets_technician ON tickets(technician_id);
CREATE INDEX IF NOT EXISTS idx_assets_employee    ON assets(employee_id);
CREATE INDEX IF NOT EXISTS idx_comments_ticket    ON comments(ticket_id);
CREATE INDEX IF NOT EXISTS idx_asset_volumes_asset ON asset_volumes(asset_id);
CREATE INDEX IF NOT EXISTS idx_asset_disks_asset   ON asset_disks(asset_id);
"""


def connect(path):
    """Open a connection with the settings the app relies on."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# Columns added after the first release. CREATE TABLE IF NOT EXISTS leaves an
# existing table alone, so a database created by an older version is brought up
# to date with ALTER TABLE ADD COLUMN. Every statement here is additive: no row
# is rewritten, dropped or migrated, and running it twice changes nothing.
COLUMN_MIGRATIONS = {
    "tickets": [
        ("reported_name", "TEXT"),
        ("reported_department", "TEXT"),
        ("contact_phone", "TEXT"),
        ("device_label", "TEXT"),
        ("source", "TEXT NOT NULL DEFAULT 'staff'"),
    ],
    "assets": [
        ("hostname", "TEXT"),
        ("manufacturer", "TEXT"),
        ("model", "TEXT"),
        ("chassis_type", "INTEGER"),
        ("cpu", "TEXT"),
        ("ram_gb", "REAL"),
        ("disk_gb", "REAL"),
        ("os_name", "TEXT"),
        ("ip_address", "TEXT"),
        ("mac_address", "TEXT"),
        ("current_user", "TEXT"),
        ("last_report_at", "TEXT"),
        ("delivered_at", "TEXT"),
        ("handover_state", "TEXT NOT NULL DEFAULT 'not_received'"),
    ],
    "asset_disks": [
        ("media_type", "TEXT"),
    ],
    "asset_movements": [
        # Set when an admin undid the return that wrote the line. The line
        # stays in the log (history is never rewritten); this only says it no
        # longer describes where the device is.
        ("reversed_at", "TEXT"),
    ],
    "users": [
        ("job_title", "TEXT"),
        ("phone", "TEXT"),
        ("photo", "TEXT"),
        ("is_active", "INTEGER NOT NULL DEFAULT 1"),
        # Nullable on purpose: an existing account has no preference yet, and
        # ADD COLUMN with a constant default would be a rewrite of every row.
        ("theme", "TEXT"),
    ],
    "employees": [
        ("employee_number", "TEXT"),
        ("job_title", "TEXT"),
        ("branch", "TEXT"),
    ],
}


# Tables added after the first release. Same rule as the columns: create them
# if they are missing, never touch what is already there.
TABLE_MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS asset_volumes (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id    INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
        letter      TEXT NOT NULL,
        label       TEXT,
        filesystem  TEXT,
        size_gb     REAL,
        free_gb     REAL,
        disk_index  INTEGER,
        disk_model  TEXT,
        reported_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_asset_volumes_asset ON asset_volumes(asset_id)",
    """
    CREATE TABLE IF NOT EXISTS asset_disks (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id    INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
        disk_index  INTEGER,
        model       TEXT,
        interface   TEXT,
        media_type  TEXT,
        size_gb     REAL,
        reported_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_asset_disks_asset ON asset_disks(asset_id)",
    """
    CREATE TABLE IF NOT EXISTS asset_maintenance (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id     INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
        performed_at TEXT NOT NULL,
        kind         TEXT NOT NULL,
        description  TEXT NOT NULL,
        part         TEXT,
        cost         REAL,
        performed_by TEXT,
        ticket_id    INTEGER REFERENCES tickets(id) ON DELETE SET NULL,
        created_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_asset_maintenance_asset ON asset_maintenance(asset_id)",
    """
    CREATE TABLE IF NOT EXISTS asset_movements (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id       INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
        moved_at       TEXT NOT NULL,
        from_label     TEXT NOT NULL,
        to_label       TEXT NOT NULL,
        to_branch      TEXT,
        to_employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
        reason         TEXT NOT NULL,
        note           TEXT,
        created_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
        created_at     TEXT NOT NULL,
        updated_at     TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_asset_movements_asset ON asset_movements(asset_id)",
    """
    CREATE TABLE IF NOT EXISTS asset_returns (
        id                     INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id               INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
        returned_at            TEXT NOT NULL,
        returned_by            TEXT NOT NULL,
        returned_by_employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
        location               TEXT NOT NULL,
        condition              TEXT NOT NULL DEFAULT 'good',
        note                   TEXT,
        prev_status            TEXT,
        prev_location          TEXT,
        prev_employee_id       INTEGER REFERENCES employees(id) ON DELETE SET NULL,
        prev_delivered_at      TEXT,
        prev_handover_state    TEXT,
        movement_id            INTEGER REFERENCES asset_movements(id) ON DELETE SET NULL,
        created_by             INTEGER REFERENCES users(id) ON DELETE SET NULL,
        created_at             TEXT NOT NULL,
        undone_at              TEXT,
        undone_by              INTEGER REFERENCES users(id) ON DELETE SET NULL,
        undone_by_name         TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_asset_returns_asset ON asset_returns(asset_id)",
    """
    CREATE TABLE IF NOT EXISTS activity_log (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        at          TEXT NOT NULL,
        user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
        user_name   TEXT NOT NULL,
        action      TEXT NOT NULL,
        record_type TEXT NOT NULL,
        record_id   INTEGER,
        record_label TEXT NOT NULL,
        fields      TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_activity_at ON activity_log(at)",
    "CREATE INDEX IF NOT EXISTS idx_activity_user ON activity_log(user_name)",
    "CREATE INDEX IF NOT EXISTS idx_activity_type ON activity_log(record_type)",
)


def migrate(path):
    """Add the columns and tables this version needs to a database that exists."""
    if not os.path.exists(path):
        return []
    conn = connect(path)
    added = []
    try:
        for statement in TABLE_MIGRATIONS:
            before = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master")}
            conn.execute(statement)
            after = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master")}
            added += sorted(after - before)
        for table, columns in COLUMN_MIGRATIONS.items():
            present = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            if not present:
                # The table is missing entirely; init_db creates it in full.
                continue
            for name, declaration in columns:
                if name in present:
                    continue
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")
                added.append(f"{table}.{name}")
        conn.commit()
    finally:
        conn.close()
    return added


def init_db(path):
    """Create every table and index. Safe to run on an existing database."""
    conn = connect(path)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()
    # A database created by an older version has the tables but not the newest
    # columns; bring it up to date without touching its rows.
    migrate(path)


# The shared token the asset agent posts with. It lives in app_meta, so it is
# part of the database the deployment already backs up, and rotating it is one
# row change rather than a config file edit on the server.
TOKEN_KEY = "agent_token"


def _meta_table(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )


def agent_token(conn):
    """Return the asset token, creating it the first time it is needed."""
    _meta_table(conn)
    row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (TOKEN_KEY,)).fetchone()
    if row is not None and (row["value"] or "").strip():
        return row["value"].strip()
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (TOKEN_KEY, token)
    )
    conn.commit()
    return token


def rotate_agent_token(conn):
    """Replace the asset token; every PC needs the new one afterwards."""
    token = secrets.token_urlsafe(32)
    _meta_table(conn)
    conn.execute(
        "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (TOKEN_KEY, token)
    )
    conn.commit()
    return token


def ensure_agent_token(path):
    """Create the token at start-up, so `--show` always has one to print."""
    if not os.path.exists(path):
        return None
    conn = connect(path)
    try:
        return agent_token(conn)
    finally:
        conn.close()


def get_db():
    """Return the request-scoped connection, opening it on first use."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@click.command("init-db")
def init_db_command():
    """`flask --app app init-db` creates an empty schema."""
    init_db(current_app.config["DATABASE"])
    click.echo("Initialised the database schema.")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
