"""Mechanical checks of a scenario criterion's shape at the proposal seam (SIP-0109 §24ej; the 2.10
plan's item 10, #3338), beside the place map's path check (SIP-0117 R5.39), before a person reads
the proposal.

Each of 2.9's certification rehearsals returned an increment's first proposal on at least one
of these, and the ruler's first read missed one (rehearsal 2, amendment 13g). They are rules, so
a rule catches them, and the ruling keeps the judgement.

**On an element the footprint adds** (the proposal's ``adds``), three shapes can't be checked on
the baseline, where the element isn't there:
- a ``not_equals`` on it: an absent instance meets ``not_equals``, so it passes on the baseline;
- a setup action that needs it, a click on it or a wait on it: the baseline's setup fails, and
  the criterion can't be checked there;
- a precondition on it (an assertion other than the named one): what must hold on the baseline
  can't be the change's.

**A named reading that repeats its own wait:** the named assertion reads exactly what a step's
``wait_until`` waited for, after a step that holds a key. A held key is the scenario's time
passing, and the wait's deadline then decides the reading, never the time held: 2.9's case 1
B-2 held a key, waited for the clock's text and read the same text, so any clock that reached it
within the deadline passed. A wait for an effect that isn't timed (a click, then a door) isn't
refused.

A passing check doesn't make a scenario sound. The ruling still reads it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from squadops.remote_execution.place_map import AddedElement, is_added
from squadops.remote_execution.scenario import (
    Action,
    ExpectOp,
    Observation,
    ScenarioDeclaration,
)

#: The vocabulary's word for an action that lets time pass with a key held, and for a wait.
_HOLD, _WAIT = "hold_key", "wait_until"


@dataclass(frozen=True)
class ShapeFinding:
    """One shape the seam refuses. ``kind`` is ``not_equals_on_added``, ``unchanged_on_added``
    (SIP-0117 R5.41), ``setup_needs_added``, ``precondition_on_added`` or
    ``reading_repeats_wait``."""

    kind: str
    detail: str


def shape_findings(
    declaration: ScenarioDeclaration, adds: Sequence[AddedElement]
) -> list[ShapeFinding]:
    """Every shape of ``declaration`` the seam refuses, in the order the scenario declares them."""
    findings: list[ShapeFinding] = []
    for n, action in enumerate(declaration.setup, 1):
        target = _added_target(action, adds)
        if target:
            findings.append(
                ShapeFinding(
                    "setup_needs_added",
                    f"setup {n} ({action.action}) needs {target}, which the change adds: the "
                    "baseline doesn't hold it, so the setup fails there and the criterion can't "
                    "be checked on it. Reach it in the steps",
                )
            )
    for a in declaration.assertions:
        added = _added_observation(a.observe, adds)
        if not added:
            continue
        if a.expect.op is ExpectOp.NOT_EQUALS:
            findings.append(
                ShapeFinding(
                    "not_equals_on_added",
                    f"assertion {a.assertion_id} asks {added} not_equals "
                    f"{a.expect.value!r}, and the change adds it: on the baseline it's absent, "
                    "and absent meets not_equals, so it passes there. Assert what it equals",
                )
            )
        if a.expect.op is ExpectOp.UNCHANGED:
            # SIP-0117 R5.41: absent at both reads is unchanged, so it passes on the baseline.
            findings.append(
                ShapeFinding(
                    "unchanged_on_added",
                    f"assertion {a.assertion_id} asks {added} unchanged from reading "
                    f"{a.expect.reading!r}, and the change adds it: on the baseline it's absent "
                    "at both reads, and absent is unchanged, so it passes there",
                )
            )
        if a.assertion_id != declaration.named_assertion:
            findings.append(
                ShapeFinding(
                    "precondition_on_added",
                    f"precondition {a.assertion_id} reads {added}, which the change adds: a "
                    "precondition must hold on the baseline, where it isn't",
                )
            )
    repeated = _repeated_wait(declaration)
    if repeated:
        findings.append(ShapeFinding("reading_repeats_wait", repeated))
    return findings


def _added_target(action: Action, adds: Sequence[AddedElement]) -> str:
    target = action.arguments.get("path")
    if isinstance(target, str) and is_added(adds, target):
        return target
    observe = _observation_argument(action)
    if observe is not None:
        return _added_observation(observe, adds)
    return ""


def _added_observation(observe: Observation, adds: Sequence[AddedElement]) -> str:
    path = observe.arguments.get("path")
    if not isinstance(path, str):
        return ""
    name = str(observe.arguments.get("name") or "")
    if is_added(adds, path, context=observe.context, kind=observe.kind, name=name):
        return f"{observe.kind} {path}{f' {name!r}' if name else ''}"
    return ""


def _observation_argument(action: Action) -> Observation | None:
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


def _condition(action: Action) -> tuple[Any, Any] | None:
    observe = next(
        (v for v in action.arguments.values() if isinstance(v, Mapping) and "kind" in v), None
    )
    expect = next(
        (v for v in action.arguments.values() if isinstance(v, Mapping) and "op" in v), None
    )
    if observe is None or expect is None:
        return None
    return (dict(observe), {"op": expect["op"], "value": expect.get("value")})


def _repeated_wait(declaration: ScenarioDeclaration) -> str:
    named = next(a for a in declaration.assertions if a.assertion_id == declaration.named_assertion)
    reading = (
        {"kind": named.observe.kind, "context": named.observe.context, **named.observe.arguments},
        {"op": named.expect.op.value, "value": named.expect.value},
    )
    held = False
    for n, step in enumerate(declaration.steps, 1):
        if step.action == _HOLD:
            held = True
        elif step.action == _WAIT and held and _condition(step) == reading:
            return (
                f"named assertion {named.assertion_id} reads exactly what step {n} waited for, "
                "after a held key: the wait's deadline decides the reading, never the time held, "
                "so it doesn't depend on the time waited. Read the value the hold should produce "
                "without waiting for it"
            )
    return ""
