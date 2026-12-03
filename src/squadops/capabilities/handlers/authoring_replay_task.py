"""The replay as a task an agent is sent (SIP-0110 §5av; #3205, the 2.10 plan's item 9).

The runtime dispatches one experiment, or one scheduled part of it, to the agent of the
envelopes' role. This handler runs it with the agent's own handlers, prompt assets and model
port, and answers with its records. It writes nowhere: a replayed task's context carries no
authoring capture, so no envelope is recorded, and the records travel only in the reply.
"""

from __future__ import annotations

import time
from typing import Any, Protocol

from squadops.capabilities.handlers.authoring_replay import replay
from squadops.capabilities.handlers.base import CapabilityHandler, HandlerEvidence, HandlerResult
from squadops.capabilities.handlers.context import ExecutionContext
from squadops.tasks.task_types import TaskType

#: The input a replay task carries: the experiment as ``replay`` reads it.
EXPERIMENT_INPUT = "experiment"
#: The output it answers with: one record per case's validity and per scheduled authoring.
RECORDS_OUTPUT = "records"


class _Handlers(Protocol):
    def get(self, task_type: str) -> CapabilityHandler: ...


class AuthoringReplayHandler(CapabilityHandler):
    """Runs a replay on the agent it is registered in. It needs that agent's other handlers,
    which no handler's context holds, so the registry binds itself here once it is built
    (``bind_handlers``)."""

    # Class-level, as the cycle handlers declare theirs: the registry's readers take a
    # handler's type from its class, without building one.
    _handler_name = "authoring_replay_handler"
    _task_type = TaskType.MEMORY_REPLAY_AUTHORING

    def __init__(self) -> None:
        self._handlers: _Handlers | None = None

    @property
    def name(self) -> str:
        return self._handler_name

    @property
    def task_type(self) -> str:
        return self._task_type

    def bind_handlers(self, handlers: _Handlers) -> None:
        self._handlers = handlers

    async def handle(self, context: ExecutionContext, inputs: dict[str, Any]) -> HandlerResult:
        started = time.perf_counter()

        def result(outputs: dict[str, Any], error: str | None = None) -> HandlerResult:
            return HandlerResult(
                success=error is None,
                outputs=outputs,
                error=error,
                _evidence=HandlerEvidence.create(
                    handler_name=self.name,
                    task_type=self.task_type,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    outputs_hash=self._hash_dict(outputs),
                ),
            )

        experiment = inputs.get(EXPERIMENT_INPUT)
        if not isinstance(experiment, dict) or not experiment.get("cases"):
            return result({}, "a replay task carries its experiment, with at least one case")
        if self._handlers is None:
            return result({}, "this agent's replay handler was never given its handlers")
        own = {case.get("task_type") for case in experiment["cases"] if isinstance(case, dict)}
        if self.task_type in own:
            return result({}, "a replay doesn't replay a replay")
        try:
            records = await replay(
                experiment,
                self._handlers,
                context.ports.prompt_service,
                context.ports.request_renderer,
                context.ports.llm,
            )
        except Exception as exc:  # noqa: BLE001 - answered as this task's failure, with its kind
            return result({}, f"the replay stopped: {type(exc).__name__}: {exc}")
        return result({RECORDS_OUTPUT: records})
