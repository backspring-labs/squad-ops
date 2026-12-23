#!/usr/bin/env python3
"""The in-container entry point of ``run_authoring_replay.py`` (SIP-0110 §0.11; slice 2, #2106):
reads the experiment on stdin and writes one JSON record per line on stdout.

The replay itself is the framework's (``squadops.capabilities.handlers.authoring_replay``, §5at,
#3205), so the image this runs in must carry it: a deploy built before that module answers with an
import error, and is rebuilt. The names below are re-exported for the host tools and tests that
read them from this file.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import squadops
from squadops.capabilities.handlers.authoring_reconstruct import (  # noqa: F401
    _Captured,
    _StopAtTheCall,
)
from squadops.capabilities.handlers.authoring_replay import (  # noqa: F401
    _context,
    _prompt,
    _Recording,
    _skill_case,
    replay,
)


def tree_refusal(source_tree: str | None, package: str) -> str | None:
    """Why this process may not replay ``source_tree``: it loaded another copy's code (#3674). Said
    before any model call, since the image's own skills would otherwise be read as the tree's."""
    if not source_tree or Path(source_tree) in Path(package).parents:
        return None
    return f"loaded {package}, not the source tree laid at {source_tree}; no model was called"


async def _main() -> int:
    from adapters.llm.factory import create_llm_provider
    from adapters.prompts.factory import create_prompt_asset_source, create_prompt_repository
    from squadops.bootstrap.handlers import create_handler_registry
    from squadops.bootstrap.secrets import secret_provider_for
    from squadops.config import load_config
    from squadops.prompts.assembler import PromptAssembler
    from squadops.prompts.renderer import RequestTemplateRenderer

    payload = json.load(sys.stdin)
    refusal = tree_refusal(payload.get("source_tree"), str(Path(squadops.__file__).parent))
    if refusal:
        print(refusal, file=sys.stderr)
        return 1
    # The agent's config resolves its secret:// references as the entrypoint does.
    config = load_config(secret_provider_factory=secret_provider_for)
    llm = create_llm_provider(
        provider=config.llm.provider,
        base_url=config.llm.url,
        default_model=config.llm.model,
        timeout_seconds=config.llm.timeout,
        api_key=config.llm.api_key,
    )
    records = await replay(
        payload,
        create_handler_registry(),
        PromptAssembler(create_prompt_repository("filesystem")),
        RequestTemplateRenderer(create_prompt_asset_source("filesystem")),
        llm,
    )
    for record in records:
        print(json.dumps(record))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
