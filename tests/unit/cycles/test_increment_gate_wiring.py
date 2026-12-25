"""The increment gate as the cycle reaches it (SIP-0109 §9.2; #1801).

Entered at ``WorkloadGate.decide``, the seam ``execute_cycle`` calls between the proposal workload
and framing, on the real executor with a memory campaign registry. What reaches the campaign is
asserted, and what the gate does next.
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
from squadops.campaigns.gate import INCREMENT_RULING_GATE
from squadops.campaigns.models import (
    AcceptedTree,
    CampaignOutcome,
    CampaignState,
    ControlOperation,
    ProposalBinding,
)
from squadops.cycles.models import (
    ArtifactRef,
    Cycle,
    GateDecision,
    GateDecisionValue,
    Run,
    TaskFlowPolicy,
)
from tests.unit.campaigns.builders import LandsFirst, campaign, move

NOW = datetime(2026, 10, 2, 14, 0, tzinfo=UTC)
CID = "cmp_wire00000001"
_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "campaigns"
_BASELINE = (_FIXTURES / "baseline-cyc_7a4b7a6fbf0e-interface_manifest.yaml").read_text()


def _stored_change_request():
    """The reference capacity proposal, through the proposal's own rails, stored as the
    proposal run stores it (``StrategyProposeIncrementHandler._success``)."""
    from squadops.campaigns.change_request import (
        ProposalContext,
        stored_change_request,
        validate_proposal,
    )

    verdict = validate_proposal(
        yaml.safe_load((_FIXTURES / "reference-capacity-change-request.yaml").read_text()),
        ProposalContext(
            proposal_id="prop_cap",
            version=1,
            baseline_tree="sha-accepted",
            baseline_manifest=_BASELINE,
            expected_stack="fullstack_fastapi_react",
            allowed_scope=("backend/**", "frontend/**"),
            prior_criteria=(),
        ),
    )
    assert verdict.accepted, verdict.refusals
    request = verdict.change_request
    return request, stored_change_request(request)


_REQUEST, _CHANGE_REQUEST = _stored_change_request()
#: An interface manifest that declares no open question: #807 would pass its gate through.
_QUESTION_FREE_MANIFEST = "version: 1\nentities: []\nendpoints: []\nopen_questions: []\n"


def _ref(artifact_id: str, artifact_type: str, filename: str, content: str) -> tuple:
    return ArtifactRef(
        artifact_id=artifact_id,
        project_id="group_run",
        artifact_type=artifact_type,
        filename=filename,
        content_hash="h",
        size_bytes=len(content),
        media_type="text/yaml",
        created_at=NOW,
        cycle_id="cyc_inc",
        run_id="run_prop",
    ), content.encode()


def _cycle(
    campaign_id: str | None, profile: str = "campaign-increment", baseline: str = _BASELINE
) -> Cycle:
    """An increment cycle as the launcher creates it: with the ``campaign-increment`` profile's
    own defaults applied (#1864 — its ``implementation_plan: true`` is what armed the framing plan
    check at the proposal's gate, and a cycle without the profile's defaults never reached it)."""
    from squadops.contracts.cycle_request_profiles import load_profile

    return Cycle(
        cycle_id="cyc_inc",
        project_id="group_run",
        created_at=NOW,
        created_by="launcher",
        prd_ref=None,
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
        applied_defaults=dict(load_profile(profile).defaults),
        execution_overrides={
            "plan_artifact_refs": ["art_manifest"],
            "campaign_proposal": {
                "proposal_id": "prop_cap",
                "version": 1,
                "max_revisions": 1,
                "baseline_manifest": baseline,
            },
        },
        campaign_id=campaign_id,
        kind="increment" if campaign_id else None,
    )


_PROPOSAL_RUN = Run(
    run_id="run_prop",
    cycle_id="cyc_inc",
    run_number=1,
    status="completed",
    initiated_by="system",
    resolved_config_hash="cfg",
    workload_type="proposal",
    artifact_refs=("art_cr",),
)


@pytest.fixture
async def campaigns() -> MemoryCampaignRegistry:
    reg = MemoryCampaignRegistry()
    await reg.create_campaign(
        campaign(CID), actor="owner", actor_role="owner", reason="r", idempotency_key="create"
    )
    await reg.transition(CID, move(CampaignState.CALIBRATING, "cal"))
    await reg.transition(
        CID,
        move(
            CampaignState.CALIBRATING,
            "promote",
            operation=ControlOperation.PROMOTE,
            accepted=AcceptedTree("sha-accepted", "cyc_cal"),
        ),
    )
    await reg.transition(CID, move(CampaignState.AT_PROPOSAL, "propose"))
    return reg


class _Vault:
    """What the gate reads and stores: the proposal run's artifacts, promotion included."""

    def __init__(self, *stored) -> None:
        self.stored = {ref.artifact_id: (ref, content) for ref, content in stored}

    async def retrieve(self, artifact_id):
        return self.stored[artifact_id]

    async def store(self, ref, content):
        self.stored[ref.artifact_id] = (ref, content)
        return ref

    async def list_artifacts(self, *, run_id=None, promotion_status=None, **_):
        return [
            ref
            for ref, _ in self.stored.values()
            if (run_id is None or ref.run_id == run_id)
            and (promotion_status is None or ref.promotion_status == promotion_status)
        ]

    async def promote_artifact(self, artifact_id):
        ref, content = self.stored[artifact_id]
        self.stored[artifact_id] = (dataclasses.replace(ref, promotion_status="promoted"), content)


@pytest.fixture
def executor(campaigns):
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    vault = _Vault(
        _ref("art_cr", "change_request", "change_request.yaml", _CHANGE_REQUEST),
        _ref("art_manifest", "document", "interface_manifest.yaml", _QUESTION_FREE_MANIFEST),
    )
    exec_ = DispatchedFlowExecutor(
        cycle_registry=AsyncMock(),
        artifact_vault=vault,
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
    exec_._cycle_event_bus = MagicMock()
    exec_._approve_gate_without_questions = AsyncMock()
    exec_._workload_gate._poll_inter_workload_gate = AsyncMock(
        return_value=GateDecision(
            gate_name=INCREMENT_RULING_GATE,
            decision=GateDecisionValue.APPROVED.value,
            decided_by="human:operator-supervisor",
            decided_at=NOW,
        )
    )
    return exec_


async def _reach_the_gate(executor, cycle: Cycle):
    return await executor._workload_gate.decide(
        cycle=cycle,
        cycle_id=cycle.cycle_id,
        run=_PROPOSAL_RUN,
        workload_entry={"type": "proposal", "gate": INCREMENT_RULING_GATE},
        gate_name=INCREMENT_RULING_GATE,
        current_run_id=_PROPOSAL_RUN.run_id,
        forwarding_overrides=None,
        framing_rerolls=0,
        framing_revisions=0,
        max_framing_rerolls=0,
        max_framing_revisions=0,
    )


async def test_the_gate_submits_the_proposal_and_waits_for_the_ruling(executor, campaigns):
    """§19 criterion 5's front half. Bugs caught: the increment gate passed through because its
    baseline manifest asks no question (#807) — an increment built with nobody ruling — or the
    proposal never reaching the campaign, so no ruling could ever bind."""
    await _reach_the_gate(executor, _cycle(CID))

    stored = await campaigns.get_campaign(CID)
    executor._approve_gate_without_questions.assert_not_awaited()
    executor._workload_gate._poll_inter_workload_gate.assert_awaited_once()
    assert (
        executor._workload_gate._poll_inter_workload_gate.await_args.args[2]
        == INCREMENT_RULING_GATE
    )
    assert stored.state is CampaignState.AWAITING_RULING
    assert stored.proposal.binding == ProposalBinding(
        "prop_cap", 1, _REQUEST.content_hash, "sha-accepted"
    )
    assert (stored.proposal.cycle_id, stored.proposal.run_id) == ("cyc_inc", "run_prop")


async def test_re_entering_the_gate_after_a_restart_replays_the_submission(executor, campaigns):
    await _reach_the_gate(executor, _cycle(CID))
    await _reach_the_gate(executor, _cycle(CID))

    submits = [e for e in await campaigns.control_log(CID) if e.operation == "submit"]
    assert len(submits) == 1


_PAUSE = move(CampaignState.PAUSED, "k-pause", operation=ControlOperation.PAUSE)


@pytest.mark.parametrize(
    ("before", "lands", "state"),
    [
        ((), _PAUSE, CampaignState.PAUSED),
        (
            (_PAUSE,),
            move(CampaignState.AT_PROPOSAL, "k-resume", operation=ControlOperation.RESUME),
            CampaignState.AWAITING_RULING,
        ),
    ],
    ids=["a-pause", "a-resume"],
)
async def test_a_submission_a_pause_or_a_resume_overtook_is_made_from_the_state_it_left(
    executor, campaigns, before, lands, state
):
    """§24fp. The gate reads the campaign and then writes. Bugs caught: the gate opening over a
    pause that was answered as applied, the owner's too; and a proposal recorded in a pause that was
    already lifted, which leaves the campaign at ``at_proposal``, where no ruling is taken and
    nothing moves it again."""
    for transition in before:
        await campaigns.transition(CID, transition)
    executor._campaign_registry = LandsFirst(
        campaigns, lambda t: t.operation is ControlOperation.SUBMIT, lands
    )

    await _reach_the_gate(executor, _cycle(CID))

    stored = await campaigns.get_campaign(CID)
    assert (stored.state, stored.proposal.run_id) == (state, "run_prop")


async def test_a_submission_to_a_campaign_that_ended_is_tried_once_and_logged(
    executor, campaigns, caplog
):
    """Bug caught: a refusal that no second try can change retried, one refused row each time."""
    abort = move(
        CampaignState.COMPLETED,
        "k-abort",
        operation=ControlOperation.ABORT,
        outcome=CampaignOutcome.ABORTED,
    )
    executor._campaign_registry = LandsFirst(
        campaigns, lambda t: t.operation is ControlOperation.SUBMIT, abort
    )

    with caplog.at_level("ERROR"):
        await _reach_the_gate(executor, _cycle(CID))

    submits = [e for e in await campaigns.control_log(CID) if e.operation == "submit"]
    assert [e.refusal for e in submits] == ["campaign_completed"]
    assert "proposal_submission_refused" in [r.getMessage() for r in caplog.records]


async def test_a_cycle_without_a_campaign_cannot_reach_the_increment_gate(executor):
    with pytest.raises(ValueError, match="without a campaign"):
        await _reach_the_gate(executor, _cycle(None))


async def test_a_proposal_run_without_its_change_request_fails_at_the_gate(executor):
    """Bug caught: a gate opened on nothing, which the supervisor could only rule on blind."""
    bare = dataclasses.replace(_PROPOSAL_RUN, artifact_refs=())
    with pytest.raises(ValueError, match="no change_request artifact"):
        await executor._workload_gate.decide(
            cycle=_cycle(CID),
            cycle_id="cyc_inc",
            run=bare,
            workload_entry={"type": "proposal", "gate": INCREMENT_RULING_GATE},
            gate_name=INCREMENT_RULING_GATE,
            current_run_id=bare.run_id,
            forwarding_overrides=None,
            framing_rerolls=0,
            framing_revisions=0,
            max_framing_rerolls=0,
            max_framing_revisions=0,
        )


def _returned(notes: str = "Keep it backend only.") -> GateDecision:
    return GateDecision(
        gate_name=INCREMENT_RULING_GATE,
        decision=GateDecisionValue.RETURNED_FOR_REVISION.value,
        decided_by="human:operator-supervisor",
        decided_at=NOW,
        notes=notes,
    )


@pytest.fixture
def revising(executor):
    """The supervisor returns the proposal; the registry holds the cycle's runs so far."""
    executor._workload_gate._poll_inter_workload_gate.return_value = _returned()
    executor._cycle_registry.list_runs.return_value = [_PROPOSAL_RUN]
    executor._create_next_workload_run = AsyncMock(
        return_value=dataclasses.replace(_PROPOSAL_RUN, run_id="run_prop2", run_number=2)
    )
    return executor


async def test_a_returned_proposal_is_revised_in_a_new_run_from_the_version_it_returned(revising):
    """§9.2: request revision → a new proposal run with the note; the supervisor never edits.
    Bugs caught: the sequence stopping (today's non-framing revision), the revision run given
    the original block (version 1 again, no note), or the returned run left occupying its place."""
    from squadops.execution.workload_gate import GateOutcome

    step = await _reach_the_gate(revising, _cycle(CID))

    revised = step.forwarding_overrides["campaign_proposal"]
    assert step.outcome is GateOutcome.RE_EXECUTE
    assert step.current_run_id == "run_prop2"
    revising._cycle_registry.supersede_run.assert_awaited_once_with("run_prop")
    assert (revised["version"], revised["supervisor_note"]) == (2, "Keep it backend only.")
    # #3493: the request as its author emitted it. On a sample application every derived field
    # is the framework's, the footprint included, and a revision that kept one was refused for it.
    shown, stored = yaml.safe_load(revised["prior_change_request"]), yaml.safe_load(_CHANGE_REQUEST)
    derived = {"footprint", "content_hash", "proposal_id", "version", "baseline_tree"}
    assert derived <= set(stored)
    assert shown == {k: v for k, v in stored.items() if k not in derived}
    assert revised["proposal_id"] == "prop_cap"


async def test_a_proposal_whose_revisions_are_spent_stops_and_counts_as_rejected(revising):
    """§9.5: the revisions of one proposal are bounded. The count is the cycle's superseded
    proposal runs, read from the registry, so a restart counts the same."""
    from squadops.cycles.cycle_end import CycleStopReason
    from squadops.execution.workload_gate import GateOutcome

    superseded = dataclasses.replace(_PROPOSAL_RUN, run_id="run_prop0", status="cancelled")
    revising._cycle_registry.list_runs.return_value = [superseded, _PROPOSAL_RUN]

    step = await _reach_the_gate(revising, _cycle(CID))

    assert (step.outcome, step.stopped_because) == (
        GateOutcome.STOP,
        CycleStopReason.REVISION_UNAVAILABLE,
    )
    revising._cycle_registry.supersede_run.assert_not_awaited()
    revising._create_next_workload_run.assert_not_awaited()


async def test_a_revision_without_the_campaigns_budget_is_refused(revising):
    """Require, don't default: a block the launch did not give a budget is a defect."""
    cycle = _cycle(CID)
    cycle = dataclasses.replace(
        cycle, execution_overrides={**cycle.execution_overrides, "campaign_proposal": {}}
    )
    with pytest.raises(ValueError, match="no max_revisions"):
        await _reach_the_gate(revising, cycle)


async def test_an_approval_seeds_the_candidate_manifest_and_forwards_it_to_framing(executor):
    """SIP-0109 §7.3, #1705 step a. Bugs caught: the increment's framing authoring a fresh
    manifest from the PRD (greenfield) instead of binding to the accepted one with the approved
    delta applied, or the seed lost at the next advance because forwarding is rebuilt from
    durable state (#434)."""
    from squadops.campaigns.change_request import apply_manifest_delta
    from squadops.campaigns.gate import INCREMENT_SEED_PRODUCER

    await _reach_the_gate(executor, _cycle(CID))
    await _reach_the_gate(executor, _cycle(CID))  # a re-entry after a restart

    stored = executor._artifact_vault.stored
    seeds = [(r, c) for r, c in stored.values() if r.artifact_type == "interface_manifest"]
    contracts = [r for r, _ in stored.values() if r.artifact_type == "verification_contract"]
    [(seed, content)] = seeds
    [contract] = contracts
    assert content.decode() == apply_manifest_delta(_BASELINE, _REQUEST.manifest_delta)
    assert seed.metadata["producing_task_type"] == INCREMENT_SEED_PRODUCER
    assert (seed.promotion_status, contract.promotion_status) == ("promoted", "promoted")

    forwarded = await executor._build_forwarding_overrides(_cycle(CID), _PROPOSAL_RUN)

    assert seed.artifact_id in forwarded["plan_artifact_refs"]
    assert forwarded["contract_ref"] == contract.artifact_id


async def test_the_approved_change_request_reaches_the_increments_framing(executor):
    """§7.3, #1705 d: the approved change request is the framed objective. Entered at the gate,
    through the forwarding a restart rebuilds, to the loader the framing run's provisioning
    calls. Bug caught: the framing reaching provisioning without the document it frames, and
    framing the accepted application again from its PRD."""
    from squadops.campaigns.increment_tree import approved_change_request

    await _reach_the_gate(executor, _cycle(CID))
    forwarded = await executor._build_forwarding_overrides(_cycle(CID), _PROPOSAL_RUN)
    framing = _cycle(CID)
    framing = dataclasses.replace(
        framing, execution_overrides={**framing.execution_overrides, **forwarded}
    )

    assert await approved_change_request(executor._artifact_vault, framing) == _CHANGE_REQUEST


async def test_the_approved_seed_binds_every_workload_after_the_proposal(executor):
    """§7.3: the candidate manifest and its contract bind the increment's implementation as they
    bind its framing, as a creation-time seed binds every workload. Entered at the forwarding the
    workload loop builds after framing completes, and at a restart's rebuild of it (#434). Bug
    caught: forwarding rebuilt from the cycle and the framing run alone drops the proposal run's
    seed, so the implementation runs unscaffolded, in author mode, without the accepted tree."""
    await _reach_the_gate(executor, _cycle(CID))
    stored = executor._artifact_vault.stored
    [seed] = [r for r, _ in stored.values() if r.artifact_type == "interface_manifest"]
    [contract] = [r for r, _ in stored.values() if r.artifact_type == "verification_contract"]
    framing = Run(
        run_id="run_frame",
        cycle_id="cyc_inc",
        run_number=2,
        status="completed",
        initiated_by="system",
        resolved_config_hash="cfg",
        workload_type="framing",
    )
    executor._cycle_registry.list_runs.return_value = [_PROPOSAL_RUN, framing]

    forwarded = await executor._build_forwarding_overrides(_cycle(CID), framing)

    assert seed.artifact_id in forwarded["plan_artifact_refs"]
    assert forwarded["contract_ref"] == contract.artifact_id


async def test_an_increments_framing_without_its_change_request_is_refused(executor):
    """Bug caught: an increment framed as a new application because nothing was forwarded."""
    from squadops.campaigns.increment_tree import approved_change_request

    with pytest.raises(ValueError, match="no approved change_request"):
        await approved_change_request(executor._artifact_vault, _cycle(CID))
    ordinary = dataclasses.replace(_cycle(None), execution_overrides={})
    assert await approved_change_request(executor._artifact_vault, ordinary) is None


async def test_the_plan_gate_judges_an_increments_plan_in_bind_mode(executor):
    """§7.3: an increment's framing runs in bind mode on the contract forwarding handed it.
    Entered at ``WorkloadGate.decide`` for the framing run, as the workload loop calls it. Bug
    caught: the plan judged against the registry's cycle, which carries no forwarded
    ``contract_ref`` — so frozen ownership, qa ownership and criteria binding all read author
    mode and a bad plan fails at implementation instead of re-rolling framing."""
    seen = []

    async def plan_check(run, cycle, gate_name):
        seen.append(cycle)
        return []

    executor._reject_invalid_plan_before_workload_gate = plan_check
    framing = dataclasses.replace(_PROPOSAL_RUN, run_id="run_frame", workload_type="framing")
    forwarded = {"plan_artifact_refs": ["art_seed", "art_cr"], "contract_ref": "art_contract"}
    # What forwarding names, the vault holds (#3128: a forwarded ref it can't return is a fault).
    executor._artifact_vault.stored["art_seed"] = _ref(
        "art_seed", "interface_manifest", "interface_manifest.yaml", _QUESTION_FREE_MANIFEST
    )

    await executor._workload_gate.decide(
        cycle=_cycle(CID),
        cycle_id="cyc_inc",
        run=framing,
        workload_entry={"type": "framing", "gate": "progress_plan_review"},
        gate_name="progress_plan_review",
        current_run_id=framing.run_id,
        forwarding_overrides=forwarded,
        framing_rerolls=0,
        framing_revisions=0,
        max_framing_rerolls=0,
        max_framing_revisions=0,
    )

    [judged] = seen
    assert executor._is_bind_mode(judged)
    assert judged.execution_overrides["plan_artifact_refs"] == ["art_seed", "art_cr"]
    assert judged.execution_overrides["campaign_proposal"]["proposal_id"] == "prop_cap"


async def test_a_change_request_altered_after_its_ruling_is_refused_at_the_seed(executor):
    """Bug caught: a stored change request edited after the supervisor approved its hash
    seeding a manifest nobody ruled on."""
    from squadops.campaigns.change_request import ChangeRequestError

    ref, content = executor._artifact_vault.stored["art_cr"]
    tampered = content.decode().replace("capacity", "capacitee", 1).encode()
    executor._artifact_vault.stored["art_cr"] = (ref, tampered)

    with pytest.raises(ChangeRequestError, match="does not match its hash"):
        await executor._workload_gate._seed_increment(_cycle(CID), _PROPOSAL_RUN)


# --- #1905: an increment's plan gate reads the seed its framing was handed -------------------

_OPEN = (_FIXTURES / "manifest-cyc_cc0909f2689a-open-question.yaml").read_text()
#: Shakeout 4's increment 2 candidate (``cyc_39df987d4ba3``): every decision answered (§24ad).
_ANSWERED = (_FIXTURES / "manifest-cyc_39df987d4ba3-candidate.yaml").read_text()

_FRAMING_RUN = Run(
    run_id="run_frame",
    cycle_id="cyc_inc",
    run_number=2,
    status="completed",
    initiated_by="system",
    resolved_config_hash="cfg",
    workload_type="framing",
    artifact_refs=(),  # its own outputs only: the seed is not among them
)


@pytest.mark.parametrize(
    ("seed", "asks_a_human"),
    [(_ANSWERED, False), (_OPEN, True)],
    ids=["a-seed-that-asks-nothing", "a-seed-with-an-open-question"],
)
async def test_the_plan_gate_reads_the_seed_forwarded_to_framing(executor, seed, asks_a_human):
    """#1905, shakeout 4's increment 2: its candidate manifest asked nothing, and its plan gate
    stopped for a human anyway. The seed reaches framing through the run's forwarded overrides
    (SIP-0083); the cycle as the launcher stores it carries none, and the question check read
    that. Entered at ``WorkloadGate.decide`` for the framing gate. Bugs caught: no increment's
    plan gate ever passing by itself; or the open question not reaching the human."""
    asked = await _decide_framing_gate(executor, seed)

    assert (asked, executor._approve_gate_without_questions.await_count) == (
        asks_a_human,
        0 if asks_a_human else 1,
    )
    if asks_a_human:
        assert _questions_asked(executor)[0].startswith("PRD does not specify a guaranteed sort")


def _questions_asked(executor) -> list[str]:
    [awaiting] = [
        c.kwargs["payload"]
        for c in executor._cycle_event_bus.emit.call_args_list
        if c.kwargs.get("payload", {}).get("gate_name") == "progress_plan_review"
        and "open_questions" in c.kwargs.get("payload", {})
    ]
    return awaiting["open_questions"]


async def _decide_framing_gate(executor, seed: str) -> bool:
    """The framing's plan gate decided over ``seed``, forwarded as the run sees it. Whether it
    stopped for a human."""
    executor._artifact_vault.stored["art_seed"] = _ref(
        "art_seed", "interface_manifest", "interface_manifest.yaml", seed
    )
    executor._reject_invalid_plan_before_workload_gate = AsyncMock(return_value=[])
    executor._approve_gate_without_questions = AsyncMock(
        return_value=GateDecision(
            gate_name="progress_plan_review",
            decision=GateDecisionValue.APPROVED.value,
            decided_by="system:no_open_questions",
            decided_at=NOW,
        )
    )
    executor._create_next_workload_run = AsyncMock(return_value="run_impl")
    stored = dataclasses.replace(
        _cycle(CID),
        execution_overrides={
            k: v for k, v in _cycle(CID).execution_overrides.items() if k != "plan_artifact_refs"
        },
    )

    await executor._workload_gate.decide(
        cycle=stored,
        cycle_id="cyc_inc",
        run=_FRAMING_RUN,
        workload_entry={"type": "framing", "gate": "progress_plan_review"},
        gate_name="progress_plan_review",
        current_run_id="run_frame",
        forwarding_overrides={"plan_artifact_refs": ["art_seed", "art_cr"]},
        framing_rerolls=0,
        framing_revisions=0,
        max_framing_rerolls=0,
        max_framing_revisions=0,
    )
    return executor._workload_gate._poll_inter_workload_gate.await_count == 1


@pytest.mark.parametrize(
    "asked", [False, True], ids=["a clean baseline", "a baseline the launch made ask"]
)
async def test_the_gate_seeds_the_launch_baseline_and_applies_no_fault(executor, asked):
    """#2290: a diagnostic's seed fault acts where the increment launches, before §24bm's
    late-answer carry, so the gate seeds the baseline the launch carried, as it carried it.
    Entered at the increment gate's approval, which seeds, on a cycle that declares the fault.
    Bug caught: the gate applying the fault again, so a clean baseline asks at the gate, where no
    late answer can reach the question, and the tier's late answer is never read live."""
    from squadops.campaigns.change_request import apply_manifest_delta
    from squadops.capabilities.handlers.fault_injection import seed

    baseline = (
        seed(_BASELINE, {"fault_injection": ["increment_design_asks"]}) if asked else _BASELINE
    )

    await _reach_the_gate(
        executor, _cycle(CID, profile="campaign-increment-asks", baseline=baseline)
    )

    [content] = [
        c.decode()
        for r, c in executor._artifact_vault.stored.values()
        if r.artifact_type == "interface_manifest"
    ]
    assert content == apply_manifest_delta(baseline, _REQUEST.manifest_delta)


async def test_the_plan_gate_stops_for_the_injected_question(executor):
    """#2279: the framing gate over an injected seed asks a human that question, which is what
    the plan-review tier escalates and the bound then expires (§24bk). Entered at
    ``WorkloadGate.decide``. Bug caught: a seed fault the question check does not read."""
    from squadops.capabilities.handlers.fault_injection import INJECTED_QUESTION, seed

    injected = seed(_ANSWERED, {"fault_injection": ["increment_design_asks"]})

    assert await _decide_framing_gate(executor, injected)
    assert _questions_asked(executor) == [INJECTED_QUESTION]


# --- SIP-0115 §5.5a (SIP-0109 §24cy): a goal-set Campaign's proposal at the gate ---


def _goal_set_change_request() -> tuple:
    """The reference request as a goal-set Campaign's rails store it: naming its item, with the
    revision it was created under."""
    from squadops.campaigns.change_request import content_hash, stored_change_request

    named = dataclasses.replace(_REQUEST, backlog_item="B-2", goals_revision=3)
    named = dataclasses.replace(named, content_hash=content_hash(named))
    return named, stored_change_request(named)


async def test_the_submission_records_the_item_and_the_revision_the_proposal_serves(
    executor, campaigns
):
    """Wiring: the derived backlog reads a proposal's item and revision from its submission row
    (§4, §5.5a), so the gate must write them from the stored request. Bugs caught: the row
    written without them, so every goal-set item reads pending forever and the rail lets the
    squad propose the same item again; or a request's hash computed without them, so a ruling
    binds to a proposal whose item could be changed after it."""
    request, document = _goal_set_change_request()
    executor._artifact_vault.stored["art_cr"] = _ref(
        "art_cr", "change_request", "change_request.yaml", document
    )

    await _reach_the_gate(executor, _cycle(CID))

    [submitted] = [e for e in await campaigns.control_log(CID) if e.operation == "submit"]
    assert (submitted.binding["backlog_item"], submitted.binding["goals_revision"]) == ("B-2", 3)
    assert submitted.binding["content_hash"] == request.content_hash != _REQUEST.content_hash


async def test_a_goals_revised_return_spends_none_of_the_revision_budget(revising, campaigns):
    """§5.5a: a ``goals_revised`` return is not a rejection. Bug caught: the framework's return
    counted as a supervisor's, so with the budget spent the cycle stops as
    ``revision_unavailable``, which §9.5 counts as rejected toward
    ``max_rejected_proposals_in_row``."""
    from squadops.campaigns.gate import ruling_transition
    from squadops.execution.workload_gate import GateOutcome

    async def returned_as_goals_revised(*_args):
        await campaigns.transition(
            CID,
            ruling_transition(
                GateDecisionValue.RETURNED_FOR_REVISION,
                ProposalBinding("prop_cap", 1, _REQUEST.content_hash, "sha-accepted"),
                run_id="run_prop",
                actor="operator-supervisor",
                actor_role="campaign-supervisor",
                reason="goals_revised: B-2 is no longer the next item",
                idempotency_key="rule-goals",
                goals_revised_from=GateDecisionValue.APPROVED,
            ),
        )
        return _returned("goals_revised: B-2 is no longer the next item")

    revising._workload_gate._poll_inter_workload_gate.side_effect = returned_as_goals_revised
    superseded = dataclasses.replace(_PROPOSAL_RUN, run_id="run_prop0", status="cancelled")
    revising._cycle_registry.list_runs.return_value = [superseded, _PROPOSAL_RUN]

    step = await _reach_the_gate(revising, _cycle(CID))

    assert step.outcome is GateOutcome.RE_EXECUTE
    revised = step.forwarding_overrides["campaign_proposal"]
    assert revised["supervisor_note"] == "goals_revised: B-2 is no longer the next item"


async def test_the_submission_carries_the_gaps_its_request_declares(
    executor, campaigns, monkeypatch
):
    """SIP-0109 §24ek (#3335), at the gate the live cycle reaches. Bug caught: the submission
    dropping the request's gaps, so the ruling route reads none declared and an approval that
    accepts none passes a proposal that declared some."""
    from unittest.mock import AsyncMock

    from squadops.campaigns.change_request import (
        CoverageGap,
        content_hash,
        stored_change_request,
    )

    gapped = dataclasses.replace(_REQUEST, gaps=(CoverageGap("G1", "r", "e", "w"),))
    declaring = stored_change_request(
        dataclasses.replace(gapped, content_hash=content_hash(gapped))
    )
    monkeypatch.setattr(
        executor._workload_gate, "_change_request_document", AsyncMock(return_value=declaring)
    )

    await _reach_the_gate(executor, _cycle(CID))

    stored = await campaigns.get_campaign(CID)
    assert stored.proposal.gaps == ("G1",)


# --- §24ft (#3830): a ruling is two writes, its row and then the gate's decision ---


async def _ruled_and_cut_off(campaigns, decision: GateDecisionValue, **row) -> None:
    """The proposal was submitted and ruled, and the process died before the gate's decision."""
    from squadops.campaigns.gate import ruling_transition

    proposal = (await campaigns.get_campaign(CID)).proposal
    returned = decision is GateDecisionValue.RETURNED_FOR_REVISION
    await campaigns.transition(
        CID,
        ruling_transition(
            decision,
            proposal.binding,
            run_id=proposal.run_id,
            actor="operator-supervisor",
            actor_role="campaign-supervisor",
            reason="Keep it backend only.",
            idempotency_key="k-rule",
            classification="scope_too_large" if returned else None,
            **{"decided_by": "service:operator-supervisor", **row},
        ),
    )


@pytest.fixture
async def restarted(executor, campaigns, monkeypatch):
    """The gate submitted its proposal; what waits at it from here is the real wait, over a real
    registry. ``executor.waited`` counts its sleeps, and the third ends the test's patience."""
    from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
    from squadops.cycles.models import Gate, RunStatus
    from squadops.execution import workload_gate

    await _reach_the_gate(executor, _cycle(CID))
    del executor._workload_gate._poll_inter_workload_gate
    registry = MemoryCycleRegistry()
    gate = Gate(INCREMENT_RULING_GATE, "the supervisor rules", ("proposal",))
    await registry.create_cycle(
        dataclasses.replace(
            _cycle(CID), task_flow_policy=TaskFlowPolicy(mode="sequential", gates=(gate,))
        )
    )
    await registry.create_run(dataclasses.replace(_PROPOSAL_RUN, status="queued"))
    for status in (RunStatus.RUNNING, RunStatus.COMPLETED):
        await registry.update_run_status(_PROPOSAL_RUN.run_id, status)
    executor._cycle_registry = registry
    executor.waited = 0

    async def sleep(_seconds):
        executor.waited += 1
        if executor.waited == 3:
            raise TimeoutError("still waiting")

    monkeypatch.setattr(workload_gate.asyncio, "sleep", sleep)
    return executor


@pytest.mark.parametrize(
    "decision", [GateDecisionValue.APPROVED, GateDecisionValue.RETURNED_FOR_REVISION]
)
async def test_a_ruling_cut_off_before_its_decision_is_finished_by_the_gate(
    restarted, campaigns, decision
):
    """Entered at ``decide``, where a restart takes the gate up again. Bugs caught: a campaign that
    was ruled waiting for good at a gate nobody will answer again; the decision recorded in the
    framework's name, or without the supervisor's words, which the revision reads; or the proposal
    submitted a second time, which the control log keeps as a refusal nobody caused."""
    await _ruled_and_cut_off(campaigns, decision)
    row = (await campaigns.control_log(CID))[-1]

    if decision is GateDecisionValue.APPROVED:
        await _reach_the_gate(restarted, _cycle(CID))
    else:  # what a return does next is the revision's own test
        await restarted._workload_gate._poll_inter_workload_gate(
            "run_prop", _cycle(CID), INCREMENT_RULING_GATE
        )

    [recorded] = (await restarted._cycle_registry.get_run("run_prop")).gate_decisions
    assert recorded == GateDecision(
        INCREMENT_RULING_GATE,
        decision.value,
        "service:operator-supervisor",
        row.committed_at,
        "Keep it backend only.",
    )
    assert restarted.waited == 0
    assert [e.operation for e in await campaigns.control_log(CID)][-2:] == ["submit", "rule"]


@pytest.mark.parametrize(
    ("row", "stored"),
    [
        ({"instruction_ids": ("mrec_a", "mrec_b")}, ("mrec_a",)),
        ({"decided_by": None}, ()),
    ],
    ids=["an-instruction-lost", "a-row-from-before"],
)
async def test_a_ruling_that_cant_be_finished_whole_waits_for_its_repeat(
    restarted, campaigns, caplog, row, stored
):
    """Bugs caught: the approved work started without an instruction the supervisor gave with the
    approval, which nothing would show; or a decision recorded with nobody's name on it."""
    await _ruled_and_cut_off(campaigns, GateDecisionValue.APPROVED, **row)
    restarted._failure_recall = MagicMock(
        task_instructions=AsyncMock(return_value=[MagicMock(record_id=r) for r in stored])
    )

    with pytest.raises(TimeoutError):
        await _reach_the_gate(restarted, _cycle(CID))

    assert (await restarted._cycle_registry.get_run("run_prop")).gate_decisions == ()
    [said] = [r for r in caplog.records if r.message.startswith("ruling_unfinished")]
    assert (said.idempotency_key, said.instructions_not_stored) == (
        "k-rule",
        ["mrec_b"] if stored else [],
    )


async def test_an_unreadable_control_log_leaves_the_gate_waiting(restarted, campaigns):
    """Bug caught: a look for a ruling that fails ending the wait, and with it the run, while the
    gate could still be answered."""

    class Unreadable:
        def __getattr__(self, name):
            return getattr(campaigns, name)

        async def control_log(self, _campaign_id):
            raise ConnectionError("the database is restarting")

    restarted._campaign_registry = Unreadable()

    with pytest.raises(TimeoutError, match="still waiting"):
        await restarted._workload_gate._poll_inter_workload_gate(
            "run_prop", _cycle(CID), INCREMENT_RULING_GATE
        )
