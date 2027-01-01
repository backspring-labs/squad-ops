"""The JSON documents a deployment stores, and what gives each its shape (SIP-0119 §6.6).

One entry per ``json`` or ``jsonb`` column, and one for each file the framework reads back with a strict
or a versioned reader. The columns are held to the migrations by a test. The files are listed by hand. An
entry names what the document is written from: classes, and the constants a reader compares with (a
schema's name, a list of words). ``document_shapes.py`` makes its fingerprint of them, and
``test_stored_documents_say_how_they_roll_back.py`` fails when one changes and no migration says so.

An entry is in one of three lists, by what its reader does with **a key it doesn't know**:

- ``IGNORES``: it reads the document without it. A key a newer revision adds is harmless to an older one.
- ``REFUSES``: it raises, or it calls the document altered. One added key, and the older revision can't
  read what the newer one wrote.
- ``NO_SHAPE``: no class gives the document its keys, so no machine can say that they changed. The entry
  says who writes them.

``test_stored_document_readers.py`` runs the readers and holds the first two lists to them. Neither word
is about any other change: a key removed or renamed, and a new word in an enum, can break a reader that
ignores unknown keys.

A path is text, and nothing here imports it: a class in ``adapters`` is named as any other is.

Not here: what a queue or a cache holds, the vault's ``_index.json`` and ``.baselines.json`` (names to
ids), and a product's own files.
"""

from __future__ import annotations

from collections.abc import Mapping

#: What is named, and the dotted paths of what gives it its shape.
Shapes = Mapping[str, tuple[str, ...]]

IGNORES: Shapes = {
    # Cycles and runs
    "cycle_registry.task_flow_policy": ("squadops.cycles.models.TaskFlowPolicy",),
    "cycle_registry.source_context": (
        "squadops.projects.source_context.ProjectSourceContext",
        "squadops.projects.source_context.SOURCE_CONTEXT_SCHEMA",
        "squadops.projects.source_context.PINNED_FROM",
    ),
    "run_verification_summaries.summary": (
        "squadops.cycles.verification_integrity.RunVerificationSummary",
    ),
    "run_loop_summaries.summary": ("squadops.cycles.run_loop_summary.RunLoopSummary",),
    "authoring_envelopes.envelope": (
        "squadops.memory.authoring_envelope.AuthoringReplayEnvelope",
        "squadops.memory.authoring_envelope.ENVELOPE_SCHEMA_VERSION",
    ),
    "squad_profiles.agents": ("squadops.cycles.models.AgentProfileEntry",),
    "squad_profiles_seed_log.seeded_agents": ("squadops.cycles.models.AgentProfileEntry",),
    "deploy_records.engine": ("squadops.cycles.deploy_record.EngineIdentity",),
    "agent_status.llm": ("squadops.api.routes.agent_status.AgentLLMStatus",),
    # Campaigns. A row's keys are its operation's own; these are the words its readers refuse others of.
    "campaign_control_log.binding": (
        "squadops.campaigns.binding_hold.HoldClass",
        "squadops.campaigns.calibration_record.CalibrationRecord",
        "squadops.campaigns.calibration_record.CALIBRATION_RECORD_SCHEMA",
        "squadops.campaigns.continuation.PendingAction",
        "squadops.campaigns.escalation.EscalationKind",
        "squadops.campaigns.escalation.EscalationState",
        "squadops.campaigns.models.CampaignState",
    ),
    # Projects
    "project_records.ownership": ("squadops.projects.models.ProjectOwnership",),
    "project_inherited_baselines.document": (
        "squadops.projects.baseline.InheritedBaseline",
        "squadops.projects.baseline.BASELINE_SCHEMA",
        "squadops.projects.baseline.RESULTS",
    ),
    "project_inherited_baselines.derived_profile": (
        "squadops.projects.derived_profile.DerivedProfile",
        "squadops.projects.derived_profile.PROFILE_SCHEMA",
        "squadops.projects.derived_profile.GAPS",
        "squadops.projects.derived_profile.RUNNERS",
        "squadops.projects.derived_profile.SURFACES",
    ),
    "project_initializations.manifest": (
        "squadops.stacks.scaffold.InterfaceManifest",
        "squadops.stacks.scaffold.INTERFACE_MANIFEST_VERSION",
    ),
    "project_source_syncs.document": (
        "squadops.projects.sync.SYNC_SCHEMA",
        "squadops.projects.drift.SourceDrift",
        "squadops.projects.contribution.Contribution",
    ),
    # Memory
    "memory_observations.classification": ("squadops.memory.observations.Classification",),
    "memory_observation_annotations.annotation_body": ("squadops.memory.annotation.Annotation",),
    "memory_revisions.revision_body": ("squadops.memory.lessons.PatternRevision",),
    "memory_approvals.approval_body": ("squadops.memory.lessons.Approval",),
    "memory_cycle_bindings.entry_body": ("squadops.memory.records.PinnedInstruction",),
    "memory_assessments.assessment_body": ("squadops.memory.assessment.Assessment",),
    "memory_replays.replay_body": ("squadops.memory.replay_runs.ReplayRun",),
    "memory_record_revisions.document": (
        "squadops.memory.records.Revision",
        "squadops.memory.records.SourceKind.ALL",
    ),
    "chat_exposures.sections": ("squadops.memory.context.Section",),
    # Scenarios
    "scenario_evaluations.outcomes": ("squadops.scenarios.evaluation.ScenarioOutcome",),
    "scenario_evaluations.quality": ("squadops.scenarios.quality.QualityReading",),
    "scenario_evaluations.quality_seeded": ("squadops.scenarios.quality.QualityReading",),
    "scenario_evaluations.lint": ("squadops.scenarios.quality.LintReading",),
    "scenario_evaluations.start_failure": ("squadops.scenarios.evaluation.StartFailure",),
    "scenario_evidence.details": ("squadops.scenarios.evidence.ScenarioEvidence",),
    "quality_remeasures.quality": ("squadops.scenarios.quality.QualityReading",),
    "quality_remeasures.quality_seeded": ("squadops.scenarios.quality.QualityReading",),
    "quality_remeasures.lint": ("squadops.scenarios.quality.LintReading",),
    # Remote workers
    "remote_worker_sessions.operations": ("squadops.remote_execution.workers.ServedOperation",),
    "remote_worker_sessions.declared_window": ("squadops.remote_execution.workers.WorkerWindow",),
    "remote_worker_sessions.last_gap": ("squadops.remote_execution.workers.ConnectionGap",),
    "remote_worker_sessions.refused_revision": (
        "squadops.remote_execution.workers.RefusedRevision",
    ),
    # Files
    "file:implementation_plan.yaml": ("squadops.cycles.implementation_plan.ImplementationPlan",),
    "file:interface_manifest.yaml": (
        "squadops.stacks.scaffold.InterfaceManifest",
        "squadops.stacks.scaffold.INTERFACE_MANIFEST_VERSION",
    ),
    "file:verification_contract.yaml": (
        "squadops.cycles.verification_contract.VerificationContract",
        "squadops.cycles.verification_contract.CONTRACT_VERSION",
    ),
    "file:merge_decisions.yaml": (
        "squadops.cycles.merge_decisions.MergeDecisions",
        "squadops.cycles.merge_decisions._VALID_AUTHORING_MODES",
        "squadops.cycles.merge_decisions._VALID_SOLE_AUTHOR_REASONS",
        "squadops.cycles.merge_decisions._VALID_PROPOSAL_COMPLETENESS",
        "squadops.cycles.merge_decisions._VALID_MERGE_ACTIONS",
        "squadops.cycles.merge_decisions._VALID_BRIEF_CONFLICT_SEVERITIES",
        "squadops.cycles.merge_decisions._VALID_CONFLICT_DISPOSITIONS",
    ),
    "file:plan_authoring_brief.yaml": ("squadops.cycles.plan_authoring_brief.PlanAuthoringBrief",),
    "file:proposal_failure.yaml": (
        "squadops.cycles.proposal_failure.ProposalFailure",
        "squadops.cycles.proposal_failure._VALID_FAILURE_REASONS",
    ),
    "file:skillset_content.json": ("squadops.cycles.skillset_content.SKILLSET_CONTENT_SCHEMA",),
    "file:source_verification.json": (
        "squadops.projects.verification.SourceVerification",
        "squadops.projects.verification.SOURCE_VERIFICATION_SCHEMA",
    ),
    "file:source_checkout.json": ("squadops.projects.checkout.CheckoutManifest",),
    # An entry it can't read is read again from the artifact's own metadata.
    "file:.listing.json": (
        "adapters.cycles.filesystem_artifact_vault._Listed",
        "adapters.cycles.filesystem_artifact_vault._LISTING_FORMAT",
    ),
    # The deploy service reads it from its own checkout, which a rollback doesn't move.
    "file:journal.jsonl": (
        "squadops.deploy.journal.Entry",
        "squadops.deploy.models.DeployRecord",
        "squadops.deploy.models.Authorization",
        "squadops.deploy.models.RestoreDuty",
    ),
}

REFUSES: Shapes = {
    # A Campaign's launch compares its rows whole with those it pinned, and is refused if they differ.
    "cycle_registry.skillset_record": (
        "squadops.cycles.skillset_record.SKILLSET_RECORD_SCHEMA",
        "squadops.cycles.skillset_coverage.Assignment",
        "squadops.cycles.skillset_coverage.OfferedContract",
    ),
    "cycle_failure_records.event": ("squadops.cycles.failure_attribution.FailureEvent",),
    "deploy_records.services": ("squadops.cycles.deploy_record.ServiceImage",),
    "deploy_records.models": ("squadops.cycles.deploy_record.ModelWeights",),
    "deploy_records.squad_profiles": ("squadops.cycles.deploy_record.ProfileVersion",),
    # Campaigns
    "campaigns.objective": (
        "squadops.campaigns.models.CampaignObjective",
        "squadops.campaigns.models.PrdTier.ALL",
        "squadops.campaigns.models.Attendance.ALL",
        "squadops.campaigns.models.StopWhen.ALL",
    ),
    "campaigns.policy": ("squadops.campaigns.models.CampaignPolicy",),
    "campaigns.proposal": ("squadops.campaigns.models.SubmittedProposal",),
    "campaign_launch_intents.cycle_request": ("squadops.api.cycle_schemas.CycleCreateRequest",),
    # Projects
    "project_development_configurations.document": (
        "squadops.projects.development_configuration.DevelopmentConfiguration",
        "squadops.projects.development_configuration.API_VERSION",
        "squadops.projects.development_configuration.READINESS_KINDS",
        "squadops.projects.development_configuration.ENTRY_POINT_KINDS",
        "squadops.remote_execution.place_map.PlaceStates",
        "squadops.remote_execution.place_map.STATES_SCHEMA",
        "squadops.remote_execution.place_map.STATES_SCHEMA_PINNED",
    ),
    "project_goal_set_revisions.document": (
        "squadops.projects.goal_set.GoalSet",
        "squadops.projects.goal_set.API_VERSION",
        "squadops.projects.goal_set.SURFACE_KINDS",
    ),
    "project_goal_set_revisions.change": ("squadops.projects.goal_set.Change",),
    "project_goal_set_assessments.evidence": (
        "squadops.projects.goal_set_assessments.AssessmentEvidence",
    ),
    # Memory
    "memory_snapshots.snapshot_body": ("squadops.memory.lessons.Snapshot",),
    "memory_exposures.exposure_body": ("squadops.memory.exposures.Exposure",),
    # Scenarios: a suite's digest is of its whole content.
    "scenario_suites.content": ("squadops.scenarios.models.ScenarioSuite",),
    "scenario_play_evaluations.planned": ("squadops.scenarios.held_out.PlannedPlay",),
    # Remote operations
    "remote_operations.request": ("squadops.remote_execution.models.RemoteOperationRequest",),
    "remote_operations.result": ("squadops.remote_execution.models.RemoteOperationResult",),
    "remote_operations.late_result": ("squadops.remote_execution.models.RemoteOperationResult",),
    # Files: every artifact has the first.
    "file:metadata.json": ("squadops.cycles.models.ArtifactRef",),
    "file:change_request.yaml": ("squadops.campaigns.change_request.ChangeRequest",),
    "file:place_map.json": (
        "squadops.remote_execution.place_map.PlaceMap",
        "squadops.remote_execution.place_map.SCHEMA",
    ),
}

#: Who writes each document that no class gives its keys.
NO_SHAPE: Mapping[str, str] = {
    "cycle_registry.applied_defaults": "the request profile's defaults, as its YAML has them",
    "cycle_registry.execution_overrides": "whoever asks for the cycle",
    "cycle_registry.experiment_context": "whoever asks for the cycle",
    "cycle_gate_decisions.waived_checks": "a list of check ids, from who rules on the gate",
    "pulse_verification_records.check_results": "the pulse checks' runner; nothing reads it back",
    "run_checkpoints.completed_task_ids": "a list of task ids, from the cycle's executor",
    "run_checkpoints.prior_outputs": "each task's handler, its own keys",
    "run_checkpoints.artifact_refs": "a list of artifact ids, from the cycle's executor",
    "run_checkpoints.plan_delta_refs": "a list of artifact ids, from the cycle's executor",
    "run_binding_holds.unresolved": "lists of text, from the memory context's assembly",
    "run_binding_holds.sections": "a list of section names, from the memory context's assembly",
    "box_lease_log.reasons": "a list of text, from the box lease",
    "box_deploy_hold_log.reasons": "a list of text, from the deploy's hold",
    "box_engineering_session_log.reasons": "a list of text, from the engineering session",
    "project_record_events.detail": "each operation on a Project Record, its own keys",
    "project_inherited_baselines.evidence": "the baseline's capture; nothing reads it back",
    "memory_observations.evidence": "each source the observations are projected from, its own keys",
    "scenario_play_sets.scenarios": "each scenario's id and digest, from who registers the set",
    "scenario_held_out_plays.evidence": "names to artifact ids, from the plays' evaluation",
    "remote_worker_sessions.tool_versions": "tools to versions, from the worker",
    "remote_operations.origin": "whoever asks for the operation: the ids of what it is for",
    "chat_sessions.metadata": "the chat's client",
    "chat_messages.metadata": "the chat's client",
    "runtime_activities.completion_conditions": "a list of text, from who creates the activity",
    "runtime_activities.evidence_requirements": "a list of text, from who creates the activity",
    "embodiments.capability_set": "a list of capability names, from who registers the embodiment",
    # Tables of infra/init.sql that nothing in the framework writes
    "cycle.inputs": "nothing",
    "agent_task_log.artifacts": "nothing",
    "agent_task_log.metrics": "nothing",
    "squad_mem_pool.content": "nothing",
}
