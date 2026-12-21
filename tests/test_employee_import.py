"""Tests for the staff import: the template, the file reader, and the preview.

He has 45 people to enter, so what matters here is that a file he made himself -
Arabic headers, Arabic-Indic digits, an empty column at the end, a duplicate -
is read the way he means it, that nothing is written before he confirms, and
that a re-import never touches the devices assigned to his staff.
"""

import io
import os
import re
import sqlite3
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module  # noqa: E402
import employee_import  # noqa: E402
import export  # noqa: E402
import seed  # noqa: E402
from app import create_app  # noqa: E402

HEADERS = employee_import.TEMPLATE_HEADERS


@pytest.fixture()
def app(tmp_path):
    db_path = str(tmp_path / "test.db")
    seed.seed(db_path, force=True)
    application = create_app()
    application.config.update(
        TESTING=True,
        DATABASE=db_path,
        SECRET_KEY="test",
        IMPORT_DIR=str(tmp_path / "imports"),
    )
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
def technician(client):
    client.post("/login", data={"username": "technician", "password": "tech123"})
    return client


def connect(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def staff_xlsx(rows, headers=HEADERS):
    return export.build_workbook(
        [export.Sheet("الموظفين", tuple((header, 22) for header in headers), rows)]
    )


def upload(client, data, filename="staff.xlsx"):
    return client.post(
        "/employees/import/preview",
        data={"file": (io.BytesIO(data), filename)},
        content_type="multipart/form-data",
    )


def token_from(page):
    match = re.search(r'name="token" value="([^"]+)"', page)
    assert match, "the preview page must carry the token"
    return match.group(1)


ROWS = [
    ["أحمد محمد علي", "تقنية المعلومات", "فني دعم", "ahmed@corp.com", "٠١٠١٢٣٤٥٦٧٨", "EMP-001", "الفرع الرئيسي"],
    ["سارة حسن محمود", "الموارد البشرية", "", "sara@corp.com", "01098765432", "EMP-002", "القاهرة"],
    ["زينب عبد الحميد", "المالية", "", "", "", "", ""],
]


# ------------------------------------------------------------------ the file
def test_an_excel_file_with_arabic_headers_is_read():
    rows = employee_import.read_rows("staff.xlsx", staff_xlsx(ROWS))
    records, errors = employee_import.parse_rows(rows)
    assert not errors
    assert [record["full_name"] for record in records] == [
        "أحمد محمد علي",
        "سارة حسن محمود",
        "زينب عبد الحميد",
    ]
    assert records[0]["department"] == "تقنية المعلومات"
    assert records[0]["job_title"] == "فني دعم"
    assert records[0]["branch"] == "الفرع الرئيسي"
    assert records[2]["email"] is None


def test_arabic_indic_digits_in_a_phone_and_a_staff_number():
    rows = employee_import.read_rows("staff.xlsx", staff_xlsx([ROWS[0]]))
    records, _ = employee_import.parse_rows(rows)
    assert records[0]["phone"] == "01012345678"
    assert records[0]["employee_number"] == "EMP-001"


def test_arabic_indic_digits_in_the_staff_number():
    rows = [list(HEADERS), ["هدى سامي", "المبيعات", "", "", "", "٤٥٦٧", ""]]
    records, errors = employee_import.parse_rows(rows)
    assert not errors
    assert records[0]["employee_number"] == "4567"


def test_a_phone_excel_turned_into_a_number_is_read_back():
    data = export.build_workbook(
        [
            export.Sheet(
                "الموظفين",
                tuple((header, 22) for header in HEADERS),
                [["هدى سامي", "المبيعات", "", "", export.Num(1012345678), "", ""]],
            )
        ]
    )
    rows = employee_import.read_rows("staff.xlsx", data)
    records, _ = employee_import.parse_rows(rows)
    assert records[0]["phone"] == "1012345678"


def test_english_headers_and_extra_columns_are_understood():
    headers = ["Name", "Department", "Job Title", "Email", "Mobile", "Employee ID", "Branch", "ملاحظات"]
    rows = [headers, ["Ali Hassan", " IT ", "Engineer", "ali@corp.com", "01000000000", "E-9", "Cairo", "ignore me"]]
    records, errors = employee_import.parse_rows(rows)
    assert not errors
    assert records[0] == {
        "row": 2,
        "full_name": "Ali Hassan",
        "department": "IT",
        "job_title": "Engineer",
        "email": "ali@corp.com",
        "phone": "01000000000",
        "employee_number": "E-9",
        "branch": "Cairo",
    }


def test_a_csv_is_read_the_same_way():
    text = ",".join(HEADERS) + "\nأحمد محمد علي,تقنية المعلومات,,ahmed@corp.com,01012345678,EMP-001,\n"
    rows = employee_import.read_rows("staff.csv", text.encode("utf-8-sig"))
    records, errors = employee_import.parse_rows(rows)
    assert not errors
    assert records[0]["full_name"] == "أحمد محمد علي"


def test_a_csv_saved_in_windows_arabic_is_read():
    text = ",".join(HEADERS) + "\nسارة حسن,الموارد البشرية,,sara@corp.com,01098765432,EMP-002,\n"
    rows = employee_import.read_rows("staff.csv", text.encode("cp1256"))
    records, _ = employee_import.parse_rows(rows)
    assert records[0]["full_name"] == "سارة حسن"
    assert records[0]["department"] == "الموارد البشرية"


def test_a_semicolon_csv_is_read():
    text = ";".join(HEADERS) + "\nAli;IT;;ali@corp.com;0100;E-1;\n"
    rows = employee_import.read_rows("staff.csv", text.encode("utf-8"))
    records, errors = employee_import.parse_rows(rows)
    assert not errors
    assert records[0]["full_name"] == "Ali"


def test_an_empty_row_is_skipped():
    rows = [list(HEADERS), ["", "", "", "", "", "", ""], ROWS[0]]
    records, errors = employee_import.parse_rows(rows)
    assert len(records) == 1
    assert not errors


def test_a_file_that_is_not_a_table_is_refused():
    with pytest.raises(employee_import.ImportFileError):
        employee_import.read_rows("staff.pdf", b"%PDF-1.4")
    with pytest.raises(employee_import.ImportFileError):
        employee_import.read_rows("staff.xlsx", b"not a zip")
    # no الاسم / القسم headers anywhere in the first rows
    with pytest.raises(employee_import.ImportFileError):
        employee_import.parse_rows(employee_import.read_rows("staff.csv", b"a,b\n1,2\n"))


def test_a_file_with_only_a_name_and_a_department_works_end_to_end(admin, app):
    """He is sending a sheet with just the two columns, so that has to be enough."""
    data = staff_xlsx(
        [["مصطفى عبد الله", "المشتريات"], ["نورهان سمير", "المبيعات"]],
        headers=("الاسم", "القسم"),
    )
    response = upload(admin, data)
    assert response.status_code == 302
    page = admin.get(response.headers["Location"]).get_data(as_text=True)
    assert "مصطفى عبد الله" in page
    admin.post("/employees/import/confirm", data={"token": token_from(page), "mode": "skip"})

    conn = connect(app)
    try:
        rows = conn.execute(
            "SELECT * FROM employees WHERE full_name IN ('مصطفى عبد الله', 'نورهان سمير')"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 2
    assert rows[0]["email"] is None and rows[0]["employee_number"] is None


def test_a_csv_with_only_a_name_and_a_department_works(admin, app):
    data = "الاسم,القسم\nمصطفى عبد الله,المشتريات\n".encode("utf-8-sig")
    response = upload(admin, data, filename="staff.csv")
    page = admin.get(response.headers["Location"]).get_data(as_text=True)
    assert "مصطفى عبد الله" in page


# ------------------------------------------------------------------- rejects
def test_rows_that_cannot_be_read_are_reported_with_a_reason():
    rows = [
        list(HEADERS),
        ["", "تقنية المعلومات", "", "", "", "", ""],
        ["أب", "تقنية المعلومات", "", "", "", "", ""],
        ["ناقص قسم", "", "", "", "", "", ""],
        ["إيميل غلط", "المبيعات", "", "not-an-email", "", "", ""],
        ["تليفون غلط", "المبيعات", "", "", "abc", "", ""],
    ]
    records, errors = employee_import.parse_rows(rows)
    assert records == []
    reasons = {error["row"]: error["reason"] for error in errors}
    assert "اسم" in reasons[2]
    assert "قصير" in reasons[3]
    assert "القسم" in reasons[4]
    assert "الإيميل" in reasons[5]
    assert "الهاتف" in reasons[6]


def test_a_person_repeated_inside_the_file_is_reported_once():
    rows = [
        list(HEADERS),
        ["أحمد محمد علي", "تقنية المعلومات", "", "ahmed@corp.com", "", "EMP-001", ""],
        ["أحمد محمد علي", "المالية", "", "other@corp.com", "", "EMP-009", ""],
    ]
    records, errors = employee_import.parse_rows(rows)
    assert len(records) == 1
    assert "نفس الاسم" in errors[0]["reason"]


# ---------------------------------------------------------------- the plan
def test_skip_mode_leaves_an_existing_person_alone(admin, app):
    conn = connect(app)
    try:
        conn.execute(
            "INSERT INTO employees (full_name, department, email, phone, created_at, employee_number)"
            " VALUES ('أحمد محمد علي', 'قديم', 'ahmed@corp.com', NULL, '2026-01-01 00:00:00', 'EMP-001')"
        )
        conn.commit()
    finally:
        conn.close()
    records, _ = employee_import.parse_rows([list(HEADERS), ROWS[0]])
    conn = connect(app)
    try:
        creates, updates, skips = employee_import.plan_import(conn, records, "skip")
    finally:
        conn.close()
    assert creates == [] and updates == []
    assert len(skips) == 1
    assert "موجود بالفعل" in skips[0]["reason"]


def test_update_mode_updates_the_person_and_never_the_devices(admin, app):
    conn = connect(app)
    try:
        conn.execute(
            "INSERT INTO employees (full_name, department, email, phone, created_at, employee_number)"
            " VALUES ('أحمد محمد علي', 'قديم', 'ahmed@corp.com', NULL, '2026-01-01 00:00:00', 'EMP-001')"
        )
        employee_id = conn.execute(
            "SELECT id FROM employees WHERE employee_number = 'EMP-001'"
        ).fetchone()["id"]
        asset = conn.execute("SELECT id FROM assets LIMIT 1").fetchone()["id"]
        conn.execute("UPDATE assets SET employee_id = ? WHERE id = ?", (employee_id, asset))
        conn.commit()
    finally:
        conn.close()

    records, _ = employee_import.parse_rows([list(HEADERS), ROWS[0]])
    conn = connect(app)
    try:
        creates, updates, skips = employee_import.plan_import(conn, records, "update")
        employee_import.apply_import(conn, creates, updates, "2026-12-20 10:00:00")
        conn.commit()
        employee = conn.execute(
            "SELECT * FROM employees WHERE id = ?", (employee_id,)
        ).fetchone()
        still = conn.execute(
            "SELECT employee_id FROM assets WHERE id = ?", (asset,)
        ).fetchone()["employee_id"]
    finally:
        conn.close()
    assert creates == [] and skips == []
    assert employee["department"] == "تقنية المعلومات"
    assert employee["job_title"] == "فني دعم"
    assert still == employee_id  # the device did not move


def test_a_person_with_no_number_or_email_is_matched_by_name_on_a_re_import(admin, app):
    records, _ = employee_import.parse_rows([list(HEADERS), ROWS[2]])
    conn = connect(app)
    try:
        employee_import.apply_import(conn, records, [], "2026-12-20 10:00:00")
        conn.commit()
        creates, updates, skips = employee_import.plan_import(conn, records, "skip")
    finally:
        conn.close()
    assert creates == []
    assert len(skips) == 1
    assert "الاسم" in skips[0]["reason"]


# ------------------------------------------------------------------ the pages
def test_the_template_downloads_with_the_headers_and_a_guide(admin):
    response = admin.get("/employees/import/template.xlsx")
    assert response.status_code == 200
    assert response.data[:2] == b"PK"
    archive = zipfile.ZipFile(io.BytesIO(response.data))
    workbook = archive.read("xl/workbook.xml").decode("utf-8")
    assert "الموظفين" in workbook and "تعليمات" in workbook
    sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
    for header in HEADERS:
        assert header in sheet


def test_the_csv_template_has_the_same_headers(admin):
    response = admin.get("/employees/import/template.csv")
    assert response.status_code == 200
    first_line = response.data.decode("utf-8-sig").splitlines()[0]
    assert first_line.split(",") == list(HEADERS)


def test_the_import_page_is_for_admins_only(app, technician):
    assert technician.get("/employees/import").status_code == 403
    assert technician.get("/employees/import/template.xlsx").status_code == 403
    assert app.test_client().get("/employees/import").status_code == 302


def test_uploading_shows_a_preview_and_writes_nothing(admin, app):
    conn = connect(app)
    try:
        before = conn.execute("SELECT COUNT(*) AS n FROM employees").fetchone()["n"]
    finally:
        conn.close()

    response = upload(admin, staff_xlsx(ROWS))
    assert response.status_code == 302
    page = admin.get(response.headers["Location"]).get_data(as_text=True)
    assert "معاينة الاستيراد" in page
    assert "أحمد محمد علي" in page and "سارة حسن" in page
    assert "هيتضافوا" in page

    conn = connect(app)
    try:
        after = conn.execute("SELECT COUNT(*) AS n FROM employees").fetchone()["n"]
    finally:
        conn.close()
    assert after == before  # the preview wrote nothing


def test_the_preview_lists_the_rejected_rows_with_their_reason(admin):
    rows = [list(HEADERS), ROWS[0], ["ناقص قسم", "", "", "", "", "", ""]]
    page = admin.get(upload(admin, staff_xlsx(rows)).headers["Location"]).get_data(as_text=True)
    assert "مرفوضين" in page
    assert "القسم فاضي" in page


def test_confirming_creates_everyone_and_reports_the_numbers(admin, app):
    page = admin.get(upload(admin, staff_xlsx(ROWS)).headers["Location"]).get_data(as_text=True)
    token = token_from(page)
    response = admin.post("/employees/import/confirm", data={"token": token, "mode": "skip"})
    assert response.status_code == 200
    done = response.get_data(as_text=True)
    assert "نتيجة الاستيراد" in done
    assert "اتضافوا" in done

    conn = connect(app)
    try:
        rows = conn.execute(
            "SELECT * FROM employees WHERE employee_number IN ('EMP-001', 'EMP-002')"
            " OR full_name = 'زينب عبد الحميد'"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 3
    ahmed = next(row for row in rows if row["employee_number"] == "EMP-001")
    assert ahmed["phone"] == "01012345678"
    assert ahmed["branch"] == "الفرع الرئيسي"


def test_the_same_file_twice_adds_nobody(admin, app):
    page = admin.get(upload(admin, staff_xlsx(ROWS)).headers["Location"]).get_data(as_text=True)
    admin.post("/employees/import/confirm", data={"token": token_from(page), "mode": "skip"})
    conn = connect(app)
    try:
        after_first = conn.execute("SELECT COUNT(*) AS n FROM employees").fetchone()["n"]
    finally:
        conn.close()

    page = admin.get(upload(admin, staff_xlsx(ROWS)).headers["Location"]).get_data(as_text=True)
    admin.post("/employees/import/confirm", data={"token": token_from(page), "mode": "skip"})
    conn = connect(app)
    try:
        after_second = conn.execute("SELECT COUNT(*) AS n FROM employees").fetchone()["n"]
    finally:
        conn.close()
    assert after_second == after_first


def test_the_mode_switch_changes_what_the_preview_will_do(admin, app):
    conn = connect(app)
    try:
        conn.execute(
            "INSERT INTO employees (full_name, department, email, phone, created_at, employee_number)"
            " VALUES ('أحمد محمد علي', 'قديم', 'ahmed@corp.com', NULL, '2026-01-01 00:00:00', 'EMP-001')"
        )
        conn.commit()
    finally:
        conn.close()
    location = upload(admin, staff_xlsx(ROWS)).headers["Location"]
    skip_page = admin.get(location).get_data(as_text=True)
    update_page = admin.get(location + "&mode=update").get_data(as_text=True)
    assert "هنتجاهلهم" in skip_page
    assert "هيتحدّثوا من الملف" in update_page
    assert "حدّث بياناتهم من الملف" in skip_page


def test_cancelling_drops_the_upload_and_adds_nothing(admin, app):
    page = admin.get(upload(admin, staff_xlsx(ROWS)).headers["Location"]).get_data(as_text=True)
    token = token_from(page)
    response = admin.post("/employees/import/cancel", data={"token": token})
    assert response.status_code == 302
    conn = connect(app)
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM employees WHERE employee_number IN ('EMP-001', 'EMP-002')"
        ).fetchone()["n"]
    finally:
        conn.close()
    assert count == 0
    # the token is gone, so a confirm with it cannot run
    response = admin.post("/employees/import/confirm", data={"token": token, "mode": "skip"})
    assert response.status_code == 302


def test_a_wrong_file_type_is_refused_with_a_message(admin):
    response = upload(admin, b"%PDF-1.4", filename="staff.pdf")
    assert response.status_code == 302
    page = admin.get(response.headers["Location"]).get_data(as_text=True)
    assert "Excel" in page or "CSV" in page


def test_an_unknown_token_says_to_upload_again(admin):
    response = admin.get("/employees/import/preview?token=doesnotexist000000")
    assert response.status_code == 302
    page = admin.get(response.headers["Location"]).get_data(as_text=True)
    assert "ارفع" in page
