"""The in-container entry point of ``verify_authoring_envelopes.py`` (SIP-0110 §0.11; #2105): reads
a JSON list of envelopes on stdin and writes a JSON list of verdicts on stdout.

The re-run itself is the framework's (``squadops.capabilities.handlers.authoring_reconstruct``,
§5at, #3205), so the image this runs in must carry it: a deploy built before that module answers
with an import error, and is rebuilt. The names below are re-exported for the host tools and tests
that read them from this file.
"""

from __future__ import annotations

import asyncio
import json
import sys

from squadops.capabilities.handlers.authoring_reconstruct import (  # noqa: F401
    _Captured,
    _first_difference,
    _StopAtTheCall,
    reconstruct,
)


async def _main() -> int:
    from adapters.prompts.factory import create_prompt_asset_source, create_prompt_repository
    from squadops.bootstrap.handlers import create_handler_registry
    from squadops.prompts.assembler import PromptAssembler
    from squadops.prompts.renderer import RequestTemplateRenderer

    envelopes = json.load(sys.stdin)
    registry = create_handler_registry()
    prompt_service = PromptAssembler(create_prompt_repository("filesystem"))
    renderer = RequestTemplateRenderer(create_prompt_asset_source("filesystem"))
    verdicts = [await reconstruct(e, registry, prompt_service, renderer) for e in envelopes]
    json.dump(verdicts, sys.stdout)
    return 0 if all(v["byte_exact"] for v in verdicts) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
