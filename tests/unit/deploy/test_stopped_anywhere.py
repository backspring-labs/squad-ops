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


def _may_restore(d: Deployment) -> bool:
    return any(a.covers is Covers.RESTORE for a in d.service.authorizations())


def _authorize_if_it_restores(d: Deployment, target: str) -> None:
    unsettled = d.service.history.unsettled_record()
    migrated = "2400_split.sql" in d.world.db["migrations"]
    if unsettled.backup and migrated and not _may_restore(d):
        d.authorize(target, Covers.RESTORE, backup=unsettled.backup.name)
