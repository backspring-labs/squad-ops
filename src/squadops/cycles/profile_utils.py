"""Squad profile validation utilities (SIP-0075 §1.3)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from squadops.cycles.models import (
    ALLOWED_CONFIG_OVERRIDE_KEYS,
    AgentProfileEntry,
    ProfileValidationError,
    SquadProfile,
)
from squadops.llm.models import REASONING_LEVELS

# Profile ID constraints.
_PROFILE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9\-]{0,62}[a-z0-9]$")
_PROFILE_ID_MAX_LEN = 64


def slugify_profile_name(name: str) -> str:
    """Convert a profile name to a URL-safe slug for use as profile_id.

    Rules: lowercase, non-alphanumeric runs become single hyphens,
    leading/trailing hyphens stripped, max 64 chars.
    """
    slug = name.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    slug = slug[:_PROFILE_ID_MAX_LEN]
    slug = slug.rstrip("-")
    if not slug:
        raise ProfileValidationError(f"Cannot slugify name to valid profile_id: {name!r}")
    return slug


def validate_profile_id(profile_id: str) -> None:
    """Raise ProfileValidationError if profile_id is invalid."""
    if not profile_id:
        raise ProfileValidationError("profile_id must not be empty")
    if len(profile_id) > _PROFILE_ID_MAX_LEN:
        raise ProfileValidationError(
            f"profile_id exceeds {_PROFILE_ID_MAX_LEN} characters: {profile_id!r}"
        )
    if not _PROFILE_ID_PATTERN.match(profile_id):
        raise ProfileValidationError(
            f"profile_id must be lowercase alphanumeric with hyphens: {profile_id!r}"
        )


def validate_config_overrides(overrides: dict) -> list[str]:
    """Return list of unknown keys in config_overrides."""
    return sorted(set(overrides.keys()) - ALLOWED_CONFIG_OVERRIDE_KEYS)


def validate_reasoning_override(overrides: dict) -> list[str]:
    """Errors for a ``reasoning`` override whose value is not a ReasoningLevel (#927).

    Checked here, at the profile boundary, because nothing downstream re-checks
    it: a misspelt level would reach the adapter and be sent as "reasoning on".
    """
    if "reasoning" not in overrides:
        return []
    level = overrides["reasoning"]
    if level in REASONING_LEVELS:
        return []
    return [
        f"config_overrides.reasoning must be one of {', '.join(sorted(REASONING_LEVELS))}; "
        f"got {level!r}"
    ]


def declared_skillsets(profile_id: str, agent: Mapping[str, Any]) -> tuple[str, ...]:
    """The skillsets a stored or configured agent entry declares (SIP-0116 §5.2), refused when
    the value isn't a list of ids.

    An absent key means the agent carries none, which is every entry written before skillsets
    existed. Anything else that isn't a list of non-empty strings raises: read leniently, a
    bare ``skillsets: game-qa`` becomes one skillset per character, and the squad is
    then refused for lacking a skillset its profile visibly names.
    """
    value = agent.get("skillsets")
    if value is None:
        return ()
    if not isinstance(value, list | tuple) or any(
        not isinstance(s, str) or not s.strip() for s in value
    ):
        raise ValueError(
            f"squad profile {profile_id!r}: agent {agent.get('agent_id')!r} declares "
            f"`skillsets` as {value!r}. It is a list of skillset ids, for example "
            "`skillsets: [game-qa]`."
        )
    return tuple(value)


def _skillset_errors(declared: list | tuple | None) -> list[str]:
    """What is wrong with one agent's ``skillsets`` list as written (SIP-0116 §5.2)."""
    carried = list(declared or ())
    if any(not isinstance(s, str) or not s.strip() for s in carried):
        return ["a skillset id must not be empty"]
    repeated = sorted({s for s in carried if carried.count(s) > 1})
    return [f"skillset declared more than once: {', '.join(repeated)}"] if repeated else []


def validate_agent_entries(agents: list[dict]) -> list[str]:
    """Validate agent entries, returning a list of error messages.

    Checks: non-empty agent_id, non-empty model, no duplicate agent_ids, a non-empty
    ``serves_roles`` on every enabled agent, no role served by two enabled agents, and a
    ``skillsets`` list of distinct, non-empty ids (SIP-0116 §5.2). Whether a declared skillset
    exists and suits the agent's roles is cycle preflight's question (its §9), asked of the
    agent the work routes to, so a profile may name a skillset this deployment doesn't hold.

    The last two are what make the declared role → agent map a map (SIP-0108 §10i item 1):
    an agent that declares nothing assigns nothing, and two enabled agents answering for one
    role has no defined winner — the resolver would silently take whichever the profile
    listed first. A disabled agent declares nothing and is exempt, so a profile may keep a
    retired member beside the agent that replaced it.
    """
    errors: list[str] = []
    seen_ids: set[str] = set()
    role_owner: dict[str, str] = {}

    for i, agent in enumerate(agents):
        agent_id = agent.get("agent_id", "")
        if not agent_id or not agent_id.strip():
            errors.append(f"agents[{i}]: agent_id must not be empty")
        elif agent_id in seen_ids:
            errors.append(f"agents[{i}]: duplicate agent_id {agent_id!r}")
        else:
            seen_ids.add(agent_id)

        model = agent.get("model", "")
        if not model or not model.strip():
            errors.append(f"agents[{i}]: model must not be empty")

        overrides = agent.get("config_overrides", {})
        unknown = validate_config_overrides(overrides)
        if unknown:
            errors.append(f"agents[{i}]: unknown config_overrides keys: {', '.join(unknown)}")
        errors.extend(f"agents[{i}]: {e}" for e in validate_reasoning_override(overrides))

        errors.extend(f"agents[{i}]: {e}" for e in _skillset_errors(agent.get("skillsets")))

        if agent.get("enabled", True):
            declared = tuple(agent.get("serves_roles") or ())
            if not declared:
                errors.append(
                    f"agents[{i}]: `serves_roles` must declare at least one role — for an "
                    f"agent that serves only its own role write [{agent.get('role', '')}]"
                )
            for role in declared:
                if not role or not role.strip():
                    errors.append(f"agents[{i}]: role must not be empty")
                elif role in role_owner:
                    errors.append(
                        f"agents[{i}]: role {role!r} is already served by "
                        f"{role_owner[role]!r} — a role resolves to exactly one agent"
                    )
                else:
                    role_owner[role] = agent_id

    return errors


def _comparable(value: Any) -> Any:
    """A field's value without its container's type: a stored row holds lists where the file's
    loader builds tuples."""
    if isinstance(value, Mapping):
        return {key: _comparable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_comparable(item) for item in value]
    return value


def profile_differences(registered: SquadProfile, declared: SquadProfile) -> tuple[str, ...]:
    """Where a registered profile's agents differ from the ones its config file declares (#3504).

    Each difference is ``<agent>.<field>``; an agent only the file has is ``+<agent>``, and one
    only the registry has is ``-<agent>``. Empty when the agents are the same.

    A registry seeds a profile from the file once and never reads it again, so a merged change to
    a profile's agents leaves a box that seeded it earlier running the old ones. Name, description
    and version aren't compared: the registry numbers a version by its own edits, and neither of
    the other two changes what a cycle runs on.
    """
    held = {agent.agent_id: agent for agent in registered.agents}
    wanted = {agent.agent_id: agent for agent in declared.agents}
    differences = [f"+{agent_id}" for agent_id in wanted if agent_id not in held]
    differences += [f"-{agent_id}" for agent_id in held if agent_id not in wanted]
    for agent_id, agent in wanted.items():
        if agent_id not in held:
            continue
        differences += [
            f"{agent_id}.{field.name}"
            for field in dataclasses.fields(AgentProfileEntry)
            if _comparable(getattr(held[agent_id], field.name))
            != _comparable(getattr(agent, field.name))
        ]
    return tuple(differences)


class FileChange(StrEnum):
    """What a start does with a seeded profile whose config file may have changed (#3504)."""

    #: The registry and the file agree: nothing to apply, and the file's agents are the record.
    IN_STEP = "in_step"
    #: Nobody edited the profile in the registry since it last took the file's agents, and the
    #: file now says otherwise: the file's agents are applied.
    APPLIED = "applied"
    #: A person edited the profile in the registry, so the file's change is left for a person.
    LEFT_EDITED = "left_edited"
    #: Seeded before the registry recorded what the file said, and the two differ: nothing says
    #: whether a person edited it, so it is left.
    LEFT_UNRECORDED = "left_unrecorded"


@dataclasses.dataclass(frozen=True)
class ProfileSeeding:
    """What one start's seeding did: the profiles it seeded for the first time, those it applied
    the file's change to, and those it left, each with where its agents differ from the file's
    (``profile_differences``). A left profile is the one a person reads."""

    seeded: tuple[str, ...] = ()
    applied: tuple[str, ...] = ()
    left: Mapping[str, tuple[str, ...]] = dataclasses.field(default_factory=dict)


def file_change(
    registered: SquadProfile, declared: SquadProfile, as_seeded: SquadProfile | None
) -> FileChange:
    """What to do with a seeded profile: ``registered`` is the registry's, ``declared`` the config
    file's, and ``as_seeded`` the file's agents when the registry last took them (``None`` for a
    profile seeded before they were recorded).

    The file is where a squad's change is made, and the registry is what an operator may edit on
    purpose. So the file's change is applied only while the registry still holds exactly what the
    file last gave it. An operator's edit is never overwritten by a start."""
    if not profile_differences(registered, declared):
        return FileChange.IN_STEP
    if as_seeded is None:
        return FileChange.LEFT_UNRECORDED
    if profile_differences(registered, as_seeded):
        return FileChange.LEFT_EDITED
    return FileChange.APPLIED
