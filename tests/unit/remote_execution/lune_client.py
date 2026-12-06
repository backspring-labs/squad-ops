"""A client script run under Lune against a described place (SIP-0118 R5.16, #3334).

``run_client_script`` writes a scenario (the place, the local player, the script to run and the
driver's steps), runs ``tests/luau/run_client_script.luau`` on it, and returns what the run left:
its readings in order, the remotes it fired, and its errors and still-waiting threads. The
script's text is the file's own; the runtime it runs on is the adapter's ``client/standin.luau``,
over Lune's own instance tree.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

_LUAU = Path(__file__).resolve().parents[2] / "luau"
_DRIVER = _LUAU / "run_client_script.luau"

#: What the report holds as lists. Lune's encoder writes an empty one as ``{}``.
_LISTS = ("readings", "fired", "sounds", "printed", "warned", "errors", "waiting", "not_delivered")


class ClientScriptCrashed(RuntimeError):
    """The driver itself failed: the scenario couldn't be built or a step couldn't be taken."""


def run_client_script(
    lune: str,
    directory: Path,
    *,
    root: Path,
    place: list[dict],
    run: str,
    steps: list[dict],
    local_player: str = "ann",
) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=True)
    scenario = directory / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "root": str(root),
                "place": place,
                "local_player": local_player,
                "run": run,
                "steps": steps,
            }
        ),
        encoding="utf-8",
    )
    ran = subprocess.run(  # noqa: S603 - Lune on a fixed driver and the test's own scenario
        [lune, "run", str(_DRIVER), str(scenario)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if ran.returncode != 0:
        raise ClientScriptCrashed(ran.stderr.strip()[-600:])
    report = json.loads(ran.stdout)
    for name in _LISTS:
        report[name] = list(report.get(name) or [])
    report["readings"] = [reading.get("v") for reading in report["readings"]]
    for call in report["fired"]:
        call["args"] = list(call.get("args") or [])
    return report
