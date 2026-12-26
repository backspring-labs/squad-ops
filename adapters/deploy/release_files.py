"""What a release's records file is scanned against, and where a clean one is kept (#3547)."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from adapters.deploy.environment import Environment
from adapters.deploy.revisions import Revisions
from squadops.deploy.models import Caller, ReleaseFile, Scanned, Secret
from squadops.ports.deploy import ReleaseFilesPort


class KeptReleaseFiles(ReleaseFilesPort):
    """Each file in the service's own directory, under its sha256, beside what it was scanned for."""

    def __init__(self, environment: Environment, revisions: Revisions, *, directory: Path) -> None:
        self._environment, self._revisions, self._directory = environment, revisions, directory

    def secrets(self) -> tuple[Secret, ...]:
        return self._environment.every_secret()

    def public(self, secrets: Sequence[Secret]) -> Mapping[str, str]:
        return {
            s.source: path
            for s in secrets
            if "\n" not in s.value and (path := self._revisions.published_in(s.value))
        }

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
