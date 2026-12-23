"""The plan-review tier's escalation queue (SIP-0109 §24bj, §24bk; #1708).

An escalation is opened when a tier campaign's plan gate is not approved by the tier, and it ends
exactly once: ``resolved`` (a person decided the gate before the bound), ``expired`` (the bound
passed with it pending, so its cycle is parked, or a person decided the gate only after the bound),
``superseded`` (its gate stopped waiting without a person's decision, as when a revision re-framed
the cycle), or ``cancelled`` (its campaign ended while it was pending).

**A person's decision ends it where the decision is recorded** (§24eh, #3174): the cycle's gate
route writes the ending from the decision stored on the run, and the sweep writes the same row for
a decision whose ending wasn't written (a restart between the two). The row carries who decided
and when, and the escalation's ``closed_at`` is that time.

The queue is the campaign's control log: an ``escalation_opened`` row keyed by the escalation's
identity, and one ``escalation_closed`` row whose every ending shares a key, so a second ending of
one escalation is refused as a conflicting key, recorded, and never applied. Both are records: the
campaign holds where it is. ``cancelled`` is read, not written: the campaign's own terminal row is
its record. Pure, so the gate and the sweep write exactly what this decides.

The queue holds two kinds (§24bw): a plan gate's, and a cycle held on its instruction bindings
(``binding_hold``, ``campaigns.binding_hold``). They share the rows, the bound and the listing. A
binding hold has no question, is never answered, and never parks its cycle.

**The unattended resume (§24da; the 2.6 plan's D6).** Every escalation a campaign records has a
class, read from the row that escalated it (``resumable_class``), or none. A campaign declares in
``policy.unattended_resume`` the classes the operator's supervisor principal may resume on its own;
``delegation_verdict`` is the one rule the resume route and the plan gate's answer path apply,
and ``delegation_binding`` is what each resume or refusal records.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from squadops.campaigns.continuation import CycleEnding, PendingAction
from squadops.campaigns.gate import EXECUTOR_ROLE, SWEEP_ROLE
from squadops.campaigns.models import (
    Campaign,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperation,
    ControlOutcome,
    CycleKind,
    LaunchIntent,
    LaunchIntentState,
    ResumableClass,
)
from squadops.campaigns.plan_review_tier import TierVerdict


class LogRow(Protocol):
    """What the projection reads of a control-log row: a ``ControlLogEntry``, or the package's
    plain record of one read back for the digest."""

    @property
    def operation(self) -> ControlOperation: ...
    @property
    def outcome(self) -> ControlOutcome: ...
    @property
    def binding(self) -> dict: ...
    @property
    def actor(self) -> str: ...
    @property
    def committed_at(self) -> datetime: ...


class EscalationKind(StrEnum):
    """What an escalation is about (§24bw): a plan gate the tier couldn't approve, or a cycle held
    because its instructions couldn't be bound. A row written before kinds existed is a plan
    gate's."""

    PLAN_REVIEW = "plan_review"
    BINDING_HOLD = "binding_hold"


class EscalationState(StrEnum):
    PENDING = "pending"
    RESOLVED = "resolved"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class EscalationIdentity:
    """What one escalation is about (§24bj): its campaign, cycle, run and gate, the proposal and
    version it builds (none for a calibration), the accepted baseline it builds on, and the plan
    it read (its manifest's and its implementation plan's content hash)."""

    campaign_id: str
    cycle_id: str
    run_id: str
    gate_name: str
    proposal_id: str | None
    proposal_version: int | None
    baseline: str | None
    plan_identity: str

    @property
    def escalation_id(self) -> str:
        digest = hashlib.sha256(
            json.dumps(self.__dict__, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return f"esc_{digest[:12]}"


def plan_identity(manifest: str | None, plan_yaml: str | None) -> str:
    """The content hash of the design the tier read: a changed plan is a different escalation."""
    return hashlib.sha256(json.dumps([manifest or "", plan_yaml or ""]).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Escalation:
    """One escalation, as the control log holds it."""

    escalation_id: str
    run_id: str
    cycle_id: str
    gate_name: str
    opened_at: datetime
    failed: tuple[tuple[str, str], ...]
    questions: tuple[str, ...]
    state: EscalationState
    #: The open decisions' ids, matched by a later gate's question (§24bl); empty on an
    #: escalation opened before they were recorded.
    decision_ids: tuple[str, ...] = ()
    closed_by: str | None = None
    closed_at: datetime | None = None
    #: The person's decision its ending was read from, as the run stores it (§24eh): on a
    #: ``resolved`` ending, and on an ``expired`` one whose gate a person decided after the bound.
    decided_by: str | None = None
    decided_at: datetime | None = None
    #: The late answer (§24bj, §24bm): recorded against an expired or cancelled escalation, one
    #: answer per decision it names, never one text for all of them.
    answers: Mapping[str, str] = field(default_factory=dict)
    answered_by: str | None = None
    answered_at: datetime | None = None
    kind: EscalationKind = EscalationKind.PLAN_REVIEW
    #: A binding hold's (§24bw): the run's hold it escalates, and its cause class.
    hold_id: str | None = None
    hold_class: str | None = None

    def question_of(self, decision_id: str) -> str | None:
        """The question this escalation recorded for ``decision_id``, or ``None``."""
        for d, q in zip(self.decision_ids, self.questions, strict=False):
            if d == decision_id:
                return q
        return None


@dataclass(frozen=True)
class RecordedAnswer:
    """One decision's late answer, as a later proposal launch and plan gate read it (§24bm): the
    decision and the question it answered, the answer, by whom, when, and the escalation it was
    recorded against."""

    decision_id: str
    question: str
    answer: str
    answered_by: str
    answered_at: datetime
    escalation_id: str


@dataclass(frozen=True)
class RunAtGate:
    """What was read of an escalation's run: whether it still waits at the gate, and the
    person's decision on that gate, if one was recorded, as the run stores it."""

    waiting: bool
    decided_by: str | None
    #: When the person decided, from the stored decision. ``None`` only with no decision.
    decided_at: datetime | None


def opening_transition(
    identity: EscalationIdentity,
    verdict: TierVerdict,
    decisions: Sequence[tuple[str, str]],
    opened_at: datetime,
) -> CampaignTransition:
    """The ``escalation_opened`` row the gate writes when the tier cannot approve (§24bj), with
    the design's open decisions as ``(id, question)``. Keyed by the identity, so re-entering the
    gate after a restart replays it."""
    failed = [{"condition": str(c.condition), "reading": c.reading} for c in verdict.failed]
    return CampaignTransition(
        operation=ControlOperation.ESCALATION_OPENED,
        actor="squadops",
        actor_role=EXECUTOR_ROLE,
        reason="the plan-review tier could not approve this plan gate: "
        + "; ".join(f"{f['condition']}: {f['reading']}" for f in failed),
        idempotency_key=f"escalation:{identity.escalation_id}",
        next_state=None,
        target=identity.run_id,
        binding={
            "escalation_id": identity.escalation_id,
            "identity": dict(identity.__dict__),
            "failed": failed,
            "questions": [question for _id, question in decisions],
            "decision_ids": [decision_id for decision_id, _q in decisions],
            "opened_at": opened_at.isoformat(),
        },
    )


def escalations(log: Sequence[LogRow], campaign_state: CampaignState) -> list[Escalation]:
    """Every escalation the log holds, in opening order, each in its state. One still open when
    its campaign completed reads ``cancelled``: the campaign's terminal row is its record."""
    applied = [e for e in log if e.outcome is ControlOutcome.APPLIED]
    closed = {
        e.binding["escalation_id"]: e
        for e in applied
        if e.operation is ControlOperation.ESCALATION_CLOSED
    }
    answered = {
        e.binding["escalation_id"]: e
        for e in applied
        if e.operation is ControlOperation.ESCALATION_ANSWERED
    }
    out = []
    for e in applied:
        if e.operation is not ControlOperation.ESCALATION_OPENED:
            continue
        b = e.binding
        ending = closed.get(b["escalation_id"])
        if ending is not None:
            state = EscalationState(ending.binding["state"])
        elif campaign_state is CampaignState.COMPLETED:
            state = EscalationState.CANCELLED
        else:
            state = EscalationState.PENDING
        common = {
            "escalation_id": b["escalation_id"],
            "run_id": b["identity"]["run_id"],
            "cycle_id": b["identity"]["cycle_id"],
            "opened_at": datetime.fromisoformat(b["opened_at"]),
            "state": state,
            "closed_by": ending.actor if ending is not None else None,
            "closed_at": _closed_at(ending),
            **_decided(ending),
        }
        if kind_of(b) is EscalationKind.BINDING_HOLD:
            # §24bw: what couldn't be bound stands where a plan gate's failed conditions do.
            out.append(
                Escalation(
                    **common,
                    gate_name="",
                    failed=tuple((u["ref"], u["reason"]) for u in b["unresolved"]),
                    questions=(),
                    kind=EscalationKind.BINDING_HOLD,
                    hold_id=b["hold_id"],
                    hold_class=b["hold_class"],
                )
            )
            continue
        out.append(
            Escalation(
                **common,
                gate_name=b["identity"]["gate_name"],
                failed=tuple((f["condition"], f["reading"]) for f in b["failed"]),
                questions=tuple(b["questions"]),
                decision_ids=tuple(b.get("decision_ids") or ()),
                **_answer_of(answered.get(b["escalation_id"])),
            )
        )
    return out


def _closed_at(ending: LogRow | None) -> datetime | None:
    """When the escalation ended: the person's decision time for one a decision resolved (§24eh),
    and the row's own time for every other ending, and for a row written before the decision's
    time was recorded."""
    if ending is None:
        return None
    decided_at = ending.binding.get("decided_at")
    if decided_at and ending.binding["state"] == EscalationState.RESOLVED:
        return datetime.fromisoformat(decided_at)
    return ending.committed_at


def _decided(ending: LogRow | None) -> dict:
    """The decision an ending names (§24eh), or nothing for an ending that names none."""
    if ending is None or not ending.binding.get("decided_by"):
        return {}
    return {
        "decided_by": ending.binding["decided_by"],
        "decided_at": datetime.fromisoformat(ending.binding["decided_at"]),
    }


def kind_of(binding: Mapping) -> EscalationKind:
    """An opening row's kind: a row written before kinds existed is a plan gate's."""
    return EscalationKind(binding.get("kind") or EscalationKind.PLAN_REVIEW)


def _answer_of(row) -> dict:
    if row is None:
        return {}
    return {
        "answers": dict(row.binding.get("answers") or {}),
        "answered_by": row.actor,
        "answered_at": row.committed_at,
    }


def _closing(
    escalation: Escalation,
    state: EscalationState,
    actor: str,
    reason: str,
    decision: RunAtGate | None = None,
):
    """``decision`` is the person's stored decision the ending was read from (§24eh): the row
    then says who decided and when."""
    decided = (
        {"decided_by": decision.decided_by, "decided_at": decision.decided_at.isoformat()}
        if decision is not None and decision.decided_by and decision.decided_at
        else {}
    )
    return CampaignTransition(
        operation=ControlOperation.ESCALATION_CLOSED,
        actor=actor,
        actor_role=SWEEP_ROLE,
        reason=reason,
        # One key for every ending: a second ending of one escalation is a conflicting key,
        # refused and recorded, so it ends exactly once.
        idempotency_key=f"escalation_closed:{escalation.escalation_id}",
        next_state=None,
        target=escalation.run_id,
        binding={"escalation_id": escalation.escalation_id, "state": str(state), **decided},
    )


def closing_transitions(
    campaign: Campaign,
    log: Sequence[ControlLogEntry],
    runs: Mapping[str, RunAtGate],
    now: datetime,
) -> list[CampaignTransition]:
    """Each pending escalation's ending at ``now``, read against its run (§24bj, §24bk):

    - a person decided its gate before the ruling bound: ``resolved``, whatever the decision. A
      blank-noted approval answers no question (§24ad), and the question is asked again at the
      next gate;
    - a person decided its gate only once the bound had passed since it opened: ``expired``
      (§24eh), by the decision's own time and never by when the ending is written. The decision
      stands on the run, and the row names it;
    - its run no longer waits, with no person's decision: ``superseded``;
    - it still waits and the campaign's ruling bound has passed since it opened: ``expired``. The
      sweep then cancels the run, and the cycle ends parked.

    An escalation whose run was not read is left pending."""
    if campaign.state is CampaignState.COMPLETED:
        return []
    bound = campaign.policy.ruling_bound_s
    out = []
    for esc in escalations(log, campaign.state):
        if esc.kind is not EscalationKind.PLAN_REVIEW:
            continue  # §24bw: a binding hold ends by its run's hold record, never a gate decision
        if esc.state is not EscalationState.PENDING or esc.run_id not in runs:
            continue
        run = runs[esc.run_id]
        if run.decided_by is not None:
            if run.decided_at is None:
                raise ValueError(
                    f"{esc.run_id}'s {esc.gate_name} decision by {run.decided_by} was read with "
                    "no time, so it can't be read against the ruling bound"
                )
            if (run.decided_at - esc.opened_at).total_seconds() >= bound:
                out.append(
                    _closing(
                        esc,
                        EscalationState.EXPIRED,
                        "squadops",
                        f"the escalation opened at {esc.opened_at.isoformat()} and the ruling "
                        f"bound of {bound}s passed before {run.decided_by} decided the "
                        f"{esc.gate_name} gate on {esc.run_id}, at {run.decided_at.isoformat()}. "
                        "The decision stands on the run",
                        run,
                    )
                )
                continue
            out.append(
                _closing(
                    esc,
                    EscalationState.RESOLVED,
                    run.decided_by,
                    f"{run.decided_by} decided the {esc.gate_name} gate on {esc.run_id}",
                    run,
                )
            )
        elif not run.waiting:
            out.append(
                _closing(
                    esc,
                    EscalationState.SUPERSEDED,
                    "squadops",
                    f"{esc.run_id} no longer waits at {esc.gate_name}, and no person decided it",
                )
            )
        elif (now - esc.opened_at).total_seconds() >= bound:
            out.append(
                _closing(
                    esc,
                    EscalationState.EXPIRED,
                    "squadops",
                    f"the escalation opened at {esc.opened_at.isoformat()} and the ruling bound "
                    f"of {bound}s passed with nobody deciding the gate: its cycle is parked, "
                    "unaccepted",
                )
            )
    return out


#: §24bj: the reason an expired escalation's run is cancelled with, recorded on the run.
PARK_REASON = "escalation_expired"


def parked_run(log: Sequence[ControlLogEntry], run_id: str) -> bool:
    """Whether an expired escalation parked ``run_id``: the cycle ends parked (§24bj) when its
    last run is the one an expiry named, and that run was cancelled. An expiry that names a
    person's decision parked nothing (§24eh): the decision was made after the bound, and it
    governs the run."""
    expired = {
        e.binding["escalation_id"]
        for e in log
        if e.outcome is ControlOutcome.APPLIED
        and e.operation is ControlOperation.ESCALATION_CLOSED
        and e.binding.get("state") == EscalationState.EXPIRED
        and not e.binding.get("decided_by")
    }
    return any(
        e.operation is ControlOperation.ESCALATION_OPENED
        and e.outcome is ControlOutcome.APPLIED
        and kind_of(e.binding) is EscalationKind.PLAN_REVIEW  # §24bw: a binding hold never parks
        and e.binding["escalation_id"] in expired
        and e.binding["identity"]["run_id"] == run_id
        for e in log
    )


#: The states a late answer is recorded against: the bound passed, or the campaign ended, with
#: nobody deciding the gate (§24bj). A pending escalation is answered at its gate.
ANSWERABLE = frozenset({EscalationState.EXPIRED, EscalationState.CANCELLED})


def _cleaned(answers: Mapping[str, str]) -> dict[str, str]:
    return {str(d).strip(): str(text).strip() for d, text in answers.items()}


def answer_refusal(escalation: Escalation | None, answers: Mapping[str, str]) -> str | None:
    """Why a late answer is refused, or ``None`` (§24bm). It answers each decision it names, by the
    decision's id, and only decisions the escalation recorded: one free text never stands for
    several questions. Blank text states nothing (§24ad), and an escalation that was resolved,
    superseded or is still pending has nothing to answer late."""
    if escalation is None:
        return "no escalation with that id is recorded in this campaign"
    if escalation.kind is EscalationKind.BINDING_HOLD:
        return (
            f"escalation {escalation.escalation_id} is a binding hold: it is released by "
            "re-supply, not by an answer (§24bw)"
        )
    if escalation.state not in ANSWERABLE:
        return (
            f"escalation {escalation.escalation_id} is {escalation.state}: only an expired or "
            "cancelled one takes a late answer; a pending one is answered at its gate"
        )
    if not escalation.decision_ids:
        return (
            f"escalation {escalation.escalation_id} recorded no decision ids, so an answer could "
            "not say which question it answers"
        )
    given = _cleaned(answers)
    if not given:
        return "a late answer names each decision it answers, by its id"
    unknown = sorted(set(given) - set(escalation.decision_ids))
    if unknown:
        return (
            f"escalation {escalation.escalation_id} asked {list(escalation.decision_ids)}; "
            f"{unknown} are not among them"
        )
    blank = sorted(d for d, text in given.items() if not text)
    if blank:
        return f"an answer with no text states nothing (§24ad): {blank}"
    if escalation.answers and dict(escalation.answers) != given:
        # The same answers again are a retry, and replay; others would make the record ambiguous
        # for every later launch and gate that reads it.
        return (
            f"escalation {escalation.escalation_id} already holds its late answer: "
            f"{dict(escalation.answers)!r}"
        )
    return None


def answer_transition(
    escalation: Escalation,
    answers: Mapping[str, str],
    *,
    actor: str,
    actor_role: str,
    reason: str,
) -> CampaignTransition:
    """The ``escalation_answered`` row: a record, accepted on a completed campaign too, that never
    reopens it or resumes the parked cycle (§24bj). One per escalation, by its key. Each answer is
    kept with the question it answers, as the escalation recorded it."""
    given = _cleaned(answers)
    return CampaignTransition(
        operation=ControlOperation.ESCALATION_ANSWERED,
        actor=actor,
        actor_role=actor_role,
        reason=reason,
        idempotency_key=f"escalation_answered:{escalation.escalation_id}",
        next_state=None,
        target=escalation.run_id,
        binding={
            "escalation_id": escalation.escalation_id,
            "answers": given,
            "questions": {d: escalation.question_of(d) or "" for d in given},
        },
    )


def recorded_answers(
    logs: Iterable[tuple[Sequence[LogRow], CampaignState]],
) -> dict[str, RecordedAnswer]:
    """Each decision a late answer names, across the given campaigns' logs, with the latest answer
    for it and the question it answered (§24bm). A later proposal launch carries a compatible one
    into its manifest; a later plan gate checks the plan still holds it."""
    found: dict[str, RecordedAnswer] = {}
    for log, state in logs:
        for esc in escalations(log, state):
            if not esc.answers or esc.answered_at is None or esc.answered_by is None:
                continue
            for decision_id, text in esc.answers.items():
                prior = found.get(decision_id)
                if prior is None or esc.answered_at > prior.answered_at:
                    found[decision_id] = RecordedAnswer(
                        decision_id=decision_id,
                        question=esc.question_of(decision_id) or "",
                        answer=text,
                        answered_by=esc.answered_by,
                        answered_at=esc.answered_at,
                        escalation_id=esc.escalation_id,
                    )
    return found


def same_question(a: str, b: str) -> bool:
    """Whether two questions are the same one (§24bm): equal once case, spacing and trailing
    punctuation are set aside. A shared decision id is not enough: an author's ids recur across a
    project's framings, and one id can ask a different question."""

    def norm(q: str) -> str:
        return " ".join(q.split()).casefold().rstrip("?.! ")

    return bool(norm(a)) and norm(a) == norm(b)


def uncarried(
    cited: Mapping[str, tuple[str, str]], on_record: Mapping[str, RecordedAnswer]
) -> list[tuple[str, str]]:
    """Each decision whose plan cites a late answer it does not carry, as ``(id, why)`` (§24bm).

    ``cited`` is the manifest's decisions that name a late answer in their warrant, as
    ``{id: (choice, escalation_id)}``. The plan carries the answer only when that escalation's
    recorded answer for the decision is still the decision's choice. A historical "descending"
    never authorizes an ascending plan because both are called ``list-ordering``."""
    out = []
    for decision_id, (choice, escalation_id) in sorted(cited.items()):
        held = on_record.get(decision_id)
        if held is None or held.escalation_id != escalation_id:
            out.append(
                (
                    decision_id,
                    f"{decision_id}: the plan cites a late answer from {escalation_id} "
                    "that is not on record for this decision",
                )
            )
        elif " ".join(choice.split()) != " ".join(held.answer.split()):
            out.append(
                (
                    decision_id,
                    f"{decision_id}: the plan's choice {choice!r} is not the late answer "
                    f"it cites, {held.answer!r} ({escalation_id})",
                )
            )
    return out


# =============================================================================
# The unattended resume (§24da; the 2.6 plan's D6, ruled 2026-11-03)
# =============================================================================


class DelegatedMove(StrEnum):
    """What a delegated resume does, by its class (§24da): the resume route's ``repair`` and
    ``retry`` (the §10 actions of those names), its resume with no action on a launch the box kept
    refusing (``relaunch``), and a decision recorded on an escalated plan gate (``gate_answer``)."""

    REPAIR = PendingAction.REPAIR.value
    RETRY = PendingAction.RETRY.value
    RELAUNCH = "relaunch"
    GATE_ANSWER = "gate_answer"


#: Each class and the moves it permits the operator's supervisor principal (§24da). A class is never
#: resumed by any other move: a ``propose`` after an in-cycle failure abandons the increment, and
#: only the owner abandons.
PERMITTED_MOVES: dict[ResumableClass, frozenset[DelegatedMove]] = {
    ResumableClass.PLAN_GATE: frozenset({DelegatedMove.GATE_ANSWER}),
    ResumableClass.IN_CYCLE_FAILURE: frozenset({DelegatedMove.REPAIR, DelegatedMove.RETRY}),
    ResumableClass.LAUNCH_BLOCKED: frozenset({DelegatedMove.RELAUNCH}),
}

#: The per-increment limit a delegated move spends against (§9.5, §10a): the cycle kind it
#: launches, and the policy field that bounds it. Past the limit the resume is the owner's.
_LIMITS: dict[DelegatedMove, tuple[CycleKind, str]] = {
    DelegatedMove.REPAIR: (CycleKind.REPAIR, "max_repair_cycles_per_increment"),
    DelegatedMove.RETRY: (CycleKind.RETRY, "max_retry_cycles_per_increment"),
}

#: An escalating decision row's class, by the ending it recorded. ``assessed`` is the cycle's own
#: failure (§10 rows 9, 11 and 14: unverified, an environment failure, no verdict); ``held_input``
#: (row 17) is an operator's input that can't be bound, and is nobody's to resume but the owner's.
#: ``cycle_cancelled`` (row 21, §24fg) is somebody's act and no failure of the cycle's, so no
#: delegate undoes it: a retry of a cycle a person cancelled is the owner's word too.
_DECISION_CLASSES: dict[str, ResumableClass] = {
    CycleEnding.ASSESSED.value: ResumableClass.IN_CYCLE_FAILURE,
}

#: An opened escalation's class, by its kind (§24bw): a binding hold is released by re-supply.
_QUEUE_CLASSES: dict[EscalationKind, ResumableClass] = {
    EscalationKind.PLAN_REVIEW: ResumableClass.PLAN_GATE,
}


def resumable_class(entry: ControlLogEntry) -> ResumableClass | None:
    """The class of the escalation ``entry`` recorded, or ``None`` for one no class covers: a
    launch the cycle-create path or the rebase refused (an upstream conflict among them, §24cm),
    a proposal that couldn't be built (``unbuilt``), an operator's input held, a binding hold, and
    every pause. Read from the row's own vocabulary, never from the request."""
    binding = entry.binding
    if entry.operation is ControlOperation.ESCALATION_OPENED:
        return _QUEUE_CLASSES.get(kind_of(binding))
    if entry.operation is ControlOperation.DECIDE:
        if binding.get("action") != PendingAction.ESCALATE or binding.get("unbuilt") is not None:
            return None
        return _DECISION_CLASSES.get(str(binding.get("ending")))
    if entry.operation is ControlOperation.LAUNCH_BLOCKED:
        return (
            ResumableClass.LAUNCH_BLOCKED if entry.next_state is CampaignState.ESCALATED else None
        )
    return None


def escalating_row(campaign: Campaign, log: Sequence[ControlLogEntry]) -> ControlLogEntry | None:
    """The row that escalated ``campaign``, when it is escalated: the latest applied row that
    moved it to ``escalated`` and wasn't the owner's resume out of a pause around it (the pause
    and its lifting change nothing about what escalated). A paused campaign's is the row that
    paused it: a pause is never delegated, and the audit row names what held it. ``None`` for any
    other state."""
    if campaign.state is CampaignState.PAUSED:
        return next(
            (
                e
                for e in reversed(log)
                if e.outcome is ControlOutcome.APPLIED
                and e.next_state is CampaignState.PAUSED
                and e.prior_state is not CampaignState.PAUSED
            ),
            None,
        )
    if campaign.state is not CampaignState.ESCALATED:
        return None
    return next(
        (
            e
            for e in reversed(log)
            if e.outcome is ControlOutcome.APPLIED
            and e.next_state is CampaignState.ESCALATED
            and e.operation is not ControlOperation.RESUME
        ),
        None,
    )


def pending_plan_gate_escalation(
    log: Sequence[ControlLogEntry], campaign_state: CampaignState, *, run_id: str, gate_name: str
) -> ControlLogEntry | None:
    """The opened row of the plan-review escalation still pending on ``run_id``'s ``gate_name``,
    or ``None``: a gate no escalation holds is answered as #2837 lets the supervisor answer it."""
    pending = {
        e.escalation_id
        for e in escalations(log, campaign_state)
        if e.kind is EscalationKind.PLAN_REVIEW
        and e.state is EscalationState.PENDING
        and e.run_id == run_id
        and e.gate_name == gate_name
    }
    return next(
        (
            e
            for e in log
            if e.operation is ControlOperation.ESCALATION_OPENED
            and e.outcome is ControlOutcome.APPLIED
            and e.binding.get("escalation_id") in pending
        ),
        None,
    )


def requested_move(action: PendingAction | None) -> DelegatedMove | None:
    """The move a resume request asks for: a named ``repair`` or ``retry``, or the relaunch when
    it names none. Any other action is no delegated move."""
    if action is None:
        return DelegatedMove.RELAUNCH
    try:
        return DelegatedMove(action.value)
    except ValueError:
        return None


def spent_on_increment(intents: Iterable[LaunchIntent]) -> dict[CycleKind, int]:
    """The repair and retry cycles the current increment has spent (§9.5): each such intent
    written since the latest increment's or calibration's, launched or still pending. One a rebase
    superseded never launched, and counts for nothing."""
    spent: dict[CycleKind, int] = {CycleKind.REPAIR: 0, CycleKind.RETRY: 0}
    for intent in sorted(intents, key=lambda i: i.created_at):
        if intent.cycle_kind in (CycleKind.INCREMENT, CycleKind.CALIBRATION):
            spent = {CycleKind.REPAIR: 0, CycleKind.RETRY: 0}
        elif intent.state is not LaunchIntentState.SUPERSEDED and intent.cycle_kind in spent:
            spent[intent.cycle_kind] += 1
    return spent


def definition_hash(log: Sequence[ControlLogEntry]) -> str | None:
    """The creation row's request hash: the campaign's definition as it was fixed at creation,
    ``unattended_resume`` among it (§24da). ``None`` only on a log with no creation row."""
    return next(
        (
            e.request_hash
            for e in log
            if e.operation is ControlOperation.CREATE and e.outcome is ControlOutcome.APPLIED
        ),
        None,
    )


def escalation_ref(entry: ControlLogEntry | None) -> dict:
    """How an audit row names the escalation: its row, and the queue's id when it has one."""
    if entry is None:
        return {}
    ref: dict = {"seq": entry.seq, "operation": str(entry.operation), "target": entry.target}
    if entry.operation is ControlOperation.ESCALATION_OPENED:
        ref["escalation_id"] = entry.binding.get("escalation_id")
    return ref


@dataclass(frozen=True)
class DelegationVerdict:
    """Whether the operator's supervisor principal may make this resume (§24da), and why."""

    allowed: bool
    escalation_class: ResumableClass | None
    move: DelegatedMove | None
    escalation: dict
    why: str


def delegation_verdict(
    campaign: Campaign,
    escalating: ControlLogEntry | None,
    *,
    held: str | None,
    move: DelegatedMove | None,
    spent: Mapping[CycleKind, int],
    asked: str | None = None,
) -> DelegationVerdict:
    """The one rule (§24da). The resume is delegated only when every one of these holds:

    - the campaign is not paused: the owner's pause revokes the delegation until the owner's
      resume, and a limit's pause is never delegated (``held`` is ``owner_held``'s reading);
    - the escalation has a class, declared in the campaign's ``unattended_resume``;
    - ``move`` is one that class permits;
    - a repair or retry is within the increment's limit (``spent`` is ``spent_on_increment``).

    Otherwise it is refused, with the first reason that fails. ``asked`` names what the request
    asked for, when it is no delegated move (an action the route takes but no class permits)."""
    declared = campaign.policy.unattended_resume
    escalation_class = resumable_class(escalating) if escalating is not None else None
    ref = escalation_ref(escalating)

    def refused(why: str) -> DelegationVerdict:
        return DelegationVerdict(False, escalation_class, move, ref, why)

    if campaign.state is CampaignState.PAUSED:
        return refused(
            f"the campaign is {held or 'paused'}: a pause is never delegated, and the owner's "
            "pause revokes every delegated resume until the owner's own resume"
        )
    if escalating is None or escalation_class is None:
        what = (
            f"the {escalating.operation} row (seq {escalating.seq})"
            if escalating is not None
            else "nothing"
        )
        return refused(
            f"{what} escalated the campaign, and it is of no class the operator's supervisor may "
            f"resume; the delegable classes are {[c.value for c in ResumableClass]}"
        )
    if escalation_class not in declared:
        return refused(
            f"the campaign's unattended_resume {[c.value for c in declared]} does not declare "
            f"{escalation_class.value} ({escalation_class.covers})"
        )
    permitted = PERMITTED_MOVES[escalation_class]
    if move not in permitted:
        return refused(
            f"{escalation_class.value} permits {sorted(m.value for m in permitted)}, not "
            f"{move.value if move is not None else asked or 'this resume'}"
        )
    limit = _LIMITS.get(move)
    if limit is not None:
        kind, bound = limit
        allowed = int(getattr(campaign.policy, bound))
        if spent.get(kind, 0) >= allowed:
            return refused(
                f"the increment has spent {spent.get(kind, 0)} {kind.value} cycle(s) of its "
                f"{bound} {allowed}: a {move.value} past the limit is the owner's"
            )
    return DelegationVerdict(
        True,
        escalation_class,
        move,
        ref,
        f"{escalation_class.value} is declared, and it permits {move.value}",
    )


def delegation_binding(verdict: DelegationVerdict, *, definition_hash: str | None) -> dict:
    """What a delegated resume's row, or its refusal's, records (§24da): the class, the move,
    the escalation and the definition hash. The principal is the row's actor, from the token.
    ``delegated`` says which it is; a refusal carries ``why``."""
    binding = {
        "delegated": verdict.allowed,
        "class": verdict.escalation_class.value if verdict.escalation_class else None,
        "move": verdict.move.value if verdict.move else None,
        "escalation": dict(verdict.escalation),
        "definition_hash": definition_hash,
    }
    if not verdict.allowed:
        binding["why"] = verdict.why
    return binding
