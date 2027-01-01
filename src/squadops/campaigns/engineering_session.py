"""An engineering session, as the box's record has it (SIP-0120 §3.5, §3.6; SIP-0109 §24fx; #3913).

Pure decisions, as ``box`` is. An operator's builder opens a throwaway virtual machine on the deploy's
host. The host's side of it says here when a session opens and when it closes. The runtime keeps the
record, and keeps a session and a Campaign that has the engine to itself (§24fv) apart.

**It isn't a holder of the box's lease.** The squad keeps the box: an ordinary Campaign, a cycle and a
deploy go on beside a session, and none of them reads it.

**Its end is set once.** Nothing renews a session or moves its end, and one that is over isn't opened
again under its id. A session past its end is over wherever it is read, so a host that died with one open
keeps nobody waiting longer than that.

**Its log is its one record.** Every change is a row, refusals included, and the session that is open is
read from the last applied one (``open_session``), so there is no second store to disagree with it.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from squadops.campaigns.box import BoxLease, LaunchRefusal, LaunchVerdict, holder_line, moment
from squadops.campaigns.models import Campaign, ControlOutcome

#: The longest session (SIP-0120 §3.5).
LONGEST_SESSION = timedelta(hours=12)


class EngineeringSessionOperation(StrEnum):
    OPEN = "open"
    CLOSE = "close"


class EngineeringSessionRefusal(StrEnum):
    #: A session is open, and the change isn't the one that opened it asked again.
    SESSION_OPEN = "session_open"
    #: The session named was opened before, and has ended.
    SESSION_OVER = "session_over"
    #: A live Campaign asks for the engine to itself (§24fv), one that still waits for it included.
    RESERVED_CAMPAIGN_LIVE = "reserved_campaign_live"
    DEPLOY_HOLDS_THE_BOX = "deploy_holds_the_box"
    #: The session that would be closed isn't the one that is open.
    NOT_SESSION_HOLDER = "not_session_holder"
    #: The key was used for a different change.
    CONFLICTING_IDEMPOTENCY_KEY = "conflicting_idempotency_key"


@dataclass(frozen=True)
class EngineeringSession:
    """A session: whose it is (``holder``, as the host names whoever has the machine), since when and
    until when."""

    session_id: str
    holder: str
    opened_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class EngineeringSessionChange:
    """What the host's side asks for. Only an open says whose the session is and when it ends."""

    operation: EngineeringSessionOperation
    session_id: str
    actor: str
    actor_role: str
    reason: str
    idempotency_key: str
    holder: str | None = None
    ends_at: datetime | None = None

    def __post_init__(self) -> None:
        opening = self.operation is EngineeringSessionOperation.OPEN
        if opening != (self.holder is not None) or opening != (self.ends_at is not None):
            raise ValueError("an open, and only an open, says whose the session is and its end")
        if self.holder is not None and not self.holder.strip():
            raise ValueError("a session names who has the machine")
        if not self.session_id.strip():
            raise ValueError("a change names its session")
        if not self.reason.strip():
            raise ValueError("a session's change says why")


@dataclass(frozen=True)
class EngineeringSessionEntry:
    """One row of the log: the change asked for, applied or refused, with why."""

    seq: int
    operation: EngineeringSessionOperation
    outcome: ControlOutcome
    session_id: str
    actor: str
    actor_role: str
    reason: str
    idempotency_key: str
    committed_at: datetime
    holder: str | None = None
    ends_at: datetime | None = None
    refusal: EngineeringSessionRefusal | None = None
    #: What the refusal read: the Campaigns, the deploy, the session.
    reasons: tuple[str, ...] = ()


def wrong_end(ends_at: datetime, now: datetime) -> str | None:
    """Why a session can't be asked for with this end, or ``None``."""
    if ends_at <= now:
        return "a session's end is in the future"
    if ends_at - now > LONGEST_SESSION:
        return f"a session lasts {LONGEST_SESSION / timedelta(hours=1):.0f} hours at most"
    return None


def open_session(last: EngineeringSessionEntry | None, now: datetime) -> EngineeringSession | None:
    """The session open now, read from the log's last applied row. A close has no end, and an open past
    its own is over."""
    if last is None or last.holder is None or last.ends_at is None or now >= last.ends_at:
        return None
    return EngineeringSession(last.session_id, last.holder, last.committed_at, last.ends_at)


def session_line(session: EngineeringSession) -> str:
    """Which session is open, whose it is and until when, as a refusal says it."""
    return (
        f"the engineering session {session.session_id} is open: {session.holder} has it since "
        f"{moment(session.opened_at)} and until {moment(session.ends_at)}"
    )


def beside_a_session(session: EngineeringSession | None) -> LaunchVerdict:
    """Whether a Campaign that asks for the engine to itself may launch now. Ask it for no other: nothing
    else waits for a session."""
    if session is None:
        return LaunchVerdict(None)
    return LaunchVerdict(LaunchRefusal.ENGINEERING_SESSION_OPEN, (session_line(session),))


def session_refusal(
    change: EngineeringSessionChange,
    current: EngineeringSession | None,
    opened: EngineeringSessionEntry | None,
    now: datetime,
    *,
    lease: BoxLease | None,
    reserving: Collection[Campaign],
) -> tuple[EngineeringSessionRefusal | None, tuple[str, ...]]:
    """Whether the change may be made, and what the refusal read. ``current`` is the session open now, and
    ``opened`` the applied open of the session that the change names. ``reserving`` is each Campaign that
    asks for the engine to itself now (``engine_reservation.reserves``).

    - **Open:** while no session is open, no such Campaign is live and no deploy holds the box. Nothing
      else refuses it. An id is opened once.
    - **Close:** unless another session is the open one. Closing one that has ended records its return.
    """
    if change.operation is EngineeringSessionOperation.CLOSE:
        if current is not None and current.session_id != change.session_id:
            return EngineeringSessionRefusal.NOT_SESSION_HOLDER, (session_line(current),)
        return None, ()
    if current is not None:
        return EngineeringSessionRefusal.SESSION_OPEN, (session_line(current),)
    if opened is not None:
        return EngineeringSessionRefusal.SESSION_OVER, (_over_line(opened),)
    if reserving:
        return EngineeringSessionRefusal.RESERVED_CAMPAIGN_LIVE, tuple(
            f"campaign {c.campaign_id} is {c.state} and asks for the engine to itself"
            for c in reserving
        )
    if lease is not None and lease.deploy_holds():
        return EngineeringSessionRefusal.DEPLOY_HOLDS_THE_BOX, (holder_line(lease, now),)
    return None, ()


def _over_line(opened: EngineeringSessionEntry) -> str:
    return (
        f"the engineering session {opened.session_id} was opened {moment(opened.committed_at)} and is "
        "over: another is opened under an id of its own"
    )


@dataclass(frozen=True)
class EngineeringSessionResult:
    """An applied, or replayed, change: its row, and the session open now."""

    entry: EngineeringSessionEntry
    replayed: bool
    session: EngineeringSession | None


class EngineeringSessionRefused(Exception):
    """The change was refused. ``entry`` is its row, recorded first. A key has one row, so two refusals of
    a key that was used before have none of their own (``seq`` 0): it was used for another change, or it
    opened a session that has ended since."""

    def __init__(self, entry: EngineeringSessionEntry) -> None:
        super().__init__(f"{entry.operation} refused: {entry.refusal}")
        self.entry = entry


def session_entry(
    change: EngineeringSessionChange,
    seq: int,
    now: datetime,
    refusal: EngineeringSessionRefusal | None = None,
    reasons: tuple[str, ...] = (),
) -> EngineeringSessionEntry:
    return EngineeringSessionEntry(
        seq=seq,
        operation=change.operation,
        outcome=ControlOutcome.REFUSED if refusal else ControlOutcome.APPLIED,
        session_id=change.session_id,
        actor=change.actor,
        actor_role=change.actor_role,
        reason=change.reason,
        idempotency_key=change.idempotency_key,
        committed_at=now,
        holder=change.holder,
        ends_at=change.ends_at,
        refusal=refusal,
        reasons=reasons,
    )


def _asked(change: EngineeringSessionChange | EngineeringSessionEntry) -> tuple:
    """What a change asks for and who asks: a retry repeats all of it."""
    return (
        change.operation,
        change.session_id,
        change.holder,
        change.ends_at,
        change.actor,
        change.reason,
    )


def replayed(
    prior: EngineeringSessionEntry | None,
    change: EngineeringSessionChange,
    current: EngineeringSession | None,
    opened: EngineeringSessionEntry | None,
    now: datetime,
) -> EngineeringSessionResult | None:
    """What a change that was made before answers, or ``None`` for one that wasn't. ``prior`` is the row
    of its key.

    - **Its key again:** its own row, a refused one included.
    - **An open of the session that is open, under another key:** the row that opened it, when it names the
      same holder and the same end. With another of either it is refused: the end never moves, and an
      answer with success would say that it had.

    An open's success says that the session is open, so it is answered again only for as long as it is.

    Raises:
        EngineeringSessionRefused: the row was a refusal, the key was used for another change, or the
            session it opened has ended.
    """
    still_open = current is not None and current.session_id == change.session_id
    opening = change.operation is EngineeringSessionOperation.OPEN
    if prior is not None:
        if _asked(prior) != _asked(change):
            conflict = EngineeringSessionRefusal.CONFLICTING_IDEMPOTENCY_KEY
            raise EngineeringSessionRefused(session_entry(change, 0, now, conflict))
        if prior.refusal is not None:
            raise EngineeringSessionRefused(prior)
        if opening and not still_open:
            over = EngineeringSessionRefusal.SESSION_OVER
            raise EngineeringSessionRefused(
                session_entry(change, 0, now, over, (_over_line(prior),))
            )
        return EngineeringSessionResult(prior, True, current)
    if opening and still_open and opened is not None:
        if (opened.holder, opened.ends_at) == (change.holder, change.ends_at):
            return EngineeringSessionResult(opened, True, current)
    return None
