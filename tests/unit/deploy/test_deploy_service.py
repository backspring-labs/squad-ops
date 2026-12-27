"""What the deploy service lets happen, and in what order (SIP-0119 §3.4 to §3.8, §4).

Each test asks a service on an in-memory host (``world.py``) for something and reads what became of
the host: what runs, what the database holds, who holds the box.
"""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest

from squadops.deploy.journal import Entry, Line
from squadops.deploy.models import (
    MATCHED,
    Action,
    Caller,
    Covers,
    DeployRefused,
    RecordState,
    Refusal,
)
from squadops.deploy.readings import CheckRow, FileReading, HeldBy, ScriptEnd
from squadops.deploy.rules import MigrationKind, declared_kind
from squadops.ports.deploy import DeployHostError, RuntimeUnreachable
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
    assert d.world.lease == HeldBy("deploy", record.record_id, True)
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
    assert d.world.lease == HeldBy("deploy", failed.record_id, True)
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
    assert d.world.lease == HeldBy("deploy", again.record_id, True)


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


def test_one_service_left_at_another_revision_doesnt_match(d):
    """Bug caught: a deploy script that passes a service over and still ends well. The images are the
    record's own and every service is healthy, so only the image's label says that the console, which
    isn't an agent, runs the revision before."""
    d.authorize(B)
    run_deploy = d.world.run_deploy

    def passes_the_console_over(record_id):
        before = d.world.images["squadops-console"]
        end = run_deploy(record_id)
        d.world.images["squadops-console"] = before
        return end

    d.world.run_deploy = passes_the_console_over
    record = d.ask(DEPLOY, B)
    assert record.state is RecordState.WAITING, "its script and its own checks are well"

    read = d.verify(record.record_id)
    assert read.state is RecordState.NOT_MATCHED
    wrong = {r["reading"]: r["said"] for r in read.verification.readings if not r["ok"]}
    assert wrong == {"images": f"squadops-console is labelled {A[:9]}"}
    # Nothing launches on it, and it is nothing to return to.
    assert d.world.lease == HeldBy("deploy", record.record_id, True)
    assert d.current["known_good"]["revision"] == A and d.current["recovery_needed"]


# Rolling back.


def test_a_deploy_nobody_verified_is_no_ground_for_another_and_a_rollback_leaves_it(d):
    """Bug caught: a revision taken for known-good because its deploy and its own checks ended well.
    The next deploy would then stand on it, and the rollback from that would return to it."""
    d.deployed(B)
    d.authorize(C)
    d.authorize(D)
    unread = d.ask(DEPLOY, C)
    assert unread.state is RecordState.WAITING

    asked = refused(d.ask, DEPLOY, D)
    assert asked.refusal is Refusal.IN_SERVICE_UNVERIFIED
    assert asked.details == {"record_id": unread.record_id, "state": "waiting_for_verification"}
    assert d.world.head == C and d.world.lease == HeldBy("deploy", unread.record_id, True)

    assert d.current["rollback_returns_to"] == B
    assert refused(d.ask, ROLLBACK, C).refusal is Refusal.NOT_THE_ROLLBACK_TARGET
    back = d.verify(d.ask(ROLLBACK, B).record_id)
    assert back.state is RecordState.VERIFIED
    assert d.world.head == B
    assert {d.world.images[n] for n in BUILT} == {f"{n}@bbbb" for n in BUILT}
    assert d.current["known_good"]["revision"] == B


def test_a_rollback_returns_the_known_good_revision_with_nothing_built(d):
    d.authorize(B)
    d.world.script_code = 1
    d.ask(DEPLOY, B)
    back = d.ask(ROLLBACK, A)

    assert back.state is RecordState.WAITING
    assert d.world.head == A
    assert {d.world.images[n] for n in BUILT} == {f"{n}@aaaa" for n in BUILT}
    assert d.world.log.count("run_deploy") == 1
    assert d.world.lease == HeldBy("deploy", back.record_id, True)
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
    assert d.world.lease == HeldBy("deploy", back.record_id, True)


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


@pytest.mark.parametrize("said", ["restore", "compatible"])
def test_a_rollback_over_a_document_that_changed_with_no_ddl_does_what_its_migration_says(d, said):
    """§6.6. Bug caught: a migration that holds only its header passed over, as if nothing had changed,
    so the older revision reads documents it can't."""
    migration = (
        f"-- 2402_policy.sql\n-- rollback: {said}\n-- document: campaigns.policy refuses-1a2b3c4d5e6f\n"
        "-- document-compatible: campaigns.policy it is written only once the owner sets it\nSELECT 1;\n"
    )
    d.world.migrations[B] = {**d.world.migrations[B], "2402_policy.sql": declared_kind(migration)}
    d.authorize(B)
    d.ask(DEPLOY, B)

    if said == "restore":
        assert refused(d.ask, ROLLBACK, A).refusal is Refusal.RESTORE_NOT_AUTHORIZED
        assert d.world.running["runtime-api"] and "restore" not in d.world.log
    else:
        assert d.ask(ROLLBACK, A).state is RecordState.WAITING
        assert "2402_policy.sql" in d.world.db["migrations"] and "restore" not in d.world.log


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
    assert d.world.lease == HeldBy("deploy", record.record_id, True)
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
    assert d.world.lease == HeldBy("deploy", back.record_id, True)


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


def _drifted(d) -> str:
    """Somebody changed a service by hand, and the next request found it: the finding's record."""
    d.world.images["max"] = f"max@{D[:4]}"
    d.authorize(C)
    return refused(d.ask, DEPLOY, C).details["record_id"]


def _deploy_that_failed(d) -> None:
    d.authorize(C)
    d.world.script_code = 1
    d.ask(DEPLOY, C)


def _rollback_that_failed(d) -> None:
    _deploy_that_failed(d)
    d.world.checks = (CheckRow("1", False, ""),)
    d.ask(ROLLBACK, B)


def _restore_that_failed(d) -> None:
    d.world.migrations[C] = {**d.world.migrations[C], "2400_split.sql": MigrationKind.RESTORE}
    _deploy_that_failed(d)
    d.authorize(B, Covers.RESTORE, backup=d.service.records()[0].backup.name)
    d.world.db["rows"]["cycles"], d.world.stubborn = 9, ()
    d.world.before = _failing("empty_withheld_plays")
    d.ask(ROLLBACK, B)


def _failing(call: str):
    def fail(name: str) -> None:
        if name == call:
            raise DeployHostError(f"{call} failed")

    return fail


@pytest.mark.parametrize("replayed", ["the revision before it", "what was found at first"])
@pytest.mark.parametrize(
    "newer",
    [
        lambda d: (d.authorize(C), d.ask(DEPLOY, C)),
        _deploy_that_failed,
        lambda d: (_deploy_that_failed(d), d.ask(ROLLBACK, B)),
        _rollback_that_failed,
        _restore_that_failed,
    ],
    ids=["a deploy", "a failed deploy", "a rollback", "a failed rollback", "a failed restore"],
)
def test_a_verification_sent_again_changes_nothing_of_what_came_after_it(d, newer, replayed):
    """Bugs caught: the replay of an old verification releasing the box that a newer deploy holds,
    so the squad launches on what nobody verified; the newer one no longer waiting for anybody; and
    the backup or the images of its rollback let go (the outside review of #3841)."""
    found = d.service.history.known_good.record_id
    record = d.deployed(B)
    newer(d)
    d.world.before = lambda _: None

    def stands():
        h = d.service.history
        return (
            (d.world.lease, h.holder, h.hold_confirmed, h.unsettled, h.fence_up, h.restore),
            (h.known_good, set(d.world.backups), set(d.world.tags), d.world.login),
            {k: v for k, v in d.current.items() if k != "overdue_at"},
        )

    before = stands()
    assert before[0][3] is not None

    d.verify(record.record_id if replayed == "the revision before it" else found)

    assert stands() == before


def test_a_verification_sent_again_leaves_the_backup_that_a_deploy_is_taking(d):
    """Bug caught: the copies nobody needs any more let go while a deploy writes its own, whose name
    the journal doesn't hold yet. The deploy then goes on with no backup behind it."""
    record = d.deployed(B)
    d.authorize(C)
    taking, go_on, take = threading.Event(), threading.Event(), d.world.take_backup

    def slowly(record_id, *, nothing_writing):
        backup = take(record_id, nothing_writing=nothing_writing)
        taking.set()
        assert go_on.wait(10)
        return backup

    d.world.take_backup = slowly
    steps: list[threading.Thread] = []

    def in_a_thread(work):
        steps.append(threading.Thread(target=work))
        steps[0].start()
        return steps[0]

    d.service._spawn = in_a_thread
    deploy = d.ask(DEPLOY, C)
    assert taking.wait(10)
    d.verify(record.record_id)
    go_on.set()
    steps[0].join(10)

    deployed = d.service.record(deploy.record_id)
    assert deployed.state is RecordState.WAITING
    assert deployed.backup.name in d.world.backups


def test_a_record_that_something_came_after_isnt_verified(d):
    """Bugs caught: what a person left in service verified while a rollback from it is under way,
    which releases the rollback's hold and settles it; and a deploy that was rolled back read again,
    whose images can be the ones a later try of the same revision built."""
    d.deployed(B)
    found = _drifted(d)
    waiting: list = []
    d.service._spawn = waiting.append
    back = d.ask(ROLLBACK, B)
    during = refused(d.verify, found)
    assert (during.refusal, during.details["act_on"]) == (Refusal.NOT_WAITING, back.record_id)
    waiting.pop()()
    after = refused(d.verify, found)
    assert (after.refusal, after.details["act_on"]) == (Refusal.NOT_WAITING, back.record_id)
    assert d.world.lease == HeldBy("deploy", back.record_id, True)
    d.verify(back.record_id)

    d.service._spawn = lambda work: work()
    left = d.ask(DEPLOY, C)
    d.verify(d.ask(ROLLBACK, B).record_id)
    d.authorize(C)
    d.ask(DEPLOY, C)
    assert refused(d.verify, left.record_id).refusal is Refusal.NOT_WAITING


# The hold, when the runtime goes away before it has read the runs again (SIP-0109 §24fu).


def test_a_hold_nobody_confirmed_is_no_deploys(d):
    """Bugs caught: a second try that writes the hold itself after the runtime went away, over a box
    that the owner had given back to the squad; and one found at the service's start taken for the
    deploy's own. Either deploys beside a run that nobody looked for."""
    d.authorize(C)
    d.world.script_code = 1
    first = d.ask(DEPLOY, C)
    d.world.script_code, d.world.lease = 0, None

    d.world.cut_short = True
    log = len(d.world.log)
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.RUNTIME_UNREACHABLE
    assert "write_hold" not in d.world.log[log:] and "move_tree" not in d.world.log[log:]
    assert d.world.lease is None

    d.world.release_hold, release = _unreachable, d.world.release_hold
    refused(d.ask, DEPLOY, C)
    assert d.world.lease is not None and not d.world.lease.confirmed
    d.world.release_hold, d.world.cut_short = release, False
    again = d.ask(DEPLOY, C)
    assert (again.state, again.retry_of) == (RecordState.WAITING, first.record_id)


def test_a_service_stopped_on_a_hold_nobody_confirmed_gives_it_back_at_its_start(d):
    d.authorize(C)
    d.world.cut_short = True
    take = d.world.take_hold

    def dies(*args, **more):
        with pytest.raises(DeployHostError):
            take(*args, **more)
        d.journal.dead = True
        raise ServiceStopped

    d.world.take_hold = dies
    with pytest.raises(ServiceStopped):
        d.ask(DEPLOY, C)
    assert d.world.lease is not None
    d.world.take_hold, d.world.cut_short = take, False
    d.start()
    assert d.world.lease is None and d.service.history.unsettled is None


def test_a_hold_that_a_refused_second_try_took_over_goes_back_to_the_deploy_that_failed(d):
    """Bug caught: the second try took the hold over, its answer was lost, and the database couldn't
    be read either. Its hold was then given back as nobody's, and the squad could launch on the
    failed deploy's revision."""
    d.authorize(C)
    d.world.script_code = 1
    first = d.ask(DEPLOY, C)
    take = d.world.take_hold

    def lost(*args, **more):
        take(*args, **more)
        d.world.held_by = _unreachable
        raise RuntimeUnreachable("the answer was lost")

    d.world.take_hold = lost
    assert refused(d.ask, DEPLOY, C).refusal is Refusal.HOST_UNREADABLE
    assert d.world.lease.deploy_id != first.record_id
    d.world.take_hold = take
    del d.world.held_by
    refused(d.ask, DEPLOY, D)
    assert d.world.lease == HeldBy("deploy", first.record_id, True)
    assert d.current["box_held_by"] == first.record_id


def _unreachable(*_args, **_more):
    raise RuntimeUnreachable("the runtime doesn't answer")


# What a restore owes (§3.7). ``World.allow_login`` keeps account of each time it let writers into a
# restored database that still held the withheld plays or had lost a row.


@pytest.mark.parametrize("restarted", [False, True], ids=["asked again", "after a restart"])
def test_a_restored_database_that_lost_a_row_stays_closed_until_it_is_restored_again(
    migrated, monkeypatch, restarted
):
    """Bug caught: the second rollback found the migration gone, took the restore for done and let
    writers into a database that had failed its check (the outside review of #3841, case A)."""
    d = migrated
    backup = d.service.records()[0].backup.name
    d.authorize(A, Covers.RESTORE, backup=backup)
    restore = d.world.restore

    def loses_a_row(held, *, kept_as):
        restore(held, kept_as=kept_as)
        d.world.db["rows"]["cycles"] -= 1

    monkeypatch.setattr(d.world, "restore", loses_a_row)
    for _ in range(3):
        back = d.ask(ROLLBACK, A)
        assert (back.state, back.refusal) == (RecordState.FAILED, Refusal.BACKUP_UNVERIFIED)
        assert not d.world.login and not d.world.running["runtime-api"]
        assert d.current["restore_unfinished"]["owes"] == [
            "rows_read_as_the_backup", "writers_may_return",
        ]  # fmt: skip
        if restarted:
            d.start()
    assert d.world.log.count("restore") == 1

    # The way out is the owner's word for the same backup once more.
    monkeypatch.setattr(d.world, "restore", restore)
    d.authorize(A, Covers.RESTORE, backup=backup)
    assert d.verify(d.ask(ROLLBACK, A).record_id).state is RecordState.VERIFIED
    assert d.world.log.count("restore") == 2 and not d.world.broken
    assert d.current["restore_unfinished"] is None


@pytest.mark.parametrize("restarted", [False, True], ids=["asked again", "after a restart"])
def test_withheld_plays_that_couldnt_be_emptied_keep_the_database_closed(migrated, restarted):
    """Bug caught: the same, for the plays that a backup brings back (case B)."""
    d = migrated
    d.authorize(A, Covers.RESTORE, backup=d.service.records()[0].backup.name)
    for _ in range(2):
        d.world.before = _failing("empty_withheld_plays")
        back = d.ask(ROLLBACK, A)
        assert (back.state, back.refusal) == (RecordState.FAILED, Refusal.HOST_UNREADABLE)
        assert not d.world.login
        if restarted:
            d.start()
    d.world.before = lambda _: None
    assert d.verify(d.ask(ROLLBACK, A).record_id).state is RecordState.VERIFIED
    assert (d.world.log.count("restore"), d.world.db["withheld"]) == (1, 0)
    assert not d.world.broken


def test_restores_that_never_replaced_the_database_add_nothing_to_what_it_owes(migrated):
    """Bugs caught: a restore that never came taken for the one in service, whose exchange is then
    owed for ever; and one that did come still shown as the one before it."""
    d = migrated
    backup = d.service.records()[0].backup.name
    d.authorize(A, Covers.RESTORE, backup=backup)
    d.world.before = _failing("empty_withheld_plays")
    first = d.ask(ROLLBACK, A)
    for _ in range(2):
        d.authorize(A, Covers.RESTORE, backup=backup, hours=1)
        d.world.before = _failing("restore")
        assert d.ask(ROLLBACK, A).state is RecordState.FAILED
        assert d.current["restore_unfinished"]["record_id"] == first.record_id
    d.authorize(A, Covers.RESTORE, backup=backup, hours=1)
    d.world.before = _failing("empty_withheld_plays")
    replaced = d.ask(ROLLBACK, A)
    assert len(d.world.kept) == 2
    assert d.current["restore_unfinished"]["record_id"] == replaced.record_id
    d.world.before = _failing("restore")
    d.authorize(A, Covers.RESTORE, backup=backup, hours=1)
    assert d.ask(ROLLBACK, A).state is RecordState.FAILED
    d.world.before = lambda _: None
    d.clock.now += timedelta(hours=2)

    assert d.verify(d.ask(ROLLBACK, A).record_id).state is RecordState.VERIFIED
    assert (d.world.db["withheld"], len(d.world.kept)) == (0, 2) and not d.world.broken
    assert d.current["restore_unfinished"] is None


def test_a_restore_whose_answer_was_lost_isnt_made_twice(migrated):
    """Bug caught: the exchange of the databases was made and its line never written, so the next
    rollback asks the owner for another restore, or owes nothing at all."""
    d = migrated
    d.authorize(A, Covers.RESTORE, backup=d.service.records()[0].backup.name)
    restore = d.world.restore

    def lost(held, *, kept_as):
        restore(held, kept_as=kept_as)
        raise DeployHostError("the server's answer was lost")

    d.world.restore = lost
    assert d.ask(ROLLBACK, A).refusal is Refusal.HOST_UNREADABLE
    d.world.restore = restore
    back = d.ask(ROLLBACK, A)
    assert back.state is RecordState.WAITING
    assert (d.world.log.count("restore"), d.world.db["withheld"]) == (1, 0)
    assert not [a for a in d.service.authorizations() if a.covers is Covers.RESTORE]
    assert not d.world.broken


@pytest.mark.parametrize(
    ("restarted", "again"),
    [(False, False), (True, False), (True, True)],
    ids=["the same service", "after a restart", "after a restart, and a second restore"],
)
def test_a_restored_database_opened_by_hand_has_its_withheld_plays_emptied_all_the_same(
    migrated, restarted, again
):
    """Bug caught: whoever recovers by hand never learns of the plays that the backup brought back,
    and the next deploy or verification goes on over them. So it is when a second restore began and
    never replaced that database."""
    d = migrated
    backup = d.service.records()[0].backup.name
    d.authorize(A, Covers.RESTORE, backup=backup)
    d.world.before = _failing("empty_withheld_plays")
    d.ask(ROLLBACK, A)
    if again:
        d.authorize(A, Covers.RESTORE, backup=backup)
        d.world.before = _failing("restore")
        assert d.ask(ROLLBACK, A).state is RecordState.FAILED and len(d.world.kept) == 1
        d.world.before = _failing("empty_withheld_plays")
    d.world.login, d.world.lease = True, None
    d.world.running = dict.fromkeys(d.world.running, True)
    d.authorize(B)
    if restarted:
        d.start()
    else:
        assert refused(d.ask, DEPLOY, B).refusal is Refusal.HOST_UNREADABLE
        d.world.before = lambda _: None
        refused(d.ask, DEPLOY, B)
    assert d.world.db["withheld"] == 0 and d.current["restore_unfinished"] is None
    assert d.world.login


def test_nothing_lets_writers_into_a_database_whose_restore_is_unfinished(migrated):
    """The guard at the login itself, whatever step asks for it. Bug caught: another way to the login
    than a rollback's own, added later, which never learns that a restore owes something."""
    d = migrated
    d.authorize(A, Covers.RESTORE, backup=d.service.records()[0].backup.name)
    d.world.before = _failing("empty_withheld_plays")
    back = d.ask(ROLLBACK, A)
    d.world.before = lambda _: None

    unfinished = refused(d.service._let_writers_in, back.record_id)

    assert (unfinished.refusal, unfinished.details["record_id"]) == (
        Refusal.RESTORE_UNFINISHED, back.record_id,
    )  # fmt: skip
    assert not d.world.login and d.world.password == 1


def test_the_journal_reads_an_older_records_verification_as_its_own_alone(d):
    """The service refuses to make one. Bug caught: a line like it in a journal written before that
    rule, or by a person, read as if the newer deploy had been verified."""
    b = d.deployed(B)
    d.authorize(C)
    waiting = d.ask(DEPLOY, C)
    history = d.service.history

    history.apply(
        Entry(history.seq + 1, d.clock(), Line.VERIFICATION, b.record_id,
              {"result": MATCHED, "by": VERIFIER.as_dict(), "readings": [], "migrations": []})
    )  # fmt: skip

    assert (history.unsettled, history.holder) == (waiting.record_id, waiting.record_id)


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
