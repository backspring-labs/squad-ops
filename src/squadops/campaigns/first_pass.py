"""The proposals approved on the first pass, with every lesson that would contaminate the figure
left out and named (SIP-0110 §0.11 "The cases"; #3297; the 2.10 plan's item 12).

A lesson drafted from an increment's own backlog item, or replay-checked on it, carries that
item's answer: a proposal on the item supplied with it is no evidence of what the squad worked
out. The owner's ruling of 2026-11-27: keep the cases a lesson is drafted and replay-checked on
apart from the cases it's evaluated on; where they can't be held apart, leave the lesson or the
case out of the measurement it would contaminate, and say which.

**The figure.** Each proposal (its ``proposal_id``) counts once, by its first ruled version: approved
on the first pass when that ruling approved it. A version never ruled isn't counted.

**What's left out,** each with its lesson and reason. A counted proposal whose run was supplied a
lesson that is:
- ``drafted_from_this_item``: an observation the lesson cites came from a cycle of the item;
- ``replay_checked_on_this_item``: a run its approval's replay check names served the item;
- ``drafted_from_unknown``: an observation it cites names no cycle whose item a ledger shows;
- ``replay_cases_unknown``: its approval's replay check names no runs, or one whose item no
  ledger shows;
- ``not_evaluated_apart``: every item its replay check reached is one it was drafted from, so its
  effect was never shown on another item.

An unknown is left out: an observation nobody can vouch for can't show a lesson clean.

**The record** carries the figure after the exclusions, ``n`` after them, and the all-in count
beside it, labelled as never the claim, so a reader sees how far the exclusions moved it.

Pure: ``scripts/dev/campaign_first_pass.py`` reads the records through the runtime API and calls
``first_pass``. Every input is the API's own JSON.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from squadops.cycles.models import GateDecisionValue

#: The approval's replay check names the runs its cases were captured in (#3297), so the items it
#: was checked on are read from the ledgers, never declared.
REPLAY_RUNS_KEY = "runs"


class Exclusion(StrEnum):
    """Why a proposal is left out of the first-pass figure."""

    DRAFTED_FROM_THIS_ITEM = "drafted_from_this_item"
    REPLAY_CHECKED_ON_THIS_ITEM = "replay_checked_on_this_item"
    DRAFTED_FROM_UNKNOWN = "drafted_from_unknown"
    REPLAY_CASES_UNKNOWN = "replay_cases_unknown"
    NOT_EVALUATED_APART = "not_evaluated_apart"


@dataclass(frozen=True)
class LessonItems:
    """The backlog items a lesson's approval rests on. ``None`` where one can't be read."""

    revision_id: str
    approval_id: str
    drafted: frozenset[str] | None
    replay_checked: frozenset[str] | None

    def exclusions(self, item: str | None) -> list[Exclusion]:
        """Each reason a proposal on ``item`` supplied with this lesson is left out."""
        found = []
        if self.drafted is None:
            found.append(Exclusion.DRAFTED_FROM_UNKNOWN)
        elif item is not None and item in self.drafted:
            found.append(Exclusion.DRAFTED_FROM_THIS_ITEM)
        if self.replay_checked is None:
            found.append(Exclusion.REPLAY_CASES_UNKNOWN)
        else:
            if item is not None and item in self.replay_checked:
                found.append(Exclusion.REPLAY_CHECKED_ON_THIS_ITEM)
            if self.drafted is not None and self.replay_checked <= self.drafted:
                found.append(Exclusion.NOT_EVALUATED_APART)
        return found


@dataclass(frozen=True)
class Left:
    """One proposal left out of the figure: its item, its run, the lesson and why."""

    proposal_id: str
    backlog_item: str | None
    run_id: str
    revision_id: str
    reason: Exclusion

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "backlog_item": self.backlog_item,
            "run_id": self.run_id,
            "revision_id": self.revision_id,
            "reason": self.reason.value,
        }


@dataclass(frozen=True)
class FirstPass:
    """The figure, its ``n``, the all-in count beside it, and each proposal left out."""

    campaign_id: str
    approved: int
    ruled: int
    all_in_approved: int
    all_in_ruled: int
    left_out: tuple[Left, ...] = field(default=())

    def to_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "first_pass": {"approved": self.approved, "n": self.ruled},
            "all_in": {
                "approved": self.all_in_approved,
                "n": self.all_in_ruled,
                "note": "every proposal, contaminated ones included: never the claim",
            },
            "left_out": [x.to_dict() for x in self.left_out],
        }


def items_by_cycle(ledgers: Iterable[Sequence[Mapping[str, Any]]]) -> dict[str, frozenset[str]]:
    """Each cycle's backlog items, from Campaign ledgers: a version's own cycle and each cycle
    that carried it (a repair or a retry) serve its item."""
    found: dict[str, set[str]] = {}
    for ledger in ledgers:
        for entry in ledger:
            item = entry.get("backlog_item")
            if not item:
                continue
            cycles = [entry.get("cycle_id")] + [
                c.get("cycle_id") for c in entry.get("cycles") or ()
            ]
            for cycle_id in cycles:
                if cycle_id:
                    found.setdefault(str(cycle_id), set()).add(str(item))
    return {k: frozenset(v) for k, v in found.items()}


def items_by_run(ledgers: Iterable[Sequence[Mapping[str, Any]]]) -> dict[str, frozenset[str]]:
    """Each proposal run's backlog item, from Campaign ledgers: the run a version was submitted
    from, which is where a proposal's replay case is captured."""
    found: dict[str, set[str]] = {}
    for ledger in ledgers:
        for entry in ledger:
            if entry.get("backlog_item") and entry.get("run_id"):
                found.setdefault(str(entry["run_id"]), set()).add(str(entry["backlog_item"]))
    return {k: frozenset(v) for k, v in found.items()}


def lesson_items(
    lessons: Iterable[Mapping[str, Any]],
    observations: Iterable[Mapping[str, Any]],
    by_cycle: Mapping[str, frozenset[str]],
    by_run: Mapping[str, frozenset[str]],
) -> dict[str, LessonItems]:
    """Each approval's items, by approval id, from the lessons route's revisions and their
    approvals. An item set that can't be read whole is ``None``."""
    cycle_of = {str(o["source_id"]): o.get("cycle_id") for o in observations if o.get("source_id")}
    found: dict[str, LessonItems] = {}
    for lesson in lessons:
        drafted = _items(
            [cycle_of.get(str(s)) for s in lesson.get("cited_observations") or ()], by_cycle
        )
        for approval in lesson.get("approvals") or ():
            runs = (approval.get("replay_check") or {}).get(REPLAY_RUNS_KEY) or []
            found[str(approval["approval_id"])] = LessonItems(
                revision_id=str(lesson["revision_id"]),
                approval_id=str(approval["approval_id"]),
                drafted=drafted,
                replay_checked=_items([str(r) for r in runs], by_run) if runs else None,
            )
    return found


def _items(
    keys: Sequence[str | None], table: Mapping[str, frozenset[str]]
) -> frozenset[str] | None:
    """The items ``keys`` name, or ``None`` when there are none or any can't be read."""
    if not keys or any(k is None or k not in table for k in keys):
        return None
    return frozenset().union(*(table[str(k)] for k in keys))


def supplied_to(exposures: Iterable[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """Each lesson a run's exposures supplied, as ``(revision_id, approval_id)``, once each."""
    seen: dict[tuple[str, str], None] = {}
    for exposure in exposures:
        for lesson in (exposure.get("recalled") or {}).get("intervention") or ():
            seen[(str(lesson["revision_id"]), str(lesson["approval_id"]))] = None
    return list(seen)


def first_pass(
    campaign_id: str,
    ledger: Sequence[Mapping[str, Any]],
    exposures_by_run: Mapping[str, Sequence[Mapping[str, Any]]],
    items: Mapping[str, LessonItems],
) -> FirstPass:
    """The Campaign's first-pass figure, from its ledger (submission order), each counted
    proposal's run's exposures, and ``lesson_items``. A supplied lesson whose approval no
    lesson shows is left out as both unknowns."""
    first: dict[str, Mapping[str, Any]] = {}
    for entry in ledger:
        if entry.get("ruling") and entry["proposal_id"] not in first:
            first[entry["proposal_id"]] = entry
    approved = ruled = all_approved = 0
    left: list[Left] = []
    for proposal_id, entry in first.items():
        passed = entry["ruling"].get("decision") == GateDecisionValue.APPROVED.value
        all_approved += passed
        item = entry.get("backlog_item")
        reasons = []
        for revision_id, approval_id in supplied_to(exposures_by_run.get(entry["run_id"], ())):
            known = items.get(approval_id) or LessonItems(revision_id, approval_id, None, None)
            reasons += [(revision_id, why) for why in known.exclusions(item)]
        if reasons:
            left += [
                Left(proposal_id, item, entry["run_id"], revision_id, why)
                for revision_id, why in reasons
            ]
            continue
        ruled += 1
        approved += passed
    return FirstPass(campaign_id, approved, ruled, all_approved, len(first), tuple(left))
