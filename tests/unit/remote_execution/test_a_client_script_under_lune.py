"""A product's client script, tested headless under Lune (SIP-0118 R5.16; #3334; the 2.10
plan's item 5, its third part).

The script is an invented game's HUD (``tests/luau/fixtures/kettle``): it builds its GUI under the
local player, shows an attribute, answers a key and a button, fires remotes, and plays a tween
and a countdown. Each test runs the file's own text against a described place and drives it as a
player and the server would. No play reaches most of this: a key the game already used, a click
during a cooldown, a label a second into a countdown.

What bugs would these catch? In a client script: a key handled though the game had used it; a
button answering while its panel is hidden or during its cooldown; a label that isn't updated
when its value changes; a countdown off by one; a script that waits forever for something the
place doesn't hold. In the stand-in: a signal that never fires, a frame clock that drifts, a
click delivered to a hidden button.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.unit.remote_execution.lune_client import ClientScriptCrashed, run_client_script

pytestmark = [pytest.mark.domain_capabilities]

_KETTLE = Path(__file__).resolve().parents[2] / "luau" / "fixtures" / "kettle"
_HUD = "Players.ann.PlayerGui.KettleHud"
_SCRIPT = "StarterPlayer.StarterPlayerScripts.KettleHud"
_REMOTES = ("ToggleBrew", "Pour", "TopUp")


def _place(*, remotes: tuple[str, ...] = _REMOTES, heat: int | None = None) -> list[dict]:
    player: dict = {
        "class": "Player",
        "name": "ann",
        "children": [{"class": "PlayerGui", "name": "PlayerGui"}],
    }
    if heat is not None:
        player["attributes"] = {"KettleHeat": heat}
    return [
        {"class": "Players", "children": [player]},
        {
            "class": "ReplicatedStorage",
            "children": [
                {
                    "class": "Folder",
                    "name": "Shared",
                    "children": [
                        {
                            "class": "ModuleScript",
                            "name": "HeatRules",
                            "source_file": "src/Shared/HeatRules.luau",
                        }
                    ],
                },
                {
                    "class": "Folder",
                    "name": "Remotes",
                    "children": [{"class": "RemoteEvent", "name": name} for name in remotes],
                },
            ],
        },
        {
            "class": "StarterPlayer",
            "children": [
                {
                    "class": "StarterPlayerScripts",
                    "name": "StarterPlayerScripts",
                    "children": [
                        {
                            "class": "LocalScript",
                            "name": "KettleHud",
                            "source_file": "src/Client/KettleHud.client.luau",
                        }
                    ],
                }
            ],
        },
    ]


def _read(path: str, prop: str) -> dict:
    return {"do": "read", "path": f"{_HUD}.{path}" if path else _HUD, "property": prop}


def _click(path: str) -> dict:
    return {"do": "click", "path": f"{_HUD}.{path}"}


def _step(seconds: float) -> dict:
    return {"do": "step", "seconds": seconds}


def _run(lune: str, tmp_path: Path, steps: list[dict], *, root: Path = _KETTLE, **place) -> dict:
    return run_client_script(
        lune, tmp_path, root=root, place=_place(**place), run=_SCRIPT, steps=steps
    )


def _fired(report: dict) -> list[tuple[str, list]]:
    return [(call["remote"].rsplit(".", 1)[-1], call["args"]) for call in report["fired"]]


def test_the_hud_is_built_under_the_local_player_and_follows_the_players_attribute(
    lune: str, tmp_path: Path
):
    """Bug caught: a label written once at start and never again, or a HUD parented somewhere
    the player can't see it."""
    report = _run(
        lune,
        tmp_path,
        [
            _read("SteamLabel", "Text"),
            {"do": "set_attribute", "path": "Players.ann", "name": "KettleHeat", "value": 30},
            _read("SteamLabel", "Text"),
            {"do": "set_attribute", "path": "Players.ann", "name": "KettleHeat", "value": 85},
            _read("SteamLabel", "Text"),
            _read("BrewPanel", "Visible"),
            _read("", "ResetOnSpawn"),
        ],
        heat=12,
    )

    assert report["readings"] == [
        "Steam: 12 (cold)",
        "Steam: 30 (warm)",
        "Steam: 85 (boiling)",
        False,
        False,
    ]
    assert (report["errors"], report["waiting"], report["fired"]) == ([], [], [])


@pytest.mark.parametrize(
    ("keys", "visible", "fired"),
    [
        ([("B", False)], True, [("ToggleBrew", [True])]),
        ([("B", False), ("B", False)], False, [("ToggleBrew", [True]), ("ToggleBrew", [False])]),
        ([("B", True)], False, []),
        ([("N", False)], False, []),
    ],
    ids=["opens", "closes-again", "a-key-the-game-used", "another-key"],
)
def test_the_brew_key_opens_the_panel_and_tells_the_server_unless_the_game_used_the_key(
    lune: str, tmp_path: Path, keys, visible, fired
):
    """Bug caught: the panel opening while the player types in chat (``processed`` ignored), or
    opening on any key. A play can't press a key "as chat would"."""
    steps = [{"do": "press", "key": key, "processed": processed} for key, processed in keys]

    report = _run(lune, tmp_path, [*steps, _read("BrewPanel", "Visible")])

    assert report["readings"] == [visible]
    assert _fired(report) == fired
    assert report["errors"] == []


def test_a_pour_is_sent_once_a_second_and_never_from_a_hidden_panel(lune: str, tmp_path: Path):
    """Bug caught: a cooldown that never ends or never starts, and a button that answers while
    its panel is hidden (the click is refused by the stand-in, as the engine delivers none)."""
    button = "BrewPanel.PourButton"

    report = _run(
        lune,
        tmp_path,
        [
            _click(button),
            {"do": "press", "key": "B"},
            _click(button),
            _click(button),
            _step(0.5),
            _click(button),
            _step(0.5),
            _click(button),
        ],
    )

    assert _fired(report) == [("ToggleBrew", [True]), ("Pour", []), ("Pour", [])]
    assert report["not_delivered"] == [f"{_HUD}.{button}: BrewPanel is not visible"]
    assert report["errors"] == []


def test_a_top_up_fills_the_bar_then_counts_the_cooling_down(lune: str, tmp_path: Path):
    """Bug caught: a countdown off by one, a notice left showing, a bar never emptied, or the
    countdown starting before the fill ends. Each reading is at a moment a play couldn't pick."""
    bar, notice = _read("BoilBar", "Size"), _read("CoolingLabel", "Text")
    shown = _read("CoolingLabel", "Visible")

    report = _run(
        lune,
        tmp_path,
        [
            {"do": "fire_client", "path": "ReplicatedStorage.Remotes.TopUp", "args": [2]},
            _step(0.25),
            bar,
            shown,
            _step(0.25),
            bar,
            shown,
            notice,
            _step(1),
            notice,
            _step(0.5),
            shown,
            _step(0.5),
            shown,
            bar,
        ],
    )

    assert report["readings"] == [
        "0.5, 0, 0, 12",
        False,
        "1, 0, 0, 12",
        True,
        "Cooling in 2 s",
        "Cooling in 1 s",
        True,
        False,
        "0, 0, 0, 12",
    ]
    assert (report["errors"], report["waiting"]) == ([], [])
    assert report["seconds"] == pytest.approx(2.5)


def test_a_script_waiting_for_something_the_place_lacks_is_named_and_builds_nothing(
    lune: str, tmp_path: Path
):
    """Bug caught: the classic client failure, an endless ``WaitForChild``, reading as a pass
    because nothing raised. The report names the wait, and the HUD was never built."""
    report = _run(
        lune,
        tmp_path,
        [_step(5), {"do": "exists", "path": _HUD}],
        remotes=("ToggleBrew", "TopUp"),
    )

    assert report["waiting"] == ['ReplicatedStorage.Remotes:WaitForChild("Pour")']
    assert report["readings"] == [False]
    assert report["errors"] == []


def _edited(tmp_path: Path, old: str, new: str) -> Path:
    """The fixture game with one line of its HUD script changed."""
    root = tmp_path / "kettle"
    shutil.copytree(_KETTLE, root)
    script = root / "src" / "Client" / "KettleHud.client.luau"
    text = script.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    script.write_text(text.replace(old, new), encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        (
            "hud.ResetOnSpawn = false",
            "hud.ResetOnSpwan = false",
            "ResetOnSpwan is not a valid member",
        ),
        (
            'pourButton.Text = "Pour"',
            'pourButton.Text = nil .. "Pour"',
            'KettleHud"]:38: attempt to concatenate nil with string',
        ),
        (
            "TweenInfo.new(0.5, Enum.EasingStyle.Linear)",
            "TweenInfo.new(0.5, Enum.EasingStyle.Linear, Enum.EasingDirection.Out, 2)",
            "doesn't model a repeating or reversing tween",
        ),
    ],
    ids=["a-property-its-class-lacks", "an-error-at-a-line", "a-tween-the-stand-in-refuses"],
)
def test_a_script_that_raises_is_reported_with_what_it_said(
    lune: str, tmp_path: Path, old: str, new: str, says: str
):
    """Bug caught: a script's error swallowed by the thread it ran in, so a broken script reads
    as one that did nothing. Lune's own class data refuses a property the class doesn't have,
    and the stand-in says what it doesn't model rather than doing something else."""
    report = _run(
        lune,
        tmp_path / "run",
        [{"do": "fire_client", "path": "ReplicatedStorage.Remotes.TopUp", "args": [1]}, _step(1)],
        root=_edited(tmp_path, old, new),
    )

    assert len(report["errors"]) == 1
    assert says in report["errors"][0]


def test_a_step_the_place_cant_take_fails_the_run_rather_than_reading_nothing(
    lune: str, tmp_path: Path
):
    """Bug caught: a test that reads a path the script never made getting a quiet nil, which an
    assertion on "not visible" would pass on."""
    with pytest.raises(ClientScriptCrashed, match="the place holds no .*NoSuchLabel"):
        _run(lune, tmp_path, [_read("NoSuchLabel", "Text")])


# --- the stand-in's own rules ------------------------------------------------------------------

_RULES = """\
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local RunService = game:GetService("RunService")
local box = ReplicatedStorage:WaitForChild("Box")
local count = box:WaitForChild("Count")

-- Sleepers wake in the order of their time, then of their asking; a cancelled one never does.
task.delay(0.5, print, "delay 0.5")
task.delay(0.25, print, "delay 0.25")
task.delay(0.03, print, "delay 0.03")
task.delay(0.02, print, "delay 0.02, in the same frame")
local never = task.delay(0.25, print, "cancelled")
task.cancel(never)
task.spawn(function()
	local waited = task.wait(0.25)
	print("waited", math.floor(waited * 1000 + 0.5))
end)
task.defer(print, "deferred")
print("top level done before the deferred one")

-- A handler connected once hears one firing; a disconnected one hears none.
count.Changed:Once(function(value)
	print("once", value)
end)
local every = count.Changed:Connect(function(value)
	print("every", value)
	if value == 3 then
		print("three seen")
	end
end)
box:GetAttributeChangedSignal("Lid"):Connect(function()
	print("lid", box:GetAttribute("Lid"))
end)
-- A handler disconnected by an earlier one, while their signal fires, isn't called.
local second
box:GetAttributeChangedSignal("Latch"):Connect(function()
	print("latch first")
	second:Disconnect()
end)
second = box:GetAttributeChangedSignal("Latch"):Connect(function()
	print("latch second")
end)
box.AttributeChanged:Connect(function(name)
	print("attribute", name)
end)
box.ChildAdded:Connect(function(child)
	print("added", child.Name)
end)
box.ChildRemoved:Connect(function(child)
	print("removed", child.Name)
end)

local frames = 0
local beat = RunService.Heartbeat:Connect(function()
	frames += 1
end)
task.spawn(function()
	task.wait(1)
	beat:Disconnect()
	every:Disconnect()
	print("frames in a second", frames)
	local late = box:WaitForChild("Late", 0.5)
	print("late", late)
	local found = box:WaitForChild("Spoon")
	print("found", found.Name)
end)
"""


def test_the_stand_in_keeps_its_stated_rules(lune: str, tmp_path: Path):
    """The rules the adapter's ``client/standin.luau`` states in its header, each read from one
    script's trace. Bug caught: sleepers woken out of order, a cancelled thread run, a
    disconnected handler called (one disconnected while its signal fires too), a change fired
    per set rather than per flush (the stated
    difference from the engine), a frame clock that isn't 60 a second, a ``WaitForChild``
    timeout that never returns."""
    root = tmp_path / "game"
    root.mkdir()
    (root / "rules.luau").write_text(_RULES, encoding="utf-8")
    box = "ReplicatedStorage.Box"
    place = [
        {
            "class": "ReplicatedStorage",
            "children": [
                {
                    "class": "Folder",
                    "name": "Box",
                    "children": [
                        {"class": "IntValue", "name": "Count"},
                        {"class": "LocalScript", "name": "Rules", "source_file": "rules.luau"},
                    ],
                }
            ],
        },
        {"class": "Players", "children": [{"class": "Player", "name": "ann"}]},
    ]

    report = run_client_script(
        lune,
        tmp_path / "run",
        root=root,
        place=place,
        run=f"{box}.Rules",
        steps=[
            {"do": "set", "path": f"{box}.Count", "property": "Value", "value": 2},
            {"do": "set", "path": f"{box}.Count", "property": "Value", "value": 3},
            {"do": "set_attribute", "path": box, "name": "Lid", "value": "on"},
            {"do": "set_attribute", "path": box, "name": "Latch", "value": True},
            {"do": "step", "seconds": 0.5},
            {"do": "step", "seconds": 0.5},
            {"do": "set", "path": f"{box}.Count", "property": "Value", "value": 4},
            {"do": "step", "seconds": 0.5},
            {"do": "step", "seconds": 2},
        ],
    )

    assert report["errors"] == []
    assert report["printed"] == [
        "top level done before the deferred one",
        "deferred",
        "once 2",
        "every 2",
        "every 3",
        "three seen",
        "lid on",
        "attribute Lid",
        "latch first",
        "attribute Latch",
        "delay 0.02, in the same frame",
        "delay 0.03",
        "delay 0.25",
        "waited 250",
        "delay 0.5",
        "frames in a second 60",
        "late nil",
    ]
    # The last wait has no timeout and the place never gains a Spoon: it is named, not hidden.
    assert report["waiting"] == [f'{box}:WaitForChild("Spoon")']
    assert report["seconds"] == pytest.approx(3.5)
