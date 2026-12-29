"""
Tests for PostgresCycleRegistry adapter (asyncpg-backed CycleRegistryPort).

NOTE: Unit tests only assert SQL call patterns and exception mapping.
Concurrency, locking, and uniqueness are validated by integration tests (Phase 3).
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from adapters.persistence.transient import TransientRetry
from squadops.cycles.models import (
    Cycle,
    CycleNotFoundError,
    CycleStatus,
    Gate,
    GateAlreadyDecidedError,
    GateDecision,
    IllegalStateTransitionError,
    Run,
    RunNotFoundError,
    RunStatus,
    RunTerminalError,
    TaskFlowPolicy,
    ValidationError,
)

#: #1976: one try, so a test sees the registry's own behaviour, never a retry.
ONE_TRY = TransientRetry(attempts=1, backoff_seconds=0.0)

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

_POLICY = TaskFlowPolicy(
    mode="sequential",
    gates=(Gate(name="qa_gate", description="QA check", after_task_types=("dev",)),),
)

_CYCLE = Cycle(
    cycle_id="cyc_001",
    project_id="proj_1",
    created_at=NOW,
    created_by="admin",
    prd_ref=None,
    squad_profile_id="full",
    squad_profile_snapshot_ref="sha256:abc",
    task_flow_policy=_POLICY,
    build_strategy="fresh",
)

_RUN = Run(
    run_id="run_001",
    cycle_id="cyc_001",
    run_number=1,
    status="queued",
    initiated_by="api",
    resolved_config_hash="hash123",
)


# ---------------------------------------------------------------------------
# Async context-manager fakes (asyncpg.Pool.acquire is *not* a coroutine)
# ---------------------------------------------------------------------------


class _FakeAcquireCtx:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


class _FakeTxnCtx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _make_pool(conn):
    pool = MagicMock()
    pool.acquire.return_value = _FakeAcquireCtx(conn)
    return pool


def _make_conn():
    conn = AsyncMock()
    conn.transaction = MagicMock(return_value=_FakeTxnCtx())
    return conn


# ---------------------------------------------------------------------------
# Mock asyncpg Record helpers (dict-like since adapter uses row["field"])
# ---------------------------------------------------------------------------


def _cycle_row(**overrides):
    base = {
        "cycle_id": "cyc_001",
        "project_id": "proj_1",
        "created_at": NOW,
        "created_by": "admin",
        "prd_ref": None,
        "squad_profile_id": "full",
        "squad_profile_snapshot_ref": "sha256:abc",
        "task_flow_policy": {
            "mode": "sequential",
            "gates": [
                {
                    "name": "qa_gate",
                    "description": "QA check",
                    "after_task_types": ["dev"],
                }
            ],
        },
        "build_strategy": "fresh",
        "applied_defaults": {},
        "execution_overrides": {},
        "expected_artifact_types": [],
        "experiment_context": {},
        "request_profile": None,
        "framework_version": None,
        "framework_git_sha": None,
        "deploy_id": None,  # #1720, migration 1051
        "campaign_id": None,  # SIP-0109 #1799, migration 1610
        "kind": None,
        "increment_id": None,  # #2578, migration 1699
        # SIP-0112 contract 1: a sample application's cycle pins no source.
        "source_context": None,
        "skillset_record": None,  # SIP-0116 §10, migration 2200
        "notes": None,
        "cancelled": False,
        "cancelled_by": None,
    }
    base.update(overrides)
    return base


def _run_row(**overrides):
    base = {
        "run_id": "run_001",
        "cycle_id": "cyc_001",
        "run_number": 1,
        "status": "queued",
        "initiated_by": "api",
        "resolved_config_hash": "hash123",
        "resolved_config_ref": None,
        "started_at": None,
        "finished_at": None,
        "artifact_refs": [],
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Test class
# ---------------------------------------------------------------------------


class TestPostgresCycleRegistry:
    # NOTE: Unit tests only assert SQL call patterns and exception mapping.
    # Concurrency, locking, and uniqueness are validated by integration tests (Phase 3).

    @pytest.fixture
    def conn(self):
        return _make_conn()

    @pytest.fixture
    def pool(self, conn):
        return _make_pool(conn)

    @pytest.fixture
    def registry(self, pool):
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        return PostgresCycleRegistry(pool, ONE_TRY)

    # ------------------------------------------------------------------
    # 1. create_cycle — verify INSERT called with correct params
    # ------------------------------------------------------------------

    async def test_create_cycle_inserts_row(self, registry, conn):
        conn.execute.return_value = None

        result = await registry.create_cycle(_CYCLE)

        assert result is _CYCLE
        conn.execute.assert_awaited_once()
        sql = conn.execute.call_args[0][0]
        assert "INSERT INTO cycle_registry" in sql
        # Verify positional params ($1 ... $15)
        args = conn.execute.call_args[0][1:]
        assert args[0] == "cyc_001"  # cycle_id
        assert args[1] == "proj_1"  # project_id
        assert args[2] == NOW  # created_at
        assert args[3] == "admin"  # created_by
        assert args[4] is None  # prd_ref
        assert args[5] == "full"  # squad_profile_id
        assert args[6] == "sha256:abc"  # squad_profile_snapshot_ref
        # task_flow_policy travels as a dict — the pool's codec encodes it (#577)
        policy_dict = args[7]
        assert policy_dict["mode"] == "sequential"
        assert policy_dict["gates"][0]["name"] == "qa_gate"
        assert args[8] == "fresh"  # build_strategy

    # ------------------------------------------------------------------
    # 2. get_cycle — not found raises CycleNotFoundError
    # ------------------------------------------------------------------

    async def test_get_cycle_not_found(self, registry, conn):
        conn.fetchrow.return_value = None

        with pytest.raises(CycleNotFoundError, match="cyc_999"):
            await registry.get_cycle("cyc_999")

        conn.fetchrow.assert_awaited_once()
        sql = conn.fetchrow.call_args[0][0]
        assert "SELECT * FROM cycle_registry" in sql

    # ------------------------------------------------------------------
    # 3. get_cycle — reconstructs frozen dataclass from JSONB row
    # ------------------------------------------------------------------

    async def test_get_cycle_reconstructs_frozen_dataclass(self, registry, conn):
        conn.fetchrow.return_value = _cycle_row()

        cycle = await registry.get_cycle("cyc_001")

        assert isinstance(cycle, Cycle)
        assert cycle.cycle_id == "cyc_001"
        assert cycle.project_id == "proj_1"
        assert cycle.created_at == NOW
        assert isinstance(cycle.task_flow_policy, TaskFlowPolicy)
        assert cycle.task_flow_policy.mode == "sequential"
        assert len(cycle.task_flow_policy.gates) == 1
        gate = cycle.task_flow_policy.gates[0]
        assert isinstance(gate, Gate)
        assert gate.name == "qa_gate"
        assert gate.after_task_types == ("dev",)

    async def test_a_cycles_skillset_record_is_stored_and_read_back_whole(self, registry, conn):
        """SIP-0116 §10. Bug caught: the INSERT or the row reader dropping the record, so a
        cycle that was created with one reads ``None`` and its digest can't be checked."""
        record = {"schema": "squadops.skillset-record/v1", "requirements": [], "digest": "d1"}
        conn.execute.return_value = None

        await registry.create_cycle(replace(_CYCLE, skillset_record=record))

        sql, *args = conn.execute.call_args[0]
        assert sql.count("$") == len(args)
        assert (
            args[
                sql.split("(")[1].split(")")[0].replace(" ", "").split(",").index("skillset_record")
            ]
            == record
        )

        conn.fetchrow.return_value = _cycle_row(skillset_record=record)
        assert (await registry.get_cycle("cyc_001")).skillset_record == record
        conn.fetchrow.return_value = _cycle_row()
        assert (await registry.get_cycle("cyc_001")).skillset_record is None

    async def test_create_cycle_persists_request_profile(self, registry, conn):
        """Catches the INSERT dropping the cycle-level request-profile provenance."""
        conn.execute.return_value = None

        await registry.create_cycle(replace(_CYCLE, request_profile="selftest"))

        sql = conn.execute.call_args[0][0]
        assert "request_profile" in sql
        args = conn.execute.call_args[0][1:]
        assert args[14] == "selftest"  # $15

    async def test_create_cycle_persists_code_lineage(self, registry, conn):
        """#80: catches the INSERT dropping the version or commit a cycle was created on."""
        conn.execute.return_value = None

        await registry.create_cycle(
            replace(_CYCLE, framework_version="1.7.5", framework_git_sha="072672ef-dirty")
        )

        sql = conn.execute.call_args[0][0]
        assert "framework_version, framework_git_sha" in sql
        args = conn.execute.call_args[0][1:]
        assert (args[15], args[16]) == ("1.7.5", "072672ef-dirty")  # $16, $17

    @pytest.mark.parametrize(
        ("version", "sha"),
        [("1.7.5", "072672ef"), (None, None)],
        ids=["stamped", "created-before-80"],
    )
    async def test_get_cycle_reads_code_lineage(self, registry, conn, version, sha):
        """#80: a stamped row reads back; a row from before the columns reads as unknown,
        never as an empty string a reader could take for a value."""
        conn.fetchrow.return_value = _cycle_row(framework_version=version, framework_git_sha=sha)

        cycle = await registry.get_cycle("cyc_001")

        assert (cycle.framework_version, cycle.framework_git_sha) == (version, sha)

    async def test_get_cycle_reads_request_profile(self, registry, conn):
        """Catches _row_to_cycle not mapping the request_profile column back."""
        conn.fetchrow.return_value = _cycle_row(request_profile="selftest")

        cycle = await registry.get_cycle("cyc_001")

        assert cycle.request_profile == "selftest"

    # ------------------------------------------------------------------
    # 4. create_run — cancelled cycle raises IllegalStateTransitionError
    # ------------------------------------------------------------------

    async def test_create_run_on_cancelled_cycle_raises(self, registry, conn):
        conn.fetchrow.return_value = {"cancelled": True}

        with pytest.raises(IllegalStateTransitionError, match="cancelled cycle"):
            await registry.create_run(_RUN)

        # Verify FOR UPDATE lock SQL
        sql = conn.fetchrow.call_args[0][0]
        assert "FOR UPDATE" in sql
        assert "cancelled" in sql.lower()

    async def test_a_run_number_lost_to_a_concurrent_allocation_is_allocated_again(
        self, conn, pool
    ):
        """#1976, entered at the registry's create_run. Bug caught: two runs created at once for one
        cycle, the serializable transaction rolled back (40001), and the caller handed the failure
        when the next try would have allocated the following number."""
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        conn.fetchrow.return_value = {"cancelled": False}
        conn.fetchval.side_effect = [asyncpg.SerializationError("40001"), 3]
        registry = PostgresCycleRegistry(pool, TransientRetry(attempts=2, backoff_seconds=0.0))

        created = await registry.create_run(_RUN)

        assert created.run_number == 3
        assert conn.execute.await_count == 1  # the insert, from the second try only
        assert conn.transaction.call_args.kwargs == {"isolation": "serializable"}

    @pytest.mark.parametrize(
        ("constraint", "attempts", "outcome"),
        [
            ("cycle_runs_cycle_id_run_number_key", 2, 4),
            ("cycle_runs_cycle_id_run_number_key", 1, asyncpg.UniqueViolationError),
            ("cycle_runs_pkey", 2, asyncpg.UniqueViolationError),
        ],
        ids=[
            "the-number-taken-is-allocated-again",
            "tries-spent",
            "a-duplicate-run-id-is-never-retried",
        ],
    )
    async def test_a_run_number_another_create_took_first_is_allocated_again(
        self, conn, pool, constraint, attempts, outcome
    ):
        """#1976, as CI's Postgres showed: two runs created at once read the same highest number
        in their own snapshots, and the second insert meets the unique index. Bugs caught: that
        race handed to the caller; or a duplicate run id, a caller's error, retried as if it
        were one."""
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        taken = asyncpg.UniqueViolationError("duplicate key value violates unique constraint")
        taken.constraint_name = constraint
        conn.fetchrow.return_value = {"cancelled": False}
        conn.fetchval.side_effect = [3, 4]
        conn.execute.side_effect = [taken, None]
        registry = PostgresCycleRegistry(
            pool, TransientRetry(attempts=attempts, backoff_seconds=0.0)
        )

        if outcome is asyncpg.UniqueViolationError:
            with pytest.raises(asyncpg.UniqueViolationError) as raised:
                await registry.create_run(_RUN)
            assert raised.value is taken
            assert conn.execute.await_count == 1
        else:
            assert (await registry.create_run(_RUN)).run_number == outcome

    async def test_a_status_write_whose_connection_was_lost_is_never_sent_again(self, conn, pool):
        """#1976: the update may have committed before the connection dropped, so the registry
        raises it rather than writing again, even with tries to spare."""
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        conn.fetchrow.return_value = {"status": "queued"}
        conn.execute.side_effect = asyncpg.ConnectionDoesNotExistError("closed mid-operation")
        registry = PostgresCycleRegistry(pool, TransientRetry(attempts=3, backoff_seconds=0.0))

        with pytest.raises(asyncpg.ConnectionDoesNotExistError):
            await registry.update_run_status("run_001", RunStatus.RUNNING)
        assert conn.execute.await_count == 1

    # ------------------------------------------------------------------
    # 5. create_run — allocates run_number under lock (FOR UPDATE + MAX+1)
    # ------------------------------------------------------------------

    async def test_create_run_allocates_run_number_under_lock(self, registry, conn):
        # First fetchrow: cycle row (not cancelled)
        conn.fetchrow.return_value = {"cancelled": False}
        # fetchval: COALESCE(MAX(run_number), 0) + 1 = 3
        conn.fetchval.return_value = 3
        conn.execute.return_value = None

        result = await registry.create_run(_RUN)

        # Caller's run_number (1) is ignored; DB-allocated (3) is returned
        assert result.run_number == 3
        assert result.run_id == "run_001"

        # Verify FOR UPDATE on cycle row
        fetchrow_sql = conn.fetchrow.call_args[0][0]
        assert "FOR UPDATE" in fetchrow_sql

        # Verify COALESCE(MAX(run_number), 0) + 1 SQL shape
        fetchval_sql = conn.fetchval.call_args[0][0]
        assert "COALESCE" in fetchval_sql
        assert "MAX(run_number)" in fetchval_sql
        assert "+ 1" in fetchval_sql

        # Verify INSERT INTO cycle_runs with allocated run_number
        execute_sql = conn.execute.call_args[0][0]
        assert "INSERT INTO cycle_runs" in execute_sql
        insert_args = conn.execute.call_args[0][1:]
        assert insert_args[0] == "run_001"  # run_id
        assert insert_args[1] == "cyc_001"  # cycle_id
        assert insert_args[2] == 3  # allocated run_number (not caller's 1)

    # ------------------------------------------------------------------
    # 6. create_run — cycle not found raises CycleNotFoundError
    # ------------------------------------------------------------------

    async def test_create_run_cycle_not_found(self, registry, conn):
        conn.fetchrow.return_value = None

        with pytest.raises(CycleNotFoundError, match="cyc_001"):
            await registry.create_run(_RUN)

    # ------------------------------------------------------------------
    # 7. update_run_status — sets started_at on RUNNING via COALESCE
    # ------------------------------------------------------------------

    async def test_update_run_status_sets_started_at_on_running(self, registry, conn):
        # First call: fetchrow for current status
        conn.fetchrow.side_effect = [
            {"status": "queued"},  # current status lookup
            _run_row(status="running"),  # get_run after update (row)
        ]
        conn.fetch.return_value = []  # gate_rows for get_run
        conn.execute.return_value = None

        await registry.update_run_status("run_001", RunStatus.RUNNING)

        # Find the UPDATE execute call
        execute_calls = conn.execute.call_args_list
        assert len(execute_calls) >= 1
        update_sql = execute_calls[0][0][0]
        assert "UPDATE cycle_runs SET status" in update_sql
        assert "COALESCE(started_at, now())" in update_sql
        # Should NOT contain finished_at
        assert "finished_at" not in update_sql

    # ------------------------------------------------------------------
    # 8. update_run_status — sets finished_at on terminal states
    # ------------------------------------------------------------------

    @pytest.mark.parametrize(
        "terminal_status",
        [
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
        ],
    )
    async def test_update_run_status_sets_finished_at_on_terminal(
        self, registry, conn, terminal_status
    ):
        # Map each terminal status to a valid source status
        source_map = {
            RunStatus.COMPLETED: "running",
            RunStatus.FAILED: "running",
            RunStatus.CANCELLED: "running",
        }
        conn.fetchrow.side_effect = [
            {"status": source_map[terminal_status]},  # current status
            _run_row(status=terminal_status.value),  # get_run row
        ]
        conn.fetch.return_value = []  # gate_rows
        conn.execute.return_value = None

        await registry.update_run_status("run_001", terminal_status)

        execute_calls = conn.execute.call_args_list
        update_sql = execute_calls[0][0][0]
        assert "COALESCE(finished_at, now())" in update_sql
        # Should NOT set started_at in this branch
        assert "started_at" not in update_sql

    # ------------------------------------------------------------------
    # 9. update_run_status — not found raises RunNotFoundError
    # ------------------------------------------------------------------

    async def test_update_run_status_not_found(self, registry, conn):
        conn.fetchrow.return_value = None

        with pytest.raises(RunNotFoundError, match="run_999"):
            await registry.update_run_status("run_999", RunStatus.RUNNING)

    # ------------------------------------------------------------------
    # 10. append_artifact_refs — preserves order and deduplicates
    # ------------------------------------------------------------------

    async def test_append_artifact_refs_preserves_order(self, registry, conn):
        # First fetchrow: existing artifact_refs
        conn.fetchrow.side_effect = [
            {"artifact_refs": ["a", "b"]},  # existing refs
            _run_row(artifact_refs=["a", "b", "c"]),  # get_run row after update
        ]
        conn.fetch.return_value = []  # gate_rows for get_run
        conn.execute.return_value = None

        await registry.append_artifact_refs("run_001", ("c", "a"))

        # Verify UPDATE with merged list preserving order: [a, b, c]
        execute_calls = conn.execute.call_args_list
        update_sql = execute_calls[0][0][0]
        assert "UPDATE cycle_runs SET artifact_refs" in update_sql
        # The merged list passed as $1 should be [a, b, c] — 'a' not re-added
        merged = execute_calls[0][0][1]
        assert merged == ["a", "b", "c"]

    # ------------------------------------------------------------------
    # 11. append_artifact_refs — not found raises RunNotFoundError
    # ------------------------------------------------------------------

    async def test_append_artifact_refs_not_found(self, registry, conn):
        conn.fetchrow.return_value = None

        with pytest.raises(RunNotFoundError, match="run_001"):
            await registry.append_artifact_refs("run_001", ("art_1",))

    # ------------------------------------------------------------------
    # 12. record_gate_decision — inserts new decision
    # ------------------------------------------------------------------

    async def test_record_gate_decision_inserts_new(self, registry, conn):
        decision = GateDecision(
            gate_name="qa_gate",
            decision="approved",
            decided_by="operator",
            decided_at=NOW,
        )

        # Sequence of fetchrow calls within record_gate_decision:
        # 1. run_row (FOR UPDATE) — status + cycle_id
        # 2. cycle_row — task_flow_policy
        # 3. existing gate decision — None (new)
        # Then get_run calls fetchrow again for the run + fetch for gate_rows
        conn.fetchrow.side_effect = [
            {"status": "running", "cycle_id": "cyc_001"},  # run FOR UPDATE
            {
                "cancelled": False,
                "cancelled_by": None,
                "task_flow_policy": {
                    "mode": "sequential",
                    "gates": [
                        {"name": "qa_gate", "description": "QA check", "after_task_types": ["dev"]}
                    ],
                },
            },  # cycle policy
            None,  # no existing gate decision
            _run_row(status="running"),  # get_run row
        ]
        conn.fetch.return_value = []  # gate_rows for get_run
        conn.execute.return_value = None

        await registry.record_gate_decision("run_001", decision)

        # Verify INSERT INTO cycle_gate_decisions was called
        execute_calls = conn.execute.call_args_list
        assert len(execute_calls) >= 1
        insert_sql = execute_calls[0][0][0]
        assert "INSERT INTO cycle_gate_decisions" in insert_sql
        insert_args = execute_calls[0][0][1:]
        assert insert_args[0] == "run_001"  # run_id
        assert insert_args[1] == "qa_gate"  # gate_name
        assert insert_args[2] == "approved"  # decision
        assert insert_args[3] == "operator"  # decided_by
        assert insert_args[4] == NOW  # decided_at

    # ------------------------------------------------------------------
    # 13. record_gate_decision — idempotent (same decision is no-op)
    # ------------------------------------------------------------------

    async def test_record_gate_decision_idempotent(self, registry, conn):
        decision = GateDecision(
            gate_name="qa_gate",
            decision="approved",
            decided_by="operator",
            decided_at=NOW,
        )

        conn.fetchrow.side_effect = [
            {"status": "running", "cycle_id": "cyc_001"},  # run FOR UPDATE
            {
                "cancelled": False,
                "cancelled_by": None,
                "task_flow_policy": {
                    "mode": "sequential",
                    "gates": [
                        {"name": "qa_gate", "description": "QA", "after_task_types": ["dev"]}
                    ],
                },
            },  # cycle policy
            {"decision": "approved"},  # existing — same decision
            _run_row(status="running"),  # get_run row
        ]
        conn.fetch.return_value = []  # gate_rows for get_run

        await registry.record_gate_decision("run_001", decision)

        # No INSERT should have been called — idempotent no-op
        conn.execute.assert_not_awaited()

    # ------------------------------------------------------------------
    # 14. record_gate_decision — conflicting decision raises
    # ------------------------------------------------------------------

    async def test_record_gate_decision_conflict_raises(self, registry, conn):
        decision = GateDecision(
            gate_name="qa_gate",
            decision="rejected",
            decided_by="operator",
            decided_at=NOW,
        )

        conn.fetchrow.side_effect = [
            {"status": "running", "cycle_id": "cyc_001"},  # run FOR UPDATE
            {
                "cancelled": False,
                "cancelled_by": None,
                "task_flow_policy": {
                    "mode": "sequential",
                    "gates": [
                        {"name": "qa_gate", "description": "QA", "after_task_types": ["dev"]}
                    ],
                },
            },  # cycle policy
            {"decision": "approved"},  # existing — different decision
        ]

        with pytest.raises(GateAlreadyDecidedError, match="qa_gate"):
            await registry.record_gate_decision("run_001", decision)

    # ------------------------------------------------------------------
    # 15. record_gate_decision — unknown gate raises ValidationError
    # ------------------------------------------------------------------

    async def test_record_gate_decision_unknown_gate_raises(self, registry, conn):
        decision = GateDecision(
            gate_name="nonexistent_gate",
            decision="approved",
            decided_by="operator",
            decided_at=NOW,
        )

        conn.fetchrow.side_effect = [
            {"status": "running", "cycle_id": "cyc_001"},  # run FOR UPDATE
            {
                "cancelled": False,
                "cancelled_by": None,
                "task_flow_policy": {
                    "mode": "sequential",
                    "gates": [
                        {"name": "qa_gate", "description": "QA", "after_task_types": ["dev"]}
                    ],
                },
            },  # cycle policy — does NOT contain "nonexistent_gate"
        ]

        with pytest.raises(ValidationError, match="nonexistent_gate"):
            await registry.record_gate_decision("run_001", decision)

    # ------------------------------------------------------------------
    # 16. record_gate_decision — terminal run raises RunTerminalError
    # ------------------------------------------------------------------

    @pytest.mark.parametrize("rejected_status", ["failed", "cancelled"])
    async def test_record_gate_decision_gate_rejected_run_raises(
        self, registry, conn, rejected_status
    ):
        """GATE_REJECTED_STATES (failed/cancelled) raise RunTerminalError."""
        decision = GateDecision(
            gate_name="qa_gate",
            decision="approved",
            decided_by="operator",
            decided_at=NOW,
        )

        conn.fetchrow.side_effect = [
            {"status": rejected_status, "cycle_id": "cyc_001"},
        ]

        with pytest.raises(RunTerminalError, match="gate-rejected run"):
            await registry.record_gate_decision("run_001", decision)

    # ------------------------------------------------------------------
    # 17. list_cycles — each batch's runs and endings read together, then the cycle's reading
    # ------------------------------------------------------------------

    async def test_list_cycles_with_status_filter(self, registry, conn):
        """#1976. Bug caught: a cycle's runs read one cycle at a time (N+1), so a status filter
        over a project of 694 cycles made 694 more queries. A batch costs five reads whatever
        its size: its runs, their gate decisions, holds and halts, and its recorded endings
        (#3224)."""
        row_active = _cycle_row(cycle_id="cyc_001", cancelled=False)
        row_created = _cycle_row(cycle_id="cyc_002", cancelled=False)
        gate = {
            "run_id": "run_001",
            "gate_name": "qa_gate",
            "decision": "approved",
            "decided_by": "op",
            "decided_at": NOW,
            "notes": None,
        }
        # cyc_001 has a queued run (ACTIVE); cyc_002 has none (CREATED)
        conn.fetch.side_effect = [
            [row_active, row_created],  # the batch of cycle rows
            [_run_row(run_id="run_001", cycle_id="cyc_001", status="queued")],  # its runs
            [gate],  # their gate decisions
            [],  # their binding holds
            [],  # their halts
            [],  # its recorded endings: none
        ]

        result = await registry.list_cycles("proj_1", status=CycleStatus.ACTIVE)

        assert [c.cycle_id for c in result] == ["cyc_001"]
        main_fetch_sql = conn.fetch.call_args_list[0][0][0]
        assert "ORDER BY created_at DESC" in main_fetch_sql
        assert "LIMIT" in main_fetch_sql
        assert "OFFSET" in main_fetch_sql
        runs_sql, run_ids = conn.fetch.call_args_list[1][0][:2]
        assert "PARTITION BY cycle_id" in runs_sql
        assert run_ids == ["cyc_001", "cyc_002"]
        ends_sql, end_ids = conn.fetch.call_args_list[5][0]
        assert "FROM cycle_ends" in ends_sql
        assert end_ids == ["cyc_001", "cyc_002"]
        assert conn.fetch.call_count == 6
        conn.fetchrow.assert_not_called()

    @pytest.mark.parametrize(
        ("asked", "listed"),
        [(CycleStatus.FAILED, ["cyc_gate"]), (CycleStatus.COMPLETED, ["cyc_done"])],
    )
    async def test_the_status_filter_reads_a_cycles_recorded_ending(
        self, registry, conn, asked, listed
    ):
        """#3224. Two cycles whose latest run completed: one went on to finish, and the other's
        plan was rejected at its gate, which its ``cycle_ends`` row records. Bug caught: the
        filter reading the latest run alone, so ``--status completed`` returned the rejected
        cycle, whose own row reads ``failed``, and ``--status failed`` left it out."""
        conn.fetch.side_effect = [
            [
                _cycle_row(cycle_id="cyc_gate", cancelled=False),
                _cycle_row(cycle_id="cyc_done", cancelled=False),
            ],
            [
                _run_row(run_id="run_g", cycle_id="cyc_gate", status="completed"),
                _run_row(run_id="run_d", cycle_id="cyc_done", status="completed"),
            ],
            [],  # no gate decisions
            [],  # no binding holds
            [],  # no halts
            [
                {
                    "cycle_id": "cyc_gate",
                    "last_run_id": "run_g",
                    "stopped_because": "plan_rejected",
                    "detail": None,
                }
            ],
        ]

        result = await registry.list_cycles("proj_1", status=asked)

        assert [c.cycle_id for c in result] == listed

    async def test_list_runs_for_cycles_groups_each_cycles_runs_and_keys_every_cycle(
        self, registry, conn
    ):
        """#1976. Bug caught: the cycle list read a page's runs one cycle at a time; and a
        batched read that drops a cycle with no runs would KeyError the page."""
        conn.fetch.side_effect = [
            [
                _run_row(run_id="run_a1", cycle_id="cyc_a", run_number=1),
                _run_row(run_id="run_a2", cycle_id="cyc_a", run_number=2),
                _run_row(run_id="run_b1", cycle_id="cyc_b", run_number=1),
            ],
            [
                {
                    "run_id": "run_a2",
                    "gate_name": "qa_gate",
                    "decision": "approved",
                    "decided_by": "op",
                    "decided_at": NOW,
                    "notes": None,
                }
            ],
            [],  # their binding holds (#2178)
            [],  # their emergency halts (#2178, T13)
        ]

        runs = await registry.list_runs_for_cycles(["cyc_a", "cyc_b", "cyc_c"], limit_per_cycle=2)

        assert {k: [r.run_id for r in v] for k, v in runs.items()} == {
            "cyc_a": ["run_a1", "run_a2"],
            "cyc_b": ["run_b1"],
            "cyc_c": [],
        }
        assert [g.gate_name for g in runs["cyc_a"][1].gate_decisions] == ["qa_gate"]
        run_sql, ids, per_cycle = conn.fetch.call_args_list[0][0]
        assert ("PARTITION BY cycle_id" in run_sql, ids, per_cycle) == (
            True,
            ["cyc_a", "cyc_b", "cyc_c"],
            2,
        )

    async def test_list_runs_for_no_cycles_reads_nothing(self, registry, conn):
        assert await registry.list_runs_for_cycles([]) == {}
        conn.fetch.assert_not_called()

    # ------------------------------------------------------------------
    # 18. list_runs — batch gate fetch via ANY($1) pattern
    # ------------------------------------------------------------------

    async def test_list_runs_batch_gate_fetch(self, registry, conn):
        run_row_1 = _run_row(run_id="run_001", run_number=1)
        run_row_2 = _run_row(run_id="run_002", run_number=2)

        gate_row = {
            "run_id": "run_001",
            "gate_name": "qa_gate",
            "decision": "approved",
            "decided_by": "op",
            "decided_at": NOW,
            "notes": None,
        }

        hold_row = {
            "run_id": "run_002",
            "hold_id": "hold_1",
            "task_id": "t_design",
            "task_type": "development.design_plan",
            "unresolved": [["mrec_1@2", "over budget", "input"]],
            "held_at": NOW,
            "released_at": None,
            "cause": None,
            "sections": ["task_instructions"],
        }

        halt_row = {
            "run_id": "run_001",
            "record_id": "mrec_1",
            "requested_by": "ada",
            "why": "it named the wrong table",
            "requested_at": NOW,
            "restart_from_task_id": "task-run_001-002-development.design_plan",
            "restart_run_id": None,
        }

        conn.fetch.side_effect = [
            [run_row_1, run_row_2],  # run rows
            [gate_row],  # gate decisions batch query
            [hold_row],  # binding holds batch query (#2178)
            [halt_row],  # emergency halts batch query (#2178, T13)
        ]

        runs = await registry.list_runs("cyc_001")

        assert len(runs) == 2
        assert runs[0].run_id == "run_001"
        assert runs[1].run_id == "run_002"

        # Verify batch gate query uses ANY($1) pattern
        gate_fetch_sql = conn.fetch.call_args_list[1][0][0]
        assert "ANY($1)" in gate_fetch_sql
        assert "cycle_gate_decisions" in gate_fetch_sql

        # Verify the run_ids list passed to the batch query
        batch_run_ids = conn.fetch.call_args_list[1][0][1]
        assert batch_run_ids == ["run_001", "run_002"]

        # Verify gate decisions are associated correctly
        assert len(runs[0].gate_decisions) == 1
        assert runs[0].gate_decisions[0].gate_name == "qa_gate"
        assert len(runs[1].gate_decisions) == 0

        # #2178: each hold reaches its own run, as the run's open hold
        hold_sql, hold_ids = conn.fetch.call_args_list[2][0]
        assert ("run_binding_holds" in hold_sql, hold_ids) == (True, ["run_001", "run_002"])
        assert (runs[0].binding_holds, runs[0].open_hold) == ((), None)
        assert runs[1].open_hold.unresolved == (("mrec_1@2", "over budget", "input"),)
        assert runs[1].open_hold.sections == ("task_instructions",)
        # T13: each run's halt reaches it, and only it
        assert (runs[0].halt.record_id, runs[0].halt.restart_from_task_id, runs[1].halt) == (
            "mrec_1",
            "task-run_001-002-development.design_plan",
            None,
        )


class TestRecordRunVerificationSummary:
    """Unit tests for record_run_verification_summary (SIP-0096 Phase 3) — SQL + serialization."""

    @pytest.fixture
    def conn(self):
        return _make_conn()

    @pytest.fixture
    def registry(self, conn):
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        return PostgresCycleRegistry(_make_pool(conn), ONE_TRY)

    async def test_upserts_verdict_and_serialized_summary(self, registry, conn):
        from squadops.cycles.verification_integrity import CheckResult, aggregate_verification

        conn.fetchrow.return_value = {"?column?": 1}  # run exists
        conn.execute.return_value = None
        # a run with a failure + a required-not-executed → rejected/blocked disclosure
        summary = aggregate_verification(
            [CheckResult(check_id="frontend_build", status="failed")],
            required_check_ids=["required_files"],
        )

        await registry.record_run_verification_summary("run_001", summary)

        sql, run_id, verdict, payload = conn.execute.call_args[0]
        assert "INSERT INTO run_verification_summaries" in sql
        assert "ON CONFLICT (run_id) DO UPDATE" in sql  # upsert, not a plain insert
        assert run_id == "run_001"
        assert verdict == "blocked_unverified"  # required_files unmet drives the verdict
        stored = payload  # a dict: the codec encodes on the way out (#577)
        assert stored["verdict"] == "blocked_unverified"
        assert stored["failed"] == ["frontend_build"]
        assert stored["required_unmet"] == ["required_files"]
        # not-executed disclosure survives the round-trip with its reason (§6.6.3)
        assert {
            "check_id": "required_files",
            "reason": "subject_missing",
            "required": True,
        } in stored["unverified"]

    async def test_unknown_run_raises_and_writes_nothing(self, registry, conn):
        from squadops.cycles.models import RunNotFoundError
        from squadops.cycles.verification_integrity import aggregate_verification

        conn.fetchrow.return_value = None  # run absent

        with pytest.raises(RunNotFoundError):
            await registry.record_run_verification_summary("nope", aggregate_verification([]))
        conn.execute.assert_not_awaited()

    def test_serializer_shape_is_json_safe(self):
        """_verification_summary_to_dict yields only JSON primitives (no enums/tuples)."""
        from adapters.cycles.postgres_cycle_registry import _verification_summary_to_dict
        from squadops.cycles.verification_integrity import CheckResult, aggregate_verification

        summary = aggregate_verification([CheckResult(check_id="a", status="passed")])
        d = _verification_summary_to_dict(summary)
        # round-trips through json without a custom encoder
        assert json.loads(json.dumps(d))["verdict"] == "accepted"
        assert d["verified"] == ["a"]
        assert isinstance(d["unverified"], list)


class TestListRunVerificationSummaries:
    """Unit tests for list_run_verification_summaries + serializer round-trip (SIP-0096 §10)."""

    @pytest.fixture
    def conn(self):
        return _make_conn()

    @pytest.fixture
    def registry(self, conn):
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        return PostgresCycleRegistry(_make_pool(conn), ONE_TRY)

    async def test_reconstructs_summaries_from_jsonb_in_order(self, registry, conn):
        from adapters.cycles.postgres_cycle_registry import _verification_summary_to_dict
        from squadops.cycles.verification_integrity import (
            CheckResult,
            RunVerdict,
            aggregate_verification,
        )

        s1 = aggregate_verification([CheckResult(check_id="a", status="passed")])
        s2 = aggregate_verification([CheckResult(check_id="b", status="failed")])
        # JSONB arrives decoded — the pool's codec, not a per-adapter parse (#577)
        conn.fetch.return_value = [
            {"summary": _verification_summary_to_dict(s1)},
            {"summary": _verification_summary_to_dict(s2)},
        ]

        result = await registry.list_run_verification_summaries("cyc_001")

        assert [r.verdict for r in result] == [RunVerdict.ACCEPTED, RunVerdict.REJECTED]
        assert result[1].failed == ("b",)
        sql = conn.fetch.call_args[0][0]
        assert "run_verification_summaries" in sql
        assert "r.cycle_id = $1" in sql and "ORDER BY r.run_number" in sql

    def test_summary_dict_round_trip_is_lossless(self):
        from adapters.cycles.postgres_cycle_registry import (
            _verification_summary_from_dict,
            _verification_summary_to_dict,
        )
        from squadops.cycles.verification_integrity import CheckResult, aggregate_verification

        # a blocked verdict with a disclosed not-executed reason exercises every field
        original = aggregate_verification(
            [CheckResult(check_id="a", status="passed")],
            required_check_ids=["required_files"],
        )
        restored = _verification_summary_from_dict(_verification_summary_to_dict(original))
        assert restored == original  # frozen dataclass equality — lossless


class TestVerificationSummarySerializationFidelity:
    """#500: failed_detail + 98.4 criteria coverage must survive the Postgres
    round-trip. Bug caught: criteria_verified/criteria_total were never
    serialized, so any roll-up counting yield from stored summaries read 0/0
    coverage; failed entries were bare names, so a failed probe's reason was
    unrecoverable from evidence."""

    def test_round_trip_preserves_failed_detail_and_criteria_coverage(self):
        from adapters.cycles.postgres_cycle_registry import (
            _verification_summary_from_dict,
            _verification_summary_to_dict,
        )
        from squadops.cycles.verification_integrity import CheckResult, aggregate_verification

        summary = aggregate_verification(
            [
                CheckResult(
                    check_id="vc-probe-runs",
                    status="failed",
                    reason="status 422 != expected 200",
                    criterion_id="vc-probe-runs",
                ),
                CheckResult(
                    check_id="acceptance:import_present",
                    status="passed",
                    criterion_id="vc-routes-apierror",
                ),
            ],
            required_check_ids=["vc-probe-runs"],
        )

        rebuilt = _verification_summary_from_dict(
            json.loads(json.dumps(_verification_summary_to_dict(summary)))
        )

        assert rebuilt.failed_detail == summary.failed_detail
        assert rebuilt.failed_detail[0].reason == "status 422 != expected 200"
        assert rebuilt.criteria_verified == ("vc-routes-apierror",)
        assert rebuilt.criteria_total == ("vc-probe-runs", "vc-routes-apierror")
        assert rebuilt.criteria_coverage == (1, 2)

    def test_pre_500_stored_dict_reconstructs_with_empty_detail(self):
        from adapters.cycles.postgres_cycle_registry import _verification_summary_from_dict

        # a summary persisted before #500 has none of the new keys
        old = {
            "verdict": "rejected",
            "verified": ["a"],
            "failed": ["vc-probe-runs"],
            "unverified": [],
            "required_unmet": [],
            "executed_count": 2,
            "passed_count": 1,
        }
        rebuilt = _verification_summary_from_dict(old)
        assert rebuilt.failed == ("vc-probe-runs",)
        assert rebuilt.failed_detail == ()
        assert rebuilt.criteria_coverage == (0, 0)


class TestCheckpointRetentionSQL:
    """SIP-0101 Slice 2 — the postgres half of boundary retention.

    SQL-pattern assertions per this file's charter: the INSERT must persist the
    retain flag and the prune DELETE must exclude retained rows, or a long run
    destroys its replay boundaries mid-flight exactly as before the fix.
    """

    @pytest.fixture
    def conn(self):
        return _make_conn()

    @pytest.fixture
    def registry(self, conn):
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        return PostgresCycleRegistry(_make_pool(conn), ONE_TRY)

    @staticmethod
    def _checkpoint():
        from datetime import UTC, datetime

        from squadops.cycles.checkpoint import RunCheckpoint

        return RunCheckpoint(
            run_id="run_1",
            checkpoint_index=3,
            completed_task_ids=("t1", "t2", "t3"),
            prior_outputs={},
            artifact_refs=(),
            plan_delta_refs=(),
            created_at=datetime.now(UTC),
        )

    async def test_insert_persists_retain_flag(self, registry, conn):
        await registry.save_checkpoint(self._checkpoint(), retain=True)

        insert_call = conn.execute.call_args_list[0]
        assert "retained" in insert_call.args[0]
        assert insert_call.args[-1] is True  # the retain bind param

    async def test_insert_defaults_unretained(self, registry, conn):
        await registry.save_checkpoint(self._checkpoint())

        insert_call = conn.execute.call_args_list[0]
        assert insert_call.args[-1] is False

    async def test_prune_excludes_retained_rows(self, registry, conn):
        await registry.save_checkpoint(self._checkpoint())

        delete_call = conn.execute.call_args_list[1]
        sql = delete_call.args[0]
        assert "DELETE FROM run_checkpoints" in sql
        assert "retained = FALSE" in sql  # retained boundaries never pruned


class TestGateWaiverSQL:
    """#682 — the postgres half: waiver columns persisted and read back;
    pre-migration rows (absent/NULL columns) assemble to the empty defaults."""

    @pytest.fixture
    def conn(self):
        return _make_conn()

    @pytest.fixture
    def registry(self, conn):
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        return PostgresCycleRegistry(_make_pool(conn), ONE_TRY)

    async def test_insert_carries_waiver_columns(self, registry, conn):
        from datetime import UTC, datetime

        from squadops.cycles.models import GateDecision

        conn.fetchrow = AsyncMock(
            side_effect=[
                {"status": "paused", "cycle_id": "cyc_1"},  # run row
                {"cancelled": False, "task_flow_policy": {"gates": [{"name": "g1"}]}},  # policy
                None,  # no existing decision
            ]
        )
        registry.get_run = AsyncMock()

        await registry.record_gate_decision(
            "run_1",
            GateDecision(
                gate_name="g1",
                decision="approved",
                decided_by="op",
                decided_at=datetime.now(UTC),
                waived_checks=("tests_pass",),
                waiver_reason="node absent",
            ),
        )

        insert_sql = conn.execute.call_args_list[0].args[0]
        assert "waived_checks" in insert_sql and "waiver_reason" in insert_sql
        args = conn.execute.call_args_list[0].args
        assert args[7] == ["tests_pass"]  # a list — the pool's codec encodes it (#577)
        assert args[8] == "node absent"

    async def test_a_cancels_reason_is_written_by_the_statement_that_cancels(self, registry, conn):
        """#3875. Bug caught: the reason accepted by ``cancel_run`` and never sent to the database,
        or written apart from the status, so a crash between leaves a cancel nobody explains."""
        conn.fetchrow = AsyncMock(return_value={"status": "running"})

        await registry.cancel_run("run_1", failure_reason="cancelled_without_successor")

        (update,) = conn.execute.call_args_list
        sql, status, run_id, reason = update.args
        assert "failure_reason = COALESCE($3, failure_reason)" in sql
        assert (status, run_id, reason) == ("cancelled", "run_1", "cancelled_without_successor")

    async def test_no_waiver_persists_null_not_empty_list(self, registry, conn):
        from datetime import UTC, datetime

        from squadops.cycles.models import GateDecision

        conn.fetchrow = AsyncMock(
            side_effect=[
                {"status": "paused", "cycle_id": "cyc_1"},
                {"cancelled": False, "task_flow_policy": {"gates": [{"name": "g1"}]}},
                None,
            ]
        )
        registry.get_run = AsyncMock()

        await registry.record_gate_decision(
            "run_1",
            GateDecision(
                gate_name="g1", decision="approved", decided_by="op", decided_at=datetime.now(UTC)
            ),
        )
        assert conn.execute.call_args_list[0].args[7] is None  # NULL, not []

    def test_assemble_maps_waiver_and_tolerates_old_rows(self, registry):
        from datetime import UTC, datetime

        base_row = {
            "run_id": "run_1",
            "cycle_id": "cyc_1",
            "run_number": 1,
            "status": "completed",
            "initiated_by": "api",
            "resolved_config_hash": "h",
            "resolved_config_ref": None,
            "workload_type": None,
            "started_at": None,
            "finished_at": None,
            "artifact_refs": "[]",
            "failure_reason": None,
        }
        new_gate = {
            "gate_name": "g1",
            "decision": "approved",
            "decided_by": "op",
            "decided_at": datetime.now(UTC),
            "notes": None,
            "waived_checks": ["tests_pass"],
            "waiver_reason": "node absent",
        }
        old_gate = {  # pre-migration read: columns absent entirely
            "gate_name": "g0",
            "decision": "approved",
            "decided_by": "op",
            "decided_at": datetime.now(UTC),
            "notes": None,
        }
        run = registry._assemble_run(base_row, [new_gate, old_gate])
        assert run.gate_decisions[0].waived_checks == ("tests_pass",)
        assert run.gate_decisions[0].waiver_reason == "node absent"
        assert run.gate_decisions[1].waived_checks == ()
        assert run.gate_decisions[1].waiver_reason is None


class TestInspectionSerialization:
    """#1002: the inspected-set reference must survive the Postgres round-trip.

    Bug caught: the seam computes what each detector read, the aggregation carries
    it, and an un-serialized field would drop it at the last hop — leaving the
    stored run exactly as mute about `cyc_6495d9870587`'s never-flagged
    self-mocking file as it was before any of it was built.
    """

    def _summary(self):
        from squadops.cycles.verification_integrity import (
            CheckProvenance,
            CheckResult,
            aggregate_verification,
        )

        return aggregate_verification(
            [
                CheckResult(
                    check_id="no_self_mocking_tests",
                    status="passed",
                    subject="task-qa-3",
                    provenance=CheckProvenance(subject_ref="a" * 64, subject_count=1),
                ),
                CheckResult(
                    check_id="no_stub_fallback_tests",
                    status="passed",
                    subject="task-qa-3",
                    provenance=CheckProvenance(subject_ref="b" * 64, subject_count=0),
                ),
            ]
        )

    def test_round_trip_preserves_every_inspection_field(self):
        from adapters.cycles.postgres_cycle_registry import (
            _verification_summary_from_dict,
            _verification_summary_to_dict,
        )

        summary = self._summary()
        rebuilt = _verification_summary_from_dict(
            json.loads(json.dumps(_verification_summary_to_dict(summary)))
        )

        assert rebuilt.inspections == summary.inspections
        assert [(i.check_id, i.subject, i.subject_count) for i in rebuilt.inspections] == [
            ("no_self_mocking_tests", "task-qa-3", 1),
            ("no_stub_fallback_tests", "task-qa-3", 0),
        ]
        assert rebuilt.inspections[0].subject_ref == "a" * 64

    def test_serialized_inspections_are_json_primitives(self):
        from adapters.cycles.postgres_cycle_registry import _verification_summary_to_dict

        stored = json.loads(json.dumps(_verification_summary_to_dict(self._summary())))
        assert stored["inspections"][1] == {
            "check_id": "no_stub_fallback_tests",
            "subject": "task-qa-3",
            "subject_ref": "b" * 64,
            "subject_count": 0,
        }

    def test_pre_1002_stored_dict_reconstructs_with_no_inspections(self):
        """A summary written before this field existed must still load — and must
        not invent an inspection, which would read as a detector inventory that
        was never recorded."""
        from adapters.cycles.postgres_cycle_registry import (
            _verification_summary_from_dict,
            _verification_summary_to_dict,
        )

        stored = _verification_summary_to_dict(self._summary())
        stored.pop("inspections")

        assert _verification_summary_from_dict(stored).inspections == ()


class TestUnevidencedCriteriaSerialization:
    """#1021: the distinction must survive the round-trip, or it exists only in memory
    and the stored run is as mute as it was — the same last-hop drop #1002 fixed."""

    @staticmethod
    def _summary():
        from squadops.cycles.verification_integrity import CheckResult, aggregate_verification

        return aggregate_verification(
            [CheckResult(check_id="c1", status="passed", criterion_id="vc-a", subject="t")],
            contract_criteria=["vc-a", "vc-b"],
        )

    def test_round_trip_preserves_the_unevidenced_set(self):
        from adapters.cycles.postgres_cycle_registry import (
            _verification_summary_from_dict,
            _verification_summary_to_dict,
        )

        summary = self._summary()
        rebuilt = _verification_summary_from_dict(
            json.loads(json.dumps(_verification_summary_to_dict(summary)))
        )
        assert rebuilt.criteria_unevidenced == ("vc-b",)
        assert rebuilt.criteria_adverse == ()

    def test_pre_1021_stored_dict_reports_no_unevidenced_criteria(self):
        """A summary written before the field existed must load, and must not invent a
        shortfall — an absent key means 'not recorded', never 'nothing was evidenced'."""
        from adapters.cycles.postgres_cycle_registry import (
            _verification_summary_from_dict,
            _verification_summary_to_dict,
        )

        stored = _verification_summary_to_dict(self._summary())
        stored.pop("criteria_unevidenced")
        assert _verification_summary_from_dict(stored).criteria_unevidenced == ()
