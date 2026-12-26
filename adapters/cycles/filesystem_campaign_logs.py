"""The Campaign log archive, read from the directory the deploy mounts read-only (#3536).

Layout, as ``scripts/dev/campaign_log_archive.py`` writes it::

    <root>/<campaign_id>/<cycle_id>/manifest.json
    <root>/<campaign_id>/<cycle_id>/<service>.<start of its sha256>.log

A log's file never changes. A newer one is another file, and the manifest names the one to read.

**Only what a manifest names is read, and only as it names it.** A caller's words reach a path only
when they are an id's own shape. A file's name reaches one only when it is a log's own shape, so it
can't lead out of the cycle's folder. A symbolic link is refused, since in the container it could lead
to a secret's file. A file whose sha256 isn't the manifest's is refused, so nothing is served that the
archive didn't write.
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
FORMAT = 4
_ID = re.compile(r"[A-Za-z0-9_]{1,64}")
_LOG_FILE = re.compile(r"[A-Za-z0-9_-]{1,64}\.[0-9a-f]{16}\.log")
_MANIFEST = "manifest.json"


class FilesystemCampaignLogs(CampaignLogPort):
    def __init__(self, root: Path) -> None:
        self._root = root

    async def window(self, campaign_id: str, cycle_id: str) -> LogWindow | None:
        described = await asyncio.to_thread(self._described, campaign_id, cycle_id)
        return described[0] if described else None

    async def read(self, campaign_id: str, cycle_id: str, service: str) -> str | None:
        try:
            return await asyncio.to_thread(self._read, campaign_id, cycle_id, service)
        except CampaignLogUnreadable:
            # The archive removes a log's file once a newer manifest is there. A reader that had just
            # read the one before it finds the file gone, and the newer one names what to read.
            return await asyncio.to_thread(self._read, campaign_id, cycle_id, service)

    def _described(
        self, campaign_id: str, cycle_id: str
    ) -> tuple[LogWindow, dict[str, str]] | None:
        """The window as its manifest describes it, and the name of each service's file."""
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
            files = {service: log["file"] for service, log in manifest["files"].items()}
            if not all(_LOG_FILE.fullmatch(file) for file in files.values()):
                raise CampaignLogUnreadable(f"{named} names a file that is no log's")
            until = manifest["until"]
            window = LogWindow(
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
        return window, files

    def _read(self, campaign_id: str, cycle_id: str, service: str) -> str | None:
        described = self._described(campaign_id, cycle_id)
        if described is None:
            return None
        window, files = described
        recorded = {log.service: log for log in window.logs}.get(service)
        if recorded is None:
            return None
        data = self._bytes(campaign_id, cycle_id, files[service])
        if data is None or hashlib.sha256(data).hexdigest() != recorded.sha256:
            named = f"{campaign_id}/{cycle_id}/{files[service]}"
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
