"""#1824: a campaign retries a cycle that failed outside the work.

SIP-0109 §10's retry rows read ``rejected`` with an environment attribution, and no cycle produced
that reading: a run that fails on infrastructure reaches no verdict, and nothing declared its
ending, so it read ``unattributed`` and every such failure escalated to the owner (0 of 156 stored
failed cycles read the environment class).

What bugs would these catch?
- An ending outside the work recorded as ``other`` again: the box refusing a run past its bound,
  or the queue refusing a dispatch.
- A task timeout read as infrastructure. The model may still have been working (#995), and a retry
  would hide a defect in the work.
- The retry rows keyed on the verdict again, so a failed run with no verdict escalates.
- ``blocked_unverified`` outranking the environment attribution (§24bh). A run the box refused
  verified nothing, so finalization records it ``blocked_unverified``, and row 8's repair has no
  approved plan to work under. That was the live campaign of 2026-10-06 (``cmp_a17471e90130``):
  the run ended ``infrastructure_failed``, the attribution read the environment, and the decision
  was row 8.

Each test enters where the live run does: the admission wait and the terminal mapping the
executor's single ``except`` calls, finalization's verification summary for the run, then the
real assessment over the run's stored summaries, then the decision.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from squadops.campaigns.continuation import (
    CycleEnding,
    EndedCycle,
    PendingAction,
    campaign_continuation_decision,
)
from squadops.campaigns.models import CampaignState, CycleKind
from squadops.cycles.cycle_assessment import AssessorIdentity, CycleEvidence, RunRecord, assess
from squadops.cycles.failure_attribution import AttributionClass, TerminalKind
from squadops.cycles.llm_usage import RunUsage
from squadops.cycles.models import RunStatus
from squadops.cycles.run_loop_summary import RunLoopSummary, RunTerminalDecision
from squadops.cycles.verification_integrity import CycleOutcome, RunVerdict
from squadops.execution.execution_errors import (
    _ExecutionError,
    _PausedError,
    _RecruitmentRejectedError,
)
from squadops.execution.run_admission import RunAdmission
from squadops.execution.run_completion import RunCompletion, resolve_terminal_outcome
from squadops.ports.comms.queue import QueueError
from squadops.ports.sandbox import SandboxUnreachable
from squadops.projects.workspaces import SandboxUnavailable
from tests.unit.campaigns.builders import campaign
from tests.unit.campaigns.test_continuation import assessment as continuation_assessment
from tests.unit.campaigns.test_continuation import counters

CYCLE = "cyc_000000000001"
T0 = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
CAMPAIGN = campaign(state=CampaignState.EVALUATING)


async def _refused_by_the_box() -> _ExecutionError:
    """A run outside every campaign on a box a foreign model holds: refused at once."""
    held = SimpleNamespace(
        allowed=False, refusal="foreign_model", reasons=("llama3.1:8b holds the box",)
    )
    executor = SimpleNamespace(
        _box_verdict=AsyncMock(return_value=held),
        _campaign_registry=None,
        _cycle_registry=SimpleNamespace(
            get_cycle=AsyncMock(return_value=SimpleNamespace(campaign_id=None))
        ),
    )
    with pytest.raises(_ExecutionError) as refused:
        await RunAdmission(executor=lambda: executor).await_box("run_1", CYCLE)
    return refused.value


def _assessed(
    terminal: RunTerminalDecision, verdict: RunVerdict | None = None, *, status: str | None = None
):
    """The real assessment of a one-run cycle whose stored summary records ``terminal``.
    ``verdict=None`` is a run that failed before any verification summary."""
    run = RunRecord(
        run_id="run_1",
        run_number=1,
        workload_type="implementation",
        status=status or ("failed" if verdict is None else "completed"),
        started_at=T0,
        finished_at=T0,
    )
    summary = RunLoopSummary(
        run_id="run_1",
        usage=RunUsage(by_task_type={}, tasks_reported=0, tasks_unreported=()),
        terminal=terminal,
    )
    evidence = CycleEvidence(
        cycle_id=CYCLE,
        runs=(run,),
        verification_summary_runs=() if verdict is None else ("run_1",),
        loop_summaries={"run_1": summary},
    )
    outcome = CycleOutcome(
        verdict=verdict or RunVerdict.REJECTED,
        verified=(),
        failed=(),
        unverified=(),
        run_count=1,
        criteria_verified=(),
        criteria_total=(),
    )
    return assess(outcome, evidence, assessor=AssessorIdentity("2.1.0", None))


def _decided(latest, **count_overrides):
    return campaign_continuation_decision(
        CAMPAIGN,
        counters(**count_overrides),
        EndedCycle(CYCLE, CycleKind.INCREMENT, CycleEnding.ASSESSED),
        latest,
    )


async def test_a_run_the_box_refuses_is_retried_by_its_campaign():
    """The whole path, as the live run takes it: the admission wait's refusal, the executor's
    terminal mapping, the verification summary finalization records for a failed run that
    verified nothing, the real assessment over both stored summaries, and the decision."""
    outcome = resolve_terminal_outcome(await _refused_by_the_box(), "run_1")
    finalized = RunCompletion._aggregate_verification(None, None, RunStatus.FAILED)
    latest = _assessed(outcome.terminal, finalized.verdict, status="failed")

    assert outcome.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED
    assert finalized.verdict is RunVerdict.BLOCKED_UNVERIFIED
    assert latest.attribution.attribution.primary is (
        AttributionClass.ENVIRONMENT_OR_INFRASTRUCTURE_FAILURE
    )
    decision = _decided(latest)
    assert (decision.row, decision.action) == (10, PendingAction.RETRY)
    spent = _decided(latest, retry_cycles=1)
    assert (spent.row, spent.action) == (11, PendingAction.ESCALATE)


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (QueueError("Failed to publish message: connection refused"), "infrastructure_failed"),
        # #3803: the change couldn't be checked, by a sandbox that is away or that isn't there.
        (SandboxUnreachable("the sandbox service is unreachable"), "infrastructure_failed"),
        (SandboxUnavailable("no sandbox client to seed through"), "infrastructure_failed"),
        (RuntimeError("an unexpected defect"), "other"),
        (
            _ExecutionError(
                "Task t-1 failed: Timed out waiting for agent neo after 1800.0s",
            ),
            "other",
        ),
    ],
    ids=[
        "the-queue-refuses-a-dispatch",
        "the-sandbox-is-away",
        "no-sandbox-is-configured",
        "an-unexpected-error",
        "a-task-timeout",
    ],
)
def test_only_an_unambiguous_fault_outside_the_work_ends_as_infrastructure(exc, kind):
    outcome = resolve_terminal_outcome(exc, "run_1")

    assert outcome.terminal.kind == kind


@pytest.mark.parametrize(
    ("exc", "classified"),
    [
        (_PausedError("Task t-1 blocked: the prompt is past the served window"), "task_blocked"),
        (_RecruitmentRejectedError("neo", "upcoming_hard_duty_window"), "recruitment_deferred"),
    ],
    ids=["a-blocked-task", "a-duty-deferral"],
)
def test_a_run_only_a_person_would_resume_is_retried_by_its_campaign_then_brought_to_one(
    exc, classified
):
    """#3809, to the decision. Bugs caught: the run paused, which its Campaign never hears; or its
    ending read as the work's, and repaired. A cycle outside every campaign still pauses."""
    alone = resolve_terminal_outcome(exc, "run_1", cycle=SimpleNamespace(campaign_id=None))
    ended = resolve_terminal_outcome(exc, "run_1", cycle=SimpleNamespace(campaign_id="cmp_1"))
    finalized = RunCompletion._aggregate_verification(None, None, RunStatus.FAILED)
    latest = _assessed(ended.terminal, finalized.verdict, status="failed")

    assert alone.run_status is RunStatus.PAUSED
    assert (ended.run_status, ended.failure_reason) == (RunStatus.FAILED, str(exc))
    assert ended.terminal.failure_classification == classified
    decision, spent = _decided(latest), _decided(latest, retry_cycles=1)
    assert (decision.row, decision.action) == (10, PendingAction.RETRY)
    assert (spent.row, spent.action) == (11, PendingAction.ESCALATE)


@pytest.mark.parametrize(
    ("terminal", "expected"),
    [
        # Before #1824, a failed run's ending read `other`: unattributed, row 14.
        (TerminalKind.OTHER, (14, PendingAction.ESCALATE)),
        (TerminalKind.INFRASTRUCTURE_FAILED, (10, PendingAction.RETRY)),
    ],
    ids=["an-ending-nothing-declared", "an-infrastructure-ending"],
)
def test_a_failed_run_with_no_verdict_is_retried_only_on_an_infrastructure_ending(
    terminal, expected
):
    latest = _assessed(RunTerminalDecision(kind=terminal))

    decision = _decided(latest)

    assert (decision.row, decision.action) == expected


@pytest.mark.parametrize(
    ("verdict", "environment", "expected"),
    [
        (RunVerdict.BLOCKED_UNVERIFIED, True, (10, PendingAction.RETRY)),
        (RunVerdict.REJECTED, True, (10, PendingAction.RETRY)),
        # Control: without the environment attribution, blocked keeps its own rows.
        (RunVerdict.BLOCKED_UNVERIFIED, False, (8, PendingAction.REPAIR)),
    ],
    ids=["blocked-is-retried", "rejected-is-retried", "blocked-without-it-is-repaired"],
)
def test_an_environment_attribution_outranks_the_verdict(verdict, environment, expected):
    """Precedence alone (§24bh): the attribution is set directly, as the continuation suite sets
    it."""
    decision = _decided(continuation_assessment(verdict, environment=environment))

    assert (decision.row, decision.action) == expected
