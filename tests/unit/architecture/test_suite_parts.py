"""CI runs the unit and integration suites in parts, one machine each (``tests/suite_parts.py``).

Bugs caught: a test that no machine runs, or two do; a part that takes far longer than the others; and
a required check that reads green while a part failed, was cancelled or never ran. GitHub counts a
required job that was skipped as passed, so the last one would let a red change merge.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml

from tests.suite_parts import SECONDS, UNLISTED, assign, parse_part, unit_of

_REPO = Path(__file__).resolve().parents[3]
_JOBS = yaml.safe_load((_REPO / ".github" / "workflows" / "ci.yml").read_text())["jobs"]
_SECONDS = yaml.safe_load(SECONDS.read_text())

#: Each required check, the job that runs its parts, and the tests that job divides.
_CHECKS = [
    ("lint + regression", "regression-parts", "tests/unit"),
    ("integration", "integration-parts", "tests/integration"),
]


def _gate(check: str) -> dict:
    [job] = [job for job in _JOBS.values() if job.get("name") == check]
    return job


def _units(tree: str) -> list[str]:
    units = []
    for path in sorted((_REPO / tree).rglob("test_*.py")):
        file = path.relative_to(_REPO).as_posix()
        listed = _SECONDS.get(file)
        units += [f"{file}::{t}" for t in listed] if isinstance(listed, Mapping) else [file]
    return units


def _takes(unit: str) -> float:
    file, _, test = unit.partition("::")
    listed = _SECONDS.get(file, UNLISTED)
    return listed[test] if isinstance(listed, Mapping) else listed


# --- the parts ------------------------------------------------------------------------------


@pytest.mark.parametrize(("check", "parts", "tree"), _CHECKS)
def test_ci_runs_every_part_and_each_takes_about_as_long(check, parts, tree):
    numbers = _JOBS[parts]["strategy"]["matrix"]["part"]
    held = Counter()
    for unit, part in assign(_units(tree), len(numbers), _SECONDS).items():
        held[part] += _takes(unit)

    assert numbers == list(range(1, len(numbers) + 1))
    assert sorted(held) == numbers
    assert max(held.values()) <= 1.1 * sum(held.values()) / len(numbers), held


def test_two_machines_that_list_the_tests_differently_agree_on_the_parts():
    units = _units("tests/unit")

    assert assign(units, 4, _SECONDS) == assign(reversed(units), 4, _SECONDS)


def test_a_file_stays_whole_unless_its_tests_are_listed():
    seconds = {"tests/a.py": 90, "tests/b.py": {"TestB::test_slow": 60}}

    assert unit_of("tests/a.py::test_x[1]", seconds) == "tests/a.py"
    assert unit_of("tests/new.py::test_x", seconds) == "tests/new.py"
    assert unit_of("tests/b.py::TestB::test_slow[a::b]", seconds) == "tests/b.py::TestB::test_slow"
    assert unit_of("tests/b.py::test_new", seconds) == "tests/b.py::test_new"


@pytest.mark.parametrize("text", ["0/4", "5/4", "1/0", "2", "2/4/6", "two/4", "-1/4"])
def test_a_part_that_doesnt_exist_is_refused(text):
    with pytest.raises(pytest.UsageError, match="K/N"):
        parse_part(text)


def _collected(*args: str) -> Counter:
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-qq", "-p", "no:cacheprovider"]
        + ["-o", "addopts=", *args],
        cwd=_REPO,
        env={**os.environ, "SKIP_AGENT_CHECK": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    files = Counter()
    for line in ran.stdout.splitlines():
        file, sep, count = line.rpartition(": ")
        if sep and file.startswith("tests/"):
            files[file] = int(count)
    return files


def test_pytest_runs_each_test_in_exactly_one_part():
    """The wiring: the option, as CI's command gives it, on a folder with a file that is divided."""
    divided = "tests/integration/deploy/test_route_on_a_small_deploy.py"
    folders = ("tests/integration/deploy", "tests/unit/events")
    parts = [_collected("--part", f"{k}/3", *folders) for k in (1, 2, 3)]

    assert sum(parts, Counter()) == _collected(*folders)
    assert sum(divided in part for part in parts) > 1
    assert all(parts)


# --- the required checks --------------------------------------------------------------------


@pytest.mark.parametrize(("check", "parts", "tree"), _CHECKS)
def test_the_parts_run_with_their_own_number(check, parts, tree):
    job = _JOBS[parts]
    suites = ("run_regression_tests.sh", "run_prose_lane.sh", "pytest tests/integration")
    runs = [s["run"] for s in job["steps"] if any(x in s.get("run", "") for x in suites)]

    assert runs, parts
    for run in runs:
        assert "--part ${{ matrix.part }}/${{ strategy.job-total }}" in run
    assert job["strategy"]["fail-fast"] is False


def _verdict(check: str, changes: str, code: str, parts: str) -> int:
    [step] = [s for s in _gate(check)["steps"] if s["name"] == "Every part passed"]
    given = {"CHANGES": changes, "CODE": code, "PARTS": parts}
    return subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], **{name: given[name] for name in step["env"]}},
        capture_output=True,
        timeout=30,
    ).returncode


@pytest.mark.parametrize(("check", "parts", "tree"), _CHECKS)
def test_the_required_check_waits_for_its_parts_and_runs_whatever_they_did(check, parts, tree):
    gate = _gate(check)

    assert set(gate["needs"]) == {"changes", parts}
    assert gate["if"] == "always()"


@pytest.mark.parametrize("check", [check for check, _, _ in _CHECKS])
def test_the_required_check_is_green_only_when_every_part_is(check):
    assert _verdict(check, "success", "true", "success") == 0
    for result in ("failure", "cancelled", "skipped", ""):
        assert _verdict(check, "success", "true", result) != 0, result
        assert _verdict(check, result, "", "skipped") != 0, f"relevant changes: {result!r}"


def test_a_documents_only_change_owes_the_prose_lane_and_no_integration():
    assert _verdict("integration", "success", "false", "skipped") == 0
    assert _verdict("lint + regression", "success", "false", "skipped") != 0
