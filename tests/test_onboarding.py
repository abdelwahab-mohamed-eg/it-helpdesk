"""Tests for the production scripts: empty database, user accounts, CSV import, backups."""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import backup_db  # noqa: E402
import db  # noqa: E402
import import_csv  # noqa: E402
import init_db  # noqa: E402

SAMPLES = os.path.join(ROOT, "samples")


def test_init_db_creates_an_empty_database_with_one_admin(tmp_path):
    db_path = str(tmp_path / "prod.db")
    assert init_db.main(["--db", db_path, "--admin-user", "boss", "--admin-password", "Secret123"]) == 0

    conn = db.connect(db_path)
    users = conn.execute("SELECT username, role FROM users").fetchall()
    assert len(users) == 1
    assert users[0]["username"] == "boss"
    assert users[0]["role"] == "admin"
    # no demo data
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0
    conn.close()


def test_init_db_is_idempotent(tmp_path):
    db_path = str(tmp_path / "prod.db")
    init_db.main(["--db", db_path, "--admin-password", "Secret123"])
    assert init_db.main(["--db", db_path]) == 0
    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    conn.close()


def test_reset_password_changes_the_hash(tmp_path, capsys):
    db_path = str(tmp_path / "prod.db")
    init_db.main(["--db", db_path, "--admin-password", "Secret123"])
    conn = db.connect(db_path)
    before = conn.execute("SELECT password_hash FROM users WHERE username = 'admin'").fetchone()[0]
    conn.close()

    assert init_db.main(["--db", db_path, "--reset-admin-password", "admin"]) == 0
    printed = capsys.readouterr().out
    assert "New password for 'admin'" in printed

    conn = db.connect(db_path)
    after = conn.execute("SELECT password_hash FROM users WHERE username = 'admin'").fetchone()[0]
    conn.close()
    assert before != after


def test_import_csv_twice_updates_instead_of_duplicating(tmp_path):
    db_path = str(tmp_path / "prod.db")
    init_db.main(["--db", db_path, "--admin-password", "Secret123"])
    args = [
        "--db", db_path,
        "--employees", os.path.join(SAMPLES, "employees.csv"),
        "--assets", os.path.join(SAMPLES, "assets.csv"),
    ]

    assert import_csv.main(args) == 0
    assert import_csv.main(args) == 0

    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 6
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 5
    # four of the five sample assets name an employee email
    assert conn.execute("SELECT COUNT(*) FROM assets WHERE employee_id IS NOT NULL").fetchone()[0] == 4
    # Arabic labels in the CSV are mapped to the internal keys
    assert conn.execute("SELECT type FROM assets WHERE asset_tag = 'AST-2001'").fetchone()[0] == "laptop"
    assert conn.execute("SELECT status FROM assets WHERE asset_tag = 'AST-2005'").fetchone()[0] == "repair"
    conn.close()


def test_import_csv_reports_bad_rows_and_exits_non_zero(tmp_path):
    db_path = str(tmp_path / "prod.db")
    init_db.main(["--db", db_path, "--admin-password", "Secret123"])

    bad = tmp_path / "bad.csv"
    bad.write_text("name,type\nPrinter,طائرة\n", encoding="utf-8")
    assert import_csv.main(["--db", db_path, "--assets", str(bad)]) == 1

    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0
    conn.close()


def test_import_csv_dry_run_writes_nothing(tmp_path):
    db_path = str(tmp_path / "prod.db")
    init_db.main(["--db", db_path, "--admin-password", "Secret123"])
    args = [
        "--db", db_path,
        "--employees", os.path.join(SAMPLES, "employees.csv"),
        "--dry-run",
    ]
    assert import_csv.main(args) == 0
    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 0
    conn.close()


def test_backup_creates_a_copy_and_keeps_only_the_newest(tmp_path):
    db_path = str(tmp_path / "prod.db")
    init_db.main(["--db", db_path, "--admin-password", "Secret123"])
    out = tmp_path / "backups"

    assert backup_db.main(["--db", db_path, "--out", str(out), "--keep", "3"]) == 0
    assert len(list(out.glob("*.db"))) == 1

    # five older files, then one more backup run: only three should survive
    for index in range(5):
        stale = out / f"old-{index}.db"
        stale.write_bytes(b"stale")
        os.utime(stale, (1000 + index, 1000 + index))

    assert backup_db.main(["--db", db_path, "--out", str(out), "--keep", "3"]) == 0
    remaining = sorted(out.glob("*.db"), key=os.path.getmtime, reverse=True)
    assert len(remaining) == 3
    # the fresh backup is the newest file and must survive the pruning
    assert not remaining[0].name.startswith("old-")
