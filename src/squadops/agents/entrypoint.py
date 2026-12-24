#!/usr/bin/env python3
"""
SquadOps Agent Entry Point - Container execution bootstrap.

This is the main entry point for agent containers. It:
1. Loads configuration from environment/files
2. Creates adapters for all required ports
3. Bootstraps the SquadOpsSystem
4. Connects to RabbitMQ for task consumption
5. Routes tasks through the orchestrator
6. Manages heartbeats and lifecycle

Usage:
    SQUADOPS_AGENT_ROLE=lead python -m squadops.agents.entrypoint

Part of SIP-0.8.8 Phase 6.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from collections.abc import Awaitable, Iterable
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from squadops import __version__ as SQUADOPS_VERSION
from squadops._version import resolve_git_sha
from squadops.agents import readiness
from squadops.agents.base import PortsBundle
from squadops.comms.run_cancellation import RUN_ID_METADATA_KEY, cancelled_run_ids, control_queue
from squadops.comms.task_delivery import DISPATCH_ID_METADATA_KEY, delivery_key
from squadops.comms.task_replay import DISPATCH_BOOT_METADATA_KEY, FinishedTasks
from squadops.config import load_config
from squadops.config.path_resolver import PathResolver
from squadops.core.absence import Service, asked_through_an_absence
from squadops.llm.call_scope import LLMCallScope, use_llm_call_scope
from squadops.llm.models import LLMRequest
from squadops.ports.comms.queue import AckPolicy, SubscriptionHandle
from squadops.ports.llm.provider import LLMCapability
from squadops.prompts.assembler import PromptAssembler
from squadops.prompts.registry_check import verify_registry_serves_shipped_assets
from squadops.prompts.renderer import RequestTemplateRenderer
from squadops.tasks.models import TaskEnvelope, TaskResult, TaskResultStatus
from squadops.telemetry.context import use_correlation_context, use_run_ids
from squadops.telemetry.models import (
    CorrelationContext,
    PromptLayer,
    PromptLayerMetadata,
    build_generation_record,
)

# Configure logging early.
# LOG_LEVEL (and HEARTBEAT_INTERVAL below) are bare-env
# *operational* knobs with sensible defaults — deliberately distinct from the
# SQUADOPS__* nested-config convention and NOT the config-masking class #333
# targets: they are optional tuning values, not required data, and a wrong value
# fails visibly rather than fabricating something that looks correct. Required
# identity (agent id / role) is the opposite — never defaulted (see AgentRunner
# and _resolve_role).
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

#: SIP §5.3a's interim rule, which stands in while a task's delivery record can't be read (#1977):
#: a redelivery proves only that a prior delivery was not acknowledged, never that the work did
#: not happen, so with no record the task is failed rather than run a second time.
_REDELIVERED_UNRECORDED = (
    "redelivered: a prior delivery of this task was not acknowledged, so its completion is "
    "unknown — it may have died, or may have completed and replied before the ack. With its "
    "delivery record unreadable it was refused rather than re-run; the correction budget governs "
    "any retry (SIP §5.3a, #1626)"
)

#: How long a redelivered task's record is asked for. Tasks are redelivered when a box comes back
#: and starts every container at once, so Redis can be up some seconds after the agent.
_RECORD_WITHIN_SECONDS = 30.0

_TASK_RECORD = Service(
    name="task_record",
    unreachable=Exception,
    cut=Exception,
    stayed_away=lambda said, waited: RuntimeError(f"no answer in {waited:.0f} s: {said}"),
)

if TYPE_CHECKING:
    from squadops.bootstrap.system import SquadOpsSystem
    from squadops.comms.queue_message import QueueMessage
    from squadops.config.schema import CommsDeliveryConfig
    from squadops.ports.comms.task_attempts import TaskAttemptsPort
    from squadops.ports.observability import LogForwarderPort


def _base_path_candidate(relative: str) -> tuple:
    """``relative`` under the repository base ``PathResolver`` resolves (#1991: the one reader of
    ``SQUADOPS_BASE_PATH``), or nothing when it resolves none."""

    try:
        return (PathResolver.get_base_path() / relative,)
    except RuntimeError:
        return ()


def load_instance_config(agent_id: str) -> dict | None:
    """Load instance configuration for the given agent.

    Args:
        agent_id: Agent identifier (e.g., 'max', 'neo')

    Returns:
        Instance configuration dict or None if not found
    """
    from pathlib import Path

    import yaml

    # Try multiple paths for instances.yaml
    search_paths = [
        Path("/app/agents/instances/instances.yaml"),  # Container path
        Path("agents/instances/instances.yaml"),  # Local path
        *_base_path_candidate("agents/instances/instances.yaml"),
    ]

    for instances_path in search_paths:
        if instances_path.exists():
            try:
                with open(instances_path) as f:
                    data = yaml.safe_load(f)

                for instance in data.get("instances", []):
                    if instance.get("id") == agent_id:
                        return instance
            except Exception as e:
                logger.warning(f"Failed to load instances from {instances_path}: {e}")

    return None


class _RunCancelledSkip(Exception):
    """A dispatched task this agent dropped because its run was cancelled (#1648)."""


class CancelledRuns:
    """The runs this agent has been told are cancelled, and the task it is running now (#1648).

    A notice names runs; the agent drops a queued task of one before it starts, and cancels
    the one it is running. Entries expire after a day: a run id never recurs, and the set
    must not grow for the life of the container.
    """

    TTL_SECONDS = 24 * 60 * 60

    def __init__(self) -> None:
        self._told_at: dict[str, float] = {}
        self._running: tuple[str, asyncio.Task] | None = None
        self._stopped: set[asyncio.Task] = set()

    def add(self, run_ids: Iterable[str], now: float) -> str | None:
        """Record the notice; cancel the running task if it belongs to one of the runs, and
        return that run's id."""
        for run_id in run_ids:
            self._told_at[run_id] = now
        self._told_at = {r: t for r, t in self._told_at.items() if now - t < self.TTL_SECONDS}
        if self._running is not None and self._running[0] in self._told_at:
            run_id, task = self._running
            self._stopped.add(task)
            task.cancel()
            return run_id
        return None

    def is_cancelled(self, run_id: str | None) -> bool:
        return bool(run_id) and run_id in self._told_at

    async def run(self, run_id: str | None, coro: Awaitable[Any]) -> Any:
        """Run ``coro`` as the current task; raise ``_RunCancelledSkip`` if a notice stopped it."""
        task = asyncio.ensure_future(coro)
        self._running = (run_id, task) if run_id else None
        try:
            return await task
        except asyncio.CancelledError:
            if task in self._stopped:
                raise _RunCancelledSkip from None
            raise
        finally:
            self._running = None
            self._stopped.discard(task)


def declared_task_bound(envelope: TaskEnvelope) -> float:
    """How long this agent lets a dispatched task's handler run: the orchestrator's declared
    per-task wait, which the dispatcher stamps on the envelope (1.8.2 plan §3.2 item 15).

    It was ``llm.timeout``: the model-call timeout bounding a whole task on the agent's side,
    as it once did on the orchestrator's, so the two sides of one hang could end it at
    different times. An envelope that carries no declared wait is refused, never bounded by a
    default: it comes from a runtime API older than this change.
    """
    if envelope.timeout is None:
        raise ValueError(
            f"task {envelope.task_id} carries no declared timeout — a runtime API older than "
            "1.8.2 item 15; refused rather than bounded by llm.timeout"
        )
    return float(envelope.timeout)


async def _ran_already(attempts: TaskAttemptsPort, key: str, redelivered: Any) -> bool:
    """Whether a delivery of this send already ran to its published reply. A first delivery runs
    with or without its record, so it doesn't wait for one. A redelivered task without a record is
    failed unrun and costs the cycle an attempt, so its record is asked for a while."""
    if not redelivered:
        return await attempts.completed(key)
    done, _ms = await asked_through_an_absence(
        lambda: attempts.completed(key),
        _TASK_RECORD,
        who=key,
        patience=_RECORD_WITHIN_SECONDS,
    )
    return done


class AgentRunner:
    """Runs an agent within a container.

    Manages the full lifecycle:
    - System bootstrap
    - Queue connection
    - Task consumption
    - Heartbeat reporting
    - Graceful shutdown
    """

    def __init__(
        self, role: str, agent_id: str | None = None, served_roles: list[str] | None = None
    ):
        """Initialize agent runner.

        Args:
            role: Agent role (lead, dev, qa, strat, data)
            agent_id: Agent identifier. When omitted it is read from the required
                ``SQUADOPS__AGENT__ID`` env var — never fabricated (identity is not
                defaulted).

        Raises:
            ValueError: if no agent id is provided or set in the environment.
        """
        self.role = role
        #: The step roles this process registers handlers for (SIP-0108 §10i item 2). ``role``
        #: is what the agent IS and drives its prompt and telemetry; this is what it DOES.
        self.served_roles = list(served_roles) if served_roles else [role]
        # Identity is required, never fabricated. Defaulting the id (the former
        # f"{role}-001") masks a missing SQUADOPS__AGENT__ID and misdirects
        # diagnosis to the instance-config load below — which fails with a
        # confusing "no instance configuration for 'lead-001'" instead of naming
        # the real cause (#333, the _get_default_instances() masking class).
        configured = agent_id or os.getenv("SQUADOPS__AGENT__ID")
        if not configured:
            raise ValueError(
                "Agent ID is not configured — set SQUADOPS__AGENT__ID. "
                "Agent identity is never defaulted."
            )
        self.agent_id: str = configured
        self.system: SquadOpsSystem | None = None
        self._shutdown_event = asyncio.Event()
        self._heartbeat_task: asyncio.Task | None = None
        self._heartbeat_reporter = None
        self._service_token_client = None
        self._lifecycle_state = "STARTING"
        self._queue = None
        self._config = None
        self._log_forwarder: LogForwarderPort | None = None
        # #1977: a dispatched task's attempts and completion, and the bound on its deliveries.
        self._task_attempts: TaskAttemptsPort | None = None
        self._delivery: CommsDeliveryConfig | None = None

        # Load instance-specific configuration (required)
        self._instance_config = load_instance_config(self.agent_id)
        if not self._instance_config:
            raise ValueError(
                f"No instance configuration found for agent '{self.agent_id}'. "
                "Ensure the agent is defined in agents/instances/instances.yaml"
            )

        self._display_name = self._instance_config.get("display_name", self.agent_id)
        self._description = self._instance_config.get("description", "")

        model = self._instance_config.get("model")
        if not model:
            raise ValueError(
                f"No model configured for agent '{self.agent_id}' in instances.yaml. "
                "Each agent must have a 'model' field specified."
            )
        self._llm_model: str = model

        logger.info(
            "Loaded instance config",
            extra={
                "agent_id": self.agent_id,
                "display_name": self._display_name,
                "model": self._llm_model,
                "description": self._description,
            },
        )

        logger.info(
            "Initializing agent runner",
            extra={"role": role, "agent_id": self.agent_id},
        )

    async def start(self) -> None:
        """Start the agent.

        Bootstraps the system, connects to queue, and starts consuming tasks.
        """
        # deferred (pair): agents and bootstrap would import each other at load
        from squadops.bootstrap.secrets import secret_provider_for

        # #1691: a restarted process never inherits its predecessor's readiness mark — the
        # health check reads this agent as ready only once its own heartbeat loop marks it.
        readiness.clear()

        # Single config load — reused by log-forwarder install and _create_system.
        self._config = load_config(secret_provider_factory=secret_provider_for)

        try:
            # Install the log forwarder before bootstrap so handler/system logs
            # from the rest of startup are routed by the configured backend
            # (SIP-0087). Always-inject pattern — NoOp when disabled.
            self._log_forwarder = await self._create_log_forwarder(self._config)

            # Create heartbeat reporter (authed /api/v1 lane, #326)
            self._heartbeat_reporter = self._create_heartbeat_reporter(self._config)

            # Bootstrap system
            self.system = await self._create_system()
            logger.info(
                "System bootstrapped",
                extra={
                    "handlers": len(self.system.handler_registry.list_task_types()),
                },
            )

            # Start A2A messaging server if wired (SIP-0085 P2-RC3)
            if self.system and self.system.ports.messaging is not None:
                await self.system.ports.messaging.start()
                logger.info(
                    "A2A messaging server started",
                    extra={"agent_id": self.agent_id},
                )

            # Start consuming tasks, and with them the heartbeats
            await self._consume_tasks()

        except Exception as e:
            logger.exception("Failed to start agent", extra={"error": str(e)})
            # Tear down the log forwarder if startup failed after install,
            # otherwise its flush task and any HTTP client leak.
            if self._log_forwarder is not None:
                try:
                    await self._log_forwarder.aclose()
                finally:
                    self._log_forwarder = None
            raise

    async def _create_log_forwarder(self, config) -> LogForwarderPort:
        """Build the log forwarder via factory (SIP-0087)."""
        from adapters.observability.log_forwarder import create_log_forwarder

        return await create_log_forwarder(config.prefect)

    def _create_heartbeat_reporter(self, config):
        """Build the heartbeat reporter (#326).

        Status writes live on the authed /api/v1 lane: when an agent service
        identity is configured (auth.agent_client + auth.oidc), heartbeats
        carry a Bearer token acquired via client credentials; otherwise they
        go out unauthenticated — valid only for auth-disabled deployments.

        Raises:
            ValueError: agent_client is configured without the oidc section
                needed to reach the token endpoint (misconfiguration must
                surface, not degrade to anonymous heartbeats).
        """
        from adapters.observability.healthcheck_http import HealthCheckHttpReporter

        return HealthCheckHttpReporter(token_provider=self._service_token_provider(config))

    def _service_token_provider(self, config):
        """The agent's bearer token for the runtime API's authed lane, or ``None`` when no
        agent service identity is configured (#326). One client serves every caller in this
        process: the heartbeats, and the remote-execution port (SIP-0117 R5.6).

        Raises:
            ValueError: agent_client is configured without the oidc section
                needed to reach the token endpoint.
        """
        if self._service_token_client is not None:
            return self._service_token_client.get_token
        auth_cfg = config.auth
        if auth_cfg.agent_client is None:
            return None
        if auth_cfg.oidc is None:
            raise ValueError(
                "auth.agent_client is configured but auth.oidc is missing — "
                "the OIDC issuer_url is required to acquire service tokens. "
                "Set SQUADOPS__AUTH__OIDC__ISSUER_URL (and AUDIENCE) or unset "
                "SQUADOPS__AUTH__AGENT_CLIENT__*."
            )
        from adapters.auth.factory import create_service_token_client

        self._service_token_client = create_service_token_client(
            "agent",
            auth_cfg.agent_client,
            auth_cfg.oidc,
        )
        logger.info(
            "Agent service identity configured",
            extra={
                "agent_id": self.agent_id,
                "client_id": auth_cfg.agent_client.client_id,
            },
        )
        return self._service_token_client.get_token

    async def stop(self) -> None:
        """Stop the agent gracefully."""
        logger.info("Stopping agent", extra={"agent_id": self.agent_id})

        self._shutdown_event.set()

        # Cancel heartbeat task
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass

        # Stop A2A messaging server (SIP-0085)
        if self.system and self.system.ports.messaging is not None:
            await self.system.ports.messaging.stop()
            logger.info("A2A messaging server stopped", extra={"agent_id": self.agent_id})

        # Shutdown system
        if self.system:
            await self.system.shutdown()

        # Tear down log forwarder (SIP-0087)
        if self._log_forwarder is not None:
            await self._log_forwarder.aclose()
            self._log_forwarder = None

        # Release the service-token client's HTTP session (#326)
        if self._service_token_client is not None:
            await self._service_token_client.close()
            self._service_token_client = None

        logger.info("Agent stopped", extra={"agent_id": self.agent_id})

    async def _create_system(self) -> SquadOpsSystem:
        """Create and configure the SquadOps system.

        Creates all port adapters and bootstraps the system.
        """
        # deferred (pair): agents and bootstrap would import each other at load
        from squadops.bootstrap import SystemConfig, create_system

        # deferred (pair): agents and bootstrap would import each other at load
        from squadops.bootstrap.secrets import secret_provider_for

        # Reuse config loaded by start(); only load if invoked standalone.
        if self._config is None:
            self._config = load_config(secret_provider_factory=secret_provider_for)
        config = self._config

        # Create adapters based on configuration
        ports = await self._create_ports(config)

        # Create system
        system_config = SystemConfig(
            role=self.role,
            roles=list(self.served_roles),
        )

        return create_system(
            **ports,
            config=system_config,
        )

    async def _create_ports(self, config) -> dict:
        """Create all port adapters from configuration.

        Args:
            config: Application configuration

        Returns:
            Dictionary of port instances ready for system creation
        """
        # Import adapter factories
        # Import adapters
        from adapters.comms.factory import (
            create_a2a_server,
            create_queue_adapter,
            create_task_attempts,
        )
        from adapters.llm.factory import (
            create_llm_provider,
            create_script_positions,
            with_scripted_model,
        )
        from adapters.prompts import create_prompt_repository
        from adapters.remote_execution.factory import create_remote_execution
        from adapters.telemetry.factory import (
            create_llm_observability_provider,
            create_telemetry_provider,
        )
        from adapters.tools.factory import create_filesystem_provider

        # Create LLM adapter. The model is the deploy's (SQUADOPS__LLM__MODEL) when it sets one, else
        # the instance's (instances.yaml). An engine's overlay sets it with the provider, the URL and
        # the key, because an engine answers to its own names: the instance's is Ollama's, which
        # TensorFold refuses, so every chat turn failed there (#3680). #1991: an ``LLM_MODEL``
        # override sat between them, set by nothing in the repository and invisible to the deploy
        # record; it is gone.
        llm_model = config.llm.model or self._llm_model
        # #930: this is the adapter's FALLBACK, not the model the agent will use. Cycle
        # tasks carry a model from the squad profile and every handler resolves
        # `agent_model or context.ports.llm.default_model`, so the profile wins and this
        # value is reached only by a call that names none. Logging it as "Using LLM model"
        # asserted the opposite: on 2026-08-30 the data agent announced
        # "Using LLM model: qwen2.5:3b-instruct" and then ran the whole cycle on a 27B,
        # which is exactly the kind of line someone reads while debugging a model problem.
        logger.info(
            f"LLM fallback model: {llm_model} "
            f"(used only when a task names no model; squad-profile models take precedence)",
            extra={"agent_id": self.agent_id},
        )
        # #2495: the engine, also serving the model `scripted` from recorded scripts, so a
        # `machinery` squad's calls are answered from its cycle's script on this same deploy.
        llm = with_scripted_model(
            create_llm_provider(
                provider=config.llm.provider,
                base_url=config.llm.url,
                default_model=llm_model,
                timeout_seconds=config.llm.timeout,
                api_key=config.llm.api_key,
            ),
            # #3005: a scripted cycle's answer positions in the stack's Redis, so a restarted
            # agent goes on from its cycle's place instead of counting from the first task.
            create_script_positions(config.comms),
        )
        # #3261: the heartbeat says which models this port lists, so a cycle's creation checks
        # this agent's model against the LLM the agent itself binds, not the runtime's.
        self._llm_port = llm

        # Create prompt service
        prompt_repo = create_prompt_repository("filesystem")  # no config field selects it
        prompt_service = PromptAssembler(prompt_repo)
        self._prompt_service = prompt_service  # Store for use in chat

        # Create request template renderer (SIP-0084)
        request_renderer = None
        try:
            from adapters.prompts.factory import create_prompt_asset_source

            provider = config.prompts.asset_source_provider
            if provider == "langfuse":
                asset_source = create_prompt_asset_source(
                    provider="langfuse",
                    public_key=config.langfuse.public_key,
                    secret_key=config.langfuse.secret_key,
                    host=config.langfuse.host,
                )
            else:
                # #1568: the configured name, never a quiet "filesystem". The schema's Literal
                # refuses an unknown name at config load, so the ``except`` below only ever
                # sees a construction failure (a missing SDK, an unreachable registry).
                asset_source = create_prompt_asset_source(provider=provider)
            request_renderer = RequestTemplateRenderer(asset_source)
            logger.info(
                "Request template renderer initialized",
                extra={"provider": provider, "agent_id": self.agent_id},
            )
        except Exception as exc:
            logger.warning(
                "Failed to create request renderer, using fallback prompts: %s",
                exc,
                extra={"agent_id": self.agent_id},
            )

        # #352: when the asset source is the registry, boot refuses a registry that lacks
        # an asset this image ships — outside the try above, because a stale registry is
        # not a degraded renderer to fall back from (that fallback is the #1110 blindness),
        # it is the wrong deploy, and the agent must say so before it takes a task.
        if request_renderer is not None and config.prompts.asset_source_provider == "langfuse":
            await verify_registry_serves_shipped_assets(
                asset_source, role=self.role, provider="langfuse"
            )

        # Create telemetry (metrics + events). The selector is required by the schema (#1568),
        # so an unset backend never reaches this root.
        metrics, events = create_telemetry_provider(
            config.telemetry.backend, otlp_endpoint=config.telemetry.otlp_endpoint
        )

        # Create LLM observability (SIP-0061). LangFuse is its only provider and no config
        # field selects it, so the root names it — the artifact vault's shape (#1449).
        llm_observability = create_llm_observability_provider(
            "langfuse",
            config=config.langfuse,
            prompt_asset_provider=config.prompts.asset_source_provider,
        )

        # #301 (§6.4): through the factory, selector required. allowed_roots=None and
        # production_mode=False are the constructor defaults this root relied on when it
        # built the local adapter directly — there is no agent workspace-root
        # configuration today (schema.py's workspace_root is the sandbox's). Named, not
        # changed: tightening the roots is its own decision.
        filesystem = create_filesystem_provider(
            provider=config.tools.filesystem.provider, allowed_roots=None, production_mode=False
        )

        # SIP-0117 R5.6: where qa.run_remote_operation sends its operation. The selector is
        # required and has no default: `none` binds no port, said by the deploy, and the
        # handler then reports the operation as not executed. `runtime_api` queues it at the
        # runtime API under this agent's service identity. With no identity configured the
        # calls carry no token, as the heartbeats' do, and a runtime that authenticates
        # refuses them: that is raised where it happens, never read as "nothing to run".
        remote_execution = create_remote_execution(
            config.remote_execution.provider,
            base_url=config.runtime_api_url,
            token=self._service_token_provider(config),
            origin={"agent_id": self.agent_id},
            wait=timedelta(seconds=config.remote_execution.wait_seconds),
            max_attempts=config.remote_execution.max_attempts,
        )

        # Create RabbitMQ queue adapter. prefetch_count=1 (#323): the broker
        # hands this agent one unacked comms message at a time, matching the
        # old poll loop's one-at-a-time pickup.
        queue = create_queue_adapter(config.comms, prefetch_count=1)  # #301 (§6.2)
        self._queue = queue  # Store for use in _consume_tasks
        # #1977: a task's deliveries are bounded by its attempts, kept in Redis so a delivery
        # that kills this process is still counted.
        self._task_attempts = create_task_attempts(config.comms)
        self._delivery = config.comms.delivery

        # Conditionally wire A2A messaging (SIP-0085 P2-RC6)
        messaging = None
        if self._instance_config.get("a2a_messaging_enabled", False):
            try:
                from adapters.comms.a2a_server import (
                    AgentCardConfig,
                    build_agent_card,
                )
                from adapters.comms.chat_executor import ChatAgentExecutor

                # 1. Build PortsBundle without messaging
                ports_without_messaging = PortsBundle(
                    llm=llm,
                    prompt_service=prompt_service,
                    queue=queue,
                    metrics=metrics,
                    events=events,
                    filesystem=filesystem,
                    llm_observability=llm_observability,
                    request_renderer=request_renderer,
                    messaging=None,
                )

                # 2. Create executor with the bundle
                chat_executor = ChatAgentExecutor(
                    ports=ports_without_messaging,
                    role_id=self.role,
                )

                # 3. Build agent card and create server adapter
                a2a_port = self._instance_config.get("a2a_port", 8080)
                card_config = AgentCardConfig(
                    agent_id=self.agent_id,
                    display_name=self._display_name,
                    description=self._description,
                    version=SQUADOPS_VERSION,
                    port=a2a_port,
                )
                agent_card = build_agent_card(card_config)
                messaging = create_a2a_server(  # #301 (§6.3)
                    config.comms, agent_card=agent_card, executor=chat_executor, port=a2a_port
                )

                logger.info(
                    "A2A messaging wired",
                    extra={
                        "agent_id": self.agent_id,
                        "a2a_port": a2a_port,
                    },
                )
            except Exception as exc:
                logger.warning(
                    "Failed to wire A2A messaging: %s",
                    exc,
                    extra={"agent_id": self.agent_id},
                )

        return {
            "llm": llm,
            "prompt_service": prompt_service,
            "queue": queue,
            "metrics": metrics,
            "events": events,
            "filesystem": filesystem,
            "llm_observability": llm_observability,
            "request_renderer": request_renderer,
            "messaging": messaging,
            "remote_execution": remote_execution,
        }

    async def _consume_tasks(self) -> None:
        """Consume comms messages via a persistent push consumer (#323).

        Registers a single long-lived ``subscribe()`` consumer on the agent's
        comms queue — the broker delivers each message the moment it arrives,
        with no per-poll ``basic.consume``/``basic.cancel`` churn — then parks
        until shutdown is requested.
        """
        # Queue name for this agent's communications
        comms_queue = f"{self.agent_id}_comms"
        replies_queue = f"{self.agent_id}_replies"

        logger.info(
            "Starting task consumer",
            extra={"agent_id": self.agent_id, "role": self.role, "queue": comms_queue},
        )

        subscriptions: list[SubscriptionHandle] = []
        try:
            # SIP-0094 (D9): declare this agent's reply queue before the orchestrator
            # ever addresses it. The agent only publishes to `{agent_id}_replies`
            # (never consumes from it), so the lazy declaration that covers the comms
            # queue won't create it. Idempotent — safe to call on every boot.
            await self._queue.ensure_queue(replies_queue)

            # The subscription layer owns the ack: a delivery is acked when
            # _process_comms_message returns, and handed back for redelivery when it raises (#1977:
            # a task's own attempt count bounds that). subscribe() re-establishes the consumer
            # itself if the channel drops.
            subscription = await self._queue.subscribe(
                comms_queue,
                on_message=self._process_comms_message,
                ack_policy=AckPolicy.REDELIVER_ON_FAILURE,
            )
            subscriptions.append(subscription)
            # #1648: the control queue, consumed beside the comms queue — a cancel notice must
            # reach this agent while its comms consumer is busy with the task it cancels.
            control = await self._queue.subscribe(
                control_queue(self.agent_id),
                on_message=self._process_control_message,
                ack_policy=AckPolicy.ACK_ALWAYS,
            )
            subscriptions.append(control)
            # #3786: the agent reports itself from here on, where a task reaches it.
            watch = readiness.QueueWatch(self._queue, subscription)  # type: ignore[arg-type]  # start() set it
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop(watch))

            await self._shutdown_event.wait()
        finally:
            # Cancel the consumers before closing the connection, so a subscription's
            # resubscribe loop can't race the teardown. This runs for a start that fails here
            # too (#3787): the client goes on reconnecting until it is closed, and it takes no
            # cancellation meanwhile, so the process wouldn't end.
            for opened in reversed(subscriptions):
                await opened.cancel()
            if self._queue:
                await self._queue.close()

        logger.info("Task consumer stopped")

    @property
    def _cancelled_runs(self) -> CancelledRuns:
        # Lazily, so a runner built without __init__ (the tests' fixtures) still has one.
        state = self.__dict__.get("_cancelled_runs_state")
        if state is None:
            state = self.__dict__["_cancelled_runs_state"] = CancelledRuns()
        return state

    @property
    def _finished_tasks(self) -> FinishedTasks:
        # Lazily, as ``_cancelled_runs``: a runner built without __init__ still has one.
        state = self.__dict__.get("_finished_tasks_state")
        if state is None:
            state = self.__dict__["_finished_tasks_state"] = FinishedTasks()
        return state

    async def _process_control_message(self, message: QueueMessage) -> None:
        """A cancel notice for runs this agent may hold (#1648). Never raises, like the comms
        callback: a malformed control message is logged and acked."""
        import json
        import time

        try:
            run_ids = cancelled_run_ids(json.loads(message.payload))
        except (ValueError, TypeError):
            logger.warning("control: malformed message dropped", extra={"agent_id": self.agent_id})
            return
        if not run_ids:
            return
        stopped = self._cancelled_runs.add(run_ids, time.monotonic())
        logger.info(
            "run_cancelled notice: runs=%s%s (#1648)",
            ",".join(sorted(run_ids)),
            f" — stopping the running task of {stopped}" if stopped else "",
            extra={"agent_id": self.agent_id},
        )

    async def _process_comms_message(self, message: QueueMessage) -> None:
        """Route one comms delivery to its action handler.

        Callback for the persistent ``subscribe()`` consumer (#323), subscribed with
        ``REDELIVER_ON_FAILURE`` (#1977): returning acks the delivery, raising hands it back for
        redelivery. Only a dispatched task raises, from :meth:`_deliver_task`, and its attempt
        count bounds the redeliveries. Anything else is logged and swallowed, so a chat delivery
        or an unreadable one is acked as before: neither has a task's budget to bound it.
        """
        import json

        try:
            payload = json.loads(message.payload)
            action = payload.get("action", "")
            metadata = payload.get("metadata", {})
        except Exception as e:
            logger.error(
                f"Unreadable comms delivery, acked: {e}",
                extra={"agent_id": self.agent_id, "message_id": message.message_id},
            )
            return

        logger.info(
            "Received message",
            extra={
                "agent_id": self.agent_id,
                "action": action,
                "message_id": message.message_id,
            },
        )
        if action == "comms.task":
            await self._deliver_task(message, payload, metadata)
            return
        try:
            if action == "comms.chat":
                await self._handle_chat_message(payload, metadata)
            else:
                logger.warning(
                    f"Unknown action: {action}",
                    extra={"agent_id": self.agent_id},
                )
        except Exception as e:
            logger.error(
                f"Failed to process message: {e}",
                extra={"agent_id": self.agent_id, "message_id": message.message_id},
            )

    async def _deliver_task(self, message: QueueMessage, payload: dict, metadata: dict) -> None:
        """Run one delivery of a dispatched task, within its attempts (#1977).

        SIP-Agent-Comms-Delivery-Guarantees §5.1, §5.3 and §5.3a, as amended 2026-10-14. The
        broker counts no redelivery of a classic queue, neither a raising handler's requeue nor
        a dying agent's, so the count is this agent's, kept in Redis. **It is kept per send**
        (§5.3c, #2333): the runtime sends a task again under its own id for a fresh execution,
        and that send is new work, never a redelivery of the last one.
        - **Completed already:** its reply was published and the ack was lost. It's acked as a
          duplicate and never run again (§5.3).
        - **Past its attempts:** it's quarantined to the dead-letter queue and failed with a typed
          result, so the cycle's correction budget decides any retry (§5.3a's rule, now at the
          end of the budget). The attempt is counted before the handler runs, so a delivery that
          kills this process is counted too (#1626: 37 restarts on one delivery).
        - **Otherwise** it runs. A raise propagates, and the subscription hands it back.

        **A record that can't be read** (Redis unreachable) brings back §5.3a's interim rule: a
        redelivered task is failed unrun, so losing Redis never reopens the crash loop. Its record
        is asked for through a restart of Redis first (``_ran_already``).
        """
        envelope_data = payload.get("payload") or {}
        task_id = str(envelope_data.get("task_id") or "")
        if not task_id:
            # Nothing to count its attempts under, so it can't be bounded: quarantined now.
            await self._quarantine(payload, "the envelope carries no task id")
            await self._fail_task_unrun(
                payload, metadata, "the envelope carries no task id, so it was not run"
            )
            return

        key = delivery_key(task_id, envelope_data.get("metadata"))

        # As ``_cancelled_runs``: a runner built without __init__ has no record, and is treated as
        # one whose record can't be read.
        attempts = getattr(self, "_task_attempts", None)
        delivery = getattr(self, "_delivery", None)
        try:
            if attempts is None or delivery is None:
                raise RuntimeError("no delivery record is configured")
            if await _ran_already(attempts, key, message.attributes.get("redelivered")):
                logger.warning(
                    "duplicate_of_completed_task: task=%s delivery=%s — its reply was published "
                    "and its ack lost, so this redelivery is acked and not run again (#1977, §5.3)",
                    task_id,
                    key,
                    extra={"agent_id": self.agent_id, "task_id": task_id},
                )
                return
            attempt = await attempts.begin_attempt(key)
        except Exception:
            logger.exception(
                "task_attempts_unreadable: task=%s — §5.3a's rule stands in: a redelivered task is "
                "failed unrun",
                task_id,
                extra={"agent_id": self.agent_id, "task_id": task_id},
            )
            if message.attributes.get("redelivered"):
                await self._fail_task_unrun(payload, metadata, _REDELIVERED_UNRECORDED)
            else:
                await self._handle_task_envelope(payload, metadata)
            return

        if attempt > delivery.max_attempts:
            ran = attempt - 1
            await self._quarantine(payload, f"{ran} deliveries ran and none completed")
            await self._fail_task_unrun(
                payload,
                metadata,
                f"{ran} deliveries of this task ran and none completed (each died or raised before "
                f"its reply), so it was quarantined to {delivery.dead_letter_queue} and not run "
                "again; the correction budget governs any retry (#1977)",
            )
            return
        await self._handle_task_envelope(payload, metadata)

    async def _quarantine(self, payload: dict, reason: str) -> None:
        """Put a delivery that will not be run on the dead-letter queue, with why (#1977). A
        failure to publish it is logged: the typed result that follows still reaches the cycle."""
        import json

        envelope_data = payload.get("payload") or {}
        delivery = getattr(self, "_delivery", None)
        queue = delivery.dead_letter_queue if delivery else "comms.dlq"
        record = {
            "agent_id": self.agent_id,
            "task_id": envelope_data.get("task_id"),
            "task_type": envelope_data.get("task_type"),
            "reason": reason,
            "delivery": payload,
        }
        try:
            if self._queue is None:
                raise RuntimeError("no queue to quarantine on")
            await self._queue.publish(queue, json.dumps(record))
            logger.error(
                "task_quarantined: task=%s queue=%s — %s",
                record["task_id"],
                queue,
                reason,
                extra={"agent_id": self.agent_id, "task_id": record["task_id"]},
            )
        except Exception:
            logger.exception("task_quarantine_failed: task=%s — %s", record["task_id"], reason)

    async def _mark_completed(self, envelope: TaskEnvelope) -> None:
        """Record that this send of ``envelope``'s task has its reply published (§5.3, §5.3c). A
        failure is logged: the worst it costs is one duplicate run of a task whose ack is also
        lost."""
        attempts = getattr(self, "_task_attempts", None)
        if attempts is None:
            return
        try:
            await attempts.mark_completed(delivery_key(envelope.task_id, envelope.metadata))
        except Exception:
            logger.exception(
                "task_completion_unrecorded: task=%s",
                envelope.task_id,
                extra={"agent_id": self.agent_id},
            )

    def _build_system_prompt(self) -> str:
        """Build system prompt using PromptService for role-specific identity.

        Returns:
            Assembled system prompt with role-specific context

        Raises:
            ValueError: If PromptService is not available or returns invalid prompt
        """
        if not hasattr(self, "_prompt_service") or not self._prompt_service:
            raise ValueError(
                f"PromptService not initialized for agent '{self.agent_id}'. "
                "Cannot build system prompt without proper configuration."
            )

        assembled = self._prompt_service.get_system_prompt(self.role)
        if not assembled or not assembled.content:
            raise ValueError(
                f"No system prompt configured for role '{self.role}'. "
                f"Ensure prompt fragments exist in prompts/fragments/roles/{self.role}/"
            )

        # Add agent-specific context
        agent_context = f"\n\nYou are {self._display_name} (agent ID: {self.agent_id})."
        if self._description:
            agent_context += f"\nRole: {self._description}"

        return assembled.content + agent_context

    async def _handle_chat_message(self, payload: dict, metadata: dict) -> None:
        """Handle incoming chat message from console.

        Args:
            payload: Message payload containing action and message data
            metadata: Message metadata including response_queue and correlation_id
        """
        import json

        message_data = payload.get("payload", {})
        user_message = message_data.get("message", "")
        session_id = message_data.get("session_id", "")
        response_queue = metadata.get("response_queue", "console_responses")
        correlation_id = metadata.get("correlation_id", session_id)

        logger.info(
            f"Processing chat message: {user_message[:50]}...",
            extra={"agent_id": self.agent_id, "session_id": session_id},
        )

        try:
            # Generate response using the LLM
            if self.system and self.system.ports.llm:
                import time

                # Get role-specific system prompt from PromptService
                system_prompt = self._build_system_prompt()

                # Build full prompt with role context and user message
                full_prompt = f"{system_prompt}\n\nUser: {user_message}\n\nAssistant:"

                # Generate response via LLMRequest
                request = LLMRequest(prompt=full_prompt)
                t0 = time.monotonic()
                response = await self.system.ports.llm.generate(request)
                latency_ms = (time.monotonic() - t0) * 1000
                response_text = response.text if hasattr(response, "text") else str(response)

                # Record generation in LangFuse (SIP-0061)
                llm_obs = self.system.ports.llm_observability
                if llm_obs is not None:
                    ctx = CorrelationContext(
                        cycle_id=f"chat-{session_id or correlation_id}",
                        task_id=f"chat-{correlation_id}",
                        agent_id=self.agent_id,
                        agent_role=self.role,
                    )
                    record = build_generation_record(
                        model=self.system.ports.llm.default_model,
                        prompt_text=full_prompt,
                        response_text=response_text,
                        latency_ms=latency_ms,
                        usage=response,
                    )
                    layers = PromptLayerMetadata(
                        prompt_layer_set_id=f"{self.role}-chat",
                        layers=(
                            PromptLayer(layer_type="system", layer_id=f"{self.role}-system"),
                            PromptLayer(layer_type="user", layer_id="console-chat"),
                        ),
                    )
                    # Open trace → task span → generation → close
                    llm_obs.start_cycle_trace(ctx)
                    llm_obs.start_task_span(ctx)
                    llm_obs.record_generation(ctx, record, layers)
                    llm_obs.end_task_span(ctx)
                    llm_obs.end_cycle_trace(ctx)
                    llm_obs.flush()
            else:
                response_text = f"Hello! I'm {self._display_name}. My system is still initializing."

            # Build response message in the format expected by health-check
            from datetime import datetime

            response_message = {
                "action": "comms.chat.response",
                "metadata": {
                    "correlation_id": correlation_id,
                },
                "payload": {
                    "status": "ok",
                    "result": {
                        "response_text": response_text,
                        "agent_name": self.agent_id,
                        "timestamp": datetime.utcnow().isoformat(),
                        "status": "available",
                    },
                },
            }

            # Send response to the response queue
            await self._queue.publish(response_queue, json.dumps(response_message))

            logger.info(
                f"Sent chat response to {response_queue}",
                extra={"agent_id": self.agent_id, "session_id": session_id},
            )

        except Exception as e:
            logger.error(
                f"Failed to handle chat message: {e}",
                extra={"agent_id": self.agent_id, "session_id": session_id},
            )

    async def _fail_task_unrun(self, payload: dict, metadata: dict, error: str) -> None:
        """Answer a task that will not be run with a typed FAILED result, so the cycle hears a
        failed round with its reason, never silence (SIP §5.3a, #1626, #1977).

        Every rule that consumes a handler RESULT (the correction budget, the #1221 deadlock
        rule) is starved by a delivery that produces none. Scope is task dispatch only;
        `comms.chat` is untouched. The subscription acks the delivery when this returns.
        """
        import json

        # Read the fields straight from the envelope dict rather than constructing a
        # TaskEnvelope: a delivery is failed here exactly when it can't be trusted to run, so
        # this must not depend on the envelope being well-formed enough to build. A failure
        # that throws leaves the cycle with silence, which is what it exists to prevent.
        envelope_data = payload.get("payload", {}) or {}
        task_id = str(envelope_data.get("task_id") or "unknown")
        task_type = str(envelope_data.get("task_type") or "unknown")
        correlation_id = envelope_data.get("correlation_id") or metadata.get("correlation_id")
        reply_queue = metadata.get("reply_queue")

        logger.error(
            "task_failed_unrun: task=%s type=%s — %s",
            task_id,
            task_type,
            error,
            extra={"agent_id": self.agent_id, "task_id": task_id, "task_type": task_type},
        )

        result = TaskResult(task_id=task_id, status=TaskResultStatus.FAILED, error=error)
        if reply_queue:
            await self._queue.publish(
                reply_queue,
                json.dumps(
                    {
                        "action": "comms.task.result",
                        "metadata": _reply_metadata(correlation_id, envelope_data.get("metadata")),
                        "payload": result.to_dict(),
                    }
                ),
            )
        else:
            logger.warning(
                "No reply_queue in metadata, the failed result dropped",
                extra={"task_id": task_id},
            )

    async def _handle_task_envelope(self, payload: dict, metadata: dict) -> None:
        """Handle incoming task envelope from cycle executor.

        Deserializes the TaskEnvelope, submits to local orchestrator,
        and publishes TaskResult to the reply queue.

        Wraps execution with LangFuse lifecycle (SIP-0061 Option B):
        each agent opens a trace+task span keyed by the shared trace_id
        so all 5 agents' spans merge into one LangFuse trace.
        """
        import json

        envelope_data = payload.get("payload", {})
        reply_queue = metadata.get("reply_queue")

        envelope = TaskEnvelope.from_dict(envelope_data)

        logger.info(
            "Processing task envelope",
            extra={
                "agent_id": self.agent_id,
                "task_id": envelope.task_id,
                "task_type": envelope.task_type,
            },
        )

        # #1648: a task of a run already cancelled is dropped before it runs. Acked (the
        # subscription acks after this returns), never replied to: nothing awaits it.

        run_id = (envelope.metadata or {}).get(RUN_ID_METADATA_KEY)
        if self._cancelled_runs.is_cancelled(run_id):
            logger.info(
                "task_skipped: run cancelled task=%s run=%s — dropped before it ran (#1648)",
                envelope.task_id,
                run_id,
                extra={"agent_id": self.agent_id},
            )
            return

        # #1929: a restarted runtime's re-attach asks again for the task it was waiting on. A
        # task finished here for an earlier boot is answered with the reply it sent, not run twice.
        boot = (envelope.metadata or {}).get(DISPATCH_BOOT_METADATA_KEY)
        replay = self._finished_tasks.replay_for(envelope.task_id, boot)
        if replay is not None:
            logger.warning(
                "task_reply_replayed: task=%s — finished here for an earlier runtime boot; a "
                "restarted runtime asked again, so it is answered with the reply sent, not run "
                "twice (#1929)",
                envelope.task_id,
                extra={"agent_id": self.agent_id, "task_id": envelope.task_id},
            )
            if reply_queue:
                # #2932: the earlier boot's reply answers this send, so it carries this send's id.
                await self._queue.publish(reply_queue, _answering(replay, envelope.metadata))
            await self._mark_completed(envelope)
            return

        # Build correlation context for LLM-observability tracing and
        # task-scoped log forwarding (SIP-0087).

        ctx = CorrelationContext.from_envelope(
            envelope,
            agent_id=self.agent_id,
            agent_role=self.role,
        )
        llm_obs = self.system.ports.llm_observability if self.system else None

        if llm_obs:
            llm_obs.start_cycle_trace(ctx)
            llm_obs.start_task_span(ctx)

        # SIP-0087 B1: scope the contextvar so handler logs emitted during
        # submit_task carry flow_run_id / task_run_id. The active log
        # forwarder reads these from the contextvar; when no forwarder is
        # configured the IDs are inert. Envelope fields default to "" when
        # the runtime-api executor has no run IDs to attach.
        flow_run_id = envelope.flow_run_id or None
        task_run_id = envelope.task_run_id or None

        skipped = False
        try:
            if not self.system:
                raise RuntimeError("AgentRunner.system not initialized")
            orchestrator = self.system.orchestrator
            bound = declared_task_bound(envelope)
            # #2495: and the task each LLM call serves, which a scripted answer is keyed by.
            with (
                use_correlation_context(ctx),
                use_llm_call_scope(LLMCallScope.from_envelope(envelope)),
            ):
                # #1648: run as the current task, so a cancel notice for its run stops it here.
                if flow_run_id is not None or task_run_id is not None:
                    with use_run_ids(flow_run_id=flow_run_id, task_run_id=task_run_id):
                        result = await self._cancelled_runs.run(
                            run_id, orchestrator.submit_task(envelope, timeout_seconds=bound)
                        )
                else:
                    result = await self._cancelled_runs.run(
                        run_id, orchestrator.submit_task(envelope, timeout_seconds=bound)
                    )
        except _RunCancelledSkip:
            skipped = True
            logger.info(
                "task_skipped: run cancelled task=%s run=%s — stopped mid-task (#1648)",
                envelope.task_id,
                run_id,
                extra={"agent_id": self.agent_id},
            )
        except Exception as e:
            logger.error(f"Task execution failed: {e}", extra={"task_id": envelope.task_id})
            result = TaskResult(
                task_id=envelope.task_id,
                status=TaskResultStatus.FAILED,
                error=str(e),
                # SIP-0108 §4.1: a handler timeout carries the calls it made before it ran out.
                llm_usage=getattr(e, "llm_usage", None),
                # SIP-0110 §0.11: and the authoring it captured before it ran out (#2105).
                authoring_envelope=getattr(e, "authoring_envelope", None),
            )
        finally:
            if llm_obs:
                llm_obs.end_task_span(ctx)
                llm_obs.end_cycle_trace(ctx)
                llm_obs.flush()

        if skipped:
            return

        # Publish result to reply queue
        if reply_queue:
            response = {
                "action": "comms.task.result",
                "metadata": _reply_metadata(envelope.correlation_id, envelope.metadata),
                "payload": result.to_dict(),
            }
            reply = json.dumps(response)
            await self._queue.publish(reply_queue, reply)
            self._finished_tasks.record(envelope.task_id, reply, boot, result.outputs)
        else:
            logger.warning(
                "No reply_queue in metadata, result dropped",
                extra={"task_id": envelope.task_id},
            )
        # #1977, §5.3: only after the reply is out. A redelivery of this task from now on (its
        # ack lost) is answered as a duplicate, never run again.
        await self._mark_completed(envelope)

    async def _heartbeat_loop(self, watch: readiness.QueueWatch) -> None:
        """Send periodic heartbeats.

        Reports agent status to the health dashboard, ``watch``'s answer in it.
        """

        # Operational default (see the LOG_LEVEL note) — intentional tuning knob,
        # not masked required config (#333). Read where the health check ages the mark.
        heartbeat_interval = readiness.heartbeat_interval_seconds()

        while not self._shutdown_event.is_set():
            # #1691: the container's health check reads the mark. #3786: an agent makes one, and
            # says READY, only while it takes tasks. It says BLOCKED, which its readers see as
            # ``degraded``, once that has lasted longer than a reconnect.
            if await watch.takes_tasks():
                self._lifecycle_state = "READY"
                readiness.mark()
            elif watch.cut_off:
                self._lifecycle_state = "BLOCKED"
            try:
                await self._send_heartbeat()
            except Exception as e:
                logger.warning(
                    "Failed to send heartbeat",
                    extra={"error": str(e), "agent_id": self.agent_id},
                )

            try:
                await asyncio.wait_for(
                    self._shutdown_event.wait(),
                    timeout=heartbeat_interval,
                )
                break  # Shutdown requested
            except TimeoutError:
                pass  # Continue loop

    def _bound_remote_execution(self) -> str | None:
        """The remote-execution provider this process's own port binds, as its configuration
        names it (#3235). ``None`` before the configuration is loaded."""
        config = getattr(self, "_config", None)
        return config.remote_execution.provider if config is not None else None

    async def _llm_report(self) -> dict[str, Any] | None:
        """What this process's own LLM port binds and lists, as the heartbeat reports it
        (#3261). ``None`` before the configuration is loaded.

        A listing is asked of the port at most every :data:`LLM_LISTING_EVERY_S`, and a failed
        one is asked again at the next heartbeat. It is bounded by
        :data:`LLM_LISTING_TIMEOUT_S`, so an engine that doesn't answer never holds the
        heartbeat past it."""
        config = getattr(self, "_config", None)
        if config is None:
            return None
        port = getattr(self, "_llm_port", None)
        now = asyncio.get_running_loop().time()
        listed = getattr(self, "_llm_listing", None)
        if port is not None and (listed is None or now - listed[0] >= LLM_LISTING_EVERY_S):
            models, error = await _listed_models(port)
            listed = (now, models, error)
            self._llm_listing = listed if models is not None else None
        models, error = (
            (listed[1], listed[2]) if listed else (None, "the agent's LLM port isn't bound yet")
        )
        return {
            "provider": config.llm.provider,
            "endpoint": _endpoint(config.llm.url),
            "models": models,
            "listing_error": error,
        }

    async def _send_heartbeat(self) -> None:
        """Send a single heartbeat."""
        if not self._heartbeat_reporter:
            return

        await self._heartbeat_reporter.send_status(
            agent_id=self.agent_id,
            lifecycle_state=self._lifecycle_state,
            version=SQUADOPS_VERSION,
            # #1720: the version names the release; the revision names the code the agent runs.
            revision=resolve_git_sha(),
            # #3235: the provider this process's own remote-execution port binds, from the same
            # configuration that binds it. A cycle whose work needs a worker is refused at
            # creation when the agent that would ask for it says ``none``.
            remote_execution=self._bound_remote_execution(),
            # #3261: the LLM this process's own port binds and the models it lists. A cycle's
            # creation checks each agent's model against this, not against the runtime's port.
            llm=await self._llm_report(),
        )
        logger.debug(
            "Heartbeat sent", extra={"agent_id": self.agent_id, "state": self._lifecycle_state}
        )


#: How often the heartbeat asks the agent's LLM port for its models (#3261): soon enough that
#: an engine switch the agent wasn't recreated for is read within minutes.
LLM_LISTING_EVERY_S = 120.0
#: The longest a listing may hold a heartbeat.
LLM_LISTING_TIMEOUT_S = 5.0


async def _listed_models(port: Any) -> tuple[list[str] | None, str | None]:
    """The model names ``port`` lists, or ``None`` and why it couldn't (#3261)."""
    try:
        if not port.supports(LLMCapability.MODEL_LISTING):
            return None, "its provider lists no models"
        raw = await asyncio.wait_for(port.list_available_models(), LLM_LISTING_TIMEOUT_S)
    except TimeoutError:
        return None, f"the listing didn't answer within {LLM_LISTING_TIMEOUT_S:g}s"
    except Exception as exc:  # noqa: BLE001 — an unreachable engine is what the report says
        return None, f"{type(exc).__name__}: {exc}"[:300]
    return sorted({m.name for m in raw if m.name}), None


def _endpoint(url: str | None) -> str | None:
    """``url`` without its credentials, query or fragment: where the port sends its calls."""
    if not url:
        return None
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{parts.path}" if parts.scheme else url.split("?")[0]


def setup_signal_handlers(runner: AgentRunner) -> None:
    """Setup signal handlers for graceful shutdown."""
    loop = asyncio.get_event_loop()
    # The loop holds a task by a weak reference alone: one nobody keeps can go before it ends.
    stopping: set[asyncio.Task] = set()

    def handle_signal(sig):
        logger.info(f"Received signal {sig.name}, initiating shutdown")
        task = loop.create_task(runner.stop())
        stopping.add(task)
        task.add_done_callback(stopping.discard)

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: handle_signal(s))


def _reply_metadata(correlation_id: Any, envelope_metadata: Any) -> dict[str, Any]:
    """A reply's metadata: its correlation, and the send it answers, echoed from the envelope
    (#2932). The runtime's reply router resolves a waiter only for the send it registered."""
    metadata: dict[str, Any] = {"correlation_id": correlation_id}
    dispatch = (
        (envelope_metadata or {}).get(DISPATCH_ID_METADATA_KEY)
        if isinstance(envelope_metadata, dict)
        else None
    )
    if dispatch:
        metadata[DISPATCH_ID_METADATA_KEY] = dispatch
    return metadata


def _answering(reply: str, envelope_metadata: Any) -> str:
    """``reply``, a recorded reply message, restamped as the answer to this send (#2932, #1929)."""
    import json

    message = json.loads(reply)
    message["metadata"] = {
        **(message.get("metadata") or {}),
        **_reply_metadata((message.get("metadata") or {}).get("correlation_id"), envelope_metadata),
    }
    return json.dumps(message)


def _resolve_role() -> str | None:
    """Resolve the agent's own role — what this agent IS — for bootstrap.

    Role selection happens before the config loader runs, so it is read from the
    env (``SQUADOPS_AGENT_ROLE`` — a bootstrap selector, deliberately *not* the
    ``SQUADOPS__*`` nested-config convention). When unset it is resolved from the
    authoritative roster (``instances.yaml``) by agent id — **never fabricated**
    from the id string. The former hardcoded ``{id: role}`` map duplicated the
    roster, and its ``id.split("-")[0]`` fallback could mislabel an agent: the same
    identity-masking class as the fabricated-id default (#333).

    This is the identity the system prompt, the telemetry role and the prompt layers
    read. What the process SERVES is :func:`_resolve_served_roles` — a different
    question, and for a generalist agent a different answer.
    """
    role = os.getenv("SQUADOPS_AGENT_ROLE")
    if role:
        return role
    agent_id = os.getenv("SQUADOPS__AGENT__ID")
    instance = load_instance_config(agent_id) if agent_id else None
    return instance.get("role") if instance else None


def _resolve_served_roles(role: str) -> list[str]:
    """The step roles this process serves — which handlers it registers (SIP-0108 §10i item 2).

    The handler registry has always held several roles' handlers; only this resolution
    restricted a process to one, which is why a single agent could not serve the whole plan.
    The roster declares it per instance (``serves_roles``), the same vocabulary a squad
    profile's agent entry uses, so "which roles does this serve" reads the same on both sides.

    ``SQUADOPS_AGENT_SERVES_ROLES`` overrides it as a comma-separated list, the bootstrap
    selector beside ``SQUADOPS_AGENT_ROLE``.

    A roster entry that declares none falls back to the agent's own role, and says so in the
    log: the roster is data an operator edits, and a container that refused to boot over a
    missing list would take a whole deploy down for a field every current entry carries.
    """
    declared = os.getenv("SQUADOPS_AGENT_SERVES_ROLES")
    if declared:
        return [r.strip() for r in declared.split(",") if r.strip()]
    agent_id = os.getenv("SQUADOPS__AGENT__ID")
    instance = load_instance_config(agent_id) if agent_id else None
    roles = list(instance.get("serves_roles") or ()) if instance else []
    if roles:
        return roles
    logger.warning(
        "roster entry for %s declares no `serves_roles`; serving its own role %r only "
        "(SIP-0108 §10i item 2 — declare the list to serve more)",
        agent_id,
        role,
    )
    return [role]


async def main() -> int:
    """Main entry point."""
    role = _resolve_role()
    if not role:
        logger.error(
            "Agent role is not configured — set SQUADOPS_AGENT_ROLE, or ensure the "
            "agent's instances.yaml entry declares a role. Identity is never "
            "fabricated from the id string (#333)."
        )
        return 1

    logger.info(f"Starting agent with role: {role}")

    served = _resolve_served_roles(role)
    if served != [role]:
        logger.info("Agent %s serves roles: %s", role, ", ".join(served))
    runner = AgentRunner(role=role, served_roles=served)
    setup_signal_handlers(runner)

    try:
        await runner.start()
        return 0
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
        await runner.stop()
        return 0
    except Exception as e:
        logger.exception(f"Agent failed: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
