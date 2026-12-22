"""A cycle's plays, as a reader is served them (#3536), entered at the HTTP routes over the real
registry. The registry's own rules are ``registry_contract``'s."""

from __future__ import annotations

import asyncio
import base64
import hashlib
from dataclasses import replace

import pytest

from squadops.auth.models import Role
from squadops.remote_execution.models import EvidenceItem, ScriptError
from tests.unit.api.worker_world import PROJECT, World
from tests.unit.remote_execution.registry_contract import (
    ORIGIN,
    owned,
    passing,
    queue,
    registration,
)

JPEG = b"\xff\xd8\xff\xe0 not really a picture"
PLAYS = f"/api/v1/projects/{PROJECT}/cycles/{{}}/remote-operations"


def _code(reply) -> str:
    """The standard envelope's code, wherever the error was raised: a route's own sits under
    FastAPI's ``detail``, and a domain error's handler writes it at the top."""
    body = reply.json()
    return body.get("detail", body)["error"]["code"]


def _played(world: World, result, origin_cycle: str = ORIGIN["cycle_id"]) -> str:
    """A play of the cycle, claimed and settled with ``result``; its operation's id."""

    async def play() -> str:
        operation = await owned(world.registry, origin_cycle)
        session = await world.registry.register(registration())
        claim = await world.registry.claim(session.session_id)
        assert (await world.registry.submit_result(claim.fence, result)).refusal is None
        return operation.operation_id

    return asyncio.run(play())


def _with_evidence():
    return replace(
        passing(),
        evidence=(
            EvidenceItem("console.txt", "door: opened\n"),
            EvidenceItem(
                "play_screenshot.1.jpg", base64.b64encode(JPEG).decode(), media_type="image/jpeg"
            ),
        ),
        script_errors=(ScriptError("src/server/init.luau", 3, "attempt to index nil"),),
    )


def test_the_triage_role_reads_what_a_play_returned_without_a_shell():
    """Row 6 of the commissioning matrix: every diagnosis of a failed play came from the database.
    Bug caught: the play served without the value each assertion read, or its errors."""
    world = World()
    operation_id = _played(world, _with_evidence())
    client = world.as_(Role.CAMPAIGN_TRIAGE)

    [listed] = client.get(PLAYS.format("cyc_1")).json()
    play = client.get(f"{PLAYS.format('cyc_1')}/{operation_id}").json()

    assert (listed["operation_id"], listed["state"], listed["status"]) == (
        operation_id,
        "settled",
        "completed",
    )
    assert listed["outcomes"] == {"passed": 1, "failed": 1}
    assert {k: play[k] for k in listed} == listed
    failed = next(r for r in play["result"]["records"] if r["outcome"] == "failed")
    assert (failed["assertion_id"], failed["observed"], failed["expected"]) == (
        "score_counts",
        "0",
        "1",
    )
    [error] = play["result"]["script_errors"]
    assert (error["path"], error["line"]) == ("src/server/init.luau", 3)
    assert [(a["attempt"], a["worker_id"], a["outcome"]) for a in play["attempts"]] == [
        (1, "macbook", "accepted")
    ]
    assert "return {}" not in str(play), "the candidate's files are the source route's to serve"


def test_an_evidence_item_is_served_as_the_bytes_the_play_lists():
    """Bug caught: a screenshot served as base64 text under an image's type, or listed with the
    digest of the text and not of the picture, so no reader can check what it was given."""
    world = World()
    operation_id = _played(world, _with_evidence())
    client = world.as_(Role.CAMPAIGN_TRIAGE)
    base = f"{PLAYS.format('cyc_1')}/{operation_id}"
    listed = {e["name"]: e for e in client.get(base).json()["result"]["evidence"]}

    picture = client.get(f"{base}/evidence/play_screenshot.1.jpg")
    console = client.get(f"{base}/evidence/console.txt")

    assert (picture.content, picture.headers["content-type"]) == (JPEG, "image/jpeg")
    assert listed["play_screenshot.1.jpg"]["sha256"] == hashlib.sha256(JPEG).hexdigest()
    assert listed["play_screenshot.1.jpg"]["size_bytes"] == len(JPEG)
    assert console.text == "door: opened\n"
    missing = client.get(f"{base}/evidence/other.txt")
    assert (missing.status_code, _code(missing)) == (
        404,
        "REMOTE_OPERATION_EVIDENCE_NOT_FOUND",
    )


def test_a_play_in_flight_shows_who_holds_it_and_no_result():
    """Bug caught: a play readable only once settled, so a stalled one still needs a shell."""
    world = World()
    queued = asyncio.run(queue(world.registry))

    async def claim():
        session = await world.registry.register(registration())
        return await world.registry.claim(session.session_id)

    asyncio.run(claim())
    play = (
        world.as_(Role.CAMPAIGN_TRIAGE).get(f"{PLAYS.format('cyc_1')}/{queued.operation_id}").json()
    )

    assert (play["state"], play["status"], play["result"]) == ("claimed", None, None)
    assert [(a["worker_id"], a["ended_at"]) for a in play["attempts"]] == [("macbook", None)]
    assert "lease" not in str(play), "the lease is the worker's to present"


def test_a_play_no_cycle_of_the_project_owns_is_not_found_by_any_way_in():
    """Held out (SIP-0113 §10ag): a play can be queued under a name no cycle has, and some that
    were hold a held-out scenario. Bug caught: the owner's name taken as authority, so such a play
    is listed by its made-up cycle, or read by its id through a cycle the reader may see."""
    world = World()
    world.cycles["cyc_2"] = None
    under_no_cycle = _played(world, _with_evidence(), "measured-set:private")
    client = world.as_(Role.ADMIN)

    refused = [
        client.get(PLAYS.format("measured-set:private")),
        client.get(f"{PLAYS.format('measured-set:private')}/{under_no_cycle}"),
        client.get(f"{PLAYS.format('cyc_2')}/{under_no_cycle}"),
        client.get(f"{PLAYS.format('cyc_2')}/{under_no_cycle}/evidence/console.txt"),
        client.get(f"{PLAYS.format('cyc_2')}/rop_none"),
        client.get("/api/v1/projects/another/cycles/cyc_2/remote-operations"),
    ]

    assert [(r.status_code, _code(r)) for r in refused] == [
        (404, "CYCLE_NOT_FOUND"),
        (404, "CYCLE_NOT_FOUND"),
        (404, "REMOTE_OPERATION_NOT_FOUND"),
        (404, "REMOTE_OPERATION_NOT_FOUND"),
        (404, "REMOTE_OPERATION_NOT_FOUND"),
        (404, "CYCLE_NOT_FOUND"),
    ]
    assert not any("door" in r.text for r in refused)
    assert client.get(PLAYS.format("cyc_2")).json() == []


@pytest.mark.parametrize("role", [Role.WORKER, Role.AGENT])
def test_a_role_that_cannot_read_cycles_cannot_read_their_plays(role):
    """Bug caught: a worker reading what it, or another worker, was judged on."""
    world = World()
    operation_id = _played(world, passing())
    client = world.as_(role)

    for path in ("", f"/{operation_id}", f"/{operation_id}/evidence/console.txt"):
        assert client.get(PLAYS.format("cyc_1") + path).status_code == 403


def test_a_runtime_with_no_worker_registry_says_so():
    reply = World(registry=False).as_(Role.CAMPAIGN_TRIAGE).get(PLAYS.format("cyc_1"))

    assert (reply.status_code, _code(reply)) == (
        503,
        "WORKER_REGISTRY_UNAVAILABLE",
    )
