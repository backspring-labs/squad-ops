"""The reader of #3272's played proof: a repair's dev prompt holds the failed run's own error.

It reads stored records and judges nothing else. The cases are the ways a proof could read as
held when the brief never reached the prompt, or as failed for a reason that isn't the brief's.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from squadops.capabilities.handlers.fault_injection import run_mark

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "repair_prompt_proof.py"
_spec = importlib.util.spec_from_file_location("repair_prompt_proof", _SCRIPT)
reader = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reader)

_FAILED = "run_0a1b2c"
_MARK = run_mark(_FAILED)
_FILE = "src/Client/Kiosk.local.luau"
_ERROR = {"path": _FILE, "line": 6, "message": f"the client stops at start [{_MARK}]"}
_PLAY = {"status": "completed", "script_errors": [_ERROR]}
_TASK = "task-run_9f9f-003-development.develop"


def _prompt(text: str) -> dict[str, str]:
    return {_TASK: "You are repairing an increment.\n" + text + "\nWrite the files."}


def test_a_prompt_that_was_told_the_error_holds_the_mark_the_file_and_the_line():
    """Bug caught: the proof reading true on fewer than the three facts the done-when names."""
    told = f"- {_FILE} line 6: the client stops at start [{_MARK}]"

    reading = reader.proof(_FAILED, [_PLAY, _PLAY], _prompt(told))

    assert reading["holds"] is True
    assert reading["failed_run"] == {
        "plays": 2,
        "plays_naming_the_marked_error": 2,
        "distinct_marked_errors": 1,
    }
    (error,) = reading["repair_run"]["readings"][0]["errors"]
    assert {k: v["length"] for k, v in error.items()} == {
        "mark": len(_MARK),
        "file": len(_FILE),
        "line": 1,
    }
    assert reading["prompts_holding_all_three"] == [_TASK]


def test_the_three_are_found_however_the_brief_words_the_error():
    """Bug caught: one string matched whole, so a reworded brief fails the proof for a reason
    that has nothing to do with whether the error arrived."""
    reworded = f"The play stopped in `{_FILE}` (at line 6). Its console said: … [{_MARK}] …"

    assert reader.proof(_FAILED, [_PLAY], _prompt(reworded))["holds"] is True


@pytest.mark.parametrize(
    ("plays", "told", "why"),
    [
        (
            [_PLAY],
            f"- {_FILE} line 6: the client stops at start [{run_mark('run_ffff')}]",
            "another run's error, from a stale brief",
        ),
        ([_PLAY], f"- {_FILE}: the client stops at start [{_MARK}]", "no line"),
        ([_PLAY], f"- {_FILE} line 16: the client stops at start [{_MARK}]", "another line"),
        ([_PLAY], f"- a client script, line 6: stops at start [{_MARK}]", "no file"),
        ([_PLAY], "The plays stopped at setup with a script error.", "nothing of it"),
        (
            [_PLAY, {"status": "completed", "script_errors": []}],
            f"- {_FILE} line 6: the client stops at start [{_MARK}]",
            "a play of the failed run that didn't name the marked error",
        ),
        ([], f"- {_FILE} line 6: the client stops at start [{_MARK}]", "no play was read"),
    ],
)
def test_the_proof_doesnt_hold_on_less(plays, told, why):
    """Bug caught: a generic sentence, an older run's error, a missing line or a failed run
    whose plays never met the fault each reading as the proof."""
    assert reader.proof(_FAILED, plays, _prompt(told))["holds"] is False, why


def test_no_developer_prompt_recorded_is_not_a_pass():
    """Bug caught: a repair run that stored no prompt (a wrong run id) reading as told."""
    reading = reader.proof(_FAILED, [_PLAY], {})

    assert (reading["holds"], reading["repair_run"]["developer_prompts"]) == (False, 0)


def test_the_reading_names_no_file_and_quotes_no_prompt():
    """Bug caught: the record of a proof on a private product carrying its paths or its text."""
    told = f"- {_FILE} line 6: the client stops at start [{_MARK}]"

    printed = str(reader.proof(_FAILED, [_PLAY], _prompt(told)))

    assert _FILE not in printed and "repairing an increment" not in printed
