"""A map of the door fixture's place (SIP-0117 R5.39, #3332), as the reader would write it.

Two states: the start of a play, and ``menu_open``, reached by clicking the menu button. The
door's panel isn't built yet: a proposal that clicks its button adds it. ``Workspace.Door``
carries a ``Floor`` attribute the game sets as a number.
"""

from __future__ import annotations

import copy

_START_INSTANCES = [
    {"path": "Players.LocalPlayer.Character.Humanoid", "class": "Humanoid", "context": "client"},
    {"path": "Workspace.Door", "class": "Part", "context": "server"},
    {
        "path": "PlayerGui.Hud.MenuButton",
        "class": "TextButton",
        "context": "client",
        "visible": True,
        "actionable": True,
    },
    {
        "path": "PlayerGui.Hud.Menu.Close",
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
        "name": "Floor",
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
    "states": [
        {
            "id": "start",
            "reading": None,
            "route": [],
            "instances": _START_INSTANCES,
            "values": _VALUES,
        },
        {
            "id": "menu_open",
            "reading": {
                "observe": {
                    "kind": "gui_state",
                    "path": "PlayerGui.Hud.Menu",
                    "state": "visible",
                    "context": "client",
                },
                "expect": {"op": "equals", "value": True},
            },
            "route": [{"action": "click_gui", "path": "PlayerGui.Hud.MenuButton"}],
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
