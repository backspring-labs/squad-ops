"""A release's records file, sent to the deploy service to be scanned (SIP-0119 §6.5; #3547).

Entered at the route, with the real store, environment file and clone behind it, and invented values.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import json
import subprocess
import tarfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from adapters.deploy.containers import Containers
from adapters.deploy.release_files import KeptReleaseFiles
from adapters.deploy.revisions import Revisions
from adapters.deploy.shell import Shell
from squadops.auth.models import Role
from squadops.deploy import api, release_files
from squadops.deploy.api import create_app
from squadops.deploy.models import Caller, Secret
from squadops.deploy.release_files import ReleaseFiles, pack
from tests.unit.deploy.test_deploy_api import OWNER, Realm, _as, _error
from tests.unit.deploy.test_host_revisions import _commit, _git
from tests.unit.deploy.world import Deployment

PREPARER, REVIEWER = _as(Role.RELEASE_PREPARER), _as(Role.OUTCOME_REVIEWER)
ROUTE = "/api/v1/release-files"

DATABASE = 'pw"with/marks+0123'
ON_MAIN = "a-default-everybody-can-read"
SQUAD, CLIENT, SWITCHED_OFF, SHORT_OFF = (
    "k-squad-000111",
    "k-client-000222",
    "k-off-000333444555",
    "k-0444",
)
#: The database's password before the last rotation, in a container that wasn't made again.
STILL_RUNNING = "pw-still-running"
ENV = f"""POSTGRES_PASSWORD={DATABASE}
ENGINE_KEY={SQUAD}
OLD_PASSWORD={ON_MAIN}
PIN_TOKEN=1234
COMPOSE_PROFILES=everything-here-is-a-setting
"""
KEYS = f"""# one line for each client
squadops: {SQUAD}
guest:{CLIENT}
#\tother: {SWITCHED_OFF}
#fourth:{SHORT_OFF}
"""
REGISTRY = {
    "credentials": [
        {"env": "POSTGRES_PASSWORD"},
        {
            "env": "ENGINE_KEY",
            "secret_file": "secrets/engine_keys.txt",
            "secret_key_label": "squadops",
        },
        {"env": "OLD_PASSWORD", "committed": [ON_MAIN]},
    ]
}
CONTAINERS = [
    {"Name": "/squadops-db", "Config": {"Env": [f"POSTGRES_PASSWORD={STILL_RUNNING}"]}},
    {"Name": "/squadops-cache", "Config": {"Env": None}},
]
EVERY_VALUE = (DATABASE, SQUAD, CLIENT, SWITCHED_OFF, SHORT_OFF, STILL_RUNNING, "a1B2a1B2")


@pytest.fixture
def state(tmp_path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def deploy(tmp_path, monkeypatch) -> Path:
    """The deploy's directory, and a ``docker`` that tells of its containers. They are stopped."""
    deploy, bin_ = tmp_path / "deploy", tmp_path / "bin"
    for folder in (deploy / "infra", deploy / "secrets", bin_):
        folder.mkdir(parents=True)
    (deploy / "infra/deploy_credentials.json").write_text(json.dumps(REGISTRY))
    (deploy / ".env").write_text(ENV)
    (deploy / "secrets/engine_keys.txt").write_text(KEYS)
    (tmp_path / "containers.json").write_text(json.dumps(CONTAINERS))
    (bin_ / "docker").write_text(
        f'#!/bin/sh\n[ "$1 $2" = "ps --all" ] && echo c-1\n[ "$1" = ps ] || cat {tmp_path}/containers.json\n'
    )
    (bin_ / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_), prepend=":")
    return deploy


@pytest.fixture
def clock() -> list[datetime]:
    return [datetime(2026, 12, 26, 9, tzinfo=UTC)]


@pytest.fixture
def files(tmp_path, state, deploy, clock) -> ReleaseFiles:
    remote = tmp_path / "remote"
    remote.mkdir()
    _git(remote, "init", "--quiet", "-b", "main")
    _commit(remote, {"docs/setup.md": f"The first password is {ON_MAIN}.\n"})
    subprocess.check_call(["git", "clone", "--quiet", str(remote), str(tmp_path / "clone")])
    state.mkdir()
    shell = Shell(lambda: ())
    store = KeptReleaseFiles(
        Containers(shell, deploy=deploy, project="squad-ops"),
        Revisions(shell, clone=tmp_path / "clone", deploy=deploy),
        deploy=deploy,
        state=state,
    )
    return ReleaseFiles(store, now=lambda: clock[0])


@pytest.fixture
def http(files) -> TestClient:
    app = create_app(Deployment().service, auth=Realm(), procedure=lambda: "", release_files=files)
    return TestClient(app, raise_server_exceptions=False)


def _send(http, content: bytes):
    return http.post(ROUTE, content=content, headers=PREPARER)


def _kept_files(state) -> list[str]:
    return sorted(p.name for p in (state / "release-files").rglob("*") if p.is_file())


def _refused_and_not_kept(http, state, answer, packed: bytes) -> dict:
    """The refusal, which shows no credential, and of which nothing can be fetched."""
    for value in EVERY_VALUE:
        assert value not in answer.text
    assert _kept_files(state) == []
    digest = hashlib.sha256(packed).hexdigest()
    assert http.get(f"{ROUTE}/{digest}/content", headers=OWNER).status_code == 404
    return {"status": answer.status_code, **_error(answer)}


def test_a_clean_file_is_kept_once_under_the_digest_everybody_after_it_names(http, state):
    files = {"cycles/a.json": b'{"verdict": "accepted"}\n', "campaigns/b.md": "é\n".encode()}

    first = _send(http, pack(files))
    again = _send(http, pack(dict(reversed(files.items()))))

    assert (first.status_code, again.status_code) == (201, 200)
    digest = first.json()["sha256"]
    assert again.json() == first.json()
    assert first.json()["files"] == ["campaigns/b.md", "cycles/a.json"]
    assert first.json()["submitted_by"]["role"] == "release-preparer"
    for reader in (PREPARER, REVIEWER, OWNER):
        assert http.get(f"{ROUTE}/{digest}", headers=reader).json() == first.json()
        content = http.get(f"{ROUTE}/{digest}/content", headers=reader).content
        assert hashlib.sha256(content).hexdigest() == digest
        assert release_files.unpack(content) == files
    assert _kept_files(state) == [f"{digest}.json", f"{digest}.tar.gz"]
    assert {p.stat().st_mode & 0o777 for p in state.rglob("*") if p.is_file()} == {0o600}


def test_what_wasnt_looked_for_is_named_with_why(http):
    """Bugs caught: a value that main already publishes stopping every release, as at the 2.0.0 cut;
    and a value left out of the scan without a word."""
    text = f"the first password is {ON_MAIN}, and 1234, and everything-here-is-a-setting\n"

    answer = _send(http, pack({"a.txt": text.encode()}))

    assert answer.status_code == 201
    assert answer.json()["scanned"]["not_scanned"] == {
        "OLD_PASSWORD": "a default that the repository publishes, known as one",
        "PIN_TOKEN": "too short to tell from text",
    }
    assert answer.json()["scanned"]["secret_values"] == 6


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (f"password: {DATABASE}", "the value of POSTGRES_PASSWORD"),
        ('{"p": "pw\\"with/marks+0123"}', "the value of POSTGRES_PASSWORD"),
        ("postgresql://u:pw%22with%2Fmarks%2B0123@db/x", "the value of POSTGRES_PASSWORD"),
        (f"Authorization: Bearer {SQUAD}", "the value of ENGINE_KEY"),
        (f"x={CLIENT}.", "the value of secrets/engine_keys.txt, line 3"),
        (f"x={SWITCHED_OFF}", "the value of secrets/engine_keys.txt, line 4"),
        (f"x={SHORT_OFF}", "the value of secrets/engine_keys.txt, line 5"),
        (f"was {STILL_RUNNING}", "the value of POSTGRES_PASSWORD of squadops-db"),
        ("token ghp_" + "a1B2" * 9, "a GitHub token"),
        ("x-eyJhbGciOiJ9.eyJzdWIiOiJ9.a1B2a1B2", "a token (JWT)"),
        ("-----BEGIN RSA PRIVATE KEY-----", "a private key"),
    ],
    ids=["as-is", "in-json", "in-an-address", "the-squads-key", "a-clients-with-no-space",
         "one-switched-off", "a-short-one-switched-off", "what-a-container-still-runs-with", "a-token",
         "a-jwt", "a-private-key"],
)  # fmt: skip
def test_a_file_with_a_credential_is_refused_by_file_and_line_and_isnt_kept(
    http, state, line, kind
):
    """Bugs caught: a credential in a form the scan doesn't know, one that only a file under
    ``secrets/`` holds, and an answer that repeats the value to whoever sent it."""
    packed = pack({"clean.txt": b"nothing\n", "logs/run.txt": f"one\ntwo\n{line}\n".encode()})

    refused = _refused_and_not_kept(http, state, _send(http, packed), packed)

    assert (refused["status"], refused["code"]) == (422, "RELEASE_FILE_REFUSED")
    assert refused["details"]["findings"] == [{"file": "logs/run.txt", "line": 3, "kind": kind}]


def test_every_finding_is_given_and_none_repeats_a_name_that_is_one(http, state):
    """Bug caught: the credential in a file's name, given back in each finding of that file."""
    packed = pack(
        {
            "a.txt": b"nothing\n",
            f"logs/{SHORT_OFF}.txt": f"{CLIENT}\n\n{CLIENT} {SQUAD} {CLIENT}\n".encode(),
            f"logs/ghp_{'a1B2' * 9}.png": b"\x89PNG\r\n\x1a\n\xff",
            "picture.png": b"\xff",
        }
    )

    refused = _refused_and_not_kept(http, state, _send(http, packed), packed)

    client, unread = (
        "the value of secrets/engine_keys.txt, line 3",
        "not text, so it can't be scanned",
    )
    assert [(f["file"], f["line"], f["kind"]) for f in refused["details"]["findings"]] == [
        ("file 2 of 4, by name", 0, "a GitHub token"),
        ("file 2 of 4, by name", 0, unread),
        ("file 3 of 4, by name", 0, "the value of secrets/engine_keys.txt, line 5"),
        ("file 3 of 4, by name", 1, client),
        ("file 3 of 4, by name", 3, "the value of ENGINE_KEY"),
        ("file 3 of 4, by name", 3, client),
        ("picture.png", 0, unread),
    ]


def _without_env(deploy, _tmp):
    (deploy / ".env").unlink()


def _env_locked(deploy, _tmp):
    (deploy / ".env").chmod(0)


def _env_cut_short(deploy, _tmp):
    (deploy / ".env").write_text(ENV.partition("OLD_PASSWORD")[0])


def _without_the_keys(deploy, _tmp):
    (deploy / "secrets/engine_keys.txt").unlink()


def _keys_nobody_can_read(deploy, _tmp):
    (deploy / "secrets/engine_keys.txt").write_text(f"squadops: {SQUAD}\nguest {CLIENT}\n")


def _no_docker(_deploy, tmp):
    (tmp / "bin/docker").write_text("#!/bin/sh\necho the engine is away >&2\nexit 1\n")


def _no_containers(_deploy, tmp):
    (tmp / "bin/docker").write_text("#!/bin/sh\n")


def _no_clone(_deploy, tmp):
    (tmp / "clone/.git/HEAD").unlink()


def _a_key_alone_switched_off(deploy, _tmp):
    (deploy / "secrets/engine_keys.txt").write_text(f"squadops: {SQUAD}\n# short-key-1\n")


@pytest.mark.parametrize(
    ("broken", "said"),
    [
        (_without_env, ".env isn't there"),
        (_env_locked, ".env can't be read (PermissionError)"),
        (_env_cut_short, ".env doesn't set OLD_PASSWORD"),
        (_without_the_keys, "secrets/engine_keys.txt, which is made from ENGINE_KEY, isn't there"),
        (_keys_nobody_can_read, "secrets/engine_keys.txt: line 2 is neither a key nor"),
        (_a_key_alone_switched_off, "secrets/engine_keys.txt: line 2 is a comment that may hold"),
        (_no_docker, "docker ps: exit 1"),
        (_no_containers, "none of the deploy's containers was read"),
        (_no_clone, "what main publishes can't be read"),
    ],
)
def test_nothing_is_called_clean_while_a_credential_may_be_unknown(
    http, state, deploy, tmp_path, broken, said
):
    """Bug caught: a source that is missing read as one with nothing in it. With no ``.env``, a file
    that held the database's password was accepted. The file sent here holds none."""
    broken(deploy, tmp_path)
    packed = pack({"a.txt": b"ok\n"})

    refused = _refused_and_not_kept(http, state, _send(http, packed), packed)

    assert (refused["status"], refused["code"]) == (503, "RELEASE_FILE_NOT_SCANNED")
    assert said in refused["message"]


def test_a_live_credential_that_main_publishes_stops_the_scan(http, state, deploy, caplog):
    """Bug caught: a private credential that leaked into the repository, passed as public already. The
    caller is told which one, and the place is in the service's own log."""
    (deploy / ".env").write_text(f"{ENV}MAIL_PASSWORD=The first\n")
    packed = pack({"a.txt": b"ok\n"})

    refused = _refused_and_not_kept(http, state, _send(http, packed), packed)

    assert (refused["status"], refused["code"]) == (503, "RELEASE_FILE_NOT_SCANNED")
    assert "main publishes the value of MAIL_PASSWORD" in refused["message"]
    assert "docs/setup.md" not in refused["message"] and "docs/setup.md" in caplog.text


def test_nothing_outside_the_scanned_texts_is_in_the_kept_file(http):
    """Bug caught: a credential in an archive's own header, or after its end, passed as clean and
    published."""
    out = io.BytesIO()
    with (
        gzip.GzipFile(filename=SQUAD, fileobj=out, mode="wb") as gz,
        tarfile.open(fileobj=gz, mode="w", pax_headers={"comment": CLIENT}) as tar,
    ):
        info = tarfile.TarInfo("a.txt")
        info.size, info.uname = 3, "somebody"
        tar.addfile(info, io.BytesIO(b"ok\n"))

    answer = _send(http, out.getvalue())

    assert answer.status_code == 201, answer.text
    content = http.get(f"{ROUTE}/{answer.json()['sha256']}/content", headers=OWNER).content
    assert content == pack({"a.txt": b"ok\n"})
    for value in (SQUAD, CLIENT, "somebody"):
        assert value.encode() not in content + gzip.decompress(content)


def _archive(*members: tuple[str, bytes, dict]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, content, more in members:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            for key, value in more.items():
                setattr(info, key, value)
            tar.addfile(info, io.BytesIO(content))
    return out.getvalue()


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (b"", "gzipped tar"),
        (b"no archive", "gzipped tar"),
        (gzip.compress(b"no tar"), "gzipped tar"),
        (_archive(("a", b"x" * 4000, {}))[:-40], "gzipped tar"),
        (_archive(), "holds no file"),
        (_archive(("../a", b"x", {})), "plain files"),
        (_archive(("/a", b"x", {})), "plain files"),
        (_archive(("a", b"x", {}), ("a", b"y", {})), "plain files"),
        (_archive(("a", b"", {"type": tarfile.SYMTYPE, "linkname": "/etc/passwd"})), "plain files"),
        (_archive(("a", b"\0" * (65 * 2**20), {})), "more than 64 MB"),
    ],
    ids=["empty", "not-gzip", "not-tar", "cut-short", "no-files", "above", "absolute", "twice", "a-link",
         "a-large-member"],
)  # fmt: skip
def test_a_file_that_isnt_a_records_file_is_refused_and_not_kept(http, state, content, says):
    answer = _send(http, content)

    assert (answer.status_code, _error(answer)["code"]) == (422, "RELEASE_FILE_REFUSED")
    assert says in _error(answer)["message"]
    assert _error(answer)["details"] == {"findings": []}
    assert _kept_files(state) == []


def test_a_body_past_the_bound_isnt_read_to_its_end(http, state, monkeypatch):
    monkeypatch.setattr(api, "LONGEST_FILE_BYTES", 100)
    answer = _send(http, pack({"a.txt": bytes(range(65, 90)) * 40}) + b"\0" * 200)
    assert (answer.status_code, _error(answer)["code"]) == (413, "RELEASE_FILE_TOO_LARGE")
    assert _kept_files(state) == []


def _noted(state) -> list[tuple]:
    lines = (state / "release-file-submissions.jsonl").read_text().splitlines()
    held = [json.loads(line) for line in lines]
    return [(h["event"], h["by"]["role"], h["this_hour"], h["findings"]) for h in held]


def _noted_by(files) -> list[str]:
    return [s.by.subject for s in files._port.noted()]


def test_who_sent_what_is_on_a_record_that_repeats_none_of_it(http, state, deploy):
    """Bug caught: a caller who tries one guess after another, and nobody who could see it."""
    clean, found = pack({"a.txt": b"ok\n"}), pack({"guess.txt": f"{SQUAD}\n{CLIENT}\n".encode()})
    kept = _send(http, clean).json()["sha256"]
    for sent in (found, b"no archive", clean):
        _send(http, sent)
    (deploy / ".env").unlink()
    _send(http, clean)

    by = "release-preparer"
    assert _noted(state) == [
        ("submitted", by, 1, 0), ("kept", by, 1, 0),
        ("submitted", by, 2, 0), ("refused", by, 2, 2),
        ("submitted", by, 3, 0), ("refused", by, 3, 0),
        ("submitted", by, 4, 0), ("kept already", by, 4, 0),
        ("submitted", by, 5, 0), ("not scanned", by, 5, 0),
    ]  # fmt: skip
    record = state / "release-file-submissions.jsonl"
    assert record.stat().st_mode & 0o777 == 0o600
    digests = [json.loads(line)["sha256"] for line in record.read_text().splitlines()]
    assert {d for d in digests if d} == {kept}
    for value in (SQUAD, CLIENT, "guess", hashlib.sha256(found).hexdigest()):
        assert value not in record.read_text()


def test_a_caller_may_send_a_few_in_an_hour_and_a_restart_doesnt_forget(
    http, state, files, clock, monkeypatch
):
    monkeypatch.setattr(release_files, "MOST_AN_HOUR", 2)
    clean = pack({"a.txt": b"ok\n"})
    assert _send(http, clean).status_code == 201
    clock[0] += timedelta(minutes=20)
    assert _send(http, b"no archive").status_code == 422
    # A line that a power cut left short takes no other line with it.
    with (state / "release-file-submissions.jsonl").open("a") as record:
        record.write('{"event": "subm')

    clock[0] += timedelta(minutes=10)
    files._one = threading.Lock()  # as after a restart: only the disk knows
    late = _send(http, clean)

    assert (late.status_code, _error(late)["code"]) == (429, "RELEASE_FILES_BUSY")
    assert late.headers["retry-after"] == "1801"
    with files.turn(Caller("somebody-else", "cli", "x", "release-preparer")):
        assert _noted_by(files)[-1] == "somebody-else"
    clock[0] += timedelta(seconds=1801)
    assert _send(http, clean).status_code == 200


def test_one_file_is_held_at_a_time_and_a_refused_one_frees_the_turn(http, files):
    """Bugs caught: as many files in memory as there are callers; and a turn that is never given back,
    after which nobody can send one."""
    clean = pack({"a.txt": b"ok\n"})
    with files.turn(Caller("somebody-else", "cli", "x", "release-preparer")):
        busy = _send(http, clean)
    assert (busy.status_code, busy.headers["retry-after"]) == (429, "30")
    assert _send(http, b"no archive").status_code == 422
    assert _send(http, clean).status_code == 201


async def test_a_file_that_takes_too_long_to_arrive_frees_the_turn(http, monkeypatch):
    """Bug caught: a caller who sends one byte and waits, with nobody else able to send a file."""
    monkeypatch.setattr(api, "LONGEST_SENDING_S", 0.05)

    async def one_byte():
        yield b"\x1f"
        await asyncio.sleep(30)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(http.app), base_url="http://deployer"
    ) as sender:
        slow = await sender.post(ROUTE, content=one_byte(), headers=PREPARER)
        after = await sender.post(ROUTE, content=pack({"a.txt": b"ok\n"}), headers=PREPARER)

    assert (slow.status_code, _error(slow)["code"]) == (408, "RELEASE_FILE_TOO_SLOW")
    assert after.status_code == 201


def test_an_answer_and_an_archive_have_an_end(http, state, monkeypatch):
    monkeypatch.setattr(release_files, "MOST_FINDINGS", 3)
    monkeypatch.setattr(release_files, "MOST_FILES", 2)

    many = _error(_send(http, pack({"a.txt": f"{SQUAD}\n{CLIENT}\n".encode() * 9})))
    files = _error(_send(http, pack({name: b"ok\n" for name in "abc"})))

    assert [f["line"] for f in many["details"]["findings"]] == [1, 2, 3]
    assert many["message"].startswith("at least 3 finding")
    assert "more than 2 files" in files["message"]
    assert _kept_files(state) == []


def test_the_work_ends_with_the_answer(monkeypatch):
    """Bug caught: an answer of 200 findings made from the millions that were looked up first."""
    monkeypatch.setattr(release_files, "MOST_FINDINGS", 3)
    lines, looked_up = release_files._lines, []

    def counted(text, pattern):
        for line in lines(text, pattern):
            looked_up.append(line)
            yield line

    monkeypatch.setattr(release_files, "_lines", counted)
    never_read = None
    held = {"a.txt": f"{SQUAD}\n".encode() * 9, "b.txt": never_read}
    assert len(release_files.scan(held, [Secret("X", SQUAD)])) == 3
    assert looked_up == [1, 2, 3]


def test_a_hostile_file_is_read_in_one_pass():
    """Bug caught: a token's shape searched for from every "eyJ" to the end of the text. The time grew with
    the square of the length, with every other submission waiting."""
    text = ("-eyJaaaaaaaa" * 400_000).encode()
    began = time.monotonic()
    assert release_files.scan({"a.txt": text, "b.txt": b"\n" * 5_000_000}, ()) == []
    assert time.monotonic() - began < 20


def test_the_oldest_kept_file_goes_when_there_is_no_room(http, state, clock, monkeypatch):
    """Bug caught: a role that may only have a file scanned able to fill the box's disk."""
    monkeypatch.setattr(release_files, "KEPT", 2)
    digests = []
    for n in range(3):
        clock[0] += timedelta(seconds=1)
        digests.append(_send(http, pack({"n.txt": f"{n}\n".encode()})).json()["sha256"])
    answers = [http.get(f"{ROUTE}/{d}", headers=OWNER).status_code for d in digests]
    assert answers == [404, 200, 200]
    assert len(_kept_files(state)) == 4


def test_a_kept_file_that_changed_isnt_given(http, state):
    digest = _send(http, pack({"a.txt": b"ok\n"})).json()["sha256"]
    (state / "release-files" / f"{digest}.tar.gz").write_bytes(pack({"a.txt": b"no\n"}))
    answer = http.get(f"{ROUTE}/{digest}/content", headers=OWNER)
    assert (answer.status_code, _error(answer)["code"]) == (409, "RELEASE_FILE_CHANGED")


@pytest.mark.parametrize("asked", ["..%2f..%2fjournal", "A" * 64, "a" * 63])
def test_a_name_that_isnt_a_digest_reaches_no_file(http, asked):
    assert http.get(f"{ROUTE}/{asked}", headers=OWNER).status_code == 404
