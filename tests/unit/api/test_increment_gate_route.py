"""The increment ruling through the existing gate path (SIP-0109 §9.2, §13; #1801).

``POST /api/v1/projects/{p}/cycles/{c}/runs/{r}/gates/progress_increment_ruling``, entered at the HTTP
surface with the real authorization adapter, over the memory registries. The campaign is at the
gate with a submitted proposal; what each ruling leaves on the campaign and on the run is read
back.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles import runs_router
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.gate import INCREMENT_RULING_GATE, submission
from squadops.campaigns.ledger import ledger
from squadops.campaigns.models import (
    AcceptedTree,
    CampaignState,
    ControlOperation,
    ProposalBinding,
    SubmittedProposal,
)
from squadops.cycles.models import Cycle, Gate, GateDecision, Run, TaskFlowPolicy
from tests.unit.campaigns.builders import campaign, move, policy

pytestmark = pytest.mark.auth

NOW = datetime(2026, 10, 2, 14, 0, tzinfo=UTC)
CID = "cmp_route0000001"
BINDING = {
    "proposal_id": "prop_cap",
    "version": 1,
    "content_hash": "hash-cap-v1",
    "baseline_tree": "sha-accepted",
}
_GATES = (
    Gate(INCREMENT_RULING_GATE, "the supervisor's ruling", ()),
    Gate("progress_plan_review", "the plan review", ()),
)


def _identity(role: str) -> Identity:
    return Identity(
        user_id=f"user-{role}",
        display_name=role,
        roles=(role,),
        scopes=tuple(sorted(scopes_for_roles((role,)))),
        identity_type=IdentityType.HUMAN,
    )


class _World:
    def __init__(self) -> None:
        self.campaigns = MemoryCampaignRegistry()
        self.cycles = MemoryCycleRegistry()
        self.identity = _identity(Role.CAMPAIGN_SUPERVISOR)
        app = FastAPI()
        world = self

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = world.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(runs_router)
        register_domain_error_handlers(app)
        app.state.campaign_registry = self.campaigns
        app.state.cycle_registry = self.cycles
        app.state.artifact_vault = AsyncMock()
        app.state.authz_port = KeycloakAuthzAdapter()
        self.client = TestClient(app)

    def rule(self, gate: str = INCREMENT_RULING_GATE, **body):
        payload = {
            "decision": "approved",
            "notes": "the footprint stays inside the create view",
            "binding": BINDING,
            "idempotency_key": "rule-1",
            **body,
        }
        return self.client.post(
            f"/api/v1/projects/group_run/cycles/cyc_inc/runs/run_prop/gates/{gate}",
            json={k: v for k, v in payload.items() if v is not None},
        )

    async def gate_decisions(self) -> list[tuple[str, str]]:
        run = await self.cycles.get_run("run_prop")
        return [(d.gate_name, d.decision) for d in run.gate_decisions]


@pytest.fixture
async def world() -> _World:
    w = _World()
    await w.campaigns.create_campaign(
        campaign(CID), actor="owner", actor_role="owner", reason="r", idempotency_key="create"
    )
    await at_the_gate(w)
    return w


async def at_the_gate(w: _World, backlog: dict | None = None, gaps: tuple[str, ...] = ()) -> None:
    """The created campaign calibrated and its proposal submitted from ``run_prop``, its cycle and
    run recorded. ``backlog``: the item and revision a goal-set Campaign's submission records
    (SIP-0115 §5.5a)."""
    await w.campaigns.transition(CID, move(CampaignState.CALIBRATING, "cal"))
    await w.campaigns.transition(
        CID,
        move(
            CampaignState.CALIBRATING,
            "promote",
            operation=ControlOperation.PROMOTE,
            accepted=AcceptedTree("sha-accepted", "cyc_cal"),
        ),
    )
    await w.campaigns.transition(CID, move(CampaignState.AT_PROPOSAL, "propose"))
    await w.campaigns.transition(
        CID,
        submission(
            CampaignState.AT_PROPOSAL,
            SubmittedProposal(ProposalBinding(**BINDING), "cyc_inc", "run_prop", gaps=gaps),
            backlog,
        ),
    )
    await record_the_proposal_run(w)


async def record_the_proposal_run(w: _World, campaign_id: str = CID) -> None:
    """The increment cycle ``cyc_inc`` and its proposal run ``run_prop``, as the cycle registry
    holds them while the gate waits."""
    await w.cycles.create_cycle(
        Cycle(
            cycle_id="cyc_inc",
            project_id="group_run",
            created_at=NOW,
            created_by="launcher",
            prd_ref=None,
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential", gates=_GATES),
            build_strategy="fresh",
            campaign_id=campaign_id,
            kind="increment",
        )
    )
    await w.cycles.create_run(
        Run(
            run_id="run_prop",
            cycle_id="cyc_inc",
            run_number=1,
            status="completed",
            initiated_by="system",
            resolved_config_hash="cfg",
            workload_type="proposal",
        )
    )


@pytest.mark.parametrize(
    ("role", "gate", "status"),
    [
        (Role.CAMPAIGN_SUPERVISOR, INCREMENT_RULING_GATE, 200),
        (Role.ADMIN, INCREMENT_RULING_GATE, 200),
        # An operator writes cycles, and never rules an increment.
        (Role.OPERATOR, INCREMENT_RULING_GATE, 403),
        (Role.CAMPAIGN_TRIAGE, INCREMENT_RULING_GATE, 403),
        # #2837: the supervisor answers a campaign cycle's plan gate, as the runbook says; it
        # writes no other gate, and no plan gate outside a campaign (the test below).
        (Role.CAMPAIGN_SUPERVISOR, "progress_plan_review", 200),
        (Role.CAMPAIGN_TRIAGE, "progress_plan_review", 403),
    ],
)
async def test_the_increment_gate_is_the_supervisors_and_only_that_gate(world, role, gate, status):
    """The owner's ruling (10-02): the supervisor rules at the increment gate, with no cycle
    writes. Bug caught: the gate route's cycles:write letting an operator approve an increment,
    or campaigns:supervise opening every gate."""
    world.identity = _identity(role)
    body = {} if gate == INCREMENT_RULING_GATE else {"binding": None, "idempotency_key": None}
    assert world.rule(gate, **body).status_code == status


async def test_a_stale_ruling_is_refused_recorded_and_decides_nothing(world):
    """§19 criterion 5: no increment builds without a ruling bound to its current proposal.
    Bug caught: the gate decision recorded before (or despite) the binding check — the executor
    would build on it."""
    resp = world.rule(binding={**BINDING, "content_hash": "hash-edited"})

    log = await world.campaigns.control_log(CID)
    assert resp.status_code == 409
    assert resp.json()["detail"]["error"]["details"]["refusal"] == "stale_binding"
    assert (log[-1].operation, log[-1].refusal) == ("rule", "stale_binding")
    assert await world.gate_decisions() == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {
            "decision": "rejected",
            "classification": "scope_too_large",
        },
    ],
    ids=["approved", "rejected"],
)
async def test_a_ruling_on_a_cancelled_cycle_is_refused_before_its_row(world, body):
    """#3568 (§24fg): the ruling's control-log row comes before the run's gate decision, so a
    refusal of the second alone left the campaign ``building`` with nothing running, or
    ``at_proposal`` for a launch nobody asked for. The cycle was cancelled and its campaign hasn't
    heard yet, which is when a ruling can still arrive."""
    await world.cycles.cancel_cycle("cyc_inc", by="human:op")

    resp = world.rule(**body)

    error = resp.json()["detail"]["error"]
    assert (resp.status_code, error["code"]) == (409, "RUN_TERMINAL")
    assert "cycle cyc_inc was cancelled" in error["message"]
    log = await world.campaigns.control_log(CID)
    assert [e for e in log if e.operation is ControlOperation.RULE] == []
    assert await world.gate_decisions() == []
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.AWAITING_RULING


async def test_a_ruling_repeated_after_its_cycle_was_cancelled_replays(world):
    """A client that lost its answer asks again with the same key. Bug caught: the cancel turning
    a ruling already made into a refusal, so the client believes nothing was ruled."""
    first = world.rule()
    await world.cycles.cancel_cycle("cyc_inc", by="human:op")

    again = world.rule()

    rules = [e for e in await world.campaigns.control_log(CID) if e.operation == "rule"]
    assert (first.status_code, again.status_code) == (200, 200)
    assert len(rules) == 1
    assert await world.gate_decisions() == [(INCREMENT_RULING_GATE, "approved")]


@pytest.mark.parametrize(
    ("body", "leaves"),
    [
        ({}, CampaignState.BUILDING),
        (
            {"decision": "rejected", "classification": "scope_too_large"},
            CampaignState.AT_PROPOSAL,
        ),
    ],
    ids=["approved", "rejected"],
)
async def test_a_ruling_on_a_paused_campaign_waits_for_its_resume(world, body, leaves):
    """§17, §24fp: a pause is lifted by its resume alone. Bugs caught: the supervisor's ruling
    moving the campaign out of the owner's pause and the increment built (or the next one proposed)
    while the owner believes it stands still; and the ruling lost, so that once resumed the same
    request is refused."""
    await world.campaigns.transition(
        CID, move(CampaignState.PAUSED, "k-pause", operation=ControlOperation.PAUSE)
    )

    paused = world.rule(**body)

    error = paused.json()["detail"]["error"]
    assert (paused.status_code, error["details"]["refusal"]) == (409, "stale_state")
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.PAUSED
    assert await world.gate_decisions() == []

    await world.campaigns.transition(
        CID, move(CampaignState.AWAITING_RULING, "k-resume", operation=ControlOperation.RESUME)
    )
    assert world.rule(**body).status_code == 200
    assert (await world.campaigns.get_campaign(CID)).state is leaves
    assert len(await world.gate_decisions()) == 1


async def test_an_approval_records_one_row_and_one_decision_and_a_repeat_neither(world):
    first = world.rule()
    again = world.rule()

    rules = [e for e in await world.campaigns.control_log(CID) if e.operation == "rule"]
    assert (first.status_code, again.status_code) == (200, 200)
    assert len(rules) == 1
    assert rules[0].actor == "user-campaign-supervisor"
    assert await world.gate_decisions() == [(INCREMENT_RULING_GATE, "approved")]
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.BUILDING


@pytest.mark.parametrize(
    ("gate", "body", "message"),
    [
        (INCREMENT_RULING_GATE, {"binding": None}, "requires binding"),
        (INCREMENT_RULING_GATE, {"notes": " "}, "the ruling's reason"),
        (INCREMENT_RULING_GATE, {"waived_checks": ["tests_pass"]}, "takes no waiver"),
        ("progress_plan_review", {}, "belong to the progress_increment_ruling gate only"),
        # SIP-0109 §24bi (the 2.2 plan's D2): a return names what went wrong, or says none fits.
        (
            INCREMENT_RULING_GATE,
            {"decision": "returned_for_revision"},
            "carries its classification",
        ),
        (INCREMENT_RULING_GATE, {"decision": "rejected"}, "carries its classification"),
        (
            INCREMENT_RULING_GATE,
            {"decision": "rejected", "classification": "unclassified"},
            "carries a rationale",
        ),
        (
            INCREMENT_RULING_GATE,
            {"decision": "returned_for_revision", "classification": "bad_luck"},
            "unknown classification",
        ),
        (INCREMENT_RULING_GATE, {"classification": "scope_too_large"}, "carries none"),
    ],
)
async def test_a_malformed_ruling_is_a_422_and_records_nothing(world, gate, body, message):
    """Bugs caught for §24bi: a return recorded with no class, so Cross-Cycle Memory observes it
    as unclassified with nothing to say why (SIP-0110 §0.4); a novel defect forced into a class by
    a vocabulary with no way out; or a class on an approval, which has nothing wrong to name."""
    world.identity = _identity(Role.ADMIN)
    resp = world.rule(gate, **body)

    assert resp.status_code == 422
    assert message in resp.json()["detail"]["error"]["message"]
    assert await world.gate_decisions() == []
    log = await world.campaigns.control_log(CID)
    assert not [e for e in log if e.operation is ControlOperation.RULE]


@pytest.mark.parametrize(
    ("body", "recorded"),
    [
        (
            {"decision": "returned_for_revision", "classification": "scope_too_large"},
            {"classification": "scope_too_large"},
        ),
        (
            {
                "decision": "rejected",
                "classification": "unclassified",
                "classification_rationale": "the delta names a route the manifest forbids",
            },
            {
                "classification": "unclassified",
                "classification_rationale": "the delta names a route the manifest forbids",
            },
        ),
        ({"decision": "approved"}, {}),
    ],
)
async def test_a_returns_classification_rides_its_ruling_row(world, body, recorded):
    """§24bi, entered at the gate route. Bugs caught: the class accepted and then dropped, so the
    ledger and Cross-Cycle Memory read the return as unclassified; or kept on the row and never
    read into the ledger (#3749)."""
    resp = world.rule(**body)

    log = await world.campaigns.control_log(CID)
    [row] = [e for e in log if e.operation is ControlOperation.RULE]
    assert resp.status_code == 200
    assert {k: v for k, v in row.binding.items() if k.startswith("classification")} == recorded
    listed = ledger(log)[-1].classification or {}
    assert listed.get("classification") == recorded.get("classification")
    if "classification_rationale" in recorded:
        assert listed["reason"] == recorded["classification_rationale"]


async def test_the_supervisor_answers_no_plan_gate_outside_a_campaign(world):
    """#2837's boundary. Bug caught: campaigns:supervise answering the plan gate of an operator's
    own cycle, which stays a cycle write (the owner's ruling of 2026-10-02, narrowed to campaign
    cycles only)."""
    cycle = await world.cycles.get_cycle("cyc_inc")
    await world.cycles.create_cycle(
        dataclasses.replace(cycle, cycle_id="cyc_own", campaign_id=None, kind=None)
    )
    await world.cycles.create_run(
        Run(
            run_id="run_own",
            cycle_id="cyc_own",
            run_number=1,
            status="completed",
            initiated_by="operator",
            resolved_config_hash="cfg",
            workload_type="planning",
        )
    )
    resp = world.client.post(
        "/api/v1/projects/group_run/cycles/cyc_own/runs/run_own/gates/progress_plan_review",
        json={"decision": "approved", "notes": "n"},
    )
    assert resp.status_code == 403
    assert "cycles:write" in resp.text
    assert (await world.cycles.get_run("run_own")).gate_decisions == ()


# --- SIP-0109 §24da (#2891): the plan_gate class, at the gate's answer path ----------------------


async def _escalated_gate(
    declared: tuple[str, ...], *, owner_paused: bool = False, opened_at: datetime | None = None
) -> _World:
    """A campaign whose plan gate on ``run_prop`` the tier escalated, declaring ``declared``.
    The escalation opened ``opened_at``: just now unless a test says when, since a decision is
    read against the ruling bound from its opening (§24eh)."""
    from squadops.campaigns.models import CampaignTransition

    w = _World()
    await w.campaigns.create_campaign(
        campaign(CID, policy=policy(unattended_resume=declared)),
        actor="owner", actor_role="admin", reason="r", idempotency_key="create",
    )  # fmt: skip
    await at_the_gate(w)
    identity = {
        "campaign_id": CID, "cycle_id": "cyc_inc", "run_id": "run_prop",
        "gate_name": "progress_plan_review", "proposal_id": "prop_cap", "proposal_version": 1,
        "baseline": "sha-accepted", "plan_identity": "p",
    }  # fmt: skip
    await w.campaigns.transition(
        CID,
        CampaignTransition(
            operation=ControlOperation.ESCALATION_OPENED,
            actor="squadops",
            actor_role="executor",
            reason="the tier could not approve",
            idempotency_key="escalation:esc_plangate001",
            next_state=None,
            target="run_prop",
            binding={
                "escalation_id": "esc_plangate001", "identity": identity,
                "failed": [{"condition": "no_open_question", "reading": "a question"}],
                "questions": ["which order?"], "decision_ids": ["order"],
                "opened_at": (opened_at or datetime.now(UTC)).isoformat(),
            },
        ),
    )  # fmt: skip
    if owner_paused:
        await w.campaigns.transition(
            CID, move(CampaignState.PAUSED, "owner-pause", operation=ControlOperation.PAUSE,
                      actor="owner", actor_role="admin"),
        )  # fmt: skip
    return w


@pytest.mark.parametrize(
    ("declared", "owner_paused", "status", "outcome", "why"),
    [
        (("plan_gate",), False, 200, "applied", None),
        (("in_cycle_failure",), False, 403, "refused", "does not declare plan_gate"),
        (("plan_gate",), True, 403, "refused", "paused by the owner"),
    ],
    ids=["declared", "undeclared", "owner-paused"],
)
async def test_the_operator_answers_an_escalated_plan_gate_only_under_its_grant(
    declared, owner_paused, status, outcome, why
):
    """Wiring at the gate route (§24da's ``plan_gate``): the operator's answer to a gate the tier
    escalated is a delegated resume, recorded before the gate is decided; undeclared, or under the
    owner's pause, it is refused 403 with the reason, recorded, and the gate stays undecided.
    Bugs caught: #2837's supervisor answer bypassing the campaign's declaration, or a refused
    answer that still decides the gate."""
    w = await _escalated_gate(declared, owner_paused=owner_paused)

    resp = w.client.post(
        "/api/v1/projects/group_run/cycles/cyc_inc/runs/run_prop/gates/progress_plan_review",
        json={"decision": "approved", "notes": "the requirements answer it: ascending"},
    )

    assert resp.status_code == status, resp.json()
    # The answer's own row. A decided gate then ends its escalation, in a row after it (§24eh).
    *_, row = [
        e for e in await w.campaigns.control_log(CID) if e.operation is ControlOperation.RESUME
    ]
    assert (row.operation, row.outcome, row.binding["class"], row.binding["move"]) == (
        ControlOperation.RESUME, outcome, "plan_gate", "gate_answer",
    )  # fmt: skip
    assert row.binding["escalation"]["escalation_id"] == "esc_plangate001"
    assert row.binding["definition_hash"] == (await w.campaigns.control_log(CID))[0].request_hash
    decisions = await w.gate_decisions()
    if why is None:
        assert decisions == [("progress_plan_review", "approved")]
    else:
        assert resp.json()["detail"]["error"]["code"] == "RESUME_NOT_DELEGATED"
        assert why in row.binding["why"]
        assert decisions == []


async def _cancelled(w: _World) -> None:
    await w.cycles.supersede_run("run_prop")


async def _decided_otherwise(w: _World) -> None:
    await w.cycles.record_gate_decision(
        "run_prop",
        GateDecision(
            gate_name="progress_plan_review", decision="rejected", decided_by="owner",
            decided_at=NOW,
        ),
    )  # fmt: skip


async def _nothing(w: _World) -> None:
    return None


@pytest.mark.parametrize(
    ("before", "body", "status"),
    [
        (_nothing, {"idempotency_key": "not-this-gates"}, 422),
        (_nothing, {"classification": "scope"}, 422),
        (_nothing, {"waived_checks": ["tests_pass"]}, 422),
        (_cancelled, {}, 409),
        (_decided_otherwise, {}, 409),
    ],
    ids=["an-increment-field", "a-classification", "a-bad-waiver", "a-cancelled-run", "decided"],
)
async def test_an_answer_that_cant_happen_records_no_delegated_row(before, body, status):
    """§24da's row says the operator answered the gate, so it is written only for an answer that
    happens. Bug caught (the review of #2914): the row was committed before the route read the
    request, so a plan-gate request carrying an increment field applied a delegated answer, was
    refused 422, and left the digest reporting an answer that never happened. The registry's own
    refusals are the same lie one step later."""
    w = await _escalated_gate(("plan_gate",))
    await before(w)
    decisions = await w.gate_decisions()

    resp = w.client.post(
        "/api/v1/projects/group_run/cycles/cyc_inc/runs/run_prop/gates/progress_plan_review",
        json={"decision": "approved", "notes": "ascending", **body},
    )

    assert resp.status_code == status, resp.json()
    log = await w.campaigns.control_log(CID)
    assert [e for e in log if e.operation is ControlOperation.RESUME] == []
    assert await w.gate_decisions() == decisions


async def test_a_refused_delegation_is_recorded_even_when_the_gate_cant_be_decided():
    """The verdict comes before the preflight: every refusal is a row (D6), whatever else was
    wrong with the answer. Bug caught: the preflight moved ahead of the verdict, so the operator's
    undelegated answer to a cancelled run left no record it was asked."""
    w = await _escalated_gate(("in_cycle_failure",))
    await _cancelled(w)

    resp = w.client.post(
        "/api/v1/projects/group_run/cycles/cyc_inc/runs/run_prop/gates/progress_plan_review",
        json={"decision": "approved", "notes": "ascending"},
    )

    assert resp.status_code == 403, resp.json()
    *_, row = await w.campaigns.control_log(CID)
    assert (row.operation, row.outcome) == (ControlOperation.RESUME, "refused")


async def test_a_retried_answer_replays_its_row_and_decides_once():
    """The registry's no-op on the same decision passes the preflight, and the row's key replays.
    Bug caught: the preflight refusing a retry of an answer that already landed."""
    w = await _escalated_gate(("plan_gate",))
    url = "/api/v1/projects/group_run/cycles/cyc_inc/runs/run_prop/gates/progress_plan_review"
    answer = {"decision": "approved", "notes": "ascending"}

    first, second = w.client.post(url, json=answer), w.client.post(url, json=answer)

    assert (first.status_code, second.status_code) == (200, 200), second.json()
    log = await w.campaigns.control_log(CID)
    assert len([e for e in log if e.operation is ControlOperation.RESUME]) == 1
    assert await w.gate_decisions() == [("progress_plan_review", "approved")]


async def test_a_plan_gate_no_escalation_holds_is_answered_as_before_and_records_nothing(world):
    """#2837 unchanged: a campaign cycle's plan gate the tier did not escalate is the supervisor's,
    with no grant needed and no resume row."""
    rows = len(await world.campaigns.control_log(CID))

    resp = world.rule("progress_plan_review", binding=None, idempotency_key=None)

    assert resp.status_code == 200
    assert len(await world.campaigns.control_log(CID)) == rows
