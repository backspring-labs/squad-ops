"""Readings compared across steps (SIP-0117 R5.41, #3331; the 2.10 plan's item 2), in the
scenario schema: what a declaration may say, and when a comparison is met.

The reader is Studio's, which declares ``take_reading``. The executor's half is in
``test_roblox_studio_comparisons.py``, entered at the runner.
"""

from __future__ import annotations

import copy

import pytest

from adapters.remote_execution.game_dev_roblox_studio.vocabulary import VOCABULARY
from squadops.remote_execution.scenario import (
    ABSENT,
    Expectation,
    ExpectOp,
    ScenarioRefused,
    comparison_met,
    numbered,
    read_declaration,
)

_CLOCK = {"kind": "property", "path": "Workspace", "name": "DistributedGameTime",
          "context": "server"}  # fmt: skip
DECLARATION = {
    "schema": "squadops.scenario/1",
    "scenario_id": "C-7",
    "reader": "roblox-studio/1",
    "setup": [{"action": "take_reading", "name": "t0", "observe": _CLOCK}],
    "steps": [{"action": "hold_key", "key": "W", "seconds": 3}],
    "assertions": [
        {
            "id": "advanced",
            "observe": _CLOCK,
            "expect": {"op": "changed_by", "from": "t0", "band": [0.9, 1.1], "per_second": True},
        }
    ],
    "named_assertion": "advanced",
}


def _with(**changes) -> dict:
    document = copy.deepcopy(DECLARATION)
    document.update(changes)
    return document


def test_a_comparison_across_a_hold_is_read_as_declared():
    """Bug caught: the comparison's reading, band or per-second scale dropped on the read, so a
    clock that advanced a second a second is judged against no band."""
    declaration = read_declaration(DECLARATION, VOCABULARY)

    expect = declaration.assertions[0].expect
    assert (expect.op, expect.reading, expect.band, expect.per_second) == (
        ExpectOp.CHANGED_BY,
        "t0",
        (0.9, 1.1),
        True,
    )


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        # A comparison with a reading nothing takes.
        ({"setup": []}, "compares with reading 't0', which no take_reading"),
        # Two readings under one name: which one a comparison reads is a guess.
        (
            {"setup": [DECLARATION["setup"][0], DECLARATION["setup"][0]]},
            "readings named twice: ['t0']",
        ),
        # A comparison is an assertion's: a wait can't compare with a reading.
        (
            {"steps": [{"action": "wait_until", "observe": _CLOCK, "deadline_s": 5,
                        "expect": {"op": "changed", "from": "t0"}}]},
            "only an assertion does",
        ),
        (
            {"assertions": [{**DECLARATION["assertions"][0],
                             "expect": {"op": "changed_by", "from": "t0", "band": [2, 1]}}]},
            "lo <= hi",
        ),
        (
            {"assertions": [{**DECLARATION["assertions"][0],
                             "expect": {"op": "changed_by", "from": "t0", "band": [0, 1],
                                        "as": "minutes"}}]},
            "'as' is one of ['clock', 'number']",
        ),
        (
            {"assertions": [{**DECLARATION["assertions"][0],
                             "expect": {"op": "changed", "from": "t0", "band": [0, 1]}}]},
            "unknown keys ['band'] for changed",
        ),
    ],
)  # fmt: skip
def test_a_comparison_that_cant_be_read_is_refused_by_name(changes, says):
    """Bugs caught: a comparison frozen against a reading that's never taken, one of two
    readings under a name, a band that holds no value, a numbering nothing reads, or a band on
    an op that ignores it, each failing on the play instead of at the freeze."""
    with pytest.raises(ScenarioRefused, match=None) as refused:
        read_declaration(_with(**changes), VOCABULARY)

    assert any(says in d for d in refused.value.defects), refused.value.defects


def _changed_by(band, *, per_second=False, numbering=""):
    return Expectation(
        ExpectOp.CHANGED_BY, reading="t0", band=band, per_second=per_second, numbering=numbering
    )


@pytest.mark.parametrize(
    ("expect", "earlier", "later", "elapsed", "met"),
    [
        # A stuck value: the 2.9 limit a single read at a fixed time can't see.
        (Expectation(ExpectOp.CHANGED, reading="t0"), 57, 57, 3.0, False),
        (Expectation(ExpectOp.CHANGED, reading="t0"), 57, 54, 3.0, True),
        (Expectation(ExpectOp.UNCHANGED, reading="t0"), "Ready", "Ready", 3.0, True),
        # Absent at both reads is unchanged (item 10 refuses it on an added element).
        (Expectation(ExpectOp.UNCHANGED, reading="t0"), ABSENT, ABSENT, 3.0, True),
        (Expectation(ExpectOp.UNCHANGED, reading="t0"), 1, True, 3.0, False),
        # A countdown that fell by the measured elapsed time, per second, within its band.
        (_changed_by((-1.1, -0.9), per_second=True), 60, 57, 3.0, True),
        (_changed_by((-1.1, -0.9), per_second=True), 60, 57, 1.5, False),
        (_changed_by((2, 5)), 10, 13, 9.0, True),
        # A clock shown as text, numbered only because `as` says so.
        (_changed_by((-1.1, -0.9), per_second=True, numbering="clock"), "1:00", "0:57", 3.0, True),
        (_changed_by((-1.1, -0.9), per_second=True), "1:00", "0:57", 3.0, False),
        (_changed_by((0, 10), numbering="number"), "3", "7.5", 1.0, True),
        (_changed_by((0, 10)), True, False, 1.0, False),
        (_changed_by((0, 1), per_second=True), 1, 1, 0.0, False),
    ],
)  # fmt: skip
def test_a_comparison_is_met_on_the_measured_change_and_only_on_numbers_it_was_told_of(
    expect, earlier, later, elapsed, met
):
    """Bugs caught: a stuck value passing `changed`; the band read against the declared hold
    instead of the measured time; text guessed to be a clock (a ratio, a score); a boolean
    read as a number; a per-second change over no time."""
    assert comparison_met(expect, earlier, later, elapsed)[0] is met


@pytest.mark.parametrize(
    ("value", "numbering", "number"),
    [
        ("1:05", "clock", 65.0),
        ("1:02:03", "clock", 3723.0),
        ("1:05", "number", None),
        ("1:65", "clock", None),
        ("12.5", "number", 12.5),
        ("12.5", "", None),
        (7, "", 7.0),
        (False, "number", None),
    ],
)
def test_text_is_numbered_only_as_declared(value, numbering, number):
    """The Spark's review: require, don't default. Bug caught: `3:2` or a `1:05` score read as
    a clock because of its shape."""
    assert numbered(value, numbering) == number


def test_unchanged_on_an_element_the_change_adds_is_refused_at_the_seam():
    """The Spark's review: the same shape as item 10's not_equals. Bug caught: an added element
    absent at both reads reads unchanged, so the criterion passes on the baseline without the
    change it is meant to check."""
    from squadops.campaigns.scenario_shapes import shape_findings
    from squadops.remote_execution.place_map import AddedElement

    badge = {"kind": "gui_state", "path": "@player.PlayerGui.Deck.Valve", "state": "text",
             "context": "client"}  # fmt: skip
    declaration = read_declaration(
        _with(
            setup=[],
            steps=[{"action": "take_reading", "name": "t0", "observe": badge},
                   {"action": "hold_key", "key": "W", "seconds": 2}],
            assertions=[{"id": "kept", "observe": badge,
                         "expect": {"op": "unchanged", "from": "t0"}}],
            named_assertion="kept",
        ),
        VOCABULARY,
    )  # fmt: skip

    findings = shape_findings(declaration, [AddedElement("@player.PlayerGui.Deck")])

    assert [f.kind for f in findings] == ["unchanged_on_added"]
    assert "absent is unchanged, so it passes there" in findings[0].detail
    assert shape_findings(declaration, []) == []
