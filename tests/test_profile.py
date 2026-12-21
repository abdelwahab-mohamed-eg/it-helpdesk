"""Your own page: your name, your photo, your password.

The profile is the first place in the app where a person changes something that
belongs to them, so the tests cover what must not leak or lock out: a wrong
current password changes nothing, the password itself never reaches the log, a
photo is checked by its bytes and stored outside the project, and the avatar
route is not public.
"""

import io
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import avatars  # noqa: E402
import db as db_module  # noqa: E402
import seed  # noqa: E402
from app import create_app  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200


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
    client.post("/login", data={"username": "technician", "password": "tech123"})
    return client


def connect(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def user_row(app, username="technician"):
    conn = connect(app)
    try:
        return dict(
            conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        )
    finally:
        conn.close()


def test_the_profile_needs_a_login(app):
    response = app.test_client().get("/profile")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_details_are_saved_and_shown_in_the_sidebar(app, client):
    response = client.post(
        "/profile/details",
        data={"full_name": "محمود سامي علي", "job_title": "فني شبكات", "phone": "01000000001"},
    )
    assert response.status_code == 302

    row = user_row(app)
    assert row["full_name"] == "محمود سامي علي"
    assert row["job_title"] == "فني شبكات"
    assert row["phone"] == "01000000001"

    page = client.get("/").get_data(as_text=True)
    assert "محمود سامي علي" in page
    assert "فني شبكات" in page


def test_an_empty_name_is_refused(app, client):
    before = user_row(app)["full_name"]
    client.post("/profile/details", data={"full_name": "   ", "job_title": "", "phone": ""})
    assert user_row(app)["full_name"] == before


def test_a_photo_is_stored_outside_the_project_and_served_to_signed_in_users(app, client):
    response = client.post(
        "/profile/photo",
        data={"photo": (io.BytesIO(PNG), "me.png")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 302

    row = user_row(app)
    assert row["photo"] and row["photo"].endswith(".png")
    stored = avatars.path_for(app.config["DATABASE"], row["photo"])
    assert stored is not None
    assert os.path.basename(os.path.dirname(stored)) == "avatars"
    assert "it-helpdesk" not in os.path.abspath(stored)

    served = client.get(f"/avatars/{row['photo']}")
    assert served.status_code == 200
    assert served.mimetype == "image/png"

    page = client.get("/").get_data(as_text=True)
    assert f"/avatars/{row['photo']}" in page


def test_the_avatar_route_is_not_public(app, client):
    client.post(
        "/profile/photo",
        data={"photo": (io.BytesIO(PNG), "me.png")},
        content_type="multipart/form-data",
    )
    name = user_row(app)["photo"]

    anonymous = app.test_client().get(f"/avatars/{name}")
    assert anonymous.status_code == 302
    assert "/login" in anonymous.headers["Location"]


def test_a_new_photo_replaces_the_old_file(app, client):
    client.post(
        "/profile/photo",
        data={"photo": (io.BytesIO(PNG), "one.png")},
        content_type="multipart/form-data",
    )
    first = user_row(app)["photo"]
    first_path = avatars.path_for(app.config["DATABASE"], first)

    client.post(
        "/profile/photo",
        data={"photo": (io.BytesIO(JPEG), "two.jpg")},
        content_type="multipart/form-data",
    )
    second = user_row(app)["photo"]
    assert second != first
    assert second.endswith(".jpg")
    assert not os.path.exists(first_path)


def test_a_file_that_is_not_an_image_is_refused(app, client):
    client.post(
        "/profile/photo",
        data={"photo": (io.BytesIO(b"<html>not a picture</html>"), "x.png")},
        content_type="multipart/form-data",
    )
    assert user_row(app)["photo"] is None


def test_an_oversized_photo_is_refused(app, client):
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (avatars.MAX_BYTES + 10)
    client.post(
        "/profile/photo",
        data={"photo": (io.BytesIO(big), "big.png")},
        content_type="multipart/form-data",
    )
    assert user_row(app)["photo"] is None


def test_the_photo_can_be_removed(app, client):
    client.post(
        "/profile/photo",
        data={"photo": (io.BytesIO(PNG), "me.png")},
        content_type="multipart/form-data",
    )
    name = user_row(app)["photo"]
    path = avatars.path_for(app.config["DATABASE"], name)

    client.post("/profile/photo/delete")
    assert user_row(app)["photo"] is None
    assert not os.path.exists(path)


def test_a_wrong_current_password_changes_nothing(app, client):
    before = user_row(app)["password_hash"]
    client.post(
        "/profile/password",
        data={
            "current_password": "wrong-one",
            "new_password": "newpass123",
            "confirm_password": "newpass123",
        },
    )
    assert user_row(app)["password_hash"] == before


def test_a_short_or_mismatched_password_is_refused(app, client):
    before = user_row(app)["password_hash"]
    client.post(
        "/profile/password",
        data={"current_password": "tech123", "new_password": "short", "confirm_password": "short"},
    )
    client.post(
        "/profile/password",
        data={
            "current_password": "tech123",
            "new_password": "longenough1",
            "confirm_password": "longenough2",
        },
    )
    assert user_row(app)["password_hash"] == before


def test_the_password_can_be_changed_and_works_at_login(app, client):
    client.post(
        "/profile/password",
        data={
            "current_password": "tech123",
            "new_password": "brand-new-1",
            "confirm_password": "brand-new-1",
        },
    )
    fresh = app.test_client()
    response = fresh.post(
        "/login", data={"username": "technician", "password": "brand-new-1"}
    )
    assert response.status_code == 302
    assert "/login" not in response.headers["Location"]

    old = app.test_client()
    old.post("/login", data={"username": "technician", "password": "tech123"})
    assert old.get("/").status_code == 302


def test_the_password_itself_never_reaches_the_log(app, client):
    client.post(
        "/profile/password",
        data={
            "current_password": "tech123",
            "new_password": "brand-new-1",
            "confirm_password": "brand-new-1",
        },
    )
    conn = connect(app)
    try:
        rows = conn.execute(
            "SELECT * FROM activity_log WHERE record_type = 'user'"
        ).fetchall()
    finally:
        conn.close()
    assert rows
    for row in rows:
        assert "brand-new-1" not in (row["fields"] or "")
        assert "tech123" not in (row["fields"] or "")
    assert any("كلمة المرور" in (row["fields"] or "") for row in rows)
