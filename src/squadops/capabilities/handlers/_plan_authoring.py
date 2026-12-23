"""Shared helpers for plan-authoring handlers (SIP-0093).

Multi-role plan authoring routes through three handler families:

- ``*.propose_plan_tasks`` — per-role proposers (dev, qa, builder)
  emit ``proposed_plan_tasks.yaml`` scoped to their domain.
- ``governance.merge_plan`` — the lead merges proposals into the
  canonical ``implementation_plan.yaml`` + ``merge_decisions.yaml``
  + ``planning_artifact.md``.

Each handler runs a retry-with-corrective-feedback LLM loop and emits
fenced YAML in a known filename. ``retry_yaml_call`` below is the shared
loop body; handlers plug in their own parse/validate via the
``parse_and_validate`` callback.

This module is intentionally function-style (no service class). The
handlers are the agents; this module is their toolbox.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from squadops.capabilities.handlers.fenced_parser import extract_fenced_files
from squadops.capabilities.handlers.source_repository import added_module_test_section
from squadops.llm.exceptions import LLMError
from squadops.llm.models import ChatMessage

logger = logging.getLogger(__name__)


async def authoring_rules_section(renderer: Any) -> str:
    """The plan-shape rules every deterministic validator enforces (#686), or ``""``.

    Unconditional — unlike the contract surfaces below there is no input to key on, because
    these rules hold for every plan on every roll.

    **Shared because it had three authors and reached two (#856.)** The proposers render it
    (`planning/propose.py`) and the brief author renders it (`planning/brief.py`); the
    sole-author path in `_plan_authoring_service.produce_plan` did not, and that is the path
    that authors the plan on every CRP except ``validation-multirole``.

    VS roll 5 (`cyc_d430f25fd01d`) is the measurement: a `qa.test` task declared
    `expected_artifacts: ['__tests__/qa_execution_report.md']` — a report, no test file — and
    `validate_check_applicability` rejected it. The rule that covers it,
    ``qa-tests-must-be-discoverable``, states the correct form in its second sentence
    ("through the acceptance criteria of a verification-only task"). The author never saw it.

    That is the exact failure the asset was written for, quoted from its own docstring:
    *"shk-1's first framing authored the #673 dual-claim shape with the contract, the manifest
    and the typed-acceptance vocabulary all present, because the rules themselves appeared in
    no prompt: the validator knew, the author never did."*
    """
    if renderer is None:
        return ""
    rendered = await renderer.render("request.plan_authoring_rules_appendix", {})
    return rendered.content


#: SIP-0109: what an increment's plan authors are shown, as ``(asset, variable, input key)`` —
#: every author alike, the proposers and the merger (#1874: two copies of this list drifted, and
#: the qa proposer, who writes the qa tasks, was never shown the criteria's own test files).
INCREMENT_SURFACES = (
    # §7.3 (#1705 d): an increment's plan covers only its approved change.
    ("request.plan_increment_footprint_appendix", "footprint_index", "increment_footprint_index"),
    # #1868: of those, the files the scaffold regenerates from the approved manifest.
    (
        "request.plan_increment_regenerated_appendix",
        "regenerated_index",
        "increment_regenerated_index",
    ),
    # §8.1 (#1705 e): each new criterion's own test file, which a qa task writes.
    (
        "request.plan_increment_criteria_appendix",
        "criterion_files_index",
        "increment_criterion_files_index",
    ),
    # §8.1: the earlier criteria's frozen verifiers, which no task writes.
    (
        "request.plan_increment_frozen_appendix",
        "frozen_files_index",
        "increment_frozen_files_index",
    ),
    # #1884: what any test in the increment may assert (the owner's rule), on every increment
    # framing, with or without criteria.
    (
        "request.increment_test_scope_appendix",
        "scope_lines",
        "increment_test_scope_index",
    ),
    # #3081: the criteria a scenario checks, which no test asserts. Only on an increment holding one.
    (
        "request.increment_scenario_criteria_appendix",
        "scenario_lines",
        "increment_scenario_criteria_index",
    ),
    # SIP-0109 §24cp: the pages a repository-backed change adds, and the anchor each view
    # renders, which acceptance reads the page for.
    ("request.increment_views_appendix", "view_lines", "increment_views_index"),
)

#: #2795 (SIP-0109 §24cr): the same surfaces as the development proposer is shown them. Each new
#: criterion's file is the qa tasks' (§24m), so its appendix tells the development proposer to leave
#: the files out of its tasks. Told the qa author's "plan a qa task whose expected_artifacts include
#: each of these files", which no development proposal can hold, it wrote them into its develop
#: tasks, and the plan gate refused the merge's dual claim on every re-roll.
DEVELOPMENT_INCREMENT_SURFACES = tuple(
    (
        ("request.plan_increment_criteria_development_appendix", variable, key)
        if key == "increment_criterion_files_index"
        else (template, variable, key)
    )
    for template, variable, key in INCREMENT_SURFACES
)


#: SIP-0112 H.8: what a source-backed plan's authors are shown, as ``(asset, variable, input key)``:
#: where a blocking gap stops the work, which the plan gate refuses a task for writing (#686).
#: And, SIP-0112 H.35 (#3155), the paths the product's owner reserves from a cycle's change.
SOURCE_SURFACES = (
    ("request.plan_blocking_gaps_appendix", "blocked_index", "blocked_paths_index"),
    ("request.plan_reserved_paths_appendix", "reserved_index", "reserved_paths_index"),
    # #3182: what each of the product's test runners collects, which a qa.test's file must be.
    ("request.plan_test_runners_appendix", "runners_index", "test_runners_index"),
)


#: The appendix that tells a plan's author to plan each new criterion's test file: the qa
#: proposer's and the merger's. The development proposer is shown its own, which leaves those
#: files to qa.
_CRITERION_FILES_APPENDIX = "request.plan_increment_criteria_appendix"


async def render_surfaces(renderer: Any, inputs: dict[str, Any], surfaces) -> str:
    """Each surface whose index the inputs carry, rendered through its managed asset (#448), in
    order. Each appendix opens with its heading and ends on its list, so they are joined with a
    blank line: joined bare, a list's last line ran into the next heading."""
    sections: list[str] = []
    for template_id, variable, input_key in surfaces:
        index = inputs.get(input_key)
        if index:
            rendered = await renderer.render(template_id, {variable: index})
            sections.append(rendered.content)
            if template_id == _CRITERION_FILES_APPENDIX:
                # #3143: the author who plans each criterion's test file, on a Luau product.
                added = await added_module_test_section(renderer, inputs)
                if added:
                    sections.append(added)
    return "\n\n".join(sections)


async def contract_surface_sections(renderer: Any, inputs: dict[str, Any]) -> str:
    """The contract surfaces an author needs, rendered, or ``""``.

    Two managed assets (#448 — the prose is theirs, only the index data is a variable):

    - ``request.plan_bind_criteria_appendix`` — *bind, don't author* plus the criteria
      index, so covered-file criteria arrive as ``criteria_refs`` (SIP-0098 98.3);
    - ``request.plan_frozen_surface_appendix`` — what the scaffold froze, so a check is
      not written against an invented interior and a frozen file is not claimed as a
      deliverable (pf-42).

    **Shared because it had two authors and reached one (#846).** Only
    ``*.propose_plan_tasks`` rendered these. When no ``plan_authoring_contributors`` are
    configured — every CRP but ``validation-multirole``  — the proposers do not run at all
    and ``governance.merge_plan`` authors the plan alone through
    ``_plan_authoring_service.produce_plan``, which had no access to either surface.

    Measured on VS's Next.js re-roll (``cyc_0edb55919384``), whose plan was
    ``authoring_mode: sole_author`` with every task ``gap_filled``: **0 criteria_refs**
    (it could not bind an index it never saw), 3 frozen files claimed as deliverables,
    8 invented paths and 3 fill slots claimed by nothing. The paths it invented were
    plausible variants of the real ones — ``app/api/runs/[id]/route.ts`` for the slot's
    ``[run_id]`` — which is what an author with the manifest's endpoints and none of the
    contract's file list produces.

    Empty when the keys are absent, which is author mode with no derived contract: the
    prompt stays byte-identical there.
    """
    if renderer is None:
        return ""
    return await render_surfaces(
        renderer,
        inputs,
        (
            ("request.plan_bind_criteria_appendix", "criteria_index", "contract_criteria_index"),
            (
                "request.plan_frozen_surface_appendix",
                "frozen_surface_index",
                "frozen_surface_index",
            ),
            *SOURCE_SURFACES,
            *INCREMENT_SURFACES,
        ),
    )


class NothingWritten(str):
    """``retry_yaml_call``'s ``last_error`` when the loop ended because the model wrote nothing,
    apart from one that ended on a refused answer (#3494). A caller that words its failure by
    the last refusal reads the type, so the failure doesn't name a refusal that wasn't the end."""


class CallFailed(str):
    """``retry_yaml_call``'s ``last_error`` when the loop ended on a call the engine never
    answered (#3695). As with :class:`NothingWritten`, nothing was refused."""


async def retry_yaml_call(
    call: Callable[..., Awaitable[tuple[Any, str]]],
    chat_kwargs: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    parse_and_validate: Callable[
        [str | None],
        tuple[Any | None, str | None] | Awaitable[tuple[Any | None, str | None]],
    ],
    max_attempts: int,
    handler_name: str,
) -> tuple[Any | None, str | None, str | None]:
    """Drive an LLM call with up to ``max_attempts`` retries.

    On each attempt, ``parse_and_validate(yaml_or_none)`` returns
    ``(parsed_obj, error_msg)``. ``error_msg is None`` means accept;
    otherwise the message becomes corrective feedback for the next
    attempt.

    Returns ``(parsed_obj, last_yaml, last_error)``. ``parsed_obj`` is
    ``None`` if all attempts failed; ``last_yaml`` carries the most
    recent raw YAML for diagnostic logging.

    ``call`` is the calling handler's ``_llm_call`` with its context, inputs and
    start time already bound (#929). This loop is one of the two seams that lives
    in a module-level function rather than on a handler, so it takes the sequence
    as a callable instead of reaching for the port itself — which is what left it
    recording nothing at all until #1206.

    **An answer with nothing in it spends no attempt (#3494).** There is nothing to revise, and
    a correction about a missing block tells the model nothing it can act on: in the 2.10
    certification's counted Campaign 18 of the proposal author's 24 calls spent their whole
    output budget reasoning, and each pair cost one of its three revisions that way. Such an
    answer is asked again as it was asked. ``call`` has already asked once more with a larger
    budget where the budget ran out, so each is two calls. The loop takes ``max_attempts`` of
    them at most, then ends with a ``NothingWritten`` error.
    """
    messages: list[ChatMessage] = [
        ChatMessage(role="system", content=system_prompt),
        ChatMessage(role="user", content=user_prompt),
    ]
    last_yaml: str | None = None
    last_error: str | None = None

    attempt = 0
    blank = 0
    while attempt < max_attempts:
        attempt += 1
        try:
            _, content = await call(
                messages, chat_kwargs, shape_label=handler_name, attempt=attempt
            )
        except LLMError as exc:
            logger.warning(
                "%s: LLM call failed on attempt %d/%d (%s)",
                handler_name,
                attempt,
                max_attempts,
                exc,
            )
            last_error = CallFailed(
                f"the call for attempt {attempt} of {max_attempts} failed: {exc}"
            )
            if attempt >= max_attempts:
                return None, last_yaml, last_error
            messages = messages[:2]
            continue

        if not (content or "").strip():
            blank += 1
            logger.warning(
                "%s: answer %d of attempt %d/%d wrote nothing; it spends no attempt (#3494)",
                handler_name,
                blank,
                attempt,
                max_attempts,
            )
            if blank >= max_attempts:
                return (
                    None,
                    last_yaml,
                    NothingWritten(
                        f"the model wrote nothing in {blank} answers, each asked again as it was "
                        f"asked; {attempt - 1} of {max_attempts} attempts were spent"
                    ),
                )
            attempt -= 1
            continue

        # Each handler tells us which filename to expect via the
        # closure in parse_and_validate; this layer just hands over the
        # raw YAML or None.
        last_yaml = _first_yaml_block_or_none(content)

        verdict = parse_and_validate(last_yaml)
        # An async callback is accepted so a handler can render its corrective feedback
        # through a managed prompt asset rather than assembling the prose inline
        # (CLAUDE.md #448) — the manifest-authoring loop needs that, the plan loops do
        # not, and a sync callback is unaffected.
        if inspect.isawaitable(verdict):
            verdict = await verdict
        parsed, err = verdict
        if err is None and parsed is not None:
            logger.info("%s: produced valid output on attempt %d", handler_name, attempt)
            return parsed, last_yaml, None

        logger.warning(
            "%s: attempt %d/%d failed: %s",
            handler_name,
            attempt,
            max_attempts,
            err,
        )
        last_error = err
        if attempt >= max_attempts:
            return None, last_yaml, last_error

        messages = [
            *messages,
            ChatMessage(role="assistant", content=content),
            ChatMessage(role="user", content=err or "Please correct the previous output."),
        ]

    return None, last_yaml, last_error


def _first_yaml_block_or_none(content: str) -> str | None:
    """Best-effort YAML extraction without a known filename. Used by
    ``retry_yaml_call`` when the parse_and_validate callback handles
    filename-specific shape itself."""
    import re

    extracted = extract_fenced_files(content)
    if extracted:
        for f in extracted:
            if f["filename"].endswith(".yaml") or f["filename"].endswith(".yml"):
                return f["content"]
    pattern = r"```yaml\s*\n(.*?)```"
    for match in re.finditer(pattern, content, re.DOTALL):
        block = match.group(1).strip()
        if block:
            return block
    return None
