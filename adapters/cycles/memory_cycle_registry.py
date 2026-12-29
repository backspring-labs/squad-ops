"""
In-memory cycle registry adapter (SIP-0064, T1: memory-only for v0.9.3).

Stores mutable internal records, returns frozen snapshots via dataclasses.replace (T10).
"""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from squadops.cycles.checkpoint import RunCheckpoint
from squadops.cycles.cycle_end import RecordedEnd
from squadops.cycles.failure_records import FailureRecord
from squadops.cycles.gate_attribution import is_machine_decision
from squadops.cycles.lifecycle import (
    GATE_REJECTED_STATES,
    TERMINAL_STATES,
    cancelled_cycle_refusal,
    validate_run_cancel,
    validate_run_transition,
)
from squadops.cycles.models import (
    BindingHold,
    Cycle,
    CycleNotFoundError,
    CycleStatus,
    GateAlreadyDecidedError,
    GateDecision,
    IllegalStateTransitionError,
    Run,
    RunHalt,
    RunNotFoundError,
    RunStatus,
    RunTerminalError,
    ValidationError,
)
from squadops.cycles.pulse_models import PulseVerificationRecord
from squadops.cycles.run_loop_summary import RunLoopSummary
from squadops.cycles.verification_integrity import RunVerificationSummary
from squadops.memory.authoring_envelope import CapturedPrompt, captured_prompt, envelope_id
from squadops.ports.cycles.cycle_registry import CycleRegistryPort
from squadops.projects.source_context import ProjectSourceContext


class MemoryCycleRegistry(CycleRegistryPort):
    """In-memory cycle and run store for v0.9.3."""

    def __init__(self) -> None:
        # Mutable internal records
        self._cycles: dict[str, dict] = {}
        self._runs: dict[str, dict] = {}
        #: Each cancelled cycle, and who cancelled it.
        self._cancelled_cycles: dict[str, str] = {}
        self._pulse_verifications: dict[str, list[dict]] = {}
        self._verification_summaries: dict[str, RunVerificationSummary] = {}
        self._loop_summaries: dict[str, RunLoopSummary] = {}
        #: run_id -> envelope_id -> envelope (SIP-0110 §0.11).
        self._authoring_envelopes: dict[str, dict[str, dict[str, Any]]] = {}
        self._checkpoints: dict[str, list[RunCheckpoint]] = {}
        # SIP-0101 Slice 2: (run_id, checkpoint_index) pairs excluded from pruning
        # (the model stays retention-agnostic; postgres carries this as a column)
        self._retained_checkpoints: set[tuple[str, int]] = set()
        # SIP-0109 §12b: source_launch_id → cycle_id, the unique column's twin
        self._cycle_by_launch: dict[str, str] = {}
        # SIP-0109 §14: cycle_id → its failure-record sets, oldest first (append-only)
        self._failure_record_sets: dict[str, list[tuple[str, tuple[FailureRecord, ...]]]] = {}
        self._cycle_ends: dict[str, list[RecordedEnd]] = {}

    # --- Cycle CRUD ---

    async def create_cycle(self, cycle: Cycle) -> Cycle:
        self._cycles[cycle.cycle_id] = dataclasses.asdict(cycle)
        # Store the TaskFlowPolicy object for gate validation
        self._cycles[cycle.cycle_id]["_policy_obj"] = cycle.task_flow_policy
        return cycle

    async def create_cycle_for_launch(self, cycle: Cycle, launch_id: str) -> Cycle:
        if not launch_id or not cycle.campaign_id:
            raise ValidationError(
                f"Cycle {cycle.cycle_id}: a launch needs its launch id and the cycle's campaign_id"
            )
        existing = self._cycle_by_launch.get(launch_id)
        if existing is not None:
            return self._to_cycle(self._cycles[existing])
        if cycle.cycle_id in self._cycles:
            raise ValidationError(f"Cycle already exists: {cycle.cycle_id}")
        # Nothing is awaited between the check and the writes: the memory form of the unique
        # source_launch_id, so two launchers on one intent cannot both pass the check.
        self._cycle_by_launch[launch_id] = cycle.cycle_id
        self._cycles[cycle.cycle_id] = dataclasses.asdict(cycle)
        self._cycles[cycle.cycle_id]["_policy_obj"] = cycle.task_flow_policy
        return cycle

    async def get_cycle(self, cycle_id: str) -> Cycle:
        if cycle_id not in self._cycles:
            raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
        return self._to_cycle(self._cycles[cycle_id])

    async def list_cycles(
        self,
        project_id: str,
        *,
        status: CycleStatus | None = None,
        limit: int = 50,
        offset: int = 0,
        created_before: datetime | None = None,
    ) -> list[Cycle]:
        from squadops.cycles.lifecycle import cycle_reading

        results = []
        for data in self._cycles.values():
            if data["project_id"] != project_id:
                continue
            cycle = self._to_cycle(data)
            if created_before is not None and cycle.created_at >= created_before:
                continue
            if status is not None:
                runs = [
                    self._to_run(r) for r in self._runs.values() if r["cycle_id"] == cycle.cycle_id
                ]
                # #3224: the reading the cycle's own row has, so a filter never returns a cycle
                # whose row reads another status.
                ends = self._cycle_ends.get(cycle.cycle_id)
                if cycle_reading(cycle, runs, ends[-1] if ends else None).status != status:
                    continue
            results.append(cycle)
        # Port ordering contract: newest first, so `limit` pages the most recent
        # cycles — matching the postgres adapter's ORDER BY created_at DESC
        # (#684: the inert-detection history walk depends on which window a
        # bounded read returns).
        results.sort(key=lambda c: c.created_at, reverse=True)
        return results[offset : offset + limit]

    async def cancel_cycle(self, cycle_id: str, *, by: str) -> None:
        if cycle_id not in self._cycles:
            raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
        self._cancelled_cycles.setdefault(cycle_id, by)

    # --- Run CRUD ---

    async def create_run(self, run: Run) -> Run:
        if run.cycle_id in self._cancelled_cycles:
            raise IllegalStateTransitionError(
                f"Cannot create run on cancelled cycle: {run.cycle_id}"
            )
        self._runs[run.run_id] = dataclasses.asdict(run)
        return run

    async def get_run(self, run_id: str) -> Run:
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        return self._to_run(self._runs[run_id])

    async def list_runs(
        self,
        cycle_id: str,
        *,
        workload_type: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Run]:
        results = [
            self._to_run(data) for data in self._runs.values() if data["cycle_id"] == cycle_id
        ]
        if workload_type is not None:
            results = [r for r in results if r.workload_type == workload_type]
        return results[offset:] if limit is None else results[offset : offset + limit]

    async def list_runs_for_cycles(
        self, cycle_ids: Sequence[str], *, limit_per_cycle: int = 50
    ) -> dict[str, list[Run]]:
        return {
            cycle_id: await self.list_runs(cycle_id, limit=limit_per_cycle)
            for cycle_id in cycle_ids
        }

    async def runs_in_status(
        self, statuses: Sequence[RunStatus]
    ) -> tuple[tuple[str, str | None], ...]:
        wanted = {s.value for s in statuses}
        return tuple(
            (run["run_id"], cycle.get("campaign_id"))
            for cycle in sorted(self._cycles.values(), key=lambda c: c["created_at"])
            for run in self._runs.values()
            if run["cycle_id"] == cycle["cycle_id"] and run["status"] in wanted
        )

    async def update_run_status(
        self, run_id: str, status: RunStatus, *, failure_reason: str | None = None
    ) -> Run:
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        data = self._runs[run_id]
        validate_run_transition(RunStatus(data["status"]), status)
        data["status"] = status.value
        # #427: reason rides the terminal transition; never null out a recorded one.
        if status in TERMINAL_STATES and failure_reason is not None:
            data["failure_reason"] = failure_reason
        return self._to_run(data)

    async def cancel_run(self, run_id: str, *, failure_reason: str | None = None) -> None:
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        data = self._runs[run_id]
        validate_run_cancel(RunStatus(data["status"]))
        data["status"] = RunStatus.CANCELLED.value
        if failure_reason is not None:
            data["failure_reason"] = failure_reason

    async def supersede_run(self, run_id: str) -> None:
        await self.update_run_status(run_id, RunStatus.CANCELLED)

    async def park_run(self, run_id: str, reason: str) -> bool:
        decided = (await self.get_run(run_id)).gate_decisions
        if any(not is_machine_decision(decision.decided_by) for decision in decided):
            return False
        await self.update_run_status(run_id, RunStatus.CANCELLED, failure_reason=reason)
        return True

    async def append_artifact_refs(self, run_id: str, artifact_ids: tuple[str, ...]) -> Run:
        """Append artifact refs to a run, de-duplicating."""
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        data = self._runs[run_id]
        existing = list(data.get("artifact_refs", []))
        existing_set = set(existing)
        for aid in artifact_ids:
            if aid not in existing_set:
                existing.append(aid)
                existing_set.add(aid)
        data["artifact_refs"] = existing
        return self._to_run(data)

    async def record_binding_hold(self, run_id: str, hold: BindingHold) -> None:
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        data = self._runs[run_id]
        holds = list(data.get("binding_holds", ()))
        if all(h["hold_id"] != hold.hold_id for h in holds):
            data["binding_holds"] = [*holds, dataclasses.asdict(hold)]

    async def release_binding_hold(
        self, run_id: str, hold_id: str, *, released_at: datetime, cause: str
    ) -> bool:
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        for hold in self._runs[run_id].get("binding_holds", []):
            if hold["hold_id"] == hold_id and hold["released_at"] is None:
                hold["released_at"], hold["cause"] = released_at, cause
                return True
        return False

    async def record_run_halt(self, run_id: str, halt: RunHalt) -> bool:
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        data = self._runs[run_id]
        if data.get("halt") is not None:
            return False
        data["halt"] = dataclasses.asdict(halt)
        return True

    async def record_restart(self, run_id: str, restart_run_id: str) -> bool:
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        halt = self._runs[run_id].get("halt")
        if halt is None or halt["restart_run_id"] is not None:
            return False
        halt["restart_run_id"] = restart_run_id
        return True

    async def record_gate_decision(self, run_id: str, decision: GateDecision) -> Run:
        """Record a gate decision (T11: single enforcement point)."""
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")

        run_data = self._runs[run_id]
        cycle_id = run_data["cycle_id"]

        # Check terminal state
        current_status = RunStatus(run_data["status"])
        if current_status in GATE_REJECTED_STATES:
            raise RunTerminalError(
                f"Cannot record gate decision on gate-rejected run (status={current_status.value})"
            )

        # Check gate_name exists in policy
        if cycle_id not in self._cycles:
            raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
        if cycle_id in self._cancelled_cycles:
            raise RunTerminalError(cancelled_cycle_refusal(cycle_id))
        policy = self._cycles[cycle_id]["_policy_obj"]
        gate_names = {g.name for g in policy.gates}
        if decision.gate_name not in gate_names:
            raise ValidationError(f"Gate {decision.gate_name!r} not found in TaskFlowPolicy")

        # Check existing decisions
        existing = list(run_data.get("gate_decisions", ()))
        for existing_dec in existing:
            if existing_dec["gate_name"] == decision.gate_name:
                if existing_dec["decision"] == decision.decision:
                    # Idempotent — same decision is a no-op
                    return self._to_run(run_data)
                else:
                    raise GateAlreadyDecidedError(
                        f"Gate {decision.gate_name!r} already decided as "
                        f"{existing_dec['decision']!r}"
                    )

        # Record the decision
        existing.append(dataclasses.asdict(decision))
        run_data["gate_decisions"] = existing
        return self._to_run(run_data)

    # --- Pulse Verification (SIP-0070) ---

    async def record_pulse_verification(self, run_id: str, record: PulseVerificationRecord) -> Run:
        """Persist a pulse verification record."""
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        data = self._runs[run_id]
        current_status = RunStatus(data["status"])
        if current_status in TERMINAL_STATES:
            raise RunTerminalError(
                f"Cannot record pulse verification on terminal run (status={current_status.value})"
            )
        # Serialize and store
        rec = {
            "suite_id": record.suite_id,
            "boundary_id": record.boundary_id,
            "cadence_interval_id": record.cadence_interval_id,
            "run_id": record.run_id,
            "suite_outcome": record.suite_outcome.value,
            "check_results": list(record.check_results),
            "repair_attempt_number": record.repair_attempt_number,
            "recorded_at": record.recorded_at.isoformat(),
            "repair_task_refs": list(record.repair_task_refs),
            "notes": record.notes,
        }
        self._pulse_verifications.setdefault(run_id, []).append(rec)
        return self._to_run(data)

    # --- Verification Summary (SIP-0096 Phase 3) ---

    async def record_run_verification_summary(
        self, run_id: str, summary: RunVerificationSummary
    ) -> None:
        """Store a run's verification roll-up (upsert; terminal-OK, unlike pulse).

        The summary is frozen, so the object is kept as-is; a re-finalize overwrites.
        """
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        self._verification_summaries[run_id] = summary

    async def get_run_verification_summary(self, run_id: str) -> RunVerificationSummary | None:
        """One run's persisted verification roll-up, or None (#682)."""
        return self._verification_summaries.get(run_id)

    async def record_run_loop_summary(self, run_id: str, summary: RunLoopSummary) -> None:
        """Store a run's loop facts (SIP-0108 §4.1; upsert, terminal-OK)."""
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        self._loop_summaries[run_id] = summary

    async def get_run_loop_summary(self, run_id: str) -> RunLoopSummary | None:
        return self._loop_summaries.get(run_id)

    async def record_authoring_envelope(self, run_id: str, envelope: dict[str, Any]) -> bool:
        """Store one authoring seam's replay envelope (SIP-0110 §0.11; idempotent)."""
        if run_id not in self._runs:
            raise RunNotFoundError(f"Run not found: {run_id}")
        recorded = self._authoring_envelopes.setdefault(run_id, {})
        key = envelope_id(envelope)
        if key in recorded:
            return False
        recorded[key] = copy.deepcopy(envelope)
        return True

    async def list_authoring_envelopes(self, run_id: str) -> list[dict[str, Any]]:
        recorded = self._authoring_envelopes.get(run_id, {})
        return sorted((copy.deepcopy(e) for e in recorded.values()), key=lambda e: e["captured_at"])

    async def get_authoring_envelopes(self, envelope_ids: Sequence[str]) -> list[dict[str, Any]]:
        wanted = set(envelope_ids)
        found = [
            (key, copy.deepcopy(envelope))
            for recorded in self._authoring_envelopes.values()
            for key, envelope in recorded.items()
            if key in wanted
        ]
        return [e for _key, e in sorted(found, key=lambda pair: (pair[1]["captured_at"], pair[0]))]

    async def list_cycle_prompts(
        self, cycle_id: str, *, limit: int, offset: int
    ) -> list[CapturedPrompt]:
        prompts = [
            captured_prompt(run_id, envelope)
            for run_id, recorded in self._authoring_envelopes.items()
            if self._runs[run_id]["cycle_id"] == cycle_id
            for envelope in recorded.values()
        ]
        prompts.sort(key=lambda p: p.prompt_id)
        prompts.sort(key=lambda p: p.captured_at, reverse=True)
        return prompts[offset : offset + limit]

    async def get_cycle_prompt(
        self, cycle_id: str, prompt_id: str
    ) -> tuple[str, dict[str, Any]] | None:
        for run_id, recorded in self._authoring_envelopes.items():
            if self._runs[run_id]["cycle_id"] == cycle_id and prompt_id in recorded:
                return run_id, copy.deepcopy(recorded[prompt_id])
        return None

    async def record_failure_records(
        self, cycle_id: str, last_run_id: str, records: tuple[FailureRecord, ...]
    ) -> int:
        if cycle_id not in self._cycles:
            raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
        sets = self._failure_record_sets.setdefault(cycle_id, [])
        sets.append((last_run_id, tuple(records)))
        return len(sets)

    async def get_failure_records(self, cycle_id: str) -> tuple[FailureRecord, ...] | None:
        sets = self._failure_record_sets.get(cycle_id)
        return sets[-1][1] if sets else None

    async def record_cycle_end(self, end: RecordedEnd) -> int:
        if end.cycle_id not in self._cycles:
            raise CycleNotFoundError(f"Cycle not found: {end.cycle_id}")
        ends = self._cycle_ends.setdefault(end.cycle_id, [])
        ends.append(end)
        return len(ends)

    async def get_cycle_end(self, cycle_id: str) -> RecordedEnd | None:
        ends = self._cycle_ends.get(cycle_id)
        return ends[-1] if ends else None

    async def get_cycle_ends(self, cycle_ids: Sequence[str]) -> dict[str, RecordedEnd]:
        return {c: self._cycle_ends[c][-1] for c in cycle_ids if self._cycle_ends.get(c)}

    async def list_run_verification_summaries(self, cycle_id: str) -> list[RunVerificationSummary]:
        """Return a cycle's persisted per-run verification summaries, by run_number."""
        runs = sorted(
            (r for r in self._runs.values() if r["cycle_id"] == cycle_id),
            key=lambda r: r["run_number"],
        )
        return [
            self._verification_summaries[r["run_id"]]
            for r in runs
            if r["run_id"] in self._verification_summaries
        ]

    # --- Internal helpers ---

    def _to_cycle(self, data: dict) -> Cycle:
        """Convert internal dict to frozen Cycle."""
        from squadops.cycles.models import Gate, TaskFlowPolicy

        d = {k: v for k, v in data.items() if not k.startswith("_")}
        # Reconstruct nested frozen dataclasses
        tfp = d["task_flow_policy"]
        if isinstance(tfp, dict):
            gates = tuple(
                Gate(
                    name=g["name"],
                    description=g["description"],
                    after_task_types=tuple(g["after_task_types"]),
                )
                for g in tfp.get("gates", ())
            )
            d["task_flow_policy"] = TaskFlowPolicy(mode=tfp["mode"], gates=gates)
        d["expected_artifact_types"] = tuple(d.get("expected_artifact_types", ()))
        # Contract 1's pin, read back as the Postgres registry reads it: a stored dict would
        # leave every reader of ``source_context.pinned_commit`` an AttributeError.
        if isinstance(d.get("source_context"), dict):
            d["source_context"] = ProjectSourceContext(**d["source_context"])
        d["cancelled"] = data["cycle_id"] in self._cancelled_cycles
        d["cancelled_by"] = self._cancelled_cycles.get(data["cycle_id"])
        return Cycle(**d)

    def _to_run(self, data: dict) -> Run:
        """Convert internal dict to frozen Run."""
        d = dict(data)
        # Reconstruct gate decisions as tuples
        gds = d.get("gate_decisions", [])
        d["gate_decisions"] = tuple(
            GateDecision(
                gate_name=g["gate_name"],
                decision=g["decision"],
                decided_by=g["decided_by"],
                decided_at=g["decided_at"],
                notes=g.get("notes"),
            )
            for g in gds
        )
        d["artifact_refs"] = tuple(d.get("artifact_refs", ()))
        d["binding_holds"] = tuple(
            BindingHold(
                **{
                    **h,
                    "unresolved": tuple(tuple(u) for u in h["unresolved"]),
                    "sections": tuple(h["sections"]),
                }
            )
            for h in d.get("binding_holds", ())
        )
        d["halt"] = RunHalt(**d["halt"]) if d.get("halt") else None
        return Run(**d)

    # --- Checkpoint (SIP-0079) ---

    async def save_checkpoint(
        self, checkpoint: RunCheckpoint, max_keep: int = 5, retain: bool = False
    ) -> None:
        """Persist a run checkpoint, pruning older checkpoints beyond max_keep."""
        run_id = checkpoint.run_id
        if run_id not in self._checkpoints:
            self._checkpoints[run_id] = []
        self._checkpoints[run_id].append(checkpoint)
        if retain:
            self._retained_checkpoints.add((run_id, checkpoint.checkpoint_index))
        # Prune, postgres-parity (SIP-0101 Slice 2): the survival window is the
        # latest max_keep of ALL rows; retained boundary checkpoints are never
        # pruned even when they fall outside it.
        rows = self._checkpoints[run_id]
        if len(rows) > max_keep:
            window = {c.checkpoint_index for c in rows[-max_keep:]}
            self._checkpoints[run_id] = [
                c
                for c in rows
                if c.checkpoint_index in window
                or (run_id, c.checkpoint_index) in self._retained_checkpoints
            ]

    async def get_latest_checkpoint(self, run_id: str) -> RunCheckpoint | None:
        """Return the latest checkpoint for a run, or None."""
        checkpoints = self._checkpoints.get(run_id, [])
        return checkpoints[-1] if checkpoints else None

    async def list_checkpoints(self, run_id: str) -> list[RunCheckpoint]:
        """Return all checkpoints for a run, ordered by checkpoint_index ascending."""
        return list(self._checkpoints.get(run_id, []))
