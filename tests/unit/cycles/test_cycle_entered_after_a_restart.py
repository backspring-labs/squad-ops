"""A cycle taken up by a runtime started again goes on as it would have without the restart
(SIP-0109 §24fs; #3828).

Entered at ``execute_cycle(reentry=True)``, the call the launcher's startup re-attach makes, on the
real executor over the memory registry. What a run does is stubbed; what the loop, the gates and
the completion boundary do with it is not.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from adapters.cycles.filesystem_artifact_vault import FilesystemArtifactVault
from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
from squadops.campaigns.gate import INCREMENT_RULING_GATE
from squadops.cycles.models import (
    Cycle,
    Gate,
    GateDecision,
    GateDecisionValue,
    Run,
    RunHalt,
    RunStatus,
    TaskFlowPolicy,
)
from squadops.execution.workload_gate import PLAN_VALIDATION_DECIDER
from squadops.memory.emergency import EMERGENCY_RESTART_OVERRIDE
from tests.unit.cycles.test_increment_gate_wiring import _BASELINE, _CHANGE_REQUEST, _ref

pytestmark = [pytest.mark.domain_cycles]

T0 = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
PLAN_GATE = "progress_plan_review"
BUILD = [{"type": "framing"}, {"type": "implementation"}]
REPAIR = [{"type": "implementation"}]
INCREMENT = [
    {"type": "proposal", "gate": INCREMENT_RULING_GATE},
    {"type": "framing", "gate": PLAN_GATE},
    {"type": "implementation"},
]
_STORED = {
    "proposal": _ref("art_cr", "change_request", "change_request.yaml", _CHANGE_REQUEST),
    "framing": _ref(
        "art_plan", "control_implementation_plan", "implementation_plan.yaml", "tasks: [unclosed"
    ),
}


class _Box:
    """What outlives a runtime process: the registry and the vault."""

    def __init__(self, folder) -> None:
        self.registry = MemoryCycleRegistry()
        self.vault = FilesystemArtifactVault(folder)

    def executor(self, run_it=None):
        """One runtime process: its executor, whose runs do what ``run_it`` does."""
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        executor = DispatchedFlowExecutor(
            cycle_registry=self.registry, artifact_vault=self.vault, queue=AsyncMock(),
            squad_profile=AsyncMock(), task_timeout=5.0, project_registry=None,
            campaign_registry=None, campaign_progress=None, box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(), proposal_evidence=NoOpProposalEvidence(),
        )  # fmt: skip
        executor._workload_gate._submit_proposal = AsyncMock()
        executor._workload_gate._store_review_packet = AsyncMock(return_value=None)
        executor._workload_gate._plan_review_tier = AsyncMock(return_value=None)
        # A design that asks something waits for a person, as every plan here does.
        executor._design_questions_for_gate = AsyncMock(return_value=["which store?"])
        executor.execute_run = run_it or AsyncMock()
        refused = executor._reject_invalid_plan_before_workload_gate

        async def refuse_the_stored_plan(run, cycle, gate_name):
            return await refused(run, cycle, gate_name) if run.artifact_refs else []

        # A run these tests give no plan stands for one whose plan is sound.
        executor._reject_invalid_plan_before_workload_gate = refuse_the_stored_plan
        return executor

    async def stores(self, run_id: str, workload: str) -> None:
        """The run's own document: its change request, or its plan."""
        ref, content = _STORED[workload]
        artifact_id = f"{ref.artifact_id}_{run_id}"
        ref = dataclasses.replace(ref, artifact_id=artifact_id, run_id=run_id, cycle_id="cyc_1")
        await self.vault.store(ref, content)
        await self.registry.append_artifact_refs(run_id, (artifact_id,))


@pytest.fixture
def box(tmp_path) -> _Box:
    return _Box(tmp_path)


async def _cycle_of(registry: MemoryCycleRegistry, sequence: list[dict], **defaults) -> Cycle:
    cycle = Cycle(
        cycle_id="cyc_1",
        project_id="group_run",
        created_at=T0,
        created_by="launcher",
        prd_ref=None,
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(
            mode="sequential",
            gates=tuple(
                Gate(name=name, description="", after_task_types=())
                for name in (INCREMENT_RULING_GATE, PLAN_GATE)
            ),
        ),
        build_strategy="fresh",
        applied_defaults={"workload_sequence": sequence, "implementation_plan": True, **defaults},
        execution_overrides={
            "campaign_proposal": {
                "proposal_id": "prop_cap",
                "version": 1,
                "max_revisions": 2,
                "baseline_manifest": _BASELINE,
            }
        },
    )
    await registry.create_cycle(cycle)
    return cycle


async def _run_left(registry, number: int, workload: str, *statuses: RunStatus) -> Run:
    run = Run(
        run_id=f"run_{number}",
        cycle_id="cyc_1",
        run_number=number,
        status="queued",
        initiated_by="system",
        resolved_config_hash="cfg",
        workload_type=workload,
    )
    await registry.create_run(run)
    for status in statuses:
        await registry.update_run_status(run.run_id, status)
    return run


@pytest.mark.parametrize("sequence", [BUILD, REPAIR], ids=["a-sequence", "a-single-run"])
@pytest.mark.parametrize(
    ("left", "stopped_because"),
    [
        (RunStatus.COMPLETED, "sequence_completed"),
        (RunStatus.FAILED, "run_failed"),
        (RunStatus.PAUSED, "run_paused"),
        (RunStatus.CANCELLED, "run_cancelled"),
    ],
)
async def test_a_run_that_ended_before_the_restart_ends_its_cycle_and_is_never_run_again(
    box, sequence, left, stopped_because
):
    """Bugs caught: a failed, paused or cancelled run whose cycle nobody ends, so its campaign
    waits for good; and a repair's completed run started again, refused by the registry, and its
    passing verification overwritten with an empty one."""
    registry = box.registry
    await _cycle_of(registry, sequence)
    if len(sequence) > 1:
        await _run_left(registry, 1, "framing", RunStatus.RUNNING, RunStatus.COMPLETED)
    last = await _run_left(registry, 2, "implementation", RunStatus.RUNNING, left)
    executor = box.executor()

    await executor.execute_cycle("cyc_1", last.run_id, reentry=True)

    executor.execute_run.assert_not_awaited()
    assert (await registry.get_run(last.run_id)).status == left.value
    end = await registry.get_cycle_end("cyc_1")
    if len(sequence) == 1 and left != RunStatus.CANCELLED:
        stopped_because = "single_workload_ended"
    assert (end.last_run_id, end.stopped_because) == (last.run_id, stopped_because)


async def test_a_persons_retry_still_runs_an_ended_run(box):
    """The control. Bug caught: a retry or a resume read as a restart's, which would end the cycle
    on the run a person asked for."""
    registry = box.registry
    await _cycle_of(registry, REPAIR)
    run = await _run_left(registry, 1, "implementation", RunStatus.RUNNING, RunStatus.PAUSED)
    executor = box.executor()

    await executor.execute_cycle("cyc_1", run.run_id)

    assert [c.args[1] for c in executor.execute_run.await_args_list] == [run.run_id]


#: What each gate answers in turn: two versions of a proposal and three of a plan, one the
#: framework refused and one a reviewer returned.
_ANSWERS = {
    "proposal": [
        (GateDecisionValue.RETURNED_FOR_REVISION, "name the lamp"),
        (GateDecisionValue.APPROVED, None),
    ],
    "framing": [
        None,  # its plan doesn't parse: the framework refuses it, and nobody is asked
        (GateDecisionValue.RETURNED_FOR_REVISION, "split the store"),
        (GateDecisionValue.APPROVED, None),
    ],
    "implementation": [],
}


class _Died(BaseException):
    """The process stops here."""


@pytest.mark.parametrize("stop_at", range(2, 7))
async def test_a_run_entered_after_a_restart_is_handed_what_the_loop_had_handed_it(box, stop_at):
    """An increment whose proposal is returned once, and whose plan the framework refuses once and
    a reviewer returns once. The process dies as it starts its ``stop_at``-th run, and another
    takes the cycle up there: that run is handed what the first process had handed it, from the
    record. Bugs caught: a revision taken up without the reviewer's note, the version or the
    document it revises; a re-roll without the refusals; or a budget that starts again."""
    await _cycle_of(box.registry, INCREMENT, framing_max_rerolls=1, manifest_max_attempts=1)
    await _run_left(box.registry, 1, "proposal")
    answers = {workload: iter(given) for workload, given in _ANSWERS.items()}
    handed: dict[str, list[dict | None]] = {}

    async def run_it(cycle_id, run_id, profile_id=None, *, forwarding_overrides=None):
        handed.setdefault(run_id, []).append(forwarding_overrides)
        if len(handed) == stop_at and len(handed[run_id]) == 1:
            raise _Died
        workload = (await box.registry.get_run(run_id)).workload_type
        await box.registry.update_run_status(run_id, RunStatus.RUNNING)
        answer = next(answers[workload], None)
        if workload == "proposal" or (workload == "framing" and answer is None):
            await box.stores(run_id, workload)
        await box.registry.update_run_status(run_id, RunStatus.COMPLETED)
        if answer is not None:
            gate = INCREMENT_RULING_GATE if workload == "proposal" else PLAN_GATE
            await box.registry.record_gate_decision(
                run_id, GateDecision(gate, answer[0], "human:reviewer", T0, answer[1])
            )

    with pytest.raises(_Died):
        await box.executor(run_it).execute_cycle("cyc_1", "run_1")
    last = max(await box.registry.list_runs("cyc_1"), key=lambda r: r.run_number)
    await box.executor(run_it).execute_cycle("cyc_1", last.run_id, reentry=True)

    before, after = handed[last.run_id]
    assert after == before
    runs = await box.registry.list_runs("cyc_1")
    assert [(r.workload_type, r.status) for r in runs] == [
        ("proposal", "cancelled"),
        ("proposal", "completed"),
        ("framing", "cancelled"),
        ("framing", "cancelled"),
        ("framing", "completed"),
        ("implementation", "completed"),
    ]
    revised, _, rerolled, returned, built = [handed[r.run_id][-1] for r in runs[1:]]
    assert revised["campaign_proposal"]["supervisor_note"] == "name the lamp"
    assert revised["campaign_proposal"]["version"] == 2
    [refusal] = rerolled["framing_rejection_context"]["rejection_reasons"]
    assert refusal.startswith("framing attempt 1: ")
    assert returned["framing_rejection_context"]["rejection_reasons"] == ["split the store"]
    assert returned["framing_revision_source"] == runs[3].run_id
    assert "framing_rejection_context" not in built
    assert (await box.registry.get_cycle_end("cyc_1")).stopped_because == "sequence_completed"


@pytest.mark.parametrize(
    ("workload", "gate", "decision", "decided_by", "handed"),
    [
        (
            "proposal",
            INCREMENT_RULING_GATE,
            GateDecisionValue.RETURNED_FOR_REVISION,
            "human:reviewer",
            lambda o: o["campaign_proposal"]["supervisor_note"],
        ),
        (
            "framing",
            PLAN_GATE,
            GateDecisionValue.RETURNED_FOR_REVISION,
            "human:reviewer",
            lambda o: o["framing_rejection_context"]["rejection_reasons"][0],
        ),
        (
            "framing",
            PLAN_GATE,
            GateDecisionValue.REJECTED,
            PLAN_VALIDATION_DECIDER,
            lambda o: o["framing_rejection_context"]["rejection_reasons"][0].partition(": ")[2],
        ),
    ],
    ids=["a-returned-proposal", "a-returned-plan", "a-refused-plan"],
)
@pytest.mark.parametrize("superseded", [True, False], ids=["superseded", "decided-alone"])
async def test_a_run_returned_or_refused_is_given_its_one_successor(
    box, workload, gate, decision, decided_by, handed, superseded
):
    """The process died after the decision, or after the run was superseded for it, and before its
    revision's run was created. Bugs caught: no run left that anything would start, so the campaign
    waits for good; the superseded run read as one a person cancelled, which would end the cycle; a
    run given a second version while the first still holds its place; or a refused plan read as a
    person's rejection, with no re-roll."""
    registry = box.registry
    await _cycle_of(registry, INCREMENT)
    run = await _run_left(registry, 1, workload, RunStatus.RUNNING, RunStatus.COMPLETED)
    await box.stores(run.run_id, workload)
    await registry.record_gate_decision(
        run.run_id, GateDecision(gate, decision, decided_by, T0, "say why")
    )
    if superseded:
        await registry.supersede_run(run.run_id)
    ran: list[tuple[str, dict]] = []

    async def run_it(cycle_id, run_id, profile_id=None, *, forwarding_overrides=None):
        ran.append((run_id, forwarding_overrides))
        await registry.update_run_status(run_id, RunStatus.RUNNING)
        await registry.update_run_status(run_id, RunStatus.FAILED)

    await box.executor(run_it).execute_cycle("cyc_1", run.run_id, reentry=True)

    [first, revision] = await registry.list_runs("cyc_1")
    assert first.status == "cancelled"
    assert (revision.workload_type, revision.run_number) == (workload, 2)
    [(entered, overrides)] = ran
    assert entered == revision.run_id
    if decided_by == PLAN_VALIDATION_DECIDER and not superseded:
        assert "parse" in handed(overrides)  # the plan is judged again, and refused again
    else:
        assert handed(overrides) == "say why"


@pytest.mark.parametrize(
    ("decision", "decided_by", "stopped_because"),
    [
        (GateDecisionValue.REJECTED, PLAN_VALIDATION_DECIDER, "plan_rejected"),
        (GateDecisionValue.RETURNED_FOR_REVISION, "human:reviewer", "revision_unavailable"),
    ],
    ids=["refused-plans", "returned-plans"],
)
async def test_a_plans_budget_goes_on_after_a_restart(box, decision, decided_by, stopped_because):
    """One re-roll and one revision are allowed, and the first plan spent it. The runtime starts
    again as the second plan's run completes with the same answer. Bug caught: a budget that starts
    again with each restart, so a plan is written over and over."""
    registry = box.registry
    await _cycle_of(registry, INCREMENT, framing_max_rerolls=1, manifest_max_attempts=1)
    for number in (1, 2):
        run = await _run_left(registry, number, "framing", RunStatus.RUNNING, RunStatus.COMPLETED)
        if decided_by == PLAN_VALIDATION_DECIDER:
            await box.stores(run.run_id, "framing")
        await registry.record_gate_decision(
            run.run_id, GateDecision(PLAN_GATE, decision, decided_by, T0, "again")
        )
        if number == 1:
            await registry.supersede_run(run.run_id)

    await box.executor().execute_cycle("cyc_1", run.run_id, reentry=True)

    assert len(await registry.list_runs("cyc_1")) == 2
    assert (await registry.get_cycle_end("cyc_1")).stopped_because == stopped_because


async def test_a_run_rejected_by_a_person_is_not_read_as_superseded(box):
    """A person's rejection stops the cycle and leaves its run completed; a cancel that follows is
    a person's too. Bug caught: that cancel read as a revision's, and a new run started."""
    registry = box.registry
    await _cycle_of(registry, INCREMENT)
    run = await _run_left(registry, 1, "framing", RunStatus.RUNNING, RunStatus.COMPLETED)
    await registry.record_gate_decision(
        run.run_id,
        GateDecision(PLAN_GATE, GateDecisionValue.REJECTED, "human:reviewer", T0, "not this"),
    )
    await registry.supersede_run(run.run_id)
    executor = box.executor()

    await executor.execute_cycle("cyc_1", run.run_id, reentry=True)

    executor.execute_run.assert_not_awaited()
    assert len(await registry.list_runs("cyc_1")) == 1
    assert (await registry.get_cycle_end("cyc_1")).stopped_because == "run_cancelled"


@pytest.mark.parametrize("left", ["halted", "restart-created"])
@pytest.mark.parametrize("sequence", [BUILD, REPAIR], ids=["a-sequence", "a-single-run"])
async def test_a_halted_run_is_restarted_after_the_process_died(box, sequence, left):
    """SIP-0110 §A.3.8: a withdrawn instruction halts a run, and its cycle restarts it from the
    task that received it. Bugs caught: a halted run passed over when the process died before its
    restart, so the cycle ends or waits; or the restart started from the beginning, because where
    it starts again from was in the dead process's memory."""
    registry = box.registry
    await _cycle_of(registry, sequence)
    workload = sequence[0]["type"]
    halted = await _run_left(registry, 1, workload, RunStatus.RUNNING)
    await registry.record_run_halt(
        halted.run_id, RunHalt("mrec_1", "ada", "wrong table", T0, restart_from_task_id="task-9")
    )
    await registry.cancel_run(halted.run_id)
    entered = halted
    if left == "restart-created":
        entered = await _run_left(registry, 2, workload)
        await registry.record_restart(halted.run_id, entered.run_id)
    ran: list[tuple[str, dict]] = []

    async def run_it(cycle_id, run_id, profile_id=None, *, forwarding_overrides=None):
        ran.append((run_id, forwarding_overrides))
        await registry.update_run_status(run_id, RunStatus.RUNNING)
        await registry.update_run_status(run_id, RunStatus.FAILED)

    await box.executor(run_it).execute_cycle("cyc_1", entered.run_id, reentry=True)

    [_, restart] = await registry.list_runs("cyc_1")
    assert ran == [
        (
            restart.run_id,
            {
                EMERGENCY_RESTART_OVERRIDE: {
                    "source_run_id": halted.run_id,
                    "before_task_id": "task-9",
                }
            },
        )
    ]
