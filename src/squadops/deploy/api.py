"""The deploy service's interface (SIP-0119 §3.2): read what is in service, ask for a revision,
verify it, authorize it. It takes a revision and an action, and never a command.

It keeps the runtime API's standard (``docs/architecture/api-route-lanes.md``): ``/api/v1``
resources, each under one scope, the standard error body, and a model for every answer.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from squadops.api.errors import http_error, server_error, unreadable_request
from squadops.api.token_refusals import token_refusal
from squadops.auth.models import (
    ROLE_SCOPES,
    AuthUnavailableError,
    IdentityResolutionError,
    Role,
    Scope,
    TokenValidationError,
)
from squadops.deploy.models import (
    Action,
    Authorization,
    Caller,
    Covers,
    DeployRecord,
    DeployRefused,
    NotScannable,
    RecordKind,
    RecordState,
    Refusal,
    ReleaseFile,
    ReleaseFileRefused,
    SubmissionPutOff,
)
from squadops.deploy.release_files import LONGEST_FILE_BYTES, ReleaseFiles
from squadops.deploy.service import DeployService, UnknownRecord
from squadops.ports.auth.authentication import AuthPort

logger = logging.getLogger(__name__)

#: The longest an authorization may stand. Provisional: the owner names the hours each time.
LONGEST_AUTHORIZATION_H = 7 * 24

#: How long a records file may take to arrive. Nobody else can send one meanwhile.
LONGEST_SENDING_S = 120

#: The status each refusal answers with, where it isn't 409.
_STATUS = {
    Refusal.MALFORMED: 422,
    Refusal.VERIFIER_IS_DEPLOYER: 403,
    Refusal.HOST_UNREADABLE: 503,
    Refusal.RUNTIME_UNREACHABLE: 503,
}

#: The realm's roles that this service answers, in the order one is named on a record when a
#: caller holds two.
_ROLES = (
    Role.DEPLOY_VERIFIER,
    Role.DEPLOYER,
    Role.RELEASE_PREPARER,
    Role.OUTCOME_REVIEWER,
    Role.ADMIN,
)


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeployRequest(_Asked):
    """The whole of what may be asked. Nothing in it is executed."""

    action: Action
    revision: str
    idempotency_key: str


class AuthorizationRequest(_Asked):
    revision: str
    covers: Covers
    hours: float = Field(gt=0, le=LONGEST_AUTHORIZATION_H)
    #: The one backup a restore's authorization names, as the refused rollback gave it.
    backup: str | None = None
    #: Answer with what the authorization would say, and authorize nothing.
    preview: bool = False


class Person(BaseModel):
    name: str
    client: str
    role: str

    @classmethod
    def of(cls, caller: Caller) -> Person:
        return cls(name=caller.name, client=caller.client, role=caller.role)


class StepOut(BaseModel):
    step: str
    started_at: datetime
    overdue_at: datetime
    ended_at: datetime | None
    result: str | None
    facts: dict[str, Any]


class BackupOut(BaseModel):
    name: str
    taken_at: datetime
    sha256: str
    nothing_writing: bool


class VerificationOut(BaseModel):
    result: str
    by: Person
    at: datetime
    readings: list[dict[str, Any]]


class RecordOut(BaseModel):
    record_id: str
    kind: RecordKind
    revision: str
    state: RecordState
    refusal: Refusal | None
    said: str
    found: dict[str, Any]
    requested_by: Person
    requested_at: datetime
    authorization_id: str | None
    retry_of: str | None
    leaves: str | None
    steps: list[StepOut]
    images: dict[str, str]
    backup: BackupOut | None
    runtime_deploy_id: str | None
    facts: dict[str, Any]
    verification: VerificationOut | None

    @classmethod
    def of(cls, r: DeployRecord) -> RecordOut:
        return cls(
            record_id=r.record_id,
            kind=r.kind,
            revision=r.revision,
            state=r.state,
            refusal=r.refusal,
            said=r.said,
            found=dict(r.found),
            requested_by=Person.of(r.requested_by),
            requested_at=r.requested_at,
            authorization_id=r.authorization_id,
            retry_of=r.retry_of,
            leaves=r.leaves,
            steps=[
                StepOut(
                    step=s.step,
                    started_at=s.started_at,
                    overdue_at=s.overdue_at,
                    ended_at=s.ended_at,
                    result=s.result,
                    facts=dict(s.facts),
                )
                for s in r.steps
            ],
            images=dict(r.images),
            backup=BackupOut(
                name=r.backup.name,
                taken_at=r.backup.taken_at,
                sha256=r.backup.sha256,
                nothing_writing=r.backup.nothing_writing,
            )
            if r.backup
            else None,
            runtime_deploy_id=r.runtime_deploy_id,
            facts=dict(r.facts),
            verification=VerificationOut(
                result=r.verification.result,
                by=Person.of(r.verification.by),
                at=r.verification.at,
                readings=[dict(x) for x in r.verification.readings],
            )
            if r.verification
            else None,
        )


class RecordsOut(BaseModel):
    deploys: list[RecordOut]


class AuthorizationOut(BaseModel):
    #: ``None`` on a preview, which authorized nothing.
    authorization_id: str | None
    revision: str
    covers: Covers
    by: Person
    given_at: datetime
    lapses_at: datetime
    backup: str | None
    #: What the revision changes against the known-good one, or what the restore loses.
    facts: dict[str, Any]

    @classmethod
    def of(cls, a: Authorization, *, preview: bool = False) -> AuthorizationOut:
        return cls(
            authorization_id=None if preview else a.authorization_id,
            revision=a.revision,
            covers=a.covers,
            by=Person.of(a.by),
            given_at=a.given_at,
            lapses_at=a.lapses_at,
            backup=a.backup,
            facts=dict(a.facts),
        )


class AuthorizationsOut(BaseModel):
    authorizations: list[AuthorizationOut]


class InServiceOut(BaseModel):
    #: The revisions the running images are labelled with. One, when every service is at it.
    revisions: list[str]
    record_id: str | None
    state: RecordState | None
    unreadable: str | None


class VerifiedOut(BaseModel):
    revision: str
    record_id: str


class RunningOut(BaseModel):
    record_id: str
    step: str | None


class UnfinishedOut(BaseModel):
    record_id: str
    backup: str
    owes: list[str]


class CurrentOut(BaseModel):
    in_service: InServiceOut
    known_good: VerifiedOut | None
    verified_before_it: VerifiedOut | None
    rollback_returns_to: str | None
    running: RunningOut | None
    box_held_by: str | None
    database_closed_to_writers: bool
    #: A restore that isn't settled, and what it still owes before a writer may come in.
    restore_unfinished: UnfinishedOut | None
    recovery_needed: bool
    recovery_overdue: bool
    overdue_at: datetime | None
    #: The record that waits for somebody.
    act_on: str | None


class ScannedOut(BaseModel):
    #: How many credentials of the deploy were looked for, and the shapes a key or a token has.
    secret_values: int
    shapes: list[str]
    #: Each credential that wasn't looked for, by what holds it, with why.
    not_scanned: dict[str, str]


class ReleaseFileOut(BaseModel):
    """A file that was scanned with no finding. Its sha256 is its name from here on."""

    sha256: str
    bytes: int
    files: list[str]
    scanned: ScannedOut
    submitted_by: Person
    at: datetime

    @classmethod
    def of(cls, f: ReleaseFile) -> ReleaseFileOut:
        return cls(
            sha256=f.sha256,
            bytes=f.bytes,
            files=list(f.files),
            scanned=ScannedOut(
                secret_values=f.scanned.secret_values,
                shapes=list(f.scanned.shapes),
                not_scanned=dict(f.scanned.not_scanned),
            ),
            submitted_by=Person.of(f.by),
            at=f.at,
        )


class UpOut(BaseModel):
    status: str


async def _caller(request: Request, scope: str) -> Caller:
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer "):
        raise http_error(401, "NOT_AUTHENTICATED", "Missing or invalid Authorization header")
    auth: AuthPort = request.app.state.auth
    try:
        claims = await auth.validate_token(header.removeprefix("Bearer "))
        identity = await auth.resolve_identity(claims)
    except (TokenValidationError, IdentityResolutionError, AuthUnavailableError) as failure:
        logger.warning("token refused: %s", failure)
        status, code, message, headers = token_refusal(failure)
        raise http_error(status, code, message, headers=headers) from None
    if scope not in identity.scopes:
        logger.warning("%s lacks %s for %s", identity.user_id, scope, request.url.path)
        raise http_error(403, "FORBIDDEN", f"Missing required scopes: {scope}")
    held = [r for r in _ROLES if r in identity.roles and scope in ROLE_SCOPES[r]]
    return Caller(
        subject=identity.user_id,
        client=claims.raw_claims.get("azp") or identity.user_id,
        name=identity.display_name,
        role=held[0] if held else "unnamed",
    )


def holding(scope: str) -> Callable[[Request], Awaitable[Caller]]:
    """FastAPI dependency: who asks, when they hold this scope."""

    async def dependency(request: Request) -> Caller:
        return await _caller(request, scope)

    return dependency


Reader = Annotated[Caller, Depends(holding(Scope.DEPLOYS_READ))]
Deployer = Annotated[Caller, Depends(holding(Scope.DEPLOYS_EXECUTE))]
Verifier = Annotated[Caller, Depends(holding(Scope.DEPLOYS_VERIFY))]
Owner = Annotated[Caller, Depends(holding(Scope.DEPLOYS_AUTHORIZE))]
Preparer = Annotated[Caller, Depends(holding(Scope.RELEASE_FILES_SUBMIT))]
FileReader = Annotated[Caller, Depends(holding(Scope.RELEASE_FILES_READ))]


def _service(request: Request) -> DeployService:
    return request.app.state.service


Service = Annotated[DeployService, Depends(_service)]


def _release_files(request: Request) -> ReleaseFiles:
    return request.app.state.release_files


Files = Annotated[ReleaseFiles, Depends(_release_files)]


async def _sent(request: Request, caller: Preparer, files: Files) -> AsyncIterator[bytes]:
    """The body, for a caller whose turn it is, and no more of it than a file may have. The turn lasts
    until the file is answered."""
    with files.turn(caller):
        sent = bytearray()
        try:
            async with asyncio.timeout(LONGEST_SENDING_S):
                async for part in request.stream():
                    sent += part
                    if len(sent) > LONGEST_FILE_BYTES:
                        most = f"A records file is {LONGEST_FILE_BYTES // 2**20} MB at most"
                        raise http_error(413, "RELEASE_FILE_TOO_LARGE", most)
        except TimeoutError:
            most = f"A records file arrives within {LONGEST_SENDING_S} s"
            raise http_error(408, "RELEASE_FILE_TOO_SLOW", most) from None
        yield bytes(sent)


router = APIRouter()


@router.get("/health")
def up() -> UpOut:
    """The service answers. It says nothing of the deploy, which ``current`` does."""
    return UpOut(status="ok")


@router.get("/api/v1/deploys/current")
def current(_: Reader, service: Service) -> CurrentOut:
    return CurrentOut.model_validate(service.current())


@router.get("/api/v1/deploys/procedure", response_class=PlainTextResponse)
def procedure(_: Reader, request: Request) -> PlainTextResponse:
    """How to recover by hand, from the service's own clone."""
    text = request.app.state.procedure()
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


@router.get("/api/v1/deploys")
def deploys(_: Reader, service: Service) -> RecordsOut:
    return RecordsOut(deploys=[RecordOut.of(r) for r in service.records()])


@router.get("/api/v1/deploys/{record_id}")
def deploy(record_id: str, _: Reader, service: Service) -> RecordOut:
    return RecordOut.of(service.record(record_id))


@router.post("/api/v1/deploys", status_code=201)
def request_deploy(
    body: DeployRequest, caller: Deployer, service: Service, response: Response
) -> RecordOut:
    """201 when it begins; 200 with the record there already was, for a request sent again or a
    revision that is in service and verified."""
    record, already = service.request(
        caller, action=body.action, revision=body.revision, key=body.idempotency_key
    )
    if already:
        response.status_code = 200
    return RecordOut.of(record)


@router.post("/api/v1/deploys/{record_id}/verifications", status_code=201)
def verify(record_id: str, caller: Verifier, service: Service, response: Response) -> RecordOut:
    """Take the baseline's readings now. The verifier asks for them, and doesn't send any."""
    record, already = service.verify(caller, record_id)
    if already:
        response.status_code = 200
    return RecordOut.of(record)


@router.get("/api/v1/deploy-authorizations")
def authorizations(_: Reader, service: Service) -> AuthorizationsOut:
    return AuthorizationsOut(
        authorizations=[AuthorizationOut.of(a) for a in service.authorizations()]
    )


@router.post("/api/v1/deploy-authorizations", status_code=201)
def authorize(
    body: AuthorizationRequest, caller: Owner, service: Service, response: Response
) -> AuthorizationOut:
    given = service.authorize(
        caller,
        revision=body.revision,
        covers=body.covers,
        hours=body.hours,
        backup=body.backup,
        preview=body.preview,
    )
    if body.preview:
        response.status_code = 200
    return AuthorizationOut.of(given, preview=body.preview)


@router.post("/api/v1/release-files", status_code=201)
def submit_release_file(
    sent: Annotated[bytes, Depends(_sent)], caller: Preparer, files: Files, response: Response
) -> ReleaseFileOut:
    """Scan a release's records file, a gzipped tar archive, for the deploy's secrets (§6.5). 201
    when it holds none and is kept; 200 when it was kept already. With a finding it is a 422 that
    names each one's file, line and kind, never its value, and nothing is kept. A 503 says that the
    deploy's credentials aren't all known, so nothing could be scanned; a 429, when to send it again."""
    kept, already = files.submit(caller, sent)
    if already:
        response.status_code = 200
    return ReleaseFileOut.of(kept)


def _kept(sha256: str, files: ReleaseFiles) -> ReleaseFile:
    found = files.kept(sha256)
    if found is None:
        raise http_error(404, "RELEASE_FILE_NOT_FOUND", "No file with that sha256 is kept")
    return found


@router.get("/api/v1/release-files/{sha256}")
def release_file(sha256: str, _: FileReader, files: Files) -> ReleaseFileOut:
    return ReleaseFileOut.of(_kept(sha256, files))


@router.get("/api/v1/release-files/{sha256}/content", response_class=Response)
def release_file_content(sha256: str, _: FileReader, files: Files) -> Response:
    """The file itself, which is what its sha256 says or isn't given."""
    _kept(sha256, files)
    content = files.content(sha256)
    if content is None:
        raise http_error(409, "RELEASE_FILE_CHANGED", "The kept file isn't what its sha256 says")
    name = f'attachment; filename="{sha256}.tar.gz"'
    return Response(content, media_type="application/gzip", headers={"Content-Disposition": name})


def create_app(
    service: DeployService,
    *,
    auth: AuthPort,
    procedure: Callable[[], str],
    release_files: ReleaseFiles,
) -> FastAPI:
    """Wrap a service that is already bound. It reads its journal's last state as it starts."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        service.recover()
        yield

    app = FastAPI(
        title="SquadOps deploy service",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.service, app.state.auth, app.state.procedure = service, auth, procedure
    app.state.release_files = release_files
    app.include_router(router)

    @app.exception_handler(DeployRefused)
    async def refused(_request: Request, failure: DeployRefused) -> JSONResponse:
        details = {
            "refusal": failure.refusal.value,
            "record_id": failure.record_id,
            **failure.details,
        }
        status = _STATUS.get(failure.refusal, 409)
        return _answer(http_error(status, "DEPLOY_REFUSED", failure.said, details))

    @app.exception_handler(ReleaseFileRefused)
    async def not_kept(request: Request, failure: ReleaseFileRefused) -> JSONResponse:
        logger.warning("a release file was refused: %s", failure.said)
        details = {"findings": [asdict(f) for f in failure.findings]}
        return _answer(http_error(422, "RELEASE_FILE_REFUSED", failure.said, details))

    @app.exception_handler(NotScannable)
    async def not_scanned(_request: Request, failure: NotScannable) -> JSONResponse:
        logger.error("a release file wasn't scanned: %s", failure)
        said = f"The file wasn't scanned, and isn't kept: {failure}"
        return _answer(http_error(503, "RELEASE_FILE_NOT_SCANNED", said))

    @app.exception_handler(SubmissionPutOff)
    async def put_off(_request: Request, failure: SubmissionPutOff) -> JSONResponse:
        after = {"Retry-After": str(failure.retry_after_s)}
        return _answer(http_error(429, "RELEASE_FILES_BUSY", failure.said, headers=after))

    @app.exception_handler(UnknownRecord)
    async def unknown(_request: Request, failure: UnknownRecord) -> JSONResponse:
        return _answer(http_error(404, "DEPLOY_NOT_FOUND", f"No deploy record {failure}"))

    @app.exception_handler(RequestValidationError)
    async def unreadable(_request: Request, failure: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": unreadable_request(failure.errors())}, status_code=422)

    @app.exception_handler(Exception)
    async def failed(request: Request, failure: Exception) -> JSONResponse:
        what = "The deploy service failed on this request"
        return _answer(server_error(request, what, failure, logger))

    return app


def _answer(error: Any) -> JSONResponse:
    return JSONResponse(
        {"detail": error.detail}, status_code=error.status_code, headers=error.headers
    )
