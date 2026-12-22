"""The held-out scenario store's port (SIP-0113 §4.1; #2413).

A store of its own, in the runtime API's Postgres: never the artifact vault, which is where squad
tasks' inputs come from. It persists; the rules that decide what it may hold are
``squadops.scenarios.suites``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from squadops.scenarios.evaluation import EvaluationRecord, QualityRemeasure
from squadops.scenarios.evidence import ScenarioEvidence
from squadops.scenarios.held_out import HeldOutPlay, PlayEvaluation
from squadops.scenarios.models import CampaignSuitePin, SuiteRecord
from squadops.scenarios.play_sets import PlayApproval, PlaySetRecord
from squadops.scenarios.runner import DeclaredStart, RouteRequest, TreeEvaluation

if TYPE_CHECKING:  # the plan is the campaigns side's; the port only carries it
    from squadops.campaigns.seed_plan import SeedPlan


class ScenarioStorePort(ABC):
    @abstractmethod
    async def save_suite(self, record: SuiteRecord) -> None:
        """Insert or replace the record under its digest."""

    @abstractmethod
    async def get_suite(self, digest: str) -> SuiteRecord | None: ...

    @abstractmethod
    async def list_suites(self) -> list[SuiteRecord]:
        """Every stored suite, the newest draft first."""

    @abstractmethod
    async def save_pin(self, pin: CampaignSuitePin) -> None:
        """Write a campaign's pin. A campaign is pinned once."""

    @abstractmethod
    async def get_pin(self, campaign_id: str) -> CampaignSuitePin | None: ...

    @abstractmethod
    async def save_evaluation(self, record: EvaluationRecord) -> None:
        """Write an evaluation run's record (#2415). A record is written once."""

    @abstractmethod
    async def get_evaluation(self, evaluation_id: str) -> EvaluationRecord | None: ...

    @abstractmethod
    async def evaluations_for_cycle(self, cycle_id: str) -> list[EvaluationRecord]:
        """A cycle's evaluation runs, the earliest first: a cycle can be evaluated more than once."""

    @abstractmethod
    async def evaluations_for_calibration_record(self, record_id: str) -> list[EvaluationRecord]:
        """A repository-backed Campaign's baseline readings of its calibration record's commit
        (SIP-0113 §10l), the earliest first. A record is read once, but a second suite reads it
        again, as it would a cycle."""

    @abstractmethod
    async def save_remeasure(self, remeasure: QualityRemeasure) -> None:
        """Write one re-measure (§10j, §10n ruling 1), apart from every evaluation record. The
        same evaluation, series and round again is refused: a series is written once."""

    @abstractmethod
    async def remeasures_for_cycle(self, cycle_id: str) -> list[QualityRemeasure]:
        """The cycle's re-measures, by series, then round."""

    @abstractmethod
    async def save_evidence(self, evaluation_id: str, evidence: Sequence[ScenarioEvidence]) -> None:
        """Keep each failed or blocked page scenario's evidence for its evaluation (SIP-0113 §10p
        ruling 8), once per scenario: held out, in the store's own table, never the vault."""

    @abstractmethod
    async def evidence_for(self, evaluation_id: str) -> list[ScenarioEvidence]:
        """The evaluation's evidence, by scenario. Read under ``scenarios:review`` alone."""

    @abstractmethod
    async def purge_evidence(self, before: datetime) -> int:
        """Delete the evidence of every evaluation made before ``before``, held-out plays'
        included, and say how many scenarios' it was: the line's cut purges what the line kept (§10p ruling 8, cut step 8)."""

    @abstractmethod
    async def save_play_set(self, record: PlaySetRecord) -> PlaySetRecord:
        """Register a held-out play set (§10ai), and return the record held under its digest: this
        one, or the earlier one of the same set. A registered set is never replaced."""

    @abstractmethod
    async def get_play_set(self, digest: str) -> PlaySetRecord | None: ...

    @abstractmethod
    async def list_play_sets(self, project_id: str | None = None) -> list[PlaySetRecord]:
        """Every registered set, or one Project's, the newest first."""

    @abstractmethod
    async def save_play_approval(self, approval: PlayApproval) -> PlayApproval:
        """Write the owner's approval of a set for a Campaign, and return the one the Campaign
        holds: this one, or the one it already had, unchanged. A Campaign has one.

        Raises ``PlaySetRefused`` (``EVALUATION_RUNNING``) for a new one while an evaluation of its
        Project runs, so none crosses into the protected period (§10ak)."""

    @abstractmethod
    async def get_play_approval(self, campaign_id: str) -> PlayApproval | None: ...

    @abstractmethod
    async def play_approvals(self, project_id: str) -> list[PlayApproval]:
        """A Project's approvals, the earliest first."""

    @abstractmethod
    async def save_exercise_ruling(
        self, campaign_id: str, *, ruled_by: str, ruled_at: datetime
    ) -> PlayApproval:
        """Record that the owner has ruled on the Campaign's exercise, once: a second ruling
        returns the first. Raises ``ValueError`` for a Campaign with no approval."""

    @abstractmethod
    async def begin_play_evaluation(self, evaluation: PlayEvaluation, *, counted: int) -> None:
        """Record an admitted held-out evaluation as running (§10ak). ``counted`` is how many of its
        Project's evaluations its admission read.

        Raises ``PlaySetRefused`` when that has changed since: ``EVALUATION_RUNNING`` for one that
        runs now or has run meanwhile, ``SET_PROTECTED`` for a standalone one when an approval of
        the Project has begun to protect a set."""

    @abstractmethod
    async def save_held_out_play(
        self, evaluation_id: str, play: HeldOutPlay, evidence: Mapping[str, Any] | None
    ) -> None:
        """Record one of the evaluation's plays and its evidence, once: a second write of the same
        play is left out."""

    @abstractmethod
    async def end_play_evaluation(self, evaluation_id: str, ended_at: datetime) -> None: ...

    @abstractmethod
    async def get_play_evaluation(self, evaluation_id: str) -> PlayEvaluation | None: ...

    @abstractmethod
    async def play_evaluations(self, project_id: str | None = None) -> list[PlayEvaluation]:
        """Every held-out evaluation, or one Project's, the earliest first."""

    @abstractmethod
    async def held_out_evidence(self, evaluation_id: str) -> dict[str, dict[str, Any]]:
        """Each play's evidence, by scenario id. A purge takes it (``purge_evidence``)."""


class ScenarioRunnerPort(ABC):
    """The scenario runner (SIP-0113 §4.1, A3): in the sandbox service, outside every squad
    agent's container. A scenario's steps reach it in the request, and it holds them in memory."""

    @abstractmethod
    async def evaluate_tree(
        self,
        *,
        tree: Mapping[str, bytes | str],
        tree_identity: str,
        executable: Collection[str],
        stack: str | None,
        declared: DeclaredStart | None,
        scenarios: Sequence[Mapping[str, Any]],
        environment: Mapping[str, str],
        pages: Sequence[str],
        seed: SeedPlan | None = None,
        routes: Sequence[RouteRequest] = (),
        lint_stack: str | None = None,
        lint_only: bool = False,
    ) -> TreeEvaluation:
        """Stand the tree up in a disposable copy and run the scenarios against it.
        ``declared`` is a non-blueprint Project's start (contract 7). Without one, the
        ``stack``'s environment contract starts it. ``environment`` is the owner-approved
        evaluation secrets, resolved (Q40), and is never written anywhere. ``pages`` are the
        declared pages Lighthouse and axe measure before any scenario runs (§4.2, #2416).
        ``seed``, when given, is §10j's: a second instance of the tree, seeded through its own API
        and measured on every page the plan names (``quality_seeded``). ``routes``, when given,
        are client routes read by the browser after the scenarios, at the declared UI base, each
        one's test ids returned (``TreeEvaluation.routes``, SIP-0109 §24co). ``lint_stack``, when
        given with a ``declared`` start, is the scaffold blueprint the product was made from: its
        tree is linted by that blueprint's rule set, #1937's (SIP-0113 §10l). Without it, a declared
        product's lint is ``not_a_scaffold_stack``. ``lint_only`` asks for that lint alone, of a
        blueprint product that can't be started: nothing is copied or started, and the answer is
        ``started`` False with its ``lint``."""
