"""What a rehearsal is told, what it asks the container engine for, and what it leaves (SIP-0119
§3.8). The containers themselves are tried by hand on a real revision and backup, as the pull request
records, and small ones in ``tests/integration/deploy/test_rehearsal_on_a_small_deploy.py``."""

from __future__ import annotations

import io
import json
import re
import subprocess
import tarfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from adapters.deploy.environment import Environment
from adapters.deploy.rehearsal import Rehearsal
from adapters.deploy.shell import Shell
from squadops.deploy.models import Action, Covers, RecordState
from squadops.deploy.readings import ScriptEnd
from tests.unit.deploy.world import B, Deployment

COMPOSE = """
services:
  runtime-api:
    image: ${RUNTIME_IMAGE:-the/runtime}
    environment: {A: "${API_KEY:?}", B: "$${NOT_OURS}", C: "${REALM}", D: "${LEVEL:-info}", E: "${SIZE:-1g}"}
  console:
    env_file: [.env.console, {path: more/extra.env, required: false}]
  other: {env_file: .env.other}
"""
LOCK = "continuum: {git_url: 'https://example.test/c.git', ref: abc123}\n"


class Revisions:
    """Git's archive of a revision, without git."""

    def archive(self, _revision: str, to) -> None:
        with tarfile.open(to, "w") as tar:
            for name, text in {
                "docker-compose.yml": COMPOSE,
                "console/continuum.lock": LOCK,
                "more/kept.txt": "x",
            }.items():
                held = tarfile.TarInfo(name)
                held.size = len(text)
                tar.addfile(held, io.BytesIO(text.encode()))


@pytest.fixture
def prepared(tmp_path):
    deploy = tmp_path / "deploy"
    (deploy / "infra").mkdir(parents=True)
    (deploy / "infra/deploy_credentials.json").write_text('{"credentials": [{"env": "API_KEY"}]}')
    (deploy / ".env").write_text("API_KEY=the-deploys-own-key\nREALM=local\nSIZE=2g\nUNASKED=1\n")
    rehearsal = Rehearsal(None, Revisions(), Environment(deploy), state=tmp_path, database=None)
    where = tmp_path / "reh"
    where.mkdir()
    rehearsal._tree_of("a" * 40, where / "tree")
    settings = rehearsal._settings(where / "tree", where)
    return where, dict(line.split("=", 1) for line in settings.read_text().splitlines())


def test_a_rehearsal_is_told_the_deploys_settings_and_none_of_its_credentials(prepared):
    """Bug caught: a revision nobody has deployed yet, started with a key of the deploy's."""
    where, told = prepared
    assert (told["REALM"], told["SIZE"]) == ("local", "2g")
    assert told["API_KEY"] and "the-deploys-own-key" not in str(told)
    assert (where / "settings.env").stat().st_mode & 0o777 == 0o600


def test_the_compose_files_own_defaults_stand_where_the_deploy_sets_nothing(prepared):
    """Bug caught: a made-up value for a volume's or an image's name, which Compose refuses."""
    _, told = prepared
    assert not {"RUNTIME_IMAGE", "LEVEL", "UNASKED"} & set(told)


def test_the_continuum_built_is_the_revisions_own(prepared):
    _, told = prepared
    assert (told["CONTINUUM_GIT_URL"], told["CONTINUUM_REF"]) == (
        "https://example.test/c.git",
        "abc123",
    )


def test_a_file_the_deploy_keeps_out_of_git_is_empty_in_a_rehearsal(prepared):
    """Bug caught: Compose reads no service while one of them names a file that isn't there."""
    where, _ = prepared
    for name in (".env.console", ".env.other", "more/extra.env"):
        assert (where / "tree" / name).read_text() == ""


# What it asks the engine for.

_ROWS = {"cycles": 5, "notes": 2}
_CHECKS = [
    {"id": 1, "container": "squadops-runtime-api", "code": "print(1)", "expect": "1"},
    {"id": 2, "container": "squadops-max", "code": "print(1)", "expect": "1"},
]


class Engine(Shell):
    """A container engine in memory: what each command makes, and what it was given to make it with.
    It knows the commands of a rehearsal, and fails on another."""

    def __init__(self) -> None:
        super().__init__(lambda: ())
        self.containers: dict[str, dict] = {}
        self.networks: dict[str, list[str]] = {}
        self.images: set[str] = set()
        #: What there was as the first loaded check ran.
        self.seen: dict[str, dict] = {}
        self.typed: list[str] = []

    @staticmethod
    def _env(path: str) -> dict[str, str]:
        assert Path(path).stat().st_mode & 0o777 == 0o600
        return dict(line.split("=", 1) for line in Path(path).read_text().splitlines())

    def script(self, record_id, args, *, cwd, log, env=None) -> ScriptEnd:
        assert args[:2] == ["docker", "compose"] and args[-2:] == ["build", "--quiet"]
        self.images.add(f"{args[args.index('--project-name') + 1]}-runtime-api:latest")
        return ScriptEnd(0, (), str(log))

    def run(self, args, *, what, stdin=None, source=None, **_more):
        self.typed += args
        said = self._answer(args[1:], stdin) if args[0] == "docker" else None
        assert said is not None, f"the engine isn't asked for this in a rehearsal: {args}"
        return subprocess.CompletedProcess(args, 0, said.encode(), b"")

    def _answer(self, args, stdin) -> str | None:
        match args:
            case ["compose", *more] if more[-3:] == ["config", "--format", "json"]:
                return self._described(self._env(more[more.index("--env-file") + 1]))
            case ["run", *options, image]:
                self._start(options, image)
                return ""
            case ["inspect", "--format", "{{.Image}}", "the-deploys-own-database"]:
                return "sha256:the-same-server"
            case ["exec", *_]:
                return self._said_inside(args, stdin or "")
            case ["network", "create", *options, name]:
                self.networks[name] = options
                return ""
            case ["rm", "--force", "--volumes", *names]:
                self.containers = {n: c for n, c in self.containers.items() if n not in names}
                return ""
            case ["network", "rm", name]:
                self.networks.pop(name, None)
                return ""
            case ["image", "rm", name]:
                self.images.discard(name)
                return ""
        listed = {"ps": self.containers, "network": self.networks, "image": self.images}
        return "\n".join(listed[args[0]]) if args[0] == "ps" or args[1] == "ls" else None

    def _described(self, held: dict[str, str]) -> str:
        """The compose file's runtime, with what the settings file gives."""
        told = yaml.safe_load(COMPOSE)["services"]["runtime-api"]["environment"]
        told = {
            name: re.sub(r"\$\{(\w+).*\}", lambda asks: held.get(asks[1], ""), value)
            for name, value in told.items()
        }
        return json.dumps({"services": {"runtime-api": {"environment": told}}})

    def _start(self, options: list[str], image: str) -> None:
        given: dict[str, list[str]] = {}
        rest = iter(options)
        for option in rest:
            given.setdefault(option, []).extend([] if option == "--detach" else [next(rest)])
        environment = dict(x.split("=", 1) for x in given.pop("--env", []))
        for path in given.pop("--env-file", []):
            environment |= self._env(path)
        name = given.pop("--name")[0]
        self.containers[name] = {"image": image, "env": environment, "given": given}

    def _said_inside(self, args: list[str], stdin: str) -> str:
        if args[3:] == ["python", "-"]:
            self.seen = {"containers": dict(self.containers), "networks": dict(self.networks)}
            return "1"
        if "psql" in args:
            return json.dumps(_ROWS) if "json_object_agg" in stdin else "0001_first.sql"
        return ""


class Live:
    """The deploy's own database: which container it is, and where a backup's file is."""

    container = "the-deploys-own-database"

    def __init__(self, backup: Path) -> None:
        self._backup = backup

    def path_of(self, _backup) -> Path:
        return self._backup


class RevisionsWithChecks(Revisions):
    def migration_kinds(self, _revision: str):
        return {"0001_first.sql": None}

    def checks(self, _revision: str):
        return _CHECKS


def test_a_rehearsals_containers_are_given_no_way_out_and_nothing_of_the_deploys(prepared):
    """Asked for as it is over HTTP, on an engine in memory. Bugs caught: a mount of the vault or of
    the container socket, a published port, a network with a way out, and a credential of the deploy's,
    each of which shows only in what the engine was asked for."""
    state = prepared[0].parent
    (state / "backup").write_bytes(b"a dump")
    engine, d = Engine(), Deployment()
    rehearsal = Rehearsal(
        engine,
        RevisionsWithChecks(),
        Environment(state / "deploy"),
        state=state / "state",
        database=Live(state / "backup"),
    )
    d.adopted()
    d.world.db["rows"] = _ROWS
    d.world.rehearse = rehearsal.run
    d.authorize(B, Covers.REHEARSE)

    record = d.ask(Action.REHEARSE, B)

    facts = record.steps[-1].facts
    assert (record.state, facts["ok"]) == (RecordState.REHEARSED, True), facts["readings"]
    [(network, options)] = engine.seen["networks"].items()
    assert "--internal" in options
    database, runtime = (
        engine.seen["containers"][f"squadops-rehearsal-{x}"] for x in ("postgres", "runtime")
    )
    # The whole of what each is given, besides its environment. Anything more has to be read here.
    label = ["squadops.rehearsal"]
    alone = {"--detach": [], "--network": [network], "--label": label}
    assert runtime["given"] == alone
    assert database["given"] == alone | {"--tmpfs": ["/var/lib/postgresql/data:size=12g"]}

    password = database["env"]["POSTGRES_PASSWORD"]
    at = urlsplit(runtime["env"]["SQUADOPS__DB__URL"])
    assert runtime["env"]["POSTGRES_URL"] == at.geturl()
    assert (at.hostname, at.password) == ("squadops-rehearsal-postgres", password)
    assert runtime["env"]["C"] == "local" and len(runtime["env"]["A"]) == 48
    assert runtime["env"]["SQUADOPS__RUNTIME__SCHEDULER__ENABLED"] == "false"
    assert "the-deploys-own-key" not in repr(engine.seen)
    # The copy's password is in a file of the service's own, and in no command and no record.
    assert len(password) == 48
    assert not [x for x in engine.typed if password in x]
    assert password not in repr(record)

    assert (engine.containers, engine.networks, engine.images) == ({}, {}, set())
    assert facts["left_behind"] == [] and len(facts["removed"]) == 5
    assert not (state / "state" / "rehearsals").exists()
