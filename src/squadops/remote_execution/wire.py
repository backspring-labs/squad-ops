"""A remote operation's request and result as JSON, and back (SIP-0117 R3.3, R5.4).

The request crosses to a worker on another machine and its result comes back, and both are
stored between. One reading in each direction, used by the store, the routes and the worker.

Reading is strict. A document with a key missing, a key this version doesn't know, or a value
of the wrong kind raises ``ValueError`` naming it. Nothing is filled in: a result that arrives
without its status is refused, never read as some default one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from squadops.remote_execution.models import (
    AssertionOutcome,
    AssertionRecord,
    EvidenceItem,
    OperationStatus,
    RemoteOperationRequest,
    RemoteOperationResult,
    Scenario,
    ScriptError,
    ScriptFrame,
    script_error_document,
)

#: The error codes of ``/api/v1/workers`` that a worker acts on. The route writes them and the
#: worker reads them, so each is named once.
ERROR_SESSION_NOT_FOUND = "WORKER_SESSION_NOT_FOUND"
ERROR_RESULT_REFUSED = "RESULT_REFUSED"
#: The error codes of ``/api/v1/remote-operations`` that a requester acts on (R5.6).
ERROR_NO_WORKER = "NO_WORKER_FOR_OPERATION"
ERROR_OPERATION_NOT_FOUND = "REMOTE_OPERATION_NOT_FOUND"
#: The send named isn't its task's current one (R5.6): the task was sent again, or the runtime
#: restarted and waits on no send of it.
ERROR_SEND_NOT_CURRENT = "REMOTE_OPERATION_SEND_NOT_CURRENT"
#: The operation's owner was cancelled (R5.30): nothing is queued for it.
ERROR_OWNER_CANCELLED = "REMOTE_OPERATION_OWNER_CANCELLED"
#: The request's origin names no owner (R5.30). A defect of the caller, never a reading.
ERROR_OWNER_MISSING = "REMOTE_OPERATION_OWNER_MISSING"
ERROR_OWNER_NOT_YOURS = "REMOTE_OPERATION_OWNER_NOT_YOURS"
#: #3236's follow-up: the cycle an agent's request names as its owner is one the runtime doesn't
#: hold, so no cancel could ever reach an operation queued for it.
ERROR_OWNER_UNKNOWN = "REMOTE_OPERATION_OWNER_UNKNOWN"

_REQUEST_KEYS = frozenset(
    {
        "contract",
        "mode",
        "provider",
        "operation",
        "location",
        "source_revision",
        "source_files",
        "scenario",
        "task_id",
        "dispatch_id",
    }
)
#: Keys a request may lack. ``place`` (#3475) is absent from a request that pins no place: one
#: stored before it was written, or sent for a Project whose record pins none. That reads as
#: naming none, which a worker that holds a place refuses.
_REQUEST_OPTIONAL_KEYS = frozenset({"place"})
_SCENARIO_KEYS = frozenset({"scenario_id", "digest", "assertions", "named_assertion", "document"})
_RESULT_KEYS = frozenset(
    {"status", "reason", "records", "evidence", "provider_version", "ran_with", "dispatch_id"}
)
#: Keys a result may lack. ``tool_unready`` (#3192) is absent from a result stored before it was
#: written, and that reads as not flagged: the routing the result had then. ``script_errors``
#: (#3200) is absent from a result stored before it, or sent by a worker built before it, and
#: that reads as naming none.
_RESULT_OPTIONAL_KEYS = frozenset({"tool_unready", "script_errors"})
_SCRIPT_ERROR_KEYS = frozenset({"path", "line", "message"})
#: ``frames`` (#3517) is absent from an error with none, and from one sent by a worker built before
#: it: either reads as naming none.
_SCRIPT_ERROR_OPTIONAL_KEYS = frozenset({"frames"})
_SCRIPT_FRAME_KEYS = frozenset({"path", "line"})
_RECORD_KEYS = frozenset({"assertion_id", "outcome", "observed", "expected", "context"})
_EVIDENCE_KEYS = frozenset({"name", "content", "media_type"})


def request_to_wire(request: RemoteOperationRequest) -> dict[str, Any]:
    return {
        "contract": request.contract,
        "mode": request.mode,
        "provider": request.provider,
        "operation": request.operation,
        "location": request.location,
        "source_revision": request.source_revision,
        "source_files": dict(request.source_files),
        "scenario": {
            "scenario_id": request.scenario.scenario_id,
            "digest": request.scenario.digest,
            "assertions": list(request.scenario.assertions),
            "named_assertion": request.scenario.named_assertion,
            "document": request.scenario.document,
        },
        "task_id": request.task_id,
        "dispatch_id": request.dispatch_id,
        # Only when pinned, so a request that pins none is the document it was before #3475.
        **({"place": request.place} if request.place else {}),
    }


def request_from_wire(document: Any) -> RemoteOperationRequest:
    body = _object(document, "request", _REQUEST_KEYS, optional=_REQUEST_OPTIONAL_KEYS)
    scenario = _object(body["scenario"], "request.scenario", _SCENARIO_KEYS)
    return RemoteOperationRequest(
        contract=_text(body, "contract", "request"),
        mode=_text(body, "mode", "request"),
        provider=_text(body, "provider", "request"),
        operation=_text(body, "operation", "request"),
        location=_text(body, "location", "request"),
        source_revision=_text(body, "source_revision", "request"),
        source_files=_text_map(body["source_files"], "request.source_files"),
        scenario=Scenario(
            scenario_id=_text(scenario, "scenario_id", "request.scenario"),
            digest=_text(scenario, "digest", "request.scenario"),
            assertions=tuple(_text_list(scenario["assertions"], "request.scenario.assertions")),
            named_assertion=_named(scenario, "named_assertion", "request.scenario"),
            document=_named(scenario, "document", "request.scenario"),
        ),
        task_id=_named(body, "task_id", "request"),
        dispatch_id=_named(body, "dispatch_id", "request"),
        place=_named(body, "place", "request") if "place" in body else "",
    )


def result_to_wire(result: RemoteOperationResult) -> dict[str, Any]:
    return {
        "status": result.status.value,
        "reason": result.reason,
        "records": [
            {
                "assertion_id": record.assertion_id,
                "outcome": record.outcome.value,
                "observed": record.observed,
                "expected": record.expected,
                "context": record.context,
            }
            for record in result.records
        ],
        "evidence": [
            {"name": item.name, "content": item.content, "media_type": item.media_type}
            for item in result.evidence
        ],
        "provider_version": result.provider_version,
        "ran_with": dict(result.ran_with),
        "dispatch_id": result.dispatch_id,
        "tool_unready": result.tool_unready,
        "script_errors": [script_error_document(error) for error in result.script_errors],
    }


def result_from_wire(document: Any) -> RemoteOperationResult:
    body = _object(document, "result", _RESULT_KEYS, optional=_RESULT_OPTIONAL_KEYS)
    status = _member(OperationStatus, body["status"], "result.status")
    tool_unready = body.get("tool_unready", False)
    if not isinstance(tool_unready, bool):
        raise ValueError(
            f"result.tool_unready is {type(tool_unready).__name__}, and a bool is needed"
        )
    if tool_unready and status is not OperationStatus.NOT_EXECUTED:
        # #3192: a tool that wasn't ready ran nothing, so only ``not_executed`` can say so.
        raise ValueError(f"result.tool_unready is set on a {status.value} result")
    script_errors = []
    for index, raw in enumerate(_list(body.get("script_errors", []), "result.script_errors")):
        where = f"result.script_errors[{index}]"
        error = _object(raw, where, _SCRIPT_ERROR_KEYS, optional=_SCRIPT_ERROR_OPTIONAL_KEYS)
        frames = []
        for at, raw_frame in enumerate(_list(error.get("frames", []), f"{where}.frames")):
            frame_where = f"{where}.frames[{at}]"
            frame = _object(raw_frame, frame_where, _SCRIPT_FRAME_KEYS)
            frames.append(
                ScriptFrame(
                    path=_named(frame, "path", frame_where), line=_line(frame["line"], frame_where)
                )
            )
        script_errors.append(
            ScriptError(
                path=_named(error, "path", where),
                line=_line(error["line"], where),
                message=_text(error, "message", where),
                frames=tuple(frames),
            )
        )
    if script_errors and status is not OperationStatus.COMPLETED:
        # #3200: a play that didn't run read no log, so only ``completed`` can name one.
        raise ValueError(f"result.script_errors is set on a {status.value} result")
    records = []
    for index, raw in enumerate(_list(body["records"], "result.records")):
        where = f"result.records[{index}]"
        record = _object(raw, where, _RECORD_KEYS)
        records.append(
            AssertionRecord(
                assertion_id=_text(record, "assertion_id", where),
                outcome=_member(AssertionOutcome, record["outcome"], f"{where}.outcome"),
                observed=_text(record, "observed", where),
                expected=_text(record, "expected", where),
                context=_text(record, "context", where),
            )
        )
    evidence = []
    for index, raw in enumerate(_list(body["evidence"], "result.evidence")):
        where = f"result.evidence[{index}]"
        item = _object(raw, where, _EVIDENCE_KEYS)
        evidence.append(
            EvidenceItem(
                name=_text(item, "name", where),
                content=_text(item, "content", where),
                media_type=_text(item, "media_type", where),
            )
        )
    return RemoteOperationResult(
        status=status,
        reason=_text(body, "reason", "result"),
        records=tuple(records),
        evidence=tuple(evidence),
        provider_version=_text(body, "provider_version", "result"),
        ran_with=_text_map(body["ran_with"], "result.ran_with"),
        dispatch_id=_text(body, "dispatch_id", "result"),
        tool_unready=tool_unready,
        script_errors=tuple(script_errors),
    )


def _line(line: Any, where: str) -> int:
    """A line number a tool named, or ``0`` for none."""
    if isinstance(line, bool) or not isinstance(line, int) or line < 0:
        raise ValueError(f"{where}.line is {line!r}, and a line number, or 0, is needed")
    return line


def _object(
    document: Any, where: str, keys: frozenset[str], *, optional: frozenset[str] = frozenset()
) -> Mapping[str, Any]:
    if not isinstance(document, Mapping):
        raise ValueError(f"{where} is {type(document).__name__}, and an object is needed")
    missing = sorted(keys - document.keys())
    unknown = sorted(str(key) for key in document.keys() - keys - optional)
    if missing or unknown:
        parts = []
        if missing:
            parts.append(f"lacks {', '.join(missing)}")
        if unknown:
            parts.append(f"has unknown {', '.join(unknown)}")
        raise ValueError(f"{where} {' and '.join(parts)}")
    return document


def _text(body: Mapping[str, Any], key: str, where: str) -> str:
    value = body[key]
    if not isinstance(value, str):
        raise ValueError(f"{where}.{key} is {type(value).__name__}, and text is needed")
    return value


def _named(body: Mapping[str, Any], key: str, where: str) -> str:
    """An identity: text, and never blank, since a blank one names nothing."""
    value = _text(body, key, where)
    if not value.strip():
        raise ValueError(f"{where}.{key} is blank, and it names what the request belongs to")
    return value


def _list(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{where} is {type(value).__name__}, and a list is needed")
    return value


def _text_list(value: Any, where: str) -> list[str]:
    items = _list(value, where)
    for index, item in enumerate(items):
        if not isinstance(item, str):
            raise ValueError(f"{where}[{index}] is {type(item).__name__}, and text is needed")
    return items


def _text_map(value: Any, where: str) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{where} is {type(value).__name__}, and an object is needed")
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise ValueError(f"{where}[{key!r}] is not text to text")
    return dict(value)


def _member(enum: Any, value: Any, where: str) -> Any:
    try:
        return enum(value)
    except ValueError:
        known = ", ".join(member.value for member in enum)
        raise ValueError(f"{where} is {value!r}, and it is one of {known}") from None
