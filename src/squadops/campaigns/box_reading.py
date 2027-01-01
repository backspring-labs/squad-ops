"""What the quiet-box check reads (SIP-0109 §9.3; #1802).

``box.py`` decides; this reads. The declared models come from the active deploy record (#1720),
and each engine's resident models from its LLM port's ``list_loaded_models``, with the requests
it is serving where it reports them (``requests_in_flight``, SIP-0111 §5.5). An engine that
cannot report what it holds is read as unreadable, never as empty: an empty listing would read
as a quiet box.

The GPU's compute processes are not read here. The runtime-api container has no GPU device, so
the check is model-only until it is granted one (§24l).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from squadops.campaigns.box import (
    BoxLease,
    EngineReading,
    LaunchVerdict,
    Model,
    Quietness,
    box_quietness,
    launch_verdict,
)
from squadops.campaigns.engine_reservation import (
    LIVE_CAMPAIGN_STATES,
    has_the_engine,
    refused_beside,
    reserves,
)
from squadops.campaigns.engineering_session import EngineeringSession, beside_a_session
from squadops.campaigns.models import Campaign
from squadops.cycles.models import RunStatus
from squadops.ports.llm.provider import LLMCapability


def declared_models(record: Any) -> tuple[Model, ...]:
    """The models the active deploy record declares, with their digests. ``None`` when no deploy
    has been recorded: nothing is declared, so any resident model makes the box loud."""
    if record is None:
        return ()
    return tuple(Model(m.model, m.digest) for m in record.models)


async def read_engines(engines: Mapping[str, Any]) -> tuple[EngineReading, ...]:
    """Each engine's resident models, by name, through its port. Every engine is read, and a
    failure is that engine's reading, not the caller's exception."""

    readings: list[EngineReading] = []
    for name, port in engines.items():
        if not port.supports(LLMCapability.LOADED_MODELS):
            readings.append(EngineReading(name, None, "the engine cannot report loaded models"))
            continue
        try:
            loaded = await port.list_loaded_models()
            # SIP-0111 §5.5: the count is read on the engine's authenticated source, so an engine
            # that refuses the key is unread, never quiet. A busy engine is still quiet (§24cu).
            in_flight = (
                await port.requests_in_flight()
                if port.supports(LLMCapability.REQUESTS_IN_FLIGHT)
                else None
            )
        except Exception as e:  # noqa: BLE001 — an unread engine is a reading, not a crash
            readings.append(EngineReading(name, None, f"{type(e).__name__}: {e}"))
            continue
        readings.append(
            EngineReading(name, tuple(Model(m.name, m.digest) for m in loaded), in_flight=in_flight)
        )
    return tuple(readings)


@dataclass(frozen=True)
class BoxSnapshot:
    """The box as one read saw it: its lease, each engine's reading, and whether it is quiet."""

    lease: BoxLease | None
    readings: tuple[EngineReading, ...]
    quietness: Quietness


class BoxReader:
    """The box as the runtime reads it (§9.3; #1802): its lease, whether it is quiet against the
    active deploy record, and the runs in flight on it. Every launch path asks it, and every
    lease change reads its runs, so the guarantee has one reader."""

    def __init__(
        self,
        *,
        campaigns: Any,
        deploy_registry: Any,
        engines: Mapping[str, Any],
        cycle_registry: Any,
    ) -> None:
        self._campaigns = campaigns
        self._deploy_registry = deploy_registry
        self._engines = dict(engines)
        self._cycles = cycle_registry

    async def snapshot(self) -> BoxSnapshot:
        """The lease read first, then every engine, then the quietness they give."""
        lease = await self._campaigns.box_lease()
        declared = declared_models(await self._deploy_registry.latest())
        readings = await read_engines(self._engines)
        return BoxSnapshot(lease, readings, box_quietness(declared, readings))

    async def verdict(self, campaign_id: str | None) -> LaunchVerdict:
        """Whether a cycle of ``campaign_id`` may launch now, or one outside every campaign
        (``None``): the lease read first, then every engine, then whether another campaign has the
        engine to itself (§24fv).

        For a campaign that asks for the engine to itself, an engineering session is read before all of
        them (§24fx), as the lease is read before the engines: what the box reads beside a session that
        the campaign waits out anyway spends none of its attempts."""
        session = beside_a_session(await self._session_it_waits_for(campaign_id))
        if not session.allowed:
            return session
        snap = await self.snapshot()
        verdict = launch_verdict(snap.lease, snap.quietness, datetime.now(UTC))
        if not verdict.allowed:
            return verdict
        return refused_beside(
            campaign_id,
            await self._campaigns.campaigns_in_state(*LIVE_CAMPAIGN_STATES),
            await self._having_the_engine(),
        )

    async def _session_it_waits_for(self, campaign_id: str | None) -> EngineeringSession | None:
        """§24fx: the open engineering session, for a campaign that asks for the engine to itself. Its
        state is read first, and the session under its lock (``CampaignRegistryPort.engineering_session``
        says why that order). Nobody else's launch reads it."""
        if campaign_id is None:
            return None
        live = await self._campaigns.campaigns_in_state(*LIVE_CAMPAIGN_STATES)
        if not any(reserves(c) for c in live if c.campaign_id == campaign_id):
            return None
        return await self._campaigns.engineering_session()

    async def _having_the_engine(self) -> list[Campaign]:
        """§24fv: a campaign that was paused since its last reading doesn't have it, whether or not
        the sweep has written that down yet."""
        return [
            c
            for c in await self._campaigns.campaigns_read_as_having_the_engine()
            if has_the_engine(await self._campaigns.control_log(c.campaign_id))
        ]

    async def runs_in_flight(self) -> tuple[str, ...]:
        """Every run executing on the box now, by id. A run waiting at a gate or queued to start
        is not in flight: a queued run's start waits on the lease."""
        return tuple(run for run, _ in await self.runs_with_their_campaign())

    async def runs_with_their_campaign(self) -> tuple[tuple[str, str | None], ...]:
        """§24fv: every run executing on the box now, each with its cycle's campaign, ``None``
        outside every one."""
        return await self._runs(RunStatus.RUNNING)

    async def runs_running_or_queued(self) -> tuple[str, ...]:
        """§24dw (#2287): every run executing or queued to start, by id. The operator's lease is
        taken only with none: a queued run would start the moment the lease ended, and the
        operator's acquire says the box is free now. So is a deploy's hold (§24fu)."""
        found = await self._runs(RunStatus.RUNNING, RunStatus.QUEUED)
        return tuple(run for run, _ in found)

    async def _runs(self, *statuses: RunStatus) -> tuple[tuple[str, str | None], ...]:
        """The registry's one answer, so none is missed for where its cycle stands in a list."""
        return tuple(await self._cycles.runs_in_status(statuses))
