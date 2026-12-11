"""SIP-0109 §24fa (#2997): the pages other Campaigns of a product added, read for a proposal.

The accepted-page inventory is one Campaign's (§24dq). These are the fold that reads the others:
which of their promotions the new Campaign's base carries, what a promotion from before the
inventory counts as, and what an unreadable record does. The launch that pins the result is
``test_campaign_branch``'s, and the rails that read it ``test_strategy_propose_product_increment``'s.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

from squadops.campaigns.inherited_pages import InheritedPages, OtherCampaign, inherited_pages
from squadops.campaigns.models import ControlOperation, CycleKind
from squadops.campaigns.product_routes import AcceptedPagesUnreadable
from tests.unit.campaigns.test_accepted_pages import _page, _promotion

_MERGE, _BASE = "d" * 40, "b" * 40
_TOTALS = _page("/totals", "totals-view", "totals-row")


def _commit(seq: int) -> str:
    return f"{seq:040x}"


def _other(campaign_id: str, *rows, merges=()) -> OtherCampaign:
    """Another Campaign of the product: ``rows`` are its control log, and every promotion's cycle
    was launched as an increment."""
    log = tuple(dataclasses.replace(r, campaign_id=campaign_id) for r in rows)
    intents = tuple(
        SimpleNamespace(cycle_id=r.binding["cycle_id"], cycle_kind=CycleKind.INCREMENT)
        for r in log
        if r.operation is ControlOperation.PROMOTE
    )
    return OtherCampaign(campaign_id, log, intents, tuple(merges))


def _rebase(seq: int, *, dropped=(), replayed=()) -> object:
    """A rebase of the other Campaign's branch onto ``_BASE``, as ``branch_rebase`` records it."""
    return dataclasses.replace(
        _promotion(seq),
        operation=ControlOperation.BRANCH_REBASED,
        binding={
            "base": _BASE,
            "development_configuration_revision": 1,
            "dropped": list(dropped),
            "replayed": [list(pair) for pair in replayed],
        },
    )


async def _read(others, carried: set[str]) -> InheritedPages:
    async def holds(commit: str) -> bool:
        return commit in carried

    return await inherited_pages(others, holds)


@pytest.mark.parametrize(
    ("rows", "merges", "carried", "pages"),
    [
        ([_promotion(1, [_TOTALS])], (), {_commit(1)}, (_TOTALS,)),
        ([_promotion(1, [_TOTALS])], (), {_commit(2)}, ()),
        # A squash merge makes a new commit: the sync's record of it is what the base holds.
        ([_promotion(1, [_TOTALS])], ((None, _MERGE),), {_MERGE}, (_TOTALS,)),
        ([_promotion(1, [_TOTALS])], (("cyc_1", _MERGE),), {_MERGE}, (_TOTALS,)),
        ([_promotion(1, [_TOTALS])], (("cyc_9", _MERGE),), {_MERGE}, ()),
        # A rebase replayed the increment as a new commit, and the base holds that one.
        (
            [_promotion(1, [_TOTALS]), _rebase(2, replayed=[(_commit(1), _commit(7))])],
            (),
            {_commit(7)},
            (_TOTALS,),
        ),
        # A rebase dropped it: the commit it rebased onto already held its change.
        ([_promotion(1, [_TOTALS]), _rebase(2, dropped=[_commit(1)])], (), {_BASE}, (_TOTALS,)),
        ([_promotion(1, [_TOTALS]), _rebase(2, dropped=[_commit(1)])], (), {_commit(1)}, ()),
    ],
    ids=[
        "its commit is in the base",
        "its commit isn't",
        "its Campaign's merge commit is",
        "its own cycle's merge commit is",
        "only another cycle's merge commit is",
        "the commit a rebase replayed it as is",
        "a rebase dropped it onto a commit the base holds",
        "a rebase dropped it and only the old commit is held",
    ],
)
async def test_a_page_is_inherited_only_where_the_base_carries_its_increment(
    rows, merges, carried, pages
):
    """Bugs caught: an aborted Campaign's page, never merged, listed as taken; or a merged one
    missed because a squash merge or a rebase gave its change another commit, which is #2997
    still open for the usual way a contribution lands."""
    read = await _read([_other("cmp_one", *rows, merges=merges)], carried)

    assert read == InheritedPages(pages, 0)


async def test_a_carried_promotion_from_before_the_inventory_is_counted_never_refused():
    """The Campaign's own such row refuses its next proposal (§24dr item 4). Another Campaign's
    can't: every later Campaign on the product would stop. Bugs caught: the row raising; the row
    read as an empty inventory with no count, so the record says the list is whole; or a row the
    base doesn't carry counted."""
    before = _promotion(1, pages=None)
    never_merged = _promotion(2, pages=None)
    since = _promotion(3, [_TOTALS])

    read = await _read([_other("cmp_one", before, never_merged, since)], {_commit(1), _commit(3)})

    assert read == InheritedPages((_TOTALS,), 1)


async def test_a_later_campaigns_record_of_a_route_replaces_an_earlier_ones():
    """Bug caught: the first record kept, so an id a later Campaign put on the page is free to
    reuse, or pages returned in Campaign order rather than route order."""
    later = _page("/totals", "totals-view", "totals-row", "totals-export")
    reports = _page("/reports", "reports-view")
    one = _other("cmp_one", _promotion(1, [_TOTALS]))
    two = _other("cmp_two", _promotion(2, [later, reports]))

    read = await _read([one, two], {_commit(1), _commit(2)})

    assert read == InheritedPages((reports, later), 0)


async def test_a_carried_record_the_fold_cant_read_is_refused_naming_the_other_campaigns_row():
    """It is the only record of that page's anchor. Bug caught: the record skipped, so the page's
    anchor is free; or the refusal not saying whose row it is, when the Campaign escalating is
    not the one that wrote it."""
    broken = _promotion(4, [{"route": "/totals"}])

    with pytest.raises(AcceptedPagesUnreadable) as refused:
        await _read([_other("cmp_one", broken)], {_commit(4)})

    assert str(refused.value) == (
        "the accepted-page inventory can't be read: campaign cmp_one's promotion of cyc_4 "
        "(control-log row 4, ctl_4), an earlier Campaign of this product: the accepted-page "
        "inventory can't be read: an accepted page names no route or no anchor: "
        "{'route': '/totals'}"
    )


async def test_an_unreadable_record_the_base_doesnt_carry_is_not_read():
    """The edge beside it: a broken row of work that never landed says nothing about this tree.
    Bug caught: every Campaign on the product stopped by an aborted Campaign's bad row."""
    broken = _promotion(4, [{"route": "/totals"}])

    assert await _read([_other("cmp_one", broken)], set()) == InheritedPages()
