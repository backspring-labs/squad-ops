"""
SquadOps Runtime API - Task and cycle management.

SIP-0048: Runtime API for task management, execution cycles, and memory operations.
Part of SIP-0.8.8 migration from _v0_legacy/infra/runtime-api/main.py

Usage:
    uvicorn --factory squadops.api.runtime.main:build_app --host 0.0.0.0 --port 8001

Composition root (#286, docs/architecture/composition-roots.md §6.5): ``create_app(config)``
is pure composition and reads nothing from the environment; ``build_app()`` is the process
entry that loads configuration and calls it. A bare ``import squadops.api.runtime.main``
performs no configuration load, no secret resolution and no construction.
"""

import asyncio
import functools
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from adapters.persistence.pool import create_pool
from squadops import __version__ as SQUADOPS_VERSION
from squadops._version import resolve_git_sha
from squadops.api.campaign_launch import (
    LAUNCHER_ACTOR,
    CampaignLaunchService,
    reconciled_at_pin,
)
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.errors import RefusedResponse
from squadops.api.middleware.auth import AuthMiddleware, RequestIDMiddleware
from squadops.api.middleware.timing import SlowRequestMiddleware
from squadops.api.routes.agent_status import HEARTBEAT_PATH
from squadops.api.routes.agent_status import router as agent_status_router
from squadops.api.routes.assignments import router as assignments_router
from squadops.api.routes.auth import router as auth_router
from squadops.api.routes.box import router as box_router
from squadops.api.routes.campaigns import campaign_logs_router, campaigns_router
from squadops.api.routes.chat import agents_router as chat_agents_router
from squadops.api.routes.chat import chat_router
from squadops.api.routes.cycles import (
    artifacts_router,
    cycle_prompts_router,
    cycle_request_profiles_router,
    cycle_tasks_router,
    cycles_router,
    goal_sets_router,
    models_router,
    plays_router,
    profiles_router,
    projects_router,
    runs_router,
)
from squadops.api.routes.cycles.cycles import CreationPorts
from squadops.api.routes.deploy_records import router as deploy_records_router
from squadops.api.routes.memory import (
    memory_records_router,
    memory_replays_router,
    memory_router,
    memory_snapshots_router,
)
from squadops.api.routes.outcomes import router as outcomes_router
from squadops.api.routes.platform_health import router as platform_health_router
from squadops.api.routes.remote_operations import router as remote_operations_router
from squadops.api.routes.scenario_play_evaluations import (
    router as scenario_play_evaluations_router,
)
from squadops.api.routes.scenario_play_sets import router as scenario_play_sets_router
from squadops.api.routes.scenarios import evaluations_router as scenario_evaluations_router
from squadops.api.routes.scenarios import router as scenarios_router
from squadops.api.routes.worker_readings import router as worker_readings_router
from squadops.api.routes.workers import router as workers_router
from squadops.api.runtime.loop_watchdog import LoopWatchdog
from squadops.api.runtime.startup_reaps import (
    detect_stranded_cycles,
    reap_stranded_activities,
    reap_stranded_leases,
    reap_stranded_modes,
)
from squadops.bootstrap.secrets import secret_provider_for
from squadops.campaigns.box import LaunchVerdict
from squadops.campaigns.box_reading import BoxReader
from squadops.campaigns.branch_rebase import BranchRebase, ProductRunnerFrozen
from squadops.campaigns.campaign_branch import CampaignBranch
from squadops.campaigns.close_contribution import CampaignContribution
from squadops.campaigns.engine_keeper import EngineKeeper
from squadops.campaigns.models import Campaign
from squadops.campaigns.progress import CampaignProgress
from squadops.campaigns.projection import ProjectingCampaignRegistry
from squadops.capabilities.skillsets import packaged_skillsets
from squadops.config import config_fingerprint, load_config, redact_config
from squadops.config.schema import AppConfig
from squadops.cycles.cycle_assessment import AssessorIdentity
from squadops.execution.cycle_evidence import assess_cycle
from squadops.execution.replay_runner import ReplayRunner, interrupt_replays_left_running
from squadops.execution.reply_router import ReplyRouter
from squadops.execution.task_dispatcher import TaskDispatcher
from squadops.memory.reconcile import reconcile_recent
from squadops.outcomes.campaign_package import campaign_interventions, campaign_outcomes
from squadops.outcomes.proposal_reader import StoredProposalEvidence
from squadops.ports.cycles.cycle_registry import CycleRegistryPort
from squadops.projects.cutover import (
    CutoverProblem,
    RegistryCutoverRefused,
    problems_after_seeding,
    problems_on_the_config_provider,
    unknown_project_ids,
)
from squadops.projects.registration import LocatorPolicy
from squadops.remote_execution.registry import WorkerRegistry
from squadops.scenarios.campaign_cycles import CampaignCycleEvaluator
from squadops.scenarios.declared_routes import DeclaredStartRoutes
from squadops.scenarios.held_out_evaluations import HeldOutEvaluations
from squadops.telemetry.engine_info import EngineInfo

from .deps import PORT_SLOTS
from .logging_setup import configure_logging, quiet_routine_successes

# #427: configure application logging before any module-level log fires. uvicorn
# configures only its own loggers and leaves the root logger untouched, so without
# this the executor's in-process logs (including a run's terminal exception) never
# reach stdout and every failure is a black box. Installed at import so it survives
# uvicorn's startup dictConfig (see logging_setup for the why).
configure_logging()

#: The container's health check probes it every 30 s (the image's HEALTHCHECK).
HEALTH_PATH = "/health"
#: #2425: requests whose success is recorded elsewhere, so their 2xx access line has no reader:
#: each heartbeat sets the agent's ``last_heartbeat``, which the health checker reads, and Docker
#: keeps its health-check history. Named from the routes' own declarations.
ROUTINE_ACCESS = frozenset({("POST", HEARTBEAT_PATH), ("GET", HEALTH_PATH)})
quiet_routine_successes(ROUTINE_ACCESS)

logger = logging.getLogger(__name__)


def _extract_origin(uri: str) -> str:
    """Extract scheme://host:port from a URI (no path)."""
    parsed = urlparse(uri)
    origin = f"{parsed.scheme}://{parsed.hostname}"
    if parsed.port:
        origin += f":{parsed.port}"
    return origin


def _add_middleware(app: FastAPI, auth_config) -> None:
    """SIP-0062 Phase 3a. Middleware is added in reverse order because Starlette processes
    them LIFO: CORS must be outermost (added LAST) so it adds headers to ALL responses,
    including 401s from AuthMiddleware. Order: Auth → RequestID → CORS (outermost)."""
    cors_origins: set[str] = set()
    if auth_config.console:
        cors_origins.add(_extract_origin(auth_config.console.redirect_uri))
        if auth_config.console.post_logout_redirect_uri:
            cors_origins.add(_extract_origin(auth_config.console.post_logout_redirect_uri))
    # Inner middleware first (Auth checks tokens)
    if auth_config.enabled:
        app.add_middleware(
            AuthMiddleware,
            auth_port=None,  # Port set at startup via deps; middleware uses deps.get_auth_port()
            provider=auth_config.provider,
            expose_docs=auth_config.expose_docs,
        )
    app.add_middleware(RequestIDMiddleware)
    # #3218: outside auth, so a slow token check counts in the request's time.
    app.add_middleware(SlowRequestMiddleware)
    # CORS outermost (added last) — ensures CORS headers on 401/403 responses too
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )


def _include_routers(app: FastAPI) -> None:
    app.include_router(auth_router)  # SIP-0062 Phase 3a
    # SIP-0064: cycle execution routes
    app.include_router(projects_router)
    app.include_router(goal_sets_router)  # SIP-0115 §8.1 (#2884): a Project's goal set
    app.include_router(cycles_router)
    app.include_router(runs_router)
    app.include_router(cycle_tasks_router)  # #3536: what a cycle ran, and is running
    app.include_router(cycle_prompts_router)  # #3536: what its writing tasks were shown
    app.include_router(plays_router)  # #3536: a cycle's plays, for a reader
    app.include_router(campaigns_router)  # SIP-0109 §13
    app.include_router(campaign_logs_router)  # §24fi (#3536): the containers' logs, for a reviewer
    app.include_router(profiles_router)
    app.include_router(artifacts_router)
    app.include_router(cycle_request_profiles_router)  # SIP-0074
    app.include_router(models_router)  # SIP-0074
    app.include_router(assignments_router)  # SIP-0089 §2.7 (/api/v1)
    app.include_router(platform_health_router)  # replaces the legacy health-check service
    app.include_router(agent_status_router)  # #326: agent status writes, authed /api/v1 lane
    app.include_router(chat_router)  # SIP-0085
    app.include_router(chat_agents_router)
    app.include_router(memory_router)  # SIP-0110 §0.6 (slice 3d): lessons, approvals, revocations
    app.include_router(memory_records_router)  # SIP-0110 Appendix A (#2177): the typed records
    app.include_router(memory_snapshots_router)  # Appendix A §3.7 (#2179): re-binding a unit
    app.include_router(memory_replays_router)  # SIP-0110 §5aw (#3205): a lesson's replay check
    app.include_router(outcomes_router)  # SIP-0113 §4.3 (#2417): the intervention ledger
    app.include_router(scenarios_router)  # SIP-0113 §4.1 (#2413): held-out scenario suites
    app.include_router(scenario_play_sets_router)  # SIP-0113 §10ai (#3535): held-out play sets
    app.include_router(scenario_play_evaluations_router)  # §10ak: and the plays of one
    # SIP-0113 §10p ruling 8 (#2564): a page scenario's evidence, the owner's alone
    app.include_router(scenario_evaluations_router)
    app.include_router(workers_router)  # SIP-0117 R3.3: a remote-execution worker's calls
    app.include_router(worker_readings_router)  # #3047: the registry, as an operator reads it
    app.include_router(remote_operations_router)  # SIP-0117 R5.6: a requester's calls
    app.include_router(box_router)  # SIP-0109 §24dw, §24fu: the operator's lease, a deploy's hold
    app.include_router(deploy_records_router)  # SIP-0119 §3.6 (#3532): a deploy's verification


#: Connection and process objects live on ``app.state`` (FastAPI's per-app holder), so an
#: app's connections have the app's lifecycle and nothing else's (§6.5). Declared here so
#: every reader sees the full inventory; ``_startup`` fills them.
_STATE_SLOTS = (
    "pool",  # asyncpg pool (memory endpoints; the one factory, #577)
    "workflow_tracker",  # closed on shutdown
    "reply_router",  # SIP-0094 per-agent reply queues; stopped on shutdown (D13)
    "log_forwarder",  # SIP-0087; closed on shutdown
    "redis_client",  # platform health routes
    "health_checker",
    "reconciliation_task",
    "duty_scheduler",  # SIP-0089 §2.4, opt-in; stopped on shutdown
    "runtime_coordinator",  # SIP-0089 §3.5 (#233) single-writer (D16), shared by executor + scheduler
    "campaign_launch_task",  # SIP-0109 §12b: the startup drain of pending launch intents
    "campaign_sweep_task",  # SIP-0109 §9.2 (§24ae): the ruling-bound sweep; cancelled on shutdown
    "memory_store",  # SIP-0110 (D13): Cross-Cycle Memory's store, beside the cycle registry
    "memory_records",  # SIP-0110 Appendix A (#2177): notes, preferences and instructions
    "reference_resolvers",  # SIP-0110 Appendix A §3.7 (#2179 T16): @current, bound at admission
    "memory_reconcile_task",  # SIP-0110 §0.3: the observation passes; cancelled on shutdown
    "engine_info",  # #3356: the gauge that names the deploy's engine, recipe and streams
    "engine_info_task",  # and the loop that keeps it true; cancelled on shutdown
    "replay_runner",  # SIP-0110 §5av (#3205): replays an API client asked for; stopped on shutdown
    "held_out_evaluations",  # SIP-0113 §10ak (#3535): reviewers' plays; stopped on shutdown
)


def create_app(config: AppConfig) -> FastAPI:
    """Pure composition: the app, its handlers, middleware, routers and lifecycle hooks, from a
    config VALUE. Reads nothing from the environment (#286, §6.5).

    The ports the routes read are app-owned too (#1448): ``_startup`` assigns them to this app's
    ``state`` slots, and ``deps.py``'s getters read them from the request's app, so two apps in
    one process each resolve their own.
    """
    app = FastAPI(
        title="SquadOps Runtime API",
        version=SQUADOPS_VERSION,
        description="SIP-0048: Runtime API for task management and execution cycles",
        # The lifespan context is the one lifecycle seam present on every FastAPI/Starlette
        # this repository pins. The event-handler registration method is not: the lock's
        # starlette 1.6.0 lacks it while the dev venv's 0.52.1 has it — the x86_64-CI vs
        # aarch64-dev drift #637 exists to catch, met live on this PR's first CI run.
        lifespan=_lifespan,
        # #3703: a request its route can't read. Undeclared, FastAPI describes its own list there.
        responses={422: {"model": RefusedResponse, "description": "The request can't be read"}},
    )
    # #576: domain errors become the standard envelope in one place — see api/error_handlers.py.
    register_domain_error_handlers(app)
    _add_middleware(app, config.auth)
    _include_routers(app)
    app.state.config = config
    # #1448: the ports the routes read live here too, beside the connections — never in a
    # process-wide registry — so two apps in one process each resolve their own.
    for slot in (*_STATE_SLOTS, *PORT_SLOTS):
        setattr(app.state, slot, None)
    app.add_api_route(HEALTH_PATH, health_check, methods=["GET"])
    return app


def build_app() -> FastAPI:
    """The process entry point: load configuration, then compose. The ONLY place the strict
    flag is read from the environment."""
    strict_mode = os.getenv("SQUADOPS_STRICT_CONFIG", "false").lower() == "true"
    config = load_config(strict=strict_mode, secret_provider_factory=secret_provider_for)
    # Log configuration at startup (SIP-051 requirement)
    fingerprint = config_fingerprint(redact_config(config.model_dump()))
    logger.info(f"Configuration fingerprint: {fingerprint} (strict={strict_mode})")
    return create_app(config)


async def _init_auth_subsystem(state, config) -> None:
    """Initialize auth, audit, and service token adapters (SIP-0062)."""
    try:
        auth_config = config.auth
        if auth_config.enabled and auth_config.provider != "disabled":
            from adapters.auth.factory import create_auth_provider, create_authorization_provider

            auth_port = create_auth_provider(
                auth_config.provider,
                issuer_url=auth_config.oidc.issuer_url,
                audience=auth_config.oidc.audience,
                jwks_url=auth_config.oidc.jwks_url,
                roles_claim_path=auth_config.oidc.roles_claim_path,
                jwks_cache_ttl_seconds=auth_config.oidc.jwks_cache_ttl_seconds,
                jwks_forced_refresh_min_interval_seconds=auth_config.oidc.jwks_forced_refresh_min_interval_seconds,
                clock_skew_seconds=auth_config.oidc.clock_skew_seconds,
                issuer_public_url=auth_config.oidc.issuer_public_url,
            )
            authz_port = create_authorization_provider(
                auth_config.provider,
                roles_mode=auth_config.roles_mode,
                roles_client_id=auth_config.roles_client_id,
            )
            state.auth_port, state.authz_port = auth_port, authz_port
            logger.info("Auth adapters initialized (provider=%s)", auth_config.provider)
        elif auth_config.enabled and auth_config.provider == "disabled":
            logger.info("Auth enabled but provider=disabled — protected endpoints return 503")
        else:
            logger.info("Auth disabled — no middleware attached")
    except Exception as e:
        logger.error(f"Failed to initialize auth adapters during startup: {e}")

    try:
        from adapters.audit.factory import create_audit_provider

        audit = create_audit_provider("logging")
        state.audit_port = audit
        logger.info("Audit adapter initialized")
    except Exception as e:
        logger.error(f"Failed to initialize audit adapter during startup: {e}")

    try:
        auth_config = config.auth
        if auth_config.service_clients and auth_config.oidc:
            from adapters.auth.factory import create_service_token_client

            for svc_name, svc_config in auth_config.service_clients.items():
                create_service_token_client(
                    svc_name,
                    svc_config,
                    auth_config.oidc,
                    secret_manager=None,
                )
                logger.info("Service token client initialized: %s", svc_name)
    except Exception as e:
        logger.error(f"Failed to initialize service token clients: {e}")


def _bind_cancellation_ports(
    state: Any,
    focus_lease: Any,
    activity: Any,
    *,
    queue: Any,
) -> None:
    """Bind the runtime ports a cancel has to tear down (#373/#529/#561), onto the app.

    Cancellation never reaches the executor's finalize path, so the leases and activities the
    cancelled run holds are cleared by the route; the coordinator it uses is the app's single
    instance (D16), already on ``state``. ``queue`` carries the notice to the agents holding the
    run's tasks (#1648). It is required, keyword-only, because a composition root that forgets it
    leaves every dispatched task running — the guarantee the retired ``set_cancellation_ports``
    gave, kept (#1448).
    """
    state.focus_lease_port = focus_lease
    state.activity_port = activity
    state.cancel_queue_port = queue


async def _init_migrations(config, pool) -> None:
    """Apply database migrations (idempotent)."""
    try:
        from pathlib import Path

        # deferred (optional): loads asyncpg, which the base install lacks
        from squadops.api.runtime.migrations import apply_migrations

        migrations_dir = Path(config.database().migrations_dir)
        applied = await apply_migrations(pool, migrations_dir)
        if applied:
            logger.info("Applied %d migration(s) from %s", applied, migrations_dir)
    except Exception as e:
        logger.error("Failed to apply migrations during startup: %s", e)


async def _init_log_forwarding(state, config) -> None:
    """Install the log forwarder via factory (SIP-0087).

    Always-inject pattern — a NoOp adapter is returned when no backend is
    configured, so the rest of the runtime never branches on enablement.
    """
    from adapters.observability.log_forwarder import create_log_forwarder

    state.log_forwarder = await create_log_forwarder(config.prefect)


async def _cut_over_project_registry(provider: str, registry, pool) -> None:
    """SIP-0112 FR-03 (#2408): the registry cutover, read at every start. Raises, and the
    runtime API does not serve, when a Project would be missing, shadowed or hidden.

    - ``postgres`` or ``postgres_read_only``: seed each config/projects.yaml entry not seeded
      before, then refuse unless every one is in the registry as seeded. The seed is the
      cutover's own bookkeeping, so the write gate (R3) closes registration, not it. Squad profiles' seed logs a failure and carries on;
      this one can't, since an existing project would read as 404 (IR-1).
    - ``config``: refuse when the writable registry holds a registered Project, which this
      provider cannot read (R3: a rollback never makes a Project disappear).
    """
    from adapters.cycles.config_project_registry import ConfigProjectRegistry
    from adapters.cycles.postgres_project_registry import writable_registry_provenances

    if provider == "config":
        records = await writable_registry_provenances(pool) if pool is not None else None
        problems = problems_on_the_config_provider(records or {})
        if problems:
            raise RegistryCutoverRefused(problems)
        return

    records = await writable_registry_provenances(pool)
    if records is None:
        raise RegistryCutoverRefused(
            [CutoverProblem("*", "project_records is missing: migration 1800 has not applied")]
        )
    config_projects = await ConfigProjectRegistry().list_projects()
    seeded = await registry.seed_from_config(config_projects, source="config/projects.yaml")
    if seeded:
        logger.info("Seeded %d project(s) from config/projects.yaml: %s", len(seeded), seeded)
    records = await registry.provenances()
    problems = problems_after_seeding([p.project_id for p in config_projects], records)
    if problems:
        raise RegistryCutoverRefused(problems)
    unknown = unknown_project_ids(await registry.referenced_project_ids(), records)
    if unknown:
        logger.warning(
            "Cycles or campaigns name %d project(s) the registry does not hold, kept as they "
            "are (FR-03): %s",
            len(unknown),
            unknown,
        )


def _branch_rebase(state, *, campaigns, projects, vault, creation) -> BranchRebase:
    """SIP-0109 §24bv point 4: before each launch, a repository-backed campaign's branch is
    rebased onto the commit its Project reconciled, when upstream moved, and its head
    re-verified: by the product's checks, and (§24cd point 5) by every frozen criterion's bundle
    on the product's runner in the sandbox (#2774's ``frozen_on_runner``, §24cl item 10), which
    fails closed (§24cm)."""
    return BranchRebase(
        campaigns=campaigns,
        projects=projects,
        repository=state.source_repository,
        sandbox=state.sandbox_client,
        vault=vault,
        branch=CampaignBranch(projects=projects, repository=state.source_repository),
        reconciled=functools.partial(reconciled_at_pin, creation),
        propose=state.campaign_progress.proposal_after_rebase,
        actor=LAUNCHER_ACTOR,
        frozen_on_runner=ProductRunnerFrozen(
            sandbox=state.sandbox_client, projects=projects, vault=vault
        ),
    )


def _runtime_remote_execution(config, registry: WorkerRegistry):
    """SIP-0117 (#3053, #3044): how the runtime itself reaches a worker: straight into the
    registry the worker routes serve, never back through its own API. ``none`` binds nothing,
    as it does for an agent, and each reading is not executed."""
    from datetime import timedelta

    from adapters.remote_execution.factory import create_runtime_remote_execution

    return create_runtime_remote_execution(
        config.provider,
        registry=registry,
        origin={"requester": "runtime-api"},
        wait=timedelta(seconds=config.wait_seconds),
        max_attempts=config.max_attempts,
    )


def _worker_registry(provider: str, pool) -> WorkerRegistry:
    """SIP-0117 R5.4: the worker registry, beside the cycles whose operations it queues and on
    their selector. In Postgres its leases outlive this process."""
    from adapters.remote_execution.factory import create_worker_registry_store

    return WorkerRegistry(
        create_worker_registry_store(provider, **({"pool": pool} if provider == "postgres" else {}))
    )


def _create_cycle_registries(config, pool) -> tuple[CycleRegistryPort, CycleRegistryPort]:
    """The cycle registry that the requests read, and the executor's, over the same rows.

    #1976: a transient database failure is retried inside the registry, never by its callers.
    #3795: a request is refused after the quick tries. Nobody waits on what the executor reads for a
    run in progress or a cycle at its gate, so its own waits until Postgres answers again."""
    from adapters.cycles.factory import create_cycle_registry

    provider = config.cycles.registry_provider
    policy = {"pool": pool, "retry": config.database().retry} if provider == "postgres" else {}
    registry = create_cycle_registry(provider, **policy)
    return registry, create_cycle_registry(provider, **policy, waits=True) if policy else registry


async def _init_cycle_subsystem(state, config, pool) -> None:
    """Initialize SIP-0064 cycle ports + SIP-0066 orchestrator.

    Raises on any failure, and ``_startup`` does not catch it — so a runtime-api that
    cannot bind its cycle ports never becomes healthy.

    This block caught ``Exception`` and logged until 2026-09-11, when a module-scope
    import of the A2A SDK — which only the agent lock ships — made
    ``adapters.comms.factory`` unimportable here. The ModuleNotFoundError became one
    ERROR line, the container passed its health check, every other route answered, and
    ``POST /api/v1/cycles`` returned 500 ``ProjectRegistryPort not configured`` for as
    long as anyone cared to try. Deploy B's first shakeout pair died on its first call.

    The catch guarded nothing that needed guarding. Every optional dependency in here
    already degrades on its own: ``create_workflow_tracker`` falls back to NoOp, each of
    the four startup sweeps owns an ``except`` (``startup_reaps``), and neither the
    queue adapter nor the registries connect at construction. What is left is wiring —
    and a runtime-api whose whole reason to exist is cycles has no useful degraded mode
    where it cannot create one. Failing loudly is the honest state; answering health
    checks while dead is the looks-enforced-but-isn't shape this repo keeps paying for.
    """
    from adapters.cycles.factory import (
        create_artifact_vault,
        create_campaign_logs,
        create_campaign_registry,
        create_deploy_registry,
        create_flow_executor,
        create_goal_set_registry,
        create_project_registry,
        create_squad_profile_port,
    )
    from adapters.cycles.workflow_tracker_factory import create_workflow_tracker

    project_provider = config.cycles.project_registry_provider
    project_registry = create_project_registry(
        project_provider, **({"pool": pool} if project_provider != "config" else {})
    )
    await _cut_over_project_registry(project_provider, project_registry, pool)
    # SIP-0115 §4 (#2884): the goal sets, beside the Project records their rows reference.
    state.goal_set_registry = create_goal_set_registry(project_provider, pool=pool)
    state.project_locator_policy = LocatorPolicy.of(
        config.projects.locator_allowed_hosts, config.projects.locator_local_roots
    )
    from adapters.tools.factory import create_source_repository

    state.source_repository = create_source_repository(
        cache_root=config.projects.clone_cache_root,
        policy=state.project_locator_policy,
        timeout_seconds=config.projects.git_timeout_seconds,
        committer_name=config.projects.committer_name,
        committer_email=config.projects.committer_email,
    )
    # SIP-0112 contract 6 (#2179 T16): the repository family's resolver, which binds a
    # ``repo:file:<path>@current`` reference at the commit its unit's source context pins.
    from adapters.tools.factory import create_repository_reference_resolver

    resolver = create_repository_reference_resolver(state.source_repository, project_registry)
    state.reference_resolvers.register(resolver)
    # E.4.3: a review_request contribution's forge, and each Project's token for it.
    from adapters.tools.factory import create_review_requests

    state.review_requests = create_review_requests()
    state.review_request_tokens = dict(config.projects.review_request_tokens)
    cycle_registry, executor_registry = _create_cycle_registries(config, pool)
    # #1720: the deploy records live beside the cycles, chosen by the same selector.
    deploy_registry = create_deploy_registry(
        config.cycles.registry_provider,
        **({"pool": pool} if config.cycles.registry_provider == "postgres" else {}),
    )
    # SIP-0109 §16: the campaigns live beside the cycles they launch, chosen by the same selector.
    campaign_registry = create_campaign_registry(
        config.cycles.registry_provider,
        **({"pool": pool} if config.cycles.registry_provider == "postgres" else {}),
    )
    # SIP-0113 §4.3 (#2417): the intervention ledger, beside the campaigns it classifies.
    from adapters.outcomes.factory import create_intervention_ledger

    intervention_ledger = create_intervention_ledger(
        config.cycles.registry_provider,
        **({"pool": pool} if config.cycles.registry_provider == "postgres" else {}),
    )
    # #2451 (the owner's ruling of 2026-10-18): the one binding to the sandbox service, for every
    # caller here. Refused at startup without its selector. #3803: the executor's client waits while
    # the service is away, and the requests' refuses at once.
    from adapters.sandbox.factory import create_sandbox_client, create_scenario_runner

    sandbox_client = create_sandbox_client(config.sandbox_client)
    executor_sandbox = create_sandbox_client(config.sandbox_client, waits=True)
    # SIP-0113 §4.1 (#2414): the runner over the same binding, for each campaign cycle's end.
    scenario_runner = create_scenario_runner(config.sandbox_client)
    # SIP-0113 §4.1 (#2413): the held-out scenario store, beside the campaigns that pin its suites.
    from adapters.scenarios.factory import create_scenario_store

    scenario_store = create_scenario_store(
        config.cycles.registry_provider,
        **({"pool": pool} if config.cycles.registry_provider == "postgres" else {}),
    )
    worker_registry = _worker_registry(config.cycles.registry_provider, pool)
    # SIP-0117 (#3053, #3044): the runtime's own way to a worker, on that registry. One port,
    # held by the executor that plays through it and by creation's tool check that reads whether
    # it is bound (#3159).
    remote_execution = _runtime_remote_execution(config.remote_execution, worker_registry)
    squad_profile_provider = config.cycles.squad_profile_provider
    if squad_profile_provider == "postgres":
        squad_profile = create_squad_profile_port("postgres", pool=pool)
        try:
            from adapters.cycles.config_squad_profile import ConfigSquadProfile

            yaml_source = ConfigSquadProfile()
            yaml_profiles = await yaml_source.list_profiles()
            yaml_active_id = yaml_source._active_profile_id
            seeding = await squad_profile.seed_profiles(yaml_profiles, yaml_active_id)
            if seeding.seeded or seeding.applied:
                logger.info(
                    "Squad profiles from the config file: seeded %s; change applied to %s",
                    list(seeding.seeded),
                    list(seeding.applied),
                )
            for profile_id, differences in seeding.left.items():
                # #3504: edited in the registry, so the file's change waits for a person
                # (`squadops squad-profiles update`). The loaded check names it too.
                logger.warning(
                    "Squad profile %s differs from the config file and was left as registered "
                    "(%s): it was edited in the registry, or seeded before the file's agents "
                    "were recorded",
                    profile_id,
                    ", ".join(differences),
                )
        except Exception as seed_err:
            logger.warning("YAML seed failed (non-fatal): %s", seed_err)
    else:
        squad_profile = create_squad_profile_port("config")
    artifact_vault = create_artifact_vault("filesystem")

    from adapters.comms.factory import create_queue_adapter
    from adapters.telemetry.factory import (
        create_llm_observability_provider,
        create_metrics_provider,
    )

    queue_adapter = create_queue_adapter(config.comms)  # #301 (§6.2)
    # LangFuse is the only provider and no config field selects it: named here (#1449).
    llm_obs = create_llm_observability_provider(
        "langfuse",
        config=config.langfuse,
        prompt_asset_provider=config.prompts.asset_source_provider,
    )

    # SIP-0094: per-agent reply-queue router. Holds one long-lived
    # subscription per agent (opened lazily on first dispatch) and resolves
    # task futures. Stopped during shutdown (D13).

    state.reply_router = ReplyRouter(queue_adapter)

    state.workflow_tracker = create_workflow_tracker(config.prefect)
    # #77: expose the tracker to the cancel routes so cancelling a cycle/run
    # propagates to Prefect (stops the orphaned flow run).

    from adapters.events.factory import create_cycle_event_bus

    # Bridges are subscribed inside the factory so the composition root
    # never names ``LLMObservabilityBridge`` / ``WorkflowTrackerBridge``
    # directly — only the ports cross this boundary.
    # #2204: the runtime's own metrics, through the selected telemetry backend. The bus's
    # metrics bridge turns run, campaign, task and correction moments into counters and
    # event-time markers, and the start below marks every deploy, since a deploy restarts the
    # runtime. Grafana's activity row and markers read them.
    metrics = create_metrics_provider(
        config.telemetry.backend, otlp_endpoint=config.telemetry.otlp_endpoint
    )
    metrics.gauge("runtime_started_timestamp_seconds", time.time())
    state.engine_info = EngineInfo(metrics)
    event_bus = create_cycle_event_bus(
        "in_process",
        source_service="runtime-api",
        source_version=SQUADOPS_VERSION,
        llm_observability=llm_obs,
        workflow_tracker=state.workflow_tracker,
        metrics=metrics,
    )
    state.cycle_event_bus = event_bus

    # SIP-0089 §2.5: wire the reserve-buffer guard live when a Postgres pool
    # is available (the agent_assignments table lives there, migration 1110).
    # Without a pool the guard stays unwired and recruitment is never gated.
    assignment_port = None
    activity_port = None
    focus_lease_port = None
    state_port = None
    if pool is not None:
        from adapters.persistence.runtime.activity_postgres import PostgresRuntimeActivity
        from adapters.persistence.runtime.assignments_postgres import PostgresAssignment
        from adapters.persistence.runtime.focus_lease_postgres import PostgresFocusLease
        from adapters.persistence.runtime.state_postgres import PostgresRuntimeState

        assignment_port = PostgresAssignment(pool)
        # SIP-0089 §2.7: same adapter backs the assignment REST surface.
        state.assignment_port = assignment_port
        # SIP-0089 §4.4: executor-side task-activity instrumentation. The
        # runtime-api process owns the asyncpg pool, so RuntimeActivity is
        # written here (not in agents) as each task is dispatched/replied.
        activity_port = PostgresRuntimeActivity(pool)
        # #373/#529: the lease port for the stranded-lease sweeps. Stateless
        # over the pool, so this instance is interchangeable with the one
        # `create_runtime_coordinator` builds (same precedent as the
        # assignment/activity adapters, which are also built twice).
        focus_lease_port = PostgresFocusLease(pool)
        # #710: the mode half of the same residue. Stateless over the pool,
        # same as the adapters above.
        state_port = PostgresRuntimeState(pool)

    # SIP-0089 §3.5 (#233): the single-writer coordinator (D16), built once
    # here and reused by the duty scheduler (see _init_duty_scheduler) so the
    # executor's recruitment and the scheduler drive the same mode-writer.
    # None when pool-less → recruitment falls back to the §2.5 guard only.
    # deferred (optional): loads asyncpg, which the base install lacks
    from squadops.api.runtime.scheduler_bootstrap import create_runtime_coordinator

    state.runtime_coordinator = create_runtime_coordinator(pool)

    # #373/#529/#561: share the runtime ports with the cancel routes, which
    # bypass the executor's finalize path and so have to release the leases
    # and end the activities the cancelled run leaves behind.

    _bind_cancellation_ports(state, focus_lease_port, activity_port, queue=queue_adapter)

    # Startup hygiene: clear runtime state a dead process left active, before
    # anything recruits against it. Each sweep is best-effort and owns its own
    # wiring gate + terminal predicate (see `startup_reaps`); a held lease
    # (#373) blocks recruitment outright, a live activity row (#672) kills
    # that agent's activity tracking.

    # Lease first: it returns the agents it clears to ambient, so the mode
    # sweep after it sees only the residue with no lease at all (#710).
    await reap_stranded_leases(cycle_registry, state.runtime_coordinator, focus_lease_port)
    await reap_stranded_modes(state.runtime_coordinator, state_port)
    await reap_stranded_activities(cycle_registry, activity_port)
    # Read-only, last: a post-crash boot immediately names every cycle
    # stranded between workloads and its recovery command (#481).
    await detect_stranded_cycles(cycle_registry, project_registry)
    # SIP-0110 §5av: a replay a dead process left running is settled as interrupted, since
    # nothing is running it now. Before the runner below can start another.
    await interrupt_replays_left_running(state.memory_store)

    # SIP-0109 §10: a campaign hears its cycles end, at the completion boundary. The launch it
    # writes is made by the launch service, built below; the drain is read when it is called.
    from functools import partial

    from adapters.memory.recall import create_failure_recall

    # SIP-0109 §13 (step 6): every row a non-route writer commits — the gate's submission, the
    # completion boundary's promotion and decision, the launcher's mark — is projected to the
    # audit and the event bus, as the routes project theirs.
    projected_campaigns = ProjectingCampaignRegistry(
        campaign_registry, audit=getattr(state, "audit_port", None), events=event_bus
    )
    # SIP-0113 §4.1 (#2414): each campaign cycle that reached its build is evaluated against its
    # campaign's pinned suite before it is decided. Reporting-only: nothing below reads the record.
    from datetime import UTC, datetime

    cycle_evaluator = CampaignCycleEvaluator(
        store=scenario_store,
        runner=scenario_runner,
        vault=artifact_vault,
        campaigns=campaign_registry,
        clock=lambda: datetime.now(UTC),
        # #2414: a repository-backed cycle's captured commit and declared start.
        projects=project_registry,
        repository=state.source_repository,
    )
    # SIP-0109 §24dc (#2861): the supervisor's request opens a closed Campaign's contribution,
    # with the supervisor's own token. Nothing the deploy runs calls this (§24ci (b)).
    state.campaign_contribution = CampaignContribution(
        campaigns=projected_campaigns,
        projects=project_registry,
        repository=state.source_repository,
        forge=state.review_requests,
        sandbox=sandbox_client,
    )
    campaign_progress = CampaignProgress(
        campaigns=projected_campaigns,
        cycles=cycle_registry,
        vault=artifact_vault,
        assess=partial(
            assess_cycle,
            cycle_registry,
            artifact_vault,
            assessor=AssessorIdentity(
                framework_version=SQUADOPS_VERSION, git_sha=resolve_git_sha()
            ),
        ),
        launch=lambda: state.campaign_launch.drain(),
        # SIP-0109 §24fv: built below, with the box reader; read when a cycle ends.
        read_engine=lambda campaign, cycle_id: state.engine_keeper.cycle_ended(campaign, cycle_id),
        evaluate_outcome=cycle_evaluator.cycle_ended,
        # SIP-0113 §10l: a repository-backed campaign's baseline reading, its calibration
        # record's commit evaluated when the record is heard, by the same evaluator.
        evaluate_baseline=cycle_evaluator.calibration_recorded,
        # SIP-0113 §4.4 (#2418): the package's outcome section, read from the same store.
        outcome_section=partial(campaign_outcomes, scenario_store),
        # SIP-0113 §4.3, §4.6 (#2418): the ledger's entries, which AOR reads, in the package too.
        intervention_section=partial(campaign_interventions, intervention_ledger),
        # SIP-0109 §24bv point 2: a repository-backed Campaign's branch, in its Project's managed
        # clone. The control log is its authority, and the clone's ref follows (§24cd point 2).
        campaign_branch=CampaignBranch(
            projects=project_registry, repository=state.source_repository
        ),
        # SIP-0115 §5.5a: a goal-set Campaign's ``backlog_done`` and its next item read it.
        goal_sets=state.goal_set_registry,
    )

    async def _agent_report(agent_id: str):
        """What ``agent_id`` last said of its own remote-execution port (#3235). ``None`` when
        it has sent no heartbeat, or this runtime keeps none (it has no pool)."""
        checker = getattr(state, "health_checker", None)
        if checker is None:
            return None
        return await checker.agent_remote_execution(agent_id)

    async def _agent_llm(agent_id: str):
        """What ``agent_id`` last said of its own LLM port (#3261). ``None`` when it has sent
        no heartbeat, or this runtime keeps none (it has no pool)."""
        checker = getattr(state, "health_checker", None)
        if checker is None:
            return None
        return await checker.agent_llm(agent_id)

    flow_executor = create_flow_executor(
        "dispatched",
        cycle_registry=executor_registry,
        artifact_vault=artifact_vault,
        squad_profile=squad_profile,
        project_registry=project_registry,
        queue=queue_adapter,
        task_timeout=config.task_timeout_seconds(),  # #1147: not llm.timeout
        llm_observability=llm_obs,
        workflow_tracker=state.workflow_tracker,
        event_bus=event_bus,
        reply_router=state.reply_router,
        assignment_port=assignment_port,
        activity_port=activity_port,
        coordinator=state.runtime_coordinator,
        focus_lease_port=focus_lease_port,
        campaign_registry=projected_campaigns,
        campaign_progress=campaign_progress,
        # SIP-0109 §9.3 (#1928): a run start waits on the launch's own verdict. The box reader
        # is built below, from the LLM port; read when a run starts, as the drain is above.
        box_verdict=lambda campaign_id: state.box_reader.verdict(campaign_id),
        # #2178: a run held on a campaign cycle's bindings fills them by the launcher's own fill
        # (§5ad) before it composes again. The launch service is built below, as the box reader.
        binding_fill=lambda cycle_id: state.campaign_launch.fill_held(cycle_id),
        # SIP-0110 §0.8: each consuming task's lessons, from its unit's pinned snapshot in the
        # memory store (built before this subsystem, `_startup`).
        failure_recall=create_failure_recall(
            "snapshot",
            store=state.memory_store,
            records=state.memory_records,
            # #2179: each bound reference's content, read at a dispatch by its family's resolver.
            resolvers=state.reference_resolvers,
        ),
        # SIP-0113 §4.5 (§10t): what a campaign's proposal task is shown of its accepted tree, read
        # from the campaign's own evaluations, promotions and approved requests. The executor
        # never imports the store it reads: it asks this port.
        proposal_evidence=StoredProposalEvidence(
            scenarios=scenario_store,
            campaigns=campaign_registry,
            cycles=cycle_registry,
            vault=artifact_vault,
        ),
        # SIP-0112 E.4.3: the managed clones a source-backed run starts from and is captured to,
        # and the sandbox its candidate is verified in.
        source_repository=state.source_repository,
        sandbox=executor_sandbox,
        remote_execution=remote_execution,
        worker_registry=worker_registry,
        # #3235: read when an operation task is dispatched. The health checker that keeps the
        # agents' heartbeats is built after this executor, so it is read at each call.
        agent_report=_agent_report,
        # SIP-0109 §24co: a repository-backed increment's client routes are read on the product
        # started from its declaration, by the same runner the cycle-end hook evaluates with.
        route_renderer=DeclaredStartRoutes(scenario_runner),
        # SIP-0115 §5.2: a goal-set Campaign's proposal is shown its goal set and backlog.
        goal_set_registry=state.goal_set_registry,
    )

    state.project_registry = project_registry
    state.cycle_registry = cycle_registry
    state.deploy_registry = deploy_registry
    state.campaign_registry = campaign_registry
    if config.cycles.campaign_logs_dir is not None:
        state.campaign_logs = create_campaign_logs(config.cycles.campaign_logs_dir)
    state.intervention_ledger = intervention_ledger
    state.sandbox_client = sandbox_client
    state.scenario_store = scenario_store
    state.worker_registry = worker_registry
    state.remote_execution = remote_execution
    # SIP-0116 §8, §17n: each provider's authority over its operations, by provider name, found in
    # its own package (#3042). A worker tool of a provider with none is refused at creation.
    from adapters.remote_execution.factory import create_tool_authorities

    state.tool_authorities = create_tool_authorities()
    state.campaign_progress = campaign_progress
    state.squad_profile = squad_profile
    state.artifact_vault = artifact_vault
    state.flow_executor = flow_executor
    state.replay_runner = _replay_runner(state, config, queue_adapter, cycle_registry)
    state.held_out_evaluations = _held_out_evaluations(state)
    logger.info("SIP-0064 cycle ports + SIP-0066 orchestrator initialized")

    # #1157 (the LLM half of #301): the configured provider through the factory, never
    # a directly constructed adapter. Construction is outside the try on purpose — an
    # unknown provider name is a misconfiguration and must stop startup, while the
    # registration below stays non-fatal.
    from adapters.llm.engine_clients import create_engine_clients
    from adapters.llm.factory import (
        create_llm_provider,
        create_script_positions,
        with_scripted_model,
    )

    # #2495: the deploy serves the model `scripted` beside the engine, as its agents do, so the
    # create-time model check admits a `machinery` squad. #3005: the positions are the agents'
    # store, so every process that could answer a scripted call reads one place.
    llm_adapter = with_scripted_model(
        create_llm_provider(
            provider=config.llm.provider,
            base_url=config.llm.url,
            default_model=config.llm.model or "qwen2.5:7b",
            timeout_seconds=float(config.llm.timeout),
            api_key=config.llm.api_key,
        ),
        create_script_positions(config.comms),
    )
    try:
        state.llm_port = llm_adapter
        logger.info("LLM port registered for model management (provider=%s)", config.llm.provider)
    except Exception as e:
        logger.warning("LLM port not registered (non-fatal): %s", e)

    # SIP-0109 §9.3 (#1802): the box, as every launch path and every lease change reads it.
    # The engine is the configured provider: its resident models are read through its port.

    state.box_reader = BoxReader(
        campaigns=projected_campaigns,
        deploy_registry=deploy_registry,
        engines={config.llm.provider: llm_adapter},
        cycle_registry=cycle_registry,
    )
    # SIP-0109 §24fv (#3541): the engine kept to a Campaign that asked for it.
    state.engine_keeper = EngineKeeper(
        clients=create_engine_clients(
            config.llm.provider,
            base_url=config.llm.url,
            api_key=config.llm.api_key,
            key_file=config.llm.clients_file,
        ),
        supervisor=config.llm.supervisor_client,
        campaigns=projected_campaigns,
        running=state.box_reader.runs_with_their_campaign,
        actor=LAUNCHER_ACTOR,
    )

    # SIP-0109 §12b: a campaign's launches become cycles by the cycle-create path itself.

    creation = CreationPorts(
        project_registry=project_registry,
        squad_profile=squad_profile,
        cycle_registry=cycle_registry,
        deploy_registry=deploy_registry,
        llm=llm_adapter,
        artifact_vault=artifact_vault,
        memory_records=state.memory_records,
        reference_resolvers=state.reference_resolvers,
        memory_store=state.memory_store,
        tool_authorities=state.tool_authorities,
        worker_registry=worker_registry,
        sandbox_client=sandbox_client,
        remote_execution=remote_execution,
        # #3235: a Campaign's launch reads each agent's own report, as the create route does.
        agent_report=_agent_report,
        # #3261: and what each agent reports of its own LLM port.
        agent_llm=_agent_llm,
        source_repository=state.source_repository,
    )
    branch_rebase = _branch_rebase(
        state, campaigns=projected_campaigns, projects=project_registry, vault=artifact_vault,
        creation=creation,
    )  # fmt: skip
    state.campaign_launch = CampaignLaunchService(
        campaigns=projected_campaigns,
        creation=creation,
        flow_executor=flow_executor,
        event_bus=event_bus,
        box_verdict=partial(_launch_gate, state),
        before_launch=branch_rebase.before_launch,
    )


async def _launch_gate(state, campaign: Campaign) -> LaunchVerdict:
    """SIP-0109 §9.3: a campaign's launch asks the box, as every launch does, and then, for one
    that asked for the engine to itself, the engine (§24fv)."""
    verdict = await state.box_reader.verdict(campaign.campaign_id)
    return await state.engine_keeper.ready_for(campaign) if verdict.allowed else verdict


async def _init_monitoring(state, config, pool) -> None:
    """Initialize health checker and chat ports."""
    try:
        import redis.asyncio as aioredis

        from adapters.persistence.runtime import PostgresRuntimeActivity, PostgresRuntimeState

        # deferred (optional): loads asyncpg, which the base install lacks
        from squadops.api.runtime.health_checker import HealthChecker

        redis_url = config.comms.redis.url
        state.redis_client = aioredis.from_url(redis_url)
        state.health_checker = HealthChecker(
            pg_pool=pool,
            redis_client=state.redis_client,
            config=config,
            runtime_state=PostgresRuntimeState(pool),
            # SIP-0089 §4.7: backs GET /health/agents/{id}/activity.
            activity=PostgresRuntimeActivity(pool),
            # #1720: set by _init_cycle_subsystem, which runs first.
            deploy_registry=state.deploy_registry,
        )
        await state.health_checker.init_connections()
        state.reconciliation_task = asyncio.create_task(state.health_checker.reconciliation_loop())
        logger.info("Platform health checker initialized")
    except Exception as e:
        logger.error(f"Failed to initialize health checker: {e}")

    try:
        import yaml

        from adapters.comms.factory import create_a2a_client
        from adapters.persistence.chat_repository import ChatRepository

        chat_repo = ChatRepository(pool=pool)
        a2a_client = create_a2a_client(config.comms)  # #301 (§6.3)

        all_agents: dict = {}
        messaging_agents: dict = {}
        instances_path = config.agent.instances_file
        if instances_path.exists():
            with open(instances_path) as f:
                instances_data = yaml.safe_load(f)
            for inst in instances_data.get("instances", []):
                agent_id = inst["id"]
                inst.setdefault("a2a_host", inst.get("host", "localhost"))
                inst.setdefault("a2a_port", config.agent.a2a_port)
                inst.setdefault("display_name", agent_id)
                inst.setdefault("description", "")
                all_agents[agent_id] = inst
                if inst.get("a2a_messaging_enabled", False):
                    messaging_agents[agent_id] = inst

        chat_cache = None
        if state.redis_client:
            from adapters.persistence.chat_cache import ChatSessionCache

            chat_cache = ChatSessionCache(redis=state.redis_client)

        state.chat_repo, state.chat_cache, state.a2a_client = chat_repo, chat_cache, a2a_client
        state.all_agents, state.messaging_agents = all_agents, messaging_agents
        logger.info(
            "SIP-0085 chat ports initialized",
            extra={"messaging_agents": list(messaging_agents.keys())},
        )
    except Exception as e:
        logger.error(f"Failed to initialize chat ports: {e}")


async def _init_duty_scheduler(state, config, pool) -> None:
    """Start the duty-transition scheduler when enabled (SIP-0089 §2.4).

    The scheduler is the live driver of ambient↔duty transitions: it polls duty
    assignments and requests window open/close through the coordinator (the sole
    writer of mode, D16). Opt-in via `runtime.scheduler.enabled`; a clean
    shutdown path is provided in `_shutdown` (mirrors the reconciliation
    loop). See `scheduler_bootstrap` for the single-writer constraint.
    """
    try:
        # deferred (optional): loads asyncpg, which the base install lacks
        from squadops.api.runtime.scheduler_bootstrap import create_duty_scheduler

        # Reuse the single-writer coordinator built in _init_cycle_subsystem (D16);
        # the scheduler builds its own only if that wiring was skipped.
        state.duty_scheduler = create_duty_scheduler(
            config, pool, coordinator=state.runtime_coordinator
        )
        if state.duty_scheduler is not None:
            await state.duty_scheduler.start()
            logger.info("Duty scheduler started")
    except Exception as e:
        logger.error("Failed to start duty scheduler: %s", e)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Start-up before ``yield``, shutdown after."""
    await _startup(app)
    yield
    await _shutdown(app)


async def _startup(app: FastAPI) -> None:
    """Initialize the database pool, then every subsystem, onto ``app.state``. The runtime holds
    no AMQP connection of its own: every publish goes through the queue port, which opens its own
    (#2322)."""
    # #3218: first, so a start-up that holds the loop is named too. A start-up that fails stops
    # it again, since no shutdown follows to stop it (a watchdog left reading a loop that no longer
    # runs logs stalls nobody has).
    app.state.loop_watchdog = LoopWatchdog()
    app.state.loop_watchdog.start()
    try:
        await _start_subsystems(app)
    except BaseException:
        app.state.loop_watchdog.stop()
        raise


async def _start_subsystems(app: FastAPI) -> None:
    """Everything ``_startup`` starts after the watchdog, in dependency order."""
    state, config = app.state, app.state.config
    state.pool = await create_pool(config.database().url, min_size=1, max_size=10)  # #577
    await _init_auth_subsystem(state, config)
    # SIP-0110 (D13): the memory store, before the cycle subsystem whose executor recalls from it.
    _init_memory(state, config, state.pool)
    await _init_log_forwarding(state, config)
    await _init_cycle_subsystem(state, config, state.pool)
    await _init_migrations(config, state.pool)
    await _init_monitoring(state, config, state.pool)
    await _init_duty_scheduler(state, config, state.pool)
    # SIP-0109 §12a/§12b: what a crash left undone is done now. Every subsystem is up, and the
    # startup sweeps ran before the executor existed.
    state.campaign_launch_task = asyncio.create_task(_resume_campaigns(state))
    state.campaign_sweep_task = asyncio.create_task(_sweep_campaigns(state))
    state.memory_reconcile_task = asyncio.create_task(_reconcile_memory(state))
    state.engine_info_task = asyncio.create_task(_report_engine(state))
    await _resume_held_out(state)


def _held_out_evaluations(state) -> HeldOutEvaluations:
    """SIP-0113 §10ak (#3535): a reviewer's held-out plays, on the runtime's own way to a worker."""
    return HeldOutEvaluations(
        store=state.scenario_store,
        port=state.remote_execution,
        registry=state.worker_registry,
        projects=state.project_registry,
        repository=state.source_repository,
        campaigns=state.campaign_registry,
        cycles=state.cycle_registry,
        catalog=packaged_skillsets(),
    )


async def _resume_held_out(state) -> None:
    """Take up the held-out evaluations the last process left running. One that can't be is logged:
    it stays recorded as running, and holds up no start."""
    try:
        await state.held_out_evaluations.resume()
    except Exception:
        logger.exception("held_out_evaluations_not_resumed")


def _replay_runner(state, config, queue_adapter, cycle_registry) -> ReplayRunner:
    """SIP-0110 §5av (#3205): the runner of replays an API client asks for. It sends each part
    of a replay to the agent of its role through a dispatcher of its own, on the runtime's
    queue and reply router and held to the deploy's per-task wait. Its dispatcher has no
    cancellation probe, workflow tracker or envelope recorder: a replay belongs to no run,
    shows in no flow, and records no envelope."""
    dispatcher = TaskDispatcher(
        queue=queue_adapter,
        reply_router=state.reply_router,
        task_timeout=config.task_timeout_seconds(),
    )
    return ReplayRunner(
        store=state.memory_store,
        cycle_registry=cycle_registry,
        dispatch=dispatcher.dispatch_task,
        framework_git_sha=resolve_git_sha() or "unknown",
    )


def _init_memory(state, config, pool) -> None:
    """SIP-0110 (the 2.2 plan's D13): Cross-Cycle Memory's store, beside the cycle registry and
    selected by its required provider."""
    from adapters.memory.cross_cycle import create_cross_cycle_store
    from adapters.memory.records import create_memory_records
    from adapters.memory.reference_resolvers import create_reference_resolvers

    provider = config.cycles.registry_provider
    state.memory_store = create_cross_cycle_store(
        provider, **({"pool": pool} if provider == "postgres" else {})
    )
    state.memory_records = create_memory_records(
        provider, **({"pool": pool} if provider == "postgres" else {})
    )
    # #2179 T16: the resolvers that bind an instruction's ``@current`` references at admission, by
    # family. The repository family's is registered with the cycle subsystem, beside the managed
    # clones it reads (SIP-0112 §B.5.1, contract 6); a family with none is refused at write. A
    # family is registered through ``register``, which bounds each of its calls (#2575).
    state.reference_resolvers = create_reference_resolvers(
        config.projects.reference_resolver_timeout_seconds
    )


#: How often the memory reconciliation passes run (SIP-0110 §0.3). Observations feed lessons the
#: owner approves between units, so minutes of lag cost nothing.
_MEMORY_RECONCILE_INTERVAL_S = 300


async def _reconcile_memory(state) -> None:
    """SIP-0110 §0.3: beside execution, every interval, the recent cycles and campaigns are
    projected into observations. A pass never touches a run; one that fails is logged and the next
    runs, and projecting a record twice adds nothing, so a crash between a record's commit and its
    projection is recovered by the next pass."""
    from datetime import UTC, datetime

    while True:
        await asyncio.sleep(_MEMORY_RECONCILE_INTERVAL_S)
        try:
            new = await reconcile_recent(
                projects=state.project_registry,
                registry=state.cycle_registry,
                campaigns=state.campaign_registry,
                vault=state.artifact_vault,
                store=state.memory_store,
                now=datetime.now(UTC),
            )
            if new:
                logger.info("memory_observations_recorded new=%d", new)
        except Exception:
            logger.exception("memory_reconcile_failed")


#: How often the engine's gauge is set from the latest deploy record.
_ENGINE_INFO_INTERVAL_S = 60


async def _report_engine(state) -> None:
    """#3356: name the engine the deploy serves on. Read again every interval and not at the start
    alone, because a deploy or an engine switch is recorded once the runtime is already up. A
    reading that fails is logged and the next one runs."""
    while True:
        try:
            record = await state.deploy_registry.latest()
            state.engine_info.report(record.engine if record is not None else None)
        except Exception:
            logger.exception("engine_info_failed")
        await asyncio.sleep(_ENGINE_INFO_INTERVAL_S)


#: How often the campaign sweep reads the gates waiting on a ruling. A bound is recorded at most
#: this late, against bounds of 30 minutes and more (§9.2's defaults).
_CAMPAIGN_SWEEP_INTERVAL_S = 60


async def _sweep_campaigns(state) -> None:
    """§9.2, §9.5 (§24ae): every interval, each increment gate waiting past a seat's ruling bound
    is recorded as overdue; §9.3 (#1802): each launch the box refused is re-attempted when due;
    §24cm: each pending launch a fault left behind is drained again;
    §24v (#1972): each launched cycle that ended with no decision is re-heard, so a completion
    hook that failed while the process stayed up is not left until the next restart; SIP-0110
    §5ad: each running campaign cycle's binding a re-binding couldn't reach is filled. A sweep
    that fails is logged and the next one runs."""
    while True:
        await asyncio.sleep(_CAMPAIGN_SWEEP_INTERVAL_S)
        try:
            await state.campaign_progress.sweep_ruling_bounds()
        except Exception:
            logger.exception("campaign_sweep_failed")
        try:
            # SIP-0109 §24fv: before the retries, so a campaign that just ended doesn't hold them.
            await state.engine_keeper.settle()
        except Exception:
            logger.exception("engine_clients_sweep_failed")
        try:
            await state.campaign_launch.retry_blocked()
        except Exception:
            logger.exception("campaign_launch_retry_sweep_failed")
        try:
            # SIP-0109 §24cm: a launch that faulted (a campaign branch's rebase whose clone timed
            # out, say) is left pending and its campaign where it was; it's repeated here, so it
            # never waits on the next row that writes an intent.
            await state.campaign_launch.drain()
        except Exception:
            logger.exception("campaign_launch_drain_sweep_failed")
        try:
            # SIP-0110 §5ad: a running campaign cycle's binding a re-binding couldn't reach.
            await state.campaign_launch.reconcile_bindings()
        except Exception:
            logger.exception("cycle_binding_reconcile_sweep_failed")
        try:
            # Outside the drain, as at startup: a decision launches through the drain's lock.
            decided = await state.campaign_progress.rehear_ended(
                await state.campaign_launch.launched_cycles()
            )
            if decided:
                logger.warning("campaign_cycles_reheard_by_the_sweep cycles=%s (#1972)", decided)
        except Exception:
            logger.exception("campaign_rehear_sweep_failed")
        try:
            # §24cc: a calibration record whose start's own hearing failed, as a cycle's above.
            recorded = await state.campaign_progress.rehear_calibration_records()
            if recorded:
                logger.warning("campaign_records_reheard_by_the_sweep campaigns=%s", recorded)
        except Exception:
            logger.exception("campaign_record_rehear_sweep_failed")
        try:
            # §24cd point 2: a campaign branch's ref a failed follow left behind its row.
            await state.campaign_progress.resync_campaign_branches()
        except Exception:
            logger.exception("campaign_branch_resync_sweep_failed")


async def _resume_campaigns(state) -> None:
    """§12b: an intent a crash left pending is launched, and a launched cycle's first run
    started. Then §12a (#1803): every launched cycle that ended with no decision is re-heard
    from its recorded ending, and (§24cc) every calibration record a start wrote and nothing
    decided. After the drain, never inside it: a decision launches through the drain, which
    holds its lock. First of all (§24cd point 2), each campaign branch's ref a stop left behind its
    row is moved to the row. The row is the authority and every reader reads it.

    #3794: each step is apart, as the sweep's are, and one that fails is logged. The last runs at a
    start alone. A step before it that raised left a running cycle with nobody on it until the next
    start, and nothing said so: no one awaits this task."""
    try:
        await state.campaign_progress.resync_campaign_branches()
    except Exception:
        logger.exception("campaign_branch_resync_failed")
    try:
        await state.campaign_launch.drain()
    except Exception:
        logger.exception("campaign_launch_drain_failed")
    try:
        await state.campaign_progress.rehear_ended(await state.campaign_launch.launched_cycles())
    except Exception:
        logger.exception("campaign_rehear_start_failed")
    try:
        await state.campaign_progress.rehear_calibration_records()
    except Exception:
        logger.exception("campaign_record_rehear_start_failed")
    try:
        # #1922: what the dying process was running, or waiting on at a gate, is taken up again.
        await state.campaign_launch.reattach()
    except Exception:
        logger.exception("campaign_reattach_failed")


async def _stop_work(state) -> None:
    """Before any connection closes: what runs or schedules work is told to stop."""
    # #1929: first. Each run the closing then interrupts is left as it was, for the startup
    # re-attach, instead of being recorded as failed by the shutdown.
    if state.flow_executor is not None:
        state.flow_executor.begin_shutdown()
    # SIP-0089 §2.4: stop the duty scheduler before the pool closes so its final
    # tick can't race a closing connection.
    if state.duty_scheduler is not None:
        await state.duty_scheduler.stop()
    # SIP-0110 §5av: each replay this process runs is settled as interrupted while the store
    # can still be written.
    if state.replay_runner is not None:
        await state.replay_runner.stop()
    # SIP-0113 §10ak: each held-out evaluation stays recorded as running, for the next start.
    if state.held_out_evaluations is not None:
        await state.held_out_evaluations.stop()
    if state.health_checker:
        state.health_checker._reconciliation_running = False
    if state.reconciliation_task:
        state.reconciliation_task.cancel()
    if state.campaign_sweep_task:
        state.campaign_sweep_task.cancel()
    if state.memory_reconcile_task:
        state.memory_reconcile_task.cancel()
    if state.engine_info_task:
        state.engine_info_task.cancel()
    if getattr(state, "loop_watchdog", None) is not None:
        state.loop_watchdog.stop()


async def _shutdown(app: FastAPI) -> None:
    """Clean up connections, in the order their dependencies require."""
    state = app.state
    await _stop_work(state)
    if state.health_checker:
        await state.health_checker.close()
    if state.redis_client:
        await state.redis_client.aclose()
    if state.pool:
        await state.pool.close()
    if state.log_forwarder is not None:
        await state.log_forwarder.aclose()
    # SIP-0094 D13: stop the reply router — once stopped it rejects new
    # registrations, cancels its subscriptions, and fails any pending reply
    # futures with ReplyRouterStopped (in-flight waits resolve as FAILED).
    if state.reply_router is not None:
        await state.reply_router.stop()
    if state.workflow_tracker is not None:
        await state.workflow_tracker.close()


async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "service": "runtime-api", "version": SQUADOPS_VERSION}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(build_app(), host="0.0.0.0", port=8001)
