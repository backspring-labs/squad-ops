"""Handler Executor implementing CapabilityExecutor interface.

Bridges capability handlers with the WorkloadRunner by implementing
the CapabilityExecutor port interface.

Part of SIP-0.8.8 Phase 6.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from squadops.capabilities.context_assembly import authoring_seam_of
from squadops.capabilities.disputed_checks import DISPUTED_CHECKS
from squadops.capabilities.handlers.context import ExecutionContext
from squadops.capabilities.skill_stops import SkillStop, describe_stop
from squadops.comms.task_delivery import dispatch_of
from squadops.cycles.llm_usage import UsageTotals
from squadops.cycles.task_outcome import TaskOutcome
from squadops.llm.script import LLMScriptError
from squadops.memory.authoring_envelope import json_safe
from squadops.orchestration.handler_registry import HandlerNotFoundError, HandlerRegistry
from squadops.ports.capabilities.executor import CapabilityExecutor
from squadops.tasks.models import (
    INPUT_REFUSAL_EVIDENCE,
    SKILL_STOP_EVIDENCE,
    TaskEnvelope,
    TaskResult,
    TaskResultStatus,
)
from squadops.telemetry.models import CorrelationContext

if TYPE_CHECKING:
    from squadops.agents.base import PortsBundle

logger = logging.getLogger(__name__)


def _with_disputes(outputs: dict[str, Any] | None, context: ExecutionContext | None):
    """``outputs`` carrying the checks the task's responses disputed (SIP-0096 §17a), on
    every result a handler reached — a refused check is disputed most often by a task that
    then failed. No dispute, no key: a response without the block disputes nothing."""
    if context is None or not context.disputed_checks:
        return outputs
    # Each dispute says which role made it: the row it contests is marked with it (change 2),
    # and a failed result's outputs need not carry the role anywhere else.
    disputes = [{**d, "by": context.role_id} for d in context.disputed_checks]
    return {**(outputs or {}), DISPUTED_CHECKS: disputes}


def _deterministic_if_scripted(outputs: dict[str, Any] | None, error: BaseException):
    """A failed task's ``outputs``, classed ``semantic_failure`` when the failure is a scripted
    answer the cycle's script doesn't hold (#3020; ``LLMScriptError`` and its subclasses only).

    The script holds what it holds, so a re-take of the task fails the same way: a correction
    round would refund it and re-take it unchanged. The class says a retry repeats it. The
    evidence keeps the error's own type and message beside it (``execution_evidence``).
    """
    if not isinstance(error, LLMScriptError):
        return outputs
    return {**(outputs or {}), "outcome_class": TaskOutcome.SEMANTIC_FAILURE}


def _held_if_blocked(outputs: dict[str, Any] | None, context: ExecutionContext | None):
    """A failed task's ``outputs``, held when a model call was refused by the infrastructure
    (SIP-0111 §5.2): ``TaskOutcome.BLOCKED`` and the refusal's evidence. The same prompt fails
    the same way, so a retry repeats it and a correction blames the work product for a deploy
    defect. Whatever outcome the handler named for its failure gives way to the hold. A model
    server that stayed away (#3799) is refused the same way, and the run it leaves ends on it."""
    if context is None or context.infrastructure_block is None:
        return outputs
    return {
        **(outputs or {}),
        "outcome_class": TaskOutcome.BLOCKED,
        "infrastructure_block": context.infrastructure_block,
    }


def _stopped_by_skill(
    task_id: str,
    context: ExecutionContext | None,
    outputs: dict[str, Any] | None,
    evidence: dict[str, Any],
) -> TaskResult | None:
    """The result of a task whose model answered with a stop one of its skills declares
    (SIP-0116 §17o), or ``None`` for a task with none.

    Whatever the handler returned or raised gives way to it. The model refused the task as its
    equipment told it to, so a handler's own reading of that answer (no emission, a refused
    proposal, an output built without the model) is not the task's result. The executor ends
    the run on ``SKILL_STOP_EVIDENCE``."""
    if context is None or not isinstance(context.skill_stop, SkillStop):
        return None
    stop = context.skill_stop.to_dict()
    logger.warning(
        "skill_stopped task_id=%s skill=%s/%s line=%s",
        task_id,
        stop["skillset"],
        stop["skill"],
        stop["line"],
    )
    return TaskResult(
        task_id=task_id,
        status=TaskResultStatus.FAILED,
        outputs=_with_disputes(outputs, context),
        error=describe_stop(stop),
        execution_evidence={**evidence, SKILL_STOP_EVIDENCE: stop},
        llm_usage=context.llm_usage.to_dict(),
        authoring_envelope=context.authoring_envelope,
    )


class HandlerExecutor(CapabilityExecutor):
    """CapabilityExecutor implementation using handlers.

    Executes capabilities by:
    1. Looking up the appropriate handler from registry
    2. Creating ExecutionContext with port access
    3. Invoking handler.handle() with task inputs
    4. Converting result to TaskResult
    """

    def __init__(
        self,
        executor_id: str,
        handler_registry: HandlerRegistry,
        ports: PortsBundle,
        *,
        role: str,
    ) -> None:
        """Initialize handler executor.

        Args:
            executor_id: Unique identifier for this executor
            handler_registry: Registry of capability handlers
            ports: PortsBundle for port access
            role: the role this process IS — what ``ExecutionContext.role_id`` carries and
                what the identity layer of every system prompt reads (SIP-0108 §10i). On a
                squad container it equals the role of every handler the process registers; on
                a generalist process it does not, which is the whole point of the field.
                Required: a defaulted role here briefed every container as the lead for as
                long as the default existed, and nothing noticed because no handler read it.
        """
        self._executor_id = executor_id
        self._handler_registry = handler_registry
        self._ports = ports
        self._role = role

    @property
    def executor_id(self) -> str:
        """Return executor identifier."""
        return self._executor_id

    async def execute(
        self,
        envelope: TaskEnvelope,
        timeout_seconds: int | None = None,
    ) -> TaskResult:
        """Execute a task using the appropriate handler.

        Args:
            envelope: Task envelope whose task_type names the contract
            timeout_seconds: Maximum execution time

        Returns:
            TaskResult with execution outcome

        Raises:
            TimeoutError: If execution exceeds timeout
        """
        task_type = envelope.task_type
        task_id = envelope.task_id
        # SIP-0108 §4.1: None until the context exists; once it does, its usage rides every
        # result this method returns — and the timeout it re-raises — so a task that failed,
        # raised or ran out of time still reports the calls it made.
        context: ExecutionContext | None = None

        logger.info(
            "executing_task",
            extra={
                "task_id": task_id,
                "task_type": task_type,
                "agent_id": envelope.agent_id,
            },
        )

        try:
            # Get handler
            try:
                handler = self._handler_registry.get(task_type)
            except HandlerNotFoundError:
                return TaskResult(
                    task_id=task_id,
                    status=TaskResultStatus.FAILED,
                    outputs=None,
                    error=f"No handler for task type: {task_type}",
                    execution_evidence={"error": "handler_not_found"},
                    # No handler ran, so no call was made: a known zero, not an unreported one.
                    llm_usage=UsageTotals().to_dict(),
                )

            # Create execution context with correlation for LangFuse tracing

            corr_ctx = CorrelationContext.from_envelope(
                envelope,
                agent_id=envelope.agent_id,
            )
            context = ExecutionContext.create(
                agent_id=envelope.agent_id,
                role_id=self._role,
                task_id=task_id,
                cycle_id=envelope.cycle_id,
                ports=self._ports,
                project_id=envelope.project_id,
                correlation_context=corr_ctx,
                dispatch_id=dispatch_of(envelope.metadata),
            )

            # SIP-0110 §0.11 (#2105): an authoring seam's inputs, taken as the handler is handed
            # them, before it can change them; ``_llm_call`` captures the envelope from them.
            if authoring_seam_of(task_type) is not None:
                safe, not_captured = json_safe(dict(envelope.inputs or {}))
                context.authoring_task_type = str(task_type)
                context.authoring_inputs = safe
                context.authoring_inputs_not_captured = tuple(not_captured)

            # Validate inputs
            errors = handler.validate_inputs(envelope.inputs or {})
            if errors:
                # #2553: the reply alone named this; a refusal is now in the agent's own log.
                logger.warning(
                    "inputs_refused task_id=%s task_type=%s errors=%s", task_id, task_type, errors
                )
                return TaskResult(
                    task_id=task_id,
                    status=TaskResultStatus.FAILED,
                    outputs=None,
                    error=f"Validation failed: {'; '.join(errors)}",
                    execution_evidence={INPUT_REFUSAL_EVIDENCE: errors},
                    llm_usage=context.llm_usage.to_dict(),
                    authoring_envelope=context.authoring_envelope,
                )

            # Execute with timeout
            timeout = timeout_seconds or envelope.timeout or 300

            try:
                result = await asyncio.wait_for(
                    handler.handle(context, envelope.inputs or {}),
                    timeout=timeout,
                )
            except TimeoutError as err:
                timed_out = TimeoutError(f"Execution timed out after {timeout}s")
                # The agent entrypoint builds this task's result from the exception.
                timed_out.llm_usage = context.llm_usage.to_dict()  # type: ignore[attr-defined]
                timed_out.authoring_envelope = context.authoring_envelope  # type: ignore[attr-defined]
                raise timed_out from err

            stopped = _stopped_by_skill(
                task_id, context, result.outputs, self._evidence_to_dict(result.evidence)
            )
            if stopped is not None:
                return stopped

            # Convert handler result to task result
            if result.success:
                logger.info(
                    "handler_succeeded",
                    extra={
                        "task_id": task_id,
                        "task_type": task_type,
                    },
                )
                return TaskResult(
                    task_id=task_id,
                    status=TaskResultStatus.SUCCEEDED,
                    outputs=_with_disputes(result.outputs, context),
                    error=None,
                    execution_evidence=self._evidence_to_dict(result.evidence),
                    llm_usage=context.llm_usage.to_dict(),
                    authoring_envelope=context.authoring_envelope,
                )
            else:
                logger.warning(
                    "handler_failed",
                    extra={
                        "task_id": task_id,
                        "task_type": task_type,
                        "error": result.error,
                    },
                )
                return TaskResult(
                    task_id=task_id,
                    status=TaskResultStatus.FAILED,
                    outputs=_held_if_blocked(_with_disputes(result.outputs, context), context),
                    error=result.error,
                    execution_evidence=self._evidence_to_dict(result.evidence),
                    llm_usage=context.llm_usage.to_dict(),
                    authoring_envelope=context.authoring_envelope,
                )

        except TimeoutError:
            raise

        except Exception as e:
            stopped = _stopped_by_skill(task_id, context, None, {"exception": type(e).__name__})
            if stopped is not None:
                return stopped
            logger.exception(
                "execution_failed",
                extra={"task_id": task_id, "error": str(e)},
            )
            return TaskResult(
                task_id=task_id,
                status=TaskResultStatus.FAILED,
                outputs=_held_if_blocked(
                    _deterministic_if_scripted(_with_disputes(None, context), e), context
                ),
                error=str(e),
                execution_evidence={"exception": type(e).__name__},
                llm_usage=context.llm_usage.to_dict() if context is not None else None,
                authoring_envelope=context.authoring_envelope if context is not None else None,
            )

    async def health(self) -> dict[str, Any]:
        """Check executor health.

        Returns:
            Health status dictionary
        """
        return {
            "status": "healthy",
            "executor_id": self._executor_id,
            "handlers_registered": len(self._handler_registry.list_task_types()),
        }

    def can_execute(self, task_type: str, agent_role: str) -> bool:
        """Check if this executor can handle a task type.

        Args:
            task_type: Task contract ID
            agent_role: Agent role

        Returns:
            True if executor can handle the task type
        """
        if not self._handler_registry.has(task_type):
            return False

        # Check if role has access
        available = self._handler_registry.list_by_role(agent_role)
        return task_type in available or not available  # Empty = all roles

    def _evidence_to_dict(self, evidence) -> dict[str, Any]:
        """Convert handler evidence to dictionary.

        Args:
            evidence: HandlerEvidence instance

        Returns:
            Dictionary for serialization
        """
        return {
            "handler_name": evidence.handler_name,
            "task_type": evidence.task_type,
            "executed_at": evidence.executed_at.isoformat(),
            "duration_ms": evidence.duration_ms,
            "inputs_hash": evidence.inputs_hash,
            "outputs_hash": evidence.outputs_hash,
        }
