"""A stand-in for the worker's session whose harness programs really run (SIP-0118 R5.14, #3334).

``run_program`` renders the program as ``StudioMcpSession.run_program`` does and runs that text
under Lune against a described world (``tests/luau/standins/datamodel.luau``). So a test enters
at the Python function the worker calls, and the program's answer reaches that function's own
reader: the seam between the two languages, which no test crossed before.

A world is kept per datamodel (the edit place, a play session's Server, its Client), each with
its own ``_G``, as Studio keeps them between calls.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from adapters.remote_execution.game_dev_roblox_studio import harness
from adapters.remote_execution.game_dev_roblox_studio.session import StudioToolError, ToolDenied

_DRIVER = Path(__file__).resolve().parents[2] / "luau" / "run_harness_program.luau"


class LuneStudio:
    """One Studio, as its harness programs see it: ``worlds`` by datamodel."""

    def __init__(self, lune: str, directory: Path, **worlds: dict) -> None:
        self._lune = lune
        self._directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.calls: list[tuple[str, str]] = []
        #: Called with the program's name and its datamodel after each call: a test's way to
        #: change the place between two calls of one read.
        self.between_calls: Any = None
        for datamodel, world in worlds.items():
            self.put(datamodel, world)

    def _file(self, datamodel: str, what: str) -> Path:
        return self._directory / f"{datamodel.lower()}-{what}.json"

    def put(self, datamodel: str, world: dict) -> None:
        self._file(datamodel, "world").write_text(json.dumps(world), encoding="utf-8")

    def world(self, datamodel: str = "Edit") -> dict:
        """The world as the last call left it."""
        return json.loads(self._file(datamodel, "world").read_text(encoding="utf-8"))

    def kept(self, datamodel: str = "Edit") -> dict:
        """The datamodel's ``_G`` as the last call left it."""
        path = self._file(datamodel, "kept")
        held = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return held if isinstance(held, dict) else {}

    async def run_program(
        self, name: str, studio_id: str, payload: Any = None, *, datamodel: str = "Edit"
    ) -> Any:
        if datamodel not in harness.datamodels_of(name):
            raise ToolDenied(f"the {name} program doesn't run in {datamodel}; it was not sent")
        program = self._directory / f"{name}-{len(self.calls)}.luau"
        program.write_text(harness.program(name).code(payload), encoding="utf-8")
        self.calls.append((name, datamodel))
        ran = subprocess.run(  # noqa: S603 - Lune on a fixed driver and the rendered program
            [
                self._lune,
                "run",
                str(_DRIVER),
                str(program),
                str(self._file(datamodel, "world")),
                str(self._file(datamodel, "kept")),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if ran.returncode != 0:
            # As ``execute_luau`` reports a program that raised: its error, and no answer. The reason
            # comes first, and the stack under it names this checkout's files, however long.
            raise StudioToolError(f"the {name} program raised: {ran.stderr.strip()[:400]}")
        if self.between_calls is not None:
            self.between_calls(name, datamodel)
        return json.loads(ran.stdout)
