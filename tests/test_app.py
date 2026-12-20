"""Tests for the helpdesk flows.

    pip install -r requirements-dev.txt
    pytest -q

Each test runs against a throwaway database seeded with the demo data.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import seed  # noqa: E402
from app import create_app  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    db_path = str(tmp_path / "test.db")
    seed.seed(db_path, force=True)
    application = create_app()
    application.config.update(TESTING=True, DATABASE=db_path, SECRET_KEY="test")
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, username="admin", password="admin123"):
    return client.post("/login", data={"username": username, "password": password})


def test_login_is_required(client):
    response = client.get("/")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_wrong_password_is_rejected(client):
    response = login(client, password="nope")
    assert response.status_code == 200
    assert "غير صحيحة".encode() in response.data


def test_admin_reaches_dashboard(client):
    login(client)
    response = client.get("/")
    assert response.status_code == 200
    assert "لوحة المتابعة".encode() in response.data


def test_seeded_data_has_expected_volume(app):
    import db as db_module

    conn = db_module.connect(app.config["DATABASE"])
    counts = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("employees", "assets", "tickets", "comments")
    }
    conn.close()
    assert counts["employees"] == 70
    assert counts["assets"] == 60
    assert counts["tickets"] == 40
    assert counts["comments"] > 40


def test_creating_a_ticket_sets_its_sla(client, app):
    import db as db_module

    login(client)
    response = client.post(
        "/tickets/new",
        data={
            "subject": "الطابعة لا تعمل",
            "description": "لا تطبع أي ورق",
            "category": "printer",
            "priority": "urgent",
            "requester_id": "1",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200

    conn = db_module.connect(app.config["DATABASE"])
    row = conn.execute("SELECT * FROM tickets ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()

    assert row["subject"] == "الطابعة لا تعمل"
    assert row["status"] == "new"
    assert row["ref"].startswith("HD-")
    # Urgent tickets are due within four hours.
    from datetime import datetime

    created = datetime.fromisoformat(row["created_at"])
    due = datetime.fromisoformat(row["sla_due_at"])
    assert (due - created).total_seconds() == 4 * 3600


def test_comment_and_close_flow(client, app):
    import db as db_module

    login(client)
    conn = db_module.connect(app.config["DATABASE"])
    ticket_id = conn.execute("SELECT id FROM tickets WHERE status = 'new' LIMIT 1").fetchone()[0]
    conn.close()

    client.post(f"/tickets/{ticket_id}/comment", data={"body": "جاري الفحص"})

    conn = db_module.connect(app.config["DATABASE"])
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    comment_count = conn.execute(
        "SELECT COUNT(*) FROM comments WHERE ticket_id = ?", (ticket_id,)
    ).fetchone()[0]
    conn.close()
    assert comment_count >= 1
    assert row["status"] == "in_progress"

    client.post(f"/tickets/{ticket_id}/update", data={"status": "closed", "priority": "high"})

    conn = db_module.connect(app.config["DATABASE"])
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    conn.close()
    assert row["status"] == "closed"
    assert row["resolved_at"] is not None


def test_technician_cannot_manage_assets(client):
    login(client, "technician", "tech123")
    assert client.get("/assets").status_code == 200
    assert client.get("/assets/new").status_code == 403


def test_admin_can_add_and_assign_an_asset(client, app):
    import db as db_module

    login(client)
    response = client.post(
        "/assets/new",
        data={
            "name": "Lenovo ThinkPad T14",
            "type": "laptop",
            "serial": "SN-TEST-1",
            "status": "in_stock",
            "location": "المقر الرئيسي",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200

    conn = db_module.connect(app.config["DATABASE"])
    asset = conn.execute("SELECT * FROM assets WHERE serial = 'SN-TEST-1'").fetchone()
    conn.close()
    assert asset is not None
    assert asset["employee_id"] is None

    client.post(
        f"/assets/{asset['id']}/edit",
        data={
            "asset_tag": asset["asset_tag"],
            "name": asset["name"],
            "type": "laptop",
            "serial": "SN-TEST-1",
            "status": "in_use",
            "employee_id": "1",
            "location": "المقر الرئيسي",
        },
    )

    conn = db_module.connect(app.config["DATABASE"])
    asset = conn.execute("SELECT * FROM assets WHERE id = ?", (asset["id"],)).fetchone()
    conn.close()
    assert asset["employee_id"] == 1
    assert asset["status"] == "in_use"


def test_filters_and_search(client):
    login(client)
    response = client.get("/tickets?priority=urgent")
    assert response.status_code == 200
    response = client.get("/assets?type=printer")
    assert response.status_code == 200
    response = client.get("/tickets?q=الطابعة")
    assert response.status_code == 200
