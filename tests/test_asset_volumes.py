"""Tests for the per-volume disk data (every fixed volume, not just C:).

The asset agent reports each fixed volume with its size, its free space and the
physical disk it sits on, so a PC with a second disk shows the whole machine.
Devices that have not re-run the newer script must keep working and keep
showing what they already have.
"""

import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app, fmt_size  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    db_path = str(tmp_path / "test.db")
    seed.seed(db_path, force=True)
    application = create_app()
    application.config.update(TESTING=True, DATABASE=db_path, SECRET_KEY="test")
    db_module.init_db(db_path)  # the app is pointed at this file only now
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def admin(client):
    client.post("/login", data={"username": "admin", "password": "admin123"})
    return client


@pytest.fixture()
def token(app):
    conn = db_module.connect(app.config["DATABASE"])
    try:
        return db_module.agent_token(conn)
    finally:
        conn.close()


VOLUMES = [
    {
        "letter": "C:",
        "label": "Windows",
        "filesystem": "NTFS",
        "size_gb": 476.0,
        "free_gb": 200.0,
        "disk_index": 0,
        "disk_model": "Samsung SSD 870 EVO 500GB",
    },
    {
        "letter": "D:",
        "label": "Data",
        "filesystem": "NTFS",
        "size_gb": 931.5,
        "free_gb": 465.7,
        "disk_index": 1,
        "disk_model": "Seagate ST1000DM010",
    },
]


def report(client, token, **overrides):
    payload = {
        "hostname": "PC-VOL-01",
        "serial": "TST-VOL-1",
        "chassis_type": 10,
        "ram_gb": 16.0,
        "disk_gb": 476.0,
        "volumes": VOLUMES,
    }
    payload.update(overrides)
    return client.post("/api/asset/report", json=payload, headers={"X-Asset-Token": token})


def asset_id(app, hostname="PC-VOL-01"):
    conn = db_module.connect(app.config["DATABASE"])
    row = conn.execute("SELECT id FROM assets WHERE hostname = ?", (hostname,)).fetchone()
    conn.close()
    return row["id"]


def volumes(app, hostname="PC-VOL-01"):
    conn = db_module.connect(app.config["DATABASE"])
    rows = conn.execute(
        "SELECT * FROM asset_volumes WHERE asset_id = ? ORDER BY letter", (asset_id(app, hostname),)
    ).fetchall()
    conn.close()
    return rows


# ------------------------------------------------------------------ storage
def test_every_volume_is_stored(client, app, token):
    assert report(client, token).status_code == 200
    rows = volumes(app)
    assert [row["letter"] for row in rows] == ["C:", "D:"]
    assert rows[0]["label"] == "Windows"
    assert rows[0]["filesystem"] == "NTFS"
    assert rows[0]["size_gb"] == 476
    assert rows[0]["free_gb"] == 200
    assert rows[0]["disk_index"] == 0
    assert rows[0]["disk_model"] == "Samsung SSD 870 EVO 500GB"
    assert rows[1]["disk_index"] == 1
    assert rows[1]["disk_model"] == "Seagate ST1000DM010"


def test_a_second_report_replaces_the_list(client, app, token):
    report(client, token)
    report(client, token, volumes=[VOLUMES[0]])
    rows = volumes(app)
    assert [row["letter"] for row in rows] == ["C:"]

    # a disk that was pulled out must not linger on the page
    report(client, token, volumes=[VOLUMES[1], VOLUMES[0]])
    rows = volumes(app)
    assert [row["letter"] for row in rows] == ["C:", "D:"]
    assert len(rows) == 2


def test_an_old_client_without_volumes_keeps_what_is_stored(client, app, token):
    report(client, token)
    payload = {"hostname": "PC-VOL-01", "serial": "TST-VOL-1", "ram_gb": 32.0}
    client.post("/api/asset/report", json=payload, headers={"X-Asset-Token": token})

    rows = volumes(app)
    assert len(rows) == 2  # untouched
    conn = db_module.connect(app.config["DATABASE"])
    ram = conn.execute("SELECT ram_gb FROM assets WHERE id = ?", (asset_id(app),)).fetchone()["ram_gb"]
    conn.close()
    assert ram == 32  # the rest of the report still landed


def test_entries_without_a_letter_are_ignored(client, app, token):
    report(
        client,
        token,
        volumes=[
            {"letter": "", "size_gb": 100},
            {"label": "no letter", "size_gb": 100},
            {"letter": "E:", "size_gb": 50.0},
        ],
    )
    rows = volumes(app)
    assert [row["letter"] for row in rows] == ["E:"]


def test_the_volume_list_is_capped(client, app, token):
    many = [{"letter": f"V{i}:", "size_gb": 1.0} for i in range(40)]
    report(client, token, volumes=many)
    assert len(volumes(app)) == 16


def test_deleting_the_device_deletes_its_volumes(admin, app, token):
    report(admin, token)
    target = asset_id(app)
    assert len(volumes(app)) == 2

    admin.post(f"/assets/{target}/delete")

    conn = db_module.connect(app.config["DATABASE"])
    left = conn.execute(
        "SELECT COUNT(*) AS n FROM asset_volumes WHERE asset_id = ?", (target,)
    ).fetchone()["n"]
    conn.close()
    assert left == 0


# --------------------------------------------------------------------- page
def test_the_device_page_shows_every_volume_and_the_totals(admin, app, token):
    report(admin, token)
    page = admin.get(f"/assets/{asset_id(app)}").get_data(as_text=True)

    assert "الهاردات" in page
    assert "C:" in page and "D:" in page
    assert "Windows" in page and "Data" in page
    assert "NTFS" in page
    assert "476 GB" in page
    assert "932 GB" in page  # 931.5 rounds to 932
    assert "200 GB" in page
    assert "Samsung SSD 870 EVO 500GB" in page
    assert "Seagate ST1000DM010" in page
    # the volumes are grouped under the physical disk they sit on
    assert "هارد 1" in page and "هارد 2" in page
    assert "سعة الهارد مش مبعوتة" in page
    # totals across the machine: 476 + 931.5 = 1407.5 GB
    assert "1.41 TB" in page
    assert "666 GB" in page  # 200 + 465.7


def test_a_device_without_volumes_still_shows_its_old_size(admin, app, token):
    client = admin
    client.post(
        "/api/asset/report",
        json={"hostname": "PC-OLD-01", "serial": "TST-OLD-1", "disk_gb": 240.0},
        headers={"X-Asset-Token": token},
    )
    page = admin.get(f"/assets/{asset_id(app, 'PC-OLD-01')}").get_data(as_text=True)
    assert "240 GB" in page
    assert "لسه مبعوتش تفاصيل الهاردات" in page


def test_the_receipt_shows_the_total_of_all_disks(admin, app, token):
    report(admin, token)
    target = asset_id(app)
    conn = db_module.connect(app.config["DATABASE"])
    employee = conn.execute("SELECT id FROM employees ORDER BY id LIMIT 1").fetchone()["id"]
    conn.close()
    admin.post(
        f"/assets/{target}/assign",
        data={"employee_id": str(employee), "delivered_at": "2026-12-20", "handover_state": "received"},
    )
    page = admin.get(f"/assets/{target}/receipt").get_data(as_text=True)
    assert "1.41 TB" in page


# ------------------------------------------------------------------- sizes
@pytest.mark.parametrize(
    "gb,expected",
    [
        (476.0, "476 GB"),
        (931.5, "932 GB"),
        (240.0, "240 GB"),
        (16.0, "16 GB"),
        (1.5, "1.5 GB"),
        (1000.0, "1 TB"),
        (1407.5, "1.41 TB"),
        (4000.0, "4 TB"),
        (None, "—"),
        ("not a number", "—"),
    ],
)
def test_sizes_are_shown_in_gb_or_tb(gb, expected):
    assert fmt_size(gb) == expected


# --------------------------------------------------------------- migration
def test_the_volumes_table_is_created_on_an_old_database(tmp_path):
    old = tmp_path / "old.db"
    conn = sqlite3.connect(str(old))
    conn.executescript(
        """
        CREATE TABLE assets (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_tag     TEXT NOT NULL UNIQUE,
            name          TEXT NOT NULL,
            type          TEXT NOT NULL,
            serial        TEXT,
            employee_id   INTEGER,
            location      TEXT,
            status        TEXT NOT NULL,
            purchase_date TEXT,
            notes         TEXT,
            created_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL
        );
        INSERT INTO assets (asset_tag, name, type, serial, status, created_at, updated_at)
        VALUES ('AST-0001', 'Old PC', 'desktop', 'OLD-SN', 'in_use',
                '2026-11-01 10:00:00', '2026-11-01 10:00:00');
        """
    )
    conn.commit()
    conn.close()

    added = db_module.migrate(str(old))
    assert "asset_volumes" in added

    conn = db_module.connect(str(old))
    row = conn.execute("SELECT name FROM assets WHERE asset_tag = 'AST-0001'").fetchone()
    assert row["name"] == "Old PC"
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "asset_volumes" in tables
    conn.close()

    # running it again changes nothing
    assert db_module.migrate(str(old)) == []
