"""
Code ↔ realm-export parity guards (#326).

The #270 role→scope bridge only works if every Role constant is backed by a
realm role in the Keycloak exports — a rename or dropped role on either side
silently strips permissions (exactly the class of bug behind #270). These
tests pin the two surfaces together.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from squadops.auth.models import ROLE_SCOPES, Role, Scope, scopes_for_roles

pytestmark = pytest.mark.auth

_REPO_ROOT = Path(__file__).resolve().parents[3]
_AUTH_DIR = _REPO_ROOT / "infra" / "auth"
_REALM_FILES = [
    "squadops-realm.json",
    "squadops-realm-local.json",
    "squadops-realm-cloud.json",
    "squadops-realm-lab.json",
]


def _load(fname: str) -> dict:
    return json.loads((_AUTH_DIR / fname).read_text())


@pytest.mark.parametrize("fname", _REALM_FILES)
class TestRealmParity:
    def test_every_code_role_exists_in_realm(self, fname):
        realm_roles = {r["name"] for r in _load(fname)["roles"]["realm"]}
        missing = set(ROLE_SCOPES) - realm_roles
        assert not missing, (
            f"{fname} lacks realm role(s) {sorted(missing)} that ROLE_SCOPES "
            "maps — tokens carrying them would imply no scopes"
        )

    def test_agent_client_is_confidential_service_account(self, fname):
        """#326: the squadops-agent client must exist, be confidential, and
        have service accounts on — otherwise agent containers cannot acquire
        heartbeat tokens via client credentials."""
        clients = {c["clientId"]: c for c in _load(fname)["clients"]}
        agent = clients.get("squadops-agent")
        assert agent is not None, f"{fname} missing squadops-agent client"
        assert agent["publicClient"] is False
        assert agent["serviceAccountsEnabled"] is True

    def test_agent_client_token_carries_runtime_audience(self, fname):
        """runtime-api validates aud=squadops-runtime; without the audience
        mapper every agent token would be rejected at validation."""
        clients = {c["clientId"]: c for c in _load(fname)["clients"]}
        agent = clients["squadops-agent"]
        audiences = [
            m["config"]["included.client.audience"]
            for m in agent.get("protocolMappers", [])
            if m.get("protocolMapper") == "oidc-audience-mapper"
        ]
        assert "squadops-runtime" in audiences

    def test_agent_service_account_holds_only_agent_role(self, fname):
        """Least privilege: the agent service account gets the agent role and
        nothing else (agents:write only — no cycle/task/admin scopes)."""
        users = {u.get("username"): u for u in _load(fname).get("users", [])}
        svc = users.get("service-account-squadops-agent")
        assert svc is not None, f"{fname} missing agent service-account user"
        assert svc.get("serviceAccountClientId") == "squadops-agent"
        assert svc.get("realmRoles") == ["agent"]


@pytest.mark.parametrize("fname", _REALM_FILES)
class TestWorkerClient:
    """SIP-0117 R5.3: a remote-execution worker's own identity, in every realm."""

    def test_the_worker_client_can_take_a_token_the_runtime_accepts(self, fname):
        """Bug caught: a client that can't use client credentials, or whose token lacks the
        runtime's audience, so every worker call is a 401 on that realm alone."""
        clients = {c["clientId"]: c for c in _load(fname)["clients"]}
        worker = clients["squadops-worker"]
        audiences = [
            m["config"]["included.client.audience"]
            for m in worker.get("protocolMappers", [])
            if m.get("protocolMapper") == "oidc-audience-mapper"
        ]
        assert (worker["publicClient"], worker["serviceAccountsEnabled"]) == (False, True)
        assert (worker["standardFlowEnabled"], worker["directAccessGrantsEnabled"]) == (
            False,
            False,
        )
        assert audiences == ["squadops-runtime"]

    def test_the_worker_client_commits_no_secret(self, fname):
        """Bug caught: a seed secret in the repository for a client whose holder is a machine
        outside the deploy. The realm sync sets the secret from ``.env``."""
        clients = {c["clientId"]: c for c in _load(fname)["clients"]}
        assert "secret" not in clients["squadops-worker"]

    def test_the_worker_service_account_holds_only_the_worker_role(self, fname):
        """Least privilege: a worker's token implies the workers API and nothing else."""
        users = {u.get("username"): u for u in _load(fname).get("users", [])}
        svc = users["service-account-squadops-worker"]
        assert svc.get("serviceAccountClientId") == "squadops-worker"
        assert svc.get("realmRoles") == ["worker"]


class TestWorkerRoleScopes:
    def test_only_the_worker_role_implies_the_workers_scope_and_it_implies_nothing_else(self):
        """Bug caught: the scope added to a person's role or the agent's, so a squad agent
        could claim an operation and report a result for it; or the worker role fattened with
        a cycle or task scope."""
        assert ROLE_SCOPES[Role.WORKER] == frozenset({Scope.WORKERS_SERVE})
        holders = {role for role, scopes in ROLE_SCOPES.items() if Scope.WORKERS_SERVE in scopes}
        assert holders == {Role.WORKER}

    def test_the_registry_names_the_worker_clients_secret_with_nothing_committed(self):
        registry = json.loads((_AUTH_DIR.parent / "deploy_credentials.json").read_text())
        [entry] = [
            c for c in registry["credentials"] if c.get("keycloak_client") == "squadops-worker"
        ]
        assert (entry["env"], entry["legacy"], entry["committed"]) == (
            "SQUADOPS_WORKER_CLIENT_SECRET",
            None,
            [],
        )


class TestDeployRoleScopes:
    """SIP-0119 §3.3 (#3532)."""

    def test_whoever_deploys_neither_verifies_nor_authorizes_and_the_box_is_not_theirs(self):
        """Bugs caught: one role that both deploys and verifies; the owner's account able to deploy or
        verify, so one person can do all three; and the hold given to a role other than the deploy
        service's and the owner's, or to the operator's, which ``box:operate`` is due to reach."""
        holders = {
            scope: {role for role, held in ROLE_SCOPES.items() if scope in held}
            for scope in ("deploys:read", "deploys:execute", "deploys:verify", "deploys:authorize",
                          "box:deploy")
        }  # fmt: skip

        assert holders == {
            "deploys:read": {Role.DEPLOYER, Role.DEPLOY_VERIFIER, Role.ADMIN},
            "deploys:execute": {Role.DEPLOYER},
            "deploys:verify": {Role.DEPLOY_VERIFIER},
            "deploys:authorize": {Role.ADMIN},
            "box:deploy": {Role.DEPLOY_SERVICE, Role.ADMIN},
        }
        assert [len(scopes_for_roles((r,))) for r in (Role.DEPLOYER, Role.DEPLOY_VERIFIER)] == [
            2,
            2,
        ]
        assert scopes_for_roles((Role.DEPLOY_SERVICE,)) == {"box:deploy"}

    def test_whoever_prepares_a_release_has_its_file_scanned_and_the_reviewer_only_reads_it(self):
        """SIP-0119 §6.5 (#3547). Bugs caught: the reviewer, or a deployer, able to put a file in the
        scan's place; and a preparer that can read the held-out suites or anything of a deploy."""
        holders = {
            scope: {role for role, held in ROLE_SCOPES.items() if scope in held}
            for scope in ("release-files:submit", "release-files:read")
        }

        assert holders == {
            "release-files:submit": {Role.RELEASE_PREPARER},
            "release-files:read": {Role.RELEASE_PREPARER, Role.OUTCOME_REVIEWER, Role.ADMIN},
        }
        assert scopes_for_roles((Role.RELEASE_PREPARER,)) == set(holders)

    @pytest.mark.parametrize("fname", _REALM_FILES)
    def test_the_deploy_service_is_a_client_the_runtime_accepts_with_one_role(self, fname):
        """Bugs caught: a client whose token lacks the runtime's audience, so the deploy service can't
        take the box on that realm alone; a seed secret committed for it; and its account, or a
        person's, holding a role that asks for a deploy."""
        realm = _load(fname)
        client = {c["clientId"]: c for c in realm["clients"]}["squadops-deploy-service"]
        audiences = [
            m["config"]["included.client.audience"]
            for m in client["protocolMappers"]
            if m["protocolMapper"] == "oidc-audience-mapper"
        ]
        holds = {
            u["username"]: (u.get("serviceAccountClientId"), u["realmRoles"])
            for u in realm["users"]
            if set(u.get("realmRoles", [])) & {"deployer", "deploy-verifier", "deploy-service"}
        }

        assert (client["publicClient"], client["serviceAccountsEnabled"]) == (False, True)
        assert (client["standardFlowEnabled"], client["directAccessGrantsEnabled"]) == (
            False,
            False,
        )
        assert audiences == ["squadops-runtime"]
        assert "secret" not in client
        assert holds == {
            "service-account-squadops-deploy-service": (
                "squadops-deploy-service", ["deploy-service"]
            )
        }  # fmt: skip

    def test_the_registry_names_the_deploy_services_secret_with_nothing_committed(self):
        """Bug caught: a client with no secret in the registry, so the realm sync leaves it with one
        nobody knows and the service can never sign in."""
        registry = json.loads((_AUTH_DIR.parent / "deploy_credentials.json").read_text())
        [entry] = [
            c
            for c in registry["credentials"]
            if c.get("keycloak_client") == "squadops-deploy-service"
        ]
        assert (entry["env"], entry["committed"], entry["legacy"]) == (
            "SQUADOPS_DEPLOY_SERVICE_CLIENT_SECRET", [], None
        )  # fmt: skip


class TestEngineeringHostRoleScopes:
    def test_the_hosts_side_alone_opens_and_closes_a_session_and_does_nothing_else(self):
        """SIP-0120 §3.6 (#3913). Bugs caught: the scope given to a role that acts on Campaigns, the
        admin's included, which could then say that a machine is gone that still runs; and the host's
        identity, which whoever runs the host's side holds, able to read or start anything."""
        holders = {role for role, scopes in ROLE_SCOPES.items() if Scope.BOX_ENGINEERING in scopes}
        assert holders == {Role.ENGINEERING_HOST}
        assert scopes_for_roles((Role.ENGINEERING_HOST,)) == {"box:engineering"}

    @pytest.mark.parametrize("fname", _REALM_FILES)
    def test_no_export_gives_the_hosts_role_to_anyone(self, fname):
        """Its one holder is provisioned apart. Bug caught: an export handing the role to a seeded user
        or a service account on every deploy's realm sync."""
        users = _load(fname).get("users", [])
        assert [u["username"] for u in users if "engineering-host" in u.get("realmRoles", [])] == []


class TestReviewerRoleScopes:
    def test_held_out_material_is_read_by_the_reviewer_and_the_owner_alone(self):
        """SIP-0113 §10ah. Bug caught: the scope given to a role that builds or rules, which could
        then read the steps its own work is evaluated by."""
        holders = {role for role, scopes in ROLE_SCOPES.items() if Scope.SCENARIOS_REVIEW in scopes}
        assert holders == {Role.ADMIN, Role.OUTCOME_REVIEWER}

    def test_the_reviewer_reads_and_reviews_and_nothing_else(self):
        """Bug caught: the reviewer able to approve its own suite, purge the evidence it is judged
        by, draft what it evaluates with, or act on the work."""
        assert ROLE_SCOPES[Role.OUTCOME_REVIEWER] == {
            Scope.SCENARIOS_READ,
            Scope.SCENARIOS_REVIEW,
            # SIP-0119 §6.5: it scans a release's file, which it fetches by its digest.
            Scope.RELEASE_FILES_READ,
        }

    @pytest.mark.parametrize("fname", _REALM_FILES)
    def test_no_export_gives_the_reviewers_role_to_anyone(self, fname):
        """The owner provisions its one holder. Bug caught: an export handing the role to a seeded
        user or a service account on every deploy's realm sync."""
        users = _load(fname).get("users", [])
        assert [u["username"] for u in users if "outcome-reviewer" in u.get("realmRoles", [])] == []


class TestAgentRoleScopes:
    def test_agent_role_implies_exactly_its_two_scopes(self):
        """The agent role must grant agents:write (or heartbeats 403) and
        operations:request (or a remote operation is never queued: SIP-0117 R5.6), and
        nothing more (an agent identity must not gain cycle/task/admin
        access if someone fattens the mapping)."""
        assert ROLE_SCOPES[Role.AGENT] == frozenset({Scope.AGENTS_WRITE, Scope.OPERATIONS_REQUEST})

    def test_only_the_agent_role_may_ask_for_a_remote_operation(self):
        """Bug caught: the scope added to a person's role, or to the worker's, which could
        then queue work for itself to run on the machine that hosts a tool."""
        holders = {
            role for role, scopes in ROLE_SCOPES.items() if Scope.OPERATIONS_REQUEST in scopes
        }
        assert holders == {Role.AGENT}


@pytest.mark.parametrize("fname", _REALM_FILES)
def test_every_roles_description_is_built_from_its_scopes(fname):
    """#3525: the supervisor's description said it "Cannot create, resume after a limit, or abort"
    while ``campaigns:manage`` let it create and abort. The description is what an operator reads
    in the identity provider's console, so it is built from ``ROLE_SCOPES`` and held here: a scope
    given to a role, or taken from one, fails this until the four exports say so."""
    from squadops.auth.role_descriptions import role_description

    held = {r["name"]: r.get("description") for r in _load(fname)["roles"]["realm"]}
    wrong = {
        role: (held.get(role), role_description(role))
        for role in ROLE_SCOPES
        if held.get(role) != role_description(role)
    }
    assert not wrong, f"{fname}: a role's description isn't its scopes (held, built): {wrong}"


def test_a_description_names_a_roles_scopes_or_the_ones_it_lacks():
    from squadops.auth.role_descriptions import compact_scopes, role_description

    assert compact_scopes(frozenset({"cycles:read", "campaigns:read", "campaigns:manage"})) == (
        "campaigns: manage, read; cycles: read"
    )
    # A role holding few scopes names them; the admin, holding nearly all, names what it lacks.
    assert role_description(Role.WORKER).endswith("Scopes: workers: serve")
    assert role_description(Role.ADMIN).endswith(
        "Scopes: all but box: engineering; deploys: execute, verify; operations: request; "
        "release-files: submit; workers: serve"
    )
    assert "campaigns: manage, read, supervise" in role_description(Role.CAMPAIGN_SUPERVISOR)


def test_a_description_too_long_for_the_provider_is_refused_not_cut(monkeypatch):
    """The identity provider's column is 255 characters. A description cut to fit would list some
    of a role's scopes as if they were all of them."""
    from squadops.auth import role_descriptions

    monkeypatch.setitem(role_descriptions.ROLE_PURPOSE, Role.OPERATOR, "An operator. " * 20)
    with pytest.raises(ValueError, match="over the identity provider's 255"):
        role_descriptions.role_description(Role.OPERATOR)
    with pytest.raises(KeyError):
        role_descriptions.role_description("a-role-the-code-lacks")
