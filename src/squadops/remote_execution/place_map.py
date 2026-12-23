"""A map of the place (SIP-0117 R5.39, #3332): what a play can reach, read from the place by
its reader, and what the proposal seam checks a scenario against before a person reads it.

**What it holds,** for each of the place's declared gameplay states:
- each instance a play session holds, in the context it was read in, with whether it is shown
  (``visible``) and whether a player can act on it (``actionable``): an instance that exists, one
  that is shown and one that can be acted on are three readings, never one. Of an instance where
  the question doesn't apply (a part, a folder), each is ``None``;
- each value the reader lists, by the observation that reads it (``kind``, ``path``, ``name``),
  with its type: ``number``, ``text``, ``boolean`` or ``other`` (read as its text).

A **state** is bounded and declared: its id, the reading that says the play is in it, and the
route that reaches it from the start of a play, in the reader's vocabulary. The first state is
the play's start, with no reading and no route.

**Versioned against the baseline:** a map names the tree it was read on (``baseline_tree``), and
one read on another tree is never shown or checked against (``require_current``).

**Engine-neutral,** as the scenario is (``scenario``): an observation's or action's ``path``
argument is an instance path and its ``name`` argument a value's name, whatever the reader. The
map says which observation kinds its read lists whole (``enumerates``): of those, a value the map
doesn't list isn't set anywhere the read reached. It also says which observation reads a value it
lists under another (``reads_as``, #3480): shared code names no observation kind, so the reader
says it, and the check reads such an observation as the value it reads.
"""

from __future__ import annotations

import base64
import difflib
import gzip
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from squadops.remote_execution.scenario import (
    READING_ACTION,
    Action,
    Expectation,
    ExpectOp,
    Observation,
    ScenarioDeclaration,
)

SCHEMA = "squadops.place_map/1"


#: A value's type, as a reader reports it. ``other`` is read as its text.
NUMBER, TEXT, BOOLEAN, OTHER = "number", "text", "boolean", "other"
VALUE_TYPES = frozenset({NUMBER, TEXT, BOOLEAN, OTHER})
#: The comparisons that read a value as a number.
_NUMERIC = frozenset({ExpectOp.GREATER_THAN, ExpectOp.LESS_THAN})


class PlaceMapError(ValueError):
    """A place map document that can't be read, or one read on another tree."""


@dataclass(frozen=True)
class MappedInstance:
    path: str
    class_name: str
    context: str
    #: Shown on screen; ``None`` where being shown doesn't apply.
    visible: bool | None = None
    #: A player can act on it (a shown, active button; an enabled prompt); ``None`` where it
    #: doesn't apply.
    actionable: bool | None = None


@dataclass(frozen=True)
class MappedValue:
    kind: str
    path: str
    name: str
    value_type: str
    context: str
    #: #3480: a text value's text as read at its state, the reader's first characters of it when
    #: it was long; ``None`` for a value of another type, or one read before the map carried it.
    #: It is what the state showed, never the value's identity: two reads of a running clock are
    #: one value, and no key or comparison reads it.
    text: str | None = None
    #: How many characters the text held when the reader cut it; ``None`` when it is whole.
    text_chars: int | None = None


@dataclass(frozen=True)
class PlaceState:
    state_id: str
    #: The reading that says a play is in this state, as the vocabulary writes an observation
    #: and its expectation; ``None`` for the start of a play.
    reading: Mapping[str, Any] | None
    #: The actions that reach it from the start, as the vocabulary writes them.
    route: tuple[Mapping[str, Any], ...]
    instances: tuple[MappedInstance, ...]
    values: tuple[MappedValue, ...]


@dataclass(frozen=True)
class ReadsAs:
    """An observation that reads a value the map lists under another (#3480, SIP-0117 R5.61), as
    the reader declares it. An observation of ``kind`` that carries ``arguments`` reads, at its
    path, the value the map lists there as ``value_kind`` and ``value_name``. The read lists that
    value at every instance such an observation can read, so a mapped path where no state lists
    one holds nothing for it to read."""

    kind: str
    #: The arguments, beside its path, that say which of the kind's observations it is.
    arguments: tuple[tuple[str, str], ...]
    value_kind: str
    value_name: str

    def reads(self, observe: Observation) -> bool:
        return observe.kind == self.kind and all(
            observe.arguments.get(k) == v for k, v in self.arguments
        )

    @property
    def written(self) -> str:
        """The observation as a refusal names it: its kind, and each argument it carries."""
        return " ".join([self.kind, *(f"{k} {v!r}" for k, v in self.arguments)])


@dataclass(frozen=True)
class PlaceMap:
    reader: str
    baseline_tree: str
    #: Where the read came from (the place's pin, the tool's, when), as the reader names them.
    provenance: Mapping[str, str]
    #: The observation kinds the read lists whole.
    enumerates: frozenset[str]
    #: The reader's actions that act on a control (a click), whose target must be one a player
    #: can act on. Every other action that names a path needs only that path to be there.
    controls: frozenset[str]
    #: Each observation the reader says reads a value the map lists under another (#3480). A
    #: reader that has none says so with an empty list: the key is never left out.
    reads_as: tuple[ReadsAs, ...]
    states: tuple[PlaceState, ...]

    @classmethod
    def from_document(cls, document: Any) -> PlaceMap:
        """A map from its document, read strictly. Raises ``PlaceMapError``."""
        if not isinstance(document, Mapping):
            raise PlaceMapError("a place map is an object")
        keys = {
            "schema", "reader", "baseline_tree", "provenance", "enumerates", "controls",
            "reads_as", "states",
        }  # fmt: skip
        unknown, missing = sorted(set(document) - keys), sorted(keys - set(document))
        if unknown or missing:
            raise PlaceMapError(f"place map: unknown keys {unknown}, missing keys {missing}")
        if document["schema"] != SCHEMA:
            raise PlaceMapError(f"place map: schema is {SCHEMA!r}, not {document['schema']!r}")
        provenance = document["provenance"]
        if not isinstance(provenance, Mapping) or not all(
            isinstance(v, str) for v in provenance.values()
        ):
            raise PlaceMapError("place map: provenance is an object of text")
        states = document["states"]
        if not isinstance(states, list) or not states:
            raise PlaceMapError("place map: states is a non-empty list, the play's start first")
        read = tuple(_state(s, i) for i, s in enumerate(states))
        ids = [s.state_id for s in read]
        if len(set(ids)) != len(ids):
            raise PlaceMapError(f"place map: a state id is named twice ({', '.join(ids)})")
        if read[0].reading is not None or read[0].route:
            raise PlaceMapError(
                f"place map: the first state ({read[0].state_id}) is the play's start, with no "
                "reading and no route"
            )
        for s in read[1:]:
            if s.reading is None:
                raise PlaceMapError(
                    f"place map: state {s.state_id} names no reading that says a play is in it"
                )
        enumerates = frozenset(_texts(document["enumerates"], "enumerates"))
        return cls(
            reader=_text(document, "reader"),
            baseline_tree=_text(document, "baseline_tree"),
            provenance=dict(provenance),
            enumerates=enumerates,
            controls=frozenset(_texts(document["controls"], "controls")),
            reads_as=_reads_as(document["reads_as"], enumerates),
            states=read,
        )

    def listed_for(self, observe: Observation) -> ReadsAs | None:
        """The reader's declaration that ``observe`` reads a value the map lists under another,
        or ``None`` when it reads one under its own kind and name."""
        return next((r for r in self.reads_as if r.reads(observe)), None)

    def require_current(self, baseline_tree: str, reader: str) -> PlaceMap:
        """This map, if it was read on ``baseline_tree`` by ``reader``. Raises
        ``PlaceMapError`` naming both trees: a map of another tree describes another place."""
        if self.baseline_tree != baseline_tree:
            raise PlaceMapError(
                f"the place map was read on tree {self.baseline_tree[:12]}, and the proposal "
                f"changes tree {baseline_tree[:12]}: a map of another tree describes another place"
            )
        if self.reader != reader:
            raise PlaceMapError(
                f"the place map was read by {self.reader}, and this cycle's scenarios are run by "
                f"{reader}"
            )
        return self


def _state(raw: Any, index: int) -> PlaceState:
    if not isinstance(raw, Mapping):
        raise PlaceMapError(f"place map: state {index} is an object")
    keys = {"id", "reading", "route", "instances", "values"}
    unknown, missing = sorted(set(raw) - keys), sorted(keys - set(raw))
    if unknown or missing:
        raise PlaceMapError(f"place map: state {index}: unknown keys {unknown}, missing {missing}")
    state_id = _text(raw, "id")
    reading = raw["reading"]
    if reading is not None and not isinstance(reading, Mapping):
        raise PlaceMapError(f"place map: state {state_id}'s reading is an object or null")
    route = raw["route"]
    if not isinstance(route, list) or not all(isinstance(a, Mapping) for a in route):
        raise PlaceMapError(f"place map: state {state_id}'s route is a list of actions")
    return PlaceState(
        state_id=state_id,
        reading=dict(reading) if reading is not None else None,
        route=tuple(dict(a) for a in route),
        instances=tuple(_instance(i, state_id) for i in _list(raw["instances"], state_id)),
        values=tuple(_value(v, state_id) for v in _list(raw["values"], state_id)),
    )


def _instance(raw: Any, state_id: str) -> MappedInstance:
    where = f"place map: state {state_id}: instance {raw!r}"
    if not isinstance(raw, Mapping):
        raise PlaceMapError(f"{where} is an object")
    for flag in ("visible", "actionable"):
        if raw.get(flag) is not None and not isinstance(raw[flag], bool):
            raise PlaceMapError(f"{where}: {flag} is true, false or null")
    return MappedInstance(
        path=_text(raw, "path"),
        class_name=_text(raw, "class"),
        context=_text(raw, "context"),
        visible=raw.get("visible"),
        actionable=raw.get("actionable"),
    )


def _value(raw: Any, state_id: str) -> MappedValue:
    if not isinstance(raw, Mapping):
        raise PlaceMapError(f"place map: state {state_id}: value {raw!r} is an object")
    value_type = _text(raw, "type")
    if value_type not in VALUE_TYPES:
        raise PlaceMapError(
            f"place map: state {state_id}: value {raw!r}: type is one of {sorted(VALUE_TYPES)}"
        )
    text, chars = raw.get("text"), raw.get("text_chars")
    if text is not None and not isinstance(text, str):
        raise PlaceMapError(f"place map: state {state_id}: value {raw!r}: text is text or absent")
    if chars is not None and (
        text is None or isinstance(chars, bool) or not isinstance(chars, int) or chars <= len(text)
    ):
        raise PlaceMapError(
            f"place map: state {state_id}: value {raw!r}: text_chars is a cut text's length, "
            "more than the text it kept"
        )
    return MappedValue(
        kind=_text(raw, "kind"),
        path=_text(raw, "path"),
        name=str(raw.get("name") or ""),
        value_type=value_type,
        context=_text(raw, "context"),
        text=text,
        text_chars=chars,
    )


def _list(value: Any, state_id: str) -> list:
    if not isinstance(value, list):
        raise PlaceMapError(f"place map: state {state_id}: instances and values are lists")
    return value


def _text(raw: Mapping[str, Any], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PlaceMapError(f"place map: {key!r} is non-empty text")
    return value


def _texts(value: Any, key: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise PlaceMapError(f"place map: {key!r} is a list of names")
    return value


#: What an entry of ``reads_as`` never names: each scenario's own observation says where it reads.
_EACH_OBSERVATIONS_OWN = ("path", "context")


def _reads_as(value: Any, enumerates: frozenset[str]) -> tuple[ReadsAs, ...]:
    """``reads_as`` read strictly: each entry an ``observe`` (the observation as the vocabulary
    writes it, with no path and no context) and the ``value`` it reads (a listed value's ``kind``
    and ``name``). Refused: a kind the read lists whole, which is listed under its own name; and
    two entries one observation could match, which would read it as two values."""
    if not isinstance(value, list):
        raise PlaceMapError("place map: 'reads_as' is a list, empty when the reader names none")
    read: list[ReadsAs] = []
    for raw in value:
        where = f"place map: reads_as entry {raw!r}"
        if not isinstance(raw, Mapping) or set(raw) != {"observe", "value"}:
            raise PlaceMapError(f"{where} is an object of 'observe' and 'value'")
        observe, listed = raw["observe"], raw["value"]
        if (
            not isinstance(observe, Mapping)
            or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in observe.items())
            or "kind" not in observe
        ):
            raise PlaceMapError(f"{where}: observe is an observation's kind and arguments, as text")
        named = sorted(k for k in _EACH_OBSERVATIONS_OWN if k in observe)
        if named:
            raise PlaceMapError(
                f"{where}: observe names {' and '.join(named)}, which is each scenario's own"
            )
        if (
            not isinstance(listed, Mapping)
            or set(listed) != {"kind", "name"}
            or not isinstance(listed["kind"], str)
            or not listed["kind"]
            or not isinstance(listed["name"], str)
        ):
            raise PlaceMapError(f"{where}: value is a listed value's 'kind' and 'name'")
        if observe["kind"] in enumerates:
            raise PlaceMapError(
                f"{where}: the read lists {observe['kind']} whole, so it is listed under its own "
                "name"
            )
        entry = ReadsAs(
            kind=observe["kind"],
            arguments=tuple(sorted((k, v) for k, v in observe.items() if k != "kind")),
            value_kind=listed["kind"],
            value_name=listed["name"],
        )
        for other in read:
            theirs = dict(other.arguments)
            if other.kind == entry.kind and all(theirs.get(k, v) == v for k, v in entry.arguments):
                raise PlaceMapError(
                    f"{where}: one observation could match it and the entry for "
                    f"{other.written}, and would be read as two values"
                )
        read.append(entry)
    return tuple(read)


@dataclass(frozen=True)
class AddedElement:
    """An instance or a value a proposal's footprint adds, as the proposal declares it. An
    instance is named by its ``path`` alone; a value by the observation that reads it (``kind``,
    ``path``, ``name``) and its ``value_type``. What an added instance holds is added with it.
    ``context`` names the one context it's added in; without one, it's added in every context."""

    path: str
    kind: str = ""
    name: str = ""
    value_type: str = ""
    context: str = ""

    @property
    def is_value(self) -> bool:
        return bool(self.kind)

    def reaches(self, context: str | None) -> bool:
        """Whether it's added in ``context`` (``None``: an action's target, which names none)."""
        return not self.context or context is None or self.context == context


@dataclass(frozen=True)
class PlaceFinding:
    """One way a scenario reaches past the map. ``kind`` is ``unmapped``, ``mistyped`` or
    ``not_actionable``."""

    kind: str
    detail: str


def normalized(path: str) -> str:
    """A path as the map writes it: ``game.`` is the datamodel itself, so it is left off."""
    return path[len("game.") :] if path.startswith("game.") else path


def place_findings(
    declaration: ScenarioDeclaration,
    place_map: PlaceMap,
    adds: Sequence[AddedElement] = (),
) -> list[PlaceFinding]:
    """Every way ``declaration`` reaches past ``place_map`` and the elements its proposal adds
    (2.8.1 item 4's reachability rule, made mechanical):
    - a path an observation reads, in its context, that no state holds and nothing adds;
    - a value of a kind the map lists whole that no state lists at that path and nothing adds;
    - the same of an observation the reader says reads a listed value (``reads_as``, #3480): a
      container asked for its text, where the text is listed at the labels under it;
    - a comparison whose value's type isn't the type the map, or the proposal's own addition,
      gives the value it reads; and ``greater_than`` or ``less_than`` on one that isn't a number;
    - an action's target (its ``path``) that no state holds as actionable, and nothing adds.

    A passing check doesn't make the scenario sound: it says only that what it reads is there."""
    index = _Index(place_map)
    findings: list[PlaceFinding] = []
    for where, action in _actions(declaration):
        findings.extend(_action_findings(where, action, index, adds))
        waited = _waited(action)
        if waited is not None:
            findings.extend(_observation_findings(where, *waited, index, adds))
        elif action.action == READING_ACTION:
            # R5.41: a named reading is an observation in its own right; its value's kind is
            # what a comparison with it is typed by.
            observe = _observation_of(action)
            if observe is not None:
                findings.extend(
                    _observation_findings(where, observe, Expectation(ExpectOp.ABSENT), index, adds)
                )
    readings = {
        str(action.arguments.get("name")): observe
        for _where, action in _actions(declaration)
        if action.action == READING_ACTION and (observe := _observation_of(action)) is not None
    }
    for a in declaration.assertions:
        findings.extend(
            _observation_findings(f"assertion {a.assertion_id}", a.observe, a.expect, index, adds)
        )
        earlier = readings.get(a.expect.reading)
        if a.expect.op is ExpectOp.CHANGED_BY and earlier is not None:
            # A change needs a number at both ends: the reading's value is typed as well.
            findings.extend(
                f
                for f in _observation_findings(
                    f"assertion {a.assertion_id}'s reading {a.expect.reading!r}",
                    earlier,
                    a.expect,
                    index,
                    adds,
                )  # fmt: skip
                if f.kind == "mistyped"
            )
    return findings


class _Index:
    def __init__(self, place_map: PlaceMap) -> None:
        self.place_map = place_map
        self.instances: dict[tuple[str, str], list[tuple[str, MappedInstance]]] = {}
        self.values: dict[tuple[str, str, str, str], set[str]] = {}
        for state in place_map.states:
            for i in state.instances:
                self.instances.setdefault((i.context, i.path), []).append((state.state_id, i))
            for v in state.values:
                self.values.setdefault((v.context, v.kind, v.path, v.name), set()).add(v.value_type)

    def paths(self, context: str | None) -> list[str]:
        return sorted({p for c, p in self.instances if context is None or c == context})

    def held(self, context: str | None, path: str) -> list[tuple[str, MappedInstance]]:
        return [
            entry
            for (c, p), entries in self.instances.items()
            if p == path and (context is None or c == context)
            for entry in entries
        ]

    def under(self, context: str, kind: str, name: str, path: str) -> list[str]:
        """Each path below ``path`` where some state lists that value in ``context``, the
        nearest first."""
        below = {
            p
            for (c, k, p, n) in self.values
            if (c, k, n) == (context, kind, name) and p.startswith(path + ".")
        }
        return sorted(below, key=lambda p: (p.count("."), p))


def _actions(declaration: ScenarioDeclaration) -> Iterable[tuple[str, Action]]:
    for n, action in enumerate(declaration.setup, 1):
        yield f"setup {n} ({action.action})", action
    for n, action in enumerate(declaration.steps, 1):
        yield f"step {n} ({action.action})", action


def _observation_of(action: Action) -> Observation | None:
    raw = next(
        (v for v in action.arguments.values() if isinstance(v, Mapping) and "kind" in v), None
    )
    if raw is None:
        return None
    return Observation(
        str(raw["kind"]),
        str(raw.get("context") or ""),
        {k: v for k, v in raw.items() if k not in ("kind", "context")},
    )


def _waited(action: Action) -> tuple[Observation, Expectation] | None:
    """The observation and expectation an action waits on (``wait_until``), read from its
    arguments as the reader already accepted them: one argument that is an observation (it names
    its ``kind``) and one that is an expectation (it names its ``op``)."""
    observations = [v for v in action.arguments.values() if isinstance(v, Mapping) and "kind" in v]
    expectations = [v for v in action.arguments.values() if isinstance(v, Mapping) and "op" in v]
    if len(observations) != 1 or len(expectations) != 1:
        return None
    raw, expect = observations[0], expectations[0]
    observe = Observation(
        str(raw["kind"]),
        str(raw.get("context") or ""),
        {k: v for k, v in raw.items() if k not in ("kind", "context")},
    )
    return observe, Expectation(ExpectOp(expect["op"]), expect.get("value"))


def _listed(place_map: PlaceMap, observe: Observation) -> tuple[ReadsAs | None, str, str]:
    """The value ``observe`` reads, as the map lists it: the reader's declaration when it reads
    one listed under another observation (#3480), and the listed value's kind and name. With no
    declaration, a value is listed under its own observation's kind and name."""
    declared = place_map.listed_for(observe)
    if declared is not None:
        return declared, declared.value_kind, declared.value_name
    return None, observe.kind, str(observe.arguments.get("name") or "")


def _added_instance(path: str, adds: Sequence[AddedElement], context: str | None = None) -> bool:
    return any(
        not a.is_value and a.reaches(context) and (path == a.path or path.startswith(a.path + "."))
        for a in adds
    )


def _added_value(kind: str, path: str, name: str, context: str, adds: Sequence[AddedElement]):
    return next(
        (
            a
            for a in adds
            if a.is_value and a.reaches(context) and (a.kind, a.path, a.name) == (kind, path, name)
        ),
        None,
    )


def is_added(
    adds: Sequence[AddedElement],
    path: str,
    *,
    context: str | None = None,
    kind: str = "",
    name: str = "",
) -> bool:
    """Whether what a path names, or the value an observation reads there, is one the proposal
    says its footprint adds (SIP-0109 §24ed, the 2.10 plan's item 10): under an added instance, or
    the added value itself, in ``context``."""
    path = normalized(path)
    return _added_instance(path, adds, context) or (
        bool(kind) and _added_value(kind, path, name, context or "", adds) is not None
    )


def _nearest(path: str, candidates: list[str]) -> str:
    close = difflib.get_close_matches(path, candidates, n=3, cutoff=0.6)
    return f" The map's nearest: {', '.join(close)}." if close else ""


def _action_findings(
    where: str, action: Action, index: _Index, adds: Sequence[AddedElement]
) -> list[PlaceFinding]:
    target = action.arguments.get("path")
    if not isinstance(target, str):
        return []
    path = normalized(target)
    if _added_instance(path, adds):
        return []
    held = index.held(None, path)
    if not held:
        return [
            PlaceFinding(
                "unmapped",
                f"{where} names {target}, which no state of the place holds and the proposal "
                f"doesn't add.{_nearest(path, index.paths(None))}",
            )
        ]
    if action.action not in index.place_map.controls:
        # A move to a part, say: the part must be there, and acting on it isn't the question.
        return []
    if not any(i.actionable for _, i in held):
        states = ", ".join(f"{s} ({'shown' if i.visible else 'not shown'})" for s, i in held)
        return [
            PlaceFinding(
                "not_actionable",
                f"{where} acts on {target}, which exists but can't be acted on in any state of "
                f"the place: {states}",
            )
        ]
    return []


#: How many paths a finding names of those under a path that hold the value it read for.
_NAMED_UNDER = 6


def _observation_findings(
    where: str,
    observe: Observation,
    expect: Expectation,
    index: _Index,
    adds: Sequence[AddedElement],
) -> list[PlaceFinding]:
    raw = observe.arguments.get("path")
    if not isinstance(raw, str):
        return []
    path, context = normalized(raw), observe.context
    name = str(observe.arguments.get("name") or "")
    # #3480: an observation the reader says reads a listed value is checked as that value.
    declared, kind, listed = _listed(index.place_map, observe)
    # A proposal may name the value it adds either way: as its observation, or as it is listed.
    added = _added_value(observe.kind, path, name, context, adds) or (
        _added_value(kind, path, listed, context, adds) if declared else None
    )
    reads = f"{where} reads {observe.kind} {raw}{f' {name!r}' if name else ''} in {context}"
    if not (added or _added_instance(path, adds, context) or index.held(context, path)):
        elsewhere = [s for s, _ in index.held(None, path)]
        hint = (
            f" The map holds it in another context, in {', '.join(sorted(set(elsewhere)))}."
            if elsewhere
            else _nearest(path, index.paths(context))
        )
        return [
            PlaceFinding(
                "unmapped",
                f"{reads}: no state of the place holds that path there, and the proposal doesn't "
                f"add it.{hint}",
            )
        ]
    types = {added.value_type} if added else index.values.get((context, kind, path, listed))
    if not types:
        if _added_instance(path, adds, context):
            return []
        below = index.under(context, kind, listed, path)
        if declared is not None:
            classes = " or ".join(sorted({i.class_name for _s, i in index.held(context, path)}))
            return [
                PlaceFinding(
                    "unmapped",
                    f"{reads}: {declared.written} reads what the map lists as {kind} "
                    f"{listed!r}, and no state of the place lists one at that path, which the "
                    f"map holds as {classes}, and the proposal doesn't add one."
                    + (_under(below) or " Nothing under it holds one."),
                )
            ]
        if observe.kind in index.place_map.enumerates:
            return [
                PlaceFinding(
                    "unmapped",
                    f"{reads}: the place sets no such value there in any state, and the proposal "
                    "doesn't add it" + (f".{_under(below)}" if below else ""),
                )
            ]
        return []
    return _type_findings(reads, expect, types)


def _under(below: list[str]) -> str:
    """The hint that names where the value is, under the path a scenario read it at."""
    if not below:
        return ""
    named = ", ".join(below[:_NAMED_UNDER])
    if len(below) <= _NAMED_UNDER:
        return f" Under it, {'this holds' if len(below) == 1 else 'these hold'} one: {named}."
    return f" Under it, {len(below)} hold one, the nearest: {named}."


def _type_findings(reads: str, expect: Expectation, types: set[str]) -> list[PlaceFinding]:
    if expect.op in (ExpectOp.ABSENT, ExpectOp.CHANGED, ExpectOp.UNCHANGED):
        return []
    if expect.op is ExpectOp.CHANGED_BY:
        # R5.41: a change is a number's. Text is numbered only as `as` declares, never inferred.
        if (
            NUMBER in types
            or (TEXT in types and expect.numbering)
            or (OTHER in types and expect.numbering)
        ):
            return []
        why = (
            "text with no `as` saying how it's numbered"
            if TEXT in types
            else " or ".join(sorted(types))
        )
        return [
            PlaceFinding(
                "mistyped",
                f"{reads} with changed_by, and the place holds that value as {why}: a change is "
                "a number's",
            )
        ]
    shown = " or ".join(sorted(types))
    if expect.op in _NUMERIC and NUMBER not in types:
        return [
            PlaceFinding(
                "mistyped",
                f"{reads} with {expect.op}, and the place holds that value as {shown}, not a "
                "number",
            )
        ]
    given = _type_of(expect.value)
    readable = types | ({TEXT} if OTHER in types else set())
    if expect.op is ExpectOp.CONTAINS:
        if TEXT not in readable:
            return [
                PlaceFinding(
                    "mistyped",
                    f"{reads} with contains, and the place holds that value as {shown}, not text",
                )
            ]
        return []
    if given not in readable:
        return [
            PlaceFinding(
                "mistyped",
                f"{reads} and compares it with {expect.value!r} ({given}), and the place holds "
                f"that value as {shown}",
            )
        ]
    return []


def _type_of(value: Any) -> str:
    if isinstance(value, bool):
        return BOOLEAN
    if isinstance(value, (int, float)):
        return NUMBER
    return TEXT


@dataclass(frozen=True)
class DigitsInAReadout:
    """A check for the ruler to read (#3480 part 3, SIP-0117 R5.61): an assertion that
    ``contains`` a number's digits, on a value whose text held more than one number when
    ``state_id`` was read."""

    assertion_id: str
    digits: str
    state_id: str
    text: str
    numbers: int


#: A number as a readout writes one: digits, with a separator inside them (``1,200``, ``0:42``).
_A_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")


def digits_in_a_readout(
    declaration: ScenarioDeclaration, place_map: PlaceMap
) -> list[DigitsInAReadout]:
    """Each assertion of ``declaration`` that checks for a number's digits with ``contains``, on
    a value the map read as a text holding more than one number, with the first state that read
    it so. Such a check also passes on a longer number and on the other one (``12`` is in
    ``3 / 120`` and in ``12 / 40``), and no operator of a reader's anchors an end of a text.

    It refuses nothing. Whether something else in the proposal pins the number is a reading of
    its other criteria, which is the ruling's, so this is what the ruler is shown."""
    texts: dict[tuple[str, str, str, str], list[tuple[str, str]]] = {}
    for state in place_map.states:
        for v in state.values:
            if v.text is not None:
                texts.setdefault((v.context, v.kind, v.path, v.name), []).append(
                    (state.state_id, v.text)
                )
    found = []
    for a in declaration.assertions:
        digits, raw = a.expect.value, a.observe.arguments.get("path")
        if (
            a.expect.op is not ExpectOp.CONTAINS
            or not isinstance(digits, str)
            or not _A_NUMBER.fullmatch(digits.strip())
            or not isinstance(raw, str)
        ):
            continue
        _declared, kind, name = _listed(place_map, a.observe)
        for state_id, text in texts.get((a.observe.context, kind, normalized(raw), name), ()):
            numbers = len(_A_NUMBER.findall(text))
            if numbers > 1:
                found.append(
                    DigitsInAReadout(a.assertion_id, digits.strip(), state_id, text, numbers)
                )
                break
    return found


def state_lines(place_map: PlaceMap) -> list[str]:
    """Each state as the proposer is shown it: its id, the reading that says a play is in it,
    and its route from the start."""
    lines = []
    for s in place_map.states:
        if s.reading is None:
            lines.append(f"- `{s.state_id}`: the start of a play")
            continue
        route = "; ".join(_compact(a) for a in s.route) or "nothing: it holds at the start"
        lines.append(f"- `{s.state_id}`: read as `{_compact(s.reading)}`; reached by {route}")
    return lines


def instance_lines(place_map: PlaceMap) -> list[str]:
    """Each instance once, by its context and path, with its class and what it is in each state
    that holds it: shown or not, actionable or not, where the question applies."""
    order = [s.state_id for s in place_map.states]
    held: dict[tuple[str, str], dict[str, MappedInstance]] = {}
    for s in place_map.states:
        for i in s.instances:
            held.setdefault((i.context, i.path), {})[s.state_id] = i
    return [_instance_line(key, by_state, order) for key, by_state in sorted(held.items())]


@dataclass(frozen=True)
class _Found:
    """One value across a map's states: its types, the states that set it, and its text at each
    state that read one (#3480)."""

    types: set[str]
    states: list[str]
    texts: dict[str, MappedValue]


def _found_values(place_map: PlaceMap) -> dict[tuple[str, str, str, str], _Found]:
    found: dict[tuple[str, str, str, str], _Found] = {}
    for s in place_map.states:
        for v in s.values:
            entry = found.setdefault((v.context, v.kind, v.path, v.name), _Found(set(), [], {}))
            entry.types.add(v.value_type)
            entry.states.append(s.state_id)
            if v.text is not None:
                entry.texts[s.state_id] = v
    return found


def value_lines(place_map: PlaceMap) -> list[str]:
    """Each value once, by the observation that reads it, with its type and the states that set
    it, and a text value's text as each state read it (#3480)."""
    order = [s.state_id for s in place_map.states]
    found = _found_values(place_map)
    return [_value_line(key, found[key], order) for key in sorted(found)]


#: The proposer's view's budget, in characters of the instances and values it lists. A map
#: read from a whole place holds far more (the first played product's, about 13,000 instances a state).
VIEW_CHARS = 30_000
#: How many names of a path name the container an instance or value the view leaves out is
#: counted under, and how many containers it names before it sums the rest.
CONTAINER_DEPTH = 3
OMITTED_CONTAINERS = 40


@dataclass(frozen=True)
class MapView:
    """What the proposer is shown of a map: a selection within ``VIEW_CHARS``, and a count of
    what it leaves out, by container. The check reads the whole map, never the view."""

    instance_lines: tuple[str, ...]
    value_lines: tuple[str, ...]
    omitted_lines: tuple[str, ...]
    listed_instances: int
    listed_values: int
    omitted_instances: int
    omitted_values: int


def map_view(place_map: PlaceMap, budget: int = VIEW_CHARS) -> MapView:
    """The proposer's view of ``place_map``. It lists, while its lines fit ``budget``, in this
    order:
    1. each instance a player can act on in some state;
    2. each instance shown or not that sits under none that is (a screen), and what each label
       shown in some state reads (#3480);
    3. each value of a kind the map lists whole, the client's first, shorter paths first;
    4. every other instance shown or not, shallower first;
    5. every other value, then every other instance, shallower first.
    Each is listed once, as ``instance_lines`` and ``value_lines`` write it, sorted. What doesn't
    fit is counted by its container (its path's first ``CONTAINER_DEPTH`` names), the largest
    first."""
    return _Selection(place_map).view(budget)


_InstanceKey = tuple[str, str]
_ValueKey = tuple[str, str, str, str]


class _Selection:
    def __init__(self, place_map: PlaceMap) -> None:
        self.place_map = place_map
        self.order = [s.state_id for s in place_map.states]
        self.held: dict[_InstanceKey, dict[str, MappedInstance]] = {}
        for st in place_map.states:
            for i in st.instances:
                self.held.setdefault((i.context, i.path), {})[st.state_id] = i
        self.found = _found_values(place_map)
        self.gui = {
            k for k, by in self.held.items() if any(e.visible is not None for e in by.values())
        }
        self.shown = {k for k, by in self.held.items() if any(e.visible for e in by.values())}

    def _instance_rank(self, key: _InstanceKey) -> tuple:
        context, path = key
        parts = path.split(".")
        if any(e.actionable is not None for e in self.held[key].values()):
            tier = 0
        elif key in self.gui:
            under = any((context, ".".join(parts[:n])) in self.gui for n in range(1, len(parts)))
            tier = 3 if under else 1
        else:
            tier = 5
        return (tier, len(parts), key)

    def _value_rank(self, key: _ValueKey) -> tuple:
        context, kind, path, _ = key
        if self.found[key].texts and (context, path) in self.shown:
            # #3480: what a label on screen reads is what a readout's check is written from; a
            # whole place's attributes would otherwise fill the budget before any of it.
            tier = 1
        else:
            tier = 2 if kind in self.place_map.enumerates else 4
        return (tier, context != "client", path.count("."), key)

    def view(self, budget: int) -> MapView:
        ranked = sorted(
            [(self._instance_rank(k), _instance_line(k, self.held[k], self.order), k, True)
             for k in self.held]
            + [(self._value_rank(k), _value_line(k, self.found[k], self.order), k, False)
               for k in self.found]
        )  # fmt: skip
        listed_i: dict[Any, str] = {}
        listed_v: dict[Any, str] = {}
        used = 0
        for _, line, key, is_instance in ranked:
            if used + len(line) + 1 <= budget:
                used += len(line) + 1
                (listed_i if is_instance else listed_v)[key] = line
        return MapView(
            instance_lines=tuple(listed_i[k] for k in sorted(listed_i)),
            value_lines=tuple(listed_v[k] for k in sorted(listed_v)),
            omitted_lines=self._omitted(listed_i, listed_v),
            listed_instances=len(listed_i),
            listed_values=len(listed_v),
            omitted_instances=len(self.held) - len(listed_i),
            omitted_values=len(self.found) - len(listed_v),
        )

    def _omitted(self, listed_i: Mapping, listed_v: Mapping) -> tuple[str, ...]:
        classes: dict[str, Counter[str]] = {}
        values: Counter[str] = Counter()
        for key, by in self.held.items():
            if key not in listed_i:
                c = classes.setdefault(_container(key[1]), Counter())
                c[next(iter(by.values())).class_name] += 1
        for vkey in self.found:
            if vkey not in listed_v:
                values[_container(vkey[2])] += 1
        containers = sorted(
            set(classes) | set(values),
            key=lambda c: (-(sum(classes.get(c, Counter()).values()) + values[c]), c),
        )
        lines = [
            _omitted_line(c, classes.get(c, Counter()), values[c])
            for c in containers[:OMITTED_CONTAINERS]
        ]
        rest = containers[OMITTED_CONTAINERS:]
        if rest:
            lines.append(
                f"- and {len(rest)} more containers, holding "
                f"{sum(sum(classes.get(c, Counter()).values()) for c in rest)} instances and "
                f"{sum(values[c] for c in rest)} values"
            )
        return tuple(lines)


def _container(path: str) -> str:
    return ".".join(path.split(".")[:CONTAINER_DEPTH])


def _omitted_line(container: str, classes: Counter[str], values: int) -> str:
    parts = []
    if classes:
        shown = ", ".join(f"{name} {n}" for name, n in classes.most_common(3))
        more = "" if len(classes) <= 3 else ", …"
        parts.append(f"{sum(classes.values())} instances ({shown}{more})")
    if values:
        parts.append(f"{values} values")
    return f"- `{container}`: {' and '.join(parts)}"


def _instance_line(
    key: tuple[str, str], by_state: Mapping[str, MappedInstance], order: Sequence[str]
) -> str:
    context, path = key
    first = next(iter(by_state.values()))
    flags = [f"{state} {_flags(by_state[state])}".rstrip() for state in order if state in by_state]
    everywhere = len(by_state) == len(order) and all(not _flags(e) for e in by_state.values())
    where = "" if everywhere else ": " + "; ".join(flags)
    return f"- `{path}` {first.class_name}, {context}{where}"


def _value_line(key: tuple[str, str, str, str], found: _Found, order: Sequence[str]) -> str:
    context, kind, path, name = key
    states = found.states
    where = "" if len(states) == len(order) else f"; in {', '.join(states)}"
    named = f" `{name}`" if name else ""
    line = f"- {kind} `{path}`{named}: {' or '.join(sorted(found.types))}, {context}{where}"
    return line + _reads(found.texts, order)


def _reads(texts: Mapping[str, MappedValue], order: Sequence[str]) -> str:
    """#3480: what a text value read, at each state that read it, in the states' order: once
    where every such state read the same."""
    if not texts:
        return ""
    shown = {state: _shown_text(v) for state, v in texts.items()}
    if len(set(shown.values())) == 1:
        return f"; reads {next(iter(shown.values()))}"
    return "; reads " + ", ".join(f"{shown[state]} at {state}" for state in order if state in shown)


def _shown_text(v: MappedValue) -> str:
    quoted = json.dumps(v.text, ensure_ascii=False)
    if v.text_chars is None:
        return quoted
    return f"{quoted} (its first {len(v.text or '')} of {v.text_chars} characters)"


def _flags(i: MappedInstance) -> str:
    parts = []
    if i.visible is not None:
        parts.append("shown" if i.visible else "not shown")
    if i.actionable is not None:
        parts.append("actionable" if i.actionable else "not actionable")
    return ", ".join(parts)


def _compact(document: Mapping[str, Any]) -> str:
    return json.dumps(document, separators=(",", ":"), sort_keys=True)


#: A place's declared states (R5.39): the reading that says a play has started, where the owner
#: declares one, and each state past the start with its reading and its route. The map's read
#: plays each.
STATES_SCHEMA = "squadops.place_states/1"
#: /2 (#3475, SIP-0117 R5.49) also names the place itself: ``place``, the non-script baseline
#: digest of the place the Project plays on, which every play's request pins and a worker that
#: holds another refuses. /1 is still read, and pins none.
STATES_SCHEMA_PINNED = "squadops.place_states/2"
#: The place a /2 declaration names: a sha256, as the harness's baseline program reads it.
_PLACE = "place"
_PLACE_DIGEST = re.compile(r"^[0-9a-f]{64}$")
#: What a map's cache is keyed on when its Project declares no states (R5.46): a value of its
#: own, never the digest of an empty declaration.
START_ONLY = "start-only/1"
#: A map's provenance says how its start was known (R5.46): by the declared reading, or by
#: the provider's own wait for a play to start, which a title or loading screen can precede.
STARTED_BY = "started_by"
STARTED_BY_READING = "the declared ready reading"
STARTED_BY_PROVIDER = "the provider's own start of a play"
#: The play's start, the map's first state.
START = "start"
#: A declaration's optional key for the reading that says a play has started.
_READY = "ready"
#: The one assertion of a state's read: the reading that says the play is in the state.
IN_STATE = "in-state"
#: How long a state's read waits for the play to start, and for each state's reading.
READING_DEADLINE_S = 30


@dataclass(frozen=True)
class DeclaredState:
    state_id: str
    #: ``{observe, expect}``, as a ``wait_until`` writes them.
    reading: Mapping[str, Any]
    route: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class PlaceStates:
    """The states a place's map is read in, as the product's owner declares them: bounded, each
    reached from the start of a play by its route, in the reader's vocabulary."""

    #: ``None`` where none is declared: the provider's own start of a play is the start.
    ready: Mapping[str, Any] | None
    states: tuple[DeclaredState, ...]
    #: The place the Project plays on (/2, #3475): what each play's request pins. Empty for a
    #: /1 declaration and for a Project that declares none, which pin no place.
    place: str = ""

    @classmethod
    def start_only(cls) -> PlaceStates:
        """What a Project that declares no states has (R5.46): the start of a play, and nothing
        past it."""
        return cls(ready=None, states=())

    @property
    def started_by(self) -> str:
        return STARTED_BY_READING if self.ready is not None else STARTED_BY_PROVIDER

    @classmethod
    def from_document(cls, document: Any) -> PlaceStates:
        """The declaration, read strictly. Raises ``PlaceMapError``."""
        if not isinstance(document, Mapping):
            raise PlaceMapError("a place's states are an object")
        schema = document.get("schema")
        if schema not in (STATES_SCHEMA, STATES_SCHEMA_PINNED):
            raise PlaceMapError(
                f"place states: schema is {STATES_SCHEMA_PINNED!r}, or {STATES_SCHEMA!r} with no "
                "place pinned"
            )
        pinned = schema == STATES_SCHEMA_PINNED
        keys = {"schema", _READY, "states", *((_PLACE,) if pinned else ())}
        unknown = sorted(set(document) - keys)
        missing = sorted(keys - {_READY} - set(document))
        if unknown or missing:
            raise PlaceMapError(f"place states: unknown keys {unknown}, missing keys {missing}")
        place = document[_PLACE] if pinned else ""
        if pinned and not (isinstance(place, str) and _PLACE_DIGEST.match(place)):
            raise PlaceMapError(
                "place states: place is the place's non-script baseline digest, 64 lowercase hex "
                f"characters, and {place!r} isn't"
            )
        states = document["states"]
        if not isinstance(states, list):
            raise PlaceMapError("place states: states is a list, each past the start of a play")
        declared = tuple(_declared(s) for s in states)
        ids = [START, *(s.state_id for s in declared)]
        if len(set(ids)) != len(ids):
            raise PlaceMapError(
                f"place states: a state id is named twice, or a state is named {START!r}, the "
                f"start of a play ({', '.join(ids)})"
            )
        ready = _reading(document[_READY], _READY) if _READY in document else None
        return cls(ready=ready, states=declared, place=place)

    def scenarios(self, reader: str) -> list[tuple[str, Mapping[str, Any] | None, dict]]:
        """Each state's read as a scenario for ``reader``, the start first: its id, its reading
        (``None`` for the start), and the scenario. Its setup waits for the play to start, where
        a ``ready`` reading is declared, takes the state's route, and waits for its reading. Its
        one assertion is the reading.

        The start of states with no ``ready`` asserts nothing (R5.46): the provider's own start
        of a play is its condition, and a play that didn't start doesn't complete."""
        out: list[tuple[str, Mapping[str, Any] | None, dict]] = [
            (START, None, _state_scenario(START, self.ready, (), self.ready, reader))
        ]
        for s in self.states:
            out.append(
                (s.state_id, s.reading, _state_scenario(s.state_id, s.reading, s.route,
                                                         self.ready, reader))
            )  # fmt: skip
        return out


def _declared(raw: Any) -> DeclaredState:
    if not isinstance(raw, Mapping) or set(raw) != {"id", "reading", "route"}:
        raise PlaceMapError(f"place states: {raw!r} is an object of id, reading and route")
    route = raw["route"]
    if not isinstance(route, list) or not route or not all(isinstance(a, Mapping) for a in route):
        raise PlaceMapError(
            f"place states: state {raw['id']!r}'s route is a non-empty list of actions: a state "
            "reached by no action is the start's"
        )
    return DeclaredState(
        state_id=_text(raw, "id"),
        reading=_reading(raw["reading"], f"state {raw['id']!r}'s reading"),
        route=tuple(dict(a) for a in route),
    )


def _reading(raw: Any, where: str) -> dict[str, Any]:
    if (
        not isinstance(raw, Mapping)
        or set(raw) != {"observe", "expect"}
        or not all(isinstance(v, Mapping) for v in raw.values())
    ):
        raise PlaceMapError(f"place states: {where} is an object of observe and expect")
    return {"observe": dict(raw["observe"]), "expect": dict(raw["expect"])}


def _state_scenario(
    state_id: str,
    reading: Mapping[str, Any] | None,
    route: Sequence[Mapping[str, Any]],
    ready: Mapping[str, Any] | None,
    reader: str,
) -> dict:
    """``reading`` is ``None`` only for the start of states with no ``ready``."""

    def wait(r: Mapping[str, Any]) -> dict:
        return {"action": "wait_until", **r, "deadline_s": READING_DEADLINE_S}

    setup = [*([wait(ready)] if ready is not None else []), *(dict(a) for a in route)]
    if route and reading is not None:
        setup.append(wait(reading))
    return {
        "schema": "squadops.scenario/1",
        "scenario_id": state_id,
        "reader": reader,
        "setup": setup,
        "steps": [],
        "assertions": [{"id": IN_STATE, **reading}] if reading is not None else [],
        # Named even where none is declared: a name is checked as text, and against nothing.
        "named_assertion": IN_STATE,
    }


def assembled_map(
    *,
    reader: str,
    baseline_tree: str,
    provenance: Mapping[str, str],
    enumerates: Sequence[str],
    controls: Sequence[str],
    reads_as: Sequence[Mapping[str, Any]],
    reads: Sequence[tuple[str, Mapping[str, Any] | None, Sequence[Mapping[str, Any]], Mapping]],
) -> dict:
    """The map's document from each state's read: its id, reading, route, and what the read
    holds (``instances`` and ``values``). Read back by ``PlaceMap.from_document``, so a map that
    would be refused is never written. Raises ``PlaceMapError``."""
    document = {
        "schema": SCHEMA,
        "reader": reader,
        "baseline_tree": baseline_tree,
        "provenance": dict(provenance),
        "enumerates": list(enumerates),
        "controls": list(controls),
        # As the reader declared it, whole. The read-back below refuses what isn't a list of
        # entries, so nothing but a caller's tuple is made into one here.
        "reads_as": list(reads_as) if isinstance(reads_as, tuple) else reads_as,
        "states": [
            {
                "id": state_id,
                "reading": dict(reading) if reading is not None else None,
                "route": [dict(a) for a in route],
                "instances": list(held["instances"]),
                "values": list(held["values"]),
            }
            for state_id, reading, route, held in reads
        ],
    }
    PlaceMap.from_document(document)
    return document


#: A state read's evidence (R5.39): its instances and values as JSON, gzipped and base64-encoded,
#: in as many parts as the evidence limit needs, each named ``place_state.<n>-of-<total>.gz.b64``.
#: A whole place's state is about 4 MB as JSON and 200 KB as one part (the first played product, 2026-11-29).
STATE_EVIDENCE_PREFIX = "place_state."
STATE_EVIDENCE_MEDIA_TYPE = "application/gzip+base64"


def state_evidence_parts(held: Mapping[str, Any], limit: int) -> list[tuple[str, str]]:
    """``held`` (a state read's ``instances``, ``values``, ``skipped``, ``enumerates``,
    ``controls`` and ``reads_as``) as evidence parts,
    each at most ``limit`` bytes: ``(name, content)``, in order."""
    packed = base64.b64encode(
        gzip.compress(json.dumps(held, separators=(",", ":")).encode(), mtime=0)
    ).decode()
    chunks = [packed[i : i + limit] for i in range(0, len(packed), limit)] or [""]
    return [
        (f"{STATE_EVIDENCE_PREFIX}{n}-of-{len(chunks)}.gz.b64", chunk)
        for n, chunk in enumerate(chunks, 1)
    ]


def state_from_evidence(parts: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """A state read from its evidence parts, ``(name, content)`` in any order, among any other
    evidence. Raises ``PlaceMapError`` for a part missing, repeated or of another read's count,
    or content that doesn't decode to a state's instances, values and skipped paths."""
    found: dict[int, str] = {}
    totals: set[int] = set()
    for name, content in parts:
        m = _PART.fullmatch(name)
        if m is None:
            continue
        n, total = int(m.group(1)), int(m.group(2))
        if n in found:
            raise PlaceMapError(f"the state read's evidence part {n} came twice")
        found[n] = content
        totals.add(total)
    if len(totals) != 1 or sorted(found) != list(range(1, next(iter(totals)) + 1)):
        raise PlaceMapError(
            f"the state read's evidence parts don't add up: parts {sorted(found)} of "
            f"{sorted(totals) or 'none'}"
        )
    try:
        held = json.loads(
            gzip.decompress(base64.b64decode("".join(found[n] for n in sorted(found))))
        )
    except (ValueError, OSError) as e:
        raise PlaceMapError(f"the state read's evidence doesn't decode: {e}") from None
    if not isinstance(held, dict):
        raise PlaceMapError(
            "the state read's evidence isn't a state's instances, values, skipped paths and the "
            "reader's declarations"
        )
    missing, unknown = sorted(_STATE_KEYS - set(held)), sorted(set(held) - _STATE_KEYS)
    if missing or unknown:
        # Named, so a worker built before a declaration (or after one this runtime doesn't read)
        # is told apart from a read that came back as something else.
        raise PlaceMapError(
            "the state read's evidence isn't a state's instances, values, skipped paths and the "
            f"reader's declarations: it lacks {missing or 'nothing'} and holds "
            f"{unknown or 'nothing'} beside them"
        )
    return held


#: What a state read holds: its instances, its values, the paths it couldn't address, and the
#: reader's own declarations: the observation kinds its read lists whole (``enumerates``), its
#: actions that act on a control (``controls``), and each observation that reads a value listed
#: under another (``reads_as``, #3480).
_STATE_KEYS = frozenset({"instances", "values", "skipped", "enumerates", "controls", "reads_as"})
_PART = re.compile(re.escape(STATE_EVIDENCE_PREFIX) + r"(\d+)-of-(\d+)\.gz\.b64")
