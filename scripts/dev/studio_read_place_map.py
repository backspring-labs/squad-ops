#!/usr/bin/env python3
"""Read a place's map in Roblox Studio, state by state (SIP-0117 R5.39, #3332).

# Platform: dev-mac (Roblox Studio and its StudioMCP run on the worker's Mac)

The ``roblox-studio`` provider's ``read_place_state`` operation, run by hand for each state the
place's owner declares (``squadops.place_states/1``), with the request a worker is handed:
- ``<repo>/src`` is the tree read, and the map names that tree's identity (every committed file,
  as a Campaign names its baseline), so the repository must have no uncommitted change;
- each state is one transaction: its route is played from the start of a play, its reading is
  waited for, and the harness's ``map`` program reads the session in the server and the client;
- a state whose reading doesn't hold after its route is refused, and no map is written.

It writes the tree's scripts into the place, never saves the place and never publishes. The map
is written to ``out``, outside the repository: it names the place's structure, which is the
product's. It prints counts only.

    python scripts/dev/studio_read_place_map.py ~/Code/z_tower-ascension states.json map.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from adapters.remote_execution.game_dev_roblox_studio import harness, worker
from adapters.remote_execution.game_dev_roblox_studio.runner import (
    IDENTITY_PARTS,
    PROVIDER,
    READ_STATE_OPERATION,
)
from adapters.remote_execution.game_dev_roblox_studio.vocabulary import VOCABULARY
from squadops.campaigns.evaluator_trees import FileTree
from squadops.remote_execution.models import (
    AssertionOutcome,
    OperationStatus,
    RemoteOperationRequest,
    result_defects,
)
from squadops.remote_execution.place_map import (
    PlaceMapError,
    PlaceStates,
    assembled_map,
    state_from_evidence,
)
from squadops.remote_execution.scenario import ScenarioRefused, frozen_scenario, staged_revision

_PREFIX = "SQUADOPS__WORKER__"


class Refused(RuntimeError):
    pass


def committed_tree(repo: Path) -> str:
    """The identity of every file committed at ``repo``'s head, as a Campaign names a baseline.
    Raises :class:`Refused` for a repository with an uncommitted change: the tree read from disk
    would then not be the one the map names."""
    dirty = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    if dirty.strip():
        raise Refused(f"{repo} has uncommitted changes, so its tree isn't its head's")
    paths = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.split(b"\0")
    files = {
        p.decode(): subprocess.run(
            ["git", "-C", str(repo), "show", f"HEAD:{p.decode()}"], capture_output=True, check=True
        ).stdout
        for p in paths
        if p
    }
    return FileTree.of(files).identity


async def read_map(repo: Path, states_file: Path) -> tuple[dict, list[str]]:
    """The place's map, and each path the read couldn't address. Raises :class:`Refused`."""
    try:
        states = PlaceStates.from_document(json.loads(states_file.read_text()))
    except (PlaceMapError, ValueError) as e:
        raise Refused(f"the states can't be read: {e}") from e
    tree = committed_tree(repo)
    settings = {name: os.environ.get(_PREFIX + name.upper(), "") for name in worker.SETTINGS}
    runner = worker.create_runner(settings)
    files = {
        p.relative_to(repo).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted((repo / "src").rglob("*"))
        if p.is_file()
    }
    reads, skipped, provenance = [], [], {}
    for state_id, reading, document in states.scenarios(VOCABULARY.reader):
        try:
            scenario = frozen_scenario(document, VOCABULARY)
        except ScenarioRefused as refused:
            raise Refused(f"state {state_id}'s read can't be run: {refused}") from refused
        request = RemoteOperationRequest(
            contract="game.scenario_verification", mode="play", provider=PROVIDER,
            operation=READ_STATE_OPERATION, location="worker",
            source_revision=staged_revision(files), source_files=files, scenario=scenario,
            task_id="studio-read-place-map", dispatch_id=f"by-hand-{state_id}",
            place=worker.held_place(settings),
        )  # fmt: skip
        result = await runner.run(request)
        # As the requester reads a worker's result, so a read by hand is held to the wire's
        # limits: one that passes here would pass through a worker.
        defects = result_defects(request, result)
        if defects:
            raise Refused(f"state {state_id}'s result would be refused: {'; '.join(defects)}")
        if result.status is not OperationStatus.COMPLETED:
            raise Refused(f"state {state_id}'s read {result.status.value}: {result.reason}")
        missed = [r for r in result.records if r.outcome is not AssertionOutcome.PASSED]
        if missed or not result.records:
            raise Refused(
                f"state {state_id}'s reading didn't hold after its route: "
                + "; ".join(f"{r.outcome.value} (observed {r.observed})" for r in missed)
            )
        try:
            held = state_from_evidence((e.name, e.content) for e in result.evidence)
        except PlaceMapError as e:
            raise Refused(f"state {state_id}'s read: {e}") from e
        route = (
            []
            if reading is None
            else next(s.route for s in states.states if s.state_id == state_id)
        )
        reads.append((state_id, reading, route, held))
        skipped += [f"{state_id}: {line}" for line in held["skipped"]]
        provenance = {
            "place_baseline": result.ran_with.get("place_baseline", ""),
            "studio": " ".join(
                result.ran_with.get(f"played.{part}", "") for part in IDENTITY_PARTS
            ).strip(),
            "source_revision": request.source_revision,
            "harness.map": harness.program("map").digest[:16],
            "read_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    try:
        document = assembled_map(
            reader=VOCABULARY.reader,
            baseline_tree=tree,
            provenance={k: v for k, v in provenance.items() if v},
            enumerates=reads[0][3]["enumerates"],
            controls=reads[0][3]["controls"],
            reads_as=reads[0][3]["reads_as"],
            reads=reads,
        )
    except PlaceMapError as e:
        raise Refused(f"the map assembled from the reads is refused: {e}") from e
    return document, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("repo", type=Path, help="the product repository whose src/ is read")
    parser.add_argument("states", type=Path, help="a squadops.place_states/1 declaration (JSON)")
    parser.add_argument("out", type=Path, help="where the map is written, outside the repository")
    args = parser.parse_args()
    repo = args.repo.expanduser().resolve()
    out = args.out.expanduser().resolve()
    if out.is_relative_to(repo):
        print(f"refused: {out} is inside the repository, and the map is the product's")
        return 2
    try:
        document, skipped = asyncio.run(read_map(repo, args.states))
    except Refused as e:
        print(f"refused, and no map was written: {e}")
        return 1
    out.write_text(json.dumps(document, indent=2) + "\n")
    print(f"map of tree {document['baseline_tree'][:12]} written to {out}")
    for state in document["states"]:
        print(
            f"  {state['id']}: {len(state['instances'])} instances, {len(state['values'])} values"
        )
    print(f"  {len(skipped)} paths the vocabulary can't address")
    return 0


if __name__ == "__main__":
    sys.exit(main())
