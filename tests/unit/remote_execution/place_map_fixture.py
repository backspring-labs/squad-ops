"""A map of the door fixture's place (SIP-0117 R5.39, #3332), as the reader would write it.

Two states: the start of a play, and ``crate_open``, reached by pulling the deck's lever. The
door's panel isn't built yet: a proposal that clicks its button adds it. ``Workspace.Door``
carries a ``Gauge`` attribute the game sets as a number.

``tally_map`` is the same place with a tally panel, for a reader that says which observation
reads a label's text (#3480).
"""

from __future__ import annotations

import copy

_START_INSTANCES = [
    {"path": "Players.LocalPlayer.Character.Humanoid", "class": "Humanoid", "context": "client"},
    {"path": "Workspace.Door", "class": "Part", "context": "server"},
    {
        "path": "PlayerGui.Deck.Lever",
        "class": "TextButton",
        "context": "client",
        "visible": True,
        "actionable": True,
    },
    {
        "path": "PlayerGui.Deck.Crate.Bench",
        "class": "TextButton",
        "context": "client",
        "visible": False,
        "actionable": False,
    },
]
_VALUES = [
    {
        "kind": "property",
        "path": "Players.LocalPlayer.Character.Humanoid",
        "name": "Health",
        "type": "number",
        "context": "client",
    },
    {
        "kind": "property",
        "path": "Workspace.Door",
        "name": "CanCollide",
        "type": "boolean",
        "context": "server",
    },
    {
        "kind": "attribute",
        "path": "Workspace.Door",
        "name": "Gauge",
        "type": "number",
        "context": "server",
    },
]

DOOR_MAP = {
    "schema": "squadops.place_map/1",
    "reader": "fixture/1",
    "baseline_tree": "f" * 64,
    "provenance": {"place": "a" * 12, "tool": "b" * 12},
    "enumerates": ["attribute"],
    "controls": ["click_gui"],
    "reads_as": [],
    "states": [
        {
            "id": "start",
            "reading": None,
            "route": [],
            "instances": _START_INSTANCES,
            "values": _VALUES,
        },
        {
            "id": "crate_open",
            "reading": {
                "observe": {
                    "kind": "gui_state",
                    "path": "PlayerGui.Deck.Crate",
                    "state": "visible",
                    "context": "client",
                },
                "expect": {"op": "equals", "value": True},
            },
            "route": [{"action": "click_gui", "path": "PlayerGui.Deck.Lever"}],
            "instances": [
                *_START_INSTANCES[:2],
                {**_START_INSTANCES[2], "visible": False, "actionable": False},
                {**_START_INSTANCES[3], "visible": True, "actionable": True},
            ],
            "values": _VALUES,
        },
    ],
}


def door_map(**changes) -> dict:
    """``DOOR_MAP``, a copy, with top-level ``changes``."""
    document = copy.deepcopy(DOOR_MAP)
    document.update(changes)
    return document


#: What a reader declares when its ``gui_state`` ``text`` reads what its map lists as the
#: ``property`` ``Text`` (#3480, SIP-0117 R5.61), as the Studio reader does.
TEXT_READS_AS = [
    {"observe": {"kind": "gui_state", "state": "text"}, "value": {"kind": "property", "name": "Text"}}
]  # fmt: skip
#: The deck's tally: a panel, which has no text, holding a count beside it and a total in a row.
TALLY = "PlayerGui.Deck.Tally"
TALLY_COUNT, TALLY_TOTAL = f"{TALLY}.Count", f"{TALLY}.Row.Total"


def tally_map(reads_as=None, *, labels=(TALLY_COUNT, TALLY_TOTAL), **changes) -> dict:
    """The door place with its tally panel in every state, read by a reader that declares
    ``reads_as`` (``TEXT_READS_AS`` when none is given). Each of ``labels`` is a text label
    under the panel, listed with its ``Text``."""
    document = door_map(reads_as=TEXT_READS_AS if reads_as is None else reads_as, **changes)
    panel = [
        {"path": TALLY, "class": "Frame", "context": "client", "visible": True},
        {"path": f"{TALLY}.Row", "class": "Frame", "context": "client", "visible": True},
        *(
            {"path": path, "class": "TextLabel", "context": "client", "visible": True}
            for path in labels
        ),
    ]
    texts = [
        {"kind": "property", "path": path, "name": "Text", "type": "text", "context": "client",
         "text": "0 / 3"}
        for path in labels
    ]  # fmt: skip
    for state in document["states"]:
        # Each state its own copies: a test that edits one state's text leaves the other's.
        state["instances"] = [*state["instances"], *copy.deepcopy(panel)]
        state["values"] = [*state["values"], *copy.deepcopy(texts)]
    return document
