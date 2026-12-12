"""#3542 (the 2.11 plan's D6): the dispatched flow executor holds its size, and only shrinks.

SIP-0097 decomposed the executor to 1,805 lines and ruled that it "must shrink monotonically,
never grow" (§6.7). Nothing guarded the rule, so nothing refused a line: the file was 6,047 lines
five months later (§15). The Execution Mechanics Port (proposed) would take the mechanics out; the
owner ruled on 2026-12-10 that 2.11 takes only this ratchet, and that the moves go to 3.x.

**What is held: code lines.** A line counts when it carries code. A blank line, a comment and a
docstring count for nothing, so explaining a line costs nothing. The two SIPs' tables are in
``wc -l``, and the reading at the bound is recorded beside it for that series.

**The size is exact.** A change that grows the executor fails. A change that shrinks it fails
too until ``BOUND`` is lowered to the new size in the same change, so the bound is always the
executor's size and can only go down.

What bug would this catch? The next concern added to the executor where a collaborator in
``squadops.execution`` should have taken it, which is how 1,805 lines became 6,047.
"""

from __future__ import annotations

import ast
import io
import tokenize
from pathlib import Path

import pytest

EXECUTOR = (
    Path(__file__).resolve().parents[3]
    / "src"
    / "squadops"
    / "execution"
    / "dispatched_flow_executor.py"
)

#: The executor's code lines. When the ratchet landed (2026-12-10, main ``54d908e6``) the file was
#: 6,114 lines by ``wc -l``, with 97 methods on the executor class. Lower it when code leaves.
#: It is never raised: a change that needs more code here moves a concern out first.
BOUND = 4071

_NOT_CODE = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENDMARKER,
    }
)


def _docstring_lines(source: str) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        first = node.body[0] if node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            lines.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return lines


def code_lines(source: str) -> int:
    """The lines of ``source`` that carry code: every line a token other than a comment touches,
    less the docstrings. A statement over four lines is four, and a comment after code on a line
    doesn't add one."""
    docstrings = _docstring_lines(source)
    counted: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type in _NOT_CODE:
            continue
        counted.update(range(token.start[0], token.end[0] + 1))
    return len(counted - docstrings)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("x = 1\n", 1),
        ("# why\n\nx = 1  # and why here\n", 1),
        ('"""A module."""\n\n\ndef f():\n    """Says what f is.\n\n    At length.\n    """\n    return 1\n', 2),
        ("x = call(\n    a,\n    b,\n)\n", 4),
        # A string that isn't a docstring is code: a prompt or a query left in the executor counts.
        ('def f():\n    x = 1\n    """not a docstring"""\n    return x\n', 4),
        ('TEXT = """one\ntwo\nthree"""\n', 3),
        ("class A:\n    # only a comment\n    pass\n", 2),
        ("", 0),
    ],
    ids=[
        "one statement",
        "comments and blank lines are free",
        "docstrings are free",
        "a statement over four lines is four",
        "a bare string after the first statement counts",
        "a multi-line string value counts each line",
        "a comment inside a class is free",
        "nothing",
    ],
)  # fmt: skip
def test_a_line_counts_when_it_carries_code(source, expected):
    """Bugs caught: comments or docstrings counted, so explaining a line is refused; a wrapped
    statement counted once, so code hides in continuation lines; a string moved under a
    function's first statement to pass as a docstring."""
    assert code_lines(source) == expected


def test_the_executor_is_exactly_its_recorded_size():
    size = code_lines(EXECUTOR.read_text(encoding="utf-8"))

    assert size <= BOUND, (
        f"{EXECUTOR.name} grew to {size} code lines, past its bound of {BOUND} (#3542). "
        "The executor only shrinks (SIP-0097 §6.7, §15): give the concern a collaborator in "
        "squadops.execution, as §7 does, and call it from here. The bound is not raised."
    )
    assert size == BOUND, (
        f"{EXECUTOR.name} shrank to {size} code lines: lower BOUND from {BOUND} to {size} in "
        "this change, so the next one is held to the new size."
    )
