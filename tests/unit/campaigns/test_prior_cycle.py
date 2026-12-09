"""The prior-cycle brief (#1692; SIP-0109 §10a): a retry or a repair is told what the failed
cycle before it recorded — from its typed assessment, never a narrative — and every authoring stage
handed it shows it."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from squadops.campaigns.prior_cycle import (
    blocked_plays,
    brief_lines,
    evaluation_findings,
    prior_cycle_brief,
)
from squadops.cycles.cycle_assessment import (
    AssessorIdentity,
    AttributionReading,
    CycleEvidence,
    IndicatorState,
    RunRecord,
    assess,
)
from squadops.cycles.failure_attribution import Attribution, AttributionClass
from squadops.cycles.verification_integrity import CycleOutcome, RunVerdict

NOW = datetime(2026, 10, 2, tzinfo=UTC)


def _failed(cycle_id="cyc_inc"):
    run = RunRecord("run_impl", 2, "implementation", "completed", NOW, NOW)
    latest = assess(
        CycleOutcome(
            verdict=RunVerdict.REJECTED,
            verified=("frontend_build",),
            failed=("tests_pass",),
            unverified=(),
            run_count=1,
            criteria_verified=(),
            criteria_total=(),
        ),
        CycleEvidence(cycle_id=cycle_id, runs=(run,), verification_summary_runs=("run_impl",)),
        assessor=AssessorIdentity("2.0.0", None),
    )
    return dataclasses.replace(
        latest,
        attribution=AttributionReading(
            IndicatorState.OBSERVED,
            Attribution(
                primary=AttributionClass.ENVIRONMENT_OR_INFRASTRUCTURE_FAILURE, contributing=()
            ),
        ),
    )


def test_the_brief_is_the_failed_cycles_own_record():
    """Bugs caught: the successor told nothing (as blind as the cycle that failed), or told a
    failed check that never failed; an unaskable indicator read as "nothing failed"."""
    brief = prior_cycle_brief(_failed())

    assert brief["cycle_id"] == "cyc_inc"
    assert brief["verdict"] == "rejected"
    assert brief["failed_checks"] == ["tests_pass"]
    assert brief["primary_cause"] == str(AttributionClass.ENVIRONMENT_OR_INFRASTRUCTURE_FAILURE)
    assert brief["correction_movements"].startswith("unaskable: ")  # no run summary stored
    lines = brief_lines(brief)
    assert "- failed checks: `tests_pass`" in lines
    assert "why_failed" not in brief  # no stored reason: none is invented
    assert "- correction movements: not recorded (no_run_summary: run_impl)" in lines
    assert brief_lines(None) == "" and brief_lines({}) == ""


def test_why_each_check_failed_is_its_latest_runs_own_reason():
    """Bugs caught: an earlier run's superseded reason shown as the cause; a reason for a check
    the cycle did not fail (it passed in a later run) shown as a failure; a disputed check shown
    as an undisputed one; a whole runner log pasted in unbounded; reason text that closes the
    fence it is shown in."""
    from squadops.campaigns.prior_cycle import REASON_LIMIT
    from squadops.cycles.verification_integrity import Contest, FailedCheck

    log = "```\n" + "E" * (REASON_LIMIT + 50)
    brief = prior_cycle_brief(
        _failed(),
        [
            FailedCheck("tests_pass", "an earlier run's reason", True),
            FailedCheck("frontend_build", "failed once, passed later", True),
            FailedCheck(
                "tests_pass",
                log,
                True,
                contested=Contest(by="development", reason="the test is wrong"),
            ),
        ],
    )

    (why,) = brief["why_failed"]
    assert (why["check_id"], why["contested"]) == ("tests_pass", True)
    assert why["reason"].endswith(f"(cut at {REASON_LIMIT} of {len(log)} characters)")
    lines = brief_lines(brief)
    assert "`tests_pass`:\n````\n" in lines  # a longer fence than any backtick run inside
    assert "Its producer disputed `tests_pass`." in lines
    assert "an earlier run's reason" not in lines and "frontend_build" not in lines


def _play(
    scenario_id, outcome, *, errors=(), side="candidate", revision="rev_c", status="completed"
):
    """One stored play reading (``remote_execution.models.records_document``'s shape)."""
    return {
        "side": side,
        "source_revision": revision,
        "status": status,
        "scenario": {"scenario_id": scenario_id},
        "script_errors": [{"path": p, "line": n, "message": m} for p, n, m in errors],
        "assertions": [{"assertion_id": "a1", "outcome": outcome}],
    }


def _attribution(scenario_id, *, not_held=(), revision="rev_c"):
    """One stored ``setup_attribution.json`` (``SetupAttribution.document``'s shape)."""
    conditions = [
        {
            "condition": name,
            "holds": name not in dict(not_held),
            "evidence": dict(not_held).get(name, "read"),
        }
        for name in ("baseline_setup_met", "error_in_changed_footprint_file")
    ]
    return {
        "scenario_id": scenario_id,
        "candidate_revision": revision,
        "attributed": not not_held,
        "conditions": conditions,
        "errors": [],
    }


_THROW = ("src/Client/Dock.luau", 12, "attempt to call a nil value")


def test_a_blocked_play_carries_every_error_its_newest_reading_named_and_its_attribution():
    """#3272. Bugs caught: a baseline's reading, or a play a later correction got past, shown as
    what stopped the candidate; a play that executed and failed shown as a setup failure; an
    attribution read on another revision shown as this reading's; only the first error kept."""
    second = ("src/Client/Tide.luau", None, "Tide is not a valid member of Folder")
    plays = blocked_plays(
        [
            _play("S1", "setup_failed", errors=[("src/Old.luau", 1, "an earlier attempt's error")]),
            _play("S1", "setup_failed", errors=[_THROW, second]),
            _play(
                "S1",
                "setup_failed",
                errors=[("src/Base.luau", 3, "the baseline's")],
                side="baseline",
            ),
            _play("S2", "setup_failed", errors=[_THROW]),
            _play("S2", "passed"),
            _play("S3", "failed", errors=[_THROW]),
            _play("S4", "setup_failed"),
            _play("S5", "setup_failed", errors=[_THROW], status="failed"),
        ],
        [
            _attribution(
                "S1",
                not_held=[("baseline_setup_met", "the baseline's setup also failed")],
                revision="rev_old",
            ),
            _attribution("S1"),
            _attribution(
                "S4", not_held=[("error_in_changed_footprint_file", "the log named no error")]
            ),
        ],
    )

    assert plays == [
        {
            "scenario_id": "S1",
            "errors": [
                {
                    "path": "src/Client/Dock.luau",
                    "line": 12,
                    "message": "attempt to call a nil value",
                },
                {"path": "src/Client/Tide.luau", "line": None, "message": second[2]},
            ],
            "attribution": {"attributed": True, "not_held": []},
        },
        {
            "scenario_id": "S4",
            "errors": [],
            "attribution": {
                "attributed": False,
                "not_held": [
                    {
                        "condition": "error_in_changed_footprint_file",
                        "evidence": "the log named no error",
                    }
                ],
            },
        },
    ]


def test_a_cycle_with_no_play_stopped_at_setup_has_no_blocked_plays():
    """Bug caught: a brief that tells a repair its plays stopped at setup when none did, or that
    breaks on a stored document of another shape."""
    assert blocked_plays([_play("S1", "passed"), {"scenario": "not a mapping"}, {}], [{}]) == []


def test_the_brief_shows_each_blocked_play_its_errors_verbatim_and_what_was_attributed():
    """#3272. Bugs caught: the error's file and line dropped from the text; error text that
    closes its own fence; one error repeated under every scenario it stopped; a failure that
    wasn't attributed told to the repair as its own fault; and a play with no error left out,
    so the repair reads the list as complete."""
    fenced = ("src/Client/Dock.luau", 12, "expected ``` near 'end'")
    brief = prior_cycle_brief(_failed())
    brief["blocked_plays"] = blocked_plays(
        [
            _play("S1", "setup_failed", errors=[fenced]),
            _play("S2", "setup_failed", errors=[fenced]),
            _play("S3", "setup_failed"),
            _play("S4", "setup_failed", errors=[_THROW]),
        ],
        [
            _attribution("S1"),
            _attribution("S2"),
            _attribution(
                "S3", not_held=[("baseline_setup_met", "the baseline's setup also failed")]
            ),
        ],
    )

    lines = brief_lines(brief)

    assert "Plays that stopped at setup, before any assertion was read" in lines
    assert "`S1, S2`:\n````\nsrc/Client/Dock.luau line 12: expected ``` near 'end'\n````" in lines
    assert lines.count("expected ``` near 'end'") == 1
    assert (
        lines.count(
            "The run attributed it to this change: every condition of the attribution held."
        )
        == 1
    )
    assert "`S3`: its log named no script error." in lines
    assert (
        "The run did not attribute it to this change. Didn't hold: `baseline_setup_met` "
        "(the baseline's setup also failed). The record doesn't say this change caused it."
    ) in lines
    assert "`S4`:\n```\nsrc/Client/Dock.luau line 12: attempt to call a nil value\n```" in lines
    assert "The run recorded no attribution for it" in lines
    assert "Plays that stopped at setup" not in brief_lines(prior_cycle_brief(_failed()))


def test_a_blocked_play_says_when_the_runs_own_correction_left_the_candidate_as_it_was():
    """#3309. Bug caught: the successor told only that the failure was attributed, so it can't
    tell a failure nobody tried to repair from one whose repair never reached the tree. A play whose
    correction was never dispatched, or was applied, carries no such sentence."""
    told = (
        "correction attempt 0: the repair emitted no content (cap_exhausted) — nothing was "
        "applied, verified or retested"
    )
    brief = prior_cycle_brief(_failed())
    brief["blocked_plays"] = blocked_plays(
        [_play("S1", "setup_failed", errors=[_THROW]), _play("S2", "setup_failed")],
        [{**_attribution("S1"), "repair_not_applied": told}, _attribution("S2")],
    )

    assert [p["attribution"] for p in brief["blocked_plays"]] == [
        {"attributed": True, "not_held": [], "repair_not_applied": told},
        {"attributed": True, "not_held": []},
    ]
    lines = brief_lines(brief)
    assert (
        "The run attributed it to this change: every condition of the attribution held. The "
        "run's own correction of it left the candidate's files as they were. What the run "
        f"recorded of that repair: {told}"
    ) in lines
    assert lines.count("left the candidate's files as they were") == 1


async def _rendered(handler, inputs):
    from adapters.prompts.factory import create_prompt_asset_source
    from squadops.prompts.renderer import RequestTemplateRenderer

    sent: list[str] = []

    async def _llm_call(context, messages, chat_kwargs, **_):
        sent.append(messages[-1].content)
        return MagicMock(), "the document"

    handler._llm_call = _llm_call
    context = MagicMock()
    context.ports.request_renderer = RequestTemplateRenderer(
        create_prompt_asset_source("filesystem")
    )
    context.ports.prompt_service.assemble.return_value = MagicMock(content="sys", assembly_hash="h")
    await handler.handle(context, inputs)
    return sent[0]


async def test_a_retrys_framing_is_shown_the_failed_cycle():
    """Wiring, entered at the technical design's real ``handle()`` with the shipped assets. Bug
    caught: the brief carried on the envelope and absent from the prompt (#1845's shape)."""
    from squadops.capabilities.handlers.planning.framing import DevelopmentDesignPlanHandler

    prompt = await _rendered(
        DevelopmentDesignPlanHandler(),
        {
            "prd": "the PRD",
            "resolved_config": {},
            "prior_cycle_brief": brief_lines(prior_cycle_brief(_failed())),
        },
    )

    assert "THIS INCREMENT WAS ATTEMPTED BEFORE, AND FAILED" in prompt
    assert "- failed checks: `tests_pass`" in prompt


#: The authors a retry or a repair runs, and the template each one's brief renders into
#: (``None``: the qa author appends its sections to the focused prompt it builds).
_AUTHORS = {
    "development.design_plan": "request.planning_task_base",
    "qa.define_test_strategy": "request.planning_task_base",
    "governance.prepare_plan_authoring_brief": "request.planning_task_base",
    "development.propose_plan_tasks": "request.development_propose_plan_tasks",
    "qa.propose_plan_tasks": "request.qa_propose_plan_tasks",
    "strategy.propose_plan_guidance": "request.strategy_propose_plan_guidance",
    "development.develop": "request.development_develop.focused_build_task",
    "qa.test": None,
    "builder.assemble": "request.builder_assemble.build_assemble",
}


def test_the_registry_names_exactly_the_authors_handed_the_brief():
    """Entered at ``generate_task_plan``'s composer, keyed by the registry. Bugs caught: a brief
    handed to a task that does not author (the evaluator, the merger — prompt noise), or an
    author the registry forgot, which is never told."""
    from squadops.capabilities.context_assembly import CONTEXT_CONTRACTS
    from squadops.cycles.task_plan import _prior_cycle_inputs

    brief = prior_cycle_brief(_failed())
    bound = {"campaign_proposal": {"proposal_id": "p", "prior_cycle": brief}}
    flagged = {str(t) for t, c in CONTEXT_CONTRACTS.items() if c.prior_cycle_brief}

    assert flagged == set(_AUTHORS)
    for task_type in (*_AUTHORS, "qa.evaluate_increment", "governance.merge_plan"):
        handed = _prior_cycle_inputs(bound, task_type)
        assert handed == (
            {"prior_cycle_brief": brief_lines(brief)} if task_type in _AUTHORS else {}
        )
    assert _prior_cycle_inputs({"campaign_proposal": {"proposal_id": "p"}}, "qa.test") == {}
    assert _prior_cycle_inputs({}, "qa.test") == {}


@pytest.mark.parametrize("template_id", sorted({t for t in _AUTHORS.values() if t}))
def test_every_authors_template_declares_and_places_the_slot(template_id):
    """Declared and not placed, or placed and not declared, renders nothing while every
    handler-side test passes — the silent no-op this registry exists to close."""
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[3]
        / "src/squadops/prompts/request_templates"
        / f"{template_id}.md"
    )
    header, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
    assert "- prior_cycle_section" in header
    assert "{{prior_cycle_section}}" in body


async def test_a_retrys_proposers_are_shown_the_failed_cycle():
    """Wiring, entered at a proposer's real ``handle()``. Bug caught: the brief handed to a
    proposer whose handler never passes it to its template (the gap this test was written on)."""
    from adapters.prompts.factory import create_prompt_asset_source
    from squadops.capabilities.handlers.planning_tasks import DevelopmentProposePlanTasksHandler
    from squadops.prompts.renderer import RequestTemplateRenderer
    from tests.unit.capabilities.test_propose_plan_tasks import (
        _DEV_PROPOSAL_RESPONSE,
        _make_context,
        _seeded_inputs,
    )

    context = _make_context(_DEV_PROPOSAL_RESPONSE)
    context.ports.request_renderer = RequestTemplateRenderer(
        create_prompt_asset_source("filesystem")
    )
    inputs = {**_seeded_inputs(), "prior_cycle_brief": brief_lines(prior_cycle_brief(_failed()))}

    await DevelopmentProposePlanTasksHandler().handle(context, inputs)

    messages = context.ports.llm.chat_stream_with_usage.call_args.args[0]
    prompt = "\n".join(str(m.content) for m in messages)
    assert "THIS INCREMENT WAS ATTEMPTED BEFORE, AND FAILED" in prompt
    assert "- failed checks: `tests_pass`" in prompt


_SOURCES = {"my_app/main.py": "def main():\n    print('hello')\n"}


def _author_context(sent: list) -> MagicMock:
    from adapters.prompts.factory import create_prompt_asset_source
    from squadops.llm.models import ChatMessage
    from squadops.prompts.renderer import RequestTemplateRenderer

    async def _chat(messages, **kwargs):
        sent.append(messages)
        return ChatMessage(role="assistant", content="```python:a.py\nx = 1\n```\n")

    context = MagicMock()
    context.ports.llm.chat_stream_with_usage = AsyncMock(side_effect=_chat)
    context.ports.llm.default_model = "test-model"
    context.ports.prompt_service.get_system_prompt.return_value = MagicMock(
        content="system", assembly_hash="h"
    )
    context.ports.llm_observability = None
    context.ports.request_renderer = RequestTemplateRenderer(
        create_prompt_asset_source("filesystem")
    )
    context.correlation_context = None
    context.disputed_checks = []
    context.task_id = "task-1"
    return context


@pytest.mark.parametrize(
    ("handler", "inputs"),
    [
        ("develop", {"subtask_focus": "the limit", "expected_artifacts": ["a.py"]}),
        (
            "qa_test",
            {
                "artifact_contents": _SOURCES,
                "subtask_focus": "the limit suite",
                "expected_artifacts": ["tests/test_limit.py"],
            },
        ),
        (
            "builder",
            {
                "resolved_config": {"build_profile": "python_cli_builder"},
                "artifact_contents": _SOURCES,
            },
        ),
    ],
)
async def test_every_author_a_bound_cycle_runs_is_shown_the_failed_cycle(
    handler, inputs, monkeypatch
):
    """Wiring, entered at each implementation author's own ``handle()`` on the shipped templates,
    on the path a plan-driven task takes. A repair re-runs the approved plan, so these — not
    framing — are what it shows the brief to. Bugs caught: the brief reaching the dev and not the
    author of the suite that failed, or a template slot no handler fills (#1289's shape)."""
    from squadops.capabilities.handlers.cycle.builder import BuilderAssembleHandler
    from squadops.capabilities.handlers.cycle.develop import DevelopmentDevelopHandler
    from squadops.capabilities.handlers.cycle.qa_test import QATestHandler
    from squadops.capabilities.handlers.test_runner import RunTestsResult

    monkeypatch.setattr(
        "squadops.capabilities.handlers.test_runner.run_generated_tests",
        AsyncMock(return_value=RunTestsResult(executed=True, exit_code=0, stdout="1 passed")),
    )
    author = {
        "develop": DevelopmentDevelopHandler,
        "qa_test": QATestHandler,
        "builder": BuilderAssembleHandler,
    }[handler]
    base = {"prd": "the PRD", **inputs}
    shown: list = []
    plain: list = []

    failed = prior_cycle_brief(_failed())
    failed["blocked_plays"] = blocked_plays([_play("S1", "setup_failed", errors=[_THROW])])
    brief = brief_lines(failed)
    await author().handle(_author_context(shown), {**base, "prior_cycle_brief": brief})
    await author().handle(_author_context(plain), base)

    prompt = "\n".join(str(m.content) for m in shown[0])
    assert "THIS INCREMENT WAS ATTEMPTED BEFORE, AND FAILED" in prompt
    assert "- failed checks: `tests_pass`" in prompt
    # #3272: the script error that stopped a play reaches each author, with its file and line.
    assert "src/Client/Dock.luau line 12: attempt to call a nil value" in prompt
    assert "ATTEMPTED BEFORE" not in "\n".join(str(m.content) for m in plain[0])


def test_an_indicator_asked_with_none_is_shown_as_none_not_dropped():
    """#1445's third state in the brief. Bug caught: ``asked_none`` dropped from the brief, so
    the reader cannot tell "nothing went unverified" from "never asked"."""
    from squadops.cycles.cycle_assessment import IndicatorState

    latest = _failed()
    assert latest.indicator("unverified_by_reason").state is IndicatorState.ASKED_NONE

    assert "- unverified by reason: none" in brief_lines(prior_cycle_brief(latest))


def _loop(round_failures, revision_forms=(), movements=()):
    from squadops.cycles.llm_usage import RunUsage
    from squadops.cycles.run_loop_summary import RunLoopSummary

    return RunLoopSummary(
        run_id="run_impl",
        usage=RunUsage(by_task_type={}, tasks_reported=0, tasks_unreported=()),
        round_failures=round_failures,
        revision_forms=revision_forms,
        movements=movements,
    )


def test_each_round_shows_its_repairs_kept_or_refused_with_why():
    """#1692's remainder: the patches a chain refused are what the next cycle should not repeat.
    Bug caught: a refused repair shown as tried (or not shown), or one matched to another
    round. The second id is the format before #1697 added the round sequence."""
    from squadops.campaigns.prior_cycle import correction_rounds
    from squadops.cycles.run_loop_summary import MovementRecord, RoundFailure

    task = "task-run_0123456789ab-m007-qa.test"
    loop = _loop(
        (
            RoundFailure(task, 0, "executed_and_failed", "subject", failed_checks=("tests_pass",)),
            RoundFailure(task, 1, "executed_and_failed", "subject", failed_checks=("tests_pass",)),
        ),
        revision_forms=(
            {
                "task_id": "repair-run_0123456789ab-00-s00-qa.test_repair",
                "task_type": "qa.test_repair",
                "accepted": True,
                "edited": ["tests/test_api.py"],
            },
            {
                "task_id": "repair-run_0123456789ab-01-qa.test_repair",
                "task_type": "qa.test_repair",
                "accepted": False,
                "edited": ["app/main.py"],
                "failure_reason": "outside the grant",
            },
        ),
        movements=(MovementRecord(task, 0, "progress"), MovementRecord(task, 1, "repeat")),
    )

    rounds = correction_rounds([loop])
    lines = brief_lines({"cycle_id": "cyc_inc", "correction_rounds": rounds})

    assert [(r["round"], r["repairs"][0]["kept"], r["movement"]) for r in rounds] == [
        (0, True, "progress"),
        (1, False, "repeat"),
    ]
    assert (
        "- round 1: `qa.test` failed `tests_pass`; `qa.test_repair` edited `app/main.py`, "
        "and it was refused (outside the grant); afterwards: `repeat`" in lines
    )


def test_a_row_written_before_rounds_were_recorded_has_none_to_show():
    from squadops.campaigns.prior_cycle import correction_rounds

    assert correction_rounds([_loop(None)]) == []
    assert "correction_rounds" not in prior_cycle_brief(_failed(), (), [_loop(None)])


def test_a_skill_stop_is_read_from_the_runs_terminal_decision_and_shown_verbatim():
    """§24dz (SIP-0116 §17o). Bugs caught: the next proposal told the increment failed but not
    the skill's line, so it proposes into the same stop; the line taken from an earlier run's
    stop rather than the last; or a line carrying backticks breaking out of its block."""
    from squadops.cycles.failure_attribution import TerminalKind
    from squadops.cycles.llm_usage import RunUsage
    from squadops.cycles.run_loop_summary import RunLoopSummary, RunTerminalDecision

    def stopped(run_id, line):
        return RunLoopSummary(
            run_id=run_id,
            usage=RunUsage(by_task_type={}, tasks_reported=0, tasks_unreported=()),
            terminal=RunTerminalDecision(
                kind=TerminalKind.SKILL_STOPPED,
                skill_stop={
                    "skillset": "roblox-luau-dev",
                    "skill": "luau-gameplay",
                    "opening": "saved data:",
                    "line": line,
                },
            ),
        )

    last = "saved data: `Coins` would be renamed"
    brief = prior_cycle_brief(
        _failed(),
        (),
        [stopped("run_1", "saved data: Lives would be removed"), stopped("run_2", last)],
    )
    lines = brief_lines(brief)

    assert brief["skill_stop"]["line"] == last
    assert "Stopped by a skill, with this line:" in lines
    assert (
        "`roblox-luau-dev/luau-gameplay`:\n```\nsaved data: `Coins` would be renamed\n```" in lines
    )
    assert "Lives would be removed" not in lines


def test_a_cycle_no_skill_stopped_carries_no_stop():
    """Edge: only a ``skill_stopped`` decision carries one. Bug caught: a stop section shown for
    a cycle that failed some other way, sending its proposal to the wrong template."""
    brief = prior_cycle_brief(_failed(), (), [_loop(None)])

    assert "skill_stop" not in brief
    assert "Stopped by a skill" not in brief_lines(brief)


def test_the_criteria_already_met_are_shown_with_what_each_asserts():
    """#2315. Bug caught: the next proposal shown only that the last increment was abandoned, not
    that its criteria were met already, so it proposes the same behaviour again."""
    lines = brief_lines(
        {
            "cycle_id": "cyc_inc",
            "already_met": [
                {"criterion_id": "T5", "statement": "The view shows the text", "surface": "/r"},
                {"criterion_id": "T6"},
            ],
        }
    )

    assert "Already met by the accepted application, before this change:" in lines
    assert "- `T5` on `/r`: The view shows the text" in lines
    assert "- `T6`: (no statement recorded)" in lines


@pytest.mark.parametrize(
    "evaluation", [None, {}, {"verdict": "accepted", "frozen": [{"criterion_id": "T1"}]}]
)
def test_an_evaluation_that_accepted_or_is_absent_adds_nothing(evaluation):
    """#2318, edge: only a rejection is a finding. Bug caught: a brief for a cycle whose increment
    was accepted, or never evaluated, telling the next author its evaluation rejected it."""
    assert evaluation_findings(evaluation, {}) is None


def test_every_part_of_a_rejection_is_shown_and_a_criterion_already_met_is_not_repeated():
    """#2318. Bug caught: a brief that names only one way an evaluation rejects. A new criterion
    unmet on the candidate, a route that did not render and a blocked judgement each reject an
    increment whose build passed its own checks, and each is something its successor can act on."""
    findings = evaluation_findings(
        {
            "verdict": "rejected",
            "frozen": [{"criterion_id": "T1", "held": "held", "detail": ""}],
            "discriminations": [
                {"criterion_id": "T4", "met": False, "reason": "fails_on_candidate"},
                {"criterion_id": "T5", "met": False, "reason": "no_baseline_failure"},
                {"criterion_id": "T6", "met": True, "reason": "discriminates"},
            ],
            "routes": [
                {"path": "/", "held": "held", "missing": []},
                {"path": "/runs/:run_id", "held": "broken", "missing": ["run-detail-error"]},
            ],
            "blocked": ["route /create: the app did not boot"],
        },
        {"T4": {"statement": "The seed endpoint creates a run", "surface": "POST /runs/seed"}},
    )

    assert findings == {
        "verdict": "rejected",
        "unmet": [
            {
                "criterion_id": "T4",
                "statement": "The seed endpoint creates a run",
                "surface": "POST /runs/seed",
                "reason": "fails_on_candidate",
            },
            {"criterion_id": "T5", "reason": "no_baseline_failure"},
        ],
        "routes_not_held": [
            {"path": "/runs/:run_id", "held": "broken", "missing": ["run-detail-error"]}
        ],
        "blocked": ["route /create: the app did not boot"],
    }
    lines = brief_lines(
        {"cycle_id": "cyc_inc", "already_met": [{"criterion_id": "T5"}], "evaluation": findings}
    )
    assert (
        "The increment's own evaluation rejected it (`rejected`), whatever the checks above say:"
        in lines
    )
    assert (
        "- new `T4` on `POST /runs/seed`: The seed endpoint creates a run — not met: "
        "`fails_on_candidate`"
    ) in lines
    assert "- route `/runs/:run_id` — `broken`; missing: `run-detail-error`" in lines
    assert "- blocked: route /create: the app did not boot" in lines
    assert "- new `T5`" not in lines  # listed once, under what the application already meets
