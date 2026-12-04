"""The compile check, entered where a build task's emission is validated (SIP-0118 R5.13, #3339).

``DevelopmentDevelopHandler._validate_output`` is the build check's caller: the dev task's own
acceptance, on the accepted tree with its emission laid over it. A play is a later task of the
plan, so a script that fails here is repaired by the task that wrote it before a play is spent.
The 2.10 plan's two cases are the first two tests.
"""

from __future__ import annotations

import pytest

from squadops.capabilities.handlers.cycle.base import failing_check_lines
from squadops.capabilities.handlers.cycle_tasks import DevelopmentDevelopHandler

pytestmark = [pytest.mark.domain_capabilities]

_MODULE = "local M = {}\nfunction M.total(a, b)\n\treturn a + b\nend\nreturn M\n"
_NO_RETURN = "local M = {}\nfunction M.total(a, b)\n\treturn a + b\nend\n"
_BROKEN = "local M = {}\nfunction M.total(a, b\n\treturn a + b\nend\nreturn M\n"
_PADDING = "-- " + "x" * 200 + "\n"


def _art(name: str, content: str) -> dict:
    return {"name": name, "content": _PADDING + content, "media_type": "text/plain", "type": "code"}


def _inputs(expected: tuple[str, ...], workspace: dict[str, str]) -> dict:
    return {
        "subtask_focus": "Test",
        "expected_artifacts": list(expected),
        "acceptance_criteria": [],
        "resolved_config": {},
        "acceptance_workspace_files": workspace,
    }


def _rows(result) -> list[dict]:
    return [c for c in result.checks if c["check"] == "acceptance:luau_compiles"]


async def test_a_footprint_with_a_script_that_doesnt_parse_fails_the_build_check_at_syntax(lune):
    """Bug caught: rehearsal 2's fault (#3304). The task authored no criterion for it, the check
    isn't injected on a .luau file, and the script reaches a play."""
    result = await DevelopmentDevelopHandler()._validate_output(
        _inputs(("src/Client/Kiosk.luau",), {"src/Shared/Modules/Bellows.luau": _MODULE}),
        [_art("src/Client/Kiosk.luau", _BROKEN)],
    )

    assert result.passed is False
    (row,) = _rows(result)
    assert (row["status"], row["reason"], row["actual"]["stage"]) == ("failed", "syntax", "syntax")
    assert failing_check_lines(result.checks)[-1] == (
        "  - syntax: src/Client/Kiosk.luau:4: Expected ')' (to close '(' at line 3), got 'return'"
    )


async def test_a_dependant_broken_by_its_unchanged_require_fails_at_module_loading(lune):
    """Bug caught: the change drops a module's return. The dependant is in the accepted tree and
    not in the emission, so a check that reads only the emission never sees it."""
    result = await DevelopmentDevelopHandler()._validate_output(
        _inputs(
            ("src/Shared/Modules/Bellows.luau",),
            {
                "src/Shared/Modules/Bellows.luau": _MODULE,
                "src/Shared/Modules/Kiosk.luau": "local Bellows = require(script.Parent.Bellows)"
                "\nreturn {}\n",
            },
        ),
        [_art("src/Shared/Modules/Bellows.luau", _NO_RETURN)],
    )

    assert result.passed is False
    (row,) = _rows(result)
    assert (row["status"], row["reason"]) == ("failed", "module_loading")
    assert row["actual"]["diagnostics"] == [
        "module loading: src/Shared/Modules/Kiosk.luau:1: require(script.Parent.Bellows) loads "
        "src/Shared/Modules/Bellows.luau, which returns no value"
    ]


async def test_a_clean_emission_passes_with_a_row_for_each_script_and_none_for_other_files(lune):
    """Bug caught: a pass with no row, which reads the same as a check that never ran; and the
    check laid on a file it can't compile."""
    result = await DevelopmentDevelopHandler()._validate_output(
        _inputs(
            ("src/Shared/Modules/Bellows.luau", "src/Shared/Modules/Kiosk.luau", "notes.md"),
            {},
        ),
        [
            _art("src/Shared/Modules/Bellows.luau", _MODULE),
            _art(
                "src/Shared/Modules/Kiosk.luau",
                "local Bellows = require(script.Parent.Bellows)\nreturn Bellows\n",
            ),
            _art("notes.md", "a note\n"),
        ],
    )

    assert result.passed is True
    assert [(r["status"], r["params"]["file"]) for r in _rows(result)] == [
        ("passed", "src/Shared/Modules/Bellows.luau"),
        ("passed", "src/Shared/Modules/Kiosk.luau"),
    ]


async def test_where_lune_isnt_installed_the_emission_isnt_failed_on_it(monkeypatch):
    """Bug caught: a role's image without Lune turning every Luau emission red; the skipped row
    is disclosed and blocks nothing (the provisioning guard is what holds the image to it)."""
    from squadops.cycles import luau_compile_check

    monkeypatch.setattr(luau_compile_check.shutil, "which", lambda _name: None)

    result = await DevelopmentDevelopHandler()._validate_output(
        _inputs(("src/Client/Kiosk.luau",), {}), [_art("src/Client/Kiosk.luau", _BROKEN)]
    )

    (row,) = _rows(result)
    assert (row["status"], row["reason"], row["passed"], row["evidence_gap"]) == (
        "skipped",
        "missing_tooling",
        True,
        False,
    )
    assert result.passed is True
