"""The recovery diagnostics' verdicts (#1803): each reads a record field, and each fails on the
shape it exists to catch. The decision shapes are the ones a live campaign wrote
(``cmp_9757603322b1``): a healthy increment cycle has two ``decide`` rows, its end heard into
``evaluating`` and its continuation out of it."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from squadops.cycles.naming import flow_run_name

_SPEC = importlib.util.spec_from_file_location(
    "campaign_recovery_diagnostics",
    Path(__file__).resolve().parents[3] / "scripts" / "dev" / "campaign_recovery_diagnostics.py",
)
diag = importlib.util.module_from_spec(_SPEC)
sys.modules["campaign_recovery_diagnostics"] = diag  # dataclasses resolve annotations via it
_SPEC.loader.exec_module(diag)
Row = diag.Row


def _row(
    seq, op, outcome="applied", prior="building", nxt="building", target="", key=None, launch=""
):
    return Row(seq, op, outcome, prior, nxt, target, key or f"k{seq}", launch)


#: An increment cycle decided as cmp_9757603322b1's seq 12–14 were.
_DECIDED = [
    _row(12, "decide", prior="building", nxt="evaluating", target="cyc_1"),
    _row(13, "decide", prior="evaluating", nxt="at_proposal", target="cyc_1", launch="lnc_a"),
    _row(
        14, "mark_launched", prior="at_proposal", nxt="at_proposal", target="lnc_a", launch="lnc_a"
    ),
]


def test_a_restart_that_loses_a_row_or_resumes_elsewhere_fails():
    """Bug caught: a ruling lost across a restart (§12a: a ruling is committed before it is
    acknowledged), or a campaign that comes back in a state its log never committed."""
    before = [_row(1, "submit", nxt="awaiting_ruling"), _row(2, "rule", prior="awaiting_ruling")]

    kept = diag.restart_kept_the_log(
        "restart-at-gate", before, [*before, _row(3, "lease_acquire")], "building"
    )
    lost = diag.restart_kept_the_log("restart-at-gate", before, before[:1], "building")
    elsewhere = diag.restart_kept_the_log(
        "restart-at-gate", before, [*before, _row(3, "decide", prior="at_proposal")], "building"
    )
    stale = diag.restart_kept_the_log("restart-at-gate", before, before, "awaiting_ruling")

    assert (kept.passed, lost.passed) == (True, False)
    assert "a ruling was lost" in lost.failures
    assert elsewhere.failures == ["resumed from at_proposal, not the last committed building"]
    assert stale.failures == ["the campaign is awaiting_ruling, not the last committed building"]


def test_a_healthy_decision_passes_and_a_cycle_heard_twice_fails():
    """Bug caught: the startup re-hearing deciding a cycle the completion hook already decided,
    which launches a second cycle. The healthy shape is two decide rows: the first verdict
    written read it as a double decision and would have failed every live increment."""
    reheard = [
        *_DECIDED,
        _row(15, "decide", prior="evaluating", nxt="at_proposal", target="cyc_1", launch="lnc_b"),
    ]

    assert diag.decided_once(_DECIDED, {"lnc_a": 1}) == []
    assert diag.decided_once(reheard, {"lnc_a": 1, "lnc_b": 1}) == [
        "cyc_1: the decision from evaluating taken 2 times",
        "cyc_1: 2 continuation decisions",
    ]
    assert diag.decided_once(_DECIDED, {"lnc_a": 2}) == ["lnc_a: launched as 2 cycles"]


def test_the_re_heard_cycle_needs_its_one_continuation_launched_once():
    """Bug caught: a restart between the decision and the launch that loses the launch (the
    intent never becomes a cycle), or a re-hearing that stops before the continuation."""
    healthy = diag.duplicate_completion_verdict(_DECIDED, "cyc_1", {"lnc_a": 1})
    unlaunched = diag.duplicate_completion_verdict(_DECIDED, "cyc_1", {})
    undecided = diag.duplicate_completion_verdict(_DECIDED[:1], "cyc_1", {})

    assert healthy.passed is True
    assert unlaunched.failures == ["lnc_a: launched as 0 cycles, not 1"]
    assert undecided.failures == ["0 continuation decisions for cyc_1, not 1"]


def test_a_repeated_ruling_is_one_row_and_its_conflict_one_refusal():
    """Bug caught: a repeat that writes a second ruling (two builds for one proposal), or a
    conflicting key applied instead of refused."""
    replayed = [_row(5, "rule", key="K"), _row(6, "rule", outcome="refused", key="K")]
    doubled = [_row(5, "rule", key="K"), _row(6, "rule", key="K")]

    assert diag.repeated_ruling_verdict(replayed, "K").passed is True
    assert diag.repeated_ruling_verdict(doubled, "K").failures == [
        "2 applied rows for the key, not 1",
        "0 refused rows for the conflicting key, not 1",
    ]


def test_an_identity_moved_without_a_promote_row_or_a_missed_window_fails():
    """Bug caught: an interrupted promotion that left a new accepted identity with no promotion
    transition (§12a); and a kill that landed after the promotion committed, read as a pass."""
    assert diag.no_partial_promotion_verdict("sha-a", "sha-a", [], True).passed is True
    assert diag.no_partial_promotion_verdict("sha-a", "sha-b", [_row(4, "promote")], True).passed
    assert diag.no_partial_promotion_verdict("sha-a", "sha-b", [], True).failures == [
        "the accepted identity changed with no promote row"
    ]
    assert diag.no_partial_promotion_verdict("sha-a", "sha-a", [], False).failures == [
        "the promotion committed before the kill: the window was not hit"
    ]


def test_an_abort_followed_by_a_launch_fails():
    """Bug caught: a continuation after an abort, or an abort that left its cycle running."""
    aborted = [_row(7, "abort", prior="building", nxt="completed")]
    leaked = [*aborted, _row(8, "mark_launched", launch="lnc_c")]

    assert diag.abort_verdict(aborted, "completed", 1).passed is True
    assert diag.abort_verdict(leaked, "completed", 0).failures == [
        "1 launch intent(s) after the abort",
        "no run was cancelled",
    ]


@pytest.mark.parametrize(
    "spec",
    [
        "restart-pasued",
        "restart-at:awaiting-ruling",
        "restart-at:completed",
        "restart-squad:6-1",
        "restart-squad:tonight",
    ],
)
def test_a_mistyped_sequence_is_refused_before_the_first_injection(spec, monkeypatch):
    """Bug caught: a typo found only when the sequence reaches it, after earlier diagnostics
    restarted the runtime mid-campaign; or a state no campaign restarts in, waited on for
    hours."""
    monkeypatch.setattr(diag, "restart_runtime", lambda: pytest.fail("injected"))
    monkeypatch.setattr(diag, "campaign_state", lambda _c: pytest.fail("read the deploy"))

    with pytest.raises(SystemExit) as exit_:
        diag.main(["cmp_abc", "restart-at:building", spec])

    assert exit_.value.code == 2


@pytest.mark.parametrize(
    ("argv", "declared"),
    [
        (["restart-queued-successor"], set()),
        (["box-held-past-the-lease", "--foreign-model", "llama3.1:8b"], {"llama3.1:8b"}),
    ],
    ids=["no-foreign-model", "a-model-the-deploy-declares"],
)
def test_a_box_diagnostic_without_a_foreign_model_is_refused_before_the_first_injection(
    argv, declared, monkeypatch
):
    """#2676. Bug caught: the box held with a model the deploy declares, which leaves it quiet, so
    the successor starts at once and the diagnostic fails for a reason it never states. Since
    #2676 that is ``llama3.1:8b``, the 2.0 legs' foreign model: Joi's own."""
    monkeypatch.setattr(diag, "_declared_models", lambda: declared)
    monkeypatch.setattr(diag, "restart_runtime", lambda: pytest.fail("injected"))
    monkeypatch.setattr(diag, "_ollama_keep", lambda *a: pytest.fail("loaded a model"))

    with pytest.raises(SystemExit) as exit_:
        diag.main(["cmp_abc", "restart-at:building", *argv])

    assert exit_.value.code == 2


def test_a_box_diagnostic_holds_the_box_with_the_model_it_was_named(monkeypatch, tmp_path):
    """Wiring, entered at ``main``: the named model reaches the diagnostic that holds the box."""
    held: list[tuple[str, str]] = []
    monkeypatch.setattr(diag, "_declared_models", lambda: {"llama3.1:8b", "qwen3.8:27b"})
    monkeypatch.setitem(
        diag.DIAGNOSTICS,
        "restart-queued-successor",
        lambda campaign_id, model: held.append((campaign_id, model)) or diag.Verdict("x", True),
    )
    monkeypatch.setattr(diag, "_record", lambda campaign_id, verdict: None)

    code = diag.main(["cmp_abc", "restart-queued-successor", "--foreign-model", "phi3:mini"])

    assert (code, held) == (0, [("cmp_abc", "phi3:mini")])


def test_every_cli_call_logs_in_first(monkeypatch):
    """Bug caught: the 2026-10-03 increment legs, whose CLI session expired 45 minutes into a
    wait. A ruling, a pause or an abort made on it fails, and ``restart-paused`` then waits on a
    pause that never lands, which stops the sequence."""
    calls = []
    monkeypatch.setattr(diag, "login", lambda cli: calls.append(("login", cli)))
    monkeypatch.setattr(
        diag.subprocess,
        "run",
        lambda cmd, **kw: calls.append(("run", cmd[1:3])) or subprocess.CompletedProcess(cmd, 0),
    )

    diag.squadops("campaigns", "pause", "cmp_abc")

    assert calls == [("login", str(diag.SQUADOPS)), ("run", ["campaigns", "pause"])]


def test_the_kill_reads_the_records_while_the_process_is_down(monkeypatch):
    """Bug caught: the first live run read what was committed at the kill after the restart and
    its settle, and so counted the restarted process's own promotion as committed before the
    kill. A window it had hit was recorded as missed (2026-10-03, ``cmp_e39d5b9c24c6``)."""
    events: list[str] = []
    monkeypatch.setattr(
        diag.subprocess, "run", lambda cmd, **kw: events.append(" ".join(cmd[:2])) or None
    )
    monkeypatch.setattr(diag, "_healthy", lambda: events.append("healthy"))

    _since, read = diag.kill_runtime(lambda: events.append("read") or "rows at the kill")

    assert events == ["docker kill", "read", "docker start", "healthy"]
    assert read == "rows at the kill"


# ---- 2.1 rebuild 1: #1934, #2007 and #2042, read live --------------------------------------

#: A runtime line as the 2.0.1 deploy prints it, and the agent's replay line as #1929 writes it.
_DISPATCH = (
    "2026-10-05 00:22:12,601 INFO squadops.execution.task_dispatcher: Dispatched task {id} "
    "({type}) to nat_comms, awaiting reply on nat_replies\n"
)
_REPLAY = (
    "2026-10-05 00:31:02,410 WARNING squadops.agents.entrypoint: task_reply_replayed: task={id} "
    "— finished here for an earlier runtime boot; a restarted runtime asked again, so it is "
    "answered with the reply sent, not run twice (#1929)\n"
)
_PROPOSAL = "task-run_c0de7fb7-000-strategy.propose_increment"


def test_the_logs_are_read_for_the_task_type_and_the_replays_they_name():
    """Bug caught: a parser that reads every dispatch as the proposal's, or none of them, so
    #1934's comparison is made on the wrong ids or on nothing."""
    log = _DISPATCH.format(
        id="task-run_c0de7fb7-001-development.design_plan", type="development.design_plan"
    ) + _DISPATCH.format(id=_PROPOSAL, type="strategy.propose_increment")

    assert diag.dispatched(log, "strategy.propose_increment") == [_PROPOSAL]
    assert diag.replayed(_REPLAY.format(id=_PROPOSAL) + "INFO unrelated\n") == [_PROPOSAL]
    assert diag.dispatched("INFO nothing dispatched\n", "strategy.propose_increment") == []


@pytest.mark.parametrize(
    ("before", "after", "from_store", "failures"),
    [
        ([_PROPOSAL], [_PROPOSAL], [_PROPOSAL], []),
        # Rebuild 18's shape: the re-attach minted a new id, so the proposer ran it again.
        (
            ["68de55e6f36b"],
            ["532815c18eb5"],
            [],
            ["re-dispatched as 532815c18eb5, an id the proposer was never sent"],
        ),
        (
            [_PROPOSAL],
            [_PROPOSAL],
            [],
            [f"{_PROPOSAL}: the proposer did not answer the copy from its stored reply"],
        ),
        (
            [],
            [_PROPOSAL],
            [],
            ["no proposal task was dispatched before the restart, so the window was missed"],
        ),
        ([_PROPOSAL], [], [], ["the re-attach dispatched no proposal task"]),
    ],
    ids=[
        "same-id-answered-from-store",
        "rebuild-18-new-id",
        "same-id-run-again",
        "window-missed",
        "never-redispatched",
    ],
)
def test_the_proposal_is_asked_for_by_its_id_and_answered_once(before, after, from_store, failures):
    """#1934: a window the restart missed fails rather than passing on nothing."""
    assert diag.proposal_answered_once(before, after, from_store) == failures


def _runs(*rows):
    return [("cyc_1", run, "implementation", status) for run, status in rows]


@pytest.mark.parametrize(
    ("runs", "open_by_run", "failures"),
    [
        (_runs(("run_a", "completed"), ("run_b", "running")), {"run_b": ["fr_new"]}, []),
        # The 2.0 diagnostics' shape: an ended run beside the dead process's flow run.
        (
            _runs(("run_a", "completed")),
            {"run_a": ["fr_dead"]},
            ["run_a is completed and 1 flow run(s) of it are open: ['fr_dead']"],
        ),
        (
            _runs(("run_b", "running")),
            {"run_b": ["fr_dead", "fr_new"]},
            ["run_b is running and 2 flow runs of it are open: ['fr_dead', 'fr_new']"],
        ),
        (
            _runs(("run_a", "completed")),
            None,
            ["Prefect could not be read, so the open flow runs are unread"],
        ),
    ],
    ids=["clean", "ended-run-left-open", "re-attach-kept-the-dead-one", "prefect-unread"],
)
def test_no_flow_run_outlives_its_run(runs, open_by_run, failures):
    """#2007. Bug caught: a Prefect outage read as "none open", which is the tracker's own
    answer to a transport failure."""
    assert diag.flow_runs_left_open(runs, open_by_run) == failures


@pytest.mark.parametrize(
    ("successor", "queued_after", "starts", "at_position", "failures"),
    [
        ("run_f", True, 1, 1, []),
        ("run_f", True, 0, 1, ["run_f was never started after the restart: the cycle is stranded"]),
        (
            "run_f",
            True,
            2,
            2,
            ["run_f was started 2 times after the restart", "2 runs hold the successor's position"],
        ),
        (
            "run_f",
            False,
            1,
            1,
            ["run_f was not still queued after the restart, so the restart did not hold it"],
        ),
        (
            None,
            False,
            0,
            0,
            ["no successor was queued when the runtime went down, so the window was missed"],
        ),
    ],
    ids=["started-once", "stranded-2042", "started-twice", "not-held", "window-missed"],
)
def test_a_queued_successor_is_started_once_after_the_restart(
    successor, queued_after, starts, at_position, failures
):
    assert diag.queued_successor_verdict(successor, queued_after, starts, at_position) == failures


def test_the_foreign_model_is_unloaded_when_the_diagnostic_fails_inside(monkeypatch):
    """Bug caught: a diagnostic that times out waiting with the model resident leaves the box
    not quiet, so every launch after it is refused."""
    kept: list[object] = []
    monkeypatch.setattr(diag, "_ollama_keep", lambda model, keep: kept.append(keep))
    monkeypatch.setattr(diag, "_available_gb", lambda: 100)

    with pytest.raises(SystemExit), diag.box_held_by("llama3.1:8b"):
        raise SystemExit("timed out waiting for the successor")

    assert kept == ["2h", 0]


@pytest.mark.parametrize(
    ("status", "read"),
    [(200, {"run_a": ["fr_1"]}), (401, None), (503, None)],
    ids=["answered", "key refused", "down"],
)
def test_flow_runs_prefect_would_not_show_are_unread_rather_than_none(status, read, monkeypatch):
    """#3642. Bug caught: a probe of ``/health``, which answers without the key. The tracker then
    answers ``[]`` for a refused key, and every diagnostic would record "none open"."""
    from adapters.cycles.prefect_workflow_tracker import PrefectWorkflowTracker

    sent = []

    def get(url, *, headers, timeout):
        sent.append((url, headers))
        return httpx.Response(status, request=httpx.Request("GET", url))

    async def found(self, names):
        asked.extend(names)
        return ["fr_1"]

    asked: list[str] = []
    monkeypatch.setattr(diag, "prefect_key", lambda: "k1")
    monkeypatch.setattr(diag, "project_of", lambda cycle_id: "a-shelf")
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(PrefectWorkflowTracker, "find_active_flow_run_ids", found)

    assert diag.open_flow_runs([("cyc_1", "run_a", "implementation", "completed")]) == read
    # The flow runs are found by the campaign's own project: another's name finds none, and reads as
    # none left open.
    assert asked == ([flow_run_name("a-shelf", "cyc_1", "run_a")] if read else [])
    assert sent == [("http://localhost:4200/api/version", {"Authorization": "Bearer k1"})]


def test_every_record_reads_the_flow_runs_its_campaign_left_open(monkeypatch, tmp_path):
    """Wiring, entered at ``_record``, which every diagnostic's verdict goes through: a verdict
    that passed on its own fails when an ended run's flow run is still open."""
    monkeypatch.setattr(diag, "REPO", tmp_path)
    monkeypatch.setattr(diag, "runs_of", lambda _c: _runs(("run_a", "completed")))
    monkeypatch.setattr(diag, "open_flow_runs", lambda runs: {"run_a": ["fr_dead"]})
    monkeypatch.setattr(
        diag.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "sha256:x", "")
    )
    verdict = diag.Verdict("restart-at-building", True)

    path = diag._record("cmp_abc", verdict)

    assert verdict.passed is False
    assert verdict.failures == ["run_a is completed and 1 flow run(s) of it are open: ['fr_dead']"]
    assert '"flow_runs_left_open"' in path.read_text()


@pytest.mark.parametrize(
    ("terminal", "binding", "launch_id", "failures"),
    [
        ("infrastructure_failed", {"row": 10, "action": "retry"}, "lnc_1", []),
        (
            "other",
            {"row": 14, "action": "escalate"},
            "",
            [
                "the run ended as other, not infrastructure_failed",
                "the continuation was row 14 (escalate), not row 10 (retry)",
                "the retry decision launched nothing",
            ],
        ),
        (
            "",
            {"row": 10, "action": "retry"},
            "lnc_1",
            ["the run ended as nothing recorded, not infrastructure_failed"],
        ),
    ],
    ids=["retried", "escalated-as-before-1824", "no-summary"],
)
def test_a_run_the_box_refuses_is_retried_not_escalated(terminal, binding, launch_id, failures):
    """#1824. Bug caught: the refusal recorded as `other` and escalated to the owner (row 14), as
    every infrastructure failure was before; or a retry decided but never launched."""
    verdict = diag.infrastructure_retry_verdict(terminal, binding, launch_id)

    assert verdict.failures == failures
    assert verdict.passed is (not failures)


# ---- Exercise B's first interruption (#3540): at a drawn moment, with nobody there -------------


class Night:
    """A campaign on a clock that only the script's own waits move. ``runs`` says which run is going
    in which hours, and how it ends; the campaign completes after the last."""

    def __init__(self, monkeypatch, runs, *, drawn, checkpoint=(), asked=("t1", "t3")):
        self.begun = self.now = datetime(2026, 12, 1, 22, 0, tzinfo=UTC)
        self.runs, self.checkpoint, self.asked = runs, set(checkpoint), asked
        self.restarted: list[float] = []
        self.unhealthy: list[str] = []
        self.log = [_row(1, "start", prior="draft", nxt="building")]
        night = self

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return night.now

        monkeypatch.setattr(diag, "datetime", Clock)
        monkeypatch.setattr(diag.time, "sleep", self.pass_time)
        monkeypatch.setattr(diag.time, "monotonic", lambda: self.now.timestamp())
        monkeypatch.setattr(diag.random.SystemRandom, "uniform", lambda _self, a, b: drawn)
        monkeypatch.setattr(diag, "started_at", lambda _c: self.begun)
        monkeypatch.setattr(diag, "campaign_state", lambda _c: (self.state(), ""))
        monkeypatch.setattr(diag, "runs_of", self.runs_of)
        monkeypatch.setattr(diag, "control_log", lambda _c: self.log)
        monkeypatch.setattr(diag, "cycles_per_launch", lambda _c: {})
        monkeypatch.setattr(diag, "finished_tasks", lambda _runs: self.checkpoint)
        monkeypatch.setattr(diag, "_started_at", lambda _r: "since the run began")
        monkeypatch.setattr(diag, "_logs", self.logs)
        monkeypatch.setattr(diag, "image_id", lambda s: f"image of {s}")
        monkeypatch.setattr(diag, "restart_deploy", self.restart)
        monkeypatch.setattr(diag, "_unhealthy", lambda services: self.unhealthy)
        monkeypatch.setattr(diag, "_record", lambda _c, verdict: self.verdicts.append(verdict))
        self.verdicts: list = []

    def pass_time(self, seconds):
        self.now += timedelta(seconds=seconds)

    def hour(self):
        return (self.now - self.begun).total_seconds() / 3600

    def state(self):
        return "completed" if self.hour() >= max(r[2] for r in self.runs) else "building"

    def runs_of(self, _campaign):
        held = [(f"cyc_{i}", *run) for i, run in enumerate(self.runs) if run[1] <= self.hour()]
        return [
            (cycle, run, "implementation", "running" if self.hour() < until else end)
            for cycle, run, _since, until, end in held
        ]

    def restart(self):
        self.restarted.append(self.hour())
        return "the restart"

    def logs(self, _container, since):
        going = "".join(f"Executing run {r[0]} \n" for r in self.runs)
        asked = ("t1", "t2", "t3") if since == "since the run began" else self.asked
        return going + "".join(_DISPATCH.format(id=t, type="qa.test") for t in asked)

    def read(self):
        code = diag.main(["cmp_1", "restart-squad:1-6"])
        [verdict] = self.verdicts
        return code, verdict


def test_the_squad_is_restarted_once_at_the_first_run_going_after_the_drawn_moment(monkeypatch):
    """Entered at ``main``. Bug caught: a restart at the drawn moment itself, when the campaign waits
    for a ruling and there is nothing to interrupt."""
    runs = [("run_a", 0, 2, "completed"), ("run_b", 2.5, 4, "completed")]
    night = Night(monkeypatch, runs, drawn=2.2, checkpoint={"t2"})

    code, verdict = night.read()

    assert (code, verdict.failures) == (0, [])
    [at] = night.restarted
    assert 2.5 <= at < 2.51
    assert verdict.facts["drawn_hour"] == 2.2
    assert verdict.facts["ended"] == {"run_b": "completed"}
    assert verdict.facts["in_flight_tasks"] == ["t1", "t3"]


def test_the_moment_isnt_printed_before_it_has_come(monkeypatch, capsys):
    """Bug caught: a log that says when, beside a supervisor that is being read."""
    night = Night(monkeypatch, [("run_a", 0, 4, "completed")], drawn=3.25)
    said_before: list[str] = []
    monkeypatch.setattr(
        diag, "restart_deploy", lambda: said_before.append(capsys.readouterr().out) or "then"
    )

    night.read()

    assert said_before[0].splitlines() == [
        "[2026-12-01T22:00:00Z] the campaign started",
        "[2026-12-02T01:15:00Z] the moment came, or the campaign ended",
    ]


def test_a_campaign_that_ends_before_its_moment_was_never_interrupted(monkeypatch):
    """Bug caught: an exercise that passes on a restart that never happened, or a script that waits
    on for a campaign that is over."""
    night = Night(monkeypatch, [("run_a", 0, 3, "completed")], drawn=4.0)

    code, verdict = night.read()

    assert (code, night.restarted) == (1, [])
    assert verdict.failures == [
        "the campaign ended before the moment drawn, so nothing was interrupted"
    ]
    assert verdict.facts["drawn_hour"] == 4.0


@pytest.mark.parametrize(
    ("end", "finished", "unhealthy", "failures"),
    [
        ("failed", {"t2"}, [], ["run_a ended failed"]),
        ("completed", {"t1", "t2"}, [], ["t1 had finished, and was asked for again"]),
        ("completed", {"t2"}, ["neo"], ["neo isn't healthy after the restart"]),
    ],
    ids=["the run is lost", "finished work done twice", "an agent stays down"],
)
def test_what_the_restart_cost_fails_it(end, finished, unhealthy, failures, monkeypatch):
    night = Night(monkeypatch, [("run_a", 0, 4, end)], drawn=1.5, checkpoint=finished)
    night.unhealthy = unhealthy

    code, verdict = night.read()

    assert (code, verdict.failures) == (1, failures)


def test_a_run_that_never_ends_is_recorded_as_it_was_left(monkeypatch):
    """Bug caught: a wait whose end is an exit, so the one failure worth reading leaves no record."""
    night = Night(monkeypatch, [("run_a", 0, 30, "completed")], drawn=1.5)

    _code, verdict = night.read()

    assert verdict.failures == ["run_a ended running"]
    assert 4.5 <= night.hour() < 5


def test_the_script_is_armed_before_its_campaign_exists(monkeypatch):
    """Bug caught: a campaign of the same project that was there already taken for the window's."""
    asked = []

    def query(sql, *_):
        asked.append(sql)
        return [["cmp_2"]] if len(asked) == 3 else []

    monkeypatch.setattr(diag, "_psql", query)
    monkeypatch.setattr(diag.time, "sleep", lambda _s: None)
    before = datetime.now(UTC).timestamp()

    assert diag._named("next:a-shelf") == "cmp_2"

    [since] = {float(q.split("to_timestamp(")[1].split(")")[0]) for q in asked}
    assert since >= before and "project_id = 'a-shelf'" in asked[0]
    with pytest.raises(SystemExit):
        diag._named("next:a shelf'; --")


@pytest.mark.parametrize(("failures", "answered"), [(2, True), (5, False)])
def test_a_query_that_fails_is_asked_again(failures, answered, monkeypatch):
    """Bug caught: one failed call hours into the wait, and a window in which nothing was
    interrupted (2026-12-23, the same shape in ``safe_merge.sh``)."""
    calls = []

    def run(command, **_):
        calls.append(command)
        if len(calls) <= failures:
            raise subprocess.CalledProcessError(1, command, stderr="the daemon is busy")
        return subprocess.CompletedProcess(command, 0, "a\tb\n", "")

    monkeypatch.setattr(diag.subprocess, "run", run)
    monkeypatch.setattr(diag.time, "sleep", lambda _s: None)

    if answered:
        assert diag._psql("select 1") == [["a", "b"]]
    else:
        with pytest.raises(subprocess.CalledProcessError):
            diag._psql("select 1")
    assert len(calls) == min(failures + 1, 5)


@pytest.mark.parametrize("broken", [None, "squadops-eve"])
def test_every_container_is_restarted_by_a_call_of_its_own(broken, monkeypatch):
    """Bug caught: one call for all seven, which takes them in turn: the runtime is back, and has
    asked for the work again, before the last agent goes down. A refused one stops the script."""
    going = []

    class Restart:
        def __init__(self, command, **_):
            self.container = command[-1]
            going.append(command)

        def wait(self):
            assert len(going) == 7, "waited on one before the others were asked"
            return int(self.container == broken)

    monkeypatch.setattr(diag.subprocess, "Popen", Restart)
    monkeypatch.setattr(diag, "_healthy", lambda: None)

    if broken:
        with pytest.raises(SystemExit):
            diag.restart_deploy()
    else:
        diag.restart_deploy()

    assert {c[-1] for c in going} == {
        f"squadops-{s}" for s in ("runtime-api", "max", "neo", "nat", "bob", "eve", "data")
    }
    assert all(c[:2] == ["docker", "restart"] and len(c) == 3 for c in going)
