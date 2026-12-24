"""``GET /api/v1/workers`` and ``squadops workers`` (#3047): an operator reads the registry.

Entered where the issue's "done when" says: a worker registers, claims and is refused through
the real routes, and the operator's CLI reads it through the real read route, over the real
registry and the memory store. The clock is the test's, so a worker goes silent when the test
says so.

What bugs would these catch?
- A silent session read as online by an operator during an overnight Campaign.
- The read route open to a worker's role, or closed to an operator's.
- A lease id, which a worker presents with its result, shown to a person.
- ``show`` answering for a worker with no live session as if it had one.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from squadops.auth.models import Role
from squadops.cli.client import CLIError
from squadops.cli.main import app
from squadops.remote_execution import leasing
from squadops.remote_execution.wire import result_to_wire
from squadops.remote_execution.workers import ConnectionGap, WorkerWindow
from tests.unit.api.worker_world import World, identity
from tests.unit.remote_execution.registry_contract import passing

pytestmark = [pytest.mark.auth, pytest.mark.domain_cli]

runner = CliRunner()


def _world_with_a_held_operation_and_a_refusal() -> tuple[World, str, dict]:
    w = World()
    w.tokens["operator"] = identity(Role.OPERATOR)
    queued = w.enqueue()
    session = w.register("macbook")
    claim = w.client.post(f"/api/v1/workers/sessions/{session}/claims").json()["claim"]
    refused = w.client.post(
        f"/api/v1/workers/sessions/{session}/results",
        json={
            "fence": {"operation_id": claim["operation_id"], "attempt": 1, "lease_id": "lease-x"},
            "result": result_to_wire(passing()),
        },
    )
    assert refused.status_code == 409, refused.text
    return w, session, {"operation_id": queued.operation_id, "lease_id": claim["lease_id"]}


def _cli(w: World, *args: str):
    """The CLI, reading the routes in ``w`` as the operator."""

    def get(path: str):
        reply = w.client.get(path, headers={"Authorization": "Bearer operator"})
        if reply.status_code >= 400:
            body = reply.json()  # the standard envelope, under ``detail`` in this bare app
            raise CLIError(body.get("detail", body)["error"]["message"], exit_code=1)
        return reply.json()

    client = MagicMock()
    client.get.side_effect = get
    with patch("squadops.cli.commands.workers._get_client", return_value=client):
        return runner.invoke(app, list(args))


def test_an_operator_reads_what_the_worker_registered_holds_and_had_refused():
    w, session, held = _world_with_a_held_operation_and_a_refusal()

    reply = w.client.get("/api/v1/workers/macbook", headers={"Authorization": "Bearer operator"})

    assert reply.status_code == 200
    body = reply.json()
    assert (body["worker_id"], body["session_id"], body["health"]) == ("macbook", session, "online")
    assert body["operations"] == [{"provider": "fixture-editor", "operation": "play_scenario"}]
    assert [(h["operation_id"], h["attempt"]) for h in body["held"]] == [(held["operation_id"], 1)]
    assert [(r["operation_id"], r["refusal"]) for r in body["recent_refusals"]] == [
        (held["operation_id"], "stale_lease")
    ]
    assert held["lease_id"] not in reply.text and "lease-x" not in reply.text


def test_a_session_silent_for_45_seconds_reads_offline_in_the_cli():
    w, _, held = _world_with_a_held_operation_and_a_refusal()

    heard = _cli(w, "-q", "workers", "list")  # tab-separated: a table wraps long ids
    w.clock.advance(leasing.SESSION_SILENT_SECONDS + 1)
    silent = _cli(w, "workers", "show", "macbook")

    assert heard.exit_code == 0, heard.output
    [row] = [line.split("\t") for line in heard.output.splitlines()]
    assert row[:2] == ["macbook", "online"]
    assert row[4] == f"{held['operation_id']} (attempt 1 of 2)"
    assert row[5] == "1"
    assert silent.exit_code == 0, silent.output
    said = " ".join(silent.output.split())
    assert "offline (last reported online)" in said
    assert "stale_lease" in said


@pytest.mark.parametrize(
    ("role", "status"),
    [(Role.WORKER, 403), (Role.AGENT, 403), (Role.VIEWER, 200), (Role.CAMPAIGN_TRIAGE, 200)],
)
def test_only_a_persons_role_reads_the_registry(role, status):
    w = World()
    w.register("macbook")
    w.tokens["reader"] = identity(role)

    reply = w.client.get("/api/v1/workers", headers={"Authorization": "Bearer reader"})

    assert reply.status_code == status, reply.text


def test_show_for_a_worker_with_no_live_session_is_not_found_and_the_cli_says_why():
    w = World()
    w.tokens["operator"] = identity(Role.OPERATOR)
    w.register("macbook")

    shown = _cli(w, "workers", "show", "mac-mini")

    assert shown.exit_code == 1
    assert "no live session for this worker" in " ".join(shown.output.split())


@pytest.mark.parametrize("holds", ["a" * 64, None], ids=["a-place", "none"])
def test_the_place_a_worker_holds_is_shown_on_its_own_line_never_as_a_tools_version(holds):
    """#3475, through the route and the CLI an operator reads. Bug caught: the place lost
    between registration and the reading, so nobody can tell which game the Mac is set to; or
    shown among the tools' versions, as if a place were one."""
    from tests.unit.api.worker_world import REGISTRATION

    w = World()
    w.tokens["operator"] = identity(Role.OPERATOR)
    facts = {**REGISTRATION["tool_versions"], **({"place": holds} if holds else {})}
    reply = w.client.post(
        "/api/v1/workers/sessions",
        json={**REGISTRATION, "worker_id": "macbook", "tool_versions": facts},
    )
    assert reply.status_code == 201, reply.text

    shown = _cli(w, "workers", "show", "macbook")

    assert shown.exit_code == 0, shown.output
    lines = {
        k.strip(): v.strip()
        for k, _, v in (line.partition(":") for line in shown.output.splitlines())
        if v
    }
    assert lines["place"] == (holds or "-")
    assert "place" not in lines["tool versions"]


COMMIT = "0123456789abcdef0123456789abcdef01234567"
WINDOW = {
    "start": "2026-12-24T09:00:00-05:00",
    "end": "2026-12-31T17:00:00-05:00",
    "daily": "09:00-17:00",
    "idle_threshold_s": "300",
    "applied": "yes",
}


def _shown(w: World) -> dict[str, str]:
    """``workers show macbook``, as its labelled values. Tab-separated: the console wraps a
    long value at its width."""
    shown = _cli(w, "-q", "workers", "show", "macbook")
    assert shown.exit_code == 0, shown.output
    return dict(line.split("\t", 1) for line in shown.output.splitlines() if "\t" in line)


def test_an_operator_reads_why_a_worker_isnt_ready_and_that_it_stopped():
    """R5.62, through the routes and the CLI an operator reads. Bug caught: a worker that said
    it was stopping shown as one that lost its connection; a gap or a reason the runtime holds
    and no command prints; or a window shown without whether the worker applies it."""
    from tests.unit.api.worker_world import REGISTRATION

    w = World()
    w.tokens["operator"] = identity(Role.OPERATOR)
    session = w.client.post(
        "/api/v1/workers/sessions", json={**REGISTRATION, "window": WINDOW, "revision": COMMIT}
    ).json()["session_id"]
    beats = f"/api/v1/workers/sessions/{session}/heartbeats"
    w.clock.advance(15)
    not_ready = w.client.post(
        beats,
        json={
            "runtime_status": "offline",
            "status_reason": "tool_not_ready",
            "gap": {
                "first_failure_at": "2026-11-10T14:58:00Z",
                "last_failure_at": "2026-11-10T14:59:30Z",
                "failures": 4,
                "last_error": "identity_provider_no_answer",
            },
        },
    )
    listed_not_ready = _cli(w, "-q", "workers", "list")
    shown_not_ready = _shown(w)
    w.clock.advance(15)
    stopped = w.client.post(beats, json={"runtime_status": "offline", "stopping": "drained"})
    listed_stopped = _cli(w, "-q", "workers", "list")
    shown_stopped = _shown(w)

    assert (not_ready.status_code, stopped.status_code) == (200, 200), not_ready.text
    assert listed_not_ready.output.split("\t")[1] == "offline (tool_not_ready)"
    assert shown_not_ready["health"] == "offline (tool_not_ready)"
    assert shown_not_ready["stopping"] == "-"
    assert shown_not_ready["window"] == (
        "applied: from 2026-12-24T09:00:00-05:00, to 2026-12-31T17:00:00-05:00, "
        "daily 09:00-17:00, idle threshold (s) 300"
    )
    assert shown_not_ready["revision"] == COMMIT
    assert shown_not_ready["last gap"] == (
        "4 calls unanswered from 2026-11-10T14:58:00Z to 2026-11-10T14:59:30Z "
        "(last: identity_provider_no_answer), reported 2026-11-10T15:00:15Z"
    )
    assert listed_stopped.output.split("\t")[1] == "offline (stopping: drained)"
    assert shown_stopped["health"] == "offline"
    assert shown_stopped["stopping"] == "drained, said at 2026-11-10T15:00:30Z"
    assert shown_stopped["last gap"] == shown_not_ready["last gap"]


def test_a_session_a_later_version_wrote_is_shown_with_its_words_as_stored():
    """R5.62's way back: a deploy's rollback leaves the sessions a later revision wrote. Bug
    caught: the reading or the CLI holding a session's word to this version's lists, so an
    operator's first look at the worker after a rollback is an error."""
    w = World()
    w.tokens["operator"] = identity(Role.OPERATOR)
    session_id = w.register("macbook")

    async def as_a_later_version_left_it() -> None:
        async with w.store.exclusive() as tx:
            session = await tx.session(session_id)
            await tx.save_session(
                replace(
                    session,
                    window=WorkerWindow(None, None, None, None, "a_later_refusal"),
                    status_reason="a_later_reason",
                    last_gap=ConnectionGap(
                        w.clock() - timedelta(minutes=2), w.clock(), 2, "a_later_kind"
                    ),
                    last_gap_reported_at=w.clock(),
                    stopping="a_later_stop",
                    stopping_reported_at=w.clock(),
                )
            )

    asyncio.run(as_a_later_version_left_it())

    body = w.client.get(
        "/api/v1/workers/macbook", headers={"Authorization": "Bearer operator"}
    ).json()
    listed = _cli(w, "-q", "workers", "list")
    shown = _shown(w)

    assert (
        body["health"],
        body["status_reason"],
        body["stopping"]["reason"],
        body["last_gap"]["last_error"],
        body["window"]["applied"],
    ) == ("offline", "a_later_reason", "a_later_stop", "a_later_kind", "a_later_refusal")
    assert listed.output.split("\t")[1] == "offline (stopping: a_later_stop)"
    assert shown["stopping"] == "a_later_stop, said at 2026-11-10T15:00:00Z"
    assert shown["window"] == "not applied (a_later_refusal): nothing written"
    assert shown["last gap"] == (
        "2 calls unanswered from 2026-11-10T14:58:00Z to 2026-11-10T15:00:00Z "
        "(last: a_later_kind), reported 2026-11-10T15:00:00Z"
    )


@pytest.mark.parametrize(
    ("registered", "window", "revision"),
    [
        ({}, "-", "not stated"),
        (
            {
                "window": {
                    "start": None,
                    "end": None,
                    "daily": None,
                    "idle_threshold_s": None,
                    "applied": "not_dedicated",
                }
            },
            "not applied (not_dedicated): nothing written",
            "not stated",
        ),
        (
            {"window": {**WINDOW, "idle_threshold_s": "20", "applied": "threshold_too_low"}},
            "not applied (threshold_too_low): from 2026-12-24T09:00:00-05:00, to "
            "2026-12-31T17:00:00-05:00, daily 09:00-17:00, idle threshold (s) 20",
            "not stated",
        ),
    ],
    ids=["a-worker-built-before-the-report", "nothing-written", "a-threshold-under-the-floor"],
)
def test_a_window_the_worker_doesnt_apply_is_never_shown_as_one_it_does(
    registered, window, revision
):
    """R5.62's first addition. Bug caught: a window that covers a run shown beside a worker
    that refuses every play for its declaration, which is how a run was planned against a
    window that meant nothing; or a worker built before the report failing the reading."""
    from tests.unit.api.worker_world import REGISTRATION

    w = World()
    w.tokens["operator"] = identity(Role.OPERATOR)
    reply = w.client.post("/api/v1/workers/sessions", json={**REGISTRATION, **registered})
    assert reply.status_code == 201, reply.text
    w.clock.advance(leasing.SESSION_SILENT_SECONDS + 1)

    shown = _shown(w)

    assert (shown["window"], shown["revision"]) == (window, revision)
    assert (shown["health"], shown["last gap"], shown["stopping"]) == (
        "offline (last reported online)",
        "-",
        "-",
    )
