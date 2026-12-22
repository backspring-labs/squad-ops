"""A held-out play set: what a reviewer registers and the owner approves before an exercise
(SIP-0113 §10ag, §10ai; #3535; the held-out design §4.1, §4.4, §4.6).

- **Registered by digest.** A set is a Project and its scenarios' digests. The scenarios stay with
  the reviewer, and the runtime never holds them at rest.
- **It never changes.** Its own digest is over all of it, so a changed scenario is another set.
- **Approved for one Campaign of one exercise,** with the plays allowed. A Campaign has one approved
  set, so a second set brings no new plays, and a second attempt needs the owner's word again.
- **Protected from its approval until the owner has ruled on the exercise.** ``protecting`` is what
  a standalone evaluation is refused by meanwhile.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from squadops.campaigns.models import Campaign, CampaignState
from squadops.remote_execution.scenario import canonical_text, scenario_digest

if TYPE_CHECKING:
    from squadops.ports.scenarios import ScenarioStorePort

SCHEMA = "squadops.play-set/1"
MAX_SCENARIOS = 64
#: A code, never a word: an id is shown with its outcome and is in the worker's log (#3662).
_ID = re.compile(r"(?!.*[A-Za-z]{3})[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_SCENARIO_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def evaluation_running(project_id: str) -> PlaySetRefused:
    return PlaySetRefused(
        "EVALUATION_RUNNING",
        f"a held-out evaluation of Project {project_id} is running, or has just run: ask again "
        "once it has ended",
    )


class PlaySetRefused(Exception):
    """A request the rules refuse, with the code the route answers with."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PlaySet:
    """A Project, and each scenario's opaque id and digest, by id."""

    project_id: str
    scenarios: tuple[tuple[str, str], ...]

    @property
    def digest(self) -> str:
        document = {
            "schema": SCHEMA,
            "project_id": self.project_id,
            "scenarios": dict(self.scenarios),
        }
        return hashlib.sha256(canonical_text(document).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PlayAllowance:
    """How many plays count (design §4.4), as the owner approved them on 2026-12-21."""

    #: Substantive plays of each scenario, for each accepted increment.
    per_increment: int = 1
    #: Repeats in the whole Campaign. The owner calls for one.
    repeats: int = 1
    #: Plays the machine failed, of a scenario at an increment. They use none of the others.
    machine_plays: int = 3


@dataclass(frozen=True)
class PlaySetRecord:
    play_set: PlaySet
    registered_by: str
    registered_at: datetime


@dataclass(frozen=True)
class PlayApproval:
    """The owner's approval of a set for one Campaign, and their ruling on the exercise."""

    campaign_id: str
    set_digest: str
    project_id: str
    exercise: str
    approved_by: str
    approved_at: datetime
    allowance: PlayAllowance = field(default_factory=PlayAllowance)
    ruled_by: str | None = None
    ruled_at: datetime | None = None

    @property
    def protected(self) -> bool:
        return self.ruled_at is None


def play_set(project_id: str, scenarios: Mapping[str, str]) -> PlaySet:
    """The set, or a refusal that names the scenario by its place and never repeats a value."""
    problems = []
    if not 1 <= len(scenarios) <= MAX_SCENARIOS:
        problems.append(f"a set has 1 to {MAX_SCENARIOS} scenarios, and this has {len(scenarios)}")
    for number, (scenario_id, digest) in enumerate(scenarios.items(), start=1):
        if not _ID.fullmatch(scenario_id):
            problems.append(
                f"scenario {number}: an id is a code that says nothing of the scenario, such as s-1: "
                "1 to 100 letters, digits, dots, dashes or underscores, with no three letters together"
            )
        if not _SCENARIO_DIGEST.fullmatch(digest):
            problems.append(f"scenario {number}: a digest is 'sha256:' and 64 hex digits")
    if problems:
        raise PlaySetRefused("PLAY_SET_INVALID", "; ".join(problems))
    return PlaySet(project_id, tuple(sorted(scenarios.items())))


def play_set_of(project_id: str, documents: Sequence[Mapping[str, Any]]) -> PlaySet:
    """The set of the scenarios themselves, for whoever holds them: the reviewer, to register it, and
    the owner, whose approval is then of exactly what they read. Each digest is the one a play of
    the scenario is checked by (``remote_execution.scenario.frozen_scenario``)."""
    digests: dict[str, str] = {}
    for number, document in enumerate(documents, start=1):
        scenario_id = document.get("scenario_id")
        if not isinstance(scenario_id, str) or scenario_id in digests:
            raise PlaySetRefused(
                "PLAY_SET_INVALID",
                f"scenario {number}: its scenario_id is missing or is another's in the set",
            )
        digests[scenario_id] = scenario_digest(canonical_text(document))
    return play_set(project_id, digests)


async def register_play_set(
    store: ScenarioStorePort, registered: PlaySet, *, actor: str, at: datetime
) -> PlaySetRecord:
    """Register the set. The same set again is the first one's record, so a retry replays."""
    return await store.save_play_set(PlaySetRecord(registered, actor, at))


async def approve_play_set(
    store: ScenarioStorePort,
    digest: str,
    campaign: Campaign,
    *,
    exercise: str,
    actor: str,
    at: datetime,
) -> PlayApproval:
    """The owner's approval of a registered set for ``campaign``. The same approval again is the
    first one's record."""
    held = await store.get_play_set(digest)
    if held is None:
        raise PlaySetRefused("PLAY_SET_NOT_FOUND", f"no play set {digest}")
    if campaign.project_id != held.play_set.project_id:
        raise PlaySetRefused(
            "PLAY_SET_OF_ANOTHER_PROJECT",
            f"the set is Project {held.play_set.project_id}'s, and Campaign "
            f"{campaign.campaign_id} is {campaign.project_id}'s",
        )
    if campaign.state is CampaignState.COMPLETED:
        raise PlaySetRefused(
            "CAMPAIGN_ENDED",
            f"Campaign {campaign.campaign_id} has ended: a set is approved before what it evaluates",
        )
    asked = PlayApproval(campaign.campaign_id, digest, campaign.project_id, exercise, actor, at)
    approval = await store.save_play_approval(asked)
    if (approval.set_digest, approval.exercise) != (digest, exercise):
        raise PlaySetRefused(
            "CAMPAIGN_HAS_A_PLAY_SET",
            f"Campaign {campaign.campaign_id} has its one set already: {approval.set_digest}, for "
            f"{approval.exercise!r}",
        )
    return approval


async def rule_on_exercise(
    store: ScenarioStorePort, digest: str, campaign: Campaign, *, actor: str, at: datetime
) -> PlayApproval:
    """The owner has ruled on the exercise, which ends the set's protection. Refused while the
    Campaign runs: its outcomes are withheld until it ends, so nothing is there to rule on, and a
    set freed early could be played around its limits."""
    approval = await store.get_play_approval(campaign.campaign_id)
    if approval is None or approval.set_digest != digest:
        raise PlaySetRefused(
            "PLAY_APPROVAL_NOT_FOUND",
            f"set {digest} isn't approved for Campaign {campaign.campaign_id}",
        )
    if campaign.state is not CampaignState.COMPLETED:
        raise PlaySetRefused(
            "CAMPAIGN_RUNNING",
            f"Campaign {campaign.campaign_id} is {campaign.state.value}: the exercise is ruled on "
            "once it has ended",
        )
    return await store.save_exercise_ruling(campaign.campaign_id, ruled_by=actor, ruled_at=at)


async def protecting(store: ScenarioStorePort, project_id: str) -> list[PlayApproval]:
    """The approvals whose sets are protected on the Project, the earliest first."""
    return [a for a in await store.play_approvals(project_id) if a.protected]
