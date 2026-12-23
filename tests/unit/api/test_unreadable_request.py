"""A request its route can't read is refused in the standard error body (#3703).

Entered at the runtime's own app. The framework answers one with a list of its own, whose entries
repeat what was sent: a client then reads two shapes for one status, and a token comes back.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from squadops.api.runtime.main import create_app
from tests.unit.api.test_campaign_routes import _POLICY, _definition
from tests.unit.api.test_two_apps_resolve_their_own_ports import _config

pytestmark = pytest.mark.domain_api

CAMPAIGNS = "/api/v1/campaigns"
JSON = {"content-type": "application/json"}


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(_config()))


@pytest.mark.parametrize(
    ("method", "sent", "wrong"),
    [
        (
            "POST",
            {"json": _definition(policy={**_POLICY, "plan_gate": "loose", "max_cycles": "six"})},
            [
                ("body", "policy.max_cycles", "Input should be a valid integer"),
                ("body", "policy.plan_gate", "Input should be 'supervised' or 'tier'"),
            ],
        ),
        (
            "GET",
            {"params": {"project_id": "group_run", "limit": "ten"}},
            [("query", "limit", "Input should be a valid integer")],
        ),
        (
            "POST",
            {"content": '{"project_id": ', "headers": JSON},
            [("body", None, "not JSON: Expecting value at character 15")],
        ),
        ("POST", {}, [("body", None, "Field required")]),
    ],
    ids=["two wrong fields", "a query value", "a body cut short", "no body"],
)
def test_every_wrong_field_is_named_once_in_the_standard_body(client, method, sent, wrong):
    """Bugs caught: the framework's list answered, which the CLI and the console can't read; only
    the first wrong field named, so a definition is corrected one refusal at a time; or a position
    in a text that isn't JSON read as a field's name."""
    resp = client.request(method, CAMPAIGNS, **sent)

    assert resp.status_code == 422
    assert set(resp.json()) == {"detail"}
    error = resp.json()["detail"]["error"]
    assert (error["code"], set(error)) == ("VALIDATION_ERROR", {"code", "message", "details"})
    named = error["details"]["fields"]
    assert [(f["in"], f["field"]) for f in named] == [(where, field) for where, field, _ in wrong]
    for entry, (where, field, problem) in zip(named, wrong, strict=True):
        assert entry["problem"].startswith(problem)
        assert f"{field or where}: {entry['problem']}" in error["message"]


@pytest.mark.parametrize(
    ("method", "path", "code", "message"),
    [
        ("GET", "/api/v1/campaignz", "ROUTE_NOT_FOUND", "Not Found"),
        ("PATCH", CAMPAIGNS, "METHOD_NOT_ALLOWED", "Method Not Allowed"),
    ],
)
def test_a_path_or_method_the_api_does_not_have_answers_in_the_standard_body(
    client, method, path, code, message
):
    """Bugs caught: a third shape for the same reader, a bare string; or a path the deploy doesn't
    have answered ``NOT_FOUND``, which the memory routes answer for a record that isn't there. The
    refused method still says which ones the path takes."""
    resp = client.request(method, path)

    assert resp.json() == {"detail": {"error": {"code": code, "message": message, "details": None}}}
    if code == "METHOD_NOT_ALLOWED":
        assert resp.status_code == 405
        assert resp.headers["allow"]


def test_no_value_that_was_sent_comes_back(client):
    """Bug caught: a source host's token in the answer to a request that named it and left out
    another field, and from there in whatever prints or keeps the answer."""
    sent = {"token": "made-up-token-1111", "reason": "the review is ready"}

    resp = client.post(f"{CAMPAIGNS}/cmp_api000000001/review-pushes", json=sent)

    assert resp.status_code == 422, resp.text
    assert "idempotency_key: Field required" in resp.json()["detail"]["error"]["message"]
    for value in sent.values():
        assert value not in resp.text


def test_the_api_describes_the_body_it_answers():
    """Bug caught: a client generated from the API's own description reading the framework's list,
    which no route answers any more."""
    described = create_app(_config()).openapi()
    declared = {
        str(content["schema"])
        for operations in described["paths"].values()
        for operation in operations.values()
        for kind, content in operation["responses"]["422"]["content"].items()
    }

    assert declared == {"{'$ref': '#/components/schemas/RefusedResponse'}"}
    assert "HTTPValidationError" not in described["components"]["schemas"]
