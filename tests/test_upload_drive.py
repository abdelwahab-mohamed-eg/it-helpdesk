"""The Google Drive half of the backup, tested against a stand-in rclone.

rclone is not installed on this machine and the real Drive is not reachable from
a test, so the tests put a small fake `rclone` on PATH that keeps a "remote" as
a plain directory and answers the same subcommands. That is enough to prove the
parts that actually matter: which archive is picked, that it lands with the
right size, that the remote is pruned to fourteen, that a second run is free,
and that a machine with no rclone or no remote simply skips.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"

FAKE_RCLONE = """#!/usr/bin/env bash
# A stand-in for rclone: a "remote" is a directory, and the commands used by
# upload-drive.sh are answered from it.
set -eu
ROOT="${FAKE_REMOTE_ROOT:?}"
command="${1:-}"; shift || true
last="${!#}"

case "$command" in
  listremotes)
    printf '%s:\\n' "${FAKE_REMOTE_NAME:-gdrive}"
    ;;
  config)
    # config show gdrive:  -> pretend it is a drive remote
    echo "type = drive"
    ;;
  mkdir)
    mkdir -p "$ROOT"
    ;;
  copyto)
    src="$1"
    cp "$src" "$ROOT/$(basename "$last")"
    ;;
  deletefile)
    rm -f "$ROOT/$(basename "$last")"
    ;;
  lsf)
    format=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --format) format="$2"; shift 2 ;;
        --format=*) format="${1#--format=}"; shift ;;
        *) shift ;;
      esac
    done
    if [ ! -d "$ROOT" ]; then exit 0; fi
    for f in "$ROOT"/*; do
      [ -e "$f" ] || continue
      name="$(basename "$f")"
      case "$format" in
        sp) printf '%s;%s\\n' "$(stat -c %s "$f")" "$name" ;;
        tp) printf '%s  %s\\n' "$(date -r "$f" '+%Y-%m-%d %H:%M:%S')" "$name" ;;
        *) printf '%s\\n' "$name" ;;
      esac
    done
    ;;
  *)
    echo "fake rclone: unsupported command $command" >&2
    exit 1
    ;;
esac
"""


@pytest.fixture()
def setup(tmp_path):
    """An app folder with archives, plus a fake rclone and a fake remote."""
    app = tmp_path / "app"
    (app / "scripts").mkdir(parents=True)
    (app / "backups").mkdir()
    shutil.copy2(SCRIPTS / "upload-drive.sh", app / "scripts" / "upload-drive.sh")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "rclone"
    fake.write_text(FAKE_RCLONE, encoding="utf-8")
    fake.chmod(0o755)

    remote = tmp_path / "drive"
    remote.mkdir()

    return {"app": app, "bin": bin_dir, "remote": remote, "tmp": tmp_path}


def make_archive(setup, stamp):
    path = setup["app"] / "backups" / f"helpdesk-backup-{stamp}.tar.gz"
    path.write_bytes(b"x" * (100 + len(stamp)))
    return path


def run(setup, *args, env=None):
    environment = dict(os.environ)
    environment.update(
        {
            "APP_DIR": str(setup["app"]),
            "PATH": f"{setup['bin']}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "FAKE_REMOTE_ROOT": str(setup["remote"]),
        }
    )
    environment.update(env or {})
    return subprocess.run(
        ["bash", str(setup["app"] / "scripts" / "upload-drive.sh"), *args],
        capture_output=True,
        text=True,
        env=environment,
        timeout=120,
    )


def log(setup):
    return (setup["app"] / "backups" / "backup.log").read_text(encoding="utf-8")


def test_the_newest_archive_is_uploaded(setup):
    make_archive(setup, "20261219-023000")
    newest = make_archive(setup, "20261221-023000")

    result = run(setup)
    assert result.returncode == 0, result.stdout + result.stderr
    uploaded = sorted(p.name for p in setup["remote"].iterdir())
    assert uploaded == [newest.name]
    assert "Uploaded and verified" in log(setup)
    assert newest.name in result.stdout


def test_a_second_run_changes_nothing(setup):
    make_archive(setup, "20261221-023000")
    first = run(setup)
    second = run(setup)
    assert first.returncode == 0 and second.returncode == 0
    assert len(list(setup["remote"].iterdir())) == 1


def test_the_remote_is_pruned_to_fourteen(setup):
    for day in range(1, 18):
        make_archive(setup, f"202612{day:02d}-023000")
        result = run(setup)
        assert result.returncode == 0, result.stdout + result.stderr

    kept = sorted(p.name for p in setup["remote"].iterdir())
    assert len(kept) == 14
    assert kept[-1] == "helpdesk-backup-20261217-023000.tar.gz"
    assert kept[0] == "helpdesk-backup-20261204-023000.tar.gz"
    assert "Remote keeps the newest 14" in log(setup)


def test_a_specific_archive_can_be_named(setup):
    older = make_archive(setup, "20261219-023000")
    make_archive(setup, "20261221-023000")
    result = run(setup, str(older))
    assert result.returncode == 0
    assert [p.name for p in setup["remote"].iterdir()] == [older.name]


def test_without_a_remote_it_skips_cleanly(setup):
    make_archive(setup, "20261221-023000")
    # A fake rclone that knows no remotes.
    broken = setup["bin"] / "rclone"
    broken.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    broken.chmod(0o755)

    result = run(setup)
    assert result.returncode == 0
    assert "is not configured" in log(setup)


def test_no_local_archive_is_an_error(setup):
    result = run(setup)
    assert result.returncode != 0
    assert "no archive" in log(setup)


def test_a_size_mismatch_fails_loudly(setup):
    make_archive(setup, "20261221-023000")
    # A fake rclone that claims a different size for everything it lists.
    liar = setup["bin"] / "rclone"
    liar.write_text(
        FAKE_RCLONE.replace('"$(stat -c %s "$f")"', '"1"'), encoding="utf-8"
    )
    liar.chmod(0o755)

    result = run(setup)
    assert result.returncode != 0
    assert "not the right size" in log(setup)
