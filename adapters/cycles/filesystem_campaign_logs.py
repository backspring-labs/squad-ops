"""The Campaign log archive, read from the directory the deploy mounts read-only (#3536).

Layout, as ``scripts/dev/campaign_log_archive.py`` writes it::

    <root>/<campaign_id>/<cycle_id>/manifest.json
    <root>/<campaign_id>/<cycle_id>/<service>.log

**Only what a manifest names is read, and only as it names it.** A caller's words reach a path only
when they are an id's own shape, or a name the manifest lists. A symbolic link is refused, since in
the container it could lead to a secret's file. A file whose sha256 isn't the manifest's is refused,
so nothing is served that the archive didn't write.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

from squadops.ports.cycles.campaign_logs import (
    ArchivedLog,
    CampaignLogPort,
    CampaignLogUnreadable,
    LogWindow,
)

#: The manifest's shape this reads: the archive's own ``FORMAT``. An older archive's files hold
#: whatever the containers wrote, so they are never served.
FORMAT = 3
_ID = re.compile(r"[A-Za-z0-9_]{1,64}")
_MANIFEST = "manifest.json"
#: The archive moves a window's files into place, and then its manifest. A reader between the two
#: finds a file its manifest doesn't record, and reads once more after this long.
_REPLACING_S = 0.5


class FilesystemCampaignLogs(CampaignLogPort):
    def __init__(self, root: Path) -> None:
        self._root = root

    async def window(self, campaign_id: str, cycle_id: str) -> LogWindow | None:
        return await asyncio.to_thread(self._window, campaign_id, cycle_id)

    async def read(self, campaign_id: str, cycle_id: str, service: str) -> str | None:
        try:
            return await asyncio.to_thread(self._read, campaign_id, cycle_id, service)
        except CampaignLogUnreadable:
            await asyncio.sleep(_REPLACING_S)
            return await asyncio.to_thread(self._read, campaign_id, cycle_id, service)

    def _window(self, campaign_id: str, cycle_id: str) -> LogWindow | None:
        if not (_ID.fullmatch(campaign_id) and _ID.fullmatch(cycle_id)):
            return None
        raw = self._bytes(campaign_id, cycle_id, _MANIFEST)
        if raw is None:
            return None
        named = f"{campaign_id}/{cycle_id}/{_MANIFEST}"
        try:
            manifest = json.loads(raw)
            if manifest["format"] != FORMAT:
                raise CampaignLogUnreadable(f"{named} is of another format")
            if (manifest["campaign_id"], manifest["cycle_id"]) != (campaign_id, cycle_id):
                raise CampaignLogUnreadable(f"{named} is another cycle's")
            until = manifest["until"]
            return LogWindow(
                cycle_id=cycle_id,
                since=datetime.fromisoformat(manifest["since"]),
                until=None if until is None else datetime.fromisoformat(until),
                ended=manifest["ended"],
                complete=manifest["complete"],
                archived_at=datetime.fromisoformat(manifest["archived_at"]),
                not_collected=tuple(manifest["not_collected"]),
                logs=tuple(
                    ArchivedLog(
                        service=service,
                        bytes=log["bytes"],
                        sha256=log["sha256"],
                        read_to=datetime.fromisoformat(log["read_to"]),
                        lost=log["lost"],
                        left_out=log["left_out"],
                        credentials_removed=log["credentials_removed"],
                    )
                    for service, log in manifest["files"].items()
                ),
            )
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise CampaignLogUnreadable(f"{named} doesn't read as a manifest") from e

    def _read(self, campaign_id: str, cycle_id: str, service: str) -> str | None:
        window = self._window(campaign_id, cycle_id)
        recorded = {log.service: log for log in window.logs}.get(service) if window else None
        if recorded is None:
            return None
        data = self._bytes(campaign_id, cycle_id, f"{service}.log")
        if data is None or hashlib.sha256(data).hexdigest() != recorded.sha256:
            named = f"{campaign_id}/{cycle_id}/{service}.log"
            raise CampaignLogUnreadable(f"{named} isn't the file its manifest records")
        return data.decode("utf-8", errors="replace")

    def _bytes(self, campaign_id: str, cycle_id: str, name: str) -> bytes | None:
        """The file's bytes, or None when there is none. No part of its path may be a link."""
        folder = self._root / campaign_id / cycle_id
        if folder.parent.is_symlink() or folder.is_symlink():
            raise CampaignLogUnreadable(f"{campaign_id}/{cycle_id} is a link")
        try:
            fd = os.open(folder / name, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise CampaignLogUnreadable(f"{campaign_id}/{cycle_id}/{name} can't be read") from e
        with os.fdopen(fd, "rb") as handle:
            return handle.read()
