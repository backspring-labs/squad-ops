"""``/api/v1/box``'s bodies: the operator's lease on the box, outside every campaign (SIP-0109
§24dw; #2287), and a deploy's hold on it (§24fu; #3532)."""

from __future__ import annotations

from datetime import datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from squadops.api.campaign_schemas import LeaseResponse
from squadops.campaigns.box import OPERATOR_LEASE_MAX_S, OperatorLeaseEntry
from squadops.campaigns.deploy_hold import DeployHoldEntry
from squadops.runtime.models import FocusLease

#: Something other than spaces.
_WORDS = r"\S"


class OperatorLeaseRequest(BaseModel):
    """Take the box: why, under which key, and for how long, at most an hour. Asking again
    while holding it renews it from now."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=2000, pattern=_WORDS)
    idempotency_key: str = Field(min_length=1, max_length=200)
    expires_in_s: int = Field(gt=0, le=OPERATOR_LEASE_MAX_S)


class OperatorReleaseRequest(BaseModel):
    """Give the box back, after the last request served on it has finished."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=2000, pattern=_WORDS)
    idempotency_key: str = Field(min_length=1, max_length=200)


class OperatorLeaseEntryResponse(BaseModel):
    """One row of the operator lease's log: applied or refused, with what a refusal read."""

    seq: int
    operation: str
    outcome: str
    actor: str
    actor_role: str
    reason: str
    idempotency_key: str
    committed_at: datetime
    expires_in_s: int | None
    refusal: str | None
    reasons: list[str]

    @classmethod
    def of(cls, e: OperatorLeaseEntry) -> OperatorLeaseEntryResponse:
        return cls(
            seq=e.seq,
            operation=e.operation.value,
            outcome=e.outcome.value,
            actor=e.actor,
            actor_role=e.actor_role,
            reason=e.reason,
            idempotency_key=e.idempotency_key,
            committed_at=e.committed_at,
            expires_in_s=e.expires_in_s,
            refusal=e.refusal.value if e.refusal else None,
            reasons=list(e.reasons),
        )


class DeployHoldRequest(BaseModel):
    """A deploy takes the box, or moves when its hold is overdue. ``deploy_id`` is the deploy
    service's own record id. ``supersedes`` names the deploy it takes the hold over from."""

    model_config = ConfigDict(extra="forbid")

    deploy_id: str = Field(max_length=200, pattern=_WORDS)
    overdue_at: AwareDatetime
    reason: str = Field(max_length=2000, pattern=_WORDS)
    idempotency_key: str = Field(min_length=1, max_length=200)
    supersedes: str | None = Field(default=None, max_length=200, pattern=_WORDS)


class DeployHoldReleaseRequest(BaseModel):
    """The deploy that holds the box gives it back."""

    model_config = ConfigDict(extra="forbid")

    deploy_id: str = Field(max_length=200, pattern=_WORDS)
    reason: str = Field(max_length=2000, pattern=_WORDS)
    idempotency_key: str = Field(min_length=1, max_length=200)


class DeployHoldEntryResponse(BaseModel):
    """One row of the deploy hold's log: applied or refused, with what a refusal read."""

    seq: int
    operation: str
    outcome: str
    deploy_id: str
    actor: str
    actor_role: str
    reason: str
    idempotency_key: str
    committed_at: datetime
    overdue_at: datetime | None
    supersedes: str | None
    #: The acquisition the row is about: when the box was taken.
    held_since: datetime | None
    refusal: str | None
    reasons: list[str]

    @classmethod
    def of(cls, e: DeployHoldEntry) -> DeployHoldEntryResponse:
        return cls(
            seq=e.seq,
            operation=e.operation.value,
            outcome=e.outcome.value,
            deploy_id=e.deploy_id,
            actor=e.actor,
            actor_role=e.actor_role,
            reason=e.reason,
            idempotency_key=e.idempotency_key,
            committed_at=e.committed_at,
            overdue_at=e.overdue_at,
            supersedes=e.supersedes,
            held_since=e.held_since,
            refusal=e.refusal.value if e.refusal else None,
            reasons=list(e.reasons),
        )


class HoldingRunResponse(BaseModel):
    """The run that holds an agent: where it is, and whether it is still going."""

    project_id: str
    cycle_id: str
    status: str


class FocusLeaseResponse(BaseModel):
    """An agent held now, and what holds it (SIP-0089 §10.4): a run's id for a ``cycle`` lease, an
    assignment's for a ``duty`` one. A run that needs a held agent pauses at admission with
    ``focus_lease_conflict``.

    ``run`` is a ``cycle`` lease's run. One that is going gives its agents back when it ends. One
    that has ended should hold none: cancelling its cycle frees them (#529). It is ``null`` for a
    ``duty`` lease, and for a run the registry doesn't have."""

    agent_id: str
    owner_type: str
    owner_ref: str
    acquired_at: datetime
    run: HoldingRunResponse | None

    @classmethod
    def of(cls, lease: FocusLease, run: HoldingRunResponse | None) -> FocusLeaseResponse:
        return cls(
            agent_id=lease.agent_id,
            owner_type=lease.owner_type,
            owner_ref=lease.owner_ref,
            acquired_at=lease.acquired_at,
            run=run,
        )


class BoxLeaseResponse(BaseModel):
    """The box's lease, whoever holds it, or ``null`` before any was recorded, the operator
    lease's latest rows and the deploy hold's (§24fu), newest first, and every agent held now,
    oldest first (#3536).
    ``focus_leases`` is ``null`` where the runtime has no database and keeps none: that isn't an
    empty list, which says no agent is held."""

    lease: LeaseResponse | None
    log: list[OperatorLeaseEntryResponse]
    deploy_hold_log: list[DeployHoldEntryResponse]
    focus_leases: list[FocusLeaseResponse] | None


class OperatorLeaseResultResponse(BaseModel):
    """An applied, or replayed, change: its row and the lease it left."""

    entry: OperatorLeaseEntryResponse
    replayed: bool
    lease: LeaseResponse | None


class DeployHoldResultResponse(BaseModel):
    """An applied, or replayed, change of a deploy's hold: its row and the lease as it stands."""

    entry: DeployHoldEntryResponse
    replayed: bool
    lease: LeaseResponse | None
