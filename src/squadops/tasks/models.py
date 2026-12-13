"""Tasks domain models.

Frozen dataclasses for task envelope and result models.
Migrated from Pydantic BaseModel in SIP-0.8.8.

Part of SIP-0.8.7/0.8.8 Infrastructure Ports Migration.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


@dataclass(frozen=True)
class TaskIdentity:
    """Immutable identity subset of TaskEnvelope for internal use.

    This is the new domain model for task identification.
    """

    task_id: str
    task_type: str
    source_agent: str
    target_agent: str | None = None
    correlation_id: str | None = None
    causation_id: str | None = None
    trace_id: str | None = None


@dataclass(frozen=True)
class TaskEnvelope:
    """ACI Task Envelope - Contract between SquadOps runtime and agent container.

    All fields are always present (never omitted). Lineage fields may be placeholders
    when tracing is not enabled, but must be present.

    Identity and lineage fields (task_id, correlation_id, causation_id, trace_id, span_id)
    are immutable once created.

    Migrated from Pydantic BaseModel to frozen dataclass in SIP-0.8.8.
    """

    # Required identity fields
    task_id: str
    agent_id: str
    cycle_id: str
    pulse_id: str
    project_id: str
    task_type: str

    # Lineage fields (always present; may be placeholders)
    correlation_id: str
    causation_id: str
    trace_id: str
    span_id: str

    # Fields with defaults
    inputs: dict[str, Any] = field(default_factory=dict)
    priority: str | None = None
    timeout: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    task_name: str | None = None

    # SIP-0087: Prefect run IDs propagated from runtime-api → agent so the
    # agent's PrefectLogHandler can scope handler logs to the right Prefect
    # task pane. Empty string when Prefect is not configured.
    flow_run_id: str = ""
    task_run_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict for JSON transport."""
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TaskEnvelope:
        """Deserialize from dict.

        Unknown keys are dropped so an envelope produced by a newer publisher
        deserializes cleanly on an older consumer (rolling-deploy safety).
        """
        known = {f.name for f in dataclasses.fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


class TaskResultStatus(StrEnum):
    """``TaskResult.status`` vocabulary (ACI §7.2) — the A2A wire values.

    UPPERCASE, and deliberately distinct from the lowercase capability-layer
    ``TaskStatus`` enum; the two must never be compared across (#381). This is
    the dedicated-enum option from #381's proposal: a ``str`` subclass whose
    members compare equal to the existing wire literals, so producers and the
    11 comparison sites can migrate incrementally. Do not add new bare
    status literals — use these members.
    """

    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELED = "CANCELED"


#: The evidence key under which an agent's handler names the inputs it refused (``handler_executor``).
#: A refusal is deterministic: the same envelope is refused again, so no retry or repair can help.
INPUT_REFUSAL_EVIDENCE = "validation_errors"

#: The evidence key under which a task names the skill's stop its model answered with (SIP-0116
#: §17o; ``capabilities.skill_stops``): the skillset, the skill, the declared opening words and
#: the line. The model refused the task as its equipment told it to, so the run ends there: a
#: re-ask or a repair would ask it to do what its skill told it to refuse.
SKILL_STOP_EVIDENCE = "skill_stop"


@dataclass(frozen=True)
class TaskResult:
    """ACI Task Result - Terminal result from agent container execution.

    Matches ACI Section 7.2: task_id, status, outputs or error.
    Extended with execution_evidence for SIP-0.8.8 "No Silent Mocks".

    Migrated from Pydantic BaseModel to frozen dataclass in SIP-0.8.8.
    """

    task_id: str
    status: TaskResultStatus  # the A2A wire values SUCCEEDED/FAILED/CANCELED (#381)
    outputs: dict[str, Any] | None = None
    error: str | None = None
    execution_evidence: dict[str, Any] | None = None  # SIP-0.8.8
    outcome_class: str | None = None  # SIP-0079: TaskOutcome constant (optional, backward compat)
    #: SIP-0108 §4.1: the task's LLM usage as ``UsageTotals.to_dict()`` — every call
    #: ``_llm_call`` observed, succeeded or raised. ``None`` means none was reported (a reply
    #: timeout, an agent older than the field), which the run summary counts rather than
    #: reads as zero.
    llm_usage: dict[str, Any] | None = None
    #: SIP-0110 §0.11 (#2105): an authoring seam's replay envelope, captured at the task's first
    #: model call. ``None`` for every other task, and for a seam task that never called a model.
    authoring_envelope: dict[str, Any] | None = None

    @staticmethod
    def success_payload(task_type: str, result: object) -> dict[str, Any]:
        """A ``task.succeeded`` event's payload: the task's type, and the handler's run time
        (``duration_ms``, #950) where ``result``'s evidence names a number. A result without one
        is never counted as taking no time."""
        payload: dict[str, Any] = {"task_type": task_type}
        evidence = result.execution_evidence if isinstance(result, TaskResult) else None
        value = (evidence or {}).get("duration_ms")
        if isinstance(value, int | float) and not isinstance(value, bool):
            payload["duration_ms"] = float(value)
        return payload

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict for JSON transport."""
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TaskResult:
        """Deserialize from dict.

        Unknown keys are dropped (SIP-0094 D8) so a result produced by a newer
        agent deserializes cleanly on an older orchestrator — matching
        :meth:`TaskEnvelope.from_dict`. Without this, a forward-incompatible
        reply payload would raise inside the reply router's ``_handle_reply``.
        """
        known = {f.name for f in dataclasses.fields(cls)}
        fields = {k: v for k, v in data.items() if k in known}
        # #381: the wire carries the status as a string; it becomes the member here, at
        # the one boundary, and an unknown value is refused rather than carried — a status
        # nothing downstream compares equal to is a protocol violation, not a new state.
        if "status" in fields:
            try:
                fields["status"] = TaskResultStatus(fields["status"])
            except ValueError as exc:
                raise ValueError(
                    f"TaskResult.status {fields['status']!r} is not a wire value "
                    f"({', '.join(m.value for m in TaskResultStatus)})"
                ) from exc
        return cls(**fields)
