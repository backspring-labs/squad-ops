"""The deploy's credentials, for whatever must keep them out of what leaves a container.

Two readers share this list, so neither can know a credential the other doesn't:

- ``scripts/maintainer/attach_release_records.py`` refuses to publish a record that holds one;
- ``campaign_log_archive.py`` takes them out of a log before it is written (#3536).

It names a credential by where it came from, and never prints a value.

**The list is whole or it isn't given.** A credential missing from it is one nobody looks for, so a
container that can't be read stops both readers (``DeployUnreadable``).
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "ops"))
from engine_switch import KEY_FILE as TENSORFOLD_KEY  # noqa: E402
from engine_switch import api_key as tensorfold_api_key  # noqa: E402

#: A variable whose NAME says it holds a secret. The value of anything else (a model name, a
#: URL) appears in records legitimately and would bury a real hit.
SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE|CREDENTIAL|DSN|SALT|_KEY$", re.I)
#: Shorter literals are named as unscanned rather than searched for: "admin" or a 4-digit pin
#: would match every record and hide the real finding.
MIN_SECRET_LEN = 6
PATTERNS: dict[str, re.Pattern[str]] = {
    "langfuse key": re.compile(r"\b[ps]k-lf-[0-9A-Za-z-]{8,}"),
    "api key (sk-)": re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    # The supervisor's own token, or an app's that lasts an hour: neither is in the deploy's env.
    "github token": re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})", re.ASCII
    ),
}


@dataclass(frozen=True)
class Secret:
    source: str  # where it came from, e.g. "secrets/db_password.txt" or ".env DB_PASSWORD"
    value: str


class DeployUnreadable(SystemExit):
    """The deploy's credentials can't all be read, so nothing may leave the box on this reading."""


@dataclass(frozen=True)
class Container:
    name: str
    id: str
    created: datetime
    env: tuple[tuple[str, str], ...]


def _env_secrets(pairs: Iterable[tuple[str, str]], source: str) -> list[Secret]:
    return [
        Secret(f"{source} {key}", value)
        for key, value in pairs
        if SECRET_NAME.search(key) and value and not value.startswith("secret://")
    ]


def dotenv_pairs(path: Path) -> list[tuple[str, str]]:
    pairs = []
    for raw in path.read_text().splitlines() if path.is_file() else []:
        key, sep, value = raw.strip().partition("=")
        if sep and not key.startswith("#"):
            pairs.append((key.strip().removeprefix("export "), value.strip().strip("'\"")))
    return pairs


#: How often the containers are asked for. One removed between the two questions makes docker refuse
#: the second, and is no longer there to be read.
_ASKS = 3


def deploy_containers() -> list[Container]:
    """Every ``squadops-*`` container on the box with its environment, a stopped one's too: its log
    can still be read. All of them, or ``DeployUnreadable``."""
    for _ in range(_ASKS):
        listed = _docker("ps", "-a", "--format", "{{.Names}}")
        names = [n for n in listed.stdout.split() if n.startswith("squadops-")]
        if listed.returncode != 0 or not names:
            continue
        shown = _docker("inspect", "--type", "container", *names)
        if shown.returncode != 0:
            continue
        # What docker said is never printed: it holds every credential.
        with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
            found = [_container(c) for c in json.loads(shown.stdout)]
            if {c.name for c in found} == set(names):
                return found
    raise DeployUnreadable(
        "cannot read the deploy: docker didn't give every squadops-* container's environment"
    )


def _docker(*words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *words], capture_output=True, text=True)


def _container(shown: dict) -> Container:
    env = shown["Config"]["Env"]
    if not isinstance(env, list | None):
        raise TypeError("an environment that isn't a list")
    pairs = [item.partition("=") for item in env or ()]
    # Docker reports nanoseconds; datetime keeps microseconds.
    head, _, frac = shown["Created"].rstrip("Z").partition(".")
    return Container(
        name=shown["Name"].removeprefix("/"),
        id=shown["Id"],
        created=datetime.fromisoformat(f"{head}.{frac[:6] or '0'}+00:00"),
        env=tuple((key, value) for key, _, value in pairs),
    )


def _deploy_secrets(containers: Sequence[Container]) -> list[Secret]:
    """Each value once for each name it has, with the containers that hold it. Two containers can
    hold two values under one name."""
    holders: dict[Secret, list[str]] = {}
    for container in containers:
        for secret in _env_secrets(container.env, "deploy env"):
            holders.setdefault(secret, []).append(container.name)
    return [Secret(f"{s.source} ({', '.join(names)})", s.value) for s, names in holders.items()]


def _told_apart(secrets: Sequence[Secret]) -> list[Secret]:
    """No two values under one source: a name that ``.env`` sets twice is numbered."""
    values: dict[str, list[str]] = {}
    for s in secrets:
        if s.value not in (held := values.setdefault(s.source, [])):
            held.append(s.value)
    return [
        Secret(source if len(held) == 1 else f"{source}, value {n} of {len(held)}", value)
        for source, held in values.items()
        for n, value in enumerate(held, start=1)
    ]


def known_secrets(main: Path, containers: Sequence[Container]) -> list[Secret]:
    if not (main / ".env").is_file():
        raise DeployUnreadable(f"no .env in {main}: the deploy's credentials can't be read")
    secrets = [
        Secret(f"secrets/{p.name}", p.read_text().strip())
        for p in sorted((main / "secrets").glob("*"))
        if p.is_file()
    ]
    secrets += _env_secrets(dotenv_pairs(main / ".env"), ".env")
    secrets += _deploy_secrets(containers)
    if TENSORFOLD_KEY.is_file():
        secrets.append(Secret("TensorFold's API key", tensorfold_api_key(TENSORFOLD_KEY)))
    return _told_apart(secrets)


def tracked_files_with(main: Path, value: str) -> list[str]:
    """The repository's tracked files whose text holds ``value`` (``git grep -F``). A value
    committed there is public already, so the tarball cannot leak it. An untracked file (the
    deploy's ``.env``) never counts: only what the public repository already carries is public.
    The value is a secret, so it goes in on git's input. Every account on the box can read a
    program's arguments, and the log archive asks this of every secret, every few minutes (#3770).
    Git reads one pattern a line, so a private key would be public wherever its first line is. A
    value of several lines is never taken for a public one."""
    if len(value.splitlines()) > 1:
        return []
    done = subprocess.run(
        ["git", "-C", str(main), "grep", "-F", "-l", "-z", "-f", "-", "--"],
        input=f"{value}\n",
        capture_output=True,
        text=True,
    )
    return [path for path in done.stdout.split("\0") if path] if done.returncode == 0 else []


def split_public(
    secrets: Sequence[Secret], find: Callable[[str], list[str]]
) -> tuple[list[Secret], list[tuple[str, str]]]:
    """The secrets to scan, and those whose value the public repository already carries, each
    with the tracked file that carries it. The 2.0.0 cut's scan refused every campaign log: the
    Keycloak database password, committed in docker-compose.yml, is also the auth provider's name
    the runtime logs print. A public value cannot leak through the tarball; it is named, never
    silently dropped. A value decides for itself, never for another one from the same source."""
    committed = {value: find(value) for value in dict.fromkeys(s.value for s in secrets)}
    public = [(s.source, committed[s.value][0]) for s in secrets if committed[s.value]]
    return [s for s in secrets if not committed[s.value]], public
