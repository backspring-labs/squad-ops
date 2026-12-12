"""Write a deploy record: ``python -m squadops.api.runtime.record_deploy < facts.json`` (#1720).

Run by ``rebuild_and_deploy.sh`` as a one-off in the runtime image
(``docker compose run --rm --no-deps -T runtime-api python -m squadops.api.runtime.record_deploy``),
which is the migrations' trust boundary: the runtime's own configuration and database, no
credential, no route. It is a composition root of the runtime API's (composition-roots.md §2):
it builds the deploy registry, the squad-profile port and the LLM port through their factories,
over the one pool (#577).

**The facts on stdin** are what only the host can read, one JSON document:

    {"recorded_by": "rebuild_and_deploy.sh all", "source_revision": "7acc2bc1",
     "services": [{"service": "neo", "image_id": "sha256:…", "revision": "7acc2bc1"}, …]}

To them it adds the digest of every model the deploy serves, as the LLM provider reports it, and
writes one record. Those are the models an enabled agent of any squad profile names, and the model
of each enabled agent instance whose service the deploy runs (#2676), read from the configured
agent instances file. A provider that cannot be listed leaves every
digest ``None`` and says so on stderr; it does not stop the record, whose images are still true.

Its check, which writes nothing, is ``deploy_check`` (#2193).
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from squadops.bootstrap.secrets import secret_provider_for
from squadops.config import load_config
from squadops.cycles.deploy_record import (
    DeployFactsError,
    DeployRecord,
    EngineIdentity,
    ProfileVersion,
    ServiceImage,
    instance_models,
    model_weights,
    services_from_facts,
)
from squadops.cycles.lifecycle import compute_profile_snapshot_hash
from squadops.llm.models import ModelInfo
from squadops.llm.tensorfold_recipe import RECIPES_DIR, known_recipes, running_recipe
from squadops.ports.cycles.deploy_registry import DeployRegistryPort
from squadops.ports.cycles.squad_profile import SquadProfilePort
from squadops.ports.llm.provider import LLMPort

if TYPE_CHECKING:
    import asyncpg

    from squadops.config import AppConfig

logger = logging.getLogger(__name__)


async def record_deploy(
    facts: Mapping[str, Any],
    *,
    registry: DeployRegistryPort,
    profiles: SquadProfilePort,
    llm: LLMPort,
    instances: Sequence[Mapping[str, Any]],
    now: datetime | None = None,
    recipes_root: Path | None = None,
) -> DeployRecord:
    """Build the record from the deploy step's facts, the models the deploy serves (the profiles'
    and its agent instances') and their digests, and write it.

    Raises:
        DeployFactsError: the facts name no services, a service without its image, or no writer.
    """
    services = services_from_facts(facts)
    recorded_by = (facts.get("recorded_by") or "").strip()
    if not recorded_by:
        raise DeployFactsError("the deploy facts do not say what is recording them")
    registered = await profiles.list_profiles()
    named = {
        agent.model
        for profile in registered
        for agent in profile.agents
        if agent.enabled and agent.model
    } | instance_models(instances, services)
    digests: dict[str, str | None] | None
    try:
        available: list[ModelInfo] = await llm.list_available_models()
        digests = {m.name: m.digest for m in available}
    except Exception as exc:  # the provider is down or unreachable: the images are still true
        print(
            f"record_deploy: model digests unavailable ({exc}); recorded as None", file=sys.stderr
        )
        digests = None
    source = (facts.get("source_revision") or "").strip()
    engine = engine_identity(
        facts.get("engine"), [] if digests is None else list(digests), recipes_root
    )
    record = DeployRecord(
        deploy_id=f"dep_{uuid.uuid4().hex[:12]}",
        recorded_at=now or datetime.now(UTC),
        recorded_by=recorded_by,
        source_revision=source if source and source != "unknown" else None,
        services=services,
        models=model_weights(named, digests),
        engine=engine,
        squad_profiles=tuple(
            ProfileVersion(p.profile_id, p.version, compute_profile_snapshot_hash(p))
            for p in sorted(registered, key=lambda p: p.profile_id)
        ),
    )
    await registry.record(record)
    return record


#: The recipes, read from the repository root the runtime image carries (``/app``).
REPO_ROOT = Path(__file__).resolve().parents[4]


def engine_identity(
    facts: Mapping[str, Any] | None, listed: Sequence[str], recipes_root: Path | None = None
) -> EngineIdentity | None:
    """The engine as it runs (#3340), from the host's facts (its image and command line) and the
    ids its provider lists, with the recipe whose command line it is exactly, if one is.
    ``None`` when no switched engine runs.

    Raises:
        DeployFactsError: the engine's facts are incomplete.
    """
    if not facts:
        return None
    try:
        engine, image, image_id = str(facts["engine"]), str(facts["image"]), str(facts["image_id"])
        args = tuple(str(a) for a in facts["args"])
    except (KeyError, TypeError) as exc:
        raise DeployFactsError(f"the engine's facts are incomplete ({exc})") from exc
    known = known_recipes(recipes_root or REPO_ROOT / RECIPES_DIR)
    recipe = running_recipe(args, image, known)
    return EngineIdentity(
        engine=engine,
        image=image,
        image_id=image_id,
        command_line=args,
        recipe=recipe.path if recipe else None,
        recipe_sha256=recipe.sha256 if recipe else None,
        served_ids=tuple(sorted(m for m in listed if m != "scripted")),
    )


def stale_engine(record: DeployRecord | None, facts: Mapping[str, Any] | None) -> list[str]:
    """Why ``record``'s engine isn't the one running (#3340): its image or command line differs,
    or one runs and the other doesn't."""
    if record is None:
        return []
    was = record.engine
    if not facts:
        if was is None:
            return []
        recipe = was.recipe or "no recipe"
        return [f"{record.deploy_id} records {was.engine} ({recipe}), which doesn't run"]
    if was is None:
        return [f"{facts['engine']} runs, and {record.deploy_id} records no engine"]
    if was.image_id != facts.get("image_id") or list(was.command_line) != list(
        facts.get("args") or []
    ):
        return [
            f"{was.engine} runs another configuration than {record.deploy_id} records "
            f"({was.recipe or 'no recipe'}): its image or command line differs"
        ]
    return []
    was = record.engine
    now = facts or None
    if was is None and now is None:
        return []
    if was is None:
        return [f"{now['engine']} runs, and {record.deploy_id} records no engine"]
    if now is None:
        return [
            f"{record.deploy_id} records {was.engine} ({was.recipe or 'no recipe'}), which doesn't run"
        ]
    if was.image_id != now.get("image_id") or list(was.command_line) != list(now.get("args") or []):
        return [
            f"{was.engine} runs another configuration than {record.deploy_id} records "
            f"({was.recipe or 'no recipe'}): its image or command line differs"
        ]
    return []


def stale_services(record: DeployRecord | None, running: tuple[ServiceImage, ...]) -> list[str]:
    """Why ``record`` does not describe the services ``running``, one line per service, or nothing.

    The image id decides. A revision label is read from the image, so an equal id cannot carry
    another one."""
    if record is None:
        return ["no deploy is recorded"]
    recorded = {s.service: s.image_id for s in record.services}
    runs = {s.service: s.image_id for s in running}
    why: list[str] = []
    for name in sorted(recorded.keys() | runs.keys()):
        was, now = recorded.get(name), runs.get(name)
        if was == now:
            continue
        if was is None:
            why.append(f"{name} runs {_short(now)}, which {record.deploy_id} does not record")
        elif now is None:
            why.append(f"{name} is recorded ({_short(was)}) but does not run")
        else:
            why.append(f"{name} runs {_short(now)}; {record.deploy_id} records {_short(was)}")
    return why


def _short(image_id: str | None) -> str:
    return (image_id or "").split(":")[-1][:12]


async def check_deploy(
    facts: Mapping[str, Any], *, registry: DeployRegistryPort
) -> tuple[DeployRecord | None, list[str]]:
    """The latest record, and why it does not describe the running services the facts name.

    Raises:
        DeployFactsError: the facts name no services, or a service without its image.
    """
    running = services_from_facts(facts)
    record = await registry.latest()
    return record, stale_services(record, running) + stale_engine(record, facts.get("engine"))


async def _deploy_config_and_pool() -> tuple[AppConfig, asyncpg.Pool]:
    """The deploy's configuration, loaded as ``main.build_app`` and the agent entrypoint load it,
    and the one pool over its database (#577). The configuration carries ``secret://``
    references, which only a secret provider resolves (the 1.9 deploy's first record failed on
    exactly this)."""
    from adapters.persistence.pool import create_pool

    config = load_config(secret_provider_factory=secret_provider_for)
    return config, await create_pool(config.database().url, min_size=1, max_size=2)


def _deploy_registry(config: AppConfig, pool: asyncpg.Pool) -> DeployRegistryPort:
    from adapters.cycles.factory import create_deploy_registry

    selector = config.cycles.registry_provider
    return create_deploy_registry(selector, **({"pool": pool} if selector == "postgres" else {}))


async def compose_and_check(facts: Mapping[str, Any]) -> tuple[DeployRecord | None, list[str]]:
    config, pool = await _deploy_config_and_pool()
    try:
        return await check_deploy(facts, registry=_deploy_registry(config, pool))
    finally:
        await pool.close()


def _agent_instances(path: Path) -> list[dict[str, Any]]:
    """The agent instances the runtime reads its chat agents from. Required: without them the
    record would leave each agent's own model undeclared, and the box would read it as foreign
    (#2676).

    Raises:
        DeployFactsError: the file is missing.
    """
    if not path.exists():
        raise DeployFactsError(f"the agent instances file {path} is missing")
    return (yaml.safe_load(path.read_text()) or {}).get("instances") or []


async def _compose_and_record(facts: Mapping[str, Any]) -> DeployRecord:
    from adapters.cycles.factory import create_squad_profile_port
    from adapters.llm.factory import (
        create_llm_provider,
        create_script_positions,
        with_scripted_model,
    )

    config, pool = await _deploy_config_and_pool()
    try:
        registry = _deploy_registry(config, pool)
        profile_selector = config.cycles.squad_profile_provider
        profiles = create_squad_profile_port(
            profile_selector, **({"pool": pool} if profile_selector == "postgres" else {})
        )
        # #2495: the port the deploy's other processes use, so `scripted` is recorded as served,
        # with the script library's version as its digest.
        llm = with_scripted_model(
            create_llm_provider(
                provider=config.llm.provider,
                base_url=config.llm.url,
                timeout_seconds=float(config.llm.timeout),
                api_key=config.llm.api_key,
                **({"default_model": config.llm.model} if config.llm.model else {}),
            ),
            create_script_positions(config.comms),
        )
        return await record_deploy(
            facts,
            registry=registry,
            profiles=profiles,
            llm=llm,
            instances=_agent_instances(config.agent.instances_file),
        )
    finally:
        await pool.close()


def main() -> int:
    try:
        facts = json.load(sys.stdin)
        record = asyncio.run(_compose_and_record(facts))
    except (json.JSONDecodeError, DeployFactsError) as exc:
        print(f"record_deploy: refused: {exc}", file=sys.stderr)
        return 2
    unrevisioned = [s.service for s in record.services if s.revision is None]
    undigested = [m.model for m in record.models if m.digest is None]
    unserved = [m.model for m in record.models if m.served is False]
    versions = ", ".join(f"{p.profile_id} v{p.version}" for p in record.squad_profiles or ())
    print(
        f"deploy record {record.deploy_id}: {len(record.services)} services "
        f"({len(unrevisioned)} without a revision label), {len(record.models)} models "
        f"({len(undigested)} without a digest{': ' + ', '.join(undigested) if undigested else ''}"
        f"{f'; {len(unserved)} of them not served by the provider' if unserved else ''}); "
        f"squad profiles: {versions or 'none registered'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
