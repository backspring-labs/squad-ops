"""A revision tried apart from the deploy (SIP-0119 §3.8).

Its images are built under a name of their own. The newest backup is restored into a database of its
own, whose data is in memory, so that nothing of it is left when it stops (#3775). The revision's
runtime starts once against that, on a network with no way out, and the revision's own loaded checks
of a runtime are run in it.

**Nothing here holds one of the deploy's secrets.** Each credential the compose file asks for gets a
value made for this rehearsal.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tarfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path

import yaml

from adapters.deploy.database import ROWS_BY_TABLE, Database
from adapters.deploy.environment import Environment
from adapters.deploy.revisions import Revisions
from adapters.deploy.shell import Shell
from squadops.deploy.readings import RehearsalEnd
from squadops.ports.deploy import DeployHostError

#: Every container, network and image of a rehearsal starts with this, and nothing else does.
NAME = "squadops-rehearsal"
_LABEL = "squadops.rehearsal"
_NETWORK, _DATABASE, _RUNTIME = f"{NAME}-net", f"{NAME}-postgres", f"{NAME}-runtime"

#: Room in memory for the copy: the database is 1 GB dumped and about 3 GB restored.
_ROOM = "12g"
_UP_WITHIN_S = 180.0

_LIVE_RUNTIME = "squadops-runtime-api"

#: What the scratch runtime is told besides the deploy's own settings: to launch nothing the copy
#: has waiting. The rest of what it would act on, the queue, the realm, the models and the sandbox,
#: are names that its network doesn't resolve.
_APART = {
    "SQUADOPS__RUNTIME__SCHEDULER__ENABLED": "false",
    "SQUADOPS__REMOTE_EXECUTION__PROVIDER": "none",
}

_HEALTH = (
    "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8001/health', timeout=5).status)"
)


class Rehearsal:
    def __init__(
        self,
        shell: Shell,
        revisions: Revisions,
        environment: Environment,
        *,
        state: Path,
        database: Database,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._shell, self._revisions, self._environment = shell, revisions, environment
        self._root, self._live, self._sleep = state / "rehearsals", database, sleep

    def run(self, record_id: str, revision: str, backup) -> RehearsalEnd:
        left = self.clear()
        if left:
            raise DeployHostError(f"an earlier rehearsal's {', '.join(left)} can't be removed")
        where = self._root / record_id
        where.mkdir(mode=0o700, parents=True)
        readings: list[dict[str, str]] = []
        timings: dict[str, float] = {}
        ok = False
        try:
            ok = self._steps(record_id, revision, backup, where, readings, timings)
        except DeployHostError as failure:
            readings.append({"check": "the rehearsal", "result": "FAIL", "said": str(failure)})
        made = self._made()
        left = self.clear()
        return RehearsalEnd(
            ok=ok and not left,
            readings=tuple(readings),
            removed=tuple(x for x in made if x not in left),
            left_behind=left,
            timings_s=timings,
        )

    def _steps(self, record_id, revision, backup, where, readings, timings) -> bool:
        def read(check: str, well: bool, said: str) -> bool:
            result = "ok" if well else "FAIL"
            readings.append({"check": check, "result": result, "said": said})
            return well

        def timed(name: str, since: float) -> float:
            now = time.monotonic()
            timings[name] = round(now - since, 1)
            return now

        clock = time.monotonic()
        tree = where / "tree"
        self._tree_of(revision, tree)
        settings = self._settings(tree, where)
        project = f"{NAME}-{revision[:9]}"
        compose = [
            *("docker", "compose", "--project-directory", str(tree), "--env-file", str(settings)),
            *("--file", str(tree / "docker-compose.yml"), "--project-name", project),
            *("--profile", "sandbox"),
        ]
        built = self._shell.script(
            record_id,
            [*compose, "build", "--quiet"],
            cwd=tree,
            log=self._root.parent / "logs" / record_id / "build.log",
        )
        clock = timed("build", clock)
        if not read("the images build", built.ok, f"exit {built.code}, log {built.log}"):
            return False

        described = json.loads(
            self._shell.read(
                [*compose, "config", "--format", "json"], what="the revision's compose"
            )
        )["services"]["runtime-api"]["environment"]

        password = secrets.token_hex(24)
        self._docker("network", "create", "--internal", "--label", _LABEL, _NETWORK)
        self._docker(
            *("run", "--detach", "--name", _DATABASE, "--network", _NETWORK, "--label", _LABEL),
            *("--tmpfs", f"/var/lib/postgresql/data:size={_ROOM}"),
            *(
                "--env-file",
                str(self._file(where / "database.env", {"POSTGRES_PASSWORD": password})),
            ),
            *("--env", "POSTGRES_USER=squadops", "--env", "POSTGRES_DB=squadops"),
            self._docker("inspect", "--format", "{{.Image}}", self._live.container).strip(),
        )
        # Over the network the server answers only once its setup has ended.
        up = ["exec", _DATABASE, "pg_isready", "-q", "-h", "127.0.0.1", "-U", "squadops"]
        self._wait(lambda: self._answers(*up), "the scratch database")
        with open(self._live.path_of(backup), "rb") as source:
            restored = self._shell.run(
                [
                    *("docker", "exec", "-i", _DATABASE, "pg_restore", "-U", "squadops"),
                    *("-d", "squadops", "--no-owner", "--exit-on-error"),
                ],
                what="restoring the backup",
                source=source,
                timeout=None,
            )
        clock = timed("restore", clock)
        rows = json.loads(self._sql(ROWS_BY_TABLE))
        differs = sum(rows.get(t) != backup.rows.get(t) for t in {*rows, *backup.rows})
        well = not restored.stderr.strip() and not differs
        if not read(
            "the backup restores", well, f"{len(rows)} tables, {differs} not as the backup has them"
        ):
            return False

        held = set(self._sql("select filename from _schema_migrations").split())
        self._start_runtime(f"{project}-runtime-api", described, password, where)
        try:
            self._wait(
                lambda: self._answers("exec", _RUNTIME, "python", "-c", _HEALTH),
                "the revision's runtime",
                alive=_RUNTIME,
            )
        except DeployHostError as failure:
            read("the runtime starts", False, str(failure))
            return False
        finally:
            clock = timed("start", clock)
        read("the runtime starts", True, "its health check answers 200")
        wanted = set(self._revisions.migration_kinds(revision))
        now = set(self._sql("select filename from _schema_migrations").split())
        migrated = read(
            "the migrations apply",
            wanted <= now,
            f"{len(now - held)} applied, {len(wanted - now)} not, {len(now - wanted)} the "
            "revision doesn't have",
        )
        checked = self._loaded_checks(revision, read)
        timed("checks", clock)
        return migrated and checked

    # Its files.

    def _tree_of(self, revision: str, tree: Path) -> None:
        tree.mkdir(mode=0o700)
        archive = tree.with_suffix(".tar")
        self._revisions.archive(revision, archive)
        with tarfile.open(archive) as held:
            held.extractall(tree, filter="data")
        archive.unlink()
        # A file of the deploy's own that a service reads its environment from is in no commit.
        # Compose reads no service without it, so an empty one stands in.
        services = yaml.safe_load((tree / "docker-compose.yml").read_text())["services"]
        for service in services.values():
            named = service.get("env_file") or []
            for entry in [named] if isinstance(named, str) else named:
                (tree / (entry["path"] if isinstance(entry, dict) else entry)).touch(mode=0o600)

    def _settings(self, tree: Path, where: Path) -> Path:
        """What the revision's compose file reads: the deploy's own value where that is a setting,
        the file's own default where the deploy has none, and else a value made here."""
        lock = yaml.safe_load((tree / "console" / "continuum.lock").read_text())["continuum"]
        asked = re.findall(r"\$\{(\w+)(:?-)?", (tree / "docker-compose.yml").read_text())
        held = self._environment.settings()
        needed = {name for name, default in asked if not default}
        values = {name: held.get(name) or secrets.token_hex(24) for name in needed}
        values |= {name: held[name] for name, _ in asked if name in held}
        values |= {"CONTINUUM_GIT_URL": lock["git_url"], "CONTINUUM_REF": lock["ref"]}
        values["SOURCE_HASH"] = where.name
        return self._file(where / "settings.env", values)

    @staticmethod
    def _file(path: Path, values: Mapping[str, str]) -> Path:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            out.writelines(f"{name}={value}\n" for name, value in values.items())
        return path

    # Its containers.

    def _docker(self, *args: str, **more) -> str:
        return self._shell.read(["docker", *args], what=f"docker {args[0]}", **more)

    def _answers(self, *args: str) -> bool:
        done = self._shell.run(["docker", *args], what="docker exec", ok=range(256))
        return done.returncode == 0

    def _sql(self, sql: str) -> str:
        return self._docker(
            *("exec", "-i", _DATABASE, "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1"),
            *("-U", "squadops", "-d", "squadops"),
            stdin=sql,
            timeout=600,
        ).strip()

    def _start_runtime(
        self, image: str, described: Mapping[str, str], password: str, where: Path
    ) -> None:
        address = f"postgresql://squadops:{password}@{_DATABASE}:5432/squadops"
        unread = secrets.token_hex(24)
        settings = {
            name: re.sub(r"secret://\w+", unread, str(value))
            for name, value in described.items()
            if value is not None
        }
        settings |= _APART | {"POSTGRES_URL": address, "SQUADOPS__DB__URL": address}
        self._docker(
            *("run", "--detach", "--name", _RUNTIME, "--network", _NETWORK, "--label", _LABEL),
            *("--env-file", str(self._file(where / "runtime.env", settings))),
            image,
        )

    def _wait(self, answers: Callable[[], bool], what: str, *, alive: str = _DATABASE) -> None:
        until = time.monotonic() + _UP_WITHIN_S
        while not answers():
            running = self._docker("inspect", "--format", "{{.State.Running}}", alive).strip()
            if running != "true":
                raise DeployHostError(f"{what} ended as it started")
            if time.monotonic() > until:
                raise DeployHostError(f"{what} doesn't answer after {_UP_WITHIN_S:.0f} s")
            self._sleep(1.0)

    def _loaded_checks(self, revision: str, read: Callable[[str, bool, str], bool]) -> bool:
        """The revision's rows for a runtime, run as its own script runs them. The other rows are
        of containers a rehearsal doesn't start, or ask one."""
        rows = self._revisions.checks(revision)
        ours = [row for row in rows if row["container"] == _LIVE_RUNTIME]
        asks = [str(row["id"]) for row in ours if row.get("asks")]
        ours = [row for row in ours if not row.get("asks")]
        failed = []
        for row in ours:
            done = self._shell.run(
                ["docker", "exec", "-i", _RUNTIME, "python", "-"],
                what="a loaded check",
                stdin=row["code"],
                ok=range(256),
            )
            printed = done.stdout.decode(errors="replace").strip().splitlines() or [""]
            if done.returncode or printed[-1].strip() != str(row["expect"]).strip():
                failed.append(str(row["id"]))
        said = f"{len(ours)} of the revision's {len(rows)} rows are of a runtime alone; "
        said += f"not run, since each asks another service: {', '.join(asks)}; " if asks else ""
        said += f"not as expected: {', '.join(failed)}" if failed else "each is as expected"
        return read("the runtime's loaded checks", bool(ours) and not failed, said)

    # Its end.

    def _made(self) -> list[str]:
        """Every container, network and image that carries a rehearsal's name."""
        containers = self._docker(
            *("ps", "--all", "--format", "{{.Names}}", "--filter", f"label={_LABEL}")
        ).split()
        networks = self._docker(
            *("network", "ls", "--format", "{{.Name}}", "--filter", f"label={_LABEL}")
        ).split()
        images = self._docker(
            *("image", "ls", "--format", "{{.Repository}}:{{.Tag}}"),
            *("--filter", f"reference={NAME}-*"),
        ).split()
        files = [f"files of {x.name}" for x in self._root.iterdir()] if self._root.exists() else []
        return [*containers, *networks, *images, *files]

    def clear(self) -> tuple[str, ...]:
        """Remove what a rehearsal made, and return what is still there."""
        for args in (
            ("rm", "--force", "--volumes", _RUNTIME, _DATABASE),
            ("network", "rm", _NETWORK),
        ):
            self._answers(*args)
        for name in self._made():
            if name.startswith(f"{NAME}-") and ":" in name:
                self._answers("image", "rm", name)
        shutil.rmtree(self._root, ignore_errors=True)
        return tuple(self._made())
