"""Which sentences of its backlog item a proposal's criteria quote (SIP-0116 §17ag; #3482).

The product, its goal set and every sentence here are invented."""

from __future__ import annotations

import pytest

from squadops.campaigns.item_coverage import ItemCoverage, item_sentences, sentences_of

READS = ("Reads:",)


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        (
            "The ferry's bell rings once. It is silent at night.",
            ["The ferry's bell rings once.", "It is silent at night."],
        ),
        (
            'The board says "Next ferry: 5 min." Every other board stays blank.',
            ['The board says "Next ferry: 5 min."', "Every other board stays blank."],
        ),
        ("The wait is short. 3 ferries run.", ["The wait is short.", "3 ferries run."]),
        ("A stop, e.g. a pier, has a board.", ["A stop, e.g. a pier, has a board."]),
        ("The fare\n  is 2.50 coins", ["The fare is 2.50 coins"]),
        ("", []),
    ],
    ids=["two", "a quotation ends one", "a digit opens one", "an abbreviation", "folded", "none"],
)
def test_a_text_is_split_at_its_sentences_and_nowhere_else(text, sentences):
    """Bugs caught: a sentence that ends inside its quotation marks joined to the next, so one
    quotation covers both; an abbreviation or a price split into pieces the proposer is shown as
    sentences of the item."""
    assert list(sentences_of(text)) == sentences


def _goals(**change) -> dict:
    goals = {
        "expected_results": [
            {
                "id": "ER-board",
                "statement": "The pier's board counts down to the next ferry. At night it is dark.",
                "surface": {"kind": "scenario", "ref": "the pier"},
            },
            {
                "id": "ER-shared",
                "statement": "Every pier looks the same.",
                "surface": {"kind": "scenario", "ref": "each pier"},
            },
            {
                "id": "ER-feel",
                "statement": "Waiting feels short.",
                "surface": {"kind": "none", "reason": "the owner judges it"},
            },
        ],
        "backlog": [
            {"id": "B-1", "serves": ["ER-shared"], "status": "accepted"},
            {"id": "B-2", "serves": ["ER-shared", "ER-feel", "ER-board"], "status": "pending"},
        ],
        "next_item": "B-2",
    }
    return {**goals, **change}


@pytest.mark.parametrize(
    ("change", "sentences"),
    [
        ({}, ["The pier's board counts down to the next ferry.", "At night it is dark."]),
        ({"next_item": "B-1"}, []),
        ({"next_item": None}, []),
        ({"expected_results": []}, []),
    ],
    ids=["its own results", "only a shared one", "nothing pending", "results it can't name"],
)
def test_an_items_sentences_are_its_own_observable_results(change, sentences):
    """Bugs caught: a proposal held to a sentence another item also serves, which no request for
    one item can be sure is its own; or to a result its owner says nothing can observe, so every
    request is refused for a sentence no criterion can read."""
    assert list(item_sentences(_goals(**change))) == sentences


def test_a_sentence_two_results_repeat_is_listed_once():
    goals = _goals()
    goals["expected_results"].append(
        {**goals["expected_results"][0], "id": "ER-again", "statement": "At night it is dark."}
    )
    goals["backlog"][1]["serves"].append("ER-again")

    assert list(item_sentences(goals)) == [
        "The pier's board counts down to the next ferry.",
        "At night it is dark.",
    ]


SENTENCE = "The pier's board counts down to the next ferry."


@pytest.mark.parametrize(
    ("observables", "gaps", "unquoted"),
    [
        ([f'Played. The text moves. Reads: "{SENTENCE}"'], [], None),
        (["reads: The pier’s board, counts down\nto the next ferry"], [], None),
        (['Reads: "The pier\'s board counts"', 'Reads: "down to the next ferry"'], [], None),
        ([], [f"nobody can check that {SENTENCE.lower()}"], None),
        ([f'Played. "{SENTENCE}" Fails on: a dark board.'], [], [SENTENCE]),
        ([f'Misreads: "{SENTENCE}"'], [], [SENTENCE]),
        (['Reads: "The pier\'s board counts down"'], [], ["to the next ferry"]),
        (['Reads: "The pier\'s bell. To the ferry."'], [], [SENTENCE]),
        ([], [], [SENTENCE]),
    ],
    ids=[
        "quoted",
        "other marks and case",
        "shared between two criteria",
        "a gap",
        "not after the opening",
        "the opening inside a word",
        "half quoted",
        "two words in passing",
        "no criterion",
    ],
)
def test_a_sentence_is_read_only_where_its_own_words_are_quoted(observables, gaps, unquoted):
    """Bugs caught: a quotation refused for a curly apostrophe or a fold YAML put in it; a
    sentence shared between two criteria refused though both halves are quoted; half a sentence,
    a paraphrase or a word in passing read as the whole of it."""
    coverage = ItemCoverage(READS, (SENTENCE,))

    unread = coverage.unread(observables, gaps)

    if unquoted is None:
        assert unread == ()
        return
    [left] = unread
    assert left.sentence == SENTENCE
    whole = unquoted == [SENTENCE]
    assert left.quoted_in_part is not whole
    if not whole:
        assert list(left.unquoted) == unquoted


def test_a_sentence_shorter_than_a_quotations_run_is_quoted_whole():
    """The edge: two words. Bug caught: a sentence too short for any run of three words, which
    nothing could ever quote, so no request could be accepted."""
    coverage = ItemCoverage(READS, ("Bells ring.",))

    assert coverage.unread(["Reads: bells ring"], []) == ()
    assert len(coverage.unread(["Reads: bells"], [])) == 1


def test_a_frozen_criterions_quotation_counts_until_the_request_retires_it():
    """Bugs caught: a sentence an earlier increment built and froze asked for again, which today's
    game already meets, so no criterion for it could fail before the change; and one a request
    retires still counted, so the increment drops a sentence nobody is told about."""
    coverage = ItemCoverage(
        READS,
        (SENTENCE, "At night it is dark."),
        frozen=(
            ("C-1", 'Reads: "The pier\'s board counts down"'),
            ("C-2", 'Reads: "counts down to the next ferry."'),
            ("C-3", "At night it is dark."),  # observed, and never quoted
        ),
    )

    assert coverage.read_already(SENTENCE) == ("C-1", "C-2")
    assert coverage.read_already("At night it is dark.") == ()
    assert [u.sentence for u in coverage.unread([], [])] == ["At night it is dark."]
    [first, _night] = coverage.unread([], [], retired={"C-2"})
    assert first.unquoted == ("to the next ferry",)
