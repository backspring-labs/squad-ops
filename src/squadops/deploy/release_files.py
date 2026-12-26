"""A release's records file, scanned for the deploy's secrets where the secrets are (#3547;
SIP-0119 §6.5).

A release's records are published, so nothing in them may be a credential of the deploy. The values
to look for are on the deploy's box, and whoever prepares a release has no shell there. So the
file comes to the values: this service reads it in memory, answers each finding by file, line and
kind, and never gives a value.

**What is kept is what was scanned.** The file is taken apart into named texts, each is scanned, and
the kept file is written again from those same texts. A name in an archive's header, a comment or
bytes after its end reach nobody. Everything after the scan names the kept file's sha256.

**What can't be read as text is a finding,** since it can't be scanned.

**It is a defined scan, and says what it was.** It finds each credential of the deploy as it is, in a JSON
string and in an address, and five shapes that a key or a token has. A credential that somebody wrote
another way (in base64, or split over two lines) isn't found, and one shorter than
:data:`SHORTEST_SEARCHED` is named as not looked for. What the runtime's API writes holds none of those.

**Whoever submits can learn whether a text holds a credential,** so each submission is on a record of its
own, before the file is read, and there are few of them in an hour.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import re
import tarfile
import threading
import zlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from itertools import islice
from urllib.parse import quote, quote_plus

from squadops.bootstrap.setup.credential_inventory import SHORTEST_SEARCHED
from squadops.deploy.models import (
    Caller,
    Finding,
    NotScannable,
    ReleaseFile,
    ReleaseFileRefused,
    Scanned,
    Secret,
    Submission,
    SubmissionEvent,
    SubmissionPutOff,
)
from squadops.ports.deploy import ReleaseFilesPort

logger = logging.getLogger(__name__)

#: What a file may hold, unpacked. The records of a release whose Campaigns are public are far under
#: it: a Campaign's evidence package is a few MB.
LONGEST_FILE_BYTES = 64 * 1024 * 1024
#: The kept files. One more puts the oldest out: it can be scanned again, and is then the same file.
KEPT = 20
#: The files in one archive, and the findings in one answer. Either ends the work there.
MOST_FILES = 5_000
MOST_FINDINGS = 200
#: One caller's submissions in an hour. Preparing a release takes a few.
MOST_AN_HOUR = 12
_AN_HOUR = timedelta(hours=1)

#: A credential whatever its value: the shapes that a key or a token has.
SHAPES: Mapping[str, re.Pattern[str]] = {
    "a Langfuse key": re.compile(r"\b[ps]k-lf-[0-9A-Za-z-]{8,}"),
    "an API key (sk-)": re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}"),
    "a GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    # From its first dot. A search from its start goes over the same text again at every "eyJ".
    "a token (JWT)": re.compile(r"\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "a private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}

_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*(?:/[A-Za-z0-9_][A-Za-z0-9._-]*)*\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class _Bounded(io.RawIOBase):
    """What is unpacked, up to the bound: a small file can unpack to any size."""

    def __init__(self, unpacked: gzip.GzipFile, bound: int) -> None:
        self._from, self._left = unpacked, bound

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        got = self._from.read(self._left + 1 if size < 0 else min(size, self._left + 1))
        self._left -= len(got)
        if self._left < 0:
            raise ReleaseFileRefused(
                f"the file unpacks to more than {LONGEST_FILE_BYTES // 2**20} MB"
            )
        return got


def unpack(packed: bytes) -> dict[str, bytes]:
    """The archive's files by name. Refused when it isn't one, or holds anything but plain files
    with plain names, each once."""
    found: dict[str, bytes] = {}
    try:
        with (
            gzip.GzipFile(fileobj=io.BytesIO(packed)) as unpacked,
            tarfile.open(fileobj=_Bounded(unpacked, LONGEST_FILE_BYTES), mode="r|") as tar,
        ):
            for member in tar:
                if len(found) == MOST_FILES:
                    raise ReleaseFileRefused(f"the archive holds more than {MOST_FILES:,} files")
                if not member.isreg() or not _NAME.match(member.name) or member.name in found:
                    raise ReleaseFileRefused(
                        "the archive holds something other than plain files, each named once with "
                        "letters, digits, dots, dashes and slashes"
                    )
                held = tar.extractfile(member)
                found[member.name] = held.read() if held else b""
    except (OSError, EOFError, tarfile.TarError, zlib.error, ValueError, OverflowError) as e:
        raise ReleaseFileRefused(
            f"the file isn't a gzipped tar archive ({type(e).__name__})"
        ) from None
    if not found:
        raise ReleaseFileRefused("the archive holds no file")
    return found


def pack(files: Mapping[str, bytes]) -> bytes:
    """One archive for the same files, whoever packs them and whenever: names in order, and no
    time, owner or machine in it."""
    out = io.BytesIO()
    with (
        gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar,
    ):
        for name in sorted(files):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(files[name]), 0o644
            tar.addfile(info, io.BytesIO(files[name]))
    return out.getvalue()


def _forms(value: str) -> set[str]:
    """The value as text holds it: as it is, in a JSON string, and in an address."""
    return {value, json.dumps(value)[1:-1], quote(value, safe=""), quote_plus(value)}


def _lines(text: str, looked_for: re.Pattern[str]) -> Iterator[int]:
    """The number of each line that holds it, in one pass over the text."""
    line, counted, hit = 1, 0, looked_for.search(text)
    while hit:
        line, counted = line + text.count("\n", counted, hit.start()), hit.start()
        yield line
        end = text.find("\n", hit.start())
        hit = looked_for.search(text, end + 1) if end >= 0 else None


def scan(files: Mapping[str, bytes], secrets: Sequence[Secret]) -> list[Finding]:
    """Each finding, by file, line and kind, and no more than ``MOST_FINDINGS``. A name is scanned as
    line 0. A file whose name holds a finding is called by its place among the names, in order."""
    values = [(f"the value of {s.source}", sorted(_forms(s.value))) for s in secrets]
    patterns = [re.compile("|".join(map(re.escape, forms))) for _, forms in values]

    def look(text: str) -> list[tuple[int, str]]:
        # ``in`` first: it is far quicker than a pattern, and nearly every answer is no.
        there = [
            (kind, pattern)
            for (kind, forms), pattern in zip(values, patterns, strict=True)
            if any(form in text for form in forms)
        ]
        return sorted(
            (line, kind)
            for kind, pattern in (*there, *SHAPES.items())
            for line in islice(_lines(text, pattern), MOST_FINDINGS)
        )

    findings: list[Finding] = []
    for place, name in enumerate(sorted(files), start=1):
        in_its_name = look(name)
        called = f"file {place} of {len(files)}, by name" if in_its_name else name
        findings += [Finding(called, 0, kind) for _, kind in in_its_name]
        try:
            text = files[name].decode("utf-8")
        except UnicodeDecodeError:
            findings.append(Finding(called, 0, "not text, so it can't be scanned"))
        else:
            findings += [Finding(called, line, kind) for line, kind in look(text)]
        if len(findings) >= MOST_FINDINGS:
            break
    return findings[:MOST_FINDINGS]


class ReleaseFiles:
    def __init__(
        self, port: ReleaseFilesPort, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._port, self._now = port, now
        # One at a time, from its first byte: a file is held whole in memory, and more than once.
        self._one = threading.Lock()

    def _sent_this_hour(self, caller: Caller, now: datetime) -> list[datetime]:
        return [
            s.at
            for s in self._port.noted()
            if s.event is SubmissionEvent.SUBMITTED
            and s.by.subject == caller.subject
            and now - s.at < _AN_HOUR
        ]

    @contextmanager
    def turn(self, caller: Caller) -> Iterator[None]:
        """The right to send one file. Raises :class:`SubmissionPutOff` while another is being read or
        scanned, and when this caller has sent too many. It is on the record before the file is read."""
        if not self._one.acquire(blocking=False):
            raise SubmissionPutOff("another records file is being scanned", retry_after_s=30)
        try:
            now = self._now()
            sent = self._sent_this_hour(caller, now)
            if len(sent) >= MOST_AN_HOUR:
                logger.warning("%s sent %d records files in an hour", caller.name, len(sent))
                raise SubmissionPutOff(
                    f"{MOST_AN_HOUR} records files were sent in an hour, which is the most",
                    retry_after_s=int((sent[-MOST_AN_HOUR] + _AN_HOUR - now).total_seconds()) + 1,
                )
            self._port.note(Submission(SubmissionEvent.SUBMITTED, now, caller, len(sent) + 1))
            yield
        finally:
            self._one.release()

    def submit(self, caller: Caller, packed: bytes) -> tuple[ReleaseFile, bool]:
        """Scan the file and keep it, in the caller's :meth:`turn`. The second value says whether it was
        kept already. Raises :class:`ReleaseFileRefused` for a file with a finding, or one that can't be
        read, and :class:`NotScannable` when nobody can say what to look for."""

        def note(event: SubmissionEvent, *, findings: int = 0, sha256: str | None = None) -> None:
            now = self._now()
            sent = len(self._sent_this_hour(caller, now))
            self._port.note(Submission(event, now, caller, sent, len(packed), findings, sha256))

        try:
            kept, already = self._scanned_and_kept(caller, packed)
        except ReleaseFileRefused as refused:
            note(SubmissionEvent.REFUSED, findings=len(refused.findings))
            raise
        except NotScannable:
            note(SubmissionEvent.NOT_SCANNED)
            raise
        event = SubmissionEvent.KEPT_ALREADY if already else SubmissionEvent.KEPT
        note(event, sha256=kept.sha256)
        return kept, already

    def _scanned_and_kept(self, caller: Caller, packed: bytes) -> tuple[ReleaseFile, bool]:
        files = unpack(packed)
        looked_for, left_out = self._looked_for()
        if findings := scan(files, looked_for):
            many = "at least " if len(findings) == MOST_FINDINGS else ""
            raise ReleaseFileRefused(
                f"{many}{len(findings)} finding(s), so the file isn't kept", tuple(findings)
            )
        content = pack(files)
        digest = hashlib.sha256(content).hexdigest()
        if (already := self._port.kept(digest)) is not None:
            return already, True
        record = ReleaseFile(
            sha256=digest,
            bytes=len(content),
            files=tuple(sorted(files)),
            scanned=Scanned(len(looked_for), tuple(SHAPES), left_out),
            by=caller,
            at=self._now(),
        )
        self._port.keep(record, content, at_most=KEPT)
        return record, False

    def _looked_for(self) -> tuple[list[Secret], dict[str, str]]:
        """The credentials to look for, and each one that isn't, with why."""
        looked_for, left_out = [], {}
        for secret in self._port.secrets():
            if secret.known_default:
                left_out[secret.source] = "a default that the repository publishes, known as one"
            elif len(secret.value) < SHORTEST_SEARCHED:
                left_out[secret.source] = "too short to tell from text"
            else:
                looked_for.append(secret)
        if public := self._port.public(looked_for):
            for source, path in public.items():
                logger.error("main publishes the value of %s, in %s: rotate it", source, path)
            raise NotScannable(
                f"main publishes the value of {', '.join(public)}, which nobody has listed as a known "
                "default. Find out how it came there, and rotate it"
            )
        return looked_for, left_out

    def kept(self, sha256: str) -> ReleaseFile | None:
        return self._port.kept(sha256) if SHA256.match(sha256) else None

    def content(self, sha256: str) -> bytes | None:
        """The kept file, read again against its name."""
        if self.kept(sha256) is None:
            return None
        content = self._port.content(sha256)
        return content if hashlib.sha256(content).hexdigest() == sha256 else None
