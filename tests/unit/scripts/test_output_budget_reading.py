"""``scripts/dev/output_budget_reading.py``: what a task type's output budget is derived from
(#3499)."""

from __future__ import annotations

import importlib.util
import sys
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.unit.telemetry.test_langfuse_adapter import (
    _cleanup_adapter,
    _create_adapter,
    _make_ctx,
    _make_layers,
    _make_record,
)

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "output_budget_reading.py"
_spec = importlib.util.spec_from_file_location("output_budget_reading", _PATH)
reading = importlib.util.module_from_spec(_spec)
sys.modules["output_budget_reading"] = reading
_spec.loader.exec_module(reading)

DEVELOP = "task-run_00000001-m003-development.develop"
REPAIR = "repair-run_00000001-01-s02-development.correction_repair"


def _stored(tokens, budget=12_288, ending="stop", *, task=DEVELOP, at=0, id=None, model="m"):
    return {
        "id": id or f"{task}-{at}",
        "model": model,
        "startTime": f"2026-12-24T01:{at:02d}:00.000Z",
        "completionTokens": tokens,
        "metadata": {"task_id": task, "output_budget": budget, "termination": ending},
    }


def _calls(*stored):
    return [reading.read_call(s) for s in stored]


@pytest.mark.parametrize(
    ("tokens", "budget", "ending", "cut_off"),
    [
        (12_288, 12_288, "length", True),
        # The provider's word decides where there is one: this one finished on its last token.
        (12_288, 12_288, "stop", False),
        # The engine's own limit, with no budget named.
        (4_096, None, "length", True),
        # An engine that reports no ending: the count against the budget is what's left to read.
        (4_096, 4_096, None, True),
        (900, 4_096, None, False),
    ],
)
def test_a_call_that_its_budget_cut_off_is_told_from_one_that_finished(
    tokens, budget, ending, cut_off
):
    """Bug caught: a call read as cut off by its size alone, or an engine with no ending read as
    never cutting one off."""
    (call,) = _calls(_stored(tokens, budget, ending))

    assert (call.tokens, call.budget, call.cut_off) == (tokens, budget, cut_off)


@pytest.mark.parametrize(
    "stored", [_stored(12_288, None, None), _stored(0), _stored(None)], ids=["old", "0", "none"]
)
def test_a_call_that_cannot_be_read_is_no_call_that_finished(stored):
    """Bug caught: a call stored before the budget was, or the scripted provider's, read as one
    that finished, which pulls every percentile down."""
    assert reading.read_call(stored) is None


def test_a_second_ask_with_a_larger_budget_stands_for_the_call_it_repeats():
    """Bug caught: the cut-off call counted beside its second ask. The 99th percentile would then
    be a floor in every period with one cut-off call, and no budget could be read from it."""
    asked = reading.asks(
        _calls(
            _stored(12_288, ending="length", at=1),
            _stored(700, task=REPAIR, at=2),  # another task's call between the two
            _stored(15_000, 24_576, at=3),
            _stored(900, at=4),  # the same task's next call, at its first budget again
        )
    )

    assert sorted((c.task_type, c.tokens, c.cut_off) for c in asked) == [
        ("development.correction_repair", 700, False),
        ("development.develop", 900, False),
        ("development.develop", 15_000, False),
    ]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        # Asked again as it was, and cut off again: neither says what it needed.
        (_stored(12_288, ending="length", at=1), _stored(12_288, ending="length", at=2)),
        (_stored(12_288, ending="length", at=1), _stored(700, 24_576, task=REPAIR, at=2)),
        (_stored(900, at=1), _stored(700, 24_576, at=2)),
    ],
    ids=["the same budget", "another task", "after a call that finished"],
)
def test_two_calls_that_are_no_ask_and_its_repeat_are_both_counted(first, second):
    """Bug caught: a call that wasn't asked again with more taken for one that was, so it, and
    often a cut-off call with it, leaves the count."""
    calls = _calls(first, second)

    assert sorted(reading.asks(calls), key=lambda c: c.at) == calls


@pytest.mark.parametrize(
    ("p", "printed"),
    [(1, "100"), (40, "300"), (60, "≥ 300"), (80, "≥ 400"), (99, "≥ 1,500"), (100, "≥ 1,500")],
)
def test_a_percentile_over_a_cut_off_call_is_a_floor(p, printed):
    """Five calls, the third cut off at 300 beside one that finished at 300. Bug caught: a figure
    that a cut-off call stands under printed as what the task needed."""
    calls = _calls(
        _stored(1_500, 2_000),
        _stored(300, 300, "length"),
        _stored(100, 2_000),
        _stored(400, 2_000),
        _stored(300, 2_000),
    )

    assert reading.percentile(calls, p) == printed


def test_it_reads_a_call_from_what_the_adapter_stores():
    """The wiring: the adapter's own payload, as LangFuse gives it back. Bug caught: a field the
    adapter stores under one name and this reads under another, where every call is unread."""
    adapter, _, old = _create_adapter()
    try:
        ctx, parent = _make_ctx(task_id=REPAIR), MagicMock()
        adapter._span_state[f"task:{adapter._resolve_trace_key(ctx)}:{REPAIR}"] = parent
        # Under its budget and still cut off: only the stored ending says so.
        record = _make_record(completion_tokens=24_570, output_budget=24_576, termination="length")
        adapter.record_generation(ctx, record, _make_layers())
        adapter._handle_generation(adapter._buffer.get_nowait())
        stored = parent.generation.call_args.kwargs
    finally:
        _cleanup_adapter(adapter, old)

    call = reading.read_call(
        {
            "model": stored["model"],
            "startTime": "2026-12-24T01:00:00.000Z",
            "completionTokens": stored["usage"]["completion_tokens"],
            "metadata": stored["metadata"],
        }
    )

    assert (call.task_type, call.tokens, call.budget, call.cut_off) == (
        "development.correction_repair",
        24_570,
        24_576,
        True,
    )


def test_every_page_of_the_period_is_read_and_each_call_counted_once(capsys):
    """Bug caught: the first page's hundred calls taken for the period, or a call that two pages
    hold counted twice."""
    first = _stored(1_000, at=1)
    pages = [
        [first, _stored(2_000, at=2)],
        [first, _stored(3_000, task=REPAIR, at=3), _stored(8_000, None, None, at=4)],
        [_stored(5_000, 24_576, model="another", at=5)],
    ]
    asked = []

    def get(path, params):
        asked.append((path, params["type"], params["fromStartTime"], params["toStartTime"]))
        return {"data": pages[params["page"] - 1], "meta": {"totalPages": len(pages)}}

    assert (
        reading.main(["--since", "2026-12-24", "--until", "2026-12-25T01:00-05:00"], get=get) == 0
    )

    out = capsys.readouterr().out.splitlines()
    assert out[2:] == [
        "| another | `development.develop` | 1 | 0 | 5,000 | 5,000 | 5,000 | 5,000 | 24,576 |",
        "| m | `development.develop` | 2 | 0 | 1,000 | 2,000 | 2,000 | 2,000 | 12,288 |",
        "| m | `development.correction_repair` | 1 | 0 | 3,000 | 3,000 | 3,000 | 3,000 | 12,288 |",
        "",
        "Calls in no row: 1. They have no token count, or say neither their budget nor how they "
        "ended.",
    ]
    period = ("observations", "GENERATION", "2026-12-24T00:00:00Z", "2026-12-25T06:00:00Z")
    assert asked == [period] * 3


def _refused(path, params):
    raise urllib.error.HTTPError("http://langfuse", 401, "Unauthorized", {}, None)


def _nothing_stored(path, params):
    return {"data": [], "meta": {"totalPages": 0}}


@pytest.mark.parametrize(
    ("get", "said"),
    [(_refused, "HTTP Error 401"), (_nothing_stored, "no model call is stored")],
)
def test_a_reading_of_nothing_is_no_table(get, said, capsys):
    """Bug caught: an empty table, exit 0, taken as a period in which nothing was cut off."""
    assert reading.main(["--since", "2026-12-24"], get=get) == 1

    read = capsys.readouterr()
    assert (read.out, said in read.err) == ("", True)


def test_the_deploys_keys_are_asked_for_by_name(monkeypatch, capsys):
    """Bug caught: a request sent without a key, which LangFuse answers with a bare 401."""
    monkeypatch.delenv("SQUADOPS__LANGFUSE__SECRET_KEY", raising=False)

    assert reading.main(["--since", "2026-12-24"]) == 2

    assert "SQUADOPS__LANGFUSE__SECRET_KEY" in capsys.readouterr().err
