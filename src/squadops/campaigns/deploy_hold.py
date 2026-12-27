"""A deploy's hold on the box (SIP-0119 §3.5; SIP-0109 §24fu; #3532).

Pure decisions, as ``box`` is. The hold is the box's one lease with ``deploy`` as its holder. The
deploy service takes it before it changes anything and gives it back when the revision is verified,
or when nothing was changed. While it holds, no cycle launches and no run starts.

**It has no expiry.** The other two leases end by themselves so that a holder that crashes can't
keep the box. A deploy that failed, or that nobody has verified, is the opposite case: letting go
would let the squad launch on it. So the hold carries when it is overdue instead, which every
refused launch says, and it ends only when it is given back.

**It is provisional until it is confirmed.** The runs are read before the box is taken and again
after, since one may have started in between. The hold is taken without ``confirmed_at``, and
confirming it is a change of its own: with no run left it is the deploy's, and with one the box goes
back in the same transaction and the refusal is that acquisition's answer from then on. So whoever
asks next finds a reading that was never made, however the first request ended.

Every change is a row of the hold's own log, refusals included. The service may also write the lease
row itself, when a rollback finds the runtime down (§3.5), so nothing here assumes that the row it
reads has a log row beside it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from squadops.campaigns.box import (
    DEPLOYABLE_CAMPAIGN_STATES,
    SQUAD_HOLDER_ID,
    BoxLease,
    LeaseHolder,
    holder_line,
)
from squadops.campaigns.models import CampaignState, ControlOutcome


class DeployHoldOperation(StrEnum):
    #: Takes the hold, or moves when it is overdue.
    ACQUIRE = "acquire"
    #: Makes a provisional hold the deploy's, once the runs have been read again.
    CONFIRM = "confirm"
    RELEASE = "release"


class DeployHoldRefusal(StrEnum):
    #: A run is running or queued on the box.
    RUN_IN_FLIGHT = "run_in_flight"
    #: A campaign has started and hasn't completed, a paused or an escalated one included.
    CAMPAIGN_LIVE = "campaign_live"
    #: The supervisor, the operator or another deploy holds the box.
    BOX_HELD = "box_held"
    #: The deploy that would give the box back, or that this one takes over from, doesn't hold it.
    NOT_HOLD_HOLDER = "not_hold_holder"
    #: The key was used for a different change.
    CONFLICTING_IDEMPOTENCY_KEY = "conflicting_idempotency_key"


@dataclass(frozen=True)
class DeployHoldChange:
    """What the deploy service asks for. ``deploy_id`` is its own record's id. An acquire says when
    the hold is overdue, and ``supersedes`` names the deploy it takes the hold over from, as a
    rollback does from the deploy that failed. A confirm says which acquisition it confirms, by when
    the box was taken."""

    operation: DeployHoldOperation
    deploy_id: str
    actor: str
    actor_role: str
    reason: str
    idempotency_key: str
    overdue_at: datetime | None = None
    supersedes: str | None = None
    held_since: datetime | None = None

    def __post_init__(self) -> None:
        acquiring = self.operation is DeployHoldOperation.ACQUIRE
        if acquiring != (self.overdue_at is not None):
            raise ValueError("an acquire, and only an acquire, says when the hold is overdue")
        if self.supersedes is not None and not acquiring:
            raise ValueError("only an acquire supersedes a deploy")
        if (self.operation is DeployHoldOperation.CONFIRM) != (self.held_since is not None):
            raise ValueError("a confirm, and only a confirm, names the acquisition it confirms")
        if not self.deploy_id.strip():
            raise ValueError("a hold names its deploy")
        if not self.reason.strip():
            raise ValueError("a hold's change says why")


@dataclass(frozen=True)
class DeployHoldEntry:
    """One row of the hold's log: the change asked for, applied or refused, with why."""

    seq: int
    operation: DeployHoldOperation
    outcome: ControlOutcome
    deploy_id: str
    actor: str
    actor_role: str
    reason: str
    idempotency_key: str
    committed_at: datetime
    overdue_at: datetime | None = None
    supersedes: str | None = None
    #: The acquisition the row is about: when the box was taken. ``None`` on a refused acquire,
    #: which took nothing, and on a release.
    held_since: datetime | None = None
    refusal: DeployHoldRefusal | None = None
    #: What the refusal read: the runs, the live campaigns, who holds the box.
    reasons: tuple[str, ...] = ()


def deploy_hold_refusal(
    change: DeployHoldChange,
    current: BoxLease | None,
    now: datetime,
    *,
    runs_in_flight: tuple[str, ...],
    live_campaigns: tuple[tuple[str, CampaignState], ...],
) -> tuple[DeployHoldRefusal | None, tuple[str, ...]]:
    """Whether the hold may change as asked, read against the committed lease, and what the refusal
    read.

    - **Taking it from the squad:** no run is running or queued, and every campaign is a draft or
      completed (``DEPLOYABLE_CAMPAIGN_STATES``).
    - **Taking it over from another deploy:** ``supersedes`` names the deploy that holds it.
      Neither runs nor campaigns refuse this one. The box is held already, and what waits behind
      the hold is what the rollback is for.
    - **Moving when it is overdue:** the deploy that holds it asks again. Nothing refuses it.
    - **Confirming it:** the deploy that holds it, for the acquisition it names, with no run running
      or queued. One that is confirmed already stays so: a run listed now waits behind the hold.
    - **Giving it back:** only the deploy that holds it.
    """
    held = current if current is not None and current.holds(now) else None
    holding = held.deploy_id if held is not None else None
    if change.operation is DeployHoldOperation.RELEASE:
        if holding != change.deploy_id:
            return DeployHoldRefusal.NOT_HOLD_HOLDER, (_who_holds(held, now),)
        return None, ()
    if change.operation is DeployHoldOperation.CONFIRM:
        if held is None or holding != change.deploy_id or held.acquired_at != change.held_since:
            return DeployHoldRefusal.NOT_HOLD_HOLDER, (_who_holds(held, now),)
        if held.confirmed_at is None and runs_in_flight:
            return _runs_refuse(runs_in_flight)
        return None, ()
    if change.supersedes is not None:
        if holding != change.supersedes:
            return DeployHoldRefusal.NOT_HOLD_HOLDER, (_who_holds(held, now),)
        return None, ()
    if holding == change.deploy_id:
        return None, ()
    if held is not None:
        return DeployHoldRefusal.BOX_HELD, (holder_line(held, now),)
    if runs_in_flight:
        return _runs_refuse(runs_in_flight)
    live = [(c, state) for c, state in live_campaigns if state not in DEPLOYABLE_CAMPAIGN_STATES]
    if live:
        return DeployHoldRefusal.CAMPAIGN_LIVE, tuple(f"campaign {c} is {s}" for c, s in live)
    return None, ()


def _runs_refuse(runs: tuple[str, ...]) -> tuple[DeployHoldRefusal, tuple[str, ...]]:
    return DeployHoldRefusal.RUN_IN_FLIGHT, tuple(f"run {r}" for r in runs)


def _who_holds(held: BoxLease | None, now: datetime) -> str:
    return "the squad holds the box" if held is None else holder_line(held, now)


def deploy_held(
    change: DeployHoldChange,
    current: BoxLease | None,
    now: datetime,
    refusal: DeployHoldRefusal | None = None,
) -> BoxLease | None:
    """The lease a change leaves, or ``None`` where it leaves the one there is.

    - A deploy that moves when its hold is overdue has held the box since it took it. One that takes
      the hold over holds it from now, and as confirmed as it was: a hold nobody confirmed was taken
      beside runs that nobody read again.
    - A confirm refused by a run gives the box back, in the transaction that records the refusal. Any
      other refusal changes nothing.
    - A release returns the box to the squad."""
    squads = BoxLease(holder=LeaseHolder.SQUAD, held_by=SQUAD_HOLDER_ID, acquired_at=now)
    confirming = change.operation is DeployHoldOperation.CONFIRM
    if refusal is not None:
        return squads if confirming and refusal is DeployHoldRefusal.RUN_IN_FLIGHT else None
    if change.operation is DeployHoldOperation.RELEASE:
        return squads
    if confirming:
        assert current is not None  # the rules refuse a confirm of a box nobody holds
        return replace(current, confirmed_at=current.confirmed_at or now)
    moved = current if current is not None and current.deploy_id == change.deploy_id else None
    return BoxLease(
        holder=LeaseHolder.DEPLOY,
        held_by=moved.held_by if moved is not None else change.actor,
        acquired_at=moved.acquired_at if moved is not None else now,
        deploy_id=change.deploy_id,
        overdue_at=change.overdue_at,
        confirmed_at=current.confirmed_at if current is not None else None,
    )


@dataclass(frozen=True)
class DeployHoldResult:
    """An applied, or replayed, change: its row, and the lease as it stands now."""

    entry: DeployHoldEntry
    replayed: bool
    lease: BoxLease | None


class DeployHoldRefused(Exception):
    """The change was refused. ``entry`` is its row, recorded first. A key has one row, so two
    refusals of a key that was used before have none of their own (``seq`` 0): it was used for
    another change, or its confirm is of a hold that has ended since."""

    def __init__(self, entry: DeployHoldEntry) -> None:
        super().__init__(f"{entry.operation} refused: {entry.refusal}")
        self.entry = entry


def deploy_hold_entry(
    change: DeployHoldChange,
    seq: int,
    now: datetime,
    refusal: DeployHoldRefusal | None = None,
    reasons: tuple[str, ...] = (),
    *,
    lease: BoxLease | None = None,
) -> DeployHoldEntry:
    """The change's row. ``lease`` is what it left, which says when an acquire's box was taken."""
    held_since = change.held_since
    if change.operation is DeployHoldOperation.ACQUIRE and lease is not None:
        held_since = lease.acquired_at
    return DeployHoldEntry(
        seq=seq,
        operation=change.operation,
        outcome=ControlOutcome.REFUSED if refusal else ControlOutcome.APPLIED,
        deploy_id=change.deploy_id,
        actor=change.actor,
        actor_role=change.actor_role,
        reason=change.reason,
        idempotency_key=change.idempotency_key,
        committed_at=now,
        overdue_at=change.overdue_at,
        supersedes=change.supersedes,
        held_since=held_since,
        refusal=refusal,
        reasons=reasons,
    )


def _asked(change: DeployHoldChange | DeployHoldEntry) -> tuple:
    """What a change asks for and who asks: a retry repeats all of it."""
    return (
        change.operation,
        change.deploy_id,
        change.overdue_at,
        change.supersedes,
        change.actor,
        change.reason,
    )


def replayed(
    prior: DeployHoldEntry | None,
    change: DeployHoldChange,
    current: BoxLease | None,
    now: datetime,
) -> DeployHoldResult | None:
    """What a key that was used before answers, or ``None`` for one that wasn't: its own row again
    when the change is the same, a refused one included. A confirm's success says that the deploy has
    the box, so it is answered again only for as long as the hold it confirmed is the box's (#3848).

    Raises:
        DeployHoldRefused: the row was a refusal, the key was used for another change, or the hold it
            confirmed has ended.
    """
    if prior is not None and _asked(prior) != _asked(change):
        raise DeployHoldRefused(
            deploy_hold_entry(change, 0, now, DeployHoldRefusal.CONFLICTING_IDEMPOTENCY_KEY)
        )
    if prior is None:
        return None
    if prior.refusal is not None:
        raise DeployHoldRefused(prior)
    if change.operation is DeployHoldOperation.CONFIRM:
        ended, reasons = deploy_hold_refusal(
            change, current, now, runs_in_flight=(), live_campaigns=()
        )
        if ended is not None:
            raise DeployHoldRefused(deploy_hold_entry(change, 0, now, ended, reasons))
    return DeployHoldResult(prior, True, current)
