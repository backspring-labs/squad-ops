"""A deploy record's verification, and what ``/health/deploy`` says of the deploy (SIP-0119 §3.2 and
§3.6; #3532). Entered at the HTTP surface: the deploy service's write, then the read anyone makes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from adapters.cycles.memory_deploy_registry import MemoryDeployRegistry
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.deploy_records import router
from squadops.api.routes.platform_health import router as health_router
from squadops.auth.models import Role
from squadops.campaigns.deploy_hold import DeployHoldChange, DeployHoldOperation
from squadops.cycles.deploy_record import DeployRecord, ServiceImage
from tests.unit.api.test_campaign_routes import _identity

pytestmark = pytest.mark.auth

AT = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
OLDER = DeployRecord("dep_older", AT - timedelta(days=1), "by hand", "aaaa1111", (), ())
NEWEST = DeployRecord(
    "dep_newest",
    AT,
    "rebuild_and_deploy.sh all",
    "bbbb2222",
    (
        ServiceImage("runtime-api", "sha256:1", "bbbb2222"),
        ServiceImage("postgres", "sha256:2", None),
    ),
    (),
)
READ = {
    "result": "matched",
    "verifier": "grace",
    "verifier_role": "deploy-verifier",
    "verified_at": "2026-12-25T11:00:00Z",
    "record": "deploy-7",
    "idempotency_key": "v1",
}


class _World:
    def __init__(self) -> None:
        self.deploys = MemoryDeployRegistry()
        self.campaigns = MemoryCampaignRegistry()
        self.identity = _identity(Role.DEPLOY_SERVICE, user="svc")
        app = FastAPI()
        world = self

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = world.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(router)
        app.include_router(health_router)
        register_domain_error_handlers(app)
        app.state.deploy_registry = self.deploys
        app.state.campaign_registry = self.campaigns
        app.state.authz_port = KeycloakAuthzAdapter()
        self.client = TestClient(app)

    def verify(self, deploy_id: str = "dep_newest", **changed):
        return self.client.post(
            f"/api/v1/deploy-records/{deploy_id}/verifications", json=READ | changed
        )

    def health(self) -> dict:
        response = self.client.get("/health/deploy")
        assert response.status_code == 200, response.json()
        return response.json()


@pytest.fixture
async def world() -> _World:
    world = _World()
    await world.deploys.record(OLDER)
    await world.deploys.record(NEWEST)
    return world


async def test_the_newest_verification_is_the_records_and_the_record_is_left_as_it_was(world):
    """Bugs caught: a second verification refused, so a deploy that once read ``not_matched`` never
    reads otherwise; the first one served after the second; a verification that arrives late with an
    earlier time standing over a newer one; and a record rewritten to hold its verification."""
    first = world.verify(result="not_matched", verified_at="2026-12-25T12:00:00+01:00")
    failed = world.health()["verification"]
    second = world.verify(idempotency_key="v2", verified_at="2026-12-25T10:59:00Z")

    assert first.status_code == 201, first.json()
    recorded = first.json()["verification"]
    assert first.json() == {
        "verification": READ
        | {"deploy_id": "dep_newest", "result": "not_matched", "recorded_by": "svc",
           "verified_at": "2026-12-25T12:00:00+01:00", "recorded_at": recorded["recorded_at"]},
        "replayed": False,
    }  # fmt: skip
    assert second.status_code == 201
    assert (failed["result"], world.health()["verification"]) == (
        "not_matched",
        {"result": "matched", "role": "deploy-verifier", "at": "2026-12-25T10:59:00Z"},
    )
    assert await world.deploys.get("dep_newest") == NEWEST


async def test_a_retry_answers_the_row_it_made_and_a_key_used_for_another_reading_is_refused(world):
    """Bugs caught: a retry recorded as a second verification; and ``not_matched`` sent under a used
    key answered as if it had been recorded, so a bad deploy goes on reading ``matched``."""
    first = world.verify()
    again = world.verify()
    other = world.verify(result="not_matched")

    assert (again.status_code, again.json()) == (201, first.json() | {"replayed": True})
    assert (other.status_code, other.json()["detail"]["error"]["code"]) == (
        409, "IDEMPOTENCY_KEY_CONFLICT"
    )  # fmt: skip
    assert world.health()["verification"]["result"] == "matched"


@pytest.mark.parametrize(
    ("role", "deploy_id", "changed", "status"),
    [
        (Role.DEPLOY_SERVICE, "deploy-7", {}, 404),
        (Role.DEPLOY_VERIFIER, "dep_newest", {}, 403),
        (Role.DEPLOYER, "dep_newest", {}, 403),
        (Role.OPERATOR, "dep_newest", {}, 403),
        (Role.DEPLOY_SERVICE, "dep_newest", {"result": "none"}, 422),
        (Role.DEPLOY_SERVICE, "dep_newest", {"verified_at": "2026-12-25T11:00:00"}, 422),
        (Role.DEPLOY_SERVICE, "dep_newest", {"verifier_role": "grace"}, 422),
    ],
    ids=[
        "the service's id in the path",
        "a verifier on its own",
        "the deployer",
        "an operator",
        "a result that is none",
        "a time with no zone",
        "a name where the role goes",
    ],
)
async def test_a_verification_that_is_not_one_is_refused_and_recorded_nowhere(
    world, role, deploy_id, changed, status
):
    """Bugs caught: a verification of a record that doesn't exist, which no read ever shows; the
    deployer verifying its own deploy at the runtime, past the service's separation; and a verifier's
    name served to anyone as its role."""
    world.identity = _identity(role, user="someone")

    response = world.verify(deploy_id, **changed)

    assert response.status_code == status, response.json()
    assert world.health()["verification"] == {"result": "none", "role": None, "at": None}


async def _hold(world: _World, overdue_at: datetime) -> None:
    await world.campaigns.change_deploy_hold(
        DeployHoldChange(
            operation=DeployHoldOperation.ACQUIRE, deploy_id="deploy-7", actor="svc",
            actor_role="deploy-service", reason="a deploy", idempotency_key="k",
            overdue_at=overdue_at,
        ),
        runs_in_flight=(),
    )  # fmt: skip


async def test_the_deploy_is_told_to_anyone_and_names_nobody(world):
    """Bugs caught: the older record served; a service whose image carries no revision left out, or
    given the record's; the hold missing, or without its bound; and the verifier's name, or who holds
    the box, on the lane that asks for no token."""
    world.verify()
    await _hold(world, datetime(2026, 1, 1, tzinfo=UTC))
    world.identity = None

    body = world.health()

    since = (await world.campaigns.box_lease()).acquired_at
    assert body == {
        "deploy_id": "dep_newest",
        "recorded_at": "2026-12-25T10:00:00Z",
        "revision": "bbbb2222",
        "services": {"runtime-api": "bbbb2222", "postgres": None},
        "verification": {
            "result": "matched",
            "role": "deploy-verifier",
            "at": "2026-12-25T11:00:00Z",
        },
        "hold": {
            "deploy_id": "deploy-7",
            "since": since.isoformat().replace("+00:00", "Z"),
            "overdue": True,
            "overdue_at": "2026-01-01T00:00:00Z",
        },
    }
    assert [name for name in ("grace", "svc") if name in str(body)] == []


async def test_before_any_deploy_is_recorded_it_says_so_and_still_tells_of_the_hold():
    """Bugs caught: the first deploy's own health check answered 404 or 500; and a hold left out
    because there is no record to put it beside."""
    world = _World()
    nothing = {
        "deploy_id": None,
        "recorded_at": None,
        "revision": None,
        "services": None,
        "verification": {"result": "none", "role": None, "at": None},
    }

    assert world.health() == nothing | {"hold": None}
    await _hold(world, datetime(2999, 1, 1, tzinfo=UTC))
    held = world.health()

    assert {k: held[k] for k in nothing} == nothing
    assert (held["hold"]["deploy_id"], held["hold"]["overdue"]) == ("deploy-7", False)


async def test_a_database_that_is_away_is_a_failure_and_never_a_free_box(world):
    """Bug caught: a read that failed answered with nulls, which say that no deploy is recorded and
    that nothing holds the box."""

    async def away():
        raise OSError("connect to postgres://squadops:secret@postgres failed")

    world.campaigns.box_lease = away

    response = world.client.get("/health/deploy")

    assert response.status_code == 500
    assert response.json()["detail"]["error"]["message"] == "Failed to read the deploy"
    assert "secret" not in response.text
