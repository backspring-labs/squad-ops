"""Campaigns in Postgres (SIP-0109 §16, #1799), over the runtime's one pool (#577).

Each control operation runs in one transaction that holds the campaign's row lock, so its state
change, its control-log row and any launch intent commit together or not at all, and operations
on one campaign serialize (§13). A refusal's row commits before the refusal is raised. Every rule
is ``squadops.campaigns.lifecycle``'s; this adapter only stores.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import asyncpg

from squadops.campaigns import box, deploy_hold, lifecycle
from squadops.campaigns import engineering_session as session_rules
from squadops.campaigns.box import BoxLease, LeaseHolder
from squadops.campaigns.close_contribution import closing_binding
from squadops.campaigns.engine_reservation import LIVE_CAMPAIGN_STATES, reserves
from squadops.campaigns.models import (
    AcceptedTree,
    Campaign,
    CampaignDefinition,
    CampaignGoals,
    CampaignNotFoundError,
    CampaignObjective,
    CampaignOutcome,
    CampaignPolicy,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperation,
    ControlOperationRefused,
    ControlOutcome,
    CycleKind,
    LaunchIntent,
    LaunchIntentNotFoundError,
    LaunchIntentState,
    ProposalBinding,
    RefusalReason,
    SubmittedProposal,
    TransitionResult,
    WorkClass,
)
from squadops.ports.cycles.campaign_registry import CampaignRegistryPort

_CAMPAIGN_COLUMNS = (
    "campaign_id, project_id, objective, policy, state, outcome, created_at, created_by, "
    "updated_at, accepted_identity, accepted_cycle_id, accepted_calibration_record_id, "
    "accepted_commit, proposal"
)
_ENTRY_COLUMNS = (
    "entry_id, campaign_id, seq, operation, actor, actor_role, reason, target, idempotency_key, "
    "request_hash, binding, outcome, refusal, prior_state, next_state, committed_at, launch_id"
)
_INTENT_COLUMNS = (
    "launch_id, campaign_id, decision_entry_id, cycle_kind, cycle_request, state, created_at, "
    "cycle_id, launched_at"
)


def _now() -> datetime:
    return datetime.now(UTC)


def _placeholders(columns: str) -> str:
    return ",".join(f"${i}" for i in range(1, len(columns.split(",")) + 1))


class PostgresCampaignRegistry(CampaignRegistryPort):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    # --- reads ---

    async def get_campaign(self, campaign_id: str) -> Campaign:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_CAMPAIGN_COLUMNS} FROM campaigns WHERE campaign_id = $1", campaign_id
            )
        if row is None:
            raise CampaignNotFoundError(f"Campaign not found: {campaign_id}")
        return _row_to_campaign(row)

    async def list_campaigns(
        self, project_id: str, *, limit: int | None = None, offset: int = 0
    ) -> list[Campaign]:
        # LIMIT NULL is no limit; the id breaks a tie in created_at, so a page is stable.
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_CAMPAIGN_COLUMNS} FROM campaigns WHERE project_id = $1 "
                "ORDER BY created_at DESC, campaign_id LIMIT $2 OFFSET $3",
                project_id,
                limit,
                offset,
            )
        return [_row_to_campaign(r) for r in rows]

    async def campaigns_in_state(self, *states: CampaignState) -> list[Campaign]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_CAMPAIGN_COLUMNS} FROM campaigns WHERE state = ANY($1::text[]) "
                "ORDER BY created_at",
                [s.value for s in states],
            )
        return [_row_to_campaign(r) for r in rows]

    async def campaigns_read_as_having_the_engine(self) -> list[Campaign]:
        # ``engine_reservation.read_as_held``, asked of the table.
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_CAMPAIGN_COLUMNS} FROM campaigns WHERE campaign_id IN ("
                "SELECT campaign_id FROM ("
                "SELECT DISTINCT ON (campaign_id) campaign_id, binding FROM campaign_control_log "
                "WHERE operation = $1 AND outcome = 'applied' ORDER BY campaign_id, seq DESC"
                ") last_reading WHERE binding->>'held' = 'true') ORDER BY created_at",
                ControlOperation.ENGINE_READING.value,
            )
        return [_row_to_campaign(r) for r in rows]

    async def control_log(self, campaign_id: str) -> list[ControlLogEntry]:
        async with self._pool.acquire() as conn:
            exists = await conn.fetchval(
                "SELECT 1 FROM campaigns WHERE campaign_id = $1", campaign_id
            )
            if not exists:
                raise CampaignNotFoundError(f"Campaign not found: {campaign_id}")
            rows = await conn.fetch(
                f"SELECT {_ENTRY_COLUMNS} FROM campaign_control_log WHERE campaign_id = $1 "
                "ORDER BY seq",
                campaign_id,
            )
        return [_row_to_entry(r) for r in rows]

    async def box_lease(self) -> BoxLease | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_LEASE_COLUMNS} FROM box_lease WHERE box_id = 'box'"
            )
        return _row_to_lease(row) if row else None

    async def pending_launch_intents(self) -> list[LaunchIntent]:
        columns = ", ".join(f"i.{c.strip()}" for c in _INTENT_COLUMNS.split(","))
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {columns} FROM campaign_launch_intents i "
                "JOIN campaigns c ON c.campaign_id = i.campaign_id "
                "WHERE i.state = 'pending' AND c.state <> 'completed' "
                "ORDER BY i.created_at, i.launch_id"
            )
        return [_row_to_intent(r) for r in rows]

    async def launch_intents(self, campaign_id: str) -> list[LaunchIntent]:
        async with self._pool.acquire() as conn:
            exists = await conn.fetchval(
                "SELECT 1 FROM campaigns WHERE campaign_id = $1", campaign_id
            )
            if not exists:
                raise CampaignNotFoundError(f"Campaign not found: {campaign_id}")
            rows = await conn.fetch(
                f"SELECT {_INTENT_COLUMNS} FROM campaign_launch_intents WHERE campaign_id = $1 "
                "ORDER BY created_at, launch_id",
                campaign_id,
            )
        return [_row_to_intent(r) for r in rows]

    async def get_launch_intent(self, launch_id: str) -> LaunchIntent:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_INTENT_COLUMNS} FROM campaign_launch_intents WHERE launch_id = $1",
                launch_id,
            )
        if row is None:
            raise LaunchIntentNotFoundError(f"Launch intent not found: {launch_id}")
        return _row_to_intent(row)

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
        entry = lifecycle.creation_entry(
            campaign,
            actor=actor,
            actor_role=actor_role,
            reason=reason,
            idempotency_key=idempotency_key,
            definition=definition,
            entry_id=lifecycle.new_entry_id(),
            committed_at=_now(),
        )
        async with self._pool.acquire() as conn, conn.transaction():
            inserted = await conn.fetchval(
                f"INSERT INTO campaigns ({_CAMPAIGN_COLUMNS}) "
                f"VALUES ({_placeholders(_CAMPAIGN_COLUMNS)}) "
                "ON CONFLICT (campaign_id) DO NOTHING RETURNING campaign_id",
                *_campaign_args(campaign),
            )
            if inserted is None:
                recorded = _row_to_entry(
                    await conn.fetchrow(
                        f"SELECT {_ENTRY_COLUMNS} FROM campaign_control_log "
                        "WHERE campaign_id = $1 AND seq = 1",
                        campaign.campaign_id,
                    )
                )
                lifecycle.require_creation_replay(recorded, entry)
                stored = await _locked_campaign(conn, campaign.campaign_id)
                return TransitionResult(entry=recorded, campaign=stored, intent=None, replayed=True)
            await _insert_entry(conn, entry)
        return TransitionResult(entry=entry, campaign=campaign, intent=None, replayed=False)

    @asynccontextmanager
    async def transitions_held(self, project_id: str) -> AsyncIterator[None]:
        """The row lock every transition takes first (``_locked_campaign``), held on each live
        Campaign of the Project until the body ends, in one order so two holders can't deadlock."""
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.fetch(
                "SELECT campaign_id FROM campaigns WHERE project_id = $1 AND state <> $2 "
                "ORDER BY campaign_id FOR UPDATE",
                project_id,
                CampaignState.COMPLETED.value,
            )
            yield

    async def transition(
        self, campaign_id: str, transition: CampaignTransition
    ) -> TransitionResult:
        if transition.operation.changes_the_lease:
            raise ValueError(f"{transition.operation} is committed by change_box_lease")
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                campaign = await _locked_campaign(conn, campaign_id)
                outcome = await _commit(conn, campaign, transition, marks=None)
        return _result_or_raise(outcome)

    async def refuse(
        self, campaign_id: str, transition: CampaignTransition, refusal: RefusalReason
    ) -> ControlLogEntry:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                campaign = await _locked_campaign(conn, campaign_id)
                seq = await conn.fetchval(
                    "SELECT COALESCE(MAX(seq), 0) + 1 FROM campaign_control_log "
                    "WHERE campaign_id = $1",
                    campaign_id,
                )
                entry = lifecycle.control_log_entry(
                    campaign,
                    transition,
                    entry_id=lifecycle.new_entry_id(),
                    seq=seq,
                    committed_at=_now(),
                    refusal=refusal,
                    launch_id=None,
                )
                await _insert_entry(conn, entry)
        return entry

    async def change_box_lease(
        self, campaign_id: str, transition: CampaignTransition, *, runs_in_flight: tuple[str, ...]
    ) -> TransitionResult:
        if not transition.operation.changes_the_lease:
            raise ValueError(f"{transition.operation} does not change the box lease")
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                # The campaign's lock first, as every control operation takes it, then the
                # lease's: its one row is seeded by the migration, so FOR UPDATE always locks.
                campaign = await _locked_campaign(conn, campaign_id)
                row = await conn.fetchrow(
                    f"SELECT {_LEASE_COLUMNS} FROM box_lease WHERE box_id = 'box' FOR UPDATE"
                )
                outcome = await _commit(
                    conn,
                    campaign,
                    transition,
                    marks=None,
                    lease_change=(_row_to_lease(row) if row else None, tuple(runs_in_flight)),
                )
        return _result_or_raise(outcome)

    async def operator_lease_log(self, *, limit: int = 50) -> list[box.OperatorLeaseEntry]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_OPERATOR_LOG_COLUMNS} FROM box_lease_log ORDER BY seq DESC LIMIT $1",
                limit,
            )
        return [_row_to_operator_entry(r) for r in rows]

    async def change_operator_lease(
        self, change: box.OperatorLeaseChange, *, runs_in_flight: tuple[str, ...]
    ) -> box.OperatorLeaseResult:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                # The lease's lock first: its one row is seeded by 1690, so FOR UPDATE always
                # locks, and every change of the lease, a campaign's or the operator's, takes it.
                current = await _locked_lease(conn)
                now = _now()
                prior_row = await conn.fetchrow(
                    f"SELECT {_OPERATOR_LOG_COLUMNS} FROM box_lease_log WHERE idempotency_key = $1",
                    change.idempotency_key,
                )
                if prior_row is not None:
                    prior = _row_to_operator_entry(prior_row)
                    if not box.replays(prior, change):
                        raise box.OperatorLeaseRefused(
                            box.operator_lease_entry(
                                change, 0, now, box.OperatorLeaseRefusal.CONFLICTING_IDEMPOTENCY_KEY
                            )
                        )
                    replayed = box.OperatorLeaseResult(prior, True, current)
                else:
                    replayed = None
                    live = tuple(
                        (r["campaign_id"], CampaignState(r["state"]))
                        for r in await conn.fetch(
                            "SELECT campaign_id, state FROM campaigns WHERE state <> ALL($1::text[])",
                            [s.value for s in box.QUIESCENT_CAMPAIGN_STATES],
                        )
                    )
                    refusal, reasons = box.operator_lease_refusal(
                        change, current, now, runs_in_flight=runs_in_flight, live_campaigns=live
                    )
                    seq = await conn.fetchval("SELECT coalesce(max(seq), 0) + 1 FROM box_lease_log")
                    entry = box.operator_lease_entry(change, seq, now, refusal, reasons)
                    await conn.execute(
                        f"INSERT INTO box_lease_log ({_OPERATOR_LOG_COLUMNS}) "
                        f"VALUES ({_placeholders(_OPERATOR_LOG_COLUMNS)})",
                        *_operator_entry_args(entry),
                    )
                    lease = None
                    if refusal is None:
                        lease = box.operator_leased(change, current, now)
                        await _write_lease(conn, lease)
        # A refusal is raised only after its row's transaction has committed.
        if replayed is not None:
            if replayed.entry.refusal is not None:
                raise box.OperatorLeaseRefused(replayed.entry)
            return replayed
        if lease is None:
            raise box.OperatorLeaseRefused(entry)
        return box.OperatorLeaseResult(entry, False, lease)

    async def deploy_hold_log(self, *, limit: int = 50) -> list[deploy_hold.DeployHoldEntry]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_DEPLOY_HOLD_COLUMNS} FROM box_deploy_hold_log "
                "ORDER BY seq DESC LIMIT $1",
                limit,
            )
        return [_row_to_deploy_hold_entry(r) for r in rows]

    async def change_deploy_hold(
        self, change: deploy_hold.DeployHoldChange, *, runs_in_flight: tuple[str, ...]
    ) -> deploy_hold.DeployHoldResult:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                # The lease's lock first, as every change of the lease takes it: the key, the lease
                # and the log's next number are read under it.
                current = await _locked_lease(conn)
                now = _now()
                prior = await conn.fetchrow(
                    f"SELECT {_DEPLOY_HOLD_COLUMNS} FROM box_deploy_hold_log "
                    "WHERE idempotency_key = $1",
                    change.idempotency_key,
                )
                replay = deploy_hold.replayed(
                    _row_to_deploy_hold_entry(prior) if prior else None, change, current, now
                )
                if replay is not None:
                    return replay
                live = tuple(
                    (r["campaign_id"], CampaignState(r["state"]))
                    for r in await conn.fetch(
                        "SELECT campaign_id, state FROM campaigns WHERE state <> ALL($1::text[])",
                        [s.value for s in box.DEPLOYABLE_CAMPAIGN_STATES],
                    )
                )
                refusal, reasons = deploy_hold.deploy_hold_refusal(
                    change, current, now, runs_in_flight=runs_in_flight, live_campaigns=live
                )
                seq = await conn.fetchval(
                    "SELECT coalesce(max(seq), 0) + 1 FROM box_deploy_hold_log"
                )
                lease = deploy_hold.deploy_held(change, current, now, refusal)
                entry = deploy_hold.deploy_hold_entry(
                    change, seq, now, refusal, reasons, lease=lease
                )
                await conn.execute(
                    f"INSERT INTO box_deploy_hold_log ({_DEPLOY_HOLD_COLUMNS}) "
                    f"VALUES ({_placeholders(_DEPLOY_HOLD_COLUMNS)})",
                    *_deploy_hold_entry_args(entry),
                )
                if lease is not None:
                    await _write_lease(conn, lease)
        # A refusal is raised only after its row's transaction has committed.
        if refusal is not None:
            raise deploy_hold.DeployHoldRefused(entry)
        return deploy_hold.DeployHoldResult(entry, False, lease)

    async def engineering_session_log(
        self, *, limit: int = 50
    ) -> list[session_rules.EngineeringSessionEntry]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_SESSION_COLUMNS} FROM box_engineering_session_log "
                "ORDER BY seq DESC LIMIT $1",
                limit,
            )
        return [_row_to_session_entry(r) for r in rows]

    async def engineering_session(self) -> session_rules.EngineeringSession | None:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await _locked_lease(conn)
                return await _open_session(conn, _now())

    async def change_engineering_session(
        self, change: session_rules.EngineeringSessionChange
    ) -> session_rules.EngineeringSessionResult:
        """A session and a Campaign that asks for the engine to itself are never both let in, whichever
        comes first, and this order is why. Reading both in one transaction wouldn't be enough: under
        READ COMMITTED a transaction doesn't see what another has written and not committed.

        - **A launch** has its Campaign's state committed before it begins. Then it takes this lock, in
          ``engineering_session()``, and reads the log.
        - **An open** takes the lock, then reads the Campaigns, and writes its row before it lets go.

        A statement reads what was committed when it began, and each of these reads begins once the lock
        is held. So when the open has the lock first, the launch waits, and reads the session's row. When
        the launch has it first, the Campaign was committed before that, so the open reads it and is
        refused."""
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                lease = await _locked_lease(conn)
                now = _now()
                current = await _open_session(conn, now)
                prior = await _session_row(conn, "idempotency_key = $1", change.idempotency_key)
                opened = await _session_row(
                    conn,
                    "session_id = $1 AND operation = 'open' AND outcome = 'applied'",
                    change.session_id,
                )
                replay = session_rules.replayed(prior, change, current, opened, now)
                if replay is not None:
                    return replay
                live = await conn.fetch(
                    f"SELECT {_CAMPAIGN_COLUMNS} FROM campaigns WHERE state = ANY($1::text[]) "
                    "ORDER BY created_at",
                    [s.value for s in LIVE_CAMPAIGN_STATES],
                )
                refusal, reasons = session_rules.session_refusal(
                    change,
                    current,
                    opened,
                    now,
                    lease=lease,
                    reserving=[c for c in map(_row_to_campaign, live) if reserves(c)],
                )
                seq = await conn.fetchval(
                    "SELECT coalesce(max(seq), 0) + 1 FROM box_engineering_session_log"
                )
                entry = session_rules.session_entry(change, seq, now, refusal, reasons)
                await conn.execute(
                    f"INSERT INTO box_engineering_session_log ({_SESSION_COLUMNS}) "
                    f"VALUES ({_placeholders(_SESSION_COLUMNS)})",
                    *_session_entry_args(entry),
                )
        # A refusal is raised only after its row's transaction has committed.
        if refusal is not None:
            raise session_rules.EngineeringSessionRefused(entry)
        return session_rules.EngineeringSessionResult(
            entry, False, session_rules.open_session(entry, now)
        )

    async def mark_launch_intent_launched(
        self, launch_id: str, cycle_id: str, *, actor: str
    ) -> TransitionResult:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                campaign_id = await conn.fetchval(
                    "SELECT campaign_id FROM campaign_launch_intents WHERE launch_id = $1",
                    launch_id,
                )
                if campaign_id is None:
                    raise LaunchIntentNotFoundError(f"Launch intent not found: {launch_id}")
                # The campaign's lock first, as every control operation takes it, then the intent's.
                campaign = await _locked_campaign(conn, campaign_id)
                intent = _row_to_intent(
                    await conn.fetchrow(
                        f"SELECT {_INTENT_COLUMNS} FROM campaign_launch_intents "
                        "WHERE launch_id = $1 FOR UPDATE",
                        launch_id,
                    )
                )
                transition = lifecycle.mark_launched_transition(intent, cycle_id, actor=actor)
                outcome = await _commit(conn, campaign, transition, marks=(intent, cycle_id))
        return _result_or_raise(outcome)


# =============================================================================
# The transaction's body
# =============================================================================


def _result_or_raise(outcome: TransitionResult | ControlLogEntry) -> TransitionResult:
    """Raise a refusal only after its row's transaction has committed."""
    if isinstance(outcome, ControlLogEntry):
        raise ControlOperationRefused(outcome)
    return outcome


async def _locked_campaign(conn: asyncpg.Connection, campaign_id: str) -> Campaign:
    row = await conn.fetchrow(
        f"SELECT {_CAMPAIGN_COLUMNS} FROM campaigns WHERE campaign_id = $1 FOR UPDATE",
        campaign_id,
    )
    if row is None:
        raise CampaignNotFoundError(f"Campaign not found: {campaign_id}")
    return _row_to_campaign(row)


async def _closing_binding(
    conn: asyncpg.Connection, campaign_id: str, transition: CampaignTransition
) -> dict:
    """What a closing row records of its contribution (§24dc), read in the row's transaction under
    the campaign's lock, which every control operation takes: no promotion commits past it."""
    if transition.repository_backed is None:
        return {}
    log = await conn.fetch(
        f"SELECT {_ENTRY_COLUMNS} FROM campaign_control_log WHERE campaign_id = $1 ORDER BY seq",
        campaign_id,
    )
    intents = await conn.fetch(
        f"SELECT {_INTENT_COLUMNS} FROM campaign_launch_intents WHERE campaign_id = $1",
        campaign_id,
    )
    return closing_binding(
        transition, [_row_to_entry(r) for r in log], [_row_to_intent(r) for r in intents]
    )


async def _commit(
    conn: asyncpg.Connection,
    campaign: Campaign,
    transition: CampaignTransition,
    *,
    marks: tuple[LaunchIntent, str] | None,
    lease_change: tuple[BoxLease | None, tuple[str, ...]] | None = None,
) -> TransitionResult | ControlLogEntry:
    """Adjudicate and write, inside the caller's transaction and under the campaign's lock.
    Returns the result, or the refusal's row for the caller to raise after commit."""
    recorded_row = await conn.fetchrow(
        f"SELECT {_ENTRY_COLUMNS} FROM campaign_control_log "
        "WHERE campaign_id = $1 AND idempotency_key = $2 AND outcome = 'applied'",
        campaign.campaign_id,
        transition.idempotency_key,
    )
    recorded = _row_to_entry(recorded_row) if recorded_row else None
    # ``lifecycle.last_move``, asked of the table.
    last_moved = await conn.fetchval(
        "SELECT MAX(seq) FROM campaign_control_log WHERE campaign_id = $1 "
        "AND outcome = 'applied' AND operation <> ALL($2::text[])",
        campaign.campaign_id,
        [op.value for op in ControlOperation if op.records_only],
    )
    verdict = lifecycle.adjudicate(campaign, transition, recorded, last_moved=last_moved)
    if verdict.replay is not None:
        intent = None
        if verdict.replay.launch_id:
            intent = _row_to_intent(
                await conn.fetchrow(
                    f"SELECT {_INTENT_COLUMNS} FROM campaign_launch_intents WHERE launch_id = $1",
                    verdict.replay.launch_id,
                )
            )
        return TransitionResult(
            entry=verdict.replay, campaign=campaign, intent=intent, replayed=True
        )

    now = _now()
    entry_id = lifecycle.new_entry_id()
    seq = await conn.fetchval(
        "SELECT COALESCE(MAX(seq), 0) + 1 FROM campaign_control_log WHERE campaign_id = $1",
        campaign.campaign_id,
    )
    refusal = verdict.refusal
    superseded = await _superseded(conn, transition)
    if refusal is None:
        refusal = lifecycle.supersession_refusal(campaign, transition, superseded)
    lease = None
    if refusal is None and lease_change is not None:
        current, runs_in_flight = lease_change
        refusal = box.lease_refusal(
            transition.operation,
            current,
            campaign,
            str(transition.binding["held_by"]),
            now,
            runs_in_flight,
        )
        if refusal is None:
            lease = box.leased(
                transition.operation, current, campaign.campaign_id, transition.binding, now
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
        await _insert_entry(conn, entry)
        return entry

    if marks is not None:
        intent = lifecycle.launched_intent(marks[0], marks[1], now)
    else:
        intent = lifecycle.new_launch_intent(campaign.campaign_id, transition, entry_id, now)
    entry = lifecycle.control_log_entry(
        campaign,
        transition,
        entry_id=entry_id,
        seq=seq,
        committed_at=now,
        refusal=None,
        launch_id=intent.launch_id if intent is not None else None,
        derived=await _closing_binding(conn, campaign.campaign_id, transition),
    )
    updated = lifecycle.applied_campaign(campaign, transition, now)

    await _insert_entry(conn, entry)
    if updated is not campaign:
        await conn.execute(
            "UPDATE campaigns SET state = $2, outcome = $3, updated_at = $4, "
            "accepted_identity = $5, accepted_cycle_id = $6, accepted_calibration_record_id = $7, "
            "accepted_commit = $8, proposal = $9 "
            "WHERE campaign_id = $1",
            updated.campaign_id,
            updated.state.value,
            updated.outcome.value if updated.outcome else None,
            updated.updated_at,
            *_accepted_args(updated.accepted),
            _proposal_arg(updated.proposal),
        )
    if marks is not None:
        await conn.execute(
            "UPDATE campaign_launch_intents SET state = $2, cycle_id = $3, launched_at = $4 "
            "WHERE launch_id = $1",
            intent.launch_id,
            intent.state.value,
            intent.cycle_id,
            intent.launched_at,
        )
    elif intent is not None:
        await conn.execute(
            f"INSERT INTO campaign_launch_intents ({_INTENT_COLUMNS}) "
            f"VALUES ({_placeholders(_INTENT_COLUMNS)})",
            *_intent_args(intent),
        )
    await _mark_superseded(conn, superseded)
    if lease is not None:
        await _write_lease(conn, lease)
    return TransitionResult(entry=entry, campaign=updated, intent=intent, replayed=False)


async def _superseded(
    conn: asyncpg.Connection, transition: CampaignTransition
) -> LaunchIntent | None:
    """The intent a rebase supersedes (§24cd point 2), read under the campaign's lock, which every
    write of its intents holds; ``None`` when it names none, or none such exists."""
    if transition.supersedes is None:
        return None
    row = await conn.fetchrow(
        f"SELECT {_INTENT_COLUMNS} FROM campaign_launch_intents WHERE launch_id = $1",
        transition.supersedes,
    )
    return _row_to_intent(row) if row else None


async def _mark_superseded(conn: asyncpg.Connection, superseded: LaunchIntent | None) -> None:
    """The applied rebase's supersession, in its transaction: adjudicated pending above."""
    if superseded is None:
        return
    await conn.execute(
        "UPDATE campaign_launch_intents SET state = $2 WHERE launch_id = $1 AND state = $3",
        superseded.launch_id,
        LaunchIntentState.SUPERSEDED.value,
        LaunchIntentState.PENDING.value,
    )


_LEASE_COLUMNS = (
    "holder, held_by, campaign_id, acquired_at, expires_at, deploy_id, overdue_at, confirmed_at"
)


async def _write_lease(conn: asyncpg.Connection, lease: BoxLease) -> None:
    # An upsert, not an update: a lease row that went missing (a truncated campaigns table
    # cascades to it) must not turn a committed change into one that wrote nothing.
    await conn.execute(
        f"INSERT INTO box_lease (box_id, {_LEASE_COLUMNS}) "
        "VALUES ('box', $1, $2, $3, $4, $5, $6, $7, $8) ON CONFLICT (box_id) DO UPDATE SET "
        "holder = EXCLUDED.holder, held_by = EXCLUDED.held_by, "
        "campaign_id = EXCLUDED.campaign_id, acquired_at = EXCLUDED.acquired_at, "
        "expires_at = EXCLUDED.expires_at, deploy_id = EXCLUDED.deploy_id, "
        "overdue_at = EXCLUDED.overdue_at, confirmed_at = EXCLUDED.confirmed_at",
        lease.holder.value,
        lease.held_by,
        lease.campaign_id,
        lease.acquired_at,
        lease.expires_at,
        lease.deploy_id,
        lease.overdue_at,
        lease.confirmed_at,
    )


_OPERATOR_LOG_COLUMNS = (
    "seq, operation, outcome, actor, actor_role, reason, idempotency_key, committed_at, "
    "expires_in_s, refusal, reasons"
)


def _operator_entry_args(e: box.OperatorLeaseEntry) -> tuple:
    return (
        e.seq,
        e.operation.value,
        e.outcome.value,
        e.actor,
        e.actor_role,
        e.reason,
        e.idempotency_key,
        e.committed_at,
        e.expires_in_s,
        e.refusal.value if e.refusal else None,
        json.dumps(list(e.reasons)),
    )


def _row_to_operator_entry(row: asyncpg.Record) -> box.OperatorLeaseEntry:
    reasons = row["reasons"]
    return box.OperatorLeaseEntry(
        seq=row["seq"],
        operation=box.OperatorLeaseOperation(row["operation"]),
        outcome=ControlOutcome(row["outcome"]),
        actor=row["actor"],
        actor_role=row["actor_role"],
        reason=row["reason"],
        idempotency_key=row["idempotency_key"],
        committed_at=row["committed_at"],
        expires_in_s=row["expires_in_s"],
        refusal=box.OperatorLeaseRefusal(row["refusal"]) if row["refusal"] else None,
        reasons=tuple(json.loads(reasons) if isinstance(reasons, str) else reasons or ()),
    )


_DEPLOY_HOLD_COLUMNS = (
    "seq, operation, outcome, deploy_id, actor, actor_role, reason, idempotency_key, "
    "committed_at, overdue_at, supersedes, held_since, refusal, reasons"
)


def _deploy_hold_entry_args(e: deploy_hold.DeployHoldEntry) -> tuple:
    return (
        e.seq,
        e.operation.value,
        e.outcome.value,
        e.deploy_id,
        e.actor,
        e.actor_role,
        e.reason,
        e.idempotency_key,
        e.committed_at,
        e.overdue_at,
        e.supersedes,
        e.held_since,
        e.refusal.value if e.refusal else None,
        list(e.reasons),  # the pool's codec encodes it (never a json.dumps, #3346)
    )


def _row_to_deploy_hold_entry(row: asyncpg.Record) -> deploy_hold.DeployHoldEntry:
    return deploy_hold.DeployHoldEntry(
        seq=row["seq"],
        operation=deploy_hold.DeployHoldOperation(row["operation"]),
        outcome=ControlOutcome(row["outcome"]),
        deploy_id=row["deploy_id"],
        actor=row["actor"],
        actor_role=row["actor_role"],
        reason=row["reason"],
        idempotency_key=row["idempotency_key"],
        committed_at=row["committed_at"],
        overdue_at=row["overdue_at"],
        supersedes=row["supersedes"],
        held_since=row["held_since"],
        refusal=deploy_hold.DeployHoldRefusal(row["refusal"]) if row["refusal"] else None,
        reasons=tuple(row["reasons"]),
    )


async def _locked_lease(conn: asyncpg.Connection) -> BoxLease | None:
    """The box's one lease row, locked until the transaction ends. 1690 seeds it, so there is always a
    row to lock. What is read after this, in statements of their own, is what was committed when the
    lock was given."""
    row = await conn.fetchrow(
        f"SELECT {_LEASE_COLUMNS} FROM box_lease WHERE box_id = 'box' FOR UPDATE"
    )
    return _row_to_lease(row) if row else None


_SESSION_COLUMNS = (
    "seq, operation, outcome, session_id, actor, actor_role, reason, idempotency_key, "
    "committed_at, holder, ends_at, refusal, reasons"
)


async def _session_row(
    conn: asyncpg.Connection, where: str, *args: object
) -> session_rules.EngineeringSessionEntry | None:
    """The newest row of the sessions' log that ``where`` names."""
    row = await conn.fetchrow(
        f"SELECT {_SESSION_COLUMNS} FROM box_engineering_session_log WHERE {where} "
        "ORDER BY seq DESC LIMIT 1",
        *args,
    )
    return _row_to_session_entry(row) if row else None


async def _open_session(
    conn: asyncpg.Connection, now: datetime
) -> session_rules.EngineeringSession | None:
    return session_rules.open_session(await _session_row(conn, "outcome = 'applied'"), now)


def _session_entry_args(e: session_rules.EngineeringSessionEntry) -> tuple:
    return (
        e.seq,
        e.operation.value,
        e.outcome.value,
        e.session_id,
        e.actor,
        e.actor_role,
        e.reason,
        e.idempotency_key,
        e.committed_at,
        e.holder,
        e.ends_at,
        e.refusal.value if e.refusal else None,
        list(e.reasons),  # the pool's codec encodes it (never a json.dumps, #3346)
    )


def _row_to_session_entry(row: asyncpg.Record) -> session_rules.EngineeringSessionEntry:
    return session_rules.EngineeringSessionEntry(
        seq=row["seq"],
        operation=session_rules.EngineeringSessionOperation(row["operation"]),
        outcome=ControlOutcome(row["outcome"]),
        session_id=row["session_id"],
        actor=row["actor"],
        actor_role=row["actor_role"],
        reason=row["reason"],
        idempotency_key=row["idempotency_key"],
        committed_at=row["committed_at"],
        holder=row["holder"],
        ends_at=row["ends_at"],
        refusal=(
            session_rules.EngineeringSessionRefusal(row["refusal"]) if row["refusal"] else None
        ),
        reasons=tuple(row["reasons"]),
    )


def _row_to_lease(row: asyncpg.Record) -> BoxLease:
    return BoxLease(
        holder=LeaseHolder(row["holder"]),
        held_by=row["held_by"],
        acquired_at=row["acquired_at"],
        expires_at=row["expires_at"],
        campaign_id=row["campaign_id"],
        deploy_id=row["deploy_id"],
        overdue_at=row["overdue_at"],
        confirmed_at=row["confirmed_at"],
    )


async def _insert_entry(conn: asyncpg.Connection, entry: ControlLogEntry) -> None:
    await conn.execute(
        f"INSERT INTO campaign_control_log ({_ENTRY_COLUMNS}) "
        f"VALUES ({_placeholders(_ENTRY_COLUMNS)})",
        entry.entry_id,
        entry.campaign_id,
        entry.seq,
        entry.operation.value,
        entry.actor,
        entry.actor_role,
        entry.reason,
        entry.target,
        entry.idempotency_key,
        entry.request_hash,
        entry.binding,
        entry.outcome.value,
        entry.refusal.value if entry.refusal else None,
        entry.prior_state.value if entry.prior_state else None,
        entry.next_state.value,
        entry.committed_at,
        entry.launch_id,
    )


# =============================================================================
# Row mapping
# =============================================================================


def _campaign_args(campaign: Campaign) -> tuple:
    return (
        campaign.campaign_id,
        campaign.project_id,
        dataclasses.asdict(campaign.objective),
        campaign.policy.to_stored(),
        campaign.state.value,
        campaign.outcome.value if campaign.outcome else None,
        campaign.created_at,
        campaign.created_by,
        campaign.updated_at,
        *_accepted_args(campaign.accepted),
        _proposal_arg(campaign.proposal),
    )


def _proposal_arg(proposal: SubmittedProposal | None) -> dict | None:
    return dataclasses.asdict(proposal) if proposal else None


def _row_to_proposal(value: dict | None) -> SubmittedProposal | None:
    if not value:
        return None
    return SubmittedProposal(
        binding=ProposalBinding(**value["binding"]),
        cycle_id=value["cycle_id"],
        run_id=value["run_id"],
        # §24ek: absent from a proposal submitted before gaps were declared.
        gaps=tuple(value.get("gaps") or ()),
    )


def _accepted_args(accepted: AcceptedTree | None) -> tuple[str | None, ...]:
    """The tree's identity, the one thing it names (its cycle or its calibration record: §24cc,
    1697's CHECK holds them to exactly one), and on a repository-backed Project the commit at the
    head of its campaign branch (§24bv point 2, 1698)."""
    if accepted is None:
        return (None, None, None, None)
    return (accepted.identity, accepted.cycle_id, accepted.calibration_record_id, accepted.commit)


def _intent_args(intent: LaunchIntent) -> tuple:
    return (
        intent.launch_id,
        intent.campaign_id,
        intent.decision_entry_id,
        intent.cycle_kind.value,
        intent.cycle_request,
        intent.state.value,
        intent.created_at,
        intent.cycle_id,
        intent.launched_at,
    )


def _row_to_campaign(row: asyncpg.Record) -> Campaign:
    objective = row["objective"]
    return Campaign(
        campaign_id=row["campaign_id"],
        project_id=row["project_id"],
        objective=CampaignObjective(
            statement=objective["statement"],
            allowed_scope=tuple(objective["allowed_scope"]),
            measurement=objective["measurement"],
            # §24ah: absent on a campaign stored before the field existed.
            target_accepted_increments=objective.get("target_accepted_increments"),
            # SIP-0113 §4.6: absent on a campaign stored before the field existed.
            work_class=WorkClass.from_stored(objective.get("work_class")),
            # SIP-0109 §24bv point 5: absent on a campaign stored before the field existed.
            requirements=objective.get("requirements"),
            # SIP-0115 §5.1, §5.6: absent on a campaign stored before the fields existed.
            goals=CampaignGoals.from_stored(objective.get("goals")),
            stop_when=objective.get("stop_when"),
        ),
        policy=CampaignPolicy.from_stored(row["policy"]),
        state=CampaignState(row["state"]),
        created_at=row["created_at"],
        created_by=row["created_by"],
        updated_at=row["updated_at"],
        outcome=CampaignOutcome(row["outcome"]) if row["outcome"] else None,
        accepted=(
            AcceptedTree(
                row["accepted_identity"],
                row["accepted_cycle_id"],
                row["accepted_calibration_record_id"],
                row["accepted_commit"],
            )
            if row["accepted_identity"]
            else None
        ),
        proposal=_row_to_proposal(row["proposal"]),
    )


def _row_to_entry(row: asyncpg.Record) -> ControlLogEntry:
    return ControlLogEntry(
        entry_id=row["entry_id"],
        campaign_id=row["campaign_id"],
        seq=row["seq"],
        operation=ControlOperation(row["operation"]),
        actor=row["actor"],
        actor_role=row["actor_role"],
        reason=row["reason"],
        target=row["target"],
        idempotency_key=row["idempotency_key"],
        request_hash=row["request_hash"],
        binding=dict(row["binding"]),
        outcome=ControlOutcome(row["outcome"]),
        refusal=RefusalReason(row["refusal"]) if row["refusal"] else None,
        prior_state=CampaignState(row["prior_state"]) if row["prior_state"] else None,
        next_state=CampaignState(row["next_state"]),
        committed_at=row["committed_at"],
        launch_id=row["launch_id"],
    )


def _row_to_intent(row: asyncpg.Record) -> LaunchIntent:
    return LaunchIntent(
        launch_id=row["launch_id"],
        campaign_id=row["campaign_id"],
        decision_entry_id=row["decision_entry_id"],
        cycle_kind=CycleKind(row["cycle_kind"]),
        cycle_request=dict(row["cycle_request"]),
        state=LaunchIntentState(row["state"]),
        created_at=row["created_at"],
        cycle_id=row["cycle_id"],
        launched_at=row["launched_at"],
    )
