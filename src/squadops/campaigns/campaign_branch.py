"""A repository-backed Campaign's accepted tree is a branch in the managed clone (SIP-0109 §24bv
point 2, §24cd points 1 and 2).

The branch is ``refs/squadops/campaign/<campaign_id>`` in the Project's managed clone. It starts at
the calibration record's commit, and it moves only by promotion, to each accepted increment's
captured commit in order, or by a rebase onto the commit its Project reconciled (§24bv point 4,
``squadops.campaigns.branch_rebase``).

**The control log is the authority, and the ref is its projection** (§24cd point 2). A ref can't
join the registry's transaction, so:
1. the PROMOTE row commits first, with the commit beside the tree's identity
   (``AcceptedTree.commit``);
2. the ref then follows it by compare-and-swap, from the commit the row replaced;
3. a ref that disagrees with its campaign's row is moved to the row, at startup and on the
   sweep's interval. A process can stop between steps 1 and 2, and a follow can fail.

Everything that reads the head reads the row (:func:`head`), never the ref.

**An increment is promoted only from its own capture** (contract 3). Its run's delivery captured
the candidate as one commit on the commit it seeded, and recorded both mappings. The promotion
takes that commit only when its parent is the head, so the branch holds the accepted increments
in order. A capture built on any other commit is refused, and the campaign escalates naming it.
A failed increment's capture stays at its own ref (``refs/squadops/<cycle>/<run>``), off the
branch, as evidence (§7.5).

Nothing here pushes. The Campaign's review request is pushed by the supervisor, as an operator's
act, never by the deploy (§24ci (b)).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from squadops.campaigns.models import (
    AcceptedTree,
    Campaign,
    CampaignError,
    ControlLogEntry,
    ControlOperation,
    ControlOutcome,
)

if TYPE_CHECKING:
    from squadops.campaigns.inherited_pages import InheritedPages
    from squadops.cycles.models import ArtifactRef
    from squadops.ports.cycles.campaign_registry import CampaignRegistryPort
    from squadops.ports.cycles.project_registry import ProjectRegistryPort
    from squadops.ports.projects.source_repository import SourceRepositoryPort

logger = logging.getLogger(__name__)


def campaign_ref(campaign_id: str) -> str:
    """Where a campaign's branch is kept in the managed clone: our namespace, which no fetch
    writes or prunes."""
    return f"refs/squadops/campaign/{campaign_id}"


@dataclass(frozen=True)
class CampaignHead:
    """The head of a campaign's branch, as its control log records it (§24cd point 1): what the
    next increment is pinned at and compared against."""

    commit: str
    tree_identity: str
    #: The source verification of the increment whose promotion made this the head: the next
    #: increment's regression baseline (§24bv point 3). ``None`` at the calibration record's
    #: commit, whose baseline is the record's inherited one.
    previous_verification_ref: str | None


class NoCampaignHead(CampaignError):
    """The campaign's accepted tree names no commit: a sample application's, one not promoted
    yet, or a record promoted before the branch existed. An increment needing a head is refused,
    never given a default."""


class PromotionRefused(CampaignError):
    """An increment the cycle accepted can't be promoted onto the branch, and why. Nothing was
    written: the accepted tree and the branch stay where they were (§7.5)."""


def head(campaign: Campaign, log: Iterable[ControlLogEntry]) -> CampaignHead:
    """The head of ``campaign``'s branch, read from its row and its control log, never from the
    clone's ref.

    Raises:
        NoCampaignHead: The accepted tree names no commit.
    """
    accepted = campaign.accepted
    if accepted is None or accepted.commit is None:
        raise NoCampaignHead(
            f"campaign {campaign.campaign_id}'s accepted tree names no commit, so it has no "
            "campaign branch to build on (SIP-0109 §24bv point 2)"
        )
    verification = None
    for entry in log:
        if (
            entry.operation in _MOVES_THE_HEAD
            and entry.outcome is ControlOutcome.APPLIED
            and entry.binding.get("commit") == accepted.commit
        ):
            verification = entry.binding.get("verification_ref")
    return CampaignHead(accepted.commit, accepted.identity, verification)


#: The rows that make a commit the branch's head, each naming the verification that made it: a
#: promotion's run, or a rebase's own verification of the rebased head (§24bv point 4). A rebase
#: whose head is the reconciled commit itself (the owner's merge, §24cd point 4) names none: that
#: commit's baseline is the Project's inherited one.
_MOVES_THE_HEAD = (ControlOperation.PROMOTE, ControlOperation.BRANCH_REBASED)


@dataclass(frozen=True)
class BranchBase:
    """The upstream commit a campaign's branch is built on, and the Development Configuration
    revision its head was verified at: the calibration record's, until a rebase moves both."""

    commit: str
    revision: int


def branch_base(log: Iterable[ControlLogEntry]) -> BranchBase | None:
    """Where ``log``'s campaign branch is based (§24bv point 4), from its last applied row that set
    it: the calibration record's promotion, or a rebase. ``None`` for a campaign with no branch."""
    base = None
    for entry in log:
        if entry.outcome is not ControlOutcome.APPLIED:
            continue
        b = entry.binding
        if entry.operation is ControlOperation.BRANCH_REBASED:
            base = BranchBase(b["base"], int(b["development_configuration_revision"]))
        elif (
            entry.operation is ControlOperation.PROMOTE
            and b.get("calibration_record_id")
            and b.get("commit")
        ):
            base = BranchBase(b["commit"], int(b["development_configuration_revision"]))
    return base


@dataclass(frozen=True)
class BranchPromotion:
    """What an increment's promotion onto the branch commits: the tree it makes the accepted one,
    the commit the branch held before it, and the run's source verification."""

    accepted: AcceptedTree
    parent: str
    verification_ref: str


class CampaignBranch:
    """The campaign branch's reads and moves, over the Project's mappings and its managed
    clone."""

    def __init__(self, *, projects: ProjectRegistryPort, repository: SourceRepositoryPort) -> None:
        self._projects = projects
        self._repository = repository

    async def promotion(
        self, campaign: Campaign, cycle_id: str, run_id: str, run_artifacts: list[ArtifactRef]
    ) -> BranchPromotion:
        """The promotion of run ``run_id``'s captured change onto ``campaign``'s branch, read
        before anything is written. A replay, after a restart between the promotion and the
        decision, finds the capture already the head and promotes the same tree again.

        Raises:
            PromotionRefused: The campaign has no head; the run captured nothing, or recorded no
                verification; or the capture's parent isn't the head.
        """
        # deferred (pair): squadops.projects imports this package at load (workspaces' FileTree)
        from squadops.projects.verification import SOURCE_VERIFICATION_TYPE

        # deferred (pair): squadops.projects imports this package at load
        from squadops.projects.workspaces import captured_change

        try:
            at = head(campaign, ())
        except NoCampaignHead as e:
            raise PromotionRefused(str(e)) from e
        mappings = await self._projects.source_mappings(campaign.project_id)
        try:
            capture = captured_change(mappings, cycle_id, run_id)
        except ValueError as e:
            raise PromotionRefused(str(e)) from e
        if capture is None:
            raise PromotionRefused(
                f"run {run_id} of cycle {cycle_id} captured no change: only a change the "
                "product's own checks accepted is promoted onto the campaign branch"
            )
        if at.commit not in (capture.parent, capture.commit):
            raise PromotionRefused(
                f"cycle {cycle_id}'s capture {capture.commit[:12]} was built on "
                f"{capture.parent[:12]}, and the campaign branch's head is {at.commit[:12]}: only "
                "a change built on the head follows it (SIP-0109 §24bv point 2)"
            )
        verifications = sorted(
            (r for r in run_artifacts if r.artifact_type == SOURCE_VERIFICATION_TYPE),
            key=lambda r: str(r.created_at),
        )
        if not verifications:
            raise PromotionRefused(
                f"run {run_id} of cycle {cycle_id} recorded no source verification: a capture is "
                "promoted with the checks that accepted it"
            )
        return BranchPromotion(
            accepted=AcceptedTree(capture.tree_identity, cycle_id, commit=capture.commit),
            parent=capture.parent,
            verification_ref=verifications[-1].artifact_id,
        )

    async def inherited_pages(
        self, campaign: Campaign, log: Iterable[ControlLogEntry], campaigns: CampaignRegistryPort
    ) -> InheritedPages:
        """§24fa (#2997): the pages other Campaigns of ``campaign``'s product added that its
        branch's base carries, for the proposal a launch is about to bind (``log`` is the log the
        launch read its head from, so the base is the one that head is on). None for a Campaign
        with no branch yet.

        **A read that fails is never "not carried".** The base is read first, so it is known to
        be held. After that a commit isn't carried only on the clone's own answer: it holds no
        such commit, as with a Campaign that was aborted and whose branch is gone, or the
        recorded value isn't a commit id. Anything else raises, and the launch is repeated.

        Raises:
            AcceptedPagesUnreadable: A carried promotion's inventory can't be read
                (``inherited_pages.inherited_pages``).
            SourceUnavailable: The clone can't read the base or a commit's history. Nothing is
                bound, and the next drain repeats the launch."""
        # deferred (pair): inherited_pages reads close_contribution, which imports this module
        from squadops.campaigns.inherited_pages import (
            InheritedPages,
            OtherCampaign,
            inherited_pages,
        )

        # deferred (pair): squadops.projects imports this package at load
        from squadops.projects.models import NOT_A_COMMIT, UNKNOWN_COMMIT, SourceUnavailable

        base = branch_base(log)
        if base is None:
            return InheritedPages()
        contributions = await self._projects.contributions(campaign.project_id)
        by_cycle = tuple(
            (c.cycle_id, c.integrated_commit)
            for c in contributions
            if not c.campaign_id and c.integrated_commit
        )
        others = []
        listed = await campaigns.list_campaigns(campaign.project_id)
        for other in sorted(listed, key=lambda c: c.created_at):
            # Every other Campaign, not only the older ones: a rebase can move this branch onto
            # a commit that holds a younger Campaign's merged work. The base's history decides.
            if other.campaign_id == campaign.campaign_id:
                continue
            whole = tuple(
                (None, c.integrated_commit)
                for c in contributions
                if c.campaign_id == other.campaign_id and c.integrated_commit
            )
            others.append(
                OtherCampaign(
                    other.campaign_id,
                    tuple(await campaigns.control_log(other.campaign_id)),
                    tuple(await campaigns.launch_intents(other.campaign_id)),
                    (*by_cycle, *whole),
                )
            )
        base_read = False

        async def carried(commit: str) -> bool:
            nonlocal base_read
            if not base_read:
                # The base against itself, once: held and readable, or this raises. After it,
                # the clone naming a commit it doesn't hold is naming the candidate.
                await self._repository.is_ancestor(campaign.project_id, base.commit, base.commit)
                base_read = True
            try:
                return bool(
                    await self._repository.is_ancestor(campaign.project_id, commit, base.commit)
                )
            except SourceUnavailable as e:
                if e.reason not in (UNKNOWN_COMMIT, NOT_A_COMMIT):
                    raise
                return False

        return await inherited_pages(others, carried)

    async def follow(self, campaign: Campaign, *, previous: str | None) -> None:
        """Move the branch's ref to the head ``campaign``'s row now records, after that row has
        committed: a compare-and-swap from ``previous``, the commit the row replaced (``None``
        creates the branch). A ref already at the head is a replayed promotion's, or the
        re-sync's. Any other refusal or failure is logged and never raised: the row is the
        authority, and :meth:`resync` moves the ref to it on the sweep's next pass."""
        # deferred (pair): squadops.projects imports this package at load
        from squadops.projects.models import RefMoved, SourceUnavailable

        accepted = campaign.accepted
        if accepted is None or accepted.commit is None:
            return
        try:
            await self._repository.update_ref(
                campaign.project_id,
                campaign_ref(campaign.campaign_id),
                new_commit=accepted.commit,
                expected_commit=previous,
            )
        except RefMoved as moved:
            if moved.held != accepted.commit:
                logger.error(
                    "campaign_branch_behind_its_row",
                    extra={
                        "campaign_id": campaign.campaign_id,
                        "held": moved.held,
                        "row": accepted.commit,
                    },
                )
        except SourceUnavailable:
            logger.exception(
                "campaign_branch_not_moved",
                extra={"campaign_id": campaign.campaign_id, "commit": accepted.commit},
            )

    async def resync(self, campaigns: CampaignRegistryPort) -> list[str]:
        """Each repository-backed campaign whose ref disagrees with its row is moved to the row
        (§24cd point 2). The ref is read before the row, so a promotion committing in between
        is never undone: the row read is never older than the ref. One that can't be moved is
        logged and does not stop the rest. Returns the campaigns moved."""
        # deferred (pair): squadops.projects imports this package at load
        from squadops.projects.models import RefMoved

        moved = []
        for project in await self._projects.list_projects():
            if project.source is None:
                continue
            for listed in await campaigns.list_campaigns(project.project_id):
                if listed.accepted is None or listed.accepted.commit is None:
                    continue
                ref = campaign_ref(listed.campaign_id)
                try:
                    held = await self._repository.ref_commit(project.project_id, ref)
                    row = (await campaigns.get_campaign(listed.campaign_id)).accepted
                    if row is None or row.commit is None or row.commit == held:
                        continue
                    await self._repository.update_ref(
                        project.project_id, ref, new_commit=row.commit, expected_commit=held
                    )
                except RefMoved:
                    logger.info(
                        "campaign_branch_moved_meanwhile", extra={"campaign_id": listed.campaign_id}
                    )
                    continue
                except Exception:
                    logger.exception(
                        "campaign_branch_resync_failed", extra={"campaign_id": listed.campaign_id}
                    )
                    continue
                logger.warning(
                    "campaign_branch_resynced",
                    extra={"campaign_id": listed.campaign_id, "from": held, "to": row.commit},
                )
                moved.append(listed.campaign_id)
        return moved
