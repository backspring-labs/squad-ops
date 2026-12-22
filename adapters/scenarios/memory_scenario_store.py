"""The scenario store in memory, for tests and a memory-backed deploy (SIP-0113 §4.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from squadops.ports.scenarios import ScenarioStorePort
from squadops.scenarios.evaluation import EvaluationRecord, QualityRemeasure
from squadops.scenarios.evidence import ScenarioEvidence
from squadops.scenarios.held_out import HeldOutPlay, PlayEvaluation, refuse_a_stale_admission
from squadops.scenarios.models import CampaignSuitePin, SuiteRecord
from squadops.scenarios.play_sets import PlayApproval, PlaySetRecord, evaluation_running


class MemoryScenarioStore(ScenarioStorePort):
    def __init__(self) -> None:
        self._suites: dict[str, SuiteRecord] = {}
        self._pins: dict[str, CampaignSuitePin] = {}
        self._evaluations: dict[str, EvaluationRecord] = {}
        self._remeasures: dict[tuple[str, str, int], QualityRemeasure] = {}
        self._evidence: dict[tuple[str, str], ScenarioEvidence] = {}
        self._play_sets: dict[str, PlaySetRecord] = {}
        self._play_approvals: dict[str, PlayApproval] = {}
        self._play_evaluations: dict[str, PlayEvaluation] = {}
        self._held_out_evidence: dict[tuple[str, str], dict[str, Any]] = {}

    async def save_suite(self, record: SuiteRecord) -> None:
        self._suites[record.digest] = record

    async def get_suite(self, digest: str) -> SuiteRecord | None:
        return self._suites.get(digest)

    async def list_suites(self) -> list[SuiteRecord]:
        return sorted(self._suites.values(), key=lambda r: r.drafted_at, reverse=True)

    async def save_pin(self, pin: CampaignSuitePin) -> None:
        if pin.campaign_id in self._pins:
            raise ValueError(f"campaign {pin.campaign_id} is already pinned")
        self._pins[pin.campaign_id] = pin

    async def get_pin(self, campaign_id: str) -> CampaignSuitePin | None:
        return self._pins.get(campaign_id)

    async def save_evaluation(self, record: EvaluationRecord) -> None:
        if record.suite_digest not in self._suites:
            raise ValueError(
                f"no suite {record.suite_digest} for evaluation {record.evaluation_id}"
            )
        if record.evaluation_id in self._evaluations:
            raise ValueError(f"evaluation {record.evaluation_id} is already written")
        self._evaluations[record.evaluation_id] = record

    async def get_evaluation(self, evaluation_id: str) -> EvaluationRecord | None:
        return self._evaluations.get(evaluation_id)

    async def evaluations_for_cycle(self, cycle_id: str) -> list[EvaluationRecord]:
        found = [r for r in self._evaluations.values() if r.cycle_id == cycle_id]
        return sorted(found, key=lambda r: r.evaluated_at)

    async def evaluations_for_calibration_record(self, record_id: str) -> list[EvaluationRecord]:
        found = [r for r in self._evaluations.values() if r.calibration_record_id == record_id]
        return sorted(found, key=lambda r: r.evaluated_at)

    async def save_remeasure(self, remeasure: QualityRemeasure) -> None:
        if remeasure.evaluation_id not in self._evaluations:
            raise ValueError(f"no evaluation {remeasure.evaluation_id} to re-measure")
        key = (remeasure.evaluation_id, remeasure.provenance, remeasure.round)
        if key in self._remeasures:
            raise ValueError(f"re-measure {key} is already written")
        self._remeasures[key] = remeasure

    async def remeasures_for_cycle(self, cycle_id: str) -> list[QualityRemeasure]:
        found = [r for r in self._remeasures.values() if r.cycle_id == cycle_id]
        return sorted(found, key=lambda r: (r.provenance, r.round))

    async def save_evidence(self, evaluation_id: str, evidence: Sequence[ScenarioEvidence]) -> None:
        if evaluation_id not in self._evaluations:
            raise ValueError(f"no evaluation {evaluation_id} to keep evidence for")
        for item in evidence:
            self._evidence.setdefault((evaluation_id, item.scenario_id), item)

    async def evidence_for(self, evaluation_id: str) -> list[ScenarioEvidence]:
        return [e for (eid, _), e in sorted(self._evidence.items()) if eid == evaluation_id]

    async def purge_evidence(self, before: datetime) -> int:
        gone = [k for k in self._evidence if self._evaluations[k[0]].evaluated_at < before]
        for key in gone:
            del self._evidence[key]
        plays = [
            k for k in self._held_out_evidence if self._play_evaluations[k[0]].requested_at < before
        ]
        for play in plays:
            del self._held_out_evidence[play]
        return len(gone) + len(plays)

    async def save_play_set(self, record: PlaySetRecord) -> PlaySetRecord:
        return self._play_sets.setdefault(record.play_set.digest, record)

    async def get_play_set(self, digest: str) -> PlaySetRecord | None:
        return self._play_sets.get(digest)

    async def list_play_sets(self, project_id: str | None = None) -> list[PlaySetRecord]:
        held = [
            r
            for r in self._play_sets.values()
            if project_id is None or r.play_set.project_id == project_id
        ]
        return sorted(held, key=lambda r: r.registered_at, reverse=True)

    async def save_play_approval(self, approval: PlayApproval) -> PlayApproval:
        if approval.set_digest not in self._play_sets:
            raise ValueError(f"no play set {approval.set_digest} to approve")
        if approval.campaign_id not in self._play_approvals and self._running(approval.project_id):
            raise evaluation_running(approval.project_id)
        return self._play_approvals.setdefault(approval.campaign_id, approval)

    async def get_play_approval(self, campaign_id: str) -> PlayApproval | None:
        return self._play_approvals.get(campaign_id)

    async def play_approvals(self, project_id: str) -> list[PlayApproval]:
        held = [a for a in self._play_approvals.values() if a.project_id == project_id]
        return sorted(held, key=lambda a: a.approved_at)

    async def save_exercise_ruling(
        self, campaign_id: str, *, ruled_by: str, ruled_at: datetime
    ) -> PlayApproval:
        held = self._play_approvals.get(campaign_id)
        if held is None:
            raise ValueError(f"campaign {campaign_id} has no approved play set")
        if held.protected:
            held = replace(held, ruled_by=ruled_by, ruled_at=ruled_at)
            self._play_approvals[campaign_id] = held
        return held

    def _running(self, project_id: str) -> bool:
        return any(e.running for e in self._of_project(project_id))

    def _of_project(self, project_id: str | None) -> list[PlayEvaluation]:
        held = self._play_evaluations.values()
        return [e for e in held if project_id is None or e.project_id == project_id]

    async def begin_play_evaluation(self, evaluation: PlayEvaluation, *, counted: int) -> None:
        refuse_a_stale_admission(
            evaluation,
            counted=counted,
            held=len(self._of_project(evaluation.project_id)),
            running=self._running(evaluation.project_id),
            approvals=await self.play_approvals(evaluation.project_id),
        )
        self._play_evaluations[evaluation.evaluation_id] = evaluation

    async def save_held_out_play(
        self, evaluation_id: str, play: HeldOutPlay, evidence: Mapping[str, Any] | None
    ) -> None:
        held = self._play_evaluations[evaluation_id]
        if play.scenario_id in {p.scenario_id for p in held.plays}:
            return
        self._play_evaluations[evaluation_id] = replace(held, plays=(*held.plays, play))
        if evidence is not None:
            self._held_out_evidence[(evaluation_id, play.scenario_id)] = dict(evidence)

    async def end_play_evaluation(self, evaluation_id: str, ended_at: datetime) -> None:
        held = self._play_evaluations[evaluation_id]
        if held.running:
            self._play_evaluations[evaluation_id] = replace(held, ended_at=ended_at)

    async def get_play_evaluation(self, evaluation_id: str) -> PlayEvaluation | None:
        return self._play_evaluations.get(evaluation_id)

    async def play_evaluations(self, project_id: str | None = None) -> list[PlayEvaluation]:
        return sorted(self._of_project(project_id), key=lambda e: e.requested_at)

    async def held_out_evidence(self, evaluation_id: str) -> dict[str, dict[str, Any]]:
        held = self._held_out_evidence.items()
        return {scenario: e for (of, scenario), e in sorted(held) if of == evaluation_id}
