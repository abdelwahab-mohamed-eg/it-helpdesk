"""Tests for استلام العهدة: the device comes back, and an admin can undo it.

The employee brings the device back, so one action has to do four things at
once: take it off the person holding it, move it to the place it came back to,
put it in stock, and write both logs. The undo has to put all of that back
exactly as it was, and only an admin may run it. Everything else recorded about
the device (notes, purchase date, serial, the hardware the agent reported) has
to survive both steps untouched.
"""

import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app, now  # noqa: E402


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


def held_device(app):
    """A device an employee is holding, with a signed handover behind it."""
    conn = connect(app)
    try:
        row = conn.execute(
            """
            SELECT a.*, e.full_name AS employee_name
            FROM assets a JOIN employees e ON e.id = a.employee_id
            WHERE a.employee_id IS NOT NULL ORDER BY a.id LIMIT 1
            """
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def asset_row(app, asset_id):
    conn = connect(app)
    try:
        return dict(
            conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        )
    finally:
        conn.close()


def rows(app, sql, args=()):
    conn = connect(app)
    try:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def returns(app, asset_id):
    return rows(
        app,
        "SELECT * FROM asset_returns WHERE asset_id = ? ORDER BY id",
        (asset_id,),
    )


def movements(app, asset_id):
    return rows(
        app,
        "SELECT * FROM asset_movements WHERE asset_id = ? ORDER BY id",
        (asset_id,),
    )


def activity(app, record_type):
    return rows(
        app,
        "SELECT * FROM activity_log WHERE record_type = ? ORDER BY id",
        (record_type,),
    )


def post_return(client, asset_id, **overrides):
    data = {
        "returned_at": "",
        "returned_by_employee_id": "",
        "returned_by": "",
        "location": "المخزن الرئيسي",
        "condition": "good",
        "note": "",
    }
    data.update(overrides)
    return client.post(f"/assets/{asset_id}/return", data=data)


# --------------------------------------------------------------- the action
def test_the_device_page_offers_the_return_action(admin, app):
    item = held_device(app)
    page = admin.get(f"/assets/{item['id']}").get_data(as_text=True)

    assert "استلام العهدة" in page
    assert f'href="#returns"' in page
    assert f'action="/assets/{item["id"]}/return"' in page
    assert 'name="returned_at"' in page
    assert 'name="returned_by_employee_id"' in page
    assert 'name="location"' in page
    assert 'name="condition"' in page
    assert "تأكيد الاستلام" in page


def test_the_form_names_the_person_holding_it(admin, app):
    item = held_device(app)
    page = admin.get(f"/assets/{item['id']}").get_data(as_text=True)

    # The picker opens on the holder: that is who usually brings it back.
    assert 'selected>' in page
    assert item["employee_name"] in page


def test_the_place_defaults_to_the_store(admin, app):
    item = held_device(app)
    page = admin.get(f"/assets/{item['id']}").get_data(as_text=True)

    assert 'value="المخزن الرئيسي"' in page


# ------------------------------------------------------------------ returning
def test_a_return_moves_the_device_to_the_store(admin, app):
    item = held_device(app)

    response = post_return(
        admin,
        item["id"],
        location="المخزن الرئيسي",
        returned_by_employee_id=str(item["employee_id"]),
        note="الشاشة سليمة",
    )
    assert response.status_code == 302

    after = asset_row(app, item["id"])
    assert after["employee_id"] is None
    assert after["status"] == "in_stock"
    assert after["location"] == "المخزن الرئيسي"
    # The handover is over, so its date and state go with the holder.
    assert after["delivered_at"] is None
    assert after["handover_state"] == "not_received"


def test_the_return_is_recorded_with_its_details(admin, app):
    item = held_device(app)

    post_return(
        admin,
        item["id"],
        returned_at="2026-12-21",
        returned_by_employee_id=str(item["employee_id"]),
        location="مخزن الفرع الأول",
        condition="faulty",
        note="الشاشة فيها خط",
    )

    entry = returns(app, item["id"])[0]
    assert entry["returned_at"] == "2026-12-21"
    assert entry["returned_by"] == item["employee_name"]
    assert entry["returned_by_employee_id"] == item["employee_id"]
    assert entry["location"] == "مخزن الفرع الأول"
    assert entry["condition"] == "faulty"
    assert entry["note"] == "الشاشة فيها خط"
    assert entry["undone_at"] is None


def test_the_date_defaults_to_today(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))

    assert returns(app, item["id"])[0]["returned_at"] == now().date().isoformat()


def test_a_name_typed_by_hand_works_for_someone_not_on_the_list(admin, app):
    item = held_device(app)

    post_return(
        admin,
        item["id"],
        returned_by_employee_id="",
        returned_by="سواق الفرع",
        location="المخزن الرئيسي",
    )

    entry = returns(app, item["id"])[0]
    assert entry["returned_by"] == "سواق الفرع"
    assert entry["returned_by_employee_id"] is None
    assert asset_row(app, item["id"])["employee_id"] is None


def test_a_return_needs_someone_who_brought_it(admin, app):
    item = held_device(app)

    post_return(admin, item["id"], returned_by_employee_id="", returned_by="")

    assert returns(app, item["id"]) == []
    assert asset_row(app, item["id"])["employee_id"] == item["employee_id"]


def test_a_return_needs_a_place(admin, app):
    item = held_device(app)

    post_return(admin, item["id"], location="", returned_by_employee_id=str(item["employee_id"]))

    assert returns(app, item["id"]) == []
    assert asset_row(app, item["id"])["employee_id"] == item["employee_id"]


def test_a_device_nobody_holds_cannot_be_returned(admin, app):
    conn = connect(app)
    try:
        asset_id = conn.execute(
            "SELECT id FROM assets WHERE employee_id IS NULL ORDER BY id LIMIT 1"
        ).fetchone()["id"]
    finally:
        conn.close()

    response = post_return(admin, asset_id, returned_by="أي حد")

    assert response.status_code == 302
    assert returns(app, asset_id) == []


# ------------------------------------------------------------------- the logs
def test_a_return_writes_a_movement_and_an_activity_row(admin, app):
    item = held_device(app)

    post_return(
        admin,
        item["id"],
        returned_at="2026-12-21",
        returned_by_employee_id=str(item["employee_id"]),
        location="المخزن الرئيسي",
        condition="good",
    )

    line = movements(app, item["id"])[-1]
    assert line["reason"] == "returned"
    assert line["moved_at"] == "2026-12-21"
    assert line["from_label"] == f"{item['location']} · {item['employee_name']}"
    assert line["to_label"] == "المخزن الرئيسي"
    assert line["to_branch"] == "المخزن الرئيسي"
    assert line["to_employee_id"] is None
    assert "استلام العهدة" in line["note"]

    logged = activity(app, "return")
    assert len(logged) == 1
    assert logged[0]["action"] == "created"
    assert logged[0]["record_id"] == item["id"]
    assert item["asset_tag"] in logged[0]["record_label"]
    assert logged[0]["user_name"] == "مدير النظام"


def test_nothing_else_about_the_device_is_touched(admin, app):
    item = held_device(app)
    before = asset_row(app, item["id"])

    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    after = asset_row(app, item["id"])

    for field in (
        "asset_tag",
        "name",
        "type",
        "serial",
        "purchase_date",
        "notes",
        "hostname",
        "manufacturer",
        "model",
        "cpu",
        "ram_gb",
        "disk_gb",
        "os_name",
        "ip_address",
        "mac_address",
        "created_at",
    ):
        assert after[field] == before[field], field


# ------------------------------------------------------------------- the undo
def undo(client, return_id):
    return client.post(f"/returns/{return_id}/undo")


def test_the_undo_puts_the_device_back_exactly_as_it_was(admin, app):
    item = held_device(app)
    before = asset_row(app, item["id"])

    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    entry = returns(app, item["id"])[0]
    assert asset_row(app, item["id"])["employee_id"] is None

    response = undo(admin, entry["id"])
    assert response.status_code == 302

    after = asset_row(app, item["id"])
    assert after["employee_id"] == before["employee_id"]
    assert after["location"] == before["location"]
    assert after["status"] == before["status"]
    assert after["delivered_at"] == before["delivered_at"]
    assert after["handover_state"] == before["handover_state"]

    undone = returns(app, item["id"])[0]
    assert undone["undone_at"] is not None
    assert undone["undone_by_name"] == "مدير النظام"


def test_the_undo_writes_a_line_in_the_activity_log(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    entry = returns(app, item["id"])[0]

    undo(admin, entry["id"])

    logged = activity(app, "return")
    assert [row["action"] for row in logged] == ["created", "restored"]
    assert "تراجع" in logged[-1]["record_label"]
    assert logged[-1]["user_name"] == "مدير النظام"
    # The column names what changed, in the app's own words.
    assert logged[-1]["fields"] == "الحالة، الموقع، الحائز"


def test_the_undo_cancels_the_movement_line_but_keeps_it(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    entry = returns(app, item["id"])[0]

    undo(admin, entry["id"])

    line = movements(app, item["id"])[-1]
    assert line["id"] == entry["movement_id"]
    assert line["reversed_at"] is not None
    assert line["reason"] == "returned"


def test_the_undo_is_refused_for_a_technician(technician, app):
    item = held_device(app)
    entry = None
    # The admin records the return, then the technician tries to undo it.
    admin = app.test_client()
    admin.post("/login", data={"username": "admin", "password": "admin123"})
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    entry = returns(app, item["id"])[0]

    response = technician.post(f"/returns/{entry['id']}/undo")

    assert response.status_code == 403
    assert asset_row(app, item["id"])["employee_id"] is None
    assert returns(app, item["id"])[0]["undone_at"] is None
    assert [row["action"] for row in activity(app, "return")] == ["created"]


def test_the_technician_does_not_see_the_undo_button(technician, app):
    item = held_device(app)
    admin = app.test_client()
    admin.post("/login", data={"username": "admin", "password": "admin123"})
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))

    page = technician.get(f"/assets/{item['id']}").get_data(as_text=True)

    assert "استلام العهدة" in page  # the page still tells them what happened
    assert ">تراجع<" not in page


def test_a_second_return_after_an_undo_works(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    first = returns(app, item["id"])[0]
    undo(admin, first["id"])
    assert asset_row(app, item["id"])["employee_id"] == item["employee_id"]

    post_return(
        admin,
        item["id"],
        returned_at="2026-12-22",
        returned_by_employee_id=str(item["employee_id"]),
        location="مخزن الفرع الثاني",
        condition="broken",
    )

    recorded = returns(app, item["id"])
    assert len(recorded) == 2
    assert recorded[-1]["undone_at"] is None
    assert recorded[-1]["returned_at"] == "2026-12-22"
    after = asset_row(app, item["id"])
    assert after["employee_id"] is None
    assert after["location"] == "مخزن الفرع الثاني"
    assert after["status"] == "in_stock"


def test_the_undo_after_a_second_return_restores_the_second_snapshot(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    first = returns(app, item["id"])[0]
    undo(admin, first["id"])
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    second = returns(app, item["id"])[-1]

    undo(admin, second["id"])

    after = asset_row(app, item["id"])
    assert after["employee_id"] == item["employee_id"]
    assert after["status"] == "in_use"


def test_a_return_that_was_already_undone_cannot_be_undone_twice(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    entry = returns(app, item["id"])[0]
    undo(admin, entry["id"])
    stamp = returns(app, item["id"])[0]["undone_at"]

    undo(admin, entry["id"])

    assert returns(app, item["id"])[0]["undone_at"] == stamp
    assert [row["action"] for row in activity(app, "return")] == ["created", "restored"]


def test_an_older_return_cannot_be_undone_over_a_newer_one(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    first = returns(app, item["id"])[0]
    undo(admin, first["id"])
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))
    second = returns(app, item["id"])[-1]

    # The first one was already undone; undo the open one, then try the old id.
    undo(admin, second["id"])
    undo(admin, first["id"])

    assert [row["action"] for row in activity(app, "return")].count("restored") == 2


# ------------------------------------------------------------------- the page
def test_the_page_says_the_device_is_back_in_custody(admin, app):
    item = held_device(app)
    post_return(
        admin,
        item["id"],
        returned_at="2026-12-21",
        returned_by_employee_id=str(item["employee_id"]),
        location="المخزن الرئيسي",
        condition="good",
    )

    page = admin.get(f"/assets/{item['id']}").get_data(as_text=True)

    assert "العهدة اتستلمت في" in page
    assert "2026-12-21" in page
    assert "المخزن الرئيسي" in page
    assert "في المخزن" in page
    # and the device no longer offers a receipt: there is no holder
    assert "إقرار عهدة" not in page


def test_the_page_shows_the_return_in_its_history(admin, app):
    item = held_device(app)
    post_return(
        admin,
        item["id"],
        returned_at="2026-12-21",
        returned_by_employee_id=str(item["employee_id"]),
        note="الشاشة فيها خط",
    )

    page = admin.get(f"/assets/{item['id']}").get_data(as_text=True)

    assert "رجّعها" in page
    assert "الشاشة فيها خط" in page
    assert "آخر استلام" in page


def test_the_page_does_not_claim_custody_after_a_new_holder(admin, app):
    item = held_device(app)
    post_return(admin, item["id"], returned_by_employee_id=str(item["employee_id"]))

    admin.post(
        f"/assets/{item['id']}/assign",
        data={"employee_id": str(item["employee_id"]), "delivered_at": "", "handover_state": "received"},
    )

    page = admin.get(f"/assets/{item['id']}").get_data(as_text=True)
    assert "العهدة اتستلمت في" not in page


# -------------------------------------------------------------- the migration
def test_an_older_database_gets_the_table_and_keeps_its_rows(tmp_path):
    path = str(tmp_path / "old.db")
    seed.seed(path, force=True)
    # A database from before this feature: no returns table, no reversed_at.
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE IF EXISTS asset_returns")
    conn.execute("ALTER TABLE asset_movements DROP COLUMN reversed_at")
    conn.commit()
    before = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    conn.close()

    added = db_module.migrate(path)
    assert "asset_returns" in added
    assert "asset_movements.reversed_at" in added

    # Running it again changes nothing: the migration is additive and safe.
    assert db_module.migrate(path) == []

    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == before
        assert conn.execute("SELECT COUNT(*) FROM asset_returns").fetchone()[0] == 0
    finally:
        conn.close()
