"""What the deploy service makes of the revision's own scripts and of the runtime's answers
(SIP-0119 §3.5, §3.6)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from adapters.deploy.compose_host import ComposeHost, rows_printed
from adapters.deploy.factory import own_directory
from adapters.deploy.runtime import RuntimeClient
from adapters.deploy.shell import Shell
from squadops.deploy.models import Caller
from squadops.deploy.readings import CheckRow
from squadops.ports.deploy import DeployHostError, RuntimeUnreachable
from tests.unit.deploy.world import VERIFIER

_NOW = datetime(2026, 12, 26, 1, 2, 3, tzinfo=UTC)


def test_the_loaded_checks_rows_are_read_as_their_script_prints_them():
    printed = (
        "ok   #1956 squadops-runtime-api: the vault: its index\n"
        "FAIL #7 squadops-max: loads — printed '1', expected '2'\n"
        "skip #8 squadops-sandbox-service: its limits — sandbox-service does not run\n"
        "1 loaded, 1 not, 1 skipped\n"
        "FAIL deploy record: a service was rebuilt after the record: max\n"
    )
    assert rows_printed(printed) == (
        CheckRow("1956", True, "squadops-runtime-api: the vault: its index"),
        CheckRow("7", False, "squadops-max: loads — printed '1', expected '2'"),
        CheckRow("8", None, "squadops-sandbox-service: its limits — sandbox-service does not run"),
        CheckRow("deploy record", False, "a service was rebuilt after the record: max"),
    )
    assert rows_printed("Traceback (most recent call last):\n") == ()


def test_a_directory_somebody_else_may_enter_isnt_taken(tmp_path):
    made = tmp_path / "a" / "state"
    own_directory(made)
    own_directory(made)
    assert made.stat().st_mode & 0o777 == 0o700
    made.chmod(0o750)
    with pytest.raises(PermissionError, match="isn't this account's alone"):
        own_directory(made)


def test_a_script_is_given_each_word_whole_and_no_shell_reads_it(tmp_path):
    """The service lets nothing like this through. Bug caught: a script's words put together into one
    command, which a shell takes apart again."""
    script = tmp_path / "scripts/dev/ops/record_deploy.sh"
    script.parent.mkdir(parents=True)
    script.write_text('#!/bin/sh\nprintf "<%s>\\n" "$#" "$1" "$SOURCE_HASH" > said.txt\n')
    script.chmod(0o755)
    host = ComposeHost(
        shell=Shell(lambda: ()),
        deploy=tmp_path,
        clone=tmp_path,
        logs=tmp_path / "logs",
        bootstrap_profile="none",
        **dict.fromkeys(
            ("revisions", "containers", "database", "runtime", "environment", "rehearsal")
        ),
    )

    host.write_runtime_record("dpl-1; touch planted", "`touch a`")

    assert (tmp_path / "said.txt").read_text().splitlines() == [
        "<1>",
        "<rolled back to `touch a` (dpl-1; touch planted)>",
        "<`touch a`>",
    ]
    assert {p.name for p in tmp_path.iterdir()} == {"scripts", "logs", "said.txt"}


class Answers:
    """The runtime and the realm, by path: a status and a body, or an exception."""

    def __init__(self, **paths) -> None:
        self.paths = {"/token": (200, {"access_token": "t", "expires_in": 300})}
        self.paths |= {"/" + k.replace("__", "/").replace("_", "-"): v for k, v in paths.items()}
        self.asked: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        answer = self.paths[request.url.path]
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer[0], json=answer[1])

    def client(self) -> RuntimeClient:
        return RuntimeClient(
            base_url="http://runtime",
            token_url="http://realm/token",
            client_id="the-service",
            client_secret=lambda: "its-secret",
            transport=httpx.MockTransport(self),
        )


def _hold(client: RuntimeClient):
    return client.take_hold("dep-1", overdue_at=_NOW, reason="a deploy", supersedes=None)


def test_a_refused_hold_says_who_has_the_box():
    """The body is the runtime's own, as ``test_deploy_hold_routes.py`` holds it to."""
    details = {"seq": 4, "refusal": "run_in_flight", "reasons": ["run r-1"]}
    body = {
        "detail": {"error": {"code": "DEPLOY_HOLD_REFUSED", "message": "m", "details": details}}
    }
    answers = Answers(api__v1__box__deploy_hold=(409, body))
    said = _hold(answers.client())
    assert (said.taken, said.refusal, said.reasons) == (False, "run_in_flight", ("run r-1",))


@pytest.mark.parametrize(
    "answer", [(500, {}), (503, {}), httpx.ConnectError("no"), httpx.ReadTimeout("slow")]
)
def test_a_runtime_that_doesnt_answer_is_told_from_one_that_refuses(answer):
    """The rollback goes round a runtime that is down, and never round one that says no."""
    with pytest.raises(RuntimeUnreachable):
        _hold(Answers(api__v1__box__deploy_hold=answer).client())
    with pytest.raises(DeployHostError) as refused:
        _hold(Answers(api__v1__box__deploy_hold=(403, {})).client())
    assert not isinstance(refused.value, RuntimeUnreachable)


def test_a_realm_that_gives_no_token_never_shows_the_secret():
    answers = Answers()
    answers.paths["/token"] = (401, {"error": "invalid_client", "sent": "its-secret"})
    with pytest.raises(RuntimeUnreachable) as raised:
        _hold(answers.client())
    assert "its-secret" not in str(raised.value)


def test_one_token_serves_until_it_nears_its_end():
    answers = Answers(api__v1__box__deploy_hold=(200, {}))
    client = answers.client()
    _hold(client)
    _hold(client)
    assert [r.url.path for r in answers.asked].count("/token") == 1
    answers.paths["/token"] = (200, {"access_token": "t", "expires_in": 5})
    client = answers.client()
    _hold(client)
    _hold(client)
    assert [r.url.path for r in answers.asked].count("/token") == 3


def test_telling_a_verification_again_is_the_same_request_and_a_later_one_isnt():
    answers = Answers(**{"api__v1__deploy_records__dep_9__verifications": (201, {})})
    answers.paths = {k.replace("dep-9", "dep_9"): v for k, v in answers.paths.items()}
    client = answers.client()
    by: Caller = VERIFIER
    for at in (_NOW, _NOW, _NOW.replace(minute=30)):
        client.tell_verification("dep_9", record_id="d-1", result="not_matched", by=by, at=at)
    sent = [json.loads(r.content) for r in answers.asked if r.url.path != "/token"]
    assert sent[0] == sent[1]
    assert sent[1]["idempotency_key"] != sent[2]["idempotency_key"]
    assert (sent[0]["verifier"], sent[0]["verifier_role"], sent[0]["record"]) == (
        by.name,
        by.role,
        "d-1",
    )
