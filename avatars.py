"""Profile photos for the people who sign in.

Like the report logo, a photo belongs to the server, not to the repository: it
is written to an `avatars` folder beside the database file, which the
deployment keeps on a mounted volume. A fresh clone therefore has no photos at
all, and nobody's face ever lands in git.
"""

import os
import secrets

import branding

# A profile photo is shown as a 36-pixel circle, so two megabytes is already
# generous: it leaves room for a phone photo without letting a careless upload
# fill the disk.
MAX_BYTES = 2 * 1024 * 1024

# What we accept. SVG is left out on purpose: an avatar is never worth serving
# markup back to a browser.
ALLOWED = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
}


def avatar_dir(database_path):
    """Where the photos live: beside the database, never inside the project."""
    return os.path.join(os.path.dirname(os.path.abspath(database_path)), "avatars")


def save(database_path, user_id, data):
    """Validate and store one photo. Returns (file name, error)."""
    found, error = branding.sniff_image(data, max_bytes=MAX_BYTES)
    if error:
        return None, error
    mime, extension = found
    if mime not in ALLOWED:
        return None, "ارفع صورة PNG أو JPG أو GIF أو WebP"
    directory = avatar_dir(database_path)
    os.makedirs(directory, exist_ok=True)
    # A fresh name on every upload, so a browser that cached the old picture
    # cannot keep showing it after a change.
    name = "user-%s-%s.%s" % (int(user_id), secrets.token_hex(6), extension)
    with open(os.path.join(directory, name), "wb") as handle:
        handle.write(data)
    return name, None


def delete(database_path, name):
    """Remove a stored photo; a missing file is not an error."""
    if not name:
        return
    try:
        os.remove(os.path.join(avatar_dir(database_path), os.path.basename(name)))
    except OSError:
        pass


def path_for(database_path, name):
    """The stored file for a name, or None when it is not there."""
    if not name:
        return None
    path = os.path.join(avatar_dir(database_path), os.path.basename(name))
    return path if os.path.exists(path) else None


def mime_for(name):
    return branding.mime_for_name(name)
