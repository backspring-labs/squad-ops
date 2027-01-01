"""The host's side of an engineering session (SIP-0120 phase 2, #3913).

What bug would this catch? A machine whose code under test writes a file outside its evidence on the host; a
builder who does with a session what only its holder may; a request that opens one it shouldn't; a refusal
that leaves the box held; and limits of the service that are smaller than the machine they hold. That a
machine starts, can't reach the host and leaves nothing is shown on a real one, by
``scripts/dev/prove_engineering_sessions.py``.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FILES = ROOT / "infra" / "engineering-session"
sys.path[:0] = [
    str(ROOT / "scripts" / "dev"),
    str(ROOT / "scripts" / "dev" / "engineering_session"),
]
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

    seen = session.take_out(_tar(member, _file("abc/summary.md", b"fine")), into)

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
    assert session.take_out(_tar(big, _file("abc/summary.md")), tmp_path) == {
        "files": 1,
        "left": ["'abc/cycle.json'"],
    }

    monkeypatch.setattr(session, "ALL_BYTES", 4096)
    many = [_file(f"n{i}/summary.md", b"y" * 900) for i in range(20)]
    seen = session.take_out(_tar(*many), tmp_path)
    assert "broke_off" in seen and seen["files"] < 5


def test_an_answer_that_isnt_a_tar_breaks_off(tmp_path):
    assert session.take_out(io.BytesIO(b"Connection closed"), tmp_path)["files"] == 0


# -- who may do what with a session ----------------------------------------------------------------


@pytest.fixture
def places(monkeypatch, tmp_path):
    """The host's folders, in ``tmp_path``, with two builders listed."""
    for name in ("records", "work", "work/machine", "builders", "image", "run"):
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
        "REQUEST": tmp_path / "work" / "request.json",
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

    async def take_evidence(self) -> None:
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
    answers = {"engineering-session": (200, {}), "close": (200, {})}
    asked: list[tuple[str, dict]] = []

    def runtime(path, body):
        asked.append((path.rpartition("/")[2], body))
        return answers[path.rpartition("/")[2]]

    me = type("Me", (), {"pw_uid": os.getuid()})
    monkeypatch.setattr(root_steps.pwd, "getpwnam", lambda name: me)
    monkeypatch.setattr(root_steps, "ask_runtime", runtime)
    monkeypatch.setattr(root_steps, "host_has_room", lambda config: None)
    monkeypatch.setattr(root_steps, "end_processes", lambda: None)
    monkeypatch.setattr(root_steps, "the_machines_processes", list)
    monkeypatch.setattr(root_steps.subprocess, "run", lambda *a, **k: None)
    return type("Host", (), {"answers": answers, "asked": asked, "at": places})


def _request(host, **changes) -> None:
    body = {"builder": "builder-a", "hours": "2", "asked_at": layout.now().isoformat(), **changes}
    (host.at / "work" / "request.json").write_text(json.dumps(body))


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
    assert not (host.at / "work" / "request.json").exists()  # one request opens one session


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
    (host.at / "work" / "request.json").symlink_to(secret)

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
    (host.at / "work" / "facts.jsonl").write_text(
        '{"what": "ending", "why": "closed by builder-a"}\n{"wh'
    )

    assert root_steps.after() == 0

    (record,) = [json.loads(p.read_text()) for p in (host.at / "records").glob("ses_*/record.json")]
    rows = {Path(e["file"]).name: e for e in record["evidence"]}
    assert record["ended_because"] == "closed by builder-a"
    assert "left_out" in rows["cycle.json"] and "sha256" not in rows["cycle.json"]
    assert rows["notes.md"]["looks_like_a_credential"] == ["private key"]
    assert rows["summary.md"]["looks_like_a_credential"] == []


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


# -- what is installed agrees with itself ----------------------------------------------------------


def test_the_service_limits_hold_the_machine_they_are_for():
    """Bug caught: a machine made bigger in the settings is killed by its own service, or its disk can't grow."""
    config = tomllib.loads((FILES / "config.toml").read_text())
    unit = dict(re.findall(r"^(\w+)=(\d+)[G%]$", (FILES / layout.UNIT).read_text(), re.M))

    assert int(unit["MemoryMax"]) >= config["machine"]["memory_gib"] + 2
    assert int(unit["CPUQuota"]) == config["machine"]["processors"] * 100
    assert int(unit["LimitFSIZE"]) > config["machine"]["disk_gb"]


def test_the_network_rules_guard_the_port_the_machine_listens_on():
    rules = (FILES / "network.nft").read_text()
    assert set(re.findall(r"tcp dport (\d+)", rules)) == {str(layout.WAY_IN_PORT)}


# -- the builder's side ----------------------------------------------------------------------------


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
