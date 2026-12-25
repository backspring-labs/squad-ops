"""``GET /api/v1/campaigns/{campaign}/logs``: what a Campaign's containers logged, for its reviewer
(#3536; SIP-0109 §24fi).

- **the Campaign's cycles,** each with its archived window: which containers' logs there are, how far
  each goes and what was left out of it, and which couldn't be read;
- **one container's log** for one cycle, as text.

**Only a reviewer reads them, or the owner** (``scenarios:review``, SIP-0113 §10ah). A token that
also carries a role that implements is refused, and so is a reviewer who acted in the Campaign. The
triage role isn't enough: a log can repeat what a role that implements mustn't see. Every read is
audited, and so are those two refusals.

**Only the Campaign's own cycles.** The registry says which those are, never the archive's folders
or the caller, so another Campaign's cycle is not found here.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse

from squadops.api.campaign_schemas import (
    ArchivedLogResponse,
    CampaignLogsResponse,
    LogWindowResponse,
)
from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.routes.reviewing import admit_reviewer
from squadops.api.runtime.deps import get_campaign_logs, get_campaign_registry
from squadops.auth.models import Identity, Scope
from squadops.campaigns.models import CampaignNotFoundError
from squadops.ports.cycles.campaign_logs import (
    CampaignLogPort,
    CampaignLogUnreadable,
    LogWindow,
)

router = APIRouter(prefix="/api/v1/campaigns", tags=["campaigns"])

_RESOURCE = "campaign_log"
#: A log is served as text and as nothing else, and no cache keeps it.
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _archive(request: Request) -> CampaignLogPort:
    logs = get_campaign_logs(request)
    if logs is None:
        raise http_error(
            503, "CAMPAIGN_LOGS_UNAVAILABLE", "this deploy mounts no Campaign log archive"
        )
    return logs


async def _cycles(
    request: Request, identity: Identity | None, campaign_id: str, resource: str
) -> list[str]:
    """The Campaign's launched cycles, oldest first, once its reader is admitted."""
    registry = get_campaign_registry(request)
    try:
        await registry.get_campaign(campaign_id)
    except CampaignNotFoundError as e:
        await admit_reviewer(request, identity, (_RESOURCE, resource))
        raise http_error(404, "CAMPAIGN_NOT_FOUND", f"no campaign {campaign_id}") from e
    await admit_reviewer(request, identity, (_RESOURCE, resource), campaign_id)
    return [i.cycle_id for i in await registry.launch_intents(campaign_id) if i.cycle_id]


@router.get("/{campaign_id}/logs")
async def list_logs(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> CampaignLogsResponse:
    """Each of the Campaign's cycles that has an archived window, and each that has none."""
    archive = _archive(request)
    cycles = await _cycles(request, identity, campaign_id, campaign_id)
    windows, not_archived, unreadable = [], [], []
    for cycle_id in cycles:
        try:
            window = await archive.window(campaign_id, cycle_id)
        except CampaignLogUnreadable:
            unreadable.append(cycle_id)
            continue
        if window is None:
            not_archived.append(cycle_id)
        else:
            windows.append(_window(window))
    return CampaignLogsResponse(
        campaign_id=campaign_id,
        windows=windows,
        not_archived=not_archived,
        unreadable=unreadable,
    )


@router.get("/{campaign_id}/logs/{cycle_id}/{service}", response_class=PlainTextResponse)
async def read_log(
    request: Request,
    campaign_id: str,
    cycle_id: str,
    service: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> PlainTextResponse:
    """One container's log for one of the Campaign's cycles, as the archive holds it."""
    archive = _archive(request)
    resource = f"{campaign_id}/{cycle_id}/{service}"
    cycles = await _cycles(request, identity, campaign_id, resource)
    try:
        text = await archive.read(campaign_id, cycle_id, service) if cycle_id in cycles else None
    except CampaignLogUnreadable as e:
        raise http_error(
            503,
            "CAMPAIGN_LOG_UNREADABLE",
            "the archived log isn't the one its manifest records",
            {"cycle_id": cycle_id, "service": service},
        ) from e
    if text is None:
        raise http_error(
            404,
            "CAMPAIGN_LOG_NOT_FOUND",
            "this Campaign has no archived log of that cycle and container",
            {"cycle_id": cycle_id, "service": service},
        )
    return PlainTextResponse(text, headers=_HEADERS)


def _window(window: LogWindow) -> LogWindowResponse:
    return LogWindowResponse(
        cycle_id=window.cycle_id,
        since=window.since,
        until=window.until,
        ended=window.ended,
        complete=window.complete,
        archived_at=window.archived_at,
        not_collected=list(window.not_collected),
        logs=[
            ArchivedLogResponse(
                service=log.service,
                bytes=log.bytes,
                sha256=log.sha256,
                read_to=log.read_to,
                lost=log.lost,
                left_out=log.left_out,
                credentials_removed=log.credentials_removed,
            )
            for log in window.logs
        ],
    )
