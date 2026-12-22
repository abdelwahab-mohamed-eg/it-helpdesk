"""The «إجمالي الهاردات» figure must be the machine, not one partition.

The agent sends the C: size as disk_gb (older builds still do), and separately
the physical disks. The report, the asset page, the Excel export and the
handover receipt all have to show the same capacity for the same machine, and a
machine that only ever reported C: has to say so.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app, device_capacity  # noqa: E402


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


def post_machine(app, machine):
    conn = db_module.connect(app.config["DATABASE"])
    try:
        token = db_module.agent_token(conn)
    finally:
        conn.close()
    response = app.test_client().post(
        "/api/asset/report", json=machine, headers={"X-Asset-Token": token}
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()["asset_id"]


TWO_DISKS = {
    "hostname": "PC-TWO", "serial": "SN-TWO", "chassis_type": 3, "cpu": "i7",
    "ram_gb": 16, "disk_gb": 237,
    "disks": [
        {"index": 0, "model": "Samsung SSD 870", "interface": "SCSI", "media_type": "SSD", "size_gb": 476.9},
        {"index": 1, "model": "WDC WD10EZEX", "interface": "SCSI", "media_type": "HDD", "size_gb": 931.5},
    ],
    "volumes": [
        {"letter": "C:", "label": "OS", "filesystem": "NTFS", "size_gb": 237.0, "free_gb": 40.0, "disk_index": 0},
    ],
}

C_ONLY = {
    "hostname": "PC-C", "serial": "SN-C", "chassis_type": 3, "cpu": "i5",
    "ram_gb": 8, "disk_gb": 99,
}


def flat(html):
    return " ".join(html.split())


# --------------------------------------------------------------------------- #
# The rule
# --------------------------------------------------------------------------- #
def test_disks_win_over_the_system_drive():
    assert device_capacity({"capacity": 1408.4, "partitions": 1409.0}, {"disk_gb": 237}) == (
        1408.4,
        "disks",
    )


def test_volumes_answer_when_no_disk_was_reported():
    assert device_capacity({"partitions": 476.0}, {"disk_gb": 237}) == (476.0, "partitions")


def test_the_system_drive_is_the_last_resort_and_says_so():
    assert device_capacity({}, {"disk_gb": 99}) == (99.0, "system_drive")


def test_nothing_known_is_nothing():
    assert device_capacity({}, {"disk_gb": None}) == (None, None)


# --------------------------------------------------------------------------- #
# The four places agree
# --------------------------------------------------------------------------- #
def test_report_and_asset_page_show_the_whole_capacity(client, app):
    asset_id = post_machine(app, TWO_DISKS)

    html = client.get("/assets/export/print?q=PC-TWO").get_data(as_text=True)
    report = flat(html)
    assert "1.41 TB" in report          # the machine: 476.9 + 931.5
    assert "477 GB" in report           # the first disk, in the section below
    assert "932 GB" in report           # the second disk

    # the device row itself must carry the machine total, not the C: figure
    row = html.split("PC-TWO</td>")[1].split("</tr>")[0]
    assert "1.41 TB" in row
    assert "237 GB" not in row

    page = flat(client.get(f"/assets/{asset_id}").get_data(as_text=True))
    assert "إجمالي الهاردات" in page
    assert "1.41 TB" in page


def test_a_c_only_machine_is_marked_and_explained(client, app):
    asset_id = post_machine(app, C_ONLY)

    report = client.get("/assets/export/print?q=PC-C").get_data(as_text=True)
    assert "99 GB" in report
    assert 'class="c-mark"' in report
    assert "مابلّغش عن هارداته الفيزيكال" in flat(report)

    page = flat(client.get(f"/assets/{asset_id}").get_data(as_text=True))
    assert "99 GB" in page
    assert "مساحة قرص C: بس" in page


def test_a_machine_with_no_hardware_shows_a_dash(client, app):
    post_machine(app, {"hostname": "PC-NONE", "serial": "SN-NONE", "chassis_type": 3})
    report = client.get("/assets/export/print?q=PC-NONE").get_data(as_text=True)
    assert "—" in report
    assert 'class="c-mark"' not in report


def test_excel_and_receipt_use_the_same_capacity(client, app):
    asset_id = post_machine(app, TWO_DISKS)

    book = client.get("/assets/export.xlsx?q=PC-TWO")
    assert book.status_code == 200
    import io

    import openpyxl

    sheet = openpyxl.load_workbook(io.BytesIO(book.data)).active
    rows = list(sheet.iter_rows(values_only=True))
    header = rows[0]
    column = [i for i, name in enumerate(header) if name and "سعة الهاردات" in str(name)][0]
    values = [row[column] for row in rows[1:] if row[0] == "PC-TWO"]
    assert values == [1408.4]

    # the receipt only prints for a device that is linked to an employee
    conn = db_module.connect(app.config["DATABASE"])
    try:
        employee = conn.execute("SELECT id FROM employees ORDER BY id LIMIT 1").fetchone()
        conn.execute(
            "UPDATE assets SET employee_id = ? WHERE id = ?", (employee["id"], asset_id)
        )
        conn.commit()
    finally:
        conn.close()

    receipt = flat(client.get(f"/assets/{asset_id}/receipt").get_data(as_text=True))
    assert "1.41 TB" in receipt
