"""What the deploy service's adapter does to a real deploy (SIP-0119 §3.5 to §3.7)."""

from __future__ import annotations

import json
import secrets
import subprocess
from datetime import UTC, datetime

import pytest

from adapters.deploy.database import WRITERS
from squadops.deploy.models import Backup
from squadops.ports.deploy import DeployHostError
from tests.integration.deploy.conftest import OwnVolumes, SmallDeploy, eventually

pytestmark = pytest.mark.docker


def _password(deploy: SmallDeploy) -> str:
    return deploy.environment.value("POSTGRES_PASSWORD")


def _new_password(deploy: SmallDeploy, password: str) -> None:
    deploy.database.set_password(password)
    deploy.environment.set_database_password(password)
    deploy.containers.start(["postgres"])


def test_the_fence_keeps_every_writer_out_until_a_new_password_is_in_service(small_deploy):
    """What a lost fence costs is a writer in a database that is being restored. So the old
    password is tried at each stage, over the network, as a service that was missed would."""
    d, old = small_deploy, _password(small_deploy)
    assert d.may_log_in(old)
    assert eventually(lambda: any("the-runtime" in s for s in d.database.sessions()))
    assert d.database.strangers() == ()

    d.database.raise_fence()
    d.database.raise_fence()
    assert d.database.fence_is_up()
    assert not d.may_log_in(old)
    # A login that was already in stays in: that is why the writers are stopped too.
    assert any("the-runtime" in s for s in d.database.sessions())
    assert d.containers.stop_writers() == ()
    assert eventually(lambda: d.database.sessions() == ())

    _new_password(d, "f" * 48)
    assert d.database.fence_is_up(), "the database's own container came back, and let writers in"
    assert not d.may_log_in("f" * 48)

    d.database.allow_login()
    assert not d.may_log_in(old)
    assert d.may_log_in("f" * 48)
    d.containers.start(["runtime-api"])
    assert eventually(lambda: any("the-runtime" in s for s in d.database.sessions())), (
        "the runtime reads the new password from its secret file"
    )


def test_a_stopped_writer_cant_be_started_by_hand_onto_the_new_password(small_deploy):
    """The runtime reads its password as it starts, from the file the new one is written to."""
    d = small_deploy
    old = d.containers.inspected()["runtime-api"]["Id"]
    with pytest.raises(DeployHostError, match="docker rm"):
        d.containers.forget_stopped_writers()  # it still runs
    d.database.raise_fence()
    d.containers.stop_writers()
    d.containers.forget_stopped_writers()
    by_hand = subprocess.run(["docker", "start", old], capture_output=True, text=True, check=False)
    assert by_hand.returncode and "No such container" in by_hand.stderr


def test_a_password_is_never_changed_under_a_role_that_can_log_in(small_deploy):
    with pytest.raises(DeployHostError, match="can log in"):
        small_deploy.database.set_password("f" * 48)
    assert small_deploy.may_log_in(_password(small_deploy))


def test_a_restore_returns_the_backup_and_keeps_what_it_replaced(small_deploy):
    d = small_deploy
    # The runtime writes a row a second throughout, so a dump and a count taken apart would differ.
    backup = d.database.take_backup("dep-1", nothing_writing=False)
    assert backup.rows["notes"] >= 1
    assert d.database.has_backup(backup)
    d.database.raise_fence()
    d.containers.stop_writers()
    d.sql("insert into notes (said) values ('after the backup')")
    before = d.database.row_counts()

    assert not d.database.exists("squadops_before_dep_2")

    d.database.restore(backup, kept_as="squadops_before_dep_2")

    # What a service that was killed before it wrote the exchange down reads, to know that it was made.
    assert d.database.exists("squadops_before_dep_2")
    assert d.database.row_counts() == dict(backup.rows)
    assert d.database.row_counts("squadops_before_dep_2") == before
    assert d.sql("select pg_get_userbyid(datdba) from pg_database where datname='squadops'") == (
        WRITERS
    )
    # A new database lets every role connect, unless that is taken away before it is opened.
    assert not d.may_log_in("another-service", role="keycloak")


def test_a_backup_that_changed_on_disk_is_never_restored(small_deploy):
    d = small_deploy
    backup = d.database.take_backup("dep-1", nothing_writing=False)
    with open(d.database.path_of(backup), "ab") as held:
        held.write(b"x")
    d.database.raise_fence()
    d.containers.stop_writers()
    before = d.database.row_counts()
    with pytest.raises(DeployHostError, match="isn't the one that was proven"):
        d.database.restore(backup, kept_as="squadops_before_dep_2")
    assert d.database.row_counts() == before


def test_a_backup_outside_the_services_directory_is_refused(small_deploy):
    away = Backup("../elsewhere.dump", datetime.now(UTC), "0" * 64, {}, True)
    with pytest.raises(DeployHostError, match="no path"):
        small_deploy.database.has_backup(away)


@pytest.mark.parametrize(
    ("statement", "named"),
    [
        ("create role visitor login", "role visitor can log in"),
        ("alter role keycloak superuser", "role keycloak is a superuser"),
        ("grant pg_write_all_data to keycloak", "role keycloak is a member of pg_write_all_data"),
        ("create extension dblink", "extension dblink"),
    ],
)
def test_whatever_else_could_write_is_named(small_deploy, statement, named):
    assert small_deploy.database.unlisted_writers() == ()
    small_deploy.sql(statement)
    assert small_deploy.database.unlisted_writers() == (named,)


def test_a_session_that_is_no_container_of_the_deploys_is_named(small_deploy):
    d = small_deploy
    visitor = subprocess.Popen(
        ["docker", "exec", "-e", "PGAPPNAME=a-visitor", d.database.container, "psql", "-U"]
        + ["squadops", "-d", "squadops", "-c", "select pg_sleep(20)"],
        stdout=subprocess.DEVNULL,
    )
    try:
        assert eventually(lambda: d.database.strangers() != ())
        assert d.database.strangers() == ("squadops from inside the container: a-visitor",)
    finally:
        d.sql(
            "select pg_terminate_backend(pid) from pg_stat_activity where application_name='a-visitor'"
        )
        visitor.wait(timeout=10)


def test_a_rollback_runs_the_kept_image_and_not_the_name(small_deploy):
    """After a deploy the service's image name points at the new image. The kept one is started by
    its id, with nothing built."""
    d = small_deploy
    good = d.containers.services()["runtime-api"].image_id
    d.containers.keep_images("a" * 40, {"runtime-api": good})
    (d.where / "src/squadops/a.py").write_text("A = 2\n")
    bad = d.build("b" * 9)
    d.start_the_runtime()
    now = d.containers.services()["runtime-api"]
    assert (now.image_id, now.revision) == (bad, "b" * 9)

    try:
        assert d.containers.kept_images("a" * 40, ["runtime-api", "gone"]) == {
            "runtime-api": good,
            "gone": None,
        }
        d.containers.place_images({"runtime-api": good})
        d.containers.start(["runtime-api"])
        now = d.containers.services()["runtime-api"]
        assert (now.image_id, now.revision) == (good, "a" * 9)
    finally:
        subprocess.run(
            [
                "docker",
                "image",
                "rm",
                f"squadops-kept/{d.project}/runtime-api:known-good-{'a' * 40}",
            ],
            capture_output=True,
            check=True,
        )


def test_a_deploy_forgets_its_own_kept_images_and_nobody_elses(small_deploy):
    """Docker's names are the whole box's. Bug caught (#3867): a verification that takes away another
    deploy's known-good images, or a tag that a person made, and with it the way back."""
    d = small_deploy
    image = d.containers.services()["runtime-api"].image_id
    here = f"squadops-kept/{d.project}/runtime-api"
    kept, old = f"{here}:known-good-{'a' * 40}", f"{here}:known-good-{'b' * 40}"
    others = {
        f"squadops-kept/{d.project}-two/runtime-api:known-good-{'b' * 40}",
        f"squadops-kept/{d.project}two:known-good-{'b' * 40}",
        f"{here}:made-by-hand",
    }
    d.containers.keep_images("a" * 40, {"runtime-api": image})
    d.containers.keep_images("b" * 40, {"runtime-api": image})
    for name in others:
        subprocess.run(["docker", "tag", image, name], check=True)

    def standing() -> set[str]:
        said = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{json .RepoTags}}", image], text=True
        )
        names = json.loads(said)
        return {x for x in names if x.startswith(f"squadops-kept/{d.project}")}

    try:
        assert standing() == {kept, old, *others}
        d.containers.forget_images(["a" * 40])
        assert standing() == {kept, *others}
    finally:
        subprocess.run(["docker", "image", "rm", *standing()], capture_output=True, check=True)


def test_the_framework_files_of_a_container_are_read_against_the_commit(small_deploy):
    """A file changed, added or removed inside a running container is each found, and the
    interpreter's own cache isn't."""
    d = small_deploy

    def blob(path: str) -> str:
        return subprocess.check_output(["git", "hash-object", path], cwd=d.where, text=True).strip()

    paths = [
        "src/squadops/a.py",
        "adapters/b.py",
        "adapters/which.txt",
        "infra/migrations/0001_first.sql",
        "config/c.yaml",
    ]
    commit = {p: blob(p) for p in paths}
    reading = d.containers.framework_files(commit)["runtime-api"]
    assert (reading.read, reading.ok) == (5, True)

    container = d.containers.inspected()["runtime-api"]["Id"]
    for command in (
        "echo 'A = 3' > /app/src/squadops/a.py",
        "echo > /app/adapters/planted.py",
        "rm /app/config/c.yaml",
        "mkdir /app/adapters/__pycache__ && echo > /app/adapters/__pycache__/b.cpython-312.pyc",
        "ln -s /etc/passwd /app/adapters/link.py",
    ):
        subprocess.check_call(["docker", "exec", container, "sh", "-c", command])
    reading = d.containers.framework_files(commit)["runtime-api"]
    assert reading.differs == ("src/squadops/a.py",)
    assert reading.unknown == ("adapters/link.py", "adapters/planted.py")
    assert reading.missing == ("config/c.yaml",)


def test_the_hold_is_written_in_the_database_and_read_back(small_deploy):
    d = small_deploy
    held = d.database.held_by()
    assert held is not None and held.holder == "squad"
    d.database.write_hold("rb-1", overdue_at=datetime.now(UTC), reason="it's a rollback")
    held = d.database.held_by()
    assert held is not None
    assert (held.holder, held.deploy_id, held.confirmed) == ("deploy", "rb-1", True)

    # As the runtime leaves one that it took and never confirmed.
    d.sql("update box_lease set confirmed_at = null")

    held = d.database.held_by()
    assert held is not None and (held.deploy_id, held.confirmed) == ("rb-1", False)


def test_a_volume_that_its_own_container_leaves_is_named_and_nobody_elses(tmp_path, image):
    """Each small deploy ends with this reading. Bugs caught: one that can't find a volume whose
    container is gone, so that dozens were left before anybody counted (#3881); and one that counts
    another project's, which come and go on the same engine."""
    project = f"deploytest{secrets.token_hex(4)}"
    made: dict[str, str] = {}
    try:
        with OwnVolumes(project, tmp_path / "events") as volumes:
            for name in (f"{project}-mine", f"theirs-{secrets.token_hex(4)}"):
                run = ["docker", "run", "--name", name, "--entrypoint", "true", image]
                subprocess.check_call(run)
                shown = ["docker", "inspect", "--format", "{{(index .Mounts 0).Name}}", name]
                made[name] = subprocess.check_output(shown, text=True).strip()
                subprocess.check_call(["docker", "rm", name], stdout=subprocess.DEVNULL)
            assert eventually(lambda: volumes.left() == {made[f"{project}-mine"]}), volumes.left()
            subprocess.check_call(["docker", "volume", "rm", made.pop(f"{project}-mine")])
            assert volumes.left() == set()
    finally:
        subprocess.run(["docker", "volume", "rm", *made.values()], capture_output=True, check=False)
