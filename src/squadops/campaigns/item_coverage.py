"""Which sentences of its backlog item a proposal's criteria quote (SIP-0116 §17ag; #3482).

A skill may say that a criterion quotes the item it reads after fixed opening words
(``quotes_item_after``, ``capabilities.skillsets``). Its coverage rule is then mechanical: each
sentence of the item is quoted there by a criterion, was quoted by one an earlier increment froze,
or is quoted by a declared gap. This module reads the sentences, the quotations and what no
quotation repeats. Whether a criterion's check would fail where its sentence is false is not read
here: it stays the ruling's.

**The item's sentences** are those of each expected result it alone serves, where that result can
be observed. Three things are left out, so no proposal is refused for what isn't its own:
- a result other items serve too, since nothing says which part of it is this item's;
- a result whose surface is ``none``: its owner says no criterion can observe it;
- the item's description, which may say why the item exists as well as what it asks for.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

#: A sentence ends at a full stop, or one inside a closing quote or bracket, before a space and
#: what opens another: a capital, a digit or a quotation. "e.g. a shop" stays whole.
_SENTENCE_BREAK = re.compile(
    r"(?:(?<=[.!?])|(?<=[.!?][\"'”’)\]]))\s+(?=[\"'“‘(\[`]*[A-Z0-9])"  # fmt: skip
)
#: Words are compared, never punctuation: a quotation inside YAML and inside its own quotation
#: marks can lose or gain a mark and still be the sentence.
_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
#: How many of a sentence's words in a row are a quotation of it. A long sentence may be shared
#: between criteria, each quoting its part, and two words in passing quote nothing. A sentence of
#: fewer words is quoted whole.
_QUOTED_RUN = 3


def sentences_of(text: str) -> tuple[str, ...]:
    """``text``'s sentences, in order, each with its own punctuation."""
    return tuple(s for s in _SENTENCE_BREAK.split(" ".join(text.split())) if s)


def item_sentences(goals: Mapping[str, Any]) -> tuple[str, ...]:
    """The sentences the next backlog item's criteria have to read, from the goal set its proposal
    is shown (the ``product_proposal`` input's ``goals``): each once, in the order the item names
    its results. Empty when nothing is pending, or when no result is the item's alone."""
    backlog = goals.get("backlog") or ()
    item = next((i for i in backlog if i["id"] == goals.get("next_item")), None)
    if item is None:
        return ()
    served = Counter(result for i in backlog for result in i.get("serves") or ())
    results = {r["id"]: r for r in goals.get("expected_results") or ()}
    own = (results[r] for r in item.get("serves") or () if served[r] == 1 and r in results)
    return tuple(
        dict.fromkeys(
            sentence
            for result in own
            if (result.get("surface") or {}).get("kind") != "none"
            for sentence in sentences_of(str(result["statement"]))
        )
    )


@dataclass(frozen=True)
class UnreadSentence:
    """A sentence of the item that no quotation repeats whole."""

    sentence: str
    #: The words no quotation holds, as they run in the sentence, in lower case and without its
    #: punctuation. One entry holding all of them when nothing of the sentence is quoted.
    unquoted: tuple[str, ...]

    @property
    def quoted_in_part(self) -> bool:
        return self.unquoted != (" ".join(_words(self.sentence)),)


@dataclass(frozen=True)
class ItemCoverage:
    """What a proposal shown a skill that declares the rule is held to."""

    #: The opening words the skills declare, as ``Reads:``.
    openings: tuple[str, ...]
    #: The item's sentences, as the proposal is shown them.
    sentences: tuple[str, ...]
    #: Each criterion an earlier increment froze, by id, with what it observes: a sentence it
    #: quotes is read already.
    frozen: tuple[tuple[str, str], ...] = ()

    def read_already(self, sentence: str) -> tuple[str, ...]:
        """The frozen criteria that quote all of ``sentence`` between them, or ``()``."""
        words = _words(sentence)
        quotations = {c: self._quotations(seen) for c, seen in self.frozen}
        if _unquoted(words, [q for quoted in quotations.values() for q in quoted]):
            return ()
        return tuple(c for c, quoted in quotations.items() if any(_quoted(words, quoted)))

    def unread(
        self, observables: Iterable[str], gaps: Iterable[str], *, retired: Collection[str] = ()
    ) -> tuple[UnreadSentence, ...]:
        """Each sentence, in the item's order, that nothing quotes whole: not ``observables``
        (the request's criteria), not ``gaps`` (what it declares no check can read), and not a
        frozen criterion the request keeps (``retired`` are the ones it doesn't)."""
        kept = [seen for criterion, seen in self.frozen if criterion not in retired]
        quotations = [q for seen in (*observables, *kept) for q in self._quotations(seen)]
        quotations.extend(gaps)
        left = ((s, _unquoted(_words(s), quotations)) for s in self.sentences)
        return tuple(UnreadSentence(s, unquoted) for s, unquoted in left if unquoted)

    def _quotations(self, observable: str) -> list[str]:
        """What ``observable`` says after each declared opening."""
        return [
            observable[found.end() :]
            for opening in self.openings
            if (found := re.search(rf"(?<!\w){re.escape(opening)}", observable, re.IGNORECASE))
        ]


def _words(text: str) -> list[str]:
    return _WORD.findall(text.casefold().replace("’", "'"))


def _quoted(words: list[str], quotations: Iterable[str]) -> list[bool]:
    """Whether each of a sentence's ``words`` stands in a run of them that a quotation repeats."""
    run = min(_QUOTED_RUN, len(words))
    marks = [False] * len(words)
    for quotation in quotations:
        said = _words(quotation)
        runs = {tuple(said[i : i + run]) for i in range(len(said) - run + 1)}
        for i in range(len(words) - run + 1):
            if tuple(words[i : i + run]) in runs:
                marks[i : i + run] = [True] * run
    return marks


def _unquoted(words: list[str], quotations: Iterable[str]) -> tuple[str, ...]:
    """The runs of ``words`` that no quotation repeats, each as one text."""
    left: list[list[str]] = [[]]
    for word, is_quoted in zip(words, _quoted(words, quotations), strict=True):
        if is_quoted:
            left.append([])
        else:
            left[-1].append(word)
    return tuple(" ".join(run) for run in left if run)
