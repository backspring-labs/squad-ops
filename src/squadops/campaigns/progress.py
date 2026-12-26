"""A campaign hears its cycle end (SIP-0109 §10, §11, §12a; #1800, #1709).

At a campaign cycle's completion boundary (``CycleCompletion``, Appendix A's choke point):
1. **the ending** is read: rejected at the increment gate, the proposal run failed, or assessed;
2. **an accepted calibration's tree is promoted** in its own transition, before the decision
   (§10: promotion comes first), its identity the hash of the files the cycle delivered;
3. **the counters** are derived from the campaign's own records: its launches, its control log
   and its cycles' usage. Nothing keeps a second count that could disagree with them;
4. **the continuation decision** runs (``squadops.campaigns.continuation``) and is written in one
   control-log row, keyed by the cycle, with a launch intent under ``proceed``.

A cycle that stopped resumable (paused, or not terminal) has not ended, and is not decided. A
decision already recorded for the cycle is returned, not recomputed (§8.4).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from squadops.auth.models import Role
from squadops.campaigns import binding_hold
from squadops.campaigns.acceptance import DiscriminationReason, Held
from squadops.campaigns.backlog import campaign_backlog
from squadops.campaigns.calibration_record import (
    RECORDED_ENDING,
    CalibrationRecord,
    recorded_calibration,
)
from squadops.campaigns.campaign_branch import CampaignBranch, PromotionRefused
from squadops.campaigns.change_request import ChangeRequest, load_stored_change_request
from squadops.campaigns.close_contribution import INCREMENT_FAMILY
from squadops.campaigns.continuation import (
    UNCOUNTED_ABANDONMENT_ROWS,
    CampaignCounters,
    ContinuationDecision,
    CycleEnding,
    EndedCycle,
    Guard,
    PendingAction,
    calibration_record_decision,
    campaign_continuation_decision,
    cycle_verdict,
)
from squadops.campaigns.criterion_head import (
    CRITERION_HEAD_CHECK_ARTIFACT_TYPE,
    already_met_on_head,
)
from squadops.campaigns.escalation import (
    PARK_REASON,
    EscalationKind,
    EscalationState,
    RunAtGate,
    closing_transitions,
    escalations,
    parked_run,
    recorded_answers,
)
from squadops.campaigns.escalation_ending import end_decided, person_decision
from squadops.campaigns.evaluator_trees import FileTree
from squadops.campaigns.evidence import CycleRecords, digest, package, serialized
from squadops.campaigns.gate import (
    plan_gate_overdue_transitions,
    ruling_overdue_transitions,
    waiting_gate,
)
from squadops.campaigns.increment_tree import (
    ACCEPTED_TREE_ARTIFACT_TYPE,
    ACCEPTED_TREE_FILENAME,
    INCREMENT_EVALUATION_ARTIFACT_TYPE,
    VERIFIER_BUNDLE_ARTIFACT_TYPE,
    accepted_cycle_of,
    built_change_request,
    compose_accepted_tree,
    increment_seed,
    proposal_change_request,
)
from squadops.campaigns.launch_requests import CONTINUED_KEYS, bound_launch, increment_launch
from squadops.campaigns.ledger import STOPPED_FOR_ITEM_KEY
from squadops.campaigns.lifecycle import holding_row, holds
from squadops.campaigns.model_use import campaign_model_use
from squadops.campaigns.models import (
    AcceptedTree,
    Campaign,
    CampaignOutcome,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperation,
    ControlOperationRefused,
    ControlOutcome,
    CycleKind,
    LaunchIntentState,
    LaunchRequest,
    PlanGate,
    RefusalReason,
    StopWhen,
    TransitionResult,
)
from squadops.campaigns.prior_cycle import blocked_plays, evaluation_findings, prior_cycle_brief
from squadops.campaigns.product_routes import (
    ACCEPTED_PAGES,
    AcceptedPagesUnreadable,
    page_inventory,
    pages_held,
)
from squadops.campaigns.proposed_behaviours import (
    QA_PROPOSED_BEHAVIOURS_ARTIFACT_TYPE,
    merged_entries,
)
from squadops.campaigns.unapproved_proposals import unapproved_proposal, unapproved_rulings
from squadops.capabilities.handlers.fault_injection import seed as fault_seed
from squadops.contracts.cycle_request_profiles import load_profile
from squadops.cycles.contract_derivation import (
    is_interface_manifest,
    load_seeded_manifest_content,
)
from squadops.cycles.cycle_assessment import CycleAssessment
from squadops.cycles.cycle_end import CycleStopReason
from squadops.cycles.gate_attribution import is_machine_decision
from squadops.cycles.manifest_authoring import (
    open_decisions,
    resolve_answered_questions,
    resolve_late_answers,
)
from squadops.cycles.models import (
    ArtifactRef,
    Cycle,
    GateDecision,
    GateDecisionValue,
    GoalSetNotFoundError,
    IllegalStateTransitionError,
    Run,
    RunStatus,
    WorkloadType,
)
from squadops.cycles.vault_reads import retrieve_or_absent
from squadops.cycles.verification_integrity import RunVerdict
from squadops.remote_execution.models import (
    ASSERTION_RECORDS_ARTIFACT_TYPE,
    OPERATION_EVIDENCE_ARTIFACT_TYPE,
)
from squadops.remote_execution.setup_attribution import ATTRIBUTION_FILENAME

if TYPE_CHECKING:
    from squadops.ports.projects.goal_sets import GoalSetRegistryPort

logger = logging.getLogger(__name__)

#: The vault type of a campaign's evidence package and digest (§14).
EVIDENCE_ARTIFACT_TYPE = "campaign_evidence"

#: The role on the rows the completion boundary writes for the campaign.
COMPLETION_ROLE = "completion"

#: The states a campaign's cycle can wait at a plan gate in: the sweep reads their gates (§24aj)
#: and their escalations (§24bj).
_GATE_SWEEP_STATES = (
    CampaignState.CALIBRATING,
    CampaignState.BUILDING,
    CampaignState.REPAIRING,
    CampaignState.RETRYING,
)
#: Every other state a campaign can hold a decided escalation in (§24eh, #3174): the sweep ends
#: one a person decided there, from the stored decision, and nothing else. A completed campaign's
#: terminal row is its escalations' record (§24bk).
_DECIDED_SWEEP_STATES = tuple(
    state for state in CampaignState if state not in (*_GATE_SWEEP_STATES, CampaignState.COMPLETED)
)

#: How many repairs back a framing answer is looked for: a repair of a repair is bounded by the
#: policy's per-increment repairs, and a cycle naming itself must not loop (#1902).
_REPAIR_CHAIN_LIMIT = 8

#: Stops after which the cycle can still continue: a paused run resumes, and a run still
#: queued or running was not an ending at all (#1754).
_NOT_ENDED = frozenset({CycleStopReason.RUN_PAUSED, CycleStopReason.RUN_NOT_TERMINAL})

#: Stops at an inter-workload gate. After a framing run, each one stops the cycle before its build
#: (§24cb, #2704).
_GATE_STOPS = frozenset(
    {
        CycleStopReason.PLAN_REJECTED,
        CycleStopReason.GATE_REJECTED,
        CycleStopReason.REVISION_UNAVAILABLE,
        CycleStopReason.GATE_DECISION_UNRECOGNIZED,
        CycleStopReason.GATE_FAILED,
    }
)

#: The states a launched cycle runs in; its end moves the campaign to evaluating first (§17).
_RUNNING_STATES = frozenset(
    {CampaignState.BUILDING, CampaignState.REPAIRING, CampaignState.RETRYING}
)


#: The cycle endings a run declares in its terminal decision, by the stop reason the completion
#: boundary records for it (``cycle_end.STOP_REASON_FOR_TERMINAL_KIND``). Each is asked before the
#: proposal's endings, so a proposal run a skill stopped reads as the stop, never as a failed
#: proposal that row 6 proposes again unexplained.
_ENDING_DECLARED_BY_STOP: dict[CycleStopReason, CycleEnding] = {
    CycleStopReason.CRITERIA_NOT_CHECKABLE: CycleEnding.CRITERIA_NOT_CHECKABLE,
    CycleStopReason.SKILL_STOPPED: CycleEnding.SKILL_STOPPED,
    # §24ei (#3128): asked before the proposal's and the framing run's endings, so a gate that
    # couldn't read its recorded input is never ``proposal_failed`` or ``stopped_at_plan_gate``.
    CycleStopReason.GATE_INPUT_UNAVAILABLE: CycleEnding.GATE_INPUT_UNAVAILABLE,
}


def cycle_ending(
    stopped_because: CycleStopReason,
    last_run: Run,
    *,
    parked: bool,
    cycle_cancelled: bool,
    held: binding_hold.HoldClass | None = None,
) -> CycleEnding:
    """How the cycle ended, for the decision. The increment gate's rejection — and a proposal
    whose revisions were spent, which §9.5 counts as rejected — is ``rejected_at_gate``; a
    proposal run that failed, whose proposal the increment gate failed to submit (#2213), or whose
    gate returned a decision it doesn't know (#2704), is ``proposal_failed``; a plan gate whose
    escalation expired, its run cancelled for it, is ``parked`` (§24bj; ``parked`` is read from
    the control log by ``escalation.parked_run``); a run whose binding hold expired, cancelled for
    it, is ``held_store`` or ``held_input`` by the hold's cause class (§24bw;
    ``binding_hold.held_expiry``); a framing run stopped at its plan gate is
    ``stopped_at_plan_gate`` (§24cb, #2704); an implementation run that ended at its qa task
    because a criterion's test already passes on the head is ``criteria_not_checkable`` (§24cz,
    #2890; the completion boundary reads it from the run's terminal decision); any run, a
    proposal's included, that a task's skill stopped is ``skill_stopped`` (§24dz, SIP-0116 §17o;
    read the same way); a cycle somebody cancelled is ``cycle_cancelled`` (§24fg, #3568), whether
    the cancel landed between two runs or ended one. ``cycle_cancelled`` is the cycle's own flag:
    a run cancelled alone doesn't carry it. Everything else reached its assessment."""
    if parked and last_run.status == RunStatus.CANCELLED.value:
        return CycleEnding.PARKED
    if held is not None and last_run.status == RunStatus.CANCELLED.value:
        return (
            CycleEnding.HELD_STORE
            if held is binding_hold.HoldClass.STORE
            else CycleEnding.HELD_INPUT
        )
    if stopped_because is CycleStopReason.CYCLE_CANCELLED or (
        stopped_because is CycleStopReason.RUN_CANCELLED and cycle_cancelled
    ):
        return CycleEnding.CYCLE_CANCELLED
    declared = _ENDING_DECLARED_BY_STOP.get(stopped_because)
    if declared is not None:
        return declared
    if last_run.workload_type == WorkloadType.PROPOSAL:
        if stopped_because in (CycleStopReason.GATE_REJECTED, CycleStopReason.REVISION_UNAVAILABLE):
            return CycleEnding.REJECTED_AT_GATE
        if last_run.status == RunStatus.FAILED.value or stopped_because in (
            CycleStopReason.GATE_FAILED,
            CycleStopReason.GATE_DECISION_UNRECOGNIZED,
        ):
            return CycleEnding.PROPOSAL_FAILED
    if last_run.workload_type == WorkloadType.FRAMING and stopped_because in _GATE_STOPS:
        return CycleEnding.STOPPED_AT_PLAN_GATE
    return CycleEnding.ASSESSED


def decision_transition(
    campaign: Campaign,
    decision: ContinuationDecision,
    *,
    ending: CycleEnding,
    verdict: RunVerdict | None,
    launch: LaunchRequest | None,
    unbuilt: str | None = None,
    promotion_refused: str | None = None,
    goals_revision: int | None = None,
    ending_detail: str | None = None,
    stopped_for_item: str | None = None,
) -> CampaignTransition:
    """The decision's one control-log row (§10). Its binding records the decision whole — the
    row, the ending and verdict it read, and the outcome or the action with its guard — so the
    counters of later decisions are read back from it.

    ``goals_revision`` is the goal-set revision a ``stop_when: backlog_done`` decision read
    (SIP-0115 §5.5a): only a row that read one carries the key.

    - a terminal outcome completes the campaign;
    - ``escalate`` moves it to ``escalated``, waiting for the owner;
    - a guardable action under ``paused`` is held: the row records it, and the owner's resume
      executes it (§10);
    - a launch action under ``proceed`` writes its intent (``launch``). ``unbuilt`` names an
      action whose cycle cannot be launched yet; the campaign escalates with that reason rather
      than pretend to launch it.

    ``promotion_refused`` names why an accepted cycle's tree wasn't promoted (§24ce), whatever
    the decision. Only a row that has one carries the key, so every other row hashes as before.

    ``ending_detail`` is what the cycle's recorded ending names beyond its reason (§24ei: the
    artifact a gate couldn't read), so an escalation on row 11 says which artifact it was. Only
    a row that has one carries the key.

    ``stopped_for_item`` is the backlog item a proposal run was written for when a skill stopped
    it before it submitted a proposal (§24fc, #3496). Only such a row carries the key.

    A terminal decision asks the registry to record the Campaign's contribution (§24dc): it is
    derived under the Campaign's lock, from the log as the row commits on it, so a promotion
    committing meanwhile is on the record. Only a repository-backed Campaign's row carries it.
    """
    binding: dict = {
        "cycle_id": decision.cycle_id,
        "row": decision.row,
        "ending": ending.value,
        "verdict": verdict.value if verdict else None,
    }
    if promotion_refused is not None:
        binding["promotion_refused"] = promotion_refused
    if goals_revision is not None:
        binding["goals_revision"] = goals_revision
    if ending_detail is not None:
        binding["ending_detail"] = ending_detail
    if stopped_for_item is not None:
        binding[STOPPED_FOR_ITEM_KEY] = stopped_for_item
    decided, next_state, outcome = _decided(decision, unbuilt)
    return CampaignTransition(
        operation=ControlOperation.DECIDE,
        actor="squadops",
        actor_role=COMPLETION_ROLE,
        reason=f"cycle {decision.cycle_id} ended ({ending}); §10 row {decision.row}",
        idempotency_key=decision_key(decision.cycle_id),
        expected_state=campaign.state,
        next_state=next_state,
        outcome=outcome,
        target=decision.cycle_id,
        binding=binding | decided,
        launch=launch if next_state in _LAUNCH_STATES.values() else None,
        repository_backed=(
            campaign.accepted is not None and campaign.accepted.commit is not None
            if decision.terminal
            else None
        ),
    )


def record_decision_transition(
    record: CalibrationRecord,
    decision: ContinuationDecision,
    *,
    launch: LaunchRequest | None,
    unbuilt: str | None = None,
) -> CampaignTransition:
    """A calibration record's decision row (§24bv point 1, §24cc): as a cycle's, keyed by the
    record's id and naming it, never a cycle. Its ending is ``calibration_recorded``, and its
    verdict ``accepted``: row 5 read the record as an accepted calibration. A terminal one asks for
    ``contribution`` as a cycle's does (§24dc)."""
    decided, next_state, outcome = _decided(decision, unbuilt)
    return CampaignTransition(
        operation=ControlOperation.DECIDE,
        actor="squadops",
        actor_role=COMPLETION_ROLE,
        reason=f"calibration record {record.record_id} at {record.commit[:12]}; "
        f"§10 row {decision.row}",
        idempotency_key=decision_key(record.record_id),
        expected_state=CampaignState.CALIBRATING,
        next_state=next_state,
        outcome=outcome,
        target=record.record_id,
        binding={
            "calibration_record_id": record.record_id,
            "row": decision.row,
            "ending": RECORDED_ENDING,
            "verdict": RunVerdict.ACCEPTED.value,
        }
        | decided,
        launch=launch if next_state in _LAUNCH_STATES.values() else None,
        repository_backed=True if decision.terminal else None,
    )


def _decided(
    decision: ContinuationDecision, unbuilt: str | None
) -> tuple[dict, CampaignState, CampaignOutcome | None]:
    """What a decision row records of the decision, and the state and outcome it moves to."""
    if decision.terminal:
        assert decision.outcome is not None and decision.cause is not None
        return (
            {"outcome": decision.outcome.value, "cause": decision.cause.value},
            CampaignState.COMPLETED,
            decision.outcome,
        )
    assert decision.action is not None
    binding: dict = {
        "action": decision.action.value,
        "guard": decision.guard.value if decision.guard else None,
        "paused_by": decision.paused_by.value if decision.paused_by else None,
    }
    if decision.action is PendingAction.ESCALATE:
        return binding, CampaignState.ESCALATED, None
    if decision.guard is Guard.PAUSED:
        return binding, CampaignState.PAUSED, None
    if unbuilt is not None:
        return binding | {"unbuilt": unbuilt}, CampaignState.ESCALATED, None
    return binding, _LAUNCH_STATES[decision.action], None


#: The endings whose recorded detail a decision row carries (§24ei, §24ew, §24fg).
_ENDINGS_THAT_NAME_SOMETHING = frozenset(
    {CycleEnding.GATE_INPUT_UNAVAILABLE, CycleEnding.SKILL_STOPPED, CycleEnding.CYCLE_CANCELLED}
)


class CannotLaunch(ValueError):
    """An action the owner's word names, whose cycle cannot be launched (and why)."""


#: The actions the owner's word executes (§10): a held one on resume, or the one an escalation
#: ruling names. ``escalate`` is the waiting itself; stopping is ``abort``.
OWNER_ACTIONS = frozenset(
    {
        PendingAction.PROPOSE,
        PendingAction.ABANDON_AND_PROPOSE,
        PendingAction.REPAIR,
        PendingAction.RETRY,
    }
)


def _heard_now(campaign: Campaign, cycle: Cycle) -> bool:
    """Whether ``campaign``'s cycle's ending is decided now. A completed campaign has nothing to
    decide. A paused one holds what its ending would decide until it is resumed (§17, #2789): the
    re-hearing decides it then."""
    if campaign.state is CampaignState.COMPLETED:
        return False
    if campaign.state is CampaignState.PAUSED:
        logger.info(
            "campaign_cycle_ending_held_by_pause",
            extra={"cycle_id": cycle.cycle_id, "campaign_id": campaign.campaign_id},
        )
        return False
    return True


#: What a resume's row says it executed (``executes``): the action a limit's pause held, or the one
#: the resume named.
HELD_ACTION, NAMED_ACTION = "held", "ruling"


def held_action(log: list) -> PendingAction | None:
    """The action a pausing limit holds (§10): the one recorded on the latest applied row into
    ``paused``, when that row was a decision whose guard paused it. A supervisor's pause holds
    nothing, and its resume returns the campaign where it was. A pause made on top of a limit's
    leaves the action held."""
    entry = next(iter(holds(log)), None)
    if (
        entry is not None
        and entry.operation == ControlOperation.DECIDE
        and entry.binding.get("guard") == Guard.PAUSED
    ):
        return PendingAction(entry.binding["action"])
    return None


def owner_held(campaign: Campaign, log: list) -> str | None:
    """Why resuming ``campaign`` is the owner's alone (#1940, §24az), or ``None`` when the
    supervisor may resume it too. Read from the rows that hold it, never from the request:
    - **escalated** (§10): the owner's word names the action;
    - **paused by a limit** (§9.5): such a pause "resumes only on the owner's recorded word";
    - **paused by the owner**: the owner's hold, which the supervisor does not lift, whether the
      owner paused first or on top of the supervisor's own pause (§24fo).

    A pause the supervisor made is the supervisor's to lift. Every other state is nobody's hold,
    and a resume there is refused as stale and recorded, whoever asks."""
    if campaign.state is CampaignState.ESCALATED:
        return "escalated"
    if campaign.state is not CampaignState.PAUSED:
        return None
    if held_action(log) is not None:
        return "paused by a limit"
    holding = holding_row(log)
    if holding is None or holding.actor_role != Role.CAMPAIGN_SUPERVISOR:
        return "paused by the owner"
    return None


#: The cycles that build an increment's change: the increment, and its retries and repairs
#: (§10a). Each is judged by its own evaluation (§8) and promoted when accepted.
_INCREMENT_KINDS = (CycleKind.INCREMENT, CycleKind.RETRY, CycleKind.REPAIR)

#: The cycles whose accepted tree a promotion makes the campaign's (§12a).
_PROMOTED_KINDS = (CycleKind.CALIBRATION, *_INCREMENT_KINDS)

#: An increment's approved seed: its candidate manifest and change request (#1840).
_SEED_TYPES = frozenset({"interface_manifest", "change_request"})

#: Where a launch action takes the campaign (§17).
_LAUNCH_STATES = {
    PendingAction.PROPOSE: CampaignState.AT_PROPOSAL,
    PendingAction.ABANDON_AND_PROPOSE: CampaignState.AT_PROPOSAL,
    PendingAction.RETRY: CampaignState.RETRYING,
    PendingAction.REPAIR: CampaignState.REPAIRING,
}


def increment_verdict(
    kind: CycleKind, ending: CycleEnding, evaluation: dict | None
) -> RunVerdict | None:
    """An increment's own acceptance (§8): its evaluation's verdict. One that reached its
    assessment without an evaluation is ``blocked_unverified`` — never accepted unjudged. ``None``
    for every other cycle, and for an increment that never reached its build."""
    if kind not in _INCREMENT_KINDS or ending is not CycleEnding.ASSESSED:
        return None
    if evaluation is None:
        return RunVerdict.BLOCKED_UNVERIFIED
    try:
        return RunVerdict(str(evaluation.get("verdict")))
    except ValueError:
        return RunVerdict.BLOCKED_UNVERIFIED


def blocked_only_by_availability(evaluation: dict | None) -> bool:
    """Whether an increment's evaluation was blocked only by scenarios no worker took (#3045),
    as delivery recorded it. An evaluation written before the field carries no key and reads as
    ``False``: it keeps the routing it had then, a repair (row 8)."""
    return bool(
        evaluation
        and evaluation.get("verdict") == str(RunVerdict.BLOCKED_UNVERIFIED)
        and evaluation.get("blocked_only_by_availability") is True
    )


def already_met(evaluation: dict | None) -> tuple[str, ...]:
    """The new criteria an increment's evaluation found the accepted application already meets
    (#2315): each unmet only because its test passes on the accepted tree (``no_baseline_failure``,
    §8.2). Empty without an evaluation."""
    return tuple(
        str(d.get("criterion_id"))
        for d in (evaluation or {}).get("discriminations") or ()
        if not d.get("met") and d.get("reason") == str(DiscriminationReason.NO_BASELINE_FAILURE)
    )


def rejected_only_as_already_met(evaluation: dict | None) -> bool:
    """Whether those criteria are the whole of the evaluation's rejection (#2315, §24bq): it
    rejected, nothing is blocked, every frozen criterion held, every route rendered, and every new
    criterion it found unmet is already met. Then no repair can change the verdict."""
    if not evaluation or evaluation.get("verdict") != str(RunVerdict.REJECTED):
        return False
    if evaluation.get("blocked"):
        return False
    held = str(Held.HELD)
    if any(f.get("held") != held for f in evaluation.get("frozen") or ()):
        return False
    if any(r.get("held") != held for r in evaluation.get("routes") or ()):
        return False
    unmet = [d for d in evaluation.get("discriminations") or () if not d.get("met")]
    return bool(unmet) and len(unmet) == len(already_met(evaluation))


def _asserted(criterion: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a criterion's record a later prompt shows: what it states, and where."""
    return {k: criterion[k] for k in ("statement", "surface") if criterion.get(k)}


def frozen_criteria(log: list) -> tuple[dict, ...]:
    """Every criterion the campaign's promotions froze and none retired (§8.1), from the control
    log, in order."""
    frozen: dict[str, dict] = {}
    for entry in log:
        if (
            entry.operation is not ControlOperation.PROMOTE
            or entry.outcome is not ControlOutcome.APPLIED
        ):
            continue
        for criterion_id in entry.binding.get("retired_criteria") or ():
            frozen.pop(criterion_id, None)
        for criterion in entry.binding.get("frozen_criteria") or ():
            frozen[criterion["criterion_id"]] = dict(criterion)
    return tuple(frozen.values())


def accepted_pages(log: list) -> tuple[dict, ...]:
    """§24dq: the accepted-page inventory, every page the campaign's accepted increments added
    with the test ids acceptance last held it by (``product_routes.pages_held``), from the control
    log's applied promotions, in route order. Each PROMOTE row names the accepted tree it made, so
    the inventory read after a row is that tree's. A later row's record of a route replaces an
    earlier one's: a page an increment changed is recorded again with its ids then (§24dr item 2).

    Read before a proposal launches (§24dr item 5), so a record it can't read escalates the
    Campaign before the proposal runs, naming the row, rather than failing the proposal's task.

    Raises:
        AcceptedPagesUnreadable: An applied promotion of a repository-backed increment carries no
            inventory (written before §24dq: §24dr item 4), or one of its records names no route
            or no anchor. A calibration's promotion adds no page, and is never read for one."""
    pages: dict[str, dict] = {}
    for entry in log:
        if entry.operation is not ControlOperation.PROMOTE or entry.outcome is not (
            ControlOutcome.APPLIED
        ):
            continue
        on_branch = "commit" in entry.binding and "calibration_record_id" not in entry.binding
        row = (
            f"campaign {entry.campaign_id}'s promotion of {entry.target} (control-log row "
            f"{entry.seq}, {entry.entry_id})"
        )
        if on_branch and ACCEPTED_PAGES not in entry.binding:
            raise AcceptedPagesUnreadable(
                f"{row} was written before SIP-0109 §24dq, and records none of the pages it "
                "accepted. Its next proposal is refused (§24dr item 4): abort the Campaign and "
                "contribute its accepted increments (§24dc), or let it finish without proposing"
            )
        try:
            records = page_inventory(entry.binding.get(ACCEPTED_PAGES))
        except AcceptedPagesUnreadable as e:
            raise AcceptedPagesUnreadable(f"{row}: {e}") from e
        for route, ids in records.items():
            pages[route] = {"route": route, "anchor": ids[0], "testids": list(ids)}
    return tuple(pages[r] for r in sorted(pages))


def _approved_version(log: list, block: Mapping) -> Any:
    """The proposal version the latest applied approving ruling of ``block``'s proposal names
    (§9.2), or ``None`` when no version of it was approved. #2824: the launch block is written once,
    at the launch, so a proposal returned at version 1 and approved at version 2 inside the same
    cycle still reads 1 there. A proposal id is one increment's (#2578 part 2), and a re-proposal
    takes a new one, so the latest approval of this id is the version the cycle was built under."""
    approved = [
        entry.binding.get("version")
        for entry in log
        if entry.operation is ControlOperation.RULE
        and entry.outcome is ControlOutcome.APPLIED
        and entry.binding.get("decision") == GateDecisionValue.APPROVED.value
        and entry.binding.get("proposal_id") == block.get("proposal_id")
    ]
    return approved[-1] if approved else None


def _decided_already(log: list, unit: str) -> bool:
    """Whether ``unit``'s decision is on the log. One refused as stale decided nothing: a pause
    landed first, and the re-hearing decides the unit once it is lifted. Any other refusal stands,
    since the same decision would be refused again on every sweep."""
    return any(
        e.idempotency_key == decision_key(unit) and e.refusal is not RefusalReason.STALE_STATE
        for e in log
    )


def decision_key(cycle_id: str) -> str:
    """One decision per campaign cycle (§10): the key is the cycle's."""
    return f"decide:{cycle_id}"


@dataclass(frozen=True)
class CycleRecord:
    """What the counters read of one of the campaign's cycles."""

    kind: CycleKind
    tokens: int


def derive_counters(
    campaign: Campaign,
    log: list,
    launched: list[CycleRecord],
    *,
    ending: CycleEnding,
    now: datetime,
    objective_met: bool,
) -> CampaignCounters:
    """The counters, read from the campaign's own records with the ending cycle counted (§24b).

    ``log`` is the control log; ``launched`` the cycles its launches created, in order, this one
    last. Repair and retry cycles count since the increment cycle they serve; the rejected
    proposals in a row and the unaccepted increments are read from the earlier decisions' rows.
    """
    started = started_at(campaign, log)
    since_increment = []
    for record in launched:
        if record.kind in (CycleKind.INCREMENT, CycleKind.CALIBRATION):
            since_increment = []
        else:
            since_increment.append(record.kind)
    applied = [e for e in log if e.outcome == ControlOutcome.APPLIED]
    decisions = [
        e.binding for e in applied if e.operation == ControlOperation.DECIDE and "row" in e.binding
    ]
    return CampaignCounters(
        cycles=len(launched),
        elapsed_s=int((now - started).total_seconds()),
        tokens=sum(r.tokens for r in launched),
        repair_cycles=since_increment.count(CycleKind.REPAIR),
        retry_cycles=since_increment.count(CycleKind.RETRY),
        rejected_proposals_in_row=_in_row(CycleEnding.REJECTED_AT_GATE, ending, decisions),
        failed_proposals_in_row=_in_row(CycleEnding.PROPOSAL_FAILED, ending, decisions),
        skill_stops_in_row=_in_row(CycleEnding.SKILL_STOPPED, ending, decisions),
        # An abandonment is counted wherever it was executed: by a decision under ``proceed``,
        # or by the owner's word (a held action resumed, an escalation ruled).
        unaccepted_increments=sum(
            1
            for e in applied
            if e.binding.get("action") == PendingAction.ABANDON_AND_PROPOSE
            and (e.operation != ControlOperation.DECIDE or e.binding.get("guard") == Guard.PROCEED)
            # #2849 (§24ct), #2890 (§24cz): rows 16 and 19's abandonments (criteria the head
            # already meets) count toward no unaccepted limit.
            and e.binding.get("row") not in UNCOUNTED_ABANDONMENT_ROWS
        ),
        objective_met=objective_met,
    )


def started_at(campaign: Campaign, log: list) -> datetime:
    """When the campaign started: its elapsed time runs from here (§9.5), whether its calibration
    was a cycle or a record (§24bv point 1)."""
    return next(
        (e.committed_at for e in log if e.operation == ControlOperation.START), campaign.created_at
    )


def _in_row(kind: CycleEnding, ending: CycleEnding, decisions: list[dict]) -> int:
    """How many cycles in a row, the ending one last, ended ``kind``: the earlier ones read back
    from the decisions' rows until one ended otherwise."""
    if ending is not kind:
        return 0
    count = 1
    for binding in reversed(decisions):
        if binding.get("ending") != kind:
            break
        count += 1
    return count


def accepted_increments(log: list, intents: list) -> int:
    """The increments the campaign has accepted (§24ah): the applied PROMOTE rows of its
    increment-family cycles, each cycle once. The calibration's promotion is the accepted
    baseline, not an increment; a cycle no intent launched is not counted."""
    kinds = {i.cycle_id: i.cycle_kind for i in intents if i.cycle_id}
    return len(
        {
            e.binding.get("cycle_id")
            for e in log
            if e.operation == ControlOperation.PROMOTE
            and e.outcome == ControlOutcome.APPLIED
            and kinds.get(e.binding.get("cycle_id")) in _INCREMENT_FAMILY
        }
    )


#: The kinds whose acceptance is an increment's: the increment itself, or its repair or retry.
_INCREMENT_FAMILY = INCREMENT_FAMILY


#: Reads a cycle's assessment from the stores: ``squadops.execution.cycle_evidence.assess_cycle``.
Assess = Callable[[str], Awaitable[CycleAssessment]]


class CampaignProgress:
    def __init__(
        self,
        *,
        campaigns,
        cycles,
        vault,
        assess: Assess,
        launch: Callable[[], Awaitable[object]],
        evaluate_outcome: Callable[[Cycle], Awaitable[object]] | None,
        #: SIP-0113 §10l: ``(campaign_id, record)``, a repository-backed campaign's baseline
        #: reading, its calibration record's commit evaluated when the record is heard.
        evaluate_baseline: Callable[[str, CalibrationRecord], Awaitable[object]] | None,
        #: ``(campaign_id, cycle_ids, *, named_goals, calibration_record_id)``: SIP-0113's section
        #: (``campaign_outcomes``).
        outcome_section: Callable[..., Awaitable[dict | None]] | None,
        intervention_section: Callable[[str, list[ControlLogEntry]], Awaitable[dict]] | None,
        #: §24bv point 2: a repository-backed Campaign's branch in the managed clone. ``None``
        #: where no project registry and managed clone are wired: a repository-backed increment's
        #: promotion is then refused, and the campaign escalates naming it.
        campaign_branch: CampaignBranch | None,
        #: SIP-0115 §5.5a, §5.6: the goal sets a goal-set Campaign's decisions read
        #: (``stop_when: backlog_done``) and its proposals are launched against. ``None`` where
        #: none is wired: such a Campaign's decision raises, and the re-hearing retries it.
        goal_sets: GoalSetRegistryPort | None,
        #: §24fv: ``(campaign, cycle_id)``, the engine's counts read at each ending, for a campaign
        #: that has the engine to itself (``EngineKeeper.cycle_ended``). ``None`` where none is wired.
        read_engine: Callable[[Campaign, str], Awaitable[None]] | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._campaigns = campaigns
        self._cycles = cycles
        self._vault = vault
        self._assess = assess
        self._launch = launch
        # SIP-0113 §4.1 (#2414): each ending that reached its build is evaluated against the
        # campaign's pinned suite, reporting-only. ``None`` where no evaluator is wired.
        self._evaluate_outcome = evaluate_outcome
        # SIP-0113 §10l: a repository-backed campaign's calibration record is evaluated when it is
        # heard, before its promotion, reporting-only. ``None`` where no evaluator is wired.
        self._evaluate_baseline = evaluate_baseline
        # SIP-0113 §4.4 (#2418): what the evidence package carries of the campaign's outcome
        # evaluations. ``None`` where nothing is wired: the package then has no such section.
        self._outcome_section = outcome_section
        # SIP-0113 §4.3, §4.6 (#2418): the package's intervention ledger, which AOR reads.
        self._intervention_section = intervention_section
        self._campaign_branch = campaign_branch
        self._goal_sets = goal_sets
        self._read_engine = read_engine
        self._clock = clock
        # #1972: the cycles being heard now. The completion hook and the sweep's re-hearing share
        # this instance, so a cycle the hook is still deciding is not decided a second time
        # alongside it (two promotions, then a conflicting decision row refused and recorded).
        self._hearing: set[str] = set()
        # §24fk: one package is written at a time. The latest one stored is the one read, so it has
        # to be the one that read the records last.
        self._packaging = asyncio.Lock()

    async def cycle_ended(
        self, cycle: Cycle, last_run: Run, stopped_because: CycleStopReason
    ) -> ContinuationDecision | None:
        """Decide the campaign's next step for an ended cycle. ``None`` when the cycle did not
        end, the campaign has completed, the decision was already recorded or refused, or the cycle
        is being heard already (#1972: the hook and the sweep, at once)."""
        if stopped_because in _NOT_ENDED or cycle.cycle_id in self._hearing:
            return None
        self._hearing.add(cycle.cycle_id)
        try:
            decision = await self._hear(cycle, last_run, stopped_because)
            assert cycle.campaign_id is not None  # only a Campaign's cycle is heard
            await self._package_if_closed(cycle.campaign_id)
            return decision
        finally:
            self._hearing.discard(cycle.cycle_id)

    async def _hear(
        self, cycle: Cycle, last_run: Run, stopped_because: CycleStopReason
    ) -> ContinuationDecision | None:
        """The hearing (§10). #2789: an owner's pause or abort holds across it.

        - **A paused campaign's ending isn't decided while it is paused.** §17: a paused campaign
          holds its pending action until its resume. The decision has no way to be recorded as
          held under a pause it didn't make (``held_action`` reads only a limit's), so the
          ending waits. The re-hearing (``rehear_ended``, at startup and on the sweep's
          interval) decides it once the campaign is resumed.
        - **The campaign is read again before each write.** The assessment and the outcome
          evaluation can take minutes (SIP-0113 §4.1). A campaign that moved meanwhile (paused,
          aborted, anything) isn't promoted from the state read before them, nor decided from
          the state its promotion left. The re-hearing decides it as it then is, and its
          evaluation isn't taken twice.
        - **A refusal is logged, never raised,** for a move in the instant between a read and a
          write."""
        campaign = await self._campaigns.get_campaign(cycle.campaign_id)
        if not _heard_now(campaign, cycle):
            return None
        log = await self._campaigns.control_log(campaign.campaign_id)
        if _decided_already(log, cycle.cycle_id):
            return None
        # §24fv: before the assessment, which takes minutes, and before the next launch.
        if self._read_engine is not None:
            await self._read_engine(campaign, cycle.cycle_id)

        latest = await self._assess(cycle.cycle_id)
        ending = cycle_ending(
            stopped_because,
            last_run,
            parked=parked_run(log, last_run.run_id),
            held=binding_hold.held_expiry(log, last_run.run_id),
            cycle_cancelled=cycle.cancelled,
        )
        await self._settle_before_deciding(campaign, cycle, ending)
        kind = CycleKind(cycle.kind)
        evaluation = None
        if kind in _INCREMENT_KINDS and ending is CycleEnding.ASSESSED:
            evaluation = await self._increment_evaluation(last_run)
        ended = EndedCycle(
            cycle.cycle_id,
            kind,
            ending,
            increment_verdict(kind, ending, evaluation),
            rejected_only_as_already_met(evaluation),
            blocked_only_by_availability(evaluation),
        )
        verdict = cycle_verdict(latest, ended)

        # #2789: the assessment and the evaluation took minutes. Promote and decide from the
        # campaign as it is now, never from the state read before them.
        campaign, moved = await self._still(campaign, cycle.cycle_id)
        if moved:
            return None
        # §12a: a calibration's tree, and an increment's when its own acceptance holds too (§8.4).
        promoted = await self._promoted_and_evaluating(
            campaign,
            cycle,
            last_run,
            evaluation,
            promote=kind in _PROMOTED_KINDS and verdict is RunVerdict.ACCEPTED,
        )
        if promoted is None:
            return None
        campaign, not_promoted = promoted

        launched = await self._launched_cycles(campaign)
        objective_met, goals_revision = await self._objective_met(campaign)
        decision = campaign_continuation_decision(
            campaign,
            derive_counters(
                campaign,
                await self._campaigns.control_log(campaign.campaign_id),
                launched,
                ending=ending,
                now=self._clock(),
                objective_met=objective_met,
            ),
            ended,
            latest,
        )
        launch, unbuilt = None, None
        if not decision.terminal and decision.guard is Guard.PROCEED:
            launch, unbuilt = await self._decided_launch(
                campaign, decision.action, cycle, latest, not_promoted
            )
        # #2789: the promotion and the reads that build the decision and its launch come between
        # that read and this write. A campaign that moved meanwhile isn't decided over.
        campaign, moved = await self._still(campaign, cycle.cycle_id)
        if moved:
            return None
        try:
            result = await self._campaigns.transition(
                campaign.campaign_id,
                decision_transition(
                    campaign,
                    decision,
                    ending=ending,
                    verdict=verdict,
                    launch=launch,
                    unbuilt=unbuilt,
                    promotion_refused=not_promoted,
                    goals_revision=goals_revision,
                    ending_detail=await self._ending_detail(cycle.cycle_id, ending),
                    stopped_for_item=await self._stopped_for_item(campaign, cycle.cycle_id, ending),
                ),
            )
        except ControlOperationRefused as refused:
            logger.error(
                "campaign_decision_refused",
                extra={"cycle_id": cycle.cycle_id, "refusal": str(refused.entry.refusal)},
            )
            return None
        if result.intent is not None:
            await self._launch()
        return decision

    async def _settle_before_deciding(
        self, campaign: Campaign, cycle: Cycle, ending: CycleEnding
    ) -> None:
        """What the ending leaves to do before its decision is taken: a cycle that reached its
        assessment has its outcome evaluated (SIP-0113 §4.1), and a cancelled one's waiting plan
        gate escalation ends (§24fg). Its gate takes no answer now, and an escalated campaign's
        escalations aren't swept, so it would read ``pending`` until the owner's resume."""
        if ending is CycleEnding.ASSESSED:
            await self._outcome_evaluated(cycle)
        elif ending is CycleEnding.CYCLE_CANCELLED:
            await self._end_escalations(campaign)

    async def _promoted_and_evaluating(
        self,
        campaign: Campaign,
        cycle: Cycle,
        last_run: Run,
        evaluation: dict | None,
        *,
        promote: bool,
    ) -> tuple[Campaign, str | None] | None:
        """The accepted cycle promoted (§12a) and a running campaign moved to evaluating (§17):
        the campaign after both, and why an increment wasn't promoted (§24ce). ``None`` when a
        move made in the instant since the hearing's last read refused either write (#2789): the
        refusal is logged, never raised, and the re-hearing decides the campaign as it then is.

        A promotion already applied for the cycle is taken as written, not replayed. Its row was
        written with the state the campaign had then, and a re-hearing after the campaign moved
        (to ``evaluating``, or out of a pause and back) would send another state under the same
        key: a conflict the registry refuses (§12a). The branch's ref follows its row by the
        startup's and the sweep's re-sync (§24cd point 2)."""
        not_promoted = None
        try:
            if promote and not await self._promoted_already(campaign, cycle):
                campaign, not_promoted = await self._promoted(campaign, cycle, last_run, evaluation)
            if campaign.state in _RUNNING_STATES:
                campaign = await self._evaluating(campaign, cycle)
        except ControlOperationRefused as refused:
            logger.error(
                "campaign_cycle_promotion_refused",
                extra={"cycle_id": cycle.cycle_id, "refusal": str(refused.entry.refusal)},
            )
            return None
        return campaign, not_promoted

    async def _promoted_already(self, campaign: Campaign, cycle: Cycle) -> bool:
        """Whether the campaign's control log holds an applied promotion of ``cycle``'s tree."""
        return any(
            e.operation is ControlOperation.PROMOTE
            and e.outcome is ControlOutcome.APPLIED
            and e.target == cycle.cycle_id
            for e in await self._campaigns.control_log(campaign.campaign_id)
        )

    async def _still(self, campaign: Campaign, unit: str) -> tuple[Campaign, bool]:
        """#2789: the campaign read again, and whether it has moved from ``campaign``'s state, the
        one the hearing read before its long step. A moved campaign is logged, naming the ``unit``
        heard (a cycle or a calibration record), and left to the re-hearing, which reads it as it
        then is."""
        current = await self._campaigns.get_campaign(campaign.campaign_id)
        if current.state is campaign.state:
            return current, False
        logger.warning(
            "campaign_not_decided_campaign_moved",
            extra={"unit": unit, "from": campaign.state.value, "to": current.state.value},
        )
        return current, True

    async def _promoted(
        self, campaign: Campaign, cycle: Cycle, last_run: Run, evaluation: dict | None
    ) -> tuple[Campaign, str | None]:
        """The campaign after the accepted cycle's promotion, and ``None``; or, for an increment
        its campaign branch can't take (§24ce), the campaign unchanged and why. Nothing moved
        then: the decision names the refusal, and nothing launches on the tree the increment
        would have replaced."""
        try:
            return await self._promote(campaign, cycle, last_run, evaluation), None
        except PromotionRefused as e:
            logger.error(
                "campaign_promotion_refused", extra={"cycle_id": cycle.cycle_id, "refusal": str(e)}
            )
            return campaign, str(e)

    async def _decided_launch(
        self,
        campaign: Campaign,
        action: PendingAction | None,
        cycle: Cycle,
        latest: CycleAssessment,
        not_promoted: str | None,
    ) -> tuple[LaunchRequest | None, str | None]:
        """The launch a decision under ``proceed`` writes, or why it can't (``unbuilt``). An
        accepted cycle that wasn't promoted launches nothing (§24ce): the campaign escalates."""
        if not_promoted is not None:
            return None, f"cycle {cycle.cycle_id} was accepted and not promoted: {not_promoted}"
        assert action is not None
        # §24cy item 7: a goal-set Campaign's eligibility is read with this decision applied.
        built = await self._launch_for(
            campaign, action, cycle, latest, pending=(cycle.cycle_id, action.value)
        )
        return (built, None) if isinstance(built, LaunchRequest) else (None, built)

    async def _outcome_evaluated(self, cycle: Cycle) -> None:
        """SIP-0113 §4.1 (#2414): the cycle evaluated against its campaign's pinned suite, before
        its decision, so the evaluation has the box between cycles rather than beside the next one.
        Reporting-only: nothing here reads the record, and a failure is logged and never stops the
        decision. Only an ending that reached its build: one rejected at its gate built nothing,
        and would re-read the tree it was built on."""
        if self._evaluate_outcome is None:
            return
        try:
            await self._evaluate_outcome(cycle)
        except Exception:
            logger.exception(
                "outcome_evaluation_failed",
                extra={"cycle_id": cycle.cycle_id, "campaign_id": cycle.campaign_id},
            )

    async def _promote(
        self, campaign: Campaign, cycle: Cycle, last_run: Run, evaluation: dict | None = None
    ) -> Campaign:
        """§12a: the accepted tree is the files the cycle delivered, identified by their hash,
        in a transition of its own keyed by the cycle and that identity. An increment's new
        criteria are frozen with it (§8.1): each bundle stored, and named on the row, so every
        later increment is launched with it.

        A repository-backed increment's is the commit its run captured, on the campaign branch
        (``_promote_onto_branch``)."""
        if (
            cycle.source_context is not None
            and cycle.kind is not None
            and CycleKind(cycle.kind) in _INCREMENT_KINDS
        ):
            return await self._promote_onto_branch(campaign, cycle, last_run, evaluation)
        refs = await self._vault.list_artifacts(cycle_id=cycle.cycle_id, run_id=last_run.run_id)
        # #1887: an increment delivered its change, not the app — the whole tree is the one it
        # was built on, overlaid with what it delivered.
        chosen = await compose_accepted_tree(self._vault, accepted_cycle_of(cycle), refs)
        files = {}
        for name, art_id in chosen.items():
            _ref, content = await self._vault.retrieve(art_id)
            files[name] = content
        identity = FileTree.of(files).identity
        tree_ref = await self._store_accepted_tree(cycle, last_run, chosen)
        frozen = await self._freeze_bundles(cycle, last_run, evaluation)
        result = await self._campaigns.transition(
            campaign.campaign_id,
            CampaignTransition(
                operation=ControlOperation.PROMOTE,
                actor="squadops",
                actor_role=COMPLETION_ROLE,
                reason=f"cycle {cycle.cycle_id} accepted: its {len(files)} delivered files",
                idempotency_key=f"promote:{cycle.cycle_id}:{identity}",
                next_state=campaign.state,
                # #2789: refused, never written over an owner's move during the I/O before it.
                expected_state=campaign.state,
                target=cycle.cycle_id,
                binding={
                    "cycle_id": cycle.cycle_id,
                    "identity": identity,
                    "files": len(files),
                    "frozen_criteria": frozen,
                    "retired_criteria": list((evaluation or {}).get("retired") or ()),
                    "tree_ref": tree_ref,
                },
                accepted=AcceptedTree(identity, cycle.cycle_id),
            ),
        )
        return result.campaign

    async def _promote_onto_branch(
        self, campaign: Campaign, cycle: Cycle, last_run: Run, evaluation: dict | None
    ) -> Campaign:
        """§24bv point 2 (§24cd point 2): a repository-backed increment's accepted tree is the
        commit its run captured (contract 3), taken only when it was built on the branch's head.
        The row commits first, naming the commit beside the identity, and the branch's ref then
        follows it. Nothing is composed from the vault or stored there: the tree is the managed
        clone's. The increment's new criteria are frozen as any increment's are (§8.1).

        Raises:
            PromotionRefused: Nothing was written (``CampaignBranch.promotion``).
        """
        if self._campaign_branch is None:
            raise PromotionRefused(
                "this runtime reads no managed clone, so a repository-backed increment can't be "
                "promoted onto its campaign branch"
            )
        refs = await self._vault.list_artifacts(cycle_id=cycle.cycle_id, run_id=last_run.run_id)
        promotion = await self._campaign_branch.promotion(
            campaign, cycle.cycle_id, last_run.run_id, refs
        )
        accepted = promotion.accepted
        assert accepted.commit is not None
        frozen = await self._freeze_bundles(cycle, last_run, evaluation)
        pages = pages_held(evaluation)
        result = await self._campaigns.transition(
            campaign.campaign_id,
            CampaignTransition(
                operation=ControlOperation.PROMOTE,
                actor="squadops",
                actor_role=COMPLETION_ROLE,
                reason=f"cycle {cycle.cycle_id} accepted: its capture {accepted.commit[:12]}, on "
                "the campaign branch",
                idempotency_key=f"promote:{cycle.cycle_id}:{accepted.identity}",
                next_state=campaign.state,
                # #2789: refused, never written over an owner's move during the branch's reads and
                # the bundles' freezing before it.
                expected_state=campaign.state,
                target=cycle.cycle_id,
                binding={
                    "cycle_id": cycle.cycle_id,
                    "identity": accepted.identity,
                    "commit": accepted.commit,
                    "parent_commit": promotion.parent,
                    "verification_ref": promotion.verification_ref,
                    "frozen_criteria": frozen,
                    "retired_criteria": list((evaluation or {}).get("retired") or ()),
                    # #2938: what the product's own measurements said of it, on the record, so
                    # the digest, the gate and the viewer read it without opening the run.
                    **(
                        {"readings": (evaluation or {})["readings"]}
                        if (evaluation or {}).get("readings")
                        else {}
                    ),
                    # §24dq: the pages it added, and the inventory's that held again (§24dr
                    # item 2), with the ids acceptance held them by. No manifest learns them
                    # (§24bv point 5), so this row is their only record. Written on every one,
                    # empty for none (§24dr item 4): a row without it predates §24dq.
                    ACCEPTED_PAGES: pages,
                },
                accepted=accepted,
            ),
        )
        await self._campaign_branch.follow(result.campaign, previous=promotion.parent)
        return result.campaign

    async def _stopped_for_item(
        self, campaign: Campaign, cycle_id: str, ending: CycleEnding
    ) -> str | None:
        """The backlog item a stopped proposal run was written for (§24fc, #3496), or ``None``.

        A run a skill stopped before it submitted a proposal names no item, so the backlog's
        view showed its item ``pending`` with nothing said. On a goal set the item is fixed by
        the backlog's order: it is the next item as the decision reads it. A cycle that did
        submit a proposal named its item there, and its stop is that proposal's own ending."""
        goals = campaign.objective.goals
        if ending is not CycleEnding.SKILL_STOPPED or goals is None or self._goal_sets is None:
            return None
        log = await self._campaigns.control_log(campaign.campaign_id)
        if any(
            e.operation is ControlOperation.SUBMIT
            and e.outcome is ControlOutcome.APPLIED
            and e.binding.get("cycle_id") == cycle_id
            for e in log
        ):
            return None
        try:
            view, _revisions = await campaign_backlog(
                campaign, goal_sets=self._goal_sets, campaigns=self._campaigns
            )
        except (GoalSetNotFoundError, ValueError) as e:
            logger.warning("stopped_item_unread", extra={"cycle_id": cycle_id, "reason": str(e)})
            return None
        return view.next_item.item_id if view.next_item is not None else None

    async def _ending_detail(self, cycle_id: str, ending: CycleEnding) -> str | None:
        """What the cycle's recorded ending names beyond its reason, for the endings that name
        something: the artifact a gate couldn't read (§24ei), the skill and line a run was
        stopped on (§24ew), and who cancelled the cycle, and at which run (§24fg). Read from the
        record written before this campaign was told (§12a)."""
        if ending not in _ENDINGS_THAT_NAME_SOMETHING:
            return None
        end = await self._cycles.get_cycle_end(cycle_id)
        return end.detail if end is not None else None

    async def rehear_ended(self, cycle_ids: Iterable[str]) -> list[str]:
        """§12a (#1803): re-hear each campaign cycle that ended with no decision recorded — its
        completion hook failed, or the process stopped between the end and the decision. Read
        from the ending the cycle recorded (``RecordedEnd``), never from a stop reason
        reconstructed out of its runs; a cycle that recorded none is in flight, or ended before
        endings were recorded, and is left alone. ``cycle_ended`` returns a decision already
        recorded unchanged, so re-hearing a decided cycle changes nothing. One cycle that
        cannot be re-heard is logged and does not stop the rest. Returns the cycles decided now."""
        decided = []
        for cycle_id in cycle_ids:
            try:
                end = await self._cycles.get_cycle_end(cycle_id)
                if end is None:
                    continue
                cycle = await self._cycles.get_cycle(cycle_id)
                run = await self._cycles.get_run(end.last_run_id)
                if await self.cycle_ended(cycle, run, end.stopped_because) is not None:
                    decided.append(cycle_id)
            except Exception:
                logger.exception("campaign_rehear_failed", extra={"cycle_id": cycle_id})
        return decided

    async def calibration_recorded(self, campaign_id: str) -> TransitionResult | None:
        """§24bv point 1 (§24cc): a repository-backed campaign's start wrote a calibration record
        in place of launching a calibration cycle, so no cycle will end and ``cycle_ended`` will
        never hear it. The record goes through its own path, in the cycle's order (§10: promotion
        comes first): its tree is promoted, then row 5 decides, keyed by the record.

        SIP-0113 §10l: the record's commit is evaluated first, its baseline reading, which can take
        minutes. The campaign is read again after it: a pause or an abort applied meanwhile holds,
        and nothing is promoted or decided over it. A paused campaign is heard again once it is
        resumed into ``calibrating`` (``rehear_calibration_records``), its reading not taken twice.

        Returns the decision's row, or ``None`` when there is nothing to decide: the campaign isn't
        calibrating (completed, paused, or moved during the reading), its start recorded no record
        (it launched a calibration cycle), the record is decided already, or it is being heard
        already. A promotion refused by a move made in the instant between that read and the write
        is logged and returns ``None`` too, never raised over a start that was applied. Both writes
        are keyed, so hearing a record again after a restart between them replays the promotion
        and writes the decision once."""
        campaign = await self._campaigns.get_campaign(campaign_id)
        if campaign.state is not CampaignState.CALIBRATING:
            return None
        log = await self._campaigns.control_log(campaign_id)
        record = recorded_calibration(log)
        if record is None or record.record_id in self._hearing:
            return None
        if _decided_already(log, record.record_id):
            return None
        self._hearing.add(record.record_id)
        try:
            result = await self._hear_record(campaign_id, record, log)
            await self._package_if_closed(campaign_id)
            return result
        finally:
            self._hearing.discard(record.record_id)

    async def _hear_record(
        self, campaign_id: str, record: CalibrationRecord, log: list[ControlLogEntry]
    ) -> TransitionResult | None:
        """The record read, promoted and decided (``calibration_recorded``)."""
        # SIP-0113 §10l: the baseline reading, before the promotion, as a cycle's evaluation
        # comes before its own (§10: the box is between cycles). Reporting-only.
        await self._baseline_evaluated(campaign_id, record)
        # The second review of #2788 (P2-A): the reading took minutes, and the owner may have
        # paused or aborted meanwhile. Promote and decide from the campaign as it is now.
        read = await self._campaigns.control_log(campaign_id)
        campaign = await self._campaigns.get_campaign(campaign_id)
        if campaign.state is not CampaignState.CALIBRATING:
            logger.warning(
                "campaign_record_not_decided_campaign_moved",
                extra={"record_id": record.record_id, "state": campaign.state.value},
            )
            return None
        try:
            campaign = await self._promote_record(campaign, record, read[-1].seq)
        except ControlOperationRefused as refused:
            logger.error(
                "campaign_record_promotion_refused",
                extra={"record_id": record.record_id, "refusal": str(refused.entry.refusal)},
            )
            return None
        decision = calibration_record_decision(
            campaign,
            record.record_id,
            elapsed_s=int((self._clock() - started_at(campaign, log)).total_seconds()),
        )
        launch, unbuilt = None, None
        if not decision.terminal and decision.guard is Guard.PROCEED:
            assert decision.action is not None
            built = await self._launch_for(campaign, decision.action, None)
            launch, unbuilt = (built, None) if isinstance(built, LaunchRequest) else (None, built)
        # The review of #2792 (P2): the branch's follow and the reads that build the launch come
        # between the promotion and this write. A campaign that moved meanwhile isn't decided
        # over; the re-hearing decides it once it is calibrating again.
        campaign, moved = await self._still(campaign, record.record_id)
        if moved:
            return None
        try:
            result = await self._campaigns.transition(
                campaign_id,
                record_decision_transition(
                    record,
                    decision,
                    launch=launch,
                    unbuilt=unbuilt,
                ),
            )
        except ControlOperationRefused as refused:
            logger.error(
                "campaign_record_decision_refused",
                extra={"record_id": record.record_id, "refusal": str(refused.entry.refusal)},
            )
            return None
        if result.intent is not None:
            await self._launch()
        return result

    async def _baseline_evaluated(self, campaign_id: str, record: CalibrationRecord) -> None:
        """SIP-0113 §10l: the record's commit evaluated against the campaign's pinned suite, its
        baseline reading. Reporting-only, as ``_outcome_evaluated`` is: nothing here reads the
        reading, and a failure (the registry, the configuration, the clone) is logged and leaves
        it absent, never stopping the record's promotion or its decision. A record heard again
        after a restart is read once: the evaluator skips a reading already written."""
        if self._evaluate_baseline is None:
            return
        try:
            await self._evaluate_baseline(campaign_id, record)
        except Exception:
            logger.exception(
                "baseline_evaluation_failed",
                extra={"campaign_id": campaign_id, "record_id": record.record_id},
            )

    async def _promote_record(
        self, campaign: Campaign, record: CalibrationRecord, judged_through: int
    ) -> Campaign:
        """§12a for a calibration record: the accepted tree is the record's commit, by its tree
        identity, naming the record (§24cc). Nothing is stored in the vault: the tree is the
        managed clone's at that commit, and nothing is frozen, since no criterion was judged.

        The campaign's branch starts there (§24bv point 2): its ref is created once the row has
        committed. A replayed promotion finds it made. A pause that lands after ``judged_through``
        refuses it as stale (§24fp); the row's own content is what it always was, so it replays."""
        accepted = record.accepted_tree
        result = await self._campaigns.transition(
            campaign.campaign_id,
            CampaignTransition(
                operation=ControlOperation.PROMOTE,
                actor="squadops",
                actor_role=COMPLETION_ROLE,
                reason=f"calibration record {record.record_id}: the tree at {record.commit[:12]}",
                idempotency_key=f"promote:{record.record_id}:{accepted.identity}",
                next_state=campaign.state,
                target=record.record_id,
                binding={
                    "calibration_record_id": record.record_id,
                    "identity": accepted.identity,
                    "commit": record.commit,
                    "development_configuration_revision": (
                        record.development_configuration_revision
                    ),
                    "frozen_criteria": [],
                    "retired_criteria": [],
                },
                accepted=accepted,
                judged_through=judged_through,
            ),
        )
        if self._campaign_branch is not None:
            await self._campaign_branch.follow(result.campaign, previous=None)
        return result.campaign

    async def resync_campaign_branches(self) -> list[str]:
        """§24cd point 2: every campaign branch whose ref disagrees with its row (a stop between
        a promotion's row and its ref, or a follow that failed) is moved to the row, at startup
        and on the sweep's interval. Returns the campaigns whose ref moved."""
        if self._campaign_branch is None:
            return []
        return await self._campaign_branch.resync(self._campaigns)

    async def rehear_calibration_records(self) -> list[str]:
        """§12a for a calibration record (§24cc): each calibrating campaign whose start wrote a
        record that was never decided (the process stopped between the start and the decision, or
        the start's own hearing failed) is heard now, at startup and on the sweep's interval, as
        ``rehear_ended`` hears a cycle. One campaign that cannot be heard is logged and does not
        stop the rest. Returns the campaigns decided now."""
        decided = []
        for campaign in await self._campaigns.campaigns_in_state(CampaignState.CALIBRATING):
            try:
                if await self.calibration_recorded(campaign.campaign_id) is not None:
                    decided.append(campaign.campaign_id)
            except Exception:
                logger.exception(
                    "campaign_record_rehear_failed", extra={"campaign_id": campaign.campaign_id}
                )
        return decided

    async def sweep_ruling_bounds(self) -> list[ControlLogEntry]:
        """§9.2, §9.5 (§24ae): each campaign whose increment gate has waited past a seat's ruling
        bound gets that seat's ``ruling_overdue`` row, once per proposal version. Nothing rules
        on the gate, and the campaign stays ``awaiting_ruling``. A row refused because the
        campaign moved in the meantime (a ruling landed) is logged; one campaign that cannot be
        swept does not stop the rest. Returns the rows written."""
        written = []
        for campaign in await self._campaigns.campaigns_in_state(CampaignState.AWAITING_RULING):
            try:
                log = await self._campaigns.control_log(campaign.campaign_id)
                for transition in ruling_overdue_transitions(campaign, log, self._clock()):
                    result = await self._campaigns.transition(campaign.campaign_id, transition)
                    if not result.replayed:
                        written.append(result.entry)
            except ControlOperationRefused as refused:
                logger.info(
                    "campaign_ruling_overdue_refused",
                    extra={"campaign_id": campaign.campaign_id, "refusal": refused.entry.refusal},
                )
            except Exception:
                logger.exception(
                    "campaign_ruling_sweep_failed", extra={"campaign_id": campaign.campaign_id}
                )
        written.extend(await self._sweep_plan_gates())
        written.extend(await self._sweep_escalations())
        return written

    async def _sweep_plan_gates(self) -> list[ControlLogEntry]:
        """#1708: a campaign's cycle waiting at a gate after framing (a plan that asked a design
        question) is bounded as the increment gate is: one ``ruling_overdue`` row per seat whose
        bound has passed, keeping the campaign where it is. Nothing answers the gate."""
        written = []
        for state in _GATE_SWEEP_STATES:
            for campaign in await self._campaigns.campaigns_in_state(state):
                try:
                    waiting = await self._waiting_gate(campaign)
                    if waiting is None:
                        continue
                    log = await self._campaigns.control_log(campaign.campaign_id)
                    if any(e.run_id == waiting.run_id for e in escalations(log, campaign.state)):
                        # §24bj: an escalated gate's bound is its escalation's expiry, which
                        # parks the cycle; an overdue row saying it still waits would contradict it.
                        continue
                    for transition in plan_gate_overdue_transitions(
                        campaign, log, waiting, self._clock()
                    ):
                        result = await self._campaigns.transition(campaign.campaign_id, transition)
                        if not result.replayed:
                            written.append(result.entry)
                except ControlOperationRefused as refused:
                    logger.info(
                        "campaign_gate_overdue_refused",
                        extra={
                            "campaign_id": campaign.campaign_id,
                            "refusal": refused.entry.refusal,
                        },
                    )
                except Exception:
                    logger.exception(
                        "campaign_gate_sweep_failed", extra={"campaign_id": campaign.campaign_id}
                    )
        return written

    async def _sweep_escalations(self) -> list[ControlLogEntry]:
        """§24bj: each pending escalation of a working campaign ends once, read against its run:
        resolved when a person decided its gate, superseded when its run stopped waiting without
        one, expired when the ruling bound passed with it still waiting. An expiry cancels the
        run, so the cycle ends parked; a person's decision that lands first wins, and the run is
        left to it. One campaign that cannot be swept does not stop the rest.

        §24eh (#3174): a person's decision ends its escalation at the gate route. A decision
        whose ending wasn't written there (the runtime stopped between the two) is ended here,
        in whatever state its campaign has reached since."""
        written = []
        for state in _GATE_SWEEP_STATES:
            for campaign in await self._campaigns.campaigns_in_state(state):
                try:
                    written.extend(await self._end_escalations(campaign))
                except Exception:
                    logger.exception(
                        "campaign_escalation_sweep_failed",
                        extra={"campaign_id": campaign.campaign_id},
                    )
        for state in _DECIDED_SWEEP_STATES:
            for campaign in await self._campaigns.campaigns_in_state(state):
                try:
                    written.extend(
                        await end_decided(self._campaigns, self._cycles, campaign, self._clock())
                    )
                except Exception:
                    logger.exception(
                        "campaign_escalation_sweep_failed",
                        extra={"campaign_id": campaign.campaign_id},
                    )
        return written

    async def _end_escalations(self, campaign: Campaign) -> list[ControlLogEntry]:
        log = await self._campaigns.control_log(campaign.campaign_id)
        open_ = [e for e in escalations(log, campaign.state) if e.state is EscalationState.PENDING]
        written = await self._end_binding_holds(
            campaign, log, [e for e in open_ if e.kind is EscalationKind.BINDING_HOLD]
        )
        await self._finish_expired_holds(campaign, log)
        pending = [e for e in open_ if e.kind is EscalationKind.PLAN_REVIEW]
        if not pending:
            return written
        waiting = await self._waiting_gate(campaign)
        runs = {}
        for esc in pending:
            decision = person_decision(await self._cycles.get_run(esc.run_id), esc.gate_name)
            runs[esc.run_id] = RunAtGate(
                waiting=waiting is not None
                and (waiting.run_id, waiting.gate_name) == (esc.run_id, esc.gate_name),
                decided_by=decision.decided_by if decision is not None else None,
                decided_at=decision.decided_at if decision is not None else None,
            )
        for transition in closing_transitions(campaign, log, runs, self._clock()):
            try:
                result = await self._campaigns.transition(campaign.campaign_id, transition)
            except ControlOperationRefused as refused:
                logger.info(
                    "campaign_escalation_close_refused",
                    extra={"campaign_id": campaign.campaign_id, "refusal": refused.entry.refusal},
                )
                continue
            if result.replayed:
                continue
            written.append(result.entry)
            if transition.binding["state"] == EscalationState.EXPIRED:
                await self._park(transition.target)
        return written

    async def _end_binding_holds(
        self, campaign: Campaign, log: list[ControlLogEntry], pending: list
    ) -> list[ControlLogEntry]:
        """§24bw: each pending binding hold of the campaign, read against its run's hold record
        (SIP-0110 §A.3.6, ``Run.binding_holds``): resolved when re-supply released it, superseded
        when the run stopped being held without it, expired when the ruling bound passed. An
        expiry cancels the run and records the release, so the cycle ends by the hold's cause,
        never parked."""
        if not pending:
            return []
        holds = {}
        for esc in pending:
            run = await self._cycles.get_run(esc.run_id)
            hold = next((h for h in run.binding_holds if h.hold_id == esc.hold_id), None)
            if hold is None:
                continue
            holds[esc.hold_id] = binding_hold.HoldAtRun(
                held=run.status == RunStatus.PAUSED.value and hold.released_at is None,
                released_cause=hold.cause,
            )
        written = []
        for transition in binding_hold.closing_transitions(campaign, log, holds, self._clock()):
            try:
                result = await self._campaigns.transition(campaign.campaign_id, transition)
            except ControlOperationRefused as refused:
                logger.info(
                    "campaign_binding_hold_close_refused",
                    extra={"campaign_id": campaign.campaign_id, "refusal": refused.entry.refusal},
                )
                continue
            if result.replayed:
                continue
            written.append(result.entry)
            if transition.binding["state"] == EscalationState.EXPIRED:
                await self._end_held(transition.target, next(
                    e.hold_id for e in pending
                    if e.escalation_id == transition.binding["escalation_id"]
                ))  # fmt: skip
        return written

    async def _end_held(self, run_id: str | None, hold_id: str | None) -> None:
        """Record the expired hold's release, then cancel its run with the reason: the executor's
        poll sees the cancellation, and the cycle ends by the hold's cause class. The release is
        the registry's compare-and-set, so a re-supply that landed since the sweep read the run
        wins: the run goes on, and the expiry stands in the record beside it, as a plan gate's
        late decision does (§24bk)."""
        assert run_id is not None and hold_id is not None
        landed = await self._cycles.release_binding_hold(
            run_id, hold_id, released_at=self._clock(), cause=binding_hold.EXPIRED_CAUSE
        )
        if not landed:
            logger.info("campaign_binding_hold_released_first", extra={"run_id": run_id})
            return
        await self._cancel_expired(run_id)

    async def _finish_expired_holds(self, campaign: Campaign, log: list[ControlLogEntry]) -> None:
        """#2642: an expired hold's run that is still paused on the release the sweep recorded,
        cancelled now. An expiry is three writes (the escalation's close, the release, the
        cancel), and the close takes it out of the pending ones, so a cancel that raised is retried
        here on the next sweep, or the run would stay paused for good with the executor waiting on
        a cancellation nothing sends."""
        for esc in escalations(log, campaign.state):
            if (
                esc.kind is not EscalationKind.BINDING_HOLD
                or esc.state is not EscalationState.EXPIRED
            ):
                continue
            run = await self._cycles.get_run(esc.run_id)
            hold = next((h for h in run.binding_holds if h.hold_id == esc.hold_id), None)
            if (
                run.status == RunStatus.PAUSED.value
                and hold is not None
                and hold.cause == binding_hold.EXPIRED_CAUSE
            ):
                await self._cancel_expired(esc.run_id)

    async def _cancel_expired(self, run_id: str) -> None:
        try:
            await self._cycles.update_run_status(
                run_id, RunStatus.CANCELLED, failure_reason=binding_hold.HOLD_EXPIRED_REASON
            )
        except IllegalStateTransitionError:
            logger.info("campaign_binding_hold_run_already_ended", extra={"run_id": run_id})

    async def _park(self, run_id: str | None) -> None:
        """Cancel the expired escalation's run, so its gate's poll ends and the cycle ends parked.
        A person's decision that landed since the sweep read the run wins: the run goes on."""
        assert run_id is not None
        try:
            # §24bj: cancelled with its reason, so the run says why it ended without the log.
            if not await self._cycles.park_run(run_id, PARK_REASON):
                logger.info("campaign_escalation_park_skipped_decided", extra={"run_id": run_id})
        except IllegalStateTransitionError:
            logger.info("campaign_escalation_park_run_already_ended", extra={"run_id": run_id})

    async def _waiting_gate(self, campaign: Campaign):
        """The gate the campaign's newest launched cycle waits at, if any. A cancelled cycle
        waits at none: nothing runs after its gate, whatever is decided there (§24fg)."""
        launched = [
            i
            for i in await self._campaigns.launch_intents(campaign.campaign_id)
            if i.state is LaunchIntentState.LAUNCHED and i.cycle_id
        ]
        if not launched:
            return None
        cycle_id = max(launched, key=lambda i: i.created_at).cycle_id
        cycle = await self._cycles.get_cycle(cycle_id)
        if cycle.cancelled:
            return None
        runs = await self._cycles.list_runs(cycle_id)
        return waiting_gate(cycle_id, cycle.resolved_config().get("workload_sequence") or [], runs)

    async def owner_action(
        self,
        campaign: Campaign,
        action: PendingAction,
        *,
        held: bool,
        actor: str,
        actor_role: str,
        reason: str,
        idempotency_key: str,
    ) -> CampaignTransition:
        """The owner's word executing ``action`` (§10), as a ``resume`` row: a launch action's
        intent is written in it, and ``abandon_and_propose`` records its abandonment with it.
        The action is executed as recorded — a held one is never recomputed. Raises
        :class:`CannotLaunch` for an action this campaign cannot execute."""
        if action not in OWNER_ACTIONS:
            raise CannotLaunch(f"{action} is not an action the owner's word executes")
        cycle = await self._last_decided_cycle(campaign)
        # SIP-0115 §5.3 (§24cy item 7): the word's row isn't written yet, so a goal-set Campaign's
        # eligibility is read with it applied: a ``propose`` returns the decided increment's item
        # to pending, an ``abandon_and_propose`` reads it abandoned.
        pending = (cycle.cycle_id, action.value) if cycle is not None else None
        built = await self._launch_for(campaign, action, cycle, pending=pending)
        if isinstance(built, str):
            raise CannotLaunch(built)
        return CampaignTransition(
            operation=ControlOperation.RESUME,
            actor=actor,
            actor_role=actor_role,
            reason=reason,
            idempotency_key=idempotency_key,
            next_state=_LAUNCH_STATES[action],
            expected_state=campaign.state,
            binding={"action": action.value, "executes": HELD_ACTION if held else NAMED_ACTION},
            launch=built,
        )

    async def _run_records(self, cycle_id: str) -> tuple[tuple, tuple, tuple]:
        """Each run's revision forms (#1710) and lint reading (#1937), from its persisted
        summary, and how long its gates waited (#3356), in run order."""
        forms, lint, waits = [], [], []
        for run in sorted(await self._cycles.list_runs(cycle_id), key=lambda r: r.run_number):
            summary = await self._cycles.get_run_loop_summary(run.run_id)
            forms.append(
                {
                    "run_id": run.run_id,
                    "workload_type": run.workload_type,
                    "forms": None if summary is None else summary.revision_forms,
                }
            )
            lint.append(
                {
                    "run_id": run.run_id,
                    "workload_type": run.workload_type,
                    "findings": None if summary is None else summary.lint_findings,
                }
            )
            waits += [
                {
                    "run_id": run.run_id,
                    "workload_type": run.workload_type,
                    "gate_name": decision.gate_name,
                    "waited_from": run.finished_at,
                    "decided_at": decision.decided_at,
                }
                for decision in run.gate_decisions
                if run.finished_at is not None and decision.decided_at > run.finished_at
            ]
        return tuple(forms), tuple(lint), tuple(waits)

    async def _package_if_closed(self, campaign_id: str) -> None:
        """§14, §24fk: a hearing that ends on a completed Campaign writes its package, whoever
        completed it. This hearing's own decision may have. So may an abort, before the hearing or
        during it: an abort completes the Campaign and then cancels its cycle, so the package it
        writes comes before what the cycle still records as it stops (its last run's verdict,
        tokens and calls) and before a reading this hearing was taking. The close is committed
        whatever happens here. A failure is logged, and ``POST …/package`` writes it later."""
        if (await self._campaigns.get_campaign(campaign_id)).state is not CampaignState.COMPLETED:
            return
        try:
            await self.materialize_package(campaign_id)
        except Exception:
            logger.exception(
                "campaign_package_not_materialized", extra={"campaign_id": campaign_id}
            )

    async def materialize_package(self, campaign_id: str) -> tuple[str, str, str]:
        """Store the campaign's evidence package and its digest (§14, #1710): a projection of
        its records, idempotent by the package's identity. Returns (identity, the package's
        artifact id, the digest's). One is written at a time (§24fk)."""
        async with self._packaging:
            campaign, doc = await self._package_document(campaign_id)
            for ref in await self._vault.list_artifacts(
                project_id=campaign.project_id, artifact_type=EVIDENCE_ARTIFACT_TYPE
            ):
                if (
                    ref.metadata.get("campaign_id") == campaign_id
                    and ref.metadata.get("identity") == doc["identity"]
                    and ref.metadata.get("part") == "package"
                ):
                    digest_id = ref.metadata.get("digest_artifact_id", "")
                    return doc["identity"], ref.artifact_id, digest_id
            digest_ref = await self._store_evidence(
                campaign,
                doc["identity"],
                "digest",
                f"campaign-{campaign_id}-digest.md",
                digest(doc).encode("utf-8"),
                "text/markdown",
                {},
            )
            package_ref = await self._store_evidence(
                campaign,
                doc["identity"],
                "package",
                f"campaign-{campaign_id}-package.json",
                serialized(doc),
                "application/json",
                {"digest_artifact_id": digest_ref.artifact_id},
            )
            return doc["identity"], package_ref.artifact_id, digest_ref.artifact_id

    async def _package_document(self, campaign_id: str) -> tuple[Campaign, dict]:
        """The Campaign and its package, read from its records. A cycle whose assessment cannot
        be read is in the package with the reason, never left out."""
        campaign = await self._campaigns.get_campaign(campaign_id)
        log = await self._campaigns.control_log(campaign_id)
        launches = await self._campaigns.launch_intents(campaign_id)
        records = []
        for intent in launches:
            if not intent.cycle_id:
                continue
            try:
                assessment = await self._assess(intent.cycle_id)
            except Exception as e:  # noqa: BLE001 — the package says what it could not read
                assessment = {"unreadable": f"{type(e).__name__}: {e}"}
            revision_forms, lint_findings, gate_waits = await self._run_records(intent.cycle_id)
            records.append(
                CycleRecords(
                    cycle_id=intent.cycle_id,
                    kind=intent.cycle_kind.value,
                    assessment=assessment,
                    failure_records=await self._cycles.get_failure_records(intent.cycle_id),
                    revision_forms=revision_forms,
                    lint_findings=lint_findings,
                    gate_waits=gate_waits,
                )
            )
        doc = package(
            campaign,
            log,
            launches,
            records,
            outcomes=await self._outcomes(campaign_id, [r.cycle_id for r in records], log),
            interventions=await self._interventions(campaign_id, log),
            assessments=await self._assessments(campaign),
        )
        return campaign, doc

    async def _outcomes(
        self, campaign_id: str, cycle_ids: list[str], log: list[ControlLogEntry]
    ) -> dict | None:
        """SIP-0113 §4.4 (#2418): the package's outcome section. A failure to read it is in the
        package with the reason, never a package that isn't written. A repository-backed
        campaign's baseline is its calibration record's reading (§10l), named by the record its
        start wrote."""
        if self._outcome_section is None:
            return None
        try:
            named = await self._named_goals(cycle_ids)
            record = recorded_calibration(log)
            return await self._outcome_section(
                campaign_id,
                cycle_ids,
                named_goals=named,
                calibration_record_id=record.record_id if record is not None else None,
            )
        except Exception as e:  # noqa: BLE001 — the package says what it could not read
            logger.exception("campaign_outcomes_unreadable", extra={"campaign_id": campaign_id})
            return {"unreadable": f"{type(e).__name__}: {e}"}

    async def _named_goals(self, cycle_ids: list[str]) -> dict[str, tuple[str, ...]]:
        """SIP-0113 §4.5: each increment's ``moves_goals``, read from the approved change request it
        built, by the lookup its promotion reads (``built_change_request``). A cycle that named none
        is left out."""
        named: dict[str, tuple[str, ...]] = {}
        for cycle_id in cycle_ids:
            runs = await self._cycles.list_runs(cycle_id)
            if not runs:
                continue
            cycle = await self._cycles.get_cycle(cycle_id)
            last = max(runs, key=lambda r: r.run_number)
            document = await built_change_request(self._vault, self._cycles, cycle, last)
            if document is not None and (goals := load_stored_change_request(document).moves_goals):
                named[cycle_id] = goals
        return named

    async def _assessments(self, campaign: Campaign) -> dict | None:
        """SIP-0115 §5.7 (#2954): how the operator's assessments leave each expected result, for
        the digest. A failure to read them is in the package with the reason, never a package
        that isn't written; a campaign reading requirements has none."""
        if campaign.objective.goals is None:
            return None
        if self._goal_sets is None:
            return {"unreadable": "this runtime reads no goal-set store"}
        # deferred (pair): squadops.projects.goal_set_assessments imports squadops.campaigns at load
        from squadops.projects.goal_set_assessments import campaign_assessments, standings_document

        try:
            read = await campaign_assessments(
                campaign, goal_sets=self._goal_sets, campaigns=self._campaigns
            )
        except Exception as e:  # noqa: BLE001 — the package says what it could not read
            return {"unreadable": f"{type(e).__name__}: {e}"}
        return standings_document(read)

    async def _interventions(self, campaign_id: str, log: list) -> dict | None:
        """SIP-0113 §4.3 (#2418): the package's intervention section, as ``_outcomes`` is read."""
        if self._intervention_section is None:
            return None
        try:
            return await self._intervention_section(campaign_id, log)
        except Exception as e:  # noqa: BLE001 — the package says what it could not read
            logger.exception(
                "campaign_interventions_unreadable", extra={"campaign_id": campaign_id}
            )
            return {"unreadable": f"{type(e).__name__}: {e}"}

    async def _store_evidence(
        self,
        campaign: Campaign,
        identity: str,
        part: str,
        filename: str,
        content: bytes,
        media_type: str,
        extra: dict,
    ):
        return await self._vault.store(
            ArtifactRef(
                artifact_id=f"art_{uuid.uuid4().hex[:12]}",
                project_id=campaign.project_id,
                artifact_type=EVIDENCE_ARTIFACT_TYPE,
                filename=filename,
                content_hash=hashlib.sha256(content).hexdigest(),
                size_bytes=len(content),
                media_type=media_type,
                created_at=self._clock(),
                metadata={
                    "campaign_id": campaign.campaign_id,
                    "identity": identity,
                    "part": part,
                    **extra,
                },
            ),
            content,
        )

    async def _increment_evaluation(self, run: Run) -> dict | None:
        """The increment's evaluation (§8), as its implementation run wrote it, or ``None``."""
        return await self._run_document(run, INCREMENT_EVALUATION_ARTIFACT_TYPE)

    async def _criterion_head_check(self, run: Run) -> dict | None:
        """The criterion head check's record (§24cz, #2890), as the run wrote it, or ``None``."""
        return await self._run_document(run, CRITERION_HEAD_CHECK_ARTIFACT_TYPE)

    async def _run_document(self, run: Run, artifact_type: str) -> dict | None:
        """The latest JSON document of ``artifact_type`` the run stored, or ``None``."""
        refs = await self._vault.list_artifacts(run_id=run.run_id)
        written = sorted(
            (r for r in refs if r.artifact_type == artifact_type), key=lambda r: str(r.created_at)
        )
        if not written:
            return None
        _ref, content = await self._vault.retrieve(written[-1].artifact_id)
        try:
            document = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            logger.error(f"{artifact_type}_unreadable", extra={"run_id": run.run_id})
            return None
        return document if isinstance(document, dict) else None

    async def _store_accepted_tree(self, cycle: Cycle, run: Run, tree: dict[str, str]) -> str:
        """Record the promoted tree, ``path -> artifact id`` (#1887), once: a replayed promotion
        finds the same record and reuses it. The next increment seeds from it, and its
        evaluation's baseline is read from it."""
        content = json.dumps(dict(sorted(tree.items())), indent=2).encode("utf-8")
        digest = hashlib.sha256(content).hexdigest()
        for r in await self._vault.list_artifacts(cycle_id=cycle.cycle_id, run_id=run.run_id):
            if r.artifact_type == ACCEPTED_TREE_ARTIFACT_TYPE and r.content_hash == digest:
                return r.artifact_id
        ref = ArtifactRef(
            artifact_id=f"art_{uuid.uuid4().hex[:12]}",
            project_id=cycle.project_id,
            artifact_type=ACCEPTED_TREE_ARTIFACT_TYPE,
            filename=ACCEPTED_TREE_FILENAME,
            content_hash=digest,
            size_bytes=len(content),
            media_type="application/json",
            created_at=self._clock(),
            cycle_id=cycle.cycle_id,
            run_id=run.run_id,
        )
        await self._vault.store(ref, content)
        return ref.artifact_id

    async def _freeze_bundles(self, cycle: Cycle, run: Run, evaluation: dict | None) -> list[dict]:
        """Store each new criterion's verifier bundle (§8.1), once: a replayed promotion finds
        the bundle already stored under its address and reuses it."""
        if not evaluation:
            return []
        stated = await self._criteria_stated(cycle, run)
        stored = {
            r.metadata.get("bundle_address"): r.artifact_id
            for r in await self._vault.list_artifacts(cycle_id=cycle.cycle_id, run_id=run.run_id)
            if r.artifact_type == VERIFIER_BUNDLE_ARTIFACT_TYPE
        }
        frozen = []
        for criterion_id, bundle in sorted((evaluation.get("new_bundles") or {}).items()):
            address = str(bundle["address"])
            artifact_id = stored.get(address) or await self._store_bundle(
                cycle, run, criterion_id, bundle
            )
            frozen.append(
                {
                    "criterion_id": criterion_id,
                    "test_path": str(bundle.get("test_path") or ""),
                    "bundle_ref": artifact_id,
                    "bundle_address": address,
                    **stated.get(criterion_id, {}),
                }
            )
        return frozen

    async def _already_met_stated(self, cycle: Cycle) -> list[dict]:
        """#2315: the criteria the abandoned increment's evaluation found the accepted application
        already meets, each with what it asserts, so the next proposal is told the application does
        this already. Read from its last run's stored evaluation and approved change request: a
        function of stored data (#1943), so a read that fails raises and the re-hearing retries.

        #2890 (§24cz): or the criteria the head check found the head already meets, read from its
        record on the same run, for a cycle that ended before its evaluation (row 19)."""
        runs = await self._cycles.list_runs(cycle.cycle_id)
        if not runs:
            return []
        last = max(runs, key=lambda r: r.run_number)
        ids = already_met(await self._increment_evaluation(last)) or already_met_on_head(
            await self._criterion_head_check(last)
        )
        if not ids:
            return []
        stated = await self._criteria_stated(cycle, last)
        return [{"criterion_id": c, **_asserted(stated.get(c, {}))} for c in ids]

    async def _criteria_stated(self, cycle: Cycle, run: Run) -> dict[str, dict]:
        """What each of the increment's criteria asserts (#1938): its statement, its surface and
        what it observes, from the approved change request, frozen beside its bundle. Every later
        proposal is then told what the application already does, not only the ids it may not reuse
        (a proposal told "do not break T3" re-proposed T3's feature), and a sentence of its item a
        frozen criterion quotes counts as read (SIP-0116 §17ag). Found through the increment's
        seed, as every later workload finds it: the cycle row carries no plan refs, which ride
        each run's forwarding. A repair or a retry, which reuses the seed and runs no proposal,
        finds it in its own launch's plan refs.

        **A function of stored data alone (#1943).** The binding it feeds is part of the PROMOTE
        transition's replay identity, so a replay after a restart must compute the same binding.
        No seed or no stored request is ``{}`` on every attempt. A read that fails raises, failing
        this promotion attempt as any other vault or registry read in ``_promote`` does, and the
        re-hearing retries it. It never degrades to ids only: a degraded first attempt and a
        complete replay were one key with two bindings, refused, and the campaign never decided."""

        document = await built_change_request(self._vault, self._cycles, cycle, run)
        if document is None:
            return {}
        request = load_stored_change_request(document)
        return {
            c.id: {"statement": c.statement, "surface": c.surface, "observable": c.observable}
            for c in request.criteria
        }

    async def _store_bundle(self, cycle: Cycle, run: Run, criterion_id: str, bundle: dict) -> str:
        content = json.dumps(
            {"criterion_id": criterion_id, **bundle}, indent=2, sort_keys=True
        ).encode("utf-8")
        ref = ArtifactRef(
            artifact_id=f"art_{uuid.uuid4().hex[:12]}",
            project_id=cycle.project_id,
            artifact_type=VERIFIER_BUNDLE_ARTIFACT_TYPE,
            filename=f"verifier_bundle_{criterion_id}.json",
            content_hash=hashlib.sha256(content).hexdigest(),
            size_bytes=len(content),
            media_type="application/json",
            created_at=self._clock(),
            cycle_id=cycle.cycle_id,
            run_id=run.run_id,
            metadata={"criterion_id": criterion_id, "bundle_address": str(bundle["address"])},
        )
        await self._vault.store(ref, content)
        return ref.artifact_id

    async def _launch_for(
        self,
        campaign: Campaign,
        action: PendingAction,
        cycle: Cycle | None,
        latest: CycleAssessment | None = None,
        *,
        pending: tuple[str, str] | None = None,
    ) -> LaunchRequest | str:
        """The cycle a launch action writes (§10, §10a), or why it cannot be launched.
        ``pending`` is the row being prepared, ``(cycle_id, action)``, which a goal-set Campaign's
        proposal reads its eligibility against (§24cy item 7)."""
        if action is PendingAction.PROPOSE:
            return await self._propose_launch(campaign, pending=pending)
        if action is PendingAction.ABANDON_AND_PROPOSE:
            # Rows 13 and 16 (#1692): the fresh proposal is shown why the increment it replaces
            # failed, and (#2315) which of its criteria the accepted application already meets.
            abandoned = await self._prior_cycle_brief(cycle, latest) if cycle else None
            if cycle is not None:
                met = await self._already_met_stated(cycle)
                if met:
                    abandoned = {**(abandoned or {"cycle_id": cycle.cycle_id}), "already_met": met}
            return await self._propose_launch(
                campaign,
                abandoned,
                abandoned_cycle_id=cycle.cycle_id if cycle else None,
                pending=pending,
            )
        kind = {PendingAction.RETRY: CycleKind.RETRY, PendingAction.REPAIR: CycleKind.REPAIR}.get(
            action
        )
        if kind is None:
            return f"{action} launches no cycle"
        if cycle is None:
            return f"no decided cycle to {action}"
        return await self._bound_launch(campaign, cycle, kind, latest)

    async def proposal_after_rebase(
        self,
        campaign: Campaign,
        continued_cycle_id: str | None,
        superseding: str | None = None,
    ) -> LaunchRequest | str:
        """§24cd point 2: row 6's fresh proposal, on the head a rebase left ``campaign`` at, when
        the rebase superseded a repair or retry of ``continued_cycle_id``'s increment. The
        proposal is shown that increment's brief as row 13's is, marked ``upstream_moved``: the
        squad's work didn't fail, the tree under it moved. Or why it can't be launched.

        ``superseding`` is the launch the rebase supersedes, whose row isn't written yet: a
        goal-set Campaign reads its item as ``upstream_moved`` leaves it, pending (§24cy item 7)."""
        abandoned: dict[str, Any] | None = None
        if continued_cycle_id is not None:
            cycle = await self._cycles.get_cycle(continued_cycle_id)
            abandoned = {
                **(await self._prior_cycle_brief(cycle, None) or {"cycle_id": continued_cycle_id}),
                "abandoned_as": "upstream_moved",
            }
        return await self._propose_launch(
            campaign, abandoned, abandoned_cycle_id=continued_cycle_id, superseding=superseding
        )

    async def _bound_launch(
        self,
        campaign: Campaign,
        cycle: Cycle,
        kind: CycleKind,
        latest: CycleAssessment | None = None,
    ) -> LaunchRequest | str:
        """§10a: a retry or a repair reuses exactly the increment's bound change request, ruling,
        baseline and footprint. A retry starts a fresh candidate on the accepted tree; a repair
        continues the failed cycle's candidate under its approved plan. The binding is re-checked:
        the baseline must still be the accepted tree, and the ruling that approved this version
        must be on record. A mismatch launches nothing — any change of scope, baseline or content
        needs a new proposal and ruling."""
        block = cycle.resolved_config().get("campaign_proposal")
        if not isinstance(block, dict) or not block.get("proposal_id"):
            return f"cycle {cycle.cycle_id} carries no bound change request to {kind}"
        accepted = campaign.accepted.identity if campaign.accepted else None
        if block.get("baseline_tree") != accepted:
            return (
                f"the bound ruling no longer matches: {cycle.cycle_id}'s baseline "
                f"{str(block.get('baseline_tree'))[:12]} is not the accepted tree"
            )
        log = await self._campaigns.control_log(campaign.campaign_id)
        version = _approved_version(log, block)
        if version is None:
            return f"no approving ruling is on record for {block['proposal_id']}"
        # #2824: the repair or retry reuses the version that was approved, not the launch's first.
        block = {**block, "version": version}
        seeds = await self._bound_seeds(cycle)
        if seeds is None:
            return f"cycle {cycle.cycle_id}'s approved seed cannot be found"
        plan_refs, contract_ref = seeds
        # #2578: the increment's own keys, and this launch's lineage below, nothing else of the
        # failed cycle's block (``CONTINUED_KEYS``).
        block = {k: block[k] for k in CONTINUED_KEYS if k in block}
        # SIP-0110 §3.7 (#2178): the cycle it continues, which carries into it each task
        # instruction given to carry. Named here, whichever row decided the launch: a decision's
        # names it, and the owner's word's (a ``resume``) doesn't.
        block = {**block, "continues": cycle.cycle_id}
        if kind is CycleKind.REPAIR:
            plan = await self._approved_plan(cycle)
            if plan is None:
                return f"cycle {cycle.cycle_id} has no approved implementation plan to repair under"
            # The failed cycle's candidate is the repair's starting tree (``starting_tree_refs``).
            block = {**block, "repair_of": cycle.cycle_id}
            plan_refs = [*plan_refs, *([plan] if plan not in plan_refs else [])]
        # A retry starts a fresh candidate on the accepted tree, so it carries no ``repair_of``
        # (#2558), and its plan is left out (``_bound_seeds``).
        # #1692: the failed cycle's record, from its typed assessment and its runs' stored
        # verification summaries, for its successor: of ``cycle``, or none when its records can't
        # be read (§24u), never the older one the failed cycle carried (#2576).
        brief = await self._prior_cycle_brief(cycle, latest)
        if brief is not None:
            block = {**block, "prior_cycle": brief}
        try:
            return bound_launch(campaign, kind, block, plan_refs, contract_ref)
        except (FileNotFoundError, ValueError) as e:
            return f"the policy's proposal profile cannot launch a {kind}: {e}"

    async def _qa_proposed_behaviours(self, cycle_ids: list[str]) -> list[dict[str, str]]:
        """#1884: the entries the qa authors of ``cycle_ids`` stored through the proposal outlet,
        oldest first, deduplicated, at most ten.

        **A function of stored data alone (#1943's rule).** The launch it feeds is decided once
        and replayed after a restart, so a vault read that fails raises, failing this attempt as
        any other read in a launch does, and the re-hearing retries it. It never launches
        without them."""

        contents: list[str] = []
        for cycle_id in cycle_ids:
            refs = [
                r
                for r in await self._vault.list_artifacts(cycle_id=cycle_id)
                if r.artifact_type == QA_PROPOSED_BEHAVIOURS_ARTIFACT_TYPE
            ]
            for ref in sorted(refs, key=lambda r: (r.created_at, r.artifact_id)):
                _ref, content = await self._vault.retrieve(ref.artifact_id)
                contents.append(content.decode("utf-8"))
        return merged_entries(contents)

    async def _prior_cycle_brief(
        self, cycle: Cycle, latest: CycleAssessment | None
    ) -> dict[str, Any] | None:
        """#1692: the failed cycle's brief, from its assessment (read here when the caller has
        none — an owner's resume) and its runs' verification summaries. It is an aid to the next
        cycle, so a record that cannot be read or derived from leaves it out, with a warning; it
        never blocks the launch.

        #2318: an increment's brief also carries its evaluation's findings. The decision that
        launched the successor read that evaluation (``increment_verdict``), and it can reject a
        build whose own checks all passed; without it, the brief said the cycle passed."""
        try:
            if latest is None:
                latest = await self._assess(cycle.cycle_id)
            summaries = await self._cycles.list_run_verification_summaries(cycle.cycle_id)
            runs = await self._cycles.list_runs(cycle.cycle_id)
            loops = [
                loop
                for run in runs
                if (loop := await self._cycles.get_run_loop_summary(run.run_id)) is not None
            ]
            brief = prior_cycle_brief(
                latest, [f for s in summaries for f in s.failed_detail], loops
            )
            if cycle.kind and CycleKind(cycle.kind) in _INCREMENT_KINDS and runs:
                last = max(runs, key=lambda r: r.run_number)
                findings = evaluation_findings(
                    await self._increment_evaluation(last),
                    await self._evaluation_stated(cycle, last),
                )
                if findings:
                    brief["evaluation"] = findings
            plays = await self._blocked_plays(cycle)
            if plays:
                brief["blocked_plays"] = plays
            return brief
        except Exception:  # noqa: BLE001 — an unreadable record is absent, never a blocked launch
            logger.warning(
                "cycle %s: no prior-cycle brief: its records are unreadable", cycle.cycle_id
            )
            return None

    async def _blocked_plays(self, cycle: Cycle) -> list[dict[str, Any]]:
        """#3272: the cycle's plays that stopped at setup, from its stored readings and the
        attributions kept beside them (``blocked_plays``). A cycle that played nothing holds
        neither, and reads as none. A document that can't be read is left out with a warning:
        the brief is an aid, and its other parts still go."""

        async def documents(artifact_type: str, filename: str | None, what: str) -> list[dict]:
            refs = await self._vault.list_artifacts(
                cycle_id=cycle.cycle_id, artifact_type=artifact_type
            )
            read = []
            for ref in sorted(refs, key=lambda r: (r.created_at, r.artifact_id)):
                if ref.artifact_type != artifact_type:
                    continue
                if filename is not None and ref.filename != filename:
                    continue
                try:
                    _ref, content = await self._vault.retrieve(ref.artifact_id)
                    document = json.loads(content)
                except Exception:  # noqa: BLE001 — named and left out, never a blocked launch
                    logger.warning(
                        "cycle %s: %s %s is unreadable, and its brief leaves it out",
                        cycle.cycle_id,
                        what,
                        ref.artifact_id,
                    )
                    continue
                if isinstance(document, dict):
                    read.append(document)
            return read

        readings = await documents(ASSERTION_RECORDS_ARTIFACT_TYPE, None, "the play reading")
        if not readings:
            return []
        attributions = await documents(
            OPERATION_EVIDENCE_ARTIFACT_TYPE, ATTRIBUTION_FILENAME, "the setup attribution"
        )
        return blocked_plays(readings, attributions)

    async def _evaluation_stated(self, cycle: Cycle, run: Run) -> dict[str, dict]:
        """What each criterion an increment's evaluation judged asserts (#2318): the frozen ones as
        their promotions froze them (carried on the cycle's bound proposal), and the new ones from
        its approved change request (``_criteria_stated``)."""
        block = cycle.resolved_config().get("campaign_proposal")
        frozen = block.get("frozen_criteria") if isinstance(block, dict) else None
        stated = {
            str(c["criterion_id"]): _asserted(c)
            for c in frozen or ()
            if isinstance(c, dict) and c.get("criterion_id")
        }
        new = await self._criteria_stated(cycle, run)
        return {**stated, **{c: _asserted(record) for c, record in new.items()}}

    async def _approved_plan(self, cycle: Cycle) -> str | None:
        """The implementation plan the failed cycle built under (§10a): its framing's approved
        plan, or — for a repair of a repair — the one that repair was launched with."""
        refs = await self._vault.list_artifacts(cycle_id=cycle.cycle_id)
        plans = sorted(
            (
                r
                for r in refs
                if r.artifact_type == "control_implementation_plan"
                and r.promotion_status == "promoted"
            ),
            key=lambda r: str(r.created_at),
        )
        if plans:
            return plans[-1].artifact_id
        forwarded = list((cycle.execution_overrides or {}).get("plan_artifact_refs") or ())
        for ref_id in reversed(forwarded):
            got = await retrieve_or_absent(self._vault, ref_id)
            if got is None:
                continue
            ref, _content = got
            if ref.artifact_type == "control_implementation_plan":
                return ref_id
        return None

    async def _bound_seeds(self, cycle: Cycle) -> tuple[list[str], str | None] | None:
        """The increment's approved seeds: from its approved proposal run (#1840), or — for a
        cycle that itself reused them — from that cycle's own launch."""
        runs = await self._cycles.list_runs(cycle.cycle_id)
        last = max(runs, key=lambda r: r.run_number) if runs else None
        if last is not None:
            seed = await increment_seed(self._vault, self._cycles, cycle, last)
            if seed is not None:
                return list(seed.plan_refs), seed.contract_ref
        # The seed types alone: a repaired cycle's launch also carried the plan it built under,
        # which a later retry frames afresh and must not inherit.
        overrides = cycle.execution_overrides or {}
        refs = []
        for ref_id in overrides.get("plan_artifact_refs") or ():
            try:
                ref, _content = await self._vault.retrieve(ref_id)
            except Exception:  # noqa: BLE001 — an unreadable seed is absent, never a crash
                logger.warning("bound seed %s unreadable", ref_id, exc_info=True)
                continue
            if ref.artifact_type in _SEED_TYPES:
                refs.append(ref_id)
        return (refs, overrides.get("contract_ref")) if refs else None

    async def _last_decided_cycle(self, campaign: Campaign) -> Cycle | None:
        """The cycle the campaign's latest decision was made for: the one a held action, or an
        escalation ruling's named action, continues. ``None`` when that decision was a calibration
        record's (§24cc): it decided no cycle, and only ``propose`` follows a record (row 5), which
        continues none. Its target is the record's id, never looked up as a cycle's."""
        log = await self._campaigns.control_log(campaign.campaign_id)
        decided = [e for e in log if e.operation is ControlOperation.DECIDE and e.target]
        if not decided or decided[-1].binding.get("calibration_record_id"):
            return None
        return await self._cycles.get_cycle(decided[-1].target)

    async def _propose_launch(
        self,
        campaign: Campaign,
        abandoned: dict[str, Any] | None = None,
        abandoned_cycle_id: str | None = None,
        *,
        pending: tuple[str, str] | None = None,
        superseding: str | None = None,
    ) -> LaunchRequest | str:
        """The increment cycle a ``propose`` writes, from the accepted tree's manifest — or why
        it cannot be launched. ``abandoned``: the brief of the increment it replaces (row 13),
        whose cycle ``abandoned_cycle_id`` is. ``pending`` and ``superseding`` are the row being
        prepared, which a goal-set Campaign's eligibility is read against (§24cy item 7)."""
        if campaign.accepted is None:
            return "the campaign has no accepted tree to propose against"
        if campaign.objective.goals is not None:
            # SIP-0115 §5.3: a goal-set Campaign proposes only while an item is pending. With
            # none (each accepted or abandoned, and no ``backlog_done`` to stop it), the campaign
            # escalates rather than launch a proposal the one-item rail can only refuse.
            nothing = await self._nothing_pending(
                campaign, pending=pending, superseding=superseding
            )
            if nothing is not None:
                return nothing
        accepted_cycle = campaign.accepted.cycle_id
        if campaign.accepted.commit is not None:
            return await self._propose_on_branch(campaign, abandoned, abandoned_cycle_id)
        if accepted_cycle is None:
            return "the accepted tree names no cycle, and no commit on a campaign branch"
        baseline = await self._accepted_manifest(accepted_cycle)
        if baseline is None:
            return (
                f"the accepted cycle {accepted_cycle} ran against no interface "
                f"manifest it stored or was seeded with"
            )
        # §24ad (#1885): a question the accepted cycle's gate answered is not asked again.
        answered = await self._question_answer(accepted_cycle)
        if answered is not None:
            answer, where = answered
            baseline = resolve_answered_questions(
                baseline,
                answer=str(answer.notes).strip(),
                answered_by=answer.decided_by,
                answered_at=answer.decided_at.isoformat(),
                where=where,
            )
        # #2279, #2290: a diagnostic's declared seed fault makes the baseline ask, here, before
        # the carry below, so a late answer on record reaches the question as it reaches a real
        # one. Every other campaign's baseline is unchanged.
        try:
            declared = load_profile(campaign.policy.proposal_profile).defaults
        except FileNotFoundError as e:
            return f"the policy's proposal profile cannot be loaded: {e}"
        baseline = fault_seed(baseline, declared)
        # §24bm: in a tier campaign, a late answer on record for one of the baseline's open
        # questions (the same decision id and the same question) is carried into the manifest the
        # proposal frames from, as §24ad's answer is, so the plan the gate reads carries it.
        if campaign.policy.plan_gate is PlanGate.TIER and open_decisions(baseline):
            on_record = recorded_answers(
                [
                    (await self._campaigns.control_log(c.campaign_id), c.state)
                    for c in await self._campaigns.list_campaigns(campaign.project_id)
                ]
            )
            baseline = resolve_late_answers(baseline, on_record)
        log = await self._campaigns.control_log(campaign.campaign_id)
        frozen = frozen_criteria(log)
        # #1884: what the qa authors proposed instead of testing, in the accepted increment and
        # the one this proposal replaces.
        proposed = await self._qa_proposed_behaviours(
            [accepted_cycle, *([abandoned_cycle_id] if abandoned_cycle_id else [])]
        )
        # #2593: each proposal the campaign never approved, with the ruling's reason. As with
        # every input above, a read that fails raises and the re-hearing retries the launch: a
        # proposal is never launched without them.
        unapproved = [
            unapproved_proposal(
                entry,
                await self._ruled_change_request(entry.target),
                current_tree=campaign.accepted.identity,
            )
            for entry in unapproved_rulings(log)
        ]
        try:
            return increment_launch(campaign, baseline, frozen, abandoned, proposed, unapproved)
        except FileNotFoundError as e:
            return f"the policy's proposal profile cannot be loaded: {e}"

    async def _propose_on_branch(
        self,
        campaign: Campaign,
        abandoned: dict[str, Any] | None,
        abandoned_cycle_id: str | None,
    ) -> LaunchRequest | str:
        """§24bv point 5: a repository-backed Campaign's increment, proposed on its campaign
        branch: after its calibration record (§24cc) or an increment promoted onto the branch
        (§24ce). Its accepted tree has no interface manifest, so none of a sample application's
        manifest inputs is read: no answered question (§24ad), no seed fault, no late answer
        carried (§24bm). What its proposal reads of the product (the head's tree view, its derived
        profile and gaps, the previous verification, the requirements source) is composed at its
        run, at the head its cycle pins (``execution.product_proposal``). Rows 6, 7, 13 and 16's
        inputs are the sample application's: the frozen criteria, the abandoned increment's
        brief, what qa proposed, and each proposal never approved (§24w, §24br, §24bu). Beside
        them, the pages its accepted increments added (§24dq), which no manifest names."""
        accepted = campaign.accepted
        assert accepted is not None  # ``_propose_launch`` reads it first
        log = await self._campaigns.control_log(campaign.campaign_id)
        frozen = frozen_criteria(log)
        try:
            # §24dr item 5: read before the proposal runs, so an unreadable record escalates the
            # Campaign naming its row; the proposal's handler reading it again is the backstop.
            pages = accepted_pages(log)
        except AcceptedPagesUnreadable as e:
            return str(e)
        built = [c for c in (accepted.cycle_id, abandoned_cycle_id) if c is not None]
        proposed = await self._qa_proposed_behaviours(built)
        unapproved = [
            unapproved_proposal(
                entry,
                await self._ruled_change_request(entry.target),
                current_tree=accepted.identity,
            )
            for entry in unapproved_rulings(log)
        ]
        try:
            return increment_launch(
                campaign, None, frozen, abandoned, proposed, unapproved, accepted_pages=pages
            )
        except FileNotFoundError as e:
            return f"the policy's proposal profile cannot be loaded: {e}"

    async def _ruled_change_request(self, run_id: str | None) -> ChangeRequest | None:
        """The change request a ruled proposal run stored (#2593), from the run's own artifacts:
        the document the ruling bound to. ``None`` when the run stored none."""
        if not run_id:
            return None
        document = await proposal_change_request(self._vault, await self._cycles.get_run(run_id))
        return load_stored_change_request(document) if document is not None else None

    async def _accepted_manifest(self, cycle_id: str) -> str | None:
        """The interface manifest the accepted cycle ran against (#1902): one it stored (a
        calibration's authored manifest, an increment's approved seed), else the seed its launch
        carried. A repair reuses its increment's approved seeds and stores none of its own, so
        reading only the cycle's own artifacts escalated every campaign whose repair was
        accepted."""
        refs = await self._vault.list_artifacts(cycle_id=cycle_id)
        manifests = sorted(
            (r for r in refs if is_interface_manifest(r)), key=lambda r: str(r.created_at)
        )
        if manifests:
            _ref, content = await self._vault.retrieve(manifests[-1].artifact_id)
            return content.decode("utf-8")
        cycle = await self._cycles.get_cycle(cycle_id)
        return await load_seeded_manifest_content(
            self._vault, (cycle.execution_overrides or {}).get("plan_artifact_refs")
        )

    async def _question_answer(self, cycle_id: str) -> tuple[GateDecision, str] | None:
        """The answer a person gave at the framing gate of the cycle that framed the accepted
        manifest: its latest approval that a principal made, with notes. A machine pass-through
        answered nothing, and an approval with no notes stated no answer, so neither resolves a
        question (§24ad). A repair runs no framing: its manifest was framed by the cycle it
        repaired, so the answer is read there, and named with the cycle it came from (#1902)."""
        for _hop in range(_REPAIR_CHAIN_LIMIT):
            answers = [
                decision
                for run in sorted(
                    await self._cycles.list_runs(cycle_id), key=lambda r: r.run_number
                )
                if run.workload_type == WorkloadType.FRAMING
                for decision in run.gate_decisions
                if decision.decision == GateDecisionValue.APPROVED
                and not is_machine_decision(decision.decided_by)
                and (decision.notes or "").strip()
            ]
            if answers:
                return answers[-1], cycle_id
            block = (
                (await self._cycles.get_cycle(cycle_id)).resolved_config().get("campaign_proposal")
            )
            repaired = block.get("repair_of") if isinstance(block, Mapping) else None
            if not repaired:
                return None
            cycle_id = str(repaired)
        return None

    async def _evaluating(self, campaign: Campaign, cycle: Cycle) -> Campaign:
        result = await self._campaigns.transition(
            campaign.campaign_id,
            CampaignTransition(
                operation=ControlOperation.DECIDE,
                actor="squadops",
                actor_role=COMPLETION_ROLE,
                reason=f"cycle {cycle.cycle_id} ended: evaluating",
                idempotency_key=f"evaluate:{cycle.cycle_id}",
                next_state=CampaignState.EVALUATING,
                # #2789: refused over an owner's move during the promotion's branch follow.
                expected_state=campaign.state,
                target=cycle.cycle_id,
                binding={"cycle_id": cycle.cycle_id},
            ),
        )
        return result.campaign

    async def _objective_met(self, campaign: Campaign) -> tuple[bool, int | None]:
        """§10 row 3's reading (§24ah): the increments accepted so far, this one counted, have
        reached the objective's target. Read from the PROMOTE rows of the campaign's increment,
        repair and retry cycles, after this cycle's own promotion has committed; the
        calibration's promotion is the baseline, not an increment. A campaign stored with no
        target has no reader, and is never met by it.

        **Or its backlog is done** (SIP-0115 §5.5a, §5.6; SIP-0109 §24cy), for a Campaign that
        declares ``stop_when: backlog_done``: every item of the goal set's revision, read now (the
        latest for ``current``), is accepted in this Campaign. It is read here, at the decision,
        never mid-increment, so an item the owner added during the increment keeps the Campaign
        going. Returns the reading and the revision it read (``None`` when none was read), which
        the decision's row records."""
        intents = await self._campaigns.launch_intents(campaign.campaign_id)
        log = await self._campaigns.control_log(campaign.campaign_id)
        target = campaign.objective.target_accepted_increments
        met = target is not None and accepted_increments(log, intents) >= target
        if campaign.objective.stop_when != StopWhen.BACKLOG_DONE:
            return met, None
        if self._goal_sets is None:
            raise RuntimeError(
                f"campaign {campaign.campaign_id} stops when its backlog is done, and this runtime "
                "reads no goal-set store"
            )
        view, _revisions = await campaign_backlog(
            campaign, goal_sets=self._goal_sets, campaigns=self._campaigns
        )
        return met or view.done, view.revision

    async def _nothing_pending(
        self,
        campaign: Campaign,
        *,
        pending: tuple[str, str] | None = None,
        superseding: str | None = None,
    ) -> str | None:
        """Why a goal-set Campaign has nothing to propose (SIP-0115 §5.3), or ``None``. The backlog
        is read with the row being prepared applied (``pending``, ``superseding``), since that row
        commits only once the proposal is built (§24cy item 7)."""
        if self._goal_sets is None:
            return (
                f"campaign {campaign.campaign_id} works from a goal set, and this runtime reads no "
                "goal-set store"
            )
        try:
            view, _revisions = await campaign_backlog(
                campaign,
                goal_sets=self._goal_sets,
                campaigns=self._campaigns,
                pending_word=pending,
                superseding=superseding,
            )
        except (GoalSetNotFoundError, ValueError) as e:
            return f"the campaign's goal set can't be read: {e}"
        if view.next_item is not None:
            return None
        return (
            f"goal-set revision {view.revision} has no pending backlog item: each is accepted or "
            "abandoned. The owner revises the goal set (an abandoned item is re-queued by an "
            "edit to it) or stops the campaign"
        )

    async def _launched_cycles(self, campaign: Campaign) -> list[CycleRecord]:
        intents = await self._campaigns.launch_intents(campaign.campaign_id)
        return [
            CycleRecord(used.kind, used.total.prompt_tokens + used.total.completion_tokens)
            for used in await campaign_model_use(intents, self._cycles)
        ]
