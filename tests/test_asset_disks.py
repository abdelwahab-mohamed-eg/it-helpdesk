"""Tests for the physical disks: grouping, the SSD/HDD field and the fleet page.

A disk is not a partition: a 500 GB drive showing a 476 GB partition is normal,
so each disk keeps its own capacity and its partitions sit under it, and the
fleet page counts the disks themselves. The media type comes from the storage
provider only; when a machine cannot say, the answer is "unknown", never a guess.
"""

import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app, group_disks, parse_disks  # noqa: E402

DISKS = [
    {
        "index": 0,
        "model": "Samsung SSD 870 EVO 500GB",
        "interface": "SATA",
        "media_type": "SSD",
        "size_gb": 465.8,
    },
    {
        "index": 1,
        "model": "Seagate ST1000DM010",
        "interface": "SATA",
        "media_type": "HDD",
        "size_gb": 931.5,
    },
]

VOLUMES = [
    {
        "letter": "C:",
        "label": "Windows",
        "filesystem": "NTFS",
        "size_gb": 465.4,
        "free_gb": 200.0,
        "disk_index": 0,
        "disk_model": "Samsung SSD 870 EVO 500GB",
    },
    {
        "letter": "D:",
        "label": "Data",
        "filesystem": "NTFS",
        "size_gb": 931.5,
        "free_gb": 465.7,
        "disk_index": 1,
        "disk_model": "Seagate ST1000DM010",
    },
]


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
    return app.test_client()


@pytest.fixture()
def admin(client):
    client.post("/login", data={"username": "admin", "password": "admin123"})
    return client


@pytest.fixture()
def token(app):
    conn = db_module.connect(app.config["DATABASE"])
    try:
        return db_module.agent_token(conn)
    finally:
        conn.close()


def report(client, token, hostname="PC-DISK-01", **overrides):
    payload = {
        "hostname": hostname,
        "serial": f"TST-{hostname}",
        "chassis_type": 10,
        "ram_gb": 16.0,
        "disks": DISKS,
        "volumes": VOLUMES,
    }
    payload.update(overrides)
    return client.post("/api/asset/report", json=payload, headers={"X-Asset-Token": token})


def connect(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def asset_id(app, hostname="PC-DISK-01"):
    conn = connect(app)
    try:
        return conn.execute(
            "SELECT id FROM assets WHERE hostname = ?", (hostname,)
        ).fetchone()["id"]
    finally:
        conn.close()


def disks_of(app, hostname="PC-DISK-01"):
    conn = connect(app)
    try:
        return conn.execute(
            "SELECT * FROM asset_disks WHERE asset_id = ? ORDER BY disk_index",
            (asset_id(app, hostname),),
        ).fetchall()
    finally:
        conn.close()


# ------------------------------------------------------------------ storing
def test_each_physical_disk_is_stored_with_its_media_type(client, app, token):
    assert report(client, token).status_code == 200
    rows = disks_of(app)
    assert [row["disk_index"] for row in rows] == [0, 1]
    assert rows[0]["model"] == "Samsung SSD 870 EVO 500GB"
    assert rows[0]["interface"] == "SATA"
    assert rows[0]["media_type"] == "SSD"
    assert rows[0]["size_gb"] == 465.8
    assert rows[1]["media_type"] == "HDD"
    assert rows[1]["size_gb"] == 931.5


def test_a_media_type_it_cannot_name_is_left_unknown(client, app, token):
    report(
        client,
        token,
        disks=[
            {"index": 0, "model": "Some Disk", "interface": "IDE", "media_type": "", "size_gb": 476.0},
            {"index": 1, "model": "Other Disk", "interface": "IDE", "media_type": "Unspecified"},
        ],
    )
    rows = disks_of(app)
    assert [row["media_type"] for row in rows] == [None, None]


def test_parse_disks_keeps_only_ssd_and_hdd():
    parsed = parse_disks(
        [
            {"index": 0, "model": "A", "media_type": "ssd", "size_gb": 100},
            {"index": 1, "model": "B", "media_type": "HDD", "size_gb": 200},
            {"index": 2, "model": "C", "media_type": "nvme", "size_gb": 300},
        ]
    )
    assert [disk["media_type"] for disk in parsed] == ["SSD", "HDD", None]


def test_the_disk_list_is_capped(client, app, token):
    report(
        client,
        token,
        disks=[{"index": index, "model": f"Disk {index}", "size_gb": 10.0} for index in range(20)],
    )
    assert len(disks_of(app)) == 8


def test_a_second_report_replaces_the_disks(client, app, token):
    report(client, token)
    report(client, token, disks=[DISKS[0]])
    assert [row["disk_index"] for row in disks_of(app)] == [0]


def test_an_old_client_without_disks_keeps_what_is_stored(client, app, token):
    report(client, token)
    client.post(
        "/api/asset/report",
        json={"hostname": "PC-DISK-01", "serial": "TST-PC-DISK-01", "ram_gb": 32.0},
        headers={"X-Asset-Token": token},
    )
    assert len(disks_of(app)) == 2


def test_deleting_the_device_deletes_its_disks(admin, app, token):
    report(admin, token)
    target = asset_id(app)
    admin.post(f"/assets/{target}/delete")
    conn = connect(app)
    try:
        left = conn.execute(
            "SELECT COUNT(*) AS n FROM asset_disks WHERE asset_id = ?", (target,)
        ).fetchone()["n"]
    finally:
        conn.close()
    assert left == 0


# ------------------------------------------------------------------ grouping
def test_grouping_puts_each_partition_under_its_disk():
    groups, totals = group_disks(
        [dict(disk) for disk in DISKS], [dict(volume) for volume in VOLUMES]
    )
    assert len(groups) == 2
    assert [group["media_type"] for group in groups] == ["SSD", "HDD"]
    assert [volume["letter"] for volume in groups[0]["volumes"]] == ["C:"]
    assert groups[0]["size_gb"] == 465.8
    assert groups[0]["partition_total"] == 465.4
    assert groups[0]["free_total"] == 200.0
    assert groups[1]["partition_total"] == 931.5
    # The machine is its disks, not the partitions inside them.
    assert totals["capacity"] == 1397.3
    assert totals["partitions"] == 1396.9
    assert totals["free"] == 665.7
    assert totals["disks"] == 2
    assert totals["known_disks"] == 2


def test_one_disk_with_two_partitions_reads_the_same_way():
    groups, totals = group_disks(
        [dict(DISKS[1])],
        [
            dict(VOLUMES[1]),
            {
                "letter": "E:",
                "label": "Archive",
                "filesystem": "NTFS",
                "size_gb": 400.0,
                "free_gb": 100.0,
                "disk_index": 1,
                "disk_model": "Seagate ST1000DM010",
            },
        ],
    )
    assert len(groups) == 1
    assert [volume["letter"] for volume in groups[0]["volumes"]] == ["D:", "E:"]
    assert groups[0]["partition_total"] == 1331.5
    assert totals["capacity"] == 931.5
    assert totals["partitions"] == 1331.5


def test_a_machine_that_never_sent_its_disks_is_grouped_from_its_partitions():
    groups, totals = group_disks([], [dict(volume) for volume in VOLUMES])
    assert len(groups) == 2
    assert [group["known"] for group in groups] == [False, False]
    assert groups[0]["model"] == "Samsung SSD 870 EVO 500GB"  # from the volume itself
    assert groups[0]["size_gb"] is None
    assert groups[0]["media_type"] is None
    assert totals["capacity"] is None
    assert totals["partitions"] == 1396.9


# --------------------------------------------------------------------- page
def test_the_device_page_shows_a_heading_per_disk(admin, app, token):
    report(admin, token)
    page = admin.get(f"/assets/{asset_id(app)}").get_data(as_text=True)
    assert "هارد 1" in page and "هارد 2" in page
    assert "Samsung SSD 870 EVO 500GB" in page and "Seagate ST1000DM010" in page
    assert "SSD" in page and "HDD" in page
    # the disk's own capacity and the partition's size are different columns
    assert "سعة الهارد" in page and "مساحة القسم" in page
    assert "465 GB" in page      # the 500 GB disk, as Windows counts it
    assert "465.4 GB" not in page  # rounded the same way as everywhere else
    assert "1.4 TB" in page      # 1397.3 GB across the machine
    assert "مجموع الأقسام" in page


def test_the_device_page_says_unknown_when_the_media_is_unknown(admin, app, token):
    report(
        admin,
        token,
        disks=[{"index": 0, "model": "Generic Disk", "size_gb": 476.0}],
        volumes=[dict(VOLUMES[0], disk_index=0)],
    )
    page = admin.get(f"/assets/{asset_id(app)}").get_data(as_text=True)
    assert "غير معروف" in page


def test_a_device_whose_script_is_old_still_groups_its_partitions(admin, app, token):
    report(admin, token, disks=None)
    page = admin.get(f"/assets/{asset_id(app)}").get_data(as_text=True)
    assert "هارد 1" in page and "هارد 2" in page
    assert "C:" in page and "D:" in page
    assert "سعة الهارد مش مبعوتة" in page


# -------------------------------------------------------------- fleet page
def test_the_fleet_page_counts_the_disks_and_their_media(admin, app, token):
    report(admin, token, hostname="PC-DISK-01")
    report(
        admin,
        token,
        hostname="PC-DISK-02",
        disks=[{"index": 0, "model": "WD Blue", "interface": "SATA", "media_type": "SSD", "size_gb": 232.9}],
        volumes=[
            {
                "letter": "C:",
                "label": "Windows",
                "filesystem": "NTFS",
                "size_gb": 232.9,
                "free_gb": 100.0,
                "disk_index": 0,
                "disk_model": "WD Blue",
            }
        ],
    )
    page = admin.get("/disks").get_data(as_text=True)
    assert "عدد الهاردات" in page and "عدد SSD" in page and "عدد HDD" in page
    assert "3" in page          # three disks in the fleet
    assert "PC-DISK-01" in page and "PC-DISK-02" in page
    assert "Samsung SSD 870 EVO 500GB" in page
    assert "C:" in page and "D:" in page   # the partitions of the first machine


def test_the_fleet_page_filters_by_media(admin, app, token):
    report(admin, token)
    page = admin.get("/disks?media=ssd").get_data(as_text=True)
    assert "Samsung SSD 870 EVO 500GB" in page
    assert "Seagate ST1000DM010" not in page
    page = admin.get("/disks?media=hdd").get_data(as_text=True)
    assert "Seagate ST1000DM010" in page
    assert "Samsung SSD 870 EVO 500GB" not in page


def test_the_fleet_page_filters_by_device_type_and_employee(admin, app, token):
    report(admin, token)  # a laptop, from the chassis number
    conn = connect(app)
    try:
        conn.execute(
            "UPDATE assets SET type = 'desktop', employee_id = (SELECT id FROM employees ORDER BY id LIMIT 1)"
            " WHERE hostname = 'PC-DISK-01'"
        )
        conn.commit()
        employee = conn.execute("SELECT id FROM employees ORDER BY id LIMIT 1").fetchone()["id"]
    finally:
        conn.close()

    assert "Samsung SSD" in admin.get("/disks?type=desktop").get_data(as_text=True)
    assert "Samsung SSD" not in admin.get("/disks?type=printer").get_data(as_text=True)
    assert "Samsung SSD" in admin.get(f"/disks?employee={employee}").get_data(as_text=True)
    assert "Samsung SSD" not in admin.get("/disks?employee=99999").get_data(as_text=True)


def test_the_fleet_page_needs_a_login(client):
    assert client.get("/disks").status_code == 302
    assert client.get("/disks/print").status_code == 302


def test_the_fleet_print_report_lists_the_same_rows(admin, app, token):
    report(admin, token)
    page = admin.get("/disks/print").get_data(as_text=True)
    assert "تقرير الهاردات" in page
    assert "SSD 1" in page and "HDD 1" in page
    assert "Samsung SSD 870 EVO 500GB" in page
    assert "size: A4 landscape" in page


def test_the_fleet_page_says_how_many_devices_have_not_reported(admin, app, token):
    report(admin, token)
    page = admin.get("/disks").get_data(as_text=True)
    assert "جهاز لسه مامبعتش بيانات الهاردات" in page


# ------------------------------------------------------------------- export
def test_the_workbook_has_a_fleet_sheet_with_the_same_rows(admin, app, token):
    import io
    import zipfile
    from xml.etree import ElementTree

    report(admin, token)
    data = admin.get("/assets/export.xlsx").data
    archive = zipfile.ZipFile(io.BytesIO(data))
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    names = [
        sheet.get("name")
        for sheet in workbook.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet")
    ]
    assert names == ["الأجهزة", "الهاردات", "كل الهاردات"]
    sheet = archive.read("xl/worksheets/sheet3.xml").decode("utf-8")
    assert "Samsung SSD 870 EVO 500GB" in sheet
    assert "Seagate ST1000DM010" in sheet
    assert "SSD" in sheet and "HDD" in sheet
    assert "C:" in sheet and "D:" in sheet
