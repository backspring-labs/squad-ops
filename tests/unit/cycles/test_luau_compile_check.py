"""The compile check of a changed Luau script, by stage (SIP-0118 R5.13, #3339).

Every test but the two about the tool itself runs the pinned Lune on a tree written for it:
the stage a failure is named by is the compiler's reading and the reader's together.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from squadops.cycles import luau_compile_check
from squadops.cycles.acceptance_checks import LuauCompilesCheck
from squadops.cycles.luau_compile_check import (
    STAGE_MODULE_LOADING,
    STAGE_STATIC_ANALYSIS,
    STAGE_SYNTAX,
    read_compile,
)

pytestmark = [pytest.mark.domain_capabilities]

_MODULE = "local M = {}\nfunction M.total(a, b)\n\treturn a + b\nend\nreturn M\n"
_NO_RETURN = "local M = {}\nfunction M.total(a, b)\n\treturn a + b\nend\n"
_BROKEN = "local M = {}\nfunction M.total(a, b\n\treturn a + b\nend\nreturn M\n"


def _tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


async def test_a_script_that_doesnt_parse_fails_at_syntax_with_its_line(lune, tmp_path):
    """Bug caught: rehearsal 2's fault (#3304), a client module that doesn't parse, reaching a
    play, where every scenario reads setup_failed."""
    root = _tree(tmp_path, {"src/Client/Kiosk.luau": _BROKEN})

    reading = await read_compile("src/Client/Kiosk.luau", root)

    assert reading.stage == STAGE_SYNTAX
    assert reading.diagnostics == (
        "syntax: src/Client/Kiosk.luau:3: Expected ')' (to close '(' at line 2), got 'return'",
    )


async def test_a_require_of_a_module_the_tree_doesnt_hold_fails_at_static_analysis(lune, tmp_path):
    """Bug caught: a changed script requiring a module by a name nothing has, which compiles
    and then fails every play at its first line."""
    root = _tree(
        tmp_path,
        {
            "src/Shared/Modules/Bellows.luau": _MODULE,
            "src/Shared/Modules/Kiosk.luau": "local Bellows = require(script.Parent.Belows)\n"
            "return {}\n",
        },
    )

    reading = await read_compile("src/Shared/Modules/Kiosk.luau", root)

    assert reading.stage == STAGE_STATIC_ANALYSIS
    assert reading.diagnostics == (
        "static analysis: src/Shared/Modules/Kiosk.luau:1: require(script.Parent.Belows) names "
        "no module the tree holds: src/Shared/Modules holds no Belows",
    )


async def test_a_dependant_that_didnt_change_is_broken_by_the_changed_module(lune, tmp_path):
    """The plan's second case. Bug caught: a change that drops a module's return passes its own
    compile, and the unchanged script that requires it fails when it loads."""
    root = _tree(
        tmp_path,
        {
            "src/Shared/Modules/Bellows.luau": _NO_RETURN,
            "src/Server/Main.server.luau": 'local Shared = game:GetService("ReplicatedStorage")'
            ".Shared\nlocal Bellows = require(Shared.Modules.Bellows)\n",
            "src/Shared/Modules/Kiosk.luau": "local Bellows = require(script.Parent.Bellows)\n"
            "return {}\n",
        },
    )

    reading = await read_compile("src/Shared/Modules/Bellows.luau", root)

    assert reading.stage == STAGE_MODULE_LOADING
    assert reading.dependants == 2
    assert reading.diagnostics == (
        "module loading: src/Server/Main.server.luau:2: require(Shared.Modules.Bellows) loads "
        "src/Shared/Modules/Bellows.luau, which returns no value",
        "module loading: src/Shared/Modules/Kiosk.luau:1: require(script.Parent.Bellows) loads "
        "src/Shared/Modules/Bellows.luau, which returns no value",
    )


async def test_a_module_the_changed_script_requires_must_itself_load(lune, tmp_path):
    """Bug caught: a changed script wired to a module that doesn't compile, or returns nothing,
    read as fine because the changed file's own text is."""
    root = _tree(
        tmp_path,
        {
            "src/Shared/Modules/Bellows.luau": _BROKEN,
            "src/Shared/Modules/Thimble.luau": _NO_RETURN,
            "src/Shared/Modules/Kiosk.luau": "local Bellows = require(script.Parent.Bellows)\n"
            "local Thimble = require(script.Parent.Thimble)\nreturn {}\n",
        },
    )

    reading = await read_compile("src/Shared/Modules/Kiosk.luau", root)

    assert reading.stage == STAGE_MODULE_LOADING
    assert reading.diagnostics == (
        "module loading: src/Shared/Modules/Kiosk.luau:1: require(script.Parent.Bellows) loads "
        "src/Shared/Modules/Bellows.luau, which doesn't compile "
        "(src/Shared/Modules/Bellows.luau:3: Expected ')' (to close '(' at line 2), got 'return')",
        "module loading: src/Shared/Modules/Kiosk.luau:2: require(script.Parent.Thimble) loads "
        "src/Shared/Modules/Thimble.luau, which returns no value",
    )


async def test_the_first_stage_that_failed_names_the_failure_and_every_finding_is_kept(
    lune, tmp_path
):
    """Bug caught: a script with a missing require and a broken one reported by the later stage,
    or with one of the two findings dropped, so the repair fixes half."""
    root = _tree(
        tmp_path,
        {
            "src/Shared/Modules/Thimble.luau": _NO_RETURN,
            "src/Shared/Modules/Kiosk.luau": "local Thimble = require(script.Parent.Thimble)\n"
            "local Gantry = require(script.Parent.Gantry)\nreturn {}\n",
        },
    )

    reading = await read_compile("src/Shared/Modules/Kiosk.luau", root)

    assert reading.stage == STAGE_STATIC_ANALYSIS
    assert [d.split(":")[0] for d in reading.diagnostics] == ["static analysis", "module loading"]


async def test_a_clean_script_passes_and_says_what_it_couldnt_read(lune, tmp_path):
    """Bug caught: a pass that hides how much of the script's wiring was never followed; and a
    script nobody requires failed for returning nothing, which every Script and LocalScript
    does."""
    root = _tree(
        tmp_path,
        {
            "src/Shared/Modules/Bellows.luau": _MODULE,
            "src/Server/Main.server.luau": "local Bellows = require(script.Parent.Parent.Shared"
            ".Modules.Bellows)\nlocal chosen = require(script.Parent[Bellows.name])\n"
            "print(Bellows.total(1, 2), chosen)\n",
        },
    )

    reading = await read_compile("src/Server/Main.server.luau", root)

    assert (reading.stage, reading.diagnostics) == (None, ())
    assert (reading.requires, reading.unread, reading.dependants) == (2, 2, 0)


async def test_a_module_that_returns_from_its_last_block_isnt_called_empty(lune, tmp_path):
    """Bug caught: the compiler's "doesn't end in a return" read as "returns nothing" for a
    module whose last statement is an ``if`` that returns on every path."""
    root = _tree(
        tmp_path,
        {
            "src/Shared/Modules/Bellows.luau": "local A, B = {}, {}\n"
            "if game:GetService('RunService'):IsServer() then\n\treturn A\nelse\n\treturn B\nend\n",
            "src/Shared/Modules/Kiosk.luau": "local Bellows = require(script.Parent.Bellows)\n"
            "return {}\n",
        },
    )

    assert (await read_compile("src/Shared/Modules/Bellows.luau", root)).stage is None
    assert (await read_compile("src/Shared/Modules/Kiosk.luau", root)).stage is None


async def test_the_check_reports_the_stage_and_its_findings_as_a_failed_row(lune, tmp_path):
    """Bug caught: the stage left off the row, or the findings left out of ``diagnostics``,
    which is what the repairing pass is shown."""
    root = _tree(tmp_path, {"src/Client/Kiosk.luau": _BROKEN})

    outcome = await LuauCompilesCheck().evaluate({"file": "src/Client/Kiosk.luau"}, root)

    assert (outcome.status, outcome.reason) == ("failed", STAGE_SYNTAX)
    assert outcome.actual == {
        "stage": STAGE_SYNTAX,
        "diagnostics": [
            "syntax: src/Client/Kiosk.luau:3: Expected ')' (to close '(' at line 2), got 'return'"
        ],
        "diagnostic_count": 1,
        "file": "src/Client/Kiosk.luau",
        "requires": 0,
        "requires_unread": 0,
        "dependants": 0,
    }


async def test_without_lune_the_row_is_skipped_never_failed(tmp_path, monkeypatch):
    """Bug caught: the runtime's cross-check, which has no Lune, failing a script the producing
    role's own row passed, and a correct change refused on it (#1259's shape)."""
    monkeypatch.setattr(luau_compile_check.shutil, "which", lambda _name: None)
    root = _tree(tmp_path, {"src/Client/Kiosk.luau": _BROKEN})

    outcome = await LuauCompilesCheck().evaluate({"file": "src/Client/Kiosk.luau"}, root)

    assert (outcome.status, outcome.reason, outcome.actual) == (
        "skipped",
        "missing_tooling",
        {"tool": "lune"},
    )


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        ("#!/bin/sh\necho not json\n", "lune_gave_no_answer (exit 0)"),
        ("#!/bin/sh\necho boom >&2\nexit 3\n", "lune_gave_no_answer (exit 3): boom"),
    ],
)
async def test_a_compiler_that_gives_no_answer_is_an_evaluator_error(
    tmp_path, monkeypatch, script, reason
):
    """Bug caught: a crashed or misbehaving tool read as the script's failure, and a repair
    sent after a fault no change to the script can fix."""
    tool = tmp_path / "bin" / "lune"
    tool.parent.mkdir()
    tool.write_text(script)
    tool.chmod(0o755)
    monkeypatch.setattr(luau_compile_check.shutil, "which", lambda _name: str(tool))
    root = _tree(tmp_path / "tree", {"src/Client/Kiosk.luau": _MODULE})

    outcome = await LuauCompilesCheck().evaluate({"file": "src/Client/Kiosk.luau"}, root)

    assert (outcome.status, outcome.reason) == ("error", reason)


async def test_a_file_outside_the_checks_language_or_the_tree_isnt_compiled(lune, tmp_path):
    """Bug caught: a plain Lua file (another grammar) failed by the Luau compiler; a path that
    leaves the tree read."""
    root = _tree(tmp_path / "tree", {"tools/build.lua": "goto done\n::done::\n"})
    (tmp_path / "outside.luau").write_text(_BROKEN)

    check = LuauCompilesCheck()

    assert (await check.evaluate({"file": "tools/build.lua"}, root)).reason == (
        "unsupported_file_extension"
    )
    assert (await check.evaluate({"file": "../outside.luau"}, root)).reason == (
        "path_escapes_workspace"
    )
    assert (await check.evaluate({"file": "src/Gone.luau"}, root)).reason == "file_not_found"
