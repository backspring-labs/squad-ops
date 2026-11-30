"""The place's map and the check a scenario is read against (SIP-0117 R5.39, #3332).

The declaration is the remote-execution fixture's door scenario, read by its own reader; the map
is the fixture's (``place_map_fixture``). The seam itself is entered at the proposal handler in
``tests/unit/capabilities/test_strategy_propose_product_increment.py``.
"""

from __future__ import annotations

import copy

import pytest

from adapters.remote_execution.fixture_operation_runner import VOCABULARY
from squadops.remote_execution.place_map import (
    AddedElement,
    PlaceMap,
    PlaceMapError,
    instance_lines,
    place_findings,
    value_lines,
)
from squadops.remote_execution.scenario import read_declaration
from tests.unit.remote_execution.place_map_fixture import DOOR_MAP, door_map
from tests.unit.remote_execution.scenario_fixture import DOOR_OPENS

_MAP = PlaceMap.from_document(DOOR_MAP)
#: The door's panel, which the door scenario's step clicks, added by the change.
_PANEL = AddedElement("PlayerGui.DoorPanel")


def _declaration(**edits):
    document = copy.deepcopy(DOOR_OPENS)
    for key, value in edits.items():
        document[key] = value
    return read_declaration(document, VOCABULARY)


def _assertion(observe: dict, expect: dict, assertion_id: str = "door-open") -> dict:
    return {"id": assertion_id, "observe": observe, "expect": expect}


def _with_named(observe: dict, expect: dict):
    spawned = DOOR_OPENS["assertions"][0]
    return _declaration(assertions=[spawned, _assertion(observe, expect)])


def _kinds(findings) -> list[str]:
    return [f.kind for f in findings]


def test_the_door_scenario_with_its_panel_added_reads_only_what_the_map_holds():
    """Bug caught: the check refusing a scenario that reads only mapped values and an element
    its change declares it adds, so every proposal that adds a control is refused."""
    assert place_findings(_declaration(), _MAP, [_PANEL]) == []


def test_a_click_on_what_neither_the_map_nor_the_change_holds_is_named_with_the_nearest():
    """Bug caught: a click on a misspelt or imagined control passes the seam, and the play reads
    ``setup_failed`` on every tree (2.8.1 item 4's rule, by a person, until now)."""
    [finding] = place_findings(_declaration(), _MAP)

    assert finding.kind == "unmapped"
    assert "step 2 (click_gui) acts on PlayerGui.DoorPanel.OpenButton" in finding.detail


@pytest.mark.parametrize(
    ("observe", "expect", "kind", "says"),
    [
        # In the server, where the client's UI isn't: the map says which context holds it.
        (
            {"kind": "gui_state", "path": "PlayerGui.Hud.MenuButton", "state": "visible"},
            {"op": "equals", "value": True},
            "unmapped",
            "holds it in another context, in menu_open, start",
        ),
        # An attribute the game sets nowhere, on an instance that is there.
        (
            {"kind": "attribute", "path": "Workspace.Door", "name": "Level"},
            {"op": "equals", "value": 2},
            "unmapped",
            "the place sets no such value there in any state",
        ),
        # The 2.9 rehearsals' defect: a key written as text where the game holds a number.
        (
            {"kind": "attribute", "path": "Workspace.Door", "name": "Floor"},
            {"op": "equals", "value": "2"},
            "mistyped",
            "compares it with '2' (text), and the place holds that value as number",
        ),
        (
            {"kind": "property", "path": "Workspace.Door", "name": "CanCollide"},
            {"op": "greater_than", "value": 0},
            "mistyped",
            "holds that value as boolean, not a number",
        ),
        (
            {"kind": "attribute", "path": "Workspace.Door", "name": "Floor"},
            {"op": "contains", "value": "2"},
            "mistyped",
            "holds that value as number, not text",
        ),
    ],
)
def test_an_assertion_past_the_map_is_named_by_how_it_reaches_past_it(observe, expect, kind, says):
    """Bugs caught: an observation read in the context that doesn't hold its path, an
    attribute nothing sets, and a comparison of another type than the value's, each passing the
    seam and spending a play (or, for the type, passing on a rule the game never calls)."""
    findings = place_findings(_with_named({**observe, "context": "server"}, expect), _MAP, [_PANEL])

    assert _kinds(findings) == [kind]
    assert says in findings[0].detail


def test_a_property_the_map_doesnt_list_is_left_to_the_play():
    """The map lists only the kinds it ``enumerates`` whole. Bug caught: a property of a mapped
    instance that the read's stated set leaves out refused as if nothing set it."""
    declaration = _with_named(
        {"kind": "property", "path": "Workspace.Door", "name": "Transparency", "context": "server"},
        {"op": "equals", "value": 1},
    )

    assert place_findings(declaration, _MAP, [_PANEL]) == []


def test_a_click_on_a_control_no_state_shows_is_named_not_actionable_with_each_state():
    """Bug caught: existence read as reachability. 2.9.1's hand plays stopped at a control that
    existed but wasn't shown for the state the play was in."""
    hidden = _declaration(
        steps=[{"action": "click_gui", "path": "PlayerGui.Hud.Menu.Close"}],
    )
    shown_somewhere = _MAP.states[1].instances[3]
    assert shown_somewhere.actionable  # the fixture's menu_open state shows it

    assert place_findings(hidden, _MAP) == []
    never = PlaceMap.from_document(door_map(states=[DOOR_MAP["states"][0]]))
    [finding] = place_findings(hidden, never)
    assert finding.kind == "not_actionable"
    assert "start (not shown)" in finding.detail


def test_what_an_added_instance_holds_is_added_with_it_and_a_wait_is_read_too():
    """Bugs caught: a child of an added panel refused although the panel is added whole; and a
    setup wait's own observation never read, so a wait on an unmapped path passes."""
    wait = {
        "action": "wait_until",
        "observe": {"kind": "value", "path": "Workspace.Timer", "context": "server"},
        "expect": {"op": "greater_than", "value": 0},
        "deadline_s": 5,
    }
    declaration = _declaration(setup=[DOOR_OPENS["setup"][0], wait])

    findings = place_findings(declaration, _MAP, [_PANEL])

    assert _kinds(findings) == ["unmapped"]
    assert findings[0].detail.startswith("setup 2 (wait_until) reads value Workspace.Timer")
    added = [_PANEL, AddedElement("Workspace.Timer", "value", "", "number")]
    assert place_findings(declaration, _MAP, added) == []


def test_a_value_the_change_adds_is_compared_with_its_declared_type():
    """Bug caught: an added value exempt from the type check, so a proposal declaring a number
    and comparing it with text passes."""
    declaration = _with_named(
        {"kind": "attribute", "path": "Workspace.Door", "name": "Streak", "context": "server"},
        {"op": "equals", "value": "3"},
    )
    added = [_PANEL, AddedElement("Workspace.Door", "attribute", "Streak", "number")]

    assert _kinds(place_findings(declaration, _MAP, added)) == ["mistyped"]


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"schema": "squadops.place_map/0"}, "schema is"),
        ({"states": []}, "states is a non-empty list"),
        ({"states": [DOOR_MAP["states"][1]]}, "is the play's start"),
        (
            {"states": [DOOR_MAP["states"][0], {**DOOR_MAP["states"][1], "reading": None}]},
            "names no reading",
        ),
        (
            {"states": [DOOR_MAP["states"][0], {**DOOR_MAP["states"][1], "id": "start"}]},
            "named twice",
        ),
        (
            {
                "states": [
                    {
                        **DOOR_MAP["states"][0],
                        "values": [{**DOOR_MAP["states"][0]["values"][0], "type": "int"}],
                    }
                ]
            },
            "type is one of",
        ),
        ({"provenance": {"place": 3}}, "provenance is an object of text"),
    ],
)
def test_a_map_document_that_cant_be_read_is_refused_by_name(changes, says):
    """Bug caught: a malformed map read as an empty one, so every path reads as unmapped, or
    worse, a map that holds nothing in a state passes everything a type check would refuse."""
    with pytest.raises(PlaceMapError, match=says):
        PlaceMap.from_document(door_map(**changes))


def test_a_map_of_another_tree_or_reader_is_refused_naming_both():
    """Versioned against the baseline. Bug caught: a map read before the last accepted increment
    checked against a proposal on the new tree, refusing what that increment added."""
    with pytest.raises(
        PlaceMapError, match=r"read on tree ffffffffffff.*changes tree eeeeeeeeeeee"
    ):
        _MAP.require_current("e" * 64, "fixture/1")
    with pytest.raises(PlaceMapError, match="read by fixture/1"):
        _MAP.require_current("f" * 64, "roblox-studio/1")
    assert _MAP.require_current("f" * 64, "fixture/1") is _MAP


def test_the_proposer_is_shown_each_instance_once_with_what_it_is_in_each_state():
    """Bug caught: the view flattening states, so a control shown only in one state reads as
    always shown, which is the defect the map is for."""
    lines = instance_lines(_MAP)

    assert "- `Workspace.Door` Part, server" in lines
    assert (
        "- `PlayerGui.Hud.Menu.Close` TextButton, client: start not shown, not actionable; "
        "menu_open shown, actionable"
    ) in lines
    assert "- attribute `Workspace.Door` `Floor`: number, server" in value_lines(_MAP)


def test_a_request_that_adds_nothing_keeps_the_identity_it_had_before_adds():
    """``adds`` is left out of the document and its hash when empty, as ``moves_goals`` is. Bug
    caught: an empty ``adds`` hashed into every request, so each change request stored before
    R5.39 (2.9's Campaigns among them) is refused on load as content that doesn't match its hash.
    The hash is the door request's, computed on main at 06b7d603, before ``adds`` existed."""
    import yaml

    from squadops.campaigns.change_request import stored_change_request, validate_proposal
    from tests.unit.campaigns.test_scenario_criterion import _ctx, _request

    request = validate_proposal(_request(), _ctx()).change_request

    assert request.content_hash == (
        "68c3deb87222d6b41819f6f0b88528f55ace5a198045b082a7a38633fe82f23e"
    )
    assert "adds" not in yaml.safe_load(stored_change_request(request))


_STATES = {
    "schema": "squadops.place_states/1",
    "ready": {
        "observe": {"kind": "gui_state", "path": "PlayerGui.Hud.MenuButton", "state": "visible",
                    "context": "client"},
        "expect": {"op": "equals", "value": True},
    },
    "states": [
        {
            "id": "menu_open",
            "reading": DOOR_MAP["states"][1]["reading"],
            "route": DOOR_MAP["states"][1]["route"],
        }
    ],
}  # fmt: skip


def test_each_declared_state_is_read_by_a_scenario_its_reader_runs():
    """Bugs caught: a state's read that doesn't wait for the play to start, so its route clicks
    before the UI is built; one that reads the map before its reading holds; or a scenario the
    reader refuses, so no map can be read at all."""
    from squadops.remote_execution.place_map import PlaceStates

    [(start, none, first), (state, reading, second)] = PlaceStates.from_document(_STATES).scenarios(
        "fixture/1"
    )

    assert (start, none, state) == ("start", None, "menu_open")
    assert reading == _STATES["states"][0]["reading"]
    for document in (first, second):
        read_declaration(document, VOCABULARY)
    assert [a["action"] for a in first["setup"]] == ["wait_until"]
    assert [a["action"] for a in second["setup"]] == ["wait_until", "click_gui", "wait_until"]
    assert second["setup"][-1]["observe"] == reading["observe"]
    assert second["assertions"] == [{"id": "in-state", **reading}]


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"schema": "squadops.place_states/0"}, "schema is"),
        ({"states": [{**_STATES["states"][0], "id": "start"}]}, "named 'start'"),
        ({"states": [{**_STATES["states"][0], "route": []}]}, "non-empty list of actions"),
        ({"ready": {"observe": {}}}, "ready is an object of observe and expect"),
        ({"states": [_STATES["states"][0], _STATES["states"][0]]}, "named twice"),
    ],
)
def test_a_states_declaration_that_cant_be_read_is_refused_by_name(changes, says):
    """Bug caught: a state reached by nothing read as the start, so two states share one map; or
    a declaration that names the start twice, so a later read overwrites it."""
    from squadops.remote_execution.place_map import PlaceStates

    with pytest.raises(PlaceMapError, match=says):
        PlaceStates.from_document({**_STATES, **changes})
