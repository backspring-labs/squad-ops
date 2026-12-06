"""An artifact stored for the run and never a file of a tree reaches none (SIP-0118 R5.19; #1884).

Two artifact types are kept as written and laid nowhere: the qa author's proposal outlet, and a
client spec, which is written for the framework's own runner. A client spec in a tree would be
delivered into the product, or loaded by the product's own runner as one of its specs.

The exclusion was three lists that disagreed. It is one set now
(``cycles.models.NEVER_IN_A_TREE_ARTIFACT_TYPES``), and this file holds every path to it:

- each path that lays a task's artifacts into a tree is run with one of each type, placed under a
  directory the product holds, and the tree it builds is read;
- the evidence built from a failed task, which is no tree and is shown to a model, is read the
  same way;
- a census of the callers of the functions that write a tree. A caller this file doesn't name
  fails it, so a path added later says how it keeps these artifacts out before it merges.

The correction runner's two trees are read where its own tests enter them, with a client spec
among the patched artifacts: the retest's suite
(``test_correction_runner.py::test_retest_inputs_carry_suite_and_original_workspace``) and the
tree a remote operation re-runs on (``test_operation_correction.py``, the re-run's first test).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from squadops.cycles.models import NEVER_IN_A_TREE_ARTIFACT_TYPES, ArtifactRef, ArtifactType

_REPO = Path(__file__).resolve().parents[3]

#: One artifact of each stored-only type, at a path a product's tree holds a directory for:
#: the place where a reading by location would take it for the product's.
_STORED_ONLY = [
    pytest.param(
        ArtifactType.CLIENT_SPEC, "tests/Kettle.client.spec.luau", id="a client spec under tests/"
    ),
    pytest.param(
        ArtifactType.QA_PROPOSED_BEHAVIOURS,
        "tests/proposed_behaviours.yaml",
        id="the proposal outlet's block under tests/",
    ),
]
_SPEC = "tests/Kettle.spec.luau"
_BODY = 'test("boils", function() end)\n'


def _emitted(artifact_type: str, name: str) -> list[dict]:
    """A qa.test result's artifacts: one of the suite's own specs, and the stored-only one."""
    return [
        {"name": _SPEC, "content": _BODY, "type": "test"},
        {"name": name, "content": _BODY, "type": artifact_type},
    ]


def test_the_set_is_the_two_types_this_file_runs():
    """Bug caught: a third stored-only type added to the set and run through no path here."""
    assert sorted(NEVER_IN_A_TREE_ARTIFACT_TYPES) == sorted(p.values[0] for p in _STORED_ONLY)


@pytest.mark.parametrize(("artifact_type", "name"), _STORED_ONLY)
def test_the_delivered_candidate_leaves_it_out_wherever_its_path_puts_it(artifact_type, name):
    """Bug caught: a client spec delivered into the product. Before the set, a file of a type
    outside the workspace's three was still the product's when it sat in one of the product's
    directories, so ``tests/Kettle.client.spec.luau`` went into the candidate."""
    from squadops.execution.source_delivery import squad_changes

    def ref(artifact_id: str, filename: str, kind: str) -> tuple[str, ArtifactRef]:
        return artifact_id, ArtifactRef(
            artifact_id=artifact_id,
            project_id="p",
            artifact_type=kind,
            filename=filename,
            content_hash="h",
            size_bytes=1,
            media_type="text/plain",
            created_at="2026-01-01T00:00:00Z",
            metadata={"producing_task_type": "qa.test"},
        )

    stored = [ref("a1", _SPEC, "test"), ref("a2", name, artifact_type)]
    contents = {"a1": _BODY.encode(), "a2": _BODY.encode()}
    checkout = {"tests/run.luau": b"-- the product's runner\n", "src/Kettle.luau": b"return {}\n"}

    changes, left_out = squad_changes(stored, contents, checkout)

    assert changes == {_SPEC: _BODY.encode()}
    assert left_out == ()


@pytest.mark.parametrize(("artifact_type", "name"), _STORED_ONLY)
def test_the_run_s_delivered_tree_leaves_it_out(artifact_type, name):
    from squadops.cycles.delivered_tree import StoredArtifact, delivered_files

    stored = [
        StoredArtifact("a1", _SPEC, "test", "2026-01-01T00:00:00Z", "qa.test"),
        StoredArtifact("a2", name, artifact_type, "2026-01-01T00:00:01Z", "qa.test"),
    ]

    assert delivered_files(stored) == {_SPEC: "a1"}


@pytest.mark.parametrize(("artifact_type", "name"), _STORED_ONLY)
def test_a_later_tasks_workspace_never_selects_it(artifact_type, name):
    """The executor hands a later task its workspace, the increment's candidate and its prompt's
    files by a selection. A selection that names a producer takes everything that task stored,
    whatever its type. Bug caught: a contract that later names qa.test as a producer handing a
    client spec to a tree, or showing it in a prompt."""
    from squadops.capabilities.context_assembly import (
        ACCEPTANCE_WORKSPACE_FILTER,
        INCREMENT_CANDIDATE_FILTER,
        ArtifactFilter,
    )

    by_producer = ArtifactFilter(
        by_producing_task=("qa.test",), by_type=("test",), by_type_fallback=("document",)
    )

    assert by_producer.selects("qa.test", "test") is True
    for selection in (by_producer, ACCEPTANCE_WORKSPACE_FILTER, INCREMENT_CANDIDATE_FILTER):
        assert selection.selects("qa.test", artifact_type) is False
        assert selection.selects("", artifact_type) is False


@pytest.mark.parametrize(("artifact_type", "name"), _STORED_ONLY)
def test_a_failed_tasks_files_are_forwarded_without_it(artifact_type, name):
    """The files a repair is shown and the verifier overlays."""
    from squadops.capabilities.context_assembly import failed_task_artifacts

    forwarded = failed_task_artifacts({"artifacts": _emitted(artifact_type, name)})

    assert [f["name"] for f in forwarded] == [_SPEC]


@pytest.mark.parametrize(("artifact_type", "name"), _STORED_ONLY)
def test_the_verifiers_candidate_neither_counts_it_nor_writes_it(artifact_type, name, tmp_path):
    """Bug caught: the identity leaving it out while the tree on disk held it (or the reverse),
    which SIP-0107 §5.5 reads as a verdict about a tree nobody built."""
    from squadops.cycles.patch_verification import _materialize_candidate, candidate_files

    patched = _emitted(artifact_type, name)

    assert sorted(candidate_files({"src/Kettle.luau": "return {}\n"}, patched)) == [
        "src/Kettle.luau",
        _SPEC,
    ]
    assert _materialize_candidate({"src/Kettle.luau": "return {}\n"}, patched, tmp_path) == []
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()) == [
        "src/Kettle.luau",
        _SPEC,
    ]


@pytest.mark.parametrize(("artifact_type", "name"), _STORED_ONLY)
async def test_the_typed_acceptance_seam_writes_it_nowhere_and_gives_it_no_check(
    artifact_type, name
):
    """The seam every authoring handler's checks run through (dev, builder, qa, a repair): the
    task's own artifacts are written over the accepted workspace, and the framework's checks are
    bound to each emitted file by its extension. Bug caught: a client spec given
    ``luau_compiles``, then judged on trees that never hold it (#1259's shape)."""
    from squadops.capabilities.handlers.cycle.qa_test import QATestHandler

    luau_name = name if name.endswith(".luau") else "tests/Kettle.client.luau"

    async def rows(kind: str) -> list[dict]:
        checks: list[dict] = []
        await QATestHandler()._evaluate_typed_acceptance(
            {"acceptance_criteria": [], "resolved_config": {}},
            [{"name": luau_name, "content": _BODY, "type": kind}],
            checks,
            [],
            {},
        )
        return checks

    as_a_test = await rows("test")
    stored_only = await rows(artifact_type)

    assert [r.get("check") for r in as_a_test] == ["acceptance:luau_compiles"]
    assert stored_only == []


@pytest.mark.parametrize(("artifact_type", "name"), _STORED_ONLY)
def test_a_failed_tasks_evidence_shows_the_analyzer_and_its_repair_only_the_suite(
    artifact_type, name
):
    """No tree, and the same rule: the evidence built from a failed task lists each of its
    artifacts with the first 1500 characters, which the failure analyzer's prompt reads and a
    repair's prompt names. Bug caught: a client spec shown to a model as a rejected file of the
    suite, which no later seam's tree holds and no repair may write."""
    from squadops.cycles.failure_evidence import build_failure_evidence
    from squadops.tasks.models import TaskEnvelope, TaskResult

    envelope = TaskEnvelope(
        task_id="task-run_1-m001-qa.test",
        agent_id="qa",
        cycle_id="cyc_1",
        pulse_id="p",
        project_id="proj",
        task_type="qa.test",
        correlation_id="c",
        causation_id="c",
        trace_id="t",
        span_id="s",
        inputs={},
    )
    result = TaskResult(
        task_id=envelope.task_id,
        status="FAILED",
        outputs={"artifacts": _emitted(artifact_type, name)},
        error="validation failed",
    )

    evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)

    assert [(a["name"], a["type"]) for a in evidence["rejected_artifacts"]] == [(_SPEC, "test")]


# --------------------------------------------------------------------------- #
# The census
# --------------------------------------------------------------------------- #

_READS_THE_SET = "reads NEVER_IN_A_TREE_ARTIFACT_TYPES itself"
_ALLOW_LIST = "takes only the workspace's types (delivered_files' allow-list)"
_NOT_AN_EMISSION = "lays files that are no task's emission"
_TYPE_TEST = "its suite files are the artifacts typed test, and its tree is a mapping of paths"
_CALLERS_FILES = "writes the mapping it is handed; the callers above choose what is in it"

#: Every caller of a function that writes a tree, and how a stored-only artifact is kept out of
#: what it writes. ``<file> :: <function> -> <the function it calls>``.
_TREE_WRITERS = {
    # The cycle's own trees.
    "src/squadops/capabilities/handlers/cycle/base.py :: _evaluate_typed_acceptance"
    " -> _materialize_artifacts": _READS_THE_SET,
    "src/squadops/cycles/patch_verification.py :: _materialize_candidate -> materialize": (
        _READS_THE_SET
    ),
    "src/squadops/cycles/patch_verification.py :: _materialize_candidate -> candidate_files": (
        _READS_THE_SET
    ),
    "src/squadops/cycles/patch_verification.py :: candidate_revision_id -> candidate_files": (
        _READS_THE_SET
    ),
    "src/squadops/cycles/patch_verification.py :: verify_patched_artifacts"
    " -> _materialize_candidate": _READS_THE_SET,
    "src/squadops/execution/patch_acceptance.py :: _verify_patch -> verify_patched_artifacts": (
        _READS_THE_SET
    ),
    "src/squadops/capabilities/context_assembly.py :: forwarded_failed_artifacts"
    " -> failed_task_artifacts": _READS_THE_SET,
    "src/squadops/execution/source_delivery.py :: deliver_source_change -> squad_changes": (
        _READS_THE_SET
    ),
    "src/squadops/execution/source_delivery.py :: deliver_source_change"
    " -> apply_workspace_patch": "patches the candidate squad_changes chose",
    "src/squadops/execution/criterion_head_check.py :: _criterion_tests -> squad_changes": (
        _READS_THE_SET
    ),
    "src/squadops/campaigns/increment_tree.py :: _delivered -> delivered_files": _ALLOW_LIST,
    "src/squadops/campaigns/increment_tree.py :: compose_accepted_tree -> delivered_files": (
        _ALLOW_LIST
    ),
    "src/squadops/cli/commands/runs.py :: assemble_run -> delivered_files": _ALLOW_LIST,
    # The suite's runs, in the agent's image and on the product's runner.
    "src/squadops/capabilities/handlers/test_runner.py :: _materialize_files -> materialize": (
        _CALLERS_FILES
    ),
    "src/squadops/capabilities/handlers/test_runner.py :: run_generated_tests"
    " -> _materialize_files": _TYPE_TEST,
    "src/squadops/capabilities/handlers/test_runner.py :: run_node_tests"
    " -> _materialize_files": _TYPE_TEST,
    "src/squadops/capabilities/handlers/test_runner.py :: run_frontend_build"
    " -> _materialize_files": _TYPE_TEST,
    "src/squadops/capabilities/handlers/test_runner.py :: run_backend_import_check"
    " -> _materialize_files": _TYPE_TEST,
    "src/squadops/capabilities/handlers/cycle/qa_test.py :: _append_contract_probe_rows"
    " -> materialize_artifacts": (
        "the suite's run tree, and a retest's files, which the correction runner chose by the set"
    ),
    "src/squadops/execution/product_suite.py :: run_on_product_runner -> seed_workspace": (
        _TYPE_TEST
    ),
    "src/squadops/execution/product_suite.py :: run_on_product_runner"
    " -> apply_workspace_patch": _TYPE_TEST,
    "src/squadops/campaigns/runner_acceptance.py :: read -> seed_workspace": (
        "the delivered candidate, which squad_changes chose, under the frozen overlay"
    ),
    "src/squadops/campaigns/runner_acceptance.py :: run -> seed_workspace": (
        "the delivered candidate, which squad_changes chose, under the frozen overlay"
    ),
    "src/squadops/campaigns/runner_acceptance.py :: _patched -> apply_workspace_patch": (
        "the delivered candidate, which squad_changes chose, under the frozen overlay"
    ),
    # No task's emission.
    "src/squadops/cycles/patch_verification.py :: materialize_artifacts -> materialize": (
        _CALLERS_FILES
    ),
    "src/squadops/capabilities/handlers/scaffold_execution.py :: run_skeleton_execution_gate"
    " -> _materialize_files": _NOT_AN_EMISSION + ": a scaffold's skeleton",
    "src/squadops/cycles/frozen_check_validation.py :: frozen_check_violations"
    " -> materialize": _NOT_AN_EMISSION + ": an interface manifest's declared files",
    "src/squadops/projects/workspaces.py :: seed_project_tree -> seed_workspace": (
        _NOT_AN_EMISSION + ": the product's checkout"
    ),
    "src/squadops/sandbox/api.py :: _handle_seed -> seed_workspace": _CALLERS_FILES,
    "src/squadops/sandbox/api.py :: _op_patch -> apply_workspace_patch": _CALLERS_FILES,
    # Developer tools.
    "scripts/dev/capture_delivered_app.py :: delivered_dirs -> delivered_files": _ALLOW_LIST,
    "scripts/dev/launch_reference_increment.py :: baseline_tree -> delivered_files": _ALLOW_LIST,
    "scripts/dev/convergence_replay/cli.py :: build_corpus -> failed_task_artifacts": (
        _READS_THE_SET
    ),
    "scripts/dev/convergence_replay/container.py :: admit -> verify_patched_artifacts": (
        _READS_THE_SET
    ),
    "scripts/dev/contract_gate.py :: _materialize -> materialize": (
        _NOT_AN_EMISSION + ": a scaffold's skeleton"
    ),
    "scripts/dev/materialize_skeleton.py :: main -> materialize": (
        _NOT_AN_EMISSION + ": a scaffold's skeleton"
    ),
}

#: The functions that write a tree, or choose what one holds.
_WRITERS = frozenset(
    {
        "materialize",
        "materialize_artifacts",
        "_materialize_artifacts",
        "_materialize_files",
        "_materialize_candidate",
        "seed_workspace",
        "apply_workspace_patch",
        "squad_changes",
        "delivered_files",
        "candidate_files",
        "failed_task_artifacts",
        "verify_patched_artifacts",
    }
)


def _callers() -> set[str]:
    found: set[str] = set()
    for root in ("src/squadops", "adapters", "scripts/dev"):
        for path in sorted((_REPO / root).rglob("*.py")):
            functions: list[str] = []

            def visit(node: ast.AST, functions=functions, path=path) -> None:
                named = isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                if named:
                    functions.append(node.name)
                if isinstance(node, ast.Call):
                    f = node.func
                    called = (
                        f.id
                        if isinstance(f, ast.Name)
                        else f.attr
                        if isinstance(f, ast.Attribute)
                        else None
                    )
                    if called in _WRITERS:
                        inside = functions[-1] if functions else "<module>"
                        found.add(f"{path.relative_to(_REPO)} :: {inside} -> {called}")
                for child in ast.iter_child_nodes(node):
                    visit(child)
                if named:
                    functions.pop()

            visit(ast.parse(path.read_text(encoding="utf-8")))
    return found


def test_every_writer_of_a_tree_is_named_with_how_it_keeps_them_out():
    """Bug caught: a new path that lays artifacts into a tree with a list of its own, or none.
    The three lists this replaced each came from a path added without the others' exclusion."""
    callers = _callers()

    unnamed = sorted(callers - set(_TREE_WRITERS))
    gone = sorted(set(_TREE_WRITERS) - callers)

    assert unnamed == [], (
        "a caller writes a tree and this file doesn't say how a stored-only artifact is kept "
        "out of it. Read NEVER_IN_A_TREE_ARTIFACT_TYPES there, or name what chose its files:\n  "
        + "\n  ".join(unnamed)
    )
    assert gone == [], "named here and no longer in the code; remove the row:\n  " + "\n  ".join(
        gone
    )


def test_the_census_would_see_a_new_caller(tmp_path, monkeypatch):
    """The census reads calls by name. Bug caught: a census that finds nothing and so passes."""
    module = tmp_path / "src" / "squadops" / "added.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        "def lay(files, root):\n    return materialize(files, root)\n", encoding="utf-8"
    )
    (tmp_path / "adapters").mkdir()
    (tmp_path / "scripts" / "dev").mkdir(parents=True)
    monkeypatch.setattr(f"{__name__}._REPO", tmp_path)

    assert _callers() == {"src/squadops/added.py :: lay -> materialize"}
