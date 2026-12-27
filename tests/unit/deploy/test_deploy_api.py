"""The deploy service over HTTP (SIP-0119 §3.2 to §3.4): who may ask for what, and what is answered.

The service behind it is the real one, on the in-memory host of ``world.py``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from squadops.auth.models import (
    ROLE_SCOPES,
    AuthUnavailableError,
    Identity,
    Role,
    TokenClaims,
    TokenExpiredError,
    TokenValidationError,
    scopes_for_roles,
)
from squadops.deploy.api import create_app, router
from squadops.deploy.models import Action, Covers
from squadops.deploy.release_files import ReleaseFiles
from squadops.deploy.rules import MigrationKind
from squadops.ports.auth.authentication import AuthPort
from squadops.ports.deploy import DeployHostPort, ReleaseFilesPort
from tests.unit.deploy.world import A, B, C, Deployment, ServiceStopped

_NOW = datetime(2026, 12, 26, tzinfo=UTC)


class Realm(AuthPort):
    """A token is ``<client>/<subject>/<role>``. The rest say what is wrong with them."""

    async def validate_token(self, token: str) -> TokenClaims:
        failures = {
            "expired": TokenExpiredError("Token has expired"),
            "forged": TokenValidationError("Signature verification failed"),
            "unreadable": AuthUnavailableError("The realm's keys couldn't be read: ConnectError"),
        }
        if token in failures:
            raise failures[token]
        client, subject, role = token.split("/")
        claims = {"azp": client, "preferred_username": f"{subject}-name"}
        return TokenClaims(subject, "realm", "aud", _NOW, _NOW, (role,), (), claims)

    async def resolve_identity(self, claims: TokenClaims) -> Identity:
        return Identity(
            user_id=claims.subject,
            display_name=claims.raw_claims["preferred_username"],
            roles=claims.roles,
            scopes=tuple(scopes_for_roles(claims.roles)),
            identity_type="service",
        )

    async def close(self) -> None: ...


class NoFiles(ReleaseFilesPort):
    def secrets(self):
        return ()

    def public(self, secrets):
        return {}

    def keep(self, file, content, *, at_most): ...

    def kept(self, sha256):
        return None

    def content(self, sha256):
        raise AssertionError("no file is kept here")

    def note(self, submission): ...

    def noted(self):
        return ()


def _as(role: str, *, client: str | None = None, subject: str | None = None) -> dict[str, str]:
    token = f"{client or f'{role}-client'}/{subject or f'{role}-subject'}/{role}"
    return {"Authorization": f"Bearer {token}"}


OWNER, DEPLOYER, VERIFIER = _as(Role.ADMIN), _as(Role.DEPLOYER), _as(Role.DEPLOY_VERIFIER)


@pytest.fixture
def d() -> Deployment:
    deployment = Deployment()
    deployment.adopted()
    return deployment


@pytest.fixture
def app(d: Deployment) -> FastAPI:
    # The release files' own tests give it a store: here it has none, and a caller gets past the scope.
    return create_app(
        d.service,
        auth=Realm(),
        procedure=lambda: "# Recover\n",
        release_files=ReleaseFiles(NoFiles()),
    )


@pytest.fixture
def http(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def _error(answer) -> dict:
    return answer.json()["detail"]["error"]


#: Every route but the liveness probe, with a body it takes and the one scope it asks for.
_ROUTES = [
    ("GET", "/api/v1/deploys/current", None, "deploys:read"),
    ("GET", "/api/v1/deploys/procedure", None, "deploys:read"),
    ("GET", "/api/v1/deploys", None, "deploys:read"),
    ("GET", "/api/v1/deploys/x", None, "deploys:read"),
    (
        "POST",
        "/api/v1/deploys",
        {"action": "deploy", "revision": B, "idempotency_key": "request-1"},
        "deploys:execute",
    ),
    ("POST", "/api/v1/deploys/x/verifications", None, "deploys:verify"),
    ("GET", "/api/v1/deploy-authorizations", None, "deploys:read"),
    (
        "POST",
        "/api/v1/deploy-authorizations",
        {"revision": B, "covers": "deploy", "hours": 1},
        "deploys:authorize",
    ),
    ("POST", "/api/v1/release-files", None, "release-files:submit"),
    ("GET", "/api/v1/release-files/x", None, "release-files:read"),
    ("GET", "/api/v1/release-files/x/content", None, "release-files:read"),
]

#: What each resource's path names its one record by.
_NAMED = {"/api/v1/deploys/x": "{record_id}", "/api/v1/release-files/x": "{sha256}"}


def _template(path: str) -> str:
    for start, name in _NAMED.items():
        if path.startswith(start):
            return path.replace("/x", f"/{name}", 1)
    return path


def test_every_route_of_the_service_is_in_the_table_above():
    """A route that is added without its scope being tried fails here."""
    served = {(m, r.path) for r in router.routes if isinstance(r, APIRoute) for m in r.methods}
    tried = {(m, _template(path)) for m, path, _, _ in _ROUTES}
    assert served == tried | {("GET", "/health")}


@pytest.mark.parametrize(("method", "path", "body", "scope"), _ROUTES)
def test_each_route_takes_the_roles_that_hold_its_scope_and_no_other(
    http, d, method, path, body, scope
):
    before = len(d.journal.lines())
    refused = {r for r in ROLE_SCOPES if scope not in ROLE_SCOPES[r]}
    for role in refused:
        answer = http.request(method, path, json=body, headers=_as(role))
        assert (answer.status_code, _error(answer)["code"]) == (403, "FORBIDDEN"), role
    assert http.request(method, path, json=body).status_code == 401
    assert len(d.journal.lines()) == before
    for role in set(ROLE_SCOPES) - refused:
        assert http.request(method, path, json=body, headers=_as(role)).status_code != 403, role


@pytest.mark.parametrize(
    ("token", "status", "code"),
    [
        ("expired", 401, "TOKEN_EXPIRED"),
        ("forged", 401, "INVALID_TOKEN"),
        # The realm is down and no key is kept: nobody can say whose token it is.
        ("unreadable", 503, "AUTH_UNAVAILABLE"),
    ],
)
def test_a_token_that_isnt_taken_says_which_way(http, token, status, code):
    answer = http.get("/api/v1/deploys/current", headers={"Authorization": f"Bearer {token}"})
    assert (answer.status_code, _error(answer)["code"]) == (status, code)


def test_a_deploy_from_its_authorization_to_its_verification(http, d):
    """The three parties, in order, each through the route it has."""
    preview = {"revision": C, "covers": "deploy", "hours": 4, "preview": True}
    said = http.post("/api/v1/deploy-authorizations", json=preview, headers=OWNER)
    assert (said.status_code, said.json()["authorization_id"]) == (200, None)
    ask = {"action": "deploy", "revision": C, "idempotency_key": "request-1"}
    refused = http.post("/api/v1/deploys", json=ask, headers=DEPLOYER)
    assert (refused.status_code, _error(refused)["code"]) == (409, "DEPLOY_REFUSED")
    assert _error(refused)["details"]["refusal"] == "not_authorized", "a preview authorizes nothing"

    given = http.post(
        "/api/v1/deploy-authorizations", json={**preview, "preview": False}, headers=OWNER
    )
    assert given.status_code == 201
    assert given.json()["facts"] == said.json()["facts"]

    begun = http.post("/api/v1/deploys", json=ask, headers=DEPLOYER)
    assert begun.status_code == 201, begun.text
    record_id = begun.json()["record_id"]
    again = http.post("/api/v1/deploys", json=ask, headers=DEPLOYER)
    assert (again.status_code, again.json()["record_id"]) == (200, record_id)

    path = f"/api/v1/deploys/{record_id}"
    waiting = http.get(path, headers=VERIFIER).json()
    assert waiting["state"] == "waiting_for_verification"
    assert waiting["requested_by"] == {
        "name": "deployer-subject-name",
        "client": "deployer-client",
        "role": "deployer",
    }
    verified = http.post(f"{path}/verifications", headers=VERIFIER)
    assert (verified.status_code, verified.json()["state"]) == (201, "verified")
    assert verified.json()["verification"]["result"] == "matched"
    current = http.get("/api/v1/deploys/current", headers=OWNER).json()
    assert current["known_good"] == {"revision": C, "record_id": record_id}
    assert current["verified_before_it"]["revision"] == A
    assert current["box_held_by"] is None


@pytest.mark.parametrize(
    "verifier",
    [
        _as(Role.DEPLOY_VERIFIER, client="deployer-client"),
        _as(Role.DEPLOY_VERIFIER, subject="deployer-subject"),
    ],
    ids=["the same client", "the same subject"],
)
def test_nobody_verifies_a_deploy_they_asked_for(http, d, verifier):
    d.authorize(B)
    ask = {"action": "deploy", "revision": B, "idempotency_key": "request-1"}
    record_id = http.post("/api/v1/deploys", json=ask, headers=DEPLOYER).json()["record_id"]
    answer = http.post(f"/api/v1/deploys/{record_id}/verifications", headers=verifier)
    assert answer.status_code == 403
    assert _error(answer)["details"]["refusal"] == "verifier_is_deployer"
    assert http.get(f"/api/v1/deploys/{record_id}", headers=OWNER).json()["verification"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"action": "restart"},
        {"command": "id"},
        {"revision": None},
        {"idempotency_key": 7},
    ],
)
def test_a_request_that_isnt_one_of_the_three_actions_is_refused_unread(http, d, change):
    before = len(d.journal.lines())
    ask = {"action": "deploy", "revision": B, "idempotency_key": "request-1", **change}
    answer = http.post("/api/v1/deploys", json=ask, headers=DEPLOYER)
    assert answer.status_code == 422
    assert set(_error(answer)) >= {"code", "message"}
    assert len(d.journal.lines()) == before


@pytest.mark.parametrize(
    "change",
    [
        {"revision": "$(touch /tmp/x)"},
        {"revision": f"{B};id"},
        # A pattern that ends in "$" takes this one.
        {"revision": f"{B}\n"},
        {"revision": f"--upload-pack=id{B}"},
        {"idempotency_key": "request-1`id`"},
        {"idempotency_key": "request-1\nid"},
        {"action": "deploy; id"},
        {"reason": "$(id)"},
    ],
    ids=lambda change: repr(next(iter(change.items()))),
)
def test_shell_text_in_a_request_reaches_neither_the_host_nor_the_journal(http, d, change):
    """Bug caught: a field that is checked loosely, or after the host was first asked about it."""
    d.authorize(B)
    lines, asked = len(d.journal.lines()), list(d.world.log)
    ask = {"action": "deploy", "revision": B, "idempotency_key": "request-1"}
    answer = http.post("/api/v1/deploys", json={**ask, **change}, headers=DEPLOYER)
    assert answer.status_code == 422
    assert len(d.journal.lines()) == lines and d.world.log == asked
    # The same request without it is taken.
    assert http.post("/api/v1/deploys", json=ask, headers=DEPLOYER).status_code == 201


def test_who_asks_and_under_which_key_reach_no_command(http, d):
    """The realm's names are no part of a request, and nothing here says what may be in them. Every
    command is run behind the host's port. Bug caught: a client's name or a key in a record's id, a
    backup's name or a hold's reason, each of which a command is given."""
    odd = "x'; $(id) \"& `id`"
    owner, deployer, verifier = (
        _as(role, client=f"{odd} {role} client", subject=f"{odd} {role}")
        for role in (Role.ADMIN, Role.DEPLOYER, Role.DEPLOY_VERIFIER)
    )
    given: dict[str, str] = {}

    def watched(name: str) -> Callable:
        method = getattr(d.world, name)

        def call(*args, **more):
            given[name] = f"{given.get(name, '')} {args} {more}"
            return method(*args, **more)

        return call

    for name in DeployHostPort.__abstractmethods__:
        setattr(d.world, name, watched(name))

    def ask(action: str, revision: str, key: str):
        body = {"action": action, "revision": revision, "idempotency_key": key}
        return http.post("/api/v1/deploys", json=body, headers=deployer)

    def authorize(revision: str, covers: str, **more: str) -> None:
        body = {"revision": revision, "covers": covers, "hours": 1, **more}
        answer = http.post("/api/v1/deploy-authorizations", json=body, headers=owner)
        assert answer.status_code == 201, answer.text

    def verify(answer) -> dict:
        path = f"/api/v1/deploys/{answer.json()['record_id']}/verifications"
        read = http.post(path, headers=verifier)
        assert (read.status_code, read.json()["state"]) == (201, "verified"), read.text
        return read.json()

    # A migration that a rollback restores over, so that every part of the host is asked.
    d.world.migrations[B] |= {"2400_split.sql": MigrationKind.RESTORE}
    authorize(B, "deploy")
    verify(ask("deploy", B, "a-key-of-theirs-1"))
    refused = ask("rollback", A, "a-key-of-theirs-2")
    assert _error(refused)["details"]["refusal"] == "restore_not_authorized"
    authorize(A, "restore", backup=_error(refused)["details"]["backup"])
    record = verify(ask("rollback", A, "a-key-of-theirs-2"))
    authorize(C, "rehearse")
    assert ask("rehearse", C, "a-key-of-theirs-3").json()["state"] == "rehearsed"

    acts = {"run_deploy", "take_backup", "restore", "write_hold", "write_runtime_record"}
    assert acts | {"rehearse"} <= set(given)
    assert not [name for name, what in given.items() if "a-key-of-theirs" in what]
    # The runtime's record of who verified, which it is sent as JSON.
    assert [name for name, what in given.items() if "$(id)" in what] == ["tell_verification"]
    # They are kept as they are, and read back.
    assert record["requested_by"]["name"] == f"{odd} deployer-name"
    assert record["verification"]["by"]["client"] == f"{odd} deploy-verifier client"


@pytest.mark.parametrize("hours", [0, -1, 7 * 24 + 1])
def test_an_authorization_stands_for_a_bounded_time(http, hours):
    body = {"revision": B, "covers": Covers.DEPLOY.value, "hours": hours}
    answer = http.post("/api/v1/deploy-authorizations", json=body, headers=OWNER)
    assert answer.status_code == 422


def test_an_unknown_record_and_a_failure_answer_in_the_standard_body(http, app):
    missing = http.get("/api/v1/deploys/dep-none", headers=OWNER)
    assert (missing.status_code, _error(missing)["code"]) == (404, "DEPLOY_NOT_FOUND")

    def fails() -> str:
        raise OSError("/home/someone/secret-path")

    app.state.procedure = fails
    failed = http.get("/api/v1/deploys/procedure", headers=OWNER)
    assert failed.status_code == 500
    assert "secret-path" not in failed.text


def test_the_way_back_by_hand_is_served_by_the_service_itself(http):
    answer = http.get("/api/v1/deploys/procedure", headers=DEPLOYER)
    assert (answer.status_code, answer.text) == (200, "# Recover\n")
    assert answer.headers["content-type"].startswith("text/markdown")


def test_starting_reads_the_journals_last_state(d, app):
    """A service that comes back in the middle of a deploy says so before it answers anything."""
    called: list[str] = []
    recover: Callable[[], None] = d.service.recover
    d.service.recover = lambda: (called.append("recover"), recover())  # type: ignore[method-assign]
    with TestClient(app) as http:
        assert called == ["recover"]
        assert http.get("/health").json() == {"status": "ok"}


def test_a_record_names_what_its_failed_step_found(http, d):
    """Bug caught (#3870): the writer that refused a rollback named in the service's journal alone, which
    nobody can read who has no shell on the box."""
    d.deployed(B)
    d.world.unlisted = ["role backdoor can log in"]
    ask = {"action": "rollback", "revision": A, "idempotency_key": "request-of-theirs"}
    record_id = http.post("/api/v1/deploys", json=ask, headers=DEPLOYER).json()["record_id"]

    record = http.get(f"/api/v1/deploys/{record_id}", headers=DEPLOYER).json()

    assert (record["state"], record["refusal"]) == ("failed", "writer_unlisted")
    assert record["found"] == {"writers": ["role backdoor can log in"]}


def test_an_interrupted_record_names_what_was_there_when_the_service_came_back(d):
    """Bug caught (#3870): a recovery that has to begin without knowing whether the step's own processes
    ended, and which revision each service runs."""

    def stop(name: str) -> None:
        if name == "run_checks":
            d.journal.dead = True
            raise ServiceStopped

    d.world.before = stop
    with pytest.raises(ServiceStopped):
        d.ask(Action.DEPLOY, B)
    d.world.end_processes_of = lambda _: None  # one of them doesn't end
    d.world.processes = ["4242 verify_loaded.py"]
    d.start()
    files = ReleaseFiles(NoFiles())
    app = create_app(d.service, auth=Realm(), procedure=str, release_files=files)

    [record, *_] = TestClient(app).get("/api/v1/deploys", headers=DEPLOYER).json()["deploys"]

    assert record["state"] == "interrupted"
    found = record["found"]
    assert found["still_running"] == ["4242 verify_loaded.py"]
    assert found["services"]["runtime-api"] == [B[:9], "running, healthy"]
    assert found["box_held_by"] == record["record_id"]
