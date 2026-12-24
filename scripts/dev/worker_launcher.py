#!/usr/bin/env python3
"""The worker's launcher on this Mac: name the revision it runs, read what it does, install it
(SIP-0117 R5.64; #3533).

# Platform: dev-mac (launchd, sudo, otool, install_name_tool, codesign)

    worker_launcher.py name <a full commit of main>
    worker_launcher.py status
    worker_launcher.py install --commit <a full commit of main> --env-file ~/.config/squadops/worker.env
    worker_launcher.py uninstall

**The launcher is the worker's service.** It prepares the revision that was named, switches to it
when the Mac is free, and goes back to the one before it when it doesn't come to serve. It keeps
the Mac awake while its window is open.

**It belongs to root,** so no revision it runs can change what decides the next one. ``install``
is run by the Mac's owner, as themselves and not with sudo: it builds the launcher in this
user's own directory, then asks for the owner's password to copy it into the machine's library.
Only the system's own tools run as root (``ditto``, ``chown``, ``chmod``, ``mkdir``, ``install``,
``rm`` for the agent's one file). Nothing of this repository does.

**What is installed stands alone:** its own copy of the interpreter, with every library that
interpreter loaded from outside the system copied beside it, its packages, and the source of
exactly the commit named.

**An install has a way back.** The launcher that was there is kept. The new one is loaded and
has to have its worker's first heartbeat accepted in time. Only then does it become the one that
starts at login. When it hasn't, the old one is loaded again, which takes no password. The
launchers from before that stay where they are; ``install`` names them.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from squadops.remote_execution.host_service import (
    LABEL,
    LauncherFiles,
    ServicePaths,
    installed_launcher,
    launcher_document,
    parse_env_file,
    worker_config,
    write_whole,
)
from squadops.remote_execution.workers import is_full_commit

REPO = Path(__file__).resolve().parents[2]
REPOSITORY = "https://github.com/backspring-labs/squad-ops.git"
#: How long a new launcher has: its worker's five minutes, and its revision prepared again on the
#: new launcher's interpreter before that.
INSTALL_SECONDS = 900.0
UNLOAD_SECONDS = 60.0
#: What a person or their terminal ends an install with.
ENDS = (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)
SYSTEM = ("/usr/lib/", "/System/")
LEFT_OUT = ("test", "idlelib", "turtledemo", "site-packages", "__pycache__")


class Refused(Exception):
    """Nothing was changed on the machine."""


class PutBack(Exception):
    """The new launcher didn't come to serve. The message says what runs now."""


def _run(*command: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)


def _must(*command: str, cwd: Path | None = None) -> str:
    done = _run(*command, cwd=cwd)
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip()
        raise Refused(f"{' '.join(command[:4])} … ended with {done.returncode}: {said[-2000:]}")
    return done.stdout


# ---------------------------------------------------------------------- naming and reading


def name(commit: str, files: LauncherFiles) -> str:
    """Name ``commit`` as the revision to run. Each naming has an id of its own, so naming one
    again tries it again."""
    if not is_full_commit(commit):
        raise Refused(f"{commit!r} isn't a full commit id: 40 lowercase hexadecimal characters")
    naming_id = uuid.uuid4().hex
    write_whole(
        files.named,
        {
            "naming_id": naming_id,
            "commit": commit,
            "named_at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
    )
    return naming_id


def status(paths: ServicePaths, files: LauncherFiles) -> int:
    installed = installed_launcher(paths)
    loaded = _loaded()
    print(
        f"{LABEL}: "
        + (f"the launcher of {installed.commit}" if installed else "no launcher is installed")
        + f", {'loaded' if loaded else 'not loaded'}"
    )
    for title, path in (("named", files.named), ("doing", files.doing)):
        if path.is_file():
            print(f"{title}: {path.read_text(encoding='utf-8').strip()}")
        else:
            print(f"{title}: nothing recorded yet at {path}")
    return 0 if installed and loaded else 1


# ---------------------------------------------------------------------- building


def _machos(root: Path) -> list[Path]:
    """Every program and library under ``root``, read from each file's own first bytes."""
    magic = {bytes.fromhex(m) for m in ("cffaedfe", "cefaedfe", "cafebabe", "cafebabf")}
    found = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as f:
            if f.read(4) in magic and path.suffix != ".class":
                found.append(path)
    return found


def _outside(binary: Path) -> list[str]:
    """What ``binary`` loads from a path that is neither the system's nor relative to itself."""
    own = _must("/usr/bin/otool", "-D", str(binary)).splitlines()[1:]
    lines = _must("/usr/bin/otool", "-L", str(binary)).splitlines()
    loaded = {line.split(" (")[0].strip() for line in lines if line.startswith("\t")}
    return sorted(p for p in loaded - set(own) if not p.startswith((*SYSTEM, "@loader_path/")))


def _search_paths(binary: Path) -> list[str]:
    """The directories ``binary`` names to look for libraries in."""
    words = _must("/usr/bin/otool", "-l", str(binary)).split()
    return [words[i + 4] for i, w in enumerate(words) if w == "LC_RPATH" and words[i + 3] == "path"]


def stand_alone(prefix: Path) -> None:
    """Copy into ``prefix`` every library that anything in it loads from outside the system, and
    have each loaded from there. A library left where it was could be changed by whoever may
    write there, which for Homebrew's and pyenv's is this user, and so any revision run as it."""
    beside = prefix / "lib" / "beside"
    beside.mkdir(parents=True, exist_ok=True)
    waiting = _machos(prefix)
    while waiting:
        binary = waiting.pop()
        changes: list[str] = []
        for library in _outside(binary):
            if not library.startswith("/"):
                raise Refused(f"{binary} loads {library}, which names no place to copy it from")
            copy = beside / Path(library).name
            if not copy.exists():
                shutil.copyfile(Path(library).resolve(), copy)
                copy.chmod(0o755)
                _must("/usr/bin/install_name_tool", "-id", f"@loader_path/{copy.name}", str(copy))
                waiting.append(copy)
            relative = os.path.relpath(copy, binary.parent)
            changes += ["-change", library, f"@loader_path/{relative}"]
        for searched in set(_search_paths(binary)):
            changes += ["-delete_rpath", searched]
        if changes:
            binary.chmod(binary.stat().st_mode | 0o200)
            _must("/usr/bin/install_name_tool", *changes, str(binary))
        # A changed binary has to be signed again to run at all on Apple silicon.
        _must("/usr/bin/codesign", "--force", "--sign", "-", str(binary))
    left = {str(b): _outside(b) + _search_paths(b) for b in _machos(prefix)}
    if any(left.values()):
        raise Refused(
            f"still loaded from outside: { {binary: paths for binary, paths in left.items() if paths} }"
        )


def build(commit: str, into: Path, *, repo: Path, base: Path) -> None:
    """The launcher of ``commit`` in ``into``: an interpreter copied from ``base``, that commit's
    locked packages, and its source. It runs from wherever it is copied to."""
    shutil.rmtree(into, ignore_errors=True)
    source, python = into / "source", into / "python"
    source.mkdir(parents=True)
    archive = into / "source.tar"
    _must("/usr/bin/git", "-C", str(repo), "archive", "--format=tar", "-o", str(archive), commit)
    _must("/usr/bin/tar", "-x", "-f", str(archive), "-C", str(source))
    archive.unlink()
    shutil.copytree(base, python, symlinks=True, ignore=shutil.ignore_patterns(*LEFT_OUT))
    stand_alone(python)
    run = str(python / "bin" / "python3")
    _must(run, "-I", "-m", "ensurepip", "--default-pip")
    _must(
        run, "-I", "-m", "pip", "--isolated", "install", "--quiet", "--disable-pip-version-check",
        "--no-input", "--no-compile", "--only-binary", ":all:",
        "-r", str(source / "requirements" / "base.lock"),
    )  # fmt: skip
    stand_alone(python)  # what the packages brought
    [packages] = (python / "lib").glob("python3.*/site-packages")
    up = os.path.relpath(source, packages)
    # Read from where the file is, so it holds after the copy.
    (packages / "squadops.pth").write_text(f"{up}/src\n{up}\n", encoding="utf-8")
    _must(run, "-I", "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", str(into))
    _must(
        run, "-I", "-c",
        "import squadops.remote_execution.launcher_main, adapters.remote_execution.launcher_host,"
        " adapters.remote_execution.factory as f; f._provider_packages('worker')",
        cwd=Path("/"),
    )  # fmt: skip


# ---------------------------------------------------------------------- installing


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _loaded() -> bool:
    return _run("/bin/launchctl", "print", f"{_domain()}/{LABEL}").returncode == 0


class Machine:
    """What an install changes on the machine: files that belong to root, and what launchd runs."""

    def as_root(self, *command: str) -> None:
        """One of the system's own tools, with the owner's password. It asks in the terminal."""
        print(f"  sudo {' '.join(command)}")
        done = subprocess.run(["/usr/bin/sudo", *command], check=False)
        if done.returncode != 0:
            raise OSError(f"sudo {' '.join(command[:2])} ended with {done.returncode}")

    def loaded(self) -> bool:
        return _loaded()

    def load(self, agent: Path) -> None:
        done = _run("/bin/launchctl", "bootstrap", _domain(), str(agent))
        if done.returncode != 0:
            raise OSError(f"launchctl refused {agent}: {done.stderr.strip()}")

    def unload(self) -> None:
        """Unload the service, and wait until launchd no longer knows it: a load in that window
        fails and leaves nothing loaded."""
        if not self.loaded():
            return
        _run("/bin/launchctl", "bootout", f"{_domain()}/{LABEL}")
        deadline = time.monotonic() + UNLOAD_SECONDS
        while self.loaded():
            if time.monotonic() > deadline:
                raise OSError(f"{LABEL} is still loaded after {UNLOAD_SECONDS:g} s")
            time.sleep(0.5)

    def now(self) -> datetime:
        return datetime.now(UTC)

    def sleep(self, seconds: float) -> None:
        """Wait, keeping the password the owner gave this terminal from running out meanwhile.
        When it can't be kept, the next step that needs it asks again."""
        time.sleep(seconds)
        subprocess.run(["/usr/bin/sudo", "-n", "-v"], check=False, capture_output=True)


def _document(path: Path) -> Mapping[str, object]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def _since(document: Mapping[str, object], key: str, start: datetime) -> datetime | None:
    """``document``'s time under ``key`` when it is at or after ``start``, to the second."""
    value = document.get(key)
    if not isinstance(value, str):
        return None
    at = datetime.fromisoformat(value)
    return at if at >= start.replace(microsecond=0) else None


def serves(commit: str, files: LauncherFiles, status_file: Path, start: datetime) -> bool:
    """Whether the launcher of ``commit``, loaded at ``start``, came to serve: it says what it is
    doing, and the worker it runs had a heartbeat accepted. With no revision named yet there is
    no worker to hear from, and the launcher's own word is all there is."""
    doing = _document(files.doing)
    launcher = doing.get("launcher")
    own = isinstance(launcher, dict) and launcher.get("revision") == commit
    if not own or _since(doing, "at", start) is None:
        return False
    if doing.get("serving") is None and not files.named.is_file():
        return True
    worker = _document(status_file)
    registered, answered = (_since(worker, k, start) for k in ("registered_at", "last_answer_at"))
    return registered is not None and answered is not None and answered > registered


def replace_launcher(
    staged: Path, commit: str, agent: Path, paths: ServicePaths, machine: Machine,
    came_to_serve: Callable[[datetime], bool], *, seconds: float = INSTALL_SECONDS, say=print,
) -> None:  # fmt: skip
    """Put the launcher built in ``staged`` in place, try it, and make it the one that starts at
    login once its worker is heard. Raises ``PutBack`` when it isn't.

    The agent of the launcher that was there is replaced last, so going back to it takes no
    password: nobody may be at the terminal by then. An install that is cut short in any other
    way leaves that agent for the next login."""
    program = paths.launcher_programs / commit
    tried = program / "agent.plist"
    if not program.exists():
        # Copied beside its place and moved there whole, so a copy that is cut short is never
        # taken for an installed launcher.
        partial = program.with_name(f"{commit}.partial")
        machine.as_root("/bin/mkdir", "-p", "-m", "755", str(paths.launcher_programs))
        machine.as_root("/usr/bin/ditto", str(staged), str(partial))
        machine.as_root("/usr/sbin/chown", "-R", "root:wheel", str(partial))
        machine.as_root("/bin/chmod", "-R", "go-w", str(partial))
        machine.as_root("/bin/mv", str(partial), str(program))
    paths.logs.mkdir(parents=True, exist_ok=True)

    def place(document: Path, where: Path) -> None:
        machine.as_root(
            "/usr/bin/install", "-o", "root", "-g", "wheel", "-m", "644", str(document), str(where)
        )

    place(agent, tried)
    try:
        machine.unload()
        started = machine.now()
        machine.load(tried)
        say(f"the launcher of {commit} is loaded: waiting for its worker's first heartbeat")
        waited = 0.0
        while not came_to_serve(started):
            if waited >= seconds:
                raise OSError(f"it didn't come to serve in {seconds:g} s")
            machine.sleep(5.0)
            waited += 5.0
        place(tried, paths.launcher_agent)
    except (OSError, KeyboardInterrupt) as e:
        why = str(e) or "it was interrupted"
        raise PutBack(f"{why}. {_go_back(paths, machine)}") from e
    say(f"the launcher of {commit} serves")


def _interrupted(signum: int, frame: object) -> None:
    """Ctrl-C, a closed terminal or a stop: the install goes back, once. What comes after is
    ignored, by the system's own tools it starts too, or it would stop the way back: a shell that
    closes can send two."""
    for ends in ENDS:
        signal.signal(ends, signal.SIG_IGN)
    raise KeyboardInterrupt


def _go_back(paths: ServicePaths, machine: Machine) -> str:
    """Load the launcher that was there, and say what runs now."""
    try:
        machine.unload()
        if not paths.launcher_agent.is_file():
            return "There was no launcher before it, and none is loaded"
        machine.load(paths.launcher_agent)
    except OSError as e:
        return (
            f"The launcher that was there couldn't be loaded ({e}), so no worker may run. It is "
            f"loaded at the next login, or by: launchctl bootstrap {_domain()} "
            f"{paths.launcher_agent}"
        )
    return "The launcher that was there is loaded again"


def install(
    options: argparse.Namespace, paths: ServicePaths, files: LauncherFiles, machine: Machine
) -> int:
    commit: str = options.commit
    if os.geteuid() == 0:
        raise Refused("run this as yourself: it asks for your password when it needs it")
    if not is_full_commit(commit):
        raise Refused(f"{commit!r} isn't a full commit id: 40 lowercase hexadecimal characters")
    if paths.agent.exists():
        raise Refused(
            f"the worker's own service is installed ({paths.agent}), and one service runs the "
            "worker: remove it first (worker_service.py uninstall)"
        )
    env_file: Path = options.env_file.expanduser().resolve()
    config = worker_config(parse_env_file(env_file.read_text(encoding="utf-8"), str(env_file)))
    _must("/usr/bin/git", "-C", str(REPO), "fetch", "--quiet", "origin", "main")
    on_main = _run(
        "/usr/bin/git", "-C", str(REPO), "merge-base", "--is-ancestor", commit, "origin/main"
    )
    if on_main.returncode != 0:
        raise Refused(f"{commit} isn't on origin's main")
    staged = files.state / "build" / commit
    print(f"building the launcher of {commit} in {staged}")
    build(commit, staged, repo=REPO, base=Path(sys.base_prefix).resolve())
    document = launcher_document(
        program=paths.launcher_programs / commit, commit=commit, env_file=env_file,
        repository=options.repository, user=getpass.getuser(), paths=paths,
    )  # fmt: skip
    agent = staged.parent / "agent.plist"
    with agent.open("wb") as f:
        plistlib.dump(document, f)
    if options.dry_run:
        print(f"dry run: it is built, and its agent is {agent}. Nothing was installed")
        return 0
    status_file = Path(config.status_file).expanduser()
    for ends in ENDS:
        signal.signal(ends, _interrupted)
    replace_launcher(
        staged, commit, agent, paths, machine,
        lambda start: serves(commit, files, status_file, start),
    )  # fmt: skip
    shutil.rmtree(staged, ignore_errors=True)
    others = sorted(p.name for p in paths.launcher_programs.iterdir() if p.name != commit)
    if others:
        print(f"launchers kept in {paths.launcher_programs}: {', '.join(others)}")
    return 0


def uninstall(paths: ServicePaths, machine: Machine) -> int:
    """Unload the launcher, which stops its worker, and remove its agent. What it installed and
    what it remembers stay."""
    if installed_launcher(paths) is None:
        raise Refused(f"no launcher is installed ({paths.launcher_agent})")
    machine.as_root("/bin/rm", "-f", str(paths.launcher_agent))
    machine.unload()
    print(f"removed {paths.launcher_agent}. The programs stay in {paths.launcher_programs}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    naming = commands.add_parser("name", help="name the revision to run")
    naming.add_argument("commit")
    commands.add_parser("status", help="what is installed, named and being done")
    installing = commands.add_parser("install", help="install the launcher (the Mac's owner)")
    installing.add_argument("--commit", required=True, help="the full commit of the launcher")
    installing.add_argument("--env-file", type=Path, required=True, help="the worker's settings")
    installing.add_argument("--repository", default=REPOSITORY, help="where main is fetched from")
    installing.add_argument("--dry-run", action="store_true", help="build it and install nothing")
    commands.add_parser("uninstall", help="unload the launcher and remove its agent")
    options = parser.parse_args(argv)
    if sys.platform != "darwin":
        raise SystemExit("worker_launcher.py runs on the dev-mac profile only (launchd)")
    paths = ServicePaths(Path.home())
    files = LauncherFiles(paths.launcher_state)
    try:
        if options.command == "name":
            naming_id = name(options.commit, files)
            print(f"named {options.commit} ({naming_id}). Read what comes of it with `status`")
            return 0
        if options.command == "status":
            return status(paths, files)
        if options.command == "uninstall":
            return uninstall(paths, Machine())
        return install(options, paths, files, Machine())
    except (Refused, ValueError, OSError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except PutBack as e:
        print(f"put back: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted: `status` says what is installed and loaded", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
