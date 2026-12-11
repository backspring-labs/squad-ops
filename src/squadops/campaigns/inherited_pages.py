"""The pages earlier Campaigns' accepted increments added to a product (SIP-0109 §24fa, #2997).

The accepted-page inventory (§24dq) is one Campaign's: it is folded from that Campaign's own
control log. A second Campaign on the same product starts with none, and no manifest names a page
an increment added (§24bv point 5), so its change request could reuse the anchor of a page an
earlier Campaign added. A page the build then never made would read held, where the app's
fallback renders the earlier page: #2783's failure, across Campaigns.

So a repository-backed proposal's launch reads the other Campaigns of its Project too: most are
earlier ones, and a rebase can put a younger one's merged work under the branch. A page is
inherited when the commit the Campaign's branch is based on carries the increment that recorded
it: the increment's commit, or the merge commit a sync recorded for its contribution (a squash
merge makes a new one), is in the base's history. That is ``unintegrated``'s reading of "carries",
against the Campaign's own base rather than the Project's integrated commit, which may have moved
since the branch was cut.

**An inherited page's ids are taken; its route is not judged.** A Campaign's own accepted pages
are opened again at every acceptance (§24dq). An inherited page isn't: the product's developers
may have changed or retired it since, and a record nobody can retire would then fail every
increment. Its regression is the product's own suite's to catch, which carries the criterion test
it was contributed with.

**A promotion written before §24dq records no pages.** The Campaign's own such row refuses its
next proposal (§24dr item 4). An earlier Campaign's can't: it would stop every later Campaign on
the product. It is counted, and the count is pinned on the launch block beside the pages, so the
record says the inherited list may be short.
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
    """What a launch pins of the earlier Campaigns' pages: each page as an inventory record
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

    ``carried`` says whether the base's history holds a commit. An increment a rebase dropped,
    because the commit it rebased onto already held its change, is read by that rebase's base.

    Raises:
        AcceptedPagesUnreadable: A carried promotion's inventory names no route or no anchor,
            naming its row. It is the only record of that page's anchor, so it is refused, never
            skipped."""
    pages: dict[str, dict] = {}
    unrecorded = 0
    for campaign in others:
        commits = dict(accepted_on_branch(campaign.log, campaign.intents))
        whole = [m for cycle, m in campaign.merges if cycle is None]
        for entry in campaign.log:
            cycle_id = entry.binding.get("cycle_id")
            if (
                entry.operation is not ControlOperation.PROMOTE
                or entry.outcome is not ControlOutcome.APPLIED
                or cycle_id not in commits
            ):
                continue
            held = [
                commits[cycle_id] or _rebased_onto(campaign.log, entry.binding["commit"]),
                *(m for cycle, m in campaign.merges if cycle == cycle_id),
                *whole,
            ]
            if not any([await carried(c) for c in held if c]):
                continue
            if ACCEPTED_PAGES not in entry.binding:
                unrecorded += 1
                continue
            try:
                records = page_inventory(entry.binding[ACCEPTED_PAGES])
            except AcceptedPagesUnreadable as e:
                raise AcceptedPagesUnreadable(
                    f"campaign {entry.campaign_id}'s promotion of {entry.target} (control-log row "
                    f"{entry.seq}, {entry.entry_id}), an earlier Campaign of this product: {e}"
                ) from e
            for route, ids in records.items():
                pages[route] = {"route": route, "anchor": ids[0], "testids": list(ids)}
    return InheritedPages(tuple(pages[r] for r in sorted(pages)), unrecorded)


def _rebased_onto(log: Iterable[ControlLogEntry], commit: str) -> str | None:
    """The base of the rebase that dropped ``commit``: the commit that already held its change."""
    current = commit
    for entry in log:
        if (
            entry.operation is not ControlOperation.BRANCH_REBASED
            or entry.outcome is not ControlOutcome.APPLIED
        ):
            continue
        replayed = dict(entry.binding.get("replayed") or ())
        if current in set(entry.binding.get("dropped") or ()):
            return entry.binding.get("base")
        current = replayed.get(current, current)
    return None
