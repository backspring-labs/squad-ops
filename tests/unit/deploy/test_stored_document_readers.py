"""What each stored document's reader does with a key it doesn't know (SIP-0119 §6.5).

``stored_documents.py`` says ``IGNORES`` or ``REFUSES`` of each, and a rollback without the owner's word
rests on it: a document called ``IGNORES`` that is refused is found by the older revision, once it is
back in service. So the readers are run here, on a document that holds every key its class has, and then
with one more key in each of its objects.

An object whose keys are the document's own data (a map of paths, say) is empty in the example, so it gets
no such key: another key there is another path.
"""

from __future__ import annotations

import asyncio
import dataclasses
import enum
import json
import tempfile
import types
import typing
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from adapters.cycles import postgres_campaign_registry as campaign_rows
from adapters.cycles import postgres_cycle_registry as cycle_rows
from adapters.cycles import postgres_deploy_registry as deploy_rows
from adapters.cycles import postgres_goal_set_registry as goal_rows
from adapters.cycles import postgres_project_registry as project_rows
from adapters.cycles.filesystem_artifact_vault import (
    _LISTING_FORMAT,
    LISTING_SUMMARY,
    FilesystemArtifactVault,
    _Listed,
)
from adapters.cycles.postgres_squad_profile import PostgresSquadProfile
from adapters.remote_execution import postgres_worker_registry_store as worker_rows
from adapters.scenarios import postgres_scenario_store as scenario_rows
from squadops.api.cycle_schemas import CycleCreateRequest
from squadops.api.routes.agent_status import AgentLLMStatus
from squadops.api.runtime.health_checker import HealthChecker
from squadops.campaigns import change_request, escalation
from squadops.campaigns.calibration_record import CalibrationRecord
from squadops.campaigns.equipment import changed_parts, equipment, equipment_digest
from squadops.campaigns.models import (
    CampaignGoals,
    CampaignState,
    ControlOperation,
    ControlOutcome,
    SubmittedProposal,
    WorkClass,
)
from squadops.cycles import deploy_record, models
from squadops.cycles.failure_attribution import FailureEvent
from squadops.cycles.implementation_plan import ImplementationPlan
from squadops.cycles.merge_decisions import MergeDecisions
from squadops.cycles.plan_authoring_brief import PlanAuthoringBrief
from squadops.cycles.proposal_failure import ProposalFailure
from squadops.cycles.run_loop_summary import RunLoopSummary, RunTerminalDecision
from squadops.cycles.skillset_content import content_entries, read_kept_document
from squadops.cycles.verification_contract import VerificationContract
from squadops.cycles.verification_integrity import RunVerificationSummary
from squadops.deploy.journal import Entry, History
from squadops.deploy.models import Action
from squadops.deploy.stored_documents import IGNORES, REFUSES
from squadops.memory import annotation, assessment, exposures, lessons, observations, records
from squadops.memory.authoring_envelope import AuthoringReplayEnvelope, messages_digest
from squadops.memory.chat import ChatExposure
from squadops.memory.replay_runs import ReplayRun
from squadops.projects import baseline, goal_set
from squadops.projects.baseline import parse_baseline
from squadops.projects.checkout import CheckoutManifest
from squadops.projects.contribution import Contribution
from squadops.projects.derived_profile import parse_profile
from squadops.projects.development_configuration import parse_configuration
from squadops.projects.drift import SourceDrift
from squadops.projects.goal_set_assessments import AssessmentEvidence
from squadops.projects.models import ProjectOwnership
from squadops.projects.source_context import parse_source_context
from squadops.projects.sync import SYNC_SCHEMA, unreconciled
from squadops.projects.verification import SourceVerification, previous_verification_baseline
from squadops.remote_execution import wire, workers
from squadops.remote_execution.place_map import STATES_SCHEMA, PlaceMap
from squadops.sandbox import findings
from squadops.scenarios import evaluation, evidence, held_out, quality
from squadops.scenarios import models as scenario_models
from squadops.stacks.scaffold import InterfaceManifest
from tests.fixtures.goal_set import goal_set_document
from tests.fixtures.merge_decisions import BLOCKING, merge_decisions_yaml
from tests.fixtures.shared_contract.repository import recorded
from tests.unit.campaigns.builders import campaign
from tests.unit.cycles import skillset_fixture
from tests.unit.deploy.world import A, B, Deployment
from tests.unit.remote_execution.place_map_fixture import DOOR_MAP
from tests.unit.remote_execution.registry_contract import passing, request
from tests.unit.scenarios.suite_fixtures import SUITE

AT = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
#: What a newer revision added, in every object of a document.
LATER = {"a_later_key": "a later value"}
#: In these, the objects under some keys hold data under keys of its own: files by path, shapes and
#: error codes by name, an image's facts, and a check's parameters. A later key there is more data.
_MANIFEST = frozenset({"request_shapes", "codes"})
OWN_KEYS: dict[str, frozenset[str]] = {
    "project_development_configurations.document": frozenset({"evaluation_environment"}),
    "project_inherited_baselines.document": frozenset({"environment"}),
    "project_initializations.manifest": _MANIFEST,
    "file:interface_manifest.yaml": _MANIFEST,
    "file:implementation_plan.yaml": frozenset({"acceptance_criteria"}),
    "file:verification_contract.yaml": frozenset(
        "fill_files interface implementation build checks request expect capture json".split()
    ),
    "file:skillset_content.json": frozenset({"files"}),
    "file:.listing.json": frozenset({"artifacts"}),
}


#: Fields whose reader holds them to a vocabulary, or to each other.
CONSISTENT: dict[type, dict[str, Any]] = {
    RunTerminalDecision: {
        "skill_stop": {"skillset": "s", "skill": "k", "opening": "o", "line": "l"},
    },
    baseline.CheckResult: {"result": "PASS"},
    findings.FindingsReading: {"reader": "pytest"},
    evaluation.ScenarioOutcome: {
        "result": evaluation.ScenarioResult.FAILED,
        "blocked_reason": None,
    },
    quality.LintReading: {"reason": None, "reading": {}},
    quality.QualityReading: {"reason": None},
    records.Reference: {"ref": "repo:file:AGENTS.md@abc"},
    records.Source: {"kind": "api_call"},
    records.TaskTarget: {"carries_into": "continuations"},
}


class Row(dict):
    """A table's row, whose other columns are NULL."""

    def __missing__(self, column: str) -> None:
        return None


def example(of: Any, **given: Any) -> Any:
    """A value of the type with every field filled, so that its document has every key it can have."""
    if dataclasses.is_dataclass(of):
        given = {**CONSISTENT.get(of, {}), **given}
        hints = typing.get_type_hints(of)
        filled = {
            f.name: example(hints[f.name]) for f in dataclasses.fields(of) if f.name not in given
        }
        return of(**filled, **given)
    if isinstance(of, type) and hasattr(of, "_field_defaults"):
        return of(**{k: example(v) for k, v in typing.get_type_hints(of).items()})
    origin, args = typing.get_origin(of), typing.get_args(of)
    if origin in (typing.Union, types.UnionType):
        return example(args[0])
    if origin is typing.Literal:
        return args[0]
    if origin is tuple and args[-1] is not Ellipsis:
        return tuple(example(a) for a in args)
    if origin in (tuple, list, frozenset):
        return origin([example(args[0])])
    if origin is not None or of in (dict, Mapping):
        return {}
    if isinstance(of, type) and issubclass(of, enum.Enum):
        return next(iter(of))
    return {str: "a", int: 1, float: 1.5, bool: True, datetime: AT, bytes: b"a", Any: "a"}[of]


def with_a_later_key(document: Any, own_keys: frozenset[str], own: bool = False) -> Any:
    """The document as a newer revision writes it: one more key in every object, but for the empty ones and
    those under one of ``own_keys``."""
    if isinstance(document, dict):
        kept = {k: with_a_later_key(v, own_keys, k in own_keys) for k, v in document.items()}
        return kept if own or not document else {**kept, **LATER}
    if isinstance(document, list):
        return [with_a_later_key(v, own_keys, own) for v in document]
    return document


# --- A document as this revision writes it, and the reader a revision reads it with ---


def _campaign(**columns: Any) -> Any:
    whole = campaign_rows._campaign_args(
        campaign(
            objective=dataclasses.replace(
                campaign().objective,
                work_class=example(WorkClass, prd_tier="tier-1", attendance="unattended"),
                goals=example(CampaignGoals),
                stop_when="backlog_done",
            )
        )
    )
    row = Row(
        campaign_id="cmp_a",
        project_id="p",
        objective=_plain(whole[2]),
        policy=_plain(whole[3]),
        state="draft",
    )
    return campaign_rows._row_to_campaign(Row({**row, **columns}))


def _written_campaign(column: int) -> Any:
    return campaign_rows._campaign_args(campaign(objective=_campaign().objective))[column]


def _deploy_record(**columns: Any) -> deploy_record.DeployRecord:
    return deploy_rows._row_to_record(Row({"services": [], "models": [], **columns}))


def _evaluation(**columns: Any) -> evaluation.EvaluationRecord:
    row = {f.name: None for f in dataclasses.fields(evaluation.EvaluationRecord)}
    row |= {"cycle_id": "cyc_a"}
    return scenario_rows._row_to_evaluation({**row, "outcomes": [], **columns})


def _remeasure(**columns: Any) -> quality.QualityReading:
    row = {f.name: None for f in dataclasses.fields(scenario_rows.QualityRemeasure)}
    row |= {"provenance": "p", "round": 1}
    return scenario_rows._row_to_remeasure({**row, **columns})


def _agent_llm(document: Any) -> Any:
    class Connection:
        async def fetchrow(self, *_: Any) -> dict[str, Any]:
            return {"llm": document, "revision": "r", "last_heartbeat": AT}

    class Pool:
        def acquire(self) -> Pool:
            return self

        async def __aenter__(self) -> Connection:
            return Connection()

        async def __aexit__(self, *_: Any) -> None:
            return None

    checker = HealthChecker(pg_pool=Pool(), config=None, deploy_registry=None)
    checker._heartbeat_is_fresh = lambda _: True
    return asyncio.run(checker.agent_llm("qa-agent"))


def _yaml_file(of: Any) -> Callable[[Any], Any]:
    return lambda document: of.from_yaml(yaml.safe_dump(document))


def _plain(document: Any) -> Any:
    return json.loads(json.dumps(document, default=str))


def _agents(document: Any) -> Any:
    return PostgresSquadProfile._agents_from_dicts("full", document)


def _written_agents() -> Any:
    return PostgresSquadProfile._agents_to_dicts((example(models.AgentProfileEntry),))


def _envelope() -> dict[str, Any]:
    messages = ({"role": "user", "content": "Write it."},)
    return example(
        AuthoringReplayEnvelope,
        messages=messages,
        messages_sha256=messages_digest(messages),
        schema_version=1,
    ).to_dict()


def _escalation(document: Any) -> Any:
    """One opened and one closed, as the control log's rows hold them, and a start's record."""
    opened, closed, start = document
    rows = [
        types.SimpleNamespace(
            operation=operation,
            outcome=ControlOutcome.APPLIED,
            binding=binding,
            actor="owner",
            committed_at=AT,
        )
        for operation, binding in (
            (ControlOperation.ESCALATION_OPENED, opened),
            (ControlOperation.ESCALATION_CLOSED, closed),
        )
    ]
    return (
        escalation.escalations(rows, CampaignState.PAUSED),
        CalibrationRecord.from_binding(start["calibration_record"]),
    )


_ESCALATION = (
    {
        "escalation_id": "esc_a",
        "kind": "plan_review",
        "opened_at": AT.isoformat(),
        "identity": {"run_id": "run_a", "cycle_id": "cyc_a", "gate_name": "g"},
        "failed": [{"condition": "c", "reading": "r"}],
        "questions": ["q"],
        "decision_ids": ["d"],
    },
    {"escalation_id": "esc_a", "state": "resolved"},
    {"calibration_record": example(CalibrationRecord).to_binding()},
)


def _suite(document: Any) -> Any:
    """Read under the digest its writer gave it, which is of all it wrote."""
    digest = scenario_models._sha(
        sorted([s["scenario_id"], scenario_models._sha(s)] for s in document["scenarios"])
    )
    row = Row(content=document, digest=digest, state="draft", drafted_by="reviewer")
    return scenario_rows._row_to_record(row).suite


def _source_verification(document: Any) -> Any:
    return previous_verification_baseline(
        document, ref="art_a", project_id="p", commit="c" * 40, revision=1
    )


def _change_request(document: Any) -> Any:
    return change_request.load_stored_change_request(yaml.safe_dump(document))


def _verification() -> Any:
    return example(
        SourceVerification,
        project_id="p",
        development_configuration_revision=1,
        rebase=None,
        repair_of=None,
    ).to_document()


def _with_place_states(document: dict[str, Any]) -> dict[str, Any]:
    started = {
        "observe": {"kind": "attribute", "path": "Workspace.Door", "name": "Open"},
        "expect": {"op": "equals", "value": True},
    }
    technical = document["configuration"]["technical"]
    technical["place_states"] = {"schema": STATES_SCHEMA, "ready": started, "states": []}
    return document


def _play_evaluation(planned: Any) -> Any:
    row = {f.name: None for f in dataclasses.fields(held_out.PlayEvaluation) if f.name != "plays"}
    row |= {"kind": next(k for k in held_out.EvaluationKind if k != "commissioning")}
    return scenario_rows._row_to_play_evaluation({**row, "planned": planned}, [])


def _journal() -> list[dict[str, Any]]:
    """The lines of a deploy that was verified, and of the rollback from it."""
    deployment = Deployment()
    deployment.adopted()
    deployment.authorize(B)
    deployment.ask(Action.DEPLOY, B)
    deployment.ask(Action.ROLLBACK, A)
    return deployment.journal.lines()


def _history(lines: Any) -> Any:
    return History.of(Entry.from_dict(line) for line in lines)


def _skillsets() -> tuple[Any, Any]:
    """A cycle's skillset record, and the copy of its skills kept beside it."""
    with pytest.MonkeyPatch.context() as patch:
        return skillset_fixture.built(skillset_fixture.requiring_config(patch))


def _skillset_record(document: Any) -> Any:
    """As a launch reads it: beside the equipment its Campaign pinned."""
    found, pinned = equipment(document), equipment(_plain(_skillsets()[0]))
    if equipment_digest(found) != equipment_digest(pinned):
        raise ValueError(changed_parts(pinned, found))
    return found


def _listing(document: Any) -> Any:
    with tempfile.TemporaryDirectory() as directory:
        vault = FilesystemArtifactVault(directory)
        (vault._base_dir / LISTING_SUMMARY).write_text(json.dumps(document))
        return vault._load_listing_summary(vault._base_dir)


def _written_listing() -> Any:
    listed = example(_Listed)
    return {
        "format": _LISTING_FORMAT,
        "fields": list(_Listed._fields),
        "artifacts": {"art_a": list(listed)},
    }


def _later_change_request() -> Any:
    """As a newer revision writes it, whose class has one more field, which its hash is of."""
    now = change_request.load_stored_change_request(_STORED_REQUEST.read_text())
    later = dataclasses.make_dataclass(
        "Later", [("a_later_key", str, "a later value")], bases=(type(now),), frozen=True
    )
    fields = {f.name: getattr(now, f.name) for f in dataclasses.fields(now)}
    written = later(**{**fields, "content_hash": change_request.content_hash(later(**fields))})
    return yaml.safe_load(change_request.stored_change_request(written))


_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
_EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
_STORED_REQUEST = sorted((_FIXTURES / "campaigns").glob("change-request-*.yaml"))[0]


def _file(path: Path) -> Callable[[], Any]:
    return lambda: yaml.safe_load(path.read_text())


def _shared(output: str) -> Callable[[], Any]:
    return lambda: recorded(output, "valid")


def _of(of: Any, **given: Any) -> Callable[[], Any]:
    return lambda: dataclasses.asdict(example(of, **given))


def _dict_of(of: Any, **given: Any) -> Callable[[], Any]:
    return lambda: example(of, **given).to_dict()


_LLM = {"provider": "p", "endpoint": "e", "models": ["m"], "listing_error": None}

#: Each document as this revision writes it, and what reads it.
READ: dict[str, tuple[Callable[[], Any], Callable[[Any], Any]]] = {
    "cycle_registry.task_flow_policy": (
        lambda: cycle_rows._policy_to_dict(example(models.TaskFlowPolicy)),
        lambda d: cycle_rows.PostgresCycleRegistry(None, retry=None)._row_to_cycle(
            Row(task_flow_policy=d)
        ),
    ),
    "cycle_registry.source_context": (_shared("project_source_context"), parse_source_context),
    "run_verification_summaries.summary": (
        lambda: cycle_rows._verification_summary_to_dict(example(RunVerificationSummary)),
        cycle_rows._verification_summary_from_dict,
    ),
    "run_loop_summaries.summary": (_dict_of(RunLoopSummary), RunLoopSummary.from_dict),
    "authoring_envelopes.envelope": (_envelope, AuthoringReplayEnvelope.from_dict),
    "squad_profiles.agents": (_written_agents, _agents),
    "squad_profiles_seed_log.seeded_agents": (_written_agents, _agents),
    "deploy_records.engine": (
        lambda: deploy_rows._engine_document(example(deploy_record.EngineIdentity)),
        lambda d: _deploy_record(engine=d),
    ),
    "deploy_records.services": (
        lambda: [_of(deploy_record.ServiceImage)()],
        lambda d: _deploy_record(services=d),
    ),
    "deploy_records.models": (
        lambda: [_of(deploy_record.ModelWeights)()],
        lambda d: _deploy_record(models=d),
    ),
    "deploy_records.squad_profiles": (
        lambda: [_of(deploy_record.ProfileVersion)()],
        lambda d: _deploy_record(squad_profiles=d),
    ),
    "agent_status.llm": (lambda: AgentLLMStatus(**_LLM).model_dump(), _agent_llm),
    "cycle_failure_records.event": (
        _of(FailureEvent),
        lambda d: cycle_rows._row_to_failure_record(Row(event=d, state="recorded")),
    ),
    "campaign_control_log.binding": (lambda: list(_ESCALATION), _escalation),
    "campaigns.objective": (
        lambda: _written_campaign(2),
        lambda d: _campaign(objective=d),
    ),
    "campaigns.policy": (lambda: _written_campaign(3), lambda d: _campaign(policy=d)),
    "campaigns.proposal": (_of(SubmittedProposal), campaign_rows._row_to_proposal),
    "campaign_launch_intents.cycle_request": (
        lambda: {"squad_profile_id": "full", "notes": "n"},
        lambda d: CycleCreateRequest(**d),
    ),
    "project_records.ownership": (
        _of(ProjectOwnership),
        lambda d: project_rows._row_to_project(Row(ownership=d, lifecycle_status="READY", tags=[])),
    ),
    "project_development_configurations.document": (
        lambda: _with_place_states(recorded("development_configuration", "valid")),
        parse_configuration,
    ),
    "project_inherited_baselines.document": (_shared("inherited_baseline"), parse_baseline),
    "project_inherited_baselines.derived_profile": (
        lambda: (
            recorded("derived_profile", "valid")
            | {"lint": [{"check": "lint", "tool": "ruff", "findings": None}]}
        ),
        parse_profile,
    ),
    "project_initializations.manifest": (
        _file(_EXAMPLES / "03_group_run" / "interface_manifest.yaml"),
        _yaml_file(InterfaceManifest),
    ),
    "project_source_syncs.document": (
        lambda: {
            "schema": SYNC_SCHEMA,
            "baseline_commit": "b",
            "drift": example(SourceDrift, changed={"instructions": ("AGENTS.md",)}).to_document(),
            "contributions": [example(Contribution).to_document()],
        },
        lambda d: unreconciled([d], "b")["baseline_commit"],
    ),
    "project_goal_set_revisions.document": (
        goal_set_document,
        lambda d: goal_rows._row_to_revision(Row(document=d)),
    ),
    "project_goal_set_revisions.change": (
        lambda: example(goal_set.Change).to_document(),
        lambda d: goal_rows._row_to_revision(Row(document=goal_set_document(), change=d)),
    ),
    "project_goal_set_assessments.evidence": (
        lambda: example(AssessmentEvidence).to_document(),
        lambda d: goal_rows._row_to_assessment(Row(evidence=d, reading="met", supersedes=[])),
    ),
    "memory_observations.classification": (
        _dict_of(observations.Classification),
        lambda d: observations.Observation.from_dict(
            {**example(observations.Observation).to_dict(), "classification": d}
        ),
    ),
    "memory_observation_annotations.annotation_body": (
        _dict_of(annotation.Annotation),
        annotation.Annotation.from_dict,
    ),
    "memory_revisions.revision_body": (
        _dict_of(lessons.PatternRevision),
        lessons.PatternRevision.from_dict,
    ),
    "memory_approvals.approval_body": (_dict_of(lessons.Approval), lessons.Approval.from_dict),
    "memory_snapshots.snapshot_body": (_dict_of(lessons.Snapshot), lessons.Snapshot.from_dict),
    "memory_exposures.exposure_body": (
        _dict_of(exposures.Exposure),
        exposures.Exposure.from_dict,
    ),
    "memory_cycle_bindings.entry_body": (
        _dict_of(records.PinnedInstruction),
        records.PinnedInstruction.from_dict,
    ),
    "memory_assessments.assessment_body": (
        _dict_of(assessment.Assessment),
        assessment.Assessment.from_dict,
    ),
    "memory_replays.replay_body": (_dict_of(ReplayRun), ReplayRun.from_dict),
    "memory_record_revisions.document": (
        lambda: records.revision_document(example(records.Revision)),
        records.revision_from_document,
    ),
    "chat_exposures.sections": (
        lambda: example(ChatExposure).sections_document(),
        lambda d: ChatExposure.from_document(Row(sections=d)),
    ),
    "scenario_suites.content": (lambda: scenario_models.parse_suite(SUITE).content(), _suite),
    "scenario_evaluations.outcomes": (
        lambda: [example(evaluation.ScenarioOutcome).as_dict()],
        lambda d: _evaluation(outcomes=d),
    ),
    "scenario_evaluations.quality": (
        lambda: example(quality.QualityReading).as_dict(),
        lambda d: _evaluation(quality=d),
    ),
    "scenario_evaluations.quality_seeded": (
        lambda: example(quality.QualityReading).as_dict(),
        lambda d: _evaluation(quality_seeded=d),
    ),
    "scenario_evaluations.lint": (
        lambda: example(quality.LintReading).as_dict(),
        lambda d: _evaluation(lint=d),
    ),
    "scenario_evaluations.start_failure": (
        lambda: example(evaluation.StartFailure).as_dict(),
        lambda d: _evaluation(start_failure=d),
    ),
    "scenario_evidence.details": (
        _of(evidence.ScenarioEvidence, screenshot=None),
        lambda d: scenario_rows._row_to_evidence(Row(details=d)),
    ),
    "quality_remeasures.quality": (
        lambda: example(quality.QualityReading).as_dict(),
        lambda d: _remeasure(quality=d),
    ),
    "quality_remeasures.quality_seeded": (
        lambda: example(quality.QualityReading).as_dict(),
        lambda d: _remeasure(quality_seeded=d),
    ),
    "quality_remeasures.lint": (
        lambda: example(quality.LintReading).as_dict(),
        lambda d: _remeasure(lint=d),
    ),
    "scenario_play_evaluations.planned": (
        lambda: [_of(held_out.PlannedPlay)()],
        _play_evaluation,
    ),
    "remote_worker_sessions.operations": (
        lambda: [_of(workers.ServedOperation)()],
        lambda d: worker_rows._session(Row(operations=d, tool_versions={})),
    ),
    "remote_worker_sessions.declared_window": (
        lambda: worker_rows._window_document(example(workers.WorkerWindow)),
        lambda d: worker_rows._session(Row(operations=[], tool_versions={}, declared_window=d)),
    ),
    "remote_worker_sessions.last_gap": (
        lambda: worker_rows._gap_document(example(workers.ConnectionGap)),
        lambda d: worker_rows._session(Row(operations=[], tool_versions={}, last_gap=d)),
    ),
    "remote_worker_sessions.refused_revision": (
        _of(workers.RefusedRevision),
        lambda d: worker_rows._session(Row(operations=[], tool_versions={}, refused_revision=d)),
    ),
    "remote_operations.request": (
        lambda: wire.request_to_wire(request()),
        wire.request_from_wire,
    ),
    "remote_operations.result": (lambda: wire.result_to_wire(passing()), wire.result_from_wire),
    "remote_operations.late_result": (
        lambda: wire.result_to_wire(passing()),
        wire.result_from_wire,
    ),
    "file:metadata.json": (
        _of(models.ArtifactRef),
        lambda d: FilesystemArtifactVault._parse_metadata(json.dumps(d)),
    ),
    "file:interface_manifest.yaml": (
        _file(_EXAMPLES / "03_group_run" / "interface_manifest.yaml"),
        _yaml_file(InterfaceManifest),
    ),
    "file:implementation_plan.yaml": (
        _file(_FIXTURES / "authored_v4" / "implementation_plan.yaml"),
        _yaml_file(ImplementationPlan),
    ),
    "file:verification_contract.yaml": (
        _file(sorted((_FIXTURES / "reference_contract").glob("contract_v*.yaml"))[-1]),
        _yaml_file(VerificationContract),
    ),
    "file:merge_decisions.yaml": (
        lambda: {
            **yaml.safe_load(merge_decisions_yaml(BLOCKING)),
            "missing_proposals": [{"role": "qa", "failure_reason": "timeout"}],
        },
        _yaml_file(MergeDecisions),
    ),
    "file:plan_authoring_brief.yaml": (_of(PlanAuthoringBrief), _yaml_file(PlanAuthoringBrief)),
    "file:proposal_failure.yaml": (
        lambda: yaml.safe_load(
            example(ProposalFailure, failure_reason="timeout").to_yaml(),
        ),
        _yaml_file(ProposalFailure),
    ),
    "file:source_verification.json": (_verification, _source_verification),
    "file:source_checkout.json": (
        lambda: json.loads(example(CheckoutManifest).to_json()),
        lambda d: CheckoutManifest.from_json(json.dumps(d).encode()),
    ),
    "file:change_request.yaml": (_file(_STORED_REQUEST), _change_request),
    "cycle_registry.skillset_record": (lambda: _skillsets()[0], _skillset_record),
    "file:skillset_content.json": (
        lambda: _skillsets()[1],
        lambda d: content_entries(read_kept_document(json.dumps(d).encode(), _skillsets()[0])),
    ),
    "file:.listing.json": (_written_listing, _listing),
    "file:place_map.json": (lambda: DOOR_MAP, PlaceMap.from_document),
    "file:journal.jsonl": (_journal, _history),
}

#: A document whose later form isn't the example with a key in every object: the hash a change request
#: carries is of its new key too, and a journal's ``facts`` line is kept whole, whatever its keys.
LATER_FORM: dict[str, Callable[[Any], Any]] = {
    "file:change_request.yaml": lambda _: _later_change_request(),
    "file:journal.jsonl": lambda lines: [
        line if line["kind"] == "facts" else {**line, **LATER} for line in lines
    ],
}


@pytest.mark.parametrize("name", sorted(READ))
def test_the_registry_says_what_the_reader_does_with_a_key_it_does_not_know(name):
    """Bugs caught: a document listed as ``IGNORES`` whose reader refuses it, so a changed shape is
    called compatible with nobody asked why; and a reader made strict without the registry."""
    write, read = READ[name]
    document = _plain(write())
    now = read(document)
    if name in LATER_FORM:
        later = _plain(LATER_FORM[name](document))
    else:
        later = with_a_later_key(document, OWN_KEYS.get(name, frozenset()))

    assert "a_later_key" in json.dumps(later)
    if name in IGNORES:
        assert read(later) == now
    else:
        with pytest.raises((TypeError, ValueError)):
            read(later)


def test_every_document_with_a_shape_has_its_reader_run():
    """Bug caught: a document registered with a word nobody checked."""
    assert sorted(READ) == sorted({**IGNORES, **REFUSES})
