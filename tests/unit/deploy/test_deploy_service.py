"""What the deploy service lets happen, and in what order (SIP-0119 §3.4 to §3.8, §4).

Each test asks a service on an in-memory host (``world.py``) for something and reads what became of
the host: what runs, what the database holds, who holds the box.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from squadops.deploy.models import Action, Caller, Covers, DeployRefused, RecordState, Refusal
from squadops.deploy.readings import CheckRow, FileReading, HeldBy, ScriptEnd
from squadops.deploy.rules import MigrationKind
from squadops.ports.deploy import DeployHostError
from tests.unit.deploy.world import (
    BUILT,
    DEPLOYER,
    VERIFIER,
    A,
    B,
    C,
    D,
    Deployment,
    ServiceStopped,
)

DEPLOY, ROLLBACK, REHEARSE = Action.DEPLOY, Action.ROLLBACK, Action.REHEARSE


@pytest.fixture
def d() -> Deployment:
    """A deploy whose A a verifier has read: the route's history begins there."""
    deployment = Deployment()
    deployment.adopted()
    return deployment


def refused(call, *args, **more) -> DeployRefused:
    with pytest.raises(DeployRefused) as caught:
        call(*args, **more)
    return caught.value


def stop_at(d: Deployment, step: str) -> None:
    """Stop the service as the host is asked for ``step``, and start it again."""

    def die(name: str) -> None:
        if name == step:
            d.world.before = lambda _: None
            d.journal.dead = True
            raise ServiceStopped

    d.world.before = die


# The first use, and a whole deploy.


def test_nothing_is_deployed_over_what_nobody_verified():
    d = Deployment()
    d.authorize(B)
    first = refused(d.ask, DEPLOY, B)
    assert first.refusal is Refusal.IN_SERVICE_UNVERIFIED
    # The refusal names a record of what is there, and the same one while it stays the same.
    assert refused(d.ask, DEPLOY, B).details["record_id"] == first.details["record_id"]
    assert d.world.head == A and d.world.lease is None

    assert d.verify(first.details["record_id"]).state is RecordState.VERIFIED
    assert d.current["known_good"]["revision"] == A
    assert d.ask(DEPLOY, B).state is RecordState.WAITING


def test_a_deploy_is_verified_by_somebody_else_and_only_then_gives_the_box_back(d):
    d.authorize(B)
    record = d.ask(DEPLOY, B)

    assert record.state is RecordState.WAITING
    assert [s.step.value for s in record.steps] == ["models", "backup", "tree", "deploy", "checks"]
    assert d.world.lease == HeldBy("deploy", record.record_id)
    assert d.current["known_good"]["revision"] == A
    assert d.current["rollback_returns_to"] == A

    own = refused(d.service.verify, DEPLOYER, record.record_id)
    assert own.refusal is Refusal.VERIFIER_IS_DEPLOYER
    same_client = Caller("another-subject", DEPLOYER.client, "x", "deploy-verifier")
    refused(d.service.verify, same_client, record.record_id)
    assert d.world.lease is not None

    assert d.verify(record.record_id).state is RecordState.VERIFIED
    assert d.world.lease is None
    assert d.current["known_good"]["revision"] == B
    assert d.current["verified_before_it"]["revision"] == A
    assert d.world.told[-1] == (f"dep_{record.record_id}", "matched")
    assert set(d.world.tags) == {A, B}


# What refuses a deploy before anything is touched.


@pytest.mark.parametrize(
    ("revision", "refusal"),
    [("main", Refusal.MALFORMED), (B[:9], Refusal.MALFORMED), ("e" * 40, Refusal.NOT_ON_MAIN)],
)
def test_only_a_full_commit_on_main_is_deployed(d, revision, refusal):
    assert refused(d.ask, DEPLOY, revision).refusal is refusal
    assert d.world.head == A


def test_an_authorization_is_for_one_revision_and_what_it_names(d):
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.NOT_AUTHORIZED
    d.authorize(C, Covers.REHEARSE)
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.NOT_AUTHORIZED
    d.authorize(C, hours=1)
    d.clock.now += timedelta(hours=2)
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.NOT_AUTHORIZED
    assert d.service.authorizations() and all(
        a.revision != C or a.covers is Covers.REHEARSE for a in d.service.authorizations()
    )


@pytest.mark.parametrize("why", ["campaign_live", "run_in_flight"])
def test_a_live_campaign_or_run_refuses_a_deploy(d, why):
    d.authorize(C)
    d.world.live = why
    assert refused(d.ask, DEPLOY, C).refusal.value == why
    assert d.world.lease is None and d.world.head == A


def test_a_runtime_that_doesnt_answer_refuses_a_deploy(d):
    d.authorize(C)
    d.world.runtime_answers = False
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.RUNTIME_UNREACHABLE


def test_a_hold_whose_answer_was_lost_is_given_back_at_the_next_request(d):
    """The runtime took the hold and its answer never came, so nobody would have released it."""
    d.authorize(C)
    take = d.world.take_hold

    def lost(*args, **more):
        take(*args, **more)
        d.world.runtime_answers = False
        return take(*args, **more)

    d.world.take_hold = lost
    refused(d.ask, DEPLOY, C)
    assert d.world.lease is not None
    d.world.take_hold, d.world.runtime_answers = take, True
    assert d.ask(DEPLOY, C).state is RecordState.WAITING


@pytest.mark.parametrize(
    ("break_it", "refusal"),
    [
        (lambda w: setattr(w, "missing", ("a-model",)), Refusal.MODEL_MISSING),
        (lambda w: setattr(w, "take_backup", _unproven), Refusal.HOST_UNREADABLE),
    ],
)
def test_a_step_refused_before_anything_changed_gives_the_box_back(d, break_it, refusal):
    d.authorize(C)
    break_it(d.world)
    record = d.ask(DEPLOY, C)
    assert (record.state, record.refusal) == (RecordState.REFUSED, refusal)
    assert d.world.lease is None and d.world.head == A
    assert not d.current["recovery_needed"]


def _unproven(*_args, **_more):
    raise DeployHostError("the copy doesn't hold what the database does")


def test_a_directory_somebody_worked_in_refuses_a_deploy(d):
    d.authorize(C)
    d.world.changes = ("src/x.py",)
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.TREE_DIRTY


# Repeating a request.


def test_the_same_request_twice_is_one_record_and_another_under_its_key_is_refused(d):
    d.authorize(C)
    first = d.ask(DEPLOY, C, key="the-same-key")
    assert d.ask(DEPLOY, C, key="the-same-key") == first
    assert d.world.log.count("run_deploy") == 1
    assert refused(d.ask, ROLLBACK, A, key="the-same-key").refusal is Refusal.CONFLICTING_KEY


def test_a_refused_request_can_be_sent_again_under_its_key(d):
    d.authorize(C)
    d.world.live = "campaign_live"
    refused(d.ask, DEPLOY, C, key="the-same-key")
    d.world.live = None
    assert d.ask(DEPLOY, C, key="the-same-key").state is RecordState.WAITING


def test_the_verified_revision_in_service_is_answered_with_its_own_record(d):
    b = d.deployed(B)
    record, already = d.service.request(DEPLOYER, action=DEPLOY, revision=B, key=d.key())
    assert (record.record_id, already) == (b.record_id, True)
    assert d.world.log.count("run_deploy") == 1


# A deploy that fails, and what is accepted then.


def test_after_a_failed_deploy_only_the_same_revision_or_a_rollback_is_accepted(d):
    d.authorize(B)
    d.authorize(C)
    d.world.checks = (CheckRow("1", False, "it says so"),)
    failed = d.ask(DEPLOY, B)
    assert (failed.state, failed.refusal) == (RecordState.FAILED, Refusal.CHECKS_FAILED)
    assert d.world.lease == HeldBy("deploy", failed.record_id)
    assert d.current["recovery_needed"] and not d.current["recovery_overdue"]

    other = refused(d.ask, DEPLOY, C)
    assert other.refusal is Refusal.IN_SERVICE_UNVERIFIED
    assert refused(d.ask, REHEARSE, C).refusal is Refusal.IN_SERVICE_UNVERIFIED

    d.world.checks = (CheckRow("1", True, ""),)
    again = d.ask(DEPLOY, B)
    assert again.state is RecordState.WAITING and again.retry_of == failed.record_id
    # The first try's backup stands: one taken now could hold what the failed try migrated.
    assert again.backup == failed.backup
    assert [s.step.value for s in again.steps] == ["tree", "deploy", "checks"]
    assert d.world.lease == HeldBy("deploy", again.record_id)


@pytest.mark.parametrize(("builds", "refusal"), [(False, "build_failed"), (True, "start_failed")])
def test_a_failed_script_says_whether_the_build_or_the_start_failed(d, builds, refusal):
    d.authorize(B)
    d.world.script_code, d.world.builds = 1, builds
    record = d.ask(DEPLOY, B)
    assert (record.state, record.refusal.value) == (RecordState.FAILED, refusal)


def test_a_failed_deploy_is_overdue_once_it_has_stood_past_its_bound(d):
    d.authorize(B)
    d.world.script_code = 1
    d.ask(DEPLOY, B)
    # The runtime is told when, so that it can say so with this service stopped.
    assert d.world.overdue_at <= d.clock.now + timedelta(minutes=30)
    d.clock.now += timedelta(minutes=31)
    assert d.current["recovery_overdue"]


def test_a_verification_that_doesnt_match_keeps_the_box_and_names_what_differs(d):
    d.authorize(B)
    record = d.ask(DEPLOY, B)
    d.world.tampered["max"] = FileReading(read=10, differs=("src/squadops/x.py",))
    read = d.verify(record.record_id)
    assert read.state is RecordState.NOT_MATCHED
    wrong = [r for r in read.verification.readings if not r["ok"]]
    assert [r["reading"] for r in wrong] == ["files"] and "src/squadops/x.py" in wrong[0]["said"]
    assert d.world.lease is not None and d.current["known_good"]["revision"] == A
    # Its own checks had passed. They never make a verification.
    assert B not in d.world.tags
    d.authorize(C)
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.IN_SERVICE_UNVERIFIED


# Rolling back.


def test_a_rollback_returns_the_known_good_revision_with_nothing_built(d):
    d.authorize(B)
    d.world.script_code = 1
    d.ask(DEPLOY, B)
    back = d.ask(ROLLBACK, A)

    assert back.state is RecordState.WAITING
    assert d.world.head == A
    assert {d.world.images[n] for n in BUILT} == {f"{n}@aaaa" for n in BUILT}
    assert d.world.log.count("run_deploy") == 1
    assert d.world.lease == HeldBy("deploy", back.record_id)
    assert d.verify(back.record_id).state is RecordState.VERIFIED
    assert d.current["known_good"]["revision"] == A and d.world.lease is None


def test_a_verified_revision_found_bad_goes_back_to_the_one_before_it_once(d):
    d.deployed(B)
    assert d.current["rollback_returns_to"] == A
    d.verify(d.ask(ROLLBACK, A).record_id)
    assert d.current["known_good"]["revision"] == A
    assert d.current["rollback_returns_to"] is None
    assert refused(d.ask, ROLLBACK, A).refusal is Refusal.NO_ROLLBACK_TARGET


def test_a_rollback_goes_only_to_its_target(d):
    d.deployed(B)
    d.authorize(C)
    d.world.script_code = 1
    d.ask(DEPLOY, C)
    wrong = refused(d.ask, ROLLBACK, A)
    assert wrong.refusal is Refusal.NOT_THE_ROLLBACK_TARGET
    assert wrong.details["would_return_to"] == B


def test_a_failed_rollback_is_asked_for_again_with_the_same_target(d):
    """From a verified revision too: the second try must not take the one left as its target."""
    d.deployed(B)
    d.world.checks = (CheckRow("1", False, ""),)
    assert d.ask(ROLLBACK, A).state is RecordState.FAILED
    assert d.current["rollback_returns_to"] == A
    d.world.checks = (CheckRow("1", True, ""),)
    d.verify(d.ask(ROLLBACK, A).record_id)
    assert d.current["known_good"]["revision"] == A


def test_a_revision_that_was_rolled_back_needs_a_later_authorization(d):
    d.authorize(B)
    d.world.script_code = 1
    d.ask(DEPLOY, B)
    d.world.script_code = 0
    d.verify(d.ask(ROLLBACK, A).record_id)
    assert refused(d.ask, DEPLOY, B).refusal is Refusal.NOT_AUTHORIZED
    d.authorize(B)
    assert d.ask(DEPLOY, B).state is RecordState.WAITING


def test_a_kept_image_that_moved_refuses_the_rollback(d):
    d.deployed(B)
    d.world.tags[A]["max"] = "max@swapped"
    moved = refused(d.ask, ROLLBACK, A)
    assert moved.refusal is Refusal.IMAGE_CHANGED and moved.details["services"] == ["max"]
    assert d.world.running["runtime-api"]


def test_a_rollback_works_with_the_runtime_down_and_a_campaign_started(d):
    d.authorize(B)
    d.world.script_code = 1
    d.ask(DEPLOY, B)
    d.world.runtime_answers, d.world.live = False, "campaign_live"
    record = d.world.start

    def start(services):
        # The hold is in the database before the runtime that reads it starts.
        assert d.world.lease.holder == "deploy"
        d.world.runtime_answers = True
        record(services)

    d.world.start = start
    back = d.ask(ROLLBACK, A)
    assert back.state is RecordState.WAITING
    assert d.world.lease == HeldBy("deploy", back.record_id)


# Nothing may be writing.


def test_writers_are_kept_out_until_the_targets_runtime_starts_on_a_new_password(d):
    d.deployed(B)
    d.world.log.clear()
    d.ask(ROLLBACK, A)
    order = [
        "raise_fence",
        "stop_writers",
        "move_tree",
        "write_hold",
        "change_password",
        "allow_login",
        "start runtime-api",
        "start prefect-server",
    ]
    assert [x for x in d.world.log if x in order] == order
    assert d.world.password == 1 and not d.current["database_closed_to_writers"]


def test_a_session_nobody_can_account_for_refuses_the_rollback_and_leaves_the_fence_up(d):
    d.deployed(B)
    d.world.other_sessions = ["10.0.0.9 psql"]
    back = d.ask(ROLLBACK, A)
    assert (back.state, back.refusal) == (RecordState.FAILED, Refusal.WRITERS_ACTIVE)
    assert not d.world.login and d.current["database_closed_to_writers"]
    d.world.other_sessions = []
    assert d.ask(ROLLBACK, A).state is RecordState.WAITING


@pytest.mark.parametrize(
    ("spoil", "refusal"),
    [
        (lambda w: setattr(w, "stubborn", ("neo",)), Refusal.WRITERS_ACTIVE),
        (lambda w: setattr(w, "unlisted", ["role backdoor can log in"]), Refusal.WRITER_UNLISTED),
    ],
)
def test_a_writer_that_didnt_stop_or_isnt_listed_refuses_the_rollback(d, spoil, refusal):
    d.deployed(B)
    spoil(d.world)
    back = d.ask(ROLLBACK, A)
    assert (back.state, back.refusal) == (RecordState.FAILED, refusal)
    assert not d.world.login and "restore" not in d.world.log


def test_a_stranger_seen_after_the_start_puts_the_fence_back(d):
    d.deployed(B)

    def arrive(name):
        if name == "start runtime-api":
            d.world.other_sessions = ["10.0.0.9 psql"]

    d.world.before = arrive
    back = d.ask(ROLLBACK, A)
    assert back.refusal is Refusal.WRITERS_ACTIVE
    assert not d.world.login and not d.world.running["runtime-api"]


# A migration the older code can't run on.


@pytest.fixture
def migrated(d) -> Deployment:
    """B brought a migration that A can't run on, and rows were written after it."""
    for revision in (B, C, D):
        d.world.migrations[revision] = {
            **d.world.migrations[revision],
            "2400_split.sql": MigrationKind.RESTORE,
        }
    d.authorize(B)
    d.ask(DEPLOY, B)
    d.world.db["rows"]["cycles"] = 9
    return d


def test_a_backup_a_rollback_would_restore_is_taken_with_nothing_writing(migrated):
    log = migrated.world.log
    order = ["raise_fence", "stop_writers", "take_backup", "change_password", "allow_login"]
    assert [x for x in log if x in (*order, "run_deploy")] == [*order, "run_deploy"]
    assert migrated.service.records()[0].backup.nothing_writing


def test_a_restore_is_refused_without_the_owners_word_and_names_what_is_lost(migrated):
    d = migrated
    first = refused(d.ask, ROLLBACK, A)
    assert first.refusal is Refusal.RESTORE_NOT_AUTHORIZED
    assert first.details["rows_lost"] == {"cycles": {"in_the_backup": 5, "in_service": 9}}
    assert d.world.running["runtime-api"] and d.world.db["rows"]["cycles"] == 9

    # Neither a deploy's authorization nor another backup's covers it.
    d.authorize(A)
    assert refused(d.ask, ROLLBACK, A).refusal is Refusal.RESTORE_NOT_AUTHORIZED
    wrong = refused(d.authorize, A, Covers.RESTORE, backup="backup-9")
    assert wrong.refusal is Refusal.BACKUP_MISSING

    d.authorize(A, Covers.RESTORE, backup=first.details["backup"])
    back = d.ask(ROLLBACK, A)
    assert back.state is RecordState.WAITING
    assert d.world.db["rows"]["cycles"] == 5
    assert "2400_split.sql" not in d.world.db["migrations"]
    # What was in service is kept under another name, never dropped.
    assert [kept["rows"]["cycles"] for kept in d.world.kept.values()] == [9]
    assert d.verify(back.record_id).state is RecordState.VERIFIED


def test_a_restore_empties_the_withheld_plays_and_holds_the_box_before_the_login_returns(migrated):
    d = migrated
    d.authorize(A, Covers.RESTORE, backup=d.service.records()[0].backup.name)
    d.world.log.clear()
    d.ask(ROLLBACK, A)
    order = ["restore", "empty_withheld_plays", "write_hold", "change_password", "allow_login"]
    assert [x for x in d.world.log if x in order] == order


def test_a_restores_authorization_is_used_once(migrated):
    d = migrated
    backup = d.service.records()[0].backup.name
    d.authorize(A, Covers.RESTORE, backup=backup)
    d.verify(d.ask(ROLLBACK, A).record_id)
    assert not [a for a in d.service.authorizations() if a.covers is Covers.RESTORE]


def test_a_second_try_at_a_restored_rollback_restores_nothing_again(migrated):
    d = migrated
    d.authorize(A, Covers.RESTORE, backup=d.service.records()[0].backup.name)
    d.world.checks = (CheckRow("1", False, ""),)
    d.ask(ROLLBACK, A)
    d.world.checks = (CheckRow("1", True, ""),)
    assert d.ask(ROLLBACK, A).state is RecordState.WAITING
    assert d.world.log.count("restore") == 1


def test_a_compatible_migration_stays_and_only_the_revision_before_it_is_a_target(d):
    d.deployed(B)
    d.world.migrations[C] = {
        **d.world.migrations[C],
        "2401_add.sql": MigrationKind.COMPATIBLE,
    }
    d.authorize(C)
    d.world.script_code = 1
    d.ask(DEPLOY, C)
    # A failed first rollback and a second one ask for no restore either.
    d.world.checks = (CheckRow("1", False, ""),)
    d.ask(ROLLBACK, B)
    d.world.checks = (CheckRow("1", True, ""),)
    back = d.verify(d.ask(ROLLBACK, B).record_id)
    assert back.state is RecordState.VERIFIED
    assert "2401_add.sql" in d.world.db["migrations"] and "restore" not in d.world.log
    # Nothing says that A runs on it.
    assert d.current["rollback_returns_to"] is None and set(d.world.tags) == {B}


def test_a_refused_backup_starts_again_what_it_stopped(d):
    d.world.migrations[B] = {**d.world.migrations[B], "2400_split.sql": MigrationKind.RESTORE}
    d.authorize(B)
    d.world.take_backup = _unproven
    record = d.ask(DEPLOY, B)
    assert record.state is RecordState.REFUSED
    assert all(d.world.running.values()) and d.world.login and d.world.password == 1
    assert d.world.lease is None and d.world.head == A


# The service stops, or a step hangs.


@pytest.mark.parametrize("step", ["take_backup", "move_tree", "run_deploy", "run_checks"])
def test_a_service_that_stops_in_a_deploy_says_recovery_is_needed_and_the_box_stays_held(d, step):
    d.authorize(B)
    stop_at(d, step)
    with pytest.raises(ServiceStopped):
        d.ask(DEPLOY, B)
    d.start()
    record = d.service.records()[0]
    assert record.state is RecordState.INTERRUPTED
    assert d.current["recovery_needed"] and d.current["recovery_overdue"]
    assert d.world.lease == HeldBy("deploy", record.record_id)
    assert d.current["rollback_returns_to"] == A
    assert d.verify(d.ask(ROLLBACK, A).record_id).state is RecordState.VERIFIED


@pytest.mark.parametrize(
    "step",
    [
        "stop_writers",
        "restore",
        "empty_withheld_plays",
        "write_hold",
        "change_password",
        "allow_login",
        "start runtime-api",
    ],
)
def test_a_service_that_stops_in_a_restore_comes_back_with_the_fence_up(migrated, step):
    d = migrated
    backup = d.service.records()[0].backup.name
    d.authorize(A, Covers.RESTORE, backup=backup)
    stop_at(d, step)
    with pytest.raises(ServiceStopped):
        d.ask(ROLLBACK, A)
    d.start()
    assert not d.world.login and d.current["database_closed_to_writers"]
    assert d.current["recovery_needed"] and d.current["rollback_returns_to"] == A
    back = d.ask(ROLLBACK, A)
    assert back.state is RecordState.WAITING, back.said
    assert d.world.db["rows"]["cycles"] == 5
    assert d.verify(back.record_id).state is RecordState.VERIFIED


def test_a_deploy_that_stopped_after_its_backup_opens_the_database_before_it_goes_on(d):
    d.world.migrations[B] = {**d.world.migrations[B], "2400_split.sql": MigrationKind.RESTORE}
    d.authorize(B)
    stop_at(d, "change_password")
    with pytest.raises(ServiceStopped):
        d.ask(DEPLOY, B)
    d.start()
    again = d.ask(DEPLOY, B)
    assert again.state is RecordState.WAITING
    assert d.world.login and d.world.log.count("take_backup") == 1


def test_a_hung_step_is_overdue_and_a_rollback_ends_it(d):
    d.authorize(B)
    steps = []
    d.service._spawn = lambda work: steps.append(work)
    hung = d.ask(DEPLOY, B)

    def hang(record_id):
        """The deploy's script never returns until the rollback ends it."""
        d.service._spawn = lambda work: work()
        d.world.processes = ["rebuild_and_deploy.sh"]
        assert refused(d.ask, ROLLBACK, A).refusal is Refusal.DEPLOY_IN_PROGRESS
        assert not d.current["recovery_overdue"]
        d.clock.now += timedelta(hours=1)
        assert d.current["recovery_overdue"]

        back = d.ask(ROLLBACK, A)
        assert back.state is RecordState.WAITING and d.world.processes == []
        raise DeployHostError("the script was ended")

    d.world.run_deploy = hang
    steps[0]()
    # The step's own thread, once it returns, writes nothing over how the rollback left it.
    ended, back = d.service.record(hung.record_id), d.service.records()[0]
    assert (ended.state, back.state) == (RecordState.INTERRUPTED, RecordState.WAITING)
    assert back.record_id in ended.said
    assert d.world.lease == HeldBy("deploy", back.record_id)


# The box, when somebody else acts on it.


def test_the_owners_release_doesnt_make_an_unverified_revision_verified(d):
    d.authorize(B)
    d.authorize(C)
    d.world.script_code = 1
    d.ask(DEPLOY, B)
    d.world.lease = None
    asked = refused(d.ask, DEPLOY, C)
    assert asked.refusal is Refusal.IN_SERVICE_UNVERIFIED
    assert d.current["box_held_by"] is None
    assert d.current["rollback_returns_to"] == A


@pytest.mark.parametrize(
    ("does_nothing", "refusal"),
    [("raise_fence", Refusal.WRITERS_ACTIVE), ("write_hold", Refusal.HOST_UNREADABLE)],
)
def test_the_login_and_the_hold_are_read_back_and_not_taken_as_done(
    d, monkeypatch, does_nothing, refusal
):
    """Bugs caught: a database restored under writers that can log in, or the login allowed again on
    a box that any launch may take, because a command that changed nothing said it had."""
    d.deployed(B)
    if does_nothing == "write_hold":
        monkeypatch.setattr(d.world, "held_by", lambda: None)
    monkeypatch.setattr(d.world, does_nothing, lambda *_a, **_k: None)
    back = d.ask(ROLLBACK, A)
    assert (back.state, back.refusal) == (RecordState.FAILED, refusal)
    assert "change_password" not in d.world.log[-6:] and "allow_login" not in d.world.log[-6:]


def test_a_restore_that_doesnt_read_as_its_backup_did_starts_nothing(migrated, monkeypatch):
    d = migrated
    d.authorize(A, Covers.RESTORE, backup=d.service.records()[0].backup.name)
    restore = d.world.restore

    def loses_a_row(backup, *, kept_as):
        restore(backup, kept_as=kept_as)
        d.world.db["rows"]["cycles"] -= 1

    monkeypatch.setattr(d.world, "restore", loses_a_row)
    back = d.ask(ROLLBACK, A)
    assert (back.state, back.refusal) == (RecordState.FAILED, Refusal.BACKUP_UNVERIFIED)
    assert not d.world.login and not d.world.running["runtime-api"]


def test_a_failed_row_fails_the_deploy_whatever_its_script_answered(d, monkeypatch):
    """The checks are the revision's own, so its script may say it went well."""
    d.authorize(B)
    rows = (CheckRow("1", True, "loads"), CheckRow("2", False, "loads the old code"))
    monkeypatch.setattr(d.world, "run_checks", lambda _: (ScriptEnd(0, (), "/log"), rows))
    failed = d.ask(DEPLOY, B)
    assert (failed.state, failed.refusal) == (RecordState.FAILED, Refusal.CHECKS_FAILED)


def test_what_a_person_deployed_and_nobody_has_read_yet_is_never_overdue():
    """The first request finds it. No deploy of the service's is under way, so nothing waits on
    a recovery. Bug caught: the route's first use, read as a deploy left half done."""
    new = Deployment()
    new.authorize(B)
    refused(new.ask, DEPLOY, B)
    new.clock.now += timedelta(days=2)
    now = new.current
    assert (now["recovery_overdue"], now["recovery_needed"], now["overdue_at"]) == (
        False,
        False,
        None,
    )


def test_a_deploy_recovered_by_hand_isnt_shut_out_of_its_database_by_the_services_start(d):
    """The journal's last word is that the database is closed. Somebody opened it, started a deploy
    and had the owner release the box (deploy_recovery.md §4)."""
    record = _failed_with_the_fence_up(d)
    d.world.login, d.world.lease = True, None
    d.start()
    assert d.world.login and not d.current["database_closed_to_writers"]
    # Nobody has verified what they started, so the record still waits for somebody.
    assert d.current["act_on"] == record.record_id
    assert d.current["rollback_returns_to"] == A


def test_a_login_left_allowed_by_a_release_that_died_is_shut_while_the_deploy_holds_the_box(d):
    _failed_with_the_fence_up(d)
    assert d.world.lease is not None
    d.world.login = True
    d.start()
    assert not d.world.login and d.current["database_closed_to_writers"]


def _failed_with_the_fence_up(d):
    d.deployed(B)
    d.world.other_sessions = ["10.0.0.9 psql"]
    back = d.ask(ROLLBACK, A)
    assert back.state is RecordState.FAILED and not d.world.login
    d.world.other_sessions = []
    return back


def test_a_box_that_cant_be_given_back_stays_held_and_is_asked_again(d):
    d.authorize(B)
    record = d.ask(DEPLOY, B)
    release = d.world.release_hold

    def down(*_args, **_more):
        raise DeployHostError("the runtime doesn't answer")

    d.world.release_hold = down
    assert d.verify(record.record_id).state is RecordState.VERIFIED
    assert d.current["box_held_by"] == record.record_id
    d.world.release_hold = release
    d.service.verify(VERIFIER, record.record_id)
    assert d.current["box_held_by"] is None and d.world.lease is None


# What is kept.


def test_backups_and_images_are_kept_for_as_long_as_a_rollback_could_need_them(d):
    d.deployed(B)
    assert set(d.world.backups) == {"backup-0"}
    d.deployed(C)
    # C's undoes C. B's undid B, whose target A is no target any more.
    assert set(d.world.backups) == {d.service.history.known_good.backup.name}
    assert set(d.world.tags) == {B, C}


# The rehearsal.


@pytest.mark.parametrize("ok", [True, False])
def test_a_rehearsal_changes_nothing_in_service_and_gives_the_box_back(d, ok):
    d.authorize(B, Covers.REHEARSE)
    d.world.rehearsal_ok = ok
    before = (dict(d.world.images), d.world.head, dict(d.world.tags))
    record = d.ask(REHEARSE, B)
    assert record.state is RecordState.REHEARSED
    assert record.steps[-1].facts["ok"] is ok
    assert (d.world.images, d.world.head, d.world.tags) == before
    assert d.world.lease is None and record.images == {}


def test_a_rehearsal_needs_an_authorization_and_one_cut_short_is_cleared(d):
    assert refused(d.ask, REHEARSE, C).refusal is Refusal.NOT_AUTHORIZED
    d.authorize(B)
    stop_at(d, "rehearse")
    with pytest.raises(ServiceStopped):
        d.ask(REHEARSE, B)
    d.start()
    assert "clear_rehearsal" in d.world.log and d.world.lease is None
    assert d.service.records()[0].state is RecordState.INTERRUPTED
    assert not d.current["recovery_needed"]
    assert d.ask(DEPLOY, B).state is RecordState.WAITING


# What the owner reads before authorizing.


def test_a_preview_names_what_the_revision_weakens_and_authorizes_nothing(d):
    d.world.rows_of_checks[C] = {"1": "changed", "3": "new"}
    d.world.migrations[C] = {**d.world.migrations[C], "2400_split.sql": MigrationKind.RESTORE}
    facts = d.authorize(C, preview=True).facts
    assert facts["loaded_checks"] == {"removed": ["2"], "changed": ["1"], "added": ["3"]}
    assert facts["new_migrations"] == {"2400_split.sql": "restore"}
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.NOT_AUTHORIZED


def test_only_a_restores_authorization_names_a_backup(d):
    assert refused(d.authorize, B, backup="backup-0").refusal is Refusal.MALFORMED
