"""SIP-0119 §4's demonstration of the deploy route, entered at the command (#3532).

The deploy service is the real one behind its real routes, on the in-memory host of
``tests/unit/deploy/world.py``. So its requests, scopes and refusals are its own. The runtime's
``/health/deploy``, its launch route and the CLI's commands are the real ones too. Each thing the driver
asks a person to do is done here by reading the command it printed.

What bugs would these catch?
- an act written down as held whose answer wasn't what §4 says, or a refusal passed over;
- an act made out of its turn, or a deploy asked for twice;
- a command printed for a person that does something else than the step needs;
- both identities being one, because a token in the environment was sent for the two of them;
- a token in the record that is published with the pull request;
- a row of the table that names a test nobody has.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import queue
import re
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from adapters.deploy import shell as deploy_shell
from squadops.api.routes.platform_health import router as health_router
from squadops.campaigns.box import (
    BoxLease,
    EngineReading,
    LeaseHolder,
    Model,
    box_quietness,
    launch_verdict,
)
from squadops.cli.main import app as cli
from squadops.deploy.api import create_app
from squadops.deploy.models import STANDING_BOUND, STEP_BOUNDS, RecordState, Step
from squadops.deploy.readings import CheckRow, ScriptEnd, Tree
from squadops.deploy.release_files import ReleaseFiles
from squadops.deploy.rules import MigrationKind
from squadops.ports.deploy import DeployHostError
from tests.unit.cycles.test_api_cycles import (  # noqa: F401 - the runtime's launch route
    client,
    mock_cycle_registry,
    mock_flow_executor,
    mock_project_registry,
    mock_squad_profile,
)
from tests.unit.deploy.test_deploy_api import NoFiles, Realm
from tests.unit.deploy.world import A, B, C, Deployment, ServiceStopped

ROOT = Path(__file__).resolve().parents[3]
_DEV = ROOT / "scripts" / "dev"
SIP = ROOT / "sips" / "accepted" / "SIP-0119-Deploy-Route.md"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _DEV / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rows_file = _load("loaded_check_rows")
verify_loaded = _load("verify_loaded")
demo = _load("deploy_route_demonstration")

#: Who is signed in where. The first two are the ones the driver is given.
TOKENS = {
    "deployer": "the-deployer/s-deployer/deployer",
    "verifier": "the-verifier/s-verifier/deploy-verifier",
    "owner": "squadops-cli/u-owner/admin",
    "operator": "squadops-cli/u-operator/operator",
}
_CONFIG = """[api]
base_url = "http://runtime.test"
[deployer]
base_url = "http://deployer.test"
"""
_QUIET = box_quietness([Model("m")], [EngineReading("ollama", ())])
_PROCEDURE = (ROOT / "docs" / "ops" / "deploy_recovery.md").read_text(encoding="utf-8")


class Stand:
    """The deploy's host, the two services on it, and the people. ``stand(act)`` runs the driver."""

    def __init__(self, tmp_path: Path, runtime, monkeypatch, capsys) -> None:
        self.folder, self.homes = tmp_path / "round", tmp_path / "homes"
        self.directory = tmp_path / "deploy"
        self._row = self.directory / demo.ROW_FILE
        self._row.parent.mkdir(parents=True)
        self._row.parent.with_suffix(".yaml").write_text(
            "checks:\n- {id: 1, container: squadops-runtime-api, what: x, code: print(1), expect: 1}\n"
        )
        for who, token in TOKENS.items():
            self.sign_in(who, token)
        self._capsys = capsys
        self.asked: list[tuple[str, str, str]] = []
        self.printed = ""
        self.lose_the_answer = False
        #: A deploy's script, once it runs: a test says how it ends.
        self._tell: queue.Queue[str] = queue.Queue()
        self._runs, self._steps = threading.Event(), None
        self.frozen: str | None = None

        self.d = Deployment()
        world = self.d.world
        self._rehearse, self._script, self._end = (
            world.rehearse,
            world.run_deploy,
            world.end_processes_of,
        )
        world.run_deploy, world.end_processes_of = self._run_deploy, self._end_processes_of
        world.run_checks = self._run_checks
        world.tree = lambda: Tree(world.head, (demo.ROW_FILE,) if self._row.exists() else ())
        self._service_starts()

        self._runtime, self.runtime_up = runtime.app, True
        self._runtime.include_router(health_router)
        self._runtime.state.campaign_registry = self._runtime.state.box_reader = self
        self._real = httpx.Client
        monkeypatch.setattr(httpx, "Client", self._client)
        for name in ("SQUADOPS_TOKEN", "SQUADOPS_DEPLOYER_URL", "XDG_CONFIG_HOME"):
            monkeypatch.delenv(name, raising=False)

    def sign_in(self, who: str, token: str, *, for_s: float = 3600) -> None:
        home = self.homes / who / "squadops"
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.toml").write_text(_CONFIG)
        kept = {
            "access_token": token,
            "refresh_token": None,
            "expires_at": time.time() + for_s,
            "token_endpoint": "http://realm.test",
            "client_id": token.split("/")[0],
            "grant_type": "client_credentials",
        }
        (home / "token.json").write_text(json.dumps(kept))

    def __call__(self, act: str, *more: str) -> tuple[int, str]:
        args = [act, "--folder", str(self.folder)]
        if act not in ("status", "record"):
            for who in ("deployer", "verifier"):
                args += [f"--{who}-home", str(self.homes / who)]
        code = demo.main([*args, *more])
        self._settle()
        said = "".join(self._capsys.readouterr())
        self.printed += said
        return code, said

    @property
    def lines(self) -> list[dict]:
        kept = self.folder / "acts.jsonl"
        return [json.loads(x) for x in kept.read_text().splitlines()] if kept.exists() else []

    # The network.

    def _client(self, *, base_url: str, headers: dict, **_):
        stand, name = self, httpx.URL(base_url).host.split(".")[0]
        up = {"deployer": self.service_up, "runtime": self.runtime_up}[name]
        if not up:

            def refused(request):
                raise httpx.ConnectError("connection refused", request=request)

            return self._real(
                base_url=base_url, headers=headers, transport=httpx.MockTransport(refused)
            )

        class Client(TestClient):
            def request(self, method, url, **more):
                stand.asked.append((method, str(url), headers["Authorization"]))
                answer = super().request(method, url, **more)
                if stand.lose_the_answer:
                    raise httpx.ReadError("the connection was reset")
                return answer

        served = self._service if name == "deployer" else self._runtime
        return Client(served, base_url=base_url, headers=headers)

    # The deploy service, and the host under it.

    def _service_starts(self) -> None:
        self.d.start()
        self.d.service._spawn = self._in_a_thread
        self._service = create_app(
            self.d.service,
            auth=Realm(),
            procedure=lambda: _PROCEDURE,
            release_files=ReleaseFiles(NoFiles()),
        )
        self.service_up = True

    def _service_stops(self) -> None:
        """The unit ends the process, and with it every script of a step that was under way."""
        self.service_up, self.d.journal.dead = False, True
        if self._steps is not None and self._steps.is_alive():
            self._tell.put("the service stopped")
            self._steps.join(10)
        self.d.world.processes, self.frozen = [], None

    def _in_a_thread(self, work: Callable[[], None]) -> threading.Thread:
        self._runs.clear()

        def steps() -> None:
            try:
                work()
            except ServiceStopped:
                pass

        self._steps = threading.Thread(target=steps, daemon=True)
        self._steps.start()
        return self._steps

    def _settle(self) -> None:
        """Until the steps have ended, or a deploy's script runs."""
        until = time.monotonic() + 10
        while self._steps is not None and self._steps.is_alive() and not self._runs.is_set():
            assert time.monotonic() < until, "the steps neither ended nor reached the script"
            time.sleep(0.002)

    def _run_deploy(self, record_id: str) -> ScriptEnd:
        self.d.world.processes = [record_id]
        self._runs.set()
        how = self._tell.get(timeout=30)
        self._runs.clear()
        self.d.world.processes = []
        if how == "the service stopped":
            raise ServiceStopped
        if how == "a rollback ended it":
            raise DeployHostError("the script was ended")
        return self._script(record_id)

    def _end_processes_of(self, record_id: str) -> None:
        if self.d.world.processes == [record_id]:
            self._tell.put("a rollback ended it")
            self.frozen = None
            self._steps.join(10)
        self._end(record_id)

    def _run_checks(self, record_id: str) -> tuple[ScriptEnd, tuple[CheckRow, ...]]:
        """The rows of the directory, each run and judged as the revision's own script does it."""
        read = []
        for row in rows_file.rows_at(self._row.parent.with_suffix(".yaml")):
            assert row["container"] == "squadops-runtime-api"
            # The environment by value: the driver changes it, in another thread, as this starts.
            ran = subprocess.run(
                [sys.executable, "-c", row["code"]],
                capture_output=True,
                text=True,
                env=dict(os.environ),
            )
            why = verify_loaded.judge(row["expect"], ran.returncode, ran.stdout, ran.stderr)
            read.append(CheckRow(str(row["id"]), why is None, why or ""))
        return ScriptEnd(int(any(not r.passed for r in read)), (), "/log"), tuple(read)

    def goes_on(self, for_: timedelta = timedelta(0)) -> None:
        """Time passes. A script that runs, and isn't frozen, comes to its end."""
        self.d.clock.now += for_
        if self._runs.is_set() and self.frozen is None:
            self._tell.put("it ended")
            self._steps.join(10)

    # The runtime's box, as its own code reads it.

    async def box_lease(self) -> BoxLease | None:
        held, now = self.d.world.lease, datetime.now(UTC)
        if held is None:
            return None
        return BoxLease(
            LeaseHolder.DEPLOY,
            "deploy-service",
            now,
            deploy_id=held.deploy_id,
            # The world's clock isn't this one's: what is kept is how far off it is.
            overdue_at=now + (self.d.world.overdue_at - self.d.clock.now),
        )

    async def verdict(self, _campaign_id):
        return launch_verdict(await self.box_lease(), _QUIET, datetime.now(UTC))

    # The people. Each command is done as it was printed.

    def _cli(self, who: str, command: str) -> str:
        environment = {"XDG_CONFIG_HOME": str(self.homes / who)}
        return CliRunner(env=environment).invoke(cli, shlex.split(command)[1:]).output

    def does(self, said: str) -> None:
        done = 0
        script = re.search(r"^cat > .*?^ROW$", said, re.S | re.M)
        in_the_directory = [script[0]] if script else re.findall(r"^  (rm .+)$", said, re.M)
        for command in in_the_directory:
            subprocess.run(["bash", "-c", command], cwd=self.directory, check=True)
            done += 1
        for command in re.findall(r"^  ((?:squadops|sudo|docker|until) .+)$", said, re.M):
            words = shlex.split(command)
            if command.startswith("squadops deploys authorize"):
                given = "authorized: auth_" in self._cli("owner", command)
                assert given == ("--apply" in words)
            elif command.startswith("squadops cycles create"):
                launch, into = command.split(" 2>&1 | tee ")
                Path(shlex.split(into)[0]).write_text(self._cli("operator", launch))
                if self.d.world.lease is None:
                    self.d.world.live = "run_in_flight"
            elif command.startswith("squadops cycles cancel play_game cyc_"):
                self.d.world.live = None
            elif words[:2] == ["sudo", "systemctl"]:
                assert (ROOT / "infra/systemd" / f"{words[3]}.service").is_file()
                {"stop": self._service_stops, "start": self._service_starts}[words[2]]()
            elif words[0] == "docker":
                compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
                assert words[2] in re.findall(r"^ +container_name: (\S+)", compose, re.M)
                self.runtime_up = self.d.world.running["runtime-api"] = words[1] == "start"
            else:
                self.frozen = re.fullmatch(
                    r"until p=.*grep -lzx 'SQUADOPS_DEPLOY_RECORD=(\S+)' .* kill -STOP \$p", command
                )[1]
                assert self.d.world.processes == [self.frozen]
            done += 1
        assert done, f"nothing here says what to do:\n{said}"

    def makes(self, act, *more: str) -> str:
        """One act: made, and when it waits for somebody, made again once that is done. What a request
        needs done first is said by ``status``."""
        if act.by_hand and act.pending is None:
            self.does(self("status")[1])
        code, said = self(act.name, *more)
        if code == demo.DIDNT_HOLD:
            if act.by_hand:
                self.does(said)
            self.goes_on(act.lasts)
            code, said = self(act.name, *more)
        assert code == demo.HELD, said
        return said

    def makes_up_to(self, name: str) -> None:
        for act in demo.ACTS:
            if act.name == name:
                return
            self.makes(act, *revision_for(act.name))


def revision_for(act: str) -> tuple[str, ...]:
    revision = {"authorize": B, "authorize-failing": C}.get(act)
    return ("--revision", revision) if revision else ()


@pytest.fixture
def stand(tmp_path, client, monkeypatch, capsys) -> Stand:  # noqa: F811 - the imported fixture
    return Stand(tmp_path, client, monkeypatch, capsys)


def _held(stand: Stand) -> list[str]:
    return [line["act"] for line in stand.lines if line["held"]]


def test_step_one_goes_from_what_nobody_verified_to_a_known_good_revision(stand):
    stand.makes_up_to("authorize-failing")

    first = [act.name for act in demo.ACTS if act.step == 1]
    assert _held(stand) == first
    now = stand.d.current
    assert (now["known_good"]["revision"], now["verified_before_it"]["revision"]) == (B, A)
    assert (now["box_held_by"], now["recovery_needed"]) == (None, False)

    line = {x["act"]: x for x in stand.lines if x["held"]}
    found = line["refused-unverified"]["answer"]
    assert found["refusal"] == "in_service_unverified"
    assert stand.d.service.record(found["record_id"]).revision == A
    assert line["rehearsed"]["answer"]["passed"] is True
    deployed = line["verify-deploy"]
    assert (deployed["asked_by"], deployed["answer"]["asked_by"]) == (
        "the verifier",
        "the-deployer (deployer)",
    )
    assert deployed["answer"]["verified_by"] == "the-verifier (deploy-verifier)"
    record = stand.d.service.record(deployed["answer"]["record_id"])
    assert (record.revision, record.state) == (B, RecordState.VERIFIED)
    assert line["deploy"]["request"]["body"] == {
        "action": "deploy",
        "revision": B,
        "idempotency_key": f"demonstration-{line['deploy']['demonstration']}-deploy-0",
    }


@pytest.mark.parametrize("restores", [False, True], ids=["no migration", "a restore is needed"])
def test_the_whole_demonstration_is_made_by_doing_what_it_says(stand, restores):
    """Bugs caught: a command that doesn't do what its step needs, since the step after it doesn't
    hold; and a second rollback that nobody asked the owner about."""
    world = stand.d.world
    if restores:
        for revision in (B, C):
            world.migrations[revision] = {
                **world.migrations[revision],
                "2400_split.sql": MigrationKind.RESTORE,
            }
    for act in demo.ACTS:
        assert f"next: {act.name}." in stand("status")[1]
        stand.makes(act, *revision_for(act.name))

    assert _held(stand) == [act.name for act in demo.ACTS]
    now, line = stand.d.current, {x["act"]: x["answer"] for x in stand.lines if x["held"]}
    assert (now["known_good"]["revision"], now["box_held_by"]) == (A, None)
    assert (world.broken, world.login, world.runtime_answers) == ([], True, True)
    states = [stand.d.service.record(line[act]["record_id"]).state.value for act in (
        "deploy-failing", "deploy-again", "deploy-once-more", "rollback", "rollback-before",
    )]  # fmt: skip
    assert states == ["failed", "interrupted", "interrupted", "verified", "verified"]
    assert line["launch-refused"]["names"] == line["deploy-failing"]["record_id"]
    assert line["launch-accepted"]["cycle_id"].startswith("cyc_")
    assert line["authorize-restore"]["a_restore_is_needed"] is restores
    assert len(world.kept) == int(restores), "the databases that a restore put aside"

    code, said = stand("record")
    assert code == demo.HELD
    assert f"{len(demo.ACTS)} of {len(demo.ACTS)} acts are made." in said
    assert "**not made**" not in said and "Nothing. Each act held when it was made." in said
    assert all(f"(`{act.name}`)" in said for act in demo.ACTS)


def test_nothing_of_a_sign_in_reaches_the_record_or_the_screen(stand):
    """The record is published. A person's name isn't in it either: the service's journal has those."""
    stand.makes_up_to("deploy-failing")
    stand("record")
    kept = (stand.folder / "acts.jsonl").read_text()
    for text in (kept, stand.printed):
        assert 'Authorization"' not in text and "Bearer" not in text
        assert not [token for token in TOKENS.values() if token in text]
        assert not re.search(r"(s-deployer|s-verifier|u-owner)(-name)?", text)
        assert "deployer.test" not in text and "runtime.test" not in text
    assert str(stand.homes) not in kept


def test_each_identity_asks_with_its_own_sign_in(stand, monkeypatch):
    """Bug caught: a token in the environment, which the CLI takes before a kept one, sent for both. The
    verifier would then be whoever deployed. It stands again afterwards."""
    monkeypatch.setenv("SQUADOPS_TOKEN", TOKENS["owner"])
    stand.makes_up_to("rehearse")
    by = {url: auth for method, url, auth in stand.asked if method == "POST"}
    found = stand.lines[-1]["answer"]["record_id"]
    assert by[f"/api/v1/deploys/{found}/verifications"] == f"Bearer {TOKENS['verifier']}"
    assert by["/api/v1/deploys"] == f"Bearer {TOKENS['deployer']}"
    assert os.environ["SQUADOPS_TOKEN"] == TOKENS["owner"]
    assert "XDG_CONFIG_HOME" not in os.environ


@pytest.mark.parametrize(
    ("token", "refusal", "says"),
    [
        (TOKENS["deployer"], "none named", "FORBIDDEN"),
        ("the-deployer/s-another/deploy-verifier", "verifier_is_deployer", "doesn't verify it"),
    ],
    ids=["the deployer's own sign-in", "the deployer's client in another role"],
)
def test_a_verifier_who_is_the_deployer_is_refused_and_the_demonstration_stops_there(
    stand, token, refusal, says
):
    stand.sign_in("verifier", token)
    stand.makes_up_to("verify-found")
    code, said = stand("verify-found")

    assert code == demo.DIDNT_HOLD
    assert 'result: saw null, expected "matched"' in said
    line = stand.lines[-1]
    assert (line["act"], line["held"]) == ("verify-found", False)
    assert line["answer"]["refusal"] == refusal and says in line["answer"]["said"]
    assert line["expected"]["state"] == "verified"
    found = stand.lines[-2]["answer"]["record_id"]
    assert stand.d.service.record(found).verification is None

    kept = len(stand.lines)
    assert stand("rehearse")[0] == demo.NOT_MADE
    assert len(stand.lines) == kept
    assert "- `verify-found`" in stand("record")[1]


def test_an_act_out_of_its_turn_asks_nothing(stand):
    code, said = stand("deploy")
    assert (code, stand.asked, stand.lines) == (demo.NOT_MADE, [], [])
    assert "deploy is out of order: in-service-unverified comes first" in said


def test_an_act_that_held_is_made_again_only_when_told(stand):
    """Bug caught: a second deploy, or a rehearsal of an hour, from a command that was only repeated."""
    stand.makes_up_to("deploy")
    kept, asked = stand.lines, len(stand.asked)
    code, said = stand("rehearse")
    assert (code, stand.lines, len(stand.asked)) == (demo.HELD, kept, asked)
    assert f"rehearse: held at {kept[-2]['at']}" in said

    # Made again, it is a new request, and what rested on the first one is to be made again too.
    assert stand("rehearse", "--again")[0] == demo.HELD
    first, second = [x["answer"]["record_id"] for x in stand.lines if x["act"] == "rehearse"]
    assert first != second
    assert stand("deploy")[0] == demo.NOT_MADE
    assert "next: rehearsed." in stand("status")[1]


def test_a_request_whose_answer_was_lost_is_asked_again_and_is_one_deploy(stand):
    """Bug caught: a key of its own for each try. The second deploy would be refused, since the first is
    under way, or be a second one."""
    stand.makes_up_to("deploy")
    stand.lose_the_answer = True
    code, said = stand("deploy")
    assert (code, stand.lines[-1]["answer"]) == (demo.DIDNT_HOLD, {"answers": False})
    assert "answers: false" in said

    stand.lose_the_answer = False
    assert stand("deploy")[0] == demo.HELD
    deploys = [r for r in stand.d.service.records() if r.kind == "deploy" and r.revision == B]
    going = [r.record_id for r in deploys if r.state is RecordState.RUNNING]
    assert going == [stand.lines[-1]["answer"]["record_id"]]


@pytest.mark.parametrize("wait", [(), ("--wait", "2")], ids=["once", "waiting"])
def test_a_service_that_doesnt_answer_is_written_down_as_that(stand, monkeypatch, wait):
    clock = _the_clock(monkeypatch, stand)
    stand.service_up = False
    code, said = stand("in-service-unverified", *wait)
    assert code == demo.DIDNT_HOLD
    assert "in-service-unverified: didn't hold" in said
    [line] = stand.lines
    assert (line["held"], line["answer"]) == (False, {"answers": False})
    assert clock.now == (120 if wait else 0)


def test_no_sign_in_is_said_and_nothing_is_written(stand):
    (stand.homes / "deployer/squadops/token.json").unlink()
    code, said = stand("in-service-unverified")
    assert (code, stand.asked, stand.lines) == (demo.NOT_MADE, [], [])
    assert "the deployer isn't signed in" in said and "squadops login" in said


def test_a_sign_in_that_ends_during_a_wait_is_no_answer_of_the_service(stand, monkeypatch):
    """Bug caught: a deploy that goes well written down as one that didn't, since nobody was signed in to
    read it. A client's own sign-in can't be renewed, and is shorter than a deploy."""
    stand.makes_up_to("deployed")
    kept = stand.lines

    def ends() -> None:
        stand.sign_in("deployer", TOKENS["deployer"], for_s=0)

    _the_clock(monkeypatch, stand, {2: ends})
    code, said = stand("deployed", "--wait", "60")
    assert (code, stand.lines) == (demo.NOT_MADE, kept)
    assert "the deployer has to sign in again" in said


def test_a_record_that_cant_be_read_isnt_taken_as_an_empty_one(stand):
    """Bug caught: a new demonstration begun over the one that was under way."""
    assert stand("in-service-unverified")[0] == demo.HELD
    with (stand.folder / "acts.jsonl").open("a") as kept:
        kept.write('{"act": "auth')
    code, said = stand("status")
    assert code == demo.NOT_MADE and "line 2 of" in said


@pytest.mark.parametrize(
    ("revision", "why"),
    [("b" * 9, "a full commit id"), (A, "is what is in service")],
    ids=["a short id", "what already runs"],
)
def test_a_revision_that_cant_be_demonstrated_is_refused_before_it_is_asked_for(
    stand, revision, why
):
    stand.makes_up_to("authorize")
    asked = len(stand.asked)
    code, said = stand("authorize", "--revision", revision)
    assert (code, len(stand.asked)) == (demo.NOT_MADE, asked)
    assert why in said


def _the_clock(monkeypatch, stand: Stand, at: dict[int, Callable[[], None]] | None = None):
    """The driver's own clock. ``at`` is what happens after so many readings."""
    clock = SimpleNamespace(now=0.0, slept=0)

    def sleep(seconds: float) -> None:
        clock.now += seconds
        clock.slept += 1
        (at or {}).get(clock.slept, lambda: None)()

    monkeypatch.setattr(
        demo, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep, time=time.time)
    )
    return clock


def test_a_wait_reads_each_change_once_and_ends_when_it_holds(stand, monkeypatch):
    stand.makes_up_to("deployed")
    clock = _the_clock(monkeypatch, stand, {3: stand.goes_on})
    kept, asked = len(stand.lines), len(stand.asked)
    code, said = stand("deployed", "--wait", "60")

    assert (code, clock.slept) == (demo.HELD, 3)
    changes = re.findall(r"^\d\d:\d\d:\d\dZ (.+)$", said, re.M)
    assert [json.loads(c)["state"] for c in changes] == ["running", "waiting_for_verification"]
    assert {method for method, *_ in stand.asked[asked:]} == {"GET"}
    assert len(stand.lines) == kept + 1


def test_a_wait_ends_by_itself(stand, monkeypatch):
    """Bug caught: a wait that goes on for as long as the step it waits for hangs."""
    stand.makes_up_to("deployed")
    clock = _the_clock(monkeypatch, stand)
    code, said = stand("deployed", "--wait", "5")
    assert (code, clock.now) == (demo.DIDNT_HOLD, 300)
    assert stand.lines[-1]["waits_for"] == "the deploy service"
    assert len(re.findall(r"^\d\d:\d\d:\d\dZ ", said, re.M)) == 1


def test_a_request_has_no_wait(stand):
    """Bug caught: a deploy asked for again and again until one is accepted."""
    with pytest.raises(SystemExit) as refused:
        stand("deploy", "--wait", "5")
    assert refused.value.code == 2
    assert stand.asked == []


def test_a_launch_from_before_isnt_read_as_this_one(stand):
    """Bug caught: an accepted launch's file, left from an earlier round, taken for the refusal's."""
    stand.makes_up_to("launch-refused")
    said = stand.folder / "launch-refused.txt"
    said.write_text(stand._cli("operator", demo.LAUNCH))
    os.utime(said, (time.time() - 3600,) * 2)
    code, printed = stand("launch-refused")
    assert (code, stand.lines[-1]["answer"]["launch"]) == (demo.DIDNT_HOLD, "not seen")
    assert stand.lines[-1]["waits_for"] == "an operator"
    stand.does(printed)
    assert stand("launch-refused")[0] == demo.HELD


def test_the_bounds_are_the_services_own():
    lasts = {act.name: act.lasts for act in demo.ACTS}
    assert lasts["failed-overdue"] == STANDING_BOUND
    assert lasts["rehearsed"] == STEP_BOUNDS[Step.BACKUP] + STEP_BOUNDS[Step.REHEARSE]
    assert lasts["hung"] >= STEP_BOUNDS[Step.DEPLOY]


@pytest.mark.skipif(
    sys.platform != "linux", reason="the mark is read from /proc, as the service does"
)
def test_the_command_that_hangs_a_step_freezes_that_records_script_and_no_other(
    stand, tmp_path, monkeypatch
):
    """And the service still ends it: a frozen process doesn't act on the first signal it is sent."""
    monkeypatch.setattr(deploy_shell, "_GONE_WITHIN_S", 0.3)
    shell = deploy_shell.Shell(lambda: ())
    stand.makes_up_to("hung")
    record = stand.lines[-1]["answer"]["record_id"]
    _, said = stand("hung")
    command = re.search(r"^  (until .+)$", said, re.M)[1]
    threads = [
        threading.Thread(
            target=shell.script,
            args=(name, ["bash", "-c", "sleep 60; true"]),
            kwargs={"cwd": tmp_path, "log": tmp_path / f"{name}.log"},
        )
        for name in (record, "another-record")
    ]

    def states(name: str) -> set[str]:
        stats = [Path(f"/proc/{pid}/stat").read_text() for pid in shell.marked(name)]
        return {stat.rsplit(")", 1)[1].split()[0] for stat in stats}

    try:
        for thread in threads:
            thread.start()
        until = time.monotonic() + 10
        while min(len(shell.marked(name)) for name in (record, "another-record")) < 2:
            assert time.monotonic() < until
            time.sleep(0.02)
        subprocess.run(["bash", "-c", command], check=True, timeout=10)
        until = time.monotonic() + 10
        while states(record) != {"T"} and time.monotonic() < until:
            time.sleep(0.02)
        # #3918: the untouched record is asked for what the test means — no stopped process —
        # not for asleep at one instant: a process running or waiting on disk reads R or D.
        assert (states(record), "T" not in states("another-record")) == ({"T"}, True)
        shell.end_marked(record)
        threads[0].join(10)
        assert not threads[0].is_alive()
        assert threads[1].is_alive()
    finally:
        for name, thread in zip((record, "another-record"), threads, strict=True):
            shell.end_marked(name)
            thread.join(10)


# The table, against the text it is of.


def _section_4() -> str:
    text = SIP.read_text(encoding="utf-8")
    return re.search(r"^## 4\. .*?(?=^## 5\. )", text, re.S | re.M)[0]


def test_each_act_is_named_by_words_of_section_4():
    """Bug caught: §4 amended, and a demonstration still made of what it said before."""
    section = " ".join(_section_4().replace("**", "").split())
    assert [act.name for act in demo.ACTS if act.words not in section] == []
    assert [act.step for act in demo.ACTS] == sorted(act.step for act in demo.ACTS)
    assert {act.step for act in demo.ACTS} == {1, 2, 3, 4, 5}


def test_the_table_has_section_4s_rows_and_each_source_exists():
    rows = re.findall(r"^\| (.+?) \| .+ \|$", _section_4().replace("**", ""), re.M)
    assert [row.requirement for row in demo.ROWS] == [
        r for r in rows if r != "the plan's requirement"
    ]
    acts = {act.name for act in demo.ACTS}
    for row in demo.ROWS:
        assert row.acts or row.tests or row.no_test_for, row.requirement
        assert set(row.acts) <= acts, row.requirement
        for test in row.tests:
            file, name = test.split("::")
            tree = ast.parse((ROOT / file).read_text(encoding="utf-8"))
            kinds = (ast.FunctionDef, ast.AsyncFunctionDef)
            assert name in {n.name for n in tree.body if isinstance(n, kinds)}, test
