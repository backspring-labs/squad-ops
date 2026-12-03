"""A replay an API client asked for, as the store keeps it (SIP-0110 §5au; #3205, the 2.10 plan's
item 9, its second slice).

§0.11's replay wrote its records to a directory on the box that ran it. A replay the runtime runs
is kept by the store instead: the manifest it was frozen with, who asked, and its records once it
settles. Its state says how it ended, and the three endings are kept apart: an experiment that
ran to its end, one the runtime or its agent stopped under, and one that couldn't run. A lesson's
approval may cite only the first.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Any


class ReplayState(StrEnum):
    RUNNING = "running"
    #: Every scheduled authoring ran, and its records are whole. A case that failed its
    #: instrument validity is a record of a completed replay, never a failed one.
    COMPLETED = "completed"
    #: The runtime restarted, or the role's agent was recreated, while it ran. Its records are
    #: whatever was kept, and it says nothing about the lesson: never the model's answer.
    INTERRUPTED = "interrupted"
    #: It couldn't run: the agent refused the task or answered with an error.
    FAILED = "failed"


SETTLED = frozenset({ReplayState.COMPLETED, ReplayState.INTERRUPTED, ReplayState.FAILED})


class ReplayRefused(ValueError):
    """A replay can't be recorded or settled as asked."""


@dataclass(frozen=True)
class ReplayRun:
    replay_id: str
    project_id: str
    #: The principal that asked, as the request's identity named it.
    requested_by: str
    requested_at: datetime
    #: The frozen experiment (``replay.ExperimentManifest.to_dict``): its cases, arms, lessons,
    #: rubric and seed. It never changes after the replay is recorded.
    manifest: Mapping[str, Any]
    state: ReplayState = ReplayState.RUNNING
    records: tuple[Mapping[str, Any], ...] = ()
    settled_at: datetime | None = None
    #: Why it was interrupted or failed. Empty for a running or completed replay.
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "replay_id": self.replay_id,
            "project_id": self.project_id,
            "requested_by": self.requested_by,
            "requested_at": self.requested_at.isoformat(),
            "manifest": dict(self.manifest),
            "state": self.state.value,
            "records": [dict(r) for r in self.records],
            "settled_at": self.settled_at.isoformat() if self.settled_at else None,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ReplayRun:
        settled = data.get("settled_at")
        return cls(
            replay_id=str(data["replay_id"]),
            project_id=str(data["project_id"]),
            requested_by=str(data["requested_by"]),
            requested_at=datetime.fromisoformat(data["requested_at"]),
            manifest=dict(data["manifest"]),
            state=ReplayState(data["state"]),
            records=tuple(dict(r) for r in data.get("records") or ()),
            settled_at=datetime.fromisoformat(settled) if settled else None,
            reason=str(data.get("reason") or ""),
        )


def new_replay_id() -> str:
    return f"rpl_{uuid.uuid4().hex[:16]}"


def begin(
    *,
    project_id: str,
    requested_by: str,
    requested_at: datetime,
    manifest: Mapping[str, Any],
    replay_id: str | None = None,
) -> ReplayRun:
    """A replay as it is recorded before anything runs. Refused without a project, a principal
    or a manifest that names its experiment and cases: a replay nobody asked for, or of nothing,
    is a row an approval could cite."""
    missing = [
        name
        for name, value in (("project_id", project_id), ("requested_by", requested_by))
        if not str(value or "").strip()
    ]
    if missing:
        raise ReplayRefused(f"a replay names its {' and its '.join(missing)}")
    if not manifest.get("experiment_id") or not manifest.get("cases"):
        raise ReplayRefused("a replay's manifest names its experiment and at least one case")
    return ReplayRun(
        replay_id=replay_id or new_replay_id(),
        project_id=project_id,
        requested_by=requested_by,
        requested_at=requested_at,
        manifest=dict(manifest),
    )


def settle(
    run: ReplayRun,
    state: ReplayState,
    *,
    at: datetime,
    records: Sequence[Mapping[str, Any]] = (),
    reason: str = "",
) -> ReplayRun:
    """``run`` as it ended. A replay settles once: one already settled is refused, so a late
    answer from an agent can't turn an interrupted replay into a completed one. An interruption
    or a failure says why, and a completed replay carries no reason."""
    if run.state in SETTLED:
        raise ReplayRefused(f"{run.replay_id} is already {run.state.value}")
    if state not in SETTLED:
        raise ReplayRefused(f"a replay settles as one of {', '.join(sorted(SETTLED))}")
    reason = str(reason or "").strip()
    if state is ReplayState.COMPLETED and reason:
        raise ReplayRefused("a completed replay carries no reason")
    if state is not ReplayState.COMPLETED and not reason:
        raise ReplayRefused(f"a replay that ends {state.value} says why")
    return replace(
        run, state=state, records=tuple(dict(r) for r in records), settled_at=at, reason=reason
    )
