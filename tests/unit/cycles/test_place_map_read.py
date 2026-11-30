"""The place's map, read before a proposal (SIP-0117 R5.39 part 3, #3332).

Entered at ``place_map_input``, which ``product_proposal_input`` calls at ``RunProvisioning.prepare``
(the wiring test is ``test_a_proposal_on_a_mapped_place_is_given_its_map`` in
``test_product_proposal.py``). The remote-execution port, the worker registry, the vault and the
repository are stand-ins; the reader is the fixture's, and each state read's result is the shape
the Studio worker returns: one record for the state's reading, and the read as packed evidence.
The states are invented.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest

from adapters.remote_execution.fixture_operation_runner import VOCABULARY
from squadops.capabilities.operation_supply import SuppliedOperation
from squadops.capabilities.skillsets import ToolRequest
from squadops.cycles.failure_attribution import TerminalKind
from squadops.execution.execution_errors import _ExecutionError
from squadops.execution.place_map_read import (
    PLACE_MAP_ARTIFACT_TYPE,
    STATES_PATH,
    place_map_input,
)
from squadops.projects.models import SourceUnavailable
from squadops.remote_execution.models import (
    AssertionOutcome,
    AssertionRecord,
    EvidenceItem,
    OperationStatus,
    RemoteOperationResult,
)
from squadops.remote_execution.place_map import PlaceMap, state_evidence_parts
from squadops.remote_execution.workers import ServedOperation

_TREE = "f" * 64
STATES = {
    "schema": "squadops.place_states/1",
    "ready": {
        "observe": {"kind": "gui_state", "path": "PlayerGui.Deck", "state": "visible",
                    "context": "client"},
        "expect": {"op": "equals", "value": True},
    },
    "states": [
        {
            "id": "crate_open",
            "reading": {
                "observe": {"kind": "gui_state", "path": "PlayerGui.Deck.Crate",
                            "state": "visible", "context": "client"},
                "expect": {"op": "equals", "value": True},
            },
            "route": [{"action": "click_gui", "path": "PlayerGui.Deck.Lever"}],
        }
    ],
}  # fmt: skip
SUPPLIED = SuppliedOperation(
    contract="game.place_map",
    mode="play",
    role="qa",
    skillset="fixture-qa",
    skillset_digest="0" * 64,
    tool=ToolRequest(id="read_place_state", provider="fixture", location="worker"),
)
HELD = {
    "instances": [{"path": "PlayerGui.Deck", "class": "ScreenGui", "context": "client",
                   "visible": True}],
    "values": [],
    "skipped": [],
    "enumerates": ["attribute"],
    "controls": ["click_gui"],
}  # fmt: skip


class _Repository:
    def __init__(self, states: dict | None = STATES) -> None:
        self.states = states

    async def file_at(self, project_id, commit, path):
        if path != STATES_PATH or self.states is None:
            raise SourceUnavailable(
                f"{path} isn't a tracked file at {commit[:12]}", reason="path_not_tracked"
            )
        return json.dumps(self.states).encode()


@dataclass
class _Port:
    """The runtime's remote-execution port: each state read answered as ``answer`` says."""

    answer: str = "reached"
    requests: list = field(default_factory=list)
    #: Each read's state, in order; ``HELD`` for every read when none is given.
    held: list = field(default_factory=list)

    async def run_operation(self, request, owner):
        self.requests.append((request, owner))
        outcome = (
            AssertionOutcome.PASSED if self.answer == "reached" else AssertionOutcome.SETUP_FAILED
        )
        status = (
            OperationStatus.INTERRUPTED
            if self.answer == "interrupted"
            else OperationStatus.COMPLETED
        )
        return RemoteOperationResult(
            status=status,
            records=(
                AssertionRecord(
                    assertion_id="in-state", outcome=outcome, context="client",
                    observed="true" if outcome is AssertionOutcome.PASSED else "setup 1 timed out",
                    expected="equals true",
                ),
            )
            if status is OperationStatus.COMPLETED
            else (),
            evidence=tuple(
                EvidenceItem(name, content, "application/gzip+base64")
                for name, content in state_evidence_parts(
                    self.held[len(self.requests) - 1] if self.held else HELD, 200_000
                )
            ),
            reason="" if status is OperationStatus.COMPLETED else "the session ended",
            provider_version="fixture@1",
            ran_with={"place_baseline": "b" * 16},
            dispatch_id=request.dispatch_id,
        )  # fmt: skip


class _Registry:
    def __init__(self, tools=({"fixture": "1", "harness.map": "aa"},)) -> None:
        self.tools = tools

    async def sessions(self):
        return [
            (SimpleNamespace(tool_versions=t, operations=(ServedOperation("fixture", "read_place_state"),)),
             "online")
            for t in self.tools
        ]  # fmt: skip


class _Vault:
    def __init__(self) -> None:
        self.stored: list = []

    async def store(self, ref, content):
        self.stored.append((ref, content))
        return ref

    async def list_artifacts(self, *, project_id, artifact_type):
        return [r for r, _ in self.stored if r.artifact_type == artifact_type]

    async def retrieve(self, artifact_id):
        return next((r, c) for r, c in self.stored if r.artifact_id == artifact_id)


def _cycle():
    return SimpleNamespace(
        cycle_id="cyc_inc",
        campaign_id="cmp_1",
        project_id="proj_place",
        skillset_record={},
        source_context=SimpleNamespace(pinned_commit="c" * 40),
    )


async def _input(monkeypatch, *, repository=None, port=None, registry=None, vault=None,
                 supplied=SUPPLIED, vocabulary=VOCABULARY):  # fmt: skip
    monkeypatch.setattr(
        "squadops.execution.place_map_read.map_operation", lambda record, catalog: supplied
    )
    return await place_map_input(
        _cycle(),
        tree_identity=_TREE,
        files={"src/Client/Deck.luau": b"return {}\n", "art/logo.png": b"\x89PNG\x00\xff"},
        vocabulary=vocabulary,
        repository=repository or _Repository(),
        vault=vault if vault is not None else _Vault(),
        remote_execution=port if port is not None else _Port(),
        worker_registry=registry if registry is not None else _Registry(),
    )


async def test_each_declared_state_is_read_and_the_map_is_given_stored_and_keyed(monkeypatch):
    """Bugs caught: a state left unread; the read sent as the cycle's agent rather than owned by
    the cycle and its Campaign, so a cancel doesn't stop it; a binary file sent on the wire; the
    map stored without the key a later proposal reuses it by."""
    port, vault = _Port(), _Vault()

    given = await _input(monkeypatch, port=port, vault=vault)

    place_map = PlaceMap.from_document(given["place_map"])
    assert [s.state_id for s in place_map.states] == ["start", "crate_open"]
    assert (place_map.baseline_tree, place_map.controls) == (_TREE, frozenset({"click_gui"}))
    assert [r.scenario.scenario_id for r, _ in port.requests] == ["start", "crate_open"]
    request, owner = port.requests[0]
    assert (request.provider, request.operation) == ("fixture", "read_place_state")
    assert (owner.cycle_id, owner.campaign_id) == ("cyc_inc", "cmp_1")
    assert list(request.source_files) == ["src/Client/Deck.luau"]
    [(ref, _content)] = vault.stored
    assert ref.artifact_type == PLACE_MAP_ARTIFACT_TYPE
    assert set(ref.metadata) == {"tree", "states", "tools"} and ref.metadata["tree"] == _TREE
    assert given["place_map"]["provenance"]["states"] == ref.metadata["states"]


async def test_a_map_read_on_the_same_tree_states_and_tools_is_reused_and_any_change_reads_again(
    monkeypatch,
):
    """The Spark's review: the key is the tree, the states and the serving worker's tools. Bugs
    caught: a stored map reused after the states file changed, or after a harness fix moved the
    worker's tools, so the map describes a read nobody made; or every proposal paying for a
    fresh read of an unchanged place."""
    vault = _Vault()
    await _input(monkeypatch, vault=vault)

    again = _Port()
    await _input(monkeypatch, vault=vault, port=again)
    changed_states = _Port()
    edited = {**STATES, "states": [{**STATES["states"][0], "id": "crate_shown"}]}
    await _input(monkeypatch, vault=vault, port=changed_states, repository=_Repository(edited))
    changed_tools = _Port()
    await _input(monkeypatch, vault=vault, port=changed_tools,
                 registry=_Registry(({"fixture": "1", "harness.map": "bb"},)))  # fmt: skip

    assert again.requests == []
    assert len(changed_states.requests) == 2 and len(changed_tools.requests) == 2


async def test_workers_with_different_tools_read_the_map_fresh_and_never_reuse_one(monkeypatch):
    """Bug caught: a map read by one worker reused while another with other tools may serve the
    next play, so the map and the play disagree."""
    vault = _Vault()
    await _input(monkeypatch, vault=vault)
    two = _Registry(({"fixture": "1", "harness.map": "aa"}, {"fixture": "1", "harness.map": "bb"}))

    port = _Port()
    await _input(monkeypatch, vault=vault, port=port, registry=two)

    assert len(port.requests) == 2


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        ("not_reached", "wasn't reached: its reading didn't hold after its route"),
        ("interrupted", "wasn't read (interrupted): the session ended"),
    ],
)
async def test_a_state_not_read_or_not_reached_fails_the_run_as_infrastructure(
    monkeypatch, answer, says
):
    """The Spark's review. Bugs caught: a setup wait that timed out read as the state reached,
    so a map labelled with one state holds another's; and a failed read counted as the squad's
    attempt rather than the infrastructure's, which the certification's record keeps apart."""
    vault = _Vault()

    with pytest.raises(_ExecutionError, match=re.escape(says)) as raised:
        await _input(monkeypatch, port=_Port(answer), vault=vault)

    assert raised.value.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED
    assert vault.stored == []


async def test_a_product_that_declares_no_states_fails_before_any_generation(monkeypatch):
    """The Spark's review: fail before the proposal's generation is spent. Bug caught: the
    proposal run going ahead with no map, so each scenario is refused, or worse, passes unchecked."""
    port = _Port()

    with pytest.raises(
        _ExecutionError, match=r"declares no states at \.squadops/place_states\.json"
    ):
        await _input(monkeypatch, repository=_Repository(None), port=port)

    assert port.requests == []


async def test_a_squad_that_reads_no_map_is_given_none_and_nothing_is_read(monkeypatch):
    """Bug caught: every repository-backed proposal asked for a place's states and a worker, on
    products no game squad works on."""
    port = _Port()

    assert await _input(monkeypatch, supplied=None, port=port) == {}
    assert port.requests == []


async def test_a_map_with_no_vocabulary_to_read_it_by_is_refused(monkeypatch):
    """Bug caught: the states frozen against no reader, so a read is sent that nothing can run."""
    with pytest.raises(_ExecutionError, match="keeps no scenario reader's vocabulary"):
        await _input(monkeypatch, vocabulary=None)


async def test_a_proposal_naming_no_tree_is_refused_before_any_read(monkeypatch):
    """The Spark's review of #3350. Bug caught: a map stored under an empty tree and then reused
    on every tree, since an empty key matches any proposal that names none."""
    port, vault = _Port(), _Vault()
    monkeypatch.setattr(
        "squadops.execution.place_map_read.map_operation", lambda record, catalog: SUPPLIED
    )

    with pytest.raises(_ExecutionError, match="names no tree it changes") as raised:
        await place_map_input(
            _cycle(), tree_identity="", files={}, vocabulary=VOCABULARY,
            repository=_Repository(), vault=vault, remote_execution=port,
            worker_registry=_Registry(),
        )  # fmt: skip

    assert raised.value.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED
    assert (port.requests, vault.stored) == ([], [])


async def test_state_reads_that_disagree_on_the_readers_rules_fail_as_infrastructure(monkeypatch):
    """The Spark's review of #3350. Bug caught: the first read's declarations taken for all, so
    a map assembled from two readers' reads holds the first's rules for the second's values."""
    port = _Port(held=[HELD, {**HELD, "controls": ["press"]}])

    with pytest.raises(_ExecutionError, match="disagree on controls") as raised:
        await _input(monkeypatch, port=port)

    assert raised.value.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED
