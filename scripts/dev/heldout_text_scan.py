#!/usr/bin/env python3
"""Before a push or a post: no held-out scenario step value in what it adds.

The remedy for the 2.4 window's prediction 2, as the owner ruled it on 2026-10-21: a held-out
value had reached a public file as example data. CI can't catch that, because the suite lives
outside every repository. So this
runs where the suite is, before a push, and reads the same markers the sweep does
(``heldout_sweep.markers``): each string a step sends and each one a check expects, the goal left
out.

It reads the lines a git range adds (``--range``, ``origin/main...HEAD`` when not given) and every
text file named with ``--text`` (a pull request's body, a comment, before it's posted). A value is
matched in each form ``heldout_sweep.forms`` names, and it answers with counts and each found
marker's keyed hash, scenario and step. **Never a value, never a line.**

    python scripts/dev/heldout_text_scan.py --suite ~/squadops-heldout/2-4-window/group_run-suite.yaml \\
        [--suite …] [--range origin/main...HEAD] [--text body.md …]

It exits 0 when nothing is found, 1 when a marker is, and 2 when a suite can't be read or the range
can't be diffed. A suite's revisions are each named with ``--suite``, since a value an earlier
revision held is still that suite's.

**A played product's held-out scenario is named the same way,** one ``--suite`` for each file. It is
read for the values that give it away in any text (``heldout_sweep.play_markers``).

**For the reviewing identity, on any machine** (#3547): ``--from-runtime`` reads every suite the
runtime holds, with the caller's own token (``scenarios:review``). The runtime holds a
play set's digests and none of its scenarios, so each registered scenario must be among the files
``--suite`` names, and a set with one missing is exit 2: a scan that couldn't look isn't a clean one.

**A release's records** (``--records <file>``, #3547): every file in it, and each file's name, read for
each scenario's goal too, since a Release is public (#2830). A hit adds the file and the line. The
change's range isn't read then.

    squadops release-files fetch <sha256> --out records.tar.gz
    python scripts/dev/heldout_text_scan.py --from-runtime --suite <each play scenario> \\
        --records records.tar.gz

**As a git hook:** ``scripts/dev/hooks/pre-push`` runs it for each ref pushed, when
``SQUADOPS_HELDOUT_SUITES`` names the suites (colon-separated), and does nothing otherwise. A clone
without the suite pushes as before. To install it in a checkout that holds the suite:

    ln -s ../../scripts/dev/hooks/pre-push .git/hooks/pre-push
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

_SWEEP = Path(__file__).resolve().parent / "heldout_sweep.py"


def _sweep() -> Any:
    """The sweep's own marker reading, so the two can never disagree about what a marker is."""
    spec = importlib.util.spec_from_file_location("heldout_sweep", _SWEEP)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("heldout_sweep", module)
    spec.loader.exec_module(module)
    return module


def _document_markers(data: Any, *, goals: bool) -> dict[str, dict[str, str]]:
    """A suite's markers, or a played product's scenario's."""
    from squadops.remote_execution.scenario import SCHEMA
    from squadops.scenarios.models import parse_suite

    sweep = _sweep()
    if isinstance(data, dict) and data.get("schema") == SCHEMA:
        return sweep.play_markers(data)
    suite = parse_suite(data)
    return sweep.markers(suite) | (sweep.goal_markers(suite) if goals else {})


def suite_markers(paths: list[Path], *, goals: bool = False) -> dict[str, dict[str, str]]:
    """Every marker of every file named, by its keyed id: a suite's, with ``goals`` each scenario's
    goal too (``heldout_sweep.goal_markers``: a public Release must carry neither, #2830), or a
    played product's scenario's. Raises ``ValueError`` naming the file, never quoting it, when one
    can't be read."""
    import yaml

    found: dict[str, dict[str, str]] = {}
    for path in paths:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            found_here = _document_markers(data, goals=goals)
        except Exception as e:  # noqa: BLE001 — named by file, never by content
            raise ValueError(f"{path}: the suite doesn't parse ({type(e).__name__})") from None
        for mid, marker in found_here.items():
            found.setdefault(mid, marker)
    return found


def runtime_markers(
    client: Any, paths: list[Path], *, goals: bool = False
) -> dict[str, dict[str, str]]:
    """Every marker of every suite the runtime holds, as ``suite_markers`` reads a file's. Raises ``ValueError``, quoting
    nothing, for a suite that can't be read and for a play set with a scenario ``paths`` don't hold."""
    import yaml

    from squadops.cli.client import CLIError
    from squadops.remote_execution.scenario import canonical_text, scenario_digest

    found: dict[str, dict[str, str]] = {}
    held = set()
    for path in paths:
        try:
            held.add(scenario_digest(canonical_text(yaml.safe_load(path.read_text("utf-8")))))
        except Exception as e:  # noqa: BLE001 — named by file, never by content
            raise ValueError(f"{path}: doesn't parse ({type(e).__name__})") from None
    try:
        for suite in client.get("/api/v1/scenario-suites"):
            digest = suite["digest"]
            content = client.get(f"/api/v1/scenario-suites/{digest}/content")["content"]
            try:
                found_here = _document_markers(content, goals=goals)
            except Exception as e:  # noqa: BLE001 — named by digest, never by content
                raise ValueError(f"suite {digest} doesn't parse ({type(e).__name__})") from None
            for mid, marker in found_here.items():
                found.setdefault(mid, marker)
        for played in client.get("/api/v1/scenario-play-sets"):
            missing = len(set(played["scenarios"].values()) - held)
            if missing:
                raise ValueError(
                    f"play set {played['digest']}: {missing} of its {len(played['scenarios'])} "
                    "scenarios aren't among the files --suite names, and the runtime holds no text "
                    "of them"
                )
    except CLIError as e:
        raise ValueError(str(e)) from None
    return found


def record_hits(markers: dict[str, dict[str, str]], packed: bytes) -> list[dict[str, Any]]:
    """Each marker found in a records file, by the file inside it and the line, 0 for the file's own
    name. A value stored across lines is found at its first."""
    from squadops.deploy.models import ReleaseFileRefused
    from squadops.deploy.release_files import unpack

    try:
        files = unpack(packed)
    except ReleaseFileRefused as e:
        raise ValueError(str(e)) from None
    forms = _sweep().forms
    probes = [(mid, m, forms(m["value"])) for mid, m in sorted(markers.items())]
    found: list[dict[str, Any]] = []
    for name, content in sorted(files.items()):
        text = content.decode("utf-8", errors="replace")
        for mid, m, probe in probes:
            lines = {text.count("\n", 0, at) + 1 for f in probe for at in _places(f, text)}
            if any(form in name for form in probe):
                lines.add(0)
            found += [
                {
                    "marker": mid,
                    "scenario": m["scenario"],
                    "where": m["where"],
                    "file": name,
                    "line": line,
                }
                for line in sorted(lines)
            ]
    return found


def _places(form: str, text: str) -> list[int]:
    places, at = [], text.find(form)
    while at != -1:
        places.append(at)
        at = text.find(form, at + len(form))
    return places


def added_lines(range_: str, cwd: Path | None = None) -> str:
    """The lines ``range_`` adds, without the diff's own headers."""
    out = subprocess.run(
        ["git", "diff", "--no-color", "--unified=0", range_],
        capture_output=True,
        text=True,
        cwd=cwd,
        check=False,
    )
    if out.returncode != 0:
        raise ValueError(f"git diff {range_} failed: {out.stderr.strip().splitlines()[-1:]}")
    return "\n".join(
        line[1:]
        for line in out.stdout.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def hits(markers: dict[str, dict[str, str]], text: str) -> list[dict[str, str]]:
    """Each marker found in ``text``, in any of its stored forms: its id, scenario and step only."""
    forms = _sweep().forms
    return [
        {"marker": mid, "scenario": m["scenario"], "where": m["where"]}
        for mid, m in sorted(markers.items())
        if any(form in text for form in forms(m["value"]))
    ]


def _runtime() -> Any:
    from squadops.cli.client import get_client

    return get_client()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--suite", type=Path, action="append", default=[])
    p.add_argument("--from-runtime", action="store_true", help="every suite the runtime holds")
    p.add_argument("--records", type=Path, help="a release's records file; no range is read")
    p.add_argument("--range", default="origin/main...HEAD")
    p.add_argument("--no-range", action="store_true", help="scan only the --text files")
    p.add_argument("--text", type=Path, action="append", default=[])
    a = p.parse_args(argv)
    if not a.suite and not a.from_runtime:
        p.error("name a --suite, or read the runtime's with --from-runtime")
    try:
        goals = a.records is not None
        markers = suite_markers(a.suite, goals=goals)
        if a.from_runtime:
            markers |= runtime_markers(_runtime(), a.suite, goals=goals)
        in_records = record_hits(markers, a.records.read_bytes()) if a.records else None
        no_range = a.no_range or a.records is not None
        sources = {} if no_range else {f"git diff {a.range}": added_lines(a.range)}
        for path in a.text:
            sources[str(path)] = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return 2
    report = {
        "markers": len(markers),
        "sources": {name: hits(markers, text) for name, text in sources.items()},
    }
    if in_records is not None:
        report["sources"][str(a.records)] = in_records
    found = sum(len(h) for h in report["sources"].values())
    report["found"] = found
    print(json.dumps(report, indent=2))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
