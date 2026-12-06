"""What this provider gives the framework's client-spec entry point (SIP-0118 R5.18, #3334):
its runner, the files a reading taken with it is named by, and where a tree's scripts sit in the
place.

The runner and the stand-in are Luau programs in ``client/``. They run under Lune in whichever
process runs a spec, from outside the product, and nothing here reaches Studio. The entry point
is ``squadops.cycles.luau_client_spec.run_client_specs``, which knows no platform: a composition
root hands it what this module gives.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from adapters.remote_execution.game_dev_roblox_studio.place import manifest_scripts, script_files

_CLIENT = Path(__file__).with_name("client")
#: The Lune program that runs client specs.
RUNNER_PROGRAM = _CLIENT / "spec_runner.luau"
#: The files a reading is named by: a change to either can change what a spec reads.
NAMED_BY: Mapping[str, Path] = {
    "client_spec_runner": RUNNER_PROGRAM,
    "client_standin": _CLIENT / "standin.luau",
}


def placements(source_files: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """Each script Script Sync places from ``source_files`` (a tree's files by path): its
    instance path in the place, its class and its file. A file under a synced folder that isn't
    a script the sync places is left out, as it is from the place."""
    placed, _unplaced = manifest_scripts(source_files)
    files = script_files(source_files)
    return [(path, script.script_class, files[path]) for path, script in sorted(placed.items())]
