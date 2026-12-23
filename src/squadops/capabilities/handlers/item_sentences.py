"""The backlog item's sentences a proposal is held to, and their one rendering (SIP-0116 §17af;
#3482).

One reading of the task's inputs for everything that needs it: the proposal's handler, which shows
the list and hands the same one to its rails; the prompt's budget, which counts what the handler
shows; and the skills replay, which tells what a skill adds to a prompt from everything else."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from squadops.campaigns.change_request import PRODUCT_PROPOSAL_INPUT
from squadops.campaigns.item_coverage import ItemCoverage, item_sentences
from squadops.capabilities.skillsets import SKILLS_INPUT, declared_item_quotes


def item_coverage(inputs: Mapping[str, Any]) -> ItemCoverage | None:
    """What the task's inputs hold its request to: the sentences of the backlog item it serves,
    when a skill it was handed declares the rule, with what each frozen criterion observes.
    ``None`` for every other proposal: one shown no such skill, one that works from no goal set,
    and one whose item has no sentence of its own."""
    openings = declared_item_quotes(inputs.get(SKILLS_INPUT))
    goals = (inputs.get(PRODUCT_PROPOSAL_INPUT) or {}).get("goals")
    if not openings or not isinstance(goals, Mapping):
        return None
    sentences = item_sentences(goals)
    if not sentences:
        return None
    block = (inputs.get("resolved_config") or {}).get("campaign_proposal") or {}
    # A criterion frozen before its record kept what it observes reads as quoting nothing.
    frozen = tuple(
        (str(c["criterion_id"]), str(c.get("observable") or ""))
        for c in block.get("frozen_criteria") or ()
        if isinstance(c, Mapping)
    )
    return ItemCoverage(openings, sentences, frozen)


def sentence_lines(coverage: ItemCoverage) -> str:
    """The sentences as the prompt lists them, one to a line, each that a frozen criterion quotes
    already marked with its id."""
    lines = []
    for n, sentence in enumerate(coverage.sentences, start=1):
        read = ", ".join(f"`{c}`" for c in coverage.read_already(sentence))
        lines.append(f"{n}. {sentence}" + (f" (read already by {read})" if read else ""))
    return "\n".join(lines)


async def item_sentences_section(renderer: Any, inputs: Mapping[str, Any]) -> str:
    """The list as the proposal is shown it, or ``""`` for one held to none, so that one renders
    exactly the request it rendered before. The section brings its own paragraph break, since its
    slot shares a line with the goal set's."""
    coverage = item_coverage(inputs)
    if coverage is None:
        return ""
    rendered = await renderer.render(
        "request.proposal_item_sentences",
        {
            "opening": " or ".join(f"`{o}`" for o in coverage.openings),
            "sentence_lines": sentence_lines(coverage),
        },
    )
    return "\n\n" + rendered.content.strip("\n")
