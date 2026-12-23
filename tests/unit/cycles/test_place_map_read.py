"""The place's map, read before a proposal (SIP-0117 R5.39 part 3, #3332).

Entered at ``place_map_input``, which ``product_proposal_input`` calls at ``RunProvisioning.prepare``
(the wiring test is ``test_a_proposal_on_a_mapped_place_is_given_its_map`` in
``test_product_proposal.py``). The remote-execution port, the worker registry, the vault and the
Project registry are stand-ins; the reader is the fixture's, and each state read's result is the
shape the Studio worker returns: one record for each reading the scenario declares, and the read
as packed evidence. The states are invented.

The states are the owner's declaration in the Project's Development Configuration, at the
revision the cycle pinned (R5.46). Nothing is read from the product's repository, and a Project
that declares none is mapped at the start of a play.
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
from squadops.cycles.models import DevelopmentConfigurationNotFoundError
from squadops.execution.execution_errors import _ExecutionError
from squadops.execution.place_map_read import PLACE_MAP_ARTIFACT_TYPE, place_map_input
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
    "reads_as": [
        {"observe": {"kind": "gui_state", "state": "text"},
         "value": {"kind": "property", "name": "Text"}}
    ],
}  # fmt: skip


_REVISION = 3


class _Projects:
    """The Project registry: the Development Configuration at the revision asked for, holding
    ``states`` as its ``technical.place_states`` (``None`` for a Project that declares none)."""

    def __init__(self, states: dict | None = STATES, *, recorded: bool = True) -> None:
        self.states, self.recorded = states, recorded
        self.asked: list = []

    async def get_development_configuration(self, project_id, revision=None):
        self.asked.append((project_id, revision))
        if not self.recorded:
            raise DevelopmentConfigurationNotFoundError(
                f"Project {project_id} has no Development Configuration revision {revision}"
            )
        return SimpleNamespace(place_states=self.states)


@dataclass
class _Port:
    """The runtime's remote-execution port: each state read answered as ``answer`` says."""

    #: "reached", "not_reached", "interrupted", or "no_record": completed with no record though
    #: the scenario declares a reading.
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
            # As the worker answers: one record for each reading the scenario declares, so none
            # for the start of states with no ``ready``.
            if status is OperationStatus.COMPLETED
            and request.scenario.assertions
            and self.answer != "no_record"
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


def _setup(scenario) -> list[str]:
    """The actions of a frozen scenario's setup, in order."""
    return [a["action"] for a in json.loads(scenario.document)["setup"]]


def _cycle():
    return SimpleNamespace(
        cycle_id="cyc_inc",
        campaign_id="cmp_1",
        project_id="proj_place",
        skillset_record={},
        source_context=SimpleNamespace(
            pinned_commit="c" * 40, development_configuration_revision=_REVISION
        ),
    )


async def _input(monkeypatch, *, projects=None, port=None, registry=None, vault=None,
                 supplied=SUPPLIED, vocabulary=VOCABULARY):  # fmt: skip
    monkeypatch.setattr(
        "squadops.execution.place_map_read.map_operation", lambda record, catalog: supplied
    )
    return await place_map_input(
        _cycle(),
        tree_identity=_TREE,
        files={"src/Client/Deck.luau": b"return {}\n", "art/logo.png": b"\x89PNG\x00\xff"},
        vocabulary=vocabulary,
        projects=projects or _Projects(),
        vault=vault if vault is not None else _Vault(),
        remote_execution=port if port is not None else _Port(),
        worker_registry=registry if registry is not None else _Registry(),
    )


async def test_each_declared_state_is_read_and_the_map_is_given_stored_and_keyed(monkeypatch):
    """Bugs caught: a state left unread; the read sent as the cycle's agent rather than owned by
    the cycle and its Campaign, so a cancel doesn't stop it; a binary file sent on the wire; the
    map stored without the key a later proposal reuses it by."""
    port, vault, projects = _Port(), _Vault(), _Projects()

    given = await _input(monkeypatch, port=port, vault=vault, projects=projects)

    # The states are the pinned revision's, never the Project's newest.
    assert projects.asked == [("proj_place", _REVISION)]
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
    assert given["place_map"]["provenance"]["started_by"] == "the declared ready reading"
    # Every declared read waits for the play to start by the declared reading, and asserts.
    assert all(r.scenario.assertions == ("in-state",) for r, _ in port.requests)
    assert [_setup(r.scenario) for r, _ in port.requests] == [
        ["wait_until"],
        ["wait_until", "click_gui", "wait_until"],
    ]


@pytest.mark.parametrize(
    ("states", "place"),
    [({**STATES, "schema": "squadops.place_states/2", "place": "5" * 64}, "5" * 64),
     (STATES, ""), (None, "")],
    ids=["pinned", "first-schema", "none-declared"],
)  # fmt: skip
async def test_each_states_read_pins_the_place_the_states_are_declared_on(
    monkeypatch, states, place
):
    """#3475, entered at ``place_map_input`` as a proposal's run calls it. Bug caught: the map's
    reads sent with no place, so a worker holding another Project's place reads that place's map
    and hands it to this proposal; or a place pinned where the states name none."""
    port = _Port()

    await _input(monkeypatch, port=port, projects=_Projects(states))

    assert port.requests and {r.place for r, _ in port.requests} == {place}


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
    await _input(monkeypatch, vault=vault, port=changed_states, projects=_Projects(edited))
    undeclared = _Port()
    await _input(monkeypatch, vault=vault, port=undeclared, projects=_Projects(None))
    undeclared_again = _Port()
    await _input(monkeypatch, vault=vault, port=undeclared_again, projects=_Projects(None))
    changed_tools = _Port()
    await _input(monkeypatch, vault=vault, port=changed_tools,
                 registry=_Registry(({"fixture": "1", "harness.map": "bb"},)))  # fmt: skip

    assert again.requests == []
    assert len(changed_states.requests) == 2 and len(changed_tools.requests) == 2
    # A Project that declares none is keyed apart from every declaration, and reused as one.
    assert (len(undeclared.requests), undeclared_again.requests) == (1, [])
    assert sorted(
        {r.metadata["states"] for r, _ in vault.stored if len(r.metadata["states"]) < 64}
    ) == ["start-only/1"]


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
        # A declared reading with no record is no evidence the state was reached.
        ("no_record", "wasn't reached: its reading didn't hold after its route"),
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


async def test_a_project_that_declares_no_states_is_mapped_at_the_start_of_a_play(monkeypatch):
    """SIP-0117 R5.46, by the owner's ruling of 2026-12-05. Bug caught: every proposal on a
    product failing for want of a declaration (its state from 2026-11-30 until this), a file
    read from the product's repository, or a start-only read refused because it returns no
    record, when its scenario declares no reading."""
    port, vault = _Port(), _Vault()

    given = await _input(monkeypatch, projects=_Projects(None), port=port, vault=vault)

    [(request, _owner)] = port.requests
    scenario = request.scenario
    assert (scenario.scenario_id, scenario.assertions) == ("start", ())
    assert _setup(scenario) == []
    place_map = PlaceMap.from_document(given["place_map"])
    assert [s.state_id for s in place_map.states] == ["start"]
    assert given["place_map"]["provenance"]["started_by"] == "the provider's own start of a play"
    [(ref, _content)] = vault.stored
    assert ref.metadata["states"] == "start-only/1"


async def test_an_undeclared_start_whose_play_didnt_complete_is_never_taken_as_reached(
    monkeypatch,
):
    """Bug caught: "asserts nothing" read as "nothing can fail", so a play that never started
    gives a map of a place nobody reached."""
    port, vault = _Port("interrupted"), _Vault()

    with pytest.raises(
        _ExecutionError, match=re.escape("state start wasn't read (interrupted)")
    ) as raised:
        await _input(monkeypatch, projects=_Projects(None), port=port, vault=vault)

    assert raised.value.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED
    assert vault.stored == []


@pytest.mark.parametrize(
    ("states", "answer", "state"),
    [
        # A declared ready reading that never holds, with nothing declared past the start.
        ({**STATES, "states": []}, "not_reached", "start"),
        # States with no ready: only their start asserts nothing. A state past it still has to
        # show its reading, and a completed read with no record of it isn't that.
        ({k: v for k, v in STATES.items() if k != "ready"}, "no_record", "crate_open"),
    ],
    ids=["a-declared-ready-never-holds", "a-declared-state-past-an-undeclared-start"],
)
async def test_only_an_undeclared_start_is_reached_without_a_record(
    monkeypatch, states, answer, state
):
    """Bug caught: the rule for the one scenario that declares no reading applied to every state
    of a declaration with no ``ready``, or to a start whose ``ready`` is declared."""
    port = _Port(answer)

    with pytest.raises(
        _ExecutionError, match=re.escape(f"the place's state {state} wasn't reached")
    ):
        await _input(monkeypatch, projects=_Projects(states), port=port)


async def test_states_declared_with_no_ready_reading_wait_for_each_states_own(monkeypatch):
    """Bug caught: a state past the start read with no wait at all once ``ready`` is optional,
    or the start of such states asked for a record its scenario never declared."""
    port = _Port()
    no_ready = {k: v for k, v in STATES.items() if k != "ready"}

    given = await _input(monkeypatch, projects=_Projects(no_ready), port=port)

    start, crate = (r.scenario for r, _ in port.requests)
    assert (_setup(start), start.assertions) == ([], ())
    assert _setup(crate) == ["click_gui", "wait_until"]
    assert crate.assertions == ("in-state",)
    assert [s["id"] for s in given["place_map"]["states"]] == ["start", "crate_open"]
    assert given["place_map"]["provenance"]["started_by"] == "the provider's own start of a play"


@pytest.mark.parametrize(
    ("projects", "says"),
    [
        (
            _Projects({"schema": "squadops.place_states/1", "states": "crate_open"}),
            "the Project's place states can't be read: place states: states is a list",
        ),
        (
            _Projects({"schema": "squadops.place_states/1", "ready": {}, "states": []}),
            "the Project's place states can't be read: place states: ready is an object",
        ),
        (
            _Projects(recorded=False),
            "the Project's Development Configuration can't be read for its states",
        ),
    ],
    ids=["states-not-a-list", "a-malformed-ready", "no-such-revision"],
)
async def test_stored_states_the_reader_refuses_fail_before_any_read(monkeypatch, projects, says):
    """The MacBook lane's review: read strictly at the read as well as at registration. Bug
    caught: a revision recorded before a rule, or changed at the store, reaching the worker as
    a scenario, or the run going on with no map."""
    port = _Port()

    with pytest.raises(_ExecutionError, match=re.escape(says)):
        await _input(monkeypatch, projects=projects, port=port)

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
            projects=_Projects(), vault=vault, remote_execution=port,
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


# --- #3480 part 2 (SIP-0117 R5.61): the reader's ``reads_as`` -----------------------------------


async def test_the_readers_reads_as_reaches_the_map_the_proposal_is_given_and_the_stored_one(
    monkeypatch,
):
    """Entered at ``place_map_input``, as a proposal's run calls it. Bug caught: the declaration
    dropped where the state reads are assembled, so the map says nothing reads a label's text
    and the seam lets a panel's text through."""
    vault = _Vault()

    given = await _input(monkeypatch, vault=vault)

    assert given["place_map"]["reads_as"] == HELD["reads_as"]
    [entry] = PlaceMap.from_document(given["place_map"]).reads_as
    assert (entry.kind, entry.arguments, entry.value_kind, entry.value_name) == (
        "gui_state", (("state", "text"),), "property", "Text"
    )  # fmt: skip
    [(_ref, content)] = vault.stored
    assert json.loads(content)["reads_as"] == HELD["reads_as"]


@pytest.mark.parametrize(
    ("held", "says"),
    [
        # A worker built before the declaration: its read is refused, and names what it lacks.
        (
            [{k: v for k, v in HELD.items() if k != "reads_as"}] * 2,
            "the place's state start: the state read's evidence isn't a state's instances, "
            "values, skipped paths and the reader's declarations: it lacks ['reads_as']",
        ),
        # Two states read by workers that say different things of one reader.
        ([HELD, {**HELD, "reads_as": []}], "the place's state reads disagree on reads_as"),
    ],
    ids=["a-worker-built-before-it", "two-reads-that-disagree"],
)
async def test_a_state_read_that_doesnt_say_what_the_others_do_fails_as_infrastructure(
    monkeypatch, held, says
):
    """Bugs caught: a read with no declaration assembled as a reader that declares none, so the
    container check is off for that map and nothing says so; one map holding two readers'
    rules. Neither is the squad's work, so neither is its failed attempt."""
    vault = _Vault()

    with pytest.raises(_ExecutionError, match=re.escape(says)) as raised:
        await _input(monkeypatch, port=_Port(held=held), vault=vault)

    assert raised.value.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED
    assert vault.stored == []


@pytest.mark.parametrize(
    ("declared", "says"),
    [
        (
            [{"observe": {"kind": "gui_state", "path": "PlayerGui.Deck"},
              "value": {"kind": "property", "name": "Text"}}],
            "place map: reads_as entry",
        ),
        # Text is a sequence too: made into a list it would be refused letter by letter.
        ("gui_state", "place map: 'reads_as' is a list, empty when the reader names none"),
        (None, "place map: 'reads_as' is a list, empty when the reader names none"),
        ({"gui_state": "Text"}, "place map: 'reads_as' is a list, empty when the reader names none"),
    ],
    ids=["an-entry-that-names-a-path", "text", "nothing", "an-object"],
)  # fmt: skip
async def test_a_malformed_reads_as_from_a_worker_is_refused_when_the_map_is_assembled(
    monkeypatch, declared, says
):
    """Bugs caught: a declaration the check can't apply stored in a map and handed to a proposal,
    which then fails on it at every attempt; one that isn't a list made into one, and read as a
    reader that declares none or refused for something the worker never wrote."""
    bad = {**HELD, "reads_as": declared}
    vault = _Vault()

    with pytest.raises(
        _ExecutionError, match=re.escape(f"the place's map can't be assembled: {says}")
    ):
        await _input(monkeypatch, port=_Port(held=[bad, bad]), vault=vault)

    assert vault.stored == []


async def test_a_map_stored_before_a_rule_of_the_maps_is_read_again_and_never_handed_on(
    monkeypatch, caplog
):
    """A map is read back before it is stored, so a stored one the rules refuse was stored
    before one of them: here, before the reader declared ``reads_as``. Bugs caught: that map
    handed to the proposal, which refuses it at every attempt while the unchanged key keeps
    finding it; or read as a map that declares nothing; or the place read again on every
    proposal after the first."""
    vault = _Vault()
    await _input(monkeypatch, vault=vault)
    [(ref, content)] = vault.stored
    before = json.loads(content)
    del before["reads_as"]
    vault.stored[0] = (ref, json.dumps(before).encode())

    again = _Port()
    with caplog.at_level("WARNING", logger="squadops.execution.place_map_read"):
        given = await _input(monkeypatch, vault=vault, port=again)
    reused = _Port()
    then = await _input(monkeypatch, vault=vault, port=reused)

    assert len(again.requests) == 2
    assert given["place_map"]["reads_as"] == HELD["reads_as"]
    assert f"place_map_stored_before_a_rule artifact={ref.artifact_id}" in caplog.text
    assert "missing keys ['reads_as']" in caplog.text
    assert len(vault.stored) == 2
    # The map just read is the one reused: the older one is passed over each time.
    assert (reused.requests, then["place_map"]) == ([], given["place_map"])
