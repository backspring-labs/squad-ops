"""A reviewer's held-out evaluation, admitted and played (SIP-0113 §10ag, §10ak; #3535).

**Nothing new executes a play.** Each scenario is the request a Campaign's own scenario run builds
(``campaigns.scenario_runs``), asked for through the runtime's own remote-execution port, so the
queue, the worker, the place's pin and the provider are the ones a Campaign's plays use.

**The caller names, and the runtime reads.** A commissioning evaluation's commit and tree identity
are the Campaign's own promotion's. The tree is read from the Project's managed clone. No caller
sends a file, a commit for an accepted increment, or what a play counted as.

**The scenarios are held in memory while they wait,** and nowhere at rest but the queue, where each
stays until its play is settled (§10aj). So a runtime that restarts finishes the play it had asked
for, from the queue, and records the ones it hadn't as the machine's.

Here and not in ``squadops.execution``: no squad-side package may reach the held-out domain.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from squadops.campaigns.evaluator_trees import FileTree
from squadops.campaigns.models import CampaignState, ControlOperation, ControlOutcome
from squadops.campaigns.runner_acceptance import ProductTestSurface
from squadops.campaigns.scenario_runs import staged_text
from squadops.capabilities.operation_supply import (
    OperationSupplyError,
    SuppliedOperation,
    catalog_scenario_operation,
)
from squadops.core.lineage import new_id
from squadops.cycles.skillset_replay import supplied_vocabulary
from squadops.projects.configuration import baseline_tree
from squadops.projects.models import SourceUnavailable
from squadops.remote_execution.models import RemoteOperationRequest, Scenario
from squadops.remote_execution.scenario import ScenarioRefused, frozen_scenario, staged_revision
from squadops.remote_execution.workers import ORIGIN_EVALUATION, OperationOwner
from squadops.scenarios.held_out import (
    TRIAL,
    EvaluationKind,
    NotRun,
    PlayEvaluation,
    evidence_of,
    not_run,
    plan_of,
    play_of,
    play_task_id,
    refuse_while_protected,
    to_play,
)
from squadops.scenarios.play_sets import (
    MAX_SCENARIOS,
    PlayApproval,
    PlaySetRefused,
    evaluation_running,
    play_set_of,
    protecting,
)

if TYPE_CHECKING:
    from squadops.capabilities.skillsets import Skillset
    from squadops.ports.cycles.campaign_registry import CampaignRegistryPort
    from squadops.ports.cycles.cycle_registry import CycleRegistryPort
    from squadops.ports.cycles.project_registry import ProjectRegistryPort
    from squadops.ports.projects.source_repository import SourceRepositoryPort
    from squadops.ports.remote_execution import RemoteExecutionPort
    from squadops.ports.scenarios import ScenarioStorePort
    from squadops.remote_execution.registry import WorkerRegistry

logger = logging.getLogger(__name__)

_COMMIT = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class EvaluationRequest:
    """What a reviewer asks for. ``commit`` is a standalone evaluation's; a commissioning one names
    its Campaign and increment instead."""

    project_id: str
    set_digest: str
    scenarios: Sequence[Mapping[str, Any]]
    requested_by: str
    commit: str | None = None
    campaign_id: str | None = None
    increment_id: str | None = None
    retry_of: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class _Subject:
    """What is evaluated: a commit, the identity its tree must have when one was promoted, and the
    configuration revision and profile it is read at."""

    commit: str
    identity: str | None = None
    revision: int | None = None
    profile_at: tuple[str, int] | None = None


class HeldOutEvaluations:
    """Admits reviewers' evaluations and plays each to its end in this process."""

    def __init__(
        self,
        *,
        store: ScenarioStorePort,
        port: RemoteExecutionPort | None,
        registry: WorkerRegistry,
        projects: ProjectRegistryPort,
        repository: SourceRepositoryPort | None,
        campaigns: CampaignRegistryPort,
        cycles: CycleRegistryPort,
        catalog: Mapping[str, Skillset],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._port = port
        self._registry = registry
        self._projects = projects
        self._repository = repository
        self._campaigns = campaigns
        self._cycles = cycles
        self._catalog = catalog
        self._clock = clock
        self._running: dict[str, asyncio.Task[None]] = {}

    # ---------------------------------------------------------------- asking

    async def start(self, asked: EvaluationRequest) -> PlayEvaluation:
        """Admit ``asked``, record it as running and begin its plays. Returns at once.

        Raises :class:`PlaySetRefused` for one the rules refuse, before anything is recorded or
        queued."""
        kind = _kind_of(asked)
        approval = await self._set_for(asked, kind)
        frozen, operation = self._frozen(asked)
        held = await self._store.play_evaluations(asked.project_id)
        if any(e.running for e in held):
            raise evaluation_running(asked.project_id)
        playing = to_play(
            frozen,
            _counted_together(held, asked, kind),
            await self._allowance(asked, approval),
            increment_id=asked.increment_id,
            retry_of=asked.retry_of,
        )
        subject = await self._subject(asked)
        tree, place = await self._read(asked.project_id, subject)
        staged, not_staged = staged_text(tree.product)
        evaluation = PlayEvaluation(
            evaluation_id=new_id("hev"),
            project_id=asked.project_id,
            kind=kind,
            set_digest=asked.set_digest,
            commit=subject.commit,
            tree_identity=tree.identity,
            planned=plan_of({i: (s.digest, len(s.assertions)) for i, s in frozen.items()}, playing),
            requested_by=asked.requested_by,
            requested_at=self._clock(),
            campaign_id=asked.campaign_id,
            increment_id=asked.increment_id,
            retry_of=asked.retry_of,
            reason=asked.reason,
        )
        requests = {
            scenario_id: RemoteOperationRequest(
                contract=operation.contract,
                mode=operation.mode,
                provider=operation.provider,
                operation=operation.operation,
                location=operation.location,
                source_revision=staged_revision(staged),
                source_files=staged,
                scenario=frozen[scenario_id],
                task_id=play_task_id(evaluation.evaluation_id, scenario_id),
                dispatch_id=evaluation.evaluation_id,
                place=place,
            )
            for scenario_id in playing
        }
        await self._store.begin_play_evaluation(evaluation, counted=len(held))
        self._begin(evaluation, requests, not_staged)
        return evaluation

    async def _set_for(self, asked: EvaluationRequest, kind: EvaluationKind) -> PlayApproval | None:
        """The approval a commissioning evaluation runs under, or ``None`` for a standalone one,
        once the set is known to be the Project's, whole, and free to be used this way."""
        if kind is EvaluationKind.STANDALONE:
            refuse_while_protected(
                await protecting(self._store, asked.project_id), asked.project_id
            )
        held = await self._store.get_play_set(asked.set_digest)
        if held is None or held.play_set.project_id != asked.project_id:
            raise PlaySetRefused(
                "PLAY_SET_NOT_FOUND",
                f"Project {asked.project_id} has no play set {asked.set_digest}",
            )
        if len(asked.scenarios) > MAX_SCENARIOS or (
            play_set_of(asked.project_id, asked.scenarios).digest != asked.set_digest
        ):
            raise PlaySetRefused(
                "NOT_THE_PLAY_SET",
                f"the {len(asked.scenarios)} scenarios sent aren't the "
                f"{len(held.play_set.scenarios)} of the set they name",
            )
        if asked.campaign_id is None:
            return None
        approval = await self._store.get_play_approval(asked.campaign_id)
        if approval is None or approval.set_digest != asked.set_digest:
            raise PlaySetRefused(
                "PLAY_APPROVAL_NOT_FOUND",
                f"set {asked.set_digest} isn't approved for Campaign {asked.campaign_id}",
            )
        if not approval.protected:
            raise PlaySetRefused(
                "EXERCISE_RULED_ON",
                f"the owner has ruled on Campaign {asked.campaign_id}'s exercise, so nothing more "
                "counts for it",
            )
        return approval

    async def _allowance(self, asked: EvaluationRequest, approval: PlayApproval | None):
        """The owner's allowance; the trial's for a set not yet approved; and for one whose exercise
        was ruled on, as many plays as a diagnosis needs."""
        if approval is not None:
            return approval.allowance
        approvals = await self._store.play_approvals(asked.project_id)
        if any(a.set_digest == asked.set_digest for a in approvals):
            return None
        return TRIAL

    def _frozen(self, asked: EvaluationRequest) -> tuple[dict[str, Scenario], SuppliedOperation]:
        """Each scenario frozen against the vocabulary this deployment's provider reads, and the
        operation that plays it. A scenario that can't be read is named by its id alone: why quotes
        it, and its holder can read why where the scenario is."""
        if self._port is None:
            raise PlaySetRefused("NOT_PLAYABLE", "this runtime binds no remote execution")
        try:
            operation = catalog_scenario_operation(self._catalog)
        except OperationSupplyError as e:
            raise PlaySetRefused("NOT_PLAYABLE", str(e)) from e
        vocabulary = supplied_vocabulary(self._catalog, operation.skillset, operation.contract)
        frozen, unread = {}, []
        for document in asked.scenarios:
            try:
                scenario = frozen_scenario(document, vocabulary)
            except ScenarioRefused as e:
                unread.append(f"{document.get('scenario_id')} ({len(e.defects)} defects)")
            else:
                frozen[scenario.scenario_id] = scenario
        if unread:
            raise PlaySetRefused(
                "SCENARIO_UNREADABLE",
                f"this deployment's provider can't read {', '.join(unread)}: "
                "`squadops scenarios plays check` says why, where the files are",
            )
        return frozen, operation

    async def _subject(self, asked: EvaluationRequest) -> _Subject:
        if asked.campaign_id is None:
            return _Subject(asked.commit or "")
        campaign = await self._campaigns.get_campaign(asked.campaign_id)
        for entry in await self._campaigns.control_log(asked.campaign_id):
            binding = entry.binding
            if (
                entry.operation is not ControlOperation.PROMOTE
                or entry.outcome is not ControlOutcome.APPLIED
                or not (binding.get("cycle_id") and binding.get("commit"))
            ):
                continue
            cycle = await self._cycles.get_cycle(binding["cycle_id"])
            if cycle.increment_id == asked.increment_id and cycle.source_context is not None:
                context = cycle.source_context
                revision = context.development_configuration_revision
                return _Subject(
                    binding["commit"],
                    binding["identity"],
                    revision,
                    (context.pinned_commit, revision),
                )
        raise PlaySetRefused(
            "INCREMENT_NOT_ACCEPTED",
            f"Campaign {campaign.campaign_id} has promoted no increment {asked.increment_id} of a "
            "repository-backed Project",
        )

    async def _read(self, project_id: str, subject: _Subject) -> tuple[_Tree, str]:
        """The product at the subject's commit, less its tests, and the place it plays on."""
        if self._repository is None:
            raise PlaySetRefused("NOT_PLAYABLE", "this runtime has no managed clone to read")
        project = await self._projects.get_project(project_id)
        configuration = await self._projects.get_development_configuration(
            project_id, subject.revision
        )
        if project.source is None or not configuration.pinned_place:
            raise PlaySetRefused(
                "NOT_PLAYABLE", f"Project {project_id} pins no place, so nothing plays it"
            )
        try:
            checkout = await baseline_tree(
                self._repository,
                project_id,
                project.source.repo_uri,
                project.source.base_ref,
                subject.commit,
            )
        except SourceUnavailable as e:
            if e.reason != "read":
                raise PlaySetRefused("SOURCE_UNAVAILABLE", str(e)) from e
            raise PlaySetRefused(
                "COMMIT_NOT_HELD",
                f"Project {project_id}'s repository holds no commit {subject.commit}",
            ) from e
        whole = FileTree.of(checkout.files)
        if subject.identity is not None and whole.identity != subject.identity:
            raise PlaySetRefused(
                "ACCEPTED_TREE_MISMATCH",
                f"the tree at {subject.commit} isn't the one its promotion recorded",
            )
        if checkout.capability_gaps:
            raise PlaySetRefused(
                "NOT_PLAYABLE",
                "a play can't carry the tree: " + "; ".join(checkout.capability_gaps),
            )
        surface = ProductTestSurface.of(
            await self._projects.get_derived_profile(project_id, at=subject.profile_at), ()
        )
        product = FileTree.of({p: c for p, c in checkout.files.items() if not surface.is_test(p)})
        return _Tree(whole.identity, product), configuration.pinned_place

    # ---------------------------------------------------------------- playing

    async def resume(self) -> int:
        """Take up each evaluation the last process left running, and say how many. A play it had
        asked for is still in the queue and is waited for again. The scenarios it hadn't asked for
        went with it, and each is recorded as the machine's."""
        left = [e for e in await self._store.play_evaluations() if e.running]
        for evaluation in left:
            requests = {}
            for summary in await self._registry.operations_owned(
                ORIGIN_EVALUATION, evaluation.evaluation_id, limit=MAX_SCENARIOS, offset=0
            ):
                queued = await self._registry.operation(summary.operation_id)
                requests[queued.request.scenario.scenario_id] = queued.request
            self._begin(evaluation, requests, None)
        return len(left)

    async def wait(self, evaluation_id: str) -> None:
        """Until the evaluation this process is playing has ended. A no-op for any other."""
        task = self._running.get(evaluation_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def stop(self) -> None:
        """Stop playing. Each evaluation stays recorded as running, for ``resume``."""
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _begin(
        self,
        evaluation: PlayEvaluation,
        requests: Mapping[str, RemoteOperationRequest],
        not_staged: Collection[str] | None,
    ) -> None:
        name = evaluation.evaluation_id
        task = asyncio.create_task(self._play(evaluation, requests, not_staged), name=name)
        self._running[name] = task
        task.add_done_callback(lambda _t: self._running.pop(name, None))

    async def _play(
        self,
        evaluation: PlayEvaluation,
        requests: Mapping[str, RemoteOperationRequest],
        not_staged: Collection[str] | None,
    ) -> None:
        """Each play in turn: asked for, recorded with its evidence, and only then withheld in the
        queue. So a runtime that stops anywhere here leaves nothing unread."""
        evaluation_id = evaluation.evaluation_id
        owner = OperationOwner.evaluation(evaluation_id)
        broken = False
        try:
            for planned in evaluation.waiting:
                request, evidence = requests.get(planned.scenario_id), None
                if request is None or broken:
                    why = NotRun.RUNTIME_ERROR if broken else NotRun.RUNTIME_RESTARTED
                    play = not_run(planned, why, self._clock())
                else:
                    try:
                        result = await self._port.run_operation(request, owner)  # type: ignore[union-attr]
                    except Exception as e:  # noqa: BLE001 - recorded as the machine's
                        # Its kind alone: an error's words can quote the request.
                        logger.error(
                            "held_out_play_not_run",
                            extra={"evaluation_id": evaluation_id, "error": type(e).__name__},
                        )
                        broken = True
                        play = not_run(planned, NotRun.RUNTIME_ERROR, self._clock())
                    else:
                        play = play_of(planned, result, self._clock())
                        evidence = evidence_of(request, result, not_staged=not_staged)
                await self._store.save_held_out_play(evaluation_id, play, evidence)
                await self._registry.withhold_results(evaluation_id)
            # Every play is recorded. One the wait gave up on may still answer: its owner's end
            # stops it, and withholds what it sends (``WorkerRegistry._save``).
            await self._registry.cancel_owned(
                ORIGIN_EVALUATION, evaluation_id, because="its evaluation ended", final=True
            )
            await self._registry.withhold_results(evaluation_id)
            await self._store.end_play_evaluation(evaluation_id, self._clock())
        except Exception as e:  # noqa: BLE001 - left running, for the next start to take up
            logger.error(
                "held_out_evaluation_stopped",
                extra={"evaluation_id": evaluation_id, "error": type(e).__name__},
            )


@dataclass(frozen=True)
class _Tree:
    identity: str
    product: FileTree


def _kind_of(asked: EvaluationRequest) -> EvaluationKind:
    bound = (asked.campaign_id is not None, asked.increment_id is not None)
    if all(bound) and asked.commit is None:
        if (asked.retry_of is not None) != bool(asked.reason.strip()):
            raise PlaySetRefused("EVALUATION_INVALID", "a repeat names what it repeats, and why")
        return EvaluationKind.COMMISSIONING
    if any(bound) or asked.retry_of is not None or asked.commit is None:
        raise PlaySetRefused(
            "EVALUATION_INVALID",
            "an evaluation names a Campaign and its accepted increment, or a commit and neither: "
            "an accepted increment's commit is read from its promotion, and only one is repeated",
        )
    if not _COMMIT.fullmatch(asked.commit):
        raise PlaySetRefused("EVALUATION_INVALID", "a commit is its whole id, 40 hex digits")
    return EvaluationKind.STANDALONE


def _counted_together(
    held: Sequence[PlayEvaluation], asked: EvaluationRequest, kind: EvaluationKind
) -> list[PlayEvaluation]:
    """The Campaign's commissioning evaluations, or the set's standalone ones: neither is counted
    against the other."""
    return [
        e
        for e in held
        if e.kind is kind
        and e.set_digest == asked.set_digest
        and e.campaign_id == asked.campaign_id
    ]


async def outcomes_withheld(campaigns: CampaignRegistryPort, evaluation: PlayEvaluation) -> bool:
    """Whether only the owner may read the evaluation's outcomes: a commissioning one's, until its
    Campaign has ended (design §4.6)."""
    if evaluation.campaign_id is None:
        return False
    campaign = await campaigns.get_campaign(evaluation.campaign_id)
    return campaign.state is not CampaignState.COMPLETED
