"""A cycle's run, drawn from the runtime's record (#3547), entered at the command.

What bugs would these catch?
- a task left out of the picture, or its failure drawn as work done;
- a cycle still going, or one with no record, published as a whole run;
- a private product's name in a picture that is published;
- a name with a markup character in it making the picture unreadable.
"""

from __future__ import annotations

import importlib.util
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.unit.scripts.runtime_routes import assert_served

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "draw_cycle_run.py"
_spec = importlib.util.spec_from_file_location("draw_cycle_run", _SCRIPT)
drawing = importlib.util.module_from_spec(_spec)
sys.modules["draw_cycle_run"] = drawing
_spec.loader.exec_module(drawing)

_SVG = "{http://www.w3.org/2000/svg}"


def _at(minute: int) -> str:
    return f"2026-12-20T{10 + minute // 60:02d}:{minute % 60:02d}:00Z"


def _task(kind: str, begins: int, ends: int | None, state: str = "completed") -> dict:
    ended = None if ends is None else _at(ends)
    return {
        "task_id": f"{kind}-{begins}",
        "task_type": kind,
        "agent_id": "a-role",
        "state": state,
        "started_at": _at(begins),
        "ended_at": ended,
    }


class Runtime:
    def __init__(self) -> None:
        self.cycle = {
            "cycle_id": "cyc_drawn",
            "project_id": "hidden-thing",
            "status": "completed",
            "runs": [
                {
                    "run_number": 1,
                    "workload_type": "implementation",
                    "status": "completed",
                    "started_at": _at(0),
                    "finished_at": _at(120),
                }
            ],
        }
        # The route answers newest first.
        self.tasks = [
            _task("qa.test", 60, 120),
            _task("development.<repair> & co", 30, 60),
            _task("qa.test", 20, 30, "failed"),
            _task("development.develop", 0, 20),
        ]

    def get(self, path: str, params: dict | None = None) -> dict | list:
        assert_served(path)
        if not path.endswith("/tasks"):
            return self.cycle
        return self.tasks[params["offset"] : params["offset"] + params["limit"]]


@pytest.fixture
def draw(tmp_path):
    def run(runtime: Runtime, *args: str, code: int = 0) -> ET.Element | None:
        ask = ["--project", "hidden-thing", "--cycle", "cyc_drawn", "--version", "2.11.1"]
        ask += ["--releases", str(tmp_path), "--label", "the-run", *args]
        assert drawing.main(ask, client=runtime) == code
        picture = tmp_path / "v2.11.1" / "assets" / "the-run.svg"
        return ET.fromstring(picture.read_text()) if picture.exists() else None

    return run


def _bars(picture: ET.Element) -> list[tuple[str, float, float, str]]:
    """Each bar: what it says it is, where it begins, how long it is, and its colour."""
    return [
        (r[0].text, float(r.get("x")), float(r.get("width")), r.get("fill"))
        for r in picture.iter(f"{_SVG}rect")
        if len(r)
    ]


def _words(picture: ET.Element) -> str:
    return "\n".join(t.text for t in picture.iter(f"{_SVG}text"))


def test_every_task_is_drawn_in_order_on_one_time_axis(draw):
    picture = draw(Runtime())
    bars = _bars(picture)
    across = drawing.WIDTH - drawing.LEFT - drawing.RIGHT

    assert [b[0] for b in bars] == [
        "run 1: implementation: completed",
        "development.develop: completed",
        "qa.test: failed",
        "development.<repair> & co: completed",
        "qa.test: completed",
    ]
    assert [round((b[1] - drawing.LEFT) / across, 2) for b in bars] == [0, 0, 0.17, 0.25, 0.5]
    assert [round(b[2] / across, 2) for b in bars] == [1, 0.17, 0.08, 0.25, 0.5]
    done, failed = drawing.FILLS["completed"], drawing.FILLS["failed"]
    assert [b[3] for b in bars[1:]] == [done, failed, done, done]


def test_it_says_where_it_came_from_and_names_no_project(draw):
    said = _words(draw(Runtime()))
    assert "Cycle cyc_drawn" in said
    assert (
        "completed · began 2026-12-20 10:00 UTC · 2 h 00 min · 4 tasks on record, 1 failed" in said
    )
    assert "from SquadOps' own record" in said
    assert "hidden-thing" not in said


def test_every_page_of_the_tasks_is_read(draw):
    runtime = Runtime()
    runtime.tasks = [_task("qa.test", n % 60, 60) for n in range(drawing.PAGE + 3)]
    assert len(_bars(draw(runtime))) == 1 + drawing.PAGE + 3


def test_a_task_with_no_end_and_a_run_that_never_started_are_said(draw):
    runtime = Runtime()
    runtime.tasks.append(_task("governance.close", 100, None, "running"))
    runtime.cycle["runs"].append(
        {
            "run_number": 2,
            "workload_type": None,
            "status": "cancelled",
            "started_at": None,
            "finished_at": None,
        }
    )
    picture = draw(runtime)
    said = _words(picture)
    assert "1 with no end on record · runs that never started: 1" in said
    # It reaches the picture's end, and isn't in the colour of work done.
    _, begins, width, fill = next(b for b in _bars(picture) if b[0].startswith("governance.close"))
    assert round(begins + width) == drawing.WIDTH - drawing.RIGHT
    assert fill == drawing.SURFACE


@pytest.mark.parametrize("wrong", ["still going", "no record"])
def test_what_isnt_a_whole_run_isnt_drawn(draw, capsys, wrong):
    runtime = Runtime()
    if wrong == "still going":
        runtime.cycle["status"] = "active"
    else:
        runtime.tasks = []
    assert draw(runtime, code=1) is None
    assert "NOT DRAWN" in capsys.readouterr().err
    assert wrong == "no record" or draw(runtime, "--allow-running") is not None
