"""``/api/v1/workers`` as a worker calls it (SIP-0117 R3.3, R5.3, R5.4).

Entered at the routes with the worker's identity, over the real registry and the memory store.
The clock is the test's, so a lease runs out when the test says so.
"""

from __future__ import annotations

import asyncio

import pytest

from squadops.auth.models import ROLE_SCOPES, Role
from squadops.remote_execution import leasing
from squadops.remote_execution.wire import request_to_wire, result_to_wire
from squadops.remote_execution.workers import OperationState
from tests.unit.api.worker_world import REGISTRATION
from tests.unit.api.worker_world import World as _World
from tests.unit.remote_execution.registry_contract import as_served, passing

pytestmark = pytest.mark.auth


def _fence(claim: dict) -> dict:
    return {key: claim[key] for key in ("operation_id", "attempt", "lease_id")}


def test_a_worker_registers_claims_renews_and_submits_and_the_operation_has_its_result():
    """The whole exchange, as R3.3's table lists it. Bug caught: any step's body losing a field
    on the way through the route: the lease's expiry, the request's scenario, the cancel."""
    w = _World()
    queued = w.enqueue()

    registered = w.client.post("/api/v1/workers/sessions", json=REGISTRATION)
    session = registered.json()["session_id"]
    claimed = w.client.post(f"/api/v1/workers/sessions/{session}/claims")
    claim = claimed.json()["claim"]
    idle = w.client.post(f"/api/v1/workers/sessions/{session}/claims")
    w.clock.advance(40)
    renewed = w.client.post(
        f"/api/v1/workers/sessions/{session}/heartbeats",
        json={"runtime_status": "online", "fence": _fence(claim)},
    )
    plain = w.client.post(
        f"/api/v1/workers/sessions/{session}/heartbeats", json={"runtime_status": "degraded"}
    )
    submitted = w.client.post(
        f"/api/v1/workers/sessions/{session}/results",
        json={"fence": _fence(claim), "result": result_to_wire(passing())},
    )

    assert registered.status_code == 201
    assert registered.json() == {
        "session_id": session,
        "worker_id": "macbook",
        "registered_at": "2026-11-10T15:00:00Z",
        "heartbeat_seconds": leasing.HEARTBEAT_SECONDS,
        "lease_seconds": leasing.LEASE_SECONDS,
    }
    assert claimed.status_code == 200
    assert claim == {
        "operation_id": queued.operation_id,
        "attempt": 1,
        "lease_id": claim["lease_id"],
        "lease_expires_at": "2026-11-10T15:01:00Z",
        "reconcile_first": False,
        "request": request_to_wire(queued.request),
    }
    assert idle.json() == {"claim": None}
    assert renewed.json() == {
        "lease": {
            "held": True,
            "refusal": None,
            "expires_at": "2026-11-10T15:01:40Z",
            "cancel_requested": False,
        }
    }
    assert plain.json() == {"lease": None}
    assert (submitted.status_code, submitted.json()) == (200, {"accepted": True, "replayed": False})
    settled = w.operation(queued.operation_id)
    assert (settled.state, settled.result) == (OperationState.SETTLED, as_served(passing()))


def test_a_late_result_is_a_409_with_its_reason_and_the_newer_attempt_keeps_the_operation():
    """R3.3's fence at the route. Bug caught: a refusal answered 200, which a worker reads as
    done; or one that says only "conflict", so nobody can tell a sleeping worker from a bug."""
    w = _World()
    queued = w.enqueue(max_attempts=3)
    first, second = w.register("macbook"), w.register("mac-mini")
    early = w.client.post(f"/api/v1/workers/sessions/{first}/claims").json()["claim"]
    w.clock.advance(leasing.LEASE_SECONDS + 1)
    newer = w.client.post(f"/api/v1/workers/sessions/{second}/claims").json()["claim"]

    late = w.client.post(
        f"/api/v1/workers/sessions/{first}/results",
        json={"fence": _fence(early), "result": result_to_wire(passing())},
    )
    lost = w.client.post(
        f"/api/v1/workers/sessions/{first}/heartbeats",
        json={"runtime_status": "online", "fence": _fence(early)},
    )

    assert late.status_code == 409
    assert late.json()["detail"] == {
        "error": {
            "code": "RESULT_REFUSED",
            "message": "the result's ids are not the current ones for this operation; it was "
            "recorded and not accepted",
            "details": {
                "refusal": "stale_attempt",
                "operation_id": queued.operation_id,
                "attempt": 1,
            },
        }
    }
    assert lost.json()["lease"] == {
        "held": False,
        "refusal": "stale_attempt",
        "expires_at": None,
        "cancel_requested": False,
    }
    held = w.operation(queued.operation_id)
    assert (held.state, held.attempt, held.lease_id) == (
        OperationState.CLAIMED,
        2,
        newer["lease_id"],
    )
    recorded = asyncio.run(w.registry.refusals(queued.operation_id))
    assert [(r.fence.session_id, r.refusal.value) for r in recorded] == [(first, "stale_attempt")]


@pytest.mark.parametrize("role", sorted(set(ROLE_SCOPES) - {Role.WORKER}))
def test_no_role_but_the_workers_reaches_any_route(role):
    """R5.3: one scope, held by the worker's role alone. Bug caught: a squad agent's token, or
    an operator's, claiming an operation and submitting a result for it."""
    w = _World()
    queued = w.enqueue()
    session = w.register()
    client = w.as_(role)

    replies = [
        client.post("/api/v1/workers/sessions", json=REGISTRATION),
        client.post(
            f"/api/v1/workers/sessions/{session}/heartbeats", json={"runtime_status": "online"}
        ),
        client.post(f"/api/v1/workers/sessions/{session}/claims"),
        client.post(
            f"/api/v1/workers/sessions/{session}/results",
            json={
                "fence": {"operation_id": queued.operation_id, "attempt": 1, "lease_id": "x"},
                "result": result_to_wire(passing()),
            },
        ),
    ]

    assert [reply.status_code for reply in replies] == [403, 403, 403, 403]
    assert w.operation(queued.operation_id).state is OperationState.QUEUED


@pytest.mark.parametrize(
    ("path", "body", "status", "code", "details"),
    [
        (
            "/sessions",
            {**REGISTRATION, "operations": []},
            422,
            "WORKER_REGISTRATION_INVALID",
            {"errors": ["the worker names no operation it serves"]},
        ),
        (
            "/sessions/{session}/heartbeats",
            {"runtime_status": "busy"},
            422,
            "RUNTIME_STATUS_INVALID",
            {"runtime_status": "busy", "known": ["online", "degraded", "recovering", "offline"]},
        ),
        (
            "/sessions/wks-never-registered/heartbeats",
            {"runtime_status": "online"},
            404,
            "WORKER_SESSION_NOT_FOUND",
            {"session_id": "wks-never-registered"},
        ),
        (
            "/sessions/wks-never-registered/claims",
            None,
            404,
            "WORKER_SESSION_NOT_FOUND",
            {"session_id": "wks-never-registered"},
        ),
        (
            "/sessions/{session}/results",
            {
                "fence": {"operation_id": "rop-x", "attempt": 1, "lease_id": "lease-x"},
                "result": {"status": "passed"},
            },
            422,
            "RESULT_INVALID",
            {
                "defect": "result lacks dispatch_id, evidence, provider_version, ran_with, "
                "reason, records"
            },
        ),
    ],
    ids=[
        "a registration serving nothing",
        "busy as a health value",
        "a heartbeat for no session",
        "a claim for no session",
        "a result that isn't one",
    ],
)
def test_what_a_route_cannot_act_on_is_refused_in_the_envelope_with_what_was_wrong(
    path, body, status, code, details
):
    """Bug caught: a result with no status stored as the operation's result; a session id the
    registry doesn't hold answered with an empty claim, so a worker polls for ever and never
    registers again."""
    w = _World()
    session = w.register()

    reply = w.client.post(f"/api/v1/workers{path.format(session=session)}", json=body)

    assert reply.status_code == status, reply.text
    error = reply.json()["detail"]["error"]
    assert (error["code"], error["details"]) == (code, details)


COMMIT = "0123456789abcdef0123456789abcdef01234567"
NOTHING_WRITTEN = {"start": None, "end": None, "daily": None, "idle_threshold_s": None}
GAP = {
    "first_failure_at": "2026-11-10T14:58:00Z",
    "last_failure_at": "2026-11-10T14:59:30Z",
    "failures": 4,
    "last_error": "runtime_no_answer",
}
REFUSED = {
    "commit": "a" * 40,
    "reason": "failed_to_prepare",
    "step": "environment",
    "refused_at": "2026-11-10T14:58:00Z",
}


@pytest.mark.parametrize(
    ("said", "errors"),
    [
        (
            {"status_reason": "RuntimeError: the tool held a place it couldn't close"},
            [
                'status_reason "RuntimeError: the tool held a place it couldn\'t close" is none '
                "of tool_unreachable, tool_not_ready, tool_not_reset, outside_window"
            ],
        ),
        ({"stopping": "crashed"}, ["stopping 'crashed' is none of drained, signal"]),
        (
            {"gap": {**GAP, "last_error": "ConnectError: connection refused", "failures": 0}},
            [
                "gap.last_error 'ConnectError: connection refused' is none of "
                "runtime_no_answer, runtime_server_error, identity_provider_no_answer, "
                "identity_provider_server_error",
                "gap.failures is 0, and a gap has at least one",
            ],
        ),
        (
            {"gap": {**GAP, "last_failure_at": "2026-11-10T14:57:00Z"}},
            ["gap.last_failure_at is before gap.first_failure_at"],
        ),
        (
            {"gap": {**GAP, "first_failure_at": "2026-11-10T14:58:00"}},
            ["gap.first_failure_at and gap.last_failure_at each name a time zone"],
        ),
        (
            {"status_reason": "deploy_moved", "stopping": "window_ended"},
            [
                "status_reason 'deploy_moved' is none of tool_unreachable, tool_not_ready, "
                "tool_not_reset, outside_window",
                "stopping 'window_ended' is none of drained, signal",
            ],
        ),
        (
            {"refused_revision": {**REFUSED, "commit": "3dccf938", "reason": "too_old"}},
            [
                "refused_revision.commit '3dccf938' isn't a full commit id: 40 lowercase "
                "hexadecimal characters",
                "refused_revision.reason 'too_old' is none of not_on_main, failed_to_prepare, "
                "failed_to_start",
            ],
        ),
        (
            {"refused_revision": {**REFUSED, "step": "ERROR: no matching distribution"}},
            [
                "refused_revision.step 'ERROR: no matching distribution' is none of "
                "failed_to_prepare's: fetch, drain_unknown, source, environment, settings"
            ],
        ),
        (
            {
                "refused_revision": {
                    "commit": "a" * 40,
                    "reason": "failed_to_start",
                    "refused_at": "2026-11-10T14:58:00",
                }
            },
            [
                "refused_revision.step is missing: failed_to_start is at one of "
                "('exited', 'not_registered')",
                "refused_revision.refused_at names no time zone",
            ],
        ),
        (
            {"refused_revision": {**REFUSED, "reason": "not_on_main", "step": "fetch"}},
            ["refused_revision.step 'fetch' is none of not_on_main's: it has none"],
        ),
    ],
    ids=[
        "an exception's text as the reason",
        "a stop outside the list",
        "a gap with an error's text and no failure",
        "a gap that ends before it starts",
        "a gap's time with no zone",
        "what only a launcher that follows a deploy says",
        "a refused revision by half a commit, for a reason outside the list",
        "a build's own text as the step",
        "a refused start with no step, at a time with no zone",
        "a step for a reason that has none",
    ],
)
def test_a_heartbeat_that_says_something_outside_the_closed_lists_is_refused_whole(said, errors):
    """R5.62. Bug caught: an exception's text, which can quote what a play read, stored and
    shown to whoever reads the registry; a defect named one at a time; or the status of a
    refused heartbeat applied anyway, so the session reads as heard from."""
    w = _World()
    session = w.register()
    w.clock.advance(20)

    reply = w.client.post(
        f"/api/v1/workers/sessions/{session}/heartbeats",
        json={"runtime_status": "degraded", **said},
    )

    assert reply.status_code == 422, reply.text
    error = reply.json()["detail"]["error"]
    assert (error["code"], error["details"]) == ("WORKER_REPORT_INVALID", {"errors": errors})
    [(kept, _)] = asyncio.run(w.registry.sessions())
    assert (kept.runtime_status, kept.status_reason, kept.last_gap, kept.stopping) == (
        "online",
        None,
        None,
        None,
    )
    assert kept.last_heartbeat_at == kept.registered_at


@pytest.mark.parametrize(
    ("stated", "errors"),
    [
        (
            {"revision": "0123456"},
            [
                "revision '0123456' isn't a full commit id: 40 lowercase hexadecimal "
                "characters, or none at all"
            ],
        ),
        (
            {"revision": COMMIT[:9] + "-dirty"},
            [
                "revision '012345678-dirty' isn't a full commit id: 40 lowercase hexadecimal "
                "characters, or none at all"
            ],
        ),
        (
            {"window": {**NOTHING_WRITTEN, "applied": "probably"}},
            [
                "window.applied 'probably' is none of yes, not_dedicated, window_unreadable, "
                "threshold_too_low"
            ],
        ),
        (
            {"window": {**NOTHING_WRITTEN, "daily": "9" * 65, "applied": "window_unreadable"}},
            ["window.daily is 65 characters, over 64"],
        ),
    ],
    ids=["a short commit", "a commit marked dirty", "an answer outside the list", "a long setting"],
)
def test_a_registration_whose_window_or_commit_cant_be_read_as_stated_is_refused(stated, errors):
    """R5.62. Bug caught: a short or dirty commit registered as the one the worker runs from,
    which nothing can then compare with a deploy's; or a window shown as applied under a word
    the worker never defined."""
    w = _World()

    reply = w.client.post("/api/v1/workers/sessions", json={**REGISTRATION, **stated})

    assert reply.status_code == 422, reply.text
    error = reply.json()["detail"]["error"]
    assert (error["code"], error["details"]) == ("WORKER_REGISTRATION_INVALID", {"errors": errors})
    assert asyncio.run(w.registry.sessions()) == []


def test_a_window_written_unreadably_is_registered_as_written_and_named_as_not_applied():
    """R5.62. The settings are the owner's words: a time that can't be read is no defect of
    the registration, and ``applied`` is where the worker says so. Bug caught: the runtime
    refusing a worker for its owner's typo, so the reading that would show the typo never
    exists."""
    w = _World()
    window = {
        "start": "24 December, nine o'clock",
        "end": "2026-12-31T17:00:00-05:00",
        "daily": None,
        "idle_threshold_s": "300",
        "applied": "window_unreadable",
    }

    reply = w.client.post(
        "/api/v1/workers/sessions", json={**REGISTRATION, "window": window, "revision": COMMIT}
    )

    assert reply.status_code == 201, reply.text
    [(kept, _)] = asyncio.run(w.registry.sessions())
    assert (kept.window.start, kept.window.applied, kept.revision) == (
        "24 December, nine o'clock",
        "window_unreadable",
        COMMIT,
    )


def test_a_key_the_route_does_not_know_is_refused_and_never_dropped():
    """Bug caught: a worker on a newer version sending a field this runtime ignores, so what
    the worker believes it reported and what was stored differ."""
    w = _World()

    reply = w.client.post("/api/v1/workers/sessions", json={**REGISTRATION, "capacity": 4})

    assert reply.status_code == 422
    assert "capacity" in reply.text
    assert asyncio.run(w.registry.sessions()) == []


def test_a_runtime_with_no_registry_says_so():
    w = _World(registry=False)

    reply = w.client.post("/api/v1/workers/sessions", json=REGISTRATION)

    assert (reply.status_code, reply.json()["detail"]["error"]["code"]) == (
        503,
        "WORKER_REGISTRY_UNAVAILABLE",
    )
