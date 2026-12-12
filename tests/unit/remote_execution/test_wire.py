"""A request and a result survive the trip to a worker and back exactly, and a document that
isn't one is refused by name (SIP-0117 R3.3, R5.4)."""

from __future__ import annotations

import copy
import dataclasses
import json

import pytest

from squadops.remote_execution.models import (
    OperationStatus,
    RemoteOperationResult,
    ScriptError,
    ScriptFrame,
)
from squadops.remote_execution.wire import (
    request_from_wire,
    request_to_wire,
    result_from_wire,
    result_to_wire,
)
from tests.unit.remote_execution.registry_contract import passing, request


def test_a_request_and_a_result_read_back_as_they_were_sent():
    """Through JSON text, as a store and a worker see them. Bug caught: a field dropped on
    one side (the scenario's digest, an assertion's context), so the worker runs against, or
    the handler reads, something other than what was sent."""
    not_run = RemoteOperationResult(
        status=OperationStatus.NOT_EXECUTED, reason="Studio is not running", dispatch_id="d-1"
    )

    asked = request()
    assert request_from_wire(json.loads(json.dumps(request_to_wire(asked)))) == asked
    for result in (passing(), not_run):
        assert result_from_wire(json.loads(json.dumps(result_to_wire(result)))) == result
    assert result_to_wire(not_run) == {
        "status": "not_executed",
        "reason": "Studio is not running",
        "records": [],
        "evidence": [],
        "provider_version": "",
        "ran_with": {},
        "dispatch_id": "d-1",
        "tool_unready": False,
        "script_errors": [],
    }


def test_a_tool_not_ready_crosses_the_wire_and_a_result_stored_before_the_key_reads_unflagged():
    """#3192. Bugs caught: the flag dropped between the worker and the store, so a refusal for
    the worker's own Studio routes to repair; or every result stored before the key (each
    settled row is read through here) refused for lacking it."""
    unready = RemoteOperationResult(
        status=OperationStatus.NOT_EXECUTED,
        reason="nothing was run: the scenario acts through Studio's input, ...",
        dispatch_id="d-2",
        tool_unready=True,
    )
    assert result_from_wire(json.loads(json.dumps(result_to_wire(unready)))) == unready

    before_the_key = result_to_wire(passing())
    del before_the_key["tool_unready"]
    assert result_from_wire(before_the_key).tool_unready is False


def test_a_script_error_crosses_the_wire_and_a_worker_built_before_the_key_names_none():
    """#3200. Bugs caught: the error dropped between the worker and the store, so a candidate's
    own setup failure is never attributed; or a result from a worker built before the key (or
    a row stored before it) refused for lacking it."""
    named = dataclasses.replace(
        passing(), script_errors=(ScriptError("src/Client/Screen.luau", 12, "no such member"),)
    )
    sent = json.loads(json.dumps(result_to_wire(named)))
    assert sent["script_errors"] == [
        {"path": "src/Client/Screen.luau", "line": 12, "message": "no such member"}
    ]
    assert result_from_wire(sent) == named

    before_the_key = result_to_wire(passing())
    del before_the_key["script_errors"]
    assert result_from_wire(before_the_key).script_errors == ()


def test_a_script_errors_frames_cross_the_wire_and_an_error_with_none_is_the_document_it_was():
    """#3517. Bugs caught: the calls below the raising frame dropped between the worker and the
    store, so an error raised in a module the candidate didn't change is never attributed to the
    caller it did; or an error with no frames written with an empty key, so every stored reading
    of one changes shape."""
    with_frames = dataclasses.replace(
        passing(),
        script_errors=(
            ScriptError(
                "src/Shared/Log.luau",
                2,
                "attempt to concatenate nil",
                (ScriptFrame("src/Client/Screen.luau", 9), ScriptFrame("src/Client/Main.luau", 3)),
            ),
        ),
    )
    sent = json.loads(json.dumps(result_to_wire(with_frames)))
    assert sent["script_errors"][0]["frames"] == [
        {"path": "src/Client/Screen.luau", "line": 9},
        {"path": "src/Client/Main.luau", "line": 3},
    ]
    assert result_from_wire(sent) == with_frames

    without = dataclasses.replace(passing(), script_errors=(ScriptError("a.luau", 1, "m"),))
    assert "frames" not in result_to_wire(without)["script_errors"][0]


def test_a_pinned_place_crosses_the_wire_and_a_request_that_pins_none_is_the_document_it_was():
    """#3475. Bugs caught: the place dropped between the runtime and the worker, so every play
    reads as pinning none and is refused; a request that pins none sent with an empty key, which
    a worker built before #3475 refuses as unknown; or a blank place read as a pin."""
    pinned = dataclasses.replace(request(), place="a" * 64)
    sent = json.loads(json.dumps(request_to_wire(pinned)))
    assert sent["place"] == "a" * 64
    assert request_from_wire(sent) == pinned

    unpinned = request_to_wire(request())
    assert "place" not in unpinned
    assert request_from_wire(unpinned).place == ""

    with pytest.raises(ValueError, match="place"):
        request_from_wire({**unpinned, "place": "  "})


def _result(**changes):
    document = result_to_wire(passing())
    for path, value in changes.items():
        target = document
        *parents, last = path.split("__")
        for step in parents:
            target = target[int(step) if step.isdigit() else step]
        if value is _ABSENT:
            del target[last]
        else:
            target[last] = value
    return document


_ABSENT = object()


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (_result(status=_ABSENT), "result lacks status"),
        (_result(status="passed"), "result.status is 'passed', and it is one of completed, "),
        (_result(verdict="pass"), "result has unknown verdict"),
        (
            _result(status=_ABSENT, reason=_ABSENT, verdict="pass"),
            "result lacks reason, status and has unknown verdict",
        ),
        (_result(records__0__outcome="ok"), r"result.records\[0\].outcome is 'ok'"),
        (_result(records__1__context=_ABSENT), r"result.records\[1\] lacks context"),
        (_result(records={}), "result.records is dict, and a list is needed"),
        (_result(ran_with={"worker": 3}), r"result.ran_with\['worker'\] is not text to text"),
        (_result(reason=None), "result.reason is NoneType, and text is needed"),
        (_result(tool_unready="yes"), "result.tool_unready is str, and a bool is needed"),
        (_result(tool_unready=True), "result.tool_unready is set on a completed result"),
        (
            _result(script_errors=[{"path": "a.luau", "line": "12", "message": "m"}]),
            r"result.script_errors\[0\].line is '12', and a line number, or 0, is needed",
        ),
        (
            _result(script_errors=[{"path": "a.luau", "line": 1}]),
            r"result.script_errors\[0\] lacks message",
        ),
        (
            _result(
                script_errors=[
                    {"path": "a.luau", "line": 1, "message": "m", "frames": [{"path": "b.luau"}]}
                ]
            ),
            r"result.script_errors\[0\].frames\[0\] lacks line",
        ),
        (
            _result(
                status="not_executed",
                reason="nothing ran",
                records=[],
                script_errors=[{"path": "a.luau", "line": 1, "message": "m"}],
            ),
            "result.script_errors is set on a not_executed result",
        ),
        ("completed", "result is str, and an object is needed"),
    ],
    ids=[
        "no status",
        "a status outside the vocabulary",
        "an unknown key",
        "every defect of the object named",
        "an outcome outside the vocabulary",
        "a record missing a field",
        "records that aren't a list",
        "a version that isn't text",
        "a null reason",
        "a flag that isn't a bool",
        "a tool not ready that ran",
        "a line that isn't a number",
        "a script error missing a field",
        "a script error's frame missing its line",
        "a script error on a play that didn't run",
        "not an object",
    ],
)
def test_a_result_that_is_not_one_is_refused_by_name(document, message):
    """Bug caught: a result with no status read as completed, or an unknown outcome read as
    passed. A worker is outside the framework; what it sends is refused, never repaired."""
    with pytest.raises(ValueError, match=message):
        result_from_wire(document)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.pop("dispatch_id"), "request lacks dispatch_id"),
        (lambda d: d["scenario"].pop("digest"), "request.scenario lacks digest"),
        (lambda d: d["scenario"].pop("document"), "request.scenario lacks document"),
        (
            lambda d: d["scenario"].__setitem__("named_assertion", " "),
            "request.scenario.named_assertion is blank",
        ),
        (
            lambda d: d["scenario"].__setitem__("assertions", ["a", 2]),
            r"request.scenario.assertions\[1\] is int",
        ),
        (lambda d: d.__setitem__("source_files", ["a.luau"]), "request.source_files is list"),
        (lambda d: d.__setitem__("shell", "rm -rf /"), "request has unknown shell"),
    ],
    ids=[
        "no dispatch",
        "a scenario with no digest",
        "a scenario with no declaration",
        "a blank named assertion",
        "an assertion id",
        "files",
        "an extra key",
    ],
)
def test_a_request_that_is_not_one_is_refused_by_name(change, message):
    """Bug caught: a stored request read back with its scenario's digest filled in as empty,
    so a worker verifies against a scenario nobody approved."""
    document = copy.deepcopy(request_to_wire(request()))
    change(document)

    with pytest.raises(ValueError, match=message):
        request_from_wire(document)
