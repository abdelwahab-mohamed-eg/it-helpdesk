"""The company logo and the signature line printed on reports.

Nothing here belongs to the repository. The two text lines are kept in the
database (`app_meta`), and the image is kept in a `branding` folder next to the
database file, which the deployment already puts on a mounted volume and git
ignores. A fresh clone therefore prints exactly the plain header it always had,
and a logo or a company name only ever exists on the server someone configured.
"""

import os
import re
import secrets

# A logo is a small mark in a report header, not a photograph: half a megabyte
# is generous and keeps the page light.
MAX_BYTES = 512 * 1024

META_NAME = "report_name"
META_TITLE = "report_title"
META_LOGO = "report_logo"

# What we are willing to serve back. The type is decided from the bytes, never
# from the file name or the browser's content type.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"


def empty():
    """The shape every template sees, whether or not anything is configured."""
    return {"name": "", "title": "", "logo": False, "logo_name": "", "mime": "", "path": None}


def logo_dir(database_path):
    """Where the image lives: beside the database, never inside the project."""
    return os.path.join(os.path.dirname(os.path.abspath(database_path)), "branding")


def _read_meta(conn):
    try:
        rows = conn.execute(
            "SELECT key, value FROM app_meta WHERE key IN (?, ?, ?)",
            (META_NAME, META_TITLE, META_LOGO),
        ).fetchall()
    except Exception:
        return {}
    return {row["key"]: (row["value"] or "") for row in rows}


def get(conn, database_path):
    """Everything a report needs to draw its header and footer."""
    meta = _read_meta(conn)
    info = empty()
    info["name"] = meta.get(META_NAME, "").strip()
    info["title"] = meta.get(META_TITLE, "").strip()

    logo_name = meta.get(META_LOGO, "").strip()
    if logo_name:
        path = os.path.join(logo_dir(database_path), os.path.basename(logo_name))
        if os.path.exists(path):
            info["logo"] = True
            info["logo_name"] = os.path.basename(logo_name)
            info["mime"] = mime_for_name(logo_name)
            info["path"] = path
    return info


def configured(info):
    """True when anything at all would be printed."""
    return bool(info["logo"] or info["name"] or info["title"])


def mime_for_name(filename):
    return {
        "png": "image/png",
        "jpg": "image/jpeg",
        "gif": "image/gif",
        "webp": "image/webp",
        "svg": "image/svg+xml",
    }.get(filename.rsplit(".", 1)[-1].lower(), "application/octet-stream")


def sniff_image(data, max_bytes=None):
    """Return (mime, extension) for an image we accept, or (None, error text)."""
    limit = MAX_BYTES if max_bytes is None else max_bytes
    if not data:
        return None, "الملف فاضي"
    if len(data) > limit:
        return None, "الملف أكبر من الحد المسموح (%d كيلوبايت)" % (limit // 1024)

    if data.startswith(PNG_SIGNATURE):
        return ("image/png", "png"), None
    if data.startswith(JPEG_SIGNATURE):
        return ("image/jpeg", "jpg"), None
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ("image/gif", "gif"), None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", "webp"), None

    head = data[:2048].lstrip()
    if head[:5].lower() == b"<svg " or head[:4].lower() == b"<svg" or (
        head.startswith(b"<?xml") and b"<svg" in data[:4096].lower()
    ):
        # An SVG is markup, so refuse the two things that would make it a
        # script carrier rather than a picture. It is served inside an <img>
        # with a locked-down policy as well.
        lowered = data.lower()
        if b"<script" in lowered or re.search(rb"\son[a-z]+\s*=", lowered):
            return None, "ملف SVG فيه كود. ارفع صورة PNG من غير سكربتات"
        return ("image/svg+xml", "svg"), None

    return None, "الملف مش صورة مدعومة. المسموح: PNG أو JPG أو GIF أو WebP أو SVG"


def save_text(conn, name, title):
    """Store the two lines; an empty value removes the line."""
    _write(conn, META_NAME, (name or "").strip()[:120])
    _write(conn, META_TITLE, (title or "").strip()[:120])
    conn.commit()


def save_logo(conn, database_path, data):
    """Validate and store the image. Returns an error message, or None."""
    found, error = sniff_image(data)
    if error:
        return error
    mime, extension = found

    directory = logo_dir(database_path)
    os.makedirs(directory, exist_ok=True)

    # A new name on every upload, so a browser that cached the old logo cannot
    # keep showing it after a change.
    name = "logo-%s.%s" % (secrets.token_hex(6), extension)
    with open(os.path.join(directory, name), "wb") as handle:
        handle.write(data)

    previous = _read_meta(conn).get(META_LOGO, "").strip()
    _write(conn, META_LOGO, name)
    conn.commit()
    if previous and previous != name:
        _delete_file(directory, previous)
    return None


def remove_logo(conn, database_path):
    previous = _read_meta(conn).get(META_LOGO, "").strip()
    _write(conn, META_LOGO, "")
    conn.commit()
    if previous:
        _delete_file(logo_dir(database_path), previous)


def _delete_file(directory, name):
    try:
        os.remove(os.path.join(directory, os.path.basename(name)))
    except OSError:
        pass


def _write(conn, key, value):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (key, value))
