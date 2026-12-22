#!/usr/bin/env python3
"""Archive a campaign's container logs per cycle, before a rebuild destroys them (#1710), as its
reviewer reads them (#3536).

The squad's logs hold what the readouts read: emission shapes, suite lines, typed checks, the
corrections' briefs and authorizations. ``docker logs`` keeps them only until the container is
recreated, and a framework fix between campaigns recreates every one.

For each cycle the campaign launched, every container's log window (the cycle's first run start
to its last run end, with a margin either side) is written to
``var/campaign_logs/<campaign>/<cycle>/<container>.log``. A ``manifest.json`` beside them records
each file's window, size and sha256. A cycle whose runs have all ended is archived once; one still
running is re-archived on each pass, so ``--follow`` keeps the latest window.

**The runtime API reads that directory, read-only, and serves it to the campaign's reviewer**
(SIP-0109 §24fg). It holds nothing but these files, and each is written ready to be served:

- **only the campaign's own lines.** A window is a span of time, so a container's log for it also
  holds whatever else was written then. An entry that names another campaign, cycle, run, play or
  Project is left out, and so is one about a held-out evaluation, whichever campaign it is of.
  Most of an agent's entries name nothing. One is kept only when no other cycle ran at that moment.
- **no credential.** Every value the deploy holds is replaced, and every string that has a
  credential's shape or stands beside its name. The deploy's list is the one a release's records
  are scanned with (``deploy_secrets.py``). When it can't be read, nothing is written.

The manifest counts both, by file.

Reads only, but for that directory: Postgres through ``docker exec … psql`` (read-only queries)
and ``docker logs``.

Usage::

    python scripts/dev/campaign_log_archive.py <campaign_id>            # one pass
    python scripts/dev/campaign_log_archive.py <campaign_id> --follow   # until the campaign closes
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
    PATTERNS,
    Secret,
    deploy_env_pairs,
    known_secrets,
    split_public,
    tracked_files_with,
)

from adapters.telemetry.langfuse.redaction import StandardRedaction  # noqa: E402

#: The archive is written under the main checkout whichever checkout runs this, as the set
#: driver's records are (1.8.2 plan §3.2 item 8): a worktree's ``var/`` looks disposable.
REPO = main_checkout(Path(__file__).resolve().parents[2])
#: What the runtime API mounts, read-only. Nothing but this script writes in it.
ARCHIVE = Path("var") / "campaign_logs"
#: The manifest's shape. The runtime serves this one only, so a file written before the lines and
#: credentials were taken out is never served.
FORMAT = 2
CONTAINERS = (
    "squadops-runtime-api",
    "squadops-max",
    "squadops-neo",
    "squadops-nat",
    "squadops-bob",
    "squadops-eve",
    "squadops-data",
)
#: Before a cycle's first run and after its last: a dispatch logged a moment before the run's
#: start stamp, and a reply logged after its end, are the cycle's lines too.
MARGIN = timedelta(minutes=2)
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


def alone_at(at: datetime | None, runs: Sequence[Span], others: Sequence[Span]) -> bool:
    """Whether no other cycle ran at that moment. A cycle's lines start a little before its run
    does and end a little after it (``MARGIN``): that holds for the others too, but while one of
    the campaign's own runs is going, a neighbour's margin takes nothing from it."""
    margin = timedelta(0) if at and _during(at, runs, timedelta(0)) else MARGIN
    return at is not None and not _during(at, others, margin)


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


def deploy_credentials(main: Path) -> list[Secret]:
    """Every credential the deploy holds that this repository doesn't already publish. A value it
    does publish is a word a log may hold for another reason (``split_public``)."""
    if not (main / ".env").is_file():
        raise SystemExit(f"no .env in {main}: the deploy's credentials can't be read")
    known = known_secrets(main, deploy_env_pairs())
    secrets, _public = split_public(
        [s for s in known if len(s.value) >= MIN_SECRET_LEN],
        lambda value: tracked_files_with(main, value),
    )
    return secrets


@dataclass(frozen=True)
class CycleWindow:
    cycle_id: str
    since: datetime
    until: datetime | None  # None while a run is still going: read to now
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
    """An ended cycle whose manifest records the same ended window is not archived again."""
    return bool(
        manifest
        and manifest.get("format") == FORMAT
        and manifest.get("ended")
        and window.ended
        and manifest.get("since") == window.since.isoformat()
        and manifest.get("until") == (window.until.isoformat() if window.until else None)
    )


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


def _other_runs(campaign_id: str, window: CycleWindow) -> list[Span]:
    """When any other cycle ran near the window. A run with no end counts as running still."""
    until = (window.until or datetime.now(UTC)) + MARGIN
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


def _docker_logs(container: str, since: datetime, until: datetime | None) -> bytes:
    cmd = ["docker", "logs", "--timestamps"]
    cmd += ["--since", since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")]
    if until is not None:
        cmd += ["--until", until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")]
    done = subprocess.run([*cmd, container], capture_output=True)
    return done.stdout + done.stderr


def _created(container: str) -> datetime | None:
    done = subprocess.run(
        ["docker", "inspect", "-f", "{{.Created}}", container], capture_output=True, text=True
    )
    value = done.stdout.strip()
    if done.returncode != 0 or not value:
        return None
    # Docker reports nanoseconds; datetime keeps microseconds.
    head, _, frac = value.rstrip("Z").partition(".")
    return datetime.fromisoformat(f"{head}.{frac[:6] or '0'}+00:00")


def archive_cycle(
    root: Path,
    window: CycleWindow,
    own: Own,
    others: Sequence[Span],
    secrets: Sequence[Secret],
    read_logs: Callable[[str, datetime, datetime | None], bytes],
    created: Callable[[str], datetime | None] = _created,
) -> dict:
    """Write each container's window and the manifest; return the manifest.

    A container recreated after the window opened (a rebuild) no longer holds its lines. Its
    file is still written, and the manifest says so (``lost``), so an empty file never reads as
    a quiet cycle.

    Every file is written whole beside its place and moved there, and the manifest last. A reader
    that meets the moment between the two finds a file whose sha256 isn't the manifest's, and asks
    again (``CampaignLogPort.read``)."""
    folder = root / window.cycle_id
    folder.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict] = {}
    ready: list[tuple[Path, Path]] = []
    removed: Counter[str] = Counter()
    for container in CONTAINERS:
        raw = read_logs(container, window.since, window.until).decode("utf-8", errors="replace")
        text, left_out = own_entries(raw, own, lambda at: alone_at(at, window.runs, others))
        text, found = without_credentials(text, secrets)
        removed += found
        data = text.encode()
        part = folder / f"{container}.log.part"
        part.write_bytes(data)
        ready.append((part, folder / f"{container}.log"))
        born = created(container)
        files[container] = {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "container_created": born.isoformat() if born else None,
            # Lost when the container is newer than the cycle's first run start: a container
            # recreated inside the margin, before anything ran, lost nothing.
            "lost": born is not None and born > window.since + MARGIN,
            "left_out": left_out,
            "credentials_removed": found.total(),
        }
    manifest = {
        "format": FORMAT,
        "campaign_id": own.campaign_id,
        "cycle_id": window.cycle_id,
        "since": window.since.isoformat(),
        "until": window.until.isoformat() if window.until else None,
        "ended": window.ended,
        "archived_at": datetime.now(UTC).isoformat(),
        "lost": sorted(c for c, f in files.items() if f["lost"]),
        "files": files,
    }
    part = folder / "manifest.json.part"
    part.write_text(json.dumps(manifest, indent=2) + "\n")
    for source, target in [*ready, (part, folder / "manifest.json")]:
        os.replace(source, target)
    for source, n in sorted(removed.items()):
        print(f"{window.cycle_id}: a credential was in a log and was removed: {source} x{n}")
    return manifest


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
    other's half-written files, and an ended cycle left with one's log and the other's manifest is
    never written again."""
    fd = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def one_pass(campaign_id: str) -> str:
    served = archive_root(REPO)
    with _alone(served):
        return _one_pass(campaign_id, served / campaign_id)


def _one_pass(campaign_id: str, root: Path) -> str:
    state, project_id, cycles = _campaign(campaign_id)
    waiting = []
    for cycle_id in cycles:
        window = cycle_window(cycle_id, _runs(cycle_id))
        if window is None:
            continue
        manifest_path = root / cycle_id / "manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
        if not already_archived(manifest, window):
            waiting.append(window)
    if not waiting:
        return state
    own, secrets = _own(campaign_id, project_id), deploy_credentials(REPO)
    for window in waiting:
        others = _other_runs(campaign_id, window)
        written = archive_cycle(root, window, own, others, secrets, _docker_logs)
        total = sum(f["bytes"] for f in written["files"].values())
        lost = f"; LOST (recreated since): {', '.join(written['lost'])}" if written["lost"] else ""
        left_out = sum(f["left_out"] for f in written["files"].values())
        print(
            f"{window.cycle_id}: {total} bytes over {len(written['files'])} containers"
            f"{'' if window.ended else ' (running)'}; {left_out} entries of other work left out"
            f"{lost}",
            flush=True,
        )
    return state


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("campaign_id", nargs="?")
    parser.add_argument("--open", action="store_true", help="every campaign that hasn't closed")
    parser.add_argument(
        "--follow", action="store_true", help="repeat until the campaign closes; --open never ends"
    )
    parser.add_argument("--interval", type=int, default=300, help="seconds between passes")
    args = parser.parse_args(argv)
    if bool(args.campaign_id) == args.open:
        parser.error("name a campaign, or give --open")
    while True:
        states = [one_pass(c) for c in (_open_campaigns() if args.open else [args.campaign_id])]
        if not args.follow:
            return 0
        if not args.open and states == ["completed"]:
            one_pass(args.campaign_id)  # the closing cycle's final window
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
