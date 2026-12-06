"""A product's client specs, run by the framework's own runner (SIP-0118 R5.17, R5.18; #3334).

Every test enters at ``run_client_specs``, the function a caller runs specs through, with the
Studio provider's runner and spec files written here against an invented game's tree
(``tests/luau/fixtures/kettle``), and reads the output with the findings reader that reads a
product's own Luau runner.

What bugs would these catch? A check's failure reported as a pass, or as the wrong kind (a
script that didn't load counted as the test's own failure, which a baseline run would then credit
as "fails before the change"). A test that sees what an earlier test left in the place. A spec
read on another tree than the one it was given. A summary that doesn't add up, which the reader
refuses. A runner that died or hung and was read as a clean run.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from adapters.remote_execution.game_dev_roblox_studio import client_specs
from squadops.cycles import luau_client_spec
from squadops.cycles.luau_client_spec import (
    ClientSpec,
    ClientSpecRunner,
    ScriptPlacement,
    run_client_specs,
)
from squadops.cycles.luau_compile_check import LuneFailed, LuneUnavailable
from squadops.sandbox import findings

pytestmark = [pytest.mark.domain_capabilities]

_KETTLE = Path(__file__).resolve().parents[2] / "luau" / "fixtures" / "kettle"
_RUNNER = ClientSpecRunner(client_specs.RUNNER_PROGRAM, client_specs.NAMED_BY)
_PLACEMENTS = (
    ScriptPlacement("ReplicatedStorage.Shared.HeatRules", "ModuleScript", "src/Shared/HeatRules.luau"),
    ScriptPlacement(
        "StarterPlayer.StarterPlayerScripts.KettleHud",
        "LocalScript",
        "src/Client/KettleHud.client.luau",
    ),
)  # fmt: skip
_SPEC = "hud.client.spec.luau"

#: What every spec here starts with: the place's own things, and the remotes the game's place
#: holds and its tree doesn't.
_TOP = """
local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local player = Players.LocalPlayer
local script_ = game:GetService("StarterPlayer").StarterPlayerScripts.KettleHud

local remotes = Instance.new("Folder")
remotes.Name = "Remotes"
for _, name in { "ToggleBrew", "Pour", "TopUp" } do
	local remote = Instance.new("RemoteEvent")
	remote.Name = name
	remote.Parent = remotes
end
remotes.Parent = ReplicatedStorage

local function hud()
	return player.PlayerGui.KettleHud
end
"""


async def _run(tmp_path: Path, body: str, *, tree: Path = _KETTLE, top: str = _TOP, **kwargs):
    spec = tmp_path / _SPEC
    spec.write_text(top + body, encoding="utf-8")
    return await run_client_specs(_RUNNER, tree, _PLACEMENTS, [ClientSpec(_SPEC, spec)], **kwargs)


def _read(run) -> findings.FindingsReading:
    return findings.read(findings.LUAU, run.stdout, run.stderr, run.exit_code)


async def test_a_spec_drives_the_script_as_a_player_and_the_server_would(lune, tmp_path):
    run = await _run(
        tmp_path,
        """
test("the label follows the player's heat", function()
	player:SetAttribute("KettleHeat", 20)
	client.start(script_)
	check.equal(hud().SteamLabel.Text, "Steam: 20 (cold)", "at the start")
	player:SetAttribute("KettleHeat", 85)
	client.step(1 / 60)
	check.equal(hud().SteamLabel.Text, "Steam: 85 (boiling)", "after the change")
end)

test("B opens the panel and tells the server, unless the game used the key", function()
	client.start(script_)
	client.press("B", true)
	check.falsy(hud().BrewPanel.Visible, "a key the game used")
	client.press("B")
	check.truthy(hud().BrewPanel.Visible, "the panel")
	check.deepEqual(
		client.fired(),
		{ { remote = "ReplicatedStorage.Remotes.ToggleBrew", args = { true } } },
		"sent"
	)
end)

test("a pour is one a second, and none while the panel is shut", function()
	client.start(script_)
	client.click(hud().BrewPanel.PourButton)
	check.equal(#client.fired(), 0, "panel shut")
	check.equal(#client.not_delivered(), 1, "the click reached nothing")
	client.press("B")
	client.click(hud().BrewPanel.PourButton)
	client.click(hud().BrewPanel.PourButton)
	check.equal(#client.fired(), 2, "the toggle and one pour")
	client.step(1)
	client.click(hud().BrewPanel.PourButton)
	check.equal(#client.fired(), 3, "a second pour after the cooldown")
end)

test("the server's top-up fills the bar, then counts the cooling down", function()
	client.start(script_)
	client.fire_client(remotes.TopUp, 2)
	client.step(0.25)
	check.equal(hud().BoilBar.Size.X.Scale, 0.5, "half way")
	client.step(0.25)
	check.equal(hud().CoolingLabel.Text, "Cooling in 2 s", "first second")
	client.step(1)
	check.equal(hud().CoolingLabel.Text, "Cooling in 1 s", "second second")
	client.step(1)
	check.falsy(hud().CoolingLabel.Visible, "after the countdown")
	check.equal(#client.waiting(), 0, "nothing left waiting")
end)
""",
    )

    reading = _read(run)
    assert reading.reason is None
    assert reading.counts == {}
    assert (reading.collected, reading.passed) == (4, 4)
    assert run.exit_code == 0
    assert run.stdout.splitlines()[0] == f"PASS {_SPEC} > the label follows the player's heat"
    client = Path(client_specs.__file__).with_name("client")
    assert run.equipment == {
        "client_spec_runner": hashlib.sha256(
            (client / "spec_runner.luau").read_bytes()
        ).hexdigest()[:16],
        "client_standin": hashlib.sha256((client / "standin.luau").read_bytes()).hexdigest()[:16],
    }


@pytest.mark.parametrize(
    ("body", "key", "kind", "says"),
    [
        pytest.param(
            'client.start(script_)\ncheck.equal(hud().SteamLabel.Text, "Steam: 1 (cold)", "label")',
            "FAILED",
            "assertion",
            'label: expected "Steam: 1 (cold)", got "Steam: 0 (cold)"',
            id="a check that fails",
        ),
        pytest.param(
            'error("no kettle")',
            "FAILED",
            "error",
            f'[string "{_SPEC}"]:21: no kettle',
            id="the test raises",
        ),
        pytest.param(
            "client.start(script_)\ntask.wait(1)",
            "FAILED",
            "error",
            "the test waited: step time with client.step, a test can't wait",
            id="the test waits",
        ),
        pytest.param(
            "remotes.Pour:Destroy()\nclient.start(script_)\n"
            'local bad = Instance.new("LocalScript")\nbad.Name = "Bad"\n'
            'bad.Source = "local t = nil\\nprint(t.heat)"\nbad.Parent = player.PlayerScripts\n'
            "client.start(bad)",
            "FAILED",
            "error",
            'a client script raised: [string "Players.Player1.PlayerScripts.Bad"]:2: '
            "attempt to index nil with 'heat'",
            id="a started script raises and the test doesn't read it",
        ),
        pytest.param(
            'local bad = Instance.new("LocalScript")\nbad.Name = "Bad"\n'
            'bad.Source = "local = 3"\nbad.Parent = player.PlayerScripts\nclient.start(bad)',
            "ERROR",
            "setup",
            "Players.Player1.PlayerScripts.Bad didn't load: syntax error: "
            '[string "Players.Player1.PlayerScripts.Bad"]:1: Expected identifier when parsing '
            "variable name, got '='",
            id="a script that doesn't compile",
        ),
        pytest.param(
            'local bad = Instance.new("ModuleScript")\nbad.Name = "Rules"\n'
            "bad.Source = \"error('rules broke')\"\nbad.Parent = ReplicatedStorage\nrequire(bad)",
            "ERROR",
            "setup",
            'require(ReplicatedStorage.Rules) failed: [string "ReplicatedStorage.Rules"]:1: '
            "rules broke",
            id="a module that fails to load",
        ),
    ],
)
async def test_each_kind_of_failure_reads_as_its_own(lune, tmp_path, body, key, kind, says):
    run = await _run(tmp_path, f'\ntest("the case", function()\n{body}\nend)\n')

    reading = _read(run)
    assert reading.reason is None
    assert reading.counts == {f"{key} {_SPEC} > the case": 1}
    assert reading.classes == {f"{key} {_SPEC} > the case": kind}
    assert run.stdout.splitlines()[0] == f"FAIL {_SPEC} > the case [{kind}] {says}"
    assert run.exit_code == 1


async def test_a_before_hook_that_raises_is_setup_and_the_test_never_runs(lune, tmp_path):
    run = await _run(
        tmp_path,
        """
beforeEach(function()
	error("the hook broke")
end)
test("the case", function()
	check.equal(1, 2, "never reached")
end)
""",
    )

    assert _read(run).classes == {f"ERROR {_SPEC} > the case": "setup"}
    assert "the hook broke" in run.stdout.splitlines()[0]
    assert "never reached" not in run.stdout


@pytest.mark.parametrize(
    ("top", "body", "says"),
    [
        pytest.param(_TOP, "\nlocal = 3\n", "syntax error:", id="the spec doesn't compile"),
        pytest.param(
            _TOP,
            '\nlocal rules = require(ReplicatedStorage.Shared.Nope)\ntest("t", function() end)\n',
            "Nope is not a valid member of Shared",
            id="the top level raises",
        ),
        pytest.param(_TOP, "\n", "the file declares no test", id="no test"),
        pytest.param(
            _TOP,
            '\ntest("same", function() end)\ntest("same", function() end)\n',
            'two tests are named "same"',
            id="two tests of one name",
        ),
        pytest.param(
            _TOP,
            '\ntest("a > b", function() end)\n',
            "a test's name is one line with no [ and no ' > ' in it",
            id="a name the result lines can't carry",
        ),
        pytest.param(
            _TOP,
            '\ntask.wait(1)\ntest("t", function() end)\n',
            "the file's top level waited",
            id="the top level waits",
        ),
    ],
)
async def test_a_file_that_cant_be_run_is_one_setup_failure_of_the_file(
    lune, tmp_path, top, body, says
):
    run = await _run(tmp_path, body, top=top)

    reading = _read(run)
    assert reading.reason is None
    assert reading.counts == {f"ERROR {_SPEC}": 1}
    assert reading.classes == {f"ERROR {_SPEC}": "setup"}
    assert says in run.stdout.splitlines()[0]
    assert run.stdout.splitlines()[-1] == "Tests: 0 passed, 0 failed, 0 errored, 1 setup, 1 total"


async def test_each_test_has_a_place_of_its_own_and_the_top_level_runs_again_for_it(lune, tmp_path):
    """The first test starts the script, changes the player and adds to the place. The second
    must find none of it: a HUD left over would let a test pass on another test's work."""
    run = await _run(
        tmp_path,
        """
local started = 0

test("the first leaves things behind", function()
	started += 1
	client.start(script_)
	player:SetAttribute("KettleHeat", 99)
	Instance.new("Folder", ReplicatedStorage).Name = "Leftover"
	check.equal(started, 1, "counted")
end)

test("the second sees none of it", function()
	check.equal(started, 0, "the top level's local is this test's")
	check.equal(player.PlayerGui:FindFirstChild("KettleHud"), nil, "no hud until it starts one")
	check.equal(player:GetAttribute("KettleHeat"), nil, "the attribute")
	check.equal(ReplicatedStorage:FindFirstChild("Leftover"), nil, "the folder")
	check.equal(#ReplicatedStorage:GetChildren(), 2, "Shared and this test's Remotes")
	check.equal(#client.fired(), 0, "nothing sent")
end)
""",
    )

    assert _read(run).counts == {}
    assert _read(run).passed == 2


async def test_a_file_whose_tests_change_between_runs_is_not_credited(lune, tmp_path):
    """Each test after the first is found by running the top level again. A file that declares
    another test there the second time has no test of that name to run, and running whatever
    sits in its place would credit a name with another test's result."""
    run = await _run(
        tmp_path,
        """
test("steady", function() end)
test("drawn " .. math.random(1, 1000000000), function() end)
""",
    )

    lines = run.stdout.splitlines()
    assert lines[0] == f"PASS {_SPEC} > steady"
    assert lines[1].startswith(f"FAIL {_SPEC} > drawn ")
    assert lines[1].endswith("[setup] the file declared other tests when it ran again")
    assert lines[2] == "Tests: 1 passed, 0 failed, 0 errored, 1 setup, 2 total"


async def test_a_spec_reads_the_tree_it_is_given(lune, tmp_path):
    """The rule a spec lives by: it fails at a check on the tree before a change and passes on
    the tree after it. Here the change moves the band at which the kettle boils."""
    changed = tmp_path / "changed"
    shutil.copytree(_KETTLE, changed)
    rules = changed / "src" / "Shared" / "HeatRules.luau"
    text = rules.read_text(encoding="utf-8")
    assert text.count("heat >= 80") == 1
    rules.write_text(text.replace("heat >= 80", "heat >= 70"), encoding="utf-8")
    body = """
test("the kettle boils from seventy", function()
	player:SetAttribute("KettleHeat", 75)
	client.start(script_)
	check.equal(hud().SteamLabel.Text, "Steam: 75 (boiling)", "label")
end)
"""

    before = _read(await _run(tmp_path, body))
    after = _read(await _run(tmp_path, body, tree=changed))

    key = f"FAILED {_SPEC} > the kettle boils from seventy"
    assert (before.counts, before.classes) == ({key: 1}, {key: "assertion"})
    assert (after.counts, after.passed) == ({}, 1)


@pytest.mark.parametrize("folder_first", [True, False], ids=["its child first", "the module first"])
async def test_a_module_that_is_its_folder_holds_what_the_folder_held(lune, tmp_path, folder_first):
    """A folder's ``init`` is the folder: the module sits where the folder would, and the
    folder's other scripts are its children, whichever the placements name first."""
    tree = tmp_path / "tree"
    (tree / "src" / "Shared" / "Brew").mkdir(parents=True)
    (tree / "src" / "Shared" / "Brew" / "init.luau").write_text(
        "return { strength = require(script.Leaves).strength * 2 }\n", encoding="utf-8"
    )
    (tree / "src" / "Shared" / "Brew" / "Leaves.luau").write_text(
        "return { strength = 4 }\n", encoding="utf-8"
    )
    module = ScriptPlacement("ReplicatedStorage.Shared.Brew", "ModuleScript", "src/Shared/Brew/init.luau")  # fmt: skip
    child = ScriptPlacement("ReplicatedStorage.Shared.Brew.Leaves", "ModuleScript", "src/Shared/Brew/Leaves.luau")  # fmt: skip
    spec = tmp_path / _SPEC
    spec.write_text(
        """
test("the module reaches its child", function()
	local brew = game:GetService("ReplicatedStorage").Shared.Brew
	check.equal(brew.ClassName, "ModuleScript", "the folder is the module")
	check.equal(require(brew).strength, 8, "strength")
end)
""",
        encoding="utf-8",
    )

    run = await run_client_specs(
        _RUNNER,
        tree,
        [child, module] if folder_first else [module, child],
        [ClientSpec(_SPEC, spec)],
    )

    assert _read(run).counts == {}
    assert _read(run).passed == 1


async def test_the_providers_placements_put_a_trees_scripts_where_the_sync_does(lune, tmp_path):
    """The wiring from a tree's files to the place a spec runs in: the provider's own reading of
    the synced folders gives the placements, and a spec finds each script at the path the game's
    code would. A file the sync doesn't place is absent, as it is in Studio."""
    files = {
        "src/Shared/Brew/init.luau": "return { strength = require(script.Leaves).strength * 2 }\n",
        "src/Shared/Brew/Leaves.luau": "return { strength = 4 }\n",
        "src/Client/Hud.local.luau": (
            'local brew = require(game:GetService("ReplicatedStorage").Shared.Brew)\n'
            'game:GetService("Players").LocalPlayer:SetAttribute("Strength", brew.strength)\n'
        ),
        "src/Client/Old.client.luau": "error('the sync places no .client file')\n",
        "src/Shared/notes.md": "not a script\n",
        "tools/build.luau": "error('outside the synced folders')\n",
    }
    tree = tmp_path / "tree"
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text, encoding="utf-8")
    placed = client_specs.placements(files)
    spec = tmp_path / _SPEC
    spec.write_text(
        """
local client_folder = game:GetService("StarterPlayer").StarterPlayerScripts.Client

test("the local script runs where the sync puts it and reaches the shared module", function()
	client.start(client_folder.Hud)
	check.equal(game:GetService("Players").LocalPlayer:GetAttribute("Strength"), 8, "strength")
	check.equal(client_folder:FindFirstChild("Old"), nil, "a file the sync doesn't place")
	check.equal(#client_folder:GetChildren(), 1, "the client folder's scripts")
end)
""",
        encoding="utf-8",
    )

    run = await run_client_specs(
        _RUNNER, tree, [ScriptPlacement(*p) for p in placed], [ClientSpec(_SPEC, spec)]
    )

    assert placed == [
        ("ReplicatedStorage.Shared.Brew", "ModuleScript", "src/Shared/Brew/init.luau"),
        ("ReplicatedStorage.Shared.Brew.Leaves", "ModuleScript", "src/Shared/Brew/Leaves.luau"),
        ("StarterPlayer.StarterPlayerScripts.Client.Hud", "LocalScript", "src/Client/Hud.local.luau"),
    ]  # fmt: skip
    assert _read(run).counts == {}
    assert _read(run).passed == 1


async def test_two_files_are_one_run_and_a_missing_one_is_its_own_setup_failure(lune, tmp_path):
    good = tmp_path / "good.luau"
    good.write_text('test("one", function() check.equal(1, 1) end)\n', encoding="utf-8")

    run = await run_client_specs(
        _RUNNER,
        _KETTLE,
        _PLACEMENTS,
        [ClientSpec("a/good.luau", good), ClientSpec("a/gone.luau", tmp_path / "gone.luau")],
    )

    reading = _read(run)
    assert reading.counts == {"ERROR a/gone.luau": 1}
    assert (reading.collected, reading.passed) == (2, 1)
    assert run.stdout.splitlines() == [
        "PASS a/good.luau > one",
        "FAIL a/gone.luau [setup] the spec couldn't be read",
        "Tests: 1 passed, 0 failed, 0 errored, 1 setup, 2 total",
    ]


async def test_a_runner_that_dies_is_no_reading(lune, tmp_path):
    """A tree that lacks a placed script stops the runner before any test. That is the caller's
    error, never a run with nothing failing."""
    spec = tmp_path / _SPEC
    spec.write_text('test("one", function() end)\n', encoding="utf-8")

    with pytest.raises(
        LuneFailed, match=r"gave no result \(exit 2\): the tree holds no src/Shared/HeatRules\.luau"
    ):
        await run_client_specs(
            _RUNNER, tmp_path / "no-tree", _PLACEMENTS, [ClientSpec(_SPEC, spec)]
        )


async def test_a_spec_that_never_ends_is_no_reading(lune, tmp_path):
    with pytest.raises(LuneFailed, match="lune_timed_out"):
        await _run(tmp_path, '\ntest("spins", function() while true do end end)\n', timeout_s=3)


async def test_without_lune_nothing_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(luau_client_spec.shutil, "which", lambda _name: None)

    with pytest.raises(LuneUnavailable):
        await _run(tmp_path, '\ntest("one", function() end)\n')


@pytest.mark.parametrize(
    ("names", "says"),
    [
        pytest.param([], "no spec to run", id="no spec: a run of nothing would read clean"),
        pytest.param(["my spec.luau"], "one word", id="a space"),
        pytest.param(["a[1].luau"], "no \\[ in it", id="a bracket, which a line's tag starts with"),
        pytest.param(["s.luau", "s.luau"], "two specs are named 's.luau'", id="one name twice"),
    ],
)
async def test_a_request_no_reading_could_come_from_is_refused_before_anything_runs(
    tmp_path, monkeypatch, names, says
):
    started = []
    monkeypatch.setattr(luau_client_spec, "run_bounded", lambda *a, **k: started.append(a))

    with pytest.raises(ValueError, match=says):
        await run_client_specs(
            _RUNNER, _KETTLE, _PLACEMENTS, [ClientSpec(name, tmp_path / "x") for name in names]
        )

    assert started == []


async def test_relative_paths_are_the_callers_not_the_runners(lune, tmp_path, monkeypatch):
    """The runner runs in a scratch directory. A relative spec read from there is "missing", a
    setup failure that a baseline run would credit as failing before the change."""
    tree = tmp_path / "work" / "tree"
    shutil.copytree(_KETTLE, tree)
    (tmp_path / "work" / "specs").mkdir()
    (tmp_path / "work" / "specs" / _SPEC).write_text(
        'test("one", function() check.equal(1, 1) end)\n', encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path / "work")
    runner = ClientSpecRunner(
        Path(os.path.relpath(client_specs.RUNNER_PROGRAM)), client_specs.NAMED_BY
    )

    run = await run_client_specs(
        runner, Path("tree"), _PLACEMENTS, [ClientSpec(_SPEC, Path("specs") / _SPEC)]
    )

    assert run.stdout.splitlines() == [
        f"PASS {_SPEC} > one",
        "Tests: 1 passed, 0 failed, 0 errored, 0 setup, 1 total",
    ]


@pytest.mark.parametrize(
    ("program", "exit_code"),
    [
        pytest.param('error("the stand-in did not load")', 1, id="an uncaught error: Lune exits 1"),
        pytest.param('require("@lune/process").exit(0)', 0, id="a clean exit that printed nothing"),
    ],
)
async def test_a_runner_that_ends_without_its_summary_is_no_reading(
    lune, tmp_path, program, exit_code
):
    """Exit 1 is a failing run's and exit 0 a passing one's. A runner that died before its
    summary gives the same exits, and must not come back as a run."""
    broken = tmp_path / "runner" / "runner.luau"
    broken.parent.mkdir()
    broken.write_text(program + "\n", encoding="utf-8")
    spec = tmp_path / _SPEC
    spec.write_text('test("one", function() end)\n', encoding="utf-8")

    with pytest.raises(LuneFailed, match=rf"ended without its summary \(exit {exit_code}\)"):
        await run_client_specs(
            ClientSpecRunner(broken, {"client_spec_runner": broken}),
            _KETTLE,
            _PLACEMENTS,
            [ClientSpec(_SPEC, spec)],
        )


async def test_a_job_the_runner_cant_read_is_its_own_failure(lune, tmp_path):
    ran = subprocess.run(  # noqa: S603 - Lune on the provider's runner and a path that isn't there
        [lune, "run", str(client_specs.RUNNER_PROGRAM), str(tmp_path / "no-job.json")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert ran.returncode == 2
    assert ran.stdout == ""
    assert ran.stderr.startswith("the job couldn't be read: ")


async def test_a_runner_not_named_by_its_own_files_is_refused(tmp_path):
    """A reading names the runner by digest. One whose program isn't among the named files
    would carry the digests of something it didn't run."""
    other = tmp_path / "other.luau"
    other.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="isn't among the files a reading is named by"):
        await run_client_specs(
            ClientSpecRunner(other, client_specs.NAMED_BY),
            _KETTLE,
            _PLACEMENTS,
            [ClientSpec(_SPEC, tmp_path / _SPEC)],
        )


async def test_a_run_leaves_the_products_tree_as_it_found_it(lune, tmp_path):
    """R5.17: nothing is written into the product. Every file's bytes and the listing itself
    are the same after a run with a passing test, a failing one and a script that raises."""
    tree = tmp_path / "tree"
    shutil.copytree(_KETTLE, tree)

    def snapshot() -> dict[str, str]:
        return {
            path.relative_to(tree).as_posix(): (
                hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "dir"
            )
            for path in sorted(tree.rglob("*"))
        }

    before = snapshot()

    run = await _run(
        tmp_path,
        """
test("passes", function()
	client.start(script_)
	client.step(1)
end)
test("fails", function()
	check.equal(1, 2, "never")
end)
""",
        tree=tree,
    )

    assert _read(run).passed == 1
    assert len(before) > 3
    assert snapshot() == before


async def test_a_stand_in_beside_the_program_that_no_reading_names_is_refused(tmp_path):
    """Bug caught: a runner named by its program and by a stand-in kept elsewhere, while the
    program loads the one beside it. The reading would carry the name of a file the run never
    loaded."""
    program = tmp_path / "runner" / "runner.luau"
    program.parent.mkdir()
    program.write_text('require("./standin")\n', encoding="utf-8")
    (program.parent / "standin.luau").write_text("return {}\n", encoding="utf-8")
    elsewhere = tmp_path / "standin.luau"
    elsewhere.write_text("return {}\n", encoding="utf-8")
    spec = tmp_path / _SPEC
    spec.write_text('test("one", function() end)\n', encoding="utf-8")

    with pytest.raises(ValueError, match="holds Luau a reading isn't named by: standin.luau"):
        await run_client_specs(
            ClientSpecRunner(program, {"client_spec_runner": program, "client_standin": elsewhere}),
            _KETTLE,
            _PLACEMENTS,
            [ClientSpec(_SPEC, spec)],
        )


async def test_a_summary_a_spec_prints_is_not_the_runners(lune, tmp_path):
    """Bug caught: a spec's own print reaching the runner's output, where a line it wrote could
    stand for the summary of a run that never finished."""
    forged = "Tests: 9 passed, 0 failed, 0 errored, 0 setup, 9 total"
    run = await _run(
        tmp_path,
        f'''
print("{forged}")
test("one", function()
    print("{forged}")
    check.equal(1, 2)
end)
''',
    )

    assert forged not in run.stdout
    assert run.stdout.splitlines()[-1] == "Tests: 0 passed, 1 failed, 0 errored, 0 setup, 1 total"


async def test_a_summary_that_is_not_the_last_line_is_no_reading(lune, tmp_path):
    """Bug caught: a runner that wrote a summary and then went on, or died, reading as a run
    that ended on it."""
    broken = tmp_path / "runner" / "runner.luau"
    broken.parent.mkdir()
    broken.write_text(
        'print("Tests: 1 passed, 0 failed, 0 errored, 0 setup, 1 total")\nprint("and then more")\n',
        encoding="utf-8",
    )
    spec = tmp_path / _SPEC
    spec.write_text('test("one", function() end)\n', encoding="utf-8")

    with pytest.raises(LuneFailed, match=r"ended without its summary \(exit 0\)"):
        await run_client_specs(
            ClientSpecRunner(broken, {"client_spec_runner": broken}),
            _KETTLE,
            _PLACEMENTS,
            [ClientSpec(_SPEC, spec)],
        )
