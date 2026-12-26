"""The owner's word: a held action resumed, an escalation ruled (SIP-0109 §10, §19 criterion 12a).

Entered at ``POST /api/v1/campaigns/{id}/resume`` with the real progress service over the memory
campaign registry; the vault holds the accepted cycle's interface manifest. The decisions that
pause or escalate the campaign are written by the completion boundary's own row builder.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.campaigns import campaigns_router
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.continuation import (
    CampaignLimit,
    ContinuationDecision,
    CycleEnding,
    Guard,
    PendingAction,
)
from squadops.campaigns.gate import ruling_transition, submission
from squadops.campaigns.models import (
    AcceptedTree,
    CampaignGoals,
    CampaignObjective,
    CampaignState,
    ControlOperation,
    CycleKind,
    ProposalBinding,
    SubmittedProposal,
)
from squadops.campaigns.progress import CampaignProgress, decision_transition
from squadops.cycles.models import ArtifactRef, Cycle, GateDecisionValue, TaskFlowPolicy
from tests.fixtures.goal_set import GoalSetStore, backlog_document
from tests.unit.campaigns.builders import campaign, move, policy

CID = "cmp_owner0000001"
NOW = datetime(2026, 10, 2, 16, 0, tzinfo=UTC)
MANIFEST = "version: 1\nentities: []\nendpoints: []\n"
_MANIFEST_REF = ArtifactRef(
    artifact_id="art_manifest",
    project_id="group_run",
    artifact_type="document",
    filename="interface_manifest.yaml",
    content_hash="h",
    size_bytes=1,
    media_type="text/yaml",
    created_at=NOW,
    cycle_id="cyc_cal",
    run_id="run_f",
)


class _Vault:
    async def list_artifacts(self, **_):
        return [_MANIFEST_REF]

    async def retrieve(self, artifact_id):
        return _MANIFEST_REF, MANIFEST.encode()


class _World:
    def __init__(self, goal_sets=None) -> None:
        self.campaigns = MemoryCampaignRegistry()
        self.launch = AsyncMock()
        self.seat = Role.ADMIN
        app = FastAPI()
        world = self

        class Seat(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = Identity(
                    user_id=world.seat,
                    display_name=world.seat,
                    roles=(world.seat,),
                    scopes=tuple(sorted(scopes_for_roles((world.seat,)))),
                    identity_type=IdentityType.HUMAN,
                )
                return await call_next(request)

        app.add_middleware(Seat)
        app.include_router(campaigns_router)
        register_domain_error_handlers(app)
        app.state.campaign_registry = self.campaigns
        # The decided increment: a real cycle, launched with no bound change request, so a
        # bound launch reads it and refuses (§10a) rather than reading a mock.
        cycles = AsyncMock()
        cycles.get_cycle.return_value = Cycle(
            cycle_id="cyc_inc",
            project_id="group_run",
            created_at=NOW,
            created_by="campaign-launcher",
            prd_ref=None,
            squad_profile_id="full-38",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            campaign_id=CID,
            kind="increment",
        )
        # It has no runs on record, as the port answers: a list (#2315's brief reads them).
        cycles.list_runs.return_value = []
        app.state.campaign_progress = CampaignProgress(
            read_engine=None,
            campaigns=self.campaigns,
            cycles=cycles,
            vault=_Vault(),
            assess=AsyncMock(),
            launch=AsyncMock(),
            evaluate_outcome=None,
            evaluate_baseline=None,
            outcome_section=None,
            intervention_section=None,
            campaign_branch=None,
            goal_sets=goal_sets,
        )
        app.state.campaign_launch = self.launch
        app.state.authz_port = KeycloakAuthzAdapter()
        self.client = TestClient(app)

    def resume(self, key: str, **extra):
        return self.client.post(
            f"/api/v1/campaigns/{CID}/resume",
            json={"reason": "the owner's word", "idempotency_key": key, **extra},
        )

    async def decided(self, decision: ContinuationDecision) -> None:
        stored = await self.campaigns.get_campaign(CID)
        await self.campaigns.transition(
            CID,
            decision_transition(
                stored, decision, ending=CycleEnding.ASSESSED, verdict=None, launch=None
            ),
        )


@pytest.fixture
async def world() -> _World:
    w = _World()
    await w.campaigns.create_campaign(
        campaign(CID, policy=policy(proposal_profile="campaign-increment")),
        actor="owner",
        actor_role="admin",
        reason="r",
        idempotency_key="create",
    )
    for to, key in ((CampaignState.CALIBRATING, "cal"),):
        await w.campaigns.transition(CID, move(to, key))
    await w.campaigns.transition(
        CID,
        move(
            CampaignState.CALIBRATING,
            "promote",
            operation=ControlOperation.PROMOTE,
            accepted=AcceptedTree("sha-cal", "cyc_cal"),
        ),
    )
    return w


_HELD = ContinuationDecision(
    "cyc_cal",
    5,
    action=PendingAction.PROPOSE,
    guard=Guard.PAUSED,
    paused_by=CampaignLimit.BUDGET,
)
_ESCALATED = ContinuationDecision("cyc_inc", 14, action=PendingAction.ESCALATE)


async def test_a_held_action_is_executed_once_by_the_resume_as_recorded(world):
    """§19 criterion 12a. Bugs caught: the resume returning to the state the limit paused
    (the held launch lost), or a second resume launching it again."""
    await world.decided(_HELD)

    first = world.resume("resume-1")
    second = world.resume("resume-2")

    [launch] = await world.campaigns.launch_intents(CID)
    body = first.json()
    assert first.status_code == 200
    assert body["campaign"]["state"] == "at_proposal"
    assert body["entry"]["binding"] == {"action": "propose", "executes": "held"}
    assert launch.cycle_kind is CycleKind.INCREMENT
    assert (
        launch.cycle_request["body"]["execution_overrides"]["campaign_proposal"]["baseline_tree"]
        == "sha-cal"
    )
    assert second.status_code == 409
    world.launch.drain.assert_awaited_once()


@pytest.mark.parametrize("on_top", [Role.ADMIN, Role.CAMPAIGN_SUPERVISOR])
async def test_a_pause_on_top_of_a_limits_leaves_its_action_held(world, on_top):
    """§24fo. Bug caught: the hold read from the pause on top, so the limit's held launch is lost,
    or its pause becomes the supervisor's to lift."""
    await world.decided(_HELD)
    await world.campaigns.transition(
        CID,
        move(CampaignState.PAUSED, "on-top", operation=ControlOperation.PAUSE, actor_role=on_top),
    )
    world.seat = Role.CAMPAIGN_SUPERVISOR
    refused = world.resume("sup-1")
    world.seat = Role.ADMIN
    resumed = world.resume("owner-1")

    assert "paused by a limit" in refused.json()["detail"]["error"]["message"]
    assert resumed.status_code == 200, resumed.json()
    assert resumed.json()["entry"]["binding"] == {"action": "propose", "executes": "held"}
    assert len(await world.campaigns.launch_intents(CID)) == 1


@pytest.mark.parametrize(
    ("decision", "named", "held"),
    [
        (_HELD, None, "paused by a limit"),
        (_ESCALATED, "propose", "does not declare in_cycle_failure"),
    ],
    ids=["limit-pause", "escalation"],
)
async def test_the_supervisor_cannot_give_the_owners_word(world, decision, named, held):
    """#1940, the owner's rulings of 2026-10-03: "keep escalations with me", "keep limit pauses
    with me". Bugs caught: the manage scope letting the supervisor execute a held launch or rule
    an escalation. With nothing delegated (§24da) the refusal is recorded and moves nothing, and
    the owner's word then proceeds."""
    await world.decided(decision)
    rows = len(await world.campaigns.control_log(CID))
    world.seat = Role.CAMPAIGN_SUPERVISOR

    refused = world.resume("sup-1", **({"action": named} if named else {}))

    error = refused.json()["detail"]["error"]
    assert (refused.status_code, error["code"]) == (403, "RESUME_NOT_DELEGATED")
    assert held in error["message"]
    log = await world.campaigns.control_log(CID)
    assert (len(log), log[-1].outcome) == (rows + 1, "refused")
    assert await world.campaigns.launch_intents(CID) == []
    world.seat = Role.ADMIN
    assert world.resume("owner-1", **({"action": named} if named else {})).status_code == 200


async def test_a_resume_cannot_swap_the_held_action(world):
    await world.decided(_HELD)
    resp = world.resume("resume-1", action="abandon_and_propose")
    assert resp.status_code == 422
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.PAUSED


@pytest.mark.parametrize(
    ("action", "status", "state"),
    [
        (None, 422, CampaignState.ESCALATED),
        ("propose", 200, CampaignState.AT_PROPOSAL),
        ("abandon_and_propose", 200, CampaignState.AT_PROPOSAL),
        # §10a: a cycle with no bound change request cannot be repaired — refused, not pretended.
        ("repair", 422, CampaignState.ESCALATED),
        ("escalate", 422, CampaignState.ESCALATED),
        ("nonsense", 422, CampaignState.ESCALATED),
    ],
)
async def test_an_escalated_campaign_resumes_on_the_action_the_owner_names(
    world, action, status, state
):
    """§10: escalate waits for the owner's ruling, which names the next action and executes it
    at once. Bugs caught: an escalated campaign that only abort can move, or a resume that
    picks an action the owner never named."""
    await world.decided(_ESCALATED)

    resp = world.resume("rule-1", **({"action": action} if action else {}))

    assert resp.status_code == status, resp.json()
    assert (await world.campaigns.get_campaign(CID)).state is state


async def test_an_owner_abandonment_counts_against_the_no_progress_rule(world):
    """§9.5: an abandoned increment is unaccepted, whoever abandoned it. Bug caught: the
    owner's abandonment invisible to the counters, so a campaign abandoning by ruling never
    reaches its no-progress stop."""
    from squadops.campaigns.progress import derive_counters

    await world.decided(_ESCALATED)
    world.resume("rule-1", action="abandon_and_propose")

    counters = derive_counters(
        await world.campaigns.get_campaign(CID),
        await world.campaigns.control_log(CID),
        [],
        ending=CycleEnding.ASSESSED,
        now=NOW,
        objective_met=False,
    )
    assert counters.unaccepted_increments == 1


# --- SIP-0115 §5.3 (SIP-0109 §24cy item 7): the owner's word on a goal-set campaign ---


async def _goal_set_world(*items: str) -> _World:
    """A goal-set campaign whose first item's increment escalated: B-1 approved at the gate (its
    submission naming it, under revision 1), built, and decided at row 9."""
    store = GoalSetStore()
    store.write("group_run", backlog_document(*items))
    w = _World(goal_sets=store)
    objective = CampaignObjective(
        statement="work through the goal set", allowed_scope=("backend", "frontend"),
        measurement="the backlog done", target_accepted_increments=9, work_class=None,
        goals=CampaignGoals(goal_set="group_run", revision="current"),
    )  # fmt: skip
    await w.campaigns.create_campaign(
        campaign(CID, policy=policy(proposal_profile="campaign-increment"), objective=objective),
        actor="owner", actor_role="admin", reason="r", idempotency_key="create",
    )  # fmt: skip
    await w.campaigns.transition(CID, move(CampaignState.CALIBRATING, "cal"))
    await w.campaigns.transition(
        CID,
        move(
            CampaignState.CALIBRATING,
            "promote",
            operation=ControlOperation.PROMOTE,
            accepted=AcceptedTree("sha-cal", "cyc_cal"),
        ),
    )
    await w.campaigns.transition(CID, move(CampaignState.AT_PROPOSAL, "propose"))
    binding = ProposalBinding("prop_1", 1, "hash-1", "sha-cal")
    await w.campaigns.transition(
        CID,
        submission(
            CampaignState.AT_PROPOSAL,
            SubmittedProposal(binding, "cyc_inc", "run_1"),
            {"backlog_item": "B-1", "goals_revision": 1},
        ),
    )
    await w.campaigns.transition(
        CID,
        ruling_transition(
            GateDecisionValue.APPROVED, binding, run_id="run_1", actor="supervisor",
            actor_role="campaign-supervisor", reason="it serves B-1", idempotency_key="rule-1",
        ),
    )  # fmt: skip
    await w.decided(ContinuationDecision("cyc_inc", 9, action=PendingAction.ESCALATE))
    return w


@pytest.mark.parametrize(
    ("items", "action", "status", "why"),
    [
        (("B-1",), "propose", 200, None),
        (("B-1", "B-2"), "abandon_and_propose", 200, None),
        (("B-1",), "abandon_and_propose", 422, "no pending backlog item"),
    ],
    ids=["propose returns the item", "abandon, another pending", "abandon, nothing else"],
)
async def test_the_owners_word_reads_the_backlog_with_its_own_row_applied(
    items, action, status, why
):
    """The outside review of PR #2901 (P2): the word's row isn't written when its launch is
    built, so eligibility is read as that row will leave it. Bugs caught: the owner's ``propose``
    refused as "no pending backlog item" though it returns the escalated increment's item to
    pending, so an escalated goal-set campaign can never be resumed with a fresh proposal; or
    the owner's abandonment reading the item as pending and proposing the abandoned item again."""
    w = await _goal_set_world(*items)

    resp = w.resume("word-1", action=action)

    assert resp.status_code == status, resp.json()
    if status == 200:
        [launch] = await w.campaigns.launch_intents(CID)
        block = launch.cycle_request["body"]["execution_overrides"]["campaign_proposal"]
        assert (launch.cycle_kind, block["objective"]["goals"]) == (
            CycleKind.INCREMENT,
            {"goal_set": "group_run", "revision": "current"},
        )
        assert resp.json()["entry"]["binding"] == {"action": action, "executes": "ruling"}
    else:
        assert why in resp.json()["detail"]["error"]["message"]
        assert await w.campaigns.launch_intents(CID) == []
        assert (await w.campaigns.get_campaign(CID)).state is CampaignState.ESCALATED
