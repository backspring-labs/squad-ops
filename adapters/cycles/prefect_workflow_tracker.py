"""Prefect REST API reporter for cycle execution visibility.

Concrete :class:`WorkflowTrackerPort` implementation. Reports cycle execution
progress to Prefect 2.x server via REST API. Uses httpx.AsyncClient — no
``prefect`` SDK dependency.

Best-effort: no public method raises, and a run doesn't wait for a Prefect that is away.
- **A state that can't be sent is owed.** It is sent once Prefect answers, in the order it was
  written, so a run that ended while Prefect restarted doesn't read ``RUNNING`` there for good.
- **While Prefect is away, nothing waits for it.** The call that meets the absence waits one time
  limit at most. From then on a state is owed at once, and a task run isn't created.
- **A run's flow run is asked for a little longer** (``OPEN_WITHIN_SECONDS``), since a run without one
  has no view at all.
- **What couldn't be created has no id** (``None``). A made-up one was sent back to Prefect with every
  state and log line, and Prefect refuses the whole batch of lines that holds one.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx

from squadops.core.absence import Service, asked_through_an_absence
from squadops.cycles.models import RunStatus
from squadops.ports.cycles import WorkflowTrackerPort

logger = logging.getLogger(__name__)

#: How long a run's start waits for a Prefect that is away. A restart of its server takes about ten
#: seconds. An absence that has already lasted this long isn't waited for again.
OPEN_WITHIN_SECONDS = 30.0

#: What Prefect, or a proxy before it, answers when it can't serve the request now.
_NOT_NOW = frozenset({502, 503, 504})


class PrefectAway(Exception):
    """Prefect didn't answer: nothing listens, it went away with the request, its answer is late,
    or it says that it can't serve now. Every request made here is safe to make again."""


_PREFECT = Service(
    name="prefect",
    unreachable=PrefectAway,
    cut=PrefectAway,
    stayed_away=lambda said, _waited: PrefectAway(said),
)

#: ``RunStatus`` → Prefect ``State`` (type, name) — the one translation point (#377).
#: Total over ``RunStatus`` and held so by ``test_every_run_status_has_a_prefect_state``:
#: ``.upper()`` coincided for the terminal subset and would have sent Prefect an invalid
#: ``QUEUED`` the first time a non-terminal status reached it (Prefect says SCHEDULED).
_PREFECT_FLOW_STATE: dict[RunStatus, tuple[str, str]] = {
    RunStatus.QUEUED: ("SCHEDULED", "Scheduled"),
    RunStatus.RUNNING: ("RUNNING", "Running"),
    RunStatus.PAUSED: ("PAUSED", "Paused"),
    RunStatus.COMPLETED: ("COMPLETED", "Completed"),
    RunStatus.FAILED: ("FAILED", "Failed"),
    RunStatus.CANCELLED: ("CANCELLED", "Cancelled"),
}


def prefect_flow_state(run_status: RunStatus) -> tuple[str, str]:
    """Prefect's (state type, state name) for a run status; loud for one with no mapping."""
    try:
        return _PREFECT_FLOW_STATE[RunStatus(run_status)]
    except (KeyError, ValueError) as exc:
        raise ValueError(f"no Prefect flow state for run status {run_status!r}") from exc


class PrefectWorkflowTracker(WorkflowTrackerPort):
    """Prefect-backed :class:`WorkflowTrackerPort`. The module's docstring says what an absence of
    Prefect does to a run."""

    def __init__(self, api_url: str, *, headers: Mapping[str, str], timeout: float) -> None:
        """``headers`` go with every request: the key the deploy's server asks for (#3642,
        ``PrefectConfig.request_headers``). ``timeout`` is how long one answer is waited for
        (``PrefectConfig.timeout``). Both required, so a caller that has none says so."""
        self._api_url = api_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout, headers=headers)
        self._flow_id: str | None = None  # Cached after first ensure_flow()
        self._away_since: float | None = None
        #: The states that couldn't be sent, oldest first. Only what was created before the absence
        #: has states, and nothing is created in it, so this can't grow without end.
        self._owed: deque[tuple[str, dict[str, Any]]] = deque()
        self._catching_up: asyncio.Task[None] | None = None

    async def _ask(self, path: str, body: dict[str, Any]) -> Any:
        """Prefect's answer to one request. Raises :class:`PrefectAway` when there is none, and
        ``httpx.HTTPStatusError`` when Prefect refuses it."""
        try:
            resp = await self._client.post(f"{self._api_url}{path}", json=body)
        except httpx.TransportError as exc:
            raise PrefectAway(f"{type(exc).__name__}: {exc}") from exc
        if resp.status_code in _NOT_NOW:
            raise PrefectAway(f"HTTP {resp.status_code}")
        resp.raise_for_status()
        return resp.json()

    def _went_away(self) -> None:
        """Begin the absence, if it hasn't begun: from here nobody waits for Prefect but the task
        that asks for it and then sends what is owed."""
        if self._away_since is None:
            self._away_since = time.monotonic()
            self._catching_up = asyncio.create_task(self._catch_up(), name="prefect-catch-up")

    async def _catch_up(self) -> None:
        """Ask until Prefect answers, then send what is owed. A state written meanwhile is owed
        too, behind the others, so that an ending is never sent before its beginning."""
        await self._until_it_answers("/flows/filter", {"limit": 1})
        sent = 0
        while self._owed:
            path, body = self._owed[0]
            await self._until_it_answers(path, body)
            self._owed.popleft()
            sent += 1
        self._away_since = None
        logger.info("prefect_caught_up states=%d", sent)

    async def _until_it_answers(self, path: str, body: dict[str, Any]) -> None:
        try:
            await asked_through_an_absence(
                lambda: self._ask(path, body), _PREFECT, who=path, patience=math.inf
            )
        except Exception:
            logger.warning("Prefect refused %s", path, exc_info=True)

    async def _write(self, path: str, state_type: str, state_name: str) -> None:
        body = {
            "state": {
                "type": state_type,
                "name": state_name,
                "timestamp": datetime.now(UTC).isoformat(),
            },
            "force": True,
        }
        if self._away_since is None:
            try:
                await self._ask(path, body)
                return
            except PrefectAway:
                self._went_away()
            except Exception:
                logger.warning("Prefect refused %s (%s)", path, state_type, exc_info=True)
                return
        self._owed.append((path, body))

    async def _opened[T](self, what: str, ask: Callable[[], Awaitable[T]]) -> T | None:
        """What a run's start needs, asked for through the first seconds of an absence."""
        lasted = 0.0 if self._away_since is None else time.monotonic() - self._away_since
        if lasted >= OPEN_WITHIN_SECONDS:
            return None
        try:
            answer, _ms = await asked_through_an_absence(
                ask, _PREFECT, who=what, patience=OPEN_WITHIN_SECONDS - lasted
            )
        except PrefectAway:
            self._went_away()
            return None
        except Exception:
            logger.warning("Prefect %s failed", what, exc_info=True)
            return None
        if self._away_since is not None and self._catching_up is not None:
            # It is back, and the absence ends when the next question is asked and what is owed is
            # sent. Until then a task run isn't created, so the run's first task would have no line.
            await asyncio.wait({self._catching_up}, timeout=OPEN_WITHIN_SECONDS - lasted)
        return answer

    async def ensure_flow(self, flow_name: str = "cycle-execution") -> str | None:
        """Create or get the flow by name. Returns flow_id, or ``None`` when there is none."""

        async def ask() -> str:
            flows = await self._ask("/flows/filter", {"flows": {"name": {"any_": [flow_name]}}})
            if flows:
                return flows[0]["id"]
            return (await self._ask("/flows/", {"name": flow_name}))["id"]

        if self._flow_id is None:
            self._flow_id = await self._opened("ensure_flow", ask)
        return self._flow_id

    async def create_flow_run(
        self,
        flow_id: str,
        run_name: str,
        parameters: dict[str, Any] | None = None,
        tags: Sequence[str] = (),
    ) -> str | None:
        """Create a flow run. Returns flow_run_id, or ``None`` when it couldn't be created."""
        body = {
            "flow_id": flow_id,
            "name": run_name,
            "parameters": parameters or {},
            "tags": list(tags),
            "state": {
                "type": "SCHEDULED",
                "name": "Scheduled",
                "timestamp": datetime.now(UTC).isoformat(),
            },
            # One flow run, however often this is asked: Prefect answers a key it has seen with the
            # flow run it made then.
            "idempotency_key": uuid4().hex,
        }

        async def ask() -> str:
            return (await self._ask("/flow_runs/", body))["id"]

        return await self._opened("create_flow_run", ask)

    async def create_task_run(
        self,
        flow_run_id: str,
        task_key: str,
        task_name: str,
    ) -> str | None:
        """Create a task run within a flow run. Returns task_run_id, or ``None`` when it couldn't
        be created: the task doesn't wait for its line in the view."""
        if self._away_since is not None:
            return None
        body = {
            "flow_run_id": flow_run_id,
            "task_key": task_key,
            "name": task_name,
            "dynamic_key": uuid4().hex[:8],
        }
        try:
            return (await self._ask("/task_runs/", body))["id"]
        except PrefectAway:
            self._went_away()
        except Exception:
            logger.warning("Prefect create_task_run failed", exc_info=True)
        return None

    async def find_active_flow_run_ids(self, run_names: list[str]) -> list[str]:
        """Find non-terminal flow runs by exact name so they can be cancelled (#77).

        Best-effort: returns [] while Prefect is away or when nothing matches.
        """
        if not run_names or self._away_since is not None:
            return []
        open_states = ["SCHEDULED", "PENDING", "RUNNING", "PAUSED", "CANCELLING"]
        try:
            found = await self._ask(
                "/flow_runs/filter",
                {
                    "flow_runs": {
                        "name": {"any_": run_names},
                        "state": {"type": {"any_": open_states}},
                    }
                },
            )
            return [fr["id"] for fr in found]
        except PrefectAway:
            self._went_away()
        except Exception:
            logger.warning("Prefect find_active_flow_run_ids failed", exc_info=True)
        return []

    async def set_flow_run_state(self, flow_run_id: str, run_status: RunStatus) -> None:
        """Translate the run's ``RunStatus`` to Prefect's flow-run state and set it."""
        await self._write(f"/flow_runs/{flow_run_id}/set_state", *prefect_flow_state(run_status))

    async def set_task_run_state(self, task_run_id: str, state_type: str, state_name: str) -> None:
        """Update task run state."""
        await self._write(f"/task_runs/{task_run_id}/set_state", state_type, state_name)

    async def close(self) -> None:
        """Close the httpx client. What is still owed is lost, and the log says how much."""
        if self._catching_up is not None:
            self._catching_up.cancel()
        if self._owed:
            logger.warning("prefect_states_not_sent count=%d", len(self._owed))
        await self._client.aclose()
