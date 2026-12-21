"""User management: the people who sign in.

Adding a technician, fixing their name, resetting a password and stopping an
account are all admin work, and the dangerous parts are the ones that could lock
the desk out of its own system or erase history: the last admin, your own
account, and the tickets a deactivated person still owns.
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


def user_row(app, username):
    conn = connect(app)
    try:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def can_sign_in(app, username, password):
    client = app.test_client()
    response = client.post("/login", data={"username": username, "password": password})
    return response.status_code == 302 and "/login" not in response.headers["Location"]


def test_only_an_admin_sees_user_management(app, technician, admin):
    assert technician.get("/users").status_code == 403
    page = admin.get("/users").get_data(as_text=True)
    assert "المستخدمون" in page
    assert "أضف مستخدم" in page


def test_an_admin_adds_a_technician_who_can_sign_in(app, admin):
    admin.post(
        "/users/new",
        data={
            "username": "newtech",
            "full_name": "هدى مصطفى",
            "role": "technician",
            "password": "welcome-123",
            "job_title": "فني دعم أول",
            "phone": "01111111111",
        },
    )
    row = user_row(app, "newtech")
    assert row is not None
    assert row["full_name"] == "هدى مصطفى"
    assert row["role"] == "technician"
    assert row["job_title"] == "فني دعم أول"
    assert row["is_active"] == 1
    assert can_sign_in(app, "newtech", "welcome-123")


def test_a_duplicate_username_or_short_password_is_refused(app, admin):
    before = len(connect(app).execute("SELECT id FROM users").fetchall())
    admin.post(
        "/users/new",
        data={"username": "admin", "full_name": "شخص تاني", "role": "technician", "password": "welcome-123"},
    )
    admin.post(
        "/users/new",
        data={"username": "shorty", "full_name": "شخص", "role": "technician", "password": "123"},
    )
    after = len(connect(app).execute("SELECT id FROM users").fetchall())
    assert before == after


def test_an_admin_edits_a_name_title_and_phone(app, admin):
    row = user_row(app, "technician")
    admin.post(
        f"/users/{row['id']}/edit",
        data={
            "full_name": "محمود سامي حسن",
            "role": "technician",
            "job_title": "مسؤول شبكات",
            "phone": "01222222222",
        },
    )
    updated = user_row(app, "technician")
    assert updated["full_name"] == "محمود سامي حسن"
    assert updated["job_title"] == "مسؤول شبكات"
    assert updated["phone"] == "01222222222"


def test_an_admin_resets_a_password(app, admin):
    row = user_row(app, "technician")
    admin.post(f"/users/{row['id']}/password", data={"password": "reset-me-1"})
    assert can_sign_in(app, "technician", "reset-me-1")
    assert not can_sign_in(app, "technician", "tech123")


def test_a_deactivated_user_cannot_sign_in_but_keeps_their_history(app, admin):
    row = user_row(app, "technician")
    conn = connect(app)
    try:
        tickets = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE technician_id = ?", (row["id"],)
        ).fetchone()[0]
    finally:
        conn.close()
    assert tickets > 0

    admin.post(f"/users/{row['id']}/status", data={"action": "deactivate"})
    assert user_row(app, "technician")["is_active"] == 0
    assert not can_sign_in(app, "technician", "tech123")

    conn = connect(app)
    try:
        left = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE technician_id = ?", (row["id"],)
        ).fetchone()[0]
    finally:
        conn.close()
    assert left == tickets

    # And the name still shows on the ticket it was assigned.
    page = admin.get("/tickets").get_data(as_text=True)
    assert "محمود سامي" in page


def test_a_deactivated_session_is_signed_out(app, admin):
    victim = app.test_client()
    victim.post("/login", data={"username": "technician", "password": "tech123"})
    assert victim.get("/").status_code == 200

    row = user_row(app, "technician")
    admin.post(f"/users/{row['id']}/status", data={"action": "deactivate"})
    assert victim.get("/").status_code == 302


def test_a_user_can_be_brought_back(app, admin):
    row = user_row(app, "technician")
    admin.post(f"/users/{row['id']}/status", data={"action": "deactivate"})
    admin.post(f"/users/{row['id']}/status", data={"action": "activate"})
    assert user_row(app, "technician")["is_active"] == 1
    assert can_sign_in(app, "technician", "tech123")


def test_an_admin_cannot_deactivate_themselves(app, admin):
    row = user_row(app, "admin")
    admin.post(f"/users/{row['id']}/status", data={"action": "deactivate"})
    assert user_row(app, "admin")["is_active"] == 1


def test_the_last_admin_cannot_be_demoted_or_stopped(app, admin):
    row = user_row(app, "admin")
    admin.post(
        f"/users/{row['id']}/edit",
        data={"full_name": row["full_name"], "role": "technician", "job_title": "", "phone": ""},
    )
    assert user_row(app, "admin")["role"] == "admin"

    # A second admin can be demoted, because one still remains.
    second = app.test_client()
    admin.post(
        "/users/new",
        data={"username": "admin2", "full_name": "مدير تاني", "role": "admin", "password": "welcome-123"},
    )
    second.post("/login", data={"username": "admin2", "password": "welcome-123"})
    other = user_row(app, "admin2")
    second.post(
        f"/users/{other['id']}/edit",
        data={"full_name": "مدير تاني", "role": "technician", "job_title": "", "phone": ""},
    )
    assert user_row(app, "admin2")["role"] == "technician"


def test_user_changes_are_logged(app, admin):
    admin.post(
        "/users/new",
        data={"username": "logged", "full_name": "هدى مصطفى", "role": "technician", "password": "welcome-123"},
    )
    row = user_row(app, "logged")
    admin.post(f"/users/{row['id']}/status", data={"action": "deactivate"})

    conn = connect(app)
    try:
        rows = conn.execute(
            "SELECT action, fields FROM activity_log WHERE record_type = 'user' ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    assert [r["action"] for r in rows] == ["created", "edited"]
    assert "الحساب شغال" in rows[1]["fields"]
