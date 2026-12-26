"""The service is stopped before every line it writes and every thing it asks of the host
(SIP-0119 §3.5, §3.6, §4 step 3).

A named list of crash points tests the ones somebody thought of. Here each run counts what happens,
and the next one stops one event later, so a line written too late, or a step nobody can pick up
again, fails at the event it matters at.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from squadops.deploy.models import Action, Covers, DeployRefused, RecordState
from squadops.deploy.rules import MigrationKind
from squadops.ports.deploy import DeployHostError
from tests.unit.deploy.world import B, C, Deployment, ServiceStopped


def _migrated_c(d: Deployment) -> None:
    d.world.migrations[C] = {**d.world.migrations[C], "2400_split.sql": MigrationKind.RESTORE}


def _deploy_and_verify(d: Deployment) -> None:
    d.verify(d.ask(Action.DEPLOY, C).record_id)


def _roll_back_and_verify(d: Deployment) -> None:
    d.verify(d.ask(Action.ROLLBACK, B).record_id)


def _before_a_deploy(d: Deployment) -> None:
    _migrated_c(d)
    d.authorize(C)


def _before_a_restore(d: Deployment) -> None:
    _before_a_deploy(d)
    record = d.ask(Action.DEPLOY, C)
    d.world.db["rows"]["cycles"] = 9
    d.authorize(B, Covers.RESTORE, backup=record.backup.name)


def _before_a_plain_rollback(d: Deployment) -> None:
    d.authorize(C)
    d.world.script_code = 1
    d.ask(Action.DEPLOY, C)


CASES: dict[str, tuple[Callable, Callable]] = {
    "a deploy": (_before_a_deploy, _deploy_and_verify),
    "a rollback": (_before_a_plain_rollback, _roll_back_and_verify),
    "a rollback that restores": (_before_a_restore, _roll_back_and_verify),
}


def _stopped_after(case: str, events: int) -> tuple[Deployment, bool]:
    """The case, stopped at its event number ``events``. Whether it got that far."""
    before, act = CASES[case]
    d = Deployment()
    d.adopted()
    d.deployed(B)
    before(d)
    left = events

    def tick(_name: str = "") -> None:
        nonlocal left
        if left == 0:
            d.journal.dead = True
            raise ServiceStopped
        left -= 1

    d.world.before, d.journal.before = tick, tick
    try:
        act(d)
    except ServiceStopped:
        d.start()
        return d, True
    d.start()
    return d, False


@pytest.mark.parametrize("case", CASES)
def test_wherever_it_stops_the_deploy_is_safe_and_a_rollback_or_a_repeat_ends_it(case):
    events = 0
    while True:
        d, stopped = _stopped_after(case, events)
        if not stopped:
            break
        at = f"{case}, stopped at event {events}"
        history = d.service.history
        settled = history.unsettled is None
        runs = d.world.running["runtime-api"]

        # The journal and the database agree on whether its writers are shut out.
        assert history.fence_up is not d.world.login, at
        # What nobody verified launches nothing: the box is held, or no runtime is there to launch.
        if not settled:
            assert d.world.lease is not None or not runs, at
            assert history.unsettled_record().state is not RecordState.RUNNING, at

        if not settled:
            target = d.current["rollback_returns_to"]
            assert target == B, at
            if case == "a rollback that restores" and not _may_restore(d):
                # The authorization was used, so the restore it was used for is in service.
                assert "2400_split.sql" not in d.world.db["migrations"], at
            _authorize_if_it_restores(d, target)
            back = d.ask(Action.ROLLBACK, target)
            assert back.state is RecordState.WAITING, (at, back.said)
            assert d.verify(back.record_id).state is RecordState.VERIFIED, at
        elif d.service.records()[0].state is RecordState.WAITING:
            d.verify(d.service.records()[0].record_id)

        assert d.world.login and all(d.world.running.values()), at
        # What still holds the box is a request that never began. The next one gives it back.
        with pytest.raises(DeployRefused):
            d.ask(Action.DEPLOY, "e" * 40)
        assert d.world.lease is None, at
        if case == "a rollback that restores" and d.service.history.known_good.revision == B:
            assert d.world.db["rows"]["cycles"] == 5, at
        events += 1
    assert events > 20


@pytest.mark.parametrize("second", ["it is stopped", "a call fails"])
@pytest.mark.parametrize("first", ["it is stopped", "a call fails"])
def test_a_restore_cut_short_twice_still_does_everything_it_owes(first, second):
    """The first rollback ends early at one event and the second at another, for every pair of them.
    A stopped service starts again. A failed call leaves it running.

    Bugs caught: an obligation of the restore that only the rollback which began it knew of, so the
    next one lets writers in without it; one that a restart forgets; and a database restored twice
    on one word of the owner's (the outside review of #3841)."""
    pairs = 0
    i = 0
    while True:
        j, reached = 0, False
        while True:
            d = _ready_to_restore()
            if not _cut_short(d, i, first):
                break
            reached = True
            again = d.service.history.unsettled is not None and _cut_short(d, j, second)
            _ends_well(d, f"{first} at {i}, then {second} at {j}")
            pairs += again
            if not again:
                break
            j += 1
        if not reached:
            break
        i += 1
    assert pairs > 400


def _ready_to_restore() -> Deployment:
    d = Deployment()
    d.adopted()
    d.deployed(B)
    _before_a_restore(d)
    return d


def _cut_short(d: Deployment, events: int, how: str) -> bool:
    """Ask for the rollback, cut short at its event number ``events``. Whether it got that far."""
    left, stops, cut = events, how == "it is stopped", False

    def tick(name: str = "") -> None:
        nonlocal left, cut
        if cut:
            return
        if left == 0:
            cut = True
            if stops:
                d.journal.dead = True
                raise ServiceStopped
            raise DeployHostError(f"{name} failed")
        left -= 1

    _authorize_if_it_restores(d, B)
    d.world.before = tick
    if stops:
        d.journal.before = tick
    try:
        d.ask(Action.ROLLBACK, B)
    except (ServiceStopped, DeployRefused):
        pass
    if stops:
        d.start()
    d.world.before, d.journal.before = lambda _: None, lambda: None
    return cut


def _ends_well(d: Deployment, at: str) -> None:
    assert not d.world.broken, (at, d.world.broken)
    history = d.service.history
    if history.restore is not None:
        assert not d.world.login, at
    if history.unsettled is not None:
        _authorize_if_it_restores(d, B)
        back = d.ask(Action.ROLLBACK, B)
        assert back.state is RecordState.WAITING, (at, back.said)
        d.verify(back.record_id)
    elif d.service.records()[0].state is RecordState.WAITING:
        d.verify(d.service.records()[0].record_id)
    assert d.service.history.known_good.revision == B, at
    assert d.service.history.restore is None and not d.world.broken, (at, d.world.broken)
    assert (d.world.db["withheld"], d.world.db["rows"]["cycles"]) == (0, 5), at
    # Only what was in service before the restore was ever set aside, and once.
    assert [kept["rows"]["cycles"] for kept in d.world.kept.values()] == [9], at


def _may_restore(d: Deployment) -> bool:
    return any(a.covers is Covers.RESTORE for a in d.service.authorizations())


def _authorize_if_it_restores(d: Deployment, target: str) -> None:
    unsettled = d.service.history.unsettled_record()
    migrated = "2400_split.sql" in d.world.db["migrations"]
    if unsettled.backup and migrated and not _may_restore(d):
        d.authorize(target, Covers.RESTORE, backup=unsettled.backup.name)
