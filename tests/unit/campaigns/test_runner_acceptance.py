"""§8.2 and §8.1 on a repository-backed product's own runner (SIP-0109 §24bv point 3, §24ci (a)),
read from real pytest 9 and vitest 2.1.9 output through the readers that carry each failure's
class (``tests/fixtures/findings``; how each was made is in ``test_findings_readers.py``).

What bugs would these catch?
- a criterion counted as discriminating because its file failed to import, or its suite never
  loaded, on the baseline: the failure §24ci (a) and #2602 rule out;
- a failure whose class the output didn't print read as the test's own;
- a runner with no test-id reader read whole, and a criterion accepted on it;
- a candidate run that ran fewer tests read as passing the ones it never ran;
- a frozen criterion credited on a run nobody could read, or one that ran no test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from squadops.campaigns.acceptance import (
    NO_READER_EXIT_ZERO,
    Discrimination,
    DiscriminationReason,
    Held,
    IncrementVerdict,
    discrimination_on_runner,
    held_on_runner,
    increment_acceptance,
    ran_every_test,
)
from squadops.sandbox.findings import FindingsReading, read

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "findings"
R = DiscriminationReason


def _out(name: str) -> str:
    return (FIXTURES / name).read_text()


def _pytest(name: str) -> FindingsReading:
    return read("pytest", _out(name), "", 1)


def _vitest(name: str, exit_code: int) -> FindingsReading:
    return read(
        "vitest", _out(f"vitest-2.1.9-{name}.stdout.txt"), _out(f"vitest-2.1.9-{name}.stderr.txt"),
        exit_code,
    )  # fmt: skip


_P = "tests/test_probe.py::"


def _pytest_passes(*nodes: str) -> FindingsReading:
    """A candidate run under acceptance's ``-rfEp`` (#3089), in pytest's own row shape
    (``tests/fixtures/findings/pytest-renamed-case-candidate.txt`` is a real one): a ``PASSED``
    row per node, and its summary."""
    rows = "".join(f"PASSED {_P}{n}\n" for n in nodes)
    return read("pytest", f"{rows}{len(nodes)} passed in 0.10s\n", "", 0)


#: Every test of ``pytest-classes.txt``'s file passing: its seven failures, its error, and two more.
_ALL_PASS = _pytest_passes(
    "test_asserts_a_value", "test_asserts_with_a_message", "test_raises_inside_the_app",
    "test_imports_what_only_the_candidate_has",
    "test_a_test_whose_name_is_long_enough_to_push_the_short_summary_past_eighty_columns_of_width",
    "test_fails_explicitly", "TestShelfList::test_counts[2]", "test_needs_a_broken_fixture",
    "test_lists_the_shelf", "TestShelfList::test_counts[1]",
)  # fmt: skip


@pytest.mark.parametrize(
    ("test_ids", "baseline", "candidate", "expected"),
    [
        (
            "pytest", _pytest("pytest-classes.txt"), _ALL_PASS,
            Discrimination("c1", True, R.DISCRIMINATES, (
                f"{_P}TestShelfList::test_counts[2]",
                f"{_P}test_a_test_whose_name_is_long_enough_to_push_the_short_summary_past_eighty"
                "_columns_of_width",
                f"{_P}test_asserts_a_value",
                f"{_P}test_asserts_with_a_message",
                f"{_P}test_fails_explicitly",
                f"{_P}test_raises_inside_the_app",
            )),
        ),
        ("pytest", _pytest("pytest-classes-tb-no.txt"), _ALL_PASS,
         Discrimination("c1", False, R.ONLY_SETUP_FAILURES)),
        ("vitest", _vitest("missing", 1), read("vitest", " Tests  1 passed (1)\n", "", 0),
         Discrimination("c1", False, R.ONLY_SETUP_FAILURES)),
        ("pytest", _pytest("pytest-classes.txt"), _pytest("pytest-classes.txt"),
         Discrimination("c1", False, R.FAILS_ON_CANDIDATE)),
        ("pytest", _ALL_PASS, _ALL_PASS, Discrimination("c1", False, R.NO_BASELINE_FAILURE, candidate_passed=True)),
        (None, _pytest("pytest-classes.txt"), _ALL_PASS,
         Discrimination("c1", False, R.NO_TEST_ID_READER)),
        ("pytest", _pytest("pytest-classes.txt"), read("pytest", "9 passed in 0.1s\n", "", 0),
         Discrimination("c1", False, R.NOT_RUN)),
        ("pytest", _pytest("pytest-classes.txt"), read("pytest", "", "", 2),
         Discrimination("c1", False, R.NOT_RUN)),
        ("vitest", _pytest("pytest-classes.txt"), _ALL_PASS,
         Discrimination("c1", False, R.NOT_RUN)),
        # #3089: a pass is its id among the candidate's passes. A candidate that names none shows
        # nothing ran; one that passed only another test shows the failing one never did.
        ("pytest", _pytest("pytest-classes.txt"), read("pytest", "10 passed in 0.10s\n", "", 0),
         Discrimination("c1", False, R.NOT_RUN)),
        ("pytest", _pytest("pytest-classes.txt"), _pytest_passes(*[f"test_other_{i}" for i in range(10)]),
         Discrimination("c1", False, R.NOT_RUN)),
    ],
    ids=[
        "assertions-and-the-apps-errors-discriminate-imports-and-fixtures-dont",
        "no-class-printed-is-never-the-tests-own",
        "a-vitest-file-that-never-loaded",
        "fails-on-the-candidate-too",
        "nothing-failed-on-the-baseline",
        "a-runner-with-no-test-id-reader",
        "the-candidate-ran-fewer-tests",
        "the-candidate-unreadable",
        "read-by-another-reader",
        "the-candidate-names-no-pass",
        "the-candidate-passed-other-tests",
    ],
)  # fmt: skip
def test_a_criterion_discriminates_on_a_products_runner_only_for_the_intended_reason(
    test_ids, baseline, candidate, expected
):
    assert discrimination_on_runner("c1", test_ids, baseline, candidate) == expected


def test_a_vitest_criterion_discriminates_by_its_assertions_and_not_by_a_reference_error():
    """The vitest reading's classes, end to end: real output's AssertionError and TypeError
    failures discriminate, and a ReferenceError (JavaScript's NameError, the suite's own) doesn't.
    Bug caught: vitest's classes read from the wrong line, so every failure reads as setup, or
    none does."""
    baseline = _vitest("asserting", 1)
    # The candidate under acceptance's verbose reporter (#3089), in vitest's own line shape.
    file = "src/__tests__/asserting.test.js"
    passed = read(
        "vitest",
        "".join(f" ✓ {file} > {name}\n" for name in (
            "Book form > refuses an empty title", "Book form > when saved > twice > names the duplicate",
            "Book form > throws inside the app", "Setup that breaks > never reaches its body",
            "Book form > saves a book",
        )) + "      Tests  5 passed (5)\n",
        "", 0,
    )  # fmt: skip
    referenced = FindingsReading(
        "vitest", 1, True, None,
        {"FAILED src/a.test.js > shows the shelf": 1}, 1,
        {"FAILED src/a.test.js > shows the shelf": "ReferenceError"},
    )  # fmt: skip

    found = discrimination_on_runner("c1", "vitest", baseline, passed)

    assert found.met and len(found.discriminating) == 4
    assert "src/__tests__/asserting.test.js > Book form > refuses an empty title" in (
        found.discriminating
    )
    assert discrimination_on_runner("c2", "vitest", referenced, passed).reason is (
        R.ONLY_SETUP_FAILURES
    )


def test_an_unread_discrimination_blocks_the_increment_and_never_reads_as_unmet():
    """§24ci (a)'s cost, as the owner ruled it: a Campaign whose criterion runs only on a runner
    with no test-id reader accepts no criterion. Bug caught: the criterion accepted, or the
    increment rejected as if its squad had failed a criterion nobody could read."""
    unread = discrimination_on_runner("c1", None, _ALL_PASS, _ALL_PASS)

    acceptance = increment_acceptance((unread,), (), ())

    assert acceptance.verdict is IncrementVerdict.BLOCKED_UNVERIFIED
    assert (acceptance.unmet, acceptance.blocked) == (
        (),
        ("criterion c1: its runner names no test",),
    )


@pytest.mark.parametrize(
    ("address", "test_ids", "exit_code", "reading", "held"),
    [
        (None, "pytest", 0, _ALL_PASS, (Held.BLOCKED_UNVERIFIED, "the verifier bundle is missing")),
        ("b1", "pytest", None, None, (Held.BLOCKED_UNVERIFIED, "the bundle never executed")),
        ("b1", "pytest", 0, _ALL_PASS, (Held.HELD, "")),
        ("b1", "vitest", 1, _vitest("missing", 1),
         (Held.BROKEN, "src/__tests__/missing.test.js")),
        ("b1", "vitest", 0, read("vitest", " Tests  no tests\n", "", 0),
         (Held.BLOCKED_UNVERIFIED, "the runner ran none of its tests")),
        ("b1", "pytest", 2, read("pytest", "", "", 2),
         (Held.BLOCKED_UNVERIFIED, "its run is unread: pytest exited 2: the run didn't finish its tests")),
        ("b1", None, 0, None, (Held.BLOCKED_UNVERIFIED, NO_READER_EXIT_ZERO)),
        ("b1", None, 1, None, (Held.BROKEN, "its test file exited 1 (read whole: no test-id reader)")),
        ("b1", "pytest", 0, read("pytest", "1 passed, 2 skipped in 0.02s\n", "", 0),
         (Held.BLOCKED_UNVERIFIED,
          "2 of its 3 tests didn't run to a pass (skipped, or expected to fail)")),
        ("b1", "pytest", 0, read("pytest", "3 skipped in 0.01s\n", "", 0),
         (Held.BLOCKED_UNVERIFIED,
          "3 of its 3 tests didn't run to a pass (skipped, or expected to fail)")),
        ("b1", "vitest", 0, read("vitest", " Tests  1 passed | 1 skipped (2)\n", "", 0),
         (Held.BLOCKED_UNVERIFIED,
          "1 of its 2 tests didn't run to a pass (skipped, or expected to fail)")),
        ("b1", "pytest", 0, FindingsReading("pytest", 1, True, None, {}, 2),
         (Held.BLOCKED_UNVERIFIED, "its reading doesn't say how many of its tests passed")),
    ],
    ids=["no-bundle", "never-ran", "held", "a-file-that-no-longer-loads", "ran-no-test",
         "unreadable", "no-reader-exit-0", "no-reader-failed", "pytest-some-skipped",
         "pytest-all-skipped", "vitest-one-skipped", "a-reading-with-no-pass-count"],
)  # fmt: skip
def test_a_frozen_criterion_holds_on_a_products_runner_only_on_a_run_that_was_read(
    address, test_ids, exit_code, reading, held
):
    assert held_on_runner(address, test_ids, exit_code, reading) == held


@pytest.mark.parametrize(
    ("test_ids", "baseline", "candidate"),
    [
        ("pytest", _pytest("pytest-renamed-case-baseline.txt"),
         read("pytest", _out("pytest-renamed-case-candidate.txt"), "", 0)),
        ("vitest", _vitest("renamed-case-baseline", 1), _vitest("renamed-case-candidate", 0)),
    ],
    ids=["pytest", "vitest"],
)  # fmt: skip
def test_a_case_generated_from_the_product_and_renamed_by_the_change_never_ran(
    test_ids, baseline, candidate
):
    """#3089, on real runs of each runner: a criterion's test generated from the product's data
    (``parametrize`` over ``tally.rules()``, vitest's ``test.each``). The baseline's product has
    the rule ``cap``, which fails; the candidate's change renamed it ``limit``, which passes. One
    test ran on each side, so the counts agree and ``ran_every_test`` holds. Bug caught: ``cap``
    credited as discriminating for its absence among the candidate's failures, though it never
    ran on the candidate."""
    found = discrimination_on_runner("c1", test_ids, baseline, candidate)

    assert ran_every_test(candidate) and candidate.passing
    assert (found.met, found.reason, found.discriminating) == (False, R.NOT_RUN, ())


# =============================================================================
# #3169 (SIP-0109 §24fe): a module the change adds, absent on the baseline
# =============================================================================

_ADDS = ("shelf/unique.py",)
_COLLECTION_ERROR = read("pytest", _out("pytest-collection-error.txt"), "", 2)
_B = "tests/test_b.py::"
_SPEC = "tests/unique.spec.luau > distinct counts once"


def _vitest_passes(file: str, *names: str) -> FindingsReading:
    return read(
        "vitest",
        "".join(f" ✓ {file} > {n}\n" for n in names) + f"      Tests  {len(names)} passed ({len(names)})\n",
        "", 0,
    )  # fmt: skip


def _luau(counts: dict, classes: dict, passing: frozenset[str] | None = None) -> FindingsReading:
    return FindingsReading("luau", 1, True, None, counts, 1, classes, 0 if counts else 1, passing)


@pytest.mark.parametrize(
    ("test_ids", "baseline", "candidate", "adds", "met", "reason"),
    [
        ("pytest", _COLLECTION_ERROR, read("pytest", f"PASSED {_B}test_it\n1 passed in 0.1s\n", "", 0),
         _ADDS, True, R.ADDED_MODULE_ABSENT),
        ("vitest", _vitest("missing", 1),
         _vitest_passes("src/__tests__/missing.test.js", "paginates"), _ADDS, True,
         R.ADDED_MODULE_ABSENT),
        ("luau", _luau({f"ERROR {_SPEC}": 1}, {f"ERROR {_SPEC}": "setup"}),
         _luau({}, {}, frozenset({_SPEC})), _ADDS, True, R.ADDED_MODULE_ABSENT),
        # what it was before: no module the change adds
        ("pytest", _COLLECTION_ERROR, read("pytest", f"PASSED {_B}test_it\n1 passed in 0.1s\n", "", 0),
         (), False, R.ONLY_SETUP_FAILURES),
        # a failure whose class wasn't printed may be an assertion: never read as setup
        ("pytest", _pytest("pytest-classes-tb-no.txt"), _ALL_PASS, _ADDS, False,
         R.ONLY_SETUP_FAILURES),
        # two setup failures, both the added module's absence
        ("luau", _luau({f"ERROR {_SPEC}": 1, f"FAILED {_SPEC} 2": 1},
                       {f"ERROR {_SPEC}": "setup", f"FAILED {_SPEC} 2": "setup"}),
         _luau({}, {}, frozenset({_SPEC, f"{_SPEC} 2"})), _ADDS, True, R.ADDED_MODULE_ABSENT),
        ("pytest", _COLLECTION_ERROR,
         read("pytest", f"FAILED {_B}test_it - assert 2 == 1\n1 failed in 0.1s\n", "", 1),
         _ADDS, False, R.FAILS_ON_CANDIDATE),
        ("vitest", _vitest("missing", 1), read("vitest", " Tests  1 passed (1)\n", "", 0), _ADDS,
         False, R.NOT_RUN),
    ],
    ids=["pytest-a-file-that-cant-import", "vitest-a-suite-that-never-loaded", "luau-a-setup-tag",
         "pytest-the-change-adds-no-module", "pytest-a-class-unread", "luau-setup-only-twice",
         "pytest-fails-on-the-candidate", "vitest-the-candidate-names-no-pass"],
)  # fmt: skip
def test_a_module_the_change_adds_is_the_intended_reason_on_every_stack(
    test_ids, baseline, candidate, adds, met, reason
):
    """#3169: a criterion's test can't load on the baseline only because a module the approved
    footprint adds is absent there: met on pytest, vitest and Luau alike, read from the footprint
    and the trees and never from the test's text. Bugs caught:
    - a fifth per-stack idiom where one rule does: one stack's plain test still refused;
    - a setup failure read as discriminating when the change adds no module (#2602), or when a
      failure's class wasn't read and may be an assertion;
    - credit given on a candidate that failed, or that names no test it passed."""
    found = discrimination_on_runner("c1", test_ids, baseline, candidate, absent_added=adds)

    assert (found.met, found.reason) == (met, reason)
    if met:
        assert found.discriminating == tuple(sorted(candidate.passing or ()))
        assert "shelf/unique.py" in found.detail


class _Profile:
    """A derived profile whose one runner holds ``tests/**``."""

    @staticmethod
    def runner_for(path: str):
        return object() if path.startswith("tests/") else None


def test_what_the_change_adds_is_read_from_the_footprint_and_the_trees():
    """``absent_added_files``. Bugs caught: a file the baseline already holds, one outside the
    approved footprint, a criterion's own test file (the placed criterion files are in the
    footprint) or a placed page loader counted as a module the change adds; a removed file
    counted at all."""
    from squadops.campaigns.runner_acceptance import SandboxTree, absent_added_files

    accepted = SandboxTree({"shelf/__init__.py": b"", "shelf/books.py": b"x = 1\n"})
    candidate = SandboxTree(
        accepted.files,
        changes={
            "shelf/books.py": b"x = 2\n",
            "shelf/unique.py": b"def distinct(i): ...\n",
            "tests/test_unique.py": b"from shelf.unique import distinct\n",
            "src/pageLoader.js": b"export {}\n",
            "docs/notes.md": b"outside\n",
            "shelf/gone.py": None,
        },
    )

    found = absent_added_files(
        ("shelf/**", "tests/test_unique.py", "src/pageLoader.js", "shelf/gone.py"),
        accepted=accepted,
        candidate=candidate,
        profile=_Profile(),
        placed_support=("src/pageLoader.js",),
    )

    assert found == ("shelf/unique.py",)
    assert absent_added_files((), accepted=accepted, candidate=candidate, profile=_Profile()) == ()
