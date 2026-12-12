"""The pages other Campaigns' accepted increments added to a product (SIP-0109 §24fa, #2997).

The accepted-page inventory (§24dq) is one Campaign's: it is folded from that Campaign's own
control log. A second Campaign on the same product starts with none, and no manifest names a page
an increment added (§24bv point 5), so its change request could reuse the anchor of a page an
earlier Campaign added. A page the build then never made would read held, where the app's
fallback renders the earlier page: #2783's failure, across Campaigns.

So a repository-backed proposal's launch reads the other Campaigns of its Project too: most are
earlier ones, and a rebase can put a younger one's merged work under the branch. A page is
inherited when the commit the Campaign's branch is based on carries the increment that recorded
it: one of the commits that held the increment is in the base's history. That is
``unintegrated``'s reading of "carries", against the Campaign's own base rather than the
Project's integrated commit, which may have moved since the branch was cut.

**Every commit that ever held the increment is a candidate** (the outside review of #3591,
2026-12-12). The other Campaign's branch may have been rebased since it promoted the increment,
and this Campaign's base may have been cut from, or merged with, any of the forms it took:
- the commit it was promoted as;
- each commit a later rebase replayed it as;
- the base of a rebase that dropped it, which already held its change;
- the merge commit a sync recorded for its contribution (a squash merge makes a new one).

A base that holds an early form and not the latest still holds the page.

**An inherited page's ids are taken; its route is not judged.** A Campaign's own accepted pages
are opened again at every acceptance (§24dq). An inherited page isn't: the product's developers
may have changed or retired it since, and a record nobody can retire would then fail every
increment. Its regression is the product's own suite's to catch, which carries the criterion test
it was contributed with.

**A promotion written before §24dq records no pages.** The Campaign's own such row refuses its
next proposal (§24dr item 4). Another Campaign's can't: it would stop every later Campaign on
the product. It is counted, the count is bound on the launch block beside the pages, and the
proposer is shown it: the list may be short, and the request says by how many.

**The launch binds these at drain** (``launch_requests.with_inherited_pages``), from the log its
head is read from, so the pages are the ones the tree the proposal is built on carries.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

from squadops.campaigns.close_contribution import accepted_on_branch
from squadops.campaigns.models import ControlLogEntry, ControlOperation, ControlOutcome
from squadops.campaigns.product_routes import (
    ACCEPTED_PAGES,
    AcceptedPagesUnreadable,
    page_inventory,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InheritedPages:
    """What a launch binds of the other Campaigns' pages: each page as an inventory record
    (``route``, ``anchor``, ``testids``), in route order, and how many carried promotions were
    written before §24dq and so record none."""

    pages: tuple[dict, ...] = ()
    unrecorded: int = 0


@dataclass(frozen=True)
class OtherCampaign:
    """Another Campaign of the Project, as the fold reads it: its log and launch intents, and
    the merge commits a sync recorded for its contributions, by cycle (``None``: the Campaign's
    whole contribution)."""

    campaign_id: str
    log: tuple[ControlLogEntry, ...]
    intents: tuple
    merges: tuple[tuple[str | None, str], ...] = ()


async def inherited_pages(
    others: Iterable[OtherCampaign], carried: Callable[[str], Awaitable[bool]]
) -> InheritedPages:
    """The pages ``others`` added that the Campaign's base carries. ``others`` come oldest first,
    so a later Campaign's record of a route replaces an earlier one's.

    ``carried`` says whether the base's history holds a commit, and raises when it can't tell:
    a read that failed is never a "no". A promotion is carried when the base holds any commit of
    its lineage (``_lineage``) or a merge commit recorded for it.

    Raises:
        AcceptedPagesUnreadable: A carried promotion's inventory names no route or no anchor,
            naming its row. It is the only record of that page's anchor, so it is refused, never
            skipped."""
    pages: dict[str, dict] = {}
    unrecorded = 0
    for campaign in others:
        increments = {cycle for cycle, _ in accepted_on_branch(campaign.log, campaign.intents)}
        whole = [m for cycle, m in campaign.merges if cycle is None]
        for at, entry in enumerate(campaign.log):
            cycle_id = entry.binding.get("cycle_id")
            if (
                entry.operation is not ControlOperation.PROMOTE
                or entry.outcome is not ControlOutcome.APPLIED
                or cycle_id not in increments
                or not entry.binding.get("commit")
            ):
                continue
            held = dict.fromkeys(
                [
                    *_lineage(campaign.log[at + 1 :], entry.binding["commit"]),
                    *(m for cycle, m in campaign.merges if cycle == cycle_id),
                    *whole,
                ]
            )
            if not await _any_carried(held, carried):
                continue
            if ACCEPTED_PAGES not in entry.binding:
                unrecorded += 1
                continue
            try:
                records = page_inventory(entry.binding[ACCEPTED_PAGES])
            except AcceptedPagesUnreadable as e:
                raise AcceptedPagesUnreadable(
                    f"campaign {entry.campaign_id}'s promotion of {entry.target} (control-log row "
                    f"{entry.seq}, {entry.entry_id}), another Campaign of this product: {e}"
                ) from e
            for route, ids in records.items():
                pages[route] = {"route": route, "anchor": ids[0], "testids": list(ids)}
    return InheritedPages(tuple(pages[r] for r in sorted(pages)), unrecorded)


async def _any_carried(commits: Iterable[str], carried: Callable[[str], Awaitable[bool]]) -> bool:
    for commit in commits:
        if commit and await carried(commit):
            return True
    return False


def _lineage(later: Iterable[ControlLogEntry], commit: str) -> tuple[str, ...]:
    """Every commit that held the increment promoted as ``commit``, in order, read from the rows
    ``later`` than its promotion: ``commit`` itself, each commit a rebase replayed it as, and,
    where a rebase dropped it, that rebase's base, which already held its change. Nothing follows
    a drop: the branch holds no commit of the increment's own after it."""
    held = [commit]
    for entry in later:
        if (
            entry.operation is not ControlOperation.BRANCH_REBASED
            or entry.outcome is not ControlOutcome.APPLIED
        ):
            continue
        if held[-1] in set(entry.binding.get("dropped") or ()):
            base = entry.binding.get("base")
            return (*held, base) if base else tuple(held)
        replayed = dict(entry.binding.get("replayed") or ()).get(held[-1])
        if replayed:
            held.append(replayed)
    return tuple(held)
