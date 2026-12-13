"""An increment's acceptance on a product's own runner, run in the sandbox (SIP-0109 §24cd point 6,
§24bv point 3, §24cl).

Every run here is real: the workspace store and the sandbox service are the deploy's, and the one
stand-in is the backend, which runs X-3a's disposable copy as local processes and reads the whole
output with the declared findings reader, as the container backend does. The product is invented:
a small Python package tested by pytest, with a conftest, its own test and a ``pyproject.toml``.

What bugs would these catch?
- an overlay holding the candidate's product code on the baseline side, so nothing ever fails
  there and no criterion discriminates; or holding the candidate's own test files, so a candidate's
  conftest decides how a frozen criterion runs (§8.1's isolation);
- a criterion read as discriminating because it failed on the baseline by an import, the failure
  §24ci (a) rules out;
- a runner with no test-id reader read whole, and a criterion accepted on it;
- a frozen criterion's bundle run by the candidate's copy of its file, or by the current profile's
  argv instead of its own frozen invocation;
- a bundle that can't round-trip through the document a promotion stores it from;
- an overlay judged on a candidate other than the one delivery verified;
- a product's rendered routes dropped from its verdict.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import subprocess
import sys

import pytest

from squadops.campaigns.acceptance import (
    NO_READER_EXIT_ZERO,
    DiscriminationReason,
    Held,
    IncrementVerdict,
    RouteResult,
)
from squadops.campaigns.acceptance_run import (
    FrozenCriterion,
    NewCriterion,
    evaluation_document,
    frozen_criteria_from,
)
from squadops.campaigns.evaluator_trees import BundleIncomplete, FileTree
from squadops.campaigns.runner_acceptance import (
    CandidateNotDelivered,
    ProductTestSurface,
    RunnerAcceptance,
    RunnerSetup,
    SandboxTree,
    evaluate_on_runner,
    freeze_product_bundle,
    frozen_on_runner,
    single_file_argv,
)
from squadops.projects.derived_profile import parse_profile
from squadops.sandbox.evidence import OperationEvidenceJournal
from squadops.sandbox.findings import read
from squadops.sandbox.models import (
    CommandOutcome,
    CommandResult,
    OperationName,
    OperationStatus,
    RevisionOrigin,
    WorkspaceRevision,
)
from squadops.sandbox.noop import NoOpExecutionSandbox
from squadops.sandbox.service import SandboxService
from squadops.sandbox.workspace import WorkspaceStore

PY = sys.executable
CRITERION = "tests/test_criterion_C1.py"
FROZEN = "tests/test_criterion_F1.py"

#: The accepted tree: ``count`` counts every item.
HEAD = {
    "pyproject.toml": b'[tool.pytest.ini_options]\npythonpath = ["."]\n',
    "shelf/__init__.py": b"",
    "shelf/count.py": b"def count(items):\n    return len(items)\n",
    "tests/conftest.py": (
        b"import pytest\n\n\n@pytest.fixture\ndef doubled():\n    return ['a', 'a', 'b']\n"
    ),
    "tests/test_count.py": b"from shelf.count import count\n\n\ndef test_empty():\n"
    b"    assert count([]) == 0\n",
}
#: The squad's change: ``count`` counts distinct items.
DISTINCT = {"shelf/count.py": b"def count(items):\n    return len(set(items))\n"}


def _test(body: str) -> bytes:
    return f"from shelf.count import count\n\n\ndef test_it(doubled):\n{body}".encode()


#: A criterion that asserts the new behaviour on the package's public surface.
ASSERTS_DISTINCT = _test("    assert count(doubled) == 2\n")


def _profile(*, test_ids: str | None = "pytest", client_routes=None, single=True):
    return parse_profile(
        {
            "schema": "derived-profile/v1",
            "project_id": "prj-shelf",
            "commit": "a" * 40,
            "development_configuration_revision": 1,
            "environment": {"image": "python:3.12-slim"},
            "languages": [{"name": "python", "package_manager": "pip", "manifests": []}],
            "test_runners": [
                {
                    "runner": "pytest",
                    "checks": ["tests"],
                    "covers": ["shelf/**"],
                    "roots": ["tests"],
                    "file_pattern": "test_*.py",
                    "suite_argv": [PY, "-m", "pytest", "tests"],
                    "single_file_argv": [PY, "-m", "pytest", "{path}"] if single else None,
                    "test_ids": test_ids,
                    "support_files": ["tests/conftest.py"],
                }
            ],
            "lint": [],
            "toolchains": [],
            "start_declared": False,
            "public_surfaces": [{"kind": "package", "name": "shelf"}],
            "blueprint": None,
            "client_routes": client_routes,
            "files": {"test": ["tests/test_*.py"], "test_support": ["tests/conftest.py"]},
            "gaps": [],
        }
    )


class _ReadingBackend:
    """X-3a's disposable copy of a pinned revision, its setup and command run as local processes,
    the whole output read by the declared reader (#2609), as the container backend does."""

    def __init__(self, store: WorkspaceStore) -> None:
        self.store = store
        self.ran: list[tuple[str, tuple[str, ...], dict[str, bytes]]] = []

    async def run_declared_command(
        self, *, revision, command, working_dir=".", setup=(), timeout_seconds=None,
        findings_reader=None,
    ):  # fmt: skip
        # The outer run's own pytest settings never reach the product's.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST", "COV_"))}
        with self.store.disposable_copy(revision.cycle_id, revision.revision_id) as copy:
            seen = {
                str(p.relative_to(copy)): p.read_bytes() for p in copy.rglob("*") if p.is_file()
            }
            self.ran.append((revision, tuple(command), seen))
            for step in setup:
                await asyncio.to_thread(subprocess.run, list(step), cwd=copy, check=True, env=env)
            done = await asyncio.to_thread(
                subprocess.run, list(command), cwd=copy / working_dir, capture_output=True,
                text=True, env=env,
            )  # fmt: skip
        return CommandResult(
            operation=OperationName.RUN_DECLARED_COMMAND,
            workspace_revision_id=revision.revision_id,
            status=OperationStatus.SUCCEEDED if done.returncode == 0 else OperationStatus.FAILED,
            ran=True,
            command=tuple(command),
            outcome=CommandOutcome.EXITED,
            exit_code=done.returncode,
            stdout_tail=done.stdout[-500:],
            stderr_tail=done.stderr[-500:],
            findings=read(findings_reader, done.stdout, done.stderr, done.returncode).as_dict()
            if findings_reader
            else None,
        )


@pytest.fixture
def sandbox(tmp_path):
    store = WorkspaceStore(tmp_path / "sandbox")
    backend = _ReadingBackend(store)
    service = SandboxService(
        store=store, journal=OperationEvidenceJournal(tmp_path / "sandbox"), backend=backend
    )
    service.backend = backend
    service.store = store
    return service


def _runs(sandbox, profile=None, verified=None) -> RunnerAcceptance:
    return RunnerAcceptance(
        sandbox=sandbox,
        profile=profile or _profile(),
        setup=RunnerSetup(),
        workspace_prefix="acc-run_t-",
        verified_candidate_revision=verified,
    )


def _trees(criterion: bytes | None = ASSERTS_DISTINCT, change=DISTINCT, **extra):
    accepted = SandboxTree(HEAD)
    changes = {**change, **({CRITERION: criterion} if criterion is not None else {}), **extra}
    return accepted, SandboxTree(HEAD, changes=changes)


async def _evaluate(sandbox, accepted, candidate, *, profile=None, frozen=(), new=None, **kw):
    new = [NewCriterion("C1", CRITERION)] if new is None else new
    evaluation, runs = await evaluate_on_runner(
        _runs(sandbox, profile),
        increment_id="prop_shelf0001",
        accepted=accepted,
        candidate=candidate,
        new=new,
        frozen=frozen,
        retired=kw.get("retired", ()),
        routes=kw.get("routes", ()),
        footprint=kw.get("footprint", ()),
        replaced=kw.get("replaced", ()),
    )
    document = evaluation_document(
        evaluation,
        increment_id="prop_shelf0001",
        accepted=accepted.file_tree,
        candidate=candidate.file_tree,
        new=new,
        retired=kw.get("retired", ()),
        replaced=kw.get("replaced", ()),
    )
    return evaluation, runs, document


async def test_a_criterion_that_asserts_the_change_discriminates_and_its_bundle_is_frozen(sandbox):
    """§8.2 on the product's runner, end to end. Bugs caught: the baseline overlay built from the
    candidate's product code, so the criterion passes on both sides; the product's own tests run
    beside the criterion's; the bundle frozen without the conftest its fixture comes from, so it
    can't run alone later; its invocation left with ``{path}`` unfilled."""
    accepted, candidate = _trees()

    evaluation, runs, document = await _evaluate(sandbox, accepted, candidate)

    assert document["verdict"] == "accepted"
    assert document["discriminations"] == [
        {
            "criterion_id": "C1",
            "met": True,
            "reason": "discriminates",
            "discriminating": [f"{CRITERION}::test_it"],
            "detail": "",
            "unavailable": False,
        }
    ]
    bundle = document["new_bundles"]["C1"]
    # The runner's one-file argv, then what names its passes (#3089).
    assert bundle["invocation"] == [PY, "-m", "pytest", CRITERION, "-rfEp"]
    assert sorted(bundle["files"]) == ["tests/conftest.py", CRITERION]
    assert bundle["test_path"] == CRITERION
    # Each side ran the one file, on an overlay with no test file but the bundle's.
    assert [(r.side, r.exit_code) for r in runs] == [("baseline", 1), ("candidate", 0)]
    [(_r1, _a1, on_baseline), (_r2, _a2, on_candidate)] = sandbox.backend.ran
    assert on_baseline["shelf/count.py"] == HEAD["shelf/count.py"]
    assert on_candidate["shelf/count.py"] == DISTINCT["shelf/count.py"]
    for seen in (on_baseline, on_candidate):
        assert "tests/test_count.py" not in seen
        assert seen[CRITERION] == ASSERTS_DISTINCT
    # Each overlay is a revision of its tree: the baseline's cut on the head's checkout, the
    # candidate's on the candidate, which is the checkout with the squad's changes.
    head = WorkspaceRevision.cut(cycle_id="x", origin=RevisionOrigin.GIT_CHECKOUT, files=HEAD)
    cut = WorkspaceRevision.cut(
        cycle_id="x", origin=RevisionOrigin.AGENT_PATCH, files=candidate.content
    )
    assert [(rev.origin, rev.parent_revision_id) for rev, _a, _s in sandbox.backend.ran] == [
        (RevisionOrigin.ACCEPTANCE_ASSEMBLY, head.revision_id),
        (RevisionOrigin.ACCEPTANCE_ASSEMBLY, cut.revision_id),
    ]
    assert [r.revision_id for r in runs] == [rev.revision_id for rev, _a, _s in sandbox.backend.ran]
    assert runs[1].reading is not None and runs[1].reading.collected == 1


async def test_a_file_the_squad_removed_is_absent_from_the_candidate_its_criteria_run_on(sandbox):
    """#2612, on the sandbox: an increment's candidate is the checkout and the squad's changes, a
    removal's being ``None``. Bugs caught: ``None`` read as a file's bytes, so the candidate's
    identity can't be taken; the file still in the tree the criterion runs on, so the criterion's
    revision isn't the one delivery verified."""
    _accepted, changed = _trees()
    removed = "shelf/legacy.py"
    head = {**HEAD, removed: b"LEGACY = True\n"}
    accepted = SandboxTree(head)
    candidate = SandboxTree(head, changes={**changed.changes, removed: None})

    assert removed not in candidate.content
    assert candidate.file_tree.identity != accepted.file_tree.identity

    _evaluation, _runs, document = await _evaluate(sandbox, accepted, candidate)

    assert document["verdict"] == "accepted"
    seen = [files for _revision, _argv, files in sandbox.backend.ran]
    assert any(CRITERION in files and removed not in files for files in seen)


@pytest.mark.parametrize(
    ("criterion", "change", "reason", "verdict"),
    [
        (
            _test("    from shelf.unique import distinct\n    assert distinct(doubled) == 2\n"),
            {**DISTINCT, "shelf/unique.py": b"def distinct(items):\n    return len(set(items))\n"},
            DiscriminationReason.ONLY_SETUP_FAILURES,
            IncrementVerdict.REJECTED,
        ),
        (_test("    assert count([]) == 0\n"), DISTINCT, DiscriminationReason.NO_BASELINE_FAILURE,
         IncrementVerdict.REJECTED),
        (_test("    assert count(doubled) == 5\n"), DISTINCT, DiscriminationReason.FAILS_ON_CANDIDATE,
         IncrementVerdict.REJECTED),
    ],
    ids=["fails-on-the-baseline-only-by-an-import", "passes-on-the-baseline", "fails-on-both"],
)  # fmt: skip
async def test_a_criterion_that_does_not_discriminate_is_unmet_by_why(
    sandbox, criterion, change, reason, verdict
):
    """§8.2 and §24ci (a), each reason read from a real run. Bugs caught: a test that fails on the
    baseline only because the module it imports is the candidate's read as discriminating (the
    #2602 failure); a criterion the accepted product already meets read as met; one the candidate
    fails read as met."""
    accepted, candidate = _trees(criterion, change)

    evaluation, _runs, document = await _evaluate(sandbox, accepted, candidate)

    [d] = evaluation.discriminations
    assert (d.met, d.reason) == (False, reason)
    assert document["verdict"] == str(verdict)
    assert document["unmet"] == [f"criterion C1: {reason}"]


async def test_a_runner_with_no_test_id_reader_blocks_and_runs_nothing(sandbox):
    """§24ci (a): unread, never unmet, and never read whole. Bugs caught: the criterion counted
    unmet, so a correct increment is repaired; or its file read by exit status, so a file that
    fails to import on the baseline counts as discriminating. Its bundle is still frozen, so a
    later increment holds it."""
    accepted, candidate = _trees()

    _evaluation, runs, document = await _evaluate(
        sandbox, accepted, candidate, profile=_profile(test_ids=None)
    )

    assert (document["verdict"], document["unmet"]) == ("blocked_unverified", [])
    assert document["blocked"] == ["criterion C1: its runner names no test"]
    assert runs == () and sandbox.backend.ran == []
    assert sorted(document["new_bundles"]["C1"]["files"]) == ["tests/conftest.py", CRITERION]


@pytest.mark.parametrize(
    ("footprint", "met", "reason", "verdict"),
    [
        (("shelf/**",), True, DiscriminationReason.ADDED_MODULE_ABSENT, "accepted"),
        (("shelf/inventory.py",), False, DiscriminationReason.ONLY_SETUP_FAILURES, "rejected"),
    ],
    ids=["the-change-adds-the-module", "the-change-adds-no-module"],
)
async def test_a_criterion_whose_file_cannot_collect_on_the_baseline_is_read_by_what_it_adds(
    sandbox, footprint, met, reason, verdict
):
    """#3169 (SIP-0109 §24fe): pytest ends a file that can't import with a collection error at
    exit 2, which its reader now reads as the file's ``ERROR``. The criterion's test imports a
    module the change adds, at the top of the file, the plain way. Bugs caught:
    - the baseline unread (``not_run``), so a correct increment written the plain way blocks;
    - a collection error read as discriminating when the change adds no module, as #2602's was:
      it stays ``only_setup_failures``, which unmeets it with its reason, as a sample stack's
      reads (§24cl item 9);
    - a module the approved footprint adds, absent on the baseline, not read as the intended
      reason on pytest, as it is on Luau and vitest."""
    criterion = (
        b"from shelf.unique import distinct\n\n\ndef test_it():\n    assert distinct([1, 1]) == 1\n"
    )
    unique = {"shelf/unique.py": b"def distinct(items):\n    return len(set(items))\n"}
    accepted, candidate = _trees(criterion, {**DISTINCT, **unique})

    evaluation, runs, document = await _evaluate(sandbox, accepted, candidate, footprint=footprint)

    assert [(r.side, r.exit_code) for r in runs] == [("baseline", 2), ("candidate", 0)]
    assert runs[0].reading is not None and runs[0].reading.readable is True
    assert dict(runs[0].reading.classes) == {f"ERROR {CRITERION}": "ModuleNotFoundError"}
    [d] = evaluation.discriminations
    assert (d.met, d.reason) == (met, reason)
    assert document["verdict"] == verdict
    assert ("shelf/unique.py" in d.detail) is met


@pytest.mark.parametrize(
    ("new", "candidate_has_it", "reason"),
    [
        ([NewCriterion("C1", CRITERION)], False, "not run"),
        ([NewCriterion("C1", "checks/test_criterion_C1.py")], True, "not run"),
    ],
    ids=["the-candidate-lacks-its-file", "no-runner-holds-its-file"],
)
async def test_a_criterion_nothing_could_run_is_blocked(sandbox, new, candidate_has_it, reason):
    """§8.4's missing input, for discrimination: blocked, and no bundle frozen. Bugs caught: a
    qa role that wrote no test for the criterion read as a criterion the product fails; a file
    the profile's runners don't hold run by a guessed argv."""
    accepted, candidate = _trees(
        None, DISTINCT, **({"checks/test_criterion_C1.py": ASSERTS_DISTINCT} if candidate_has_it else {})
    )  # fmt: skip

    _evaluation, runs, document = await _evaluate(sandbox, accepted, candidate, new=new)

    assert document["blocked"] == [f"criterion C1: {reason}"]
    assert document["new_bundles"] == {} and runs == ()


def _frozen_from(document: dict, criterion_id: str, test_path: str) -> FrozenCriterion:
    """A criterion frozen as a promotion freezes it (``CampaignProgress._freeze_bundles``): its
    bundle stored from the document, read back by the next launch's pin."""
    stored = {"criterion_id": criterion_id, **document["new_bundles"][criterion_id]}
    pin = {
        "criterion_id": criterion_id,
        "test_path": test_path,
        "bundle_address": stored["address"],
    }
    [criterion] = frozen_criteria_from([pin], {criterion_id: stored})
    return criterion


async def _frozen_f1(sandbox) -> FrozenCriterion:
    """F1, accepted by an earlier increment: ``count`` counts distinct items."""
    accepted, candidate = _trees(None, DISTINCT, **{FROZEN: ASSERTS_DISTINCT})
    _e, _r, document = await _evaluate(
        sandbox, accepted, candidate, new=[NewCriterion("F1", FROZEN)]
    )
    assert document["verdict"] == "accepted", document
    return _frozen_from(document, "F1", FROZEN)


#: The tree after the increment that froze F1.
F1_HEAD = {**HEAD, **DISTINCT, FROZEN: ASSERTS_DISTINCT}


@pytest.mark.parametrize(
    ("change", "held", "detail"),
    [
        ({"README.md": b"# shelf\n"}, Held.HELD, ""),
        (
            {"shelf/count.py": b"def count(items):\n    return len(items)\n"},
            Held.BROKEN,
            f"{FROZEN}::test_it",
        ),
        (
            # A candidate conftest that skips every test: it never reaches the frozen run.
            {"tests/conftest.py": b"import pytest\n\n\n@pytest.fixture\ndef doubled():\n"
             b"    pytest.skip('no')\n", "shelf/count.py": b"def count(items):\n    return 0\n"},
            Held.BROKEN,
            f"{FROZEN}::test_it",
        ),
        (
            {FROZEN: _test("    assert True\n")},
            Held.BLOCKED_UNVERIFIED,
            "its test file changed in the candidate without a retires entry (§8.1)",
        ),
    ],
    ids=["kept", "undone", "the-candidates-conftest-skips-it", "its-file-rewritten"],
)  # fmt: skip
async def test_a_frozen_criterion_runs_its_own_bundle_on_the_candidate(
    sandbox, change, held, detail
):
    """§8.1 on the product's runner, its bundle round-tripped through the stored document. Bugs
    caught: the candidate's copy of the frozen file run in place of the bundle, so a rewrite
    passes it; the candidate's conftest overriding the bundle's, so a skip reads as held; a
    candidate that undoes the behaviour read as held."""
    f1 = await _frozen_f1(sandbox)
    candidate = SandboxTree(F1_HEAD, changes=change)

    evaluation, _runs, document = await _evaluate(
        sandbox, SandboxTree(F1_HEAD), candidate, new=[], frozen=[f1]
    )

    [result] = evaluation.frozen
    assert (result.held, result.detail) == (held, detail)
    assert result.bundle_address == f1.bundle.address
    assert document["verdict"] == {
        Held.HELD: "accepted", Held.BROKEN: "rejected", Held.BLOCKED_UNVERIFIED: "blocked_unverified"
    }[held]  # fmt: skip


def _frozen_as(content: bytes, profile=None) -> tuple[FrozenCriterion, dict]:
    """F1 frozen with ``content`` as its test file, and the tree that holds that file as frozen
    (so no rewrite of it blocks first)."""
    profile = profile or _profile()
    head = {**F1_HEAD, FROZEN: content}
    bundle = freeze_product_bundle(
        "F1",
        FileTree.of(head),
        FROZEN,
        ProductTestSurface.of(profile, [FROZEN]),
        profile.runners[0],
    )
    return FrozenCriterion("F1", FROZEN, bundle), head


def _unittest_profile():
    """A runner with no test-id reader: unittest, run on one file by its path."""
    base = _profile(test_ids=None)
    runner = dataclasses.replace(
        base.runners[0], runner="unittest", single_file_argv=(PY, "-m", "unittest", "{path}"),
        support_files=(),
    )  # fmt: skip
    return dataclasses.replace(base, runners=(runner,))


_SKIPPED_UNITTEST = (
    b"import unittest\n\n\n@unittest.skip('not today')\nclass F1(unittest.TestCase):\n"
    b"    def test_it(self):\n        self.fail('never runs')\n"
)


@pytest.mark.parametrize(
    ("content", "profile", "detail"),
    [
        (b"import pytest\n\npytestmark = pytest.mark.skip('not today')\n\n\n"
         b"def test_it():\n    assert False\n", None,
         "1 of its 1 tests didn't run to a pass (skipped, or expected to fail)"),
        (b"import pytest\n\n\n@pytest.mark.xfail\ndef test_it():\n    assert False\n", None,
         "1 of its 1 tests didn't run to a pass (skipped, or expected to fail)"),
        (b"def helper():\n    return 1\n", None,
         "its run is unread: pytest exited 5: the run didn't finish its tests"),
        (_SKIPPED_UNITTEST, "unittest", NO_READER_EXIT_ZERO),
    ],
    ids=["a-skipped-verifier-file", "an-expected-failure", "zero-tests-collected",
         "a-no-reader-runner-that-skipped-every-test"],
)  # fmt: skip
async def test_a_frozen_criterion_whose_tests_never_ran_is_blocked_never_held(
    sandbox, content, profile, detail
):
    """§24cl item 13 (the second review's first P1), on real runs. SIP-0096: only
    executed-and-passed credits. Bugs caught: a frozen file that skips its tests, expects them to
    fail or holds none read ``held`` because nothing failed; a runner with no test-id reader read
    ``held`` on exit 0, which unittest gives when every test was skipped."""
    profile = _unittest_profile() if profile == "unittest" else _profile()
    frozen, head = _frozen_as(content, profile)

    evaluation, runs, _doc = await _evaluate(
        sandbox, SandboxTree(head), SandboxTree(head, changes={"README.md": b"x\n"}),
        profile=profile, new=[], frozen=[frozen],
    )  # fmt: skip

    [result] = evaluation.frozen
    assert (result.held, result.detail) == (Held.BLOCKED_UNVERIFIED, detail)
    assert [r.exit_code for r in runs] == [5 if b"helper" in content else 0]
    assert evaluation.acceptance.verdict is IncrementVerdict.BLOCKED_UNVERIFIED


async def test_a_criterion_its_candidate_skips_never_discriminates(sandbox):
    """§8.2 with SIP-0096: a criterion that fails on the baseline and is skipped on the candidate
    didn't pass there. Bug caught: a skipped test counted as passing, because it isn't failing,
    so the increment is accepted with the criterion never run on the candidate."""
    skips_on_candidate = (
        b"import pytest\nfrom shelf.count import count\n\n\n"
        b"def test_it(doubled):\n    if count(doubled) == 2:\n        pytest.skip('flaky')\n"
        b"    assert count(doubled) == 2\n"
    )
    accepted, candidate = _trees(skips_on_candidate)

    evaluation, runs, document = await _evaluate(sandbox, accepted, candidate)

    assert [(r.side, r.exit_code) for r in runs] == [("baseline", 1), ("candidate", 0)]
    [d] = evaluation.discriminations
    assert (d.met, d.reason) == (False, DiscriminationReason.NOT_RUN)
    assert document["verdict"] == "blocked_unverified"


class _Lying:
    """The real sandbox service, but one operation answers falsely: a patch that isn't applied, a
    patch that cuts another revision than its content names, or a command that runs on the
    overlay's base and reports that base."""

    def __init__(self, service, how: str) -> None:
        self._service, self._how = service, how

    def __getattr__(self, name):
        return getattr(self._service, name)

    async def apply_workspace_patch(self, *, base, files, origin):
        from squadops.sandbox.models import PatchResult

        if origin != RevisionOrigin.ACCEPTANCE_ASSEMBLY or self._how == "runs-on-the-base":
            return await self._service.apply_workspace_patch(base=base, files=files, origin=origin)
        if self._how == "not-applied":
            return PatchResult(
                operation=OperationName.APPLY_WORKSPACE_PATCH, workspace_revision_id=base.revision_id,
                status=OperationStatus.NOT_RUN, ran=False, new_revision_id=base.revision_id,
            )  # fmt: skip
        # Applied, with a file the overlay doesn't hold: the revision isn't the overlay's.
        stray = {**files, "tests/test_stray.py": b"def test_x():\n    pass\n"}
        return await self._service.apply_workspace_patch(base=base, files=stray, origin=origin)

    async def seed_workspace(self, workspace_id, files, **kw):
        if self._how == "seeds-another":
            files = {**files, "tests/test_stray.py": b"def test_x():\n    pass\n"}
        return await self._service.seed_workspace(workspace_id, files, **kw)

    async def run_declared_command(self, *, revision, **kw):
        result = await self._service.run_declared_command(revision=revision, **kw)
        if self._how == "runs-on-the-base":
            # It passed, and reports the revision it ran on: the candidate, not the overlay.
            return dataclasses.replace(result, workspace_revision_id=revision.parent_revision_id)
        return result


@pytest.mark.parametrize(
    ("how", "ran", "why"),
    [
        ("not-applied", 0, "the overlay patch cut nothing, not "),
        ("another-revision", 0, "the overlay patch cut "),
        ("runs-on-the-base", 1, "the command ran on revision "),
    ],
    ids=["the-overlay-patch-not-applied", "the-overlay-patch-cut-another-revision",
         "a-command-that-ran-on-another-revision"],
)  # fmt: skip
async def test_nothing_is_judged_on_a_revision_other_than_its_overlay(sandbox, how, ran, why):
    """§24cl item 13 (the second review's first P1): a command never runs after an overlay patch
    failed, and a run that reports another revision than its overlay is no result. Bugs caught:
    the run made on the unpatched tree, whose own copy of the frozen file passes, read ``held``;
    an overlay cut with a file it doesn't hold run as if it were the overlay; a successful
    command on the wrong revision credited."""
    f1 = await _frozen_f1(sandbox)
    sandbox.backend.ran.clear()
    runs = RunnerAcceptance(
        sandbox=_Lying(sandbox, how), profile=_profile(), setup=RunnerSetup(),
        workspace_prefix="acc-run_l-",
    )  # fmt: skip
    candidate = SandboxTree(F1_HEAD, changes={"README.md": b"x\n"})

    evaluation, done = await evaluate_on_runner(
        runs, increment_id="p", accepted=SandboxTree(F1_HEAD), candidate=candidate,
        new=[], frozen=[f1], retired=(), routes=(), footprint=(),
    )  # fmt: skip

    [result] = evaluation.frozen
    assert result.held is Held.BLOCKED_UNVERIFIED
    assert result.detail.startswith("the bundle never executed: " + why), result.detail
    assert len(sandbox.backend.ran) == ran
    assert [(r.exit_code, r.reading) for r in done] == [(None, None)]


async def test_a_seed_of_another_tree_runs_nothing_when_the_overlay_needs_no_patch(sandbox):
    """§24cl item 4: the checkout is held to its content too. The rebase's tree can already be its
    own overlay, its product files and the frozen bundle with no other test, so no patch follows
    the seed to catch a seed of another tree. Bug caught: a command run on a seeded tree that
    holds a file the overlay doesn't, here a test of its own that passes."""
    f1 = await _frozen_f1(sandbox)
    sandbox.backend.ran.clear()
    tree = SandboxTree({p: c for p, c in F1_HEAD.items() if p != "tests/test_count.py"})
    runs = RunnerAcceptance(
        sandbox=_Lying(sandbox, "seeds-another"), profile=_profile(), setup=RunnerSetup(),
        workspace_prefix="acc-run_s-",
    )  # fmt: skip

    results, done = await frozen_on_runner(
        runs, subject_id="rebase:x", tree=tree, frozen=[f1],
        surface=ProductTestSurface.of(_profile(), [FROZEN]),
    )  # fmt: skip

    [result] = results
    assert result.held is Held.BLOCKED_UNVERIFIED
    assert "the overlay wasn't assembled" in result.detail
    assert sandbox.backend.ran == [] and [r.exit_code for r in done] == [None]


async def test_a_frozen_bundle_runs_by_its_own_invocation_after_the_profile_changes(sandbox):
    """§8.1: "by the bundle's frozen invocation". Bug caught: the frozen criterion run by the
    current profile's argv, so a reconfigured runner changes what was frozen. Here the runner can
    no longer be scoped to one file, and the bundle still runs alone, as frozen."""
    f1 = await _frozen_f1(sandbox)
    sandbox.backend.ran.clear()

    evaluation, runs, _doc = await _evaluate(
        sandbox,
        SandboxTree(F1_HEAD),
        SandboxTree(F1_HEAD, changes={"README.md": b"x\n"}),
        profile=_profile(single=False),
        new=[],
        frozen=[f1],
    )

    assert [r.held for r in evaluation.frozen] == [Held.HELD]
    assert [argv for _rev, argv, _seen in sandbox.backend.ran] == [
        (PY, "-m", "pytest", FROZEN, "-rfEp")
    ]
    assert runs[0].reader == "pytest"


async def test_the_rebases_verification_runs_the_frozen_bundles_on_its_head(sandbox):
    """§24cd point 5, the entry the rebase calls (#2770's ``frozen_criteria_unrun``): the frozen
    half alone, on a tree with no changes, keyed by the rebase. Bugs caught: a missing bundle run
    or passed; the half usable only with an increment's two trees."""
    f1 = await _frozen_f1(sandbox)
    lost = FrozenCriterion("F2", "tests/test_criterion_F2.py", None)
    upstream = {**F1_HEAD, "shelf/count.py": b"def count(items):\n    return len(items)\n"}
    tree = SandboxTree(upstream)

    results, runs = await frozen_on_runner(
        _runs(sandbox),
        subject_id="rebase:abc",
        tree=tree,
        frozen=[f1, lost],
        surface=ProductTestSurface.of(_profile(), [FROZEN]),
    )

    assert [(r.increment_id, r.criterion_id, r.held, r.detail) for r in results] == [
        ("rebase:abc", "F1", Held.BROKEN, f"{FROZEN}::test_it"),
        ("rebase:abc", "F2", Held.BLOCKED_UNVERIFIED, "the verifier bundle is missing"),
    ]  # fmt: skip
    assert [r.side for r in runs] == ["candidate"]
    assert {r.candidate_identity for r in results} == {tree.file_tree.identity}


async def test_a_candidate_other_than_the_verified_one_is_refused(sandbox):
    """The tree judged is the tree delivered. Bug caught: an evaluation of a tree delivery never
    verified, so an accepted verdict names a candidate nobody checked. The verified revision is
    the one the sandbox cuts for the same checkout and changes, as delivery cuts it."""
    accepted, candidate = _trees()
    verified = WorkspaceRevision.cut(
        cycle_id="x", origin=RevisionOrigin.AGENT_PATCH, files=candidate.content
    )
    runs = _runs(sandbox, verified=verified.revision_id)
    other = _runs(sandbox, verified="0" * 64)

    evaluation, _r = await evaluate_on_runner(
        runs, increment_id="p", accepted=accepted, candidate=candidate,
        new=[NewCriterion("C1", CRITERION)], frozen=(), retired=(), routes=(), footprint=(),
    )  # fmt: skip
    with pytest.raises(CandidateNotDelivered, match="the tree judged isn't the tree delivered"):
        await evaluate_on_runner(
            other, increment_id="p", accepted=accepted, candidate=candidate,
            new=[NewCriterion("C1", CRITERION)], frozen=(), retired=(), routes=(), footprint=(),
        )  # fmt: skip

    assert evaluation.acceptance.verdict is IncrementVerdict.ACCEPTED


async def test_a_sandbox_that_runs_nothing_blocks_every_criterion():
    """``sandbox_client.provider: none``: every operation is not run (SIP-0102 §4.4). Bug caught:
    a run that never reached an exit read as a pass, or as a failure the product owns."""
    accepted, candidate = _trees()
    runs = RunnerAcceptance(
        sandbox=NoOpExecutionSandbox(), profile=_profile(), setup=RunnerSetup(),
        workspace_prefix="acc-run_t-",
    )  # fmt: skip
    f1 = FrozenCriterion(
        "F1", FROZEN, freeze_product_bundle(
            "F1", FileTree.of(F1_HEAD), FROZEN, ProductTestSurface.of(_profile(), [FROZEN]),
            _profile().runners[0],
        ),
    )  # fmt: skip

    evaluation, _runs = await evaluate_on_runner(
        runs, increment_id="p", accepted=accepted, candidate=candidate,
        new=[NewCriterion("C1", CRITERION)], frozen=[f1], retired=(), routes=(), footprint=(),
    )  # fmt: skip

    assert evaluation.acceptance.verdict is IncrementVerdict.BLOCKED_UNVERIFIED
    assert evaluation.acceptance.blocked[0] == "criterion C1: not run"
    assert evaluation.acceptance.blocked[1].startswith("frozen F1: the bundle never executed")


@pytest.mark.parametrize(
    ("route", "verdict", "unmet", "blocked"),
    [
        (RouteResult("/shelves", Held.HELD), "accepted", [], []),
        (
            RouteResult("/shelves", Held.BROKEN, ("shelf-list",)),
            "rejected",
            ["route /shelves: missing shelf-list"],
            [],
        ),
        (
            RouteResult("/shelves", Held.BLOCKED_UNVERIFIED, detail="start failed: not ready"),
            "blocked_unverified",
            [],
            ["route /shelves: not rendered: start failed: not ready"],
        ),
    ],
    ids=["rendered", "its-anchor-missing", "unread"],
)
async def test_the_routes_rendered_decide_the_verdict_beside_the_criteria(
    sandbox, route, verdict, unmet, blocked
):
    """§24co: the routes are rendered apart (``execution.product_routes``) and handed in, and the
    verdict reads them as a sample application's. Bugs caught: the routes handed in dropped, so an
    increment with a broken page is accepted on its criteria; an unread route's reason lost from
    what the campaign and a successor's brief read; or the reason written onto a route that
    rendered."""
    accepted, candidate = _trees()

    _e, _r, document = await _evaluate(sandbox, accepted, candidate, routes=(route,))

    assert (document["verdict"], document["unmet"], document["blocked"]) == (
        verdict,
        unmet,
        blocked,
    )
    [entry] = document["routes"]
    assert entry.get("detail") == (route.detail or None)


class _VitestSandbox:
    """A sandbox that seeds and patches as content addresses do, and answers each run with real
    vitest 2.1.9 output read by the reader it was asked for: the fixture's failing run on the
    baseline overlay (the accepted ``count``), and a passing run of as many tests on the
    candidate's. The vitest toolchain isn't on this box, so the output is the recorded one."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.trees: dict[str, dict] = {}

    async def release_workspace(self, workspace_id):
        return None

    async def seed_workspace(self, workspace_id, files, *, origin, executable=(), created_at=None):
        revision = WorkspaceRevision.cut(cycle_id=workspace_id, origin=origin, files=files)
        self.trees[revision.revision_id] = dict(files)
        return revision

    async def apply_workspace_patch(self, *, base, files, origin):
        from squadops.sandbox.models import PatchResult

        merged = {**self.trees[base.revision_id]}
        for path, content in files.items():
            merged.pop(path, None) if content is None else merged.__setitem__(path, content)
        revision = WorkspaceRevision.cut(cycle_id=base.cycle_id, origin=origin, files=merged)
        self.trees[revision.revision_id] = merged
        return PatchResult(
            operation=OperationName.APPLY_WORKSPACE_PATCH,
            workspace_revision_id=base.revision_id,
            status=OperationStatus.SUCCEEDED,
            ran=True,
            new_revision_id=revision.revision_id,
        )

    async def run_declared_command(self, *, revision, command, working_dir, setup, findings_reader):
        from tests.unit.campaigns.test_runner_acceptance import _out

        self.asked.append(
            {"argv": command, "working_dir": working_dir, "setup": setup, "reader": findings_reader}
        )
        on_baseline = self.trees[revision.revision_id]["shelf/count.py"] == HEAD["shelf/count.py"]
        stdout, stderr, code = (
            (_out("vitest-2.1.9-asserting.stdout.txt"), _out("vitest-2.1.9-asserting.stderr.txt"), 1)
            if on_baseline
            else (_ASSERTING_ALL_PASS, "", 0)
        )  # fmt: skip
        return CommandResult(
            operation=OperationName.RUN_DECLARED_COMMAND,
            workspace_revision_id=revision.revision_id,
            status=OperationStatus.SUCCEEDED if code == 0 else OperationStatus.FAILED,
            ran=True,
            command=tuple(command),
            outcome=CommandOutcome.EXITED,
            exit_code=code,
            findings=read(findings_reader, stdout, stderr, code).as_dict(),
        )


#: The asserting file's six tests passing, as the verbose reporter acceptance runs under prints it
#: (#3089; ``vitest-2.1.9-renamed-case-candidate.stdout.txt`` is a real run of that shape).
_ASSERTING_ALL_PASS = "".join(
    f" ✓ src/__tests__/asserting.test.js > {name}\n"
    for name in (
        "Book form > refuses an empty title", "Book form > when saved > twice > names the duplicate",
        "Book form > throws inside the app", "Setup that breaks > never reaches its body",
        "Book form > saves a book", "Book form > lists the shelf",
    )
) + "      Tests  6 passed (6)\n"  # fmt: skip


async def test_a_vitest_criterion_runs_by_its_name_in_its_package_and_reads_by_test_id():
    """H.7's vitest runner under a package: its one-file argv names the file by ``{name}``, and
    it runs in the configuration's working directory after its setup, read by ``vitest``. Bugs
    caught: the repository path handed to vitest's package-relative filter, which runs no test;
    the setup or working directory dropped, so the product's own command can't run; the reading
    asked of no reader, so a vitest-only criterion reads unread for ever (§24ci (a), #2757)."""
    path = "frontend/src/__tests__/criterion_C1.test.jsx"
    base = _profile().runners[0]
    vitest = dataclasses.replace(
        base, runner="vitest", roots=("frontend/src",), file_pattern="*.test.*",
        single_file_argv=("npm", "--prefix", "frontend", "test", "--", "{name}"),
        test_ids="vitest", support_files=(),
    )  # fmt: skip
    profile = dataclasses.replace(_profile(), runners=(vitest,), test_files=("frontend/src/**",))
    sandbox = _VitestSandbox()
    setup = RunnerSetup(".", (("npm", "--prefix", "frontend", "ci"),))
    runs = RunnerAcceptance(
        sandbox=sandbox, profile=profile, setup=setup, workspace_prefix="acc-run_v-"
    )
    accepted = SandboxTree(HEAD)
    candidate = SandboxTree(HEAD, changes={**DISTINCT, path: b"it('counts', () => {})\n"})

    evaluation, _runs = await evaluate_on_runner(
        runs, increment_id="p", accepted=accepted, candidate=candidate,
        new=[NewCriterion("C1", path)], frozen=(), retired=(), routes=(), footprint=(),
    )  # fmt: skip

    assert [a["argv"] for a in sandbox.asked] == [
        ("npm", "--prefix", "frontend", "test", "--", "criterion_C1.test.jsx", "--reporter=verbose")
    ] * 2
    assert {(a["working_dir"], a["setup"], a["reader"]) for a in sandbox.asked} == {
        (".", (("npm", "--prefix", "frontend", "ci"),), "vitest")
    }
    [d] = evaluation.discriminations
    assert (d.met, d.reason) == (True, DiscriminationReason.DISCRIMINATES)
    assert (
        "src/__tests__/asserting.test.js > Book form > refuses an empty title" in d.discriminating
    )


@pytest.mark.parametrize(
    ("argv", "path", "expected"),
    [
        (("pytest", "{path}"), "tests/test_criterion_C1.py", ("pytest", "tests/test_criterion_C1.py")),
        (("npm", "--prefix", "web", "test", "--", "{name}"), "web/src/criterion_C1.test.jsx",
         ("npm", "--prefix", "web", "test", "--", "criterion_C1.test.jsx")),
    ],
    ids=["path", "name"],
)  # fmt: skip
def test_a_runners_one_file_argv_names_the_file_as_its_placeholder_says(argv, path, expected):
    """H.6's placeholders. Bug caught: a vitest runner under a package given the repository path,
    which its filter matches against the package-relative path and so runs no test (H.7)."""
    runner = dataclasses.replace(_profile().runners[0], single_file_argv=argv)

    assert single_file_argv(runner, path) == expected


def test_an_unscopable_runner_has_no_one_file_argv_and_a_missing_import_freezes_nothing():
    """The two refusals of a bundle's freeze. Bugs caught: an unscopable runner given a whole-
    suite argv as a criterion's; a bundle frozen without a helper the test imports."""
    unscopable = _profile(single=False).runners[0]
    surface = ProductTestSurface.of(_profile(), [CRITERION])
    tree = FileTree.of({**HEAD, CRITERION: b"from .helpers import x\n"})

    with pytest.raises(ValueError, match="runner_not_scopable"):
        single_file_argv(unscopable, CRITERION)
    with pytest.raises(BundleIncomplete, match="imports tests/helpers, which is not in the tree"):
        freeze_product_bundle("C1", tree, CRITERION, surface, _profile().runners[0])


def test_a_bundle_under_a_test_package_carries_its_package_markers():
    """§8.1: what the test needs to import as written. Bug caught: a test under a package
    directory frozen without its ``__init__.py``, which the overlay drops with the candidate's test
    files, so pytest imports it as a top-level module and the product may not be on its path."""
    surface = ProductTestSurface(("tests/**",), frozenset({"tests/unit/test_criterion_C1.py"}))
    runner = _profile().runners[0]
    tree = FileTree.of(
        {
            "tests/__init__.py": b"",
            "tests/unit/__init__.py": b"",
            "tests/unit/test_criterion_C1.py": b"def test_x():\n    pass\n",
            "shelf/__init__.py": b"",
        }
    )

    bundle = freeze_product_bundle("C1", tree, "tests/unit/test_criterion_C1.py", surface, runner)

    assert bundle.files.paths() == (
        "tests/__init__.py",
        "tests/unit/__init__.py",
        "tests/unit/test_criterion_C1.py",
    )
