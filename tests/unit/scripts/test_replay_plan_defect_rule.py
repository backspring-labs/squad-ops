"""The replay #3520's proof is read through (``scripts/dev/replay_plan_defect_rule.py``).

Its output is the evidence that stored plan-defect terminations of played failures no longer fire,
so a replay that read a record wrong would read as a result about the change. The records here
are invented, in the stored form (``CorrectionTermination.to_dict``).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "replay_plan_defect_rule.py"
_spec = importlib.util.spec_from_file_location("replay_plan_defect_rule", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["replay_plan_defect_rule"] = script
_spec.loader.exec_module(script)


def _record(task_id: str, reason: str = "plan_defect") -> dict:
    return {
        "reason": reason,
        "failed_task_id": task_id,
        "repeated_signature": ["scenario:lamp:lit|src/lamp.luau|observed 'false'"],
        "structural_candidate": "tighten_acceptance",
    }


@pytest.mark.parametrize(
    ("task_id", "fires"),
    [
        ("task-run_ab12cd34-m003-qa.run_remote_operation", False),
        ("task-run_ab12cd34-m002-qa.test", True),
    ],
    ids=["a played failure is repaired again", "a suite's failure still ends as before"],
)
def test_a_stored_termination_is_read_through_the_rule_as_it_is_now(task_id, fires):
    """Bugs caught: the task type read wrongly from the id, so a played failure is replayed as a
    suite's (or the reverse) and the line reports the change on records it doesn't touch; or the
    carried failures read back empty, which never fires and would pass every record."""
    line = script.replay(_record(task_id))

    assert line["fires_now"] is fires
    assert line["carried_failures"] == 1


def test_a_record_that_isnt_a_plan_defect_or_names_no_known_type_is_not_guessed():
    """Bug caught: a budget or timeout termination reported as the rule's, or an id whose type
    can't be read replayed as some other type."""
    assert script.replay(_record("task-x-qa.test", reason="budget_exhausted"))["fires_now"] is None
    with pytest.raises(ValueError, match="no known task type"):
        script.replay(_record("task-run_ab12cd34-m002-something.else"))


def test_main_reads_every_record_under_a_directory(tmp_path, capsys):
    """Entered at ``main``. Bug caught: a directory of rounds read as one file, or a round's
    record left out."""
    for n, task in enumerate(["qa.run_remote_operation", "qa.test"]):
        round_dir = tmp_path / f"round-{n}"
        round_dir.mkdir()
        (round_dir / "correction_termination.json").write_text(
            json.dumps(_record(f"task-run_ab12cd34-m00{n}-{task}"))
        )

    assert script.main([str(tmp_path)]) == 0

    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [(x["task_type"], x["fires_now"]) for x in lines] == [
        ("qa.run_remote_operation", False),
        ("qa.test", True),
    ]


def test_a_termination_with_no_candidate_is_replayed_in_the_no_decide_form():
    """Bug caught (the Spark lane's run over the vault, 2026-12-10): a suite's plan defect that
    ended under a profile with no ``decide`` step replayed with a decision assumed, so it read as
    no longer firing when the change doesn't touch it."""
    line = script.replay(
        {**_record("task-run_ab12cd34-m002-qa.test"), "structural_candidate": "none"}
    )

    assert (line["form"], line["fires_now"]) == ("no decide step", True)
