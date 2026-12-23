"""Tests for squad profile validation utilities (SIP-0075 §1.3)."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime

import pytest

from adapters.cycles.config_squad_profile import ConfigSquadProfile
from adapters.cycles.postgres_squad_profile import PostgresSquadProfile
from squadops.cycles.models import AgentProfileEntry, ProfileValidationError, SquadProfile
from squadops.cycles.profile_utils import (
    FileChange,
    file_change,
    profile_differences,
    slugify_profile_name,
    validate_agent_entries,
    validate_config_overrides,
    validate_profile_id,
)

pytestmark = [pytest.mark.domain_orchestration]


class TestSlugifyProfileName:
    def test_simple_name(self):
        assert slugify_profile_name("Full Squad") == "full-squad"

    def test_special_characters(self):
        assert slugify_profile_name("My Profile (v2)!") == "my-profile-v2"

    def test_leading_trailing_hyphens_stripped(self):
        assert slugify_profile_name("--test--") == "test"

    def test_multiple_spaces_become_single_hyphen(self):
        assert slugify_profile_name("a   b   c") == "a-b-c"

    def test_max_length_truncated(self):
        long_name = "a" * 100
        result = slugify_profile_name(long_name)
        assert len(result) <= 64

    def test_empty_after_slugify_raises(self):
        with pytest.raises(ProfileValidationError, match="Cannot slugify"):
            slugify_profile_name("!!!")

    def test_already_slugified(self):
        assert slugify_profile_name("already-a-slug") == "already-a-slug"

    def test_uppercase_lowered(self):
        assert slugify_profile_name("TestProfile") == "testprofile"

    def test_numbers_preserved(self):
        assert slugify_profile_name("squad-v2") == "squad-v2"


class TestValidateProfileId:
    def test_valid_id(self):
        validate_profile_id("full-squad")

    def test_empty_raises(self):
        with pytest.raises(ProfileValidationError, match="must not be empty"):
            validate_profile_id("")

    def test_too_long_raises(self):
        with pytest.raises(ProfileValidationError, match="exceeds"):
            validate_profile_id("a" * 65)

    def test_uppercase_rejected(self):
        with pytest.raises(ProfileValidationError, match="lowercase"):
            validate_profile_id("Full-Squad")

    def test_spaces_rejected(self):
        with pytest.raises(ProfileValidationError, match="lowercase"):
            validate_profile_id("full squad")

    def test_single_char(self):
        with pytest.raises(ProfileValidationError, match="lowercase"):
            validate_profile_id("a")

    def test_two_chars_valid(self):
        validate_profile_id("ab")

    def test_leading_hyphen_rejected(self):
        with pytest.raises(ProfileValidationError, match="lowercase"):
            validate_profile_id("-test")


class TestValidateConfigOverrides:
    def test_all_known_keys(self):
        result = validate_config_overrides(
            {"temperature": 0.7, "max_completion_tokens": 1000, "timeout_seconds": 30}
        )
        assert result == []

    def test_unknown_keys_returned(self):
        result = validate_config_overrides({"temperature": 0.7, "bad_key": 1, "another_bad": 2})
        assert result == ["another_bad", "bad_key"]

    def test_reasoning_is_an_allowed_key(self):
        """#927: the override the plan's Reasoning pack promises operators —
        rejected as unknown, the profile could never turn the channel off."""
        assert validate_config_overrides({"reasoning": "none"}) == []

    def test_empty_dict(self):
        assert validate_config_overrides({}) == []


class TestValidateAgentEntries:
    def test_valid_entries(self):
        agents = [
            {"agent_id": "neo", "role": "dev", "model": "qwen2.5:7b", "serves_roles": ["dev"]},
            {"agent_id": "eve", "role": "qa", "model": "qwen2.5:7b", "serves_roles": ["qa"]},
        ]
        assert validate_agent_entries(agents) == []

    def test_a_role_served_by_two_enabled_agents_is_refused(self):
        """The declared map must be a map. Bug this catches: two agents answering for one
        role has no defined winner — the resolver silently takes whichever the profile
        listed first, so which agent runs the step depends on YAML ordering."""
        agents = [
            {"agent_id": "neo", "role": "dev", "model": "m", "serves_roles": ["dev"]},
            {"agent_id": "han", "role": "generalist", "model": "m", "serves_roles": ["dev", "qa"]},
        ]
        errors = validate_agent_entries(agents)
        assert len(errors) == 1
        assert "role 'dev' is already served by 'neo'" in errors[0]

    def test_an_enabled_agent_declaring_nothing_is_refused_at_authoring(self):
        """An empty declaration is invalid, not "the agent's own role".

        Bug this catches: reading an omission as the identity map is a second way to express
        one fact at the seam the map exists to make explicit — the same shape as the resolver
        fallback this line deleted. The message tells the author exactly what to write.
        """
        agents = [{"agent_id": "neo", "role": "dev", "model": "m"}]
        errors = validate_agent_entries(agents)
        assert len(errors) == 1
        assert "`serves_roles` must declare at least one role" in errors[0]
        assert "[dev]" in errors[0]

    def test_a_disabled_agent_does_not_claim_a_role(self):
        """A profile may keep a disabled member beside the agent that replaces it."""
        agents = [
            {"agent_id": "neo", "role": "dev", "model": "m", "enabled": False},
            {"agent_id": "han", "role": "generalist", "model": "m", "serves_roles": ["dev"]},
        ]
        assert validate_agent_entries(agents) == []

    def test_empty_agent_id(self):
        agents = [{"agent_id": "", "role": "dev", "model": "qwen2.5:7b", "serves_roles": ["dev"]}]
        errors = validate_agent_entries(agents)
        assert any("agent_id must not be empty" in e for e in errors)

    def test_empty_model(self):
        agents = [{"agent_id": "neo", "role": "dev", "model": "", "serves_roles": ["dev"]}]
        errors = validate_agent_entries(agents)
        assert any("model must not be empty" in e for e in errors)

    def test_duplicate_agent_ids(self):
        agents = [
            {"agent_id": "neo", "role": "dev", "model": "qwen2.5:7b", "serves_roles": ["dev"]},
            {"agent_id": "neo", "role": "qa", "model": "qwen2.5:7b", "serves_roles": ["qa"]},
        ]
        errors = validate_agent_entries(agents)
        assert any("duplicate agent_id" in e for e in errors)

    def test_unknown_config_overrides(self):
        agents = [
            {
                "agent_id": "neo",
                "role": "dev",
                "model": "qwen2.5:7b",
                "config_overrides": {"bad_key": 1},
                "serves_roles": ["dev"],
            }
        ]
        errors = validate_agent_entries(agents)
        assert any("unknown config_overrides keys" in e for e in errors)

    def test_the_sampling_pair_is_reachable_together(self):
        """#901: `temperature` was permitted and `top_p` rejected with a 422.

        For Qwen-family models those are a documented pair — the model card publishes
        them together — so an operator tuning a profile could set one, have the other
        refused as an unknown key, and land on a third configuration the model was
        never tuned for. Asserted as a pair rather than as two keys, because reaching
        only one of them is the defect.
        """
        agents = [
            {
                "agent_id": "neo",
                "role": "dev",
                "model": "qwen3.8:27b",
                "config_overrides": {"temperature": 0.7, "top_p": 0.8},
                "serves_roles": ["dev"],
            }
        ]
        assert validate_agent_entries(agents) == []

    @pytest.mark.parametrize("bad", ["hgih", "", None, 2, True])
    def test_reasoning_override_must_be_a_level(self, bad):
        """#927: nothing downstream re-checks the value — a misspelt level
        would reach Ollama as ``think: true``. Rejected at the profile, named."""
        agents = [
            {
                "agent_id": "neo",
                "role": "dev",
                "model": "qwen3.6:27b",
                "config_overrides": {"reasoning": bad},
                "serves_roles": ["dev"],
            }
        ]
        errors = validate_agent_entries(agents)
        assert errors == [
            "agents[0]: config_overrides.reasoning must be one of high, low, medium, none; "
            f"got {bad!r}"
        ]

    @pytest.mark.parametrize("level", ["none", "low", "medium", "high"])
    def test_reasoning_override_accepts_every_level(self, level):
        agents = [
            {
                "agent_id": "neo",
                "role": "dev",
                "model": "qwen3.6:27b",
                "config_overrides": {"reasoning": level},
                "serves_roles": ["dev"],
            }
        ]
        assert validate_agent_entries(agents) == []

    def test_missing_fields_use_defaults(self):
        agents = [
            {"agent_id": "neo", "role": "dev", "model": "qwen2.5:7b", "serves_roles": ["dev"]}
        ]
        assert validate_agent_entries(agents) == []


def _stored_and_read_back(profile):
    """A profile as the Postgres registry holds it: written by its own write path, through
    JSON, and rebuilt by its own read path."""
    registry = PostgresSquadProfile(pool=None)
    stored = registry._agents_to_dicts(profile.agents)
    agents = json.loads(stored if isinstance(stored, str) else json.dumps(stored))
    row = {
        "profile_id": profile.profile_id,
        "name": profile.name,
        "description": profile.description,
        "version": profile.version,
        "agents": agents,
        "created_at": profile.created_at,
        "updated_at": profile.created_at,
    }
    return registry._row_to_profile(row), row


async def _declared():
    return {p.profile_id: p for p in await ConfigSquadProfile().list_profiles()}


class TestProfileDifferences:
    """#3504: a registry seeds a profile once, so a merged change to the config file's agents
    left a box on the old ones with every loaded check passing."""

    async def test_every_profile_of_the_config_file_reads_the_same_once_stored(self):
        """Entered at the registry's own write and read paths, on the repository's file. Bug
        caught: a difference reported for every profile because a stored row holds lists where
        the file's loader builds tuples, or drops an empty field."""
        declared = await _declared()

        found = {
            pid: profile_differences(_stored_and_read_back(p)[0], p) for pid, p in declared.items()
        }

        assert len(declared) >= 5
        assert found == {pid: () for pid in declared}

    async def test_a_budget_the_registry_still_holds_is_named_by_agent_and_field(self):
        """The 2026-12-08 deploy: the file gives the proposal author its own budget and the
        registry still holds the seeded one."""
        declared = (await _declared())["game-dev-roblox"]
        _profile, row = _stored_and_read_back(declared)
        for agent in row["agents"]:
            agent["config_overrides"] = {"max_completion_tokens": 12288}
        registered = PostgresSquadProfile(pool=None)._row_to_profile(row)

        assert profile_differences(registered, declared) == ("nat.config_overrides",)

    async def test_an_agent_on_one_side_only_is_named_with_its_side(self):
        """A roster change isn't reported as a field difference on a neighbour."""
        declared = (await _declared())["game-dev-roblox"]
        registered = dataclasses.replace(
            declared,
            agents=tuple(
                dataclasses.replace(a, agent_id="bob", model="another-model")
                if a.agent_id == "data"
                else a
                for a in declared.agents
            ),
        )

        assert profile_differences(registered, declared) == ("+data", "-bob")

    async def test_the_same_agents_under_another_name_and_version_are_no_difference(self):
        """The registry numbers a version by its own edits, so the file's number and a
        description say nothing about what a cycle runs on."""
        declared = (await _declared())["game-dev-roblox"]
        registered = dataclasses.replace(declared, version=9, name="x", description="y")

        assert profile_differences(registered, declared) == ()


def _squad(**nat_overrides) -> SquadProfile:
    return SquadProfile(
        profile_id="follow",
        name="Follow",
        description="",
        version=1,
        agents=(
            AgentProfileEntry("nat", "strat", "m:1", True, dict(nat_overrides), ("strat",)),
            AgentProfileEntry("neo", "dev", "m:1", True, {}, ("dev",)),
        ),
        created_at=datetime(2026, 12, 11, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("registered", "declared", "as_seeded", "expected"),
    [
        (_squad(budget=4), _squad(budget=4), _squad(budget=4), FileChange.IN_STEP),
        # The file changed and the registry still holds what the file last gave it.
        (_squad(budget=4), _squad(budget=9), _squad(budget=4), FileChange.APPLIED),
        # An operator edited the registry; the file changed too, or didn't.
        (_squad(budget=6), _squad(budget=9), _squad(budget=4), FileChange.LEFT_EDITED),
        (_squad(budget=6), _squad(budget=4), _squad(budget=4), FileChange.LEFT_EDITED),
        # An operator's edit that already says what the file now says is nothing to apply.
        (_squad(budget=9), _squad(budget=9), _squad(budget=4), FileChange.IN_STEP),
        # Seeded before the file's agents were recorded.
        (_squad(budget=4), _squad(budget=9), None, FileChange.LEFT_UNRECORDED),
        (_squad(budget=4), _squad(budget=4), None, FileChange.IN_STEP),
    ],
    ids=[
        "nothing-changed",
        "the-file-changed",
        "edited-and-the-file-changed",
        "edited-only",
        "edited-to-what-the-file-says",
        "no-record-and-different",
        "no-record-and-the-same",
    ],
)
def test_a_seeded_profile_takes_its_files_change_only_while_nobody_edited_it(
    registered, declared, as_seeded, expected
):
    """#3504. Bugs caught: an operator's edit overwritten by a start; a file's change never
    applied; a profile with no record of what the file said treated as unedited."""
    assert file_change(registered, declared, as_seeded) is expected
