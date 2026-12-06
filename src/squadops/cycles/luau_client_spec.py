"""A product's client specs, run by a runner of the framework's own under Lune (SIP-0118
R5.17, R5.18; #3334).

A client spec tests a client script against a stand-in for the client's runtime: a HUD's label
after an attribute changes, a key the game already used, a button during its cooldown. The
runner and its stand-in are a platform's, shipped with that platform's provider and handed in
here (``ClientSpecRunner``). They run against the product's tree from outside it and write
nothing into the product. The product's own runner (``lune run tests/run.luau``) is untouched.

What comes back is the Luau runner contract's output (SIP-0117 R5.13), which
``squadops.sandbox.findings`` reads as it reads the product's own runner, and the digests of the
runner and the stand-in the reading was taken on. A pass is a headless reading on that model of
the client's runtime. It is never play evidence.

Where the tree's scripts sit in the place is the caller's to say too (``ScriptPlacement``): the
layout belongs to the provider that syncs the tree. Nothing here knows a platform.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from squadops.core.bounded_run import run_bounded
from squadops.cycles.luau_compile_check import LUNE, LuneFailed, LuneUnavailable

RUNNER_TIMEOUT_S = 120
LOCAL_PLAYER = "Player1"
#: The exits the runner's own last line gives: every test passed, or one didn't.
_RUNNER_EXITS = (0, 1)


@dataclass(frozen=True)
class ClientSpecRunner:
    """A platform's runner for client specs: its Lune program, and the files a reading taken
    with it is named by (the program and the stand-in it runs specs on)."""

    program: Path
    named_by: Mapping[str, Path]

    def equipment(self) -> dict[str, str]:
        """Each file's digest, as a reading names it."""
        return {
            name: hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            for name, path in sorted(self.named_by.items())
        }


@dataclass(frozen=True)
class ScriptPlacement:
    """One script of the tree in the place: the instance it is (``ReplicatedStorage.Shared.Rules``),
    its class, and its file under the tree's root."""

    instance: str
    class_name: str
    file: str


@dataclass(frozen=True)
class ClientSpec:
    """One spec file: where it is, and the name its result lines carry (no whitespace: a line's
    file is one word)."""

    name: str
    file: Path


@dataclass(frozen=True)
class ClientSpecRun:
    """The runner's output for one run, and what it ran on. ``equipment`` names the runner and
    the stand-in by digest: a reading is "under" those, and a change to either is a new name."""

    stdout: str
    stderr: str
    exit_code: int
    equipment: dict[str, str]


async def run_client_specs(
    runner: ClientSpecRunner,
    tree_root: Path,
    placements: Sequence[ScriptPlacement],
    specs: Sequence[ClientSpec],
    *,
    timeout_s: float = RUNNER_TIMEOUT_S,
) -> ClientSpecRun:
    """Run ``specs`` with ``runner`` against the tree at ``tree_root``, whose scripts sit where
    ``placements`` put them. Raises ``LuneUnavailable`` where Lune isn't installed and ``LuneFailed`` when the
    runner gave no result of its own (it timed out, or died before its summary): neither is a
    reading of the specs."""
    for spec in specs:
        if not spec.name or any(c.isspace() for c in spec.name):
            raise ValueError(f"a spec's name is one word, as its lines carry it: {spec.name!r}")
    lune = shutil.which(LUNE)
    if lune is None:
        raise LuneUnavailable(LUNE)
    job = {
        "root": str(tree_root),
        "scripts": [
            {"instance": p.instance, "class": p.class_name, "file": p.file} for p in placements
        ],
        "local_player": LOCAL_PLAYER,
        "specs": [{"name": spec.name, "file": str(spec.file)} for spec in specs],
    }
    with tempfile.TemporaryDirectory(prefix="squadops-client-specs-") as scratch:
        request = Path(scratch) / "job.json"
        request.write_text(json.dumps(job), encoding="utf-8")
        environment = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
        try:
            run = await run_bounded(
                [lune, "run", str(runner.program), str(request)],
                cwd=scratch,
                env=environment,
                timeout=timeout_s,
            )
        except (OSError, ValueError) as exc:
            raise LuneFailed(f"lune_spawn_failed: {exc}") from exc
    if run.timed_out:
        raise LuneFailed("lune_timed_out")
    stderr = run.stderr.decode("utf-8", errors="replace")
    if run.returncode not in _RUNNER_EXITS:
        said = stderr.strip().splitlines()[-1:]
        raise LuneFailed(
            f"the client spec runner gave no result (exit {run.returncode})"
            + "".join(f": {line}" for line in said)
        )
    return ClientSpecRun(
        stdout=run.stdout.decode("utf-8", errors="replace"),
        stderr=stderr,
        exit_code=run.returncode,
        equipment=runner.equipment(),
    )
