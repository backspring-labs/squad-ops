"""A stored document whose shape changed is declared by a migration (SIP-0119 §6.6).

A rollback puts the revision before back in service, and that revision reads the documents the newer one
wrote. ``-- rollback:`` covers the schema; a document can change on an unchanged schema. Bug caught: a
field added to a class that a strict reader reads back, found by the older revision in service.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

import pytest

from squadops.deploy.document_shapes import fingerprints, problems, resolved, shape
from squadops.deploy.stored_documents import IGNORES, NO_SHAPE, REFUSES

_INFRA = Path(__file__).resolve().parents[3] / "infra"
_MIGRATIONS = _INFRA / "migrations"
_BASELINE = _MIGRATIONS / "stored_documents.baseline.json"
#: The baseline as it was written. It is never edited: a change since is a migration's to declare.
_BASELINE_SHA256 = "fcd325c5505736274dcda50ca45ef234ea4d316a01fbdce5e16996bf7e30e0f2"

#: A table's name, or a column that is ``json`` or ``jsonb`` (in a ``CREATE``, an ``ADD COLUMN`` or an
#: ``ALTER COLUMN … TYPE``). A cast has ``::`` before the word, and no space.
_NAMED = re.compile(
    r"\bTABLE\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?(?:ONLY\s+)?(?:\w+\.)?(?P<table>\w+)"
    r"|\b(?P<column>\w+)\s+(?:TYPE\s+)?jsonb?\b",
    re.IGNORECASE,
)
#: Documents in a TEXT column, which no type says is one.
_IN_TEXT = {"project_initializations.manifest"}


def _migrations() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in _MIGRATIONS.glob("*.sql")}


def json_columns(sql: str) -> set[str]:
    """Each JSON column the statements create, as ``table.column``."""
    found, table = set(), "no table"
    for named in _NAMED.finditer(re.sub(r"--[^\n]*", "", sql)):
        if named["table"]:
            table = named["table"]
        else:
            found.add(f"{table}.{named['column']}")
    return found


def test_every_changed_document_is_declared():
    baseline = json.loads(_BASELINE.read_text(encoding="utf-8"))

    assert problems(_migrations(), baseline, fingerprints()) == [], "see the lines above"


def test_the_baseline_is_as_it_was_written():
    """Bug caught: a changed shape made to pass by an edit here, so that no rollback is told of it."""
    written = hashlib.sha256(_BASELINE.read_bytes()).hexdigest()

    assert written == _BASELINE_SHA256, (
        "a changed document is declared in a migration (infra/migrations/README.md), never here"
    )


def test_every_json_column_is_registered_and_every_registered_column_is_there():
    """Bugs caught: a new JSON column nobody listed, whose changes nothing would ever ask about; and a
    misspelled name, which registers a document that isn't stored."""
    sql = [*_migrations().values(), (_INFRA / "init.sql").read_text(encoding="utf-8")]
    columns = set().union(*(json_columns(s) for s in sql))
    registered = [*IGNORES, *REFUSES, *NO_SHAPE]

    assert sorted(columns | _IN_TEXT) == sorted(n for n in registered if not n.startswith("file:"))


@pytest.mark.parametrize(
    ("sql", "columns"),
    [
        (
            "CREATE TABLE IF NOT EXISTS t (\n  a TEXT,\n  b JSONB NOT NULL DEFAULT '{}'::jsonb\n);",
            "b",
        ),
        ("ALTER TABLE t ADD COLUMN IF NOT EXISTS b JSONB;", "b"),
        ("ALTER TABLE IF EXISTS t\n    ADD COLUMN a TEXT,\n    ADD COLUMN b json;", "b"),
        ("ALTER TABLE t ALTER COLUMN b TYPE json USING b::json;", "b"),
        ("CREATE TABLE t (b JSONB); -- c JSONB\n ALTER TABLE t ADD COLUMN d JSONB;", "b d"),
        ("CREATE TABLE t (a TEXT DEFAULT '{}'::jsonb::text);", ""),
    ],
    ids=["created", "added", "added with another", "retyped", "in a comment", "a cast"],
)
def test_a_json_column_is_found_however_it_is_made(sql, columns):
    assert json_columns(sql) == {f"t.{c}" for c in columns.split()}


# --- What a migration has to say ---

_BASE = {"a.strict": "refuses-1", "b.loose": "ignores-1", "c.free": "no-shape"}
_WHY = "-- document-compatible: a.strict it is written only once the owner sets it\n"


def _files(*headers: str) -> dict[str, str]:
    return {f"24{n:02}_x.sql": f"{h}SELECT 1;\n" for n, h in enumerate(headers)}


@pytest.mark.parametrize(
    ("files", "now", "wrong"),
    [
        (_files(), {}, None),
        (
            _files("-- rollback: restore\n-- document: a.strict refuses-2\n"),
            {"a.strict": "refuses-2"},
            None,
        ),
        (
            _files("-- rollback: compatible\n-- document: a.strict refuses-2\n" + _WHY),
            {"a.strict": "refuses-2"},
            None,
        ),
        (
            _files("-- rollback: compatible\n-- document: b.loose ignores-2\n"),
            {"b.loose": "ignores-2"},
            None,
        ),
        (
            _files(
                "-- rollback: restore\n-- document: b.loose ignores-2\n",
                "-- rollback: restore\n-- document: b.loose ignores-3\n",
            ),
            {"b.loose": "ignores-3"},
            None,
        ),
        (
            _files(),
            {"b.loose": "ignores-2"},
            "b.loose: its shape is ignores-2, and the baseline has",
        ),
        (
            _files(),
            {"d.new": "ignores-1"},
            "d.new: its shape is ignores-1, and the baseline has nothing",
        ),
        (_files(), {"b.loose": "no-shape"}, "b.loose: its shape is no-shape"),
        (
            _files("-- rollback: restore\n-- document: b.loose ignores-2\n"),
            {},
            "2400_x.sql has ignores-2",
        ),
        (
            _files("-- rollback: restore\n-- document: b.loose ignores-2\n"),
            {"b.loose": "ignores-3"},
            "of a new one that sorts after 2400_x.sql",
        ),
        (
            _files("-- rollback: compatible\n-- document: a.strict refuses-2\n"),
            {"a.strict": "refuses-2"},
            "a reader of a.strict refuses a key it doesn't know",
        ),
        (
            _files("-- rollback: compatible\n-- document: a.strict ignores-2\n"),
            {"a.strict": "ignores-2"},
            "a reader of a.strict refuses a key it doesn't know",
        ),
        (
            _files("-- rollback: compatible\n-- document: b.loose refuses-2\n"),
            {"b.loose": "refuses-2"},
            "a reader of b.loose refuses a key it doesn't know",
        ),
        (
            _files("-- document: b.loose ignores-2\n"),
            {"b.loose": "ignores-2"},
            "names a document and has no `-- rollback:` line",
        ),
        (_files("-- rollback: restore\n-- document: z.gone ignores-2\n"), {}, "z.gone isn't in"),
        (
            _files("-- rollback: compatible\n" + _WHY),
            {},
            "gives a reason for a.strict, and has no `-- document:` line for it",
        ),
    ],
    ids=[
        "nothing changed",
        "a strict document restored",
        "a strict document compatible, with why",
        "a loose document compatible",
        "changed twice, and the later one stands",
        "changed and undeclared",
        "a new document, undeclared",
        "a document that lost its class",
        "declared and then not made",
        "changed again after it was declared",
        "a strict document compatible, with no reason",
        "a strict reader made loose, which the older revision hasn't got",
        "a loose reader made strict",
        "no word on the rollback",
        "a name nobody registered",
        "a reason for nothing",
    ],
)
def test_a_change_is_declared_with_what_a_rollback_does(files, now, wrong):
    found = problems(files, _BASE, {**_BASE, **now})

    assert len(found) == (0 if wrong is None else 1), found
    assert all(wrong in f for f in found)


@pytest.mark.parametrize(
    "line",
    [
        "-- document: b.loose\n",
        "-- document : b.loose ignores-2\n",
        "--document: b.loose ignores-2\n",
        "-- document: b.loose ignores-2 and more\n",
        "-- document: b.loose ignores-2\n-- document: b.loose ignores-3\n",
        "-- document-compatible: b.loose\n",
        "-- document-compatible: b.loose <why>\n",
        "SELECT 1;\n-- document: b.loose ignores-2\n",
    ],
)
def test_a_line_that_would_not_be_read_is_reported(line):
    """Bug caught: a misspelled declaration passed over, and its author told only that there is none."""
    found = problems(_files(f"-- rollback: restore\n{line}"), _BASE, _BASE)

    assert any("isn't `-- document: <name> <fingerprint>`" in f for f in found), found


def test_a_document_taken_out_of_the_registry_is_reported():
    now = {k: v for k, v in _BASE.items() if k != "b.loose"}

    [found] = problems({}, _BASE, now)

    assert found.startswith("b.loose: declared, and not in")


# --- What a fingerprint is of ---


def _class(**fields: object) -> type:
    """A dataclass with these fields. A pair is a type and its default."""
    pairs = [(n, *f) if isinstance(f, tuple) else (n, f) for n, f in fields.items()]
    return dataclasses.make_dataclass("Stored", pairs, frozen=True)


class _Word(enum.StrEnum):
    A = "a"


class _WordAndMore(enum.StrEnum):
    A = "a"
    B = "b"


class _OtherWord(enum.StrEnum):
    A = "z"


@pytest.mark.parametrize(
    "changed",
    [
        _class(name=str, inner=_class(x=int, y=int), word=_Word),
        _class(name=str, inner=_class(x=str), word=_Word),
        _class(name=str, inner=_class(z=int), word=_Word),
        _class(name=str, inner=_class(x=(int, 1)), word=_Word),
        _class(name=str | None, inner=_class(x=int), word=_Word),
        _class(name=str, inner=tuple[_class(x=int), ...], word=_Word),
        _class(name=str, inner=_class(x=int), word=_WordAndMore),
        _class(name=str, inner=_class(x=int), word=_OtherWord),
        _class(name=str, inner=_class(x=int), word=Literal["a"]),
    ],
    ids=[
        "a nested field added",
        "a nested field retyped",
        "a nested field renamed",
        "a default given",
        "a field that may be null",
        "one made many",
        "a word added",
        "a word respelled",
        "a word made plain text",
    ],
)
def test_a_changed_class_has_another_shape(changed):
    assert shape(changed) != shape(_class(name=str, inner=_class(x=int), word=_Word))


def test_what_no_reader_sees_changes_no_shape():
    """Bug caught: a migration asked for by a docstring, a method or a moved field, which teaches people
    to declare without looking."""

    @dataclasses.dataclass
    class Plain:
        name: str
        size: int | None = 1
        parts: Mapping[str, Literal["a", "b"]] = dataclasses.field(default_factory=dict)

    @dataclasses.dataclass(frozen=True, kw_only=True)
    class Told:
        """It says more, and does more."""

        parts: Mapping[str, Literal["b", "a"]] = dataclasses.field(
            default_factory=lambda: {"x": "a"}
        )
        size: None | int = 2
        name: str

        def shown(self) -> str:
            return self.name

    assert shape(Plain) == shape(Told)
    assert shape(list[Annotated[str, "a note"]]) == shape(list[str])
    assert shape(frozenset({"a", "b", "c"})) == shape(frozenset({"c", "b", "a"}))


@dataclasses.dataclass
class _Tree:
    under: tuple[_Tree, ...]


def test_a_class_that_holds_itself_has_a_shape():
    assert shape(_Tree) == {
        "fields": {"under": [{"tuple": [{"again": 1}, "Ellipsis"]}, "required"]}
    }


@pytest.mark.parametrize(
    "path", ["squadops.deploy.models.Backups", "squadops.deploy.model.Backup", "nowhere.at.All"]
)
def test_a_registered_path_that_names_nothing_is_said(path):
    """Bug caught: a renamed class reported as an attribute error about some module."""
    with pytest.raises(LookupError, match=path):
        resolved(path)
