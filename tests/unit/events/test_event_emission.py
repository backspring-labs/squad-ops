"""Emission coverage tests — every taxonomy event has at least one valid emission point.

Phase 3e: Validates that each of the 28 EventType constants is referenced
in at least one emit() call site (executor or route). Uses AST-level source
scanning to verify wiring without executing the full pipeline.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from squadops.events.types import EventType

pytestmark = [pytest.mark.domain_events]

# ---- Source-level coverage: every EventType constant appears in an emit() call ----

# Collect all 29 event type constant names
_ALL_EVENT_TYPE_ATTRS = [
    attr
    for attr in dir(EventType)
    if not attr.startswith("_")
    and attr == attr.upper()
    and isinstance(getattr(EventType, attr), str)
]

# SIP-0083 workload events — all emission points now present
_SIP_0083_PENDING_EMISSION: set[str] = set()


def _find_event_type_refs_in_file(filepath: Path) -> set[str]:
    """Parse a Python file and return EventType.X references found."""
    source = filepath.read_text()
    tree = ast.parse(source)
    refs = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            # Match EventType.SOMETHING
            if (
                isinstance(node.value, ast.Name)
                and node.value.id == "EventType"
                and node.attr in _ALL_EVENT_TYPE_ATTRS
            ):
                refs.add(node.attr)
    return refs


# Source files that contain emit() calls (or decide the event type an emit
# call uses — SIP-0097 slice 2 moved the run-terminal mapping, and its
# EventType references, to the RunCompletion module; the executor's single
# collapsed handler emits what the mapping decides. Slice 3 moved the
# correction protocol, and its emit sites, to the CorrectionRunner module;
# slice 4 did the same for the pulse path and the PulseBoundaryRunner;
# slice 5 moved the retry loop's per-attempt TASK_* emits to TaskDispatcher;
# #1507 step 2 moved the run's RUN_STARTED/RUN_RESUMED announcement to RunProvisioning;
# #1507 step 3 moved the inter-workload gate's emits to WorkloadGate.)
_EXECUTOR_PATH = Path("src/squadops/execution/dispatched_flow_executor.py")
_RUN_PROVISIONING_PATH = Path("src/squadops/execution/run_provisioning.py")
_WORKLOAD_GATE_PATH = Path("src/squadops/execution/workload_gate.py")
_RUN_COMPLETION_PATH = Path("src/squadops/execution/run_completion.py")
_CORRECTION_RUNNER_PATH = Path("src/squadops/execution/correction_runner.py")
_PULSE_BOUNDARY_RUNNER_PATH = Path("src/squadops/execution/pulse_boundary_runner.py")
_TASK_DISPATCHER_PATH = Path("src/squadops/execution/task_dispatcher.py")
# SIP-0110 §5ag (#2178): a run held on a task's binding sections pauses and resumes here.
_BINDING_HOLDS_PATH = Path("src/squadops/execution/binding_holds.py")
_CYCLES_ROUTE = Path("src/squadops/api/routes/cycles/cycles.py")
# SIP-0109 #1799: the cycle cancel path moved here, shared by the cycle route and a campaign's
# abort, and its CYCLE_CANCELLED emit with it.
_CANCELLATION = Path("src/squadops/api/routes/cycles/cancellation.py")
# SIP-0109 §13: each applied control-log row is projected as campaign.transitioned, by the one
# builder the campaign routes and every other writer use (step 6).
_CAMPAIGN_PROJECTION = Path("src/squadops/campaigns/projection.py")
# SIP-0109 §12b: a campaign's launch creates a cycle's first run by its own path, and announces
# it as the create route does (cycle.created).
_CAMPAIGN_LAUNCH = Path("src/squadops/api/campaign_launch.py")
_RUNS_ROUTE = Path("src/squadops/api/routes/cycles/runs.py")
# #1986: every gate decision is recorded by one function, which emits the one gate.decided.
_GATE_DECISIONS = Path("src/squadops/cycles/gate_decisions.py")
_ARTIFACTS_ROUTE = Path("src/squadops/api/routes/cycles/artifacts.py")
# #1990: the storage path's and the repair path's scaffold-integrity enforcement, one emitter.
_SCAFFOLD_INTEGRITY = Path("src/squadops/cycles/scaffold_integrity_evidence.py")

_ALL_EMISSION_FILES = [
    _EXECUTOR_PATH,
    _RUN_COMPLETION_PATH,
    _CORRECTION_RUNNER_PATH,
    _PULSE_BOUNDARY_RUNNER_PATH,
    _TASK_DISPATCHER_PATH,
    _BINDING_HOLDS_PATH,
    _RUN_PROVISIONING_PATH,
    _WORKLOAD_GATE_PATH,
    _CYCLES_ROUTE,
    _CANCELLATION,
    _CAMPAIGN_PROJECTION,
    _RUNS_ROUTE,
    _GATE_DECISIONS,
    _ARTIFACTS_ROUTE,
    _CAMPAIGN_LAUNCH,
    _SCAFFOLD_INTEGRITY,
]


@pytest.fixture(scope="module")
def all_emitted_types() -> set[str]:
    """Collect all EventType.X references across emission source files."""
    refs: set[str] = set()
    for path in _ALL_EMISSION_FILES:
        refs |= _find_event_type_refs_in_file(path)
    return refs


class TestEmissionCoverage:
    """Every EventType constant must appear in at least one emission source file."""

    @pytest.mark.parametrize(
        "attr",
        [a for a in _ALL_EVENT_TYPE_ATTRS if a not in _SIP_0083_PENDING_EMISSION],
    )
    def test_event_type_has_emission_point(self, attr: str, all_emitted_types: set[str]) -> None:
        assert attr in all_emitted_types, (
            f"EventType.{attr} ({getattr(EventType, attr)}) has no emit() call site "
            f"in any emission source file"
        )

    def test_all_33_types_defined(self, all_emitted_types: set[str]) -> None:
        # SIP-0077 §24a (#3000) added TASK_HANDED_OFF; #950 WORKLOAD_PLAN_AUTHORED
        assert len(_ALL_EVENT_TYPE_ATTRS) == 33

    def test_wired_types_covered(self, all_emitted_types: set[str]) -> None:
        wired = set(_ALL_EVENT_TYPE_ATTRS) - _SIP_0083_PENDING_EMISSION
        missing = wired - all_emitted_types
        assert not missing, f"Missing emission points for: {sorted(missing)}"


class TestExecutorEmissionPoints:
    """Verify executor contains the expected event types."""

    @pytest.fixture(scope="class")
    def executor_refs(self) -> set[str]:
        return _find_event_type_refs_in_file(_EXECUTOR_PATH)

    @pytest.mark.parametrize(
        "attr",
        [
            "RUN_COMPLETED",
            "RUN_PAUSED",
            "RUN_RESUMED",
            "TASK_DISPATCHED",
            "TASK_SUCCEEDED",
            "TASK_FAILED",
            "CHECKPOINT_CREATED",
            "CHECKPOINT_RESTORED",
            "WORKLOAD_COMPLETED",
            "WORKLOAD_ADVANCED",
        ],
    )
    def test_executor_emits(self, attr: str, executor_refs: set[str]) -> None:
        assert attr in executor_refs

    def test_executor_has_12_types(self, executor_refs: set[str]) -> None:
        """13 = the post-slice-5 twelve plus GATE_DECIDED (#473): the
        inter-workload pre-gate validation records a system REJECTED gate
        decision and emits GATE_DECIDED, so a mechanically rejected plan is
        visible state instead of a silent orchestrator death.

        The twelve: the former 17 minus the five PULSE_* types, which moved to
        the PulseBoundaryRunner with the pulse path (SIP-0097 slice 4; slice
        3 had moved CORRECTION_INITIATED/DECIDED/COMPLETED to the
        CorrectionRunner). CHECKPOINT_CREATED and TASK_DISPATCHED/
        SUCCEEDED/FAILED stay: the sequential loop and
        _collect_artifacts_and_checkpoint still emit them for regular tasks.
        RUN_PAUSED stays: the duty-deferral path still references it directly
        in the executor. (Slice 5 moved the retry loop's TASK_SUCCEEDED/
        FAILED emits to TaskDispatcher, but the fan-out path still
        references all three TASK_* types here, so the count is unchanged.)

        SIP-0100 3.3 added ARTIFACT_OWNERSHIP_ENFORCED (the scaffold-integrity
        enforcement event), emitted by _emit_scaffold_integrity_evidence — 13 → 14.

        #1507 step 2 moved the run's start announcement to RunProvisioning — 14 → 13. RUN_RESUMED
        stays: the executor still references it outside provisioning.

        #1507 step 3 moved the inter-workload gate to WorkloadGate — 13 → 12: WORKLOAD_GATE_AWAITING
        left with it; GATE_DECIDED and WORKLOAD_ADVANCED stay (the question-free approval and the
        loop's advance still emit them here).

        #1986 moved GATE_DECIDED to the one recorder (``cycles/gate_decisions.py``) — 12 → 11.

        #1990 moved ARTIFACT_OWNERSHIP_ENFORCED to the one emitter
        (``cycles/scaffold_integrity_evidence.py``) — 11 → 10.
        """
        assert len(executor_refs) == 10


class TestWorkloadGateEmissionPoints:
    """The inter-workload gate's events come from WorkloadGate (#1507 step 3): the plan check's
    system rejection, the review request, and a framing re-roll's or revision's advance."""

    @pytest.fixture(scope="class")
    def workload_gate_refs(self) -> set[str]:
        return _find_event_type_refs_in_file(_WORKLOAD_GATE_PATH)

    @pytest.mark.parametrize("attr", ["WORKLOAD_GATE_AWAITING", "WORKLOAD_ADVANCED"])
    def test_the_gate_emits(self, attr: str, workload_gate_refs: set[str]) -> None:
        assert attr in workload_gate_refs


class TestRunProvisioningEmissionPoints:
    """A run announces its start or its resume from provisioning (#1507 step 2), once its
    checkpoint is read — the same two events, from the same point in the run."""

    @pytest.fixture(scope="class")
    def run_provisioning_refs(self) -> set[str]:
        return _find_event_type_refs_in_file(_RUN_PROVISIONING_PATH)

    @pytest.mark.parametrize("attr", ["RUN_STARTED", "RUN_RESUMED"])
    def test_provisioning_announces(self, attr: str, run_provisioning_refs: set[str]) -> None:
        assert attr in run_provisioning_refs


class TestRunCompletionEmissionPoints:
    """The run-terminal event types are decided by the RunCompletion mapping
    (SIP-0097 §6.4); the executor's collapsed handler emits what it decides."""

    @pytest.fixture(scope="class")
    def run_completion_refs(self) -> set[str]:
        return _find_event_type_refs_in_file(_RUN_COMPLETION_PATH)

    @pytest.mark.parametrize("attr", ["RUN_CANCELLED", "RUN_PAUSED", "RUN_FAILED"])
    def test_terminal_mapping_covers(self, attr: str, run_completion_refs: set[str]) -> None:
        assert attr in run_completion_refs


class TestCorrectionRunnerEmissionPoints:
    """The correction protocol's events are emitted by the CorrectionRunner
    (SIP-0097 §6.3): the CORRECTION_* lifecycle, per-step TASK_* events for
    correction/repair dispatches, and CHECKPOINT_CREATED for each successful
    step."""

    @pytest.fixture(scope="class")
    def correction_runner_refs(self) -> set[str]:
        return _find_event_type_refs_in_file(_CORRECTION_RUNNER_PATH)

    @pytest.mark.parametrize(
        "attr",
        [
            "CORRECTION_INITIATED",
            "CORRECTION_DECIDED",
            "CORRECTION_COMPLETED",
            "TASK_DISPATCHED",
            "TASK_SUCCEEDED",
            "TASK_FAILED",
            "CHECKPOINT_CREATED",
            # pf-31 Fix D: discarded invalid .py emissions are evidenced too.
            "ARTIFACT_EMISSION_REJECTED",
        ],
    )
    def test_correction_runner_emits(self, attr: str, correction_runner_refs: set[str]) -> None:
        assert attr in correction_runner_refs


class TestPulseBoundaryRunnerEmissionPoints:
    """The pulse path's events are emitted by the PulseBoundaryRunner
    (SIP-0097 §6.2): the PULSE_* lifecycle plus per-repair-task TASK_*
    events for the SIP-0086 repair chain."""

    @pytest.fixture(scope="class")
    def pulse_runner_refs(self) -> set[str]:
        return _find_event_type_refs_in_file(_PULSE_BOUNDARY_RUNNER_PATH)

    @pytest.mark.parametrize(
        "attr",
        [
            "PULSE_BOUNDARY_REACHED",
            "PULSE_SUITE_EVALUATED",
            "PULSE_BOUNDARY_DECIDED",
            "PULSE_REPAIR_STARTED",
            "PULSE_REPAIR_EXHAUSTED",
            "TASK_DISPATCHED",
            "TASK_SUCCEEDED",
            "TASK_FAILED",
        ],
    )
    def test_pulse_boundary_runner_emits(self, attr: str, pulse_runner_refs: set[str]) -> None:
        assert attr in pulse_runner_refs


class TestTaskDispatcherEmissionPoints:
    """The retry loop's per-attempt terminal task events are emitted by the
    TaskDispatcher (SIP-0097 §6.1 — dispatch_with_retry moved with the
    transport in slice 5)."""

    @pytest.fixture(scope="class")
    def task_dispatcher_refs(self) -> set[str]:
        return _find_event_type_refs_in_file(_TASK_DISPATCHER_PATH)

    @pytest.mark.parametrize("attr", ["TASK_SUCCEEDED", "TASK_FAILED", "TASK_HANDED_OFF"])
    def test_task_dispatcher_emits(self, attr: str, task_dispatcher_refs: set[str]) -> None:
        assert attr in task_dispatcher_refs


class TestRouteEmissionPoints:
    """Verify route files contain the expected event types."""

    def test_cycles_route_emits_cycle_created(self) -> None:
        refs = _find_event_type_refs_in_file(_CYCLES_ROUTE)
        assert "CYCLE_CREATED" in refs

    def test_the_campaign_projection_emits_campaign_transitioned(self) -> None:
        refs = _find_event_type_refs_in_file(_CAMPAIGN_PROJECTION)
        assert "CAMPAIGN_TRANSITIONED" in refs

    def test_the_cancel_path_emits_cycle_cancelled(self) -> None:
        refs = _find_event_type_refs_in_file(_CANCELLATION)
        assert "CYCLE_CANCELLED" in refs

    def test_runs_route_emits_run_created(self) -> None:
        refs = _find_event_type_refs_in_file(_RUNS_ROUTE)
        assert "RUN_CREATED" in refs

    def test_the_one_recorder_emits_gate_decided(self) -> None:
        refs = _find_event_type_refs_in_file(_GATE_DECISIONS)
        assert refs == {"GATE_DECIDED"}

    def test_the_scaffold_integrity_emitter_emits_ownership_enforced(self) -> None:
        """SIP-0100 3.3/3.4b: the storage path and the repair path both surface an enforcement
        through it (#1990), so it is the one emission point for the event."""
        refs = _find_event_type_refs_in_file(_SCAFFOLD_INTEGRITY)
        assert refs == {"ARTIFACT_OWNERSHIP_ENFORCED"}

    def test_artifacts_route_emits_artifact_stored(self) -> None:
        refs = _find_event_type_refs_in_file(_ARTIFACTS_ROUTE)
        assert "ARTIFACT_STORED" in refs

    def test_artifacts_route_emits_artifact_promoted(self) -> None:
        refs = _find_event_type_refs_in_file(_ARTIFACTS_ROUTE)
        assert "ARTIFACT_PROMOTED" in refs


class TestEmitCallSitePayloadFields:
    """Verify that emit calls include required payload fields from the taxonomy."""

    def _extract_emit_calls(self, filepath: Path) -> list[ast.Call]:
        """Extract all .emit() call AST nodes from a file."""
        source = filepath.read_text()
        tree = ast.parse(source)
        calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if (
                    isinstance(func, ast.Attribute)
                    and func.attr == "emit"
                    and any(kw.arg == "entity_type" for kw in node.keywords)
                ):
                    calls.append(node)
        return calls

    def _get_keyword_value(self, call: ast.Call, name: str) -> str | None:
        for kw in call.keywords:
            if kw.arg == name:
                if isinstance(kw.value, ast.Constant):
                    return kw.value.value
                if isinstance(kw.value, ast.Attribute):
                    return kw.value.attr
        return None

    def test_all_emit_calls_have_entity_type(self) -> None:
        for path in _ALL_EMISSION_FILES:
            calls = self._extract_emit_calls(path)
            for call in calls:
                entity_type = self._get_keyword_value(call, "entity_type")
                assert entity_type is not None, f"emit() in {path} missing entity_type keyword"

    def test_all_emit_calls_have_entity_id(self) -> None:
        for path in _ALL_EMISSION_FILES:
            calls = self._extract_emit_calls(path)
            for call in calls:
                has_entity_id = any(kw.arg == "entity_id" for kw in call.keywords)
                assert has_entity_id, f"emit() in {path} missing entity_id keyword"

    def test_all_emit_calls_have_context(self) -> None:
        for path in _ALL_EMISSION_FILES:
            calls = self._extract_emit_calls(path)
            for call in calls:
                has_context = any(kw.arg == "context" for kw in call.keywords)
                assert has_context, f"emit() in {path} missing context keyword"

    def test_most_emit_calls_have_payload(self) -> None:
        """Most emit calls include payload; some (run.started, run.completed,
        run.cancelled) omit it because the port defaults to None."""
        total_calls = 0
        with_payload = 0
        for path in _ALL_EMISSION_FILES:
            calls = self._extract_emit_calls(path)
            for call in calls:
                total_calls += 1
                if any(kw.arg == "payload" for kw in call.keywords):
                    with_payload += 1
        # At least 35 of 41 calls have payload (a few lifecycle events omit it)
        assert with_payload >= 35

    def test_total_emit_call_count(self) -> None:
        """Sanity check: 16 executor + 2 run-provisioning + 4 workload-gate + 9 correction-runner +
        8 pulse-boundary-runner + 2 task-dispatcher + 7 route = 48 total
        emit calls (#811 added the operator-revision WORKLOAD_ADVANCED emit,
        47 -> 48; #807 added M4's question-gate GATE_DECIDED emit for a
        design that declares no open question, 46 → 47;
        #473 added the pre-gate rejection's GATE_DECIDED emit;
        #522 added the framing re-roll's WORKLOAD_ADVANCED emit; SIP-0100 3.3
        added the scaffold-integrity ARTIFACT_OWNERSHIP_ENFORCED emit;
        SIP-0100 3.4b added the correction runner's repair-path
        ARTIFACT_OWNERSHIP_ENFORCED emit, 44 → 45; pf-31 Fix D added its
        ARTIFACT_EMISSION_REJECTED emit, 45 → 46).

        SIP-0097 slice 2c collapsed execute_run's five per-exception-class
        terminal emits into one emit driven by the RunCompletion terminal
        mapping (48 → 44). Slice 3 moved the correction protocol's emit
        sites to the CorrectionRunner and collapsed its duplicated per-step
        emits into _dispatch_protocol_step (44 → 41). Slice 4 moved the
        pulse path's 8 emit sites to the PulseBoundaryRunner; slice 5 moved
        the retry loop's 2 per-attempt TASK_* emits to the TaskDispatcher —
        same events at runtime, same total. #1507 step 2 moved the run's two start/resume emits
        to RunProvisioning — same total; step 3 moved the gate's four to WorkloadGate — same total.
        SIP-0109 #1799 moved the cycle cancel route's CYCLE_CANCELLED emit into the shared cancel
        path (cancellation.py) — same total; and added the campaign routes' one projection emit,
        CAMPAIGN_TRANSITIONED, 48 → 49 (moved, same total, to the shared campaign projection that
        every control-log writer uses, SIP-0109 step 6). SIP-0109 #1801 added the workload gate's proposal-revision
        WORKLOAD_ADVANCED emit (the supervisor's returned proposal, revised in a new run), 49 → 50;
        and the campaign launch's CYCLE_CREATED for a launched cycle's first run, 50 → 51.
        #1986 replaced the three hand-assembled GATE_DECIDED emits (the runs route, the
        executor's question-free approval, the workload gate's plan rejection) with the one
        recorder's, 51 → 49. #1990 replaced the executor's and the correction runner's two
        ARTIFACT_OWNERSHIP_ENFORCED emits with the one emitter's, 49 → 48. #2178 added the
        binding hold's RUN_PAUSED and RUN_RESUMED (SIP-0110 §5ag), 48 → 50, and the emergency
        withdrawal's restart WORKLOAD_ADVANCED (T13), 50 → 51. #3000 (SIP-0077 §24a) added the
        task dispatcher's four for a hand-off: TASK_HANDED_OFF for the attempt, the ending on the
        verdict as TASK_SUCCEEDED or TASK_FAILED, and TASK_FAILED when the verdict can't be read,
        51 → 55. #950 added the plan gate's WORKLOAD_PLAN_AUTHORED, 55 → 56."""
        total = 0
        for path in _ALL_EMISSION_FILES:
            total += len(self._extract_emit_calls(path))
        assert total == 56
