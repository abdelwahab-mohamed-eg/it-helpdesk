"""Configuration for the helpdesk.

Values come from `config.ini` next to this file, and environment variables
override it (that is how the Docker image and the Windows service are set up).
A relative database path is resolved against the project folder, so the app
behaves the same no matter which directory it is started from.
"""

import configparser
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = Path(os.environ.get("IT_HELPDESK_CONFIG", BASE_DIR / "config.ini"))


@dataclass
class Settings:
    host: str
    port: int
    database: str
    secret_key: str


def _secret_key(configured: str) -> str:
    """Use the configured key, or keep one in secret.key so logins survive a restart."""
    if configured and configured not in ("change-me", "dev-only-secret-change-me"):
        return configured

    path = BASE_DIR / "secret.key"
    if path.exists():
        stored = path.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    key = secrets.token_hex(32)
    path.write_text(key, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def load() -> Settings:
    parser = configparser.ConfigParser()
    # utf-8-sig: PowerShell's Set-Content writes a BOM, which configparser
    # would otherwise read as part of the first section name.
    parser.read(CONFIG_FILE, encoding="utf-8-sig")

    host = os.environ.get("IT_HELPDESK_HOST") or parser.get("server", "host", fallback="0.0.0.0")

    port_text = (
        os.environ.get("IT_HELPDESK_PORT")
        or os.environ.get("PORT")
        or parser.get("server", "port", fallback="8080")
    )
    try:
        port = int(port_text)
    except ValueError:
        raise SystemExit(f"Invalid port '{port_text}' in {CONFIG_FILE}")

    db_setting = (
        os.environ.get("IT_HELPDESK_DB")
        or parser.get("app", "database", fallback="helpdesk.db")
    ).strip()
    database = db_setting if os.path.isabs(db_setting) else str(BASE_DIR / db_setting)

    configured_secret = (
        os.environ.get("SECRET_KEY") or parser.get("app", "secret_key", fallback="")
    ).strip()

    return Settings(
        host=host,
        port=port,
        database=database,
        secret_key=_secret_key(configured_secret),
    )
