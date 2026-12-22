"""The scenario store in Postgres (SIP-0113 §4.1; #2413), over the runtime's one pool (#577).

Migration 1900 creates its tables; 1980 lets an evaluation name a calibration record in place of a
cycle (SIP-0113 §10l); 1990 keeps why an evaluation's start failed (§10ae, #2793); 1991 holds the
held-out play sets, by digest, and their approvals (§10ai, #3535); 1992 the held-out evaluations
and their plays (§10ak). A suite's
content is stored as its document, and its digest
is recomputed on every read: JSONB orders keys its own way, so the digest is the content's
canonical hash, never the stored text's. A row whose content no longer hashes to its key is
refused rather than served.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from typing import Any

import asyncpg

from squadops.ports.scenarios import ScenarioStorePort
from squadops.scenarios.evaluation import (
    EvaluationRecord,
    QualityRemeasure,
    ScenarioOutcome,
    StartFailure,
)
from squadops.scenarios.evidence import ScenarioEvidence
from squadops.scenarios.held_out import (
    EvaluationKind,
    HeldOutPlay,
    NotRun,
    PlannedPlay,
    PlayEvaluation,
    PlayOutcome,
    refuse_a_stale_admission,
)
from squadops.scenarios.models import (
    CampaignSuitePin,
    SuiteRecord,
    SuiteState,
    parse_suite,
)
from squadops.scenarios.play_sets import (
    PlayAllowance,
    PlayApproval,
    PlaySet,
    PlaySetRecord,
    evaluation_running,
)
from squadops.scenarios.quality import LintReading, QualityReading

_SUITE_COLUMNS = "digest, content, state, drafted_by, drafted_at, approved_by, approved_at"
_EVALUATION_COLUMNS = (
    "evaluation_id, project_id, campaign_id, cycle_id, evaluated_tree_identity, "
    "previous_accepted_tree_identity, suite_digest, outcomes, evaluated_at, quality, lint, "
    "quality_seeded, calibration_record_id, start_failure"
)

_REMEASURE_COLUMNS = (
    "remeasure_id, evaluation_id, project_id, campaign_id, cycle_id, evaluated_tree_identity, "
    "previous_accepted_tree_identity, provenance, round, measured_at, quality, lint, quality_seeded"
)

_PLAY_SET_COLUMNS = "digest, project_id, scenarios, registered_by, registered_at"
_PLAY_APPROVAL_COLUMNS = (
    "campaign_id, set_digest, project_id, exercise, per_increment, repeats, machine_plays, "
    "approved_by, approved_at, ruled_by, ruled_at"
)
_PLAY_EVALUATION_COLUMNS = (
    "evaluation_id, project_id, kind, set_digest, commit, tree_identity, planned, requested_by, "
    "requested_at, campaign_id, increment_id, retry_of, reason, ended_at"
)


class PostgresScenarioStore(ScenarioStorePort):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def save_suite(self, record: SuiteRecord) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"INSERT INTO scenario_suites ({_SUITE_COLUMNS}) VALUES ($1,$2,$3,$4,$5,$6,$7) "
                "ON CONFLICT (digest) DO UPDATE SET state = EXCLUDED.state, "
                "approved_by = EXCLUDED.approved_by, approved_at = EXCLUDED.approved_at",
                record.digest,
                record.suite.content(),
                record.state.value,
                record.drafted_by,
                record.drafted_at,
                record.approved_by,
                record.approved_at,
            )

    async def get_suite(self, digest: str) -> SuiteRecord | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_SUITE_COLUMNS} FROM scenario_suites WHERE digest = $1", digest
            )
        return _row_to_record(row) if row else None

    async def list_suites(self) -> list[SuiteRecord]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_SUITE_COLUMNS} FROM scenario_suites ORDER BY drafted_at DESC"
            )
        return [_row_to_record(r) for r in rows]

    async def save_pin(self, pin: CampaignSuitePin) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO campaign_scenario_suites (campaign_id, suite_digest, pinned_by, "
                "pinned_at) VALUES ($1,$2,$3,$4)",
                pin.campaign_id,
                pin.suite_digest,
                pin.pinned_by,
                pin.pinned_at,
            )

    async def get_pin(self, campaign_id: str) -> CampaignSuitePin | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT campaign_id, suite_digest, pinned_by, pinned_at "
                "FROM campaign_scenario_suites WHERE campaign_id = $1",
                campaign_id,
            )
        return CampaignSuitePin(**dict(row)) if row else None

    async def save_evaluation(self, record: EvaluationRecord) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"INSERT INTO scenario_evaluations ({_EVALUATION_COLUMNS}) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)",
                record.evaluation_id,
                record.project_id,
                record.campaign_id,
                record.cycle_id,
                record.evaluated_tree_identity,
                record.previous_accepted_tree_identity,
                record.suite_digest,
                [o.as_dict() for o in record.outcomes],
                record.evaluated_at,
                record.quality.as_dict() if record.quality is not None else None,
                record.lint.as_dict() if record.lint is not None else None,
                record.quality_seeded.as_dict() if record.quality_seeded is not None else None,
                record.calibration_record_id,
                record.start_failure.as_dict() if record.start_failure is not None else None,
            )

    async def get_evaluation(self, evaluation_id: str) -> EvaluationRecord | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_EVALUATION_COLUMNS} FROM scenario_evaluations WHERE evaluation_id = $1",
                evaluation_id,
            )
        return _row_to_evaluation(row) if row else None

    async def evaluations_for_cycle(self, cycle_id: str) -> list[EvaluationRecord]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_EVALUATION_COLUMNS} FROM scenario_evaluations WHERE cycle_id = $1 "
                "ORDER BY evaluated_at",
                cycle_id,
            )
        return [_row_to_evaluation(r) for r in rows]

    async def evaluations_for_calibration_record(self, record_id: str) -> list[EvaluationRecord]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_EVALUATION_COLUMNS} FROM scenario_evaluations "
                "WHERE calibration_record_id = $1 ORDER BY evaluated_at",
                record_id,
            )
        return [_row_to_evaluation(r) for r in rows]

    async def save_remeasure(self, remeasure: QualityRemeasure) -> None:
        def reading(r):
            return r.as_dict() if r is not None else None

        async with self._pool.acquire() as conn:
            await conn.execute(
                f"INSERT INTO quality_remeasures ({_REMEASURE_COLUMNS}) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)",
                remeasure.remeasure_id,
                remeasure.evaluation_id,
                remeasure.project_id,
                remeasure.campaign_id,
                remeasure.cycle_id,
                remeasure.evaluated_tree_identity,
                remeasure.previous_accepted_tree_identity,
                remeasure.provenance,
                remeasure.round,
                remeasure.measured_at,
                reading(remeasure.quality),
                reading(remeasure.lint),
                reading(remeasure.quality_seeded),
            )

    async def remeasures_for_cycle(self, cycle_id: str) -> list[QualityRemeasure]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_REMEASURE_COLUMNS} FROM quality_remeasures WHERE cycle_id = $1 "
                "ORDER BY provenance, round",
                cycle_id,
            )
        return [_row_to_remeasure(row) for row in rows]

    async def save_evidence(self, evaluation_id: str, evidence: Sequence[ScenarioEvidence]) -> None:
        # §10p ruling 8: once per scenario, so a retry of the same evaluation keeps the first.
        async with self._pool.acquire() as conn:
            for item in evidence:
                await conn.execute(
                    "INSERT INTO scenario_evidence (evaluation_id, scenario_id, step, screenshot, "
                    "details, sha256, size) VALUES ($1,$2,$3,$4,$5,$6,$7) "
                    "ON CONFLICT (evaluation_id, scenario_id) DO NOTHING",
                    evaluation_id,
                    item.scenario_id,
                    item.step,
                    item.screenshot,
                    item.details(),
                    item.sha256,
                    item.size,
                )

    async def evidence_for(self, evaluation_id: str) -> list[ScenarioEvidence]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT scenario_id, step, screenshot, details FROM scenario_evidence "
                "WHERE evaluation_id = $1 ORDER BY scenario_id",
                evaluation_id,
            )
        return [_row_to_evidence(row) for row in rows]

    async def purge_evidence(self, before: datetime) -> int:
        async with self._pool.acquire() as conn:
            status = await conn.execute(
                "DELETE FROM scenario_evidence e USING scenario_evaluations v "
                "WHERE e.evaluation_id = v.evaluation_id AND v.evaluated_at < $1",
                before,
            )
            plays = await conn.execute(
                "UPDATE scenario_held_out_plays p SET evidence = NULL "
                "FROM scenario_play_evaluations v WHERE p.evaluation_id = v.evaluation_id "
                "AND p.evidence IS NOT NULL AND v.requested_at < $1",
                before,
            )
        return int(status.split()[-1]) + int(plays.split()[-1])

    async def save_play_set(self, record: PlaySetRecord) -> PlaySetRecord:
        held = record.play_set
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"INSERT INTO scenario_play_sets ({_PLAY_SET_COLUMNS}) VALUES ($1,$2,$3,$4,$5) "
                "ON CONFLICT (digest) DO NOTHING",
                held.digest,
                held.project_id,
                dict(held.scenarios),
                record.registered_by,
                record.registered_at,
            )
            row = await conn.fetchrow(
                f"SELECT {_PLAY_SET_COLUMNS} FROM scenario_play_sets WHERE digest = $1",
                held.digest,
            )
        return _row_to_play_set(row)

    async def get_play_set(self, digest: str) -> PlaySetRecord | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_PLAY_SET_COLUMNS} FROM scenario_play_sets WHERE digest = $1", digest
            )
        return _row_to_play_set(row) if row else None

    async def list_play_sets(self, project_id: str | None = None) -> list[PlaySetRecord]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_PLAY_SET_COLUMNS} FROM scenario_play_sets "
                "WHERE $1::text IS NULL OR project_id = $1 ORDER BY registered_at DESC",
                project_id,
            )
        return [_row_to_play_set(row) for row in rows]

    async def save_play_approval(self, approval: PlayApproval) -> PlayApproval:
        async with self._pool.acquire() as conn, conn.transaction():
            await _lock_plays(conn, approval.project_id)
            held = await conn.fetchval(
                "SELECT count(*) FROM scenario_play_approvals WHERE campaign_id = $1",
                approval.campaign_id,
            )
            if not held and await _running(conn, approval.project_id):
                raise evaluation_running(approval.project_id)
            await conn.execute(
                f"INSERT INTO scenario_play_approvals ({_PLAY_APPROVAL_COLUMNS}) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) ON CONFLICT (campaign_id) DO NOTHING",
                approval.campaign_id,
                approval.set_digest,
                approval.project_id,
                approval.exercise,
                approval.allowance.per_increment,
                approval.allowance.repeats,
                approval.allowance.machine_plays,
                approval.approved_by,
                approval.approved_at,
                approval.ruled_by,
                approval.ruled_at,
            )
            row = await conn.fetchrow(
                f"SELECT {_PLAY_APPROVAL_COLUMNS} FROM scenario_play_approvals "
                "WHERE campaign_id = $1",
                approval.campaign_id,
            )
        return _row_to_play_approval(row)

    async def get_play_approval(self, campaign_id: str) -> PlayApproval | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_PLAY_APPROVAL_COLUMNS} FROM scenario_play_approvals "
                "WHERE campaign_id = $1",
                campaign_id,
            )
        return _row_to_play_approval(row) if row else None

    async def play_approvals(self, project_id: str) -> list[PlayApproval]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT {_PLAY_APPROVAL_COLUMNS} FROM scenario_play_approvals "
                "WHERE project_id = $1 ORDER BY approved_at",
                project_id,
            )
        return [_row_to_play_approval(row) for row in rows]

    async def save_exercise_ruling(
        self, campaign_id: str, *, ruled_by: str, ruled_at: datetime
    ) -> PlayApproval:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE scenario_play_approvals SET ruled_by = $2, ruled_at = $3 "
                "WHERE campaign_id = $1 AND ruled_at IS NULL",
                campaign_id,
                ruled_by,
                ruled_at,
            )
        held = await self.get_play_approval(campaign_id)
        if held is None:
            raise ValueError(f"campaign {campaign_id} has no approved play set")
        return held

    async def begin_play_evaluation(self, evaluation: PlayEvaluation, *, counted: int) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await _lock_plays(conn, evaluation.project_id)
            approvals = await conn.fetch(
                f"SELECT {_PLAY_APPROVAL_COLUMNS} FROM scenario_play_approvals "
                "WHERE project_id = $1 ORDER BY approved_at",
                evaluation.project_id,
            )
            refuse_a_stale_admission(
                evaluation,
                counted=counted,
                held=await conn.fetchval(
                    "SELECT count(*) FROM scenario_play_evaluations WHERE project_id = $1",
                    evaluation.project_id,
                ),
                running=await _running(conn, evaluation.project_id),
                approvals=[_row_to_play_approval(row) for row in approvals],
            )
            await conn.execute(
                f"INSERT INTO scenario_play_evaluations ({_PLAY_EVALUATION_COLUMNS}) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)",
                evaluation.evaluation_id,
                evaluation.project_id,
                evaluation.kind.value,
                evaluation.set_digest,
                evaluation.commit,
                evaluation.tree_identity,
                [asdict(p) for p in evaluation.planned],
                evaluation.requested_by,
                evaluation.requested_at,
                evaluation.campaign_id,
                evaluation.increment_id,
                evaluation.retry_of,
                evaluation.reason,
                evaluation.ended_at,
            )

    async def save_held_out_play(
        self, evaluation_id: str, play: HeldOutPlay, evidence: Mapping[str, Any] | None
    ) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO scenario_held_out_plays "
                "(evaluation_id, scenario_id, outcome, not_run, ended_at, evidence) "
                "VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT (evaluation_id, scenario_id) DO NOTHING",
                evaluation_id,
                play.scenario_id,
                play.outcome.value,
                play.not_run.value if play.not_run is not None else None,
                play.ended_at,
                dict(evidence) if evidence is not None else None,
            )

    async def end_play_evaluation(self, evaluation_id: str, ended_at: datetime) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE scenario_play_evaluations SET ended_at = $2 "
                "WHERE evaluation_id = $1 AND ended_at IS NULL",
                evaluation_id,
                ended_at,
            )

    async def get_play_evaluation(self, evaluation_id: str) -> PlayEvaluation | None:
        found = await self._play_evaluations("WHERE evaluation_id = $1", evaluation_id)
        return found[0] if found else None

    async def play_evaluations(self, project_id: str | None = None) -> list[PlayEvaluation]:
        return await self._play_evaluations(
            "WHERE $1::text IS NULL OR project_id = $1 ORDER BY requested_at", project_id
        )

    async def _play_evaluations(self, where: str, value: str | None) -> list[PlayEvaluation]:
        async with self._pool.acquire() as conn, conn.transaction(isolation="repeatable_read"):
            rows = await conn.fetch(
                f"SELECT {_PLAY_EVALUATION_COLUMNS} FROM scenario_play_evaluations {where}", value
            )
            plays = await conn.fetch(
                "SELECT evaluation_id, scenario_id, outcome, not_run, ended_at "
                "FROM scenario_held_out_plays WHERE evaluation_id = ANY($1::text[]) "
                "ORDER BY ended_at, scenario_id",
                [row["evaluation_id"] for row in rows],
            )
        return [_row_to_play_evaluation(row, plays) for row in rows]

    async def held_out_evidence(self, evaluation_id: str) -> dict[str, dict[str, Any]]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT scenario_id, evidence FROM scenario_held_out_plays "
                "WHERE evaluation_id = $1 AND evidence IS NOT NULL ORDER BY scenario_id",
                evaluation_id,
            )
        return {row["scenario_id"]: row["evidence"] for row in rows}


async def _lock_plays(conn: asyncpg.Connection, project_id: str) -> None:
    """Hold the Project's held-out plays until the transaction ends: an approval and an evaluation
    each read what the other writes."""
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"scenario-plays:{project_id}"
    )


async def _running(conn: asyncpg.Connection, project_id: str) -> bool:
    return await conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM scenario_play_evaluations "
        "WHERE project_id = $1 AND ended_at IS NULL)",
        project_id,
    )


def _row_to_play_evaluation(row: asyncpg.Record, plays: Sequence[asyncpg.Record]) -> PlayEvaluation:
    values = dict(row)
    values["kind"] = EvaluationKind(values["kind"])
    values["planned"] = tuple(PlannedPlay(**p) for p in values["planned"])
    return PlayEvaluation(
        **values,
        plays=tuple(
            HeldOutPlay(
                p["scenario_id"],
                PlayOutcome(p["outcome"]),
                p["ended_at"],
                NotRun(p["not_run"]) if p["not_run"] is not None else None,
            )
            for p in plays
            if p["evaluation_id"] == row["evaluation_id"]
        ),
    )


def _row_to_play_set(row: asyncpg.Record) -> PlaySetRecord:
    held = PlaySet(row["project_id"], tuple(sorted(row["scenarios"].items())))
    if held.digest != row["digest"]:
        raise ValueError(
            f"play set {row['digest']} no longer hashes to its key ({held.digest}): "
            "its stored content changed"
        )
    return PlaySetRecord(held, row["registered_by"], row["registered_at"])


def _row_to_play_approval(row: asyncpg.Record) -> PlayApproval:
    values = dict(row)
    allowance = PlayAllowance(
        **{k: values.pop(k) for k in ("per_increment", "repeats", "machine_plays")}
    )
    return PlayApproval(**values, allowance=allowance)


def _row_to_record(row: asyncpg.Record) -> SuiteRecord:
    suite = parse_suite(row["content"])
    if suite.digest != row["digest"]:
        raise ValueError(
            f"scenario suite {row['digest']} no longer hashes to its key ({suite.digest}): "
            "its stored content changed"
        )
    return SuiteRecord(
        suite=suite,
        state=SuiteState(row["state"]),
        drafted_by=row["drafted_by"],
        drafted_at=row["drafted_at"],
        approved_by=row["approved_by"],
        approved_at=row["approved_at"],
    )


def _row_to_evaluation(row: asyncpg.Record) -> EvaluationRecord:
    values = dict(row)
    values["outcomes"] = tuple(ScenarioOutcome.from_dict(o) for o in row["outcomes"])
    values["quality"] = QualityReading.from_dict(row["quality"]) if row["quality"] else None
    values["lint"] = LintReading.from_dict(row["lint"]) if row["lint"] else None
    seeded = row["quality_seeded"]
    values["quality_seeded"] = QualityReading.from_dict(seeded) if seeded else None
    failed = row["start_failure"]
    values["start_failure"] = StartFailure.from_dict(failed) if failed else None
    return EvaluationRecord(**values)


def _row_to_remeasure(row: asyncpg.Record) -> QualityRemeasure:
    values = dict(row)
    values["quality"] = QualityReading.from_dict(row["quality"]) if row["quality"] else None
    values["lint"] = LintReading.from_dict(row["lint"]) if row["lint"] else None
    seeded = row["quality_seeded"]
    values["quality_seeded"] = QualityReading.from_dict(seeded) if seeded else None
    return QualityRemeasure(**values)


def _row_to_evidence(row: asyncpg.Record) -> ScenarioEvidence:
    details = row["details"]
    return ScenarioEvidence(
        scenario_id=row["scenario_id"],
        step=row["step"],
        screenshot=bytes(row["screenshot"]) if row["screenshot"] is not None else None,
        role=details.get("role"),
        nodes=tuple(details.get("nodes") or ()),
        errors=tuple(details.get("errors") or ()),
        failed_requests=tuple(details.get("failed_requests") or ()),
        withheld=tuple(details.get("withheld") or ()),
    )
