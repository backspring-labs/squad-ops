"""The plan-review tier as a campaign cycle reaches it (SIP-0109 §24bj, #1708).

Entered at ``WorkloadGate.decide``, the seam ``execute_cycle`` calls between framing and
implementation, on the real executor with a memory campaign registry, and the framing run's
implementation plan and interface manifest in the vault: V4 roll 2's authored manifest, which asks one
question, or the same design with it answered. Plan validation is upstream of the tier and tested on
its own. What is asserted is who decided the gate, whether it waited for a person, and what the
escalation it opened records.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
from squadops.campaigns.escalation import (
    EscalationIdentity,
    EscalationState,
    answer_transition,
    escalations,
    opening_transition,
)
from squadops.campaigns.models import (
    CampaignObjective,
    CampaignState,
    CampaignTransition,
    ControlOperation,
    CycleKind,
    PlanGate,
)
from squadops.campaigns.plan_review_tier import GATE_DECIDED_BY_PLAN_REVIEW_TIER, plan_review_tier
from squadops.cycles.manifest_authoring import GATE_DECIDED_BY_NO_QUESTIONS, open_decisions
from squadops.cycles.models import (
    ArtifactRef,
    Cycle,
    GateDecision,
    GateDecisionValue,
    Run,
    TaskFlowPolicy,
)
from squadops.events.types import EventType
from squadops.execution.workload_gate import GateOutcome
from tests.fixtures.merge_decisions import BLOCKING, merge_decisions_yaml
from tests.unit.campaigns.builders import campaign, move, policy

NOW = datetime(2026, 10, 8, 14, 0, tzinfo=UTC)
CID = "cmp_tier00000001"
PRIOR = "cmp_prior0000001"
GATE = "progress_plan_review"
#: V4 roll 2's authored manifest: it asks one question, decision `expansion-gating`.
_ASKING = (
    Path(__file__).resolve().parents[2]
    / "fixtures"
    / "authored_v4"
    / "interface_manifest_roll2.yaml"
).read_text(encoding="utf-8")
[(DECISION, QUESTION)] = open_decisions(_ASKING)
#: The owner's late answer to the earlier campaign's escalation on that decision (§24bm).
LATE = "after two weeks"
#: The earlier campaign's escalation, as ``_a_late_answer_on_record`` opens it.
PRIOR_ESCALATION = EscalationIdentity(
    PRIOR, "cyc_prior", "run_prior", GATE, None, None, None, "p"
).escalation_id


def _answered(manifest_yaml: str) -> str:
    """The same design with every question answered."""
    data = yaml.safe_load(manifest_yaml)
    for d in data.get("decisions", []):
        if d.pop("unresolved", False):
            d["choice"] = "resolved for the test"
            d["warrant"] = "PRD §x"
            d.pop("question", None)
    return yaml.dump(data, sort_keys=False)


#: A framing whose merge escalated nothing: the gate's default in these tests.
_NO_CONFLICT = merge_decisions_yaml()


def _plan(*paths: str) -> str:
    return f"""\
version: 1
project_id: group_run
cycle_id: cyc_tier
prd_hash: h
tasks:
  - task_index: 0
    task_type: development.develop
    role: dev
    focus: capacity validation
    description: d
    expected_artifacts: [{", ".join(paths)}]
    acceptance_criteria: [a]
summary:
  total_dev_tasks: 1
  total_qa_tasks: 0
  total_tasks: 1
  estimated_layers: [backend]
"""


def _artifact(artifact_id: str, artifact_type: str, filename: str, content: str):
    ref = ArtifactRef(
        artifact_id=artifact_id,
        project_id="group_run",
        artifact_type=artifact_type,
        filename=filename,
        content_hash="h",
        size_bytes=len(content),
        media_type="text/yaml",
        created_at=NOW,
        cycle_id="cyc_tier",
        run_id="run_frame",
    )
    return artifact_id, (ref, content.encode())


class _Vault:
    def __init__(
        self, plan: str, manifest: str, merge: str | None, planning: str | None = None
    ) -> None:
        self.stored = dict(
            [
                _artifact(
                    "art_plan", "control_implementation_plan", "implementation_plan.yaml", plan
                ),
                _artifact(
                    "art_manifest", "interface_manifest", "interface_manifest.yaml", manifest
                ),
            ]
        )
        # The framing's merge decisions, as the merge step stores them (§24ee). ``None`` is a
        # framing that stored none.
        if merge is not None:
            self.stored.update(
                [_artifact("art_merge", "merge_decisions", "merge_decisions.yaml", merge)]
            )
        # #950: the lead's plan review, which the review packet quotes.
        if planning is not None:
            self.stored.update(
                [_artifact("art_planning", "document", "planning_artifact.md", planning)]
            )

    async def retrieve(self, artifact_id):
        return self.stored[artifact_id]

    async def store(self, ref, content):
        """The plan gate's review packet (#950) and the gate's own records."""
        self.stored[ref.artifact_id] = (ref, content)
        return ref

    async def list_artifacts(self, *, run_id=None, promotion_status=None, **_):
        return [
            r for r, _ in self.stored.values() if promotion_status in (None, r.promotion_status)
        ]

    async def promote_artifact(self, artifact_id):
        ref, content = self.stored[artifact_id]
        self.stored[artifact_id] = (dataclasses.replace(ref, promotion_status="promoted"), content)


def _run(
    run_id: str, *decisions: GateDecision, merge_stored: bool = True, planning: bool = False
) -> Run:
    """``merge_stored=False`` is a framing that stored no merge decisions: its record names
    none. A run that named one its vault didn't hold would be a vault fault (#3128)."""
    return Run(
        run_id=run_id,
        cycle_id="cyc_tier",
        run_number=1,
        status="completed",
        initiated_by="system",
        resolved_config_hash="cfg",
        workload_type="framing",
        artifact_refs=("art_plan", "art_manifest")
        + (("art_merge",) if merge_stored else ())
        + (("art_planning",) if planning else ()),
        gate_decisions=decisions,
    )


_REFUSED = GateDecision(
    gate_name=GATE,
    decision=GateDecisionValue.REJECTED.value,
    decided_by="system:plan_validation",
    decided_at=NOW,
    notes="the plan names a role the squad lacks",
)


async def _a_late_answer_on_record(campaigns: MemoryCampaignRegistry) -> None:
    """An earlier campaign of the project whose escalation on `expansion-gating` expired, and
    which the owner answered late (§24bj's ruling 4)."""
    await campaigns.create_campaign(
        campaign(PRIOR, policy=policy(plan_gate=PlanGate.TIER)),
        actor="owner",
        actor_role="owner",
        reason="r",
        idempotency_key="create-prior",
    )
    identity = EscalationIdentity(PRIOR, "cyc_prior", "run_prior", GATE, None, None, None, "p")
    verdict = plan_review_tier(
        kind=CycleKind.CALIBRATION,
        open_questions=(QUESTION,),
        footprint=("backend/main.py",),
        plan_unread=None,
        allowed_scope=("backend/**",),
        stack="fullstack_fastapi_react",
        refused_framing_runs=(),
        answered_on_record={},
        merge_decisions=merge_decisions_yaml(),
    )
    await campaigns.transition(
        PRIOR, opening_transition(identity, verdict, ((DECISION, QUESTION),), NOW)
    )
    await campaigns.transition(
        PRIOR,
        CampaignTransition(
            operation=ControlOperation.ESCALATION_CLOSED,
            actor="squadops",
            actor_role="sweep",
            reason="the bound passed",
            idempotency_key=f"escalation_closed:{identity.escalation_id}",
            next_state=None,
            target="run_prior",
            binding={"escalation_id": identity.escalation_id, "state": "expired"},
        ),
    )
    [expired] = escalations(await campaigns.control_log(PRIOR), CampaignState.DRAFT)
    await campaigns.transition(
        PRIOR,
        answer_transition(
            expired,
            {DECISION: LATE},
            actor="human:owner",
            actor_role="owner",
            reason="late",
        ),
    )


async def _tier_cycle(kind: str = "increment") -> Cycle:
    return Cycle(
        cycle_id="cyc_tier",
        project_id="group_run",
        created_at=NOW,
        created_by="launcher",
        prd_ref=None,
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
        campaign_id=CID,
        kind=kind,
    )


async def _reach_the_gate(
    plan_gate: PlanGate,
    *,
    kind: str = "increment",
    plan: str = _plan("backend/routes.py", "backend/tests/test_t5.py"),
    earlier_framings: tuple[Run, ...] = (),
    asks: bool = False,
    answered_late: bool = False,
    manifest: str | None = None,
    allowed_scope: tuple[str, ...] = ("backend/**", "frontend/**"),
    merge: str | None = _NO_CONFLICT,
    planning: str | None = None,
):
    campaigns = MemoryCampaignRegistry()
    if answered_late:
        await _a_late_answer_on_record(campaigns)
    objective = CampaignObjective(
        statement="evolve group_run",
        allowed_scope=allowed_scope,
        measurement="two accepted increments",
        target_accepted_increments=2,
        work_class=None,
    )
    await campaigns.create_campaign(
        campaign(CID, objective=objective, policy=policy(plan_gate=plan_gate)),
        actor="owner",
        actor_role="owner",
        reason="r",
        idempotency_key="create",
    )
    await campaigns.transition(CID, move(CampaignState.CALIBRATING, "cal"))

    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    framing = _run("run_frame", merge_stored=merge is not None, planning=planning is not None)
    registry = AsyncMock()
    registry.list_runs.return_value = [*earlier_framings, framing]
    registry.record_gate_decision.side_effect = lambda run_id, decision: framing
    executor = DispatchedFlowExecutor(
        cycle_registry=registry,
        artifact_vault=_Vault(
            plan,
            manifest if manifest is not None else (_ASKING if asks else _answered(_ASKING)),
            merge,
            planning,
        ),
        queue=AsyncMock(),
        squad_profile=AsyncMock(),
        task_timeout=5.0,
        campaign_registry=campaigns,
        project_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )
    executor._cycle_event_bus = MagicMock()
    executor._reject_invalid_plan_before_workload_gate = AsyncMock(return_value=[])
    executor._approve_gate_without_questions = AsyncMock(
        return_value=GateDecision(
            gate_name=GATE,
            decision=GateDecisionValue.APPROVED.value,
            decided_by=GATE_DECIDED_BY_NO_QUESTIONS,
            decided_at=NOW,
        )
    )
    executor._workload_gate._poll_inter_workload_gate = AsyncMock(
        return_value=GateDecision(
            gate_name=GATE,
            decision=GateDecisionValue.APPROVED.value,
            decided_by="human:operator-supervisor",
            decided_at=NOW,
            notes="answered",
        )
    )
    cycle = await _tier_cycle(kind)
    step = await executor._workload_gate.decide(
        cycle=cycle,
        cycle_id=cycle.cycle_id,
        run=framing,
        workload_entry={"type": "framing", "gate": GATE},
        gate_name=GATE,
        current_run_id=framing.run_id,
        forwarding_overrides=None,
        framing_rerolls=0,
        framing_revisions=0,
        max_framing_rerolls=2,
        max_framing_revisions=0,
    )
    return executor, registry, step


#: #3513's plan: its first task depends on its second, which ``ImplementationPlan`` refuses (#578).
_DEPENDS_ON_A_LATER_TASK = _plan("backend/routes.py").replace(
    "    acceptance_criteria: [a]\n",
    "    acceptance_criteria: [a]\n    depends_on: [1]\n"
    "  - task_index: 1\n    task_type: qa.test\n    role: qa\n    focus: tests\n"
    "    description: d\n    expected_artifacts: [backend/tests/test_t5.py]\n"
    "    acceptance_criteria: [a]\n",
)


async def test_a_plan_that_doesnt_parse_reaches_the_supervisor_with_the_parsers_reason():
    """#3513 at the gate, entered at ``WorkloadGate.decide`` with the framing run's plan in the
    vault. Bug caught: the gate handing the tier an empty footprint with no word of why, so the
    escalation a supervisor rules on says "the plan names no file" of a plan that names two."""
    executor, registry, _step = await _reach_the_gate(PlanGate.TIER, plan=_DEPENDS_ON_A_LATER_TASK)

    assert _recorded_deciders(registry) == []
    executor._workload_gate._poll_inter_workload_gate.assert_awaited_once()
    [esc] = escalations(
        await executor._campaign_registry.control_log(CID), CampaignState.CALIBRATING
    )
    assert esc.failed == (
        (
            "inside_scope",
            "the implementation plan doesn't parse: Task 0 depends on task_index 1, which is "
            "listed after it: tasks run in authored order, so the order must honour depends_on "
            "(#578), so its footprint can't be read",
        ),
    )


def _recorded_deciders(registry) -> list[str]:
    return [c.args[1].decided_by for c in registry.record_gate_decision.await_args_list]


async def test_a_tier_campaigns_plan_every_condition_holds_for_is_approved_by_the_tier():
    """Bug caught: a tier campaign's gate decided by #807's pass-through (no record of the
    tier's reading) or left waiting on a person it does not need."""
    executor, registry, step = await _reach_the_gate(PlanGate.TIER)
    log = await executor._campaign_registry.control_log(CID)
    assert escalations(log, CampaignState.CALIBRATING) == []

    assert step.outcome is GateOutcome.PROCEED
    assert _recorded_deciders(registry) == [GATE_DECIDED_BY_PLAN_REVIEW_TIER]
    notes = registry.record_gate_decision.await_args.args[1].notes
    assert "inside_scope: held: the 1 product file inside" in notes
    executor._approve_gate_without_questions.assert_not_awaited()
    executor._workload_gate._poll_inter_workload_gate.assert_not_awaited()


async def test_a_plans_criterion_test_is_the_frameworks_under_a_scope_of_one_route_file():
    """#2743 at the gate: the owner scoped the change to its route file, and the plan's criterion
    test sits in the stack's qa namespace, read by the manifest's stack. Bug caught: the tier
    holding the framework's test path to the owner's scope, which escalated every narrowly scoped
    increment; or the gate passing the tier no stack, so the namespace reads as product."""
    executor, registry, step = await _reach_the_gate(
        PlanGate.TIER,
        plan=_plan("backend/routes.py", "backend/tests/criteria/test_c1.py"),
        allowed_scope=("backend/routes.py",),
    )

    assert step.outcome is GateOutcome.PROCEED
    assert _recorded_deciders(registry) == [GATE_DECIDED_BY_PLAN_REVIEW_TIER]
    notes = registry.record_gate_decision.await_args.args[1].notes
    assert (
        "inside_scope: held: the 1 product file inside (backend/routes.py); 1 in the qa test "
        "namespace, the framework's: backend/tests/criteria/test_c1.py"
    ) in notes


@pytest.mark.parametrize(
    ("reach", "failed"),
    [
        ({"plan": _plan("backend/routes.py", "docker-compose.yml")}, ["inside_scope"]),
        ({"earlier_framings": (_run("run_refused", _REFUSED),)}, ["framed_once"]),
        ({"asks": True}, ["no_open_question"]),
        # §24ee (#3164): the merge escalated a proposer's blocking conflict to the operator.
        ({"merge": merge_decisions_yaml(BLOCKING)}, ["no_escalated_conflict"]),
        # ... or the framing stored no merge decisions at all, which establishes nothing about
        # either a conflict or who authored the plan (#3618).
        ({"merge": None}, ["no_escalated_conflict", "squad_authored"]),
    ],
    ids=[
        "outside scope",
        "a re-rolled framing",
        "an open question",
        "an escalated brief conflict",
        "no merge decisions stored",
    ],
)
async def test_a_plan_the_tier_cannot_approve_waits_for_a_person(reach, failed):
    """§24bj: the tier may only approve, and anything else escalates. Bug caught: a plan outside
    the objective's scope, or after a refused framing, approved because #807's pass-through would
    have approved it — the two conditions the pass-through never checked."""
    executor, registry, step = await _reach_the_gate(PlanGate.TIER, **reach)

    assert _recorded_deciders(registry) == []
    executor._approve_gate_without_questions.assert_not_awaited()
    executor._workload_gate._poll_inter_workload_gate.assert_awaited_once()
    (awaiting,) = [
        c
        for c in executor._cycle_event_bus.emit.call_args_list
        if c.args[0] == EventType.WORKLOAD_GATE_AWAITING
    ]
    assert awaiting.kwargs["payload"]["tier_failed"] == failed
    assert step.outcome is GateOutcome.PROCEED  # the person's answer moved it
    # §24bj: the gate opened one escalation, about this run and gate, naming what failed.
    campaigns = executor._campaign_registry
    [esc] = escalations(await campaigns.control_log(CID), CampaignState.CALIBRATING)
    assert (esc.run_id, esc.gate_name, esc.state) == ("run_frame", GATE, EscalationState.PENDING)
    assert [condition for condition, _ in esc.failed] == failed
    if reach.get("merge"):
        # The conflict's own words reach whoever rules the gate, on the escalation's row.
        [(_condition, reading)] = esc.failed
        assert "The PRD requires a waitlist and the brief omits it." in reading
    assert esc.questions == ((QUESTION,) if reach.get("asks") else ())
    assert esc.decision_ids == ((DECISION,) if reach.get("asks") else ())


async def test_re_entering_an_escalated_gate_after_a_restart_opens_no_second_escalation():
    """Keyed by what it is about (§24bj). Bug caught: a restart re-entering the gate opening a
    second escalation for the same plan, so one question expires twice."""
    executor, _, _ = await _reach_the_gate(PlanGate.TIER, asks=True)
    campaigns = executor._campaign_registry
    await executor._workload_gate.decide(
        cycle=await _tier_cycle(),
        cycle_id="cyc_tier",
        run=_run("run_frame"),
        workload_entry={"type": "framing", "gate": GATE},
        gate_name=GATE,
        current_run_id="run_frame",
        forwarding_overrides=None,
        framing_rerolls=0,
        framing_revisions=0,
        max_framing_rerolls=2,
        max_framing_revisions=0,
    )

    opened = [
        e
        for e in await campaigns.control_log(CID)
        if e.operation is ControlOperation.ESCALATION_OPENED
    ]
    assert len(opened) == 1


async def test_a_tier_calibrations_builder_notes_at_the_root_do_not_escalate_it():
    """The owner's ruling of 2026-10-08, live: both of this line's calibration plans name
    `assembly_notes.md` at the root."""
    executor, registry, _ = await _reach_the_gate(
        PlanGate.TIER, kind="calibration", plan=_plan("backend/main.py", "assembly_notes.md")
    )

    assert _recorded_deciders(registry) == [GATE_DECIDED_BY_PLAN_REVIEW_TIER]
    executor._workload_gate._poll_inter_workload_gate.assert_not_awaited()


async def test_a_supervised_campaign_keeps_the_pass_through_unchanged():
    """`supervised` is today's behaviour (§24bj). Bug caught: the tier's conditions applied to a
    campaign that never declared it, so a supervised plan outside scope would stop."""
    executor, registry, step = await _reach_the_gate(
        PlanGate.SUPERVISED, plan=_plan("backend/routes.py", "docker-compose.yml")
    )

    executor._approve_gate_without_questions.assert_awaited_once()
    executor._workload_gate._poll_inter_workload_gate.assert_not_awaited()
    assert _recorded_deciders(registry) == []
    assert step.outcome is GateOutcome.PROCEED


async def test_a_late_answer_on_record_never_clears_an_open_question_at_the_gate():
    """§24bm, correcting §24bl. Bug caught: a historical answer clearing a current question
    because the two share a decision id, while the plan the gate approves never carries the
    answer: the build would run on a design nobody answered."""
    executor, registry, _ = await _reach_the_gate(PlanGate.TIER, asks=True, answered_late=True)

    assert GATE_DECIDED_BY_PLAN_REVIEW_TIER not in _recorded_deciders(registry)
    [esc] = escalations(
        await executor._campaign_registry.control_log(CID), CampaignState.CALIBRATING
    )
    assert (esc.decision_ids, esc.questions) == ((DECISION,), (QUESTION,))


def _carried(choice: str = LATE) -> str:
    """The design with the earlier campaign's late answer carried into it, as a tier campaign's
    proposal launch writes it (§24bm), then with its choice set to ``choice``."""
    from squadops.campaigns.escalation import RecordedAnswer
    from squadops.cycles.manifest_authoring import resolve_late_answers

    held = RecordedAnswer(DECISION, QUESTION, LATE, "human:owner", NOW, PRIOR_ESCALATION)
    data = yaml.safe_load(resolve_late_answers(_ASKING, {DECISION: held}))
    for d in data["decisions"]:
        if d["id"] == DECISION:
            d["choice"] = choice
    return yaml.dump(data, sort_keys=False)


async def test_a_plan_carrying_the_late_answer_it_cites_is_answered_by_it():
    """§24bm. Bug caught: a late answer carried into the manifest and then asked again, so every
    campaign parks on a question the owner already answered."""
    executor, registry, _ = await _reach_the_gate(
        PlanGate.TIER, answered_late=True, manifest=_carried()
    )

    assert _recorded_deciders(registry) == [GATE_DECIDED_BY_PLAN_REVIEW_TIER]
    notes = registry.record_gate_decision.await_args.args[1].notes
    assert (
        f"answered in the plan, by a late answer on record: {DECISION} ({PRIOR_ESCALATION})"
        in notes
    )
    assert (
        escalations(await executor._campaign_registry.control_log(CID), CampaignState.CALIBRATING)
        == []
    )


async def test_a_plan_that_changed_the_late_answer_it_cites_escalates():
    """§24bm, the owner's example: a historical "descending" must not authorize an ascending plan
    because both decisions are called the same. Bug caught: a gate approving a plan whose choice
    contradicts the answer its own warrant cites."""
    executor, registry, _ = await _reach_the_gate(
        PlanGate.TIER, answered_late=True, manifest=_carried("before launch")
    )

    assert GATE_DECIDED_BY_PLAN_REVIEW_TIER not in _recorded_deciders(registry)
    [esc] = escalations(
        await executor._campaign_registry.control_log(CID), CampaignState.CALIBRATING
    )
    assert esc.decision_ids == (DECISION,)
    assert "is not the late answer it cites" in esc.questions[0]


async def test_the_person_a_plan_waits_for_is_handed_its_review_packet():
    """#950 (SIP-0093 PR 93.4), entered at ``WorkloadGate.decide`` with the executor's own
    artifact reads over the vault. Bugs caught: a reviewer handed the framing's pile of artifacts
    and no synthesis; a plan every proposal failed for presented without the operator's warning;
    the packet put on the run's artifacts, which a framing run hands its next workload, so an agent
    reads the reviewer's packet; the packet written with nothing in it where the run's artifacts
    couldn't be read."""
    from tests.fixtures.merge_decisions import sole_author_merge_decisions_yaml

    plan = _plan("backend/routes.py", "backend/tests/test_t5.py")
    failed = sole_author_merge_decisions_yaml(
        "all_proposals_failed", plan, ("development", "llm_error"), ("qa", "timeout")
    )
    planning = (
        "---\nreadiness: revise\nsufficiency_score: 3\nblocker_unknowns: 1\n---\n\n"
        "## What is being built\nA capacity check on runs.\n\n"
        "## Why this decomposition\nOne route file, one test.\n\n"
        "## Consolidated Plan\n(the plan)\n"
    )
    executor, _registry, _step = await _reach_the_gate(
        PlanGate.TIER, plan=plan, merge=failed, asks=True, planning=planning
    )

    (awaiting,) = [
        c
        for c in executor._cycle_event_bus.emit.call_args_list
        if c.args[0] == EventType.WORKLOAD_GATE_AWAITING
    ]
    payload = awaiting.kwargs["payload"]
    ref, content = executor._artifact_vault.stored[payload["review_packet"]]
    packet = content.decode()
    assert (ref.filename, ref.artifact_type, ref.run_id) == (
        "plan_review_packet.md",
        "plan_review_packet",
        None,
    )
    assert (ref.metadata["run_id"], ref.metadata["gate_name"]) == ("run_frame", GATE)
    # #3621: the run's gates read the warnings back for the console's gate card
    assert ref.metadata["operator_warnings"] == payload["operator_warnings"]
    [warning] = payload["operator_warnings"]
    assert "development (llm_error), qa (timeout)" in warning
    assert packet.index("## Operator warnings") < packet.index("## The gate package")
    assert "- `implementation_plan.yaml`: art_plan" in packet
    assert "- `merge_decisions.yaml`: art_merge" in packet
    tasks = packet.split("## Task breakdown")[1].split("## ")[0]
    assert "tasks: dev" in tasks and "Not computed" not in tasks
    # this framing stored no brief: the section says so rather than rendering empty
    assert "Not computed: the framing run wrote no plan_authoring_brief.yaml." in packet
    # the lead's synthesis, quoted from its review, and the section it didn't write named
    lead = packet.split("## The lead's synthesis")[1].split("\n## ")[0]
    assert "**Readiness:** readiness revise, sufficiency_score 3, blocker_unknowns 1" in lead
    assert "### Why this decomposition\n\nOne route file, one test." in lead
    assert "Not written: the lead's review has no `## Deferred and open` section." in lead
    # #950's metrics: the gate says how the plan was authored, once, beside the packet's id
    (authored,) = [
        c
        for c in executor._cycle_event_bus.emit.call_args_list
        if c.args[0] == EventType.WORKLOAD_PLAN_AUTHORED
    ]
    facts = authored.kwargs["payload"]
    assert (facts["review_packet"], facts["authoring_mode"], facts["sole_author_reason"]) == (
        payload["review_packet"],
        "sole_author",
        "all_proposals_failed",
    )
    assert facts["missing_roles"] == ["development", "qa"]


def _alone(reason: str) -> str:
    from tests.fixtures.merge_decisions import sole_author_merge_decisions_yaml

    failed = (("development", "llm_error"), ("qa", "timeout"))
    return sole_author_merge_decisions_yaml(
        reason,
        _plan("backend/routes.py", "backend/tests/test_t5.py"),
        *(failed if reason == "all_proposals_failed" else ()),
    )


@pytest.mark.parametrize("plan_gate", [PlanGate.TIER, PlanGate.SUPERVISED])
async def test_a_plan_every_proposal_failed_for_waits_for_a_person_whoever_would_decide(plan_gate):
    """#3618, the owner's ruling of 2026-12-13, entered at ``WorkloadGate.decide`` with a design
    that asks nothing, which the tier and #807's pass-through would each approve. Bug caught: a
    plan one role wrote because every other proposal failed approved unattended, so the packet's
    warning reached the log and no person."""
    executor, registry, step = await _reach_the_gate(
        plan_gate, merge=_alone("all_proposals_failed")
    )

    assert _recorded_deciders(registry) == []
    executor._approve_gate_without_questions.assert_not_awaited()
    executor._workload_gate._poll_inter_workload_gate.assert_awaited_once()
    (awaiting,) = [
        c
        for c in executor._cycle_event_bus.emit.call_args_list
        if c.args[0] == EventType.WORKLOAD_GATE_AWAITING
    ]
    payload = awaiting.kwargs["payload"]
    assert payload["open_questions"] == []
    [warning] = payload["operator_warnings"]
    assert "development (llm_error), qa (timeout)" in warning
    assert payload["authored_alone"].startswith("every role's proposal failed")
    escalated = escalations(
        await executor._campaign_registry.control_log(CID), CampaignState.CALIBRATING
    )
    if plan_gate is PlanGate.TIER:
        assert payload["tier_failed"] == ["squad_authored"]
        [esc] = escalated
        [(condition, reading)] = esc.failed
        assert condition == "squad_authored"
        assert "development (llm_error), qa (timeout)" in reading
    else:
        assert "tier_failed" not in payload
        assert escalated == []
    assert step.outcome is GateOutcome.PROCEED  # the person's answer moved it


@pytest.mark.parametrize(
    ("plan_gate", "decided_by"),
    [(PlanGate.TIER, [GATE_DECIDED_BY_PLAN_REVIEW_TIER]), (PlanGate.SUPERVISED, [])],
)
async def test_a_plan_one_role_wrote_as_configured_is_decided_as_before(plan_gate, decided_by):
    """The edge #3618 leaves alone: a squad that configures no proposer has its lead author the
    plan alone by design. Bug caught: that mode read as the degradation, so every such squad's
    plan waits for a person."""
    executor, registry, step = await _reach_the_gate(
        plan_gate, merge=_alone("no_contributors_configured")
    )

    assert _recorded_deciders(registry) == decided_by
    if plan_gate is PlanGate.SUPERVISED:
        executor._approve_gate_without_questions.assert_awaited_once()
    executor._workload_gate._poll_inter_workload_gate.assert_not_awaited()
    assert step.outcome is GateOutcome.PROCEED
