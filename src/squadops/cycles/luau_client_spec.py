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

#: How a client spec is named, whoever's it is (SIP-0118 R5.19). A ``qa.test`` emission's file
#: of this name is stored as a ``client_spec`` artifact and is never a file of a tree: the
#: product's own runner would load it as one of its specs and fail on globals it doesn't have.
CLIENT_SPEC_SUFFIX = ".client.spec.luau"


def is_client_spec_file(name: str) -> bool:
    """Whether an emitted file is a client spec, by its name, wherever its author put it."""
    return name.endswith(CLIENT_SPEC_SUFFIX) and len(name.rsplit("/", 1)[-1]) > len(
        CLIENT_SPEC_SUFFIX
    )


#: The exits the runner's own last line gives: every test passed, or one didn't.
_RUNNER_EXITS = (0, 1)
#: How the contract's one summary line starts. A run with none didn't finish.
_SUMMARY = "Tests: "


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
    ``placements`` put them. Paths are the caller's: a relative one is read from the caller's
    directory, never from where the runner runs.

    Raises ``ValueError`` for a request no reading could come from (no spec, a name its lines
    can't carry, two specs of one name, a runner that isn't among the files it is named by),
    ``LuneUnavailable`` where Lune isn't installed, and ``LuneFailed`` when the runner gave no
    result of its own (it timed out, or ended without its summary): none is a reading of the
    specs."""
    if not specs:
        raise ValueError("no spec to run: a run of nothing would read as nothing failing")
    names: set[str] = set()
    for spec in specs:
        if not spec.name or "[" in spec.name or any(c.isspace() for c in spec.name):
            raise ValueError(
                f"a spec's name is one word with no [ in it, as its lines carry it: {spec.name!r}"
            )
        if spec.name in names:
            raise ValueError(
                f"two specs are named {spec.name!r}: their lines couldn't be told apart"
            )
        names.add(spec.name)
    program = runner.program.resolve()
    named = {path.resolve() for path in runner.named_by.values()}
    if program not in named:
        raise ValueError("the runner's program isn't among the files a reading is named by")
    # The program loads what stands beside it (its stand-in), so every Luau file there is
    # named, or a reading would carry the name of a file the run didn't load.
    unnamed = sorted(
        path.name for path in program.parent.glob("*.luau") if path.resolve() not in named
    )
    if unnamed:
        raise ValueError(
            "the runner's directory holds Luau a reading isn't named by: " + ", ".join(unnamed)
        )
    # Read before the run, so the names are of what the run was started on.
    equipment = runner.equipment()
    lune = shutil.which(LUNE)
    if lune is None:
        raise LuneUnavailable(LUNE)
    job = {
        "root": str(tree_root.resolve()),
        "scripts": [
            {"instance": p.instance, "class": p.class_name, "file": p.file} for p in placements
        ],
        "local_player": LOCAL_PLAYER,
        "specs": [{"name": spec.name, "file": str(spec.file.resolve())} for spec in specs],
    }
    with tempfile.TemporaryDirectory(prefix="squadops-client-specs-") as scratch:
        request = Path(scratch) / "job.json"
        request.write_text(json.dumps(job), encoding="utf-8")
        environment = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
        try:
            run = await run_bounded(
                [lune, "run", str(program), str(request)],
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
    stdout = run.stdout.decode("utf-8", errors="replace")
    # The summary is the last thing the runner writes, so it is looked for as the last line.
    last = [line for line in stdout.splitlines() if line.strip()][-1:]
    if not (last and last[0].startswith(_SUMMARY)):
        # Lune's own exit for an uncaught error is 1, a failing run's: a runner that died
        # before it could say so (a stand-in that didn't load) ends here.
        said = stderr.strip().splitlines()[-1:]
        raise LuneFailed(
            f"the client spec runner ended without its summary (exit {run.returncode})"
            + "".join(f": {line}" for line in said)
        )
    return ClientSpecRun(
        stdout=stdout, stderr=stderr, exit_code=run.returncode, equipment=equipment
    )
