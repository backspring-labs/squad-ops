"""WorkflowTrackerPort — per-task workflow tracking abstraction.

Used by the dispatched flow executor and the cycle event bridges to record
flow runs, task runs, and their state transitions on an external workflow UI
(today: Prefect; tomorrow: anything else with a comparable concept).

Vendor-specific concerns (REST endpoints, auth, retry policy) live entirely
in adapters. Core composition roots receive a :class:`WorkflowTrackerPort`
through a factory and never import a concrete reporter by name.

Design follows the always-inject pattern used by SIP-0061
(``LLMObservabilityPort``) and SIP-0087 (``LogForwarderPort``): a NoOp
adapter is returned when no backend is configured, so callers never branch
on ``None``. Public methods MUST be best-effort — implementations swallow
transport errors and log warnings rather than raising.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any

from squadops.cycles.models import RunStatus


class WorkflowTrackerPort(ABC):
    """Records cycle execution structure (flow runs / task runs) on an external UI.

    All methods are async and best-effort. ``ensure_flow``, ``create_flow_run`` and
    ``create_task_run`` return ``None`` for what couldn't be created, and the caller goes on
    without it: what has no id has no states and no log lines of its own.
    """

    @abstractmethod
    async def ensure_flow(self, flow_name: str = "cycle-execution") -> str | None:
        """Get-or-create a flow by name. Returns ``flow_id``."""

    @abstractmethod
    async def create_flow_run(
        self,
        flow_id: str,
        run_name: str,
        parameters: dict[str, Any] | None = None,
        tags: Sequence[str] = (),
    ) -> str | None:
        """Create a flow run inside the given flow. Returns ``flow_run_id``. ``tags`` are the
        run's filterable view (``naming.flow_run_tags``, #1722); a tracker without tags ignores
        them."""

    @abstractmethod
    async def create_task_run(
        self,
        flow_run_id: str,
        task_key: str,
        task_name: str,
    ) -> str | None:
        """Create a task run inside the given flow run. Returns ``task_run_id``."""

    @abstractmethod
    async def find_active_flow_run_ids(self, run_names: list[str]) -> list[str]:
        """Return the ids of flow runs with the given exact names that are still
        in a non-terminal state (so they can be cancelled). Best-effort:
        returns ``[]`` on transport failure or when nothing matches (#77)."""

    @abstractmethod
    async def set_flow_run_state(self, flow_run_id: str, run_status: RunStatus) -> None:
        """Record the run's lifecycle status on its flow run.

        Takes the domain's ``RunStatus`` (#377): which tracker vocabulary that becomes —
        Prefect's ``State`` type and name, or nothing — is the adapter's translation, made
        at this boundary and nowhere inward. Before this the port took Prefect's
        ``state_type`` string and ``terminal_status`` carried it into domain objects,
        coinciding with ``RunStatus.value.upper()`` only for the terminal subset.
        """

    @abstractmethod
    async def set_task_run_state(
        self,
        task_run_id: str,
        state_type: str,
        state_name: str,
    ) -> None:
        """Update the task run's state (RUNNING, COMPLETED, FAILED, ...)."""

    @abstractmethod
    async def close(self) -> None:
        """Release any held transport resources. Idempotent."""
