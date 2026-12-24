"""Campaign commands (SIP-0109 §13, #1799): what each command sends, and how a refusal ends."""

from __future__ import annotations

import hashlib
import json
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from squadops.cli import exit_codes
from squadops.cli.client import CLIError
from squadops.cli.main import app

runner = CliRunner()

_RESULT = {
    "campaign": {"campaign_id": "cmp_1", "state": "paused"},
    "entry": {"operation": "pause", "prior_state": "building", "next_state": "paused"},
    "replayed": False,
    "cancelled_cycles": [],
}


def _client(**returns):
    mock = MagicMock()
    for method, value in returns.items():
        getattr(mock, method).return_value = value
    return mock


@patch("squadops.cli.commands.campaigns._get_client")
def test_delegate_posts_the_owners_grant_with_where_it_came_from(get_client):
    """SIP-0115 Q41. Bugs caught: the command posting to another route, or the conversation's link
    not reaching the row."""
    client = _client(post=_RESULT)
    get_client.return_value = client

    result = runner.invoke(
        app,
        ["campaigns", "delegate", "cmp_a", "--reason", "the owner approved it"]
        + ["--source-ref", "https://chat.example.invalid/t/7", "--idempotency-key", "k-1"],
    )

    assert result.exit_code == 0, result.output
    assert client.post.call_args.args[0] == "/api/v1/campaigns/cmp_a/goal-delegation"
    assert client.post.call_args.kwargs["json"] == {
        "reason": "the owner approved it",
        "idempotency_key": "k-1",
        "source_ref": "https://chat.example.invalid/t/7",
    }


@patch("squadops.cli.commands.campaigns._get_client")
def test_dismiss_contribution_posts_the_owners_reason_and_needs_one(get_client):
    """SIP-0109 §24dg. Bugs caught: the command posting to another route, a key minted per retry
    when one was given, or a dismissal sent with no reason."""
    client = _client(post=_RESULT)
    get_client.return_value = client

    result = runner.invoke(
        app,
        ["campaigns", "dismiss-contribution", "cmp_a", "--reason", "the owner refused it"]
        + ["--idempotency-key", "k-1"],
    )
    missing = runner.invoke(app, ["campaigns", "dismiss-contribution", "cmp_a"])

    assert result.exit_code == 0, result.output
    assert client.post.call_args.args[0] == "/api/v1/campaigns/cmp_a/contribution-dismissal"
    assert client.post.call_args.kwargs["json"] == {
        "reason": "the owner refused it",
        "idempotency_key": "k-1",
    }
    assert missing.exit_code != 0
    assert client.post.call_count == 1


@patch("squadops.cli.commands.campaigns._get_client")
def test_a_control_command_sends_its_reason_key_and_expected_state(get_client):
    """Bug caught: the key or the expected state dropped on the way, so a retry acts twice or
    a stale operation applies."""
    client = _client(post=_RESULT)
    get_client.return_value = client

    result = runner.invoke(
        app,
        [
            "campaigns",
            "pause",
            "cmp_1",
            "--reason",
            "watching",
            "--idempotency-key",
            "k-7",
            "--expected-state",
            "building",
        ],
    )

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/campaigns/cmp_1/pause",
        json={"reason": "watching", "idempotency_key": "k-7", "expected_state": "building"},
    )
    assert "building → paused" in result.output and "k-7" in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_start_names_the_cycle_it_launched(get_client):
    """Bug caught: a start that reports the campaign moved but not which cycle it launched —
    the one thing the owner next watches. And (SIP-0113 §10l) a start sent with the short
    timeout: a repository-backed start evaluates its record's commit before it answers, so the CLI
    would report a timeout for a start that is still running. Only the start waits long: the pause
    above is sent without one."""
    client = _client(
        post={
            **_RESULT,
            "campaign": {"campaign_id": "cmp_1", "state": "calibrating"},
            "entry": {"operation": "start", "prior_state": "draft", "next_state": "calibrating"},
            "launched_cycles": ["cyc_cal000000001"],
        }
    )
    client.long_timeout = 1800
    get_client.return_value = client

    result = runner.invoke(
        app, ["campaigns", "start", "cmp_1", "--reason", "go", "--idempotency-key", "k-1"]
    )

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/campaigns/cmp_1/start",
        json={"reason": "go", "idempotency_key": "k-1"},
        timeout=1800,
    )
    assert "launched cycles: cyc_cal000000001" in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_a_start_whose_launch_was_refused_says_the_campaign_is_escalated_and_why(get_client):
    """#2621. Bug caught: a start that printed only its own row (`draft → calibrating`) while the
    launch it wrote was refused and the campaign escalated, so the operator walks away from a
    campaign waiting on the owner."""
    client = _client(
        post={
            **_RESULT,
            "campaign": {"campaign_id": "cmp_1", "state": "escalated"},
            "entry": {"operation": "start", "prior_state": "draft", "next_state": "calibrating"},
            "launched_cycles": [],
            "refused_launch": {"reason": "STALE_SOURCE_PRECONDITION: reconcile it first"},
        }
    )
    get_client.return_value = client

    result = runner.invoke(app, ["campaigns", "start", "cmp_1", "--reason", "go"])

    assert result.exit_code == 0, result.output
    assert "launch refused, cmp_1 is escalated: STALE_SOURCE_PRECONDITION" in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_a_key_is_minted_and_printed_when_none_is_given(get_client):
    """A retry can resend what was printed. Bug caught: no key sent, or one the user never sees."""
    client = _client(post=_RESULT)
    get_client.return_value = client

    result = runner.invoke(app, ["campaigns", "abort", "cmp_1", "--reason", "stop"])

    key = client.post.call_args.kwargs["json"]["idempotency_key"]
    assert key.startswith("cli-") and key in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_create_sends_the_files_spec_with_the_reason_and_key(get_client, tmp_path):
    client = _client(post={**_RESULT, "entry": {**_RESULT["entry"], "operation": "create"}})
    get_client.return_value = client
    spec = tmp_path / "campaign.yaml"
    spec.write_bytes(
        b"project_id: group_run\nobjective: {statement: s, measurement: m}\npolicy: {max_cycles: 6}\n"
    )

    result = runner.invoke(
        app, ["campaigns", "create", "-f", str(spec), "--reason", "r", "--idempotency-key", "k"]
    )

    assert result.exit_code == 0, result.output
    assert client.post.call_args.kwargs["json"] == {
        "project_id": "group_run",
        "objective": {"statement": "s", "measurement": "m"},
        "policy": {"max_cycles": 6},
        "reason": "r",
        "idempotency_key": "k",
        # #1954: the bytes the campaign was made from, so its creation row names this file.
        "definition": {
            "path": str(spec),
            "sha256": hashlib.sha256(spec.read_bytes()).hexdigest(),
        },
    }


@patch("squadops.cli.commands.campaigns._get_client")
def test_create_with_validate_only_sends_the_same_body_to_the_check(get_client, tmp_path):
    """SIP-0109 §24fj. Bugs caught: the flag dropped, so a check creates the campaign; the check
    sent another body than the creation it answers for; or the reading not shown, so a field left
    at its default goes unseen."""
    reading = {
        "project_id": "group_run",
        "objective": {"statement": "s"},
        "policy": {"max_cycles": 6, "unattended_resume": []},
    }
    client = _client(post=reading)
    get_client.return_value = client
    spec = tmp_path / "campaign.yaml"
    spec.write_bytes(b"project_id: group_run\nobjective: {statement: s}\npolicy: {max_cycles: 6}\n")
    create = ["campaigns", "create", "-f", str(spec), "--reason", "r", "--idempotency-key", "k"]

    checked = runner.invoke(app, [*create, "--validate-only"])
    as_json = runner.invoke(app, ["--format", "json", *create, "--validate-only"])
    client.post.return_value = _RESULT
    runner.invoke(app, create)

    assert checked.exit_code == 0, checked.output
    assert "nothing was stored" in checked.output
    assert '"unattended_resume": []' in " ".join(checked.output.split())
    assert json.loads(as_json.output) == reading
    checks, creation = client.post.call_args_list[:2], client.post.call_args_list[2]
    assert [call.args[0] for call in checks] == ["/api/v1/campaigns/validate"] * 2
    assert creation.args[0] == "/api/v1/campaigns"
    assert checks[0].kwargs["json"] == creation.kwargs["json"]


@patch("squadops.cli.commands.campaigns._get_client")
def test_a_refused_check_says_why_and_exits_as_the_creation_would(get_client, tmp_path):
    """Bug caught: a refused definition read as a pass by a script that reads the exit code."""
    client = MagicMock()
    client.post.side_effect = CLIError(
        "Error: validation failed — policy.max_cycles: Field required", exit_codes.VALIDATION_ERROR
    )
    get_client.return_value = client
    spec = tmp_path / "campaign.yaml"
    spec.write_bytes(b"project_id: group_run\n")

    result = runner.invoke(
        app, ["campaigns", "create", "-f", str(spec), "--reason", "r", "--validate-only"]
    )

    assert result.exit_code == exit_codes.VALIDATION_ERROR
    assert "policy.max_cycles: Field required" in result.output
    assert "nothing was stored" not in result.output


@pytest.mark.parametrize("text", ["", "- project_id: group_run\n", "just words\n"])
def test_a_file_that_holds_no_definition_is_refused_before_the_api_is_called(tmp_path, text):
    """Bug caught: an empty file, or a list, ending in a traceback."""
    spec = tmp_path / "campaign.yaml"
    spec.write_text(text)

    result = runner.invoke(app, ["campaigns", "create", "-f", str(spec), "--reason", "r"])

    assert result.exit_code == 2
    # The refusal starts with the file's path, and the console wraps at 80 columns. A long
    # temporary directory, as macOS's is under a parallel worker, breaks the line inside the phrase.
    assert "is not a definition" in " ".join(result.output.split())


@patch("squadops.cli.commands.campaigns._get_client")
def test_a_refusal_exits_with_the_conflict_code(get_client):
    client = MagicMock()
    client.post.side_effect = CLIError("refused: stale_state", exit_codes.CONFLICT)
    get_client.return_value = client

    result = runner.invoke(app, ["campaigns", "resume", "cmp_1", "--reason", "go"])

    assert result.exit_code == exit_codes.CONFLICT
    assert "stale_state" in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_a_operator_resume_not_delegated_prints_its_reason_not_an_auth_failure(get_client):
    """SIP-0109 §24da: the refused resume is a 403, which the client reads as "authentication
    failed". Bug caught: the operator told its login failed when the campaign's declaration refused
    it, with the recorded reason and row nowhere on the screen."""
    client = MagicMock()
    client.post.side_effect = CLIError(
        "Error: authentication failed — x",
        exit_codes.AUTH_ERROR,
        detail={
            "entry_id": "ent_9",
            "refusal": "resume_not_delegated",
            "why": "the campaign's unattended_resume ['plan_gate'] does not declare launch_blocked",
        },
    )
    get_client.return_value = client

    result = runner.invoke(app, ["campaigns", "resume", "cmp_1", "--reason", "overnight"])

    assert result.exit_code == exit_codes.AUTH_ERROR
    assert "resume not delegated (recorded as ent_9)" in result.output
    assert "does not declare launch_blocked" in result.output
    assert "authentication failed" not in result.output


_REFUSED_ROW = {
    "seq": 2,
    "committed_at": "t",
    "operation": "pause",
    "outcome": "refused",
    "refusal": "conflicting_idempotency_key",
    "prior_state": "building",
    "next_state": "building",
    "actor": "ripley",
    "actor_role": "campaign-supervisor",
    "reason": "r",
}


@patch("squadops.cli.commands.campaigns._get_client")
def test_the_log_shows_refusals_with_their_reason(get_client):
    """Bug caught: a refused row shown as a bare outcome, so the reader cannot tell a conflict
    from a stale state."""
    from squadops.cli.commands.campaigns import _log_rows

    get_client.return_value = _client(get=[_REFUSED_ROW])

    result = runner.invoke(app, ["--json", "campaigns", "log", "cmp_1"])

    assert json.loads(result.output)[0]["refusal"] == "conflicting_idempotency_key"
    assert _log_rows([_REFUSED_ROW])[0][3] == "refused (conflicting_idempotency_key)"


def test_create_with_an_unreadable_file_exits_without_calling_the_api(tmp_path):
    result = runner.invoke(
        app, ["campaigns", "create", "-f", str(tmp_path / "missing.yaml"), "--reason", "r"]
    )
    assert result.exit_code == 2
    assert "cannot read" in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_classify_sends_the_version_and_its_classification(get_client):
    """Bug caught: the version dropped on the way, so a classification lands on the proposal
    rather than the version that went wrong (§9.4 keeps one record per version)."""
    client = _client(post=_RESULT)
    get_client.return_value = client

    result = runner.invoke(
        app,
        [
            "campaigns",
            "classify",
            "cmp_1",
            "--proposal",
            "prop_cap",
            "--version",
            "2",
            "--as",
            "scope_too_large",
            "--reason",
            "three views",
            "--idempotency-key",
            "k-9",
        ],
    )

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/campaigns/cmp_1/classifications",
        json={
            "proposal_id": "prop_cap",
            "version": 2,
            "classification": "scope_too_large",
            "reason": "three views",
            "idempotency_key": "k-9",
        },
    )


@patch("squadops.cli.commands.campaigns._get_client")
def test_resume_names_the_owners_action_only_when_given(get_client):
    """#1866: an escalated campaign resumes only on a named action, so a CLI that cannot send
    one leaves the owner no way to move it. Bugs caught: the action dropped on the way; or an
    action sent for a plain resume, which the API would refuse against the held one."""
    client = _client(post={**_RESULT, "entry": {**_RESULT["entry"], "operation": "resume"}})
    get_client.return_value = client
    base = ["campaigns", "resume", "cmp_1", "--reason", "rule", "--idempotency-key", "k-9"]

    named = runner.invoke(app, [*base, "--action", "abandon_and_propose"])
    plain = runner.invoke(app, base)

    assert (named.exit_code, plain.exit_code) == (0, 0), named.output + plain.output
    sent = [c.kwargs["json"] for c in client.post.call_args_list]
    assert sent == [
        {"reason": "rule", "idempotency_key": "k-9", "action": "abandon_and_propose"},
        {"reason": "rule", "idempotency_key": "k-9"},
    ]


@patch("squadops.cli.commands.campaigns._get_client")
def test_the_lease_commands_send_the_hold_and_its_return_to_their_routes(get_client):
    """SIP-0109 §9.3 (#1802). Bugs caught: the hold's length dropped (the API would refuse a
    lease with no expiry, so the supervisor could not take the box from the CLI), or a release
    sent to the acquire route, which would renew the lease instead of returning it."""
    lease = {
        "holder": "supervisor",
        "held_by": "operator",
        "campaign_id": "cmp_1",
        "acquired_at": "2026-10-03T14:00:00Z",
        "expires_at": "2026-10-03T14:15:00Z",
        "supervisor_holds": True,
    }
    client = _client(post={"entry": _RESULT["entry"], "replayed": False, "lease": lease})
    get_client.return_value = client

    took = runner.invoke(
        app,
        [
            "campaigns",
            "lease",
            "acquire",
            "cmp_1",
            "--expires-in",
            "900",
            "--reason",
            "gate",
            "--idempotency-key",
            "k-1",
        ],
    )
    gave = runner.invoke(
        app,
        ["campaigns", "lease", "release", "cmp_1", "--reason", "done", "--idempotency-key", "k-2"],
    )

    assert (took.exit_code, gave.exit_code) == (0, 0), took.output + gave.output
    assert [(c.args[0], c.kwargs["json"]) for c in client.post.call_args_list] == [
        (
            "/api/v1/campaigns/cmp_1/lease",
            {"reason": "gate", "idempotency_key": "k-1", "expires_in_s": 900},
        ),
        ("/api/v1/campaigns/cmp_1/lease/release", {"reason": "done", "idempotency_key": "k-2"}),
    ]
    assert "holds the box" in took.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_show_names_the_definition_its_creation_row_records(get_client):
    """#1954. Bug caught: the record kept but never shown, so the operator still reconciles."""
    client = MagicMock()
    client.get.side_effect = [
        {"campaign_id": "cmp_1", "state": "draft", "objective": {}, "policy": {}},
        [
            {
                "operation": "create",
                "binding": {"definition": {"path": "s.yaml", "sha256": "f" * 64}},
            }
        ],
    ]
    get_client.return_value = client

    result = runner.invoke(app, ["--format", "json", "campaigns", "show", "cmp_1"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["definition"] == {"path": "s.yaml", "sha256": "f" * 64}


_SUBMITTED = {
    "binding": {
        "proposal_id": "prop_cap",
        "version": 2,
        "content_hash": "h",
        "baseline_tree": "sha-accepted",
    },
    "cycle_id": "cyc_inc",
    "run_id": "run_prop",
}


@pytest.mark.parametrize(
    ("answered", "shown"),
    [
        (
            {"proposal": {**_SUBMITTED, "gaps": ["G1", "G2"]}},
            "prop_cap v2, from run run_prop of cycle cyc_inc; declares gaps: G1, G2",
        ),
        (
            {"proposal": {**_SUBMITTED, "gaps": []}},
            "prop_cap v2, from run run_prop of cycle cyc_inc; declares gaps: none",
        ),
        ({"proposal": None}, "none submitted"),
        ({}, "not answered: this runtime was built before SIP-0109 §24fm"),
    ],
    ids=["two-gaps", "no-gap", "nothing-submitted", "a-runtime-built-before-it"],
)
@patch("squadops.cli.commands.campaigns._get_client")
def test_show_names_the_gaps_an_approval_accepts_by_id(get_client, answered, shown):
    """SIP-0109 §24fm (#3801). Bugs caught: a person ruling by the CLI still opening the YAML
    to find the ids ``--accept-gap`` takes; and a runtime that doesn't answer the key read as a
    Campaign with nothing at its gate."""
    client = MagicMock()
    client.get.side_effect = [
        {"campaign_id": "cmp_1", "state": "awaiting_ruling", "objective": {}, "policy": {}}
        | answered,
        [],
    ]
    get_client.return_value = client

    result = runner.invoke(app, ["-q", "campaigns", "show", "cmp_1"])

    assert result.exit_code == 0, result.output
    lines = dict(line.split("\t", 1) for line in result.output.splitlines() if "\t" in line)
    assert lines["proposal"] == shown


@patch("squadops.cli.commands.campaigns._get_client")
def test_answer_sends_the_answer_to_the_escalations_own_route(get_client):
    """SIP-0109 §24bm. Bugs caught: the answer posted to the campaign rather than to the
    escalation it answers; an answer sent with no decision id, so one text stands for every
    question the escalation asked."""
    client = _client(post=_RESULT)
    get_client.return_value = client

    result = runner.invoke(
        app,
        [
            "campaigns",
            "answer",
            "cmp_1",
            "esc_0123456789ab",
            "--answer",
            "list-ordering=insertion order",
            "--answer",
            "run-paging=no paging",
            "--reason",
            "late",
        ],
    )
    unnamed = runner.invoke(
        app,
        [
            "campaigns",
            "answer",
            "cmp_1",
            "esc_0123456789ab",
            "--answer",
            "insertion order",
            "--reason",
            "late",
        ],
    )

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/campaigns/cmp_1/escalations/esc_0123456789ab/answer",
        json={
            "answers": {"list-ordering": "insertion order", "run-paging": "no paging"},
            "reason": "late",
        },
    )
    assert unnamed.exit_code == 2


@patch("squadops.cli.commands.campaigns._get_client")
def test_answer_as_agent_says_an_agent_gave_it(get_client):
    """#2305, as `runs gate --as-agent` does (#812). Bug caught: an agent answering with the
    owner's credentials and recorded as the owner, the flag accepted and never sent."""
    client = _client(post=_RESULT)
    get_client.return_value = client
    args = ["campaigns", "answer", "cmp_1", "esc_0123456789ab", "--answer", "a=b", "--reason", "r"]

    result = runner.invoke(app, [*args, "--as-agent"])

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/campaigns/cmp_1/escalations/esc_0123456789ab/answer",
        json={"answers": {"a": "b"}, "reason": "r", "answered_by_kind": "agent"},
    )


@patch("squadops.cli.commands.campaigns._get_client")
def test_escalations_lists_each_ones_state_failed_conditions_and_late_answer(get_client):
    listed = [
        {
            "escalation_id": "esc_0123456789ab",
            "state": "expired",
            "run_id": "run_f",
            "failed": [{"condition": "no_open_question", "reading": "1 open: which order?"}],
            "questions": ["which order?"],
            "answers": {},
        },
        {
            "escalation_id": "esc_ba9876543210",
            "state": "expired",
            "run_id": "run_g",
            "failed": [{"condition": "no_open_question", "reading": "1 open: which order?"}],
            "questions": ["which order?"],
            "answers": {"list-ordering": "insertion order"},
        },
    ]
    get_client.return_value = _client(get=listed)

    with patch("squadops.cli.commands.campaigns.print_table") as table:
        result = runner.invoke(app, ["campaigns", "escalations", "cmp_1"])

    assert result.exit_code == 0, result.output
    headers, rows = table.call_args.args
    assert headers == ["Escalation", "Kind", "State", "Run", "Failed", "Questions", "Late answer"]
    assert rows == [
        [
            "esc_0123456789ab",
            "plan_review",
            "expired",
            "run_f",
            "no_open_question",
            "which order?",
            "—",
        ],
        [
            "esc_ba9876543210",
            "plan_review",
            "expired",
            "run_g",
            "no_open_question",
            "which order?",
            "list-ordering: insertion order",
        ],
    ]


_PUSHED = {
    "campaign_id": "cmp_1",
    "branch": "squadops/cmp_1",
    "commit": "b" * 40,
    "lease": "a" * 40,
    "forced": True,
    "review_url": "https://forge.example.invalid/pull/7",
    "entry_id": "ctl_1",
    "replayed": False,
}


@patch("squadops.cli.commands.campaigns.gh_token", return_value="tok_invented_cli")
@patch("squadops.cli.commands.campaigns._get_client")
def test_push_review_sends_the_callers_own_token_and_says_how_it_pushed(get_client, _token):
    """SIP-0109 §24ci (b). Bugs caught: the token left off, so the deploy would need one stored;
    the token printed; the force and its lease not said, so a supervisor can't tell a rewrite."""
    client = _client(post=_PUSHED)
    get_client.return_value = client

    result = runner.invoke(
        app, ["campaigns", "push-review", "cmp_1", "--token-from-gh", "--idempotency-key", "k-1"]
    )

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/campaigns/cmp_1/review-pushes",
        json={"idempotency_key": "k-1", "token": "tok_invented_cli"},
    )
    assert f"forced with a lease on {'a' * 12}" in result.output
    assert "tok_invented_cli" not in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_push_review_without_its_own_token_sends_nothing(get_client):
    """The edge: no --token-from-gh. Bug caught: a request with no token, whose only way to
    succeed would be a token stored in the deploy, which nothing stores for this push."""
    result = runner.invoke(app, ["campaigns", "push-review", "cmp_1"])

    assert result.exit_code == 2
    assert "--token-from-gh" in result.output
    get_client.assert_not_called()


def _contributed(**overrides) -> dict:
    return {
        "contribution": {
            "campaign_id": "cmp_1", "commit": "c" * 40, "state": "pending",
            "mode": "review_request", "review_url": "https://forge.example.invalid/pull/9",
        } | overrides,
        "replayed": False,
    }  # fmt: skip


@patch("squadops.cli.commands.campaigns.gh_token", return_value="tok_invented_cli")
@patch("squadops.cli.commands.campaigns._get_client")
def test_contribute_sends_the_callers_token_and_says_where_it_opened(get_client, _token):
    """SIP-0109 §24dc. Bugs caught: the token dropped or printed; the review request's address not
    said; the short timeout on a request that runs the criteria on the product's runner."""
    client = _client(post=_contributed())
    client.long_timeout = 600
    get_client.return_value = client

    result = runner.invoke(app, ["campaigns", "contribute", "cmp_1", "--token-from-gh"])

    assert result.exit_code == 0, result.output
    client.post.assert_called_once_with(
        "/api/v1/campaigns/cmp_1/contributions", json={"token": "tok_invented_cli"}, timeout=600
    )
    assert "cmp_1: cccccccccccc, pending: https://forge.example.invalid/pull/9" in result.output
    assert "tok_invented_cli" not in result.output


@patch("squadops.cli.commands.campaigns._get_client")
def test_contribute_without_its_own_token_sends_nothing(get_client):
    """The owner's ruling: the token comes with the request. Bug caught: a request whose only way
    to succeed would be a token stored in the deploy."""
    result = runner.invoke(app, ["campaigns", "contribute", "cmp_1"])

    assert result.exit_code == 2
    assert "--token-from-gh" in result.output
    get_client.assert_not_called()


def _backlog(**overrides) -> dict:
    return {
        "campaign_id": "cmp_1", "project_id": "prj-x", "revision": 3, "reads": "current",
        "next_item": "B-2", "done": False,
        "items": [
            {"item_id": "B-1", "title": "Record", "serves": ["ER-1"], "status": "accepted",
             "label": "accepted (removed in r3)", "position": None, "proposal_id": "prop_a",
             "version": 2, "cycle_id": "cyc_a", "revision": 2, "row": None, "reason": None},
            {"item_id": "B-2", "title": "Total", "serves": ["ER-2"], "status": "pending",
             "label": "pending", "position": 1, "proposal_id": None, "version": None,
             "cycle_id": None, "revision": None, "row": None, "reason": None},
        ],
    } | overrides  # fmt: skip


@patch("squadops.cli.commands.campaigns._get_client")
def test_backlog_prints_each_item_its_label_and_the_next_item(get_client):
    """SIP-0115 §4. Bugs caught: the derived label dropped for the bare status, so an item a
    revision removed after its acceptance reads as plainly accepted; or the revision the proposal
    was bound to left out of the row."""
    get_client.return_value = _client(get=_backlog())

    with patch("squadops.cli.commands.campaigns.print_table") as table:
        result = runner.invoke(app, ["campaigns", "backlog", "cmp_1"])

    assert result.exit_code == 0, result.output
    assert "reads revision 3 (current); next item: B-2" in result.output
    headers, rows = table.call_args.args
    assert headers == ["#", "Item", "Title", "Status", "Last proposal", "Why"]
    assert rows == [
        ["—", "B-1", "Record", "accepted (removed in r3)", "prop_a v2 (r2)", "—"],
        ["1", "B-2", "Total", "pending", "—", "—"],
    ]


@pytest.mark.parametrize(
    ("stops", "detail", "why"),
    [
        (1, "garden/pruning: no cut: the branch is bare",
         "a skill stopped its last proposal run (cyc_9): garden/pruning: no cut: the branch is bare"),
        (2, None,
         "a skill stopped its last 2 proposal runs (cyc_9): the stop's line wasn't recorded"),
    ],
    ids=["one-stop-with-its-line", "two-stops-with-no-line-recorded"],
)  # fmt: skip
@patch("squadops.cli.commands.campaigns._get_client")
def test_backlog_says_why_a_pending_item_has_no_proposal_when_a_skill_stopped_it(
    get_client, stops, detail, why
):
    """SIP-0109 §24fc (#3496). Bug caught: the stops in the body and not on the table, so the
    command an operator runs still shows a refused item as one nothing has reached."""
    data = _backlog()
    data["items"][1] |= {"stops": stops, "stop_detail": detail, "stop_cycle_id": "cyc_9"}
    get_client.return_value = _client(get=data)

    with patch("squadops.cli.commands.campaigns.print_table") as table:
        result = runner.invoke(app, ["campaigns", "backlog", "cmp_1"])

    assert result.exit_code == 0, result.output
    _headers, rows = table.call_args.args
    assert rows[1] == ["1", "B-2", "Total", "pending", "—", why]
    assert rows[0][-1] == "—"


@patch("squadops.cli.commands.campaigns._get_client")
def test_backlog_on_a_campaign_with_no_goal_set_exits_with_the_routes_error(get_client):
    """The edge: the route's 404. Bug caught: the CLI printing an empty table, which reads as a
    backlog with nothing left."""
    client = _client()
    client.get.side_effect = CLIError("campaign cmp_1 names no goal set", exit_codes.NOT_FOUND)
    get_client.return_value = client

    result = runner.invoke(app, ["campaigns", "backlog", "cmp_1"])

    assert result.exit_code == exit_codes.NOT_FOUND
    assert "names no goal set" in result.output
