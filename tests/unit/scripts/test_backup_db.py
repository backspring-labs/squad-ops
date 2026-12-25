"""``backup_db.sh``, run whole against a ``docker`` that answers as the box's would (#3741).

The script and its comparison are the real ones. The box's Docker and its backups are never reached.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit]

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "ops" / "backup_db.sh"

#: The database in service answers BEFORE until it has been dumped, and AFTER from then on.
DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$BOX/calls"
case "$*" in
  "ps "*) echo a-container ;;
  *pg_dump*) touch "$BOX/dumped"; echo "a dump" ;;
  *pg_restore*) cat > "$BOX/restored"; if [ -n "$RESTORE_ERROR" ]; then echo "$RESTORE_ERROR" >&2; exit 1; fi ;;
  *"-d squadops_restore_check "*count*) echo "$RESTORED" ;;
  *"-d squadops "*count*)
    if [ -f "$BOX/dumped" ]; then said="$AFTER"; else said="$BEFORE"; fi
    if [ "$said" = refused ]; then echo "psql: error: refused" >&2; exit 2; fi
    echo "$said" ;;
esac
"""


def _run(tmp_path: Path, mode: str, *, before="", restored, after, restore_error=""):
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text(DOCKER)
    docker.chmod(0o755)
    backups = tmp_path / "backups"
    backups.mkdir()
    if mode == "--verify-only":
        (backups / "squadops-20261201T090000Z.dump").write_text("an older dump")
        (tmp_path / "dumped").touch()
    return subprocess.run(
        ["bash", str(SCRIPT), mode],
        env={
            **os.environ,
            "PATH": f"{docker.parent}{os.pathsep}{os.environ['PATH']}",
            "BOX": str(tmp_path),
            "BACKUP_DIR": str(backups),
            "BEFORE": before,
            "AFTER": after,
            "RESTORED": restored,
            "RESTORE_ERROR": restore_error,
        },
        capture_output=True,
        text=True,
        timeout=30,
        umask=0o022,
    )


@pytest.mark.parametrize(
    ("before", "restored", "after"),
    [
        ("3 5 2", "3 5 2", "3 5 2"),
        ("3 5 2", "3 6 2", "4 8 3"),
        ("9 9 9", "10 10 10", "10 11 10"),
    ],
    ids=["nothing-writes", "a-campaign-writes", "counts-compare-as-numbers"],
)
def test_a_dump_with_the_rows_the_database_had_is_verified(tmp_path, before, restored, after):
    done = _run(tmp_path, "--verify", before=before, restored=restored, after=after)

    assert done.returncode == 0, done.stderr
    assert "restore verified" in done.stderr
    assert (tmp_path / "restored").read_text() == "a dump\n"


@pytest.mark.parametrize(
    ("before", "restored", "after"),
    [
        ("3 5 2", "0 0 0", "3 5 2"),
        ("3 5 2", "3 4 2", "3 9 2"),
        ("3 5 2", "3 5 3", "3 5 2"),
        ("3 5 2", "3 5", "3 5 2"),
        ("3 5 2", "", "3 5 2"),
    ],
    ids=["structure-only", "a-row-lost", "a-row-too-many", "a-table-unread", "nothing-read"],
)
def test_a_dump_with_other_rows_fails(tmp_path, before, restored, after):
    done = _run(tmp_path, "--verify", before=before, restored=restored, after=after)

    assert done.returncode == 1
    assert "RESTORE MISMATCH" in done.stderr
    assert "restore verified" not in done.stderr


@pytest.mark.parametrize(
    ("restored", "now", "verified"),
    [
        ("3 5 2", "3 9 2", True),
        ("0 0 0", "3 9 2", False),
        ("3 5 0", "3 9 2", False),
        ("3 10 2", "3 9 2", False),
        ("0 0 0", "0 0 0", True),
    ],
    ids=["rows-added-since", "structure-only", "one-table-empty", "more-than-now", "a-new-deploy"],
)
def test_an_older_dump_holds_rows_wherever_the_database_does(tmp_path, restored, now, verified):
    done = _run(tmp_path, "--verify-only", restored=restored, after=now)

    assert (done.returncode == 0) is verified, done.stderr
    assert ("restore verified" in done.stderr) is verified
    assert "pg_dump" not in (tmp_path / "calls").read_text()


@pytest.mark.parametrize(
    ("before", "after", "restore_error", "said"),
    [
        ("3 5 2", "3 5 2", "pg_restore: error: broken", "NOT a usable backup"),
        ("refused", "3 5 2", "", "refused"),
        ("3 5 2", "refused", "", "refused"),
    ],
    ids=["the-restore-fails", "no-count-before", "no-count-after"],
)
def test_a_proof_that_could_not_be_made_fails(tmp_path, before, after, restore_error, said):
    done = _run(
        tmp_path,
        "--verify",
        before=before,
        restored="3 5 2",
        after=after,
        restore_error=restore_error,
    )

    assert done.returncode != 0
    assert said in done.stderr
    assert "restore verified" not in done.stderr


def test_a_dump_is_readable_by_the_account_that_made_it_and_no_other(tmp_path):
    """The database holds what the routes withhold. Until 2026-12-23 a dump took the shell's own
    permissions, and only the home folder above it kept another account out."""
    ran = _run(tmp_path, "dump", restored="", after="")

    [dump] = (tmp_path / "backups").glob("*.dump")
    assert (ran.returncode, dump.read_text()) == (0, "a dump\n")
    assert oct(dump.stat().st_mode & 0o777) == "0o600"
