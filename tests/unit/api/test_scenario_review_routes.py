"""Whoever evaluates held out is kept apart from whoever builds (SIP-0113 §10ah; #3534).

Entered at the routes with a reviewer's token, over the in-memory registries. Every refusal is read
for the suite's held-out marker, and against the security audit's own record of it.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.scenarios.memory_scenario_store import MemoryScenarioStore
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.scenarios import evaluations_router, router
from squadops.auth.models import ROLE_SCOPES, Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.models import ControlOutcome
from squadops.scenarios.evaluation import EvaluationRecord
from squadops.scenarios.evidence import ScenarioEvidence
from squadops.scenarios.separation import MAY_ACCOMPANY_REVIEW
from tests.unit.scenarios.suite_fixtures import HELD_OUT, SUITE

pytestmark = pytest.mark.auth

CAMPAIGN = "cmp_reviewed0001"
EVIDENCE = "/api/v1/scenario-evaluations/{}/evidence"


class _Row:
    """A record with only the fields the check reads."""

    def __init__(self, **fields) -> None:
        self.__dict__.update(fields)


class _Campaigns:
    def __init__(self) -> None:
        self.log: list[_Row] = []

    async def control_log(self, campaign_id):
        assert campaign_id == CAMPAIGN
        return self.log

    async def launch_intents(self, campaign_id):
        assert campaign_id == CAMPAIGN
        return [_Row(cycle_id="cyc_one"), _Row(cycle_id=None)]


class _Cycles:
    def __init__(self) -> None:
        self.decided_by: tuple[str, ...] = ()

    async def list_runs(self, cycle_id):
        assert cycle_id == "cyc_one"
        return [_Row(gate_decisions=[_Row(decided_by=who) for who in self.decided_by])]


class _Audit:
    def __init__(self) -> None:
        self.events: list = []

    def record(self, event) -> None:
        self.events.append(event)


class _World:
    def __init__(self) -> None:
        self.store, self.audit = MemoryScenarioStore(), _Audit()
        self.campaigns, self.cycles = _Campaigns(), _Cycles()
        self.identity: Identity | None = None
        world, app = self, FastAPI()

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = world.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(router)
        app.include_router(evaluations_router)
        register_domain_error_handlers(app)
        app.state.scenario_store = self.store
        app.state.authz_port = KeycloakAuthzAdapter()
        app.state.audit_port = self.audit
        app.state.campaign_registry, app.state.cycle_registry = self.campaigns, self.cycles
        self.client = TestClient(app)
        self.digest = self.as_("owner", Role.ADMIN).post("/api/v1/scenario-suites", json=SUITE)
        self.digest = self.digest.json()["digest"]
        self.of_campaign = self._evaluation("evl_campaign0001", CAMPAIGN)
        self.of_no_campaign = self._evaluation("evl_standalone01", None)

    def _evaluation(self, evaluation_id: str, campaign_id: str | None) -> str:
        record = EvaluationRecord(
            evaluation_id=evaluation_id, project_id="group_run", campaign_id=campaign_id,
            cycle_id="cyc_one", evaluated_tree_identity="a" * 64,
            previous_accepted_tree_identity=None, suite_digest=self.digest, outcomes=(),
            evaluated_at=datetime(2026, 12, 21, tzinfo=UTC),
        )  # fmt: skip
        item = ScenarioEvidence("join-from-the-page", 3, b"\x89PNG", "button", (),
                                (f"driver: {HELD_OUT}",), (), ())  # fmt: skip
        asyncio.run(self.store.save_evaluation(record))
        asyncio.run(self.store.save_evidence(evaluation_id, [item]))
        return EVIDENCE.format(evaluation_id)

    def as_(self, user_id: str, *roles: str) -> TestClient:
        self.identity = Identity(
            user_id=user_id,
            display_name=user_id,
            roles=roles,
            scopes=tuple(sorted(scopes_for_roles(roles))),
            identity_type=IdentityType.SERVICE,
        )
        return self.client

    def reviewing(self) -> list[str]:
        return [
            f"/api/v1/scenario-suites/{self.digest}/content",
            self.of_campaign,
            self.of_no_campaign,
        ]


def _code(response) -> str:
    return response.json()["detail"]["error"]["code"]


def test_a_reviewer_reads_the_steps_and_the_evidence_and_can_change_neither():
    """The custodian's whole reach. Bug caught: a reviewer that can approve the suite it evaluates
    with, purge the evidence of its evaluation or draft the next one."""
    w = _World()
    reviewer = w.as_("custodian", Role.OUTCOME_REVIEWER)

    read = [reviewer.get(path) for path in w.reviewing()]
    acts = [
        reviewer.post(f"/api/v1/scenario-suites/{w.digest}/approval"),
        reviewer.post("/api/v1/scenario-suites", json=SUITE),
        reviewer.post(
            "/api/v1/scenario-evaluations/evidence/purge", json={"before": "2027-01-01T00:00:00Z"}
        ),
    ]

    assert [r.status_code for r in read] == [200, 200, 200]
    assert all(HELD_OUT in r.text for r in read)
    assert [(r.status_code, _code(r)) for r in acts] == [(403, "FORBIDDEN")] * 3
    assert len(w.as_("owner", Role.ADMIN).get(w.of_campaign).json()) == 1


@pytest.mark.parametrize("role", sorted(set(ROLE_SCOPES) - MAY_ACCOMPANY_REVIEW))
def test_a_reviewer_that_also_implements_is_refused_on_every_reviewing_route(role):
    """Every role the code defines but the readers', so one added later is refused until it is
    named. Bug caught: one token holding both sides, which reads the steps its own work is judged
    by, however little else its reviewing role lets it do."""
    w = _World()
    both = w.as_("one-client", Role.OUTCOME_REVIEWER, role)

    refused = [both.get(path) for path in w.reviewing()]

    assert [(r.status_code, _code(r)) for r in refused] == [(403, "REVIEWER_ALSO_IMPLEMENTS")] * 3
    assert not any(HELD_OUT in r.text for r in refused)
    assert [(e.actor_id, e.result, e.denial_reason) for e in w.audit.events] == [
        ("one-client", "denied", "REVIEWER_ALSO_IMPLEMENTS")
    ] * 3


def test_a_review_scope_on_an_implementers_own_token_is_refused_without_the_reviewers_role():
    """A token's scopes are its own and its roles' together. Bug caught: the check asking whether
    the reviewer's role is held, so ``scenarios:review`` granted straight to the supervisor's
    client passes."""
    w = _World()
    client = w.as_("supervisor", Role.CAMPAIGN_SUPERVISOR)
    w.identity = Identity("supervisor", "supervisor", (Role.CAMPAIGN_SUPERVISOR,),
                          (*w.identity.scopes, "scenarios:review"))  # fmt: skip

    assert _code(client.get(w.reviewing()[0])) == "REVIEWER_ALSO_IMPLEMENTS"


def test_the_owner_who_also_holds_operator_still_reads_what_they_approve():
    """The admin account of every realm export also carries ``operator``. Bug caught: the refusal of
    mixed roles read literally, which locks the owner out of the suite they are to approve."""
    w = _World()
    w.campaigns.log = [_Row(actor="owner", outcome=ControlOutcome.APPLIED)]
    owner = w.as_("owner", Role.ADMIN, Role.OPERATOR, Role.VIEWER)

    assert [owner.get(path).status_code for path in w.reviewing()] == [200, 200, 200]
    both = w.as_("owner", Role.ADMIN, Role.OPERATOR, Role.OUTCOME_REVIEWER)
    assert _code(both.get(w.of_campaign)) == "REVIEWER_ALSO_IMPLEMENTS"


@pytest.mark.parametrize("decided_as", ["service", "agent"])
@pytest.mark.parametrize("where", ["control log", "a run's gate"])
def test_a_reviewer_who_acted_in_the_campaign_is_refused_its_evaluations_alone(where, decided_as):
    """Bug caught: a ruling at a plan gate unseen, since it is on the run and writes no control-log
    row; or its ``{actor}:{principal}`` compared whole with the token's bare id, which never
    matches, so nobody is ever refused."""
    w = _World()
    if where == "control log":
        w.campaigns.log = [_Row(actor="custodian", outcome=ControlOutcome.APPLIED)]
    else:
        w.cycles.decided_by = ("system:progress_plan_review", f"{decided_as}:custodian")
    reviewer = w.as_("custodian", Role.OUTCOME_REVIEWER)

    refused, other = reviewer.get(w.of_campaign), reviewer.get(w.of_no_campaign)

    assert (refused.status_code, _code(refused)) == (403, "REVIEWER_ACTED_IN_CAMPAIGN")
    assert HELD_OUT not in refused.text
    assert other.status_code == 200
    assert [(e.resource_id, e.result, e.denial_reason) for e in w.audit.events] == [
        ("evl_campaign0001", "denied", "REVIEWER_ACTED_IN_CAMPAIGN"),
        ("evl_standalone01", "success", None),
    ]


def test_a_refused_attempt_and_another_principals_act_refuse_nobody():
    """Bug caught: a control operation the registry refused read as an act, or a principal whose id
    only contains the reviewer's."""
    w = _World()
    w.campaigns.log = [
        _Row(actor="custodian", outcome=ControlOutcome.REFUSED),
        _Row(actor="custodian-2", outcome=ControlOutcome.APPLIED),
    ]
    w.cycles.decided_by = ("human:custodian-2", "system", "unattributed")

    assert w.as_("custodian", Role.OUTCOME_REVIEWER).get(w.of_campaign).status_code == 200


def test_the_audit_names_the_act_and_holds_nothing_held_out():
    """Bug caught: a held-out read nobody can trace afterwards, or its content copied to the log."""
    w = _World()
    w.as_("custodian", Role.OUTCOME_REVIEWER).get(w.reviewing()[0])
    w.client.get(EVIDENCE.format("evl_nothing00000"))

    [suite, missing] = w.audit.events
    assert (suite.action, suite.actor_id, suite.resource_type, suite.resource_id) == (
        "scenarios.review",
        "custodian",
        "scenario_suite",
        w.digest,
    )
    assert missing.resource_id == "evl_nothing00000"
    assert HELD_OUT not in repr(w.audit.events)
