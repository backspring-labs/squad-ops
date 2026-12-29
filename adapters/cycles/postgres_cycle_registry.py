"""Postgres-backed cycle registry adapter (SIP-Postgres-Cycle-Registry).

Implements CycleRegistryPort with durable persistence via asyncpg.
Replaces MemoryCycleRegistry for production use.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

import asyncpg

from adapters.persistence.transient import TransientRetry
from squadops.cycles.checkpoint import RunCheckpoint
from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd
from squadops.cycles.failure_attribution import (
    ATTRIBUTION_REGISTRY_VERSION,
    AttributionClass,
    FailureEvent,
)
from squadops.cycles.failure_records import FailureRecord, FailureRecordState
from squadops.cycles.gate_attribution import is_machine_decision
from squadops.cycles.lifecycle import (
    GATE_REJECTED_STATES,
    TERMINAL_STATES,
    cancelled_cycle_refusal,
    cycle_reading,
    validate_run_cancel,
    validate_run_transition,
)
from squadops.cycles.models import (
    BindingHold,
    Cycle,
    CycleNotFoundError,
    CycleStatus,
    Gate,
    GateAlreadyDecidedError,
    GateDecision,
    IllegalStateTransitionError,
    Run,
    RunHalt,
    RunNotFoundError,
    RunStatus,
    RunTerminalError,
    TaskFlowPolicy,
    ValidationError,
)
from squadops.cycles.pulse_models import PulseVerificationRecord
from squadops.cycles.run_loop_summary import RunLoopSummary
from squadops.cycles.verification_integrity import (
    CheckInspection,
    Contest,
    FailedCheck,
    RunVerdict,
    RunVerificationSummary,
    UnverifiedCheck,
)
from squadops.memory.authoring_envelope import CapturedPrompt, envelope_id
from squadops.ports.cycles.cycle_registry import CycleRegistryPort
from squadops.projects.source_context import parse_source_context

logger = logging.getLogger(__name__)

#: Rows read per batch while a status filter fills a page (#1891).
_STATUS_SCAN_BATCH = 200


#: Every column a cycle row is created with, in ``_cycle_insert_args``' order. One list, so
#: ``create_cycle`` and ``create_cycle_for_launch`` cannot store a cycle differently.
_CYCLE_INSERT_COLUMNS = (
    "cycle_id, project_id, created_at, created_by, prd_ref, "
    "squad_profile_id, squad_profile_snapshot_ref, task_flow_policy, "
    "build_strategy, applied_defaults, execution_overrides, "
    "expected_artifact_types, experiment_context, notes, request_profile, "
    "framework_version, framework_git_sha, deploy_id, campaign_id, kind, source_context, "
    "increment_id, skillset_record"
)
_CYCLE_INSERT_COLUMN_COUNT = len(_CYCLE_INSERT_COLUMNS.split(","))


def _placeholders(count: int) -> str:
    return ",".join(f"${i}" for i in range(1, count + 1))


def _cycle_insert_args(cycle: Cycle) -> tuple:
    return (
        cycle.cycle_id,
        cycle.project_id,
        cycle.created_at,
        cycle.created_by,
        cycle.prd_ref,
        cycle.squad_profile_id,
        cycle.squad_profile_snapshot_ref,
        _policy_to_dict(cycle.task_flow_policy),
        cycle.build_strategy,
        cycle.applied_defaults,
        cycle.execution_overrides,
        list(cycle.expected_artifact_types),
        cycle.experiment_context,
        cycle.notes,
        cycle.request_profile,
        cycle.framework_version,
        cycle.framework_git_sha,
        cycle.deploy_id,
        cycle.campaign_id,
        cycle.kind,
        cycle.source_context.to_document() if cycle.source_context is not None else None,
        cycle.increment_id,
        cycle.skillset_record,
    )


#: The unique index a concurrent ``create_run`` loses its run number on (#1976).
_RUN_NUMBER_UNIQUE = "cycle_runs_cycle_id_run_number_key"


class _RunNumberTaken(Exception):
    """Another ``create_run`` committed this run number first (#1976). Each transaction reads the
    highest number in its own snapshot, taken before the other committed, so the second insert
    meets the unique index. Its next try reads a fresh snapshot."""


class PostgresCycleRegistry(CycleRegistryPort):
    """Postgres-backed CycleRegistryPort implementation. ``retry`` takes each connection and runs
    each transaction again on a transient failure (#1976, ``adapters/persistence/transient.py``)."""

    def __init__(self, pool: asyncpg.Pool, retry: TransientRetry) -> None:
        self._pool = pool
        self._retry = retry

    # --- Cycle CRUD ---

    async def create_cycle(self, cycle: Cycle) -> Cycle:
        try:
            async with self._retry.acquire(self._pool) as conn:
                await conn.execute(
                    f"INSERT INTO cycle_registry ({_CYCLE_INSERT_COLUMNS}) "
                    f"VALUES ({_placeholders(_CYCLE_INSERT_COLUMN_COUNT)})",
                    *_cycle_insert_args(cycle),
                )
        except asyncpg.UniqueViolationError as err:
            raise ValidationError(f"Cycle already exists: {cycle.cycle_id}") from err
        return cycle

    async def create_cycle_for_launch(self, cycle: Cycle, launch_id: str) -> Cycle:
        if not launch_id or not cycle.campaign_id:
            raise ValidationError(
                f"Cycle {cycle.cycle_id}: a launch needs its launch id and the cycle's campaign_id"
            )
        # The unique source_launch_id decides between concurrent launchers: the loser's insert
        # does nothing, and it reads the winner's cycle. A cycle_id conflict is not covered by
        # the ON CONFLICT target, so it still raises.
        try:
            async with self._retry.acquire(self._pool) as conn:
                inserted = await conn.fetchval(
                    f"INSERT INTO cycle_registry ({_CYCLE_INSERT_COLUMNS}, source_launch_id) "
                    f"VALUES ({_placeholders(_CYCLE_INSERT_COLUMN_COUNT + 1)}) "
                    "ON CONFLICT (source_launch_id) DO NOTHING RETURNING cycle_id",
                    *_cycle_insert_args(cycle),
                    launch_id,
                )
                if inserted is not None:
                    return cycle
                row = await conn.fetchrow(
                    "SELECT * FROM cycle_registry WHERE source_launch_id = $1", launch_id
                )
        except asyncpg.UniqueViolationError as err:
            raise ValidationError(f"Cycle already exists: {cycle.cycle_id}") from err
        return self._row_to_cycle(row)

    async def get_cycle(self, cycle_id: str) -> Cycle:
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow("SELECT * FROM cycle_registry WHERE cycle_id = $1", cycle_id)
        if row is None:
            raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
        return self._row_to_cycle(row)

    async def list_cycles(
        self,
        project_id: str,
        *,
        status: CycleStatus | None = None,
        limit: int = 50,
        offset: int = 0,
        created_before: datetime | None = None,
    ) -> list[Cycle]:
        if status is None:
            rows = await self._cycle_rows(project_id, limit, offset, created_before)
            return [self._row_to_cycle(r) for r in rows]

        # #1891: the filter comes before the page, as the port says. A cycle's status is read
        # from its runs, its workload progress and its recorded ending, so the project is read
        # newest first in batches until the page is filled; filtering one LIMIT'd page returned
        # "the matches among the newest 50", which the API showed as the project's history (11
        # of 156 failed cycles).
        # #3224: the reading is the cycle's own row's (``lifecycle.cycle_reading``). It read the
        # latest run alone, so ``--status completed`` returned a cycle whose row read ``failed``.
        # Each batch costs five reads whatever its size (#1976): its runs, their gate decisions,
        # binding holds and halts (``list_runs_for_cycles``, as the cycle list's rows are read),
        # and its recorded endings.
        matched: list[Cycle] = []
        read = 0
        while len(matched) < offset + limit:
            rows = await self._cycle_rows(project_id, _STATUS_SCAN_BATCH, read, created_before)
            if not rows:
                break
            read += len(rows)
            ids = [row["cycle_id"] for row in rows]
            runs = await self.list_runs_for_cycles(ids)
            ends = await self.get_cycle_ends(ids)
            for row in rows:
                cycle = self._row_to_cycle(row)
                reading = cycle_reading(cycle, runs[cycle.cycle_id], ends.get(cycle.cycle_id))
                if reading.status == status:
                    matched.append(cycle)
            if len(rows) < _STATUS_SCAN_BATCH:
                break  # a short batch is the project's last
        return matched[offset : offset + limit]

    async def _cycle_rows(
        self, project_id: str, limit: int, offset: int, created_before: datetime | None
    ) -> list:
        """One page of the project's cycle rows, newest first, as of ``created_before``."""
        async with self._retry.acquire(self._pool) as conn:
            if created_before is None:
                return await conn.fetch(
                    "SELECT * FROM cycle_registry WHERE project_id = $1 "
                    "ORDER BY created_at DESC LIMIT $2 OFFSET $3",
                    project_id,
                    limit,
                    offset,
                )
            return await conn.fetch(
                "SELECT * FROM cycle_registry WHERE project_id = $1 "
                "AND created_at < $4 "
                "ORDER BY created_at DESC LIMIT $2 OFFSET $3",
                project_id,
                limit,
                offset,
                created_before,
            )

    async def cancel_cycle(self, cycle_id: str, *, by: str) -> None:
        async with self._retry.acquire(self._pool) as conn:
            result = await conn.execute(
                "UPDATE cycle_registry SET cancelled = TRUE, "
                "cancelled_by = CASE WHEN cancelled THEN cancelled_by ELSE $2 END "
                "WHERE cycle_id = $1",
                cycle_id,
                by,
            )
        if result == "UPDATE 0":
            raise CycleNotFoundError(f"Cycle not found: {cycle_id}")

    # --- Run CRUD ---

    async def create_run(self, run: Run) -> Run:
        async def work(conn: Any) -> int:
            # Lock cycle row and check cancelled (D2, D8)
            cycle_row = await conn.fetchrow(
                "SELECT cancelled FROM cycle_registry WHERE cycle_id = $1 FOR UPDATE",
                run.cycle_id,
            )
            if cycle_row is None:
                raise CycleNotFoundError(f"Cycle not found: {run.cycle_id}")
            if cycle_row["cancelled"]:
                raise IllegalStateTransitionError(
                    f"Cannot create run on cancelled cycle: {run.cycle_id}"
                )

            # Allocate next run_number under the lock
            next_num = await conn.fetchval(
                "SELECT COALESCE(MAX(run_number), 0) + 1 FROM cycle_runs WHERE cycle_id = $1",
                run.cycle_id,
            )

            # Insert with allocated run_number (caller's run_number is ignored)
            try:
                await conn.execute(
                    "INSERT INTO cycle_runs "
                    "(run_id, cycle_id, run_number, status, initiated_by, "
                    "resolved_config_hash, resolved_config_ref, workload_type) "
                    "VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
                    run.run_id,
                    run.cycle_id,
                    next_num,
                    run.status,
                    run.initiated_by,
                    run.resolved_config_hash,
                    run.resolved_config_ref,
                    run.workload_type,
                )
            except asyncpg.UniqueViolationError as err:
                if err.constraint_name == _RUN_NUMBER_UNIQUE:
                    raise _RunNumberTaken(f"run number {next_num} of {run.cycle_id}") from err
                raise
            return next_num

        # #1976: two runs created at once read the same highest number. The second insert meets
        # the unique index (seen on CI's Postgres) or is rolled back (40001), and its transaction
        # runs again on a fresh snapshot and takes the next number.
        try:
            next_num = await self._retry.transaction(
                self._pool, work, isolation="serializable", lost_race=(_RunNumberTaken,)
            )
        except _RunNumberTaken as taken:
            # The unique violation itself, once the tries are spent.
            raise (taken.__cause__ or taken) from None
        return dataclasses.replace(run, run_number=next_num)

    async def get_run(self, run_id: str) -> Run:
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow("SELECT * FROM cycle_runs WHERE run_id = $1", run_id)
            if row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")
            gate_rows = await conn.fetch(
                "SELECT gate_name, decision, decided_by, decided_at, notes, "
                "waived_checks, waiver_reason "
                "FROM cycle_gate_decisions WHERE run_id = $1 ORDER BY id",
                run_id,
            )
            holds = await self._holds_by_run(conn, [run_id])
            halts = await self._halts_by_run(conn, [run_id])
        return self._assemble_run(row, gate_rows, holds.get(run_id, []), halts.get(run_id))

    async def list_runs(
        self,
        cycle_id: str,
        *,
        workload_type: str | None = None,
        limit: int | None = None,  # LIMIT NULL is every run (#1976)
        offset: int = 0,
    ) -> list[Run]:
        async with self._retry.acquire(self._pool) as conn:
            if workload_type is not None:
                run_rows = await conn.fetch(
                    "SELECT * FROM cycle_runs WHERE cycle_id = $1 AND workload_type = $2 "
                    "ORDER BY run_number LIMIT $3 OFFSET $4",
                    cycle_id,
                    workload_type,
                    limit,
                    offset,
                )
            else:
                run_rows = await conn.fetch(
                    "SELECT * FROM cycle_runs WHERE cycle_id = $1 "
                    "ORDER BY run_number LIMIT $2 OFFSET $3",
                    cycle_id,
                    limit,
                    offset,
                )
            if not run_rows:
                return []

            run_ids = [r["run_id"] for r in run_rows]
            gate_rows = await conn.fetch(
                "SELECT run_id, gate_name, decision, decided_by, decided_at, notes, "
                "waived_checks, waiver_reason "
                "FROM cycle_gate_decisions WHERE run_id = ANY($1) ORDER BY id",
                run_ids,
            )
            holds = await self._holds_by_run(conn, run_ids)
            halts = await self._halts_by_run(conn, run_ids)

        gates_by_run: dict[str, list] = {}
        for g in gate_rows:
            gates_by_run.setdefault(g["run_id"], []).append(g)

        return [
            self._assemble_run(
                r,
                gates_by_run.get(r["run_id"], []),
                holds.get(r["run_id"], []),
                halts.get(r["run_id"]),
            )
            for r in run_rows
        ]

    async def list_runs_for_cycles(
        self, cycle_ids: Sequence[str], *, limit_per_cycle: int = 50
    ) -> dict[str, list[Run]]:
        """Two queries for any number of cycles: their runs, the first ``limit_per_cycle`` of
        each by run number, then those runs' gate decisions."""
        runs: dict[str, list[Run]] = {cycle_id: [] for cycle_id in cycle_ids}
        if not runs:
            return runs
        async with self._retry.acquire(self._pool) as conn:
            run_rows = await conn.fetch(
                "SELECT * FROM ("
                "SELECT *, ROW_NUMBER() OVER (PARTITION BY cycle_id ORDER BY run_number) AS nth "
                "FROM cycle_runs WHERE cycle_id = ANY($1)"
                ") ranked WHERE nth <= $2 ORDER BY cycle_id, run_number",
                list(runs),
                limit_per_cycle,
            )
            gates_by_run = await self._gates_by_run(conn, [r["run_id"] for r in run_rows])
            holds = await self._holds_by_run(conn, [r["run_id"] for r in run_rows])
            halts = await self._halts_by_run(conn, [r["run_id"] for r in run_rows])
        for row in run_rows:
            gates = gates_by_run.get(row["run_id"], [])
            runs[row["cycle_id"]].append(
                self._assemble_run(
                    row, gates, holds.get(row["run_id"], []), halts.get(row["run_id"])
                )
            )
        return runs

    async def _gates_by_run(self, conn: Any, run_ids: list[str]) -> dict[str, list]:
        """The gate decisions of ``run_ids``, by run, in the order they were recorded."""
        if not run_ids:
            return {}
        gate_rows = await conn.fetch(
            "SELECT run_id, gate_name, decision, decided_by, decided_at, notes, "
            "waived_checks, waiver_reason "
            "FROM cycle_gate_decisions WHERE run_id = ANY($1) ORDER BY id",
            run_ids,
        )
        gates_by_run: dict[str, list] = {}
        for g in gate_rows:
            gates_by_run.setdefault(g["run_id"], []).append(g)
        return gates_by_run

    async def _holds_by_run(self, conn: Any, run_ids: list[str]) -> dict[str, list]:
        """The binding holds of ``run_ids`` (#2178), by run, oldest first."""
        if not run_ids:
            return {}
        rows = await conn.fetch(
            "SELECT run_id, hold_id, task_id, task_type, unresolved, held_at, released_at, cause, "
            "sections FROM run_binding_holds WHERE run_id = ANY($1) ORDER BY held_at, hold_id",
            run_ids,
        )
        holds: dict[str, list] = {}
        for h in rows:
            holds.setdefault(h["run_id"], []).append(h)
        return holds

    async def _halts_by_run(self, conn: Any, run_ids: list[str]) -> dict[str, Any]:
        """The emergency halt of each of ``run_ids`` that has one (#2178, T13)."""
        if not run_ids:
            return {}
        rows = await conn.fetch(
            "SELECT run_id, record_id, requested_by, why, requested_at, restart_from_task_id, "
            "restart_run_id FROM run_halts WHERE run_id = ANY($1)",
            run_ids,
        )
        return {h["run_id"]: h for h in rows}

    async def record_run_halt(self, run_id: str, halt: RunHalt) -> bool:
        async with self._retry.acquire(self._pool) as conn:
            status = await conn.execute(
                "INSERT INTO run_halts (run_id, record_id, requested_by, why, requested_at, "
                "restart_from_task_id) VALUES ($1, $2, $3, $4, $5, $6) "
                "ON CONFLICT (run_id) DO NOTHING",
                run_id,
                halt.record_id,
                halt.requested_by,
                halt.why,
                halt.requested_at,
                halt.restart_from_task_id,
            )
        return status.endswith(" 1")

    async def record_restart(self, run_id: str, restart_run_id: str) -> bool:
        async with self._retry.acquire(self._pool) as conn:
            status = await conn.execute(
                "UPDATE run_halts SET restart_run_id = $2 "
                "WHERE run_id = $1 AND restart_run_id IS NULL",
                run_id,
                restart_run_id,
            )
        return status.endswith(" 1")

    async def record_binding_hold(self, run_id: str, hold: BindingHold) -> None:
        async with self._retry.acquire(self._pool) as conn:
            await conn.execute(
                "INSERT INTO run_binding_holds "
                "(run_id, hold_id, task_id, task_type, unresolved, held_at, sections) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT (run_id, hold_id) DO NOTHING",
                run_id,
                hold.hold_id,
                hold.task_id,
                hold.task_type,
                [list(u) for u in hold.unresolved],
                hold.held_at,
                list(hold.sections),
            )

    async def release_binding_hold(
        self, run_id: str, hold_id: str, *, released_at: datetime, cause: str
    ) -> bool:
        async with self._retry.acquire(self._pool) as conn:
            status = await conn.execute(
                "UPDATE run_binding_holds SET released_at = $3, cause = $4 "
                "WHERE run_id = $1 AND hold_id = $2 AND released_at IS NULL",
                run_id,
                hold_id,
                released_at,
                cause,
            )
        return status.endswith(" 1")

    async def runs_in_status(
        self, statuses: Sequence[RunStatus]
    ) -> tuple[tuple[str, str | None], ...]:
        async with self._retry.acquire(self._pool) as conn:
            rows = await conn.fetch(
                "SELECT r.run_id, c.campaign_id FROM cycle_runs r "
                "JOIN cycle_registry c ON c.cycle_id = r.cycle_id "
                "WHERE r.status = ANY($1::text[]) ORDER BY c.created_at, r.run_number",
                [s.value for s in statuses],
            )
        return tuple((row["run_id"], row["campaign_id"]) for row in rows)

    async def update_run_status(
        self, run_id: str, status: RunStatus, *, failure_reason: str | None = None
    ) -> Run:
        await self._change_status(
            run_id,
            status,
            lambda current: validate_run_transition(current, status),
            failure_reason=failure_reason,
        )
        return await self.get_run(run_id)

    async def _change_status(
        self,
        run_id: str,
        status: RunStatus,
        validate: Callable[[RunStatus], None],
        *,
        failure_reason: str | None = None,
        unless_a_person_decided: bool = False,
    ) -> bool:
        """Whether the status was changed. ``validate`` refuses by the status the run is in. The
        run's row, which a gate's decision holds too, is held from that read to the write: of two
        callers at once the second is judged by what the first left (#3767)."""

        async def work(conn: Any) -> bool:
            row = await conn.fetchrow(
                "SELECT status FROM cycle_runs WHERE run_id = $1 FOR UPDATE", run_id
            )
            if row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")

            if unless_a_person_decided:
                decided = await conn.fetch(
                    "SELECT decided_by FROM cycle_gate_decisions WHERE run_id = $1", run_id
                )
                if any(not is_machine_decision(decision["decided_by"]) for decision in decided):
                    return False
            validate(RunStatus(row["status"]))

            # COALESCE timestamps: set exactly once (§5.2.1)
            if status == RunStatus.RUNNING:
                await conn.execute(
                    "UPDATE cycle_runs SET status = $1, "
                    "started_at = COALESCE(started_at, now()) "
                    "WHERE run_id = $2",
                    status.value,
                    run_id,
                )
            elif status in TERMINAL_STATES:
                # #427: the reason commits with the terminal status. COALESCE on
                # the value side so a later reason-less transition attempt never
                # nulls out a recorded reason.
                await conn.execute(
                    "UPDATE cycle_runs SET status = $1, "
                    "finished_at = COALESCE(finished_at, now()), "
                    "failure_reason = COALESCE($3, failure_reason) "
                    "WHERE run_id = $2",
                    status.value,
                    run_id,
                    failure_reason,
                )
            else:
                await conn.execute(
                    "UPDATE cycle_runs SET status = $1 WHERE run_id = $2",
                    status.value,
                    run_id,
                )
            return True

        return await self._retry.transaction(self._pool, work, isolation="read_committed")

    async def cancel_run(self, run_id: str, *, failure_reason: str | None = None) -> None:
        await self._change_status(
            run_id, RunStatus.CANCELLED, validate_run_cancel, failure_reason=failure_reason
        )

    async def supersede_run(self, run_id: str) -> None:
        await self.update_run_status(run_id, RunStatus.CANCELLED)

    async def park_run(self, run_id: str, reason: str) -> bool:
        return await self._change_status(
            run_id,
            RunStatus.CANCELLED,
            lambda current: validate_run_transition(current, RunStatus.CANCELLED),
            failure_reason=reason,
            unless_a_person_decided=True,
        )

    async def append_artifact_refs(self, run_id: str, artifact_ids: tuple[str, ...]) -> Run:
        async def work(conn: Any) -> None:
            # #3767: held from the read to the write, or one of two lists added at once is lost.
            row = await conn.fetchrow(
                "SELECT artifact_refs FROM cycle_runs WHERE run_id = $1 FOR UPDATE", run_id
            )
            if row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")

            # Python de-duplication preserving order (D5)
            existing = list(row["artifact_refs"])
            existing_set = set(existing)
            for aid in artifact_ids:
                if aid not in existing_set:
                    existing.append(aid)
                    existing_set.add(aid)

            await conn.execute(
                "UPDATE cycle_runs SET artifact_refs = $1 WHERE run_id = $2",
                existing,
                run_id,
            )

        await self._retry.transaction(self._pool, work, isolation="read_committed")
        return await self.get_run(run_id)

    # --- Gate decisions ---

    async def record_gate_decision(self, run_id: str, decision: GateDecision) -> Run:
        async def work(conn: Any) -> None:
            # 1. Load run + validate not terminal
            run_row = await conn.fetchrow(
                "SELECT status, cycle_id FROM cycle_runs WHERE run_id = $1 FOR UPDATE",
                run_id,
            )
            if run_row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")
            if RunStatus(run_row["status"]) in GATE_REJECTED_STATES:
                raise RunTerminalError(
                    f"Cannot record gate decision on gate-rejected run (status={run_row['status']})"
                )

            # 2. Validate gate_name exists in cycle's policy
            cycle_row = await conn.fetchrow(
                "SELECT task_flow_policy, cancelled FROM cycle_registry WHERE cycle_id = $1",
                run_row["cycle_id"],
            )
            if cycle_row is None:
                raise CycleNotFoundError(f"Cycle not found: {run_row['cycle_id']}")
            if cycle_row["cancelled"]:
                raise RunTerminalError(cancelled_cycle_refusal(run_row["cycle_id"]))
            policy = cycle_row["task_flow_policy"]
            gate_names = {g["name"] for g in policy.get("gates", ())}
            if decision.gate_name not in gate_names:
                raise ValidationError(f"Gate {decision.gate_name!r} not found in TaskFlowPolicy")

            # 3. Check existing decision for this gate
            existing = await conn.fetchrow(
                "SELECT decision FROM cycle_gate_decisions WHERE run_id = $1 AND gate_name = $2",
                run_id,
                decision.gate_name,
            )
            if existing is not None:
                if existing["decision"] == decision.decision:
                    # Idempotent — same decision is a no-op
                    return
                else:
                    raise GateAlreadyDecidedError(
                        f"Gate {decision.gate_name!r} already decided as {existing['decision']!r}"
                    )

            # 4. Insert new decision (decided_at is caller-provided, D4)
            try:
                await conn.execute(
                    "INSERT INTO cycle_gate_decisions "
                    "(run_id, gate_name, decision, decided_by, decided_at, notes, "
                    "waived_checks, waiver_reason) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
                    run_id,
                    decision.gate_name,
                    decision.decision,
                    decision.decided_by,
                    decision.decided_at,
                    decision.notes,
                    # NULL (no waiver) stays distinguishable from a recorded one
                    list(decision.waived_checks) if decision.waived_checks else None,
                    decision.waiver_reason,
                )
            except asyncpg.UniqueViolationError as err:
                # Safety net: concurrent race between two transactions
                raise GateAlreadyDecidedError(
                    f"Gate {decision.gate_name!r} already decided (concurrent race)"
                ) from err

        await self._retry.transaction(self._pool, work, isolation="read_committed")
        return await self.get_run(run_id)

    # --- Pulse Verification (SIP-0070) ---

    async def record_pulse_verification(self, run_id: str, record: PulseVerificationRecord) -> Run:
        """Persist a pulse verification record to Postgres."""
        async with self._retry.acquire(self._pool) as conn:
            # Validate run exists and is not terminal
            row = await conn.fetchrow("SELECT status FROM cycle_runs WHERE run_id = $1", run_id)
            if row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")
            if RunStatus(row["status"]) in TERMINAL_STATES:
                raise RunTerminalError(
                    f"Cannot record pulse verification on terminal run (status={row['status']})"
                )

            await conn.execute(
                "INSERT INTO pulse_verification_records "
                "(run_id, suite_id, boundary_id, cadence_interval_id, "
                "suite_outcome, repair_attempt, check_results, "
                "repair_task_refs, notes, recorded_at) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
                run_id,
                record.suite_id,
                record.boundary_id,
                record.cadence_interval_id,
                record.suite_outcome.value,
                record.repair_attempt_number,
                list(record.check_results),
                list(record.repair_task_refs),
                record.notes,
                record.recorded_at,
            )
        return await self.get_run(run_id)

    # --- Verification Summary (SIP-0096 Phase 3) ---

    async def record_run_verification_summary(
        self, run_id: str, summary: RunVerificationSummary
    ) -> None:
        """Persist a run's verification roll-up to Postgres (upsert, terminal-OK)."""
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow("SELECT 1 FROM cycle_runs WHERE run_id = $1", run_id)
            if row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")
            # Written at finalization (run is terminal), so no terminal guard. Upsert
            # so a re-finalize supersedes rather than colliding on the PK.
            await conn.execute(
                "INSERT INTO run_verification_summaries (run_id, verdict, summary) "
                "VALUES ($1, $2, $3) "
                "ON CONFLICT (run_id) DO UPDATE SET "
                "verdict = EXCLUDED.verdict, summary = EXCLUDED.summary, recorded_at = now()",
                run_id,
                summary.verdict.value,
                _verification_summary_to_dict(summary),
            )

    async def record_run_loop_summary(self, run_id: str, summary: RunLoopSummary) -> None:
        """Persist a run's loop facts to Postgres (SIP-0108 §4.1; upsert, terminal-OK)."""
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow("SELECT 1 FROM cycle_runs WHERE run_id = $1", run_id)
            if row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")
            await conn.execute(
                "INSERT INTO run_loop_summaries (run_id, summary_version, summary) "
                "VALUES ($1, $2, $3) "
                "ON CONFLICT (run_id) DO UPDATE SET summary_version = EXCLUDED.summary_version, "
                "summary = EXCLUDED.summary, recorded_at = now()",
                run_id,
                summary.summary_version,
                summary.to_dict(),
            )

    async def get_run_loop_summary(self, run_id: str) -> RunLoopSummary | None:
        """One run's persisted loop facts, or None (a run finalized before the row existed)."""
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow(
                "SELECT summary FROM run_loop_summaries WHERE run_id = $1", run_id
            )
        if row is None:
            return None
        return RunLoopSummary.from_dict(row["summary"])

    async def record_authoring_envelope(self, run_id: str, envelope: dict[str, Any]) -> bool:
        """Insert one authoring seam's replay envelope (SIP-0110 §0.11). A duplicate delivery of
        the same capture keeps the first row; returns whether this one was new."""
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow("SELECT 1 FROM cycle_runs WHERE run_id = $1", run_id)
            if row is None:
                raise RunNotFoundError(f"Run not found: {run_id}")
            status = await conn.execute(
                "INSERT INTO authoring_envelopes (envelope_id, run_id, task_id, task_type, seam, "
                "captured_at, messages_sha256, envelope) VALUES ($1, $2, $3, $4, $5, $6, $7, $8) "
                "ON CONFLICT (envelope_id) DO NOTHING",
                envelope_id(envelope),
                run_id,
                str(envelope["task_id"]),
                str(envelope["task_type"]),
                str(envelope["seam"]),
                datetime.fromisoformat(str(envelope["captured_at"])),
                str(envelope["messages_sha256"]),
                envelope,
            )
        return status.endswith(" 1")

    async def list_authoring_envelopes(self, run_id: str) -> list[dict[str, Any]]:
        """A run's recorded envelopes, in capture order."""
        async with self._retry.acquire(self._pool) as conn:
            rows = await conn.fetch(
                "SELECT envelope FROM authoring_envelopes WHERE run_id = $1 "
                "ORDER BY captured_at, envelope_id",
                run_id,
            )
        return [dict(row["envelope"]) for row in rows]

    async def get_authoring_envelopes(self, envelope_ids: Sequence[str]) -> list[dict[str, Any]]:
        """The recorded envelopes among ``envelope_ids``, in capture order."""
        if not envelope_ids:
            return []
        async with self._retry.acquire(self._pool) as conn:
            rows = await conn.fetch(
                "SELECT envelope FROM authoring_envelopes WHERE envelope_id = ANY($1::text[]) "
                "ORDER BY captured_at, envelope_id",
                list(envelope_ids),
            )
        return [dict(row["envelope"]) for row in rows]

    async def list_cycle_prompts(
        self, cycle_id: str, *, limit: int, offset: int
    ) -> list[CapturedPrompt]:
        """A page of the prompts a cycle's runs recorded, newest first. It opens no envelope: one
        can be megabytes, and Postgres refuses to look inside a document that holds a NUL."""
        async with self._retry.acquire(self._pool) as conn:
            rows = await conn.fetch(
                """
                SELECT a.envelope_id AS prompt_id, a.run_id, a.task_id, a.task_type,
                       a.captured_at, a.messages_sha256
                FROM authoring_envelopes AS a
                JOIN cycle_runs AS r ON r.run_id = a.run_id
                WHERE r.cycle_id = $1
                ORDER BY a.captured_at DESC, a.envelope_id
                LIMIT $2 OFFSET $3
                """,
                cycle_id,
                limit,
                offset,
            )
        return [CapturedPrompt(**dict(row)) for row in rows]

    async def get_cycle_prompt(
        self, cycle_id: str, prompt_id: str
    ) -> tuple[str, dict[str, Any]] | None:
        """One recorded envelope and its run, when a run of this cycle recorded it."""
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow(
                "SELECT a.run_id, a.envelope FROM authoring_envelopes AS a "
                "JOIN cycle_runs AS r ON r.run_id = a.run_id "
                "WHERE a.envelope_id = $1 AND r.cycle_id = $2",
                prompt_id,
                cycle_id,
            )
        return None if row is None else (row["run_id"], dict(row["envelope"]))

    async def record_failure_records(
        self, cycle_id: str, last_run_id: str, records: tuple[FailureRecord, ...]
    ) -> int:
        """Append one ending's failure-record set in one transaction (SIP-0109 §14).

        The cycle's row lock serializes two endings of one cycle, so each set takes the next
        index; the set row and its records commit together or not at all.
        """

        async def work(conn: Any) -> int:
            exists = await conn.fetchval(
                "SELECT 1 FROM cycle_registry WHERE cycle_id = $1 FOR UPDATE", cycle_id
            )
            if exists is None:
                raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
            set_index = await conn.fetchval(
                "SELECT COALESCE(MAX(set_index), 0) + 1 FROM cycle_failure_record_sets "
                "WHERE cycle_id = $1",
                cycle_id,
            )
            await conn.execute(
                "INSERT INTO cycle_failure_record_sets "
                "(cycle_id, set_index, last_run_id, registry_version, record_count, recorded_at) "
                "VALUES ($1, $2, $3, $4, $5, now())",
                cycle_id,
                set_index,
                last_run_id,
                ATTRIBUTION_REGISTRY_VERSION,
                len(records),
            )
            if records:
                await conn.executemany(
                    "INSERT INTO cycle_failure_records "
                    "(cycle_id, set_index, event_index, state, registry_version, event, "
                    "attribution_class, unasked_input, campaign_id, increment_id) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
                    [_failure_record_args(cycle_id, set_index, r) for r in records],
                )
            return set_index

        return await self._retry.transaction(self._pool, work)

    async def record_cycle_end(self, end: RecordedEnd) -> int:
        """Append one ending (SIP-0109 §12a, #1803). The cycle's row lock serializes two endings
        of one cycle, so each takes the next index."""

        async def work(conn: Any) -> int:
            exists = await conn.fetchval(
                "SELECT 1 FROM cycle_registry WHERE cycle_id = $1 FOR UPDATE", end.cycle_id
            )
            if exists is None:
                raise CycleNotFoundError(f"Cycle not found: {end.cycle_id}")
            end_index = await conn.fetchval(
                "SELECT COALESCE(MAX(end_index), 0) + 1 FROM cycle_ends WHERE cycle_id = $1",
                end.cycle_id,
            )
            await conn.execute(
                "INSERT INTO cycle_ends "
                "(cycle_id, end_index, last_run_id, stopped_because, detail, recorded_at) "
                "VALUES ($1, $2, $3, $4, $5, now())",
                end.cycle_id,
                end_index,
                end.last_run_id,
                end.stopped_because.value,
                end.detail,
            )
            return end_index

        return await self._retry.transaction(self._pool, work)

    async def get_cycle_end(self, cycle_id: str) -> RecordedEnd | None:
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow(
                "SELECT last_run_id, stopped_because, detail FROM cycle_ends WHERE cycle_id = $1 "
                "ORDER BY end_index DESC LIMIT 1",
                cycle_id,
            )
        if row is None:
            return None
        return RecordedEnd(
            cycle_id=cycle_id,
            last_run_id=row["last_run_id"],
            stopped_because=CycleStopReason(row["stopped_because"]),
            detail=row["detail"],
        )

    async def get_cycle_ends(self, cycle_ids: Sequence[str]) -> dict[str, RecordedEnd]:
        if not cycle_ids:
            return {}
        async with self._retry.acquire(self._pool) as conn:
            rows = await conn.fetch(
                "SELECT DISTINCT ON (cycle_id) cycle_id, last_run_id, stopped_because, detail "
                "FROM cycle_ends WHERE cycle_id = ANY($1) ORDER BY cycle_id, end_index DESC",
                list(cycle_ids),
            )
        return {
            row["cycle_id"]: RecordedEnd(
                cycle_id=row["cycle_id"],
                last_run_id=row["last_run_id"],
                stopped_because=CycleStopReason(row["stopped_because"]),
                detail=row["detail"],
            )
            for row in rows
        }

    async def get_failure_records(self, cycle_id: str) -> tuple[FailureRecord, ...] | None:
        async with self._retry.acquire(self._pool) as conn:
            set_index = await conn.fetchval(
                "SELECT MAX(set_index) FROM cycle_failure_record_sets WHERE cycle_id = $1",
                cycle_id,
            )
            if set_index is None:
                return None
            rows = await conn.fetch(
                "SELECT * FROM cycle_failure_records WHERE cycle_id = $1 AND set_index = $2 "
                "ORDER BY event_index",
                cycle_id,
                set_index,
            )
        return tuple(_row_to_failure_record(r) for r in rows)

    async def get_run_verification_summary(self, run_id: str) -> RunVerificationSummary | None:
        """One run's persisted verification roll-up, or None (#682)."""
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow(
                "SELECT summary FROM run_verification_summaries WHERE run_id = $1", run_id
            )
        if row is None:
            return None
        return _verification_summary_from_dict(row["summary"])

    async def list_run_verification_summaries(self, cycle_id: str) -> list[RunVerificationSummary]:
        """Return a cycle's persisted per-run verification summaries (SIP-0096 §10)."""
        async with self._retry.acquire(self._pool) as conn:
            rows = await conn.fetch(
                "SELECT rvs.summary FROM run_verification_summaries rvs "
                "JOIN cycle_runs r ON r.run_id = rvs.run_id "
                "WHERE r.cycle_id = $1 ORDER BY r.run_number",
                cycle_id,
            )
        return [_verification_summary_from_dict(row["summary"]) for row in rows]

    # --- Checkpoint (SIP-0079) ---

    async def save_checkpoint(
        self, checkpoint: RunCheckpoint, max_keep: int = 5, retain: bool = False
    ) -> None:
        """Persist a run checkpoint, pruning older checkpoints beyond max_keep."""

        async def work(conn: Any) -> None:
            await conn.execute(
                "INSERT INTO run_checkpoints "
                "(run_id, checkpoint_index, completed_task_ids, prior_outputs, "
                "artifact_refs, plan_delta_refs, created_at, retained) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
                checkpoint.run_id,
                checkpoint.checkpoint_index,
                list(checkpoint.completed_task_ids),
                checkpoint.prior_outputs,
                list(checkpoint.artifact_refs),
                list(checkpoint.plan_delta_refs),
                checkpoint.created_at,
                retain,
            )
            # Prune: keep only the latest max_keep checkpoints. SIP-0101
            # Slice 2: retained boundary checkpoints are never pruned —
            # unretained pruning is unchanged (window still counted over
            # ALL rows, so retention widens survival, never narrows it).
            await conn.execute(
                "DELETE FROM run_checkpoints WHERE run_id = $1 "
                "AND retained = FALSE "
                "AND checkpoint_index NOT IN ("
                "  SELECT checkpoint_index FROM run_checkpoints "
                "  WHERE run_id = $1 ORDER BY checkpoint_index DESC LIMIT $2"
                ")",
                checkpoint.run_id,
                max_keep,
            )

        await self._retry.transaction(self._pool, work)

    async def get_latest_checkpoint(self, run_id: str) -> RunCheckpoint | None:
        """Return the latest checkpoint for a run, or None."""
        async with self._retry.acquire(self._pool) as conn:
            row = await conn.fetchrow(
                "SELECT * FROM run_checkpoints WHERE run_id = $1 "
                "ORDER BY checkpoint_index DESC LIMIT 1",
                run_id,
            )
        if row is None:
            return None
        return self._row_to_checkpoint(row)

    async def list_checkpoints(self, run_id: str) -> list[RunCheckpoint]:
        """Return all checkpoints for a run, ordered by checkpoint_index ascending."""
        async with self._retry.acquire(self._pool) as conn:
            rows = await conn.fetch(
                "SELECT * FROM run_checkpoints WHERE run_id = $1 ORDER BY checkpoint_index ASC",
                run_id,
            )
        return [self._row_to_checkpoint(r) for r in rows]

    # --- Internal helpers ---

    def _row_to_cycle(self, row: asyncpg.Record) -> Cycle:
        """Reconstruct frozen Cycle from asyncpg Record."""
        tfp = row["task_flow_policy"]
        gates = tuple(
            Gate(
                name=g["name"],
                description=g["description"],
                after_task_types=tuple(g["after_task_types"]),
            )
            for g in tfp.get("gates", ())
        )
        applied = row["applied_defaults"] or {}
        overrides = row["execution_overrides"] or {}
        experiment = row["experiment_context"] or {}
        return Cycle(
            cycle_id=row["cycle_id"],
            project_id=row["project_id"],
            created_at=row["created_at"],
            created_by=row["created_by"],
            prd_ref=row["prd_ref"],
            squad_profile_id=row["squad_profile_id"],
            squad_profile_snapshot_ref=row["squad_profile_snapshot_ref"],
            task_flow_policy=TaskFlowPolicy(mode=tfp["mode"], gates=gates),
            build_strategy=row["build_strategy"],
            applied_defaults=applied,
            execution_overrides=overrides,
            expected_artifact_types=tuple(row["expected_artifact_types"] or []),
            experiment_context=experiment,
            request_profile=row["request_profile"],
            framework_version=row["framework_version"],
            framework_git_sha=row["framework_git_sha"],
            deploy_id=row["deploy_id"],
            campaign_id=row["campaign_id"],
            kind=row["kind"],
            increment_id=row["increment_id"],
            source_context=(
                parse_source_context(row["source_context"])
                if row["source_context"] is not None
                else None
            ),
            skillset_record=row["skillset_record"],
            notes=row["notes"],
            cancelled=row["cancelled"],
            cancelled_by=row["cancelled_by"],
        )

    def _assemble_run(
        self,
        row: asyncpg.Record,
        gate_rows: list,
        hold_rows: Sequence[Any] = (),
        halt_row: Any = None,
    ) -> Run:
        """Reconstruct frozen Run from row + gate decision rows."""
        gate_decisions = tuple(
            GateDecision(
                gate_name=g["gate_name"],
                decision=g["decision"],
                decided_by=g["decided_by"],
                decided_at=g["decided_at"],
                notes=g.get("notes"),
                # #682: absent column (pre-migration reads) and NULL both mean
                # "no waiver" — the model's empty defaults
                waived_checks=tuple(g.get("waived_checks") or ()),
                waiver_reason=g.get("waiver_reason"),
            )
            for g in gate_rows
        )
        return Run(
            run_id=row["run_id"],
            cycle_id=row["cycle_id"],
            run_number=row["run_number"],
            status=row["status"],
            initiated_by=row["initiated_by"],
            resolved_config_hash=row["resolved_config_hash"],
            resolved_config_ref=row.get("resolved_config_ref"),
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            gate_decisions=gate_decisions,
            artifact_refs=tuple(row["artifact_refs"] or []),
            workload_type=row.get("workload_type"),
            failure_reason=row.get("failure_reason"),
            binding_holds=tuple(
                BindingHold(
                    hold_id=h["hold_id"],
                    task_id=h["task_id"],
                    task_type=h["task_type"],
                    unresolved=tuple(tuple(u) for u in h["unresolved"]),
                    held_at=h["held_at"],
                    released_at=h["released_at"],
                    cause=h["cause"],
                    sections=tuple(h["sections"]),
                )
                for h in hold_rows
            ),
            halt=(
                RunHalt(
                    record_id=halt_row["record_id"],
                    requested_by=halt_row["requested_by"],
                    why=halt_row["why"],
                    requested_at=halt_row["requested_at"],
                    restart_from_task_id=halt_row["restart_from_task_id"],
                    restart_run_id=halt_row["restart_run_id"],
                )
                if halt_row is not None
                else None
            ),
        )

    def _row_to_checkpoint(self, row: asyncpg.Record) -> RunCheckpoint:
        """Reconstruct frozen RunCheckpoint from asyncpg Record."""
        return RunCheckpoint(
            run_id=row["run_id"],
            checkpoint_index=row["checkpoint_index"],
            completed_task_ids=tuple(row["completed_task_ids"]),
            prior_outputs=row["prior_outputs"],
            artifact_refs=tuple(row["artifact_refs"]),
            plan_delta_refs=tuple(row["plan_delta_refs"]),
            created_at=row["created_at"],
        )


# --- Helpers ---


def _policy_to_dict(policy: TaskFlowPolicy) -> dict:
    """Serialize TaskFlowPolicy to JSON-compatible dict."""
    return {
        "mode": policy.mode,
        "gates": [
            {
                "name": g.name,
                "description": g.description,
                "after_task_types": list(g.after_task_types),
            }
            for g in policy.gates
        ],
    }


def _verification_summary_to_dict(summary: RunVerificationSummary) -> dict:
    """Serialize a RunVerificationSummary to a JSON-compatible dict (SIP-0096 §10).

    Explicit (not ``dataclasses.asdict``) so the stored shape is a stable contract
    the CycleOutcome roll-up (slice 2b) reconstructs from. ``unverified`` carries
    each not-executed check's reason so disclosure survives the round-trip (§6.6.3).
    """
    return {
        "verdict": summary.verdict.value,
        "verified": list(summary.verified),
        "failed": list(summary.failed),
        # #500: failed entries disclose their reasons, same as unverified always has.
        "failed_detail": [
            {
                "check_id": f.check_id,
                "reason": f.reason,
                "required": f.required,
                # SIP-0096 §17a: a disputed failure says so, and by whom.
                **(
                    {"contested": {"by": f.contested.by, "reason": f.contested.reason}}
                    if f.contested is not None
                    else {}
                ),
            }
            for f in summary.failed_detail
        ],
        "unverified": [
            {"check_id": u.check_id, "reason": u.reason, "required": u.required}
            for u in summary.unverified
        ],
        "required_unmet": list(summary.required_unmet),
        "executed_count": summary.executed_count,
        "passed_count": summary.passed_count,
        # SIP-0098 98.4 criterion coverage — was omitted here, so stored summaries
        # reconstructed to 0/0 coverage and any roll-up counting yield from
        # Postgres (rather than the in-memory summary) undercounted (#500).
        "criteria_verified": list(summary.criteria_verified),
        "criteria_total": list(summary.criteria_total),
        # #1021: which shortfalls produced NO evidence at all, as opposed to evidence
        # that went adverse. Derivable only here — the reader cannot recover it from
        # the other lists, which is the whole complaint.
        "criteria_unevidenced": list(summary.criteria_unevidenced),
        # #1002: the bounded inspected-set references. Stored so the question
        # "did this detector ever see the file?" is answerable from any run
        # after the fact — which was the whole point of computing it.
        "inspections": [
            {
                "check_id": i.check_id,
                "subject": i.subject,
                "subject_ref": i.subject_ref,
                "subject_count": i.subject_count,
            }
            for i in summary.inspections
        ],
        "required_not_owed": list(summary.required_not_owed),
        "criteria_kept_over_environment_skip": list(summary.criteria_kept_over_environment_skip),
    }


def _contest_from_dict(d: Any) -> Contest | None:
    if not isinstance(d, dict) or not d.get("reason"):
        return None
    return Contest(by=d.get("by"), reason=str(d["reason"]))


def _verification_summary_from_dict(d: dict) -> RunVerificationSummary:
    """Reconstruct a RunVerificationSummary from its stored dict (inverse of _..to_dict).

    The read side of the slice-2a contract, feeding the derive-on-read cycle roll-up.
    """
    return RunVerificationSummary(
        verdict=RunVerdict(d["verdict"]),
        verified=tuple(d.get("verified", [])),
        failed=tuple(d.get("failed", [])),
        failed_detail=tuple(
            FailedCheck(
                check_id=f["check_id"],
                reason=f["reason"],
                required=bool(f["required"]),
                contested=_contest_from_dict(f.get("contested")),
            )
            for f in d.get("failed_detail", [])
        ),
        unverified=tuple(
            UnverifiedCheck(
                check_id=u["check_id"], reason=u["reason"], required=bool(u["required"])
            )
            for u in d.get("unverified", [])
        ),
        required_unmet=tuple(d.get("required_unmet", [])),
        executed_count=int(d.get("executed_count", 0)),
        passed_count=int(d.get("passed_count", 0)),
        criteria_verified=tuple(d.get("criteria_verified", [])),
        criteria_total=tuple(d.get("criteria_total", [])),
        criteria_unevidenced=tuple(d.get("criteria_unevidenced", [])),
        required_not_owed=tuple(d.get("required_not_owed", [])),
        criteria_kept_over_environment_skip=tuple(d.get("criteria_kept_over_environment_skip", [])),
        inspections=tuple(
            CheckInspection(
                check_id=i["check_id"],
                subject=i.get("subject"),
                subject_ref=i.get("subject_ref"),
                subject_count=(None if i.get("subject_count") is None else int(i["subject_count"])),
            )
            for i in d.get("inspections", [])
        ),
    )


def _failure_record_args(cycle_id: str, set_index: int, record: FailureRecord) -> tuple:
    return (
        cycle_id,
        set_index,
        record.event_index,
        record.state.value,
        record.registry_version,
        dataclasses.asdict(record.event) if record.event is not None else None,
        record.attribution_class.value if record.attribution_class else None,
        record.unasked_input,
        record.campaign_id,
        record.increment_id,
    )


def _row_to_failure_record(row: asyncpg.Record) -> FailureRecord:
    return FailureRecord(
        cycle_id=row["cycle_id"],
        event_index=row["event_index"],
        state=FailureRecordState(row["state"]),
        registry_version=row["registry_version"],
        event=FailureEvent(**row["event"]) if row["event"] is not None else None,
        attribution_class=(
            AttributionClass(row["attribution_class"]) if row["attribution_class"] else None
        ),
        unasked_input=row["unasked_input"],
        campaign_id=row["campaign_id"],
        increment_id=row["increment_id"],
    )
