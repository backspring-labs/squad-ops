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


FREE = {
    "holder": "squad", "held_by": "squadops", "campaign_id": None, "acquired_at": "2026-12-25T09:00:00Z",
    "expires_at": None, "supervisor_holds": False, "operator_holds": False,
}  # fmt: skip
DEPLOYS = FREE | {
    "holder": "deploy", "held_by": "svc", "deploy_holds": True, "deploy_id": "deploy-7",
    "overdue_at": "2026-12-25T10:00:00Z", "overdue": False, "confirmed_at": "2026-12-25T09:00:01Z",
}  # fmt: skip


@pytest.mark.parametrize(
    ("lease", "said"),
    [
        (
            DEPLOYS,
            "the deploy deploy-7 holds the box since 2026-12-25T09:00:00Z, until the deploy service "
            "gives it back; overdue from 2026-12-25T10:00:00Z",
        ),
        (
            DEPLOYS | {"overdue": True},
            "the deploy deploy-7 holds the box since 2026-12-25T09:00:00Z, until the deploy service "
            "gives it back; its recovery is overdue since 2026-12-25T10:00:00Z",
        ),
        (
            DEPLOYS | {"confirmed_at": None},
            "gives it back; overdue from 2026-12-25T10:00:00Z; not confirmed, so the deploy has "
            "changed nothing",
        ),
        (FREE, None),
    ],
    ids=["in its time", "overdue", "provisional", "a runtime from before the field"],
)
@pytest.mark.parametrize(
    "command", [["box", "lease", "show"], ["campaigns", "lease", "show", "cmp_a"]]
)
def test_every_reading_of_the_lease_says_that_a_deploy_holds_it(command, lease, said):
    """§24fu (#3532). Bugs caught: a box a deploy holds read as free to take, or as held ``until
    None``; the campaign's reading of the same lease saying that a deploy, or the squad, doesn't hold
    it; and a hold nobody confirmed read as one that a deploy works under."""
    row = {
        "seq": 3, "operation": "acquire", "outcome": "refused", "refusal": "run_in_flight",
        "deploy_id": "deploy-6", "actor": "svc", "committed_at": "2026-12-25T08:00:00Z",
        "reason": "an earlier try",
    }  # fmt: skip
    answer = lease if command[0] == "campaigns" else {"lease": lease, "log": []}
    if said and command[0] == "box":
        answer["deploy_hold_log"] = [row]
    client = MagicMock(get=MagicMock(return_value=answer))
    module = "box" if command[0] == "box" else "campaigns"

    with patch(f"squadops.cli.commands.{module}._get_client", return_value=client):
        result = CliRunner(env={"COLUMNS": "300"}).invoke(app, command)

    assert result.exit_code == 0, result.output
    printed = " ".join(result.output.split())
    assert ("the deploy" in printed) is (said is not None)
    assert "None" not in printed
    if said is None:
        assert "the squad holds the box" in printed
    else:
        assert said in printed
        assert ("not confirmed" in printed) is (lease["confirmed_at"] is None)
        shown = [w in printed for w in ("deploy-6", "refused (run_in_flight)", "an earlier try")]
        assert shown == [command[0] == "box"] * 3


@pytest.mark.parametrize(
    ("answer", "said", "not_said"),
    [
        (
            {
                "engineering_session": {
                    "session_id": "ses-7", "holder": "a builder",
                    "opened_at": "2026-12-29T09:00:00Z", "ends_at": "2026-12-29T12:00:00Z",
                },
                "engineering_session_log": [
                    {
                        "seq": 3, "operation": "open", "outcome": "refused", "session_id": "ses-8",
                        "refusal": "session_open", "actor": "host", "reason": "a second try",
                        "committed_at": "2026-12-29T10:00:00Z",
                    }
                ],
            },
            [
                "the squad holds the box",
                "the engineering session ses-7 is open: a builder since 2026-12-29T09:00:00Z, until "
                "2026-12-29T12:00:00Z at the latest",
                "ses-8", "refused (session_open)", "a second try",
            ],
            [],
        ),
        (
            {"engineering_session": None, "engineering_session_log": []},
            ["the squad holds the box"],
            ["engineering session"],
        ),
        ({}, ["the squad holds the box"], ["engineering session"]),
    ],
    ids=["one open", "none open", "a runtime from before the field"],
)  # fmt: skip
@patch("squadops.cli.commands.box._get_client")
def test_show_says_which_engineering_session_is_open_and_until_when(
    get_client, answer, said, not_said
):
    """§24fx (#3913). Bugs caught: an operator who can't see why a counted Campaign waits; a session
    told as a holder of the box, which ordinary work would then seem to wait for; and a traceback
    against a runtime that keeps none."""
    get_client.return_value = MagicMock(
        get=MagicMock(return_value={"lease": FREE, "log": [], "focus_leases": [], **answer})
    )

    result = CliRunner(env={"COLUMNS": "300"}).invoke(app, ["box", "lease", "show"])

    assert result.exit_code == 0, result.output
    printed = " ".join(result.output.split())
    assert [x for x in said if x not in printed] == []
    assert [x for x in not_said if x in printed] == []


@patch("squadops.cli.commands.box._get_client")
def test_the_owner_releases_a_deploys_hold_by_naming_the_deploy(get_client):
    """SIP-0119 §3.5. Bug caught: a release sent to the operator's lease, which a deploy's hold isn't."""
    post = MagicMock(
        return_value={"replayed": False, "entry": {"operation": "release"}, "lease": FREE}
    )
    get_client.return_value = MagicMock(post=post)
    args = ["box", "deploy-hold", "release", "dpl_1", "--reason", "recovered by hand"]

    result = CliRunner().invoke(app, [*args, "--idempotency-key", "k-1"])

    assert result.exit_code == 0, result.output
    assert "release applied (key k-1)" in result.output
    path, body = post.call_args.args[0], post.call_args.kwargs["json"]
    assert path == "/api/v1/box/deploy-hold/release"
    assert body == {"deploy_id": "dpl_1", "reason": "recovered by hand", "idempotency_key": "k-1"}
