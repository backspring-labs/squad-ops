"""What the analysis of one kind of failure is given that others aren't: the candidate's source for
a failed operation (#3521), and the question of which side is wrong for a failed suite (#3488).

Entered at ``DataAnalyzeFailureHandler.handle`` on the real templates, which is where the step's
inputs become the prompt the model reads.
"""

from __future__ import annotations

import pytest

from squadops.capabilities.handlers.impl.analyze_failure import DataAnalyzeFailureHandler
from tests.unit.capabilities._analysis_step import analysis_context

pytestmark = [pytest.mark.domain_capabilities]

_ANSWER = {
    "classification": "work_product",
    "analysis_summary": "map.luau line 2 returns false, so the opened assertion reads false.",
    "contributing_factors": ["open_map returns false"],
    "implicated_files": ["src/client/map.luau"],
}
_SOURCE = "local function open_map()\n\treturn false\nend\n"


async def test_the_candidates_source_reaches_the_prompt_after_the_evidence():
    """Bugs caught: the step's ``candidate_sources`` declared in the template and never passed
    (#1289's shape), so the model still reads no code; or a file the tree lacks dropped from
    the prompt instead of named."""
    sent: list = []
    result = await DataAnalyzeFailureHandler().handle(
        analysis_context(sent, _ANSWER),
        {
            "prd": "A map",
            "failure_evidence": {"error": "scenario:open-the-map:opens: observed 'false'"},
            "candidate_sources": [
                {"path": "src/client/map.luau", "content": _SOURCE},
                {"path": "src/client/menu.luau", "in_tree": False},
            ],
        },
    )

    prompt = sent[0][-1].content
    assert f"### src/client/map.luau\n\n```\n{_SOURCE}\n```" in prompt
    assert (
        "### src/client/menu.luau\n\n(The plan names this file. The candidate tree doesn't"
        in prompt
    )
    assert prompt.index("## Failure Evidence") < prompt.index("## The candidate's source")
    assert result.success, result.error
    assert result.outputs["implicated_files"] == ["src/client/map.luau"]


@pytest.mark.parametrize("sources", [None, []], ids=["not handed", "handed none"])
async def test_an_analysis_handed_no_source_is_asked_nothing_new(sources):
    """The control: a failure that isn't an operation's renders the prompt it always did."""
    sent: list = []
    inputs = {"prd": "A map", "failure_evidence": {"error": "x"}}
    if sources is not None:
        inputs["candidate_sources"] = sources

    await DataAnalyzeFailureHandler().handle(analysis_context(sent, _ANSWER), inputs)

    assert "The candidate's source" not in sent[0][-1].content


def _failed(task_type: str = "qa.test", *, suite: bool | None = False) -> dict:
    """The evidence of a failed task; ``suite`` is whether its suite passed, or ``None`` when it
    never ran. Another check failed beside it."""
    checks = [{"check": "vc-probe-runs-ordered", "passed": False}]
    if suite is not None:
        checks.append({"check": "tests_pass", "passed": suite, "exit_code": 0 if suite else 1})
    return {"failed_task_type": task_type, "validation_result": {"checks": checks}}


async def _analysed(answer: dict, evidence: dict) -> tuple[str, dict]:
    sent: list = []
    result = await DataAnalyzeFailureHandler().handle(
        analysis_context(sent, {**_ANSWER, **answer}),
        {"prd": "A map", "failure_evidence": evidence},
    )
    assert result.success, result.error
    return sent[0][-1].content, result.outputs


async def test_a_failed_suites_analysis_is_asked_which_side_is_wrong_after_the_evidence():
    """Bug caught: the question declared in the template and never passed, so the answer is always
    ``undetermined`` and every wrong test goes to the developer."""
    prompt, outputs = await _analysed({"wrong_side": "tests"}, _failed())

    assert prompt.index("## Failure Evidence") < prompt.index("## Which side is wrong")
    assert outputs["wrong_side"] == "tests"


@pytest.mark.parametrize(
    ("answer", "read"),
    [
        ("application", "application"),
        (" Tests ", "tests"),
        ("both", "undetermined"),
        (None, "undetermined"),
    ],
)
async def test_the_answer_is_one_of_three_and_a_wrong_one_never_costs_the_analysis(answer, read):
    """Bug caught: an answer outside the three refusing the whole analysis, which sends the round
    to a replan for want of one word."""
    _, outputs = await _analysed({"wrong_side": answer}, _failed())

    assert outputs["wrong_side"] == read
    assert outputs["analysis_summary"] == _ANSWER["analysis_summary"]


@pytest.mark.parametrize(
    "evidence",
    [_failed("development.develop"), _failed(suite=None), _failed(suite=True)],
    ids=["another role's task", "a suite that never ran", "a suite that passed"],
)
async def test_a_failure_with_one_side_is_not_asked_and_carries_no_answer(evidence):
    """The decision is shown the whole analysis. Bug caught: ``"wrong_side": "undetermined"`` put
    before it for a failure that has one side, or a volunteered answer routing a repair."""
    prompt, outputs = await _analysed({"wrong_side": "tests"}, evidence)

    assert "Which side is wrong" not in prompt
    assert "wrong_side" not in outputs
    assert "wrong_side" not in outputs["artifacts"][0]["content"]
