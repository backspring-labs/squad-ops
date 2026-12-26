"""The engine kept to one counted Campaign (SIP-0109 §9.3, §24fv; #3541).

Pure decisions. A Campaign whose policy says ``engine_reserved`` has the inference engine to itself
while it is live: the engine answers the squad and the Campaign's supervisor and refuses everybody
else, no other cycle is launched beside it, and its record carries the engine's own count of whom it
served. A Campaign that doesn't say so runs as before, and a busy engine blocks none (§24cu).

**A Campaign asks for the engine from its start, and has it from its first allowed launch.** Whether
it has it is read from its own log (``has_the_engine``), so nothing else is kept, and a restart
changes nothing. ``engine_keeper`` reads and acts; this module decides.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

from squadops.campaigns.box import QUIESCENT_CAMPAIGN_STATES, LaunchRefusal, LaunchVerdict
from squadops.campaigns.lifecycle import LAUNCHER_ROLE
from squadops.campaigns.models import (
    Campaign,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperation,
    ControlOutcome,
)
from squadops.ports.llm.engine_clients import EngineClient, EngineCounts

#: The states a Campaign asks for the engine in: what the box lease means by live (§24dw).
LIVE_CAMPAIGN_STATES = tuple(s for s in CampaignState if s not in QUIESCENT_CAMPAIGN_STATES)


class ReadingAt(StrEnum):
    """When the engine's counts were read for a Campaign's record."""

    #: A launch the engine was ready for. The first of these is when the Campaign gets the engine.
    LAUNCH = "launch"
    #: The Campaign went on after a pause or an escalation, and has the engine again.
    TAKEN_BACK = "taken_back"
    CYCLE_ENDED = "cycle_ended"
    #: The engine's counts fell, so it has started again since the last reading.
    ENGINE_RESTARTED = "engine_restarted"
    #: The Campaign ended, or is held for a person: the other clients are answered again.
    GIVEN_BACK = "given_back"


@dataclass(frozen=True)
class Served:
    """The engine's counts since it started, by whom it served. No client's label is kept: a
    Campaign's record is published, and a label can name somebody's private role."""

    squad: int
    supervisor: int
    others: int
    refused: int
    generated: int

    @classmethod
    def of(
        cls, counts: EngineCounts, clients: Iterable[EngineClient], supervisor: str | None
    ) -> Served:
        """Each reply counted once. A label the list no longer names is somebody else's."""
        own = {c.label for c in clients if c.own}
        by = {"squad": 0, "supervisor": 0, "others": 0}
        for label, replies in counts.replies.items():
            by["squad" if label in own else "supervisor" if label == supervisor else "others"] += (
                replies
            )
        return cls(**by, refused=counts.refused, generated=counts.generated)

    @property
    def replies(self) -> int:
        return self.squad + self.supervisor + self.others

    def started_again_since(self, earlier: Served) -> bool:
        """Whether the engine has started again since ``earlier``. It says when it started nowhere,
        so a count that fell is the sign: none of them does while it runs."""
        return any(
            now < then
            for now, then in (
                (self.squad, earlier.squad),
                (self.supervisor, earlier.supervisor),
                (self.others, earlier.others),
                (self.refused, earlier.refused),
                (self.generated, earlier.generated),
            )
        )


def reserves(campaign: Campaign) -> bool:
    """Whether the Campaign asks for the engine now."""
    return campaign.policy.engine_reserved and campaign.state not in QUIESCENT_CAMPAIGN_STATES


def readings(log: Sequence[ControlLogEntry]) -> list[ControlLogEntry]:
    return [
        e
        for e in log
        if e.operation is ControlOperation.ENGINE_READING and e.outcome is ControlOutcome.APPLIED
    ]


def has_the_engine(log: Sequence[ControlLogEntry]) -> bool:
    """Whether the Campaign has the engine, by its last reading."""
    rows = readings(log)
    return bool(rows) and bool(rows[-1].binding["held"])


def last_served(log: Sequence[ControlLogEntry]) -> Served | None:
    """The counts of the last reading that could be taken."""
    for entry in reversed(readings(log)):
        if counted := entry.binding.get("served"):
            return Served(**counted)
    return None


def refused_beside(
    campaign_id: str | None, asking: Iterable[Campaign], holding: Iterable[Campaign]
) -> LaunchVerdict:
    """Whether a launch is refused because the engine is another Campaign's. ``campaign_id`` is the
    launch's own Campaign, or ``None`` outside every one.

    - **Outside every Campaign:** refused while any live Campaign asks for the engine, one still
      waiting for it included. Else cycles started one after another would keep it waiting.
    - **Another Campaign's:** refused only once a live Campaign has the engine. The one that came
      first goes on, and the one that asks waits for it."""
    others = [
        c
        for c in (asking if campaign_id is None else holding)
        if reserves(c) and c.campaign_id != campaign_id
    ]
    if not others:
        return LaunchVerdict(None)
    return LaunchVerdict(
        LaunchRefusal.ENGINE_RESERVED,
        tuple(f"the engine is reserved for campaign {c.campaign_id}" for c in others),
    )


def _lines(clients: Sequence[EngineClient]) -> str:
    numbers = ", ".join(str(c.line) for c in clients)
    return f"line {numbers}" if len(clients) == 1 else f"lines {numbers}"


def unready(clients: Sequence[EngineClient], supervisor: str | None) -> tuple[str, ...]:
    """What in the engine's list of clients keeps it from being reserved: every reason, not the
    first. A line is named by its number, never by its label."""
    reasons = []
    if not any(c.own and c.on for c in clients):
        reasons.append("the engine's key file has no line with the squad's own key")
    if not supervisor:
        reasons.append(
            "the deploy names no supervisor among the engine's clients "
            "(SQUADOPS_ENGINE_SUPERVISOR_CLIENT)"
        )
    elif not any(c.label == supervisor for c in clients):
        reasons.append(
            "the engine's key file has no line for the client that "
            "SQUADOPS_ENGINE_SUPERVISOR_CLIENT names"
        )
    fixed = [c for c in to_refuse(clients, supervisor) if c.on and not c.switchable]
    if fixed:
        reasons.append(
            f"{_lines(fixed)} of the engine's key file can't be switched off "
            "(docs/ops/credential_rotation.md, operator keys)"
        )
    return tuple(reasons)


def to_refuse(clients: Iterable[EngineClient], supervisor: str | None) -> list[EngineClient]:
    """The clients that aren't the squad and aren't the supervisor."""
    return [c for c in clients if not c.own and (supervisor is None or c.label != supervisor)]


def busy_beside(
    campaign: Campaign,
    live: Iterable[Campaign],
    running: Iterable[tuple[str, str | None]],
    *,
    held: bool,
) -> tuple[str, ...]:
    """What else is on the box that a Campaign with a reserved engine can't be launched beside.

    A run outside this Campaign is one, always. Another live Campaign is one only until this one has
    the engine: after that its launches are refused. One in ``launch_blocked`` never is. It has
    nothing running, and two Campaigns that waited for each other would both wait for good."""
    reasons = [f"run {run} is running" for run, owner in running if owner != campaign.campaign_id]
    if not held:
        reasons += [
            f"campaign {c.campaign_id} is {c.state}"
            for c in live
            if c.campaign_id != campaign.campaign_id and c.state is not CampaignState.LAUNCH_BLOCKED
        ]
    return tuple(reasons)


def not_reserved(*reasons: str) -> LaunchVerdict:
    return LaunchVerdict(LaunchRefusal.ENGINE_NOT_RESERVED, reasons)


_WHY = {
    ReadingAt.LAUNCH: "the engine serves this campaign alone, read at a launch",
    ReadingAt.TAKEN_BACK: "the campaign went on, and the engine serves it alone again",
    ReadingAt.CYCLE_ENDED: "the engine's counts, read at a cycle's end",
    ReadingAt.ENGINE_RESTARTED: "the engine started again, and its counts with it",
    ReadingAt.GIVEN_BACK: "the engine answers its other clients again",
}


def reading(
    at: ReadingAt,
    log: Sequence[ControlLogEntry],
    served: Served | None,
    *,
    held: bool,
    asked: int,
    actor: str,
    seen: Served | None = None,
    beside: Collection[str] = (),
    cycle_id: str | None = None,
    unread: str | None = None,
) -> CampaignTransition:
    """One reading's row. ``asked`` is how many of the refusals counted since the last row were the
    runtime's own questions. ``seen`` is the last counts the runtime read, which the sweep reads
    every minute and writes only when they fell: with them, an engine that started again loses the
    record a minute at most. ``beside`` is the runs of other cycles that were running. A reading the
    engine didn't give is a row too, with why (``unread``): a gap in the record says so."""
    before = seen or last_served(log)
    restarted = bool(served and before and served.started_again_since(before))
    return CampaignTransition(
        operation=ControlOperation.ENGINE_READING,
        actor=actor,
        actor_role=LAUNCHER_ROLE,
        reason=_WHY[at] if unread is None else f"the engine's counts couldn't be read: {unread}",
        idempotency_key=f"engine-reading:{len(readings(log)) + 1}",
        next_state=None,
        target=cycle_id,
        binding={
            "at": str(at),
            "held": held,
            "served": asdict(served) if served is not None else None,
            "asked": asked,
            "restarted": restarted,
            **({"last_seen": asdict(before)} if restarted and before else {}),
            "beside": sorted(beside),
            **({"cycle_id": cycle_id} if cycle_id else {}),
            **({"unread": unread} if unread else {}),
        },
    )


@dataclass(frozen=True)
class Reservation:
    """What a Campaign's readings say of the time it had the engine."""

    squad: int = 0
    supervisor: int = 0
    others: int = 0
    #: Refused requests, the runtime's own questions left out.
    refused: int = 0
    #: How many separate times it had the engine: a pause or an escalation ends one.
    times: int = 0
    restarts: int = 0
    unread: int = 0
    #: Cycles that ended while the Campaign didn't have the engine.
    without: tuple[str, ...] = ()
    #: Runs of other cycles a reading found running while the Campaign had the engine.
    beside: tuple[str, ...] = ()
    #: Whether it still has the engine.
    held: bool = False


def reservation(rows: Iterable[Mapping[str, Any]]) -> Reservation:
    """The readings added up, from the control log's rows as the evidence package holds them. Only
    what was served between two readings counts, and only while the Campaign had the engine at the
    first. An engine that started again counts from nothing: its counts before that are the last ones
    seen, and what it served after those and before it stopped is in no count (``restarts``)."""
    totals = dict.fromkeys(("squad", "supervisor", "others", "refused"), 0)
    times = restarts = unread = asked = 0
    without: list[str] = []
    beside: set[str] = set()
    before: Mapping[str, Any] | None = None
    held = False
    for row in rows:
        if (
            row["operation"] != ControlOperation.ENGINE_READING
            or row["outcome"] != ControlOutcome.APPLIED
        ):
            continue
        b = row["binding"]
        served = b.get("served")
        unread += served is None
        if held:
            asked += b["asked"]
            beside |= set(b["beside"])
            restarts += bool(b["restarted"])
            if served is not None and before is not None:
                for name in totals:
                    totals[name] += served[name] - before[name]
                    if b["restarted"]:
                        totals[name] += b["last_seen"][name]
        elif b["held"]:
            times += 1
        if b["at"] == ReadingAt.CYCLE_ENDED and not b["held"]:
            without.append(b["cycle_id"])
        before = served if served is not None else before
        held = bool(b["held"])
    totals["refused"] = max(0, totals["refused"] - asked)
    return Reservation(
        **totals,
        times=times,
        restarts=restarts,
        unread=unread,
        without=tuple(without),
        beside=tuple(sorted(beside)),
        held=held,
    )


def reservation_lines(policy: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """The digest's section on the engine. ``[]`` for a Campaign that didn't ask for it."""
    if not policy.get("engine_reserved"):
        return []
    r = reservation(rows)
    if not r.times:
        return ["- **the campaign asked for the engine to itself and never had it**"]
    lines = [
        f"- replies while the campaign had the engine: {r.squad} to the squad, {r.supervisor} to "
        f"the supervisor, "
        + (f"**{r.others} to somebody else**" if r.others else "none to anybody else"),
        f"- requests refused meanwhile: {r.refused}",
    ]
    if r.times > 1:
        lines.append(
            f"- it had the engine {r.times} times: a pause or an escalation gives it back, and what "
            "was served in between isn't counted here"
        )
    if r.restarts:
        lines.append(
            f"- **the engine started again {r.restarts} time(s) meanwhile:** what it served in the "
            "last minute or so before it stopped is in no count"
        )
    if r.unread:
        lines.append(f"- **{r.unread} reading(s) couldn't be taken**")
    if r.without:
        lines.append(
            "- **ended while the campaign didn't have the engine:** "
            + ", ".join(f"`{c}`" for c in r.without)
        )
    if r.beside:
        lines.append(
            "- **runs of other cycles beside it:** " + ", ".join(f"`{run}`" for run in r.beside)
        )
    if r.held:
        lines.append("- it still has the engine: these counts go on")
    return lines
