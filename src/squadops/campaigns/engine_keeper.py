"""Keeps the engine to a Campaign that asked for it (SIP-0109 §9.3, §24fv; #3541).

``engine_reservation`` decides; this reads the engine and the campaigns, switches the engine's
clients and writes each reading. The runtime does it because it alone knows every Campaign's state.

**Which clients are on is worked out from the campaigns' states, never remembered.** The sweep does
that every minute and each launch does it again, so a restart, a missed event or a client added
meanwhile is put right by the next one. A Campaign that ends or is held gives the others back within
about a minute.

**One Campaign has the engine at a time.** Before anybody is given it, whoever had it and stopped is
written down as having given it back, their counts read first. A Campaign that was paused and went on
before the sweep saw it asks again like any other.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import datetime

from squadops.campaigns import engine_reservation as rules
from squadops.campaigns.box import LaunchVerdict
from squadops.campaigns.engine_reservation import ReadingAt, Served
from squadops.campaigns.engineering_session import beside_a_session
from squadops.campaigns.models import Campaign, CampaignState, ControlLogEntry
from squadops.ports.cycles.campaign_registry import CampaignRegistryPort
from squadops.ports.llm.engine_clients import EngineClientsError, EngineClientsPort

logger = logging.getLogger(__name__)

#: How long one launch waits for the engine to refuse each client it switched off, and to finish what
#: it was already serving them. Past it the launch waits in ``launch_blocked`` and is tried again at
#: the policy's interval, with the clients still off.
SETTLE_S = 30.0
POLL_S = 1.0

#: Every run executing on the box now, each with its cycle's campaign (``None`` outside every one).
Running = Callable[[], Awaitable[tuple[tuple[str, str | None], ...]]]


@dataclass(frozen=True)
class _Seen:
    """The last counts read for a campaign, on its record or not, and how many of the runtime's own
    questions they hold that no row has told yet."""

    served: Served
    asked: int


class EngineKeeper:
    def __init__(
        self,
        *,
        clients: EngineClientsPort,
        supervisor: str | None,
        campaigns: CampaignRegistryPort,
        running: Running,
        actor: str,
        settle_s: float = SETTLE_S,
        poll_s: float = POLL_S,
    ) -> None:
        self._clients = clients
        self._supervisor = supervisor
        self._campaigns = campaigns
        self._running = running
        self._actor = actor
        self._settle_s = settle_s
        self._poll_s = poll_s
        # One switch and one reading at a time: a launch and the sweep share this instance.
        self._lock = asyncio.Lock()
        #: The runtime's own questions the engine has refused since the last reading. It counts
        #: them with everybody's refusals, so each reading says how many were these.
        self._asked = 0
        #: By campaign, while it has the engine. A campaign that has it and isn't here had it before
        #: this process began.
        self._seen: dict[str, _Seen] = {}
        #: Whether the engine was seen to serve nobody but the squad and the supervisor since a
        #: client was last switched off. Unknown to a process that has just begun, so no.
        self._drained = False

    async def ready_for(self, campaign: Campaign) -> LaunchVerdict:
        """Whether the campaign's launch has the engine to itself, taken now when it can be. A
        campaign that didn't ask for it is allowed. The verdict's reasons say everything that
        stands in the way that could be read, and the launch waits in ``launch_blocked``."""
        if not campaign.policy.engine_reserved:
            return LaunchVerdict(None)
        async with self._lock:
            return await self._take(campaign, ReadingAt.LAUNCH)

    async def cycle_ended(self, campaign: Campaign, cycle_id: str) -> None:
        """The reading at a cycle's end, once for each cycle. It never raises: the campaign's next
        step doesn't wait for a count, and a reading that failed is a row that says so."""
        if not campaign.policy.engine_reserved:
            return
        try:
            async with self._lock:
                log = await self._campaigns.control_log(campaign.campaign_id)
                if any(e.target == cycle_id for e in rules.readings(log)):
                    return
                await self._read(
                    campaign,
                    log,
                    ReadingAt.CYCLE_ENDED,
                    held=rules.has_the_engine(log),
                    cycle_id=cycle_id,
                )
        except Exception:
            logger.exception("engine_reading_failed cycle=%s", cycle_id)

    async def settle(self) -> None:
        """The sweep's part. Each campaign that had the engine and stopped gives it back, its counts
        read first. Then the engine's clients are switched to what the campaigns that ask for it now
        need. One that went on after a pause has it again once nothing else is on the box, and what
        the counts show of the one that has it is written down when it is worth a row."""
        async with self._lock:
            owner = await self._who_has_it()
            if self._clients.unsupported is not None:
                return
            asking = [c for c in await self._live() if rules.reserves(c)]
            await self._switch(only=bool(asking))
            for campaign in asking:
                log = await self._campaigns.control_log(campaign.campaign_id)
                if owner is not None and campaign.campaign_id == owner.campaign_id:
                    await self._watch(campaign, log)
                elif rules.readings(log) and campaign.state is not CampaignState.LAUNCH_BLOCKED:
                    verdict = await self._take(campaign, ReadingAt.TAKEN_BACK)
                    if not verdict.allowed:
                        logger.warning(
                            "engine_not_taken_back campaign=%s: %s",
                            campaign.campaign_id,
                            "; ".join(verdict.reasons),
                        )

    async def _who_has_it(self) -> Campaign | None:
        """The one campaign that has the engine now, once every other that was read as having it is
        written down as having given it back. Under the lock.

        Two that both seem to have it can't come from here. Should a record ever say so, the one
        that got it last keeps it, and the other's record says that they had it together."""
        having: list[tuple[datetime, Campaign, list[ControlLogEntry]]] = []
        for campaign in await self._campaigns.campaigns_read_as_having_the_engine():
            log = await self._campaigns.control_log(campaign.campaign_id)
            since = rules.has_had_it_since(log)
            if since is not None:
                having.append((since, campaign, log))
            else:
                await self._read(campaign, log, ReadingAt.GIVEN_BACK, held=False)
        having.sort(key=lambda had: (had[0], had[1].campaign_id))
        for _, campaign, log in having[:-1]:
            logger.error("engine_had_by_two_campaigns campaign=%s", campaign.campaign_id)
            await self._read(campaign, log, ReadingAt.GIVEN_BACK, held=False, overlap=True)
        return having[-1][1] if having else None

    async def _live(self) -> list[Campaign]:
        return await self._campaigns.campaigns_in_state(*rules.LIVE_CAMPAIGN_STATES)

    async def _take(self, campaign: Campaign, at: ReadingAt) -> LaunchVerdict:
        """The engine to this campaign alone, or why not. Under the lock."""
        if (why := self._clients.unsupported) is not None:
            return rules.not_reserved(why)
        owner = await self._who_has_it()
        held = owner is not None and owner.campaign_id == campaign.campaign_id
        if owner is not None and not held:
            return rules.refused_beside(campaign.campaign_id, (), (owner,))
        log = await self._campaigns.control_log(campaign.campaign_id)
        # §24fx: after the log is read, and before the check that ends this. A session that was let in
        # while the campaign was stopped is found here, and a stop from here on is found there.
        session = beside_a_session(await self._campaigns.engineering_session())
        if not session.allowed:
            return session
        try:
            reasons = rules.unready(await self._clients.clients(), self._supervisor)
            reasons += rules.busy_beside(
                campaign, await self._live(), await self._running(), held=held
            )
            if reasons:
                return rules.not_reserved(*reasons)
            await self._switch(only=True)
            # An engine that was seen to serve this campaign alone since the last switch isn't asked
            # to finish again: what it serves now is the squad's or the supervisor's own.
            if waits := await self._alone(self._settle_s, finished=not (held and self._drained)):
                return rules.not_reserved(*waits)
        except EngineClientsError as e:
            return rules.not_reserved(f"the engine's clients couldn't be read or switched: {e}")
        # A launch that this one repeats has its reading already. What the checks took still counts.
        read_already = held and rules.readings(log)[-1].binding["at"] == ReadingAt.LAUNCH
        if not read_already and not await self._read(campaign, log, at, held=True):
            return rules.not_reserved("the engine's counts couldn't be read")
        if not rules.has_the_engine(await self._campaigns.control_log(campaign.campaign_id)):
            return rules.not_reserved("the campaign was stopped while the engine was made ready")
        return LaunchVerdict(None)

    async def _switch(self, *, only: bool) -> None:
        """The squad and the supervisor alone, or everybody. With no supervisor named, nobody but
        the squad is answered: a campaign that asks waits for one to be named.

        A key taken away doesn't end what the engine is already serving, whoever takes it, a launch
        or the sweep. So from any switch on, the engine is asked again whether it has finished."""
        labels: Collection[str] | None = None
        if only:
            labels = (self._supervisor,) if self._supervisor else ()
            others = rules.to_refuse(await self._clients.clients(), self._supervisor)
            self._drained = self._drained and not any(c.on for c in others)
        if changed := await self._clients.answer_only(labels):
            logger.info(
                "engine_clients_switched to=%s lines=%s",
                "the squad and the supervisor" if only else "everybody",
                ",".join(map(str, changed)),
            )

    async def _alone(self, wait_s: float, *, finished: bool) -> tuple[str, ...]:
        """What keeps the engine from serving the squad and the supervisor alone, when the wait is
        over: ``()`` for nothing. ``finished`` asks that it serve no request at all. It doesn't say
        whose one is, so the supervisor's own is waited for too."""
        if still := await self._still_answered(wait_s):
            return still
        if finished:
            if serving := await self._still_serving(wait_s):
                return (serving,)
            self._drained = True
        return ()

    async def _still_answered(self, wait_s: float) -> tuple[str, ...]:
        """Each switched-off client the engine still answers when the wait is over."""
        waiting = [c.line for c in rules.to_refuse(await self._clients.clients(), self._supervisor)]
        ends = asyncio.get_running_loop().time() + wait_s
        while True:
            left = []
            for line in waiting:
                if await self._clients.refused(line):
                    self._asked += 1
                else:
                    left.append(line)
            if not left:
                return ()
            if asyncio.get_running_loop().time() >= ends:
                return tuple(
                    f"the engine still answers the client on line {n} of its key file, which was "
                    "switched off"
                    for n in left
                )
            waiting = left
            await asyncio.sleep(self._poll_s)

    async def _still_serving(self, wait_s: float) -> str | None:
        """What the engine is still serving when the wait is over: a reply that began before its
        client was switched off runs to its end."""
        ends = asyncio.get_running_loop().time() + wait_s
        while in_flight := (await self._clients.counts()).in_flight:
            if asyncio.get_running_loop().time() >= ends:
                return f"the engine is still serving {in_flight} request(s) that began earlier"
            await asyncio.sleep(self._poll_s)
        return None

    async def _watch(self, campaign: Campaign, log: list[ControlLogEntry]) -> None:
        """The sweep's reading of the campaign that has the engine. It is written when the engine or
        the runtime has started again since the last, and the first time the engine is seen to have
        served somebody else: kept in this process alone, that would be lost with it."""
        try:
            served = await self._served()
        except EngineClientsError as e:
            logger.warning("engine_counts_unread campaign=%s: %s", campaign.campaign_id, e)
            return
        seen = self._seen.get(campaign.campaign_id)
        before = seen.served if seen else rules.last_served(log)
        recorded = rules.last_served(log)
        at = None
        if before is not None and served.started_again_since(before):
            at = ReadingAt.ENGINE_RESTARTED
        elif seen is None:
            at = ReadingAt.WATCHED_AGAIN
        elif (
            recorded is not None
            and served.others > recorded.others
            and not rules.told_of_somebody_else(log)
        ):
            at = ReadingAt.SOMEBODY_ELSE
        if at is not None:
            await self._write(campaign, log, at, served, held=True)
        self._seen[campaign.campaign_id] = _Seen(served, self._asked)

    async def _served(self) -> Served:
        """The counts now. The engine is asked first whether it has finished with a client that was
        switched off, when that isn't known, so that a row can say it."""
        if not self._drained:
            try:
                await self._alone(0, finished=True)
            except EngineClientsError as e:
                logger.warning("engine_not_seen_to_finish: %s", e)
        clients = await self._clients.clients()
        return Served.of(await self._clients.counts(), clients, self._supervisor)

    async def _read(
        self,
        campaign: Campaign,
        log: list[ControlLogEntry],
        at: ReadingAt,
        *,
        held: bool,
        cycle_id: str | None = None,
        overlap: bool = False,
    ) -> bool:
        """Write one reading. ``False`` when the engine gave none: a launch isn't allowed without
        one, and every other reading is then a row that says why, with the last counts seen."""
        served, unread = None, None
        try:
            served = await self._served()
        except EngineClientsError as e:
            if at in (ReadingAt.LAUNCH, ReadingAt.TAKEN_BACK):
                logger.warning("engine_counts_unread campaign=%s: %s", campaign.campaign_id, e)
                return False
            unread = str(e)
        await self._write(
            campaign, log, at, served, held=held, cycle_id=cycle_id, unread=unread, overlap=overlap
        )
        if held and served is not None:
            self._seen[campaign.campaign_id] = _Seen(served, 0)
        return True

    async def _write(
        self,
        campaign: Campaign,
        log: list[ControlLogEntry],
        at: ReadingAt,
        served: Served | None,
        *,
        held: bool,
        cycle_id: str | None = None,
        unread: str | None = None,
        overlap: bool = False,
    ) -> None:
        beside = [r for r, owner in await self._running() if owner != campaign.campaign_id]
        seen = self._seen.get(campaign.campaign_id)
        asked = self._asked if served is not None else seen.asked if seen else 0
        await self._campaigns.transition(
            campaign.campaign_id,
            rules.reading(
                at,
                log,
                served,
                held=held,
                asked=asked,
                actor=self._actor,
                seen=seen.served if seen else None,
                beside=beside,
                cycle_id=cycle_id,
                unread=unread,
                draining=not self._drained,
                unwatched=seen is None and rules.read_as_held(log),
                overlap=overlap,
            ),
        )
        self._asked -= asked
        if seen is not None:
            self._seen[campaign.campaign_id] = _Seen(seen.served, 0)
        before = rules.last_served(log)
        now = served or (seen.served if seen else None)
        if rules.read_as_held(log) and before and now and now.others > before.others:
            logger.warning(
                "engine_served_another_client campaign=%s replies=%d",
                campaign.campaign_id,
                now.others - before.others,
            )
