"""Cross-Cycle Memory's store (SIP-0110 §0.2, §0.8; the 2.2 plan's D13).

Phase 1's records live in Postgres beside the cycle registry, behind this port, with an
in-memory adapter for tests. It was never SIP-042's ``MemoryPort``, each agent's own semantic
store (retired in 2.5, #2184): recall and the projections run in the runtime API, and Phase 1's
recall is exact filtering that needs no embedding. It holds the observations (3a), and
the lessons, their approvals, each unit's pinned snapshot, each consuming task's exposure (3c), and
each exposure's assessments (3d).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime

from squadops.memory.annotation import Annotation
from squadops.memory.assessment import Assessment
from squadops.memory.chat import ChatExposure
from squadops.memory.cycle_bindings import CycleBinding
from squadops.memory.exposures import Exposure
from squadops.memory.lessons import Approval, PatternRevision, Snapshot, UnitKind
from squadops.memory.observations import Observation, ObservationSource
from squadops.memory.records import PinnedInstruction
from squadops.memory.replay_runs import ReplayRun


class SnapshotMoved(RuntimeError):
    """A re-binding written over a snapshot that changed since it was read: another re-binding
    landed first. Nothing was written; the caller re-reads and decides (#2179)."""


class RecordIncompatible(ValueError):
    """A stored record this code cannot read: written by a newer version, or damaged. Recall
    reports it as its own outcome (§0.8), never as nothing eligible."""


class CrossCycleMemoryStorePort(ABC):
    @abstractmethod
    async def record_observations(self, observations: Sequence[Observation]) -> int:
        """Store each observation not already stored (by ``source_id``), and return how many were
        new. Projecting a source record again adds nothing (§0.3)."""

    @abstractmethod
    async def list_observations(
        self, project_id: str, *, source: ObservationSource | None = None
    ) -> list[Observation]:
        """A project's observations, oldest first by ``observed_at``, then ``source_id``."""

    @abstractmethod
    async def record_annotation(self, annotation: Annotation) -> bool:
        """Store a proposed annotation beside its observation (§0.4, #2160), once per
        ``annotation_id``; the observation itself is never touched. Returns whether it was new.
        Raises ``KeyError`` for an observation the store does not hold."""

    @abstractmethod
    async def record_annotation_review(self, reviewed: Annotation) -> None:
        """Store an annotation's review. The first review stands: a second never rewrites who or
        when. Raises ``KeyError`` for an annotation the store does not hold."""

    @abstractmethod
    async def list_annotations(self, project_id: str) -> list[Annotation]:
        """A project's annotations, reviewed or not, oldest first."""

    @abstractmethod
    async def record_revision(self, revision: PatternRevision) -> bool:
        """Store a lesson's revision. Revisions are immutable: a second write of the same
        ``revision_id`` is refused when its content differs, and a no-op when it is the same.
        Returns whether it was new."""

    @abstractmethod
    async def list_revisions(self, project_id: str) -> list[PatternRevision]:
        """A project's revisions, by pattern and revision number."""

    @abstractmethod
    async def record_approval(self, approval: Approval) -> bool:
        """Store an approval; a second write of the same ``approval_id`` is a no-op."""

    @abstractmethod
    async def record_revocation(self, revoked: Approval) -> None:
        """Store an approval's revocation (``squadops.memory.approval.revoke``: when, by whom and
        why). Units admitted later pin without it (§0.7). An approval revoked once stays so."""

    @abstractmethod
    async def list_approvals(self, project_id: str) -> list[Approval]:
        """The approvals of a project's revisions, revoked ones included, oldest first."""

    @abstractmethod
    async def record_replay(self, run: ReplayRun) -> bool:
        """Store a replay as it begins (``squadops.memory.replay_runs.begin``); a second write
        of the same ``replay_id`` is a no-op. Returns whether it was new."""

    @abstractmethod
    async def record_replay_settled(self, settled: ReplayRun) -> bool:
        """Store how a replay ended (``replay_runs.settle``): its state, records, when and why.
        Only a replay still running is settled, and the first settlement stands. Returns whether
        this one was it. Raises ``KeyError`` for a replay the store doesn't hold."""

    @abstractmethod
    async def get_replay(self, replay_id: str) -> ReplayRun | None:
        """The replay, or ``None``."""

    @abstractmethod
    async def list_replays(self, project_id: str) -> list[ReplayRun]:
        """A project's replays, settled or not, oldest first."""

    @abstractmethod
    async def list_running_replays(self) -> list[ReplayRun]:
        """Every replay still recorded as running, across projects, oldest first: what a
        restarted runtime settles as interrupted."""

    @abstractmethod
    async def record_snapshot(self, snapshot: Snapshot) -> Snapshot:
        """Store a unit's pin, once: if the unit already pinned, that snapshot is returned and
        this one is dropped, so a restart reproduces the original (§0.7)."""

    @abstractmethod
    async def get_snapshot(self, unit_kind: UnitKind, unit_id: str) -> Snapshot | None:
        """The snapshot a unit pinned, or ``None`` for a unit that has not. Raises
        :class:`RecordIncompatible` for a stored pin this code cannot read."""

    @abstractmethod
    async def record_cycle_bindings(
        self,
        cycle_id: str,
        unit_kind: str,
        unit_id: str,
        entries: Sequence[PinnedInstruction],
        bound_at: datetime,
    ) -> None:
        """Store a campaign cycle's own bindings of these pinned instructions (SIP-0110 §5ad), one
        per record and revision, each written once: an entry for a revision the cycle already holds
        is left as it is. So writers never read each other's entries, and an entry a dispatch may
        have been handed never changes. A re-binding stores its revision's entries before its
        snapshot names that revision, so a dispatch reading either revision finds its own."""

    @abstractmethod
    async def get_cycle_binding(self, cycle_id: str) -> CycleBinding | None:
        """A campaign cycle's bindings, or ``None`` for a cycle that recorded none. Raises
        :class:`RecordIncompatible` for a stored binding this code cannot read."""

    @abstractmethod
    async def rebind_snapshot(self, snapshot: Snapshot) -> None:
        """Store ``snapshot`` over its unit's, if the stored one is the same pin at the version just
        before it (``snapshot.version - 1``): a re-binding (Appendix A §3.7; #2179), or the pin's
        own settle (#2545). Raises :class:`SnapshotMoved` when another write landed since its writer
        read the snapshot, and ``KeyError`` for a unit that pinned none."""

    @abstractmethod
    def dispatch_turn(
        self, unit_kind: UnitKind, unit_id: str, *, wait_seconds: float | None = None
    ) -> AbstractAsyncContextManager[None]:
        """The unit's dispatch turn (#2545, ``squadops.memory.dispatch_turns``). A dispatch holds it
        from reading what it is handed to recording its exposure. A change to what the unit's
        dispatches are handed (a re-binding, a task instruction added after admission) holds it
        from its check of the exposures to its write. Raises ``DispatchTurnUnavailable`` when the
        turn isn't given within ``wait_seconds`` (a change's bound), or the dispatch's bound."""

    @abstractmethod
    async def list_snapshots_holding(self, approval_id: str) -> list[Snapshot]:
        """The pinned snapshots that carry ``approval_id``: the units a revocation names."""

    @abstractmethod
    async def list_snapshots_pinning(self, record_id: str) -> list[Snapshot]:
        """The pinned snapshots that carry a revision of project instruction ``record_id``: the
        units its emergency withdrawal names (Appendix A §3.8; #2179)."""

    @abstractmethod
    async def record_exposure(self, exposure: Exposure) -> bool:
        """Store an exposure, once per authoring invocation (``exposure_id``: the run, the task and
        its attempt, §0.2); composing the task again adds nothing, and dispatching it again adds
        that attempt's. Returns whether it was new."""

    @abstractmethod
    async def list_exposures(self, run_id: str) -> list[Exposure]:
        """A run's exposures, by task and then attempt."""

    @abstractmethod
    async def get_exposure(self, exposure_id: str) -> Exposure | None:
        """One exposure, or ``None``."""

    @abstractmethod
    async def list_project_exposures(self, project_id: str) -> list[Exposure]:
        """A project's exposures, oldest first."""

    @abstractmethod
    async def record_chat_exposure(self, exposure: ChatExposure) -> bool:
        """Store a chat turn's exposure, once per session and message (Appendix A §3.6; #2180).
        Returns whether it was new."""

    @abstractmethod
    async def list_chat_exposures(self, session_id: str) -> list[ChatExposure]:
        """A chat session's exposures, oldest first."""

    @abstractmethod
    async def list_chat_exposures_supplying(self, record_id: str) -> list[ChatExposure]:
        """The chat turns whose context supplied ``record_id``, any revision, oldest first (#2182)."""

    @abstractmethod
    async def record_assessment(self, assessment: Assessment) -> bool:
        """Store an assessment; append-only, so a reassessment is a new record (§0.10). Returns
        whether it was new."""

    @abstractmethod
    async def list_assessments(self, project_id: str) -> list[Assessment]:
        """A project's assessments, oldest first."""
