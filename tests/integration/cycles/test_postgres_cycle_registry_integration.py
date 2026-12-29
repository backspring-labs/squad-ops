"""Integration tests for PostgresCycleRegistry (SIP-Postgres-Cycle-Registry §3.3).

Requires a running Postgres instance (docker-compose up -d postgres).
These tests validate real SQL behaviour: transactions, locking, constraint
enforcement, and data durability across adapter restarts.
"""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from adapters.persistence.pool import create_pool
from adapters.persistence.transient import TransientRetry
from squadops.cycles.models import (
    Cycle,
    CycleStatus,
    FlowMode,
    Gate,
    GateAlreadyDecidedError,
    GateDecision,
    GateDecisionValue,
    IllegalStateTransitionError,
    Run,
    RunStatus,
    RunTerminalError,
    TaskFlowPolicy,
    ValidationError,
)
from tests.integration.at_once import at_once
from tests.integration.conftest import integration_postgres_dsn

#: #1976: one try, so a test sees the registry's own behaviour, never a retry.
ONE_TRY = TransientRetry(attempts=1, backoff_seconds=0.0)

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

# ---------------------------------------------------------------------------
# Skip if Postgres is not reachable
# ---------------------------------------------------------------------------

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB

try:
    import asyncpg  # noqa: F401
except ImportError:
    pytest.skip("asyncpg not installed", allow_module_level=True)


def _pg_available() -> bool:
    """Quick check: can we open a TCP socket to Postgres?"""
    import socket

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(("localhost", 5432))
        s.close()
        return True
    except OSError:
        return False


if not _pg_available():
    pytest.skip(
        "Postgres not reachable on localhost:5432 — start with docker-compose up -d postgres",
        allow_module_level=True,
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_NOW = datetime.now(UTC)


@pytest_asyncio.fixture
async def pool():
    """Create an asyncpg pool connected to the test database."""
    p = await create_pool(POSTGRES_URL, min_size=1, max_size=10)
    yield p
    await p.close()


async def _truncate_cycle_tables(pool):
    """Empty cycle_registry and everything that references it, transitively.

    Safe only because the session guard in tests/integration/conftest.py has already
    refused to connect to the deployment database (#1099).
    """
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE cycle_registry CASCADE")


@pytest_asyncio.fixture
async def migrated_pool(pool):
    """Pool with migrations applied + clean state for test isolation."""
    from pathlib import Path

    from squadops.api.runtime.migrations import apply_migrations

    migrations_dir = Path(__file__).parents[3] / "infra" / "migrations"
    await apply_migrations(pool, migrations_dir)

    # Clean between tests. TRUNCATE ... CASCADE rather than a hand-listed DELETE order:
    # the old list named cycle_gate_decisions / cycle_runs / cycle_registry and was written
    # before pulse_verification_records, run_checkpoints and run_verification_summaries
    # gained FKs onto cycle_runs, so every run raised ForeignKeyViolationError at setup —
    # the sixteen failures of #1099. CASCADE derives the dependents from the live schema,
    # so a new child table does not silently rot this fixture again.
    await _truncate_cycle_tables(pool)
    yield pool
    await _truncate_cycle_tables(pool)


@pytest_asyncio.fixture
async def registry(migrated_pool):
    """Fresh PostgresCycleRegistry backed by real Postgres."""
    from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

    return PostgresCycleRegistry(pool=migrated_pool, retry=ONE_TRY)


class _Interrupted:
    """The pool of a server that can go away and come back, as its callers meet it."""

    def __init__(self, pool) -> None:
        self._pool = pool
        self.away = False
        self.refused = 0

    def acquire(self):
        return self if self.away else self._pool.acquire()

    async def __aenter__(self):
        self.refused += 1
        raise ConnectionRefusedError("the server is away")

    async def __aexit__(self, *_exc: object) -> bool:
        return False


async def test_a_cycle_at_its_gate_outlasts_an_absent_server_and_acts_on_the_ruling(
    migrated_pool, tmp_path
):
    """#3795, entered at ``execute_cycle``, with the registry the runtime gives its executor. A cycle
    waits at the gate between two workloads, the server goes away for longer than the quick tries,
    comes back, and the gate is approved. Bug caught: the wait ending with the first refused read,
    after which the ruling is stored and the next run never starts."""
    from unittest.mock import AsyncMock, MagicMock

    from adapters.cycles.factory import create_artifact_vault, create_cycle_registry
    from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
    from squadops.config.schema import DBRetryConfig
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    server = _Interrupted(migrated_pool)
    registry = create_cycle_registry("postgres", pool=server, retry=DBRetryConfig(), waits=True)
    gate = "progress_plan_review"
    cycle = _make_cycle(
        task_flow_policy=TaskFlowPolicy(
            mode="sequential", gates=(Gate(name=gate, description="", after_task_types=()),)
        ),
        applied_defaults={
            "workload_sequence": [{"type": "framing", "gate": gate}, {"type": "implementation"}]
        },
    )
    first = _make_run(cycle.cycle_id, workload_type="framing")
    await registry.create_cycle(cycle)
    await registry.create_run(first)
    executor = DispatchedFlowExecutor(
        cycle_registry=registry,
        artifact_vault=create_artifact_vault("filesystem", base_dir=tmp_path),
        queue=AsyncMock(),
        squad_profile=AsyncMock(),
        task_timeout=5.0,
        project_registry=None,
        campaign_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )
    executor._cycle_event_bus = MagicMock()

    async def execute_run(cycle_id, run_id, profile_id=None, **_kw):
        for status in (RunStatus.RUNNING, RunStatus.COMPLETED):
            await registry.update_run_status(run_id, status)

    executor.execute_run = execute_run
    cycling = asyncio.create_task(executor.execute_cycle(cycle.cycle_id, first.run_id))
    while (await registry.get_run(first.run_id)).status != RunStatus.COMPLETED.value:
        await asyncio.sleep(0.02)

    server.away = True
    while server.refused < 5:  # the gate is read every two seconds, and three tries are quick
        assert not cycling.done(), "the wait ended with the server"
        await asyncio.sleep(0.05)
    server.away = False
    await registry.record_gate_decision(
        first.run_id,
        GateDecision(gate_name=gate, decision="approved", decided_by="t", decided_at=_NOW),
    )
    await asyncio.wait_for(cycling, timeout=20)

    ran = [(r.workload_type, r.status) for r in await registry.list_runs(cycle.cycle_id)]
    assert ran == [("framing", "completed"), ("implementation", "completed")]
    end = await registry.get_cycle_end(cycle.cycle_id)
    assert end.stopped_because == "sequence_completed"


def _make_cycle(**overrides) -> Cycle:
    """Build a minimal valid Cycle for testing."""
    defaults = dict(
        cycle_id=str(uuid.uuid4()),
        project_id="test-project",
        created_at=_NOW,
        created_by="integration-test",
        prd_ref="prd/test.md",
        squad_profile_id="full",
        squad_profile_snapshot_ref="snap-001",
        task_flow_policy=TaskFlowPolicy(
            mode=FlowMode.SEQUENTIAL,
            gates=(
                Gate(
                    name="qa-review",
                    description="QA gate after dev",
                    after_task_types=("development",),
                ),
            ),
        ),
        build_strategy="fresh",
        applied_defaults={"timeout": 300},
        execution_overrides={},
        expected_artifact_types=("code", "test_report"),
        experiment_context={"variant": "A"},
        notes="integration test cycle",
    )
    defaults.update(overrides)
    return Cycle(**defaults)


def _make_run(cycle_id: str, **overrides) -> Run:
    """Build a minimal valid Run for testing."""
    defaults = dict(
        run_id=str(uuid.uuid4()),
        cycle_id=cycle_id,
        run_number=0,  # DB-authoritative; ignored by create_run
        status=RunStatus.QUEUED,
        initiated_by="api",
        resolved_config_hash="abc123",
        resolved_config_ref="config/snapshot.yaml",
    )
    defaults.update(overrides)
    return Run(**defaults)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestFullCycleCRUD:
    """create → list → get → cancel (Plan §3.3 item 1)."""

    async def test_full_cycle_crud(self, registry):
        cycle = _make_cycle()
        created = await registry.create_cycle(cycle)
        assert created.cycle_id == cycle.cycle_id

        fetched = await registry.get_cycle(cycle.cycle_id)
        assert fetched.project_id == cycle.project_id
        assert fetched.squad_profile_id == cycle.squad_profile_id
        assert fetched.task_flow_policy.mode == FlowMode.SEQUENTIAL
        assert len(fetched.task_flow_policy.gates) == 1
        assert fetched.applied_defaults == {"timeout": 300}
        assert fetched.expected_artifact_types == ("code", "test_report")

        cycles = await registry.list_cycles(cycle.project_id)
        assert any(c.cycle_id == cycle.cycle_id for c in cycles)

        await registry.cancel_cycle(cycle.cycle_id, by="human:op")

        # Verify cancel blocks new runs
        run = _make_run(cycle.cycle_id)
        with pytest.raises(IllegalStateTransitionError):
            await registry.create_run(run)

    async def test_who_cancelled_a_cycle_is_kept_from_its_first_cancel(self, registry):
        """#3568, on migration 1055's column. A cycle cancelled before the column has nobody to
        name, and a later cancel of it isn't who cancelled it."""
        named, unnamed, live = (_make_cycle(), _make_cycle(), _make_cycle())
        for cycle in (named, unnamed, live):
            await registry.create_cycle(cycle)
        async with registry._pool.acquire() as conn:
            await conn.execute(
                "UPDATE cycle_registry SET cancelled = TRUE WHERE cycle_id = $1", unnamed.cycle_id
            )

        await registry.cancel_cycle(named.cycle_id, by="human:op")
        for cycle in (named, unnamed):
            await registry.cancel_cycle(cycle.cycle_id, by="human:somebody-else")

        stored = [await registry.get_cycle(c.cycle_id) for c in (named, unnamed, live)]
        assert [(c.cancelled, c.cancelled_by) for c in stored] == [
            (True, "human:op"),
            (True, None),
            (False, None),
        ]


class TestCodeLineageRoundTrip:
    """#80 against real Postgres: migration 1040's columns exist, take the stamp, and read
    back as None for a cycle that carries none. The unit test's rows are dicts, so only this
    proves the INSERT's column list and the table agree."""

    @pytest.mark.parametrize(
        ("version", "sha"),
        [("1.8.0", "072672ef-dirty"), (None, None)],
        ids=["stamped", "unstamped"],
    )
    async def test_the_lineage_round_trips(self, registry, version, sha):
        deploy_id = "dep_0123456789ab" if sha else None  # #1720, migration 1051
        cycle = _make_cycle(framework_version=version, framework_git_sha=sha, deploy_id=deploy_id)
        await registry.create_cycle(cycle)

        fetched = await registry.get_cycle(cycle.cycle_id)

        assert (fetched.framework_version, fetched.framework_git_sha, fetched.deploy_id) == (
            version,
            sha,
            deploy_id,
        )


class TestIncrementIdentityRoundTrip:
    """#2578 part 2 against real Postgres: migration 1699's column takes a campaign cycle's
    increment and reads back as None for one that has none. Only this proves the INSERT's column
    list and the table agree."""

    @pytest.mark.parametrize(
        ("kind", "increment_id"),
        [("repair", "prop_3f0c9a71d2e4"), ("calibration", None)],
        ids=["an increment's repair", "a calibration"],
    )
    async def test_the_increment_round_trips(self, registry, kind, increment_id):
        cycle = _make_cycle(campaign_id="cmp_be852b0f08f0", kind=kind, increment_id=increment_id)
        await registry.create_cycle(cycle)

        fetched = await registry.get_cycle(cycle.cycle_id)

        assert (fetched.kind, fetched.increment_id) == (kind, increment_id)


class TestRunLoopSummaryRoundTrip:
    """SIP-0108 §4.1 against real Postgres: migration 1500's table takes the row, a re-finalize
    supersedes it, and the JSONB reads back as the same summary. The unit contract test runs
    the memory adapter, so only this proves the INSERT and the table agree."""

    async def test_the_summary_round_trips_and_a_refinalize_supersedes(self, registry):
        from squadops.cycles.failure_attribution import TerminalKind
        from squadops.cycles.llm_usage import RunUsage, UsageTotals
        from squadops.cycles.run_loop_summary import (
            AbsentEmission,
            RoundFailure,
            RunLoopSummary,
            RunTerminalDecision,
        )

        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        run = await registry.create_run(_make_run(cycle.cycle_id))
        assert await registry.get_run_loop_summary(run.run_id) is None

        def summary(calls: int) -> RunLoopSummary:
            return RunLoopSummary(
                run_id=run.run_id,
                usage=RunUsage(
                    by_task_type={"qa.test": UsageTotals(calls=calls, duration_ms=12.5)},
                    tasks_reported=1,
                    tasks_unreported=("t-timeout",),
                ),
                terminal=RunTerminalDecision(
                    kind=TerminalKind.PLAN_GATE_REFUSED,
                    refused_validators=("validate_build_config", "validate_builder_floor"),
                ),
                round_failures=(
                    RoundFailure(
                        task_id="t-qa",
                        round_index=0,
                        category="executed_and_failed",
                        locus="subject",
                        failed_checks=("tests_pass",),
                    ),
                ),
                absent_emissions=(AbsentEmission("t-build", ("cap_exhausted",), attempt=2),),
            )

        await registry.record_run_loop_summary(run.run_id, summary(3))
        await registry.record_run_loop_summary(run.run_id, summary(5))

        assert await registry.get_run_loop_summary(run.run_id) == summary(5)


class TestAuthoringEnvelopes:
    """SIP-0110 §0.11 (#2105): the memory adapter keeps envelopes in a dict, so only this proves
    the INSERT, the seam CHECK, the duplicate rule and the JSONB round trip agree with the table."""

    async def test_an_envelope_round_trips_whole_and_a_redelivery_adds_no_row(self, registry):
        from squadops.memory.authoring_envelope import AuthoringSeam, capture_envelope

        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        run = await registry.create_run(_make_run(cycle.cycle_id))
        envelope = capture_envelope(
            seam=AuthoringSeam.REPAIR,
            task_type="qa.test_repair",
            task_id="repair-1",
            cycle_id=cycle.cycle_id,
            project_id="test-project",
            agent_id="eve",
            role="qa",
            handler_name="qa_test_repair_handler",
            captured_at="2026-10-08T02:00:00+00:00",
            messages=[("system", "s"), ("user", "fix the suite — “quoted” and ünïcode")],
            chat_kwargs={"model": "qwen", "max_tokens": 8192},
            inputs={"failure_evidence": {"rows": [{"check": "tests_pass"}]}, "n": 3},
        ).to_dict()

        assert await registry.record_authoring_envelope(run.run_id, envelope) is True
        assert await registry.record_authoring_envelope(run.run_id, dict(envelope)) is False

        assert await registry.list_authoring_envelopes(run.run_id) == [envelope]

    async def test_envelopes_are_read_by_id_across_runs_and_a_missing_id_is_absent(self, registry):
        """SIP-0110 §5av (#3205). Bug caught: the ``ANY($1)`` read disagreeing with the table's
        id column (a cast, a wrong key), so a replay finds none of the cases it names; or an
        empty request reading every row."""
        from squadops.memory.authoring_envelope import AuthoringSeam, capture_envelope, envelope_id

        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        first = await registry.create_run(_make_run(cycle.cycle_id))
        second = await registry.create_run(_make_run(cycle.cycle_id))

        def captured(task_id: str, at: str) -> dict:
            return capture_envelope(
                seam=AuthoringSeam.REPAIR,
                task_type="qa.test_repair",
                task_id=task_id,
                cycle_id=cycle.cycle_id,
                project_id="test-project",
                agent_id="eve",
                role="qa",
                handler_name="qa_test_repair_handler",
                captured_at=at,
                messages=[("system", "s"), ("user", f"fix {task_id}")],
                chat_kwargs={"model": "qwen"},
                inputs={"n": 3},
            ).to_dict()

        later = captured("repair-2", "2026-10-08T03:00:00+00:00")
        earlier = captured("repair-1", "2026-10-08T02:00:00+00:00")
        unasked = captured("repair-3", "2026-10-08T02:30:00+00:00")
        await registry.record_authoring_envelope(second.run_id, later)
        await registry.record_authoring_envelope(first.run_id, earlier)
        await registry.record_authoring_envelope(first.run_id, unasked)

        found = await registry.get_authoring_envelopes(
            [envelope_id(later), "sha256:no-such-envelope", envelope_id(earlier)]
        )

        assert found == [earlier, later]
        assert await registry.get_authoring_envelopes([]) == []

    async def test_a_cycles_prompts_are_read_through_its_runs(self, registry):
        """#3536. Bugs caught: a prompt of another cycle listed or read, a page out of order, or one
        prompt that holds a NUL, which Postgres won't look inside, failing its cycle's whole list."""
        from squadops.memory.authoring_envelope import (
            AuthoringSeam,
            capture_envelope,
            captured_prompt,
        )

        mine, other = _make_cycle(), _make_cycle()
        await registry.create_cycle(mine)
        await registry.create_cycle(other)
        first = await registry.create_run(_make_run(mine.cycle_id))
        second = await registry.create_run(_make_run(mine.cycle_id))
        elsewhere = await registry.create_run(_make_run(other.cycle_id))

        def captured(task_id: str, minute: int, messages, **chat) -> dict:
            return capture_envelope(
                seam=AuthoringSeam.PROPOSAL_WRITING,
                task_type="strategy.propose_increment",
                task_id=task_id,
                cycle_id=mine.cycle_id,
                project_id="test-project",
                agent_id="strat-1",
                role="strat",
                handler_name="h",
                captured_at=f"2026-12-21T15:{minute:02}:00+00:00",
                messages=messages,
                chat_kwargs=chat,
                inputs={"n": 3},
            ).to_dict()

        said = [("system", "s"), ("user", "the café’s hours\x00")]
        oldest = captured("t-1", 1, said, model="qwen")
        middle = captured("t-2", 2, [], max_tokens=1)
        newest = captured("t-3", 3, said, model="qwen")
        elsewheres = captured("t-9", 4, said, model="qwen")
        await registry.record_authoring_envelope(second.run_id, middle)
        await registry.record_authoring_envelope(first.run_id, newest)
        await registry.record_authoring_envelope(first.run_id, oldest)
        await registry.record_authoring_envelope(elsewhere.run_id, elsewheres)

        listed = await registry.list_cycle_prompts(mine.cycle_id, limit=50, offset=0)

        expected = [
            captured_prompt(first.run_id, newest),
            captured_prompt(second.run_id, middle),
            captured_prompt(first.run_id, oldest),
        ]
        assert listed == expected
        assert await registry.list_cycle_prompts(mine.cycle_id, limit=1, offset=1) == expected[1:2]
        assert await registry.list_cycle_prompts("cyc_unknown", limit=50, offset=0) == []

        asked, theirs = listed[2].prompt_id, captured_prompt("", elsewheres).prompt_id
        assert await registry.get_cycle_prompt(mine.cycle_id, asked) == (first.run_id, oldest)
        assert await registry.get_cycle_prompt(mine.cycle_id, theirs) is None

    async def test_an_envelopes_keys_come_back_in_the_order_they_were_sent(self, registry):
        """#2105's live finding: JSONB reordered the prior outputs a planning prompt renders in
        order, so the re-run rendered another prompt. ``==`` on dicts ignores order, so the test
        compares the key sequences."""
        from squadops.memory.authoring_envelope import AuthoringSeam, capture_envelope

        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        run = await registry.create_run(_make_run(cycle.cycle_id))
        prior = {"strat": "frame", "data": "context", "dev": "design", "qa": "strategy"}
        envelope = capture_envelope(
            seam=AuthoringSeam.PLAN_WRITING,
            task_type="development.author_manifest",
            task_id="t-order",
            cycle_id=cycle.cycle_id,
            project_id="test-project",
            agent_id="neo",
            role="dev",
            handler_name="h",
            captured_at="2026-10-08T02:00:00+00:00",
            messages=[("user", "u")],
            chat_kwargs={"model": "m", "max_tokens": 1},
            inputs={"prior_outputs": prior, "zeta": 1, "alpha": 2},
        ).to_dict()

        await registry.record_authoring_envelope(run.run_id, envelope)
        [stored] = await registry.list_authoring_envelopes(run.run_id)

        assert list(stored["inputs"]) == ["prior_outputs", "zeta", "alpha"]
        assert list(stored["inputs"]["prior_outputs"]) == list(prior)

    async def test_an_envelope_for_an_unknown_run_is_refused(self, registry):
        from squadops.cycles.models import RunNotFoundError

        with pytest.raises(RunNotFoundError):
            await registry.record_authoring_envelope(
                "run_missing",
                {
                    "task_id": "t",
                    "captured_at": "2026-10-08T02:00:00+00:00",
                    "messages_sha256": "x",
                },
            )


class TestMemoryObservations:
    """SIP-0110 §0.3 (#2096, the 2.2 plan's D13): the in-memory store keeps observations in a dict,
    so only this proves the INSERT, the source CHECK, the duplicate rule and the JSONB round trip."""

    async def test_an_observation_round_trips_and_a_reprojection_adds_nothing(self, migrated_pool):
        from adapters.memory.cross_cycle import PostgresCrossCycleMemoryStore
        from squadops.memory.observations import (
            Classification,
            Observation,
            ObservationSource,
        )

        project = f"obs-{uuid.uuid4().hex[:8]}"
        observed = Observation(
            source=ObservationSource.CORRECTION_ROUND,
            source_id=f"correction_round:run_x:{project}:0",
            project_id=project,
            observed_at=_NOW,
            classification=Classification("attribution", ("verification_artifact_failure",)),
            cycle_id="cyc_x",
            run_id="run_x",
            task_id="t-qa",
            evidence={
                "failed_detail": [["tests_pass", "TypeError: … is not a function — ünïcode"]]
            },
        )
        store = PostgresCrossCycleMemoryStore(pool=migrated_pool)
        try:
            assert await store.record_observations([observed]) == 1
            assert await store.record_observations([observed]) == 0

            assert await store.list_observations(project) == [observed]
            assert (
                await store.list_observations(project, source=ObservationSource.PLAN_REVIEW) == []
            )
        finally:
            async with migrated_pool.acquire() as conn:
                await conn.execute("DELETE FROM memory_observations WHERE project_id = $1", project)


class TestMemoryAnnotations:
    """SIP-0110 §0.4 (#2160): only the table proves an annotation is held beside an observation it
    references, and that the first review stands."""

    async def test_an_annotation_round_trips_and_its_first_review_stands(self, migrated_pool):
        from adapters.memory.cross_cycle import PostgresCrossCycleMemoryStore
        from squadops.memory.annotation import annotate, review
        from squadops.memory.observations import (
            UNCLASSIFIED,
            Classification,
            Observation,
            ObservationSource,
        )

        project = f"ann-{uuid.uuid4().hex[:8]}"
        observed = Observation(
            source=ObservationSource.PROPOSAL_RULING,
            source_id=f"proposal_ruling:cmp_{project}:ctl_1",
            project_id=project,
            observed_at=_NOW,
            classification=Classification(UNCLASSIFIED, rationale="none recorded"),
        )
        proposed = annotate(
            observed,
            values=["criteria_not_checkable"],
            target_behavior="criterion_already_satisfied",
            evidence={"ruling": "T3 holds — ünïcode"},
            context={"deploy": "rebuild 20", "prompt": "the proposal block"},
            annotator="claude-opus-5-5",
            now=_NOW,
        )
        orphan = annotate(
            dataclasses.replace(observed, source_id=f"proposal_ruling:cmp_{project}:ctl_none"),
            values=["criteria_not_checkable"],
            target_behavior=None,
            evidence={"ruling": "r"},
            context={"deploy": "d", "prompt": "p"},
            annotator="a",
            now=_NOW,
        )
        store = PostgresCrossCycleMemoryStore(pool=migrated_pool)
        try:
            await store.record_observations([observed])
            assert await store.record_annotation(proposed) is True
            assert await store.record_annotation(proposed) is False
            with pytest.raises(KeyError):
                await store.record_annotation(orphan)

            await store.record_annotation_review(review(proposed, reviewed_by="owner", now=_NOW))
            await store.record_annotation_review(review(proposed, reviewed_by="other", now=_NOW))
            with pytest.raises(KeyError):
                await store.record_annotation_review(review(orphan, reviewed_by="owner", now=_NOW))

            [held] = await store.list_annotations(project)
            assert held == review(proposed, reviewed_by="owner", now=_NOW)
            assert await store.list_observations(project) == [observed]
        finally:
            async with migrated_pool.acquire() as conn:
                await conn.execute(
                    "DELETE FROM memory_observation_annotations WHERE project_id = $1", project
                )
                await conn.execute("DELETE FROM memory_observations WHERE project_id = $1", project)


class TestMemoryLessons:
    """SIP-0110 §0.2, §0.7 (#2096): the in-memory store holds lessons in dicts, so only this proves
    the inserts, the immutability check, revocation and a unit's single pin against the tables."""

    async def test_a_lesson_its_approval_and_a_units_pin_round_trip(self, migrated_pool):
        import dataclasses
        from datetime import timedelta

        from adapters.memory.cross_cycle import PostgresCrossCycleMemoryStore, RevisionConflict
        from squadops.memory.approval import revoke
        from squadops.memory.lessons import UnitKind
        from squadops.memory.pinning import pin_unit
        from tests.unit.memory.test_lessons import WHERE, _approve, _revision

        project = f"lessons-{uuid.uuid4().hex[:8]}"
        where = dataclasses.replace(WHERE, project_id=project)
        rev = _revision(f"behavior-{project}", where=where)
        approval = _approve(rev, where=where)
        store = PostgresCrossCycleMemoryStore(pool=migrated_pool)
        try:
            assert await store.record_revision(rev) is True
            assert await store.record_revision(rev) is False
            with pytest.raises(RevisionConflict):
                await store.record_revision(_revision(f"behavior-{project}", text="x", where=where))
            assert await store.record_approval(approval) is True
            assert await store.list_revisions(project) == [rev]

            pinned = await pin_unit(
                store,
                unit_kind=UnitKind.CYCLE,
                unit_id=f"cyc_{project}",
                project_id=project,
                pinned_at=approval.approved_at + timedelta(hours=1),
                disabled=False,
            )
            again = await pin_unit(
                store,
                unit_kind=UnitKind.CYCLE,
                unit_id=f"cyc_{project}",
                project_id=project,
                pinned_at=approval.approved_at + timedelta(hours=2),
                disabled=True,
            )
            revoked_at = approval.approved_at + timedelta(hours=3)
            await store.record_revocation(
                revoke(approval, by="owner", reason="harmful", now=revoked_at)
            )
            await store.record_revocation(
                revoke(approval, by="someone", reason="again", now=revoked_at + timedelta(hours=1))
            )

            assert again == pinned and len(pinned.entries) == 1
            [stored] = await store.list_approvals(project)
            assert (stored.revoked_at, stored.revoked_by, stored.revocation_reason) == (
                revoked_at,
                "owner",
                "harmful",
            )
            holding = await store.list_snapshots_holding(approval.approval_id)
            assert [s.unit_id for s in holding] == [f"cyc_{project}"]
        finally:
            async with migrated_pool.acquire() as conn:
                await conn.execute(
                    "DELETE FROM memory_snapshots WHERE unit_id = $1", f"cyc_{project}"
                )
                await conn.execute("DELETE FROM memory_approvals WHERE project_id = $1", project)
                await conn.execute("DELETE FROM memory_revisions WHERE project_id = $1", project)

    async def test_a_withdrawal_names_only_the_units_whose_snapshot_pinned_the_instruction(
        self, migrated_pool
    ):
        """Appendix A §3.8 against the table (#2179). Bugs caught: the text match deciding alone,
        so a unit whose own instruction quotes the withdrawn record's id is named as holding it; a
        query that can't read the stored body."""
        from adapters.memory.cross_cycle import PostgresCrossCycleMemoryStore
        from adapters.memory.records import InMemoryMemoryRecords
        from squadops.memory.lessons import UnitKind
        from squadops.memory.pinning import pin_unit
        from tests.unit.memory.test_project_instructions import _instruction

        project = "group_run"
        tag = uuid.uuid4().hex[:8]
        withdrawn_id, quoting_id = f"mrec_w{tag}", f"mrec_q{tag}"
        store = PostgresCrossCycleMemoryStore(pool=migrated_pool)
        units = [f"cyc_holds_{tag}", f"cyc_quotes_{tag}"]
        try:
            for unit_id, record in zip(
                units,
                [
                    _instruction(withdrawn_id, "qa.test"),
                    _instruction(quoting_id, "qa.test", text=f"Unlike {withdrawn_id}, keep ids."),
                ],
                strict=True,
            ):
                records = InMemoryMemoryRecords()
                await records.create(record)
                await pin_unit(
                    store, unit_kind=UnitKind.CYCLE, unit_id=unit_id, project_id=project,
                    pinned_at=datetime.now(UTC), disabled=False, records=records,
                )  # fmt: skip

            holding = await store.list_snapshots_pinning(withdrawn_id)

            assert [s.unit_id for s in holding] == [units[0]]
        finally:
            async with migrated_pool.acquire() as conn:
                await conn.execute("DELETE FROM memory_snapshots WHERE unit_id = ANY($1)", units)

    async def test_a_rebinding_lands_once_on_the_snapshot_it_was_read_from(self, migrated_pool):
        """Appendix A §3.7 against the table (#2179). Bugs caught: a second re-binding read from
        the same snapshot overwriting the first; the update writing a body that reads back
        different; a unit with no pin answered as conflict instead of absent."""
        from dataclasses import replace

        from adapters.memory.cross_cycle import PostgresCrossCycleMemoryStore
        from adapters.memory.records import InMemoryMemoryRecords
        from squadops.memory.lessons import UnitKind
        from squadops.memory.pinning import pin_unit
        from squadops.memory.rebinding import rebound
        from squadops.memory.records import revised, withdrawn
        from squadops.ports.memory.cross_cycle import SnapshotMoved
        from tests.unit.memory.test_project_instructions import _instruction

        tag = uuid.uuid4().hex[:8]
        unit_id = f"cyc_rebound_{tag}"
        record = _instruction(f"mrec_r{tag}", "qa.test")
        records = InMemoryMemoryRecords()
        await records.create(record)
        store = PostgresCrossCycleMemoryStore(pool=migrated_pool)
        try:
            read = await pin_unit(
                store, unit_kind=UnitKind.CYCLE, unit_id=unit_id, project_id="group_run",
                pinned_at=datetime.now(UTC), disabled=False, records=records,
            )  # fmt: skip
            two = revised(record, replace(record.current, body="revised"))
            first = rebound(read, two, by="ada", at=datetime.now(UTC), why="clarified")
            late = rebound(
                read, withdrawn(record, by="bo", at=_NOW, why="x"), by="bo", at=_NOW, why="x"
            )

            await store.rebind_snapshot(first)
            with pytest.raises(SnapshotMoved):
                await store.rebind_snapshot(late)
            with pytest.raises(KeyError):
                await store.rebind_snapshot(replace(first, unit_id=f"cyc_none_{tag}"))

            assert await store.get_snapshot(UnitKind.CYCLE, unit_id) == first
        finally:
            async with migrated_pool.acquire() as conn:
                await conn.execute("DELETE FROM memory_snapshots WHERE unit_id = $1", unit_id)

    async def test_an_exposure_is_stored_once_per_invocation_and_a_damaged_pin_reads_as_incompatible(
        self, migrated_pool
    ):
        """§0.8 against the tables. Bugs caught: a restart's second composition of a plan writing
        a second exposure for the same task; the table refusing the exposure of the task's next
        dispatch, which is another invocation (§0.2, #2165: the deploy's re-takes ran with none);
        or a pin this code cannot read raising a bare ``KeyError`` that recall would report as a
        failed read, hiding a version skew."""
        import dataclasses

        from adapters.memory.cross_cycle import PostgresCrossCycleMemoryStore
        from squadops.memory.assessment import TargetState, assess
        from squadops.memory.exposures import Exposure
        from squadops.memory.lessons import RecallDisposition, Recalled, UnitKind
        from squadops.memory.recall import RecallQuery
        from squadops.ports.memory.cross_cycle import RecordIncompatible

        run_id = f"run_{uuid.uuid4().hex[:12]}"
        unit_id = f"cmp_{uuid.uuid4().hex[:12]}"
        query = RecallQuery(
            "group_run", "qa.test", "qa", "nextjs_ts", "qwen3.8", UnitKind.CAMPAIGN, unit_id
        )
        exposure = Exposure.of(
            run_id=run_id,
            task_id="task-1",
            cycle_id="cyc_1",
            agent_id="neo",
            seam="build_authoring",
            query=query,
            recalled=Recalled("snp_x", RecallDisposition.NONE_ELIGIBLE),
            recorded_at=datetime(2026, 10, 8, tzinfo=UTC),
        )
        retake = Exposure.of(
            run_id=run_id,
            task_id="task-1",
            cycle_id="cyc_1",
            agent_id="neo",
            seam="build_authoring",
            query=query,
            recalled=Recalled("snp_x", RecallDisposition.NONE_ELIGIBLE),
            recorded_at=datetime(2026, 10, 8, 1, tzinfo=UTC),
            attempt=2,
        )
        store = PostgresCrossCycleMemoryStore(pool=migrated_pool)
        try:
            assert await store.record_exposure(exposure) is True
            assert await store.record_exposure(exposure) is False
            assert await store.record_exposure(retake) is True
            assert await store.list_exposures(run_id) == [exposure, retake]
            assert await store.get_exposure(exposure.exposure_id) == exposure
            assert exposure in await store.list_project_exposures("group_run")
            # §0.10: assessments are append-only; the project's are read oldest first.
            first = assess(
                project_id=f"assess-{run_id}",
                exposure_id=exposure.exposure_id,
                pattern_id="pat_a",
                state=TargetState.PRESENT,
                required_work_done=True,
                supplied=False,
                rubric="r@1",
                evidence="e",
                assessed_by="auditor",
                now=datetime(2026, 10, 8, 1, tzinfo=UTC),
                context_withheld=False,
            )
            second = dataclasses.replace(
                first, state=TargetState.ABSENT, assessed_at=datetime(2026, 10, 8, 2, tzinfo=UTC)
            )
            assert await store.record_assessment(first) is True
            assert await store.record_assessment(first) is False
            assert await store.record_assessment(second) is True
            assert await store.list_assessments(f"assess-{run_id}") == [first, second]
            async with migrated_pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO memory_snapshots (unit_kind, unit_id, snapshot_id, pinned_at, "
                    "snapshot_body) VALUES ('campaign', $1, $2, now(), $3)",
                    unit_id,
                    f"snp_{unit_id}",
                    {"snapshot_id": f"snp_{unit_id}", "written_by": "a later version"},
                )
            with pytest.raises(RecordIncompatible):
                await store.get_snapshot(UnitKind.CAMPAIGN, unit_id)
        finally:
            async with migrated_pool.acquire() as conn:
                await conn.execute(
                    "DELETE FROM memory_assessments WHERE project_id = $1", f"assess-{run_id}"
                )
                await conn.execute("DELETE FROM memory_exposures WHERE run_id = $1", run_id)
                await conn.execute("DELETE FROM memory_snapshots WHERE unit_id = $1", unit_id)


class TestFullRunLifecycle:
    """create → running → paused → running → completed (Plan §3.3 item 2)."""

    async def test_full_run_lifecycle(self, registry):
        cycle = _make_cycle()
        await registry.create_cycle(cycle)

        run = _make_run(cycle.cycle_id)
        created = await registry.create_run(run)
        assert created.run_number == 1
        assert created.status == RunStatus.QUEUED

        running = await registry.update_run_status(created.run_id, RunStatus.RUNNING)
        assert running.status == RunStatus.RUNNING
        assert running.started_at is not None

        paused = await registry.update_run_status(created.run_id, RunStatus.PAUSED)
        assert paused.status == RunStatus.PAUSED

        resumed = await registry.update_run_status(created.run_id, RunStatus.RUNNING)
        assert resumed.status == RunStatus.RUNNING

        completed = await registry.update_run_status(created.run_id, RunStatus.COMPLETED)
        assert completed.status == RunStatus.COMPLETED
        assert completed.finished_at is not None

    async def test_the_runs_on_the_box_are_read_in_every_project_with_their_campaign(
        self, registry
    ):
        """#3532. Bugs caught: a reading that leaves out a project, or a run in a cycle outside every
        campaign, so the box is given away beside it; and one that fails to read a status as the
        table holds it, which finds nothing and reads as a quiet box."""
        older = _NOW - timedelta(days=40)
        found = {}
        for name, project, campaign, created_at in (
            ("running", "app-a", "cmp_box00000001", older),
            ("queued", "app-b", None, _NOW),
            ("paused", "app-a", None, _NOW),
        ):
            cycle = _make_cycle(project_id=project, campaign_id=campaign, created_at=created_at)
            await registry.create_cycle(cycle)
            found[name] = (await registry.create_run(_make_run(cycle.cycle_id))).run_id
        await registry.update_run_status(found["running"], RunStatus.RUNNING)
        await registry.update_run_status(found["paused"], RunStatus.RUNNING)
        await registry.update_run_status(found["paused"], RunStatus.PAUSED)
        ours = set(found.values())

        async def read(*statuses: RunStatus) -> list[tuple[str, str | None]]:
            return [x for x in await registry.runs_in_status(statuses) if x[0] in ours]

        assert await read(RunStatus.RUNNING) == [(found["running"], "cmp_box00000001")]
        assert await read(RunStatus.RUNNING, RunStatus.QUEUED) == [
            (found["running"], "cmp_box00000001"),
            (found["queued"], None),
        ]


class TestGateDecisionFlow:
    """record → idempotent repeat → conflict (Plan §3.3 item 3)."""

    async def test_gate_decision_flow(self, registry):
        cycle = _make_cycle()
        await registry.create_cycle(cycle)

        run = _make_run(cycle.cycle_id)
        created = await registry.create_run(run)

        decision = GateDecision(
            gate_name="qa-review",
            decision=GateDecisionValue.APPROVED,
            decided_by="tester",
            decided_at=_NOW,
            notes="looks good",
        )
        updated = await registry.record_gate_decision(created.run_id, decision)
        assert len(updated.gate_decisions) == 1
        assert updated.gate_decisions[0].gate_name == "qa-review"
        assert updated.gate_decisions[0].decision == GateDecisionValue.APPROVED

        # Idempotent: same decision → no-op
        same_again = await registry.record_gate_decision(created.run_id, decision)
        assert len(same_again.gate_decisions) == 1

        # Conflict: different decision → error
        conflicting = GateDecision(
            gate_name="qa-review",
            decision=GateDecisionValue.REJECTED,
            decided_by="other-tester",
            decided_at=_NOW,
        )
        with pytest.raises(GateAlreadyDecidedError):
            await registry.record_gate_decision(created.run_id, conflicting)

        # Unknown gate → ValidationError
        unknown = GateDecision(
            gate_name="nonexistent-gate",
            decision=GateDecisionValue.APPROVED,
            decided_by="tester",
            decided_at=_NOW,
        )
        with pytest.raises(ValidationError):
            await registry.record_gate_decision(created.run_id, unknown)

    async def test_a_cancelled_cycles_gate_takes_no_decision(self, registry):
        """#3568: a completed run at its gate takes a decision until its cycle is cancelled. The
        one already recorded stands, and even the same one again is refused."""
        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        decided = await registry.create_run(_make_run(cycle.cycle_id))
        waiting = await registry.create_run(_make_run(cycle.cycle_id))
        approval = GateDecision(
            gate_name="qa-review",
            decision=GateDecisionValue.APPROVED,
            decided_by="tester",
            decided_at=_NOW,
        )
        await registry.record_gate_decision(decided.run_id, approval)
        await registry.cancel_cycle(cycle.cycle_id, by="human:op")

        for run in (decided, waiting):
            with pytest.raises(RunTerminalError, match=f"cycle {cycle.cycle_id} was cancelled"):
                await registry.record_gate_decision(run.run_id, approval)

        stored = [await registry.get_run(r.run_id) for r in (decided, waiting)]
        assert [len(r.gate_decisions) for r in stored] == [1, 0]


class TestArtifactRefAccumulation:
    """Multiple appends, order verified (Plan §3.3 item 4)."""

    async def test_artifact_ref_accumulation(self, registry):
        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        run = _make_run(cycle.cycle_id)
        created = await registry.create_run(run)

        r1 = await registry.append_artifact_refs(created.run_id, ("art-1", "art-2"))
        assert r1.artifact_refs == ("art-1", "art-2")

        r2 = await registry.append_artifact_refs(created.run_id, ("art-2", "art-3"))
        assert r2.artifact_refs == ("art-1", "art-2", "art-3")

        r3 = await registry.append_artifact_refs(created.run_id, ("art-1",))
        assert r3.artifact_refs == ("art-1", "art-2", "art-3")  # No change


class TestPagination:
    """create 10 cycles, list with limit=3, offset=3 (Plan §3.3 item 5)."""

    async def test_pagination(self, registry):
        project_id = f"pagination-{uuid.uuid4().hex[:8]}"
        for i in range(10):
            c = _make_cycle(
                cycle_id=f"pag-{i:03d}",
                project_id=project_id,
            )
            await registry.create_cycle(c)

        page = await registry.list_cycles(project_id, limit=3, offset=3)
        assert len(page) == 3

        all_cycles = await registry.list_cycles(project_id, limit=50, offset=0)
        assert len(all_cycles) == 10


class TestStatusFiltersBeforeThePage:
    """#1891: ``?status=`` filtered one LIMIT'd page, so the API answered "which of the newest
    50 cycles failed" — 11 of the deploy's 156 failed cycles. The filter now reads the project
    newest first in batches until the page is filled, as the memory adapter always did."""

    async def test_failed_cycles_older_than_the_page_are_found(self, registry, monkeypatch):
        from datetime import timedelta

        from adapters.cycles import postgres_cycle_registry

        monkeypatch.setattr(postgres_cycle_registry, "_STATUS_SCAN_BATCH", 3)
        project_id = f"status-{uuid.uuid4().hex[:8]}"
        for i in range(8):
            cycle = _make_cycle(
                cycle_id=f"st-{i:03d}", project_id=project_id, created_at=_NOW + timedelta(i)
            )
            await registry.create_cycle(cycle)
            run = await registry.create_run(_make_run(cycle.cycle_id))
            await registry.update_run_status(run.run_id, RunStatus.RUNNING)
            # the two OLDEST fail: past a limit of 2 and past the first batch of 3
            ending = RunStatus.FAILED if i < 2 else RunStatus.COMPLETED
            await registry.update_run_status(run.run_id, ending)

        page = await registry.list_cycles(project_id, status=CycleStatus.FAILED, limit=2)
        rest = await registry.list_cycles(project_id, status=CycleStatus.FAILED, limit=2, offset=1)

        assert [c.cycle_id for c in page] == ["st-001", "st-000"]
        assert [c.cycle_id for c in rest] == ["st-000"]


class TestPageReadsAreBatched:
    """#1976: the cycle list read each cycle's runs, and a status filter each cycle's latest run,
    one query per cycle. Both are now one read for the page; these hold what they return to what
    the per-cycle reads returned, on real SQL."""

    async def test_runs_for_cycles_carry_each_cycles_runs_in_order_with_their_gates(self, registry):
        project_id = f"batch-{uuid.uuid4().hex[:8]}"
        cycles = [_make_cycle(project_id=project_id) for _ in range(3)]
        for cycle in cycles:
            await registry.create_cycle(cycle)
        first = [await registry.create_run(_make_run(cycles[0].cycle_id)) for _ in range(3)]
        await registry.record_gate_decision(
            first[1].run_id,
            GateDecision(
                gate_name="qa-review",
                decision=GateDecisionValue.APPROVED,
                decided_by="integration-test",
                decided_at=_NOW,
            ),
        )
        second = await registry.create_run(_make_run(cycles[1].cycle_id))
        ids = [c.cycle_id for c in cycles]

        runs = await registry.list_runs_for_cycles(ids, limit_per_cycle=2)

        assert {k: [r.run_id for r in v] for k, v in runs.items()} == {
            ids[0]: [first[0].run_id, first[1].run_id],
            ids[1]: [second.run_id],
            ids[2]: [],
        }
        for cycle_id in ids:  # the per-cycle read, the same up to the cap
            assert runs[cycle_id] == (await registry.list_runs(cycle_id))[:2]
        assert [g.gate_name for g in runs[ids[0]][1].gate_decisions] == ["qa-review"]

    async def test_a_status_filter_reads_each_cycles_latest_run_not_its_first(self, registry):
        project_id = f"latest-{uuid.uuid4().hex[:8]}"
        cycle = _make_cycle(project_id=project_id)
        await registry.create_cycle(cycle)
        failed = await registry.create_run(_make_run(cycle.cycle_id))
        await registry.update_run_status(failed.run_id, RunStatus.RUNNING)
        await registry.update_run_status(failed.run_id, RunStatus.FAILED)
        retried = await registry.create_run(_make_run(cycle.cycle_id))
        await registry.update_run_status(retried.run_id, RunStatus.RUNNING)
        await registry.update_run_status(retried.run_id, RunStatus.COMPLETED)

        completed = await registry.list_cycles(project_id, status=CycleStatus.COMPLETED)
        failed_page = await registry.list_cycles(project_id, status=CycleStatus.FAILED)

        assert ([c.cycle_id for c in completed], failed_page) == ([cycle.cycle_id], [])


class TestConcurrentRunCreation:
    """asyncio.gather(create_run(...)) x20 iterations (Plan §3.3 item 6).

    All must get distinct run_numbers, no serialization errors leak.
    """

    async def test_concurrent_run_creation(self, registry):
        cycle = _make_cycle()
        await registry.create_cycle(cycle)

        successes = 0
        serial_retries = 0

        for iteration in range(20):
            runs = [_make_run(cycle.cycle_id) for _ in range(3)]
            results = await asyncio.gather(
                *[registry.create_run(r) for r in runs],
                return_exceptions=True,
            )

            created = []
            for r in results:
                if isinstance(r, Exception):
                    # Serialization failures are expected under contention
                    serial_retries += 1
                else:
                    created.append(r)
                    successes += 1

            # All successful creates must have distinct run_numbers
            numbers = [r.run_number for r in created]
            assert len(numbers) == len(set(numbers)), (
                f"Iteration {iteration}: duplicate run_numbers: {numbers}"
            )

        # At least some must succeed (we expect most to)
        assert successes > 0, "No runs succeeded in 20 iterations"

    async def test_with_the_retry_no_rollback_reaches_the_caller(self, migrated_pool):
        """#1976, on real Postgres: the same contention through a registry that retries. Bug
        caught: a serialization failure (40001) handed to the caller as a failed run creation,
        when running the transaction again allocates the next number. Three at once, twenty
        times: every creation succeeds, and the numbers are 1 to 60 with none repeated."""
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        registry = PostgresCycleRegistry(
            pool=migrated_pool, retry=TransientRetry(attempts=6, backoff_seconds=0.01)
        )
        cycle = _make_cycle()
        await registry.create_cycle(cycle)

        numbers: list[int] = []
        for _ in range(20):
            created = await asyncio.gather(
                *[registry.create_run(_make_run(cycle.cycle_id)) for _ in range(3)]
            )
            numbers.extend(r.run_number for r in created)

        assert sorted(numbers) == list(range(1, 61))


class TestTwoCallersAtOnce:
    """#3767: each call has begun before either writes, so what the second is told can only come
    from the row it waited for."""

    @staticmethod
    async def _run_in(registry, status: RunStatus) -> str:
        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        run = await registry.create_run(_make_run(cycle.cycle_id))
        await registry.update_run_status(run.run_id, RunStatus.RUNNING)
        if status is not RunStatus.RUNNING:
            await registry.update_run_status(run.run_id, status)
        return run.run_id

    @pytest.mark.parametrize(
        ("found", "first", "second"),
        [
            (RunStatus.RUNNING, RunStatus.CANCELLED, RunStatus.COMPLETED),
            (RunStatus.RUNNING, RunStatus.CANCELLED, RunStatus.FAILED),
            (RunStatus.PAUSED, RunStatus.CANCELLED, RunStatus.RUNNING),
            (RunStatus.RUNNING, RunStatus.COMPLETED, RunStatus.CANCELLED),
            (RunStatus.PAUSED, RunStatus.RUNNING, RunStatus.RUNNING),  # two resumes (#3769)
        ],
    )
    async def test_the_first_status_change_stands_and_the_second_is_refused(
        self, registry, migrated_pool, found, first, second
    ):
        """Bug caught: both callers told that they succeeded, so a run whose cancel was accepted
        reads completed, failed, or running again, and one that completed reads cancelled."""
        run_id = await self._run_in(registry, found)

        def ask(status: RunStatus):
            if status is RunStatus.CANCELLED:
                return registry.cancel_run(run_id)  # as the cancel routes ask
            return registry.update_run_status(run_id, status)

        _, refused = await at_once(migrated_pool, "cycle_runs", ask(first), ask(second))

        assert isinstance(refused, IllegalStateTransitionError)
        assert refused.current is first
        assert (await registry.get_run(run_id)).status == first

    async def test_a_direct_cancels_reason_is_kept_with_its_status(self, registry):
        """#3875. Bugs caught: the reason dropped from the statement that cancels the run; or a
        later reason-less attempt to end the run clearing it."""
        run_id = await self._run_in(registry, RunStatus.RUNNING)

        await registry.cancel_run(run_id, failure_reason="cancelled_without_successor")
        for later in (
            registry.cancel_run(run_id),
            registry.supersede_run(run_id),
            registry.update_run_status(run_id, RunStatus.CANCELLED),
        ):
            with pytest.raises(IllegalStateTransitionError):
                await later

        run = await registry.get_run(run_id)
        assert (run.status, run.failure_reason) == (
            RunStatus.CANCELLED,
            "cancelled_without_successor",
        )

    async def test_artifacts_added_at_once_are_all_on_the_run(self, registry, migrated_pool):
        """Bug caught: the later list written over the earlier, so an artifact that was stored is
        on no run; or one that both add listed twice."""
        run_id = await self._run_in(registry, RunStatus.RUNNING)

        await at_once(
            migrated_pool,
            "cycle_runs",
            registry.append_artifact_refs(run_id, ("art_a", "art_shared")),
            registry.append_artifact_refs(run_id, ("art_shared", "art_b")),
        )

        assert (await registry.get_run(run_id)).artifact_refs == ("art_a", "art_shared", "art_b")

    @staticmethod
    def _approval(decided_by: str) -> GateDecision:
        return GateDecision(
            gate_name="qa-review",
            decision=GateDecisionValue.APPROVED,
            decided_by=decided_by,
            decided_at=_NOW,
        )

    @pytest.mark.parametrize(
        ("found", "ends"),
        [
            (RunStatus.PAUSED, lambda registry, run_id: registry.cancel_run(run_id)),
            (RunStatus.COMPLETED, lambda registry, run_id: registry.park_run(run_id, "expired")),
        ],
        ids=["cancelled", "parked"],
    )
    async def test_a_gate_takes_no_decision_on_a_run_ended_at_that_moment(
        self, registry, migrated_pool, found, ends
    ):
        """Bug caught: an approval recorded on a run that had just been cancelled."""
        run_id = await self._run_in(registry, found)

        _, refused = await at_once(
            migrated_pool,
            "cycle_runs, cycle_gate_decisions",
            ends(registry, run_id),
            registry.record_gate_decision(run_id, self._approval("human:owner")),
        )

        assert isinstance(refused, RunTerminalError)
        run = await registry.get_run(run_id)
        assert (run.status, run.gate_decisions) == (RunStatus.CANCELLED, ())

    @pytest.mark.parametrize(
        ("decided_by", "parked", "ends"),
        [
            ("human:owner", False, (RunStatus.COMPLETED, None)),
            ("system:plan_validation", True, (RunStatus.CANCELLED, "expired")),
        ],
    )
    async def test_a_run_is_not_parked_over_a_persons_decision_made_at_that_moment(
        self, registry, migrated_pool, decided_by, parked, ends
    ):
        """Bug caught: a person told that their approval was recorded, and the run they approved
        cancelled because nobody answered in time."""
        run_id = await self._run_in(registry, RunStatus.COMPLETED)

        _, was_parked = await at_once(
            migrated_pool,
            "cycle_runs, cycle_gate_decisions",
            registry.record_gate_decision(run_id, self._approval(decided_by)),
            registry.park_run(run_id, "expired"),
        )

        run = await registry.get_run(run_id)
        assert was_parked is parked
        assert (run.status, run.failure_reason) == ends
        assert [d.decided_by for d in run.gate_decisions] == [decided_by]

    async def test_a_cancelled_cycles_runs_are_all_there_to_cancel(self, registry, migrated_pool):
        """The cancel route cancels the cycle, then every run that it lists. Bug caught: the next
        workload's run created after that listing, which nothing ends."""
        cycle = _make_cycle()
        await registry.create_cycle(cycle)

        async def cancel_and_list():
            await registry.cancel_cycle(cycle.cycle_id, by="human:op")
            return await registry.list_runs(cycle.cycle_id)

        created, listed = await at_once(
            migrated_pool,
            "cycle_runs",
            registry.create_run(_make_run(cycle.cycle_id)),
            cancel_and_list(),
        )

        assert [run.run_id for run in listed] == [created.run_id]


class TestMigrationRunnerIdempotent:
    """run apply_migrations() twice, no error (Plan §3.3 item 7)."""

    async def test_migration_runner_idempotent(self, pool):
        from pathlib import Path

        from squadops.api.runtime.migrations import apply_migrations

        migrations_dir = Path(__file__).parents[3] / "infra" / "migrations"

        await apply_migrations(pool, migrations_dir)
        second = await apply_migrations(pool, migrations_dir)
        assert second == 0  # Nothing new to apply


class TestTimestampsSetOnce:
    """running→paused→running→completed, verify started_at unchanged (Plan §3.3 item 8)."""

    async def test_timestamps_set_once(self, registry):
        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        run = _make_run(cycle.cycle_id)
        created = await registry.create_run(run)

        running1 = await registry.update_run_status(created.run_id, RunStatus.RUNNING)
        first_started_at = running1.started_at
        assert first_started_at is not None

        await registry.update_run_status(created.run_id, RunStatus.PAUSED)
        running2 = await registry.update_run_status(created.run_id, RunStatus.RUNNING)

        # started_at must not change (COALESCE semantics)
        assert running2.started_at == first_started_at

        completed = await registry.update_run_status(created.run_id, RunStatus.COMPLETED)
        assert completed.started_at == first_started_at
        assert completed.finished_at is not None


class TestCancelCycleBlocksNewRuns:
    """cancel → create_run raises (Plan §3.3 item 9)."""

    async def test_cancel_cycle_blocks_new_runs(self, registry):
        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        await registry.cancel_cycle(cycle.cycle_id, by="human:op")

        run = _make_run(cycle.cycle_id)
        with pytest.raises(IllegalStateTransitionError):
            await registry.create_run(run)


class TestCancelRunIndependent:
    """cancel cycle, then cancel run separately (Plan §3.3 item 10)."""

    async def test_cancel_existing_runs_independent(self, registry):
        cycle = _make_cycle()
        await registry.create_cycle(cycle)
        run = _make_run(cycle.cycle_id)
        created = await registry.create_run(run)

        # Cancel the cycle
        await registry.cancel_cycle(cycle.cycle_id, by="human:op")

        # Cancel the existing run independently (should succeed)
        await registry.cancel_run(created.run_id)
        cancelled = await registry.get_run(created.run_id)
        assert cancelled.status == RunStatus.CANCELLED


class TestPersistenceAcrossAdapterRestart:
    """Create cycle + run, instantiate new adapter, verify data (Plan §3.3 item 11).

    This proves the core objective: durability across process lifetimes.
    """

    async def test_persistence_across_adapter_restart(self, migrated_pool):
        from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry

        # Adapter instance 1: create data
        registry1 = PostgresCycleRegistry(pool=migrated_pool, retry=ONE_TRY)
        cycle = _make_cycle()
        await registry1.create_cycle(cycle)
        run = _make_run(cycle.cycle_id)
        created_run = await registry1.create_run(run)
        await registry1.update_run_status(created_run.run_id, RunStatus.RUNNING)

        # "Restart": create a completely new adapter instance
        registry2 = PostgresCycleRegistry(pool=migrated_pool, retry=ONE_TRY)

        # Verify cycle survives
        fetched_cycle = await registry2.get_cycle(cycle.cycle_id)
        assert fetched_cycle.cycle_id == cycle.cycle_id
        assert fetched_cycle.project_id == cycle.project_id
        assert fetched_cycle.task_flow_policy.mode == FlowMode.SEQUENTIAL

        # Verify run survives with correct state
        fetched_run = await registry2.get_run(created_run.run_id)
        assert fetched_run.run_id == created_run.run_id
        assert fetched_run.status == RunStatus.RUNNING
        assert fetched_run.started_at is not None
