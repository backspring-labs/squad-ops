"""#1990: four modules share one text digest, and every digest they stored is the one they
compute now.

What bug would these catch? A shared helper that encodes differently from the four copies it
replaced (the platform default, or Latin-1). Every stored contract, bound record and edit would
stop matching the text it was taken from, and an identity mismatch reads as "the tree changed",
never as a bug. The pins below were taken from main before the copies were removed.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from squadops.core.hashing import text_sha256
from squadops.cycles.bound_scaffold_record import build_bound_record
from squadops.stacks.scaffold import InterfaceManifest, expand
from squadops.stacks.verification_scaffold_emission import emit_verification_scaffold
from tests.unit.capabilities._stack_fixtures import manifest_for_stack

_REPO = Path(__file__).resolve().parents[3]
_MANIFEST = _REPO / "examples" / "03_group_run" / "interface_manifest.yaml"
_CONTRACT = _REPO / "tests" / "fixtures" / "reference_contract" / "contract_v18_node_24_3631.yaml"


def test_the_stored_contracts_frozen_digests_are_reproduced():
    """The committed v18 contract names a digest for each of its 21 frozen files, some of them
    holding non-ASCII text, so the stored record pins the encoding as well as the hash."""
    manifest = InterfaceManifest.from_yaml(_MANIFEST.read_text(encoding="utf-8"))
    files = {f["name"]: f["content"] for f in expand(manifest)}
    frozen = yaml.safe_load(_CONTRACT.read_text(encoding="utf-8"))["frozen"]

    assert len(frozen) == 21
    assert any(not files[e["path"]].isascii() for e in frozen)
    assert {e["path"]: text_sha256(files[e["path"]]) for e in frozen} == {
        e["path"]: e["sha256"] for e in frozen
    }


def test_the_bound_record_and_the_verification_scaffold_keep_their_identities():
    """The bound record's contract hash and the Next.js scaffold's three identities, as main
    computed them with the module-local copies."""
    reference = InterfaceManifest.from_yaml(_MANIFEST.read_text(encoding="utf-8"))
    record = build_bound_record(
        reference, run_id="run_x", attempt_id="a1", created_at="2026-10-05T00:00:00Z"
    )
    scaffold = emit_verification_scaffold(manifest_for_stack("nextjs_ts")).manifest

    # #3377 (2026-12-10): the reference skeleton gained the frozen `frontend/.npmrc` and its
    # Dockerfile copies it, so the contract's hash moved with the reference contract (v17).
    # #3631 (2026-12-23): it moved again with that Dockerfile's Node (v18).
    assert record.contract_hash == (
        "04da9ffa27a699edd034cb34b8db651c197a3bd828025698e20041535fcd9cfd"
    )
    assert (
        scaffold.aggregate_spine_hash(),
        scaffold.scaffold_hash(),
        scaffold.expanded_tree_hash,
    ) == (
        "1ff59445d016f6d7385d713c5f31de7620fe3f065344db6a083bae7b1a0ab962",
        "6fc46f50369bc9afd34e40607350b2464b74f79a6a8ef62772470037f5e98854",
        # #2363 (2026-10-15): the Next.js store gained `remove`, so the expanded tree moved. The
        # spine and scaffold hashes above did not, which is the evidence the change was the
        # store's alone. #2394 (2026-10-16): the seeded vitest config gained `esbuild.jsx`, and the
        # tree moved again with the spine and scaffold hashes unmoved. #2522 (2026-10-19): each
        # route handler states its request fields and errors, so the tree moved a third time, the
        # spine and scaffold hashes again unmoved. #2531 (2026-10-19): the vitest config collects
        # `.test.tsx` too, a fourth tree-only move. #2534 (2026-10-19): the page-suite DOM harness,
        # a fifth. 2026-10-20: each route handler states its response entity's fields, a sixth.
        # #2577 (2026-10-21): the frozen route caller, `vitest.routes.ts`, a seventh. #2602
        # (2026-10-27): the frozen page loader, `vitest.pages.ts`, an eighth; the caller unmoved.
        # #3377 (2026-12-10): the frozen `.npmrc`, a ninth; it moves again when its date does.
        # #3631 (2026-12-23): the rendered `Dockerfile`'s Node, a tenth.
        "f25db8b1cfe1919a8014c006e53666fef7b8f7f14797cd85db8e084587cc18be",
    )


def test_text_is_hashed_as_utf8_not_as_a_single_byte_encoding():
    assert text_sha256("é") == "4a99557e4033c3539de2eb65472017cad5f9557f7a0625a09f1c3f6e2ba69c4c"
    assert text_sha256("é") != "de2e331d891ae267a7009cb45b4e8830f170e0c937288ea2731a1941c7a53b0d"
    assert text_sha256("") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_canonical_json_sorts_keys_drops_whitespace_and_keeps_text_as_written():
    """SIP-0116 §10's hashing rule. Bug caught: a record hashed with escaped text or key
    order as written, so the same record digests differently across writers."""
    from squadops.core.hashing import canonical_json, canonical_sha256

    value = {"b": [1, {"z": None, "a": "é"}], "a": True}

    assert canonical_json(value) == '{"a":true,"b":[1,{"a":"é","z":null}]}'
    assert canonical_sha256(value) == text_sha256('{"a":true,"b":[1,{"a":"é","z":null}]}')
    assert canonical_sha256({"a": True, "b": [1, {"a": "é", "z": None}]}) == canonical_sha256(value)


def test_canonical_json_refuses_a_value_json_cannot_hold():
    import datetime

    import pytest

    from squadops.core.hashing import canonical_json

    with pytest.raises(TypeError):
        canonical_json({"at": datetime.datetime(2026, 11, 9)})
