"""A release's records, collected over the API into one file (#3547), entered at the command.

What bugs would these catch?
- a private product's records, or its name, in a file that is published;
- a repository taken as public because it couldn't be asked, or because this machine's own sign-in
  was sent with the question;
- an older evidence package attached, or the second page of a list left out;
- a package that names a file the deploy service never scanned, or another release's.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import yaml

from squadops.cli.client import CLIError
from squadops.deploy.release_files import pack, unpack
from tests.unit.scripts.runtime_routes import assert_served

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "release_records.py"
_spec = importlib.util.spec_from_file_location("release_records", _SCRIPT)
records = importlib.util.module_from_spec(_spec)
sys.modules["release_records"] = records
_spec.loader.exec_module(records)

_OPEN, _CLOSED = "https://git.example/open/app", "https://git.example/closed/app"


def _package(campaign: str, identity: str, part: str, at: str) -> dict:
    return {
        "artifact_id": f"{campaign}-{identity}-{part}",
        "filename": f"{part}.json",
        "content_hash": f"sha-{campaign}-{identity}-{part}",
        "created_at": at,
        "metadata": {"campaign_id": campaign, "identity": identity, "part": part},
    }


class Runtime:
    """The runtime API's answers to one release's reads, in its own pages."""

    def __init__(self, answers: Callable[[dict], object] = lambda answer: answer) -> None:
        #: What becomes of an answer about a Project on its way.
        self.answers = answers
        self.projects = {
            "sample": None,
            "open-app": {"repo_uri": _OPEN},
            "hidden-thing": {"repo_uri": _CLOSED},
        }
        self.campaigns = {"cmp_open": "open-app", "cmp_closed": "hidden-thing", "cmp_new": "sample"}
        self.cycles = {"cyc_sample": "sample", "cyc_closed": "hidden-thing"}
        self.lists: dict[str, list[dict]] = {
            f"/api/v1/projects/{p}/artifacts": [
                *({"metadata": {"campaign_id": "another"}, "created_at": "2026-12-31"},) * 230,
                *(
                    _package(c, identity, part, at)
                    for c in ("cmp_open", "cmp_closed")
                    for identity, at in (("first", "2026-12-01"), ("last", "2026-12-09"))
                    for part in ("package", "digest")
                ),
            ]
            for p in self.projects
        }
        self.lists["/api/v1/projects/sample/cycles/cyc_sample/tasks"] = [
            {"task_id": f"t-{n}"} for n in range(201)
        ]

    def get(self, path: str, params: dict | None = None) -> dict | list:
        assert_served(path)
        if path in self.lists:
            return self.lists[path][params["offset"] : params["offset"] + params["limit"]]
        *_, kind, name = path.split("/")
        if kind == "projects":
            source = self.projects[name]
            owned = {"owner": "somebody", "delegated_actions": [], "acceptance_policy_ref": None}
            answer = {"project_id": name, "source": source, "ownership": source and owned}
            return self.answers(answer)
        if kind == "campaigns" and name in self.campaigns:
            return {
                "campaign_id": name,
                "project_id": self.campaigns[name],
                "state": "closed",
                "outcome": "goal_met",
            }
        if name == "control-log":
            return [{"launch_id": x} for x in (None, "l-1", "l-1", "l-2")]
        if kind == "cycles" and name in self.cycles:
            return {"status": "completed", "cycle_outcome": {"verdict": "accepted"}}
        if name == "assessment":
            return {"assessed": True}
        raise CLIError(f"Error: not found — {path}", 4)

    def download(self, path: str) -> tuple[bytes, str]:
        assert_served(path)
        return path.encode(), "a name nobody uses"


_EVERYTHING = ["--campaign", "cmp_open", "--campaign", "cmp_closed"]
_EVERYTHING += ["--cycle", "sample/cyc_sample:counted", "--cycle", "hidden-thing/cyc_closed"]


@pytest.fixture
def collect(tmp_path):
    def run(*args: str, code: int = 0, runtime: Runtime | None = None) -> bytes | None:
        out = tmp_path / "records.tar.gz"
        said = records.main(
            ["collect", "2.11.1", "--out", str(out), *args],
            client=runtime or Runtime(),
            public=lambda uri: uri == _OPEN,
        )
        assert said == code
        return out.read_bytes() if out.exists() else None

    return run


def test_a_public_record_is_attached_whole_and_a_private_products_is_only_cited(collect, capsys):
    packed = collect(*_EVERYTHING)
    files = unpack(packed)

    assert sorted(files) == [
        "campaigns/cmp_open/campaign.json",
        "campaigns/cmp_open/package/digest.json",
        "campaigns/cmp_open/package/package.json",
        "cycles/cyc_sample/assessment.json",
        "cycles/cyc_sample/cycle.json",
        "cycles/cyc_sample/tasks.json",
        "release.json",
    ]
    newest = files["campaigns/cmp_open/package/package.json"]
    assert newest == b"/api/v1/artifacts/cmp_open-last-package/download"
    assert len(json.loads(files["cycles/cyc_sample/tasks.json"])) == 201
    assert json.loads(files["release.json"])["cited_not_attached"] == {
        "campaigns": [
            {
                "campaign_id": "cmp_closed",
                "state": "closed",
                "outcome": "goal_met",
                "package_sha256": "sha-cmp_closed-last-package",
                "counts": {"control_log_rows": 4, "launches": 2},
            }
        ],
        "cycles": [{"cycle_id": "cyc_closed", "status": "completed", "verdict": "accepted"}],
    }
    # Its name and its repository are nowhere: not in the file, and not in what is printed.
    everywhere = (
        b"".join([*files.values(), *(n.encode() for n in files)]) + capsys.readouterr().out.encode()
    )
    assert b"hidden-thing" not in everywhere and _CLOSED.encode() not in everywhere
    assert collect(*_EVERYTHING) == packed


def _without(key: str):
    return lambda answer: {k: v for k, v in answer.items() if k != key}


def _with(**changed):
    return lambda answer: {**answer, **changed}


@pytest.mark.parametrize(
    "answers",
    [
        _without("source"),
        _without("ownership"),
        _with(source=None),
        _with(source={}),
        _with(source={"repo_uri": None}),
        _with(source={"repo_uri": " "}),
        _with(source=_OPEN),
        lambda _: [],
        lambda _: {"detail": "Not Found"},
    ],
    ids=["no-source", "no-owner-field", "an-owner-and-no-source", "an-empty-source", "no-address",
         "a-blank-address", "not-an-object", "a-list", "an-error-with-a-200"],
)  # fmt: skip
@pytest.mark.parametrize(
    "cited", [["--campaign", "cmp_closed"], ["--cycle", "hidden-thing/cyc_closed"]]
)
def test_an_answer_that_doesnt_say_whose_code_it_is_collects_nothing(
    collect, capsys, answers, cited
):
    """Bug caught: a missing ``source`` read as a sample application's null, and a private product's
    evidence attached. Nobody asked whether its repository is public."""
    assert collect(*cited, code=1, runtime=Runtime(answers)) is None
    said = capsys.readouterr()
    assert cited[1].rpartition("/")[2] in said.err and "isn't known" in said.err
    assert "hidden-thing" not in said.out + said.err


def test_a_file_is_left_out_by_name_with_its_reason(collect):
    without = "campaigns/cmp_open/campaign.json"
    files = unpack(collect(*_EVERYTHING, "--without", f"{without}=it quotes a scenario"))
    assert without not in files
    assert json.loads(files["release.json"])["withheld"] == {without: "it quotes a scenario"}


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--campaign", "cmp_none"], "not found"),
        (["--campaign", "cmp_new"], "campaign cmp_new has no evidence package"),
        (["--campaign", "cmp_open", "--without", "no/such.json=x"], "hold no such file"),
    ],
)
def test_records_that_arent_whole_arent_written(collect, capsys, args, said):
    assert collect(*args, code=1) is None
    assert said in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [[], ["--cycle", "cyc_alone"], ["--cycle", "p/c:winner"], ["--without", "a.json"]],
    ids=["nothing named", "a cycle with no project", "a role nobody has", "no reason"],
)
def test_what_cant_be_read_is_refused_before_anything_is(collect, args):
    with pytest.raises(SystemExit):
        collect(*args)


_ADVERTISED = {"content-type": "application/x-git-upload-pack-advertisement"}


@pytest.mark.parametrize(
    ("repo_uri", "answer", "public"),
    [
        (_OPEN, httpx.Response(200, headers=_ADVERTISED), True),
        ("git@git.example:open/app.git", httpx.Response(200, headers=_ADVERTISED), True),
        (_OPEN, httpx.Response(401), False),
        (_OPEN, httpx.Response(404), False),
        # A sign-in page, answered 200 to everybody.
        (_OPEN, httpx.Response(200, headers={"content-type": "text/html"}), False),
        (_OPEN, httpx.ConnectError("no route"), False),
        ("https://somebody:k3y@git.example/open/app", None, False),
        ("/srv/git/app", None, False),
    ],
)
def test_only_a_plain_yes_with_no_sign_in_makes_a_repository_public(repo_uri, answer, public):
    asked = []

    def server(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = httpx.Client(transport=httpx.MockTransport(server))
    assert records.answers_anybody(repo_uri, client=client) is public
    assert len(asked) == (answer is not None)
    assert all("authorization" not in r.headers and r.url.host == "git.example" for r in asked)


def test_it_asks_with_no_sign_in_this_machine_keeps(tmp_path, monkeypatch):
    """A client of its own takes a ``.netrc`` line for the host unless told not to, and a private
    repository would then answer."""
    (tmp_path / ".netrc").write_text("machine git.example login me password k3y\n")
    monkeypatch.setenv("NETRC", str(tmp_path / ".netrc"))
    made = {}
    real = httpx.Client

    def client(**kwargs):
        made.update(kwargs)
        return real(transport=httpx.MockTransport(lambda r: httpx.Response(401)), **kwargs)

    monkeypatch.setattr(records.httpx, "Client", client)
    assert records.answers_anybody(_OPEN) is False
    assert made["trust_env"] is False


class Service:
    """The deploy service's kept files."""

    def __init__(self, content: bytes) -> None:
        self.kept = {hashlib.sha256(content).hexdigest(): content}

    def get(self, path: str) -> dict:
        sha256 = path.rsplit("/", 1)[1]
        if sha256 not in self.kept:
            raise CLIError("Error: not found — no file with that sha256 is kept", 4)
        content = self.kept[sha256]
        left_out = {"ADMIN_PASSWORD": "a default", "SALT": "a default", "PIN": "too short"}
        scanned = {"secret_values": 27, "shapes": ["jwt"], "not_scanned": left_out}
        return {
            "sha256": sha256,
            "bytes": len(content),
            "files": sorted(unpack(content)),
            "scanned": scanned,
        }

    def download(self, path: str) -> tuple[bytes, str]:
        return self.kept[path.split("/")[-2]], ""


def test_the_package_names_the_file_that_was_scanned(collect, tmp_path):
    """Bug caught beside the digest's: a public page that says which of the deploy's passwords is the
    one that everybody can read."""
    content = collect(*_EVERYTHING)
    package = tmp_path / "v2.11.1" / "package.yaml"
    package.parent.mkdir()
    package.write_text("version: 2.11.1\ncycles: []\n")
    sha256 = hashlib.sha256(content).hexdigest()
    ask = ["record", "2.11.1", "--sha256", sha256, "--releases", str(tmp_path)]

    assert records.main(ask, client=Service(content)) == 0
    held = yaml.safe_load(package.read_text())
    assert list(held) == ["version", "cycles", "records"]
    assert (held["records"]["sha256"], held["records"]["files"]) == (sha256, 7)
    assert held["records"]["campaigns"] == ["cmp_open"]
    cited = held["records"]["cited_not_attached"]["campaigns"]
    assert [c["campaign_id"] for c in cited] == ["cmp_closed"]
    assert held["records"]["scanned"] == {
        "secret_values": 27,
        "shapes": ["jwt"],
        "not_scanned": {"a default": 2, "too short": 1},
    }


@pytest.mark.parametrize("wrong", ["never scanned", "another release's", "no package"])
def test_a_package_is_left_as_it_was_when_the_file_isnt_its_own(tmp_path, capsys, wrong):
    content = pack({"release.json": b'{"version": "2.11.2"}\n'})
    package = tmp_path / "v2.11.1" / "package.yaml"
    if wrong != "no package":
        package.parent.mkdir()
        package.write_text("version: 2.11.1\n")
    sha256 = "0" * 64 if wrong == "never scanned" else hashlib.sha256(content).hexdigest()
    ask = ["record", "2.11.1", "--sha256", sha256, "--releases", str(tmp_path)]

    assert records.main(ask, client=Service(content)) == 1
    assert "REFUSED" in capsys.readouterr().err
    assert not package.exists() or package.read_text() == "version: 2.11.1\n"
