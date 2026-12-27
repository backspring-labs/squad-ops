"""The engine's key file, read as TensorFold 0.6.6 reads it (#3547's review of 2026-12-26).

Two parsers disagreed: a key the engine took was unknown to the scan of a release's records.
"""

from __future__ import annotations

import pytest

from squadops.llm.engine_keys import EngineKeysUnreadable, read_keys

pytestmark = [pytest.mark.domain_capabilities]


def _read(text: str) -> list[tuple]:
    return [(k.number, k.label, k.key, k.on) for k in read_keys(text).lines]


@pytest.mark.parametrize(
    ("line", "label", "key", "on"),
    [
        ("seer: k-111", "seer", "k-111", True),
        ("seer:k-111", "seer", "k-111", True),
        (" \tseer :\t k-111 \r", "seer", "k-111", True),
        ("seer:k:1:1", "seer", "k:1:1", True),
        ("k-111", None, "k-111", True),
        ("#\tseer: k-111", "seer", "k-111", False),
        ("#seer:k-111", "seer", "k-111", False),
        ("## # seer: k-111", "seer", "k-111", False),
        ("# k-1112223334445556", None, "k-1112223334445556", False),
    ],
)
def test_a_key_is_the_same_however_its_line_is_spaced(line, label, key, on):
    """Bugs caught: a label with no space after its colon read as part of the key; and a short key
    that is switched off taken for a comment."""
    assert _read(f"# the clients\n\n{line}\n") == [(3, label, key, on)]


@pytest.mark.parametrize(
    "text",
    ["seer: two words", "two words", "not a label: k-111", ": k-111", "seer:", "seer: k-1\x0bgull: k-2",
     "# a note\x85gull: k-2", "seer: k-\x01111"],
)  # fmt: skip
def test_a_file_the_engine_would_refuse_is_refused_by_line_and_shows_no_key(text):
    """Bug caught: a line skipped as unreadable, so nobody is told that a key may be on it."""
    with pytest.raises(EngineKeysUnreadable, match=r"\Aline 2 ") as refused:
        read_keys(f"squadops: k-000\n{text}\n")
    assert "k-" not in str(refused.value)


@pytest.mark.parametrize(
    ("comment", "doubtful"),
    [
        ("# one line for each client, see docs/ops/credential_rotation.md", ()),
        ("# ################################", ()),
        ("# switched on 2026-12-22 by the runtime", ()),
        ("# seer had k-1112223334445556 until May", (1,)),
        ("# seer: k-1112223334445556 (gone)", (1,)),
        ("# clients", ()),
        ("# Clients:", ()),
        ("# ----------------------------------------", ()),
        ("# the runtime's own responsibilities", ()),
        ("# short-key-1", (1,)),
        ("# k7", (1,)),
        ("# abcdefghijklmnopqrstuvwxyz", (1,)),
        ("# wax/lantern+orchard=", (1,)),
        ("# seer had abcdefghijklmnopqrstuvwxyz until May", (1,)),
    ],
)
def test_a_comment_that_could_hold_a_key_is_told_from_prose(comment, doubtful):
    """Bug caught: a key alone, switched off, that is short or has no digit, passed over in silence, so
    the scan of a release's records and the log archive never look for it (#3849)."""
    held = read_keys(f"{comment}\nsquadops: k-000\n")
    assert held.doubtful == doubtful
    assert [k.number for k in held.lines] == [2]


def test_a_key_isnt_in_what_the_objects_print():
    """Bug caught: a key in a traceback or a log, from the object that carries it."""
    assert "k-111" not in repr(read_keys("seer: k-111"))
