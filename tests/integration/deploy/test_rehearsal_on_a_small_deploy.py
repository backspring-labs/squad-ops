"""A rehearsal kept apart (SIP-0119 §3.8, §4), tried from inside it and from the box, on the real
container engine with a small revision.

What stands in: the revision's runtime is the small deploy's own script, told its database's address as
the real one is. Its image's ``python`` is a shell, so a loaded check's code is a shell's too. What only
a rehearsal of the real deploy shows is each of its services, its own vault, the ports that the box
publishes, and a second account on the box.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable

import pytest
import yaml

from adapters.deploy import rehearsal
from adapters.deploy.rehearsal import Rehearsal
from squadops.deploy.models import Action, Covers, RecordState
from tests.integration.deploy.conftest import _WRITER, SmallDeploy, _postgres_image
from tests.integration.deploy.test_route_on_a_small_deploy import OWNER, Route, SmallHost

pytestmark = pytest.mark.docker

_PYTHON = """#!/usr/bin/env bash
# The health check asks with -c. A loaded check's code comes in on standard input.
case "$1" in -c) test -e /tmp/connected ;; -) exec bash -s ;; esac
"""
_LOGS_IN_AT = "-h postgres -U squadops -d squadops"
_SECRETS = "    secrets: [db_password]\n"
#: What the runtime is given in service: a database's address, which a rehearsal puts its own in place
#: of, and the vault, from where the deploy keeps it.
_IN_SERVICE = """    environment:
      POSTGRES_URL: "postgresql://squadops_test@postgres:5432/squadops_test"
    volumes: ["${VAULT:?}:/app/data/artifacts:ro"]
"""
_CHECK = {
    "id": 1,
    "container": "squadops-runtime-api",
    "code": """psql -qXAt -d "$POSTGRES_URL" -c 'select said from notes order by id limit 1'""",
    "expect": "runtime A",
}
#: An address set aside for documents, which is nobody's. With a way out there is no answer from it,
#: and with none the kernel says at once that there is no route.
_THE_INTERNET = ("192.0.2.1", 443)


@pytest.fixture
def name(small_deploy: SmallDeploy, monkeypatch: pytest.MonkeyPatch) -> str:
    """A rehearsal first clears what an earlier one left, by name. So under its own names a test would
    end one that runs on the same box."""
    name = f"{small_deploy.project}-rehearsal"
    monkeypatch.setattr(rehearsal, "NAME", name)
    monkeypatch.setattr(rehearsal, "_LABEL", f"squadops.{name}")
    monkeypatch.setattr(rehearsal, "_NETWORK", f"{name}-net")
    monkeypatch.setattr(rehearsal, "_DATABASE", f"{name}-postgres")
    monkeypatch.setattr(rehearsal, "_RUNTIME", f"{name}-runtime")
    monkeypatch.setitem(Rehearsal._wait.__kwdefaults__, "alive", f"{name}-postgres")
    return name


class LookedInto(Rehearsal):
    """It is looked into while its runtime is up. What is found is judged after it has ended."""

    look: Callable[[], None]

    def _loaded_checks(self, revision, read) -> bool:
        self.look()
        return super()._loaded_checks(revision, read)


def _inspected(container: str) -> dict:
    return json.loads(subprocess.check_output(["docker", "inspect", container], text=True))[0]


def _address(container: dict) -> str:
    [network] = container["NetworkSettings"]["Networks"].values()
    return network["IPAddress"]


def _inside(container: str, *command: str) -> tuple[int, str]:
    done = subprocess.run(
        ["docker", "exec", container, "timeout", "5", *command],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def _connects(container: str, host: str, port: int) -> str:
    code, said = _inside(container, "bash", "-c", f"exec 3<>/dev/tcp/{host}/{port}")
    return "reached" if code == 0 else said or "no answer"


def _from_the_box(address: str, password: str) -> tuple[bool, str]:
    """A client on the box's own network, as any account's there is."""
    done = subprocess.run(
        ["docker", "run", "--rm", "--network", "host", "--env", "PGPASSWORD"]
        + ["--entrypoint", "psql", _postgres_image() or "", "-h", address, "-U", "squadops"]
        + ["-d", "squadops", "-wqAtc", "select count(*) > 0 from notes"],
        env=os.environ | {"PGPASSWORD": password},
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode == 0, (done.stdout + done.stderr).strip()


def test_nothing_is_reached_from_inside_a_rehearsal_and_the_box_isnt_let_in(
    small_deploy, tmp_path, name
):
    """Bugs caught: the copy of production's data on a network with a way out, or on the deploy's; a
    runtime started as compose would start it, with the vault mounted; and a copy that any account on
    the box can read. Each try is made from where it does work too, so that it is known to be able to."""
    d = small_deploy
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "held.txt").write_text("x")
    route = Route(d, tmp_path, SmallHost)
    with (d.where / ".env").open("a") as settings:
        settings.write(f"VAULT={vault}\n")
    compose = (d.where / "docker-compose.yml").read_text()
    dockerfile = (d.where / "Dockerfile").read_text()
    assert (compose.count(_SECRETS), _WRITER.count(_LOGS_IN_AT)) == (1, 1)
    python = "COPY python /usr/local/bin/python\nRUN chmod 0755 /usr/local/bin/python\nENTRYPOINT"
    revision = route.commit(
        {
            "docker-compose.yml": compose.replace(_SECRETS, _SECRETS + _IN_SERVICE),
            "Dockerfile": dockerfile.replace("ENTRYPOINT", python),
            "python": _PYTHON,
            "writer.sh": _WRITER.replace(_LOGS_IN_AT, '-d "$POSTGRES_URL"'),
            "console/continuum.lock": "continuum: {git_url: 'https://example.test/c', ref: abc}\n",
            "scripts/dev/loaded_checks.yaml": yaml.safe_dump({"checks": [_CHECK]}),
        }
    )
    tried = LookedInto(
        d.shell, route.revisions, d.environment, state=tmp_path / "state", database=d.database
    )
    route.host._rehearsal = tried
    found: dict[str, dict] = {"inside": {}, "in service": {}, "from the box": {}, "given": {}}

    def look() -> None:
        ours = d.containers.inspected()
        runtime, database = _inspected(f"{name}-runtime"), _inspected(f"{name}-postgres")
        at = _address(ours["postgres"])
        for where, container in (("inside", runtime), ("in service", ours["runtime-api"])):
            found[where] = {
                "names": [
                    s
                    for s in sorted(ours)
                    if _inside(container["Id"], "getent", "hosts", s)[0] == 0
                ],
                "database": _connects(container["Id"], at, 5432),
            }
        found["inside"]["the internet"] = _connects(runtime["Id"], *_THE_INTERNET)
        found["inside"]["vault"] = _inside(runtime["Id"], "ls", "/app/data/artifacts")[0] == 0
        found["given"] = {
            "bound": [
                m["Source"] for c in (runtime, database) for m in c["Mounts"] if m["Type"] == "bind"
            ],
            "published": [c["HostConfig"]["PortBindings"] or {} for c in (runtime, database)],
        }
        own = dict(x.split("=", 1) for x in database["Config"]["Env"])["POSTGRES_PASSWORD"]
        for whose, password in (
            ("none", ""),
            ("the deploy's", d.environment.value("POSTGRES_PASSWORD")),
            ("the rehearsal's own", own),
        ):
            found["from the box"][whose] = _from_the_box(_address(database), password)

    tried.look = look
    before = d.containers.services()
    route.service.authorize(OWNER, revision=revision, covers=Covers.REHEARSE, hours=1)

    record = route.ask(Action.REHEARSE, revision)

    facts = record.steps[-1].facts if record.steps else {}
    assert (record.state, facts.get("ok")) == (RecordState.REHEARSED, True), (record.said, facts)
    assert found["in service"] == {
        "names": ["postgres", "prefect-server", "runtime-api"],
        "database": "reached",
    }
    inside = found["inside"]
    assert (inside["names"], inside["vault"]) == ([], False)
    assert "Network is unreachable" in inside["database"]
    assert "Network is unreachable" in inside["the internet"]
    assert found["given"] == {"bound": [], "published": [{}, {}]}

    from_the_box = found["from the box"]
    assert from_the_box["the rehearsal's own"] == (True, "t"), "the copy isn't at that address"
    assert "no password supplied" in from_the_box["none"][1]
    assert "password authentication failed" in from_the_box["the deploy's"][1]

    # Nothing of it is left, and nothing in service changed.
    assert facts["left_behind"] == []
    for listed in (
        ["ps", "--all", "--quiet", "--filter", f"name={name}"],
        ["network", "ls", "--quiet", "--filter", f"name={name}"],
        ["image", "ls", "--quiet", "--filter", f"reference={name}-*"],
    ):
        assert subprocess.check_output(["docker", *listed], text=True) == ""
    assert d.containers.services() == before
    assert route.service.current()["box_held_by"] is None
