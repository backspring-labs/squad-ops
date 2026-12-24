"""The increment gate (SIP-0109 §9.2; #1801): the proposal submitted to it, and the ruling on it.

The gate follows a campaign increment cycle's ``proposal`` workload. When it opens, the proposal
the run produced is **submitted**: a control-log row that pins it as the campaign's proposal and
moves the campaign to ``awaiting_ruling``. The supervisor's ruling is recorded through the
existing gate decision path (``squadops runs gate``) as a ``rule`` row first, checked in that
row's transaction against the submitted proposal and the accepted tree, so an old approval
cannot authorize changed scope; the gate decision on the run follows the row.

The gate is never passed through by the absence of design questions (#807): an increment cycle
carries its baseline's manifest, which asks nothing, and only the ruling moves this gate.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import yaml

from squadops.campaigns.models import (
    RULING_MOVES,
    Campaign,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperation,
    ControlOutcome,
    IncrementRuling,
    ProposalBinding,
    ProposalClassification,
    SubmittedProposal,
)
from squadops.cycles.models import GateDecision, GateDecisionValue, RunStatus, WorkloadType

#: The gate's name, as a campaign increment profile declares it after the proposal workload. A
#: progression gate by SIP-0076's naming canon: the ruling decides whether framing begins (§24k).
INCREMENT_RULING_GATE = "progress_increment_ruling"

#: Where a ruling's row names who decided, as the gate's decision does (§24ft).
DECIDED_BY = "decided_by"

#: The provenance of the candidate manifest an approved increment seeds for its framing (§7.3).
INCREMENT_SEED_PRODUCER = "campaign.increment_seed"

#: The rulings that return a proposal: request revision, and reject (§9.2).
RETURNING_DECISIONS = frozenset(
    {GateDecisionValue.RETURNED_FOR_REVISION, GateDecisionValue.REJECTED}
)

#: §24bi (the 2.2 plan's D2): a return whose defect none of §9.4's classes fits says so, and why.
UNCLASSIFIED = "unclassified"

#: SIP-0115 §5.5a (§24cy): a return the framework makes at the ruling, because the goal set was
#: revised after the proposal was created and its item is no longer the next one, or a result it
#: serves changed. It names nothing wrong with the proposal, so it carries no §9.4 class, and it
#: counts toward neither ``max_rejected_proposals_in_row`` nor the proposal's revision budget.
GOALS_REVISED = "goals_revised"

#: The ruling row's key that marks such a return.
RETURNED_AS = "returned_as"

#: The role on the rows the executor writes for the campaign.
EXECUTOR_ROLE = "executor"

#: The role on the rows the campaign sweep writes (§24ae).
SWEEP_ROLE = "sweep"


def increment_sequence_refusal(defaults: Mapping[str, Any]) -> str | None:
    """Why a request profile's ``defaults`` cannot run a campaign's increment cycles, or None
    (§7.3, #1705 step b).

    The sequence opens with the proposal workload, gated by the ruling, and a workload follows:
    the sequence ends on its last workload before that workload's gate (§24f), so a ruling gate
    there would never be reached. The gate is declared, since a decision on an undeclared gate is
    refused, and with no ``after_task_types``: a task boundary pauses the run mid-flight, waiting
    on a ruling for a proposal the campaign was never handed (§24k)."""
    sequence = defaults.get("workload_sequence") or []
    opening = sequence[0] if sequence and isinstance(sequence[0], Mapping) else {}
    if (opening.get("type"), opening.get("gate")) != (WorkloadType.PROPOSAL, INCREMENT_RULING_GATE):
        return (
            f"its workload_sequence must open with the {WorkloadType.PROPOSAL} workload, gated by "
            f"{INCREMENT_RULING_GATE}"
        )
    if len(sequence) < 2:
        return (
            f"a workload must follow {INCREMENT_RULING_GATE}: the sequence ends before its last "
            "workload's gate"
        )
    gates = (defaults.get("task_flow_policy") or {}).get("gates") or []
    declared = [g for g in gates if g.get("name") == INCREMENT_RULING_GATE]
    if not declared:
        return f"its task_flow_policy must declare the {INCREMENT_RULING_GATE} gate"
    if declared[0].get("after_task_types"):
        return (
            f"{INCREMENT_RULING_GATE} takes no after_task_types: a task boundary pauses the "
            "proposal run before its proposal is submitted"
        )
    return None


def binding_from_change_request(document: str) -> ProposalBinding:
    """The binding of a stored change request (``change_request.yaml``, the proposal run's
    artifact). Its identity fields are the framework's, written by the proposal's rails."""
    data = yaml.safe_load(document)
    if not isinstance(data, dict):
        raise ValueError("the change request is not a mapping")
    return ProposalBinding(
        proposal_id=str(data.get("proposal_id") or ""),
        version=int(data.get("version") or 0),
        content_hash=str(data.get("content_hash") or ""),
        baseline_tree=str(data.get("baseline_tree") or ""),
    )


def gap_ids_from_change_request(document: str) -> tuple[str, ...]:
    """SIP-0109 §24ek (#3335): the ids of the coverage gaps a stored change request declares,
    each of which the approval accepts by name. Empty for a request that declares none."""
    data = yaml.safe_load(document)
    if not isinstance(data, dict):
        raise ValueError("the change request is not a mapping")
    return tuple(str(g["id"]) for g in data.get("gaps") or ())


def unaccepted_gaps(declared: Sequence[str], accepted: Sequence[str]) -> str | None:
    """Why an approval that accepts ``accepted`` of the ``declared`` gaps is refused, or
    ``None``: each declared gap is accepted by its id, and no other."""
    missing = [g for g in declared if g not in accepted]
    extra = [g for g in accepted if g not in declared]
    if not (missing or extra):
        return None
    parts = []
    if missing:
        parts.append(f"leaves {', '.join(missing)} unaccepted")
    if extra:
        parts.append(f"accepts {', '.join(extra)}, which the proposal doesn't declare")
    return (
        "an approval accepts each coverage gap the proposal declares by its id, and it "
        + " and ".join(parts)
    )


def backlog_binding_from_change_request(document: str) -> dict[str, Any]:
    """What a goal-set Campaign's submission row records of its proposal (SIP-0115 §5.5a, §24cy):
    the backlog item it serves and the goal-set revision it was created under, which the derived
    backlog reads back. Empty for a request that names neither, so every other row is as it was."""
    data = yaml.safe_load(document)
    if not isinstance(data, dict):
        raise ValueError("the change request is not a mapping")
    return {
        key: data[key]
        for key in ("backlog_item", "goals_revision")
        if data.get(key) not in (None, "")
    }


def submission(
    state: CampaignState,
    proposal: SubmittedProposal,
    backlog: Mapping[str, Any] | None = None,
    *,
    judged_through: int | None = None,
) -> CampaignTransition:
    """The row that pins ``proposal`` at the gate. It moves an ``at_proposal`` campaign to
    ``awaiting_ruling``; a campaign holding (paused, escalated, launch-blocked) records the
    proposal in place, and its resume returns it to the gate. Keyed by the run, so the executor
    re-entering the gate after a restart replays the row. ``backlog`` is a goal-set Campaign's
    item and revision (``backlog_binding_from_change_request``), recorded with the proposal.
    ``judged_through`` is the last row read before ``state`` was: a pause or a resume that lands
    after it refuses the submission as stale, and it is made again from the state it left (§24fp)."""
    return CampaignTransition(
        operation=ControlOperation.SUBMIT,
        actor="squadops",
        actor_role=EXECUTOR_ROLE,
        reason=(
            f"proposal {proposal.binding.proposal_id} v{proposal.binding.version} "
            f"at the increment gate"
        ),
        idempotency_key=f"submit:{proposal.run_id}",
        next_state=(CampaignState.AWAITING_RULING if state is CampaignState.AT_PROPOSAL else state),
        target=proposal.run_id,
        binding={
            "proposal_id": proposal.binding.proposal_id,
            "version": proposal.binding.version,
            "content_hash": proposal.binding.content_hash,
            "baseline_tree": proposal.binding.baseline_tree,
            "cycle_id": proposal.cycle_id,
            **dict(backlog or {}),
        },
        submitted=proposal,
        judged_through=judged_through,
    )


def return_classification(
    decision: GateDecisionValue, classification: str | None, rationale: str | None
) -> dict[str, str]:
    """What a ruling records of what went wrong with the proposal (§24bi, the 2.2 plan's D2).

    A return (request revision, or reject) carries one of §9.4's classes, or ``unclassified`` with
    a rationale saying why none fits: a novel defect stays returnable without being forced into a
    wrong class. A return with neither is refused, and so is a class on an approval, which has
    nothing wrong to name. Raises ``ValueError`` with the refusal."""
    classes = ", ".join(c.value for c in ProposalClassification)
    rationale = (rationale or "").strip()
    if decision not in RETURNING_DECISIONS:
        if classification or rationale:
            raise ValueError(
                "a classification names what went wrong with a returned proposal; "
                f"a {decision.value} ruling carries none"
            )
        return {}
    if not classification:
        raise ValueError(
            f"a {decision.value} ruling carries its classification: one of {classes}, or "
            f"{UNCLASSIFIED} with a rationale saying why none fits (SIP-0109 §24bi)"
        )
    if classification == UNCLASSIFIED:
        if not rationale:
            raise ValueError(f"{UNCLASSIFIED} carries a rationale: why none of {classes} fits")
        return {"classification": UNCLASSIFIED, "classification_rationale": rationale}
    if classification not in {c.value for c in ProposalClassification}:
        raise ValueError(
            f"unknown classification {classification!r}: one of {classes}, or {UNCLASSIFIED}"
        )
    if rationale:
        raise ValueError(
            "a rationale goes with unclassified; a class's reason is the ruling's own notes"
        )
    return {"classification": classification}


def ruling_transition(
    decision: GateDecisionValue,
    binding: ProposalBinding,
    *,
    run_id: str,
    actor: str,
    actor_role: str,
    reason: str,
    idempotency_key: str,
    classification: str | None = None,
    classification_rationale: str | None = None,
    instruction_ids: tuple[str, ...] = (),
    goals_revised_from: GateDecisionValue | None = None,
    accepted_gaps: tuple[str, ...] = (),
    decided_by: str | None = None,
) -> CampaignTransition:
    """The ``rule`` row. A decision the gate does not take still becomes a row, refused as
    ``illegal_ruling`` and recorded; it moves nothing. A return's classification rides the row
    (§24bi); one missing or misplaced raises ``ValueError`` before any row is written.

    ``goals_revised_from`` is the decision the supervisor asked for when the framework returns the
    proposal as ``goals_revised`` instead (SIP-0115 §5.5a): the row is a return marked so, with
    no class, and names the decision it replaced.

    ``decided_by`` is who the gate's decision will name, so the decision can be recorded from the
    row when whoever wrote the row died first (§24ft)."""
    if goals_revised_from is not None:
        if decision is not GateDecisionValue.RETURNED_FOR_REVISION:
            raise ValueError(f"a {GOALS_REVISED} ruling is a return for revision")
        classified = {RETURNED_AS: GOALS_REVISED, "requested": goals_revised_from.value}
    else:
        classified = return_classification(decision, classification, classification_rationale)
    return CampaignTransition(
        operation=ControlOperation.RULE,
        actor=actor,
        actor_role=actor_role,
        reason=reason,
        idempotency_key=idempotency_key,
        next_state=RULING_MOVES.get(decision, CampaignState.AWAITING_RULING),
        target=run_id,
        binding={
            "decision": decision.value,
            "proposal_id": binding.proposal_id,
            "version": binding.version,
            "content_hash": binding.content_hash,
            "baseline_tree": binding.baseline_tree,
            **classified,
            # SIP-0110 §3.5 (#2178): the task instructions the approval gave, by record id. Only
            # when it gave any, so every other ruling's row is what it was.
            **({"task_instructions": list(instruction_ids)} if instruction_ids else {}),
            # §24ek (#3335): the coverage gaps the approval accepted, by id, only when any.
            **({"accepted_gaps": list(accepted_gaps)} if accepted_gaps else {}),
            **({DECIDED_BY: decided_by} if decided_by else {}),
        },
        ruling=IncrementRuling(decision, binding, run_id),
    )


def committed_ruling(
    log: Sequence[ControlLogEntry], run_id: str, key: str | None = None
) -> ControlLogEntry | None:
    """The applied ``rule`` row on ``run_id``'s gate, or ``None``: any one, or the one ``key``
    wrote. A ruling is two writes, this row and then the gate's decision, so a row with no decision
    is a ruling whose writer died between them (§24cy item 5, §24ft)."""
    return next(
        (
            e
            for e in reversed(log)
            if e.operation is ControlOperation.RULE
            and e.outcome is ControlOutcome.APPLIED
            and e.target == run_id
            and key in (None, e.idempotency_key)
        ),
        None,
    )


def ruled_decision(ruling: ControlLogEntry) -> GateDecision | None:
    """The gate decision ``ruling`` stands for: its decision, its reason, and who decided. ``None``
    for a row from before §24ft, which doesn't name them as a decision does."""
    if DECIDED_BY not in ruling.binding:
        return None
    return GateDecision(
        gate_name=INCREMENT_RULING_GATE,
        decision=ruling.binding["decision"],
        decided_by=ruling.binding[DECIDED_BY],
        decided_at=ruling.committed_at,
        notes=ruling.reason,
    )


def goals_revised_runs(log: Sequence[ControlLogEntry]) -> frozenset[str]:
    """The proposal runs the framework returned as ``goals_revised`` (SIP-0115 §5.5a): the runs
    of applied ruling rows so marked. Their returns spend none of a proposal's revision budget."""
    return frozenset(
        str(e.target)
        for e in log
        if e.operation is ControlOperation.RULE
        and e.outcome is ControlOutcome.APPLIED
        and e.binding.get(RETURNED_AS) == GOALS_REVISED
        and e.target
    )


def gate_opened_at(log: Sequence[ControlLogEntry]) -> datetime | None:
    """When the increment gate last opened: the latest applied row that moved the campaign into
    ``awaiting_ruling``. A submission opens it; so does a resume that returns a held proposal to
    the gate, which is when the supervisor could first rule on it."""
    opened = None
    for entry in log:
        if (
            entry.outcome is ControlOutcome.APPLIED
            and entry.next_state is CampaignState.AWAITING_RULING
            and entry.prior_state is not CampaignState.AWAITING_RULING
        ):
            opened = entry.committed_at
    return opened


def ruling_overdue_transitions(
    campaign: Campaign, log: Sequence[ControlLogEntry], now: datetime
) -> list[CampaignTransition]:
    """The ``ruling_overdue`` row the gate is owed at ``now`` (§9.2, §9.5; §24ae, §24al): one,
    once the supervisor's bound has passed since the gate opened, written once per proposal
    version. The bound is the supervisor's, whoever holds the seat.

    It keeps the campaign ``awaiting_ruling``, which is the bound's pause, and nothing rules on
    the gate: a ruling still resolves it, and the campaign never proceeds unapproved. Pure, so the
    sweep writes exactly what this decides.
    """
    proposal = campaign.proposal
    if campaign.state is not CampaignState.AWAITING_RULING or proposal is None:
        return []
    opened = gate_opened_at(log)
    if opened is None:
        return []
    written = {e.idempotency_key for e in log if e.outcome is ControlOutcome.APPLIED}
    bound = campaign.policy.ruling_bound_s
    binding = proposal.binding
    key = f"ruling_overdue:{proposal.run_id}:v{binding.version}"
    if (now - opened).total_seconds() < bound or key in written:
        return []
    return [
        CampaignTransition(
            operation=ControlOperation.RULING_OVERDUE,
            actor="squadops",
            actor_role=SWEEP_ROLE,
            reason=(
                f"the increment gate opened at {opened.isoformat()} and its ruling bound of "
                f"{bound}s has passed; the campaign stays awaiting_ruling and nothing proceeds "
                f"unapproved"
            ),
            idempotency_key=key,
            expected_state=CampaignState.AWAITING_RULING,
            next_state=CampaignState.AWAITING_RULING,
            target=proposal.run_id,
            binding={
                "proposal_id": binding.proposal_id,
                "version": binding.version,
                "opened_at": opened.isoformat(),
                "bound_s": bound,
            },
        )
    ]


# =============================================================================
# The plan gate's bound (#1708; §9.2's bound, applied to the gate after framing)
# =============================================================================


@dataclass(frozen=True)
class WaitingGate:
    """The inter-workload gate a campaign's cycle waits at, and since when."""

    cycle_id: str
    run_id: str
    gate_name: str
    opened_at: datetime


def waiting_gate(
    cycle_id: str, workload_sequence: Sequence[Mapping[str, Any]], runs
) -> WaitingGate | None:
    """The gate a cycle waits at, or None: its latest run completed, that run's workload names a
    gate after it, and the gate holds no decision. The latest run is read by its number, not by
    position, so a re-rolled framing (a second run of one workload) reads correctly."""
    live = [r for r in runs if r.status != RunStatus.CANCELLED]
    if not live:
        return None
    last = max(live, key=lambda r: r.run_number)
    if last.status != RunStatus.COMPLETED or last.finished_at is None:
        return None
    gate = next(
        (w.get("gate") for w in workload_sequence if w.get("type") == last.workload_type), None
    )
    if not gate or any(d.gate_name == gate for d in last.gate_decisions):
        return None
    return WaitingGate(cycle_id, last.run_id, str(gate), last.finished_at)


def plan_gate_overdue_transitions(
    campaign: Campaign,
    log: Sequence[ControlLogEntry],
    waiting: WaitingGate | None,
    now: datetime,
) -> list[CampaignTransition]:
    """The ``ruling_overdue`` row a cycle's plan gate is owed at ``now`` (#1708, §24al): one, once
    the supervisor's bound has passed since the gate opened, written once per run and gate.

    The same bound the increment gate has (§24ae), applied to the gate a framing stops at when its
    plan asks a design question. The row keeps the campaign in the state it is in, and nothing
    decides the gate: the supervisor's answer still resolves it, and nothing is approved by the
    bound. Pure, so the sweep writes exactly what this decides.
    """
    if waiting is None or waiting.gate_name == INCREMENT_RULING_GATE:
        return []
    if campaign.state not in _GATE_WAITING_STATES:
        return []
    written = {e.idempotency_key for e in log if e.outcome is ControlOutcome.APPLIED}
    bound = campaign.policy.ruling_bound_s
    key = f"gate_overdue:{waiting.run_id}:{waiting.gate_name}"
    if (now - waiting.opened_at).total_seconds() < bound or key in written:
        return []
    return [
        CampaignTransition(
            operation=ControlOperation.RULING_OVERDUE,
            actor="squadops",
            actor_role=SWEEP_ROLE,
            reason=(
                f"the {waiting.gate_name} gate on run {waiting.run_id} opened at "
                f"{waiting.opened_at.isoformat()} and its ruling bound of {bound}s has passed; it "
                f"waits on an answer and nothing proceeds without one"
            ),
            idempotency_key=key,
            expected_state=campaign.state,
            next_state=campaign.state,
            target=waiting.run_id,
            binding={
                "gate": waiting.gate_name,
                "cycle_id": waiting.cycle_id,
                "opened_at": waiting.opened_at.isoformat(),
                "bound_s": bound,
            },
        )
    ]


#: The states in which a campaign's cycle can wait at a gate after framing: the calibration, an
#: increment's build, and its repair or retry. The increment gate's own waiting state is
#: ``awaiting_ruling``, bounded by ``ruling_overdue_transitions``.
_GATE_WAITING_STATES = frozenset(
    {
        CampaignState.CALIBRATING,
        CampaignState.BUILDING,
        CampaignState.REPAIRING,
        CampaignState.RETRYING,
    }
)
