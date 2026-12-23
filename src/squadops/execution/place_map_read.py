"""The place's map, read before a proposal (SIP-0117 R5.39 part 3, #3332).

When the cycle's skillset record offers the map's contract (``map_operation``), a repository-backed
proposal is given the place's map of the tree it changes:
- **The states** are the owner's declaration in the Project's Development Configuration
  (``technical.place_states``, ``squadops.place_states/1``), at the revision the cycle pinned.
  Nothing is read from the product's repository (R5.46). A Project that declares none has the
  start of a play and nothing past it, and the provider's own start of a play is its condition.
- **A stored map** is reused when it was read on the same tree, from the same states, by a worker
  with the same tools: its key is (project, tree, the states' digest, the serving worker's tool
  digest). Undeclared states key as ``start-only/1``. Anything else is read again, and so is a
  stored map the map's rules no longer read (one stored before a rule, #3480).
- **Each state is read** by the runtime's own remote-execution port, as a baseline's scenario is
  (``ScenarioRuns``), owned by the cycle and its Campaign. A read that doesn't complete, or whose
  reading didn't hold after its route, fails the run as infrastructure, never the squad's work:
  a setup wait that times out doesn't stop a scenario, so without this a state's map could be
  another state's.
- The map is assembled, read back, stored in the vault and given to the proposal as
  ``place_map``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import uuid4

from squadops.capabilities.operation_supply import OperationSupplyError, map_operation
from squadops.capabilities.skillsets import packaged_skillsets
from squadops.core.hashing import canonical_json
from squadops.cycles.failure_attribution import TerminalKind
from squadops.cycles.models import ArtifactRef, Cycle, DevelopmentConfigurationNotFoundError
from squadops.cycles.run_loop_summary import RunTerminalDecision
from squadops.cycles.vault_reads import retrieve_recorded
from squadops.execution.execution_errors import _ExecutionError
from squadops.projects.development_configuration import ConfigurationInvalid
from squadops.remote_execution.models import (
    AssertionOutcome,
    OperationStatus,
    RemoteOperationRequest,
    result_defects,
)
from squadops.remote_execution.place_map import (
    START,
    START_ONLY,
    STARTED_BY,
    PlaceMap,
    PlaceMapError,
    PlaceStates,
    assembled_map,
    state_from_evidence,
)
from squadops.remote_execution.scenario import (
    ScenarioRefused,
    ScenarioVocabulary,
    frozen_scenario,
    staged_revision,
)
from squadops.remote_execution.workers import OperationOwner, ServedOperation

logger = logging.getLogger(__name__)

PLACE_MAP_ARTIFACT_TYPE = "place_map"
PLACE_MAP_FILENAME = "place_map.json"
_INFRASTRUCTURE = RunTerminalDecision(kind=TerminalKind.INFRASTRUCTURE_FAILED)


async def place_map_input(
    cycle: Cycle,
    *,
    tree_identity: str,
    files: Mapping[str, bytes],
    vocabulary: ScenarioVocabulary | None,
    projects: Any,
    vault: Any,
    remote_execution: Any,
    worker_registry: Any,
) -> dict[str, Any]:
    """``{"place_map": <document>}`` for the proposal, or ``{}`` when the cycle's squad reads no
    map. Raises ``_ExecutionError`` naming why no map could be given."""
    try:
        supplied = map_operation(cycle.skillset_record, packaged_skillsets())
    except OperationSupplyError as e:
        raise _ExecutionError(f"the place's map can't be read: {e}") from e
    if supplied is None:
        return {}
    if not tree_identity:
        # A map is versioned against its tree, so one keyed on none would be reused on any.
        raise _ExecutionError(
            "the place's map can't be read: the proposal names no tree it changes",
            terminal=_INFRASTRUCTURE,
        )
    if vocabulary is None:
        raise _ExecutionError(
            "the cycle's squad reads the place's map, and keeps no scenario reader's vocabulary "
            "to read its states with"
        )
    states, states_digest = await _states(cycle, projects)
    tools = await _serving_tools(worker_registry, supplied.provider, supplied.operation)
    key = {"tree": tree_identity, "states": states_digest, "tools": tools}
    cached = await _cached(vault, cycle.project_id, key) if tools else None
    if cached is not None:
        return {"place_map": cached}
    if remote_execution is None:
        raise _ExecutionError(
            "the place's map can't be read: this runtime binds no remote execution",
            terminal=_INFRASTRUCTURE,
        )
    document = await _read(cycle, supplied, states, files, vocabulary, remote_execution, key)
    await _store(cycle, vault, document, key)
    return {"place_map": document}


async def _states(cycle: Cycle, projects: Any) -> tuple[PlaceStates, str]:
    """The Project's declared states at the configuration revision the cycle pinned, and what a
    stored map is keyed on for them. Read strictly here too: a revision recorded before a rule,
    or changed at the store, is refused before the proposal's generation is spent."""
    context = cycle.source_context
    assert context is not None  # a repository-backed proposal pins one
    try:
        configuration = await projects.get_development_configuration(
            cycle.project_id, context.development_configuration_revision
        )
    except DevelopmentConfigurationNotFoundError as e:
        raise _ExecutionError(
            f"the cycle's squad reads the place's map, and the Project's Development "
            f"Configuration can't be read for its states: {e}"
        ) from e
    except ConfigurationInvalid as e:
        raise _ExecutionError(f"the Project's place states can't be read: {e}") from e
    declared = configuration.place_states
    if declared is None:
        return PlaceStates.start_only(), START_ONLY
    try:
        return PlaceStates.from_document(declared), sha256(
            canonical_json(dict(declared)).encode()
        ).hexdigest()
    except PlaceMapError as e:
        raise _ExecutionError(f"the Project's place states can't be read: {e}") from e


async def _serving_tools(worker_registry: Any, provider: str, operation: str) -> str:
    """The digest of the tools of the one live worker set that serves the map's operation, or
    ``""`` when none serves it or the ones that do differ (then the map is read, never reused)."""
    if worker_registry is None:
        return ""
    served = ServedOperation(provider, operation)
    digests = {
        sha256(canonical_json(dict(session.tool_versions)).encode()).hexdigest()
        for session, health in await worker_registry.sessions()
        if served in session.operations and health == "online"
    }
    return next(iter(digests)) if len(digests) == 1 else ""


async def _cached(vault: Any, project_id: str, key: Mapping[str, str]) -> dict | None:
    """The newest stored map of ``key`` that the map's rules read today, or ``None``. A map is
    read back before it is stored, so a stored one the rules refuse was stored before one of
    them (#3480: the reader's ``reads_as``). It isn't reused, and the place is read again."""
    refs = await vault.list_artifacts(project_id=project_id, artifact_type=PLACE_MAP_ARTIFACT_TYPE)
    for ref in sorted(refs, key=lambda r: r.created_at, reverse=True):
        if all((ref.metadata or {}).get(k) == v for k, v in key.items()):
            _ref, content = await retrieve_recorded(
                vault, ref.artifact_id, what="the place's stored map"
            )
            document = json.loads(content)
            try:
                PlaceMap.from_document(document)
            except PlaceMapError as e:
                # Said aloud: the read that follows costs a play of each state.
                logger.warning(
                    "place_map_stored_before_a_rule artifact=%s reason=%s", ref.artifact_id, e
                )
                continue
            return document
    return None


async def _read(
    cycle: Cycle,
    supplied: Any,
    states: PlaceStates,
    files: Mapping[str, bytes],
    vocabulary: ScenarioVocabulary,
    port: Any,
    key: Mapping[str, str],
) -> dict:
    staged = {}
    for path, content in files.items():
        try:
            staged[path] = content.decode("utf-8")
        except UnicodeDecodeError:
            continue
    # As the baseline's plays are owned (#3236): the cycle's cancel and its Campaign's abort stop it.
    owner = OperationOwner(cycle.cycle_id, cycle.campaign_id or None)
    dispatch = uuid4().hex[:12]
    reads = []
    provenance: dict[str, str] = {}
    for state_id, reading, document in states.scenarios(vocabulary.reader):
        # R5.46: the start of states with no ``ready`` asserts nothing. The provider's own start
        # of a play is its condition, and no other scenario is let through without an assertion.
        undeclared_start = state_id == START and states.ready is None
        try:
            scenario = frozen_scenario(document, vocabulary, may_assert_nothing=undeclared_start)
        except ScenarioRefused as e:
            raise _ExecutionError(f"the place's state {state_id} can't be read: {e}") from e
        request = RemoteOperationRequest(
            contract=supplied.contract,
            mode=supplied.mode,
            provider=supplied.provider,
            operation=supplied.operation,
            location=supplied.location,
            source_revision=staged_revision(staged),
            source_files=staged,
            scenario=scenario,
            task_id=f"place-map:{cycle.cycle_id}:{state_id}",
            dispatch_id=f"place-map:{dispatch}",
            # #3475: the place the states are declared on, which the worker holds or refuses.
            place=states.place,
        )
        result = await port.run_operation(request, owner)
        held = _state_read(state_id, request, result, asserts=not undeclared_start)
        route = next((s.route for s in states.states if s.state_id == state_id), ())
        reads.append((state_id, reading, route, held))
        provenance = {
            "place_baseline": str(result.ran_with.get("place_baseline", "")),
            "source_revision": request.source_revision,
        }
    try:
        return assembled_map(
            reader=vocabulary.reader,
            baseline_tree=key["tree"],
            provenance={
                **{k: v for k, v in provenance.items() if v},
                **{
                    "states": key["states"],
                    STARTED_BY: states.started_by,
                    "tools": key["tools"],
                    "read_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
            },  # fmt: skip
            # The reader says which kinds its read lists whole, which actions act on a control,
            # and which observation reads a value listed under another (#3480).
            enumerates=_declared(reads, "enumerates"),
            controls=_declared(reads, "controls"),
            reads_as=_declared_reads_as(reads),
            reads=reads,
        )
    except PlaceMapError as e:
        raise _ExecutionError(f"the place's map can't be assembled: {e}") from e


def _declared(reads: list, key: str) -> list[str]:
    """What every state read declares under ``key``, or ``_ExecutionError`` as infrastructure
    when two reads disagree: one map can't hold two readers' rules."""
    said = {tuple(sorted(held[key])) for *_rest, held in reads}
    if len(said) != 1:
        raise _ExecutionError(
            f"the place's state reads disagree on {key} ({sorted(said)}), so they weren't one "
            "reader's",
            terminal=_INFRASTRUCTURE,
        )
    return list(next(iter(said)))


def _declared_reads_as(reads: list) -> list:
    """What every state read declares as ``reads_as``, in the reader's own order, or
    ``_ExecutionError`` as infrastructure when two reads disagree. Its entries are read strictly
    when the map is assembled."""
    said = {canonical_json(held["reads_as"]) for *_rest, held in reads}
    if len(said) != 1:
        raise _ExecutionError(
            f"the place's state reads disagree on reads_as ({sorted(said)}), so they weren't one "
            "reader's",
            terminal=_INFRASTRUCTURE,
        )
    return json.loads(next(iter(said)))


def _state_read(
    state_id: str, request: RemoteOperationRequest, result: Any, *, asserts: bool = True
) -> dict:
    """The state's read, or ``_ExecutionError`` as infrastructure: a result the requester can't
    read, a read that didn't complete, or one whose reading didn't hold after its route.

    ``asserts`` is False only for the start of states with no ``ready`` (R5.46): its scenario
    declares no reading, so a completed operation is the start reached, and no record is asked
    for. A record that didn't pass still fails it."""
    defects = result_defects(request, result)
    if defects:
        raise _ExecutionError(
            f"the place's state {state_id} came back unreadable: {'; '.join(defects)}",
            terminal=_INFRASTRUCTURE,
        )
    if result.status is not OperationStatus.COMPLETED:
        raise _ExecutionError(
            f"the place's state {state_id} wasn't read ({result.status.value}): {result.reason}",
            terminal=_INFRASTRUCTURE,
        )
    missed = [r for r in result.records if r.outcome is not AssertionOutcome.PASSED]
    if missed or (asserts and not result.records):
        raise _ExecutionError(
            f"the place's state {state_id} wasn't reached: its reading didn't hold after its "
            "route ("
            + "; ".join(f"{r.outcome.value}, observed {r.observed}" for r in missed)
            + "), so its map would be another state's",
            terminal=_INFRASTRUCTURE,
        )
    try:
        return state_from_evidence((e.name, e.content) for e in result.evidence)
    except PlaceMapError as e:
        raise _ExecutionError(f"the place's state {state_id}: {e}", terminal=_INFRASTRUCTURE) from e


async def _store(cycle: Cycle, vault: Any, document: Mapping[str, Any], key: Mapping[str, str]):
    content = json.dumps(document, sort_keys=True).encode("utf-8")
    await vault.store(
        ArtifactRef(
            artifact_id=f"art_{uuid4().hex[:12]}",
            project_id=cycle.project_id,
            cycle_id=cycle.cycle_id,
            run_id="",
            artifact_type=PLACE_MAP_ARTIFACT_TYPE,
            filename=PLACE_MAP_FILENAME,
            content_hash=sha256(content).hexdigest(),
            size_bytes=len(content),
            media_type="application/json",
            created_at=datetime.now(UTC),
            metadata=dict(key),
        ),
        content,
    )
