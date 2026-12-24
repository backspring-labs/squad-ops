"""The deploy's credentials, for whatever must keep them out of what leaves a container.

Two readers share this list, so neither can know a credential the other doesn't:

- ``scripts/maintainer/attach_release_records.py`` refuses to publish a record that holds one;
- ``campaign_log_archive.py`` takes them out of a log before it is written (#3536).

It names a credential by where it came from, and never prints a value.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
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


def deploy_env_pairs() -> list[tuple[str, str]]:
    """``(name, value)`` from every running ``squadops-*`` container's environment. A deploy
    that cannot be read refuses the scan: the attach runs at the cut, with the deploy up."""
    names = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True
    )
    if names.returncode != 0:
        raise SystemExit(f"cannot read the running deploy: {names.stderr.strip()}")
    pairs: list[tuple[str, str]] = []
    for name in (n for n in names.stdout.split() if n.startswith("squadops-")):
        env = subprocess.run(
            ["docker", "inspect", "-f", "{{json .Config.Env}}", name],
            capture_output=True,
            text=True,
        )
        for item in json.loads(env.stdout or "[]") if env.returncode == 0 else []:
            key, _, value = item.partition("=")
            if key.startswith("SQUADOPS__") or SECRET_NAME.search(key):
                pairs.append((key, value))
    return pairs


def known_secrets(main: Path, deploy_pairs: Sequence[tuple[str, str]]) -> list[Secret]:
    secrets = [
        Secret(f"secrets/{p.name}", p.read_text().strip())
        for p in sorted((main / "secrets").glob("*"))
        if p.is_file()
    ]
    secrets += _env_secrets(dotenv_pairs(main / ".env"), ".env")
    secrets += _env_secrets(deploy_pairs, "deploy env")
    if TENSORFOLD_KEY.is_file():
        secrets.append(Secret("TensorFold's API key", tensorfold_api_key(TENSORFOLD_KEY)))
    return secrets


def tracked_files_with(main: Path, value: str) -> list[str]:
    """The repository's tracked files whose text holds ``value`` (``git grep -F``). A value
    committed there is public already, so the tarball cannot leak it. An untracked file (the
    deploy's ``.env``) never counts: only what the public repository already carries is public.
    The value is a secret, so it goes in on git's input. Every account on the box can read a
    program's arguments, and the log archive asks this of every secret, every few minutes (#3770)."""
    done = subprocess.run(
        ["git", "-C", str(main), "grep", "-F", "-l", "-z", "-f", "-", "--"],
        input=f"{value}\n",
        capture_output=True,
        text=True,
    )
    return [path for path in done.stdout.split("\0") if path] if done.returncode == 0 else []


def split_public(
    secrets: Sequence[Secret], find: Callable[[str], list[str]]
) -> tuple[list[Secret], dict[str, str]]:
    """The secrets to scan, and those whose value the public repository already carries, each
    with the tracked file that carries it. The 2.0.0 cut's scan refused every campaign log: the
    Keycloak database password, committed in docker-compose.yml, is also the auth provider's name
    the runtime logs print. A public value cannot leak through the tarball; it is named, never
    silently dropped."""
    public = {s.source: paths[0] for s in secrets if (paths := find(s.value))}
    return [s for s in secrets if s.source not in public], public
