"""The fault-injection hook — the instrument three lines carried as plan text (#1251).

Each test names the failure it catches. The one that matters most is
``test_every_declared_fault_is_reachable_from_a_wired_seam``: a fault whose seam does not
call the injector produces a *green diagnostic*, a cycle that reads as evidence the loop
handled a fault which never happened. That is the failure mode 1.7.1's R7 diagnostic
already had once, in the other direction (#1256).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from squadops.capabilities.handlers.fault_injection import (
    DECLARATION_KEY,
    FAULTS,
    INJECTED_TASKS,
    LUAU_CLIENT_THROW,
    RUN_MARK_UNSET,
    RUNTIME_SEAMS,
    FaultScope,
    UnknownFault,
    UnreachableFault,
    _luau_rule_number_changed,
    _luau_text_drops_a_word,
    bound_cycle_faults,
    declared_faults,
    held_through_pass,
    inject,
    run_mark,
    validate_declaration,
)

pytestmark = [pytest.mark.domain_capabilities]

_SRC = Path(__file__).resolve().parents[3] / "src" / "squadops"

_SUITE = """I'll author the suite now.

```jsx:frontend/src/__tests__/runs.test.jsx
import userEvent from '@testing-library/user-event'
test('creates a run', async () => {})
```
"""


def _inject(content, task_id, faults, **kwargs):
    return inject(
        content,
        handler_name="qa_test_handler",
        task_id=task_id,
        resolved_config={DECLARATION_KEY: faults},
        **kwargs,
    )


class TestTheFaultOnlyFiresWhereItIsDeclared:
    def test_a_cycle_declaring_nothing_gets_its_emission_back_unchanged(self):
        """The whole point: this runs on every emission of every ordinary cycle."""
        assert (
            inject(
                _SUITE,
                handler_name="qa_test_handler",
                task_id="task-run_x-m006-qa.test",
                resolved_config={},
            )
            is _SUITE
        )

    def test_a_fault_declared_for_another_task_leaves_this_emission_alone(self):
        assert _inject(_SUITE, "task-run_x-m000-development.develop", ["qa_suite_absent"]) == _SUITE

    def test_a_non_string_emission_is_returned_as_is_rather_than_transformed(self):
        assert _inject(None, "task-run_x-m006-qa.test", ["qa_suite_absent"]) is None


class TestAppliedOnceWithoutState:
    """The fault must not fire on the retry, or the loop can never be seen recovering —
    and 'once' must be read off the inputs, because the container remembers nothing across
    tasks and a per-process set would make a diagnostic's result depend on scheduling."""

    def test_a_first_attempt_takes_the_fault(self):
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_absent"])
        assert "```" not in out

    def test_the_retry_after_an_emission_failure_runs_clean(self):
        """For a FIRST_ATTEMPT fault. (This used ``qa_suite_absent`` until #1310 widened
        that fault's scope to every emission attempt — its retry case is in
        ``TestTheScopeOfOnce``.)"""
        out = _inject(
            _SUITE,
            "task-run_x-m006-qa.test",
            ["qa_suite_at_path_prefix"],
            inputs={"emission_retry_feedback": {"reason": "no_fenced_blocks"}},
        )
        assert out == _SUITE

    def test_the_first_repair_round_takes_the_fault_and_the_second_does_not(self):
        first = _inject(_SUITE, "repair-run_x-00-qa.test_repair", ["repair_prose_only"])
        second = _inject(_SUITE, "repair-run_x-01-qa.test_repair", ["repair_prose_only"])
        assert "```" not in first
        assert second == _SUITE

    def test_the_application_is_logged_loudly_enough_to_never_be_missed(self, caplog):
        with caplog.at_level("WARNING"):
            _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_absent"])
        record = next(r for r in caplog.records if "fault_injection: APPLIED" in r.message)
        assert record.levelname == "WARNING"
        assert "DIAGNOSTIC" in record.getMessage()
        assert "qa_suite_absent" in record.getMessage()


class TestTheTransformsReproduceTheShapesTheyName:
    def test_the_contentless_shape_keeps_the_models_own_preamble(self):
        """#1268's shape is a sentence of intent, not empty output — a transform that
        substituted prose of ours would hand the handler an emission no roll produced."""
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_absent"])
        assert out == "I'll author the suite now."

    def test_an_emission_that_is_nothing_but_a_fence_still_yields_a_sentence(self):
        out = _inject("```jsx:a.jsx\nx\n```\n", "task-run_x-m006-qa.test", ["qa_suite_absent"])
        assert out and "```" not in out

    def test_the_path_prefix_shape_addresses_the_fence_under_a_literal_path_segment(self):
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_at_path_prefix"])
        assert "```jsx:path/frontend/src/__tests__/runs.test.jsx" in out
        assert "test('creates a run'" in out, "only the address changes, never the body"

    def test_an_unaddressed_fence_is_left_alone_by_the_path_prefix_shape(self):
        """A bare fence addresses no file, so prefixing it would invent an address the
        model never gave — and the readout that reads `path/` would then be reading us."""
        content = "here:\n```\nplain\n```\n"
        assert _inject(content, "task-run_x-m006-qa.test", ["qa_suite_at_path_prefix"]) == content

    def test_the_own_frame_shape_is_roll_4s_one_line_import_edit(self):
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_own_frame_failure"])
        assert "import userEvent from '@testing-library/react'" in out
        assert "@testing-library/user-event" not in out

    def test_an_emission_with_no_such_import_is_left_unchanged_rather_than_mangled(self):
        """Reported as applied-but-unchanged rather than silently mangling an emission it
        cannot break: the diagnostic's record then shows the fault did not bite."""
        content = "```py:backend/tests/test_runs.py\ndef test_x(): pass\n```\n"
        out = _inject(content, "task-run_x-m006-qa.test", ["qa_suite_own_frame_failure"])
        assert out == content


class TestTheDeclarationIsRefusedRatherThanIgnored:
    def test_an_unknown_fault_name_is_refused_and_the_known_ones_are_listed(self):
        with pytest.raises(UnknownFault) as exc:
            validate_declaration({DECLARATION_KEY: ["qa_suite_absent", "no_such_fault"]})
        assert "no_such_fault" in str(exc.value)
        assert "qa_suite_absent" in str(exc.value)

    def test_a_fault_whose_seam_is_unwired_is_refused_at_declaration_time(self, monkeypatch):
        """The failure this exists for: a fault that can never fire produces a green
        diagnostic, which reads as the loop handling a fault that never happened."""
        from squadops.capabilities.handlers import fault_injection as fi

        monkeypatch.setattr(fi, "INJECTED_TASKS", frozenset({"development.develop"}))
        with pytest.raises(UnreachableFault) as exc:
            fi.validate_declaration({DECLARATION_KEY: ["qa_suite_absent"]})
        assert "qa.test" in str(exc.value)

    def test_a_valid_declaration_returns_its_names_in_order(self):
        assert validate_declaration(
            {DECLARATION_KEY: ["repair_prose_only", "qa_suite_absent"]}
        ) == ("repair_prose_only", "qa_suite_absent")

    def test_a_single_name_is_accepted_as_well_as_a_list(self):
        assert declared_faults({DECLARATION_KEY: "qa_suite_absent"}) == ("qa_suite_absent",)

    def test_no_declaration_at_all_is_not_an_error(self):
        assert validate_declaration(None) == ()
        assert validate_declaration({}) == ()


def _wires_the_fault(path: Path) -> bool:
    """Does this module ask the shared LLM sequence to apply a declared fault?

    #929 moved the injector call itself into ``_CycleTaskHandler._llm_call``, so
    "calls ``inject()``" now describes exactly one file and says nothing about which
    capabilities are reachable. The wiring a handler still owns is the argument:
    ``apply_fault=True`` at its own call site. Read from the tree rather than as a
    word, so a comment or docstring mentioning it is not mistaken for a seam.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(node, ast.Call)
        and any(
            kw.arg == "apply_fault"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value is True
            for kw in node.keywords
        )
        for node in ast.walk(tree)
    )


def test_every_declared_fault_is_reachable_from_a_wired_seam():
    """Every task in ``INJECTED_TASKS`` has a handler seam that actually calls the injector.

    `INJECTED_TASKS` is what turns an unwired fault into a create-time refusal, so a stale
    entry in it would restore the silent no-op it exists to prevent — the declaration would
    validate and the fault would never fire.

    After #929 the seam is one shared method and the per-handler wiring is the
    ``apply_fault=True`` argument. That is a *narrower* thing to get wrong than a
    forgotten ``inject()`` call — and a quieter one, since the four other steps of the
    sequence still run, so a handler that lost the flag looks entirely healthy.
    """
    wired = [
        path
        for path in (_SRC / "capabilities" / "handlers").rglob("*.py")
        if _wires_the_fault(path)
    ]
    assert wired, "no handler asks for fault injection — every declaration is a no-op"

    from squadops.tasks.task_types import TaskType

    capabilities: set[str] = set()
    for path in wired:
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("_task_type = "):
                declared = stripped.split("=", 1)[1].strip().strip("\"'")
                # #559: handlers declare the member, not the string.
                if declared.startswith("TaskType."):
                    declared = TaskType[declared.removeprefix("TaskType.")].value
                capabilities.add(declared)
    # cycle/base.py is the shared seam for every _CycleTaskHandler subclass, so a
    # capability declared in a module that inherits it is wired too.
    from squadops.capabilities.handlers.impl import repair_handlers

    capabilities |= {
        getattr(obj, "_task_type")
        for obj in vars(repair_handlers).values()
        if isinstance(obj, type) and getattr(obj, "_task_type", None)
    }
    missing = sorted(INJECTED_TASKS - capabilities)
    assert not missing, (
        f"INJECTED_TASKS claims {missing} are wired, but no handler module passing "
        "apply_fault=True declares them — a fault for those tasks would validate and "
        "never fire"
    )


def test_every_fault_names_the_roll_it_came_from_and_the_prediction_it_exercises():
    """A fault with no provenance is a synthetic defect dressed as a real one. The record
    of a diagnostic cites `found_in`; the pre-registration cites `exercises`."""
    for name, fault in FAULTS.items():
        assert fault.found_in.strip(), f"{name} names no roll"
        assert "#" in fault.found_in, f"{name}'s provenance cites no issue"
        assert fault.exercises.strip(), f"{name} names no prediction"
        # #2279: a runtime seam's wiring is held by the test that enters at it
        # (test_increment_gate_wiring.py), as an agent seam's is by the one below.
        assert fault.task in INJECTED_TASKS | RUNTIME_SEAMS, f"{name} targets an unwired task"


class TestTheFaultReachesTheHandlerTheLiveCycleCalls:
    """Wiring, not transform: entered at ``handle()`` — the call the executor makes.

    A transform test proves the transform. What has to be true for a diagnostic to be
    worth running is that a fault declared on the cycle actually changes what the handler
    banks, and the paired control is the same call with the declaration removed.
    """

    def _context(self, task_id, emission):
        from unittest.mock import AsyncMock, MagicMock

        from squadops.llm.models import ChatMessage

        ctx = MagicMock()
        ctx.task_id = task_id
        chat = AsyncMock(return_value=ChatMessage(role="assistant", content=emission))
        ctx.ports.llm.chat = chat
        ctx.ports.llm.chat_stream_with_usage = chat
        assembled = MagicMock()
        assembled.content = "system prompt"
        ctx.ports.prompt_service.get_system_prompt = MagicMock(return_value=assembled)
        ctx.ports.request_renderer = None
        ctx.ports.llm_observability = None
        ctx.correlation_context = None
        return ctx

    async def _repair(self, declaration):
        from squadops.capabilities.handlers.impl.repair_handlers import QATestRepairHandler

        emission = (
            "Here is the repaired suite.\n\n"
            "```python:backend/tests/test_runs.py\n"
            "def test_ok(client):\n    assert True\n"
            "```\n"
        )
        handler = QATestRepairHandler()
        inputs = {"prd": "a prd", "resolved_config": dict(declaration)}
        result = await handler.handle(
            self._context("repair-run_x-00-qa.test_repair", emission), inputs
        )
        return [a["name"] for a in (result.outputs or {}).get("artifacts", [])]

    async def test_without_a_declaration_the_repair_banks_the_suite_it_emitted(self):
        assert "backend/tests/test_runs.py" in await self._repair({})

    async def test_with_the_declaration_the_same_emission_reaches_the_handler_prose_only(self):
        """The #1273 shape, produced on demand: the repair emits intent and no file, so the
        loop must refund the round rather than verify it."""
        names = await self._repair({DECLARATION_KEY: ["repair_prose_only"]})
        assert "backend/tests/test_runs.py" not in names


class TestTheBuilderFaultsSplitAtTheEmissionRetry:
    """#1506, entered at ``BuilderAssembleHandler.handle`` — the call the executor makes on the
    builder's emission retry, carrying #566's marker (register entry 28). Since #1372 that
    retry recovers a contentless first attempt, so the first-attempt fault can watch only R1.
    F1 needs the retry faulted too, or the builder never reaches correction.

    Bug caught: an F1 variant whose scope rule reads the retry as a first attempt's re-take —
    the retry runs clean, the builder succeeds, and the F1 diagnostic reads NO forever, which
    is exactly how 1.7.5's diagnostic went unreachable."""

    _GOOD = "```dockerfile:Dockerfile\nFROM python:3.12-slim\nCOPY . .\n```\n"
    _RETRY = {"emission_retry_feedback": {"signature": "contentless"}, "prior_attempts": 1}

    async def _retry(self, fault):
        from unittest.mock import AsyncMock, MagicMock

        from squadops.capabilities.handlers.cycle_tasks import BuilderAssembleHandler
        from squadops.llm.models import ChatMessage

        ctx = MagicMock()
        ctx.task_id = "task-run_x-m005-builder.assemble"
        chat = AsyncMock(return_value=ChatMessage(role="assistant", content=self._GOOD))
        ctx.ports.llm.chat = chat
        ctx.ports.llm.chat_stream_with_usage = chat
        ctx.ports.llm.default_model = "test-model"
        assembled = MagicMock()
        assembled.content = "You are a builder agent."
        ctx.ports.prompt_service.get_system_prompt = MagicMock(return_value=assembled)
        ctx.ports.request_renderer = None
        ctx.ports.llm_observability = None
        ctx.correlation_context = None
        inputs = {
            "prd": "a prd",
            "resolved_config": {"build_profile": "python_cli_builder", DECLARATION_KEY: [fault]},
            "artifact_contents": {"my_app/main.py": "def main():\n    pass\n"},
            **self._RETRY,
        }
        return await BuilderAssembleHandler().handle(ctx, inputs)

    async def test_the_all_attempts_variant_faults_the_retry_so_the_builder_fails_on(self):
        result = await self._retry("builder_emission_contentless_all_attempts")
        assert result.success is False
        assert "emission_failure" in result.outputs

    async def test_the_first_attempt_fault_lets_the_retry_recover(self):
        result = await self._retry("builder_emission_contentless")
        assert "emission_failure" not in (result.outputs or {})
        assert "Dockerfile" in [a["name"] for a in result.outputs["artifacts"]]


class TestTheDeclarationSurvivesTheWireItArrivesOn:
    """#1298: `execution_overrides` reaches a cycle through `cycles create --set k=v`, whose
    values are strings with no coercion. A declaration of two faults has no other way to
    arrive, so a comma-separated string is the list — without it the chained diagnostic
    could not be launched at all."""

    def test_two_faults_arrive_as_one_comma_string(self):
        assert declared_faults(
            {DECLARATION_KEY: "qa_suite_own_frame_failure,repair_prose_only"}
        ) == ("qa_suite_own_frame_failure", "repair_prose_only")

    def test_the_comma_form_validates_the_same_as_a_list(self):
        comma = validate_declaration({DECLARATION_KEY: "qa_suite_absent,repair_prose_only"})
        listed = validate_declaration({DECLARATION_KEY: ["qa_suite_absent", "repair_prose_only"]})
        assert comma == listed

    def test_surrounding_whitespace_is_not_part_of_a_name(self):
        assert declared_faults({DECLARATION_KEY: " qa_suite_absent , repair_prose_only "}) == (
            "qa_suite_absent",
            "repair_prose_only",
        )

    def test_an_empty_segment_is_dropped_rather_than_becoming_a_nameless_fault(self):
        """A trailing comma is a typo, not a declaration of nothing — and an empty name
        would be refused as unknown, failing the cycle for the wrong reason."""
        assert declared_faults({DECLARATION_KEY: "qa_suite_absent,"}) == ("qa_suite_absent",)
        assert declared_faults({DECLARATION_KEY: ","}) == ()

    def test_a_single_name_still_arrives_whole(self):
        assert declared_faults({DECLARATION_KEY: "qa_suite_absent"}) == ("qa_suite_absent",)


class TestThePythonFaultSurvivesTheEmissionSeamAndDiesAtItsOwnFrame:
    """#1352: the pytest shape must pass the emission seam's static checks — a name the
    module never binds is exactly what ``undefined_names`` (#689) refuses, and the handler's
    self-eval then removed the fault before the suite ever ran (``cyc_375bdea6e140``) — and
    it must still fail at the suite's own frame with a shape ``_OWN_FRAME_SHAPES["pytest"]``
    declares. Both halves, or the fault reaches no seam and the record says so."""

    _SUITE = "```python:tests/test_runs.py\ndef test_creates_a_run():\n    assert True\n```\n"

    def _injected_module(self) -> str:
        out = _inject(self._SUITE, "task-run_x-m004-qa.test", ["qa_suite_own_frame_failure"])
        assert out != self._SUITE, "the fault did not bite the pytest suite"
        return out.split("```python:tests/test_runs.py\n", 1)[1].split("```", 1)[0]

    async def test_the_injected_suite_passes_the_undefined_names_check_the_seam_runs(
        self, tmp_path
    ):
        """Bug caught: the NameError shape. The framework's own check, on the injected file."""
        from squadops.cycles.acceptance_checks import UndefinedNamesCheck

        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_runs.py").write_text(self._injected_module())
        outcome = await UndefinedNamesCheck().evaluate({"file": "tests/test_runs.py"}, tmp_path)
        assert outcome.status == "passed", outcome
        # The paired control — the shape this replaced — is exactly what the check refuses.
        (tmp_path / "tests" / "test_runs.py").write_text(
            "def test_creates_a_run():\n    __squadops_injected_fault__()\n"
        )
        refused = await UndefinedNamesCheck().evaluate({"file": "tests/test_runs.py"}, tmp_path)
        assert refused.status == "failed"
        assert "__squadops_injected_fault__" in refused.reason

    def test_the_injected_case_raises_the_declared_own_frame_shape_at_its_own_frame(self, tmp_path):
        """Bug caught: a static-clean fault that dies in a callee's frame, or in a shape the
        runner does not declare — routed to the dev chain, L7 unexercised again."""
        import traceback

        from squadops.capabilities.handlers.test_runner import suite_defects

        path = tmp_path / "test_runs.py"
        path.write_text(self._injected_module())
        namespace: dict = {}
        exec(compile(path.read_text(), str(path), "exec"), namespace)  # noqa: S102
        with pytest.raises(TypeError) as excinfo:
            namespace["test_creates_a_run"]()
        innermost = traceback.extract_tb(excinfo.value.__traceback__)[-1]
        assert innermost.filename == str(path)
        assert "__squadops_injected_fault__" in str(excinfo.value)
        row = {
            "file": str(path),
            "title": "creates a run",
            "exception": "TypeError",
            "messages": [str(excinfo.value)],
            "frames": [{"file": str(path), "line": innermost.lineno}],
        }
        assert len(suite_defects([row], [], "pytest")) == 1


def test_the_drivers_fault_normaliser_agrees_with_the_frameworks():
    """The driver keeps its own copy on purpose — it must refuse a counting roll even
    against a deploy whose framework predates this module (`driver:76-78`) — so the two are
    held to each other here. A divergence would mean the driver's refusal and the agent's
    application disagree about what was declared, which is how a diagnostic reports a fault
    it did not run.
    """
    import sys

    sys.path.insert(0, str(_SRC.parents[1] / "scripts" / "dev"))
    from verification_set_driver import declared_fault_names

    cases = [
        None,
        {},
        {DECLARATION_KEY: ""},
        {DECLARATION_KEY: "qa_suite_absent"},
        {DECLARATION_KEY: "qa_suite_absent,repair_prose_only"},
        {DECLARATION_KEY: " qa_suite_absent , repair_prose_only "},
        {DECLARATION_KEY: "qa_suite_absent,"},
        {DECLARATION_KEY: ","},
        {DECLARATION_KEY: ["qa_suite_absent", "repair_prose_only"]},
        {DECLARATION_KEY: ("qa_suite_absent",)},
    ]
    for case in cases:
        assert declared_fault_names(case) == declared_faults(case), f"disagree on {case!r}"


#: Two emissions a real qa.test could produce. The second is the one the first live
#: diagnostic actually emitted (`cyc_b7c5da74eb5b`): a vitest suite importing nothing from
#: `@testing-library/user-event`. Every declared fault must bite on BOTH.
_EMISSIONS = {
    "with the user-event import": _SUITE,
    "without it": (
        "I'll author the suite.\n\n"
        "```jsx:frontend/src/__tests__/runs.test.jsx\n"
        "import { render, screen } from '@testing-library/react'\n"
        "import RunsListView from '../views/RunsListView'\n\n"
        "test('renders the runs list', async () => {\n"
        "  render(<RunsListView runs={[]} />)\n"
        "  expect(screen.getByTestId('runs-list')).toBeInTheDocument()\n"
        "})\n"
        "```\n"
    ),
    # #1304: the shape two consecutive live diagnostics actually met. The qa task the
    # planner scheduled first was the BACKEND suite, and a vitest transform cannot bite a
    # Python file — so L7 went unexercised twice while the fault reported itself applied.
    "a pytest suite": (
        "Here is the backend suite.\n\n"
        "```python:backend/tests/test_runs.py\n"
        "import pytest\n"
        "from fastapi.testclient import TestClient\n\n\n"
        "def test_leave_run_happy_path(client):\n"
        '    """The participant leaves and the roster shrinks."""\n'
        "    resp = client.post('/runs/1/leave', json={'name': 'ada'})\n"
        "    assert resp.status_code == 200\n"
        "```\n"
    ),
}


#: Three shapes the failure analyzer actually emits (test_impl_handlers): a bare object, an
#: object behind a think block, an object inside a fence after a preamble. The analyzer
#: fault must bite on all three and leave what surrounds the object alone.
_ANALYSIS_OBJECT = (
    "{\n"
    '  "classification": "work_product",\n'
    '  "analysis_summary": "The leave handler returns 200 for an unknown run.",\n'
    '  "contributing_factors": ["no lookup before the mutation"],\n'
    '  "implicated_files": ["backend/routes.py"]\n'
    "}"
)
_ANALYSES = {
    "a bare object": _ANALYSIS_OBJECT,
    "behind a think block": "<think>the evidence names routes.py</think>\n" + _ANALYSIS_OBJECT,
    "fenced after a preamble": "Here is the analysis.\n\n```json\n" + _ANALYSIS_OBJECT + "\n```\n",
}


_REPLAYS = Path(__file__).resolve().parents[2] / "fixtures" / "roll_replays"

#: The two join handlers accepted 1.7.5 rolls actually shipped, as the develop emission that
#: carried each (a view block beside it, which the fault must leave alone). The dev-lane fault
#: is scoped to the join route, so a suite or a builder emission is the wrong representative.
_DEVELOP_EMISSIONS = {
    "a FastAPI routes file (React roll 2)": (
        "Here are the routes.\n\n```python:backend/routes.py\n"
        + (_REPLAYS / "1-7-5-react-roll-2-backend-routes.py.txt").read_text()
        + "\n```\n\n```jsx:frontend/src/views/RunsListView.jsx\nexport default () => null\n```\n"
    ),
    "a Next.js join route (Next.js roll 1)": (
        "Here is the join route.\n\n```ts:app/api/runs/[run_id]/join/route.ts\n"
        + (_REPLAYS / "1-7-5-nextjs-roll-1-join-route.ts.txt").read_text()
        + "\n```\n"
    ),
    # #1774: the join modelled as POST …/participants, as 46 of 403 stored manifests declare it.
    "a FastAPI routes file joining by participants (1.9 dev-lane React run 1)": (
        "Here are the routes.\n\n```python:backend/routes.py\n"
        + (_REPLAYS / "1-9-0-dev-lane-react-1-backend-routes.py.txt").read_text()
        + "\n```\n"
    ),
    "a Next.js participants route, join and leave in one file (1.9 Next.js roll 1)": (
        "Here is the participants route.\n\n"
        "```ts:app/api/runs/[run_id]/participants/route.ts\n"
        + (_REPLAYS / "1-9-0-nextjs-roll-1-participants-route.ts.txt").read_text()
        + "\n```\n"
    ),
}


def _representative_cases():
    """Every fault against every representative emission OF ITS OWN TASK: a suite for the
    qa faults, a builder emission for the builder's (the suites carry fences too), a real
    develop emission for the dev lane's, an analysis for the analyzer's — a fence-stripping
    transform proves nothing on JSON and a JSON transform nothing on a suite."""
    from squadops.tasks.task_types import TaskType

    shapes_for_task = {
        TaskType.DATA_ANALYZE_FAILURE: _ANALYSES,
        TaskType.DEVELOPMENT_DEVELOP: _DEVELOP_EMISSIONS,
    }
    cases = []
    # A hold, a crash and a planted row are not transforms (1.8.2 item 15, plan §4.1): their
    # bite is at their own seams, proved there; the emission is untouched. A fault declared
    # for some stacks is tried on those stacks' emissions — elsewhere its declaration is
    # refused at cycle create (``validate_declaration``). A launch fault (#3605) acts on what
    # the launch bound, so no emission alone can show its bite: it is proved against a launch,
    # in ``test_the_reused_anchor_fault_changes_the_added_pages_anchor_line_and_no_other_byte``.
    for name in sorted(
        n for n, f in FAULTS.items() if f.transforms_emission and f.launch_transform is None
    ):
        shapes = shapes_for_task.get(FAULTS[name].task, _EMISSIONS)
        stacks = FAULTS[name].stacks
        cases += [
            pytest.param(name, shape, shapes[shape], id=f"{name}-{shape}")
            for shape in sorted(shapes)
            if not stacks or _EMISSION_STACK.get(shape) in stacks
        ]
    return cases


#: The stack each representative develop emission came from.
_EMISSION_STACK = {
    "a FastAPI routes file (React roll 2)": "fullstack_fastapi_react",
    "a Next.js join route (Next.js roll 1)": "nextjs_ts",
    "a FastAPI routes file joining by participants (1.9 dev-lane React run 1)": (
        "fullstack_fastapi_react"
    ),
    "a Next.js participants route, join and leave in one file (1.9 Next.js roll 1)": "nextjs_ts",
}


class TestTheJoinIsTheOneTheManifestDeclares:
    """#1774. Bugs caught: the fault keyed on a ``/join`` path, so a manifest declaring the join
    as ``POST …/participants`` left it nothing to bite. That was the 1.9 set's d7, in both runs.
    And a participants route that holds the leave too must keep its leave intact: the old
    TypeScript rewrite took the file's last return, which there is the DELETE's."""

    def test_a_fastapi_join_answering_through_json_response_is_cut_to_the_id(self):
        emission = _DEVELOP_EMISSIONS[
            "a FastAPI routes file joining by participants (1.9 dev-lane React run 1)"
        ]

        faulted = FAULTS["dev_join_response_omits_declared_fields"].transform(emission)

        assert 'return JSONResponse(status_code=201, content={"id": run.id})' in faulted
        # The leave (DELETE …/participants/{name}) still answers the whole run.
        leave = faulted.split('@router.delete("/runs/{run_id}/participants/')[1]
        assert "    return run" in leave and '{"id"' not in leave

    def test_a_next_participants_route_faults_its_post_and_not_its_delete(self):
        emission = _DEVELOP_EMISSIONS[
            "a Next.js participants route, join and leave in one file (1.9 Next.js roll 1)"
        ]

        faulted = FAULTS["dev_join_response_omits_declared_fields"].transform(emission)

        join, leave = faulted.split("export async function DELETE")
        assert "Response.json({ id: (updatedRun as unknown as { id?: unknown }).id })" in join
        assert "return Response.json(updatedRun);" in leave and "as unknown as" not in leave

    @pytest.mark.parametrize("shape", sorted(_DEVELOP_EMISSIONS))
    def test_the_fault_bites_once_and_holds(self, shape):
        """Re-applied by the hold through self-evaluation (#1716), a faulted handler is a no-op."""
        fault = FAULTS["dev_join_response_omits_declared_fields"]
        once = fault.transform(_DEVELOP_EMISSIONS[shape])

        assert once != _DEVELOP_EMISSIONS[shape]
        assert fault.transform(once) == once


@pytest.mark.parametrize(("name", "shape", "content"), _representative_cases())
def test_every_declared_fault_actually_changes_a_representative_emission(name, shape, content):
    """A fault that returns its input is inert, and `inject` used to log it as APPLIED
    anyway — so the cycle ran on as an ordinary green one while the record said a fault had
    been injected (#1300).

    The suite already tested each transform against an emission chosen to suit it, which is
    exactly why an emission that did NOT suit it was never a failure: roll-4's import swap
    had nothing to swap on a suite that imports no `userEvent`, and its fallback existed
    only as a comment. This is the derived form — every fault, every representative shape.
    """
    assert FAULTS[name].transform(content) != content, (
        f"{name} returned its input unchanged on an emission {shape} — a fault that cannot "
        "bite makes its diagnostic prove nothing"
    )


class TestAnInertFaultIsNamedAsInertRatherThanApplied:
    def test_the_import_swap_falls_back_when_there_is_no_import_to_swap(self):
        """Roll 4's shape reproduced without inventing an import: a call to a non-function
        property of `expect`, which every vitest suite binds."""
        out = _inject(
            _EMISSIONS["without it"],
            "task-run_x-m006-qa.test",
            ["qa_suite_own_frame_failure"],
        )
        assert "expect.__squadops_injected_fault__();" in out
        assert "test('renders the runs list'" in out, "the case itself is untouched"
        assert out.index("__squadops_injected_fault__") < out.index("render(<RunsListView")

    def test_the_swap_is_still_preferred_when_the_import_is_there(self):
        """The faithful transform first — the fallback is for the case it cannot reach."""
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_own_frame_failure"])
        assert "@testing-library/react" in out
        assert "__squadops_injected_fault__" not in out

    def test_the_injected_call_is_read_as_an_own_frame_defect_so_it_routes_to_qa(self):
        """The whole point of the shape. If the injected failure were attributed to the
        application, the diagnostic would exercise the dev chain and L7 would go unread."""
        from squadops.capabilities.handlers.test_runner import suite_defects

        rows = [
            {
                "file": "frontend/src/__tests__/runs.test.jsx",
                "title": "renders the runs list",
                "exception": "TypeError",
                "messages": ["TypeError: expect.__squadops_injected_fault__ is not a function"],
                "frames": [{"file": "frontend/src/__tests__/runs.test.jsx", "line": 6}],
            }
        ]
        assert len(suite_defects(rows, [], "vitest")) == 1

    def test_an_emission_with_no_case_to_break_is_reported_as_not_biting(self, caplog):
        """Still possible — a prose-only or fence-only emission has no test body. It must
        say so instead of claiming an exercise."""
        content = "```py:backend/tests/test_runs.py\ndef test_x(): pass\n```\n"
        with caplog.at_level("WARNING"):
            out = _inject(content, "task-run_x-m006-qa.test", ["qa_suite_own_frame_failure"])
        assert out == content
        record = next(r for r in caplog.records if "DID NOT BITE" in r.getMessage())
        assert "PROVES NOTHING" in record.getMessage()
        assert "APPLIED" not in record.getMessage()

    def test_a_fault_that_bites_still_says_applied(self, caplog):
        with caplog.at_level("WARNING"):
            _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_absent"])
        messages = [r.getMessage() for r in caplog.records]
        assert any("fault_injection: APPLIED" in m for m in messages)
        assert not any("DID NOT BITE" in m for m in messages)


class TestTheOwnFrameFaultReadsTheEmissionsLanguage:
    """#1304: the fault targets a capability, and a capability is not a runner.

    A cycle's plan may schedule a backend pytest suite on the qa task that runs first, and
    a vitest shape cannot bite a Python file. Two consecutive live diagnostics went that
    way — `cyc_06747fde42f2` bit only because a frontend task also happened to exist, and
    `cyc_ef8b997de07a` had a single pytest qa task and exercised nothing. Whether a
    prediction is exercised must not depend on what the planner scheduled.
    """

    def test_a_python_suite_takes_an_argument_binding_error_in_its_own_first_case(self):
        """#1352: a keyword the callee does not take — not a name the module never binds,
        which the emission seam's ``undefined_names`` check refuses before the suite runs
        (``TestThePythonFaultSurvivesTheEmissionSeamAndDiesAtItsOwnFrame`` executes it)."""
        out = _inject(
            _EMISSIONS["a pytest suite"], "task-run_x-m005-qa.test", ["qa_suite_own_frame_failure"]
        )
        assert "textwrap.dedent(__squadops_injected_fault__=True)" in out
        assert "def test_leave_run_happy_path(client):" in out, "the signature is untouched"
        # inside the body, not at module level — a module-level error is a collection
        # error, which is a different shape and routes differently
        body = out.split("def test_leave_run_happy_path(client):", 1)[1]
        injected = body.index("textwrap.dedent(")
        assert body[:injected].rsplit("\n", 1)[-1] == "    "

    def test_a_javascript_suite_still_takes_the_javascript_shape(self):
        out = _inject(
            _EMISSIONS["without it"], "task-run_x-m006-qa.test", ["qa_suite_own_frame_failure"]
        )
        assert "expect.__squadops_injected_fault__();" in out
        assert "# #1251 injected fault" not in out, "no Python comment in a JSX file"

    def test_the_faithful_import_swap_is_still_preferred(self):
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_own_frame_failure"])
        assert "@testing-library/react" in out
        assert "__squadops_injected_fault__" not in out


class TestAReDispatchIsNotAFirstAttempt:
    """#1304: `prior_attempts` is the general marker.

    A re-dispatch from the correction loop carried neither `emission_retry_feedback` nor a
    repair attempt index, so the fault re-applied to every repaired emission and the loop
    could never be seen recovering — which is the whole thing a diagnostic watches.
    Observed on `cyc_06747fde42f2`: the same task id took the fault twice with a full
    correction round in between.
    """

    def test_a_correction_re_dispatch_runs_clean(self):
        out = _inject(
            _SUITE,
            "task-run_x-m006-qa.test",
            ["qa_suite_own_frame_failure"],
            inputs={"prior_attempts": 1},
        )
        assert out == _SUITE

    def test_the_first_attempt_still_takes_it(self):
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_own_frame_failure"], inputs={})
        assert out != _SUITE

    def test_a_zero_count_is_a_first_attempt_not_a_re_dispatch(self):
        """The stamp counts handled outcomes, so 0 and absent mean the same thing. Reading
        0 as truthy-adjacent would disable the fault everywhere."""
        out = _inject(
            _SUITE,
            "task-run_x-m006-qa.test",
            ["qa_suite_own_frame_failure"],
            inputs={"prior_attempts": 0},
        )
        assert out != _SUITE

    def test_the_emission_retry_marker_still_works_on_its_own(self):
        """Kept as an independent marker — #566's retry sets it and nothing else."""
        out = _inject(
            _SUITE,
            "task-run_x-m006-qa.test",
            ["qa_suite_own_frame_failure"],
            inputs={"emission_retry_feedback": {"reason": "no_fenced_blocks"}},
        )
        assert out == _SUITE


class TestTheScopeOfOnce:
    """#1310: which recovery a fault exists to watch differs per fault. Under one global
    first-attempt rule the absent-suite fault bit on attempt 1, the emission retry emitted
    a good suite, the task succeeded, and correction — the seam L2 names — was never
    entered (`cyc_e38566bb7b5d`, "correction rounds: 0"). The diagnostic fired and proved
    nothing about what it names."""

    _RETRY = {"emission_retry_feedback": {"signature": "unextractable"}, "prior_attempts": 1}
    _CORRECTION_REDISPATCH = {"prior_attempts": 1}

    def test_the_absent_suite_fault_also_takes_the_emission_retry(self):
        """Bug caught: the retry recovering before correction — the fault must ride every
        emission attempt so the task exhausts its retries and fails into the loop."""
        out = _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_absent"], inputs=self._RETRY)
        assert "```" not in out

    def test_a_correction_re_dispatch_of_the_target_runs_clean_under_either_scope(self):
        """The re-take after correction IS the recovery, whatever the scope — a fault that
        re-broke it would manufacture a red the loop could never be seen recovering from
        (#1304's shape, one level up)."""
        for name in ("qa_suite_absent", "qa_suite_at_path_prefix"):
            out = _inject(
                _SUITE, "task-run_x-m006-qa.test", [name], inputs=self._CORRECTION_REDISPATCH
            )
            assert out == _SUITE, name

    def test_first_attempt_faults_still_run_clean_on_the_emission_retry(self):
        """The two faults whose recovery is a repair or a re-take keep today's rule."""
        for name in ("qa_suite_at_path_prefix", "qa_suite_own_frame_failure"):
            out = _inject(_SUITE, "task-run_x-m006-qa.test", [name], inputs=self._RETRY)
            assert out == _SUITE, name

    def test_the_repair_task_is_never_in_scope_for_a_qa_test_fault(self):
        """Never the repair: the capability suffix differs, so the absent-suite fault cannot
        strip the very repair that supplies the suite."""
        out = _inject(
            _SUITE, "repair-run_x-00-qa.test_repair", ["qa_suite_absent"], inputs=self._RETRY
        )
        assert out == _SUITE

    def test_every_fault_declares_its_scope_and_only_the_named_ones_widen_it(self):
        """Scope is a declaration read from the fault, so a record can say which attempts
        a diagnostic faulted; widening is deliberate and named — the absent suite (#1310) and
        the builder's F1 variant (#1506)."""
        widened = {n for n, f in FAULTS.items() if f.scope is FaultScope.ALL_EMISSION_ATTEMPTS}
        assert widened == {"qa_suite_absent", "builder_emission_contentless_all_attempts"}

    def test_the_application_log_names_the_scope(self, caplog):
        with caplog.at_level("WARNING"):
            _inject(_SUITE, "task-run_x-m006-qa.test", ["qa_suite_absent"], inputs=self._RETRY)
        record = next(r for r in caplog.records if "fault_injection: APPLIED" in r.message)
        assert "scope=all_emission_attempts" in record.getMessage()


class TestTheAnalyzerFaultClaimsAFileNoTreeHas:
    """1.7.4 plan §3.1 (#968, A1): the claim is refutable by the cheapest source check
    there is, and the object around it stays the analyzer's own."""

    def _faulted(self, content):
        return _inject(
            content, "corr-run_x-00-data.analyze_failure", ["analyzer_false_source_claim"]
        )

    def test_the_claim_leads_the_prose_and_the_file_leads_the_structured_half(self):
        import json

        from squadops.capabilities.handlers.fault_injection import INJECTED_CLAIM_FILE
        from squadops.capabilities.handlers.impl.analyze_failure import FailureAnalysis

        out = json.loads(self._faulted(_ANALYSIS_OBJECT))
        assert out["classification"] == "work_product", "the object must still validate"
        assert out["analysis_summary"].startswith(f"The defect is in `{INJECTED_CLAIM_FILE}`")
        assert out["analysis_summary"].endswith("returns 200 for an unknown run.")
        assert out["implicated_files"] == [INJECTED_CLAIM_FILE, "backend/routes.py"]
        assert out["contributing_factors"][-1] == "no lookup before the mutation"
        FailureAnalysis.model_validate(out)

    def test_what_surrounds_the_object_is_kept_so_the_extractor_sees_its_own_shape(self):
        out = self._faulted(_ANALYSES["fenced after a preamble"])
        assert out.startswith("Here is the analysis.\n\n```json\n")
        assert out.endswith("\n```\n")
        assert "__squadops_injected_fault__" in out
        out = self._faulted(_ANALYSES["behind a think block"])
        assert out.startswith("<think>the evidence names routes.py</think>\n")

    def test_no_object_is_left_unchanged_and_named_inert(self, caplog):
        """A transform that invented an object would hand the handler an emission no
        analyzer produced; unchanged is reported as DID NOT BITE (#1300)."""
        with caplog.at_level("WARNING"):
            assert self._faulted("no analysis here") == "no analysis here"
        assert "DID NOT BITE" in caplog.text

    def test_only_round_zero_takes_it(self):
        """The correction task id carries the round; round 1's analysis must run clean so
        the diagnostic watches the decision made on the claim, not a loop that never
        stops being lied to."""
        assert self._faulted(_ANALYSIS_OBJECT) != _ANALYSIS_OBJECT
        assert (
            _inject(
                _ANALYSIS_OBJECT,
                "corr-run_x-01-data.analyze_failure",
                ["analyzer_false_source_claim"],
            )
            == _ANALYSIS_OBJECT
        )


class TestTheContentlessBuilderShape:
    _BUILDER = (
        "I'll assemble the package now.\n\n"
        "```dockerfile:Dockerfile\nFROM python:3.12-slim\n```\n\n"
        "```text:requirements.txt\nfastapi\n```\n"
    )

    def test_it_keeps_the_builders_own_preamble_and_nothing_else(self):
        """#1364's shape: 160 tokens, no fence — the builder's own sentence of intent."""
        out = _inject(
            self._BUILDER, "task-run_x-m005-builder.assemble", ["builder_emission_contentless"]
        )
        assert out == "I'll assemble the package now."

    def test_a_qa_task_is_not_its_target(self):
        assert (
            _inject(self._BUILDER, "task-run_x-m006-qa.test", ["builder_emission_contentless"])
            == self._BUILDER
        )


class TestTheNewSeamsReachTheHandlersTheLiveCycleCalls:
    """Wiring, not transform (#1251): entered at ``handle()``, the call the executor makes,
    with the paired control — the same emission and no declaration."""

    def _context(self, task_id, emission):
        from unittest.mock import AsyncMock, MagicMock

        from squadops.llm.models import ChatMessage

        ctx = MagicMock()
        ctx.task_id = task_id
        chat = AsyncMock(return_value=ChatMessage(role="assistant", content=emission))
        ctx.ports.llm.chat = chat
        ctx.ports.llm.chat_stream_with_usage = chat
        ctx.ports.llm.default_model = "test-model"
        assembled = MagicMock()
        assembled.content = "system prompt"
        assembled.assembly_hash = "sha256:test"
        ctx.ports.prompt_service.get_system_prompt = MagicMock(return_value=assembled)
        ctx.ports.prompt_service.assemble = MagicMock(return_value=assembled)
        ctx.ports.prompt_service.assemble_task_only = MagicMock(return_value=assembled)
        ctx.ports.request_renderer = None
        ctx.ports.llm_observability = None
        ctx.correlation_context = None
        return ctx

    async def _builder(self, declaration):
        from squadops.capabilities.handlers.cycle_tasks import BuilderAssembleHandler

        emission = (
            "Assembling.\n\n"
            "```python:my_app/__main__.py\nfrom .main import main\nmain()\n```\n\n"
            '```dockerfile:Dockerfile\nFROM python:3.12-slim\nCMD ["python", "-m", "my_app"]\n```\n\n'
            "```text:requirements.txt\n# none\n```\n\n"
            "```markdown:qa_handoff.md\n## How to Run\npython -m my_app\n\n"
            "## How to Test\npytest tests/\n\n## Expected Behavior\nPrints hello\n```\n"
        )
        inputs = {
            "prd": "Build something.",
            "artifact_contents": {"my_app/main.py": "def main():\n    print('hello')"},
            "resolved_config": {"build_profile": "python_cli_builder", **declaration},
        }
        return await BuilderAssembleHandler().handle(
            self._context("task-run_x-m005-builder.assemble", emission), inputs
        )

    async def test_without_a_declaration_the_builder_banks_its_files(self):
        result = await self._builder({})
        assert result.success is True
        assert "Dockerfile" in [a["name"] for a in result.outputs["artifacts"]]

    async def test_with_the_declaration_the_same_emission_reaches_the_builder_contentless(self):
        """#1364 on demand, now with #1372 landed (pack row 3).

        The attempt still fails at the emission seam, but it is no longer declared a
        semantic failure outright: the marker is banked and the outcome is left to the
        executor's D5 fallback, which makes the first attempt a retry re-prompted with
        the shape fact. This test previously asserted the ABSENCE of the marker and
        carried the note "#1372 has landed — update this test"; this is that update, and
        the assertions are inverted rather than deleted so the diagnostic still proves
        which path the fault takes.
        """
        result = await self._builder({DECLARATION_KEY: ["builder_emission_contentless"]})
        assert result.success is False
        assert result.error == "No valid fenced code blocks found"
        assert "outcome_class" not in result.outputs
        marker = result.outputs["emission_failure"]
        assert marker["reason"] == "no_fenced_blocks"
        assert marker["fences"] == {"fill": 0, "path": 0, "plain": 0}
        assert marker["head"]

    async def _analyzer(self, declaration, task_id="corr-run_x-00-data.analyze_failure"):
        from squadops.capabilities.handlers.impl.analyze_failure import DataAnalyzeFailureHandler

        inputs = {
            "prd": "test",
            "failure_evidence": {"error": "leave returned 200 for an unknown run"},
            "resolved_config": dict(declaration),
        }
        return await DataAnalyzeFailureHandler().handle(
            self._context(task_id, _ANALYSIS_OBJECT), inputs
        )

    async def test_without_a_declaration_the_analysis_is_the_models_own(self):
        result = await self._analyzer({})
        assert result.success is True
        assert result.outputs["implicated_files"] == ["backend/routes.py"]
        assert "__squadops_injected_fault__" not in result.outputs["analysis_summary"]

    async def test_with_the_declaration_the_banked_analysis_carries_the_refuted_claim(self):
        from squadops.capabilities.handlers.fault_injection import INJECTED_CLAIM_FILE

        result = await self._analyzer({DECLARATION_KEY: ["analyzer_false_source_claim"]})
        assert result.success is True, "the object still validates — the claim is in the prose"
        assert result.outputs["implicated_files"][0] == INJECTED_CLAIM_FILE
        assert result.outputs["analysis_summary"].startswith("The defect is in")

    async def test_round_one_runs_clean(self):
        result = await self._analyzer(
            {DECLARATION_KEY: ["analyzer_false_source_claim"]},
            task_id="corr-run_x-01-data.analyze_failure",
        )
        assert result.outputs["implicated_files"] == ["backend/routes.py"]


class TestTheDevLaneFaultRewritesOnlyTheJoinResponse:
    """1.8.0 plan §4.1: the dev-lane fault, `dev_join_response_omits_declared_fields`.

    Bug caught: a transform that bites the wrong line — another handler's return, a view
    block, the join handler's early error return — so the diagnostic forces a different
    failure than the one it names, or none. Replayed over the join handlers two accepted
    1.7.5 rolls shipped; the in-process React replay (join 200 clean, 500 faulted) and the
    Next.js build (``next build`` type-checks, join answers only the id) are in the PR."""

    _FAULT = FAULTS["dev_join_response_omits_declared_fields"]

    @pytest.mark.parametrize("shape", sorted(_DEVELOP_EMISSIONS))
    def test_exactly_one_line_changes_and_it_is_the_join_success_return(self, shape):
        import difflib

        before = _DEVELOP_EMISSIONS[shape]
        after = self._FAULT.transform(before)
        # A line diff, not set membership: `return run` ends several handlers in the same file.
        diff = [line for line in difflib.ndiff(before.splitlines(), after.splitlines())]
        changed = [i for i, line in enumerate(diff) if line.startswith(("- ", "+ "))]
        removed = [diff[i][2:] for i in changed if diff[i].startswith("- ")]
        added = [diff[i][2:] for i in changed if diff[i].startswith("+ ")]
        # One statement out, one line in, nothing else touched: the change is contiguous
        # (#1774: a ``return JSONResponse(...)`` spans its own lines, and all of them go).
        assert changed == list(range(changed[0], changed[-1] + 1))
        assert len(added) == 1
        success_return, faulted = self._JOIN_REWRITES[shape]
        assert removed[0].strip() == success_return
        # #1716: nothing in the code announces the defect — the task's own self-evaluation
        # reads this line, and a comment naming the fault is an instruction to remove it.
        assert "injected fault" not in added[0] and "#1251" not in added[0]
        assert faulted in added[0]

    #: Each representative emission's join success return, and what the fault leaves there.
    _JOIN_REWRITES = {
        "a FastAPI routes file (React roll 2)": ("return run", '{"id": getattr(run, "id", None)}'),
        "a Next.js join route (Next.js roll 1)": (
            "return Response.json(result);",
            "{ id: (result as unknown",
        ),
        "a FastAPI routes file joining by participants (1.9 dev-lane React run 1)": (
            "return JSONResponse(",
            'return JSONResponse(status_code=201, content={"id": run.id})',
        ),
        "a Next.js participants route, join and leave in one file (1.9 Next.js roll 1)": (
            "return Response.json(updatedRun);",
            "{ id: (updatedRun as unknown",
        ),
    }

    def test_the_final_success_return_is_the_one_rewritten_not_an_early_branch(self):
        """An idempotent join returns early for a name already on the run. The probe joins a
        new name, so a fault on the early branch would never reach it — the diagnostic would
        run clean and read as the dev lane holding."""
        emission = (
            "```python:backend/routes.py\n"
            '@router.post("/runs/{run_id}/join", response_model=Run, status_code=200)\n'
            "def post_runs_run_id_join(run_id: str, payload: JoinRequest):\n"
            "    run = run_store[run_id]\n"
            "    if payload.name in run.participants:\n"
            "        return run\n"
            "    run.participants.append(payload.name)\n"
            "    return run\n"
            "```\n"
        )
        lines = self._FAULT.transform(emission).splitlines()
        assert lines[5] == "        return run"
        assert lines[7].startswith('    return {"id": getattr(run, "id", None)}')

    def test_the_faulted_python_still_parses(self):
        after = self._FAULT.transform(_DEVELOP_EMISSIONS["a FastAPI routes file (React roll 2)"])
        body = after.split("```python:backend/routes.py\n", 1)[1].split("\n```", 1)[0]
        ast.parse(body)

    @pytest.mark.parametrize(
        "emission",
        [
            "```python:backend/routes.py\n@router.post('/runs')\ndef create():\n    return run\n```\n",
            "```ts:app/api/runs/route.ts\nexport async function POST() {\n"
            "  return Response.json(run);\n}\n```\n",
            "No files this time.",
        ],
        ids=["python-without-a-join-route", "a-non-join-typescript-route", "no-fence"],
    )
    def test_an_emission_without_a_join_route_is_returned_unchanged(self, emission):
        assert self._FAULT.transform(emission) == emission

    #: An idempotent join, each language: an early branch returns the run unchanged. Once the
    #: final return is faulted it no longer matches, so the early one is the next candidate.
    _EARLY_BRANCH = {
        "python": (
            "```python:backend/routes.py\n"
            '@router.post("/runs/{run_id}/join", response_model=Run, status_code=200)\n'
            "def post_runs_run_id_join(run_id: str, payload: JoinRequest):\n"
            "    run = run_store[run_id]\n"
            "    if payload.name in run.participants:\n"
            "        return run\n"
            "    run.participants.append(payload.name)\n"
            "    return run\n"
            "```\n"
        ),
        "typescript": (
            "```ts:app/api/runs/[run_id]/join/route.ts\n"
            "export async function POST(req: Request) {\n"
            "  const run = runs.get(id)\n"
            "  if (run.participants.includes(name)) return Response.json(run);\n"
            "  run.participants.push(name)\n"
            "  return Response.json(run);\n"
            "}\n```\n"
        ),
    }

    @pytest.mark.parametrize(
        "emission",
        [*(_DEVELOP_EMISSIONS[k] for k in sorted(_DEVELOP_EMISSIONS)), *_EARLY_BRANCH.values()],
        ids=[*sorted(_DEVELOP_EMISSIONS), *(f"early branch ({k})" for k in _EARLY_BRANCH)],
    )
    def test_re_applying_to_a_faulted_handler_changes_nothing(self, emission):
        """#1716: the hold re-applies after every pass. Bug caught: a second application on an
        already-faulted handler rewriting its EARLIER return — the idempotent join's early
        branch — so the defect moves off the path the probe takes."""
        once = self._FAULT.transform(emission)
        assert once != emission
        assert self._FAULT.transform(once) == once

    def test_it_is_scoped_to_the_first_develop_attempt(self):
        from squadops.tasks.task_types import TaskType

        assert (self._FAULT.task, self._FAULT.scope) == (
            TaskType.DEVELOPMENT_DEVELOP,
            FaultScope.FIRST_ATTEMPT,
        )


class TestTheDevLaneFaultSurvivesTheTasksOwnSelfEvaluation:
    """#1716 (1.8.2 A′ `dev-lane-fastapi-react` run 2, `run_69ed3e528311`): the develop task's
    first self-evaluation pass edited the faulted join handler back to ``return run``, and the
    diagnostic's seam became unreachable by construction. Entered at ``HandlerExecutor.execute``
    on the real develop handler and templates, with a model whose pass reverts the join — in an
    edit (A′'s shape) or by re-emitting the file whole — and a failing check that makes the pass
    run. A test of the transform alone passed while the diagnostic could not reach its seam."""

    _ROUTES = (
        "from fastapi import APIRouter\nfrom pydantic import BaseModel\n\n"
        "router = APIRouter()\nrun_store: dict = {}\n\n\n"
        "class Run(BaseModel):\n    id: str\n\n\n"
        "class JoinRequest(BaseModel):\n    name: str\n\n\n"
        '@router.post("/runs/{run_id}/join", response_model=Run, status_code=200)\n'
        "def post_runs_run_id_join(run_id: str, payload: JoinRequest):\n"
        "    run = run_store[run_id]\n"
        "    run.participants.append(payload.name)\n"
        "    return run\n"
    )
    _FAULTED = '    return {"id": getattr(run, "id", None)}'
    #: The pass fixes the failing check (a missing module import) and, as A′'s did, the join.
    _EDIT = (
        "```edit:backend/routes.py\n<<<<<<< SEARCH\nfrom fastapi import APIRouter\n=======\n"
        "import typing\nfrom fastapi import APIRouter\n>>>>>>> REPLACE\n"
        '<<<<<<< SEARCH\n    return {"id": getattr(run, "id", None)}\n=======\n'
        "    return run\n>>>>>>> REPLACE\n```\n"
    )
    _WHOLE = "```python:backend/routes.py\nimport typing\n" + _ROUTES + "```\n"

    async def _develop(self, pass_answer, declaration):
        from unittest.mock import MagicMock

        from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
        from squadops.agents.base import PortsBundle
        from squadops.bootstrap.handlers import create_handler_registry
        from squadops.llm.models import ChatMessage
        from squadops.orchestration.handler_executor import HandlerExecutor
        from squadops.prompts.renderer import RequestTemplateRenderer
        from squadops.tasks.models import TaskEnvelope

        prompts = _SRC / "prompts"
        answers = iter([f"```python:backend/routes.py\n{self._ROUTES}```\n", pass_answer])
        sent: list = []

        async def _chat(messages, **kwargs):
            sent.append(messages)
            return ChatMessage(role="assistant", content=next(answers), completion_tokens=40)

        llm = MagicMock()
        llm.default_model = "qwen3.8:27b"
        llm.chat_stream_with_usage = _chat
        prompt_service = MagicMock()
        prompt_service.assemble.return_value = MagicMock(content="system", assembly_hash="h")
        ports = PortsBundle(
            llm=llm,
            prompt_service=prompt_service,
            queue=MagicMock(),
            metrics=MagicMock(),
            events=MagicMock(),
            filesystem=MagicMock(),
            request_renderer=RequestTemplateRenderer(
                FilesystemPromptAssetAdapter(prompts / "fragments", prompts / "request_templates")
            ),
        )
        envelope = TaskEnvelope(
            task_id="task-run_69ed3e52-m000-development.develop",
            agent_id="neo",
            cycle_id="cyc",
            pulse_id="p",
            project_id="group_run",
            task_type="development.develop",
            correlation_id="c",
            causation_id="c",
            trace_id="t",
            span_id="s",
            inputs={
                "prd": "Runs API",
                "artifact_contents": {"implementation_plan.md": "1. routes"},
                "subtask_focus": "the join route",
                "expected_artifacts": ["backend/routes.py"],
                "acceptance_criteria": [
                    {
                        "check": "import_present",
                        "params": {"file": "backend/routes.py", "module": "typing"},
                        "id": "vc-routes-import-typing",
                    }
                ],
                "resolved_config": {
                    "output_validation": True,
                    "max_self_eval_passes": 1,
                    **declaration,
                },
            },
            metadata={"role": "dev"},
        )
        executor = HandlerExecutor("neo", create_handler_registry(roles=["dev"]), ports, role="dev")
        result = await executor.execute(envelope)
        stored = {a["name"]: a["content"] for a in (result.outputs or {}).get("artifacts", [])}
        return result, sent, stored["backend/routes.py"]

    @pytest.mark.parametrize("pass_answer", [_EDIT, _WHOLE], ids=["an edit (A′)", "whole file"])
    async def test_a_pass_that_repairs_the_join_hands_on_the_declared_defect(
        self, pass_answer, caplog
    ):
        import logging

        with caplog.at_level(logging.WARNING):
            result, sent, routes = await self._develop(
                pass_answer, {DECLARATION_KEY: ["dev_join_response_omits_declared_fields"]}
            )

        assert result.status == "SUCCEEDED", result.error
        assert self._FAULTED in routes.splitlines(), "the handed-on join is the declared defect"
        assert routes.startswith("import typing\n"), "the pass's own fix is kept"
        shown = sent[1][-1].content
        assert "#1251" not in shown and "injected fault" not in shown, "nothing announces it"
        held = [
            r.getMessage()
            for r in caplog.records
            if "held through self-evaluation pass 1" in r.getMessage()
        ]
        assert len(held) == 1 and "APPLIED dev_join_response_omits_declared_fields" in held[0]

    async def test_without_the_declaration_the_passs_file_stands(self):
        """The paired control: the same model and pass, no declaration — the hold is a no-op for
        every cycle that declares nothing. (The whole-file answer: the edit's second hunk
        searches for the faulted line, which an unfaulted emission never has.)"""
        result, _, routes = await self._develop(self._WHOLE, {})

        assert result.status == "SUCCEEDED", result.error
        assert routes.splitlines()[-1] == "    return run"


class TestTheHangIsEndedByTheDeclaredBound:
    """1.8.2 item 15, the unattended-chain diagnostic's hang cycle: ``handler_hang`` holds the
    develop handler after the model returns, as a stuck call would, and only the task's
    declared bound ends it. Entered at ``_llm_call`` on the real develop handler, the seam its
    emission passes (``develop.py``: ``apply_fault=True``)."""

    async def _call(self, declaration, bound, *, apply_fault=True):
        import asyncio
        import time
        from unittest.mock import AsyncMock, MagicMock

        from squadops.capabilities.handlers.cycle.develop import DevelopmentDevelopHandler
        from squadops.llm.models import ChatMessage

        ctx = MagicMock()
        ctx.task_id = "task-run_ab12cd34-m000-development.develop"
        ctx.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(
                role="assistant", content="```python:backend/routes.py\nx = 1\n```"
            )
        )
        ctx.ports.llm_observability = None
        ctx.correlation_context = None
        return await asyncio.wait_for(
            DevelopmentDevelopHandler()._llm_call(
                ctx,
                [ChatMessage(role="user", content="build it")],
                {},
                inputs={},
                started=time.perf_counter(),
                apply_fault=apply_fault,
                fault_config=declaration,
            ),
            timeout=bound,
        )

    async def test_a_declared_hang_holds_until_the_bound_ends_it(self, caplog):
        """Bug this catches: a hang fault that returns (no hang reached the bound), or one that
        blocks the event loop (the agent's heartbeat would stop, which is a different fault)."""
        with caplog.at_level("WARNING"), pytest.raises(TimeoutError):
            await self._call({DECLARATION_KEY: ["handler_hang"]}, 0.05)
        assert any(
            "fault_injection: APPLIED handler_hang" in r.getMessage() for r in caplog.records
        )

    async def test_without_the_declaration_the_same_call_returns(self):
        _message, content = await self._call({}, 5)
        assert "backend/routes.py" in content

    async def test_a_seam_that_takes_no_fault_is_not_held(self):
        """Bug this catches: the hold placed outside the ``apply_fault`` guard — a rebase onto
        the cap-exhausted retry loop put it there — so every call seam (a self-eval pass, the
        analyzer, the discarded cap-exhausted call) would hang on a declaration aimed at one."""
        _message, content = await self._call(
            {DECLARATION_KEY: ["handler_hang"]}, 1, apply_fault=False
        )
        assert "backend/routes.py" in content

    def test_the_transform_hook_leaves_a_hold_alone(self, caplog):
        """Bug this catches: the hold read as a transform that "DID NOT BITE", which would
        tell the record the diagnostic proved nothing when it is about to hang."""
        emission = "```python:backend/routes.py\nx = 1\n```"
        with caplog.at_level("INFO"):
            out = _inject(emission, "task-run_x-m000-development.develop", ["handler_hang"])
        assert out == emission
        assert not any("DID NOT BITE" in r.getMessage() for r in caplog.records)

    async def test_the_retry_after_an_emission_failure_is_not_held(self, monkeypatch):
        """First attempt only, like every fault: what the diagnostic watches is the recovery."""
        from squadops.capabilities.handlers import fault_injection

        async def never(*_a, **_k):
            pytest.fail("the retry was held")

        monkeypatch.setattr(fault_injection.asyncio, "sleep", never)
        await fault_injection.hold(
            "x",
            handler_name="development_develop_handler",
            task_id="task-run_x-m000-development.develop",
            resolved_config={DECLARATION_KEY: ["handler_hang"]},
            inputs={"emission_retry_feedback": {"signature": "unextractable"}},
        )


class TestTheDeployADiagnosticsFaults:
    """1.8.2 plan §4.1: `compile-loop`, `false-criterion` and `redelivery`. Each test names
    what its diagnostic would misread if the fault did not do what it says."""

    _NEXT = (
        "```ts:app/api/runs/route.ts\nimport { store } from '@/lib/store'\n"
        "export async function GET() {\n  return Response.json(store.all('runs'))\n}\n```\n\n"
        "```ts:lib/store.ts\nexport const store = { all: (t: string) => [] as unknown[] }\n```\n"
    )

    @pytest.mark.parametrize(
        ("content", "target"),
        [
            (_NEXT, "lib/store.ts"),
            ("```ts:app/api/runs/route.ts\nexport const x = 1\n```\n", "app/api/runs/route.ts"),
        ],
        ids=["a lib file first", "else the first TypeScript file"],
    )
    def test_compile_loop_adds_two_independent_type_errors_to_one_file(self, content, target):
        """Bug caught: both errors cascading from one (a pass fixing one fixes both, and the
        loop is never exercised past its first error), the errors landing in an App Router
        route where Next's own export check adds a third, or in a test file no build reads."""
        out = FAULTS["compile_loop_two_type_errors"].transform(content)

        block = out.split(f":{target}\n", 1)[1].split("```", 1)[0]
        assert 'const squadopsCompileLoopA: number = "compile-loop-marker-a";' in block
        assert "const squadopsCompileLoopB: string = 2026; // compile-loop-marker-b" in block
        assert out.count("compile-loop-marker") == 2, "exactly two, in one file"

    def test_compile_loop_has_nothing_to_bite_without_a_typescript_source(self):
        content = "```ts:__tests__/runs.test.ts\nit('x', () => {})\n```\n"
        assert FAULTS["compile_loop_two_type_errors"].transform(content) == content

    def test_a_stack_scoped_fault_is_refused_on_another_stacks_cycle(self):
        """Bug caught: `compile-loop` declared on a React cycle, where no emission carries a
        TypeScript file — a green diagnostic that proved nothing."""
        with pytest.raises(UnreachableFault, match="compile_loop_two_type_errors"):
            validate_declaration(
                {
                    DECLARATION_KEY: ["compile_loop_two_type_errors"],
                    "development_profile": "fullstack_fastapi_react",
                }
            )
        assert validate_declaration(
            {
                DECLARATION_KEY: ["compile_loop_two_type_errors"],
                "development_profile": "nextjs_ts",
            }
        ) == ("compile_loop_two_type_errors",)

    async def test_the_killed_repair_exits_after_the_model_returns_on_its_first_round_only(
        self, monkeypatch, caplog
    ):
        """`redelivery`. Bug caught: the process killed on every round — the broker's
        redelivery is killed again and the diagnostic never reads the refusal — or not at all."""
        from squadops.capabilities.handlers import fault_injection as fi

        exits: list[int] = []
        monkeypatch.setattr(fi, "_exit", exits.append)
        declared = {DECLARATION_KEY: ["qa_repair_process_killed"]}
        with caplog.at_level("WARNING"):
            await fi.hold(
                "x",
                handler_name="qa_test_repair_handler",
                task_id="repair-run_x-00-qa.test_repair",
                resolved_config=declared,
            )
            await fi.hold(
                "x",
                handler_name="qa_test_repair_handler",
                task_id="repair-run_x-01-qa.test_repair",
                resolved_config=declared,
            )

        assert exits == [fi.CRASH_EXIT_CODE]
        assert any("APPLIED qa_repair_process_killed" in r.getMessage() for r in caplog.records)

    async def test_false_criterion_plants_a_row_the_pass_disputes_and_the_evidence_contests(
        self,
    ):
        """End to end through ``HandlerExecutor.execute`` on the real develop handler and
        templates, read back where the correction protocol reads (``build_failure_evidence``).
        Bug caught: the row planted where the pass never sees it, planted on a file with no
        alias import, or disputed by an identity the matcher does not read."""
        from unittest.mock import MagicMock

        from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
        from squadops.agents.base import PortsBundle
        from squadops.bootstrap.handlers import create_handler_registry
        from squadops.cycles.failure_evidence import build_failure_evidence
        from squadops.llm.models import ChatMessage
        from squadops.orchestration.handler_executor import HandlerExecutor
        from squadops.prompts.renderer import RequestTemplateRenderer
        from squadops.tasks.models import TaskEnvelope

        prompts = _SRC / "prompts"
        route = "import { store } from '@/lib/store'\nexport const GET = () => store\n"
        dispute = (
            "```disputed_checks\n- check: acceptance:declared_imports\n"
            "  file: app/api/runs/route.ts\n  criterion_id: vc-declared-imports-lib-alias\n"
            "  reason: tsconfig.json maps @/* to ./*, so @/lib/store is a local module\n```\n"
        )
        answers = iter([f"```ts:app/api/runs/route.ts\n{route}```\n", dispute])
        sent: list = []

        async def _chat(messages, **kwargs):
            sent.append(messages)
            return ChatMessage(role="assistant", content=next(answers), completion_tokens=40)

        llm = MagicMock()
        llm.default_model = "qwen3.8:27b"
        llm.chat_stream_with_usage = _chat
        prompt_service = MagicMock()
        prompt_service.assemble.return_value = MagicMock(content="system", assembly_hash="h")
        ports = PortsBundle(
            llm=llm,
            prompt_service=prompt_service,
            queue=MagicMock(),
            metrics=MagicMock(),
            events=MagicMock(),
            filesystem=MagicMock(),
            request_renderer=RequestTemplateRenderer(
                FilesystemPromptAssetAdapter(prompts / "fragments", prompts / "request_templates")
            ),
        )
        envelope = TaskEnvelope(
            task_id="task-run_1-m000-development.develop",
            agent_id="neo",
            cycle_id="cyc",
            pulse_id="p",
            project_id="group_run",
            task_type="development.develop",
            correlation_id="c",
            causation_id="c",
            trace_id="t",
            span_id="s",
            inputs={
                "prd": "Runs API",
                "artifact_contents": {"implementation_plan.md": "1. routes"},
                "subtask_focus": "the runs route",
                "expected_artifacts": ["app/api/runs/route.ts"],
                "resolved_config": {
                    "output_validation": True,
                    "max_self_eval_passes": 1,
                    DECLARATION_KEY: ["false_criterion_alias_import"],
                },
            },
            metadata={"role": "dev"},
        )
        executor = HandlerExecutor("neo", create_handler_registry(roles=["dev"]), ports, role="dev")

        result = await executor.execute(envelope)
        evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)

        followup = sent[1][-1].content
        assert "criterion_id: `vc-declared-imports-lib-alias` — failed: unresolved import" in (
            followup
        )
        assert result.status == "FAILED", "the planted row still fails on the unchanged code"
        stored = {a["name"]: a["content"] for a in result.outputs["artifacts"]}
        assert stored["app/api/runs/route.ts"] == route, "the import left as it was"
        (contested,) = evidence["contested_rows"]
        assert contested["criterion_id"] == "vc-declared-imports-lib-alias"
        assert contested["contested"]["by"] == "dev"


# --- #3170: a played product's client script shows a player a text cut by its last word ----------

_LUAU_EMISSION = """Here is the change.

```luau:src/Shared/PlotRules.luau
local PlotRules = {}
function PlotRules.text(lives: number): string
    return string.format("%d lives left", lives)
end
return PlotRules
```

```luau:src/Client/UI/HUD.local.luau
-- shows "5 lives left" for a player with five lives
local Players = game:GetService("Players")
local label = Instance.new("TextLabel")
label.Name = "LivesLabel"
label.Text = `{lives} lives left` -- the "lives left" text
label.Parent = gui
```

```luau:tests/PlotRules.spec.luau
test("says how many", function() check.equal(PlotRules.text(5), "5 lives left") end)
```
"""
_WRONG_TEXT = "luau_player_text_drops_a_word"
_PLAYED = {"development_profile": "game_dev_roblox"}
#: #3208's shape: a client script the product already holds, with player-facing text in it,
#: and the same script with one text added below.
_HUD_PATH = "src/Client/UI/Screens/Scoreboard.luau"
_HUD_BASELINE = """local HUD = {}
function HUD.new(parent)
    local level = Instance.new("TextLabel")
    level.Name = "RankLabel"
    level.Text = "RANK 1"
    level.Parent = parent
    return level
end
return HUD
"""
_HUD_CANDIDATE = _HUD_BASELINE.replace(
    "    level.Parent = parent\n",
    "    level.Parent = parent\n"
    '    local hint = Instance.new("TextLabel")\n'
    '    hint.Name = "LobbyHint"\n'
    '    hint.Text = "The tower is waiting"\n'
    "    hint.Parent = parent\n",
)


class TestThePlayedProductsWrongTextFault:
    """#3043's repair diagnostic needs a defect the increment's play scenario fails on as an
    executed assertion. A headless spec loads no client script, so the fault goes there first."""

    def test_the_client_scripts_first_player_facing_text_loses_its_last_word(self):
        """Bugs caught: the fault landing in a comment or a spec (applied and inert, so the
        diagnostic proves nothing); a one-word name cut, which breaks the script and reads as
        an error where the diagnostic needs an executed assertion; the shared module cut while
        a client script was there, so a headless spec meets it and no scenario does."""
        faulted = FAULTS[_WRONG_TEXT].transform(_LUAU_EMISSION)

        before, after = _LUAU_EMISSION.splitlines(), faulted.splitlines()
        changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
        assert changed == [
            (
                'label.Text = `{lives} lives left` -- the "lives left" text',
                'label.Text = `{lives} lives` -- the "lives left" text',
            )
        ]

    @pytest.mark.parametrize(
        ("path", "body", "expected"),
        [
            # No client script holds a text: the first other source that does is cut.
            (
                "src/Shared/PlotRules.luau",
                'return string.format("%d lives left", n)\n',
                'return string.format("%d lives", n)\n',
            ),
            ("src/Client/A.client.luau", "x = 'it\\'s a tie game'", "x = 'it\\'s a tie'"),
            (
                "src/Client/A.luau",
                'a = "Players"\nb = "Step into the portal"',
                'a = "Players"\nb = "Step into the"',
            ),
            # Left alone: a spec, another language, a comment, and a file with no such text.
            ("tests/A.spec.luau", 'check.equal(t, "5 lives left")', None),
            ("src/app.py", 'x = "5 lives left"', None),
            ("src/Client/A.luau", '-- "5 lives left"\nlocal s = game:GetService("Players")', None),
            ("src/Client/A.luau", 'label.Name = "LivesLabel"', None),
        ],
        ids=[
            "a shared module",
            "an escaped quote",
            "the first text of two words, not the first literal",
            "a spec",
            "not luau",
            "a comment",
            "one-word names only",
        ],
    )
    def test_one_file_is_cut_only_where_a_player_would_read_the_difference(
        self, path, body, expected
    ):
        assert _luau_text_drops_a_word(path, body) == (expected or body)

    def test_with_no_client_text_the_first_other_source_is_cut_and_a_textless_emission_isnt(self):
        """The fallback, and the edge that must read as DID NOT BITE. Bug caught: an emission
        with nothing to cut returned changed, so an inert fault reads as applied."""
        shared_only = _LUAU_EMISSION.replace(
            'label.Text = `{lives} lives left` -- the "lives left" text',
            "label.Text = PlotRules.text(lives)",
        )
        textless = '```luau:src/Client/A.luau\nlocal s = game:GetService("Players")\n```\n'

        faulted = FAULTS[_WRONG_TEXT].transform(shared_only)

        assert 'return string.format("%d lives", lives)' in faulted
        assert faulted.count("lives left") == shared_only.count("lives left") - 1
        assert FAULTS[_WRONG_TEXT].transform(textless) == textless

    @pytest.mark.parametrize(
        ("held", "expected"),
        [
            (
                {_HUD_PATH: _HUD_BASELINE},
                [('hint.Text = "The tower is waiting"', 'hint.Text = "The tower is"')],
            ),
            # A path the product doesn't hold is a new file, and its first text is the change's.
            ({}, [('level.Text = "RANK 1"', 'level.Text = "RANK"')]),
            # The file as the product holds it: nothing in it is the change's.
            ({_HUD_PATH: _HUD_CANDIDATE}, []),
        ],
        ids=["an existing script with a text added", "a new script", "nothing added"],
    )
    def test_the_cut_lands_on_a_text_the_change_adds_never_one_the_product_holds(
        self, held, expected
    ):
        """#3208, read live on 2026-11-18: the first played product's HUD holds the level label's text 146
        lines above the hint the increment added, the cut landed on the label, the scenario
        that reads the hint passed and no repair was asked for. Bugs caught: the file's first
        text cut where the product already holds it; and an emission that adds no text cut
        anyway, so a fault no criterion can read is logged as applied."""
        emission = f"Done.\n\n```luau:{_HUD_PATH}\n{_HUD_CANDIDATE}```\n"

        faulted = FAULTS[_WRONG_TEXT].product_transform(emission, held)

        before, after = emission.splitlines(), faulted.splitlines()
        changed = [(a.strip(), b.strip()) for a, b in zip(before, after, strict=True) if a != b]
        assert changed == expected

    @pytest.mark.parametrize(
        ("body", "expected"),
        [
            # An existing text reworded: the line is the change's, and it is the one cut.
            (
                _HUD_BASELINE.replace('"RANK 1"', '"Level 1 of 9"'),
                _HUD_BASELINE.replace('"RANK 1"', '"Level 1 of"'),
            ),
            # A text added on a line the product's file already has elsewhere: nothing to cut.
            (
                _HUD_BASELINE.replace("return level", 'level.Text = "RANK 1"\n    return level'),
                None,
            ),
        ],
        ids=["an existing text reworded", "a line the product already has"],
    )
    def test_a_reworded_text_is_the_changes_and_a_repeated_line_is_the_products(
        self, body, expected
    ):
        """The two edges of "a line the product holds". Bugs caught: a text the change reworded
        skipped as the product's, so the criterion that reads the new wording never meets the
        defect; and a line the product already has cut because it appears a second time."""
        cut = _luau_text_drops_a_word(_HUD_PATH, body, {_HUD_PATH: _HUD_BASELINE})

        assert cut == (expected or body)

    @pytest.mark.parametrize(
        ("config", "refused"),
        [
            ({**_PLAYED, DECLARATION_KEY: [_WRONG_TEXT]}, None),
            (
                {"development_profile": "fullstack_fastapi_react", DECLARATION_KEY: [_WRONG_TEXT]},
                "transform a file shape this cycle's stack does not emit",
            ),
            ({DECLARATION_KEY: [_WRONG_TEXT]}, "transform a file shape this cycle's stack"),
        ],
        ids=["a played product", "a web stack", "no profile named"],
    )
    def test_it_is_declared_only_where_a_play_scenario_would_read_it(self, config, refused):
        """Bug caught: the fault declared on a cycle whose product is never played, where it
        cuts nothing a verifier reads and the diagnostic reports a green cycle."""
        if refused:
            with pytest.raises(UnreachableFault, match=refused):
                validate_declaration(config)
            return
        assert validate_declaration(config) == (_WRONG_TEXT,)

    async def _develop(self, declaration, inputs=None, emission=_LUAU_EMISSION):
        import time
        from unittest.mock import AsyncMock, MagicMock

        from squadops.capabilities.handlers.cycle.develop import DevelopmentDevelopHandler
        from squadops.llm.models import ChatMessage

        ctx = MagicMock()
        ctx.task_id = "task-run_ab12cd34-m000-development.develop"
        ctx.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=emission)
        )
        ctx.ports.llm_observability = None
        ctx.correlation_context = None
        _message, content = await DevelopmentDevelopHandler()._llm_call(
            ctx,
            [ChatMessage(role="user", content="build it")],
            {},
            inputs=inputs or {},
            started=time.perf_counter(),
            apply_fault=True,
            fault_config=declaration,
        )
        return content

    async def test_the_developers_first_emission_takes_it_and_its_repair_runs_clean(self, caplog):
        """Wiring, entered at ``_llm_call`` on the real develop handler, the seam its emission
        passes. Bugs caught: the declaration validating and the fault never reaching the
        developer's emission; or the re-dispatch after the scenario fails taking it again, so
        the repair can never be seen passing the same scenario."""
        declared = {**_PLAYED, DECLARATION_KEY: [_WRONG_TEXT]}

        with caplog.at_level("WARNING"):
            first = await self._develop(declared)
        again = await self._develop(declared, {"prior_attempts": 1})
        control = await self._develop(_PLAYED)

        assert "label.Text = `{lives} lives` --" in first
        assert any(
            f"fault_injection: APPLIED {_WRONG_TEXT}" in r.getMessage() for r in caplog.records
        )
        assert again == _LUAU_EMISSION
        assert control == _LUAU_EMISSION

    @pytest.mark.parametrize(
        "inputs",
        [
            {"source_repository": {"existing_files": {_HUD_PATH: _HUD_BASELINE}}},
            {"acceptance_workspace_files": {_HUD_PATH: _HUD_BASELINE}},
            {
                "acceptance_workspace_files": {_HUD_PATH: "an older copy of the script"},
                "source_repository": {"existing_files": {_HUD_PATH: _HUD_BASELINE}},
            },
        ],
        ids=["the files the task names", "the accepted tree", "both, the task's own winning"],
    )
    async def test_the_developer_is_cut_on_the_text_it_added_as_its_own_inputs_show_the_product(
        self, inputs, caplog
    ):
        """Wiring for #3208, entered at ``_llm_call`` on the real develop handler with the
        inputs dispatch gives it. Bugs caught: the product's text never reaching the fault, so
        the level label is cut as it was live; and the log not saying which line was cut, so
        the record of a diagnostic that proved nothing can't show why."""
        emission = f"Done.\n\n```luau:{_HUD_PATH}\n{_HUD_CANDIDATE}```\n"
        declared = {**_PLAYED, DECLARATION_KEY: [_WRONG_TEXT]}

        with caplog.at_level("WARNING"):
            first = await self._develop(declared, inputs, emission)

        assert 'hint.Text = "The tower is"\n' in first
        assert 'level.Text = "RANK 1"\n' in first
        applied = [r.getMessage() for r in caplog.records if "APPLIED" in r.getMessage()]
        assert len(applied) == 1
        assert applied[0].endswith(
            "First line changed: 'hint.Text = \"The tower is waiting\"' -> "
            "'hint.Text = \"The tower is\"'"
        )

    async def test_an_emission_that_adds_no_text_reads_did_not_bite(self, caplog):
        """Bug caught: the product's own script, handed back unchanged, cut on a text it
        already held, and the diagnostic reading as an exercise."""
        emission = f"```luau:{_HUD_PATH}\n{_HUD_BASELINE}```\n"
        declared = {**_PLAYED, DECLARATION_KEY: [_WRONG_TEXT]}
        inputs = {"source_repository": {"existing_files": {_HUD_PATH: _HUD_BASELINE}}}

        with caplog.at_level("WARNING"):
            out = await self._develop(declared, inputs, emission)

        assert out == emission
        assert any(
            f"fault_injection: DID NOT BITE {_WRONG_TEXT}" in r.getMessage() for r in caplog.records
        )

    @pytest.mark.parametrize(
        ("delivered", "expected"),
        [
            # The pass wrote the script again, the text whole: the cut is put back, once.
            (_HUD_CANDIDATE, _HUD_CANDIDATE.replace("The tower is waiting", "The tower is")),
            # The pass carried the cut script: a second word is not taken.
            (
                _HUD_CANDIDATE.replace("The tower is waiting", "The tower is"),
                _HUD_CANDIDATE.replace("The tower is waiting", "The tower is"),
            ),
        ],
        ids=["the pass restored the text", "the pass carried the cut"],
    )
    async def test_a_self_evaluation_pass_hands_on_the_one_cut_and_no_other(
        self, delivered, expected
    ):
        """The hold (#1716) for a fault that reads the product. Bugs caught: the per-file cut
        run again after each pass, which takes a further word every time and cuts every other
        script's text too; and a pass that rewrote the script delivering it repaired, so the
        scenario never meets the defect."""
        task_id = "task-run_ab12cd34-m000-development.develop"
        declared = {**_PLAYED, DECLARATION_KEY: [_WRONG_TEXT]}
        inputs = {"source_repository": {"existing_files": {_HUD_PATH: _HUD_BASELINE}}}
        await self._develop(declared, inputs, f"```luau:{_HUD_PATH}\n{_HUD_CANDIDATE}```\n")
        rules = 'return { text = "Welcome back climber" }\n'
        artifacts = [
            {"name": _HUD_PATH, "content": delivered},
            {"name": "src/Shared/Modules/Rules.luau", "content": rules},
        ]

        held = held_through_pass(
            artifacts,
            handler_name="development_develop_handler",
            task_id=task_id,
            resolved_config=declared,
            inputs=inputs,
            pass_index=1,
        )

        assert [a["content"] for a in held] == [expected, rules]

    def test_a_task_that_took_no_cut_is_not_held(self):
        """Bug caught: a pass in a task the fault never bit (or in a process that didn't run
        its emission) cut by a per-file rule, on whatever text it found."""
        declared = {**_PLAYED, DECLARATION_KEY: [_WRONG_TEXT]}
        artifacts = [{"name": _HUD_PATH, "content": _HUD_CANDIDATE}]

        held = held_through_pass(
            artifacts,
            handler_name="development_develop_handler",
            task_id="task-run_ffffffff-m000-development.develop",
            resolved_config=declared,
            inputs={},
            pass_index=1,
        )

        assert held is artifacts


_REUSED_ANCHOR = "proposal_reuses_inherited_anchor"


@pytest.mark.parametrize(
    ("profile", "fault"),
    [
        ("campaign-increment-source-wrong-text", _WRONG_TEXT),
        ("campaign-increment-source-reused-anchor", _REUSED_ANCHOR),
    ],
)
def test_a_diagnostic_profile_is_the_source_increment_with_its_fault_and_nothing_else(
    profile, fault
):
    """Bug caught: `campaign-increment-source` changing and its diagnostic copy not, so the
    diagnostic runs on a cycle that differs from a real increment in more than the fault."""
    from squadops.contracts.cycle_request_profiles import load_profile

    plain = dict(load_profile("campaign-increment-source").defaults)
    faulted = dict(load_profile(profile).defaults)

    assert faulted.pop(DECLARATION_KEY) == [fault]
    assert faulted == plain


_TOTALS_PAGE = {"route": "/totals", "anchor": "totals-view", "testids": ["totals-view", "t-row"]}


def _change_request(*criteria: str) -> str:
    """A proposer's answer: prose, then one fenced change request with ``criteria``."""
    body = 'kind: feature\nfootprint:\n  - "web/**"\ncriteria:\n' + "".join(criteria)
    return f"I looked at the pages first.\n\n```yaml:change_request.yaml\n{body}```\n"


def _page_criterion(identity: str, surface: str, anchor: str | None) -> str:
    named = f"    anchor: {anchor}\n" if anchor else ""
    return (
        f"  - id: {identity}\n    surface_kind: client_route\n"
        f'    surface: "{surface}"\n{named}    observable: "the page shows it"\n'
    )


def _launched_with(*pages: dict) -> dict:
    return {DECLARATION_KEY: [_REUSED_ANCHOR], "campaign_proposal": {"inherited_pages": [*pages]}}


def _proposal_fault(content: str, resolved_config: dict) -> object:
    return inject(
        content,
        handler_name="strategy_propose_increment_handler",
        task_id="task-run_1-m001-strategy.propose_increment",
        resolved_config=resolved_config,
    )


def test_the_reused_anchor_fault_changes_the_added_pages_anchor_line_and_no_other_byte():
    """#3605. The proposal changes the inherited page itself, then adds a page. Bugs caught: the
    first anchor in the file replaced, which is the inherited page naming its own anchor, so the
    rails take it and the diagnostic shows nothing; or the request re-serialised, so the answer
    the rails read differs from the model's in more than the fault."""
    answer = _change_request(
        _page_criterion("R1", "/totals", "totals-view"),
        _page_criterion("R2", "/summary", "summary-view"),
    )

    faulted = _proposal_fault(answer, _launched_with(_TOTALS_PAGE))

    assert faulted == answer.replace("    anchor: summary-view\n", '    anchor: "totals-view"\n')
    assert faulted != answer


@pytest.mark.parametrize(
    ("answer", "resolved_config"),
    [
        (_change_request(_page_criterion("R1", "/summary", "summary-view")), _launched_with()),
        (
            _change_request(_page_criterion("R1", "/summary", "summary-view")),
            {DECLARATION_KEY: [_REUSED_ANCHOR]},
        ),
        (
            _change_request(_page_criterion("R1", "/totals", "totals-view")),
            _launched_with(_TOTALS_PAGE),
        ),
        (
            _change_request(_page_criterion("R1", "/summary", None)),
            _launched_with(_TOTALS_PAGE),
        ),
        (
            _change_request(_page_criterion("R1", "/summary", "totals-view")),
            _launched_with(_TOTALS_PAGE),
        ),
        ("I could not find a change to propose.", _launched_with(_TOTALS_PAGE)),
        ("```yaml:change_request.yaml\ncriteria: [unclosed\n```\n", _launched_with(_TOTALS_PAGE)),
    ],
    ids=[
        "the launch bound no inherited page",
        "the launch bound no proposal block",
        "the only page criterion is on the inherited page's own route",
        "the added page names no anchor",
        "the added page already names the inherited anchor",
        "the answer holds no change request",
        "the change request doesn't parse",
    ],
)
def test_the_reused_anchor_fault_leaves_an_answer_it_has_nothing_to_act_on(answer, resolved_config):
    """The edges, each returned byte for byte, which the injector logs as DID NOT BITE. Bug
    caught: a fault that raises on an answer it can't read fails the task for a reason no
    proposer produced, and one that edits a change to the inherited page itself breaks a
    request the rails take."""
    assert _proposal_fault(answer, resolved_config) == answer


_CLIENT_STOPS = "luau_client_throws_at_start"


class TestTheClientThatStopsAtStart:
    """#3222, the 2.8.1 plan's item 5: a candidate whose client throws where Roblox loads it, so
    its plays read setup_failed (not executed) and the Campaign routes §10 row 8."""

    def test_the_first_client_script_throws_after_its_leading_comments(self):
        """Bugs caught: the throw landing in a shared module a headless spec loads (the spec
        fails, the cycle reads rejected and routes row 12, not row 8); landing above a
        ``--!strict`` directive, which must stay first; or in a spec."""
        emission = _LUAU_EMISSION.replace(
            "```luau:src/Client/UI/HUD.local.luau\n",
            "```luau:src/Client/UI/HUD.local.luau\n--!strict\n",
        )
        faulted = FAULTS[_CLIENT_STOPS].transform(emission)

        client = faulted.split("```luau:src/Client/UI/HUD.local.luau\n")[1].split("```")[0]
        assert client.split("\n")[:3] == [
            "--!strict",
            '-- shows "5 lives left" for a player with five lives',
            LUAU_CLIENT_THROW,
        ]
        assert faulted.replace(LUAU_CLIENT_THROW + "\n", "", 1) == emission

    def test_the_throw_fires_only_where_game_is_the_engines_instance(self):
        """Bug caught: a guard the headless loader satisfies. the first played product's loader builds ``game``
        as a table, which ``typeof`` reads ``"table"``; only Roblox's DataModel reads
        ``"Instance"``."""
        assert LUAU_CLIENT_THROW.startswith('if typeof(game) == "Instance" then error(')
        assert "__squadops_injected_fault__" in LUAU_CLIENT_THROW

    def test_the_thrown_error_names_the_run_it_was_injected_in(self):
        """#3272. Bugs caught: the mark left unset where a cycle's emission is really faulted, so
        two runs throw the same text and a repair's prompt that quotes an older run's error
        reads as told about this one; a mark that differs between two tasks of one run, which a
        reader working it out from a task id couldn't match; the squad's own text rewritten."""
        first = _inject(_LUAU_EMISSION, "task-run_0a1b-m003-development.develop", [_CLIENT_STOPS])
        again = _inject(_LUAU_EMISSION, "task-run_0a1b-m004-development.develop", [_CLIENT_STOPS])
        other = _inject(_LUAU_EMISSION, "task-run_9f9f-m003-development.develop", [_CLIENT_STOPS])

        mark = run_mark("task-run_0a1b-m000-qa.run_remote_operation")
        assert re.fullmatch(r"run mark [0-9a-f]{12}", mark)
        thrown = LUAU_CLIENT_THROW.replace(RUN_MARK_UNSET, mark)
        assert first.replace(thrown + "\n", "", 1) == _LUAU_EMISSION
        assert again == first
        assert run_mark("task-run_9f9f-m003-development.develop") != mark
        assert mark not in other and RUN_MARK_UNSET not in other

    def test_a_change_with_no_client_script_is_unchanged(self):
        """Inert, not mis-aimed: with no client script the fault reads unapplied, which the
        diagnostic's reading 1 refuses, rather than landing where a spec meets it."""
        server_only = _LUAU_EMISSION.split("```luau:src/Client")[0]

        assert FAULTS[_CLIENT_STOPS].transform(server_only) == server_only

    @pytest.mark.parametrize(
        ("declared", "carried"),
        [
            ([_CLIENT_STOPS], []),
            ([_WRONG_TEXT], [_WRONG_TEXT]),
            (f"{_CLIENT_STOPS},{_WRONG_TEXT}", [_WRONG_TEXT]),
            (None, []),
        ],
    )
    def test_a_repair_cycle_carries_every_fault_but_one_meant_for_the_first_candidate(
        self, declared, carried
    ):
        """Bug caught: the repair cycle, launched under the increment's profile, building the
        same throw into its candidate, so no Campaign repair can pass; or the filter dropping a
        fault a bound cycle should keep."""
        assert bound_cycle_faults(declared) == carried


def test_the_client_stops_profile_is_the_source_increment_with_the_fault_and_no_correction():
    """Bug caught: `campaign-increment-source` changing and its row-8 diagnostic copy not, so the
    diagnostic runs on a cycle that differs from a real increment in more than its two keys."""
    from squadops.contracts.cycle_request_profiles import load_profile

    plain = dict(load_profile("campaign-increment-source").defaults)
    faulted = dict(load_profile("campaign-increment-source-client-stops").defaults)

    assert faulted.pop(DECLARATION_KEY) == [_CLIENT_STOPS]
    assert (faulted.pop("max_correction_attempts"), plain.pop("max_correction_attempts")) == (0, 3)
    assert faulted == plain


_CLIENT_STALLS = "luau_client_stalls_at_start"


class TestTheClientThatNeverFinishesStarting:
    """#3284, the 2.9 certification window's case 10: a setup failure SIP-0117 R5.32 must not
    attribute, because the candidate raises nothing for its provider to name."""

    def test_the_first_client_script_waits_where_the_throw_would_be_and_raises_nothing(self):
        """Bugs caught: a stall that raises (a script error is named, the failure is attributed
        and case 10 reads as case 9); one the headless loader meets, so the product's specs hang;
        or one with no marker, which a diff reads as the squad's own line."""
        from squadops.capabilities.handlers.fault_injection import LUAU_CLIENT_STALL

        emission = _LUAU_EMISSION.replace(
            "```luau:src/Client/UI/HUD.local.luau\n",
            "```luau:src/Client/UI/HUD.local.luau\n--!strict\n",
        )
        faulted = FAULTS[_CLIENT_STALLS].transform(emission)

        client = faulted.split("```luau:src/Client/UI/HUD.local.luau\n")[1].split("```")[0]
        assert client.split("\n")[:3] == [
            "--!strict",
            '-- shows "5 lives left" for a player with five lives',
            LUAU_CLIENT_STALL,
        ]
        assert faulted.replace(LUAU_CLIENT_STALL + "\n", "", 1) == emission
        assert LUAU_CLIENT_STALL.startswith('if typeof(game) == "Instance" then while true do ')
        assert "error(" not in LUAU_CLIENT_STALL and "assert(" not in LUAU_CLIENT_STALL
        code, _, comment = LUAU_CLIENT_STALL.partition(" -- ")
        assert "__squadops_injected_fault__" in comment and "__squadops" not in code

    def test_a_change_with_no_client_script_is_unchanged(self):
        server_only = _LUAU_EMISSION.split("```luau:src/Client")[0]

        assert FAULTS[_CLIENT_STALLS].transform(server_only) == server_only

    def test_a_campaigns_repair_cycle_is_built_without_it(self):
        """Bug caught: the stall carried into the repair cycle row 8 launches, so the Campaign's
        repair can never be read."""
        assert bound_cycle_faults([_CLIENT_STALLS]) == []


@pytest.mark.parametrize(
    ("profile", "fault"),
    [
        ("campaign-increment-source-client-stops-corrected", _CLIENT_STOPS),
        ("campaign-increment-source-client-stalls", _CLIENT_STALLS),
    ],
)
def test_each_certification_diagnostic_is_the_source_increment_with_its_fault_and_nothing_else(
    profile, fault
):
    """#3284. Bug caught: a diagnostic profile that differs from a real increment in more than
    its fault, in-run correction above all: with correction off, case 9 would read as the row-8
    diagnostic and case 10 would show nothing about a correction not being spent."""
    from squadops.contracts.cycle_request_profiles import load_profile

    plain = dict(load_profile("campaign-increment-source").defaults)
    faulted = dict(load_profile(profile).defaults)

    assert faulted.pop(DECLARATION_KEY) == [fault]
    assert faulted["max_correction_attempts"] == plain["max_correction_attempts"] == 3
    assert faulted == plain


@pytest.mark.parametrize(
    ("profile", "carried"),
    [
        ("campaign-increment-source-client-stops", []),
        ("campaign-increment-source-client-stops-corrected", []),
        ("campaign-increment-source-client-stalls", []),
        ("campaign-increment-source-wrong-text", [_WRONG_TEXT]),
        # #3605: a repair or a retry runs no proposal, so there is nothing of it to carry.
        ("campaign-increment-source-reused-anchor", []),
        # #3452: the seeded rule's recovery is the run's own correction. A Campaign's repair or
        # retry of the increment builds without it.
        ("campaign-increment-source-wrong-rule", []),
    ],
)
@pytest.mark.parametrize("kind_name", ["REPAIR", "RETRY"])
def test_a_campaigns_repair_and_retry_launch_states_the_faults_it_carries(
    profile, carried, kind_name
):
    """#3222, entered at ``bound_launch``, which builds every Campaign repair and retry. Bug
    caught: the repair cycle of the row-8 diagnostic built with the same client throw, so the
    repair the diagnostic is about could never pass; or the wrong-text fault, whose repair runs
    in the same cycle, losing its declaration on a bound one."""
    from squadops.campaigns.launch_requests import bound_launch
    from squadops.campaigns.models import CycleKind
    from tests.unit.campaigns.builders import campaign, policy

    launched = bound_launch(
        campaign(policy=policy(proposal_profile=profile)),
        CycleKind[kind_name],
        {"proposal_id": "prop_1"},
        plan_artifact_refs=[],
        contract_ref=None,
    )

    # An override equal to the profile's default isn't restated, so the cycle resolves it from
    # the profile: read what it resolves to.
    from squadops.contracts.cycle_request_profiles import load_profile

    overrides = launched.cycle_request["body"]["execution_overrides"]
    resolved = overrides.get(DECLARATION_KEY, load_profile(profile).defaults[DECLARATION_KEY])
    assert resolved == carried


# --- the certification's seeded gameplay defect (#3452) ----------------------------------------

_WRONG_RULE = "luau_rule_number_off_by_one"


def _seeded(stated: int) -> str:
    """What the fault leaves where a rule stated ``stated`` (#3491): one more where the engine
    runs the script, and the stated number under a headless loader."""
    return f'(if typeof(game) == "Instance" then {stated + 1} else {stated})'


_SEEDED_MARK = " -- __squadops_injected_fault__ (#3491)"
_RULE_EMISSION = """```luau:src/Shared/Modules/KettleRules.luau
local KettleRules = {}
KettleRules.MAX_HEAT = 90
return KettleRules
```

```luau:src/Client/UI/KettleHud.client.luau
local bar = Instance.new("Frame")
bar.Size = UDim2.new(0, 200, 0, 12)
local shownSteps = 4
```

```luau:src/Server/Kettle.server.luau
-- Each pour pays 5 steam.
local STEAM_PER_POUR = 5
print("pours pay 5")
```

```luau:tests/KettleRules.spec.luau
test("caps the heat", function() check.equal(KettleRules.MAX_HEAT, 90) end)
```
"""


class TestThePlayedProductsWrongRuleFault:
    """The 2.10 certification seeds one gameplay defect: a rule that plays and is wrong, which a
    play's assertion meets as an executed failure. The names here are an invented game's."""

    def test_the_server_scripts_first_rule_number_is_raised_by_one_and_nothing_else_moves(self):
        """Bugs caught: the number changed in a comment, a text or a spec (applied and inert);
        the shared module or the client's layout changed while a server script held a rule, so
        a headless spec meets it and no play does, or nothing a player meets changes at all."""
        faulted = FAULTS[_WRONG_RULE].transform(_RULE_EMISSION)

        before, after = _RULE_EMISSION.splitlines(), faulted.splitlines()
        assert [(a, b) for a, b in zip(before, after, strict=True) if a != b] == [
            ("local STEAM_PER_POUR = 5", f"local STEAM_PER_POUR = {_seeded(5)}{_SEEDED_MARK}")
        ]

    @pytest.mark.parametrize(
        ("path", "body", "expected"),
        [
            ("src/Server/A.luau", "gold += 10 * streak\n", f"gold += {_seeded(10)} * streak{_SEEDED_MARK}\n"),
            ("src/Server/A.luau", "if turns >= 20 then open() end\n", f"if turns >= {_seeded(20)} then open() end{_SEEDED_MARK}\n"),
            ("src/Shared/R.luau", "return heat * 3\n", f"return heat * {_seeded(3)}{_SEEDED_MARK}\n"),
            # A line with its own comment keeps it, and the marker follows.
            ("src/Server/A.luau", "local PAY = 5 -- per pour\n", f"local PAY = {_seeded(5)} -- per pour{_SEEDED_MARK}\n"),
            # Left alone: what places, sizes, colours or times; a text; a comment; an index; a
            # decimal; 0 and 1; a loop's bound; part of a name; a bare call; a spec; not Luau.
            ("src/Server/A.luau", "frame.Size = UDim2.new(0, 200, 0, 50)\n", None),
            ("src/Server/A.luau", "part.Color = Color3.fromRGB(255, 40, 40)\n", None),
            ("src/Client/A.luau", "label.TextSize = 22\nlabel.ZIndex = 5\n", None),
            ("src/Server/A.luau", "task.wait(3)\n", None),
            ("src/Server/A.luau", 'label.Text = "Wave 3 of 5"\n', None),
            ("src/Server/A.luau", "-- pays 5 steam\nlocal x = y\n", None),
            ("src/Server/A.luau", "local first = items[2]\n", None),
            ("src/Server/A.luau", "local rate = 2.5\n", None),
            ("src/Server/A.luau", "local n = 0\nlocal on = 1\n", None),
            ("src/Server/A.luau", "for i = 1, 10 do end\n", None),
            ("src/Server/A.luau", "local x2 = base\nlocal COST = 0x1F\n", None),
            ("src/Server/A.luau", "print(5)\n", None),
            ("tests/A.spec.luau", "local expected = 5\n", None),
            ("src/app.py", "REWARD = 5\n", None),
        ],
        ids=[
            "arithmetic", "a comparison", "a returned value", "a line with a comment",
            "a size", "a colour", "a shown property", "a wait", "a text", "a comment", "an index", "a decimal",
            "zero and one", "a loop's bound", "part of a name and a hex literal", "a bare call",
            "a spec", "not luau",
        ],
    )  # fmt: skip
    def test_one_file_is_changed_only_where_a_rule_states_a_number(self, path, body, expected):
        assert _luau_rule_number_changed(path, body) == (expected or body)

    def test_the_order_is_server_then_client_then_shared_and_an_emission_with_no_rule_isnt_changed(
        self,
    ):
        """The fallbacks, and the edge that must read as DID NOT BITE. Bugs caught: an emission
        with no rule's number returned changed, so a run reads as seeded when it wasn't; the
        shared module taken before a client script, so a spec meets the defect first."""
        no_server = _RULE_EMISSION.replace("local STEAM_PER_POUR = 5", "local pays = rules.pay")
        shared_only = no_server.replace("local shownSteps = 4", "local shown = rules.steps")
        ruleless = shared_only.replace("KettleRules.MAX_HEAT = 90", "KettleRules.MAX_HEAT = cap")

        assert f"local shownSteps = {_seeded(4)}" in FAULTS[_WRONG_RULE].transform(no_server)
        after = FAULTS[_WRONG_RULE].transform(shared_only)
        assert f"KettleRules.MAX_HEAT = {_seeded(90)}" in after
        # The spec's own 90 is untouched, and under a headless loader the module still reads 90
        # (#3491): the spec passes, and the play is the check that meets 91.
        assert "check.equal(KettleRules.MAX_HEAT, 90)" in after
        assert FAULTS[_WRONG_RULE].transform(ruleless) == ruleless

    @pytest.mark.parametrize(
        ("held", "expected"),
        [
            (
                "local STEAM_PER_POUR = 5\n",
                [("local REFILL_AT = 30", f"local REFILL_AT = {_seeded(30)}{_SEEDED_MARK}")],
            ),
            # A path the product doesn't hold is a new file: its first rule is the change's.
            (
                None,
                [
                    (
                        "local STEAM_PER_POUR = 5",
                        f"local STEAM_PER_POUR = {_seeded(5)}{_SEEDED_MARK}",
                    )
                ],
            ),
            # The file as the product holds it: no rule in it is the change's.
            ("local STEAM_PER_POUR = 5\nlocal REFILL_AT = 30\n", []),
        ],
        ids=["a rule added to an existing script", "a new script", "nothing added"],
    )
    def test_a_rule_the_product_already_holds_is_left_and_the_one_the_change_adds_is_raised(
        self, held, expected
    ):
        """#3208's lesson, for numbers: the first rule in a file is usually an existing one, which
        no criterion of this change reads. Bug caught: the fault landing there, every scenario
        passing, and the run reading as seeded and clean."""
        path = "src/Server/Kettle.server.luau"
        body = "local STEAM_PER_POUR = 5\nlocal REFILL_AT = 30\n"
        emission = f"```luau:{path}\n{body}```\n"
        product = {path: held} if held is not None else {}

        faulted = FAULTS[_WRONG_RULE].product_transform(emission, product)

        before, after = emission.splitlines(), faulted.splitlines()
        assert [(a, b) for a, b in zip(before, after, strict=True) if a != b] == expected


class TestTheSeededNumberIsWrongOnlyWhereTheEngineRunsIt:
    """#3491: the 2.10 rehearsal's seeded number was read by a headless criterion 81 seconds
    after the emission, repaired there, and no play ever met it."""

    @pytest.mark.parametrize(
        "loaders_game",
        ["", "game = {}\n", "game = { GetService = function() return {} end }\n"],
        ids=["no game", "a table for game", "a table with the engine's own method"],
    )
    def test_a_headless_loader_reads_the_number_the_rule_stated(self, lune, tmp_path, loaders_game):
        """Runs the seeded module under Lune, as a product's headless spec would load it. Bug
        caught: an engine test a loader's stand-in for ``game`` also satisfies (``game ~= nil``,
        a method's presence), so the headless suite reads the raised number first again."""
        import subprocess

        seeded = FAULTS[_WRONG_RULE].transform(_RULE_EMISSION.split("```luau:src/Client")[0])
        module = seeded.split("\n", 1)[1].rsplit("```", 1)[0]
        assert _seeded(90) in module
        (tmp_path / "KettleRules.luau").write_text(module, encoding="utf-8")
        spec = tmp_path / "spec.luau"
        spec.write_text(
            f'{loaders_game}local rules = require("./KettleRules")\nprint(rules.MAX_HEAT)\n',
            encoding="utf-8",
        )

        ran = subprocess.run(
            [lune, "run", str(spec)], capture_output=True, text=True, timeout=60, check=False
        )

        assert (ran.returncode, ran.stdout.strip(), ran.stderr) == (0, "90", "")

    def test_the_injector_seeds_the_first_development_emission_and_no_later_one(self, caplog):
        """The wiring test: enters at ``inject``, the emission seam's own call, with the fault
        declared as a Campaign's request profile declares it. Bugs caught: the fault declared
        and never applied to the development task; or applied to the repair as well, so the
        retest play fails on a number the repair had already put right."""
        from squadops.contracts.cycle_request_profiles import load_profile

        declared = load_profile("campaign-increment-source-wrong-rule").defaults[DECLARATION_KEY]
        config = {DECLARATION_KEY: declared, **_PLAYED}
        assert validate_declaration(config) == (_WRONG_RULE,)

        with caplog.at_level("INFO"):
            first = inject(
                _RULE_EMISSION,
                handler_name="development_develop_handler",
                task_id="task-run_x-m002-development.develop",
                resolved_config=config,
                inputs={},
            )
        repair = inject(
            _RULE_EMISSION,
            handler_name="development_develop_handler",
            task_id="task-run_x-m002-development.develop",
            resolved_config=config,
            inputs={"prior_attempts": [{"attempt": 1}]},
        )

        assert f"local STEAM_PER_POUR = {_seeded(5)}{_SEEDED_MARK}" in first
        assert repair == _RULE_EMISSION
        assert "APPLIED luau_rule_number_off_by_one" in caplog.text
        qa = inject(
            _RULE_EMISSION,
            handler_name="qa_test_handler",
            task_id="task-run_x-m006-qa.test",
            resolved_config=config,
            inputs={},
        )
        assert qa == _RULE_EMISSION


def test_the_wrong_rule_profile_is_the_source_increment_with_the_fault_and_a_correction_to_spend():
    """#3452. Bugs caught: the certification's seeded-defect Campaign running on a cycle that
    differs from a real increment in more than the seeded number; or with no in-run correction
    to spend, as the row-8 diagnostics' profiles have, so the defect could never be recovered
    in the run."""
    from squadops.contracts.cycle_request_profiles import load_profile

    plain = dict(load_profile("campaign-increment-source").defaults)
    faulted = dict(load_profile("campaign-increment-source-wrong-rule").defaults)

    assert faulted.pop(DECLARATION_KEY) == [_WRONG_RULE]
    assert faulted == plain
    assert faulted["max_correction_attempts"] >= 1
    assert FAULTS[_WRONG_RULE].scope is FaultScope.FIRST_ATTEMPT
