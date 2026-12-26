"""A Campaign's container logs, read by its reviewer and by nobody else (#3536; SIP-0109 §24fi).

Entered at the routes, over the reader the runtime uses, on a directory in the shape the archive
script writes. Every name, id and line here is invented.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.cycles.factory import create_campaign_logs
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.campaigns import campaign_logs_router, campaigns_router
from squadops.auth.models import ROLE_SCOPES, Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.models import CampaignNotFoundError, ControlOutcome
from squadops.scenarios.separation import MAY_ACCOMPANY_REVIEW

pytestmark = pytest.mark.auth

OURS, THEIRS = "cmp_0123456789ab", "cmp_fedcba987654"
CYCLE, LATER, THEIR_CYCLE = "cyc_0123456789ab", "cyc_aaaaaaaaaaaa", "cyc_fedcba987654"
LINE, THEIR_LINE = "2026-10-03 the lantern was hung\n", "2026-10-03 the other lantern fell\n"
LOGS = f"/api/v1/campaigns/{OURS}/logs"
LOG = f"{LOGS}/{CYCLE}/squadops-neo"


class _Row:
    def __init__(self, **fields) -> None:
        self.__dict__.update(fields)


class _Campaigns:
    """Two Campaigns, each with a cycle, and a launch of ours that never became one."""

    launched = {OURS: [CYCLE, LATER, None], THEIRS: [THEIR_CYCLE]}

    def __init__(self) -> None:
        self.acted: list[str] = []

    async def get_campaign(self, campaign_id):
        if campaign_id not in self.launched:
            raise CampaignNotFoundError(campaign_id)
        return _Row(campaign_id=campaign_id)

    async def control_log(self, campaign_id):
        return [_Row(actor=a, outcome=ControlOutcome.APPLIED) for a in self.acted]

    async def launch_intents(self, campaign_id):
        return [_Row(cycle_id=c) for c in self.launched[campaign_id]]


class _Cycles:
    async def list_runs(self, cycle_id):
        return []


class _Audit:
    def __init__(self) -> None:
        self.events: list = []

    def record(self, event) -> None:
        self.events.append(event)


def _archive(root: Path, campaign_id: str, cycle_id: str, text: str, **manifest) -> Path:
    folder = root / campaign_id / cycle_id
    folder.mkdir(parents=True, exist_ok=True)
    sha256 = hashlib.sha256(text.encode()).hexdigest()
    file = f"squadops-neo.{sha256[:16]}.log"
    (folder / file).write_text(text)
    stamp = datetime(2026, 10, 3, 15, tzinfo=UTC).isoformat()
    log = {
        "file": file, "bytes": len(text), "sha256": sha256,
        "read_to": stamp, "lost": False, "left_out": 3, "credentials_removed": 1,
    }  # fmt: skip
    whole = {
        "format": 4, "campaign_id": campaign_id, "cycle_id": cycle_id, "since": stamp,
        "until": stamp, "ended": True, "complete": True, "archived_at": stamp, "not_collected": [],
        "files": {"squadops-neo": log},
    }  # fmt: skip
    (folder / "manifest.json").write_text(json.dumps(whole | manifest))
    return folder


def _log(folder: Path) -> Path:
    """The file the manifest there names."""
    manifest = json.loads((folder / "manifest.json").read_text())
    return folder / manifest["files"]["squadops-neo"]["file"]


def _recorded(folder: Path, **changes) -> None:
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["files"]["squadops-neo"] |= changes
    (folder / "manifest.json").write_text(json.dumps(manifest))


class _World:
    def __init__(self, tmp_path: Path, *, mounted: bool = True) -> None:
        self.root = tmp_path / "campaign_logs"
        self.ours = _archive(self.root, OURS, CYCLE, LINE)
        self.theirs = _archive(self.root, THEIRS, THEIR_CYCLE, THEIR_LINE)
        self.campaigns, self.audit = _Campaigns(), _Audit()
        self.identity: Identity | None = None
        world, app = self, FastAPI()

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = world.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(campaigns_router)
        app.include_router(campaign_logs_router)
        register_domain_error_handlers(app)
        app.state.authz_port, app.state.audit_port = KeycloakAuthzAdapter(), self.audit
        app.state.campaign_registry, app.state.cycle_registry = self.campaigns, _Cycles()
        app.state.campaign_logs = create_campaign_logs(self.root) if mounted else None
        self.client = TestClient(app)

    def as_(self, user_id: str, *roles: str) -> TestClient:
        self.identity = Identity(
            user_id=user_id,
            display_name=user_id,
            roles=roles,
            scopes=tuple(sorted(scopes_for_roles(roles))),
            identity_type=IdentityType.SERVICE,
        )
        return self.client


@pytest.fixture
def w(tmp_path) -> _World:
    return _World(tmp_path)


def _code(response) -> str:
    return response.json()["detail"]["error"]["code"]


@pytest.mark.parametrize("role", [Role.OUTCOME_REVIEWER, Role.ADMIN])
def test_the_reviewer_and_the_owner_read_the_campaigns_logs(w, role):
    reader = w.as_("reader", role)

    listed, read = reader.get(LOGS), reader.get(LOG)

    assert listed.status_code == 200
    body = listed.json()
    window = body["windows"][0]
    assert [x["cycle_id"] for x in body["windows"]] == [CYCLE]
    assert (window["ended"], window["complete"], window["not_collected"]) == (True, True, [])
    assert window["logs"] == [
        {"service": "squadops-neo", "bytes": len(LINE), "lost": False, "left_out": 3,
         "sha256": hashlib.sha256(LINE.encode()).hexdigest(), "credentials_removed": 1,
         "read_to": "2026-10-03T15:00:00Z"}
    ]  # fmt: skip
    # A cycle with no archive is named, never left to read as a quiet one.
    assert (body["not_archived"], body["unreadable"]) == ([LATER], [])
    assert (read.status_code, read.text) == (200, LINE)
    assert read.headers["content-type"].startswith("text/plain")
    assert read.headers["cache-control"] == "no-store"
    assert [(e.actor_id, e.resource_type, e.resource_id, e.result) for e in w.audit.events] == [
        ("reader", "campaign_log", OURS, "success"),
        ("reader", "campaign_log", f"{OURS}/{CYCLE}/squadops-neo", "success"),
    ]


def test_a_log_that_couldnt_be_read_is_named_and_the_rest_is_served(w):
    """The review of #3666, finding 3. Bug caught: a reviewer told that a cycle's window is there, and
    left to take the container that failed for one that wrote nothing."""
    manifest = json.loads((w.ours / "manifest.json").read_text())
    failed = {"complete": False, "not_collected": ["squadops-neo", "squadops-max"]}
    (w.ours / "manifest.json").write_text(json.dumps(manifest | failed))
    reader = w.as_("reader", Role.OUTCOME_REVIEWER)

    window = reader.get(LOGS).json()["windows"][0]

    assert (window["complete"], window["not_collected"]) == (False, failed["not_collected"])
    assert [x["service"] for x in window["logs"]] == ["squadops-neo"]
    assert reader.get(LOG).text == LINE  # what an earlier pass had read
    assert reader.get(f"{LOGS}/{CYCLE}/squadops-max").status_code == 404


@pytest.mark.parametrize("role", sorted(set(ROLE_SCOPES) - {Role.ADMIN, Role.OUTCOME_REVIEWER}))
def test_no_other_role_reads_a_log(w, role):
    """Every role the code defines, the triage role among them, so one added later is refused.
    Bug caught: a log served to whoever may read the Campaign."""
    client = w.as_("someone", role)

    refused = [client.get(LOGS), client.get(LOG)]

    assert [(r.status_code, _code(r)) for r in refused] == [(403, "FORBIDDEN")] * 2
    assert not any("lantern" in r.text for r in refused)


@pytest.mark.parametrize("role", sorted(set(ROLE_SCOPES) - MAY_ACCOMPANY_REVIEW))
def test_a_reviewer_that_also_implements_reads_no_log(w, role):
    client = w.as_("both", Role.OUTCOME_REVIEWER, role)

    refused = [client.get(LOGS), client.get(LOG), client.get("/api/v1/campaigns/cmp_none/logs")]

    assert [(r.status_code, _code(r)) for r in refused] == [(403, "REVIEWER_ALSO_IMPLEMENTS")] * 3
    assert {e.result for e in w.audit.events} == {"denied"}


def test_a_reviewer_who_acted_in_the_campaign_reads_no_log_of_it(w):
    """Bug caught: whoever steered the Campaign reading it as its independent reviewer."""
    w.campaigns.acted = ["reader"]

    refused = w.as_("reader", Role.OUTCOME_REVIEWER).get(LOG)

    assert (refused.status_code, _code(refused)) == (403, "REVIEWER_ACTED_IN_CAMPAIGN")
    assert "lantern" not in refused.text


@pytest.mark.parametrize(
    "path",
    [
        f"{LOGS}/{THEIR_CYCLE}/squadops-neo",
        f"{LOGS}/{CYCLE}/squadops-max",
        f"{LOGS}/{CYCLE}/manifest.json",
        f"{LOGS}/{CYCLE}/..%2F..%2F{THEIRS}%2F{THEIR_CYCLE}%2Fsquadops-neo",
        f"{LOGS}/..%2F{THEIRS}%2F{THEIR_CYCLE}/squadops-neo",
        f"{LOGS}/{LATER}/squadops-neo",
    ],
    ids=["another-campaigns-cycle", "a-container-with-no-log", "the-manifest", "a-path-out",
         "a-cycle-that-is-a-path", "a-cycle-with-no-archive"],
)  # fmt: skip
def test_only_a_log_the_campaigns_own_manifest_names_is_found(w, path):
    """Bug caught: the caller's words reaching a path, or a Campaign's right used on another's."""
    answer = w.as_("reader", Role.OUTCOME_REVIEWER).get(path)

    assert answer.status_code == 404
    assert "fell" not in answer.text


def test_another_campaigns_folder_under_ours_is_not_served(w):
    """The registry says which cycles are the Campaign's, never the folders. Bug caught: a window
    copied or written under the wrong Campaign, listed and read there."""
    _archive(w.root, OURS, THEIR_CYCLE, THEIR_LINE)
    reader = w.as_("reader", Role.OUTCOME_REVIEWER)

    listed, read = reader.get(LOGS).json(), reader.get(f"{LOGS}/{THEIR_CYCLE}/squadops-neo")

    assert [x["cycle_id"] for x in listed["windows"]] == [CYCLE]
    assert (read.status_code, _code(read)) == (404, "CAMPAIGN_LOG_NOT_FOUND")


def _changed(w):
    _log(w.ours).write_text(LINE + "added by hand\n")


def _secret(w) -> tuple[Path, str]:
    secret = w.root.parent / "db_password"
    secret.write_text("wax-lantern-9")
    return secret, hashlib.sha256(secret.read_bytes()).hexdigest()


def _linked(w):
    """Whoever can plant a link can write its target's digest beside it."""
    secret, digest = _secret(w)
    _log(w.ours).unlink()
    _log(w.ours).symlink_to(secret)
    _recorded(w.ours, sha256=digest)


def _named_outside(w):
    _recorded(w.ours, sha256=_secret(w)[1], file="../../../db_password")


def _named_by_its_whole_path(w):
    secret, digest = _secret(w)
    _recorded(w.ours, sha256=digest, file=str(secret))


def _folder_linked(w):
    w.ours.rename(w.root / "elsewhere")
    w.ours.symlink_to(w.root / "elsewhere")


def _older(w):
    manifest = json.loads((w.ours / "manifest.json").read_text())
    del manifest["format"]
    (w.ours / "manifest.json").write_text(json.dumps(manifest | {"format": 1}))


def _another_cycles(w):
    (w.ours / "manifest.json").write_bytes((w.theirs / "manifest.json").read_bytes())


def _undated(w):
    manifest = json.loads((w.ours / "manifest.json").read_text())
    (w.ours / "manifest.json").write_text(json.dumps(manifest | {"since": "last night"}))


def _cut_short(w):
    (w.ours / "manifest.json").write_text('{"format": 4, "files"')


@pytest.mark.parametrize(
    ("broken", "listed_as"),
    [
        (_changed, "windows"),
        (_linked, "windows"),
        (_named_outside, "unreadable"),
        (_named_by_its_whole_path, "unreadable"),
        (_folder_linked, "unreadable"),
        (_older, "unreadable"),
        (_another_cycles, "unreadable"),
        (_cut_short, "unreadable"),
        (_undated, "unreadable"),
    ],
    ids=["edited", "a-link-to-a-secret", "a-name-that-leads-out", "a-whole-path", "a-linked-folder",
         "from-before-anything-was-taken-out", "another-cycles-manifest", "a-manifest-cut-short", "a-date-that-isnt-one"],
)  # fmt: skip
def test_a_file_that_isnt_the_one_the_archive_recorded_is_never_served(w, broken, listed_as):
    """Bugs caught: a file with a credential in it, put there by hand or by the archive before it
    took them out; and a link or a file's name, which in the container leads to the runtime's own
    secrets."""
    broken(w)
    reader = w.as_("reader", Role.OUTCOME_REVIEWER)

    listed, read = reader.get(LOGS).json(), reader.get(LOG)

    assert (read.status_code, _code(read)) == (503, "CAMPAIGN_LOG_UNREADABLE")
    assert not any(x in read.text for x in ("lantern", "by hand"))
    named = [x["cycle_id"] if isinstance(x, dict) else x for x in listed[listed_as]]
    assert named == [CYCLE]


def test_a_log_that_a_newer_one_replaces_while_it_is_read_is_read_again(w, monkeypatch):
    """The archive publishes a new manifest, then removes the files it doesn't name. Bug caught: a
    reader that had read the manifest before it told that the file was tampered with."""
    newer, old, opened = LINE + "2026-10-03 and lit\n", _log(w.ours), os.open

    def after_a_pass(path, *args, **kwargs):
        if Path(path) == old and old.exists():
            _archive(w.root, OURS, CYCLE, newer)
            old.unlink()
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", after_a_pass)

    assert w.as_("reader", Role.OUTCOME_REVIEWER).get(LOG).text == newer
    assert not old.exists()


def test_a_deploy_with_no_archive_says_so_and_an_unknown_campaign_is_not_found(tmp_path, w):
    bare = _World(tmp_path / "bare", mounted=False).as_("reader", Role.OUTCOME_REVIEWER)
    unknown = w.as_("reader", Role.OUTCOME_REVIEWER).get("/api/v1/campaigns/cmp_none/logs")

    assert (bare.get(LOGS).status_code, _code(bare.get(LOG))) == (503, "CAMPAIGN_LOGS_UNAVAILABLE")
    assert (unknown.status_code, _code(unknown)) == (404, "CAMPAIGN_NOT_FOUND")
