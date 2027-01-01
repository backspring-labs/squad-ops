"""The test copy's decisions (``scripts/dev/test_copy.py``, SIP-0120, #3912).

What it runs is proven on a clean machine, by its own workflow. What is held here is what it decides
from what it sees: that it never starts on a machine that holds a SquadOps, and that a try passes only
on what its level asks.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import pytest

from adapters.llm.ollama import OllamaAdapter
from squadops.campaigns.box import box_quietness
from squadops.campaigns.box_reading import read_engines

pytestmark = [pytest.mark.domain_orchestration]

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def copy():
    spec = importlib.util.spec_from_file_location("test_copy", REPO / "scripts/dev/test_copy.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# -- it never starts beside a SquadOps ------------------------------------------------------------


@pytest.mark.parametrize(
    ("files", "containers", "why"),
    [
        ([".env"], [], ".env"),
        (["secrets/db_password.txt"], [], "secrets/db_password.txt"),
        ([], ["somebody-elses", "squadops-postgres"], "squadops-postgres"),
    ],
)
def test_a_machine_that_holds_a_squadops_is_refused_before_anything_runs(
    copy, tmp_path, monkeypatch, capsys, files, containers, why
):
    """Bug caught: the script run on the deploy's host, where it would write a new .env over the
    deploy's and recreate its containers. A stopped deploy counts: its files are still there."""
    for name in files:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("kept")
    monkeypatch.setattr(copy, "REPO", tmp_path)
    monkeypatch.setattr(copy.platform, "system", lambda: "Linux")
    monkeypatch.setattr(copy, "container_names", lambda: containers)

    def nothing(*args, **kwargs):
        raise AssertionError(f"it ran {args}")

    monkeypatch.setattr(copy.subprocess, "run", nothing)

    assert copy.main([]) == 2
    assert why in capsys.readouterr().err
    assert all((tmp_path / name).read_text() == "kept" for name in files)


def test_a_clean_machine_holds_no_squadops(copy, tmp_path):
    assert copy.present_squadops(tmp_path, ["buildx_buildkit_default", "my-squadops-notes"]) == []


# -- its settings ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "made",
    [None, "not json", '{"commit": "abc", "machine_id": "another"}', '{"commit": "abc"}'],
    ids=["nothing", "unreadable", "another machine's", "no machine named"],
)
def test_going_on_needs_a_copy_that_was_made_on_this_machine(
    copy, tmp_path, monkeypatch, capsys, made
):
    """Bug caught: ``--again`` as a way past the refusal above: on the deploy's host it would rebuild and
    recreate the deploy's own containers."""
    (tmp_path / ".env").write_text("kept")
    if made is not None:
        (tmp_path / copy.MADE_HERE).parent.mkdir(parents=True)
        (tmp_path / copy.MADE_HERE).write_text(made)
    monkeypatch.setattr(copy, "REPO", tmp_path)
    monkeypatch.setattr(copy.platform, "system", lambda: "Linux")
    monkeypatch.setattr(copy, "machine_id", lambda: "this one")
    monkeypatch.setattr(copy, "container_names", lambda: ["squadops-postgres"])

    def nothing(*args, **kwargs):
        raise AssertionError(f"it ran {args}")

    monkeypatch.setattr(copy.subprocess, "run", nothing)

    assert copy.main(["--again"]) == 2
    assert "no earlier try" in capsys.readouterr().err


def test_a_second_try_keeps_the_copys_passwords_and_says_that_it_wasnt_clean(
    copy, tmp_path, monkeypatch
):
    """Bug caught: new passwords over a database that has the old ones, or evidence of a used machine that
    reads as a clean one's."""
    (tmp_path / ".env").write_text("DB_PASSWORD=the-first-ones\n")
    (tmp_path / copy.MADE_HERE).parent.mkdir(parents=True)
    (tmp_path / copy.MADE_HERE).write_text('{"commit": "abc", "machine_id": "this one"}')
    monkeypatch.setattr(copy, "machine_id", lambda: "this one")
    before = copy.made_here(tmp_path, "this one")
    again = copy.Try(tmp_path, tmp_path, 2, None, commit="def", before=before)

    again.settings()

    assert (tmp_path / ".env").read_text() == "DB_PASSWORD=the-first-ones\n"
    assert again.start_was() == "went on from abc"
    assert copy.made_here(tmp_path, "this one") == "def"


def test_the_examples_settings_are_replaced_where_they_stand(copy):
    """Bug caught: a second line for one name. Compose reads the last and another reader the first,
    so the realm a service is given and the one the CLI signs in to come apart."""
    text = "A=1\n# SQUADOPS_REALM=x\nSQUADOPS_REALM=old  # why\nSQUADOPS_REALM=again\nB=2\n"
    made = copy.with_settings(text, {"SQUADOPS_REALM": "squadops-dev", "NEW": "n"})
    assert made == "A=1\n# SQUADOPS_REALM=x\nSQUADOPS_REALM=squadops-dev\nB=2\nNEW=n\n"


# -- level 1 ---------------------------------------------------------------------------------------


def _service(**changes):
    return {"status": "running", "health": "healthy", "restarts": 0, "revision": "abc", **changes}


@pytest.mark.parametrize(
    ("state", "problem"),
    [
        (_service(), None),
        (_service(health=""), None),  # a service that declares no health check
        (None, "neo: no container"),
        (_service(status="exited"), "neo: exited"),
        (_service(health="unhealthy"), "neo: unhealthy"),
        (_service(health="starting"), "neo: starting"),
        (_service(restarts=3), "neo: restarted 3 times"),
        (_service(revision="old"), "neo: built from old, not abc"),
        (_service(revision=""), "neo: built from no commit, not abc"),
    ],
)
def test_a_service_stands_only_healthy_and_from_this_commit(copy, state, problem):
    """Bug caught: a crash loop that is up at the moment it is read, or an image left from another
    commit, passing as the change under test."""
    seen = {} if state is None else {"neo": state}
    assert copy.service_problems(["neo"], seen, ["neo"], "abc") == ([problem] if problem else [])


def test_memory_used_counts_what_the_system_could_give_back_as_free(copy):
    """Bug caught: the disk cache counted as used, so that a copy looks as large as its machine."""
    meminfo = "MemTotal:  16000000 kB\nMemFree: 1000000 kB\nMemAvailable: 10000000 kB\nHugePages_Total: 0\n"
    assert copy.memory_used_gb(meminfo) == 6.1


def test_a_pulled_service_isnt_asked_for_the_commit(copy):
    seen = {"redis": _service(revision="")}
    assert copy.service_problems(["redis"], seen, ["neo"], "abc") == []


# -- level 2 ---------------------------------------------------------------------------------------


def _cycle(**changes):
    return {
        "status": "completed",
        "framework_git_sha": "abc",
        "applied_defaults": {"build_tasks": True},
        "execution_overrides": {"llm_script": "s@1"},
        "cycle_outcome": {"verdict": "accepted", "failed": [], "unverified": [], "waived": []},
        **changes,
    }


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({}, None),
        ({"status": "failed"}, "the cycle is failed, not completed"),
        ({"cycle_outcome": None}, "its verdict is None, not accepted"),
        (
            {"cycle_outcome": {"verdict": "accepted", "unverified": ["frontend_build"]}},
            "its outcome has unverified: ['frontend_build']",
        ),
        ({"framework_git_sha": "old"}, "it ran on old, not abc"),
        ({"execution_overrides": {}}, "it was answered from None, not s@1"),
    ],
)
def test_a_cycle_passes_only_accepted_on_this_commit_from_this_script(copy, changes, problem):
    """Bug caught: a cycle that ended, read as one that was accepted, or a pass that belongs to
    another commit or to a model's answers."""
    assert copy.cycle_problems(_cycle(**changes), "abc", "s@1") == ([problem] if problem else [])


def test_only_a_gate_the_run_has_reached_is_answered(copy):
    """Bug caught: the plan's gate answered while its framing still runs, before there is a plan."""

    def run(run_id, status, state):
        gate = {"gate_name": "progress_plan_review", "state": state}
        return {"run_id": run_id, "status": status, "gates": [gate]}

    runs = [run("r1", "running", "pending"), run("r2", "completed", "pending")]
    runs += [run("r3", "completed", "decided"), run("r4", "failed", "pending")]
    runs += [{"run_id": "r5", "status": "completed", "gates": []}]
    assert copy.pending_gates(runs) == [("r2", "progress_plan_review")]


# -- the engine with no models ---------------------------------------------------------------------


@pytest.fixture
def empty_engine(copy, capsys):
    """The stand-in, answering on a port of its own."""
    engine = sys.modules["empty_engine"]
    server = engine.ThreadingHTTPServer(("127.0.0.1", 0), engine.EmptyEngine)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


async def test_squadops_reads_the_empty_engine_as_a_quiet_box(empty_engine):
    """Through the runtime's own adapter and rule. Bug caught: an answer in another form, or one
    route missing, so that the box refuses every launch and no copy runs a cycle."""
    port = OllamaAdapter(base_url=empty_engine, default_model="scripted")
    try:
        readings = await read_engines({"ollama": port})
        assert await port.list_available_models() == []
    finally:
        await port.close()
    assert [(r.loaded, r.error) for r in readings] == [((), "")]
    assert box_quietness((), readings).quiet


async def test_a_request_for_a_model_is_refused_and_named(copy, empty_engine, capsys):
    """Bug caught: a step that goes round the script to a real model, unseen, because the stand-in
    answered it or said nothing of it."""
    async with httpx.AsyncClient(base_url=empty_engine) as client:
        assert (await client.get("/api/ps")).json() == {"models": []}
        refused = await client.post("/api/chat", json={"model": "m", "messages": []})
        assert (await client.get("/api/version")).status_code == 404
    assert refused.status_code == 404
    assert copy.models_asked(capsys.readouterr().out) == ["ASKED FOR A MODEL: /api/chat"]


# -- the record ------------------------------------------------------------------------------------


def test_a_failed_try_is_recorded_with_its_reason_and_no_password(copy, tmp_path, monkeypatch):
    """Bug caught: a failure that leaves no evidence, or a container's log carrying a credential into
    an artifact that anyone signed in to GitHub can download."""
    (tmp_path / ".env").write_text("REDIS_PASSWORD=long-enough-to-matter\nSQUADOPS_PROFILE=dev\n")
    monkeypatch.setattr(copy, "container_names", lambda: ["squadops-redis", "unrelated"])
    monkeypatch.setattr(
        copy.subprocess,
        "run",
        lambda command, **_: subprocess.CompletedProcess(
            command, 0, stdout="dev: redis://:long-enough-to-matter@redis\n", stderr=""
        ),
    )
    (tmp_path / "out/logs").mkdir(parents=True)
    made = copy.Try(tmp_path, tmp_path / "out", 2, "f" * 40, commit="abc")

    def exited():
        raise copy.TryFailed("neo: exited")

    with pytest.raises(copy.TryFailed):
        made.step("start the services", exited)
    made.record("start the services: neo: exited")

    evidence = json.loads((tmp_path / "out/evidence.json").read_text())
    assert (evidence["passed"], evidence["why"]) == (False, "start the services: neo: exited")
    assert [(s["step"], s["passed"]) for s in evidence["steps"]] == [("start the services", False)]
    assert "FAILED" in (tmp_path / "out/summary.md").read_text()
    log = (tmp_path / "out/logs/squadops-redis.log").read_text()
    assert log == "dev: redis://:<taken out>@redis\n"
    assert not (tmp_path / "out/logs/unrelated.log").exists()
