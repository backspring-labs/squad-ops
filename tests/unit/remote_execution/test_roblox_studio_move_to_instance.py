"""``move_to_instance`` and ``move_until`` (SIP-0117 R5.40, #3330; the 2.10 plan's item 1).

Entered at ``RobloxStudioRunner.run`` with a request as a worker is handed it, over the stand-in
``StudioMCP``. Its navigation puts the character at the point it's sent to, or where the world
says a walk stops short; a transition's effects land on navigation (``on_navigation``). The
live plays on the real game are in the PR.
"""

from __future__ import annotations

import json

import pytest

from adapters.remote_execution.game_dev_roblox_studio import play
from adapters.remote_execution.game_dev_roblox_studio.vocabulary import vocabulary_digest
from squadops.remote_execution.models import OperationStatus
from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
    PLAY_BUTTON,
    PLAYING,
    _played,
    _request,
    _runner,
    _scenario,
)

_READY = {
    "action": "wait_until",
    "observe": {"kind": "gui_state", "path": PLAY_BUTTON, "state": "visible", "context": "client"},
    "expect": {"op": "equals", "value": True},
    "deadline_s": 5,
}
_SPAWNED = {
    "id": "spawned",
    "observe": {"kind": "gui_state", "path": PLAY_BUTTON, "state": "visible", "context": "client"},
    "expect": {"op": "equals", "value": True},
}
_GATE_OPEN = {"kind": "property", "path": "Workspace.Gate", "name": "Open", "context": "client"}


def _world(tmp_path, **changes):
    world = json.loads(json.dumps(PLAYING))
    world["client"]["Workspace.Plinth"] = {"properties": {"Position": "12, 3, -40"}}
    world["client"]["Workspace.Shrine"] = {
        "properties": {"WorldPivot": "4, 3, -8, 1, 0, 0, 0, 1, 0, 0, 0, 1"}
    }
    world["client"]["Workspace.Gate"] = {"properties": {"Position": "0, 3, -60", "Open": False}}
    # There, and with a pivot that isn't a position the reader can read.
    world["client"]["Workspace.Sign"] = {"properties": {"WorldPivot": "not a cframe"}}
    return _played(tmp_path, play=world, **changes)


def _moving(*moves) -> object:
    return _scenario(
        scenario_id="C-3",
        setup=[_READY, *moves],
        steps=[],
        assertions=[_SPAWNED],
        named_assertion="spawned",
    )


def _log(result) -> dict:
    return json.loads(next(e for e in result.evidence if e.name == "play_log.json").content)


@pytest.mark.parametrize(
    ("target", "point"),
    [("Workspace.Plinth", [12.0, 3.0, -40.0]), ("Workspace.Shrine", [4.0, 3.0, -8.0])],
)
async def test_a_move_to_a_named_instance_arrives_and_records_where_and_how_close(
    tmp_path, target, point
):
    """Bugs caught: the move sent to a point the scenario typed rather than the instance's own
    position (a part's Position, a model's WorldPivot); the arrival not read in three dimensions;
    the record missing the target, its position or the distance a ruling reads."""
    move = {"action": "move_to_instance", "path": target, "tolerance": 2, "deadline_s": 5}

    result = await _runner(_world(tmp_path)).run(_request(_moving(move)))

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert [r.outcome.value for r in result.records] == ["passed"]
    [entry] = [e for e in _log(result)["setup"] if e["action"] == "move_to_instance"]
    assert (entry["target"], entry["target_position"], entry["arrived"]) == (target, point, True)
    assert entry["distance"] == 0.0
    assert result.ran_with["vocabulary"] == vocabulary_digest()


async def test_a_walk_that_stops_short_fails_the_setup_naming_the_target_and_the_distance(
    tmp_path, monkeypatch
):
    """The Spark's review: a navigation that gives up (a blocked path, the engine's own move
    timeout) is told apart from a deadline. Bugs caught: a stopped walk waited out to the
    deadline, spending the play; or read as arrived; or its failure naming no target."""
    monkeypatch.setattr(play, "STALL_SECONDS", 0.3)
    move = {"action": "move_to_instance", "path": "Workspace.Plinth", "tolerance": 2,
            "deadline_s": 20}  # fmt: skip

    result = await _runner(_world(tmp_path, navigation_stops_at=[12, 3, -10])).run(
        _request(_moving(move))
    )

    [record] = result.records
    assert record.outcome.value == "setup_failed"
    assert "didn't reach Workspace.Plinth within 2 studs" in record.observed
    assert "it stopped short, 30.0 studs from it" in record.observed
    [entry] = [e for e in _log(result)["setup"] if e["action"] == "move_to_instance"]
    assert (entry["stopped_short"], entry["distance"]) == (True, 30.0)


async def test_a_walk_that_stops_short_is_asked_again_from_where_it_stands_and_arrives(
    tmp_path, monkeypatch
):
    """#3508. Entered at the runner with a world whose first navigation stops short and whose
    second arrives, as a step the engine's first path didn't take. Bugs caught: the walk failed
    on its first stall, so a target reached four times in six fails a candidate's play as
    setup_failed; or the second ask sent to where it stood rather than to the target; or the
    record silent that it was asked again, so a reader can't tell a clean walk from a rescued one."""
    monkeypatch.setattr(play, "STALL_SECONDS", 0.3)
    move = {"action": "move_to_instance", "path": "Workspace.Plinth", "tolerance": 2,
            "deadline_s": 20}  # fmt: skip

    result = await _runner(_world(tmp_path, navigation_stops=[[12, 3, -10]])).run(
        _request(_moving(move))
    )

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert [r.outcome.value for r in result.records] == ["passed"]
    [entry] = [e for e in _log(result)["setup"] if e["action"] == "move_to_instance"]
    assert (entry["arrived"], entry["distance"]) == (True, 0.0)
    assert [a["distance"] for a in entry["asked_again"]] == [30.0]
    assert "stopped_short" not in entry


async def test_a_walk_that_stops_short_on_every_ask_fails_naming_how_often_it_was_asked(
    tmp_path, monkeypatch
):
    """#3508. Bugs caught: asking again without end, so a blocked target spends the whole
    deadline (or past it); or the failure not saying it was asked again, which reads as the
    first-stall failure that #3508 removed."""
    monkeypatch.setattr(play, "STALL_SECONDS", 0.3)
    move = {"action": "move_to_instance", "path": "Workspace.Plinth", "tolerance": 2,
            "deadline_s": 20}  # fmt: skip
    stops = [[12, 3, -10]] * (play.WALK_ASKED_AGAIN + 1)

    result = await _runner(_world(tmp_path, navigation_stops=stops)).run(_request(_moving(move)))

    [record] = result.records
    assert record.outcome.value == "setup_failed"
    assert (
        f"it stopped short, 30.0 studs from it, and stood still, after asking again "
        f"{play.WALK_ASKED_AGAIN} times" in record.observed
    )
    [entry] = [e for e in _log(result)["setup"] if e["action"] == "move_to_instance"]
    assert len(entry["asked_again"]) == play.WALK_ASKED_AGAIN
    assert entry["stopped_short"] is True


@pytest.mark.parametrize(
    ("target", "says"),
    [
        ("Workspace.Nowhere", "Workspace.Nowhere isn't there to walk to"),
        ("Workspace.Sign", "Workspace.Sign has no position to walk to"),
    ],
)
async def test_a_move_to_an_instance_with_no_position_fails_the_setup_by_name(
    tmp_path, target, says
):
    """Bugs caught: a missing target walked to the origin, or read as a point the character
    happens to stand near; and one that's there with no position read as missing, which sends
    its author looking for the wrong defect."""
    move = {"action": "move_to_instance", "path": target, "tolerance": 2, "deadline_s": 5}

    result = await _runner(_world(tmp_path)).run(_request(_moving(move)))

    [record] = result.records
    assert record.outcome.value == "setup_failed"
    assert says in record.observed


async def test_a_move_behind_a_transition_arrives_by_its_reading_and_records_where_it_held(
    tmp_path,
):
    """The plan: a target behind a gameplay transition is waited out by a declared reading,
    never a fixed sleep. Bugs caught: the arrival read by position, which a teleport moves away
    from; the reading never waited for; no record of where the character stood when it held,
    which tells a teleport apart from walking into the reading."""
    move = {"action": "move_until", "path": "Workspace.Gate", "observe": _GATE_OPEN,
            "expect": {"op": "equals", "value": True}, "deadline_s": 5}  # fmt: skip
    opened = {"client": {"Workspace.Gate": {"properties": {"Position": "0, 3, -60", "Open": True}}}}

    result = await _runner(_world(tmp_path, on_navigation=opened)).run(_request(_moving(move)))

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert [r.outcome.value for r in result.records] == ["passed"]
    [entry] = [e for e in _log(result)["setup"] if e["action"] == "move_until"]
    assert (entry["target"], entry["arrived"]) == ("Workspace.Gate", True)
    # Where the stand-in's navigation put it, as its client reads it.
    assert entry["position_when_met"] == '"0.0, 3.0, -60.0"'


async def test_a_transition_whose_reading_never_holds_fails_the_setup_naming_the_reading(tmp_path):
    """Bug caught: a move whose transition never happened read as arrived because the
    character reached the instance."""
    move = {"action": "move_until", "path": "Workspace.Gate", "observe": _GATE_OPEN,
            "expect": {"op": "equals", "value": True}, "deadline_s": 1}  # fmt: skip

    result = await _runner(_world(tmp_path)).run(_request(_moving(move)))

    [record] = result.records
    assert record.outcome.value == "setup_failed"
    assert "walked to Workspace.Gate, and its arrival reading" in record.observed
    assert "property Workspace.Gate equals true" in record.observed


async def test_a_walk_standing_still_under_physics_jitter_still_reads_as_stopped_short(
    tmp_path, monkeypatch
):
    """The Spark's review: motion under a tenth of a stud is standing still. Bug caught: a
    character idling under physics jitter by hundredths of a stud never reads as stopped, so
    only the deadline ends the walk and the play is spent waiting."""
    monkeypatch.setattr(play, "STALL_SECONDS", 0.3)
    move = {"action": "move_to_instance", "path": "Workspace.Plinth", "tolerance": 2,
            "deadline_s": 20}  # fmt: skip
    world = _world(tmp_path, navigation_stops_at=[12, 3, -10], root_jitter=True)

    result = await _runner(world).run(_request(_moving(move)))

    [entry] = [e for e in _log(result)["setup"] if e["action"] == "move_to_instance"]
    assert entry.get("stopped_short") is True
    assert "it stopped short" in result.records[0].observed


async def test_a_transition_whose_reading_held_before_the_walk_fails_the_setup(tmp_path):
    """The Spark's review. Bug caught: the move "arriving" at once because its reading already
    held, so a criterion meant to show a teleport passes on a play where none happened."""
    move = {"action": "move_until", "path": "Workspace.Gate", "observe": _GATE_OPEN,
            "expect": {"op": "equals", "value": False}, "deadline_s": 5}  # fmt: skip

    result = await _runner(_world(tmp_path)).run(_request(_moving(move)))

    [record] = result.records
    assert record.outcome.value == "setup_failed"
    assert "held before the walk, so it can't show the arrival" in record.observed
    [entry] = [e for e in _log(result)["setup"] if e["action"] == "move_until"]
    assert entry["held_at_start"] is True
