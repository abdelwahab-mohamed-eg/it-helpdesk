"""Tests for the device handover: employee link, delivery date, receipt.

A device is registered by the agent, then a person hands it to an employee and
prints the receipt (إقرار عهدة). The receipt is a company document, so it must
carry only the data in the database and never a name baked into the template.
"""

import os
import sqlite3
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app  # noqa: E402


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


def add_asset(app, **fields):
    conn = db_module.connect(app.config["DATABASE"])
    values = {
        "asset_tag": "AST-9101",
        "name": "Dell Latitude 5540",
        "type": "laptop",
        "serial": "TST-HO-0001",
        "employee_id": None,
        "location": None,
        "status": "in_use",
        "purchase_date": None,
        "notes": None,
        "created_at": "2026-12-01 09:00:00",
        "updated_at": "2026-12-01 09:00:00",
        "hostname": "PC-HO-01",
        "manufacturer": "Dell Inc.",
        "model": "Latitude 5540",
        "chassis_type": 10,
        "cpu": "Intel(R) Core(TM) i5-1335U",
        "ram_gb": 16.0,
        "disk_gb": 476.0,
        "os_name": "Microsoft Windows 11 Pro 10.0.22631",
        "ip_address": "192.168.1.61",
        "mac_address": "A4:BB:6D:44:55:66",
        "current_user": "CORP\\ahmed",
        "last_report_at": "2026-12-20 14:00:00",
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


def an_employee(app):
    conn = db_module.connect(app.config["DATABASE"])
    row = conn.execute("SELECT id, full_name, department FROM employees ORDER BY id LIMIT 1").fetchone()
    conn.close()
    return row


def asset_row(app, asset_id):
    conn = db_module.connect(app.config["DATABASE"])
    row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
    conn.close()
    return row


def assign(client, asset_id, **fields):
    data = {"employee_id": "", "delivered_at": "", "handover_state": "not_received"}
    data.update(fields)
    return client.post(f"/assets/{asset_id}/assign", data=data)


# ------------------------------------------------------------------ the page
def test_the_device_page_offers_the_employee_link(admin, app):
    asset_id = add_asset(app)
    page = admin.get(f"/assets/{asset_id}").get_data(as_text=True)

    assert "ربط الجهاز بموظف" in page
    assert 'name="employee_id"' in page
    assert 'name="delivered_at"' in page
    assert 'name="handover_state"' in page
    assert "تاريخ التسليم" in page
    assert "حالة التسليم" in page
    assert "لم يتم التسليم" in page
    # an unassigned device says so, and keeps showing its hardware
    assert "غير مسند" in page
    assert "Intel(R) Core(TM) i5-1335U" in page


def test_a_technician_sees_the_device_without_the_link_form(app, client):
    asset_id = add_asset(app)
    client.post("/login", data={"username": "technician", "password": "tech123"})
    page = client.get(f"/assets/{asset_id}").get_data(as_text=True)
    assert "بيانات العهدة" in page
    assert "ربط الجهاز بموظف" not in page
    assert 'name="employee_id"' not in page


# ---------------------------------------------------------------- assigning
def test_assigning_an_employee_records_the_handover(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)

    response = assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="2026-12-20", handover_state="received"
    )
    assert response.status_code == 302

    row = asset_row(app, asset_id)
    assert row["employee_id"] == employee["id"]
    assert row["delivered_at"] == "2026-12-20"
    assert row["handover_state"] == "received"

    page = admin.get(f"/assets/{asset_id}").get_data(as_text=True)
    assert employee["full_name"] in page
    assert "مستلم" in page
    assert "2026-12-20" in page


def test_marking_it_received_without_a_date_uses_today(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(admin, asset_id, employee_id=str(employee["id"]), handover_state="received")
    assert asset_row(app, asset_id)["delivered_at"] == datetime.now().date().isoformat()


def test_a_device_can_be_assigned_but_not_handed_over(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(admin, asset_id, employee_id=str(employee["id"]), handover_state="not_received")
    row = asset_row(app, asset_id)
    assert row["employee_id"] == employee["id"]
    assert row["handover_state"] == "not_received"
    assert row["delivered_at"] is None


def test_unassigning_clears_the_handover(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(admin, asset_id, employee_id=str(employee["id"]), delivered_at="2026-12-01", handover_state="received")

    assign(admin, asset_id, employee_id="", handover_state="received")
    row = asset_row(app, asset_id)
    assert row["employee_id"] is None
    assert row["handover_state"] == "not_received"
    assert row["delivered_at"] is None


def test_an_unknown_employee_is_refused(admin, app):
    asset_id = add_asset(app)
    assign(admin, asset_id, employee_id="999999", handover_state="received")
    row = asset_row(app, asset_id)
    assert row["employee_id"] is None
    assert row["handover_state"] == "not_received"


def test_a_bad_date_does_not_throw_away_the_employee(admin, app):
    # "22026-02-01" is what typing 20122026 into Chrome's segmented date field
    # posted on an Arabic locale; the old code rejected the whole save, so the
    # employee and the state were lost along with the date.
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="22026-02-01", handover_state="received"
    )
    row = asset_row(app, asset_id)
    assert row["employee_id"] == employee["id"]
    assert row["handover_state"] == "received"
    assert row["delivered_at"] == datetime.now().date().isoformat()

    page = admin.get(f"/assets/{asset_id}").get_data(as_text=True)
    assert "تاريخ التسليم مش مفهوم" in page


@pytest.mark.parametrize(
    "posted,expected",
    [
        ("2026-12-20", "2026-12-20"),
        ("20/12/2026", "2026-12-20"),
        ("20-12-2026", "2026-12-20"),
        ("20.12.2026", "2026-12-20"),
        ("2026/12/20", "2026-12-20"),
        ("2026-12-20 14:30", "2026-12-20"),
        ("2026-12-20T14:30", "2026-12-20"),
        (" 20/12/2026 ", "2026-12-20"),
        ("٢٠/١٢/٢٠٢٦", "2026-12-20"),
        ("20/12/26", "2026-12-20"),
        ("20122026", "2026-12-20"),
        ("20261220", "2026-12-20"),
    ],
)
def test_the_date_is_read_in_the_shapes_a_browser_can_send(admin, app, posted, expected):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at=posted, handover_state="received"
    )
    assert asset_row(app, asset_id)["delivered_at"] == expected


def test_an_impossible_year_is_refused_without_losing_the_rest(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="0026-12-20", handover_state="received"
    )
    row = asset_row(app, asset_id)
    assert row["employee_id"] == employee["id"]
    assert row["delivered_at"] == datetime.now().date().isoformat()


def test_a_date_that_cannot_be_read_keeps_the_one_already_saved(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="2026-11-05", handover_state="received"
    )
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="whatever", handover_state="received"
    )
    assert asset_row(app, asset_id)["delivered_at"] == "2026-11-05"


def test_the_date_survives_saving_again_after_a_reload(admin, app):
    """The field renders what was saved, so a second save posts the same date."""
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="2026-12-20", handover_state="received"
    )
    page = admin.get(f"/assets/{asset_id}").get_data(as_text=True)
    assert 'value="2026-12-20"' in page
    assert "تاريخ التسليم" in page

    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="2026-12-20", handover_state="received"
    )
    assert asset_row(app, asset_id)["delivered_at"] == "2026-12-20"


def test_the_page_offers_a_today_button(admin, app):
    asset_id = add_asset(app)
    page = admin.get(f"/assets/{asset_id}").get_data(as_text=True)
    assert "النهاردة" in page
    assert f"value='{datetime.now().date().isoformat()}'" in page
    assert 'inputmode="numeric"' in page
    assert 'type="date"' not in page
    assert "20/12/2026" in page


def test_a_bad_state_is_refused(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(admin, asset_id, employee_id=str(employee["id"]), handover_state="maybe")
    assert asset_row(app, asset_id)["employee_id"] is None


def test_a_technician_cannot_assign(app, client):
    asset_id = add_asset(app)
    employee = an_employee(app)
    client.post("/login", data={"username": "technician", "password": "tech123"})
    response = assign(client, asset_id, employee_id=str(employee["id"]), handover_state="received")
    assert response.status_code == 403
    assert asset_row(app, asset_id)["employee_id"] is None


def test_the_edit_form_sets_the_handover_too(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    admin.post(
        f"/assets/{asset_id}/edit",
        data={
            "asset_tag": "AST-9101",
            "name": "Dell Latitude 5540",
            "type": "laptop",
            "serial": "TST-HO-0001",
            "employee_id": str(employee["id"]),
            "location": "المقر الرئيسي",
            "status": "in_use",
            "purchase_date": "2025-06-01",
            "notes": "",
            "delivered_at": "2026-12-15",
            "handover_state": "received",
        },
    )
    row = asset_row(app, asset_id)
    assert row["employee_id"] == employee["id"]
    assert row["delivered_at"] == "2026-12-15"
    assert row["handover_state"] == "received"


def test_the_list_flags_a_device_that_was_not_handed_over(admin, app):
    employee = an_employee(app)
    add_asset(app, asset_tag="AST-9102", serial="TST-HO-0002", hostname="PC-HO-02")
    asset_id = add_asset(app, asset_tag="AST-9103", serial="TST-HO-0003", hostname="PC-HO-03")
    assign(admin, asset_id, employee_id=str(employee["id"]), handover_state="not_received")

    listing = admin.get("/assets").get_data(as_text=True)
    assert "لم يتم التسليم" in listing


# ------------------------------------------------------------------ receipt
def test_the_receipt_prints_the_device_and_the_employee(admin, app):
    asset_id = add_asset(app)
    employee = an_employee(app)
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="2026-12-20", handover_state="received"
    )

    response = admin.get(f"/assets/{asset_id}/receipt")
    assert response.status_code == 200
    page = response.get_data(as_text=True)

    assert "إقرار استلام عهدة" in page
    assert 'dir="rtl"' in page
    assert employee["full_name"] in page
    assert employee["department"] in page
    assert "AST-9101" in page
    assert "TST-HO-0001" in page
    assert "Latitude 5540" in page
    assert "192.168.1.61" not in page  # the receipt does not carry the IP
    assert "2026-12-20" in page
    assert "توقيع الموظف المستلم" in page
    assert "توقيع مسؤول الدعم الفني" in page
    # nothing personal baked into the template
    assert "مدير النظام" not in page
    assert "admin" not in page


def test_the_receipt_needs_an_assigned_employee(admin, app):
    asset_id = add_asset(app)
    response = admin.get(f"/assets/{asset_id}/receipt")
    assert response.status_code == 302
    assert f"/assets/{asset_id}" in response.headers["Location"]


def test_the_receipt_needs_a_login(app, client):
    asset_id = add_asset(app)
    assert client.get(f"/assets/{asset_id}/receipt").status_code == 302


# ------------------------------------------------------------ agent reports
def test_a_report_never_touches_the_handover(admin, app, token):
    employee = an_employee(app)
    asset_id = add_asset(app)
    assign(
        admin, asset_id, employee_id=str(employee["id"]), delivered_at="2026-12-20", handover_state="received"
    )

    response = admin.post(
        "/api/asset/report",
        json={
            "hostname": "PC-HO-01",
            "serial": "TST-HO-0001",
            "ram_gb": 32.0,
            "ip_address": "192.168.1.99",
            "chassis_type": 10,
        },
        headers={"X-Asset-Token": token},
    )
    assert response.status_code == 200

    row = asset_row(app, asset_id)
    assert row["ram_gb"] == 32
    assert row["ip_address"] == "192.168.1.99"
    assert row["employee_id"] == employee["id"]
    assert row["delivered_at"] == "2026-12-20"
    assert row["handover_state"] == "received"


def test_a_device_registered_by_the_agent_arrives_unassigned(app, token, admin):
    admin.post(
        "/api/asset/report",
        json={"hostname": "PC-NEW-01", "serial": "TST-HO-9001", "chassis_type": 10},
        headers={"X-Asset-Token": token},
    )
    conn = db_module.connect(app.config["DATABASE"])
    row = conn.execute("SELECT * FROM assets WHERE hostname = 'PC-NEW-01'").fetchone()
    conn.close()
    assert row["employee_id"] is None
    assert row["handover_state"] == "not_received"
    page = admin.get(f"/assets/{row['id']}").get_data(as_text=True)
    assert "غير مسند" in page


# ---------------------------------------------------------------- migration
def test_the_handover_columns_are_added_to_an_old_database(tmp_path):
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
    assert "assets.delivered_at" in added
    assert "assets.handover_state" in added

    conn = db_module.connect(str(old))
    row = conn.execute("SELECT * FROM assets WHERE asset_tag = 'AST-0001'").fetchone()
    assert row["name"] == "Old PC"
    assert row["serial"] == "OLD-SN"
    assert row["delivered_at"] is None
    # an existing device shows as not handed over until somebody picks a person
    assert row["handover_state"] == "not_received"
    conn.close()
