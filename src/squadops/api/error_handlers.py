"""Domain errors become the standard envelope in one place (#576).

Every cycles/runs/artifacts/chat route used to wrap its body in
``try/except CycleError: raise handle_cycle_error(e)`` — 43 blocks that said the same
thing. The app registers these handlers once; the envelope tables in
``routes/cycles/errors.py`` and ``routes/chat/errors.py`` still own the status and code
for each error, and the wire shape — ``{"detail": {"error": {...}}}`` with the mapped
status — is unchanged. A test that mounts a router on its own app calls
``register_domain_error_handlers`` the way the runtime does.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.responses import Response

from squadops.api.errors import note_refusal
from squadops.api.routes.campaigns.errors import campaign_error_envelope
from squadops.api.routes.chat.errors import chat_error_envelope
from squadops.api.routes.cycles.errors import cycle_error_envelope
from squadops.campaigns.models import CampaignError
from squadops.comms.models import ChatError
from squadops.cycles.models import CycleError


def _answer(request: Request, status: int, detail: dict) -> JSONResponse:
    _note_code(request, status, detail)
    return JSONResponse(status_code=status, content={"detail": detail})


def _note_code(request: Request, status: int, detail: object) -> None:
    """A refusal's code, for the audit. Its message can quote the request, so it isn't kept."""
    if status == 403 and isinstance(detail, dict) and "error" in detail:
        note_refusal(request, detail["error"]["code"])


async def cycle_error_to_response(request: Request, exc: CycleError) -> JSONResponse:
    return _answer(request, *cycle_error_envelope(exc))


async def campaign_error_to_response(request: Request, exc: CampaignError) -> JSONResponse:
    return _answer(request, *campaign_error_envelope(exc))


async def chat_error_to_response(request: Request, exc: ChatError) -> JSONResponse:
    return _answer(request, *chat_error_envelope(exc))


async def http_error_to_response(request: Request, exc: HTTPException) -> Response:
    """FastAPI's own answer, unchanged."""
    _note_code(request, exc.status_code, exc.detail)
    return await http_exception_handler(request, exc)


def register_domain_error_handlers(app: FastAPI) -> FastAPI:
    """Install the domain-error handlers on ``app``; returns it for chaining."""
    app.add_exception_handler(CycleError, cycle_error_to_response)
    app.add_exception_handler(ChatError, chat_error_to_response)
    app.add_exception_handler(CampaignError, campaign_error_to_response)  # SIP-0109
    app.exception_handler(HTTPException)(http_error_to_response)  # #3665
    return app
