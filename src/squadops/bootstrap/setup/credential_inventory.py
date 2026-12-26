"""Every credential a deploy holds, for whatever must not let one out (#3536, #3547).

**The contract.** A deploy's credentials are in four places, and this reads all four:

- ``infra/deploy_credentials.json``, the registry, which names the deploy's own;
- ``.env``, each one's home;
- ``secrets/``, the files derived from it, and what an operator put beside them. The engine's key file
  holds the keys of its other clients, which are nowhere else;
- the environment of each of the deploy's containers, which keeps an old value until the container is
  made again.

**It is whole or it isn't given.** A credential that is missing here is one nobody looks for. So a
source that has to be there and isn't, one that can't be read, and one whose text could mean two
things each raise :class:`InventoryUnreadable`, which names the source and never a value. What may
rightly be absent is told apart: a credential that ``.env`` doesn't set is in ``unset``, by name.

**No length is asked here.** A reader that can't search for a short value says so itself
(:data:`SHORTEST_SEARCHED`), after every value has been read.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from squadops.bootstrap.setup.credentials import load_registry
from squadops.llm.engine_keys import EngineKeysUnreadable, read_keys

REGISTRY = "infra/deploy_credentials.json"
ENVIRONMENT = ".env"
SECRETS = "secrets"

#: A shorter value would be found in ordinary text. Whoever searches names it as not searched for.
SHORTEST_SEARCHED = 6

_SAYS_SECRET = re.compile(
    r"PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE|CREDENTIAL|DSN|SALT|KEYS?$", re.I
)
#: Names that say secret and hold a setting. Each is here because somebody looked.
_SETTINGS = frozenset({"SQUADOPS__SECRETS__PROVIDER"})
#: A setting may name where a secret is, and hold none.
_A_REFERENCE = "secret://"
_IN_AN_ADDRESS = re.compile(r"://[^/\s:@]*:([^@\s]+)@")

_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_ARMOURED = re.compile(r"-----BEGIN [A-Z ]+-----\n.+\n-----END [A-Z ]+-----\Z", re.S)


class InventoryUnreadable(Exception):
    """The deploy's credentials can't all be read, so nothing may be called free of them."""


@dataclass(frozen=True)
class Credential:
    #: ``.env``, a file under ``secrets/``, or a container's name.
    where: str
    #: The variable, or the line. Empty when the file is the credential.
    what: str
    value: str = field(repr=False)
    #: One of the values that the registry lists as committed: a public default, and known as one.
    default: bool


@dataclass(frozen=True)
class Inventory:
    credentials: tuple[Credential, ...]
    #: The registry's credentials that ``.env`` doesn't set.
    unset: tuple[str, ...]


def read_inventory(deploy: Path, containers: Mapping[str, Iterable[tuple[str, str]]]) -> Inventory:
    """Every credential of the deploy in ``deploy``, once for each place that holds it.
    ``containers`` is each container's environment, by its name."""
    registry = _registry(deploy)
    named = {c["env"] for c in registry}
    env = list(_variables(_text(deploy, ENVIRONMENT)))
    held = {name for name, value in env if value}
    if not named & held:
        raise InventoryUnreadable(f"{ENVIRONMENT} sets none of the credentials the registry names")
    if not containers:
        raise InventoryUnreadable("none of the deploy's containers was read")
    found = [(ENVIRONMENT, *each) for each in _of_variables(env, named)]
    found += _of_files(deploy, registry, held)
    for container, pairs in containers.items():
        found += [(container, *each) for each in _of_variables(pairs, named)]
    committed = {value for c in registry for value in c.get("committed", ())}
    return Inventory(
        tuple(Credential(*each, default=each[2] in committed) for each in dict.fromkeys(found)),
        tuple(sorted(named - held)),
    )


def _text(deploy: Path, name: str) -> str:
    try:
        if (deploy / name).is_file():
            return (deploy / name).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise InventoryUnreadable(f"{name} can't be read ({type(e).__name__})") from None
    raise InventoryUnreadable(f"{name} isn't there, or isn't a file")


def _registry(deploy: Path) -> list[dict]:
    _text(deploy, REGISTRY)
    try:
        registry = load_registry(deploy / REGISTRY)
        if registry and all(c["env"] for c in registry):
            return registry
    except (json.JSONDecodeError, KeyError, TypeError):
        pass
    raise InventoryUnreadable(f"{REGISTRY} doesn't name the deploy's credentials")


def _variables(text: str) -> Iterator[tuple[str, str]]:
    """Each variable as compose reads it. One that is set twice is given twice: each value was the
    deploy's."""
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, equals, value = line.partition("=")
        name = name.strip().removeprefix("export ").strip()
        if not equals or not _VARIABLE.match(name):
            raise InventoryUnreadable(f"{ENVIRONMENT}, line {number}, isn't NAME=value")
        yield name, _unquoted(number, value.strip())


def _unquoted(number: int, value: str) -> str:
    mark = value[:1]
    if mark not in ("'", '"') or not mark:
        return re.split(r"\s#", value, maxsplit=1)[0].rstrip()
    held, closed, after = value[1:].partition(mark)
    if not closed or "\\" in held or (after.strip() and not after.strip().startswith("#")):
        raise InventoryUnreadable(
            f"{ENVIRONMENT}, line {number}, has quotes that can be read in more than one way"
        )
    return held


def _of_variables(pairs: Iterable[tuple[str, str]], named: set[str]) -> Iterator[tuple[str, str]]:
    """A variable's credentials: its value when its name says so, and a password in an address
    whatever the name."""
    for name, value in pairs:
        if not value or value.startswith(_A_REFERENCE):
            continue
        if name in named or (_SAYS_SECRET.search(name) and name not in _SETTINGS):
            yield name, value
        for password in _passwords_in(value):
            yield f"{name}, the password in it", password


def _passwords_in(value: str) -> Iterator[str]:
    for password in _IN_AN_ADDRESS.findall(value):
        if not password.startswith(_A_REFERENCE):
            yield from dict.fromkeys((unquote(password), password))


def _of_files(
    deploy: Path, registry: Sequence[Mapping], held: set[str]
) -> Iterator[tuple[str, str, str]]:
    of_the_registry = {c["secret_file"]: c for c in registry if c.get("secret_file")}
    there = _files(deploy)
    for name, credential in of_the_registry.items():
        if credential["env"] in held and name not in there:
            raise InventoryUnreadable(
                f"{name}, which is made from {credential['env']}, isn't there"
            )
    for name in there:
        text, credential = _text(deploy, name).strip(), of_the_registry.get(name)
        if not text and credential:
            raise InventoryUnreadable(f"{name} is empty")
        if credential and credential.get("secret_key_label"):
            yield from ((name, what, key) for what, key in _engine_keys(name, text))
        elif text:
            yield name, "", text
            yield from ((name, "the password in it", password) for password in _passwords_in(text))
            if not credential:
                yield from _undescribed(name, text)


def _files(deploy: Path) -> list[str]:
    def unreadable(e: OSError) -> None:
        raise InventoryUnreadable(f"{SECRETS}/ can't be read whole ({type(e).__name__})") from None

    if not (deploy / SECRETS).is_dir():
        return []
    return sorted(
        str((Path(folder) / name).relative_to(deploy))
        for folder, _, names in os.walk(deploy / SECRETS, onerror=unreadable)
        for name in names
    )


def _engine_keys(name: str, text: str) -> list[tuple[str, str]]:
    try:
        keys = read_keys(text)
    except EngineKeysUnreadable as e:
        raise InventoryUnreadable(f"{name}: {e}") from None
    if keys.doubtful:
        raise InventoryUnreadable(
            f"{name}: line {keys.doubtful[0]} is a comment that may hold a key. Write it as "
            "`# label: key`, or take it out"
        )
    return [(f"line {line.number}", line.key) for line in keys.lines]


def _undescribed(name: str, text: str) -> Iterator[tuple[str, str, str]]:
    """A file that the registry doesn't name holds one value: its whole text, and the part after a
    label when it has one. Lines that nothing describes could be anything."""
    if len(text.splitlines()) == 1:
        after = text.partition(":")[2].strip()
        if after:
            yield name, "after its label", after
    elif not _ARMOURED.match(text):
        raise InventoryUnreadable(
            f"{name} holds several lines, and {REGISTRY} doesn't say what they are"
        )
