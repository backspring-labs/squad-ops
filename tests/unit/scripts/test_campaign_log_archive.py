"""The campaign log archive: its window, its once-only rule (#1710), and what it leaves out before
its files are served (#3536).

Every id, name and credential here is invented."""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from adapters.cycles.filesystem_campaign_logs import FilesystemCampaignLogs

_SPEC = importlib.util.spec_from_file_location(
    "campaign_log_archive",
    Path(__file__).resolve().parents[3] / "scripts" / "dev" / "campaign_log_archive.py",
)
archive = importlib.util.module_from_spec(_SPEC)
sys.modules["campaign_log_archive"] = archive  # dataclasses resolve annotations via it
_SPEC.loader.exec_module(archive)

Secret, secrets_of = archive.Secret, sys.modules["deploy_secrets"]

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


BORN = T0 - timedelta(days=1)
#: Long after every window here: a pass that reads up to then reads each of them whole.
LATE = T0 + timedelta(days=1)


def _archived(root, window, text="quiet\n", *, secrets=(), created=BORN):
    collected = archive.Collected((_docker(text).encode(), b""), created)
    return archive.archive_cycle(root, window, OWN, (), secrets, LATE, lambda *_: collected)


def _file(folder, container="squadops-neo") -> Path:
    """Where a container's log is, as the manifest there says."""
    manifest = json.loads((folder / "manifest.json").read_text())
    return folder / manifest["files"][container]["file"]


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

    def collect(container, since, until):
        reads.append(container)
        return archive.Collected((_docker(f"{container} {since} {until}").encode(), b""), BORN)

    ended = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])
    running = archive.cycle_window("cyc_2", [("running", T0, None)])

    manifest = archive.archive_cycle(tmp_path, ended, OWN, (), (), LATE, collect)
    stored = archive._manifest(tmp_path / "cyc_1")
    live = archive.archive_cycle(tmp_path, running, OWN, (), (), LATE, collect)

    assert stored == manifest and set(stored["files"]) == set(archive.CONTAINERS)
    assert _file(tmp_path / "cyc_1").read_bytes().startswith(b"squadops-neo ")
    assert archive.already_archived(stored, ended) is True
    assert archive.already_archived(live, running) is False
    assert len(reads) == 2 * len(archive.CONTAINERS)
    assert not list(tmp_path.rglob("*.part"))


@pytest.mark.parametrize(
    "written", ['{"format": 1, "complete": true}', '{"complete": true}', '{"format": 4, "fi', "[]"],
    ids=["an-older-format", "from-before-anything-was-taken-out", "cut-short", "not-a-manifest"],
)  # fmt: skip
def test_a_manifest_this_script_wouldnt_write_is_written_again(tmp_path, written):
    """Bugs caught: a window from before the credentials were taken out left as it is, and a file
    that a power cut left short ending each pass, for every campaign after it."""
    (tmp_path / "manifest.json").write_text(written)

    assert archive._manifest(tmp_path) is None


def test_a_window_a_rebuild_destroyed_is_marked_lost_never_read_as_quiet(tmp_path):
    """The shape of shakeout 5's cycles, archived after rebuild 16 recreated every container.
    Bug caught: empty files kept as if the cycle had logged nothing."""
    window = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])

    manifest = _archived(tmp_path, window, "", created=T0 + timedelta(hours=3))

    assert manifest["lost"] == sorted(archive.CONTAINERS)
    assert all(f["bytes"] == 0 and f["lost"] for f in manifest["files"].values())


def test_a_container_recreated_inside_the_margin_before_the_first_run_lost_nothing(tmp_path):
    """The #1802 proof campaign's shape: the rebuild finished seconds before its calibration
    started. Bug caught: every cycle right after a rebuild reported lost, so a real loss reads
    like noise."""
    window = archive.cycle_window("cyc_1", [("completed", T0, T0 + timedelta(minutes=5))])

    manifest = _archived(tmp_path, window, "x", created=T0 - timedelta(seconds=30))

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

    read = archive.own_entries(text, OWN, lambda when: archive.alone_at(when, [RAN], others, LATE))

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
    written = _file(tmp_path / "cyc_1").read_text()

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
    logs = archive.Collected(((_docker(line[:at]) + _docker(line[at:])).encode(), b""), BORN)

    archive.archive_cycle(
        tmp_path, window, OWN, (), [Secret(".env WAX", KNOWN)], LATE, lambda *_: logs
    )

    assert _file(tmp_path / "cyc_1").read_text() == line.replace(KNOWN, archive.REMOVED)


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


_IDLE = secrets_of.Container("squadops-idle", "idle", datetime(2026, 12, 1, tzinfo=UTC), ())


def _deploy(main: Path, env: str) -> None:
    """A deploy's directory. Its registry names a credential more than ``.env`` sets, as after a pull."""
    (main / ".env").write_text(env)
    (main / "infra").mkdir()
    registry = {"credentials": [{"env": "A_PASSWORD"}, {"env": "SET_BY_THE_NEXT_DEPLOY"}]}
    (main / "infra/deploy_credentials.json").write_text(json.dumps(registry))


def test_a_value_the_repository_publishes_is_not_taken_out_of_a_log(tmp_path, monkeypatch):
    """A database password that is also a service's name would blank that name everywhere. The
    release's scan has the same rule. Bug caught: logs nobody can read."""
    _deploy(tmp_path, "A_PASSWORD=orchardist\nB_PASSWORD=wax-lantern-9\nC_TOKEN=abc\n")
    monkeypatch.setattr(
        archive, "tracked_files_with", lambda _m, v: ["compose"] if v == "orchardist" else []
    )

    held = archive.deploy_credentials(tmp_path, [_IDLE])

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
    _deploy(tmp_path, "A_PASSWORD=orchardist\nB_PASSWORD=wax-lantern-9\n")
    monkeypatch.setattr(secrets_of.subprocess, "run", recorded)

    held = archive.deploy_credentials(tmp_path, [_IDLE])

    assert [s.value for s in held] == ["wax-lantern-9"]
    assert len(commands) == 2
    assert not [w for c in commands for w in c if "orchardist" in w or "wax-lantern-9" in w]


# --- the pass


PRIVATE = "wax-lantern-9"
ENDS = T0 + timedelta(minutes=5)
#: When the whole window can be decided, its last margin too: a pass reads up to a little before now.
WHOLE = ENDS + 2 * M + archive.SETTLED


class _Box:
    """The box as the script meets it: Docker's containers and logs, the registry behind ``psql``,
    and the clock. It answers the commands the script gives and fails the test on any other, so no
    test reaches the Docker of the machine it runs on."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        self.root, self.now, self.real = tmp_path, WHOLE, subprocess.run
        self.containers = {
            name: {
                "Name": f"/{name}", "Id": f"{name}-first", "Created": self.stamp(BORN),
                "Config": {"Env": [f"DB_PASSWORD={PRIVATE}", "MODE=duty"]}, "running": True,
            }
            for name in archive.CONTAINERS
        }  # fmt: skip
        self.logs: dict[str, tuple[list, list]] = {}  # by container id: output, error output
        self.runs = [("completed", T0, ENDS)]
        self.others: list[tuple[datetime, datetime | None]] = []
        self.commands: list[list[str]] = []
        self.on_command = lambda command: None  # what happens on the box just before a command
        self.answers: dict[str, subprocess.CompletedProcess] = {}  # by docker's word, as it fails
        _deploy(tmp_path, "A_PASSWORD=orchard-gate-4\n")
        box = self

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return box.now

        monkeypatch.setattr(archive, "REPO", tmp_path)
        monkeypatch.setattr(archive, "datetime", Clock)
        monkeypatch.setattr(subprocess, "run", self.run)

    @staticmethod
    def stamp(at: datetime) -> str:
        return at.strftime("%Y-%m-%dT%H:%M:%S.%f000Z")

    def write(self, container: str, said: str, at: datetime, *, error=False) -> None:
        streams = self.logs.setdefault(self.containers[container]["Id"], ([], []))
        streams[error].append((at, said))

    def recreate(self, container: str, at: datetime) -> None:
        """A rebuild: the container's log goes with it."""
        self.logs.pop(self.containers[container]["Id"], None)
        self.containers[container] |= {"Id": f"{container}-{at}", "Created": self.stamp(at)}

    def run(self, command, **options):
        self.on_command(command)
        self.commands.append(command)
        if command[0] == "git":
            return self.real(command, **options)
        assert command[0] == "docker", command
        done = self.answers.get(command[1]) or getattr(self, f"_{command[1]}")(command)
        if options.get("check"):
            done.check_returncode()
        return done

    def _ps(self, command):
        shown = [n for n, c in self.containers.items() if c["running"] or "-a" in command]
        return subprocess.CompletedProcess(command, 0, "\n".join([*shown, "somebody-elses"]), "")

    def _inspect(self, command):
        there = [self.containers[n] for n in command if n in self.containers]
        gone = [n for n in command if n.startswith("squadops-") and n not in self.containers]
        return subprocess.CompletedProcess(command, int(bool(gone)), json.dumps(there), "")

    def _logs(self, command):
        since, until = (datetime.fromisoformat(command[command.index(f) + 1]) for f in ("--since", "--until"))  # fmt: skip
        if command[-1] not in {c["Id"] for c in self.containers.values()}:
            return subprocess.CompletedProcess(command, 1, b"", b"No such container")
        out, err = (
            "".join(f"{self.stamp(at)} {said}\n" for at, said in stream if since <= at <= until)
            for stream in self.logs.get(command[-1], ([], []))
        )
        return subprocess.CompletedProcess(command, 0, out.encode(), err.encode())

    def _exec(self, command):
        sql, rows = command[-1], [[CYCLE]]
        if "select state, project_id" in sql:
            rows = [["completed", "orchard"]]
        elif "from campaigns where state <>" in sql:
            rows = [[CAMPAIGN]]
        elif "union" in sql:
            rows = [[CYCLE], [RUN], [PLAY]]
        elif "not in" in sql:
            rows = [[str(s), str(f or "")] for s, f in self.others]
        elif "from cycle_runs" in sql:
            rows = [[status, str(s or ""), str(f or "")] for status, s, f in self.runs]
        return subprocess.CompletedProcess(command, 0, "\n".join("\t".join(r) for r in rows), "")

    def fail(self, word: str, stdout="", returncode=1) -> None:
        self.answers[word] = subprocess.CompletedProcess([], returncode, stdout, "")

    # what the runtime then serves

    @property
    def window(self):
        served = FilesystemCampaignLogs(self.root / "var" / "campaign_logs")
        return asyncio.run(served.window(CAMPAIGN, CYCLE))

    def log(self, container="squadops-neo") -> str | None:
        served = FilesystemCampaignLogs(self.root / "var" / "campaign_logs")
        return asyncio.run(served.read(CAMPAIGN, CYCLE, container))

    def files(self) -> dict:
        kept = self.root / "var" / "campaign_logs"
        return {p.name: p.read_bytes() for p in kept.rglob("*") if p.is_file()}


@pytest.fixture
def box(tmp_path, monkeypatch) -> _Box:
    return _Box(tmp_path, monkeypatch)


def test_a_pass_writes_the_campaigns_own_lines_where_the_runtime_reads_them(box):
    """The wiring: from the pass, through the archive, to the runtime's own reader. Bugs caught: an
    archive written where the mount isn't, in a shape the reader refuses, with a stranger's line
    (one that says so, or one written while a stranger's cycle ran), or readable by another account
    on the box."""
    box.others = [BEFORE]
    box.write("squadops-neo", f"{STAMP}a neighbour's call", T0 - timedelta(seconds=30))
    for said in (f"run {RUN} with {PRIVATE}", "run run_ffffffffffff", "a call"):
        box.write("squadops-neo", f"{STAMP}{said}", T0 + timedelta(minutes=1))

    passed = archive.one_pass(CAMPAIGN)
    log = next(x for x in box.window.logs if x.service == "squadops-neo")

    assert box.log() == f"{STAMP}run {RUN} with {archive.REMOVED}\n{STAMP}a call\n"
    assert (log.left_out, log.credentials_removed, log.read_to) == (2, 1, ENDS + M)
    assert box.window.complete and passed == archive.Passed(True, complete=True, missed=False)
    assert oct((box.root / "var" / "campaign_logs").stat().st_mode)[-3:] == "700"
    first = len(box.commands)
    archive.one_pass(CAMPAIGN)  # nothing new: no log is read, and no credentials either
    assert {c[1] for c in box.commands[first:]} == {"exec"}


# --- the deploy's credentials, whole or not at all


def _without_env(box):
    (box.root / ".env").unlink()


def _short_of_one(box):
    there = [c for n, c in box.containers.items() if n != "squadops-neo"]
    box.fail("inspect", json.dumps(there), returncode=0)


def _with_env(env):
    def broken(box):
        there = [c | {"Config": env} for c in box.containers.values()]
        box.fail("inspect", json.dumps(there), returncode=0)

    return broken


@pytest.mark.parametrize(
    "broken",
    [
        _without_env,
        lambda box: box.fail("ps"),
        lambda box: box.fail("ps", "somebody-elses", returncode=0),
        lambda box: box.fail("inspect"),
        lambda box: box.fail("inspect", "[]", returncode=0),
        lambda box: box.fail("inspect", f'[{{"Env": ["DB_PASSWORD={PRIVATE}"', returncode=0),
        _short_of_one,
        _with_env({"Env": f"DB_PASSWORD={PRIVATE}"}),
        _with_env({"Env": [None]}),
        _with_env({}),
    ],
    ids=["no-env-file", "no-list-of-containers", "no-container", "not-inspected", "an-empty-answer",
         "an-answer-cut-short", "one-container-missing", "an-environment-that-is-a-word",
         "an-environment-with-no-words", "no-environment"],
)  # fmt: skip
def test_a_pass_that_cant_read_every_credential_writes_nothing(box, capsys, broken):
    """The review of #3666, finding 1: one container's inspection failed, its credentials were left
    out of the list, and the logs were served with them. What was archived before stays."""
    box.now = T0 + timedelta(minutes=3)
    box.runs = [("running", T0, None)]
    box.write("squadops-neo", f"{STAMP}run {RUN}", T0 + timedelta(minutes=1))
    archive.one_pass(CAMPAIGN)
    before = box.files()
    box.now += timedelta(minutes=1)
    box.write("squadops-neo", f"{STAMP}run {RUN} with {PRIVATE}", T0 + timedelta(minutes=3))
    broken(box)

    with pytest.raises(archive.DeployUnreadable) as refused:
        archive.one_pass(CAMPAIGN)

    assert box.files() == before
    assert PRIVATE not in str(refused.value) and PRIVATE not in capsys.readouterr().out


def test_a_container_removed_between_dockers_two_answers_is_no_failure(box):
    """The sandbox's containers come and go all through a cycle. Bug caught: a list that is whole
    refused, pass after pass, because of a container that is no longer there."""
    passing = {"Name": "/squadops-passing", "Id": "p", "Created": box.stamp(T0), "running": True}
    box.containers["squadops-passing"] = passing | {"Config": {"Env": []}}
    box.on_command = lambda c: c[1] == "inspect" and box.containers.pop("squadops-passing", None)

    assert archive.one_pass(CAMPAIGN).complete


def test_a_stopped_containers_credentials_are_known_too(box):
    """Docker still gives a stopped container's log. Bug caught: that log read with its container's
    credentials not on the list."""
    box.containers["squadops-neo"] |= {
        "running": False,
        "Config": {"Env": ["NEO_TOKEN=orchard-lamp-2"]},
    }
    box.write("squadops-neo", f"{STAMP}run {RUN} with orchard-lamp-2", T0 + timedelta(minutes=1))

    archive.one_pass(CAMPAIGN)

    assert box.log() == f"{STAMP}run {RUN} with {archive.REMOVED}\n"


def test_a_name_with_a_public_value_and_a_private_one_hides_the_private_one(box):
    """The review of #3666, finding 2: two containers held two values under one name, the public
    one's file made both public, and the private one was served."""
    subprocess.run(["git", "init", "-q", str(box.root)], check=True)
    (box.root / "compose.yml").write_text("the service is called orchardist\n")
    subprocess.run(["git", "-C", str(box.root), "add", "compose.yml"], check=True)
    box.containers["squadops-max"]["Config"] = {"Env": ["DB_PASSWORD=orchardist"]}
    said = f"{STAMP}run {RUN}: orchardist, {PRIVATE}"
    box.write("squadops-neo", said, T0 + timedelta(minutes=1))

    archive.one_pass(CAMPAIGN)

    assert box.log() == said.replace(PRIVATE, archive.REMOVED) + "\n"


# --- a log that couldn't be read


def _refused(box):
    box.fail("logs", b"")


def _gone(box):
    del box.containers["squadops-neo"]


def _replaced_meanwhile(box):
    """Docker's answer is of the container that was inspected, or of none. The new one may hold a
    credential made since."""

    def rebuild(command):
        if command[1] == "logs" and command[-1] == "squadops-neo-first":
            box.recreate("squadops-neo", box.now)
            box.write("squadops-neo", f"{STAMP}run {RUN} with one-made-since", box.now)

    box.on_command = rebuild


@pytest.mark.parametrize("unread", [_refused, _gone, _replaced_meanwhile])
def test_a_log_that_couldnt_be_read_is_never_a_quiet_one_and_is_asked_for_again(
    box, capsys, unread
):
    """The review of #3666, finding 3: a failed ``docker logs`` left an empty file, not lost, in a
    manifest that nothing wrote again."""
    whole = {n: dict(c) for n, c in box.containers.items()}
    box.write("squadops-neo", f"{STAMP}run {RUN}", T0 + timedelta(minutes=1))
    unread(box)

    passed = archive.one_pass(CAMPAIGN)

    assert (passed.complete, passed.missed, box.window.complete) == (False, True, False)
    assert "squadops-neo" in box.window.not_collected
    assert "squadops-neo" not in {x.service for x in box.window.logs} and box.log() is None
    assert "NOT COLLECTED" in capsys.readouterr().out

    box.answers, box.on_command, box.containers = {}, lambda c: None, whole
    box.logs["squadops-neo-first"] = ([(T0 + timedelta(minutes=1), f"{STAMP}run {RUN}")], [])
    missing, first = len(box.window.not_collected), len(box.commands)
    assert archive.one_pass(CAMPAIGN).complete
    assert (box.log(), box.window.not_collected) == (f"{STAMP}run {RUN}\n", ())
    # The logs that were whole are left alone.
    assert [c[1] for c in box.commands[first:]].count("logs") == missing


def test_a_container_that_wrote_nothing_has_an_empty_log_that_is_whole(box):
    """Bug caught: a quiet container asked again for ever, and told apart from a failure by nothing."""
    archive.one_pass(CAMPAIGN)

    assert (box.log(), box.window.complete, box.window.not_collected) == ("", True, ())


def test_what_an_earlier_pass_read_stays_when_a_later_one_cant(box):
    """Bug caught: the evidence of a cycle's first half overwritten by a failure, or shown as if it
    went to the end."""
    box.now, box.runs = T0 + timedelta(minutes=3), [("running", T0, None)]
    box.write("squadops-neo", f"{STAMP}run {RUN}", T0 + timedelta(minutes=1))
    archive.one_pass(CAMPAIGN)
    read_to = box.now - archive.SETTLED
    box.now, box.runs = WHOLE, [("completed", T0, ENDS)]
    _refused(box)

    archive.one_pass(CAMPAIGN)

    log = next(x for x in box.window.logs if x.service == "squadops-neo")
    assert (box.log(), log.read_to) == (f"{STAMP}run {RUN}\n", read_to)
    assert "squadops-neo" in box.window.not_collected and not box.window.complete


def test_what_was_read_before_a_rebuild_stays_before_the_new_containers_lines(box):
    """Docker has the old container's log no more. Bugs caught: the archive's copy of it replaced by
    the new container's few lines, or put before them once more at each pass."""
    box.now, box.runs = T0 + timedelta(minutes=2), [("running", T0, None)]
    first = [f"run {RUN} with {PRIVATE}", "run run_ffffffffffff"]
    for said in first:
        box.write("squadops-neo", f"{STAMP}{said}", T0 + timedelta(minutes=1))
    archive.one_pass(CAMPAIGN)
    box.recreate("squadops-neo", T0 + timedelta(minutes=3))
    box.write("squadops-neo", f"{STAMP}run {RUN} again", T0 + timedelta(minutes=4))

    for box.now in (T0 + timedelta(minutes=5), T0 + timedelta(minutes=6), WHOLE):
        if box.now == WHOLE:
            box.runs = [("completed", T0, ENDS)]
        archive.one_pass(CAMPAIGN)
        log = next(x for x in box.window.logs if x.service == "squadops-neo")

        assert box.log() == f"{STAMP}run {RUN} with {archive.REMOVED}\n{STAMP}run {RUN} again\n"
        assert (log.lost, log.left_out, log.credentials_removed) == (True, 1, 1)
    assert box.window.complete


def _edited(folder):
    _file(folder).write_text("added by hand\n")


def _removed(folder):
    _file(folder).unlink()


def _recorded(folder, **changes):
    """The manifest changed too, so that it records a file that isn't the archive's."""
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["files"]["squadops-neo"] |= changes
    (folder / "manifest.json").write_text(json.dumps(manifest))


def _planted(folder) -> str:
    (folder.parent / "planted").write_text("added by hand\n")
    return hashlib.sha256(b"added by hand\n").hexdigest()


def _a_link(folder):
    digest = _planted(folder)
    _file(folder).unlink()
    _file(folder).symlink_to(folder.parent / "planted")
    _recorded(folder, sha256=digest)


def _named_outside(folder):
    _recorded(folder, sha256=_planted(folder), file="../planted")


def _same_container(box):
    pass


def _rebuilt_again(box):
    box.recreate("squadops-neo", T0 + timedelta(minutes=5))
    box.write("squadops-neo", f"{STAMP}run {RUN} third", T0 + timedelta(minutes=5))


@pytest.mark.parametrize("changed", [_edited, _removed, _a_link, _named_outside])
@pytest.mark.parametrize(
    ("then", "said"), [(_same_container, "second"), (_rebuilt_again, "third"), (_refused, None)]
)
def test_a_log_changed_since_it_was_written_is_no_evidence(box, capsys, changed, then, said):
    """What Docker still holds is all there is, and the log says that it has lost the rest. Bugs
    caught: a line that somebody added to the served file, kept as if a container wrote it; a file
    from outside the folder, copied into one that a reviewer reads; and a log that has a gap, shown as
    whole."""
    folder = box.root / "var" / "campaign_logs" / CAMPAIGN / CYCLE
    box.now, box.runs = T0 + timedelta(minutes=2), [("running", T0, None)]
    box.write("squadops-neo", f"{STAMP}run {RUN} first", T0 + timedelta(minutes=1))
    archive.one_pass(CAMPAIGN)
    box.recreate("squadops-neo", T0 + timedelta(minutes=3))
    box.write("squadops-neo", f"{STAMP}run {RUN} second", T0 + timedelta(minutes=3))
    box.now = T0 + timedelta(minutes=4)
    archive.one_pass(CAMPAIGN)
    assert box.log() == f"{STAMP}run {RUN} first\n{STAMP}run {RUN} second\n"
    changed(folder)
    then(box)
    box.now, box.runs = WHOLE, [("completed", T0, ENDS)]

    archive.one_pass(CAMPAIGN)

    lost = {x.service: x.lost for x in box.window.logs}
    assert box.log() == (said and f"{STAMP}run {RUN} {said}\n")
    # Nothing more can be read of a log that is lost, so its window can be complete.
    assert (lost.get("squadops-neo"), box.window.complete) == (
        (True, True) if said else (None, False)
    )
    assert "squadops-neo's log isn't as it was written" in capsys.readouterr().out


def test_a_final_log_that_was_changed_is_read_from_docker_again(box):
    """A final log is left alone while its window waits for another container's. Bug caught: the
    manifest naming a changed file for good, which no reader is given."""
    said = f"{STAMP}run {RUN}"
    box.write("squadops-neo", said, T0 + timedelta(minutes=1))
    waited_for = box.containers.pop("squadops-max")
    archive.one_pass(CAMPAIGN)
    _edited(box.root / "var" / "campaign_logs" / CAMPAIGN / CYCLE)
    box.containers["squadops-max"] = waited_for

    archive.one_pass(CAMPAIGN)

    log = next(x for x in box.window.logs if x.service == "squadops-neo")
    assert (box.log(), log.lost, box.window.complete) == (f"{said}\n", False, True)


# --- a pass that is stopped (the review of 2026-12-26)


class _Stopped(BaseException):
    """The process killed, or the power cut."""


@contextlib.contextmanager
def _stopped_before(act: int | str):
    """A pass that ends just before one of its changes to the names in the folder: the ``act``-th, or
    the first that starts with ``act``."""
    acts: list[str] = []

    def stopping(word, real):
        def change(*paths):
            acts.append(f"{word} {Path(paths[-1]).name}")
            if len(acts) - 1 == act or (isinstance(act, str) and acts[-1].startswith(act)):
                raise _Stopped
            return real(*paths)

        return change

    with pytest.MonkeyPatch.context() as patched:
        for word in ("replace", "unlink"):
            patched.setattr(os, word, stopping(word, getattr(os, word)))
        with pytest.raises(_Stopped):
            yield


def _served(root) -> dict[str, str | None]:
    """Every container's log as the runtime serves it. It refuses one that isn't its manifest's."""
    logs = FilesystemCampaignLogs(root)
    return {c: asyncio.run(logs.read(CAMPAIGN, CYCLE, c)) for c in archive.CONTAINERS}


LOGS = len(archive.CONTAINERS)


@pytest.mark.parametrize("again", [False, True], ids=["once", "twice"])
@pytest.mark.parametrize(
    "act",
    range(2 * LOGS + 1),
    ids=[
        *(f"before-log-{n}-is-in-place" for n in range(LOGS)),
        "before-the-manifest",
        *(f"before-old-log-{n}-is-removed" for n in range(LOGS)),
    ],
)
def test_a_pass_stopped_anywhere_loses_nothing_that_was_published(tmp_path, act, again):
    """The review of 2026-12-26: a rebuild took the first container's log from Docker, and a pass that
    had replaced the file and not the manifest took it from the archive. Bugs caught: that; a file
    removed while the manifest still names it; what was kept, there twice; and what a stopped pass
    left, there for ever."""
    root, folder = tmp_path / CAMPAIGN, tmp_path / CAMPAIGN / CYCLE
    first, second = f"{STAMP}run {RUN} first\n", f"{STAMP}run {RUN} second\n"
    running = archive.cycle_window(CYCLE, [("running", T0, None)])
    ended = archive.cycle_window(CYCLE, [("completed", T0, T0 + timedelta(minutes=5))])
    rebuilt = T0 + timedelta(minutes=1)
    _archived(root, running, first)

    with _stopped_before(act):
        _archived(root, ended, second, created=rebuilt)
    published = first if act <= LOGS else first + second
    assert _served(tmp_path) == dict.fromkeys(archive.CONTAINERS, published)
    if again:
        with _stopped_before("replace manifest.json"):
            _archived(root, ended, second, created=rebuilt)
        assert _served(tmp_path) == dict.fromkeys(archive.CONTAINERS, published)

    manifest = _archived(root, ended, second, created=rebuilt)

    assert _served(tmp_path) == dict.fromkeys(archive.CONTAINERS, first + second)
    assert (manifest["complete"], manifest["lost"]) == (True, sorted(archive.CONTAINERS))
    named = {log["file"] for log in manifest["files"].values()}
    assert {p.name for p in folder.iterdir()} == {"manifest.json", *named}


def test_a_manifest_is_published_once_all_it_names_is_on_the_disk(tmp_path, monkeypatch):
    """Bug caught: a power cut that keeps the new manifest, and loses a file that it names or the one
    before it, because the disk was given them in another order."""
    monkeypatch.setattr(archive, "CONTAINERS", ("squadops-neo",))
    window = archive.cycle_window(CYCLE, [("running", T0, None)])
    _archived(tmp_path, window, f"{STAMP}run {RUN}\n")
    folder, done = tmp_path / CYCLE, []
    old = _file(folder).name

    def noted(word, real):
        def act(*of):
            if word == "fsync":
                there = {p.stat().st_ino: p.name for p in (folder, *folder.iterdir())}
                done.append(f"fsync {there[os.fstat(of[0]).st_ino]}")
            else:
                done.append(f"{word} {Path(of[-1]).name}")
            return real(*of)

        return act

    for word in ("fsync", "replace", "unlink"):
        monkeypatch.setattr(os, word, noted(word, getattr(os, word)))
    _archived(tmp_path, window, f"{STAMP}run {RUN} and more\n")

    new = _file(folder).name
    assert new != old and done == [
        f"fsync {new}.part", f"replace {new}", f"fsync {CYCLE}",
        "fsync manifest.json.part", "replace manifest.json", f"fsync {CYCLE}",
        f"unlink {old}",
    ]  # fmt: skip


def test_only_what_the_script_left_itself_is_removed_and_from_a_complete_window_too(box):
    """No pass writes a complete window again. Bugs caught: what its last pass left when it was stopped,
    there for ever and in the Release's records; and somebody's own file removed with it."""
    folder = box.root / "var" / "campaign_logs" / CAMPAIGN / CYCLE
    box.now, box.runs = T0 + timedelta(minutes=2), [("running", T0, None)]
    archive.one_pass(CAMPAIGN)
    box.write("squadops-neo", f"{STAMP}run {RUN}", T0 + timedelta(minutes=1))
    box.now, box.runs = WHOLE, [("completed", T0, ENDS)]
    with _stopped_before("unlink"):
        archive.one_pass(CAMPAIGN)
    theirs = {"notes.txt", "squadops-neo.log", "squadops-neo.copy.log", "others.part"}
    left = {
        f"squadops-neo.{'0' * 16}.log.part",
        f"squadops-max.{'1' * 16}.log",
        "manifest.json.part",
    }
    for name in theirs | left:
        (folder / name).write_text("left here\n")
    assert box.window.complete

    archive.one_pass(CAMPAIGN)

    named = {_file(folder, c).name for c in archive.CONTAINERS}
    assert {p.name for p in folder.iterdir()} == {"manifest.json", *named, *theirs}
    assert box.log() == f"{STAMP}run {RUN}\n"


# --- a window's end, and the moment a pass reads up to


@pytest.mark.parametrize(
    "now",
    [ENDS + timedelta(seconds=1), ENDS + M + archive.SETTLED, WHOLE - timedelta(seconds=1)],
    ids=["at-its-runs-end", "at-its-own-end", "before-its-last-entries-can-be-decided"],
)
def test_a_window_is_final_only_when_its_last_margin_is_over(box, now):
    """The review of #3666, finding 4: a window archived two minutes before its declared end was
    never read again. And a neighbour that starts just after it takes entries from its end."""
    box.now = now
    assert not archive.one_pass(CAMPAIGN).complete
    assert {x.read_to for x in box.window.logs} == {min(now - archive.SETTLED, ENDS + M)}
    box.write("squadops-neo", f"{STAMP}run {RUN} replied", ENDS + timedelta(seconds=90))
    box.write("squadops-neo", f"{STAMP}a call before the neighbour's run", ENDS + M)
    box.others = [(ENDS + M + timedelta(seconds=119), None)]
    box.now = WHOLE

    assert archive.one_pass(CAMPAIGN).complete
    assert box.log() == f"{STAMP}run {RUN} replied\n"


def test_nothing_written_after_the_registry_was_asked_is_taken_as_the_campaigns(box):
    """The review of #3666, judgement 1. Bug caught: a neighbour that starts between the two
    readings isn't in the first one, and its lines, which name nothing, are in the second."""
    box.now, box.runs = T0 + timedelta(minutes=3), [("running", T0, None)]
    box.write("squadops-neo", f"{STAMP}a call of ours", T0 + timedelta(minutes=1))
    started = box.now + timedelta(seconds=1)

    def a_neighbour_starts(command):
        if command[1] == "logs" and not box.others:
            box.now, box.others = started + timedelta(seconds=9), [(started, None)]
            box.write("squadops-neo", f"{STAMP}a neighbour's call", started)

    box.on_command = a_neighbour_starts

    for _ in range(2):  # the second pass knows of the neighbour
        archive.one_pass(CAMPAIGN)
        assert box.log() == f"{STAMP}a call of ours\n"


def test_an_entry_between_two_runs_waits_until_a_neighbours_start_would_show(box):
    """Bug caught: a neighbour's dispatch, logged a moment before its run starts, served in the
    minutes until it does."""
    said, gap = f"{STAMP}a dispatch", T0 + timedelta(minutes=10)
    box.runs = [("completed", T0, T0 + timedelta(minutes=5)), ("queued", None, None)]
    box.write("squadops-neo", said, gap)

    for box.now, kept in ((gap + M, ""), (gap + M + archive.SETTLED, f"{said}\n")):
        archive.one_pass(CAMPAIGN)
        assert box.log() == kept


def test_a_line_of_one_stream_never_joins_an_entry_of_the_other(box):
    """Docker gives a container's output and then its error output. A window can open in the middle
    of a traceback. Bug caught: that tail, a neighbour's, kept as part of our last access line."""
    box.others = [BEFORE]
    at = T0 - timedelta(seconds=30)
    ours = f'INFO:     10.0.0.9:51000 - "GET /api/v1/campaigns/{CAMPAIGN} HTTP/1.1" 200 OK'
    box.write("squadops-neo", ours, T0 + timedelta(minutes=1))
    box.write("squadops-neo", "ValueError: the neighbour's gate", at, error=True)

    archive.one_pass(CAMPAIGN)

    assert box.log() == f"{ours}\n"


# --- following


def test_following_goes_on_past_a_failed_pass_and_ends_when_the_logs_are_whole(
    box, monkeypatch, capsys
):
    """Bugs caught: a campaign's archive ended for good by one bad moment of Docker's or Postgres's,
    and the last cycle's end left out because the campaign had closed."""
    box.now = ENDS + timedelta(seconds=1)
    troubles = [
        lambda: box.fail("inspect"),
        lambda: box.answers.update(exec=subprocess.CompletedProcess([], 1, "", "")),
        lambda: None,
        lambda: setattr(box, "now", WHOLE),
    ]
    slept: list[int] = []

    def sleep(seconds):
        slept.append(seconds)
        box.answers = {}
        troubles.pop(0)()

    monkeypatch.setattr(archive.time, "sleep", sleep)

    assert archive.main([CAMPAIGN, "--follow", "--interval", "7"]) == 0
    assert box.window.complete and slept == [7] * 4 and not troubles
    assert capsys.readouterr().out.count("nothing was archived on this pass") == 2


def test_following_a_long_closed_campaign_with_a_missing_log_ends_and_says_so(box, monkeypatch):
    """Bug caught: a script that never ends, for a container that will never be there."""
    _gone(box)
    monkeypatch.setattr(archive, "_open_campaigns", list)
    monkeypatch.setattr(archive.time, "sleep", lambda _s: pytest.fail("went on"))

    assert archive.main([CAMPAIGN, "--follow"]) == 1
    assert archive.main([CAMPAIGN]) == 1


def test_a_pass_waits_for_the_one_already_writing(tmp_path, monkeypatch):
    """The host unit and a hand-started archive can run together. Bug caught: one removing the logs
    that the other is about to name."""
    monkeypatch.setattr(archive, "REPO", tmp_path)
    ran = threading.Event()
    monkeypatch.setattr(archive, "_one_pass", lambda *_: ran.set())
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
    done = archive.Passed(closed=False, complete=False, missed=False)
    monkeypatch.setattr(archive, "one_pass", lambda c: passed.append(c) or done)

    assert archive.main(["--open"]) == 0
    assert passed == ["cmp_a", "cmp_b"]


def test_one_campaigns_failed_pass_doesnt_end_the_others(monkeypatch):
    """The host unit's own way in. Bug caught: every campaign after the one that failed left with no
    archive, and the whole service with it."""
    passed: list[str] = []

    def one_pass(campaign_id):
        passed.append(campaign_id)
        raise archive.DeployUnreadable("no")

    def sleep(_seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(archive, "_open_campaigns", lambda: ["cmp_a", "cmp_b"])
    monkeypatch.setattr(archive, "one_pass", one_pass)
    monkeypatch.setattr(archive.time, "sleep", sleep)

    with contextlib.suppress(KeyboardInterrupt):
        archive.main(["--open", "--follow"])

    assert passed == ["cmp_a", "cmp_b"]
