"""The deploy's own environment file, as the deploy service reads and changes it (SIP-0119 §3.5).

``.env`` is each credential's one home, and the files under ``secrets/`` are derived from it
(#2006). The service keeps no copy of any of them, its own client's secret included.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

from squadops.bootstrap.setup.credentials import (
    load_registry,
    owner_only,
    read_env,
    secret_file_content,
)
from squadops.deploy.models import Secret
from squadops.ports.deploy import DeployHostError

_REGISTRY = "infra/deploy_credentials.json"
DATABASE_PASSWORD = "POSTGRES_PASSWORD"
CLIENT_SECRET = "SQUADOPS_DEPLOY_SERVICE_CLIENT_SECRET"

_SAYS_SECRET = re.compile(r"PASSWORD|SECRET|TOKEN|KEY|SALT|DSN|CREDENTIAL")

_A_KEY_SWITCHED_OFF = re.compile(r"#\s*[\w.-]{1,64}:\s*(\S{16,})\s*\Z")

#: A shorter value than this is no secret worth hiding, and hiding it would garble what is shown.
_SHORTEST_SECRET = 8


class Environment:
    def __init__(self, deploy: Path) -> None:
        self._deploy, self._path = deploy, deploy / ".env"

    def _credentials(self) -> list[dict]:
        return load_registry(self._deploy / _REGISTRY)

    def value(self, name: str) -> str:
        found = read_env(self._path).get(name)
        if not found:
            raise DeployHostError(f"the deploy's environment file doesn't hold {name}")
        return found

    def holds(self, name: str, value: str) -> bool:
        return read_env(self._path).get(name) == value

    def _is_a_credential(self, name: str, value: str) -> bool:
        """The registry names the deploy's own. The rest are told by their names, or by holding an
        address with a password in it: a wrong yes hides a setting, and a wrong no shows a key."""
        named = {c["env"] for c in self._credentials()}
        return name in named or bool(_SAYS_SECRET.search(name)) or "@" in value

    def secrets(self) -> set[str]:
        """Each credential's value, to be taken out of whatever is shown."""
        held = read_env(self._path).items()
        return {v for k, v in held if len(v) >= _SHORTEST_SECRET and self._is_a_credential(k, v)}

    def every_secret(self) -> tuple[Secret, ...]:
        """Each credential of the deploy once, by what holds it, whatever its length: the
        environment file's, and each one in a file under ``secrets/``, one a line. The engine's key
        file holds its other clients' keys, which are nowhere else, and one that is switched off is
        still a key."""
        found = {v: k for k, v in read_env(self._path).items() if v and self._is_a_credential(k, v)}
        for path in sorted((self._deploy / "secrets").glob("*")):
            lines = path.read_text(errors="replace").splitlines() if path.is_file() else []
            for number, line in enumerate(lines, start=1):
                switched_off = _A_KEY_SWITCHED_OFF.match(line)
                if switched_off or not line.lstrip().startswith("#"):
                    held = switched_off.group(1) if switched_off else (line.split() or [""])[-1]
                    if held:
                        found.setdefault(held, f"secrets/{path.name}, line {number}")
        return tuple(Secret(source, value) for value, source in found.items())

    def settings(self) -> dict[str, str]:
        """Every value that isn't a credential."""
        return {k: v for k, v in read_env(self._path).items() if not self._is_a_credential(k, v)}

    def set_database_password(self, password: str) -> None:
        """Write it in ``.env`` and in the file the runtime reads, each whole and its owner's
        alone from its first byte."""
        credential = next(c for c in self._credentials() if c["env"] == DATABASE_PASSWORD)
        lines = self._path.read_text().splitlines()
        places = [
            i for i, x in enumerate(lines) if x.partition("=")[0].strip() == DATABASE_PASSWORD
        ]
        if len(places) != 1:
            raise DeployHostError(
                f"the deploy's environment file sets {DATABASE_PASSWORD} {len(places)} times"
            )
        lines[places[0]] = f"{DATABASE_PASSWORD}={password}"
        self._replace(self._path, "\n".join(lines) + "\n")
        self._replace(
            self._deploy / credential["secret_file"], secret_file_content(credential, password)
        )

    @staticmethod
    def _replace(path: Path, text: str) -> None:
        whole = path.with_name(f"{path.name}.new")
        fd = os.open(whole, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(whole, path)
        owner_only(path)

    def reads_prompts_from_the_registry(self) -> bool:
        held: Mapping[str, str] = read_env(self._path)
        return held.get("SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER") == "langfuse"
