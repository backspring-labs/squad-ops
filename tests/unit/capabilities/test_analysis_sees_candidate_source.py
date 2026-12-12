"""#3521 — the analysis of a failed operation is shown the candidate's source.

Entered at ``DataAnalyzeFailureHandler.handle`` on the real templates, which is where the step's
inputs become the prompt the model reads.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
from squadops.capabilities.handlers.impl.analyze_failure import DataAnalyzeFailureHandler
from squadops.llm.models import ChatMessage
from squadops.prompts.renderer import RequestTemplateRenderer

pytestmark = [pytest.mark.domain_capabilities]

_PROMPTS = Path(__file__).resolve().parents[3] / "src" / "squadops" / "prompts"
_ANSWER = {
    "classification": "work_product",
    "analysis_summary": "map.luau line 2 returns false, so the opened assertion reads false.",
    "contributing_factors": ["open_map returns false"],
    "implicated_files": ["src/client/map.luau"],
}
_SOURCE = "local function open_map()\n\treturn false\nend\n"


def _context(sent: list) -> MagicMock:
    ctx = MagicMock()

    async def _chat(messages, **kwargs):
        sent.append(messages)
        return ChatMessage(role="assistant", content=json.dumps(_ANSWER), completion_tokens=40)

    ctx.ports.llm.chat_stream_with_usage = AsyncMock(side_effect=_chat)
    ctx.ports.llm.default_model = "test-model"
    ctx.ports.prompt_service.assemble_task_only.return_value = MagicMock(
        content="system", assembly_hash="h"
    )
    ctx.ports.llm_observability = None
    ctx.ports.request_renderer = RequestTemplateRenderer(
        FilesystemPromptAssetAdapter(_PROMPTS / "fragments", _PROMPTS / "request_templates")
    )
    ctx.correlation_context = None
    ctx.disputed_checks = []
    ctx.task_id = "corr-run_ab12-00-data.analyze_failure"
    return ctx


async def test_the_candidates_source_reaches_the_prompt_after_the_evidence():
    """Bugs caught: the step's ``candidate_sources`` declared in the template and never passed
    (#1289's shape), so the model still reads no code; or a file the tree lacks dropped from
    the prompt instead of named."""
    sent: list = []
    result = await DataAnalyzeFailureHandler().handle(
        _context(sent),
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

    await DataAnalyzeFailureHandler().handle(_context(sent), inputs)

    assert "The candidate's source" not in sent[0][-1].content
