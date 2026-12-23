"""``strategy.propose_increment`` (SIP-0109 §9.1; #1706), entered at ``handle()``.

The real prompt assets render through the real renderer and assembler; the model is stubbed with
the emissions under test. The baseline is the 1.9 roll cyc_7a4b7a6fbf0e's authored manifest, carried
in the cycle's persisted campaign_proposal block — the way the live run receives it: the agent's
container has no artifact vault (cyc_a06843b58e4f refused for exactly that).
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from adapters.prompts.factory import create_prompt_asset_source, create_prompt_repository
from squadops.capabilities.handlers.planning.proposal import StrategyProposeIncrementHandler
from squadops.cycles.models import CycleError, WorkloadType
from squadops.cycles.task_plan import _resolve_workload_steps
from squadops.llm.exceptions import LLMTimeoutError
from squadops.llm.models import ChatMessage
from squadops.outcomes.proposal_evidence import PROPOSAL_EVIDENCE_INPUT
from squadops.prompts.assembler import PromptAssembler
from squadops.prompts.renderer import RequestTemplateRenderer
from squadops.tasks.task_types import TaskType

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "campaigns"
_BASELINE = (_FIXTURES / "baseline-cyc_7a4b7a6fbf0e-interface_manifest.yaml").read_text()
_REFERENCE = (_FIXTURES / "reference-capacity-change-request.yaml").read_text()


def _fenced(doc: str) -> str:
    return f"Here is my proposal.\n\n```yaml:change_request.yaml\n{doc}\n```\n"


def _out_of_scope() -> str:
    """The reference request, which reaches the frontend — refused when only backend is allowed."""
    return _REFERENCE


def _backend_only() -> str:
    """The reference request without its client route and that route's criterion."""
    doc = yaml.safe_load(_REFERENCE)
    doc["manifest_delta"] = [op for op in doc["manifest_delta"] if op["target"] != "client_route"]
    doc["criteria"] = [c for c in doc["criteria"] if c["id"] != "C3"]
    return yaml.safe_dump(doc, sort_keys=False)


def _ctx(*replies: str | Exception) -> MagicMock:
    ctx = MagicMock()
    ctx.role_id = "strat"
    ctx.ports.llm.chat_stream_with_usage = AsyncMock(
        side_effect=[
            r if isinstance(r, Exception) else ChatMessage(role="assistant", content=r)
            for r in replies
        ]
    )
    ctx.ports.llm.default_model = "m"
    ctx.ports.llm_observability = None
    ctx.correlation_context = None
    ctx.ports.request_renderer = RequestTemplateRenderer(create_prompt_asset_source("filesystem"))
    ctx.ports.prompt_service = PromptAssembler(create_prompt_repository("filesystem"))
    return ctx


def _inputs(*, scope=("backend/**", "frontend/**"), manifest=_BASELINE, block=True) -> dict:
    config: dict = {"build_profile": "fullstack_fastapi_react", "proposal_max_attempts": 2}
    if block:
        config["campaign_proposal"] = {
            "proposal_id": "prop_1",
            "version": 1,
            "baseline_tree": "tree:7a4b7a6f",
            "baseline_manifest_artifact_id": "art_f127a0c2f5e7",
            "baseline_manifest": manifest,
            "objective": {
                "statement": "evolve group_run toward its PRD's expansion scope",
                "allowed_scope": list(scope),
                "measurement": "two accepted increments",
            },
            "prior_criteria": [],
        }
    return {
        "resolved_config": config,
        "prd": "## Expansion Tier 1\n1. Capacity limit per run",
    }


def _prompts(ctx) -> list[str]:
    """Every message the model was sent, call by call."""
    return [
        "\n".join(m.content for m in call.args[0])
        for call in ctx.ports.llm.chat_stream_with_usage.call_args_list
    ]


async def test_an_accepted_proposal_is_the_typed_change_request_with_its_footprint_and_hash():
    """Wiring: the handler's real render reaches the model with the accepted manifest verbatim
    (the model sees what it changes), and the artifact is the rails' typed request, not the raw
    emission. Bug caught: an artifact without the derived footprint and hash the ruling binds."""
    ctx = _ctx(_fenced(_REFERENCE))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    assert result.success, result.error
    [artifact] = result.outputs["artifacts"]
    document = yaml.safe_load(artifact["content"])
    assert artifact["name"] == "change_request.yaml" and artifact["type"] == "change_request"
    assert document["footprint"][:4] == [
        "backend/errors.py",
        "backend/models.py",
        "backend/routes.py",
        "frontend/src/views/RunDetailView.jsx",
    ]
    assert document["content_hash"] == result.outputs["change_request"]["content_hash"]
    [prompt] = _prompts(ctx)
    assert "run-detail-leave-submit" in prompt  # the baseline manifest, shown verbatim
    assert "- `frontend/**`" in prompt  # the allowed scope
    assert "1. Capacity limit per run" in prompt  # the requirements the objective points into


async def test_a_revision_run_is_shown_the_note_and_the_version_it_revises_and_emits_the_next():
    """SIP-0109 §9.2, as the gate hands a revision over (the block the gate writes: the next
    version, the note, the returned change request). Bugs caught: the revision re-rolled from
    scratch without the version it revises (#811's revise-don't-re-roll), the note dropped, or
    the new version stamped with the old number — its ruling would bind to the returned one."""
    inputs = _inputs()
    block = inputs["resolved_config"]["campaign_proposal"]
    block.update(
        version=2,
        supervisor_note="Keep the capacity field out of the create view; backend only.",
        prior_change_request="kind: feature\ncriteria:\n  - id: T1\n    statement: a prior marker\n",
    )
    ctx = _ctx(_fenced(_REFERENCE))

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert "returned version 1 of your proposal" in prompt
    assert "> Keep the capacity field out of the create view; backend only." in prompt
    assert "statement: a prior marker" in prompt
    assert result.outputs["change_request"]["version"] == 2


async def test_a_proposal_after_an_abandoned_increment_is_shown_why_it_was_abandoned():
    """SIP-0109 §7, row 13 (#1692), through the real render: the launch carries the abandoned
    increment's brief and the proposal shows it. Bugs caught: the brief carried and never
    rendered (a template slot no handler fills, #1289's shape), or shown to a first proposal
    that replaces nothing."""
    abandoned = {
        "cycle_id": "cyc_inc",
        "verdict": "rejected",
        "failed_checks": ["tests_pass"],
        "why_failed": [
            {"check_id": "tests_pass", "reason": "POST /runs returned 422", "contested": False}
        ],
    }
    inputs = _inputs()
    inputs["resolved_config"]["campaign_proposal"]["abandoned_increment"] = abandoned
    shown, first = _ctx(_fenced(_REFERENCE)), _ctx(_fenced(_REFERENCE))

    await StrategyProposeIncrementHandler().handle(shown, inputs)
    await StrategyProposeIncrementHandler().handle(first, _inputs())

    [prompt] = _prompts(shown)
    assert "### The last increment was abandoned" in prompt
    assert "- failed checks: `tests_pass`" in prompt
    assert "POST /runs returned 422" in prompt
    assert "abandoned" not in _prompts(first)[0]


async def test_a_proposal_after_a_skill_stopped_increment_is_shown_the_stop_not_a_failed_build():
    """SIP-0109 §24dz, row 20, through the real render. Bugs caught: the stop shown under the
    abandoned increment's heading, which says the change was built and failed when the skill
    stopped it first; or the skill's line not reaching the prompt."""
    abandoned = {
        "cycle_id": "cyc_inc",
        "skill_stop": {
            "skillset": "roblox-increment-design",
            "skill": "play-scenario-authoring",
            "opening": "no scenario:",
            "line": "no scenario: the criterion names a value no player can see in play",
        },
    }
    inputs = _inputs()
    inputs["resolved_config"]["campaign_proposal"]["abandoned_increment"] = abandoned
    ctx = _ctx(_fenced(_REFERENCE))

    await StrategyProposeIncrementHandler().handle(ctx, inputs)

    [prompt] = _prompts(ctx)
    assert "### The last increment was stopped by a skill" in prompt
    assert "### The last increment was abandoned" not in prompt
    assert "`roblox-increment-design/play-scenario-authoring`:" in prompt
    assert "no scenario: the criterion names a value no player can see in play" in prompt


async def test_a_fresh_proposal_is_shown_each_proposal_the_campaign_never_approved():
    """#2593, through the real render: the launch carries each unapproved proposal by its last
    ruling, and the proposal shows the reason and what it proposed. Bugs caught: the block
    carried and never rendered (a slot no handler fills, #1289's shape), a ruling shown
    without its reason (the one thing the proposer couldn't see before), or a reason written on
    two lines breaking out of its entry."""
    unapproved = [
        {
            "proposal_id": "prop_waitlist",
            "version": 1,
            "decision": "rejected",
            "reason": "Priority order: this is Expansion Tier 2\nwhile Tier 1 is incomplete.",
            "ruled_on_current_application": True,
            "classification": "unclassified",
            "classification_rationale": "Priority order is none of the classes.",
            "prd_delta": [
                {"id": "run-waitlist", "op": "add", "text": "A full run keeps a waitlist."}
            ],
            "criteria": [
                {
                    "id": "C1",
                    "statement": "A join to a full run is waitlisted",
                    "surface_kind": "endpoint",
                    "surface": "POST /runs/{run_id}/join",
                }
            ],
        },
        {
            "proposal_id": "prop_badges",
            "version": 2,
            "decision": "returned_for_revision",
            "reason": "The badge route names no criterion.",
            "ruled_on_current_application": False,
            "classification": "criteria_not_checkable",
        },
    ]
    inputs = _inputs()
    inputs["resolved_config"]["campaign_proposal"]["unapproved_proposals"] = unapproved
    shown, first = _ctx(_fenced(_REFERENCE)), _ctx(_fenced(_REFERENCE))

    await StrategyProposeIncrementHandler().handle(shown, inputs)
    await StrategyProposeIncrementHandler().handle(first, _inputs())

    [prompt] = _prompts(shown)
    assert "### Proposals this campaign did not approve" in prompt
    assert (
        "- `prop_waitlist` version 1, rejected, ruled on the application as it is now. The "
        "supervisor's reason: Priority order: this is Expansion Tier 2 while Tier 1 is incomplete.\n"
        "  - classified `unclassified`: Priority order is none of the classes.\n"
        "  - it proposed PRD section `run-waitlist` (add): A full run keeps a waitlist.\n"
        "  - its criterion C1: A join to a full run is waitlisted\n"
        "    - on endpoint `POST /runs/{run_id}/join`\n"
        "- `prop_badges` version 2, returned for revision and never approved, ruled on an "
        "earlier application. The supervisor's reason: The badge route names no criterion.\n"
        "  - classified `criteria_not_checkable`"
    ) in prompt
    assert "did not approve" not in _prompts(first)[0]


async def test_the_proposal_is_shown_what_each_frozen_criterion_asserts():
    """#1938, through the real render. Bug caught: frozen criteria rendered as bare ids. Shakeout
    6's strategy role, told only "`T3`", re-proposed the date sort T3 had frozen one increment
    earlier. A record frozen before statements were kept still renders, by its id."""
    inputs = _inputs()
    block = inputs["resolved_config"]["campaign_proposal"]
    block["prior_criteria"] = ["S1", "S2"]
    block["frozen_criteria"] = [
        {
            "criterion_id": "S1",
            "statement": "GET /runs returns runs sorted by datetime, ascending",
            "surface": "GET /runs",
            "test_path": "backend/tests/criteria/test_S1.py",
        },
        {"criterion_id": "S2", "test_path": "backend/tests/criteria/test_S2.py"},
    ]
    ctx = _ctx(_fenced(_REFERENCE))

    await StrategyProposeIncrementHandler().handle(ctx, inputs)

    [prompt] = _prompts(ctx)
    assert "- `S1`: GET /runs returns runs sorted by datetime, ascending (on `GET /runs`)" in prompt
    assert "- `S2`\n" in prompt
    assert "each is something the application already does" in prompt


async def test_the_proposal_is_told_a_new_criterion_must_fail_before_the_change():
    """#1946, through the real render. Bug caught: the rule a new criterion is judged by (§8.2,
    the evaluation's discrimination; the supervisor's §3a) never reaching the proposer. Two of the
    2.0 shakeouts' first proposals carried a criterion the accepted app already met, the default
    case of the feature, and were returned for it."""
    ctx = _ctx(_fenced(_REFERENCE))

    await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    [prompt] = _prompts(ctx)
    assert "Each criterion you add names something the application does not do yet." in prompt
    assert "the test must fail there, then pass" in prompt


async def test_the_proposal_is_told_the_manifest_is_what_the_application_does():
    """#1961, through the real render. Bug caught: the proposer re-proposing a capability the
    accepted manifest already declares. The 2.0 set's campaign 1, increment 2, v1 proposed capacity
    enforcement with an empty delta where ``capacity`` and ``capacity_reached`` were declared."""
    ctx = _ctx(_fenced(_REFERENCE))

    await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    [prompt] = _prompts(ctx)
    assert "**The manifest below is what the application does.**" in prompt
    assert "A `feature` or `fix` with an empty `manifest_delta` gives the build" in prompt


async def test_the_proposal_is_told_its_prd_delta_states_only_what_the_request_delivers():
    """#1995, through the real render. Bug caught: a PRD delta stating more than the manifest
    delta, criteria and footprint carry. The 2.0 set's campaign 2, increment 1, v1 (stored as
    ``prop_450986544201``) stated a capacity display in run detail that no client-route change,
    criterion or footprint file carried, and only the supervisor's return caught it."""
    ctx = _ctx(_fenced(_REFERENCE))

    await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    [prompt] = _prompts(ctx)
    assert "**Your `prd_delta` states only what the rest of your request delivers.**" in prompt
    assert '"show capacity status in run detail"' in prompt


@pytest.mark.parametrize("proposed", [True, False])
async def test_the_proposal_is_shown_what_the_qa_author_proposed_instead_of_testing(proposed):
    """#1884, through the real render at the live caller. Bug caught: the outlet's entries
    carried on the launch block and never rendered, so "returned as a proposal" reaches the
    proposer only on paper; or an empty section rendered when there is nothing."""
    ctx = _ctx(_fenced(_REFERENCE))
    inputs = _inputs()
    if proposed:
        inputs["resolved_config"]["campaign_proposal"]["qa_proposed_behaviours"] = [
            {
                "behaviour": "Two runs with the same date keep the order they were created in",
                "why": "The list reorders between refreshes when dates tie",
                "surface_kind": "endpoint",
                "surface": "GET /runs",
            }
        ]

    await StrategyProposeIncrementHandler().handle(ctx, inputs)

    [prompt] = _prompts(ctx)
    heading = "### What the last increment's qa author proposed instead of testing"
    line = (
        "- Two runs with the same date keep the order they were created in (endpoint "
        "`GET /runs`): The list reorders between refreshes when dates tie"
    )
    assert (heading in prompt, line in prompt) == (proposed, proposed)
    assert "{{qa_proposed_behaviours_section}}" not in prompt


async def test_an_empty_delta_feature_is_refused_inside_the_task_and_revised():
    """#1961, at the live caller. Bug caught: the new rail's refusal not reaching the proposer as
    a reason it can act on, so the empty-delta proposal is never revised before the gate."""
    empty = yaml.safe_load(_REFERENCE)
    empty["manifest_delta"] = []
    ctx = _ctx(_fenced(yaml.safe_dump(empty)), _fenced(_REFERENCE))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    first, second = _prompts(ctx)
    assert "[nothing_to_build]" not in first
    assert "[nothing_to_build]" in second
    assert result.success


_CONVENTION_LINES = {
    "null": "An optional field a request leaves out comes back as `null`",
    "unfixed": "What an optional field a request leaves out comes back as is not fixed.",
    "trimmed": "A required string in a request is trimmed, and a blank one is refused",
    "pinned": "An endpoint's declared `success_status` is fixed in its frozen route.",
    "envelope": 'Every contract error comes back as the frozen envelope** `{"error": {"code"',
    "ignored": "A request field the manifest does not declare is ignored.",
    "undeclared": "What happens to a request field the manifest does not declare is not fixed.",
}


@pytest.mark.parametrize(
    ("stack", "told"),
    [
        ("fullstack_fastapi_react", {"null", "trimmed", "pinned", "envelope", "ignored"}),
        ("nextjs_ts", {"unfixed", "envelope", "undeclared"}),
        ("no_such_stack", set()),  # not registered: told nothing, and the render still runs
    ],
)
async def test_the_proposal_is_told_its_stacks_frozen_conventions_and_no_others(stack, told):
    """#1962, #1950, through the real render at the live caller. Bugs caught: a frozen
    convention never reaching the proposer (shakeout 9's "no capacity key" against FastAPI's
    null; the 2.0 set's name trimming the frozen models already did), or one stack's convention
    told to another's proposal (FastAPI's null told to Next.js, whose builds leave the field out,
    return null or return "")."""
    ctx = _ctx(_fenced(_REFERENCE), _fenced(_REFERENCE))
    inputs = _inputs()
    inputs["resolved_config"]["build_profile"] = stack

    await StrategyProposeIncrementHandler().handle(ctx, inputs)

    prompt = _prompts(ctx)[0]
    assert {k for k, line in _CONVENTION_LINES.items() if line in prompt} == told
    assert ("What the application's frozen code already decides" in prompt) is bool(told)
    assert "{{" not in prompt


async def test_a_refusal_comes_back_with_every_reason_and_the_revision_is_judged_afresh():
    """Bug caught: the model revising blind — told only that it failed — or the second attempt
    judged against the first attempt's verdict."""
    ctx = _ctx(_fenced(_out_of_scope()), _fenced(_out_of_scope()))
    inputs = _inputs()
    inputs["resolved_config"]["campaign_proposal"]["objective"]["allowed_scope"] = ["backend/**"]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    first, second = _prompts(ctx)
    assert "[out_of_scope]" not in first
    assert "[out_of_scope]" in second and "RunDetailView.jsx" in second
    assert not result.success
    assert "refused after its revision budget" in result.error and "out_of_scope" in result.error


async def test_an_answer_with_nothing_in_it_spends_no_revision_and_is_asked_again_as_it_was():
    """#3494, entered at ``handle()``. In the 2.10 certification's counted Campaign 18 of the
    author's 24 calls wrote nothing, and each pair cost one of its three revisions with "No
    `change_request.yaml` block was found". Bugs caught: the blank answer counted as an attempt,
    so the accepted answer, the fourth of three attempts, is never asked for; or the blank
    answered with the missing-block correction, which tells the model nothing it can act on."""
    ctx = _ctx("", _fenced(_out_of_scope()), "  \n", _fenced(_backend_only()))
    inputs = _inputs()
    inputs["resolved_config"]["proposal_max_attempts"] = 3
    inputs["resolved_config"]["campaign_proposal"]["objective"]["allowed_scope"] = [
        "backend/**",
        "frontend/src/__tests__/**",
        "frontend/src/tests/**",
    ]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    first, again, revised, revised_again = _prompts(ctx)
    assert result.success, result.error
    assert again == first
    assert "[out_of_scope]" in revised and revised_again == revised
    assert "block was found" not in "".join(_prompts(ctx))


async def test_an_author_that_only_writes_nothing_fails_saying_so_and_stops():
    """The edge: every answer blank. Bugs caught: the loop asking for ever, since a blank spends
    no attempt; or the failure reading "refused after its revision budget" with the refusal of
    an attempt before the blanks, which wasn't how the run ended."""
    ctx = _ctx(_fenced(_out_of_scope()), "", "", "")
    inputs = _inputs()
    inputs["resolved_config"]["campaign_proposal"]["objective"]["allowed_scope"] = ["backend/**"]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert not result.success
    # Two attempts allowed: one refused, then two blank answers end it. The fourth reply is unread.
    assert ctx.ports.llm.chat_stream_with_usage.await_count == 3
    assert result.error == (
        "no proposal was written: the model wrote nothing in 2 answers, each asked again as it "
        "was asked; 1 of 2 attempts were spent"
    )


async def test_an_author_whose_last_call_was_never_answered_fails_saying_so():
    """#3695, entered at ``handle()``. Two of a replay's authorings ended as "refused after its
    revision budget" when the engine had never been asked. Bug caught: a failed call read as the
    rails refusing a request nobody wrote, or as the refusal of the attempt before it."""
    ctx = _ctx(_fenced(_out_of_scope()), LLMTimeoutError("sent nothing for 120s"))
    inputs = _inputs()
    inputs["resolved_config"]["campaign_proposal"]["objective"]["allowed_scope"] = ["backend/**"]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert not result.success
    assert result.error == (
        "no proposal was written: the call for attempt 2 of 2 failed: sent nothing for 120s"
    )


async def test_calls_that_spend_their_budget_reasoning_are_counted_on_the_tasks_usage():
    """#3494, #3499, entered at ``handle()`` with the real ledger: the counted Campaign's shape,
    each call ending at its output budget with nothing written. Bugs caught: the call's ending
    not read where the call is recorded, so the task's usage carries no count; or the re-ask of
    an exhausted call left out of it."""
    from squadops.cycles.llm_usage import UsageLedger

    ctx = _ctx()
    ctx.llm_usage = UsageLedger()
    ctx.ports.llm.chat_stream_with_usage = AsyncMock(
        return_value=ChatMessage(
            role="assistant", content="", completion_tokens=64, termination="length"
        )
    )

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    totals = ctx.llm_usage.totals
    # Two attempts allowed, so two blank answers; each was asked again once for its budget.
    assert not result.success and "no proposal was written" in result.error
    assert (totals.calls, totals.ended_at_budget, totals.wrote_nothing) == (4, 4, 4)


async def test_a_backend_only_revision_of_a_refused_proposal_is_accepted():
    ctx = _ctx(_fenced(_out_of_scope()), _fenced(_backend_only()))
    inputs = _inputs()
    inputs["resolved_config"]["campaign_proposal"]["objective"]["allowed_scope"] = [
        "backend/**",
        "frontend/src/__tests__/**",
        "frontend/src/tests/**",
    ]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    assert ctx.ports.llm.chat_stream_with_usage.await_count == 2


@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        (_inputs(block=False), "no campaign_proposal"),
        (_inputs(manifest=""), "carries no baseline_manifest"),
    ],
    ids=["no-campaign-context", "no-baseline-manifest"],
)
async def test_a_proposal_without_its_context_fails_before_asking_the_model(inputs, message):
    ctx = _ctx()
    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)
    assert not result.success and message in result.error
    ctx.ports.llm.chat_stream_with_usage.assert_not_awaited()


def test_the_proposal_workload_is_one_strategy_step_and_needs_the_strategy_role():
    profile = MagicMock(profile_id="full")
    steps, builder = _resolve_workload_steps(WorkloadType.PROPOSAL, profile, {"strat", "dev"})
    assert (steps, builder) == ([(TaskType.STRATEGY_PROPOSE_INCREMENT, "strat")], False)
    with pytest.raises(CycleError, match="missing required proposal roles: strat"):
        _resolve_workload_steps(WorkloadType.PROPOSAL, profile, {"dev", "qa"})


async def test_an_envelope_from_the_runtime_reaches_the_handler_with_no_vault_and_is_accepted():
    """Wiring, entered where the agent enters: a task envelope through the real HandlerExecutor
    and HandlerRegistry, its inputs shaped as the runtime sends them — the cycle's resolved
    config and the PRD, and no artifact vault. Bug caught: the handler needing an input the
    runtime never sends (cyc_a06843b58e4f, the first live proposal run, refused for the vault)."""
    from squadops.orchestration.handler_executor import HandlerExecutor
    from squadops.orchestration.handler_registry import HandlerRegistry
    from squadops.tasks.models import TaskEnvelope

    ctx = _ctx(_fenced(_REFERENCE))
    registry = HandlerRegistry()
    registry.register(StrategyProposeIncrementHandler(), roles=("strat",))
    executor = HandlerExecutor("nat", registry, ctx.ports, role="strat")
    inputs = _inputs()
    assert "artifact_vault" not in inputs
    envelope = TaskEnvelope(
        task_id="t1",
        agent_id="nat",
        cycle_id="cyc_1",
        pulse_id="p",
        project_id="group_run",
        task_type=TaskType.STRATEGY_PROPOSE_INCREMENT,
        correlation_id="c",
        causation_id="c",
        trace_id="t",
        span_id="s",
        inputs=inputs,
    )

    result = await executor.execute(envelope)

    assert str(result.status).lower().endswith("succeeded"), (result.status, result.error)
    assert result.outputs["change_request"]["proposal_id"] == "prop_1"


def _naming(*goals: str) -> str:
    """The reference request, naming the goals it means to move (SIP-0113 §10t ruling 4)."""
    return yaml.safe_dump(
        {**yaml.safe_load(_REFERENCE), "moves_goals": list(goals)}, sort_keys=False
    )


#: As the executor composes it onto the task (§10t step 1). The goal is invented.
_EVIDENCE = {
    "goals": [
        {"goal_id": "goal_export", "statement": "A reader exports a list", "result": "failed"}
    ],
    "quality": [],
    "accepted_prd": [],
    "held_back": 0,
}


async def test_a_proposal_names_the_goals_its_own_evidence_showed_it():
    """Entered at ``handle()`` with the evidence on the task's inputs. Bugs caught: the rails reading
    the shown goals from anywhere but the task's own evidence, so a goal it was shown is refused;
    and the field dropped from the request the supervisor rules on."""
    ctx = _ctx(_fenced(_naming("goal_export")))

    result = await StrategyProposeIncrementHandler().handle(
        ctx, {**_inputs(), PROPOSAL_EVIDENCE_INPUT: _EVIDENCE}
    )

    assert result.success, result.error
    [artifact] = result.outputs["artifacts"]
    assert yaml.safe_load(artifact["content"])["moves_goals"] == ["goal_export"]


async def test_a_goal_the_proposal_was_not_shown_is_returned_to_it_and_then_refused():
    """The same emission with no evidence on the task, twice (``proposal_max_attempts`` 2). Bugs
    caught: an invented goal accepted, and the refusal never reaching the model's revision."""
    ctx = _ctx(_fenced(_naming("goal_export")), _fenced(_naming("goal_export")))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    assert not result.success
    assert "[unknown_goal] moves_goals names goal_export" in result.error
    assert "[unknown_goal]" in _prompts(ctx)[1]


#: As the reader composes it (§10t step 3), in its wire form. Invented.
_SHOWN = {
    "goals": [
        {"goal_id": "goal_search", "statement": "A reader finds a list", "result": "passed"},
        {"goal_id": "goal_export", "statement": "A reader exports a list", "result": "failed"},
        {"goal_id": "goal_totals", "statement": "Totals show by month", "result": "not verified"},
    ],
    "quality": [{"measure": "lighthouse:accessibility", "before": 0.91, "after": 0.88}],
    "accepted_prd": [{"id": "item-tags", "text": "An item may carry tags."}],
    "held_back": 0,
}


async def _prompt_with(evidence) -> str:
    ctx = _ctx(_fenced(_REFERENCE))
    inputs = _inputs() if evidence is None else {**_inputs(), PROPOSAL_EVIDENCE_INPUT: evidence}
    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)
    assert result.success, result.error
    [prompt] = _prompts(ctx)
    return prompt


async def test_a_proposal_reads_its_goals_gaps_first_its_quality_and_what_was_accepted():
    """SIP-0113 §10t step 4, entered at ``handle()`` with the real renderer. Bugs caught: a section
    never rendered, the passing goals listed before the gaps, a result or a measure's direction
    lost, or the goals shown without how to name the ones the change aims at."""
    prompt = await _prompt_with(_SHOWN)

    goals = [line for line in prompt.splitlines() if line.startswith("- `goal_")]
    assert goals == [
        "- `goal_export` (failed): A reader exports a list",
        "- `goal_totals` (not verified): Totals show by month",
        "- `goal_search` (passed): A reader finds a list",
    ]
    assert "- lighthouse:accessibility: 0.91 → 0.88" in prompt
    assert "- `item-tags`: An item may carry tags." in prompt
    assert "under a top-level `moves_goals:` key" in prompt
    # Each heading a line of its own, in this order: the renderer strips an asset's edges and the
    # template places the sections side by side, so one not set apart joins the line before it.
    headings = [line for line in prompt.splitlines() if line.startswith("### ")]
    start = headings.index("### The product's requirements")
    assert headings[start : start + 5] == [
        "### The product's requirements",
        "### What the accepted increments added to the requirements",
        "### The campaign's goals, as its evaluator last found them on this application",
        "### This application's quality against the campaign's first accepted build",
        "### The accepted application's interface manifest, exactly as it stands",
    ]


@pytest.mark.parametrize("evidence", [None, {}, {"goals": [], "quality": [], "accepted_prd": []}])
async def test_a_proposal_shown_nothing_is_prompted_as_before_and_never_told_of_the_field(evidence):
    """Bugs caught: an empty section rendered, and ``moves_goals`` named to a proposal that was
    shown no goal, which a model copies and the rails then refuse as ``unknown_goal``."""
    prompt = await _prompt_with(evidence)

    assert prompt == await _prompt_with(None)
    assert "moves_goals" not in prompt and "### The campaign's goals" not in prompt


@pytest.mark.parametrize(
    ("part", "heading"),
    [
        ("goals", "### The campaign's goals"),
        ("quality", "### This application's quality"),
        ("accepted_prd", "### What the accepted increments added"),
    ],
)
async def test_each_part_of_the_evidence_renders_alone(part, heading):
    """Bug caught: one part's section keyed on another's, so a campaign with accepted increments
    but no pinned suite is shown an empty goals list, or none of what it accepted."""
    others = [
        h
        for h in (
            "### The campaign's goals",
            "### This application's quality",
            "### What the accepted increments added",
        )
        if h != heading
    ]

    prompt = await _prompt_with({part: _SHOWN[part]})

    assert heading in prompt and not [h for h in others if h in prompt]


async def test_a_proposal_that_copies_a_goal_is_returned_to_it_with_the_reason():
    """Entered at ``handle()``, the goal's statement taken from the task's own evidence. Bug caught:
    the rails given no statements, so a copy reaches the request every role reads."""
    authored = yaml.safe_load(_REFERENCE)
    authored["prd_delta"][0]["text"] = "A reader exports a list"
    copied = yaml.safe_dump(authored, sort_keys=False)
    ctx = _ctx(_fenced(copied), _fenced(copied))

    result = await StrategyProposeIncrementHandler().handle(
        ctx, {**_inputs(), PROPOSAL_EVIDENCE_INPUT: _EVIDENCE}
    )

    assert not result.success and "[goal_text_copied]" in result.error
    assert "[goal_text_copied]" in _prompts(ctx)[1]
