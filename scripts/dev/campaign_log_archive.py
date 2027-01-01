#!/usr/bin/env python3
"""Archive a campaign's container logs per cycle, before a rebuild destroys them (#1710), as its
reviewer reads them (#3536).

The squad's logs hold what the readouts read: emission shapes, suite lines, typed checks, the
corrections' briefs and authorizations. ``docker logs`` keeps them only until the container is
recreated, and a framework fix between campaigns recreates every one.

For each cycle the campaign launched, every container's log window (the cycle's first run start
to its last run end, with a margin either side) is written to
``var/campaign_logs/<campaign>/<cycle>/``. A ``manifest.json`` beside the logs names each container's
file, and records its window, size and sha256. A cycle's window is read again on each pass, until its
runs have all ended, its last margin is over and every container's log was read whole. Then it is left
alone.

**A pass can be stopped at any point, and nothing that was published is lost.** A log's file is written
once and never changed: its name carries its digest (``<container>.<start of its sha256>.log``), so a
newer log is a new file. Replacing ``manifest.json`` publishes them all at once. The files it no longer
names are removed after that. A pass that is stopped before it leaves the last manifest, and each file
that one names, whole for the next pass and for a reader.

**A log that couldn't be read is never written as an empty one.** The manifest names its container
(``not_collected``), what an earlier pass read of it stays, and the next pass asks again. What was
read from a container that a rebuild has since replaced stays too, before the new one's lines.

**A pass reads up to one moment** (``seen_to``), chosen before it asks what else ran. An entry that
names nothing is kept only when the registry can already tell that nothing else ran beside it.

**The runtime API reads that directory, read-only, and serves it to the campaign's reviewer**
(SIP-0109 §24fi). It holds nothing but these files, and each is written ready to be served:

- **only the campaign's own lines.** A window is a span of time, so a container's log for it also
  holds whatever else was written then. An entry that names another campaign, cycle, run, play or
  Project is left out, and so is one about a held-out evaluation, whichever campaign it is of.
  Most of an agent's entries name nothing. One is kept only when no other cycle ran at that moment.
- **no credential.** Every value the deploy holds is replaced, and every string that has a
  credential's shape or stands beside its name. The deploy's list is the one a release's records
  are scanned with (``deploy_secrets.py``). When one container's can't be read, nothing is written,
  and a log is only read from a container whose credentials are on the list.

The manifest counts both, by file.

Reads only, but for that directory: Postgres through ``docker exec … psql`` (read-only queries)
and ``docker logs``.

Usage::

    python scripts/dev/campaign_log_archive.py <campaign_id>            # one pass
    python scripts/dev/campaign_log_archive.py <campaign_id> --follow   # until it closed and all is kept
    python scripts/dev/campaign_log_archive.py --open --follow          # every campaign, always
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checkouts import main_checkout  # noqa: E402
from deploy_secrets import (  # noqa: E402
    MIN_SECRET_LEN,
    Container,
    DeployUnreadable,
    Secret,
    deploy_containers,
    known_secrets,
    split_public,
    tracked_files_with,
)
from secret_patterns import PATTERNS  # noqa: E402

from adapters.telemetry.langfuse.redaction import StandardRedaction  # noqa: E402

#: The archive is written under the main checkout whichever checkout runs this, as the set
#: driver's records are (1.8.2 plan §3.2 item 8): a worktree's ``var/`` looks disposable.
REPO = main_checkout(Path(__file__).resolve().parents[2])
#: What the runtime API mounts, read-only. Nothing but this script writes in it.
ARCHIVE = Path("var") / "campaign_logs"
#: The manifest's shape. The runtime serves this one only, so a file written before the lines and
#: credentials were taken out is never served.
FORMAT = 4
CONTAINERS = (
    "squadops-runtime-api",
    "squadops-max",
    "squadops-neo",
    "squadops-nat",
    "squadops-bob",
    "squadops-eve",
    "squadops-data",
)
#: A log's file, as this script names it. No other name in a manifest is read, and no other file in the
#: folder is removed, but for what a stopped pass left half-written (``.part``).
_LOG_FILE = re.compile(rf"(?:{'|'.join(CONTAINERS)})\.[0-9a-f]{{16}}\.log")
MANIFEST = "manifest.json"
#: Before a cycle's first run and after its last: a dispatch logged a moment before the run's
#: start stamp, and a reply logged after its end, are the cycle's lines too.
MARGIN = timedelta(minutes=2)
#: A pass reads up to this long ago. What was stamped later may not be stored yet: a run's start in
#: the registry, a line in Docker's file.
SETTLED = timedelta(seconds=5)
#: ``--open`` also reads a campaign that closed this lately: its last cycle's end, and what ended
#: while this wasn't running. A cycle already archived is not read again.
CLOSED_LATELY = "1 day"
_TERMINAL_RUN = {"completed", "failed", "cancelled"}

#: The ids that say whose work a line is about, by their shapes. A task's id carries its run's cut
#: to eight digits (``task-run_0123abcd-002-…``), and so do a correction's and a repair's. ``run_``
#: alone also starts plain field names. A replay (``rpl_``) is no campaign's. An id may be part of
#: a longer name, a queue's for one, so an underscore on either side doesn't hide it.
_ID = re.compile(
    r"(?<![A-Za-z0-9])(?:cmp_[0-9a-f]{12,}|(?:cyc|run)_[0-9a-f]{8}(?:[0-9a-f]{4})?"
    r"|rop-[0-9a-f]{32}|rpl_[0-9a-f]{16})(?![A-Za-z0-9])"
)
#: The ids of a part of some work. The registry's list of a campaign's artifacts isn't whole, so
#: these decide only for an entry that holds none of the ids above.
_PART = re.compile(r"\b(?:art|prop)_[0-9a-f]{12}\b")
#: The Project an access line is about, in its path or its query. Never the ``project_id:`` of a
#: model's own words: one that misspells its Project would leave its campaign's entry out.
_PROJECT = re.compile(r"(?:/projects/|[?&]project_id=)([A-Za-z0-9_-]+)")
#: A held-out set, or a reviewer's evaluation with one (SIP-0113 §10ai, §10ak).
_HELD_OUT = re.compile(r"/scenario-(?:evaluations|play-sets)\b|held[-_ ]?out", re.I)
#: How an entry starts: uvicorn's level, which it pads to one width, or a logger's timestamp. Any
#: other line, a traceback's or a wrapped message's, belongs to the entry before it.
_ENTRY = re.compile(
    r"INFO:     |WARNING:  |ERROR:    |CRITICAL: |DEBUG:    |TRACE:    "
    r"|\d{4}-\d\d-\d\d[ T]\d\d:\d\d"
)
#: What ``docker logs --timestamps`` puts before a line, and again inside one longer than 16 KB.
_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{9}Z ")
REMOVED = "[credential removed]"
#: A private key, whole. ``PATTERNS`` knows it by its header, which is enough to refuse a file and
#: would leave the key itself in one. A key whose end isn't there goes up to the first character
#: that none has. Its line breaks may be written as escapes.
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"(?:.{0,9000}?-----END [A-Z ]*PRIVATE KEY-----|[A-Za-z0-9+/=\\\s]*)",
    re.S,
)
#: A password between quotes, in a JSON field or an argument, up to the quote that closes it. The
#: redaction below reads only an unquoted one. An empty one is no credential, nor is one that was
#: masked, or was taken out just above.
_PASSWORD = re.compile(
    r"""((?:password|passwd|pwd|passphrase)\\*["']?\s*[:=]\s*\\*["'])(?!(?:\**|\[[\w ]+\])\\*["'])"""
    r"""(?:.+?(?=\\*["']\s*(?:[,;&}\])]|$))|.+)""",
    re.I | re.M,
)
#: A credential of no known shape, known by the name beside it: in a header, a JSON field, a query
#: or a variable. The name is kept.
_NAMED = re.compile(
    r"""(authorization\\*["']?\s*[:=]\s*\\*["']?(?:basic|bearer|token)\s+"""
    r"""|(?:(?:api|access|secret|private|signing|encryption)[-_]?key|token|secret)"""
    r"""\\*["']?\s*[:=]\s*\\*["']?)[A-Za-z0-9+/_.~=-]{16,}""",
    re.I,
)
#: A URL's password that the logger had masked itself, or a password taken out just above. The
#: redaction below replaces it again, and it is no credential found.
_TAKEN_ALREADY = re.compile(
    r"""://[^:/@\s]*:\*+@|(?:password|passwd|pwd)\s*[=:]\s*["']?\[cred""", re.I
)


#: From when to when something ran; no end while it still does.
Span = tuple[datetime, datetime | None]


@dataclass(frozen=True)
class Own:
    """What a campaign's log lines may name: its own ids, and its Project."""

    campaign_id: str
    project_id: str
    ids: frozenset[str]

    @classmethod
    def of(cls, campaign_id: str, project_id: str, ids: Iterable[str]) -> Own:
        """With each cycle's and run's id also cut short, as a task's id carries it."""
        whole = {campaign_id, *ids}
        short = {i[:12] for i in whole if i.startswith(("cyc_", "run_"))}
        return cls(campaign_id, project_id, frozenset(whole | short))


def own_entries(text: str, own: Own, alone: Callable[[datetime | None], bool]) -> tuple[str, int]:
    """The campaign's entries of a ``docker logs --timestamps``, and how many were left out. Every
    stamp goes: one inside a long line could split a credential, and hide it."""
    entries: list[tuple[datetime | None, list[str]]] = []
    for line in io.StringIO(text, newline="\n"):
        stamp, said = _STAMP.match(line), _STAMP.sub("", line)
        if entries and not _ENTRY.match(said):
            entries[-1][1].append(said)
        else:
            at = datetime.fromisoformat(stamp[0].strip()) if stamp else None
            entries.append((at, [said]))
    whole = [(at, "".join(lines)) for at, lines in entries]
    kept = [entry for at, entry in whole if _is_own(entry, own, alone(at))]
    return "".join(kept), len(whole) - len(kept)


def _is_own(entry: str, own: Own, alone: bool) -> bool:
    """What it names decides, and for an entry that names nothing, whether anything else ran."""
    named = set(_ID.findall(entry))
    if _HELD_OUT.search(entry) or named - own.ids:
        return False
    if set(_PROJECT.findall(entry)) - {own.project_id}:
        return False
    parts = set(_PART.findall(entry))
    return bool(named) or (parts <= own.ids if parts else alone)


def alone_at(
    at: datetime | None, runs: Sequence[Span], others: Sequence[Span], seen_to: datetime
) -> bool:
    """Whether no other cycle ran at that moment, as far as ``others`` can tell: they are every
    other run that had started by ``seen_to``. A cycle's lines start a little before its run does
    and end a little after it (``MARGIN``): that holds for the others too, but while one of the
    campaign's own runs is going, a neighbour's margin takes nothing from it."""
    margin = timedelta(0) if at and _during(at, runs, timedelta(0)) else MARGIN
    return at is not None and at + margin <= seen_to and not _during(at, others, margin)


def _during(at: datetime, spans: Sequence[Span], margin: timedelta) -> bool:
    return any(s - margin <= at and (f is None or at <= f + margin) for s, f in spans)


def _written(value: str) -> tuple[str, str, str]:
    """A value as a log may hold it: as it is, in a URL, and in JSON."""
    return value, quote(value, safe=""), json.dumps(value)[1:-1]


def without_credentials(text: str, secrets: Sequence[Secret]) -> tuple[str, Counter[str]]:
    """``text`` with every credential replaced, and how often each was found, by where it came
    from. Longest first, so a value that holds another is replaced whole."""
    found: Counter[str] = Counter()
    forms = {form: s.source for s in secrets for form in _written(s.value)}
    for form in sorted((f for f in forms if len(f) >= MIN_SECRET_LEN), key=len, reverse=True):
        found[forms[form]] += text.count(form)
        text = text.replace(form, REMOVED)
    for kind, pattern in (PATTERNS | {"private key": _PRIVATE_KEY}).items():
        text, n = pattern.subn(REMOVED, text)
        found[kind] += n
    for pattern in (_PASSWORD, _NAMED):
        text, n = pattern.subn(rf"\1{REMOVED}", text)
        found["a credential's name"] += n
    redacted = StandardRedaction().redact(text)
    replaced = redacted.count("[REDACTED]") - text.count("[REDACTED]")
    found["a credential's shape"] += replaced - len(_TAKEN_ALREADY.findall(text))
    return redacted, +found


def deploy_credentials(main: Path, containers: Sequence[Container]) -> list[Secret]:
    """Every credential the deploy holds that this repository doesn't already publish. A value it
    does publish is a word a log may hold for another reason (``split_public``)."""
    known = known_secrets(main, containers, to_publish=False)
    secrets, _public = split_public(
        [s for s in known if len(s.value) >= MIN_SECRET_LEN],
        lambda value: tracked_files_with(main, value),
    )
    return secrets


@dataclass(frozen=True)
class CycleWindow:
    cycle_id: str
    since: datetime
    until: datetime | None  # None while a run is still going
    ended: bool
    runs: tuple[Span, ...]


def cycle_window(
    cycle_id: str, runs: Sequence[tuple[str, datetime | None, datetime | None]]
) -> CycleWindow | None:
    """The cycle's log window from its runs (status, started_at, finished_at), or None before any
    run has started. Ended only when every run has a terminal status and a finish time."""
    spans = tuple((s, f) for _st, s, f in runs if s is not None)
    if not spans:
        return None
    ended = all(st in _TERMINAL_RUN and f is not None for st, _s, f in runs)
    finished = [f for _st, _s, f in runs if f is not None]
    until = max(finished) + MARGIN if ended and finished else None
    return CycleWindow(cycle_id, min(s for s, _f in spans) - MARGIN, until, ended, spans)


def already_archived(manifest: dict | None, window: CycleWindow) -> bool:
    """A window is left alone once every container's log of it was read whole, to its end."""
    return bool(
        manifest
        and manifest["complete"]
        and window.until
        and manifest["since"] == window.since.isoformat()
        and manifest["until"] == window.until.isoformat()
    )


def _manifest(folder: Path) -> dict | None:
    """The manifest a pass left there, or None when there is none that this script would write now."""
    try:
        manifest = json.loads((folder / MANIFEST).read_text())
        return manifest if manifest["format"] == FORMAT else None
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None


def _psql(sql: str) -> list[list[str]]:
    out = subprocess.run(
        [
            "docker",
            "exec",
            "squadops-postgres",
            "psql",
            "-U",
            "squadops",
            "-d",
            "squadops",
            "-At",
            "-F",
            "\t",
            "-c",
            sql,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line.split("\t") for line in out.splitlines() if line]


def _ts(value: str) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


_CYCLES_OF = (
    "select cycle_id from campaign_launch_intents where campaign_id = '{}' and cycle_id is not null"
)


def _campaign(campaign_id: str) -> tuple[str, str, list[str]]:
    """The campaign's state, its Project and its launched cycles, oldest first."""
    if not campaign_id.replace("_", "").isalnum():
        raise SystemExit(f"not a campaign id: {campaign_id!r}")
    rows = _psql(f"select state, project_id from campaigns where campaign_id = '{campaign_id}'")
    if not rows:
        raise SystemExit(f"no campaign {campaign_id}")
    cycles = [r[0] for r in _psql(_CYCLES_OF.format(campaign_id) + " order by created_at")]
    return rows[0][0], rows[0][1], cycles


def _own(campaign_id: str, project_id: str) -> Own:
    """The ids the campaign's log lines may name, as Postgres holds them now."""
    of = _CYCLES_OF.format(campaign_id)
    ids = _psql(
        f"{of} union select run_id from cycle_runs where cycle_id in ({of}) union "
        f"select operation_id from remote_operations where origin->>'cycle_id' in ({of}) union "
        f"select unnest(artifact_refs) from cycle_runs where cycle_id in ({of}) union "
        "select (regexp_matches(cycle_request::text, 'prop_[0-9a-f]{12}', 'g'))[1] "
        f"from campaign_launch_intents where campaign_id = '{campaign_id}'"
    )
    return Own.of(campaign_id, project_id, (r[0] for r in ids))


def _other_runs(campaign_id: str, window: CycleWindow, seen_to: datetime) -> list[Span]:
    """When any other cycle ran near the window. A run with no end counts as running still."""
    until = (window.until or seen_to) + MARGIN
    rows = _psql(
        "select started_at::text, coalesce(finished_at::text, '') from cycle_runs "
        f"where cycle_id not in ({_CYCLES_OF.format(campaign_id)}) "
        f"and started_at < '{until.isoformat()}' and "
        f"coalesce(finished_at, 'infinity') > '{(window.since - MARGIN).isoformat()}'"
    )
    return [(datetime.fromisoformat(s), _ts(f)) for s, f in rows]


def _open_campaigns() -> list[str]:
    """Every campaign that hasn't closed, or closed within ``CLOSED_LATELY``, oldest first."""
    return [
        r[0]
        for r in _psql(
            "select campaign_id from campaigns where state <> 'completed' "
            f"or updated_at > now() - interval '{CLOSED_LATELY}' order by created_at"
        )
    ]


def _runs(cycle_id: str) -> list[tuple[str, datetime | None, datetime | None]]:
    return [
        (st, _ts(s), _ts(f))
        for st, s, f in _psql(
            "select status, coalesce(started_at::text, ''), coalesce(finished_at::text, '') "
            f"from cycle_runs where cycle_id = '{cycle_id}' order by run_number"
        )
    ]


@dataclass(frozen=True)
class Collected:
    """What Docker holds of a container's window. Nothing in it means that the container wrote
    nothing: a read that failed gives no ``Collected``."""

    #: What it wrote to its output and to its error output. Docker gives them one after the other,
    #: so a line that belongs to the entry before it finds that entry in its own stream only.
    streams: tuple[bytes, bytes]
    created: datetime


def _docker_logs(container: Container, since: datetime, until: datetime) -> Collected | None:
    """By the container's id, never its name: one made since then under that name may hold credentials
    that this pass hasn't read. Docker then finds no such container, and the next pass reads it."""
    asked = [t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ") for t in (since, until)]
    done = subprocess.run(
        ["docker", "logs", "--timestamps", "--since", asked[0], "--until", asked[1], container.id],
        capture_output=True,
    )
    if done.returncode != 0:
        return None
    return Collected((done.stdout, done.stderr), container.created)


def archive_cycle(
    root: Path,
    window: CycleWindow,
    own: Own,
    others: Sequence[Span],
    secrets: Sequence[Secret],
    seen_to: datetime,
    collect: Callable[[str, datetime, datetime], Collected | None],
) -> dict:
    """Write each container's window up to ``seen_to``, and the manifest; return the manifest.

    A log is ``final`` when every entry of its window could be decided, the last margin's too: a
    neighbour's run that starts just after the window takes entries from its end.

    A container recreated after the window opened (a rebuild) no longer holds its lines. The
    manifest says so (``lost``), so an empty file never reads as a quiet cycle, and what an earlier
    pass had read of the one before it is kept. That is read from the file the last manifest names, and
    only when it is still the one that was written. A changed one is no evidence: nothing of it is
    kept, and Docker is asked again for all it holds.

    The logs are written first, each to a file of its own, and are on the disk before the manifest that
    names them. What it doesn't name goes last. A reader that has read the manifest before this one can
    find its file gone, and reads the manifest again (``CampaignLogPort.read``)."""
    folder = root / window.cycle_id
    folder.mkdir(parents=True, exist_ok=True)
    before = _manifest(folder)
    held = before["files"] if before and before["since"] == window.since.isoformat() else {}
    read_to = min(window.until or seen_to, seen_to)
    final = window.until is not None and seen_to >= window.until + MARGIN
    files: dict[str, dict] = {}
    not_collected: list[str] = []
    removed: Counter[str] = Counter()
    for container in CONTAINERS:
        was = held.get(container)
        written = _as_written(folder, was) if was else None
        if was and written is None:
            print(
                f"{window.cycle_id}: {container}'s log isn't as it was written: none of it is kept"
            )
            was = None
        if was and was["final"] and was["read_to"] == read_to.isoformat():
            files[container] = was
            continue
        got = collect(container, window.since, read_to)
        if got is None:
            not_collected.append(container)
            files |= {container: was} if was else {}
            continue
        read = [
            own_entries(
                stream.decode("utf-8", errors="replace"),
                own,
                lambda at: alone_at(at, window.runs, others, seen_to),
            )
            for stream in got.streams
        ]
        text, found = without_credentials("".join(kept for kept, _out in read), secrets)
        removed += found
        earlier, counted = _earlier(was, written, got.created)
        data = earlier + text.encode()
        sha256 = hashlib.sha256(data).hexdigest()
        files[container] = {
            "file": f"{container}.{sha256[:16]}.log",
            "bytes": len(data),
            "sha256": sha256,
            "container_created": got.created.isoformat(),
            "read_to": read_to.isoformat(),
            "final": final,
            # Lost when the container is newer than the cycle's first run start: a container
            # recreated inside the margin, before anything ran, lost nothing.
            "lost": bool(earlier) or got.created > window.since + MARGIN,
            "left_out": counted["left_out"] + sum(out for _kept, out in read),
            "credentials_removed": counted["credentials_removed"] + found.total(),
            "earlier": counted,
        }
        if _as_written(folder, files[container]) is None:  # new, or changed since it was written
            _put(folder / files[container]["file"], data)
    manifest = {
        "format": FORMAT,
        "campaign_id": own.campaign_id,
        "cycle_id": window.cycle_id,
        "since": window.since.isoformat(),
        "until": window.until.isoformat() if window.until else None,
        "ended": window.ended,
        "complete": final and not not_collected,
        "archived_at": datetime.now(UTC).isoformat(),
        "lost": sorted(c for c, f in files.items() if f["lost"]),
        "not_collected": not_collected,
        "files": files,
    }
    _sync(folder)
    _put(folder / MANIFEST, (json.dumps(manifest, indent=2) + "\n").encode())
    _sync(folder)
    _remove_unnamed(folder, manifest)
    for source, n in sorted(removed.items()):
        print(f"{window.cycle_id}: a credential was in a log and was removed: {source} x{n}")
    return manifest


def _earlier(was: dict | None, data: bytes | None, created: datetime) -> tuple[bytes, dict]:
    """What the archive holds of containers that have since been replaced, which Docker has no more,
    and what was counted in it. It is the start of the last pass's file: all of it when the container
    was replaced since that pass, otherwise as much as that pass had found there."""
    if was is None or data is None:
        return b"", {"bytes": 0, "left_out": 0, "credentials_removed": 0}
    if was["container_created"] == created.isoformat():
        return data[: was["earlier"]["bytes"]], was["earlier"]
    return data, {k: was[k] for k in ("bytes", "left_out", "credentials_removed")}


def _as_written(folder: Path, log: dict) -> bytes | None:
    """The bytes of a log's file, or None when it isn't there as a manifest records it: gone, changed,
    a link, or a name that isn't this script's, which could lead out of the folder."""
    if not _LOG_FILE.fullmatch(log["file"]) or (folder / log["file"]).is_symlink():
        return None
    try:
        data = (folder / log["file"]).read_bytes()
    except FileNotFoundError:
        return None
    return data if hashlib.sha256(data).hexdigest() == log["sha256"] else None


def _put(target: Path, data: bytes) -> None:
    """A file that is there whole or not at all: on the disk before it has its name."""
    part = target.with_name(f"{target.name}.part")
    with part.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(part, target)


def _sync(folder: Path) -> None:
    """The folder's names, on the disk."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def published(folder: Path) -> list[Path]:
    """What the cycle's manifest publishes, for whoever carries the logs off the box: the manifest, and
    each log that is there as it records it. Nothing else in the folder is evidence: a log it doesn't
    name was replaced, or its pass was stopped before it published anything."""
    if folder.is_symlink() or (folder / MANIFEST).is_symlink():
        return []
    manifest = _manifest(folder)
    if manifest is None:
        return []
    logs = [log for log in manifest["files"].values() if _as_written(folder, log) is not None]
    return [folder / MANIFEST, *sorted(folder / log["file"] for log in logs)]


def _remove_unnamed(folder: Path, manifest: dict) -> None:
    """The logs the published manifest replaced, and what a stopped pass left."""
    named = {log["file"] for log in manifest["files"].values()}
    for path in sorted(folder.iterdir()):
        whole = path.name.removesuffix(".part")
        ours = _LOG_FILE.fullmatch(whole) or path.name == f"{MANIFEST}.part"
        if ours and path.name not in named:
            path.unlink()


def archive_root(main: Path) -> Path:
    """The served directory, readable by the deploy's own account alone. The runtime API reads it
    as root in its container, through a read-only mount."""
    root = main / ARCHIVE
    root.mkdir(parents=True, exist_ok=True)
    if not os.access(root, os.W_OK):
        raise SystemExit(
            f"{root} isn't writable: Docker made it, as root, when it started the runtime API "
            f"before a deploy had. Give it to this account: sudo chown $(id -un) {root}"
        )
    root.chmod(0o700)
    return root


@contextlib.contextmanager
def _alone(root: Path) -> Iterator[None]:
    """One archive writes at a time, the host unit's or one started by hand. Two would move each
    other's half-written files, and one would remove the logs that the other is about to name."""
    fd = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Passed:
    closed: bool  # the campaign is over
    complete: bool  # every cycle that ran is archived whole
    missed: bool  # a container's log couldn't be read


def one_pass(campaign_id: str) -> Passed:
    served = archive_root(REPO)
    with _alone(served):
        return _one_pass(campaign_id, served / campaign_id)


def _one_pass(campaign_id: str, root: Path) -> Passed:
    # Before anything is asked: a run that has started by then is in every answer below.
    seen_to = datetime.now(UTC) - SETTLED
    state, project_id, cycles = _campaign(campaign_id)
    windows = [w for c in cycles if (w := cycle_window(c, _runs(c))) is not None]
    waiting = []
    for window in windows:
        manifest = _manifest(root / window.cycle_id)
        if manifest and already_archived(manifest, window):
            # Its last pass may have been stopped between publishing it and this.
            _remove_unnamed(root / window.cycle_id, manifest)
        else:
            waiting.append(window)
    if not waiting:
        return Passed(state == "completed", complete=True, missed=False)
    containers = {c.name: c for c in deploy_containers()}
    secrets = deploy_credentials(REPO, list(containers.values()))
    own = _own(campaign_id, project_id)

    def collect(name: str, since: datetime, until: datetime) -> Collected | None:
        return _docker_logs(containers[name], since, until) if name in containers else None

    written = []
    for window in waiting:
        others = _other_runs(campaign_id, window, seen_to)
        written.append(archive_cycle(root, window, own, others, secrets, seen_to, collect))
        print(_said(written[-1]), flush=True)
    return Passed(
        state == "completed",
        complete=all(m["complete"] for m in written),
        missed=any(m["not_collected"] for m in written),
    )


def _said(manifest: dict) -> str:
    files = manifest["files"].values()
    lost, missed = ", ".join(manifest["lost"]), ", ".join(manifest["not_collected"])
    return (
        f"{manifest['cycle_id']}: {sum(f['bytes'] for f in files)} bytes over {len(files)} containers"
        f"{'' if manifest['ended'] else ' (running)'}; {sum(f['left_out'] for f in files)} entries "
        f"of other work left out{f'; LOST (recreated since): {lost}' if lost else ''}"
        f"{f'; NOT COLLECTED, asked again at the next pass: {missed}' if missed else ''}"
    )


def _follow(campaign_id: str) -> Passed | None:
    """A pass that couldn't be made says so and leaves the archive as it was. The next one tries."""
    try:
        return one_pass(campaign_id)
    except (DeployUnreadable, subprocess.CalledProcessError) as e:
        print(f"{campaign_id}: nothing was archived on this pass: {e}", flush=True)
        return None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("campaign_id", nargs="?")
    parser.add_argument("--open", action="store_true", help="every campaign that hasn't closed")
    parser.add_argument(
        "--follow",
        action="store_true",
        help="repeat until the campaign closed and its logs are whole; --open never ends",
    )
    parser.add_argument("--interval", type=int, default=300, help="seconds between passes")
    args = parser.parse_args(argv)
    if bool(args.campaign_id) == args.open:
        parser.error("name a campaign, or give --open")
    if not args.follow:
        done = [one_pass(c) for c in (_open_campaigns() if args.open else [args.campaign_id])]
        return int(any(p.missed for p in done))
    while args.open:
        for campaign_id in _open_campaigns():
            _follow(campaign_id)
        time.sleep(args.interval)
    while True:
        passed = _follow(args.campaign_id)
        if passed and passed.closed:
            if passed.complete:
                return 0
            if args.campaign_id not in _open_campaigns():
                print(f"{args.campaign_id}: closed over {CLOSED_LATELY} ago, and not all is kept")
                return 1
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
