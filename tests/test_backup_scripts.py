"""The backup and restore scripts, run for real.

These are shell scripts, but they are the only thing standing between a bad
night and the company's ticket history, so the tests do not just look at them:
they build a small app directory, run the scripts against it, and check the
archive, the log, the pruning, the verification and a real restore. Docker is
not available here, so the scripts take their fallback path (snapshot the
database file with python3), which is exactly the path a bare-metal install
uses.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"


@pytest.fixture()
def app_dir(tmp_path):
    """A tiny helpdesk: scripts, a database with a few rows, and data files."""
    root = tmp_path / "app"
    (root / "scripts").mkdir(parents=True)
    (root / "data" / "branding").mkdir(parents=True)
    (root / "data" / "avatars").mkdir(parents=True)
    for name in ("backup.sh", "restore.sh", "install-backup-timer.sh"):
        shutil.copy2(SCRIPTS / name, root / "scripts" / name)

    connection = sqlite3.connect(root / "data" / "helpdesk.db")
    connection.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT);
        CREATE TABLE employees (id INTEGER PRIMARY KEY, full_name TEXT);
        CREATE TABLE assets (id INTEGER PRIMARY KEY, asset_tag TEXT);
        CREATE TABLE tickets (id INTEGER PRIMARY KEY, ref TEXT);
        INSERT INTO users (full_name) VALUES ('مدير النظام'), ('محمود سامي');
        INSERT INTO employees (full_name) VALUES ('ياسمين النجار');
        INSERT INTO assets (asset_tag) VALUES ('AST-0001'), ('AST-0002');
        INSERT INTO tickets (ref) VALUES ('HD-1001');
        """
    )
    connection.commit()
    connection.close()
    (root / "data" / "branding" / "logo-abc.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 64)
    (root / "data" / "avatars" / "user-1-abc.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"y" * 64)
    return root


def run(root, script, *args, env=None, check=True):
    environment = dict(os.environ)
    environment.update(
        {
            "APP_DIR": str(root),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        }
    )
    environment.update(env or {})
    result = subprocess.run(
        ["bash", str(root / "scripts" / script), *args],
        capture_output=True,
        text=True,
        env=environment,
        timeout=120,
    )
    if check:
        assert result.returncode == 0, result.stdout + result.stderr
    return result


def archives(root):
    return sorted((root / "backups").glob("helpdesk-backup-*.tar.gz"))


def test_a_backup_is_one_archive_with_the_database_and_the_data(app_dir):
    result = run(app_dir, "backup.sh")
    found = archives(app_dir)
    assert len(found) == 1
    assert str(found[0]) in result.stdout

    listing = subprocess.run(
        ["tar", "-tzf", str(found[0])], capture_output=True, text=True, check=True
    ).stdout
    assert "./db/helpdesk.db" in listing
    assert "./data/branding/logo-abc.png" in listing
    assert "./data/avatars/user-1-abc.png" in listing
    assert "./MANIFEST.txt" in listing
    # The live database file itself is never archived raw.
    assert "./data/helpdesk.db" not in listing


def test_the_archive_database_is_a_working_copy(app_dir):
    run(app_dir, "backup.sh")
    found = archives(app_dir)[0]
    extract = app_dir / "check"
    extract.mkdir()
    subprocess.run(["tar", "-xzf", str(found), "-C", str(extract)], check=True)

    connection = sqlite3.connect(extract / "db" / "helpdesk.db")
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2
    finally:
        connection.close()


def test_the_run_is_logged(app_dir):
    run(app_dir, "backup.sh")
    log = (app_dir / "backups" / "backup.log").read_text(encoding="utf-8")
    assert "Archive written" in log
    assert "Database snapshot" in log


def test_only_the_newest_archives_are_kept(app_dir):
    for _ in range(3):
        run(app_dir, "backup.sh", env={"KEEP": "2"})
    assert len(archives(app_dir)) == 2


def test_a_failed_backup_leaves_no_archive(app_dir):
    shutil.rmtree(app_dir / "data")  # no database, no data directory
    result = run(app_dir, "backup.sh", check=False)
    assert result.returncode != 0
    assert archives(app_dir) == []
    assert "ERROR" in (app_dir / "backups" / "backup.log").read_text(encoding="utf-8")


def test_verify_proves_the_archive_without_touching_anything(app_dir):
    run(app_dir, "backup.sh")
    found = archives(app_dir)[0]
    before = (app_dir / "data" / "helpdesk.db").stat().st_mtime_ns

    result = run(app_dir, "restore.sh", "--verify", str(found))
    assert "integrity_check: ok" in result.stdout
    assert "assets" in result.stdout
    assert "PASS" in result.stdout
    assert (app_dir / "data" / "helpdesk.db").stat().st_mtime_ns == before
    assert len(archives(app_dir)) == 1


def test_verify_rejects_a_broken_archive(app_dir):
    run(app_dir, "backup.sh")
    found = archives(app_dir)[0]
    broken = app_dir / "backups" / "broken.tar.gz"
    broken.write_bytes(found.read_bytes()[:120])

    result = run(app_dir, "restore.sh", "--verify", str(broken), check=False)
    assert result.returncode != 0
    assert "FAIL" in result.stdout + result.stderr


def test_a_restore_puts_the_database_and_the_data_back(app_dir):
    run(app_dir, "backup.sh")
    found = archives(app_dir)[0]

    # Change the live state the way a bad afternoon would.
    connection = sqlite3.connect(app_dir / "data" / "helpdesk.db")
    connection.execute("INSERT INTO users (full_name) VALUES ('مستخدم زيادة')")
    connection.commit()
    connection.close()
    shutil.rmtree(app_dir / "data" / "branding")

    result = run(app_dir, "restore.sh", "--yes", str(found))
    assert "DONE" in result.stdout

    connection = sqlite3.connect(app_dir / "data" / "helpdesk.db")
    try:
        assert connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 2
    finally:
        connection.close()
    assert (app_dir / "data" / "branding" / "logo-abc.png").exists()
    assert (app_dir / "data" / "avatars" / "user-1-abc.png").exists()

    # And the state it replaced was kept, so a wrong restore is undoable.
    assert len(archives(app_dir)) >= 2


def test_a_restore_refuses_without_confirmation(app_dir):
    run(app_dir, "backup.sh")
    found = archives(app_dir)[0]
    result = subprocess.run(
        ["bash", str(app_dir / "scripts" / "restore.sh"), str(found)],
        input="no\n",
        capture_output=True,
        text=True,
        env={**os.environ, "APP_DIR": str(app_dir)},
        timeout=120,
    )
    assert result.returncode != 0
    assert "nothing was changed" in result.stdout + result.stderr


def test_the_installer_writes_a_daily_timer(app_dir, tmp_path):
    units = tmp_path / "units"
    result = run(
        app_dir, "install-backup-timer.sh", env={"UNIT_DIR": str(units), "AT": "02:30"}
    )
    service = (units / "it-helpdesk-backup.service").read_text(encoding="utf-8")
    timer = (units / "it-helpdesk-backup.timer").read_text(encoding="utf-8")

    assert "scripts/backup.sh" in service
    # The Drive copy rides along in the same job, not a second timer.
    assert "ExecStartPost=/bin/bash" in service
    assert "scripts/upload-drive.sh" in service
    assert "WorkingDirectory=" + str(app_dir) in service
    assert "OnCalendar=*-*-* 02:30:00" in timer
    assert "Persistent=true" in timer
    assert "02:30" in result.stdout

    # Running it twice is fine and produces the same files.
    run(app_dir, "install-backup-timer.sh", env={"UNIT_DIR": str(units), "AT": "02:30"})
    assert (units / "it-helpdesk-backup.timer").read_text(encoding="utf-8") == timer
