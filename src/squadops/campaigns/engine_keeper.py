"""Keeps the engine to a Campaign that asked for it (SIP-0109 §9.3, §24fv; #3541).

``engine_reservation`` decides; this reads the engine and the campaigns, switches the engine's
clients and writes each reading. The runtime does it because it alone knows every Campaign's state.

**Which clients are on is worked out from the campaigns' states, never remembered.** The sweep does
that every minute and each launch does it again, so a restart, a missed event or a client added
meanwhile is put right by the next one. A Campaign that ends or is held gives the others back within
about a minute.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection

from squadops.campaigns import engine_reservation as rules
from squadops.campaigns.box import LaunchVerdict
from squadops.campaigns.engine_reservation import ReadingAt, Served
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
        #: The last counts read, for a record or not. ``None`` until this process has read some.
        self._seen: Served | None = None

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
        """The sweep's part. Each campaign that has the engine and is no longer live gives it back,
        its counts read first. Then the engine's clients are switched to what the campaigns that
        ask for it now need. One that went on after a pause has it again once nothing else is on the
        box, and an engine that started again is written down."""
        async with self._lock:
            asking = [c for c in await self._live() if rules.reserves(c)]
            holding = await self._campaigns.campaigns_having_the_engine()
            for campaign in holding:
                if not rules.reserves(campaign):
                    log = await self._campaigns.control_log(campaign.campaign_id)
                    await self._read(campaign, log, ReadingAt.GIVEN_BACK, held=False)
            if self._clients.unsupported is not None:
                return
            await self._switch(only=bool(asking))
            has_it = {c.campaign_id for c in holding}
            for campaign in asking:
                log = await self._campaigns.control_log(campaign.campaign_id)
                if campaign.campaign_id in has_it:
                    await self._note_a_restart(campaign, log)
                elif rules.readings(log) and campaign.state is not CampaignState.LAUNCH_BLOCKED:
                    verdict = await self._take(campaign, ReadingAt.TAKEN_BACK)
                    if not verdict.allowed:
                        logger.warning(
                            "engine_not_taken_back campaign=%s: %s",
                            campaign.campaign_id,
                            "; ".join(verdict.reasons),
                        )

    async def _live(self) -> list[Campaign]:
        return await self._campaigns.campaigns_in_state(*rules.LIVE_CAMPAIGN_STATES)

    async def _take(self, campaign: Campaign, at: ReadingAt) -> LaunchVerdict:
        """The engine to this campaign alone, or why not. Under the lock."""
        if (why := self._clients.unsupported) is not None:
            return rules.not_reserved(why)
        log = await self._campaigns.control_log(campaign.campaign_id)
        held = rules.has_the_engine(log)
        try:
            reasons = rules.unready(await self._clients.clients(), self._supervisor)
            reasons += rules.busy_beside(
                campaign, await self._live(), await self._running(), held=held
            )
            if reasons:
                return rules.not_reserved(*reasons)
            await self._switch(only=True)
            if still := await self._still_answered():
                return rules.not_reserved(*still)
            # Only a request that began before the switch can still be somebody else's, so an
            # engine this campaign already has isn't asked again: it may be serving the supervisor.
            if not held and (serving := await self._still_serving()):
                return rules.not_reserved(serving)
        except EngineClientsError as e:
            return rules.not_reserved(f"the engine's clients couldn't be read or switched: {e}")
        rows = rules.readings(log)
        if held and rows[-1].binding["at"] == ReadingAt.LAUNCH:
            return LaunchVerdict(None)  # The launch this one repeats has been read already.
        if not await self._read(campaign, log, at, held=True):
            return rules.not_reserved("the engine's counts couldn't be read")
        return LaunchVerdict(None)

    async def _switch(self, *, only: bool) -> None:
        """The squad and the supervisor alone, or everybody. With no supervisor named, nobody but
        the squad is answered: a campaign that asks waits for one to be named."""
        labels: Collection[str] | None = None
        if only:
            labels = (self._supervisor,) if self._supervisor else ()
        if changed := await self._clients.answer_only(labels):
            logger.info(
                "engine_clients_switched to=%s lines=%s",
                "the squad and the supervisor" if only else "everybody",
                ",".join(map(str, changed)),
            )

    async def _still_answered(self) -> tuple[str, ...]:
        """Each switched-off client the engine still answers when the wait is over."""
        waiting = [c.line for c in rules.to_refuse(await self._clients.clients(), self._supervisor)]
        ends = asyncio.get_running_loop().time() + self._settle_s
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

    async def _still_serving(self) -> str | None:
        """What the engine is still serving when the wait is over: a reply that began before its
        client was switched off runs to its end."""
        ends = asyncio.get_running_loop().time() + self._settle_s
        while in_flight := (await self._clients.counts()).in_flight:
            if asyncio.get_running_loop().time() >= ends:
                return f"the engine is still serving {in_flight} request(s) that began earlier"
            await asyncio.sleep(self._poll_s)
        return None

    async def _note_a_restart(self, campaign: Campaign, log: list[ControlLogEntry]) -> None:
        """The sweep's reading: written only when the engine has started again since the last."""
        before = self._seen or rules.last_served(log)
        try:
            served = await self._served()
        except EngineClientsError as e:
            logger.warning("engine_counts_unread campaign=%s: %s", campaign.campaign_id, e)
            return
        if before is not None and served.started_again_since(before):
            await self._write(
                campaign, log, ReadingAt.ENGINE_RESTARTED, served, held=True, seen=before
            )
        self._seen = served

    async def _served(self) -> Served:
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
    ) -> bool:
        """Write one reading. ``False`` when the engine gave none: a launch isn't allowed without
        one, and every other reading is then a row that says why."""
        before, served, unread = self._seen, None, None
        try:
            served = await self._served()
        except EngineClientsError as e:
            if at in (ReadingAt.LAUNCH, ReadingAt.TAKEN_BACK):
                logger.warning("engine_counts_unread campaign=%s: %s", campaign.campaign_id, e)
                return False
            unread = str(e)
        await self._write(
            campaign, log, at, served, held=held, seen=before, cycle_id=cycle_id, unread=unread
        )
        # What the engine counts while no campaign has it is nobody's to compare with.
        self._seen = (served or before) if held else None
        return True

    async def _write(
        self,
        campaign: Campaign,
        log: list[ControlLogEntry],
        at: ReadingAt,
        served: Served | None,
        *,
        held: bool,
        seen: Served | None,
        cycle_id: str | None = None,
        unread: str | None = None,
    ) -> None:
        beside = [r for r, owner in await self._running() if owner != campaign.campaign_id]
        await self._campaigns.transition(
            campaign.campaign_id,
            rules.reading(
                at,
                log,
                served,
                held=held,
                asked=self._asked if served is not None else 0,
                actor=self._actor,
                seen=seen,
                beside=beside,
                cycle_id=cycle_id,
                unread=unread,
            ),
        )
        if served is not None:
            self._asked = 0
            before = rules.last_served(log)
            if held and before is not None and served.others > before.others:
                logger.warning(
                    "engine_served_another_client campaign=%s replies=%d",
                    campaign.campaign_id,
                    served.others - before.others,
                )
