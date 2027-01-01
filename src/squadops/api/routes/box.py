"""``/api/v1/box``: who has the box. The operator's lease on it, outside every campaign (SIP-0109
§24dw; #2287), a deploy's hold on it (§24fu, SIP-0119 §3.5; #3532), and the engineering sessions beside
it (§24fx, SIP-0120 §3.6; #3913).

§9.3 records one owner of the box at a time. Inside a campaign the supervisor takes it at an
increment gate (``/api/v1/campaigns/{id}/lease``). Between campaigns the operator takes it here,
for its own inference, and every launch and run start waits while it holds it:
- **acquire** only while nobody else holds the box, no run is running or queued, and no campaign
  is live (every one is a draft, paused, escalated or completed); at most an hour, renewed by
  asking again;
- **release** only by the operator holding it. An expired lease holds nothing, and anyone may
  record its return.

Every change is a row of the operator lease's own log, refusals included, and goes to the
security audit. Reading needs ``campaigns:read``; changing it needs ``box:operate``. The reading
also names each agent held now and the run or duty that holds it (#3536).

**A deploy's hold** (``/deploy-hold``, scope ``box:deploy``) is the same one lease with the deploy
service as its holder. It has no expiry: it ends when the deploy that holds it gives it back. Its
rows are in a log of its own, refusals included, and go to the security audit too.

**An engineering session** (``/engineering-session``, scope ``box:engineering``) is no lease: the squad
keeps the box. The host's side of it says when one opens and when it closes, and the runtime keeps it
apart from a Campaign that asks for the engine to itself. Its rows are a log of their own, as above.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from squadops.api.box_schemas import (
    BoxLeaseResponse,
    DeployHoldEntryResponse,
    DeployHoldReleaseRequest,
    DeployHoldRequest,
    DeployHoldResultResponse,
    EngineeringSessionCloseRequest,
    EngineeringSessionEntryResponse,
    EngineeringSessionOpenRequest,
    EngineeringSessionResponse,
    EngineeringSessionResultResponse,
    FocusLeaseResponse,
    HoldingRunResponse,
    OperatorLeaseEntryResponse,
    OperatorLeaseRequest,
    OperatorLeaseResultResponse,
    OperatorReleaseRequest,
)
from squadops.api.campaign_schemas import LeaseResponse
from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.routes.campaigns.campaigns import actor_from
from squadops.api.runtime.deps import (
    get_audit_port,
    get_box_reader,
    get_campaign_registry,
    get_cycle_registry,
    get_focus_lease_port,
)
from squadops.auth.models import AuditEvent, Identity, Scope
from squadops.campaigns.box import (
    OperatorLeaseChange,
    OperatorLeaseEntry,
    OperatorLeaseOperation,
    OperatorLeaseRefused,
)
from squadops.campaigns.deploy_hold import (
    DeployHoldChange,
    DeployHoldEntry,
    DeployHoldOperation,
    DeployHoldRefused,
)
from squadops.campaigns.engineering_session import (
    EngineeringSessionChange,
    EngineeringSessionEntry,
    EngineeringSessionOperation,
    EngineeringSessionRefused,
)
from squadops.cycles.models import RunNotFoundError, RunStatus

router = APIRouter(prefix="/api/v1/box", tags=["box"])

#: The log rows a read returns: the recent handovers, enough to see who has had the box.
LOG_ROWS_SHOWN = 20


@router.get("/lease")
async def get_box_lease(
    request: Request,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> BoxLeaseResponse:
    """The box's lease, whoever holds it, the latest rows of the operator lease's log and of the
    deploy hold's, the engineering session open beside it with its log's, and the agents held now."""
    registry = get_campaign_registry(request)
    lease = await registry.box_lease()
    log = await registry.operator_lease_log(limit=LOG_ROWS_SHOWN)
    holds = await registry.deploy_hold_log(limit=LOG_ROWS_SHOWN)
    session = await registry.engineering_session()
    sessions = await registry.engineering_session_log(limit=LOG_ROWS_SHOWN)
    return BoxLeaseResponse(
        lease=LeaseResponse.of(lease, datetime.now(UTC)) if lease is not None else None,
        log=[OperatorLeaseEntryResponse.of(e) for e in log],
        deploy_hold_log=[DeployHoldEntryResponse.of(e) for e in holds],
        engineering_session=EngineeringSessionResponse.of(session) if session else None,
        engineering_session_log=[EngineeringSessionEntryResponse.of(e) for e in sessions],
        focus_leases=await _agents_held(request),
    )


async def _agents_held(request: Request) -> list[FocusLeaseResponse] | None:
    """Every agent held now, each with the run that holds it, or ``None`` where the runtime has no
    database and keeps no such leases."""
    agents = get_focus_lease_port(request)
    if agents is None:
        return None
    held = await agents.list_active_leases()
    runs = {ref: await _holding_run(request, ref) for ref in {x.owner_ref for x in held}}
    return [FocusLeaseResponse.of(lease, runs[lease.owner_ref]) for lease in held]


async def _holding_run(request: Request, owner_ref: str) -> HoldingRunResponse | None:
    """The run ``owner_ref`` names, or ``None`` when it names none: a duty's assignment, or a run
    the registry doesn't have."""
    registry = get_cycle_registry(request)
    try:
        run = await registry.get_run(owner_ref)
    except RunNotFoundError:
        return None
    cycle = await registry.get_cycle(run.cycle_id)
    return HoldingRunResponse(
        project_id=cycle.project_id,
        cycle_id=run.cycle_id,
        status=RunStatus(run.status).value,
    )


@router.post("/lease")
async def acquire_box_lease(
    request: Request,
    body: OperatorLeaseRequest,
    identity: Identity | None = Depends(require_scopes(Scope.BOX_OPERATE)),
) -> OperatorLeaseResultResponse:
    """The operator takes the box. Refused, and recorded, while the supervisor, another operator
    or a deploy holds it (``box_held``), a run is running or queued (``run_in_flight``), or a
    campaign is live (``campaign_live``)."""
    actor, role = actor_from(identity)
    change = OperatorLeaseChange(
        operation=OperatorLeaseOperation.ACQUIRE,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        expires_in_s=body.expires_in_s,
    )
    runs = await get_box_reader(request).runs_running_or_queued()
    return await _change(request, change, identity, runs)


@router.post("/lease/release")
async def release_box_lease(
    request: Request,
    body: OperatorReleaseRequest,
    identity: Identity | None = Depends(require_scopes(Scope.BOX_OPERATE)),
) -> OperatorLeaseResultResponse:
    """The operator gives the box back. Only the operator holding it may (``not_lease_holder``);
    a lease past its expiry holds nothing, and releasing it records the return."""
    actor, role = actor_from(identity)
    change = OperatorLeaseChange(
        operation=OperatorLeaseOperation.RELEASE,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
    )
    return await _change(request, change, identity, ())


@router.post("/deploy-hold")
async def take_deploy_hold(
    request: Request,
    body: DeployHoldRequest,
    identity: Identity | None = Depends(require_scopes(Scope.BOX_DEPLOY)),
) -> DeployHoldResultResponse:
    """A deploy takes the box, and nothing launches until it gives it back. The deploy that holds
    it already moves when it is overdue. Refused, and recorded, while a run is running or queued
    (``run_in_flight``), while a campaign has started and hasn't completed (``campaign_live``, a
    paused or an escalated one included), or while the supervisor, the operator or another deploy
    holds it (``box_held``). ``supersedes`` takes it over from the deploy it names, whatever runs,
    and is refused when that one doesn't hold it (``not_hold_holder``).

    The runs are read again once the box is taken, since one that started between the first reading
    and the hold is on the box. Only then is the hold confirmed, and only a confirmed one is answered
    with success. A run found gives the box back, and the refusal is that acquisition's answer from
    then on. Whoever finds an acquisition that nobody confirmed, by the same key or another, makes
    the reading that is missing. One that has ended is refused (``not_hold_holder``), whether or not
    anybody made it before then."""
    actor, role = actor_from(identity)
    change = DeployHoldChange(
        operation=DeployHoldOperation.ACQUIRE,
        deploy_id=body.deploy_id,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        overdue_at=body.overdue_at,
        supersedes=body.supersedes,
    )
    reader = get_box_reader(request)
    taken = await _change_deploy_hold(
        request, change, identity, await reader.runs_running_or_queued()
    )
    lease, since = taken.lease, taken.entry.held_since
    stands = lease is not None and (lease.deploy_id, lease.acquired_at) == (body.deploy_id, since)
    if stands and lease is not None and lease.confirmed_at is not None:
        return taken
    confirm = DeployHoldChange(
        operation=DeployHoldOperation.CONFIRM,
        deploy_id=body.deploy_id,
        actor=actor,
        actor_role=role,
        reason="the runs read again, with the box taken",
        idempotency_key=f"{body.idempotency_key}:confirm",
        held_since=since,
    )
    confirmed = await _change_deploy_hold(
        request, confirm, identity, await reader.runs_running_or_queued()
    )
    return taken.model_copy(update={"lease": confirmed.lease})


@router.post("/deploy-hold/release")
async def release_deploy_hold(
    request: Request,
    body: DeployHoldReleaseRequest,
    identity: Identity | None = Depends(require_scopes(Scope.BOX_DEPLOY)),
) -> DeployHoldResultResponse:
    """The box goes back to the squad. Refused unless the deploy named holds it
    (``not_hold_holder``), the squad's own box included."""
    actor, role = actor_from(identity)
    change = DeployHoldChange(
        operation=DeployHoldOperation.RELEASE,
        deploy_id=body.deploy_id,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
    )
    return await _change_deploy_hold(request, change, identity, ())


@router.post("/engineering-session")
async def open_engineering_session(
    request: Request,
    body: EngineeringSessionOpenRequest,
    identity: Identity | None = Depends(require_scopes(Scope.BOX_ENGINEERING)),
) -> EngineeringSessionResultResponse:
    """An engineering session opens beside the squad's work. Refused, and recorded, while a live
    Campaign asks for the engine to itself (``reserved_campaign_live``, one that waits to launch
    included), a deploy holds the box (``deploy_holds_the_box``) or another session is open
    (``session_open``). Nothing else refuses it.

    The session that is open, asked for again as it was opened, is answered with the row that opened it.
    With another end, or for somebody else, it is ``session_open``: a session's end never moves. One that
    has ended isn't opened again (``session_over``)."""
    actor, role = actor_from(identity)
    change = EngineeringSessionChange(
        operation=EngineeringSessionOperation.OPEN,
        session_id=body.session_id,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        holder=body.holder,
        ends_at=body.ends_at,
    )
    return await _change_engineering_session(request, change, identity)


@router.post("/engineering-session/close")
async def close_engineering_session(
    request: Request,
    body: EngineeringSessionCloseRequest,
    identity: Identity | None = Depends(require_scopes(Scope.BOX_ENGINEERING)),
) -> EngineeringSessionResultResponse:
    """The session is over, and a Campaign that waited for it launches by itself. Refused while another
    session is the open one (``not_session_holder``). Closing one that has already ended by its time
    records its return."""
    actor, role = actor_from(identity)
    change = EngineeringSessionChange(
        operation=EngineeringSessionOperation.CLOSE,
        session_id=body.session_id,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
    )
    return await _change_engineering_session(request, change, identity)


async def _change_engineering_session(
    request: Request, change: EngineeringSessionChange, identity: Identity | None
) -> EngineeringSessionResultResponse:
    registry = get_campaign_registry(request)
    try:
        result = await registry.change_engineering_session(change)
    except EngineeringSessionRefused as refused:
        _audit(request, identity, refused.entry)
        entry = refused.entry
        raise http_error(
            409,
            "ENGINEERING_SESSION_REFUSED",
            f"the engineering session can't {change.operation.value}: {entry.refusal}"
            + (f" ({'; '.join(entry.reasons)})" if entry.reasons else ""),
            {"seq": entry.seq, "refusal": str(entry.refusal), "reasons": list(entry.reasons)},
        ) from refused
    if not result.replayed:
        _audit(request, identity, result.entry)
    return EngineeringSessionResultResponse(
        entry=EngineeringSessionEntryResponse.of(result.entry),
        replayed=result.replayed,
        session=EngineeringSessionResponse.of(result.session) if result.session else None,
    )


async def _change_deploy_hold(
    request: Request,
    change: DeployHoldChange,
    identity: Identity | None,
    runs: tuple[str, ...],
) -> DeployHoldResultResponse:
    registry = get_campaign_registry(request)
    try:
        result = await registry.change_deploy_hold(change, runs_in_flight=runs)
    except DeployHoldRefused as refused:
        _audit(request, identity, refused.entry)
        entry = refused.entry
        raise http_error(
            409,
            "DEPLOY_HOLD_REFUSED",
            f"the deploy's hold on the box can't {change.operation.value}: {entry.refusal}"
            + (f" ({'; '.join(entry.reasons)})" if entry.reasons else ""),
            {"seq": entry.seq, "refusal": str(entry.refusal), "reasons": list(entry.reasons)},
        ) from refused
    if not result.replayed:
        _audit(request, identity, result.entry)
    return DeployHoldResultResponse(
        entry=DeployHoldEntryResponse.of(result.entry),
        replayed=result.replayed,
        lease=LeaseResponse.of(result.lease, datetime.now(UTC)) if result.lease else None,
    )


async def _change(
    request: Request,
    change: OperatorLeaseChange,
    identity: Identity | None,
    runs: tuple[str, ...],
) -> OperatorLeaseResultResponse:
    registry = get_campaign_registry(request)
    try:
        result = await registry.change_operator_lease(change, runs_in_flight=runs)
    except OperatorLeaseRefused as refused:
        _audit(request, identity, refused.entry)
        raise http_error(
            409,
            "OPERATOR_LEASE_REFUSED",
            f"the box's lease can't {change.operation.value}: {refused.entry.refusal}"
            + (f" ({'; '.join(refused.entry.reasons)})" if refused.entry.reasons else ""),
            {
                "seq": refused.entry.seq,
                "refusal": str(refused.entry.refusal),
                "reasons": list(refused.entry.reasons),
            },
        ) from refused
    if not result.replayed:
        _audit(request, identity, result.entry)
    return OperatorLeaseResultResponse(
        entry=OperatorLeaseEntryResponse.of(result.entry),
        replayed=result.replayed,
        lease=LeaseResponse.of(result.lease, datetime.now(UTC)) if result.lease else None,
    )


def _audit(
    request: Request,
    identity: Identity | None,
    entry: OperatorLeaseEntry | DeployHoldEntry | EngineeringSessionEntry,
) -> None:
    """A change of the operator's lease, of a deploy's hold or of an engineering session, to the
    security audit. Fail-open: the row is the record, and it stands whether or not the audit takes it."""
    audit = get_audit_port(request)
    if audit is None:
        return
    change = "lease"
    named: tuple[tuple[str, str], ...] = ()
    if isinstance(entry, DeployHoldEntry):
        change, named = "deploy_hold", (("deploy_id", entry.deploy_id),)
    elif isinstance(entry, EngineeringSessionEntry):
        change, named = "engineering_session", (("session_id", entry.session_id),)
    try:
        audit.record(
            AuditEvent(
                action=f"box.{change}_{entry.operation.value}",
                actor_id=identity.user_id if identity is not None else "anonymous",
                actor_type=identity.identity_type if identity is not None else "unknown",
                resource_type="box",
                resource_id="box",
                result="denied" if entry.refusal else "success",
                denial_reason=str(entry.refusal) if entry.refusal else None,
                metadata=(("seq", str(entry.seq)), ("reason", entry.reason))
                + named
                + tuple(("read", r) for r in entry.reasons),
                request_id=request.headers.get("X-Request-ID"),
            )
        )
    except Exception:  # noqa: BLE001 — fail-open, as the port's contract says
        pass
