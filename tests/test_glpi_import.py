"""Tests for the GLPI importer (samples/glpi holds a small, realistic export)."""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import db  # noqa: E402
import import_glpi  # noqa: E402
import init_db  # noqa: E402

GLPI = os.path.join(ROOT, "samples", "glpi")


def sample(name):
    return os.path.join(GLPI, name)


def full_import_args(db_path):
    return [
        "--db", db_path,
        "--users", sample("glpi_users.csv"),
        "--computers", sample("glpi_computers.csv"),
        "--printers", sample("glpi_printers.csv"),
        "--network", sample("glpi_network.csv"),
        "--tickets", sample("glpi_tickets.csv"),
        "--locations", sample("glpi_locations.csv"),
        "--states", sample("glpi_states.csv"),
        "--groups", sample("glpi_groups.csv"),
        "--type-map", sample("glpi_types.csv"),
        "--user-map", sample("glpi_users.csv"),
    ]


@pytest.fixture()
def empty_db(tmp_path):
    db_path = str(tmp_path / "glpi.db")
    init_db.main(["--db", db_path, "--admin-password", "Secret123"])
    return db_path


def test_glpi_import_maps_users_assets_and_tickets(empty_db):
    assert import_glpi.main(full_import_args(empty_db)) == 0

    conn = db.connect(empty_db)

    # Disabled GLPI accounts (is_active = 0) are skipped: 5 users -> 4 employees.
    employees = conn.execute("SELECT full_name, department, email FROM employees ORDER BY id").fetchall()
    assert len(employees) == 4
    assert employees[0]["full_name"] == "منى عبد الرحمن"
    assert employees[0]["department"] == "الموارد البشرية"      # resolved through the groups export
    assert employees[0]["email"] == "mona.abdelrahman@example.com"

    assets = {
        row["name"]: row
        for row in conn.execute(
            """
            SELECT a.*, e.full_name AS employee FROM assets a
            LEFT JOIN employees e ON e.id = a.employee_id
            """
        )
    }
    assert len(assets) == 8

    laptop = assets["PC-COMPTA-01"]
    assert laptop["asset_tag"] == "AST-3001"          # otherserial becomes the asset tag
    assert laptop["type"] == "laptop"                 # computertypes_id -> Notebook
    assert laptop["status"] == "in_use"               # states_id -> In use
    assert laptop["location"] == "المقر الرئيسي"
    assert laptop["employee"] == "أحمد الشاذلي"        # users_id -> user map -> employee
    assert laptop["purchase_date"] == "2024-03-12"
    assert "GLPI id: 101" in laptop["notes"]
    assert "Manufacturer: Dell" in laptop["notes"]

    assert assets["PC-FIN-01"]["status"] == "repair"   # Under repair
    assert assets["IMP-ETAGE-1"]["type"] == "printer"
    assert assets["SW-CORE-01"]["type"] == "network"
    assert assets["SW-CORE-01"]["employee"] is None
    # items without an inventory number still get a tag
    assert assets["PC-FIN-01"]["asset_tag"].startswith("AST-")

    tickets = conn.execute("SELECT * FROM tickets ORDER BY id").fetchall()
    assert len(tickets) == 3
    for ticket in tickets:
        assert ticket["status"] == "closed"            # historical, not in the open queue
        assert ticket["resolved_at"] is not None
        assert "<p>" not in ticket["description"]      # HTML stripped
    assert tickets[0]["created_at"] == "2026-09-14 09:12:00"
    assert tickets[0]["resolved_at"] == "2026-09-14 13:40:00"
    assert tickets[0]["requester_id"] is not None

    conn.close()


def test_glpi_import_is_idempotent(empty_db):
    assert import_glpi.main(full_import_args(empty_db)) == 0
    assert import_glpi.main(full_import_args(empty_db)) == 0

    conn = db.connect(empty_db)
    assert conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 4
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 8
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 3
    conn.close()


def test_glpi_import_dry_run_writes_nothing(empty_db):
    args = full_import_args(empty_db) + ["--dry-run"]
    assert import_glpi.main(args) == 0

    conn = db.connect(empty_db)
    assert conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0
    conn.close()


def test_glpi_import_refuses_the_wrong_file(empty_db):
    # a dropdown export passed as --users must be rejected, not turned into junk employees
    with pytest.raises(SystemExit):
        import_glpi.main(["--db", empty_db, "--users", sample("glpi_states.csv")])

    conn = db.connect(empty_db)
    assert conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 0
    conn.close()
