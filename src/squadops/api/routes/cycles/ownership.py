"""The check that a cycle named in a path is the Project's (#3536)."""

from __future__ import annotations

from fastapi import Request

from squadops.api.runtime.deps import get_cycle_registry
from squadops.cycles.models import CycleNotFoundError


async def require_cycle(request: Request, project_id: str, cycle_id: str) -> None:
    """Refuse a cycle the runtime doesn't hold under this Project, as one that isn't found."""
    cycle = await get_cycle_registry(request).get_cycle(cycle_id)
    if cycle.project_id != project_id:
        raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
