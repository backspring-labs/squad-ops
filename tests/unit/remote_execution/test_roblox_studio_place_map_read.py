"""``read_place_state``: one state of the place's map, read in a play (SIP-0117 R5.39, #3332).

Entered at ``RobloxStudioRunner.run`` with a request as a worker is handed it, over the stand-in
``StudioMCP``, whose ``map`` program pages the play's instances one entry at a time. The state's
scenario is the one ``PlaceStates.scenarios`` builds; the declaration's paths are the play
test's world. The live read on the real game is in the PR (``scripts/dev/studio_read_place_map.py``).
"""

from __future__ import annotations

import json

import pytest

from adapters.remote_execution.game_dev_roblox_studio.runner import (
    READ_STATE_OPERATION,
)
from adapters.remote_execution.game_dev_roblox_studio.vocabulary import VOCABULARY
from squadops.remote_execution.models import OperationStatus
from squadops.remote_execution.place_map import (
    PlaceMap,
    PlaceStates,
    assembled_map,
    state_from_evidence,
)
from squadops.remote_execution.scenario import frozen_scenario
from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
    PLAY_BUTTON,
    TITLE,
    _played,
    _request,
    _runner,
)

_VISIBLE = {"op": "equals", "value": True}
STATES = {
    "schema": "squadops.place_states/1",
    "ready": {
        "observe": {"kind": "gui_state", "path": PLAY_BUTTON, "state": "visible",
                    "context": "client"},
        "expect": _VISIBLE,
    },
    "states": [
        {
            "id": "door_open",
            "reading": {
                "observe": {"kind": "property", "path": "Workspace.Door", "name": "CanCollide",
                            "context": "server"},
                "expect": {"op": "equals", "value": False},
            },
            "route": [{"action": "click_gui", "path": PLAY_BUTTON}],
        }
    ],
}  # fmt: skip


def _state_request(index: int):
    _state_id, _reading, document = PlaceStates.from_document(STATES).scenarios(VOCABULARY.reader)[
        index
    ]
    return _request(frozen_scenario(document, VOCABULARY), operation=READ_STATE_OPERATION)


def _held(result) -> dict:
    return state_from_evidence((e.name, e.content) for e in result.evidence)


async def test_a_state_read_plays_its_route_and_reads_both_contexts_once_it_holds(tmp_path):
    """The wiring: the state's route is played as its scenario's setup, and the session is read
    in the server and the client after it, every page. Bugs caught: the map read before the route
    ran, so the state's map is the start's (the title still there, the door still shut); one
    context left unread; a page past the first dropped; the read untimed."""
    world = _played(
        tmp_path,
        play={
            "client": {
                "@player": {
                    "properties": {"Character": "Workspace.PlayerOne", "Name": "PlayerOne"},
                    "attributes": {"Gold": 5},
                },
                PLAY_BUTTON: {"class": "TextButton", "gui": {"visible": True}, "actionable": True},
                TITLE: {"class": "ScreenGui", "gui": {"visible": True}},
            },
            "server": {
                "Workspace.Door": {"class": "Part", "properties": {"CanCollide": True}},
            },
        },
    )

    result = await _runner(world).run(_state_request(1))

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert [r.outcome.value for r in result.records] == ["passed"]
    held = _held(result)
    # The click dropped the title: the map is of the state, read after its route.
    assert [(i["context"], i["path"]) for i in held["instances"]] == [
        ("client", "@player"),
        ("client", PLAY_BUTTON),
        ("server", "Workspace.Door"),
    ]
    assert held["instances"][1] == {
        "path": PLAY_BUTTON,
        "class": "TextButton",
        "context": "client",
        "visible": True,
        "actionable": True,
    }
    assert held["values"] == [
        {"kind": "attribute", "path": "@player", "name": "Gold", "type": "number",
         "context": "client"}
    ]  # fmt: skip
    stages = json.loads(next(e for e in result.evidence if e.name == "stages.json").content)
    assert "map_s" in stages["stages"]


async def test_a_state_read_assembles_into_a_map_the_seam_reads(tmp_path):
    """Bug caught: the worker's state written in a shape the map's reader refuses, so a read
    that ran writes no map."""
    world = _played(tmp_path)
    result = await _runner(world).run(_state_request(0))

    document = assembled_map(
        reader=VOCABULARY.reader,
        baseline_tree="f" * 64,
        provenance={"place_baseline": result.ran_with["place_baseline"]},
        enumerates=("attribute", "value"),
        controls=("click_gui",),
        reads=[("start", None, [], _held(result))],
    )

    place_map = PlaceMap.from_document(document)
    assert [s.state_id for s in place_map.states] == ["start"]
    assert {i.path for i in place_map.states[0].instances} >= {PLAY_BUTTON, "Workspace.Door"}


async def test_a_play_of_a_scenario_reads_no_map(tmp_path):
    """Bug caught: every play reading the whole session, which spends a play's time on a map
    nobody asked for."""
    result = await _runner(_played(tmp_path)).run(_request())

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert not [e.name for e in result.evidence if e.name.startswith("place_state.")]
    calls = (tmp_path / "calls.log").read_text().split()
    assert "execute_luau:map" not in calls


async def test_a_state_read_with_steps_is_refused_before_studio_is_touched(tmp_path):
    """A state's route is its setup. Bug caught: steps after the setup run before the map is
    read, so the map is of a state nobody declared."""
    world = _played(tmp_path)
    request = _request(operation=READ_STATE_OPERATION)

    result = await _runner(world).run(request)

    assert result.status is OperationStatus.NOT_EXECUTED
    assert "a state's read takes no steps" in result.reason
    assert (
        not (tmp_path / "calls.log").exists()
        or "start_stop_play" not in (tmp_path / "calls.log").read_text()
    )


@pytest.mark.parametrize(
    ("fault", "says"),
    [
        ("map_unreadable", "a map page answered"),
        ("map_stall", "didn't advance"),
        ("map_odd_entry", "neither an instance, a value nor a skipped path"),
    ],
)
async def test_a_map_page_that_cant_be_read_interrupts_the_read_and_stops_play(
    tmp_path, fault, says
):
    """Bugs caught: a malformed page read as an empty map, so the state reads as holding
    nothing; a page that doesn't advance read forever; an entry of no known shape kept, which
    the map's assembly then can't place; or play left running in Studio after the read failed."""
    world = _played(tmp_path, **{fault: True})

    result = await _runner(world).run(_state_request(0))

    assert result.status is OperationStatus.INTERRUPTED
    assert says in result.reason
    assert (tmp_path / "calls.log").read_text().split().count("start_stop_play") == 2


async def test_a_whole_places_state_read_travels_within_the_evidence_limit(tmp_path):
    """The wiring a worker's result goes through. Bug caught: a whole place's state read
    returned as one JSON item of about 4 MB (Tower Ascension's, read live), which
    ``result_defects`` refuses at the requester past the 256 KiB limit (#3049). So no map
    could be read through a worker, only by hand."""
    import hashlib

    from squadops.remote_execution.models import EVIDENCE_ITEM_LIMIT_BYTES, result_defects

    def name(n: int) -> str:
        # Names a compressor can't fold together, as a real place's are.
        return hashlib.sha256(str(n).encode()).hexdigest()[:20]

    client = {
        f"@player.PlayerGui.Deck.R{name(n // 50)}.C{name(n)}": {
            "class": "TextLabel", "gui": {"visible": n % 2 == 0},
            "attributes": {f"A{name(-n)}": n},
        }
        for n in range(20_000)
    }  # fmt: skip
    client["@player"] = {"properties": {"Character": "Workspace.PlayerOne", "Name": "PlayerOne"}}
    client[PLAY_BUTTON] = {"class": "TextButton", "gui": {"visible": True}, "actionable": True}
    # A game that names an instance after its player: the account's name must not travel.
    client["Workspace.Tags.PlayerOne"] = {"class": "Folder"}
    world = _played(tmp_path, map_pages_by_size=True, play={"client": client, "server": {}})
    request = _state_request(0)

    result = await _runner(world).run(request)

    assert result.status is OperationStatus.COMPLETED, result.reason
    parts = [e for e in result.evidence if e.name.startswith("place_state.")]
    assert len(parts) > 1
    assert all(len(e.content.encode()) <= EVIDENCE_ITEM_LIMIT_BYTES for e in parts)
    assert result_defects(request, result) == []
    held = _held(result)
    assert len(held["instances"]) == 20_003
    assert "PlayerOne" not in json.dumps(held)
    assert {"path": "Workspace.Tags.@player", "class": "Folder", "context": "client"} in held[
        "instances"
    ]
