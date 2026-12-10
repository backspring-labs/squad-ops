"""The worker's proof covers the tools it calls, and every tool's name (#3425).

On 2026-12-04 a requalification on Studio 0.749 read play 1 passed, and then play 2 not proved:
the reset had relaunched Studio, and four tools the worker never sends (``open_cloud_invoke`` and
three ``generate_*`` tools) came back with other definitions, nothing installed. The proof
digested the whole tool list, so any launch could unprove it.

The first three tests read ``tool_check``, the one place the digest is made. The last enters at
``RobloxStudioRunner.run`` over the stand-in StudioMCP, as a worker is handed an operation.
"""

from __future__ import annotations

import dataclasses

import pytest

from adapters.remote_execution.game_dev_roblox_studio.session import (
    CALLED_TOOLS,
    READ_ONLY_TOOLS,
    StudioMcpSession,
    tool_check,
)
from squadops.remote_execution.models import OperationStatus
from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
    PROVED,
    _played,
    _request,
    _runner,
)
from tests.unit.remote_execution.test_roblox_studio_read_side import _tools

#: A tool Studio offers that the worker never sends, as Studio 0.749 lists one.
_UNCALLED = {
    "name": "generate_mesh",
    "description": "Generates a textured mesh.",
    "annotations": {},
}


def _digest(tools) -> str:
    return tool_check(tools, frozenset()).schema_digest


def test_a_tool_the_worker_never_calls_changing_leaves_the_proof_where_it_was():
    """Bug caught: a Studio relaunch that rewrites an unused tool's description unproving the
    worker, so a requalification can't pass across its own reset."""
    before = [*_tools(), _UNCALLED]
    after = [*_tools(), {**_UNCALLED, "description": "Generates a mesh, reworded at launch."}]

    assert "generate_mesh" not in CALLED_TOOLS
    assert _digest(after) == _digest(before)
    # Which tool changed is still named, for the record.
    changed = dict(tool_check(after, frozenset()).digests)["generate_mesh"]
    assert changed != dict(tool_check(before, frozenset()).digests)["generate_mesh"]


def test_a_tool_the_worker_calls_changing_moves_the_proof():
    """Bug caught: a change to a tool the worker sends (its input's shape, its read-only mark)
    passing under the old proof."""
    tools = _tools()
    changed = [
        {**t, "description": "now takes an ordered list of actions"}
        if t["name"] == "user_keyboard_input"
        else t
        for t in tools
    ]

    assert _digest(changed) != _digest(tools)


def test_a_tool_added_or_removed_moves_the_proof():
    """Bug caught: a tool appearing or disappearing read as no change, since only the called
    tools' definitions are hashed whole."""
    tools = [*_tools(), _UNCALLED]

    assert _digest([*tools, {"name": "new_tool", "annotations": {}}]) != _digest(tools)
    assert _digest(_tools()) != _digest(tools)


async def test_a_play_runs_after_studio_rewrites_a_tool_it_never_calls(tmp_path):
    """The wiring, entered at the runner. Bug caught: the claim-time check refusing a play as not
    proved because an unused tool's description moved between the proof and the play."""
    proved_tools = [*_tools(), _UNCALLED]
    live_tools = [*_tools(), {**_UNCALLED, "description": "Reworded at this launch."}]
    check = tool_check(proved_tools, frozenset())
    proved = dataclasses.replace(PROVED, studio_tools=f"{check.count}:{check.schema_digest}")

    result = await _runner(_played(tmp_path, tools=live_tools), proved_on=proved).run(_request())

    assert result.status is OperationStatus.COMPLETED, result.reason


def test_a_session_that_could_send_a_tool_the_proof_doesnt_cover_is_refused():
    """The Spark lane's review of #3427. Bug caught: a tool given a send path (as screen_capture
    once was) while CALLED_TOOLS isn't updated, so it goes out under a pin that never read its
    definition. The set is the one place a sendable tool is named."""
    with pytest.raises(ValueError, match="http_get would be sent under a proof"):
        StudioMcpSession(["x"], allowed=READ_ONLY_TOOLS | {"http_get"})

    StudioMcpSession(["x"], allowed=READ_ONLY_TOOLS)  # every default tool is covered
