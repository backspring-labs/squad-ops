"""Who the inference engine answers (SIP-0109 §24fv; #3541).

An engine that takes one key per client can be told to answer some of them and refuse the rest. The
runtime uses that to keep a counted Campaign's engine to the squad and the Campaign's supervisor.

**A client is named by its line, never by its label or its key,** wherever a reason or a record is
written: a Campaign's record is published, and a client's label can name somebody's private role.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Collection, Mapping
from dataclasses import dataclass


class EngineClientsError(Exception):
    """The engine or its list of clients couldn't be read or changed. Its text holds no key."""


@dataclass(frozen=True)
class EngineClient:
    """One client of the engine, as its list names it now."""

    #: Its place in the list, from 1: how a reason names it.
    line: int
    #: ``None`` for a key with no label, which the engine can't be told apart by.
    label: str | None
    #: The runtime's own key, which the squad calls with.
    own: bool
    #: Whether the engine is told to answer it.
    on: bool
    #: Whether the runtime can switch it off and on again.
    switchable: bool


@dataclass(frozen=True)
class EngineCounts:
    """What the engine has counted since it started. It counts every reply, its own model list and
    counters among them, not only the generations."""

    #: Replies by client label, refusals apart.
    replies: Mapping[str, int]
    #: Requests refused for their key.
    refused: int
    #: Tokens generated, for every client together: with the replies, how a restart is noticed.
    generated: int
    #: Requests being served or held now, every client's together. The engine doesn't tell whose.
    in_flight: int


class EngineClientsPort(ABC):
    """The engine's clients: read, switched, and counted."""

    @property
    @abstractmethod
    def unsupported(self) -> str | None:
        """Why this deploy's engine can't be kept to some of its clients, or ``None`` when it can.
        Nothing else here is called on an engine that can't."""

    @abstractmethod
    async def clients(self) -> tuple[EngineClient, ...]:
        """Every client the engine's list names, on or off. Raises ``EngineClientsError``."""

    @abstractmethod
    async def answer_only(self, labels: Collection[str] | None) -> tuple[int, ...]:
        """Switch off every switchable client whose label isn't in ``labels``, and on every one that
        is; ``None`` switches them all on. The runtime's own client is never switched off, and no
        client's request is refused while another's line changes. Returns the lines changed; raises
        ``EngineClientsError``."""

    @abstractmethod
    async def refused(self, line: int) -> bool:
        """Whether the engine refuses that client now, asked with the client's own key. The engine
        counts the question among its refusals. Raises ``EngineClientsError``."""

    @abstractmethod
    async def counts(self) -> EngineCounts:
        """What the engine has counted since it started. Raises ``EngineClientsError``."""
