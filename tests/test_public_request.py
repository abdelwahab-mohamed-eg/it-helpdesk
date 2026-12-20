"""Tests for the public request page (/request).

The page is what the desktop shortcut opens: no account, no session, and it
must work with the internet down because everything stays on the LAN.
"""

import os
import re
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
    db_module.init_db(db_path)  # the app is pointed at this file only now
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, username="admin", password="admin123"):
    return client.post("/login", data={"username": username, "password": password})


def post_request(client, ip="10.0.0.10", **fields):
    data = {
        "full_name": "سامح فتحي",
        "department": "المالية",
        "description": "الكمبيوتر بيعيد التشغيل لوحده كل شوية.",
        "phone": "1234",
        "device": "PC-014",
        "category": "hardware",
    }
    data.update(fields)
    return client.post("/request", data=data, environ_base={"REMOTE_ADDR": ip})


def tickets(app):
    conn = db_module.connect(app.config["DATABASE"])
    rows = conn.execute("SELECT * FROM tickets ORDER BY id DESC").fetchall()
    conn.close()
    return rows


def an_employee_name(app):
    conn = db_module.connect(app.config["DATABASE"])
    name = conn.execute("SELECT full_name FROM employees ORDER BY id LIMIT 1").fetchone()[0]
    conn.close()
    return name


def open_ticket_count(app):
    """The number behind the "تذاكر مفتوحة" card on the dashboard."""
    response = app.test_client()
    login(response)
    html = response.get("/").get_data(as_text=True)
    match = re.search(
        r"تذاكر مفتوحة</span>\s*<span class=\"stat-value\">(\d+)</span>", html
    )
    assert match, "the open-tickets counter is not on the dashboard"
    return int(match.group(1))


# --------------------------------------------------------------------- page
def test_request_page_needs_no_login(client):
    response = client.get("/request")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "طلب دعم فني" in page
    # the fields the employee fills in
    for field in ('name="full_name"', 'name="department"', 'name="description"'):
        assert field in page
    # the honeypot is there but out of sight
    assert 'name="website"' in page
    assert "hp-field" in page


def test_signed_in_staff_are_sent_to_the_full_form(client):
    login(client)
    response = client.get("/request")
    assert response.status_code == 302
    assert "/tickets/new" in response.headers["Location"]


def test_required_fields_are_checked(client):
    response = post_request(client, full_name="  ", department="", description="")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "الاسم بالكامل مطلوب" in page
    assert "القسم مطلوب" in page
    assert "اكتب وصف المشكلة" in page


# ------------------------------------------------------------------ ticket
def test_submitting_creates_a_new_ticket(client, app):
    before = open_ticket_count(app)
    response = post_request(client)
    assert response.status_code == 200
    assert "تم استلام طلبك" in response.get_data(as_text=True)

    row = tickets(app)[0]
    assert row["status"] == "new"
    assert row["source"] == "portal"
    assert row["ref"] == f"HD-{1000 + row['id']}"
    assert row["ref"] in response.get_data(as_text=True)
    assert row["subject"].startswith("الكمبيوتر بيعيد التشغيل")
    assert row["category"] == "hardware"
    assert row["priority"] == "medium"
    assert row["contact_phone"] == "1234"
    assert row["device_label"] == "PC-014"
    assert row["reported_name"] == "سامح فتحي"
    assert row["reported_department"] == "المالية"

    # it lands in the technicians' queue like a hand-made ticket
    login(client)
    queue = client.get("/tickets").get_data(as_text=True)
    assert row["ref"] in queue
    assert "سامح فتحي" in queue
    # and it moves the dashboard counter
    assert open_ticket_count(app) == before + 1


def test_known_employee_is_linked_by_name(client, app):
    name = an_employee_name(app)
    # typed with spaces around it; the match trims before comparing
    post_request(client, full_name=f"  {name}  ", department="المالية")
    row = tickets(app)[0]
    assert row["requester_id"] is not None
    assert row["reported_name"] == name
    assert row["reported_department"] == "المالية"


def test_name_matching_ignores_case(client, app):
    conn = db_module.connect(app.config["DATABASE"])
    cur = conn.execute(
        "INSERT INTO employees (full_name, department, created_at) VALUES (?, ?, ?)",
        ("Ali Khaled", "تقنية المعلومات", "2026-12-01 09:00:00"),
    )
    employee_id = cur.lastrowid
    conn.commit()
    conn.close()

    post_request(client, full_name="ali  khaled", department="تقنية المعلومات")
    row = tickets(app)[0]
    assert row["requester_id"] == employee_id
    assert row["reported_name"] == "ali khaled"


def test_unknown_name_still_gets_a_ticket(client, app):
    post_request(client, full_name="حد من بره الشركة", department="مقاول")
    row = tickets(app)[0]
    assert row["requester_id"] is None
    assert row["reported_name"] == "حد من بره الشركة"

    login(client)
    page = client.get(f"/tickets/{row['id']}").get_data(as_text=True)
    assert "حد من بره الشركة" in page
    assert "مقاول" in page
    assert "مش مسجّل في الموظفين" in page
    assert "PC-014" in page


def test_same_name_twice_is_not_guessed(client, app):
    conn = db_module.connect(app.config["DATABASE"])
    conn.execute(
        "INSERT INTO employees (full_name, department, created_at) VALUES (?, ?, ?)",
        ("محمد علي", "المبيعات", "2026-12-01 09:00:00"),
    )
    conn.execute(
        "INSERT INTO employees (full_name, department, created_at) VALUES (?, ?, ?)",
        ("محمد علي", "المخازن", "2026-12-01 09:00:00"),
    )
    conn.commit()
    conn.close()

    post_request(client, full_name="محمد علي", department="المخازن")
    row = tickets(app)[0]
    assert row["requester_id"] is None
    assert row["reported_name"] == "محمد علي"


# ------------------------------------------------------------------ guards
def test_honeypot_submission_stores_nothing(client, app):
    before = len(tickets(app))
    response = post_request(client, website="http://spam.example")
    assert response.status_code == 200
    assert "تم استلام طلبك" in response.get_data(as_text=True)
    assert len(tickets(app)) == before


def test_too_many_submissions_from_one_address(client, app):
    for i in range(5):
        assert post_request(client, ip="10.9.9.9", description=f"مشكلة رقم {i}").status_code == 200
    assert len(tickets(app)) == 40 + 5

    blocked = post_request(client, ip="10.9.9.9", description="مشكلة زيادة")
    assert blocked.status_code == 429
    assert "وصلنا طلبات كتير" in blocked.get_data(as_text=True)
    assert len(tickets(app)) == 40 + 5

    # another machine on the network is not affected
    assert post_request(client, ip="10.9.9.10", description="من جهاز تاني").status_code == 200


# --------------------------------------------------------------- migration
def test_migration_adds_the_new_columns_to_an_existing_database(tmp_path):
    """A database created by the previous version must survive the upgrade."""
    path = str(tmp_path / "old.db")
    conn = db_module.connect(path)
    conn.executescript(
        """
        CREATE TABLE tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ref TEXT NOT NULL UNIQUE,
            subject TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT NOT NULL,
            priority TEXT NOT NULL,
            status TEXT NOT NULL,
            requester_id INTEGER,
            technician_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            sla_due_at TEXT NOT NULL,
            resolved_at TEXT
        );
        INSERT INTO tickets (ref, subject, description, category, priority, status,
                             created_at, updated_at, sla_due_at)
        VALUES ('HD-1001', 'طابعة', 'الطابعة مش بتطبع', 'printer', 'low', 'new',
                '2026-12-01 09:00:00', '2026-12-01 09:00:00', '2026-12-04 09:00:00');
        """
    )
    conn.commit()
    conn.close()

    added = db_module.migrate(path)
    assert "tickets.source" in added
    assert "tickets.reported_name" in added

    conn = db_module.connect(path)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(tickets)")}
    assert {"reported_name", "reported_department", "contact_phone", "device_label",
            "source"} <= columns
    row = conn.execute("SELECT * FROM tickets WHERE ref = 'HD-1001'").fetchone()
    assert row["subject"] == "طابعة"          # the old row is untouched
    assert row["source"] == "staff"           # and reads as a staff ticket
    conn.close()

    # running it again is a no-op
    assert db_module.migrate(path) == []
