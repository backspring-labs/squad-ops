"""Data analyze_failure handler (SIP-0079 §7.7).

Receives failure evidence from the executor and asks the LLM to
classify the failure using the FailureClassification taxonomy,
producing a structured analysis summary.

Issue #84: Pydantic-validated output schema — empty/missing required
fields now fail loudly and route to NEEDS_REPLAN instead of being
silently coerced into useless defaults.
"""

from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from squadops.capabilities.disputed_checks import contested_row_lines
from squadops.capabilities.handlers.base import (
    HandlerEvidence,
    HandlerResult,
)
from squadops.capabilities.handlers.cycle_tasks import _CycleTaskHandler
from squadops.capabilities.handlers.impl._json_extraction import (
    JSONExtractionError,
    extract_object_with_reask,
)
from squadops.cycles.failure_evidence import (
    WRONG_SIDES,
    WrongSide,
    candidate_source_blocks,
    suite_failed,
)
from squadops.cycles.task_outcome import FailureClassification, TaskOutcome
from squadops.llm.exceptions import LLMError
from squadops.llm.models import ChatMessage
from squadops.tasks.task_types import TaskType

if TYPE_CHECKING:
    from squadops.capabilities.handlers.context import ExecutionContext


logger = logging.getLogger(__name__)


_VALID_CLASSIFICATIONS = {
    FailureClassification.EXECUTION,
    FailureClassification.WORK_PRODUCT,
    FailureClassification.ALIGNMENT,
    FailureClassification.DECISION,
    FailureClassification.MODEL_LIMITATION,
}


class FailureAnalysis(BaseModel):
    """Structured failure analysis output (issue #84).

    Required fields are required for a reason — downstream
    governance.correction_decision needs concrete inputs to author a
    plan delta. Empty strings and unknown classifications are rejected.
    """

    classification: str = Field(min_length=1)
    analysis_summary: str = Field(min_length=20)
    contributing_factors: list[str] = Field(min_length=1)
    #: #1015 part A: the implementation files the EVIDENCE names as the defect site —
    #: optional, empty when the evidence names none. Structured so the repair target can
    #: consume it; verified against the workspace before it is trusted (#968), never used
    #: ahead of deterministic site evidence (a failing probe's owning slot, interface drift).
    implicated_files: list[str] = Field(default_factory=list)
    #: SIP-0096 §17a change 3: one ruling per disputed check the request listed —
    #: ``{check, file?, criterion_id?, dispute_confirmed, reason}``. Lenient by design: a
    #: malformed ruling is dropped, never a reason to reject the analysis, which would send
    #: the round to NEEDS_REPLAN for want of an answer that was only ever optional.
    dispute_rulings: list[dict[str, Any]] = Field(default_factory=list)
    #: #3488: which side of a failed suite is wrong, asked only of a suite. Lenient as a ruling
    #: is: an answer outside the three is read as undetermined, never a reason to reject the
    #: analysis.
    wrong_side: str = WrongSide.UNDETERMINED

    @field_validator("wrong_side", mode="before")
    @classmethod
    def wrong_side_is_one_of_the_three(cls, v: Any) -> str:
        side = str(v or "").strip().lower()
        if side in WRONG_SIDES:
            return side
        logger.warning("failure analysis: wrong_side %r is none of %s", v, WRONG_SIDES)
        return WrongSide.UNDETERMINED

    @field_validator("dispute_rulings", mode="before")
    @classmethod
    def keep_well_formed_rulings(cls, v: Any) -> list[dict[str, Any]]:
        kept: list[dict[str, Any]] = []
        for item in v if isinstance(v, list) else ():
            if not isinstance(item, dict) or not isinstance(item.get("dispute_confirmed"), bool):
                continue
            check, reason = item.get("check"), item.get("reason")
            if not (isinstance(check, str) and check.strip()):
                continue
            if not (isinstance(reason, str) and reason.strip()):
                continue
            ruling: dict[str, Any] = {
                "check": check.strip(),
                "dispute_confirmed": item["dispute_confirmed"],
                "reason": reason.strip(),
            }
            for key in ("file", "criterion_id"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    ruling[key] = value.strip()
            kept.append(ruling)
        dropped = (len(v) if isinstance(v, list) else 0) - len(kept)
        if dropped:
            logger.warning("failure analysis: %d malformed dispute ruling(s) dropped", dropped)
        return kept

    @field_validator("classification")
    @classmethod
    def classification_must_be_known(cls, v: str) -> str:
        if v not in _VALID_CLASSIFICATIONS:
            raise ValueError(f"classification {v!r} not in {sorted(_VALID_CLASSIFICATIONS)}")
        return v

    @field_validator("contributing_factors")
    @classmethod
    def contributing_factors_must_be_substantive(cls, v: list[str]) -> list[str]:
        if not all(isinstance(s, str) and len(s.strip()) >= 5 for s in v):
            raise ValueError("each contributing factor must be a string >=5 chars")
        return v

    @field_validator("implicated_files")
    @classmethod
    def implicated_files_are_relative_paths(cls, v: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError("implicated_files entries must be strings")
            path = item.strip()
            while path.startswith("./"):
                path = path[2:]
            if not path or path.startswith("/") or ".." in path.split("/"):
                raise ValueError(
                    f"implicated_files entry {item!r} is not a repository-relative path"
                )
            if path not in cleaned:
                cleaned.append(path)
        return cleaned


class DataAnalyzeFailureHandler(_CycleTaskHandler):
    """Analyze a task failure and classify its root cause."""

    _handler_name = "data_analyze_failure_handler"
    _task_type = TaskType.DATA_ANALYZE_FAILURE
    _role = "data"
    _artifact_name = "failure_analysis.md"

    async def handle(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
    ) -> HandlerResult:
        start_time = time.perf_counter()

        prd = inputs.get("prd", "")
        failure_evidence = inputs.get("failure_evidence", {})

        # SIP-0084: dual-path — use request renderer when available
        rendered = None
        renderer = getattr(context.ports, "request_renderer", None)
        which_side = ""
        if renderer is not None:
            variables: dict[str, str] = {"prd": prd}
            if failure_evidence:
                evidence_json = json.dumps(failure_evidence, indent=2)
                variables["failure_evidence"] = f"\n\n## Failure Evidence\n\n{evidence_json}"
            which_side = await self._suite_section(renderer, failure_evidence)
            sections = {
                "contested_section": await self._contested_section(renderer, failure_evidence),
                "candidate_section": await self._candidate_section(
                    renderer, inputs.get("candidate_sources")
                ),
                "suite_section": which_side,
            }
            variables.update({name: text for name, text in sections.items() if text})
            rendered = await renderer.render("request.data_analyze_failure", variables)
            user_prompt = rendered.content
        else:
            user_parts = [f"## PRD\n\n{prd}"]
            if failure_evidence:
                evidence_json = json.dumps(failure_evidence, indent=2)
                user_parts.append(f"\n\n## Failure Evidence\n\n{evidence_json}")
            if inputs.get("candidate_sources"):
                blocks = candidate_source_blocks(inputs["candidate_sources"])
                user_parts.append(f"\n\n## The candidate's source\n\n{blocks}")
            user_prompt = "\n".join(user_parts)

        # System prompt is the task_type fragment ALONE — no role
        # identity prepend. Same regression as governance.correction_decision
        # captured in cycle cyc_a867cbf02205 (2026-05-05): Data wrote
        # "# Data Agent Initialization Cycle / Role: Data Agent
        # (SquadOps) / ## 1. Initialization Check" instead of the
        # required JSON FailureAnalysis schema. Role-identity layer
        # primes the role-play response. Suppress it for this
        # JSON-emitting handler.
        # No identity layer here (task-only assembly): ``role`` is the override key for the
        # STEP's task-type fragment, so it stays the step's (SIP-0108 §10m).
        assembled = context.ports.prompt_service.assemble_task_only(
            role=self._role,
            task_type=self._task_type,
        )
        messages = [
            ChatMessage(role="system", content=assembled.content),
            ChatMessage(role="user", content=user_prompt),
        ]

        chat_kwargs = self._build_chat_kwargs(inputs)

        try:
            # The fault is wired for 1.7.4's analyzer diagnostic (#968's shape on
            # demand); the declaration reaches this seam on the correction envelope's
            # ``resolved_config``.
            _, content = await self._llm_call(
                context,
                messages,
                chat_kwargs,
                inputs=inputs,
                started=start_time,
                apply_fault=True,
                fault_config=inputs.get("resolved_config"),
            )
        except LLMError as exc:
            logger.warning("LLM call failed for %s: %s", self._handler_name, exc)
            duration_ms = (time.perf_counter() - start_time) * 1000
            evidence = HandlerEvidence.create(
                handler_name=self._handler_name,
                task_type=self._task_type,
                duration_ms=duration_ms,
                inputs_hash=self._hash_dict(inputs),
            )
            return HandlerResult(success=False, outputs={}, _evidence=evidence, error=str(exc))

        # #1008: one bounded re-ask when extraction fails (the V38 shakedown's
        # mid-object truncation) — the handler owns the retried call so model,
        # kwargs, and emission logging stay on the normal path.
        async def _reask(feedback: str) -> str:
            retry_messages = [
                *messages,
                ChatMessage(role="assistant", content=content),
                ChatMessage(role="user", content=feedback),
            ]
            _, retry_content = await self._llm_call(
                context,
                retry_messages,
                chat_kwargs,
                inputs=inputs,
                started=start_time,
                shape_label=f"{self._handler_name}:json_reask",
                attempt=2,
            )
            return retry_content

        # Parse JSON, then validate against schema (issue #84).
        # Tolerates <think> blocks, code fences, and prose preamble
        # around the JSON. Validation failure routes to NEEDS_REPLAN
        # with a clear log line — silent coercion to a useless default
        # produced wrong corrections in the past (live evidence:
        # cyc_4cac11018af7). Raw response is logged on parse failure
        # for triage of new model behavior modes.
        try:
            raw, content = await extract_object_with_reask(
                content, reask=_reask, logger=logger, handler_name=self._handler_name
            )
            analysis_model = FailureAnalysis.model_validate(raw)
        except (JSONExtractionError, ValidationError) as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            raw_excerpt = exc.raw_excerpt if isinstance(exc, JSONExtractionError) else content[:500]
            logger.warning(
                "%s: rejected output: %s | raw[:500]=%r",
                self._handler_name,
                exc,
                raw_excerpt,
            )
            evidence = HandlerEvidence.create(
                handler_name=self._handler_name,
                task_type=self._task_type,
                duration_ms=duration_ms,
                inputs_hash=self._hash_dict(inputs),
            )
            return HandlerResult(
                success=False,
                outputs={"outcome_class": TaskOutcome.NEEDS_REPLAN},
                _evidence=evidence,
                error=f"Failure analysis rejected by schema: {exc}",
            )

        analysis = analysis_model.model_dump()
        if not which_side:
            # The decision reads the whole analysis: an answer nobody asked for isn't in it.
            del analysis["wrong_side"]
        duration_ms = (time.perf_counter() - start_time) * 1000

        # SIP-0084 §10: prompt provenance (Stage 2 only — no assembled prompt)
        provenance: dict[str, Any] = {}
        if renderer is not None and rendered is not None:
            provenance["request_template_id"] = rendered.template_id
            provenance["request_template_version"] = rendered.template_version
            provenance["request_render_hash"] = rendered.render_hash
            provenance["prompt_environment"] = "production"

        outputs = {
            "summary": f"[data] Failure classified as {analysis.get('classification', 'unknown')}",
            "role": self._role,
            "classification": analysis.get("classification", FailureClassification.EXECUTION),
            "analysis_summary": analysis.get("analysis_summary", ""),
            "contributing_factors": analysis.get("contributing_factors", []),
            "implicated_files": analysis.get("implicated_files", []),
            # Present only when the request asked: SIP-0096 §17a change 4 routes on the rulings,
            # and #3488's route on the wrong side.
            **{
                key: analysis[key] for key in ("dispute_rulings", "wrong_side") if analysis.get(key)
            },
            "artifacts": [
                {
                    "name": self._artifact_name,
                    "content": json.dumps(analysis, indent=2),
                    "media_type": "text/markdown",
                    "type": "document",
                },
            ],
            "prompt_provenance": provenance,
        }

        evidence = HandlerEvidence.create(
            handler_name=self._handler_name,
            task_type=self._task_type,
            duration_ms=duration_ms,
            inputs_hash=self._hash_dict(inputs),
            outputs_hash=self._hash_dict(outputs),
        )

        return HandlerResult(success=True, outputs=outputs, _evidence=evidence)

    @staticmethod
    async def _contested_section(renderer: Any, failure_evidence: Any) -> str:
        """The question asked of each contested row (SIP-0096 §17a change 3), or "" when the
        evidence carries none — an analysis with no dispute to rule on is asked nothing new."""
        rows = (
            failure_evidence.get("contested_rows") if isinstance(failure_evidence, dict) else None
        )
        lines = contested_row_lines(rows)
        if not lines:
            return ""
        rendered = await renderer.render(
            "request.data_analyze_failure_contested_appendix", {"contested": "\n".join(lines)}
        )
        return rendered.content

    @staticmethod
    async def _suite_section(renderer: Any, failure_evidence: Any) -> str:
        """The question of which side is wrong (#3488), or "" for any failure but a suite's: only a
        suite has two sides, its own and the application's."""
        if not suite_failed(failure_evidence):
            return ""
        rendered = await renderer.render("request.data_analyze_failure_suite_appendix", {})
        return rendered.content

    @staticmethod
    async def _candidate_section(renderer: Any, sources: Any) -> str:
        """The candidate's source, for the analysis of a failed operation (#3521), or "" when the
        step was handed none."""
        if not isinstance(sources, list) or not sources:
            return ""
        rendered = await renderer.render(
            "request.data_analyze_failure_candidate_appendix",
            {"sources": candidate_source_blocks(sources)},
        )
        return rendered.content
