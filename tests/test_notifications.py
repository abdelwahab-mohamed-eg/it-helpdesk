"""The new-request alert, the badge, and the two dashboard numbers.

The rule these tests protect: an alert channel that is missing or broken must
never cost the employee their ticket, and the bot token must never be printed
back into a page.
"""

import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import notify  # noqa: E402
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
def public(app):
    return app.test_client()


def connect(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def new_request(client, name="منى إبراهيم", department="الموارد البشرية"):
    return client.post(
        "/request",
        data={
            "full_name": name,
            "department": department,
            "description": "الطابعة اللي جنبي مش بتطبع من الصبح",
            "category": "printer",
            "device": "PC-022",
        },
    )


def wait_for(calls, count=1, seconds=2.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if len(calls) >= count:
            return True
        time.sleep(0.02)
    return False


# ------------------------------------------------------------------ dashboard
def test_the_dashboard_counts_repair_and_handover(admin, app):
    conn = connect(app)
    try:
        expected_repair = conn.execute(
            "SELECT COUNT(*) AS n FROM assets WHERE status = 'repair'"
        ).fetchone()["n"]
        expected_open_handover = conn.execute(
            """SELECT COUNT(*) AS n FROM assets
               WHERE employee_id IS NOT NULL
                 AND COALESCE(handover_state, 'not_received') <> 'received'"""
        ).fetchone()["n"]
    finally:
        conn.close()
    page = admin.get("/").get_data(as_text=True)
    assert "أجهزة في الصيانة" in page
    assert "عهد لم تُسلَّم" in page
    assert f'<span class="stat-value">{expected_repair}</span>' in page
    assert f'<span class="stat-value">{expected_open_handover}</span>' in page


def test_a_handed_over_device_stops_counting(admin, app):
    conn = connect(app)
    try:
        conn.execute(
            """UPDATE assets SET handover_state = 'received'
               WHERE id IN (SELECT id FROM assets WHERE employee_id IS NOT NULL)"""
        )
        conn.commit()
        page = admin.get("/").get_data(as_text=True)
    finally:
        conn.close()
    assert "عهد لم تُسلَّم" in page
    assert '<span class="stat-value">0</span>' in page


# ---------------------------------------------------------------------- badge
def badge_count(page):
    if 'class="nav-badge"' not in page:
        return 0
    return int(page.split('class="nav-badge"', 1)[1].split(">", 1)[1].split("<", 1)[0].strip())


def test_the_tickets_badge_counts_new_tickets(admin, public):
    before = badge_count(admin.get("/").get_data(as_text=True))
    new_request(public)
    after = badge_count(admin.get("/").get_data(as_text=True))
    assert after == before + 1


def test_the_badge_disappears_when_nothing_is_new(admin, app):
    conn = connect(app)
    try:
        conn.execute("UPDATE tickets SET status = 'closed' WHERE status = 'new'")
        conn.commit()
    finally:
        conn.close()
    assert badge_count(admin.get("/").get_data(as_text=True)) == 0


# ------------------------------------------------------------------- settings
def test_the_settings_page_is_for_the_admin(admin, app):
    assert admin.get("/settings/notifications").status_code == 200
    client = app.test_client()
    client.post("/login", data={"username": "technician", "password": "tech123"})
    assert client.get("/settings/notifications").status_code == 403


def test_saving_keeps_the_token_but_never_shows_it_again(admin, app):
    admin.post(
        "/settings/notifications",
        data={"token": "123456789:AAF-secret-token-value", "chat": "987654321", "enabled": "1"},
        follow_redirects=True,
    )
    info = notify.get(connect(app))
    assert info["token"] == "123456789:AAF-secret-token-value"
    assert info["chat"] == "987654321"
    assert info["enabled"] is True

    page = admin.get("/settings/notifications").get_data(as_text=True)
    assert "AAF-secret-token-value" not in page
    assert info["token_hint"] in page


def test_an_empty_token_field_keeps_the_stored_one(admin, app):
    admin.post(
        "/settings/notifications",
        data={"token": "123456789:AAF-secret", "chat": "1", "enabled": "1"},
        follow_redirects=True,
    )
    admin.post(
        "/settings/notifications",
        data={"token": "", "chat": "2", "enabled": "1"},
        follow_redirects=True,
    )
    info = notify.get(connect(app))
    assert info["token"] == "123456789:AAF-secret"
    assert info["chat"] == "2"


def test_clearing_switches_everything_off(admin, app):
    admin.post(
        "/settings/notifications",
        data={"token": "123456789:AAF", "chat": "5", "enabled": "1"},
        follow_redirects=True,
    )
    admin.post("/settings/notifications", data={"action": "clear"}, follow_redirects=True)
    info = notify.get(connect(app))
    assert info["token"] == "" and info["chat"] == "" and info["enabled"] is False


# ---------------------------------------------------------------------- alert
def test_nothing_is_sent_when_the_channel_is_not_configured(public, app, monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "send", lambda *a, **k: calls.append(a) or (True, "ok"))
    assert new_request(public).status_code == 200
    time.sleep(0.2)
    assert calls == []
    conn = connect(app)
    try:
        assert conn.execute("SELECT COUNT(*) AS n FROM tickets WHERE source='portal'").fetchone()["n"] == 1
    finally:
        conn.close()


def test_a_new_public_request_sends_the_alert(public, app, monkeypatch):
    calls = []
    monkeypatch.setattr(
        notify, "send", lambda token, chat, text, **k: calls.append((token, chat, text)) or (True, "ok")
    )
    conn = connect(app)
    try:
        notify.save(conn, "123:AAF", "42", True)
    finally:
        conn.close()

    new_request(public)
    assert wait_for(calls), "the alert should have been sent in the background"
    token, chat, text = calls[0]
    assert (token, chat) == ("123:AAF", "42")
    assert "تذكرة جديدة" in text
    assert "منى إبراهيم" in text
    assert "PC-022" in text


def test_a_disabled_channel_stays_quiet(public, app, monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "send", lambda *a, **k: calls.append(a) or (True, "ok"))
    conn = connect(app)
    try:
        notify.save(conn, "123:AAF", "42", False)
    finally:
        conn.close()
    new_request(public)
    time.sleep(0.2)
    assert calls == []


def test_a_broken_channel_never_costs_the_ticket(public, app, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("telegram is down")

    monkeypatch.setattr(notify, "send", explode)
    conn = connect(app)
    try:
        notify.save(conn, "123:AAF", "42", True)
    finally:
        conn.close()

    response = new_request(public, name="سارة حسن")
    assert response.status_code == 200
    assert "HD-" in response.get_data(as_text=True)
    time.sleep(0.2)
    conn = connect(app)
    try:
        assert conn.execute("SELECT COUNT(*) AS n FROM tickets WHERE source='portal'").fetchone()["n"] == 1
    finally:
        conn.close()


def test_the_test_button_reports_both_outcomes(admin, app, monkeypatch):
    page = admin.post(
        "/settings/notifications", data={"action": "test"}, follow_redirects=True
    ).get_data(as_text=True)
    assert "اكتب توكن البوت ومعرّف المحادثة الأول" in page

    monkeypatch.setattr(notify, "send", lambda *a, **k: (True, "تم الإرسال"))
    admin.post(
        "/settings/notifications",
        data={"token": "1:AAF", "chat": "9", "enabled": "1"},
        follow_redirects=True,
    )
    page = admin.post(
        "/settings/notifications", data={"action": "test"}, follow_redirects=True
    ).get_data(as_text=True)
    assert "تم الإرسال" in page


def test_send_refuses_an_unconfigured_channel():
    ok, detail = notify.send("", "", "x")
    assert ok is False and detail


def test_the_message_carries_the_ticket_lines():
    text = notify.request_message(
        {"ref": "HD-1050", "subject": "الطابعة لا تعمل", "name": "منى إبراهيم",
         "department": "الموارد البشرية", "device": "PC-022", "due": "2026-12-21 10:00"}
    )
    for part in ("HD-1050", "الطابعة لا تعمل", "منى إبراهيم", "الموارد البشرية", "PC-022", "2026-12-21 10:00"):
        assert part in text
