"""The pages that put a database back (``docs/ops/database_restore.md`` §4 for ``squadops``,
``docs/ops/keycloak-operations.md`` §4 for ``keycloak``), run as they are written against a stand-in
``docker``. A rename that Postgres refuses ends the block: until 2026-12-23 the first page's went on
to ``pg_restore``, which put the backup's rows into the database still in service.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

PAGES = Path(__file__).resolve().parents[3] / "docs/ops"
RESTORES = [("database_restore.md", "squadops"), ("keycloak-operations.md", "keycloak")]

#: ``psql`` as it answers here: it goes on after a refused statement, and exits 0, unless it is told
#: to stop at an error.
DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$CALLS"
case " $* " in
  *" psql "*" ON_ERROR_STOP=1 "*) exit "$REFUSED" ;;
  *" pg_restore "*) cat > /dev/null ;;
esac
"""


def _section(page: str, number: int) -> str:
    text = (PAGES / page).read_text(encoding="utf-8")
    return re.search(rf"^## {number}\. .*?(?=^## |\Z)", text, re.S | re.M).group()


def _follow(page: str, database: str, folder: Path, *, refused: bool) -> tuple[list[str], str]:
    """Each call the page's restore made to ``docker``, and what it printed."""
    blocks = re.findall(r"^```bash\n(.*?)^```", _section(page, 4), re.S | re.M)
    [block] = [b for b in blocks if "pg_restore" in b]
    dump, calls, docker = folder / "a.dump", folder / "calls", folder / "docker"
    dump.write_text("a backup")
    docker.write_text(DOCKER)
    docker.chmod(0o755)
    named = f"~/squadops-backups/{database}-<the chosen time>.dump"
    assert named in block, "the page names its backup another way"
    ran = subprocess.run(
        ["bash", "-c", block.replace(named, str(dump))],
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


@pytest.mark.parametrize(("page", "database"), RESTORES)
@pytest.mark.parametrize("refused", [True, False])
def test_a_refused_rename_never_reaches_the_restore(tmp_path, page, database, refused):
    calls, said = _follow(page, database, tmp_path, refused=refused)

    assert ["pg_restore" in c for c in calls] == ([False] if refused else [False, True])
    assert said == f"exit {int(refused)}\n"


@pytest.mark.parametrize(("page", "database"), RESTORES)
def test_the_kept_database_has_the_name_the_way_back_types(tmp_path, page, database):
    """Postgres makes an unquoted name lower case, and ``pg_dump -d`` takes one as it is typed."""
    [rename, _restore], _ = _follow(page, database, tmp_path, refused=False)
    [kept] = re.findall(rf"rename to ({database}_before_restore_\S+)", rename)
    way_back = _section("database_restore.md", 8).replace("squadops", database)

    assert kept == kept.lower()
    name = f"{kept.rpartition('_')[0]}_<stamp>"
    assert f"-d {name}" in way_back
    assert f"alter database {name} rename to {database}`" in way_back
