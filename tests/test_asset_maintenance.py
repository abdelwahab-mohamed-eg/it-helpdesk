"""The maintenance log on a device: adding, editing, deleting and the two numbers.

A repair log is only worth keeping if it is quick to write and hard to get
wrong, so the tests cover the defaults (today's date, the signed-in technician),
the money rules (zero is a real number, text is not), and the fact that a
technician can record work but only an admin can rewrite history.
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
    conn = connect(app)
    try:
        row = conn.execute(
            "SELECT * FROM assets WHERE employee_id IS NOT NULL ORDER BY id LIMIT 1"
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def add(client, asset_id, **fields):
    data = {
        "performed_at": "",
        "kind": "repair",
        "description": "غيّرت البطارية والجهاز رجع شغال",
        "part": "بطارية",
        "cost": "250",
        "performed_by": "",
    }
    data.update(fields)
    return client.post(
        f"/assets/{asset_id}/maintenance", data=data, follow_redirects=True
    )


def entries(app, asset_id):
    conn = connect(app)
    try:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM asset_maintenance WHERE asset_id = ? ORDER BY performed_at DESC, id DESC",
                (asset_id,),
            )
        ]
    finally:
        conn.close()


def test_the_device_page_has_an_empty_log_to_begin_with(admin, app):
    asset = device(app)
    page = admin.get(f"/assets/{asset['id']}").get_data(as_text=True)
    assert "سجل الصيانة" in page
    assert "مفيش صيانة مسجلة للجهاز ده" in page
    assert 'id="m-desc"' in page  # the add form is there


def test_adding_an_entry_takes_the_defaults_from_the_session(admin, app):
    asset = device(app)
    response = add(admin, asset["id"], performed_at="", performed_by="", cost="")
    assert "اتسجلت في سجل الصيانة" in response.get_data(as_text=True)

    rows = entries(app, asset["id"])
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "repair"
    assert row["performed_by"] == "مدير النظام"  # the signed-in admin
    assert row["cost"] is None  # not recorded, not zero
    assert row["performed_at"]  # defaults to today
    assert row["created_by"] is not None


def test_zero_is_a_real_cost(admin, app):
    asset = device(app)
    add(admin, asset["id"], cost="0")
    assert entries(app, asset["id"])[0]["cost"] == 0
    page = admin.get(f"/assets/{asset['id']}").get_data(as_text=True)
    assert "0 ج.م" in page


def test_the_count_the_total_and_the_last_date_reach_the_header(admin, app):
    asset = device(app)
    add(admin, asset["id"], performed_at="2026-12-01", cost="250")
    add(admin, asset["id"], performed_at="2026-12-10", cost="1200.5", kind="part")
    page = admin.get(f"/assets/{asset['id']}").get_data(as_text=True)
    assert "1,450.50 ج.م" in page  # the total, with the fraction kept
    assert "2026-12-10" in page  # the last date, in the header
    assert '<span class="count-pill">2</span>' in page


def test_the_newest_entry_comes_first(admin, app):
    asset = device(app)
    add(admin, asset["id"], performed_at="2026-11-01", description="فحص أول")
    add(admin, asset["id"], performed_at="2026-12-15", description="فحص تاني")
    page = admin.get(f"/assets/{asset['id']}").get_data(as_text=True)
    assert page.index("فحص تاني") < page.index("فحص أول")


def test_a_bad_cost_or_a_missing_description_is_refused(admin, app):
    asset = device(app)
    response = add(admin, asset["id"], cost="مش رقم")
    assert "التكلفة لازم تكون رقم" in response.get_data(as_text=True)

    response = add(admin, asset["id"], cost="-5")
    assert "مش ممكن تكون بالسالب" in response.get_data(as_text=True)

    response = add(admin, asset["id"], description="   ")
    assert "اكتب عملت إيه في الجهاز" in response.get_data(as_text=True)

    response = add(admin, asset["id"], kind="magic")
    assert "نوع الشغل مش معروف" in response.get_data(as_text=True)

    assert entries(app, asset["id"]) == []


def test_a_technician_records_work_but_cannot_rewrite_it(technician, app):
    asset = device(app)
    add(technician, asset["id"], performed_by="")
    rows = entries(app, asset["id"])
    assert len(rows) == 1
    assert rows[0]["performed_by"] == "محمود سامي"  # the technician's own name

    assert technician.post(
        f"/maintenance/{rows[0]['id']}/edit",
        data={"kind": "repair", "description": "تغيير", "performed_at": ""},
    ).status_code == 403
    assert technician.post(f"/maintenance/{rows[0]['id']}/delete").status_code == 403
    assert len(entries(app, asset["id"])) == 1


def test_an_admin_edits_an_entry(admin, app):
    asset = device(app)
    add(admin, asset["id"], cost="100", description="تنظيف")
    row = entries(app, asset["id"])[0]

    response = admin.post(
        f"/maintenance/{row['id']}/edit",
        data={
            "performed_at": "2026-12-05",
            "kind": "inspection",
            "description": "تنظيف وفحص كامل",
            "part": "",
            "cost": "75.5",
            "performed_by": "م. محمد أحمد",
        },
        follow_redirects=True,
    )
    assert "اتعدلت في سجل الصيانة" in response.get_data(as_text=True)
    updated = entries(app, asset["id"])[0]
    assert updated["kind"] == "inspection"
    assert updated["description"] == "تنظيف وفحص كامل"
    assert updated["cost"] == 75.5
    assert updated["performed_by"] == "م. محمد أحمد"
    assert updated["performed_at"] == "2026-12-05"
    assert updated["updated_at"] >= updated["created_at"]


def test_the_edit_form_is_prefilled_on_the_device_page(admin, app):
    asset = device(app)
    add(admin, asset["id"], description="تغيير مروحة")
    row = entries(app, asset["id"])[0]
    page = admin.get(f"/assets/{asset['id']}?edit={row['id']}").get_data(as_text=True)
    assert "حفظ التعديل" in page
    assert "تغيير مروحة" in page
    # a technician does not get the edit form, even with the parameter
    client = app.test_client()
    client.post("/login", data={"username": "technician", "password": "tech123"})
    page = client.get(f"/assets/{asset['id']}?edit={row['id']}").get_data(as_text=True)
    assert "حفظ التعديل" not in page


def test_an_admin_deletes_an_entry(admin, app):
    asset = device(app)
    add(admin, asset["id"])
    row = entries(app, asset["id"])[0]
    response = admin.post(f"/maintenance/{row['id']}/delete", follow_redirects=True)
    assert "اتمسحت من سجل الصيانة" in response.get_data(as_text=True)
    assert entries(app, asset["id"]) == []


def test_an_entry_can_point_at_the_open_ticket_for_that_device(admin, app):
    asset = device(app)
    conn = connect(app)
    try:
        cur = conn.execute(
            """INSERT INTO tickets (ref, subject, description, category, priority, status,
                                    created_at, updated_at, sla_due_at, device_label, source)
               VALUES ('HD-9001', 'الجهاز بيسخن', 'بيسخن', 'hardware', 'high', 'in_progress',
                       '2026-12-20 09:00:00', '2026-12-20 09:00:00', '2026-12-20 17:00:00', ?, 'staff')""",
            (asset["asset_tag"],),
        )
        ticket_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    page = admin.get(f"/assets/{asset['id']}").get_data(as_text=True)
    assert "HD-9001" in page  # offered in the form

    add(admin, asset["id"], ticket_id=str(ticket_id))
    row = entries(app, asset["id"])[0]
    assert row["ticket_id"] == ticket_id
    page = admin.get(f"/assets/{asset['id']}").get_data(as_text=True)
    assert f"/tickets/{ticket_id}" in page


def test_a_ticket_for_another_device_or_a_closed_one_is_ignored(admin, app):
    asset = device(app)
    conn = connect(app)
    try:
        cur = conn.execute(
            """INSERT INTO tickets (ref, subject, description, category, priority, status,
                                    created_at, updated_at, sla_due_at, device_label, source)
               VALUES ('HD-9002', 'حاجة تانية', 'وصف', 'other', 'low', 'closed',
                       '2026-12-01 09:00:00', '2026-12-01 09:00:00', '2026-12-04 09:00:00',
                       ?, 'staff')""",
            (asset["asset_tag"],),
        )
        closed_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    add(admin, asset["id"], ticket_id=str(closed_id))
    assert entries(app, asset["id"])[0]["ticket_id"] is None


def test_deleting_the_device_takes_its_log_with_it(admin, app):
    asset = device(app)
    add(admin, asset["id"])
    # through the app, so the connection carries PRAGMA foreign_keys = ON
    admin.post(f"/assets/{asset['id']}/delete", follow_redirects=True)
    conn = connect(app)
    try:
        left = conn.execute(
            "SELECT COUNT(*) AS n FROM asset_maintenance WHERE asset_id = ?", (asset["id"],)
        ).fetchone()["n"]
    finally:
        conn.close()
    assert left == 0
