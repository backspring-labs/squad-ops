"""The campaign log archive: its window, its once-only rule (#1710), and what it leaves out before
its files are served (#3536).

Every id, name and credential here is invented."""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "campaign_log_archive",
    Path(__file__).resolve().parents[3] / "scripts" / "dev" / "campaign_log_archive.py",
)
archive = importlib.util.module_from_spec(_SPEC)
sys.modules["campaign_log_archive"] = archive  # dataclasses resolve annotations via it
_SPEC.loader.exec_module(archive)

Secret = archive.Secret

T0 = datetime(2026, 10, 3, 15, 0, tzinfo=UTC)
M = archive.MARGIN
CAMPAIGN, CYCLE, RUN = "cmp_0123456789ab", "cyc_0123456789ab", "run_0123456789ab"
PLAY, ARTIFACT, PROPOSAL = "rop-" + "a1" * 16, "art_0123456789ab", "prop_0123456789ab"
OWN = archive.Own.of(CAMPAIGN, "orchard", [CYCLE, RUN, PLAY, ARTIFACT, PROPOSAL])
STAMP = "2026-10-03 15:01:02,345 INFO squadops.x: "


def _docker(text, at=T0 + timedelta(minutes=1)):
    """``text`` as ``docker logs --timestamps`` gives it, every line written at ``at``."""
    stamp = at.strftime("%Y-%m-%dT%H:%M:%S.123456789Z ")
    return "".join(stamp + line for line in text.splitlines(keepends=True))


def _born(_container):
    return T0 - timedelta(days=1)


def _archived(root, window, text="quiet\n", *, secrets=(), created=_born):
    logs = _docker(text).encode()
    return archive.archive_cycle(root, window, OWN, (), secrets, lambda *_: logs, created)


@pytest.mark.parametrize(
    ("runs", "since", "until", "ended"),
    [
        (
            [
                ("completed", T0, T0 + timedelta(minutes=20)),
                ("completed", T0 + timedelta(minutes=30), T0 + timedelta(minutes=55)),
            ],
            T0 - M,
            T0 + timedelta(minutes=55) + M,
            True,
        ),
        (
            [
                ("completed", T0, T0 + timedelta(minutes=20)),
                ("running", T0 + timedelta(minutes=30), None),
            ],
            T0 - M,
            None,
            False,
        ),
        ([("queued", None, None)], None, None, None),
    ],
    ids=["ended", "running", "not-started"],
)
def test_a_cycles_window_spans_its_runs_with_a_margin(runs, since, until, ended):
    """Bugs caught: a window that starts at the run's stamp and misses the dispatch logged before
    it, or one closed while a run still writes (its tail lost), or a window invented for a cycle
    that has not started."""
    window = archive.cycle_window("cyc_1", runs)
    if since is None:
        assert window is None
        return
    assert (window.since, window.until, window.ended) == (since, until, ended)


def test_an_ended_cycle_is_archived_once_and_a_running_one_again(tmp_path):
    """Bugs caught: an ended cycle re-read on every pass (churn and a moving sha256), or a running
    cycle frozen at its first pass, its later lines never kept."""
    reads: list[str] = []

    def read_logs(container, since, until):
        reads.append(container)
        return _docker(f"{container} {since.isoformat()} {until}").encode()

    ended = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])
    running = archive.cycle_window("cyc_2", [("running", T0, None)])

    manifest = archive.archive_cycle(tmp_path, ended, OWN, (), (), read_logs, _born)
    stored = json.loads((tmp_path / "cyc_1" / "manifest.json").read_text())
    live = archive.archive_cycle(tmp_path, running, OWN, (), (), read_logs, _born)

    assert stored == manifest and set(stored["files"]) == set(archive.CONTAINERS)
    assert (tmp_path / "cyc_1" / "squadops-neo.log").read_bytes().startswith(b"squadops-neo ")
    assert archive.already_archived(stored, ended) is True
    assert archive.already_archived(live, running) is False
    # An archive written before the lines and credentials were taken out is written again.
    assert (
        archive.already_archived({k: v for k, v in stored.items() if k != "format"}, ended) is False
    )
    assert len(reads) == 2 * len(archive.CONTAINERS)
    assert not list(tmp_path.rglob("*.part"))


def test_a_window_a_rebuild_destroyed_is_marked_lost_never_read_as_quiet(tmp_path):
    """The shape of shakeout 5's cycles, archived after rebuild 16 recreated every container.
    Bug caught: empty files kept as if the cycle had logged nothing."""
    window = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])

    manifest = _archived(tmp_path, window, "", created=lambda c: T0 + timedelta(hours=3))

    assert manifest["lost"] == sorted(archive.CONTAINERS)
    assert all(f["bytes"] == 0 and f["lost"] for f in manifest["files"].values())


def test_a_container_recreated_inside_the_margin_before_the_first_run_lost_nothing(tmp_path):
    """The #1802 proof campaign's shape: the rebuild finished seconds before its calibration
    started. Bug caught: every cycle right after a rebuild reported lost, so a real loss reads
    like noise."""
    window = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])

    manifest = _archived(tmp_path, window, "x", created=lambda c: T0 - timedelta(seconds=30))

    assert manifest["lost"] == []


# --- what a window holds beside the campaign's own lines (#3536)


@pytest.mark.parametrize(
    "entry",
    [
        f"{STAMP}Executing run run_ffffffffffff for the next cycle\n",
        f"{STAMP}Cycle cyc_ffffffffffff (project orchard) is stranded\n",
        'INFO:     10.0.0.9:51000 - "GET /api/v1/campaigns/cmp_ffffffffffff HTTP/1.1" 200 OK\n',
        # The registry's older ids are longer. One that only starts like the campaign's isn't its.
        f"{STAMP}campaign {CAMPAIGN}ffffffffffff escalated\n",
        f"{STAMP}play rop-{'b2' * 16} settled\n",
        # The ids made from a run's carry its first eight digits only.
        f"{STAMP}Dispatched task task-run_ffffffff-002-qa.test (qa.test) to eve_comms\n",
        f"{STAMP}retest-run_ffffffff-01-s00-qa.test passed\n",
        f"{STAMP}declared queue replies_run_ffffffffffff_1\n",
        f"{STAMP}Received message replay-rpl_{'c3' * 8}-001\n",
        'INFO:     10.0.0.9:1 - "GET /api/v1/artifacts/art_ffffffffffff/download HTTP/1.1" 200 OK\n',
        f"{STAMP}emission shape: head='id: brief-prop_ffffffffffff-1'\n",
        'INFO:     10.0.0.9:51000 - "GET /api/v1/projects/vineyard/cycles HTTP/1.1" 200 OK\n',
        'INFO:     10.0.0.9:51000 - "GET /api/v1/campaigns?project_id=vineyard HTTP/1.1" 200 OK\n',
        # Its own, but about a held-out evaluation: a reader quotes a log to whoever repairs.
        'INFO:     10.0.0.9:1 - "POST /api/v1/scenario-evaluations HTTP/1.1" 201 Created\n',
        'INFO:     10.0.0.9:1 - "GET /api/v1/scenario-play-sets/ab12 HTTP/1.1" 200 OK\n',
        f"{STAMP}held_out_play_not_run campaign={CAMPAIGN}\n",
        f"{STAMP}heldout sweep of {CAMPAIGN}\n",
        # A traceback's lines go with the entry they belong to, whichever of them names the work,
        # and one of them may start as an entry nearly does.
        f"{STAMP}a launch failed\nTraceback (last call last):\n  in cyc_ffffffffffff\nERROR: no\n",
    ],
    ids=[
        "a-run", "a-cycle", "a-campaign", "a-longer-campaign-id", "a-play", "a-runs-task",
        "a-runs-retest", "a-runs-queue", "a-replay", "an-artifact", "a-proposal", "a-project",
        "a-project-in-a-query", "asking-for-a-held-out-evaluation", "reading-a-held-out-set", "a-held-out-play",
        "a-held-out-sweep", "a-traceback",
    ],
)  # fmt: skip
def test_an_entry_about_other_work_is_left_out_whole_and_counted(entry):
    """A window is a span of time, so it holds whatever else ran then. Bugs caught: another
    campaign's or Project's lines served to this one's reviewer, a held-out evaluation's timing
    passed on with a quoted log, and the tail of a left-out traceback kept as if it were ours."""
    ours = [
        f"{STAMP}Executing run {RUN} for cycle {CYCLE}\n",
        f"{STAMP}suite failed\nTraceback (most recent call last):\nValueError: in {PLAY}\n",
        'INFO:     10.0.0.9:51000 - "GET /api/v1/projects/orchard/cycles HTTP/1.1" 200 OK\n',
        f"{STAMP}Dispatched task task-run_01234567-002-qa.test (qa.test) to eve_comms\n",
        f"{STAMP}assembly_notes threaded artifact={ARTIFACT}\n",
        f"{STAMP}emission shape: head='id: brief-{PROPOSAL}-1'\n",
        # The registry's list of its artifacts isn't whole. The run beside this one says whose it is.
        f"{STAMP}run {RUN} stored art_eeeeeeeeeeee\n",
        # A model's own words, its Project's name misspelt.
        f"{STAMP}emission shape: head='project_id: orch-ard'\n",
        # ``run_id`` is a field's name, not an id.
        f"{STAMP}run_id and run_number are required; cmp_ and cyc_ are prefixes\n",
    ]
    text = _docker(ours[0] + entry + "".join(ours[1:]) + entry)

    assert archive.own_entries(text, OWN, lambda _at: True) == ("".join(ours), 2)


RAN = (T0, T0 + timedelta(minutes=20))  # the cycle's own run
BEFORE = (T0 - timedelta(minutes=30), T0 - timedelta(seconds=60))  # a neighbour's, just before it


@pytest.mark.parametrize(
    ("at", "others", "kept"),
    [
        (T0 + timedelta(minutes=5), [], True),
        (T0 - timedelta(seconds=30), [], True),
        (T0 + timedelta(minutes=5), [(T0 + timedelta(minutes=4), T0 + timedelta(hours=1))], False),
        (T0 + timedelta(minutes=5), [(T0 - timedelta(days=2), None)], False),
        (T0 - timedelta(seconds=30), [BEFORE], False),
        (T0 + timedelta(seconds=10), [BEFORE], True),
        (None, [], False),
    ],
    ids=["nothing-else-ran", "just-before-its-run", "another-cycle-was-running",
         "another-never-ended", "a-neighbours-last-lines", "its-own-run-beside-a-neighbours-end",
         "a-line-docker-gave-no-time"],
)  # fmt: skip
def test_an_entry_that_names_nothing_is_kept_only_when_nothing_else_ran(at, others, kept):
    """Nearly every entry of an agent's log names nothing: a prompt's size, a model call. Bugs
    caught: a neighbouring cycle's lines served as this campaign's, and a cycle's own first lines
    lost because another had just ended."""
    entry = f"{STAMP}LLM chat_stream done\n"
    text = _docker(entry, at) if at else entry

    read = archive.own_entries(text, OWN, lambda when: archive.alone_at(when, [RAN], others))

    assert read == ((entry, 0) if kept else ("", 1))


# --- credentials

KNOWN = 'wax-"Lantern/7731=='
# Built from parts, so that no scanner reads this file as holding one.
PATTERNED = {
    "a-jwt": ".".join(("eyJhbGciOiJub25lIn0", "eyJzdWIiOiJvcmNoYXJkIn0", "c2lnbmF0dXJlLWhlcmU")),
    "a-vendor-key": "sk-" + "orchard0" * 3,
    "a-bearer-token": "Bearer " + "orchard0" * 3,
    "a-github-token": "ghp_" + "orchard0" * 5,
    "a-fine-grained-github-token": "github_pat_" + "orchard0" * 6,
}
VALUE = "orchard0" * 3
KEY = "RSA PRIVATE " + "KEY-----"
#: A credential known by what stands around it. What must be gone is ``VALUE``.
AROUND = {
    "in-a-header": f"Authorization: Basic {VALUE}",
    "in-a-json-field": f'{{"api_key": "{VALUE}"}}',
    "in-a-query": f"GET /x?token={VALUE} HTTP/1.1",
    "in-a-variable": f"WAX_SECRET_KEY={VALUE}",
    "a-password-in-json": f'{{"db_password": "a gate, {VALUE}", "user": "ada"}}',
    "a-password-in-json-in-a-string": f'body="{{\\"password\\": \\"{VALUE}\\"}}"',
    "a-password-in-an-argument": f"connect(password='the gate {VALUE}')",
    # Its header is no secret, and to take out that alone would leave the key.
    "a-private-key": f"-----BEGIN {KEY}\n{VALUE}\n{VALUE}\n-----END {KEY}",
    "a-private-key-in-a-string": f"'-----BEGIN {KEY}\\n{VALUE}\\n-----END {KEY}\\n'",
    "a-private-key-cut-short": f"-----BEGIN {KEY}\n{VALUE}\n{VALUE}",
}


@pytest.mark.parametrize(
    ("line", "leak"),
    [
        (f"redis said no to {KNOWN}", KNOWN),
        ("GET /x?key=wax-%22Lantern%2F7731%3D%3D", "Lantern%2F7731"),
        (f"got {json.dumps({'k': KNOWN})}", "Lantern/7731"),
        (f"got {json.dumps({'password': KNOWN})}", "Lantern/7731"),
        ("amqp://squad:hunter2hunter2@rabbitmq:5672/", "hunter2hunter2"),
        (f"password={KNOWN}", KNOWN),
        *[(f"sent {value} on", value) for value in PATTERNED.values()],
        *[(line, VALUE) for line in AROUND.values()],
    ],
    ids=[
        "a-value-the-deploy-holds",
        "the-same-value-in-a-url",
        "the-same-value-in-json",
        "the-same-value-in-a-json-password",
        "a-urls-password",
        "a-value-the-deploy-holds-by-its-name",
        *PATTERNED,
        *AROUND,
    ],
)
def test_a_credential_never_reaches_the_file_and_is_counted(tmp_path, line, leak, capsys):
    """Read from the file the runtime serves, and from what the script prints. Bug caught: a
    credential in a log, served to a reader, or named in full where the removal is reported."""
    window = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])

    manifest = _archived(
        tmp_path, window, f"{STAMP}before\n{STAMP}{line}\n", secrets=[Secret(".env WAX", KNOWN)]
    )
    written = (tmp_path / "cyc_1" / "squadops-neo.log").read_text()

    assert leak not in written and written.startswith(f"{STAMP}before\n{STAMP}")
    assert manifest["files"]["squadops-neo"]["credentials_removed"] == 1
    said = capsys.readouterr().out
    assert "a credential was in a log and was removed" in said and leak not in said


@pytest.mark.parametrize(
    "said",
    ["pool on postgresql://squad:******@db:5432/x", '{"password": "******"}', '{"password": ""}'],
    ids=["a-url", "a-json-field", "an-empty-one"],
)
def test_a_password_the_logger_masked_itself_is_no_alarm(tmp_path, capsys, said):
    """Every runtime start logs its database's address this way. Bug caught: a credential reported
    in each window that holds a start, so that nobody reads the report that matters."""
    window = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])

    manifest = _archived(tmp_path, window, f"{STAMP}{said}\n")

    assert manifest["files"]["squadops-neo"]["credentials_removed"] == 0
    assert "credential" not in capsys.readouterr().out


def test_a_credential_across_dockers_own_break_in_a_long_line_is_found(tmp_path):
    """Docker writes a line over 16 KB in pieces, and puts its timestamp before each. Bug caught: a
    credential that falls across a break isn't recognised, and is served in two halves."""
    window = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])
    line = f"{STAMP}{'a' * 16000}{KNOWN}{'b' * 9}\n"
    at = line.index(KNOWN) + 5
    logs = (_docker(line[:at]) + _docker(line[at:])).encode()

    archive.archive_cycle(
        tmp_path, window, OWN, (), [Secret(".env WAX", KNOWN)], lambda *_: logs, _born
    )

    assert (tmp_path / "cyc_1" / "squadops-neo.log").read_text() == line.replace(
        KNOWN, archive.REMOVED
    )


def test_a_line_that_only_speaks_of_a_credential_is_kept():
    """Bug caught: a rule so wide that the log a diagnosis needs is full of holes."""
    said = (
        "tokens=20480000000000000 next_token_index: 1234567890123456789; the api_key is missing; "
        "Authorization header refused; token budget: 128000; secret names are in the runbook; "
        'api_key=None; password_min_length=12; "password": {"type": "string"}'
    )

    assert archive.without_credentials(said, []) == (said, {})


def test_a_value_that_holds_another_is_replaced_whole():
    """Bug caught: the shorter value replaced first, which leaves the rest of the longer one."""
    short, long = Secret("a", "lantern-one"), Secret("b", "lantern-one-and-a-tail")

    text, found = archive.without_credentials(f"x {long.value} y {short.value}", [short, long])

    assert text == f"x {archive.REMOVED} y {archive.REMOVED}"
    assert found == {"a": 1, "b": 1}


def test_a_deploy_whose_credentials_cant_be_read_writes_no_log(tmp_path, monkeypatch):
    """Entered at the pass the service runs. Bug caught: a log served unmasked because the list to
    mask it with was empty."""
    monkeypatch.setattr(archive, "REPO", tmp_path)
    monkeypatch.setattr(archive, "_campaign", lambda c: ("running", "orchard", ["cyc_1"]))
    monkeypatch.setattr(archive, "_runs", lambda c: [("completed", T0, T0 + timedelta(minutes=5))])
    monkeypatch.setattr(archive, "_own", lambda *_: OWN)
    monkeypatch.setattr(archive, "_other_runs", lambda *_: [])
    monkeypatch.setattr(archive, "_docker_logs", lambda *_: _docker(f"{STAMP}{KNOWN}\n").encode())

    with pytest.raises(SystemExit, match="no .env"):
        archive.one_pass(CAMPAIGN)

    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_a_value_the_repository_publishes_is_not_taken_out_of_a_log(tmp_path, monkeypatch):
    """A database password that is also a service's name would blank that name everywhere. The
    release's scan has the same rule. Bug caught: logs nobody can read."""
    (tmp_path / ".env").write_text("A_PASSWORD=orchardist\nB_PASSWORD=wax-lantern-9\nC_TOKEN=abc\n")
    monkeypatch.setattr(archive, "deploy_env_pairs", lambda: [])
    monkeypatch.setattr(sys.modules["deploy_secrets"], "TENSORFOLD_KEY", tmp_path / "none")
    monkeypatch.setattr(
        archive, "tracked_files_with", lambda _m, v: ["compose"] if v == "orchardist" else []
    )

    held = archive.deploy_credentials(tmp_path)

    assert [(s.source, s.value) for s in held] == [(".env B_PASSWORD", "wax-lantern-9")]


def test_no_program_is_given_a_credential_as_an_argument(tmp_path, monkeypatch):
    """#3770. Bug caught: every secret of the deploy on git's command line, one after another, at each
    pass, where every account on the box can read them. Read from a real repository."""
    commands, run = [], subprocess.run

    def recorded(command, **options):
        commands.append(command)
        return run(command, **options)

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "compose.yml").write_text("the service is called orchardist\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "compose.yml"], check=True)
    (tmp_path / ".env").write_text("A_PASSWORD=orchardist\nB_PASSWORD=wax-lantern-9\n")
    monkeypatch.setattr(archive, "deploy_env_pairs", lambda: [])
    monkeypatch.setattr(sys.modules["deploy_secrets"], "TENSORFOLD_KEY", tmp_path / "none")
    monkeypatch.setattr(sys.modules["deploy_secrets"].subprocess, "run", recorded)

    held = archive.deploy_credentials(tmp_path)

    assert [s.value for s in held] == ["wax-lantern-9"]
    assert len(commands) == 2
    assert not [w for c in commands for w in c if "orchardist" in w or "wax-lantern-9" in w]


# --- the pass


def test_a_pass_writes_the_campaigns_own_lines_where_the_runtime_reads_them(tmp_path, monkeypatch):
    """The wiring: from the pass, through the archive, to the runtime's own reader. Bugs caught: an
    archive written where the mount isn't, in a shape the reader refuses, with a stranger's line
    (one that says so, or one written while a stranger's cycle ran), or readable by another account
    on the box."""
    import asyncio

    from adapters.cycles.filesystem_campaign_logs import FilesystemCampaignLogs

    asked: list[str] = []

    def psql(sql):
        asked.append(sql)
        if "select state, project_id" in sql:
            return [["running", "orchard"]]
        if "union" in sql:
            return [[CYCLE], [RUN], [PLAY]]
        if "not in" in sql:
            return [[x.isoformat() for x in BEFORE]]
        if "from cycle_runs" in sql:
            return [["completed", T0.isoformat(), (T0 + timedelta(minutes=5)).isoformat()]]
        return [[CYCLE]]

    (tmp_path / ".env").write_text("B_PASSWORD=wax-lantern-9\n")
    monkeypatch.setattr(archive, "REPO", tmp_path)
    monkeypatch.setattr(archive, "_psql", psql)
    monkeypatch.setattr(archive, "_created", _born)
    monkeypatch.setattr(archive, "deploy_env_pairs", lambda: [])
    monkeypatch.setattr(sys.modules["deploy_secrets"], "TENSORFOLD_KEY", tmp_path / "none")
    monkeypatch.setattr(archive, "tracked_files_with", lambda *_: [])
    log = _docker(f"{STAMP}a neighbour's call\n", T0 - timedelta(seconds=30)) + _docker(
        f"{STAMP}run {RUN} with wax-lantern-9\n{STAMP}run run_ffffffffffff\n{STAMP}a call\n"
    )
    monkeypatch.setattr(archive, "_docker_logs", lambda *_: log.encode())

    archive.one_pass(CAMPAIGN)
    served = FilesystemCampaignLogs(tmp_path / "var" / "campaign_logs")
    window = asyncio.run(served.window(CAMPAIGN, CYCLE))
    text = asyncio.run(served.read(CAMPAIGN, CYCLE, "squadops-neo"))

    assert text == f"{STAMP}run {RUN} with {archive.REMOVED}\n{STAMP}a call\n"
    assert {(log.left_out, log.credentials_removed) for log in window.logs} == {(2, 1)}
    assert oct((tmp_path / "var" / "campaign_logs").stat().st_mode)[-3:] == "700"
    first = len(asked)
    archive.one_pass(CAMPAIGN)  # nothing new: no ids are read, and no credentials either
    assert not any("union" in sql for sql in asked[first:])


def test_a_pass_waits_for_the_one_already_writing(tmp_path, monkeypatch):
    """The host unit and a hand-started archive can run together. Bug caught: an ended cycle left
    with one's log and the other's manifest, which nothing writes again and no reader is given."""
    monkeypatch.setattr(archive, "REPO", tmp_path)
    ran = threading.Event()
    monkeypatch.setattr(archive, "_one_pass", lambda *_: ran.set() or "running")
    held = os.open(archive.archive_root(tmp_path), os.O_RDONLY)
    fcntl.flock(held, fcntl.LOCK_EX)
    second = threading.Thread(target=archive.one_pass, args=(CAMPAIGN,))
    second.start()
    try:
        assert not ran.wait(0.3)
    finally:
        os.close(held)
        second.join(5)
    assert ran.is_set()


@pytest.mark.parametrize("argv", [[], [CAMPAIGN, "--open"]], ids=["neither", "both"])
def test_a_pass_names_one_campaign_or_every_open_one(argv):
    with pytest.raises(SystemExit):
        archive.main(argv)


def test_open_reads_every_campaign_the_registry_calls_open(monkeypatch):
    """Bug caught: the always-on service following one campaign, or reading a closed one's window
    never, because it closed between two passes."""
    monkeypatch.setattr(archive, "_psql", lambda sql: [["cmp_a"], ["cmp_b"]])
    passed: list[str] = []
    monkeypatch.setattr(archive, "one_pass", lambda c: passed.append(c) or "running")

    assert archive.main(["--open"]) == 0
    assert passed == ["cmp_a", "cmp_b"]
