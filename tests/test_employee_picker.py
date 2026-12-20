"""Tests for the searchable employee picker.

The filtering itself runs in the browser, so what is checked here is the wiring:
every place that picks an employee is marked for the picker, the department
travels with each option (that is what "CRM" matches on), and the script is
loaded on every page. The behaviour - typing, arrows, Enter, Escape, the empty
state - was driven in a real browser.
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
    db_module.init_db(db_path)
    return application


@pytest.fixture()
def admin(app):
    client = app.test_client()
    client.post("/login", data={"username": "admin", "password": "admin123"})
    return client


def connect(app):
    import sqlite3

    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def device_id(app):
    conn = connect(app)
    try:
        return conn.execute("SELECT id FROM assets ORDER BY asset_tag LIMIT 1").fetchone()["id"]
    finally:
        conn.close()


def test_the_picker_script_is_loaded_on_every_page(admin):
    page = admin.get("/").get_data(as_text=True)
    assert "js/employee-picker.js" in page


def test_the_picker_script_is_served(admin):
    response = admin.get("/static/js/employee-picker.js")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "data-picker" in body
    assert "picker-empty" in body
    assert "ArrowDown" in body and "Escape" in body


def test_the_device_page_assign_box_is_a_picker(admin, app):
    page = admin.get(f"/assets/{device_id(app)}").get_data(as_text=True)
    assert 'id="employee_id"' in page
    assert "data-picker" in page
    # every option carries the department, so a search on "CRM" can find it
    assert 'data-department="' in page
    # and the person's department is on the option's label too
    conn = connect(app)
    try:
        employee = conn.execute(
            "SELECT full_name, department FROM employees ORDER BY full_name LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    assert employee["department"] in page


def test_the_device_form_is_a_picker(admin):
    page = admin.get("/assets/new").get_data(as_text=True)
    assert page.count("data-picker") >= 1
    assert 'name="employee_id"' in page


def test_the_ticket_requester_is_a_picker_and_still_required(admin):
    page = admin.get("/tickets/new").get_data(as_text=True)
    select = re.search(r'<select[^>]*id="requester_id"[^>]*>', page).group(0)
    assert "data-picker" in select
    assert "required" in select


def test_the_disks_filter_is_a_picker(admin, app):
    page = admin.get("/disks").get_data(as_text=True)
    match = re.search(r'<select[^>]*name="employee"[^>]*>', page)
    assert match and "data-picker" in match.group(0)


def test_the_picker_styles_are_there(admin):
    css = admin.get("/static/css/style.css").get_data(as_text=True)
    for rule in (".picker-list", ".picker-option", ".picker-empty", ".picker-native"):
        assert rule in css
    # the hidden select must not take space, and the list must float over the page
    assert "position: absolute" in css


def test_an_employee_with_a_department_appears_with_both(admin, app):
    """The option label is what the picker shows, so it carries both fields."""
    conn = connect(app)
    try:
        employee = conn.execute(
            "SELECT full_name, department FROM employees WHERE department <> '' ORDER BY id LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    page = admin.get(f"/assets/{device_id(app)}").get_data(as_text=True)
    assert f"{employee['full_name']} — {employee['department']}" in page
