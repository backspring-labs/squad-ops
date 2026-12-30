"""Test runner for QA build validation — executes LLM-generated test files.

Materialises source + test files into a temporary workspace and runs
test frameworks (pytest, vitest, or both) as subprocesses.  The result
is captured as a ``RunTestsResult`` frozen dataclass that the QA handler
can attach as an artifact.

All exceptions are caught so that a test-runner failure never crashes
the handler — callers always get a ``RunTestsResult``.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from squadops.core.bounded_run import run_bounded
from squadops.cycles.patch_verification import materialize
from squadops.stacks.app_invocation import JS_SUITE_SUFFIXES
from squadops.stacks.development_profiles import (
    TEST_FRAMEWORK_BOTH,
    TEST_FRAMEWORK_PRODUCT_RUNNER,
    TEST_FRAMEWORK_VITEST,
)

logger = logging.getLogger(__name__)

_STDOUT_LIMIT = 64 * 1024  # 64 KB
#: What a qa task says of a suite only the product's runner can run (#2949).
LEFT_TO_THE_PRODUCT_RUNNER = "left to the product's runner, whose result is this task's verdict"


@dataclass(frozen=True)
class RunTestsResult:
    """Outcome of running generated tests in a temporary workspace."""

    executed: bool
    exit_code: int = -1
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    # #3921: what a not-run suite's reason is read from, where `error` says more than
    # that: it can name files and the other side's error, and the reader searches words.
    not_run_cause: str = ""
    test_file_count: int = 0
    source_file_count: int = 0
    # #626: runner identity + a runner-NEUTRAL suite-health verdict, classified
    # HERE because this module owns test-framework knowledge. The locus
    # classifier (cycles/failure_evidence) consumes the neutral fact instead of
    # applying pytest exit-code semantics to every runner. suite_broken:
    # True = the suite itself cannot run (collection/transform/import death,
    # or no collectable suite exists at all (#665) — the producing role
    # re-authors); False = the suite ran and judged the subject; None =
    # ambiguous (falls back to legacy exit-code semantics).
    runner: str = ""
    suite_broken: bool | None = None
    # #407: the fullstack frontend build outcome, surfaced distinctly so qa.test
    # can emit a frontend_build SIP-0096 CheckResult. None when no frontend was in
    # scope (non-fullstack run). A skip (``ran=False``) is otherwise folded away by
    # run_build_validation — exactly the #306 not-executed case that must not read
    # green once frontend_build is a required check.
    frontend_build: BuildCheckResult | None = None
    # SIP-0104 P5: per-failure observation rows — {file, title, messages, line,
    # suite_level} — from the runner's machine report (vitest JSON reporter) or, since
    # #1130, from pytest's own ``-q --tb=short`` text (which also yields ``exception`` and
    # the traceback ``frames``, innermost last). The evidence pipeline classifies
    # scaffold-shell failures from these; empty when a report could not be written or
    # parsed — additive, never load-bearing for the pass/fail verdict.
    test_failures: tuple[dict, ...] = ()
    # #1130: failures the SUITE raised in its own frame before any application code ran —
    # a NameError in the test module, or an argument-binding TypeError at a call into the
    # harness (``TestClient.delete() got an unexpected keyword argument 'json'``, three
    # tests of 1.6.5 roll 3, repaired on the dev chain 3/3 rounds). Derived from
    # ``test_failures`` by ``suite_defects``; the qa handler stamps ownership on each row
    # before the locus classifier reads it. Empty for vitest rows (no frames are parsed
    # from a JS stack here) and for every pytest failure whose innermost frame is the
    # application's or the harness's.
    suite_defects: tuple[dict, ...] = ()
    # Test files handed to the runner that it never collected — authored suites that
    # cannot run and therefore verify nothing, while the surrounding suite reads green.
    # Measured on SIP-0104 window roll 1 (cyc_04d36309d793): qa authored a ~9KB suite at
    # `tests/api/runs.test.ts`, outside this stack's `**/__tests__/**/*.test.ts` include,
    # so 9 files went in and 8 collected — the semantic layer's additive half evaporated
    # silently. Reported, not verdict-changing (promotion to a blocking check is a
    # deliberate decision, not a side effect of detection).
    uncollected_test_files: tuple[str, ...] = ()
    # #1784: runtime errors vitest caught OUTSIDE a failing test's own assertion — thrown in an
    # event handler, a render, a rejected promise — each as the lines that name it (the error,
    # the first frame in project code with its source line, and the test vitest says was
    # running). The failing test itself shows only the symptom, a `waitFor` that timed out;
    # both rejected counted rolls of the 1.9 set were diagnosed from that symptom while the
    # TypeError that caused it sat unread in the report. Empty for pytest, which reports an
    # error inside the test that raised it.
    unhandled_errors: tuple[str, ...] = ()

    @property
    def tests_passed(self) -> bool:
        return self.executed and self.exit_code == 0

    @property
    def classifiable_error(self) -> str:
        """The text a not-run reason is read from: the deciding side's, with no file name."""
        return self.not_run_cause or self.error

    @property
    def left_to_the_product_runner(self) -> bool:
        """The suite went to the product's own runner (SIP-0112 H.26). A hand-off, not a result:
        this task's verdict is that runner's (#2949)."""
        return (
            not self.executed
            and self.runner == TEST_FRAMEWORK_PRODUCT_RUNNER
            and self.test_file_count > 0
        )

    @property
    def summary(self) -> str:
        if self.left_to_the_product_runner:
            return LEFT_TO_THE_PRODUCT_RUNNER
        if not self.executed:
            return f"tests not run: {self.error}" if self.error else "tests not run"
        if self.exit_code == 0:
            return (
                f"all tests passed "
                f"({self.test_file_count} test file(s), "
                f"{self.source_file_count} source file(s))"
            )
        return (
            f"tests failed (exit code {self.exit_code}, "
            f"{self.test_file_count} test file(s), "
            f"{self.source_file_count} source file(s))"
        )


def _materialize_files(
    workspace: str,
    files: list[dict[str, str]],
) -> None:
    """Write ``[{"path": ..., "content": ...}, ...]`` into *workspace*.

    SIP-0100 2.2: delegates to the single unified ``materialize`` so the qa.test workspace and the
    typed-acceptance / patch-verify workspaces share ONE write path — 0.1 found these were separate
    and that this one (the pf-26 pytest workspace) bypassed the chokepoint. Behavior-preserving
    today (no authorization passed); ownership authorization is wired in 2.4."""

    materialize(files, workspace)


def _find_package_json_dir(files: list[dict[str, str]]) -> str | None:
    """Return the workspace-relative dir of the shallowest ``package.json``.

    Discovers where the Node project root actually is instead of assuming a fixed
    ``frontend/`` — models sometimes place ``package.json`` at ``frontend/src/``
    or the workspace root (#303). ``""`` means the workspace root; ``None`` means
    no ``package.json`` was produced at all.
    """
    dirs = [
        os.path.dirname(rec["path"])
        for rec in files
        if os.path.basename(rec["path"]) == "package.json"
    ]
    if not dirs:
        return None
    # Shallowest (fewest path segments, then shortest) is the real project root.
    return min(dirs, key=lambda d: (d.count("/") if d else -1, len(d)))


def _source_dir_pythonpath(workspace: str, source_files: list[dict[str, str]]) -> str:
    """Build a ``PYTHONPATH`` covering every dir that holds a Python source file.

    So a ``backend/``-nested app whose test does ``from main import app`` (main at
    ``backend/main.py``) imports cleanly even though pytest runs from the
    workspace root (#303).

    #454: a directory that IS a package (has ``__init__.py``) never goes on the
    path directly — putting ``backend/`` itself on PYTHONPATH makes its modules
    importable as top-level, where ``from .errors import X`` raises "attempted
    relative import with no known parent package" (the fill-contract scaffold's
    35/35-passing suite failed on exactly this in run_33640d896265). Instead,
    walk up to the first non-package ancestor (usually the workspace root,
    already present). Flat layouts without ``__init__.py`` keep the #303
    behavior unchanged.
    """
    dirs = {
        os.path.dirname(os.path.join(workspace, rec["path"]))
        for rec in source_files
        if rec["path"].endswith(".py")
    }
    resolved: set[str] = set()
    for d in dirs:
        while os.path.exists(os.path.join(d, "__init__.py")) and len(d) > len(workspace):
            d = os.path.dirname(d)
        resolved.add(d)
    existing = os.environ.get("PYTHONPATH", "")
    parts = [workspace, *sorted(resolved)]
    if existing:
        parts.append(existing)
    return os.pathsep.join(parts)


#: The suite runs under the framework's own, empty pytest configuration, never the tree's (#2817):
#: a repository-backed product's ``pyproject.toml``, ``pytest.ini``, ``setup.cfg`` or ``tox.ini``
#: is in the run tree, and its ``python_files`` stopped the suite being collected (exit 5), its
#: ``addopts`` ran the product's doctests, and ``required_plugins``, ``filterwarnings = error`` or
#: ``--strict-config`` would refuse or fail a run in the qa image, which carries pytest alone.
#: ``--rootdir`` keeps node ids relative to the run root, as without a config. Conftest files
#: still load: they are the tree's test support. A sample application ships no pytest config,
#: so its runs are unchanged. The product's own runner (``execution/product_suite``) still runs
#: under the product's configuration.
_FRAMEWORK_CONFIG = ("-c", os.devnull)


async def run_generated_tests(
    source_files: list[dict[str, str]],
    test_files: list[dict[str, str]],
    timeout_seconds: int = 60,
) -> RunTestsResult:
    """Run *test_files* against *source_files* in an isolated temp directory.

    Each element is ``{"path": "<relative>", "content": "<text>"}``.

    Returns a ``RunTestsResult`` — never raises.
    """
    if not test_files:
        # #665: zero suite = the producing role's own artifact is missing, an
        # explicit verdict, not ambiguity — without it fay-13's absent suite
        # classified UNKNOWN and burned every correction round on dev repairs.
        return RunTestsResult(
            executed=False,
            error="no test files provided",
            test_file_count=0,
            source_file_count=len(source_files),
            suite_broken=True,
        )

    # Test-authorship guard: pytest discovers only test_*.py / *_test.py. Both
    # night measurement rolls shipped a single qa/test_smoke.js — pytest
    # collected nothing (exit 5) and the red surfaced at run end with no
    # actionable reason. Refuse up front with a repair-precise message so the
    # correction loop fixes authorship, not symptoms.
    if not any(_is_pytest_file(f.get("path", "")) for f in test_files):
        got = ", ".join(sorted(f.get("path", "?") for f in test_files)) or "none"
        return RunTestsResult(
            executed=False,
            error=(
                "no pytest-discoverable test files — backend tests must be Python "
                f"files named test_*.py (got: {got})"
            ),
            not_run_cause="no pytest-discoverable test files",
            test_file_count=len(test_files),
            source_file_count=len(source_files),
            # #665: nothing collectable exists — same own-artifact verdict as
            # the empty case (this is the pre-emptive form of pytest exit 5).
            suite_broken=True,
        )

    if importlib.util.find_spec("pytest") is None:
        # #3921: `python -m pytest` with no pytest exits 1, the code of a suite that ran
        # and failed. The words "not found" are what classify this as missing tooling.
        return RunTestsResult(
            executed=False,
            error="pytest not found for this interpreter, so the suite was not run",
            test_file_count=len(test_files),
            source_file_count=len(source_files),
        )

    workspace = tempfile.mkdtemp(prefix="qa_run_")
    try:
        all_files = source_files + test_files
        _materialize_files(workspace, all_files)

        env = {**os.environ, "PYTHONPATH": _source_dir_pythonpath(workspace, source_files)}
        run = await run_bounded(
            [
                sys.executable,
                "-m",
                "pytest",
                *_FRAMEWORK_CONFIG,
                f"--rootdir={workspace}",
                ".",
                "--tb=short",
                "-q",
            ],
            cwd=workspace,
            env=env,
            timeout=timeout_seconds,
        )
        if run.timed_out:
            return RunTestsResult(
                executed=False,
                error=f"pytest timed out after {timeout_seconds}s",
                test_file_count=len(test_files),
                source_file_count=len(source_files),
            )

        stdout = run.stdout.decode(errors="replace")[:_STDOUT_LIMIT]
        stderr = run.stderr.decode(errors="replace")[:_STDOUT_LIMIT]

        exit_code = run.returncode or 0
        failure_rows = parse_pytest_failure_rows(stdout, [f["path"] for f in test_files])
        return RunTestsResult(
            executed=True,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            test_file_count=len(test_files),
            source_file_count=len(source_files),
            runner="pytest",
            test_failures=tuple(failure_rows),
            suite_defects=tuple(suite_defects(failure_rows, source_files, "pytest")),
            # pytest speaks suite-health through exit codes: 2/5 = the suite
            # itself is broken; 1 = it ran and judged the subject; 3/4 stay
            # ambiguous (the pf-35 exit-4 lesson — app-import failures surface
            # there too).
            suite_broken={2: True, 5: True, 1: False, 0: False}.get(exit_code),
        )

    except Exception as exc:
        logger.warning("Test runner error: %s", exc, exc_info=True)
        return RunTestsResult(
            executed=False,
            error=str(exc),
            not_run_cause=f"test run raised {type(exc).__name__}",
            test_file_count=len(test_files),
            source_file_count=len(source_files),
        )
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


async def run_node_tests(
    source_files: list[dict[str, str]],
    test_files: list[dict[str, str]],
    timeout_seconds: int = 60,
) -> RunTestsResult:
    """Run vitest in a Node workspace (D6).

    Materializes files, discovers the ``package.json`` dir (#303 — don't assume a
    fixed ``frontend/``), then runs ``npm install`` and ``npx vitest run`` there.

    Returns a ``RunTestsResult`` — never raises.
    """
    if not test_files:
        # #665: zero suite = own-artifact verdict, same as the pytest runner.
        return RunTestsResult(
            executed=False,
            error="no test files provided",
            test_file_count=0,
            source_file_count=len(source_files),
            suite_broken=True,
        )

    workspace = tempfile.mkdtemp(prefix="qa_node_")
    try:
        all_files = source_files + test_files
        _materialize_files(workspace, all_files)

        # Discover where package.json actually is (#303) — don't assume a fixed dir.
        pkg_dir = _find_package_json_dir(all_files)
        if pkg_dir is None:
            return RunTestsResult(
                executed=False,
                error="No package.json found — cannot run vitest",
                test_file_count=len(test_files),
                source_file_count=len(source_files),
            )
        cwd = os.path.join(workspace, pkg_dir) if pkg_dir else workspace

        # npm install
        try:
            install = await run_bounded(
                ["npm", "install", "--no-audit", "--no-fund"], cwd=cwd, timeout=timeout_seconds
            )
            if install.timed_out:
                return RunTestsResult(
                    executed=False,
                    error=f"npm install timed out after {timeout_seconds}s",
                    test_file_count=len(test_files),
                    source_file_count=len(source_files),
                )

            if install.returncode != 0:
                return RunTestsResult(
                    executed=False,
                    error="npm install failed (dependency resolution error)",
                    test_file_count=len(test_files),
                    source_file_count=len(source_files),
                )
        except FileNotFoundError:
            return RunTestsResult(
                executed=False,
                error="npm not found — Node.js is not installed",
                test_file_count=len(test_files),
                source_file_count=len(source_files),
            )

        # npx vitest run. The JSON reporter writes the machine report to a file while
        # verbose keeps stdout human-shaped — the suite-health markers (#626) and the
        # report readers both stay fed. A missing/unwritable report degrades to
        # test_failures=() (SIP-0104 P5: observation is additive, never load-bearing).
        report_path = os.path.join(cwd, _VITEST_REPORT_FILENAME)
        try:
            run = await run_bounded(
                [
                    "npx",
                    "vitest",
                    "run",
                    "--reporter=verbose",
                    "--reporter=json",
                    f"--outputFile.json={report_path}",
                ],
                cwd=cwd,
                timeout=timeout_seconds,
            )
        except FileNotFoundError:
            return RunTestsResult(
                executed=False,
                error="npx not found — Node.js is not installed",
                test_file_count=len(test_files),
                source_file_count=len(source_files),
            )

        if run.timed_out:
            return RunTestsResult(
                executed=False,
                error=f"vitest timed out after {timeout_seconds}s",
                test_file_count=len(test_files),
                source_file_count=len(source_files),
            )

        stdout = run.stdout.decode(errors="replace")[:_STDOUT_LIMIT]
        stderr = run.stderr.decode(errors="replace")[:_STDOUT_LIMIT]

        report = _read_vitest_report(report_path)
        # #1123: the JSON report is the machine report; when it was not written (a
        # reporter crash, a disk error) the text still names every failed case, and a
        # repair brief with no case list re-authors the whole file.
        handed_in = [f["path"] for f in test_files]
        failure_rows = (
            parse_vitest_failure_rows(report, cwd, handed_in)
            if report
            else parse_vitest_failure_text(stdout)
        )
        uncollected = uncollected_test_files(report, cwd, handed_in) if report else []
        if uncollected:
            logger.warning(
                "vitest collected no suite for %d handed-in test file(s): %s — these "
                "verify nothing while the collected suites read green",
                len(uncollected),
                ", ".join(uncollected),
            )

        exit_code = run.returncode or 0
        return RunTestsResult(
            executed=True,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            test_file_count=len(test_files),
            source_file_count=len(source_files),
            runner="vitest",
            # vitest cannot speak suite-health through exit codes (everything
            # is 1) — classify from output signatures instead (#626; pf-53's
            # "No test suite found" routed repairs to dev for a defect in the
            # qa role's own file).
            suite_broken=_vitest_suite_broken(exit_code, stdout, stderr),
            test_failures=tuple(failure_rows),
            # #1270: the vitest side never computed these, so a suite that died at its
            # own call site routed to the dev chain — which the ownership veto then
            # forbade from touching the file (1.7.1 React roll 4, R2 falsified).
            suite_defects=tuple(suite_defects(failure_rows, source_files, "vitest")),
            uncollected_test_files=tuple(uncollected),
            # #1784: vitest prints the summary on stdout and each error's block on stderr.
            unhandled_errors=tuple(parse_vitest_unhandled_errors(f"{stdout}\n{stderr}")),
        )

    except Exception as exc:
        logger.warning("Node test runner error: %s", exc, exc_info=True)
        return RunTestsResult(
            executed=False,
            error=str(exc),
            not_run_cause=f"test run raised {type(exc).__name__}",
            test_file_count=len(test_files),
            source_file_count=len(source_files),
        )
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


@dataclass(frozen=True)
class BuildCheckResult:
    """Outcome of a deliverable build/boot check (#276).

    ``ran`` is False when the check was skipped (no build script, no npm, or no
    frontend source) — a skip is not a failure. ``ok`` is True only when the
    check actually ran and succeeded.
    """

    ran: bool
    ok: bool = False
    exit_code: int = -1
    error: str = ""
    stderr: str = ""

    @property
    def failed(self) -> bool:
        """True only when the check ran and did not succeed (skips are not failures)."""
        return self.ran and not self.ok


async def run_frontend_build(
    source_files: list[dict[str, str]],
    target_dir: str | None = "frontend",
    timeout_seconds: int = 120,
) -> BuildCheckResult:
    """Verify the frontend actually builds (#276).

    Materializes the frontend source, ``npm install``s, then runs the package's
    ``build`` script (falling back to ``npx vite build``). Catches deliverables
    that pass vitest unit tests but cannot build — e.g. a Vite app missing its
    root ``index.html`` (observed in cyc_2f415e43f9cf: ``vite build`` failed
    immediately, yet the run shipped green).

    Skips (``ran=False``) when there is no frontend source at all, or Node is
    unavailable — a skip is never a failure. But frontend source present with no
    discoverable ``package.json`` is a BLOCKING failure (#303) — a frontend that
    can't build is broken, not absent. Never raises.
    """
    frontend_source = (
        [rec for rec in source_files if rec["path"].startswith(f"{target_dir}/")]
        if target_dir
        else source_files
    )
    if not frontend_source:
        return BuildCheckResult(ran=False, error="no frontend source")

    workspace = tempfile.mkdtemp(prefix="qa_build_")
    try:
        _materialize_files(workspace, frontend_source)
        # Discover the package.json dir (#303) — don't assume target_dir/package.json.
        pkg_dir = _find_package_json_dir(frontend_source)
        if pkg_dir is None:
            # Frontend source exists (checked above) but no package.json anywhere:
            # the deliverable can't build — a real failure, not a benign skip (#303).
            return BuildCheckResult(
                ran=True,
                ok=False,
                exit_code=1,
                error="frontend source present but no package.json found — cannot build",
            )
        cwd = os.path.join(workspace, pkg_dir) if pkg_dir else workspace
        pkg_path = os.path.join(cwd, "package.json")

        # Prefer the package's own build script; fall back to vite build.
        import json

        try:
            scripts = json.loads(open(pkg_path, encoding="utf-8").read()).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        build_cmd = ["npm", "run", "build"] if "build" in scripts else ["npx", "vite", "build"]

        try:
            install = await run_bounded(
                ["npm", "install", "--no-audit", "--no-fund"], cwd=cwd, timeout=timeout_seconds
            )
            if install.timed_out:
                return BuildCheckResult(
                    ran=False, error=f"npm install timed out after {timeout_seconds}s"
                )
            if install.returncode != 0:
                return BuildCheckResult(
                    ran=False,
                    error="npm install failed (dependency resolution) — cannot assess build",
                    stderr=install.stderr.decode(errors="replace")[:_STDOUT_LIMIT],
                )
        except FileNotFoundError:
            return BuildCheckResult(ran=False, error="npm not found — Node.js not installed")

        try:
            run = await run_bounded(build_cmd, cwd=cwd, timeout=timeout_seconds)
        except FileNotFoundError:
            return BuildCheckResult(
                ran=False, error=f"{build_cmd[0]} not found — Node.js not installed"
            )
        if run.timed_out:
            return BuildCheckResult(ran=False, error=f"build timed out after {timeout_seconds}s")

        exit_code = run.returncode or 0
        return BuildCheckResult(
            ran=True,
            ok=exit_code == 0,
            exit_code=exit_code,
            stderr=run.stderr.decode(errors="replace")[:_STDOUT_LIMIT],
            error="" if exit_code == 0 else f"frontend build failed (exit {exit_code})",
        )
    except Exception as exc:  # never raise — a runner error is a skip, not a failure
        logger.warning("Frontend build check error: %s", exc, exc_info=True)
        return BuildCheckResult(ran=False, error=str(exc))
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


# Subprocess driver for run_backend_import_check (#276). Byte-compiling is not
# enough — the canonical bug (``backend/main.py`` using ``BaseModel`` without
# importing it) is a NameError that only surfaces when the module *body runs* —
# so this executes each delivered module via ``exec_module`` and writes, to the
# path in argv[1], a JSON verdict of which modules failed. A ModuleNotFoundError
# whose missing top-level module is not itself a delivered module is recorded as
# a dependency gap (the runner lacks the dep), not a deliverable failure, so a
# missing third-party never produces a false red. Output goes to a file, not
# stdout, so a module that prints on import can't corrupt the verdict.
_BACKEND_IMPORT_DRIVER = r"""
import importlib as _il, importlib.util as _u, json as _json, pathlib as _pl, sys as _sys

_out = _sys.argv[1]
_root = _pl.Path(".").resolve()
_delivered = {}
for _p in _root.rglob("*.py"):
    if "__pycache__" in _p.parts:
        continue
    _name = _p.name
    if _name.startswith("test_") or _name.endswith("_test.py") or _name == "conftest.py":
        continue
    _delivered[str(_p.relative_to(_root))] = _p
_stems = {_p.stem for _p in _delivered.values()}


def _qualified(_path):
    # #469: a module inside a package must be imported by its package-
    # qualified name — executing backend/main.py under a fake top-level
    # name breaks its relative imports ("no known parent package") and
    # false-reds correct code (attempt 3.12: pytest passed 4/4 three
    # times while this check failed the run). Returns
    # (module_name, package_base) or None for top-level files.
    if not (_path.parent / "__init__.py").exists():
        return None
    _parts = [] if _path.name == "__init__.py" else [_path.stem]
    _dir = _path.parent
    while (_dir / "__init__.py").exists() and _dir != _root:
        _parts.insert(0, _dir.name)
        _dir = _dir.parent
    if not _parts:
        return None
    return ".".join(_parts), str(_dir)


_failures, _assessed, _skipped = [], 0, []
for _rel, _path in sorted(_delivered.items()):
    _qual = _qualified(_path)
    try:
        if _qual is not None:
            _mod_name, _base = _qual
            if _base not in _sys.path:
                _sys.path.insert(0, _base)
            _il.import_module(_mod_name)
        else:
            _spec = _u.spec_from_file_location(
                "_qa_imp_" + _rel.replace("/", "_")[:-3], str(_path)
            )
            if _spec is None or _spec.loader is None:
                continue
            _mod = _u.module_from_spec(_spec)
            _spec.loader.exec_module(_mod)
        _assessed += 1
    except ModuleNotFoundError as _e:
        _missing = (getattr(_e, "name", "") or "").split(".")[0]
        if _missing and _missing in _stems:
            _failures.append({"module": _rel, "error": "ModuleNotFoundError: " + str(_e)})
        else:
            _skipped.append(_missing or _rel)
    except Exception as _e:
        _failures.append({"module": _rel, "error": type(_e).__name__ + ": " + str(_e)})

with open(_out, "w", encoding="utf-8") as _fh:
    _json.dump({"failures": _failures, "assessed": _assessed, "skipped_deps": sorted(set(_skipped))}, _fh)
"""


async def run_backend_import_check(
    source_files: list[dict[str, str]],
    timeout_seconds: int = 60,
) -> BuildCheckResult:
    """Verify the delivered backend actually imports (#276).

    Executes each delivered backend Python module (everything not under
    ``frontend/``) in a subprocess, using the same ``PYTHONPATH`` model as the
    generated tests so sibling imports resolve. The canonical bug — a
    ``backend/main.py`` that references ``BaseModel`` without importing it —
    passes the (stubbed) generated suite but raises ``NameError`` here, exactly
    the ``cyc_2f415e43f9cf`` false-green. Complements ``compute_missing_required_files``
    (#291), which checks a required file is *present*; this checks it *runs*.

    A *skip* (``ran=False``) never fails: no backend Python source, a runner
    crash or timeout, or import failures that are only missing third-party
    dependencies not installed in the runner (not the deliverable's fault). A
    module that raises anything else — ``NameError``, ``SyntaxError``,
    ``ImportError`` of a delivered sibling — is a BLOCKING failure: a backend
    that can't import is broken, not absent. Never raises.
    """
    backend_py = [
        rec
        for rec in source_files
        if rec["path"].endswith(".py") and not rec["path"].startswith("frontend/")
    ]
    if not backend_py:
        return BuildCheckResult(ran=False, error="no backend Python source")

    workspace = tempfile.mkdtemp(prefix="qa_import_")
    try:
        _materialize_files(workspace, backend_py)
        outfile = os.path.join(workspace, "__qa_import_result.json")
        env = {**os.environ, "PYTHONPATH": _source_dir_pythonpath(workspace, backend_py)}
        try:
            run = await run_bounded(
                [sys.executable, "-c", _BACKEND_IMPORT_DRIVER, outfile],
                cwd=workspace,
                env=env,
                timeout=timeout_seconds,
            )
        except FileNotFoundError:
            return BuildCheckResult(ran=False, error="python interpreter not found")
        if run.timed_out:
            return BuildCheckResult(
                ran=False, error=f"backend import check timed out after {timeout_seconds}s"
            )

        import json

        try:
            with open(outfile, encoding="utf-8") as fh:
                report = json.load(fh)
        except (OSError, ValueError):
            # Driver never wrote a verdict (hard crash / segfault / sys.exit on
            # import): can't assess, so skip rather than fabricate a failure.
            logger.warning(
                "backend import check produced no result; stderr: %s",
                run.stderr.decode(errors="replace")[:500],
            )
            return BuildCheckResult(ran=False, error="backend import check produced no result")

        failures = report.get("failures", [])
        if failures:
            first = failures[0]
            return BuildCheckResult(
                ran=True,
                ok=False,
                exit_code=1,
                error=f"backend module {first['module']} failed to import: {first['error']}",
                stderr="\n".join(f"{f['module']}: {f['error']}" for f in failures)[:_STDOUT_LIMIT],
            )
        if not report.get("assessed"):
            skipped = ", ".join(report.get("skipped_deps", [])) or "unknown"
            return BuildCheckResult(
                ran=False, error=f"backend deps unavailable — cannot assess ({skipped})"
            )
        return BuildCheckResult(ran=True, ok=True, exit_code=0)
    except Exception as exc:  # never raise — a runner error is a skip, not a failure
        logger.warning("Backend import check error: %s", exc, exc_info=True)
        return BuildCheckResult(ran=False, error=str(exc))
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


#: Where run_node_tests asks vitest's JSON reporter to write the machine report.
_VITEST_REPORT_FILENAME = ".vitest_report.json"


def failing_test_identities(test_failures) -> tuple[str, ...]:
    """Stable identities for the tests that failed — ``file::title``, sorted and deduped.

    **Identity only: no messages, no line numbers.** The correction signature's standing
    rule is that evidence text never alters identity, so a re-described identical failure
    still reads as a repeat. A suite-level row (the file died before any test ran) has no
    title and is identified by its file alone — a distinct and correct identity, since the
    whole file is what failed.
    """
    identities = set()
    for row in test_failures or ():
        if not isinstance(row, dict):
            continue
        file = str(row.get("file") or "")
        title = str(row.get("title") or "")
        if not file and not title:
            continue
        identities.add(f"{file}::{title}" if title else file)
    return tuple(sorted(identities))


def failed_tests_pass_row(
    result: RunTestsResult, *, qa_owned: Callable[[str], bool] | None = None
) -> dict:
    """The ``tests_pass`` check row for a failing run.

    One builder because there are two call sites (first pass and retest) that must not
    drift: #626 added ``runner``/``suite_broken`` to both by hand, and the next field
    added to only one of them is a silent, per-path behavior difference. Two seams, one
    fact — the class of bug this repo has paid for more than once.

    ``qa_owned`` is the stack's own test-namespace predicate (``is_qa_test_path_for_stack``
    bound to the cycle's stack): the runner knows which frame raised, the stack knows who
    owns the file, and the row carries both so the locus classifier reads a fact, never an
    opinion (#1130). Without a predicate no defect is stamped qa-owned — the conservative
    direction, as the test-gaming guard requires.
    """
    return {
        "check": "tests_pass",
        "executed": result.executed,
        "exit_code": result.exit_code,
        "tests_passed": result.tests_passed,
        "passed": False,
        # #626: runner identity + the runner-neutral suite-health verdict, so locus
        # routing stops reading pytest exit semantics into vitest failures.
        "runner": result.runner,
        "suite_broken": result.suite_broken,
        # #878 (full): WHICH tests failed, so two different suite failures stop
        # collapsing into one aggregate signature. Empty when the runner's report could
        # not be parsed — the signature then falls back byte-identically to the
        # aggregate form.
        "failing_tests": failing_test_identities(result.test_failures),
        # #1130: the failures the suite raised in its own frame, each stamped with whether
        # the stack says the file is the qa role's — the routing signal for a qa-owned
        # defect in a free-authored suite.
        "suite_defects": [
            {**defect, "qa_owned": bool(qa_owned and qa_owned(str(defect.get("file", ""))))}
            for defect in result.suite_defects
        ],
        # #1123: WHICH cases failed and what the runner said about each — the repair brief
        # names them and forbids touching the rest; a brief with no list re-authored the
        # whole file (1.6.6 React roll 6, two failing cases of four). Bounded: identity
        # plus the first message, so a hundred-case red cannot flood the row.
        "failing_cases": failing_cases(result.test_failures),
        # #1784: a runtime error the test run caught outside any assertion rides the
        # row's ``app_traceback``, the field #687 hoists into the evidence the analyzer
        # reads and #788 renders into the repair prompt. The failing case above shows only
        # the timeout it caused.
        **(
            {"app_traceback": "\n\n".join(result.unhandled_errors)}
            if result.unhandled_errors
            else {}
        ),
    }


_FAILING_CASES_LIMIT = 40
_FAILING_CASE_MESSAGE_LIMIT = 300


def failing_cases(test_failures) -> list[dict]:
    """``[{file, title, line, failing_line, message}]`` for the repair brief, in report order,
    bounded.

    ``failing_line`` is where the case failed in its own file: the innermost frame the
    failure's stack has there (1.8.2 item 6). vitest's ``line`` is where the test is
    DECLARED (its ``location``), so the brief pointed a repair at the ``it(`` line while the
    assertion that failed sat several lines below: 1.8.1's qa repairs edited line 211 of a
    suite failing at 217, and 125–127 of one failing at 130, and failed again at the same
    line. pytest's ``line`` is already the failing line in the test body.
    """
    cases: list[dict] = []
    for row in test_failures or ():
        if not isinstance(row, dict) or not (row.get("file") or row.get("title")):
            continue
        messages = row.get("messages") or []
        file = str(row.get("file") or "")
        own_frames = [
            f.get("line")
            for f in row.get("frames") or []
            if isinstance(f, dict) and f.get("file") == file
        ]
        cases.append(
            {
                "file": file,
                "title": str(row.get("title") or ""),
                "line": row.get("line"),
                "failing_line": own_frames[-1] if own_frames else row.get("line"),
                "message": str(messages[0] if messages else "")[:_FAILING_CASE_MESSAGE_LIMIT],
            }
        )
        if len(cases) >= _FAILING_CASES_LIMIT:
            break
    return cases


#: A V8 stack frame as vitest reports it: ``    at [<fn> (]<file>:<line>:<col>[)]``.
#: The bare form (no function name) is what a top-level ``await`` in a test body produces,
#: which is where roll 4's three failures were raised.
_JS_STACK_FRAME = re.compile(
    r"^\s+at (?:.*?\()?(?P<file>[^\s()]+?):(?P<line>\d+):(?P<col>\d+)\)?$", re.M
)
#: ``TypeError: <message>`` on the first line of a V8 stack.
_JS_EXCEPTION = re.compile(r"^(?P<exc>[A-Za-z_$][\w$]*(?:Error|Exception))(?::|$)")


def js_exception_and_frames(
    message: str, workspace_root: str, handed_in: list[str]
) -> tuple[str, list[dict]]:
    """The exception class and traceback frames a V8 stack carries (#1270).

    vitest's JSON report gives ``failureMessages`` — the error's own ``stack`` — and no
    structured frames, so the rows the routing seam reads had neither an exception class
    nor a raising frame and could not be classified at all. Returned **outermost first**,
    matching the pytest rows' convention, so ``frames[-1]`` is where the exception was
    raised in both languages and one classifier reads both.

    Paths are made workspace-relative; a ``file://`` frame inside ``node_modules`` is the
    framework's own and is dropped, because a frame the application did not write says
    nothing about who owns the failure.
    """
    root = workspace_root.rstrip("/") + "/"
    first = message.strip().splitlines()[0] if message.strip() else ""
    exception_match = _JS_EXCEPTION.match(first)
    frames: list[dict] = []
    for match in _JS_STACK_FRAME.finditer(message):
        raw = match.group("file")
        if raw.startswith("file://") or "/node_modules/" in raw:
            continue
        rel = raw[len(root) :] if raw.startswith(root) else raw
        frames.append(
            {
                "file": _resolve_reported_path(rel, handed_in),
                "line": int(match.group("line")),
                "func": "",
            }
        )
    frames.reverse()
    return (exception_match.group("exc") if exception_match else ""), frames


def parse_vitest_failure_rows(
    report: dict, workspace_root: str, handed_in: list[str]
) -> list[dict]:
    """Per-failure observation rows from a vitest JSON report (SIP-0104 P5).

    One row per failed test — ``{file, title, messages, line, suite_level}`` with
    ``file`` workspace-relative — plus one ``suite_level`` row per suite that died
    before any test ran (unresolved import / transform crash). Pure, so the evidence
    pipeline's corpus runs against synthesized and captured reports alike.

    ``exception`` and ``frames`` ride the row too (#1270), read off the stack in
    ``failureMessages``: without them a vitest failure could not be classified as the
    suite's own, whatever it raised.
    """
    # deferred (cycle): capabilities.handlers.scaffold_execution loads this module
    from squadops.capabilities.handlers.scaffold_execution import _VITEST_STATUS_FAILED

    root = workspace_root.rstrip("/") + "/"
    rows: list[dict] = []
    for suite in report.get("testResults", ()):
        name = str(suite.get("name", ""))
        rel = _resolve_reported_path(
            name[len(root) :] if name.startswith(root) else name, handed_in
        )
        results = suite.get("assertionResults") or []
        if suite.get("status") == _VITEST_STATUS_FAILED and not results:
            rows.append(
                {
                    "file": rel,
                    "title": "",
                    "messages": [str(suite.get("message", ""))[:2000]],
                    "line": None,
                    "suite_level": True,
                }
            )
            continue
        for result in results:
            if result.get("status") != _VITEST_STATUS_FAILED:
                continue
            location = result.get("location") or {}
            messages = [str(m)[:2000] for m in (result.get("failureMessages") or [])]
            exception, frames = js_exception_and_frames(
                messages[0] if messages else "", workspace_root, handed_in
            )
            rows.append(
                {
                    "file": rel,
                    "title": str(result.get("title", "")),
                    "messages": messages,
                    "line": location.get("line"),
                    "suite_level": False,
                    "exception": exception,
                    "frames": frames,
                }
            )
    return rows


# --- pytest's ``-q --tb=short`` text is its machine report (#1130) -------------------
#
# pytest ships no JSON reporter; its short-traceback text is stable and is what every
# stored ``test_report.md`` carries, so the parser reads the same bytes live and in replay.
# Vocabulary of that format: a failure section opens with ``____ <test name> ____`` (or
# ``____ ERROR collecting <path> ____``), lists traceback frames as ``<path>:<line>: in
# <function>`` outermost first, then the exception as ``E   <Type>: <message>`` (or
# ``E   assert …`` under assertion rewriting), and the run closes with a ``short test
# summary info`` block of ``FAILED <path>::<test> - <message>`` / ``ERROR <path>`` lines.
_PYTEST_SECTION = re.compile(r"^_{3,} (?P<title>.+?) _{3,}$")
_PYTEST_COLLECTING = re.compile(r"^ERROR collecting (?P<file>\S+)$")
_PYTEST_FRAME = re.compile(r"^(?P<file>[^\s:]+?\.py):(?P<line>\d+): in (?P<func>\S+)$")
_PYTEST_E_LINE = re.compile(r"^E\s{2,}(?P<text>.*)$")
_PYTEST_SUMMARY = re.compile(
    r"^(?:FAILED|ERROR) (?P<file>[^\s:]+?\.py)(?:::(?P<title>\S+))?(?: - .*)?$"
)
_PYTEST_BLOCK_EDGE = re.compile(r"^(?:={3,}|!{3,}) ")
_PYTEST_EXCEPTION = re.compile(r"^(?P<exc>[A-Za-z_][\w.]*)(?::\s?(?P<msg>.*))?$")
_ASSERTION_ERROR = "AssertionError"

# The exception classes a suite can raise in its own frame that no application defect can
# produce (#1130). A NameError is resolved in the test module's namespace; an
# argument-binding TypeError is raised while binding the call's arguments, before the
# callee's body runs. Everything else — KeyError on a response body, AttributeError on a
# parsed payload, ImportError of a name the app should export — can be the application's
# doing and stays ambiguous, which the test-gaming guard routes toward the dev chain.
_SUITE_OWN_EXCEPTIONS = frozenset({"NameError"})
_ARGUMENT_BINDING_ERROR = re.compile(
    r"^(?P<callee>[\w.]+)\(\) (?:"
    r"got an unexpected keyword argument"
    r"|got multiple values for (?:keyword )?argument"
    r"|missing \d+ required (?:positional|keyword-only) arguments?"
    r"|takes (?:no|(?:at most |exactly |from \d+ to )?\d+) (?:positional )?arguments?"
    r")"
)
_SUITE_DEFECT_MESSAGE_LIMIT = 500


def _resolve_reported_path(printed: str, handed_in: list[str]) -> str:
    """The handed-in test path a runner's reported path names, or the reported path.

    Both runners report below the workspace root and neither says so. pytest prints
    relative to its rootdir, which an emitted ``backend/pytest.ini`` moves down: the 1.6.6
    rolls printed ``tests/test_runs.py`` for the artifact ``backend/tests/test_runs.py``.
    vitest runs in the package directory, so the React stack's whole frontend suite comes
    back as ``src/__tests__/runs.test.jsx`` for ``frontend/src/__tests__/runs.test.jsx``
    (#1270) — and only the pytest side ever resolved it, which cost two things at once:
    every collected React frontend suite was reported ``NOT COLLECTED (these ran
    nothing)`` into the analyzer's evidence, and a row whose path does not match the
    handed-in artifact cannot be attributed to the role that authored it, so the own-frame
    classification this resolver feeds would have found roll 4's defect and still routed
    it to the dev chain.
    """
    norm = printed.lstrip("./")
    for path in handed_in:
        if path == norm or path.endswith("/" + norm):
            return path
    return norm


def parse_pytest_failure_rows(stdout: str, handed_in: list[str]) -> list[dict]:
    """Per-failure observation rows from pytest's ``-q --tb=short`` output (#1130).

    The vitest row shape — ``{file, title, messages, line, suite_level}`` — plus
    ``exception`` (the class name; ``AssertionError`` for a rewritten ``assert``) and
    ``frames`` (``[{file, line, func}]``, outermost first, so ``frames[-1]`` is where the
    exception was raised). ``file`` is the handed-in path when the printed one resolves to
    it. A collection error is one ``suite_level`` row for the file. Pure; returns ``[]``
    for output with no failure section.
    """
    sections: list[dict] = []
    current: dict | None = None
    summary: dict[str, str] = {}
    for raw in stdout.splitlines():
        line = raw.rstrip()
        header = _PYTEST_SECTION.match(line)
        if header:
            title = header.group("title")
            collecting = _PYTEST_COLLECTING.match(title)
            current = {
                "title": "" if collecting else title,
                "collect_file": collecting.group("file") if collecting else None,
                "frames": [],
                "e_lines": [],
            }
            sections.append(current)
            continue
        if _PYTEST_BLOCK_EDGE.match(line):
            current = None
        summary_line = _PYTEST_SUMMARY.match(line)
        if summary_line and current is None:
            summary[summary_line.group("title") or ""] = summary_line.group("file")
            continue
        if current is None:
            continue
        frame = _PYTEST_FRAME.match(line)
        if frame:
            current["frames"].append(
                {
                    "file": _resolve_reported_path(frame.group("file"), handed_in),
                    "line": int(frame.group("line")),
                    "func": frame.group("func"),
                }
            )
            continue
        e_line = _PYTEST_E_LINE.match(line)
        if e_line:
            current["e_lines"].append(e_line.group("text"))

    rows: list[dict] = []
    for section in sections:
        frames = section["frames"]
        title = section["title"]
        own = next((f for f in frames if f["func"] == title), frames[0] if frames else None)
        if section["collect_file"]:
            file = _resolve_reported_path(section["collect_file"], handed_in)
            line_no = None
        else:
            file = (own or {}).get("file") or summary.get(title, "")
            line_no = (own or {}).get("line")
        exception, messages = _exception_from_e_lines(section["e_lines"])
        rows.append(
            {
                "file": file,
                "title": title,
                "messages": [m[:2000] for m in messages],
                "line": line_no,
                "suite_level": section["collect_file"] is not None,
                "exception": exception,
                "frames": frames,
            }
        )
    return rows


def _exception_from_e_lines(e_lines: list[str]) -> tuple[str, list[str]]:
    """``(exception class, messages)`` from a section's ``E`` lines."""
    if not e_lines:
        return "", []
    first = e_lines[0]
    if first.startswith("assert ") or first == "assert":
        return _ASSERTION_ERROR, e_lines
    match = _PYTEST_EXCEPTION.match(first)
    if match and (match.group("msg") is not None or first.endswith(("Error", "Exception"))):
        return match.group("exc"), e_lines
    return "", e_lines


def _callee_defined_in(callee: str, source_files: list[dict[str, str]]) -> bool:
    """True when the application's own sources define the callee an argument-binding
    error names (``create_run`` or ``RunStore.add``) — then the mismatch may be the
    app's signature drifting from its declaration, and the failure stays ambiguous."""
    parts = callee.split(".")
    func = re.compile(rf"^\s*(?:async\s+)?def {re.escape(parts[-1])}\(", re.M)
    cls = re.compile(rf"^\s*class {re.escape(parts[-2])}\b", re.M) if len(parts) > 1 else None
    for rec in source_files:
        if not str(rec.get("path", "")).endswith(".py"):
            continue
        content = str(rec.get("content", ""))
        if func.search(content) or (cls is not None and cls.search(content)):
            return True
    return False


#: The application file suffixes a JavaScript/TypeScript app is written in.
_JS_SOURCE_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")


def _js_name_defined_in(name: str, source_files: list[dict[str, str]], *, callable_: bool) -> bool:
    """True when the application's own JS/TS sources define ``name``.

    The counterpart of ``_callee_defined_in``: it is what keeps a real application defect
    on the dev chain. ``store.addParticipant is not a function`` and ``userEvent.click is
    not a function`` are the same JavaScript shape, and only one of them is the suite's
    doing — the difference is whether the application knows the name at all.

    ``callable_`` asks for a *function-valued* definition, because a JSX attribute is not
    one: the roll-4 views are full of ``type="text"``, and a definition test that accepted
    it would have read ``userEvent.type is not a function`` as the application's defect
    and left the misrouting this fixes exactly where it was.
    """
    escaped = re.escape(name)
    if callable_:
        patterns = (
            rf"\bfunction\s+{escaped}\s*\(",
            rf"\b{escaped}\s*[:=]\s*(?:async\s+)?(?:function\b|\(|[\w$]+\s*=>)",
            rf"^\s*(?:async\s+)?{escaped}\s*\([^)]*\)\s*\{{",
        )
    else:
        patterns = (rf"\b{escaped}\s*[:=]", rf"\.{escaped}\b")
    compiled = [re.compile(pattern, re.M) for pattern in patterns]
    for rec in source_files:
        if not str(rec.get("path", "")).endswith(_JS_SOURCE_SUFFIXES):
            continue
        content = str(rec.get("content", ""))
        if any(pattern.search(content) for pattern in compiled):
            return True
    return False


@dataclass(frozen=True)
class OwnFrameShape:
    """One exception shape a suite can raise in its own frame, and what makes it ambiguous.

    ``message`` must capture a ``name`` group when ``ambiguous_when_app_defines`` is set:
    the name the suite reached for, which the application defining would make the failure
    the application's. ``message`` of ``None`` means the exception class alone qualifies —
    an identifier that does not resolve in the test module's own namespace is the test's
    by construction, in either language.
    """

    exception: str
    message: re.Pattern[str] | None = None
    #: ``None`` = never ambiguous; otherwise a key of ``_APP_DEFINES`` — the kind of
    #: definition whose presence in the application's sources makes the failure the
    #: application's rather than the suite's.
    ambiguous_when_app_defines: str | None = None


#: What each runner's language lets a suite raise in its own frame (#1130, #1270).
#:
#: **Per runner, because the shapes are the language's, not the loop's.** The original
#: table was pytest's alone — ``NameError`` and the argument-binding ``TypeError`` — and
#: 1.7.1 React roll 4 put a vitest ``TypeError: default.click is not a function`` through
#: it: the suite imported ``userEvent`` from the wrong package and died at its own call
#: site, the row matched neither branch, and two dev repairs were spent on a file the dev
#: role was forbidden by the ownership veto to touch (R2, falsified). The routing seam
#: stays runner-neutral: it consumes ``suite_defects``, which is where the language lives.
_OWN_FRAME_SHAPES: dict[str, tuple[OwnFrameShape, ...]] = {
    "pytest": (
        # A NameError is resolved in the test module's namespace; nothing the application
        # does can produce one there.
        OwnFrameShape(exception="NameError"),
        # Raised while binding the call's arguments, before the callee's body runs — the
        # 1.6.5 roll 3 shape, ``TestClient.delete() got an unexpected keyword argument``.
        OwnFrameShape(
            exception="TypeError",
            message=_ARGUMENT_BINDING_ERROR,
            ambiguous_when_app_defines="python_callable",
        ),
    ),
    "vitest": (
        # JavaScript's NameError.
        OwnFrameShape(
            exception="ReferenceError", message=re.compile(r"(?P<name>[\w$]+) is not defined")
        ),
        # Roll 4's shape. Vite mangles the object (``__vi_import_3__.default.click``), so
        # the method name is what survives into the message and what the guard reads.
        OwnFrameShape(
            exception="TypeError",
            message=re.compile(r"(?:^|[.\s])(?P<name>[\w$]+) is not a function"),
            ambiguous_when_app_defines="js_callable",
        ),
        # Kept guarded rather than excluded: a read of a property the application never
        # names is the suite's, and a read of one it does is the application returning
        # less than the suite was promised — which stays with the dev chain.
        OwnFrameShape(
            exception="TypeError",
            message=re.compile(
                r"Cannot read properties of undefined \(reading '(?P<name>[^']+)'\)"
            ),
            ambiguous_when_app_defines="js_member",
        ),
    ),
}


#: How to ask whether the application defines the name a suite reached for, per language.
_APP_DEFINES: dict[str, Callable[[str, list[dict[str, str]]], bool]] = {
    "python_callable": _callee_defined_in,
    "js_callable": lambda name, files: _js_name_defined_in(name, files, callable_=True),
    "js_member": lambda name, files: _js_name_defined_in(name, files, callable_=False),
}


def _matches_own_frame_shape(
    shape: OwnFrameShape, exception: str, message: str, source_files: list[dict[str, str]]
) -> bool:
    if exception != shape.exception:
        return False
    if shape.message is None:
        return True
    match = shape.message.search(message)
    if not match:
        return False
    if shape.ambiguous_when_app_defines is None:
        return True
    groups = match.groupdict()
    name = groups.get("name") or groups.get("callee") or ""
    return bool(name) and not _APP_DEFINES[shape.ambiguous_when_app_defines](name, source_files)


def suite_defects(rows: list[dict], source_files: list[dict[str, str]], runner: str) -> list[dict]:
    """The failures a suite raised in its own frame before any application code ran (#1130).

    A row qualifies when its innermost traceback frame is the failing file itself and the
    exception is one of the shapes ``runner``'s language declares (``_OWN_FRAME_SHAPES``)
    that the application cannot have caused. Each entry is ``{file, title, line,
    exception, message}``.

    ``runner`` is required rather than defaulted: a runner with no declaration produces no
    defects, and doing that silently is how the vitest side went unrouted for a whole line
    (#1270). It is named in the log instead.
    """
    shapes = _OWN_FRAME_SHAPES.get(runner)
    if shapes is None:
        logger.warning(
            "suite_defects: runner %r declares no own-frame shapes — every failure of its "
            "suites routes to the subject chain (#1270)",
            runner,
        )
        return []
    defects: list[dict] = []
    for row in rows:
        frames = row.get("frames") or []
        if not frames or not row.get("file"):
            continue
        innermost = frames[-1]
        if innermost.get("file") != row["file"]:
            continue
        exception = str(row.get("exception") or "")
        message = str((row.get("messages") or [""])[0])
        own = any(
            _matches_own_frame_shape(shape, exception, message.split(": ", 1)[-1], source_files)
            for shape in shapes
        )
        if own:
            defects.append(
                {
                    "file": row["file"],
                    "title": str(row.get("title") or ""),
                    "line": innermost.get("line"),
                    "exception": exception,
                    "message": message[:_SUITE_DEFECT_MESSAGE_LIMIT],
                }
            )
    return defects


#: vitest's summary lines: `` × <file> > <suite> > <title>`` followed by ``   → <message>``
#: (the ``✗`` glyph on older reporters). The same failure repeats in the ``FAIL`` detail
#: block; the summary is read once so two shapes cannot double-count a case.
_VITEST_TEXT_CASE = re.compile(
    r"^ [×✗] (?P<file>\S+) > (?P<title>.+?)(?: \d+ms)?\n\s+→ (?P<message>.+)$", re.M
)


#: #1784: the header vitest prints above each runtime error it caught outside a test's own
#: assertion. "Unhandled Errors" (plural) is the summary above them all and is not a block.
_VITEST_UNHANDLED_HEADER = re.compile(
    r"^⎯+ (?:Unhandled Rejection|Uncaught Exception|Unhandled Error) ⎯+\s*$"
)
#: A vitest stack frame, ``❯ <function> <path>:<line>:<col>`` (the function is optional).
_VITEST_FRAME = re.compile(r"^\s*❯ (?:\S+ )?(?P<loc>\S+:\d+:\d+)\s*$")
#: vitest's code frame under a stack frame: ``  118|  source`` and the caret line ``   |   ^``.
_VITEST_CODE_FRAME = re.compile(r"^\s+\d*\|")
_VITEST_UNHANDLED_NOTES = ("This error originated in", "The latest test that might've caused")
_VITEST_UNHANDLED_LIMIT = 3
_VITEST_UNHANDLED_CHARS = 1500
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def parse_vitest_unhandled_errors(output: str) -> list[str]:
    """Each runtime error vitest caught outside a failing test's assertion, as its own lines
    (#1784), at most three and identical ones once.

    A block keeps:
    - the error;
    - the first frame in project code, not ``node_modules``, with the source line vitest shows
      under it;
    - vitest's own note of the test that was running.

    Those name the defect. The framework frames under them do not. A view that throws in
    an event handler under jsdom leaves its test failing on a timeout, and this is the only
    place the cause is printed (1.9 React roll 4: ``form.datetime.value`` at
    ``CreateRunView.jsx:17``; roll 2: ``run.participants.length`` at ``RunDetail.jsx:118``).
    """
    lines = _ANSI.sub("", output or "").splitlines()
    blocks: list[str] = []
    seen: set[tuple[str, str]] = set()
    i = 0
    while i < len(lines) and len(blocks) < _VITEST_UNHANDLED_LIMIT:
        header = _VITEST_UNHANDLED_HEADER.match(lines[i])
        if header is None:
            i += 1
            continue
        kind = lines[i].strip("⎯ ").strip()
        j = i + 1
        body: list[str] = []
        while j < len(lines) and not lines[j].startswith("⎯"):
            body.append(lines[j])
            j += 1
        i = j
        error = next((line.strip() for line in body if line.strip()), "")
        kept, frame, in_frame = [], "", False
        for line in body:
            located = _VITEST_FRAME.match(line)
            if located:
                in_frame = not frame and "node_modules" not in located.group("loc")
                if in_frame:
                    frame = located.group("loc")
                    kept.append(line.rstrip())
                continue
            if in_frame and _VITEST_CODE_FRAME.match(line):
                kept.append(line.rstrip())
                continue
            in_frame = False
            if line.strip().startswith(_VITEST_UNHANDLED_NOTES):
                kept.append(line.strip())
        if not error or (error, frame) in seen:
            continue
        seen.add((error, frame))
        blocks.append("\n".join([f"{kind}: {error}", *kept])[:_VITEST_UNHANDLED_CHARS])
    return blocks


def parse_vitest_failure_text(stdout: str) -> list[dict]:
    """Per-failure rows from vitest's text output — the fallback when no JSON report was
    written, and the shape every stored ``test_report.md`` carries for replay (#1123).

    Same row shape as ``parse_vitest_failure_rows`` (``file, title, messages, line,
    suite_level``); ``line`` is unknown from the text. ``title`` keeps the ``suite > case``
    path vitest prints, which is what a repair brief needs to name the case.

    **No ``exception`` or ``frames`` (#1270), declared rather than silent.** vitest's
    summary lines carry the message and no stack, so a failure read from them cannot be
    attributed to the suite's own frame and routes to the subject chain as it always did.
    The stack is in the FAIL detail block on stderr; the JSON report is the live path and
    carries it structurally, so this fallback is left as the degraded reading it is."""
    return [
        {
            "file": m.group("file"),
            "title": m.group("title").strip(),
            "messages": [m.group("message").strip()[:2000]],
            "line": None,
            "suite_level": False,
        }
        for m in _VITEST_TEXT_CASE.finditer(stdout)
    ]


def _read_vitest_report(report_path: str) -> dict | None:
    import json

    try:
        with open(report_path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def collected_files(report: dict, workspace_root: str, handed_in: list[str]) -> set[str]:
    """Handed-in paths of every suite the runner actually collected.

    Resolved against the handed-in list rather than left package-relative: vitest runs in
    ``frontend/`` and every React suite came back unmatched, so ``uncollected_test_files``
    named a suite that had just run six tests (#1270).
    """
    root = workspace_root.rstrip("/") + "/"
    names = {str(suite.get("name", "")) for suite in report.get("testResults", ())}
    return {
        _resolve_reported_path(name[len(root) :] if name.startswith(root) else name, handed_in)
        for name in names
    }


def uncollected_test_files(report: dict, workspace_root: str, handed_in: list[str]) -> list[str]:
    """Handed-in runnable suites the runner never collected (SIP-0104, roll 1).

    Silent non-collection is the #884 class one step down: not "no test files found"
    but "this one was ignored", which every other signal reports as green because the
    files that DID collect passed.

    A helper module beside the tests is legitimately uncollected; a file the harness
    collects by suffix (``JS_SUITE_SUFFIXES`` — vitest's vocabulary, declared once) never
    is. Until #1131 this read a ``.ts``-only copy of that list, so an ignored
    ``*.test.jsx`` on the React stack was never named.
    """
    collected = collected_files(report, workspace_root, handed_in)
    return sorted(
        path for path in handed_in if path.endswith(JS_SUITE_SUFFIXES) and path not in collected
    )


_VITEST_SUITE_BROKEN_MARKERS = (
    "No test suite found",
    # #884: vitest's OTHER no-suite message — the include glob matched zero
    # files (suite emitted at an undiscoverable path). "No test suite found"
    # is a file that collects but contains no tests; missing either marker
    # sends a producing-role defect down the dev repair chain (roll 14
    # resume #4: a suite-placement failure became a dev rewrite of 7 app
    # files that shipped a compile break).
    "No test files found",
    "Failed to resolve import",
    "Failed to load",
    "Transform failed",
    "Cannot find module",
    "Error: Cannot find package",
    # #2534: a suite that renders a page, named `.test.ts`, runs in node, where the DOM it
    # needs does not exist. The page is not at fault; the suite is in the wrong environment.
    "ReferenceError: document is not defined",
    "ReferenceError: window is not defined",
)


def _vitest_suite_broken(exit_code: int, stdout: str, stderr: str) -> bool | None:
    """Runner-owned suite-health verdict for vitest (#626).

    True = the suite could not run (missing/unloadable/untransformable test
    modules — the authoring role's defect). False = tests executed and some
    failed (the subject's defect). None = ambiguous; the consumer falls back
    to legacy semantics (which route toward the dev chain, the conservative
    test-gaming direction).
    """
    if exit_code == 0:
        return False
    combined = stdout + "\n" + stderr
    if any(marker in combined for marker in _VITEST_SUITE_BROKEN_MARKERS):
        return True
    if re.search(r"Tests\s+\d+ failed", combined):
        return False
    return None


async def run_fullstack_tests(
    source_files: list[dict[str, str]],
    test_files: list[dict[str, str]],
    timeout_seconds: int = 60,
) -> RunTestsResult:
    """Run both pytest (backend) and vitest (frontend) tests (D12).

    Splits files by path prefix (``backend/`` vs ``frontend/``), runs
    both test suites, and merges results per the V1 merge policy (D13):
    backend pytest controls pass/fail; frontend vitest is non-blocking.
    The frontend decides only when the backend was given no tests (#3921), and
    when the deciding side ran nothing the result is not a pass (#501).

    Returns a ``RunTestsResult`` — never raises.
    """
    # Split files by path prefix
    backend_source, frontend_source = [], []
    backend_tests, frontend_tests = [], []

    for rec in source_files:
        if rec["path"].startswith("frontend/"):
            frontend_source.append(rec)
        else:
            backend_source.append(rec)

    for rec in test_files:
        if rec["path"].startswith("frontend/"):
            frontend_tests.append(rec)
        else:
            backend_tests.append(rec)

    # Run backend (pytest) — blocking
    backend_result = await run_generated_tests(
        backend_source,
        backend_tests,
        timeout_seconds=timeout_seconds,
    )

    # Run frontend (vitest) — non-blocking (D7, D13)
    frontend_result = await run_node_tests(
        frontend_source,
        frontend_tests,
        timeout_seconds=timeout_seconds,
    )

    # Merge results (D13): backend controls pass/fail
    combined_stdout_parts = []
    if backend_result.stdout:
        combined_stdout_parts.append(f"=== Backend (pytest) ===\n{backend_result.stdout}")
    if frontend_result.stdout:
        combined_stdout_parts.append(f"=== Frontend (vitest) ===\n{frontend_result.stdout}")

    combined_stderr_parts = []
    if backend_result.stderr:
        combined_stderr_parts.append(f"=== Backend (pytest) ===\n{backend_result.stderr}")
    if frontend_result.stderr:
        combined_stderr_parts.append(f"=== Frontend (vitest) ===\n{frontend_result.stderr}")

    # #3921: a backend that was given tests decides even when it ran none of them. A
    # timed-out backend beside a green frontend is not a pass.
    backend_decides = backend_result.executed or any(
        _is_pytest_file(rec["path"]) for rec in backend_tests
    )
    controlling = backend_result if backend_decides else frontend_result

    # Build combined error
    error_parts = []
    if backend_result.error:
        error_parts.append(f"backend: {backend_result.error}")
    if frontend_result.error:
        error_parts.append(f"frontend (non-blocking): {frontend_result.error}")

    # #626: the controlling side (D13, above) supplies runner identity and the suite-health VERDICT, because those are
    # single-valued and D13 says which side decides.
    # #1305: EVIDENCE is not single-valued and comes from both sides.
    #
    # `suite_defects` was not set here at all, so it defaulted to `()` and both branches'
    # own-frame findings were discarded at the merge — which made #1130 (pytest) and #1270
    # (vitest) inert on this stack, the only stack that takes this path. The detector ran,
    # found the defect, and nothing downstream ever saw it: no failure was stamped
    # `qa_owned`, so every own-frame failure routed to the dev chain, which the #884
    # ownership veto then forbade from touching the file. That is 1.7.1 React roll 4, and
    # it reproduced exactly on the round-2 diagnostic `cyc_06747fde42f2` with the fault
    # injected — `qa_owned_routed: []`.
    #
    # `test_failures` and `uncollected_test_files` took the controlling side only, so on
    # any fullstack cycle where the backend executed, the frontend's failure rows never
    # reached the evidence either. A frontend failure is evidence whether or not the
    # backend also ran; non-blocking (D13) governs the VERDICT, not what is recorded.
    return RunTestsResult(
        executed=controlling.executed,
        exit_code=controlling.exit_code if controlling.executed else -1,
        runner=controlling.runner,
        suite_broken=controlling.suite_broken,
        test_failures=tuple(backend_result.test_failures) + tuple(frontend_result.test_failures),
        suite_defects=tuple(backend_result.suite_defects) + tuple(frontend_result.suite_defects),
        uncollected_test_files=(
            tuple(backend_result.uncollected_test_files)
            + tuple(frontend_result.uncollected_test_files)
        ),
        # #1784: evidence, so both sides, for #1305's reason above.
        unhandled_errors=(
            tuple(backend_result.unhandled_errors) + tuple(frontend_result.unhandled_errors)
        ),
        stdout="\n\n".join(combined_stdout_parts)[:_STDOUT_LIMIT],
        stderr="\n\n".join(combined_stderr_parts)[:_STDOUT_LIMIT],
        error="; ".join(error_parts) if error_parts else "",
        not_run_cause="" if controlling.executed else controlling.classifiable_error,
        test_file_count=backend_result.test_file_count + frontend_result.test_file_count,
        source_file_count=backend_result.source_file_count + frontend_result.source_file_count,
    )


def _effective_sources(
    source_files: list[dict[str, str]],
    test_files: list[dict[str, str]],
) -> list[dict[str, str]]:
    """The deliverable as the suite actually saw it — patches overlay by path.

    **Why this exists.** On the retest path the two inputs come from different eras.
    ``source_files`` is read from the FAILED task's envelope (``correction_runner``:
    ``failed_inputs = envelope.inputs``), so it is *pre-repair*; ``test_files`` carries
    the patched artifacts, and after a development repair those are the repaired
    **application** files, handed through as test files.

    The suite therefore ran against the repaired code while the build checks compiled
    the stale set — so a correction could regress the build and the verdict could not
    see it. Diagnostic ``cyc_831dfe6ac551`` (2026-08-16): the repair rewrote a page into
    something that does not typecheck, ``tests_pass`` and ``frontend_build`` both went
    green, and the delivered app did not compile.

    Overlay only where a patch occupies an existing source path. A test file at a test
    path is not part of the deliverable and does not belong in the build's input —
    widening this to the full union would change what the build compiles, which is a
    separate decision (see #939 on typechecking emitted tests).
    """
    by_path: dict[str, dict[str, str]] = {rec["path"]: rec for rec in source_files}
    for rec in test_files:
        if rec["path"] in by_path:
            by_path[rec["path"]] = rec
    return list(by_path.values())


def _left_to_the_product_runner(
    source_files: list[dict[str, str]], test_files: list[dict[str, str]]
) -> RunTestsResult:
    """A product whose toolchain is only the sandbox's (SIP-0112 H.26): the image doesn't try. Its
    ``executed=False`` is what sends every result to the product's runner, so a suite the image
    half-ran can't change that reading's shape. No test files stays the own-artifact verdict."""
    return RunTestsResult(
        executed=False,
        error=(LEFT_TO_THE_PRODUCT_RUNNER if test_files else "no test files provided"),
        runner=TEST_FRAMEWORK_PRODUCT_RUNNER,
        test_file_count=len(test_files),
        source_file_count=len(source_files),
        suite_broken=not test_files,
    )


async def run_suite(
    test_framework: str,
    source_files: list[dict[str, str]],
    test_files: list[dict[str, str]],
    timeout_seconds: int = 60,
) -> RunTestsResult:
    """The framework's own test suite, and nothing else: no build or boot check. The one
    dispatch on ``test_framework`` (pytest / vitest / both), which ``run_build_validation``
    wraps with the deliverable's checks. SIP-0109 §8 runs one criterion's tests at a time on
    two trees, where the deliverable's build is judged elsewhere. Never raises."""

    if test_framework == TEST_FRAMEWORK_PRODUCT_RUNNER:
        return _left_to_the_product_runner(source_files, test_files)
    if test_framework == TEST_FRAMEWORK_VITEST:
        return await run_node_tests(source_files, test_files, timeout_seconds=timeout_seconds)
    if test_framework == TEST_FRAMEWORK_BOTH:
        return await run_fullstack_tests(source_files, test_files, timeout_seconds=timeout_seconds)
    return await run_generated_tests(source_files, test_files, timeout_seconds=timeout_seconds)


def _is_pytest_file(path: str) -> bool:
    """A file pytest collects: a ``.py`` file named ``test_*.py`` or ``*_test.py``."""
    return path.endswith(".py") and (
        Path(path).name.startswith("test_") or path.endswith("_test.py")
    )


async def run_build_validation(
    test_framework: str,
    source_files: list[dict[str, str]],
    test_files: list[dict[str, str]],
    timeout_seconds: int = 60,
) -> RunTestsResult:
    """Run the framework-appropriate test suite plus build/boot checks, as one result.

    Single entry point that owns all test-framework dispatch (pytest / vitest /
    both) and the #276 deliverable checks — the frontend *build* check and the
    backend *import* check — so callers stay framework-agnostic.

    A build/boot *failure* is BLOCKING (a non-building frontend or a non-importing
    backend is broken) even where unit tests passed and are otherwise non-blocking
    (D13). A *skip* — no frontend/backend source, no ``package.json``, no Node, or
    a missing third-party dep the runner lacks — never turns a passing suite red.
    Returns a ``RunTestsResult`` — never raises.
    """

    result = await run_suite(test_framework, source_files, test_files, timeout_seconds)
    if test_framework == TEST_FRAMEWORK_PRODUCT_RUNNER:
        return result  # no build or boot check either: the product's own checks are the sandbox's
    if test_framework == TEST_FRAMEWORK_VITEST:
        frontend_target: str | None = None
        run_frontend, run_backend = True, False
    elif test_framework == TEST_FRAMEWORK_BOTH:
        frontend_target = "frontend"
        run_frontend, run_backend = True, True
    else:
        # pytest / backend-only: no frontend to build, but the backend must import
        frontend_target = None
        run_frontend, run_backend = False, True

    # The build checks judge the DELIVERABLE, so they must see it as the suite did.
    # Passing `source_files` here made both checks stale on the retest path.
    built_files = _effective_sources(source_files, test_files)

    checks: list[BuildCheckResult] = []
    frontend_check: BuildCheckResult | None = None
    if run_frontend:
        frontend_check = await run_frontend_build(
            built_files, target_dir=frontend_target, timeout_seconds=timeout_seconds
        )
        checks.append(frontend_check)
    if run_backend:
        checks.append(await run_backend_import_check(built_files, timeout_seconds=timeout_seconds))

    failed = [check for check in checks if check.failed]
    if failed:
        merged_error = "; ".join(
            part for part in (result.error, *(check.error for check in failed)) if part
        )
        result = replace(
            result,
            exit_code=result.exit_code or failed[0].exit_code or 1,
            error=merged_error,
            not_run_cause=result.classifiable_error,
        )
    # #407: attach the frontend build outcome distinctly (a skip is dropped by the
    # `failed` merge above, so qa.test can't otherwise see it). None ⇒ no frontend.
    if frontend_check is not None:
        result = replace(result, frontend_build=frontend_check)
    return result


# ---------------------------------------------------------------------------------------------
# Failure shapes: what a runner reported, never why (SIP-0110 §0.4, the 2.2 plan's D14)
# ---------------------------------------------------------------------------------------------

#: Bumped when a row is added, removed or changes what it matches, so an observation names the
#: table that sorted it.
FAILURE_SHAPE_TABLE_VERSION = 1


@dataclass(frozen=True)
class FailureShape:
    """One observed signature in a runner's own failure message. It names what the runner
    reported, never its cause: ``not_a_function`` is the suite's mistake or the application's
    depending on whether the application defines the name (``ambiguous_when_app_defines``
    above), and the auditor settles which from the round's artifacts. It never maps to an
    attribution class (SIP-0108 §4.2)."""

    name: str
    pattern: re.Pattern[str]


def _any_of(markers: Sequence[str]) -> re.Pattern[str]:
    return re.compile("|".join(re.escape(m) for m in markers))


#: Each runner's shapes, first match wins. The rows reuse the messages this module already reads
#: per runner (the suite-health markers, #626; the own-frame shapes, #1130, #1270) rather than
#: restating them. Seeded by the four rounds the 2.1 cut recorded with ``failed_detail``.
FAILURE_SHAPES: dict[str, tuple[FailureShape, ...]] = {
    "vitest": (
        FailureShape("suite_not_found", _any_of(_VITEST_SUITE_BROKEN_MARKERS[:2])),
        FailureShape(
            "unresolved_import",
            _any_of(
                [m for m in _VITEST_SUITE_BROKEN_MARKERS if "resolve" in m or "Cannot find" in m]
            ),
        ),
        FailureShape(
            "element_not_found",
            re.compile(r"Unable to find (?:an? )?(?:element|accessible element|role|label|text)"),
        ),
        FailureShape(
            "spy_called_with_other_arguments",
            re.compile(r"expected \"spy\" to be called with arguments|toHaveBeenCalledWith"),
        ),
        FailureShape("not_a_function", _OWN_FRAME_SHAPES["vitest"][1].message),  # type: ignore[arg-type]
        FailureShape("not_defined", _OWN_FRAME_SHAPES["vitest"][0].message),  # type: ignore[arg-type]
        FailureShape("undefined_property_read", _OWN_FRAME_SHAPES["vitest"][2].message),  # type: ignore[arg-type]
    ),
    "pytest": (
        FailureShape("import_error", re.compile(r"\b(?:ModuleNotFoundError|ImportError)\b")),
        FailureShape("name_error", re.compile(r"\bNameError\b")),
        FailureShape("argument_binding", _ARGUMENT_BINDING_ERROR),
        FailureShape("status_code_mismatch", re.compile(r"\bassert [1-5]\d\d == [1-5]\d\d\b")),
        FailureShape("key_error", re.compile(r"\bKeyError\b")),
        FailureShape("attribute_error", re.compile(r"\bAttributeError\b")),
    ),
}

_JS_SUITE_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")


def runner_of_case(text: str) -> str | None:
    """The runner a failing case's account came from, read from the case's own file: a ``.py``
    suite is pytest's and a JavaScript or TypeScript one vitest's. ``None`` when the account
    names no file."""
    head = text.strip().split(":", 1)[0].split("::", 1)[0].strip()
    if head.endswith(".py"):
        return "pytest"
    if head.endswith(_JS_SUITE_SUFFIXES):
        return "vitest"
    return None


def failure_shape_of(text: str) -> tuple[str | None, str | None]:
    """``(runner, shape)`` for one failing case's account. A runner without a table, an account
    naming no file, or a message no row matches gives ``shape = None``: unclassified."""
    runner = runner_of_case(text)
    for shape in FAILURE_SHAPES.get(runner or "", ()):
        if shape.pattern.search(text):
            return runner, shape.name
    return runner, None
