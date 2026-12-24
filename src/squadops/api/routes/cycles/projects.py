"""
Project API routes (SIP-0064 §9.1).
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse

from squadops.api.cycle_schemas import (
    ContributionRequest,
    ContributionResponse,
    DerivedProfileResponse,
    DevelopmentConfigurationRecordedResponse,
    DevelopmentConfigurationRequest,
    DevelopmentConfigurationResponse,
    InheritedBaselineRequest,
    InheritedBaselineResponse,
    InitializationRequest,
    InitializationResponse,
    IntegrationCheckFailureResponse,
    IntegrationCheckRequest,
    IntegrationCheckResponse,
    IntegrationCheckRowResponse,
    ProjectArchiveRequest,
    ProjectEventResponse,
    ProjectHistoryResponse,
    ProjectRegistrationRequest,
    ProjectRegistrationResponse,
    ProjectResponse,
    ProjectRestoreRequest,
    ProjectUpdateRequest,
    ProjectValidationRequest,
    SourceFileResponse,
    SourceSyncRequest,
    SourceSyncResponse,
    UnintegratedIncrementResponse,
)
from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.routes.cycles.mapping import project_to_response
from squadops.api.runtime.deps import (
    get_campaign_registry,
    get_cycle_registry,
    get_goal_set_registry,
    get_project_locator_policy,
    get_project_registry,
    get_review_request_tokens,
    get_review_requests,
    get_sandbox_client,
    get_source_repository,
)
from squadops.auth.models import Identity, Scope
from squadops.campaigns.unintegrated import unintegrated_increments
from squadops.cycles.models import DerivedProfileNotFoundError
from squadops.ports.projects.review_request import ReviewRequestFailed
from squadops.ports.sandbox import SandboxFault
from squadops.projects.archive import archive_project, request_hash, restore_project
from squadops.projects.configuration import configure_project
from squadops.projects.contribution import ContributionRefused, contribute
from squadops.projects.development_configuration import (
    ConfigurationInvalid,
    DevelopmentConfiguration,
)
from squadops.projects.initialization import InitializationRefused, initialize_project
from squadops.projects.integration_check import Failure, NoSourceRepository, check_integration
from squadops.projects.models import SourceUnavailable
from squadops.projects.registration import RegistrationRefused, prepare_registration
from squadops.projects.sync import SyncRefused, sync_project
from squadops.projects.validation import validate_project
from squadops.projects.workspaces import SandboxUnavailable, capture_inherited_baseline

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


@router.get("", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def list_projects(request: Request) -> list[ProjectResponse]:

    registry = get_project_registry(request)
    projects = await registry.list_projects()
    return [project_to_response(p) for p in projects]


@router.post("", status_code=201)
async def register_project(
    request: Request,
    body: ProjectRegistrationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> ProjectRegistrationResponse:
    """Register an existing product (SIP-0112 FR-02, E.4.1), as ``REGISTERING`` until its source
    is proven reachable (E.4.2). Registering a product is the owner's act: ``admin:write`` (R6).
    A retry with the same key and body replays; the same key with another body is a conflict."""
    try:
        registration = prepare_registration(
            idempotency_key=body.idempotency_key,
            project_id=body.project_id,
            name=body.name,
            description=body.description,
            tags=body.tags,
            repo_uri=body.source.repo_uri,
            base_ref=body.source.base_ref,
            contribution_mode=body.source.contribution_mode,
            repository_root=body.source.repository_root,
            owner=body.ownership.owner,
            delegated_actions=body.ownership.delegated_actions,
            acceptance_policy_ref=body.ownership.acceptance_policy_ref,
            policy=get_project_locator_policy(request),
        )
    except RegistrationRefused as e:
        raise http_error(422, e.code, str(e), e.details or None) from e
    actor = identity.user_id if identity is not None else "anonymous"
    project, replayed = await get_project_registry(request).register_project(
        registration, actor=actor
    )
    return ProjectRegistrationResponse(
        project=project_to_response(project),
        idempotency_key=registration.idempotency_key,
        replayed=replayed,
    )


@router.post("/{project_id}/validate")
async def validate_registered_project(
    request: Request,
    project_id: str,
    body: ProjectValidationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> ProjectRegistrationResponse:
    """Reach a registered Project's source through the managed clone (SIP-0112 E.4.2): READY
    at the base ref's commit, or FAILED_REGISTRATION with the reason. A failure is an answer,
    not an error: the Project records it, and a retry validates again. A READY Project is
    re-validated (E.4.4): its baseline moves to the upstream's commit, and a source that can't be
    reached is a 502 that leaves it READY where it was."""
    try:
        project, replayed = await validate_project(
            project_id,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            actor=identity.user_id if identity is not None else "anonymous",
            idempotency_key=body.idempotency_key,
            tokens=(
                {project_id: body.token.get_secret_value()}
                if body.token is not None
                else get_review_request_tokens(request)
            ),
        )
    except SourceUnavailable as e:
        raise http_error(502, "SOURCE_UNAVAILABLE", f"{e.reason}: {e}") from e
    return ProjectRegistrationResponse(
        project=project_to_response(project),
        idempotency_key=body.idempotency_key,
        replayed=replayed,
    )


@router.put("/{project_id}")
async def update_project(
    request: Request,
    project_id: str,
    body: ProjectUpdateRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> ProjectRegistrationResponse:
    """Change a Project Record's descriptive fields at the version the caller read (SIP-0112
    E.4.5; §API's "Version-preconditioned Project Record ... update"). A version another change
    moved past is 409 ``STALE_PROJECT_VERSION``. Its source, owner and lifecycle have their own
    acts, and its Development Configuration its own revisioned route."""
    changes = body.changes()
    if not changes:
        raise http_error(
            422, "VALIDATION_ERROR", "an update names at least one of name, description and tags"
        )
    project, replayed = await get_project_registry(request).record_update(
        project_id,
        changes=changes,
        expected_version=body.expected_version,
        actor=identity.user_id if identity is not None else "anonymous",
        idempotency_key=body.idempotency_key,
        request_hash=request_hash(
            "update", project_id, expected_version=body.expected_version, **changes
        ),
    )
    return ProjectRegistrationResponse(
        project=project_to_response(project),
        idempotency_key=body.idempotency_key,
        replayed=replayed,
    )


@router.post("/{project_id}/archive")
async def archive(
    request: Request,
    project_id: str,
    body: ProjectArchiveRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> ProjectRegistrationResponse:
    """Archive a READY Project (SIP-0112 E.4.5): no new Cycle or Campaign starts on it, and
    nothing of it is erased. Refused while work is under way on it (409
    ``PROJECT_HAS_ACTIVE_WORK``, naming the work), or when its record moved past
    ``expected_version`` (409 ``STALE_PROJECT_VERSION``: read its history, and ask again)."""
    project, replayed = await archive_project(
        project_id,
        registry=get_project_registry(request),
        cycles=get_cycle_registry(request),
        campaigns=get_campaign_registry(request),
        expected_version=body.expected_version,
        actor=identity.user_id if identity is not None else "anonymous",
        reason=body.reason,
        idempotency_key=body.idempotency_key,
    )
    return ProjectRegistrationResponse(
        project=project_to_response(project),
        idempotency_key=body.idempotency_key,
        replayed=replayed,
    )


@router.post("/{project_id}/restore")
async def restore(
    request: Request,
    project_id: str,
    body: ProjectRestoreRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> ProjectRegistrationResponse:
    """Restore an archived Project to READY through validation (SIP-0112 FR-16, E.4.5). A source
    that can't be reached is a 502, and the Project stays archived."""
    try:
        project, replayed = await restore_project(
            project_id,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            expected_version=body.expected_version,
            actor=identity.user_id if identity is not None else "anonymous",
            idempotency_key=body.idempotency_key,
            tokens=(
                {project_id: body.token.get_secret_value()}
                if body.token is not None
                else get_review_request_tokens(request)
            ),
        )
    except SourceUnavailable as e:
        raise http_error(502, "SOURCE_UNAVAILABLE", f"{e.reason}: {e}") from e
    return ProjectRegistrationResponse(
        project=project_to_response(project),
        idempotency_key=body.idempotency_key,
        replayed=replayed,
    )


def _configuration(configuration: DevelopmentConfiguration) -> DevelopmentConfigurationResponse:
    return DevelopmentConfigurationResponse(
        project_id=configuration.project_id,
        revision=configuration.revision,
        document=configuration.to_document(),
    )


@router.post("/{project_id}/development-configurations", status_code=201)
async def record_development_configuration(
    request: Request,
    project_id: str,
    body: DevelopmentConfigurationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> DevelopmentConfigurationRecordedResponse:
    """Record the next revision of a READY Project's Development Configuration (SIP-0112 E.4.2):
    its checks and start declaration, validated, with the repository's instruction sources at
    the baseline commit."""
    try:
        configuration, replayed = await configure_project(
            project_id,
            body.model_dump(include={"technical", "quality"}, exclude_none=True),
            expected_revision=body.expected_revision,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            actor=identity.user_id if identity is not None else "anonymous",
            idempotency_key=body.idempotency_key,
        )
    except ConfigurationInvalid as e:
        raise http_error(422, "CONFIGURATION_INVALID", str(e), {"field": e.field}) from e
    return DevelopmentConfigurationRecordedResponse(
        configuration=_configuration(configuration),
        idempotency_key=body.idempotency_key,
        replayed=replayed,
    )


@router.get(
    "/{project_id}/development-configuration",
    dependencies=[Depends(require_scopes(Scope.CYCLES_READ))],
)
async def get_current_development_configuration(
    request: Request, project_id: str
) -> DevelopmentConfigurationResponse:
    """The Project's current Development Configuration revision."""
    return _configuration(
        await get_project_registry(request).get_development_configuration(project_id)
    )


@router.get(
    "/{project_id}/development-configurations/{revision}",
    dependencies=[Depends(require_scopes(Scope.CYCLES_READ))],
)
async def get_development_configuration_revision(
    request: Request, project_id: str, revision: int
) -> DevelopmentConfigurationResponse:
    """One revision, as a unit pinned it: revisions are never edited."""
    return _configuration(
        await get_project_registry(request).get_development_configuration(project_id, revision)
    )


@router.post("/{project_id}/baselines", status_code=201)
async def capture_baseline(
    request: Request,
    project_id: str,
    body: InheritedBaselineRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> InheritedBaselineResponse:
    """Run the product's own checks on its pinned, unmodified baseline in the sandbox, and record
    what happened (SIP-0112 FR-20, E.4.2): PASS and FAIL attributed inherited, UNVERIFIED with
    the reason a check couldn't run."""
    try:
        baseline, replayed = await capture_inherited_baseline(
            project_id,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            sandbox=get_sandbox_client(request),
            actor=identity.user_id if identity is not None else "anonymous",
            idempotency_key=body.idempotency_key,
        )
    except (SandboxUnavailable, SandboxFault) as e:
        raise http_error(503, "SANDBOX_UNAVAILABLE", str(e)) from e
    return InheritedBaselineResponse(
        project_id=project_id,
        document=baseline.to_document(),
        replayed=replayed,
        derived_profile=await _derived_profile(request, project_id),
    )


@router.get("/{project_id}/baseline", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def get_baseline(request: Request, project_id: str) -> InheritedBaselineResponse:
    """The Project's latest inherited baseline, and the profile derived with it."""
    baseline = await get_project_registry(request).get_inherited_baseline(project_id)
    return InheritedBaselineResponse(
        project_id=project_id,
        document=baseline.to_document(),
        derived_profile=await _derived_profile(request, project_id),
    )


@router.get("/{project_id}/profile", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def get_profile(request: Request, project_id: str) -> DerivedProfileResponse:
    """The derived development profile recorded with the Project's latest inherited baseline
    (SIP-0112 H.4, contract 8): what the squad's roles depend on in the product, and each gap."""
    profile = await get_project_registry(request).get_derived_profile(project_id)
    return DerivedProfileResponse(project_id=project_id, document=profile.to_document())


async def _derived_profile(request: Request, project_id: str) -> dict[str, Any] | None:
    try:
        profile = await get_project_registry(request).get_derived_profile(project_id)
    except DerivedProfileNotFoundError:
        return None
    return profile.to_document()


@router.post("/{project_id}/contributions", status_code=201)
async def contribute_change(
    request: Request,
    project_id: str,
    body: ContributionRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> ContributionResponse:
    """Contribute a run's verified, captured change through the Project's own process (SIP-0112
    FR-06, E.4.3), and record it pending. The owner's act: nothing leaves the deploy without
    it. ``review_request`` pushes the branch and opens the pull request; ``patch_export``
    records the run's patch as the contribution."""
    try:
        contribution, replayed = await contribute(
            project_id,
            body.cycle_id,
            body.run_id,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            forge=get_review_requests(request),
            tokens=(
                {project_id: body.token.get_secret_value()}
                if body.token is not None
                else get_review_request_tokens(request)
            ),
            actor=identity.user_id if identity is not None else "anonymous",
            idempotency_key=body.idempotency_key,
        )
    except ContributionRefused as e:
        raise http_error(409, "CONTRIBUTION_REFUSED", str(e)) from e
    except (SourceUnavailable, ReviewRequestFailed) as e:
        raise http_error(502, "CONTRIBUTION_FAILED", str(e)) from e
    return ContributionResponse(contribution=contribution.to_document(), replayed=replayed)


@router.get(
    "/{project_id}/contributions", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))]
)
async def list_contributions(request: Request, project_id: str) -> list[ContributionResponse]:
    """A Project's contributions, oldest first: pending until the product takes them."""
    contributions = await get_project_registry(request).contributions(project_id)
    return [ContributionResponse(contribution=c.to_document()) for c in contributions]


@router.get(
    "/{project_id}/unintegrated-increments",
    dependencies=[Depends(require_scopes(Scope.CYCLES_READ))],
)
async def list_unintegrated_increments(
    request: Request, project_id: str
) -> list[UnintegratedIncrementResponse]:
    """The increments the Project's Campaigns accepted that its integrated commit doesn't carry
    yet (SIP-0109 §24dc, #2863), each with where it stands: ``not_contributed``,
    ``contribution_pending``, ``merged_not_synced`` or ``contribution_closed``. Empty when every
    one is integrated, so a supervisor can gate a draft on it. Read-only: the managed clone reads
    the history, and nothing reaches the forge, so a merge reads as pending until a sync records it:
    ``POST /api/v1/projects/{id}/integration-check`` (SIP-0112 H.30) is the draft's write.

    ``contribution_closed`` keeps blocking, with the closed request's ``review_url``. Its recovery
    is the owner's: on the forge, reopen the request and merge it with a merge commit, then sync and
    re-validate; or dismiss it, ``POST /api/v1/campaigns/{id}/contribution-dismissal`` (§24dg), which
    clears the row. ``squadops campaigns contribute`` answers the closed record and opens nothing."""
    registry = get_project_registry(request)
    project = await registry.get_project(project_id)
    if project.source is None:
        raise http_error(
            409,
            "NO_SOURCE_REPOSITORY",
            f"{project_id} is a sample application: it has no integrated commit, and its "
            "Campaigns contribute nothing",
        )
    increments = await unintegrated_increments(
        project,
        campaigns=get_campaign_registry(request),
        contributions=await registry.contributions(project_id),
        repository=get_source_repository(request),
        goal_sets=get_goal_set_registry(request),
    )
    return [
        UnintegratedIncrementResponse(
            campaign_id=i.campaign_id,
            campaign_state=i.campaign_state,
            cycle_id=i.cycle_id,
            title=i.title,
            commit=i.commit,
            standing=i.standing.value,
            review_url=i.review_url,
        )
        for i in increments
    ]


def _failure(failure: Failure | None) -> IntegrationCheckFailureResponse | None:
    if failure is None:
        return None
    return IntegrationCheckFailureResponse(reason=str(failure.reason), message=failure.message)


@router.post("/{project_id}/integration-check")
async def check_project_integration(
    request: Request,
    project_id: str,
    body: IntegrationCheckRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> IntegrationCheckResponse:
    """The integration check the next Campaign's draft makes (SIP-0112 H.30, #2862), in one
    request: where the Project's unintegrated set (``GET …/unintegrated-increments``) has a row
    ``contribution_pending``, sync, reading each pending review request's merge on the forge; where
    a row stands ``merged_not_synced``, re-validate, so the integrated commit carries it; then
    answer the set that remains, each row with what it waits on. ``clear`` means the draft may
    proceed.

    The supervisor's and the owner's (``campaigns:manage``): the draft is theirs. The token is the
    request's, else the one the deploy holds for the Project, for this request's reads only. With
    neither, a pending row's merge isn't read, and ``merge_state_unread`` says so (``no_token``).
    The forge is only read. One sync is recorded per upstream commit, so a check repeated there
    replays it. A sync or re-validation that fails is answered with its reason, never retried
    here."""
    try:
        check = await check_integration(
            project_id,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            forge=get_review_requests(request),
            campaigns=get_campaign_registry(request),
            goal_sets=get_goal_set_registry(request),
            tokens=(
                {project_id: body.token.get_secret_value()}
                if body.token is not None
                else get_review_request_tokens(request)
            ),
            actor=identity.user_id if identity is not None else "anonymous",
        )
    except NoSourceRepository as e:
        raise http_error(409, "NO_SOURCE_REPOSITORY", str(e)) from e
    return IntegrationCheckResponse(
        project_id=project_id,
        clear=check.clear,
        integrated_commit_before=check.integrated_commit_before,
        integrated_commit=check.integrated_commit,
        sync=(
            SourceSyncResponse(document=dict(check.sync), replayed=check.sync_replayed)
            if check.sync is not None
            else None
        ),
        merge_state_unread=_failure(check.merge_state_unread),
        revalidated_at=check.revalidated_at,
        validation_failed=_failure(check.validation_failed),
        unreconciled=dict(check.unreconciled) if check.unreconciled is not None else None,
        next_step=check.next_step,
        remaining=[
            IntegrationCheckRowResponse(
                campaign_id=w.increment.campaign_id,
                campaign_state=w.increment.campaign_state,
                cycle_id=w.increment.cycle_id,
                title=w.increment.title,
                commit=w.increment.commit,
                standing=w.increment.standing.value,
                review_url=w.increment.review_url,
                waits_on=w.waits_on.value,
                clears_when=w.clears_when,
            )
            for w in check.remaining
        ],
    )


@router.post("/{project_id}/initializations", status_code=201)
async def initialize_greenfield_project(
    request: Request,
    project_id: str,
    body: InitializationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> InitializationResponse:
    """Make a greenfield Project's first commit (SIP-0112 FR-01, E.4.6): the SIP-0105
    blueprint's layout, rendered from the approved interface manifest, pushed to the empty
    branch its owner made, never forced. The owner's act, once per Project; validation follows
    as for any registered product."""
    try:
        initialization, replayed = await initialize_project(
            project_id,
            body.manifest,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            tokens=(
                {project_id: body.token.get_secret_value()}
                if body.token is not None
                else get_review_request_tokens(request)
            ),
            actor=identity.user_id if identity is not None else "anonymous",
            idempotency_key=body.idempotency_key,
            now=datetime.now(UTC),
        )
    except InitializationRefused as e:
        raise http_error(409, "INITIALIZATION_REFUSED", str(e)) from e
    except SourceUnavailable as e:
        if e.reason == "not_empty":
            raise http_error(409, "INITIALIZATION_REFUSED", str(e)) from e
        raise http_error(502, "INITIALIZATION_FAILED", str(e)) from e
    return InitializationResponse(initialization=initialization.to_document(), replayed=replayed)


@router.get(
    "/{project_id}/initializations", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))]
)
async def list_initializations(request: Request, project_id: str) -> list[InitializationResponse]:
    """A greenfield Project's initialization, or none for a product that existed before it was
    registered."""
    initialization = await get_project_registry(request).get_initialization(project_id)
    return (
        []
        if initialization is None
        else [InitializationResponse(initialization=initialization.to_document())]
    )


@router.post("/{project_id}/syncs", status_code=201)
async def sync_upstream(
    request: Request,
    project_id: str,
    body: SourceSyncRequest,
    identity: Identity | None = Depends(require_scopes(Scope.ADMIN_WRITE)),
) -> SourceSyncResponse:
    """Fetch the product's base ref and record its drift from the approved development baseline,
    by the category of evidence it invalidates, and where each pending contribution stands
    (SIP-0112 FR-21, E.4.4). Moves nothing else: validation advances the baseline."""
    try:
        document, replayed = await sync_project(
            project_id,
            registry=get_project_registry(request),
            repository=get_source_repository(request),
            forge=get_review_requests(request),
            tokens=(
                {project_id: body.token.get_secret_value()}
                if body.token is not None
                else get_review_request_tokens(request)
            ),
            actor=identity.user_id if identity is not None else "anonymous",
            idempotency_key=body.idempotency_key,
        )
    except SyncRefused as e:
        raise http_error(409, "SYNC_REFUSED", str(e)) from e
    except (SourceUnavailable, ReviewRequestFailed) as e:
        raise http_error(502, "SYNC_FAILED", str(e)) from e
    return SourceSyncResponse(document=document, replayed=replayed)


@router.get("/{project_id}/syncs", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def list_syncs(request: Request, project_id: str) -> list[SourceSyncResponse]:
    """A Project's syncs, oldest first: the drift findings since each baseline (FR-09)."""
    syncs = await get_project_registry(request).source_syncs(project_id)
    return [SourceSyncResponse(document=d) for d in syncs]


@router.get("/{project_id}/history", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def get_project_history(request: Request, project_id: str) -> ProjectHistoryResponse:
    """A Project's history (SIP-0112 E.4.5): every change its record took, oldest first, with
    who made it and under which key. A Project that doesn't exist is a 404."""
    registry = get_project_registry(request)
    project = await registry.get_project(project_id)
    events = await registry.project_history(project_id)
    return ProjectHistoryResponse(
        project_id=project_id,
        record_version=project.record_version,
        events=[
            ProjectEventResponse(
                operation=e.operation,
                record_version=e.record_version,
                actor=e.actor,
                recorded_at=e.recorded_at,
                idempotency_key=e.idempotency_key,
                detail=dict(e.detail),
            )
            for e in events
        ],
    )


@router.get("/{project_id}", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def get_project(request: Request, project_id: str) -> ProjectResponse:

    registry = get_project_registry(request)
    project = await registry.get_project(project_id)
    return project_to_response(project)


@router.get("/{project_id}/source-file", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def get_source_file(request: Request, project_id: str, path: str) -> SourceFileResponse:
    """A file of a registered product, at the Project's integrated commit, with that commit
    (#2855). It is what a Campaign drafted from the product's goals reads, so the draft can state
    the commit it read and refuse when it can't read one. Read-only, from the managed clone; a
    sample application has no repository, and a Project not yet synced has no commit."""
    project = await get_project_registry(request).get_project(project_id)
    if project.source is None:
        raise http_error(404, "SOURCE_FILE_NOT_FOUND", f"{project_id} has no source repository")
    commit = project.integrated_upstream_commit
    if commit is None:
        raise http_error(
            409, "SOURCE_NOT_INTEGRATED", f"{project_id} has no integrated commit: sync it first"
        )
    try:
        content = await get_source_repository(request).file_at(project_id, commit, path)
    except SourceUnavailable as e:
        if e.reason == "path_refused":
            raise http_error(422, "VALIDATION_ERROR", str(e), {"field": "path"}) from e
        if e.reason in ("read", "not_a_commit"):
            raise http_error(
                404, "SOURCE_FILE_NOT_FOUND", f"{path} is not in {project_id} at {commit[:12]}"
            ) from e
        raise http_error(502, "SOURCE_UNAVAILABLE", f"{e.reason}: {e}") from e
    try:
        text = content.decode()
    except UnicodeDecodeError as e:
        raise http_error(422, "VALIDATION_ERROR", f"{path} is not text", {"field": "path"}) from e
    return SourceFileResponse(project_id=project_id, path=path, commit=commit, content=text)


@router.get(
    "/{project_id}/prd-content",
    response_class=PlainTextResponse,
    dependencies=[Depends(require_scopes(Scope.CYCLES_READ))],
)
async def get_project_prd_content(request: Request, project_id: str) -> PlainTextResponse:
    """Read PRD file content for a project (SIP-0074 §3.5).

    Best-effort: returns 404 if prd_path is not configured or the file is not
    readable (e.g. containerized deployment where the PRD lives on the host).
    """

    registry = get_project_registry(request)
    project = await registry.get_project(project_id)

    if not project.prd_path:
        raise http_error(404, "PRD_NOT_FOUND", "No PRD file configured for this project")

    prd_path = Path(project.prd_path)
    if not prd_path.is_file():
        raise http_error(404, "PRD_NOT_FOUND", f"PRD file not found: {project.prd_path}")

    try:
        content = prd_path.read_text()
    except OSError as exc:
        raise http_error(
            404, "PRD_NOT_FOUND", f"PRD file not readable: {project.prd_path}"
        ) from exc

    return PlainTextResponse(content)
