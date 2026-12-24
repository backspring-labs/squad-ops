#!/usr/bin/env python3
"""Attach a line's verification-set records to its GitHub Release, after a credential scan.

1.8.2 plan §3.2 item 16, decision 7 (ruled 2026-09-24). A line's records (every roll,
shakeout, diagnostic and window record under ``var/verification_sets/``) are write-once
evidence, and until now their only copy lived on one box. The 1.7.4 and 1.7.5 records survived
only because someone checked two worktrees before removing them.

    attach_release_records.py 1.8.1                  # build, scan, preview; nothing leaves
    attach_release_records.py 1.8.1 --upload --expect-sha256 <the preview's>
                                                     # rebuild; upload only the approved bytes

It does three things:

1. **Tar the line's records.** Every entry in the main checkout's ``var/verification_sets/``
   named for the line (``1-8-1`` or ``1-8-1-*``, never ``1-8-10``). With ``--archive-root``, it
   also takes the line's records preserved there by the worktree sweep (cut step 8).

   **And its campaigns' outputs** (#1941 item 6): ``var/campaigns/<campaign>/`` (the log
   windows, the recovery diagnostics' records, the live-lease proofs) and the campaign's
   ``<campaign>.archive.log``. A campaign's id names no line, so the line's campaigns are the
   ones a tracked ``examples/*/campaigns/provenance.yaml`` names (the campaigns SquadOps runs to
   verify itself) created after the previous tag and up to this one. A campaign directory that
   no provenance names is an operator's, or provenance is stale: it is named, never carried.

   **And its engine records** (SIP-0111, #2199): the replay harness's runs under
   ``var/engine_replay/`` (each arm's every request and stream event, the scores and the gates'
   reading) and every engine switch under ``var/engine_switch/``. They are named for the day
   they began, not for a line, so the line's are those whose day falls in its window.
2. **Scan every line of every file** before anything leaves the box, for:
   - the values of the deploy's secrets: ``secrets/*``, which is what ``secret://`` expands to
   - TensorFold's API key as the server reads it: its key file holds ``label: key``, so the bare
     value is searched for as well as the file's whole line
   - secret-named values in the repo's ``.env``
   - secret-named ``SQUADOPS__*`` values in the running containers' environment
   - Langfuse and API key prefixes (``pk-lf-``, ``sk-lf-``, ``sk-``), JWTs, and private keys

   A hit refuses the upload and names the file, the line and the kind of secret, never the
   value. A secret too short to search for without false hits is named as unscanned.

   **And for held-out content** (#2830): every step value and every goal of each suite
   ``SQUADOPS_HELDOUT_SUITES`` names (colon-separated, as the pre-push hook reads it), in each
   form ``heldout_sweep.forms`` stores one. A hit refuses the upload by file, naming the marker's
   keyed id, scenario and step, never the value. The variable unset refuses the run: a held-out
   suite is only held out while its values stay unpublished (SIP-0113), and the 2.4.0 and 2.5.0
   cuts each found such files by hand.

   **A file is left out only through a withhold list** (``--withhold <yaml>``): entries of
   ``member`` (a glob over the names in the tarball) and ``reason``. The preview prints each
   member withheld and why, and the upload records them in the package.

   **Except a private product's structure, left out by type** (#3348, #3333): a file holding a
   place map, a place's declared states, a state read's packed evidence (SIP-0117 R5.39) or a
   play's screenshots (the 2.10 plan's item 4) lists a product's whole structure or shows its
   content, which neither scan can recognise. It is left out whatever the
   withhold list says, and named with its reason as a withheld file is.
3. **Upload** (``--upload`` only) with ``gh release upload``, then write the asset's name,
   sha256, file count and size into the release package, so the page names what the Release
   carries. The upload requires ``--expect-sha256``, the checksum the preview printed and the
   owner approved, and refuses a rebuild that differs: the tarball is byte-stable (#1732), so
   a difference means the records changed since the preview.

The repository is public, so the Release is too. The package pages already publish each
cycle's id, verdict and checks; the tarball adds the log-derived texture and the deploy
identities, and must never add a secret.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from fnmatch import fnmatch
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "dev"))
import heldout_text_scan  # noqa: E402
from checkouts import main_checkout  # noqa: E402

sys.path.insert(0, str(REPO_ROOT / "scripts" / "dev" / "ops"))
from engine_switch import KEY_FILE as TENSORFOLD_KEY  # noqa: E402
from engine_switch import api_key as tensorfold_api_key  # noqa: E402

RECORDS = Path("var") / "verification_sets"
CAMPAIGNS = Path("var") / "campaigns"
PROVENANCE = "examples/*/campaigns/provenance.yaml"
#: SIP-0111's engine records: the replay harness's runs and the engine switches (#2199).
ENGINE_RECORDS = (Path("var") / "engine_replay", Path("var") / "engine_switch")
#: An engine record's name begins with the day it began: ``2026-10-12-held-out``, or a switch's
#: UTC stamp, ``20261012T040023Z-to-ollama.jsonl``.
_DAY = re.compile(r"(\d{4})-?(\d{2})-?(\d{2})")
RELEASES = Path("site") / "content" / "releases"
#: The held-out suites the records are scanned against, as the pre-push hook names them (#2830).
HELDOUT_SUITES_ENV = "SQUADOPS_HELDOUT_SUITES"
#: A variable whose NAME says it holds a secret. The value of anything else (a model name, a
#: URL) appears in records legitimately and would bury a real hit.
SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE|CREDENTIAL|DSN|SALT|_KEY$", re.I)
#: Shorter literals are named as unscanned rather than searched for: "admin" or a 4-digit pin
#: would match every record and hide the real finding.
MIN_SECRET_LEN = 6
PATTERNS: dict[str, re.Pattern[str]] = {
    "langfuse key": re.compile(r"\b[ps]k-lf-[0-9A-Za-z-]{8,}"),
    "api key (sk-)": re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


@dataclass(frozen=True)
class Secret:
    source: str  # where it came from, e.g. "secrets/db_password.txt" or ".env DB_PASSWORD"
    value: str


@dataclass(frozen=True)
class Hit:
    member: str
    line: int
    kind: str


def line_of(version: str) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"{version!r} is not MAJOR.MINOR.PATCH")
    return version.replace(".", "-")


def _named_for(name: str, line: str) -> bool:
    return name == line or name.startswith(f"{line}-")


def collect_records(main: Path, line: str, archive_root: Path | None) -> list[tuple[str, Path]]:
    """``(name in the tarball, source file)`` for every record of the line, sorted."""
    out: list[tuple[str, Path]] = []
    records = main / RECORDS
    roots = [(RECORDS, records)] if records.is_dir() else []
    if archive_root is not None:
        for kept in sorted(p for p in archive_root.expanduser().iterdir() if p.is_dir()):
            roots.append(
                (Path("archive") / kept.name / "verification_sets", kept / "verification_sets")
            )
    for prefix, root in roots:
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if not _named_for(entry.name, line):
                continue
            files = (
                [entry] if entry.is_file() else sorted(p for p in entry.rglob("*") if p.is_file())
            )
            out += [((prefix / f.relative_to(root)).as_posix(), f) for f in files]
    return out


@dataclass(frozen=True)
class CampaignRecords:
    members: list[tuple[str, Path]]
    carried: list[str]  # the line's campaigns whose outputs the tarball carries, by id
    no_outputs: list[str]  # named by provenance for the line, with nothing on this box
    unnamed: list[str]  # outputs on this box that no provenance names: never carried


def tag_window(main: Path, tag: str) -> tuple[datetime | None, datetime]:
    """The line's window: after the previous tag's commit, up to and including this tag's. A
    campaign belongs to the line whose window holds its creation, as a verification set belongs
    to the line it is named for. The records attach after the tag (cut step 6), so a missing
    tag is refused."""

    def git(*args: str) -> str:
        done = subprocess.run(["git", "-C", str(main), *args], capture_output=True, text=True)
        if done.returncode != 0:
            raise SystemExit(f"git {' '.join(args)} failed: {done.stderr.strip()}")
        return done.stdout.strip()

    tags = git("tag", "--sort=-v:refname").split()
    if tag not in tags:
        raise SystemExit(f"tag {tag} not found: the records attach after the tag (cut step 6)")
    index = tags.index(tag)
    previous = tags[index + 1] if index + 1 < len(tags) else None

    def date(t: str) -> datetime:
        return datetime.fromisoformat(git("log", "-1", "--format=%cI", t))

    return (date(previous) if previous else None), date(tag)


def collect_campaigns(main: Path, tag: str) -> CampaignRecords:
    """The line's campaigns' outputs, ``(name in the tarball, source file)``, sorted."""
    named: dict[str, datetime] = {}
    for prov in sorted(main.glob(PROVENANCE)):
        for c in (yaml.safe_load(prov.read_text(encoding="utf-8")) or {}).get("campaigns") or []:
            named[str(c["campaign_id"])] = datetime.fromisoformat(str(c["created"]))
    root = main / CAMPAIGNS
    on_box = sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    unnamed = [cid for cid in on_box if cid not in named]
    if not named:
        return CampaignRecords([], [], [], unnamed)
    since, until = tag_window(main, tag)
    members: list[tuple[str, Path]] = []
    carried: list[str] = []
    no_outputs: list[str] = []
    for cid in sorted(
        c for c, at in named.items() if (since is None or at > since) and at <= until
    ):
        files = sorted(p for p in (root / cid).rglob("*") if p.is_file())
        log = root / f"{cid}.archive.log"
        files += [log] if log.is_file() else []
        (carried if files else no_outputs).append(cid)
        members += [((CAMPAIGNS / f.relative_to(root)).as_posix(), f) for f in files]
    return CampaignRecords(members, carried, no_outputs, unnamed)


@dataclass(frozen=True)
class EngineRecords:
    members: list[tuple[str, Path]]
    carried: list[str]  # the line's entries, as ``var/<dir>/<name>``
    undated: list[str]  # entries whose name begins with no day: never carried, named


def collect_engine_records(main: Path, tag: str) -> EngineRecords:
    """The line's engine records, ``(name in the tarball, source file)``, sorted.

    An entry belongs to the line when the day its name begins with falls in the line's window,
    counted in whole days and inclusive at both ends. A replay run is named for its local day and
    a switch for its UTC stamp, so neither orders against a tag's commit more finely than the day:
    a record from the day of a tag is carried by both lines, duplicated rather than lost."""
    entries = [
        (rel, entry)
        for rel in ENGINE_RECORDS
        if (main / rel).is_dir()
        for entry in sorted((main / rel).iterdir())
    ]
    if not entries:
        return EngineRecords([], [], [])
    since, until = tag_window(main, tag)
    members: list[tuple[str, Path]] = []
    carried: list[str] = []
    undated: list[str] = []
    for rel, entry in entries:
        named = (rel / entry.name).as_posix()
        day = _DAY.match(entry.name)
        if day is None:
            undated.append(named)
            continue
        began = date(*map(int, day.groups()))
        if (since is not None and began < since.date()) or began > until.date():
            continue
        files = [entry] if entry.is_file() else sorted(p for p in entry.rglob("*") if p.is_file())
        carried.append(named)
        members += [((rel / f.relative_to(main / rel)).as_posix(), f) for f in files]
    return EngineRecords(members, carried, undated)


def _env_secrets(pairs: Iterable[tuple[str, str]], source: str) -> list[Secret]:
    return [
        Secret(f"{source} {key}", value)
        for key, value in pairs
        if SECRET_NAME.search(key) and value and not value.startswith("secret://")
    ]


def dotenv_pairs(path: Path) -> list[tuple[str, str]]:
    pairs = []
    for raw in path.read_text().splitlines() if path.is_file() else []:
        key, sep, value = raw.strip().partition("=")
        if sep and not key.startswith("#"):
            pairs.append((key.strip().removeprefix("export "), value.strip().strip("'\"")))
    return pairs


def deploy_env_pairs() -> list[tuple[str, str]]:
    """``(name, value)`` from every running ``squadops-*`` container's environment. A deploy
    that cannot be read refuses the scan: the attach runs at the cut, with the deploy up."""
    names = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True
    )
    if names.returncode != 0:
        raise SystemExit(f"cannot read the running deploy: {names.stderr.strip()}")
    pairs: list[tuple[str, str]] = []
    for name in (n for n in names.stdout.split() if n.startswith("squadops-")):
        env = subprocess.run(
            ["docker", "inspect", "-f", "{{json .Config.Env}}", name],
            capture_output=True,
            text=True,
        )
        for item in json.loads(env.stdout or "[]") if env.returncode == 0 else []:
            key, _, value = item.partition("=")
            if key.startswith("SQUADOPS__") or SECRET_NAME.search(key):
                pairs.append((key, value))
    return pairs


def known_secrets(main: Path, deploy_pairs: Sequence[tuple[str, str]]) -> list[Secret]:
    secrets = [
        Secret(f"secrets/{p.name}", p.read_text().strip())
        for p in sorted((main / "secrets").glob("*"))
        if p.is_file()
    ]
    secrets += _env_secrets(dotenv_pairs(main / ".env"), ".env")
    secrets += _env_secrets(deploy_pairs, "deploy env")
    if TENSORFOLD_KEY.is_file():
        secrets.append(Secret("TensorFold's API key", tensorfold_api_key(TENSORFOLD_KEY)))
    return secrets


def tracked_files_with(main: Path, value: str) -> list[str]:
    """The repository's tracked files whose text holds ``value`` (``git grep -F``). A value
    committed there is public already, so the tarball cannot leak it. An untracked file (the
    deploy's ``.env``) never counts: only what the public repository already carries is public.
    The value is a secret, so it goes in on git's input: an argument is readable by every account
    on the box (#3770)."""
    done = subprocess.run(
        ["git", "-C", str(main), "grep", "-F", "-l", "-z", "-f", "-", "--"],
        input=f"{value}\n",
        capture_output=True,
        text=True,
    )
    return [path for path in done.stdout.split("\0") if path] if done.returncode == 0 else []


def split_public(
    secrets: Sequence[Secret], find: Callable[[str], list[str]]
) -> tuple[list[Secret], dict[str, str]]:
    """The secrets to scan, and those whose value the public repository already carries, each
    with the tracked file that carries it. The 2.0.0 cut's scan refused every campaign log: the
    Keycloak database password, committed in docker-compose.yml, is also the auth provider's name
    the runtime logs print. A public value cannot leak through the tarball; it is named, never
    silently dropped."""
    public = {s.source: paths[0] for s in secrets if (paths := find(s.value))}
    return [s for s in secrets if s.source not in public], public


def scan(members: Sequence[tuple[str, Path]], secrets: Sequence[Secret]) -> list[Hit]:
    literals = [s for s in secrets if len(s.value) >= MIN_SECRET_LEN]
    hits: list[Hit] = []
    for name, path in members:
        text = path.read_bytes().decode("utf-8", errors="replace")
        for n, line in enumerate(text.splitlines(), start=1):
            hits += [Hit(name, n, f"the value of {s.source}") for s in literals if s.value in line]
            hits += [Hit(name, n, kind) for kind, rx in PATTERNS.items() if rx.search(line)]
    return hits


def heldout_suites(environ: Mapping[str, str]) -> list[Path]:
    """The suites ``SQUADOPS_HELDOUT_SUITES`` names, colon-separated; empty when it is unset."""
    return [Path(p).expanduser() for p in environ.get(HELDOUT_SUITES_ENV, "").split(":") if p]


def heldout_hits(
    members: Sequence[tuple[str, Path]], markers: Mapping[str, Mapping[str, str]]
) -> list[tuple[str, dict[str, str]]]:
    """Each member holding a held-out marker, with the marker's id, scenario and step: never the
    value (``heldout_text_scan.hits``, the pre-push scan's own reading)."""
    found: list[tuple[str, dict[str, str]]] = []
    for name, path in members:
        text = path.read_bytes().decode("utf-8", errors="replace")
        found += [(name, hit) for hit in heldout_text_scan.hits(dict(markers), text)]
    return found


@dataclass(frozen=True)
class Withheld:
    member: str
    reason: str


#: A private product's structure and content (#3348, #3333), by what marks it: each is left out
#: of every Release. A place map, a place's declared states and a play's screenshot index name
#: their schema; a state read's evidence names its media type; and each state part and each
#: screenshot is named for what it is.
PRODUCT_STRUCTURE = (
    ("squadops.place_map/1", "a place map: the product's whole structure (SIP-0117 R5.39)"),
    (
        "squadops.place_states/1",
        "a place's declared states, its owner's: routes into the product (SIP-0117 R5.39)",
    ),
    (
        "application/gzip+base64",
        "a state read's packed evidence: the product's whole structure (SIP-0117 R5.39)",
    ),
    (
        "squadops.play_screenshots/1",
        "a play's screenshots: the product as a player sees it (the 2.10 plan's item 4)",
    ),
)
#: Each file left out by its name, and why (#3348, #3333). A screenshot's media type,
#: ``image/jpeg``, isn't matched alone: a web product's own verification records carry JPEGs.
_BY_NAME = (
    (re.compile(r"place_state\.\d+-of-\d+\.gz\.b64$"), PRODUCT_STRUCTURE[2][1]),
    (re.compile(r"play_screenshot\.[^/]+\.jpg$"), PRODUCT_STRUCTURE[3][1]),
    (
        re.compile(r"[^/]\.client\.spec\.luau$"),
        "a client spec: the product's texts and instance paths (SIP-0118 R5.19)",
    ),
)


def _text_of(name: str, path: Path) -> str:
    data = path.read_bytes()
    if name.endswith(".gz"):
        try:
            data = gzip.decompress(data)
        except OSError:
            pass
    return data.decode("utf-8", errors="ignore")


def product_structure(
    members: Sequence[tuple[str, Path]],
) -> tuple[list[tuple[str, Path]], list[Withheld]]:
    """The members kept, and each one left out because it holds a private product's structure
    (#3348), with why. Read before any withhold list, which can't put one back."""
    kept: list[tuple[str, Path]] = []
    left: list[Withheld] = []
    for name, path in members:
        named = next((why for pattern, why in _BY_NAME if pattern.search(name)), None)
        if named is not None:
            left.append(Withheld(name, named))
            continue
        text = _text_of(name, path)
        reason = next((why for marker, why in PRODUCT_STRUCTURE if marker in text), None)
        if reason is None:
            kept.append((name, path))
        else:
            left.append(Withheld(name, reason))
    return kept, left


def read_withhold(path: Path) -> list[tuple[str, str]]:
    """``(glob, reason)`` for each entry of a withhold list. Raises ``ValueError`` for an entry
    with no member or no reason: a file left out of a Release says why."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    entries = doc.get("withhold", []) if isinstance(doc, dict) else doc
    out: list[tuple[str, str]] = []
    for i, entry in enumerate(entries if isinstance(entries, list) else [None]):
        member = entry.get("member") if isinstance(entry, dict) else None
        reason = entry.get("reason") if isinstance(entry, dict) else None
        if not (isinstance(member, str) and member and isinstance(reason, str) and reason.strip()):
            raise ValueError(f"{path}: entry {i + 1} needs a member and a reason")
        out.append((member, reason.strip()))
    return out


def withhold(
    members: Sequence[tuple[str, Path]], entries: Sequence[tuple[str, str]]
) -> tuple[list[tuple[str, Path]], list[Withheld], list[str]]:
    """The members kept, those withheld with their reason, and each entry's glob that matched
    nothing (a stale list, named)."""
    kept: list[tuple[str, Path]] = []
    withheld: list[Withheld] = []
    used: set[str] = set()
    for name, path in members:
        match = next(((g, r) for g, r in entries if fnmatch(name, g)), None)
        if match is None:
            kept.append((name, path))
            continue
        used.add(match[0])
        withheld.append(Withheld(name, match[1]))
    return kept, withheld, [g for g, _ in entries if g not in used]


def build_tarball(members: Sequence[tuple[str, Path]], out: Path, top: str) -> str:
    """Write the tarball; return its sha256. Owners are normalised, the members' mtimes kept
    (they are evidence of when each record was written), and the gzip header's own time pinned
    to 0 (#1732): it stamped the build time, so the preview the owner approved and the upload's
    rebuild were never the same bytes. The same records now build the same file."""
    buf = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as tar,
    ):
        for name, path in members:
            info = tar.gettarinfo(str(path), arcname=f"{top}/{name}")
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with path.open("rb") as fh:
                tar.addfile(info, fh)
    out.write_bytes(buf.getvalue())
    return hashlib.sha256(buf.getvalue()).hexdigest()


def record_in_package(package: Path, block: dict) -> None:
    data = yaml.safe_load(package.read_text(encoding="utf-8")) or {}
    data["records"] = block
    # The builder's own dump settings, so the rest of the file is unchanged.
    package.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _print_carried(line: str, campaigns: CampaignRecords, engines: EngineRecords) -> None:
    print(f"campaigns carried: {len(campaigns.carried)} ({', '.join(campaigns.carried) or 'none'})")
    for cid in campaigns.no_outputs:
        print(f"  named by provenance for {line}, but no outputs on this box: {cid}")
    for cid in campaigns.unnamed:
        print(f"  not carried, named by no provenance.yaml: {cid}")
    carried = ", ".join(engines.carried) or "none"
    print(f"engine records carried: {len(engines.carried)} ({carried})")
    for named in engines.undated:
        print(f"  not carried, its name begins with no day: {named}")


def _heldout_markers(environ: Mapping[str, str]) -> dict[str, dict[str, str]]:
    """Every step value and goal of the suites ``SQUADOPS_HELDOUT_SUITES`` names. Raises
    ``ValueError`` when it names none, or a suite can't be read (named by file, never quoted)."""
    suites = heldout_suites(environ)
    if not suites:
        raise ValueError(
            f"{HELDOUT_SUITES_ENV} names no held-out suite, so the records can't be scanned for "
            "held-out step values and goals before they go public (#2830). Set it to the line's "
            "suites, colon-separated, every revision included."
        )
    return heldout_text_scan.suite_markers(suites, goals=True)


def _refused(hits: Sequence[Hit], heldout: Sequence[tuple[str, dict[str, str]]]) -> bool:
    """Print every hit, by file, never by value; ``True`` when there is one."""
    if not hits and not heldout:
        return False
    print(
        f"\nREFUSED — {len(hits)} credential hit(s), {len(heldout)} held-out hit(s); "
        "nothing uploaded:"
    )
    for h in hits:
        print(f"  ✗ {h.member}:{h.line}  {h.kind}")
    for name, marker in heldout:
        print(
            f"  ✗ {name}  held-out marker {marker['marker']} "
            f"({marker['scenario']}, {marker['where']})"
        )
    return True


def main(
    argv: Sequence[str] | None = None,
    *,
    deploy_pairs: Sequence | None = None,
    public_in: Callable[[str], list[str]] | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("version", help="the released version, e.g. 1.8.1")
    ap.add_argument(
        "--archive-root",
        type=Path,
        help="also take the line's records the worktree sweep archived there (cut step 8)",
    )
    ap.add_argument("--out-dir", type=Path, help="where the tarball is written (default: /tmp)")
    ap.add_argument(
        "--withhold",
        type=Path,
        help="a YAML list of {member: <glob over tarball names>, reason: …} left out (#2830)",
    )
    ap.add_argument("--upload", action="store_true", help="upload to the Release and record it")
    ap.add_argument(
        "--expect-sha256",
        help="required with --upload: the preview's checksum, which the rebuild must match",
    )
    args = ap.parse_args(argv)
    if args.upload and not args.expect_sha256:
        ap.error(
            "--upload requires --expect-sha256: run the preview, read it, and pass the sha256 it "
            "printed, so what is uploaded is what was approved (#1732)"
        )

    try:
        markers = _heldout_markers(os.environ if environ is None else environ)
        entries = read_withhold(args.withhold) if args.withhold else []
    except (OSError, ValueError) as e:
        print(f"REFUSED — {e}")
        return 2

    line = line_of(args.version)
    tag = f"v{args.version}"
    main_path = main_checkout(REPO_ROOT)
    package = main_path / RELEASES / tag / "package.yaml"
    campaigns = collect_campaigns(main_path, tag)
    engines = collect_engine_records(main_path, tag)
    collected, structural = product_structure(
        collect_records(main_path, line, args.archive_root) + campaigns.members + engines.members
    )
    members, withheld, unmatched = withhold(collected, entries)
    withheld = structural + withheld
    if not members:
        print(
            f"no records named for {line} under {main_path / RECORDS}, and no campaign or "
            "engine record of the line; nothing to attach"
        )
        return 1
    secrets, public = split_public(
        known_secrets(main_path, deploy_env_pairs() if deploy_pairs is None else deploy_pairs),
        public_in or (lambda value: tracked_files_with(main_path, value)),
    )
    short = [s.source for s in secrets if len(s.value) < MIN_SECRET_LEN]
    unscanned = [f"unscanned (shorter than {MIN_SECRET_LEN} chars): {source}" for source in short]
    unscanned += [
        f"not scanned, already public: the value of {source} is committed in {path}"
        for source, path in public.items()
    ]
    hits = scan(members, secrets)
    heldout = heldout_hits(members, markers)

    top = f"squadops-{args.version}-records"
    out = (args.out_dir or Path("/tmp")) / f"{top}.tar.gz"
    digest = build_tarball(members, out, top)
    size = out.stat().st_size
    print(f"{len(members)} files from {line} → {out} ({size:,} bytes, sha256 {digest})")
    _print_carried(line, campaigns, engines)
    print(
        f"scanned against {len(secrets) - len(short)} known secret values + {len(PATTERNS)} patterns"
    )
    for note in unscanned:
        print(f"  {note}")
    print(f"scanned against {len(markers)} held-out markers (step values and goals)")
    for w in withheld:
        print(f"  withheld: {w.member} — {w.reason}")
    for glob in unmatched:
        print(f"  a withhold entry matched no record: {glob}")
    if _refused(hits, heldout):
        return 1
    print("clean: no credential and no held-out content found")
    if not args.upload:
        print(f"\npreview only; --upload attaches it to {tag} and records it in {package}")
        return 0
    if digest != args.expect_sha256:
        print(
            f"\nREFUSED — the rebuild is sha256 {digest}, not the approved {args.expect_sha256}; "
            "the records changed since the preview. Nothing uploaded: preview again and re-read."
        )
        return 1
    if not package.is_file():
        raise SystemExit(
            f"{package} does not exist; capture the release package first (cut step 7)"
        )
    up = subprocess.run(
        ["gh", "release", "upload", tag, str(out)], capture_output=True, text=True, cwd=main_path
    )
    if up.returncode != 0:
        print(f"upload failed: {up.stderr.strip()}")
        return 1
    record_in_package(
        package,
        {
            "asset": out.name,
            "sha256": digest,
            "files": len(members),
            "campaigns": campaigns.carried,
            "engine_records": engines.carried,
            "bytes": size,
            "attached_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scanned": {
                "secret_values": len(secrets) - len(short),
                "patterns": list(PATTERNS),
                "heldout_markers": len(markers),
            },
            "withheld": [{"member": w.member, "reason": w.reason} for w in withheld],
        },
    )
    print(f"attached to {tag}; recorded in {package}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
