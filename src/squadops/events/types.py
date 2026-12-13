"""Canonical event type constants for the cycle lifecycle event taxonomy.

33 event types across 10 entity types (cycle, run, gate, task, pulse, artifact, checkpoint, correction,
workload, campaign).
Follows the WorkloadType / ArtifactType constants-class pattern (not enum).
"""

from __future__ import annotations


class EventType:
    """Canonical lifecycle event type constants.

    Format: ``{entity}.{transition}``
    """

    # --- Cycle (2) ---
    CYCLE_CREATED = "cycle.created"
    CYCLE_CANCELLED = "cycle.cancelled"

    # --- Run (7) ---
    RUN_CREATED = "run.created"
    RUN_STARTED = "run.started"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"
    RUN_CANCELLED = "run.cancelled"
    RUN_PAUSED = "run.paused"
    RUN_RESUMED = "run.resumed"

    # --- Gate (1) ---
    GATE_DECIDED = "gate.decided"

    # --- Task (4) ---
    TASK_DISPATCHED = "task.dispatched"
    TASK_SUCCEEDED = "task.succeeded"
    TASK_FAILED = "task.failed"
    #: SIP-0077 §24a (#3000): the agent's reply left the task's verdict to the product's own
    #: runner. The attempt, on the record; the task's ending follows it, as succeeded or failed.
    TASK_HANDED_OFF = "task.handed_off"

    # --- Pulse (5) ---
    PULSE_BOUNDARY_REACHED = "pulse.boundary_reached"
    PULSE_SUITE_EVALUATED = "pulse.suite_evaluated"
    PULSE_BOUNDARY_DECIDED = "pulse.boundary_decided"
    PULSE_REPAIR_STARTED = "pulse.repair_started"
    PULSE_REPAIR_EXHAUSTED = "pulse.repair_exhausted"

    # --- Artifact (3) ---
    ARTIFACT_STORED = "artifact.stored"
    ARTIFACT_PROMOTED = "artifact.promoted"
    # SIP-0100 3.3: a producer's emission was evaluated against scaffold write-ownership
    # (frozen restored / unauthorized dropped / integrity fault). Payload = ScaffoldIntegrityEvidence.
    ARTIFACT_OWNERSHIP_ENFORCED = "artifact.ownership_enforced"
    # pf-31 Fix D: a repair-path Python emission failed ast.parse and was discarded
    # (truncation guard) — the prior stored version stays current.
    ARTIFACT_EMISSION_REJECTED = "artifact.emission_rejected"

    # --- Checkpoint (2) — SIP-0079 ---
    CHECKPOINT_CREATED = "checkpoint.created"
    CHECKPOINT_RESTORED = "checkpoint.restored"

    # --- Correction (3) — SIP-0079 ---
    CORRECTION_INITIATED = "correction.initiated"
    CORRECTION_DECIDED = "correction.decided"
    CORRECTION_COMPLETED = "correction.completed"

    # --- Workload (4) — SIP-0083 ---
    WORKLOAD_COMPLETED = "workload.completed"
    WORKLOAD_GATE_AWAITING = "workload.gate_awaiting"
    WORKLOAD_ADVANCED = "workload.advanced"
    #: #950 (SIP-0093 PR 93.4): the plan gate read how the framing's plan was authored, from its
    #: merge decisions, when it stored the review packet. The authoring metrics' one source.
    WORKLOAD_PLAN_AUTHORED = "workload.plan_authored"

    # --- Campaign (1) --- SIP-0109 §13: one per applied control-log row, a projection of it.
    # The API's reads of the control log are authoritative after a missed event.
    CAMPAIGN_TRANSITIONED = "campaign.transitioned"

    @classmethod
    def all(cls) -> tuple[str, ...]:
        """Return all event type constants."""
        return tuple(
            v
            for k, v in vars(cls).items()
            if not k.startswith("_") and k == k.upper() and isinstance(v, str)
        )
