"""Run-completion collaborator (SIP-0097 §6.4).

Owns everything that happens once, at the end of a run: the terminal-status
mapping (exception → ``RunStatus``/event/log), observability closeout
(LangFuse trace close + Prefect terminal state), and run-report generation
(formatting lives in the domain ``run_report_builder``; this collaborator
owns the vault write).

Per the SIP-0097 observability ownership rule: per-run observability starts
in the executor (``_init_run_observability``) and closes here; per-task
observability belongs to the dispatch path.

**The 1.4 socket (SIP-0096 §6.4):** ``finalize`` is the single call site
that sees the run's ``RunLedger`` at run end. In v1.3 it computes the
existing completion/report surface — no new semantics. In v1.4, SIP-0096
wires its pure ``aggregate_verification`` function here as this
collaborator's first client.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from squadops.cycles.check_registry import checks_a_run_can_subject
from squadops.cycles.failure_attribution import TerminalKind
from squadops.cycles.flow_runs import end_open_flow_runs
from squadops.cycles.models import (
    ArtifactNotFoundError,
    ArtifactRef,
    ArtifactUnreadableError,
    IllegalStateTransitionError,
    RunStatus,
)
from squadops.cycles.naming import flow_run_name
from squadops.cycles.replay import REPLAY_COMPATIBILITY_ELEMENTS, parse_replay_declaration
from squadops.cycles.run_loop_summary import RunFacts, RunLoopSummary, RunTerminalDecision
from squadops.cycles.run_report_builder import build_run_report
from squadops.cycles.vault_reads import ArtifactUnavailable, unavailable_kind
from squadops.cycles.verification_integrity import (
    ReplayProvenance,
    RunVerificationSummary,
    aggregate_verification,
)
from squadops.events.types import EventType
from squadops.execution.execution_errors import (
    _CancellationError,
    _ExecutionError,
    _PausedError,
    _RecruitmentRejectedError,
)
from squadops.ports.comms.queue import QueueError
from squadops.ports.sandbox import SandboxFault
from squadops.projects.workspaces import SandboxUnavailable
from squadops.runtime.activity_reaper import abort_cycle_activities
from squadops.telemetry.models import StructuredEvent

if TYPE_CHECKING:
    from squadops.cycles.models import Cycle
    from squadops.cycles.run_ledger import RunLedger
    from squadops.execution.run_provisioning import RunInProgress
    from squadops.ports.cycles.artifact_vault import ArtifactVaultPort
    from squadops.ports.cycles.cycle_registry import CycleRegistryPort
    from squadops.ports.cycles.workflow_tracker import WorkflowTrackerPort
    from squadops.ports.runtime.activity import RuntimeActivityPort
    from squadops.ports.telemetry.llm_observability import LLMObservabilityPort
    from squadops.tasks.models import TaskEnvelope

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TerminalOutcome:
    """The run-end consequence of an exception (SIP-0097 §6.4).

    Pure data: the executor's single except-block persists the status,
    emits the event, and logs — this mapping decides what.
    """

    run_status: RunStatus
    event_type: str
    event_payload: dict[str, Any] | None
    log_kind: Literal["info", "error", "exception"]
    log_message: str
    # #427: persisted on the run row with the terminal transition. Set only by
    # the FAILED mappings — cancellation and pauses have their own affordances.
    failure_reason: str | None = None
    # SIP-0108 §4.1: the structured decision the run summary records. ``other`` for every
    # ending no raise site declared — cancellation, a pause, an unexpected exception.
    terminal: RunTerminalDecision = RunTerminalDecision(kind=TerminalKind.OTHER)


def _paused_or_ended(
    exc: _RecruitmentRejectedError | _PausedError, run_id: str, cycle: Cycle | None
) -> TerminalOutcome:
    """A run that stops for a person to resume it: ``PAUSED``, and in a Campaign an ending (#3809).

    A Campaign doesn't hear a paused run, since it may yet go on, and nobody watches an unattended
    one. So its run ends as what it is, a fault outside the work: the Campaign starts the cycle
    again, and asks a person once its retries are spent (SIP-0109 §10, §24fn)."""
    deferred = isinstance(exc, _RecruitmentRejectedError)
    if cycle is not None and cycle.campaign_id is not None:
        return TerminalOutcome(
            run_status=RunStatus.FAILED,
            event_type=EventType.RUN_FAILED,
            event_payload={"error": str(exc)},
            log_kind="error",
            log_message=f"Run {run_id} failed, where a run outside a Campaign pauses: {exc}",
            failure_reason=str(exc),
            terminal=RunTerminalDecision(
                kind=TerminalKind.INFRASTRUCTURE_FAILED,
                termination_reason=str(exc),
                failure_classification="recruitment_deferred" if deferred else "task_blocked",
            ),
        )
    if isinstance(exc, _RecruitmentRejectedError):
        # SIP-0089 §2.5: deferral, not failure. PAUSED has a first-class
        # resume affordance (squadops runs resume → RUN_RESUMED); the reason
        # rides in the payload so operators can distinguish a duty deferral
        # from a BLOCKED-outcome pause.
        return TerminalOutcome(
            run_status=RunStatus.PAUSED,
            event_type=EventType.RUN_PAUSED,
            event_payload={"reason": exc.reason, "deferred_for_agent": exc.agent_id},
            log_kind="info",
            log_message=(
                f"Run {run_id} paused — recruitment deferred "
                f"(agent={exc.agent_id}, reason={exc.reason})"
            ),
        )
    return TerminalOutcome(
        run_status=RunStatus.PAUSED,
        event_type=EventType.RUN_PAUSED,
        event_payload=None,
        log_kind="info",
        log_message=f"Run {run_id} paused",
    )


def resolve_terminal_outcome(
    exc: BaseException, run_id: str, *, cycle: Cycle | None = None
) -> TerminalOutcome:
    """Map an execute_run exception to its terminal outcome.

    Moved from execute_run's per-class exception handlers; the mapping —
    including event payload shapes and log wording — is behavior-preserving:
    cancellation → CANCELLED, recruitment deferral / BLOCKED pause → PAUSED (in a Campaign
    FAILED: ``_paused_or_ended``), execution error / unexpected → FAILED.

    #3767: a run cancelled between its last look for a cancel and its next status change is
    refused that change, and it ended by the cancel.
    """
    refused_from = exc.current if isinstance(exc, IllegalStateTransitionError) else None
    if isinstance(exc, _CancellationError) or refused_from is RunStatus.CANCELLED:
        return TerminalOutcome(
            run_status=RunStatus.CANCELLED,
            event_type=EventType.RUN_CANCELLED,
            event_payload=None,
            log_kind="info",
            log_message=f"Run {run_id} cancelled",
        )
    if isinstance(exc, (_RecruitmentRejectedError, _PausedError)):
        return _paused_or_ended(exc, run_id, cycle)
    if isinstance(exc, _ExecutionError):
        return TerminalOutcome(
            run_status=RunStatus.FAILED,
            event_type=EventType.RUN_FAILED,
            event_payload={"error": str(exc)},
            log_kind="error",
            log_message=f"Run {run_id} failed: {exc}",
            failure_reason=failure_reason_text(exc, include_type=False),
            terminal=exc.terminal or RunTerminalDecision(kind=TerminalKind.OTHER),
        )
    if isinstance(exc, ArtifactUnavailable):
        # #3128: an artifact the run's record names, and the vault didn't return. A fault outside
        # the work, classified by how the retrieval failed, with the artifact named.
        return TerminalOutcome(
            run_status=RunStatus.FAILED,
            event_type=EventType.RUN_FAILED,
            event_payload={"error": str(exc)},
            log_kind="error",
            log_message=f"Run {run_id} failed: {exc}",
            failure_reason=failure_reason_text(exc, include_type=False),
            terminal=RunTerminalDecision(
                kind=TerminalKind.INFRASTRUCTURE_FAILED,
                termination_reason=str(exc),
                failure_classification=exc.kind,
            ),
        )
    if isinstance(exc, (ArtifactNotFoundError, ArtifactUnreadableError)):
        # #3128: the vault's own error, from a read outside ``squadops.execution`` that a run
        # reaches (the increment's tree, a skillset's content, a scenario's files). It is the
        # same fault, so it is attributed the same way; the error's own text names the artifact.
        return TerminalOutcome(
            run_status=RunStatus.FAILED,
            event_type=EventType.RUN_FAILED,
            event_payload={"error": str(exc)},
            log_kind="error",
            log_message=f"Run {run_id} failed: {type(exc).__name__}: {exc}",
            failure_reason=failure_reason_text(exc),
            terminal=RunTerminalDecision(
                kind=TerminalKind.INFRASTRUCTURE_FAILED,
                termination_reason=f"{type(exc).__name__}: {exc}",
                failure_classification=unavailable_kind(exc),
            ),
        )
    if isinstance(exc, (SandboxFault, SandboxUnavailable)):
        # #3803: the change couldn't be checked, which says nothing of the change.
        return TerminalOutcome(
            run_status=RunStatus.FAILED,
            event_type=EventType.RUN_FAILED,
            event_payload={"error": str(exc)},
            log_kind="error",
            log_message=f"Run {run_id} failed: {exc}",
            failure_reason=failure_reason_text(exc, include_type=False),
            terminal=RunTerminalDecision(
                kind=TerminalKind.INFRASTRUCTURE_FAILED,
                termination_reason=str(exc),
                failure_classification=exc.kind,
            ),
        )
    return TerminalOutcome(
        run_status=RunStatus.FAILED,
        event_type=EventType.RUN_FAILED,
        event_payload={"error": str(exc)},
        log_kind="exception",
        log_message=f"Run {run_id} failed with unexpected error: {exc}",
        failure_reason=failure_reason_text(exc),
        # #1824: the queue refused a dispatch, which no raise site in the run wraps.
        terminal=RunTerminalDecision(
            kind=TerminalKind.INFRASTRUCTURE_FAILED
            if isinstance(exc, QueueError)
            else TerminalKind.OTHER
        ),
    )


# Bound so a pathological exception message cannot bloat the run row; the full
# text is still in the RUN_FAILED payload and the executor log line.
_FAILURE_REASON_MAX_CHARS = 2000


def failure_reason_text(exc: BaseException, *, include_type: bool = True) -> str:
    """The persisted reason, bounded (#427).

    ``include_type=False`` for the internal ``_ExecutionError`` wrapper, whose
    class name is executor plumbing — its message alone is the diagnosis. For
    unexpected exceptions the type name is the diagnosis (``KeyError: 'x'``).
    """
    if include_type:
        text = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    else:
        text = str(exc) or type(exc).__name__
    if len(text) > _FAILURE_REASON_MAX_CHARS:
        text = text[: _FAILURE_REASON_MAX_CHARS - 1] + "…"
    return text


def _stamp_behavioral_criteria(results: Any, contract: Any) -> Any:
    """Stamp behavioral check rows with their contract criterion ids (#509 tail).

    Behavioral criteria (``frontend_build``/``tests_pass`` vocabulary) execute in
    the qa/build handlers, outside the ``criteria_refs``→TypedCheck materializer —
    their rows carried no ``criterion_id``, so ``vc-frontend-builds``/``vc-suite-
    passes`` could never be credited (or go adverse) in coverage, capping n at
    the typed subset. The contract's behavioral section maps check name → stable
    id; rows matching a behavioral check that don't already carry a criterion id
    get stamped here, adapter-side, so the pure choke point stays
    producer-agnostic. Probe rows (which carry their own ids) are untouched.
    """
    import dataclasses

    behavioral = getattr(contract, "behavioral", None)
    if behavioral is None:
        return results
    check_to_id = {c.check: c.id for c in list(behavioral.build) + list(behavioral.suite.checks)}
    if not check_to_id:
        return results
    return tuple(
        dataclasses.replace(r, criterion_id=check_to_id[r.check_id])
        if r.criterion_id is None and r.check_id in check_to_id
        else r
        for r in results
    )


class RunCompletion:
    """Composes the executor's run-end path (SIP-0097 §6.4).

    Plain injected collaborator, not a port — a decomposition seam inside
    the existing adapter, not an alternate runtime strategy.
    """

    def __init__(
        self,
        cycle_registry: CycleRegistryPort | None = None,
        artifact_vault: ArtifactVaultPort | None = None,
        llm_observability: LLMObservabilityPort | None = None,
        workflow_tracker: WorkflowTrackerPort | None = None,
        activity_port: RuntimeActivityPort | None = None,
    ) -> None:
        self._cycle_registry = cycle_registry
        self._artifact_vault = artifact_vault
        self._llm_observability = llm_observability
        self._workflow_tracker = workflow_tracker
        self._activity_port = activity_port

    async def _end_flow_runs_left_open(
        self, cycle_id: str, run_id: str, cycle: Cycle | None, own: str | None
    ) -> None:
        """#2007: the run has ended, so no flow run of its name may stay open. One a process
        that died left open (the run was re-attached after a restart) is ended here, beside
        the run's own, which ``finalize`` has just ended with the run's status."""
        if self._workflow_tracker is None:
            return

        project_id = cycle.project_id if cycle is not None else None
        if project_id is None and self._cycle_registry is not None:
            try:
                project_id = (await self._cycle_registry.get_cycle(cycle_id)).project_id
            except Exception:
                logger.warning("no cycle %s to name run %s's flow runs", cycle_id, run_id)
                return
        if project_id is None:
            return
        left = await end_open_flow_runs(
            self._workflow_tracker, [flow_run_name(project_id, cycle_id, run_id)], keep=own
        )
        if left:
            logger.warning(
                "flow_runs_left_open_ended run=%s count=%d at the run's end (#2007)",
                run_id,
                len(left),
            )

    async def record_evidence(
        self,
        run_id: str,
        run_status: RunStatus,
        cycle: Cycle | None,
        plan: list[TaskEnvelope] | None,
        ledger: RunLedger | None,
        contract: Any | None,
        facts: RunFacts | None,
        terminal: RunTerminalDecision | None,
    ) -> RunVerificationSummary:
        """Write the run's verification summary and its loop summary, and return the first.

        SIP-0109 §24fs: before the run's status, since what reads a run that ended reads these. A
        run marked completed whose process died before they were written left its cycle a verdict
        taken from its other runs: accepted, on the framing run's empty summary. Both are upserts,
        so a run whose status is then refused, or that is taken up again, writes them again."""
        # SIP-0096 §6.4: the pure verification-integrity choke point. This is
        # the single site that sees the run's RunLedger at run end; run the
        # aggregation over every recorded check result against the profile's
        # declared required set. Phase 1 is inert — no producer records results
        # and no shipped profile declares required_checks — so this computes
        # `accepted` with zero recorded evidence and discloses it in the report.
        # Phase 2 wires the producers and per-profile required lists (the throttle).
        summary = self._aggregate_verification(cycle, ledger, run_status, contract, plan=plan)

        # SIP-0096 Phase 3 (§10): persist the run's verdict as durable structured
        # evidence so the CycleOutcome roll-up can read it back — until now the
        # summary was only rendered into run_report.md and discarded. Best-effort:
        # a persistence failure is logged, never affects the run's terminal status
        # (same contract as the run report below).
        if run_id:
            try:
                await self._cycle_registry.record_run_verification_summary(run_id, summary)
            except Exception:
                logger.warning("Verification summary persistence failed", exc_info=True)
            # SIP-0108 §4.1: the run summary, beside the verification summary and under the
            # same best-effort contract — persistence never changes the run's terminal status.
            if facts is not None:
                try:
                    await self._cycle_registry.record_run_loop_summary(
                        run_id,
                        RunLoopSummary(
                            run_id=run_id,
                            usage=facts.usage,
                            refunded_rounds=ledger.refunded_rounds if ledger else (),
                            movements=ledger.movements if ledger else (),
                            terminal=terminal,
                            round_failures=ledger.round_failures if ledger else (),
                            absent_emissions=ledger.absent_emissions if ledger else (),
                            revision_forms=facts.revision_forms,
                            lint_findings=facts.lint_findings,
                            task_times=facts.task_times,
                            path_overrides=ledger.path_overrides if ledger else (),
                        ),
                    )
                except Exception:
                    logger.warning("Run summary persistence failed", exc_info=True)
        return summary

    async def record_ending(
        self,
        run_id: str,
        state: RunInProgress,
        ledger: RunLedger,
        take_facts: Callable[[str], RunFacts],
        run_status: RunStatus,
        terminal: RunTerminalDecision,
    ) -> None:
        """``record_evidence`` for what ``execute_run`` reached, kept on ``state`` for ``finish``.
        A failure here decides nothing about the run: its status is written as it was going to be,
        and ``finish`` writes the evidence after it."""
        if state.facts is None:
            state.facts = take_facts(run_id)
        try:
            state.evidence = await self.record_evidence(
                run_id,
                run_status,
                state.cycle,
                state.plan,
                ledger,
                state.verification_contract,
                state.facts,
                terminal,
            )
        except Exception:
            state.evidence = None
            logger.warning("Run %s: evidence not written before its status", run_id, exc_info=True)

    async def finish(
        self,
        cycle_id: str,
        run_id: str,
        run_status: RunStatus,
        obs_ctx: Any,
        flow_run_id: str | None,
        state: RunInProgress,
        ledger: RunLedger,
        terminal: RunTerminalDecision,
    ) -> None:
        """``finalize`` for what ``execute_run`` reached."""
        await self.finalize(
            cycle_id,
            run_id,
            run_status,
            obs_ctx,
            flow_run_id,
            cycle=state.cycle,
            plan=state.plan,
            ledger=ledger,
            contract=state.verification_contract,
            facts=state.facts,
            terminal=terminal,
            recorded=state.evidence,
        )

    async def finalize(
        self,
        cycle_id: str,
        run_id: str,
        run_status: RunStatus,
        obs_ctx: Any,
        flow_run_id: str | None,
        cycle: Cycle | None = None,
        plan: list[TaskEnvelope] | None = None,
        ledger: RunLedger | None = None,
        contract: Any | None = None,
        facts: RunFacts | None = None,
        terminal: RunTerminalDecision | None = None,
        recorded: RunVerificationSummary | None = None,
    ) -> None:
        """Close observability traces and generate run report.

        ``recorded`` is the summary ``record_evidence`` wrote before the run's status; without one
        it is written here.

        ``facts`` is what the run's dispatches left, kept where every one returned (its LLM
        usage, SIP-0108 §4.1, among them); it is persisted in the run summary's row. ``None``
        writes no row — a caller that never accounted usage must not record a run as having
        used nothing.
        ``terminal`` is how the run ended (``resolve_terminal_outcome``'s decision, or
        ``completed``), recorded on the same row.

        ``contract`` is the bind-mode verification contract the executor loaded for
        this run (None in author mode); its criterion ids become the coverage
        denominator in the verification summary (#508).
        """
        # LangFuse: close cycle trace
        if self._llm_observability and obs_ctx:
            self._llm_observability.record_event(
                obs_ctx,
                StructuredEvent(
                    name="cycle.completed",
                    message=f"Cycle {cycle_id} reached {run_status.value}",
                ),
            )
            self._llm_observability.end_cycle_trace(obs_ctx)
            self._llm_observability.flush()

        # Prefect: set terminal state
        if self._workflow_tracker and flow_run_id:
            try:
                await self._workflow_tracker.set_flow_run_state(flow_run_id, run_status)
            except Exception:
                logger.warning("Prefect terminal state update failed", exc_info=True)
        await self._end_flow_runs_left_open(cycle_id, run_id, cycle, flow_run_id)

        # §24fs: written before the run's status, unless the run ended by a path that writes none.
        summary = recorded or await self.record_evidence(
            run_id, run_status, cycle, plan, ledger, contract, facts, terminal
        )

        # Run report: best-effort (D10)
        try:
            if cycle_id and run_id:
                await self.generate_run_report(
                    cycle_id,
                    run_id,
                    run_status,
                    cycle=cycle,
                    plan=plan,
                    ledger=ledger,
                    verification_summary=summary,
                )
        except Exception:
            logger.warning("Run report generation failed", exc_info=True)

        # #672: stranded-activity sweep. Task dispatch for this run is over, so
        # any activity still active for its cycle was stranded by an interrupted
        # task and would trip the one-active-per-agent index on every later
        # dispatch. Best-effort (same contract as the report above).
        if self._activity_port is not None and cycle_id:
            try:
                await abort_cycle_activities(self._activity_port, cycle_id)
            except Exception:
                logger.warning("Stranded-activity sweep failed", exc_info=True)

    @staticmethod
    def _aggregate_verification(
        cycle: Cycle | None,
        ledger: RunLedger | None,
        run_status: RunStatus,
        contract: Any | None = None,
        plan: list[TaskEnvelope] | None = None,
    ) -> RunVerificationSummary:
        """Run the SIP-0096 aggregation over the ledger against the cycle's required set.

        ``plan`` (#1428) is the run's planned task envelopes. A run owes only the declared
        checks its planned task types can produce a subject for
        (``checks_a_run_can_subject``): a framing run emits no source, suite or required
        files, so it owes none of the three the fullstack profile requires and reports them
        as required-but-not-owed instead of `blocked_unverified`. Derived from the PLAN, not
        from what executed — a run that aborted before its qa task still owes `tests_pass`.
        Without a plan the declared set is used as-is (the conservative reading).

        Requiredness comes only from the cycle's explicit ``required_checks``
        declaration, read through the #426 single merge (``resolved_config()``,
        #724) — never inferred (§6.3 / AC#5). An ``execution_overrides``
        declaration is an explicit, recorded create-time operator decision and
        wins over the profile default. Both the results and the required list
        default to empty, so a pre-SIP-0096 cycle or a Phase-1 (throttle-off)
        cycle that *completes* aggregates to an honest `accepted`.

        ``run_status`` supplies the run-level context the pure verdict cannot
        see: only a ``COMPLETED`` run is eligible for `accepted` (#388). A run that
        FAILED/cancelled/paused with no failed check would otherwise fall through to
        `accepted` on zero evidence — the `Status: FAILED` / `Verdict: accepted`
        contradiction — so we pass ``run_succeeded`` and let the choke point resolve
        it to `blocked_unverified`.
        """
        required_check_ids: tuple[str, ...] = ()
        required_not_owed: tuple[str, ...] = ()
        if cycle is not None:
            declared = cycle.resolved_config().get("required_checks")
            if declared:
                required_check_ids = tuple(declared)
        if plan is not None and required_check_ids:
            can_subject = checks_a_run_can_subject(e.task_type for e in plan)
            required_not_owed = tuple(c for c in required_check_ids if c not in can_subject)
            required_check_ids = tuple(c for c in required_check_ids if c in can_subject)
        results = ledger.check_results if ledger else ()
        run_succeeded = run_status is RunStatus.COMPLETED
        # SIP-0098 #508: a bound contract supplies the coverage denominator — every
        # criterion it declares, not just the ones whose checks got dispatched.
        contract_criteria: tuple[str, ...] = ()
        if contract is not None:
            contract_criteria = tuple(contract.criterion_ids())
            results = _stamp_behavioral_criteria(results, contract)
        summary = aggregate_verification(
            results,
            required_check_ids,
            run_succeeded=run_succeeded,
            contract_criteria=contract_criteria,
            required_not_owed=required_not_owed,
        )
        logger.info(
            "Verification integrity: verdict=%s executed=%d passed=%d unverified=%d "
            "required_unmet=%d required_not_owed=%s",
            summary.verdict.value,
            summary.executed_count,
            summary.passed_count,
            len(summary.unverified),
            len(summary.required_unmet),
            ",".join(summary.required_not_owed) or "-",
        )
        return summary

    async def _replay_provenance_for_report(self, cycle: Cycle | None, run) -> Any:
        """SIP-0101 Slice 3.4: provenance for the report marker, else ``None``.

        Marked when the cycle declares replay and this run's workload matches the
        source's — including a run that *failed* mid-replay, which is correct: its
        prefix evidence is still inherited. Best-effort like the report itself;
        never raises.
        """

        try:
            if cycle is None:
                return None
            replay_req = parse_replay_declaration(cycle.execution_overrides or {})
            if replay_req is None:
                return None
            source_run = await self._cycle_registry.get_run(replay_req.source_run_id)
            if run.workload_type != source_run.workload_type:
                return None
            return ReplayProvenance(
                source_run_id=replay_req.source_run_id,
                boundary_index=replay_req.boundary_index,
                compatibility_set=REPLAY_COMPATIBILITY_ELEMENTS,
            )
        except Exception:
            logger.warning("replay provenance resolution failed for report", exc_info=True)
            return None

    async def generate_run_report(
        self,
        cycle_id: str,
        run_id: str,
        run_status: RunStatus,
        cycle: Cycle | None = None,
        plan: list[TaskEnvelope] | None = None,
        ledger: RunLedger | None = None,
        verification_summary: RunVerificationSummary | None = None,
    ) -> None:
        """Generate run_report.md and store as a documentation artifact (D10).

        Best-effort: called from finalize's try/except, failures are logged
        but never affect the run's terminal status.
        """
        if self._cycle_registry is None:
            raise RuntimeError(
                "a run's report is read through the cycle registry, and none was given"
            )
        # Fetch latest run state for gate decisions and artifact refs
        run = await self._cycle_registry.get_run(run_id)
        if cycle is None:
            # A run the box refused ends before its cycle is loaded (#3752).
            cycle = await self._cycle_registry.get_cycle(cycle_id)

        content = build_run_report(
            cycle_id,
            run_id,
            run,
            run_status,
            cycle=cycle,
            plan=plan,
            pulse_report_entries=list(ledger.pulse_entries) if ledger else None,
            verification_summary=verification_summary,
            replay=await self._replay_provenance_for_report(cycle, run),
        )
        content_bytes = content.encode("utf-8")

        # Note: uses direct vault.store() because the report is generated
        # outside of any task context (no TaskEnvelope).
        ref = ArtifactRef(
            artifact_id=f"art_{uuid4().hex[:12]}",
            project_id=cycle.project_id,
            artifact_type="document",
            filename="run_report.md",
            content_hash=sha256(content_bytes).hexdigest(),
            size_bytes=len(content_bytes),
            media_type="text/markdown",
            created_at=datetime.now(UTC),
            cycle_id=cycle_id,
            run_id=run_id,
            metadata={"report_type": "run_report"},
        )

        await self._artifact_vault.store(ref, content_bytes)
        await self._cycle_registry.append_artifact_refs(run_id, (ref.artifact_id,))
        logger.info("Run report generated for %s", run_id)
