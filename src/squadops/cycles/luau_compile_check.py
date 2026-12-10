"""The compile check of a changed Luau script, by stage (SIP-0118 R5.13, #3339).

One changed script is read in three stages, and the first that fails names the failure:

- **syntax:** the script compiles;
- **static analysis:** each ``require`` in it names a module the tree holds;
- **module loading:** each module it requires compiles and returns a value, and so does the
  script itself when another script requires it. A change can break a script that didn't
  change, so the scripts that require the changed one are reached too.

It compiles under Lune and runs nothing. What a script does when it runs is the play's to
report, and no stage here claims it. A require the reader can't follow is counted as unread and
never fails (``luau_requires``).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from squadops.core.bounded_run import run_bounded
from squadops.cycles.luau_requires import (
    LUAU_EXTENSIONS,
    MISSING,
    RESOLVED,
    UNKNOWN,
    LuauTree,
    may_return_from_a_block,
)

LUNE = "lune"
STAGE_SYNTAX = "syntax"
STAGE_STATIC_ANALYSIS = "static_analysis"
STAGE_MODULE_LOADING = "module_loading"
#: The order the stages are read in. A failure is named by the first of them it reached.
STAGES = (STAGE_SYNTAX, STAGE_STATIC_ANALYSIS, STAGE_MODULE_LOADING)

LUNE_TIMEOUT_S = 30
#: A source file larger than this is named to the tree and not read: no script is.
_MAX_SOURCE_BYTES = 2 * 1024 * 1024
_SKIPPED_FOLDERS = frozenset({".git", "node_modules"})
_PROGRAM = Path(__file__).with_name("luau_compile.luau")
_SYNTAX_ERROR = re.compile(r"^syntax error: (\d+): (.*)$")

#: What the compiler answered for one file: ``{"compiles": bool, "error": str, "returns": bool}``.
Compiled = Mapping[str, Mapping[str, object]]
Compiler = Callable[[Path, Sequence[str]], Awaitable[Compiled]]


class LuneUnavailable(Exception):
    """Lune isn't installed where the check runs."""


class LuneFailed(Exception):
    """Lune ran and gave no answer: it timed out, exited non-zero, or printed something else."""


@dataclass(frozen=True)
class CompileReading:
    """One changed script's reading: the first stage that failed (None when none did), every
    finding with its stage, and what was reached to get there."""

    stage: str | None
    diagnostics: tuple[str, ...]
    requires: int
    unread: int
    dependants: int


def tree_of(workspace_root: Path) -> LuauTree:
    """The tree under ``workspace_root``: every Luau file's text, and every other file's path,
    since a name that leads to a data file or a folder is not a missing module."""
    sources: dict[str, str] = {}
    for folder, folders, files in os.walk(workspace_root):
        folders[:] = [f for f in folders if f not in _SKIPPED_FOLDERS]
        for name in files:
            path = Path(folder) / name
            if path.is_symlink():
                continue
            relative = path.relative_to(workspace_root).as_posix()
            text = ""
            if name.endswith(LUAU_EXTENSIONS):
                try:
                    if path.stat().st_size <= _MAX_SOURCE_BYTES:
                        text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    text = ""
            sources[relative] = text
    return LuauTree(sources)


async def compile_under_lune(workspace_root: Path, paths: Sequence[str]) -> Compiled:
    """Each of ``paths`` compiled by the pinned Lune, from the tree's root. Nothing is run."""
    lune = shutil.which(LUNE)
    if lune is None:
        raise LuneUnavailable(LUNE)
    with tempfile.TemporaryDirectory(prefix="squadops-luau-compile-") as scratch:
        request = Path(scratch) / "request.json"
        request.write_text(json.dumps({"files": list(paths)}), encoding="utf-8")
        environment = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
        try:
            run = await run_bounded(
                [lune, "run", str(_PROGRAM), str(request)],
                cwd=workspace_root,
                env=environment,
                timeout=LUNE_TIMEOUT_S,
            )
        except (OSError, ValueError) as exc:
            raise LuneFailed(f"lune_spawn_failed: {exc}") from exc
    if run.timed_out:
        raise LuneFailed("lune_timed_out")
    try:
        answer = json.loads(run.stdout.decode("utf-8", errors="replace"))["files"]
    except (ValueError, KeyError, TypeError):
        answer = None
    if run.returncode != 0 or not isinstance(answer, dict):
        said = run.stderr.decode("utf-8", errors="replace").strip().splitlines()[-1:]
        raise LuneFailed(
            f"lune_gave_no_answer (exit {run.returncode})" + "".join(f": {line}" for line in said)
        )
    return answer


def _located(path: str, error: object) -> str:
    """The compiler's message as ``path:line: message``."""
    match = _SYNTAX_ERROR.match(str(error))
    return f"{path}:{match.group(1)}: {match.group(2)}" if match else f"{path}: {error}"


def _returns_nothing(path: str, compiled: Compiled, tree: LuauTree) -> bool:
    answer = compiled.get(path) or {}
    return (
        answer.get("compiles") is True
        and answer.get("returns") is False
        and not may_return_from_a_block(tree.sources.get(path, ""))
    )


async def read_compile(
    file: str, workspace_root: Path, *, compiler: Compiler = compile_under_lune
) -> CompileReading:
    """The reading of the changed script at ``file`` (relative to ``workspace_root``). Raises
    :class:`LuneUnavailable` or :class:`LuneFailed` when the compiler gave nothing to read."""
    tree = tree_of(workspace_root)
    requires = tree.requires_of(file)
    dependants = tree.dependants_of(file)
    required = sorted({p for _, r in requires if r.state == RESOLVED for p in r.paths} - {file})
    compiled = await compiler(workspace_root, [file, *required])
    counts = {
        "requires": len(requires),
        "unread": sum(1 for _, r in requires if r.state == UNKNOWN),
        "dependants": len(dependants),
    }

    own = compiled.get(file) or {}
    if own.get("compiles") is not True:
        return CompileReading(
            STAGE_SYNTAX, (f"syntax: {_located(file, own.get('error', 'not compiled'))}",), **counts
        )

    found: dict[str, list[str]] = {STAGE_STATIC_ANALYSIS: [], STAGE_MODULE_LOADING: []}
    for call, resolution in requires:
        where = f"{file}:{call.line}: require({call.expression})"
        if resolution.state == MISSING:
            found[STAGE_STATIC_ANALYSIS].append(
                f"static analysis: {where} names no module the tree holds: {resolution.reason}"
            )
        for target in resolution.paths:
            answer = compiled.get(target) or {}
            if target == file:
                continue
            if answer.get("compiles") is not True:
                found[STAGE_MODULE_LOADING].append(
                    f"module loading: {where} loads {target}, which doesn't compile "
                    f"({_located(target, answer.get('error', 'not compiled'))})"
                )
            elif _returns_nothing(target, compiled, tree):
                found[STAGE_MODULE_LOADING].append(
                    f"module loading: {where} loads {target}, which returns no value"
                )
    if dependants and _returns_nothing(file, compiled, tree):
        found[STAGE_MODULE_LOADING].extend(
            f"module loading: {other}:{call.line}: require({call.expression}) loads {file}, "
            "which returns no value"
            for other, call in dependants
        )

    stage = next((s for s in STAGES if found.get(s)), None)
    diagnostics = tuple(d for s in STAGES for d in found.get(s, ()))
    return CompileReading(stage, diagnostics, **counts)
