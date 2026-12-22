"""Report branding: the logo and the signature line, stored on the server only.

The point of these tests is not just that a logo appears: it is that nothing
about a particular workplace can end up in the repository. The image lives next
to the database, the two lines live in app_meta, and a fresh database prints the
plain header it always printed.
"""

import io
import os
import struct
import sys
import zlib

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import branding  # noqa: E402
import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app  # noqa: E402


def png_bytes(width=4, height=3):
    """A real, tiny PNG - the upload path checks the bytes, not the name."""

    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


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
    import sqlite3

    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def assigned_device(app):
    conn = connect(app)
    try:
        return conn.execute(
            "SELECT id FROM assets WHERE employee_id IS NOT NULL ORDER BY id LIMIT 1"
        ).fetchone()["id"]
    finally:
        conn.close()


def upload(client, data, name="logo.png", content_type="image/png", fields=None):
    payload = {"logo": (io.BytesIO(data), name, content_type)}
    payload.update(fields or {})
    return client.post(
        "/settings/reports", data=payload, content_type="multipart/form-data",
        follow_redirects=True,
    )


def test_only_the_admin_reaches_the_settings_page(admin, technician):
    assert admin.get("/settings/reports").status_code == 200
    assert technician.get("/settings/reports").status_code == 403


def test_a_fresh_install_has_no_branding_and_prints_the_plain_header(admin, app):
    info = branding.get(connect(app), app.config["DATABASE"])
    assert info == branding.empty()
    page = admin.get(f"/assets/{assigned_device(app)}/receipt").get_data(as_text=True)
    assert "branding/logo" not in page
    assert "أعدّه:" not in page
    # the plain header it always had
    assert '<div class="brand">IT</div>' in page


def test_uploading_a_logo_stores_it_outside_the_repository(admin, app):
    response = upload(admin, png_bytes())
    assert response.status_code == 200
    assert "تم الحفظ" in response.get_data(as_text=True)

    info = branding.get(connect(app), app.config["DATABASE"])
    assert info["logo"] is True
    assert info["mime"] == "image/png"
    # beside the database, in a folder of its own - never in the project tree
    assert os.path.dirname(info["path"]) == os.path.join(
        os.path.dirname(os.path.abspath(app.config["DATABASE"])), "branding"
    )
    assert os.path.exists(info["path"])


def test_the_logo_is_served_back_as_an_image(admin):
    upload(admin, png_bytes())
    response = admin.get("/branding/logo")
    assert response.status_code == 200
    assert response.mimetype == "image/png"
    assert response.data.startswith(b"\x89PNG")
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_there_is_no_logo_url_when_none_is_configured(admin):
    assert admin.get("/branding/logo").status_code == 404


def test_a_file_that_is_not_an_image_is_refused(admin, app):
    response = upload(admin, b"<html>not a picture</html>", name="logo.png")
    assert "مش صورة مدعومة" in response.get_data(as_text=True)
    assert branding.get(connect(app), app.config["DATABASE"])["logo"] is False


def test_an_oversized_file_is_refused(admin, app):
    big = png_bytes() + b"\x00" * (branding.MAX_BYTES + 10)
    response = upload(admin, big)
    assert "أكبر من الحد المسموح" in response.get_data(as_text=True)
    assert branding.get(connect(app), app.config["DATABASE"])["logo"] is False


def test_an_svg_is_accepted_but_not_one_carrying_a_script(admin, app):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
    assert upload(admin, svg, name="logo.svg", content_type="image/svg+xml").status_code == 200
    assert branding.get(connect(app), app.config["DATABASE"])["mime"] == "image/svg+xml"
    assert admin.get("/branding/logo").headers["Content-Security-Policy"].startswith(
        "default-src 'none'"
    )

    nasty = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    response = upload(admin, nasty, name="logo.svg", content_type="image/svg+xml")
    assert "فيه كود" in response.get_data(as_text=True)


def test_the_logo_and_the_name_reach_every_printable_report(admin, app):
    upload(admin, png_bytes(), fields={"report_name": "م. محمد أحمد",
                                       "report_title": "مسؤول الدعم الفني"})

    receipt = admin.get(f"/assets/{assigned_device(app)}/receipt").get_data(as_text=True)
    assert "branding/logo" in receipt
    assert "أعدّه: م. محمد أحمد — مسؤول الدعم الفني" in receipt
    assert "IT Helpdesk ·" in receipt

    register = admin.get("/assets/export/print").get_data(as_text=True)
    assert "branding/logo" in register
    assert "أعدّه: م. محمد أحمد" in register
    assert "#0d1526" in register  # the navy band that carries the header

    disks = admin.get("/disks/print").get_data(as_text=True)
    assert "branding/logo" in disks
    assert "أعدّه: م. محمد أحمد" in disks


def test_a_timestamp_is_isolated_so_the_date_prints_before_the_time(admin, app):
    upload(admin, png_bytes(), fields={"report_name": "م. محمد أحمد"})
    for url in ("/assets/export/print", "/disks/print"):
        page = admin.get(url).get_data(as_text=True)
        assert '<bdi dir="ltr">' in page
    receipt = admin.get(f"/assets/{assigned_device(app)}/receipt").get_data(as_text=True)
    assert '<bdi dir="ltr">' in receipt


def test_removing_the_logo_brings_back_the_plain_header(admin, app):
    upload(admin, png_bytes())
    info = branding.get(connect(app), app.config["DATABASE"])
    path = info["path"]
    assert os.path.exists(path)

    response = admin.post("/settings/reports", data={"action": "remove-logo"},
                          follow_redirects=True)
    assert "اتشال اللوجو" in response.get_data(as_text=True)
    assert not os.path.exists(path)
    assert branding.get(connect(app), app.config["DATABASE"])["logo"] is False
    assert admin.get("/branding/logo").status_code == 404


def test_the_name_alone_is_enough_and_can_be_cleared(admin, app):
    admin.post("/settings/reports", data={"report_name": "م. محمد أحمد",
                                          "report_title": ""}, follow_redirects=True)
    receipt = admin.get(f"/assets/{assigned_device(app)}/receipt").get_data(as_text=True)
    assert "أعدّه: م. محمد أحمد" in receipt

    admin.post("/settings/reports", data={"report_name": "", "report_title": ""},
               follow_redirects=True)
    receipt = admin.get(f"/assets/{assigned_device(app)}/receipt").get_data(as_text=True)
    assert "أعدّه:" not in receipt


def test_the_settings_page_shows_the_current_logo_and_a_preview(admin):
    upload(admin, png_bytes(), fields={"report_name": "م. محمد أحمد"})
    page = admin.get("/settings/reports").get_data(as_text=True)
    assert "brand-preview" in page
    assert "branding/logo" in page
    assert "م. محمد أحمد" in page
    assert "شيل اللوجو" in page
