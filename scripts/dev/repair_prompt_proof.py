#!/usr/bin/env python3
"""Whether a repair cycle's dev prompt was told the script error its failed cycle's plays read
(#3272; SIP-0109 §24em).

    python scripts/dev/repair_prompt_proof.py --failed-run run_<id> --repair-run run_<id>

The failed cycle ran with the ``luau_client_throws_at_start`` fault, whose thrown text carries
its run's own mark (``fault_injection.run_mark``). Two stored records are read and neither is
changed:

- the failed run's plays (``remote_operations``): the script errors their results named;
- the repair run's developer prompts (``authoring_envelopes``): the text the model was sent.

For each marked error, three things are looked for in a prompt, each on its own: the mark, the
file, and the line. A change in how the brief words an error moves none of them. It prints
counts, offsets and lengths, never a file's name or a prompt's text, and exits 0 only when every
play named the marked error and one prompt holds all three for each.

Reads the deploy's database through its container, so it runs where the deploy does.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from squadops.capabilities.handlers.fault_injection import run_mark  # noqa: E402
from squadops.execution.correction_ids import correction_task_id  # noqa: E402

_POSTGRES = "squadops-postgres"
_RUN = re.compile(r"run_[0-9a-f]+")
#: How far after a file's name its line number is looked for: the brief writes them together.
LINE_WITHIN = 120


def run_as_task_ids_carry_it(run_id: str) -> str:
    """A run's id as its tasks' ids hold it, read back out of an id the framework's own builder
    makes for the run (``correction_ids.correction_task_id``; ``task_plan`` writes a first
    task's id the same way). Today that is ``run_`` and eight of the id's twelve hex digits. The
    fault marks a run from a task's id and a play is stored under one, so both the mark and the
    plays are found by this form, never by the whole id. Two runs that share those digits can't
    be told apart by it."""
    built = correction_task_id("task", run_id, 0, 0, "development.develop")
    held = _RUN.search(built)
    if held is None:
        raise ValueError(f"a task id built for {run_id!r} names no run: {built!r}")
    return held.group(0)


def plays_query(failed_run: str) -> str:
    """The failed run's settled plays, oldest first: its first plays and its retests alike
    (``task-<run>-…`` and ``retest-<run>-…``)."""
    return (
        "select coalesce(json_agg(result order by created_at), '[]') from remote_operations "
        "where operation = 'play_scenario' "
        f"and task_id like '%-{run_as_task_ids_carry_it(failed_run)}-%' and result is not null"
    )


def marked_errors(plays: Sequence[Mapping[str, Any]], mark: str) -> list[list[dict[str, Any]]]:
    """Per play, the script errors its result named whose message holds ``mark``."""
    return [
        [
            dict(error)
            for error in (play.get("script_errors") or ())
            if isinstance(error, Mapping) and mark in str(error.get("message") or "")
        ]
        for play in plays
    ]


def _span(at: int, length: int) -> dict[str, int] | None:
    return {"at": at, "length": length} if at >= 0 else None


def spans(prompt: str, mark: str, error: Mapping[str, Any]) -> dict[str, dict[str, int] | None]:
    """Where ``prompt`` holds the mark, the error's file and its line, each looked for on its
    own. The line is its number standing alone, within :data:`LINE_WITHIN` characters after an
    occurrence of the file."""
    path, line = str(error.get("path") or ""), error.get("line")
    found: dict[str, dict[str, int] | None] = {
        "mark": _span(prompt.find(mark), len(mark)),
        "file": _span(prompt.find(path), len(path)) if path else None,
        "line": None,
    }
    if path and line:
        number = re.compile(rf"(?<![0-9]){int(line)}(?![0-9])")
        for occurrence in re.finditer(re.escape(path), prompt):
            hit = number.search(prompt, occurrence.end(), occurrence.end() + LINE_WITHIN)
            if hit:
                found["line"] = _span(hit.start(), hit.end() - hit.start())
                break
    return found


def proof(
    failed_run: str, plays: Sequence[Mapping[str, Any]], prompts: Mapping[str, str]
) -> dict[str, Any]:
    """The reading: what the failed run's plays named, and what each repair prompt holds of it."""
    mark = run_mark(run_as_task_ids_carry_it(failed_run))
    per_play = marked_errors(plays, mark)
    distinct = {(str(e.get("path") or ""), e.get("line")): e for errors in per_play for e in errors}
    readings = [
        {
            "task_id": task_id,
            "prompt_chars": len(prompt),
            "errors": [spans(prompt, mark, error) for error in distinct.values()],
        }
        for task_id, prompt in sorted(prompts.items())
    ]
    told = [r for r in readings if r["errors"] and all(all(e.values()) for e in r["errors"])]
    every_play_named_it = bool(per_play) and all(per_play)
    return {
        "mark": mark,
        "failed_run": {
            "plays": len(per_play),
            "plays_naming_the_marked_error": sum(1 for errors in per_play if errors),
            "distinct_marked_errors": len(distinct),
        },
        "repair_run": {"developer_prompts": len(readings), "readings": readings},
        "prompts_holding_all_three": [r["task_id"] for r in told],
        "holds": every_play_named_it and bool(told),
    }


def _psql_json(sql: str) -> Any:
    out = subprocess.run(  # noqa: S603 - a fixed argv, the run ids checked by pattern
        ["docker", "exec", _POSTGRES, "psql", "-U", "squadops", "-d", "squadops", "-Atc", sql],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out or "null")


def _prompt_text(envelope: Mapping[str, Any]) -> str:
    return "\n".join(
        str(m.get("content") or "") for m in envelope.get("messages") or () if isinstance(m, dict)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--failed-run", required=True)
    parser.add_argument("--repair-run", required=True)
    args = parser.parse_args(argv)
    for run in (args.failed_run, args.repair_run):
        if not _RUN.fullmatch(run):
            parser.error(f"{run!r} isn't a run id")
    plays = _psql_json(plays_query(args.failed_run))
    envelopes = _psql_json(
        "select coalesce(json_agg(json_build_object('task_id', task_id, 'envelope', envelope) "
        f"order by captured_at), '[]') from authoring_envelopes where run_id = '{args.repair_run}' "
        "and task_type = 'development.develop'"
    )
    prompts = {row["task_id"]: _prompt_text(row["envelope"]) for row in envelopes or ()}
    reading = proof(args.failed_run, plays or [], prompts)
    print(json.dumps(reading, indent=1))
    return 0 if reading["holds"] else 1


if __name__ == "__main__":
    sys.exit(main())
