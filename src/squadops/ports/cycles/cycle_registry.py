"""
CycleRegistryPort — abstract interface for cycle and run persistence (SIP-0064 §7.1).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from squadops.cycles.checkpoint import RunCheckpoint
from squadops.cycles.cycle_end import RecordedEnd
from squadops.cycles.failure_records import FailureRecord
from squadops.cycles.models import (
    BindingHold,
    Cycle,
    CycleStatus,
    GateDecision,
    Run,
    RunHalt,
    RunStatus,
)
from squadops.cycles.pulse_models import PulseVerificationRecord
from squadops.cycles.run_loop_summary import RunLoopSummary
from squadops.cycles.verification_integrity import RunVerificationSummary
from squadops.memory.authoring_envelope import CapturedPrompt


class CycleRegistryPort(ABC):
    """Port for cycle and run CRUD, state transitions, and gate decisions."""

    # --- Cycle CRUD ---

    @abstractmethod
    async def create_cycle(self, cycle: Cycle) -> Cycle:
        """Persist a new Cycle and return it."""

    @abstractmethod
    async def create_cycle_for_launch(self, cycle: Cycle, launch_id: str) -> Cycle:
        """Persist a campaign-launched cycle, idempotently by its launch (SIP-0109 §12b).

        The cycle is stored with ``source_launch_id = launch_id``, which is unique. When a cycle
        already carries that launch id, it is returned and nothing is written: a launcher that
        crashed after creating the cycle, or a second launcher on the same intent, finds the
        first one's cycle instead of creating another.

        Raises:
            ValidationError: If the cycle carries no ``campaign_id``, or its id is taken by a
                cycle of another launch.
        """

    @abstractmethod
    async def get_cycle(self, cycle_id: str) -> Cycle:
        """Return a cycle by ID.

        Raises:
            CycleNotFoundError: If the cycle_id is not found.
        """

    @abstractmethod
    async def list_cycles(
        self,
        project_id: str,
        *,
        status: CycleStatus | None = None,
        limit: int = 50,
        offset: int = 0,
        created_before: datetime | None = None,
    ) -> list[Cycle]:
        """List cycles for a project, optionally filtered by status.

        Ordering contract: newest first by ``created_at`` — ``limit``/``offset``
        page over that ordering, so a bounded read returns the most recent
        cycles (#684's inert-detection history walk depends on this).

        ``status`` filters *before* the page (#1891): a bounded read with a status returns the
        newest cycles in that status, never the matches among the newest ``limit`` cycles.

        ``created_before`` anchors that window at a point in time instead of at now
        (#1526): with it, a bounded read returns the cycles most recent *as of* that
        instant. A history walk about a perspective cycle must pass the cycle's own
        ``created_at``, or it reads the newest cycles in the project and finds none of
        the perspective cycle's priors once the project has moved past the limit.
        """

    @abstractmethod
    async def cancel_cycle(self, cycle_id: str, *, by: str) -> None:
        """Mark a cycle as cancelled (no further runs permitted), and record who cancelled it.

        ``by`` names them as a gate decision names who decided it (``gate_attribution``). The
        first cancel's is kept: cancelling a cancelled cycle changes nothing.

        Raises:
            CycleNotFoundError: If the cycle_id is not found.
        """

    # --- Run CRUD ---

    @abstractmethod
    async def create_run(self, run: Run) -> Run:
        """Persist a new Run and return it."""

    @abstractmethod
    async def get_run(self, run_id: str) -> Run:
        """Return a run by ID.

        Raises:
            RunNotFoundError: If the run_id is not found.
        """

    @abstractmethod
    async def list_runs(
        self,
        cycle_id: str,
        *,
        workload_type: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Run]:
        """A cycle's runs in run order, optionally of one workload type. ``limit`` ``None`` is every
        run, as an internal reader needs; the runs route pages with its own (#1976: a default of 50
        silently cut every internal reader's list at 50)."""

    @abstractmethod
    async def list_runs_for_cycles(
        self, cycle_ids: Sequence[str], *, limit_per_cycle: int = 50
    ) -> dict[str, list[Run]]:
        """Each cycle's runs in run order, at most ``limit_per_cycle`` of them, read together.

        What :meth:`list_runs` gives one cycle at a time, for a page of cycles at once (#1976):
        the cycle list read each page's runs one cycle at a time. A cycle with no runs maps
        to an empty list, so every id asked for is a key.
        """

    @abstractmethod
    async def runs_in_status(
        self, statuses: Sequence[RunStatus]
    ) -> tuple[tuple[str, str | None], ...]:
        """Every run in one of ``statuses`` now, in any project and however many there are: its id,
        and its cycle's campaign or ``None``. In the order their cycles were created.

        One reading, with no page: whoever gives the box away reads this, and a run left out is one
        whose services are stopped under it."""

    @abstractmethod
    async def update_run_status(
        self, run_id: str, status: RunStatus, *, failure_reason: str | None = None
    ) -> Run:
        """Transition a run to a new status. Of two transitions at once, the second is judged
        against the status that the first left (#3767).

        ``failure_reason`` (#427) is persisted with the transition when given —
        callers pass it on FAILED so the reason and the status commit together.
        It is stored only on terminal transitions and never overwrites an
        already-recorded reason with None.

        Raises:
            RunNotFoundError: If the run_id is not found.
            IllegalStateTransitionError: If the transition is not legal.
        """

    @abstractmethod
    async def cancel_run(self, run_id: str, *, failure_reason: str | None = None) -> None:
        """Cancel a run.

        ``failure_reason`` says why, where the caller knows (#3875), and commits with the status,
        as :meth:`update_run_status`'s does.

        Raises:
            RunNotFoundError: If the run_id is not found.
            IllegalStateTransitionError: If the run is in a terminal state.
        """

    @abstractmethod
    async def supersede_run(self, run_id: str) -> None:
        """Cancel a run because a new run takes its place in the cycle (#522). Its gate was
        decided after it completed, so unlike :meth:`cancel_run` this takes a completed run.

        Raises:
            RunNotFoundError: If the run_id is not found.
            IllegalStateTransitionError: If the run has failed or is already cancelled.
        """

    @abstractmethod
    async def park_run(self, run_id: str, reason: str) -> bool:
        """Cancel a run that waited at its gate past its bound (SIP-0109 §24bk), completed or not:
        whether it was. A run that a person has decided a gate of is left as it is, and ``False``
        says so. The two are one step, so an accepted decision is never written over (#3767).

        Raises:
            RunNotFoundError: If the run_id is not found.
            IllegalStateTransitionError: If the run has failed or is already cancelled.
        """

    @abstractmethod
    async def append_artifact_refs(self, run_id: str, artifact_ids: tuple[str, ...]) -> Run:
        """Append artifact references to a run record.

        De-duplicates: IDs already present on the run are not re-added.

        Raises:
            RunNotFoundError: If the run_id is not found.
        """

    @abstractmethod
    async def record_binding_hold(self, run_id: str, hold: BindingHold) -> None:
        """Record that ``run_id`` is held on ``hold``'s task's bindings (SIP-0110 §A.3.6, #2178),
        once per ``hold_id``: recording it again changes nothing."""

    @abstractmethod
    async def release_binding_hold(
        self, run_id: str, hold_id: str, *, released_at: datetime, cause: str
    ) -> bool:
        """Release the hold, once: whether this release landed. A hold already released (by a
        re-supply, a cancel, or the Campaign's ruling bound) is left as it was, and ``False``
        tells the caller another release won."""

    @abstractmethod
    async def record_run_halt(self, run_id: str, halt: RunHalt) -> bool:
        """Record that ``run_id`` is halted by an emergency withdrawal (SIP-0110 §A.3.8, #2178),
        once: whether this one landed. A run halted already keeps its first halt."""

    @abstractmethod
    async def record_restart(self, run_id: str, restart_run_id: str) -> bool:
        """Record the run a halted run was restarted as, once: whether this one landed, so a
        halted run is restarted at most once."""

    @abstractmethod
    async def record_gate_decision(self, run_id: str, decision: GateDecision) -> Run:
        """Record a gate decision on a run (T11).

        Validation:
        - gate_name must exist in the Cycle's TaskFlowPolicy.gates
        - Run must not be in a gate-rejected state, i.e. FAILED or CANCELLED
          (RunTerminalError). COMPLETED runs accept gate decisions (SIP-0083 D15).
        - The run's Cycle must not be cancelled (RunTerminalError, #3568): nothing runs after
          its gate, whatever is decided there
        - Conflicting decision raises GateAlreadyDecidedError
        - Same decision is idempotent (no-op, return current Run)

        Raises:
            RunNotFoundError: If the run_id is not found.
            ValidationError: If gate_name is not in the policy.
            RunTerminalError: If the run is in a gate-rejected state (FAILED/CANCELLED), or its
                cycle was cancelled.
            GateAlreadyDecidedError: If a conflicting decision exists.
        """

    # --- Pulse Verification (SIP-0070) ---

    @abstractmethod
    async def record_pulse_verification(self, run_id: str, record: PulseVerificationRecord) -> Run:
        """Persist a pulse verification record for a run.

        Each record is per-suite: contains suite_id + suite_outcome.
        The composite key (run_id, boundary_id, cadence_interval_id,
        suite_id, repair_attempt) uniquely identifies each record.

        Raises:
            RunNotFoundError: If the run_id is not found.
            RunTerminalError: If the run is in a terminal state.
        """

    # --- Verification Summary (SIP-0096 Phase 3) ---

    @abstractmethod
    async def record_run_verification_summary(
        self, run_id: str, summary: RunVerificationSummary
    ) -> None:
        """Persist a run's SIP-0096 verification roll-up (§10), one row per run.

        Written at run finalization, when the run is already terminal — so, unlike
        ``record_pulse_verification``, this does **not** reject a terminal run. It
        upserts: a re-finalize overwrites the prior summary rather than erroring.
        ``summary.verdict`` is the SIP-0096 run verdict, not a ``RunStatus`` (§6.5).

        Raises:
            RunNotFoundError: If the run_id is not found.
        """

    # --- Run summary (SIP-0108 §4.1) ---

    @abstractmethod
    async def record_run_loop_summary(self, run_id: str, summary: RunLoopSummary) -> None:
        """Persist a run's loop facts, one row per run, at finalization (SIP-0108 §4.1).

        Terminal-OK and an upsert, like ``record_run_verification_summary``: the run is
        already terminal when it is written, and a re-finalize supersedes the prior row.

        Raises:
            RunNotFoundError: If the run_id is not found.
        """

    async def get_run_loop_summary(self, run_id: str) -> RunLoopSummary | None:
        """One run's persisted loop facts, or None — a run finalized before SIP-0108's row."""
        return None  # default for adapters predating the row

    # --- Authoring replay envelopes (SIP-0110 §0.11; #2105) ---

    async def record_authoring_envelope(self, run_id: str, envelope: dict[str, Any]) -> bool:
        """Record one authoring seam's replay envelope, as ``AuthoringReplayEnvelope.to_dict()``.

        Idempotent: a duplicate delivery of the same capture (``envelope_id``) is a no-op.
        Returns whether the row is new. Recorded as the reply arrives, while the run runs.

        Raises:
            RunNotFoundError: If the run_id is not found.
        """
        raise NotImplementedError(f"{type(self).__name__} does not record authoring envelopes")

    async def list_authoring_envelopes(self, run_id: str) -> list[dict[str, Any]]:
        """A run's recorded envelopes, in capture order (empty for a run with none)."""
        raise NotImplementedError(f"{type(self).__name__} does not record authoring envelopes")

    async def get_authoring_envelopes(self, envelope_ids: Sequence[str]) -> list[dict[str, Any]]:
        """The recorded envelopes among ``envelope_ids``, in capture order, whichever run each
        belongs to (SIP-0110 §5av; #3205). An id no row holds is simply absent from the answer:
        the caller compares what it asked for with what came back, and names what's missing."""
        raise NotImplementedError(f"{type(self).__name__} does not record authoring envelopes")

    async def list_cycle_prompts(
        self, cycle_id: str, *, limit: int, offset: int
    ) -> list[CapturedPrompt]:
        """A page of the prompts a cycle's runs recorded, newest first, without their text (#3536)."""
        raise NotImplementedError(f"{type(self).__name__} does not record authoring envelopes")

    async def get_cycle_prompt(
        self, cycle_id: str, prompt_id: str
    ) -> tuple[str, dict[str, Any]] | None:
        """One recorded envelope, with the run that recorded it (#3536). ``None`` when no run of
        this cycle did, whatever other cycle holds it."""
        raise NotImplementedError(f"{type(self).__name__} does not record authoring envelopes")

    @abstractmethod
    async def get_run_verification_summary(self, run_id: str) -> RunVerificationSummary | None:
        """One run's persisted verification roll-up, or None (#682 waiver validation)."""
        return None  # default for adapters predating the getter

    @abstractmethod
    async def list_run_verification_summaries(self, cycle_id: str) -> list[RunVerificationSummary]:
        """Return the persisted verification summaries for a cycle's runs (SIP-0096 §10).

        One entry per run that recorded a summary (runs without one — e.g. still
        running — are omitted). Feeds the derive-on-read ``CycleOutcome`` roll-up
        (``aggregate_cycle_outcome``). Order is by run_number; the roll-up is
        order-independent. Returns an empty list for an unknown or run-less cycle.
        """

    # --- Failure records (SIP-0109 §14, #1710) ---

    @abstractmethod
    async def record_failure_records(
        self, cycle_id: str, last_run_id: str, records: tuple[FailureRecord, ...]
    ) -> int:
        """Append one ending's failure records as one set, atomically, and return its index.

        Append-only: each ending of the cycle appends a set (a resumed run ends the cycle
        again), and the latest set is the cycle's. A set with no records is written too: it is
        what distinguishes "recorded, no failures" from "never recorded".

        Raises:
            CycleNotFoundError: If the cycle_id is not found.
        """

    @abstractmethod
    async def get_failure_records(self, cycle_id: str) -> tuple[FailureRecord, ...] | None:
        """The cycle's latest failure-record set; ``()`` when it recorded none, ``None`` when no
        set was ever written (a cycle that ended before the records existed)."""

    @abstractmethod
    async def record_cycle_end(self, end: RecordedEnd) -> int:
        """Append one ending of the cycle and return its index (SIP-0109 §12a, #1803).

        Append-only: a resumed run that ends the cycle again appends another, and the latest is
        the cycle's.

        Raises:
            CycleNotFoundError: If the cycle_id is not found.
        """

    @abstractmethod
    async def get_cycle_end(self, cycle_id: str) -> RecordedEnd | None:
        """The cycle's latest recorded ending, or ``None`` when it recorded none (a cycle in
        flight, or one that ended before endings were recorded)."""

    @abstractmethod
    async def get_cycle_ends(self, cycle_ids: Sequence[str]) -> dict[str, RecordedEnd]:
        """Each cycle's latest recorded ending, in one read; a cycle that recorded none is absent
        (#3201: a page of cycles reads its status from its endings without a query per cycle)."""

    # --- Checkpoint (SIP-0079) ---

    @abstractmethod
    async def save_checkpoint(
        self, checkpoint: RunCheckpoint, max_keep: int = 5, retain: bool = False
    ) -> None:
        """Persist a run checkpoint, pruning older checkpoints beyond max_keep.

        ``retain=True`` marks a workload-boundary checkpoint (SIP-0101 Slice 2):
        it is excluded from pruning permanently, so the boundaries a replay
        would restore from survive runs longer than ``max_keep`` tasks.
        Unretained pruning behavior is unchanged.
        """

    @abstractmethod
    async def get_latest_checkpoint(self, run_id: str) -> RunCheckpoint | None:
        """Return the latest checkpoint for a run, or None if no checkpoints exist."""

    @abstractmethod
    async def list_checkpoints(self, run_id: str) -> list[RunCheckpoint]:
        """Return all checkpoints for a run, ordered by checkpoint_index ascending."""
