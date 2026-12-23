"""
Domain ↔ DTO mapping functions for SIP-0064.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from squadops.api.cycle_schemas import (
    AgentProfileEntryResponse,
    ArtifactRefResponse,
    AttributionReadingDTO,
    BindingHoldResponse,
    ContributionDTO,
    CycleAssessmentResponse,
    CycleOutcomeDTO,
    CycleResponse,
    EvidenceRefDTO,
    GateDecisionResponse,
    GateDTO,
    IndicatorDTO,
    ProjectOwnershipResponse,
    ProjectResponse,
    ProjectSourceResponse,
    ReplayProvenanceDTO,
    RunGateResponse,
    RunHaltResponse,
    RunResponse,
    SquadProfileResponse,
    TaskFlowPolicyDTO,
    UnresolvedRecordResponse,
    UnverifiedCheckDTO,
    WaivedCheckDTO,
    WorkloadProgressEntry,
)
from squadops.api.runtime.agent_labels import get_role_label
from squadops.cycles.cycle_end import RecordedEnd
from squadops.cycles.lifecycle import CycleReading, cycle_reading, workload_progress
from squadops.cycles.models import (
    ArtifactRef,
    Cycle,
    CycleStatus,
    GateDecision,
    Project,
    Run,
    RunStatus,
    SquadProfile,
)
from squadops.cycles.verification_integrity import CycleOutcome
from squadops.ports.cycles.cycle_registry import CycleRegistryPort


def project_to_response(project: Project) -> ProjectResponse:
    return ProjectResponse(
        project_id=project.project_id,
        name=project.name,
        description=project.description,
        created_at=project.created_at,
        tags=list(project.tags),
        has_prd=project.prd_path is not None,
        lifecycle_status=project.lifecycle_status.value,
        record_version=project.record_version,
        source=(
            ProjectSourceResponse(
                repo_uri=project.source.repo_uri,
                base_ref=project.source.base_ref,
                contribution_mode=project.source.contribution_mode,
                repository_root=project.source.repository_root,
            )
            if project.source is not None
            else None
        ),
        ownership=(
            ProjectOwnershipResponse(
                owner=project.ownership.owner,
                delegated_actions=list(project.ownership.delegated_actions),
                acceptance_policy_ref=project.ownership.acceptance_policy_ref,
            )
            if project.ownership is not None
            else None
        ),
        development_configuration_revision=project.development_configuration_revision,
        development_baseline_commit=project.development_baseline_commit,
        integrated_upstream_commit=project.integrated_upstream_commit,
        validation_diagnostic=project.validation_diagnostic,
    )


def run_gates(
    run: Run, workload_sequence: Sequence[Mapping[str, Any]], packets: Sequence[ArtifactRef]
) -> list[RunGateResponse]:
    """The gates ``run``'s workload holds (#3621), for the console's gate card: each decided
    gate, at its latest decision; and the gate its workload's entry in ``workload_sequence``
    declares, ``pending`` while the run is completed and no decision is recorded for it. Each
    names the plan gate's review packet stored for this run and gate (#950), the newest of
    ``packets``, with its operator warnings."""
    decided: dict[str, GateDecision] = {}
    for recorded in run.gate_decisions:
        decided[recorded.gate_name] = recorded
    declared = [
        str(e["gate"])
        for e in workload_sequence
        if e.get("type") == run.workload_type and e.get("gate")
    ]
    names = list(dict.fromkeys([*decided, *declared]))

    def packet(gate_name: str) -> ArtifactRef | None:
        held = [
            p for p in packets
            if (p.metadata or {}).get("run_id") == run.run_id
            and (p.metadata or {}).get("gate_name") == gate_name
        ]  # fmt: skip
        return max(held, key=lambda p: p.created_at) if held else None

    gates = []
    for name in names:
        latest = decided.get(name)
        if latest is None and run.status != RunStatus.COMPLETED.value:
            continue
        found = packet(name)
        gates.append(
            RunGateResponse(
                gate_name=name,
                state="decided" if latest is not None else "pending",
                decision=latest.decision if latest is not None else None,
                decided_by=latest.decided_by if latest is not None else None,
                decided_at=latest.decided_at if latest is not None else None,
                notes=latest.notes if latest is not None else None,
                review_packet=found.artifact_id if found is not None else None,
                operator_warnings=[
                    str(w) for w in ((found.metadata or {}).get("operator_warnings") or ())
                ]
                if found is not None
                else [],
            )
        )
    return gates


def run_to_response(run: Run, gates: Sequence[RunGateResponse] = ()) -> RunResponse:
    return RunResponse(
        run_id=run.run_id,
        cycle_id=run.cycle_id,
        run_number=run.run_number,
        status=run.status,
        initiated_by=run.initiated_by,
        resolved_config_hash=run.resolved_config_hash,
        resolved_config_ref=run.resolved_config_ref,
        started_at=run.started_at,
        finished_at=run.finished_at,
        gate_decisions=[
            GateDecisionResponse(
                gate_name=gd.gate_name,
                decision=gd.decision,
                decided_by=gd.decided_by,
                decided_at=gd.decided_at,
                notes=gd.notes,
                waived_checks=list(gd.waived_checks),
                waiver_reason=gd.waiver_reason,
            )
            for gd in run.gate_decisions
        ],
        artifact_refs=list(run.artifact_refs),
        gates=list(gates),
        workload_type=run.workload_type,
        failure_reason=run.failure_reason,
        binding_holds=[
            BindingHoldResponse(
                hold_id=h.hold_id,
                task_id=h.task_id,
                task_type=h.task_type,
                unresolved=[
                    UnresolvedRecordResponse(ref=ref, reason=reason, kind=str(kind))
                    for ref, reason, kind in h.unresolved
                ],
                sections=list(h.sections),
                held_at=h.held_at,
                released_at=h.released_at,
                cause=h.cause,
            )
            for h in run.binding_holds
        ],
        halt=RunHaltResponse(**dataclasses.asdict(run.halt)) if run.halt else None,
    )


def _policy_to_dto(policy) -> TaskFlowPolicyDTO:
    return TaskFlowPolicyDTO(
        mode=policy.mode,
        gates=[
            GateDTO(
                name=g.name,
                description=g.description,
                after_task_types=list(g.after_task_types),
            )
            for g in policy.gates
        ],
    )


def compute_workload_progress(
    workload_sequence: list[dict],
    runs: list[Run],
) -> list[WorkloadProgressEntry]:
    """The cycle's workload progress as the response carries it. The alignment and the status
    vocabulary are the domain's (``lifecycle.workload_progress``), which the cycle's reading and
    the list's status filter read too (#3224)."""
    return [
        WorkloadProgressEntry(
            index=e.index, workload_type=e.workload_type, run_id=e.run_id, status=e.status
        )
        for e in workload_progress(workload_sequence, runs)
    ]


def cycle_reading_of(cycle: Cycle, runs: list[Run], end: RecordedEnd | None) -> CycleReading:
    """The cycle's status as the cycle route reads it, which is the domain's one reading
    (``lifecycle.cycle_reading``): the list's status filter in each registry reads the same one
    (#3224). ``end`` is required, never defaulted: a caller that skips the end record reads #3201
    again."""
    return cycle_reading(cycle, runs, end)


def cycle_status_of(cycle: Cycle, runs: list[Run], end: RecordedEnd | None) -> CycleStatus:
    """``cycle_reading_of``'s status alone."""
    return cycle_reading_of(cycle, runs, end).status


async def read_status_of(cycles: CycleRegistryPort, cycle: Cycle) -> CycleStatus:
    """Read a cycle's runs and its latest recorded ending from the registry, then its status."""
    runs = await cycles.list_runs(cycle.cycle_id)
    return cycle_status_of(cycle, runs, await cycles.get_cycle_end(cycle.cycle_id))


def _cycle_outcome_to_dto(outcome: CycleOutcome) -> CycleOutcomeDTO:
    return CycleOutcomeDTO(
        verdict=outcome.verdict.value,
        verified=list(outcome.verified),
        failed=list(outcome.failed),
        unverified=[
            UnverifiedCheckDTO(check_id=u.check_id, reason=u.reason, required=u.required)
            for u in outcome.unverified
        ],
        required_unmet=list(outcome.required_unmet),
        run_count=outcome.run_count,
        inert=list(outcome.inert),
        waived=[
            WaivedCheckDTO(check_id=w.check_id, reason=w.reason, waived_by=w.waived_by)
            for w in outcome.waived
        ],
        replay=(
            ReplayProvenanceDTO(
                source_run_id=outcome.replay.source_run_id,
                boundary_index=outcome.replay.boundary_index,
                compatibility_set=list(outcome.replay.compatibility_set),
            )
            if outcome.replay is not None
            else None
        ),
    )


def _indicator_to_dto(ind) -> IndicatorDTO:
    return IndicatorDTO(
        name=ind.name,
        state=str(ind.state),
        value=ind.value,
        reason=ind.reason,
        refs=[EvidenceRefDTO(kind=str(r.kind), id=r.id) for r in ind.refs],
    )


def assessment_to_response(assessment) -> CycleAssessmentResponse:
    """Map a ``CycleAssessment`` onto the wire (SIP-0108 §4.1 (a)).

    DTO purity: the projection is a domain object and knows nothing about HTTP; the states
    and ref kinds are ``StrEnum`` members and go out as their plain strings, the way every
    other boundary in this file carries an enum.
    """
    reading = assessment.attribution
    attribution = reading.attribution
    return CycleAssessmentResponse(
        cycle_id=assessment.cycle_id,
        outcome=[_indicator_to_dto(i) for i in assessment.outcome],
        quality=[_indicator_to_dto(i) for i in assessment.quality],
        coordination=[_indicator_to_dto(i) for i in assessment.coordination],
        efficiency=[_indicator_to_dto(i) for i in assessment.efficiency],
        attribution=AttributionReadingDTO(
            state=str(reading.state),
            primary=(
                str(attribution.primary)
                if attribution is not None and attribution.primary is not None
                else None
            ),
            contributing=[
                ContributionDTO(
                    attribution=str(c.attribution),
                    source=c.source,
                    run_id=c.run_id,
                    task_id=c.task_id,
                    round_index=c.round_index,
                    check_id=c.check_id,
                    value=c.value,
                )
                for c in (attribution.contributing if attribution is not None else ())
            ],
            terminal_kind=str(reading.terminal_kind) if reading.terminal_kind else None,
            registry_version=attribution.registry_version if attribution is not None else None,
            reason=reading.reason,
            unrecorded=list(reading.unrecorded),
            refs=[EvidenceRefDTO(kind=str(r.kind), id=r.id) for r in reading.refs],
        ),
        assessment_version=assessment.assessment_version,
        attribution_registry_version=assessment.attribution_registry_version,
        evidence_identity=assessment.evidence_identity,
        assessor_framework_version=assessment.assessor.framework_version,
        assessor_git_sha=assessment.assessor.git_sha,
    )


def cycle_to_response(
    cycle: Cycle,
    runs: list[Run],
    end: RecordedEnd | None,
    cycle_outcome: CycleOutcome | None = None,
) -> CycleResponse:
    ws = cycle.resolved_config().get("workload_sequence", [])
    progress = compute_workload_progress(ws, runs)
    reading = cycle_reading_of(cycle, runs, end)
    status = reading.status
    return CycleResponse(
        cycle_id=cycle.cycle_id,
        project_id=cycle.project_id,
        created_at=cycle.created_at,
        created_by=cycle.created_by,
        prd_ref=cycle.prd_ref,
        squad_profile_id=cycle.squad_profile_id,
        squad_profile_snapshot_ref=cycle.squad_profile_snapshot_ref,
        task_flow_policy=_policy_to_dto(cycle.task_flow_policy),
        build_strategy=cycle.build_strategy,
        applied_defaults=cycle.applied_defaults,
        execution_overrides=cycle.execution_overrides,
        expected_artifact_types=list(cycle.expected_artifact_types),
        experiment_context=cycle.experiment_context,
        request_profile=cycle.request_profile,
        framework_version=cycle.framework_version,
        framework_git_sha=cycle.framework_git_sha,
        deploy_id=cycle.deploy_id,
        campaign_id=cycle.campaign_id,
        kind=cycle.kind,
        increment_id=cycle.increment_id,
        source_context=(
            cycle.source_context.to_document() if cycle.source_context is not None else None
        ),
        skillset_record=cycle.skillset_record,
        notes=cycle.notes,
        status=status.value,
        recorded_ending=(
            reading.recorded_ending.value if reading.recorded_ending is not None else None
        ),
        status_conflict=reading.conflict.value if reading.conflict is not None else None,
        cancelled_by=cycle.cancelled_by,
        runs=[run_to_response(r) for r in runs],
        workload_progress=progress,
        cycle_outcome=_cycle_outcome_to_dto(cycle_outcome) if cycle_outcome else None,
    )


def profile_to_response(
    profile: SquadProfile,
    *,
    is_active: bool = False,
    warnings: list[str] | None = None,
) -> SquadProfileResponse:
    return SquadProfileResponse(
        profile_id=profile.profile_id,
        name=profile.name,
        description=profile.description,
        version=profile.version,
        agents=[
            AgentProfileEntryResponse(
                agent_id=a.agent_id,
                role=a.role,
                serves_roles=list(a.serves_roles),
                skillsets=list(a.skillsets),
                role_label=get_role_label(a.role),
                display_name=a.agent_id.title(),
                model=a.model,
                enabled=a.enabled,
                config_overrides=a.config_overrides,
            )
            for a in profile.agents
        ],
        created_at=profile.created_at,
        updated_at=profile.updated_at,
        is_active=is_active,
        warnings=warnings or [],
    )


def artifact_to_response(artifact: ArtifactRef) -> ArtifactRefResponse:
    return ArtifactRefResponse(
        artifact_id=artifact.artifact_id,
        project_id=artifact.project_id,
        cycle_id=artifact.cycle_id,
        run_id=artifact.run_id,
        artifact_type=artifact.artifact_type,
        filename=artifact.filename,
        content_hash=artifact.content_hash,
        size_bytes=artifact.size_bytes,
        media_type=artifact.media_type,
        created_at=artifact.created_at,
        metadata=artifact.metadata,
        vault_uri=artifact.vault_uri,
        promotion_status=artifact.promotion_status,
        # Prompt provenance (SIP-0084 §10)
        system_prompt_bundle_hash=artifact.system_prompt_bundle_hash,
        system_fragment_ids=artifact.system_fragment_ids,
        system_fragment_versions=artifact.system_fragment_versions,
        request_template_id=artifact.request_template_id,
        request_template_version=artifact.request_template_version,
        request_render_hash=artifact.request_render_hash,
        capability_supplement_ids=artifact.capability_supplement_ids,
        full_invocation_bundle_hash=artifact.full_invocation_bundle_hash,
        prompt_environment=artifact.prompt_environment,
    )
