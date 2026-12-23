"""The failure-analysis step's context on the real templates, with the model's answer scripted."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
from squadops.llm.models import ChatMessage
from squadops.prompts.renderer import RequestTemplateRenderer

_PROMPTS = Path(__file__).resolve().parents[3] / "src" / "squadops" / "prompts"


def analysis_context(sent: list, answer: dict[str, Any]) -> MagicMock:
    """Every message list the step sends goes to ``sent``; every call answers ``answer``."""
    ctx = MagicMock()

    async def _chat(messages, **kwargs):
        sent.append(messages)
        return ChatMessage(role="assistant", content=json.dumps(answer), completion_tokens=40)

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
