"""Whether a rollback is told that a stored document changed its shape (SIP-0119 §6.6).

A migration's ``-- rollback:`` line covers the schema. A JSON document can change on an unchanged
schema: a newer revision adds a key, and the older one's reader refuses it once it is back in service.
So each document of ``stored_documents.py`` has a fingerprint, the baseline file holds the one it had
when the rule came, and a migration says which it changed, in the comment lines at its top::

    -- rollback: compatible
    -- document: campaigns.policy refuses-1a2b3c4d5e6f
    -- document-compatible: campaigns.policy the key is left out until the owner sets it

The guard and ``scripts/dev/stored_documents.py`` read this module. The runtime and the deploy service
don't: a rollback reads the ``-- rollback:`` line alone, and the guard is what makes a changed document
have one.

**What a fingerprint can't see.** It is of the types a document is written from. A key that only the
code that writes it knows, or a free dict's, changes no type.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import importlib
import json
import re
import types
import typing
from collections.abc import Mapping
from typing import Any

from squadops.deploy.rules import MigrationKind, declared_kind
from squadops.deploy.stored_documents import IGNORES, NO_SHAPE, REFUSES

#: The fingerprint of a document that no class gives its keys.
_NO_SHAPE = "no-shape"
_REFUSES = "refuses"

#: Anything meant as one of the two lines, so that a misspelled one is reported and not passed over.
_MEANT = re.compile(r"\s*--\s*document(-compatible)?\s*:")
_DOCUMENT = re.compile(r"-- document: (\S+) (\S+)\s*")
_COMPATIBLE = re.compile(r"-- document-compatible: (\S+) ([^\s<].*)")


def fingerprints() -> dict[str, str]:
    """Each registered document's fingerprint: what its reader does with a key it doesn't know, and a
    short hash of its shape."""
    found = dict.fromkeys(NO_SHAPE, _NO_SHAPE)
    for word, documents in (("ignores", IGNORES), (_REFUSES, REFUSES)):
        for name, paths in documents.items():
            shapes = sorted(_text(shape(resolved(path))) for path in paths)
            found[name] = f"{word}-{hashlib.sha256(_text(shapes).encode()).hexdigest()[:12]}"
    return dict(sorted(found.items()))


@dataclasses.dataclass(frozen=True)
class Header:
    """What the comment lines at a migration's top say of stored documents."""

    #: Each document it changes, and its fingerprint from here on.
    documents: Mapping[str, str]
    #: The documents it gives a reason for calling compatible.
    reasoned: frozenset[str]
    #: Lines meant as one of these that no reader would read.
    misread: tuple[str, ...]


def header(migration: str) -> Header:
    documents: dict[str, str] = {}
    reasoned: set[str] = set()
    misread: list[str] = []
    at_the_top = True
    for line in migration.splitlines():
        at_the_top = at_the_top and (not line.strip() or line.startswith("--"))
        if not _MEANT.match(line):
            continue
        document, reason = _DOCUMENT.fullmatch(line), _COMPATIBLE.fullmatch(line)
        if at_the_top and document and document[1] not in documents:
            documents[document[1]] = document[2]
        elif at_the_top and reason:
            reasoned.add(reason[1])
        else:
            misread.append(line.strip())
    return Header(documents, frozenset(reasoned), tuple(misread))


def declared(
    migrations: Mapping[str, str], baseline: Mapping[str, str]
) -> dict[str, tuple[str, str]]:
    """Each document's declared fingerprint, and what declares it: the last migration, in the order they
    are applied, that names it, else the baseline."""
    found = {name: (fingerprint, "the baseline") for name, fingerprint in baseline.items()}
    for file in sorted(migrations):
        for name, fingerprint in header(migrations[file]).documents.items():
            found[name] = (fingerprint, file)
    return found


def problems(
    migrations: Mapping[str, str], baseline: Mapping[str, str], now: Mapping[str, str]
) -> list[str]:
    """What is wrong between the registered documents, as ``now`` has their fingerprints, and what the
    migrations and the baseline say of them."""
    return [*_wrong_headers(migrations, baseline, now), *_undeclared(migrations, baseline, now)]


def _wrong_headers(
    migrations: Mapping[str, str], baseline: Mapping[str, str], now: Mapping[str, str]
) -> list[str]:
    wrong: list[str] = []
    # Documents whose reader has refused unknown keys in some revision. The registry says what the
    # newest one does, and a rollback goes back to an older one.
    refused = {name for name, said in baseline.items() if said.startswith(_REFUSES)}
    for file in sorted(migrations):
        said, kind = header(migrations[file]), declared_kind(migrations[file])
        wrong += [
            f"{file}: `{line}` isn't `-- document: <name> <fingerprint>` or `-- document-compatible: "
            "<name> <why>`, once for each document and above the file's first statement"
            for line in said.misread
        ]
        if said.documents and kind is MigrationKind.UNDECLARED:
            wrong.append(
                f"{file}: names a document and has no `-- rollback:` line, which a rollback reads"
            )
        for name, fingerprint in said.documents.items():
            if name not in now:
                wrong.append(f"{file}: {name} isn't in src/squadops/deploy/stored_documents.py")
            if fingerprint.startswith(_REFUSES):
                refused.add(name)
            if kind is MigrationKind.COMPATIBLE and name in refused - said.reasoned:
                wrong.append(
                    f"{file}: says `compatible`, and a reader of {name} refuses a key it doesn't know. "
                    f"Say `-- rollback: restore`, or add `-- document-compatible: {name} <why the "
                    "revision before still reads what this one writes>`"
                )
        wrong += [
            f"{file}: gives a reason for {name}, and has no `-- document:` line for it"
            for name in sorted(said.reasoned - said.documents.keys())
        ]
    return wrong


def _undeclared(
    migrations: Mapping[str, str], baseline: Mapping[str, str], now: Mapping[str, str]
) -> list[str]:
    wrong: list[str] = []
    said = declared(migrations, baseline)
    for name, fingerprint in now.items():
        declares, where = said.get(name, ("nothing", "the baseline"))
        if fingerprint == declares:
            continue
        after = "" if where == "the baseline" else f" that sorts after {where}"
        why = f", and why: `-- document-compatible: {name} <why>`"
        refuses = fingerprint.startswith(_REFUSES) or declares.startswith(_REFUSES)
        wrong.append(
            f"{name}: its shape is {fingerprint}, and {where} has {declares}. Put these lines at the top "
            f"of this change's migration, or of a new one{after}:\n"
            "    -- rollback: restore\n"
            f"    -- document: {name} {fingerprint}\n"
            "  Say `compatible` if the revision before this one still reads what this one writes"
            f"{why if refuses else ''}.\n"
            "  With no DDL, `SELECT 1;` is the file's one statement. Never edit a migration that was "
            "applied, or the baseline. The rule is in infra/migrations/README.md"
        )
    wrong += [
        f"{name}: declared, and not in src/squadops/deploy/stored_documents.py. One that is gone stays "
        "there, in NO_SHAPE, with the migration that dropped it"
        for name in sorted(baseline.keys() - now.keys())
    ]
    return wrong


def resolved(path: str) -> Any:
    """What a dotted path names: a class, or a module's or a class's constant."""
    parts = path.split(".")
    for end in range(len(parts) - 1, 0, -1):
        try:
            found = importlib.import_module(".".join(parts[:end]))
        except ModuleNotFoundError as e:
            if e.name is None or not path.startswith(e.name):
                raise
            continue
        for name in parts[end:]:
            if not hasattr(found, name):
                raise LookupError(f"{path}: nothing has that name")
            found = getattr(found, name)
        return found
    raise LookupError(f"{path}: nothing has that name")


def shape(of: Any, inside: tuple[type, ...] = ()) -> Any:
    """The structure of a type or a constant, as plain JSON.

    A class gives its fields (each one's type, and whether it has a default) or its enum values, and
    never its name, its docstring or its methods. The order of fields, of a union's members and of a
    set's is left out: no reader depends on it. A type met again inside itself is its depth there.
    """
    if isinstance(of, type) and of in inside:
        return {"again": len(inside) - inside.index(of)}
    if isinstance(of, type) and issubclass(of, enum.Enum):
        return {"words": {name: member.value for name, member in of.__members__.items()}}
    fields = _fields(of)
    if fields is not None:
        return {
            "fields": {
                name: [shape(annotation, (*inside, of)), "optional" if has_default else "required"]
                for name, (annotation, has_default) in fields.items()
            }
        }
    origin, args = typing.get_origin(of), typing.get_args(of)
    if origin is typing.Annotated:
        return shape(args[0], inside)
    if origin is typing.Literal:
        return {"words": sorted(args, key=repr)}
    if origin in (typing.Union, types.UnionType):
        return {"one of": sorted((shape(a, inside) for a in args), key=_text)}
    if origin is not None:
        return {origin.__name__: [shape(a, inside) for a in args]}
    if of is None or of is types.NoneType:
        return "None"
    if isinstance(of, type):
        return of.__name__
    if of is Any or of is Ellipsis:
        return repr(of)
    return {"constant": _constant(of)}


def _fields(of: Any) -> dict[str, tuple[Any, bool]] | None:
    """A dataclass's, a pydantic model's or a named tuple's fields: the type, and whether it has a
    default. ``None`` for anything else."""
    if not isinstance(of, type):
        return None
    if dataclasses.is_dataclass(of):
        hints = typing.get_type_hints(of)
        absent = dataclasses.MISSING
        return {
            f.name: (hints[f.name], f.default is not absent or f.default_factory is not absent)
            for f in dataclasses.fields(of)
        }
    if hasattr(of, "model_fields"):
        return {name: (f.annotation, not f.is_required()) for name, f in of.model_fields.items()}
    if issubclass(of, tuple) and hasattr(of, "_fields"):
        given = getattr(of, "_field_defaults", {})
        return {name: (hint, name in given) for name, hint in typing.get_type_hints(of).items()}
    return None


def _constant(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _constant(v) for k, v in value.items()}
    if isinstance(value, set | frozenset):
        return sorted((_constant(v) for v in value), key=_text)
    if isinstance(value, list | tuple):
        return [_constant(v) for v in value]
    if isinstance(value, str | int | float | bool | None):
        return value
    raise TypeError(f"{value!r} is no type with fields, no enum and no plain constant")


def _text(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))
