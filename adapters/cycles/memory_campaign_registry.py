"""Campaigns in memory (SIP-0109 §16): the test and no-database twin of the Postgres adapter.

Each operation computes everything it writes first, then commits it in one step with no await
between the writes, under one lock — the in-memory form of the Postgres adapter's transaction.
Every rule is ``squadops.campaigns.lifecycle``'s; this adapter only stores.
"""

from __future__ import annotations

import asyncio
import copy
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from squadops.campaigns import box, deploy_hold, lifecycle
from squadops.campaigns import engineering_session as session_rules
from squadops.campaigns.box import BoxLease
from squadops.campaigns.close_contribution import closing_binding
from squadops.campaigns.engine_reservation import read_as_held, reserves
from squadops.campaigns.models import (
    Campaign,
    CampaignDefinition,
    CampaignNotFoundError,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperationRefused,
    ControlOutcome,
    LaunchIntent,
    LaunchIntentNotFoundError,
    LaunchIntentState,
    RefusalReason,
    TransitionResult,
)
from squadops.ports.cycles.campaign_registry import CampaignRegistryPort


def _now() -> datetime:
    return datetime.now(UTC)


class MemoryCampaignRegistry(CampaignRegistryPort):
    def __init__(self) -> None:
        self._campaigns: dict[str, Campaign] = {}
        self._log: dict[str, list[ControlLogEntry]] = {}
        self._intents: dict[str, LaunchIntent] = {}
        self._lease: BoxLease | None = None
        self._operator_log: list[box.OperatorLeaseEntry] = []
        self._deploy_hold_log: list[deploy_hold.DeployHoldEntry] = []
        self._session_log: list[session_rules.EngineeringSessionEntry] = []
        self._lock = asyncio.Lock()
        #: ``transitions_held``'s, per Project. Apart from ``_lock``, which the body's reads take.
        self._held: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    # --- reads ---

    async def get_campaign(self, campaign_id: str) -> Campaign:
        return copy.deepcopy(self._campaign(campaign_id))

    async def list_campaigns(
        self, project_id: str, *, limit: int | None = None, offset: int = 0
    ) -> list[Campaign]:
        found = [c for c in self._campaigns.values() if c.project_id == project_id]
        found.sort(key=lambda c: c.campaign_id)
        found.sort(key=lambda c: c.created_at, reverse=True)
        page = found[offset:] if limit is None else found[offset : offset + limit]
        return copy.deepcopy(page)

    async def campaigns_in_state(self, *states: CampaignState) -> list[Campaign]:
        found = [c for c in self._campaigns.values() if c.state in states]
        found.sort(key=lambda c: c.created_at)
        return copy.deepcopy(found)

    async def campaigns_read_as_having_the_engine(self) -> list[Campaign]:
        found = [c for c in self._campaigns.values() if read_as_held(self._log[c.campaign_id])]
        found.sort(key=lambda c: c.created_at)
        return copy.deepcopy(found)

    async def control_log(self, campaign_id: str) -> list[ControlLogEntry]:
        self._campaign(campaign_id)
        return copy.deepcopy(self._log[campaign_id])

    async def box_lease(self) -> BoxLease | None:
        return self._lease

    async def operator_lease_log(self, *, limit: int = 50) -> list[box.OperatorLeaseEntry]:
        return list(reversed(self._operator_log))[:limit]

    async def change_operator_lease(
        self, change: box.OperatorLeaseChange, *, runs_in_flight: tuple[str, ...]
    ) -> box.OperatorLeaseResult:
        async with self._lock:
            now = _now()
            prior = next(
                (e for e in self._operator_log if e.idempotency_key == change.idempotency_key),
                None,
            )
            if prior is not None:
                if not box.replays(prior, change):
                    raise box.OperatorLeaseRefused(
                        box.operator_lease_entry(
                            change, 0, now, box.OperatorLeaseRefusal.CONFLICTING_IDEMPOTENCY_KEY
                        )
                    )
                if prior.refusal is not None:
                    raise box.OperatorLeaseRefused(prior)
                return box.OperatorLeaseResult(prior, True, self._lease)
            live = tuple((c.campaign_id, c.state) for c in self._campaigns.values())
            refusal, reasons = box.operator_lease_refusal(
                change, self._lease, now, runs_in_flight=runs_in_flight, live_campaigns=live
            )
            entry = box.operator_lease_entry(
                change, len(self._operator_log) + 1, now, refusal, reasons
            )
            self._operator_log.append(entry)
            if refusal is not None:
                raise box.OperatorLeaseRefused(entry)
            self._lease = box.operator_leased(change, self._lease, now)
            return box.OperatorLeaseResult(entry, False, self._lease)

    async def deploy_hold_log(self, *, limit: int = 50) -> list[deploy_hold.DeployHoldEntry]:
        return list(reversed(self._deploy_hold_log))[:limit]

    async def change_deploy_hold(
        self, change: deploy_hold.DeployHoldChange, *, runs_in_flight: tuple[str, ...]
    ) -> deploy_hold.DeployHoldResult:
        async with self._lock:
            now = _now()
            prior = next(
                (e for e in self._deploy_hold_log if e.idempotency_key == change.idempotency_key),
                None,
            )
            replay = deploy_hold.replayed(prior, change, self._lease, now)
            if replay is not None:
                return replay
            live = tuple((c.campaign_id, c.state) for c in self._campaigns.values())
            refusal, reasons = deploy_hold.deploy_hold_refusal(
                change, self._lease, now, runs_in_flight=runs_in_flight, live_campaigns=live
            )
            lease = deploy_hold.deploy_held(change, self._lease, now, refusal)
            entry = deploy_hold.deploy_hold_entry(
                change, len(self._deploy_hold_log) + 1, now, refusal, reasons, lease=lease
            )
            self._deploy_hold_log.append(entry)
            if lease is not None:
                self._lease = lease
            if refusal is not None:
                raise deploy_hold.DeployHoldRefused(entry)
            return deploy_hold.DeployHoldResult(entry, False, self._lease)

    async def engineering_session_log(
        self, *, limit: int = 50
    ) -> list[session_rules.EngineeringSessionEntry]:
        return list(reversed(self._session_log))[:limit]

    async def engineering_session(self) -> session_rules.EngineeringSession | None:
        async with self._lock:
            return self._open_session(_now())

    def _open_session(self, now: datetime) -> session_rules.EngineeringSession | None:
        applied = [e for e in self._session_log if e.outcome is ControlOutcome.APPLIED]
        return session_rules.open_session(applied[-1] if applied else None, now)

    async def change_engineering_session(
        self, change: session_rules.EngineeringSessionChange
    ) -> session_rules.EngineeringSessionResult:
        async with self._lock:
            now = _now()
            current = self._open_session(now)
            prior = next(
                (e for e in self._session_log if e.idempotency_key == change.idempotency_key), None
            )
            opened = next(
                (
                    e
                    for e in self._session_log
                    if e.session_id == change.session_id
                    and e.operation is session_rules.EngineeringSessionOperation.OPEN
                    and e.outcome is ControlOutcome.APPLIED
                ),
                None,
            )
            replay = session_rules.replayed(prior, change, current, opened, now)
            if replay is not None:
                return replay
            refusal, reasons = session_rules.session_refusal(
                change,
                current,
                opened,
                now,
                lease=self._lease,
                reserving=[c for c in self._campaigns.values() if reserves(c)],
            )
            entry = session_rules.session_entry(
                change, len(self._session_log) + 1, now, refusal, reasons
            )
            self._session_log.append(entry)
            if refusal is not None:
                raise session_rules.EngineeringSessionRefused(entry)
            return session_rules.EngineeringSessionResult(
                entry, False, session_rules.open_session(entry, now)
            )

    async def pending_launch_intents(self) -> list[LaunchIntent]:
        pending = [
            i
            for i in self._intents.values()
            if i.state is LaunchIntentState.PENDING
            and self._campaigns[i.campaign_id].state is not CampaignState.COMPLETED
        ]
        pending.sort(key=lambda i: i.created_at)
        return copy.deepcopy(pending)

    async def launch_intents(self, campaign_id: str) -> list[LaunchIntent]:
        self._campaign(campaign_id)
        found = [i for i in self._intents.values() if i.campaign_id == campaign_id]
        found.sort(key=lambda i: i.created_at)
        return copy.deepcopy(found)

    async def get_launch_intent(self, launch_id: str) -> LaunchIntent:
        return copy.deepcopy(self._intent(launch_id))

    # --- control operations ---

    async def create_campaign(
        self,
        campaign: Campaign,
        *,
        actor: str,
        actor_role: str,
        reason: str,
        idempotency_key: str,
        definition: CampaignDefinition | None = None,
    ) -> TransitionResult:
        async with self._lock:
            now = _now()
            entry = lifecycle.creation_entry(
                campaign,
                actor=actor,
                actor_role=actor_role,
                reason=reason,
                idempotency_key=idempotency_key,
                definition=definition,
                entry_id=lifecycle.new_entry_id(),
                committed_at=now,
            )
            if campaign.campaign_id in self._campaigns:
                recorded = self._log[campaign.campaign_id][0]
                lifecycle.require_creation_replay(recorded, entry)
                return TransitionResult(
                    entry=copy.deepcopy(recorded),
                    campaign=copy.deepcopy(self._campaigns[campaign.campaign_id]),
                    intent=None,
                    replayed=True,
                )
            self._campaigns[campaign.campaign_id] = copy.deepcopy(campaign)
            self._log[campaign.campaign_id] = [entry]
            return TransitionResult(
                entry=copy.deepcopy(entry),
                campaign=copy.deepcopy(campaign),
                intent=None,
                replayed=False,
            )

    async def transition(
        self, campaign_id: str, transition: CampaignTransition
    ) -> TransitionResult:
        if transition.operation.changes_the_lease:
            raise ValueError(f"{transition.operation} is committed by change_box_lease")
        async with self._held[self._campaign(campaign_id).project_id], self._lock:
            return self._commit(campaign_id, transition, marks=None)

    @asynccontextmanager
    async def transitions_held(self, project_id: str) -> AsyncIterator[None]:
        async with self._held[project_id]:
            yield

    async def change_box_lease(
        self, campaign_id: str, transition: CampaignTransition, *, runs_in_flight: tuple[str, ...]
    ) -> TransitionResult:
        if not transition.operation.changes_the_lease:
            raise ValueError(f"{transition.operation} does not change the box lease")
        async with self._lock:
            return self._commit(
                campaign_id, transition, marks=None, runs_in_flight=tuple(runs_in_flight)
            )

    async def refuse(
        self, campaign_id: str, transition: CampaignTransition, refusal: RefusalReason
    ) -> ControlLogEntry:
        async with self._lock:
            campaign = self._campaign(campaign_id)
            entry = lifecycle.control_log_entry(
                campaign,
                transition,
                entry_id=lifecycle.new_entry_id(),
                seq=len(self._log[campaign_id]) + 1,
                committed_at=_now(),
                refusal=refusal,
                launch_id=None,
            )
            self._log[campaign_id].append(entry)
            return copy.deepcopy(entry)

    async def mark_launch_intent_launched(
        self, launch_id: str, cycle_id: str, *, actor: str
    ) -> TransitionResult:
        async with self._lock:
            intent = self._intent(launch_id)
            transition = lifecycle.mark_launched_transition(intent, cycle_id, actor=actor)
            return self._commit(intent.campaign_id, transition, marks=(intent, cycle_id))

    # --- internals ---

    def _campaign(self, campaign_id: str) -> Campaign:
        try:
            return self._campaigns[campaign_id]
        except KeyError:
            raise CampaignNotFoundError(f"Campaign not found: {campaign_id}") from None

    def _intent(self, launch_id: str) -> LaunchIntent:
        try:
            return self._intents[launch_id]
        except KeyError:
            raise LaunchIntentNotFoundError(f"Launch intent not found: {launch_id}") from None

    def _applied_with_key(self, campaign_id: str, key: str) -> ControlLogEntry | None:
        for entry in self._log[campaign_id]:
            if entry.outcome is ControlOutcome.APPLIED and entry.idempotency_key == key:
                return entry
        return None

    def _commit(
        self,
        campaign_id: str,
        transition: CampaignTransition,
        *,
        marks: tuple[LaunchIntent, str] | None,
        runs_in_flight: tuple[str, ...] | None = None,
    ) -> TransitionResult:
        campaign = self._campaign(campaign_id)
        recorded = self._applied_with_key(campaign_id, transition.idempotency_key)
        verdict = lifecycle.adjudicate(
            campaign,
            transition,
            recorded,
            last_moved=lifecycle.last_move(self._log[campaign_id]),
        )
        if verdict.replay is not None:
            intent_id = verdict.replay.launch_id
            return TransitionResult(
                entry=copy.deepcopy(verdict.replay),
                campaign=copy.deepcopy(campaign),
                intent=copy.deepcopy(self._intents[intent_id]) if intent_id else None,
                replayed=True,
            )

        now = _now()
        entry_id = lifecycle.new_entry_id()
        seq = len(self._log[campaign_id]) + 1
        refusal = verdict.refusal
        superseded = (
            self._intents.get(transition.supersedes) if transition.supersedes is not None else None
        )
        if refusal is None:
            refusal = lifecycle.supersession_refusal(campaign, transition, superseded)
        lease = None
        if refusal is None and transition.operation.changes_the_lease:
            held_by = str(transition.binding["held_by"])
            refusal = box.lease_refusal(
                transition.operation, self._lease, campaign, held_by, now, runs_in_flight or ()
            )
            if refusal is None:
                lease = box.leased(
                    transition.operation, self._lease, campaign_id, transition.binding, now
                )
        if refusal is not None:
            entry = lifecycle.control_log_entry(
                campaign,
                transition,
                entry_id=entry_id,
                seq=seq,
                committed_at=now,
                refusal=refusal,
                launch_id=None,
            )
            self._log[campaign_id].append(entry)
            raise ControlOperationRefused(copy.deepcopy(entry))

        if marks is not None:
            intent = lifecycle.launched_intent(marks[0], marks[1], now)
        else:
            intent = lifecycle.new_launch_intent(campaign_id, transition, entry_id, now)
        entry = lifecycle.control_log_entry(
            campaign,
            transition,
            entry_id=entry_id,
            seq=seq,
            committed_at=now,
            refusal=None,
            launch_id=intent.launch_id if intent is not None else None,
            derived=closing_binding(
                transition,
                self._log[campaign_id],
                [i for i in self._intents.values() if i.campaign_id == campaign_id],
            ),
        )
        updated = lifecycle.applied_campaign(campaign, transition, now)

        # The commit: every write together, nothing awaited between them.
        self._campaigns[campaign_id] = copy.deepcopy(updated)
        self._log[campaign_id].append(entry)
        if intent is not None:
            self._intents[intent.launch_id] = copy.deepcopy(intent)
        if superseded is not None:
            self._intents[superseded.launch_id] = lifecycle.superseded_intent(superseded)
        if lease is not None:
            self._lease = lease
        return TransitionResult(
            entry=copy.deepcopy(entry),
            campaign=copy.deepcopy(updated),
            intent=copy.deepcopy(intent),
            replayed=False,
        )
