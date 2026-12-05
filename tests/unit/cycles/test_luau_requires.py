"""What a Luau script requires, read from its text and the tree (SIP-0118 R5.13, #3339).

The reader is one-sided: it calls a require missing only when the folder it names is in the tree
and holds nothing by that name. Each "unread" case below is a require a looser reader would
call missing, on a tree where the game loads it.
"""

from __future__ import annotations

import pytest

from squadops.cycles.luau_requires import (
    MISSING,
    RESOLVED,
    UNKNOWN,
    LuauTree,
    instance_of,
    may_return_from_a_block,
    requires_in,
)

pytestmark = [pytest.mark.domain_capabilities]

_MODULE = "local M = {}\nreturn M\n"
_SERVICES = (
    'local ReplicatedStorage = game:GetService("ReplicatedStorage")\n'
    'local Shared = ReplicatedStorage:WaitForChild("Shared")\n'
)


def _led(tree: dict[str, str], path: str) -> list[tuple[str, tuple[str, ...], str]]:
    return [(r.state, r.paths, r.reason) for _, r in LuauTree(tree).requires_of(path)]


@pytest.mark.parametrize(
    ("requiring", "source", "others", "expected"),
    [
        pytest.param(
            "src/Shared/Modules/Kiosk.luau",
            "local Bellows = require(script.Parent.Bellows)\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            (RESOLVED, ("src/Shared/Modules/Bellows.luau",), ""),
            id="a sibling by script.Parent",
        ),
        pytest.param(
            "src/Shared/Modules/Kiosk.luau",
            "local Bellows = require(script.Parent.Bellows)\n",
            {"src/Shared/Modules/Bellows/init.luau": _MODULE},
            (RESOLVED, ("src/Shared/Modules/Bellows/init.luau",), ""),
            id="a sibling that is a folder with an init",
        ),
        pytest.param(
            "src/Shared/Modules/Kiosk/init.luau",
            "local Thimble = require(script.Thimble)\n",
            {"src/Shared/Modules/Kiosk/Thimble.luau": _MODULE},
            (RESOLVED, ("src/Shared/Modules/Kiosk/Thimble.luau",), ""),
            id="an init's own child",
        ),
        pytest.param(
            "src/Server/Main.server.luau",
            _SERVICES + "local Bellows = require(Shared.Modules.Bellows)\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            (RESOLVED, ("src/Shared/Modules/Bellows.luau",), ""),
            id="through two locals set from a service",
        ),
        pytest.param(
            "src/Server/Main.server.luau",
            'local Bellows = require(game.ReplicatedStorage.Shared:WaitForChild("Modules", 5)'
            '["Bellows"])\n',
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            (RESOLVED, ("src/Shared/Modules/Bellows.luau",), ""),
            id="from game, by a lookup with a timeout and an index",
        ),
        pytest.param(
            "tests/run.luau",
            'local helper = require("./support/helper")\n',
            {"tests/support/helper.luau": _MODULE},
            (RESOLVED, ("tests/support/helper.luau",), ""),
            id="by string, relative to the file",
        ),
        pytest.param(
            "src/Shared/Modules/Kiosk.luau",
            "local Bellows = require(script.Parent.Belows)\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            (MISSING, (), "src/Shared/Modules holds no Belows"),
            id="a misspelt sibling",
        ),
        pytest.param(
            "src/Server/Main.server.luau",
            _SERVICES + "local Sprocket = require(Shared.Modules.Sprocket)\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            (MISSING, (), "src/Shared/Modules holds no Sprocket"),
            id="a module the named folder doesn't hold",
        ),
        pytest.param(
            "src/Server/Main.server.luau",
            "local function load(place)\n\treturn require(place.Shared.Modules.Sprocket)\nend\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            (MISSING, (), "src/Shared/Modules holds no Sprocket"),
            id="two folders deep from a name the file never sets",
        ),
        pytest.param(
            "tests/run.luau",
            'local helper = require("./support/helpr")\n',
            {"tests/support/helper.luau": _MODULE},
            (MISSING, (), "tests/support holds no helpr"),
            id="a misspelt string require",
        ),
    ],
)
def test_a_require_is_followed_to_the_file_it_names(requiring, source, others, expected):
    """Bug caught: a require that names nothing read as fine, or one the game loads read as
    missing, which would refuse a correct change."""
    assert _led({requiring: source, **others}, requiring) == [expected]


@pytest.mark.parametrize(
    ("requiring", "source", "others"),
    [
        pytest.param(
            "src/Shared/Modules/Kiosk.luau",
            "local chosen = require(script.Parent[name])\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            id="a computed name",
        ),
        pytest.param(
            "src/Server/Main.server.luau",
            'local Packages = game:GetService("ReplicatedStorage").Packages\n'
            "local Gantry = require(Packages.Gantry)\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            id="a folder the tree doesn't hold (a package installed in the place)",
        ),
        pytest.param(
            "src/Client/Controllers/Input.luau",
            "local PlayerModule = require(script.Parent.Parent.Parent.PlayerModule)\n",
            {"src/Client/Start.local.luau": "print(1)\n", "src/Shared/Modules/Bellows.luau": ""},
            id="a walk above the synced folder, where the parent is a service",
        ),
        pytest.param(
            "src/Server/Main.server.luau",
            "local Shared = script.Parent\nlocal function f()\n"
            '\tlocal Shared = game:GetService("ReplicatedStorage")\nend\n'
            "local Trellis = require(Shared.Modules.Trellis)\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            id="a local set twice to different things",
        ),
        pytest.param(
            "src/Shared/Modules/Kiosk.luau",
            "local Rates = require(script.Parent.Rates)\n",
            {"src/Shared/Modules/Rates.json": "{}"},
            id="a name that leads to a data file a sync tool makes a module of",
        ),
        pytest.param(
            "src/Shared/Modules/Kiosk.luau",
            "local Tools = require(script.Parent.Tools)\n",
            {"src/Shared/Modules/Tools/Thimble.luau": _MODULE},
            id="a name that leads to a folder with no init",
        ),
        pytest.param(
            "src/Server/Main.server.luau",
            "local function load(place)\n\treturn require(place.Modules.Sprocket)\nend\n",
            {"src/Shared/Modules/Bellows.luau": _MODULE},
            id="one folder deep from a name the file never sets",
        ),
        pytest.param(
            "tests/run.luau",
            'local fs = require("@lune/fs")\n',
            {"tests/support/helper.luau": _MODULE},
            id="a runtime's own library, by alias",
        ),
    ],
)
def test_a_require_the_reader_cant_follow_is_unread_never_missing(requiring, source, others):
    """Bug caught: the reader guessing. Each of these loads in the game, and a reader that
    called it missing would fail a script nothing is wrong with."""
    assert _led({requiring: source, **others}, requiring) == [(UNKNOWN, (), "")]


def test_a_require_in_a_comment_or_a_message_is_not_a_call():
    """Bug caught: commented-out code, or an error message that quotes a require, read as one."""
    source = (
        "-- local Old = require(script.Parent.Gone)\n"
        "--[[ require(script.Parent.AlsoGone)\n   require(script.Parent.Third) ]]\n"
        "--[==[ require(script.Parent.Fourth) ]==]\n"
        'warn("call require(script.Parent.Gone) first")\n'
        "local text = [[require(script.Parent.Gone)]]\n"
        "local shown = `{require}(script.Parent.Gone)`\n"
        "local Real = require(script.Parent.Bellows) -- require(script.Parent.Gone)\n"
        "local other = loader.require(script.Parent.Gone)\n"
    )

    assert [(r.line, r.expression) for r in requires_in(source)] == [(8, "script.Parent.Bellows")]


def test_the_scripts_that_require_a_module_are_found_however_they_name_it():
    """Bug caught: a dependant that names the changed module through a service missed, so a
    change that breaks it is checked by nothing."""
    tree = LuauTree(
        {
            "src/Shared/Modules/Bellows.luau": _MODULE,
            "src/Shared/Modules/Kiosk.luau": "local B = require(script.Parent.Bellows)\n",
            "src/Server/Main.server.luau": _SERVICES
            + "\nlocal B = require(Shared.Modules.Bellows)",
            "src/Server/Other.luau": "local T = require(script.Parent.Thimble)\n",
            "src/Server/Thimble.luau": _MODULE,
        }
    )

    assert [
        (path, call.line) for path, call in tree.dependants_of("src/Shared/Modules/Bellows.luau")
    ] == [
        ("src/Server/Main.server.luau", 4),
        ("src/Shared/Modules/Kiosk.luau", 1),
    ]
    assert tree.dependants_of("src/Server/Other.luau") == []


@pytest.mark.parametrize(
    ("path", "instance"),
    [
        ("src/Shared/Modules/Kiosk.luau", ("src", "Shared", "Modules", "Kiosk")),
        ("src/Server/Main.server.luau", ("src", "Server", "Main")),
        ("src/Client/Start.local.luau", ("src", "Client", "Start")),
        ("src/Client/Start.client.luau", ("src", "Client", "Start")),
        ("src/Shared/Modules/Kiosk/init.luau", ("src", "Shared", "Modules", "Kiosk")),
        ("src/Server/Boot/init.server.luau", ("src", "Server", "Boot")),
        ("tests/Kiosk.spec.luau", ("tests", "Kiosk.spec")),
    ],
)
def test_a_files_name_gives_its_instance(path, instance):
    """Bug caught: ``script.Parent`` read from the wrong place for a Script, a LocalScript or an
    init, so every relative require in it leads one folder off."""
    assert instance_of(path) == instance


@pytest.mark.parametrize(
    ("source", "may"),
    [
        ("local M = {}\nfunction M.f()\n\treturn 1\nend\n", False),
        ("local M = {}\nM.f = function()\n\treturn 1\nend\n", False),
        ("local M = {}\nprint(M)\n", False),
        (
            "if game:GetService('RunService'):IsServer() then\n\treturn A\nelse\n\treturn B\nend\n",
            True,
        ),
        ("local M = {}\ndo\n\treturn M\nend\n", True),
        ("if ready then\n\tprint('no value')\nend\n", False),
        ("\tlocal M = {}\n\tprint(M)\n", True),
        ("local M = {}\nprint(M) -- return M\n", False),
    ],
)
def test_a_chunk_that_doesnt_end_in_a_return_may_still_return_from_its_last_block(source, may):
    """Bug caught: a module that returns on every path of a final ``if`` called a module that
    returns nothing; and a module that only defines functions (each with its own return) let
    through as one that returns."""
    assert may_return_from_a_block(source) is may
