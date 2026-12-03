"""A replay as the store keeps it (SIP-0110 §5au; #3205's second slice).

What bugs would these catch? A replay settled twice, so an agent's late answer turns an
interrupted replay into a completed one an approval may cite; an interruption stored with no
reason, read later as the model's answer; a replay of nothing, or asked by nobody, recorded as a
row an approval could name; a manifest rewritten by its settlement; and a restarted runtime's
sweep missing a replay a dead process left running.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from adapters.memory.cross_cycle import InMemoryCrossCycleMemoryStore
from squadops.memory.replay_runs import (
    ReplayRefused,
    ReplayRun,
    ReplayState,
    begin,
    settle,
)

pytestmark = [pytest.mark.domain_memory]

T0 = datetime(2026, 12, 3, 14, 0, tzinfo=UTC)
MANIFEST = {
    "experiment_id": "lesson-check-1",
    "cases": [{"envelope_id": "env_a"}],
    "arms": ["baseline", "scoped_memory"],
    "generations": 3,
    "seed": 7,
}
RECORDS = [
    {"record": "validity", "envelope_id": "env_a", "valid": True},
    {"record": "authoring", "envelope_id": "env_a", "arm": "baseline", "generation": 0},
]


def _begun(replay_id="rpl_1", project_id="group_run", at=T0) -> ReplayRun:
    return begin(
        project_id=project_id,
        requested_by="campaign-supervisor",
        requested_at=at,
        manifest=MANIFEST,
        replay_id=replay_id,
    )


def test_a_replay_begins_running_with_its_manifest_and_survives_its_own_serialisation():
    run = _begun()

    assert (run.state, run.records, run.settled_at, run.reason) == (
        ReplayState.RUNNING,
        (),
        None,
        "",
    )
    assert run.manifest == MANIFEST
    assert begin(
        project_id="group_run", requested_by="a", requested_at=T0, manifest=MANIFEST
    ).replay_id.startswith("rpl_")
    settled = settle(run, ReplayState.COMPLETED, at=T0 + timedelta(minutes=9), records=RECORDS)
    assert ReplayRun.from_dict(settled.to_dict()) == settled
    assert ReplayRun.from_dict(run.to_dict()) == run


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"project_id": " "}, "a replay names its project_id"),
        ({"requested_by": ""}, "a replay names its requested_by"),
        ({"manifest": {"experiment_id": "x", "cases": []}}, "at least one case"),
        ({"manifest": {"cases": [{"envelope_id": "env_a"}]}}, "names its experiment"),
    ],
)
def test_a_replay_of_nothing_or_asked_by_nobody_is_refused(change, says):
    asked = {
        "project_id": "group_run",
        "requested_by": "campaign-supervisor",
        "requested_at": T0,
        "manifest": MANIFEST,
        **change,
    }

    with pytest.raises(ReplayRefused, match=says):
        begin(**asked)


def test_a_settlement_keeps_the_manifest_and_carries_its_records_when_and_why():
    run = _begun()
    at = T0 + timedelta(minutes=9)

    done = settle(run, ReplayState.COMPLETED, at=at, records=RECORDS)
    stopped = settle(
        run, ReplayState.INTERRUPTED, at=at, records=RECORDS[:1], reason="the runtime restarted"
    )

    assert (done.state, done.records, done.settled_at, done.reason) == (
        ReplayState.COMPLETED,
        tuple(RECORDS),
        at,
        "",
    )
    assert done.manifest == MANIFEST and done.requested_at == T0
    assert (stopped.state, stopped.records, stopped.reason) == (
        ReplayState.INTERRUPTED,
        (RECORDS[0],),
        "the runtime restarted",
    )


@pytest.mark.parametrize(
    ("state", "reason", "says"),
    [
        (ReplayState.RUNNING, "", "a replay settles as one of"),
        (ReplayState.INTERRUPTED, " ", "a replay that ends interrupted says why"),
        (ReplayState.FAILED, "", "a replay that ends failed says why"),
        (ReplayState.COMPLETED, "it went well", "a completed replay carries no reason"),
    ],
)
def test_a_settlement_that_doesnt_say_how_it_ended_is_refused(state, reason, says):
    with pytest.raises(ReplayRefused, match=says):
        settle(_begun(), state, at=T0, reason=reason)


def test_a_settled_replay_isnt_settled_again():
    stopped = settle(_begun(), ReplayState.INTERRUPTED, at=T0, reason="the agent was recreated")

    with pytest.raises(ReplayRefused, match="rpl_1 is already interrupted"):
        settle(stopped, ReplayState.COMPLETED, at=T0, records=RECORDS)


async def test_the_store_keeps_a_replay_once_and_its_first_settlement_stands():
    store = InMemoryCrossCycleMemoryStore()
    run = _begun()
    at = T0 + timedelta(minutes=3)
    stopped = settle(run, ReplayState.INTERRUPTED, at=at, reason="the runtime restarted")
    late = settle(run, ReplayState.COMPLETED, at=at + timedelta(minutes=5), records=RECORDS)

    assert await store.record_replay(run) is True
    assert await store.record_replay(_begun(at=T0 + timedelta(hours=1))) is False
    assert await store.record_replay_settled(stopped) is True
    assert await store.record_replay_settled(late) is False

    held = await store.get_replay("rpl_1")
    assert held == stopped and held.requested_at == T0
    assert await store.get_replay("rpl_none") is None
    with pytest.raises(KeyError):
        await store.record_replay_settled(
            settle(_begun("rpl_unknown"), ReplayState.FAILED, at=at, reason="refused")
        )


async def test_the_store_lists_a_projects_replays_in_order_and_only_the_running_for_the_sweep():
    store = InMemoryCrossCycleMemoryStore()
    first = _begun("rpl_b", at=T0)
    second = _begun("rpl_a", at=T0 + timedelta(minutes=1))
    other = _begun("rpl_c", project_id="other_project", at=T0 + timedelta(minutes=2))
    for run in (second, other, first):
        await store.record_replay(run)
    await store.record_replay_settled(
        settle(second, ReplayState.COMPLETED, at=T0 + timedelta(minutes=9), records=RECORDS)
    )

    assert [r.replay_id for r in await store.list_replays("group_run")] == ["rpl_b", "rpl_a"]
    assert await store.list_replays("no_such_project") == []
    assert [r.replay_id for r in await store.list_running_replays()] == ["rpl_b", "rpl_c"]
