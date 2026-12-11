#!/usr/bin/env python3
"""Replay a failed play's analysis with the candidate's source shown (#3521).

The proof #3521 asks for before a Campaign is spent on it: on a stored round's own inputs, does
the analysis now name a file? The round's analysis is rebuilt as the change gives it and sent once
through the real handler, the templates of this checkout and the configured model. Nothing is
written: the answer goes to standard output, one JSON line per round.

    replay_play_analysis.py --prompt ROUND/analysis_prompt.md --sources ROUND/candidate \\
        [--console ROUND/console.txt] [--answer ROUND/failure_analysis.md] [--label round-1] \\
        [--model MODEL]

- ``--prompt``: the round's stored analysis prompt, as the step sent it. Its PRD and its Failure
  Evidence are read from it. ``--evidence FILE`` (the evidence as JSON) and ``--prd FILE`` take
  their place where the prompt wasn't kept.
- ``--sources``: a directory holding the candidate's implementation files at their tree paths. Each
  file under it is a file of the plan's implementation; they are ordered as the change orders them
  (the ones the evidence names first). The line counts the files shown whole, cut and named only,
  and lists in ``named_unread`` any file the analysis named that it wasn't shown.
- ``--console``: the play's console as the play stored it. Its row in the evidence is shown again
  by the change's rule (repeated lines collapsed, then its head and its tail). Without it the stored snippet stands, and the line
  says so.
- ``--answer``: the round's stored analysis, so the line shows what it named then.
- ``--model``: the model the cycle's profile gave the data role. Without it, the configured default
  is used, and the line names it.

Run it on the box that holds the rounds, from a checkout of this change, with the deploy's
configuration in the environment (``load_config``, as an agent reads it). It prints product paths,
so its output stays on that box.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

#: The headings the analysis request template writes (``request.data_analyze_failure``).
PRD_HEADING = "## PRD\n\n"
EVIDENCE_HEADING = "## Failure Evidence\n\n"
CONSOLE_NAME = "console.txt"


def evidence_from_prompt(prompt: str) -> dict[str, Any]:
    """The Failure Evidence a stored analysis prompt carried: the JSON object after its heading,
    whatever follows it. Raises when the prompt has no such block."""
    at = prompt.find(EVIDENCE_HEADING)
    if at < 0:
        raise ValueError("the prompt has no '## Failure Evidence' block")
    evidence, _end = json.JSONDecoder().raw_decode(prompt, at + len(EVIDENCE_HEADING))
    if not isinstance(evidence, dict):
        raise ValueError("the prompt's Failure Evidence isn't a JSON object")
    return evidence


def prd_from_prompt(prompt: str) -> str:
    """The PRD a stored analysis prompt carried: from its heading to the evidence's. Raises when
    the prompt has no PRD heading."""
    start = prompt.find(PRD_HEADING)
    if start < 0:
        raise ValueError("the prompt has no '## PRD' block")
    start += len(PRD_HEADING)
    end = prompt.find(EVIDENCE_HEADING, start)
    return prompt[start : end if end >= 0 else len(prompt)].strip()


def sources_from_directory(root: Path, evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """The candidate's implementation, read from a directory laid out at the tree's paths, as
    ``operation_candidate_sources`` gives it to the analysis: the files ``evidence`` names first,
    then the smallest, whole, cut or named only within its limit."""
    from squadops.cycles.failure_evidence import operation_candidate_sources
    from squadops.tasks.task_types import TaskType

    if not root.is_dir():
        raise ValueError(f"{root} isn't a directory")
    tree = {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
    if not tree:
        raise ValueError(f"{root} holds no file")
    inputs = {"implementation_artifacts": list(tree), "acceptance_workspace_files": tree}
    return operation_candidate_sources(
        TaskType.QA_RUN_REMOTE_OPERATION, inputs, json.dumps(evidence, default=str)
    )


def with_console(evidence: dict[str, Any], console: str) -> int:
    """Show the console's row again by the change's rule. Returns how many rows were rebuilt;
    raises when the evidence has no console row to rebuild."""
    from squadops.cycles.failure_evidence import evidence_snippet
    from squadops.remote_execution.models import OPERATION_EVIDENCE_ARTIFACT_TYPE

    rebuilt = 0
    for row in evidence.get("rejected_artifacts") or ():
        if row.get("name") == CONSOLE_NAME and row.get("type") == OPERATION_EVIDENCE_ARTIFACT_TYPE:
            art = {"type": row["type"], "media_type": "text/plain"}
            row["content_snippet"] = evidence_snippet(art, console)
            row["size"] = len(console)
            rebuilt += 1
    if not rebuilt:
        raise ValueError(f"the evidence has no {CONSOLE_NAME} row to show the console in")
    return rebuilt


def named_files(answer: str) -> list[str] | None:
    """The ``implicated_files`` a stored analysis named, or None when it can't be read."""
    start = answer.find("{")
    if start < 0:
        return None
    try:
        parsed, _end = json.JSONDecoder().raw_decode(answer, start)
    except json.JSONDecodeError:
        return None
    files = parsed.get("implicated_files") if isinstance(parsed, dict) else None
    return [str(f) for f in files] if isinstance(files, list) else None


async def _analyse(inputs: dict[str, Any]) -> tuple[dict[str, Any], str]:
    from adapters.llm.factory import create_llm_provider
    from adapters.prompts.factory import create_prompt_asset_source, create_prompt_repository
    from squadops.bootstrap.secrets import secret_provider_for
    from squadops.capabilities.handlers.authoring_replay import _context
    from squadops.capabilities.handlers.impl.analyze_failure import DataAnalyzeFailureHandler
    from squadops.config import load_config
    from squadops.prompts.assembler import PromptAssembler
    from squadops.prompts.renderer import RequestTemplateRenderer

    config = load_config(secret_provider_factory=secret_provider_for)
    llm = create_llm_provider(
        provider=config.llm.provider,
        base_url=config.llm.url,
        default_model=config.llm.model,
        timeout_seconds=config.llm.timeout,
        api_key=config.llm.api_key,
    )
    envelope = {
        "agent_id": "data",
        "role": "data",
        "task_id": "replay-data.analyze_failure",
        "cycle_id": "replay",
        "project_id": "replay",
    }
    context = _context(
        envelope,
        llm,
        PromptAssembler(create_prompt_repository("filesystem")),
        RequestTemplateRenderer(create_prompt_asset_source("filesystem")),
    )
    result = await DataAnalyzeFailureHandler().handle(context, inputs)
    if not result.success:
        raise RuntimeError(f"the analysis failed: {result.error}")
    return dict(result.outputs or {}), inputs.get("agent_model") or str(config.llm.model)


def unread_sources(sources: list[dict[str, Any]]) -> set[str]:
    from squadops.cycles.failure_evidence import unread_sources as _unread

    return _unread(sources)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--prompt", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--prd", type=Path)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--console", type=Path)
    parser.add_argument("--answer", type=Path)
    parser.add_argument("--label", default="")
    parser.add_argument("--model")
    args = parser.parse_args(argv)

    if args.prompt is None and (args.evidence is None or args.prd is None):
        parser.error("give --prompt, or both --evidence and --prd")
    prompt = args.prompt.read_text(encoding="utf-8") if args.prompt else ""
    evidence = (
        json.loads(args.evidence.read_text(encoding="utf-8"))
        if args.evidence
        else evidence_from_prompt(prompt)
    )
    prd = args.prd.read_text(encoding="utf-8") if args.prd else prd_from_prompt(prompt)
    console_rebuilt = (
        with_console(evidence, args.console.read_text(encoding="utf-8")) if args.console else 0
    )
    sources = sources_from_directory(args.sources, evidence)
    inputs: dict[str, Any] = {
        "prd": prd,
        "failure_evidence": evidence,
        "candidate_sources": sources,
    }
    if args.model:
        inputs["agent_model"] = args.model

    outputs, model = asyncio.run(_analyse(inputs))
    line = {
        "label": args.label,
        "model": model,
        "sources_whole": sum(1 for s in sources if "content" in s and "chars" not in s),
        "sources_cut": sum(1 for s in sources if "content" in s and "chars" in s),
        "sources_named_only": sum(1 for s in sources if "content" not in s),
        "console": "rebuilt" if console_rebuilt else "as stored",
        "named_before": named_files(args.answer.read_text(encoding="utf-8"))
        if args.answer
        else None,
        "named_now": list(outputs.get("implicated_files") or []),
        # A file the analysis named that it wasn't shown any of: a claim about unread code.
        "named_unread": sorted(
            set(outputs.get("implicated_files") or []) & unread_sources(sources)
        ),
        "classification": outputs.get("classification"),
        "analysis_summary": outputs.get("analysis_summary"),
    }
    print(json.dumps(line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
