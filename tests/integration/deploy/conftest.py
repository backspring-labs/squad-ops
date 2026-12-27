"""A small deploy on the real container engine, for the deploy service's own adapter (SIP-0119).

A Compose project under a name of its own, with nothing published on the host: a Postgres, and a
"runtime" that reads its password from the secret file, applies its migrations and holds a session,
as the real one does. Its "Prefect" takes the password from its environment, as that one does. Its
exporter is in a Compose profile, and no test runs it but the one on that.

Both run on the Postgres image, which declares a volume, and no image of the real deploy that a rollback
removes does. So each has memory mounted there, or every container made here would leave a volume.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from adapters.deploy.containers import Containers
from adapters.deploy.database import Database
from adapters.deploy.environment import Environment
from adapters.deploy.shell import Shell

_COMPOSE = """
services:
  postgres:
    image: {image}
    container_name: {project}-pg
    environment: {{POSTGRES_USER: squadops, POSTGRES_DB: squadops, POSTGRES_PASSWORD: "${{POSTGRES_PASSWORD:?}}"}}
    volumes: ["pgdata:/var/lib/postgresql/data"]
    healthcheck: {{test: ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "squadops"], interval: 1s, retries: 60}}
  runtime-api:
    build: {{context: ., args: {{SOURCE_HASH: "${{SOURCE_HASH:-unknown}}"}}}}
    secrets: [db_password]
    healthcheck: {{test: ["CMD", "test", "-e", "/tmp/connected"], interval: 1s, retries: 30}}
    tmpfs: ["/var/lib/postgresql/data"]
  prefect-server:
    image: {image}
    environment: {{PGPASSWORD: "${{POSTGRES_PASSWORD:?}}"}}
    entrypoint: ["bash", "-c", "psql -qX -h postgres -U squadops -d squadops -c 'select 1' && exec sleep infinity"]
    tmpfs: ["/var/lib/postgresql/data"]
  exporter:
    image: {image}
    profiles: ["gpu"]
    entrypoint: ["sleep", "infinity"]
    tmpfs: ["/var/lib/postgresql/data"]
volumes: {{pgdata: {{}}}}
secrets: {{db_password: {{file: ./secrets/db_password.txt}}}}
"""
_DOCKERFILE = """
FROM {image}
ARG SOURCE_HASH=unknown
LABEL org.opencontainers.image.revision=$SOURCE_HASH
COPY src/squadops /app/src/squadops
COPY adapters /app/adapters
COPY infra/migrations /app/infra/migrations
COPY config /app/config
COPY writer.sh /writer.sh
ENTRYPOINT ["bash", "/writer.sh"]
"""
#: Applies what the database lacks, then holds one session and writes a row each second, as long as
#: the server lets it in.
_WRITER = """
set -e
export PGPASSWORD="$(cat /run/secrets/db_password)" PGAPPNAME=the-runtime
trap 'exit 0' TERM INT
rm -f /tmp/connected
sql() { psql -qXAt -v ON_ERROR_STOP=1 -h postgres -U squadops -d squadops "$@"; }
for file in /app/infra/migrations/*.sql; do
  name=$(basename "$file")
  [ "$(sql -c "select count(*) from _schema_migrations where filename = '$name'")" = 1 ] ||
    sql -1 -f "$file" -c "insert into _schema_migrations values ('$name')"
done
beat="insert into notes (said) values ('runtime $(cat /app/adapters/which.txt)');"
(while :; do echo "$beat"; echo '\\! touch /tmp/connected'; sleep 1; done) | sql &
wait $!
"""
_SCHEMA = """
create table notes (id serial primary key, said text not null);
create table _schema_migrations (filename text primary key);
insert into _schema_migrations values ('0001_first.sql');
create table box_lease (box_id text primary key, holder text not null, held_by text not null,
  campaign_id text, acquired_at timestamptz not null, expires_at timestamptz,
  deploy_id text, overdue_at timestamptz, confirmed_at timestamptz);
insert into box_lease (box_id, holder, held_by, acquired_at) values ('box', 'squad', 'squad', now());
create table deploys (id serial primary key, revision text not null);
create role keycloak login password 'another-service';
revoke connect on database squadops from public;
"""


def _postgres_image() -> str | None:
    """A Postgres 15 the host already has. CI pulls one from its mirror, under that name."""
    if shutil.which("docker") is None:
        return None
    listed = subprocess.run(
        ["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return next((x for x in listed.stdout.split() if x.endswith("postgres:15")), None)


class OwnVolumes:
    """The volumes that this project's containers mount, by the engine's own events, since a container
    that a test removed can't be asked. Nobody else's are read: other projects use the same engine."""

    def __init__(self, project: str, events: Path) -> None:
        self._project, self._said = project, events

    def __enter__(self) -> OwnVolumes:
        with self._said.open("w") as said:
            self._events = subprocess.Popen(
                ["docker", "events", "--since", str(int(time.time())), "--format", "{{json .}}"]
                + ["--filter", "type=container", "--filter", "event=create"]
                + ["--filter", "type=volume", "--filter", "event=mount"],
                stdout=said,
            )
        return self

    def __exit__(self, *_: object) -> None:
        self._events.kill()
        self._events.wait()

    def left(self) -> set[str]:
        """Those that are there now."""
        assert self._events.poll() is None, "the engine's events aren't being read"
        ours, mounted = set(), set()
        for line in self._said.read_text().splitlines():
            event = json.loads(line)
            actor, told = event["Actor"]["ID"], event["Actor"]["Attributes"]
            # Compose names a container `<id>_<project>-…` while it takes another's place.
            if event["Type"] == "container" and self._project in told["name"]:
                ours.add(actor)
            elif event["Action"] == "mount" and told["container"] in ours:
                mounted.add(actor)
        here = subprocess.check_output(["docker", "volume", "ls", "--quiet"], text=True).split()
        return mounted & set(here)


@dataclass
class SmallDeploy:
    where: Path
    project: str
    shell: Shell
    environment: Environment
    containers: Containers
    database: Database

    def compose(self, *args: str, **env: str) -> str:
        done = subprocess.run(
            ["docker", "compose", *args],
            cwd=self.where,
            env=os.environ | env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr[-2000:]
        return done.stdout

    def build(self, revision: str) -> str:
        """Build the runtime's image at a revision, and return its id."""
        self.compose("build", "runtime-api", SOURCE_HASH=revision)
        name = f"{self.project}-runtime-api"
        return json.loads(subprocess.check_output(["docker", "image", "inspect", name], text=True))[
            0
        ]["Id"]

    def sql(self, statement: str, database: str = "squadops") -> str:
        return subprocess.check_output(
            ["docker", "exec", "-i", self.database.container, "psql", "-X", "-qAt"]
            + ["-v", "ON_ERROR_STOP=1", "-U", "squadops_recovery", "-d", database],
            input=statement,
            text=True,
        ).strip()

    def may_log_in(self, password: str, *, role: str = "squadops", to: str = "squadops") -> bool:
        """Whether the server lets this role in over the deploy's network, as a service would be."""
        done = subprocess.run(
            ["docker", "run", "--rm", "--network", f"{self.project}_default", "-e", "PGPASSWORD"]
            + ["--entrypoint", "psql", _postgres_image() or ""]
            + ["-h", "postgres", "-U", role, "-d", to, "-qAtc", "select 1"],
            env=os.environ | {"PGPASSWORD": password},
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode == 0

    def start_the_runtime(self) -> None:
        self.compose("up", "--detach", "--wait", "--no-build", "--no-deps", "runtime-api")


@pytest.fixture
def image() -> str:
    image = _postgres_image()
    if image is None:
        if os.environ.get("SQUADOPS_REQUIRE_SERVICES") == "1":
            pytest.fail("this needs Docker, with a postgres:15 image")
        pytest.skip("this needs Docker, with a postgres:15 image")
    return image


@pytest.fixture
def project(tmp_path: Path):
    """A small deploy's name. Once it is down, no volume of its containers may be there (#3881)."""
    name = f"deploytest{secrets.token_hex(4)}"
    with OwnVolumes(name, tmp_path / "events") as volumes:
        yield name
        left = volumes.left()
        if left:
            subprocess.run(["docker", "volume", "rm", *left], capture_output=True, check=False)
        assert not left, f"its containers left {len(left)} volume(s), removed now: {left}"


@pytest.fixture
def small_deploy(tmp_path: Path, image: str, project: str):
    where = tmp_path / project
    password = secrets.token_hex(24)
    files = {
        "docker-compose.yml": _COMPOSE.format(image=image, project=project),
        "Dockerfile": _DOCKERFILE.format(image=image),
        "writer.sh": _WRITER,
        ".env": f"# the deploy's own\nPOSTGRES_PASSWORD={password}\nPLAIN=setting\n",
        "secrets/db_password.txt": password,
        "infra/deploy_credentials.json": json.dumps(
            {
                "credentials": [
                    {"env": "POSTGRES_PASSWORD", "secret_file": "secrets/db_password.txt"}
                ]
            }
        ),
        "src/squadops/a.py": "A = 1\n",
        "adapters/b.py": "B = 1\n",
        "adapters/which.txt": "A\n",
        "infra/migrations/0001_first.sql": "select 1;\n",
        "config/c.yaml": "c: 1\n",
    }
    for name, text in files.items():
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(text)
    shell = Shell(lambda: environment.secrets())
    environment = Environment(where)
    containers = Containers(shell, deploy=where, project=project)
    database = Database(shell, containers, backups=tmp_path / "backups", container=f"{project}-pg")
    deploy = SmallDeploy(where, project, shell, environment, containers, database)
    try:
        deploy.compose("up", "--detach", "--wait", "postgres")
        database.fence_is_up()  # the service's first use, which makes the recovery role
        deploy.sql(_SCHEMA)
        deploy.build("a" * 9)
        deploy.start_the_runtime()
        yield deploy
    finally:
        deploy.compose("--profile", "*", "down", "--volumes", "--remove-orphans", "--timeout", "2")
        kept = subprocess.check_output(
            ["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"]
            + ["--filter", f"reference={project}-*"]
            + ["--filter", f"reference=squadops-kept/{project}/*"],
            text=True,
        ).split()
        subprocess.run(["docker", "image", "rm", *kept], capture_output=True, check=False)
        # A revision that another was built over has no name left, and has Compose's label (#3881).
        nameless = subprocess.check_output(
            ["docker", "image", "ls", "--all", "--quiet", "--no-trunc"]
            + ["--filter", f"label=com.docker.compose.project={project}"],
            text=True,
        ).split()
        if nameless:
            subprocess.run(["docker", "image", "rm", *nameless], capture_output=True, check=True)


def eventually(condition, *, within_s: float = 20.0) -> bool:
    until = time.monotonic() + within_s
    while time.monotonic() < until:
        if condition():
            return True
        time.sleep(0.3)
    return False
