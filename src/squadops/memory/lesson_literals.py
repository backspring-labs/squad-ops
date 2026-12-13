"""A lesson's literal answers to its project's open goal items (SIP-0110 §5ba; #3297's first ask).

A lesson carries its principle and its evidence, and never the answer to a goal item the proposer
is still to be asked for. On 2026-11-27 a project's one approved lesson ended in a worked example
that was the passing check for one of its goal set's open items, down to the literal values, and
every proposal on that item was handed it.

So an approval reads the lesson's text against the open items of its project's goal set. A literal
the text carries (a quoted or code-spanned string, or a number of two digits or more) that an open
item's own text carries too, or an open item's surface (the endpoint, route or command an expected
result it serves is observed at) that the text names, is an answer to that item. It is read from
the two texts, never judged: a principle stated in words matches nothing here, and a worked example
built from the item's own values does.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

#: The strings a text quotes or code-spans: "…", '…' (never an apostrophe's), `…` and “…”. Each
#: is read on its own, so a quoted string inside a code span is found as well as the span.
_QUOTED = (
    re.compile(r"\"([^\"\n]{2,}?)\""),
    re.compile(r"(?<!\w)'([^'\n]{2,}?)'(?!\w)"),
    re.compile(r"`([^`\n]{2,}?)`"),
    re.compile(r"“([^”\n]{2,}?)”"),
)
#: A number of two digits or more (``15``, ``2.50``, ``1,000``): a single digit is how prose counts.
_NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*\d(?:\.\d+)?|\d\.\d+)(?![\w])")


@dataclass(frozen=True)
class OpenGoalItem:
    """An open goal item as a lesson's text is read against it: its id, the texts it is stated in
    (its title, description and the statements of the expected results it serves), and the
    surfaces those results are observed at."""

    item_id: str
    texts: tuple[str, ...]
    surfaces: tuple[str, ...] = ()


@dataclass(frozen=True)
class LiteralAnswer:
    """One literal of a lesson's text that answers an open item."""

    literal: str
    item_id: str
    #: ``"stated"``: the item's text carries the literal; ``"surface"``: it is the item's surface.
    where: str

    def describe(self) -> str:
        found = "its surface" if self.where == "surface" else "its own text"
        return f"`{self.literal}` (item {self.item_id}: {found})"


def literals(text: str) -> tuple[str, ...]:
    """The literals ``text`` carries, in order, each once: what it quotes or code-spans, and its
    numbers of two digits or more."""
    found: list[str] = []
    for pattern in _QUOTED:
        found.extend(match.group(1).strip() for match in pattern.finditer(text))
    found.extend(m.group(1) for m in _NUMBER.finditer(text))
    return tuple(dict.fromkeys(f for f in found if f))


def _carries(text: str, literal: str) -> bool:
    """Whether ``text`` holds ``literal`` as itself: a number as a whole number (``15`` isn't in
    ``150``), a string case-insensitively, whole where it begins and ends with a word character."""
    if _NUMBER.fullmatch(literal):
        return re.search(rf"(?<![\w.,]){re.escape(literal)}(?![\w]|[.,]\d)", text) is not None
    start = r"\b" if literal[0].isalnum() else ""
    end = r"\b" if literal[-1].isalnum() else ""
    return re.search(f"{start}{re.escape(literal)}{end}", text, re.IGNORECASE) is not None


def literal_answers(text: str, items: Iterable[OpenGoalItem]) -> tuple[LiteralAnswer, ...]:
    """Each literal of the lesson's ``text`` that answers an open item, by item, in the items'
    order: one its own text carries, or a surface of it the lesson names."""
    carried = literals(text)
    answers: list[LiteralAnswer] = []
    for item in items:
        stated = [lit for lit in carried if any(_carries(t, lit) for t in item.texts)]
        answers.extend(LiteralAnswer(lit, item.item_id, "stated") for lit in stated)
        answers.extend(
            LiteralAnswer(surface, item.item_id, "surface")
            for surface in dict.fromkeys(item.surfaces)
            if surface.strip() and surface not in stated and _carries(text, surface)
        )
    return tuple(answers)


def refusal(answers: Sequence[LiteralAnswer]) -> str:
    """Why an approval is refused for ``answers``, naming each."""
    return (
        "the lesson's text carries a literal answer to an open goal item of its project: "
        + "; ".join(a.describe() for a in answers)
        + ". A lesson carries its principle and its evidence, never an open item's answer: "
        "draft a revision whose text states the principle without the item's values (§5ba)"
    )
