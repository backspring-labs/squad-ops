"""What both campaign registries hold of a pause laid after a resume was judged (SIP-0109 §24fo).

The memory suite and the Postgres suite call it: one judges from a list, the other by a query.
"""

from __future__ import annotations

import pytest

from squadops.campaigns.models import (
    CampaignState,
    ControlOperation,
    ControlOperationRefused,
    RefusalReason,
)
from tests.unit.campaigns.builders import move

S, Op = CampaignState, ControlOperation


async def a_hold_laid_after_the_judgement_refuses(registry, campaign_id: str) -> None:
    """Bugs caught: a pause on top of a pause, or a limit's, missed by one registry's reading; and
    a row recorded during the pause, or a refused pause, read as one, which refuses every resume
    of a campaign whose cycle goes on reporting."""

    async def resume(key: str, judged_through: int):
        return await registry.transition(
            campaign_id,
            move(S.CALIBRATING, key, operation=Op.RESUME, expected_state=S.PAUSED,
                 judged_through=judged_through),
        )  # fmt: skip

    async def pause(key: str, **over):
        operation = over.pop("operation", Op.PAUSE)
        return (
            await registry.transition(campaign_id, move(S.PAUSED, key, operation=operation, **over))
        ).entry.seq

    await registry.transition(campaign_id, move(S.CALIBRATING, "k-run"))
    first = await pause("k-p1")
    on_top = await pause("k-p2")
    with pytest.raises(ControlOperationRefused) as stale:
        await resume("k-r1", first)
    with pytest.raises(ControlOperationRefused):
        await pause("k-p3", expected_state=S.BUILDING)
    await registry.transition(
        campaign_id, move(None, "k-note", operation=Op.INSTRUCT, reason="a record")
    )
    lifted = await resume("k-r1", on_top)
    replayed = await resume("k-r1", 0)

    assert stale.value.entry.refusal is RefusalReason.STALE_STATE
    assert (lifted.replayed, lifted.campaign.state) == (False, S.CALIBRATING)
    assert replayed.replayed, "how far the caller had read isn't part of what it asks"

    limits = await pause("k-limit", operation=Op.DECIDE)
    with pytest.raises(ControlOperationRefused):
        await resume("k-r2", limits - 1)
    assert (await resume("k-r2", limits)).campaign.state is S.CALIBRATING
