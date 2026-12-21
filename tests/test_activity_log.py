"""The activity log: who changed what, and nothing more than that.

The log is only worth having if it is complete and cheap. These tests check
that every path that changes a record writes its line, that an edit names the
fields that really changed rather than dumping both rows, that the line
survives the record being deleted, and that the page is admin-only and
read-only.
"""

import os
import sqlite3
import sys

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
    db_module.init_db(db_path)
    return application


@pytest.fixture()
def admin(app):
    client = app.test_client()
    client.post("/login", data={"username": "admin", "password": "admin123"})
    return client


@pytest.fixture()
def technician(app):
    client = app.test_client()
    client.post("/login", data={"username": "technician", "password": "tech123"})
    return client


def connect(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def log_rows(app, **filters):
    sql = "SELECT * FROM activity_log"
    args = []
    if filters:
        clauses = [f"{key} = ?" for key in filters]
        args = list(filters.values())
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id"
    conn = connect(app)
    try:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def device(app):
    conn = connect(app)
    try:
        return dict(
            conn.execute("SELECT * FROM assets ORDER BY id LIMIT 1").fetchone()
        )
    finally:
        conn.close()


def test_a_new_device_writes_one_line(app, admin):
    data = {
        "asset_tag": "AST-9001",
        "name": "جهاز اختبار",
        "type": "laptop",
        "serial": "SN-1",
        "location": "المخزن الرئيسي",
        "status": "in_stock",
        "purchase_date": "",
        "notes": "",
    }
    admin.post("/assets/new", data=data)

    rows = log_rows(app, record_type="asset")
    assert len(rows) == 1
    assert rows[0]["action"] == "created"
    assert "AST-9001" in rows[0]["record_label"]
    assert rows[0]["user_name"] == "مدير النظام"
    assert rows[0]["fields"] is None


def test_an_edit_names_only_the_fields_that_changed(app, admin):
    item = device(app)
    data = {
        "asset_tag": item["asset_tag"],
        "name": item["name"],
        "type": item["type"],
        "serial": item["serial"] or "",
        "location": item["location"] or "",
        "status": "retired",
        "purchase_date": item["purchase_date"] or "",
        "notes": item["notes"] or "",
        "delivered_at": item["delivered_at"] or "",
        "handover_state": item["handover_state"] or "not_received",
    }
    admin.post(f"/assets/{item['id']}/edit", data=data)

    rows = log_rows(app, record_type="asset", action="edited")
    assert len(rows) == 1
    assert "الحالة" in rows[0]["fields"]
    assert "الاسم" not in rows[0]["fields"]


def test_deleting_a_device_keeps_its_line(app, admin):
    item = device(app)
    admin.post(f"/assets/{item['id']}/delete")

    rows = log_rows(app, record_type="asset", action="deleted")
    assert len(rows) == 1
    assert item["asset_tag"] in rows[0]["record_label"]
    assert rows[0]["record_id"] == item["id"]


def test_a_handover_is_logged_as_a_handover(app, admin):
    item = device(app)
    conn = connect(app)
    try:
        employee = conn.execute(
            "SELECT id FROM employees WHERE id <> ? ORDER BY id LIMIT 1",
            (item["employee_id"] or 0,),
        ).fetchone()
    finally:
        conn.close()

    admin.post(
        f"/assets/{item['id']}/assign",
        data={
            "employee_id": str(employee["id"]),
            "handover_state": "received",
            "delivered_at": "2026-12-20",
        },
    )

    rows = log_rows(app, record_type="handover")
    assert len(rows) == 1
    assert "الحائز" in rows[0]["fields"]


def test_maintenance_and_movement_write_lines(app, admin):
    item = device(app)
    admin.post(
        f"/assets/{item['id']}/maintenance",
        data={"performed_at": "2026-12-01", "kind": "repair", "description": "شاشة", "cost": "0"},
    )
    admin.post(
        f"/assets/{item['id']}/movements",
        data={"moved_at": "2026-12-02", "reason": "transfer", "to_branch": "الفرع الأول - الدور الأول"},
    )

    assert [row["record_type"] for row in log_rows(app)] == ["maintenance", "movement"]
    assert log_rows(app, record_type="movement")[0]["action"] == "created"


def test_a_ticket_update_records_the_changed_fields(app, admin):
    conn = connect(app)
    try:
        ticket = conn.execute("SELECT * FROM tickets ORDER BY id LIMIT 1").fetchone()
    finally:
        conn.close()

    admin.post(
        f"/tickets/{ticket['id']}/update",
        data={"status": "in_progress", "priority": ticket["priority"], "technician_id": ""},
    )

    rows = log_rows(app, record_type="ticket")
    assert len(rows) == 1
    assert "الحالة" in rows[0]["fields"]
    assert ticket["ref"] in rows[0]["record_label"]


def test_a_public_request_is_logged_as_the_portal(app):
    client = app.test_client()
    client.post(
        "/request",
        data={
            "full_name": "زائر تجريبي",
            "department": "المبيعات",
            "phone": "01000000000",
            "device_label": "",
            "category": "hardware",
            "description": "الجهاز مش بيفتح",
        },
    )

    rows = log_rows(app, record_type="ticket")
    assert len(rows) == 1
    assert rows[0]["user_name"] == "الطلب العام"


def test_only_an_admin_can_open_the_log(app, technician, admin):
    assert technician.get("/activity").status_code == 403
    page = admin.get("/activity").get_data(as_text=True)
    assert "سجل النشاط" in page


def test_the_nav_link_is_admin_only(app, technician):
    page = technician.get("/").get_data(as_text=True)
    assert "سجل النشاط" not in page


def test_the_log_filters_by_type_and_person(app, admin):
    item = device(app)
    admin.post(
        f"/assets/{item['id']}/maintenance",
        data={"performed_at": "2026-12-01", "kind": "inspection", "description": "فحص"},
    )
    admin.post(
        f"/assets/{item['id']}/movements",
        data={"moved_at": "2026-12-02", "reason": "other", "to_branch": "الفرع الثاني - الدور الأرضي"},
    )

    by_type = admin.get("/activity?type=movement").get_data(as_text=True)
    assert "الفرع الثاني - الدور الأرضي" in by_type
    assert "فحص" not in by_type

    by_person = admin.get("/activity?user=حد غير موجود").get_data(as_text=True)
    assert "مفيش نشاط مسجل" in by_person


def test_the_log_filters_by_date(app, admin):
    item = device(app)
    admin.post(
        f"/assets/{item['id']}/maintenance",
        data={"performed_at": "2026-12-01", "kind": "repair", "description": "بطارية"},
    )

    from app import now

    today = now().date().isoformat()
    inside = admin.get(f"/activity?from={today}&to={today}").get_data(as_text=True)
    outside = admin.get("/activity?from=2026-01-01&to=2026-01-02").get_data(as_text=True)
    assert "إصلاح" in inside
    assert "مفيش نشاط مسجل" in outside


def test_opening_the_page_writes_nothing(app, admin):
    before = len(log_rows(app))
    admin.get("/activity")
    admin.get("/assets")
    admin.get("/tickets")
    assert len(log_rows(app)) == before
