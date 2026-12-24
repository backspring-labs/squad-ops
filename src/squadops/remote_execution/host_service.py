"""The worker as a service on its Mac (SIP-0117 R5.7; #3046).

# Platform: dev-mac (launchd, a per-user LaunchAgent)

The worker runs as a per-user LaunchAgent, **not** a system daemon: its tool may be a GUI app,
which needs the user's session, and launchd starts an agent when that user logs in. It connects
outward only, and opens no listener. This module holds the pieces ``scripts/dev/worker_service.py``
and ``squadops doctor`` share:
- **the label and the paths:** where the agent's document, its log and the run windows' record are;
- **the settings:** read from one env file, strictly, and held to the worker's config. The client's
  secret must be a ``secret://`` reference, because the agent's document is plain text under
  ``~/Library/LaunchAgents``;
- **the agent's document:** the worker's settings in its environment, started at login and again
  whenever it exits.

- **what a worker is started with and how its process is known,** the same for the worker's
  launcher (``launcher.py``, R5.64) and for a restart by hand (R5.63);
- **the launcher's files:** where they are, and the refused revision it leaves for its worker.

Nothing here runs ``launchctl``. The scripts do that.
"""

from __future__ import annotations

import json
import os
import plistlib
import pwd
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from squadops._version import GIT_SHA_ENV
from squadops.config.schema import WorkerConfig
from squadops.remote_execution.leasing import refused_revision_errors
from squadops.remote_execution.workers import RefusedRevision

#: The agent's label. Named to the owner before it was first installed (2026-11-16).
LABEL = "xyz.backspring.squadops.worker"
#: The prefixes an env file for the worker may hold: its own section, and the secrets provider
#: that resolves its one reference.
WORKER_PREFIX = "SQUADOPS__WORKER__"
SECRETS_PREFIX = "SQUADOPS__SECRETS__"
WORKER_MODULE = "squadops.remote_execution.worker_main"
LAUNCHER_MODULE = "squadops.remote_execution.launcher_main"
#: Names the file in which a launcher leaves the revision it refused for the worker it runs. A
#: fact of the start, as ``SQUADOPS_GIT_SHA`` is, and no setting: a worker from before it takes
#: no notice, where it would refuse an unknown setting in its own section.
REFUSED_REVISION_ENV = "SQUADOPS_REFUSED_REVISION_FILE"
#: What launchd gives a LaunchAgent to find programs with, so a worker started any other way
#: finds what the service finds and nothing else.
SERVICE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
#: How long the agent waits before starting the worker again after it exits.
RESTART_SECONDS = 30

_LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


@dataclass(frozen=True)
class ServicePaths:
    """Where the service's files are: under a user's home, and the launcher's own under the
    machine's library, where they belong to root."""

    home: Path
    library: Path = Path("/Library")

    @property
    def agent(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"

    @property
    def logs(self) -> Path:
        return self.home / "Library" / "Logs" / "squadops"

    @property
    def log(self) -> Path:
        return self.logs / "worker.log"

    @property
    def run_windows(self) -> Path:
        return self.logs / "run-windows.jsonl"

    @property
    def launcher_agent(self) -> Path:
        """The launcher's agent. It has the same label as the worker's own: they are one service,
        and launchd runs one of them."""
        return self.library / "LaunchAgents" / f"{LABEL}.plist"

    @property
    def launcher_programs(self) -> Path:
        """Each launcher installed, by its commit. No space in it: its worker's command line is
        read back word by word."""
        return self.library / "SquadOps" / "worker-launcher"

    @property
    def launcher_log(self) -> Path:
        return self.logs / "worker-launcher.log"

    @property
    def launcher_state(self) -> Path:
        """What the launcher writes: this user's, since the revisions it runs are."""
        return self.home / ".local" / "state" / "squadops" / "worker-launcher"


@dataclass(frozen=True)
class LauncherFiles:
    """The launcher's files under its state directory (SIP-0117 R5.64)."""

    state: Path

    @property
    def named(self) -> Path:
        """The last revision named, written by the command that names one."""
        return self.state / "named.json"

    @property
    def memory(self) -> Path:
        return self.state / "memory.json"

    @property
    def refused(self) -> Path:
        """The revision it refused, for its worker to report."""
        return self.state / "refused-revision.json"

    @property
    def doing(self) -> Path:
        """What it is doing, for a person at this machine."""
        return self.state / "launcher.json"

    @property
    def lock(self) -> Path:
        return self.state / "launcher.lock"

    @property
    def repository(self) -> Path:
        return self.state / "repository.git"

    def revision(self, commit: str) -> Path:
        return self.state / "revisions" / commit


def write_whole(path: Path, document: Mapping[str, object]) -> None:
    """Write ``document`` so that a reader sees all of it or the one before, readable by this
    user alone."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    os.chmod(partial, 0o600)
    os.replace(partial, path)


def refused_revision_from(document: object) -> RefusedRevision:
    """A refused revision as a launcher wrote it. Raises ``ValueError`` naming what is wrong: a
    worker sends what it read, and the runtime refuses what it can't read."""
    keys = {"commit", "reason", "step", "refused_at"}
    if not isinstance(document, dict) or set(document) != keys:
        raise ValueError(f"a refused revision holds {sorted(keys)}, and this is {document!r}")
    if not all(isinstance(v, str) for k, v in document.items() if (k, v) != ("step", None)):
        raise ValueError(f"a refused revision's values are text, and this is {document!r}")
    refused = RefusedRevision(
        commit=document["commit"],
        reason=document["reason"],
        step=document["step"],
        refused_at=datetime.fromisoformat(document["refused_at"]),
    )
    errors = refused_revision_errors(refused)
    if errors:
        raise ValueError("; ".join(errors))
    return refused


def read_refused_revision(path: Path) -> RefusedRevision | None:
    """The revision the launcher last refused, or ``None`` when it left none."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return refused_revision_from(json.loads(text))


def worker_environment(
    values: Mapping[str, str], commit: str, home: Path, refused: Path | None = None
) -> dict[str, str]:
    """What a worker is started with: the env file's settings, the commit it runs from, what
    launchd gives a LaunchAgent, and where its launcher leaves a refused revision when a
    launcher starts it. Nothing of the environment of the process that starts it."""
    user = pwd.getpwuid(os.getuid()).pw_name
    return {
        "USER": user,
        "LOGNAME": user,
        "TMPDIR": tempfile.gettempdir(),
        "HOME": str(home),
        "PATH": SERVICE_PATH,
        **values,
        GIT_SHA_ENV: commit,
        **({REFUSED_REVISION_ENV: str(refused)} if refused is not None else {}),
    }


def worker_pids_in(ps: str, uid: int) -> list[int]:
    """The ids of ``uid``'s worker processes in ``ps -axwwo pid=,uid=,command=``'s output: each
    process whose command runs the worker's module with ``-m``."""
    found = []
    for line in ps.splitlines():
        fields = line.split()
        if len(fields) < 4 or not (fields[0].isdigit() and fields[1].isdigit()):
            continue
        words = fields[2:]
        runs_it = any(flag == "-m" and module == WORKER_MODULE for flag, module in pairwise(words))
        if runs_it and int(fields[1]) == uid:
            found.append(int(fields[0]))
    return sorted(found)


def parse_env_file(text: str, where: str) -> dict[str, str]:
    """The settings an env file holds. Only ``KEY=VALUE`` lines, comments and blank lines are
    read. Anything else is refused, naming its line, rather than guessed at:
    - a key outside the worker's section and the secrets provider's;
    - a key given twice;
    - a value in quotes, which an env file's reader would keep or strip depending on the reader;
    - an ``export`` prefix, or any other shell."""
    values: dict[str, str] = {}
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _LINE.match(line)
        if match is None:
            problems.append(f"line {number} isn't KEY=VALUE")
            continue
        key, value = match.groups()
        if not key.startswith((WORKER_PREFIX, SECRETS_PREFIX)):
            problems.append(f"line {number}: {key} is outside {WORKER_PREFIX} and {SECRETS_PREFIX}")
        elif key in values:
            problems.append(f"line {number}: {key} is given twice")
        elif value[:1] in "\"'" and value:
            problems.append(f"line {number}: {key}'s value is quoted; write it bare")
        else:
            values[key] = value
    if problems:
        raise ValueError(f"{where} can't be read: " + "; ".join(problems))
    return values


def worker_config(values: Mapping[str, str]) -> WorkerConfig:
    """The worker's config from an env file's settings, as ``worker_main`` will read them, with
    the client's secret required to be a ``secret://`` reference."""
    section = {
        key[len(WORKER_PREFIX) :].lower(): value
        for key, value in values.items()
        if key.startswith(WORKER_PREFIX)
    }
    unknown = set(section) - set(WorkerConfig.model_fields)
    if unknown:
        raise ValueError(f"unknown {WORKER_PREFIX} settings: {sorted(unknown)}")
    config = WorkerConfig.model_validate(section)
    if not config.client_secret.startswith("secret://"):
        raise ValueError(
            f"{WORKER_PREFIX}CLIENT_SECRET must be a secret:// reference: the agent's document "
            "is plain text under ~/Library/LaunchAgents, and a secret written there is a secret "
            "anyone reading the file holds"
        )
    if not any(key.startswith(SECRETS_PREFIX) for key in values):
        raise ValueError(
            f"{WORKER_PREFIX}CLIENT_SECRET is a reference, and no {SECRETS_PREFIX}PROVIDER is "
            "set to resolve it"
        )
    return config


def agent_document(
    values: Mapping[str, str], *, python: Path, repo: Path, paths: ServicePaths
) -> dict[str, object]:
    """The LaunchAgent: the worker's module run by ``python`` from ``repo``, with its settings as
    its environment, started at login and again after it exits, logging to one file."""
    return {
        "Label": LABEL,
        "ProgramArguments": [str(python), "-m", WORKER_MODULE],
        "WorkingDirectory": str(repo),
        "EnvironmentVariables": dict(values),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": RESTART_SECONDS,
        "StandardOutPath": str(paths.log),
        "StandardErrorPath": str(paths.log),
        "ProcessType": "Interactive",
    }


def launcher_document(
    *, program: Path, commit: str, env_file: Path, repository: str, user: str, paths: ServicePaths
) -> dict[str, object]:
    """The launcher's LaunchAgent (R5.64): the launcher installed at ``program``, run as ``user``
    at login and again whenever it ends. An agent in the machine's library is started for every
    user who logs in, so the launcher is told whose it is, and ends cleanly for another: a clean
    end is the one launchd leaves alone. It names the settings' file and holds none of them."""
    return {
        "Label": LABEL,
        "ProgramArguments": [
            str(program / "python" / "bin" / "python3"),
            "-I",
            "-m",
            LAUNCHER_MODULE,
            "--user",
            user,
            "--env-file",
            str(env_file),
            "--repository",
            repository,
        ],
        "WorkingDirectory": "/",
        "EnvironmentVariables": {GIT_SHA_ENV: commit},
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False, "Crashed": True},
        "ThrottleInterval": RESTART_SECONDS,
        "StandardOutPath": str(paths.launcher_log),
        "StandardErrorPath": str(paths.launcher_log),
        "ProcessType": "Interactive",
    }


@dataclass(frozen=True)
class InstalledLauncher:
    """The launcher the machine's agent runs, as its document names it."""

    commit: str
    env_file: Path


def installed_launcher(paths: ServicePaths) -> InstalledLauncher | None:
    """The installed launcher, or ``None`` when none is. A document that can't be read, or that
    isn't a launcher's, raises."""
    if not paths.launcher_agent.exists():
        return None
    with paths.launcher_agent.open("rb") as f:
        document = plistlib.load(f)
    words = document.get("ProgramArguments")
    commit = (document.get("EnvironmentVariables") or {}).get(GIT_SHA_ENV)
    if (
        document.get("Label") != LABEL
        or not isinstance(words, list)
        or LAUNCHER_MODULE not in words
        or "--env-file" not in words[:-1]
        or not commit
    ):
        raise ValueError(f"{paths.launcher_agent} isn't the worker launcher's agent")
    return InstalledLauncher(str(commit), Path(words[words.index("--env-file") + 1]))


def installed_settings(paths: ServicePaths) -> dict[str, str] | None:
    """The settings the installed service runs the worker with, or ``None`` when none is
    installed: the agent's own, or those in the file a launcher's agent names (R5.64). A
    document that can't be read raises: it is installed, and broken. So do two agents, since
    launchd runs one of them and nothing says which."""
    launcher = installed_launcher(paths)
    if launcher is not None:
        if paths.agent.exists():
            raise ValueError(
                f"two agents are installed for one service: {paths.launcher_agent} and "
                f"{paths.agent}. Remove the second (worker_service.py uninstall)"
            )
        return parse_env_file(launcher.env_file.read_text("utf-8"), str(launcher.env_file))
    if not paths.agent.exists():
        return None
    with paths.agent.open("rb") as f:
        document = plistlib.load(f)
    environment = document.get("EnvironmentVariables")
    if document.get("Label") != LABEL or not isinstance(environment, dict):
        raise ValueError(
            f"{paths.agent} isn't this service's agent: its label is {document.get('Label')!r}, "
            "and it must carry the worker's settings as EnvironmentVariables"
        )
    return {str(k): str(v) for k, v in environment.items()}
