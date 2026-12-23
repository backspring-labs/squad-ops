"""The standard error body, built in one place (#1976; the route-lane standard, #218).

Every error the runtime API returns is ``{"error": {"code", "message", "details"}}``, under
FastAPI's ``detail`` for an ``HTTPException``. ``details`` is always present, and nullable, so a
client reads one shape (T9). The cycle, campaign and chat routers each kept a copy of the same
builder; a plain-string ``detail`` was left on the health, agent-status and auth routes, and on
the auth middleware's refusals.

A server failure says what failed and gives the request id, never the exception's text. The text
can carry a connection string, a query or a path, and some of these routes are unauthenticated;
the request id finds the logged traceback.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import HTTPException, Request
from pydantic import BaseModel

#: A domain error type, the status it answers with, and its code.
ErrorRow = tuple[type[Exception], int, str]


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class RefusedResponse(BaseModel):
    """The standard error body as it travels, for the API's own description (#3703)."""

    detail: ErrorResponse


def error_body(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def http_error(
    status: int,
    code: str,
    message: str,
    details: dict | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> HTTPException:
    return HTTPException(
        status_code=status, detail=error_body(code, message, details), headers=headers
    )


def unreadable_request(errors: Sequence[Mapping[str, Any]]) -> dict:
    """The body for a request its route can't read (#3703): each field that is wrong and what is
    wrong with it. ``errors`` is the framework's own list, whose entries also repeat the values that
    were sent, a secret included; none of them is answered."""
    fields = [_unreadable(e) for e in errors]
    message = "; ".join(f"{f['field'] or f['in']}: {f['problem']}" for f in fields)
    return error_body("VALIDATION_ERROR", message, {"fields": fields})


def _unreadable(error: Mapping[str, Any]) -> dict[str, str | None]:
    where, *path = error["loc"]
    if error["type"] == "json_invalid":
        # Its place is a position in the text, not a field.
        problem = f"not JSON: {error['ctx']['error']} at character {path[0]}"
        return {"in": where, "field": None, "problem": problem}
    field = ".".join(str(part) for part in path)
    return {"in": where, "field": field or None, "problem": error["msg"]}


def note_refusal(request: Request, reason: str) -> None:
    """Leave the reason for a 403 where the security audit reads it (#3665). The middleware that
    writes the audit sees the answer's status and not its body. The first reason stands: the scope
    check names what was missing, and the error's code would say less."""
    if refusal_noted(request) is None:
        request.state.refusal = reason


def refusal_noted(request: Request) -> str | None:
    return getattr(request.state, "refusal", None)


def mapped_error(
    e: Exception, table: Sequence[ErrorRow], details: dict | None = None
) -> tuple[int, dict]:
    """The (status, body) of the first row of ``table`` whose type ``e`` is; a domain error the
    table doesn't name is a 500 ``INTERNAL_ERROR`` carrying its own message."""
    for exc_type, status, code in table:
        if isinstance(e, exc_type):
            return status, error_body(code, str(e), details)
    return 500, error_body("INTERNAL_ERROR", str(e), details)


def server_error(
    request: Request,
    what: str,
    exc: BaseException,
    logger: logging.Logger,
    *,
    status: int = 500,
    code: str = "INTERNAL_ERROR",
) -> HTTPException:
    """``what`` failed: logged with its traceback and the request id, answered with both and
    without the exception's text."""
    request_id = getattr(request.state, "request_id", None)
    logger.error("%s (request %s)", what, request_id, exc_info=exc)
    return http_error(status, code, what, {"request_id": request_id})
