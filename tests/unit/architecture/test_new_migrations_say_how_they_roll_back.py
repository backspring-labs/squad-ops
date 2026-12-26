"""Every new migration says whether the revision before it still runs on the migrated database
(SIP-0119 §3.7; #3532).

A rollback reads it. ``compatible`` leaves the database alone; ``restore`` puts the backup back, which
loses what was written since and needs the owner's word. Bug caught: a migration that drops or
rewrites something and doesn't say so, found by the old revision when it is already back in service.

The migrations that were there when the rule came say nothing, and stay as they are. They are named by
number, and not by "up to 2305": the ranges in ``infra/migrations/README.md`` give most new files a
lower number than that.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_MIGRATIONS = Path(__file__).resolve().parents[3] / "infra" / "migrations"
_WORDS = ("compatible", "restore")
_LINES_READ = 10
_BEFORE_THE_RULE = frozenset(
    """
    001 002 003 004 005 006 007 1000 1010 1020 1030 1040 1050 1051 1052 1053 1054 1055 1100 1110
    1120 1130 1140 1150 1160 1161 1162 1400 1500 1510 1600 1610 1620 1630 1640 1650 1660 1670 1680
    1690 1695 1696 1697 1698 1699 1700 1701 1710 1720 1730 1731 1740 1750 1760 1770 1780 1781 1790
    1791 1792 1793 1794 1795 1800 1801 1802 1803 1804 1805 1806 1807 1808 1809 1810 1900 1910 1920
    1930 1940 1950 1960 1970 1980 1990 1991 1992 2000 2001 2002 2003 2004 2005 2100 2101 2102 2103
    2104 2200 2201 2202 2203 2204 2300 2301 2302 2303 2304 2305
    """.split()
)


def problem(name: str, sql: str) -> str | None:
    """What is wrong with the migration's declaration, or ``None``."""
    if name.split("_")[0] in _BEFORE_THE_RULE:
        return None
    said = re.findall(r"^-- rollback:(.*)$", "\n".join(sql.splitlines()[:_LINES_READ]), re.M)
    if not said:
        return f"{name}: no `-- rollback:` line in its first {_LINES_READ}"
    if len(said) > 1:
        return f"{name}: says it {len(said)} times"
    if said[0].strip() not in _WORDS:
        return f"{name}: `{said[0].strip()}` is neither of {', '.join(_WORDS)}"
    return None


def test_every_new_migration_says_how_a_rollback_treats_it():
    files = {p.name: p.read_text(encoding="utf-8") for p in _MIGRATIONS.glob("*.sql")}

    assert "2306_box_deploy_hold.sql" in files
    assert [p for p in (problem(n, s) for n, s in sorted(files.items())) if p] == []


@pytest.mark.parametrize(
    ("name", "sql", "wrong"),
    [
        ("2307_x.sql", "-- 2307_x.sql\n-- rollback: compatible\n", None),
        ("2307_x.sql", "-- 2307_x.sql\n-- rollback: restore\n", None),
        ("2307_x.sql", "\n" * 9 + "-- rollback: restore\n", None),
        ("2305_remote_worker_launcher.sql", "-- said nothing\n", None),
        ("2307_x.sql", "-- 2307_x.sql\n", "no `-- rollback:` line"),
        ("2307_x.sql", "\n" * 10 + "-- rollback: restore\n", "no `-- rollback:` line"),
        ("1056_x.sql", "-- 1056_x.sql\n", "no `-- rollback:` line"),
        ("2307_x.sql", "-- rollback: maybe\n", "`maybe` is neither"),
        ("2307_x.sql", "-- rollback:\n", "`` is neither"),
        ("2307_x.sql", "-- rollback: compatible, mostly\n", "`compatible, mostly` is neither"),
        ("2307_x.sql", "-- rollback: compatible\n-- rollback: restore\n", "says it 2 times"),
    ],
    ids=[
        "compatible",
        "restore",
        "on the tenth line",
        "from before the rule",
        "says nothing",
        "on the eleventh line",
        "a new file in an older range",
        "another word",
        "no word",
        "a word with a reservation",
        "both words",
    ],
)
def test_a_declaration_is_one_of_two_words_near_the_top(name, sql, wrong):
    found = problem(name, sql)

    assert found is None if wrong is None else wrong in found
