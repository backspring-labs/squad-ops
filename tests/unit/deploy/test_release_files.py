"""A release's records file, sent to the deploy service to be scanned (SIP-0119 §6.4; #3547).

Entered at the route, with the real store, environment file and clone behind it, and invented values.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from adapters.deploy.environment import Environment
from adapters.deploy.release_files import KeptReleaseFiles
from adapters.deploy.revisions import Revisions
from adapters.deploy.shell import Shell
from squadops.auth.models import Role
from squadops.deploy import api, release_files
from squadops.deploy.api import create_app
from squadops.deploy.release_files import ReleaseFiles, pack
from tests.unit.deploy.test_deploy_api import OWNER, Realm, _as, _error
from tests.unit.deploy.test_host_revisions import _commit, _git
from tests.unit.deploy.world import Deployment

PREPARER, REVIEWER = _as(Role.RELEASE_PREPARER), _as(Role.OUTCOME_REVIEWER)
ROUTE = "/api/v1/release-files"

DATABASE = 'pw"with/marks+0123'
ON_MAIN = "a-default-everybody-can-read"
SQUAD, CLIENT, SWITCHED_OFF = "k-squad-000111", "k-client-000222", "k-off-000333444555666"
ENV = f"""POSTGRES_PASSWORD={DATABASE}
OLD_PASSWORD={ON_MAIN}
PIN_TOKEN=1234
COMPOSE_PROFILES=everything-here-is-a-setting
"""
KEYS = f"# one line for each client\nsquadops: {SQUAD}\nguest: {CLIENT}\n#\tother: {SWITCHED_OFF}\n"


@pytest.fixture
def state(tmp_path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def http(tmp_path, state) -> TestClient:
    remote, deploy = tmp_path / "remote", tmp_path / "deploy"
    remote.mkdir()
    _git(remote, "init", "--quiet", "-b", "main")
    _commit(remote, {"docs/setup.md": f"The first password is {ON_MAIN}.\n"})
    subprocess.check_call(["git", "clone", "--quiet", str(remote), str(tmp_path / "clone")])
    (deploy / "infra").mkdir(parents=True)
    (deploy / "infra/deploy_credentials.json").write_text('{"credentials": []}')
    (deploy / ".env").write_text(ENV)
    (deploy / "secrets").mkdir()
    (deploy / "secrets/engine_keys.txt").write_text(KEYS)
    environment = Environment(deploy)
    store = KeptReleaseFiles(
        environment,
        Revisions(Shell(environment.secrets), clone=tmp_path / "clone", deploy=deploy),
        directory=state / "release-files",
    )
    app = create_app(
        Deployment().service,
        auth=Realm(),
        procedure=lambda: "",
        release_files=ReleaseFiles(store),
    )
    return TestClient(app, raise_server_exceptions=False)


def _send(http, content: bytes):
    return http.post(ROUTE, content=content, headers=PREPARER)


def _kept_files(state) -> list[str]:
    return sorted(p.name for p in state.rglob("*") if p.is_file())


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
        "OLD_PASSWORD": "already public: docs/setup.md holds it",
        "PIN_TOKEN": "too short to tell from text",
    }
    assert answer.json()["scanned"]["secret_values"] == 4


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (f"password: {DATABASE}", "the value of POSTGRES_PASSWORD"),
        ('{"p": "pw\\"with/marks+0123"}', "the value of POSTGRES_PASSWORD"),
        ("postgresql://u:pw%22with%2Fmarks%2B0123@db/x", "the value of POSTGRES_PASSWORD"),
        (f"Authorization: Bearer {SQUAD}", "the value of secrets/engine_keys.txt, line 2"),
        (f"x={CLIENT}.", "the value of secrets/engine_keys.txt, line 3"),
        (f"x={SWITCHED_OFF}", "the value of secrets/engine_keys.txt, line 4"),
        ("token ghp_" + "a1B2" * 9, "a GitHub token"),
        ("-----BEGIN RSA PRIVATE KEY-----", "a private key"),
    ],
    ids=["as-is", "in-json", "in-an-address", "the-squads-key", "a-clients", "one-switched-off",
         "a-token", "a-private-key"],
)  # fmt: skip
def test_a_file_with_a_credential_is_refused_by_file_and_line_and_isnt_kept(
    http, state, line, kind
):
    """Bugs caught: a credential in a form the scan doesn't know, one that only a file under
    ``secrets/`` holds, and an answer that repeats the value to whoever sent it."""
    files = {"clean.txt": b"nothing\n", "logs/run.txt": f"one\ntwo\n{line}\n".encode()}

    answer = _send(http, pack(files))

    assert (answer.status_code, _error(answer)["code"]) == (422, "RELEASE_FILE_REFUSED")
    assert _error(answer)["details"]["findings"] == [
        {"file": "logs/run.txt", "line": 3, "kind": kind}
    ]
    for value in (DATABASE, SQUAD, CLIENT, SWITCHED_OFF, "a1B2a1B2"):
        assert value not in answer.text
    assert _kept_files(state) == []
    digest = hashlib.sha256(pack(files)).hexdigest()
    assert http.get(f"{ROUTE}/{digest}/content", headers=PREPARER).status_code == 404


def test_every_finding_is_given_and_what_cant_be_read_is_one(http):
    files = {
        f"logs/{SQUAD}.txt": f"{CLIENT}\n{CLIENT} {SQUAD}\n".encode(),
        "picture.png": b"\x89PNG\r\n\x1a\n\xff",
    }

    found = _error(_send(http, pack(files)))["details"]["findings"]

    assert [(f["file"][:5], f["line"], f["kind"][-6:]) for f in found] == [
        ("logs/", 0, "line 2"),
        ("logs/", 1, "line 3"),
        ("logs/", 2, "line 2"),
        ("logs/", 2, "line 3"),
        ("pictu", 0, "canned"),
    ]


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


def test_the_oldest_kept_file_goes_when_there_is_no_room(http, state, monkeypatch):
    """Bug caught: a role that may only have a file scanned able to fill the box's disk."""
    monkeypatch.setattr(release_files, "KEPT", 2)
    digests = [_send(http, pack({"n.txt": f"{n}\n".encode()})).json()["sha256"] for n in range(3)]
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
