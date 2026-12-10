#!/usr/bin/env python3
"""Replay a stored play's console through the script-error reader and attribution's file condition (#3517).

The proof #3517 asks for before a Campaign is spent on it: on a stored round's own console, is the
error now attributed to the candidate's changed file through the stack? The console is read by the
Studio provider's reader as this change has it, mapped to the candidate's staged files, and put
through condition 3 of the setup attribution (``error_in_changed_footprint_file``). Nothing is
written: one JSON line goes to standard output.

    replay_script_error_attribution.py --console ROUND/console.txt --tree ROUND/candidate \\
        --changed PATH [--changed PATH ...] --footprint GLOB [--footprint GLOB ...]

- ``--console``: the play's console as the play stored it (the play's own lines; a console that
  holds an earlier play's lines too is read whole).
- ``--tree``: a directory holding the candidate's staged scripts at their tree paths, as the request
  staged them.
- ``--changed``: the paths the candidate changed from the accepted baseline.
- ``--footprint``: the approved change's footprint globs.

Conditions 1, 2, 4, 5 and 6 read the baseline's and the candidate's whole readings, and are the
same before and after this change; this replay reads condition 3, the one it changes. It prints
product paths, so its output stays on the box that holds the rounds.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def replay(
    console: str, tree: dict[str, str], changed: set[str], footprint: list[str]
) -> dict[str, Any]:
    from adapters.remote_execution.game_dev_roblox_studio import console_errors, place
    from squadops.remote_execution.models import ScriptError, ScriptFrame
    from squadops.remote_execution.setup_attribution import (
        AttributedError,
        _error_in_changed_footprint_file,
        _site,
    )

    staged = place.script_files(tree)
    found = console_errors.first_script_error(console, staged)
    if found is None:
        return {"error": None, "note": "the console names no error in a staged script"}
    error = ScriptError(
        staged[found.script],
        found.line,
        found.message,
        tuple(ScriptFrame(staged[s], line) for s, line in found.frames),
    )

    from squadops.campaigns.change_request import in_footprint as framework_in_footprint

    def in_footprint(path: str) -> bool:
        # The framework's own reading of a footprint, as the setup attribution is handed it.
        return framework_in_footprint(path, tuple(footprint))

    site = _site(error, changed, in_footprint)
    admitted = (AttributedError(error, site),) if site is not None else ()
    reading = _error_in_changed_footprint_file((error,), admitted, changed, in_footprint)
    return {
        "error": {"path": error.path, "line": error.line},
        "frames": [{"path": f.path, "line": f.line} for f in error.frames],
        "raised_in_changed_file": error.path in changed and in_footprint(error.path),
        "attributed_through": {"path": site.path, "line": site.line} if site else None,
        "condition_3_holds": reading.holds,
        "condition_3_evidence": reading.evidence,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--console", type=Path, required=True)
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--changed", action="append", required=True)
    parser.add_argument("--footprint", action="append", required=True)
    args = parser.parse_args(argv)
    if not args.tree.is_dir():
        parser.error(f"{args.tree} isn't a directory")
    tree = {
        p.relative_to(args.tree).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(args.tree.rglob("*"))
        if p.is_file()
    }
    line = replay(
        args.console.read_text(encoding="utf-8"), tree, set(args.changed), list(args.footprint)
    )
    print(json.dumps(line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
