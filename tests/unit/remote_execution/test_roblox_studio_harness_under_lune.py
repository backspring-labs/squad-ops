"""The harness's observe program, run under Lune against a stand-in datamodel (SIP-0118 R5.11;
#3334).

Each test enters where the worker does: ``harness.program("observe").code(job)`` is the text sent
to Studio, and that text, unchanged, is what Lune runs. The world it reads is a described tree
(``tests/luau/standins/datamodel.luau``), which models what the engine does that a reading
depends on: a child is found by name, a property is not.

What bugs would these catch? #3298's: a path through ``@player.Character`` walked as a child, so
every ``move_to`` waits on a path that is never there. And the ones beside it: a missing instance
read as an error, a path's first part taken for a service it isn't, a hidden ancestor read as
shown, and ``@player`` naming one of several players.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from adapters.remote_execution.game_dev_roblox_studio import harness

pytestmark = [pytest.mark.domain_orchestration]

_REPO = Path(__file__).resolve().parents[3]
_DRIVER = _REPO / "tests" / "luau" / "run_harness_program.luau"


@pytest.fixture(scope="module")
def lune() -> str:
    """Lune's path. CI installs it (``scripts/dev/install_lune.py``), so its absence there fails;
    a box without it skips, naming the install."""
    found = shutil.which("lune")
    if found:
        return found
    if os.environ.get("CI"):
        pytest.fail("Lune isn't installed in CI: run scripts/dev/install_lune.py before the suite")
    pytest.skip("Lune isn't installed: python scripts/dev/install_lune.py")


def _character(*children: dict) -> dict:
    return {"class": "Model", "name": "Ada", "children": list(children)}


_ROOT_PART = {"class": "Part", "name": "HumanoidRootPart", "properties": {"Transparency": 1}}
_HUD = {
    "class": "ScreenGui",
    "name": "HUD",
    "properties": {"Enabled": True},
    "children": [
        {
            "class": "Frame",
            "name": "Panel",
            "properties": {"Visible": True},
            "children": [
                {
                    "class": "TextLabel",
                    "name": "Title",
                    "properties": {"Visible": True, "Text": "Lobby"},
                }
            ],
        }
    ],
}


def _world(context: str = "client", *, players: tuple[dict, ...] | None = None, hud=None) -> dict:
    """A session with one player whose character stands in the workspace."""
    ada = {
        "class": "Player",
        "name": "Ada",
        "refs": {"Character": "Workspace.Ada"},
        "children": [{"class": "PlayerGui", "name": "PlayerGui", "children": [hud or _HUD]}],
    }
    return {
        "context": context,
        "local_player": "Ada",
        "services": [
            {"class": "Players", "name": "Players", "children": list(players or (ada,))},
            {
                "class": "Workspace",
                "name": "Workspace",
                "children": [
                    _character(_ROOT_PART),
                    {
                        "class": "Folder",
                        "name": "Props",
                        "attributes": {"Charge": 40},
                        "children": [{"class": "Folder", "name": "Character"}],
                    },
                ],
            },
        ],
    }


def _observe(lune: str, tmp_path: Path, job: dict, world: dict, *, text: str | None = None) -> dict:
    """The answer the program gives for ``job`` in ``world``. ``text`` replaces the program's
    file text, for a test that runs a changed program."""
    program = harness.program("observe")
    if text is not None:
        program = harness.Program(program.name, text, program.digest)
    (tmp_path / "program.luau").write_text(program.code(job), encoding="utf-8")
    (tmp_path / "world.json").write_text(json.dumps(world), encoding="utf-8")
    ran = subprocess.run(
        [lune, "run", str(_DRIVER), str(tmp_path / "program.luau"), str(tmp_path / "world.json")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def _job(path: str, context: str = "client", **what) -> dict:
    return {"kind": "property", "context": context, "path": path, "name": "Transparency", **what}


_CHARACTER_PATH = "@player.Character.HumanoidRootPart"


@pytest.mark.parametrize("context", ["client", "server"])
def test_a_path_through_the_players_character_reads_the_part_it_names(lune, tmp_path, context):
    """#3298: ``move_to`` waits on exactly this path, in both datamodels."""
    answer = _observe(lune, tmp_path, _job(_CHARACTER_PATH, context), _world(context))

    assert answer == {"value": 1}


def test_the_character_walked_as_a_child_reads_absent_which_is_3298s_defect(lune, tmp_path):
    """The defect put back: the branch that reads ``Character`` as the player's property is taken
    out of the program's text, and the same read on the same world answers absent. So the test
    above fails on a reintroduction, and the stand-in holds the fact it depends on: a player's
    character isn't one of its children."""
    text = harness.program("observe").text
    as_built = 'if parts[i] == "Character" and node:IsA("Player") then'
    assert text.count(as_built) == 1
    defective = text.replace(as_built, "if false then")

    answer = _observe(lune, tmp_path, _job(_CHARACTER_PATH), _world(), text=defective)

    assert answer == {"absent": True}


@pytest.mark.parametrize(
    ("job", "world", "answer"),
    [
        (_job("Workspace.Ada.Missing"), _world(), {"absent": True}),
        (
            _job("@player.Character.HumanoidRootPart"),
            _world(
                players=({"class": "Player", "name": "Ada", "unset": ["Character"]},),
            ),
            {"absent": True},
        ),
        (
            _job("Lobby.Portal"),
            _world(),
            {"unreadable": "a path starts at a service or @player, and Lobby is neither"},
        ),
        (
            _job("@player.Character", "server"),
            _world(
                "server",
                players=(
                    {"class": "Player", "name": "Ada", "refs": {"Character": "Workspace.Ada"}},
                    {"class": "Player", "name": "Bo", "unset": ["Character"]},
                ),
            ),
            {"unreadable": "2 players are in the session, and @player names one"},
        ),
        (
            _job("Workspace.Props.Character", name="Name"),
            _world(),
            {"value": "Character"},
        ),
        (
            _job("Workspace.Ada.HumanoidRootPart", name="Charge"),
            _world(),
            {"unsupported": "Part has no property Charge"},
        ),
        (
            _job("@player", name="Character"),
            _world(),
            {"value": "Workspace.Ada"},
        ),
        (
            _job("@player.PlayerGui", name="HUD"),
            _world(),
            {"value": "@player.PlayerGui.HUD"},
        ),
        (
            {"kind": "attribute", "context": "client", "path": "Workspace.Props", "name": "Charge"},
            _world(),
            {"value": 40},
        ),
        (
            _job("Workspace.Ada", "server"),
            _world("client"),
            {"wrong_context": "declared for the server, and it ran on the client"},
        ),
    ],
    ids=[
        "a child that isn't there",
        "a character not yet spawned",
        "a path that starts at no service",
        "@player with two players in the session",
        "a child named Character under something that isn't a player",
        "a property the class doesn't have",
        "a property that holds an instance",
        "an instance under the player, named from @player",
        "an attribute",
        "a job sent to the other datamodel",
    ],
)
def test_what_a_path_resolves_to_is_what_the_answer_says(lune, tmp_path, job, world, answer):
    assert _observe(lune, tmp_path, job, world) == answer


def _gui(path: str, state: str) -> dict:
    return {"kind": "gui_state", "context": "client", "path": path, "state": state}


def _hud(*, enabled: bool = True, panel_visible: bool = True) -> dict:
    hud = json.loads(json.dumps(_HUD))
    hud["properties"]["Enabled"] = enabled
    hud["children"][0]["properties"]["Visible"] = panel_visible
    return hud


_TITLE = "@player.PlayerGui.HUD.Panel.Title"


@pytest.mark.parametrize(
    ("job", "hud", "answer"),
    [
        (_gui(_TITLE, "visible"), _hud(), {"value": True}),
        (_gui(_TITLE, "visible"), _hud(panel_visible=False), {"value": False}),
        (_gui(_TITLE, "visible"), _hud(enabled=False), {"value": False}),
        (_gui("@player.PlayerGui.HUD", "visible"), _hud(enabled=False), {"value": False}),
        (_gui(_TITLE, "text"), _hud(), {"value": "Lobby"}),
        (
            _gui("@player.PlayerGui.HUD", "text"),
            _hud(),
            {"unsupported": "@player.PlayerGui.HUD is a ScreenGui, a screen, which has no text"},
        ),
        (
            _gui("@player.PlayerGui", "visible"),
            _hud(),
            {"unsupported": "@player.PlayerGui is a PlayerGui, not a GUI object or a screen"},
        ),
    ],
    ids=[
        "shown",
        "its own Visible true, an ancestor's false",
        "its screen disabled",
        "a disabled screen itself",
        "a label's text",
        "a screen has no text",
        "not a GUI object",
    ],
)
def test_a_gui_objects_state_is_read_through_its_ancestors(lune, tmp_path, job, hud, answer):
    """Bug caught: a label read as shown because its own ``Visible`` is true, under a hidden
    panel or a disabled screen (the hand play of #3298, whose click was refused for it)."""
    assert _observe(lune, tmp_path, job, _world(hud=hud)) == answer
