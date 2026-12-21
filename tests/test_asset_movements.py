"""Where a device has been: the movement log on the device page.

A movement is only useful if it does what it says, so the tests cover the two
things it has to get right: the log keeps a readable snapshot of both ends, and
adding an entry actually moves the device (its branch and the person holding
it). Editing is an admin tool, and only the newest line describes where the
device is now, so only that one may move it again.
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


def device(app):
    """A device that is with an employee, so a move has something to change."""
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


def movements(app, asset_id):
    conn = connect(app)
    try:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM asset_movements WHERE asset_id = ? ORDER BY id",
                (asset_id,),
            ).fetchall()
        ]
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


def other_employee(app, not_id):
    conn = connect(app)
    try:
        row = conn.execute(
            "SELECT * FROM employees WHERE id <> ? ORDER BY id LIMIT 1", (not_id,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def post_move(client, asset_id, **overrides):
    data = {"moved_at": "", "reason": "transfer", "from_label": "", "to_branch": "", "to_employee_id": "", "note": ""}
    data.update(overrides)
    return client.post(f"/assets/{asset_id}/movements", data=data)


def test_adding_a_movement_moves_the_device(app, admin):
    item = device(app)
    employee = other_employee(app, item["employee_id"])

    response = post_move(
        admin,
        item["id"],
        reason="transfer",
        to_branch="الفرع الثاني - الدور الأرضي",
        to_employee_id=str(employee["id"]),
        note="نقل مع الموظف",
    )
    assert response.status_code == 302

    rows = movements(app, item["id"])
    assert len(rows) == 1
    assert rows[0]["reason"] == "transfer"
    assert rows[0]["to_branch"] == "الفرع الثاني - الدور الأرضي"
    assert rows[0]["to_employee_id"] == employee["id"]
    assert rows[0]["note"] == "نقل مع الموظف"
    assert employee["full_name"] in rows[0]["to_label"]
    assert item["location"] in rows[0]["from_label"]

    moved = asset_row(app, item["id"])
    assert moved["location"] == "الفرع الثاني - الدور الأرضي"
    assert moved["employee_id"] == employee["id"]


def test_the_date_defaults_to_today_and_from_is_the_current_state(app, admin):
    from app import now

    item = device(app)
    post_move(admin, item["id"], to_branch="الفرع الأول - الدور الأول")

    row = movements(app, item["id"])[0]
    assert row["moved_at"] == now().date().isoformat()
    assert row["from_label"] == f"{item['location']} · {item['employee_name']}"


def test_a_person_brings_their_branch_when_none_is_typed(app, admin):
    item = device(app)
    employee = other_employee(app, item["employee_id"])
    conn = connect(app)
    try:
        conn.execute(
            "UPDATE employees SET branch = ? WHERE id = ?",
            ("الفرع الثالث - الدور الثاني", employee["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    post_move(admin, item["id"], to_employee_id=str(employee["id"]))

    row = movements(app, item["id"])[0]
    assert row["to_branch"] == "الفرع الثالث - الدور الثاني"
    assert asset_row(app, item["id"])["location"] == "الفرع الثالث - الدور الثاني"


def test_only_a_branch_keeps_the_holder(app, admin):
    item = device(app)
    post_move(admin, item["id"], to_branch="الفرع الأول - الدور الأول")

    moved = asset_row(app, item["id"])
    assert moved["location"] == "الفرع الأول - الدور الأول"
    assert moved["employee_id"] == item["employee_id"]


def test_a_device_can_be_taken_off_its_holder(app, admin):
    item = device(app)
    post_move(admin, item["id"], reason="repair", to_branch="ورشة الصيانة", to_employee_id="none")

    moved = asset_row(app, item["id"])
    assert moved["employee_id"] is None
    assert moved["location"] == "ورشة الصيانة"
    assert movements(app, item["id"])[0]["to_employee_id"] is None


def test_a_move_that_changes_nothing_is_refused(app, admin):
    item = device(app)
    response = post_move(admin, item["id"], to_employee_id="")
    assert response.status_code == 302
    assert movements(app, item["id"]) == []
    assert asset_row(app, item["id"])["location"] == item["location"]


def test_a_note_alone_is_enough(app, admin):
    item = device(app)
    post_move(admin, item["id"], note="اتفتح للتأكد من البيانات")
    assert len(movements(app, item["id"])) == 1


def test_an_unknown_reason_is_refused(app, admin):
    item = device(app)
    post_move(admin, item["id"], reason="stolen", to_branch="الفرع الأول - الدور الأول")
    assert movements(app, item["id"]) == []


def test_an_unknown_employee_is_refused(app, admin):
    item = device(app)
    post_move(admin, item["id"], to_employee_id="999999")
    assert movements(app, item["id"]) == []


def test_a_technician_can_add_but_not_rewrite(app, technician):
    item = device(app)
    post_move(technician, item["id"], to_branch="الفرع الأول - الدور الأول")
    entry = movements(app, item["id"])[0]

    edit = technician.post(
        f"/movements/{entry['id']}/edit",
        data={"moved_at": entry["moved_at"], "reason": "other", "from_label": "x", "to_branch": "y"},
    )
    delete = technician.post(f"/movements/{entry['id']}/delete")
    assert edit.status_code == 403
    assert delete.status_code == 403
    assert len(movements(app, item["id"])) == 1


def test_editing_the_newest_entry_moves_the_device(app, admin):
    item = device(app)
    post_move(admin, item["id"], to_branch="الفرع الأول - الدور الأول")
    post_move(admin, item["id"], to_branch="الفرع الثاني - الدور الأرضي")
    newest = movements(app, item["id"])[-1]

    admin.post(
        f"/movements/{newest['id']}/edit",
        data={
            "moved_at": newest["moved_at"],
            "reason": "transfer",
            "from_label": newest["from_label"],
            "to_branch": "الفرع الثالث - الدور الثاني",
            "to_employee_id": str(item["employee_id"]),
            "note": "الفرع اتغير",
        },
    )

    assert asset_row(app, item["id"])["location"] == "الفرع الثالث - الدور الثاني"
    assert movements(app, item["id"])[-1]["to_branch"] == "الفرع الثالث - الدور الثاني"


def test_editing_an_older_entry_leaves_the_device_where_it_is(app, admin):
    item = device(app)
    post_move(admin, item["id"], to_branch="الفرع الأول - الدور الأول")
    post_move(admin, item["id"], to_branch="الفرع الثاني - الدور الأرضي")
    oldest = movements(app, item["id"])[0]

    admin.post(
        f"/movements/{oldest['id']}/edit",
        data={
            "moved_at": oldest["moved_at"],
            "reason": "transfer",
            "from_label": oldest["from_label"],
            "to_branch": "مكان قديم",
            "to_employee_id": str(item["employee_id"]),
        },
    )

    assert movements(app, item["id"])[0]["to_branch"] == "مكان قديم"
    assert asset_row(app, item["id"])["location"] == "الفرع الثاني - الدور الأرضي"


def test_deleting_an_entry_leaves_the_device_alone(app, admin):
    item = device(app)
    post_move(admin, item["id"], to_branch="الفرع الأول - الدور الأول")
    entry = movements(app, item["id"])[0]

    response = admin.post(f"/movements/{entry['id']}/delete")
    assert response.status_code == 302
    assert movements(app, item["id"]) == []
    assert asset_row(app, item["id"])["location"] == "الفرع الأول - الدور الأول"


def test_the_device_page_lists_the_newest_first(app, admin):
    item = device(app)
    post_move(
        admin, item["id"], moved_at="2026-01-10",
        to_branch="الفرع الأول - الدور الأول", note="حركة قديمة",
    )
    post_move(
        admin, item["id"], moved_at="2026-03-05",
        to_branch="الفرع الثاني - الدور الأرضي", note="حركة جديدة",
    )

    page = admin.get(f"/assets/{item['id']}").get_data(as_text=True)
    assert "حركة الأجهزة" in page
    assert page.index("حركة جديدة") < page.index("حركة قديمة")


def test_deleting_the_device_takes_its_movements_with_it(app, admin):
    item = device(app)
    post_move(admin, item["id"], to_branch="الفرع الأول - الدور الأول")
    assert movements(app, item["id"])

    conn = connect(app)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("DELETE FROM assets WHERE id = ?", (item["id"],))
        conn.commit()
        left = conn.execute(
            "SELECT COUNT(*) FROM asset_movements WHERE asset_id = ?", (item["id"],)
        ).fetchone()[0]
    finally:
        conn.close()
    assert left == 0
