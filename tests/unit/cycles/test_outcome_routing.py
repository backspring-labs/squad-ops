"""Tests for SIP-0079 outcome routing in DispatchedFlowExecutor.

Covers TaskOutcome-based routing: RETRYABLE_FAILURE retries, SEMANTIC_FAILURE
triggers correction, BLOCKED pauses, SUCCESS resets and checkpoints,
NEEDS_REPLAN from contract aborts immediately, and the D5 fallback table.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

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
from squadops.cycles.task_outcome import TaskOutcome
from squadops.execution.execution_errors import _ExecutionError
from squadops.tasks.models import INPUT_REFUSAL_EVIDENCE, SKILL_STOP_EVIDENCE, TaskResult

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

#: Every correction protocol in production runs under the cycle's squad profile; since
#: 1.8.1 the runner requires one rather than resolving a role to a queue named after it
#: (SIP-0108 §10i item 1).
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


pytestmark = [pytest.mark.domain_orchestration]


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
    """Mock QueuePort bound to the reply router: publishing a ``comms.task``
    auto-delivers the agent's reply (SIP-0094)."""
    mock = AsyncMock()
    mock.ack.return_value = None
    mock.invalidate_queue.return_value = None
    return reply_router.bind(mock)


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
def executor(mock_registry, mock_vault, mock_queue, mock_squad_profile, cycle, run):
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    mock_registry.get_cycle.return_value = cycle
    mock_registry.get_run.return_value = run
    return DispatchedFlowExecutor(
        cycle_registry=mock_registry,
        artifact_vault=mock_vault,
        queue=mock_queue,
        squad_profile=mock_squad_profile,
        task_timeout=5.0,
        reply_router=mock_queue.reply_router,
        project_registry=None,
        campaign_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )


# ---------------------------------------------------------------------------
# Helpers for scripted agent replies
# ---------------------------------------------------------------------------


def _scripted_responder(responses):
    """Build a reply-router responder that returns a different result per
    dispatch (SIP-0094 equivalent of the old per-publish consume side_effect).

    ``responses`` maps dispatch index (0-based, in publish order) to
    (status, outputs, error). Missing indices get status="SUCCEEDED". The
    responder is invoked once per ``comms.task`` publish, so the index advances
    in lockstep with the executor's dispatch sequence — exactly as the old
    consume side_effect's call counter did.
    """
    call_idx = {"n": 0}

    def responder(env):
        idx = call_idx["n"]
        call_idx["n"] += 1
        status, outputs, error = responses.get(
            idx, ("SUCCEEDED", {"summary": "ok", "role": "strat"}, None)
        )
        return TaskResult(
            task_id=env["task_id"],
            status=status,
            outputs=outputs,
            error=error,
        )

    return responder


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestRetryableFailure:
    """RETRYABLE_FAILURE outcome → retry the same task."""

    async def test_retryable_retries_same_task(self, executor, mock_queue, mock_registry):
        """First dispatch fails, retried, succeeds on second attempt."""
        # Publish call 0: first task → FAILED (no outcome_class → RETRYABLE)
        # Publish call 1: retry same task → SUCCEEDED
        # Publish calls 2-6: remaining 4 tasks → SUCCEEDED
        responses = {
            0: ("FAILED", None, "transient"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (fail) + 1 (retry) + 4 (remaining) = 6 publishes
        assert mock_queue.publish.call_count == 6

        # Run should complete successfully
        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.COMPLETED in terminal_statuses

    async def test_retryable_uses_max_task_retries(
        self, executor, mock_queue, mock_registry, cycle
    ):
        """With max_task_retries=3, task gets 3 attempts before SEMANTIC."""
        import dataclasses

        cycle_3 = dataclasses.replace(
            cycle,
            applied_defaults={
                "max_task_retries": 3,
                "correction_steps": ["analyze", "decide", "repair"],
            },
        )
        mock_registry.get_cycle.return_value = cycle_3

        # All dispatches fail → attempt 1,2 = RETRYABLE, attempt 3 = SEMANTIC
        responses = {i: ("FAILED", None, "boom") for i in range(10)}
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 3 (retries) + 2 (correction tasks) = 5 publishes
        assert mock_queue.publish.call_count == 5

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.FAILED in terminal_statuses


class TestSemanticFailure:
    """SEMANTIC_FAILURE → triggers correction protocol."""

    async def test_explicit_semantic_failure_triggers_correction(
        self, executor, mock_queue, mock_registry
    ):
        """Task returns explicit SEMANTIC_FAILURE → correction protocol runs."""
        outputs_with_semantic = {
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "summary": "bad output",
            "role": "strat",
        }
        # Dispatch 0: FAILED with SEMANTIC_FAILURE outcome
        # Dispatches 1-2: correction tasks (analyze_failure + correction_decision)
        responses = {
            0: ("FAILED", outputs_with_semantic, "semantic error"),
            1: ("FAILED", None, "correction failed"),
            2: ("FAILED", None, "correction failed"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (task) + 2 (correction) = 3 publishes (no retry for explicit outcome)
        assert mock_queue.publish.call_count == 3

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.FAILED in terminal_statuses


class TestBlockedOutcome:
    """BLOCKED outcome → run transitions to PAUSED."""

    async def test_blocked_pauses_run(self, executor, mock_queue, mock_registry):
        """Task returns BLOCKED outcome → run transitions to PAUSED."""
        outputs_blocked = {
            "outcome_class": TaskOutcome.BLOCKED,
            "summary": "waiting for approval",
            "role": "strat",
        }
        responses = {
            0: ("FAILED", outputs_blocked, "blocked"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Only 1 publish (blocked on first task)
        assert mock_queue.publish.call_count == 1

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.PAUSED in terminal_statuses


class TestSuccessOutcome:
    """SUCCESS → checkpoint saved."""

    async def test_success_checkpoints(self, executor, mock_queue, mock_registry):
        """Each successful task triggers a checkpoint save."""
        # All 5 tasks succeed
        mock_queue.reply_router.responder = _scripted_responder({})

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 5 tasks → 5 checkpoint saves
        assert mock_registry.save_checkpoint.call_count == 5

    async def test_success_after_retry_still_checkpoints(self, executor, mock_queue, mock_registry):
        """Task fails once (retried), then succeeds → checkpoint saved."""
        responses = {
            0: ("FAILED", None, "transient"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 5 successful tasks → 5 checkpoints (retry failure doesn't checkpoint)
        assert mock_registry.save_checkpoint.call_count == 5


class TestNeedReplanFromContract:
    """NEEDS_REPLAN from governance.define_done → immediate abort (D9)."""

    async def test_contract_failure_aborts_immediately(
        self, executor, mock_queue, mock_registry, run
    ):
        """Contract task failure → no correction protocol, immediate abort."""
        import dataclasses

        run_impl = dataclasses.replace(run, workload_type="implementation")
        mock_registry.get_run.return_value = run_impl

        outputs_replan = {
            "outcome_class": TaskOutcome.NEEDS_REPLAN,
            "summary": "contract parse failed",
            "role": "lead",
        }
        responses = {
            0: ("FAILED", outputs_replan, "parse error"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Only 1 publish — contract failure is immediate abort
        assert mock_queue.publish.call_count == 1

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.FAILED in terminal_statuses


class TestFallbackTable:
    """D5 fallback table: None outcome_class → RETRYABLE first, SEMANTIC after."""

    async def test_none_outcome_first_failure_retries(self, executor, mock_queue, mock_registry):
        """First unclassified failure → RETRYABLE → retry."""
        # First dispatch fails (no outcome), second succeeds, rest succeed
        responses = {
            0: ("FAILED", None, "transient"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (fail) + 1 (retry succeeds) + 4 (remaining) = 6
        assert mock_queue.publish.call_count == 6
        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.COMPLETED in terminal_statuses

    async def test_exhausted_retries_becomes_semantic(self, executor, mock_queue, mock_registry):
        """All retries exhausted → SEMANTIC_FAILURE → correction → abort."""
        responses = {i: ("FAILED", None, "boom") for i in range(10)}
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 2 (retries) + 2 (correction) = 4
        assert mock_queue.publish.call_count == 4

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.FAILED in terminal_statuses


class TestInputRefusal:
    """#2553: a handler that refused its inputs refuses the same envelope again, so the run fails
    at once, naming why. ``cyc_50354cfc8dbb`` retried it, then ran two correction rounds and failed
    "Max correction attempts (2) exhausted", with the reason in no log or record."""

    async def test_a_refused_envelope_fails_the_run_with_no_retry_or_correction(
        self, executor, mock_queue, mock_registry
    ):
        refusal = "'artifact_contents' or 'artifact_vault' is required for build tasks"
        refused_ids: list[str] = []

        def responder(env):
            refused_ids.append(env["task_id"])
            return TaskResult(
                task_id=env["task_id"],
                status="FAILED",
                error=f"Validation failed: {refusal}",
                execution_evidence={INPUT_REFUSAL_EVIDENCE: [refusal]},
            )

        mock_queue.reply_router.responder = responder

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # one dispatch: no retry of the same envelope, and no analysis or repair after it
        assert mock_queue.publish.call_count == 1
        [failed] = [
            c for c in mock_registry.update_run_status.call_args_list
            if c.args[1] == RunStatus.FAILED
        ]  # fmt: skip
        assert "refused its inputs" in failed.kwargs["failure_reason"]
        assert refusal in failed.kwargs["failure_reason"]
        # #2553's remainder: the run's recorded ending names the refusal, so its attribution
        # reads input_contract_failure rather than an unknown ending.
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal == RunTerminalDecision(
            kind=TerminalKind.INPUT_REFUSED, task_id=refused_ids[0]
        )

    async def test_a_task_stopped_by_its_skill_ends_the_run_carrying_the_stop(
        self, executor, mock_queue, mock_registry
    ):
        """SIP-0116 §17o. Bug caught: a stopped task retried (the model asked again for what its
        skill refused) or sent to correction (a repair with no defect to mend), and a run whose
        ending doesn't say which skill stopped it or with what line."""
        stop = {
            "skillset": "roblox-luau-dev",
            "skill": "luau-gameplay",
            "opening": "saved data:",
            "line": "saved data: coins would be renamed",
        }
        stopped_ids: list[str] = []

        def responder(env):
            stopped_ids.append(env["task_id"])
            return TaskResult(
                task_id=env["task_id"],
                status="FAILED",
                error="stopped by the skill roblox-luau-dev/luau-gameplay: " + stop["line"],
                execution_evidence={SKILL_STOP_EVIDENCE: stop},
            )

        mock_queue.reply_router.responder = responder

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert mock_queue.publish.call_count == 1
        [failed] = [
            c for c in mock_registry.update_run_status.call_args_list
            if c.args[1] == RunStatus.FAILED
        ]  # fmt: skip
        assert (
            "was stopped by the skill roblox-luau-dev/luau-gameplay: saved data: coins would be "
            "renamed" in failed.kwargs["failure_reason"]
        )
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal == RunTerminalDecision(
            kind=TerminalKind.SKILL_STOPPED, task_id=stopped_ids[0], skill_stop=stop
        )

    async def test_a_task_whose_model_server_stayed_away_ends_the_run_as_infrastructure(
        self, executor, mock_queue, mock_registry
    ):
        """#3799. Bugs caught: the absent server asked again by a retry and by a correction, which
        then blames the squad, and a pause, which leaves a Campaign waiting with nobody told."""
        away = {
            "reason": "model_server_away",
            "waited_seconds": 900,
            "message": "Failed to connect to the engine, away for 900 s",
        }

        mock_queue.reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"],
            status="FAILED",
            error=away["message"],
            outputs={"outcome_class": TaskOutcome.BLOCKED, "infrastructure_block": away},
        )

        await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert mock_queue.publish.call_count == 1
        last = mock_registry.update_run_status.call_args_list[-1]
        assert last.args[1] == RunStatus.FAILED
        assert "had no model server: " + away["message"] in last.kwargs["failure_reason"]
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal.kind == TerminalKind.INFRASTRUCTURE_FAILED
        assert summary.terminal.failure_classification == "model_server_away"

    @pytest.mark.parametrize("campaign_id", [None, "cmp_000000000001"])
    async def test_a_prompt_past_the_served_window_waits_for_a_person_only_where_there_is_one(
        self, executor, mock_queue, mock_registry, campaign_id
    ):
        """SIP-0111 §5.2 and #3809. Bugs caught: the task asked again with the same prompt; a
        person's run ended, instead of left for them to resume; or a Campaign's run paused, which
        the Campaign doesn't hear, so that it waits for good and tells nobody."""
        cycle = mock_registry.get_cycle.return_value
        mock_registry.get_cycle.return_value = dataclasses.replace(cycle, campaign_id=campaign_id)
        mock_queue.reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"],
            status="FAILED",
            error="too long",
            outputs={
                "outcome_class": TaskOutcome.BLOCKED,
                "infrastructure_block": {"reason": "context_overflow", "message": "too long"},
            },
        )

        await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert mock_queue.publish.call_count == 1
        last = mock_registry.update_run_status.call_args_list[-1]
        if campaign_id is None:
            assert last.args[1] == RunStatus.PAUSED
            return
        assert last.args[1] == RunStatus.FAILED
        assert last.kwargs["failure_reason"].endswith("blocked: too long")
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal.kind == TerminalKind.INFRASTRUCTURE_FAILED
        assert summary.terminal.failure_classification == "task_blocked"

    async def test_a_failure_without_a_refusal_still_retries(
        self, executor, mock_queue, mock_registry
    ):
        """The fast path reads only the refusal's evidence: other evidence keeps D5's retry."""
        call = {"n": 0}

        def responder(env):
            call["n"] += 1
            if call["n"] == 1:
                return TaskResult(
                    task_id=env["task_id"], status="FAILED", error="transient",
                    execution_evidence={"stderr": "connection reset"},
                )  # fmt: skip
            return TaskResult(
                task_id=env["task_id"],
                status="SUCCEEDED",
                outputs={"summary": "ok", "role": "strat"},
            )

        mock_queue.reply_router.responder = responder

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert mock_queue.publish.call_count == 6
        assert RunStatus.COMPLETED in [
            c.args[1] for c in mock_registry.update_run_status.call_args_list
        ]


class TestNeedsRepairOutcome:
    """NEEDS_REPAIR outcome → triggers correction protocol."""

    async def test_needs_repair_triggers_correction(self, executor, mock_queue, mock_registry):
        """Explicit NEEDS_REPAIR → correction protocol."""
        outputs_repair = {
            "outcome_class": TaskOutcome.NEEDS_REPAIR,
            "summary": "needs fix",
            "role": "strat",
        }
        responses = {
            0: ("FAILED", outputs_repair, "repair needed"),
            1: ("FAILED", None, "corr"),
            2: ("FAILED", None, "corr"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 1 (task) + 2 (correction tasks) = 3
        assert mock_queue.publish.call_count == 3

        status_calls = mock_registry.update_run_status.call_args_list
        terminal_statuses = [c.args[1] for c in status_calls]
        assert RunStatus.FAILED in terminal_statuses


class TestAcceptPatch:
    """#389: a behaviorally-verified patch is accepted without re-dispatching
    the generative task (re-dispatch re-rolls artifacts and clobbers repairs)."""

    def _failed_builder_result(self):
        return TaskResult(
            task_id="task_5",
            status="FAILED",
            outputs={
                "artifacts": [
                    {"name": "qa_handoff.md", "content": "# QA Handoff\n## How to Run\n"}
                ],
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="acceptance failed",
        )

    def _builder_envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_5",
            agent_id="bob",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="builder.assemble",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "resolved_config": {},
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "qa_handoff.md", "pattern": "## How to Test"},
                        severity="error",
                        description="Contains How to Test section",
                    )
                ],
            },
            metadata={"role": "builder"},
        )

    def _failed_builder_result_1318(self):
        """The 1.7.2 roll-1 shape, on the post-#1312 contract: the builder omitted a
        declared deliverable, so the framework spine row failed on the pre-patch tree."""
        return TaskResult(
            task_id="task_5",
            status="FAILED",
            outputs={
                "artifacts": [
                    {"name": "Dockerfile", "content": "FROM python:3.12\n"},
                    {
                        "name": "typed_check_evaluation_task_4.json",
                        "type": "typed_check_evaluation",
                        "content": '{"evaluated_at": "pre-patch"}',
                    },
                ],
                "validation_result": {
                    "checks": [
                        {"check": "required_files", "passed": False, "missing": ["start.sh"]},
                    ]
                },
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="acceptance failed",
        )

    def _builder_envelope_1318(self):
        import dataclasses as _dc

        from squadops.cycles.implementation_plan import TypedCheck

        return _dc.replace(
            self._builder_envelope(),
            inputs={
                "resolved_config": {},
                # #1312: the deliverable set IS the builder repair's blocking criterion
                # now that the handoff's `sections_present` row is retired. `start.sh`
                # stands where `qa_handoff.md` stood in the 1.7.2 roll-1 shape: declared,
                # not emitted, supplied by the patch.
                "expected_artifacts": ["Dockerfile", "start.sh"],
                "acceptance_criteria": [
                    TypedCheck(
                        check="container_packaging",
                        params={"file": "Dockerfile"},
                        severity="warning",
                        description="packaging findings",
                        id="packaging:Dockerfile",
                    )
                ],
            },
        )

    async def test_a_contentless_builder_attempt_still_gets_its_spine_row_from_the_patch(
        self, executor
    ):
        """#1364: 1.7.3 counted roll 1 (`cyc_af7dd4ad95b0`). The builder's first emission was
        contentless — no artifacts, no rows — the repair supplied both files, the patch
        verified, the app booted, and the run was `blocked_unverified`: #1318 re-derived
        `required_files` only when the failed attempt had CARRIED the row, and an attempt
        that wrote nothing carried nothing. The row is the builder's by contract."""
        from squadops.cycles.verification_integrity import aggregate_verification
        from squadops.cycles.verification_normalize import normalize_task_checks

        contentless = TaskResult(
            task_id="task_5",
            status="FAILED",
            outputs={"artifacts": [], "validation_result": {"checks": []}},
            error="no fenced blocks",
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope_1318(),
            contentless,
            [
                {"name": "Dockerfile", "content": "FROM python:3.12\n"},
                {"name": "start.sh", "content": "#!/bin/sh\nexec uvicorn backend.main:app\n"},
            ],
            holder,
        )
        assert action == "accept_patch"
        rows = holder["patched_result"].outputs["validation_result"]["checks"]
        spine = [r for r in rows if r.get("check") == "required_files"]
        assert spine and spine[0]["passed"] is True and spine[0]["missing"] == [], rows
        ledger = [
            *normalize_task_checks(contentless.outputs, subject="task_5"),
            *normalize_task_checks(holder["patched_result"].outputs, subject="task_5"),
        ]
        summary = aggregate_verification(ledger)
        assert summary.verdict.value == "accepted", (
            f"{summary.verdict.value}: failed={summary.failed} unverified={summary.unverified}"
        )

    async def test_a_task_type_that_never_carries_the_row_gets_none_invented(self, executor):
        """The other half of #1318's rule stands: a dev task declaring expected artifacts and
        carrying no rows is not handed a `required_files` row it never emits."""
        import dataclasses as _dc

        from squadops.cycles.implementation_plan import TypedCheck

        # Its own blocking criterion, because #1312's deliverable row is guarded by
        # `emits_required_files` and a dev task therefore has none — without a criterion
        # of its own the repair would be `no_executed_blocking_checks`, which is a
        # different verdict and would not test what this test names.
        dev = _dc.replace(
            self._builder_envelope_1318(),
            task_type="development.develop",
            metadata={"role": "dev"},
            inputs={
                "resolved_config": {},
                "expected_artifacts": ["README.md"],
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "README.md", "pattern": "## Configuration"},
                        severity="error",
                        description="documents its configuration",
                    )
                ],
            },
        )
        contentless = TaskResult(
            task_id="task_5",
            status="FAILED",
            outputs={"artifacts": [], "validation_result": {"checks": []}},
            error="no fenced blocks",
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            dev,
            contentless,
            [{"name": "README.md", "content": "# App\n\n## Configuration\nSet PORT.\n"}],
            holder,
        )
        assert action == "accept_patch"
        rows = holder["patched_result"].outputs["validation_result"]["checks"]
        assert [r for r in rows if r.get("check") == "required_files"] == []

    async def test_an_accepted_patch_supersedes_the_failed_attempts_rows(self, executor):
        """#1318, through the executor's own accept-patch caller.

        1.7.2 counted roll 1 (`cyc_e33939eda950`): the patch wrote a `qa_handoff.md` that
        satisfies the criterion, `patch_verification` logged `status=passed failed=-`, and
        the run was still `rejected`. The ledger supersedes on
        ``(check_id, subject, criterion_id)`` (#1021) and the patch row carried no
        criterion id, while nothing on the patch path re-emitted `required_files` at all —
        so both pre-patch failures stayed the final state.

        This enters at ``_try_accept_patch`` — the caller ``_handle_task_outcome`` uses on
        a live cycle — and asserts the verdict over the ledger sequence the executor
        actually records: the failed result, then the corrected one.
        """
        from squadops.cycles.verification_integrity import aggregate_verification
        from squadops.cycles.verification_normalize import normalize_task_checks

        failed = self._failed_builder_result_1318()
        # #2612: the corrected result is the failed one, so a removal it made is stored with it.
        failed.outputs["deletions"] = ["old_start.sh"]
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope_1318(),
            failed,
            [{"name": "start.sh", "content": "#!/bin/sh\nexec uvicorn backend.main:app\n"}],
            holder,
        )
        assert action == "accept_patch"
        corrected = holder["patched_result"]
        assert corrected.outputs["deletions"] == ["old_start.sh"]
        rows = corrected.outputs["validation_result"]["checks"]

        # The spine row is re-derived from the PATCHED set, and it passes.
        spine = [r for r in rows if r.get("check") == "required_files"]
        assert spine and spine[0]["passed"] is True, rows
        assert spine[0]["missing"] == []
        assert spine[0]["required"] == ["Dockerfile", "start.sh"]

        # The failed attempt's evidence artifact is not re-stored (no retest ran).
        names = {a.get("name") for a in corrected.outputs["artifacts"]}
        assert "typed_check_evaluation_task_4.json" not in names
        assert "start.sh" in names

        # The verdict over the sequence the executor records (failed, then corrected).
        ledger = [
            *normalize_task_checks(failed.outputs, subject="task_5"),
            *normalize_task_checks(corrected.outputs, subject="task_5"),
        ]
        summary = aggregate_verification(ledger)
        assert summary.verdict.value == "accepted", (
            f"{summary.verdict.value}: failed={summary.failed} unverified={summary.unverified}"
        )

    async def test_a_patch_that_does_not_supply_the_required_file_still_fails(self, executor):
        """The floor: superseding must not launder a deliverable the patch never wrote.

        Same shape, but the patch touches only the Dockerfile — the re-derived spine row
        must report the startup script still missing rather than crediting the task, and
        since #1312 the deliverable row is also the repair's own blocking criterion, so
        the patch is rejected rather than accepted with a failing row.
        """
        holder: dict = {}
        await executor._try_accept_patch(
            self._builder_envelope_1318(),
            self._failed_builder_result_1318(),
            [{"name": "Dockerfile", "content": "FROM python:3.12\nRUN true\n"}],
            holder,
        )
        corrected = holder.get("patched_result")
        if corrected is None:
            return  # patch rejected outright — also a correct outcome, never a false accept
        spine = [
            r
            for r in corrected.outputs["validation_result"]["checks"]
            if r.get("check") == "required_files"
        ]
        assert spine and spine[0]["passed"] is False
        assert spine[0]["missing"] == ["start.sh"]

    async def test_verified_patch_accepted_with_corrected_result(self, executor):
        """Bug caught: verified repairs re-dispatched into a re-roll — the
        cyc_6841d75f167c oscillation that starved the correction budget."""
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope(),
            self._failed_builder_result(),
            [{"name": "qa_handoff.md", "content": "# QA Handoff\n## How to Test\nok\n"}],
            holder,
        )

        assert action == "accept_patch"
        corrected = holder["patched_result"]
        assert corrected.status == "SUCCEEDED"
        assert corrected.error is None
        assert corrected.outcome_class is None
        assert "outcome_class" not in corrected.outputs
        # The repaired artifact supersedes the broken generation.
        by_name = {a["name"]: a["content"] for a in corrected.outputs["artifacts"]}
        assert "## How to Test" in by_name["qa_handoff.md"]
        # Executed-passed evidence in the shape normalize_task_checks reads.
        checks = corrected.outputs["validation_result"]["checks"]
        assert checks and all(c["status"] == "passed" for c in checks)
        assert corrected.outputs["validation_result"]["patch_verified"] is True

    async def test_failed_verification_falls_back_to_continue(self, executor):
        """Bug caught: accepting a repair that still violates the contract —
        a false green at the task level."""
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope(),
            self._failed_builder_result(),
            [{"name": "qa_handoff.md", "content": "# QA Handoff\nstill missing sections\n"}],
            holder,
        )
        assert action == "continue"
        assert "patched_result" not in holder

    async def test_no_repair_artifacts_falls_back_to_continue(self, executor):
        """Bug caught: 'verifying' an empty patch against the broken original
        (which would fail) or worse, against nothing (which could pass)."""
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope(), self._failed_builder_result(), [], holder
        )
        assert action == "continue"
        assert holder == {}

    async def test_unverifiable_contract_is_not_accepted_and_is_not_retried(self, executor):
        """Bug caught: accepting a patch with no typed criteria — zero executed evidence
        (the §6.2 false-green shape). Still not accepted; since #1221 it also stops
        retrying, because no later round can produce a verdict either."""
        import dataclasses as _dc

        envelope = self._builder_envelope()
        envelope = _dc.replace(
            envelope, inputs={"resolved_config": {}, "acceptance_criteria": ["prose only"]}
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            envelope,
            self._failed_builder_result(),
            [{"name": "qa_handoff.md", "content": "# QA Handoff\n## How to Test\n"}],
            holder,
        )
        assert action == "break_correction"
        assert holder == {}, "still fail-closed: the patch is not accepted"


class TestAcceptPatchRetest:
    """#456: a qa.test-class patch (failed outputs carry ``test_result``) must
    re-execute the repaired suite before acceptance — tests_pass is synthesized
    from test_result, so accepting with the stale one records the pre-repair
    failure as the check's final state (run_8c14a430ad1c false-red)."""

    def _failed_qa_result(self):
        return TaskResult(
            task_id="task_9",
            status="FAILED",
            outputs={
                "artifacts": [
                    {
                        "name": "tests/test_api.py",
                        "content": "def test_x():\n    assert 0\n",
                        "type": "test",
                    },
                    {"name": "test_report.md", "content": "exit 1", "type": "test_report"},
                ],
                "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                "validation_result": {"passed": False, "checks": []},
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="tests failed",
        )

    def _qa_envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_9",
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
                "resolved_config": {},
                "artifact_contents": {"src/main.py": "def main():\n    pass\n"},
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "tests/test_api.py", "pattern": "def test_"},
                        severity="error",
                        description="Suite defines tests",
                    )
                ],
            },
            metadata={"role": "qa"},
        )

    def _repair(self):
        return [{"name": "tests/test_api.py", "content": "def test_x():\n    assert 1\n"}]

    def _retest_success(self):
        return TaskResult(
            task_id="retest-run_001-00-qa.test",
            status="SUCCEEDED",
            outputs={
                "test_result": {"executed": True, "exit_code": 0, "tests_passed": True},
                "validation_result": {
                    "passed": True,
                    "checks": [{"check": "frontend_build", "passed": True}],
                },
            },
        )

    def _kwargs(self, cycle):
        return {
            "run_id": "run_001",
            "cycle": cycle,
            "correction_attempts": 0,
            "prior_outputs": {},
            "all_artifact_refs": [],
            "stored_artifacts": [],
            "completed_task_ids": [],
            "plan_delta_refs": [],
            "profile": None,
            "flow_run_id": None,
        }

    async def test_retest_pass_accepts_with_fresh_evidence(self, executor, cycle):
        """Bug caught (run_8c14a430ad1c): patched result keeping the stale
        exit-1 test_result — the ledger's final tests_pass state stays failed."""
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest_success()
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(),
            self._failed_qa_result(),
            self._repair(),
            holder,
            **self._kwargs(cycle),
        )

        assert action == "accept_patch"
        corrected = holder["patched_result"]
        # Fresh behavioral evidence supersedes the stale failure.
        assert corrected.outputs["test_result"]["tests_passed"] is True
        assert corrected.outputs["test_result"]["exit_code"] == 0
        # Retest rows (frontend_build) ride along with the typed rows.
        checks = corrected.outputs["validation_result"]["checks"]
        assert any(c.get("check") == "frontend_build" for c in checks)
        # The retest received the patched (overlaid) suite, not the broken one.
        call = executor._correction_runner.reexecute_repaired_suite.await_args
        patched = call.args[3]
        by_name = {a["name"]: a["content"] for a in patched}
        assert "assert 1" in by_name["tests/test_api.py"]
        # #1111: the retest produced no report of its own, so the FAILED run's
        # test_report.md is dropped from what the task re-stores — never re-stored
        # in its failed form beside a passing retest.
        stored = {a["name"]: a for a in corrected.outputs["artifacts"]}
        assert "test_report.md" not in stored
        assert "assert 1" in stored["tests/test_api.py"]["content"]

    async def test_passing_retest_report_is_what_the_task_stores(self, executor, cycle):
        """Bug caught (#1111, 1.6.5 FastAPI+React roll 1 `cyc_b9296c255dfc`): at 03:15:08Z
        the retest stored its passing report under its own id and, 20 ms later, the
        accepted patch re-stored the task's FAILED test_report.md and typed-check
        evaluation under the task id. The next analysis read the failure and sent
        round 1 at a file the repair had already fixed."""
        retest = self._retest_success()
        retest.outputs["artifacts"] = [
            {
                "name": "tests/test_api.py",
                "content": "def test_x():\n    assert 1\n",
                "type": "test",
            },
            {"name": "test_report.md", "content": "11 passed", "type": "test_report"},
        ]
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(return_value=retest)
        failed = self._failed_qa_result()
        failed.outputs["artifacts"].append(
            {
                "name": "typed_check_evaluation_task_9.json",
                "content": '{"passed": false}',
                "type": "typed_check_evaluation",
            }
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(), failed, self._repair(), holder, **self._kwargs(cycle)
        )

        assert action == "accept_patch"
        stored = {a["name"]: a for a in holder["patched_result"].outputs["artifacts"]}
        assert stored["test_report.md"]["content"] == "11 passed"
        assert "typed_check_evaluation_task_9.json" not in stored
        # Work product is the repaired suite; the retest's copy is not added twice.
        assert list(stored) == ["tests/test_api.py", "test_report.md"]
        assert "assert 1" in stored["tests/test_api.py"]["content"]

    async def test_retest_failure_falls_back_to_continue(self, executor, cycle):
        """Bug caught: accepting a repair whose suite still fails when
        re-executed — typed rows alone said yes."""
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=TaskResult(
                task_id="retest",
                status="FAILED",
                outputs={"test_result": {"executed": True, "exit_code": 1, "tests_passed": False}},
                error="still failing",
            )
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(),
            self._failed_qa_result(),
            self._repair(),
            holder,
            **self._kwargs(cycle),
        )
        assert action == "continue"
        assert "patched_result" not in holder

    @staticmethod
    def _suite_row(*titles: str) -> dict:
        """A failing ``tests_pass`` row as the runner writes it, one identity per failing test."""
        return {
            "check": "tests_pass",
            "passed": False,
            "executed": True,
            "exit_code": 1,
            "tests_passed": False,
            "runner": "pytest",
            "failing_tests": [f"tests/test_api.py::{title}" for title in titles],
        }

    def _round_failing(self, *titles: str, extra_rows: tuple = ()) -> TaskResult:
        result = self._failed_qa_result()
        result.outputs["validation_result"] = {
            "passed": False,
            "checks": [self._suite_row(*titles), *extra_rows],
        }
        result.outputs["artifacts"].append(
            {
                "name": "typed_check_evaluation_task_9.json",
                "content": '{"passed": false}',
                "type": "typed_check_evaluation",
            }
        )
        return result

    def _retest_failing(self, *titles: str) -> TaskResult:
        return TaskResult(
            task_id="retest-run_001-00-qa.test",
            status="FAILED",
            outputs={
                "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                "validation_result": {"passed": False, "checks": [self._suite_row(*titles)]},
            },
            error="Repaired suite still fails (exit 1)",
        )

    async def test_a_retest_that_clears_some_failures_and_adds_none_is_kept(self, executor, cycle):
        """Bug caught (#1522, 1.7.5 React roll 3 `cyc_89153929749f`): round 0's repair cleared
        three of seven failures on its own retest and was thrown away, so the task re-ran
        against the unrepaired tree and the next round measured the original app."""
        from squadops.cycles.patch_verification import candidate_revision_id
        from squadops.execution.patch_acceptance import (
            KEEP_PROGRESS,
            KEPT_ARTIFACTS_KEY,
            KEPT_NEXT_FAILURE_KEY,
            KEPT_OUTPUTS_KEY,
        )

        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest_failing("c")
        )
        holder: dict = {}
        carry: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(),
            self._round_failing("a", "b", "c"),
            self._repair(),
            holder,
            repair_rejection_carry=carry,
            **self._kwargs(cycle),
        )

        assert action == KEEP_PROGRESS
        # Nothing renders a pass: the task still fails until a run of it passes.
        assert "patched_result" not in holder
        kept = holder[KEPT_ARTIFACTS_KEY]
        # The repaired suite is kept; the failed attempt's evidence is not (#1111, #1318).
        assert [(a["name"], "assert 1" in a["content"]) for a in kept] == [
            ("tests/test_api.py", True)
        ]
        assert holder[KEPT_OUTPUTS_KEY]["validation_result"] == {
            "persisted_revision_id": candidate_revision_id({}, kept)
        }
        # The next round starts from the retest: the task run on the kept tree, under its id.
        next_failure = holder[KEPT_NEXT_FAILURE_KEY]
        assert (next_failure.task_id, next_failure.status) == ("task_9", "FAILED")
        [row] = next_failure.outputs["validation_result"]["checks"]
        assert row["failing_tests"] == ["tests/test_api.py::c"]
        # The next round is told the repair was kept, and not as a refusal (#1129's reader).
        [entry] = carry["task_9"]
        assert entry.startswith(
            "correction attempt 0: repaired suite retest cleared 2 of 3 failure(s) and added none"
        )

    async def test_a_kept_repair_keeps_the_failed_tasks_removals(self, executor, cycle):
        """#2612. The next round starts from the retest, whose result carries no removal. Bug
        caught: a removal the failed task made lost with a kept round, so the file stays in a
        candidate the task's author meant to drop it from."""
        from squadops.execution.patch_acceptance import KEPT_OUTPUTS_KEY

        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest_failing("c")
        )
        failed = self._round_failing("a", "b", "c")
        failed.outputs["deletions"] = ["tests/test_old.py"]
        holder: dict = {}
        await executor._try_accept_patch(
            self._qa_envelope(),
            failed,
            self._repair(),
            holder,
            repair_rejection_carry={},
            **self._kwargs(cycle),
        )

        assert holder[KEPT_OUTPUTS_KEY]["deletions"] == ["tests/test_old.py"]

    @pytest.mark.parametrize(
        "round_titles, retest_titles, round_extra",
        [
            (("a", "b"), ("b", "d"), ()),
            (("a", "b"), ("a", "b"), ()),
            (
                ("a", "b"),
                ("b",),
                ({"check": "frontend_build", "passed": False, "executed": True},),
            ),
        ],
        ids=["added-a-failure", "cleared-nothing", "retest-never-built-the-frontend"],
    )
    async def test_a_retest_that_cannot_be_trusted_as_progress_is_still_discarded(
        self, executor, cycle, round_titles, retest_titles, round_extra
    ):
        """Bug caught: pf-31 Fix E's hazard, a candidate that is not strictly better superseding
        the accepted state. A new failure, no change, or a check the retest never evaluated
        (its absence would read as cleared) each keep today's path: discard and re-dispatch."""
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest_failing(*retest_titles)
        )
        holder: dict = {}
        carry: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(),
            self._round_failing(*round_titles, extra_rows=round_extra),
            self._repair(),
            holder,
            repair_rejection_carry=carry,
            **self._kwargs(cycle),
        )

        assert action == "continue"
        assert holder == {}
        [entry] = carry["task_9"]
        assert "repaired suite retest FAILED" in entry

    _PROBE = "vc-probe-api-runs-ordered"

    def _probe_row(self, reason: str) -> dict:
        # As ``probe_check_rows`` writes it: a status and no ``passed``.
        return {
            "check": self._PROBE,
            "status": "failed",
            "reason": reason,
            "criterion_id": self._PROBE,
        }

    def _with_rows(self, result: TaskResult, *rows: dict) -> TaskResult:
        result.outputs["validation_result"]["checks"].extend(rows)
        return result

    @pytest.mark.parametrize(
        "declared, changed_row, kept, why",
        [
            (True, "probe", True, ""),
            (False, "probe", False, "added=vc-probe-api-runs-ordered"),
            (True, "typed", False, "added=acceptance:endpoint_defined"),
        ],
        ids=["declared-probe-kept", "undeclared-probe-discarded", "typed-check-discarded"],
    )
    async def test_a_check_still_failing_for_a_new_reason_is_progress_only_for_a_probe(
        self, executor, cycle, caplog, declared, changed_row, kept, why
    ):
        """Bug caught (#2340, R5's Next.js `cyc_8174805a98ca`): the repair added the run's id and
        cleared six of seven failures, but the ordering probe it half-fixed then failed for its
        next reason, read as a failure the repair added, and the repair was discarded. A probe
        stops at its first failed assertion, so the task's declared probes compare without
        their reason; any other check keeps its reason, since it may be one the repair broke
        a new way."""
        from squadops.execution.patch_acceptance import KEEP_PROGRESS

        if changed_row == "probe":
            before = self._probe_row("response missing key(s): ['id']")
            after = self._probe_row("not ordered: dateTime")
        else:
            before = {"check": "acceptance:endpoint_defined", "passed": False, "reason": "missing"}
            after = {"check": "acceptance:endpoint_defined", "passed": False, "reason": "wrong"}
        envelope = self._qa_envelope()
        if declared:
            envelope.inputs["contract_probes"] = [{"id": self._PROBE}]
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._with_rows(self._retest_failing("b"), after)
        )
        holder: dict = {}
        carry: dict = {}
        with caplog.at_level("INFO", logger="squadops.execution.patch_acceptance"):
            action = await executor._try_accept_patch(
                envelope,
                self._round_failing("a", "b", extra_rows=(before,)),
                self._repair(),
                holder,
                repair_rejection_carry=carry,
                **self._kwargs(cycle),
            )

        [entry] = carry["task_9"]
        if kept:
            assert action == KEEP_PROGRESS
            assert entry.startswith(
                "correction attempt 0: repaired suite retest cleared 1 of 3 failure(s) and added none"
            )
        else:
            assert action == "continue"
            assert "repaired suite retest FAILED" in entry
            [refused] = [
                r.getMessage() for r in caplog.records if "progress_not_kept" in r.getMessage()
            ]
            # #2306: the refusal names the check that changed.
            assert refused.startswith(f"progress_not_kept task=task_9 why={why} round=[")

    @staticmethod
    def _rows_result(*rows: dict, retest: bool) -> TaskResult:
        """A qa result whose ``validation_result`` carries exactly ``rows``."""
        return TaskResult(
            task_id="retest-run_001-00-qa.test" if retest else "task_9",
            status="FAILED",
            outputs={
                "artifacts": []
                if retest
                else [
                    {
                        "name": "tests/test_api.py",
                        "content": "def test_x():\n    assert 0\n",
                        "type": "test",
                    },
                ],
                "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                "validation_result": {"passed": False, "checks": list(rows)},
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="tests failed",
        )

    @staticmethod
    def _suite(*titles: str, broken: bool = False, traceback: str = "") -> dict:
        row = {
            "check": "tests_pass",
            "passed": False,
            "executed": True,
            "exit_code": 2 if broken else 1,
            "runner": "pytest",
            "suite_broken": broken,
            "failing_tests": [
                f"tests/test_api.py::{t}" if t else "tests/test_api.py" for t in titles
            ],
        }
        if traceback:
            row["app_traceback"] = traceback
        return row

    #: The envelope's own criterion, failing, as ``acceptance_evaluation`` writes its row.
    _TYPED_ROW = {
        "check": "acceptance:regex_match",
        "status": "failed",
        "passed": False,
        "reason": "match_count=0",
        "params": {"file": "tests/test_api.py", "pattern": "def test_"},
    }

    @pytest.mark.parametrize(
        "shape, retest_titles, said",
        [
            # be3caea2's shape: the app errored on every test, and the repair fixed that.
            (
                "app-error",
                ("a", "b"),
                "cleared 0 of 2 failure(s) and added none "
                "(category:app_error->executed_and_failed got better)",
            ),
            # 56d6ead9's shape: the suite never loaded, and a typed check failed beside it.
            (
                "unloaded",
                ("a", "b", "c"),
                "cleared 2 of 2 failure(s) and added none, and ran 3 failing test(s) the round "
                "never reached (suite:tests_pass got better)",
            ),
        ],
        ids=["the-app-stopped-erroring", "the-suite-loads-and-a-typed-check-passed-verification"],
    )
    async def test_progress_the_row_facts_hid_is_kept_at_the_acceptance_entry(
        self, executor, cycle, shape, retest_titles, said
    ):
        """Bug caught (#2306): the round's category rode every test's element and a test the
        round never ran read as one the repair added, so a repair that cleared an app error, or
        made a suite load, was discarded and the task re-rolled. The typed check is the
        envelope's own criterion: patch verification passed it before the retest ran, so the
        retest, which runs only the suite, still counts it as evaluated."""
        from squadops.execution.patch_acceptance import KEEP_PROGRESS

        if shape == "app-error":
            round_rows = [self._suite("a", "b", traceback="Traceback: AttributeError")]
        else:
            round_rows = [self._suite("", broken=True), self._TYPED_ROW]
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._rows_result(self._suite(*retest_titles), retest=True)
        )
        holder: dict = {}
        carry: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(),
            self._rows_result(*round_rows, retest=False),
            self._repair(),
            holder,
            repair_rejection_carry=carry,
            **self._kwargs(cycle),
        )

        assert action == KEEP_PROGRESS
        [entry] = carry["task_9"]
        assert entry.startswith(f"correction attempt 0: repaired suite retest {said} — the repair")

    def test_only_a_criterion_verification_ran_and_passed_counts_as_evaluated(self):
        """Bug caught (#2306): a typed criterion counts as evaluated by the retest when the
        patch's verification passed it. A row verification skipped (a file the patch doesn't
        carry, or a check the runtime API can't execute) or failed at warning severity is no
        evidence it now holds, and two criteria of one check on two files are two criteria."""
        from squadops.cycles.correction_signature import criterion_identity
        from squadops.cycles.patch_verification import PatchCheckRecord, PatchVerification
        from squadops.execution.patch_acceptance import _verified_criteria

        on = {"file": "app/a.py", "pattern": "x"}
        verification = PatchVerification(
            status="passed",
            checks=(
                PatchCheckRecord(check="regex_match", severity="error", status="passed", params=on),
                PatchCheckRecord(
                    check="regex_match",
                    severity="error",
                    status="skipped",
                    params={"file": "app/b.py", "pattern": "x"},
                ),
                PatchCheckRecord(check="frontend_compiles", severity="error", status="skipped"),
                PatchCheckRecord(check="import_present", severity="warning", status="failed"),
            ),
        )
        assert _verified_criteria(verification) == {
            criterion_identity("acceptance:regex_match", on)
        }
        assert _verified_criteria(None) == frozenset()

    async def test_a_criterion_verification_skipped_is_not_read_as_cleared(self, executor, cycle):
        """Bug caught (#2306's second reader): the round failed one check's criterion on a file
        the patch doesn't carry, so verification skipped it, and passed the same check's
        criterion on a file it does carry. Keyed by the check alone, the skipped failure read as
        evaluated, its absence from the suite-only retest read as cleared, and a repair that left
        it failing was kept as accepted state. The carry shows the retest ran: the refusal is the
        comparison's, not verification's."""
        from squadops.cycles.implementation_plan import TypedCheck

        envelope = self._qa_envelope()
        absent = {"file": "app/b.py", "pattern": "def handler"}
        envelope.inputs["acceptance_criteria"].append(
            TypedCheck(check="regex_match", params=absent, severity="error", description="b")
        )
        failing_b = {**self._TYPED_ROW, "reason": "file_not_found", "params": absent}
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._rows_result(self._suite("a"), retest=True)
        )
        holder: dict = {}
        carry: dict = {}
        action = await executor._try_accept_patch(
            envelope,
            self._rows_result(self._suite("a", "b"), failing_b, retest=False),
            self._repair(),
            holder,
            repair_rejection_carry=carry,
            **self._kwargs(cycle),
        )

        assert (action, holder) == ("continue", {})
        [entry] = carry["task_9"]
        assert "repaired suite retest FAILED" in entry

    async def test_a_probe_the_retest_skipped_is_not_read_as_cleared(self, executor, cycle):
        """Bug caught (#2306's second reader, on main as well): a retest row that skipped counted
        as its check evaluated. A probe skipped because its subject never launched looked at
        nothing, but it read as cleared, and a repair that left it failing was kept."""
        probe = "vc-probe-api-runs"
        envelope = self._qa_envelope()
        envelope.inputs["contract_probes"] = [{"id": probe}]
        failed = {"check": probe, "status": "failed", "reason": "500", "criterion_id": probe}
        skipped = {**failed, "status": "skipped", "reason": "could not launch subject"}
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._rows_result(self._suite("a"), skipped, retest=True)
        )
        holder: dict = {}
        carry: dict = {}
        action = await executor._try_accept_patch(
            envelope,
            self._rows_result(self._suite("a", "b"), failed, retest=False),
            self._repair(),
            holder,
            repair_rejection_carry=carry,
            **self._kwargs(cycle),
        )

        assert (action, holder) == ("continue", {})
        [entry] = carry["task_9"]
        assert "repaired suite retest FAILED" in entry

    async def test_the_retest_line_names_a_failed_probe(self, executor, cycle, caplog):
        """Bug caught (#2341): the retest's verdict text listed only rows carrying
        ``passed: False``. A probe's row carries a status instead, so on R5's Next.js cycle the
        line read as though only the suite failed while the ordering probe failed too."""
        envelope = self._qa_envelope()
        envelope.inputs["contract_probes"] = [{"id": self._PROBE}]
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._with_rows(
                self._retest_failing("b"),
                self._probe_row("not ordered: dateTime"),
                {"check": "vc-probe-api-runs", "status": "passed", "reason": "ok"},
            )
        )
        with caplog.at_level("INFO", logger="squadops.execution.patch_acceptance"):
            await executor._try_accept_patch(
                envelope,
                self._round_failing("a", "b"),
                self._repair(),
                {},
                repair_rejection_carry={},
                **self._kwargs(cycle),
            )

        [line] = [
            r.getMessage()
            for r in caplog.records
            if r.getMessage().startswith("patch_retest task=")
        ]
        # The failed probe is named beside the suite; the passing probe is not.
        assert line.endswith(
            "reason=Repaired suite still fails (exit 1) "
            "[tests_pass: failed; vc-probe-api-runs-ordered: not ordered: dateTime]"
        )

    async def test_missing_retest_context_never_accepts_stale_evidence(self, executor):
        """Bug caught: a legacy call shape (no cycle) silently accepting with
        the stale test_result — conservative fallback is re-dispatch."""
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(), self._failed_qa_result(), self._repair(), holder
        )
        assert action == "continue"
        assert holder == {}

    async def test_non_behavioral_patch_skips_retest(self, executor, cycle):
        """Guard: tasks without test_result (builder) accept on typed rows
        alone — no retest dispatch, behavior unchanged from #389."""
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        executor._correction_runner.reexecute_repaired_suite = AsyncMock()
        envelope = TaskEnvelope(
            task_id="task_5",
            agent_id="bob",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="builder.assemble",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "resolved_config": {},
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "qa_handoff.md", "pattern": "## How to Test"},
                        severity="error",
                        description="Contains How to Test section",
                    )
                ],
            },
            metadata={"role": "builder"},
        )
        failed = TaskResult(
            task_id="task_5",
            status="FAILED",
            outputs={
                "artifacts": [{"name": "qa_handoff.md", "content": "# QA\n"}],
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="acceptance failed",
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            envelope,
            failed,
            [{"name": "qa_handoff.md", "content": "# QA\n## How to Test\nok\n"}],
            holder,
            **self._kwargs(cycle),
        )
        assert action == "accept_patch"
        executor._correction_runner.reexecute_repaired_suite.assert_not_awaited()


class TestAKeptDevRepairSurvivesTheRoundAfterIt:
    """#2379 (``cyc_ce31b502b82c``, the 2.3 cut set's fourth roll): a qa task's round 0 kept a
    dev repair, round 1 accepted a repair of another file, and storage failed the run on
    SIP-0107 §5.5. The next round started from round 0's retest, whose copy of the dev's file
    named no producer, so storage judged it a qa write to dev's slot and dropped it."""

    _FIX = "def ordered():\n    return sorted(RUNS)\n"
    _SUITE = "def test_a():\n    assert 0\n"

    def _envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_9",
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
                "resolved_config": {},
                "artifact_contents": {"backend/routes.py": "def ordered():\n    return RUNS\n"},
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "backend/routes.py", "pattern": "def ordered"},
                        severity="error",
                        description="Routes define the list",
                    ),
                    TypedCheck(
                        check="regex_match",
                        params={"file": "backend/tests/test_api.py", "pattern": "def test_"},
                        severity="error",
                        description="Suite defines tests",
                    ),
                ],
            },
            metadata={"role": "qa"},
        )

    @staticmethod
    def _failing(*titles: str) -> dict:
        return {
            "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
            "validation_result": {
                "passed": False,
                "checks": [TestAcceptPatchRetest._suite_row(*titles)],
            },
        }

    @staticmethod
    def _named(task_type: str, name: str, content: str) -> dict:
        """A repair emission as the correction runner hands it over (``name_producer``)."""
        role = "dev" if task_type.startswith("development") else "qa"
        return {
            "name": name,
            "content": content,
            "producer_task_id": f"repair-run_001-00-{task_type}",
            "producer_task_type": task_type,
            "producer_role": role,
        }

    async def test_the_accepted_set_stores_the_kept_dev_fix_as_the_devs(self, executor, cycle):
        from squadops.cycles.bound_scaffold_record import build_bound_record
        from squadops.execution.patch_acceptance import KEEP_PROGRESS, KEPT_NEXT_FAILURE_KEY
        from squadops.stacks.scaffold import InterfaceManifest

        manifest = (
            Path(__file__).parents[3] / "examples" / "03_group_run" / "interface_manifest.yaml"
        )
        record = build_bound_record(
            InterfaceManifest.from_yaml(manifest.read_text()),
            run_id="run_001",
            attempt_id="run_001",
            created_at="t",
        )
        envelope = self._envelope()
        failed = TaskResult(
            task_id="task_9",
            status="FAILED",
            outputs={
                **self._failing("a", "b", "c"),
                "artifacts": [
                    {"name": "backend/tests/test_api.py", "content": self._SUITE, "type": "test"}
                ],
            },
            error="tests failed",
        )
        # Round 0's retest: fewer failures, and the files it ran against returned as its own.
        retest_0 = TaskResult(
            task_id="retest-run_001-00-qa.test",
            status="FAILED",
            outputs={
                **self._failing("c"),
                "artifacts": [
                    {"name": "backend/routes.py", "content": self._FIX, "type": "test"},
                    {"name": "backend/tests/test_api.py", "content": self._SUITE, "type": "test"},
                ],
            },
            error="Repaired suite still fails (exit 1)",
        )
        retest_1 = TaskResult(
            task_id="retest-run_001-01-qa.test",
            status="SUCCEEDED",
            outputs={"test_result": {"executed": True, "exit_code": 0, "tests_passed": True}},
        )
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            side_effect=[retest_0, retest_1]
        )
        kwargs = {**TestAcceptPatchRetest()._kwargs(cycle), "bound_record": record}

        holder: dict = {}
        round_0 = await executor._try_accept_patch(
            envelope,
            failed,
            [self._named("development.correction_repair", "backend/routes.py", self._FIX)],
            holder,
            **kwargs,
        )
        assert round_0 == KEEP_PROGRESS
        # What ``_store_kept_progress`` hands the outcome router as the next round's failure.
        next_failure = holder.pop(KEPT_NEXT_FAILURE_KEY)

        holder = {}
        round_1 = await executor._try_accept_patch(
            envelope,
            next_failure,
            [
                self._named(
                    "qa.test_repair", "backend/tests/test_api.py", "def test_a():\n    assert 1\n"
                )
            ],
            holder,
            **{**kwargs, "correction_attempts": 1},
        )
        assert round_1 == "accept_patch"

        accepted = holder["patched_result"]
        stored: list = []
        await executor._store_accepted_artifacts(
            accepted.outputs["artifacts"],
            accepted.outputs,
            envelope,
            cycle,
            "run_001",
            [],
            stored,
            bound_record=record,
            compliance_counter={"n": 0},
        )

        by_name = {ref.filename: ref for _, ref in stored}
        assert by_name["backend/routes.py"].metadata["written_by_task_type"] == (
            "development.correction_repair"
        )
        assert by_name["backend/tests/test_api.py"].metadata["written_by_task_type"] == (
            "qa.test_repair"
        )


class TestARepairsExecutedViewCompileIsItsFinalState:
    """#2381 (``cyc_024e350cc844``, the 2.3 cut shakeout's second increment): a backend-only
    increment bound its view compiles to the qa task. A dev repair of that task's failure
    re-asked them; the runtime API, with no npm, skipped them ``missing_tooling``; the dev's
    container ran them and passed. The verdict used the passes, the record kept the skips
    (17 of 20), because the skips were banked after the passes under the same identity."""

    _VIEW = "frontend/src/views/RunsList.jsx"
    _CRITERION = "vc-view-compiles-runs-list-view"

    def _envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        tree = {
            "backend/routes.py": "def ordered():\n    return RUNS\n",
            "frontend/package.json": "{}",
            self._VIEW: "export default function RunsList() { return null }\n",
        }
        return TaskEnvelope(
            task_id="task_9",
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
                "resolved_config": {},
                "artifact_contents": tree,
                # The accepted tree the verifier materializes, the view the qa task compiled in it.
                "acceptance_workspace_files": tree,
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "backend/routes.py", "pattern": "def ordered"},
                        severity="error",
                        description="Routes define the list",
                    ),
                    TypedCheck(
                        check="frontend_compiles",
                        params={"file": self._VIEW},
                        severity="error",
                        description="The runs list view compiles",
                        id=self._CRITERION,
                    ),
                ],
            },
            metadata={"role": "qa"},
        )

    def _repairs_rows(self, status: str) -> list[dict]:
        """The dev repair's own evaluation, as its handler hands it over (#1229)."""
        return [
            {
                "environment": "agent:dev",
                "checks": [
                    {
                        "check": "acceptance:frontend_compiles",
                        "status": status,
                        "severity": "error",
                        "params": {"file": self._VIEW},
                        "criterion_id": self._CRITERION,
                    }
                ],
            }
        ]

    @pytest.mark.parametrize(
        ("repair_ran", "credited"),
        [("passed", True), ("skipped", False)],
        ids=["the repair ran it: its pass is the final state", "nobody ran it: it stays skipped"],
    )
    async def test_the_view_compile_ends_as_the_environment_that_ran_it_said(
        self, executor, cycle, monkeypatch, repair_ran, credited
    ):
        """Entered at ``_try_accept_patch``, the outcome router's call for a dev repair of a qa
        failure, with the runtime's npm absent as it is in the image. The accepted result's
        rows are read as the ledger reads them. Bugs caught: the runtime's skip banked after
        the repair's pass, so an executed criterion reads not verified; and, the other way, a
        criterion no environment ran credited."""
        import squadops.cycles.acceptance_checks as acceptance_checks
        from squadops.cycles.verification_integrity import aggregate_verification
        from squadops.cycles.verification_normalize import normalize_task_checks

        which = acceptance_checks.shutil.which
        monkeypatch.setattr(
            acceptance_checks.shutil,
            "which",
            lambda name, *a, **k: None if name == "npm" else which(name, *a, **k),
        )
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=TestAcceptPatchRetest()._retest_success()
        )
        failed = TaskResult(
            task_id="task_9",
            status="FAILED",
            outputs={
                "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                "validation_result": {"passed": False, "checks": []},
            },
            error="tests failed",
        )
        holder: dict = {}

        action = await executor._try_accept_patch(
            self._envelope(),
            failed,
            [{"name": "backend/routes.py", "content": "def ordered():\n    return sorted(RUNS)\n"}],
            holder,
            **TestAcceptPatchRetest()._kwargs(cycle),
            repair_typed_checks=self._repairs_rows(repair_ran),
        )
        rows = normalize_task_checks(holder["patched_result"].outputs, subject="task_9")
        summary = aggregate_verification(rows, contract_criteria=(self._CRITERION,))

        assert action == "accept_patch"
        assert (self._CRITERION in summary.criteria_verified) is credited
        assert [u.reason for u in summary.unverified if "frontend_compiles" in u.check_id] == (
            [] if credited else ["missing_tooling"]
        )


class TestAcceptPatchRetestWorkspaceThreading:
    """3.11 instant-fail: the retest was built from the BASE envelope, but
    artifact_contents (the workspace) exists only on the dispatch-time
    enriched envelope — eve rejected every retest at input validation in
    300ms and the fallback re-rolls burned the correction budget."""

    async def test_retest_receives_enriched_envelope(self, executor, cycle):
        import dataclasses

        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=TaskResult(
                task_id="retest",
                status="SUCCEEDED",
                outputs={"test_result": {"executed": True, "exit_code": 0, "tests_passed": True}},
            )
        )
        base = TaskEnvelope(
            task_id="task_9",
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
                "resolved_config": {},
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "tests/test_api.py", "pattern": "def test_"},
                        severity="error",
                        description="Suite defines tests",
                    )
                ],
            },
            metadata={"role": "qa"},
        )
        enriched = dataclasses.replace(
            base,
            inputs={**base.inputs, "artifact_contents": {"src/main.py": "app = 1\n"}},
        )
        failed = TaskResult(
            task_id="task_9",
            status="FAILED",
            outputs={
                "artifacts": [{"name": "tests/test_api.py", "content": "def test_x(): assert 0\n"}],
                "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="tests failed",
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            base,
            failed,
            [{"name": "tests/test_api.py", "content": "def test_x(): assert 1\n"}],
            holder,
            run_id="run_001",
            cycle=cycle,
            correction_attempts=0,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            profile=_HARNESS_PROFILE,
            flow_run_id=None,
            enriched_envelope=enriched,
        )

        assert action == "accept_patch"
        retest_envelope = executor._correction_runner.reexecute_repaired_suite.await_args.args[2]
        assert retest_envelope.inputs["artifact_contents"] == {"src/main.py": "app = 1\n"}


class TestEmissionRetryFeedbackThreading:
    """#566: a zero-extraction failure's machine marker must reach the RETRY
    dispatch's envelope inputs — that is what turns the blind re-roll (pf-32:
    two identical bare-fence failures in a row) into an aimed retry."""

    async def test_marker_threads_into_retry_envelope(self, executor, mock_queue, mock_registry):
        marker = {
            "reason": "no_fenced_blocks",
            "response_chars": 6203,
            "expected_artifacts": ["backend/tests/test_runs.py"],
        }
        responses = {
            0: ("FAILED", {"emission_failure": marker}, "No valid fenced code blocks found"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        published = [json.loads(c.args[1]) for c in mock_queue.publish.call_args_list]
        first_inputs = published[0]["payload"]["inputs"]
        retry_inputs = published[1]["payload"]["inputs"]
        assert published[0]["payload"]["task_id"] == published[1]["payload"]["task_id"]
        assert "emission_retry_feedback" not in first_inputs
        assert retry_inputs["emission_retry_feedback"]["reason"] == "no_fenced_blocks"
        assert retry_inputs["emission_retry_feedback"]["attempt"] == 1
        assert retry_inputs["emission_retry_feedback"]["expected_artifacts"] == [
            "backend/tests/test_runs.py"
        ]

    async def test_an_attempt_that_yielded_no_file_is_recorded_on_the_run_summary(
        self, executor, mock_queue, mock_registry
    ):
        """SIP-0108 §4.1, entered at ``execute_run``. Bug caught: the contentless-emission
        indicator unaskable on every run — the marker drove the aimed retry and reached no
        store — or the attempt misnumbered against the failed-emission bank's #1436 stamp."""
        from squadops.cycles.run_loop_summary import AbsentEmission

        marker = {"reason": "no_fenced_blocks", "response_chars": 0, "signature": "empty"}
        responses = {
            0: ("FAILED", {"emission_failure": marker}, "No valid fenced code blocks found"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        published = [json.loads(c.args[1]) for c in mock_queue.publish.call_args_list]
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.absent_emissions == (
            AbsentEmission(
                task_id=published[0]["payload"]["task_id"], signatures=("empty",), attempt=1
            ),
        )

    async def test_the_marker_rides_one_dispatch_and_not_the_next(
        self, executor, mock_queue, mock_registry, cycle
    ):
        """The emission-retry marker aims exactly one retry. Set on the envelope and never
        cleared, it rode every later dispatch of the same envelope: the handler appended
        stale format feedback to a correction re-take, and the fault injector — which reads
        the marker as "this is an emission retry" — re-applied an all-emission-attempts
        fault to the recovery the diagnostic exists to observe. Deploy-A absent-suite
        diagnostic `cyc_1b3b225e593e`: the fault bit on all three correction re-dispatches
        and the run exhausted its budget on a manufactured red.

        Entered at execute_run: an emission failure (marker set on the retry), then a plain
        failure — the third dispatch of the same task carries no marker and knows it is the
        third attempt."""
        import dataclasses

        mock_registry.get_cycle.return_value = dataclasses.replace(
            cycle, execution_overrides={"max_task_retries": 3}
        )
        marker = {"reason": "no_fenced_blocks", "response_chars": 48, "expected_artifacts": []}
        responses = {
            0: ("FAILED", {"emission_failure": marker}, "No valid fenced code blocks found"),
            1: ("FAILED", None, "transient"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        published = [json.loads(c.args[1]) for c in mock_queue.publish.call_args_list]
        task_id = published[0]["payload"]["task_id"]
        attempts = [p["payload"]["inputs"] for p in published if p["payload"]["task_id"] == task_id]
        assert len(attempts) >= 3, "the task must have been dispatched three times"
        assert "emission_retry_feedback" not in attempts[0]
        assert attempts[1]["emission_retry_feedback"]["reason"] == "no_fenced_blocks"
        assert "emission_retry_feedback" not in attempts[2]
        assert attempts[1]["prior_attempts"] == 1 and attempts[2]["prior_attempts"] == 2

    async def test_each_failed_attempt_banks_its_artifacts_under_its_own_attempt(
        self, executor, mock_queue, mock_registry, mock_vault, cycle
    ):
        """#1436, entered at execute_run — the caller the live cycle uses. Two failed
        attempts of one task each emit a file; the vault must receive attempt 1 for the
        first bank and attempt 2 for the second, so a record can count EMISSIONS rather than
        artifacts. Bug caught: the stamp read from the wrong seam (the retry counter, which
        only counts retryable failures, or a stamp taken after `_handle_task_outcome`
        incremented it) — either makes the two banks read as the same attempt or skips 1."""
        import dataclasses

        mock_registry.get_cycle.return_value = dataclasses.replace(
            cycle, execution_overrides={"max_task_retries": 3}
        )
        emitted = [
            {
                "name": "build_warnings.md",
                "content": "I'll analyze the app first.",
                "type": "document",
            }
        ]
        responses = {
            0: ("FAILED", {"artifacts": emitted}, "transient"),
            1: ("FAILED", {"artifacts": emitted}, "transient"),
        }
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        banked = [
            call.args[0]
            for call in mock_vault.store.await_args_list
            if call.args[0].metadata.get("emission_status") == "failed"
        ]
        assert len(banked) == 2, [r.filename for r in banked]
        assert {r.metadata["task_id"] for r in banked} == {banked[0].metadata["task_id"]}
        assert [r.metadata["attempt"] for r in banked] == [1, 2]

    async def test_plain_retryable_failure_adds_no_marker(
        self, executor, mock_queue, mock_registry
    ):
        """A transport-style failure with no marker keeps the retry envelope
        untouched — feedback is strictly opt-in via the machine marker."""
        responses = {0: ("FAILED", None, "transient")}
        mock_queue.reply_router.responder = _scripted_responder(responses)

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        published = [json.loads(c.args[1]) for c in mock_queue.publish.call_args_list]
        retry_inputs = published[1]["payload"]["inputs"]
        assert "emission_retry_feedback" not in retry_inputs


class TestAcceptPatchStructurallyUnevaluable:
    """pf-47/pf-49: a task whose typed checks ALL skip (Python-AST checks, non-Python
    file) could never land a repair — zero executed blocking checks → unverifiable →
    fail closed, on every attempt, deterministically. Both rolls burned their full
    correction budgets rejecting repairs unheard while the behavioral retest — which
    re-runs the actual failing suite — sat one step downstream, gated behind the
    structural verdict that could never come. For exactly the structurally-unevaluable
    reasons, and only when behavioral evidence exists to re-run, the retest decides.
    """

    def _failed_frontend_qa_result(self):
        return TaskResult(
            task_id="task_7",
            status="FAILED",
            outputs={
                "artifacts": [
                    {
                        "name": "frontend/src/__tests__/App.test.jsx",
                        "content": "jest.mock('x')\n",  # the pf-49 Jest-in-Vitest emission
                        "type": "test",
                    }
                ],
                "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                "validation_result": {"passed": False, "checks": []},
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="vitest cannot parse jest syntax",
        )

    def _frontend_qa_envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        # The pf-49 criteria shape: every check Python-AST-shaped, every one skips
        # on the .jsx target — structural verification can never speak.
        return TaskEnvelope(
            task_id="task_7",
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
                "resolved_config": {},
                "artifact_contents": {},
                "acceptance_criteria": [
                    TypedCheck(
                        check="function_defined",
                        params={
                            "file": "frontend/src/__tests__/App.test.jsx",
                            "name_prefix": "test",
                        },
                        severity="error",
                        description="Defines tests",
                    ),
                    TypedCheck(
                        check="import_present",
                        params={
                            "file": "frontend/src/__tests__/App.test.jsx",
                            "module": "frontend/src/App",
                        },
                        severity="error",
                        description="Imports the app",
                    ),
                ],
            },
            metadata={"role": "qa"},
        )

    def _repair(self):
        return [
            {
                "name": "frontend/src/__tests__/App.test.jsx",
                "content": "import { test, expect } from 'vitest'\ntest('x', () => {})\n",
            }
        ]

    def _retest(self, passed):
        return TaskResult(
            task_id="retest",
            status="SUCCEEDED" if passed else "FAILED",
            outputs={
                "test_result": {
                    "executed": True,
                    "exit_code": 0 if passed else 1,
                    "tests_passed": passed,
                }
            },
            error=None if passed else "still failing",
        )

    def _kwargs(self, cycle):
        return {
            "run_id": "run_001",
            "cycle": cycle,
            "correction_attempts": 0,
            "prior_outputs": {},
            "all_artifact_refs": [],
            "stored_artifacts": [],
            "completed_task_ids": [],
            "plan_delta_refs": [],
            "profile": None,
            "flow_run_id": None,
        }

    async def test_retest_pass_breaks_the_deadlock(self, executor, cycle):
        """The pf-47/pf-49 fix: all checks skip, but the repaired suite re-runs
        and passes — the repair is accepted on behavioral evidence."""
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest(True)
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._frontend_qa_envelope(),
            self._failed_frontend_qa_result(),
            self._repair(),
            holder,
            **self._kwargs(cycle),
        )

        assert action == "accept_patch"
        corrected = holder["patched_result"]
        assert corrected.outputs["test_result"]["tests_passed"] is True
        # Evidence stays honest: the structural rows record skipped, not passed.
        rows = corrected.outputs["validation_result"]["checks"]
        skipped = [r for r in rows if r.get("status") == "skipped"]
        assert skipped, "the skip rows must survive into evidence"

    async def test_retest_failure_still_rejects(self, executor, cycle):
        """The false-green guard survives: behavioral evidence decides, and it said no."""
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest(False)
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._frontend_qa_envelope(),
            self._failed_frontend_qa_result(),
            self._repair(),
            holder,
            **self._kwargs(cycle),
        )
        assert action == "continue"
        assert "patched_result" not in holder

    async def test_no_behavioral_evidence_stays_fail_closed_and_stops_retrying(
        self, executor, cycle
    ):
        """Unevaluable checks WITHOUT a test_result → nothing can decide.

        The §6.2 principle is unchanged and is what `holder == {}` asserts: **never
        accept on absent evidence.** The patch is still not accepted.

        What changed (#1221) is the retry, not the acceptance. Returning "continue" here
        re-dispatched an identical task whose verification could never speak — pf-47/pf-49
        named that deadlock and fixed it only for tasks carrying a `test_result`. A
        `development.develop` repair has none, so cyc_05abfc7c1f00 spent all three rounds
        on one file with two identical unverifiable verdicts. "break_correction" advances
        without repair rather than accepting: fail-closed, and one named reason instead of
        three rounds of silence."""
        import dataclasses as _dc

        result = self._failed_frontend_qa_result()
        outputs = dict(result.outputs)
        outputs.pop("test_result")
        result = _dc.replace(result, outputs=outputs)

        holder: dict = {}
        action = await executor._try_accept_patch(
            self._frontend_qa_envelope(), result, self._repair(), holder, **self._kwargs(cycle)
        )
        assert action == "break_correction"
        assert holder == {}, "still fail-closed: the patch is not accepted"

    async def test_evaluator_error_stays_fail_closed(self, executor, cycle, monkeypatch):
        """A broken checker proves nothing about the patch and does NOT unlock the
        retest path — only the structurally-unevaluable reasons do."""
        from squadops.cycles.patch_verification import PATCH_UNVERIFIABLE, PatchVerification

        async def _broken_evaluator(*args, **kwargs):
            return PatchVerification(
                status=PATCH_UNVERIFIABLE, reason="evaluator_error:function_defined"
            )

        import squadops.execution.patch_acceptance as ex_mod

        monkeypatch.setattr(ex_mod, "verify_patched_artifacts", _broken_evaluator)
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest(True)
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._frontend_qa_envelope(),
            self._failed_frontend_qa_result(),
            self._repair(),
            holder,
            **self._kwargs(cycle),
        )
        assert action == "continue"
        executor._correction_runner.reexecute_repaired_suite.assert_not_awaited()


class TestRepairRejectionCarry:
    """#870: a rejected repair's WHY must survive into the next correction round.

    Roll 12 (cyc_e4b2444fa300): the retest honestly rejected a non-compiling
    repair, the entire record was "patch_retest status=FAILED passed=False", and
    the follow-up attempt re-derived the failure blind. These tests pin that
    every rejection path writes its named evidence to the run-lived carry.
    """

    def _failed_builder_result(self):
        return TaskResult(
            task_id="task_5",
            status="FAILED",
            outputs={
                "artifacts": [
                    {"name": "qa_handoff.md", "content": "# QA Handoff\n## How to Run\n"}
                ],
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="acceptance failed",
        )

    def _builder_envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_5",
            agent_id="bob",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="builder.assemble",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "resolved_config": {},
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "qa_handoff.md", "pattern": "## How to Test"},
                        severity="error",
                        description="Contains How to Test section",
                    )
                ],
            },
            metadata={"role": "builder"},
        )

    async def test_rejected_patch_names_its_failed_checks_in_the_carry(self, executor):
        """Bug caught: a patch-verification rejection recorded as nothing at all —
        the next round's analysis never told which named check rejected it."""
        carry: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope(),
            self._failed_builder_result(),
            [{"name": "qa_handoff.md", "content": "# QA Handoff\nstill missing\n"}],
            {},
            repair_rejection_carry=carry,
        )
        assert action == "continue"
        (entry,) = carry["task_5"]
        assert "REJECTED by patch verification" in entry
        assert "regex_match" in entry

    async def test_accepted_patch_records_nothing(self, executor):
        """Bug caught: acceptance polluting the carry — a later unrelated failure
        of the same task would then render a stale 'rejected' block."""
        carry: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope(),
            self._failed_builder_result(),
            [{"name": "qa_handoff.md", "content": "# QA Handoff\n## How to Test\nok\n"}],
            {},
            repair_rejection_carry=carry,
        )
        assert action == "accept_patch"
        assert carry == {}

    async def test_failed_retest_verdict_lands_in_the_carry(self, executor, cycle):
        """Bug caught: the roll-12 record itself — retest FAILED with the verdict
        text and failing rows discarded on the spot."""
        import dataclasses as _dc

        from squadops.cycles.implementation_plan import TypedCheck

        envelope = self._builder_envelope()
        envelope = _dc.replace(
            envelope,
            task_id="task_9",
            task_type="qa.test",
            inputs={
                "resolved_config": {},
                "artifact_contents": {"src/main.py": "def main():\n    pass\n"},
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": "tests/test_api.py", "pattern": "def test_"},
                        severity="error",
                        description="Suite defines tests",
                    )
                ],
            },
        )
        failed = TaskResult(
            task_id="task_9",
            status="FAILED",
            outputs={
                "artifacts": [
                    {
                        "name": "tests/test_api.py",
                        "content": "def test_x():\n    assert 0\n",
                        "type": "test",
                    }
                ],
                "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                "validation_result": {"passed": False, "checks": []},
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="tests failed",
        )
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=TaskResult(
                task_id="retest",
                status="FAILED",
                outputs={
                    "test_result": {"executed": True, "exit_code": 1, "tests_passed": False},
                    "validation_result": {
                        "passed": False,
                        "summary": "Repaired suite still fails (exit 1)",
                        "checks": [
                            {
                                "check": "frontend_build",
                                "passed": False,
                                "reason": "frontend build failed (exit 1)",
                            }
                        ],
                    },
                },
                error="still failing",
            )
        )
        carry: dict = {}
        action = await executor._try_accept_patch(
            envelope,
            failed,
            [{"name": "tests/test_api.py", "content": "def test_x():\n    assert 1\n"}],
            {},
            run_id="run_001",
            cycle=cycle,
            correction_attempts=2,
            prior_outputs={},
            all_artifact_refs=[],
            stored_artifacts=[],
            completed_task_ids=[],
            plan_delta_refs=[],
            repair_rejection_carry=carry,
        )
        assert action == "continue"
        (entry,) = carry["task_9"]
        assert "retest FAILED" in entry
        assert "Repaired suite still fails (exit 1)" in entry
        assert "frontend build failed (exit 1)" in entry

    async def test_file_owned_gate_fires_through_the_executor_wiring(self, executor):
        """Bug caught: the gate existing in patch_verification but the executor
        never deriving file-owned criteria from the manifest — declared, read by
        nothing (the #849 class)."""
        import dataclasses as _dc
        from pathlib import Path

        from squadops.stacks.scaffold import InterfaceManifest

        manifest = InterfaceManifest.from_yaml(
            (
                Path(__file__).resolve().parents[3]
                / "examples"
                / "03_group_run"
                / "interface_manifest.yaml"
            ).read_text(encoding="utf-8")
        )
        envelope = self._builder_envelope()
        envelope = _dc.replace(
            envelope,
            inputs={"resolved_config": {}, "acceptance_criteria": ["prose only"]},
        )
        carry: dict = {}
        action = await executor._try_accept_patch(
            envelope,
            self._failed_builder_result(),
            [{"name": "backend/routes.py", "content": "x = 1\n"}],
            {},
            interface_manifest=manifest,
            repair_rejection_carry=carry,
        )
        assert action == "continue"
        (entry,) = carry["task_5"]
        assert "file_owned_criteria" in entry

    def test_the_carry_is_bounded(self):
        """Bug caught: an unbounded carry growing into the prompt budget."""
        from squadops.execution.patch_acceptance import _record_repair_rejection

        carry: dict = {}
        for n in range(5):
            _record_repair_rejection(carry, "task_x", f"rejection {n}: " + "y" * 600)
        entries = carry["task_x"]
        assert len(entries) == 3
        assert entries[0].startswith("rejection 2")
        assert all(len(e) <= 500 for e in entries)
        # None carry (legacy call paths) is a no-op, never an error.
        _record_repair_rejection(None, "task_x", "entry")


class TestRetestIsKeyedOnWhatThePatchContains:
    """#1269: a repair that supplies a suite is retested, whether or not the FAILED
    attempt had one.

    React roll 2 (`cyc_9c085ec2e9e5`): `qa.test` emitted a 120-char preamble and no fenced
    block, so it never produced a `test_result`. The repair then produced
    `tests/test_runs.py` and was accepted on typed rows alone — the #456 retest was gated
    on the failed result already carrying a `test_result` to supersede. No suite ever ran
    under the harness, `tests_pass` and `frontend_build` ended `subject_missing`, and the
    run blocked while the delivered app booted fine.

    Keyed on the patch (owner's ruling, 2026-09-03): the evidence families synthesised from
    `test_result` can only be produced by running a suite, so the question is whether there
    IS one to run. The artifacts answer it; the stack's own declared conventions (#846) say
    which of them the runner would collect.
    """

    _CONFIG = {"development_profile": "fullstack_fastapi_react"}
    _SUITE = "backend/tests/test_runs.py"

    def _qa_envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_b1fe6d33-m005-qa.test",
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
                "resolved_config": self._CONFIG,
                "expected_artifacts": [self._SUITE],
                "acceptance_criteria": [
                    TypedCheck(
                        check="regex_match",
                        params={"file": self._SUITE, "pattern": "def test_"},
                        severity="error",
                        description="the suite defines a test",
                    )
                ],
            },
            metadata={"role": "qa"},
        )

    def _emission_failure_result(self):
        """The roll-2 shape: nothing extracted, so NO `test_result` to supersede."""
        return TaskResult(
            task_id="task-run_b1fe6d33-m005-qa.test",
            status="FAILED",
            outputs={"artifacts": [], "outcome_class": TaskOutcome.SEMANTIC_FAILURE},
            error="No valid fenced code blocks found",
        )

    @staticmethod
    def _repair(name):
        return [{"name": name, "content": "def test_ok(client):\n    assert True\n"}]

    async def test_a_repair_that_supplies_the_absent_suite_is_retested(self, executor):
        from unittest.mock import AsyncMock

        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=TaskResult(
                task_id="retest-run_x-00-qa.test",
                status="SUCCEEDED",
                outputs={"test_result": {"tests_passed": True, "executed": True}},
            )
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._qa_envelope(),
            self._emission_failure_result(),
            self._repair(self._SUITE),
            holder,
            run_id="run_b1fe6d338eb2",
            cycle=executor._cycle_registry.get_cycle.return_value,
        )

        assert executor._correction_runner.reexecute_repaired_suite.await_count == 1, (
            "the repaired suite was accepted without ever being run"
        )
        assert action == "accept_patch"
        assert holder["patched_result"].outputs["test_result"]["tests_passed"] is True

    async def test_a_patch_with_no_suite_in_it_is_not_retested(self, executor):
        """The control, and the bound on the new breadth: a repair that touches only
        application files still has nothing for the harness to run, so nothing is
        dispatched — the behaviour every non-suite repair had before."""
        from unittest.mock import AsyncMock

        executor._correction_runner.reexecute_repaired_suite = AsyncMock()
        envelope = self._qa_envelope()
        import dataclasses as _dc

        envelope = _dc.replace(
            envelope,
            inputs={
                **envelope.inputs,
                "acceptance_criteria": [
                    __import__(
                        "squadops.cycles.implementation_plan", fromlist=["TypedCheck"]
                    ).TypedCheck(
                        check="regex_match",
                        params={"file": "backend/routes.py", "pattern": "def "},
                        severity="error",
                        description="routes define handlers",
                    )
                ],
            },
        )
        holder: dict = {}
        await executor._try_accept_patch(
            envelope,
            self._emission_failure_result(),
            self._repair("backend/routes.py"),
            holder,
            run_id="run_b1fe6d338eb2",
            cycle=executor._cycle_registry.get_cycle.return_value,
        )
        assert executor._correction_runner.reexecute_repaired_suite.await_count == 0

    def test_the_stacks_own_conventions_decide_what_counts_as_a_suite(self):
        """Not the artifact's `type`: a repair's files are typed by extension, so the
        repaired `backend/tests/test_runs.py` arrives as `code` and a type-keyed rule
        would miss the very case this fixes."""
        from squadops.execution.patch_acceptance import _repaired_suite_files

        # A sample application's run: no product runners (SIP-0112 H.29), so the stack decides.
        sample = ()
        assert _repaired_suite_files(
            [{"name": self._SUITE, "type": "code"}], self._CONFIG, sample
        ) == [self._SUITE]
        assert _repaired_suite_files([{"name": "backend/routes.py"}], self._CONFIG, sample) == []
        # The other stack answers with its own conventions, not pytest's.
        assert _repaired_suite_files(
            [{"name": "__tests__/runs.test.ts"}], {"development_profile": "nextjs_ts"}, sample
        ) == ["__tests__/runs.test.ts"]
        assert (
            _repaired_suite_files(
                [{"name": "backend/tests/test_runs.py"}],
                {"development_profile": "nextjs_ts"},
                sample,
            )
            == []
        )


class TestTheTerminationNamesWhichAbsence:
    """#1273: `no_executed_blocking_checks` is produced by an absent TOOLCHAIN and by an
    absent FILE, and #1221's message described only the first.

    Next.js roll 1 terminated under "no check owning the repaired files can execute in this
    environment" for a file the repair had never written — the reader is told to provision
    a toolchain when the actual remedy is to refuse the prose-only repair (which the refund
    rule now does). The two absences have opposite remedies, so the line has to say which.
    """

    def _qa_envelope(self):
        from squadops.cycles.implementation_plan import TypedCheck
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
                "resolved_config": {"development_profile": "nextjs_ts"},
                "expected_artifacts": ["__tests__/runs.test.ts"],
                "acceptance_criteria": [
                    TypedCheck(
                        check="function_defined",
                        params={"file": "__tests__/runs.test.ts", "name": "it"},
                        severity="error",
                        description="the suite defines cases",
                    )
                ],
            },
            metadata={"role": "qa"},
        )

    def _emission_failure_result(self):
        return TaskResult(
            task_id="task-run_737ba4e8-m006-qa.test",
            status="FAILED",
            outputs={"artifacts": [], "outcome_class": TaskOutcome.SEMANTIC_FAILURE},
            error="No valid fenced code blocks found",
        )

    def _records(self, *reasons):
        from squadops.cycles.patch_verification import PatchCheckRecord

        return tuple(
            PatchCheckRecord(
                check="function_defined",
                severity="error",
                status="skipped",
                reason=reason,
                params={"file": "__tests__/runs.test.ts"},
            )
            for reason in reasons
        )

    def test_both_spellings_of_an_absent_file_are_one_class(self):
        """The verifier skips with `file_not_in_patch`; an evaluator running where the file
        is genuinely gone fails with `file_not_found`. A reader needs the class."""
        from squadops.cycles.patch_verification import (
            FILE_ABSENT_REASONS,
            REASON_FILE_NOT_IN_PATCH,
        )

        assert REASON_FILE_NOT_IN_PATCH in FILE_ABSENT_REASONS
        assert "file_not_found" in FILE_ABSENT_REASONS
        assert "missing_tooling" not in FILE_ABSENT_REASONS

    async def test_an_absent_file_termination_names_the_file(self, executor, caplog):
        import logging
        from unittest.mock import AsyncMock

        from squadops.cycles.patch_verification import PATCH_UNVERIFIABLE, PatchVerification

        verification = PatchVerification(
            status=PATCH_UNVERIFIABLE,
            checks=self._records("file_not_found", "file_not_in_patch"),
            reason="no_executed_blocking_checks",
        )
        with (
            patch(
                "squadops.execution.patch_acceptance.verify_patched_artifacts",
                AsyncMock(return_value=verification),
            ),
            caplog.at_level(logging.WARNING, logger="squadops.execution.patch_acceptance"),
        ):
            action = await executor._try_accept_patch(
                self._qa_envelope(),
                self._emission_failure_result(),
                [{"name": "repair_output.md", "content": "I'll verify the interfaces first."}],
                {},
            )

        assert action == "break_correction"
        line = next(m for m in caplog.messages if "correction_terminated_unverifiable" in m)
        assert "__tests__/runs.test.ts" in line
        assert "did not write" in line
        assert "execute in this environment" not in line, (
            "an absent file was reported as an absent toolchain — opposite remedies"
        )

    async def test_a_genuinely_absent_toolchain_keeps_its_own_wording(self, executor, caplog):
        """The control: when nothing executed because the tooling is missing, the original
        message is the right one and must survive."""
        import logging
        from unittest.mock import AsyncMock

        from squadops.cycles.patch_verification import PATCH_UNVERIFIABLE, PatchVerification

        verification = PatchVerification(
            status=PATCH_UNVERIFIABLE,
            checks=self._records("missing_tooling"),
            reason="no_executed_blocking_checks",
        )
        with (
            patch(
                "squadops.execution.patch_acceptance.verify_patched_artifacts",
                AsyncMock(return_value=verification),
            ),
            caplog.at_level(logging.WARNING, logger="squadops.execution.patch_acceptance"),
        ):
            await executor._try_accept_patch(
                self._qa_envelope(),
                self._emission_failure_result(),
                [{"name": "repair_output.md", "content": "prose"}],
                {},
            )

        line = next(m for m in caplog.messages if "correction_terminated_unverifiable" in m)
        assert "execute in this environment" in line


class TestTheNextAttemptKeepsTheCasesThisOneExposed:
    """#1260: a re-dispatched `qa.test` must still cover what the previous suite found.

    Next.js shakeout `cyc_9c379355b5e8`: the first suite's case
    `accepts optional fields (distance, pace, routeNotes, capacity)` failed against a route
    that drops a numeric `capacity` — a real defect in the delivered app. The dev's correct
    fix was refused for an unrelated reason, the task was re-dispatched, and the second and
    third suites do not contain the word `capacity` at all. The third passed 25/25 and the
    cycle shipped the defect: **the suite that shipped was not the suite that found it.**

    #1123 already carries the failing cases to a qa *repair*. The re-dispatch carried
    nothing, so the fix is the same fact on the envelope the retry loop re-dispatches —
    exactly where #566 puts its emission feedback.
    """

    _CASE = {
        "file": "__tests__/runs_api.test.ts",
        "title": "accepts optional fields (distance, pace, routeNotes, capacity)",
        "line": 214,
        "message": "expected 20 to be undefined",
    }

    @staticmethod
    async def _route(executor, cycle, envelope, enriched, result):
        import contextlib

        from squadops.execution.execution_errors import _ExecutionError

        with contextlib.suppress(_ExecutionError):
            await executor._handle_task_outcome(
                result=result,
                envelope=envelope,
                enriched_envelope=enriched,
                cycle=cycle,
                run_id="run_6140efedaea6",
                task_attempt_counts={},
                correction_counter={"n": 0},
                correction_signature_state={},
                scaffold_enforcement_carry=[],
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                profile=_HARNESS_PROFILE,
                flow_run_id=None,
                patched_result_holder={},
                interface_manifest=None,
            )

    def _failed_result(self):
        return TaskResult(
            task_id="task-run_6140efed-m006-qa.test",
            status="FAILED",
            error="1 case failed",
            outputs={
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
                "validation_result": {
                    "checks": [
                        {"check": "tests_pass", "passed": False, "failing_cases": [self._CASE]}
                    ]
                },
            },
        )

    def _envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task-run_6140efed-m006-qa.test",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={"resolved_config": {"development_profile": "nextjs_ts"}},
            metadata={"role": "qa"},
        )

    async def test_the_exposed_case_rides_the_envelope_the_retry_loop_redispatches(
        self, executor, cycle
    ):
        """Entry point is `_handle_task_outcome` — what the retry loop calls before it
        re-dispatches — and the assertion is on the ENRICHED envelope, because that is the
        one dispatched again (the #566 lesson: the base envelope alone is not enough)."""
        import dataclasses as _dc

        envelope = self._envelope()
        enriched = _dc.replace(envelope, inputs={**envelope.inputs, "artifact_contents": {}})

        # The carry is threaded before the correction protocol runs; with a scripted
        # registry the protocol then decides "abort", which is irrelevant to what this
        # asserts and is suppressed rather than papered over with a fuller harness.
        await self._route(executor, cycle, envelope, enriched, self._failed_result())

        assert enriched.inputs["prior_failing_cases"] == [self._CASE]
        assert envelope.inputs["prior_failing_cases"] == [self._CASE]

    async def test_a_failure_with_no_cases_threads_nothing(self, executor, cycle):
        """An emission failure has no behavioural evidence to carry, and threading an
        empty list would render an appendix that names nothing."""
        import dataclasses as _dc

        envelope = self._envelope()
        enriched = _dc.replace(envelope, inputs={**envelope.inputs})
        result = TaskResult(
            task_id=envelope.task_id,
            status="FAILED",
            error="No valid fenced code blocks found",
            outputs={"outcome_class": TaskOutcome.SEMANTIC_FAILURE, "artifacts": []},
        )

        await self._route(executor, cycle, envelope, enriched, result)

        assert "prior_failing_cases" not in enriched.inputs


class TestTheRetryLineNamesTheSignatureItRetriesOn:
    """#1110: entered at ``execute_run``, the call the live cycle makes.

    #998 classifies a zero-extraction emission — `cap_exhausted`, `empty`,
    `unextractable` — and the executor attaches the marker so the handler can render an
    aimed remedy. The retry log line said only that a retry happened, and LangFuse
    truncates generation input at 10,000 chars while the retry prompt runs past it, so the
    1.6.4 record had to state that whether the remedy reached the prompt was unobservable.
    """

    async def test_the_signature_and_token_facts_are_echoed_on_the_retry(
        self, executor, mock_queue, caplog
    ):
        marker = {
            "reason": "no_fenced_blocks",
            "response_chars": 0,
            "completion_tokens": 8192,
            "completion_cap": 8192,
            "signature": "cap_exhausted",
        }
        mock_queue.reply_router.responder = _scripted_responder(
            {0: ("FAILED", {"emission_failure": marker}, "no fenced blocks")}
        )
        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            caplog.at_level("INFO"),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        line = next(r.getMessage() for r in caplog.records if "Retryable failure" in r.getMessage())
        assert "signature=cap_exhausted" in line
        assert "completion_tokens=8192" in line
        assert "completion_cap=8192" in line

    async def test_a_retry_with_no_emission_marker_says_so_rather_than_inventing_one(
        self, executor, mock_queue, caplog
    ):
        """A transient failure carries no #998 marker. The line must read `signature=none`
        — a blank or a guessed value there would be worse than the silence it replaced."""
        mock_queue.reply_router.responder = _scripted_responder({0: ("FAILED", None, "transient")})
        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            caplog.at_level("INFO"),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        line = next(r.getMessage() for r in caplog.records if "Retryable failure" in r.getMessage())
        assert "signature=none" in line


class TestFanOutRecordsVerificationEvidence:
    """#1148: the fan-out path recorded nothing into the run ledger.

    The recorder was a closure inside the sequential loop, so `_execute_fan_out` had no
    way to reach it: a `fan_out_fan_in` run produced a verdict over an EMPTY ledger, and
    under SIP-0096's "only executed-and-passed credits" that reads as `blocked_unverified`
    at best and a silently thinner ledger at worst. Harmless only because no shipped
    profile declares `required_checks` and production runs sequential — which is the
    reason to close it before anyone reaches for parallelism, not after.
    """

    def _env(self, task_id):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id=task_id,
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="development.develop",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "dev"},
        )

    def _result(self, task_id, check, passed, status="SUCCEEDED"):
        return TaskResult(
            task_id=task_id,
            status=status,
            outputs={
                "summary": "ok",
                "role": "dev",
                "validation_result": {
                    "checks": [{"check": check, "passed": passed, "executed": True}]
                },
            },
            error=None,
        )

    async def test_a_two_task_fan_out_puts_both_tasks_rows_in_the_ledger(self, executor, cycle):
        from squadops.cycles.run_ledger import RunLedger

        ledger = RunLedger()
        plan = [self._env(f"task-{n}") for n in ("a", "b")]

        async def _dispatch(env, run_id, **kw):
            return self._result(env.task_id, f"check_{env.task_id}", True)

        executor._task_dispatcher.dispatch_task = _dispatch
        executor._task_dispatcher.create_task_run_if_enabled = AsyncMock(return_value=None)
        executor._store_artifact = AsyncMock()

        await executor._execute_fan_out(plan, "run_001", cycle, None, ledger=ledger)

        subjects = {r.subject for r in ledger.check_results}
        assert subjects == {"task-a", "task-b"}, (
            "both tasks' evidence must reach the ledger; before #1148 the set was empty"
        )

    async def test_without_a_ledger_the_fan_out_still_runs(self, executor, cycle):
        """The parameter is optional so existing callers keep working — a missing ledger
        must not turn into an exception on the dispatch path."""
        plan = [self._env("task-a")]

        async def _dispatch(env, run_id, **kw):
            return self._result(env.task_id, "check_a", True)

        executor._task_dispatcher.dispatch_task = _dispatch
        executor._task_dispatcher.create_task_run_if_enabled = AsyncMock(return_value=None)
        executor._store_artifact = AsyncMock()

        await executor._execute_fan_out(plan, "run_001", cycle, None)

    async def test_a_failed_tasks_rows_are_recorded_too(self, executor, cycle):
        """A failed task's checks are evidence. The sequential path records them at the
        same point, and a ledger that holds only successes cannot show a failed→passed
        history."""
        from squadops.cycles.run_ledger import RunLedger

        ledger = RunLedger()
        plan = [self._env("task-a")]

        async def _dispatch(env, run_id, **kw):
            return self._result(env.task_id, "check_a", False, status="FAILED")

        executor._task_dispatcher.dispatch_task = _dispatch
        executor._task_dispatcher.create_task_run_if_enabled = AsyncMock(return_value=None)
        executor._store_artifact = AsyncMock()

        # the fan-out raises on a failed task — the point is that the evidence is
        # recorded BEFORE it unwinds, which is where the sequential path records it too
        with pytest.raises(Exception, match="task-a"):
            await executor._execute_fan_out(plan, "run_001", cycle, None, ledger=ledger)
        assert {r.subject for r in ledger.check_results} == {"task-a"}


class TestTheExecutorStampsTheReAttemptMarker:
    """#1304: entered at `execute_run`, because the unit tests for `_is_first_attempt` pass
    a hand-built inputs dict and therefore cannot see whether anything sets it.

    Before this stamp existed, a correction re-dispatch carried no marker at all, and an
    injected fault re-broke every repaired emission.
    """

    async def test_a_retried_task_carries_prior_attempts_on_its_next_dispatch(
        self, executor, mock_queue
    ):
        seen: list[dict] = []
        original = mock_queue.reply_router.responder

        responder = _scripted_responder({0: ("FAILED", None, "transient")})

        def recording(env):
            seen.append(dict(env.get("inputs") or {}))
            return responder(env)

        mock_queue.reply_router.responder = recording
        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")
        mock_queue.reply_router.responder = original

        assert not seen[0].get("prior_attempts"), "the first dispatch is a first attempt"
        assert seen[1].get("prior_attempts") == 1, (
            "the retry must carry the marker — without it a fault re-applies and the loop "
            "can never be observed recovering"
        )

    async def test_a_task_that_never_fails_carries_no_marker(self, executor, mock_queue):
        """The stamp must not appear on the happy path, or every emission would read as a
        re-attempt and the fault would never fire at all."""
        seen: list[dict] = []
        responder = _scripted_responder({})

        def recording(env):
            seen.append(dict(env.get("inputs") or {}))
            return responder(env)

        mock_queue.reply_router.responder = recording
        await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert all(not s.get("prior_attempts") for s in seen)


class TestTheContractSaysWhichFrameworkRowsAreOwed:
    """#1374: two void counted rolls on two lines were one mechanism patched twice.

    The accepted-patch seam composed a corrected result from the failed attempt's rows
    plus whatever the verifier produced, so a framework row survived only if some earlier
    stage happened to write one. #1318 re-derived `required_files` when the attempt had
    CARRIED it — 1.7.2 roll 1, a booting app rejected on the pre-patch row. #1364 found
    the next shape, a contentless attempt carrying no rows at all — 1.7.3 roll 1, a
    booting app read `blocked_unverified`. What a task owes is its contract's statement;
    its attempt's history is not evidence about it.
    """

    def test_the_builder_owes_the_deliverable_row_and_the_qa_author_the_test_spine(self):
        from squadops.cycles.check_registry import framework_rows_owed

        assert framework_rows_owed("builder.assemble") == ("required_files",)
        assert framework_rows_owed("builder.assemble_repair") == ("required_files",)
        assert framework_rows_owed("qa.test") == (
            "tests_pass",
            "no_stub_fallback_tests",
            "no_self_mocking_tests",
        )

    def test_a_task_type_that_owes_nothing_is_handed_nothing(self):
        """The other half of #1318's rule stands: a dev task is never handed a spine row
        it does not emit. Inventing one would credit a check the task never ran."""
        from squadops.cycles.check_registry import framework_rows_owed

        assert framework_rows_owed("development.develop") == ()
        assert framework_rows_owed("not.a.task.type") == ()

    def test_the_producing_stage_is_named_for_every_owed_row(self):
        """The log line and the seam table read this. A row whose producer is 'unknown'
        is a row nobody can be held to."""
        from squadops.cycles.check_registry import framework_row_producer, framework_rows_owed

        owed = set(framework_rows_owed("builder.assemble")) | set(framework_rows_owed("qa.test"))
        assert owed
        assert all(framework_row_producer(check) != "unknown" for check in owed)

    def test_frontend_build_is_not_owed_by_anyone(self):
        """Deliberate: it is stack-conditional — the criteria pack emits
        `vc-frontend-builds` only where a frontend exists — so declaring it owed would
        manufacture a gap on every backend-only cycle, the same false-negative class in
        the other direction."""
        from squadops.cycles.check_registry import framework_rows_owed

        assert "frontend_build" not in framework_rows_owed("qa.test")


class TestAnOwedRowIsDerivedOnceAndAGapIsNamed:
    """The seam's two remaining behaviours, entered at `_try_accept_patch`."""

    def _builder_envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_7",
            agent_id="bob",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="builder.assemble",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={"resolved_config": {}, "expected_artifacts": ["Dockerfile"]},
            metadata={"role": "builder"},
        )

    def _contentless(self):
        return TaskResult(
            task_id="task_7",
            status="FAILED",
            outputs={"artifacts": [], "validation_result": {"checks": []}},
            error="no fenced blocks",
        )

    async def test_the_row_appears_exactly_once(self, executor):
        """Deriving beside a row the verifier already produced would put two
        `required_files` rows on one subject, and the ledger supersedes on
        `(check_id, subject, criterion_id)` — a duplicate is a coin flip about which
        value is final."""
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._builder_envelope(),
            self._contentless(),
            [{"name": "Dockerfile", "content": "FROM python:3.12\n"}],
            holder,
        )
        assert action == "accept_patch"
        rows = holder["patched_result"].outputs["validation_result"]["checks"]
        assert len([r for r in rows if r.get("check") == "required_files"]) == 1


class TestTheAcceptedRepairFactReachesTheCorrectionPolicy:
    """#994's wiring half. The guard is only as good as the fact it is handed, and the
    executor's loop is the only place that knows a prior round of this task was accepted —
    a guard that always reads `False` would be the #1289 shape: computed, threaded, inert.
    """

    def _envelope(self):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_dev_2",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="development.develop",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={"resolved_config": {}},
            metadata={"role": "dev"},
        )

    async def _capture(self, executor, cycle, accepted: set[str], **threaded) -> dict:
        import contextlib

        from squadops.execution.execution_errors import _ExecutionError

        seen: dict = {}

        async def _fake(*_a, **kw):
            seen.update(kw)
            raise _ExecutionError("stop here — the flag is what this asserts")

        executor._correction_runner.run_correction_protocol = _fake
        with contextlib.suppress(_ExecutionError, AttributeError, KeyError, TypeError):
            await executor._handle_task_outcome(
                result=TaskResult(
                    task_id="task_dev_2",
                    status="FAILED",
                    outputs={"outcome_class": TaskOutcome.SEMANTIC_FAILURE},
                    error="failed",
                ),
                envelope=self._envelope(),
                enriched_envelope=None,
                cycle=cycle,
                run_id="run_1",
                task_attempt_counts={},
                correction_counter={"n": 0},
                correction_signature_state={},
                scaffold_enforcement_carry=[],
                prior_outputs={},
                all_artifact_refs=[],
                stored_artifacts=[],
                completed_task_ids=[],
                plan_delta_refs=[],
                profile=_HARNESS_PROFILE,
                flow_run_id=None,
                patched_result_holder={},
                interface_manifest=None,
                accepted_repair_task_ids=accepted,
                **threaded,
            )
        return seen

    async def test_the_run_lived_dispute_carry_is_the_one_the_protocol_reads(self, executor, cycle):
        """SIP-0096 §17a: a repair's disputes are read by the task's next round only through
        this carry, so it must be the executor's run-lived object on every round. Bug caught:
        the carry dropped on this hop — the runner reads and writes nothing, and a repair's
        dispute (#1581's shape) is never adjudicated."""
        carry = {
            "task_dev_2": [{"check": "tests_pass", "reason": "the suite is wrong", "by": "dev"}]
        }
        seen = await self._capture(executor, cycle, set(), repair_dispute_carry=carry)
        assert seen.get("dispute_carry") is carry

    async def test_a_task_with_an_accepted_repair_is_reported_as_such(self, executor, cycle):
        seen = await self._capture(executor, cycle, {"task_dev_2"})
        assert seen.get("has_accepted_repair") is True

    async def test_a_task_without_one_is_not(self, executor, cycle):
        seen = await self._capture(executor, cycle, {"some_other_task"})
        assert seen.get("has_accepted_repair") is False


class TestQaSuiteRepairAfterAnEmissionFailureIsRetested:
    """#1586: a qa.test that failed at EMISSION never carried a `test_result`, and a plan
    author may attach only prose criteria to the qa task. Both were true on the 1.8.0
    absent-suite diagnostic (cyc_53d6ff52c989): the repair that supplied the missing suite
    was refused `no_typed_criteria`, the retest escape (keyed on the failed result's
    `test_result`) stayed shut, and the round terminated as a deadlock — with the retest one
    step downstream, able to run exactly that suite. The evidence is the suite the patch
    carries, the same key block 5 already uses (#1269)."""

    def _emission_failed_qa_result(self):
        # No `test_result`: the emission carried no suite, so nothing ever ran.
        return TaskResult(
            task_id="task_6",
            status="FAILED",
            outputs={
                "artifacts": [],
                "validation_result": {"passed": False, "checks": []},
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="qa emission carried no suite",
        )

    def _prose_only_envelope(self, task_type="qa.test", expected="tests/test_runs.py"):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="task_6",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type=task_type,
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "resolved_config": {},
                "artifact_contents": {},
                "expected_artifacts": [expected],
                # The 1.8.0 plan's shape: narrative only, not one typed row.
                "acceptance_criteria": [
                    "At least 8 test functions covering create, list and join.",
                    "All tests pass against the implemented backend.",
                ],
            },
            metadata={"role": "qa"},
        )

    def _suite_repair(self):
        return [{"name": "tests/test_runs.py", "content": "def test_create():\n    assert True\n"}]

    def _retest(self, passed):
        return TaskResult(
            task_id="retest",
            status="SUCCEEDED" if passed else "FAILED",
            outputs={
                "test_result": {
                    "executed": True,
                    "exit_code": 0 if passed else 1,
                    "tests_passed": passed,
                }
            },
            error=None if passed else "still failing",
        )

    def _kwargs(self, cycle):
        return {
            "run_id": "run_001",
            "cycle": cycle,
            "correction_attempts": 0,
            "prior_outputs": {},
            "all_artifact_refs": [],
            "stored_artifacts": [],
            "completed_task_ids": [],
            "plan_delta_refs": [],
            "profile": None,
            "flow_run_id": None,
        }

    async def test_the_supplied_suite_is_retested_and_a_pass_accepts(self, executor, cycle):
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest(True)
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._prose_only_envelope(),
            self._emission_failed_qa_result(),
            self._suite_repair(),
            holder,
            **self._kwargs(cycle),
        )
        assert action == "accept_patch"
        assert holder["patched_result"].outputs["test_result"]["tests_passed"] is True
        executor._correction_runner.reexecute_repaired_suite.assert_awaited_once()

    async def test_a_failing_retest_spends_the_round_rather_than_terminating(self, executor, cycle):
        """Before #1586 this was "break_correction" — the deadlock — and the suite never ran."""
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(
            return_value=self._retest(False)
        )
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._prose_only_envelope(),
            self._emission_failed_qa_result(),
            self._suite_repair(),
            holder,
            **self._kwargs(cycle),
        )
        assert action == "continue"
        assert "patched_result" not in holder
        executor._correction_runner.reexecute_repaired_suite.assert_awaited_once()

    async def test_a_repair_carrying_no_collected_suite_still_terminates(self, executor, cycle):
        """The #1221 guard survives: no typed criteria, no `test_result`, and no suite in
        the patch — nothing can decide, so the round is not re-taken blind."""
        executor._correction_runner.reexecute_repaired_suite = AsyncMock()
        holder: dict = {}
        action = await executor._try_accept_patch(
            self._prose_only_envelope(expected="tests/helpers.py"),
            self._emission_failed_qa_result(),
            [{"name": "tests/helpers.py", "content": "def client():\n    return None\n"}],
            holder,
            **self._kwargs(cycle),
        )
        assert action == "break_correction"
        assert holder == {}
        executor._correction_runner.reexecute_repaired_suite.assert_not_awaited()


class TestAProductsRepairedSuiteIsReadByTheProductsRunners:
    """SIP-0112 H.29: a repository-backed product's repaired suite is the files its own runners
    hold, not what its stack's vocabulary collects. ``nextjs_ts``'s collects under the scaffold's
    ``__tests__/`` only (#1534), and a product made from that blueprint runs under it (H.13's pin),
    though its own vitest collects wherever its configuration says.

    Entered at ``_try_accept_patch``, as the correction loop calls it, with the dispatched
    (enriched) envelope carrying the product's view, on the config ``prepare_cycle`` pins for a
    product made from ``nextjs_ts``. The failed task is #1586's shape: it failed at emission, so the
    suite the repair carries is the only evidence a retest could run. Bugs caught: a product's
    repair placed where its runner collects it never retested (the round ends as a deadlock); one
    placed by the scaffold's rule, where the product's runner never looks, retested as if it
    counted; a sample application's reading changed."""

    #: A Next.js product whose vitest collects ``*.test.ts`` under ``app`` (invented).
    _VIEW = {
        "commit": "c" * 40,
        "map": "- `app/runs/page.tsx`\n- `app/runs/route.ts`",
        "checks": [{"id": "unit", "argv": ["npx", "vitest", "run"]}],
        "runners": [
            {"runner": "vitest", "checks": ["unit"], "roots": ["app"],
             "file_pattern": "*.test.ts", "covers": ["app/**"]},
        ],
        "instructions": {},
        "existing_files": {},
    }  # fmt: skip
    _SUITE = "import { test } from 'vitest'\ntest('lists runs', () => {})\n"

    @pytest.fixture
    async def nextjs_config(self, monkeypatch):
        from tests.unit.cycles.test_blueprint_conventions import _made_from, _prepared

        monkeypatch.setenv("SQUADOPS__SANDBOX__PROVIDER", "noop")
        prepared = await _prepared(_made_from("nextjs_ts"))
        config = prepared.cycle.resolved_config()
        assert config["development_profile"] == "nextjs_ts"
        return config

    @staticmethod
    def _envelopes(config, expected, view):
        import dataclasses

        from squadops.tasks.models import TaskEnvelope

        base = TaskEnvelope(
            task_id="task_6",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="prj-tally",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={
                "resolved_config": config,
                "artifact_contents": {},
                "expected_artifacts": [expected],
                "acceptance_criteria": ["The run list shows every run."],
            },
            metadata={"role": "qa"},
        )
        if view is None:
            return base, base
        return base, dataclasses.replace(base, inputs={**base.inputs, "source_repository": view})

    @staticmethod
    def _emission_failed():
        return TaskResult(
            task_id="task_6",
            status="FAILED",
            outputs={
                "artifacts": [],
                "validation_result": {"passed": False, "checks": []},
                "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            },
            error="qa emission carried no suite",
        )

    @staticmethod
    def _kwargs(cycle):
        return {
            "run_id": "run_001",
            "cycle": cycle,
            "correction_attempts": 0,
            "prior_outputs": {},
            "all_artifact_refs": [],
            "stored_artifacts": [],
            "completed_task_ids": [],
            "plan_delta_refs": [],
            "profile": None,
            "flow_run_id": None,
        }

    @pytest.mark.parametrize(
        ("path", "view", "retested"),
        [
            # the product's runner collects it, though the scaffold's rule doesn't
            ("app/runs/runs.test.ts", _VIEW, True),
            # the scaffold's rule collects it, though the product's runner never looks there
            ("__tests__/runs.test.ts", _VIEW, False),
            # under the runner's root, but not a name it takes
            ("app/runs/runs.spec.ts", _VIEW, False),
            # a sample application keeps the stack's reading, both ways
            ("__tests__/runs.test.ts", None, True),
            ("app/runs/runs.test.ts", None, False),
            # a product with no runner to read keeps the stack's reading
            ("__tests__/runs.test.ts", {**_VIEW, "runners": []}, True),
        ],
        ids=[
            "product-runner-holds",
            "scaffold-rule-only",
            "product-pattern-misses",
            "sample-scaffold-rule",
            "sample-outside-rule",
            "product-without-runners",
        ],
    )
    async def test_a_repaired_suite_is_the_one_its_runner_collects(
        self, executor, cycle, nextjs_config, path, view, retested
    ):
        retest = AsyncMock(
            return_value=TaskResult(
                task_id="retest",
                status="SUCCEEDED",
                outputs={"test_result": {"executed": True, "exit_code": 0, "tests_passed": True}},
            )
        )
        executor._correction_runner.reexecute_repaired_suite = retest
        base, enriched = self._envelopes(nextjs_config, path, view)
        holder: dict = {}

        action = await executor._try_accept_patch(
            base,
            self._emission_failed(),
            [{"name": path, "content": self._SUITE}],
            holder,
            enriched_envelope=enriched,
            **self._kwargs(cycle),
        )

        if retested:
            assert action == "accept_patch"
            assert holder["patched_result"].outputs["test_result"]["tests_passed"] is True
            retest.assert_awaited_once()
            assert [a["name"] for a in retest.await_args.args[3]] == [path]
        else:
            # nothing could decide: no typed criteria, no prior result and no suite in the patch
            assert action == "break_correction"
            assert holder == {}
            retest.assert_not_awaited()


# ---------------------------------------------------------------------------
# SIP-0117 R4.4, R5.1: a remote operation in the outcome router and at patch acceptance
# ---------------------------------------------------------------------------

_OPERATION = {
    "contract": "game.scenario_verification",
    "mode": "play",
    "role": "qa",
    "skillset": "fixture-qa",
    "skillset_digest": "digest-1",
    "agent_id": "eve",
}
_SCENARIO = {"scenario_id": "open-the-map", "digest": "sha256:s", "assertions": ["opens", "closes"]}
_OPERATION_TASK_ID = "task-run_001-m002-qa.run_remote_operation"


def _row(assertion: str, status: str, reason: str = "") -> dict:
    check = f"scenario:open-the-map:{assertion}"
    row = {"check": check, "criterion_id": check, "status": status, "reason": reason}
    if status == "skipped":
        row["evidence_gap"] = True
    return row


def _records(content: str = "{}") -> dict:
    return {
        "name": "operation_assertions.json",
        "content": content,
        "type": "remote_operation_assertions",
    }


def _envelope():
    from squadops.tasks.models import TaskEnvelope

    return TaskEnvelope(
        task_id=_OPERATION_TASK_ID,
        agent_id="eve",
        cycle_id="cyc_001",
        pulse_id="p",
        project_id="hello_squad",
        task_type="qa.run_remote_operation",
        correlation_id="corr",
        causation_id=None,
        trace_id="t",
        span_id="s",
        inputs={
            "resolved_config": {},
            "operation": _OPERATION,
            "operation_scenario": _SCENARIO,
            "implementation_artifacts": ["src/map.py"],
            "acceptance_workspace_files": {"src/map.py": "def open_map():\n    return False\n"},
            "workspace_revision_id": "rev_before",
            "acceptance_criteria": [],
        },
        metadata={"role": "qa"},
    )


def _failed_result(*rows: dict, error: str = "scenario:open-the-map:opens: observed") -> TaskResult:
    return TaskResult(
        task_id=_OPERATION_TASK_ID,
        status="FAILED",
        outputs={
            "summary": "[qa] 1 passed, 1 failed",
            "role": "qa",
            "validation_result": {"checks": list(rows)},
            "artifacts": [_records(content='{"status": "completed", "run": "first"}')],
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
        },
        error=error,
    )


FAILED = _failed_result(
    _row("opens", "failed", "observed 'False', expected 'True'"), _row("closes", "passed")
)
REPAIR = [{"name": "src/map.py", "content": "def open_map():\n    return True\n"}]


def _classify(executor, cycle, result):
    return executor._classify_unhandled_outcome(
        (result.outputs or {}).get("outcome_class"),
        result,
        _envelope(),
        cycle,
        {},
        enriched_envelope=None,
    )


def test_an_executed_assertion_failure_goes_on_to_correction(executor, cycle):
    assert _classify(executor, cycle, FAILED) is None


@pytest.mark.parametrize(
    "result",
    [
        TaskResult(
            task_id="t",
            status="FAILED",
            outputs={"summary": "s", "outcome_class": TaskOutcome.SEMANTIC_FAILURE},
            error="skillset `fixture-qa` has changed since the cycle was created",
        ),
        _failed_result(_row("opens", "skipped", "operation_not_executed"), error="provider raised"),
    ],
    ids=["a supplier the deployment can't vouch for", "an operation that never ran"],
)
def test_a_failure_with_no_executed_assertion_ends_the_run_without_a_repair(
    executor, cycle, result
):
    """Bug caught: the loop's default sending any failure of this type to a dev repair, so a
    developer is asked to fix an application that was never run."""
    with pytest.raises(_ExecutionError, match="no executed failure to repair"):
        _classify(executor, cycle, result)


def _accept_kwargs(cycle, carry, enriched=None):
    """``accept()``'s keywords as the outcome router passes them, the dispatched envelope
    included (#3519)."""
    return {
        "run_id": "run_001",
        "cycle": cycle,
        "enriched_envelope": enriched if enriched is not None else _envelope(),
        "correction_attempts": 0,
        "prior_outputs": {},
        "all_artifact_refs": [],
        "stored_artifacts": [],
        "completed_task_ids": [],
        "plan_delta_refs": [],
        "profile": None,
        "flow_run_id": None,
        "repair_rejection_carry": carry,
    }


def _rerun_result(*rows, status="SUCCEEDED", error=None) -> TaskResult:
    return TaskResult(
        task_id="retest-run_001-00-s00-qa.run_remote_operation",
        status=status,
        outputs={
            "summary": "[qa] 2 passed, 0 failed",
            "validation_result": {"checks": list(rows)},
            "artifacts": [_records(content='{"status": "completed", "run": "rerun"}')],
        },
        error=error,
    )


async def test_a_repair_is_accepted_when_the_rerun_executes_and_passes_every_assertion(
    executor, cycle
):
    """Enters at ``_try_accept_patch``, as the executor's outcome router does. Bug caught: the
    repair refused unheard because the operation's task carries no typed criterion, or
    accepted with the failed run's rows and records still standing as the task's state."""
    executor._correction_runner.reexecute_operation = AsyncMock(
        return_value=_rerun_result(_row("opens", "passed"), _row("closes", "passed"))
    )
    holder: dict = {}

    action = await executor._try_accept_patch(
        _envelope(), FAILED, REPAIR, holder, **_accept_kwargs(cycle, {})
    )

    assert action == "accept_patch"
    corrected = holder["patched_result"]
    assert corrected.status == "SUCCEEDED" and corrected.error is None
    checks = corrected.outputs["validation_result"]["checks"]
    assert [(c["check"], c["status"]) for c in checks] == [
        ("scenario:open-the-map:opens", "passed"),
        ("scenario:open-the-map:closes", "passed"),
    ]
    stored = {a["name"]: a for a in corrected.outputs["artifacts"]}
    assert stored["src/map.py"]["content"] == "def open_map():\n    return True\n"
    assert '"run": "rerun"' in stored["operation_assertions.json"]["content"]
    assert corrected.outputs["summary"] == "[qa] 2 passed, 0 failed"
    # The re-run was handed the repaired file over the failed run's artifacts.
    handed = executor._correction_runner.reexecute_operation.await_args.args[3]
    assert {a["name"]: a["content"] for a in handed}["src/map.py"].endswith("return True\n")


@pytest.mark.parametrize(
    ("rerun", "why"),
    [
        (
            _rerun_result(
                _row("opens", "failed", "observed 'False', expected 'True'"),
                _row("closes", "passed"),
                status="FAILED",
            ),
            "the operation still fails on the repaired tree: scenario:open-the-map:opens",
        ),
        (
            _rerun_result(
                _row("opens", "skipped", "operation_not_executed"),
                _row("closes", "skipped", "operation_not_executed"),
            ),
            "the operation's re-run did not execute, so the repair is unverified",
        ),
        (
            _rerun_result(_row("opens", "passed"), _row("closes", "skipped", "missing")),
            "the operation's re-run did not execute, so the repair is unverified: "
            "scenario:open-the-map:closes: missing",
        ),
        (_rerun_result(error="no rows"), "the operation's re-run produced no assertion rows"),
        (None, "the operation could not be re-run on the repaired tree"),
    ],
    ids=["still failing", "did not run", "one assertion unexecuted", "no rows", "not dispatched"],
)
async def test_a_repair_is_refused_unless_the_rerun_passes_whole_and_the_next_round_is_told_why(
    executor, cycle, rerun, why
):
    """A repair is the claim that the scenario now holds. Bug caught: accepting it on a re-run
    that executed nothing or only some assertions, and stamping the patch as verified."""
    executor._correction_runner.reexecute_operation = AsyncMock(return_value=rerun)
    holder: dict = {}
    carry: dict = {}

    action = await executor._try_accept_patch(
        _envelope(), FAILED, REPAIR, holder, **_accept_kwargs(cycle, carry)
    )

    assert action == "continue"
    assert "patched_result" not in holder
    (recorded,) = carry[_envelope().task_id]
    assert why in recorded
    # #3557: the refused repair is one the plan-defect rule doesn't count, since the next round
    # routes the play before it.
    from squadops.cycles.correction_signature import (
        OPERATION_REPAIR_REFUSED_MARKER,
        repair_not_applied_in_round,
    )

    assert OPERATION_REPAIR_REFUSED_MARKER in recorded
    assert repair_not_applied_in_round([recorded], int(recorded.split()[2].rstrip(":")))


# SIP-0117 R5.32 (#3312): a setup-failure correction is judged by what it was sent to fix.

_ATTRIBUTED_ERROR = {"path": "src/map.py", "line": 2, "message": "attempt to call a nil value"}


def _setup_failed_round() -> TaskResult:
    """The play's result as R5.32's screen refuses it: every assertion not executed, the
    attribution on the outputs, and no row added."""
    return TaskResult(
        task_id=_OPERATION_TASK_ID,
        status="FAILED",
        outputs={
            "summary": "[qa] 0 passed, 0 failed, 2 not executed of 2",
            "role": "qa",
            "validation_result": {
                "checks": [
                    _row("opens", "skipped", "setup_failed"),
                    _row("closes", "skipped", "setup_failed"),
                ]
            },
            "artifacts": [_records(content='{"status": "completed", "run": "first"}')],
            "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
            "setup_attribution": {"attributed": True, "errors": [dict(_ATTRIBUTED_ERROR)]},
        },
        error="scenario open-the-map: its setup failed on the candidate",
    )


def _played_rerun(*rows: dict, script_errors: tuple[dict, ...] = ()) -> TaskResult:
    reading = {"status": "completed", "run": "rerun", "script_errors": list(script_errors)}
    rerun = _rerun_result(*rows, status="FAILED")
    return TaskResult(
        task_id=rerun.task_id,
        status=rerun.status,
        outputs={**rerun.outputs, "artifacts": [_records(content=json.dumps(reading))]},
        error="scenario:open-the-map:opens: observed",
    )


async def test_a_setup_failure_repair_that_establishes_the_setup_is_kept_and_what_then_fails_is_next(
    executor, cycle
):
    """Enters at ``_try_accept_patch``, as the outcome router does. Bug caught (#3312, the 2.9
    window's case 1): the repair cleared the attributed error and every assertion executed,
    one then failing on a separate defect. It was refused as "still fails", the unrepaired tree
    was replayed for the same compile error, and the next task re-made the same repair."""
    from squadops.execution.patch_acceptance import KEEP_PROGRESS, KEPT_NEXT_FAILURE_KEY

    executor._correction_runner.reexecute_operation = AsyncMock(
        return_value=_played_rerun(
            _row("opens", "failed", "observed 'False', expected 'True'"), _row("closes", "passed")
        )
    )
    holder: dict = {}
    carry: dict = {}

    action = await executor._try_accept_patch(
        _envelope(), _setup_failed_round(), REPAIR, holder, **_accept_kwargs(cycle, carry)
    )

    assert action == KEEP_PROGRESS
    next_failure = holder[KEPT_NEXT_FAILURE_KEY]
    assert next_failure.task_id == _OPERATION_TASK_ID
    assert [
        (c["check"], c["status"]) for c in next_failure.outputs["validation_result"]["checks"]
    ] == [
        ("scenario:open-the-map:opens", "failed"),
        ("scenario:open-the-map:closes", "passed"),
    ]
    (recorded,) = carry[_OPERATION_TASK_ID]
    assert "the repair is kept" in recorded
    assert "scenario:open-the-map:opens" in recorded


@pytest.mark.parametrize(
    ("round_result", "rerun"),
    [
        (
            _setup_failed_round(),
            _played_rerun(
                _row("opens", "failed", "observed 'False', expected 'True'"),
                _row("closes", "skipped", "setup_failed"),
            ),
        ),
        (
            _setup_failed_round(),
            _played_rerun(
                _row("opens", "failed", "observed 'False', expected 'True'"),
                _row("closes", "passed"),
                script_errors=({**_ATTRIBUTED_ERROR, "line": 3},),
            ),
        ),
        (
            FAILED,
            _played_rerun(
                _row("opens", "failed", "observed 'False', expected 'True'"),
                _row("closes", "passed"),
            ),
        ),
        (
            _setup_failed_round(),
            _played_rerun(_row("opens", "failed", "observed 'False', expected 'True'")),
        ),
        (
            _setup_failed_round(),
            _played_rerun(
                _row("opens", "failed", "observed 'False', expected 'True'"),
                _row("closes", "passed"),
                _row("closes", "passed"),
            ),
        ),
        (
            _setup_failed_round(),
            _played_rerun(
                _row("opens", "failed", "observed 'False', expected 'True'"),
                _row("spins", "passed"),
            ),
        ),
    ],
    ids=[
        "an assertion still not executed",
        "the attributed error still raised",
        "a round that was no setup-failure correction",
        "an assertion missing from the re-run",
        "an assertion repeated in the re-run",
        "an assertion the round never had",
    ],
)
async def test_a_failing_rerun_is_kept_only_for_a_setup_correction_that_cleared_what_it_was_sent_for(
    executor, cycle, round_result, rerun
):
    """Bug caught: keeping a repair whose setup still fails or whose named error still raises,
    extending the setup rule to an executed failure's repair, which #1522's rule judges, or
    keeping a re-run whose rows aren't the round's assertions, each once (the 2026-11-29 review)."""
    executor._correction_runner.reexecute_operation = AsyncMock(return_value=rerun)
    holder: dict = {}

    action = await executor._try_accept_patch(
        _envelope(), round_result, REPAIR, holder, **_accept_kwargs(cycle, {})
    )

    assert action == "continue"
    assert "patched_result" not in holder


async def test_the_rerun_is_sent_the_dispatched_envelope_and_without_one_is_refused_by_name(
    executor, cycle
):
    """#3519, entered at ``_try_accept_patch``, where the outcome router hands the repair to its
    acceptance. Bugs caught: the re-run built from the base envelope, which lacks what dispatch
    laid in (the place the cycle pins, #3511), so a worker holding a place refuses it; or, with no
    dispatched envelope, re-run on less with nothing said."""
    import dataclasses

    executor._correction_runner.reexecute_operation = AsyncMock(
        return_value=_rerun_result(_row("opens", "passed"), _row("closes", "passed"))
    )
    dispatched = dataclasses.replace(
        _envelope(), inputs={**_envelope().inputs, "operation_place": "e" * 64}
    )

    await executor._try_accept_patch(
        _envelope(), FAILED, REPAIR, {}, **_accept_kwargs(cycle, {}, enriched=dispatched)
    )

    assert executor._correction_runner.reexecute_operation.await_args.args[2] is dispatched

    executor._correction_runner.reexecute_operation.reset_mock()
    carry: dict = {}
    kwargs = {**_accept_kwargs(cycle, carry), "enriched_envelope": None}

    action = await executor._try_accept_patch(_envelope(), FAILED, REPAIR, {}, **kwargs)

    assert action == "continue"
    executor._correction_runner.reexecute_operation.assert_not_awaited()
    (recorded,) = carry[_envelope().task_id]
    assert "the dispatched envelope it ran with wasn't handed" in recorded
