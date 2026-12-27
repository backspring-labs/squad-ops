"""The deploy service itself, on a real deploy that is small (SIP-0119 §4): git, Compose and Postgres
are real, and so is the order of everything between them.

What stands in: the runtime API's two answers, which the small runtime doesn't serve and which
``test_deploy_hold_routes.py`` holds the real one to, and the inference engine and the queue, which a
small deploy doesn't have.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

import pytest

from adapters.deploy.compose_host import ComposeHost
from adapters.deploy.journal_file import FileJournal
from adapters.deploy.revisions import Revisions
from squadops.deploy.models import Action, Caller, Covers, DeployRefused, RecordState
from squadops.deploy.readings import HoldAnswer, RuntimeDeploy
from squadops.deploy.service import DeployService
from squadops.ports.deploy import RuntimeUnreachable
from tests.integration.deploy.conftest import SmallDeploy, _postgres_image, eventually

pytestmark = pytest.mark.docker

OWNER = Caller("u-owner", "squadops-cli", "owner", "admin")
DEPLOYER = Caller("s-deployer", "the-deployer", "the-deployer", "deployer")
VERIFIER = Caller("s-verifier", "the-verifier", "the-verifier", "deploy-verifier")

#: How long the writers go on trying after the target's runtime is in service. §4 asks for ten
#: minutes, which is run by hand and recorded; what differs with time is only how many are refused.
_SOAK_S = float(os.environ.get("SQUADOPS_DEPLOY_SOAK_S", "10"))

_SCRIPTS = {
    "scripts/dev/ops/rebuild_and_deploy.sh": """#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
export SOURCE_HASH=$(git rev-parse --short=9 HEAD)
docker compose build runtime-api
docker compose up --detach --wait --no-deps runtime-api prefect-server
scripts/dev/ops/record_deploy.sh
""",
    "scripts/dev/ops/record_deploy.sh": """#!/usr/bin/env bash
set -euo pipefail
docker compose exec -T postgres psql -qX -U squadops -d squadops \\
  -c "insert into deploys (revision) values ('$SOURCE_HASH')"
""",
    "scripts/dev/verify_loaded.py": "print('ok   #1 runtime-api: loads')\n",
    "scripts/dev/loaded_checks.yaml": "checks:\n- {id: 1, container: runtime-api}\n",
    ".gitignore": ".env\nsecrets/\n.venv\n",
}


class SmallRuntime:
    """What the runtime API answers the service, read from and written to the same database. It
    answers while the small runtime is well, and is unreachable otherwise."""

    def __init__(self, deploy: SmallDeploy) -> None:
        self._d = deploy
        self.told: list[str] = []
        #: The container that runs and answers nothing, once a test made it so.
        self.hung: str | None = None

    def _up(self) -> None:
        # A rollback removes that container before it makes the next one.
        if (
            self.hung
            and self._d.containers.inspected().get("runtime-api", {}).get("Id") == self.hung
        ):
            raise RuntimeUnreachable("the small runtime doesn't answer")
        runtime = self._d.containers.services().get("runtime-api")
        if runtime is None or not runtime.well:
            raise RuntimeUnreachable("the small runtime isn't running")

    def take_hold(
        self, record_id: str, *, overdue_at: datetime, reason: str, supersedes: str | None
    ) -> HoldAnswer:
        self._up()
        held = self._d.database.held_by()
        if held and held.deploy_id not in (None, record_id, supersedes):
            return HoldAnswer(False, "box_held", (held.deploy_id or "",))
        self._d.database.write_hold(record_id, overdue_at=overdue_at, reason=reason)
        return HoldAnswer(True)

    def release_hold(self, record_id: str, *, reason: str) -> HoldAnswer:
        self._up()
        self._d.sql("update box_lease set holder='squad', deploy_id=null, overdue_at=null")
        return HoldAnswer(True)

    def deploy(self) -> RuntimeDeploy:
        self._up()
        row = self._d.sql(
            "select 'dep_' || id || ' ' || revision from deploys order by id desc limit 1"
        )
        held = self._d.database.held_by()
        return RuntimeDeploy(*row.split(), held.deploy_id if held else None)

    def agent_revisions(self) -> dict[str, str | None]:
        self._up()
        return {"max": self._d.containers.services()["runtime-api"].revision}

    def tell_verification(self, _id: str, *, result: str, **_: object) -> None:
        self._up()
        self.told.append(result)


class SmallHost(ComposeHost):
    """The host's own adapter, less what a small deploy doesn't have."""

    def missing_models(self, revision: str) -> tuple[str, ...]:
        return ()

    def queues(self) -> dict[str, int]:
        return {}

    def empty_withheld_plays(self) -> int:
        return 0


def _git(where: Path, *args: str) -> str:
    named = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.check_output(["git", "-C", str(where), *named, *args], text=True).strip()


class Route:
    """The service on the small deploy, main's two revisions, and those who ask."""

    def __init__(self, d: SmallDeploy, tmp_path: Path, host: type[SmallHost]) -> None:
        self.d, self._keys, self._tmp = d, 0, tmp_path
        for name, text in _SCRIPTS.items():
            (d.where / name).parent.mkdir(parents=True, exist_ok=True)
            (d.where / name).write_text(text)
            (d.where / name).chmod(0o755)
        (d.where / ".venv/bin").mkdir(parents=True)
        (d.where / ".venv/bin/python").symlink_to(sys.executable)
        _git(d.where, "init", "--quiet", "-b", "main")
        _git(d.where, "add", "--all")
        _git(d.where, "commit", "--quiet", "-m", "A")
        self.a = _git(d.where, "rev-parse", "HEAD")
        # B's migration says that A can't run on what it leaves.
        (d.where / "infra/migrations/0002_second.sql").write_text(
            "-- rollback: restore\nalter table notes add column by text;\n"
        )
        (d.where / "adapters/which.txt").write_text("B\n")
        _git(d.where, "add", "--all")
        _git(d.where, "commit", "--quiet", "-m", "B")
        self.b = _git(d.where, "rev-parse", "HEAD")
        remote, clone = tmp_path / "remote.git", tmp_path / "clone"
        subprocess.check_call(["git", "clone", "--quiet", "--bare", str(d.where), str(remote)])
        subprocess.check_call(["git", "clone", "--quiet", str(remote), str(clone)])
        _git(d.where, "remote", "add", "origin", str(remote))
        _git(d.where, "checkout", "--quiet", "--detach", self.a)
        # A person deployed A.
        subprocess.check_call(
            [d.where / "scripts/dev/ops/rebuild_and_deploy.sh", "all"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.runtime = SmallRuntime(d)
        self.revisions = Revisions(d.shell, clone=clone, deploy=d.where)
        self.host = host(
            shell=d.shell,
            revisions=self.revisions,
            containers=d.containers,
            database=d.database,
            runtime=self.runtime,  # type: ignore[arg-type]
            environment=d.environment,
            rehearsal=None,  # type: ignore[arg-type]
            deploy=d.where,
            clone=clone,
            logs=tmp_path / "logs",
            bootstrap_profile="none",
        )
        self._journal = tmp_path / "journal.jsonl"
        self.start()

    def start(self) -> None:
        """Start the service, or start it again on the journal that it left."""
        self.service = DeployService(
            self.host, FileJournal(self._journal), spawn=lambda work: work()
        )
        self.service.recover()

    def commit(self, files: Mapping[str, str]) -> str:
        """Another revision on main, after B, made in a clone of somebody's own."""
        work = self._tmp / "work"
        remote = str(self._tmp / "remote.git")
        subprocess.check_call(["git", "clone", "--quiet", remote, str(work)])
        for name, text in files.items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text)
        _git(work, "add", "--all")
        _git(work, "commit", "--quiet", "-m", "C")
        _git(work, "push", "--quiet", "origin", "HEAD:main")
        return _git(work, "rev-parse", "HEAD")

    def ask(self, action: Action, revision: str):
        self._keys += 1
        key = f"request-{self._keys:04}"
        return self.service.request(DEPLOYER, action=action, revision=revision, key=key)[0]

    def verify(self, record_id: str):
        record = self.service.verify(VERIFIER, record_id)[0]
        assert record.state is RecordState.VERIFIED, record.verification
        return record

    def deployed_over_a(self, revision: str):
        """A is read and verified, and then this revision is deployed. Nobody has verified it."""
        self.service.authorize(OWNER, revision=revision, covers=Covers.DEPLOY, hours=1)
        with pytest.raises(DeployRefused) as unverified:
            self.ask(Action.DEPLOY, revision)
        assert unverified.value.refusal == "in_service_unverified"
        self.verify(unverified.value.details["record_id"])
        record = self.ask(Action.DEPLOY, revision)
        assert record.state is RecordState.WAITING, (record.refusal, record.said)
        return record

    def b_is_deployed_over_a(self) -> None:
        self.verify(self.deployed_over_a(self.b).record_id)

    def roll_back_with_a_restore(self):
        """Refused first, with what it would lose. Then with the owner's word."""
        with pytest.raises(DeployRefused) as refused:
            self.ask(Action.ROLLBACK, self.a)
        assert refused.value.refusal == "restore_not_authorized"
        backup = refused.value.details["backup"]
        self.service.authorize(
            OWNER, revision=self.a, covers=Covers.RESTORE, hours=1, backup=backup
        )
        return self.ask(Action.ROLLBACK, self.a)


class Intruders:
    """Two writers that never stop trying: one on the password that was in service, and one as
    another service's role, with that role's own."""

    def __init__(self, d: SmallDeploy) -> None:
        self._d = d
        self._tries = {
            "old": ("squadops", d.environment.value("POSTGRES_PASSWORD")),
            "other": ("keycloak", "another-service"),
        }

    def __enter__(self) -> Intruders:
        for name, (role, password) in self._tries.items():
            insert = f"insert into notes (said) values ('intruder {name}')"
            subprocess.check_call(
                ["docker", "run", "--detach", "--name", f"{self._d.project}-{name}", "--network"]
                + [f"{self._d.project}_default", "--env", "PGPASSWORD", "--entrypoint", "bash"]
                + [_postgres_image() or "", "-c"]
                + [f'while :; do psql -qX -h postgres -U {role} -d squadops -c "{insert}"; '
                   "sleep 0.05; done"],
                env=os.environ | {"PGPASSWORD": password},
                stdout=subprocess.DEVNULL,
            )  # fmt: skip
        return self

    def __exit__(self, *_: object) -> None:
        names = [f"{self._d.project}-{name}" for name in self._tries]
        subprocess.run(
            ["docker", "rm", "--force", "--volumes", *names], capture_output=True, check=False
        )

    def refused(self) -> dict[str, int]:
        """The server's own count, since its container was last made."""
        log = subprocess.run(
            ["docker", "logs", self._d.database.container], capture_output=True, text=True
        ).stderr
        return {
            "old": log.count('password authentication failed for user "squadops"'),
            "other": log.count('permission denied for database "squadops"'),
        }


def _written(d: SmallDeploy) -> list[str]:
    return d.sql("select said from notes order by id").splitlines()


def test_a_deploy_and_a_rollback_that_restores_let_no_other_writer_in(small_deploy, tmp_path):
    """§4's two rows on writers. The server is restarted between the login and the runtime's start,
    and the runtime's old container is started by hand as the fence comes down."""
    by_hand: list[str] = []

    class Disturbed(SmallHost):
        def raise_fence(self) -> None:
            running = self._containers.inspected().get("runtime-api")
            if running:
                by_hand.append(running["Id"])
            super().raise_fence()

        def allow_login(self) -> None:
            started = subprocess.run(["docker", "start", by_hand[-1]], capture_output=True)
            assert started.returncode, "the old runtime's container could be started"
            super().allow_login()
            subprocess.check_call(
                ["docker", "restart", self._database.container], stdout=subprocess.DEVNULL
            )
            self._containers.start(["postgres"])

    route = Route(small_deploy, tmp_path, Disturbed)
    d = small_deploy
    route.b_is_deployed_over_a()
    assert d.sql("select count(*) from _schema_migrations") == "2"
    assert route.service.current()["known_good"]["revision"] == route.b

    with Intruders(d) as intruders:
        while "intruder old" not in _written(d):
            time.sleep(0.2)
        record = route.roll_back_with_a_restore()
        assert record.state is RecordState.WAITING, (record.refusal, record.said)
        time.sleep(_SOAK_S)
        refused = intruders.refused()

    assert min(refused.values()) >= 5, refused
    kept = record.backup.rows["notes"]
    written = _written(d)
    # What the backup held, and after it the target's runtime alone.
    assert set(written[:kept]) == {"runtime A"}
    assert len(written) > kept
    assert set(written[kept:]) == {"runtime A"}
    assert d.sql("select filename from _schema_migrations") == "0001_first.sql"
    # What was written after the backup is still there to be read.
    kept_as = next(s.facts["database_kept_as"] for s in record.steps if s.step == "database")
    assert "intruder old" in d.sql("select said from notes", kept_as).splitlines()
    print(f"\nrefused by the server in {_SOAK_S:.0f} s and the start before it: {refused}")

    route.verify(record.record_id)
    now = route.service.current()
    assert (now["known_good"]["revision"], now["box_held_by"]) == (route.a, None)
    assert route.runtime.told[-1] == "matched"


def test_a_rollback_puts_back_a_service_whose_profile_the_deploys_own_settings_turn_on(
    small_deploy, tmp_path
):
    """The Spark's GPU exporter. Bug caught (#3892): a Compose call that names one profile, and with it
    no longer sees those in ``COMPOSE_PROFILES``. The rollback had stopped every writer by then."""
    route, d = Route(small_deploy, tmp_path, SmallHost), small_deploy
    with (d.where / ".env").open("a") as settings:
        settings.write("COMPOSE_PROFILES=gpu\n")
    d.compose("up", "--detach", "--no-deps", "exporter")
    route.b_is_deployed_over_a()

    record = route.roll_back_with_a_restore()

    assert record.state is RecordState.WAITING, (record.refusal, record.said)
    assert d.containers.services()["exporter"].running
    route.verify(record.record_id)


def test_a_service_killed_between_the_new_password_and_the_login_lets_nobody_in(
    small_deploy, tmp_path
):
    """§4. It dies there, and once more after the login, before the runtime starts."""
    dies_before: list[str] = ["allow_login", "start"]

    class Killed(BaseException):
        """The process ends here: no handler of the service's runs."""

    class Dying(SmallHost):
        def allow_login(self) -> None:
            self._die_at("allow_login")
            super().allow_login()

        def start(self, services: Sequence[str]) -> None:
            self._die_at("start")
            super().start(services)

        def _die_at(self, here: str) -> None:
            if armed and dies_before and dies_before[0] == here:
                raise Killed(dies_before.pop(0))

    armed: list[bool] = []
    route = Route(small_deploy, tmp_path, Dying)
    d = small_deploy
    route.b_is_deployed_over_a()
    with Intruders(d) as intruders:
        armed.append(True)
        with pytest.raises(Killed, match="allow_login"):
            route.roll_back_with_a_restore()
        kept = d.sql("select count(*) from notes")
        route.start()
        assert d.database.fence_is_up() and route.service.current()["recovery_needed"]

        # The database is restored already, so what is left needs no word of the owner's.
        with pytest.raises(Killed, match="start"):
            route.ask(Action.ROLLBACK, route.a)
        assert not d.database.fence_is_up()
        route.start()
        assert d.database.fence_is_up()
        assert d.sql("select count(*) from notes") == kept

        record = route.ask(Action.ROLLBACK, route.a)
        assert record.state is RecordState.WAITING, (record.refusal, record.said)
        assert min(intruders.refused().values()) >= 1
    assert set(_written(d)) == {"runtime A"} and len(_written(d)) > int(kept)
    route.verify(record.record_id)


def test_the_same_writer_gets_in_when_the_fence_comes_down_onto_the_old_password(
    small_deploy, tmp_path
):
    """The test above can fail: without the new password, the writer it holds out is in."""

    class OldPassword(SmallHost):
        def change_password(self) -> None:
            self._containers.forget_stopped_writers()

    route = Route(small_deploy, tmp_path, OldPassword)
    route.b_is_deployed_over_a()
    with Intruders(small_deploy):
        while "intruder old" not in _written(small_deploy):
            time.sleep(0.2)
        record = route.roll_back_with_a_restore()
        kept = record.backup.rows["notes"]
        assert "intruder old" in _written(small_deploy)[kept:]


def test_a_candidate_whose_checks_pass_and_whose_files_arent_the_commits_doesnt_match(
    small_deploy, tmp_path
):
    """§4, "independent verification". Bug caught: a verification that takes the image's label, or the
    candidate's own checks, for what the image holds. This one's build changes a file after it was
    copied in, and its checks print that all is well whatever runs."""
    route, d = Route(small_deploy, tmp_path, SmallHost), small_deploy
    built_so = (d.where / "Dockerfile").read_text()
    change = "RUN echo 'A = 3' > /app/src/squadops/a.py\nENTRYPOINT"
    candidate = route.commit({"Dockerfile": built_so.replace("ENTRYPOINT", change)})

    record = route.deployed_over_a(candidate)
    assert (record.steps[-1].step, record.steps[-1].facts["rows"]) == ("checks", [["1", True]])
    assert d.containers.services()["runtime-api"].revision == candidate[:9]

    read = route.service.verify(VERIFIER, record.record_id)[0]

    assert read.state is RecordState.NOT_MATCHED
    wrong = {r["reading"]: r["said"] for r in read.verification.readings if not r["ok"]}
    assert wrong == {"files": "runtime-api: src/squadops/a.py differs from the commit"}
    now = route.service.current()
    assert (now["known_good"]["revision"], now["box_held_by"]) == (route.a, record.record_id)
    assert route.runtime.told[-1] == "not_matched"


def test_a_runtime_that_hangs_with_its_session_open_is_stopped_before_anything_is_put_back(
    small_deploy, tmp_path
):
    """§4, "nothing writing, throughout". Bug caught: a runtime that doesn't answer taken for one that
    has stopped. Its first process is stopped by a signal, so it answers nothing and doesn't end when
    it is asked to. Its session lives on in another process, and writes a row a second."""
    d = small_deploy
    #: The hung container's state and the open sessions, as the rollback puts the first thing back.
    found: list[tuple[str, str]] = []

    class Watched(SmallHost):
        def move_tree(self, revision: str) -> None:
            if route.runtime.hung:
                found.append((_state(route.runtime.hung), d.sql(_OPEN_SESSIONS, "postgres")))
            super().move_tree(revision)

    route = Route(d, tmp_path, Watched)
    route.b_is_deployed_over_a()
    hung = d.containers.inspected()["runtime-api"]["Id"]
    subprocess.check_call(["docker", "kill", "--signal", "STOP", hung], stdout=subprocess.DEVNULL)
    route.runtime.hung = hung
    before = len(_written(d))
    assert eventually(lambda: len(_written(d)) > before + 1), "its session went with it"
    assert _state(hung) == "running" and int(d.sql(_OPEN_SESSIONS, "postgres")) >= 1

    record = route.roll_back_with_a_restore()

    assert record.state is RecordState.WAITING, (record.refusal, record.said)
    assert found == [("exited", "0")]
    # The restored database holds the backup's rows, and after them the target's runtime's alone.
    kept, written = record.backup.rows["notes"], _written(d)
    assert len(written) > kept and set(written) == {"runtime A"}
    # The box was taken without the runtime, and is held until somebody verifies.
    assert route.service.current()["box_held_by"] == record.record_id
    route.verify(record.record_id)
    assert route.service.current()["box_held_by"] is None


#: Each client's session on the database in service, read from another one.
_OPEN_SESSIONS = """select count(*) from pg_stat_activity
where datname = 'squadops' and backend_type = 'client backend'"""


def _state(container: str) -> str:
    asked = ["docker", "inspect", "--format", "{{.State.Status}}", container]
    return subprocess.check_output(asked, text=True).strip()


def test_a_job_inside_the_server_refuses_the_restore(small_deploy, tmp_path):
    """§4, "every identity that can write is known". Bug caught: a list of writers that knows only who
    can log in. A scheduler runs inside the server, with no login: pg_cron is a library that the server
    loads as it starts. This image has no scheduler, so a library that it does have, loaded the same way
    and with a worker of its own, stands in. That pg_cron itself is named isn't shown here."""
    route, d = Route(small_deploy, tmp_path, SmallHost), small_deploy
    route.b_is_deployed_over_a()

    def restart_the_server() -> None:
        restart = ["docker", "restart", d.database.container]
        subprocess.check_call(restart, stdout=subprocess.DEVNULL)
        d.containers.start(["postgres"])

    d.sql("alter system set shared_preload_libraries = 'pg_prewarm'", "postgres")
    runtime = d.containers.inspected()["runtime-api"]["Id"]
    restart_the_server()
    # It ends with its session. Started before that, it is waited for as it ends.
    assert eventually(lambda: _state(runtime) == "exited")
    d.containers.start(["runtime-api"])
    assert d.database.unlisted_writers() == ("server library pg_prewarm",)

    record = route.roll_back_with_a_restore()

    assert (record.state, record.refusal) == (RecordState.FAILED, "writer_unlisted")
    assert record.found == {"writers": ["server library pg_prewarm"]}
    assert d.sql("select count(*) from _schema_migrations") == "2", "the backup was restored"
    assert d.database.fence_is_up() and route.service.current()["recovery_needed"]

    d.sql("alter system reset shared_preload_libraries", "postgres")
    restart_the_server()
    record = route.ask(Action.ROLLBACK, route.a)
    assert record.state is RecordState.WAITING, (record.refusal, record.said)
    assert d.sql("select filename from _schema_migrations") == "0001_first.sql"
