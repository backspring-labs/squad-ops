"""The scaffold's request models take the types their entities declare (#1876, #3727).

Request shapes are projections of entity fields. The models typed every field ``str``, so the
reference increment's ``RunCreate`` refused the integer ``capacity`` its criterion sends — an
error no repair could reach, because the model is scaffold-frozen. The Next.js module had the same
fault for longer: its developers read ``capacity?: string`` beside a contract that says a number.
"""

from __future__ import annotations

import re
import sys
import types
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from squadops.campaigns.change_request import (
    ProposalContext,
    apply_manifest_delta,
    validate_proposal,
)
from squadops.stacks.scaffold import InterfaceManifest, expand
from squadops.stacks.scaffold_contract import create_request_body
from tests.unit.capabilities._stack_fixtures import manifest_dict_for_stack

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "campaigns"
BASELINE = (_FIXTURES / "baseline-cyc_7a4b7a6fbf0e-interface_manifest.yaml").read_text()


def _candidate_models() -> dict:
    """The reference increment's candidate ``models.py``, executed."""
    request = validate_proposal(
        yaml.safe_load((_FIXTURES / "reference-capacity-change-request.yaml").read_text()),
        ProposalContext(
            "prop_cap",
            1,
            "sha-accepted",
            BASELINE,
            "fullstack_fastapi_react",
            ("backend/**", "frontend/**"),
            (),
        ),
    ).change_request
    candidate = InterfaceManifest.from_yaml(apply_manifest_delta(BASELINE, request.manifest_delta))
    source = {f["name"]: f["content"] for f in expand(candidate)}["backend/models.py"]
    # A real module: the source defers its annotations, and pydantic resolves them there.
    module = types.ModuleType("candidate_models")
    sys.modules[module.__name__] = module
    try:
        exec(compile(source, "backend/models.py", "exec"), module.__dict__)  # noqa: S102
    finally:
        sys.modules.pop(module.__name__, None)
    return module.__dict__


def test_an_integer_field_is_accepted_as_an_integer_and_nothing_else():
    """Bugs caught: the integer refused (typed ``str``, pydantic v2 does not coerce), or
    anything accepted in its place."""
    run_create = _candidate_models()["RunCreate"]
    body = {"title": "Morning", "datetime": "2026-10-03T07:00", "location": "Park"}

    assert run_create(**body, capacity=2).capacity == 2
    assert run_create(**body).capacity is None
    with pytest.raises(ValidationError):
        run_create(**body, capacity="two")


def test_a_required_string_still_refuses_blank_input():
    """#593 kept: typing by entity must not lose the blank-input 422 on required strings."""
    run_create = _candidate_models()["RunCreate"]

    with pytest.raises(ValidationError):
        run_create(title="  ", datetime="2026-10-03T07:00", location="Park")


def _nextjs_request_types(required: list[str], optional: list[str]):
    """A Next.js manifest whose create takes ``required`` and ``optional``, and the types the
    frozen ``lib/models.ts`` gives that request's fields."""
    raw = manifest_dict_for_stack("nextjs_ts")
    guest, booking = {"name": "Guest", "fields": []}, {"name": "Booking", "fields": []}
    guest["fields"] = [{"name": "name", "type": "string", "required": True}]
    for name, kind in (
        ("id", "string"),
        ("title", "string"),
        ("seats", "integer"),
        ("price", "number"),
        ("paid", "boolean"),
        ("starts_at", "datetime"),
        ("guests", "list[Guest]"),
    ):
        field = {"name": name, "type": kind, "required": name in required or name == "id"}
        booking["fields"].append({**field, **({"generated": True} if name == "id" else {})})
    raw["entities"] = [guest, booking]
    raw["api"]["request_shapes"] = {"BookingCreate": {"required": required, "optional": optional}}
    create = {"method": "POST", "path": "/api/bookings", "request": "BookingCreate"}
    raw["api"]["endpoints"] = [{**create, "response": "Booking", "summary": "book"}]
    raw["frontend"]["routes"] = []
    manifest = InterfaceManifest.from_yaml(yaml.safe_dump(raw))
    module = {f["name"]: f["content"] for f in expand(manifest)}["lib/models.ts"]
    body = re.search(r"export interface BookingCreate \{\n(.*?)\n\}", module, re.S)
    return manifest, dict(line.strip().split(": ") for line in body.group(1).splitlines())


def test_a_nextjs_request_field_takes_its_entitys_type():
    """Bug caught: every request field frozen as ``string``. One of 42 builds then refused each
    number it was sent, and its suite failed on it. A field no entity declares stays a string."""
    _, types_ = _nextjs_request_types(
        ["title", "seats", "paid"], ["price", "starts_at", "guests", "coupon"]
    )

    assert types_ == {
        "title": "string",
        "seats": "number",
        "paid": "boolean",
        "price?": "number",
        "starts_at?": "string",
        "guests?": "Guest[]",
        "coupon?": "string",
    }


def test_the_body_the_contract_sends_fits_the_nextjs_request_type():
    """The two derivations that disagreed: the create probe's body and the frozen interface come
    from one manifest, and a developer who obeys the interface must accept the probe."""
    required = ["title", "seats", "price", "paid", "starts_at"]
    manifest, types_ = _nextjs_request_types(required, [])
    endpoint = next(e for e in manifest.api.endpoints if e.request == "BookingCreate")
    sent = create_request_body(manifest, endpoint)
    typeof = {str: "string", int: "number", float: "number", bool: "boolean"}

    assert list(sent) == required
    assert {name: typeof[type(value)] for name, value in sent.items()} == types_
