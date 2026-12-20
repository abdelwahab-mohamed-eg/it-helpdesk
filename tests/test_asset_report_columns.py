"""The printable device register: which columns it carries, and which it must not.

The register is the sheet that goes to management, so it holds what a reader
needs to answer "who holds what" - and not the bookkeeping columns that made it
hard to read on A4 landscape.
"""

import os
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


def headers(page):
    """The device table's header cells, in order."""
    import re

    table = page.split('<table class="rep">', 1)[1].split("</table>", 1)[0]
    return re.findall(r"<th>(.*?)</th>", table, re.S)


def test_the_register_drops_the_three_bookkeeping_columns(admin):
    page = admin.get("/assets/export/print").get_data(as_text=True)
    found = headers(page)
    assert found, "the device table must still be there"
    assert "تاريخ التسليم / الحالة" not in found
    assert "أضيف في" not in found
    assert "آخر تعديل" not in found


def test_the_register_still_says_who_holds_what(admin):
    page = admin.get("/assets/export/print").get_data(as_text=True)
    found = headers(page)
    assert "الموظف / الإدارة" in found
    # the device's own status is not the handover state, so it stays
    assert "الحالة" in found
    assert "كود الجهاز" in found
    assert "اسم الجهاز" in found


def test_the_column_widths_still_add_up_to_the_page(admin):
    """A4 landscape is 297mm with 7mm margins on each side: 283mm of table."""
    import re

    page = admin.get("/assets/export/print").get_data(as_text=True)
    table = page.split('<table class="rep">', 1)[1]
    group = table.split("</colgroup>", 1)[0]
    widths = [float(w) for w in re.findall(r'width: ([\d.]+)mm', group)]
    assert len(widths) == len(headers(page))
    assert 270 <= sum(widths) <= 283


def test_the_disks_report_carries_no_bookkeeping_columns_either(admin):
    page = admin.get("/disks/print").get_data(as_text=True)
    assert "أضيف في" not in page
    assert "آخر تعديل" not in page
    assert "تاريخ التسليم" not in page


def test_the_device_page_keeps_the_values_the_register_dropped(admin, app):
    """Dropping a column from the report must not drop it from the app."""
    import sqlite3

    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    asset_id = conn.execute(
        "SELECT id FROM assets WHERE employee_id IS NOT NULL ORDER BY id LIMIT 1"
    ).fetchone()["id"]
    conn.close()
    page = admin.get(f"/assets/{asset_id}").get_data(as_text=True)
    # the handover panel is still on the device page
    assert "حالة التسليم" in page or "تم التسليم" in page or "لم يتم التسليم" in page
