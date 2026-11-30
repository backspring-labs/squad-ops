"""A comparing assertion on the Studio executor (SIP-0117 R5.41, #3331), entered at
``RobloxStudioRunner.run`` over the stand-in ``StudioMCP``, whose ``ticking`` value advances with
real time (a game's clock). The schema's half is ``test_scenario_comparisons.py``; the live play is
in the PR.
"""

from __future__ import annotations

import json

import pytest

from adapters.remote_execution.game_dev_roblox_studio import play
from squadops.remote_execution.models import AssertionOutcome
from squadops.remote_execution.scenario import Expectation, ExpectOp
from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
    PLAY_BUTTON,
    PLAYING,
    _played,
    _request,
    _runner,
    _scenario,
)

_SHOWN = {"kind": "gui_state", "path": PLAY_BUTTON, "state": "visible", "context": "client"}
_READY = {"action": "wait_until", "observe": _SHOWN, "expect": {"op": "equals", "value": True},
          "deadline_s": 5}  # fmt: skip
_SPAWNED = {"id": "spawned", "observe": _SHOWN, "expect": {"op": "equals", "value": True}}


def _world(tmp_path, **changes):
    return _played(tmp_path, play=json.loads(json.dumps(PLAYING)), **changes)


def _log(result) -> dict:
    return json.loads(next(e for e in result.evidence if e.name == "play_log.json").content)


_CLOCK = {"kind": "property", "path": "Workspace", "name": "DistributedGameTime",
          "context": "server"}  # fmt: skip


def _timed(expect: dict, *, hold: float = 1.0) -> object:
    return _scenario(
        scenario_id="C-3",
        setup=[_READY, {"action": "take_reading", "name": "t0", "observe": _CLOCK}],
        steps=[{"action": "hold_key", "key": "W", "seconds": hold}],
        assertions=[_SPAWNED, {"id": "advanced", "observe": _CLOCK, "expect": expect}],
        named_assertion="advanced",
    )


async def test_a_clock_compared_across_a_hold_is_judged_on_the_measured_elapsed_time(tmp_path):
    """The plan's done-when, on the stand-in: both readings, the elapsed time measured between
    them with its error bound, and the verdict, in the record and the log. Bugs caught: the band
    read against the declared hold; the elapsed time or its bound only in prose; the reading's
    session not recorded."""
    world = _world(
        tmp_path, ticking={"path": "Workspace", "name": "DistributedGameTime"}, holds_wait=True
    )
    expect = {"op": "changed_by", "from": "t0", "band": [0.8, 1.2], "per_second": True}

    # Held two seconds, so a verdict made on any fixed time rather than the measured one is off.
    result = await _runner(world).run(_request(_timed(expect, hold=2.0)))

    outcomes = {r.assertion_id: r.outcome for r in result.records}
    assert outcomes["advanced"] is AssertionOutcome.PASSED, result.records
    [compared] = _log(result)["comparisons"]
    assert compared["assertion"] == "advanced" and compared["met"] is True
    # The measured time is the hold plus the play's own overhead, never the declared second.
    assert compared["elapsed_s"] >= 2.0 and compared["elapsed_error_s"] >= 0
    assert compared["from"]["name"] == "t0"
    assert compared["from"]["play_session"] == compared["later"]["play_session"]
    [taken] = [e for e in _log(result)["setup"] if e["action"] == "take_reading"]
    assert taken["name"] == "t0" and "at_s" in taken and "read_s" in taken
    advanced = next(r for r in result.records if r.assertion_id == "advanced")
    assert "after reading 't0' read" in advanced.observed
    assert advanced.expected == "changed_by from 't0' by [0.8, 1.2] a second"


@pytest.mark.parametrize(
    "expect",
    [
        {"op": "changed", "from": "t0"},
        {"op": "changed_by", "from": "t0", "band": [0.5, 2], "per_second": True},
    ],
)
async def test_a_value_stuck_across_the_hold_fails_the_comparison(tmp_path, expect):
    """2.9's limit: a value stuck inside a band passes a single read at a fixed time. Bug
    caught: the comparison read the stuck value as what it was compared with, and passed."""
    world = _world(tmp_path)
    world_doc = json.loads(world.read_text())
    world_doc["play"]["server"]["Workspace"] = {"properties": {"DistributedGameTime": 42.0}}
    world.write_text(json.dumps(world_doc))

    result = await _runner(world).run(_request(_timed(expect)))

    advanced = next(r for r in result.records if r.assertion_id == "advanced")
    assert advanced.outcome is AssertionOutcome.FAILED
    assert "it didn't change" in advanced.observed or "changed by 0" in advanced.observed


async def test_a_reading_from_another_play_session_is_never_compared():
    """The plan: two sessions are never compared. A play's readings are its own, so the guard
    is entered directly. Bug caught: a reading kept from an earlier play compared with this
    one's, measuring the time between two plays."""
    log = play.PlayLog(session_id="this-play", started=0.0)
    earlier = play._Reading("t0", 10, "an-earlier-play", 1.0, 1.2)
    declared = type("Declared", (), {
        "assertion_id": "advanced",
        "expect": Expectation(ExpectOp.CHANGED, reading="t0"),
        "observe": type("O", (), {"context": "server"})(),
    })()  # fmt: skip

    record = await play._compared(None, "s-1", declared, {"t0": earlier}, log, lambda: 2.0)

    assert record.outcome is AssertionOutcome.MISSING
    assert "another play session, and two sessions are never compared" in record.observed
