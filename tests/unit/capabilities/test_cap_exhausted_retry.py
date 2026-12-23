"""A call that spends its whole completion budget and writes nothing is asked again once, with
that fact (1.8.2 plan §3.2 item 2).

The provider's completion limit counts reasoning tokens: 1.8.1's cap-exhausted emissions each
reported ``completion_tokens=12288`` — the squad profile's flat cap — with ``chars=0`` and
44–49k reasoning characters: a qa self-eval pass, a qa repair and a dev repair. Nothing asked
them again; the budget cannot be separated on this provider, so the R1 shape (#1372) applies at
the one seam every call passes.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from adapters.llm.tensorfold import TensorFoldAdapter
from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
from squadops.capabilities.handlers.impl.repair_handlers import DevelopmentCorrectionRepairHandler
from squadops.llm.models import Termination
from squadops.prompts.renderer import RequestTemplateRenderer
from squadops.telemetry.models import CorrelationContext
from tests.unit.llm.conformance import TENSORFOLD_KEY, tensorfold_ok, wire

pytestmark = [pytest.mark.domain_capabilities]

_PROMPTS = Path(__file__).resolve().parents[3] / "src" / "squadops" / "prompts"
_ROUTES = "def create(payload):\n    return Run(**payload.dict())\n"
_EDIT = (
    "```edit:backend/routes.py\n<<<<<<< SEARCH\ndef create(payload):\n"
    "    return Run(**payload.dict())\n=======\ndef create(payload):\n"
    "    return Run(**payload.dict(exclude_none=True))\n>>>>>>> REPLACE\n```\n"
)


@dataclass(frozen=True)
class _AtCap:
    """A call that used its whole budget and wrote ``content``: the budget stopped it there.
    ``termination`` is how the provider said it ended: None for one that reports nothing, as
    Ollama does, so the token count decides (SIP-0111 §5.2)."""

    content: str
    termination: str | None = None


#: The repair's edit, then a new file the budget cut off mid-line: what a generation stopped by
#: its cap leaves (#2149). #431's close at EOF would take ``backend/extra.py`` as written.
_CUT = _EDIT + "```python:backend/extra.py\ndef half(payload):\n    return pay"


def _context(*shapes, renderer: bool = True):
    """``shapes``: per call, ``"cap"`` (the whole budget, nothing written), ``"short"`` (empty
    under the budget), ``_AtCap(content)`` (the whole budget, that content written: #2149) or the
    content to return under the budget."""
    calls: list[tuple[list, dict]] = []

    async def llm(messages, **kwargs):
        calls.append((messages, kwargs))
        shape = shapes[len(calls) - 1]
        cap = kwargs["max_tokens"]
        at_cap = shape == "cap" or isinstance(shape, _AtCap)
        return MagicMock(
            content=""
            if shape in ("cap", "short")
            else (shape.content if isinstance(shape, _AtCap) else shape),
            prompt_tokens=10,
            completion_tokens=cap if at_cap else 10,
            reasoning_tokens=None,
            reasoning_text="thinking " * 500 if shape == "cap" else "",
            termination=shape.termination if isinstance(shape, _AtCap) else None,
        )

    ports = MagicMock()
    ports.llm.chat_stream_with_usage = AsyncMock(side_effect=llm)
    ports.llm.default_model = "m"
    ports.prompt_service.get_system_prompt.return_value = MagicMock(
        content="system", assembly_hash="h"
    )
    ports.llm_observability = None
    ports.request_renderer = (
        RequestTemplateRenderer(
            FilesystemPromptAssetAdapter(_PROMPTS / "fragments", _PROMPTS / "request_templates")
        )
        if renderer
        else None
    )
    ctx = MagicMock()
    ctx.ports = ports
    ctx.role_id = "dev"
    ctx.task_id = "repair-run_ab12cd34-00-development.correction_repair"
    ctx.correlation_context = None
    return ctx, calls


def _inputs():
    return {
        "prd": "Runs API",
        "failed_task_type": "development.develop",
        "failure_evidence": {},
        "correction_decision": {},
        "expected_artifacts": ["backend/routes.py"],
        "acceptance_workspace_files": {"backend/routes.py": _ROUTES},
        # The squad profile's flat cap, as full-38 and solo set it on every agent.
        "agent_config_overrides": {"max_completion_tokens": 12288},
    }


async def test_a_cap_exhausted_repair_is_asked_again_with_the_fact_and_its_answer_is_used(caplog):
    """Wiring, entered at ``handle`` through the real renderer and templates, on the dev repair
    shape 1.8.1 met. Bug this catches: the 12,288 tokens of reasoning discarded and the round
    refunded with nothing learned, when one more call told what happened lands the edit."""
    ctx, calls = _context("cap", _EDIT)
    with caplog.at_level(logging.INFO):
        result = await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())

    assert len(calls) == 2
    retry_prompt = calls[1][0][-1].content
    cap = calls[0][1]["max_tokens"]
    assert f"the whole {cap}-token output" in retry_prompt
    assert calls[1][0][:-1] == calls[0][0], "the retry is the same call with the fact appended"
    assert result.success, result.error
    shapes = [r.getMessage() for r in caplog.records if "emission shape:" in r.getMessage()]
    assert any(":cap_exhausted emission shape: chars=0" in s for s in shapes)
    assert "cap_exhausted_retry handler=" in caplog.text


@pytest.mark.parametrize(
    ("shapes", "calls_made"),
    [
        (("short",), 1),  # empty under the cap: not a cap exhaustion, the ordinary path owns it
        ((_EDIT,), 1),  # an answer: nothing to do
        (("cap", "cap"), 2),  # once: a second exhaustion is returned, not asked again
    ],
)
async def test_only_a_cap_exhaustion_is_asked_again_and_only_once(shapes, calls_made):
    ctx, calls = _context(*shapes)
    await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())
    assert len(calls) == calls_made


async def test_without_a_renderer_to_state_the_fact_it_is_not_asked_again(caplog):
    """The fact lives in its asset (CLAUDE.md #448); no inline copy is improvised."""
    ctx, calls = _context("cap", _EDIT, renderer=False)
    with caplog.at_level(logging.WARNING):
        await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())
    assert len(calls) == 1
    assert "not asked again" in caplog.text


# ---------------------------------------------------------------------------------------------
# #3494: the re-ask of an exhausted call is given a larger budget, where its bounds are known
# ---------------------------------------------------------------------------------------------

#: A model the registry knows, with a 65,536-token window.
_SERVED = "qwen3.8-27b-tf-nvfp4"


async def test_an_exhausted_call_the_provider_ended_at_its_limit_is_asked_again_with_twice_the_budget(
    caplog,
):
    """Wiring, entered at ``handle``. Bug this catches: the re-ask repeating the call that just
    failed. On the 2.10 certification's counted Campaign that second call wrote something 2 times
    in 10; replayed at twice the budget, both calls finished reasoning."""
    ctx, calls = _context(_AtCap("", Termination.LENGTH), _EDIT)
    with caplog.at_level(logging.WARNING):
        result = await DevelopmentCorrectionRepairHandler().handle(
            ctx, {**_inputs(), "agent_model": _SERVED}
        )

    first, second = (kwargs["max_tokens"] for _messages, kwargs in calls)
    assert second == 2 * first
    assert f"This time the budget is {second}\ntokens." in calls[1][0][-1].content
    assert calls[1][0][:-1] == calls[0][0], "the same call, with the fact appended"
    assert {k: v for k, v in calls[1][1].items() if k != "max_tokens"} == {
        k: v for k, v in calls[0][1].items() if k != "max_tokens"
    }
    assert result.success, result.error
    assert f"cap={first} retry_cap={second}" in caplog.text


def _served(content: str, ended: str, completion_tokens: int) -> httpx.Response:
    """One streamed answer of the served engine."""
    usage = {"prompt_tokens": 10, "completion_tokens": completion_tokens}
    frames = [
        {"choices": [{"index": 0, "delta": {"reasoning_content": "thinking", "content": content}}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": ended}]},
        {"choices": [], "usage": usage},
    ]
    body = "".join(f"data: {json.dumps(f)}\n\n" for f in frames) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body)


async def test_each_ask_is_stored_with_the_budget_it_was_sent_with_and_how_it_ended():
    """Wiring (#3499), entered at ``handle`` over the served engine's own adapter. Bug this catches:
    the second ask stored with the first's budget. It is the one call that wasn't held to the squad
    profile's cap, so a size read from it would be read against the wrong limit."""
    ctx, _calls = _context(renderer=True)
    answers = iter([_served("", "length", 12_288), _served(_EDIT, "stop", 15_000)])

    def server(request: httpx.Request) -> httpx.Response:
        asked = request.url.path == "/v1/chat/completions"
        return next(answers) if asked else tensorfold_ok(request)

    with wire(server):
        ctx.ports.llm = TensorFoldAdapter(
            base_url="http://localhost:8090", default_model=_SERVED, api_key=TENSORFOLD_KEY
        )
        ctx.ports.llm_observability = MagicMock()
        ctx.correlation_context = CorrelationContext(cycle_id="cyc_1", task_id=ctx.task_id)
        result = await DevelopmentCorrectionRepairHandler().handle(
            ctx, {**_inputs(), "agent_model": _SERVED}
        )

    assert result.success, result.error
    stored = [c.args[1] for c in ctx.ports.llm_observability.record_generation.call_args_list]
    assert [(r.output_budget, r.completion_tokens, r.termination) for r in stored] == [
        (12_288, 12_288, "length"),
        (24_576, 15_000, "stop"),
    ]


@pytest.mark.parametrize(
    ("termination", "model", "prompt_tokens", "cap", "regrown"),
    [
        (Termination.LENGTH, _SERVED, 29_000, 12_288, 24_576),  # twice, with room to spare
        (Termination.LENGTH, _SERVED, 45_000, 12_288, 20_024),  # what the window leaves
        (Termination.LENGTH, _SERVED, 53_000, 12_288, None),  # the window leaves no more
        (Termination.LENGTH, _SERVED, None, 12_288, None),  # the prompt's size was not reported
        (Termination.LENGTH, "a-model-nobody-registered", 29_000, 12_288, None),
        (None, _SERVED, 29_000, 12_288, None),  # no ending reported: the token count is the cap
        (Termination.LENGTH, _SERVED, 29_000, None, None),  # a call sent with no budget
    ],
)
def test_the_larger_budget_is_given_only_inside_the_window_and_where_the_ending_was_reported(
    termination, model, prompt_tokens, cap, regrown
):
    """Bugs caught: a re-ask whose prompt and budget together pass the served window, which the
    provider refuses whole; and a larger budget on a provider that reports no ending, where the
    caller reads the cap from the token count against the budget it asked for."""
    response = MagicMock(termination=termination, prompt_tokens=prompt_tokens)

    assert (
        DevelopmentCorrectionRepairHandler._regrown_budget(
            response, {"model": model, "max_tokens": cap}
        )
        == regrown
    )


async def test_a_re_ask_that_is_not_given_more_says_the_budget_it_has():
    """The fact names the budget either way. Bug caught: a re-ask on a provider that reports no
    ending told of a larger budget it was not given."""
    ctx, calls = _context("cap", _EDIT)
    await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())

    first, second = (kwargs["max_tokens"] for _messages, kwargs in calls)
    assert second == first
    assert f"This time the budget is {first}\ntokens." in calls[1][0][-1].content


# ---------------------------------------------------------------------------------------------
# #2149: a call the budget stopped mid-block
# ---------------------------------------------------------------------------------------------


def _artifact_names(result) -> list[str]:
    return [a["name"] for a in result.outputs.get("artifacts") or []]


async def test_a_call_cut_at_the_cap_drops_the_cut_block_and_is_asked_again_with_the_fact(
    caplog,
):
    """Wiring, entered at ``handle`` through the real renderer and templates. Bug this catches:
    half a file handed on as written, because #431's close at EOF reads a cut block as one whose
    closing fence was dropped. The retry's answer is the one used."""
    ctx, calls = _context(_AtCap(_CUT), _EDIT)
    with caplog.at_level(logging.INFO):
        result = await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())

    assert len(calls) == 2
    retry_prompt = calls[1][0][-1].content
    assert "ran out while it was writing this block" in retry_prompt
    assert "```python:backend/extra.py" in retry_prompt
    assert calls[1][0][:-1] == calls[0][0], "the retry is the same call with the fact appended"
    assert result.success, result.error
    assert _artifact_names(result) == ["backend/routes.py"]
    shapes = [r.getMessage() for r in caplog.records if "emission shape:" in r.getMessage()]
    assert any(":cap_truncated emission shape:" in s for s in shapes)
    assert "cap_truncated handler=" in caplog.text


async def test_a_call_cut_while_writing_is_asked_again_with_twice_the_budget(caplog):
    """Wiring, entered at ``handle`` (#3602). Bug this catches: the second ask given the budget
    that just cut the file. On the served model that second ask ended at the budget again in 7 of
    29 builds, since a file that needs most of the budget fits only when the reasoning before it
    is short."""
    ctx, calls = _context(_AtCap(_CUT, Termination.LENGTH), _EDIT)
    with caplog.at_level(logging.WARNING):
        result = await DevelopmentCorrectionRepairHandler().handle(
            ctx, {**_inputs(), "agent_model": _SERVED}
        )

    first, second = (kwargs["max_tokens"] for _messages, kwargs in calls)
    assert second == 2 * first
    assert f"This time the budget is {second} tokens." in calls[1][0][-1].content
    assert {k: v for k, v in calls[1][1].items() if k != "max_tokens"} == {
        k: v for k, v in calls[0][1].items() if k != "max_tokens"
    }
    assert result.success, result.error
    assert f"cap_truncated_retry handler=development_correction_repair_handler cap={first} " in (
        caplog.text
    )
    assert f"retry_cap={second}" in caplog.text


async def test_a_cut_call_that_is_not_given_more_says_the_budget_it_has():
    """A provider that reports no ending: the token count against the budget asked for is how a
    cap is read, so the second ask keeps the budget. Bug caught: the fact naming a larger budget
    the call was not sent with."""
    ctx, calls = _context(_AtCap(_CUT), _EDIT)
    await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())

    first, second = (kwargs["max_tokens"] for _messages, kwargs in calls)
    assert second == first
    assert f"This time the budget is {first} tokens." in calls[1][0][-1].content


async def test_a_second_ask_cut_at_its_larger_budget_is_not_asked_a_third_time():
    """Once per call, at either budget. Bugs caught: a budget that doubles again on each cut
    until the window refuses the call, and the larger ask's cut file taken as written."""
    ctx, calls = _context(_AtCap(_CUT, Termination.LENGTH), _AtCap(_CUT, Termination.LENGTH))
    result = await DevelopmentCorrectionRepairHandler().handle(
        ctx, {**_inputs(), "agent_model": _SERVED}
    )

    assert [kwargs["max_tokens"] for _messages, kwargs in calls] == [12288, 24576]
    assert result.success, result.error
    assert _artifact_names(result) == ["backend/routes.py"]


async def test_a_second_cut_is_returned_with_its_closed_blocks_and_never_the_cut_one():
    """Once per call: a second cut is not asked again, and what it wrote before the cut is kept.
    Bug caught: the cut file taken on the last attempt because nothing is left to retry."""
    ctx, calls = _context(_AtCap(_CUT), _AtCap(_CUT))
    result = await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())

    assert len(calls) == 2
    assert result.success, result.error
    assert _artifact_names(result) == ["backend/routes.py"]


@pytest.mark.parametrize(
    ("shape", "kept"),
    [
        # Under the cap, an unclosed final block is #431's dropped closing fence: still recovered.
        (_CUT, ["backend/routes.py", "backend/extra.py"]),
        # At the cap with every block closed, nothing was cut: returned as it is, not asked again.
        (_AtCap(_EDIT), ["backend/routes.py"]),
    ],
    ids=["under the cap", "at the cap, all closed"],
)
async def test_only_a_block_the_cap_cut_is_dropped(shape, kept):
    ctx, calls = _context(shape)
    result = await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())

    assert len(calls) == 1
    assert sorted(_artifact_names(result)) == sorted(kept)


@pytest.mark.parametrize(
    ("termination", "completion_tokens", "kept", "calls_made"),
    [
        # The provider said the budget stopped it, with no usage to count: the cut is still read.
        (Termination.LENGTH, None, ["backend/routes.py"], 2),
        # The provider said it stopped on its own, at the cap's count: nothing was cut, so the
        # unclosed final block is #431's dropped closing fence, recovered.
        (Termination.STOP, 12288, ["backend/routes.py", "backend/extra.py"], 1),
    ],
    ids=["length without usage", "stop at the cap's count"],
)
async def test_a_reported_termination_decides_the_cap_over_the_token_count(
    termination, completion_tokens, kept, calls_made
):
    """SIP-0111 §5.2, entered at ``handle``. Bugs this catches: a provider's ``length`` ignored
    because its usage is missing, so half a file is taken as written; and a natural stop that
    happens to equal the budget read as a cut, so a complete block is dropped and asked again."""
    ctx, calls = _context(_CUT, _EDIT)
    respond = ctx.ports.llm.chat_stream_with_usage.side_effect

    async def reported(messages, **kwargs):
        response = await respond(messages, **kwargs)
        if len(calls) == 1:
            response.termination = termination
            response.completion_tokens = completion_tokens
        return response

    ctx.ports.llm.chat_stream_with_usage = AsyncMock(side_effect=reported)
    result = await DevelopmentCorrectionRepairHandler().handle(ctx, _inputs())

    assert len(calls) == calls_made
    assert result.success, result.error
    assert sorted(_artifact_names(result)) == sorted(kept)
