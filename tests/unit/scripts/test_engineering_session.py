"""The host's side of an engineering session (SIP-0120 phase 2, #3913).

What bug would this catch? A machine whose code under test writes a file outside its evidence on the host, or
fills the host's disk, or leaves something that stops root's closing step and with it every later session; a
builder who does with a session what only its holder may; a request that opens one it shouldn't; a refusal
that leaves the box held; and limits of the service that are smaller than the machine they hold. That a
machine starts, can't reach the host and leaves nothing is shown on a real one, by
``scripts/dev/prove_engineering_sessions.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FILES = ROOT / "infra" / "engineering-session"
SCRIPTS = ROOT / "scripts" / "dev"
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS / "engineering_session")]
import build_image  # noqa: E402
import gate  # noqa: E402
import layout  # noqa: E402
import root_steps  # noqa: E402
import session  # noqa: E402
import test_session as client  # noqa: E402

COMMIT = "a" * 40


# -- what the machine sends ------------------------------------------------------------------------


def _tar(*members: tuple[tarfile.TarInfo, bytes]) -> io.BytesIO:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for info, content in members:
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    out.seek(0)
    return out


def _file(name: str, content: bytes = b"{}") -> tuple[tarfile.TarInfo, bytes]:
    return tarfile.TarInfo(name), content


def _link(name: str, to: str, kind: bytes = tarfile.SYMTYPE) -> tuple[tarfile.TarInfo, bytes]:
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, to
    return info, b""


@pytest.mark.parametrize(
    "member",
    [
        _file("../evidence.json"),
        _file("./../evidence.json"),
        _file("abc/../../evidence.json"),
        _file("/etc/evidence.json"),
        _file("abc/logs/../../evidence.json"),
        _file("abc/run.sh"),
        _link("abc/evidence.json", "/etc/shadow"),
        _link("abc/evidence.json", "abc/summary.md", tarfile.LNKTYPE),
        _link("abc", "/etc"),
    ],
    ids=lambda m: f"{m[0].name} {m[0].linkname}".strip(),
)
def test_what_isnt_an_expected_plain_file_stays_out_and_is_named(tmp_path, member):
    into = tmp_path / "evidence"
    into.mkdir()

    seen = session.take_out(_tar(member, _file("abc/summary.md", b"fine")), into, 10, 1000)

    assert [str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()] == [
        "evidence/abc/summary.md"
    ]
    assert seen["left"] == [ascii(member[0].name)]


def test_a_file_that_is_too_big_is_left_and_too_much_of_everything_breaks_off(
    tmp_path, monkeypatch
):
    """Bug caught: the machine fills the host's disk through its evidence."""
    monkeypatch.setattr(session, "FILE_BYTES", 1000)
    big = _file("abc/cycle.json", b"x" * 1001)
    assert session.take_out(_tar(big, _file("abc/summary.md")), tmp_path, 10, 5000) == {
        "files": 1,
        "bytes": 2,
        "left": ["'abc/cycle.json'"],
    }

    monkeypatch.setattr(session, "ALL_BYTES", 4096)
    many = [_file(f"n{i}/summary.md", b"y" * 900) for i in range(20)]
    seen = session.take_out(_tar(*many), tmp_path, 100, 100_000)
    assert "broke_off" in seen and seen["files"] < 5


def test_a_file_with_holes_is_left(tmp_path):
    """Bug caught: a few bytes on their way, and megabytes on the host's disk."""
    info = tarfile.TarInfo("GNUSparseFile.0/summary.md")
    info.pax_headers = {
        "GNU.sparse.major": "1",
        "GNU.sparse.minor": "0",
        "GNU.sparse.name": "abc/summary.md",
        "GNU.sparse.realsize": "5000000",
    }

    seen = session.take_out(
        _tar((info, b"1\n4999999\n1\n".ljust(512, b"\0") + b"x")), tmp_path, 9, 10**8
    )

    assert (seen["files"], seen["left"]) == (0, ["'abc/summary.md'"])
    assert list(tmp_path.iterdir()) == []


def test_a_size_below_nothing_gives_no_room(tmp_path):
    """Bug caught: a size that the machine made up is taken off what was used, and the limit is gone."""
    info = tarfile.TarInfo("abc/summary.md")
    info.pax_headers = {"GNU.sparse.realsize": str(-(2**40))}
    members = [(info, b"x" * 3000), _file("abc/cycle.json", b"y" * 3000)]

    seen = session.take_out(_tar(*members), tmp_path, 9, 2000)

    assert (seen["files"], seen["bytes"]) == (0, 0)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


async def test_many_resets_share_one_limit_and_the_last_try_still_has_room(places, monkeypatch):
    """Bug caught: each reset adds its evidence to the host's disk, without an end."""
    monkeypatch.setattr(session, "ALL_BYTES", 40_000)
    here = _Session(root_steps.Config.read(), _opened(), lambda words: None)
    stream = places / "stream.tar"
    stream.write_bytes(_tar(_file("abc/summary.md", b"x" * 4000)).getvalue())
    monkeypatch.setattr(session.machine, "guest_command", lambda *a: ["cat", str(stream)])

    for _ in range(20):
        here.machines += 1
        await session.Session.take_evidence(here, last=False)
    here.machines += 1
    await session.Session.take_evidence(here)

    kept = sorted(p.parts[-3] for p in session.EVIDENCE.rglob("summary.md"))
    assert sum(p.stat().st_size for p in session.EVIDENCE.rglob("summary.md")) <= 40_000
    assert "machine-21" in kept and "machine-20" not in kept


def test_an_answer_that_isnt_a_tar_breaks_off(tmp_path):
    assert session.take_out(io.BytesIO(b"Connection closed"), tmp_path, 9, 99)["files"] == 0


# -- who may do what with a session ----------------------------------------------------------------


@pytest.fixture
def places(monkeypatch, tmp_path):
    """The host's folders, in ``tmp_path``, with two builders listed."""
    for name in ("records", "asked", "work", "work/machine", "builders", "image", "run"):
        (tmp_path / name).mkdir()
    for name in ("builder-a", "builder-b"):
        (tmp_path / "builders" / f"{name}.pub").write_text("ssh-ed25519 AAAA\n")
    (tmp_path / "config.toml").write_bytes((FILES / "config.toml").read_bytes())
    (tmp_path / "image" / "image.json").write_text('{"version": "v1"}')
    there = {
        "OPEN": tmp_path / "records" / "open.json",
        "RECORDS": tmp_path / "records",
        "REFUSED": tmp_path / "records" / "refused.json",
        "UNTOLD": tmp_path / "records" / "untold",
        "WORK": tmp_path / "work",
        "ASKED": tmp_path / "asked",
        "REQUEST": tmp_path / "asked" / "request.json",
        "MACHINE": tmp_path / "work" / "machine",
        "EVIDENCE": tmp_path / "work" / "evidence",
        "FACTS": tmp_path / "work" / "facts.jsonl",
        "CONTROL": tmp_path / "run" / "control.sock",
        "BUILDERS": tmp_path / "builders",
        "IMAGE_FACTS": tmp_path / "image" / "image.json",
        "HOME": tmp_path,
    }
    for module in (root_steps, session, gate):
        for name, path in there.items():
            if hasattr(module, name):
                monkeypatch.setattr(module, name, path)
    config = layout.Config.read(tmp_path / "config.toml")
    monkeypatch.setattr(root_steps.Config, "read", classmethod(lambda cls: config))
    monkeypatch.setattr(root_steps, "builders", lambda: layout.builders(tmp_path / "builders"))
    return tmp_path


def _opened(hours: float = 1) -> dict:
    at = layout.now()
    return {
        "session_id": "ses_1",
        "builder": "builder-a",
        "opened_at": at.isoformat(),
        "ends_at": (at + timedelta(hours=hours)).isoformat(),
    }


class _Session(session.Session):
    """The session as it runs, but for the machine: that is a real one's to show."""

    async def start_machine(self) -> None:
        self.machines += 1

    async def stop_machine(self) -> None: ...

    async def take_evidence(self, last: bool = True) -> None:
        self.fact("evidence_taken", number=self.machines)

    def way_in(self) -> dict[str, str]:
        return {}


async def _ask(at: Path, builder: str, what: str, **more) -> dict:
    reader, writer = await asyncio.open_unix_connection(at)
    writer.write(json.dumps({"builder": builder, "do": what, **more}).encode() + b"\n")
    writer.write_eof()
    said = json.loads(await reader.read())
    writer.close()
    return said


@pytest.fixture
async def running(places):
    here = _Session(root_steps.Config.read(), _opened(), lambda words: None)
    server = await asyncio.start_unix_server(here.answer, places / "run" / "control.sock")
    yield here, places / "run" / "control.sock"
    server.close()


@pytest.mark.parametrize(
    "asked",
    [
        {"what": "send", "commit": COMMIT},
        {"what": "reset"},
        {"what": "hand-over", "to": "builder-b"},
        {"what": "close"},
        {"what": "connect"},
    ],
    ids=lambda a: a["what"],
)
async def test_only_the_builder_who_has_the_session_uses_it(running, asked):
    here, at = running

    said = await _ask(at, "builder-b", **asked)

    assert said["refused"].startswith("builder-a has this session")
    assert (here.holder, here.machines, here.ending.done()) == ("builder-a", 0, False)


async def test_a_hand_over_shuts_the_earlier_builder_out_and_moves_no_end(running):
    here, at = running
    ends = here.ends_at

    assert (await _ask(at, "builder-a", "hand-over", to="nobody"))["refused"]
    assert await _ask(at, "builder-a", "hand-over", to="builder-b") == {"held_by": "builder-b"}

    assert "refused" in await _ask(at, "builder-a", "reset")
    said = await _ask(at, "builder-b", "reset")
    assert (said["ends_at"], here.ends_at) == (ends.isoformat(), ends)
    # The host's own record of who did what, refusals included.
    facts = [json.loads(line) for line in session.FACTS.read_text().splitlines()]
    assert [
        (f["do"], f["by"], f.get("to"), f["refused"] is None)
        for f in facts
        if f["what"] == "command"
    ] == [
        ("hand-over", "builder-a", "nobody", False),
        ("hand-over", "builder-a", "builder-b", True),
        ("reset", "builder-a", None, False),
        ("reset", "builder-b", None, True),
    ]


async def test_one_commit_is_sent_at_a_time(running):
    """Bug caught: each of many uploads holds half a gigabyte on the host's disk, and none is counted."""
    _, at = running
    reader, writer = await asyncio.open_unix_connection(at)
    writer.write(
        json.dumps({"builder": "builder-a", "do": "send", "commit": COMMIT}).encode() + b"\n"
    )
    assert json.loads(await reader.readline()) == {}  # now the bundle may follow

    assert "another commit" in (await _ask(at, "builder-a", "send", commit=COMMIT))["refused"]

    writer.write_eof()
    assert "isn't a git bundle" in json.loads(await reader.readline())["refused"]
    assert "another commit" not in (await _ask(at, "builder-a", "send", commit="x"))["refused"]


async def test_a_refused_sender_doesnt_wait_for_its_own_input(running, monkeypatch):
    """Bug caught: a builder without the session starts `send`, sends nothing, and its process stays until no other
    builder can sign in."""
    read, write = os.pipe()
    with os.fdopen(read, "rb") as nothing_comes:
        monkeypatch.setattr(gate.sys, "stdin", io.TextIOWrapper(nothing_comes))
        asked = {"builder": "builder-b", "do": "send", "commit": COMMIT}
        said = await asyncio.wait_for(asyncio.to_thread(gate.ask, asked, True), 10)
        os.close(write)

    assert said["refused"].startswith("builder-a has this session")


async def test_commands_without_end_dont_push_the_rest_out_of_the_record(running, monkeypatch):
    """Bug caught: refused commands fill the facts past what root reads, and with them goes what was sent."""
    here, at = running
    monkeypatch.setattr(session, "COMMANDS", 3)

    for _ in range(10):
        await _ask(at, "builder-b", "reset")

    assert (here.commands, len(session.FACTS.read_text().splitlines())) == (10, 3)


@pytest.mark.parametrize(
    "words", [b"not json\n", b"{}\n", b'{"builder": "builder-a", "do": "rm"}\n', b""]
)
async def test_a_request_that_cant_be_read_is_refused_and_the_session_goes_on(running, words):
    here, at = running
    reader, writer = await asyncio.open_unix_connection(at)
    writer.write(words)
    writer.write_eof()

    assert "refused" in json.loads(await reader.read())
    assert (await _ask(at, "builder-a", "status"))["held_by"] == "builder-a"


# -- a builder's words -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "words",
    [
        "", "bash", "status; id", "open 3 4", "open -1", "open 1e9", "open $(id)", "send HEAD",
        f"send {COMMIT} x", "send ../../x", "hand-over ../x", "hand-over Builder", "close 'x", "gate a",
    ],
)  # fmt: skip
def test_anything_but_the_commands_is_refused(words):
    with pytest.raises(layout.Refused, match="there is: open"):
        gate.parse(words)


@pytest.mark.parametrize(
    ("words", "asked"),
    [
        ("open", ("open", None)),
        ("open 0.5", ("open", "0.5")),
        (f"send {COMMIT}", ("send", COMMIT)),
        ("hand-over builder-b", ("hand-over", "builder-b")),
        ("connect", ("connect", None)),
    ],
)
def test_the_commands_are_read(words, asked):
    assert gate.parse(words) == asked


# -- root's side -----------------------------------------------------------------------------------


@pytest.fixture
def host(places, monkeypatch):
    """Root's steps on a host with room, whose runtime says what ``answers`` holds for a path's last word."""
    if sys.platform != "linux":
        pytest.skip("root's steps use Linux's own tools")
    answers = {"engineering-session": (200, {}), "close": (200, {})}
    asked: list[tuple[str, dict]] = []

    def runtime(path, body):
        asked.append((path.rpartition("/")[2], body))
        return answers[path.rpartition("/")[2]]

    me = type("Me", (), {"pw_uid": os.getuid(), "pw_gid": os.getgid()})
    monkeypatch.setattr(root_steps.pwd, "getpwnam", lambda name: me)
    monkeypatch.setattr(root_steps, "ask_runtime", runtime)
    monkeypatch.setattr(root_steps, "host_has_room", lambda config: None)
    monkeypatch.setattr(root_steps, "end_processes", lambda: None)
    monkeypatch.setattr(root_steps, "the_accounts_processes", list)
    monkeypatch.setattr(root_steps, "load_network_rules", lambda: None)
    monkeypatch.setattr(root_steps, "is_up", lambda unit: False)
    # As setup.sh installs it: these files in one folder, and nothing else of the repository.
    monkeypatch.setattr(root_steps, "PROGRAMS", places / "opt")
    (places / "opt").mkdir()
    for program in (
        *(SCRIPTS / "engineering_session").glob("*.py"),
        SCRIPTS / "secret_patterns.py",
    ):
        shutil.copy(program, places / "opt")
    return type("Host", (), {"answers": answers, "asked": asked, "at": places})


def _request(host, **changes) -> None:
    body = {"builder": "builder-a", "hours": "2", "asked_at": layout.now().isoformat(), **changes}
    (host.at / "asked" / "request.json").write_text(json.dumps(body))


def _refusal(host) -> str:
    return json.loads((host.at / "records" / "refused.json").read_text())["why"]


def test_a_session_opens_with_an_end_that_root_wrote_and_the_runtime_knows(host):
    _request(host)

    assert root_steps.before() == 0

    opened = json.loads((host.at / "records" / "open.json").read_text())
    assert opened["builder"] == "builder-a"
    ((path, told),) = host.asked
    assert (path, told["session_id"], told["holder"]) == (
        "engineering-session", opened["session_id"], "builder-a",
    )  # fmt: skip
    assert told["ends_at"] == opened["ends_at"]
    assert not (host.at / "asked" / "request.json").exists()  # one request opens one session


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"builder": "somebody"}, "no such builder"),
        ({"builder": ["builder-a"]}, "no such builder"),
        ({"hours": "13"}, "at most 12"),
        ({"hours": "nan"}, "at most 12"),
        ({"hours": "0"}, "at most 12"),
        ({"asked_at": "2026-12-29T00:00:00+00:00"}, "an old one"),
        ({"asked_at": "yesterday"}, "can't be read"),
    ],
)
def test_a_request_that_shouldnt_open_one_doesnt(host, changes, why):
    _request(host, **changes)

    assert root_steps.before() == 1
    assert why in _refusal(host)
    assert host.asked == []
    assert not (host.at / "records" / "open.json").exists()


def test_root_doesnt_follow_a_link_that_the_account_left_as_its_request(host):
    """Bug caught: root reads another file in the account's name, and its words come back in the refusal."""
    secret = host.at / "secret.json"
    secret.write_text('{"hours": "the secret"}')
    (host.at / "asked" / "request.json").symlink_to(secret)

    assert root_steps.before() == 1
    assert "the secret" not in _refusal(host)
    assert secret.exists()


def test_a_refusal_of_the_runtimes_leaves_nothing_open(host):
    """Bug caught: a protected Campaign is live, the session is refused, and root's own record says it's open."""
    words = {"error": {"code": "ENGINEERING_SESSION_REFUSED", "message": "cmp_1 needs the box"}}
    host.answers["engineering-session"] = (409, words)
    _request(host)

    assert (root_steps.before(), root_steps.after()) == (1, 0)
    assert "cmp_1 needs the box" in _refusal(host)
    assert [path for path, _ in host.asked] == ["engineering-session"]
    assert not (host.at / "records" / "open.json").exists()


def test_a_runtime_that_didnt_answer_is_a_refusal_and_is_told_that_it_is_over(host):
    """Bug caught: the runtime wrote the session and its answer was lost, so the box reads as used for hours."""
    host.answers["engineering-session"] = (0, {"reason": "timed out"})
    _request(host)

    assert root_steps.before() == 1
    root_steps.after()

    assert [path for path, _ in host.asked] == ["engineering-session", "close"]
    assert not (host.at / "records" / "open.json").exists()


def test_what_a_restart_of_the_host_left_is_settled_before_the_next_session(host):
    """Bug caught: a disk of 40 GB stays, and the runtime isn't told that the session is over."""
    (host.at / "records" / "open.json").write_text(json.dumps(_opened()))
    (host.at / "work" / "machine" / "disk.qcow2").write_bytes(b"x")
    host.answers["close"] = (0, {"reason": "refused"})
    _request(host)

    assert root_steps.before() == 0

    record = json.loads((host.at / "records" / "ses_1" / "record.json").read_text())
    assert "host went down" in record["ended_because"]
    assert (record["left_behind"], list((host.at / "work").iterdir())) == ([], [])
    # Not told at once, and again before the next one opened.
    assert [(p, b["session_id"]) for p, b in host.asked][:2] == [("close", "ses_1")] * 2


def test_the_record_holds_the_evidence_with_its_checksums_and_what_looks_like_a_credential(host):
    _request(host)
    root_steps.before()
    folder = host.at / "work" / "evidence" / "machine-1" / "abc"
    folder.mkdir(parents=True)
    (folder / "summary.md").write_text("fine")
    (folder / "notes.md").write_text("-----BEGIN OPENSSH PRIVATE KEY-----")
    (folder / "cycle.json").symlink_to("/etc/passwd")
    (folder / "run.sh").write_text("")
    (host.at / "work" / "facts.jsonl").write_text(
        '{"what": "ending", "why": "closed by builder-a"}\n{"wh'
    )

    assert root_steps.after() == 0

    (record,) = [json.loads(p.read_text()) for p in (host.at / "records").glob("ses_*/record.json")]
    rows = {Path(e["file"].strip("'")).name: e for e in record["evidence"]}
    assert (record["ended_because"], record["went_wrong"]) == ("closed by builder-a", [])
    for name in ("cycle.json", "run.sh"):
        assert "left_out" in rows[name] and "sha256" not in rows[name]
    assert rows["notes.md"]["looks_like_a_credential"] == ["private key"]
    assert rows["summary.md"]["looks_like_a_credential"] == []


def _deep(work: Path) -> None:
    here = os.getcwd()
    os.chdir(work)
    for _ in range(1500):
        os.mkdir("d")
        os.chdir("d")
    os.chdir(here)


@pytest.mark.parametrize(
    "trap",
    [
        lambda work: (work / "facts.jsonl").write_text("1\n"),
        lambda work: (work / "facts.jsonl").write_text('{"what": "ending"}\n{"what": ["x"]}\n'),
        lambda work: (work / "facts.jsonl").write_text("[" * 100_000 + "\n"),
        lambda work: (work / "facts.jsonl").write_text('{"what": "disk_deleted", "bytes": "x"}\n'),
        lambda work: (work / "facts.jsonl").symlink_to("/dev/zero"),
        lambda work: (work / "facts.jsonl").mkdir(),
        lambda work: (work / "evidence").symlink_to("/"),
        lambda work: (work / "evidence").write_text("no folder"),
        lambda work: os.mkfifo(work / "evidence"),
        lambda work: [(work / f"{i:0240}").touch() for i in range(9000)],
        _deep,
    ],
    ids=["a number", "no reason", "nested", "no number", "a link", "a folder", "evidence is a link",
         "evidence is a file", "evidence is a pipe", "many names", "deep folders"],
)  # fmt: skip
def test_nothing_that_was_left_stops_the_end_or_the_next_session(host, trap):
    """Bug caught: code that broke out leaves one bad line, root's step fails on it, and so does each `open`
    after it, with the runtime's record still held."""
    _request(host)
    root_steps.before()
    trap(host.at / "work")

    assert root_steps.after() == 0

    (record,) = [json.loads(p.read_text()) for p in (host.at / "records").glob("ses_*/record.json")]
    assert (record["left_behind"], list((host.at / "work").iterdir())) == ([], [])
    assert not any("sha256" in row for row in record["evidence"])
    assert [path for path, _ in host.asked] == ["engineering-session", "close"]
    _request(host)
    assert root_steps.before() == 0


def test_a_step_that_goes_wrong_is_written_down_and_the_rest_runs(host, monkeypatch):
    def broken(*_):
        raise OSError("the disk says no")

    _request(host)
    root_steps.before()
    (host.at / "work" / "machine").mkdir()
    monkeypatch.setattr(root_steps, "clear_work", broken)

    assert root_steps.after() == 1  # the unit shows as failed

    (record,) = [json.loads(p.read_text()) for p in (host.at / "records").glob("ses_*/record.json")]
    assert record["went_wrong"] == ["deleting it: OSError: the disk says no"]
    assert record["left_behind"] == [repr(str(host.at / "work" / "machine"))]
    assert host.asked[-1][0] == "close"


def test_a_text_that_keeps_the_search_busy_ends_it_and_is_marked(host, monkeypatch):
    """Bug caught: a pattern needs hours for such a text, and no session opens meanwhile."""
    monkeypatch.setattr(root_steps, "LOOK_SECONDS", 1)
    _request(host)
    root_steps.before()
    folder = host.at / "work" / "evidence" / "machine-1" / "abc"
    folder.mkdir(parents=True)
    (folder / "summary.md").write_text("eyJaaaaaaaa-" * 500_000)

    assert root_steps.after() == 0

    (record,) = [json.loads(p.read_text()) for p in (host.at / "records").glob("ses_*/record.json")]
    (row,) = record["evidence"]
    assert ("sha256" in row, row["looks_like_a_credential"]) == (True, None)
    assert "`look` broke off" in record["went_wrong"][0]


@pytest.mark.parametrize(
    "said",
    [
        b'{"file": "../../etc/cron.d/x", "size": 1}\nx',
        b'{"file": "machine-1/abc/run.sh", "size": 1}\nx',
        b'{"file": "machine-1/abc/notes.md", "size": 999999999999}\nx',
        b'{"file": "machine-1/abc/notes.md", "size": -1}\nx',
        b'{"file": "machine-1/abc/notes.md", "size": 5}\nx',
    ],
)
def test_root_checks_what_it_is_handed(host, monkeypatch, said):
    """Bug caught: whoever took the account over names a file of root's, and root writes it."""

    @contextlib.contextmanager
    def handed(what, folder, seconds):
        yield io.BytesIO(said)

    monkeypatch.setattr(root_steps, "as_the_account", handed)
    kept: list = []

    with pytest.raises(layout.Refused):
        root_steps.keep_evidence(host.at / "records" / "ses_1" / "evidence", kept)

    assert kept == []
    assert list((host.at / "records").rglob("*")) == []


@pytest.mark.parametrize(("owner", "refused"), [("0", False), ("1001", True)])
def test_the_runtimes_secret_goes_only_to_what_root_runs(places, monkeypatch, owner, refused):
    """Bug caught: SquadOps is down, a builder's own program waits on its port, and gets the secret."""
    table = places / "tcp"
    row = "0: 0100007F:1FF4 00000000:0000 {} 00000000:00000000 00:00000000 00000000 {} 0 1"
    table.write_text("  sl\n" + row.format("01", "1001") + "\n" + row.format("0A", owner) + "\n")
    monkeypatch.setattr(
        root_steps, "Path", lambda p: table if p.startswith("/proc/net/") else Path(p)
    )

    if refused:
        with pytest.raises(PermissionError, match="port 8180"):
            root_steps.sign_in({"token_url": "http://127.0.0.1:8180/token"})
    else:
        root_steps.only_roots("http://127.0.0.1:8180/token")
    root_steps.only_roots("http://127.0.0.1:8001/x")  # another port says nothing of this one


@pytest.mark.parametrize(("available", "refused"), [(39, True), (41, False)])
def test_a_session_doesnt_open_on_a_host_without_the_memory(
    places, monkeypatch, available, refused
):
    meminfo = places / "meminfo"
    meminfo.write_text(f"MemTotal: 1 kB\nMemAvailable: {available * 2**20} kB\n")
    monkeypatch.setattr(root_steps, "Path", lambda p: meminfo if p == "/proc/meminfo" else Path(p))
    monkeypatch.setattr(root_steps.shutil, "disk_usage", lambda p: type("D", (), {"free": 500e9}))
    config = root_steps.Config.read()

    if refused:
        with pytest.raises(layout.Refused, match="39 GiB of memory"):
            root_steps.host_has_room(config)
    else:
        root_steps.host_has_room(config)


def test_an_image_that_wasnt_built_names_the_step_and_not_the_shutdown_after_it():
    """Bug caught: the console ends with pages of an orderly shutdown, and they are all that is shown."""
    console = (
        "Get:1 http://archive.ubuntu.com noble\r\n"
        "\x1b[1mErr:2 http://archive.ubuntu.com noble/universe docker.io\x1b[0m\r\n"
        f"[  300.1] {build_image.FAILED} systemctl enable docker\r\n"
        + "[  OK  ] Stopped target\r\n"
        * 500
    )

    said = build_image.why_not(console).splitlines()

    assert said[1:] == [
        "Err:2 http://archive.ubuntu.com noble/universe docker.io",
        f"[  300.1] {build_image.FAILED} systemctl enable docker",
    ]
    assert build_image.why_not("no boot device").endswith("no boot device")


@pytest.mark.parametrize(
    "systemctl, built",
    [
        ("echo activating", True),
        ("echo inactive", False),
        ("echo failed", False),
        ("echo 'Failed to connect to bus' >&2; exit 1", None),
        ("true", None),
    ],
)
def test_no_answer_about_the_image_is_not_a_no(tmp_path, monkeypatch, systemctl, built):
    """Bug caught: root can't reach systemd, a session opens, and deletes the image that is being built."""
    (tmp_path / "systemctl").write_text(f"#!/bin/sh\n{systemctl}\n")
    (tmp_path / "systemctl").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")

    if built is None:
        with pytest.raises(root_steps.Refused, match="doesn't say"):
            root_steps.is_up(layout.IMAGE_UNIT)
    else:
        assert root_steps.is_up(layout.IMAGE_UNIT) is built


@pytest.mark.parametrize("unit", [layout.UNIT, layout.IMAGE_UNIT])
def test_each_program_that_root_runs_enters_the_hosts_own_view(unit):
    """Bug caught: a step of root's gets the account's view, where its folder is read-only and systemd is silent."""
    steps = re.findall(r"^Exec\w+=\+(.*python3.*)$", (FILES / unit).read_text(), re.M)

    assert steps
    assert all(step.startswith("/usr/bin/nsenter --target 1 --mount -- ") for step in steps)


def test_a_start_that_was_refused_for_the_image_leaves_an_earlier_session_alone(host, monkeypatch):
    """Bug caught: the host went down in a session, an open is refused beside the image's building, and the closing
    step that follows settles the old session: it ends the account's processes and clears the folder."""
    _request(host)
    assert root_steps.before() == 0
    building = host.at / "work" / "image"
    building.mkdir(parents=True)
    monkeypatch.setattr(root_steps, "is_up", lambda unit: unit == layout.IMAGE_UNIT)
    _request(host)

    assert (root_steps.before(), root_steps.after()) == (1, 0)

    assert _refusal(host) == "the clean image is being built"
    assert building.exists()
    assert (host.at / "records" / "open.json").exists()  # the next session settles it


def test_an_image_isnt_built_beside_a_session_and_settles_an_old_one(host, monkeypatch):
    """Bug caught: the image's unit is started while somebody has a session, and clears their machine away."""
    _request(host)
    assert root_steps.before() == 0
    machine = host.at / "work" / "machine"
    machine.mkdir(parents=True)

    monkeypatch.setattr(root_steps, "is_up", lambda unit: unit == layout.UNIT)
    assert root_steps.before_image() == 1
    assert machine.exists()

    monkeypatch.setattr(root_steps, "is_up", lambda unit: False)
    assert root_steps.before_image() == 0
    assert not machine.exists()
    assert not (host.at / "records" / "open.json").exists()


def test_an_image_isnt_kept_while_something_of_its_building_runs(host, monkeypatch):
    """Bug caught: a process that outlived the building looks through the step that copies the image."""
    monkeypatch.setattr(root_steps, "the_accounts_processes", lambda: [4711])

    assert root_steps.keep_image() == 1
    assert not (host.at / "image" / "clean.qcow2.new").exists()


# -- what is installed agrees with itself ----------------------------------------------------------


def test_the_service_limits_hold_the_machine_they_are_for():
    """Bug caught: a machine made bigger in the settings is killed by its own service, or its disk can't grow."""
    config = tomllib.loads((FILES / "config.toml").read_text())
    unit = dict(re.findall(r"^(\w+)=(\d+)[G%]$", (FILES / "the-account.conf").read_text(), re.M))
    (most,) = re.findall(r"^RuntimeMaxSec=(\d+)min$", (FILES / layout.UNIT).read_text(), re.M)

    assert int(unit["MemoryMax"]) >= config["machine"]["memory_gib"] + 2
    assert int(unit["CPUQuota"]) == config["machine"]["processors"] * 100
    assert int(unit["LimitFSIZE"]) > config["machine"]["disk_gb"]
    assert int(most) >= config["longest_hours"] * 60 + 5


@pytest.mark.parametrize("unit", [layout.UNIT, layout.IMAGE_UNIT])
def test_neither_unit_loosens_what_the_account_gets(unit):
    """Bug caught: a unit sets one of the shared limits again, and systemd takes whichever it reads last."""
    shared = set(re.findall(r"^(\w+)=", (FILES / "the-account.conf").read_text(), re.M))
    own = set(re.findall(r"^(\w+)=", (FILES / unit).read_text(), re.M))

    assert {"User", "MemoryMax", "TemporaryFileSystem", "ProtectSystem"} <= shared
    assert shared & own <= {"BindReadOnlyPaths", "BindPaths"}  # the two that add to a list


def test_the_network_rules_guard_the_port_the_machine_listens_on():
    rules = (FILES / "network.nft").read_text()
    assert set(re.findall(r"tcp dport (\d+)", rules)) == {str(layout.WAY_IN_PORT)}


# -- the builder's side ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "ssh-ed25519 AAAA\n  ProxyCommand id",
        "ssh-ed25519 AAAA\n* ssh-ed25519 BBBB",
        "ssh-rsa AAAA",
        "",
    ],
)
def test_nothing_the_host_says_becomes_a_setting_of_the_builders(tmp_path, said):
    """Bug caught: code that broke out answers for the session, and SSH runs its command as the builder."""
    with pytest.raises(SystemExit, match="no key of a machine's"):
        client.write_way_in(tmp_path, "host", "/key", said)

    assert not (tmp_path / "ssh_config").exists()


def test_the_way_in_leads_through_the_host_and_forwards_nothing(tmp_path):
    config = client.write_way_in(tmp_path, "squadops-test@host", "/my key", "ssh-ed25519 AAAA+/=")
    read = subprocess.run(
        ["ssh", "-G", "-F", str(config), "machine"], check=True, capture_output=True, text=True
    ).stdout.splitlines()

    assert {"user builder", "forwardagent no", "identitiesonly yes"} <= set(read)
    (way,) = [line for line in read if line.startswith("proxycommand")]
    assert "'/my key'" in way and way.endswith("squadops-test@host connect")


def _git(at: Path, *words: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=b", "-c", "user.email=b@x.invalid", *words],
        cwd=at, check=True, capture_output=True, text=True,
    ).stdout.strip()  # fmt: skip


@pytest.mark.parametrize("on_github", [False, True])
def test_a_commit_goes_as_a_bundle_that_the_host_can_read(tmp_path, monkeypatch, on_github):
    """Bug caught: an empty bundle for a commit that GitHub already has, or one whose head doesn't name the commit."""
    origin, mine = tmp_path / "origin", tmp_path / "mine"
    _git(tmp_path, "init", "-q", "-b", "next", str(origin))
    _git(origin, "commit", "-q", "--allow-empty", "-m", "one")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "two")
    _git(tmp_path, "clone", "-q", str(origin), str(mine))
    if not on_github:
        _git(mine, "commit", "-q", "--allow-empty", "-m", "mine")
    sha = _git(mine, "rev-parse", "HEAD")
    bundle = tmp_path / "bundle"

    def host(at, key, *words, stdin):
        bundle.write_bytes(stdin.read())
        return {"sent": words[1]}

    monkeypatch.setattr(client, "REPO", mine)
    monkeypatch.setattr(client, "ask", host)

    assert client.send("host", "key", "HEAD") == {"sent": sha}
    assert session.bundle_refs(bundle) == {f"{sha} refs/test-session/{sha}"}
    assert _git(mine, "for-each-ref", "refs/test-session") == ""


def test_a_stream_that_isnt_a_bundle_is_refused(tmp_path):
    (tmp_path / "b").write_bytes(b"#!/bin/sh\n" * 10)
    with pytest.raises(layout.Refused, match="isn't a git bundle"):
        session.bundle_refs(tmp_path / "b")
