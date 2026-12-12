"""The correction route for a remote operation (SIP-0117 R4.4, R5.1; phase 2a, part 2).

A failed assertion is repaired in the application, and the repair is accepted only when the
operation, re-run on the repaired tree, executes every assertion and passes it. Each test
enters at a seam the live run calls: the repair's target, the runner's re-run and delivery
here, and the executor's outcome classification and patch acceptance in
``test_outcome_routing.py``, beside the fixtures they share."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from adapters.noop.ports import NoOpFailurePatternRecall
from squadops.cycles.failure_evidence import FailureLocus
from squadops.cycles.implementation_plan import ImplementationPlan
from squadops.cycles.models import (
    AgentProfileEntry,
    ArtifactRef,
    Cycle,
    SquadProfile,
    TaskFlowPolicy,
)
from squadops.cycles.task_outcome import TaskOutcome
from squadops.cycles.task_plan import REPAIR_TASK_STEPS, repair_steps_for
from squadops.execution.correction_repair import _locus_and_repair_target
from squadops.execution.execution_errors import _ExecutionError
from squadops.execution.source_delivery import squad_changes
from squadops.sandbox.models import RevisionOrigin, WorkspaceRevision
from squadops.tasks.models import TaskEnvelope, TaskResult

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 11, 10, tzinfo=UTC)
OPERATION = {
    "contract": "game.scenario_verification",
    "mode": "play",
    "role": "qa",
    "skillset": "fixture-qa",
    "skillset_digest": "digest-1",
    "agent_id": "eve",
}
SCENARIO = {"scenario_id": "open-the-map", "digest": "sha256:s", "assertions": ["opens", "closes"]}
TREE = {"src/map.py": "def open_map():\n    return False\n", "src/menu.py": "MENU = 1\n"}
SURFACE = ["src/map.py", "src/menu.py"]


def _row(assertion: str, status: str, reason: str = "") -> dict:
    check = f"scenario:open-the-map:{assertion}"
    row = {"check": check, "criterion_id": check, "status": status, "reason": reason}
    if status == "skipped":
        row["evidence_gap"] = True
    return row


def _records(name: str = "operation_assertions.json", content: str = "{}") -> dict:
    return {"name": name, "content": content, "type": "remote_operation_assertions"}


def _envelope(**inputs) -> TaskEnvelope:
    return TaskEnvelope(
        task_id="task-run_001-m002-qa.run_remote_operation",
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
            "operation": OPERATION,
            "operation_scenario": SCENARIO,
            "implementation_artifacts": SURFACE,
            "acceptance_workspace_files": TREE,
            "workspace_revision_id": "rev_before",
            "acceptance_criteria": [],
            **inputs,
        },
        metadata={"role": "qa"},
    )


def _failed_result(*rows: dict, error: str = "scenario:open-the-map:opens: observed") -> TaskResult:
    return TaskResult(
        task_id="task-run_001-m002-qa.run_remote_operation",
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


# --- the repair: where it is aimed -----------------------------------------------------------


def test_an_operations_failure_routes_to_the_dev_repair_for_every_locus():
    for locus in (FailureLocus.SUBJECT, FailureLocus.OWN_ARTIFACT, FailureLocus.UNKNOWN):
        assert repair_steps_for("qa.run_remote_operation", locus) == REPAIR_TASK_STEPS


@pytest.mark.parametrize(
    ("analysis", "target"),
    [
        (None, SURFACE),
        ({"implicated_files": ["src/map.py"]}, ["src/map.py"]),
        ({"implicated_files": ["src/elsewhere.py", "operation_assertions.json"]}, SURFACE),
    ],
    ids=["no analysis", "the analyzer names a file of the plan", "the analyzer names none of it"],
)
def test_the_repair_is_aimed_at_the_implementation_never_at_the_operations_evidence(
    analysis, target
):
    """Bug caught: the loop's default aiming the repair at the failed task's own artifacts,
    which for an operation are its assertion records."""
    locus, expected, _focus, _description = _locus_and_repair_target(
        "qa.run_remote_operation", {"validation_result": {}}, _envelope().inputs, analysis
    )

    assert (locus, expected) == (FailureLocus.SUBJECT, target)


def test_an_operation_with_no_implementation_surface_is_refused_rather_than_aimed_at_nothing():
    with pytest.raises(_ExecutionError, match="no implementation surface"):
        _locus_and_repair_target(
            "qa.run_remote_operation", {}, _envelope(implementation_artifacts=[]).inputs
        )


def test_a_plan_that_runs_an_operation_itself_is_refused():
    """SIP-0117 R5.14. Bug caught: a planner-written operation passing the gate and reaching
    dispatch with no frozen scenario to play, failing there instead of at a free re-roll."""
    plan = ImplementationPlan.from_yaml(
        yaml.safe_dump(
            {
                "version": 1,
                "project_id": "p",
                "cycle_id": "c",
                "prd_hash": "h",
                "tasks": [
                    {
                        "task_index": 0,
                        "task_type": "qa.run_remote_operation",
                        "role": "qa",
                        "focus": "open the map",
                        "description": "play",
                        "contract": "game.scenario_verification",
                        "mode": "play",
                    }
                ],
                "summary": {"total_dev_tasks": 0, "total_qa_tasks": 1, "total_tasks": 1},
            }
        )
    )

    assert plan.validate_operation_tasks() == [
        "Task 0: `qa.run_remote_operation` runs an operation, which is the framework's step in "
        "this milestone: plan expansion appends one for each scenario criterion, with its frozen "
        "scenario (SIP-0117 R5.9). Plan none"
    ]


# --- the re-run: the operation, on the repaired tree ------------------------------------------


def _runner(answer):
    from squadops.execution.correction_runner import CorrectionRunner

    class _Dispatcher:
        def __init__(self):
            self.dispatched = []

        async def dispatch_task(self, envelope, run_id, **_kwargs):
            self.dispatched.append(envelope)
            return answer(envelope)

        async def create_task_run_if_enabled(self, _flow_run_id, _envelope):
            return None

    dispatcher = _Dispatcher()
    runner = CorrectionRunner(
        cycle_registry=AsyncMock(),
        artifact_vault=AsyncMock(),
        event_bus=MagicMock(),
        task_dispatcher=dispatcher,
        store_artifact=AsyncMock(),
        failure_recall=NoOpFailurePatternRecall(),
    )
    return runner, dispatcher


_PROFILE = SquadProfile(
    profile_id="full",
    name="F",
    description="",
    version=1,
    agents=(AgentProfileEntry("eve", "qa", "m", True, {}, ("qa",)),),
    created_at=NOW,
)
_CYCLE = Cycle(
    cycle_id="cyc_001",
    project_id="hello_squad",
    created_at=NOW,
    created_by="s",
    prd_ref="prd",
    squad_profile_id="full",
    squad_profile_snapshot_ref="sha",
    task_flow_policy=TaskFlowPolicy(mode="sequential"),
    build_strategy="fresh",
)
_STATE = {
    "prior_outputs": {},
    "all_artifact_refs": [],
    "stored_artifacts": [],
    "completed_task_ids": [],
    "plan_delta_refs": [],
}


async def test_the_rerun_is_the_same_operation_on_the_candidate_with_the_repair_laid_over_it():
    """Bug caught: the re-run verifying the tree the operation already failed on, or a tree
    holding the failed run's own evidence files as if they were the product's, or an artifact
    stored and never a file of a tree (a client spec, SIP-0118 R5.19)."""
    runner, dispatcher = _runner(lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED"))
    patched = [
        *REPAIR,
        _records(),
        {"name": "console.log", "content": "x", "type": "remote_operation_evidence"},
        {"name": "tests/Kettle.client.spec.luau", "content": "x", "type": "client_spec"},
    ]

    result = await runner.reexecute_operation(
        "run_001", _CYCLE, _envelope(), patched, 1, profile=_PROFILE, **_STATE
    )

    assert result is not None and result.status == "SUCCEEDED"
    (rerun,) = dispatcher.dispatched
    repaired_tree = {**TREE, "src/map.py": "def open_map():\n    return True\n"}
    assert rerun.inputs["acceptance_workspace_files"] == repaired_tree
    assert (
        rerun.inputs["workspace_revision_id"]
        == WorkspaceRevision.cut(
            cycle_id="cyc_001", origin=RevisionOrigin.ACCEPTANCE_ASSEMBLY, files=repaired_tree
        ).revision_id
    )
    assert rerun.inputs["workspace_revision_id"] != "rev_before"
    assert (rerun.inputs["operation"], rerun.inputs["operation_scenario"]) == (OPERATION, SCENARIO)
    assert rerun.inputs["implementation_artifacts"] == SURFACE
    assert (rerun.task_type, rerun.agent_id) == ("qa.run_remote_operation", "eve")
    assert rerun.task_id == "retest-run_001-01-s00-qa.run_remote_operation"
    assert rerun.causation_id == _envelope().task_id
    assert rerun.metadata == {"role": "qa", "retest": True}


@pytest.mark.parametrize(
    ("laid_in", "carried"),
    [({"operation_place": "e" * 64}, {"operation_place": "e" * 64}), ({}, {})],
    ids=["a cycle that pins a place", "a cycle that pins none"],
)
async def test_the_rerun_pins_the_place_the_failed_dispatch_pinned(laid_in, carried):
    """#3511. Bugs caught: the re-run built without the place the first dispatch was laid, so a
    worker that holds a place refuses it and no repair of a play is ever shown to work; or a
    place invented where the cycle pins none, so the worker's refusal never names the gap."""
    runner, dispatcher = _runner(lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED"))

    await runner.reexecute_operation(
        "run_001", _CYCLE, _envelope(**laid_in), REPAIR, 1, profile=_PROFILE, **_STATE
    )

    (rerun,) = dispatcher.dispatched
    assert {k: v for k, v in rerun.inputs.items() if k == "operation_place"} == carried


@pytest.mark.parametrize(
    ("envelope", "patched"),
    [
        (_envelope(acceptance_workspace_files=None), REPAIR),
        (_envelope(), [_records()]),
        (_envelope(operation={k: v for k, v in OPERATION.items() if k != "role"}), REPAIR),
    ],
    ids=["no candidate tree", "a repair that changed no file", "no role recorded"],
)
async def test_nothing_is_rerun_when_there_is_nothing_to_run_it_on(envelope, patched):
    runner, dispatcher = _runner(lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED"))

    result = await runner.reexecute_operation(
        "run_001", _CYCLE, envelope, patched, 1, profile=_PROFILE, **_STATE
    )

    assert result is None
    assert dispatcher.dispatched == []


# --- delivery: the repaired source is part of what the squad changed --------------------------


def _ref(artifact_id: str, filename: str, artifact_type: str, producer: str) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=artifact_id,
        project_id="prj",
        cycle_id="cyc_1",
        run_id="run_1",
        artifact_type=artifact_type,
        filename=filename,
        content_hash="h",
        size_bytes=1,
        media_type="text/plain",
        created_at=NOW,
        metadata={"producing_task_type": producer},
    )


def test_source_accepted_from_an_operations_failure_is_delivered_and_its_evidence_is_not():
    """An accepted patch is re-stored as the failed task's own. Bug caught: delivery leaving
    out every producer that authors neither source nor a suite, so the repair that made the
    scenario pass never reaches the product's change."""
    checkout = {"src/map.py": b"def open_map():\n    return False\n"}
    repaired = _ref("art_1", "src/map.py", "source", "qa.run_remote_operation")
    records = _ref(
        "art_2",
        "operation_assertions.json",
        "remote_operation_assertions",
        "qa.run_remote_operation",
    )
    console = _ref("art_3", "console.log", "remote_operation_evidence", "qa.run_remote_operation")
    contents = {
        "art_1": b"def open_map():\n    return True\n",
        "art_2": b"{}",
        "art_3": b"log",
    }

    changes, left_out = squad_changes(
        [(r.artifact_id, r) for r in (repaired, records, console)], contents, checkout
    )

    assert changes == {"src/map.py": b"def open_map():\n    return True\n"}
    assert list(left_out) == []


# --- the analysis: what it is shown (#3521) ---------------------------------------------------

_DIAGNOSING = SquadProfile(
    profile_id="full",
    name="F",
    description="",
    version=1,
    agents=(
        AgentProfileEntry("eve", "qa", "m", True, {}, ("qa",)),
        AgentProfileEntry("data", "data", "m", True, {}, ("data",)),
        AgentProfileEntry("max", "lead", "m", True, {}, ("lead",)),
    ),
    created_at=NOW,
)


async def _step(task_type: str, role: str, envelope: TaskEnvelope) -> TaskEnvelope:
    """One declared correction step, dispatched as the runner's round dispatches it."""
    runner, dispatcher = _runner(lambda env: TaskResult(task_id=env.task_id, status="SUCCEEDED"))
    await runner._dispatch_declared_step(
        "run_001",
        _CYCLE,
        envelope,
        1,
        step_idx=0,
        task_type=task_type,
        role=role,
        round_seq=0,
        corr_correlation_id="corr",
        failure_evidence={"error": "scenario:open-the-map:opens: observed"},
        analysis_outputs={},
        profile=_DIAGNOSING,
        flow_run_id=None,
        budget_guard=None,
        bound_record=None,
        **_STATE,
    )
    (dispatched,) = dispatcher.dispatched
    return dispatched


async def test_the_analysis_of_a_failed_operation_is_shown_the_candidates_implementation():
    """Entered at the step dispatch the live round calls. Bugs caught: the analysis of a failed
    play shown nothing of the code the repair will be aimed at, so it can name no file (three
    rounds of the 2.10 certification, nine failures, no file named); the files read from the
    tree before the repair rather than the candidate's; or the source handed to the decision
    too, which reads the analysis and would carry the whole implementation for nothing."""
    analysis = await _step("data.analyze_failure", "data", _envelope())
    decision = await _step("governance.correction_decision", "lead", _envelope())

    # Neither file is named by the evidence, so the smaller comes first.
    assert analysis.inputs["candidate_sources"] == [
        {"path": "src/menu.py", "content": TREE["src/menu.py"]},
        {"path": "src/map.py", "content": TREE["src/map.py"]},
    ]
    assert "candidate_sources" not in decision.inputs


async def test_the_analysis_of_a_task_that_authors_its_files_is_shown_no_candidate_source():
    """Bug caught: a web build's qa failure, whose own emission is already in its evidence,
    handed the whole implementation as well."""
    envelope = dataclasses.replace(_envelope(), task_type="qa.test")

    analysis = await _step("data.analyze_failure", "data", envelope)

    assert "candidate_sources" not in analysis.inputs


@pytest.mark.parametrize(
    ("evidence", "expected"),
    [
        (
            "",
            [
                {"path": "src/map.py", "content": "x" * 30_000},
                {"path": "src/menu.py", "content": "y" * 18_000, "chars": 30_000},
                {"path": "src/rules.py", "chars": 40_000, "shown": False},
            ],
        ),
        (
            "attempt to index nil in src/rules.py line 3",
            [
                {"path": "src/rules.py", "content": "z" * 40_000},
                {"path": "src/map.py", "content": "x" * 8_000, "chars": 30_000},
                {"path": "src/menu.py", "chars": 30_000, "shown": False},
            ],
        ),
        (
            "src/rules.py and src/menu.py both raised",
            [
                {"path": "src/menu.py", "content": "y" * 30_000},
                {"path": "src/rules.py", "content": "z" * 18_000, "chars": 40_000},
                {"path": "src/map.py", "chars": 30_000, "shown": False},
            ],
        ),
        (
            "Script 'Server.menu', Line 9",
            [
                {"path": "src/menu.py", "content": "y" * 30_000},
                {"path": "src/map.py", "content": "x" * 18_000, "chars": 30_000},
                {"path": "src/rules.py", "chars": 40_000, "shown": False},
            ],
        ),
    ],
    ids=[
        "none named: smallest first",
        "named by its path",
        "two named: the smaller first",
        "named by its stem",
    ],
)
def test_the_files_the_evidence_names_are_shown_first_and_a_file_that_doesnt_fit_is_cut_or_named(
    evidence, expected
):
    """#3521's replay, round B: four files filled in path order showed two, and the analysis named
    one it hadn't been shown. Bugs caught: a file the evidence names left unshown behind larger
    unnamed ones; a file that half fits dropped whole instead of shown cut under its size; or a
    stem matched inside another word."""
    from squadops.cycles.failure_evidence import operation_candidate_sources

    tree = {"src/map.py": "x" * 30_000, "src/menu.py": "y" * 30_000, "src/rules.py": "z" * 40_000}
    inputs = {
        "implementation_artifacts": ["src/map.py", "src/menu.py", "src/rules.py"],
        "acceptance_workspace_files": tree,
    }

    assert operation_candidate_sources("qa.run_remote_operation", inputs, evidence) == expected


def test_a_file_the_tree_lacks_is_named_as_missing():
    """Bug caught: a file the plan names and the tree lacks dropped silently, when its absence
    may be the failure."""
    from squadops.cycles.failure_evidence import operation_candidate_sources

    inputs = {
        "implementation_artifacts": SURFACE,
        "acceptance_workspace_files": {"src/map.py": "m"},
    }

    assert operation_candidate_sources("qa.run_remote_operation", inputs) == [
        {"path": "src/map.py", "content": "m"},
        {"path": "src/menu.py", "in_tree": False},
    ]


def test_an_operations_console_is_shown_collapsed_its_json_by_its_head_and_an_image_not_at_all():
    """Entered at ``build_failure_evidence``. Bugs caught: a console whose window is filled by one
    line repeated with different ids, so the line the candidate wrote that names the cause is
    never read (#3521's replay: 1,500 of the last 1,500 characters were asset fetch refusals);
    or a screenshot's base64 shown as text."""
    from squadops.cycles.failure_evidence import SNIPPET_CHARS, build_failure_evidence

    console = "".join(f"Asset {n} failed to load\n" for n in range(1, 401))
    console += "Map: prompt never created\n"
    play_log = json.dumps({"steps": ["opened"], "padding": "z" * 3000})
    result = TaskResult(
        task_id="t",
        status="FAILED",
        outputs={
            "artifacts": [
                {
                    "name": "console.txt",
                    "content": console,
                    "media_type": "text/plain",
                    "type": "remote_operation_evidence",
                },
                {
                    "name": "play_log.json",
                    "content": play_log,
                    "media_type": "application/json",
                    "type": "remote_operation_evidence",
                },
                {
                    "name": "screenshot-1.jpg",
                    "content": "/9j/" + "A" * 4000,
                    "media_type": "image/jpeg",
                    "type": "remote_operation_evidence",
                },
            ]
        },
    )

    shown = build_failure_evidence(_envelope(), result, prior_plan_deltas_count=0)

    console_row, log_row, screenshot_row = shown["rejected_artifacts"]
    # #3557: a screenshot's base64 was 1500 characters of every analysis's prompt per screenshot.
    assert screenshot_row["content_snippet"] == "[image/jpeg, 4004 characters: not shown]"
    assert screenshot_row["size"] == 4004
    assert console_row["content_snippet"] == (
        "Asset 1 failed to load  [and 399 more like it]\nMap: prompt never created\n"
    )
    assert console_row["size"] == len(console)
    assert log_row["content_snippet"] == play_log[:SNIPPET_CHARS]


def test_a_console_still_too_long_after_collapsing_is_shown_by_its_head_and_its_tail():
    """Bug caught: a console of distinct lines shown by one end only, so either the operation's
    first lines or its last ones are never read."""
    from squadops.cycles.failure_evidence import SNIPPET_CHARS, evidence_snippet

    console = "".join(
        f"line {chr(65 + n % 26)}{chr(65 + n // 26 % 26)} written\n" for n in range(600)
    )
    art = {"type": "remote_operation_evidence", "media_type": "text/plain"}

    shown = evidence_snippet(art, console)

    assert shown.startswith(console[:SNIPPET_CHARS])
    assert shown.endswith(console[-SNIPPET_CHARS:])
    assert f"[… {len(console) - 2 * SNIPPET_CHARS} characters not shown …]" in shown


def test_two_frames_of_one_script_are_kept_and_a_line_repeated_three_times_is_collapsed():
    """Bug caught: the collapse merging a stack's frames that differ only in their line, so the
    analysis loses where the candidate's code called from."""
    from squadops.cycles.failure_evidence import collapse_repeated_lines

    text = "Script 'Main', Line 3\nScript 'Main', Line 9\nwait 1\nwait 2\nwait 3\n"

    assert collapse_repeated_lines(text) == (
        "Script 'Main', Line 3\nScript 'Main', Line 9\nwait 1  [and 2 more like it]\n"
    )


# --- a refused repair's own play (#3557) -------------------------------------------------------

_REFUSED_RERUN = TaskResult(
    task_id="retest-run_001-01-s00-qa.run_remote_operation",
    status="FAILED",
    outputs={
        "validation_result": {
            "checks": [
                _row("opens", "failed", "observed 'nil', expected 'True'"),
                _row("closes", "passed"),
            ]
        },
        "artifacts": [
            _records(content='{"status": "completed", "run": "the repaired tree"}'),
            {
                "name": "console.txt",
                "content": "map: opened before it was built\n",
                "media_type": "text/plain",
                "type": "remote_operation_evidence",
            },
        ],
        "outcome_class": TaskOutcome.SEMANTIC_FAILURE,
    },
    error="scenario:open-the-map:opens: observed 'nil'",
)


def _analysing_runner():
    """A runner whose dispatcher answers the re-run with ``_REFUSED_RERUN`` and every protocol
    step with a success, recording what each step was handed."""

    def answer(env):
        if env.task_type == "qa.run_remote_operation":
            return _REFUSED_RERUN
        outputs = (
            {"classification": "work_product", "analysis_summary": "s"}
            if env.task_type == "data.analyze_failure"
            else {"correction_path": "abort", "decision_rationale": "r"}
        )
        return TaskResult(task_id=env.task_id, status="SUCCEEDED", outputs=outputs)

    return _runner(answer)


@pytest.mark.parametrize(
    ("carry", "shown"),
    [
        (
            ["correction attempt 1: the operation's repair was refused on its re-run: still fails"],
            True,
        ),
        (["correction attempt 1: the setup-failure repair established the setup …"], False),
    ],
    ids=["a refused repair", "a repair kept as progress"],
)
async def test_the_round_after_a_refused_repair_is_shown_that_repairs_own_play(carry, shown):
    """#3557, entered at the two calls the live loop makes: the re-run on the repaired tree, then
    the next round's protocol, handed the play in hand (the one before the repair) as the route
    loop hands it. Bugs caught: the next analysis read the earlier play's evidence again and
    never the repaired candidate's (both failed runs of the 2.10 certification's second
    rehearsal); the re-run's records and console dropped from the vault; or a kept re-run, which
    is the round's own result already, shown twice."""
    runner, dispatcher = _analysing_runner()

    await runner.reexecute_operation(
        "run_001", _CYCLE, _envelope(), REPAIR, 1, profile=_DIAGNOSING, **_STATE
    )
    stored = [call.args[0]["type"] for call in runner._store_artifact.call_args_list]
    await runner.run_correction_protocol(
        run_id="run_001",
        cycle=dataclasses.replace(
            _CYCLE, applied_defaults={"correction_steps": ["analyze", "decide", "repair"]}
        ),
        envelope=_envelope(),
        result=FAILED,
        correction_attempts=2,
        correction_budget=3,
        profile=_DIAGNOSING,
        signature_state={},
        repair_rejections=carry,
        **_STATE,
    )

    assert stored == ["remote_operation_assertions", "remote_operation_evidence"]
    analysis = next(e for e in dispatcher.dispatched if e.task_type == "data.analyze_failure")
    evidence = analysis.inputs["failure_evidence"]
    # The round's own play is the one before the repair: the tree the repair never reached.
    assert '"first"' in evidence["rejected_artifacts"][0]["content_snippet"]
    if not shown:
        assert "refused_repair_play" not in evidence
        return
    refused = evidence["refused_repair_play"]
    assert (refused["correction_attempt"], refused["repaired_files"]) == (1, ["src/map.py"])
    assert refused["error"] == "scenario:open-the-map:opens: observed 'nil'"
    assert [r["name"] for r in refused["rejected_artifacts"]] == [
        "operation_assertions.json",
        "console.txt",
    ]
    assert "map: opened before it was built" in refused["rejected_artifacts"][1]["content_snippet"]
