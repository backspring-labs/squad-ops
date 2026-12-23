"""``squadops box lease show`` (SIP-0109 §24dw, #3536): what an operator reads before taking the box, or
when a run waits."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from squadops.cli.main import app

HELD = {
    "agent_id": "dev-a",
    "owner_type": "cycle",
    "owner_ref": "run_1",
    "run": {"project_id": "app", "cycle_id": "cyc_1", "status": "failed"},
    "acquired_at": "2026-12-23T08:00:00Z",
}


@pytest.mark.parametrize(
    ("answer", "said", "not_said"),
    [
        (
            {
                "focus_leases": [
                    HELD,
                    HELD | {"agent_id": "qa-a", "owner_type": "duty", "run": None},
                ]
            },
            ["2 agents are held", "dev-a", "cycle run_1", "app cyc_1", "failed", "qa-a"],
            ["no agent"],
        ),
        ({"focus_leases": []}, ["no agent is held"], []),
        ({"focus_leases": None}, ["doesn't say which agents are held"], ["no agent"]),
        ({}, ["doesn't say which agents are held"], ["no agent"]),
    ],
    ids=["held by a run and a duty", "none held", "no database", "a runtime from before the field"],
)
@patch("squadops.cli.commands.box._get_client")
def test_show_says_which_agents_are_held_and_by_what(get_client, answer, said, not_said):
    """Bugs caught: the box read as free while a run holds its agents, and an answer that says
    nothing of them read as none held, or ending in a traceback."""
    get_client.return_value = MagicMock(
        get=MagicMock(return_value={"lease": None, "log": [], **answer})
    )

    result = CliRunner(env={"COLUMNS": "200"}).invoke(app, ["box", "lease", "show"])

    assert result.exit_code == 0, result.output
    assert [x for x in said if x not in result.output] == []
    assert [x for x in not_said if x in result.output] == []
