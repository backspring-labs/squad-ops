"""SIP-0111 §5.6 (#2199): the engine switch fails closed, and verifies what it started against the recipe."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from tests.unit.scripts import meminfo_reading

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "engine_switch", ROOT / "scripts/dev/ops/engine_switch.py"
)
es = importlib.util.module_from_spec(_spec)
sys.modules["engine_switch"] = es  # its dataclass resolves annotations through sys.modules
_spec.loader.exec_module(es)

GIB = 2**30
RECIPE = {
    "name": "qwen27b-mlx4",
    "served_id": "qwen3.8-27b-tf-mlx4",
    "image": "squadops-tensorfold:0.6.6-cb2ebf05",
    "checkpoint": {"container_path": "/cache/hf/hub/models--TensorFold--x/snapshots/abc"},
    "context": 65536,
    "memory_reserve_gib": 20,
    "serve_flags": ["--drafter", "/cache/hf/hub/models--z-lab--d/snapshots/def"],
}


_RECORD_DEPLOY = es.record_deploy


@pytest.fixture(autouse=True)
def _no_resident_recipe(monkeypatch):
    """No test reads the box's own TensorFold container: none runs unless a test says so (#3353)."""
    monkeypatch.setattr(es, "resident_recipe", lambda: None)


@pytest.fixture
def rec(tmp_path):
    return es.Record(tmp_path / "switch.jsonl")


@pytest.fixture(autouse=True)
def _lock_in_tmp(monkeypatch, tmp_path):
    """Every command that moves an engine takes the host's lock (#2288). No test takes the real
    one, under the main checkout, which a live switch may hold."""
    monkeypatch.setattr(es, "LOCK", tmp_path / "locks" / ".switch.lock")


@pytest.fixture(autouse=True)
def recorded(monkeypatch):
    """No test writes a real deploy record: ``main`` records after every completed switch and
    restoration (#2284), and the real recorder runs docker in the main checkout. The commands it
    was asked to record are kept, and a test sets ``ok`` to make the record fail."""
    asked = SimpleNamespace(commands=[], ok=True)

    def fake(rec, command):
        asked.commands.append(command)
        rec.write("deploy_recorded" if asked.ok else "deploy_record_failed")
        return asked.ok

    monkeypatch.setattr(es, "record_deploy", fake)
    return asked


@pytest.fixture(autouse=True)
def _a_known_memory_reading(monkeypatch, tmp_path):
    """Every record line carries the box's memory, read from ``/proc/meminfo``. No test reads the
    real box's: macOS has none to read (#2976), and a Linux box's is whatever it happens to be."""
    meminfo_reading.install(monkeypatch, es, tmp_path)


class _Resp:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body


def _steps(rec) -> list[str]:
    return [json.loads(line)["step"] for line in rec.path.read_text().splitlines()]


def test_the_serve_command_carries_every_pin_the_recipe_names():
    """Bug caught: a recipe field (the window, the reserve, a flag) silently left off the command line, so the
    engine serves its own default and the record claims the recipe."""
    cmd = es.serve_command(RECIPE)
    serve = cmd[cmd.index(RECIPE["image"]) + 1 :]
    assert serve[:2] == ["serve", RECIPE["checkpoint"]["container_path"]]
    assert ["--context", "65536"] == serve[serve.index("--context") : serve.index("--context") + 2]
    assert serve[-2:] == RECIPE["serve_flags"]
    assert "TENSORFOLD_MEMORY_RESERVE_GIB=20" in cmd
    assert "127.0.0.1:8090:8080" in cmd  # never published beyond the host's loopback


def test_the_engine_comes_back_after_a_reboot_unless_it_was_stopped():
    """#2932: started with no policy, TensorFold stayed down after the 11-05 power loss while every
    compose service came back. Bug caught: the policy dropped, set to ``always`` (which restarts a
    container the watchdog killed on memory pressure, at the next daemon start), or placed after the
    image, where the engine reads it as its own argument and docker never sees it."""
    cmd = es.serve_command(RECIPE)
    options = cmd[: cmd.index(RECIPE["image"])]
    serve = cmd[cmd.index(RECIPE["image"]) :]

    assert options[options.index("--restart") + 1] == "unless-stopped"
    assert "--restart" not in serve


def test_key_registry_selects_squadops_without_disabling_independent_callers(tmp_path):
    path = tmp_path / "keys"
    original = (
        "# shared engine\ncaller-a: a-fixture\nsquadops: squad-fixture\ncaller-b: b-fixture\n"
    )
    path.write_text(original)
    assert es.api_key(path) == "squad-fixture"
    assert path.read_text() == original
    path.write_text("legacy-fixture\n")
    assert es.api_key(path) == "legacy-fixture"
    for malformed in ("squadops: first\nsquadops: second", "caller-a: fixture", "# empty\n"):
        path.write_text(malformed)
        with pytest.raises(es.SwitchFailed, match="values withheld"):
            es.api_key(path)


def test_a_recipe_missing_a_pin_is_refused(tmp_path):
    path = tmp_path / "r.yaml"
    path.write_text(yaml.safe_dump({k: v for k, v in RECIPE.items() if k != "context"}))
    with pytest.raises(es.SwitchFailed, match="lacks context"):
        es.load_recipe(path)


@pytest.mark.parametrize(
    ("models", "window", "available", "match"),
    [
        ({"data": [{"id": "someone-else"}]}, 65536, 40 * GIB, "lack the recipe's"),
        ({"data": [{"id": "qwen3.8-27b-tf-mlx4"}]}, 32768, 40 * GIB, "served window 32768"),
        ({"data": [{"id": "qwen3.8-27b-tf-mlx4"}]}, 65536, 12 * GIB, "after load"),
    ],
    ids=["wrong-model", "wrong-window", "below-the-after-load-floor"],
)
def test_verification_refuses_what_the_recipe_did_not_ask_for(
    monkeypatch, rec, models, window, available, match
):
    """Bugs caught: an engine serving another model or a different window read as the recipe's; a load that
    left less than the 16 GiB floor accepted."""
    monkeypatch.setattr(es, "tf_get", lambda path, **kw: _Resp(models))
    monkeypatch.setattr(
        es, "tf_post", lambda path, body, timeout=600: _Resp({"max_model_len": window})
    )
    monkeypatch.setattr(
        es,
        "run",
        lambda *a, **k: type(
            "P",
            (),
            {"stdout": json.dumps(es.serve_args(RECIPE))},
        )(),
    )
    monkeypatch.setattr(es, "mem_available", lambda: available)
    with pytest.raises(es.SwitchFailed, match=match):
        es.verify_tensorfold(rec, RECIPE)


@pytest.mark.parametrize(
    "running",
    [
        [*es.serve_args(RECIPE), "--parallel", "2"],
        es.serve_args(RECIPE)[:-2],
    ],
    ids=["a-flag-the-recipe-lacks", "a-flag-it-has-missing"],
)
def test_a_command_line_that_isnt_exactly_the_recipes_is_refused(monkeypatch, rec, running):
    """#3340. Bug caught: the subset check took the single-stream recipe's flags for a
    `--parallel 2` container's, so production's two recipes read as one."""
    monkeypatch.setattr(
        es, "tf_get", lambda path, **kw: _Resp({"data": [{"id": RECIPE["served_id"]}]})
    )
    monkeypatch.setattr(
        es, "tf_post", lambda path, body, timeout=600: _Resp({"max_model_len": 65536})
    )
    monkeypatch.setattr(es, "run", lambda *a, **k: type("P", (), {"stdout": json.dumps(running)})())
    monkeypatch.setattr(es, "mem_available", lambda: 100 * GIB)
    with pytest.raises(es.SwitchFailed, match="not the recipe's"):
        es.verify_tensorfold(rec, RECIPE)


def test_the_release_is_not_confirmed_while_anything_holds_the_gpu(monkeypatch, rec):
    """Bug caught: TensorFold started while Ollama's runner still held the GPU: two engines in unified memory."""
    monkeypatch.setattr(
        es, "gpu_compute_processes", lambda: ["4022774, /usr/lib/ollama/llama-server"]
    )
    monkeypatch.setattr(es, "mem_available", lambda: 110 * GIB)
    monkeypatch.setattr(es.time, "sleep", lambda s: None)
    with pytest.raises(es.SwitchFailed, match="GPU process"):
        es.wait_released(rec, "released_for_tensorfold", timeout=0)


def test_a_memory_reading_is_the_kernels_kibibytes_in_gib(rec):
    """Bug caught: the kernel's kibibytes read as bytes, so 100 GiB available reads as 0.1 and the
    residency check that guards the switch compares against the wrong thousandth; or swap in use
    taken as the swap that is free."""
    assert es.mem_available() == 100 * GIB
    assert es.memory() == {
        "mem_available_gib": meminfo_reading.MEM_AVAILABLE_GIB,
        "swap_used_gib": meminfo_reading.SWAP_USED_GIB,
    }

    rec.write("probe")

    line = json.loads(rec.path.read_text())
    assert (line["step"], line["mem_available_gib"], line["swap_used_gib"]) == ("probe", 100.0, 1.5)


def test_a_reading_without_memavailable_fails_the_switch(monkeypatch, tmp_path):
    """Bug caught: a kernel reading with no ``MemAvailable`` taken as zero, or as plenty. Residency
    is then unknown, and the switch says so."""
    meminfo_reading.install(monkeypatch, es, tmp_path, "MemTotal: 127535064 kB\n")

    with pytest.raises(es.SwitchFailed, match="MemAvailable unreadable"):
        es.mem_available()


def test_a_failed_switch_restores_ollama_and_says_so(monkeypatch, tmp_path, recorded):
    """Entered at ``main``, as the overnight driver runs it. Bug caught: a switch that fails after Ollama was
    stopped and leaves the box with no engine, or restores without recording that it failed."""
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(
        es.sys, "argv", ["engine_switch.py", "to-tensorfold", str(tmp_path / "r.yaml")]
    )
    calls = []

    def fail(rec, recipe_path, ready_timeout, *, move_clients):
        calls.append("to_tensorfold")
        raise es.SwitchFailed("tensorfold exited during startup")

    monkeypatch.setattr(es, "to_tensorfold", fail)
    monkeypatch.setattr(es, "to_ollama", lambda rec: calls.append("to_ollama"))

    assert es.main() == 2
    (record,) = tmp_path.glob("*.jsonl")
    steps = [json.loads(line)["step"] for line in record.read_text().splitlines()]
    assert calls == ["to_tensorfold", "to_ollama"]
    assert steps == ["failed", "restored", "deploy_recorded"]
    assert recorded.commands == ["to-ollama (restoration)"]


@pytest.mark.parametrize(
    ("previous_restores", "calls", "steps", "commands"),
    [
        (
            True,
            ["to_tensorfold:new.yaml", "to_tensorfold:qwen27b-nvfp4.yaml"],
            ["resident", "failed", "restored", "deploy_recorded"],
            ["to-tensorfold (restoration)"],
        ),
        (
            False,
            ["to_tensorfold:new.yaml", "to_tensorfold:qwen27b-nvfp4.yaml", "to_ollama"],
            ["resident", "failed", "restoration_to_previous_failed", "restored", "deploy_recorded"],
            ["to-ollama (restoration)"],
        ),
    ],
    ids=["back-to-the-recipe-that-served", "then-ollama-if-that-fails"],
)
def test_a_failed_switch_restores_the_recipe_that_was_serving_before_ollama(
    monkeypatch, tmp_path, recorded, previous_restores, calls, steps, commands
):
    """#3353, entered at ``main``. Bug caught: a candidate recipe that failed its switch leaving
    production on Ollama, though the qualified TensorFold recipe had been serving: the rollback
    Phase 0's 0A asks to show landed on another engine."""
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(es, "RECIPES", tmp_path / "recipes")
    previous = tmp_path / "recipes" / "qwen27b-nvfp4.yaml"
    monkeypatch.setattr(es, "resident_recipe", lambda: previous)
    monkeypatch.setattr(
        es.sys, "argv", ["engine_switch.py", "to-tensorfold", str(tmp_path / "new.yaml")]
    )
    made: list[str] = []

    def switch_to(rec, recipe_path, ready_timeout, *, move_clients):
        made.append(f"to_tensorfold:{recipe_path.name}")
        if recipe_path.name == "new.yaml" or not previous_restores:
            raise es.SwitchFailed("tensorfold exited during startup")

    monkeypatch.setattr(es, "to_tensorfold", switch_to)
    monkeypatch.setattr(es, "to_ollama", lambda rec: made.append("to_ollama"))

    assert es.main() == 2
    (record,) = tmp_path.glob("*.jsonl")
    lines = [json.loads(line) for line in record.read_text().splitlines()]
    assert made == calls
    assert [line["step"] for line in lines] == steps
    assert lines[0]["recipe"] == "qwen27b-nvfp4.yaml"
    assert recorded.commands == commands


def test_a_restoration_that_fails_is_reported_loudly(monkeypatch, tmp_path, recorded):
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(
        es.sys, "argv", ["engine_switch.py", "to-tensorfold", str(tmp_path / "r.yaml")]
    )
    monkeypatch.setattr(
        es, "to_tensorfold", lambda *a, **k: (_ for _ in ()).throw(es.SwitchFailed("no"))
    )
    monkeypatch.setattr(
        es, "to_ollama", lambda rec: (_ for _ in ()).throw(es.SwitchFailed("still held"))
    )

    assert es.main() == 3
    (record,) = tmp_path.glob("*.jsonl")
    assert [json.loads(line)["step"] for line in record.read_text().splitlines()] == [
        "failed",
        "RESTORATION_FAILED",
    ]
    assert recorded.commands == []  # no engine is known to serve: nothing true to record


# --- the deploy record (#2284) ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "direction"),
    [(["to-tensorfold", "r.yaml"], "to_tensorfold"), (["to-ollama"], "to_ollama")],
    ids=["to-tensorfold", "to-ollama"],
)
@pytest.mark.parametrize(("ok", "code"), [(True, 0), (False, 4)], ids=["recorded", "unrecorded"])
def test_a_completed_switch_records_the_deploy_it_leaves(
    monkeypatch, tmp_path, recorded, argv, direction, ok, code
):
    """Entered at ``main``, as bootstrap and the operator run it. Bug caught: a switch that moves
    the engine and every client and leaves the rebuild's record describing the engine it stopped
    (dep_18acaffab259 said Ollama while TensorFold served); or a record that could not be written
    read as a clean switch."""
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(es.sys, "argv", ["engine_switch.py", *argv])
    monkeypatch.setattr(es, "box_work", lambda: [])
    monkeypatch.setattr(es, direction, lambda *a, **k: None)
    recorded.ok = ok

    assert es.main() == code
    assert recorded.commands == [argv[0]]
    (record,) = tmp_path.glob("*.jsonl")
    assert [json.loads(line)["step"] for line in record.read_text().splitlines()] == [
        "deploy_recorded" if ok else "deploy_record_failed",
        "done",
    ]


def _labelled(label: str):
    return lambda *cmd, check=True, timeout=120: subprocess.CompletedProcess(
        cmd, 0, label + "\n", ""
    )


@pytest.mark.parametrize(
    ("label", "revision"), [("e899a6c4", "e899a6c4"), ("<no value>", "")], ids=["label", "none"]
)
def test_the_record_carries_the_deploys_own_revision_and_names_the_switch(
    monkeypatch, rec, label, revision
):
    """Bug caught: the record stamped with the checkout's hash, which a switch did not build; a
    runtime image without the label recorded with the revision ``<no value>``; or the record not
    saying a switch wrote it."""
    asked = []

    def recorder(cmd, **kw):
        asked.append((cmd[1], kw["env"]["SOURCE_HASH"], kw["cwd"]))
        return subprocess.CompletedProcess(cmd, 0, "deploy record dep_x: 25 services\n", "")

    monkeypatch.setattr(es, "run", _labelled(label))
    monkeypatch.setattr(es.subprocess, "run", recorder)

    assert _RECORD_DEPLOY(rec, "to-tensorfold") is True
    assert asked == [("engine_switch.py to-tensorfold", revision, es.MAIN)]
    assert _steps(rec) == ["deploy_recorded"]


def _refused(cmd, **kw):
    return subprocess.CompletedProcess(cmd, 1, "", "record_deploy: refused: no services")


def _absent(cmd, **kw):
    raise FileNotFoundError("record_deploy.sh")


@pytest.mark.parametrize(
    ("recorder", "said"),
    [(_refused, "refused: no services"), (_absent, "record_deploy.sh")],
    ids=["refused", "absent"],
)
def test_a_record_that_fails_is_a_step_never_an_exception(monkeypatch, rec, recorder, said):
    """Bug caught: the recorder's failure raised out of a switch that had completed, so the
    caller restored Ollama over a working TensorFold; or it was swallowed with nothing written."""
    monkeypatch.setattr(es, "run", _labelled("e899a6c4"))
    monkeypatch.setattr(es.subprocess, "run", recorder)

    assert _RECORD_DEPLOY(rec, "to-ollama") is False
    (line,) = [json.loads(x) for x in rec.path.read_text().splitlines()]
    assert line["step"] == "deploy_record_failed"
    assert said in line["error"]


# --- the clients (§5.6 step 7, the owner's ruling of 2026-10-13) ----------------------------------

_CLIENTS = ["bob", "data", "eve", "max", "nat", "neo", "runtime-api"]
_DEPLOY_FILES = "docker-compose.yml:docker-compose.ollama.yml"


class _Deploy:
    """The deploy, as compose answers for it: each running model client on an engine, one service
    that calls no model, and every ``up`` the switch sends, with the files it named."""

    def __init__(self, engine: str):
        self.engines = dict.fromkeys(_CLIENTS, engine)
        self.ups: list[tuple[str | None, list[str]]] = []
        self.probes: list[list[str]] = []
        self.probe_says = None

    def compose(self, *args, timeout=600, files=None):
        done = lambda out="": subprocess.CompletedProcess(args, 0, out, "")  # noqa: E731
        if args[0] == "config":
            services = {
                s: {"environment": {"SQUADOPS__LLM__PROVIDER": e}} for s, e in self.engines.items()
            }
            return done(json.dumps({"services": services | {"postgres": {"environment": {}}}}))
        if args[0] == "ps":
            return done("\n".join([*self.engines, "postgres"]))
        if args[0] == "up":
            names = [a for a in args[1:] if not a.startswith("-")]
            self.ups.append((files, names))
            for name in names:
                self.engines[name] = "tensorfold" if files.endswith(es.TF_OVERLAY) else "ollama"
            return done()
        raise AssertionError(f"unexpected compose {args}")

    def exec_probe(self, cmd, **kw):
        assert cmd[:4] == ["docker", "exec", "-i", es.PROBE_AGENT], cmd
        assert kw["input"] == es.CLIENT_PROBE
        self.probes.append(cmd)
        said = f"{self.engines['max']} 5" if self.probe_says is None else self.probe_says
        return subprocess.CompletedProcess(cmd, 0, said, "")


@pytest.fixture
def deploy(monkeypatch, tmp_path):
    """A deploy whose clients are all on ``engine`` and whose ``.env`` says so. The main checkout is
    a scratch directory: the switch writes the deploy's ``.env``, and a test must never write the
    real one."""

    def at(engine: str) -> _Deploy:
        d = _Deploy(engine)
        files = _DEPLOY_FILES + (f":{es.TF_OVERLAY}" if engine == "tensorfold" else "")
        env = tmp_path / ".env"
        env.write_text(f"POSTGRES_PASSWORD=kept\nCOMPOSE_FILE={files}\nCOMPOSE_PROFILES=gpu\n")
        env.chmod(0o600)
        monkeypatch.setattr(es, "MAIN", tmp_path)
        monkeypatch.setattr(es, "compose", d.compose)
        monkeypatch.setattr(es, "client_engine", lambda service: d.engines.get(service))
        monkeypatch.setattr(es.subprocess, "run", d.exec_probe)
        return d

    return at


def test_the_clients_move_together_and_answer_through_the_deployed_adapter(deploy, rec):
    """Bugs caught: a client left on Ollama while the engine is TensorFold (calls to a stopped
    engine), the overlay named without the deploy's own files (the clients lose its other
    settings), a service that calls no model recreated, and a switch that reports the clients moved
    without one generation through the adapter they now run."""
    d = deploy("ollama")

    es.switch_clients(rec, "tensorfold", "qwen3.8-27b-tf-nvfp4")

    assert d.ups == [(f"{_DEPLOY_FILES}:{es.TF_OVERLAY}", _CLIENTS)]
    assert set(d.engines.values()) == {"tensorfold"}
    assert d.probes[0][-1] == "qwen3.8-27b-tf-nvfp4"
    assert _steps(rec) == ["clients_switched", "deploy_engine", "clients_healthy"]


@pytest.mark.parametrize(
    "said",
    ["ollama 5", "tensorfold 0", ""],
    ids=["answered by the other engine", "an empty reply", "no answer"],
)
def test_a_client_generation_that_did_not_come_from_the_engine_fails_the_switch(deploy, rec, said):
    d = deploy("ollama")
    d.probe_says = said
    with pytest.raises(es.SwitchFailed, match="clients' generation on tensorfold"):
        es.switch_clients(rec, "tensorfold", "qwen3.8-27b-tf-nvfp4")


@pytest.mark.parametrize(
    ("clients_on", "ups"),
    [("tensorfold", [(_DEPLOY_FILES, _CLIENTS)]), ("ollama", [])],
    ids=["after the clients moved", "a switch that failed before they moved"],
)
def test_restoration_moves_the_clients_back_only_when_they_moved(
    deploy, rec, monkeypatch, clients_on, ups
):
    """Bug caught: a restoration that leaves the squad calling a stopped TensorFold; or one that
    restarts every agent after a switch that never touched them."""
    d = deploy(clients_on)
    for step in ("stop_ollama", "stop_tensorfold", "start_ollama"):
        monkeypatch.setattr(es, step, lambda rec: None)
    monkeypatch.setattr(es, "wait_released", lambda rec, step: None)

    es.to_ollama(rec)

    assert d.ups == ups
    assert set(d.engines.values()) == {"ollama"}


def test_an_asked_for_switch_back_refuses_a_busy_box(monkeypatch, tmp_path):
    """Recreating the clients restarts the runtime API, which runs every cycle. Bug caught: a
    switch back that kills a running cycle. A restoration after a failed switch is not asked
    for and holds the box already, so it is not refused."""
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(es.sys, "argv", ["engine_switch.py", "to-ollama"])
    monkeypatch.setattr(es, "box_work", lambda: ["run run_1 is running"])
    monkeypatch.setattr(es, "to_ollama", lambda rec: pytest.fail("switched with work on the box"))

    assert es.main() == 2
    (record,) = tmp_path.glob("*.jsonl")
    assert "run run_1 is running" in json.loads(record.read_text().splitlines()[-1])["error"]


def test_tensorfold_joins_the_squads_network_under_the_name_the_clients_call(monkeypatch):
    """Bug caught: TensorFold published on the host's loopback only, which no container reaches."""
    cmd = es.serve_command(RECIPE, "squad-ops_squadnet")
    assert cmd[cmd.index("--network") : cmd.index("--network") + 4] == [
        "--network",
        "squad-ops_squadnet",
        "--network-alias",
        "tensorfold",
    ]
    assert cmd.index("--network") < cmd.index(RECIPE["image"])

    networks = {"squad-ops_squadnet": {}, "bridge": {}}
    monkeypatch.setattr(
        es, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(networks), "")
    )
    assert es.squad_network() == "squad-ops_squadnet"
    networks.pop("squad-ops_squadnet")
    with pytest.raises(es.SwitchFailed, match="network is unknown"):
        es.squad_network()


def test_the_clients_move_only_after_the_engine_is_verified(monkeypatch, rec, tmp_path):
    """§5.6's order. Bug caught: clients moved to a TensorFold that never answered, or not moved at
    all, so the squad keeps calling a stopped Ollama."""
    order = []
    recipe = tmp_path / "r.yaml"
    recipe.write_text(yaml.safe_dump(RECIPE))
    monkeypatch.setattr(es, "load_recipe", lambda path: RECIPE)
    monkeypatch.setattr(es, "box_work", lambda: [])
    for step in ("stop_ollama", "stop_tensorfold"):
        monkeypatch.setattr(es, step, lambda rec, step=step: order.append(step))
    monkeypatch.setattr(es, "wait_released", lambda rec, step: order.append("wait_released"))
    monkeypatch.setattr(es, "start_tensorfold", lambda rec, r, t: order.append("start_tensorfold"))
    monkeypatch.setattr(es, "verify_tensorfold", lambda rec, r: order.append("verify_tensorfold"))
    monkeypatch.setattr(
        es, "switch_clients", lambda rec, engine, model: order.append(("clients", engine, model))
    )

    es.to_tensorfold(rec, recipe, 60, move_clients=True)

    assert order[-2:] == ["verify_tensorfold", ("clients", "tensorfold", RECIPE["served_id"])]


@pytest.mark.parametrize(
    ("start", "engine", "files"),
    [
        ("ollama", "tensorfold", f"{_DEPLOY_FILES}:{es.TF_OVERLAY}"),
        ("tensorfold", "ollama", _DEPLOY_FILES),
    ],
    ids=["to TensorFold", "back to Ollama"],
)
def test_a_switch_records_the_engine_in_the_deploys_env(
    deploy, rec, tmp_path, start, engine, files
):
    """Bugs caught: a rebuild after the cutover recreating every client on a stopped Ollama, because
    the deploy's .env still named Ollama's files; or a rollback that left the overlay there, so the
    next rebuild moved the clients to a stopped TensorFold. Also: the rewrite dropping the file's
    other lines (its credentials) or widening its owner-only mode."""
    deploy(start)

    es.switch_clients(rec, engine, "a-model")

    env = tmp_path / ".env"
    assert env.read_text().splitlines() == [
        "POSTGRES_PASSWORD=kept",
        f"COMPOSE_FILE={files}",
        "COMPOSE_PROFILES=gpu",
    ]
    assert env.stat().st_mode & 0o777 == 0o600
    assert es.deploy_engine() == engine
    assert _steps(rec)[-2:] == ["deploy_engine", "clients_healthy"]


def test_a_switch_back_moves_the_clients_when_the_deploy_records_tensorfold(
    deploy, rec, monkeypatch
):
    """Bug caught: a rollback that read only the containers, found them on Ollama (an interrupted
    switch had recreated them) and left the .env on TensorFold, so the next rebuild undid it."""
    d = deploy("tensorfold")
    d.engines = dict.fromkeys(d.engines, "ollama")
    for step in ("stop_ollama", "stop_tensorfold", "start_ollama"):
        monkeypatch.setattr(es, step, lambda rec: None)
    monkeypatch.setattr(es, "wait_released", lambda rec, step: None)

    es.to_ollama(rec)

    assert es.deploy_engine() == "ollama"
    assert d.ups == [(_DEPLOY_FILES, _CLIENTS)]


def test_a_switch_back_with_ollama_already_serving_releases_it_first(deploy, rec, monkeypatch):
    """Bug caught: ``to-ollama`` asked for while Ollama was serving. Only TensorFold was stopped,
    so the release check counted Ollama's own process and failed after 180 s (G3's rolls stage,
    2026-10-13). Both engines are stopped before the check, as ``to_tensorfold`` does."""
    deploy("ollama")
    calls: list[str] = []
    for step in ("stop_ollama", "stop_tensorfold", "start_ollama"):
        monkeypatch.setattr(es, step, lambda rec, step=step: calls.append(step))
    monkeypatch.setattr(es, "wait_released", lambda rec, step: calls.append("wait_released"))

    es.to_ollama(rec)

    assert calls == ["stop_ollama", "stop_tensorfold", "wait_released", "start_ollama"]


# --- the watchdog's restoration and the host's lock (#2288) ---------------------------------------


def _main(monkeypatch, tmp_path, *argv) -> tuple[int, list[str]]:
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(es.sys, "argv", ["engine_switch.py", *argv])
    code = es.main()
    (record,) = tmp_path.glob("*.jsonl")
    return code, [json.loads(line)["step"] for line in record.read_text().splitlines()]


@pytest.fixture
def killed(monkeypatch, tmp_path):
    """The host after the watchdog's kill, entered at ``main`` as the watchdog runs ``restore``:
    the TensorFold container stopped, the deploy on TensorFold, its memory given back. A test
    changes what it needs and reads what was done from ``did``."""
    box = SimpleNamespace(did=[], running={}, engine="tensorfold", gpu=[], fails=None)
    monkeypatch.setattr(es, "container_running", lambda name: box.running.get(name, False))
    monkeypatch.setattr(es, "deploy_engine", lambda: box.engine)
    monkeypatch.setattr(es, "gpu_compute_processes", lambda: box.gpu)
    monkeypatch.setattr(es, "mem_available", lambda: es.FLOOR_BEFORE_LOAD)
    for name in ("to_ollama", "stop_ollama", "switch_clients", "box_work"):
        monkeypatch.setattr(
            es, name, lambda *a, name=name: pytest.fail(f"a restoration ran {name}")
        )

    def docker(*cmd, **kw):
        box.did.append(" ".join(cmd[:2]))
        return es.subprocess.CompletedProcess(cmd, 0, "the engine's last lines", "")

    monkeypatch.setattr(es, "run", docker)

    def step(name):
        def ran(rec, recipe, *args):
            box.did.append(f"{name} {recipe['name']}")
            if box.fails and box.fails[0] == name:
                raise box.fails[1]

        return ran

    monkeypatch.setattr(es, "start_tensorfold", step("start"))
    monkeypatch.setattr(es, "verify_tensorfold", step("verify"))
    box.recipe = tmp_path / "recipe.yaml"
    box.recipe.write_text(es.yaml.safe_dump(RECIPE))
    return box


_REMOVED = ["docker inspect", "docker logs", "docker rm"]
_REAL_START = es.start_tensorfold


@pytest.mark.parametrize("slow", ["gpu_compute_processes", "squad_network", "docker start"])
def test_one_bound_covers_every_step_from_the_memory_wait_to_the_first_answer(
    monkeypatch, tmp_path, recorded, killed, slow
):
    """Bug caught: each command's own 120 s timeout added to the wait and the load, so the engine
    comes back after the 15 minutes a cycle's call waits for it (§9zb)."""
    monkeypatch.setattr(es, "RESTORE_SECONDS", 0.2)
    monkeypatch.setattr(es, "start_tensorfold", _REAL_START)
    monkeypatch.setattr(es, "squad_network", lambda: "squad")
    docker = es.run

    def hang(*a, **kw):
        es.time.sleep(5)

    if slow == "docker start":
        monkeypatch.setattr(
            es, "run", lambda *c, **kw: hang() if c[:2] == ("docker", "start") else docker(*c, **kw)
        )
    else:
        monkeypatch.setattr(es, slow, hang)

    began = es.time.monotonic()
    code, steps = _main(monkeypatch, tmp_path, "restore", str(killed.recipe))

    assert es.time.monotonic() - began < 2
    assert (code, killed.did[-3:]) == (3, _REMOVED)
    assert steps[-2:] == ["failed", "RESTORATION_FAILED"]


def test_a_container_the_daemon_finishes_creating_after_the_deadline_is_still_removed(
    monkeypatch, tmp_path, recorded, killed
):
    """Bug caught: the deadline cuts the client off, the one removal finds no container yet, and the
    daemon then finishes the request, leaving one behind under `--restart unless-stopped` (rule 5).
    """
    monkeypatch.setattr(es, "RESTORE_SECONDS", 0.2)
    monkeypatch.setattr(es, "start_tensorfold", _REAL_START)
    monkeypatch.setattr(es, "squad_network", lambda: "squad")
    # The daemon: the container appears 0.4s after it is asked for, whoever is still waiting.
    daemon = SimpleNamespace(appears=None, removed=False, asked=[])

    def exists():
        return (
            daemon.appears is not None
            and es.time.monotonic() >= daemon.appears
            and not daemon.removed
        )

    def docker(*cmd, **kw):
        daemon.asked.append(cmd[1])
        if cmd[1] in ("run", "create"):
            daemon.appears = es.time.monotonic() + 0.4
            es.time.sleep(0.4)
        there = exists()
        if cmd[1] == "rm" and there:
            daemon.removed = True
        return es.subprocess.CompletedProcess(cmd, 0 if there else 1, "", "")

    monkeypatch.setattr(es, "run", docker)

    code, _ = _main(monkeypatch, tmp_path, "restore", str(killed.recipe))
    es.time.sleep(0.5)  # anything the daemon still owed has arrived by now

    assert code == 3
    assert not exists()
    assert "start" not in daemon.asked and "run" not in daemon.asked


def test_restore_starts_the_recipe_that_was_serving_and_checks_it(
    monkeypatch, tmp_path, recorded, killed
):
    """Bug caught: a TensorFold the watchdog killed left stopped, so every cycle fails until someone
    notices; or brought back by moving the squad to Ollama, recreating its clients, or waiting for
    work on the box whose engine is gone."""
    code, steps = _main(monkeypatch, tmp_path, "restore", str(killed.recipe))

    name = RECIPE["name"]
    assert (code, killed.did) == (0, [*_REMOVED, f"start {name}", f"verify {name}"])
    assert recorded.commands == ["restore"]
    assert steps == [
        "tensorfold_stopped",
        "released_for_tensorfold",
        "restored",
        "deploy_recorded",
        "done",
    ]


@pytest.mark.parametrize(
    ("tensorfold", "ollama", "engine", "starts"),
    [
        (True, False, "tensorfold", False),  # someone switched it back since the kill
        (False, True, "ollama", False),  # someone moved the deploy to Ollama
        (False, True, "tensorfold", True),  # Ollama up, the clients still on TensorFold
    ],
    ids=["tensorfold runs again", "deploy on ollama", "ollama up, clients on tensorfold"],
)
def test_restore_leaves_an_engine_someone_else_started(
    monkeypatch, tmp_path, killed, tensorfold, ollama, engine, starts
):
    killed.running = {es.TF_CONTAINER: tensorfold, "squadops-ollama": ollama}
    killed.engine = engine

    code, steps = _main(monkeypatch, tmp_path, "restore", str(killed.recipe))

    assert code == 0
    assert bool(killed.did) is starts
    assert ("nothing_to_restore" in steps) is not starts


@pytest.mark.parametrize(("made", "code"), [(True, 0), (False, 4)], ids=["recorded", "not"])
def test_a_restoration_marks_its_deploy_unrecorded_until_a_record_is_made(
    monkeypatch, tmp_path, recorded, killed, made, code
):
    """Bug caught (#3910): an engine brought back whose record was never written, with nothing on
    the box to say so once the run is over. ``record_deploy.sh`` removes the mark, and the recorder
    is faked here, so the mark is there either way."""
    recorded.ok = made

    got, _ = _main(monkeypatch, tmp_path, "restore", str(killed.recipe))

    assert got == code
    assert (tmp_path / es.UNRECORDED_DEPLOY).is_file()


def test_memory_that_does_not_come_back_starts_nothing(monkeypatch, tmp_path, recorded, killed):
    """Bug caught: a load into memory that another process still holds, or a failure the watchdog
    cannot tell from a failed start."""
    killed.gpu = ["4242, python"]
    monkeypatch.setattr(es, "RELEASE_AFTER_KILL_SECONDS", -1)

    code, steps = _main(monkeypatch, tmp_path, "restore", str(killed.recipe))

    assert (code, killed.did) == (es.NOT_RELEASED, _REMOVED)
    assert (steps, recorded.commands) == (
        ["tensorfold_stopped", "failed", "RESTORATION_FAILED"],
        [],
    )


@pytest.mark.parametrize(
    ("at", "error"),
    [
        ("start", es.SwitchFailed("TensorFold exited while loading")),
        ("verify", es.SwitchFailed("tensorfold generation empty")),
    ],
)
def test_a_start_or_a_check_that_fails_leaves_no_container(
    monkeypatch, tmp_path, recorded, killed, at, error
):
    """Bug caught: the container that failed its start left in place, where Docker restarts it
    again and again, or a second attempt, or Ollama started in its place (the fixture fails the
    test if it is)."""
    killed.fails = (at, error)

    code, steps = _main(monkeypatch, tmp_path, "restore", str(killed.recipe))

    assert code == 3
    assert killed.did[-4:] == [f"{at} {RECIPE['name']}", *_REMOVED]
    assert [d for d in killed.did if d.startswith("start")] == [f"start {RECIPE['name']}"]
    assert (steps[-2:], recorded.commands) == (["failed", "RESTORATION_FAILED"], [])
    (log,) = tmp_path.glob("*.failed-start.tensorfold.log")
    assert log.read_text() == "the engine's last lines"


def test_a_recipe_that_cannot_be_loaded_still_removes_the_killed_container(
    monkeypatch, tmp_path, killed
):
    code, steps = _main(monkeypatch, tmp_path, "restore", str(tmp_path / "gone.yaml"))

    assert (code, killed.did) == (3, _REMOVED)
    assert steps == ["tensorfold_stopped", "failed", "RESTORATION_FAILED"]


@pytest.mark.parametrize(
    "argv", [["restore", "r.yaml"], ["to-ollama"], ["to-tensorfold", "r.yaml"]]
)
def test_a_switch_waits_for_the_one_in_progress_and_touches_nothing_past_the_wait(
    monkeypatch, tmp_path, argv
):
    """Bug caught: the watchdog's restoration running beside a switch's own, two processes
    stopping and starting the same engines and recreating the same clients."""
    monkeypatch.setattr(es, "LOCK_WAIT_SECONDS", 0)
    for step in ("to_ollama", "to_tensorfold", "restore", "box_work"):
        monkeypatch.setattr(es, step, lambda *a, step=step: pytest.fail(f"{step} ran unlocked"))
    es.LOCK.parent.mkdir(parents=True, exist_ok=True)
    with es.LOCK.open("a") as held:
        es.fcntl.flock(held, es.fcntl.LOCK_EX)
        code, steps = _main(monkeypatch, tmp_path, *argv)

    assert (code, steps) == (5, ["busy"])


@pytest.mark.parametrize(
    ("lease", "held"),
    [
        (
            "operator (ada) until 10:30:00Z",
            ["the operator (ada) until 10:30:00Z holds the box's lease"],
        ),
        (
            "deploy (svc), until it is given back,",
            ["the deploy (svc), until it is given back, holds the box's lease"],
        ),
        ("", []),
    ],
    ids=["the operator holds the box", "a deploy holds it", "the squad holds it"],
)
def test_the_switch_reads_a_held_lease_as_work_on_the_box(monkeypatch, lease, held):
    """SIP-0109 §24dw (#2287). Bug caught: a switch moving the engine an operator's lease holds
    the box for, mid-session, because only runs and campaigns were read."""
    answers = {"cycle_runs": "0", "campaigns": "0", "box_lease": lease, "memory_replays": "0"}

    def psql(sql):
        if "to_regclass" in sql:
            return "t"
        return next(v for table, v in answers.items() if f"from {table}" in sql)

    monkeypatch.setattr(es, "psql", psql)

    assert es.box_work() == held


@pytest.mark.parametrize(
    ("table", "running", "held"),
    [
        ("t", "2", ["2 replay(s) running"]),
        ("t", "0", []),
        ("f", None, []),
    ],
    ids=["replays are running", "none is", "the database predates the replay store"],
)
def test_the_switch_reads_a_running_replay_as_work_on_the_box(monkeypatch, table, running, held):
    """SIP-0110 §5av (#3205). Bugs caught: a switch stopping the engine under a replay the
    runtime is running, which belongs to no run and no campaign, so nothing else reads it; and
    a database migrated before the replay store failing every switch on a table it lacks."""
    answers = {"cycle_runs": "0", "campaigns": "0", "box_lease": ""}

    def psql(sql):
        if "to_regclass('public.memory_replays')" in sql:
            return table
        if "from memory_replays where state = 'running'" in sql:
            assert running is not None, "the count was asked of a table the database lacks"
            return running
        return next(v for name, v in answers.items() if f"from {name}" in sql)

    monkeypatch.setattr(es, "psql", psql)

    assert es.box_work() == held


def test_a_switch_refused_for_a_held_box_stops_nothing_and_restores_nothing(
    monkeypatch, tmp_path, recorded
):
    """2026-11-30, entered at ``main``: the box check refused the switch (a Campaign was open)
    before anything stopped, and the failure path restored Ollama all the same, stopping the
    TensorFold that served. Bug caught: a refusal that changed nothing changing the engine."""
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(
        es.sys, "argv", ["engine_switch.py", "to-tensorfold", str(tmp_path / "r.yaml")]
    )
    monkeypatch.setattr(es, "load_recipe", lambda path: RECIPE)
    monkeypatch.setattr(es, "box_work", lambda: ["1 campaign(s) open"])
    for step in ("stop_ollama", "stop_tensorfold", "to_ollama", "start_tensorfold"):
        monkeypatch.setattr(es, step, lambda *a, _s=step, **k: pytest.fail(f"{_s} ran"))

    assert es.main() == 2

    (record,) = tmp_path.glob("*.jsonl")
    lines = [json.loads(line) for line in record.read_text().splitlines()]
    assert [line["step"] for line in lines] == ["refused"]
    assert "the box is not free: 1 campaign(s) open" in lines[0]["error"]
    assert recorded.commands == []


@pytest.mark.parametrize(
    "content, said",
    [
        (None, "No such file"),
        ("name: half\n", "lacks served_id"),
        ("name: [unclosed\n", "recipe"),
    ],
)
def test_a_recipe_the_switch_cannot_read_stops_nothing_and_restores_nothing(
    monkeypatch, tmp_path, recorded, content, said
):
    """2026-12-01, entered at ``main``: a recipe path missing from a stale checkout failed the switch
    with TensorFold serving, and the failure path stopped that engine and started it again. Bug
    caught: an unreadable or partial recipe changing the engine instead of being refused."""
    path = tmp_path / "r.yaml"
    if content is not None:
        path.write_text(content)
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(es.sys, "argv", ["engine_switch.py", "to-tensorfold", str(path)])
    monkeypatch.setattr(es, "resident_recipe", lambda: es.RECIPES / "serving.yaml")
    monkeypatch.setattr(es, "box_work", lambda: [])
    for step in ("stop_ollama", "stop_tensorfold", "to_ollama", "start_tensorfold"):
        monkeypatch.setattr(es, step, lambda *a, _s=step, **k: pytest.fail(f"{_s} ran"))

    assert es.main() == 2

    (record,) = tmp_path.glob("*.jsonl")
    lines = [json.loads(line) for line in record.read_text().splitlines()]
    assert [line["step"] for line in lines] == ["resident", "refused"]
    assert said in lines[1]["error"]
    assert recorded.commands == []


def test_a_measure_only_switch_serves_and_verifies_the_candidate_and_leaves_the_clients(
    monkeypatch, tmp_path, recorded
):
    """2.10 Phase 0, Flash Next's screening: the adapter refuses an unfrozen candidate's served id, so
    step 7 would fail the switch for that alone and restore production. Bugs caught: the clients
    moved to a served id no client can call; the candidate never verified, so the measurement reads
    an engine nobody checked; or the deploy record not saying the clients weren't moved."""
    order = []
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(
        es.sys,
        "argv",
        ["engine_switch.py", "to-tensorfold", str(tmp_path / "r.yaml"), "--measure-only"],
    )
    monkeypatch.setattr(es, "load_recipe", lambda path: RECIPE)
    monkeypatch.setattr(es, "box_work", lambda: [])
    for step in ("stop_ollama", "stop_tensorfold"):
        monkeypatch.setattr(es, step, lambda rec, step=step: order.append(step))
    monkeypatch.setattr(es, "wait_released", lambda rec, step: order.append("wait_released"))
    monkeypatch.setattr(es, "start_tensorfold", lambda rec, r, t: order.append("start_tensorfold"))
    monkeypatch.setattr(es, "verify_tensorfold", lambda rec, r: order.append("verify_tensorfold"))
    monkeypatch.setattr(es, "switch_clients", lambda *a: pytest.fail("the clients were moved"))

    assert es.main() == 0

    assert order[-2:] == ["start_tensorfold", "verify_tensorfold"]
    (record,) = tmp_path.glob("*.jsonl")
    steps = [json.loads(line) for line in record.read_text().splitlines()]
    held = next(s for s in steps if s["step"] == "clients_held")
    assert held["served_id"] == RECIPE["served_id"]
    assert recorded.commands == ["to-tensorfold --measure-only"]


def test_a_failed_measure_only_switch_restores_what_served_clients_and_all(monkeypatch, tmp_path):
    """Bug caught: a candidate's failed serve restoring production without its clients, which a
    measure-only switch never moved but whose engine it stopped."""
    calls = []
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(
        es.sys,
        "argv",
        ["engine_switch.py", "to-tensorfold", str(tmp_path / "cand.yaml"), "--measure-only"],
    )
    monkeypatch.setattr(es, "resident_recipe", lambda: es.RECIPES / "serving.yaml")

    def fake(rec, path, timeout, *, move_clients):
        calls.append((path.name, move_clients))
        if path.name == "cand.yaml":
            raise es.SwitchFailed("never answered")

    monkeypatch.setattr(es, "to_tensorfold", fake)

    assert es.main() == 2
    assert calls == [("cand.yaml", False), ("serving.yaml", True)]


_REFUSAL = "tensorfold: --mtp-drafts: this CUDA family's drafts are not tunable"
_RESTARTED = "tensorfold exited during startup and Docker restarted it"


def _docker(inspect: str, logs: str = "", inspect_rc: int = 0):
    """A ``run`` that answers the container's inspect and log reads, and records every command."""
    seen: list[tuple[str, ...]] = []

    def run(*cmd, check=True, timeout=120):
        seen.append(cmd)
        if cmd[:2] == ("docker", "inspect"):
            return subprocess.CompletedProcess(cmd, inspect_rc, inspect, "")
        if cmd[:2] == ("docker", "logs"):
            return subprocess.CompletedProcess(cmd, 0, "", logs)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    run.seen = seen
    return run


@pytest.mark.parametrize(
    "inspect, inspect_rc, logs, said",
    [
        # Docker's own reading of a restart loop between attempts: running and restarting.
        ("true true 7\n", 0, f"{_REFUSAL}\n", f"{_RESTARTED} (7 restarts): {_REFUSAL}"),
        # Caught while an attempt runs: only the count says it has already exited once.
        ("true false 1\n", 0, f"{_REFUSAL}\n", f"{_RESTARTED} (1 restarts): {_REFUSAL}"),
        ("false false 0\n", 0, "Killed\n", "tensorfold exited during startup: Killed"),
        ("", 1, "", "tensorfold exited during startup (its log is empty)"),
    ],
)
def test_a_container_that_exited_or_restart_loops_is_a_failed_start_with_its_reason(
    monkeypatch, inspect, inspect_rc, logs, said
):
    """#3405 (2026-12-02): the engine refused a recipe's flag and exited at once, Docker restarted
    it in a loop, and a loop reads as running. Bug caught: the ready wait running out its whole
    timeout on an engine that can never answer, and a failure that doesn't say why."""
    monkeypatch.setattr(es, "run", _docker(inspect, logs, inspect_rc))

    assert es.startup_failure(es.TF_CONTAINER) == said


def test_a_container_still_loading_is_not_a_failed_start(monkeypatch):
    """Bug caught: a 4-minute model load read as a failure, or its log read on every poll."""
    run = _docker("true false 0\n")
    monkeypatch.setattr(es, "run", run)

    assert es.startup_failure(es.TF_CONTAINER) is None
    assert [cmd[:2] for cmd in run.seen] == [("docker", "inspect")]


def test_a_refused_command_line_fails_the_switch_at_its_first_poll(monkeypatch, tmp_path):
    """#3405, entered at ``main``: 40 minutes of an exclusive window went to waiting on an engine
    that had refused its command line in under a second. Bug caught: the switch sleeping through
    its ready timeout, and its record not carrying the engine's own message."""
    sleeps = []
    restored = []
    monkeypatch.setattr(es, "RECORDS", tmp_path)
    monkeypatch.setattr(
        es.sys,
        "argv",
        ["engine_switch.py", "to-tensorfold", str(tmp_path / "cand.yaml"), "--measure-only"],
    )
    monkeypatch.setattr(es, "load_recipe", lambda path: RECIPE)
    monkeypatch.setattr(es, "box_work", lambda: [])
    for step in ("stop_ollama", "stop_tensorfold", "wait_released"):
        monkeypatch.setattr(es, step, lambda *a, **k: None)
    monkeypatch.setattr(es, "squad_network", lambda: "squadnet")
    monkeypatch.setattr(es, "run", _docker("true true 2\n", f"{_REFUSAL}\n"))
    monkeypatch.setattr(es, "tf_get", lambda path, **kw: pytest.fail("the engine was polled"))
    monkeypatch.setattr(es.time, "sleep", sleeps.append)
    monkeypatch.setattr(
        es, "restore_after_failed_switch", lambda *a: restored.append(a[1].name) or 2
    )

    assert es.main() == 2

    (record,) = tmp_path.glob("*.jsonl")
    failed = [
        step
        for line in record.read_text().splitlines()
        if (step := json.loads(line))["step"] == "failed"
    ]
    assert [f["error"] for f in failed] == [f"{_RESTARTED} (2 restarts): {_REFUSAL}"]
    assert sleeps == []
    assert restored == ["cand.yaml"]
