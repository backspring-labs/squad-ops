"""Attaching a line's records to its public Release (1.8.2 plan §3.2 item 16, decision 7).

What bug would these catch? The two ways this goes wrong for good: a secret leaves the box
inside a tarball on a public Release, which cannot be taken back, or the package records an
asset the Release does not carry. And a quieter one: the line's records gathered by a prefix
that also takes the next line's (``1-8-1`` matching ``1-8-10``).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

_SCRIPT = (
    Path(__file__).resolve().parents[3] / "scripts" / "maintainer" / "attach_release_records.py"
)
_spec = importlib.util.spec_from_file_location("attach_release_records", _SCRIPT)
attach = importlib.util.module_from_spec(_spec)
sys.modules["attach_release_records"] = attach
_spec.loader.exec_module(attach)
deploy_secrets = sys.modules["deploy_secrets"]  # the module the script reads the list from
log_archive = sys.modules["campaign_log_archive"]  # the module that says what a manifest publishes

_DB_PASSWORD = "s3cret-db-pass"
#: An invented held-out suite's step value and goal: never a real suite's (#2830).
_STEP_VALUE = "Lanternfish Ledger 7731"
_GOAL = "A saved lantern reads back with its ledger name"


def _suite(path: Path) -> Path:
    doc = {
        "name": "invented",
        "scenarios": [
            {
                "scenario_id": "s-invented",
                "goal": _GOAL,
                "surfaces": [{"kind": "http_endpoint", "path": "/lanterns", "method": "POST"}],
                "steps": [
                    {
                        "action": "http",
                        "method": "POST",
                        "path": "/lanterns",
                        "json": {"@Lantern:name": _STEP_VALUE},
                        "save": {"lantern_id": "id"},
                    }
                ],
                "checks": [{"check": "json", "step": 1, "path": "name", "equals": _STEP_VALUE}],
                "fields": {"Lantern:name": ["name"]},
            }
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return path


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


_ENV = "SQUADOPS__LLM__MODEL=qwen3.8:27b\nENGINE_API_KEY=k-squad-000111\n"
_ENGINE_KEYS = "squadops: k-squad-000111\nguest:k-guest-000222\n#\tgone: k-gone-3\n"
_REGISTRY = {
    "credentials": [
        {
            "env": "ENGINE_API_KEY",
            "secret_file": "secrets/engine_keys.txt",
            "secret_key_label": "squadops",
        }
    ]
}


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A main checkout with one line's records, its neighbours' records, a secrets dir, an
    .env and a captured package."""
    main = tmp_path / "squad-ops"
    sets = main / "var" / "verification_sets"
    _write(sets / "1-8-1-fastapi-react" / "roll-01.json", '{"verdict": "accepted"}\n')
    _write(sets / "1-8-1-diagnostics" / "redelivery" / "shakeout.md", "# shakeout\n")
    _write(sets / "1-8-10-fastapi-react" / "roll-01.json", "{}\n")
    _write(sets / "1-8-0-nextjs" / "roll-01.json", "{}\n")
    _write(main / "secrets" / "db_password.txt", _DB_PASSWORD + "\n")
    _write(main / "secrets" / "pin.txt", "1234\n")
    _write(main / ".env", f"{_ENV}LANGFUSE_SECRET_KEY=lf-secret-value\n")
    _write(main / "infra" / "deploy_credentials.json", json.dumps(_REGISTRY))
    _write(main / "secrets" / "engine_keys.txt", _ENGINE_KEYS)
    _write(
        main / "site" / "content" / "releases" / "v1.8.1" / "package.yaml",
        yaml.safe_dump({"version": "1.8.1", "tag": "v1.8.1", "cycles": [{"id": "cyc_1"}]}),
    )
    monkeypatch.setattr(attach, "main_checkout", lambda _p: main)
    _suite(tmp_path / "heldout" / "suite.yaml")
    return main


def _containers(**env):
    """Containers by name, each with its environment as pairs."""
    born = datetime(2026, 10, 3, tzinfo=UTC)
    return [
        deploy_secrets.Container(f"squadops-{name}", name, born, tuple(pairs))
        for name, pairs in env.items()
    ]


def _run(box, tmp_path, *args, deploy=(), public=None, suites=None):
    suites = str(tmp_path / "heldout" / "suite.yaml") if suites is None else suites
    return attach.main(
        ["1.8.1", "--out-dir", str(tmp_path), *args],
        containers=_containers(**(deploy if isinstance(deploy, dict) else {"max": deploy})),
        public_in=lambda value: list((public or {}).get(value, ())),
        environ={attach.HELDOUT_SUITES_ENV: suites},
    )


def _approved(box, tmp_path, monkeypatch) -> str:
    """The preview's checksum, as the operator reads it before approving the upload."""
    with monkeypatch.context() as m:
        m.setattr(attach.subprocess, "run", lambda *a, **k: pytest.fail("preview acted"))
        assert _run(box, tmp_path) == 0
    return hashlib.sha256((tmp_path / "squadops-1.8.1-records.tar.gz").read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (f"login failed for postgres:{_DB_PASSWORD}@db", "the value of secrets/db_password.txt"),
        ("key lf-secret-value in a header", "the value of .env LANGFUSE_SECRET_KEY"),
        ("token eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJhZG1pbiJ9.c2lnbmF0dXJlLXZhbHVl", "jwt"),
        ("public pk-lf-1234abcd-5678", "langfuse key"),
        ("export KEY=sk-proj-abcdefghijklmnopqrstuvwx", "api key (sk-)"),
        (
            "from the deploy: deploy-only-secret-9",
            "the value of deploy env SQUADOPS__AUTH__CLIENT_SECRET (squadops-max)",
        ),
    ],
)
def test_a_credential_in_any_record_refuses_the_upload(
    box, tmp_path, monkeypatch, capsys, line, kind
):
    """Entered at ``main`` as the operator runs it, with ``--upload``. Bug this catches: a
    record carrying a secret uploaded to a public Release. The value is never printed."""
    _write(box / "var/verification_sets/1-8-1-diagnostics/redelivery/driver.log", f"a\n{line}\n")
    monkeypatch.setattr(
        attach.subprocess, "run", lambda *a, **k: pytest.fail("uploaded despite a hit")
    )

    rc = _run(
        box,
        tmp_path,
        "--upload",
        "--expect-sha256",
        "any",
        deploy=[("SQUADOPS__AUTH__CLIENT_SECRET", "deploy-only-secret-9")],
    )

    out = capsys.readouterr().out
    assert rc == 1
    assert f"var/verification_sets/1-8-1-diagnostics/redelivery/driver.log:2  {kind}" in out
    assert _DB_PASSWORD not in out and "deploy-only-secret-9" not in out


def test_a_clean_line_is_uploaded_and_recorded_in_its_package(box, tmp_path, monkeypatch):
    """Bug this catches: the package naming a sha256 that is not the uploaded file's, or the
    rest of the captured package disturbed by the write. Only the line's own records go in."""
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    approved = _approved(box, tmp_path, monkeypatch)
    monkeypatch.setattr(attach.subprocess, "run", fake_run)

    assert _run(box, tmp_path, "--upload", "--expect-sha256", approved) == 0

    tarball = tmp_path / "squadops-1.8.1-records.tar.gz"
    assert calls == [["gh", "release", "upload", "v1.8.1", str(tarball)]]
    package = yaml.safe_load((box / "site/content/releases/v1.8.1/package.yaml").read_text())
    assert package["cycles"] == [{"id": "cyc_1"}]
    assert package["records"]["sha256"] == hashlib.sha256(tarball.read_bytes()).hexdigest()
    assert package["records"]["files"] == 2
    import tarfile

    with tarfile.open(tarball) as tar:
        assert sorted(tar.getnames()) == [
            "squadops-1.8.1-records/var/verification_sets/1-8-1-diagnostics/redelivery/shakeout.md",
            "squadops-1.8.1-records/var/verification_sets/1-8-1-fastapi-react/roll-01.json",
        ]


def test_a_failed_upload_leaves_the_package_untouched(box, tmp_path, monkeypatch):
    """Bug this catches: a package that names an asset the Release never received."""
    package = box / "site/content/releases/v1.8.1/package.yaml"
    before = package.read_text()
    approved = _approved(box, tmp_path, monkeypatch)
    monkeypatch.setattr(
        attach.subprocess,
        "run",
        lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="release not found"),
    )

    assert _run(box, tmp_path, "--upload", "--expect-sha256", approved) == 1
    assert package.read_text() == before


def test_two_builds_of_the_same_records_are_the_same_bytes(box, tmp_path, monkeypatch):
    """#1732 (the 1.8.2 cut: approved 9edda486…, uploaded 791ad261…, every member identical).
    Bug this catches: the gzip header stamping the build time, so the preview the owner approved
    and the upload's rebuild are never the same file. The clock moves between the builds."""
    import gzip

    members = attach.collect_records(box, "1-8-1", None)
    first = attach.build_tarball(members, tmp_path / "a.tar.gz", "top")
    monkeypatch.setattr(gzip.time, "time", lambda: 2_000_000_000.0)
    second = attach.build_tarball(members, tmp_path / "b.tar.gz", "top")

    assert first == second
    assert (tmp_path / "a.tar.gz").read_bytes() == (tmp_path / "b.tar.gz").read_bytes()


def test_an_upload_whose_rebuild_differs_from_the_approved_preview_uploads_nothing(
    box, tmp_path, monkeypatch, capsys
):
    """Bug this catches: records changed between the owner's approval and the upload, and the
    changed tarball published anyway — the approval was of other bytes."""
    package = box / "site/content/releases/v1.8.1/package.yaml"
    before = package.read_text()
    approved = _approved(box, tmp_path, monkeypatch)
    _write(box / "var/verification_sets/1-8-1-fastapi-react/roll-02.json", "{}\n")
    monkeypatch.setattr(
        attach.subprocess, "run", lambda *a, **k: pytest.fail("uploaded a different tarball")
    )

    assert _run(box, tmp_path, "--upload", "--expect-sha256", approved) == 1

    assert f"not the approved {approved}" in capsys.readouterr().out
    assert package.read_text() == before


def test_an_upload_without_the_approved_checksum_is_refused(box, tmp_path, monkeypatch, capsys):
    """Require, don't default: an upload that names no approved checksum has nothing to be
    checked against, so it is the pre-#1732 shape by another route."""
    monkeypatch.setattr(attach.subprocess, "run", lambda *a, **k: pytest.fail("uploaded"))

    with pytest.raises(SystemExit) as exit_:
        _run(box, tmp_path, "--upload")

    assert exit_.value.code == 2
    assert "--upload requires --expect-sha256" in capsys.readouterr().err


def test_the_preview_uploads_nothing_and_names_a_secret_too_short_to_scan(
    box, tmp_path, monkeypatch, capsys
):
    """Bug this catches: a preview that acts, or a short secret silently left out of the scan."""
    monkeypatch.setattr(attach.subprocess, "run", lambda *a, **k: pytest.fail("preview acted"))

    assert _run(box, tmp_path) == 0

    out = capsys.readouterr().out
    assert "unscanned (shorter than 6 chars): secrets/pin.txt" in out
    assert "clean: no credential and no held-out content found" in out


def test_env_values_are_scanned_only_for_secret_names_and_never_for_references(box):
    """Bug this catches: every .env value scanned (a model name or a URL buries a real hit in
    false ones), or a ``secret://`` reference scanned as if it were the secret."""
    pairs = [
        ("SQUADOPS__LLM__MODEL", "qwen3.8:27b"),
        ("SQUADOPS__AUTH__CLIENT_SECRET", "secret://agent_client_secret"),
        ("POSTGRES_PASSWORD", "hunter22"),
        ("SQUADOPS__LANGFUSE__PUBLIC_KEY", "pk-lf-abc"),
    ]
    held = deploy_secrets.known_secrets(box, _containers(max=pairs), to_publish=True)
    assert [s.source for s in held if s.source.startswith("deploy env")] == [
        "deploy env POSTGRES_PASSWORD (squadops-max)",
        "deploy env SQUADOPS__LANGFUSE__PUBLIC_KEY (squadops-max)",
    ]


@pytest.mark.parametrize(
    ("leaked", "source"),
    [
        ("k-guest-000222", "secrets/engine_keys.txt, line 2"),
        ("k-gone-3", "secrets/engine_keys.txt, line 3"),
    ],
    ids=["another-clients", "one-switched-off"],
)
def test_a_key_of_the_engines_other_clients_refuses_the_upload(
    box, tmp_path, capsys, leaked, source
):
    """The review of #3843, at this reader. Bug caught: the key file taken as one value of several
    lines, which no record holds, so only the squad's own key was looked for."""
    _write(box / "var/verification_sets/1-8-1-diagnostics/redelivery/driver.log", f"{leaked}\n")
    assert _run(box, tmp_path) == 1
    out = capsys.readouterr().out
    assert f"driver.log:1  the value of {source}" in out and leaked not in out


def test_a_line_with_no_records_attaches_nothing(tmp_path, monkeypatch):
    main = tmp_path / "empty"
    (main / "var" / "verification_sets").mkdir(parents=True)
    monkeypatch.setattr(attach, "main_checkout", lambda _p: main)
    environ = {attach.HELDOUT_SUITES_ENV: str(_suite(tmp_path / "suite.yaml"))}
    assert attach.main(["1.8.1", "--out-dir", str(tmp_path)], containers=[], environ=environ) == 1


def test_a_version_that_is_not_semver_is_refused():
    with pytest.raises(SystemExit, match="MAJOR.MINOR.PATCH"):
        attach.line_of("1.8")


# --- #1941 item 6: the line's campaigns' outputs ride the same tarball and the same scan ---

_SINCE = "2026-10-01T19:05:17-04:00"  # the previous tag's commit
_UNTIL = "2026-10-06T12:00:00-04:00"  # this tag's commit


def _published_log(folder: Path, text: str) -> str:
    """A log and its manifest, by the archive's own naming and format. Returns the log's name."""
    sha = hashlib.sha256(text.encode()).hexdigest()
    name = f"squadops-neo.{sha[:16]}.log"
    _write(folder / name, text)
    files = {"squadops-neo": {"file": name, "sha256": sha}}
    _write(folder / "manifest.json", json.dumps({"format": log_archive.FORMAT, "files": files}))
    return name


@pytest.fixture
def campaigns(box, monkeypatch):
    """Provenance naming the line's campaign, one before the window and one after it, one the
    line names with nothing on this box; and an operator's campaign that no provenance names."""
    from datetime import datetime

    def entry(cid, created):
        return {"campaign_id": cid, "created": created, "definitions": []}

    _write(
        box / "examples/03_group_run/campaigns/provenance.yaml",
        yaml.safe_dump(
            {
                "campaigns": [
                    entry("cmp_line", "2026-10-04T08:58:32.439865+00:00"),
                    entry("cmp_prior", "2026-09-30T10:00:00+00:00"),
                    entry("cmp_next", "2026-10-07T10:00:00+00:00"),
                    entry("cmp_gone", "2026-10-03T10:00:00+00:00"),
                ]
            }
        ),
    )
    runs, logs = box / "var" / "campaigns", box / "var" / "campaign_logs"
    _published_log(logs / "cmp_line" / "cyc_1", "a window\n")
    _write(runs / "cmp_line" / "proofs" / "1802-live-lease-proof.log", "5 of 5\n")
    _write(runs / "cmp_line.archive.log", "cyc_1: 10 bytes\n")
    _write(runs / "cmp_prior" / "logs" / "x.log", "an earlier line's\n")
    _write(runs / "cmp_next" / "logs" / "x.log", "a later line's\n")
    _published_log(logs / "cmp_operator" / "cyc_9", "an operator's own\n")
    window = (datetime.fromisoformat(_SINCE), datetime.fromisoformat(_UNTIL))
    monkeypatch.setattr(attach, "tag_window", lambda _main, _tag: window)
    return box


def test_the_lines_campaigns_are_carried_and_every_other_is_left_and_named(
    campaigns, tmp_path, monkeypatch, capsys
):
    """Entered at ``main``, preview then upload. Bugs this catches: the 2.0 set's evidence left
    on one box (the tarball took only ``var/verification_sets/``); another line's campaign
    carried; an operator's campaign published because it sits in the same directory; and a
    campaign the line names silently missing."""
    approved = _approved(campaigns, tmp_path, monkeypatch)
    out = capsys.readouterr().out
    monkeypatch.setattr(
        attach.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", "")
    )

    assert _run(campaigns, tmp_path, "--upload", "--expect-sha256", approved) == 0

    import tarfile

    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        names = sorted(n.removeprefix("squadops-1.8.1-records/") for n in tar.getnames())
    window = hashlib.sha256(b"a window\n").hexdigest()[:16]
    assert [n for n in names if n.startswith("var/campaign")] == [
        "var/campaign_logs/cmp_line/cyc_1/manifest.json",
        f"var/campaign_logs/cmp_line/cyc_1/squadops-neo.{window}.log",
        "var/campaigns/cmp_line.archive.log",
        "var/campaigns/cmp_line/proofs/1802-live-lease-proof.log",
    ]
    package = yaml.safe_load((campaigns / "site/content/releases/v1.8.1/package.yaml").read_text())
    assert package["records"]["campaigns"] == ["cmp_line"]
    assert package["records"]["files"] == 6
    assert "campaigns carried: 1 (cmp_line)" in out
    assert "no outputs on this box: cmp_gone" in out
    assert "not carried, named by no provenance.yaml: cmp_operator" in out


@pytest.mark.parametrize(
    ("left", "text"),
    [
        ("squadops-max.0123456789abcdef.log", "a pass that was stopped wrote this\n"),
        ("squadops-neo.fedcba9876543210.log.part", "half a li"),
        ("manifest.json.part", '{"format": '),
        ("notes.txt", "somebody's own\n"),
    ],
)
def test_a_log_no_manifest_publishes_is_named_and_left(campaigns, tmp_path, capsys, left, text):
    """Entered at ``main``. Bug this catches: a file that a stopped pass of the archive left behind,
    published as the Campaign's log (#3850)."""
    file = f"var/campaign_logs/cmp_line/cyc_1/{left}"
    _write(campaigns / file, text)

    assert _run(campaigns, tmp_path) == 0

    assert f"no manifest publishes it as it is: {file}" in capsys.readouterr().out
    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        carried = [n for n in tar.getnames() if "/cyc_1/" in n]
    assert len(carried) == 2 and not any(n.endswith(left) for n in carried)


@pytest.mark.parametrize(
    "fault", ["changed", "a link", "a linked manifest", "no manifest", "another format"]
)
def test_a_log_that_isnt_as_its_manifest_records_it_is_never_carried(
    campaigns, tmp_path, capsys, fault
):
    """Bugs this catches: a log changed after it was archived, or a link to a file outside the archive,
    published as evidence; and a folder with no manifest that reads now, carried whole."""
    folder = campaigns / "var/campaign_logs/cmp_line/cyc_1"
    log = folder / _published_log(folder, "a window\n")
    manifest = folder / "manifest.json"
    if fault == "changed":
        log.write_text("another window\n")
    elif fault == "a link":
        _write(tmp_path / "elsewhere.log", "a window\n")
        log.unlink()
        log.symlink_to(tmp_path / "elsewhere.log")
    elif fault == "a linked manifest":
        manifest.rename(tmp_path / "elsewhere.json")
        manifest.symlink_to(tmp_path / "elsewhere.json")
    elif fault == "no manifest":
        manifest.unlink()
    else:
        manifest.write_text(manifest.read_text().replace(f": {log_archive.FORMAT},", ": 1,"))

    assert _run(campaigns, tmp_path) == 0

    assert (
        f"no manifest publishes it as it is: {log.relative_to(campaigns)}"
        in capsys.readouterr().out
    )
    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        assert not any(n.endswith(log.name) for n in tar.getnames())


def test_a_credential_in_a_campaigns_log_refuses_the_upload(
    campaigns, tmp_path, monkeypatch, capsys
):
    """Bug this catches: the campaigns' log windows (container logs, the likeliest place for a
    token) added to a public tarball outside the scan."""
    jwt = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJhZG1pbiJ9.c2lnbmF0dXJlLXZhbHVl"
    cycle = "var/campaign_logs/cmp_line/cyc_1"
    log = f"{cycle}/{_published_log(campaigns / cycle, f'ok{chr(10)}Bearer {jwt}{chr(10)}')}"
    monkeypatch.setattr(attach.subprocess, "run", lambda *a, **k: pytest.fail("uploaded"))

    assert _run(campaigns, tmp_path, "--upload", "--expect-sha256", "any") == 1

    out = capsys.readouterr().out
    assert f"{log}:2  jwt" in out
    assert jwt not in out


def test_the_lines_window_runs_from_the_previous_tag_by_version_order(tmp_path):
    """Read from real tags. Bugs this catches: the previous tag taken by string order (v1.10.0
    after v1.9.0 is the version that follows; lexically it sorts before), or a records attach
    before the tag that names the window's end."""
    from datetime import datetime

    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args, date=None):
        env = {"GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date} if date else {}
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            check=True,
            capture_output=True,
            env={**os.environ, **env},
        )

    git("init", "-q")
    for version, date in [
        ("v1.9.0", "2026-09-01T10:00:00+00:00"),
        ("v1.10.0", "2026-09-20T10:00:00+00:00"),
    ]:
        git("commit", "-q", "--allow-empty", "-m", version, date=date)
        git("tag", version)

    since, until = attach.tag_window(repo, "v1.10.0")

    assert (since, until) == (
        datetime.fromisoformat("2026-09-01T10:00:00+00:00"),
        datetime.fromisoformat("2026-09-20T10:00:00+00:00"),
    )
    assert attach.tag_window(repo, "v1.9.0")[0] is None
    with pytest.raises(SystemExit, match="tag v2.0.0 not found"):
        attach.tag_window(repo, "v2.0.0")


@pytest.mark.parametrize(
    ("public", "rc"), [({}, 1), ({"provider-word": ["docker-compose.yml"]}, 0)]
)
def test_a_secret_the_repository_already_carries_is_named_not_refused(
    box, tmp_path, monkeypatch, capsys, public, rc
):
    """The 2.0.0 cut's refusal: the Keycloak database password, committed in docker-compose.yml,
    is also the auth provider's name that every runtime log prints, so every campaign log was
    "a credential". Bug this catches: either that false refusal, or the value silently dropped.
    A value the public repository carries cannot leak through the tarball; one it does not carry
    still refuses."""
    _write(box / "var/verification_sets/1-8-1-diagnostics/redelivery/driver.log", "provider-word\n")
    monkeypatch.setattr(attach.subprocess, "run", lambda *a, **k: pytest.fail("preview acted"))

    assert _run(box, tmp_path, deploy=[("KC_DB_PASSWORD", "provider-word")], public=public) == rc

    out = capsys.readouterr().out
    named = "not scanned, already public: the value of deploy env KC_DB_PASSWORD (squadops-max) is committed in docker-compose.yml"
    assert (named in out) is bool(public)


@pytest.mark.parametrize("leaked", ["wax-lantern-9", "orchard-gate-4", "orchard-gate-5"])
def test_a_private_value_refuses_whatever_else_has_its_name(box, tmp_path, capsys, leaked):
    """The review of #3666, finding 2. Two containers held two values under one name, the public one's
    file made both public, and the private one would have gone out with the release. A name that the
    ``.env`` sets twice is the same case. The refusal says which of them it found."""
    _write(box / ".env", f"{_ENV}GATE_PASSWORD=orchard-gate-4\nGATE_PASSWORD=orchard-gate-5\n")
    _write(box / "var/verification_sets/1-8-1-diagnostics/redelivery/driver.log", f"{leaked}\n")
    deploy = {
        "keycloak": [("DB_PASSWORD", "provider-word")],
        "neo": [("DB_PASSWORD", "wax-lantern-9")],
        "eve": [("DB_PASSWORD", "wax-lantern-9")],
    }

    assert _run(box, tmp_path, deploy=deploy, public={"provider-word": ["compose.yml"]}) == 1

    out = capsys.readouterr().out
    source = {
        "wax-lantern-9": "deploy env DB_PASSWORD (squadops-neo, squadops-eve)",
        "orchard-gate-4": ".env GATE_PASSWORD, value 1 of 2",
        "orchard-gate-5": ".env GATE_PASSWORD, value 2 of 2",
    }[leaked]
    assert out.count("driver.log:1") == 1 and f"driver.log:1  the value of {source}" in out
    assert "the value of deploy env DB_PASSWORD (squadops-keycloak) is committed" in out
    assert leaked not in out


def test_a_value_is_public_by_itself_and_not_by_its_source():
    """The same finding, at the rule both readers share: whatever a source is called, it decides
    nothing about another value."""
    one, other = attach.Secret("env X", "provider-word"), attach.Secret("env X", "wax-lantern-9")

    kept, public = attach.split_public(
        [one, other], lambda value: ["compose.yml"] if value == one.value else []
    )

    assert (kept, public) == ([other], [("env X", "compose.yml")])


@pytest.mark.parametrize(
    "missing", ["a-container", "the-env-file", "a-credential", "the-key-file", "a-key-alone"]
)
def test_a_release_isnt_scanned_with_part_of_the_deploys_credentials(
    box, tmp_path, monkeypatch, missing
):
    """The review of #3666, finding 1, at this reader: a container that couldn't be inspected, or no
    ``.env``, left its credentials out of the scan, which then called the tarball clean."""

    def docker(command, **_options):
        listing = command[1] == "ps"
        said = "squadops-max\n" if listing else ""
        return subprocess.CompletedProcess(command, int(not listing), stdout=said, stderr="")

    environ = {attach.HELDOUT_SUITES_ENV: str(tmp_path / "heldout" / "suite.yaml")}
    if missing == "the-env-file":
        (box / ".env").unlink()
    if missing == "the-key-file":
        (box / "secrets/engine_keys.txt").unlink()
    if missing == "a-key-alone":  # switched off, with no label and no digit (#3849)
        _write(box / "secrets/engine_keys.txt", f"{_ENGINE_KEYS}# waxlanternorchard\n")
    if missing == "a-credential":
        more = {"credentials": [*_REGISTRY["credentials"], {"env": "NEW_PASSWORD"}]}
        _write(box / "infra/deploy_credentials.json", json.dumps(more))
    monkeypatch.setattr(attach.subprocess, "run", docker)

    with pytest.raises(deploy_secrets.DeployUnreadable):
        attach.main(
            ["1.8.1", "--out-dir", str(tmp_path)],
            containers=None if missing == "a-container" else _containers(max=[]),
            environ=environ,
        )

    assert not list(tmp_path.glob("*.tar.gz"))


def test_a_key_of_several_lines_is_never_public_by_one_of_them(tmp_path):
    """Git reads one pattern a line. Bug caught: a private key that nobody committed taken for a public
    value, and served, because a document shows how such a key begins."""
    repo = tmp_path / "repo"
    begins = "-----BEGIN RSA PRIVATE " + "KEY-----"
    _write(repo / "docs.md", f"It begins with {begins}\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "docs.md"], check=True)

    assert attach.tracked_files_with(repo, begins) == ["docs.md"]
    assert attach.tracked_files_with(repo, f"{begins}\norchardorchard\n") == []


def test_only_a_tracked_file_makes_a_value_public(tmp_path, monkeypatch):
    """Bug this catches: the deploy's own untracked ``.env`` counted as "the repository", so every
    real secret it holds would be skipped as public. Read from a real git repository. Or the value on
    git's command line, where each release showed every secret to every account on the box (#3770)."""
    repo = tmp_path / "repo"
    _write(repo / "docker-compose.yml", "KC_DB_PASSWORD: provider-word\n")
    _write(repo / ".env", "REAL_SECRET=never-committed-value\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "docker-compose.yml"], check=True)
    started, run = [], subprocess.run
    monkeypatch.setattr(
        subprocess, "run", lambda a, **k: started.append(" ".join(a)) or run(a, **k)
    )

    assert attach.tracked_files_with(repo, "provider-word") == ["docker-compose.yml"]
    assert attach.tracked_files_with(repo, "never-committed-value") == []
    assert len(started) == 2
    assert "provider-word" not in started[0] and "never-committed-value" not in started[1]


@pytest.fixture
def engine_records(box, monkeypatch):
    """Engine records from inside the line's window, on each of its boundary days, and from
    before and after it; and one whose name carries no day."""
    from datetime import datetime

    replay = box / "var" / "engine_replay"
    _write(replay / "2026-10-04-held-out" / "ollama" / "a.jsonl", '{"line": "data: {}"}\n')
    _write(replay / "2026-10-04-held-out" / "reading.json", '{"speed_gate": true}\n')
    _write(replay / "2026-09-30-tuning" / "tf" / "a.jsonl", "an earlier line's\n")
    _write(replay / "2026-10-07-next" / "tf" / "a.jsonl", "a later line's\n")
    _write(replay / "split-2199.json", "{}\n")
    switch = box / "var" / "engine_switch"
    _write(switch / "20261001T230000Z-to-tensorfold.jsonl", '{"step": "start"}\n')
    _write(switch / "20261006T150000Z-to-ollama.jsonl", '{"step": "restore"}\n')
    _write(switch / "20260930T100000Z-status.jsonl", "{}\n")
    window = (datetime.fromisoformat(_SINCE), datetime.fromisoformat(_UNTIL))
    monkeypatch.setattr(attach, "tag_window", lambda _main, _tag: window)
    return box


def test_the_lines_engine_records_are_carried_and_an_undated_one_is_named(
    engine_records, tmp_path, monkeypatch, capsys
):
    """Entered at ``main``, preview then upload. Bugs this catches: the TensorFold gates'
    records (each arm's every request and stream event, and the reading) left on one box, since
    they sit outside ``var/verification_sets/``; another line's run or switch carried; a record
    from a tag's own day dropped by both lines; and an undated record silently left behind."""
    approved = _approved(engine_records, tmp_path, monkeypatch)
    out = capsys.readouterr().out
    monkeypatch.setattr(
        attach.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", "")
    )

    assert _run(engine_records, tmp_path, "--upload", "--expect-sha256", approved) == 0

    import tarfile

    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        names = sorted(n.removeprefix("squadops-1.8.1-records/") for n in tar.getnames())
    assert [n for n in names if n.startswith(("var/engine_replay/", "var/engine_switch/"))] == [
        "var/engine_replay/2026-10-04-held-out/ollama/a.jsonl",
        "var/engine_replay/2026-10-04-held-out/reading.json",
        "var/engine_switch/20261001T230000Z-to-tensorfold.jsonl",
        "var/engine_switch/20261006T150000Z-to-ollama.jsonl",
    ]
    package = yaml.safe_load(
        (engine_records / "site/content/releases/v1.8.1/package.yaml").read_text()
    )
    assert package["records"]["engine_records"] == [
        "var/engine_replay/2026-10-04-held-out",
        "var/engine_switch/20261001T230000Z-to-tensorfold.jsonl",
        "var/engine_switch/20261006T150000Z-to-ollama.jsonl",
    ]
    assert "not carried, its name begins with no day: var/engine_replay/split-2199.json" in out


def test_tensorfolds_key_in_an_engine_record_refuses_the_upload(
    engine_records, tmp_path, monkeypatch, capsys
):
    """Bug this catches: the engine's key left out of the scan of the records most likely to carry it,
    the engine's own requests and logs."""
    planted = "k-squad-000111"
    record = engine_records / "var/engine_replay/2026-10-04-held-out/ollama/a.jsonl"
    _write(record, f'{{"t": 0.1}}\n{{"headers": "Bearer {planted}"}}\n')
    monkeypatch.setattr(attach.subprocess, "run", lambda *a, **k: pytest.fail("uploaded"))

    assert _run(engine_records, tmp_path, "--upload", "--expect-sha256", "any") == 1

    out = capsys.readouterr().out
    named = "var/engine_replay/2026-10-04-held-out/ollama/a.jsonl:2  the value of"
    assert f"{named} .env ENGINE_API_KEY" in out
    assert f"{named} secrets/engine_keys.txt, line 1" in out
    assert planted not in out


# --- #2830: held-out content ------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        f'{{"json": {{"name": "{_STEP_VALUE}"}}}}',
        f"the proposal was shown: {_GOAL}",
    ],
    ids=["a step value", "a goal"],
)
def test_held_out_content_in_any_record_refuses_by_file_and_never_prints_it(
    box, tmp_path, capsys, line
):
    """#2830: the 2.5.0 preview scanned clean for credentials while 59 replay files held a suite's
    step values, found by hand. Bugs caught: a step value or a goal reaching the public Release;
    the refusal printing the value it found, which publishes it in the cut's log."""
    _write(box / "var" / "verification_sets" / "1-8-1-diagnostics" / "replay.jsonl", line + "\n")

    assert _run(box, tmp_path) == 1

    out = capsys.readouterr().out
    assert "1 held-out hit(s)" in out
    assert "var/verification_sets/1-8-1-diagnostics/replay.jsonl  held-out marker" in out
    assert "s-invented" in out
    assert _STEP_VALUE not in out and _GOAL not in out


def test_the_scan_refuses_to_run_with_no_suite_named(box, tmp_path, capsys):
    """Bug caught: an unset variable read as "nothing held out", so the scan skips and the
    tarball goes up unscanned, as each cut before this one did."""
    assert _run(box, tmp_path, suites="") == 2

    assert "SQUADOPS_HELDOUT_SUITES names no held-out suite" in capsys.readouterr().out
    assert not (tmp_path / "squadops-1.8.1-records.tar.gz").exists()


def test_a_withheld_file_is_left_out_and_recorded_with_its_reason(box, tmp_path, monkeypatch):
    """The named way to leave a file out (the 2.5.0 cut moved 59 by hand). Bug caught: a withheld
    file still in the tarball, or left out with no record of why on the package."""
    replay = box / "var" / "verification_sets" / "1-8-1-diagnostics" / "replay.jsonl"
    _write(replay, f'{{"name": "{_STEP_VALUE}"}}\n')
    listed = tmp_path / "withhold.yaml"
    listed.write_text(
        yaml.safe_dump(
            [{"member": "var/verification_sets/1-8-1-diagnostics/*.jsonl", "reason": "replay"}]
        )
    )
    digest = _approved_with(box, tmp_path, monkeypatch, "--withhold", str(listed))
    monkeypatch.setattr(
        attach.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
    )

    assert (
        _run(box, tmp_path, "--withhold", str(listed), "--upload", "--expect-sha256", digest) == 0
    )

    package = box / "site" / "content" / "releases" / "v1.8.1" / "package.yaml"
    records = yaml.safe_load(package.read_text())["records"]
    assert records["withheld"] == [
        {"member": "var/verification_sets/1-8-1-diagnostics/replay.jsonl", "reason": "replay"}
    ]
    assert records["scanned"]["heldout_markers"] == 2
    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        assert not [n for n in tar.getnames() if n.endswith("replay.jsonl")]


def test_a_withhold_entry_without_a_reason_is_refused(box, tmp_path, capsys):
    """Error: a file left out of a public Release says why. Bug caught: an entry with no reason
    accepted, so the package records a withholding nobody can explain."""
    listed = tmp_path / "withhold.yaml"
    listed.write_text(yaml.safe_dump([{"member": "var/verification_sets/*"}]))

    assert _run(box, tmp_path, "--withhold", str(listed)) == 2

    assert "entry 1 needs a member and a reason" in capsys.readouterr().out


def _approved_with(box, tmp_path, monkeypatch, *args) -> str:
    with monkeypatch.context() as m:
        m.setattr(attach.subprocess, "run", lambda *a, **k: pytest.fail("preview acted"))
        assert _run(box, tmp_path, *args) == 0
    return hashlib.sha256((tmp_path / "squadops-1.8.1-records.tar.gz").read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("member", "text", "says"),
    [
        (
            "var/verification_sets/1-8-1-diagnostics/map.json",
            '{"schema": "squadops.place_map/1", "states": []}\n',
            "a place map",
        ),
        (
            "var/verification_sets/1-8-1-diagnostics/states.json",
            '{"schema": "squadops.place_states/1", "states": []}\n',
            "a place's declared states",
        ),
        (
            "var/verification_sets/1-8-1-diagnostics/operation.json",
            '{"evidence": [{"name": "x", "media_type": "application/gzip+base64"}]}\n',
            "a state read's packed evidence",
        ),
        (
            "var/verification_sets/1-8-1-diagnostics/place_state.1-of-2.gz.b64",
            "H4sIAAAAAAAA\n",
            "a state read's packed evidence",
        ),
        (
            "var/verification_sets/1-8-1-diagnostics/play_screenshot.3.jpg",
            "/9j/4AAQSkZJRgABAQ\n",
            "a play's screenshots",
        ),
        (
            "var/verification_sets/1-8-1-diagnostics/operation.json",
            '{"evidence": {"play_screenshots.json": {"schema": "squadops.play_screenshots/1"}}}\n',
            "a play's screenshots",
        ),
        (
            "var/verification_sets/1-8-1-diagnostics/Kettle.client.spec.luau",
            'test("boils", function() end)\n',
            "a client spec",
        ),
    ],
    ids=[
        "a-map",
        "declared-states",
        "an-operation-holding-packed-evidence",
        "a-packed-part",
        "a-screenshot",
        "a-record-holding-the-screenshot-index",
        "a-client-spec",
    ],
)
def test_a_private_products_structure_is_left_out_by_type_and_recorded(
    box, tmp_path, monkeypatch, member, text, says
):
    """#3348. Bug caught: a place map or a state read, which lists a private product's whole
    structure and holds no credential or held-out value, carried onto the public Release because
    neither scan recognises it, or left out with no record of why."""
    _write(box / member, text)
    digest = _approved(box, tmp_path, monkeypatch)
    monkeypatch.setattr(
        attach.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
    )

    assert _run(box, tmp_path, "--upload", "--expect-sha256", digest) == 0

    package = box / "site" / "content" / "releases" / "v1.8.1" / "package.yaml"
    [left] = yaml.safe_load(package.read_text())["records"]["withheld"]
    assert left["member"] == member and left["reason"].startswith(says)
    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        names = tar.getnames()
    assert not [n for n in names if n.endswith(member.rsplit("/", 1)[1])]
    assert [n for n in names if n.endswith("roll-01.json")]


def test_a_withhold_list_cant_put_a_place_map_back_and_prose_about_one_is_kept(
    box, tmp_path, capsys
):
    """The edges: the type rule runs first, so a list naming the map leaves its entry unmatched
    rather than deciding for it; and a record that only mentions a place map is carried."""
    sets = box / "var" / "verification_sets" / "1-8-1-diagnostics"
    _write(sets / "map.json", '{"schema": "squadops.place_map/1"}\n')
    _write(sets / "notes.md", "the proposer was shown the place map's reduced view\n")
    listed = tmp_path / "withhold.yaml"
    listed.write_text(yaml.safe_dump([{"member": "*/map.json", "reason": "listed by hand"}]))

    assert _run(box, tmp_path, "--withhold", str(listed)) == 0

    out = capsys.readouterr().out
    assert "withheld: var/verification_sets/1-8-1-diagnostics/map.json — a place map" in out
    assert "a withhold entry matched no record: */map.json" in out
    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        assert [n for n in tar.getnames() if n.endswith("notes.md")]


def test_a_products_own_spec_isnt_left_out_as_a_client_spec(box, tmp_path, capsys):
    """SIP-0118 R5.19's edge. Bug caught: the rule for a client spec matching every Luau spec, or
    a file named only by the suffix."""
    sets = box / "var" / "verification_sets" / "1-8-1-diagnostics"
    _write(sets / "Kettle.spec.luau", 'test("boils", function() end)\n')
    _write(sets / ".client.spec.luau", "-- no name before the suffix\n")

    assert _run(box, tmp_path) == 0

    assert "a client spec" not in capsys.readouterr().out
    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        names = tar.getnames()
    assert [n for n in names if n.endswith("/Kettle.spec.luau")]
    assert [n for n in names if n.endswith("/.client.spec.luau")]


def test_a_web_products_own_jpeg_isnt_left_out_by_its_media_type(box, tmp_path, capsys):
    """#3333's edge. Bug caught: every record naming image/jpeg withheld, which would drop a web
    product's verification screenshots that belong on its Release."""
    sets = box / "var" / "verification_sets" / "1-8-1-diagnostics"
    _write(sets / "capture.json", '{"media_type": "image/jpeg", "route": "/runs"}\n')

    assert _run(box, tmp_path) == 0

    with tarfile.open(tmp_path / "squadops-1.8.1-records.tar.gz") as tar:
        assert [n for n in tar.getnames() if n.endswith("capture.json")]
