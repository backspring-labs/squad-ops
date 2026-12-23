#!/usr/bin/env python3
"""The in-container entry point of a source-tree replay (``run_authoring_replay.py --source-tree``,
#3615): reads one arm's work on stdin and writes one JSON record per line on stdout, as each ends.

A source-tree replay asks whether a change to the code that builds a prompt (a fragment, a
profile's notes, a handler's framing) is no worse than the deploy's code on the same stored inputs.
Its two arms are two code copies, so the arm is whichever copy is first on this process's path: the
image's own, or a checkout the host laid beside it and named in ``PYTHONPATH``. **This file is the
host's copy in both arms.** It takes from the tree under test only what a cycle takes: the handler
registry, the prompt services, the model port and the handler's execution context. A skill reaches a
task as an input, so both arms are handed the captured one's text, unless the run asks for each
arm's own (``own_skills``, #3674): then a skill's changed text is under test too.

Per case it can do two things:
- **the first prompt, with no model call**: the handler runs on the envelope's inputs as handed,
  stopped at its first call, and the prompt's digest is recorded beside the capture's. A change
  that doesn't alter a case's digest is not under test on that case, whatever its diff says;
- **an authoring**: the same handler run through to its verdict on the deploy's own model, with
  every call seeded from the generation (``call_seed``), so both arms draw the same seeds.

**Isolation:** as in the replay, nothing here touches a store, and no envelope is captured.
"""

from __future__ import annotations

import asyncio
import copy
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

#: One generation's seeds are its own thousand, so a handler's re-asks draw distinct seeds and two
#: generations never share one.
SEEDS_PER_GENERATION = 1000


def call_seed(seed: int, generation: int, call_index: int) -> int:
    """The seed of a generation's ``call_index``-th model call: the same in every arm."""
    return seed + SEEDS_PER_GENERATION * generation + call_index


class _AtTheCall(BaseException):  # noqa: N818 - a stop signal, not an error
    """Raised at the first model call of a prompt-only run, with what would have been sent.

    A ``BaseException`` so a handler's ``except Exception`` can't take it for a failed call."""

    def __init__(self, messages: list[Any]) -> None:
        super().__init__("at the call")
        self.messages = messages


class StopAtTheCall:
    """A model port that answers nothing: the first call is where the run ends."""

    default_model = "prompt-only"

    async def chat_stream_with_usage(self, messages: list[Any], **_: Any) -> Any:
        raise _AtTheCall(list(messages))

    async def chat(self, messages: list[Any], **_: Any) -> Any:
        raise _AtTheCall(list(messages))


def _plain(messages: list[Any]) -> list[dict[str, str]]:
    return [{"role": m.role, "content": m.content} for m in messages]


class Seeded:
    """The deploy's model port with every call seeded from the generation, and recorded."""

    def __init__(
        self, llm: Any, seed: int, generation: int, digest: Callable[[list[dict]], str]
    ) -> None:
        self._llm = llm
        self._seed = seed
        self._generation = generation
        self._digest = digest
        self.default_model = getattr(llm, "default_model", None)
        self.calls: list[dict[str, Any]] = []

    async def chat_stream_with_usage(self, messages: list[Any], **kwargs: Any) -> Any:
        return await self._send(self._llm.chat_stream_with_usage, messages, kwargs)

    async def chat(self, messages: list[Any], **kwargs: Any) -> Any:
        return await self._send(self._llm.chat, messages, kwargs)

    async def _send(
        self, send: Callable[..., Awaitable[Any]], messages: list[Any], kwargs: dict[str, Any]
    ) -> Any:
        # The handler's own seed, where it sets one, would differ run to run: the arm's is used.
        seed = call_seed(self._seed, self._generation, len(self.calls))
        reply = await send(messages, **{**kwargs, "seed": seed})
        self.calls.append(
            {
                "seed": seed,
                "messages_sha256": self._digest(_plain(messages)),
                "reply": str(getattr(reply, "content", reply)),
                "termination": getattr(reply, "termination", None),
            }
        )
        return reply


def with_own_skills(inputs: dict, equipment: Callable[[str], list[dict]]) -> dict:
    """``inputs`` with each captured skillset's skills as this arm's code hands them, or as they were
    for a task that was handed none. ``equipment(skillset)`` is what a cycle would hand the task."""
    sets = dict.fromkeys(str(held["skillset"]) for held in inputs.get("skills") or ())
    if not sets:
        return inputs
    return {**inputs, "skills": [skill for name in sets for skill in equipment(name)]}


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


async def first_prompt(
    handler: Any, envelope: dict, inputs: dict, context: Any, digest: Callable[[list[dict]], str]
) -> dict[str, Any]:
    """The ``prompt`` record of one case: its first call's digest and size, and whether it is the
    capture's. A task that ends before any model call is recorded with what it said, never as an
    unchanged prompt."""
    record: dict[str, Any] = {"record": "prompt", "envelope_id": envelope["envelope_id"]}
    try:
        result = await handler.handle(context, copy.deepcopy(inputs))
    except _AtTheCall as stop:
        sent = _plain(stop.messages)
        sha = digest(sent)
        return {
            **record,
            "messages_sha256": sha,
            "chars": sum(len(str(m["content"])) for m in sent),
            "is_the_capture": sha == envelope.get("messages_sha256"),
        }
    except Exception as exc:  # the handler raised before its call: recorded, never a prompt
        return {**record, "ended_before_the_call": f"{type(exc).__name__}: {exc}"[:2000]}
    return {
        **record,
        "ended_before_the_call": str(getattr(result, "error", None) or "no model call")[:2000],
    }


async def authoring(
    handler: Any, envelope: dict, inputs: dict, generation: int, context: Any, port: Seeded
) -> dict[str, Any]:
    """The ``authoring`` record of one case and generation: the handler's own verdict, its calls
    and what it emitted. A handler that raises is recorded as that, never as a pass."""
    record: dict[str, Any] = {
        "record": "authoring",
        "envelope_id": envelope["envelope_id"],
        "generation": generation,
        "expected_artifacts": [str(e) for e in inputs.get("expected_artifacts") or ()],
    }
    try:
        result = await handler.handle(context, copy.deepcopy(inputs))
    except Exception as exc:
        return {
            **record,
            "success": False,
            "raised": f"{type(exc).__name__}: {exc}"[:4000],
            "calls": port.calls,
        }
    outputs = getattr(result, "outputs", {}) or {}
    return {
        **record,
        "success": bool(getattr(result, "success", False)),
        "error": getattr(result, "error", None),
        "calls": port.calls,
        "artifacts": [
            {"name": a.get("name"), "content": a.get("content")}
            for a in outputs.get("artifacts", [])
            if isinstance(a, dict)
        ],
        # Everything else the handler returned: its own test run and validation, where it has them.
        "outputs": _jsonable({k: v for k, v in outputs.items() if k != "artifacts"}),
    }


async def run(
    payload: dict,
    registry: Any,
    llm: Any,
    *,
    context_of: Callable[[dict, Any], Any],
    inputs_of: Callable[[dict], dict],
    digest: Callable[[list[dict]], str],
    package: str,
    emit: Callable[[dict], None],
) -> None:
    """One arm's records, emitted as each ends: the code this process loaded (``tree``), every
    case's first prompt, then each scheduled authoring. A ``prompts_only`` payload calls no model."""
    arm = payload["arm"]
    emit({"record": "tree", "arm": arm, "package": package})
    cases = {e["envelope_id"]: e for e in payload["cases"]}
    for envelope in cases.values():
        handler = registry.get(envelope["task_type"])
        context = context_of(envelope, StopAtTheCall())
        emit(
            {
                **(await first_prompt(handler, envelope, inputs_of(envelope), context, digest)),
                "arm": arm,
            }
        )
    if payload.get("prompts_only"):
        return
    for envelope_id, generation in payload.get("schedule") or []:
        envelope = cases[envelope_id]
        port = Seeded(llm, payload["seed"], generation, digest)
        made = await authoring(
            registry.get(envelope["task_type"]),
            envelope,
            inputs_of(envelope),
            generation,
            context_of(envelope, port),
            port,
        )
        emit({**made, "arm": arm})


async def _main() -> int:
    import squadops
    from adapters.llm.factory import create_llm_provider
    from adapters.prompts.factory import create_prompt_asset_source, create_prompt_repository
    from squadops.bootstrap.handlers import create_handler_registry
    from squadops.bootstrap.secrets import secret_provider_for
    from squadops.capabilities.handlers.authoring_replay import _context
    from squadops.capabilities.skillsets import load_skillsets
    from squadops.config import load_config
    from squadops.cycles.skillset_replay import task_equipment
    from squadops.memory.authoring_envelope import (
        AuthoringReplayEnvelope,
        inputs_as_handed,
        messages_digest,
    )
    from squadops.prompts.assembler import PromptAssembler
    from squadops.prompts.renderer import RequestTemplateRenderer

    payload = json.load(sys.stdin)
    llm = None
    if not payload.get("prompts_only"):
        # The agent's config resolves its secret:// references as the entrypoint does.
        config = load_config(secret_provider_factory=secret_provider_for)
        llm = create_llm_provider(
            provider=config.llm.provider,
            base_url=config.llm.url,
            default_model=config.llm.model,
            timeout_seconds=config.llm.timeout,
            api_key=config.llm.api_key,
        )
    prompt_service = PromptAssembler(create_prompt_repository("filesystem"))
    renderer = RequestTemplateRenderer(create_prompt_asset_source("filesystem"))
    catalog = load_skillsets() if payload.get("own_skills") else None

    def inputs_of(envelope: dict) -> dict:
        inputs = inputs_as_handed(AuthoringReplayEnvelope.from_dict(envelope))
        if catalog is None:
            return inputs
        task = {k: envelope[k] for k in ("role", "agent_id", "task_type")}
        return with_own_skills(
            inputs, lambda name: task_equipment(catalog, skillset=name, **task).skills
        )

    await run(
        payload,
        create_handler_registry(),
        llm,
        context_of=lambda envelope, port: _context(envelope, port, prompt_service, renderer),
        inputs_of=inputs_of,
        digest=messages_digest,
        package=str(Path(squadops.__file__).resolve().parent),
        emit=lambda record: print(json.dumps(record, default=str), flush=True),
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
