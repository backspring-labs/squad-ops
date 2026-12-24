"""Tests for the SIP-0079 correction protocol, owned by ``CorrectionRunner``
since SIP-0097 slice 3 (renamed from test_correction_protocol.py).

Covers all 4 correction paths (continue, patch, rewind, abort),
plan delta storage, max_correction_attempts, correction task checkpointing,
and CORRECTION_INITIATED/DECIDED/COMPLETED event emission. Most tests drive
the protocol end-to-end through the executor (which composes the default
runner); ``TestCorrectionRunnerStandalone`` constructs the collaborator
directly, without a ``DispatchedFlowExecutor`` instance (SIP-0097 §9).
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from adapters.cycles.filesystem_artifact_vault import FilesystemArtifactVault
from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
from squadops.cycles.failure_attribution import TerminalKind
from squadops.cycles.models import (
    AgentProfileEntry,
    Cycle,
    Run,
    RunStatus,
    SquadProfile,
    TaskFlowPolicy,
)
from squadops.cycles.run_loop_summary import RunTerminalDecision
from squadops.cycles.task_outcome import CorrectionTerminationReason, TaskOutcome
from squadops.events.types import EventType
from squadops.tasks.models import TaskResult

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

pytestmark = [pytest.mark.domain_orchestration]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_registry():
    mock = AsyncMock()
    mock.get_run.return_value = Run(
        run_id="run_001",
        cycle_id="cyc_001",
        run_number=1,
        status="queued",
        initiated_by="api",
        resolved_config_hash="hash",
    )
    mock.update_run_status.side_effect = lambda run_id, status: Run(
        run_id=run_id,
        cycle_id="cyc_001",
        run_number=1,
        status=status.value,
        initiated_by="api",
        resolved_config_hash="hash",
    )
    mock.append_artifact_refs.return_value = mock.get_run.return_value
    mock.get_latest_checkpoint.return_value = None
    return mock


@pytest.fixture
def mock_vault():
    mock = AsyncMock()
    mock.store.side_effect = lambda ref, content: ref
    return mock


@pytest.fixture
def mock_queue(reply_router):
    mock = AsyncMock()
    mock.ack.return_value = None
    mock.invalidate_queue.return_value = None
    mock.consume.return_value = []
    # SIP-0094: publishing a comms.task auto-delivers the agent reply via the
    # reply router (the executor no longer polls a reply queue).
    return reply_router.bind(mock)


#: The squad profile every correction protocol in production runs under. Since 1.8.1 the
#: runner requires one (SIP-0108 §10i item 1): resolving a role without a profile used to
#: return an agent id equal to the role — a queue no agent consumes — and these harnesses
#: were the only callers that relied on it. Supplied once here rather than at ~250 call
#: sites; a test that cares about resolution builds its own profile and passes it.
_HARNESS_PROFILE = SquadProfile(
    profile_id="full",
    name="Full Squad",
    description="All",
    version=1,
    agents=(
        AgentProfileEntry(
            agent_id="nat", role="strat", model="gpt-4", enabled=True, serves_roles=("strat",)
        ),
        AgentProfileEntry(
            agent_id="neo", role="dev", model="gpt-4", enabled=True, serves_roles=("dev",)
        ),
        AgentProfileEntry(
            agent_id="eve", role="qa", model="gpt-4", enabled=True, serves_roles=("qa",)
        ),
        AgentProfileEntry(
            agent_id="data-agent", role="data", model="gpt-4", enabled=True, serves_roles=("data",)
        ),
        AgentProfileEntry(
            agent_id="max", role="lead", model="gpt-4", enabled=True, serves_roles=("lead",)
        ),
        AgentProfileEntry(
            agent_id="bob", role="builder", model="gpt-4", enabled=True, serves_roles=("builder",)
        ),
    ),
    created_at=NOW,
)


def _runner_class():
    """``CorrectionRunner`` with the harness profile defaulted onto both protocol entries."""
    from squadops.execution.correction_runner import CorrectionRunner

    class _CorrectionRunnerUnderProfile(CorrectionRunner):
        async def run_correction_protocol(self, *args, **kwargs):
            kwargs.setdefault("profile", _HARNESS_PROFILE)
            return await super().run_correction_protocol(*args, **kwargs)

        async def reexecute_repaired_suite(self, *args, **kwargs):
            kwargs.setdefault("profile", _HARNESS_PROFILE)
            return await super().reexecute_repaired_suite(*args, **kwargs)

    return _CorrectionRunnerUnderProfile


@pytest.fixture
def mock_squad_profile():
    mock = AsyncMock()
    profile = SquadProfile(
        profile_id="full",
        name="Full Squad",
        description="All",
        version=1,
        agents=(
            AgentProfileEntry(
                agent_id="nat", role="strat", model="gpt-4", enabled=True, serves_roles=("strat",)
            ),
            AgentProfileEntry(
                agent_id="neo", role="dev", model="gpt-4", enabled=True, serves_roles=("dev",)
            ),
            AgentProfileEntry(
                agent_id="eve", role="qa", model="gpt-4", enabled=True, serves_roles=("qa",)
            ),
            AgentProfileEntry(
                agent_id="data-agent",
                role="data",
                model="gpt-4",
                enabled=True,
                serves_roles=("data",),
            ),
            AgentProfileEntry(
                agent_id="max", role="lead", model="gpt-4", enabled=True, serves_roles=("lead",)
            ),
        ),
        created_at=NOW,
    )
    mock.resolve_snapshot.return_value = (profile, "sha256:abc")
    return mock


@pytest.fixture
def mock_event_bus():
    return MagicMock()


@pytest.fixture
def cycle():
    return Cycle(
        cycle_id="cyc_001",
        project_id="hello_squad",
        created_at=NOW,
        created_by="system",
        prd_ref="prd_ref_123",
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
        applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
    )


@pytest.fixture
def run():
    return Run(
        run_id="run_001",
        cycle_id="cyc_001",
        run_number=1,
        status="queued",
        initiated_by="api",
        resolved_config_hash="hash",
    )


@pytest.fixture
def executor(
    mock_registry,
    mock_vault,
    mock_queue,
    mock_squad_profile,
    mock_event_bus,
    cycle,
    run,
):
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    mock_registry.get_cycle.return_value = cycle
    mock_registry.get_run.return_value = run
    # SIP-0097 slice 3: the event bus must be passed at construction — the
    # default CorrectionRunner captures it in __init__, so a post-hoc
    # `ex._cycle_event_bus = ...` assignment would not reach correction events.
    ex = DispatchedFlowExecutor(
        cycle_registry=mock_registry,
        artifact_vault=mock_vault,
        queue=mock_queue,
        squad_profile=mock_squad_profile,
        task_timeout=5.0,
        reply_router=mock_queue.reply_router,
        event_bus=mock_event_bus,
        project_registry=None,
        campaign_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )
    return ex


def _script_replies(reply_router, script):
    """Drive the reply router from a list of (status, outputs, error) tuples.

    Each dispatch (in order) gets the next scripted reply, exactly as the old
    scripted consume side_effect did. After the script is exhausted, replies
    default to SUCCEEDED — same fallback as before.
    """
    idx = {"n": 0}

    def responder(env):
        i = idx["n"]
        idx["n"] += 1
        if i < len(script):
            status, outputs, error = script[i]
        else:
            status, outputs, error = ("SUCCEEDED", {"summary": "ok", "role": "strat"}, None)
        return TaskResult(
            task_id=env["task_id"],
            status=status,
            outputs=outputs,
            error=error,
        )

    reply_router.responder = responder


# ---------------------------------------------------------------------------
# Correction protocol: continue path
# ---------------------------------------------------------------------------


class TestCorrectionContinue:
    """Correction path 'continue': reset failures, proceed to next task."""

    async def test_continue_path_allows_remaining_tasks(
        self, executor, mock_queue, mock_registry, mock_event_bus
    ):
        """Semantic failure -> correction decides 'continue' -> remaining tasks run."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "continue",
            "role": "lead",
            "correction_path": "continue",
            "decision_rationale": "Non-critical failure",
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "Transient issue",
        }
        script = [
            # Task 1: semantic failure
            ("FAILED", semantic_outputs, "bad output"),
            # Correction: analyze_failure succeeds
            (
                "SUCCEEDED",
                {
                    "classification": "execution",
                    "analysis_summary": "ok",
                    "role": "data",
                },
                None,
            ),
            # Correction: correction_decision succeeds with "continue"
            ("SUCCEEDED", correction_decision, None),
            # Tasks 2-5: succeed
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (failed) + 2 (correction) + 4 (remaining) = 7
        assert mock_queue.publish.call_count == 7

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.COMPLETED in terminal_statuses


# ---------------------------------------------------------------------------
# Correction protocol: patch path
# ---------------------------------------------------------------------------


class TestCorrectionPatch:
    """Correction path 'patch': dispatch repair tasks, then proceed."""

    async def test_patch_dispatches_repair_tasks(
        self, executor, mock_queue, mock_registry, mock_event_bus
    ):
        """Patch path -> repair tasks dispatched, then remaining tasks proceed."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "Fix is localized",
            "affected_task_types": ["development.develop"],
            "classification": "work_product",
            "analysis_summary": "Output quality issue",
        }
        script = [
            # Task 1: semantic failure
            ("FAILED", semantic_outputs, "bad output"),
            # Correction: analyze_failure
            (
                "SUCCEEDED",
                {
                    "classification": "work_product",
                    "analysis_summary": "quality",
                    "role": "data",
                },
                None,
            ),
            # Correction: correction_decision -> patch
            ("SUCCEEDED", correction_decision, None),
            # Repair: development.correction_repair
            ("SUCCEEDED", {"summary": "repaired", "role": "dev"}, None),
            # #374: a patch re-runs the ORIGINAL failed check (Task 1) — now passes
            ("SUCCEEDED", {"summary": "task1 re-run ok", "role": "dev"}, None),
            # Tasks 2-5: succeed
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (failed) + 2 (correction) + 1 (repair, #556: dev only) +
        # 1 (#374 re-run of Task 1) + 4 (remaining) = 9
        assert mock_queue.publish.call_count == 9

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.COMPLETED in terminal_statuses

    async def test_kept_progress_is_what_the_next_round_repairs(
        self, executor, mock_queue, mock_registry, mock_vault
    ):
        """#1522, entered at ``execute_run``. Bugs caught: the kept repair not stored as accepted
        state; the task re-dispatched (re-authored from scratch) instead of the next round
        starting from the retest; the next round's verification run against the workspace the
        kept repair improved on, which the envelope held from before the task's first attempt.
        Acceptance itself is stubbed here and proven in ``test_outcome_routing``."""
        import dataclasses
        from collections import Counter

        from squadops.cycles.patch_verification import candidate_revision_id
        from squadops.execution.patch_acceptance import (
            KEEP_PROGRESS,
            KEPT_ARTIFACTS_KEY,
            KEPT_NEXT_FAILURE_KEY,
            KEPT_OUTPUTS_KEY,
        )

        mock_registry.get_cycle.return_value = dataclasses.replace(
            mock_registry.get_cycle.return_value,
            applied_defaults={
                # The build steps after the framing ones: `development.develop`'s contract
                # carries the acceptance workspace the next round verifies against.
                "build_tasks": ["development.develop", "qa.test"],
                "max_correction_attempts": 3,
                "correction_steps": ["analyze", "decide", "repair"],
            },
        )
        decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "Fix is localized",
            "affected_task_types": ["development.develop"],
            "classification": "work_product",
            "analysis_summary": "Output quality issue",
        }
        kept = {"name": "src/app_fix.py", "content": "fixed = True\n", "type": "source"}
        # A vault that returns what it stored: the workspace is re-derived by reading it back.
        blobs: dict = {}

        def _store(ref, content):
            blobs[ref.artifact_id] = (ref, content)
            return ref

        mock_vault.store.side_effect = _store
        mock_vault.retrieve.side_effect = lambda artifact_id: blobs[artifact_id]
        dispatched: Counter = Counter()
        failed_task: dict = {}

        def responder(env):
            tid = env["task_id"]
            dispatched[tid] += 1
            if "correction_decision" in tid:
                return TaskResult(task_id=tid, status="SUCCEEDED", outputs=decision)
            if tid.startswith("corr-"):
                return TaskResult(
                    task_id=tid,
                    status="SUCCEEDED",
                    outputs={"summary": "ok", "role": "data", "classification": "work_product"},
                )
            if tid.startswith("repair-"):
                # A repair with content: an empty one is refunded before acceptance is asked.
                return TaskResult(
                    task_id=tid,
                    status="SUCCEEDED",
                    outputs={"summary": "repaired", "role": "dev", "artifacts": [dict(kept)]},
                )
            if env["task_type"] == "development.develop" and not failed_task:
                failed_task["id"] = tid
                return TaskResult(
                    task_id=tid,
                    status="FAILED",
                    outputs={"outcome_class": TaskOutcome.SEMANTIC_FAILURE, "role": "dev"},
                    error="suite fails",
                )
            return TaskResult(task_id=tid, status="SUCCEEDED", outputs={"summary": "ok"})

        mock_queue.reply_router.responder = responder
        calls: list[dict] = []

        async def accept(envelope, result, repair_artifacts, holder, **kwargs):
            calls.append({"result": result, **kwargs})
            if len(calls) == 1:
                holder[KEPT_ARTIFACTS_KEY] = [kept]
                holder[KEPT_OUTPUTS_KEY] = {
                    "artifacts": [kept],
                    "validation_result": {
                        "persisted_revision_id": candidate_revision_id(None, [kept])
                    },
                    # #2612: the failed task's removal, kept with the candidate.
                    "deletions": ["src/app_old.py"],
                }
                holder[KEPT_NEXT_FAILURE_KEY] = TaskResult(
                    task_id=envelope.task_id,
                    status="FAILED",
                    outputs={"outcome_class": TaskOutcome.SEMANTIC_FAILURE, "role": "qa"},
                    error="Repaired suite still fails (exit 1)",
                )
                return KEEP_PROGRESS
            holder["patched_result"] = TaskResult(
                task_id=envelope.task_id, status="SUCCEEDED", outputs={"summary": "repaired"}
            )
            return "accept_patch"

        with (
            patch.object(executor, "_try_accept_patch", new=accept),
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert len(calls) == 2
        # The next round repaired the retest's failure, and the task was never re-dispatched.
        assert calls[1]["result"].error == "Repaired suite still fails (exit 1)"
        assert dispatched[failed_task["id"]] == 1
        # The kept repair is accepted state, stored under the failed task's type...
        stored = [
            (c.args[0].filename, c.args[0].metadata.get("producing_task_type"))
            for c in mock_vault.store.call_args_list
        ]
        assert ("src/app_fix.py", "development.develop") in stored
        assert ("src/app_old.py", "development.develop") in stored
        # ...and the next round verified against the tree that includes it.
        workspace = calls[1]["enriched_envelope"].inputs["acceptance_workspace_files"]
        assert workspace["src/app_fix.py"] == "fixed = True\n"
        terminal = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert terminal[-1] == RunStatus.COMPLETED

    async def test_patch_rerun_never_converges_fails_run(self, executor, mock_queue, mock_registry):
        """#374: a patch whose re-run never passes must FAIL the run, not false-complete.

        Catches the pre-#374 false-green (#276 class): a ``patch`` advanced
        unconditionally, so a task whose repair never actually fixed the check still
        reached COMPLETED. Now a ``patch`` re-runs the original check; a persistent
        failure re-enters correction until ``max_correction_attempts`` exhausts,
        raising ``_ExecutionError`` → the run is FAILED, never COMPLETED.
        """
        import dataclasses

        cycle_2 = dataclasses.replace(
            mock_registry.get_cycle.return_value,
            applied_defaults={
                "max_correction_attempts": 2,
                "correction_steps": ["analyze", "decide", "repair"],
            },
        )
        mock_registry.get_cycle.return_value = cycle_2

        patch_decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "Fix is localized",
            "affected_task_types": ["development.develop"],
            "classification": "work_product",
            "analysis_summary": "Output quality issue",
        }

        def responder(env):
            tid = env["task_id"]
            if "correction_decision" in tid:
                return TaskResult(
                    task_id=tid, status="SUCCEEDED", outputs=patch_decision, error=None
                )
            if tid.startswith("corr-") or tid.startswith("repair-"):
                # analyze_failure / repair all succeed
                return TaskResult(
                    task_id=tid,
                    status="SUCCEEDED",
                    outputs={
                        "summary": "ok",
                        "role": "data",
                        "classification": "work_product",
                        "analysis_summary": "quality",
                    },
                    error=None,
                )
            # An original plan task: its check keeps failing on every re-run.
            return TaskResult(
                task_id=tid,
                status="FAILED",
                outputs={"outcome_class": TaskOutcome.SEMANTIC_FAILURE, "role": "dev"},
                error="check still failing",
            )

        mock_queue.reply_router.responder = responder

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        terminal_statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        # The #374 guarantee: a non-converging repair fails honestly, never false-green.
        assert RunStatus.FAILED in terminal_statuses
        assert RunStatus.COMPLETED not in terminal_statuses
        # Proof the check was actually re-run (not advanced-on-first-patch): the old
        # behavior was exactly 5 publishes (1 fail + 2 correction + 2 repair) then a
        # false-advance; re-running past the first patch exceeds that.
        assert mock_queue.publish.call_count > 5


# ---------------------------------------------------------------------------
# Correction/repair task artifact persistence (silent-drop fix)
# ---------------------------------------------------------------------------


class TestCorrectionTaskArtifactStorage:
    """Until this fix landed, the correction-task and repair-task success
    branches called `_checkpoint_correction_task` directly — which only
    snapshots existing `all_artifact_refs` into a checkpoint and does NOT
    persist new artifacts from the task's outputs. Cycles 4b and 6 both
    showed the symptom: builder.assemble_repair runs, produces a
    qa_handoff.md in its outputs, the executor checkpoints completion,
    and the qa_handoff.md never reaches the artifact registry — the run
    marks 'completed' while violating its own contract."""

    async def test_helper_stores_each_artifact_via_vault(self, executor, mock_vault):
        """Unit-level: the helper iterates outputs.artifacts and stores each."""
        from squadops.cycles.models import Cycle, TaskFlowPolicy
        from squadops.tasks.models import TaskEnvelope, TaskResult

        cycle = Cycle(
            cycle_id="cyc_x",
            project_id="proj",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="ref",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
        )
        envelope = TaskEnvelope(
            task_id="repair-1",
            agent_id="bob",
            cycle_id="cyc_x",
            pulse_id="p",
            project_id="proj",
            task_type="builder.assemble_repair",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "builder"},
        )
        result = TaskResult(
            task_id="repair-1",
            status="SUCCEEDED",
            outputs={
                "artifacts": [
                    {
                        "name": "qa_handoff.md",
                        "content": "## How to Run Backend\n...",
                        "media_type": "text/markdown",
                        "type": "document",
                    },
                    {
                        "name": "requirements.txt",
                        "content": "fastapi\nuvicorn\n",
                        "media_type": "text/plain",
                        "type": "config",
                    },
                ],
            },
        )

        all_refs: list[str] = []
        stored: list = []
        await executor._correction_runner._store_correction_task_artifacts(
            result, envelope, cycle, "run_x", all_refs, stored
        )

        # Both artifacts hit the vault.
        assert mock_vault.store.call_count == 2
        stored_filenames = {call.args[0].filename for call in mock_vault.store.call_args_list}
        assert stored_filenames == {"qa_handoff.md", "requirements.txt"}

        # all_artifact_refs and stored_artifacts both got the new refs.
        assert len(all_refs) == 2
        assert len(stored) == 2
        # producing_task_type metadata pinned so triage can attribute the
        # artifact to the repair pass, not the original failed task.
        first_ref = mock_vault.store.call_args_list[0].args[0]
        assert first_ref.metadata.get("producing_task_type") == "builder.assemble_repair"

    async def test_helper_no_op_when_no_artifacts(self, executor, mock_vault):
        """Repair tasks that fail or produce no artifacts must not crash
        and must not call the vault. Defensive check on the absence
        path."""
        from squadops.cycles.models import Cycle, TaskFlowPolicy
        from squadops.tasks.models import TaskEnvelope, TaskResult

        cycle = Cycle(
            cycle_id="cyc_x",
            project_id="proj",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="ref",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
        )
        envelope = TaskEnvelope(
            task_id="corr-1",
            agent_id="data-agent",
            cycle_id="cyc_x",
            pulse_id="p",
            project_id="proj",
            task_type="data.analyze_failure",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "data"},
        )
        result = TaskResult(
            task_id="corr-1",
            status="SUCCEEDED",
            outputs={"summary": "no artifacts"},  # no "artifacts" key
        )

        all_refs: list[str] = []
        stored: list = []
        await executor._correction_runner._store_correction_task_artifacts(
            result, envelope, cycle, "run_x", all_refs, stored
        )

        assert mock_vault.store.call_count == 0
        assert all_refs == []
        assert stored == []

    async def test_only_types_filter_stores_report_and_drops_workspace_files(
        self, executor, mock_vault
    ):
        """#1017 unit half: with ``only_types=("test_report",)`` the helper stores
        the report and drops everything else. The bug the drop-half catches: a
        failed retest re-emits its whole patched tree as ``test``-typed artifacts,
        and storing those under the failed task's own producing_task_type would
        make them read as legitimate qa output to every workspace view —
        quietly defeating the rejected-candidate exclusion (pf-31 Fix E)."""
        from squadops.cycles.models import Cycle, TaskFlowPolicy
        from squadops.tasks.models import TaskEnvelope, TaskResult

        cycle = Cycle(
            cycle_id="cyc_x",
            project_id="proj",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="ref",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
        )
        envelope = TaskEnvelope(
            task_id="retest-run_x-00-qa.test",
            agent_id="eve",
            cycle_id="cyc_x",
            pulse_id="p",
            project_id="proj",
            task_type="qa.test",
            correlation_id="corr",
            causation_id="task-qa",
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "qa", "retest": True},
        )
        result = TaskResult(
            task_id="retest-run_x-00-qa.test",
            status="FAILED",
            outputs={
                "artifacts": [
                    {
                        "name": "__tests__/api.test.ts",
                        "content": "test body",
                        "media_type": "text/typescript",
                        "type": "test",
                    },
                    {
                        "name": "app/api/runs/route.ts",
                        "content": "repaired route",
                        "media_type": "text/typescript",
                        "type": "test",
                    },
                    {
                        "name": "test_report.md",
                        "content": "# Test Execution Report\n\nFAIL api.test.ts > join 201",
                        "media_type": "text/markdown",
                        "type": "test_report",
                    },
                ],
            },
        )

        all_refs: list[str] = []
        stored: list = []
        await executor._correction_runner._store_correction_task_artifacts(
            result, envelope, cycle, "run_x", all_refs, stored, only_types=("test_report",)
        )

        assert mock_vault.store.call_count == 1
        stored_ref = mock_vault.store.call_args_list[0].args[0]
        assert stored_ref.filename == "test_report.md"
        # The failing-test line — the evidence #1012's adjudication needed — survives.
        assert b"FAIL api.test.ts > join 201" in mock_vault.store.call_args_list[0].args[1]
        assert len(all_refs) == 1

    async def test_repair_artifacts_reach_vault_in_patch_flow(
        self, executor, mock_queue, mock_registry, mock_vault, mock_event_bus
    ):
        """End-to-end through the patch path: a builder.assemble failure
        triggers the correction protocol; the repair task's qa_handoff.md
        artifact MUST land in the vault. Direct regression guard for the
        cycle-4b / cycle-6 silent-drop pattern."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "builder",
        }
        correction_decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "Missing section",
            "affected_task_types": ["builder.assemble"],
            "classification": "work_product",
            "analysis_summary": "qa_handoff.md missing required sections",
        }
        # The repair output that previously got dropped.
        repaired_qa_handoff = {
            "summary": "repaired",
            "role": "builder",
            "artifacts": [
                {
                    "name": "qa_handoff.md",
                    "content": "## How to Test\n...\n## Expected Behavior\n...\n",
                    "media_type": "text/markdown",
                    "type": "document",
                },
            ],
        }
        script = [
            ("FAILED", semantic_outputs, "missing sections"),
            (
                "SUCCEEDED",
                {
                    "classification": "work_product",
                    "analysis_summary": "qa_handoff incomplete",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", correction_decision, None),
            ("SUCCEEDED", repaired_qa_handoff, None),
            # remaining tasks just succeed
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Look for qa_handoff.md among the stored artifacts. Plan_deltas
        # also hit the vault (correctly) — filter to the artifact under test.
        stored_filenames = [call.args[0].filename for call in mock_vault.store.call_args_list]
        assert "qa_handoff.md" in stored_filenames, (
            f"qa_handoff.md missing from vault stores; got: {stored_filenames}"
        )

        # And the run completed successfully (the storage doesn't break
        # the existing checkpoint flow).
        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.COMPLETED in terminal_statuses

    async def test_repair_sequence_dispatches_no_validate_step(
        self, executor, mock_queue, mock_registry, mock_vault, mock_event_bus
    ):
        """#556: the repair sequence dispatches NO qa.validate_repair task,
        and the repair's outputs land in prior_outputs WITHOUT `artifacts`
        (fan-in convention) — the repaired files reach the overlay via
        `repair_artifacts`, not prompt context. A validate dispatch
        reappearing here means an unconsumed LLM turn re-entered the loop;
        artifacts reappearing in prior_outputs means full file contents
        are bloating every downstream prompt again."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "Localized fix",
            "affected_task_types": ["development.develop"],
            "classification": "work_product",
            "analysis_summary": "Output quality issue",
        }
        repair_with_artifacts = {
            "summary": "[dev] repaired",
            "role": "dev",
            "artifacts": [
                {
                    "name": "frontend/src/components/RunDetail.jsx",
                    "content": "import React from 'react';\nexport default function RunDetail() {}\n",
                    "media_type": "text/javascript",
                    "type": "source",
                },
            ],
        }
        script = [
            ("FAILED", semantic_outputs, "missing component"),
            (
                "SUCCEEDED",
                {
                    "classification": "work_product",
                    "analysis_summary": "missing RunDetail.jsx",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", correction_decision, None),
            ("SUCCEEDED", repair_with_artifacts, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        publishes = [_published_envelope(c) for c in mock_queue.publish.call_args_list]
        assert not any(p["task_type"] == "qa.validate_repair" for p in publishes), (
            "no qa.validate_repair task may be dispatched (#556)"
        )
        # The dev repair DID run, and later envelopes see its summary but
        # not its file contents.
        assert any(p["task_id"].startswith("repair-") for p in publishes)
        later_with_dev = [
            p["inputs"]["prior_outputs"]["dev"]
            for p in publishes
            if "dev" in (p.get("inputs", {}).get("prior_outputs") or {})
            and p["inputs"]["prior_outputs"]["dev"].get("summary") == "[dev] repaired"
        ]
        assert later_with_dev, "repair summary should reach downstream prior_outputs"
        assert all("artifacts" not in block for block in later_with_dev)


# ---------------------------------------------------------------------------
# Correction protocol: abort and rewind paths
# ---------------------------------------------------------------------------


class TestCorrectionTerminalPaths:
    """Abort and rewind paths both terminate the run as FAILED."""

    @pytest.mark.parametrize(
        "correction_path,rationale",
        [
            ("abort", "Unrecoverable"),
            ("rewind", "Need to go back"),
        ],
    )
    async def test_terminal_path_fails_run(
        self,
        executor,
        mock_queue,
        mock_registry,
        mock_event_bus,
        correction_path,
        rationale,
    ):
        """Both abort and rewind -> run transitions to FAILED."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": correction_path,
            "role": "lead",
            "correction_path": correction_path,
            "decision_rationale": rationale,
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "Issue found",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            (
                "SUCCEEDED",
                {
                    "classification": "execution",
                    "analysis_summary": "issue",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", correction_decision, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (task) + 2 (correction) = 3
        assert mock_queue.publish.call_count == 3

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.FAILED in terminal_statuses


class TestACorrectionWithoutItsModelServer:
    @pytest.mark.parametrize("step", ["analysis", "decision"])
    async def test_a_step_nobody_could_take_is_no_decision_to_abort(
        self, executor, mock_queue, mock_registry, step
    ):
        """#3799. A decision step that fails reads as "abort". Bug caught: a correction whose model
        server stayed away put on record as the squad's decision to end the run."""
        away = (
            "FAILED",
            {
                "outcome_class": TaskOutcome.BLOCKED,
                "infrastructure_block": {"reason": "model_server_away", "message": "away"},
            },
            "away",
        )
        analysis = {"classification": "execution", "analysis_summary": "issue", "role": "data"}
        failed = {"outcome_class": TaskOutcome.SEMANTIC_FAILURE, "role": "strat"}
        script = [("FAILED", failed, "bad"), ("SUCCEEDED", analysis, None), away]
        if step == "analysis":
            script[1] = away
        _script_replies(mock_queue.reply_router, script)

        await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert mock_queue.publish.call_count == (2 if step == "analysis" else 3)
        last = mock_registry.update_run_status.call_args_list[-1]
        assert last.args[1] == RunStatus.FAILED
        assert "had no model server" in last.kwargs["failure_reason"]
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal.kind == TerminalKind.INFRASTRUCTURE_FAILED


class TestAProposalFailsWithoutCorrection:
    """#2212: an increment's proposal the rails refused after its revision budget is a failed
    proposal run. The live case (the 2.2 cut's tier diagnostic, ``run_526cd42ff8a9``) entered the
    build correction loop instead: its repair wrote product source into the proposal run, and the
    run completed ``accepted`` with no change request."""

    async def test_the_run_fails_and_no_correction_task_is_dispatched(
        self, executor, mock_queue, mock_registry, run
    ):
        """Enters at ``execute_run`` on a proposal run, the call the live cycle makes, with the
        plan the executor builds for it. Bug caught: the refused proposal's failure routed into
        ``data.analyze_failure`` → ``correction_decision`` → a repair, and the run completed with a
        developer's patch and no change request."""
        mock_registry.get_run.return_value = dataclasses.replace(run, workload_type="proposal")
        refused = (
            "FAILED",
            {"role": "strat"},
            "the proposal was refused after its revision budget (§9.1): [out_of_scope]",
        )
        # The live run: no outcome class, so the D5 table retries once, then fails it.
        _script_replies(mock_queue.reply_router, [refused, refused])

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        dispatched = [
            _published_envelope(c)["task_type"] for c in mock_queue.publish.call_args_list
        ]
        assert dispatched == ["strategy.propose_increment", "strategy.propose_increment"]
        terminal = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert RunStatus.FAILED in terminal
        assert RunStatus.COMPLETED not in terminal


class TestAModelLimitationRewindIsPatched:
    """#1757 (the 2.1 plan, §5 ruling 4): for an unattended run, run death is not what rewind
    means. Entered at ``execute_run``: the analyzer says ``model_limitation``, the lead chooses
    ``rewind``, and the round takes ``patch``, with the override on the run's summary."""

    async def test_the_round_patches_and_the_summary_records_why(
        self, executor, mock_queue, mock_registry, mock_event_bus
    ):
        from squadops.cycles.run_loop_summary import PathOverride

        decision = {
            "summary": "rewind",
            "role": "lead",
            "correction_path": "rewind",
            "decision_rationale": "the model cannot do this in one call",
            "affected_task_types": [],
            "classification": "model_limitation",
            "analysis_summary": "completion truncated at the token cap",
        }
        script = [
            ("FAILED", {"outcome_class": TaskOutcome.SEMANTIC_FAILURE, "role": "strat"}, "bad"),
            (
                "SUCCEEDED",
                {
                    "classification": "model_limitation",
                    "analysis_summary": "completion truncated at the token cap",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", decision, None),
        ] + [("SUCCEEDED", {"summary": "ok", "role": "dev"}, None)] * 8
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        [decided] = [
            c.kwargs["payload"]
            for c in mock_event_bus.emit.call_args_list
            if c.args[0] == EventType.CORRECTION_DECIDED
        ]
        [summary_call] = mock_registry.record_run_loop_summary.await_args_list
        [override] = summary_call.args[1].path_overrides
        assert decided["correction_path"] == "patch"
        assert decided["policy_override"]["reason"] == (
            "model_limitation_rewind_with_unspent_repair"
        )
        assert override == PathOverride(
            task_id=override.task_id,
            round_index=override.round_index,
            proposed="rewind",
            path="patch",
            reason="model_limitation_rewind_with_unspent_repair",
        )


# ---------------------------------------------------------------------------
# max_correction_attempts
# ---------------------------------------------------------------------------


class TestMaxCorrectionAttempts:
    """max_correction_attempts enforced.

    SIP-0100 Task 0.4 baseline: this class is the characterization of the CURRENT correction
    counting — there is ONE shared ``correction_counter`` and every correction attempt consumes
    it (exhaustion raises at ``max_correction_attempts``). SIP-0100 Task 3.4 adds a *separate*
    bounded contract-compliance counter (plan D6); it MUST keep this behavior green for
    implementation-caused corrections while routing compliance violations to the new counter.
    """

    async def test_max_corrections_exhausted(self, executor, mock_queue, mock_registry, cycle):
        import dataclasses

        cycle_1 = dataclasses.replace(
            cycle,
            applied_defaults={
                "max_correction_attempts": 1,
                "correction_steps": ["analyze", "decide", "repair"],
            },
        )
        mock_registry.get_cycle.return_value = cycle_1

        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "continue",
            "role": "lead",
            "correction_path": "continue",
            "decision_rationale": "Try again",
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "transient",
        }
        semantic_outputs_2 = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "dev",
        }
        script = [
            # Task 1: semantic failure
            ("FAILED", semantic_outputs, "bad"),
            # Correction 1: analyze + decide -> continue
            (
                "SUCCEEDED",
                {
                    "classification": "execution",
                    "analysis_summary": "ok",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", correction_decision, None),
            # Task 2: also semantic failure
            ("FAILED", semantic_outputs_2, "bad again"),
            # max_correction_attempts=1 exhausted -> abort
        ]
        _script_replies(mock_queue.reply_router, script)
        scripted = mock_queue.reply_router.responder
        dispatched: list[str] = []

        def responder(env):
            dispatched.append(env["task_id"])
            return scripted(env)

        mock_queue.reply_router.responder = responder

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (fail) + 2 (correction) + 1 (task 2 fail) = 4
        assert mock_queue.publish.call_count == 4

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.FAILED in terminal_statuses
        # SIP-0108 §4.1: the row names the ending — an exhausted budget, decided on the failure
        # that found it spent. Its classification is unasked: that failure was never analysed.
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal == RunTerminalDecision(
            kind=TerminalKind.CORRECTION_TERMINATED,
            termination_reason=CorrectionTerminationReason.EXHAUSTED,
            task_id=dispatched[3],
        )


class TestEmptyEmissionRefund:
    """#1053, executor side: the refund, and the bound on it.

    The runner flags an emission containing nothing; this is where the attempt is
    handed back. Both halves matter — refunding lets a correct diagnosis have another
    go, and bounding it stops a producer that never emits from looping forever.
    """

    @staticmethod
    def _refund(counter: dict, *, empty: bool, max_corrections: int, attempt: int) -> dict:
        """Drive the EXECUTOR's rule, not a copy of it.

        The first version of this helper re-implemented the arithmetic, which would have
        kept passing while the real rule drifted. `refund_empty_emission_attempt` is
        module-level for exactly this reason.
        """
        from squadops.execution.dispatched_flow_executor import refund_empty_emission_attempt

        if empty:
            refund_empty_emission_attempt(counter, max_corrections, attempt)
        return counter

    def test_an_empty_emission_hands_the_attempt_back(self):
        """Arm B's shape: the pre-incremented attempt is returned, so the round is
        re-taken instead of billed. Without this, two empty files spent a budget of
        three against a diagnosis that never drifted."""
        counter = {"n": 1}
        self._refund(counter, empty=True, max_corrections=3, attempt=0)
        assert counter["n"] == 0
        assert counter["empty_refunds"] == 1

    def test_a_real_emission_keeps_its_attempt(self):
        """The control. Refunding a genuine repair would make the budget bound nothing
        and a non-converging loop would run until the time budget killed it."""
        counter = {"n": 1}
        self._refund(counter, empty=False, max_corrections=3, attempt=0)
        assert counter["n"] == 1
        assert "empty_refunds" not in counter

    def test_the_refund_allowance_is_finite(self):
        """A producer that emits nothing EVERY time must still terminate. Once the
        allowance is spent the empty round is counted, so exhaustion is reachable."""
        counter = {"n": 0}
        for i in range(5):
            counter["n"] += 1
            self._refund(counter, empty=True, max_corrections=2, attempt=counter["n"] - 1)
        assert counter["empty_refunds"] == 2
        # Three of five rounds were billed, so the budget still advances.
        assert counter["n"] == 3

    def test_refunds_are_counted_separately_from_the_correction_budget(self):
        """The allowance cannot come out of the pool it is failing to consume — that is
        unbounded by construction. `empty_refunds` is its own key."""
        counter = {"n": 1}
        self._refund(counter, empty=True, max_corrections=3, attempt=0)
        assert counter["empty_refunds"] == 1
        assert counter["n"] == 0


# ---------------------------------------------------------------------------
# Plan delta stored as artifact
# ---------------------------------------------------------------------------


class TestPlanDelta:
    """Plan delta stored as artifact after correction."""

    async def test_plan_delta_stored(
        self, executor, mock_queue, mock_registry, mock_vault, mock_event_bus
    ):
        """Correction protocol stores a plan_delta artifact whose
        classification/analysis_summary come from data.analyze_failure
        and decision_rationale comes from governance.correction_decision.

        Regression for issue #95: the lead's correction_decision handler does
        not echo back classification/analysis_summary, so previously the
        executor's reused `correction_outputs` variable lost those fields by
        the time the PlanDelta was constructed. Each handler's outputs must be
        sourced from the right step.
        """
        import json

        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        # Mirrors GovernanceCorrectionDecisionHandler outputs in prod:
        # NO classification or analysis_summary keys.
        correction_decision = {
            "summary": "abort",
            "role": "lead",
            "correction_path": "abort",
            "decision_rationale": "Cannot fix",
            "affected_task_types": [],
        }
        analyze_failure = {
            "classification": "work_product",
            "analysis_summary": "Bob produced output without qa_handoff.md",
            "contributing_factors": ["missing required deployment file"],
            "role": "data",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            ("SUCCEEDED", analyze_failure, None),
            ("SUCCEEDED", correction_decision, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        store_calls = mock_vault.store.call_args_list
        delta_stores = [c for c in store_calls if c.args[0].artifact_type == "plan_delta"]
        assert len(delta_stores) == 1

        delta_ref, delta_content = delta_stores[0].args
        assert "plan_delta" in delta_ref.filename

        delta = json.loads(delta_content.decode())
        assert delta["failure_classification"] == "work_product"
        assert delta["analysis_summary"] == "Bob produced output without qa_handoff.md"
        assert delta["decision_rationale"] == "Cannot fix"
        assert delta["correction_path"] == "abort"
        # SIP-0092 M2 → M3 gate diagnostic — must default to "none" when
        # the correction-decision handler doesn't surface a candidate.
        assert delta["structural_plan_change_candidate"] == "none"
        assert delta["structural_plan_change_rationale"] == ""

    async def test_plan_delta_carries_structural_change_candidate(
        self, executor, mock_queue, mock_registry, mock_vault, mock_event_bus
    ):
        """SIP-0092 M2 → M3 gate diagnostic: when the correction-decision
        handler emits `structural_plan_change_candidate`, the field
        must travel into the persisted plan_delta artifact so gate-evidence
        aggregation can count cycles where the lead would have wanted a
        plan change if M3 were available."""
        import json

        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "Localized fix",
            "affected_task_types": ["development.develop"],
            "structural_plan_change_candidate": "add_task",
            "structural_plan_change_rationale": "Need a separate join/leave test task",
        }
        analyze_failure = {
            "classification": "work_product",
            "analysis_summary": "Coverage gap on join/leave endpoints",
            "role": "data",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            ("SUCCEEDED", analyze_failure, None),
            ("SUCCEEDED", correction_decision, None),
            # repair task (development.correction_repair)
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            # remaining tasks
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        delta_stores = [
            c for c in mock_vault.store.call_args_list if c.args[0].artifact_type == "plan_delta"
        ]
        assert len(delta_stores) == 1
        delta = json.loads(delta_stores[0].args[1].decode())
        assert delta["structural_plan_change_candidate"] == "add_task"
        assert "join/leave" in delta["structural_plan_change_rationale"]


# ---------------------------------------------------------------------------
# Correction tasks checkpoint on success
# ---------------------------------------------------------------------------


class TestCorrectionCheckpoints:
    """Correction tasks checkpoint on success."""

    async def test_successful_correction_tasks_checkpointed(
        self, executor, mock_queue, mock_registry, mock_event_bus
    ):
        """Successful correction tasks trigger checkpoint saves."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "abort",
            "role": "lead",
            "correction_path": "abort",
            "decision_rationale": "Done",
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "N/A",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            # analyze_failure succeeds -> checkpoint
            (
                "SUCCEEDED",
                {
                    "classification": "execution",
                    "analysis_summary": "ok",
                    "role": "data",
                },
                None,
            ),
            # correction_decision succeeds -> checkpoint
            ("SUCCEEDED", correction_decision, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 2 successful correction tasks -> 2 checkpoint saves
        assert mock_registry.save_checkpoint.call_count == 2

    async def test_failed_correction_task_not_checkpointed(
        self, executor, mock_queue, mock_registry, mock_event_bus
    ):
        """Failed correction tasks do NOT trigger checkpoint saves."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            # analyze_failure fails
            ("FAILED", None, "corr fail"),
            # correction_decision fails
            ("FAILED", None, "corr fail"),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 0 successful tasks -> 0 checkpoints
        assert mock_registry.save_checkpoint.call_count == 0


# ---------------------------------------------------------------------------
# Correction events
# ---------------------------------------------------------------------------


class TestCorrectionEvents:
    """CORRECTION_INITIATED/DECIDED/COMPLETED events emitted."""

    async def test_correction_events_emitted_in_order(
        self, executor, mock_queue, mock_registry, mock_event_bus
    ):
        """All 3 correction events emitted in INITIATED < DECIDED < COMPLETED order."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "abort",
            "role": "lead",
            "correction_path": "abort",
            "decision_rationale": "Done",
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "N/A",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            (
                "SUCCEEDED",
                {
                    "classification": "execution",
                    "analysis_summary": "ok",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", correction_decision, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        emit_calls = mock_event_bus.emit.call_args_list
        event_types = [c.args[0] for c in emit_calls]

        assert EventType.CORRECTION_INITIATED in event_types
        assert EventType.CORRECTION_DECIDED in event_types
        assert EventType.CORRECTION_COMPLETED in event_types

        # Verify order: INITIATED before DECIDED before COMPLETED
        init_idx = event_types.index(EventType.CORRECTION_INITIATED)
        decided_idx = event_types.index(EventType.CORRECTION_DECIDED)
        completed_idx = event_types.index(EventType.CORRECTION_COMPLETED)
        assert init_idx < decided_idx < completed_idx

    async def test_correction_decided_carries_path(
        self, executor, mock_queue, mock_registry, mock_event_bus
    ):
        """CORRECTION_DECIDED event payload contains correction_path."""
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        correction_decision = {
            "summary": "continue",
            "role": "lead",
            "correction_path": "continue",
            "decision_rationale": "OK",
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "Fine",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            (
                "SUCCEEDED",
                {
                    "classification": "execution",
                    "analysis_summary": "ok",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", correction_decision, None),
            # Remaining 4 tasks succeed
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Find CORRECTION_DECIDED emit
        decided_calls = [
            c
            for c in mock_event_bus.emit.call_args_list
            if c.args[0] == EventType.CORRECTION_DECIDED
        ]
        assert len(decided_calls) == 1
        payload = decided_calls[0].kwargs.get("payload", {})
        assert payload["correction_path"] == "continue"


# ---------------------------------------------------------------------------
# Issue #110: correction & repair tasks must propagate squad-profile model
# ---------------------------------------------------------------------------


def _published_envelope(call) -> dict:
    """Decode a mock_queue.publish call into the inner TaskEnvelope dict."""
    return json.loads(call.args[1])["payload"]


class TestCorrectionModelResolution:
    """Issue #110: correction-loop envelopes carry profile-resolved model.

    Without this, ``inputs["agent_model"]`` is absent and the agent falls
    back to the container's instance default — silently bypassing the cycle's
    squad profile. Observed in cyc_d1c1a259c983 where data.analyze_failure
    ran on qwen2.5:3b-instruct under a profile that pinned all roles to
    qwen3.6:27b.
    """

    @pytest.fixture
    def model_diverse_profile(self):
        """Profile where each role has a distinctive model string."""
        from squadops.cycles.models import SquadProfile

        return SquadProfile(
            profile_id="diverse",
            name="Diverse",
            description="distinct per-role models",
            version=1,
            agents=(
                AgentProfileEntry(
                    agent_id="strat-a",
                    role="strat",
                    model="model-strat",
                    enabled=True,
                    serves_roles=("strat",),
                ),
                AgentProfileEntry(
                    agent_id="dev-a",
                    role="dev",
                    model="model-dev",
                    enabled=True,
                    config_overrides={"temperature": 0.42},
                    serves_roles=("dev",),
                ),
                AgentProfileEntry(
                    agent_id="qa-a", role="qa", model="model-qa", enabled=True, serves_roles=("qa",)
                ),
                AgentProfileEntry(
                    agent_id="data-a",
                    role="data",
                    model="model-data",
                    enabled=True,
                    serves_roles=("data",),
                ),
                AgentProfileEntry(
                    agent_id="lead-a",
                    role="lead",
                    model="model-lead",
                    enabled=True,
                    serves_roles=("lead",),
                ),
            ),
            created_at=NOW,
        )

    async def test_correction_envelopes_carry_profile_model(
        self,
        executor,
        mock_queue,
        mock_squad_profile,
        model_diverse_profile,
    ):
        """data.analyze_failure + governance.correction_decision get role-specific model."""
        mock_squad_profile.resolve_snapshot.return_value = (
            model_diverse_profile,
            "sha256:diverse",
        )
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        decision = {
            "summary": "abort",
            "role": "lead",
            "correction_path": "abort",
            "decision_rationale": "halt",
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "halt",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            (
                "SUCCEEDED",
                {"classification": "execution", "analysis_summary": "x", "role": "data"},
                None,
            ),
            ("SUCCEEDED", decision, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        publishes = [_published_envelope(c) for c in mock_queue.publish.call_args_list]
        analyze = next(p for p in publishes if p["task_type"] == "data.analyze_failure")
        decide = next(p for p in publishes if p["task_type"] == "governance.correction_decision")

        assert analyze["agent_id"] == "data-a"
        assert analyze["inputs"]["agent_model"] == "model-data"
        assert decide["agent_id"] == "lead-a"
        assert decide["inputs"]["agent_model"] == "model-lead"

    async def test_correction_envelopes_carry_the_cycles_resolved_config(
        self,
        executor,
        mock_queue,
        mock_registry,
        mock_squad_profile,
        model_diverse_profile,
        cycle,
    ):
        """1.7.4 plan §3.1: a fault declared on the cycle reaches the analyzer's emission
        seam only if the analysis envelope carries the cycle's resolved config — every
        other cycle task's does, and the correction steps' did not (the injector reads the
        declaration from ``inputs["resolved_config"]`` and is silent without it).
        Entered at ``execute_run``, the call the live cycle makes."""
        from dataclasses import replace

        declared = replace(
            cycle, execution_overrides={"fault_injection": ["analyzer_false_source_claim"]}
        )
        mock_registry.get_cycle.return_value = declared
        mock_squad_profile.resolve_snapshot.return_value = (
            model_diverse_profile,
            "sha256:diverse",
        )
        semantic_outputs = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "strat",
        }
        decision = {
            "summary": "abort",
            "role": "lead",
            "correction_path": "abort",
            "decision_rationale": "halt",
            "affected_task_types": [],
            "classification": "execution",
            "analysis_summary": "halt",
        }
        script = [
            ("FAILED", semantic_outputs, "bad"),
            (
                "SUCCEEDED",
                {"classification": "execution", "analysis_summary": "x", "role": "data"},
                None,
            ),
            ("SUCCEEDED", decision, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        publishes = [_published_envelope(c) for c in mock_queue.publish.call_args_list]
        analyze = next(p for p in publishes if p["task_type"] == "data.analyze_failure")
        decide = next(p for p in publishes if p["task_type"] == "governance.correction_decision")
        assert analyze["inputs"]["resolved_config"] == declared.resolved_config()
        assert analyze["inputs"]["resolved_config"]["fault_injection"] == [
            "analyzer_false_source_claim"
        ]
        assert decide["inputs"]["resolved_config"] == declared.resolved_config()
        # The model and overrides still arrive on their own keys (#110) — the config is
        # additive, not a second source for them.
        assert analyze["inputs"]["agent_model"] == "model-data"

    async def test_repair_envelopes_carry_profile_model_and_overrides(
        self,
        executor,
        mock_queue,
        mock_squad_profile,
        model_diverse_profile,
    ):
        """Patch-path repair tasks get the repaired role's model + config_overrides."""
        mock_squad_profile.resolve_snapshot.return_value = (
            model_diverse_profile,
            "sha256:diverse",
        )
        # Trigger correction on a development.develop task so the patch path
        # routes repair to the dev role (which has config_overrides set).
        dev_failure = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "dev",
        }
        decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "localized fix",
            "affected_task_types": ["development.develop"],
            "classification": "work_product",
            "analysis_summary": "code issue",
        }
        script = [
            # Task 0 (strat) succeeds, task 1 (dev) fails.
            ("SUCCEEDED", {"summary": "framed", "role": "strat"}, None),
            ("FAILED", dev_failure, "bad code"),
            (
                "SUCCEEDED",
                {"classification": "work_product", "analysis_summary": "x", "role": "data"},
                None,
            ),
            ("SUCCEEDED", decision, None),
            # Repair task + remaining task plan succeed.
            ("SUCCEEDED", {"summary": "repaired", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        publishes = [_published_envelope(c) for c in mock_queue.publish.call_args_list]
        repair = next(
            p for p in publishes if p["task_id"].startswith("repair-") and p["agent_id"] == "dev-a"
        )

        assert repair["inputs"]["agent_model"] == "model-dev"
        assert repair["inputs"]["agent_config_overrides"] == {"temperature": 0.42}

    async def test_repair_envelopes_carry_failed_task_contract(
        self,
        executor,
        mock_queue,
        mock_squad_profile,
        model_diverse_profile,
    ):
        """Patch-path repair envelopes plumb the failed task's contract.

        Cycle 7 (run_8b0805798d71) showed corrections firing but the repair
        agents producing a generic ``repair_output.md`` instead of the
        ``qa_handoff.md`` the original task was specced to produce. Root
        cause: the repair envelope only carried PRD + failure_evidence,
        not ``expected_artifacts`` or ``acceptance_criteria``. With those
        plumbed through, downstream prompt-building can ground the LLM in
        what to actually emit.
        """
        from squadops.tasks.models import TaskEnvelope

        mock_squad_profile.resolve_snapshot.return_value = (
            model_diverse_profile,
            "sha256:diverse",
        )

        # Wrap generate_task_plan so the failed task carries a real plan
        # contract. (The static plan generator only sets these when an
        # ImplementationPlan is supplied — the path under test here.)
        # #1507 step 2: the plan is generated in run provisioning now; patched where it is looked up.
        import squadops.execution.run_provisioning as exec_mod
        from squadops.cycles.task_plan import generate_task_plan as real_gen

        def _gen_with_contract(*args, **kwargs):
            envelopes = real_gen(*args, **kwargs)
            tagged = []
            for env in envelopes:
                # The default cycle plan uses development.design as the
                # dev step (not development.develop, which is plan-driven).
                if env.task_type == "development.design":
                    new_inputs = {
                        **env.inputs,
                        "subtask_focus": "QA handoff packaging",
                        "subtask_description": "Assemble qa_handoff.md",
                        "expected_artifacts": ["qa_handoff.md", "backend/requirements.txt"],
                        "acceptance_criteria": [
                            "qa_handoff.md must contain '## How to Test'",
                            "qa_handoff.md must contain '## Expected Behavior'",
                        ],
                    }
                    tagged.append(
                        TaskEnvelope(
                            task_id=env.task_id,
                            agent_id=env.agent_id,
                            cycle_id=env.cycle_id,
                            pulse_id=env.pulse_id,
                            project_id=env.project_id,
                            task_type=env.task_type,
                            correlation_id=env.correlation_id,
                            causation_id=env.causation_id,
                            trace_id=env.trace_id,
                            span_id=env.span_id,
                            inputs=new_inputs,
                            metadata=env.metadata,
                        )
                    )
                else:
                    tagged.append(env)
            return tagged

        dev_failure = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "role": "dev",
        }
        decision = {
            "summary": "patch",
            "role": "lead",
            "correction_path": "patch",
            "decision_rationale": "localized fix",
            "affected_task_types": ["development.design"],
            "classification": "work_product",
            "analysis_summary": "Missing required headings",
        }
        script = [
            ("SUCCEEDED", {"summary": "framed", "role": "strat"}, None),
            ("FAILED", dev_failure, "missing headings"),
            (
                "SUCCEEDED",
                {
                    "classification": "work_product",
                    "analysis_summary": "Missing '## How to Test'",
                    "role": "data",
                },
                None,
            ),
            ("SUCCEEDED", decision, None),
            ("SUCCEEDED", {"summary": "repaired", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "dev"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "qa"}, None),
            ("SUCCEEDED", {"summary": "ok", "role": "data"}, None),
        ]
        _script_replies(mock_queue.reply_router, script)

        with (
            patch.object(exec_mod, "generate_task_plan", _gen_with_contract),
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        publishes = [_published_envelope(c) for c in mock_queue.publish.call_args_list]
        repair = next(p for p in publishes if p["task_id"].startswith("repair-"))

        inputs = repair["inputs"]
        assert inputs["failed_task_type"] == "development.design"
        assert inputs["expected_artifacts"] == [
            "qa_handoff.md",
            "backend/requirements.txt",
        ]
        assert any("How to Test" in c for c in inputs["acceptance_criteria"])
        assert inputs["subtask_focus"] == "QA handoff packaging"
        assert inputs["failure_analysis"]["analysis_summary"] == "Missing '## How to Test'"
        assert inputs["correction_decision"]["correction_path"] == "patch"


# ---------------------------------------------------------------------------
# Standalone construction (SIP-0097 §9): the collaborator is instantiable and
# testable without a DispatchedFlowExecutor instance
# ---------------------------------------------------------------------------


class TestCorrectionRunnerStandalone:
    """Drive run_correction_protocol on a directly-constructed CorrectionRunner
    with scripted callables — no executor anywhere."""

    def _make_runner(self, responder, vault=None, registry=None, bus=None):
        """Build a CorrectionRunner whose dispatch callable answers via
        ``responder(envelope) -> TaskResult`` and whose store_artifact
        callable records what would be persisted."""
        CorrectionRunner = _runner_class()
        from squadops.cycles.models import ArtifactRef

        registry = registry or AsyncMock()
        vault = vault or AsyncMock()
        vault.store.side_effect = lambda ref, _content: ref
        bus = bus or MagicMock()

        class _PassthroughDispatcher:
            """Minimal TaskDispatcher stand-in: routes dispatch_task through
            the test's responder, never creates Prefect task_runs (SIP-0097
            slice 5 — the runner takes the dispatcher itself, not callables)."""

            async def dispatch_task(self, envelope, run_id, **_kwargs):
                return responder(envelope)

            async def create_task_run_if_enabled(self, _flow_run_id, _envelope):
                return None

        async def store_artifact(art, cycle, run_id, envelope, producing_task_type=None):
            content = art.get("content", "").encode()
            ref = ArtifactRef(
                artifact_id=f"art_{envelope.task_id}",
                project_id=cycle.project_id,
                artifact_type=art.get("type", "document"),
                filename=art["name"],
                content_hash="h",
                size_bytes=len(content),
                media_type=art.get("media_type", "text/markdown"),
                created_at=NOW,
                cycle_id=cycle.cycle_id,
                run_id=run_id,
            )
            return await vault.store(ref, content)

        runner = CorrectionRunner(
            cycle_registry=registry,
            artifact_vault=vault,
            event_bus=bus,
            task_dispatcher=_PassthroughDispatcher(),
            store_artifact=store_artifact,
            failure_recall=NoOpFailurePatternRecall(),
        )
        return runner, registry, vault, bus

    def _failed_envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_failed",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="development.implement",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "dev"},
        )

    async def test_failed_step_stores_report_evidence_only(self, cycle):
        """#1017 flow half, executor-free: a FAILED protocol step's report-typed
        evidence reaches the vault; its workspace files and checkpoint do not.

        The bug this catches: the FAILED branch previously stored nothing, so a
        red retest's test_report.md — the runner stdout naming which tests
        rejected the repair — was built by the handler and dropped, leaving the
        #1012 signature unadjudicable from banked state (V38 slot 6 required a
        full offline replay to recover what this artifact says)."""
        from squadops.tasks.models import TaskEnvelope, TaskResult

        def responder(envelope):
            return TaskResult(
                task_id=envelope.task_id,
                status="FAILED",
                outputs={
                    "artifacts": [
                        {"name": "__tests__/api.test.ts", "content": "t", "type": "test"},
                        {"name": "app/api/runs/route.ts", "content": "r", "type": "test"},
                        {
                            "name": "test_report.md",
                            "content": "FAIL join expects 201",
                            "media_type": "text/markdown",
                            "type": "test_report",
                        },
                    ]
                },
                error="Repaired suite still fails (exit 1)",
            )

        runner, registry, vault, _bus = self._make_runner(responder)

        retest_envelope = TaskEnvelope(
            task_id="retest-run_001-00-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id="task_failed",
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "qa", "retest": True},
        )

        all_refs: list[str] = []
        stored: list = []
        result = await runner._dispatch_protocol_step(
            retest_envelope,
            "run_001",
            cycle,
            None,
            prior_outputs={},
            all_artifact_refs=all_refs,
            stored_artifacts=stored,
            completed_task_ids=[],
            plan_delta_refs=[],
        )

        assert result.status == "FAILED"
        # Exactly the report is persisted — never the step's workspace files.
        assert vault.store.call_count == 1
        assert vault.store.call_args_list[0].args[0].filename == "test_report.md"
        assert all_refs == [vault.store.call_args_list[0].args[0].artifact_id]
        # A failed step still never checkpoints.
        assert registry.save_checkpoint.call_count == 0

    async def test_analysis_fields_survive_to_plan_delta(self, cycle):
        """Issue #95 regression, executor-free: the analyzer's classification
        and analysis_summary must reach the PlanDelta even though the
        subsequent governance.correction_decision step doesn't carry them."""

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "classification": "work_product",
                        "analysis_summary": "missing acceptance section",
                    },
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "continue",
                        "decision_rationale": "retry remaining",
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, vault, _bus = self._make_runner(responder)
        plan_delta_refs: list[str] = []

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=plan_delta_refs,
            correction_budget=3,
        )

        assert protocol_result.correction_path == "continue"
        assert len(plan_delta_refs) == 1
        delta_calls = [
            c for c in vault.store.call_args_list if c.args[0].artifact_type == "plan_delta"
        ]
        assert len(delta_calls) == 1
        delta = json.loads(delta_calls[0].args[1])
        assert delta["failure_classification"] == "work_product"
        assert delta["analysis_summary"] == "missing acceptance section"
        assert delta["correction_path"] == "continue"

    async def test_a_profile_declaring_only_repair_dispatches_no_agent_steps(self, cycle):
        """SIP-0108 §10i item 3, entered at ``run_correction_protocol`` — the call the
        executor makes. The Solo arm declares ``[repair]``: no analyzer, no lead.

        Bug this catches: the steps living as a module constant, so every cycle analyzes and
        decides whether or not its profile asked for it, and a one-agent arm cannot be
        expressed without a branch on the profile's name — which SIP-0108 §10i forbids.
        """
        import dataclasses

        dispatched: list[str] = []

        def responder(envelope):
            dispatched.append(envelope.task_type)
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        solo_cycle = dataclasses.replace(cycle, applied_defaults={"correction_steps": ["repair"]})
        runner, _registry, _vault, _bus = self._make_runner(responder)

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=solo_cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert "data.analyze_failure" not in dispatched
        assert "governance.correction_decision" not in dispatched
        # With no decision to read, the path is the deterministic rule, not the
        # missing-decision `abort` that a DECLARED-but-silent decision would produce.
        assert protocol_result.correction_path == "patch"

    async def test_the_squads_profile_still_analyzes_and_decides(self, cycle):
        """The control: the same entry, the same harness, the declaration the squad carries.

        Bug this catches: reading the declaration in a way that drops a step every profile
        asks for — the failure the test above cannot see, because it asserts absence.
        """
        dispatched: list[str] = []

        def responder(envelope):
            dispatched.append(envelope.task_type)
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "repair the failed task",
                        "affected_task_types": ["development.implement"],
                    },
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={"analysis_summary": "the suite asserts a field the app derives"},
            )

        runner, _registry, _vault, _bus = self._make_runner(responder)

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert dispatched[:2] == ["data.analyze_failure", "governance.correction_decision"]

    async def test_missing_decision_defaults_to_abort(self, cycle):
        """Edge case: a decision step that returns no correction_path must
        yield "abort" (never a silent continue) — and still emit the full
        CORRECTION_INITIATED → DECIDED → COMPLETED lifecycle."""

        def responder(envelope):
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, bus = self._make_runner(responder)

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert protocol_result.correction_path == "abort"
        emitted = [c.args[0] for c in bus.emit.call_args_list]
        assert EventType.CORRECTION_INITIATED in emitted
        assert EventType.CORRECTION_DECIDED in emitted
        assert EventType.CORRECTION_COMPLETED in emitted

    async def test_failed_step_emits_task_failed_and_skips_checkpoint(self, cycle):
        """Error path: a correction step that FAILs must emit TASK_FAILED and
        must NOT be checkpointed as completed (only succeeded steps are)."""

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id, status="FAILED", error="analyzer crashed"
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"correction_path": "continue"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, registry, _vault, bus = self._make_runner(responder)
        completed: list[str] = []

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=completed,
            plan_delta_refs=[],
            correction_budget=3,
        )

        failed_events = [
            c for c in bus.emit.call_args_list if c.args and c.args[0] == EventType.TASK_FAILED
        ]
        assert len(failed_events) == 1
        assert failed_events[0].kwargs["payload"]["error"] == "analyzer crashed"
        # The failed analyzer step is not in completed_task_ids; the
        # succeeding decision step is.
        assert not any("data.analyze_failure" in t for t in completed)
        assert any("governance.correction_decision" in t for t in completed)
        # One checkpoint saved (decision step only).
        assert registry.save_checkpoint.await_count == 1

    async def test_patch_path_returns_repair_artifacts(self, cycle):
        """#389 regression: the executor verifies patches against the repair
        steps' emitted files — if the protocol doesn't surface them, patch
        verification silently never engages and every repair is re-rolled."""
        import dataclasses as _dc

        repaired = {"name": "qa_handoff.md", "content": "## How to Test\n", "type": "document"}

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "repairable",
                        "affected_task_types": ["builder.assemble"],
                    },
                )
            if envelope.task_type == "builder.assemble_repair":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"artifacts": [repaired], "summary": "repaired"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        failed_envelope = _dc.replace(
            self._failed_envelope(), task_type="builder.assemble", metadata={"role": "builder"}
        )

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed_envelope,
            result=TaskResult(task_id="task_failed", status="FAILED", error="missing sections"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert protocol_result.correction_path == "patch"
        # #1350: the artifact names the step that emitted it — the verifier and the re-store
        # judge it by THAT step's grants, never the failed task's (a dev repair of a qa
        # failure was refused as a QA write to a dev slot, `cyc_375bdea6e140`).
        assert protocol_result.repair_artifacts == [
            {
                **repaired,
                "producer_task_id": "repair-run_001-00-s00-builder.assemble_repair",
                "producer_task_type": "builder.assemble_repair",
                # #2206: and the role it ran as, so the re-store can name who wrote it.
                "producer_role": "builder",
            }
        ]

    async def test_repair_envelope_threads_resolved_config_from_failed_task(self, cycle):
        """pf-30 regression: the repair handler's scaffold fill-only appendix
        gates on ``inputs["resolved_config"]["build_profile"]``
        (``is_scaffoldable_stack``). The repair envelope previously omitted
        ``resolved_config``, so the gate saw an empty profile and silently
        no-opped — repairs freely rewrote scaffold-owned interface (pf-30
        attempts 1-3 re-emitted routes.py with relative decorator paths
        against a correct diagnosis, never converging). The retest path
        already threaded the field; this pins the repair path too."""
        import dataclasses as _dc

        captured: list = []

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                captured.append(envelope)
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"artifacts": [], "summary": "repaired"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        resolved_config = {"build_profile": "fullstack_fastapi_react"}
        failed = _dc.replace(
            self._failed_envelope(),
            task_type="development.develop",
            inputs={
                "resolved_config": resolved_config,
                "expected_artifacts": ["backend/routes.py"],
            },
        )

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="typed check failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert len(captured) == 1
        assert captured[0].inputs["resolved_config"] == resolved_config

    async def test_repair_envelope_resolved_config_defaults_empty(self, cycle):
        """A failed envelope with no resolved_config threads {} — the
        fill-only gate no-ops cleanly instead of the handler KeyErroring."""
        import dataclasses as _dc

        captured: list = []

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                captured.append(envelope)
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"artifacts": [], "summary": "repaired"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        failed = _dc.replace(self._failed_envelope(), task_type="development.develop")

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert len(captured) == 1
        assert captured[0].inputs["resolved_config"] == {}

    async def test_repair_envelope_carries_the_anchor_surface_from_the_manifest(self, cycle):
        """#667 / fay-14 (cyc_42eed09efbec): neo's FIRST fill of RunDetailView
        honored the manifest anchor convention (art_5ece1244ce22); four repair
        rounds later the accepted view (art_b5890e085e63) carried none of it —
        every repair envelope lacked the anchor surface. The fay-14 shape is
        cross-chain: the FAILED task is qa.test (suite failed → SUBJECT locus →
        dev repair), whose envelope carries only the qa-keyed variant — so the
        surface must be re-derived from the manifest, not copied by key. Both
        keys ride the repair envelope; each handler reads its own."""
        import dataclasses as _dc
        from pathlib import Path

        from squadops.stacks.scaffold import (
            InterfaceManifest,
            testid_surface_instructions,
        )

        captured: list = []

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                captured.append(envelope)
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"artifacts": [], "summary": "repaired"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        manifest = InterfaceManifest.from_yaml(
            (
                Path(__file__).parents[3] / "examples" / "03_group_run" / "interface_manifest.yaml"
            ).read_text()
        )
        expected_lines = testid_surface_instructions(manifest)
        assert expected_lines, "fixture manifest must declare testids"

        runner, _registry, _vault, _bus = self._make_runner(responder)
        failed = _dc.replace(
            self._failed_envelope(),
            task_type="qa.test",
            inputs={"dom_testid_surface": expected_lines},
        )

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="suite failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            interface_manifest=manifest,
            correction_budget=3,
        )

        assert len(captured) == 1
        assert captured[0].inputs["testid_surface"] == expected_lines
        assert captured[0].inputs["dom_testid_surface"] == expected_lines
        assert any("run-detail" in line for line in captured[0].inputs["testid_surface"])

    async def test_repair_envelope_carries_the_loop_position(self, cycle):
        """#1015 part C: `correction_attempts` and `max_correction_attempts` both
        existed at this dispatch site and neither crossed into the repair envelope, so
        the prompt could not tell round 1 from round 3 or say the budget is finite.

        Bug caught: the same transport gap that #1040 closed for the dev surfaces —
        a value computed one line away from the envelope and never put on it. The
        handler-side render test passes without this, which is exactly how the fact
        goes missing while every step looks covered.
        """
        import dataclasses as _dc

        captured: list = []

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                captured.append(envelope)
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"artifacts": [], "summary": "repaired"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=_dc.replace(self._failed_envelope(), task_type="qa.test"),
            result=TaskResult(task_id="task_failed", status="FAILED", error="suite failed"),
            correction_attempts=1,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert len(captured) == 1
        # attempts=1 already spent, so the repair being dispatched is attempt 2.
        assert captured[0].inputs["correction_attempt"] == 2
        assert isinstance(captured[0].inputs["max_correction_attempts"], int)

    async def test_no_manifest_threads_no_anchor_keys(self, cycle):
        """Boundary: a manifest-less correction (author mode, non-scaffold
        stacks) must not grow anchor keys — the deriver returns [] and the
        presence-keyed threading stays silent."""
        import dataclasses as _dc

        captured: list = []

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                captured.append(envelope)
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"artifacts": [], "summary": "repaired"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        failed = _dc.replace(self._failed_envelope(), task_type="development.develop")

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert len(captured) == 1
        assert "testid_surface" not in captured[0].inputs
        assert "dom_testid_surface" not in captured[0].inputs

    async def test_a_repairs_write_outside_its_grant_is_dropped_and_the_next_attempt_told(
        self, cycle
    ):
        """#1549. Bug caught: an unauthorized write dropped with nothing on the carry — the next
        repair re-emits the same file, each drop counts against the compliance budget, and the
        run ends on ``compliance_budget_exceeded`` without the producer ever being told why.
        Entered at ``run_correction_protocol``: a dev repair of a dev failure writes the qa
        suite beside its fix (outside the dev grant, SIP-0107 step 3)."""
        from pathlib import Path

        from squadops.stacks.scaffold import InterfaceManifest

        manifest = InterfaceManifest.from_yaml(
            (
                Path(__file__).parents[3] / "examples" / "03_group_run" / "interface_manifest.yaml"
            ).read_text()
        )

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "artifacts": [
                            {
                                "name": "backend/tests/test_runs.py",
                                "content": "def test_x(): pass\n",
                            },
                            {"name": "backend/routes.py", "content": "def fill(): return 1\n"},
                        ],
                        "summary": "repaired",
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        carry: list[str] = []

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="route failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            interface_manifest=manifest,
            scaffold_enforcement_carry=carry,
            correction_budget=3,
        )

        assert [a["name"] for a in protocol_result.repair_artifacts] == ["backend/routes.py"]
        (instruction,) = carry
        assert instruction.startswith(
            "`backend/tests/test_runs.py` is outside the write grant of "
            "`development.correction_repair`"
        )
        assert "Do NOT re-emit this file" in instruction

    async def test_an_increments_repair_may_not_rewrite_an_accepted_slot(self, cycle):
        """SIP-0109 §7.3, #1705 c2, entered at ``run_correction_protocol``. Bug caught: an
        increment's repair rewriting an accepted view its approved change never touched — the
        plan gate checks the plan's tasks, not what a repair emits."""
        import dataclasses
        from pathlib import Path

        import yaml

        from squadops.campaigns.change_request import (
            ProposalContext,
            apply_manifest_delta,
            validate_proposal,
        )
        from squadops.stacks.scaffold import InterfaceManifest

        fixtures = Path(__file__).parents[2] / "fixtures" / "campaigns"
        baseline = (fixtures / "baseline-cyc_7a4b7a6fbf0e-interface_manifest.yaml").read_text()
        request = validate_proposal(
            yaml.safe_load((fixtures / "reference-capacity-change-request.yaml").read_text()),
            ProposalContext(
                "prop_cap",
                1,
                "sha-accepted",
                baseline,
                "fullstack_fastapi_react",
                ("backend/**", "frontend/**"),
                (),
            ),
        ).change_request
        manifest = InterfaceManifest.from_yaml(
            apply_manifest_delta(baseline, request.manifest_delta)
        )
        increment = dataclasses.replace(
            cycle,
            execution_overrides={
                "campaign_proposal": {"proposal_id": "prop_cap", "baseline_manifest": baseline}
            },
        )
        touched, accepted = (
            "frontend/src/views/RunDetailView.jsx",
            "frontend/src/views/RunListView.jsx",
        )

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "artifacts": [
                            {"name": path, "content": "export default () => null\n"}
                            for path in (touched, accepted)
                        ],
                        "summary": "repaired",
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        carry: list[str] = []

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=increment,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="view failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            interface_manifest=manifest,
            scaffold_enforcement_carry=carry,
            correction_budget=3,
        )

        assert [a["name"] for a in protocol_result.repair_artifacts] == [touched]
        (instruction,) = carry
        assert instruction.startswith(f"`{accepted}` is outside the write grant")

    async def test_repair_frozen_emission_dropped_and_signaled(self, cycle):
        """SIP-0100 3.4b (pf-27/pf-30 regression), #691: a repair emitting a
        scaffold-frozen path has that artifact DROPPED before any landing point —
        neither the registry store nor the repair_artifacts overlay ever carries it —
        the enforcement is evidenced, and the instruction lands on the carry for the
        next attempt. Un-enforced repair emissions were how pf-27's drift signal got
        polluted and pf-30's repairs fought the scaffold; storing the enforced copy
        under the producer's own task type was how shk-2's phantom drift was fed."""
        from pathlib import Path

        from squadops.events.types import EventType as _ET
        from squadops.stacks.scaffold import InterfaceManifest

        manifest = InterfaceManifest.from_yaml(
            (
                Path(__file__).parents[3] / "examples" / "03_group_run" / "interface_manifest.yaml"
            ).read_text()
        )

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "artifacts": [
                            {"name": "backend/main.py", "content": "TAMPERED = 1\n"},
                            {"name": "backend/routes.py", "content": "def fill(): return 1\n"},
                        ],
                        "summary": "repaired",
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, vault, bus = self._make_runner(responder)
        carry: list[str] = []

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="tests failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            interface_manifest=manifest,
            scaffold_enforcement_carry=carry,
            correction_budget=3,
        )

        # Overlay landing point: the frozen path is gone, the fill slot untouched.
        by_name = {a["name"]: a["content"] for a in protocol_result.repair_artifacts}
        assert "backend/main.py" not in by_name
        assert by_name["backend/routes.py"] == "def fill(): return 1\n"

        # Registry landing point: nothing was stored for the frozen path — not the
        # tamper, and not a scaffold-byte copy under the repair's task type either
        # (that copy is what fed shk-2's phantom drift, #691).
        stored = {
            call.args[0].filename: call.args[1]
            for call in vault.store.call_args_list
            if call.args[0].filename in ("backend/main.py", "backend/routes.py")
        }
        assert "backend/main.py" not in stored
        assert stored["backend/routes.py"] == b"def fill(): return 1\n"

        # Signal: exactly one instruction carried, naming the frozen path.
        assert len(carry) == 1
        assert "backend/main.py" in carry[0]
        assert "fill slots" in carry[0]

        # Evidence: the enforcement was surfaced as an event, not silent.
        enforce_events = [
            c
            for c in bus.emit.call_args_list
            if c.args and c.args[0] == _ET.ARTIFACT_OWNERSHIP_ENFORCED
        ]
        assert len(enforce_events) == 1

    async def test_carry_instructions_reach_next_attempt_failure_evidence(self, cycle):
        """3.4b restore+signal, second half: instructions already on the carry are
        injected into this attempt's failure_evidence (scaffold_enforcement key), so
        the analyze/decision/repair prompts are TOLD about prior frozen restores
        instead of rediscovering the fight."""
        captured: list = []

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                captured.append(envelope)
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "continue",
                        "decision_rationale": "keep going",
                        "affected_task_types": [],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        carry = ["`backend/main.py` is scaffold-frozen and canonical; do not re-emit it."]

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=1,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            scaffold_enforcement_carry=carry,
            correction_budget=3,
        )

        assert len(captured) == 1
        evidence = captured[0].inputs["failure_evidence"]
        assert evidence["scaffold_enforcement"] == carry

    async def test_frozen_file_never_becomes_interface_drift_evidence(self, cycle):
        """#691 wiring seam: the correction protocol must pass the bound record's frozen
        paths into drift detection. Without this the exclusion exists but is never
        reached — a silent no-op — and the analyzer is handed the scaffold's own
        ``GET /health`` probe as producer drift, which is what pinned shk-2's repair
        target to a file no producer may write."""
        from pathlib import Path

        from squadops.stacks.scaffold import InterfaceManifest

        manifest = InterfaceManifest.from_yaml(
            (
                Path(__file__).parents[3] / "examples" / "03_group_run" / "interface_manifest.yaml"
            ).read_text()
        )
        # The scaffold's frozen main.py: declares the readiness probe the manifest does
        # not (and cannot) describe, plus a business route so the file is route-bearing.
        frozen_main = (
            "from fastapi import APIRouter\n"
            "router = APIRouter()\n"
            '@router.get("/health")\n'
            "def health(): ...\n"
        )
        drifted_slot = (
            "from fastapi import APIRouter\n"
            "router = APIRouter()\n"
            '@router.post("/run")\n'
            "def create(): ...\n"
        )
        captured: list = []

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                captured.append(envelope)
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "continue",
                        "decision_rationale": "keep going",
                        "affected_task_types": [],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            interface_manifest=manifest,
            artifact_contents={
                "backend/main.py": frozen_main,
                "backend/routes.py": drifted_slot,
            },
            scaffold_enforcement_carry=[],
            correction_budget=3,
        )

        drift = captured[0].inputs["failure_evidence"].get("interface_drift", [])
        # The frozen file is silent; the writable slot's real drift still reported.
        assert [d["file"] for d in drift] == ["backend/routes.py"]
        assert "POST /run" in drift[0]["extra"]

    async def test_failure_evidence_carries_contract_expectations(self, cycle):
        """pf-31 Fix A: the failed task's typed criteria reach the analyzer as
        exact expectation lines — without this the analyzer/decision reason from
        prose while the contract's letter ({id} vs {run_id}) stays invisible."""
        import dataclasses as _dc

        captured: list = []

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                captured.append(envelope)
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "continue",
                        "decision_rationale": "x",
                        "affected_task_types": [],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        failed = _dc.replace(
            self._failed_envelope(),
            task_type="development.develop",
            inputs={
                "acceptance_criteria": [
                    "GET /runs/{run_id} returns run detail",
                    {
                        "check": "endpoint_defined",
                        "params": {
                            "file": "backend/routes.py",
                            "methods_paths": ["GET /runs/{id}"],
                        },
                        "id": "vc-routes-endpoints",
                    },
                ],
            },
        )

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="typed check failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert len(captured) == 1
        lines = captured[0].inputs["failure_evidence"]["contract_expectations"]
        assert len(lines) == 1
        assert "`GET /runs/{id}`" in lines[0]

    async def test_repair_truncated_python_emission_dropped_and_signaled(self, cycle):
        """pf-31 Fix D: a syntactically invalid .py repair emission is DROPPED
        before any landing point — the overlay and registry never see it (the
        prior stored version stays current) — and the next attempt is told via
        the carry. pf-31 repair-03's truncated test file re-imported the
        collection crash it was dispatched to fix."""
        import dataclasses as _dc

        truncated = "def test_join(client):\n    resp = client.post(\n"

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "artifacts": [
                            {"name": "backend/tests/test_runs.py", "content": truncated},
                            {"name": "backend/routes.py", "content": "ROUTES = []\n"},
                        ],
                        "summary": "repaired",
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, vault, bus = self._make_runner(responder)
        carry: list[str] = []
        failed = _dc.replace(self._failed_envelope(), task_type="development.develop")

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="tests failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            scaffold_enforcement_carry=carry,
            correction_budget=3,
        )

        # Overlay: only the valid file survives.
        names = [a["name"] for a in protocol_result.repair_artifacts]
        assert names == ["backend/routes.py"]
        # Registry: the truncated file was never stored.
        stored_names = [c.args[0].filename for c in vault.store.call_args_list]
        assert "backend/tests/test_runs.py" not in stored_names
        assert "backend/routes.py" in stored_names
        # Signal: carried instruction names the file and demands completeness.
        assert len(carry) == 1
        assert "backend/tests/test_runs.py" in carry[0] and "DISCARDED" in carry[0]
        # Evidence: surfaced as an event, not silent.
        from squadops.events.types import EventType as _ET

        rejected_events = [
            c
            for c in bus.emit.call_args_list
            if c.args and c.args[0] == _ET.ARTIFACT_EMISSION_REJECTED
        ]
        assert len(rejected_events) == 1

    async def test_non_patch_path_returns_no_repair_artifacts(self, cycle):
        """#389: a 'continue' decision dispatches no repair steps — surfacing
        stale/empty artifacts here would make the executor 'verify' nothing
        and could accept an unrepaired task."""

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"correction_path": "continue"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert protocol_result.correction_path == "continue"
        assert protocol_result.repair_artifacts == []


class TestReexecuteRepairedSuite:
    """#456: the repaired-suite retest — the correction loop's source of fresh
    behavioral evidence. Wrong routing, a polluted file set, or a missing
    workspace makes the retest execute something other than 'the repaired
    suite against the original workspace', which is worse than not retesting."""

    def _make_runner(self, responder):
        CorrectionRunner = _runner_class()

        class _PassthroughDispatcher:
            def __init__(self):
                self.dispatched = []

            async def dispatch_task(self, envelope, run_id, **_kwargs):
                self.dispatched.append(envelope)
                return responder(envelope)

            async def create_task_run_if_enabled(self, _flow_run_id, _envelope):
                return None

        dispatcher = _PassthroughDispatcher()
        runner = CorrectionRunner(
            cycle_registry=AsyncMock(),
            artifact_vault=AsyncMock(),
            event_bus=MagicMock(),
            task_dispatcher=dispatcher,
            store_artifact=AsyncMock(),
            failure_recall=NoOpFailurePatternRecall(),
        )
        return runner, dispatcher

    def _failed_qa_envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_001-m004-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "resolved_config": {"development_profile": "fullstack_fastapi_react"},
                "artifact_contents": {"backend/main.py": "app = None\n"},
                "subtask_focus": "Backend API Tests",
                "expected_artifacts": ["tests/test_api.py"],
                "acceptance_criteria": ["tests pass"],
            },
            metadata={"role": "qa"},
        )

    def _profile(self):
        return SquadProfile(
            profile_id="full",
            name="Full",
            description="d",
            version=1,
            agents=(
                AgentProfileEntry(
                    agent_id="eve", role="qa", model="qwen", enabled=True, serves_roles=("qa",)
                ),
            ),
            created_at=NOW,
        )

    def _cycle(self):
        return Cycle(
            cycle_id="cyc_001",
            project_id="hello_squad",
            created_at=NOW,
            created_by="system",
            prd_ref="prd_123",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
        )

    def _state_kwargs(self):
        return {
            "prior_outputs": {},
            "all_artifact_refs": [],
            "stored_artifacts": [],
            "completed_task_ids": [],
            "plan_delta_refs": [],
        }

    async def test_retest_envelope_reruns_failed_task_in_qa_environment(self):
        """Bug caught: retest routed to the wrong agent/task_type would produce
        evidence from a different environment than the original run's."""
        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        patched = [
            {"name": "tests/test_api.py", "content": "def test_x():\n    assert 1\n"},
            {"name": "test_report.md", "content": "old report", "type": "test_report"},
            {
                "name": "typed_check_evaluation.json",
                "content": "{}",
                "type": "typed_check_evaluation",
            },
        ]

        result = await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            self._failed_qa_envelope(),
            patched,
            1,
            profile=self._profile(),
            **self._state_kwargs(),
        )

        assert result is not None and result.status == "SUCCEEDED"
        (env,) = dispatcher.dispatched
        assert env.task_type == "qa.test"
        assert env.agent_id == "eve"
        assert env.task_id == "retest-run_001-01-s00-qa.test"
        assert env.causation_id == "task-run_001-m004-qa.test"
        assert env.metadata["retest"] is True

    async def test_retest_inputs_carry_suite_and_original_workspace(self):
        """Bug caught: report/evaluation artifacts leaking into the suite, or
        the workspace missing — the retest would run the wrong thing."""
        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        patched = [
            {"name": "tests/test_api.py", "content": "repaired", "type": "test"},
            {"name": "test_report.md", "content": "old report", "type": "test_report"},
            {
                "name": "typed_check_evaluation.json",
                "content": "{}",
                "type": "typed_check_evaluation",
            },
            # #1884: the qa author's proposal outlet is stored and never run.
            {
                "name": "proposed_behaviours.yaml",
                "content": "proposed_behaviours: []",
                "type": "qa_proposed_behaviours",
            },
            # SIP-0118 R5.19: a client spec is stored and never run with the suite, though its
            # name sits under the suite's directory.
            {
                "name": "tests/Kettle.client.spec.luau",
                "content": 'test("boils", function() end)',
                "type": "client_spec",
            },
        ]

        await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            self._failed_qa_envelope(),
            patched,
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )

        (env,) = dispatcher.dispatched
        names = [f["filename"] for f in env.inputs["retest_files"]]
        assert names == ["tests/test_api.py"]
        assert env.inputs["retest_files"][0]["content"] == "repaired"
        # Original workspace travels with the retest.
        assert env.inputs["artifact_contents"] == {"backend/main.py": "app = None\n"}
        assert env.inputs["resolved_config"]["development_profile"] == "fullstack_fastapi_react"

    async def test_no_usable_suite_returns_none_without_dispatch(self):
        """Bug caught: dispatching a retest with zero files — it would 'pass'
        vacuously (pytest collects nothing) and false-green the patch."""
        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        patched = [{"name": "test_report.md", "content": "r", "type": "test_report"}]

        result = await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            self._failed_qa_envelope(),
            patched,
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )

        assert result is None
        assert dispatcher.dispatched == []

    async def test_workspaceless_envelope_never_dispatches(self):
        """3.11 reproduction: a retest built without artifact_contents fails
        eve's input validation in 300ms and burns a fallback re-roll — the
        runner must refuse the doomed dispatch and return None instead."""
        import dataclasses

        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        bare = dataclasses.replace(
            self._failed_qa_envelope(),
            inputs={"resolved_config": {}, "acceptance_criteria": []},
        )

        result = await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            bare,
            [{"name": "tests/test_api.py", "content": "repaired", "type": "test"}],
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )

        assert result is None
        assert dispatcher.dispatched == []


class TestResolveRepairTarget:
    """#531/#532: a patch-path repair must include the DRIFTED SOURCE (from the
    deterministic interface-drift evidence) so a tests_pass failure caused by
    drifted models.py isn't 'repaired' by regenerating the tests. pf-21 refined
    this to a UNION: the failing check's own artifact can carry an independent bug
    (a broken pytest fixture) alongside drift, so it must be targeted too — else
    the loop re-patches already-fixed source forever and never converges."""

    def test_drift_unions_drifted_source_with_the_failing_artifacts(self):
        """Replay of pf-19 (cyc_3632da190fd2) + pf-21 (cyc_2aac58b9f03d):
        tests_pass failed with backend/models.py drifted (notes/pace vs
        route_notes/pace_target) and main.py adding GET /. The drifted source
        MUST be in the target (the #531/#532 win), AND — because the failing test
        file can have its own bug (pf-21's client fixture) — the failed task's
        artifacts are unioned in, drift first."""
        from squadops.execution.correction_repair import _resolve_repair_target

        failure_evidence = {
            "interface_drift": [
                {
                    "kind": "field_drift",
                    "file": "backend/models.py",
                    "extra": ["notes", "pace"],
                    "missing": ["route_notes", "pace_target"],
                    "instruction": "rename notes->route_notes, pace->pace_target",
                },
                {
                    "kind": "route_drift",
                    "file": "backend/main.py",
                    "extra": ["GET /"],
                    "missing": [],
                    "instruction": "remove the unauthorized GET / route",
                },
            ],
            "validation_result": {"summary": "tests_pass exit 1"},
        }
        failed_inputs = {
            "expected_artifacts": ["tests/test_runs.py", "tests/test_participants.py"],
            "subtask_focus": "Backend run CRUD and validation pytest suite",
            "subtask_description": "Write and run the backend pytest suite",
        }
        artifacts, focus, description = _resolve_repair_target(failure_evidence, failed_inputs)

        # Drift files first (the cause, #531/#532 win — always fixable, no masking),
        # then the failing task's own artifacts (pf-21: their own bug is fixable too).
        assert artifacts == [
            "backend/main.py",
            "backend/models.py",
            "tests/test_runs.py",
            "tests/test_participants.py",
        ]
        assert "backend/models.py" in artifacts  # drifted source is targeted
        assert "tests/test_runs.py" in artifacts  # failing artifact's own bug is fixable
        assert artifacts.index("backend/models.py") < artifacts.index("tests/test_runs.py")
        # No inline prompt content is authored here (#448): the "how" is the managed
        # drift instruction + failure summary, so focus/description stay unset.
        assert focus is None
        assert description is None

    def test_drift_dedups_when_failing_artifact_is_also_drifted(self):
        """If the failing check's artifact IS one of the drifted files, it appears
        once — no duplicate target entry."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {
            "interface_drift": [
                {"file": "backend/models.py", "instruction": "fix fields"},
            ],
        }
        failed_inputs = {"expected_artifacts": ["backend/models.py"]}
        artifacts, _, _ = _resolve_repair_target(evidence, failed_inputs)
        assert artifacts == ["backend/models.py"]

    def test_drift_qa_test_also_unions_package_scoped_source(self):
        """pf-27 (cyc_d01810b2922f): a tests_pass failure that CO-OCCURS with interface
        drift on a frozen file (backend/main.py) must STILL reach the fill-slot source
        under test (backend/routes.py). The drift branch unions the same package-scoped
        implementation surface as the no-drift RC2 branch — else the repair edits only
        the drifted file + the failing test and the real validation bug in routes.py is
        never fixed (the pf-27 non-convergence wall)."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {
            "interface_drift": [
                {"file": "backend/main.py", "instruction": "remove undeclared GET /health"},
            ],
        }
        failed_inputs = {
            "expected_artifacts": ["backend/tests/test_runs_crud.py"],
            "implementation_artifacts": [
                "backend/models.py",
                "backend/routes.py",
                "backend/main.py",
                "frontend/src/views/RunsListView.jsx",
            ],
        }
        artifacts, focus, description = _resolve_repair_target(evidence, failed_inputs)

        assert "backend/routes.py" in artifacts  # fill-slot validation fix now reachable
        assert "backend/tests/test_runs_crud.py" in artifacts  # failing artifact still targeted
        assert "backend/main.py" in artifacts  # drifted file still targeted
        assert artifacts.count("backend/main.py") == 1  # deduped across drift + scoped source
        assert "frontend/src/views/RunsListView.jsx" not in artifacts  # package-scoped
        # drift branch: the "how" is the interface-drift instruction + failure summary.
        assert focus is None and description is None

    def test_drift_without_implementation_surface_is_byte_identical(self):
        """Backward-compat: drift present but no implementation_artifacts key (author
        mode / non-build corrections) → the target is exactly drift ∪ failed artifacts,
        the pre-pf-27 union (empty scoped surface adds nothing)."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {"interface_drift": [{"file": "backend/models.py", "instruction": "fix"}]}
        failed_inputs = {"expected_artifacts": ["backend/tests/test_runs.py"]}
        artifacts, _, _ = _resolve_repair_target(evidence, failed_inputs)
        assert artifacts == ["backend/models.py", "backend/tests/test_runs.py"]

    def test_no_drift_falls_back_to_failed_task_artifacts(self):
        """Absent interface drift, the target is byte-identical to today —
        the failed task's own artifacts/focus/description."""
        from squadops.execution.correction_repair import _resolve_repair_target

        failed_inputs = {
            "expected_artifacts": ["qa_handoff.md"],
            "subtask_focus": "QA handoff",
            "subtask_description": "Assemble the handoff doc",
        }
        artifacts, focus, description = _resolve_repair_target(
            {"validation_result": {"summary": "missing sections"}}, failed_inputs
        )
        assert artifacts == ["qa_handoff.md"]
        assert focus == "QA handoff"
        assert description == "Assemble the handoff doc"

    def test_no_drift_qa_test_retargets_package_scoped_source(self):
        """RC2 (pf-24): a no-drift qa.test failure (a behavioral bug whose fix lives
        in the source under test, not the test file) unions the failing test artifact
        with the plan's implementation source that shares its top-level package —
        reaching backend/main.py (the /api-prefix fix) while excluding frontend."""
        from squadops.execution.correction_repair import _resolve_repair_target

        failed_inputs = {
            "expected_artifacts": ["backend/tests/test_runs.py"],
            "implementation_artifacts": [
                "backend/models.py",
                "backend/routes.py",
                "backend/main.py",
                "frontend/src/App.jsx",
            ],
            "subtask_focus": "Backend pytest suite",
            "subtask_description": "Run the backend suite",
        }
        # No interface drift → the RC2 branch.
        artifacts, focus, description = _resolve_repair_target(
            {"validation_result": {"summary": "tests_pass exit 1; /api/runs 404"}},
            failed_inputs,
        )

        assert artifacts == [
            "backend/tests/test_runs.py",
            "backend/models.py",
            "backend/routes.py",
            "backend/main.py",
        ]
        assert "backend/main.py" in artifacts  # the /api-prefix fix is now reachable
        assert "frontend/src/App.jsx" not in artifacts  # package-scoped: no cross-package regen
        assert focus == "Backend pytest suite"
        assert description == "Run the backend suite"

    def test_no_drift_without_surface_is_byte_identical(self):
        """Backward-compat: no implementation_artifacts key → target is exactly the
        failed task's own artifacts (the pre-RC2 #531 behavior)."""
        from squadops.execution.correction_repair import _resolve_repair_target

        failed_inputs = {
            "expected_artifacts": ["backend/tests/test_runs.py"],
            "subtask_focus": "suite",
            "subtask_description": "run suite",
        }
        artifacts, focus, description = _resolve_repair_target(
            {"validation_result": {"summary": "tests_pass exit 1"}}, failed_inputs
        )
        assert artifacts == ["backend/tests/test_runs.py"]
        assert focus == "suite"
        assert description == "run suite"

    def test_no_drift_frontend_failure_scopes_to_frontend_only(self):
        """Package-scoping is symmetric: a frontend test failure retargets frontend
        source and leaves backend untouched (blast-radius containment both ways)."""
        from squadops.execution.correction_repair import _resolve_repair_target

        failed_inputs = {
            "expected_artifacts": ["frontend/src/tests/flows.test.jsx"],
            "implementation_artifacts": [
                "backend/main.py",
                "frontend/src/App.jsx",
                "frontend/src/api.js",
            ],
        }
        artifacts, _, _ = _resolve_repair_target({}, failed_inputs)
        assert artifacts == [
            "frontend/src/tests/flows.test.jsx",
            "frontend/src/App.jsx",
            "frontend/src/api.js",
        ]
        assert "backend/main.py" not in artifacts

    def test_drift_present_also_unions_implementation_surface(self):
        """pf-27 (cyc_d01810b2922f) SUPERSEDED the earlier 'drift path stays
        byte-identical' boundary: RC2's package-scoped implementation surface is now
        unioned on the drift branch too. The old boundary assumed drift_files always
        capture the fixable source cause — false when the drift is on a scaffold-FROZEN
        file (main.py) while the behavioral bug lives in a non-drift fill slot
        (routes.py), which then never enters the target → non-convergence. Ordering:
        drifted source first, failed artifact, then scoped source; frontend stays out
        (package-scoped); focus/description unset (#448)."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {"interface_drift": [{"file": "backend/models.py", "instruction": "fix fields"}]}
        failed_inputs = {
            "expected_artifacts": ["backend/tests/test_runs.py"],
            "implementation_artifacts": ["backend/routes.py", "frontend/src/App.jsx"],
        }
        artifacts, focus, _ = _resolve_repair_target(evidence, failed_inputs)
        assert artifacts == ["backend/models.py", "backend/tests/test_runs.py", "backend/routes.py"]
        assert "frontend/src/App.jsx" not in artifacts  # package-scoped: no cross-package regen
        assert focus is None  # drift path leaves focus/description unset (#448)

    def test_no_drift_scoped_source_dedups_against_failed_artifact(self):
        """If a surface file is also a failed artifact it appears once, failed
        artifact first (order preserved)."""
        from squadops.execution.correction_repair import _resolve_repair_target

        failed_inputs = {
            "expected_artifacts": ["backend/main.py"],
            "implementation_artifacts": ["backend/main.py", "backend/routes.py"],
        }
        artifacts, _, _ = _resolve_repair_target({}, failed_inputs)
        assert artifacts == ["backend/main.py", "backend/routes.py"]

    @pytest.mark.parametrize(
        "evidence",
        [
            None,
            {},
            {"interface_drift": []},
            {"interface_drift": [{"kind": "field_drift"}]},  # finding with no 'file'
            "not-a-dict",
        ],
    )
    def test_missing_or_fileless_drift_falls_back(self, evidence):
        """Robustness: no usable drift evidence → fall back to the failed task's
        artifacts, never crash or return an empty retarget."""
        from squadops.execution.correction_repair import _resolve_repair_target

        artifacts, focus, _ = _resolve_repair_target(evidence, {"expected_artifacts": ["a.py"]})
        assert artifacts == ["a.py"]
        assert focus is None


class TestProbeOwnedRepairTarget:
    """#688: a failing behavioral probe aims the repair at the fill slot that owns
    its endpoint, resolved from contract data.

    shk-2 (cyc_88162ecfd895) is the loss this closes: ``backend/routes.py`` used
    ``RunEvent`` without importing it, so ``vc-probe-runs`` answered 500. Both
    repairs emitted ``backend/main.py`` (named by drift evidence) + the failing
    suite, never ``routes.py`` — nothing in the target could name the defect site.
    """

    # Contract v9 (art_4f368ea08799) endpoint→slot map, and the probes that failed
    # per run_verification_summaries for run_da25453895e3.
    OWNERS = {
        "GET /runs": "backend/routes.py",
        "POST /runs": "backend/routes.py",
        "GET /runs/{run_id}": "backend/routes.py",
        "POST /runs/{run_id}/join": "backend/routes.py",
        "POST /runs/{run_id}/leave": "backend/routes.py",
    }
    PROBES = [
        {
            "id": "vc-probe-runs",
            "subject": "backend",
            "request": {"method": "POST", "path": "/runs", "json": {"title": "sample"}},
            "expect": {"status": 201},
            "capture": {"run_id": "id"},
        },
        {
            "id": "vc-probe-runs-join",
            "subject": "backend",
            "request": {"method": "POST", "path": "/runs/{run_id}/join", "json": {"name": "s"}},
            "expect": {"status": 200},
        },
    ]

    def _inputs(self, **over):
        # The shk-2 qa.test envelope: the suite was authored at ROOT-level tests/,
        # so package scoping against backend/ source yields nothing.
        base = {
            "expected_artifacts": ["tests/test_api.py"],
            "implementation_artifacts": [
                "backend/routes.py",
                "frontend/src/views/RunsListView.jsx",
            ],
            "contract_probes": self.PROBES,
            "contract_endpoint_owners": self.OWNERS,
        }
        base.update(over)
        return base

    @staticmethod
    def _evidence(rows, drift=None):
        ev = {"validation_result": {"passed": False, "checks": rows}}
        if drift:
            ev["interface_drift"] = drift
        return ev

    def test_failing_probe_leads_target_over_drift_and_failed_suite(self):
        """The shk-2 replay. Both repairs targeted main.py + the suite and the loop
        reproduced the identical 500; routes.py must now LEAD the target while the
        drifted file and the failing suite still ride."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = self._evidence(
            [
                {"check": "vc-probe-runs", "status": "failed", "criterion_id": "vc-probe-runs"},
                {"check": "tests_pass", "status": "failed"},
            ],
            drift=[{"kind": "extra_endpoint", "file": "backend/main.py", "extra": ["GET /health"]}],
        )
        artifacts, _, _ = _resolve_repair_target(evidence, self._inputs())

        assert artifacts == ["backend/routes.py", "backend/main.py", "tests/test_api.py"]

    def test_suite_only_failure_reaches_source_via_the_language_fallback(self):
        """The other half of shk-2: a failure with NO probe evidence to resolve. The
        pf-24/pf-27 package union anchors on ``tests/`` and matches no ``backend/``
        source, so before the language fallback the target was exactly what shk-2's
        repairs emitted — main.py + the suite, with routes.py unreachable."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = self._evidence(
            [{"check": "tests_pass", "status": "failed"}],
            drift=[{"file": "backend/main.py"}],
        )
        stripped = self._inputs()
        del stripped["contract_probes"]
        del stripped["contract_endpoint_owners"]

        artifacts, _, _ = _resolve_repair_target(evidence, stripped)
        assert artifacts == ["backend/main.py", "tests/test_api.py", "backend/routes.py"]
        # The RC2 guarantee survives the widening: a backend failure still cannot
        # reach frontend source.
        assert "frontend/src/views/RunsListView.jsx" not in artifacts

    def test_language_fallback_does_not_fire_when_packages_match(self):
        """pf-24's tight rule is strictly narrower and must keep winning — the fallback
        exists for the empty case only, not as a general widening."""
        from squadops.execution.correction_repair import _resolve_repair_target

        artifacts, _, _ = _resolve_repair_target(
            {},
            {
                "expected_artifacts": ["backend/tests/test_runs.py"],
                "implementation_artifacts": [
                    "backend/routes.py",
                    "scripts/tool.py",  # same language, different package
                ],
            },
        )
        assert artifacts == ["backend/tests/test_runs.py", "backend/routes.py"]

    def test_frontend_suite_failure_stays_on_the_frontend_side(self):
        """The mirror case: a root-level frontend suite must reach views and never
        backend source — the language line, not the directory tree, is the bound."""
        from squadops.execution.correction_repair import _resolve_repair_target

        artifacts, _, _ = _resolve_repair_target(
            {},
            {
                "expected_artifacts": ["e2e/runs.test.jsx"],
                "implementation_artifacts": [
                    "backend/routes.py",
                    "frontend/src/views/RunsListView.jsx",
                ],
            },
        )
        assert artifacts == ["e2e/runs.test.jsx", "frontend/src/views/RunsListView.jsx"]

    def test_mixed_language_anchors_widen_nothing(self):
        """Anchors straddling both sides exclude nothing, so 'scoping' would be a
        rename for 'take everything' — stay silent rather than widen blindly."""
        from squadops.execution.correction_repair import _resolve_repair_target

        artifacts, _, _ = _resolve_repair_target(
            {},
            {
                "expected_artifacts": ["qa/suite.py", "qa/view.test.jsx"],
                "implementation_artifacts": ["backend/routes.py", "frontend/src/App.jsx"],
            },
        )
        assert artifacts == ["qa/suite.py", "qa/view.test.jsx"]

    def test_no_drift_probe_failure_still_reaches_the_owning_slot(self):
        """The RC2 branch: a behavioral failure with no drift at all. Without probe
        resolution this returned only the suite (scoped source empty), which is the
        blind loop in a plainer form."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = self._evidence([{"check": "vc-probe-runs-join", "status": "failed"}])
        artifacts, focus, description = _resolve_repair_target(
            evidence,
            self._inputs(subtask_focus="Backend API pytest suite", subtask_description="Write it"),
        )

        assert artifacts == ["backend/routes.py", "tests/test_api.py"]
        # Retargeting must not swallow the no-drift branch's focus/description
        # passthrough — the repair prompt loses its subject framing without them.
        assert focus == "Backend API pytest suite"
        assert description == "Write it"

    def test_multiple_failing_probes_on_one_slot_name_it_once(self):
        """shk-2 failed four probes, all owned by routes.py — the repair envelope
        must not list the same file four times."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = self._evidence(
            [
                {"check": "vc-probe-runs", "status": "failed"},
                {"check": "vc-probe-runs-join", "status": "failed"},
            ]
        )
        artifacts, _, _ = _resolve_repair_target(evidence, self._inputs())
        assert artifacts.count("backend/routes.py") == 1

    @pytest.mark.parametrize("status", ["passed", "skipped"])
    def test_non_failing_probe_indicts_no_slot(self, status):
        """A passing probe is not evidence, and a SKIPPED one means the subject never
        booted — blaming an endpoint for a boot failure would aim every repair at the
        first route in the contract. routes.py still arrives via the language fallback,
        but BEHIND the failed artifact rather than leading it."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = self._evidence(
            [
                {"check": "vc-probe-runs", "status": status},
                {"check": "tests_pass", "status": "failed"},
            ]
        )
        artifacts, _, _ = _resolve_repair_target(evidence, self._inputs())
        assert artifacts == ["tests/test_api.py", "backend/routes.py"]

    def test_unmapped_probe_id_adds_nothing(self):
        """A failing check that is not a probe (or a probe the contract map does not
        cover) must not promote a slot to the front of the target."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = self._evidence([{"check": "vc-suite-passes", "status": "failed"}])
        artifacts, _, _ = _resolve_repair_target(evidence, self._inputs())
        assert artifacts == ["tests/test_api.py", "backend/routes.py"]

    @pytest.mark.parametrize(
        "inputs_over",
        [
            {"contract_probes": []},  # probe-less contract
            {"contract_endpoint_owners": {}},  # no endpoint_defined criteria
            {"contract_probes": [{"id": "x"}]},  # probe declaring no HTTP request
            {"contract_probes": ["not-a-mapping"]},  # malformed wire row
        ],
    )
    def test_degraded_probe_inputs_never_crash_or_retarget(self, inputs_over):
        """Author mode, probe-less contracts, and malformed wire rows must degrade to
        the pre-#688 ordering rather than raise — a correction path that raises here
        strands the run."""
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = self._evidence([{"check": "vc-probe-runs", "status": "failed"}])
        artifacts, _, _ = _resolve_repair_target(evidence, self._inputs(**inputs_over))
        assert artifacts == ["tests/test_api.py", "backend/routes.py"]

    def test_trailing_slash_still_joins_probe_to_owner(self):
        """The probe path and the criterion token are rendered from the same manifest,
        but a hand-authored contract may differ by a trailing slash — a formatting
        difference must not silently drop the defect site."""
        from squadops.execution.correction_repair import _resolve_repair_target

        probes = [
            {
                "id": "vc-probe-runs",
                "subject": "backend",
                "request": {"method": "post", "path": "/runs/"},
                "expect": {"status": 201},
            }
        ]
        evidence = self._evidence([{"check": "vc-probe-runs", "status": "failed"}])
        artifacts, _, _ = _resolve_repair_target(evidence, self._inputs(contract_probes=probes))
        assert artifacts[0] == "backend/routes.py"


class TestOwnArtifactLocusRouting(TestCorrectionRunnerStandalone):
    """#568: a qa.test failure whose OWN artifact is the defect dispatches a
    qa.test_repair step targeted at the failed task's own contract; behavioral
    failures stay on the dev chain with the subject-scoped repair target."""

    def _failed_qa_envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_qa_failed",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": ["backend/tests/test_runs.py"],
                "subtask_focus": "Backend runs API pytest suite",
                "subtask_description": "Comprehensive pytest test file.",
                "acceptance_criteria": ["suite covers all endpoints"],
                "resolved_config": {"development_profile": "python_fastapi"},
            },
            metadata={"role": "qa"},
        )

    @staticmethod
    def _patch_responder(captured):
        def responder(envelope):
            captured.append(envelope)
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"classification": "execution", "analysis_summary": "no artifact"},
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "re-author",
                        "affected_task_types": ["qa.test"],
                    },
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={
                    "artifacts": [
                        {
                            "name": "backend/tests/test_runs.py",
                            "content": "def test_ok(client):\n    assert True\n",
                            "media_type": "text/x-python",
                            "type": "test",
                        }
                    ]
                },
            )

        return responder

    @pytest.mark.parametrize("plan_names_a_source", [True, False])
    async def test_a_qa_repair_is_shown_the_plan_source_its_task_names(
        self, cycle, plan_names_a_source
    ):
        """#3486, entered at ``run_correction_protocol``, where the live cycle builds a repair.
        The task names its source by a bare name, which counts only among the plan's own sources,
        and the repair's envelope is built from a fixed key list and ``REPAIR_PRESENCE_KEYS``.
        Bug caught: the sources dropped at that handoff, so the repair of a spec is shown the
        spec and not the file it is written from (three repairs each rebuilt a table of a config
        file's values without the file). Edge: a task with no plan source carries none and is
        shown none."""
        import dataclasses as _dc

        from squadops.capabilities.repair_prompt_contents import imported_files

        config = (
            "return {\n" + "".join(f"\t[{n}] = {{ Yield = {n} }},\n" for n in range(900)) + "}\n"
        )
        tree = {
            "tests/criterion_G1.spec.luau": "check.equal(GardenConfig[2].Yield, 15)\n",
            "src/Shared/Config/GardenConfig.luau": config,
        }
        failed = self._failed_qa_envelope()
        inputs = {
            **failed.inputs,
            "expected_artifacts": ["tests/criterion_G1.spec.luau"],
            "subtask_description": "Assert each bed's Yield as GardenConfig holds it.",
            "resolved_config": {"development_profile": "product_neutral"},
            "acceptance_workspace_files": tree,
            "workspace_revision_id": "r" * 64,
        }
        if plan_names_a_source:
            inputs["implementation_artifacts"] = ["src/Shared/Config/GardenConfig.luau"]
        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._patch_responder(captured))

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=_dc.replace(failed, inputs=inputs),
            result=TaskResult(
                task_id="task_qa_failed",
                status="FAILED",
                error="No valid fenced code blocks found",
                outputs={
                    "emission_failure": {
                        "reason": "no_fenced_blocks",
                        "response_chars": 6203,
                        "expected_artifacts": ["tests/criterion_G1.spec.luau"],
                    }
                },
            ),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        [repair] = [e for e in captured if e.task_type == "qa.test_repair"]
        if plan_names_a_source:
            assert repair.inputs["implementation_artifacts"] == [
                "src/Shared/Config/GardenConfig.luau"
            ]
            assert config in imported_files(repair.inputs)
        else:
            assert "implementation_artifacts" not in repair.inputs
            assert imported_files(repair.inputs) == ""

    @pytest.mark.parametrize("in_a_campaign", [True, False])
    async def test_a_qa_repair_carries_the_increment_test_scope_and_is_shown_the_rule(
        self, cycle, in_a_campaign
    ):
        """#1884, at both of the repair's seams. The correction loop builds the repair envelope
        from a fixed key list and ``REPAIR_PRESENCE_KEYS``, not from ``_increment_inputs``, so
        the scope must be forwarded there. Then ``QATestRepairHandler.handle()`` on the captured
        envelope must send the rule and every criterion. Bugs caught: the forwarding dropping
        the scope, so a repair re-authoring an increment's suite invents rules its author was
        told not to; and #1289's shape, a section computed in ``handle()`` that never reaches
        the template. Outside a campaign the envelope carries no scope and the prompt no rule."""
        import dataclasses as _dc

        from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
        from squadops.capabilities.handlers.impl.repair_handlers import QATestRepairHandler
        from squadops.prompts.renderer import RequestTemplateRenderer

        scope = {
            "criteria": [
                {
                    "id": "C2",
                    "statement": "a join to a full run is refused",
                    "observable": "409 capacity_reached",
                }
            ],
            "frozen": [{"criterion_id": "T1", "statement": "runs are listed by date"}],
        }
        failed = self._failed_qa_envelope()
        if in_a_campaign:
            failed = _dc.replace(failed, inputs={**failed.inputs, "increment_test_scope": scope})
        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._patch_responder(captured))

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(
                task_id="task_qa_failed",
                status="FAILED",
                error="No valid fenced code blocks found",
                outputs={
                    "emission_failure": {
                        "reason": "no_fenced_blocks",
                        "response_chars": 6203,
                        "expected_artifacts": ["backend/tests/test_runs.py"],
                    }
                },
            ),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        [repair] = [e for e in captured if e.task_type == "qa.test_repair"]
        assert repair.inputs.get("increment_test_scope") == (scope if in_a_campaign else None)

        prompts = Path(__file__).resolve().parents[3] / "src" / "squadops" / "prompts"
        ctx = MagicMock()
        ctx.role_id = "qa"
        ctx.task_id = repair.task_id
        ctx.correlation_context = None
        ctx.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=MagicMock(
                content="no fences", prompt_tokens=1, completion_tokens=1, reasoning_tokens=None
            )
        )
        ctx.ports.llm.default_model = "m"
        ctx.ports.llm_observability = None
        ctx.ports.prompt_service.get_system_prompt.return_value = MagicMock(
            content="system", assembly_hash="h"
        )
        ctx.ports.request_renderer = RequestTemplateRenderer(
            FilesystemPromptAssetAdapter(prompts / "fragments", prompts / "request_templates")
        )
        await QATestRepairHandler().handle(ctx, {**repair.inputs, "prd": "Runs"})
        prompt = ctx.ports.llm.chat_stream_with_usage.await_args_list[0].args[0][1].content

        told = [
            "## What this increment's tests may assert",
            "- C2 (this change): a join to a full run is refused. Observable: 409 capacity_reached",
            "- T1 (frozen by an earlier increment): runs are listed by date",
        ]
        assert [line in prompt for line in told] == [in_a_campaign] * len(told)
        assert "{{test_scope_section}}" not in prompt

        if in_a_campaign:
            # A dev repair of the same failure fixes the application: the rule is the QA
            # author's (the owner's words), so it is not shown, whatever the envelope carries.
            from squadops.capabilities.handlers.impl.repair_handlers import (
                DevelopmentCorrectionRepairHandler,
            )

            ctx.ports.llm.chat_stream_with_usage.reset_mock()
            await DevelopmentCorrectionRepairHandler().handle(
                ctx, {**repair.inputs, "prd": "Runs", "failed_task_type": "qa.test"}
            )
            dev_prompt = ctx.ports.llm.chat_stream_with_usage.await_args_list[0].args[0][-1]
            assert "## What this increment's tests may assert" not in dev_prompt.content

    async def test_emission_failure_routes_to_qa_test_repair(self, cycle):
        """Zero-extraction qa.test failure (the pf-32 class): the repair step
        is qa.test_repair aimed at the failed task's OWN artifact — not a dev
        repair aimed at the implementation surface."""
        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._patch_responder(captured))

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_qa_envelope(),
            result=TaskResult(
                task_id="task_qa_failed",
                status="FAILED",
                error="No valid fenced code blocks found",
                outputs={
                    "emission_failure": {
                        "reason": "no_fenced_blocks",
                        "response_chars": 6203,
                        "expected_artifacts": ["backend/tests/test_runs.py"],
                    }
                },
            ),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        repair_envelopes = [e for e in captured if e.task_type.endswith("_repair")]
        assert [e.task_type for e in repair_envelopes] == ["qa.test_repair"]
        repair = repair_envelopes[0]
        assert repair.metadata.get("role") == "qa" or "qa" in repair.agent_id
        assert repair.inputs["expected_artifacts"] == ["backend/tests/test_runs.py"]
        assert repair.inputs["subtask_focus"] == "Backend runs API pytest suite"
        assert repair.inputs["failed_task_type"] == "qa.test"

    async def test_behavioral_failure_stays_on_dev_chain(self, cycle):
        """Exit-1 (tests ran, app failed them) must NEVER reach qa re-authoring
        — the test-gaming guard. The dev chain repairs the subject."""
        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._patch_responder(captured))

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_qa_envelope(),
            result=TaskResult(
                task_id="task_qa_failed",
                status="FAILED",
                error="Tests failed (exit 1)",
                outputs={
                    "validation_result": {
                        "passed": False,
                        "summary": "Tests failed (exit 1)",
                        "missing_components": ["tests_failed:exit_1"],
                        "checks": [
                            {
                                "check": "tests_pass",
                                "executed": True,
                                "exit_code": 1,
                                "tests_passed": False,
                                "passed": False,
                            }
                        ],
                    }
                },
            ),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        repair_envelopes = [e for e in captured if e.task_type.endswith("_repair")]
        assert [e.task_type for e in repair_envelopes] == ["development.correction_repair"]


class TestErrorContractEvidence(TestCorrectionRunnerStandalone):
    """pf-34: the manifest's error-contract raise convention travels into
    failure_evidence so analyze AND the repair prompt state the ApiError
    signature authoritatively (the pf-33/pf-34 repair 500-class killer)."""

    async def test_error_contract_injected_when_manifest_present(self, cycle):
        from pathlib import Path as _Path

        from squadops.stacks.scaffold import InterfaceManifest

        manifest = InterfaceManifest.from_yaml(
            _Path("examples/03_group_run/interface_manifest.yaml").read_text(encoding="utf-8")
        )
        analyze_inputs: dict = {}

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                analyze_inputs.update(envelope.inputs or {})
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"classification": "work_product", "analysis_summary": "x"},
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={"correction_path": "continue", "decision_rationale": "r"},
            )

        runner, _r, _v, _b = self._make_runner(responder)
        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            interface_manifest=manifest,
            correction_budget=3,
        )
        evidence = analyze_inputs.get("failure_evidence") or {}
        lines = evidence.get("error_contract") or []
        assert any("ApiError(code, message)" in ln for ln in lines)
        assert any("run_not_found" in ln for ln in lines)

    async def test_absent_manifest_injects_nothing(self, cycle):
        analyze_inputs: dict = {}

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                analyze_inputs.update(envelope.inputs or {})
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"classification": "work_product", "analysis_summary": "x"},
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={"correction_path": "continue", "decision_rationale": "r"},
            )

        runner, _r, _v, _b = self._make_runner(responder)
        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        assert "error_contract" not in (analyze_inputs.get("failure_evidence") or {})


class TestRetestProbeThreading:
    """#639: the retest envelope must carry the failed task's contract_probes —
    without them _append_contract_probe_rows no-ops on every retest, the final
    verdict keeps the PRE-repair probe pass, and an accepted repair that
    regresses probed behavior ships green (pf-50: 200 against a pinned 201)."""

    _make_runner = TestReexecuteRepairedSuite._make_runner
    _cycle = TestReexecuteRepairedSuite._cycle
    _profile = TestReexecuteRepairedSuite._profile
    _state_kwargs = TestReexecuteRepairedSuite._state_kwargs
    _failed_qa_envelope = TestReexecuteRepairedSuite._failed_qa_envelope

    async def test_contract_probes_thread_into_the_retest_envelope(self):
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        envelope = self._failed_qa_envelope()
        probes = [
            {
                "id": "vc-probe-runs",
                "subject": "backend",
                "request": {"method": "POST", "path": "/runs", "json": {"title": "x"}},
                "expect": {"status": 201},
            }
        ]
        envelope.inputs["contract_probes"] = probes

        await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            envelope,
            [{"name": "tests/test_api.py", "content": "repaired", "type": "test"}],
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )
        (env,) = dispatcher.dispatched
        assert env.inputs["contract_probes"] == probes

    async def test_probe_less_envelope_threads_no_key(self):
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            self._failed_qa_envelope(),
            [{"name": "tests/test_api.py", "content": "repaired", "type": "test"}],
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )
        (env,) = dispatcher.dispatched
        assert "contract_probes" not in env.inputs


class TestRetestAnchorThreading:
    """#667: the retest re-dispatches qa.test, which re-authors the suite from
    scratch (the fay-6 new-dice path) — without dom_testid_surface the retest
    author is blind to the DOM anchor contract the original dispatch carried,
    and the re-authored suite asserts invented render details (fay-14's four
    churn rounds)."""

    _make_runner = TestReexecuteRepairedSuite._make_runner
    _cycle = TestReexecuteRepairedSuite._cycle
    _profile = TestReexecuteRepairedSuite._profile
    _state_kwargs = TestReexecuteRepairedSuite._state_kwargs
    _failed_qa_envelope = TestReexecuteRepairedSuite._failed_qa_envelope

    async def test_dom_testid_surface_threads_into_the_retest_envelope(self):
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        envelope = self._failed_qa_envelope()
        lines = [
            "`RunDetailView` (route `/runs/:id`): root container `run-detail`; "
            "anchors: `run-detail`, `participant-list`"
        ]
        envelope.inputs["dom_testid_surface"] = lines

        await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            envelope,
            [{"name": "tests/test_api.py", "content": "repaired", "type": "test"}],
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )
        (env,) = dispatcher.dispatched
        assert env.inputs["dom_testid_surface"] == lines

    async def test_anchor_less_envelope_threads_no_key(self):
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            self._failed_qa_envelope(),
            [{"name": "tests/test_api.py", "content": "repaired", "type": "test"}],
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )
        (env,) = dispatcher.dispatched
        assert "dom_testid_surface" not in env.inputs


class TestRetestWorkspaceThreading:
    """#643: the retest envelope must carry the failed task's
    acceptance_workspace_files — without them the retest's typed acceptance
    re-evaluates in a task-artifacts-only workspace and re-fails a correct
    repair on its contract-mandated sibling imports (the fay-1 loop)."""

    _make_runner = TestReexecuteRepairedSuite._make_runner
    _cycle = TestReexecuteRepairedSuite._cycle
    _profile = TestReexecuteRepairedSuite._profile
    _state_kwargs = TestReexecuteRepairedSuite._state_kwargs
    _failed_qa_envelope = TestReexecuteRepairedSuite._failed_qa_envelope

    async def test_workspace_files_thread_into_the_retest_envelope(self):
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        envelope = self._failed_qa_envelope()
        workspace = {"backend/__init__.py": "", "backend/errors.py": "class ApiError: ..."}
        envelope.inputs["acceptance_workspace_files"] = workspace

        await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            envelope,
            [{"name": "tests/test_api.py", "content": "repaired", "type": "test"}],
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )
        (env,) = dispatcher.dispatched
        assert env.inputs["acceptance_workspace_files"] == workspace

    async def test_workspace_less_envelope_threads_no_key(self):
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._make_runner(
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={})
        )
        await runner.reexecute_repaired_suite(
            "run_001",
            self._cycle(),
            self._failed_qa_envelope(),
            [{"name": "tests/test_api.py", "content": "repaired", "type": "test"}],
            0,
            profile=self._profile(),
            **self._state_kwargs(),
        )
        (env,) = dispatcher.dispatched
        assert "acceptance_workspace_files" not in env.inputs


class TestFrontendBuildProvenanceTargeting:
    """#650 (fay-8, cyc_7f5f1b8b1790): four identical frontend_build failures,
    every repair emitted backend/test files — RC2's package scoping is
    deliberately backend-bounded, so the build-breaking view sat outside every
    target and the loop could not converge. A failing frontend_build row now
    unions the plan's frontend implementation source into the target."""

    _FAY8_INPUTS = {
        "expected_artifacts": ["backend/tests/test_runs.py", "backend/tests/test_validation.py"],
        "implementation_artifacts": [
            "backend/routes.py",
            "frontend/src/views/RunsListView.jsx",
            "frontend/src/views/CreateRunView.jsx",
            "frontend/src/views/RunDetailView.jsx",
        ],
        # #822: which files are views now comes from the contract rather than from a
        # `frontend/` prefix over implementation_artifacts — a prefix is stack #1's layout,
        # not a property of views, and a root-built stack would union nothing. These are the
        # reference contract's actual `view_slots()`, so the assertions below are unchanged
        # and the fixture is closer to a real qa.test envelope, which carries this key.
        "contract_view_slots": [
            "frontend/src/views/RunsListView.jsx",
            "frontend/src/views/CreateRunView.jsx",
            "frontend/src/views/RunDetailView.jsx",
        ],
        "subtask_focus": "Backend API test suite",
        "subtask_description": "pytest suites",
    }

    def test_failing_frontend_build_row_widens_target_to_frontend_source(self):
        # The fay-8 shape, replayed: backend qa.test reports, frontend is broken.
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {
            "validation_result": {
                "summary": "tests_pass exit 1",
                "checks": [
                    {"check": "frontend_build", "passed": False},
                    {"check": "tests_pass", "passed": False},
                ],
            }
        }
        artifacts, _, _ = _resolve_repair_target(evidence, dict(self._FAY8_INPUTS))
        assert "frontend/src/views/RunsListView.jsx" in artifacts
        assert "frontend/src/views/CreateRunView.jsx" in artifacts
        assert "frontend/src/views/RunDetailView.jsx" in artifacts
        # The failing task's own artifacts stay targeted (pf-21: their own bug
        # is fixable too) and backend source stays via RC2 package scoping.
        assert "backend/tests/test_runs.py" in artifacts
        assert "backend/routes.py" in artifacts

    def test_passing_frontend_build_row_does_not_widen(self):
        # fay-3's shape: real backend test failures, frontend fine — the
        # backend-bounded RC2 scope must stay exactly as it is (no frontend
        # noise diluting the repair).
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {
            "validation_result": {
                "summary": "tests_pass exit 1",
                "checks": [
                    {"check": "frontend_build", "passed": True},
                    {"check": "tests_pass", "passed": False},
                ],
            }
        }
        artifacts, _, _ = _resolve_repair_target(evidence, dict(self._FAY8_INPUTS))
        assert not any(a.startswith("frontend/") for a in artifacts)

    def test_widening_applies_on_the_drift_branch_too(self):
        # Drift and a broken frontend can co-occur; the widening must not be
        # lost to the drift branch's earlier return.
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {
            "interface_drift": [
                {
                    "kind": "route_drift",
                    "file": "backend/main.py",
                    "extra": ["GET /"],
                    "missing": [],
                    "instruction": "remove the unauthorized GET / route",
                }
            ],
            "validation_result": {
                "checks": [{"check": "frontend_build", "passed": False}],
            },
        }
        artifacts, _, _ = _resolve_repair_target(evidence, dict(self._FAY8_INPUTS))
        assert "backend/main.py" in artifacts  # drift stays first-class
        assert "frontend/src/views/RunsListView.jsx" in artifacts

    def test_skipped_frontend_build_row_does_not_widen(self):
        # A not-executed row (#306 Node-absent skip shape) is not a failure.
        from squadops.execution.correction_repair import _resolve_repair_target

        evidence = {
            "validation_result": {
                "checks": [{"check": "frontend_build", "executed": False, "reason": "skipped"}],
            }
        }
        artifacts, _, _ = _resolve_repair_target(evidence, dict(self._FAY8_INPUTS))
        assert not any(a.startswith("frontend/") for a in artifacts)


# ---------------------------------------------------------------------------
# #511 — the budget gates correction-chain dispatch
# ---------------------------------------------------------------------------


class TestBudgetGatesCorrectionDispatch:
    """#511: a run past its time budget must not START correction work.
    run_57807c247bb4 dispatched a whole repair chain after the 7200s mark;
    shk-4's round 2 was admitted 2min before expiry and ran 39min past.
    The guard fires at the runner's single dispatch choke point, BEFORE
    any transport work."""

    @staticmethod
    def _bare_runner():
        CorrectionRunner = _runner_class()

        dispatcher = AsyncMock()
        runner = CorrectionRunner(
            cycle_registry=AsyncMock(),
            artifact_vault=AsyncMock(),
            event_bus=MagicMock(),
            task_dispatcher=dispatcher,
            store_artifact=AsyncMock(),
            failure_recall=NoOpFailurePatternRecall(),
        )
        return runner, dispatcher

    @staticmethod
    def _envelope():
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-1",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj",
            task_type="development.develop",
            correlation_id="c1",
            causation_id="c1",
            trace_id="t1",
            span_id="s1",
            inputs={},
            metadata={"role": "dev"},
        )

    async def test_the_real_guard_ends_the_run_as_a_time_budget_ending(
        self, executor, mock_queue, mock_registry, mock_event_bus, cycle
    ):
        """Entry point: ``execute_run``. The budget holds when the task dispatches and has run
        out when its correction chain would start. Bug caught: the correction-chain lane's
        ending recorded as anything but a time budget, which attribution would read as
        ``unattributed`` rather than ``budget_exhaustion``."""
        import dataclasses

        mock_registry.get_cycle.return_value = dataclasses.replace(
            cycle,
            applied_defaults={
                "time_budget_seconds": 100,
                "correction_steps": ["analyze", "decide", "repair"],
            },
        )
        clock = {"now": 0.0}

        def responder(env):
            clock["now"] = 1000.0
            return TaskResult(
                task_id=env["task_id"],
                status="FAILED",
                outputs={"outcome_class": TaskOutcome.SEMANTIC_FAILURE, "role": "strat"},
                error="bad",
            )

        mock_queue.reply_router.responder = responder
        fake_time = MagicMock()
        fake_time.monotonic.side_effect = lambda: clock["now"]
        with (
            patch("squadops.execution.dispatched_flow_executor.time", fake_time),
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        (failed,) = [
            c for c in mock_event_bus.emit.call_args_list if c.args[0] == EventType.RUN_FAILED
        ]
        assert "at correction-chain dispatch" in failed.kwargs["payload"]["error"]
        assert mock_queue.publish.call_count == 1
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal == RunTerminalDecision(kind=TerminalKind.RUN_TIME_BUDGET_EXCEEDED)

    async def test_expired_budget_blocks_correction_before_any_dispatch(self, cycle):
        from squadops.cycles.run_ledger import RunLedger
        from squadops.execution.execution_errors import _ExecutionError
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._bare_runner()
        ledger = RunLedger()

        def expired_guard() -> None:
            raise _ExecutionError("Time budget exhausted (10s) at correction-chain dispatch")

        with pytest.raises(_ExecutionError, match="Time budget exhausted"):
            await runner.run_correction_protocol(
                run_id="run_001",
                cycle=cycle,
                envelope=self._envelope(),
                result=TaskResult(task_id="task-1", status="FAILED", error="boom"),
                correction_attempts=0,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                budget_guard=expired_guard,
                ledger=ledger,
                correction_budget=3,
            )
        # The guard must fire BEFORE any transport work — no task_run, no dispatch.
        dispatcher.create_task_run_if_enabled.assert_not_awaited()
        dispatcher.dispatch_task.assert_not_awaited()
        # SIP-0108 §4.2: the round the budget ended is still in the record — a time-budget
        # attribution's contributors are "the failures up to it", this one included.
        assert [(r.task_id, r.round_index) for r in ledger.round_failures] == [("task-1", 0)]

    async def test_unexpired_guard_lets_the_chain_dispatch(self, cycle):
        """Polarity: a live guard that does not raise must not block the chain."""
        from squadops.tasks.models import TaskResult

        runner, dispatcher = self._bare_runner()
        dispatcher.create_task_run_if_enabled.return_value = None
        dispatcher.dispatch_task.return_value = TaskResult(
            task_id="corr-1",
            status="SUCCEEDED",
            outputs={"classification": "execution", "analysis_summary": "ok", "role": "data"},
        )

        calls = {"n": 0}

        def live_guard() -> None:
            calls["n"] += 1

        # The decision step reply lacks a correction_path → protocol raises its
        # own error AFTER dispatching both chain steps; what this test pins is
        # that the guard was consulted per dispatch and dispatch happened.
        try:
            await runner.run_correction_protocol(
                run_id="run_001",
                cycle=cycle,
                envelope=self._envelope(),
                result=TaskResult(task_id="task-1", status="FAILED", error="boom"),
                correction_attempts=0,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                budget_guard=live_guard,
                correction_budget=3,
            )
        except Exception:
            pass
        assert dispatcher.dispatch_task.await_count >= 1
        assert calls["n"] >= dispatcher.dispatch_task.await_count


class TestProgressAwareTermination:
    """#435 (1.5 A4): an exact adjacent signature repeat with structural
    candidates on both decisions terminates the chain plan_defect BEFORE any
    repair dispatch — shk-4 spent three rounds and ~2h escaping a defect this
    rule names at round 1."""

    @staticmethod
    def _runner():
        CorrectionRunner = _runner_class()

        runner = CorrectionRunner(
            cycle_registry=AsyncMock(),
            artifact_vault=AsyncMock(),
            event_bus=MagicMock(),
            task_dispatcher=AsyncMock(),
            store_artifact=AsyncMock(),
            failure_recall=NoOpFailurePatternRecall(),
        )
        return runner

    @staticmethod
    def _envelope():
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-qa-4",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj",
            task_type="qa.test",
            correlation_id="c1",
            causation_id="c1",
            trace_id="t1",
            span_id="s1",
            inputs={},
            metadata={"role": "qa"},
        )

    @staticmethod
    def _failed_result():
        from squadops.tasks.models import TaskResult

        return TaskResult(
            task_id="task-qa-4",
            status="FAILED",
            outputs={
                "outcome_class": "semantic_failure",
                "validation_result": {
                    "passed": False,
                    "checks": [
                        {
                            "check": "tests_pass",
                            "passed": False,
                            "status": "failed",
                            "reason": "exit 1",
                            "executed": True,
                            "exit_code": 1,
                        }
                    ],
                },
            },
            error="suite failed",
        )

    @staticmethod
    def _wire_steps(runner, candidate: str):
        from squadops.tasks.models import TaskResult

        def _step(envelope, *args, **kwargs):
            if envelope.task_type == "data.analyze_failure":
                outputs = {"classification": "work_product", "analysis_summary": "s"}
            else:
                outputs = {
                    "correction_path": "continue",
                    "decision_rationale": "r",
                    "structural_plan_change_candidate": candidate,
                }
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=outputs)

        runner._dispatch_protocol_step = AsyncMock(side_effect=_step)

    async def _run_round(self, runner, cycle, state, attempt: int, **extra):
        return await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._envelope(),
            result=self._failed_result(),
            correction_attempts=attempt,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            signature_state=state,
            **extra,
            correction_budget=3,
        )

    async def test_adjacent_repeat_with_candidates_terminates(self, cycle):
        from squadops.execution.execution_errors import _ExecutionError

        runner = self._runner()
        self._wire_steps(runner, "tighten_acceptance")
        state: dict = {}

        await self._run_round(runner, cycle, state, 0)  # round 0: records state
        with pytest.raises(_ExecutionError, match="plan_defect"):
            await self._run_round(runner, cycle, state, 1)

        # the typed record was persisted as a correction_termination artifact
        stored_types = [
            call.args[0].artifact_type for call in runner._artifact_vault.store.call_args_list
        ]
        assert "correction_termination" in stored_types

    async def test_a_played_failure_that_repeats_is_repaired_again_whatever_its_candidate(
        self, cycle
    ):
        """#3520, entered at ``run_correction_protocol``. Bug caught: a played assertion of the
        approved change's criterion, failing again after one repair, ended as a plan defect
        because both decisions answered the diagnostic field their prompt presses for. Every run
        of the 2.10 certification's rehearsal ended so after one repair, each with its cause in
        the candidate's own code. The control is the test above: the same repeat on a task that
        authors its own suite still terminates."""
        import dataclasses

        runner = self._runner()
        self._wire_steps(runner, "tighten_acceptance")
        state: dict = {}
        played = dataclasses.replace(self._envelope(), task_type="qa.run_remote_operation")

        for attempt in (0, 1, 2):
            await runner.run_correction_protocol(
                run_id="run_001",
                cycle=cycle,
                envelope=played,
                result=self._failed_result(),
                correction_attempts=attempt,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                signature_state=state,
                correction_budget=3,
            )

        stored_types = [
            call.args[0].artifact_type for call in runner._artifact_vault.store.call_args_list
        ]
        assert "correction_termination" not in stored_types

    async def test_candidate_none_never_terminates(self, cycle):
        runner = self._runner()
        self._wire_steps(runner, "none")
        state: dict = {}

        await self._run_round(runner, cycle, state, 0)
        await self._run_round(runner, cycle, state, 1)  # same signature — no raise

        stored_types = [
            call.args[0].artifact_type for call in runner._artifact_vault.store.call_args_list
        ]
        assert "correction_termination" not in stored_types

    async def test_a_refused_previous_round_is_not_a_repeat(self, cycle):
        """#1129 (1.6.5 FastAPI+React rolls 5 and 6): round 0's patch was REFUSED by
        patch verification — never applied, no retest — so round 1 measured the same
        unrepaired tree and the signature repeated by construction. The rule read that
        as "the repair did not help" and terminated after zero applied repairs; roll
        6's refused patch carried the correct fix. A refused round clears adjacency
        like an infra round; a round whose patch WAS applied still counts."""
        from squadops.cycles.correction_signature import REPAIR_REFUSED_MARKER
        from squadops.execution.execution_errors import _ExecutionError

        runner = self._runner()
        self._wire_steps(runner, "tighten_acceptance")
        state: dict = {}
        refused_round_0 = [f"correction attempt 0: {REPAIR_REFUSED_MARKER} (unresolved_imports)"]

        await self._run_round(runner, cycle, state, 0)
        # round 1: same signature, but round 0 applied nothing → no termination
        await self._run_round(runner, cycle, state, 1, repair_rejections=refused_round_0)
        assert state["task-qa-4"]["first_seen_round"] == 1
        # round 2: round 1's patch was applied (no refusal entry for it) → the repeat is real
        with pytest.raises(_ExecutionError, match="plan_defect"):
            await self._run_round(runner, cycle, state, 2, repair_rejections=refused_round_0)

    async def test_an_empty_previous_round_is_not_a_repeat_where_no_decision_is_declared(
        self, cycle
    ):
        """#1658, entered at ``run_correction_protocol`` on a cycle declaring ``[repair]`` —
        the Solo arm, where the rule is the carried failures alone (§10i item 3). Both of
        Han's shakeout rolls on deploy B′ ended ``plan_defect`` right after a round whose
        repair emitted NOTHING — refunded, "re-taken rather than spent" — and roll 1 had
        applied no repair at all. An empty round clears adjacency like a refused one; a
        round whose patch WAS applied still counts."""
        import dataclasses

        from squadops.cycles.correction_signature import REPAIR_EMPTY_MARKER
        from squadops.execution.execution_errors import _ExecutionError

        solo_cycle = dataclasses.replace(cycle, applied_defaults={"correction_steps": ["repair"]})
        runner = self._runner()
        self._wire_steps(runner, "none")
        state: dict = {}
        empty_round_0 = [
            f"correction attempt 0: {REPAIR_EMPTY_MARKER} (cap_exhausted) — nothing was "
            "applied, verified or retested"
        ]

        await self._run_round(runner, solo_cycle, state, 0)
        # round 1: the same failure carried, but round 0 applied nothing → no termination
        await self._run_round(runner, solo_cycle, state, 1, repair_rejections=empty_round_0)
        assert state["task-qa-4"]["first_seen_round"] == 1
        # round 2: round 1's repair was applied (no entry for it) → the carried failure counts
        with pytest.raises(_ExecutionError, match="plan_defect"):
            await self._run_round(runner, solo_cycle, state, 2, repair_rejections=empty_round_0)

    async def test_no_state_threaded_is_todays_behavior(self, cycle):
        # legacy callers without signature_state: byte-identical behavior
        runner = self._runner()
        self._wire_steps(runner, "tighten_acceptance")

        for attempt in (0, 1):
            await runner.run_correction_protocol(
                run_id="run_001",
                cycle=cycle,
                envelope=self._envelope(),
                result=self._failed_result(),
                correction_attempts=attempt,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                correction_budget=3,
            )  # no raise


class TestCarriedFailuresReplay:
    """#1501, replayed from stored reports through the path a live round takes.

    Enters at ``CorrectionRunner.run_correction_protocol``, the call the executor's
    correction round makes, with the failed ``qa.test`` result shaped as the handler
    shapes it: the stored ``test_report.md`` stdout parsed by the runner's own parsers and
    turned into the ``tests_pass`` row by ``failed_tests_pass_row``. From there the round
    goes through ``build_failure_evidence``, ``failure_signature`` and the termination check.
    The candidates are the stored plan deltas' own: ``tighten_acceptance`` on every round of
    all three rolls. Each round's evidence is the re-dispatched task's report, never the
    retest's; round 1's analysis in 1.7.5 roll 3 started after the second qa attempt.

    Bug caught: the rule reading anything but the real per-test identities. A signature
    built from invented rows can make any rule look right. These rounds burned 103 minutes
    (1.7.5 roll 3), terminated correctly (1.7.5 roll 6), and lost their termination when the
    per-test split made a renamed test a shift (1.6.5 roll 3)."""

    _REPLAYS = Path(__file__).resolve().parents[2] / "fixtures" / "roll_replays"
    _ROLL_3 = (
        "1-7-5-react-roll-3-qa-attempt-1-test_report.md",
        "1-7-5-react-roll-3-qa-attempt-2-test_report.md",
    )

    @classmethod
    def _qa_failure(cls, report: str, runner: str) -> TaskResult:
        from squadops.capabilities.handlers.test_runner import (
            RunTestsResult,
            failed_tests_pass_row,
            parse_pytest_failure_rows,
            parse_vitest_failure_text,
        )

        text = (cls._REPLAYS / report).read_text(encoding="utf-8")
        stdout = text.split("## stdout", 1)[1].split("```")[1]
        rows = (
            parse_vitest_failure_text(stdout)
            if runner == "vitest"
            else parse_pytest_failure_rows(stdout, [])
        )
        suite = RunTestsResult(
            executed=True, exit_code=1, runner=runner, suite_broken=False, test_failures=tuple(rows)
        )
        return TaskResult(
            task_id="task-qa-4",
            status="FAILED",
            outputs={
                "outcome_class": "semantic_failure",
                "validation_result": {"passed": False, "checks": [failed_tests_pass_row(suite)]},
            },
            error="suite failed",
        )

    @staticmethod
    def _runner():
        runner = TestProgressAwareTermination._runner()
        TestProgressAwareTermination._wire_steps(runner, "tighten_acceptance")
        return runner

    async def _play(
        self, runner, cycle, reports, test_runner, *, run_id="run_001", **extra
    ) -> None:
        state: dict = {}
        for attempt, report in enumerate(reports):
            await runner.run_correction_protocol(
                run_id=run_id,
                cycle=cycle,
                envelope=TestProgressAwareTermination._envelope(),
                result=self._qa_failure(report, test_runner),
                correction_attempts=attempt,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                signature_state=state,
                **extra,
                correction_budget=3,
            )

    @staticmethod
    def _terminations(runner) -> list[dict]:
        return [
            json.loads(call.args[1])
            for call in runner._artifact_vault.store.call_args_list
            if call.args[0].artifact_type == "correction_termination"
        ]

    @staticmethod
    def _titles(rendered: list[str]) -> list[str]:
        return sorted(r.rsplit(";test=", 1)[1] for r in rendered)

    async def test_roll_3_terminates_after_round_1_on_the_failures_it_carried(self, cycle):
        """cyc_89153929749f: the first qa attempt failed seven tests; the second failed the
        same seven and two more. The exact rule let it run two further rounds."""
        from squadops.execution.execution_errors import _ExecutionError

        runner = self._runner()
        with pytest.raises(_ExecutionError) as raised:
            await self._play(runner, cycle, self._ROLL_3, "vitest")

        assert str(raised.value).startswith(
            "plan_defect: correction terminated at round 1 — 7 failure(s) carried from round 0 "
            "without progress (0 cleared, 2 added), "
        )
        # SIP-0108 §4.1: the terminal round's analysis classified the failure it decided on.
        assert raised.value.terminal == RunTerminalDecision(
            kind=TerminalKind.CORRECTION_TERMINATED,
            termination_reason=CorrectionTerminationReason.PLAN_DEFECT,
            failure_classification="work_product",
            task_id="task-qa-4",
        )
        (record,) = self._terminations(runner)
        assert (record["first_seen_round"], record["terminal_round"]) == (0, 1)
        assert record["cleared_signature"] == []
        assert self._titles(record["added_signature"]) == [
            "RunsListView > renders a list of runs with title, datetime, location, and "
            "participant count",
            "RunsListView > shows empty state when no runs exist",
        ]
        assert len(record["repeated_signature"]) == 7
        # The three the issue named as failing in every attempt are among those carried.
        assert {
            "CreateRunView > displays a server error when the API rejects the create request",
            "CreateRunView > navigates to the runs list after a successful create",
            "RunDetailView > displays the duplicate-name error when join is rejected",
        } <= set(self._titles(record["repeated_signature"]))

    async def test_each_round_of_roll_3_is_recorded_as_its_evidence_classified_it(self, cycle):
        """SIP-0108 §4.2, entered at ``run_correction_protocol`` on roll 3's evidence. Bug
        caught: the correction-terminated attribution's contributors missing — a round's
        category and locus reached the analyzer and the log and no store."""
        from squadops.cycles.run_ledger import RunLedger
        from squadops.execution.execution_errors import _ExecutionError

        ledger = RunLedger()
        with pytest.raises(_ExecutionError, match="plan_defect"):
            await self._play(self._runner(), cycle, self._ROLL_3, "vitest", ledger=ledger)

        assert [
            (r.task_id, r.round_index, r.category, r.locus, r.failed_checks)
            for r in ledger.round_failures
        ] == [
            ("task-qa-4", 0, "executed_and_failed", "subject", ("tests_pass",)),
            ("task-qa-4", 1, "executed_and_failed", "subject", ("tests_pass",)),
        ]

    async def test_roll_6_exact_repeat_reads_as_it_did_live(self, cycle):
        """cyc_18aa25b4a57e, the control: the same two pytest tests failed on both rounds and
        the live rule terminated at round 1. The replayed record carries the signature the
        live log printed, and the message keeps its pre-#1501 wording."""
        from squadops.execution.execution_errors import _ExecutionError

        runner = self._runner()
        reports = (
            "1-7-5-react-roll-6-qa-attempt-1-test_report.md",
            "1-7-5-react-roll-6-qa-attempt-2-test_report.md",
        )
        with pytest.raises(_ExecutionError, match="failure signature repeated from round 0, "):
            await self._play(runner, cycle, reports, "pytest")

        (record,) = self._terminations(runner)
        live = "failed;suite_health=ran;runner=pytest;exit=1;test="
        assert record["repeated_signature"] == [
            f"tests_pass|tests/test_runs.py|{live}test_leave_run_removes_participant",
            f"tests_pass|tests/test_runs.py|{live}test_leave_run_unknown_name_rejected",
        ]
        assert (record["cleared_signature"], record["added_signature"]) == ([], [])

    async def test_each_runs_record_is_read_back_by_its_own_id(self, cycle, tmp_path):
        """Bug caught: the id made from the end of the task's id, which every run's suite task
        shares. The vault finds an artifact by id alone, so 84 of 92 stored records were read
        back as another run's, and the assessment read its reason from there."""
        from squadops.execution.execution_errors import _ExecutionError

        vault = FilesystemArtifactVault(base_dir=tmp_path)
        for run_id in ("run_001", "run_002"):
            runner = self._runner()
            runner._artifact_vault = vault
            with pytest.raises(_ExecutionError, match="plan_defect") as raised:
                await self._play(runner, cycle, self._ROLL_3, "vitest", run_id=run_id)

            (listed,) = await vault.list_artifacts(
                run_id=run_id, artifact_type="correction_termination"
            )
            assert listed.artifact_id in str(raised.value)

        records = await vault.list_artifacts(artifact_type="correction_termination")
        read = {(await vault.retrieve(r.artifact_id))[0].run_id for r in records}
        assert read == {"run_001", "run_002"}

    async def test_a_renamed_test_around_a_stable_core_still_terminates(self, cycle):
        """cyc_184b3a1d194e (1.6.5 roll 3): two tests raised the same TypeError both rounds
        while the re-authored suite renamed the third. It ended ``plan_defect`` at round 1
        on the aggregate signature; on the per-test signature it is a shift."""
        from squadops.execution.execution_errors import _ExecutionError

        runner = self._runner()
        reports = (
            "1-6-5-react-roll-3-round-0-test_report.md",
            "1-6-5-react-roll-3-round-1-test_report.md",
        )
        with pytest.raises(_ExecutionError, match="2 failure\\(s\\) carried from round 0"):
            await self._play(runner, cycle, reports, "pytest")

        (record,) = self._terminations(runner)
        assert self._titles(record["repeated_signature"]) == [
            "test_empty_participant_name_on_leave",
            "test_join_and_leave_run",
        ]
        assert self._titles(record["cleared_signature"]) == ["test_leave_unknown_participant"]
        assert self._titles(record["added_signature"]) == ["test_leave_unknown_name"]

    @pytest.mark.parametrize(
        ("reports", "extra"),
        [
            # Roll 3's attempts in reverse: nine failing, then seven of them. Real identities,
            # an order that never ran — the progress reading, which must not terminate.
            (tuple(reversed(_ROLL_3)), {}),
            # Round 0's repair refused and never applied: #1129 clears the round first.
            (_ROLL_3, {"refused_round": 0}),
        ],
        ids=["progress", "refused-previous-repair"],
    )
    async def test_progress_and_a_refused_round_never_terminate(self, cycle, reports, extra):
        from squadops.cycles.correction_signature import REPAIR_REFUSED_MARKER

        rejections = (
            {"repair_rejections": [f"correction attempt 0: {REPAIR_REFUSED_MARKER} (unverified)"]}
            if extra
            else {}
        )
        runner = self._runner()
        await self._play(runner, cycle, reports, "vitest", **rejections)  # no raise
        assert self._terminations(runner) == []


class TestRepairRejectionEvidence(TestCorrectionRunnerStandalone):
    """#870: the executor's rejected-repair record reaches this attempt's evidence."""

    async def test_prior_rejections_reach_failure_evidence(self, cycle):
        """Bug caught: a rejected repair leaving no trace — roll 12's follow-up
        round re-analyzed the task blind to the fact (and the named reason) that
        the previous repair had been rejected as non-compiling."""
        captured: list = []

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                captured.append(envelope)
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "continue",
                        "decision_rationale": "keep going",
                        "affected_task_types": [],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        rejections = [
            "correction attempt 2: repaired suite retest FAILED — Repaired suite "
            "still fails (exit 1) [frontend_build: frontend build failed (exit 1)]"
        ]

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=3,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            repair_rejections=rejections,
            correction_budget=3,
        )

        assert len(captured) == 1
        evidence = captured[0].inputs["failure_evidence"]
        assert evidence["prior_repair_rejections"] == rejections

    async def test_no_rejections_add_no_key(self, cycle):
        """Bug caught: an empty block rendering a bare authoritative header on
        every first-time correction."""
        captured: list = []

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                captured.append(envelope)
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "continue",
                        "decision_rationale": "keep going",
                        "affected_task_types": [],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="bad"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert len(captured) == 1
        assert "prior_repair_rejections" not in captured[0].inputs["failure_evidence"]


class TestOwnershipVeto:
    """#884: a repair step running under a foreign role must not receive the
    failed task's own artifacts. Roll 14 resumes #3/#4: the dev chain was
    handed eve's suite (rewrote it live-fetch, reversed #877) and 7 app files
    (its page rewrite shipped an undefined-variable compile break that blocked
    the verdict). The veto is table-derived from the own-artifact repair map.
    """

    def test_dev_step_loses_qa_owned_suite_but_keeps_app_files(self):
        from squadops.execution.correction_repair import _apply_ownership_veto

        target = [
            "__tests__/api_runs.test.ts",
            "app/api/runs/route.ts",
            "app/runs/new/page.tsx",
        ]
        result = _apply_ownership_veto(target, "qa.test", "dev", ["__tests__/api_runs.test.ts"])

        assert result == ["app/api/runs/route.ts", "app/runs/new/page.tsx"]

    def test_own_role_step_keeps_its_own_artifacts(self):
        from squadops.execution.correction_repair import _apply_ownership_veto

        target = ["__tests__/api_runs.test.ts"]
        result = _apply_ownership_veto(target, "qa.test", "qa", ["__tests__/api_runs.test.ts"])

        assert result == target

    def test_task_without_own_artifact_entry_is_untouched(self):
        """development.develop has no own-artifact table entry — its default
        chain already runs under the producing role, so the veto must no-op
        even when its own artifacts ride the target."""
        from squadops.execution.correction_repair import _apply_ownership_veto

        target = ["app/api/runs/route.ts", "lib/store_use.ts"]
        result = _apply_ownership_veto(
            target, "development.develop", "dev", ["app/api/runs/route.ts"]
        )

        assert result == target

    def test_veto_may_empty_the_target(self):
        """A dev-chain target consisting ONLY of qa-owned artifacts means the
        locus classifier missed an own-artifact case — the veto still holds
        the boundary (empty target) rather than handing the suite across."""
        from squadops.execution.correction_repair import _apply_ownership_veto

        result = _apply_ownership_veto(
            ["__tests__/api_runs.test.ts"], "qa.test", "dev", ["__tests__/api_runs.test.ts"]
        )

        assert result == []

    def test_owner_role_derives_from_the_own_artifact_table(self):
        from squadops.cycles.task_plan import own_artifact_role

        assert own_artifact_role("qa.test") == "qa"
        assert own_artifact_role("development.develop") is None


class TestOwnershipVetoWiring(TestCorrectionRunnerStandalone):
    """#884 wiring: the veto must reach the dispatched repair envelope — a
    veto computed but not wired leaves the dev chain holding the qa suite
    exactly as before (the mutation this class exists to kill)."""

    async def test_dev_repair_envelope_excludes_qa_owned_suite(self, cycle):
        import dataclasses as _dc

        captured: list = []

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                captured.append(envelope)
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"artifacts": [], "summary": "repaired"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        # The resume-#3/#4 shape: qa.test failed with NO own-artifact signal
        # (empty checks → UNKNOWN locus → dev chain), suite + implementation
        # source in the union via the same-language fallback.
        failed = _dc.replace(
            self._failed_envelope(),
            task_type="qa.test",
            inputs={
                "expected_artifacts": ["__tests__/api_runs.test.ts"],
                "implementation_artifacts": [
                    "app/api/runs/route.ts",
                    "app/runs/new/page.tsx",
                ],
            },
        )

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="suite failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert len(captured) == 1
        target = captured[0].inputs["expected_artifacts"]
        assert "__tests__/api_runs.test.ts" not in target
        assert "app/api/runs/route.ts" in target
        assert "app/runs/new/page.tsx" in target

    async def test_dev_repair_emission_of_qa_owned_suite_is_discarded(self, cycle):
        """#1014 flow half: the targeting veto edits the brief, but the failing
        suite is in the step's context as evidence and the model can rewrite
        what it can see — V38 slot 6's dev repairs emitted a full qa-suite
        rewrite on all three rounds and storage accepted it, so the retest
        graded the dev by his own tests. The emission veto must drop qa-owned
        files from what reaches ``repair_artifacts`` (→ overlay → retest →
        #389 re-store), while the app-file repairs pass through untouched."""
        import dataclasses as _dc

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "summary": "repaired",
                        "artifacts": [
                            {
                                "name": "app/api/runs/[run_id]/join/route.ts",
                                "content": "return new Response(body, { status: 201 })",
                                "type": "source",
                            },
                            # The #884-class overreach: a rewrite of the exact
                            # file the veto stripped from the brief.
                            {
                                "name": "__tests__/api_runs.test.ts",
                                "content": "// dev-authored suite",
                                "type": "source",
                            },
                            # Basename-pattern match outside __tests__/ — the
                            # invented-new-filename variant the narrow own-set
                            # rule would miss.
                            {
                                "name": "extra.test.ts",
                                "content": "// more dev-authored tests",
                                "type": "source",
                            },
                        ],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = self._make_runner(responder)
        failed = _dc.replace(
            self._failed_envelope(),
            task_type="qa.test",
            inputs={
                "expected_artifacts": ["__tests__/api_runs.test.ts"],
                "implementation_artifacts": ["app/api/runs/[run_id]/join/route.ts"],
                "resolved_config": {"development_profile": "nextjs_ts"},
            },
        )

        protocol_result = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="suite failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        names = [a["name"] for a in protocol_result.repair_artifacts]
        assert "app/api/runs/[run_id]/join/route.ts" in names
        assert "__tests__/api_runs.test.ts" not in names
        assert "extra.test.ts" not in names

    async def test_qa_own_artifact_repair_keeps_its_suite_emission(self):
        """#1014 non-regression: the veto is FOREIGN-role only. A qa-role
        own-artifact repair re-authoring its own suite (the #568 locus path)
        must pass through untouched — filtering it would make every qa-side
        suite repair a silent no-op."""
        from squadops.cycles.task_plan import own_artifact_role
        from squadops.execution.correction_repair import _apply_emission_ownership_veto

        owner = own_artifact_role("qa.test")
        assert owner is not None  # premise: qa.test declares an owner
        suite = [{"name": "__tests__/api_runs.test.ts", "content": "fixed", "type": "test"}]
        kept = _apply_emission_ownership_veto(
            suite,
            "qa.test",
            owner,
            ["__tests__/api_runs.test.ts"],
            ("*.test.ts",),
        )
        assert kept == suite

    async def test_emission_veto_passthrough_when_no_declared_owner(self):
        """#1014 scope guard: task types with no own-artifact owner are
        untouched, mirroring the targeting veto exactly — filtering there
        would silently drop legitimate repairs for every default-chain task."""
        from squadops.execution.correction_repair import _apply_emission_ownership_veto

        arts = [{"name": "__tests__/x.test.ts", "content": "t", "type": "test"}]
        kept = _apply_emission_ownership_veto(
            arts, "development.implement", "dev", [], ("*.test.ts",)
        )
        assert kept == arts


class TestEmptyRepairEmission:
    """#1053: a repair that emits nothing must not be billed as an attempt.

    Arm B of the 2026-08-23 pair (`cyc_d478dda745b9`) banked `repair_output.md` at ZERO
    bytes on two of its three rounds, under the handler's generic fallback name, while
    the lead's diagnosis stayed correct and stable across all three. Each empty file was
    counted, so `Max correction attempts (3) exhausted` described a loop that had
    actually tried once.
    """

    # Borrowed, not inherited: subclassing the standalone suite would re-run every one
    # of its tests under this class's name, which inflates the count and hides which
    # suite actually covers what.
    _make_runner = TestCorrectionRunnerStandalone._make_runner
    _failed_envelope = TestCorrectionRunnerStandalone._failed_envelope

    @staticmethod
    def _responder(artifacts):
        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type.endswith("correction_repair"):
                return TaskResult(
                    task_id=envelope.task_id, status="SUCCEEDED", outputs={"artifacts": artifacts}
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        return responder

    async def _run(self, cycle, artifacts):
        import dataclasses as _dc

        runner, _r, _v, _b = self._make_runner(self._responder(artifacts))
        return await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=_dc.replace(self._failed_envelope(), task_type="qa.test"),
            result=TaskResult(task_id="task_failed", status="FAILED", error="suite failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

    @pytest.mark.parametrize(
        ("form", "offered_scoped"),
        [
            ({"offered": {"backend/routes.py": 2}, "form": "none"}, True),
            ({"offered": {}, "form": "none"}, False),
            (None, None),
        ],
        ids=["offered-the-edit-form", "asked-for-whole-files", "no-form-recorded"],
    )
    async def test_an_empty_repair_says_which_form_it_was_offered(
        self, cycle, form, offered_scoped
    ):
        """#1911: a capped repair could not be split by its form, because an absent emission
        carried none. Bug caught: the form dropped between the repair's outputs and the round's
        result, or a repair that recorded no form read as one asked for whole files."""
        import dataclasses as _dc

        def responder(envelope):
            if envelope.task_type.endswith("correction_repair"):
                outputs = {"artifacts": [{"name": "repair_output.md", "content": ""}]}
                if form is not None:
                    outputs["revision_form"] = form
                return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=outputs)
            return self._responder([])(envelope)

        runner, _r, _v, _b = self._make_runner(responder)
        protocol = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=_dc.replace(self._failed_envelope(), task_type="qa.test"),
            result=TaskResult(task_id="task_failed", status="FAILED", error="suite failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert protocol.emission_empty is True
        assert protocol.empty_emission_offered_scoped is offered_scoped

    async def test_a_zero_byte_emission_is_flagged_empty(self, cycle):
        """The banked shape, exactly: one artifact, no content."""
        protocol = await self._run(cycle, [{"name": "repair_output.md", "content": ""}])
        assert protocol.emission_empty is True
        # #998: a pre-signature responder reports nothing to name; the field is honest.
        assert protocol.empty_emission_signatures == ()

    async def test_the_empty_emissions_signature_reaches_the_result_and_the_event(self, cycle):
        """#998: 'converged in 3 after two empty emissions' must also say WHICH nothing.
        The handler's marker rides the repair result; the protocol result and the
        CORRECTION_COMPLETED payload carry its signature."""
        import dataclasses as _dc

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type.endswith("correction_repair"):
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "artifacts": [{"name": "repair_output.md", "content": ""}],
                        "emission_failure": {
                            "reason": "no_fenced_blocks",
                            "response_chars": 0,
                            "completion_tokens": 8192,
                            "completion_cap": 8192,
                            "signature": "cap_exhausted",
                        },
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _r, _v, bus = self._make_runner(responder)
        protocol = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=_dc.replace(self._failed_envelope(), task_type="qa.test"),
            result=TaskResult(task_id="task_failed", status="FAILED", error="suite failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        assert protocol.emission_empty is True
        assert protocol.empty_emission_signatures == ("cap_exhausted",)
        completed = [
            c
            for c in bus.emit.call_args_list
            if c.args and c.args[0] == EventType.CORRECTION_COMPLETED
        ]
        assert completed, "CORRECTION_COMPLETED was not emitted"
        assert completed[-1].kwargs["payload"]["empty_emission_signatures"] == ["cap_exhausted"]

    async def test_whitespace_only_content_is_also_empty(self, cycle):
        """A file of newlines is not a repair. Judging on length rather than on content
        would let the same wasted round through under a slightly different emitter."""
        protocol = await self._run(cycle, [{"name": "repair_output.md", "content": "\n  \n"}])
        assert protocol.emission_empty is True

    async def test_a_real_emission_is_not_flagged(self, cycle):
        """The control. Flagging a genuine repair would refund rounds forever and the
        budget would stop bounding anything."""
        protocol = await self._run(
            cycle, [{"name": "app/api/runs/route.ts", "content": "export async function GET() {}"}]
        )
        assert protocol.emission_empty is False

    async def test_one_empty_file_beside_a_real_one_is_not_empty(self, cycle):
        """Judged on the emission as a whole: a repair that wrote a route and an empty
        note produced something to verify."""
        protocol = await self._run(
            cycle,
            [
                {"name": "notes.md", "content": ""},
                {"name": "app/api/runs/route.ts", "content": "export const x = 1"},
            ],
        )
        assert protocol.emission_empty is False

    async def test_a_path_with_no_repair_step_is_never_flagged(self, cycle):
        """A `continue` decision runs no repair and legitimately emits nothing. Marking
        it empty would refund an attempt that was never spent on a repair — the
        distinction `repair_steps_ran` exists for."""
        import dataclasses as _dc

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"correction_path": "continue", "decision_rationale": "proceed"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _r, _v, _b = self._make_runner(responder)
        protocol = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=_dc.replace(self._failed_envelope(), task_type="qa.test"),
            result=TaskResult(task_id="task_failed", status="FAILED", error="x"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        assert protocol.emission_empty is False


class TestSuiteProbeFailuresReachTheOwningSlot:
    """#1015 part A — the deterministic half, replayed from the 1.6.3 set's roll 4.

    The three reds failed the join probe INSIDE the suite (`app_contract` observation
    bound to `vc-probe-api-runs-join`), never as an HTTP probe row, so `_failed_probe_ids`
    returned nothing and the #688 chain never started. And on nextjs_ts the owners map was
    empty besides. Both fixed, the target must lead with the join route and withhold the
    language-wide surface the rounds were wasted on.
    """

    IMPL = [
        "app/api/runs/route.ts",
        "app/api/runs/[run_id]/route.ts",
        "app/api/runs/[run_id]/join/route.ts",
        "app/api/runs/[run_id]/leave/route.ts",
        "app/page.tsx",
        "app/runs/new/page.tsx",
        "app/runs/[run_id]/page.tsx",
    ]

    @staticmethod
    def _nextjs_inputs():
        from squadops.cycles.verification_contract import VerificationContract
        from squadops.stacks.scaffold_contract import emit_contract_dict
        from tests.unit.capabilities._stack_fixtures import manifest_for_stack

        contract = VerificationContract.from_dict(
            emit_contract_dict(manifest_for_stack("nextjs_ts"))
        )
        return {
            "expected_artifacts": ["__tests__/runs-api.test.ts", "__tests__/join-leave.test.ts"],
            "implementation_artifacts": list(TestSuiteProbeFailuresReachTheOwningSlot.IMPL),
            "contract_probes": [p.to_dict() for p in contract.behavioral.probes],
            "contract_endpoint_owners": contract.endpoint_owners(),
        }

    @staticmethod
    def _observation(failure_class, criterion_id):
        return {
            "file": "__tests__/scaffold/x.scaffold.test.ts",
            "slot_id": "slot-x",
            "failure_class": failure_class,
            "criterion_id": criterion_id,
            "owner": "dev",
            "route": "dev_repair",
        }

    def _evidence(self, *observations):
        return {
            "validation_result": {
                "passed": False,
                "checks": [{"check": "tests_pass", "status": "failed"}],
            },
            "scaffold_evidence": {
                "failure_classes": {"app_contract": 1},
                "observations": list(observations),
            },
        }

    def test_an_app_contract_observation_is_a_failed_probe(self):
        from squadops.execution.correction_repair import _failed_probe_ids

        ev = self._evidence(
            self._observation("app_contract", "vc-probe-api-runs-join"),
            self._observation("fill", ""),  # a fill-layer failure indicts no endpoint
            self._observation(
                "scaffold_invalid", "vc-probe-api-runs"
            ),  # generator layer: not a probe failure
            self._observation("app_contract", "vc-probe-api-runs-join"),  # duplicate, once
        )
        # A failed `tests_pass` row rides the list as before — it joins no owner and is
        # inert; the subject here is which OBSERVATIONS become probe ids.
        assert [i for i in _failed_probe_ids(ev) if i != "tests_pass"] == ["vc-probe-api-runs-join"]

    def test_http_probe_rows_still_lead_and_join_with_suite_observations(self):
        from squadops.execution.correction_repair import _failed_probe_ids

        ev = self._evidence(self._observation("app_contract", "vc-probe-api-runs-join"))
        ev["validation_result"]["checks"].append({"check": "vc-probe-api-runs", "status": "failed"})
        assert [i for i in _failed_probe_ids(ev) if i != "tests_pass"] == [
            "vc-probe-api-runs",
            "vc-probe-api-runs-join",
        ]

    def test_roll_4_replay_the_join_route_leads_and_the_language_surface_is_withheld(self):
        """Roll 4 (`cyc_a38814afc16d`), rounds 2–3: the decision named the join handler,
        the target listed all seven files, the repair emitted the create route. Now the
        target is the owning slot plus the failed task's own artifacts — nothing else."""
        from squadops.execution.correction_repair import _resolve_repair_target

        ev = self._evidence(self._observation("app_contract", "vc-probe-api-runs-join"))
        target, _, _ = _resolve_repair_target(ev, self._nextjs_inputs())
        assert target[0] == "app/api/runs/[run_id]/join/route.ts"
        assert "app/api/runs/route.ts" not in target
        assert not any(t.endswith("page.tsx") for t in target)
        assert set(target) == {
            "app/api/runs/[run_id]/join/route.ts",
            "__tests__/runs-api.test.ts",
            "__tests__/join-leave.test.ts",
        }

    def test_without_site_evidence_the_surface_is_what_it_was(self):
        """The narrowing withholds the fallback only when there is a site to narrow to.
        A suite-only failure with no probe echo still reaches the source under test
        through the #688 language fallback — package scoping matches nothing here."""
        from squadops.execution.correction_repair import _resolve_repair_target

        ev = {
            "validation_result": {
                "passed": False,
                "checks": [{"check": "tests_pass", "status": "failed"}],
            }
        }
        target, _, _ = _resolve_repair_target(ev, self._nextjs_inputs())
        assert set(self.IMPL) <= set(target)

    def test_drift_files_still_ride_beside_the_narrowed_target(self):
        """pf-21: a co-occurring interface drift names a real defect too; narrowing withholds
        only the no-evidence fallback, never named evidence."""
        from squadops.execution.correction_repair import _resolve_repair_target

        ev = self._evidence(self._observation("app_contract", "vc-probe-api-runs-join"))
        ev["interface_drift"] = [
            {
                "kind": "rename",
                "file": "app/api/runs/route.ts",
                "extra": [],
                "missing": [],
                "instruction": "x",
            }
        ]
        target, _, _ = _resolve_repair_target(ev, self._nextjs_inputs())
        assert target[:2] == ["app/api/runs/[run_id]/join/route.ts", "app/api/runs/route.ts"]
        assert "app/api/runs/[run_id]/leave/route.ts" not in target


class TestAnalyzerImplicatedFilesAreVerifiedBeforeUse:
    """#1015 part A, the analyzer's half, with #968's cheapest check in front of it.

    The analyzer may name the defect site as structured data. It is trusted only where
    the workspace agrees (the failed task's implementation/expected artifacts or a
    contract-owned slot), only when no deterministic site evidence exists, and it
    narrows the target exactly as a probe-owned slot does.
    """

    INPUTS = {
        "expected_artifacts": ["__tests__/runs-api.test.ts"],
        "implementation_artifacts": [
            "app/api/runs/route.ts",
            "app/api/runs/[run_id]/join/route.ts",
            "app/page.tsx",
        ],
    }
    SUITE_FAIL = {
        "validation_result": {
            "passed": False,
            "checks": [{"check": "tests_pass", "status": "failed"}],
        }
    }

    def test_a_verified_claim_narrows_the_target(self):
        from squadops.execution.correction_repair import _resolve_repair_target

        target, _, _ = _resolve_repair_target(
            self.SUITE_FAIL,
            dict(self.INPUTS),
            {"implicated_files": ["app/api/runs/[run_id]/join/route.ts"]},
        )
        assert target == ["app/api/runs/[run_id]/join/route.ts", "__tests__/runs-api.test.ts"]

    def test_an_unverifiable_claim_is_dropped_and_the_surface_is_what_it_was(self):
        """#968's shape: a confident path the workspace does not contain. It must not
        become the target — and its presence must not remove the fallback either."""
        from squadops.execution.correction_repair import (
            _resolve_repair_target,
            _verified_implicated_files,
        )

        analysis = {"implicated_files": ["lib/shadow_store.ts", "backend/routes.py"]}
        assert _verified_implicated_files(analysis, dict(self.INPUTS)) == []
        target, _, _ = _resolve_repair_target(self.SUITE_FAIL, dict(self.INPUTS), analysis)
        assert set(self.INPUTS["implementation_artifacts"]) <= set(target)

    def test_deterministic_site_evidence_outranks_the_analyzer(self):
        """A failing probe's owning slot is contract data; the analyzer's file is a claim.
        When both exist the slot wins and the claim is not consulted."""
        from squadops.execution.correction_repair import _resolve_repair_target

        inputs = {
            **self.INPUTS,
            "contract_probes": [
                {
                    "id": "vc-probe-api-runs-join",
                    "subject": "backend",
                    "request": {"method": "POST", "path": "/api/runs/{run_id}/join", "json": {}},
                    "expect": {"status": 200},
                }
            ],
            "contract_endpoint_owners": {
                "POST /api/runs/{run_id}/join": "app/api/runs/[run_id]/join/route.ts"
            },
        }
        ev = {
            **self.SUITE_FAIL,
            "scaffold_evidence": {
                "failure_classes": {"app_contract": 1},
                "observations": [
                    {
                        "file": "x",
                        "slot_id": "s",
                        "failure_class": "app_contract",
                        "criterion_id": "vc-probe-api-runs-join",
                        "owner": "dev",
                        "route": "dev_repair",
                    }
                ],
            },
        }
        target, _, _ = _resolve_repair_target(
            ev, inputs, {"implicated_files": ["app/api/runs/route.ts"]}
        )
        assert target[0] == "app/api/runs/[run_id]/join/route.ts"
        assert "app/api/runs/route.ts" not in target

    def test_the_analysis_reaches_the_resolver_through_the_locus_step(self):
        from squadops.execution.correction_repair import _locus_and_repair_target

        _, expected, _, _ = _locus_and_repair_target(
            "qa.test", self.SUITE_FAIL, dict(self.INPUTS), {"implicated_files": ["app/page.tsx"]}
        )
        assert expected[0] == "app/page.tsx"
        assert "app/api/runs/route.ts" not in expected

    def test_a_failing_assertion_goes_to_the_side_the_analysis_answers_is_wrong(self):
        """#1581, #3488: `tests_pass` exit 1 reads SUBJECT by default, so without an answer the dev
        is sent. Bug caught: the round went to the dev chain with the suite vetoed off, and the
        dev was dispatched to repair a routes.py it then (correctly) refused to touch."""
        from squadops.cycles.failure_evidence import FailureLocus
        from squadops.execution.correction_repair import _locus_and_repair_target

        row = {
            "check": "tests_pass",
            "status": "failed",
            "passed": False,
            "executed": True,
            "exit_code": 1,
            "suite_broken": None,
        }
        evidence = {"validation_result": {"passed": False, "checks": [row]}}
        inputs = {**self.INPUTS, "expected_artifacts": ["tests/test_runs.py"]}
        tests_wrong = {"wrong_side": "tests", "implicated_files": ["tests/test_runs.py"]}

        def route(task_type, analysis):
            return _locus_and_repair_target(task_type, evidence, inputs, analysis)[:2]

        assert route("qa.test", tests_wrong) == (FailureLocus.OWN_ARTIFACT, ["tests/test_runs.py"])
        # Controls: the application, or no answer, and the default stands.
        for analysis in (
            {"wrong_side": "application", "implicated_files": ["app/page.tsx"]},
            {"implicated_files": ["tests/test_runs.py"]},
        ):
            assert route("qa.test", analysis)[0] == FailureLocus.SUBJECT
        # A dev task's own assertion failure is never re-routed by this rule.
        assert route("development.develop", tests_wrong)[0] == FailureLocus.SUBJECT

    @pytest.mark.parametrize(
        "analysis", [None, {}, {"implicated_files": []}, {"implicated_files": None}]
    )
    def test_no_claim_changes_nothing(self, analysis):
        from squadops.execution.correction_repair import _resolve_repair_target

        with_claim, _, _ = _resolve_repair_target(self.SUITE_FAIL, dict(self.INPUTS), analysis)
        without, _, _ = _resolve_repair_target(self.SUITE_FAIL, dict(self.INPUTS))
        assert with_claim == without


class TestQaRepairReachesFills:
    """1.6.5 D (#970): an own-artifact qa repair of a scaffold-bound task targets the
    shell of the failing slot and receives the task's current shells.

    Bug caught: the own-artifact branch aims at ``expected_artifacts`` (the plan's
    declared additive file), so a failing FILL is structurally unreachable — roll 6 of
    the 1.6.4 set re-produced ``__tests__/runs.test.ts`` twice while every shell rendered
    "no fill received".
    """

    _SHELL = "__tests__/scaffold/vc-probe-api-runs-join.scaffold.test.ts"

    def _evidence(self, *, klass="fill"):
        return {
            "scaffold_evidence": {
                "failure_classes": {klass: 1},
                "observations": [
                    {
                        "file": self._SHELL,
                        "slot_id": "slot-vc-probe-api-runs-join",
                        "failure_class": klass,
                        "detail": "slot disposition filled: expected [] to have a length of 1",
                        "criterion_id": "vc-probe-api-runs-join" if klass != "fill" else "",
                        "line": 41,
                    }
                ],
            }
        }

    def _inputs(self, *, with_scaffold=True):
        inputs = {
            "expected_artifacts": ["__tests__/runs.test.ts"],
            "subtask_focus": "qa",
            "subtask_description": "author the suite",
        }
        if with_scaffold:
            inputs["verification_scaffold"] = {
                "manifest": {},
                "files": [{"name": self._SHELL, "content": "// pristine"}],
            }
        return inputs

    def test_fill_observations_are_read_per_file_and_slot(self):
        from squadops.execution.correction_repair import _fill_observations

        # #2664: the merged shell's line rides too, since the slot-subject gate reads the
        # failing assertion's subject at it.
        assert _fill_observations(self._evidence()) == [
            {
                "file": self._SHELL,
                "slot_id": "slot-vc-probe-api-runs-join",
                "detail": "slot disposition filled: expected [] to have a length of 1",
                "line": 41,
            }
        ]
        assert _fill_observations(self._evidence(klass="app_contract")) == []
        assert _fill_observations({}) == []

    def test_the_own_artifact_target_is_the_failing_slots_shell(self):
        from squadops.cycles.failure_evidence import FailureLocus
        from squadops.execution.correction_repair import _locus_and_repair_target

        locus, expected, focus, description = _locus_and_repair_target(
            "qa.test", self._evidence(), self._inputs()
        )
        assert locus == FailureLocus.OWN_ARTIFACT
        assert expected == [self._SHELL]
        assert (focus, description) == ("qa", "author the suite")

    def _evidence_with_cases(self, *files):
        """Fill observations plus a ``tests_pass`` row whose failing cases name ``files``."""
        evidence = self._evidence()
        evidence["validation_result"] = {
            "passed": False,
            "checks": [
                {
                    "check": "tests_pass",
                    "passed": False,
                    "failing_cases": [
                        {"file": f, "title": "joins a run", "message": "expected undefined to be 1"}
                        for f in files
                    ],
                }
            ],
        }
        return evidence

    def test_the_own_additive_suite_failing_beside_the_slots_is_a_target_too(self):
        """#1602: 1.8.0 deploy-F Next.js roll 1 — three fills and the qa's free-authored
        suite failed on one wrong assertion. Bug caught: the target was the shells alone,
        the re-fill cleared them, and the retest failed the suite's cases on the same line."""
        from squadops.execution.correction_repair import _locus_and_repair_target

        _, expected, _, _ = _locus_and_repair_target(
            "qa.test",
            self._evidence_with_cases(self._SHELL, "./__tests__/runs.test.ts"),
            self._inputs(),
        )
        assert expected == [self._SHELL, "__tests__/runs.test.ts"]

    def test_a_failing_case_in_a_file_the_task_does_not_own_is_not_a_target(self):
        """The app's route failing beside the fills is the app's; the qa repair is not aimed
        at it, and the shell stays the only target."""
        from squadops.execution.correction_repair import _locus_and_repair_target

        _, expected, _, _ = _locus_and_repair_target(
            "qa.test",
            self._evidence_with_cases(self._SHELL, "app/api/runs/[run_id]/join/route.ts"),
            self._inputs(),
        )
        assert expected == [self._SHELL]

    def test_without_the_scaffold_the_target_is_the_declared_file_as_before(self):
        from squadops.execution.correction_repair import _locus_and_repair_target

        _, expected, _, _ = _locus_and_repair_target(
            "qa.test", self._evidence(), self._inputs(with_scaffold=False)
        )
        assert expected == ["__tests__/runs.test.ts"]

    def test_an_app_contract_failure_never_takes_the_qa_branch(self):
        from squadops.cycles.failure_evidence import FailureLocus
        from squadops.execution.correction_repair import _locus_and_repair_target

        locus, expected, _, _ = _locus_and_repair_target(
            "qa.test", self._evidence(klass="app_contract"), self._inputs()
        )
        assert locus == FailureLocus.SUBJECT
        assert self._SHELL not in expected

    def test_the_qa_repair_receives_the_current_shells_and_the_failing_slots(self):
        from squadops.execution.correction_repair import _qa_scaffold_repair_inputs

        failed_result = MagicMock()
        failed_result.outputs = {
            "artifacts": [
                {"name": self._SHELL, "content": "// merged, with fills", "type": "test"},
                {"name": "__tests__/runs.test.ts", "content": "// additive", "type": "test"},
                {"name": "test_report.md", "content": "r", "type": "test_report"},
            ]
        }
        out = _qa_scaffold_repair_inputs("qa", self._inputs(), failed_result, self._evidence())
        assert out["verification_scaffold"]["files"] == [
            {"name": self._SHELL, "content": "// pristine"}
        ]
        assert out["verification_scaffold"]["current_files"] == [
            {"name": self._SHELL, "content": "// merged, with fills"}
        ]
        assert [s["slot_id"] for s in out["repair_slots"]] == ["slot-vc-probe-api-runs-join"]

    @pytest.mark.parametrize(
        "role, with_scaffold",
        [("dev", True), ("qa", False)],
        ids=["foreign-role", "no-scaffold"],
    )
    def test_presence_keyed_nothing_otherwise(self, role, with_scaffold):
        from squadops.execution.correction_repair import _qa_scaffold_repair_inputs

        out = _qa_scaffold_repair_inputs(
            role, self._inputs(with_scaffold=with_scaffold), MagicMock(outputs={}), self._evidence()
        )
        assert out == {}


class TestOwnArtifactNeverNarrows:
    """#1120: a dev-role repair of a qa-side failure must not be handed an empty target.

    Replays the 1.6.5 stack #1 shakeout (cyc_3cde35fa5204): a free-authored frontend
    suite fails with no probe and no drift; the analyzer implicates the suite file itself.
    Before this, that file narrowed the target, the #884 veto removed it, and the dev
    repair emitted nothing on every round.
    """

    INPUTS = {
        "expected_artifacts": ["frontend/src/__tests__/runs.test.jsx"],
        "implementation_artifacts": [
            "backend/routes.py",
            "frontend/src/views/RunsListView.jsx",
            "frontend/src/views/CreateRunView.jsx",
            "frontend/src/views/RunDetailView.jsx",
        ],
    }
    SUITE_FAIL = {
        "validation_result": {
            "passed": False,
            "checks": [{"check": "tests_pass", "status": "failed"}],
        }
    }

    def test_the_own_artifact_rides_but_does_not_narrow(self):
        from squadops.execution.correction_repair import (
            _apply_ownership_veto,
            _resolve_repair_target,
        )

        target, _, _ = _resolve_repair_target(
            self.SUITE_FAIL,
            dict(self.INPUTS),
            {"implicated_files": ["frontend/src/__tests__/runs.test.jsx"]},
        )
        # the package-scoped surface is back: the frontend views under test
        assert {
            "frontend/src/views/RunsListView.jsx",
            "frontend/src/views/CreateRunView.jsx",
            "frontend/src/views/RunDetailView.jsx",
        } <= set(target)
        assert "backend/routes.py" not in target  # package scoping still bounds the radius
        assert "frontend/src/__tests__/runs.test.jsx" in target  # pf-21: it still rides
        # and after the dev-role veto the target is NOT empty — the exact failure
        dev_target = _apply_ownership_veto(
            target, "qa.test", "dev", self.INPUTS["expected_artifacts"]
        )
        assert dev_target and "frontend/src/__tests__/runs.test.jsx" not in dev_target

    def test_a_foreign_implicated_file_still_narrows(self):
        """The #1015-A analyzer half is untouched where it belongs: a claim on a file
        someone else owns narrows exactly as before."""
        from squadops.execution.correction_repair import _resolve_repair_target

        target, _, _ = _resolve_repair_target(
            self.SUITE_FAIL,
            dict(self.INPUTS),
            {"implicated_files": ["frontend/src/views/RunDetailView.jsx"]},
        )
        assert target == [
            "frontend/src/views/RunDetailView.jsx",
            "frontend/src/__tests__/runs.test.jsx",
        ]

    def test_own_and_foreign_together_narrow_on_the_foreign_file_only(self):
        from squadops.execution.correction_repair import _resolve_repair_target

        target, _, _ = _resolve_repair_target(
            self.SUITE_FAIL,
            dict(self.INPUTS),
            {
                "implicated_files": [
                    "frontend/src/__tests__/runs.test.jsx",
                    "frontend/src/views/RunsListView.jsx",
                ]
            },
        )
        assert target == [
            "frontend/src/views/RunsListView.jsx",
            "frontend/src/__tests__/runs.test.jsx",
        ]


class TestQaOwnedDefectRouting:
    """#1130: the repair router targets the suite the runner says raised in its own frame.
    Replayed from 1.6.5 roll 3's stored report through the real row builder and the real
    stack predicate; the 1.6.6 roll-6 report (the app raised) is the control."""

    _REPLAYS = Path(__file__).resolve().parents[2] / "fixtures" / "roll_replays"

    def _evidence_from_report(self, report_name: str, *, probe_failed: bool):
        from squadops.capabilities.handlers.test_runner import (
            RunTestsResult,
            failed_tests_pass_row,
            parse_pytest_failure_rows,
            suite_defects,
        )
        from squadops.stacks.scaffold import is_qa_test_path_for_stack

        text = (self._REPLAYS / report_name).read_text(encoding="utf-8")
        stdout = text.split("## stdout", 1)[1].split("```")[1]
        rows = parse_pytest_failure_rows(stdout, ["backend/tests/test_runs.py"])
        result = RunTestsResult(
            executed=True,
            exit_code=1,
            runner="pytest",
            suite_broken=False,
            test_failures=tuple(rows),
            suite_defects=tuple(suite_defects(rows, [], "pytest")),
        )
        checks = [
            failed_tests_pass_row(
                result,
                qa_owned=lambda p: is_qa_test_path_for_stack(p, "fullstack_fastapi_react"),
            )
        ]
        if probe_failed:
            # Roll 3 ALSO had a real app defect the same round (two probes got 422).
            checks.append(
                {
                    "check": "probe",
                    "criterion_id": "vc-probe-runs-participants",
                    "passed": False,
                    "status": "failed",
                }
            )
        return {"validation_result": {"passed": False, "checks": checks}}

    _failed_inputs = {
        "expected_artifacts": [
            "backend/tests/test_runs.py",
            "frontend/src/tests/App.test.jsx",
        ],
        "subtask_focus": "Backend and frontend suites",
        "subtask_description": "Free-authored suites for the React stack.",
        "resolved_config": {"development_profile": "fullstack_fastapi_react"},
    }

    def test_roll_3_routes_to_the_qa_repair_targeting_only_the_defective_suite(self, caplog):
        from squadops.cycles.failure_evidence import FailureLocus
        from squadops.cycles.task_plan import QA_TEST_REPAIR_STEPS, repair_steps_for
        from squadops.execution.correction_repair import _locus_and_repair_target

        evidence = self._evidence_from_report(
            "1-6-5-react-roll-3-round-0-test_report.md", probe_failed=True
        )
        with caplog.at_level("INFO", logger="squadops.execution.correction_repair"):
            locus, target, focus, description = _locus_and_repair_target(
                "qa.test",
                evidence,
                self._failed_inputs,
                {"implicated_files": ["backend/routes.py"]},
            )

        assert locus == FailureLocus.OWN_ARTIFACT
        # The frontend suite was not the defect and is not re-authored.
        assert target == ["backend/tests/test_runs.py"]
        assert (focus, description) == (
            "Backend and frontend suites",
            "Free-authored suites for the React stack.",
        )
        assert repair_steps_for("qa.test", locus) == QA_TEST_REPAIR_STEPS
        routed = [r.message for r in caplog.records if "qa_owned_routed" in r.message]
        assert len(routed) == 1
        assert "backend/tests/test_runs.py raised TypeError in its own frame" in routed[0]
        assert "test_join_and_leave_run:69" in routed[0]

    def test_roll_6s_app_frame_failure_stays_on_the_dev_chain(self):
        from squadops.cycles.failure_evidence import FailureLocus
        from squadops.cycles.task_plan import REPAIR_TASK_STEPS, repair_steps_for
        from squadops.execution.correction_repair import _locus_and_repair_target

        evidence = self._evidence_from_report(
            "1-6-6-react-roll-6-round-0-test_report.md", probe_failed=False
        )
        locus, target, _, _ = _locus_and_repair_target(
            "qa.test", evidence, self._failed_inputs, None
        )

        assert locus == FailureLocus.SUBJECT
        assert target != ["backend/tests/test_runs.py"]
        assert repair_steps_for("qa.test", locus) == REPAIR_TASK_STEPS

    def test_a_defect_file_outside_the_expected_artifacts_is_still_the_target(self):
        """The stamped file names the artifact; when the plan's expected list does not
        carry it (a suite the author added), the defect file itself is the target."""
        from squadops.cycles.failure_evidence import FailureLocus
        from squadops.execution.correction_repair import _locus_and_repair_target

        evidence = self._evidence_from_report(
            "1-6-5-react-roll-3-round-0-test_report.md", probe_failed=False
        )
        inputs = {**self._failed_inputs, "expected_artifacts": ["backend/tests/test_api.py"]}

        locus, target, _, _ = _locus_and_repair_target("qa.test", evidence, inputs, None)

        assert locus == FailureLocus.OWN_ARTIFACT
        assert target == ["backend/tests/test_runs.py"]


class TestAbsentAnchorRouting:
    """#1123 (2): the repair target is the suite that asserted an undeclared anchor."""

    def test_the_suite_is_the_target_and_the_readout_line_is_logged(self, caplog):
        from squadops.cycles.failure_evidence import FailureLocus
        from squadops.execution.correction_repair import _locus_and_repair_target

        evidence = {
            "validation_result": {
                "passed": False,
                "checks": [
                    {
                        "check": "acceptance:dom_anchor_queries",
                        "passed": True,
                        "status": "passed",
                        "actual": {"unknown_anchors": ["invented-anchor"]},
                    },
                    {
                        "check": "tests_pass",
                        "executed": True,
                        "exit_code": 1,
                        "passed": False,
                        "failing_cases": [
                            {
                                "file": "frontend/src/tests/runs.test.jsx",
                                "title": "RunListView > shows rows",
                                "line": None,
                                "message": 'Unable to find an element by: [data-testid="invented-anchor"]',
                            }
                        ],
                    },
                ],
            }
        }
        inputs = {
            "expected_artifacts": [
                "backend/tests/test_runs.py",
                "frontend/src/tests/runs.test.jsx",
            ],
            "subtask_focus": "suites",
            "subtask_description": "d",
        }
        with caplog.at_level("INFO", logger="squadops.execution.correction_repair"):
            locus, target, _, _ = _locus_and_repair_target("qa.test", evidence, inputs, None)

        assert locus == FailureLocus.OWN_ARTIFACT
        assert target == ["frontend/src/tests/runs.test.jsx"]
        routed = [r.message for r in caplog.records if "absent_anchor_routed" in r.message]
        assert len(routed) == 1
        assert "invented-anchor" in routed[0]


class TestRepairCarriesTheDispatchedWorkspace(TestCorrectionRunnerStandalone):
    """#1229 on the live seam: the repair envelope carries the failed task's typed-acceptance
    workspace when the envelope the protocol is handed carries it. The 1.7.1 Next.js
    shakeout (cyc_3ac86805439f) handed the protocol the BASE envelope — no workspace — and
    the repair's own build check skipped for want of a frontend; this pins the runner's
    half, the executor test pins which envelope it is handed."""

    def _failed_dev_envelope(self, workspace):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_dev_failed",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="development.develop",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": ["app/api/runs/route.ts"],
                "subtask_focus": "runs route",
                "subtask_description": "the runs route fill",
                "acceptance_criteria": [],
                "resolved_config": {
                    "development_profile": "nextjs_ts",
                    "build_profile": "nextjs_ts",
                },
                "acceptance_workspace_files": workspace,
                "workspace_revision_id": "rev-diag",
            },
            metadata={"role": "dev"},
        )

    @staticmethod
    def _responder(captured):
        def responder(envelope):
            captured.append(envelope)
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"classification": "work_product", "analysis_summary": "type error"},
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "fix the cast",
                        "affected_task_types": ["development.develop"],
                    },
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={
                    "artifacts": [
                        {
                            "name": "app/api/runs/route.ts",
                            "content": "export async function GET() { return Response.json([]) }\n",
                            "media_type": "text/typescript",
                            "type": "source",
                        }
                    ]
                },
            )

        return responder

    async def test_the_repair_envelope_carries_the_workspace_the_failed_envelope_carried(self):
        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._responder(captured))
        workspace = {"package.json": "{}", "lib/store.ts": "export const TABLES = {}"}
        envelope = self._failed_dev_envelope(workspace)
        failed = TaskResult(
            task_id=envelope.task_id,
            status="FAILED",
            error="acceptance:frontend_compiles failed",
            outputs={
                "validation_result": {
                    "passed": False,
                    "checks": [
                        {
                            "check": "acceptance:frontend_compiles",
                            "status": "failed",
                            "passed": False,
                            "params": {"file": "app/api/runs/route.ts"},
                        }
                    ],
                },
                "artifacts": [],
            },
        )

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=Cycle(
                cycle_id="cyc_001",
                project_id="hello_squad",
                created_at=NOW,
                created_by="system",
                prd_ref="prd_123",
                squad_profile_id="full",
                squad_profile_snapshot_ref="sha256:abc",
                task_flow_policy=TaskFlowPolicy(mode="sequential"),
                build_strategy="fresh",
                applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
            ),
            envelope=envelope,
            result=failed,
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        repairs = [e for e in captured if e.task_type == "development.correction_repair"]
        assert len(repairs) == 1
        assert repairs[0].inputs["acceptance_workspace_files"] == workspace
        assert repairs[0].inputs["workspace_revision_id"] == "rev-diag"


class TestTheProtocolResultCarriesTheRepairsRows(TestCorrectionRunnerStandalone):
    """#1256: rule B's rows ride the protocol result to the executor's verifier. The 1.7.1
    React shakeout (cyc_c6db3ffc1f4e) had neo report ``rows=10 executed=10`` on both dev
    repairs while runtime-api logged ``agent_rows=0`` — the executor read the rows off the
    FAILED task's result, and the protocol returned only the repair's files."""

    _ROWS = {
        "environment": "agent:dev",
        "workspace_revision_id": "rev-diag",
        "checks": [
            {
                "check": "acceptance:frontend_compiles",
                "status": "failed",
                "severity": "error",
                "params": {"file": "app/api/runs/route.ts"},
                "reason": "tsc: TS2322",
            }
        ],
    }

    def _failed_dev_envelope_1256(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_dev_failed",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="development.develop",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": ["app/api/runs/route.ts"],
                "subtask_focus": "runs route",
                "subtask_description": "the runs route fill",
                "acceptance_criteria": [],
                "resolved_config": {
                    "development_profile": "nextjs_ts",
                    "build_profile": "nextjs_ts",
                },
            },
            metadata={"role": "dev"},
        )

    def _responder(self, with_rows: bool):
        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"classification": "work_product", "analysis_summary": "type error"},
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "fix the cast",
                        "affected_task_types": ["development.develop"],
                    },
                )
            outputs = {
                "artifacts": [
                    {
                        "name": "app/api/runs/route.ts",
                        "content": "export async function GET() { return Response.json([]) }\n",
                        "media_type": "text/typescript",
                        "type": "source",
                    }
                ]
            }
            if with_rows:
                outputs["repair_typed_checks"] = self._ROWS
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=outputs)

        return responder

    async def _run(self, with_rows: bool):
        runner, _registry, _vault, _bus = self._make_runner(self._responder(with_rows))
        envelope = self._failed_dev_envelope_1256()
        failed = TaskResult(
            task_id=envelope.task_id,
            status="FAILED",
            error="acceptance:frontend_compiles failed",
            outputs={"validation_result": {"passed": False, "checks": []}, "artifacts": []},
        )
        return await runner.run_correction_protocol(
            run_id="run_001",
            cycle=Cycle(
                cycle_id="cyc_001",
                project_id="hello_squad",
                created_at=NOW,
                created_by="system",
                prd_ref="prd_123",
                squad_profile_id="full",
                squad_profile_snapshot_ref="sha256:abc",
                task_flow_policy=TaskFlowPolicy(mode="sequential"),
                build_strategy="fresh",
                applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
            ),
            envelope=envelope,
            result=failed,
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

    async def test_the_repair_steps_rows_ride_the_protocol_result(self):
        protocol = await self._run(with_rows=True)
        assert protocol.correction_path == "patch"
        assert [a["name"] for a in protocol.repair_artifacts] == ["app/api/runs/route.ts"]
        assert protocol.repair_typed_checks == (self._ROWS,)

    async def test_a_step_that_banked_no_rows_contributes_nothing(self):
        protocol = await self._run(with_rows=False)
        assert protocol.correction_path == "patch"
        assert protocol.repair_typed_checks == ()


class TestTheRepairEnvelopeCarriesTheFailedTasksFiles(TestCorrectionRunnerStandalone):
    """#1264: the failed task's own emitted files ride its repair envelope, so the repair
    evaluates the failed task's criteria on the tree the verifier overlays."""

    def _failed_qa_envelope_1264(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_qa_failed",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": ["backend/tests/test_runs.py"],
                "implementation_artifacts": ["backend/routes.py"],
                "subtask_focus": "runs suite",
                "subtask_description": "the runs suite",
                "acceptance_criteria": [],
                "resolved_config": {"build_profile": "fullstack_fastapi_react"},
            },
            metadata={"role": "qa"},
        )

    @staticmethod
    def _responder_1264(captured):
        def responder(envelope):
            captured.append(envelope)
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "classification": "work_product",
                        "analysis_summary": "router paths",
                        "implicated_files": ["backend/routes.py"],
                    },
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "prefix the paths",
                        "affected_task_types": ["development.develop"],
                    },
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={
                    "artifacts": [
                        {
                            "name": "backend/routes.py",
                            "content": "router = None\n",
                            "media_type": "text/x-python",
                            "type": "source",
                        }
                    ]
                },
            )

        return responder

    async def test_the_failed_qa_suite_rides_the_dev_repair_envelope(self):
        from squadops.capabilities.context_assembly import REPAIR_FAILED_ARTIFACTS_KEY

        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._responder_1264(captured))
        envelope = self._failed_qa_envelope_1264()
        suite = {"name": "backend/tests/test_runs.py", "content": "def test_create_run(): ...\n"}
        failed = TaskResult(
            task_id=envelope.task_id,
            status="FAILED",
            error="tests failed (exit code 4)",
            outputs={
                "validation_result": {"passed": False, "checks": []},
                "artifacts": [suite, {"name": "test_report.md", "content": "exit 4"}],
                "test_result": {"exit_code": 4, "passed": False},
            },
        )
        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=Cycle(
                cycle_id="cyc_001",
                project_id="hello_squad",
                created_at=NOW,
                created_by="system",
                prd_ref="prd_123",
                squad_profile_id="full",
                squad_profile_snapshot_ref="sha256:abc",
                task_flow_policy=TaskFlowPolicy(mode="sequential"),
                build_strategy="fresh",
                applied_defaults={"correction_steps": ["analyze", "decide", "repair"]},
            ),
            envelope=envelope,
            result=failed,
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        repairs = [e for e in captured if e.task_type.endswith("correction_repair")]
        assert len(repairs) == 1
        assert repairs[0].inputs[REPAIR_FAILED_ARTIFACTS_KEY] == [
            suite,
            {"name": "test_report.md", "content": "exit 4"},
        ]


class TestRepairBriefReadout(TestCorrectionRunnerStandalone):
    """#1276: the repair-brief line says which result the brief was built from.

    The 1.7.1 R4 readout was a bare list of case counts, and a `0` in it is two different
    facts: the failed result carried no behavioural evidence (correct), or it carried cases
    and the round was re-briefed from a refunded repair's empty emission (#1273). The
    record could not tell them apart. Entry point is ``run_correction_protocol`` — the call
    the live cycle makes — so this proves the wiring, not the formatter. The evidence is
    1.6.5 roll 3's stored report, replayed through the real row builder.
    """

    _REPLAYS = Path(__file__).resolve().parents[2] / "fixtures" / "roll_replays"

    def _qa_envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_001-m005-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": ["backend/tests/test_runs.py"],
                "subtask_focus": "Backend runs API pytest suite",
                "subtask_description": "Comprehensive pytest test file.",
                "resolved_config": {"development_profile": "fullstack_fastapi_react"},
            },
            metadata={"role": "qa"},
        )

    @staticmethod
    def _responder(envelope):
        if envelope.task_type == "data.analyze_failure":
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={"classification": "work_product", "analysis_summary": "suite raised"},
            )
        if envelope.task_type == "governance.correction_decision":
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={
                    "correction_path": "patch",
                    "decision_rationale": "re-author",
                    "affected_task_types": ["qa.test"],
                },
            )
        return TaskResult(
            task_id=envelope.task_id,
            status="SUCCEEDED",
            outputs={
                "artifacts": [
                    {
                        "name": "backend/tests/test_runs.py",
                        "content": "def test_ok(client):\n    assert True\n",
                        "media_type": "text/x-python",
                        "type": "test",
                    }
                ]
            },
        )

    def _suite_raised_evidence(self):
        """The 1.6.5 roll-3 report: three cases die at the suite's own call site."""
        from squadops.capabilities.handlers.test_runner import (
            RunTestsResult,
            failed_tests_pass_row,
            parse_pytest_failure_rows,
            suite_defects,
        )
        from squadops.stacks.scaffold import is_qa_test_path_for_stack

        text = (self._REPLAYS / "1-6-5-react-roll-3-round-0-test_report.md").read_text(
            encoding="utf-8"
        )
        stdout = text.split("## stdout", 1)[1].split("```")[1]
        rows = parse_pytest_failure_rows(stdout, ["backend/tests/test_runs.py"])
        result = RunTestsResult(
            executed=True,
            exit_code=1,
            runner="pytest",
            suite_broken=False,
            test_failures=tuple(rows),
            suite_defects=tuple(suite_defects(rows, [], "pytest")),
        )
        row = failed_tests_pass_row(
            result,
            qa_owned=lambda path: is_qa_test_path_for_stack(path, "fullstack_fastapi_react"),
        )
        return {"validation_result": {"passed": False, "checks": [row]}}, row

    async def _brief_lines(self, cycle, caplog, outputs):
        import logging

        runner, _registry, _vault, _bus = self._make_runner(self._responder)
        with caplog.at_level(logging.INFO, logger="squadops.execution.correction_repair"):
            await runner.run_correction_protocol(
                run_id="run_001",
                cycle=cycle,
                envelope=self._qa_envelope(),
                result=TaskResult(
                    task_id="task-run_001-m005-qa.test",
                    status="FAILED",
                    error="suite failed",
                    outputs=outputs,
                ),
                correction_attempts=0,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                correction_budget=3,
            )
        return [m for m in caplog.messages if "correction_repair_brief:" in m]

    async def test_the_brief_names_the_result_its_cases_came_from(self, cycle, caplog):
        evidence, row = self._suite_raised_evidence()
        lines = await self._brief_lines(cycle, caplog, evidence)
        assert len(lines) == 1
        assert f"carries {len(row['failing_cases'])} failing case(s)" in lines[0]
        assert "from=task-run_001-m005-qa.test" in lines[0]
        assert "tests_pass_rows=1" in lines[0]

    async def test_a_zero_case_brief_says_the_result_had_no_tests_pass_row(self, cycle, caplog):
        """The honest zero: an emission failure has no behavioural evidence to carry, so
        ``tests_pass_rows=0`` tells it apart from #1273's re-brief off a refunded round."""
        lines = await self._brief_lines(
            cycle,
            caplog,
            {
                "emission_failure": {
                    "reason": "no_fenced_blocks",
                    "response_chars": 148,
                    "expected_artifacts": ["backend/tests/test_runs.py"],
                }
            },
        )
        assert len(lines) == 1
        assert "carries 0 failing case(s)" in lines[0]
        assert "tests_pass_rows=0" in lines[0]


class TestVitestOwnFrameRoutesToTheQaRepair(TestCorrectionRunnerStandalone):
    """#1270 / 1.7.1 R2: a vitest failure raised in the qa-owned suite's own frame
    dispatches `qa.test_repair`, not a dev repair the ownership veto then empties.

    Entry point is `run_correction_protocol` — the call the live cycle makes — so this
    proves the routing, not the classifier. The evidence is roll 4's own machine report
    (`tests/fixtures/roll_replays/1-7-1-react-roll-4-vitest-report.json`), built through
    the real row parser, the real own-frame classifier and the real row builder.

    What the roll did instead: `correction_repair_target: … ownership veto (#884) — qa-owned
    frontend/src/__tests__/runs.test.jsx removed from dev-role repair target`, then
    `development.correction_repair` twice, then green by a third re-dispatch.
    """

    _REPLAYS = Path(__file__).resolve().parents[2] / "fixtures" / "roll_replays"
    _SUITE = "frontend/src/__tests__/runs.test.jsx"

    def _roll_4_evidence(self):
        from squadops.capabilities.handlers.test_runner import (
            RunTestsResult,
            failed_tests_pass_row,
            parse_vitest_failure_rows,
            suite_defects,
        )
        from squadops.stacks.scaffold import is_qa_test_path_for_stack

        report = json.loads(
            (self._REPLAYS / "1-7-1-react-roll-4-vitest-report.json").read_text(encoding="utf-8")
        )
        handed_in = ["frontend/src/__tests__/harness.test.jsx", self._SUITE]
        rows = parse_vitest_failure_rows(report, "/tmp/roll4ws", handed_in)
        result = RunTestsResult(
            executed=True,
            exit_code=1,
            runner="vitest",
            suite_broken=False,
            test_failures=tuple(rows),
            suite_defects=tuple(suite_defects(rows, [], "vitest")),
        )
        row = failed_tests_pass_row(
            result,
            qa_owned=lambda path: is_qa_test_path_for_stack(path, "fullstack_fastapi_react"),
        )
        return {"validation_result": {"passed": False, "checks": [row]}}

    def _qa_envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_83e54c78-m006-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": [self._SUITE],
                "subtask_focus": "Frontend RTL suite",
                "subtask_description": "React Testing Library suite for the three views.",
                "resolved_config": {"development_profile": "fullstack_fastapi_react"},
            },
            metadata={"role": "qa"},
        )

    @staticmethod
    def _responder(captured):
        def responder(envelope):
            captured.append(envelope)
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "classification": "work_product",
                        "analysis_summary": "the suite's own call site raised",
                        # What the roll's analyzer said: only the qa file is implicated.
                        "implicated_files": ["frontend/src/__tests__/runs.test.jsx"],
                    },
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "re-author the suite",
                        "affected_task_types": ["qa.test"],
                    },
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={
                    "artifacts": [
                        {
                            "name": "frontend/src/__tests__/runs.test.jsx",
                            "content": "import userEvent from '@testing-library/user-event'\n",
                            "media_type": "text/jsx",
                            "type": "test",
                        }
                    ]
                },
            )

        return responder

    async def test_the_repair_goes_to_the_qa_role_that_wrote_the_suite(self, cycle):
        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._responder(captured))

        await runner.run_correction_protocol(
            run_id="run_83e54c78dea8",
            cycle=cycle,
            envelope=self._qa_envelope(),
            result=TaskResult(
                task_id="task-run_83e54c78-m006-qa.test",
                status="FAILED",
                error="3 failed",
                outputs=self._roll_4_evidence(),
            ),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        repairs = [e.task_type for e in captured if "repair" in e.task_type]
        assert repairs == ["qa.test_repair"], f"dispatched {repairs}"
        repair = next(e for e in captured if e.task_type == "qa.test_repair")
        assert repair.inputs["expected_artifacts"] == [self._SUITE]
        assert repair.metadata["role"] == "qa"


class TestTheAnalysissAnswerSendsAFailedSuiteToTheWrongSide(TestCorrectionRunnerStandalone):
    """#3488: a suite ran and failed. The analysis answers whether the tests or the application is
    wrong, and that side's author is sent.

    Entry point is `run_correction_protocol`, the call the live cycle makes, with the real analysis
    step on its real templates behind the dispatch: only the model's answers are scripted. The
    decision labels the round `data`, the analyst's own role. #1581's rule read that label, and 23
    stored rounds whose analysis listed only the suite's files went to the developer on it.
    """

    _SUITE, _ROUTES = "tests/test_runs.py", "backend/routes.py"

    def _failed(self):
        from squadops.tasks.models import TaskEnvelope

        case = {"title": "test_join_twice", "file": self._SUITE, "line": 161}
        row = {
            "check": "tests_pass",
            "status": "failed",
            "passed": False,
            "executed": True,
            "exit_code": 1,
            "suite_broken": False,
            "failing_cases": [{**case, "message": "KeyError: 'participants'"}],
        }
        task_id = "task-run_f2515033-m005-qa.test"
        envelope = TaskEnvelope(
            task_id=task_id,
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": [self._SUITE],
                "subtask_focus": "Integration tests for core API behaviour",
                "subtask_description": "pytest suite over the five endpoints.",
                "resolved_config": {"development_profile": "fullstack_fastapi_react"},
                "implementation_artifacts": [self._ROUTES],
            },
            metadata={"role": "qa"},
        )
        artifact = {"name": self._SUITE, "content": "def test_join_twice(): ...", "type": "test"}
        result = TaskResult(
            task_id=task_id,
            status="FAILED",
            error="tests failed (exit code 1)",
            outputs={
                "validation_result": {"passed": False, "checks": [row]},
                "artifacts": [{**artifact, "media_type": "text/x-python"}],
            },
        )
        return envelope, result

    async def _round(self, cycle, side, implicated):
        """The analysis's prompt, and the repairs the round dispatched."""
        from squadops.capabilities.handlers.impl.analyze_failure import DataAnalyzeFailureHandler
        from tests.unit.capabilities._analysis_step import analysis_context

        sent: list = []
        dispatched: list = []
        answer = {
            "classification": "work_product",
            "analysis_summary": "The test reads participants off a 409 error body.",
            "contributing_factors": ["the join is refused with duplicate_name"],
            "implicated_files": implicated,
            "wrong_side": side,
        }
        decision = {"correction_path": "patch", "decision_rationale": "r"}
        outputs = {
            "governance.correction_decision": {**decision, "affected_task_types": ["data"]},
            "qa.test_repair": {"artifacts": []},
            "development.correction_repair": {"artifacts": []},
        }

        class _Dispatcher:
            async def dispatch_task(self, envelope, run_id, **_kwargs):
                dispatched.append(envelope)
                if envelope.task_type == "data.analyze_failure":
                    step = await DataAnalyzeFailureHandler().handle(
                        analysis_context(sent, answer), envelope.inputs
                    )
                    assert step.success, step.error
                    produced = step.outputs
                else:
                    produced = outputs[envelope.task_type]
                return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=produced)

            async def create_task_run_if_enabled(self, _flow_run_id, _envelope):
                return None

        runner, *_ = self._make_runner(lambda envelope: None)
        runner._task_dispatcher = _Dispatcher()
        envelope, result = self._failed()
        await runner.run_correction_protocol(
            run_id="run_f25150339ac3",
            cycle=cycle,
            envelope=envelope,
            result=result,
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        repairs = [e for e in dispatched if "repair" in e.task_type]
        return sent[0][-1].content, repairs

    @pytest.mark.parametrize(
        ("side", "implicated", "repair", "role"),
        [
            ("tests", _SUITE, "qa.test_repair", "qa"),
            ("application", _ROUTES, "development.correction_repair", "dev"),
            ("undetermined", _SUITE, "development.correction_repair", "dev"),
        ],
    )
    async def test_the_answer_chooses_who_repairs_and_what(
        self, cycle, side, implicated, repair, role
    ):
        """Bugs caught: the question never asked of a live failure; the answer lost between the
        step and the route; or a repair aimed at the other side's file."""
        prompt, repairs = await self._round(cycle, side, [implicated])

        assert "## Which side is wrong" in prompt
        assert [(e.task_type, e.metadata["role"]) for e in repairs] == [(repair, role)]
        aimed = repairs[0].inputs["expected_artifacts"]
        assert aimed == ([self._SUITE] if side == "tests" else [self._ROUTES])


class TestProseOnlyRepairIsRefunded(TestCorrectionRunnerStandalone):
    """#1273: a repair that returns prose and no file has emitted nothing to verify.

    Next.js roll 1 (`cyc_9be98128f0e9`): the re-taken repair returned 149 characters of
    intent. The extractor's fallback wrapped it as `repair_output.md` — a non-empty
    artifact — so the refund rule counted it as content, the round was spent rather than
    re-taken, and the loop terminated as `unverifiable` for a file that was never written.

    Entry point is `run_correction_protocol`, the call the executor makes; the assertion is
    on `emission_empty`, which is what the executor's refund reads.
    """

    def _envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_737ba4e8-m006-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": ["__tests__/runs.test.ts"],
                "subtask_focus": "the runs suite",
                "resolved_config": {"development_profile": "nextjs_ts"},
            },
            metadata={"role": "qa"},
        )

    def _responder(self, repair_outputs):
        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"classification": "work_product", "analysis_summary": "no file"},
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "re-author",
                        "affected_task_types": ["qa.test"],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=repair_outputs)

        return responder

    async def _emission_empty(self, cycle, repair_outputs):
        runner, _registry, _vault, _bus = self._make_runner(self._responder(repair_outputs))
        protocol = await runner.run_correction_protocol(
            run_id="run_737ba4e8e1e7",
            cycle=cycle,
            envelope=self._envelope(),
            result=TaskResult(
                task_id="task-run_737ba4e8-m006-qa.test",
                status="FAILED",
                error="No valid fenced code blocks found",
                # The roll's own re-take shape: the qa task emitted nothing, so the
                # failure is its OWN artifact and the repair runs under the qa role.
                outputs={
                    "emission_failure": {
                        "reason": "no_fenced_blocks",
                        "response_chars": 172,
                        "expected_artifacts": ["__tests__/runs.test.ts"],
                    }
                },
            ),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        return protocol.emission_empty

    async def test_a_prose_only_repair_emits_nothing_and_is_refunded(self, cycle):
        from squadops.capabilities.handlers.impl.repair_handlers import (
            _artifacts_from_fenced_blocks,
        )

        # Built through the real extractor, so the test cannot pass on a hand-made shape
        # the handler would never produce.
        artifacts = _artifacts_from_fenced_blocks(
            "I'll verify the actual view and store interfaces before writing the test.",
            "repair_output.md",
        )
        assert [a["name"] for a in artifacts] == ["repair_output.md"]
        assert await self._emission_empty(cycle, {"artifacts": artifacts}) is True

    async def test_a_repair_that_writes_the_file_is_not_refunded(self, cycle):
        """The control: a real emission is content, and spending the round is correct."""
        from squadops.capabilities.handlers.impl.repair_handlers import (
            _artifacts_from_fenced_blocks,
        )

        artifacts = _artifacts_from_fenced_blocks(
            "Fixed:\n\n```typescript:__tests__/runs.test.ts\nit('works', () => {})\n```\n",
            "repair_output.md",
        )
        assert [a["name"] for a in artifacts] == ["__tests__/runs.test.ts"]
        assert await self._emission_empty(cycle, {"artifacts": artifacts}) is False

    async def test_an_empty_file_is_still_no_emission(self, cycle):
        """#1053's original case must keep working: a zero-byte file is still nothing."""
        empty = [{"name": "__tests__/runs.test.ts", "content": "", "type": "test"}]
        assert await self._emission_empty(cycle, {"artifacts": empty}) is True


class TestTheAnalyzersProseIsCheckedBeforeTheDecisionInheritsIt:
    """#968: nothing checked the analyzer's factual claims about source, and the
    correction decision inherited them verbatim.

    SIP-0104 P6 roll 6 produced three false claims in one roll. Round 1's — that the
    handlers "declare a local shadow store array instead of importing the scaffold-frozen
    store module" — was carried into the decision word for word, which then instructed the
    squad to "correct the store imports" that line 3 of the named file already had right.
    The subject then oscillated app → tests → app on identical evidence and the roll
    exhausted its budget rejecting an application that works.

    `_verified_implicated_files` already refutes the structured half. The prose half — the
    half the decision inherits — travelled unchecked. The cheap mechanical question is the
    one the issue asks for: a claim about source has to be about source that exists.
    """

    _INPUTS = {"implementation_artifacts": ["backend/routes.py", "backend/tests/test_runs.py"]}

    def _refute(self, analysis, inputs=None):
        from squadops.execution.correction_runner import refuted_source_claims

        return refuted_source_claims(analysis, self._INPUTS if inputs is None else inputs)

    def test_the_refutation_names_the_decision_step_it_is_told_to(self, caplog):
        """#1600's review: a reader can only correlate a refutation to the decision it was
        told to if the line names that step.

        Bug this catches: emitting only the FAILED task id, which every round of a run shares
        in substance but not identity — so a reader joining on the run matches one round's
        refutation to another round's decision, and A1 false-greens across rounds. The
        decision step's id is the round's own, and it is the id the stored artifact carries.
        """
        import logging
        from types import SimpleNamespace

        from squadops.execution.correction_runner import _attach_refuted_claims

        corr_inputs: dict = {}
        envelope = SimpleNamespace(task_id="task-run_abc-m003-qa.test", inputs=self._INPUTS)
        analysis = {
            "analysis_summary": "The router in backend/__squadops_injected_fault__.py is absent."
        }

        with caplog.at_level(logging.WARNING):
            _attach_refuted_claims(
                corr_inputs,
                analysis,
                envelope,
                "corr-run_abc-00-governance.correction_decision",
            )

        assert corr_inputs["refuted_source_claims"]
        assert "decision_task=corr-run_abc-00-governance.correction_decision" in caplog.text
        # The failed task stays on the line unchanged: it is what the claim was ABOUT.
        assert "task=task-run_abc-m003-qa.test" in caplog.text

    def test_a_claim_about_a_file_the_workspace_lacks_is_refuted_with_its_sentence(self):
        """The sentence rides along so the decision can be told what was refuted, not
        merely how many claims were."""
        refuted = self._refute(
            {
                "analysis_summary": (
                    "The handlers in backend/__squadops_injected_fault__.py declare a local "
                    "shadow store array. The suite in backend/tests/test_runs.py then fails."
                )
            }
        )
        assert [e["path"] for e in refuted] == ["backend/__squadops_injected_fault__.py"]
        assert "shadow store array" in refuted[0]["claim"]
        assert "test_runs.py" not in refuted[0]["claim"]

    def test_contributing_factors_are_checked_too(self):
        """The decision reads the whole analysis, so half a check is a check that can be
        walked around by putting the claim in the other field."""
        refuted = self._refute(
            {
                "analysis_summary": "Something failed.",
                "contributing_factors": ["backend/ghost.py was never wired into the router."],
            }
        )
        assert [e["path"] for e in refuted] == ["backend/ghost.py"]

    def test_a_sound_analysis_refutes_nothing(self):
        """The control. Refuting a true claim would teach the decision to distrust
        accurate analysis, which is worse than the defect."""
        assert (
            self._refute(
                {
                    "analysis_summary": "backend/routes.py returns 200 where the contract "
                    "says 404.",
                    "contributing_factors": ["backend/tests/test_runs.py asserts the code."],
                }
            )
            == []
        )

    def test_a_file_named_by_basename_alone_is_not_refuted(self):
        """Analyses legitimately write `routes.py` for `backend/routes.py`. Refuting that
        would flood a correct analysis with contradictions."""
        assert self._refute({"analysis_summary": "See backend/sub/routes.py for the cause."}) == []

    def test_without_known_files_nothing_is_refuted(self):
        """A missing input must not indict a whole analysis — that is the opposite of the
        failure this guards."""
        analysis = {"analysis_summary": "backend/ghost.py is the cause."}
        assert self._refute(analysis, inputs={}) == []

    def test_prose_without_any_path_is_left_alone(self):
        assert self._refute({"analysis_summary": "The route handler returns the wrong code."}) == []

    def test_a_claim_about_a_frozen_scaffold_file_stands_and_a_ghost_beside_it_does_not(self):
        """#2155. The rebuild 5 nextjs pair's analyzer said, correctly, that the routes did not
        use ``lib/errors.ts``'s ``errorResponse``. The refutation told the decision that the
        file did not exist, in both rounds, because the scaffold seeds it and no task lists it.
        Bug caught: a true claim about a frozen file refuted."""
        from squadops.execution.correction_runner import refuted_source_claims

        analysis = {
            "analysis_summary": "The routes throw instead of using lib/errors.ts errorResponse.",
            "contributing_factors": ["app/api/runs/ghost.ts never answers."],
        }
        inputs = {"implementation_artifacts": ["app/api/runs/route.ts"]}

        refuted = refuted_source_claims(analysis, inputs, frozenset({"lib/errors.ts"}))

        assert [e["path"] for e in refuted] == ["app/api/runs/ghost.ts"]

    def test_frozen_paths_alone_do_not_switch_the_refutation_on(self):
        """The frozen set widens what is known; it never stands in for an envelope that knew
        nothing, which still refutes nothing."""
        from squadops.execution.correction_runner import refuted_source_claims

        analysis = {"analysis_summary": "backend/ghost.py is the cause."}
        assert refuted_source_claims(analysis, {}, frozenset({"lib/errors.ts"})) == []

    async def test_the_decision_is_not_told_a_frozen_file_is_missing(self, cycle):
        """#2155's wiring, entered at ``run_correction_protocol`` with a nextjs interface
        manifest, so the run's bound record is the one a live run builds. The decision's
        envelope carries the refutation of the ghost path the analyzer named, and none of
        ``lib/errors.ts``, which the scaffold froze into the workspace."""
        from squadops.tasks.models import TaskEnvelope
        from tests.unit.capabilities._stack_fixtures import manifest_for_stack

        dispatched: dict[str, dict] = {}

        def responder(envelope):
            dispatched[envelope.task_type] = dict(envelope.inputs)
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "classification": "work_product",
                        "analysis_summary": (
                            "The routes throw instead of using lib/errors.ts errorResponse. "
                            "And app/api/runs/ghost.ts never answers."
                        ),
                    },
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={"correction_path": "continue", "decision_rationale": "r"},
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _registry, _vault, _bus = TestCorrectionRunnerStandalone()._make_runner(responder)
        failed = TaskEnvelope(
            task_id="task_failed",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="group_run",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={"implementation_artifacts": ["app/api/runs/route.ts"]},
            metadata={"role": "qa"},
        )

        await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="10 failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
            interface_manifest=manifest_for_stack("nextjs_ts"),
        )

        refuted = dispatched["governance.correction_decision"]["refuted_source_claims"]
        assert [e["path"] for e in refuted] == ["app/api/runs/ghost.ts"]


class TestAnApplicationAnswerOverridesTheGenericOwnArtifactRead:
    """#1054's routing half, at `_locus_and_repair_target`: a suite that didn't load reads as its
    author's fault, and arm A of the 2026-08-23 pair rewrote one suite three times while the
    application's shadow store survived.

    Only the GENERIC own-artifact branch can be overridden. Every branch above it carries specific
    machine evidence naming the suite as the defect site — a fill observation, a qa-owned
    exception frame, an undeclared anchor — and those stay exactly where the test-gaming guard put
    them, because the answer is a model's (#968).
    """

    _SUITE = "__tests__/api_runs.test.ts"
    _DIDNT_LOAD = {"check": "tests_pass", "passed": False, "executed": True, "suite_broken": True}

    def _route(self, analysis, evidence=None):
        from squadops.cycles.task_plan import repair_steps_for
        from squadops.execution.correction_repair import _locus_and_repair_target

        evidence = evidence or {"validation_result": {"checks": [self._DIDNT_LOAD]}}
        locus, expected, _focus, _desc = _locus_and_repair_target(
            "qa.test", evidence, {"expected_artifacts": [self._SUITE]}, analysis
        )
        return [task_type for task_type, _role in repair_steps_for("qa.test", locus)], expected

    def test_the_developer_is_sent_when_the_application_is_what_didnt_load(self):
        """The LOCUS is what routes — `repair_steps_for` reads it to choose the role — so the
        assertion is on the dispatched step, not on the target."""
        steps, _ = self._route({"wrong_side": "application"})

        assert steps == ["development.correction_repair"]

    @pytest.mark.parametrize(
        "analysis",
        [
            None,
            {"implicated_files": [_SUITE]},
            {"wrong_side": "undetermined"},
            {"wrong_side": "tests"},
        ],
        ids=["no analysis", "no answer", "undetermined", "tests"],
    )
    def test_any_other_answer_leaves_the_suite_with_its_author(self, analysis):
        """Bug caught: silence read as a dispute. The rule before #3488 took the decision's label
        `data` for one, and sent a suite that never loaded to the developer (run_a5710c50)."""
        assert self._route(analysis) == (["qa.test_repair"], [self._SUITE])

    def test_a_task_that_emitted_nothing_is_not_disputable(self):
        """Caught by the pre-S2 correction-context golden, which is why it exists.

        A zero-extraction failure is an own-artifact read on a HARD machine signal: the
        task produced no artifact at all, and no answer about the application makes that
        less true. Disputing it sent a `qa.test` re-emission to the dev chain, where the
        ownership veto emptied the target and logged "the locus classifier missed an
        own-artifact case". Only the `tests_pass`-row signal is disputable."""
        evidence = {
            "emission_failure": {"reason": "no_fenced_blocks", "response_chars": 0},
            "validation_result": {"checks": []},
        }

        steps, expected = self._route({"wrong_side": "application"}, evidence)

        assert (steps, expected) == (["qa.test_repair"], [self._SUITE])


class TestLoopFactsReachTheRunLedger:
    """SIP-0108 §4.1: the refunded rounds and the correction movement sequence join the run
    summary. Both lived only in logs, which a projection may not read and a rebuild erases."""

    async def test_every_rounds_movement_is_recorded_including_the_terminal_one(self, cycle):
        """Entry point: ``run_correction_protocol``, as the executor calls it. Bug caught: the
        movement recorded after the termination check — the round a chain terminated on,
        the one that explains the termination, would never reach the sequence."""
        from squadops.cycles.run_ledger import RunLedger
        from squadops.execution.execution_errors import _ExecutionError

        harness = TestProgressAwareTermination
        runner = harness._runner()
        harness._wire_steps(runner, "tighten_acceptance")
        ledger = RunLedger()
        state: dict = {}

        await harness._run_round(harness(), runner, cycle, state, 0, ledger=ledger)
        with pytest.raises(_ExecutionError, match="plan_defect"):
            await harness._run_round(harness(), runner, cycle, state, 1, ledger=ledger)

        assert [(m.task_id, m.round_index, m.movement) for m in ledger.movements] == [
            ("task-qa-4", 0, "new"),
            ("task-qa-4", 1, "repeat"),
        ]

    @pytest.mark.parametrize(("already_refunded", "recorded"), [(0, 1), (2, 0)])
    async def test_a_granted_refund_is_recorded_with_its_signatures_and_a_spent_one_is_not(
        self, executor, cycle, already_refunded, recorded
    ):
        """Entry point: ``_route_correction_path``, where the refund is granted. Bug caught:
        recording the empty emission rather than the refund — once the allowance is spent the
        round is billed, and a record that said "refunded" would misstate the budget."""
        from squadops.cycles.run_ledger import RunLedger
        from squadops.execution.correction_runner import CorrectionProtocolResult
        from squadops.execution.dispatched_flow_executor import _CorrectionRound
        from squadops.tasks.models import TaskResult

        ledger = RunLedger()
        protocol = CorrectionProtocolResult(
            correction_path="continue",
            emission_empty=True,
            empty_emission_signatures=("cap_exhausted",),
            empty_emission_offered_scoped=True,
        )
        await executor._route_correction_path(
            _CorrectionRound(protocol=protocol, attempt=1, max_attempts=2),
            TaskResult(task_id="task-qa-4", status="FAILED", error="suite failed"),
            TestProgressAwareTermination._envelope(),
            "run_001",
            cycle=cycle,
            correction_counter={"n": 1, "empty_refunds": already_refunded},
            patched_result_holder=None,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            budget_guard=None,
            interface_manifest=None,
            repair_rejection_carry=None,
            bound_record=None,
            compliance_counter=None,
            ledger=ledger,
        )
        assert [
            (r.task_id, r.round_index, r.reason, r.signatures) for r in ledger.refunded_rounds
        ] == ([("task-qa-4", 1, "empty_repair_emission", ("cap_exhausted",))] if recorded else [])
        # SIP-0108 §4.1: the empty repair itself is recorded either way — a spent round's
        # emptiness is as much a coordination fact as a refunded one's.
        assert [
            (a.task_id, a.round_index, a.attempt, a.signatures, a.offered_scoped)
            for a in ledger.absent_emissions
        ] == [("task-qa-4", 1, None, ("cap_exhausted",), True)]

    async def test_finalization_persists_the_ledgers_loop_facts(self, run):
        """Entry point: ``RunCompletion.finalize`` with the run's ledger — the row carries
        what the ledger holds, beside the usage."""
        from squadops.cycles.llm_usage import RunUsage
        from squadops.cycles.run_ledger import RunLedger
        from squadops.cycles.run_loop_summary import (
            AbsentEmission,
            MovementRecord,
            RefundedRound,
            RoundFailure,
            RunFacts,
        )
        from squadops.cycles.task_times import TaskTimes
        from squadops.execution.run_completion import RunCompletion

        registry = AsyncMock()
        registry.get_run = AsyncMock(return_value=run)
        vault = AsyncMock()
        vault.store = AsyncMock(side_effect=lambda ref, content: ref)
        ledger = RunLedger()
        ledger.record_refunded_round(RefundedRound("t", 0, "empty_repair_emission", ("empty",)))
        ledger.record_movement(MovementRecord("t", 0, "new"))
        ledger.record_round_failure(RoundFailure("t", 0, "executed_and_failed", "subject"))
        ledger.record_absent_emission(AbsentEmission("t", ("empty",), attempt=1))
        usage = RunUsage(by_task_type={}, tasks_reported=0, tasks_unreported=())
        facts = RunFacts(usage=usage, task_times=TaskTimes.of([]))

        await RunCompletion(cycle_registry=registry, artifact_vault=vault).finalize(
            "cyc_001", "run_001", RunStatus.COMPLETED, None, None, ledger=ledger, facts=facts
        )

        _, summary = registry.record_run_loop_summary.await_args.args
        assert summary.refunded_rounds == ledger.refunded_rounds
        assert summary.movements == ledger.movements
        assert summary.round_failures == ledger.round_failures
        assert summary.absent_emissions == ledger.absent_emissions


class TestRefusedAnchoredRepairIsSpent:
    """SIP-0107 §22, at ``run_correction_protocol``: a repair whose anchored edits were refused
    on its retry too emitted a repair that failed — the round is spent, never refunded."""

    _make_runner = TestCorrectionRunnerStandalone._make_runner
    _failed_envelope = TestCorrectionRunnerStandalone._failed_envelope

    @pytest.mark.parametrize(
        "reason", ["anchored_edit_refused", "whole_file_refused"], ids=["edits", "whole-file"]
    )
    async def test_the_refusal_is_not_an_empty_emission(self, cycle, reason):
        """Bug caught: #1053's refund handing the round back — a model that keeps missing its
        anchor, or (SIP-0107 §46s, the flip) keeps re-emitting an offered file whole, would
        repair forever on the refund allowance."""
        import dataclasses as _dc

        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type.endswith("correction_repair"):
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "artifacts": [],
                        "emission_failure": {"reason": reason},
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        runner, _r, _v, _b = self._make_runner(responder)
        protocol = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=_dc.replace(self._failed_envelope(), task_type="development.develop"),
            result=TaskResult(task_id="task_failed", status="FAILED", error="route failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

        assert protocol.emission_empty is False


class TestAnEmptyRepairRoundIsNotVerified:
    """#1589: the refund branch of `_route_correction_path` fell through to patch acceptance
    with an empty artifact list. On the 1.8.0 own-frame diagnostic (cyc_eee9b62e6a4f) the
    unchanged tree passed the failed task's typed rows, the unrepaired suite was retested,
    and the record carried a PASSED verification for a round that produced nothing."""

    def _route(self, executor, cycle, protocol, *, already_refunded=0, carry=None):
        from squadops.execution.dispatched_flow_executor import _CorrectionRound
        from squadops.tasks.models import TaskResult

        return executor._route_correction_path(
            _CorrectionRound(protocol=protocol, attempt=1, max_attempts=2),
            TaskResult(task_id="task-qa-4", status="FAILED", error="suite failed"),
            TestProgressAwareTermination._envelope(),
            "run_001",
            cycle=cycle,
            correction_counter={"n": 1, "empty_refunds": already_refunded},
            patched_result_holder=None,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            budget_guard=None,
            interface_manifest=None,
            repair_rejection_carry=carry,
            bound_record=None,
            compliance_counter=None,
        )

    @pytest.mark.parametrize("already_refunded", [0, 2], ids=["refunded", "allowance spent"])
    async def test_an_empty_patch_round_skips_acceptance_and_tells_the_next_attempt(
        self, executor, cycle, already_refunded
    ):
        """Entry point: `_route_correction_path`. Bug caught: `_try_accept_patch` awaited on
        an empty artifact list — a verification and a retest of the unrepaired tree."""
        from unittest.mock import AsyncMock

        from squadops.execution.correction_runner import CorrectionProtocolResult

        executor._try_accept_patch = AsyncMock(return_value="accept_patch")
        carry: dict = {}
        action = await self._route(
            executor,
            cycle,
            CorrectionProtocolResult(
                correction_path="patch",
                emission_empty=True,
                empty_emission_signatures=("cap_exhausted",),
            ),
            already_refunded=already_refunded,
            carry=carry,
        )
        assert action == "continue"
        executor._try_accept_patch.assert_not_awaited()
        assert carry == {
            TestProgressAwareTermination._envelope().task_id: [
                "correction attempt 1: the repair emitted no content (cap_exhausted) — "
                "nothing was applied, verified or retested"
            ]
        }
        # #1658: the entry the executor writes is the one the terminal reads as "nothing was
        # applied", so the next round's repeat is not counted against a repair that never ran.
        from squadops.cycles.correction_signature import repair_not_applied_in_round

        entries = carry[TestProgressAwareTermination._envelope().task_id]
        assert repair_not_applied_in_round(entries, 1) is True

    async def test_a_patch_that_carries_content_is_still_verified(self, executor, cycle):
        """The control: the same route with content goes to acceptance and returns its answer."""
        from unittest.mock import AsyncMock

        from squadops.execution.correction_runner import CorrectionProtocolResult

        executor._try_accept_patch = AsyncMock(return_value="accept_patch")
        action = await self._route(
            executor,
            cycle,
            CorrectionProtocolResult(
                correction_path="patch",
                repair_artifacts=[
                    {"name": "tests/test_runs.py", "content": "def test_x():\n    pass\n"}
                ],
            ),
        )
        assert action == "accept_patch"
        executor._try_accept_patch.assert_awaited_once()


class TestARepairWriteAuthorizationDroppedIsSpent:
    """#2521: a repair whose every file write authorization dropped emitted files its grant
    excludes — refused, not absent. On the Next.js shakeout (cyc_0df8d7215ef2) such a repair was
    refunded as empty three times and re-taken unchanged, and each analysis read the framework's
    discard as the model emitting nothing."""

    _make_runner = TestCorrectionRunnerStandalone._make_runner
    _failed_envelope = TestCorrectionRunnerStandalone._failed_envelope

    @staticmethod
    def _decision_then_repair(repair_artifacts):
        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "summary": "repaired",
                        "artifacts": [dict(a) for a in repair_artifacts],
                    },
                )
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        return responder

    _STORE = {"name": "lib/store.ts", "content": "export const store = {};\n", "type": "source"}
    _ROUTE = {"name": "app/api/runs/route.ts", "content": "export async function GET() {}\n"}
    _SUITE = {"name": "__tests__/api_runs.test.ts", "content": "it('x', () => {});\n"}

    @pytest.mark.parametrize(
        ("failed_task_type", "bound", "emitted", "dropped", "kept"),
        [
            (
                "development.develop",
                True,
                [_STORE],
                [("lib/store.ts", "frozen_path_emission")],
                [],
            ),
            (
                "qa.test",
                False,
                [_SUITE],
                [("__tests__/api_runs.test.ts", "own_artifact_veto")],
                [],
            ),
            # The control: a dropped file beside a kept one is a repair to verify as any.
            ("development.develop", True, [_STORE, _ROUTE], [], ["app/api/runs/route.ts"]),
        ],
        ids=["frozen-path", "foreign-role-veto", "one-file-kept"],
    )
    async def test_a_round_whose_files_were_all_dropped_is_not_an_empty_emission(
        self, cycle, failed_task_type, bound, emitted, dropped, kept
    ):
        """Entry point: `run_correction_protocol`, with the run's real Next.js bound record, so
        the drop is the enforcement the live cycle runs. Bug caught: `emission_empty` True for
        a repair that emitted files, so the executor refunds it and re-takes it unchanged."""
        from squadops.execution.correction_repair import OWNERSHIP_DROPPED_KEY
        from tests.unit.capabilities._stack_fixtures import manifest_for_stack

        runner, _r, _v, bus = self._make_runner(self._decision_then_repair(emitted))
        failed = dataclasses.replace(
            self._failed_envelope(),
            task_type=failed_task_type,
            inputs={
                "expected_artifacts": ["__tests__/api_runs.test.ts"],
                "resolved_config": {"development_profile": "nextjs_ts"},
            },
        )
        prior_outputs: dict = {}
        protocol = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=failed,
            result=TaskResult(task_id="task_failed", status="FAILED", error="failed"),
            correction_attempts=0,
            prior_outputs=prior_outputs,
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
            interface_manifest=manifest_for_stack("nextjs_ts") if bound else None,
        )

        assert protocol.emission_empty is False
        assert protocol.repair_dropped == tuple(
            {"path": path, "producer_task_type": "development.correction_repair", "reason": why}
            for path, why in dropped
        )
        assert [a["name"] for a in protocol.repair_artifacts] == kept
        [completed] = [
            c.kwargs["payload"]
            for c in bus.emit.call_args_list
            if c.args and c.args[0] == EventType.CORRECTION_COMPLETED
        ]
        assert completed["repair_dropped"] == [path for path, _ in dropped]
        # The drop is the round's evidence, not context for the steps after it.
        assert all(OWNERSHIP_DROPPED_KEY not in v for v in prior_outputs.values())

    async def test_the_round_is_spent_and_the_next_one_told_what_was_dropped(self, executor, cycle):
        """Entry point: `_route_correction_path`. Bug caught: the refund re-taking the round with
        the attempt handed back, or the dropped round reaching patch acceptance as an empty
        repair, and the next round told nothing about the grant that excluded its files."""
        from squadops.cycles.correction_signature import repair_not_applied_in_round
        from squadops.execution.correction_runner import CorrectionProtocolResult
        from squadops.execution.dispatched_flow_executor import _CorrectionRound

        executor._try_accept_patch = AsyncMock(return_value="accept_patch")
        envelope = TestProgressAwareTermination._envelope()
        counter = {"n": 1, "empty_refunds": 0}
        carry: dict = {}
        action = await executor._route_correction_path(
            _CorrectionRound(
                protocol=CorrectionProtocolResult(
                    correction_path="patch",
                    repair_dropped=(
                        {
                            "path": "app/api/runs/route.ts",
                            "producer_task_type": "development.correction_repair",
                            "reason": "unauthorized_slot_emission",
                        },
                    ),
                ),
                attempt=1,
                max_attempts=3,
            ),
            TaskResult(task_id=envelope.task_id, status="FAILED", error="suite failed"),
            envelope,
            "run_001",
            cycle=cycle,
            correction_counter=counter,
            patched_result_holder=None,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            budget_guard=None,
            interface_manifest=None,
            repair_rejection_carry=carry,
            bound_record=None,
            compliance_counter=None,
        )

        assert action == "continue"
        executor._try_accept_patch.assert_not_awaited()
        assert counter == {"n": 1, "empty_refunds": 0}
        assert carry == {
            envelope.task_id: [
                "correction attempt 1: write authorization dropped every file the repair "
                "emitted (app/api/runs/route.ts: outside the development.correction_repair "
                "grant, unauthorized_slot_emission) — nothing was applied, verified or "
                "retested; the fix belongs in files the repair may write, or the plan's grant "
                "is wrong"
            ]
        }
        # #1129/#1658: the terminal reads this round as one whose repair never reached the tree.
        assert repair_not_applied_in_round(carry[envelope.task_id], 1) is True


class TestARepairsRemovalIsCarriedAndRefusedInsideThePlan:
    """#2612 (SIP-0112 H.23): a repair's removal rides beside its files, out of the overlay. Inside
    the plan it can't be verified, so the round is refused by name; at a source-backed run's end
    of plan the delivery judges it (``test_source_backed_run``)."""

    _make_runner = TestCorrectionRunnerStandalone._make_runner
    _failed_envelope = TestCorrectionRunnerStandalone._failed_envelope

    @staticmethod
    def _repair_outputs(outputs):
        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "patchable",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type == "development.correction_repair":
                return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=outputs)
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        return responder

    async def _round(self, cycle, outputs):
        runner, _r, _v, bus = self._make_runner(self._repair_outputs(outputs))
        protocol = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        return protocol

    async def test_a_round_whose_one_act_is_a_removal_is_not_an_empty_emission(self, cycle):
        """Entry point: `run_correction_protocol`. Bug caught: the round refunded as having
        emitted nothing, and re-taken unchanged until the budget is spent (#2521's shape)."""
        protocol = await self._round(cycle, {"artifacts": [], "deletions": ["lib/old.py"]})

        assert protocol.repair_deletions == ("lib/old.py",)
        assert protocol.emission_empty is False and protocol.repair_dropped == ()

    async def test_a_refused_removal_is_a_dropped_write_and_the_round_is_spent(self, cycle):
        """Bug caught: a refused removal refunded as an empty emission, its reason lost."""
        refused = {"path": "lib/ghost.py", "reason": "not_in_view", "detail": "no such file"}
        protocol = await self._round(
            cycle,
            {
                "artifacts": [],
                "deletions_refused": [refused],
                "emission_failure": {"reason": "deletion_refused"},
            },
        )

        assert protocol.emission_empty is False and protocol.repair_deletions == ()
        assert protocol.repair_dropped == (
            {
                "path": "lib/ghost.py",
                "producer_task_type": "development.correction_repair",
                "reason": "removal refused: no such file (not_in_view)",
            },
        )

    async def test_inside_the_plan_the_round_is_refused_by_name(self, executor, cycle):
        """Entry point: `_route_correction_path`. Bugs caught: the repair's files accepted on a
        verdict that read the file as present while the removal goes unapplied, or applied on no
        verdict; the next round told nothing."""
        from squadops.cycles.correction_signature import repair_not_applied_in_round
        from squadops.execution.correction_runner import CorrectionProtocolResult
        from squadops.execution.dispatched_flow_executor import _CorrectionRound

        executor._try_accept_patch = AsyncMock(return_value="accept_patch")
        envelope = TestProgressAwareTermination._envelope()
        counter = {"n": 1, "empty_refunds": 0}
        carry: dict = {}
        action = await executor._route_correction_path(
            _CorrectionRound(
                protocol=CorrectionProtocolResult(
                    correction_path="patch",
                    repair_artifacts=[{"name": "lib/a.py", "content": "x\n"}],
                    repair_deletions=("lib/old.py",),
                ),
                attempt=1,
                max_attempts=3,
            ),
            TaskResult(task_id=envelope.task_id, status="FAILED", error="suite failed"),
            envelope,
            "run_001",
            cycle=cycle,
            correction_counter=counter,
            patched_result_holder=None,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            budget_guard=None,
            interface_manifest=None,
            repair_rejection_carry=carry,
            bound_record=None,
            compliance_counter=None,
        )

        assert action == "continue"
        executor._try_accept_patch.assert_not_awaited()
        assert counter == {"n": 1, "empty_refunds": 0}
        [entry] = carry[envelope.task_id]
        assert entry.startswith(
            "correction attempt 1: the repair removes a file, which no in-plan verdict can judge "
            "(lib/old.py)"
        )
        assert repair_not_applied_in_round(carry[envelope.task_id], 1) is True


class TestASlotRepairThatDropsItsFailingSubjectIsSpent:
    """#2664 (SIP-0104 §13f): a qa repair of a failing slot assertion that keeps no assertion on
    its subject, where the declarations show that field present, is refused whole. Its round is
    spent, not refunded, and the next one is told the slot and the subject (#2727's shape).

    ``cyc_bb493eb4725b`` is the case: a slot-scoped ``qa.test_repair`` deleted the failing store
    assertion from three slots and passed all eight shells, and was rejected only because an
    additive suite still failed. Every value here is invented, on the reference manifest.
    """

    _JOIN = "__tests__/scaffold/vc-probe-api-runs-join.scaffold.test.ts"
    _SLOT = "slot-vc-probe-api-runs-join"
    _ACCEPTED = (
        "    expect(body.participants).toHaveLength(1)\n"
        "    expect(all(TABLES.RunEvent)[0].participants[0].name).toBe('Ada')"
    )
    _NEEDLE = "participants[0].name).toBe('Ada')"
    _WEAKENED = "    expect(body.participants).toHaveLength(1)"
    _CORRECTED = (
        "    const rows = all(TABLES.RunEvent)\n    expect(rows[0].participants[0].name).toBe('Bo')"
    )

    @staticmethod
    def _scaffold():
        """The scaffold input as the plan composer threads it onto a qa.test, declarations in."""
        from squadops.cycles.task_plan import inject_contract_inputs
        from squadops.cycles.verification_contract import VerificationContract
        from squadops.stacks.scaffold_contract import emit_contract_dict
        from tests.unit.capabilities._stack_fixtures import manifest_for_stack

        manifest = manifest_for_stack("nextjs_ts")
        inputs: dict = {}
        contract = VerificationContract.from_dict(emit_contract_dict(manifest))
        inject_contract_inputs(inputs, contract, "qa.test", manifest)
        return inputs["verification_scaffold"]

    def _failed(self, scaffold):
        """The failed qa.test's result: its merged shells, and the scaffold evidence the real
        classifier records for the join slot's store assertion failing."""
        from squadops.capabilities.verification_scaffold_fill import (
            merge_fills,
            parse_fill_emission,
        )
        from squadops.cycles.scaffold_evidence import classify_shell_failures
        from squadops.stacks.verification_scaffold import VerificationScaffoldManifest

        record = VerificationScaffoldManifest.from_dict(scaffold["manifest"])
        fills = "".join(
            f"```fill:{slot}\n"
            f"{self._ACCEPTED if slot == self._SLOT else '    expect(body).toBeTruthy()'}\n```\n"
            for slot in record.slot_ids()
        )
        merged = merge_fills(
            scaffold["files"],
            record,
            parse_fill_emission(fills),
            store_tables=scaffold["store_tables"],
            slot_element_kinds=scaffold["slot_element_kinds"],
        )
        shells = {f.path: f.content for f in merged.files}
        line = next(
            n for n, text in enumerate(shells[self._JOIN].split("\n"), 1) if self._NEEDLE in text
        )
        message = "AssertionError: expected 'Bo' to be 'Ada'"
        observations = classify_shell_failures(
            [{"file": self._JOIN, "line": line, "messages": [message]}],
            shells,
            record,
            {slot: "filled" for slot in record.slot_ids()},
        )
        return TaskResult(
            task_id="task-run_001-m004-qa.test",
            status="FAILED",
            error="tests failed (exit code 1)",
            outputs={
                "artifacts": [
                    {"name": p, "content": c, "media_type": "text/typescript", "type": "test"}
                    for p, c in shells.items()
                ],
                "scaffold_evidence": {
                    "failure_classes": {"fill": 1},
                    "observations": [o.to_dict() for o in observations],
                },
                "validation_result": {
                    "passed": False,
                    "summary": "tests failed (exit code 1)",
                    "checks": [
                        {
                            "check": "tests_pass",
                            "status": "failed",
                            "passed": False,
                            "executed": True,
                            "exit_code": 1,
                            "runner": "vitest",
                            "suite_broken": False,
                            "failing_cases": [
                                {"title": "join", "file": self._JOIN, "message": message}
                            ],
                        }
                    ],
                },
            },
        )

    @staticmethod
    def _envelope(scaffold):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_001-m004-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": ["__tests__/runs.test.ts"],
                "subtask_focus": "API tests",
                "subtask_description": "vitest suite over the run endpoints.",
                "resolved_config": {"build_profile": "nextjs_ts"},
                "verification_scaffold": scaffold,
            },
            metadata={"role": "qa"},
        )

    def _runner(self, repair_fill_body, repairs):
        """The runner, its qa repair answered by the REAL handler's emission handling on the
        inputs the runner built for it — the agent side of the live cycle's dispatch."""
        from squadops.capabilities.handlers.base import HandlerEvidence, HandlerResult
        from squadops.capabilities.handlers.impl.repair_handlers import QATestRepairHandler

        async def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                outputs = {"classification": "work_product", "analysis_summary": "slot fails"}
            elif envelope.task_type == "governance.correction_decision":
                outputs = {
                    "correction_path": "patch",
                    "decision_rationale": "repair the slot",
                    "affected_task_types": ["qa.test"],
                }
            elif envelope.task_type == "qa.test_repair":
                repairs.append(envelope)
                handler = QATestRepairHandler()
                emitted = handler._build_artifacts_from_content(
                    f"```fill:{self._SLOT}\n{repair_fill_body}\n```\n"
                )
                result = HandlerResult(
                    success=True,
                    outputs={"artifacts": emitted},
                    _evidence=HandlerEvidence.create(handler._handler_name, "qa.test_repair", 1),
                )
                await handler._after_emission(envelope.inputs, result)
                outputs = result.outputs
            else:
                outputs = {}
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=outputs)

        class _Dispatcher:
            async def dispatch_task(self, envelope, run_id, **_kwargs):
                return await responder(envelope)

            async def create_task_run_if_enabled(self, _flow_run_id, _envelope):
                return None

        bus = MagicMock()
        runner = _runner_class()(
            cycle_registry=AsyncMock(),
            artifact_vault=AsyncMock(),
            event_bus=bus,
            task_dispatcher=_Dispatcher(),
            store_artifact=AsyncMock(),
            failure_recall=NoOpFailurePatternRecall(),
        )
        return runner, bus

    async def _protocol(self, cycle, repair_fill_body):
        scaffold = self._scaffold()
        envelope, failed = self._envelope(scaffold), self._failed(scaffold)
        repairs: list = []
        runner, bus = self._runner(repair_fill_body, repairs)
        prior_outputs: dict = {}
        protocol = await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=envelope,
            result=failed,
            correction_attempts=0,
            prior_outputs=prior_outputs,
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        return protocol, envelope, failed, repairs, bus, prior_outputs

    async def _route(self, executor, cycle, protocol, envelope, failed, carry, counter):
        from squadops.execution.dispatched_flow_executor import _CorrectionRound

        return await executor._route_correction_path(
            _CorrectionRound(protocol=protocol, attempt=1, max_attempts=3),
            failed,
            envelope,
            "run_001",
            cycle=cycle,
            correction_counter=counter,
            patched_result_holder=None,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            budget_guard=None,
            interface_manifest=None,
            repair_rejection_carry=carry,
            bound_record=None,
            compliance_counter=None,
        )

    async def test_the_refusal_reaches_the_rejection_carry_and_the_round_is_spent(
        self, executor, cycle
    ):
        """Entry: `run_correction_protocol`, the call the live cycle makes for a failed qa.test,
        then `_route_correction_path`. The repair's merge (`merge_fills` through
        `_merge_repair_fills`) runs on the `repair_slots` and `current_files` the runner built.

        Bug caught: the weakening accepted, or refunded as an empty emission (the handler
        hands back nothing), so the round is re-taken unchanged and the next round is told
        nothing about the subject it dropped."""
        from squadops.capabilities.verification_scaffold_fill import SLOT_SUBJECT_DROPPED_KEY
        from squadops.cycles.correction_signature import repair_not_applied_in_round

        protocol, envelope, failed, repairs, bus, prior_outputs = await self._protocol(
            cycle, self._WEAKENED
        )

        # the runner handed the repair the failing line it read the subject at
        [repair] = repairs
        [slot] = repair.inputs["repair_slots"]
        assert (slot["slot_id"], isinstance(slot["line"], int)) == (self._SLOT, True)
        assert protocol.emission_empty is False
        assert protocol.repair_artifacts == []
        [refused] = protocol.repair_subject_dropped
        assert (refused["slot_id"], refused["verdict"]) == (self._SLOT, "slot_subject_dropped")
        assert refused["described"] == "`participants` on store table `RunEvent`"
        [completed] = [
            c.kwargs["payload"]
            for c in bus.emit.call_args_list
            if c.args and c.args[0] == EventType.CORRECTION_COMPLETED
        ]
        assert completed["repair_subject_dropped"] == [self._SLOT]
        assert all(SLOT_SUBJECT_DROPPED_KEY not in v for v in prior_outputs.values())

        executor._try_accept_patch = AsyncMock(return_value="accept_patch")
        carry: dict = {}
        counter = {"n": 1, "empty_refunds": 0}
        action = await self._route(executor, cycle, protocol, envelope, failed, carry, counter)

        assert action == "continue"
        executor._try_accept_patch.assert_not_awaited()
        assert counter == {"n": 1, "empty_refunds": 0}  # spent: no refund handed back
        assert carry == {
            envelope.task_id: [
                "correction attempt 1: the repair dropped a failing slot assertion's subject "
                "(slot_subject_dropped: slot-vc-probe-api-runs-join: `participants` on store "
                "table `RunEvent`) — the declarations show each field present on that surface; "
                "nothing was applied, verified or retested. A repair keeps an assertion on that "
                "field, and an app that does not meet it is dev's to fix"
            ]
        }
        # #1129/#1658/#2521: the terminal reads this round as one whose repair never landed.
        assert repair_not_applied_in_round(carry[envelope.task_id], 1) is True

    async def test_a_correct_rewrite_of_the_subject_reaches_patch_acceptance(
        self, executor, cycle, monkeypatch
    ):
        """The control, on the same entry. Bug caught: the gate refusing a repair that keeps
        the failing subject and corrects its value, so qa can never fix its own assertion."""
        from squadops.capabilities.handlers.impl.repair_handlers import QATestRepairHandler

        # The typed-check evaluation needs the stack's toolchain; it is not this test's subject.
        monkeypatch.setattr(QATestRepairHandler, "_attach_typed_checks", AsyncMock())
        protocol, envelope, failed, *_ = await self._protocol(cycle, self._CORRECTED)

        assert protocol.repair_subject_dropped == ()
        [shell] = protocol.repair_artifacts
        assert shell["name"] == self._JOIN and "toBe('Bo')" in shell["content"]

        executor._try_accept_patch = AsyncMock(return_value="accept_patch")
        action = await self._route(
            executor, cycle, protocol, envelope, failed, {}, {"n": 1, "empty_refunds": 0}
        )
        assert action == "accept_patch"
        executor._try_accept_patch.assert_awaited_once()

    def test_a_re_dispatched_qa_test_is_gated_and_keeps_the_accepted_assertion(self, executor):
        """Entry: `_carry_facts_to_the_next_attempt`, block 1, which the executor runs on every
        failed attempt before the task is re-dispatched; then the qa handler's fill shape on the
        envelope it re-dispatches. Bug caught: a re-dispatched qa.test, a fresh emission with no
        memory, re-fills the failing slot without its assertion and nothing refuses it, because
        block 1 never carried the open failure onto the envelope."""
        from squadops.capabilities.context_assembly import PRIOR_SLOT_FAILURES_KEY
        from squadops.capabilities.handlers.cycle.qa_test import QATestHandler, _ScaffoldFill

        scaffold = self._scaffold()
        envelope = self._envelope(scaffold)
        executor._carry_facts_to_the_next_attempt(self._failed(scaffold), envelope, None)

        carried = envelope.inputs[PRIOR_SLOT_FAILURES_KEY]
        assert [f["slot_id"] for f in carried["failures"]] == [self._SLOT]
        # only the shell the failure was observed on rides the re-dispatch, not every shell
        assert [f["name"] for f in carried["current_files"]] == [self._JOIN]

        shape = _ScaffoldFill(QATestHandler(), envelope.inputs)
        shape.split(f"```fill:{self._SLOT}\n{self._WEAKENED}\n```\n")
        evidence_extra: dict = {}
        artifacts = shape.merge([], evidence_extra)

        join = next(a for a in artifacts if a["name"] == self._JOIN)
        assert self._NEEDLE in join["content"]  # the accepted body kept
        [refused] = evidence_extra["fill_merge"]["refused"]
        assert (refused["slot_id"], refused["verdict"]) == (self._SLOT, "slot_subject_dropped")

    async def test_a_re_dispatched_qa_tests_refusal_reaches_the_next_rounds_carry(
        self, executor, cycle
    ):
        """Entry: `_dispatch_correction_protocol`, with a failed re-dispatched qa.test whose
        own merge refused a slot revision (it stamps the same key). Bug caught: the refusal
        recorded in the task's evidence but never told to the round that follows it."""
        from squadops.capabilities.verification_scaffold_fill import SLOT_SUBJECT_DROPPED_KEY
        from squadops.cycles.correction_signature import repair_not_applied_in_round
        from squadops.execution.correction_runner import CorrectionProtocolResult

        envelope = self._envelope({})
        envelope.inputs["prior_attempts"] = 2
        refused = {
            "slot_id": self._SLOT,
            "verdict": "slot_subject_dropped",
            "described": "`participants` on store table `RunEvent`",
        }
        failed = TaskResult(
            task_id=envelope.task_id,
            status="FAILED",
            error="tests failed",
            outputs={SLOT_SUBJECT_DROPPED_KEY: [refused]},
        )
        executor._correction_runner.run_correction_protocol = AsyncMock(
            return_value=CorrectionProtocolResult(correction_path="patch")
        )
        carry: dict = {}
        await executor._dispatch_correction_protocol(
            failed,
            envelope,
            cycle,
            "run_001",
            correction_counter={"n": 0},
            correction_signature_state={},
            scaffold_enforcement_carry=[],
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            interface_manifest=None,
            budget_guard=None,
            repair_rejection_carry=carry,
            accepted_repair_task_ids=None,
        )

        assert carry == {
            envelope.task_id: [
                "qa.test attempt 2: its re-authored fill dropped a failing slot assertion's "
                "subject (slot_subject_dropped: slot-vc-probe-api-runs-join: `participants` on "
                "store table `RunEvent`) — the declarations show each field present on that "
                "surface, so the accepted assertion was kept"
            ]
        }
        kwargs = executor._correction_runner.run_correction_protocol.await_args.kwargs
        assert kwargs["repair_rejections"] == carry[envelope.task_id]
        # not a correction round's marker: the round before it applied what it applied
        assert repair_not_applied_in_round(carry[envelope.task_id], 2) is False


class TestFillRepairAlsoTargetsTheOwnAdditiveSuite(TestCorrectionRunnerStandalone):
    """#1602: under fill mode, the failed qa task's own free-authored suite failing beside its
    fill slots is dispatched to the qa repair with the shells — one round, both files.

    Entry point is `run_correction_protocol`, the call the live cycle makes. 1.8.0 deploy-F
    Next.js roll 1 (cyc_bb493eb4725b, 2026-09-17): three fills and `__tests__/runs-api.test.ts`
    failed on one wrong assertion (`participant_count` read off the store row); the round
    re-filled the shells only, the retest cleared every shell and failed the suite's five cases
    on the same line, and the run terminated as a plan defect with the suite never targeted.
    """

    _SHELL = "__tests__/scaffold/vc-probe-api-runs-join.scaffold.test.ts"
    _SUITE = "__tests__/runs-api.test.ts"

    def _qa_envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_642c6086-m006-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "expected_artifacts": [self._SUITE],
                "subtask_focus": "API tests",
                "subtask_description": "vitest suite over the five endpoints.",
                "resolved_config": {"build_profile": "nextjs_ts"},
                "implementation_artifacts": ["app/api/runs/[run_id]/join/route.ts"],
                "verification_scaffold": {
                    "manifest": {},
                    "files": [{"name": self._SHELL, "content": "// pristine shell"}],
                },
            },
            metadata={"role": "qa"},
        )

    def _evidence(self):
        return {
            "scaffold_evidence": {
                "failure_classes": {"fill": 1},
                "observations": [
                    {
                        "file": self._SHELL,
                        "slot_id": "slot-vc-probe-api-runs-join",
                        "failure_class": "fill",
                        "detail": "expected undefined to be 1",
                        "criterion_id": "",
                    }
                ],
            },
            "validation_result": {
                "passed": False,
                "summary": "tests failed (exit code 1)",
                "checks": [
                    {
                        "check": "tests_pass",
                        "status": "failed",
                        "passed": False,
                        "executed": True,
                        "exit_code": 1,
                        "runner": "vitest",
                        "suite_broken": False,
                        "failing_cases": [
                            {
                                "title": "POST /api/runs/{run_id}/join -> 200",
                                "file": self._SHELL,
                                "message": "expected undefined to be 1",
                            },
                            {
                                "title": "joins a run with a new name; participant count increments",
                                "file": self._SUITE,
                                "message": "expected undefined to be 1",
                            },
                        ],
                    }
                ],
            },
        }

    def _responder(self, captured):
        def responder(envelope):
            captured.append(envelope)
            if envelope.task_type == "data.analyze_failure":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "classification": "work_product",
                        "analysis_summary": "the tests assert participant_count on the store row",
                        "implicated_files": [self._SHELL, self._SUITE],
                    },
                )
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "fix the assertions",
                        "affected_task_types": ["qa", "test"],
                    },
                )
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={"artifacts": []},
            )

        return responder

    async def test_the_qa_repair_is_aimed_at_the_shell_and_the_suite(self, cycle):
        captured: list = []
        runner, _registry, _vault, _bus = self._make_runner(self._responder(captured))
        await runner.run_correction_protocol(
            run_id="run_642c6086b601",
            cycle=cycle,
            envelope=self._qa_envelope(),
            result=TaskResult(
                task_id="task-run_642c6086-m006-qa.test",
                status="FAILED",
                error="tests failed (exit code 1)",
                outputs=self._evidence(),
            ),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        repairs = [e for e in captured if "repair" in e.task_type]
        assert [e.task_type for e in repairs] == ["qa.test_repair"], [e.task_type for e in repairs]
        assert repairs[0].inputs["expected_artifacts"] == [self._SHELL, self._SUITE]
        assert repairs[0].metadata["role"] == "qa"


class TestARepairsDisputeIsCarriedToTheNextRound:
    """SIP-0096 §17a change 2: a repair's disputes, carried to the round that can read them.
    The standalone harness's helpers are borrowed, not inherited, so its tests do not run here
    a second time."""

    _make_runner = TestCorrectionRunnerStandalone._make_runner
    _failed_envelope = TestCorrectionRunnerStandalone._failed_envelope

    async def test_a_repairs_dispute_is_read_by_the_next_rounds_analyzer(self, cycle):
        """SIP-0096 §17a, #1581's shape, entered at ``run_correction_protocol`` — the call the
        executor makes each round — with the run-lived carry the executor threads. Round 1's
        dev repair answers that the suite, not the app, is wrong; round 2 diagnoses the task's
        next failure.

        Bug this catches: a repair's dispute read nowhere. Each round re-dispatches the failed
        task and its analyzer runs before its repair, so a dispute the runner does not carry
        into the next round's evidence is never adjudicated."""
        analyzed: list[dict] = []
        dispute = {
            "check": "tests_pass",
            "reason": "the suite asserts `title`, which the PRD drops",
            "by": "dev",
        }

        def responder(envelope):
            if envelope.task_type == "data.analyze_failure":
                analyzed.append(envelope.inputs["failure_evidence"])
                outputs = {"classification": "work_product", "analysis_summary": "suite fails"}
            elif envelope.task_type == "governance.correction_decision":
                outputs = {
                    "correction_path": "patch",
                    "decision_rationale": "repair it",
                    "affected_task_types": ["development.implement"],
                }
            else:
                outputs = {"artifacts": [], "disputed_checks": [dispute]}
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=outputs)

        runner, *_ = self._make_runner(responder)
        tests_row = {"check": "tests_pass", "passed": False, "reason": "1 failed"}
        failed = TaskResult(
            task_id="task_failed",
            status="FAILED",
            error="tests failed",
            outputs={"validation_result": {"checks": [tests_row]}},
        )
        carry: dict = {}
        for attempt in (0, 1):
            await runner.run_correction_protocol(
                run_id="run_001",
                cycle=cycle,
                envelope=self._failed_envelope(),
                result=failed,
                correction_attempts=attempt,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                dispute_carry=carry,
                correction_budget=3,
            )

        first, second = analyzed
        assert "contested_rows" not in first, "round 1 has no repair behind it yet"
        assert second["contested_rows"] == [
            {**tests_row, "contested": {"by": "dev", "reason": dispute["reason"]}}
        ]
        assert carry == {"task_failed": [dispute]}


class TestAConfirmedDisputeEndsTheChainBeforeItsRepair:
    """SIP-0096 §17a change 4, entered at ``run_correction_protocol``: a contested row the
    analyzer confirms ends the chain before any repair, refunded and named on the run's
    terminal decision; one it does not confirm proceeds exactly as an uncontested failure."""

    _make_runner = TestCorrectionRunnerStandalone._make_runner
    _failed_envelope = TestCorrectionRunnerStandalone._failed_envelope

    _ROW = {
        "check": "acceptance:declared_imports",
        "params": {"file": "frontend/src/views/RunList.jsx"},
        "status": "failed",
        "passed": False,
        "reason": "unresolved import '@/lib/api'",
        "criterion_id": "vc-list",
    }

    async def _round(self, cycle, rulings):
        from squadops.cycles.run_ledger import RunLedger

        dispatched: list[str] = []

        def responder(envelope):
            dispatched.append(envelope.task_type)
            if envelope.task_type == "data.analyze_failure":
                outputs = {
                    "classification": "work_product",
                    "analysis_summary": "the alias import was refused",
                    "dispute_rulings": rulings,
                }
            elif envelope.task_type == "governance.correction_decision":
                outputs = {
                    "correction_path": "patch",
                    "decision_rationale": "repair it",
                    "affected_task_types": ["development.implement"],
                }
            else:
                outputs = {"artifacts": []}
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs=outputs)

        runner, _registry, vault, _bus = self._make_runner(responder)
        ledger = RunLedger()
        failed = TaskResult(
            task_id="task_failed",
            status="FAILED",
            error="typed checks failed",
            outputs={
                "validation_result": {"checks": [self._ROW]},
                "disputed_checks": [
                    {"check": "declared_imports", "reason": "the alias is declared", "by": "dev"}
                ],
            },
        )
        raised = None
        try:
            await runner.run_correction_protocol(
                run_id="run_001",
                cycle=cycle,
                envelope=self._failed_envelope(),
                result=failed,
                correction_attempts=1,
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                ledger=ledger,
                correction_budget=3,
            )
        except Exception as exc:  # the terminal path raises; the other returns
            raised = exc
        return dispatched, raised, ledger, vault

    async def test_a_confirmed_dispute_ends_the_chain_refunded_and_named(self, cycle):
        """Bug caught: a confirmed false positive repaired anyway — every round spent on correct
        work the check will refuse again, which is the loop §17a exists to end — or ended with
        nothing naming the check the operator must decide on."""
        ruling = {
            "check": "acceptance:declared_imports",
            "file": "frontend/src/views/RunList.jsx",
            "dispute_confirmed": True,
            "reason": "tsconfig.json declares @/lib",
        }
        dispatched, raised, ledger, vault = await self._round(cycle, [ruling])

        assert "development.correction_repair" not in dispatched, "no repair after a confirmation"
        assert raised is not None and raised.terminal.termination_reason == "contested_check"
        assert raised.terminal.contested_checks == (
            "acceptance:declared_imports on frontend/src/views/RunList.jsx (vc-list)",
        )
        (refund,) = ledger.refunded_rounds
        assert (refund.task_id, refund.round_index, refund.reason) == (
            "task_failed",
            1,
            "confirmed_dispute",
        )
        (stored,) = [
            json.loads(c.args[1])
            for c in vault.store.call_args_list
            if c.args[0].artifact_type == "correction_termination"
        ]
        assert stored["reason"] == "contested_check"
        assert stored["contested_checks"][0]["ruling"] == "tsconfig.json declares @/lib"

    @pytest.mark.parametrize(
        "rulings",
        [
            [
                {
                    "check": "acceptance:declared_imports",
                    "dispute_confirmed": False,
                    "reason": "the alias is not declared anywhere",
                }
            ],
            [{"check": "frontend_build", "dispute_confirmed": True, "reason": "not contested"}],
            [],
        ],
        ids=["ruled against", "confirms a row nobody contested", "not ruled on"],
    )
    async def test_a_dispute_not_confirmed_proceeds_as_the_failure_it_disputes(
        self, cycle, rulings
    ):
        """Bug caught: a rejected — or unruled — dispute ending the chain, which would hand any
        producer an exit from every check by disputing it; or a ruling that names no contested
        row confirming one that does."""
        dispatched, raised, ledger, _vault = await self._round(cycle, rulings)

        assert raised is None, raised
        assert "development.correction_repair" in dispatched
        assert ledger.refunded_rounds == ()

    async def test_the_driver_reads_the_round_as_the_runner_ruled_it(self, cycle, caplog):
        """Change 5, from the runner's own line to the driver's readout — not a line typed
        here. Bug caught: the runner logging a shape the driver does not parse, or a filter that
        drops the line before the reader sees it (#1631's shape) — every contested round would
        read as none."""
        import importlib.util
        import sys

        path = (
            Path(__file__).resolve().parents[3] / "scripts" / "dev" / "verification_set_driver.py"
        )
        spec = importlib.util.spec_from_file_location("verification_set_driver", path)
        driver = importlib.util.module_from_spec(spec)
        sys.modules["verification_set_driver"] = driver
        spec.loader.exec_module(driver)
        ruling = {
            "check": "acceptance:declared_imports",
            "dispute_confirmed": True,
            "reason": "tsconfig.json declares @/lib",
        }
        with caplog.at_level("INFO"):
            await self._round(cycle, [ruling])
        lines = [
            f"2026-09-25 00:00:00,000 INFO squadops.execution.correction_runner: {r.getMessage()}"
            for r in caplog.records
        ]

        texture = driver.texture_from_logs(driver._runtime_lines_of_interest(lines))

        name = "acceptance:declared_imports on frontend/src/views/RunList.jsx (vc-list)"
        assert texture["contested_rows"] == [
            {
                "task": "task_failed",
                "round": 1,
                "confirmed": 1,
                "rejected": 0,
                "unruled": 0,
                "unmatched": 0,
                "by": ["dev"],
                "checks": [f"{name}: confirmed"],
            }
        ]
        assert driver._render_contests(texture["contested_rows"]) == (
            f"1 / 0 / 0 / 0 (1 dev); confirmed: {name}"
        )


class TestARefundedQaRoundIsReTakenAsAnEditRequest:
    """SIP-0086 §12a change 3, 1.8.2 plan §3.3: a qa suite whose round's repair was refunded is
    re-taken as an edit request on the suite it wrote. On deploy A every such re-take re-emitted
    the suite whole — zero scoped qa transactions in five runs on the App Router stack."""

    _SUITE = (
        "def test_create_run(client):\n    assert client.post('/api/runs').status_code == 201\n"
    )

    def _failed(self, envelope):
        from squadops.tasks.models import TaskResult

        return TaskResult(
            task_id=envelope.task_id,
            status="FAILED",
            error="suite failed",
            outputs={
                "artifacts": [
                    {"name": "tests/test_runs.py", "content": self._SUITE, "type": "test"},
                    {"name": "test_report.md", "content": "1 failed", "type": "test_report"},
                ]
            },
        )

    @pytest.mark.parametrize(
        ("task_type", "carried"), [("qa.test", True), ("development.develop", False)]
    )
    async def test_the_suite_rides_the_re_take_of_a_qa_task_and_no_other(
        self, executor, cycle, task_type, carried
    ):
        """Entry point: ``_route_correction_path``, where the round is refunded. Bug caught: the
        re-take given nothing to edit, so it re-authors the suite blind — or a dev task handed a
        carry no handler of its reads."""
        import dataclasses

        from squadops.execution.correction_runner import CorrectionProtocolResult
        from squadops.execution.dispatched_flow_executor import _CorrectionRound

        protocol = CorrectionProtocolResult(
            correction_path="patch", emission_empty=True, empty_emission_signatures=("empty",)
        )
        envelope = dataclasses.replace(
            TestProgressAwareTermination._envelope(), task_type=task_type, inputs={}
        )
        action = await executor._route_correction_path(
            _CorrectionRound(protocol=protocol, attempt=0, max_attempts=2),
            self._failed(envelope),
            envelope,
            "run_001",
            cycle=cycle,
            correction_counter={"n": 1},
            patched_result_holder=None,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            budget_guard=None,
            interface_manifest=None,
            repair_rejection_carry=None,
            bound_record=None,
            compliance_counter=None,
        )

        assert action == "continue"
        expected = {"tests/test_runs.py": self._SUITE} if carried else None
        assert envelope.inputs.get("retake_current_files") == expected

    def test_the_carry_rides_one_dispatch(self, executor):
        """Bug caught: a later attempt — after a repair that did land — still told it is a
        re-take and shown a suite that is no longer the one it wrote."""
        import dataclasses

        envelope = dataclasses.replace(
            TestProgressAwareTermination._envelope(),
            task_type="qa.test",
            inputs={"retake_current_files": {"tests/test_runs.py": self._SUITE}},
        )
        executor._carry_facts_to_the_next_attempt(self._failed(envelope), envelope, None)

        assert "retake_current_files" not in envelope.inputs


class TestRoundIdsAreUniqueAcrossARefund:
    """#1697: a refunded round re-takes its attempt index (#1053), and the round's task ids were
    keyed on that index alone. On 1.8.2 deploy A′, two repairs of two different suites both
    carried ``repair-run_99242d1e-00-qa.test_repair`` (d6), and #1698's guard had to set the L4
    reading aside, because the record could not say whose refund was whose."""

    async def test_two_rounds_around_a_refund_get_distinct_ids(self, executor, cycle):
        """Wiring, entered at ``_dispatch_correction_protocol`` (block 3), which assigns the round,
        and ``_route_correction_path`` (block 4), which grants the refund: the path a live run
        takes. Bug caught: the second round reusing the first round's ids after the refund."""
        from squadops.execution.correction_ids import correction_task_id
        from squadops.execution.correction_runner import CorrectionProtocolResult
        from squadops.tasks.models import TaskResult

        seen: list[tuple[int, int]] = []

        async def _protocol(*args, correction_attempts, round_seq, **kwargs):
            seen.append((correction_attempts, round_seq))
            return CorrectionProtocolResult(
                correction_path="continue",
                emission_empty=True,
                empty_emission_signatures=("prose_only",),
            )

        executor._correction_runner.run_correction_protocol = _protocol
        counter: dict[str, int] = {"n": 0, "empty_refunds": 0}
        envelope = TestProgressAwareTermination._envelope()
        failed = TaskResult(task_id=envelope.task_id, status="FAILED", error="suite failed")
        common = dict(
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            interface_manifest=None,
            budget_guard=None,
            repair_rejection_carry=None,
        )
        for _ in range(2):
            round_ = await executor._dispatch_correction_protocol(
                failed,
                envelope,
                cycle,
                "run_99242d1e947f",
                correction_counter=counter,
                correction_signature_state={},
                scaffold_enforcement_carry=[],
                accepted_repair_task_ids=None,
                **common,
            )
            await executor._route_correction_path(
                round_,
                failed,
                envelope,
                "run_99242d1e947f",
                cycle=cycle,
                correction_counter=counter,
                patched_result_holder=None,
                bound_record=None,
                compliance_counter=None,
                **common,
            )

        # The refund re-took the index; the sequence did not.
        assert seen == [(0, 0), (0, 1)]
        ids = {
            correction_task_id("repair", "run_99242d1e947f", a, s, "qa.test_repair")
            for a, s in seen
        }
        assert ids == {
            "repair-run_99242d1e-00-s00-qa.test_repair",
            "repair-run_99242d1e-00-s01-qa.test_repair",
        }


@pytest.mark.parametrize(
    ("task_id", "first_attempt"),
    [
        ("repair-run_99242d1e-00-s01-qa.test_repair", True),
        ("repair-run_99242d1e-01-s00-qa.test_repair", False),
        ("corr-run_99242d1e-00-s03-data.analyze_failure", True),
        ("repair-run_99242d1e-00-qa.test_repair", True),
    ],
)
def test_the_fault_hook_reads_the_round_index_not_the_sequence(task_id, first_attempt):
    """Bug caught: a sequence placed where the fault hook reads the attempt (the first ``-NN-``)
    would make a second round look like a first attempt, or the reverse, and re-apply or skip a
    registered fault. The sequence sits after the index, behind an ``s``."""
    from squadops.capabilities.handlers.fault_injection import _is_first_attempt

    assert _is_first_attempt(task_id, {}) is first_attempt


class TestThePriorityReserveEndsTheChainBeforeAnyStep:
    """#414, entered at ``run_correction_protocol``, the executor's caller: the last attempt is
    refused for a round that failed only completeness checks, before the analysis dispatches,
    and recorded as a typed termination. The control: a required failure still proceeds."""

    def _failed(self, checks):
        return TaskResult(
            task_id="task_failed",
            status="FAILED",
            error="bad",
            outputs={
                "validation_result": {
                    "passed": False,
                    "checks": [{"check": c, "status": "failed"} for c in checks],
                }
            },
        )

    async def _protocol(self, cycle, checks, dispatched):
        harness = TestCorrectionRunnerStandalone()

        def responder(envelope):
            dispatched.append(envelope.task_type)
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={"correction_path": "abort", "classification": "work_product"},
            )

        runner, _registry, vault, _bus = harness._make_runner(responder)
        required = dataclasses.replace(
            cycle,
            applied_defaults={**cycle.applied_defaults, "required_checks": ["tests_pass"]},
        )
        coro = runner.run_correction_protocol(
            run_id="run_001",
            cycle=required,
            envelope=harness._failed_envelope(),
            result=self._failed(checks),
            correction_attempts=2,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )
        return coro, vault

    async def test_a_completeness_round_at_the_last_attempt_is_refused_unasked(self, cycle):
        from squadops.execution.execution_errors import _ExecutionError

        dispatched: list[str] = []
        coro, vault = await self._protocol(cycle, ["acceptance:regex_match"], dispatched)

        with pytest.raises(_ExecutionError) as refused:
            await coro

        assert dispatched == []
        assert refused.value.terminal.termination_reason == "reserved_for_required"
        [stored] = [c.args[0] for c in vault.store.call_args_list]
        assert stored.artifact_type == "correction_termination"

    async def test_a_required_failure_at_the_last_attempt_still_proceeds(self, cycle):
        dispatched: list[str] = []
        coro, _vault = await self._protocol(cycle, ["tests_pass"], dispatched)

        try:
            await coro
        except Exception as e:  # noqa: BLE001 — the scripted abort; only the reserve matters here
            assert "reserved_for_required" not in str(e)

        assert "data.analyze_failure" in dispatched


class TestAProposalRunCompletesOnlyWithItsChangeRequest:
    """#2213: a proposal run exists to store a change request (SIP-0109 §9.1). The 2.2 cut's
    diagnostic completed one without it, and the increment gate then raised where nothing heard
    it; the campaign waited eight hours with no row."""

    async def test_a_proposal_run_that_stored_none_fails_with_that_reason(
        self, executor, mock_queue, mock_registry, run
    ):
        """Enters at ``execute_run`` on a proposal run whose task succeeded and stored nothing.
        Bug caught: the run completed, so the cycle went on to the increment gate with nothing
        to submit."""
        mock_registry.get_run.return_value = dataclasses.replace(run, workload_type="proposal")
        _script_replies(mock_queue.reply_router, [("SUCCEEDED", {"role": "strat"}, None)])

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        calls = mock_registry.update_run_status.call_args_list
        assert RunStatus.COMPLETED not in [c.args[1] for c in calls]
        failed = [c for c in calls if c.args[1] == RunStatus.FAILED]
        assert failed, "the run was never failed"
        assert "stored no change request" in failed[-1].kwargs["failure_reason"]

    async def test_a_proposal_run_that_stored_its_change_request_completes(
        self, executor, mock_queue, mock_registry, mock_vault, run
    ):
        """The check reads what the run stored, so a proposal that wrote its change request
        completes as before. Bug caught: a check that fails every proposal run."""
        from types import SimpleNamespace

        mock_registry.get_run.return_value = dataclasses.replace(
            run, workload_type="proposal", artifact_refs=("art_cr",)
        )
        mock_vault.retrieve.return_value = (
            SimpleNamespace(artifact_type="change_request"),
            b"version: 1\n",
        )
        _script_replies(mock_queue.reply_router, [("SUCCEEDED", {"role": "strat"}, None)])

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert RunStatus.COMPLETED in [
            c.args[1] for c in mock_registry.update_run_status.call_args_list
        ]


class TestAFailedRepairStepIsNamedAndSplitByWhatARetryDoes:
    """#3020. The 2.7 soak's second repair failed on a missing scripted answer, and the round was
    read as "emitted no content", refunded and re-taken: the replay's rounds drifted from the
    recording, and its run then ended on a later scripted decision, stored as a bare "Rewinding to
    checkpoint". A correction step is dispatched once, so the refund is a failed step's only
    retry: a failure a retry repeats is spent, every other one is refunded, and both are named.

    Entry point: ``run_correction_protocol``'s real round, then the executor's
    ``_route_correction_path`` with what that round returned, where the refund and the carry are
    decided."""

    _make_runner = TestCorrectionRunnerStandalone._make_runner
    _failed_envelope = TestCorrectionRunnerStandalone._failed_envelope

    @staticmethod
    def _responder(repair_result):
        def responder(envelope):
            if envelope.task_type == "governance.correction_decision":
                return TaskResult(
                    task_id=envelope.task_id,
                    status="SUCCEEDED",
                    outputs={
                        "correction_path": "patch",
                        "decision_rationale": "Patch the handler. It reads the wrong field.",
                        "affected_task_types": ["development.develop"],
                    },
                )
            if envelope.task_type.endswith("correction_repair"):
                return repair_result(envelope)
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        return responder

    async def _round(self, cycle, repair_result):
        runner, _r, _v, _b = self._make_runner(self._responder(repair_result))
        return await runner.run_correction_protocol(
            run_id="run_001",
            cycle=cycle,
            envelope=self._failed_envelope(),
            result=TaskResult(task_id="task_failed", status="FAILED", error="route failed"),
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            correction_budget=3,
        )

    async def _route(self, executor, cycle, protocol, counter, carry, path=None):
        import dataclasses as _dc

        from squadops.execution.dispatched_flow_executor import _CorrectionRound

        if path is not None:
            protocol = _dc.replace(protocol, correction_path=path)
        return await executor._route_correction_path(
            _CorrectionRound(protocol=protocol, attempt=1, max_attempts=3),
            TaskResult(task_id="task_failed", status="FAILED", error="route failed"),
            self._failed_envelope(),
            "run_001",
            cycle=cycle,
            correction_counter=counter,
            patched_result_holder=None,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=None,
            flow_run_id=None,
            enriched_envelope=None,
            budget_guard=None,
            interface_manifest=None,
            repair_rejection_carry=carry,
            bound_record=None,
            compliance_counter=None,
        )

    @pytest.mark.parametrize(
        ("outputs", "refunded"),
        [
            ({"outcome_class": "semantic_failure"}, False),
            (None, True),
            ({"outcome_class": "retryable_failure"}, True),
        ],
        ids=["a-retry-repeats-it", "unclassified", "classed-retryable"],
    )
    async def test_a_failed_step_is_named_in_the_carry_and_spent_only_when_a_retry_repeats_it(
        self, executor, cycle, outputs, refunded
    ):
        error = (
            "script s@0123456789ab has no answer for development.correction_repair "
            "occurrence 2 call 2"
        )
        protocol = await self._round(
            cycle,
            lambda env: TaskResult(
                task_id=env.task_id, status="FAILED", outputs=outputs, error=error
            ),
        )
        counter = {"n": 1}
        carry: dict[str, list[str]] = {}

        routed = await self._route(executor, cycle, protocol, counter, carry)

        failed = protocol.repair_failed_refundable or protocol.repair_failed_spent
        assert [(s["task_type"], s["error"]) for s in failed] == [
            ("development.correction_repair", error)
        ]
        assert (protocol.emission_empty, bool(protocol.repair_failed_spent)) == (
            refunded,
            not refunded,
        )
        assert counter.get("empty_refunds", 0) == (1 if refunded else 0)
        assert routed == "continue"
        (entry,) = carry["task_failed"]
        assert entry.startswith("correction attempt 1: a repair step failed (")
        assert error in entry
        assert ("a retry repeats it" in entry) is not refunded
        assert "emitted no content" not in entry

    async def test_a_step_that_succeeded_with_nothing_is_still_the_empty_emission(
        self, executor, cycle
    ):
        """The edge: no failed step, an empty file. Bug caught: the split reading every empty
        round as a failed step, or naming a step that never failed."""
        protocol = await self._round(
            cycle,
            lambda env: TaskResult(
                task_id=env.task_id,
                status="SUCCEEDED",
                outputs={"artifacts": [{"name": "repair_output.md", "content": ""}]},
            ),
        )
        carry: dict[str, list[str]] = {}

        await self._route(executor, cycle, protocol, {"n": 1}, carry)

        assert (protocol.repair_failed_refundable, protocol.repair_failed_spent) == ((), ())
        (entry,) = carry["task_failed"]
        assert entry.startswith("correction attempt 1: the repair emitted no content")

    @pytest.mark.parametrize("path", ["rewind", "abort"])
    async def test_a_decision_that_ends_the_run_names_its_round_classification_and_record(
        self, executor, cycle, path
    ):
        from squadops.execution.execution_errors import _ExecutionError

        protocol = await self._round(
            cycle,
            lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs={}),
        )
        record = protocol.decision_record

        with pytest.raises(_ExecutionError) as raised:
            await self._route(executor, cycle, protocol, {"n": 1}, {}, path=path)

        reason = str(raised.value)
        assert record["artifact_id"].startswith("delta_")
        assert reason.endswith(
            ": the correction decision ended the run at round 1 of 3, leaving 2 attempts "
            f"unspent; classification {record['classification']}; "
            f'"Patch the handler" (see {record["artifact_id"]})'
        )

    async def test_a_decision_no_delta_recorded_says_so(self, executor, cycle):
        """The edge: a protocol result with no banked delta. Bug caught: a reason that reads as
        complete with the record silently missing."""
        from squadops.execution.correction_runner import CorrectionProtocolResult
        from squadops.execution.execution_errors import _ExecutionError

        with pytest.raises(_ExecutionError, match="no plan delta recorded the decision$"):
            await self._route(
                executor, cycle, CorrectionProtocolResult(correction_path="rewind"), {"n": 1}, {}
            )

    @staticmethod
    def _mixed(spent: bool):
        """A round in which one repair step failed and another emitted a file."""
        from squadops.execution.correction_runner import CorrectionProtocolResult

        step = {
            "task_type": "qa.test_repair",
            "task_id": "repair-qa",
            "error": "the model timed out" if not spent else "no answer for occurrence 2 call 2",
            "outcome_class": "semantic_failure" if spent else None,
        }
        return CorrectionProtocolResult(
            correction_path="patch",
            repair_artifacts=[{"name": "backend/routes.py", "content": "def fill(): return 1\n"}],
            **(
                {"repair_failed_spent": (step,)} if spent else {"repair_failed_refundable": (step,)}
            ),
        )

    async def test_a_spent_failure_beside_another_steps_files_says_they_were_not_applied(
        self, executor, cycle
    ):
        """The MacBook lane's review of #3056. Bug caught: the other step's files discarded with
        the round and nothing saying so, so the next round re-emits them blind."""
        from squadops.cycles.correction_signature import repair_not_applied_in_round

        carry: dict[str, list[str]] = {}
        routed = await self._route(executor, cycle, self._mixed(spent=True), {"n": 1}, carry)

        (entry,) = carry["task_failed"]
        assert routed == "continue"
        assert entry.startswith("correction attempt 1: a repair step failed (qa.test_repair ")
        assert entry.endswith(
            "; the files the round's other steps emitted were not applied either "
            "(backend/routes.py): the round was one attempt at the failure"
        )
        assert repair_not_applied_in_round(carry["task_failed"], 1) is True

    async def test_a_refundable_failure_beside_another_steps_files_is_named_and_they_verified(
        self, executor, cycle, monkeypatch, caplog
    ):
        """The MacBook lane's review of #3056. Bug caught: the failed step named nowhere but the
        event's ids while its sibling's files are verified. And the other way: an entry the
        plan_defect rule reads as an unapplied round, when this round's files may be applied."""
        from unittest.mock import AsyncMock

        from squadops.cycles.correction_signature import repair_not_applied_in_round

        verified = AsyncMock(return_value="continue")
        monkeypatch.setattr(executor, "_try_accept_patch", verified)
        carry: dict[str, list[str]] = {}

        with caplog.at_level("WARNING"):
            await self._route(executor, cycle, self._mixed(spent=False), {"n": 1}, carry)

        (entry,) = carry["task_failed"]
        assert entry == (
            "correction attempt 1: beside the files its other steps emitted, a repair step failed "
            "(qa.test_repair repair-qa: the model timed out (outcome unclassified)) — those files "
            "are verified as the round's repair, without that step's part"
        )
        assert verified.await_args.args[2] == [
            {"name": "backend/routes.py", "content": "def fill(): return 1\n"}
        ]
        assert repair_not_applied_in_round(carry["task_failed"], 1) is False
        assert any("repair-qa: the model timed out" in r.getMessage() for r in caplog.records)
