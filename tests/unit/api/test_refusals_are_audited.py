"""A caller refused for what it may not do is in the security audit (#3665).

Entered at the runtime's own app, through its middleware, its scope check and its error handlers.
A squad agent's identity asks for what is held out from it, and the audit says who asked, for what,
and what it lacked. Nothing the request carried is kept but its method and path.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from squadops.api.runtime.main import create_app
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.models import CampaignNotFoundError, ResumeReservedToOwner
from squadops.config.schema import AuthConfig, OIDCConfig
from squadops.remote_execution.wire import request_to_wire
from tests.unit.api.test_two_apps_resolve_their_own_ports import _config
from tests.unit.remote_execution.registry_contract import request as operation

pytestmark = [pytest.mark.auth, pytest.mark.domain_api]

#: In every request here, in its query and in its body, and never in the audit.
CARRIED = "Zanzibar lanterns"
OPERATIONS = "/api/v1/remote-operations"


class _World:
    def __init__(self, role: str) -> None:
        self.events: list = []
        issuer = OIDCConfig(issuer_url="http://keycloak/realms/test", audience="squadops-runtime")
        auth = AuthConfig(enabled=True, provider="keycloak", oidc=issuer)
        app = create_app(_config().model_copy(update={"auth": auth}))
        identity = Identity(
            user_id=f"the-{role}",
            display_name=role,
            roles=(role,),
            scopes=tuple(sorted(scopes_for_roles((role,)))),
            identity_type=IdentityType.SERVICE,
        )
        app.state.auth_port = AsyncMock()
        app.state.auth_port.resolve_identity.return_value = identity
        app.state.authz_port = KeycloakAuthzAdapter()
        app.state.audit_port = SimpleNamespace(record=self.events.append)
        self.state, self.client = app.state, TestClient(app)

    def ask(self, method: str, path: str, body: dict | None = None):
        return self.client.request(
            method,
            path,
            params={"note": CARRIED},
            json=body,
            headers={"Authorization": f"Bearer {CARRIED}", "X-Request-ID": "req-1"},
        )

    def refusals(self) -> list[tuple]:
        return [
            (
                e.actor_id,
                e.actor_type,
                dict(e.metadata),
                e.resource_id,
                e.denial_reason,
                e.request_id,
            )
            for e in self.events
            if (e.action, e.result) == ("auth.access_denied", "denied")
        ]


@pytest.mark.parametrize(
    ("method", "path", "body", "reason"),
    [
        (
            "GET",
            "/api/v1/scenario-suites/abc/content",
            None,
            "Missing required scopes: ['scenarios:review']",
        ),
        (
            "GET",
            "/api/v1/scenario-evaluations/evl_one/evidence",
            None,
            "Missing required scopes: ['scenarios:review']",
        ),
        (
            "POST",
            "/api/v1/scenario-play-sets",
            {"title": CARRIED},
            "Missing required scopes: ['scenarios:review']",
        ),
        # The agents may ask for operations, so the scope check passes and the route refuses.
        (
            "POST",
            OPERATIONS,
            {
                "request": request_to_wire(operation()),
                "origin": {"evaluation_id": CARRIED},
                "max_attempts": 1,
            },
            "REMOTE_OPERATION_OWNER_NOT_YOURS",
        ),
    ],
    ids=["a-suites-steps", "an-evaluations-evidence", "a-play-set", "an-evaluations-play"],
)
def test_an_agent_refused_held_out_material_is_named_with_what_it_lacked(
    method, path, body, reason
):
    world = _World(Role.AGENT)

    answer = world.ask(method, path, body)

    assert answer.status_code == 403
    assert world.refusals() == [
        ("the-agent", IdentityType.SERVICE, {"method": method}, path, reason, "req-1")
    ]
    assert CARRIED not in repr(world.events)


@pytest.mark.parametrize(
    ("raised", "status", "refusals"),
    [
        (ResumeReservedToOwner("cmp_one", CARRIED), 403, ["OWNER_AUTHORITY_REQUIRED"]),
        (CampaignNotFoundError(CARRIED), 404, []),
    ],
    ids=["a-domain-refusal", "not-found"],
)
def test_a_domain_errors_403_is_a_refusal_and_its_404_isnt(raised, status, refusals):
    """Bug caught: a Campaign's own refusal answered by its error handler and left out, or an audit
    that calls every failed request a refused caller."""
    world = _World(Role.CAMPAIGN_SUPERVISOR)
    world.state.campaign_registry = AsyncMock()
    world.state.campaign_registry.get_campaign.side_effect = raised

    assert world.ask("GET", "/api/v1/campaigns/cmp_one").status_code == status
    assert [reason for *_, reason, _ in world.refusals()] == refusals
    assert CARRIED not in repr(world.events)


def test_an_audit_that_fails_doesnt_change_the_answer():
    world = _World(Role.AGENT)

    def record(_event) -> None:
        raise OSError("the disk is full")

    world.state.audit_port = SimpleNamespace(record=record)

    answer = world.ask("GET", "/api/v1/scenario-suites/abc/content")

    assert answer.status_code == 403
    assert answer.json()["detail"]["error"]["code"] == "FORBIDDEN"
