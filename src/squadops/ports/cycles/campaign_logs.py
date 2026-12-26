"""What a Campaign's cycles wrote to their containers' logs, as the deploy's archive keeps it
(#3536; SIP-0109 §24fi).

The host writes the archive (``scripts/dev/campaign_log_archive.py``), with every other work's line
and every credential already taken out. The runtime only reads it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


class CampaignLogUnreadable(Exception):
    """An archived log can't be served as its manifest records it. Its message names the file and
    what is wrong, and never a line of it."""


@dataclass(frozen=True)
class ArchivedLog:
    """One container's log for one cycle's window."""

    service: str
    bytes: int
    sha256: str
    #: How far into the window it goes. The rest is read at a later pass.
    read_to: datetime
    #: The container was recreated after the window opened. Of the lines from before, it holds at
    #: most what a pass had read by then.
    lost: bool
    #: Entries left out: they name other work, or name nothing and another cycle ran just then.
    left_out: int
    credentials_removed: int


@dataclass(frozen=True)
class LogWindow:
    """A cycle's window: from its first run's start to its last run's end, with a margin."""

    cycle_id: str
    since: datetime
    until: datetime | None  # None while a run is going
    ended: bool
    #: Every container's log was read whole, to the window's end. Nothing in it changes any more.
    complete: bool
    archived_at: datetime
    #: The containers whose log the last pass couldn't read. One that is also in ``logs`` holds what
    #: an earlier pass had read.
    not_collected: tuple[str, ...]
    logs: tuple[ArchivedLog, ...]


class CampaignLogPort(ABC):
    @abstractmethod
    async def window(self, campaign_id: str, cycle_id: str) -> LogWindow | None:
        """The cycle's archived window, or None when the archive holds none.

        Raises:
            CampaignLogUnreadable: its manifest isn't one the archive writes.
        """

    @abstractmethod
    async def read(self, campaign_id: str, cycle_id: str, service: str) -> str | None:
        """One log's text, or None when the cycle's manifest doesn't name it.

        Raises:
            CampaignLogUnreadable: it isn't the file its manifest records.
        """
