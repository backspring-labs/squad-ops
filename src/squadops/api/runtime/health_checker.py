"""
Platform health checker — extracted from legacy health_app.py.

Provides infrastructure health probes and agent status management
for the runtime-api service. All external HTTP probes use httpx.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import asyncpg
import httpx
import yaml

from squadops.api.runtime.agent_labels import get_role_label
from squadops.api.runtime.host_reading import read_host
from squadops.capabilities.tool_checks import AgentRemoteExecution
from squadops.cycles.agent_llm import AgentLLMReport
from squadops.cycles.deploy_record import revision_matches_deploy
from squadops.ports.cycles.deploy_registry import DeployRegistryPort
from squadops.ports.runtime.activity import RuntimeActivityPort
from squadops.ports.runtime.state import RuntimeStatePort
from squadops.runtime.lifecycle_status import runtime_status_from_lifecycle

logger = logging.getLogger(__name__)


#: The management API listens beside AMQP on 15672 (amqps → 5671 has the same
#: management port; TLS on the management side is the operator's proxy, not ours).
_RABBITMQ_MANAGEMENT_PORT = 15672


def management_api_for(rmq_url: str) -> tuple[str, tuple[str, str] | None] | None:
    """The management-API overview URL and credentials for an AMQP URL, or None when the
    URL names no host (#574).

    ``urllib.parse`` owns the userinfo/host/vhost split that the former
    ``replace("amqp://", "").split("@")`` got wrong on a vhost path, an ``@`` inside the
    password, and an ``amqps://`` scheme; the credentials come back percent-decoded.
    """
    parsed = urlparse(rmq_url)
    if not parsed.hostname:
        return None
    auth = (
        (unquote(parsed.username or ""), unquote(parsed.password or ""))
        if parsed.username is not None
        else None
    )
    return f"http://{parsed.hostname}:{_RABBITMQ_MANAGEMENT_PORT}/api/overview", auth


class HealthChecker:
    """Runs health checks against platform infrastructure and manages agent status."""

    def __init__(
        self,
        *,
        pg_pool: asyncpg.Pool,
        redis_client: Any | None = None,
        config: Any,
        runtime_state: RuntimeStatePort | None = None,
        activity: RuntimeActivityPort | None = None,
        deploy_registry: DeployRegistryPort,
    ) -> None:
        self.pg_pool = pg_pool
        # #1720: what the deploy recorded, beside what each agent reports on its heartbeat.
        self._deploy_registry = deploy_registry
        self.redis_client = redis_client
        self._config = config
        self._runtime_state = runtime_state
        self._activity = activity
        self._instances_cache: dict[str, dict[str, Any]] | None = None
        self._instances_cache_mtime: float | None = None
        self._reconciliation_running = True
        self._http_client: httpx.AsyncClient | None = None

    async def init_connections(self) -> None:
        """Create shared HTTP client for health probes."""
        self._http_client = httpx.AsyncClient(timeout=5.0)

    async def close(self) -> None:
        """Close resources."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    @property
    def _client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=5.0)
        return self._http_client

    # ── Instances YAML ──────────────────────────────────────────────────

    def _load_instances(self) -> dict[str, dict[str, Any]]:
        """Load agent instances from instances.yaml with file-mtime caching."""
        try:
            instances_path = Path(self._config.agent.instances_file)
            if not instances_path.exists():
                logger.warning("Instances file not found: %s, using defaults", instances_path)
                return self._get_default_instances()

            current_mtime = instances_path.stat().st_mtime
            if self._instances_cache is not None and self._instances_cache_mtime == current_mtime:
                return self._instances_cache

            with open(instances_path) as f:
                data = yaml.safe_load(f)

            instances: dict[str, dict[str, Any]] = {}
            for instance in data.get("instances", []):
                if instance.get("enabled", False):
                    agent_id = instance.get("id")
                    if agent_id:
                        instances[agent_id] = {
                            "display_name": instance.get("display_name", agent_id.title()),
                            "role": instance.get("role", "unknown"),
                            "description": instance.get("description", ""),
                        }

            self._instances_cache = instances
            self._instances_cache_mtime = current_mtime
            logger.info("Loaded %d agent instances from %s", len(instances), instances_path)
            return instances
        except Exception as e:
            logger.error("Failed to load instances.yaml: %s, using defaults", e)
            return self._get_default_instances()

    def _get_instances_order(self) -> list[str]:
        """Return agent_ids in instances.yaml order."""
        try:
            instances_path = Path(self._config.agent.instances_file)
            if not instances_path.exists():
                return []
            with open(instances_path) as f:
                data = yaml.safe_load(f)
            return [
                inst["id"]
                for inst in data.get("instances", [])
                if inst.get("enabled", False) and inst.get("id")
            ]
        except Exception as e:
            logger.error("Failed to get instances order: %s", e)
            return []

    def _get_default_instances(self) -> dict[str, dict[str, Any]]:
        """Empty fallback — platform code has no hardcoded agent names."""
        return {}

    def _get_display_name(self, agent_id: str) -> str:
        instances = self._load_instances()
        info = instances.get(agent_id)
        return info["display_name"] if info else agent_id.title()

    # ── Network status derivation ───────────────────────────────────────

    def _heartbeat_is_fresh(self, last_heartbeat: datetime | None) -> bool:
        """Whether the last heartbeat is inside the timeout window.

        The one heartbeat-age verdict, feeding the reconciliation's offline mirror into
        ``agent_runtime_state`` and the lifecycle telemetry's UNKNOWN. It used to be
        ``_compute_network_status`` and to be stored as ``network_status`` on
        ``agent_status`` — a second health vocabulary beside ``runtime_status``, which
        #305 retired: health is ``runtime_status`` (``docs/agent-runtime-status-model.md``).
        """
        if last_heartbeat is None:
            return False
        timeout = self._config.agent.heartbeat_timeout_window
        return (datetime.utcnow() - last_heartbeat).total_seconds() <= timeout

    # ── Agent status from DB ────────────────────────────────────────────

    async def deployed_revisions(self) -> dict[str, str | None] | None:
        """Each service's revision as the latest deploy recorded it (#1720), or ``None`` when no
        deploy has been recorded. An agent's compose service is named for its agent id."""
        record = await self._deploy_registry.latest()
        return None if record is None else {s.service: s.revision for s in record.services}

    async def get_agent_status(self) -> list[dict[str, Any]]:
        """Return agent status list, merging DB rows with instances.yaml metadata."""
        try:
            deployed = await self.deployed_revisions()
            async with self.pg_pool.acquire() as conn:
                # LEFT JOIN the SIP-0089 runtime row so the list carries posture
                # (mode) and the canonical health signal (runtime_status). Both
                # are NULL for an agent with no runtime-state row yet (#230).
                rows = await conn.fetch(
                    "SELECT s.agent_id, s.lifecycle_state, s.version, s.revision, s.tps, "
                    "s.memory_count, s.last_heartbeat, s.current_task_id, "
                    "r.mode, r.runtime_status "
                    "FROM agent_status s "
                    "LEFT JOIN agent_runtime_state r ON r.agent_id = s.agent_id"
                )

            instances = self._load_instances()
            instances_order = self._get_instances_order()
            rows_by_id = {row["agent_id"]: row for row in rows}

            agents: list[dict[str, Any]] = []

            def _build_agent_dict(agent_id: str, row: Any) -> dict[str, Any]:
                if not self._heartbeat_is_fresh(row["last_heartbeat"]):
                    lifecycle_state = "UNKNOWN"
                else:
                    lifecycle_state = row["lifecycle_state"] or "UNKNOWN"
                info = instances.get(agent_id, {})
                role = info.get("role", "unknown")
                return {
                    "agent_id": agent_id,
                    "agent_name": info.get("display_name", agent_id.title()),
                    "role": role,
                    "role_label": get_role_label(role),
                    "lifecycle_state": lifecycle_state,
                    # SIP-0089 posture + canonical health (None when no runtime row)
                    "mode": row["mode"],
                    "runtime_status": row["runtime_status"],
                    "version": row["version"] or "0.0.0",
                    # #1720: None when the agent's build recorded no commit — never a guess.
                    "revision": row["revision"],
                    # #1720: what the latest deploy recorded for this agent's service, and
                    # whether the agent still runs it — False: changed since the record.
                    "deployed_revision": (deployed or {}).get(agent_id),
                    "revision_matches_deploy": revision_matches_deploy(
                        row["revision"], (deployed or {}).get(agent_id)
                    ),
                    "tps": row["tps"],
                    "memory_count": row["memory_count"] if row["memory_count"] is not None else 0,
                    "last_seen": (
                        row["last_heartbeat"].isoformat() + "Z" if row["last_heartbeat"] else None
                    ),
                    "current_task_id": row["current_task_id"],
                }

            for aid in instances_order:
                if aid in rows_by_id:
                    agents.append(_build_agent_dict(aid, rows_by_id[aid]))
            for aid in sorted(rows_by_id):
                if aid not in instances_order:
                    agents.append(_build_agent_dict(aid, rows_by_id[aid]))

            return agents
        except Exception as e:
            logger.error("Failed to get agent status: %s", e, exc_info=True)
            instances = self._load_instances()
            return [
                {
                    "agent_id": aid,
                    "agent_name": info["display_name"],
                    "role": info.get("role", "unknown"),
                    "role_label": get_role_label(info.get("role", "unknown")),
                    "lifecycle_state": "UNKNOWN",
                    "mode": None,
                    "runtime_status": None,
                    "version": "0.0.0",
                    "revision": None,
                    "deployed_revision": None,
                    "revision_matches_deploy": None,
                    "tps": 0,
                    "memory_count": 0,
                    "last_seen": None,
                    "current_task_id": None,
                }
                for aid, info in instances.items()
            ]

    async def update_agent_status_in_db(self, agent_status: dict[str, Any]) -> dict[str, Any]:
        """Upsert agent heartbeat row."""
        now = datetime.utcnow()
        async with self.pg_pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO agent_status
                (agent_id, lifecycle_state, last_heartbeat, current_task_id, version, tps, memory_count, updated_at, revision, remote_execution, llm)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb)
                ON CONFLICT (agent_id)
                DO UPDATE SET
                    lifecycle_state = $2, last_heartbeat = $3, current_task_id = $4,
                    version = $5, tps = $6, memory_count = $7, updated_at = $8, revision = $9,
                    remote_execution = $10, llm = $11::jsonb
                """,
                agent_status["agent_id"],
                agent_status["lifecycle_state"],
                now,
                agent_status.get("current_task_id"),
                agent_status.get("version"),
                agent_status.get("tps", 0),
                agent_status.get("memory_count", 0) or 0,
                now,
                agent_status.get("revision"),
                # #3235: what the agent says its own port binds. Replaced by every heartbeat, so
                # one that names none clears what an older build of the agent said.
                agent_status.get("remote_execution"),
                # #3261: what the agent's own LLM port binds and lists, replaced by every
                # heartbeat, as above. The pool's codec encodes it (``adapters.persistence.pool``):
                # a ``json.dumps`` here stored a JSON string, not an object.
                agent_status.get("llm") or None,
            )
        await self._update_runtime_state_heartbeat(
            agent_status["agent_id"], agent_status["lifecycle_state"]
        )
        return {"status": "updated", "agent_id": agent_status["agent_id"]}

    async def agent_remote_execution(self, agent_id: str) -> AgentRemoteExecution | None:
        """What the agent last said of its own remote-execution port, or ``None`` when it has
        sent no heartbeat (#3235). A cycle's creation reads it for the agent that runs a
        worker's tool: the runtime's own provider says nothing of an agent's port."""
        async with self.pg_pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT remote_execution, revision, last_heartbeat FROM agent_status "
                "WHERE agent_id = $1",
                agent_id,
            )
        if row is None or row["last_heartbeat"] is None:
            return None
        return AgentRemoteExecution(
            provider=row["remote_execution"],
            revision=row["revision"],
            reported_at=row["last_heartbeat"],
            fresh=self._heartbeat_is_fresh(row["last_heartbeat"]),
        )

    async def agent_llm(self, agent_id: str) -> AgentLLMReport | None:
        """What the agent last said of its own LLM port, or ``None`` when it has sent no
        heartbeat (#3261). A cycle's creation reads it for each agent its squad profile names:
        the runtime's own LLM port says nothing of an agent's."""
        async with self.pg_pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT llm, revision, last_heartbeat FROM agent_status WHERE agent_id = $1",
                agent_id,
            )
        if row is None or row["last_heartbeat"] is None:
            return None
        # The pool's codec decodes JSONB to a Python value. A row that isn't an object (one an
        # agent built before the report wrote as NULL) reads as an agent that hasn't said.
        said = row["llm"] if isinstance(row["llm"], dict) else {}
        models = said.get("models")
        return AgentLLMReport(
            provider=said.get("provider"),
            endpoint=said.get("endpoint"),
            models=tuple(str(m) for m in models) if isinstance(models, list) else None,
            listing_error=said.get("listing_error"),
            revision=row["revision"],
            reported_at=row["last_heartbeat"],
            fresh=self._heartbeat_is_fresh(row["last_heartbeat"]),
        )

    async def get_runtime_state(self, agent_id: str) -> dict[str, Any] | None:
        """Return the SIP-0089 AgentRuntimeState for an agent, or None.

        Pure read; never mutates. Returns a JSON-serialisable dict so the
        FastAPI route does not need to know about the dataclass.
        """
        if self._runtime_state is None:
            return None
        state = await self._runtime_state.get_state(agent_id)
        if state is None:
            return None
        activity = await self.get_current_activity(agent_id)
        return {
            "agent_id": state.agent_id,
            "mode": state.mode,
            "runtime_status": state.runtime_status,
            "focus": state.focus,
            # Read from the activities' own table (#3682). Nothing writes the state row's column
            # after its default, so an agent running a task read as idle.
            "current_runtime_activity_id": activity["runtime_activity_id"] if activity else None,
            "interruptibility": state.interruptibility,
            "last_heartbeat_at": (
                state.last_heartbeat_at.isoformat() if state.last_heartbeat_at else None
            ),
            "current_assignment_ref": state.current_assignment_ref,
        }

    async def get_current_activity(self, agent_id: str) -> dict[str, Any] | None:
        """Return the agent's current (active) RuntimeActivity as a dict, or None.

        Pure read (SIP-0089 §4.7); never mutates. Returns a JSON-serialisable dict
        so the FastAPI route stays dataclass-agnostic. `None` means either no
        activity port is wired or the agent has no active activity.
        """
        if self._activity is None:
            return None
        activity = await self._activity.get_current_activity(agent_id)
        if activity is None:
            return None
        return {
            "runtime_activity_id": activity.runtime_activity_id,
            "agent_id": activity.agent_id,
            "mode": activity.mode,
            "activity_type": activity.activity_type,
            "goal": activity.goal,
            "priority": activity.priority,
            "state": activity.state,
            "source_kind": activity.source_kind,
            "source_ref": activity.source_ref,
            "cycle_id": activity.cycle_id,
            "workload_id": activity.workload_id,
            "task_id": activity.task_id,
            "can_pause": activity.can_pause,
            "can_resume": activity.can_resume,
            "can_abort": activity.can_abort,
            "started_at": activity.started_at.isoformat() if activity.started_at else None,
            "paused_at": activity.paused_at.isoformat() if activity.paused_at else None,
            "ended_at": activity.ended_at.isoformat() if activity.ended_at else None,
        }

    async def _update_runtime_state_heartbeat(self, agent_id: str, lifecycle_state: str) -> None:
        """Mirror the heartbeat into agent_runtime_state (SIP-0089 §1.4).

        Failures are isolated — runtime-state writes must not break the
        existing agent_status heartbeat flow (D17 non-authoritative).

        #305 Part A: **always** ensures the runtime row so `runtime_status` is never
        None at the read surfaces. When lifecycle maps to a status we set it; when it
        doesn't, we still call `update_heartbeat` (the row is ensured, an existing
        status is kept via COALESCE, and a fresh row defaults to online) — we never
        skip, which previously left heartbeating agents row-less and forced the
        `network_status` fallback.
        """
        if self._runtime_state is None:
            return
        runtime_status = runtime_status_from_lifecycle(lifecycle_state)
        try:
            await self._runtime_state.update_heartbeat(agent_id, runtime_status=runtime_status)
        except Exception as exc:
            logger.warning(
                "runtime_state_heartbeat_failed",
                extra={"agent_id": agent_id, "error": str(exc)},
            )

    # ── Reconciliation loop ─────────────────────────────────────────────

    async def reconciliation_loop(self) -> None:
        """Periodic background task: mirror stale heartbeats into the runtime state."""
        interval = self._config.agent.reconciliation_interval
        while self._reconciliation_running:
            try:
                await asyncio.sleep(interval)
                await self._reconcile_once()
            except Exception as e:
                logger.error("Reconciliation loop error: %s", e, exc_info=True)
                await asyncio.sleep(10)

    async def _reconcile_once(self) -> None:
        """One reconciliation pass: an agent whose heartbeat has aged out has its
        lifecycle telemetry set to UNKNOWN and is mirrored offline into
        agent_runtime_state (SIP-0089 #159) so the coordinator's §11.3 offline guard
        sees it. Health itself is ``runtime_status``; nothing else is stored (#305)."""
        now = datetime.utcnow()
        offline_agents: list[str] = []

        async with self.pg_pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT agent_id, last_heartbeat, lifecycle_state FROM agent_status"
            )
            for row in rows:
                if self._heartbeat_is_fresh(row["last_heartbeat"]):
                    continue
                if row.get("lifecycle_state") != "UNKNOWN":
                    await conn.execute(
                        "UPDATE agent_status SET lifecycle_state=$1, updated_at=$2 WHERE agent_id=$3",
                        "UNKNOWN",
                        now,
                        row["agent_id"],
                    )
                offline_agents.append(row["agent_id"])

        # Mirror offline agents into runtime-state after releasing the read conn, so
        # the coordinator's §11.3 offline->duty rejection sees a crashed agent (#159).
        for agent_id in offline_agents:
            await self._mark_runtime_state_offline(agent_id)

    async def _mark_runtime_state_offline(self, agent_id: str) -> None:
        """Best-effort mirror of an offline transition into agent_runtime_state.

        Non-authoritative (D17): sets only runtime_status, never last_heartbeat_at
        or coordinator-owned fields. Failures are isolated like the heartbeat
        mirror — a runtime-state write must not break reconciliation.

        #305 Part A: ensures the row exists first (mark_offline never creates one),
        so a never-heartbeated / legacy agent is backfilled and the offline verdict
        actually lands — guaranteeing runtime_status is populated for every agent.
        """
        if self._runtime_state is None:
            return
        try:
            await self._runtime_state.ensure_state(agent_id)
            await self._runtime_state.mark_offline(agent_id)
        except Exception as exc:
            logger.warning(
                "runtime_state_offline_mirror_failed",
                extra={"agent_id": agent_id, "error": str(exc)},
            )

    # ── Infrastructure health probes ────────────────────────────────────

    async def check_rabbitmq(self) -> dict[str, Any]:
        """Check RabbitMQ via management API."""
        try:
            rmq_url = self._config.comms.rabbitmq.url
            version = "Unknown"
            notes = "API responding"
            mgmt = management_api_for(rmq_url)
            if mgmt is not None:
                mgmt_url, auth = mgmt
                # #574: httpx owns basic auth; the credentials arrive URL-decoded, so a
                # password with '@' or '%' in it is sent as the operator wrote it.
                resp = await self._client.get(mgmt_url, auth=auth)
                if resp.status_code == 200:
                    data = resp.json()
                    version = data.get("rabbitmq_version", "Unknown")
                    notes = "Management API responding"

            return {
                "component": "RabbitMQ",
                "type": "Message Broker",
                "status": "online",
                "version": version,
                "purpose": "Handles inter-agent communication",
                "notes": notes,
            }
        except Exception as e:
            return {
                "component": "RabbitMQ",
                "type": "Message Broker",
                "status": "offline",
                "version": "Unknown",
                "purpose": "Handles inter-agent communication",
                "notes": f"Error: {e}",
            }

    async def check_postgres(self) -> dict[str, Any]:
        try:
            async with self.pg_pool.acquire() as conn:
                version_result = await conn.fetchval("SELECT version()")
                count = await conn.fetchval("SELECT COUNT(*) FROM agent_status")
                version = "Unknown"
                if version_result:
                    m = re.search(r"PostgreSQL (\d+\.\d+)", version_result)
                    if m:
                        version = m.group(1)
            return {
                "component": "PostgreSQL",
                "type": "Relational DB",
                "status": "online",
                "version": version,
                "purpose": "Persistent data and logs",
                "notes": f"{count} agents registered",
            }
        except Exception as e:
            return {
                "component": "PostgreSQL",
                "type": "Relational DB",
                "status": "offline",
                "version": "Unknown",
                "purpose": "Persistent data and logs",
                "notes": f"Error: {e}",
            }

    async def check_redis(self) -> dict[str, Any]:
        try:
            if not self.redis_client:
                raise RuntimeError("Redis client not configured")
            await self.redis_client.ping()
            info = await self.redis_client.info()
            return {
                "component": "Redis",
                "type": "Cache & Pub/Sub",
                "status": "online",
                "version": info.get("redis_version", "Unknown"),
                "purpose": "Caching, state sync, pub/sub backbone",
                "notes": f"Memory used: {info.get('used_memory_human', 'Unknown')}",
            }
        except Exception as e:
            return {
                "component": "Redis",
                "type": "Cache & Pub/Sub",
                "status": "offline",
                "version": "Unknown",
                "purpose": "Caching, state sync, pub/sub backbone",
                "notes": f"Error: {e}",
            }

    async def check_prefect(self) -> dict[str, Any]:
        try:
            prefect = self._config.prefect
            # With the deploy's key (#3642): ``/health`` answers every caller, so it would read
            # online for a server that refuses everything this deploy sends it.
            resp = await self._client.get(
                f"{prefect.api_url}/version", headers=prefect.request_headers()
            )
            if resp.status_code == 200:
                return {
                    "component": "Prefect Server",
                    "type": "Orchestration Engine",
                    "status": "online",
                    "version": resp.text.strip('"'),
                    "purpose": "Task orchestration and state management",
                    "notes": "API responding",
                }
            if resp.status_code == 401:
                raise RuntimeError("Prefect refused this deploy's key (HTTP 401)")
            raise RuntimeError(f"HTTP {resp.status_code}")
        except Exception as e:
            return {
                "component": "Prefect Server",
                "type": "Orchestration Engine",
                "status": "offline",
                "version": "Unknown",
                "purpose": "Task orchestration and state management",
                "notes": f"Error: {e}",
            }

    async def read_host_resources(self) -> dict[str, float | None]:
        """The host's resources, from Prometheus (#2204): each ``None`` when unknown."""

        return await read_host(self._client, self._config.observability.prometheus.url)

    async def check_prometheus(self) -> dict[str, Any]:
        try:
            url = self._config.observability.prometheus.url
            resp = await self._client.get(f"{url}/-/healthy")
            if resp.status_code == 200:
                version = "Unknown"
                try:
                    vr = await self._client.get(f"{url}/api/v1/status/buildinfo")
                    if vr.status_code == 200:
                        v = vr.json().get("data", {}).get("version")
                        if v:
                            version = v
                except Exception:
                    pass
                return {
                    "component": "Prometheus",
                    "type": "Metrics Storage",
                    "status": "online",
                    "version": version,
                    "purpose": "Time-series metrics database and query engine",
                    "notes": "Health endpoint responding",
                }
            raise RuntimeError(f"HTTP {resp.status_code}")
        except Exception as e:
            return {
                "component": "Prometheus",
                "type": "Metrics Storage",
                "status": "offline",
                "version": "Unknown",
                "purpose": "Time-series metrics database and query engine",
                "notes": f"Error: {e}",
            }

    async def check_grafana(self) -> dict[str, Any]:
        try:
            url = self._config.observability.grafana.url
            resp = await self._client.get(f"{url}/api/health")
            if resp.status_code == 200:
                data = resp.json()
                version = data.get("version", "Unknown")
                db_status = data.get("database", "unknown")
                return {
                    "component": "Grafana",
                    "type": "Visualization Platform",
                    "status": "online" if db_status == "ok" else "degraded",
                    "version": version,
                    "purpose": "Metrics visualization and dashboards",
                    "notes": f"API responding, database: {db_status}",
                }
            raise RuntimeError(f"HTTP {resp.status_code}")
        except Exception as e:
            return {
                "component": "Grafana",
                "type": "Visualization Platform",
                "status": "offline",
                "version": "Unknown",
                "purpose": "Metrics visualization and dashboards",
                "notes": f"Error: {e}",
            }

    async def check_otel_collector(self) -> dict[str, Any]:
        try:
            otel_url = self._config.observability.otel.url
            health_url = self._config.observability.otel.health_url
            zpages_url = self._config.observability.otel.zpages_url
            version = "Unknown"
            status = "online"
            notes = "OTLP endpoint responding"

            # Health check endpoint
            try:
                resp = await self._client.get(f"{health_url}/")
                if resp.status_code == 200:
                    notes = "Health check endpoint responding"
            except Exception:
                pass

            # Version from zPages
            try:
                resp = await self._client.get(f"{zpages_url}/debug/servicez")
                if resp.status_code == 200:
                    html = resp.text
                    m = re.search(
                        r"<b>Version</b>.*?([0-9]+\.[0-9]+\.[0-9]+)",
                        html,
                        re.IGNORECASE | re.DOTALL,
                    )
                    if m and re.match(r"^\d+\.\d+\.\d+$", m.group(1)):
                        version = m.group(1)
            except Exception:
                config_version = self._config.observability.otel.version
                if config_version:
                    version = config_version

            # Verify OTLP endpoint
            resp = await self._client.post(f"{otel_url}/v1/metrics", json={})
            if resp.status_code in (200, 400, 405):
                return {
                    "component": "OpenTelemetry Collector",
                    "type": "Telemetry Gateway",
                    "status": status,
                    "version": version,
                    "purpose": "Collect, process, and export telemetry data (OTLP)",
                    "notes": notes,
                }
            raise RuntimeError(f"HTTP {resp.status_code}")
        except Exception as e:
            return {
                "component": "OpenTelemetry Collector",
                "type": "Telemetry Gateway",
                "status": "offline",
                "version": "Unknown",
                "purpose": "Collect, process, and export telemetry data (OTLP)",
                "notes": f"Error: {e}",
            }

    async def check_langfuse(self) -> dict[str, Any]:
        try:
            url = self._config.langfuse.host
            resp = await self._client.get(f"{url}/api/public/health")
            if resp.status_code == 200:
                data = resp.json()
                version = data.get("version", "Unknown")
                api_status = data.get("status", "unknown")
                return {
                    "component": "LangFuse",
                    "type": "LLM Observability",
                    "status": "online" if api_status == "OK" else "degraded",
                    "version": version,
                    "purpose": "LLM call tracking and tracing (SIP-0061)",
                    "notes": f"API responding, status: {api_status}",
                }
            raise RuntimeError(f"HTTP {resp.status_code}")
        except Exception as e:
            return {
                "component": "LangFuse",
                "type": "LLM Observability",
                "status": "offline",
                "version": "Unknown",
                "purpose": "LLM call tracking and tracing (SIP-0061)",
                "notes": f"Error: {e}",
            }

    async def check_keycloak(self) -> dict[str, Any]:
        try:
            auth_config = self._config.auth
            if not auth_config.enabled or auth_config.provider == "disabled":
                return {
                    "component": "Keycloak",
                    "type": "Identity Provider",
                    "status": "disabled",
                    "version": "N/A",
                    "purpose": "OIDC authentication (SIP-0062)",
                    "notes": "Auth disabled or provider=disabled",
                }
            if auth_config.oidc is None:
                return {
                    "component": "Keycloak",
                    "type": "Identity Provider",
                    "status": "not configured",
                    "version": "N/A",
                    "purpose": "OIDC authentication (SIP-0062)",
                    "notes": "OIDC config not set",
                }

            issuer_url = auth_config.oidc.issuer_url.rstrip("/")
            base_url = issuer_url.split("/realms/")[0] if "/realms/" in issuer_url else issuer_url
            discovery_url = f"{issuer_url}/.well-known/openid-configuration"

            try:
                resp = await self._client.get(discovery_url)
                if resp.status_code == 200:
                    discovery = resp.json()
                    issuer = discovery.get("issuer", "")
                    realm = issuer.rsplit("/realms/", 1)[-1] if "/realms/" in issuer else "unknown"
                    version = await self._fetch_keycloak_version(base_url)
                    return {
                        "component": "Keycloak",
                        "type": "Identity Provider",
                        "status": "online",
                        "version": version,
                        "purpose": "OIDC authentication (SIP-0062)",
                        "notes": f"Realm: {realm}, OIDC discovery OK",
                    }
            except Exception:
                pass

            # Fallback: health endpoint
            try:
                resp = await self._client.get(f"{base_url}/health/ready")
                if resp.status_code == 200:
                    version = await self._fetch_keycloak_version(base_url)
                    return {
                        "component": "Keycloak",
                        "type": "Identity Provider",
                        "status": "online",
                        "version": version,
                        "purpose": "OIDC authentication (SIP-0062)",
                        "notes": "Health endpoint responding",
                    }
            except Exception:
                pass

            raise RuntimeError("Both OIDC discovery and health endpoints unreachable")
        except Exception as e:
            return {
                "component": "Keycloak",
                "type": "Identity Provider",
                "status": "offline",
                "version": "Unknown",
                "purpose": "OIDC authentication (SIP-0062)",
                "notes": f"Error: {e}",
            }

    async def _fetch_keycloak_version(self, base_url: str) -> str:
        """Best-effort Keycloak version fetch via admin API."""
        try:
            # #1991: the admin credentials come from config, through its secrets provider. The
            # raw-environment fallback read a `secret://` reference literally; with no
            # credentials in config the version reads "Unknown", as it already did.
            kc_cfg = getattr(self._config.auth, "keycloak", None)
            admin = kc_cfg.admin if kc_cfg else None
            admin_user = admin.username if admin else None
            admin_pass = admin.password if admin else None
            if not admin_user or not admin_pass:
                return "Unknown"

            token_url = f"{base_url}/realms/master/protocol/openid-connect/token"
            resp = await self._client.post(
                token_url,
                data={
                    "grant_type": "password",
                    "client_id": "admin-cli",
                    "username": admin_user,
                    "password": admin_pass,
                },
            )
            if resp.status_code != 200:
                return "Unknown"
            admin_token = resp.json().get("access_token")
            if not admin_token:
                return "Unknown"

            info_resp = await self._client.get(
                f"{base_url}/admin/serverinfo",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            if info_resp.status_code != 200:
                return "Unknown"
            return info_resp.json().get("systemInfo", {}).get("version", "Unknown")
        except Exception:
            return "Unknown"
