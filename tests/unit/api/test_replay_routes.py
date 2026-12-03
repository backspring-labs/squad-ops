"""A lesson's replay over the API (SIP-0110 §5aw; #3205), entered at the HTTP surface with the
real authorization adapter, the real runner and store, and the role's agent in process.

What bugs would these catch? A replay started by a role that may only read; the principal that
asked not recorded; a refused request answered with the first defect, or leaving a row behind;
one project reading another's replay; and the route starting a replay whose envelope never
reaches the agent's authoring seam as it was captured.
"""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from squadops.api.routes.memory import memory_replays_router
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.memory.authoring_envelope import envelope_id
from tests.unit.memory.test_authoring_reconstruct import _captured_envelope
from tests.unit.memory.test_replay_runner import _world

pytestmark = pytest.mark.auth


def _identity(role: str) -> Identity:
    return Identity(
        user_id=f"user-{role}",
        display_name=role,
        roles=(role,),
        scopes=tuple(sorted(scopes_for_roles((role,)))),
        identity_type=IdentityType.HUMAN,
    )


class _Api:
    def __init__(self, envelope: dict, store, runner, role: str) -> None:
        self.envelope, self.store, self.runner = envelope, store, runner
        self.identity = _identity(role)
        self.base = f"/api/v1/projects/{envelope['project_id']}"
        app = FastAPI()
        api = self

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = api.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(memory_replays_router)
        app.state.memory_store = store
        app.state.replay_runner = runner
        app.state.authz_port = KeycloakAuthzAdapter()
        self.app = app
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://runtime"
        )

    def body(self, **change) -> dict:
        return {
            "experiment_id": "lesson-check-1",
            "envelope_ids": [envelope_id(self.envelope)],
            "revision_ids": ["pat_a@1"],
            "rubric": "lesson.check@1",
            "generations": 1,
            "seed": 7,
            **change,
        }


async def _api(role: str = Role.CAMPAIGN_SUPERVISOR) -> tuple[_Api, object]:
    envelope = await _captured_envelope()
    store, runner, agent = await _world(envelope)
    return _Api(envelope, store, runner, role), agent


async def test_a_supervisor_starts_a_replay_and_reads_its_records_once_it_has_run():
    """Wiring, entered at the route. The envelope reaches the agent's authoring seam unchanged
    in its baseline arm, and the record names the principal that asked."""
    api, agent = await _api()

    started = await api.client.post(f"{api.base}/replays", json=api.body())

    assert started.status_code == 201, started.text
    begun = started.json()
    assert (begun["state"], begun["records"], begun["requested_by"]) == (
        "running",
        [],
        "user-campaign-supervisor",
    )
    assert begun["manifest"]["experiment_id"] == "lesson-check-1"
    assert begun["manifest"]["cases"][0]["envelope_id"] == envelope_id(api.envelope)

    await api.runner.wait(begun["replay_id"])
    read = await api.client.get(f"{api.base}/replays/{begun['replay_id']}")

    assert read.status_code == 200
    held = read.json()
    assert (held["state"], held["reason"], held["manifest"]) == (
        "completed",
        "",
        begun["manifest"],
    )
    by_arm = {r["arm"]: r for r in held["records"] if r["record"] == "authoring"}
    assert sorted(by_arm) == ["baseline", "scoped_memory"]
    assert by_arm["baseline"]["calls"][0]["messages_sha256"] == api.envelope["messages_sha256"]
    assert by_arm["baseline"]["first_call_is_the_capture"] is True
    assert agent.model.asked == 2

    listed = await api.client.get(f"{api.base}/replays")
    assert listed.json() == [
        {
            "replay_id": begun["replay_id"],
            "experiment_id": "lesson-check-1",
            "requested_by": "user-campaign-supervisor",
            "requested_at": held["requested_at"],
            "state": "completed",
            "settled_at": held["settled_at"],
            "reason": "",
        }
    ]


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        (Role.ADMIN, True),
        (Role.CAMPAIGN_SUPERVISOR, True),
        (Role.OPERATOR, False),
        (Role.VIEWER, False),
        (Role.CAMPAIGN_TRIAGE, False),
        (Role.AGENT, False),
    ],
)
async def test_only_a_role_holding_memory_replay_starts_or_reads_a_replay(role, allowed):
    """A role that may read lessons (operator, viewer, triage) may not spend the deploy's
    model time on one, nor read a replay's prompts and replies."""
    api, agent = await _api(role)

    started = await api.client.post(f"{api.base}/replays", json=api.body())
    listed = await api.client.get(f"{api.base}/replays")
    read = await api.client.get(f"{api.base}/replays/rpl_unknown")

    if allowed:
        assert (started.status_code, listed.status_code, read.status_code) == (201, 200, 404)
        await api.runner.wait(started.json()["replay_id"])
    else:
        assert (started.status_code, listed.status_code, read.status_code) == (403, 403, 403)
        assert started.json()["detail"]["error"]["code"] == "FORBIDDEN"
        assert await api.store.list_replays(api.envelope["project_id"]) == []
        assert agent.received == []


async def test_the_supervisor_that_may_replay_a_lesson_still_may_not_draft_or_approve_one():
    scopes = scopes_for_roles((Role.CAMPAIGN_SUPERVISOR,))

    assert "memory:replay" in scopes and "memory:read" in scopes
    assert "memory:draft" not in scopes and "memory:approve" not in scopes


async def test_a_request_that_cant_be_planned_answers_every_defect_and_records_nothing():
    api, agent = await _api()

    refused = await api.client.post(
        f"{api.base}/replays",
        json=api.body(envelope_ids=["sha256:nowhere"], revision_ids=["pat_none@1"], generations=9),
    )

    assert refused.status_code == 422
    error = refused.json()["detail"]["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["errors"] == [
        "generations is 1 to 5",
        "no stored envelope is sha256:nowhere",
        "not this project's lesson revisions: pat_none@1",
    ]
    assert all(e in error["message"] for e in error["details"]["errors"])
    assert await api.store.list_replays(api.envelope["project_id"]) == []
    assert agent.received == []


@pytest.mark.parametrize(
    "body_change",
    [{"lesson_text": "pasted in"}, {"envelope_ids": []}, {"revision_ids": []}],
    ids=["a field the request doesn't take", "no case", "no lesson"],
)
async def test_a_malformed_request_is_refused_by_its_shape(body_change):
    """Bug caught: a lesson's text accepted from the request, so what is replayed isn't what
    was drafted."""
    api, agent = await _api()

    refused = await api.client.post(f"{api.base}/replays", json=api.body(**body_change))

    assert refused.status_code == 422
    assert agent.received == []


async def test_a_replay_is_read_only_under_its_own_project():
    api, _agent = await _api()
    started = await api.client.post(f"{api.base}/replays", json=api.body())
    replay_id = started.json()["replay_id"]
    await api.runner.wait(replay_id)

    elsewhere = await api.client.get(f"/api/v1/projects/other_project/replays/{replay_id}")
    listed_elsewhere = await api.client.get("/api/v1/projects/other_project/replays")

    assert elsewhere.status_code == 404
    assert elsewhere.json()["detail"]["error"] == {
        "code": "NOT_FOUND",
        "message": f"no replay {replay_id} in other_project",
        "details": None,
    }
    assert listed_elsewhere.json() == []


async def test_a_runtime_that_runs_no_replays_says_so():
    api, _agent = await _api()
    api.app.state.replay_runner = None

    refused = await api.client.post(f"{api.base}/replays", json=api.body())

    assert refused.status_code == 503
    assert refused.json()["detail"]["error"]["code"] == "REPLAYS_UNAVAILABLE"
