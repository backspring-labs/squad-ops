"""The place's map and the check a scenario is read against (SIP-0117 R5.39, #3332).

The declaration is the remote-execution fixture's door scenario, read by its own reader; the map
is the fixture's (``place_map_fixture``). The seam itself is entered at the proposal handler in
``tests/unit/capabilities/test_strategy_propose_product_increment.py``.
"""

from __future__ import annotations

import copy
import re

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
from tests.unit.remote_execution.place_map_fixture import (
    DOOR_MAP,
    TALLY,
    TALLY_COUNT,
    TALLY_TOTAL,
    TEXT_READS_AS,
    door_map,
    tally_map,
)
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
    assert "step 2 (click_gui) names PlayerGui.DoorPanel.OpenButton" in finding.detail


@pytest.mark.parametrize(
    ("observe", "expect", "kind", "says"),
    [
        # In the server, where the client's UI isn't: the map says which context holds it.
        (
            {"kind": "gui_state", "path": "PlayerGui.Deck.Lever", "state": "visible"},
            {"op": "equals", "value": True},
            "unmapped",
            "holds it in another context, in crate_open, start",
        ),
        # An attribute the game sets nowhere, on an instance that is there.
        (
            {"kind": "attribute", "path": "Workspace.Door", "name": "Dial"},
            {"op": "equals", "value": 2},
            "unmapped",
            "the place sets no such value there in any state",
        ),
        # The 2.9 rehearsals' defect: a key written as text where the game holds a number.
        (
            {"kind": "attribute", "path": "Workspace.Door", "name": "Gauge"},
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
            {"kind": "attribute", "path": "Workspace.Door", "name": "Gauge"},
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
        steps=[{"action": "click_gui", "path": "PlayerGui.Deck.Crate.Bench"}],
    )
    shown_somewhere = _MAP.states[1].instances[3]
    assert shown_somewhere.actionable  # the fixture's crate_open state shows it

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
        "observe": {"kind": "value", "path": "Workspace.Rack", "context": "server"},
        "expect": {"op": "greater_than", "value": 0},
        "deadline_s": 5,
    }
    declaration = _declaration(setup=[DOOR_OPENS["setup"][0], wait])

    findings = place_findings(declaration, _MAP, [_PANEL])

    assert _kinds(findings) == ["unmapped"]
    assert findings[0].detail.startswith("setup 2 (wait_until) reads value Workspace.Rack")
    added = [_PANEL, AddedElement("Workspace.Rack", "value", "", "number")]
    assert place_findings(declaration, _MAP, added) == []


def test_a_value_the_change_adds_is_compared_with_its_declared_type():
    """Bug caught: an added value exempt from the type check, so a proposal declaring a number
    and comparing it with text passes."""
    declaration = _with_named(
        {"kind": "attribute", "path": "Workspace.Door", "name": "Valve", "context": "server"},
        {"op": "equals", "value": "3"},
    )
    added = [_PANEL, AddedElement("Workspace.Door", "attribute", "Valve", "number")]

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
        "- `PlayerGui.Deck.Crate.Bench` TextButton, client: start not shown, not actionable; "
        "crate_open shown, actionable"
    ) in lines
    assert "- attribute `Workspace.Door` `Gauge`: number, server" in value_lines(_MAP)


def test_a_request_that_adds_nothing_keeps_the_identity_it_had_before_adds():
    """``adds`` is left out of the document and its hash when empty, as ``moves_goals`` is. Bug
    caught: an empty ``adds`` hashed into every request, so each change request stored before
    R5.39 (2.9's Campaigns among them) is refused on load as content that doesn't match its hash.
    The hash is the door request's, computed on main at 06b7d603, before ``adds`` existed."""
    import dataclasses

    import yaml

    from squadops.campaigns.change_request import (
        content_hash,
        stored_change_request,
        validate_proposal,
    )
    from tests.unit.campaigns.test_scenario_criterion import _ctx, _request

    request = validate_proposal(_request(), _ctx()).change_request
    # A request stored before §24ek's main mark too: the same request, its mark taken off.
    unmarked = dataclasses.replace(
        request, prd_delta=tuple(dataclasses.replace(s, main="") for s in request.prd_delta)
    )

    assert content_hash(unmarked) == (
        "68c3deb87222d6b41819f6f0b88528f55ace5a198045b082a7a38633fe82f23e"
    )
    assert "adds" not in yaml.safe_load(stored_change_request(request))


_STATES = {
    "schema": "squadops.place_states/1",
    "ready": {
        "observe": {"kind": "gui_state", "path": "PlayerGui.Deck.Lever", "state": "visible",
                    "context": "client"},
        "expect": {"op": "equals", "value": True},
    },
    "states": [
        {
            "id": "crate_open",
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

    assert (start, none, state) == ("start", None, "crate_open")
    assert reading == _STATES["states"][0]["reading"]
    for document in (first, second):
        read_declaration(document, VOCABULARY)
    assert [a["action"] for a in first["setup"]] == ["wait_until"]
    assert [a["action"] for a in second["setup"]] == ["wait_until", "click_gui", "wait_until"]
    assert second["setup"][-1]["observe"] == reading["observe"]
    assert second["assertions"] == [{"id": "in-state", **reading}]


def test_a_declaration_names_the_place_it_pins_only_as_its_second_schema():
    """#3475. Bugs caught: the place dropped on reading, so every play pins none and is refused;
    or a /1 declaration read as pinning some place."""
    from squadops.remote_execution.place_map import PlaceStates

    pinned = {**_STATES, "schema": "squadops.place_states/2", "place": "b" * 64}

    assert PlaceStates.from_document(pinned).place == "b" * 64
    assert PlaceStates.from_document(pinned).states == PlaceStates.from_document(_STATES).states
    assert PlaceStates.from_document(_STATES).place == ""
    assert PlaceStates.start_only().place == ""


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"schema": "squadops.place_states/0"}, "schema is"),
        ({"states": [{**_STATES["states"][0], "id": "start"}]}, "named 'start'"),
        ({"states": [{**_STATES["states"][0], "route": []}]}, "non-empty list of actions"),
        ({"ready": {"observe": {}}}, "ready is an object of observe and expect"),
        ({"states": [_STATES["states"][0], _STATES["states"][0]]}, "named twice"),
        # #3475: a /2 declaration names its place, as a digest; a /1 one names none.
        ({"schema": "squadops.place_states/2"}, r"missing keys \['place'\]"),
        ({"schema": "squadops.place_states/2", "place": "A" * 64}, "64 lowercase hex"),
        ({"schema": "squadops.place_states/2", "place": "a" * 63}, "64 lowercase hex"),
        ({"place": "a" * 64}, r"unknown keys \['place'\]"),
    ],
)
def test_a_states_declaration_that_cant_be_read_is_refused_by_name(changes, says):
    """Bug caught: a state reached by nothing read as the start, so two states share one map; or
    a declaration that names the start twice, so a later read overwrites it."""
    from squadops.remote_execution.place_map import PlaceStates

    with pytest.raises(PlaceMapError, match=says):
        PlaceStates.from_document({**_STATES, **changes})


def test_an_action_that_names_a_part_needs_it_there_and_only_a_control_needs_acting_on():
    """The Spark's review of part 1. Bug caught: every action whose argument is ``path`` held
    to ``actionable``, so a move to a part (item 1, #3330), whose ``actionable`` doesn't apply,
    is refused ``not_actionable``; and a move to a part that isn't there passing."""
    from squadops.remote_execution.scenario import ScenarioVocabulary

    document = VOCABULARY.to_document()
    document["actions"]["move_to_instance"] = {"path": "text", "deadline_s": "seconds"}
    vocabulary = ScenarioVocabulary.from_document(document)

    def moving_to(path: str):
        scenario = copy.deepcopy(DOOR_OPENS)
        scenario["steps"] = [{"action": "move_to_instance", "path": path, "deadline_s": 8}]
        return read_declaration(scenario, vocabulary)

    assert place_findings(moving_to("Workspace.Door"), _MAP) == []
    [finding] = place_findings(moving_to("Workspace.Gate"), _MAP)
    assert finding.kind == "unmapped"
    assert "step 1 (move_to_instance) names Workspace.Gate" in finding.detail


@pytest.mark.parametrize(
    ("added", "kinds"),
    [
        # Added in the client, where the map doesn't hold it: the client's reading passes.
        ({"path": "Workspace.Door", "kind": "attribute", "name": "Gauge", "type": "number",
          "context": "client"}, []),
        # Added in every context, and the map holds it in the server: it isn't all added.
        ({"path": "Workspace.Door", "kind": "attribute", "name": "Gauge", "type": "number"},
         ["adds_what_is_there"]),
        # Added in the server, which already holds it, and so not in the client that reads it.
        ({"path": "Workspace.Door", "kind": "attribute", "name": "Gauge", "type": "number",
          "context": "server"}, ["adds_what_is_there", "path_unmapped"]),
    ],
)  # fmt: skip
def test_an_addition_is_judged_in_the_context_it_is_added_in(added, kinds):
    """The Spark's review of part 1. Bug caught: an addition the map holds only in another
    context refused as already there, while the client's reading of it would be refused as
    unmapped without it, so no proposal could read it in the client at all."""
    from squadops.campaigns.change_request import validate_proposal
    from tests.unit.campaigns.test_scenario_criterion import _ctx, _request

    reading = {
        "id": "door-open",
        "observe": {"kind": "attribute", "path": "Workspace.Door", "name": "Gauge",
                    "context": "client"},
        "expect": {"op": "equals", "value": 2},
    }  # fmt: skip
    scenario = {**DOOR_OPENS, "assertions": [DOOR_OPENS["assertions"][0], reading]}
    request = {
        **_request(scenario, surface="Workspace.Door"),
        "adds": [{"path": "PlayerGui.DoorPanel"}, added],
    }
    context = _ctx()
    product = context.product.__class__(**{**context.product.__dict__, "place_map": _MAP})

    verdict = validate_proposal(
        request, context.__class__(**{**context.__dict__, "product": product})
    )

    assert [r.kind.value for r in verdict.refusals] == kinds


@pytest.mark.parametrize(
    ("entry", "says"),
    [
        ({"path": "  "}, "its path is non-empty text"),
        ({"path": "Workspace.Door", "kind": "attribute", "name": 3, "type": "number"},
         "its name as text"),
        ({"path": "Workspace.Door", "context": 1}, "its context, when named, text"),
    ],
)  # fmt: skip
def test_an_addition_that_cant_be_read_is_refused_by_name(entry, says):
    """The Spark's review of part 1. Bugs caught: an empty path accepted, which every path
    under it then reads as added; a name that isn't text coerced, where the map's own reader
    refuses one."""
    from squadops.campaigns.change_request import RefusalKind, validate_proposal
    from tests.unit.campaigns.test_scenario_criterion import _ctx, _request

    verdict = validate_proposal({**_request(), "adds": [entry]}, _ctx())

    [refusal] = verdict.refusals
    assert refusal.kind is RefusalKind.MALFORMED
    assert says in refusal.detail


def _large_map(parts: int = 13_000) -> PlaceMap:
    """A map the size of the live read of the first played product (about 13,000 instances a state):
    the fixture's controls, buried under a deep screen, among ``parts`` plain parts, each with a
    stated property, and a few hundred attributes."""
    document = door_map()
    start = document["states"][0]
    start["instances"] = [
        *start["instances"],
        {"path": "PlayerGui.Deck.Crate.Rack.Dial.Lever2", "class": "TextButton",
         "context": "client", "visible": True, "actionable": True},
        *({"path": f"Workspace.Yard.Row{n // 100}.Part{n}", "class": "Part",
           "context": "server"} for n in range(parts)),
    ]  # fmt: skip
    start["values"] = [
        *start["values"],
        *({"kind": "property", "path": f"Workspace.Yard.Row{n // 100}.Part{n}",
           "name": "Transparency", "type": "number", "context": "server"} for n in range(parts)),
        *({"kind": "attribute", "path": f"Workspace.Yard.Row{n}", "name": "Gauge",
           "type": "number", "context": "server"} for n in range(300)),
    ]  # fmt: skip
    document["states"] = [start]
    return PlaceMap.from_document(document)


def test_the_view_of_a_whole_places_map_fits_its_budget_and_says_what_it_leaves_out():
    """Part 3, the Spark's two asks. Bugs caught: a whole place's map rendered into the request,
    past any model's room (the live read is about 13,000 instances a state); a selection the
    proposer can't tell is one; counts that don't add up to the map."""
    from squadops.remote_execution.place_map import OMITTED_CONTAINERS, VIEW_CHARS, map_view

    place_map = _large_map()
    view = map_view(place_map)

    listed = "\n".join((*view.instance_lines, *view.value_lines))
    assert len(listed) <= VIEW_CHARS
    assert len("\n".join(view.omitted_lines)) < 4_000
    assert len(view.omitted_lines) <= OMITTED_CONTAINERS + 1
    held = {(i.context, i.path) for i in place_map.states[0].instances}
    values = {(v.context, v.kind, v.path, v.name) for v in place_map.states[0].values}
    assert view.listed_instances + view.omitted_instances == len(held)
    assert view.listed_values + view.omitted_values == len(values)
    assert view.omitted_instances > 12_000
    assert any(line.startswith("- `Workspace.Yard.Row") for line in view.omitted_lines)


def test_the_view_lists_what_a_scenario_acts_on_and_reads_before_plain_parts():
    """Bug caught: the selection cut by path order, so a control deep under a screen, or an
    attribute a scenario keys a rule on, is left out while plain parts fill the budget."""
    from squadops.remote_execution.place_map import map_view

    view = map_view(_large_map())

    assert any("`PlayerGui.Deck.Crate.Rack.Dial.Lever2` TextButton" in line
               for line in view.instance_lines)  # fmt: skip
    assert "- attribute `Workspace.Door` `Gauge`: number, server" in view.value_lines
    # Every attribute is listed before the budget is spent on plain parts' properties.
    assert sum(" `Gauge`: number" in line for line in view.value_lines) == 301
    assert view.omitted_values > 0 and view.omitted_instances > 12_000


def test_a_map_that_fits_is_shown_whole_and_says_nothing_is_left_out():
    """Bug caught: a small place's map reduced for no reason, or told it's a selection when the
    proposer was shown all of it."""
    from squadops.remote_execution.place_map import map_view

    view = map_view(_MAP)

    assert list(view.instance_lines) == instance_lines(_MAP)
    assert list(view.value_lines) == value_lines(_MAP)
    assert (view.omitted_lines, view.omitted_instances, view.omitted_values) == ((), 0, 0)


def test_the_view_fills_its_budget_tier_by_tier():
    """Each budget one line larger lists the next item in the view's order: a control, then a
    screen, then a value the map lists whole, then the rest of the GUI, then a property, then a
    plain part. Bugs caught: a tier dropped or reordered, so under a tight budget a screen's
    decoration crowds out the control a scenario clicks or the attribute it reads."""
    from squadops.remote_execution.place_map import map_view

    document = door_map(enumerates=["attribute"])
    start = document["states"][0]
    start["instances"] = [
        {"path": "PlayerGui.DeckOfTheLongestScreenName", "class": "ScreenGui", "context": "client", "visible": True},
        {"path": "PlayerGui.DeckOfTheLongestScreenName.Frame", "class": "Frame", "context": "client", "visible": True},
        {"path": "PlayerGui.DeckOfTheLongestScreenName.Frame.Lever", "class": "TextButton", "context": "client",
         "visible": True, "actionable": True},
        {"path": "Workspace.Yard", "class": "Part", "context": "server"},
    ]  # fmt: skip
    start["values"] = [
        {"kind": "property", "path": "Workspace.Yard", "name": "Transparency", "type": "number",
         "context": "server"},
        {"kind": "attribute", "path": "Workspace.Yard", "name": "Gauge", "type": "number",
         "context": "server"},
    ]  # fmt: skip
    document["states"] = [start]
    place_map = PlaceMap.from_document(document)
    inst, vals = instance_lines(place_map), value_lines(place_map)
    by_text = {line: line for line in (*inst, *vals)}
    order = [
        next(line for line in inst if "Frame.Lever`" in line),
        next(line for line in inst if "`PlayerGui.DeckOfTheLongestScreenName` " in line),
        next(line for line in vals if "`Gauge`" in line),
        next(line for line in inst if "`PlayerGui.DeckOfTheLongestScreenName.Frame` " in line),
        next(line for line in vals if "`Transparency`" in line),
        next(line for line in inst if "`Workspace.Yard` " in line),
    ]
    assert set(order) == set(by_text)
    # The screen's line is longer than the value's, so a value ranked above the screen would fit
    # in the screen's room, and the order is visible in what's listed.
    assert len(order[1]) > len(order[2])

    for n in range(1, len(order) + 1):
        view = map_view(place_map, budget=sum(len(line) + 1 for line in order[:n]))
        assert set((*view.instance_lines, *view.value_lines)) == set(order[:n]), n


def test_the_view_sums_the_containers_past_the_ones_it_names():
    """Bug caught: past ``OMITTED_CONTAINERS``, the remaining containers dropped from the count,
    so the proposer is told less is left out than is."""
    from squadops.remote_execution.place_map import OMITTED_CONTAINERS, map_view

    view = map_view(_large_map())

    assert len(view.omitted_lines) == OMITTED_CONTAINERS + 1
    assert view.omitted_lines[-1].startswith("- and ")
    assert "more containers, holding" in view.omitted_lines[-1]


def _packed(held: dict) -> list[tuple[str, str]]:
    from squadops.remote_execution.place_map import state_evidence_parts

    return state_evidence_parts(held, limit=64)


def test_a_state_read_travels_in_parts_and_comes_back_whole():
    """Bug caught: a part dropped or reordered on the way, so the map is read from part of a
    state and every path past the gap reads as unmapped."""
    from squadops.remote_execution.place_map import state_evidence_parts, state_from_evidence

    held = {
        "instances": DOOR_MAP["states"][0]["instances"],
        "values": [],
        "skipped": ["x"],
        "enumerates": ["attribute"],
        "controls": ["click_gui"],
        "reads_as": TEXT_READS_AS,
    }

    parts = state_evidence_parts(held, limit=64)

    assert len(parts) > 3 and all(len(c) <= 64 for _, c in parts)
    assert state_from_evidence([("console.txt", "noise"), *reversed(parts)]) == held


@pytest.mark.parametrize(
    ("edit", "says"),
    [
        (lambda parts: parts[1:], "don't add up"),
        (lambda parts: [*parts, parts[0]], "came twice"),
        (lambda parts: [(parts[0][0].replace("-of-", "-of-9"), parts[0][1]), *parts[1:]],
         "don't add up"),
        (lambda parts: [(n, "AAAA" + c) for n, c in parts], "doesn't decode"),
        (lambda parts: [], "parts [] of none"),
        # Parts that decode, to something that isn't a state's read.
        (lambda parts: _packed({"instances": [], "values": []}), "isn't a state's"),
        # A worker built before the reader declared what reads a listed value (#3480): named, so
        # the operator can tell it from a read that came back as something else.
        (
            lambda parts: _packed({"instances": [], "values": [], "skipped": [],
                                   "enumerates": [], "controls": []}),
            "it lacks ['reads_as'] and holds nothing beside them",
        ),
        (
            lambda parts: _packed({"instances": [], "values": [], "skipped": [], "enumerates": [],
                                   "controls": [], "reads_as": [], "aliases": []}),
            "it lacks nothing and holds ['aliases'] beside them",
        ),
    ],
)  # fmt: skip
def test_a_state_reads_evidence_that_doesnt_add_up_is_refused_by_name(edit, says):
    """Bug caught: a missing, repeated or foreign part read as a smaller state, so the map
    silently holds less than the place does."""
    from squadops.remote_execution.place_map import state_evidence_parts, state_from_evidence

    held = {
        "instances": DOOR_MAP["states"][0]["instances"],
        "values": [],
        "skipped": [],
        "enumerates": ["attribute"],
        "controls": ["click_gui"],
        "reads_as": [],
    }
    parts = state_evidence_parts(held, limit=64)

    with pytest.raises(PlaceMapError, match=re.escape(says)):
        state_from_evidence(edit(parts))


def test_a_value_the_map_lists_whole_comes_before_a_screens_inner_gui():
    """Bug caught: values of a kind the map lists whole (the attributes a scenario keys rules
    on) ranked with plain properties, below every screen's inner frames, so a GUI-heavy place
    spends the budget on frames and drops the attributes."""
    from squadops.remote_execution.place_map import map_view

    document = door_map(enumerates=["attribute"])
    start = document["states"][0]
    start["instances"] = [
        {"path": "PlayerGui.S", "class": "ScreenGui", "context": "client", "visible": True},
        {"path": "PlayerGui.S.F", "class": "Frame", "context": "client", "visible": True},
        {"path": "Workspace.AVeryLongContainerName", "class": "Part", "context": "server"},
    ]  # fmt: skip
    start["values"] = [
        {"kind": "attribute", "path": "Workspace.AVeryLongContainerName", "name": "Gauge",
         "type": "number", "context": "server"},
    ]  # fmt: skip
    document["states"] = [start]
    place_map = PlaceMap.from_document(document)
    screen = next(line for line in instance_lines(place_map) if "`PlayerGui.S` " in line)
    inner = next(line for line in instance_lines(place_map) if "`PlayerGui.S.F` " in line)
    [value] = value_lines(place_map)
    assert len(inner) < len(value)

    view = map_view(place_map, budget=len(screen) + len(value) + 2)

    assert set((*view.instance_lines, *view.value_lines)) == {screen, value}


def _compared(reading_observe: dict, observe: dict, expect: dict):
    """A scenario that reads ``reading_observe`` as ``t0``, holds a key, and asserts ``observe``
    against it, read by Studio's vocabulary, which declares ``take_reading`` (R5.41)."""
    from adapters.remote_execution.game_dev_roblox_studio.vocabulary import (
        VOCABULARY as STUDIO,
    )

    return read_declaration(
        {
            "schema": "squadops.scenario/1",
            "scenario_id": "C-7",
            "reader": "roblox-studio/1",
            "setup": [{"action": "take_reading", "name": "t0", "observe": reading_observe}],
            "steps": [{"action": "hold_key", "key": "W", "seconds": 2}],
            "assertions": [{"id": "moved", "observe": observe, "expect": expect}],
            "named_assertion": "moved",
        },
        STUDIO,
    )


_GAUGE = {"kind": "attribute", "path": "Workspace.Door", "name": "Gauge", "context": "server"}
_COLLIDES = {"kind": "property", "path": "Workspace.Door", "name": "CanCollide",
             "context": "server"}  # fmt: skip
_LABEL = {"kind": "attribute", "path": "Workspace.Door", "name": "Label", "context": "server"}


def _labelled_map() -> PlaceMap:
    document = door_map()
    document["states"][0]["values"] = [
        *document["states"][0]["values"],
        {"kind": "attribute", "path": "Workspace.Door", "name": "Label", "type": "text",
         "context": "server"},
    ]  # fmt: skip
    return PlaceMap.from_document(document)


@pytest.mark.parametrize(
    ("reading", "observe", "expect", "kinds"),
    [
        # A reading of a path no state holds: an observation in its own right (the Spark's review).
        ({**_GAUGE, "path": "Workspace.Gate"}, _GAUGE,
         {"op": "changed", "from": "t0"}, ["unmapped"]),
        # A change is a number's: a boolean at the assertion's end...
        (_GAUGE, _COLLIDES, {"op": "changed_by", "from": "t0", "band": [0, 1]}, ["mistyped"]),
        # ...or at the reading's.
        (_COLLIDES, _GAUGE, {"op": "changed_by", "from": "t0", "band": [0, 1]}, ["mistyped"]),
        # Text with no `as` isn't numbered; with it, it is.
        (_LABEL, _LABEL, {"op": "changed_by", "from": "t0", "band": [-1, 0]}, ["mistyped", "mistyped"]),
        (_LABEL, _LABEL, {"op": "changed_by", "from": "t0", "band": [-1, 0], "as": "clock"}, []),
        # changed and unchanged compare any kind.
        (_COLLIDES, _COLLIDES, {"op": "unchanged", "from": "t0"}, []),
    ],
)  # fmt: skip
def test_a_comparison_is_checked_against_the_map_at_both_its_ends(reading, observe, expect, kinds):
    """SIP-0117 R5.41 with R5.39. Bugs caught: a reading never checked against the map, so a
    misspelt reading fails the play; changed_by keyed on a boolean, or on text whose numbering
    nobody declared, passing the seam."""
    findings = place_findings(_compared(reading, observe, expect), _labelled_map())

    assert [f.kind for f in findings] == kinds, [f.detail for f in findings]


# --- #3480: what a text value reads at each state -----------------------------------------------


def _with_texts(start: dict, crate_open: dict) -> PlaceMap:
    """The door map with a label read at both states: ``start`` and ``crate_open`` are each
    state's label values (path → the value's extra fields)."""
    document = door_map()
    for state, labels in zip(document["states"], (start, crate_open), strict=True):
        state["instances"] = [
            *state["instances"],
            *({"path": path, "class": "TextLabel", "context": "client", "visible": True}
              for path in labels),
        ]  # fmt: skip
        state["values"] = [
            *state["values"],
            *({"kind": "property", "path": path, "name": "Text", "type": "text",
               "context": "client", **fields} for path, fields in labels.items()),
        ]  # fmt: skip
    return PlaceMap.from_document(document)


def test_a_labels_text_is_shown_as_each_state_read_it():
    """#3480 part 1: the proposer is shown each text label's value at each state. Bugs caught: a
    proposer that can't tell which of two labels shows the count (the 2026-12-06 return); a
    text that differs by state shown once, as though it held; a cut text shown with nothing
    saying it was cut; a value of another type given a text it never had."""
    place_map = _with_texts(
        {"PlayerGui.Deck.Gold": {"text": "Gold: 0 / 100"},
         "PlayerGui.Deck.Title": {"text": "Crate"},
         "PlayerGui.Deck.Story": {"text": "x" * 200, "text_chars": 640}},
        {"PlayerGui.Deck.Gold": {"text": "Gold: 15 / 100"},
         "PlayerGui.Deck.Title": {"text": "Crate"},
         "PlayerGui.Deck.Story": {"text": "x" * 200, "text_chars": 640}},
    )  # fmt: skip

    lines = {line.split("`")[1]: line for line in value_lines(place_map) if "`Text`" in line}

    assert lines["PlayerGui.Deck.Gold"] == (
        '- property `PlayerGui.Deck.Gold` `Text`: text, client; reads "Gold: 0 / 100" at start, '
        '"Gold: 15 / 100" at crate_open'
    )
    assert lines["PlayerGui.Deck.Title"].endswith('; reads "Crate"')
    assert lines["PlayerGui.Deck.Story"].endswith("(its first 200 of 640 characters)")
    assert not any("reads" in line for line in value_lines(place_map) if "`Text`" not in line)


def test_a_moving_text_is_one_value_and_the_check_never_reads_it():
    """#3480's second guard: a value that moves (a timer, a count) is as read at its state. Bugs
    caught: two reads of one tree with a running clock written as two values, or one the map's
    check refuses a scenario on; a scenario's expected text compared with what the read saw."""
    from squadops.remote_execution.place_map import place_findings

    a = _with_texts({"PlayerGui.Deck.Clock": {"text": "0:01"}}, {})
    b = _with_texts({"PlayerGui.Deck.Clock": {"text": "0:07"}}, {})
    reads_clock = _with_named(
        {"kind": "property", "path": "PlayerGui.Deck.Clock", "name": "Text", "context": "client"},
        {"op": "equals", "value": "0:30"},
    )

    keys = [
        [(v.context, v.kind, v.path, v.name, v.value_type) for v in m.states[0].values]
        for m in (a, b)
    ]
    assert keys[0] == keys[1]
    assert place_findings(reads_clock, a, [_PANEL]) == []
    assert place_findings(reads_clock, b, [_PANEL]) == []


@pytest.mark.parametrize(
    "fields",
    [{"text": 5}, {"text_chars": 300}, {"text": "short", "text_chars": 3}],
    ids=["a-text-that-isnt-text", "a-cut-with-no-text", "a-cut-shorter-than-its-text"],
)
def test_a_text_the_map_cant_hold_is_refused(fields):
    """Bug caught: a malformed text read in, so a proposal is shown a value the place never
    showed, or a cut that isn't one."""
    with pytest.raises(PlaceMapError, match="text"):
        _with_texts({"PlayerGui.Deck.Gold": fields}, {})


def test_what_a_shown_label_reads_is_listed_before_a_whole_places_attributes():
    """#3480, read on the played product's live map (2026-12-13): with the label texts ranked
    beside the other values a scenario reads, a whole place's attributes filled the budget, and the
    proposer was shown no label's text at all. Bug caught: the view holding none of what the map
    now carries, so the proposer still guesses which label shows the count; a hidden label's text
    taking a shown one's room."""
    from squadops.remote_execution.place_map import map_view

    document = door_map()
    start = _large_map().states[0]
    labels = [("PlayerGui.Deck.Gold", True, "Gold: 15 / 100"), ("PlayerGui.Deck.Spare", False, "x")]
    document["states"] = [{
        "id": "start", "reading": None, "route": [],
        "instances": [
            *({"path": i.path, "class": i.class_name, "context": i.context,
               **({"visible": i.visible} if i.visible is not None else {})}
              for i in start.instances),
            *({"path": p, "class": "TextLabel", "context": "client", "visible": shown}
              for p, shown, _ in labels),
        ],
        "values": [
            *({"kind": v.kind, "path": v.path, "name": v.name, "type": v.value_type,
               "context": v.context} for v in start.values),
            *({"kind": "property", "path": p, "name": "Text", "type": "text",
               "context": "client", "text": text} for p, _, text in labels),
            # attributes enough to fill the budget on their own, as a whole place's do
            *({"kind": "attribute", "path": f"Workspace.Yard.Row{n // 100}.Part{n}.Marker",
               "name": "Ownership", "type": "text", "context": "client"} for n in range(600)),
        ],
    }]  # fmt: skip

    view = map_view(PlaceMap.from_document(document))

    assert (
        '- property `PlayerGui.Deck.Gold` `Text`: text, client; reads "Gold: 15 / 100"'
        in view.value_lines
    )
    assert not any("PlayerGui.Deck.Spare" in line for line in view.value_lines)
    assert view.omitted_values > 0


# --- #3480 part 2 (SIP-0117 R5.61): an observation the reader says reads a listed value --------

_TALLY_MAP = PlaceMap.from_document(tally_map())


def _reads_text(path: str, expect: dict | None = None, *, state: str = "text"):
    """The door scenario, its named check a ``gui_state`` of ``path`` in the client."""
    return _with_named(
        {"kind": "gui_state", "path": path, "state": state, "context": "client"},
        expect or {"op": "equals", "value": "1 / 3"},
    )


def test_a_containers_text_is_refused_naming_the_labels_under_it_nearest_first():
    """#3480's second proposal (2026-12-06): it named a panel and asked for its text. The reader
    answers that a panel has none, so the check never ran and a gate ruling was spent. Bugs
    caught: the read passing the seam; a refusal that doesn't say where the text is, so the
    revision guesses again; the labels named deepest first."""
    [finding] = place_findings(_reads_text(TALLY), _TALLY_MAP, [_PANEL])

    assert finding.kind == "unmapped"
    assert finding.detail == (
        f"assertion door-open reads gui_state {TALLY} in client: gui_state state 'text' reads "
        "what the map lists as property 'Text', and no state of the place lists one at that "
        "path, which the map holds as Frame, and the proposal doesn't add one. Under it, these "
        f"hold one: {TALLY_COUNT}, {TALLY_TOTAL}."
    )


@pytest.mark.parametrize(
    ("expect", "says"),
    [
        ({"op": "equals", "value": "1 / 3"}, None),
        ({"op": "contains", "value": "/ 3"}, None),
        ({"op": "absent"}, None),
        # The label's text is text, whichever observation reads it.
        ({"op": "greater_than", "value": 0}, "holds that value as text, not a number"),
        ({"op": "equals", "value": 1}, "compares it with 1 (number), and the place holds that "
                                       "value as text"),
    ],
    ids=["equals-text", "contains", "absent", "ordered", "equals-a-number"],
)  # fmt: skip
def test_a_labels_text_is_checked_as_the_value_the_map_lists_for_it(expect, says):
    """Bugs caught: a label's own text refused because the map lists it under another
    observation; and a comparison the reader can never meet (text against a number) passing
    because the declared reading was resolved for presence and not for type."""
    findings = place_findings(_reads_text(TALLY_COUNT, expect), _TALLY_MAP, [_PANEL])

    assert [f.kind for f in findings] == ([] if says is None else ["mistyped"])
    assert says is None or says in findings[0].detail


def test_a_reader_that_declares_no_reading_leaves_a_containers_text_to_the_play():
    """Shared code names no observation kind: only the reader's declaration makes the check.
    Bug caught: ``gui_state`` or ``Text`` hard-wired into the shared check, so a reader whose
    map lists text another way has every text read refused."""
    undeclared = PlaceMap.from_document(tally_map(reads_as=[]))

    assert place_findings(_reads_text(TALLY), undeclared, [_PANEL]) == []


def test_the_kinds_other_observations_are_not_read_as_the_listed_value():
    """Bug caught: the declaration matched on its kind alone, so whether a panel is shown, which
    the map does hold, is refused for want of a text."""
    assert place_findings(_reads_text(TALLY, {"op": "equals", "value": True}, state="visible"),
                          _TALLY_MAP, [_PANEL]) == []  # fmt: skip


@pytest.mark.parametrize(
    ("path", "adds", "kinds"),
    [
        # A label the change adds under the panel: what an added instance holds is added with it.
        (f"{TALLY}.Best", [AddedElement(f"{TALLY}.Best")], []),
        # The panel's own text, added and named as the map would list it, or as it is observed.
        (TALLY, [AddedElement(TALLY, kind="property", name="Text", value_type="text")], []),
        (TALLY, [AddedElement(TALLY, kind="gui_state", value_type="text")], []),
        # Added in the server only: the client's panel still has none.
        (TALLY, [AddedElement(TALLY, kind="property", name="Text", value_type="text",
                              context="server")], ["unmapped"]),
        # Added as a number, and compared with text.
        (TALLY, [AddedElement(TALLY, kind="property", name="Text", value_type="number")],
         ["mistyped"]),
    ],
    ids=["an-added-label", "added-as-listed", "added-as-observed", "added-elsewhere",
         "added-as-a-number"],
)  # fmt: skip
def test_a_text_the_change_adds_is_read_as_the_proposal_declares_it(path, adds, kinds):
    """Bugs caught: a feature that adds a readout refused for reading it; an addition honoured
    in a context it wasn't made in; an added value's declared type ignored."""
    findings = place_findings(_reads_text(path), _TALLY_MAP, [_PANEL, *adds])

    assert [f.kind for f in findings] == kinds


@pytest.mark.parametrize(
    ("labels", "says"),
    [
        ((), "doesn't add one. Nothing under it holds one."),
        ((TALLY_TOTAL,), f"Under it, this holds one: {TALLY_TOTAL}."),
        # Eight labels: the six nearest are named, and the panel's own label comes before a
        # row's, though its name sorts after them.
        (
            (*(f"{TALLY}.Row.Cell{n}" for n in range(1, 8)), f"{TALLY}.Zed"),
            f"Under it, 8 hold one, the nearest: {TALLY}.Zed, "
            + ", ".join(f"{TALLY}.Row.Cell{n}" for n in range(1, 6))
            + ".",
        ),
    ],
    ids=["none", "one", "more-than-it-names"],
)
def test_the_hint_counts_what_it_doesnt_name_and_says_when_nothing_is_there(labels, says):
    """Bugs caught: a list container's hundred rows written into one refusal; a hint cut with no
    count, read as the whole list; an empty hint reading as a sentence cut short."""
    place_map = PlaceMap.from_document(tally_map(labels=labels))

    [finding] = place_findings(_reads_text(TALLY), place_map, [_PANEL])

    assert finding.detail.endswith(says)


def test_a_value_of_a_kind_listed_whole_is_named_where_it_is_under_the_path_read():
    """The same hint for an attribute read one level too high. Bug caught: the scenario told the
    value is set nowhere there, when the instance under it holds it."""
    document = door_map()
    for state in document["states"]:
        state["instances"] = [
            *state["instances"],
            {"path": "Workspace", "class": "Workspace", "context": "server"},
        ]
    declaration = _with_named(
        {"kind": "attribute", "path": "Workspace", "name": "Gauge", "context": "server"},
        {"op": "equals", "value": 2},
    )

    [finding] = place_findings(declaration, PlaceMap.from_document(document), [_PANEL])

    assert finding.detail.endswith(
        "the place sets no such value there in any state, and the proposal doesn't add it. "
        "Under it, this holds one: Workspace.Door."
    )


def test_two_readings_of_one_kind_that_differ_in_an_argument_each_read_their_own_value():
    """Bug caught: the first entry of a kind answering for every observation of it, so a caption
    is checked as the text."""
    caption = {"observe": {"kind": "gui_state", "state": "caption"},
               "value": {"kind": "property", "name": "Caption"}}  # fmt: skip
    place_map = PlaceMap.from_document(tally_map(reads_as=[*TEXT_READS_AS, caption]))

    text = place_findings(_reads_text(TALLY_COUNT), place_map, [_PANEL])
    [finding] = place_findings(_reads_text(TALLY_COUNT, state="caption"), place_map, [_PANEL])

    assert text == []
    assert "gui_state state 'caption' reads what the map lists as property 'Caption'" in (
        finding.detail
    )


_OBSERVE, _LISTED = TEXT_READS_AS[0]["observe"], TEXT_READS_AS[0]["value"]


@pytest.mark.parametrize(
    ("reads_as", "says"),
    [
        ({}, "'reads_as' is a list, empty when the reader names none"),
        (["gui_state"], "is an object of 'observe' and 'value'"),
        ([{"observe": _OBSERVE}], "is an object of 'observe' and 'value'"),
        ([{"observe": _OBSERVE, "value": _LISTED, "whole": True}], "is an object of 'observe'"),
        ([{"observe": {"state": "text"}, "value": _LISTED}], "observe is an observation's kind"),
        ([{"observe": {"kind": "gui_state", "state": 1}, "value": _LISTED}],
         "observe is an observation's kind and arguments, as text"),
        ([{"observe": {**_OBSERVE, "path": "PlayerGui.Deck"}, "value": _LISTED}],
         "observe names path, which is each scenario's own"),
        ([{"observe": _OBSERVE, "value": {"kind": "property"}}], "value is a listed value's"),
        ([{"observe": _OBSERVE, "value": {"kind": "", "name": "Text"}}], "value is a listed"),
        ([{"observe": _OBSERVE, "value": {"kind": "property", "name": None}}], "value is a listed"),
        # A kind the read lists whole is listed under its own name: it can't also be another's.
        ([{"observe": {"kind": "attribute"}, "value": _LISTED}],
         "the read lists attribute whole, so it is listed under its own name"),
        # One observation, two values: every `gui_state` `text` also matches the bare kind.
        ([*TEXT_READS_AS, {"observe": {"kind": "gui_state"}, "value": _LISTED}],
         "one observation could match it and the entry for gui_state state 'text'"),
        ([*TEXT_READS_AS, *TEXT_READS_AS], "one observation could match it and the entry for"),
    ],
)  # fmt: skip
def test_a_malformed_reads_as_is_refused_by_name(reads_as, says):
    """Bugs caught: a declaration the check can't apply read as none, so the check silently
    never runs; an entry that names a path, which would hold for one instance only; two entries
    one observation matches, read as whichever came first."""
    with pytest.raises(PlaceMapError, match=re.escape(says)):
        PlaceMap.from_document(door_map(reads_as=reads_as))


def test_a_map_that_leaves_reads_as_out_is_refused_and_never_read_as_declaring_none():
    """Bug caught: a map from a reader built before the declaration read as one that declares
    nothing, so the container check is off and nothing says so."""
    document = door_map()
    del document["reads_as"]

    with pytest.raises(PlaceMapError, match=re.escape("missing keys ['reads_as']")):
        PlaceMap.from_document(document)


# --- #3480 part 3 (SIP-0117 R5.61): a number's digits in a readout, for the ruler ---------------


def _texts_by_state(*texts: str) -> PlaceMap:
    """The tally place, its count reading ``texts`` state by state."""
    document = tally_map()
    for state, text in zip(document["states"], texts, strict=True):
        for value in state["values"]:
            if value["path"] == TALLY_COUNT:
                value["text"] = text
    return PlaceMap.from_document(document)


@pytest.mark.parametrize(
    ("observe", "expect", "texts", "found"),
    [
        # The 2026-12-07 shape, read as the reader's `gui_state` `text` or as the listed value.
        ({"kind": "gui_state", "state": "text"}, {"op": "contains", "value": "3"},
         ("0 / 3", "1 / 3"), ("3", "start", "0 / 3", 2)),
        ({"kind": "property", "name": "Text"}, {"op": "contains", "value": " 30 "},
         ("0 / 30", "1 / 30"), ("30", "start", "0 / 30", 2)),
        # The first state that read more than one number is the one named.
        ({"kind": "gui_state", "state": "text"}, {"op": "contains", "value": "3"},
         ("Ready", "Lap 1 of 3, 0:42"), ("3", "crate_open", "Lap 1 of 3, 0:42", 3)),
        # A number written with a separator is one number.
        ({"kind": "gui_state", "state": "text"}, {"op": "contains", "value": "1,200"},
         ("Gold: 1,200", "Gold: 1,250.5"), None),
        # One number in the readout, the exact check, and text beside the digits: none is the bar's.
        ({"kind": "gui_state", "state": "text"}, {"op": "contains", "value": "3"},
         ("Gold: 3", "Gold: 4"), None),
        ({"kind": "gui_state", "state": "text"}, {"op": "equals", "value": "1 / 3"},
         ("0 / 3", "1 / 3"), None),
        ({"kind": "gui_state", "state": "text"}, {"op": "contains", "value": "/ 3"},
         ("0 / 3", "1 / 3"), None),
    ],
    ids=["as-observed", "as-listed", "a-later-state", "a-separator", "one-number", "equals",
         "text-beside-the-digits"],
)  # fmt: skip
def test_a_contains_on_a_numbers_digits_is_found_where_the_readout_held_more_than_one(
    observe, expect, texts, found
):
    """Bugs caught: the reading missed when the check is written as the reader's own
    observation (part 2's declaration unread here); a thousands separator counted as two
    numbers, so every large count is flagged; an exact check or a one-number readout flagged,
    so the ruler learns to skip the note."""
    from squadops.remote_execution.place_map import DigitsInAReadout, digits_in_a_readout

    declaration = _with_named({**observe, "path": TALLY_COUNT, "context": "client"}, expect)

    assert digits_in_a_readout(declaration, _texts_by_state(*texts)) == (
        [] if found is None else [DigitsInAReadout("door-open", *found)]
    )


def test_a_value_the_map_holds_no_text_for_is_never_read_as_a_readout():
    """Bug caught: a ``contains`` on an attribute or on a value the change adds read against a
    text the map never held."""
    from squadops.remote_execution.place_map import digits_in_a_readout

    on_an_attribute = _with_named(
        {"kind": "attribute", "path": "Workspace.Door", "name": "Gauge", "context": "server"},
        {"op": "contains", "value": "3"},
    )
    on_an_added_label = _reads_text(f"{TALLY}.Best", {"op": "contains", "value": "3"})

    assert digits_in_a_readout(on_an_attribute, _TALLY_MAP) == []
    assert digits_in_a_readout(on_an_added_label, _TALLY_MAP) == []
