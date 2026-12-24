"""``/api/v1/campaigns`` (SIP-0109 §13, #1799), with the real authorization adapter.

Entered at the HTTP surface, over the memory registries the runtime's Postgres twins mirror, with
the identity injected as the auth middleware would set it. Each test names the bug it catches:
a scope the owner's ruling withholds granted anyway, an actor taken from the request body, a
refusal not recorded, a resume to the wrong state, an abort that leaves a launched cycle running.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.cycles.factory import create_project_registry
from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from adapters.remote_execution.memory_worker_registry_store import MemoryWorkerRegistryStore
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.campaigns import campaigns_router
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.launcher import CampaignLauncher
from squadops.campaigns.models import (
    AcceptedTree,
    CampaignState,
    ControlOperation,
    CycleKind,
    LaunchRequest,
)
from squadops.llm.script import script_version
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.workers import OperationState, OwnerCancelled
from tests.fixtures.merge_decisions import merge_decisions_yaml
from tests.unit.campaigns.builders import cycle_for, move, quiet_box
from tests.unit.remote_execution.registry_contract import Clock, owned, request

pytestmark = pytest.mark.auth

_POLICY = dict(
    max_cycles=6,
    max_elapsed_s=43200,
    budget_tokens=2_000_000,
    max_repair_cycles_per_increment=1,
    max_retry_cycles_per_increment=1,
    max_proposal_run_retries=1,
    max_proposal_revisions=2,
    max_rejected_proposals_in_row=2,
    max_unaccepted_increments=2,
    ruling_bound_s=1800,
    lease_expiry_s=3600,
    launch_blocked_interval_s=300,
    launch_blocked_attempts=6,
    calibration_profile="validated-fullstack",
    proposal_profile="campaign-increment",
    squad_profile="full-38",
    plan_gate="supervised",
)


class _Audit:
    def __init__(self) -> None:
        self.events = []

    def record(self, event) -> None:
        self.events.append(event)


def _identity(*roles: str, user: str = "owner", kind: str = IdentityType.HUMAN) -> Identity:
    return Identity(
        user_id=user,
        display_name=user,
        roles=roles,
        scopes=tuple(sorted(scopes_for_roles(roles))),
        identity_type=kind,
    )


class _World:
    def __init__(self) -> None:
        self.campaigns = MemoryCampaignRegistry()
        self.cycles = MemoryCycleRegistry()
        self.audit = _Audit()
        self.identity: Identity | None = _identity(Role.ADMIN)
        app = FastAPI()
        world = self

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                if world.identity is not None:
                    request.state.identity = world.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(campaigns_router)
        register_domain_error_handlers(app)
        app.state.campaign_registry = self.campaigns
        # SIP-0109 §24bv point 5: creation reads the Project's kind; group_run is a sample app.
        app.state.project_registry = create_project_registry("config")
        app.state.cycle_registry = self.cycles
        app.state.authz_port = KeycloakAuthzAdapter()
        app.state.audit_port = self.audit
        self.client = TestClient(app)

    def as_(self, identity: Identity | None) -> _World:
        self.identity = identity
        return self


@pytest.fixture
def world() -> _World:
    return _World()


def _definition(key: str = "create-1", **overrides) -> dict:
    """The body of a creation, which its check takes too (§24fj)."""
    return {
        "project_id": "group_run",
        "objective": {
            "statement": "evolve group_run toward its PRD's expansion scope",
            "allowed_scope": ["backend", "frontend"],
            "measurement": "two accepted increments",
            "target_accepted_increments": 2,
            "work_class": {"prd_tier": "tier-1", "attendance": "unattended"},
        },
        "policy": _POLICY,
        "reason": "the 2.0 shakeout",
        "idempotency_key": key,
        "campaign_id": "cmp_api000000001",
        **overrides,
    }


def _create(world: _World, key: str = "create-1", **overrides):
    return world.client.post("/api/v1/campaigns", json=_definition(key, **overrides))


def _control(world: _World, op: str, key: str, **extra):
    return world.client.post(
        f"/api/v1/campaigns/cmp_api000000001/{op}",
        json={"reason": f"{op} it", "idempotency_key": key, **extra},
    )


# --- the owner's ruling, scope by scope ----------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "create", "pause", "resume", "abort", "read"),
    [
        (Role.ADMIN, 201, 200, 200, 200, 200),
        (Role.CAMPAIGN_SUPERVISOR, 201, 200, 200, 200, 200),
        (Role.CAMPAIGN_TRIAGE, 403, 403, 403, 403, 200),
        (Role.OPERATOR, 403, 403, 403, 403, 200),
    ],
)
async def test_each_role_holds_exactly_the_operations_the_ruling_gives_it(
    world, role, create, pause, resume, abort, read
):
    """Bug caught: the supervisor unable to manage a campaign it was given (#1940: create, its
    own pause's resume, abort), or the read-only seats able to steer. The owner's ruling of
    2026-10-02, as #1940 revised it, route by route. The resume here lifts the caller's own
    pause; the owner's holds are the next tests'."""
    assert _create(world.as_(_identity(role, user="x"))).status_code == create
    world.as_(_identity(Role.ADMIN))
    if create != 201:
        assert _create(world).status_code == 201
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    world.as_(_identity(role, user="x"))
    assert world.client.get("/api/v1/campaigns/cmp_api000000001").status_code == read
    assert _control(world, "pause", "k-pause").status_code == pause
    if pause != 200:
        world.as_(_identity(Role.ADMIN))
        assert _control(world, "pause", "k-pause").status_code == 200
        world.as_(_identity(role, user="x"))
    assert _control(world, "resume", "k-resume").status_code == resume
    assert _control(world, "abort", "k-abort").status_code == abort


@pytest.mark.parametrize("role", [Role.CAMPAIGN_TRIAGE, Role.OPERATOR, Role.VIEWER])
async def test_only_the_managing_seats_start_a_campaign(world, role):
    """Starting a campaign launches cycles: the owner's and, since #1940, the supervisor's
    (campaigns:manage). Bug caught: a read-only seat able to launch a campaign."""
    _create(world)
    world.as_(_identity(role, user="x"))

    assert _control(world, "start", "k-start").status_code == 403
    assert (await world.campaigns.get_campaign("cmp_api000000001")).state is CampaignState.DRAFT


async def test_the_supervisor_cannot_lift_the_owners_own_pause(world):
    """#1940: the supervisor lifts its own pause, not the owner's. Bug caught: the manage scope
    letting the supervisor resume a campaign the owner held. Since §24da the refusal is recorded
    (every refused operator resume is a control-log row), and the state does not move."""
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    assert _control(world, "pause", "k-owner-pause").status_code == 200
    rows = len(await world.campaigns.control_log("cmp_api000000001"))
    world.as_(_identity(Role.CAMPAIGN_SUPERVISOR, user="ripley"))

    refused = _control(world, "resume", "k-sup-resume")

    error = refused.json()["detail"]["error"]
    assert (refused.status_code, error["code"]) == (403, "RESUME_NOT_DELEGATED")
    assert "paused by the owner" in error["message"]
    log = await world.campaigns.control_log("cmp_api000000001")
    assert len(log) == rows + 1
    assert (log[-1].outcome, log[-1].refusal, log[-1].actor) == (
        "refused",
        "resume_not_delegated",
        "ripley",
    )
    assert (await world.campaigns.get_campaign("cmp_api000000001")).state is CampaignState.PAUSED
    world.as_(_identity(Role.ADMIN))
    assert _control(world, "resume", "k-owner-resume").status_code == 200


def _seat(world: _World, who: str) -> _World:
    owner = who == "owner"
    return world.as_(_identity(Role.ADMIN if owner else Role.CAMPAIGN_SUPERVISOR, user=who))


@pytest.mark.parametrize(
    ("pauses", "holds"),
    [
        (["supervisor", "owner"], True),
        (["owner", "supervisor"], True),
        (["supervisor", "owner", "supervisor"], True),
        (["supervisor", "supervisor"], False),
    ],
    ids=["owner-on-top", "owner-first", "owner-between", "supervisor-twice"],
)
async def test_the_owners_pause_holds_whoever_paused_before_or_after(world, pauses, holds):
    """§24fo (#3811). Each pause is answered 200 and recorded as applied. Bugs caught: an owner's
    pause on an already paused campaign that holds nothing, so the supervisor's resume sets it
    running again; the refusal naming the supervisor's own pause as what held it; the campaign
    resumed to ``paused``; or the supervisor unable to lift its own."""
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    for n, who in enumerate(pauses):
        assert _control(_seat(world, who), "pause", f"k-pause-{n}").status_code == 200

    asked = _control(_seat(world, "supervisor"), "resume", "k-sup-resume")

    log = await world.campaigns.control_log("cmp_api000000001")
    if holds:
        assert asked.json()["detail"]["error"]["code"] == "RESUME_NOT_DELEGATED"
        assert "paused by the owner" in asked.json()["detail"]["error"]["message"]
        [owners] = [e for e in log if e.actor == "owner" and e.operation == "pause"]
        assert (log[-1].outcome, log[-1].binding["escalation"]["seq"]) == ("refused", owners.seq)
        assert (await world.campaigns.get_campaign("cmp_api000000001")).state == "paused"
        asked = _control(_seat(world, "owner"), "resume", "k-owner-resume")
    assert asked.status_code == 200, asked.json()
    assert (await world.campaigns.get_campaign("cmp_api000000001")).state == "calibrating"


async def test_a_pause_that_was_lifted_holds_the_next_one_no_more(world):
    """§24fo. Bug caught: any pause the owner ever made read as a hold for good, so the supervisor
    can never lift its own again."""
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    for op, key in (("pause", "k-1"), ("resume", "k-2")):
        assert _control(_seat(world, "owner"), op, key).status_code == 200

    supervisor = _seat(world, "supervisor")

    assert _control(supervisor, "pause", "k-3").status_code == 200
    assert _control(supervisor, "resume", "k-4").status_code == 200


async def test_an_owners_pause_that_lands_while_a_resume_is_judged_is_not_lifted(world):
    """§24fo. The route reads the control log and then writes. Bug caught: the owner's pause
    answered 200 in between, and lifted by a resume that never saw it."""
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    assert _control(_seat(world, "supervisor"), "pause", "k-pause").status_code == 200
    read = world.campaigns.control_log

    async def then_the_owner_pauses(campaign_id: str):
        log = await read(campaign_id)
        world.campaigns.control_log = read
        await world.campaigns.transition(
            campaign_id,
            move(
                CampaignState.PAUSED,
                "k-owner",
                operation=ControlOperation.PAUSE,
                actor="owner",
                actor_role=Role.ADMIN,
            ),
        )
        return log

    world.campaigns.control_log = then_the_owner_pauses

    late = _control(world, "resume", "k-resume")
    again = _control(world, "resume", "k-resume")

    assert (late.status_code, late.json()["detail"]["error"]["details"]["refusal"]) == (
        409,
        "stale_state",
    )
    assert again.json()["detail"]["error"]["code"] == "RESUME_NOT_DELEGATED"
    assert (await world.campaigns.get_campaign("cmp_api000000001")).state == "paused"


async def test_the_creation_row_records_the_definition_file_and_a_replay_needs_the_same_one(world):
    """#1954: a stored campaign names the file that made it. Bugs caught: the definition dropped
    between the request and the row; or a retry under the same key with a different file read as
    the same creation, so the row names a file the campaign did not come from."""
    sent = {"path": "examples/03_group_run/campaigns/set-1.yaml", "sha256": "b" * 64}

    first = _create(world, definition=sent)
    again = _create(world, definition=sent)
    other_file = _create(world, definition={**sent, "sha256": "c" * 64})

    [created] = await world.campaigns.control_log("cmp_api000000001")
    assert first.status_code == 201
    assert created.binding == {"definition": sent}
    assert (again.status_code, again.json()["replayed"]) == (201, True)
    assert other_file.status_code == 409


@pytest.mark.parametrize(
    ("declared", "status"),
    [(["in_cycle_failure", "launch_blocked"], 201), (["security_finding"], 422), (["anything"], 422)],
)  # fmt: skip
def test_unattended_resume_is_declared_at_creation_and_an_unknown_class_refused(
    world, declared, status
):
    """SIP-0109 §24da: the declaration enters at creation and reads back from the campaign; a
    class outside the table (a never-class among them) is a 422 and creates nothing. Bug caught:
    the DTO dropping the field, so a granted campaign is stored with nothing delegated, or one
    stored with a class no rule knows."""
    resp = _create(world, policy={**_POLICY, "unattended_resume": declared})

    assert resp.status_code == status, resp.json()
    read = world.client.get("/api/v1/campaigns/cmp_api000000001")
    if status == 201:
        assert read.json()["policy"]["unattended_resume"] == declared
    else:
        assert "not an escalation class" in resp.json()["detail"]["error"]["message"]
        assert read.status_code == 404


@pytest.mark.parametrize(
    ("named", "status", "says"),
    [
        ("held", 201, None),
        ("shelf-gone@0123456789ab", 422, "entry 1: no script 'shelf-gone'"),
        ("shelf-c1@0123456789ab", 422, "entry 1: the cycle pinned shelf-c1@0123456789ab"),
    ],
)
def test_llm_scripts_are_declared_at_creation_and_one_the_deploy_lacks_refused(
    world, tmp_path, monkeypatch, named, status, says
):
    """SIP-0109 §24dt: a scripted campaign's scripts enter at creation and read back in order; one
    this deploy doesn't hold, or holds at another version, is a 422 and creates nothing. Bug
    caught: the DTO dropping the field, so a scripted campaign is stored with no scripts and its
    first launch refused; or a script the deploy lacks found only at that launch."""
    raw = b"script: shelf-c1\nanswers:\n  - {task_type: development.develop, occurrence: 1, call: 1, content: x}\n"
    (tmp_path / "shelf-c1.yaml").write_bytes(raw)
    monkeypatch.setattr("squadops.llm.script.PACKAGED_SCRIPTS_DIR", tmp_path)
    held = f"shelf-c1@{script_version(raw)}"
    declared = [held if named == "held" else named]

    resp = _create(world, policy={**_POLICY, "llm_scripts": declared})

    assert resp.status_code == status, resp.json()
    read = world.client.get("/api/v1/campaigns/cmp_api000000001")
    if status == 201:
        assert read.json()["policy"]["llm_scripts"] == declared
    else:
        assert says in resp.json()["detail"]["error"]["message"]
        assert read.status_code == 404


def test_a_definition_with_a_malformed_hash_is_a_422_and_creates_nothing(world):
    resp = _create(world, definition={"path": "set-1.yaml", "sha256": "not-a-hash"})

    assert resp.status_code == 422
    assert world.client.get("/api/v1/campaigns/cmp_api000000001").status_code == 404


def test_no_identity_is_refused_once_authorization_is_configured(world):
    assert _create(world.as_(None)).status_code == 401


# --- the control log -----------------------------------------------------------------------------


async def test_the_actor_and_role_on_the_row_come_from_the_token(world):
    """Bug caught: a caller naming itself in the body — the actor is the token's, always."""
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    world.as_(_identity(Role.CAMPAIGN_SUPERVISOR, user="ripley", kind=IdentityType.SERVICE))

    resp = world.client.post(
        "/api/v1/campaigns/cmp_api000000001/pause",
        json={"reason": "watching", "idempotency_key": "k-1", "actor": "owner"},
    )

    entry = resp.json()["entry"]
    assert (entry["actor"], entry["actor_role"]) == ("ripley", "campaign-supervisor")
    paused = world.audit.events[-1]
    assert (paused.action, paused.actor_id, paused.actor_type) == (
        "campaign.pause",
        "ripley",
        "service",
    )


async def test_a_refused_operation_is_a_409_naming_its_recorded_row(world):
    """§12a: refused and recorded. Bug caught: a refusal that leaves no row, or a 500."""
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    _control(world, "pause", "k-1")

    resp = _control(world, "pause", "k-1", reason="a different reason")

    detail = resp.json()["detail"]["error"]
    log = world.client.get("/api/v1/campaigns/cmp_api000000001/control-log").json()
    assert (resp.status_code, detail["code"]) == (409, "CONTROL_OPERATION_REFUSED")
    assert detail["details"]["entry_id"] == log[-1]["entry_id"]
    assert (log[-1]["outcome"], log[-1]["refusal"]) == ("refused", "conflicting_idempotency_key")
    assert world.audit.events[-1].result == "denied"


async def test_a_repeated_operation_replays_without_a_second_row_or_audit_event(world):
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))
    first = _control(world, "pause", "k-1").json()
    audited = len(world.audit.events)

    again = _control(world, "pause", "k-1").json()

    assert again["replayed"] and again["entry"] == first["entry"]
    assert len(world.audit.events) == audited
    assert len(world.client.get("/api/v1/campaigns/cmp_api000000001/control-log").json()) == 3


# --- pause, resume, abort ------------------------------------------------------------------------


async def test_resume_returns_the_campaign_to_the_state_it_was_paused_from(world):
    """Bug caught: a resume that moves a paused building campaign anywhere but building."""
    _create(world)
    for to, key in ((CampaignState.CALIBRATING, "a"), (CampaignState.AT_PROPOSAL, "b")):
        await world.campaigns.transition("cmp_api000000001", move(to, key))
    _control(world, "pause", "k-pause")

    resumed = _control(world, "resume", "k-resume").json()

    assert resumed["campaign"]["state"] == "at_proposal"
    assert (resumed["entry"]["prior_state"], resumed["entry"]["next_state"]) == (
        "paused",
        "at_proposal",
    )


@pytest.mark.parametrize(
    ("tree", "names"),
    [
        (
            AcceptedTree("sha-cal", "cyc_cal000000001"),
            {"cycle_id": "cyc_cal000000001", "calibration_record_id": None, "commit": None},
        ),
        (
            AcceptedTree("sha-cal", calibration_record_id="calrec_0123456789ab", commit="a" * 40),
            {"cycle_id": None, "calibration_record_id": "calrec_0123456789ab", "commit": "a" * 40},
        ),
        (
            AcceptedTree("sha-cal", "cyc_inc000000001", commit="b" * 40),
            {"cycle_id": "cyc_inc000000001", "calibration_record_id": None, "commit": "b" * 40},
        ),
    ],
    ids=["a-cycles", "a-calibration-records", "a-campaign-branchs"],
)
async def test_the_campaign_read_carries_its_accepted_tree(world, tree, names):
    """§7.1: the tree every increment is proposed against and every ruling binds to is readable
    by the supervisor. Bugs caught: the response mapping leaving it out, so a ruling's binding
    cannot be built from a read; (§24cc) a read that requires a cycle, so every campaign on a
    repository-backed Project answers 500 once its calibration record is promoted; or (§24bv
    point 2) the head of a campaign branch read without its commit."""
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "a"))
    before = world.client.get("/api/v1/campaigns/cmp_api000000001").json()
    await world.campaigns.transition(
        "cmp_api000000001",
        move(
            CampaignState.CALIBRATING,
            "promote",
            operation=ControlOperation.PROMOTE,
            accepted=tree,
        ),
    )

    after = world.as_(_identity(Role.CAMPAIGN_SUPERVISOR)).client.get(
        "/api/v1/campaigns/cmp_api000000001"
    )

    assert before["accepted"] is None
    assert after.json()["accepted"] == {"identity": "sha-cal", **names}


async def test_a_resume_after_the_gate_opened_during_the_pause_returns_to_the_gate(world):
    """§9.2: a proposal submitted while the campaign was paused waits for its ruling after the
    resume. Bug caught: the resume returning to at_proposal, where no ruling is legal, so the
    submitted proposal could never be ruled on."""
    from squadops.campaigns.gate import submission
    from squadops.campaigns.models import ProposalBinding, SubmittedProposal

    _create(world)
    for to, key in ((CampaignState.CALIBRATING, "a"), (CampaignState.AT_PROPOSAL, "b")):
        await world.campaigns.transition("cmp_api000000001", move(to, key))
    _control(world, "pause", "k-pause")
    await world.campaigns.transition(
        "cmp_api000000001",
        submission(
            CampaignState.PAUSED,
            SubmittedProposal(ProposalBinding("p", 1, "h", "t"), "cyc_1", "run_p"),
        ),
    )

    resumed = _control(world, "resume", "k-resume").json()

    assert resumed["campaign"]["state"] == "awaiting_ruling"


def test_resuming_a_campaign_that_is_not_paused_is_refused_as_stale(world):
    _create(world)
    resp = _control(world, "resume", "k-resume")
    assert resp.json()["detail"]["error"]["details"]["refusal"] == "stale_state"


async def test_abort_cancels_the_launched_cycle_by_the_existing_path(world):
    """§12a: an abort is terminal and the running cycle is cancelled by the existing path.
    Bug caught: an aborted campaign whose launched cycle keeps running."""
    _create(world)
    await world.campaigns.transition(
        "cmp_api000000001",
        move(
            CampaignState.CALIBRATING,
            "k-start",
            launch=LaunchRequest(CycleKind.CALIBRATION),
        ),
    )

    async def build(intent):
        return cycle_for(intent)

    [launched] = await CampaignLauncher(
        world.campaigns, world.cycles, build, actor="l1", box_verdict=quiet_box
    ).drain()

    resp = _control(world, "abort", "k-abort").json()

    assert resp["cancelled_cycles"] == [launched.cycle_id]
    assert (await world.cycles.get_cycle(launched.cycle_id)).cancelled
    assert (resp["campaign"]["state"], resp["campaign"]["outcome"]) == ("completed", "aborted")


async def test_abort_stops_the_campaigns_remote_operations_whatever_cycle_asked(world):
    """SIP-0117 R5.30 (#3236), entered at the abort route. Bug caught (2026-11-19): the aborted
    Campaign's play stayed with the worker and ran to its end. Two ways it happens: the running
    cycle's cancel didn't reach its operations, and a cycle that had already ended is cancelled
    by nothing, so a play it left out runs on."""
    _create(world)
    await world.campaigns.transition(
        "cmp_api000000001",
        move(CampaignState.CALIBRATING, "k-start", launch=LaunchRequest(CycleKind.CALIBRATION)),
    )

    async def build(intent):
        return cycle_for(intent)

    [launched] = await CampaignLauncher(
        world.campaigns, world.cycles, build, actor="l1", box_verdict=quiet_box
    ).drain()
    registry = WorkerRegistry(MemoryWorkerRegistryStore(), clock=Clock())
    world.client.app.state.worker_registry = registry
    running_cycles = await owned(registry, launched.cycle_id, "cmp_api000000001")
    ended_cycles = await owned(registry, "cyc_ended_before", "cmp_api000000001")
    another_campaigns = await owned(registry, "cyc_elsewhere", "cmp_other")

    resp = _control(world, "abort", "k-abort").json()

    async def read(operation):
        stored = await registry.operation(operation.operation_id)
        return stored.state, stored.result.reason if stored.result else None

    unclaimed = "cancelled before a worker claimed it"
    # The running cycle's own cancel stopped its play, so the Campaign's pass found one left.
    assert (resp["cancelled_cycles"], resp["remote_operations_cancelled"]) == (
        [launched.cycle_id],
        1,
    )
    assert await read(running_cycles) == (
        OperationState.SETTLED,
        f"{unclaimed}: cycle {launched.cycle_id} was cancelled",
    )
    assert await read(ended_cycles) == (
        OperationState.SETTLED,
        f"{unclaimed}: Campaign cmp_api000000001 was aborted",
    )
    assert await read(another_campaigns) == (OperationState.QUEUED, None)
    asked_after = await registry.enqueue(
        request(),
        {"cycle_id": "cyc_new", "campaign_id": "cmp_api000000001"},
        max_attempts=1,
        only_with_worker=False,
    )
    assert isinstance(asked_after, OwnerCancelled)


async def test_abort_goes_through_and_says_so_when_its_operations_couldnt_be_asked(world):
    """The MacBook lane's review finding on #3256. Bug caught: an abort whose registry couldn't
    be asked answering 0, as if no play were out."""

    class Unreachable:
        async def cancel_owned(self, *args, **kwargs):
            raise ConnectionError("the pool is closed")

    _create(world)
    world.client.app.state.worker_registry = Unreachable()

    resp = _control(world, "abort", "k-abort").json()

    assert (resp["campaign"]["state"], resp["campaign"]["outcome"]) == ("completed", "aborted")
    assert resp["remote_operations_cancelled"] is None
    assert resp["remote_operations_cancel_failure"] == (
        "the worker registry couldn't be asked (ConnectionError): see the log"
    )


async def test_abort_leaves_a_cycle_the_campaign_ended_at_the_gate(world):
    """#3201: entered at the abort route. The campaign's increment cycle ended at the gate
    (``revision_unavailable``: its proposal returned with no revision left), so its framing and
    implementation workloads stay pending. Bug caught: the abort read it active by its pending
    workloads and cancelled it, 40 minutes after it ended (rehearsal 3, ``cyc_929c449744f1``),
    giving the cycle two endings. A second abort cancels nothing more."""
    from squadops.api.routes.cycles.mapping import cycle_reading_of
    from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd
    from squadops.cycles.models import Run

    _create(world)
    await world.campaigns.transition(
        "cmp_api000000001",
        move(
            CampaignState.CALIBRATING,
            "k-start",
            launch=LaunchRequest(CycleKind.CALIBRATION),
        ),
    )
    sequence = [
        {"type": "proposal", "gate": "progress_increment_ruling"},
        {"type": "framing", "gate": "progress_plan_review"},
        {"type": "implementation"},
    ]

    async def build(intent):
        return dataclasses.replace(
            cycle_for(intent), applied_defaults={"workload_sequence": sequence}
        )

    [launched] = await CampaignLauncher(
        world.campaigns, world.cycles, build, actor="l1", box_verdict=quiet_box
    ).drain()
    for n, status in ((1, "cancelled"), (2, "cancelled"), (3, "completed")):
        await world.cycles.create_run(
            Run(
                run_id=f"run_proposal_{n}",
                cycle_id=launched.cycle_id,
                run_number=n,
                status=status,
                initiated_by="campaign",
                resolved_config_hash="h",
                workload_type="proposal",
            )
        )
    await world.cycles.record_cycle_end(
        RecordedEnd(launched.cycle_id, "run_proposal_3", CycleStopReason.REVISION_UNAVAILABLE)
    )

    resp = _control(world, "abort", "k-abort").json()

    assert resp["cancelled_cycles"] == []
    cycle = await world.cycles.get_cycle(launched.cycle_id)
    assert not cycle.cancelled
    reading = cycle_reading_of(
        cycle,
        await world.cycles.list_runs(launched.cycle_id),
        await world.cycles.get_cycle_end(launched.cycle_id),
    )
    assert (reading.status.value, reading.recorded_ending, reading.conflict) == (
        "failed",
        CycleStopReason.REVISION_UNAVAILABLE,
        None,
    )
    again = _control(world, "abort", "k-abort-2")
    assert (again.status_code, again.json()["detail"]["error"]["details"]["refusal"]) == (
        409,
        "campaign_completed",
    )
    assert not (await world.cycles.get_cycle(launched.cycle_id)).cancelled


async def test_abort_cancels_a_cycle_waiting_between_workloads(world):
    """#2214: entered at the abort route. The campaign's increment cycle has finished its proposal
    run, and its framing workload is pending: where a supervisor aborts from. Bug caught: the
    abort judged "ended" by the latest run alone, read the cycle completed, and left it active
    while the cycle route still read it active (the 2.2 cut's diagnostic, ``cyc_7b3dedce7bc5``)."""
    from squadops.cycles.models import Run

    _create(world)
    await world.campaigns.transition(
        "cmp_api000000001",
        move(
            CampaignState.CALIBRATING,
            "k-start",
            launch=LaunchRequest(CycleKind.CALIBRATION),
        ),
    )
    sequence = [
        {"type": "proposal", "gate": "progress_increment_ruling"},
        {"type": "framing", "gate": "progress_plan_review"},
        {"type": "implementation"},
    ]

    async def build(intent):
        return dataclasses.replace(
            cycle_for(intent), applied_defaults={"workload_sequence": sequence}
        )

    [launched] = await CampaignLauncher(
        world.campaigns, world.cycles, build, actor="l1", box_verdict=quiet_box
    ).drain()
    await world.cycles.create_run(
        Run(
            run_id="run_proposal",
            cycle_id=launched.cycle_id,
            run_number=1,
            status="completed",
            initiated_by="campaign",
            resolved_config_hash="h",
            workload_type="proposal",
        )
    )

    resp = _control(world, "abort", "k-abort").json()

    assert resp["cancelled_cycles"] == [launched.cycle_id]
    assert (await world.cycles.get_cycle(launched.cycle_id)).cancelled


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"max_cycles": 0}, "max_cycles must be >= 1"),
        # A campaign whose launches could never be built is refused at its creation.
        ({"proposal_profile": "no-such-profile"}, "policy.proposal_profile"),
        ({"calibration_profile": "no-such-profile"}, "policy.calibration_profile"),
        # Or whose increments could never be ruled: the proposal workload alone (#1705 step b).
        ({"proposal_profile": "campaign-proposal"}, "must open with the proposal workload"),
    ],
)
async def test_an_invalid_policy_is_a_422_not_a_500_and_creates_nothing(world, override, message):
    """Bugs caught: a policy the domain refuses surfacing as a crash, or a campaign created
    whose first launch can only fail."""
    resp = _create(world, policy={**_POLICY, **override})
    assert resp.status_code == 422
    assert message in resp.json()["detail"]["error"]["message"]
    assert world.client.get("/api/v1/campaigns/cmp_api000000001").status_code == 404


@pytest.mark.parametrize(
    "policy",
    [
        {k: v for k, v in _POLICY.items() if k != "plan_gate"},
        {**_POLICY, "plan_gate": "auto"},
    ],
    ids=["undeclared", "unknown"],
)
def test_a_plan_gate_not_declared_as_supervised_or_tier_is_refused_at_creation(world, policy):
    """§24bj: declared, never defaulted. Bug caught: a definition that says nothing about who
    decides its plan gates created as if it had chosen, or an unknown mode accepted."""
    resp = _create(world, policy=policy)

    assert resp.status_code == 422
    assert "plan_gate" in resp.text
    assert world.client.get("/api/v1/campaigns/cmp_api000000001").status_code == 404


def test_an_unknown_campaign_is_a_404(world):
    resp = world.client.get("/api/v1/campaigns/cmp_missing")
    assert (resp.status_code, resp.json()["detail"]["error"]["code"]) == (404, "CAMPAIGN_NOT_FOUND")


class _Bus:
    def __init__(self, fail: bool = False) -> None:
        self.emitted = []
        self.fail = fail

    def emit(self, event_type, **kwargs) -> None:
        if self.fail:
            raise RuntimeError("the bus is down")
        self.emitted.append((event_type, kwargs))


async def test_each_applied_row_is_projected_as_one_event_and_a_replay_as_none(world):
    """§13's event projection. Bug caught: a replay re-announcing a transition, or a row
    projected without its operation and states."""
    bus = _Bus()
    world.client.app.state.cycle_event_bus = bus
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))

    _control(world, "pause", "k-1")
    _control(world, "pause", "k-1")

    assert [(t, k["payload"]["operation"], k["payload"]["next_state"]) for t, k in bus.emitted] == [
        ("campaign.transitioned", "create", "draft"),
        ("campaign.transitioned", "pause", "paused"),
    ]


async def test_a_failing_event_bus_fails_no_operation(world):
    world.client.app.state.cycle_event_bus = _Bus(fail=True)
    _create(world)
    await world.campaigns.transition("cmp_api000000001", move(CampaignState.CALIBRATING, "k-run"))

    resp = _control(world, "pause", "k-1")

    assert resp.status_code == 200 and resp.json()["campaign"]["state"] == "paused"


def test_a_campaign_whose_measurement_has_no_reader_is_refused(world):
    """§24ah. Bug caught: a campaign created with no target, which row 3 can never stop in
    success, so it proposes past its objective until a limit stops it, and reads exhausted."""
    body_objective = {
        "statement": "evolve group_run",
        "allowed_scope": ["backend"],
        "measurement": "two accepted increments",
        "target_accepted_increments": None,
    }

    response = _create(world, objective=body_objective)

    assert response.status_code == 422
    assert "target_accepted_increments is required" in response.json()["detail"]["error"]["message"]


# --- the box lease (SIP-0109 §9.3; #1802) ---------------------------------------------------------


async def _at_the_gate(world: _World) -> None:
    assert _create(world).status_code == 201
    for i, state in enumerate(("calibrating", "at_proposal", "awaiting_ruling")):
        await world.campaigns.transition("cmp_api000000001", move(CampaignState(state), f"g{i}"))


async def test_the_supervisor_takes_and_returns_the_box_through_its_routes(world):
    """Bug caught: a lease route that changes nothing, an acquire past the policy's expiry, or
    a lease change that never reaches the security audit."""
    from tests.unit.campaigns.builders import QuietBox

    world.client.app.state.box_reader = QuietBox()
    await _at_the_gate(world)
    world.as_(_identity(Role.CAMPAIGN_SUPERVISOR, user="operator"))
    url = "/api/v1/campaigns/cmp_api000000001/lease"

    too_long = world.client.post(
        url, json={"reason": "r", "idempotency_key": "l0", "expires_in_s": 3601}
    )
    taken = world.client.post(
        url, json={"reason": "review", "idempotency_key": "l1", "expires_in_s": 900}
    )
    read = world.client.get(url)
    returned = world.client.post(f"{url}/release", json={"reason": "done", "idempotency_key": "l2"})

    assert too_long.status_code == 422
    assert taken.status_code == 200
    assert (taken.json()["lease"]["held_by"], taken.json()["lease"]["supervisor_holds"]) == (
        "operator",
        True,
    )
    assert read.json()["supervisor_holds"] is True
    assert (returned.json()["lease"]["holder"], returned.json()["lease"]["supervisor_holds"]) == (
        "squad",
        False,
    )
    assert [e.action for e in world.audit.events if "lease" in e.action] == [
        "campaign.lease_acquire",
        "campaign.lease_release",
    ]


async def test_a_lease_asked_for_while_a_run_is_in_flight_is_refused_with_its_reason(world):
    """Bug caught: the supervisor taking the box while a cycle's run is still executing."""

    class Busy:
        async def runs_in_flight(self):
            return ("run_live",)

    world.client.app.state.box_reader = Busy()
    await _at_the_gate(world)
    resp = world.client.post(
        "/api/v1/campaigns/cmp_api000000001/lease",
        json={"reason": "review", "idempotency_key": "l1", "expires_in_s": 900},
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["error"]["details"]["refusal"] == "run_in_flight"
    assert await world.campaigns.box_lease() is None


async def test_the_owners_resume_of_a_blocked_launch_escalation_retries_the_launch(world):
    """Bug caught: an escalation over a blocked launch that the owner can only resume by naming
    an action, which would write a second intent beside the one still pending."""
    from squadops.campaigns.box import LaunchRefusal, LaunchVerdict
    from squadops.campaigns.launch_blocking import first_refusal
    from squadops.campaigns.models import CycleKind, LaunchRequest

    assert _create(world).status_code == 201
    cid = "cmp_api000000001"
    await world.campaigns.transition(cid, move(CampaignState.CALIBRATING, "c"))
    intent = (
        await world.campaigns.transition(
            cid, move(CampaignState.AT_PROPOSAL, "d", launch=LaunchRequest(CycleKind.INCREMENT))
        )
    ).intent
    blocked = first_refusal(
        await world.campaigns.get_campaign(cid),
        intent,
        LaunchVerdict(LaunchRefusal.SUPERVISOR_HOLDS_THE_BOX, ("held",)),
        actor="launcher",
    )
    await world.campaigns.transition(
        cid,
        dataclasses.replace(blocked, next_state=CampaignState.ESCALATED, idempotency_key="esc"),
    )

    resp = _control(world, "resume", "r1")

    assert resp.status_code == 200
    assert resp.json()["campaign"]["state"] == "launch_blocked"
    assert [i.state.value for i in await world.campaigns.launch_intents(cid)] == ["pending"]


# ---------------------------------------------------------------------------------------------
# The plan-review tier's escalations (SIP-0109 §24bj, §24bk, §24bl)
# ---------------------------------------------------------------------------------------------


async def _escalation(world: _World, *, ended: str | None) -> str:
    """An escalation on the created campaign, ended as ``ended`` (``None`` leaves it pending)."""
    from squadops.campaigns.escalation import EscalationIdentity, opening_transition
    from squadops.campaigns.models import CampaignTransition, ControlOperation, CycleKind
    from squadops.campaigns.plan_review_tier import plan_review_tier

    identity = EscalationIdentity(
        "cmp_api000000001", "cyc_x", "run_x", "progress_plan_review", None, None, None, "p"
    )
    verdict = plan_review_tier(
        kind=CycleKind.CALIBRATION,
        open_questions=("which order does the runs list use?",),
        footprint=("backend/main.py",),
        plan_unread=None,
        allowed_scope=("backend/**",),
        stack="fullstack_fastapi_react",
        refused_framing_runs=(),
        answered_on_record={},
        merge_decisions=merge_decisions_yaml(),
    )
    opening = opening_transition(
        identity,
        verdict,
        (("list-ordering", "which order does the runs list use?"),),
        datetime(2026, 10, 8, 15, 0, tzinfo=UTC),
    )
    await world.campaigns.transition("cmp_api000000001", opening)
    if ended is not None:
        await world.campaigns.transition(
            "cmp_api000000001",
            CampaignTransition(
                operation=ControlOperation.ESCALATION_CLOSED,
                actor="squadops",
                actor_role="sweep",
                reason="test",
                idempotency_key=f"escalation_closed:{identity.escalation_id}",
                next_state=None,
                target="run_x",
                binding={"escalation_id": identity.escalation_id, "state": ended},
            ),
        )
    return identity.escalation_id


def _answer(
    world: _World,
    escalation_id: str,
    answer: str = "insertion order",
    decision="list-ordering",
    **extra,
):
    return world.client.post(
        f"/api/v1/campaigns/cmp_api000000001/escalations/{escalation_id}/answer",
        json={"answers": {decision: answer}, "reason": "late, after the campaign", **extra},
    )


async def test_a_late_answer_is_recorded_once_against_an_expired_escalation(world):
    """§24bj's ruling 4. Bugs caught: the answer lost, or recorded twice with two texts, so a later
    gate could read either."""
    assert _create(world).status_code == 201
    escalation_id = await _escalation(world, ended="expired")

    first = _answer(world, escalation_id)
    again = _answer(world, escalation_id)
    other = _answer(world, escalation_id, "newest first")
    [listed] = world.client.get("/api/v1/campaigns/cmp_api000000001/escalations").json()

    assert first.status_code == 200 and first.json()["replayed"] is False
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert other.status_code == 422
    assert "already holds its late answer" in other.json()["detail"]["error"]["message"]
    assert (listed["state"], listed["answers"], listed["answered_by"]) == (
        "expired",
        {"list-ordering": "insertion order"},
        "human:owner",
    )
    assert listed["decision_ids"] == ["list-ordering"]


@pytest.mark.parametrize(
    ("declared", "identity_type", "answered_by"),
    [
        ({"answered_by_kind": "agent"}, IdentityType.HUMAN, "agent:owner"),
        ({}, IdentityType.HUMAN, "human:owner"),
        ({}, IdentityType.SERVICE, "service:owner"),
    ],
    ids=["an agent declares itself", "a person", "undeclared, the token's own type"],
)
async def test_a_late_answer_says_who_gave_it_as_a_gate_decision_does(
    world, declared, identity_type, answered_by
):
    """#2305, recorded as `runs gate` records a decider (#812). Bug caught: the owner's delegate
    answering with the owner's credentials and recorded as the owner, with no way to say
    otherwise. A later plan's warrant names whoever this says answered."""
    world.as_(_identity(Role.ADMIN, kind=identity_type))
    assert _create(world).status_code == 201
    escalation_id = await _escalation(world, ended="expired")

    resp = _answer(world, escalation_id, **declared)
    [listed] = world.client.get("/api/v1/campaigns/cmp_api000000001/escalations").json()

    assert resp.status_code == 200
    assert listed["answered_by"] == answered_by


async def test_a_late_answer_refuses_a_kind_it_cannot_record(world):
    """The edge: the declared kind is the gate's vocabulary. Bug caught: any string stored as the
    kind of whoever answered, which the warrant then repeats."""
    assert _create(world).status_code == 201
    escalation_id = await _escalation(world, ended="expired")

    resp = _answer(world, escalation_id, answered_by_kind="system")
    [listed] = world.client.get("/api/v1/campaigns/cmp_api000000001/escalations").json()

    assert resp.status_code == 422
    assert listed["answers"] == {}


async def test_an_answer_after_the_campaign_ended_is_recorded_and_reopens_nothing(world):
    """An escalation pending when its campaign ended reads cancelled, and takes a late answer;
    the campaign stays completed."""
    assert _create(world).status_code == 201
    escalation_id = await _escalation(world, ended=None)
    abort = world.client.post(
        "/api/v1/campaigns/cmp_api000000001/abort",
        json={"reason": "stop", "idempotency_key": "abort-1"},
    )
    assert abort.status_code == 200

    resp = _answer(world, escalation_id)

    assert resp.status_code == 200
    campaign_now = world.client.get("/api/v1/campaigns/cmp_api000000001").json()
    assert campaign_now["state"] == "completed"
    [listed] = world.client.get("/api/v1/campaigns/cmp_api000000001/escalations").json()
    assert (listed["state"], listed["answers"]) == (
        "cancelled",
        {"list-ordering": "insertion order"},
    )


@pytest.mark.parametrize(
    ("ended", "answer", "decision", "known", "message"),
    [
        (None, "insertion order", "list-ordering", True, "a pending one is answered at its gate"),
        ("resolved", "insertion order", "list-ordering", True, "only an expired or cancelled one"),
        ("expired", "   ", "list-ordering", True, "states nothing"),
        ("expired", "insertion order", "list-ordering", False, "no escalation with that id"),
        ("expired", "insertion order", "run-paging", True, "are not among them"),
    ],
    ids=["pending", "resolved", "blank", "unknown", "a decision it did not ask"],
)
async def test_a_late_answer_with_nothing_to_answer_is_a_422_and_records_nothing(
    world, ended, answer, decision, known, message
):
    """§24bm adds the last case. Bug caught: an answer attached to a decision the escalation never
    asked, which a later launch would carry into a plan as if the owner had answered it."""
    assert _create(world).status_code == 201
    escalation_id = await _escalation(world, ended=ended)

    resp = _answer(world, escalation_id if known else "esc_000000000000", answer, decision)

    assert resp.status_code == 422
    assert message in resp.json()["detail"]["error"]["message"]
    [listed] = world.client.get("/api/v1/campaigns/cmp_api000000001/escalations").json()
    assert listed["answers"] == {}


@pytest.mark.parametrize(
    ("work_class", "said"),
    [
        (None, "objective.work_class is required"),
        ({"prd_tier": "tier-4", "attendance": "unattended"}, "prd_tier"),
        ({"prd_tier": "tier-1", "attendance": "sometimes"}, "attendance"),
        ({"prd_tier": "tier-1", "attendance": "attended", "stack": "x"}, "stack"),
    ],
    ids=["undeclared", "an-unknown-tier", "an-unknown-attendance", "an-extra-key"],
)
def test_a_campaign_without_its_declared_work_class_is_refused(world, work_class, said):
    """SIP-0113 §4.6 (the owner's ruling of 2026-10-18). Bug caught: a campaign created with no
    class, or one outside the ruled vocabulary, that AOR can never group with its like."""
    objective = {
        "statement": "evolve group_run",
        "allowed_scope": ["backend"],
        "measurement": "two accepted increments",
        "target_accepted_increments": 2,
        "work_class": work_class,
    }

    response = _create(world, objective=objective)

    assert response.status_code == 422
    assert said in json.dumps(response.json())
    assert world.client.get("/api/v1/campaigns/cmp_api000000001").status_code == 404


def test_a_campaigns_declared_work_class_reads_back(world):
    """Bug caught: the class accepted at creation and dropped on the way to the store or the
    response, so the digest's AOR has nothing to group by."""
    assert _create(world).status_code == 201

    read = world.client.get("/api/v1/campaigns/cmp_api000000001").json()

    assert read["objective"]["work_class"] == {"prd_tier": "tier-1", "attendance": "unattended"}


def test_a_campaign_on_an_archived_project_is_refused_at_its_creation(world):
    """SIP-0112 FR-16 (E.4.5, #2709). Bug caught: an archived Project taking a Campaign that is
    refused only at its first launch, after its creation is on the record as accepted."""
    import dataclasses
    from unittest.mock import AsyncMock

    from squadops.projects.models import ProjectLifecycleStatus

    registry = world.client.app.state.project_registry
    held = asyncio.run(registry.get_project("group_run"))
    archived = AsyncMock(wraps=registry)
    archived.get_project.return_value = dataclasses.replace(
        held, lifecycle_status=ProjectLifecycleStatus.ARCHIVED
    )
    world.client.app.state.project_registry = archived

    resp = _create(world)

    assert resp.status_code == 409, resp.json()
    assert resp.json()["detail"]["error"]["code"] == "PROJECT_NOT_READY"
    assert world.client.get("/api/v1/campaigns/cmp_api000000001").status_code == 404
