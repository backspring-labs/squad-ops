"""The harness's other programs, run under Lune from the functions the worker calls them through
(SIP-0118 R5.14; #3334; the 2.10 plan's item 5).

R5.11 ran ``observe``. These run ``identity``, ``script_marks``, ``sync``, ``baseline`` and
``map``. Each test enters at the ``place`` function the worker calls, with a session whose
``run_program`` renders the real program and runs it against a described world
(``lune_studio.LuneStudio``). The program's answer is then read by that function's own reader,
which is the seam no test crossed: the Python tests stand in for Studio above the programs.
"""

from __future__ import annotations

import pytest

from adapters.remote_execution.game_dev_roblox_studio import place
from adapters.remote_execution.game_dev_roblox_studio.place import (
    PlaceReadError,
    PlaceSyncError,
)
from adapters.remote_execution.game_dev_roblox_studio.session import StudioToolError, ToolDenied
from tests.unit.remote_execution.lune_studio import LuneStudio

pytestmark = [pytest.mark.domain_capabilities]


def _script(cls: str, name: str, source: str = "", **more) -> dict:
    return {"class": cls, "name": name, "properties": {"Source": source}, **more}


def _folder(name: str, *children: dict, **more) -> dict:
    return {"class": "Folder", "name": name, "children": list(children), **more}


def _service(cls: str, *children: dict, **more) -> dict:
    return {"class": cls, "name": cls, "children": list(children), **more}


def _named(node: dict, *names: str) -> dict:
    for name in names:
        node = next(c for c in node.get("children", node.get("services", [])) if c["name"] == name)
    return node


# --- identity ---------------------------------------------------------------------------------


async def test_an_unpublished_place_in_edit_is_confirmed(lune, tmp_path):
    """Bug caught: the program and its reader disagreeing on a key's name, so every place is
    refused and nothing is ever written."""
    studio = LuneStudio(lune, tmp_path, Edit={"services": []})

    await place.confirm_unpublished(studio, "s1")

    assert studio.calls == [("identity", "Edit")]


@pytest.mark.parametrize(
    ("world", "says"),
    [
        ({"services": [], "place_id": 5, "game_id": 9}, "placeId is 5; gameId is 9"),
        ({"services": [], "mode": "play"}, "edit is False; running is True"),
    ],
)
async def test_a_published_place_or_a_running_play_is_never_written_to(lune, tmp_path, world, says):
    """Bug caught: the program reading the wrong property, or its reader the wrong key, so a
    published place passes for a local one and the worker writes into it."""
    studio = LuneStudio(lune, tmp_path, Edit=world)

    with pytest.raises(PlaceSyncError, match=says):
        await place.confirm_unpublished(studio, "s1")


# --- script_marks -----------------------------------------------------------------------------


async def test_only_scripts_in_the_three_synced_folders_are_named_for_their_marks(lune, tmp_path):
    """Bug caught: a folder's path walked wrong (the client's is three deep), a marked folder or
    part named as a script, or a script outside the synced folders named."""
    world = {
        "services": [
            _service(
                "ServerScriptService",
                _folder("Server", _script("Script", "Boot", attributes={"Owner": "x", "Age": 1})),
                _script("Script", "Loose", tags=["Outside"]),
            ),
            _service(
                "ReplicatedStorage",
                _folder(
                    "Shared",
                    _folder("Modules", _script("ModuleScript", "Kiosk", tags=["Zed", "Alpha"])),
                    _folder("Tagged", tags=["NotAScript"]),
                    _script("ModuleScript", "Plain"),
                ),
            ),
            _service(
                "StarterPlayer",
                {
                    "class": "StarterPlayerScripts",
                    "name": "StarterPlayerScripts",
                    "children": [
                        _folder(
                            "Client",
                            _script("LocalScript", "Start", attributes={"A": 1}, tags=["T"]),
                        )
                    ],
                },
            ),
        ]
    }

    marked = await place.marked_scripts(LuneStudio(lune, tmp_path, Edit=world), "s1")

    assert marked == [
        "ReplicatedStorage.Shared.Modules.Kiosk carries tags Alpha, Zed",
        "ServerScriptService.Server.Boot carries attributes Age, Owner",
        "StarterPlayer.StarterPlayerScripts.Client.Start carries attributes A and tags T",
    ]


async def test_a_place_without_the_synced_folders_names_no_marked_script(lune, tmp_path):
    """Bug caught: the walk indexing a folder that isn't there and raising, on a new place."""
    world = {"services": [_service("ServerScriptService"), _service("ReplicatedStorage")]}

    assert await place.marked_scripts(LuneStudio(lune, tmp_path, Edit=world), "s1") == []


# --- sync -------------------------------------------------------------------------------------


def _synced_world() -> dict:
    return {
        "services": [
            _service(
                "ServerScriptService",
                _folder(
                    "Server",
                    _script(
                        "Script",
                        "Boot",
                        "old",
                        children=[_script("ModuleScript", "Helper", "helper")],
                    ),
                    _script("ModuleScript", "Stale", "stale"),
                    _folder("Data"),
                ),
            )
        ]
    }


async def test_a_write_makes_its_folders_sets_the_source_and_a_class_change_keeps_children(
    lune, tmp_path
):
    """Bug caught: a script whose class changed losing the scripts inside it; a new script's
    folders not made; the answer's counts not matching what was done, which refuses the sync."""
    studio = LuneStudio(lune, tmp_path, Edit=_synced_world())

    await place._run_sync(
        studio,
        "s1",
        writes=[
            {"path": "ServerScriptService/Server/Boot", "class": "ModuleScript", "source": "new"},
            {
                "path": "ServerScriptService/Server/Deep/Deeper/Kiosk",
                "class": "LocalScript",
                "source": "kiosk",
            },
        ],
        removes=[],
    )

    server = _named(studio.world(), "ServerScriptService", "Server")
    boot = _named(server, "Boot")
    assert (boot["class"], boot["properties"]["Source"]) == ("ModuleScript", "new")
    assert [(c["class"], c["name"], c["properties"]["Source"]) for c in boot["children"]] == [
        ("ModuleScript", "Helper", "helper")
    ]
    kiosk = _named(server, "Deep", "Deeper", "Kiosk")
    assert (kiosk["class"], kiosk["properties"]["Source"]) == ("LocalScript", "kiosk")
    assert [_named(server, n)["class"] for n in ("Deep",)] == ["Folder"]


async def test_a_remove_takes_a_script_and_never_a_folder(lune, tmp_path):
    """Bug caught: a remove that names a folder destroying it, with everything a designer put
    inside. The folder stays, the count comes back short, and the sync is refused."""
    studio = LuneStudio(lune, tmp_path, Edit=_synced_world())

    await place._run_sync(studio, "s1", writes=[], removes=["ServerScriptService/Server/Stale"])

    server = _named(studio.world(), "ServerScriptService", "Server")
    assert sorted(c["name"] for c in server["children"]) == ["Boot", "Data"]

    with pytest.raises(PlaceSyncError, match="'removed': 0.*for 0 writes and 1 removes"):
        await place._run_sync(studio, "s1", writes=[], removes=["ServerScriptService/Server/Data"])
    assert sorted(c["name"] for c in server["children"]) == ["Boot", "Data"]
    assert "Data" in [
        c["name"] for c in _named(studio.world(), "ServerScriptService", "Server")["children"]
    ]


async def test_a_write_of_anything_but_a_script_is_refused_by_the_program(lune, tmp_path):
    """Bug caught: the sync program used to make a part or a remote, which no manifest holds."""
    studio = LuneStudio(lune, tmp_path, Edit=_synced_world())

    with pytest.raises(StudioToolError, match="Part is not a script class"):
        await place._run_sync(
            studio,
            "s1",
            writes=[{"path": "ServerScriptService/Server/Wall", "class": "Part", "source": ""}],
            removes=[],
        )


async def test_a_program_is_never_sent_to_a_datamodel_it_doesnt_run_in(lune, tmp_path):
    """Bug caught: the stand-in running what the real session refuses, so a test passes on a
    call the worker would never make."""
    studio = LuneStudio(lune, tmp_path, Server={"context": "server", "services": []})

    with pytest.raises(ToolDenied, match="sync program doesn't run in Server"):
        await studio.run_program("sync", "s1", {"writes": [], "removes": []}, datamodel="Server")
    assert studio.calls == []


# --- baseline ---------------------------------------------------------------------------------


def _part(name: str, x: float, **more) -> dict:
    properties = {
        "Size": {"$": "Vector3", "v": [4, 1, 2]},
        "CFrame": {"$": "CFrame", "v": [x, 5, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1]},
        "Color": {"$": "Color3", "v": [1, 0.5, 0]},
        "Anchored": True,
        "Transparency": 0.25,
    }
    return {"class": "Part", "name": name, "properties": properties, **more}


def _place() -> dict:
    return {
        "services": [
            _service(
                "Workspace",
                _part("Step", 1),
                _part("Step", 2.01),
                {"class": "Camera", "name": "Camera"},
                {
                    "class": "Model",
                    "name": "Kiosk",
                    "refs": {"PrimaryPart": "Workspace.Kiosk.Base"},
                    "children": [_part("Base", 0, attributes={"Cost": 3}, tags=["Shop", "Lit"])],
                },
                properties={"Gravity": 196.2},
            ),
            _service(
                "ServerScriptService",
                _folder("Server", _script("Script", "Boot", "print(1)")),
                _script("Script", "Loose", 'print("x")'),
            ),
        ]
    }


#: The baseline program's stated property set for a part: a change to it moves every baseline.
_BASEPART = (
    "CFrame", "Size", "Anchored", "CanCollide", "CanTouch", "CanQuery", "Transparency",
    "Reflectance", "Color", "Material", "MaterialVariant", "CastShadow", "Massless", "Locked",
)  # fmt: skip


def _part_line(path: str, x: str, *marks: str) -> str:
    """A described part's line: its marks, then every stated property by name. One the described
    part doesn't hold reads ``unreadable``, as a property that raises does in Studio."""
    shown = dict.fromkeys(_BASEPART, "unreadable")
    shown.update(
        Anchored="boolean(true)",
        CFrame=f"CFrame({x},5,0,1,0,0,0,1,0,0,0,1)",
        Color="Color3(1,0.5,0)",
        Size="Vector3(4,1,2)",
        Transparency="0.25",
    )
    return "\t".join([path, "Part", *marks, *(f"{k}={shown[k]}" for k in sorted(shown))])


async def test_a_baseline_is_one_exact_line_per_instance_outside_the_synced_folders(lune, tmp_path):
    """Bug caught: siblings that share a name collapsing into one line; a synced folder's
    scripts walked (the read-back owns them); the camera listed, which moves on its own; a
    reference, an attribute or a tag left off the line, so a change to it moves no digest."""
    read = await place.baseline(LuneStudio(lune, tmp_path, Edit=_place()), "s1")

    assert list(read.lines) == [
        "ServerScriptService\tServerScriptService",
        'ServerScriptService/Loose\tScript\tSource="print(\\"x\\")"',
        "ServerScriptService/Server\tFolder",
        "Workspace\tWorkspace\tGravity=196.2",
        "Workspace/Kiosk\tModel\tPrimaryPart=@Workspace/Kiosk/Base\tWorldPivot=unreadable",
        _part_line("Workspace/Kiosk/Base", "0", "attributes{Cost=3}", "tags{Lit;Shop}"),
        _part_line("Workspace/Step[1]", "1"),
        _part_line("Workspace/Step[2]", "2.01"),
    ]


async def test_a_baseline_read_in_small_pages_is_the_baseline_read_in_one(lune, tmp_path):
    """Bug caught: a line lost or repeated where one page ends and the next begins, which moves
    the digest and reads as the place having changed."""
    whole = await place.baseline(LuneStudio(lune, tmp_path / "a", Edit=_place()), "s1")
    paged_studio = LuneStudio(lune, tmp_path / "b", Edit=_place())

    paged = await place.baseline(paged_studio, "s1", page_chars=60)

    assert (paged.lines, paged.digest) == (whole.lines, whole.digest)
    assert len(whole.lines) == 8
    # One call per line (each is longer than a page, and a page holds one at least), then the
    # release, after which the place keeps no snapshot.
    assert len(paged_studio.calls) == 9
    assert paged_studio.kept() == {}


async def test_a_place_that_changes_between_pages_is_still_read_as_one_snapshot(lune, tmp_path):
    """Bug caught: the program walking the place again on each page. A part added after page
    one moves the total, and the read is refused as not adding up."""
    studio = LuneStudio(lune, tmp_path, Edit=_place())
    before = await place.baseline(studio, "s1")

    def add_a_part(name, _datamodel):
        world = studio.world()
        if len(studio.calls) == 1:
            world["services"][0]["children"].append(_part("Late", 9))
            studio.put("Edit", world)

    studio.calls.clear()
    studio.between_calls = add_a_part
    during = await place.baseline(studio, "s1", page_chars=60)
    studio.between_calls = None
    after = await place.baseline(studio, "s1")

    assert during.digest == before.digest
    assert place.baseline_changes(before, after) == ["Workspace/Late appeared (Part)"]


async def test_a_part_moved_a_hundredth_of_a_stud_is_named_with_what_changed(lune, tmp_path):
    """Bug caught: a value shown too coarsely for the digest to move, so a play that nudged the
    place reads as having left it alone."""
    world = _place()
    before = await place.baseline(LuneStudio(lune, tmp_path / "a", Edit=world), "s1")
    world["services"][0]["children"][0]["properties"]["CFrame"]["v"][0] = 1.01
    after = await place.baseline(LuneStudio(lune, tmp_path / "b", Edit=world), "s1")

    assert place.baseline_changes(before, after) == [
        "Workspace/Step[1]: CFrame CFrame(1,5,0,1,0,0,0,1,0,0,0,1) -> "
        "CFrame(1.01,5,0,1,0,0,0,1,0,0,0,1)"
    ]


# --- map --------------------------------------------------------------------------------------


def _gui(cls: str, name: str, *children: dict, **properties) -> dict:
    return {"class": cls, "name": name, "properties": properties, "children": list(children)}


def _session(context: str, *players: str) -> dict:
    """A play session with ``players``, the first of them the client's own."""
    hud = _gui(
        "ScreenGui",
        "HUD",
        _gui("TextButton", "Open", Visible=True, Active=True, Text="Open"),
        _gui(
            "Frame",
            "Panel",
            _gui("TextButton", "Buy", Visible=True, Active=True, Text="Buy"),
            Visible=False,
        ),
        _gui("TextButton", "Idle", Visible=True, Active=False, Text="Idle"),
        Enabled=True,
    )
    people = [
        {
            "class": "Player",
            "name": name,
            "attributes": {"Coins": 12},
            "refs": {"Character": f"Workspace.{name}"},
            "children": [{"class": "PlayerGui", "name": "PlayerGui", "children": [hud]}],
        }
        for name in players
    ]
    characters = [
        {
            "class": "Model",
            "name": name,
            "children": [
                {
                    "class": "Humanoid",
                    "name": "Humanoid",
                    "properties": {"Health": 100, "MaxHealth": 100, "WalkSpeed": 16},
                }
            ],
        }
        for name in players
    ]
    return {
        "context": context,
        "local_player": players[0] if players else None,
        "services": [
            {"class": "Players", "name": "Players", "children": people},
            _service(
                "Workspace",
                *characters,
                {"class": "Camera", "name": "Camera"},
                _script("Script", "Runner", "print(1)"),
                {
                    "class": "Part",
                    "name": "Door",
                    "properties": {"Anchored": True, "CanCollide": False, "Transparency": 0},
                    "attributes": {"Open": False, "Label": "exit"},
                    "children": [
                        {
                            "class": "ProximityPrompt",
                            "name": "Prompt",
                            "properties": {"Enabled": True, "ActionText": "Open"},
                        },
                        {"class": "IntValue", "name": "Uses", "properties": {"Value": 3}},
                    ],
                },
                _folder("Has.Dot", _folder("Inside")),
            ),
            _service("ReplicatedStorage"),
        ],
    }


async def test_the_clients_map_lists_what_a_scenario_can_address_and_how(lune, tmp_path):
    """Bug caught: a control behind a hidden panel read as one a player can click; the player's
    character walked under Workspace, by the account's name, or not at all; a script, the camera
    or a name the vocabulary can't write listed as addressable."""
    studio = LuneStudio(lune, tmp_path, Client=_session("client", "Ada"))

    entries = await place.read_map(studio, "s1", "client")
    read = place.map_entries({"client": entries})

    assert {
        i["path"]: (i["class"], i.get("visible"), i.get("actionable")) for i in read["instances"]
    } == {
        "@player": ("Player", None, None),
        "@player.Character": ("Model", None, None),
        "@player.Character.Humanoid": ("Humanoid", None, None),
        "@player.PlayerGui": ("PlayerGui", None, None),
        "@player.PlayerGui.HUD": ("ScreenGui", True, None),
        "@player.PlayerGui.HUD.Idle": ("TextButton", True, False),
        "@player.PlayerGui.HUD.Open": ("TextButton", True, True),
        "@player.PlayerGui.HUD.Panel": ("Frame", False, None),
        "@player.PlayerGui.HUD.Panel.Buy": ("TextButton", False, False),
        "ReplicatedStorage": ("ReplicatedStorage", None, None),
        "Workspace": ("Workspace", None, None),
        "Workspace.Door": ("Part", None, None),
        "Workspace.Door.Prompt": ("ProximityPrompt", None, True),
        "Workspace.Door.Uses": ("IntValue", None, None),
    }
    assert read["skipped"] == ["client Workspace.Has.Dot: its name holds a dot"]
    assert [
        (v["kind"], v["path"], v["name"], v["type"])
        for v in read["values"]
        if v["kind"] != "property"
    ] == [
        ("attribute", "@player", "Coins", "number"),
        ("attribute", "Workspace.Door", "Label", "text"),
        ("attribute", "Workspace.Door", "Open", "boolean"),
        ("value", "Workspace.Door.Uses", "", "number"),
    ]
    assert [
        (v["path"], v["name"], v["type"]) for v in read["values"] if v["kind"] == "property"
    ] == [
        ("@player.Character.Humanoid", "Health", "number"),
        ("@player.Character.Humanoid", "MaxHealth", "number"),
        ("@player.Character.Humanoid", "WalkSpeed", "number"),
        ("@player.PlayerGui.HUD", "Enabled", "boolean"),
        ("@player.PlayerGui.HUD.Idle", "Text", "text"),
        ("@player.PlayerGui.HUD.Idle", "Visible", "boolean"),
        ("@player.PlayerGui.HUD.Open", "Text", "text"),
        ("@player.PlayerGui.HUD.Open", "Visible", "boolean"),
        ("@player.PlayerGui.HUD.Panel", "Visible", "boolean"),
        ("@player.PlayerGui.HUD.Panel.Buy", "Text", "text"),
        ("@player.PlayerGui.HUD.Panel.Buy", "Visible", "boolean"),
        ("Workspace.Door", "Anchored", "boolean"),
        ("Workspace.Door", "CanCollide", "boolean"),
        ("Workspace.Door", "Transparency", "number"),
        ("Workspace.Door.Prompt", "ActionText", "text"),
        ("Workspace.Door.Prompt", "Enabled", "boolean"),
    ]


async def test_a_text_value_carries_its_text_as_read_cut_and_marked_when_long(lune, tmp_path):
    """#3480 (SIP-0117 R5.39): a label's text rides on its value, as read. Bugs caught: the map
    holding only a label's type, so a proposer can't tell which of two labels shows the count; a
    long text carried whole into every prompt; a cut that splits a character, or one with nothing
    saying it was cut; a number's value carried as though it were text."""
    world = _session("client", "Ada")
    hud = world["services"][0]["children"][0]["children"][0]["children"][0]
    long = "é" * 250
    hud["children"] += [
        _gui("TextLabel", "Gold", Visible=True, Text="Gold: 15 / 100"),
        _gui("TextLabel", "Story", Visible=True, Text=long),
    ]
    studio = LuneStudio(lune, tmp_path, Client=world)

    read = place.map_entries({"client": await place.read_map(studio, "s1", "client")})

    texts = {
        (v["path"], v["name"]): (v.get("text"), v.get("text_chars"))
        for v in read["values"]
        if "text" in v
    }
    assert texts[("@player.PlayerGui.HUD.Gold", "Text")] == ("Gold: 15 / 100", None)
    assert texts[("@player.PlayerGui.HUD.Story", "Text")] == ("é" * 200, 250)
    assert texts[("Workspace.Door.Prompt", "ActionText")] == ("Open", None)
    assert all("text" not in v for v in read["values"] if v["type"] != "text"), (
        "only a text value carries its text"
    )


async def test_the_map_lists_a_text_exactly_where_the_declared_observation_reads_one(
    lune, tmp_path
):
    """#3480 part 2 (SIP-0117 R5.61). The reader declares that its ``gui_state`` ``text`` reads
    what its map lists as the ``property`` ``Text`` (``place.MAP_READS_AS``), and the proposal
    seam refuses such a read wherever the map lists none. That is true only while the observe
    program and the map program agree, so each instance the map lists is asked for its text.
    Bugs caught: the observe program reading a text off a class the map lists none for, so a
    correct scenario is refused at the seam; the map listing a text the observation can't read;
    the declaration naming another observation or value than the programs use."""
    world = _session("client", "Ada")
    hud = world["services"][0]["children"][0]["children"][0]["children"][0]
    hud["children"] += [
        _gui("TextLabel", "Gold", Visible=True, Text="Gold: 15 / 100"),
        _gui("TextBox", "Name", Visible=True, Active=True, Text=""),
        _gui("Frame", "Row", _gui("TextLabel", "Total", Visible=True, Text="3"), Visible=True),
    ]
    studio = LuneStudio(lune, tmp_path, Client=world)

    read = place.map_entries({"client": await place.read_map(studio, "s1", "client")})

    [declared] = read["reads_as"]
    listed = {
        v["path"]
        for v in read["values"]
        if (v["kind"], v["name"]) == (declared["value"]["kind"], declared["value"]["name"])
    }
    answers = {
        i["path"]: await studio.run_program(
            "observe",
            "s1",
            {**declared["observe"], "context": "client", "path": i["path"]},
            datamodel="Client",
        )
        for i in read["instances"]
    }
    assert {path for path, answer in answers.items() if "value" in answer} == listed
    assert listed == {
        "@player.PlayerGui.HUD.Gold",
        "@player.PlayerGui.HUD.Idle",
        "@player.PlayerGui.HUD.Name",
        "@player.PlayerGui.HUD.Open",
        "@player.PlayerGui.HUD.Panel.Buy",
        "@player.PlayerGui.HUD.Row.Total",
    }
    # Everything else the map holds, a panel, a screen, a part, has no text to read: the
    # observation says so, and never reads it as absent, which an assertion could be met by.
    assert {path for path, answer in answers.items() if "unsupported" not in answer} == listed
    assert answers["@player.PlayerGui.HUD.Row"] == {"unsupported": "Frame has no text"}


async def test_a_server_with_two_players_walks_neither_as_the_sessions_player(lune, tmp_path):
    """Bug caught: the server's map naming one of two players `@player`, so a scenario's path
    reads whichever joined first; or a character listed under Workspace by an account's name."""
    studio = LuneStudio(lune, tmp_path, Server=_session("server", "Ada", "Bo"))

    read = place.map_entries({"server": await place.read_map(studio, "s1", "server")})

    assert [i["path"] for i in read["instances"]] == [
        "ReplicatedStorage",
        "Workspace",
        "Workspace.Door",
        "Workspace.Door.Prompt",
        "Workspace.Door.Uses",
    ]


async def test_a_map_read_in_the_wrong_datamodel_is_refused_by_name(lune, tmp_path):
    """Bug caught: the server's tree recorded as the client's map, when the program was sent to
    the other datamodel of the play session."""
    studio = LuneStudio(lune, tmp_path, Client=_session("server", "Ada"))

    with pytest.raises(PlaceReadError, match="declared for the client, and it ran on the server"):
        await place.read_map(studio, "s1", "client")
    assert studio.kept("Client") == {}


async def test_a_map_read_in_small_pages_is_the_map_read_in_one(lune, tmp_path):
    """Bug caught: an entry lost or repeated at a page's edge, which a map's reader would take
    for an instance that isn't there or is there twice."""
    whole = await place.read_map(
        LuneStudio(lune, tmp_path / "a", Client=_session("client", "Ada")), "s1", "client"
    )
    paged_studio = LuneStudio(lune, tmp_path / "b", Client=_session("client", "Ada"))

    paged = await place.read_map(paged_studio, "s1", "client", page_chars=200)

    assert paged == whole
    assert len(whole) == 35
    assert 10 < len(paged_studio.calls) < len(whole)
    assert paged_studio.kept("Client") == {}
