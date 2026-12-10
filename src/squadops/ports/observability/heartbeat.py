"""
Heartbeat reporting port.

The health-check dashboard depends on agents periodically posting status updates.
This port allows the execution layer to emit those updates without importing
any legacy infrastructure.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any


class AgentHeartbeatReporter(ABC):
    """Port for reporting agent heartbeat/status updates."""

    @abstractmethod
    async def send_status(
        self,
        *,
        agent_id: str,
        lifecycle_state: str,
        current_task_id: str | None = None,
        version: str | None = None,
        revision: str | None = None,
        remote_execution: str | None = None,
        llm: Mapping[str, Any] | None = None,
        tps: float | None = None,
        memory_count: int | None = None,
    ) -> None:
        """
        Send an agent status update.

        Args:
            agent_id: Logical agent name/id — health-check stores lowercase.
            lifecycle_state: Canonical lifecycle state (STARTING/READY/WORKING/BLOCKED/CRASHED/STOPPING).
            current_task_id: Optional current task id.
            version: Optional agent/framework version string.
            revision: The commit the agent's image was built from, or None when the
                build did not record one (#1720) — never a guess.
            remote_execution: The remote-execution provider the agent's own port binds (#3235).
            llm: What the agent's own LLM port binds and lists (#3261): ``provider``,
                ``endpoint``, ``models`` (``None`` when it couldn't list them) and
                ``listing_error``. ``None`` before the agent's configuration is loaded.
            tps: Optional throughput estimate.
            memory_count: Optional memory count metric.
        """
        raise NotImplementedError
