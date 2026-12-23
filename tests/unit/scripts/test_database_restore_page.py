"""The restore page's own block (``docs/ops/database_restore.md`` §4), run as it is written against a
stand-in ``docker``. A rename that Postgres refuses ends it: until 2026-12-23 it went on to
``pg_restore``, which put the backup's rows into the database still in service.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAGE = (ROOT / "docs/ops/database_restore.md").read_text(encoding="utf-8")

#: ``psql`` as it answers here: it goes on after a refused statement, and exits 0, unless it is told
#: to stop at an error.
DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$CALLS"
case " $* " in
  *" psql "*" ON_ERROR_STOP=1 "*) exit "$REFUSED" ;;
  *" pg_restore "*) cat > /dev/null ;;
esac
"""


def _section(number: int) -> str:
    return re.search(rf"^## {number}\. .*?(?=^## |\Z)", PAGE, re.S | re.M).group()


def _follow_section_4(folder: Path, *, refused: bool) -> tuple[list[str], str]:
    """Each call the block made to ``docker``, and what it printed."""
    [block] = re.findall(r"^```bash\n(.*?)^```", _section(4), re.S | re.M)
    dump, calls, docker = folder / "a.dump", folder / "calls", folder / "docker"
    dump.write_text("a backup")
    docker.write_text(DOCKER)
    docker.chmod(0o755)
    written = block.replace("~/squadops-backups/squadops-<the chosen time>.dump", str(dump))
    assert str(dump) in written, "the page names its backup another way"
    ran = subprocess.run(
        ["bash", "-c", written],
        env={
            "PATH": f"{folder}:{os.environ['PATH']}",
            "CALLS": str(calls),
            "REFUSED": str(int(refused)),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    return calls.read_text().splitlines(), ran.stdout


@pytest.mark.parametrize("refused", [True, False])
def test_a_refused_rename_never_reaches_the_restore(tmp_path, refused):
    calls, said = _follow_section_4(tmp_path, refused=refused)

    assert ["pg_restore" in c for c in calls] == ([False] if refused else [False, True])
    assert said == f"exit {int(refused)}\n"


def test_the_kept_database_has_one_name_in_every_section(tmp_path):
    """Postgres makes an unquoted name lower case, and ``pg_dump -d`` takes one as it is typed."""
    [rename, _restore], _ = _follow_section_4(tmp_path, refused=False)
    [kept] = re.findall(r"rename to (squadops_before_restore_\S+)", rename)

    assert kept == kept.lower()
    prefix = kept.rpartition("_")[0]
    assert f"-d {prefix}_<stamp>" in _section(8)
    assert f"alter database {prefix}_<stamp> rename to squadops" in _section(8)
