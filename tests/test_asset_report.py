"""Tests for the asset agent endpoint (/api/asset/report).

Every Windows PC runs one .bat (deploy/agent/IT-Asset-Report.bat) that posts its
hardware details here with a shared token instead of a login, so the endpoint is
reachable from the office network with nobody signed in. What it must never do
is disturb what a person set by hand, or create the same PC twice.
"""

import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app, asset_type_from_chassis, free_asset_tag  # noqa: E402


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
def token(app):
    conn = db_module.connect(app.config["DATABASE"])
    try:
        return db_module.agent_token(conn)
    finally:
        conn.close()


def payload(**overrides):
    """What the .bat sends for an ordinary Dell laptop."""
    data = {
        "hostname": "PC-IT-12",
        "serial": "SN-4821-XZ",
        "manufacturer": "Dell Inc.",
        "model": "Latitude 5540",
        "chassis_type": 10,
        "cpu": "Intel(R) Core(TM) i5-1335U",
        "ram_gb": 16.0,
        "disk_gb": 476.0,
        "os_name": "Microsoft Windows 11 Pro 10.0.22631",
        "ip_address": "192.168.1.57",
        "mac_address": "A4:BB:6D:11:22:33",
        "current_user": "CORP\\ahmed",
    }
    data.update(overrides)
    return data


def report(client, token_value, **overrides):
    return client.post(
        "/api/asset/report",
        json=payload(**overrides),
        headers={"X-Asset-Token": token_value},
    )


def assets(app):
    conn = db_module.connect(app.config["DATABASE"])
    rows = conn.execute("SELECT * FROM assets ORDER BY id").fetchall()
    conn.close()
    return rows


def asset_by_hostname(app, hostname):
    rows = [row for row in assets(app) if (row["hostname"] or "") == hostname]
    assert len(rows) == 1, f"expected one asset for {hostname}, found {len(rows)}"
    return rows[0]


def add_asset(app, **fields):
    """A row the way a person adds it by hand on the asset form."""
    conn = db_module.connect(app.config["DATABASE"])
    values = {
        "asset_tag": "AST-9001",
        "name": "Dell Latitude 5540",
        "type": "laptop",
        "serial": "SN-4821-XZ",
        "employee_id": None,
        "location": None,
        "status": "in_stock",
        "purchase_date": None,
        "notes": None,
        "created_at": "2026-12-01 09:00:00",
        "updated_at": "2026-12-01 09:00:00",
    }
    values.update(fields)
    placeholders = ",".join("?" for _ in values)
    cur = conn.execute(
        f"INSERT INTO assets ({','.join(values)}) VALUES ({placeholders})",
        list(values.values()),
    )
    conn.commit()
    asset_id = cur.lastrowid
    conn.close()
    return asset_id


# ------------------------------------------------------------------ the token
def test_a_report_without_a_token_is_refused(client, app):
    before = len(assets(app))
    response = client.post("/api/asset/report", json=payload())
    assert response.status_code == 401
    assert response.get_json()["error"] == "bad_token"
    assert "التوكن" in response.get_json()["message"]
    assert len(assets(app)) == before


def test_a_report_with_a_wrong_token_is_refused(client, app):
    before = len(assets(app))
    response = report(client, "not-the-token")
    assert response.status_code == 401
    assert len(assets(app)) == before


def test_the_token_survives_a_restart_and_can_be_rotated(client, app, token):
    # Asking twice returns the same token: it is stored, not generated per call.
    conn = db_module.connect(app.config["DATABASE"])
    assert db_module.agent_token(conn) == token
    conn.close()

    # The bearer form works too.
    response = client.post(
        "/api/asset/report",
        json=payload(hostname="PC-BEARER"),
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200

    conn = db_module.connect(app.config["DATABASE"])
    new_token = db_module.rotate_agent_token(conn)
    conn.close()
    assert new_token != token
    assert report(client, token).status_code == 401
    assert report(client, new_token, hostname="PC-AFTER-ROTATE").status_code == 200


# ---------------------------------------------------------------- first report
def test_a_new_pc_is_registered(client, app, token):
    response = report(client, token)
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["action"] == "created"
    # The tag defaults to the machine name, which is how the PCs are known.
    assert body["asset_tag"] == "PC-IT-12"

    row = asset_by_hostname(app, "PC-IT-12")
    assert row["asset_tag"] == "PC-IT-12"
    assert row["name"] == "PC-IT-12"
    assert row["type"] == "laptop"
    assert row["status"] == "in_use"
    assert row["employee_id"] is None
    assert row["serial"] == "SN-4821-XZ"
    assert row["manufacturer"] == "Dell Inc."
    assert row["model"] == "Latitude 5540"
    assert row["chassis_type"] == 10
    assert row["cpu"].startswith("Intel")
    assert row["ram_gb"] == 16
    assert row["disk_gb"] == 476
    assert row["os_name"].startswith("Microsoft Windows 11")
    assert row["ip_address"] == "192.168.1.57"
    assert row["mac_address"] == "A4:BB:6D:11:22:33"
    assert row["current_user"] == "CORP\\ahmed"
    assert row["last_report_at"]


def test_the_same_pc_reporting_twice_is_updated_not_duplicated(client, app, token):
    first = report(client, token).get_json()
    second = report(
        client, token, ip_address="192.168.1.99", ram_gb=32.0, current_user="CORP\\sara"
    ).get_json()

    assert first["action"] == "created"
    assert second["action"] == "updated"
    assert first["asset_id"] == second["asset_id"]
    assert first["asset_tag"] == second["asset_tag"]

    rows = [row for row in assets(app) if (row["hostname"] or "") == "PC-IT-12"]
    assert len(rows) == 1
    assert rows[0]["ram_gb"] == 32
    assert rows[0]["ip_address"] == "192.168.1.99"
    assert rows[0]["current_user"] == "CORP\\sara"


def test_a_serial_is_matched_case_insensitively_and_trimmed(client, app, token):
    report(client, token, hostname="PC-A", serial="  sn-4821-xz  ")
    report(client, token, hostname="PC-B", serial="SN-4821-XZ")

    rows = [row for row in assets(app) if (row["serial"] or "").lower() == "sn-4821-xz"]
    assert len(rows) == 1
    # The second report moved the machine name onto the same asset.
    assert rows[0]["hostname"] == "PC-B"


def test_a_pc_without_a_serial_is_known_by_its_name(client, app, token):
    report(client, token, hostname="VM-TEST", serial="")
    report(client, token, hostname="VM-TEST", serial="")
    rows = [row for row in assets(app) if (row["hostname"] or "") == "VM-TEST"]
    assert len(rows) == 1


def test_a_placeholder_serial_does_not_merge_two_pcs(client, app, token):
    # White-box machines report "To be filled by O.E.M." instead of a serial.
    report(client, token, hostname="ASSEMBLED-1", serial="To be filled by O.E.M.")
    report(client, token, hostname="ASSEMBLED-2", serial="To be filled by O.E.M.")

    first = asset_by_hostname(app, "ASSEMBLED-1")
    second = asset_by_hostname(app, "ASSEMBLED-2")
    assert first["id"] != second["id"]
    assert first["serial"] is None
    assert second["serial"] is None


@pytest.mark.parametrize(
    "chassis,expected",
    [(10, "laptop"), (9, "laptop"), (31, "laptop"), (3, "desktop"), (6, "desktop"), (99, "other"), (None, "other")],
)
def test_the_chassis_type_decides_the_asset_type(chassis, expected):
    assert asset_type_from_chassis(chassis) == expected


def test_the_report_fills_in_an_asset_entered_by_hand(client, app, token):
    asset_id = add_asset(app, asset_tag="AST-9002", name="Dell Latitude 5540")
    response = report(client, token)
    assert response.get_json()["action"] == "updated"
    assert response.get_json()["asset_id"] == asset_id

    row = [r for r in assets(app) if r["id"] == asset_id][0]
    # the hardware arrives
    assert row["hostname"] == "PC-IT-12"
    assert row["ram_gb"] == 16
    assert row["cpu"].startswith("Intel")
    # the person's tag and name stay
    assert row["asset_tag"] == "AST-9002"
    assert row["name"] == "Dell Latitude 5540"


def test_what_a_person_set_is_never_overwritten(client, app, token):
    conn = db_module.connect(app.config["DATABASE"])
    employee_id = conn.execute("SELECT id FROM employees ORDER BY id LIMIT 1").fetchone()["id"]
    conn.close()

    asset_id = add_asset(
        app,
        asset_tag="AST-9003",
        type="laptop",
        employee_id=employee_id,
        location="المقر الرئيسي",
        status="repair",
        notes="بطارية بتفضى بسرعة",
    )
    report(client, token, hostname="PC-IT-12")

    row = [r for r in assets(app) if r["id"] == asset_id][0]
    assert row["employee_id"] == employee_id
    assert row["location"] == "المقر الرئيسي"
    assert row["status"] == "repair"
    assert row["notes"] == "بطارية بتفضى بسرعة"


def test_a_printer_typed_by_hand_does_not_become_a_desktop(client, app, token):
    asset_id = add_asset(app, asset_tag="AST-9004", name="HP LaserJet", type="printer", serial="PRN-77")
    report(client, token, hostname="PC-NEAR-PRINTER", serial="PRN-77")
    row = [r for r in assets(app) if r["id"] == asset_id][0]
    assert row["type"] == "printer"


def test_a_serial_typed_by_hand_is_not_replaced_by_the_bios_one(client, app, token):
    # Same machine, but the sticker says it differently: it is still found, and
    # what the person typed is kept.
    asset_id = add_asset(app, asset_tag="AST-9005", serial="WHAT-THE-STICKER-SAYS")
    response = report(client, token, hostname="PC-IT-12", serial="what the sticker says")
    assert response.get_json()["action"] == "updated"
    assert response.get_json()["asset_id"] == asset_id
    row = [r for r in assets(app) if r["id"] == asset_id][0]
    assert row["serial"] == "WHAT-THE-STICKER-SAYS"
    assert row["hostname"] == "PC-IT-12"


def test_a_hand_typed_serial_with_other_punctuation_still_matches(client, app, token):
    asset_id = add_asset(app, asset_tag="AST-9007", serial="SN 4821 XZ")
    response = report(client, token, hostname="PC-OTHER-NAME", serial="sn-4821-xz")
    assert response.get_json()["asset_id"] == asset_id
    row = [r for r in assets(app) if r["id"] == asset_id][0]
    assert row["serial"] == "SN 4821 XZ"


def test_a_free_tag_is_generated_when_the_name_is_taken(app):
    conn = db_module.connect(app.config["DATABASE"])
    conn.execute(
        "INSERT INTO assets (asset_tag, name, type, status, created_at, updated_at) "
        "VALUES ('AST-9701', 'x', 'laptop', 'in_stock', '2026-12-01 09:00:00', '2026-12-01 09:00:00')"
    )
    conn.commit()
    assert free_asset_tag(conn, "PC-FREE") == "PC-FREE"
    conn.execute(
        "INSERT INTO assets (asset_tag, name, type, status, created_at, updated_at) "
        "VALUES ('PC-TAKEN', 'y', 'laptop', 'in_stock', '2026-12-01 09:00:00', '2026-12-01 09:00:00')"
    )
    conn.commit()
    generated = free_asset_tag(conn, "PC-TAKEN")
    assert generated.startswith("AST-")
    assert conn.execute("SELECT 1 FROM assets WHERE asset_tag = ?", (generated,)).fetchone() is None
    conn.close()


# ----------------------------------------------------------------- bad input
def test_a_body_that_is_not_json_is_rejected(client, token):
    response = client.post(
        "/api/asset/report",
        data="hostname=PC-1",
        headers={"X-Asset-Token": token, "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "bad_json"


def test_the_hostname_is_required(client, token):
    response = report(client, token, hostname="  ")
    assert response.status_code == 400
    assert response.get_json()["error"] == "hostname_required"


def test_missing_and_odd_values_are_tolerated(client, app, token):
    response = client.post(
        "/api/asset/report",
        json={"hostname": "PC-MIN", "ram_gb": "not a number", "chassis_type": None},
        headers={"X-Asset-Token": token},
    )
    assert response.status_code == 200
    row = asset_by_hostname(app, "PC-MIN")
    assert row["type"] == "other"
    assert row["ram_gb"] is None
    assert row["serial"] is None


# ---------------------------------------------------------------------- page
def test_the_asset_page_shows_the_hardware_block(client, app, token):
    report(client, token)
    asset_id = asset_by_hostname(app, "PC-IT-12")["id"]

    # still behind the login
    assert client.get(f"/assets/{asset_id}").status_code == 302

    client.post("/login", data={"username": "admin", "password": "admin123"})
    page = client.get(f"/assets/{asset_id}").get_data(as_text=True)
    assert "مواصفات الجهاز" in page
    assert "PC-IT-12" in page
    assert "Latitude 5540" in page
    assert "Intel(R) Core(TM) i5-1335U" in page
    assert "16 GB" in page
    assert "476 GB" in page
    assert "192.168.1.57" in page
    assert "A4:BB:6D:11:22:33" in page
    assert "تلقائي" in page


def test_the_asset_page_says_so_when_nothing_reported_yet(client, app):
    asset_id = add_asset(app, asset_tag="AST-9006")
    client.post("/login", data={"username": "admin", "password": "admin123"})
    page = client.get(f"/assets/{asset_id}").get_data(as_text=True)
    assert "لسه مفيش تقرير من الجهاز" in page


def test_the_assets_list_links_to_the_page_and_finds_the_machine_name(client, app, token):
    report(client, token)
    client.post("/login", data={"username": "admin", "password": "admin123"})
    listing = client.get("/assets").get_data(as_text=True)
    assert "PC-IT-12" in listing
    assert "/assets/" in listing

    found = client.get("/assets?q=PC-IT-12").get_data(as_text=True)
    assert "PC-IT-12" in found


# ---------------------------------------------------------------- migration
def test_the_new_columns_are_added_to_an_old_database(tmp_path):
    """An existing database keeps its rows and gains the hardware columns."""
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
    assert "assets.hostname" in added
    assert "assets.ram_gb" in added
    assert "assets.last_report_at" in added

    conn = db_module.connect(str(old))
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(assets)")}
    assert {"hostname", "manufacturer", "model", "chassis_type", "cpu", "ram_gb",
            "disk_gb", "os_name", "ip_address", "mac_address", "current_user",
            "last_report_at"} <= columns
    row = conn.execute("SELECT * FROM assets WHERE asset_tag = 'AST-0001'").fetchone()
    assert row["name"] == "Old PC"
    assert row["serial"] == "OLD-SN"
    assert row["status"] == "in_use"
    conn.close()

    # running it again changes nothing
    assert db_module.migrate(str(old)) == []
