"""A repair is held to the compile of the scripts it wrote (#3430; SIP-0118 R5.15).

A framework-injected check is no criterion of the failed task, so the verifier recorded a
repair's failing row and rejected nothing on it. For a play that sends a script that doesn't
compile to the Studio worker. ``luau_compiles`` declares that it holds a repair
(``CheckSpec.repair_gate``); the other injected checks don't, and their repairs go to the
retest as before.
"""

from __future__ import annotations

import pytest

from squadops.cycles.patch_verification import (
    PATCH_FAILED,
    PATCH_UNVERIFIABLE,
    REASON_NO_TYPED_CRITERIA,
    REASON_REPAIRED_FILE_CHECK,
    verify_patched_artifacts,
)

pytestmark = [pytest.mark.domain_capabilities]

_FILE = "src/Client/Kiosk.luau"
_FOUND = "syntax: src/Client/Kiosk.luau:3: Expected ')' (to close '(' at line 2), got 'return'"


def _row(check="luau_compiles", status="failed", reason="syntax", file=_FILE, **more) -> dict:
    return {
        "check": f"acceptance:{check}",
        "severity": "error",
        "status": status,
        "reason": reason,
        "params": {"file": file},
        "actual": {"stage": "syntax", "diagnostics": [_FOUND], "diagnostic_count": 1},
        **more,
    }


async def _verdict(*rows: dict, repaired=(_FILE,)):
    """A play's repair at the verifier: the play carries no typed criterion of its own."""
    return await verify_patched_artifacts(
        [],
        [{"name": name, "content": "return {}\n"} for name in repaired],
        workspace_files={},
        agent_checks=({"environment": "agent:dev", "checks": list(rows)},),
        repaired=list(repaired),
    )


async def test_a_repair_whose_own_script_doesnt_compile_is_rejected_with_what_was_found():
    """Bug caught: the verdict reads ``unverifiable: no_typed_criteria``, the retest decides, and
    the retest is a play on a script the repair's own compile already failed."""
    verdict = await _verdict(_row())

    assert (verdict.status, verdict.reason) == (PATCH_FAILED, REASON_REPAIRED_FILE_CHECK)
    (record,) = verdict.checks
    assert (record.check, record.status, record.executed_in) == (
        "luau_compiles",
        "failed",
        "agent:dev",
    )
    assert record.actual["diagnostics"] == [_FOUND]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(_row(status="passed", reason="ok"), id="the script compiles"),
        pytest.param(_row(status="skipped", reason="missing_tooling"), id="no Lune where it ran"),
        pytest.param(_row(status="error", reason="lune_timed_out"), id="the tool failed"),
        pytest.param(_row(severity="warning"), id="a row that doesn't block"),
        pytest.param(_row(file="src/Client/Other.luau"), id="a script the repair didn't write"),
        pytest.param(
            _row(check="undefined_names", reason="undefined names"),
            id="an injected check that doesn't hold a repair",
        ),
    ],
)
async def test_nothing_else_a_repair_ran_rejects_it_here(row):
    """Bug caught: the rule widening. A skip or a tool's own failure read as the script's; a
    file another role wrote charged to this repair (#1259); every injected check turned into a
    gate, which changes what every stack's repairs are accepted on."""
    verdict = await _verdict(row)

    assert (verdict.status, verdict.reason) == (PATCH_UNVERIFIABLE, REASON_NO_TYPED_CRITERIA)
