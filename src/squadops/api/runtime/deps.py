"""
FastAPI dependencies for Runtime API (SIP-0048, SIP-0062, SIP-0064).

#1448: every port the routes read lives on the app that owns it — ``app.state``, beside the
connections #286 moved there — and each getter here is a FastAPI dependency provider over the
request's app. There is no process-wide registry: two runtime apps in one process each resolve
their own ports (``docs/architecture/composition-roots.md`` R4). The composition root assigns the
slots (``squadops/api/runtime/main.py``); ``create_app`` starts every slot at ``None``, so an
unwired port reads as unconfigured exactly as it did before.

Part of SIP-0.8.8 migration from _v0_legacy/infra/runtime-api/deps.py
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import Request

from squadops import __version__ as SQUADOPS_VERSION
from squadops._version import resolve_git_sha
from squadops.cycles.cycle_assessment import AssessorIdentity, CycleAssessment
from squadops.execution.cycle_evidence import assess_cycle
from squadops.ports.auth.authentication import AuthPort
from squadops.ports.auth.authorization import AuthorizationPort
from squadops.ports.comms.queue import QueuePort
from squadops.ports.cycles.artifact_vault import ArtifactVaultPort
from squadops.ports.cycles.campaign_logs import CampaignLogPort
from squadops.ports.cycles.campaign_registry import CampaignRegistryPort
from squadops.ports.cycles.cycle_registry import CycleRegistryPort
from squadops.ports.cycles.deploy_registry import DeployRegistryPort
from squadops.ports.cycles.flow_execution import FlowExecutionPort
from squadops.ports.cycles.project_registry import ProjectRegistryPort
from squadops.ports.cycles.squad_profile import SquadProfilePort
from squadops.ports.cycles.workflow_tracker import WorkflowTrackerPort
from squadops.ports.events.cycle_event_bus import CycleEventBusPort
from squadops.ports.events.noop import NoOpCycleEventBus
from squadops.ports.llm.provider import LLMPort
from squadops.ports.projects.goal_sets import GoalSetRegistryPort
from squadops.ports.projects.source_repository import SourceRepositoryPort
from squadops.ports.runtime.assignments import AssignmentPort
from squadops.projects.registration import LocatorPolicy

if TYPE_CHECKING:
    from squadops.api.runtime.health_checker import HealthChecker
    from squadops.ports.runtime.activity import RuntimeActivityPort
    from squadops.ports.runtime.focus_lease import FocusLeasePort
    from squadops.runtime.coordinator import RuntimeCoordinator

logger = logging.getLogger(__name__)

#: The ports the routes read, one ``app.state`` slot each. ``create_app`` starts them at ``None``
#: and the composition root assigns them; the getters below are the only readers.
PORT_SLOTS = (
    "auth_port",  # SIP-0062
    "authz_port",
    "audit_port",  # SIP-0062 Phase 3b
    "project_registry",  # SIP-0064
    "goal_set_registry",  # SIP-0115 §4 (#2884)
    "cycle_registry",
    "deploy_registry",  # #1720
    "campaign_registry",  # SIP-0109 §16
    "campaign_logs",  # SIP-0109 §24fi (#3536): the log archive, mounted read-only
    "intervention_ledger",  # SIP-0113 §4.3 (#2417)
    "sandbox_client",  # #2451: the runtime API's client of the sandbox service
    "scenario_store",  # SIP-0113 §4.1 (#2413): held-out scenario suites
    "worker_registry",  # SIP-0117 R3.3, R5.4: remote-execution workers and their operations
    "squad_profile",
    "artifact_vault",
    "flow_executor",
    "cycle_event_bus",  # SIP-0077 — best-effort: read as a no-op when unwired
    "llm_port",  # SIP-0075
    "assignment_port",  # SIP-0089 §2.7
    # #373/#529/#561: what a cancel tears down (it bypasses the executor's finalize path);
    # all None without a Postgres pool. The coordinator is the root's single instance (D16).
    "focus_lease_port",
    "activity_port",
    "cancel_queue_port",  # #1648
    # SIP-0085 chat
    "chat_repo",
    "chat_cache",
    "a2a_client",
    "all_agents",
    "messaging_agents",
)
#: Slots #286 already declared for connections and processes, read here too: the health checker,
#: the workflow tracker and the runtime coordinator (``main._STATE_SLOTS``).


def _slot(request: Request, name: str) -> Any:
    return getattr(request.app.state, name, None)


def get_auth_port(request: Request) -> AuthPort | None:
    """Return the app's AuthPort, or None if not configured."""
    return _slot(request, "auth_port")


def get_authz_port(request: Request) -> AuthorizationPort | None:
    """Return the app's AuthorizationPort, or None if not configured."""
    return _slot(request, "authz_port")


def get_audit_port(request: Request):
    """Return the app's AuditPort, or None if not configured."""
    return _slot(request, "audit_port")


# =============================================================================
# SIP-0064 cycle ports
# =============================================================================


def _required(request: Request, name: str, port: str) -> Any:
    value = _slot(request, name)
    if value is None:
        raise RuntimeError(f"{port} not configured")
    return value


def get_project_registry(request: Request) -> ProjectRegistryPort:
    """Return the ProjectRegistryPort (T14: never None at call sites)."""
    return _required(request, "project_registry", "ProjectRegistryPort")


def get_goal_set_registry(request: Request) -> GoalSetRegistryPort:
    """A Project's goal-set revisions (SIP-0115 §4, #2884)."""
    return _required(request, "goal_set_registry", "GoalSetRegistryPort")


def get_project_locator_policy(request: Request) -> LocatorPolicy:
    """The deploy's registration locator rules (SIP-0112 R5), built from config at start."""
    return _required(request, "project_locator_policy", "LocatorPolicy")


def get_source_repository(request: Request) -> SourceRepositoryPort:
    """The managed clones of registered products (SIP-0112 E.4.2)."""
    return _required(request, "source_repository", "SourceRepositoryPort")


def get_review_requests(request: Request):
    """Where a review_request contribution's pull request is opened (SIP-0112 E.4.3)."""
    return _slot(request, "review_requests")


def get_review_request_tokens(request: Request) -> dict[str, str]:
    """Each Project's review-request token, resolved from its secret:// reference."""
    return _slot(request, "review_request_tokens") or {}


def get_cycle_registry(request: Request) -> CycleRegistryPort:
    """Return the CycleRegistryPort (T14: never None at call sites)."""
    return _required(request, "cycle_registry", "CycleRegistryPort")


def get_campaign_registry(request: Request) -> CampaignRegistryPort:
    """Return the CampaignRegistryPort (SIP-0109 §16)."""
    return _required(request, "campaign_registry", "CampaignRegistryPort")


def get_campaign_progress(request: Request):
    """Return the campaign progress service (SIP-0109 §10): the owner's word executes through it."""
    return _required(request, "campaign_progress", "CampaignProgress")


def get_campaign_contribution(request: Request):
    """Return the service that opens a closed Campaign's contribution (SIP-0109 §24dc)."""
    return _required(request, "campaign_contribution", "CampaignContribution")


def get_campaign_launch(request: Request):
    """Return the campaign launch service (SIP-0109 §12b)."""
    return _required(request, "campaign_launch", "CampaignLaunchService")


def get_box_reader(request: Request):
    """Return the box reader (SIP-0109 §9.3; #1802): its lease, its quietness, its runs."""
    return _required(request, "box_reader", "BoxReader")


def get_deploy_registry(request: Request) -> DeployRegistryPort:
    """Return the DeployRegistryPort (#1720): what each deploy put in service."""
    return _required(request, "deploy_registry", "DeployRegistryPort")


def get_squad_profile_port(request: Request) -> SquadProfilePort:
    """Return the SquadProfilePort (T14: never None at call sites)."""
    return _required(request, "squad_profile", "SquadProfilePort")


def get_agent_instances_file(request: Request) -> Path:
    """The configured ``agent.instances_file``: the deployed-agent roster (SIP-0075 AC-10)."""
    return _required(request, "config", "AppConfig").agent.instances_file


def get_intervention_ledger(request: Request):
    """SIP-0113 §4.3 (#2417): the intervention ledger's store, beside the campaign registry."""
    return _slot(request, "intervention_ledger")


def get_sandbox_client(request: Request):
    """#2451: the runtime API's client of the sandbox service, or None where it calls none."""
    return _slot(request, "sandbox_client")


def get_campaign_logs(request: Request) -> CampaignLogPort | None:
    """SIP-0109 §24fi (#3536): the Campaign log archive, or None when the deploy mounts none."""
    return _slot(request, "campaign_logs")


def get_scenario_store(request: Request):
    """SIP-0113 §4.1 (#2413): the held-out scenario store, beside the campaign registry."""
    return _slot(request, "scenario_store")


def get_tool_authorities(request: Request) -> dict:
    """SIP-0116 §8: each provider's authority over its operations, by provider name, as the
    composition root registered them. Empty where none is registered: every worker tool is then
    refused at creation, since nothing governs it."""
    return getattr(request.app.state, "tool_authorities", None) or {}


def get_worker_registry(request: Request):
    """SIP-0117 R5.4: the worker registry, beside the cycle registry whose operations it queues."""
    return _slot(request, "worker_registry")


def get_remote_execution(request: Request):
    """#3159: the runtime's own remote-execution port, or ``None`` when it binds none
    (``remote_execution.provider none``). Read beside the worker registry: a worker listed
    there is reached only through this."""
    return _slot(request, "remote_execution")


def get_reply_router(request: Request):
    """SIP-0094: the per-agent reply router, which holds each task's current send (#2932)."""
    return _slot(request, "reply_router")


def get_memory_store(request: Request):
    """SIP-0110 (D13): Cross-Cycle Memory's store, beside the cycle registry (``main._init_memory``)."""
    return _slot(request, "memory_store")


def get_held_out_evaluations(request: Request):
    """SIP-0113 §10ak (#3535): the runner of reviewers' held-out evaluations
    (``main._held_out_evaluations``)."""
    return _slot(request, "held_out_evaluations")


def get_replay_runner(request: Request):
    """SIP-0110 §5av (#3205): the runner of replays an API client asks for
    (``main._replay_runner``)."""
    return _slot(request, "replay_runner")


def get_memory_records(request: Request):
    """SIP-0110 Appendix A (#2177): the typed memory records' store (``main._init_memory``)."""
    return _slot(request, "memory_records")


def get_reference_resolvers(request: Request) -> Mapping[str, Any]:
    """SIP-0110 Appendix A §3.7 (#2179 T16): the reference resolvers by family, which bind an
    instruction's ``@current`` references at its unit's admission (``main._init_memory``), each
    under its time bound (#2575). Empty when none is registered, so ``@current`` is refused for
    every family."""
    return _slot(request, "reference_resolvers") or {}


def get_artifact_vault(request: Request) -> ArtifactVaultPort:
    """Return the ArtifactVaultPort (T14: never None at call sites)."""
    return _required(request, "artifact_vault", "ArtifactVaultPort")


async def assess_cycle_from_stores(request: Request, cycle_id: str) -> CycleAssessment:
    """Compute a cycle's assessment from the app's registry and vault (SIP-0108 §4.1 (a)).

    Composed here because assembling the evidence is an adapter concern and only a
    composition root may import one (#154). The projection itself is pure and lives in
    ``squadops.cycles.cycle_assessment``; nothing is stored, and the assessor identity is
    this deploy's, the same pair a cycle records at creation (#80).
    """

    return await assess_cycle(
        get_cycle_registry(request),
        get_artifact_vault(request),
        cycle_id,
        assessor=AssessorIdentity(framework_version=SQUADOPS_VERSION, git_sha=resolve_git_sha()),
    )


def get_flow_executor(request: Request) -> FlowExecutionPort:
    """Return the FlowExecutionPort (T14: never None at call sites)."""
    return _required(request, "flow_executor", "FlowExecutionPort")


# =============================================================================
# Health checker
# =============================================================================


def get_health_checker(request: Request) -> HealthChecker:
    """Return the app's HealthChecker."""
    return _required(request, "health_checker", "HealthChecker")


# =============================================================================
# SIP-0077: Cycle event bus; #77: workflow tracker — both best-effort
# =============================================================================


def _warn_once(request: Request, flag: str, message: str) -> None:
    state = request.app.state
    if not getattr(state, flag, False):
        logger.warning(message)
        setattr(state, flag, True)


def get_cycle_event_bus(request: Request) -> CycleEventBusPort:
    """Return the app's CycleEventBusPort.

    Unlike other port getters, this returns NoOpCycleEventBus instead of
    raising RuntimeError — event emission is best-effort, routes should
    never fail because the bus is unconfigured. Logs a warning once per
    app when falling back to NoOp.
    """
    bus = _slot(request, "cycle_event_bus")
    if bus is not None:
        return bus
    _warn_once(
        request,
        "cycle_event_bus_warned",
        "CycleEventBusPort not configured — using NoOpCycleEventBus. "
        "Canonical event publication is disabled/degraded.",
    )

    return NoOpCycleEventBus()


def get_workflow_tracker(request: Request) -> WorkflowTrackerPort:
    """Return the app's WorkflowTrackerPort (#77: used by cancel routes to stop orphaned runs).

    Best-effort like the event bus: returns NoOpWorkflowTracker instead of
    raising when unconfigured, so cancel routes never fail because workflow
    tracking is off. Warns once per app on fallback.
    """
    tracker = _slot(request, "workflow_tracker")
    if tracker is not None:
        return tracker
    _warn_once(
        request,
        "workflow_tracker_warned",
        "WorkflowTrackerPort not configured — using NoOpWorkflowTracker. "
        "Cancellations will not propagate to Prefect.",
    )
    from adapters.cycles.noop_workflow_tracker import NoOpWorkflowTracker

    return NoOpWorkflowTracker()


# =============================================================================
# SIP-0075: LLM port for model management
# =============================================================================


def get_llm_port(request: Request) -> LLMPort:
    """Return the app's LLMPort."""
    return _required(request, "llm_port", "LLMPort")


# =============================================================================
# SIP-0089 §2.7: Assignment port
# =============================================================================


def get_assignment_port(request: Request) -> AssignmentPort:
    """Return the app's AssignmentPort.

    Raises RuntimeError if unconfigured — assignments require a Postgres pool,
    so a missing port at a route call site is a wiring error, not a no-op.
    """
    return _required(request, "assignment_port", "AssignmentPort")


# =============================================================================
# #373/#529/#561: runtime ports the cancel path tears down
# =============================================================================


def get_runtime_coordinator(request: Request) -> RuntimeCoordinator | None:
    """Return the shared coordinator, or None when no Postgres pool is wired."""
    return _slot(request, "runtime_coordinator")


def get_focus_lease_port(request: Request) -> FocusLeasePort | None:
    """Return the focus-lease port, or None when no Postgres pool is wired.

    Unlike :func:`get_assignment_port` this never raises: cancellation must
    succeed on a pool-less deployment, where there are no leases to release.
    """
    return _slot(request, "focus_lease_port")


def get_cancel_queue_port(request: Request) -> QueuePort | None:
    """Return the queue a cancel's notice goes out on, or None when none is wired (#1648)."""
    return _slot(request, "cancel_queue_port")


def get_activity_port(request: Request) -> RuntimeActivityPort | None:
    """Return the activity port, or None when no Postgres pool is wired.

    Never raises, for the same reason as :func:`get_focus_lease_port`.
    """
    return _slot(request, "activity_port")
