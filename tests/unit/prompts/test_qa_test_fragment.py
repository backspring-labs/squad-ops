"""Content pins for the qa.test task_type fragment (#877).

Roll 14 (cyc_25b4a9b0b637) died on a qa suite that fetched a live server, because
every guidance surface the author saw was stack-1-shaped: the fragment stated the
pytest discovery rule as universal and confined its no-live-server warning to jsdom
component tests. These tests pin the two properties the fix introduced — an
execution-environment rule that holds on every stack, and a discovery rule scoped
to the workspaces it is true of. A later edit that drops either re-opens the loss.
"""

from pathlib import Path

import pytest

pytestmark = [pytest.mark.domain_capabilities]

_FRAGMENT = (
    Path(__file__).resolve().parents[3]
    / "src"
    / "squadops"
    / "prompts"
    / "fragments"
    / "shared"
    / "task_type"
    / "task_type.qa.test.md"
).read_text(encoding="utf-8")


def _supplement(profile: str) -> str:
    from squadops.stacks.development_profiles import DEVELOPMENT_PROFILES

    return DEVELOPMENT_PROFILES[profile].test_prompt_supplement


def test_the_execution_environment_rule_exists_and_each_stack_names_its_in_process_idiom():
    """The one sentence that would have prevented roll 14: no application server is
    running during test execution, on any stack. Since #3147 the in-process alternative is
    named in each stack's own notes, so the prohibition still comes with a replacement
    strategy, in the runner's terms."""
    assert "## Execution Environment (hard rule)" in _FRAGMENT
    assert "No application server\nis running during test execution" in _FRAGMENT.replace("**", "")
    # stack #1's in-process client and stack #2's handler-import pattern, each on its own stack
    assert "TestClient" in _supplement("python_api")
    assert "TestClient" in _supplement("fullstack_fastapi_react")
    assert "from '@/app/api/runs/route'" in _supplement("nextjs_ts")


def test_the_execution_rule_precedes_the_discovery_contract():
    """Strategy before naming: the author must learn how the suite executes before
    the file-naming rules — a suite named perfectly but fetching localhost still
    fails every test."""
    assert _FRAGMENT.index("## Execution Environment") < _FRAGMENT.index("## Discovery Contract")


@pytest.mark.parametrize(
    ("profile", "pytest_rule"),
    [("python_cli", True), ("python_api", True), ("fullstack_fastapi_react", True),
     ("nextjs_ts", False), ("react_app", False), ("node_vitest", False)],
)  # fmt: skip
def test_the_pytest_discovery_rule_reaches_only_a_pytest_stack(profile, pytest_rule):
    """The old fragment stated 'Backend tests MUST be Python pytest files' as a universal hard
    rule (roll 14), then as a rule conditioned on the workspace's shape, shown to every stack
    (#3147). It is now said only to a stack whose suite pytest runs, and the TypeScript stack
    states its own collection rule."""
    assert ("pytest collects only files named `test_*.py`" in _supplement(profile)) is pytest_rule
    assert "pytest" not in _FRAGMENT
    assert "The runner collects nothing else." in _supplement("nextjs_ts")


class TestFillModeBriefInstructions:
    """#910 — the brief told the author two opposite things about the same slots."""

    @staticmethod
    def _brief() -> str:
        from pathlib import Path

        return (
            Path(__file__).resolve().parents[3]
            / "src/squadops/prompts/request_templates/request.qa_test_fill_mode_appendix.md"
        ).read_text(encoding="utf-8")

    def test_the_slot_list_reads_as_an_instruction_not_a_prohibition(self):
        """Bug caught: the heading over the fill list says not to test these behaviors.

        It read "Already covered deterministically (do not re-test these behaviors
        mechanically)" over the exact eight slots the brief then demands be filled.
        Window roll 3 left all eight unfilled, rolls 1 and 2 left some — a correction
        round lost per roll to an instruction the author was following.
        """
        brief = self._brief()
        heading = brief.split("{{slot_lines}}")[0].rsplit("\n\n", 1)[-1]

        assert "do not re-test" not in heading.lower(), (
            "the heading immediately above the slot list must not tell the author to "
            "skip them — that is the instruction roll 3 obeyed"
        )
        assert "fill" in heading.lower()

    def test_the_error_envelope_is_carried_and_shown_in_a_worked_example(self):
        """Bug caught: the brief's only body example is a success field.

        Four of eight slots are error behaviors. With no error-path example and no
        envelope statement, the author invents the field name — `body.error_code` on two
        consecutive window rolls.
        """
        brief = self._brief()

        assert "{{error_envelope}}" in brief
        assert "body.error.code" in brief

    def test_every_declared_variable_is_actually_substituted(self):
        """Bug caught: a variable declared in the frontmatter but never rendered, or
        rendered but undeclared — either leaves a literal `{{...}}` in the prompt or an
        unfilled fact, and both reach the agent silently."""
        import re

        import yaml

        brief = self._brief()
        header = brief.split("---")[1]
        meta = yaml.safe_load(header)
        declared = set(meta.get("required_variables") or []) | set(
            meta.get("optional_variables") or []
        )
        used = set(re.findall(r"\{\{(\w+)\}\}", brief))

        assert used == declared, f"declared={sorted(declared)} used={sorted(used)}"


class TestFillsAreEmittedFirst:
    """1.6.5 A (#998 ask 2, ordering half). Bug caught: the brief says fills come first
    in *priority* but nothing about emission ORDER, so the author wrote the additive file
    first, hit the completion cap, and lost every fill (1.6.4 set, roll 6)."""

    _APPENDIX = (
        Path(__file__).resolve().parents[3]
        / "src/squadops/prompts/request_templates/request.qa_test_fill_mode_appendix.md"
    )

    def test_the_order_rule_is_stated_and_precedes_the_additive_files_paragraph(self):
        text = self._APPENDIX.read_text()
        rule = text.index("**Order of emission: every fill block first, then any additive file.**")
        additive = text.index("The plan also asked for the file(s) below.")
        assert rule < additive
        assert "lands on an additive file" in text


class TestNoFurtherTestKeepsTheCriterionBound:
    """#1966's adopted qa half. "No further test" is legal only beside SIP-0109 §8.2's rule
    that every acceptance criterion still gets a test that fails without its behaviour. Bug
    caught: an edit that keeps the permission and drops its bound, so QA leaves a criterion
    untested and reads that as a correct answer."""

    _PLAN_REQUEST = (
        Path(__file__).resolve().parents[3]
        / "src/squadops/prompts/request_templates/request.qa_propose_plan_tasks.md"
    )

    def test_the_criterion_rule_precedes_the_permission_and_is_never_optional(self):
        criterion = _FRAGMENT.index(
            "Each acceptance criterion your task carries still gets its test"
        )
        permission = _FRAGMENT.index("writing no further test is a correct answer")
        assert criterion < permission
        assert "That is never optional." in _FRAGMENT[criterion:permission]
        assert _FRAGMENT.count("no further test") == 1

    def test_the_planning_request_permits_no_task_only_where_criteria_already_verify(self):
        text = self._PLAN_REQUEST.read_text()
        assert (
            "When the development tasks' acceptance criteria already verify a requirement, "
            "proposing no further qa task for it is a correct answer."
        ) in text
        assert text.count("no further qa task") == 1


class TestACriterionTestAssertsSomething:
    """#2933: a criterion test whose assertions sat in a loop over an empty collection passed on
    the head having checked nothing, and row 19 abandoned a real backlog item as already met. Each
    test reads the prompt as it is assembled or rendered for the live task, not the file alone, so
    the guidance can't be cut from what the model is shown."""

    def test_the_qa_task_states_the_rule_and_each_stack_shows_the_check_before_the_loop(self):
        from adapters.prompts.factory import create_prompt_repository
        from squadops.prompts.assembler import PromptAssembler

        prompt = PromptAssembler(create_prompt_repository(provider="filesystem")).assemble(
            role="qa", hook="task_start", task_type="qa.test"
        )
        text = prompt.content
        rule = text.index("A criterion's test asserts on something it has made sure is there")
        assert "Read the fixture the suite provides" in text[rule:]
        assert "assert the\n  collection holds what the case needs before looping" in text[rule:]
        # #3147: the worked example is each stack's own, in its runner's terms
        for profile in ("python_cli", "python_api", "fullstack_fastapi_react"):
            shown = _supplement(profile)
            guard = shown.index('assert orders, "the fixture yields orders"')
            assert guard < shown.index('assert all(order["status"]')
        for profile in ("nextjs_ts", "react_app", "node_vitest"):
            shown = _supplement(profile)
            guard = shown.index("expect(orders.length).toBeGreaterThan(0)")
            assert guard < shown.index("for (const order of orders)")

    async def test_a_qa_repair_keeps_the_suites_fixture_and_guards_its_loops(self):
        from adapters.prompts.factory import create_prompt_asset_source
        from squadops.prompts.renderer import RequestTemplateRenderer

        rendered = await RequestTemplateRenderer(
            create_prompt_asset_source(provider="filesystem")
        ).render(
            "request.qa_test_repair_failing_cases_appendix",
            {"case_lines": "- `t.test.js:4` › T2 — it failed", "case_count": "1"},
        )
        assert "Keep the suite's own fixtures." in rendered.content
        assert "fix the path" in rendered.content
        assert "asserts first that the collection isn't empty" in rendered.content
