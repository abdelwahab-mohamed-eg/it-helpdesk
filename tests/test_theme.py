"""Tests for the light/dark theme.

    pip install -r requirements-dev.txt
    pytest -q

The choice is a column on the user row, so what is checked here is the whole
round trip: a page renders in the saved theme, saving it sticks, it survives a
logout and a fresh session, and a database from before the column existed is
brought up to date without touching its rows.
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
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, username="admin", password="admin123"):
    return client.post("/login", data={"username": username, "password": password})


def theme_column(app, username="admin"):
    conn = db_module.connect(app.config["DATABASE"])
    try:
        row = conn.execute("SELECT theme FROM users WHERE username = ?", (username,)).fetchone()
        return row["theme"]
    finally:
        conn.close()


def test_a_page_renders_in_light_until_a_choice_is_saved(client):
    login(client)
    body = client.get("/").get_data(as_text=True)
    assert 'data-theme="light"' in body
    assert 'data-theme-saved="1"' not in body
    assert "css/theme.css" in body
    assert 'class="theme-switch"' in body
    # both halves of the switch are there, with their state announced
    assert 'data-theme-opt="light"' in body
    assert 'data-theme-opt="dark"' in body
    assert re.search(r'data-theme-opt="light"[^>]*aria-pressed="true"', body)
    assert re.search(r'data-theme-opt="dark"[^>]*aria-pressed="false"', body)


def test_saving_dark_repaints_the_next_page_and_is_stored_on_the_user(client, app):
    login(client)
    response = client.post("/theme", json={"theme": "dark"})
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "theme": "dark"}
    assert theme_column(app) == "dark"

    body = client.get("/").get_data(as_text=True)
    assert 'data-theme="dark"' in body
    assert 'data-theme-saved="1"' in body
    assert re.search(r'data-theme-opt="dark"[^>]*aria-pressed="true"', body)
    assert re.search(r'data-theme-opt="light"[^>]*aria-pressed="false"', body)


def test_the_choice_survives_a_logout_and_a_new_session(client, app):
    login(client)
    client.post("/theme", json={"theme": "dark"})
    client.post("/logout")

    # a brand-new browser: no cookie, no localStorage, only the account
    other = app.test_client()
    login(other)
    body = other.get("/").get_data(as_text=True)
    assert 'data-theme="dark"' in body
    assert theme_column(app) == "dark"


def test_switching_back_to_light_is_saved_too(client, app):
    login(client)
    client.post("/theme", json={"theme": "dark"})
    client.post("/theme", json={"theme": "light"})
    assert theme_column(app) == "light"
    assert 'data-theme="light"' in client.get("/tickets").get_data(as_text=True)


def test_a_value_the_app_does_not_know_is_refused(client, app):
    login(client)
    response = client.post("/theme", json={"theme": "neon"})
    assert response.status_code == 400
    assert theme_column(app) is None
    assert 'data-theme="light"' in client.get("/").get_data(as_text=True)


def test_saving_a_theme_needs_a_login(client):
    response = client.post("/theme", json={"theme": "dark"})
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_the_login_page_has_no_switch_and_stays_dark(client):
    body = client.get("/login").get_data(as_text=True)
    assert "theme-switch" not in body
    assert 'class="auth"' in body


def test_every_page_carries_the_theme_and_the_switch(client):
    login(client)
    client.post("/theme", json={"theme": "dark"})
    for path in ("/", "/tickets", "/tickets/1", "/tickets/new", "/assets", "/assets/1",
                 "/employees", "/employees/1", "/users", "/activity", "/disks",
                 "/profile", "/settings/notifications", "/settings/reports"):
        body = client.get(path).get_data(as_text=True)
        assert 'data-theme="dark"' in body, path
        assert 'class="theme-switch"' in body, path
        assert "css/theme.css" in body, path


def test_the_404_page_is_themed_too(client):
    login(client)
    client.post("/theme", json={"theme": "dark"})
    body = client.get("/no-such-page").get_data(as_text=True)
    assert 'data-theme="dark"' in body


def test_migration_adds_the_theme_column_to_an_existing_database(tmp_path):
    """A database from before the switch must survive the upgrade."""
    path = str(tmp_path / "old.db")
    conn = db_module.connect(path)
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO users (username, full_name, password_hash, role, created_at)
        VALUES ('admin', 'مدير النظام', 'x', 'admin', '2026-12-01 09:00:00');
        """
    )
    conn.commit()
    conn.close()

    added = db_module.migrate(path)
    assert "users.theme" in added

    conn = db_module.connect(path)
    row = conn.execute("SELECT * FROM users WHERE username = 'admin'").fetchone()
    assert row["full_name"] == "مدير النظام"   # the old row is untouched
    assert row["theme"] is None                 # and has no choice yet
    conn.close()

    # running it again is a no-op
    assert db_module.migrate(path) == []
