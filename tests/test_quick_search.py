"""The header quick search.

One box that finds a device by its code, its serial or its name, an employee by
name or department, and a ticket by its number - grouped, capped, and matching
the way people actually type Arabic (أحمد for احمد, no diacritics).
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
def client(app):
    client = app.test_client()
    client.post("/login", data={"username": "admin", "password": "admin123"})
    return client


def connect(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def search(client, query):
    response = client.get("/api/search", query_string={"q": query})
    assert response.status_code == 200
    return response.get_json()["groups"]


def group(groups, type_):
    for entry in groups:
        if entry["type"] == type_:
            return entry
    return None


def test_the_search_needs_a_login(app):
    response = app.test_client().get("/api/search", query_string={"q": "AST"})
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_an_empty_query_returns_nothing(client):
    assert search(client, "") == []
    assert search(client, "   ") == []


def test_a_device_is_found_by_its_code_serial_and_name(app, client):
    conn = connect(app)
    try:
        item = conn.execute("SELECT * FROM assets ORDER BY id LIMIT 1").fetchone()
    finally:
        conn.close()

    by_tag = group(search(client, item["asset_tag"]), "asset")
    assert by_tag is not None
    assert by_tag["items"][0]["url"] == f"/assets/{item['id']}"
    assert item["asset_tag"] in by_tag["items"][0]["title"]

    conn = connect(app)
    try:
        conn.execute(
            "UPDATE assets SET serial = ? WHERE id = ?", ("SN-QUICK-1", item["id"])
        )
        conn.commit()
    finally:
        conn.close()
    by_serial = group(search(client, "SN-QUICK-1"), "asset")
    assert by_serial is not None
    assert by_serial["items"][0]["url"] == f"/assets/{item['id']}"


def test_an_employee_is_found_the_way_people_type_arabic(app, client):
    conn = connect(app)
    try:
        employee = conn.execute("SELECT id FROM employees ORDER BY id LIMIT 1").fetchone()
        conn.execute(
            "UPDATE employees SET full_name = ? WHERE id = ?",
            ("أحمد محمود السيد", employee["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    for typed in ("أحمد", "احمد", "السيد"):
        found = group(search(client, typed), "employee")
        assert found is not None, typed
        assert any(item["url"] == f"/employees/{employee['id']}" for item in found["items"])


def test_a_ticket_is_found_by_its_number(client):
    conn = connect(client.application)
    try:
        ticket = conn.execute("SELECT * FROM tickets ORDER BY id LIMIT 1").fetchone()
    finally:
        conn.close()

    found = group(search(client, ticket["ref"]), "ticket")
    assert found is not None
    assert found["items"][0]["url"] == f"/tickets/{ticket['id']}"


def test_each_group_is_capped(client):
    found = group(search(client, "AST"), "asset")
    assert found is not None
    assert len(found["items"]) <= 5


def test_wildcards_are_not_a_query(client):
    assert search(client, "%") == []
    assert search(client, "_") == []


def test_the_box_is_on_every_page(app, client):
    for path in ("/", "/assets", "/tickets", "/employees"):
        page = client.get(path).get_data(as_text=True)
        assert 'id="quick-search-input"' in page, path
        assert "quick-search.js" in page, path
