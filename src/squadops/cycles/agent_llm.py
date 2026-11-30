"""What an agent says of its own LLM port, in its heartbeat (#3261).

Kept apart from ``preflight`` so the runtime's health checker, which stores and reads the
report, imports only this.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class AgentLLMReport:
    """What an agent last said of its own LLM port, in its heartbeat (#3261).

    Each agent binds its LLM adapter itself when its process starts, from its own container's
    configuration. The runtime's port says nothing of it: an agent built or recreated with
    another endpoint, or left on an old one after an engine switch, would pass a check of the
    runtime's models and fail at its first generation (#3235 was this shape for remote
    execution)."""

    #: The provider the agent's port binds (``tensorfold``, ``ollama``); ``None`` when its
    #: heartbeat names no LLM: an agent built before agents reported it.
    provider: str | None
    #: Where that port sends its calls, without credentials.
    endpoint: str | None
    #: The models the agent's own port lists; ``None`` when it couldn't list them.
    models: tuple[str, ...] | None
    #: Why it couldn't, when ``models`` is ``None``.
    listing_error: str | None
    #: The commit the agent's image was built from (#1720).
    revision: str | None
    reported_at: datetime
    #: Whether that heartbeat is inside the runtime's own freshness window.
    fresh: bool


#: What a cycle's creation asks of each agent by its id: its last report, or ``None`` when it
#: has sent no heartbeat.
AgentLLMReader = Callable[[str], Awaitable["AgentLLMReport | None"]]
