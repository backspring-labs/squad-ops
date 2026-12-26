#!/usr/bin/env python3
"""A release's records, collected over the API into one file (#3547; SIP-0119 §6.5).

    python scripts/dev/release_records.py collect 2.11.1 --out records.tar.gz \\
        --campaign cmp_… --cycle <project>/cyc_…:counted
    squadops release-files submit records.tar.gz          # the deploy service scans it and keeps it
    python scripts/dev/release_records.py record 2.11.1 --sha256 <the digest it answered>

It runs in any clone, for whoever may read the runtime API, and takes no shell on the deploy's box. Its
other half is the deploy service's scan for secrets, and the reviewer's for held-out text
(``heldout_text_scan.py --from-runtime``). Neither is done here, and this publishes nothing.

**What it collects,** as the API answers it: each cited Campaign and its latest evidence package, and
each cited cycle with its tasks and its assessment. The same records give the same file.

**A private product is cited and never attached.** Its Campaign is named by its id, its package's
digest and its counts, and its cycle by its id and verdict. Nobody has to say which products are
private: the product's repository is asked for with no sign-in, and one that doesn't answer is private.
A sample application, which has no repository of its own, is this repository's.

**A file is left out only by name and reason** (``--without '<file in it>=<reason>'``), for one a scan
found something in. ``release.json`` says so, and the package carries it.

**A container's log isn't collected.** Whoever reviews may read those over the API (#3536).

``record`` writes the kept file's digest and what it was scanned for into the release's
``package.yaml``. The owner publishes the file with that digest and no other.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
import yaml

from squadops.cli.client import APIClient, CLIError
from squadops.cli.config import load_config
from squadops.deploy.release_files import pack

REPO = Path(__file__).resolve().parents[2]
RELEASES = REPO / "site" / "content" / "releases"
ROLES = ("counted", "shakeout", "diagnostic", "void")
EVIDENCE = "campaign_evidence"
#: The API's largest page.
PAGE = 200
_SSH = re.compile(r"(?:ssh://)?git@([^:/]+)[:/](.+)")


class NotCollected(Exception):
    """Why there is no file. A release's records are whole or they aren't written."""


def answers_anybody(repo_uri: str, *, client: httpx.Client | None = None) -> bool:
    """Whether the repository can be read with no sign-in: what a ``git clone`` asks first, asked with
    no credential of this machine's. Anything but a plain yes is no."""
    address = _SSH.sub(r"https://\1/\2", repo_uri.strip()).rstrip("/")
    if not address.startswith("https://") or "@" in address:
        return False
    try:
        with client or httpx.Client(trust_env=False, timeout=20, follow_redirects=True) as asker:
            answer = asker.get(f"{address}/info/refs", params={"service": "git-upload-pack"})
    except httpx.HTTPError:
        return False
    advertised = answer.headers.get("content-type", "")
    return answer.status_code == 200 and "git-upload-pack-advertisement" in advertised


def _all(client: Any, path: str, **params: str) -> list[dict]:
    found: list[dict] = []
    while page := client.get(path, params={**params, "limit": PAGE, "offset": len(found)}):
        found += page
        if len(page) < PAGE:
            break
    return found


def _source_of(project: Any, cited: str) -> str | None:
    """The address of the Project's repository, or ``None`` for a sample application, which the runtime
    says in so many words: ``source`` and ``ownership`` are both there, and both null
    (``ProjectResponse``). An answer that says neither is no answer, and nothing is collected on it.
    The refusal names what cites the Project, and not the Project, which may be a private product."""
    if isinstance(project, dict) and {"source", "ownership"} <= project.keys():
        source = project["source"]
        if source is None and project["ownership"] is None:
            return None
        address = source.get("repo_uri") if isinstance(source, dict) else None
        if isinstance(address, str) and address.strip():
            return address
    raise NotCollected(
        f"the runtime's answer about the Project of {cited} doesn't say where its source is, so whether "
        "the product is public isn't known"
    )


class Collector:
    def __init__(self, client: Any, *, public: Callable[[str], bool] = answers_anybody) -> None:
        self._client, self._public = client, public
        self._projects: dict[str, bool] = {}
        self.files: dict[str, bytes] = {}
        self.attached: dict[str, list[dict]] = {"campaigns": [], "cycles": []}
        self.cited: dict[str, list[dict]] = {"campaigns": [], "cycles": []}

    def _is_public(self, project: str, cited: str) -> bool:
        if project not in self._projects:
            address = _source_of(self._client.get(f"/api/v1/projects/{project}"), cited)
            self._projects[project] = address is None or self._public(address)
        return self._projects[project]

    def _json(self, name: str, value: Any) -> None:
        text = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False)
        self.files[name] = f"{text}\n".encode()

    def campaign(self, campaign_id: str) -> None:
        path = f"/api/v1/campaigns/{campaign_id}"
        held = self._client.get(path)
        project = held["project_id"]
        parts = [
            a
            for a in _all(
                self._client, f"/api/v1/projects/{project}/artifacts", artifact_type=EVIDENCE
            )
            if a["metadata"].get("campaign_id") == campaign_id
        ]
        packages = [a for a in parts if a["metadata"].get("part") == "package"]
        if not packages:
            raise NotCollected(f"campaign {campaign_id} has no evidence package")
        package = max(packages, key=lambda a: a["created_at"])
        log = _control_log(self._client, path)
        entry = {
            "campaign_id": campaign_id,
            "state": held["state"],
            "outcome": held["outcome"],
            "package_sha256": package["content_hash"],
            "counts": {
                "control_log_rows": len(log),
                "launches": len({e["launch_id"] for e in log if e["launch_id"]}),
            },
        }
        if not self._is_public(project, f"campaign {campaign_id}"):
            self.cited["campaigns"].append(entry)
            return
        self.attached["campaigns"].append(entry)
        self._json(f"campaigns/{campaign_id}/campaign.json", held)
        identity = package["metadata"].get("identity")
        for part in (a for a in parts if a["metadata"].get("identity") == identity):
            content, _ = self._client.download(f"/api/v1/artifacts/{part['artifact_id']}/download")
            name = Path(part["filename"]).name
            self.files[f"campaigns/{campaign_id}/package/{name}"] = content

    def cycle(self, project: str, cycle_id: str, role: str | None) -> None:
        path = f"/api/v1/projects/{project}/cycles/{cycle_id}"
        held = self._client.get(path)
        entry = {
            "cycle_id": cycle_id,
            **({"role": role} if role else {}),
            "status": held["status"],
            "verdict": (held.get("cycle_outcome") or {}).get("verdict"),
        }
        if not self._is_public(project, f"cycle {cycle_id}"):
            self.cited["cycles"].append(entry)
            return
        self.attached["cycles"].append(entry)
        self._json(f"cycles/{cycle_id}/cycle.json", held)
        self._json(f"cycles/{cycle_id}/tasks.json", _all(self._client, f"{path}/tasks"))
        self._json(f"cycles/{cycle_id}/assessment.json", self._client.get(f"{path}/assessment"))

    def packed(self, version: str, without: Mapping[str, str]) -> bytes:
        for name in without:
            if self.files.pop(name, None) is None:
                raise NotCollected(f"--without {name}: the records hold no such file")
        self._json(
            "release.json",
            {
                "version": version,
                "attached": self.attached,
                "cited_not_attached": self.cited,
                "withheld": dict(without),
            },
        )
        return pack(self.files)


def _control_log(client: Any, path: str) -> list[dict]:
    log = client.get(f"{path}/control-log")
    return log if isinstance(log, list) else log["entries"]


def _cycle(arg: str) -> tuple[str, str, str | None]:
    named = re.fullmatch(r"([^/:]+)/([^/:]+)(?::([a-z]+))?", arg)
    if not named or (named.group(3) and named.group(3) not in ROLES):
        raise argparse.ArgumentTypeError(f"{arg!r} isn't <project>/<cycle>[:{'|'.join(ROLES)}]")
    return named.group(1), named.group(2), named.group(3)


def _without(arg: str) -> tuple[str, str]:
    name, _, reason = arg.partition("=")
    if not name.strip() or not reason.strip():
        raise argparse.ArgumentTypeError(f"{arg!r} isn't '<file>=<reason>'")
    return name.strip(), reason.strip()


def _version(arg: str) -> str:
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", arg):
        raise argparse.ArgumentTypeError(f"{arg!r} isn't MAJOR.MINOR.PATCH")
    return arg.lstrip("v")


def collect(args: argparse.Namespace, client: Any, public: Callable[[str], bool]) -> int:
    collector = Collector(client, public=public)
    for campaign_id in args.campaign:
        collector.campaign(campaign_id)
    for project, cycle_id, role in args.cycle:
        collector.cycle(project, cycle_id, role)
    packed = collector.packed(args.version, dict(args.without))
    args.out.write_bytes(packed)
    print(
        f"{args.out}: {len(collector.files)} files, {len(packed):,} bytes. Nobody has scanned it yet"
    )
    for what in ("campaigns", "cycles"):
        ids = [
            e["campaign_id" if what == "campaigns" else "cycle_id"] for e in collector.cited[what]
        ]
        if ids:
            print(f"  {what} cited and not attached, of a private product: {', '.join(ids)}")
    return 0


def record(args: argparse.Namespace, service: Any) -> int:
    """The kept file's digest into the package. The service's answer is what says it was scanned."""
    package = args.releases / f"v{args.version}" / "package.yaml"
    if not package.is_file():
        raise NotCollected(f"{package} doesn't exist: the package is written first")
    kept = service.get(f"/api/v1/release-files/{args.sha256}")
    release = json.loads(_member(service, args.sha256, "release.json"))
    if release["version"] != args.version:
        raise NotCollected(f"the file with that digest is {release['version']}'s records")
    # The package is public, and which credential is a public default is the deploy's to know.
    left_out = dict(Counter(kept["scanned"]["not_scanned"].values()))
    held: dict[str, Any] = yaml.safe_load(package.read_text(encoding="utf-8")) or {}
    held["records"] = {
        "asset": f"squadops-{args.version}-records.tar.gz",
        "sha256": kept["sha256"],
        "bytes": kept["bytes"],
        "files": len(kept["files"]),
        "campaigns": [c["campaign_id"] for c in release["attached"]["campaigns"]],
        "cited_not_attached": release["cited_not_attached"],
        "withheld": release["withheld"],
        "scanned": {**kept["scanned"], "not_scanned": left_out},
    }
    package.write_text(yaml.safe_dump(held, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"{package}: its records are {kept['sha256']}")
    return 0


def _member(service: Any, sha256: str, name: str) -> bytes:
    from squadops.deploy.release_files import unpack

    content, _ = service.download(f"/api/v1/release-files/{sha256}/content")
    return unpack(content)[name]


def main(
    argv: Sequence[str] | None = None,
    *,
    client: Any = None,
    public: Callable[[str], bool] = answers_anybody,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    acts = ap.add_subparsers(dest="act", required=True)
    collecting = acts.add_parser("collect", help="collect the cited records into one file")
    collecting.add_argument("version", type=_version)
    collecting.add_argument("--campaign", action="append", default=[], metavar="ID")
    collecting.add_argument(
        "--cycle", action="append", default=[], type=_cycle, metavar="PROJECT/CYCLE[:ROLE]"
    )
    collecting.add_argument(
        "--without", action="append", default=[], type=_without, metavar="'FILE=REASON'"
    )
    collecting.add_argument("--out", type=Path, required=True)
    recording = acts.add_parser("record", help="name the scanned file in the release's package")
    recording.add_argument("version", type=_version)
    recording.add_argument("--sha256", required=True)
    recording.add_argument("--releases", type=Path, default=RELEASES, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    config = load_config()
    try:
        if args.act == "collect":
            if not args.campaign and not args.cycle:
                ap.error("name a --campaign or a --cycle")
            return collect(args, client or APIClient(config), public)
        service = dataclasses.replace(config, base_url=config.deployer_url)
        return record(args, client or APIClient(service))
    except (CLIError, NotCollected) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
