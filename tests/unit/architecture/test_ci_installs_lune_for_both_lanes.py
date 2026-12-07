"""CI's unit job runs one of two lanes: the regression suite for a diff that holds code, the prose
lane for one that holds only documents. The prose lane selects whole test files by what they
name, so a file it selects may hold a test that runs Luau, and ``lune`` (the fixture) fails in CI
when Lune is missing.

Bug caught: the install step conditioned on a code diff. #3460 added Lune tests to a file the
prose lane selects, and the next prose-only pull request (#3463) failed at their setup, six
errors, on a diff that touched no code.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
_WORKFLOW = _REPO / ".github" / "workflows" / "ci.yml"


def _lane_job() -> list[dict]:
    jobs = yaml.safe_load(_WORKFLOW.read_text())["jobs"]
    holding = [
        job["steps"]
        for job in jobs.values()
        if any("run_prose_lane.sh" in str(step.get("run", "")) for step in job.get("steps", []))
    ]
    assert len(holding) == 1, "one job runs the prose lane"
    return holding[0]


def _index(steps: list[dict], script: str) -> int:
    found = [i for i, step in enumerate(steps) if script in str(step.get("run", ""))]
    assert len(found) == 1, f"one step runs {script}"
    return found[0]


def test_lune_is_installed_before_either_lane_and_on_no_condition():
    steps = _lane_job()
    install = _index(steps, "install_lune.py")

    assert "if" not in steps[install], "a lane that selects a Luau test would run without Lune"
    assert install < _index(steps, "run_regression_tests.sh")
    assert install < _index(steps, "run_prose_lane.sh")


def test_the_prose_lane_does_select_a_file_that_runs_luau():
    """What makes the step above owed. Were this to stop holding, the install would be needed by
    the regression lane alone, and the condition could come back with this guard's removal."""
    listed = subprocess.run(
        ["bash", "scripts/dev/run_prose_lane.sh", "--list"],
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    takes_lune = re.compile(r"def \w+\([^)]*\blune\b")
    runs_luau = [
        name
        for name in listed
        if name.endswith(".py") and takes_lune.search((_REPO / name).read_text())
    ]

    assert "tests/unit/memory/test_run_authoring_replay.py" in runs_luau
