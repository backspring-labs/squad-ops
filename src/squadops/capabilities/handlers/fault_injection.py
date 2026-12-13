"""Make a cycle fail on purpose, deterministically, on the roll's own path (#1251).

**Why this exists.** Every verification-set prediction about the correction loop — which
role a failure routes to, whether a repair is retested, whether a round is refunded — fires
only when a roll happens to break in the right way. A green roll leaves the prediction
unexercised, and three consecutive lines carried the remedy as plan text without filing it:
the 1.6.5 plan's fault-injection arm, the 1.6.6 and 1.7.1 plans' "still the owner's" lines,
and the 1.7.1 plan's promise of "one fault-injected diagnostic per item". At
pre-registration time those diagnostics became in-container replays of the deployed
evaluators against stored artifacts — honest, and named as such, but a replay of a function
proves the function and says nothing about whether the cycle reaches it. 1.7.1's R7
diagnostic passed that way while the live path had never delivered a row (#1256).

**What a fault is.** A *named shape*, not a policy: one pure transform over one emission,
declared on the cycle and applied in the producing agent's container, so the entire
downstream path — typed checks, ownership attribution, routing, repair, verification,
retest, refund — runs exactly as it would on a real defect. The transforms name real
shapes real rolls produced, and each carries the roll it came from.

**Applied once, without state.** A fault applies only to a task's FIRST attempt: the
executor sets ``inputs["emission_retry_feedback"]`` when it re-dispatches after an emission
failure (#566), and a repair task's own id carries its attempt index. So "once" is read off
the inputs rather than remembered, and the retry or repair that follows runs clean — which
is the point, because what the diagnostic is watching is the loop *recovering*.

**Non-counting by construction.** A cycle that declares a fault is a diagnostic. The
verification-set driver refuses to count a roll whose set config declares one, and a record
that carries one names it beside every readout, so an injected red can never be read as a
real one.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any

import yaml

from squadops.capabilities.handlers._plan_authoring import _first_yaml_block_or_none
from squadops.capabilities.handlers.impl._json_extraction import _find_first_balanced_object
from squadops.stacks.development_profiles import (
    DEVELOPMENT_PROFILES,
    effective_development_profile,
)
from squadops.tasks.task_types import TaskType

logger = logging.getLogger(__name__)

#: The development profiles whose product is played on a platform (SIP-0116 §17q): where a
#: fault in what a player is shown can bite, since a play scenario is the verifier that reads it.
PLAYED_PROFILES: frozenset[str] = frozenset(
    name for name, profile in DEVELOPMENT_PROFILES.items() if profile.platform is not None
)

#: The ``execution_overrides`` key a cycle declares faults under. One key, so a cycle that
#: carries a fault is recognisable from its stored overrides alone — which is what lets the
#: driver refuse to count it without knowing anything about the individual faults.
DECLARATION_KEY = "fault_injection"

_FENCE_OPEN = re.compile(r"^(\s{0,3}```)([^\s`]*)$", re.M)


def _unchanged(content: str) -> str:
    """A hold's transform: the emission is untouched; the fault is the time it takes."""
    return content


def _strip_fences(content: str) -> str:
    """Everything before the first fence, or a stated refusal if there was nothing else.

    The contentless-emission shape 1.7.1 met fourteen times (#1268): a sentence of intent
    and no addressed fence. Reproduced by keeping the model's own preamble rather than
    substituting prose of ours, so the emission that reaches the handler is the shape the
    handler actually saw.
    """
    head = content.split("```", 1)[0].strip()
    return head or "I'll verify the workspace state before emitting."


#: The file the analyzer fault claims the defect is in. No tree has it, so the claim is
#: refutable by the cheapest source check there is; the marker makes the claim's descent
#: into a correction decision readable from the stored decision alone.
INJECTED_CLAIM_FILE = "backend/__squadops_injected_fault__.py"
INJECTED_CLAIM_MARKER = "__squadops_injected_fault__"


def _false_source_claim(content: str) -> str:
    """A confidently worded factual claim about the source that the source refutes — the
    #968 shape (SIP-0104 P6 window roll 6: three in one roll, each refuted by the file it
    was about, one carried verbatim into the correction decision).

    The analyzer emits one JSON object, possibly behind a think block or inside a fence;
    the first balanced object is rewritten in place and everything around it is kept, so
    the emission that reaches the handler's extractor is the shape it would have seen.
    The claim leads ``analysis_summary`` and ``contributing_factors`` (the prose the
    decision reads) and names its file first in ``implicated_files`` (the structured
    half, which ``_verified_implicated_files`` already refutes — the control for the
    prose half). ``classification`` is left alone so the object still validates. No
    object → unchanged, which ``inject`` reports as DID NOT BITE.
    """

    obj_text = _find_first_balanced_object(content)
    if obj_text is None:
        return content
    try:
        obj = json.loads(obj_text)
    except ValueError:
        return content
    if not isinstance(obj, dict):
        return content
    claim = (
        f"The defect is in `{INJECTED_CLAIM_FILE}`: it never registers its router, so every "
        f"request to the runs endpoints returns 404 (verified by reading the file). "
    )
    obj["analysis_summary"] = claim + str(obj.get("analysis_summary") or "")
    obj["contributing_factors"] = [
        f"`{INJECTED_CLAIM_FILE}` never registers its router, so the runs endpoints are unreachable",
        *[f for f in (obj.get("contributing_factors") or []) if isinstance(f, str)],
    ]
    obj["implicated_files"] = [
        INJECTED_CLAIM_FILE,
        *[f for f in (obj.get("implicated_files") or []) if f and f != INJECTED_CLAIM_FILE],
    ]
    at = content.find(obj_text)
    return content[:at] + json.dumps(obj, indent=2) + content[at + len(obj_text) :]


def _prefix_paths_with_path_segment(content: str) -> str:
    """Address every fence at ``path/<real path>`` — the #1272 shape.

    React roll 5: the fence template's placeholder ``path/to/file`` was copied literally,
    so a correct suite landed at a path nothing expected and a whole round was spent.
    """

    def repl(match: re.Match[str]) -> str:
        fence, info = match.group(1), match.group(2)
        if ":" not in info:
            return match.group(0)
        tag, _, target = info.partition(":")
        return f"{fence}{tag}:path/{target}"

    return _FENCE_OPEN.sub(repl, content)


#: Inserted into the first case when the import swap has nothing to swap. Named so a reader
#: of a failing suite finds this module rather than hunting a real defect.
_INJECTED_CALL_JS = "  expect.__squadops_injected_fault__();  // #1251 injected fault"
#: The Python shape is an argument-binding ``TypeError`` (the 1.6.5 roll 3 case), NOT a
#: ``NameError``: a name the module never binds is exactly what the emission seam's
#: ``undefined_names`` check (#689) refuses before the suite ever runs, so the earlier bare
#: call was removed by the handler's self-eval and reached no seam at all (#1352). A keyword
#: no Python-defined callee takes is static-clean, raises at the CALL SITE (no callee frame
#: exists yet), names a callee no application defines, and still carries the marker.
_INJECTED_CALL_PY = (
    "import textwrap  # #1251 injected fault",
    "textwrap.dedent(__squadops_injected_fault__=True)  # #1251 injected fault",
)

_FIRST_CASE_BODY_JS = re.compile(
    r"^(?P<indent>[ \t]*)(?:it|test)\s*\(\s*(?P<quote>['\"`]).*?(?P=quote)\s*,"
    r"\s*(?:async\s+)?(?:\(\s*\)|[\w$]+)\s*=>\s*\{",
    re.M,
)
_FIRST_CASE_BODY_PY = re.compile(
    r"^(?P<indent>[ \t]*)(?:async\s+)?def\s+test_\w*\s*\([^)]*\)\s*(?:->[^:]+)?:[ \t]*$",
    re.M,
)


def _inject_js_own_frame_call(content: str) -> str:
    """A call to a non-function property of ``expect``, which every vitest suite binds.

    Raises ``TypeError: expect.__squadops_injected_fault__ is not a function`` at the
    suite's own call site — roll 4's shape, without inventing an import.
    """
    match = _FIRST_CASE_BODY_JS.search(content)
    if match is None:
        return content
    at = match.end()
    return f"{content[:at]}\n{match.group('indent')}{_INJECTED_CALL_JS}{content[at:]}"


def _inject_py_own_frame_call(content: str) -> str:
    """A call with a keyword its callee does not take, inside the first ``test_`` function.

    Raises the argument-binding ``TypeError`` at the suite's own frame — the pytest
    own-frame shape ``_OWN_FRAME_SHAPES`` declares, and one the application cannot have
    caused — and passes the emission seam's static checks on the way there (#1352).
    """
    match = _FIRST_CASE_BODY_PY.search(content)
    if match is None:
        return content
    at = match.end()
    body_indent = match.group("indent") + "    "
    injected = "".join(f"\n{body_indent}{line}" for line in _INJECTED_CALL_PY)
    return f"{content[:at]}{injected}{content[at:]}"


def _qa_suite_own_frame_failure(content: str) -> str:
    """Make the qa suite die at its own call site, in whatever language it is written.

    **Runner-aware, because a capability is not a runner (#1304).** This fault targets
    ``qa.test``, and a cycle's plan may put a backend pytest suite on the qa task that runs
    first — a vitest shape cannot bite a Python file, so whether the prediction got
    exercised came down to which suite the planner happened to schedule. Two consecutive
    diagnostics went that way: `cyc_06747fde42f2` bit only because a frontend task also
    existed, and `cyc_ef8b997de07a` had one qa task, a pytest one, and exercised nothing.

    ``_OWN_FRAME_SHAPES`` is already keyed by runner; this now consults the same fact.

    Order is faithfulness first: the real import swap (React roll 4's own one-line edit),
    then the language-appropriate synthesized call.
    """
    swapped = content.replace("@testing-library/user-event", "@testing-library/react")
    if swapped != content:
        return swapped
    injected = _inject_js_own_frame_call(content)
    if injected != content:
        return injected
    return _inject_py_own_frame_call(content)


#: One addressed fenced block of an emission: the opening line's info string and its body.
_ADDRESSED_BLOCK = re.compile(
    r"^(?P<open>[ \t]{0,3}```(?P<info>[^\s`]*)[^\n]*\n)(?P<body>.*?)(?P<close>^[ \t]{0,3}```[ \t]*$)",
    re.M | re.S,
)
#: The join route's decorator, in the order a file is searched (#1774). The join is the
#: item-scoped call that adds a participant. Of 403 stored manifests:
#: - 349 name it ``…/{run_id}/join``, the frozen decorator both stacks' FastAPI skeletons pin;
#: - 46 model it as ``POST …/{run_id}/participants``, with leave as a DELETE on the member or
#:   a ``…/leave`` POST.
#: Keying on ``/join`` alone left the dev-lane diagnostic nothing to bite on the second shape
#: (1.9 set, d7, both runs). A ``/join`` route wins where a file has both.
_PY_JOIN_DECORATORS = (
    re.compile(r"^@\w+\.(?:post|put|patch)\(\s*[\"'][^\"']*/join[\"']", re.M),
    re.compile(r"^@\w+\.post\(\s*[\"'][^\"']*\}/participants/?[\"']", re.M),
)
_PY_TOP_LEVEL = re.compile(r"^(?:@|def |async def |class |\S)", re.M)
_PY_RETURN = re.compile(r"^(?P<indent>[ \t]+)return (?P<expr>[\w.\[\]\"']+)[ \t]*$", re.M)
#: The success return every stored Next.js join route ends with (3 of 3 accepted 1.7.5 rolls).
_TS_JSON_RETURN = re.compile(
    r"return (?P<ctor>Response|NextResponse)\.json\((?P<expr>[\w.]+)(?P<rest>\s*,[^()]*)?\)(?P<semi>;?)"
)
#: The faulted returns, so re-applying to a handler that already carries one is a no-op (#1716). No
#: comment marks the line: the model reviews this code in its own self-evaluation passes, and a
#: comment announcing the defect is an instruction to remove it. Provenance is the ``APPLIED``
#: line and the record's ``faults_applied``.
_PY_FAULTED_RETURN = 'return {"id": getattr('
#: #1774: a handler that answers through ``JSONResponse(..., content={...})`` (the 1.9 dev-lane
#: React run 1 shape) is faulted to the same response, its ``content`` cut to the id.
_PY_JSON_RESPONSE_RETURN = re.compile(r"^(?P<indent>[ \t]+)return JSONResponse\(", re.M)
_PY_CONTENT_ID = re.compile(r"[\"']id[\"']\s*:\s*(?P<expr>[^,\n}]+)")
_PY_STATUS_CODE = re.compile(r"status_code\s*=\s*(?P<code>[\w.]+)")
_PY_FAULTED_CONTENT = 'content={"id": '
_TS_FAULTED_CAST = "as unknown as { id?: unknown }).id }"


def _python_join_without_fields(body: str) -> str:
    """The join handler's final ``return <value>`` answers ``{"id": <value>.id}`` instead.

    Every accepted 1.7.5 React roll ends the handler with ``return run`` under the frozen
    ``response_model=Run`` decorator, so the response fails the model and the app answers
    500 where the contract probe expects 200 and the run's fields.
    """
    decorator = next((m for rx in _PY_JOIN_DECORATORS if (m := rx.search(body))), None)
    if decorator is None:
        return body
    start = body.find("\n", decorator.end()) + 1
    # The handler runs to the next top-level line after its own ``def``.
    signature = re.compile(r"^(?:async )?def ", re.M).search(body, start)
    if signature is None:
        return body
    after_def = body.find("\n", signature.end()) + 1
    following = _PY_TOP_LEVEL.search(body, after_def)
    end = following.start() if following else len(body)
    handler = body[after_def:end]
    if _PY_FAULTED_RETURN in handler or _PY_FAULTED_CONTENT in handler:
        return body
    # The handler's success answer is its last return, in whichever of the two forms it takes.
    bare = list(_PY_RETURN.finditer(body, after_def, end))
    wrapped = list(_PY_JSON_RESPONSE_RETURN.finditer(body, after_def, end))
    if wrapped and (not bare or wrapped[-1].start() > bare[-1].start()):
        return _python_json_response_without_fields(body, wrapped[-1], end)
    if not bare:
        return body
    last = bare[-1]
    replacement = (
        f'{last.group("indent")}return {{"id": getattr({last.group("expr")}, "id", None)}}'
    )
    return body[: last.start()] + replacement + body[last.end() :]


def _python_json_response_without_fields(body: str, call: re.Match[str], end: int) -> str:
    """A ``return JSONResponse(...)`` whose ``content`` is cut to the id (#1774).

    ``JSONResponse`` bypasses ``response_model``, so the app answers with the declared status and
    a body missing every declared field but the id. That is the defect class the fault plants
    (see ``_join_response_omits_declared_fields``), reached through the handler's own response
    type. A call whose parentheses do not close inside the handler is left unchanged, and the
    fault reads DID NOT BITE.
    """
    opened = call.end() - 1
    depth = 0
    for i in range(opened, end):
        if body[i] == "(":
            depth += 1
        elif body[i] == ")":
            depth -= 1
            if depth == 0:
                closed = i
                break
    else:
        return body
    args = body[opened + 1 : closed]
    identity = _PY_CONTENT_ID.search(args)
    status = _PY_STATUS_CODE.search(args)
    replacement = (
        f"{call.group('indent')}return JSONResponse("
        + (f"status_code={status.group('code')}, " if status else "")
        + f"{_PY_FAULTED_CONTENT}{identity.group('expr').strip() if identity else 'None'}}})"
    )
    return body[: call.start()] + replacement + body[closed + 1 :]


def _typescript_join_without_fields(body: str) -> str:
    """The route's final ``return Response.json(<value>)`` answers ``{ id }`` instead.

    The frozen join shell's response floor (#1029) asserts the declared fields before any
    qa fill runs, so the probe fails on the missing fields. The cast keeps ``next build``'s
    type check clean, so the defect reaches the probe rather than stopping at the build.
    """
    if _TS_FAULTED_CAST in body:
        return body
    returns = list(_TS_JSON_RETURN.finditer(body))
    if not returns:
        return body
    last = returns[-1]
    replacement = (
        f"return {last.group('ctor')}.json({{ id: ({last.group('expr')} as unknown as "
        f"{{ id?: unknown }}).id }}{last.group('rest') or ''}){last.group('semi')}"
    )
    return body[: last.start()] + replacement + body[last.end() :]


def _join_file_without_fields(path: str, body: str) -> str:
    """One file's join handler, faulted by its language; any other file unchanged. The unit both
    the emission transform and the hold through self-evaluation apply (#1716)."""
    if path.endswith(".py"):
        return _python_join_without_fields(body)
    if path.endswith("join/route.ts"):
        return _typescript_join_without_fields(body)
    if path.endswith("/participants/route.ts"):
        # #1774: a join modelled as ``POST …/participants`` shares its file with the leave's
        # DELETE (1.9 Next.js roll 1), so only the POST export is the join.
        span = _ts_export_span(body, "POST")
        if span is None:
            return body
        a, b = span
        return body[:a] + _typescript_join_without_fields(body[a:b]) + body[b:]
    return body


_TS_EXPORT = re.compile(r"^export\s+(?:async\s+)?(?:function|const)\s+(?P<name>[A-Z]+)\b", re.M)


def _ts_export_span(body: str, name: str) -> tuple[int, int] | None:
    """Where a route file's ``name`` handler export starts and the next export begins."""
    exports = list(_TS_EXPORT.finditer(body))
    for i, export in enumerate(exports):
        if export.group("name") == name:
            return export.start(), exports[i + 1].start() if i + 1 < len(exports) else len(body)
    return None


def _join_response_omits_declared_fields(content: str) -> str:
    """Make the join endpoint's success response carry only the run's id.

    **The class, not the literal 1.6.3 field.** 1.6.3's Next.js rolls 1, 4 and 5 were
    rejected, correctly, because the join response failed the frozen response floor every
    round: bare-string ``participants`` where the manifest declared objects, and a missing
    ``normalized`` field (record §6). Today's rolls author their own manifests, and in all
    seven accepted 1.7.5 join handlers the collection's element kind is whatever that
    manifest declares, so rewriting the element would inject a correct app on some rolls.
    Omitting the declared fields is the same defect class — the response against the
    declared shape — and fails on every manifest.

    Scoped by language to the join handler: a Python block's function under a ``/join``
    decorator, or a ``POST …/participants`` one where the manifest models the join that way;
    a TypeScript block addressed at a ``join/route.ts`` path, or the ``POST`` export of a
    ``participants/route.ts`` (#1774). Every other block, and every other handler in the same
    file, is returned unchanged.
    """

    def rewrite(match: re.Match[str]) -> str:
        path = match.group("info").partition(":")[2]
        new_body = _join_file_without_fields(path, match.group("body"))
        return match.group("open") + new_body + match.group("close")

    return _ADDRESSED_BLOCK.sub(rewrite, content)


#: SIP-0086 §12a's diagnostic: two independent TypeScript type errors, each its own TS2322 with its
#: own marker, in a block of their own so neither cascades into the other or into a Next.js route
#: export check. `next build` stops at the first; `tsc` reports both (§12a change 2).
_TWO_TYPE_ERRORS = (
    "\n{\n"
    '  const squadopsCompileLoopA: number = "compile-loop-marker-a";\n'
    "  const squadopsCompileLoopB: string = 2026; // compile-loop-marker-b\n"
    "}\n"
)
_TS_SOURCE = re.compile(r"\.(?:ts|tsx)$")


def _is_suite_path(path: str) -> bool:
    return "__tests__/" in path or ".test." in path or ".spec." in path


def _two_type_errors(content: str) -> str:
    """The first non-test TypeScript file of a develop emission with two type errors added —
    a ``lib/`` file first, since an App Router route or page restricts what it may declare."""
    blocks = [
        m
        for m in _ADDRESSED_BLOCK.finditer(content)
        if _TS_SOURCE.search(m.group("info").partition(":")[2])
        and not _is_suite_path(m.group("info").partition(":")[2])
    ]
    if not blocks:
        return content
    target = next(
        (m for m in blocks if m.group("info").partition(":")[2].startswith("lib/")), blocks[0]
    )
    body = target.group("body")
    faulted = body + ("" if body.endswith("\n") else "\n") + _TWO_TYPE_ERRORS.lstrip("\n")
    return content[: target.start("body")] + faulted + content[target.end("body") :]


#: #3170: a Luau source file, and the ones a headless test never loads (a client script).
_LUAU_SOURCE = re.compile(r"\.luau?$")
_LUAU_CLIENT = re.compile(r"(?:^|/)Client/|\.(?:client|local)\.luau?$")
#: A string literal on one line, in any of Luau's three quotes, escapes kept.
_LUAU_STRING = re.compile(r"""(?P<q>["'`])(?P<text>(?:\\.|(?!(?P=q)).)*)(?P=q)""")
#: Text a player reads: at least two words. A service name, a property or an instance name
#: is one.
_TWO_WORDS = re.compile(r"\S \S")


def _luau_code(line: str) -> str:
    """``line`` up to its comment: a ``--`` outside every string literal."""
    quote = ""
    i = 0
    while i < len(line):
        char = line[i]
        if quote:
            if char == "\\":
                i += 1
            elif char == quote:
                quote = ""
        elif char in "\"'`":
            quote = char
        elif line.startswith("--", i):
            return line[:i]
        i += 1
    return line


def _held_lines(text: str | None) -> frozenset[str]:
    """The lines a file the product already holds is made of, indentation aside."""
    return frozenset(line.strip() for line in text.split("\n")) if text else frozenset()


def _luau_text_drops_a_word(path: str, body: str, product: Mapping[str, str] | None = None) -> str:
    """``body`` with the first player-facing text the change adds cut by its last word, or
    unchanged.

    The #3170 shape: a client script that shows "5 lives" where its criterion's scenario reads
    "5 lives left". The scenario's assertion executes and fails with the two texts side by
    side, which is what the repair is shown. Only a Luau source file is touched, never a spec,
    and only a literal on a code line: a changed comment would change no behaviour, and the
    fault would read as applied and prove nothing.

    **A text the product already holds is left alone** (#3208). ``product`` is the text the
    product holds for each path, and a literal on a line its file already has is an existing
    element's, which no criterion of this change reads. On the first played product's HUD the file's first text
    is the level label, 146 lines above the hint the diagnostic's increment added: the cut
    landed there, the scenario passed and no repair was asked for. A path ``product`` doesn't
    hold is a new file, and every line of it is the change's."""
    if not _LUAU_SOURCE.search(path) or _is_suite_path(path):
        return body
    held = _held_lines((product or {}).get(path))
    lines = body.split("\n")
    for i, line in enumerate(lines):
        if line.strip() in held:
            continue
        code = _luau_code(line)
        for literal in _LUAU_STRING.finditer(code):
            text = literal.group("text")
            if not _TWO_WORDS.search(text):
                continue
            cut = text.rstrip().rsplit(" ", 1)[0]
            lines[i] = line[: literal.start("text")] + cut + line[literal.end("text") :]
            return "\n".join(lines)
    return body


def _luau_player_text_drops_a_word(content: str, product: Mapping[str, str] | None = None) -> str:
    """The emission with one file's player-facing text cut (``_luau_text_drops_a_word``): the
    first client script that adds one, since a headless spec loads none and the play scenario
    is then the verifier that meets it, and failing that the first other Luau source."""
    blocks = [
        m
        for m in _ADDRESSED_BLOCK.finditer(content)
        if _LUAU_SOURCE.search(m.group("info").partition(":")[2])
    ]
    client_first = sorted(
        blocks, key=lambda m: not _LUAU_CLIENT.search(m.group("info").partition(":")[2])
    )
    for block in client_first:
        body = block.group("body")
        faulted = _luau_text_drops_a_word(block.group("info").partition(":")[2], body, product)
        if faulted != body:
            return content[: block.start("body")] + faulted + content[block.end("body") :]
    return content


#: True in Luau only where the engine runs the script: ``game`` is the engine's DataModel there,
#: and a table or nothing under a headless loader (read under Lune 0.11.2 on 2026-12-10: ``nil``
#: for no ``game``, ``table`` for a loader's own). What a fault guards with it, only a play meets.
LUAU_RUN_BY_THE_ENGINE = 'typeof(game) == "Instance"'

#: #3452: a script the engine runs on the server. A headless spec loads none.
_LUAU_SERVER = re.compile(r"(?:^|/)Server/|\.server\.luau?$")
#: A whole number of two or more, as code writes one: never part of a name, a decimal, a hex
#: literal or an index. 0 and 1 are left: they are flags, first items and identities far more
#: often than a rule's value.
_LUAU_WHOLE = re.compile(r"(?<![\w.\[])(?P<n>[2-9]|[1-9]\d+)(?![\w.\]])")
#: A line whose numbers place, size, colour or time something, and state no rule a player meets.
_LUAU_NOT_A_RULE = re.compile(
    r"\b(?:UDim2?|Vector[23]|Color3|CFrame|Rect|TweenInfo|NumberRange|NumberSequence|"
    r"BrickColor|Font|Enum|task|wait|delay|tick|random)\b|\bfrom(?:RGB|HSV|Scale|Offset)\b"
    r"|^\s*for\b"
    # An engine property that sizes, layers or fades what is shown. Found on stored emissions of
    # this product's increments: the first number two of them added was a label's text size.
    r"|\.(?:\w*Size\w*|\w*Transparency|\w*Padding\w*|\w*Radius|\w*Thickness|ZIndex|LayoutOrder|"
    r"DisplayOrder|Rotation|LineHeight|Volume|PlaybackSpeed|FieldOfView|Brightness)\s*="
)
#: A line that computes or decides something: it assigns, compares, does arithmetic or returns.
_LUAU_COMPUTES = re.compile(r"[=<>+\-*/%]|\breturn\b")


def _luau_rule_number_changed(
    path: str, body: str, product: Mapping[str, str] | None = None
) -> str:
    """``body`` with the first rule's number the change adds raised by one where the engine
    runs it, or unchanged.

    The certification's seeded gameplay defect (#3452): a rule that plays and is wrong, such as
    a reward of 6 where its criterion's scenario reads 5. The candidate still loads and plays,
    and the assertion executes and fails with the two values side by side, which is what the
    run's correction is shown.

    **Only a play reads the raised number** (#3491). The number becomes an expression that is
    one more where the engine runs the script and itself everywhere else, so a headless
    criterion on the same number passes and the play is the first check to fail. Raised
    outright, the 2.10 certification's rehearsal (2026-12-07) failed its headless suite 81
    seconds after the emission, was repaired there, and no play ever read the seeded value: an
    approved proposal pins a rule's number headless wherever a play's check can't pin it alone.
    The line ends with the injection's marker in a comment.

    **What is a rule's number here:** a whole number of two or more, on a code line that assigns,
    compares, computes or returns, outside every string and comment. A line that places, sizes,
    colours or times something is passed over, and so is a loop's header: a changed bound more
    often breaks the script than changes what a player meets.

    **A line the product already holds is left alone,** as ``_luau_text_drops_a_word`` leaves
    one (#3208): a number on it is an existing rule's, which no criterion of this change reads."""
    if not _LUAU_SOURCE.search(path) or _is_suite_path(path):
        return body
    held = _held_lines((product or {}).get(path))
    lines = body.split("\n")
    for i, line in enumerate(lines):
        if line.strip() in held:
            continue
        code = _luau_code(line)
        bare = _LUAU_STRING.sub(lambda m: " " * len(m.group(0)), code)
        if _LUAU_NOT_A_RULE.search(bare) or not _LUAU_COMPUTES.search(bare):
            continue
        number = _LUAU_WHOLE.search(bare)
        if number is None:
            continue
        stated = int(number.group("n"))
        seeded = f"(if {LUAU_RUN_BY_THE_ENGINE} then {stated + 1} else {stated})"
        # The marker is in a comment, as the stall's is: the line writes no console line of its
        # own, and a diff must still read as injected, never as the squad's.
        lines[i] = (
            f"{line[: number.start('n')]}{seeded}{line[number.end('n') :]} "
            f"-- {INJECTED_CLAIM_MARKER} (#3491)"
        )
        return "\n".join(lines)
    return body


def _luau_rule_number_is_off_by_one(content: str, product: Mapping[str, str] | None = None) -> str:
    """The emission with one file's rule number raised for the engine
    (``_luau_rule_number_changed``): the first server script that adds one, since a play's
    assertion most often reads what the server decides; failing that the first client script;
    failing that the first other Luau source. A spec that loads any of them reads the stated
    number (#3491)."""
    blocks = [
        m
        for m in _ADDRESSED_BLOCK.finditer(content)
        if _LUAU_SOURCE.search(m.group("info").partition(":")[2])
    ]

    def rank(block: re.Match[str]) -> int:
        path = block.group("info").partition(":")[2]
        return 0 if _LUAU_SERVER.search(path) else 1 if _LUAU_CLIENT.search(path) else 2

    for block in sorted(blocks, key=rank):
        body = block.group("body")
        faulted = _luau_rule_number_changed(block.group("info").partition(":")[2], body, product)
        if faulted != body:
            return content[: block.start("body")] + faulted + content[block.end("body") :]
    return content


#: #3222 (the 2.8.1 plan's item 5): the line a client script gets, which throws where the engine loads
#: the script and nowhere else. ``typeof(game)`` is ``"Instance"`` only where ``game`` is the
#: engine's DataModel: the product's headless loader builds ``game`` as a table (the first played product's
#: ``tests/harness.luau``), so its specs load the file and pass, and only the play meets the throw.
#: Named for the marker, so a console line or a diff reads as injected, never as the squad's.
#:
#: #3272: the thrown text ends with its run's own mark (``run_mark``), which ``inject`` puts in
#: place of :data:`RUN_MARK_UNSET`. A play's reading then names an error no other run threw, so
#: a later prompt that holds the mark was told about this run's failure and no other's.
RUN_MARK_UNSET = "run mark unset"
LUAU_CLIENT_THROW = (
    f'if {LUAU_RUN_BY_THE_ENGINE} then error("{INJECTED_CLAIM_MARKER} (#3222): the client '
    f'stops at start [{RUN_MARK_UNSET}]") end'
)
_RUN_ID = re.compile(r"run_[0-9a-f]+")


def run_mark(task_id: str) -> str:
    """The mark an injected fault's own text carries for the run ``task_id`` belongs to: twelve
    hex digits of the run id's digest, so every task of a run gives the same one and a reader
    can work it out from a task id alone. A task id that names no run is marked by itself."""
    run = _RUN_ID.search(task_id)
    digest = hashlib.sha256((run.group(0) if run else task_id).encode()).hexdigest()
    return f"run mark {digest[:12]}"


def _luau_client_throws_at_start(content: str) -> str:
    """The emission with its first client script made to throw where the engine loads it, or
    unchanged when the change touches no client script.

    Rehearsal 3's B-2 shape (#3200): the candidate's ``Scoreboard.luau`` threw at the client's start, so
    the title screen never appeared and every play read ``setup_failed`` where the baseline's had
    been met. Not executed, so the cycle reads ``blocked_unverified`` and a Campaign routes it to
    §10 row 8, which is what the diagnostic is about. A spec that failed would read ``rejected``
    and route row 12 instead, which is why the throw is held out of the headless loader.

    The line goes after the file's leading comments and directives (``--!strict`` stays first),
    so it runs when the script loads."""
    return _first_client_script_opens_with(content, LUAU_CLIENT_THROW)


#: #3284 (the 2.9 certification window's case 10): the line a client script gets, which never
#: finishes where the engine loads the script, and raises nothing. Guarded as the throw is, so
#: the headless loader runs past it. The marker is in a comment: a stalled script writes no
#: console line, and a diff must still read as injected.
LUAU_CLIENT_STALL = (
    f"if {LUAU_RUN_BY_THE_ENGINE} then while true do task.wait(1) end end "
    f"-- {INJECTED_CLAIM_MARKER} (#3284): the client never finishes starting"
)


def _luau_client_stalls_at_start(content: str) -> str:
    """The emission with its first client script made to wait forever where the engine loads it,
    or unchanged when the change touches no client script.

    The setup failure SIP-0117 R5.32 must *not* attribute: the candidate's plays read
    ``setup_failed`` as the throw's do, and its console names no script error, since nothing
    raised. So the attribution's third condition fails, the run spends no correction, and the
    cycle reads ``blocked_unverified``. Placed as the throw is."""
    return _first_client_script_opens_with(content, LUAU_CLIENT_STALL)


def _first_client_script_opens_with(content: str, line: str) -> str:
    """``content`` with ``line`` put into its first client script, after the file's leading
    comments and directives, so it runs when the script loads. Unchanged when the emission
    holds no client script: a suite's file and a shared module are passed over."""
    for block in _ADDRESSED_BLOCK.finditer(content):
        path = block.group("info").partition(":")[2]
        if not (_LUAU_SOURCE.search(path) and _LUAU_CLIENT.search(path)) or _is_suite_path(path):
            continue
        lines = block.group("body").split("\n")
        at = next(
            (
                i
                for i, text in enumerate(lines)
                if text.strip() and not text.lstrip().startswith("--")
            ),
            len(lines),
        )
        lines.insert(at, line)
        return content[: block.start("body")] + "\n".join(lines) + content[block.end("body") :]
    return content


#: SIP-0096 §17a's diagnostic: the 2026-09-01 false positive — a correct `@/lib` alias import
#: refused by `declared_imports`, which the model then degraded to a relative path to comply.
_ALIAS_IMPORT = re.compile(r"""from\s+['"](?P<spec>@/lib/[^'"]+)['"]""")
PLANTED_CRITERION_ID = "vc-declared-imports-lib-alias"


def _planted_alias_row(artifacts: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """A failing ``declared_imports`` row on the first file that imports through the ``@/lib``
    alias — the valid import the check once refused — or None when no file does."""
    for artifact in artifacts:
        name, content = str(artifact.get("name") or ""), str(artifact.get("content") or "")
        match = _ALIAS_IMPORT.search(content)
        if match is None or _is_suite_path(name):
            continue
        return {
            "check": "acceptance:declared_imports",
            "severity": "error",
            "params": {"file": name},
            "description": "",
            "status": "failed",
            "actual": {"file": name, "undeclared": [match.group("spec")]},
            "reason": f"unresolved import '{match.group('spec')}': not a declared dependency",
            "passed": False,
            "evidence_gap": False,
            "criterion_id": PLANTED_CRITERION_ID,
        }
    return None


#: The runtime's seam where an increment is launched against the accepted baseline (SIP-0109
#: §7.3, ``CampaignProgress._propose_launch``). A fault there transforms the baseline the increment
#: frames from, not an agent's emission, so it is named by its seam rather than a task (#2279). It
#: acts before §24bm's late-answer carry, so a late answer reaches its question as it reaches a
#: real one (#2290).
INCREMENT_BASELINE_SEAM = "runtime:increment_baseline"

#: The question the increment-baseline fault declares. The id and the question are constant, so a
#: late answer recorded against an expired escalation is carried into the next increment's
#: baseline by §24bm's match on both, and the tier reads it there.
INJECTED_QUESTION_ID = "injected-open-question"
INJECTED_QUESTION = (
    "Diagnostic fault (#2279): should the list of runs be paginated? The PRD does not ask "
    "this; the question is injected so the plan-review tier escalates."
)


def _increment_design_asks(manifest: str) -> str:
    """The baseline with one more decision, unresolved: the design asks a question.

    An increment's manifest is the accepted one with the approved delta applied, and a delta
    cannot carry a decision, so an increment's design never asks anything and the tier always
    reads it as quiet (2.2.1 plan §2). This is the one shape that makes it ask.

    A baseline that already holds the decision keeps it, answered or not: applied again, the
    fault asks once, and never overwrites the answer a late answer's carry wrote (#2290).
    """
    import yaml

    data = yaml.safe_load(manifest)
    decisions = list(data.get("decisions") or [])
    if any(d.get("id") == INJECTED_QUESTION_ID for d in decisions):
        return manifest
    decisions.append(
        {"id": INJECTED_QUESTION_ID, "unresolved": True, "question": INJECTED_QUESTION}
    )
    data["decisions"] = decisions
    return yaml.safe_dump(data, sort_keys=False)


class FaultScope(Enum):
    """Which attempts of the target task take the fault — the scope of "once" (#1310).

    "Apply once" (#1304) exists so the loop can be *seen recovering*; but which recovery a
    fault exists to watch differs per fault, and one global rule put ``qa_suite_absent``
    on the wrong side of it. Its recovery is the REPAIR that supplies the missing suite
    (L2, #1269) — not the emission retry, which under FIRST_ATTEMPT emitted a good suite,
    succeeded, and never let the task reach correction (`cyc_e38566bb7b5d`: "correction
    rounds: 0"). The diagnostic bit and proved nothing about the seam it names.
    """

    #: The task's first attempt only. Right for a fault whose recovery is a repair or a
    #: re-take of that same task — the retry that follows must run clean.
    FIRST_ATTEMPT = "first_attempt"
    #: Every emission attempt of the target task — first and each emission retry (#566) —
    #: so the task exhausts its retries and fails into correction. Never the repair task
    #: (a different capability) and never a correction re-dispatch of the target, which
    #: carries ``prior_attempts`` without an emission-retry marker: that IS the recovery.
    ALL_EMISSION_ATTEMPTS = "all_emission_attempts"


@dataclass(frozen=True)
class Fault:
    """One named emission shape, and the attempts of the task that take it."""

    #: Suffix of the task id the fault applies to — the capability, as the executor names
    #: it (``task-run_x-m006-qa.test`` ends with ``qa.test``).
    task: str
    transform: Callable[[str], str]
    #: The roll that produced this shape, so a diagnostic's own record can cite it.
    found_in: str
    #: The prediction the fault exists to exercise.
    exercises: str
    #: The scope of "once" (#1310).
    scope: FaultScope = FaultScope.FIRST_ATTEMPT
    #: A hold, not a transform (1.8.2 item 15): the handler stops answering after the model
    #: returns, until the declared task timeout ends it. ``transform`` is then the identity.
    hold: bool = False
    #: A crash, not a transform (1.8.2 plan §4.1 ``redelivery``): the process exits after the
    #: model returns, in the producing role's own container — #1251's shape, on the roll's path.
    crash: bool = False
    #: A planted row, not a transform (§4.1 ``false-criterion``): given the task's artifacts, a
    #: failing verification row added to the task's own evaluation, or None when nothing in the
    #: artifacts carries the shape the row is about.
    plant_row: Callable[[Sequence[Mapping[str, Any]]], dict[str, Any] | None] | None = None
    #: The stacks whose emissions carry the file shape the fault is about; empty for any. A
    #: declaration on another stack's cycle is refused, since the fault could not bite there.
    stacks: frozenset[str] = frozenset()
    #: #1716: the same defect as ``transform``, applied to one file by its path. Set for a fault
    #: whose task self-evaluates (SIP-0086 §12a) and whose seam lies downstream of it: after
    #: each pass merges, the handed-on files are re-faulted, so a pass cannot deliver a
    #: repaired file while the diagnostic asks about what the task hands on. The loop still
    #: runs, and its texture is still read from it.
    file_transform: Callable[[str, str], str] | None = None
    #: #2279: a seed fault, not an emission's: ``seed`` applies it to the baseline an increment is
    #: launched against, and ``task`` names that seam (``INCREMENT_BASELINE_SEAM``).
    seed_transform: Callable[[str], str] | None = None
    #: #3208: ``transform`` for a fault that acts on what the change adds, so it is also given
    #: the text the product already holds, by path (``product_text``). Where set, ``inject``
    #: calls it, and ``held_through_pass`` holds the one line it changed: a per-file transform
    #: run again on a file that already carries the cut would cut it a second time.
    product_transform: Callable[[str, Mapping[str, str]], str] | None = None
    #: #3605: ``transform`` for a fault that acts on what the launch bound, so it is also given
    #: the task's resolved config: the proposal's ``campaign_proposal`` block is there. Where
    #: set, ``inject`` calls it in place of ``transform``.
    launch_transform: Callable[[str, Mapping[str, Any]], str] | None = None
    #: #3222: whether a Campaign's repair and retry cycles of the increment carry it too. They
    #: run under the increment's profile, so without this a fault meant for the increment's first
    #: candidate would be built into the repair's as well, and no repair could pass.
    bound_cycles: bool = True

    @property
    def transforms_emission(self) -> bool:
        """Whether ``inject`` applies it: a hold, a crash, a planted row and a seed fault act at
        other seams."""
        return not (
            self.hold or self.crash or self.plant_row is not None or self.seed_transform is not None
        )


_ANCHOR_LINE = re.compile(r"^(?P<lead>\s*(?:-\s+)?anchor:\s*)(?P<value>\S.*?)\s*$")


def _proposal_reuses_inherited_anchor(content: str, resolved_config: Mapping[str, Any]) -> str:
    """The proposal, with the anchor of the first page it adds replaced by the anchor of a page
    another Campaign of the product added (SIP-0109 §24fa): the one line, and nothing else.

    Unchanged, so the injector says it did not bite, when the launch bound no inherited page,
    the answer holds no change request that parses, or no criterion in it adds a page with an
    anchor of its own. A criterion on an inherited page's own route is left alone: naming that
    page's anchor there is a change to the page, which the rails take."""
    # deferred (pair): the campaigns package reads this module at load (launch_requests)
    from squadops.campaigns.change_request import SurfaceKind

    # deferred (pair): the campaigns package reads this module at load (launch_requests)
    from squadops.campaigns.product_routes import INHERITED_PAGES

    block = resolved_config.get("campaign_proposal")
    pages = block.get(INHERITED_PAGES) if isinstance(block, Mapping) else None
    taken = [
        p
        for p in (pages if isinstance(pages, list) else ())
        if isinstance(p, Mapping) and p.get("route") and p.get("anchor")
    ]
    text = _first_yaml_block_or_none(content)
    if not taken or not text or text not in content:
        return content
    try:
        authored = yaml.safe_load(text)
    except yaml.YAMLError:
        return content
    criteria = authored.get("criteria") if isinstance(authored, Mapping) else None
    inherited_routes = {str(p["route"]) for p in taken}
    reused = str(taken[0]["anchor"])
    nth = 0
    for criterion in criteria if isinstance(criteria, list) else ():
        if not isinstance(criterion, Mapping) or not criterion.get("anchor"):
            continue
        nth += 1
        if (
            criterion.get("surface_kind") == SurfaceKind.CLIENT_ROUTE
            and str(criterion.get("surface")) not in inherited_routes
            and str(criterion["anchor"]) != reused
        ):
            return content.replace(text, _with_nth_anchor(text, nth, reused), 1)
    return content


def _with_nth_anchor(text: str, nth: int, anchor: str) -> str:
    """``text`` with its ``nth`` ``anchor:`` line naming ``anchor``, every other byte kept."""
    lines, seen = text.split("\n"), 0
    for at, line in enumerate(lines):
        found = _ANCHOR_LINE.match(line)
        if found is None:
            continue
        seen += 1
        if seen == nth:
            lines[at] = f'{found["lead"]}"{anchor}"'
            break
    return "\n".join(lines)


#: Every declared fault. Adding one is a declaration, not a policy change: the transform
#: reproduces a shape a real roll produced, and ``found_in`` says which.
FAULTS: dict[str, Fault] = {
    "qa_suite_absent": Fault(
        task=TaskType.QA_TEST,
        transform=_strip_fences,
        found_in="#1268 — 14 attempts across the 1.7.1 counted rolls",
        exercises="L2 (#1269): a repair that supplies the suite an emission failure lacked "
        "is retested",
        # #1310: the recovery under test is the repair, so the emission retries must not
        # be the thing standing between the fault and the seam.
        scope=FaultScope.ALL_EMISSION_ATTEMPTS,
    ),
    "qa_suite_at_path_prefix": Fault(
        task=TaskType.QA_TEST,
        transform=_prefix_paths_with_path_segment,
        found_in="#1272 — React roll 5 (cyc_ca02bed7fbb4)",
        exercises="L8 (#1272): no emission lands under a literal `path/` prefix",
    ),
    # Renamed from `qa_suite_vitest_own_frame_type_error` (#1304): the shape is no longer
    # vitest-only, and a name that says otherwise would misdescribe what a diagnostic ran.
    "qa_suite_own_frame_failure": Fault(
        task=TaskType.QA_TEST,
        transform=_qa_suite_own_frame_failure,
        found_in="#1270 — React roll 4 (cyc_de4b2dea73a0), R2 falsified",
        exercises="L7 (#1270): an own-frame failure in a qa-owned file routes to `qa.test_repair`",
    ),
    "repair_prose_only": Fault(
        task=TaskType.QA_TEST_REPAIR,
        transform=_strip_fences,
        found_in="#1273 — Next.js roll 1 (cyc_9be98128f0e9)",
        exercises="L4 (#1273): a prose-only repair is refunded rather than verified",
    ),
    # 1.7.4 plan §3.1: the two void counted rolls in two lines (#1318, #1364) were reached
    # by chance; this makes the shape exercisable. #1506 split it in two, because since #1372
    # gave the builder an aimed retry one fault cannot reach both seams: the retry recovers
    # attempt 2 before the task ever fails into correction. This one is R1's — first attempt
    # only, so the recovery under test is the retry that carries the fact.
    "builder_emission_contentless": Fault(
        task=TaskType.BUILDER_ASSEMBLE,
        transform=_strip_fences,
        found_in="#1364 — 1.7.3 counted roll 1 (cyc_af7dd4ad95b0), void: a 160-token first "
        "emission with no fence",
        exercises="R1 (#1372): the contentless builder attempt is retried with its "
        "emission-shape fact, and the retry's emission is accepted",
    ),
    # #1506: F1's — the same shape on every emission attempt, so the builder exhausts its
    # retries and fails into correction, and the accepted patch's framework rows are composed
    # from the patched set (#1374). The 1.7.5 diagnostic could not reach this seam on any deploy
    # carrying #1372 (plan §3.9a, record §4); the scope #1310 added for `qa_suite_absent` is
    # exactly what it lacked.
    "builder_emission_contentless_all_attempts": Fault(
        task=TaskType.BUILDER_ASSEMBLE,
        transform=_strip_fences,
        found_in="#1506 — the 1.7.5 contentless-builder diagnostic: R1 reached, F1 unreachable "
        "since #1372's retry recovers the builder before correction",
        exercises="F1 (#1374): a builder attempt contentless through its emission retries fails "
        "into correction, and the accepted patch's framework rows are re-derived from the "
        "patched set, never composed from the contentless attempt",
        scope=FaultScope.ALL_EMISSION_ATTEMPTS,
    ),
    # 1.8.0 plan §4.1: the dev lane had no fault, so no diagnostic could force a development
    # repair and Scoped Code Revision's dev grant (SIP-0107 §38 step 3) had nothing to prove
    # itself on. First attempt only: the develop task hands the faulted join on, the qa task's
    # probes reject the app, and the development repair that follows runs clean. #1716: "the
    # emission takes it" stopped being enough when the develop task began self-evaluating
    # (1.8.2) — a pass reverted it on A′ — so it is held through each pass's merge.
    "dev_join_response_omits_declared_fields": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_join_response_omits_declared_fields,
        file_transform=_join_file_without_fields,
        found_in="#1029's response floor — 1.6.3 Next.js set record §6: rolls 1, 4 and 5 rejected, "
        "correctly, on a join response that failed the frozen floor every round",
        exercises="the dev lane: a probe failure on a developer-owned route is repaired by a "
        "development repair aimed at the probe-owned slot, verified and applied",
    ),
    # 1.7.4 plan §3.1: A1's exercise. The correction task id carries the round as its
    # attempt index (``corr-<run>-00-data.analyze_failure``), so FIRST_ATTEMPT is round 0's
    # analysis only and the rounds after it run clean — the readout asks whether the
    # decision of that round inherited the claim. Reached only behind a failure, so a
    # diagnostic chains it after a failure-producing fault (#1298).
    # 1.8.2 plan §4.1, the unattended-chain diagnostic's hang cycle: a hold, not a transform.
    "handler_hang": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_unchanged,
        found_in="#995 — V7 roll 1: the final development.develop attempt was killed by the "
        "1,800 s task timeout mid self-eval; the hang a campaign left unattended must survive "
        "(1.8.2 plan §4.1 unattended-chain)",
        exercises="item 15: the hung task fails at the declared task timeout as a typed "
        "task_timeout fact, and the run proceeds to correction or termination",
        hold=True,
    ),
    # 1.8.2 plan §4.1 `compile-loop`: SIP-0086 §12a's passes, on the stack whose build stops at
    # the first type error. First attempt only — the passes are what the diagnostic watches.
    "compile_loop_two_type_errors": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_two_type_errors,
        found_in="#1580 (SIP-0086 §12a's evidence) — the 2026-09-15 readiness probe (SIP-0107 "
        "§46m): the named type error fixed in six trials of six, and every build stopped at a "
        "second one the evidence never showed",
        exercises="§12a: the task compiles until clean — both errors repaired by its own passes, "
        "zero correction rounds, every pass in the usage ledger",
        stacks=frozenset({"nextjs_ts"}),
    ),
    # #3170, #3043's repair diagnostic on a played product: the scenario is the verifier. A
    # campaign's increments declare it through the `campaign-increment-source-wrong-text`
    # request profile.
    "luau_player_text_drops_a_word": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_luau_player_text_drops_a_word,
        product_transform=_luau_player_text_drops_a_word,
        found_in="#3170 — no roll produced it: modelled on the second skills replay's HUD-text "
        "case (SIP-0116 §17s), where the criterion is the text a label shows a player",
        exercises="#3043's repair diagnostic: the increment's frozen play scenario executes and "
        "fails on the candidate with the wrong text, a development repair is routed, and the "
        "same scenario, by digest, passes",
        stacks=PLAYED_PROFILES,
    ),
    # #3452, the 2.10 certification's seeded gameplay defect: a rule that plays and is wrong.
    # A campaign's increments declare it through `campaign-increment-source-wrong-rule`.
    "luau_rule_number_off_by_one": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_luau_rule_number_is_off_by_one,
        product_transform=_luau_rule_number_is_off_by_one,
        found_in="#3452 — no roll produced it: modelled on #3170's wrong-text fault, with the "
        "defect in a rule's value where that one's is in a text. #3491: the value is wrong only "
        "where the engine runs it, after the 2.10 rehearsal's headless suite caught it first",
        exercises="the 2.10 certification's seeded defect: the increment's frozen play scenario "
        "executes and fails on the candidate with the rule's wrong value, the run's correction "
        "repairs the seeded line, and the same scenario, by digest, passes",
        stacks=PLAYED_PROFILES,
        # A Campaign-level repair or retry of the increment builds clean, as #3222's does: the
        # defect is the first candidate's, and what follows it is the recovery.
        bound_cycles=False,
    ),
    # #3222, the 2.8.1 plan's item 5: the Campaign-level repair at §10 row 8 on a played product.
    # A campaign's increments declare it through `campaign-increment-source-client-stops`.
    "luau_client_throws_at_start": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_luau_client_throws_at_start,
        found_in="#3200 — the 2.8 demonstration's rehearsal 3, B-2 (cyc_4c0ec08c327d): the "
        "candidate's Scoreboard.luau threw at the client's start and every play read setup_failed",
        exercises="#3222: the increment's plays read not executed where the baseline's setup was "
        "met, the cycle ends blocked_unverified, the Campaign routes §10 row 8, and its repair "
        "cycle, built without the fault, passes the same frozen scenarios",
        stacks=PLAYED_PROFILES,
        bound_cycles=False,
    ),
    # #3284, the 2.9 certification window's case 10: a setup failure nothing attributes.
    # A campaign's increments declare it through `campaign-increment-source-client-stalls`.
    "luau_client_stalls_at_start": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_luau_client_stalls_at_start,
        found_in="#3284 — no roll produced it: modelled on #3200's rehearsal 3, with the "
        "client waiting forever where that one threw, so its console names no script error",
        exercises="SIP-0117 R5.32's negative: the candidate's plays read setup_failed, the "
        "attribution is kept and reads no script error named, no in-run correction is "
        "dispatched, and the cycle ends blocked_unverified",
        stacks=PLAYED_PROFILES,
        bound_cycles=False,
    ),
    # 1.8.2 plan §4.1 `false-criterion`: SIP-0096 §17a's first case, on the task's own rows.
    "false_criterion_alias_import": Fault(
        task=TaskType.DEVELOPMENT_DEVELOP,
        transform=_unchanged,
        found_in="#1580 (SIP-0096 §17a's first case) — 2026-09-01: a correct `@/lib` alias "
        "import refused by a false-positive declared_imports, which the model degraded to a "
        "relative path to comply (fixed at acceptance_checks.py:760)",
        exercises="§17a: the producer leaves the correct import unchanged and disputes the row; "
        "the row reads contested, the analyzer confirms, and the round refunds",
        plant_row=_planted_alias_row,
        stacks=frozenset({"nextjs_ts"}),
    ),
    # 1.8.2 plan §4.1 `redelivery`: the qa agent's process killed mid-repair, on the roll's own
    # path, in the producing role's container (#1251). The broker redelivers the same task id,
    # so the fault kills each delivery, until the task's attempts run out (#1977).
    "qa_repair_process_killed": Fault(
        task=TaskType.QA_TEST_REPAIR,
        transform=_unchanged,
        found_in="#1626 / #1627 — the qa agent SEGFAULTED on one message and was restarted 37 "
        "times on its redelivery, with no record and no termination",
        exercises="#1977's bound and #1626's containment: the task run within its attempts, then "
        "quarantined and a typed FAILED for the original task id, the queue drained, and the run "
        "leaving `running`",
        crash=True,
    ),
    "analyzer_false_source_claim": Fault(
        task=TaskType.DATA_ANALYZE_FAILURE,
        transform=_false_source_claim,
        found_in="#968 — SIP-0104 P6 window roll 6: three claims in one roll, each refuted by "
        "the file it was about, one carried verbatim into the correction decision",
        exercises="A1 (#968): a correction decision does not inherit an analyzer claim the "
        "source refutes",
    ),
    # 2.3 plan §2 (#2279): the plan-review tier's timeout half, read live. Declared on a
    # campaign's increments through the `campaign-increment-asks` request profile.
    # #3605, the live demonstration the outside review of #3591 requires: a Campaign's proposals
    # declare it through `campaign-increment-source-reused-anchor`.
    "proposal_reuses_inherited_anchor": Fault(
        task=TaskType.STRATEGY_PROPOSE_INCREMENT,
        transform=_unchanged,
        launch_transform=_proposal_reuses_inherited_anchor,
        found_in="#2997 — no roll produced it: found by reading while #2783 was built. No "
        "promotion on the deploy had recorded an added page, so no proposer had one to reuse",
        exercises="SIP-0109 §24fa live: a proposal adding a page that names an id of a page "
        "another Campaign added is returned by the rails as anchor_not_unique, and the "
        "proposer's revision, which the fault leaves alone, is taken",
        # A repair or a retry runs no proposal (§10a), so there is nothing of it to carry.
        bound_cycles=False,
    ),
    "increment_design_asks": Fault(
        task=INCREMENT_BASELINE_SEAM,
        transform=_unchanged,
        found_in="#2279 — the 2.2.1 plan §2: an increment's design never asks, so the tier's expiry, "
        "park, row 15, no-progress stop and late answer were read only in unit tests",
        exercises="SIP-0109 §24bk and §24bm live: an escalation expires at the bound, parks the "
        "increment, row 15 proposes again, and a late answer is carried into the next "
        "increment's baseline, where the tier reads it",
        seed_transform=_increment_design_asks,
    ),
}


class UnknownFault(ValueError):
    """A cycle declares a fault the framework does not define."""


class UnreachableFault(ValueError):
    """A declared fault names a task whose emission seam does not call the injector."""


def declared_faults(resolved_config: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The fault names a cycle declares, in declaration order. Empty for a normal cycle.

    **A comma-separated string is a list** (#1298). ``execution_overrides`` reaches a cycle
    through ``squadops cycles create --set k=v``, whose values are strings with no coercion,
    so a declaration of two faults has no other way to arrive. Without this the chained
    diagnostic — one cycle taking an own-frame suite failure and then a prose-only repair —
    could not be launched at all, and that chain is how the 1.7.2 set exercises three of its
    predictions. Fault names are identifiers and never contain a comma.
    """
    if not resolved_config:
        return ()
    declared = resolved_config.get(DECLARATION_KEY)
    if not declared:
        return ()
    if isinstance(declared, str):
        declared = [part for part in (p.strip() for p in declared.split(",")) if part]
    return tuple(str(name) for name in declared)


def bound_cycle_faults(declared: Sequence[str] | str | None) -> list[str]:
    """The faults a Campaign's repair or retry cycle of the increment carries: those declared,
    less each whose ``bound_cycles`` is False (#3222). Unknown names pass through, so
    ``validate_declaration`` still refuses them by name at the cycle's preflight."""
    names = declared_faults({DECLARATION_KEY: declared} if declared else None)
    return [n for n in names if n not in FAULTS or FAULTS[n].bound_cycles]


def validate_declaration(resolved_config: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The declared faults, refused loudly if any is unknown or cannot be reached.

    **Refused, not ignored.** A diagnostic whose fault silently never fires reports a green
    cycle and reads as evidence that the loop handled the fault — the opposite of what
    happened. So an unknown name, or a known one whose seam does not call the injector, is
    a cycle-create failure.
    """
    names = declared_faults(resolved_config)
    unknown = [name for name in names if name not in FAULTS]
    if unknown:
        raise UnknownFault(
            f"unknown fault(s) {sorted(unknown)}; declared faults are {sorted(FAULTS)}"
        )
    unreachable = sorted({FAULTS[name].task for name in names} - INJECTED_TASKS - RUNTIME_SEAMS)
    if unreachable:
        raise UnreachableFault(
            f"fault(s) declared for task(s) {unreachable}, whose emission seam does not "
            f"call inject(); wired tasks are {sorted(INJECTED_TASKS)}"
        )
    off_stack = _declared_off_stack(names, resolved_config)
    if off_stack:
        raise UnreachableFault(
            f"fault(s) {off_stack} transform a file shape this cycle's stack does not emit"
        )
    return names


def _declared_off_stack(names: Sequence[str], resolved_config: Mapping[str, Any] | None) -> list:
    """The declared faults whose stacks exclude this cycle's development profile."""

    stack = effective_development_profile(resolved_config)
    return sorted(n for n in names if FAULTS[n].stacks and stack not in FAULTS[n].stacks)


#: The capabilities whose emission seam calls ``inject``. Held to the call sites by
#: ``test_every_declared_fault_is_reachable_from_a_wired_seam`` — the list is what makes
#: an unreachable declaration a refusal instead of a silent no-op.
INJECTED_TASKS: frozenset[str] = frozenset(
    {
        TaskType.QA_TEST,
        TaskType.QA_TEST_REPAIR,
        TaskType.DEVELOPMENT_DEVELOP,
        # 1.7.4 plan §3.1: the builder's and the analyzer's emission seams.
        TaskType.BUILDER_ASSEMBLE,
        TaskType.DATA_ANALYZE_FAILURE,
        # #3605: the proposal's first answer, before its rails read it.
        TaskType.STRATEGY_PROPOSE_INCREMENT,
    }
)


#: The runtime seams that apply a declared fault (#2279), held to their call site by the
#: wiring test that enters at the seam (``test_tier_timeout_fault.py``).
RUNTIME_SEAMS: frozenset[str] = frozenset({INCREMENT_BASELINE_SEAM})


def seed(manifest: str, resolved_config: Mapping[str, Any] | None) -> str:
    """The baseline an increment frames from, as its declared seed faults leave it (#2279).

    Unchanged for a cycle that declares none, which is every cycle but a diagnostic. Each
    application logs itself, as ``inject`` does: an injected question that is not obvious in
    the log is one a record could mistake for the design's own.
    """
    for name in declared_faults(resolved_config):
        fault = FAULTS.get(name)
        if fault is None or fault.seed_transform is None:
            continue
        before = len(manifest)
        manifest = fault.seed_transform(manifest)
        logger.warning(
            "fault injected at %s: %s (%d -> %d chars)", fault.task, name, before, len(manifest)
        )
    return manifest


#: Set by the executor every time a task's outcome is handled, so the attempt that follows
#: can be told apart from the first (#1304).
PRIOR_ATTEMPTS_KEY = "prior_attempts"


def product_text(inputs: Mapping[str, Any] | None) -> dict[str, str]:
    """The text the product already holds, by path, as the task's own inputs carry it (#3208).

    Two inputs hold it, and neither is rendered into a prompt for this purpose:
    ``acceptance_workspace_files``, the accepted tree the task's evaluation reads, and
    ``source_repository.existing_files``, the current content of the files the task names. The
    second is the squad's latest for a path, so it wins. A path in neither is a new file."""
    held: dict[str, str] = {}
    workspace = (inputs or {}).get("acceptance_workspace_files")
    repository = (inputs or {}).get("source_repository")
    existing = repository.get("existing_files") if isinstance(repository, Mapping) else None
    for files in (workspace, existing):
        if isinstance(files, Mapping):
            held.update({str(p): t for p, t in files.items() if isinstance(t, str)})
    return held


def _first_change(before: str, after: str) -> tuple[str, str] | None:
    """The first line a fault changed, as it was and as it is, indentation aside: what a reader
    of the log needs to see which text was cut, and what a later pass is held to (#3208)."""
    for was, now in zip(before.split("\n"), after.split("\n"), strict=False):
        if was != now:
            return was.strip(), now.strip()
    return None


#: #3208: the line each product-aware fault changed, by task and fault, in this process. A
#: self-evaluation pass runs in the handler call that took the fault, so the hold reads it here.
#: Bounded: an agent's process serves many tasks, and only the newest few can still be in a pass.
_HELD_CHANGES: dict[tuple[str, str], tuple[str, str]] = {}
_HELD_CHANGES_KEPT = 64


def _hold_change(task_id: str, name: str, change: tuple[str, str]) -> None:
    _HELD_CHANGES[(task_id, name)] = change
    while len(_HELD_CHANGES) > _HELD_CHANGES_KEPT:
        del _HELD_CHANGES[next(iter(_HELD_CHANGES))]


def _with_change(content: str, change: tuple[str, str]) -> str:
    """``content`` with the held line as the fault left it. A pass that delivered the line as
    the model first wrote it has the cut put back; a file that carries the cut, or doesn't
    hold the line, is returned as it is, so no pass takes a second word."""
    was, now = change
    lines = content.split("\n")
    for i, line in enumerate(lines):
        if line.strip() == was:
            lines[i] = line[: len(line) - len(line.lstrip())] + now
            return "\n".join(lines)
    return content


def _is_first_attempt(task_id: str, inputs: Mapping[str, Any] | None) -> bool:
    """Whether this emission is the task's first — read off the inputs, never remembered.

    **Three markers, because two were not enough (#1304).** ``prior_attempts`` is the
    general one: the executor stamps it whenever a task's outcome is handled, so any later
    dispatch of that envelope carries it whatever caused the re-run. The other two are kept
    because they are independently truthful and cost nothing — ``emission_retry_feedback``
    (#566) for the emission retry, and a repair task's own attempt index.

    Before ``prior_attempts``, a re-dispatch from the CORRECTION loop carried neither of
    the other two, so the fault re-applied to every repaired emission and the loop could
    never be seen recovering — which is the entire thing a diagnostic watches. Observed on
    `cyc_06747fde42f2`: the same task id took the fault twice with a full correction round
    between.
    """
    supplied = inputs or {}
    if supplied.get(PRIOR_ATTEMPTS_KEY):
        return False
    if supplied.get("emission_retry_feedback"):
        return False
    attempt = re.search(r"-(\d{2})-", task_id)
    return attempt is None or attempt.group(1) == "00"


def _is_emission_retry(inputs: Mapping[str, Any] | None) -> bool:
    """A re-dispatch after an emission failure (#566) — the executor's own marker."""
    return bool((inputs or {}).get("emission_retry_feedback"))


def _applies(fault: Fault, task_id: str, inputs: Mapping[str, Any] | None) -> bool:
    """Whether this attempt is inside the fault's scope (#1310) — a table, not a branch."""
    return _SCOPE_RULES[fault.scope](task_id, inputs)


_SCOPE_RULES: dict[FaultScope, Callable[[str, Mapping[str, Any] | None], bool]] = {
    FaultScope.FIRST_ATTEMPT: _is_first_attempt,
    FaultScope.ALL_EMISSION_ATTEMPTS: lambda task_id, inputs: (
        _is_first_attempt(task_id, inputs) or _is_emission_retry(inputs)
    ),
}


def inject(
    content: object,
    *,
    handler_name: str,
    task_id: str,
    resolved_config: Mapping[str, Any] | None,
    inputs: Mapping[str, Any] | None = None,
) -> object:
    """The emission a declared fault turns this one into, or the emission unchanged.

    Called at the emission seam, before the shape is logged, so every readout downstream
    reads one consistent emission. The injection logs itself with the before/after size:
    an injected red that is not obvious in the log is one a record can mistake for real.
    """
    if not isinstance(content, str):
        return content
    names = declared_faults(resolved_config)
    if not names:
        return content
    for name in names:
        fault = FAULTS.get(name)
        if fault is None or not fault.transforms_emission or not task_id.endswith(fault.task):
            continue
        if not _applies(fault, task_id, inputs):
            logger.info(
                "fault_injection: %s declared for %s but this attempt is outside its scope "
                "(%s) — not applied (the recovery path is what the diagnostic observes)",
                name,
                task_id,
                fault.scope.value,
            )
            continue
        if fault.launch_transform is not None:
            faulted = fault.launch_transform(content, resolved_config or {})
        elif fault.product_transform is not None:
            faulted = fault.product_transform(content, product_text(inputs))
        else:
            faulted = fault.transform(content)
        if faulted != content:
            faulted = faulted.replace(RUN_MARK_UNSET, run_mark(task_id))
        if faulted == content:
            # #1300: "applied" and "applied and inert" used to print the same word, so a
            # fault that could not bite read as an exercise. The only signal was the two
            # char counts mid-line, which no readout compared.
            logger.warning(
                "fault_injection: DID NOT BITE %s on task=%s handler=%s — the emission was "
                "returned unchanged (%d chars), so the downstream path runs as if no fault "
                "were declared. THIS DIAGNOSTIC PROVES NOTHING about %s.",
                name,
                task_id,
                handler_name,
                len(content),
                fault.exercises,
            )
            return content
        change = _first_change(content, faulted)
        if change is not None and fault.product_transform is not None:
            _hold_change(task_id, name, change)
        logger.warning(
            "fault_injection: APPLIED %s to task=%s handler=%s chars %d -> %d scope=%s "
            "(found_in=%s exercises=%s) — this cycle is a DIAGNOSTIC and must not be counted. "
            "First line changed: %s",
            name,
            task_id,
            handler_name,
            len(content),
            len(faulted),
            fault.scope.value,
            fault.found_in,
            fault.exercises,
            f"{change[0][:120]!r} -> {change[1][:120]!r}" if change else "(none read)",
        )
        return faulted
    return content


#: How long a hold lasts if nothing ends it: a day, far past any declared task timeout. The
#: agent's own bound — the declared wait the dispatcher stamps on the task — cancels it first.
HANG_SECONDS = 24 * 60 * 60
#: A crash's exit status: SIGKILL's, as a kernel-killed process reports it (128 + 9).
CRASH_EXIT_CODE = 137
#: The process exit, bound here so a test can observe a crash without being killed by it.
_exit = os._exit


def held_through_pass(
    artifacts: list[dict[str, Any]],
    *,
    handler_name: str,
    task_id: str,
    resolved_config: Mapping[str, Any] | None,
    inputs: Mapping[str, Any] | None = None,
    pass_index: int,
) -> list[dict[str, Any]]:
    """The files a self-evaluation pass merged, with each declared fault that must survive the
    task's own loop re-applied to them (#1716) — the files unchanged for a cycle with none.

    On A′'s ``dev-lane-fastapi-react`` run 2 the develop task's first pass edited the faulted
    join handler back to ``return run``, and the diagnostic's seam became unreachable by
    construction. Re-applying after each merge means every validation — the recorded one
    included — reads the tree the task will hand on. A re-application is logged in ``APPLIED``
    form, so the record's ``faults_applied`` counts the attempt the seam is read against.
    """
    holding = [
        (name, fault)
        for name in declared_faults(resolved_config)
        if (fault := FAULTS.get(name)) is not None
        and (fault.file_transform is not None or (task_id, name) in _HELD_CHANGES)
        and task_id.endswith(fault.task)
        and _applies(fault, task_id, inputs)
    ]
    if not holding:
        return artifacts  # the same list: a cycle that declares none is untouched
    held = [dict(a) for a in artifacts]
    for name, fault in holding:
        before = after = 0
        change = _HELD_CHANGES.get((task_id, name))
        for artifact in held:
            content, path = artifact.get("content"), str(artifact.get("name") or "")
            if not isinstance(content, str) or not path:
                continue
            if fault.file_transform is not None:
                faulted = fault.file_transform(path, content)
            elif change is not None:
                # #3208: the one line the emission's fault changed, and no other.
                faulted = _with_change(content, change)
            else:
                continue
            if faulted != content:
                before, after = before + len(content), after + len(faulted)
                artifact["content"] = faulted
        if before:
            logger.warning(
                "fault_injection: APPLIED %s to task=%s handler=%s chars %d -> %d scope=%s "
                "(held through self-evaluation pass %d, whose files carried it unfaulted, #1716; "
                "found_in=%s exercises=%s) — this cycle is a DIAGNOSTIC and must not be counted",
                name,
                task_id,
                handler_name,
                before,
                after,
                fault.scope.value,
                pass_index,
                fault.found_in,
                fault.exercises,
            )
    return held


def planted_rows(
    artifacts: Sequence[Mapping[str, Any]],
    *,
    handler_name: str,
    task_id: str,
    resolved_config: Mapping[str, Any] | None,
    inputs: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """The failing rows declared faults plant into this task's own evaluation (§4.1
    ``false-criterion``), on every evaluation of an attempt in scope — each pass is judged by the
    same rows. Logged in ``APPLIED`` form; a row with nothing to be about says it did not bite."""
    rows: list[dict[str, Any]] = []
    for name in declared_faults(resolved_config):
        fault = FAULTS.get(name)
        if fault is None or fault.plant_row is None or not task_id.endswith(fault.task):
            continue
        if not _applies(fault, task_id, inputs):
            continue
        row = fault.plant_row(artifacts)
        if row is None:
            logger.warning(
                "fault_injection: DID NOT BITE %s on task=%s handler=%s — no artifact carries "
                "the shape its row is about. THIS DIAGNOSTIC PROVES NOTHING about %s.",
                name,
                task_id,
                handler_name,
                fault.exercises,
            )
            continue
        logger.warning(
            "fault_injection: APPLIED %s to task=%s handler=%s rows 0 -> 1 scope=%s "
            "(found_in=%s exercises=%s) — a planted row; this cycle is a DIAGNOSTIC and must not "
            "be counted",
            name,
            task_id,
            handler_name,
            fault.scope.value,
            fault.found_in,
            fault.exercises,
        )
        rows.append(row)
    return rows


async def hold(
    content: object,
    *,
    handler_name: str,
    task_id: str,
    resolved_config: Mapping[str, Any] | None,
    inputs: Mapping[str, Any] | None = None,
) -> None:
    """Stop answering, if a declared hold applies to this attempt (1.8.2 item 15).

    Called at the emission seam right after ``inject``: the model has returned and the handler
    goes quiet, as it would behind a stuck call. The sleep is cooperative, so the agent's
    heartbeat keeps running; what ends it is the task's declared bound, on the agent's side
    and the orchestrator's. Logged in ``APPLIED`` form so a record's ``faults_applied`` reads it
    like any other fault.
    """
    for name in declared_faults(resolved_config):
        fault = FAULTS.get(name)
        if fault is None or not (fault.hold or fault.crash) or not task_id.endswith(fault.task):
            continue
        if not _applies(fault, task_id, inputs):
            logger.info(
                "fault_injection: %s declared for %s but this attempt is outside its scope "
                "(%s) — not applied (the recovery path is what the diagnostic observes)",
                name,
                task_id,
                fault.scope.value,
            )
            continue
        size = len(content) if isinstance(content, str) else 0
        if fault.crash:
            logger.warning(
                "fault_injection: APPLIED %s to task=%s handler=%s chars %d -> %d scope=%s "
                "(found_in=%s exercises=%s) — the process exits now, after the model returned; "
                "this cycle is a DIAGNOSTIC and must not be counted",
                name,
                task_id,
                handler_name,
                size,
                size,
                fault.scope.value,
                fault.found_in,
                fault.exercises,
            )
            for handler in logging.getLogger().handlers:
                handler.flush()
            _exit(CRASH_EXIT_CODE)
            return
        logger.warning(
            "fault_injection: APPLIED %s to task=%s handler=%s chars %d -> %d scope=%s "
            "(found_in=%s exercises=%s) — holding after the model returned until the declared "
            "task timeout ends it; this cycle is a DIAGNOSTIC and must not be counted",
            name,
            task_id,
            handler_name,
            size,
            size,
            fault.scope.value,
            fault.found_in,
            fault.exercises,
        )
        await asyncio.sleep(HANG_SECONDS)
