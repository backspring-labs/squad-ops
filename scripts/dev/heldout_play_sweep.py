#!/usr/bin/env python3
"""A played product's held-out scenarios, searched for wherever somebody else could read them (#3534;
the held-out design §5, items 4 and 5; SIP-0113 §10an).

It is run for an invented scenario first, by whoever builds, and then for the real set, by its
custodian: ``docs/ops/HELD_OUT_REVIEW_RUNBOOK.md`` §8 has the commands.

**It prints places and counts, never a match.** A value is named by its scenario's id and the step or
assertion that holds it, and an id is a code. The same name in two runs is the same value, so a run
before the play and a run after it are compared with ``diff``. A place's name can be the product's own
(a file's path), so a private product's report isn't posted.

**What it searches for** is ``squadops.scenarios.markers.play_values``: each text the scenario expects
or its author named, and each number of seven digits or more, wherever it stands; and a shorter one
where it stands within ``REACH`` characters of the place it is read from, or of its assertion's id.
Left out: the product's own places and names, ``true`` and ``false``, keys and waits.

**Where,** on the deploy's host:
- its databases, table by table: the stored operations, the squad's memory, its prompts, the tasks'
  log, the workflow server's, the model traces;
- every container's log, and the files the agents, the runtime and the sandbox write;
- the Project's artifacts, and its clone: every version of every file;
- the audit log, and the records under ``var/``;
- each ``--backup``, and each ``--host-root``, such as a folder of what the routes answered.

With ``--only-host-roots`` it reads those alone, which is how the worker's host is searched.

**What must be found is the play itself,** in the evidence store, by its scenario's digest. A search
that doesn't find it there says nothing of the rest. A backup holds that store too, and one taken
while a play was queued holds its request: both are named apart, under ``backups``.

**An unsearched place isn't a clean one:** it is named, and the exit is 1. So is a compressed file
under a ``--host-root``, a saved place among them, and a database at rest in a Docker volume that
nothing running uses (#3775). Not read at all: the message queue and the cache, which a held-out
play passes through neither of.

    python scripts/dev/heldout_play_sweep.py --project <project> --digest <the set's> --play s-1.yaml

Exits 0 when every place was searched, each play was found in the evidence store and nothing was
found elsewhere; 1 otherwise; 2 when the files aren't the set.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from squadops.scenarios.markers import PlayValue, forms, play_values
from squadops.scenarios.play_sets import PlaySetRefused, play_set_of

ROOT = Path(__file__).resolve().parents[2]
#: How far from its place, or its assertion's id, a short value still counts.
REACH = 300
#: The evidence store: where a held-out play's findings belong.
EVIDENCE = "scenario_held_out_plays"
#: Where a play waits for its worker, scenario and all. Settled, it holds the digest alone.
OPERATIONS = "remote_operations"
RUNTIME = "squadops-runtime-api"
#: What the deploy writes on its host, outside every container.
HOST_RECORDS = ("data/audit", "var")


def _sweep() -> Any:
    """The suites' sweep: its matchers, and what the deploy is made of."""
    if "heldout_sweep" not in sys.modules:
        path = Path(__file__).resolve().parent / "heldout_sweep.py"
        spec = importlib.util.spec_from_file_location("heldout_sweep", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules["heldout_sweep"] = module
        spec.loader.exec_module(module)
    return sys.modules["heldout_sweep"]


def search_for(value: PlayValue) -> dict[str, Any]:
    """The search ``heldout_sweep.occurrences`` runs for one value of a scenario."""
    if value.text and not value.beside:
        return {"probes": forms(value.text)}
    if value.numbers:
        # A list's numbers in any layout: JSON, YAML, or either inside another's string.
        between = r"(?:[^0-9A-Za-z]|\\n){1,24}?"
        pattern = between.join(re.escape(n) + r"(?:\.0+)?" for n in value.numbers)
    else:
        pattern = "|".join(re.escape(form) for form in forms(value.text))
    search: dict[str, Any] = {
        "probes": [value.numbers[0]] if value.numbers else [],
        "value": rf"(?<![0-9A-Za-z_.])(?:{pattern})(?![0-9A-Za-z_]|\.[0-9])",
    }
    if value.beside:
        beside = [form for text in value.beside for form in forms(text)]
        return search | {"probes": beside, "reach": REACH}
    return search


def searches_for(documents: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each distinct value of the scenarios, by its name: ``s-1 assertion 2``."""
    found: dict[str, dict[str, Any]] = {}
    seen: set[tuple[Any, ...]] = set()
    for document in documents:
        named: Counter[str] = Counter()
        for value in play_values(document):
            key = (value.text, value.numbers, value.beside)
            if key in seen:
                continue
            seen.add(key)
            named[value.where] += 1
            nth = f", value {named[value.where]}" if named[value.where] > 1 else ""
            found[f"{document['scenario_id']} {value.where}{nth}"] = search_for(value)
    return found


@dataclass
class Report:
    """What was searched, what couldn't be, and where a value was found."""

    searched: list[str] = field(default_factory=list)
    not_searched: dict[str, str] = field(default_factory=dict)
    found: dict[str, Any] = field(default_factory=dict)
    evidence_store: dict[str, int] = field(default_factory=dict)
    recorded: set[str] = field(default_factory=set)
    backups: dict[str, Any] = field(default_factory=dict)

    def walked(self, place: str, result: Mapping[str, Any], *, name_compressed: bool) -> None:
        if "error" in result:
            self.not_searched[place] = result["error"]
            return
        if result["missing_roots"]:
            self.not_searched[place] = f"not there: {', '.join(result['missing_roots'])}"
        elif not result["files"]:
            self.not_searched[place] = "no file read"
        else:
            self.searched.append(f"{place}: {result['files']} files")
        for path, names in result["hits"].items():
            self.found[f"{place}: {path}"] = names
        for path in result["compressed"] if name_compressed else ():
            self.not_searched[f"{place}: {path}"] = "compressed"
        for path in result["unreadable"]:
            self.not_searched[f"{place}: {path}"] = "it may not be read"

    def streamed(self, place: str, result: Mapping[str, Any]) -> None:
        if "error" in result:
            self.not_searched[place] = result["error"]
            return
        self.searched.append(place)
        if result["hits"]:
            self.found[place] = result["hits"]

    def dumped(self, place: str, result: Mapping[str, Any], digests: Mapping[str, str]) -> None:
        """A live database: the evidence store told apart, and a digest looked for only there."""
        if "error" in result:
            self.not_searched[place] = result["error"]
            return
        self.searched.append(place)
        for table, counts in result["tables"].items():
            values = {name: n for name, n in counts.items() if name not in digests}
            if table == EVIDENCE:
                self.evidence_store |= values
                self.recorded |= {digests[name] for name in counts if name in digests}
            elif values:
                self.found[f"{place}, table {table}"] = values

    def restored(self, place: str, result: Mapping[str, Any]) -> None:
        """A backup: what the evidence store and the queue hold in it is there by design."""
        if "error" in result:
            self.not_searched[place] = result["error"]
            return
        self.searched.append(place)
        by_design = (EVIDENCE, OPERATIONS)
        self.backups[place] = {t: c for t, c in result["tables"].items() if t in by_design}
        for table, counts in result["tables"].items():
            if table not in by_design:
                self.found[f"{place}, table {table}"] = counts


def _streamed(command: list[str], searches: Mapping[str, Any]) -> dict[str, Any]:
    """What a command writes, both its outputs, searched as it comes."""
    try:
        ran = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert ran.stdout is not None
        hits = _sweep().search_stream(ran.stdout.read, searches)
        code = ran.wait()
    except OSError as e:
        return {"error": f"{command[0]} didn't run: {type(e).__name__}"}
    return {"hits": hits} if code == 0 else {"error": f"{command[1]} exited {code}"}


def _restored(backup: Path, searches: Mapping[str, Any]) -> dict[str, Any]:
    """A backup read by the database's own program, without a database to restore it into."""
    command = ["docker", "exec", "-i", "squadops-postgres", "pg_restore", "--data-only", "-f", "-"]
    try:
        with backup.open("rb") as file:
            return _sweep().search_dump(command, searches, stdin=file)
    except OSError as e:
        return {"error": f"the file couldn't be read: {type(e).__name__}"}


def sweep(
    searches: Mapping[str, Any],
    digests: Mapping[str, str],
    project: str,
    *,
    backups: Sequence[Path] = (),
    host_roots: Sequence[str] = (),
    only_host_roots: bool = False,
) -> Report:
    """Every place searched, several at a time. ``digests`` maps a name that no value has to the
    scenario whose digest it stands for."""
    report, lib = Report(), _sweep()
    recorded = {name: {"probes": [name]} for name in digests}
    work: list[tuple[Callable[[Any], None], Callable[[], Any]]] = []

    def walk(place: str, container: str, roots: Sequence[str]) -> None:
        work.append((
            lambda r, p=place: report.walked(p, r, name_compressed=False),
            lambda: lib.walk(container, roots, searches),
        ))  # fmt: skip

    for root in host_roots:
        work.append((
            lambda r, p=root: report.walked(f"host {p}", r, name_compressed=True),
            lambda p=root: lib.walk_host([p], searches),
        ))  # fmt: skip
    if not only_host_roots:
        for db in lib.DATABASES:
            work.append((
                lambda r, p=db: report.dumped(f"database {p}", r, digests),
                lambda p=db: lib.search_dump(lib.dump_command(p), {**searches, **recorded}),
            ))  # fmt: skip
        for backup in backups:
            work.append((
                lambda r, p=backup: report.restored(f"backup {p.name}", r),
                lambda p=backup: _restored(p, searches),
            ))  # fmt: skip
        walk("the Project's artifacts", RUNTIME, [f"/app/data/artifacts/{project}"])
        clone = f"/app/cycle_data/repo_cache/{project}.git"
        every_object = ["cat-file", "--batch-all-objects", "--batch", "--buffer", "--unordered"]
        git = ["docker", "exec", RUNTIME, "git", "-c", "safe.directory=*", "--git-dir", clone]
        work.append((
            lambda r: report.streamed("the Project's clone", r),
            lambda: _streamed([*git, *every_object], searches),
        ))  # fmt: skip
        for container, roots in lib.SERVICE_ROOTS.items():
            walk(f"container {container}", container, roots)
        running = {name for name in lib.running_containers() if name.startswith("squadops-")}
        for agent in lib.expected_agents():
            if agent in running:
                walk(f"container {agent}", agent, lib.AGENT_ROOTS)
            else:
                report.not_searched[f"container {agent}"] = "not running"
        for name in sorted(running):
            work.append((
                lambda r, p=name: report.streamed(f"log {p}", r),
                lambda p=name: _streamed(["docker", "logs", p], searches),
            ))  # fmt: skip
        work.append((report.not_searched.update, lib.resting_databases))
    with ThreadPoolExecutor(max_workers=8) as pool:
        for record, answer in [(record, pool.submit(search)) for record, search in work]:
            record(answer.result())
    return report


def read_scenarios(paths: Sequence[str]) -> list[dict[str, Any]]:
    """The scenarios in each file, or on standard input for ``-``, where a line of ``---`` parts one
    from the next. Raises ``ValueError``, which never quotes them."""
    documents: list[Any] = []
    for path in paths:
        try:
            text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
            documents += [d for d in yaml.safe_load_all(text) if d is not None]
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
            raise ValueError(f"{path} can't be read as YAML ({type(e).__name__})") from None
    if not documents or not all(isinstance(d, dict) for d in documents):
        raise ValueError("a scenario is a mapping, and there is at least one")
    return documents


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--project", required=True, help="the Project the set is for")
    p.add_argument("--digest", required=True, help="the registered set's digest")
    p.add_argument(
        "--play", action="append", required=True, metavar="FILE",
        help="a scenario of the set, or - for all of them on standard input",
    )  # fmt: skip
    p.add_argument("--backup", action="append", default=[], type=Path, help="a database backup")
    p.add_argument("--host-root", action="append", default=[], help="a folder on this host")
    p.add_argument(
        "--only-host-roots", action="store_true", help="for the worker's host: no deploy is here"
    )
    a = p.parse_args(argv)
    try:
        documents = read_scenarios(a.play)
        play_set = play_set_of(a.project, documents)
    except (ValueError, PlaySetRefused) as e:
        print(f"{e}; not searched", file=sys.stderr)
        return 2
    if play_set.digest != a.digest:
        print(
            f"the files are the set {play_set.digest}, not the one named; not searched",
            file=sys.stderr,
        )
        return 2
    if a.only_host_roots and not a.host_root:
        p.error("--only-host-roots needs a --host-root")
    searches = searches_for(documents)
    digests = {digest: scenario_id for scenario_id, digest in play_set.scenarios}
    records = [] if a.only_host_roots else [str(ROOT / record) for record in HOST_RECORDS]
    report = sweep(
        searches, digests, a.project,
        backups=a.backup, host_roots=[*records, *a.host_root], only_host_roots=a.only_host_roots,
    )  # fmt: skip
    ids = [scenario_id for scenario_id, _ in play_set.scenarios]
    missing = [] if a.only_host_roots else [i for i in ids if i not in report.recorded]
    print(
        json.dumps(
            {
                "project": a.project,
                "set": play_set.digest,
                "scenarios": len(ids),
                "values": len(searches),
                "scenarios_with_nothing_to_search_for": sorted(
                    d["scenario_id"] for d in documents if not play_values(d)
                ),
                "searched": sorted(report.searched),
                "not_searched": report.not_searched,
                "evidence_store": report.evidence_store,
                "plays_not_in_the_evidence_store": missing,
                "backups": report.backups,
                "found": report.found,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 1 if report.found or report.not_searched or missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
