"""A lesson's literal answers to its project's open goal items (SIP-0110 §5ba; #3297's first ask).

What bugs would these catch? A worked example built from an open item's own values approved and
handed to every proposal on that item (the 2026-11-27 lesson); a principle stated in words refused
for sharing a common word or a small count with an item; a number read inside a longer one."""

from __future__ import annotations

import pytest

from squadops.memory.lesson_literals import (
    LiteralAnswer,
    OpenGoalItem,
    literal_answers,
    literals,
    refusal,
)

_CHEST = OpenGoalItem(
    "B-2",
    ("Chest pays once per visit", "", "Opening the chest pays 15 gold, once per visit"),
    ("@player.PlayerGui.HUD.Gold",),
)
_RATE = OpenGoalItem("B-3", ("Attacks per second", "The readout shows 150 attacks per second"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # the worked example: the item's own number, and its surface, code-spanned
        ("Check the readout's whole text, e.g. `equals \"15\"` on `@player.PlayerGui.HUD.Gold`.",
         [("15", "B-2", "stated"), ("@player.PlayerGui.HUD.Gold", "B-2", "surface")]),
        # a quoted phrase the item states, case aside
        ('Say what it pays: "Once per visit".', [("Once per visit", "B-2", "stated")]),
        # the surface named in prose, unquoted
        ("Read @player.PlayerGui.HUD.Gold before and after.",
         [("@player.PlayerGui.HUD.Gold", "B-2", "surface")]),
        # the principle in words: nothing
        ("Name the readout's whole text, never one of its numbers.", []),
        # 15 is not in 150, and a single digit is how prose counts
        ("A readout of 150 is checked twice, in 2 plays.", [("150", "B-3", "stated")]),
        ("It took 3 tries and 1 repair.", []),
        # an apostrophe opens no quote
        ("The item's chest isn't the reader's", []),
    ],
    ids=["a-worked-example", "a-quoted-phrase", "a-surface-in-prose", "a-principle",
         "a-number-whole", "small-counts", "apostrophes"],
)  # fmt: skip
def test_a_lessons_literal_is_an_answer_only_where_an_open_item_carries_it(text, expected):
    found = literal_answers(text, (_CHEST, _RATE))

    assert [(a.literal, a.item_id, a.where) for a in found] == expected


def test_a_quoted_string_inside_a_code_span_is_read_on_its_own():
    """Bug caught: ``equals "15 / 100"`` read only as the whole span, which no item states, so the
    readout's value inside it passes."""
    assert literals('check `equals "15 / 100"` there') == (
        "15 / 100",
        'equals "15 / 100"',
        "15",
        "100",
    )


def test_the_refusal_names_each_answer_and_what_to_do():
    message = refusal(
        (LiteralAnswer("15", "B-2", "stated"), LiteralAnswer("/week", "B-1", "surface"))
    )

    assert "`15` (item B-2: its own text)" in message
    assert "`/week` (item B-1: its surface)" in message
    assert "draft a revision" in message and "§5ba" in message
