"""One deploy on one host, run by Docker Compose (SIP-0119 §3.1): the deploy service's port, put
together from its parts. What decides the order of any of this is ``squadops.deploy.service``."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx

from adapters.deploy.containers import ENGINE_CONTAINER, QUEUE_CONTAINER, Containers
from adapters.deploy.database import IN_SERVICE, RECOVERY, Database, new_password
from adapters.deploy.environment import DATABASE_PASSWORD, Environment
from adapters.deploy.rehearsal import Rehearsal
from adapters.deploy.revisions import Revisions
from adapters.deploy.runtime import RuntimeClient
from adapters.deploy.shell import Shell
from squadops.deploy.models import Backup, Caller
from squadops.deploy.readings import (
    CheckRow,
    FileReading,
    HeldBy,
    HoldAnswer,
    RehearsalEnd,
    RuntimeDeploy,
    ScriptEnd,
    Service,
    Tree,
)
from squadops.deploy.rules import MigrationKind
from squadops.ports.deploy import DeployHostError, DeployHostPort

_DATABASE_SERVICE = "postgres"
_RUNTIME_SERVICE = "runtime-api"

_WITHHOLD = "scripts/dev/withhold_stored_plays.py"
_ENGINE_KEY = "SQUADOPS_TENSORFOLD_API_KEY"
_OLLAMA = "http://127.0.0.1:11434"

#: A row as ``verify_loaded.py`` prints it, and its last line, on the deploy record.
_ROW = re.compile(r"(ok  |FAIL|skip) #(\S+) ([^:]+): (.*)")
_PASSED = {"ok  ": True, "FAIL": False, "skip": None}
_RECORD_ROW = re.compile(r"(ok  |FAIL) deploy record: (.*)")


def rows_printed(output: str) -> tuple[CheckRow, ...]:
    """Each row of the loaded checks, as their script prints it."""
    found = []
    for line in output.splitlines():
        if row := _ROW.fullmatch(line):
            found.append(CheckRow(row[2], _PASSED[row[1]], f"{row[3]}: {row[4]}"))
        elif row := _RECORD_ROW.fullmatch(line):
            found.append(CheckRow("deploy record", _PASSED[row[1]], row[2]))
    return tuple(found)


class ComposeHost(DeployHostPort):
    def __init__(
        self,
        *,
        shell: Shell,
        revisions: Revisions,
        containers: Containers,
        database: Database,
        runtime: RuntimeClient,
        environment: Environment,
        rehearsal: Rehearsal,
        deploy: Path,
        clone: Path,
        logs: Path,
        bootstrap_profile: str,
    ) -> None:
        self._shell, self._revisions, self._containers = shell, revisions, containers
        self._database, self._runtime, self._environment = database, runtime, environment
        self._rehearsal, self._deploy, self._clone = rehearsal, deploy, clone
        self._logs, self._profile = logs, bootstrap_profile

    # Revisions.

    def on_main_or_next(self, revision: str) -> bool:
        return self._revisions.on_main_or_next(revision)

    def full_commit(self, label: str) -> str | None:
        return self._revisions.full_commit(label)

    def check_rows(self, revision: str) -> Mapping[str, str]:
        return self._revisions.check_rows(revision)

    def migration_kinds(self, revision: str) -> Mapping[str, MigrationKind]:
        return self._revisions.migration_kinds(revision)

    def missing_models(self, revision: str) -> tuple[str, ...]:
        wanted = self._revisions.squad_models(revision, self._profile)
        return tuple(sorted(wanted - self._models_served()))

    def _models_served(self) -> set[str]:
        """What the box's engine serves now: TensorFold where it runs, and Ollama elsewhere."""
        running = self._shell.run(
            ["docker", "port", ENGINE_CONTAINER, "8080"], what="docker port", ok=(0, 1)
        )
        try:
            if running.returncode == 0 and running.stdout.strip():
                port = running.stdout.decode().splitlines()[0].rpartition(":")[2]
                key = self._environment.value(_ENGINE_KEY)
                answer = httpx.get(
                    f"http://127.0.0.1:{port}/v1/models",
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=30,
                )
                return {m["id"] for m in answer.raise_for_status().json()["data"]}
            answer = httpx.get(f"{_OLLAMA}/api/tags", timeout=30)
            return {m["name"] for m in answer.raise_for_status().json()["models"]}
        except (httpx.HTTPError, KeyError, ValueError) as failure:
            raise DeployHostError(
                f"the inference engine doesn't say what it serves: {type(failure).__name__}"
            ) from None

    # The deploy's directory.

    def tree(self) -> Tree:
        return self._revisions.tree()

    def move_tree(self, revision: str) -> None:
        self._revisions.move_tree(revision)

    # Containers and images.

    def services(self) -> Mapping[str, Service]:
        return self._containers.services()

    def keep_images(self, revision: str, images: Mapping[str, str]) -> None:
        self._containers.keep_images(revision, images)

    def kept_images(self, revision: str, services: Collection[str]) -> Mapping[str, str | None]:
        return self._containers.kept_images(revision, services)

    def forget_images(self, keep: Collection[str]) -> None:
        self._containers.forget_images(keep)

    # The revision's own scripts.

    def _script(
        self, record_id: str, name: str, *args: str, env: Mapping[str, str] | None = None
    ) -> ScriptEnd:
        """Each run has a log of its own, so a second try's output is never read as the first's."""
        log = self._logs / record_id / f"{name}-{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}.log"
        return self._shell.script(record_id, args, cwd=self._deploy, log=log, env=env)

    @property
    def _python(self) -> str:
        return str(self._deploy / ".venv" / "bin" / "python")

    def run_deploy(self, record_id: str) -> ScriptEnd:
        return self._script(record_id, "deploy", "scripts/dev/ops/rebuild_and_deploy.sh", "all")

    def run_checks(self, record_id: str) -> tuple[ScriptEnd, tuple[CheckRow, ...]]:
        end = self._script(record_id, "checks", self._python, "scripts/dev/verify_loaded.py")
        return end, rows_printed(self._shell.shown(Path(end.log).read_text(errors="replace")))

    def write_runtime_record(self, record_id: str, revision: str) -> None:
        end = self._script(
            record_id,
            "record",
            "scripts/dev/ops/record_deploy.sh",
            f"rolled back to {revision[:9]} ({record_id})",
            env={"SOURCE_HASH": revision[:9]},
        )
        if not end.ok:
            raise DeployHostError(f"record_deploy.sh: exit {end.code}, log {end.log}")

    def sync_prompts(self, record_id: str) -> ScriptEnd | None:
        if not self._environment.reads_prompts_from_the_registry():
            return None
        bound = self._containers.compose("port", "langfuse", "3000").strip().splitlines()
        if not bound:
            raise DeployHostError("the prompt registry has no address on this host")
        return self._script(
            record_id,
            "prompts",
            *(self._python, "scripts/maintainer/upload_prompts_to_langfuse.py"),
            *("--environment", "production"),
            *("--host", f"http://127.0.0.1:{bound[0].rpartition(':')[2]}"),
            env={
                "SQUADOPS_MAINTAINER": "1",
                "LANGFUSE_PUBLIC_KEY": self._environment.value("SQUADOPS__LANGFUSE__PUBLIC_KEY"),
                "LANGFUSE_SECRET_KEY": self._environment.value("SQUADOPS__LANGFUSE__SECRET_KEY"),
            },
        )

    def processes_of(self, record_id: str) -> tuple[str, ...]:
        return tuple(f"{pid} {name}" for pid, name in self._shell.marked(record_id).items())

    def end_processes_of(self, record_id: str) -> None:
        self._shell.end_marked(record_id)

    # The runtime.

    def take_hold(
        self, record_id: str, *, overdue_at: datetime, reason: str, supersedes: str | None
    ) -> HoldAnswer:
        return self._runtime.take_hold(
            record_id, overdue_at=overdue_at, reason=reason, supersedes=supersedes
        )

    def release_hold(self, record_id: str, *, reason: str) -> HoldAnswer:
        return self._runtime.release_hold(record_id, reason=reason)

    def runtime_deploy(self) -> RuntimeDeploy:
        return self._runtime.deploy()

    def agent_revisions(self) -> Mapping[str, str | None]:
        return self._runtime.agent_revisions()

    def tell_verification(
        self, runtime_deploy_id: str, *, record_id: str, result: str, by: Caller, at: datetime
    ) -> None:
        self._runtime.tell_verification(
            runtime_deploy_id, record_id=record_id, result=result, by=by, at=at
        )

    # The database.

    def applied_migrations(self) -> tuple[str, ...]:
        return self._database.applied_migrations()

    def row_counts(self) -> Mapping[str, int]:
        return self._database.row_counts()

    def held_by(self) -> HeldBy | None:
        return self._database.held_by()

    def take_backup(self, record_id: str, *, nothing_writing: bool) -> Backup:
        return self._database.take_backup(record_id, nothing_writing=nothing_writing)

    def has_backup(self, backup: Backup) -> bool:
        return self._database.has_backup(backup)

    def forget_backups(self, keep: Collection[str]) -> None:
        self._database.forget_backups(keep)

    def raise_fence(self) -> None:
        self._database.raise_fence()

    def fence_is_up(self) -> bool:
        return self._database.fence_is_up()

    def stop_writers(self) -> tuple[str, ...]:
        return self._containers.stop_writers()

    def sessions(self) -> tuple[str, ...]:
        return self._database.sessions()

    def unlisted_writers(self) -> tuple[str, ...]:
        return self._database.unlisted_writers()

    def queues(self) -> Mapping[str, int]:
        listed = self._containers.docker(
            *("exec", QUEUE_CONTAINER, "rabbitmqctl", "--quiet", "list_queues", "name", "messages"),
            *("--formatter", "json"),
            what="reading the queues",
        )
        return {q["name"]: q["messages"] for q in json.loads(listed) if q["messages"]}

    def restore(self, backup: Backup, *, kept_as: str) -> None:
        self._database.restore(backup, kept_as=kept_as)

    def has_database(self, name: str) -> bool:
        return self._database.exists(name)

    def empty_withheld_plays(self) -> int:
        """The page's own command (§5), with the rule from the service's clone, since an older
        revision's image doesn't have it. The fence is up, so it goes in as the recovery role, from
        the database container's own network, which is where that role may come from."""
        image = self._containers.services()[_RUNTIME_SERVICE].image_id
        mounts = {
            "src": "/main/src",
            "adapters": "/main/adapters",
            "scripts/dev": "/main/scripts",
        }
        printed = self._containers.docker(
            *("run", "--rm", "--network", f"container:{self._database.container}"),
            *("--entrypoint", "python", "--env", "PYTHONPATH=/main/src:/main"),
            *(x for a, b in mounts.items() for x in ("--volume", f"{self._clone / a}:{b}:ro")),
            image,
            *(f"/main/scripts/{Path(_WITHHOLD).name}", "--apply", "--listed"),
            *("--database", f"postgresql://{RECOVERY}@127.0.0.1:5432/{IN_SERVICE}"),
            what="emptying the withheld plays",
            timeout=300,
        )
        return sum(line.endswith("  withheld") for line in printed.splitlines())

    def write_hold(self, record_id: str, *, overdue_at: datetime, reason: str) -> None:
        self._database.write_hold(record_id, overdue_at=overdue_at, reason=reason)

    def change_password(self) -> None:
        self._containers.forget_stopped_writers()
        password = new_password()
        self._database.set_password(password)
        self._environment.set_database_password(password)
        # The container carries the password in its environment, so compose would make it again at
        # some later start, under whatever was using it.
        self._containers.start([_DATABASE_SERVICE])
        if not self._environment.holds(DATABASE_PASSWORD, password):
            raise DeployHostError("the deploy's environment file doesn't hold the new password")

    def allow_login(self) -> None:
        self._database.allow_login()

    def strangers(self) -> tuple[str, ...]:
        return self._database.strangers()

    # Starting.

    def place_images(self, images: Mapping[str, str]) -> None:
        self._containers.place_images(images)

    def start(self, services: Sequence[str]) -> None:
        self._containers.start(services)

    # The rehearsal.

    def rehearse(self, record_id: str, revision: str, backup: Backup) -> RehearsalEnd:
        return self._rehearsal.run(record_id, revision, backup)

    def clear_rehearsal(self, record_id: str) -> tuple[str, ...]:
        return self._rehearsal.clear()

    # The baseline.

    def framework_files(self, revision: str) -> Mapping[str, FileReading]:
        commit = self._revisions.blobs(revision, Containers.framework_paths())
        return self._containers.framework_files(commit)
