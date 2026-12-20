"""Tests for the register export: the Excel file and the printable report.

The Excel file is read back the way a spreadsheet would read it - unzip it and
walk the sheet XML - so the test does not depend on the library that wrote it,
and a broken part or a missing style shows up here rather than on his screen.
"""

import io
import os
import re
import sqlite3
import sys
import zipfile
from xml.etree import ElementTree

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import export  # noqa: E402
import seed  # noqa: E402
from app import create_app  # noqa: E402

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

DEVICE_HEADERS = [header for header, _ in export.DEVICE_COLUMNS]
STORAGE_HEADERS = [header for header, _ in export.STORAGE_COLUMNS]
FLEET_HEADERS = [header for header, _ in export.FLEET_COLUMNS]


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


def db_path(app):
    return app.config["DATABASE"]


def connect(app):
    conn = sqlite3.connect(db_path(app))
    conn.row_factory = sqlite3.Row
    return conn


def add_volumes(app, asset_tag, volumes):
    """Give a device the disk volumes a report would have stored."""
    conn = connect(app)
    try:
        asset_id = conn.execute(
            "SELECT id FROM assets WHERE asset_tag = ?", (asset_tag,)
        ).fetchone()["id"]
        for volume in volumes:
            conn.execute(
                """
                INSERT INTO asset_volumes
                    (asset_id, letter, label, filesystem, size_gb, free_gb,
                     disk_index, disk_model, reported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    volume["letter"],
                    volume.get("label"),
                    volume.get("filesystem"),
                    volume.get("size_gb"),
                    volume.get("free_gb"),
                    volume.get("disk_index"),
                    volume.get("disk_model"),
                    "2026-12-20 10:00:00",
                ),
            )
        conn.commit()
    finally:
        conn.close()


def sheets(data):
    """{sheet name: [[cell, ...], ...]} for every sheet in the workbook bytes."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    names = [sheet.get("name") for sheet in workbook.iter(f"{NS}sheet")]
    result = {}
    for index, name in enumerate(names, start=1):
        root = ElementTree.fromstring(archive.read(f"xl/worksheets/sheet{index}.xml"))
        rows = []
        for row in root.iter(f"{NS}row"):
            cells = {}
            for cell in row.iter(f"{NS}c"):
                ref = cell.get("r")
                column = re.match(r"([A-Z]+)", ref).group(1)
                if cell.get("t") == "inlineStr":
                    value = "".join(node.text or "" for node in cell.iter(f"{NS}t"))
                else:
                    number = cell.find(f"{NS}v")
                    value = number.text if number is not None else ""
                cells[column] = (value, cell.get("s"))
            width = max((column_index(column) for column in cells), default=0)
            rows.append([cells.get(column_letter(i), ("", None)) for i in range(1, width + 1)])
        result[name] = rows
    return result


def column_index(letters):
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - 64)
    return index


def column_letter(index):
    letters = ""
    while index > 0:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def sheet_names(data):
    archive = zipfile.ZipFile(io.BytesIO(data))
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    return [sheet.get("name") for sheet in workbook.iter(f"{NS}sheet")]


def archive_text(data, part):
    return zipfile.ZipFile(io.BytesIO(data)).read(part).decode("utf-8")


# --------------------------------------------------------------------------- #
# The Excel file
# --------------------------------------------------------------------------- #
def test_export_downloads_as_an_xlsx_attachment(admin):
    response = admin.get("/assets/export.xlsx")
    assert response.status_code == 200
    assert response.headers["Content-Type"] == export.XLSX_MIME
    assert "attachment" in response.headers["Content-Disposition"]
    assert ".xlsx" in response.headers["Content-Disposition"]
    assert response.data[:2] == b"PK"


def test_workbook_has_a_device_sheet_a_storage_sheet_and_a_fleet_sheet(admin):
    response = admin.get("/assets/export.xlsx")
    assert sheet_names(response.data) == ["الأجهزة", "الهاردات", "كل الهاردات"]


def test_device_sheet_carries_every_field_the_app_holds(admin):
    response = admin.get("/assets/export.xlsx")
    device_rows = sheets(response.data)["الأجهزة"]
    assert [cell[0] for cell in device_rows[0]] == DEVICE_HEADERS
    # Every column he asked for is in there, under its Arabic name.
    for header in (
        "كود الجهاز",
        "اسم الجهاز",
        "النوع",
        "الحالة",
        "الشركة المصنعة",
        "الموديل",
        "السيريال",
        "المعالج",
        "الرام",
        "سعة الهاردات الكلية",
        "نظام التشغيل",
        "IP",
        "MAC",
        "المستخدم الحالي",
        "تاريخ الشراء",
        "الموظف",
        "الإدارة",
        "الموقع",
        "آخر تقرير من الجهاز",
    ):
        assert header in DEVICE_HEADERS
    # The three columns he asked to drop: the handover pair, the creation date
    # and the last edit. The values still live in the app, just not in the sheet.
    for header in ("تاريخ التسليم", "حالة التسليم", "أضيف في", "آخر تعديل"):
        assert header not in DEVICE_HEADERS


def test_one_row_per_device(admin, app):
    conn = connect(app)
    try:
        total = conn.execute("SELECT count(*) AS n FROM assets").fetchone()["n"]
    finally:
        conn.close()
    rows = sheets(admin.get("/assets/export.xlsx").data)["الأجهزة"]
    assert len(rows) == total + 1  # the header plus one row per device
    tags = [row[0][0] for row in rows[1:]]
    assert len(set(tags)) == total
    assert tags == sorted(tags)


def test_device_row_has_the_labels_and_the_employee(admin, app):
    conn = connect(app)
    try:
        device = conn.execute(
            """
            SELECT a.asset_tag, a.name, a.type, a.status, e.full_name
            FROM assets a JOIN employees e ON e.id = a.employee_id
            ORDER BY a.asset_tag LIMIT 1
            """
        ).fetchone()
    finally:
        conn.close()
    rows = sheets(admin.get("/assets/export.xlsx").data)["الأجهزة"]
    row = next(row for row in rows[1:] if row[0][0] == device["asset_tag"])
    assert row[1][0] == device["name"]
    assert row[2][0] == {"laptop": "لابتوب", "desktop": "كمبيوتر مكتبي"}.get(
        device["type"], row[2][0]
    )
    assert row[3][0]  # the state, in Arabic
    assert row[15][0] == device["full_name"]


def test_sizes_are_numbers_in_gb_so_they_sort_and_total(admin, app):
    conn = connect(app)
    try:
        conn.execute(
            "UPDATE assets SET ram_gb = 16, disk_gb = 1408 WHERE asset_tag = 'AST-0001'"
        )
        conn.commit()
    finally:
        conn.close()
    rows = sheets(admin.get("/assets/export.xlsx").data)["الأجهزة"]
    row = next(row for row in rows[1:] if row[0][0] == "AST-0001")
    ram_value, ram_style = row[8]
    disk_value, disk_style = row[9]
    assert ram_value == "16" and disk_value == "1408"
    assert ram_style == str(export.STYLE_GB) and disk_style == str(export.STYLE_GB)
    # The unit lives in the number format, not in the cell text.
    styles = archive_text(admin.get("/assets/export.xlsx").data, "xl/styles.xml")
    assert '#,##0&quot; GB&quot;' in styles


TWO_DISKS = [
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


def add_disks(app, asset_tag, disks):
    """Give a device the physical disks a report would have stored."""
    conn = connect(app)
    try:
        asset_id = conn.execute(
            "SELECT id FROM assets WHERE asset_tag = ?", (asset_tag,)
        ).fetchone()["id"]
        for disk in disks:
            conn.execute(
                """
                INSERT INTO asset_disks
                    (asset_id, disk_index, model, interface, media_type, size_gb, reported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    disk.get("index"),
                    disk.get("model"),
                    disk.get("interface"),
                    disk.get("media_type"),
                    disk.get("size_gb"),
                    "2026-12-20 10:00:00",
                ),
            )
        conn.commit()
    finally:
        conn.close()


def test_storage_sheet_reads_disk_by_disk(admin, app):
    add_disks(
        app,
        "AST-0001",
        [
            {"index": 0, "model": "Samsung SSD 870 EVO 500GB", "interface": "SATA",
             "media_type": "SSD", "size_gb": 465.8},
            {"index": 1, "model": "Seagate ST1000DM010", "interface": "SATA",
             "media_type": "HDD", "size_gb": 931.5},
        ],
    )
    add_volumes(app, "AST-0001", TWO_DISKS)
    rows = sheets(admin.get("/assets/export.xlsx").data)["الهاردات"]
    assert [cell[0] for cell in rows[0]] == STORAGE_HEADERS
    mine = [row for row in rows[1:] if row[0][0] == "AST-0001"]
    assert [row[2][0] for row in mine] == ["هارد فيزيكال", "قسم", "هارد فيزيكال", "قسم"]
    first_disk, first_partition, second_disk, second_partition = mine
    # columns: 0 tag, 1 name, 2 kind, 3 disk number, 4 model, 5 media,
    # 6 interface, 7 letter, 8 label, 9 filesystem, 10 disk capacity,
    # 11 partition size, 12 free, 13 used %
    assert first_disk[4][0] == "Samsung SSD 870 EVO 500GB"
    assert first_disk[5][0] == "SSD"
    assert first_disk[6][0] == "SATA"
    assert first_disk[10][0] == "465.8"
    assert len(first_disk) == 11   # a disk has no partition size, free or used %
    assert first_partition[7][0] == "C:"
    assert first_partition[10] == ("", None)
    assert first_partition[11][0] == "465.4"
    assert first_partition[12][0] == "200"
    # Used percentage: (465.4 - 200) / 465.4 = 57%
    assert first_partition[13][0] == "57"
    assert first_partition[13][1] == str(export.STYLE_PERCENT)
    assert second_disk[5][0] == "HDD"
    assert second_disk[10][0] == "931.5"
    assert second_partition[11][0] == "931.5"


def test_a_disk_without_a_known_media_type_says_so(admin, app):
    add_disks(app, "AST-0002", [{"index": 0, "model": "Generic Disk", "size_gb": 476.0}])
    add_volumes(app, "AST-0002", [dict(TWO_DISKS[0], disk_index=0)])
    rows = sheets(admin.get("/assets/export.xlsx").data)["الهاردات"]
    disk_row = next(
        row for row in rows[1:] if row[0][0] == "AST-0002" and row[2][0] == "هارد فيزيكال"
    )
    assert disk_row[5][0] == "غير معروف"


def test_volumes_of_a_device_outside_the_filter_are_left_out(admin, app):
    add_volumes(
        app,
        "AST-0001",
        [{"letter": "C:", "label": "Windows", "filesystem": "NTFS", "size_gb": 476.0, "free_gb": 200.0}],
    )
    conn = connect(app)
    try:
        conn.execute("UPDATE assets SET status = 'retired' WHERE asset_tag = 'AST-0001'")
        conn.execute("UPDATE assets SET status = 'in_use' WHERE asset_tag = 'AST-0002'")
        conn.commit()
    finally:
        conn.close()
    volume_rows = sheets(admin.get("/assets/export.xlsx?status=in_use").data)["الهاردات"]
    tags = [row[0][0] for row in volume_rows[1:]]
    assert "AST-0001" not in tags


def test_the_sheets_read_right_to_left(admin):
    data = admin.get("/assets/export.xlsx").data
    assert 'rightToLeft="1"' in archive_text(data, "xl/worksheets/sheet1.xml")
    assert 'rightToLeft="1"' in archive_text(data, "xl/worksheets/sheet2.xml")


def test_the_header_row_is_frozen_and_styled(admin):
    data = admin.get("/assets/export.xlsx").data
    sheet = archive_text(data, "xl/worksheets/sheet1.xml")
    assert 'state="frozen"' in sheet
    assert 'ySplit="1"' in sheet
    assert f's="{export.STYLE_HEADER}"' in sheet


def test_every_part_excel_needs_is_present(admin):
    data = admin.get("/assets/export.xlsx").data
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    for part in (
        "[Content_Types].xml",
        "_rels/.rels",
        "xl/workbook.xml",
        "xl/_rels/workbook.xml.rels",
        "xl/styles.xml",
        "xl/worksheets/sheet1.xml",
        "xl/worksheets/sheet2.xml",
    ):
        assert part in names
    content_types = archive_text(data, "[Content_Types].xml")
    assert "/xl/worksheets/sheet2.xml" in content_types
    assert "/xl/styles.xml" in content_types


# --------------------------------------------------------------------------- #
# Filters
# --------------------------------------------------------------------------- #
def test_export_follows_the_status_filter(admin, app):
    conn = connect(app)
    try:
        conn.execute("UPDATE assets SET status = 'repair' WHERE asset_tag IN ('AST-0003', 'AST-0004')")
        conn.commit()
        expected = {
            row["asset_tag"]
            for row in conn.execute("SELECT asset_tag FROM assets WHERE status = 'repair'")
        }
    finally:
        conn.close()
    assert {"AST-0003", "AST-0004"} <= expected
    rows = sheets(admin.get("/assets/export.xlsx?status=repair").data)["الأجهزة"]
    assert len(rows) == len(expected) + 1
    assert {row[0][0] for row in rows[1:]} == expected


def test_export_follows_the_type_filter(admin, app):
    conn = connect(app)
    try:
        expected = conn.execute("SELECT count(*) AS n FROM assets WHERE type = 'printer'").fetchone()["n"]
    finally:
        conn.close()
    rows = sheets(admin.get("/assets/export.xlsx?type=printer").data)["الأجهزة"]
    assert len(rows) == expected + 1


def test_export_follows_the_search_box(admin, app):
    conn = connect(app)
    try:
        device = conn.execute(
            "SELECT asset_tag, name FROM assets ORDER BY asset_tag LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    rows = sheets(admin.get(f"/assets/export.xlsx?q={device['name']}").data)["الأجهزة"]
    tags = [row[0][0] for row in rows[1:]]
    assert device["asset_tag"] in tags
    assert len(tags) < 60


def test_export_follows_the_assigned_filter(admin, app):
    conn = connect(app)
    try:
        free = conn.execute(
            "SELECT count(*) AS n FROM assets WHERE employee_id IS NULL"
        ).fetchone()["n"]
        taken = conn.execute(
            "SELECT count(*) AS n FROM assets WHERE employee_id IS NOT NULL"
        ).fetchone()["n"]
    finally:
        conn.close()
    assert free and taken  # the seed has both, so the filter has something to prove
    assert len(sheets(admin.get("/assets/export.xlsx?assigned=no").data)["الأجهزة"]) == free + 1
    assert len(sheets(admin.get("/assets/export.xlsx?assigned=yes").data)["الأجهزة"]) == taken + 1


def test_no_filter_exports_the_whole_register_not_just_the_first_page(admin, app):
    conn = connect(app)
    try:
        now = "2026-12-20 10:00:00"
        for index in range(320):
            conn.execute(
                """
                INSERT INTO assets (asset_tag, name, type, status, created_at, updated_at)
                VALUES (?, ?, 'desktop', 'in_stock', ?, ?)
                """,
                (f"BULK-{index:04d}", f"Bulk PC {index}", now, now),
            )
        conn.commit()
        total = conn.execute("SELECT count(*) AS n FROM assets").fetchone()["n"]
    finally:
        conn.close()
    assert total > 300
    rows = sheets(admin.get("/assets/export.xlsx").data)["الأجهزة"]
    assert len(rows) == total + 1
    # The list page still stops at 300 rows to stay quick; the export does not.
    page = admin.get("/assets").get_data(as_text=True)
    assert re.findall(r"(\d+) جهاز مطابق", page)[0] == "300"


def test_a_filter_that_matches_nothing_still_gives_a_valid_file(admin):
    response = admin.get("/assets/export.xlsx?q=zzz-nothing-matches")
    assert response.status_code == 200
    rows = sheets(response.data)["الأجهزة"]
    assert len(rows) == 1
    assert [cell[0] for cell in rows[0]] == DEVICE_HEADERS


def test_export_needs_a_login(client):
    response = client.get("/assets/export.xlsx")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
    assert client.get("/assets/export/print").status_code == 302


# --------------------------------------------------------------------------- #
# The printable report
# --------------------------------------------------------------------------- #
def test_print_report_is_a4_landscape_with_a_repeating_header(admin):
    page = admin.get("/assets/export/print").get_data(as_text=True)
    assert "size: A4 landscape" in page
    assert "display: table-header-group" in page  # the header row repeats per page
    assert 'dir="rtl"' in page
    assert "تقرير الأجهزة والعهد" in page
    assert "تاريخ التقرير" in page


def test_print_report_carries_the_devices_and_the_date_it_was_made(admin, app):
    page = admin.get("/assets/export/print").get_data(as_text=True)
    conn = connect(app)
    try:
        total = conn.execute("SELECT count(*) AS n FROM assets").fetchone()["n"]
        first = conn.execute("SELECT asset_tag FROM assets ORDER BY asset_tag LIMIT 1").fetchone()
    finally:
        conn.close()
    assert first["asset_tag"] in page
    assert f"({total})" in page
    assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", page)


def test_print_report_shows_the_active_filter(admin):
    page = admin.get("/assets/export/print?status=repair").get_data(as_text=True)
    assert "الحالة: تحت الصيانة" in page
    plain = admin.get("/assets/export/print").get_data(as_text=True)
    assert "كل الأجهزة (بدون فلتر)" in plain


def test_print_report_lists_disks_with_their_partitions(admin, app):
    add_disks(
        app,
        "AST-0002",
        [
            {"index": 0, "model": "Samsung SSD 870 EVO 500GB", "interface": "SATA",
             "media_type": "SSD", "size_gb": 465.8},
            {"index": 1, "model": "Seagate ST1000DM010", "interface": "SATA",
             "media_type": "HDD", "size_gb": 1408.0},
        ],
    )
    add_volumes(
        app,
        "AST-0002",
        [
            {"letter": "C:", "label": "Windows", "filesystem": "NTFS", "size_gb": 465.4,
             "free_gb": 200.0, "disk_index": 0},
            {"letter": "D:", "label": "Data", "filesystem": "NTFS", "size_gb": 1408.0,
             "free_gb": 704.0, "disk_index": 1},
        ],
    )
    page = admin.get("/assets/export/print").get_data(as_text=True)
    assert "الهاردات والأقسام" in page
    assert "465 GB" in page and "1.41 TB" in page
    assert "SSD" in page and "HDD" in page
    assert "57%" in page
    assert 'class="disk-line"' in page


def test_print_report_escapes_what_a_device_reported(admin, app):
    conn = connect(app)
    try:
        conn.execute(
            "UPDATE assets SET name = ? WHERE asset_tag = 'AST-0001'",
            ("<script>alert(1)</script>",),
        )
        conn.commit()
    finally:
        conn.close()
    page = admin.get("/assets/export/print").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_print_report_says_so_when_nothing_matches(admin):
    page = admin.get("/assets/export/print?q=zzz-nothing-matches").get_data(as_text=True)
    assert "مفيش أجهزة مطابقة" in page


# --------------------------------------------------------------------------- #
# The workbook builder itself
# --------------------------------------------------------------------------- #
def test_builder_writes_text_numbers_and_empty_cells():
    data = export.build_workbook(
        [
            export.Sheet(
                "اختبار",
                [("الاسم", 20), ("المساحة", 12)],
                [["جهاز 1", export.Num(476)], ["", None]],
            )
        ]
    )
    rows = sheets(data)["اختبار"]
    assert rows[0][0][0] == "الاسم"
    assert rows[1][0][0] == "جهاز 1"
    assert rows[1][1] == ("476", str(export.STYLE_GB))


def test_export_name_carries_the_day():
    from datetime import datetime

    assert export.export_name("assets", datetime(2026, 12, 20, 9, 30)) == "assets-2026-12-20"
