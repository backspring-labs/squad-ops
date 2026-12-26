"""What a release's records file is scanned against, where a clean one is kept, and who sent which
(#3547)."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from adapters.deploy.containers import Containers
from adapters.deploy.revisions import Revisions
from squadops.bootstrap.setup.credential_inventory import (
    ENVIRONMENT,
    SECRETS,
    Credential,
    InventoryUnreadable,
    read_inventory,
)
from squadops.deploy.models import (
    Caller,
    NotScannable,
    ReleaseFile,
    Scanned,
    Secret,
    Submission,
    SubmissionEvent,
)
from squadops.ports.deploy import DeployHostError, ReleaseFilesPort


class KeptReleaseFiles(ReleaseFilesPort):
    """Each file in the service's own directory, under its sha256, beside what it was scanned for."""

    def __init__(
        self, containers: Containers, revisions: Revisions, *, deploy: Path, state: Path
    ) -> None:
        self._containers, self._revisions, self._deploy = containers, revisions, deploy
        self._directory = state / "release-files"
        self._submissions = state / "release-file-submissions.jsonl"

    def secrets(self) -> tuple[Secret, ...]:
        try:
            held = read_inventory(self._deploy, self._containers.environments())
        except (InventoryUnreadable, DeployHostError) as e:
            raise NotScannable(str(e)) from None
        if held.unset:
            raise NotScannable(f"{ENVIRONMENT} doesn't set {', '.join(held.unset)}")
        # The first place that holds a value names it: its home, before what is made from it.
        found: dict[str, Secret] = {}
        for each in held.credentials:
            found.setdefault(each.value, Secret(_source(each), each.value, each.default))
        return tuple(found.values())

    def public(self, secrets: Sequence[Secret]) -> Mapping[str, str]:
        try:
            return {
                s.source: path
                for s in secrets
                if "\n" not in s.value and (path := self._revisions.published_in(s.value))
            }
        except DeployHostError as e:
            raise NotScannable(f"what main publishes can't be read: {e}") from None

    def keep(self, file: ReleaseFile, content: bytes, *, at_most: int) -> None:
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._write(self._content(file.sha256), content)
        # The record last: a file with no record was never kept.
        record = json.dumps({**asdict(file), "at": file.at.isoformat()}).encode()
        self._write(self._record(file.sha256), record)
        kept = [self._read(path) for path in self._directory.glob("*.json")]
        for old in sorted(kept, key=lambda f: f.at, reverse=True)[at_most:]:
            self._record(old.sha256).unlink(missing_ok=True)
            self._content(old.sha256).unlink(missing_ok=True)

    def kept(self, sha256: str) -> ReleaseFile | None:
        path = self._record(sha256)
        return self._read(path) if path.is_file() else None

    def content(self, sha256: str) -> bytes:
        return self._content(sha256).read_bytes()

    def note(self, submission: Submission) -> None:
        line = json.dumps({**asdict(submission), "at": submission.at.isoformat()})
        fd = os.open(self._submissions, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "ab") as out:
            # A line that a power cut left short is ended first, so that it takes no other with it.
            size = os.fstat(fd).st_size
            whole = not size or os.pread(fd, 1, size - 1) == b"\n"
            out.write(f"{'' if whole else chr(10)}{line}\n".encode())
            out.flush()
            os.fsync(fd)

    def noted(self) -> list[Submission]:
        if not self._submissions.exists():
            return []
        found = []
        for line in self._submissions.read_text(errors="replace").splitlines():
            try:
                held = json.loads(line)
            except json.JSONDecodeError:
                continue  # the one a power cut left short
            held["event"] = SubmissionEvent(held["event"])
            held["at"], held["by"] = datetime.fromisoformat(held["at"]), Caller(**held["by"])
            found.append(Submission(**held))
        return found

    def _record(self, sha256: str) -> Path:
        return self._directory / f"{sha256}.json"

    def _content(self, sha256: str) -> Path:
        return self._directory / f"{sha256}.tar.gz"

    @staticmethod
    def _read(path: Path) -> ReleaseFile:
        held = json.loads(path.read_text())
        return ReleaseFile(
            sha256=held["sha256"],
            bytes=held["bytes"],
            files=tuple(held["files"]),
            scanned=Scanned(
                held["scanned"]["secret_values"],
                tuple(held["scanned"]["shapes"]),
                held["scanned"]["not_scanned"],
            ),
            by=Caller(**held["by"]),
            at=datetime.fromisoformat(held["at"]),
        )

    @staticmethod
    def _write(path: Path, content: bytes) -> None:
        whole = path.with_name(f"{path.name}.new")
        with os.fdopen(os.open(whole, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(whole, path)


def _source(held: Credential) -> str:
    if held.where == ENVIRONMENT:
        return held.what
    if held.where.startswith(f"{SECRETS}/"):
        return f"{held.where}, {held.what}" if held.what else held.where
    return f"{held.what} of {held.where}"
