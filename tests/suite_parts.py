"""``--part K/N``: run one of N parts of whatever pytest collected, for CI's machines.

``.github/workflows/ci.yml`` runs the unit suite, the prose lane and the integration suite on several
machines at once, each with its own part. Every machine collects the same tests and works out the same
parts from them, so a test is in exactly one part: there's no list a new test file could be missing from.

The parts are balanced by time, not by count: 65 of about 1,200 files hold nearly all of it. The seconds
are in ``suite_parts.yaml``. A wrong or missing number makes a part slower, and never drops a test.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest
import yaml

SECONDS = Path(__file__).with_name("suite_parts.yaml")

#: What a file that ``suite_parts.yaml`` doesn't list takes, on average.
UNLISTED = 0.3

Seconds = Mapping[str, float | Mapping[str, float]]


def parse_part(text: str) -> tuple[int, int]:
    """``"2/4"`` as (2, 4)."""
    found = re.fullmatch(r"(\d+)/(\d+)", text)
    part, of = (int(found[1]), int(found[2])) if found else (0, 0)
    if not 1 <= part <= of:
        raise pytest.UsageError(
            f"--part takes K/N with K from 1 to N, such as 2/4, and not {text!r}"
        )
    return part, of


def unit_of(nodeid: str, seconds: Seconds) -> str:
    """What stays together: the test's file, or the test itself where the file's tests are listed."""
    file = nodeid.split("::")[0]
    return nodeid.split("[")[0] if isinstance(seconds.get(file), Mapping) else file


def assign(units: Iterable[str], of: int, seconds: Seconds) -> dict[str, int]:
    """Each unit's part, 1 to ``of``: the longest first, each to the part with the least so far."""

    def takes(unit: str) -> float:
        file, _, test = unit.partition("::")
        listed = seconds.get(file, UNLISTED)
        return listed.get(test, UNLISTED) if isinstance(listed, Mapping) else listed

    held = [0.0] * of
    parts = {}
    for unit in sorted(set(units), key=lambda u: (-takes(u), u)):
        least = held.index(min(held))
        held[least] += takes(unit)
        parts[unit] = least + 1
    return parts


def keep_this_part(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Leave only this part's tests in ``items``. Without ``--part``, leave them all."""
    asked = config.getoption("--part")
    if not asked:
        return
    part, of = parse_part(asked)
    seconds = yaml.safe_load(SECONDS.read_text(encoding="utf-8"))
    parts = assign((unit_of(item.nodeid, seconds) for item in items), of, seconds)
    mine, others = [], []
    for item in items:
        (mine if parts[unit_of(item.nodeid, seconds)] == part else others).append(item)
    items[:] = mine
    config.hook.pytest_deselected(items=others)
