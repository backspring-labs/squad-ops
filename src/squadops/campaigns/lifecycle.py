"""The campaign lifecycle and the control log's rules (SIP-0109 §12a, §12b, §13, §17).

Pure functions, shared by every ``CampaignRegistryPort`` adapter, so the memory and Postgres
registries cannot disagree about what a control operation does. An adapter's only job is to
persist what these return atomically: the campaign, its control-log row and its launch intent in
one transaction.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from squadops.auth.models import Role
from squadops.campaigns.gate import DECIDED_BY
from squadops.campaigns.models import (
    RULING_MOVES,
    Campaign,
    CampaignDefinition,
    CampaignExistsError,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperation,
    ControlOutcome,
    CycleKind,
    LaunchIntent,
    LaunchIntentState,
    PlanGate,
    RefusalReason,
)

# =============================================================================
# The state machine (§17)
# =============================================================================

#: The states in which a campaign is doing its own work.
WORKING_STATES: frozenset[CampaignState] = frozenset(
    {
        CampaignState.CALIBRATING,
        CampaignState.AT_PROPOSAL,
        CampaignState.AWAITING_RULING,
        CampaignState.BUILDING,
        CampaignState.EVALUATING,
        CampaignState.PROMOTING,
        CampaignState.REPAIRING,
        CampaignState.RETRYING,
    }
)

#: The states in which a campaign waits on something outside it: a quiet box, or the owner's word.
#: §17: any state may enter one, and leaving one resumes work (the held action, the blocked launch,
#: or the action an escalation ruling names), which may be any working state.
HOLDING_STATES: frozenset[CampaignState] = frozenset(
    {CampaignState.LAUNCH_BLOCKED, CampaignState.PAUSED, CampaignState.ESCALATED}
)

#: §17's forward edges, one per arrow of its diagram.
_FORWARD: dict[CampaignState, frozenset[CampaignState]] = {
    CampaignState.DRAFT: frozenset({CampaignState.CALIBRATING}),
    CampaignState.CALIBRATING: frozenset({CampaignState.AT_PROPOSAL}),
    CampaignState.AT_PROPOSAL: frozenset({CampaignState.AWAITING_RULING}),
    # approve → building; returned_for_revision and rejected_at_gate → a proposal again
    CampaignState.AWAITING_RULING: frozenset({CampaignState.BUILDING, CampaignState.AT_PROPOSAL}),
    CampaignState.BUILDING: frozenset({CampaignState.EVALUATING}),
    # promote; repair; retry; or abandon the increment and propose
    CampaignState.EVALUATING: frozenset(
        {
            CampaignState.PROMOTING,
            CampaignState.REPAIRING,
            CampaignState.RETRYING,
            CampaignState.AT_PROPOSAL,
        }
    ),
    CampaignState.PROMOTING: frozenset({CampaignState.AT_PROPOSAL}),
    # A repair or retry is built on the head its increment failed on. A rebase before it
    # launches supersedes it, and the campaign proposes on the rebased head (§24cd point 2).
    CampaignState.REPAIRING: frozenset({CampaignState.EVALUATING, CampaignState.AT_PROPOSAL}),
    CampaignState.RETRYING: frozenset({CampaignState.EVALUATING, CampaignState.AT_PROPOSAL}),
}


def _legal_targets(current: CampaignState) -> frozenset[CampaignState]:
    if current is CampaignState.COMPLETED:
        return frozenset()
    if current is CampaignState.DRAFT:
        # Nothing runs in a draft, so there is nothing to pause or escalate: it starts (its
        # calibration launch, which may be blocked by a busy box) or it is abandoned.
        return frozenset(
            {
                CampaignState.DRAFT,
                CampaignState.CALIBRATING,
                CampaignState.LAUNCH_BLOCKED,
                CampaignState.COMPLETED,
            }
        )
    # Every live state may stay put (a control operation that records without moving, such as a
    # second launch-blocked attempt or a proposal run's retry), enter a holding state, or complete.
    targets = set(_FORWARD.get(current, frozenset())) | HOLDING_STATES
    targets |= {CampaignState.COMPLETED, current}
    if current in HOLDING_STATES:
        targets |= WORKING_STATES
    return frozenset(targets)


#: current state → the states a control operation may move it to. Derived, so a state added to
#: the enum is either placed in the diagram's sets or has no moves at all.
LEGAL_TRANSITIONS: dict[CampaignState, frozenset[CampaignState]] = {
    state: _legal_targets(state) for state in CampaignState
}


# =============================================================================
# Ids and request identity
# =============================================================================


def new_campaign_id() -> str:
    return f"cmp_{uuid.uuid4().hex[:12]}"


def new_entry_id() -> str:
    return f"ctl_{uuid.uuid4().hex[:12]}"


def launch_id_for(entry_id: str) -> str:
    """The launch id derived from the deciding row's id (§12b): one decision, one launch id."""
    if not entry_id.startswith("ctl_"):
        raise ValueError(f"not a control-log entry id: {entry_id!r}")
    return f"lnc_{entry_id.removeprefix('ctl_')}"


def _digest(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def transition_request_hash(transition: CampaignTransition) -> str:
    """The content an idempotency key stands for: every field the caller supplied but the key.

    A repeat with the same key and the same hash is a replay; the same key with any other content
    is a conflict, refused and recorded (§12a).

    A record-only operation's content is the fact it records, its target and binding, and not
    who reported it: two launchers marking one launch with the same cycle are one fact, and the
    second replays. The same launch marked with a different cycle is still a conflict.
    """
    payload = dataclasses.asdict(transition)
    payload.pop("idempotency_key")
    # §24dc: what a closing row records of its contribution is the registry's derivation, read under
    # its lock, never the caller's content: an abort stored without it replays, and so does one
    # whose log has moved since.
    payload.pop("repository_backed")
    # §24fo: what the caller had read, never what it asks for: a repeat reads a longer log.
    payload.pop("judged_through")
    # §24cc, §24bv point 2: a tree is hashed as it was before it could name a calibration record
    # or a commit, so a promotion committed then still replays after a restart on this code.
    for added in ("calibration_record_id", "commit"):
        if payload["accepted"] is not None and payload["accepted"][added] is None:
            del payload["accepted"][added]
    # §24ft: the ruling's row names who decided as the gate's decision does. The actor is hashed
    # beside it, so a row from before it still replays.
    if transition.operation is ControlOperation.RULE:
        payload["binding"].pop(DECIDED_BY, None)
    # §24cd point 2: only a rebase supersedes, so every row written before one hashes as it did.
    if payload["supersedes"] is None:
        del payload["supersedes"]
    if transition.operation.records_only:
        payload = {k: payload[k] for k in ("operation", "target", "binding")}
    return _digest(payload)


def creation_request_hash(
    campaign: Campaign,
    *,
    actor: str,
    actor_role: str,
    reason: str,
    definition: CampaignDefinition | None = None,
) -> str:
    """The creation's content, for its replay. The definition (#1954) enters only when given,
    so a creation stored before it, or made without a file, keeps the hash it was stored with. The
    plan gate (§24bj) enters only when it is not ``supervised``: a creation stored before it existed
    ran supervised and was hashed without it, so its retry still replays. The stack (§24bs) enters
    only when declared, for the same reason, and so do the objective's work class (SIP-0113
    §4.6, #2418), its requirements source (SIP-0109 §24bv point 5), its goal set and
    ``stop_when`` (SIP-0115 §5.1, §5.6), and the policy's ``unattended_resume`` (§24da) and
    ``llm_scripts`` (§24dt), ``development_profile`` (§24ed) and ``engine_reserved`` (§24fv): a
    declared value is part of the
    definition the hash names, and an empty one is today's behaviour, hashed as before."""
    policy = dataclasses.asdict(campaign.policy)
    if policy["plan_gate"] is PlanGate.SUPERVISED:
        del policy["plan_gate"]
    if policy["stack"] is None:
        del policy["stack"]
    if policy["development_profile"] is None:
        del policy["development_profile"]
    if not policy["engine_reserved"]:
        del policy["engine_reserved"]
    if not policy["unattended_resume"]:
        del policy["unattended_resume"]
    else:
        policy["unattended_resume"] = [str(c) for c in policy["unattended_resume"]]
    # §24dt: a scripted campaign's scripts are part of the definition the hash names; none is
    # today's behaviour, hashed as before.
    if not policy["llm_scripts"]:
        del policy["llm_scripts"]
    else:
        policy["llm_scripts"] = list(policy["llm_scripts"])
    objective = dataclasses.asdict(campaign.objective)
    for key in ("work_class", "requirements", "goals", "stop_when"):
        if objective[key] is None:
            del objective[key]
    content = {
        "operation": ControlOperation.CREATE,
        "campaign_id": campaign.campaign_id,
        "project_id": campaign.project_id,
        "objective": objective,
        "policy": policy,
        "created_by": campaign.created_by,
        "actor": actor,
        "actor_role": actor_role,
        "reason": reason,
    }
    if definition is not None:
        content["definition"] = dataclasses.asdict(definition)
    return _digest(content)


# =============================================================================
# Adjudication: replay, refuse, or apply
# =============================================================================


@dataclass(frozen=True)
class Adjudication:
    """What a control operation does. Exactly one of: replay the recorded row, refuse with a
    reason, or (both ``None``) apply."""

    replay: ControlLogEntry | None = None
    refusal: RefusalReason | None = None


def lays_a_hold(entry: ControlLogEntry) -> bool:
    """Whether ``entry`` pauses the campaign: a pause, on a paused campaign too, or any other
    applied row that moved it into ``paused`` (a limit's). A row recorded during a pause holds
    nothing."""
    return (
        entry.outcome is ControlOutcome.APPLIED
        and entry.next_state is CampaignState.PAUSED
        and (
            entry.operation is ControlOperation.PAUSE
            or entry.prior_state is not CampaignState.PAUSED
        )
    )


def holds(log: Sequence[ControlLogEntry]) -> list[ControlLogEntry]:
    """Every row that holds the pause the campaign last went into, oldest first: the row that
    moved it into ``paused``, and each pause made on top of it (§24fo)."""
    laid: list[ControlLogEntry] = []
    for entry in log:
        if lays_a_hold(entry):
            if entry.prior_state is not CampaignState.PAUSED:
                laid = []
            laid.append(entry)
    return laid


def last_move(log: Sequence[ControlLogEntry]) -> int | None:
    """The sequence number of the last applied row that did more than record a fact: it moved the
    campaign, or was laid on the state it stands in (a pause on a pause, a proposal submitted
    during one). What was judged before it may no longer hold (§24fp). The Postgres registry
    asks its table the same."""
    return max(
        (
            e.seq
            for e in log
            if e.outcome is ControlOutcome.APPLIED and not e.operation.records_only
        ),
        default=None,
    )


def holding_row(log: Sequence[ControlLogEntry]) -> ControlLogEntry | None:
    """The row whose hold says who may lift the pause: the first the supervisor didn't make, or
    the supervisor's own when it made them all."""
    laid = holds(log)
    return next((e for e in laid if e.actor_role != Role.CAMPAIGN_SUPERVISOR), None) or (
        laid[0] if laid else None
    )


def escalated_by(log: Sequence[ControlLogEntry]) -> ControlLogEntry | None:
    """The row that escalated the campaign when it last was: the latest applied row that moved it
    into ``escalated``. Two kinds of later row aren't it (§24fp). A record written while the
    campaign stood there carries the same state and moved nothing. A resume that lifts a pause
    around the escalation gives it back, and changes nothing about what escalated."""
    return next(
        (
            e
            for e in reversed(log)
            if e.outcome is ControlOutcome.APPLIED
            and e.next_state is CampaignState.ESCALATED
            and e.prior_state is not CampaignState.ESCALATED
            and e.operation is not ControlOperation.RESUME
        ),
        None,
    )


def adjudicate(
    campaign: Campaign,
    transition: CampaignTransition,
    applied_with_key: ControlLogEntry | None,
    *,
    last_moved: int | None,
) -> Adjudication:
    """Decide a control operation against the campaign's committed state.

    ``applied_with_key`` is the applied row already holding the transition's idempotency key in
    this campaign, if any. The idempotency check comes first, so a repeat that arrives after the
    campaign has moved on returns the recorded row instead of a stale refusal: a repeated ruling
    changes nothing (§12a).

    ``last_moved`` is the campaign's ``last_move``, read under the same lock. An operation that
    says how far its caller had read (``judged_through``) is refused as stale when the campaign
    moved after that (§24fo, §24fp).
    """
    if applied_with_key is not None:
        if applied_with_key.request_hash == transition_request_hash(transition):
            return Adjudication(replay=applied_with_key)
        return Adjudication(refusal=RefusalReason.CONFLICTING_IDEMPOTENCY_KEY)
    if transition.operation.records_only and not transition.operation.needs_a_live_campaign:
        return Adjudication()
    if campaign.state is CampaignState.COMPLETED:
        return Adjudication(refusal=RefusalReason.CAMPAIGN_COMPLETED)
    if transition.expected_state is not None and transition.expected_state is not campaign.state:
        return Adjudication(refusal=RefusalReason.STALE_STATE)
    if transition.judged_through is not None and (last_moved or 0) > transition.judged_through:
        return Adjudication(refusal=RefusalReason.STALE_STATE)
    if transition.operation.records_only:
        return Adjudication()
    assert transition.next_state is not None  # guaranteed by CampaignTransition for non-record ops
    if transition.next_state not in LEGAL_TRANSITIONS[campaign.state]:
        return Adjudication(refusal=RefusalReason.ILLEGAL_TRANSITION)
    if transition.ruling is not None:
        return Adjudication(refusal=ruling_refusal(campaign, transition))
    return Adjudication()


def ruling_refusal(campaign: Campaign, transition: CampaignTransition) -> RefusalReason | None:
    """§9.2: the gate takes approve, request revision or reject, each moving the campaign where
    §17 draws it, and each bound to the proposal at the gate and the accepted tree. Checked in
    the transaction that records the ruling, so the binding is read against committed state.

    The campaign has to be waiting for it. A ruling on a paused one would lift the pause, the
    owner's too: the proposal waits for its ruling until the resume."""
    ruling = transition.ruling
    assert ruling is not None
    if RULING_MOVES.get(ruling.decision) is not transition.next_state:
        return RefusalReason.ILLEGAL_RULING
    if campaign.state is not CampaignState.AWAITING_RULING:
        return RefusalReason.STALE_STATE
    proposal = campaign.proposal
    accepted = campaign.accepted.identity if campaign.accepted else None
    if (
        proposal is None
        or ruling.run_id != proposal.run_id
        or ruling.binding != proposal.binding
        or ruling.binding.baseline_tree != accepted
    ):
        return RefusalReason.STALE_BINDING
    return None


def supersession_refusal(
    campaign: Campaign, transition: CampaignTransition, superseded: LaunchIntent | None
) -> RefusalReason | None:
    """A rebase superseding a pending repair or retry (§24cd point 2) acts on the outbox as it
    read it: the intent must still be this campaign's, pending, and a continuation. One launched
    or superseded meanwhile is a state the caller no longer acts on, so the rebase is refused as
    stale and the launcher reads the campaign again. ``superseded`` is the intent the
    transition names, read under the campaign's lock, or ``None`` when there is none such."""
    if transition.supersedes is None:
        return None
    if (
        superseded is None
        or superseded.campaign_id != campaign.campaign_id
        or superseded.state is not LaunchIntentState.PENDING
        or superseded.cycle_kind not in (CycleKind.REPAIR, CycleKind.RETRY)
    ):
        return RefusalReason.STALE_STATE
    return None


def superseded_intent(intent: LaunchIntent) -> LaunchIntent:
    """The intent a rebase superseded: never launched, and never drained again."""
    return dataclasses.replace(intent, state=LaunchIntentState.SUPERSEDED)


def control_log_entry(
    campaign: Campaign,
    transition: CampaignTransition,
    *,
    entry_id: str,
    seq: int,
    committed_at: datetime,
    refusal: RefusalReason | None,
    launch_id: str | None,
    derived: dict | None = None,
) -> ControlLogEntry:
    """The row a control operation writes, applied or refused. A refusal leaves the state as it
    was. ``derived`` is what the registry adds to the row's binding, read under its lock (§24dc),
    outside the request's hash."""
    applied = refusal is None
    next_state = (
        transition.next_state if applied and transition.next_state is not None else campaign.state
    )
    return ControlLogEntry(
        entry_id=entry_id,
        campaign_id=campaign.campaign_id,
        seq=seq,
        operation=transition.operation,
        actor=transition.actor,
        actor_role=transition.actor_role,
        reason=transition.reason,
        target=transition.target,
        idempotency_key=transition.idempotency_key,
        request_hash=transition_request_hash(transition),
        binding={**transition.binding, **(derived or {})},
        outcome=ControlOutcome.APPLIED if applied else ControlOutcome.REFUSED,
        refusal=refusal,
        prior_state=campaign.state,
        next_state=next_state,
        committed_at=committed_at,
        launch_id=launch_id,
    )


def creation_entry(
    campaign: Campaign,
    *,
    actor: str,
    actor_role: str,
    reason: str,
    idempotency_key: str,
    entry_id: str,
    committed_at: datetime,
    definition: CampaignDefinition | None = None,
) -> ControlLogEntry:
    """The campaign's first row: from no state to ``draft``. A campaign created from a file
    records it in the row's binding (#1954).

    Raises:
        ValueError: If the campaign is not a fresh draft, or a required field is blank.
    """
    if campaign.state is not CampaignState.DRAFT or campaign.outcome is not None:
        raise ValueError(f"a campaign is created in draft, not {campaign.state}")
    for name, value in (
        ("actor", actor),
        ("actor_role", actor_role),
        ("reason", reason),
        ("idempotency_key", idempotency_key),
    ):
        if not value or not value.strip():
            raise ValueError(f"create_campaign: {name} is required")
    return ControlLogEntry(
        entry_id=entry_id,
        campaign_id=campaign.campaign_id,
        seq=1,
        operation=ControlOperation.CREATE,
        actor=actor,
        actor_role=actor_role,
        reason=reason,
        target=None,
        idempotency_key=idempotency_key,
        request_hash=creation_request_hash(
            campaign, actor=actor, actor_role=actor_role, reason=reason, definition=definition
        ),
        binding={"definition": dataclasses.asdict(definition)} if definition else {},
        outcome=ControlOutcome.APPLIED,
        refusal=None,
        prior_state=None,
        next_state=CampaignState.DRAFT,
        committed_at=committed_at,
    )


def require_creation_replay(recorded: ControlLogEntry, candidate: ControlLogEntry) -> None:
    """A second creation of an existing campaign replays it only when its key and content match.

    Raises:
        CampaignExistsError: If ``candidate`` is a different creation of the id.
    """
    if (recorded.idempotency_key, recorded.request_hash) != (
        candidate.idempotency_key,
        candidate.request_hash,
    ):
        raise CampaignExistsError(
            f"campaign {candidate.campaign_id} exists with a different creation"
        )


def applied_campaign(campaign: Campaign, transition: CampaignTransition, at: datetime) -> Campaign:
    """The campaign after an applied transition."""
    if transition.next_state is None:
        return campaign
    return dataclasses.replace(
        campaign,
        state=transition.next_state,
        outcome=transition.outcome,
        updated_at=at,
        # The accepted tree changes here and nowhere else (§12a).
        accepted=transition.accepted or campaign.accepted,
        proposal=transition.submitted or campaign.proposal,
    )


def new_launch_intent(
    campaign_id: str, transition: CampaignTransition, entry_id: str, at: datetime
) -> LaunchIntent | None:
    """The outbox row an applied transition writes with its decision, when it launches (§12b)."""
    if transition.launch is None:
        return None
    return LaunchIntent(
        launch_id=launch_id_for(entry_id),
        campaign_id=campaign_id,
        decision_entry_id=entry_id,
        cycle_kind=transition.launch.cycle_kind,
        cycle_request=dict(transition.launch.cycle_request),
        state=LaunchIntentState.PENDING,
        created_at=at,
    )


#: The launcher's role on its own control-log rows.
LAUNCHER_ROLE = "launcher"


def mark_launched_transition(
    intent: LaunchIntent, cycle_id: str, *, actor: str
) -> CampaignTransition:
    """The control operation that marks an intent ``launched`` with its cycle (§12b).

    Keyed by the launch id, so a second launcher marking the same cycle replays, and a mark naming
    a different cycle is a conflict, refused and recorded: it would mean two cycles for one intent.
    """
    return CampaignTransition(
        operation=ControlOperation.MARK_LAUNCHED,
        actor=actor,
        actor_role=LAUNCHER_ROLE,
        reason="the launcher created the intent's cycle",
        idempotency_key=f"{intent.launch_id}:launched",
        next_state=None,
        target=intent.launch_id,
        binding={"cycle_id": cycle_id},
    )


def launched_intent(intent: LaunchIntent, cycle_id: str, at: datetime) -> LaunchIntent:
    return dataclasses.replace(
        intent, state=LaunchIntentState.LAUNCHED, cycle_id=cycle_id, launched_at=at
    )
