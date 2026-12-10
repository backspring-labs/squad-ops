"""#435 (1.5 A4) — failure-signature model + progress-aware termination.

The design-gate bindings these tests enforce: candidate presence alone can
never fire termination (89% of production deltas carry one — the M2→M3 gate
evaluation's finding), evidence text never alters a signature, and partial
reduction counts as progress. shk-4 is the canonical true positive.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from squadops.cycles.correction_signature import (
    MOVEMENT_EXPANSION,
    MOVEMENT_NEW,
    MOVEMENT_PROGRESS,
    MOVEMENT_REPEAT,
    MOVEMENT_SHIFTED,
    REPAIR_EMPTY_MARKER,
    REPAIR_REFUSED_MARKER,
    carried_failures,
    classify_movement,
    failure_signature,
    render_signature,
    repair_not_applied_in_round,
    retest_reduction_or_refusal,
    should_terminate_plan_defect,
)

pytestmark = [pytest.mark.domain_cycles]


def _evidence(checks: list[dict], **extra) -> dict:
    return {"validation_result": {"passed": False, "checks": checks}, **extra}


_TESTS_FAIL_ROW = {
    "check": "tests_pass",
    "passed": False,
    "status": "failed",
    "reason": "exit 1",
    "file": "backend/tests/test_integration.js",
}


class TestTheTerminalWithoutADecision:
    """SIP-0108 §10i item 3: only a lead's decision carries a structural candidate, so where a
    profile declares no ``decide`` step the rule is the carried failures alone."""

    def test_carried_failures_alone_terminate_when_no_decision_is_declared(self):
        """Bug this catches: keeping the candidate conjunct with no decision to supply one.
        Every candidate reads absent, the rule never fires, and a repeating failure spends the
        whole correction budget — the #1501 shape, on an arm that cannot even diagnose it."""
        previous = frozenset({("tests_pass", "suite", "case_a")})
        current = frozenset({("tests_pass", "suite", "case_a")})

        assert should_terminate_plan_defect(previous, current, None, None, decision_declared=False)

    def test_progress_still_stops_the_terminal_without_a_decision(self):
        """The first conjunct is untouched: a round that cleared a failure is progress, and
        progress is never a plan defect however the path was chosen."""
        previous = frozenset({("tests_pass", "suite", "case_a"), ("tests_pass", "suite", "b")})
        current = frozenset({("tests_pass", "suite", "case_c")})

        assert not should_terminate_plan_defect(
            previous, current, None, None, decision_declared=False
        )

    def test_a_declared_decision_still_requires_both_candidates(self):
        """The control: where a lead decides, the rule is unchanged — candidate presence is
        true of most deltas, so carried failures alone would terminate healthy chains."""
        previous = frozenset({("tests_pass", "suite", "case_a")})
        current = frozenset({("tests_pass", "suite", "case_a")})

        assert not should_terminate_plan_defect(previous, current, None, None)


class TestFailureSignature:
    def test_failing_rows_become_elements(self):
        sig = failure_signature(
            _evidence([_TESTS_FAIL_ROW, {"check": "non_stub_files", "passed": True}])
        )
        assert sig == frozenset({("tests_pass", "backend/tests/test_integration.js", "exit 1")})

    def test_evidence_text_never_alters_the_signature(self):
        # a re-described identical failure must still repeat: tracebacks,
        # snippets, and summaries are outside the signature by construction
        a = _evidence([_TESTS_FAIL_ROW], app_tracebacks=[{"check": "x", "traceback": "T1"}])
        b = _evidence(
            [dict(_TESTS_FAIL_ROW)],
            app_tracebacks=[{"check": "x", "traceback": "T2 wholly different"}],
        )
        assert failure_signature(a) == failure_signature(b)

    def test_infra_rounds_have_no_signature(self):
        # A3 owns infra routing; these rounds are invisible to convergence
        assert failure_signature(_evidence([_TESTS_FAIL_ROW], extraction_loss=True)) is None
        assert (
            failure_signature(
                _evidence([_TESTS_FAIL_ROW], emission_failure={"reason": "no_fenced_blocks"})
            )
            is None
        )

    def test_no_failing_rows_is_none(self):
        assert failure_signature(_evidence([{"check": "c", "passed": True}])) is None
        assert failure_signature({}) is None


class TestMovement:
    _S = frozenset({("a", "f1", "r"), ("b", "f2", "r")})

    def test_classes(self):
        assert classify_movement(None, self._S) == MOVEMENT_NEW
        assert classify_movement(self._S, frozenset(self._S)) == MOVEMENT_REPEAT
        assert classify_movement(self._S, frozenset({("a", "f1", "r")})) == MOVEMENT_PROGRESS
        assert classify_movement(self._S, self._S | {("c", "f3", "r")}) == MOVEMENT_EXPANSION
        assert (
            classify_movement(self._S, frozenset({("a", "f1", "r"), ("z", "f9", "r")}))
            == MOVEMENT_SHIFTED
        )


class TestTerminationRule:
    _SIG = frozenset({("tests_pass", "backend/tests/test_integration.js", "exit 1")})

    def test_shk4_shape_terminates(self):
        # the canonical true positive: identical signature, candidates both rounds
        assert should_terminate_plan_defect(
            self._SIG, frozenset(self._SIG), "tighten_acceptance", "tighten_acceptance"
        )

    @pytest.mark.parametrize(
        ("prev_cand", "curr_cand"),
        [
            ("none", "tighten_acceptance"),
            ("tighten_acceptance", "none"),
            ("none", "none"),
            (None, "add_task"),
        ],
    )
    def test_candidate_missing_on_either_side_never_fires(self, prev_cand, curr_cand):
        # the false-positive guard: candidates are pervasive; the signature
        # repeat does the selecting, the candidates only confirm
        assert not should_terminate_plan_defect(
            self._SIG, frozenset(self._SIG), prev_cand, curr_cand
        )

    @pytest.mark.parametrize("decision_declared", [True, False], ids=["decided", "no decide step"])
    def test_a_frozen_criteria_repeat_never_fires(self, decision_declared):
        """#3520. Bug caught: the frozen-criteria form honoured only where a decision is declared,
        so a profile with no ``decide`` step still ends a played failure after one repair on the
        carried failures alone."""
        assert not should_terminate_plan_defect(
            self._SIG,
            frozenset(self._SIG),
            "tighten_acceptance",
            "tighten_acceptance",
            decision_declared=decision_declared,
            criteria_frozen=True,
        )

    def test_first_round_never_fires(self):
        # the gate evaluation's false-positive population: single-round
        # candidate cycles that then converge
        assert not should_terminate_plan_defect(None, self._SIG, None, "tighten_acceptance")

    def test_progress_never_fires_and_expansion_now_does(self):
        """Partial reduction stays progress. Expansion was non-terminal by design until
        #1501: everything that failed still failing, plus more, cleared nothing, and 1.7.5
        React roll 3's round 1 was exactly that shape (7 failing, then those 7 and 2 more)."""
        smaller = frozenset({("tests_pass", "backend/tests/test_integration.js", "exit 1")})
        bigger = smaller | {("frontend_build", "", "failed")}
        assert not should_terminate_plan_defect(bigger, smaller, "add_task", "add_task")  # progress
        assert should_terminate_plan_defect(smaller, bigger, "add_task", "add_task")  # expansion

    def test_render_is_stable_and_sorted(self):
        sig = frozenset({("b", "f2", "r2"), ("a", "f1", "r1")})
        assert render_signature(sig) == ("a|f1|r1", "b|f2|r2")


def _t(*names: str) -> frozenset[tuple[str, str, str]]:
    return frozenset(
        ("tests_pass", "src/__tests__/runs.test.jsx", f"failed;test={n}") for n in names
    )


class TestCarriedFailures:
    """#1501: the stable core a round carried without progress, beside the exact repeat.

    Bug caught: a rule that fires on any overlap would terminate a converging chain the
    moment a repair fixed some failures and not all; a rule that needs equality misses a
    core that never moves while the failures around it churn, and the chain spends its
    whole budget (1.7.5 React roll 3: three rounds, 103 minutes)."""

    @pytest.mark.parametrize(
        ("previous", "current", "carried"),
        [
            (_t("a", "b"), _t("a", "b"), _t("a", "b")),  # exact repeat
            (_t("a", "b"), _t("a", "b", "c"), _t("a", "b")),  # expansion: nothing cleared
            (_t("a", "b", "c"), _t("a", "b", "d"), _t("a", "b")),  # churn, count held
            (_t("a", "b"), _t("a", "c", "d"), _t("a")),  # churn, count grew
        ],
    )
    def test_a_core_kept_without_reducing_the_count_is_carried(self, previous, current, carried):
        assert carried_failures(previous, current) == carried

    @pytest.mark.parametrize(
        ("previous", "current"),
        [
            (_t("a", "b", "c"), _t("a", "b")),  # progress: a strict subset
            (_t("a", "b", "c", "d"), _t("a", "e", "f")),  # net progress, even with a new break
            (_t("a", "b"), _t("c", "d")),  # disjoint: unrelated defects fixed in sequence
            (None, _t("a")),  # first round
            (_t("a"), None),  # an infra round has no signature
        ],
    )
    def test_progress_disjoint_and_missing_rounds_carry_nothing(self, previous, current):
        assert carried_failures(previous, current) == frozenset()


class TestSuiteHealthDiscriminator:
    """#878 (minimum): the runner's structured suite_broken verdict joins the
    tests_pass reason token. Roll 15 (run_783f50a2d564): round 0 = suite RAN,
    assertions failed; round 1 = "No test files found" (suite_broken=True) —
    two different defects collapsed into one `tests_pass||failed` element and
    the run was terminated as a false exact-repeat, one round before the #886
    own-artifact routing would have repaired the second failure.
    """

    def test_behavioral_vs_discovery_rounds_are_not_a_repeat(self):
        ran = _evidence([{**_TESTS_FAIL_ROW, "reason": "failed", "suite_broken": False}])
        broken = _evidence([{**_TESTS_FAIL_ROW, "reason": "failed", "suite_broken": True}])
        sig_ran, sig_broken = failure_signature(ran), failure_signature(broken)

        assert sig_ran != sig_broken
        # the roll-15 shape: candidates on both rounds must STILL not fire
        assert not should_terminate_plan_defect(
            sig_ran, sig_broken, "tighten_acceptance", "tighten_acceptance"
        )

    def test_same_health_repeat_still_terminates(self):
        """The shk-4 true positive is preserved: two suite-ran rounds with the
        same aggregate reason remain an exact repeat."""
        a = failure_signature(
            _evidence([{**_TESTS_FAIL_ROW, "reason": "failed", "suite_broken": False}])
        )
        b = failure_signature(
            _evidence([{**_TESTS_FAIL_ROW, "reason": "failed", "suite_broken": False}])
        )

        assert a == b
        assert should_terminate_plan_defect(a, b, "tighten_acceptance", "add_task")

    def test_legacy_rows_without_verdict_are_byte_identical(self):
        """Absent suite_broken (None / pre-#626 rows, non-suite checks) the
        element must not change — signatures recorded before this fix still
        compare correctly against ones recorded after."""
        sig = failure_signature(_evidence([_TESTS_FAIL_ROW]))

        assert sig == frozenset({("tests_pass", "backend/tests/test_integration.js", "exit 1")})


class TestFailingTestIdentity:
    """#878 (full) — a suite contributes one element per failing test.

    Without it, every suite failure is the same aggregate element, so two
    unrelated defects in consecutive rounds read as an exact repeat and the
    run is terminated as a plan defect while it is actually converging.
    """

    @staticmethod
    def _suite(identities: tuple[str, ...]) -> dict:
        return {
            "check": "tests_pass",
            "passed": False,
            "status": "failed",
            "reason": "failed",
            "suite_broken": False,
            "failing_tests": identities,
        }

    def test_two_unrelated_suite_failures_are_not_a_repeat(self):
        """SIP-0104 window roll 2 (run_6cb3563d3291), exactly as it happened.

        Round 0 failed on error-envelope assertions; round 1 on unfilled scaffold
        slots. Different defects, and the run was fixing them in sequence — but
        both rounds produced `tests_pass||failed;suite_health=ran` and the run
        died at round 1.
        """
        round0 = failure_signature(
            _evidence([self._suite(("__tests__/runs.test.ts::rejects a blank title",))])
        )
        round1 = failure_signature(
            _evidence(
                [self._suite(("__tests__/scaffold/vc-probe-api-runs.scaffold.test.ts::fill",))]
            )
        )

        assert classify_movement(round0, round1) != MOVEMENT_REPEAT
        assert not should_terminate_plan_defect(
            round0, round1, "tighten_acceptance", "tighten_acceptance"
        )

    def test_fixing_some_of_the_failures_is_progress(self):
        """The movement table was unreachable inside a suite before this: partial
        reduction is the signal that a repair is working, and the aggregate element
        could not express it."""
        before = failure_signature(_evidence([self._suite(("f.ts::a", "f.ts::b", "f.ts::c"))]))
        after = failure_signature(_evidence([self._suite(("f.ts::c",))]))

        assert classify_movement(before, after) == MOVEMENT_PROGRESS
        assert not should_terminate_plan_defect(before, after, "tighten_acceptance", "add_task")

    def test_the_same_failing_tests_still_repeat(self):
        """The true positive must survive: shk-4's three identical rounds against one
        unwinnable task are still an exact repeat, now on a stricter identity."""
        sig_a = failure_signature(_evidence([self._suite(("f.ts::a", "f.ts::b"))]))
        sig_b = failure_signature(_evidence([self._suite(("f.ts::b", "f.ts::a"))]))

        assert classify_movement(sig_a, sig_b) == MOVEMENT_REPEAT
        assert should_terminate_plan_defect(
            sig_a, sig_b, "tighten_acceptance", "tighten_acceptance"
        )

    def test_a_row_without_failing_tests_is_byte_identical_to_the_legacy_form(self):
        """pytest emits no machine report and every pre-#878 row lacks the field, so
        the fallback must not shift those signatures by even one character."""
        legacy = failure_signature(_evidence([_TESTS_FAIL_ROW]))
        with_empty = failure_signature(_evidence([{**_TESTS_FAIL_ROW, "failing_tests": ()}]))

        assert with_empty == legacy
        assert render_signature(legacy) == ("tests_pass|backend/tests/test_integration.js|exit 1",)

    def test_a_suite_level_death_is_identified_by_its_file(self):
        """A file that dies before any test runs has no test title. Identifying it by
        file is correct — the whole file is what failed — and keeps it distinct from
        an assertion failure inside the same file.
        """
        died = failure_signature(_evidence([self._suite(("__tests__/broken.test.ts",))]))
        asserted = failure_signature(
            _evidence([self._suite(("__tests__/broken.test.ts::renders",))])
        )

        assert classify_movement(died, asserted) != MOVEMENT_REPEAT
        assert render_signature(died) == (
            "tests_pass|__tests__/broken.test.ts|failed;suite_health=ran;test=",
        )


class TestNoMachineReportDiscriminators:
    """#761: what still collapsed after #626 and #878 closed the vitest half.

    The report #761 was filed from — `repeated_signature: ["tests_pass||failed"]`,
    shk-6 roll-4 — predates both. `suite_broken` and the per-test split fixed runners
    that emit a machine report; pytest emits none, so its whole suite still reduced to
    one element and any two consecutive failures read as an exact REPEAT. A4 then
    terminates a chain that was making progress.
    """

    @staticmethod
    def _row(**kw) -> dict:
        row = {"check": "tests_pass", "passed": False, "runner": "pytest", "suite_broken": False}
        row.update(kw)
        return row

    def _sig(self, **kw):
        return failure_signature(_evidence([self._row(**kw)]))

    @pytest.mark.parametrize(
        ("first", "second", "why"),
        [
            (1, 5, "test failures vs no tests collected — different defects entirely"),
            (1, 4, "test failures vs a usage error in the runner invocation"),
            (5, 2, "nothing collected vs execution interrupted"),
        ],
    )
    def test_two_exit_codes_are_two_signatures(self, first, second, why):
        """Bug caught: a repair that turns 'no tests collected' into real test failures
        is progress, and read as an exact repeat it terminates the run instead."""
        assert classify_movement(self._sig(exit_code=first), self._sig(exit_code=second)) == (
            MOVEMENT_SHIFTED
        ), why

    def test_the_same_exit_code_twice_is_still_an_exact_repeat(self):
        """The other direction, and the one that matters more: A4 exists to catch a
        stuck chain. Over-discrimination would mean it never fires and the run burns
        its whole correction budget — the expensive failure mode."""
        assert classify_movement(self._sig(exit_code=1), self._sig(exit_code=1)) == MOVEMENT_REPEAT

    def test_exit_zero_is_a_real_code_not_an_absent_one(self):
        """A truthiness guard drops `exit_code: 0`, and 0 on a FAILING row is a real
        state — a suite the runner reports as clean while the harness rejects it (a
        broken or empty suite). Collapsing it into "no exit code recorded" loses the
        discriminator on exactly the confusing case, and reads as the legacy form."""
        assert "exit=0" in render_signature(self._sig(exit_code=0, suite_broken=True))[0]
        assert classify_movement(self._sig(exit_code=0), self._sig(exit_code=1)) == (
            MOVEMENT_SHIFTED
        )

    def test_two_runners_never_collide(self):
        """A pytest failure and a vitest failure describe different suites. Sharing one
        `tests_pass||failed` element made them comparable, which they are not."""
        pytest_sig = self._sig(exit_code=1)
        vitest_sig = failure_signature(
            _evidence([self._row(runner="vitest", exit_code=1, suite_broken=False)])
        )
        assert classify_movement(pytest_sig, vitest_sig) == MOVEMENT_SHIFTED

    def test_an_app_error_round_is_distinct_from_an_assertion_failure_round(self):
        """The distinction no row field can make. `app_tracebacks` moves the round's
        derived category, so a round whose app blew up stops being byte-identical to a
        round whose assertions merely failed — both rendered `tests_pass||failed`."""
        plain = self._sig(exit_code=1)
        errored = failure_signature(
            _evidence([self._row(exit_code=1)], app_tracebacks=["Traceback: boom"])
        )
        assert "cat=app_error" in render_signature(errored)[0]
        # The ordinary category is the baseline and carries no token, so rows that
        # predate these fields keep their exact legacy rendering.
        assert "cat=" not in render_signature(plain)[0]
        assert classify_movement(plain, errored) == MOVEMENT_SHIFTED

    def test_the_category_is_constant_within_a_round_so_progress_still_reduces(self):
        """The risk of a round-level token: if it varied per element, a partial fix
        would stop being a strict subset and PROGRESS would become SHIFTED — silently
        re-arming the termination this test suite exists to keep selective."""
        both = failure_signature(
            _evidence(
                [
                    self._row(exit_code=1, failing_tests=("a.test.ts::x", "a.test.ts::y")),
                ]
            )
        )
        one = failure_signature(
            _evidence([self._row(exit_code=1, failing_tests=("a.test.ts::x",))])
        )
        assert one < both
        assert classify_movement(both, one) == MOVEMENT_PROGRESS

    def test_a_row_without_the_new_fields_still_yields_a_signature(self):
        """Legacy and non-suite rows carry none of `runner`/`exit_code`/`suite_broken`.
        They must still produce an element — a signature that silently became None
        would disable A4 for every pre-#626 shape."""
        sig = failure_signature(_evidence([{"check": "frontend_build", "passed": False}]))
        assert render_signature(sig) == ("frontend_build||failed",)


class TestRefusedRound:
    """#1129: a round whose patch was refused by patch verification applied nothing; the
    terminal must not read the next round's identical signature as "the repair did not
    help" — 1.6.5 FastAPI+React rolls 5 and 6 ended plan_defect after zero applied repairs."""

    @pytest.mark.parametrize(
        "entry",
        [
            f"correction attempt 0: {REPAIR_REFUSED_MARKER} (unresolved_imports) — main.py",
            # #1658: Han's roll 2 on deploy B′ — the repair hit the completion cap.
            f"correction attempt 0: {REPAIR_EMPTY_MARKER} (cap_exhausted) — nothing was "
            "applied, verified or retested",
        ],
        ids=["refused", "emitted-nothing"],
    )
    def test_the_executors_own_entries_are_recognised(self, entry):
        assert repair_not_applied_in_round([entry], 0) is True
        assert repair_not_applied_in_round([entry], 1) is False

    def test_a_retest_that_ran_and_failed_is_not_a_refusal(self):
        """The patch WAS applied and the suite still failed — that repeat is informative."""
        carry = ["correction attempt 0: repaired suite retest FAILED — 3 validation errors"]
        assert repair_not_applied_in_round(carry, 0) is False

    @pytest.mark.parametrize("carry", [None, [], ["correction attempt 00: something else"]])
    def test_absent_or_foreign_entries_never_match(self, carry):
        assert repair_not_applied_in_round(carry, 0) is False


def _suite(*titles: str, broken: bool | None = False, file: str = "tests/test_api.py") -> dict:
    """A failing ``tests_pass`` row as the runner writes it. An empty title is a file that never
    loaded: the runner names the file and no test."""
    return {
        "check": "tests_pass",
        "passed": False,
        "executed": True,
        "exit_code": 2 if broken else 1,
        "runner": "pytest",
        "suite_broken": broken,
        "failing_tests": [f"{file}::{t}" if t else file for t in titles],
    }


def _suite_row(identities: list[str], broken: bool | None = False, exit_code: int = 1) -> dict:
    """One run's ``tests_pass`` row with the runner's own identities: ``file::title`` per failing
    test, and a bare ``file`` for one that never loaded."""
    return {
        "check": "tests_pass",
        "passed": False,
        "executed": True,
        "exit_code": exit_code,
        "runner": "pytest",
        "suite_broken": broken,
        "failing_tests": identities,
    }


_TYPED_X = {"check": "acceptance:x", "status": "failed", "passed": False, "reason": "m"}


def _app_error(evidence: dict) -> dict:
    """The round's category made an application error, as ``build_failure_evidence`` hoists a
    row's traceback (#687)."""
    return {**evidence, "app_tracebacks": [{"check": "tests_pass", "traceback": "Traceback ..."}]}


_REPLAYS = Path(__file__).parents[2] / "fixtures" / "roll_replays" / "2306-red-retests.json"


class TestRetestProgress:
    """#2306: a red retest is judged by the tests that fail on each side, with the row's facts
    judged apart, by their direction. ``failure_signature`` folds the facts into every test's
    element, so a repair that cleared the app's error read as a shift and was discarded."""

    def _judge(self, round_evidence, retest_evidence, evaluated=("tests_pass",), probes=()):
        return retest_reduction_or_refusal(
            round_evidence, retest_evidence, frozenset(evaluated), frozenset(probes)
        )

    @pytest.mark.parametrize(
        "round_evidence, retest_evidence, cleared, unmasked, improved",
        [
            # be3caea2's shape: the same tests fail once the app stops erroring.
            (
                _app_error(_evidence([_suite("a", "b", "c")])),
                _evidence([_suite("a", "b")]),
                1,
                0,
                ("category:app_error->executed_and_failed",),
            ),
            # b56f8bff's shape: the same test, its suite now running.
            (
                _evidence([_suite("a", broken=True)]),
                _evidence([_suite("a")]),
                0,
                0,
                ("suite:tests_pass",),
            ),
            # 56d6ead9's shape: the file never loaded, and now its tests run and fail.
            (
                _evidence([_suite("", broken=True)]),
                _evidence([_suite("a", "b", "c")]),
                1,
                3,
                ("suite:tests_pass",),
            ),
        ],
        ids=["app-error-cleared", "suite-runs-again", "file-loads-and-its-tests-fail"],
    )
    def test_progress_the_row_facts_hid_is_kept(
        self, round_evidence, retest_evidence, cleared, unmasked, improved
    ):
        reduction, why = self._judge(round_evidence, retest_evidence)
        assert why == ""
        assert (len(reduction.cleared), len(reduction.unmasked), reduction.improved) == (
            cleared,
            unmasked,
            improved,
        )

    @pytest.mark.parametrize(
        "round_evidence, retest_evidence, evaluated, why",
        [
            # A test the round ran, now failing, is one the repair broke (6492fa2d r1).
            (_evidence([_suite("a", "b")]), _evidence([_suite("a", "c")]), (), "regressed=1"),
            # A file that never loaded excuses its own tests only. One run, as the runner writes
            # it: test_x.py didn't load and test_api.py's ``a`` failed. A new failure in
            # test_api.py, which loaded, is one the repair broke.
            (
                _evidence([_suite_row(["tests/test_x.py", "tests/test_api.py::a"], broken=True)]),
                _evidence(
                    [
                        _suite_row(
                            ["tests/test_x.py::x", "tests/test_api.py::a", "tests/test_api.py::b"]
                        )
                    ]
                ),
                (),
                "regressed=1",
            ),
            # Not built (§12e): a pytest session a collection error interrupted ran no test at
            # all, but the round records only the file that failed to collect, so a new failure
            # in another file still reads as one the repair broke.
            (
                _evidence([_suite_row(["tests/test_a.py"], broken=True)]),
                _evidence([_suite_row(["tests/test_a.py::x", "tests/test_b.py::y"])]),
                (),
                "regressed=1",
            ),
            (_evidence([_suite("a", "b")]), _evidence([_suite("a", "b")]), (), "no_progress"),
            # Fewer failures, but the app now errors, or the suite no longer runs.
            (
                _evidence([_suite("a", "b")]),
                _app_error(_evidence([_suite("a")])),
                (),
                "worse=category:executed_and_failed->app_error",
            ),
            (
                _evidence([_suite("a", "b")]),
                _evidence([_suite("a", broken=True)]),
                (),
                "worse=suite:tests_pass",
            ),
            # The two suite verdicts the runner can't settle are never read as better.
            (
                _evidence([_suite("a", "b")]),
                _evidence([_suite("a", broken=None)]),
                (),
                "worse=suite:tests_pass",
            ),
            # A suite that couldn't run, now ambiguous: nothing says it got better.
            (
                _evidence([_suite("", broken=True), _TYPED_X]),
                _evidence([_suite("", broken=None)]),
                ("acceptance:x",),
                "worse=suite:tests_pass",
            ),
            # The same verdict under another exit code: nothing says which way it went.
            (
                _evidence([_suite_row(["t.py::a", "t.py::b"], broken=None, exit_code=4)]),
                _evidence([_suite_row(["t.py::a"], broken=None, exit_code=3)]),
                (),
                "worse=suite:tests_pass",
            ),
            # A typed check failing for a new reason may be one the repair broke (§12d).
            (
                _evidence(
                    [_suite("a", "b"), {"check": "acceptance:x", "passed": False, "reason": "m"}]
                ),
                _evidence([_suite("a"), {"check": "acceptance:x", "passed": False, "reason": "n"}]),
                ("acceptance:x",),
                "added=acceptance:x",
            ),
            # The retest never looked at a typed check the round failed.
            (
                _evidence(
                    [_suite("a", "b"), {"check": "acceptance:x", "passed": False, "reason": "m"}]
                ),
                _evidence([_suite("a")]),
                (),
                "unevaluated=acceptance:x",
            ),
        ],
        ids=[
            "a-test-the-round-ran-now-fails",
            "unmasking-is-per-file",
            "an-interrupted-session-is-not-read-as-unrun",
            "repeat",
            "the-app-now-errors",
            "the-suite-no-longer-runs",
            "an-ambiguous-suite-verdict",
            "broken-to-ambiguous",
            "the-exit-code-moved",
            "a-typed-check-fails-a-new-way",
            "unevaluated",
        ],
    )
    def test_a_retest_that_broke_something_or_moved_nothing_is_refused(
        self, round_evidence, retest_evidence, evaluated, why
    ):
        reduction, refusal = self._judge(
            round_evidence, retest_evidence, evaluated=("tests_pass", *evaluated)
        )
        assert (reduction, refusal) == (None, why)

    def test_an_ambiguous_suite_that_now_runs_is_neither_better_nor_worse(self):
        """Exit 4 (an app-import failure, ambiguous) then a run whose suite ran: not refused as
        worse, and not credited as an improvement either, so it is kept only on what cleared."""
        round_evidence = _evidence([_suite_row(["t.py::a", "t.py::b"], broken=None, exit_code=4)])
        reduction, why = self._judge(round_evidence, _evidence([_suite("a", file="t.py")]))
        assert (why, reduction.improved, len(reduction.cleared)) == ("", (), 1)
        reduction, why = self._judge(round_evidence, _evidence([_suite("a", "b", file="t.py")]))
        assert (reduction, why) == (None, "no_progress")

    @pytest.mark.parametrize(
        "verified, why",
        [
            ({"b.py"}, ""),
            ({"a.py"}, "unevaluated=acceptance:x"),
            ({"a.py", "b.py"}, ""),
            (set(), "unevaluated=acceptance:x"),
        ],
        ids=["its-criterion", "another-file", "both", "none"],
    )
    def test_a_typed_failure_is_evaluated_by_its_own_criterion(self, verified, why):
        """Bug caught (#2306's second reader): verification credited by the check alone counted a
        criterion it skipped. A round failing ``x`` on b.py is evaluated only by a verified
        ``x`` on b.py; ``x`` passing on a.py says nothing about it."""
        from squadops.cycles.correction_signature import criterion_identity

        row = {**_TYPED_X, "params": {"file": "b.py"}}
        criteria = frozenset(criterion_identity("acceptance:x", {"file": f}) for f in verified)
        reduction, refusal = retest_reduction_or_refusal(
            _evidence([_suite("a", "b"), row]),
            _evidence([_suite("a")]),
            frozenset({"tests_pass"}),
            verified_criteria=criteria,
        )
        assert refusal == why
        assert (reduction is not None) == (why == "")

    @pytest.mark.parametrize("order", [1, -1], ids=["ran-first", "ambiguous-first"])
    def test_two_rows_of_one_suite_merge_to_the_worse_verdict_in_either_order(self, order):
        """Bug caught: the merge kept the first row's verdict unless a later one was broken, so
        a round whose rows ran and were ambiguous read as ran in one order. Its retest, ambiguous
        with one test cleared, then read as a suite that stopped running, and was refused."""
        rows = [_suite("a"), _suite("b", broken=None)][::order]
        reduction, why = self._judge(_evidence(rows), _evidence([_suite("a", broken=None)]))
        assert why == ""
        assert sorted(reduction.cleared) == [("tests_pass", "tests/test_api.py", "b")]

    def test_a_side_with_no_product_failure_is_never_compared(self):
        reduction, why = self._judge(_evidence([_suite("a")]), _evidence([]))
        assert (reduction, why) == (None, "no_signature")

    def test_the_stored_red_retests_get_the_verdicts_the_pre_registration_names(self):
        """Bug caught: a rule change that silently moves a verdict on the evidence #2306 read.
        The 18 red retests of the 19 plan-defect runs (2026-09-14 to 10-22) whose rows could be
        rebuilt from the stored reports and logs, free text replaced by labels, plus two
        alternative readings where a probe outcome wasn't logged. Main's rule before #2306
        reproduced every one of the replay's own verdicts on these rows (``main_verdict``); this
        rule keeps four more and refuses no repair main kept."""
        cases = json.loads(_REPLAYS.read_text())
        verdicts = {}
        for case in cases:
            reduction, why = self._judge(
                case_evidence(case["round"]),
                case_evidence(case["retest"]),
                evaluated=case["evaluated"],
                probes=case["probe_ids"],
            )
            verdicts[case["case"]] = "kept" if reduction is not None else why
        assert verdicts == {case["case"]: case["verdict"] for case in cases}
        newly_kept = sorted(
            c["case"] for c in cases if c["verdict"] == "kept" and c["main_verdict"] != "kept"
        )
        assert newly_kept == ["56d6ead9 r0", "a1e8f6da r1", "b56f8bff r0", "be3caea2 r0"]
        assert not [c for c in cases if c["main_verdict"] == "kept" and c["verdict"] != "kept"]


def case_evidence(rows: list[dict]) -> dict:
    """A replayed side's rows as ``build_failure_evidence`` assembles them (#687)."""
    evidence = _evidence(rows)
    tracebacks = [
        {"check": row["check"], "traceback": row["app_traceback"]}
        for row in rows
        if row.get("app_traceback")
    ]
    return {**evidence, "app_tracebacks": tracebacks} if tracebacks else evidence
