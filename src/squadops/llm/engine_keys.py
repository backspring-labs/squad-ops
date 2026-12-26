"""The engine's key file, read one way by everything that reads it (#3541, #3547, #3536).

TensorFold takes one ``label: key`` a line, or a key alone (0.6.6, its ``server/authentication.py``). It
strips each line, takes ``#`` for a comment, splits at the first colon, and closes to every client on a
line that is neither. This reads the same, and tells one thing more: a line that is switched off.

Its readers are the runtime, which switches clients off and on, and the credential inventory
(``squadops.bootstrap.setup.credential_inventory``), which must know every key there is. A second
parser is how a key was switched by one of them and unknown to the other.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: A label TensorFold takes. One it doesn't closes the engine to everybody.
LABEL = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")

#: A word in a comment that could be a key: long, with a digit, and no file's name.
_COULD_BE_A_KEY = re.compile(r"(?<![\w+/=.-])(?=[\w+/=-]*\d)[\w+/=-]{16,}(?![\w+/=.-])", re.ASCII)
#: The same with no digit in it: a run of letters longer than a word of prose.
_LETTERS = re.compile(r"(?<![\w+/=.-])[A-Za-z]{20,}(?![\w+/=.-])", re.ASCII)
#: A comment of one word that is surely no key: a word of prose, or a ruler (``-----``).
_ONE_WORD = re.compile(r"[A-Za-z]{1,15}[.:,;!?]*|[^A-Za-z0-9]+", re.ASCII)


class EngineKeysUnreadable(ValueError):
    """The engine wouldn't read this file. Says which line, and never what is on it."""


@dataclass(frozen=True)
class KeyLine:
    number: int
    label: str | None
    key: str = field(repr=False)
    #: ``False`` for a line that is commented out. Its key can be let in again by one byte.
    on: bool


@dataclass(frozen=True)
class KeyFile:
    lines: tuple[KeyLine, ...]
    #: The comments that aren't a switched-off line, and hold a word that could be a key.
    doubtful: tuple[int, ...]


def read_keys(text: str) -> KeyFile:
    """Every key in the file, by line. Raises :class:`EngineKeysUnreadable` where the engine would
    refuse the file, or would see more lines than there are."""
    found, doubtful = [], []
    for number, raw in enumerate(text.split("\n"), start=1):
        line = raw.strip()
        if len(line.splitlines()) > 1:
            raise EngineKeysUnreadable(f"line {number} holds a second line")
        on = not line.startswith("#")
        held = line if on else line.lstrip("# \t")
        if not held:
            continue
        label, key = _split(held)
        # A comment of one word is a word. With a label it is what a line switched off looks like.
        if _is_a_key(key) and (on or label is not None or _COULD_BE_A_KEY.fullmatch(key)):
            found.append(KeyLine(number, label, key, on))
        elif on:
            raise EngineKeysUnreadable(f"line {number} is neither a key nor a label and a key")
        elif _may_hold_a_key(held):
            doubtful.append(number)
    return KeyFile(tuple(found), tuple(doubtful))


def _may_hold_a_key(comment: str) -> bool:
    """A comment of one word may be a key alone that was switched off, and a key can be any word the
    engine takes. So it is told from prose by what prose looks like, not by what a key does (#3849)."""
    if len(comment.split()) == 1:
        return not _ONE_WORD.fullmatch(comment)
    return bool(_COULD_BE_A_KEY.search(comment) or _LETTERS.search(comment))


def _split(held: str) -> tuple[str | None, str]:
    named, colon, key = held.partition(":")
    if not colon:
        return None, held
    # With no label the engine takes, the key isn't one either: the line is refused, or is prose.
    return (named.strip(), key.strip()) if LABEL.match(named.strip()) else (None, "")


def _is_a_key(key: str) -> bool:
    return bool(key) and not any(c.isspace() or ord(c) < 32 for c in key)
