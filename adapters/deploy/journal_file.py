"""The deploy service's journal on disk (SIP-0119 §3.6)."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from pathlib import Path

from squadops.ports.deploy import DeployJournalPort

logger = logging.getLogger(__name__)


class FileJournal(DeployJournalPort):
    """One line of JSON per entry, appended and synced. ``append`` returns once the line is on disk."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def lines(self) -> list[dict]:
        """Every line. A last line that was cut off as it was written is set aside: it was never
        whole, so what it was about to announce never began."""
        if not self._path.exists():
            return []
        whole, _, cut = self._path.read_bytes().rpartition(b"\n")
        if cut:
            aside = self._path.with_suffix(".cut-off")
            with open(aside, "ab") as kept:
                kept.write(cut + b"\n")
            os.truncate(self._path, len(whole) + 1 if whole else 0)
            logger.warning("the journal's last line was cut off; it is kept in %s", aside)
        return [json.loads(line) for line in whole.splitlines()]

    def append(self, line: Mapping[str, object]) -> None:
        text = json.dumps(line, separators=(",", ":"), ensure_ascii=False) + "\n"
        made = not self._path.exists()
        fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        size = os.fstat(fd).st_size
        try:
            data = text.encode()
            if os.write(fd, data) != len(data):
                raise OSError("the journal's line wasn't written whole")
            os.fsync(fd)
        except OSError:
            # Half a line would hide every line after it.
            os.ftruncate(fd, size)
            raise
        finally:
            os.close(fd)
        if made:
            directory = os.open(self._path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
