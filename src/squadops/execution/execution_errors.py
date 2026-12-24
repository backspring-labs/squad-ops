"""Shared internal control-flow errors for the cycle flow executor and its collaborators.

Hoisted from ``dispatched_flow_executor.py`` and the in-process executor (SIP-0097 §6.5 slice 1),
which carried duplicate definitions; the in-process one was deleted in #1984. The executor's
extracted collaborators raise them too. These are adapter-internal control flow, not domain
errors; the leading underscore is deliberate.
"""

from __future__ import annotations

from squadops.cycles.failure_attribution import TerminalKind
from squadops.cycles.run_loop_summary import RunTerminalDecision
from squadops.llm.exceptions import MODEL_SERVER_AWAY
from squadops.tasks.models import TaskResult


class _ExecutionError(Exception):
    """Internal: task failure or gate rejection.

    ``terminal`` is the structured terminal decision the raise site declares (SIP-0108 §4.1). A
    raise that declares none ends the run as ``other``.
    """

    def __init__(self, message: str, *, terminal: RunTerminalDecision | None = None) -> None:
        super().__init__(message)
        self.terminal = terminal


def end_the_run_if_its_model_server_stayed_away(result: TaskResult, task_type: str) -> None:
    """#3799: a failed task whose model server stayed away for as long as a call waits for it ends
    the run ``infrastructure_failed``. A retry or a correction would ask the same absent server, and
    the correction would then blame the work. Its Campaign starts the cycle again, and a person
    resumes the run from its checkpoint. A pause would leave a Campaign waiting with nobody told."""
    block = (result.outputs or {}).get("infrastructure_block") or {}
    if block.get("reason") != MODEL_SERVER_AWAY:
        return
    raise _ExecutionError(
        f"Task {result.task_id} ({task_type}) had no model server: {block.get('message')}",
        terminal=RunTerminalDecision(
            kind=TerminalKind.INFRASTRUCTURE_FAILED,
            termination_reason=block.get("message"),
            failure_classification=MODEL_SERVER_AWAY,
            task_id=result.task_id,
        ),
    )


class _CancellationError(Exception):
    """Internal: run was cancelled."""


class _PausedError(Exception):
    """Internal: run paused due to BLOCKED outcome."""


class _RecruitmentRejectedError(Exception):
    """Internal: cycle recruitment deferred (SIP-0089 §2.5/§11.4).

    A participating agent is committed to — or about to start — a hard duty
    window, so the run is paused (a *deferral*, not a failure). Re-attempt via
    ``squadops runs resume`` once the window closes.
    """

    def __init__(self, agent_id: str | None, reason: str | None) -> None:
        super().__init__(f"recruitment rejected for agent {agent_id}: {reason}")
        self.agent_id = agent_id
        self.reason = reason
