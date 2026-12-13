"""The plan gate's review packet (#950; SIP-0093 §15a, its PR 93.4): pure markdown assembly.

The plan gate handed a reviewer a pile of framing artifacts and no synthesis. What would change a
reviewer's vote (two probes where the last revision had five, an endpoint no probe reaches, a plan
with no QA task, a plan authored by one role because every proposal failed) was stated nowhere,
and a reviewer without a terminal could not find it.

The packet has a fixed schema, owned here and never by the role whose plan it presents:
- **derived** sections are computed from the framing artifacts: the interface at a glance, the
  verification coverage (covered and uncovered, by endpoint), the task breakdown, how the plan was
  authored, and the delta from the previous revision. A derived section is a fact;
- **authored** sections quote what an author wrote and name the artifact it is in: what is built,
  the decisions taken, and the open questions and deferrals. An authored section is a claim, and
  says whose;
- a section that can't be computed says so and why, never renders empty: a packet with no
  coverage section because coverage was complete reads differently from one whose manifest
  couldn't be read.

The gate package's primary artifacts (the canonical plan, its merge decisions and the authoring
brief) are named first, and the rest of the framing run's artifacts after them, as intermediate
evidence. A plan whose every proposal failed opens with an operator warning.

Like ``run_report_builder``, this module only formats: the gate fetches the artifacts, calls
:func:`build_plan_review_packet` and stores what it returns.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import yaml

from squadops.cycles.implementation_plan import ImplementationPlan
from squadops.cycles.merge_decisions import MergeDecisions
from squadops.cycles.plan_authoring_brief import PlanAuthoringBrief
from squadops.stacks.scaffold import InterfaceManifest
from squadops.stacks.scaffold_coverage import derive_scaffold_coverage
from squadops.tasks.task_types import authors_qa_suite

#: The artifact the packet is stored as, and its file name.
PACKET_FILENAME = "plan_review_packet.md"
#: The gate package's primary artifacts (SIP-0093 PR 93.4), in the order a reviewer reads them.
PRIMARY_ARTIFACTS = (
    "implementation_plan.yaml",
    "merge_decisions.yaml",
    "plan_authoring_brief.yaml",
)
#: ``merge_decisions.yaml``'s reason when every proposal failed and one role authored the plan.
ALL_PROPOSALS_FAILED = "all_proposals_failed"


@dataclass(frozen=True)
class PacketArtifact:
    """One of the framing run's artifacts, as the packet names it."""

    filename: str
    artifact_id: str
    artifact_type: str


@dataclass(frozen=True)
class PacketRevision:
    """What a revision of the framing holds, as the packet reads it: each artifact's text, or
    ``None`` where the run wrote none."""

    plan_yaml: str | None = None
    manifest_yaml: str | None = None
    merge_decisions_yaml: str | None = None
    brief_yaml: str | None = None
    #: The lead's ``planning_artifact.md`` (``governance.review_plan``): its readiness and its
    #: synthesis sections, the packet's authored judgment (#950).
    planning_artifact_md: str | None = None


@dataclass(frozen=True)
class PacketInputs:
    cycle_id: str
    run_id: str
    gate_name: str
    current: PacketRevision
    artifacts: Sequence[PacketArtifact] = ()
    #: The revision this one replaced, and what it was (``"returned for revision"``, ``"re-rolled
    #: after plan validation"``), or ``None`` for a first framing.
    previous: PacketRevision | None = None
    previous_kind: str | None = None


@dataclass(frozen=True)
class _Read:
    """One artifact parsed, or why it couldn't be."""

    value: Any = None
    why_not: str | None = None


@dataclass
class _Packet:
    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def section(self, title: str, source: str) -> None:
        self.lines += ["", f"## {title}", f"*{source}*", ""]


@dataclass(frozen=True)
class PlanReviewPacket:
    """The packet's markdown, and the operator warnings it opens with (the gate's event carries
    them too)."""

    markdown: str
    warnings: tuple[str, ...]


def build_plan_review_packet(inputs: PacketInputs) -> PlanReviewPacket:
    """The plan gate's review packet for ``inputs``. Pure: no I/O, the same inputs give the same
    bytes."""
    plan = _parse(inputs.current.plan_yaml, "implementation_plan.yaml", _plan)
    manifest = _parse(inputs.current.manifest_yaml, "interface_manifest.yaml", _manifest)
    merge = _parse(inputs.current.merge_decisions_yaml, "merge_decisions.yaml", _merge)
    brief = _parse(inputs.current.brief_yaml, "plan_authoring_brief.yaml", _brief)

    packet = _Packet()
    _authoring_warning(packet, merge)
    _lead_synthesis(packet, inputs.current.planning_artifact_md)
    _what_is_built(packet, brief)
    _gate_package(packet, inputs.artifacts)
    _interface(packet, manifest)
    _coverage(packet, manifest)
    _tasks(packet, plan)
    _authoring(packet, merge)
    _decisions(packet, manifest)
    _open_questions(packet, brief, manifest)
    _delta(packet, inputs, plan, manifest)

    head = [
        "# Plan review packet",
        "",
        f"- **Cycle:** {inputs.cycle_id}",
        f"- **Run:** {inputs.run_id}",
        f"- **Gate:** {inputs.gate_name}",
        "",
        "Each section says where it comes from. A *derived* section is computed from the framing "
        "artifacts and is a fact; an *authored* section quotes what an author wrote and is a "
        "claim. A section that couldn't be computed says why.",
    ]
    if packet.warnings:
        head += ["", "## Operator warnings", ""] + [f"- **{w}**" for w in packet.warnings]
    return PlanReviewPacket("\n".join(head + packet.lines) + "\n", tuple(packet.warnings))


# --- reading ------------------------------------------------------------------------------------


def _parse(text: str | None, name: str, parse: Callable[[str], Any]) -> _Read:
    if text is None:
        return _Read(why_not=f"the framing run wrote no {name}")
    try:
        return _Read(parse(text))
    except Exception as e:  # noqa: BLE001 - every parser's refusal is the section's reason
        return _Read(why_not=f"{name} couldn't be read: {type(e).__name__}: {e}")


def _plan(text: str) -> Any:
    return ImplementationPlan.from_yaml(text)


def _manifest(text: str) -> Any:
    return InterfaceManifest.from_yaml(text)


def _merge(text: str) -> Any:
    return MergeDecisions.from_yaml(text)


def _brief(text: str) -> Any:
    return PlanAuthoringBrief.from_yaml(text)


def _unavailable(packet: _Packet, read: _Read) -> bool:
    if read.why_not is not None:
        packet.lines.append(f"Not computed: {read.why_not}.")
        return True
    return False


def _bullets(packet: _Packet, items: Sequence[str], none: str) -> None:
    packet.lines += [f"- {i}" for i in items] if items else [none]


# --- sections -----------------------------------------------------------------------------------


def _authoring_warning(packet: _Packet, merge: _Read) -> None:
    m = merge.value
    if m is not None and m.sole_author_reason == ALL_PROPOSALS_FAILED:
        failed = ", ".join(f"{p.role} ({p.failure_reason})" for p in m.missing_proposals)
        packet.warnings.append(
            "Every role's proposal failed, and the plan was authored by one role alone "
            f"(sole_author_reason: all_proposals_failed). Failed: {failed or 'none recorded'}"
        )


#: The lead's synthesis sections (``task_type.governance.review_plan``), in the order shown.
LEAD_SECTIONS = ("What is being built", "Why this decomposition", "Deferred and open")


def _lead_synthesis(packet: _Packet, planning_artifact: str | None) -> None:
    """The lead's judgment on the plan (#950: the synthesis is the lead's, the schema the
    framework's): its readiness recommendation and its three sections, quoted. A section the
    review didn't write says so."""
    packet.section(
        "The lead's synthesis", "Authored: the lead's plan review (planning_artifact.md)"
    )
    if planning_artifact is None:
        packet.lines.append("Not computed: the framing run wrote no planning_artifact.md.")
        return
    head, body = _frontmatter(planning_artifact)
    if head:
        packet.lines.append(
            "**Readiness:** "
            + ", ".join(f"{k} {head[k]}" for k in ("readiness", "sufficiency_score",
                                                    "blocker_unknowns") if k in head)
        )  # fmt: skip
    sections = _sections(body)
    for name in LEAD_SECTIONS:
        packet.lines += ["", f"### {name}", ""]
        text = sections.get(name.lower(), "").strip()
        packet.lines.append(text or f"Not written: the lead's review has no `## {name}` section.")


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """``text``'s YAML frontmatter and its body; no frontmatter, or one that isn't a mapping,
    reads as none."""
    match = re.match(r"\A---\n(.*?)\n---\n?(.*)\Z", text, re.S)
    if not match:
        return {}, text
    try:
        head = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return {}, match.group(2)
    return (head if isinstance(head, dict) else {}), match.group(2)


def _sections(body: str) -> dict[str, str]:
    """Each ``## `` section of ``body``, by its heading in lower case."""
    found: dict[str, str] = {}
    for part in re.split(r"^## ", body, flags=re.M)[1:]:
        heading, _, text = part.partition("\n")
        found.setdefault(heading.strip().lower(), text)
    return found


def _what_is_built(packet: _Packet, brief: _Read) -> None:
    packet.section("What is being built", "Authored: the brief's objective summary "
                   "(plan_authoring_brief.yaml)")  # fmt: skip
    if not _unavailable(packet, brief):
        packet.lines.append(brief.value.objective_summary.strip() or "The brief states none.")


def _gate_package(packet: _Packet, artifacts: Sequence[PacketArtifact]) -> None:
    packet.section("The gate package", "Derived: the framing run's artifacts")
    by_name = {a.filename: a for a in artifacts}
    packet.lines.append("**Primary**, read first:")
    for name in PRIMARY_ARTIFACTS:
        held = by_name.get(name)
        packet.lines.append(
            f"- `{name}`: {held.artifact_id}" if held else f"- `{name}`: not written by this run"
        )
    rest = sorted(
        (a for a in artifacts if a.filename not in PRIMARY_ARTIFACTS), key=lambda a: a.filename
    )
    packet.lines += ["", "**Intermediate evidence:**"]
    _bullets(packet, [f"`{a.filename}`: {a.artifact_id}" for a in rest], "- none")


def _interface(packet: _Packet, manifest: _Read) -> None:
    packet.section("Interface at a glance", "Derived: interface_manifest.yaml")
    if _unavailable(packet, manifest):
        return
    m = manifest.value
    packet.lines.append(f"**Endpoints ({len(m.api.endpoints)}):**")
    _bullets(
        packet,
        [
            f"`{e.method} {e.path}`" + (f": {e.summary}" if e.summary else "")
            for e in m.api.endpoints
        ],
        "- none declared",
    )
    packet.lines += ["", f"**Entities ({len(m.entities)}):**"]
    _bullets(
        packet,
        [f"`{e.name}`: {', '.join(f.name for f in e.fields) or 'no fields'}" for e in m.entities],
        "- none declared",
    )
    packet.lines += ["", f"**Pages ({len(m.frontend.routes)}):**"]
    _bullets(packet, [f"`{r.path}`: {r.view}" for r in m.frontend.routes], "- none declared")


def _coverage(packet: _Packet, manifest: _Read) -> None:
    packet.section(
        "Verification coverage",
        "Derived: each declared endpoint against the probes and slots the scaffold emits for it "
        "(stacks.scaffold_coverage)",
    )
    if _unavailable(packet, manifest):
        return
    try:
        coverage = derive_scaffold_coverage(manifest.value)
    except Exception as e:  # noqa: BLE001 - why the coverage couldn't be derived is the section
        packet.lines.append(f"Not computed: {type(e).__name__}: {e}.")
        return
    packet.lines.append(
        f"{len(coverage.covered)} of {coverage.declared} declared endpoints are covered."
    )
    packet.lines += ["", "**Uncovered:**"]
    _bullets(packet, [e.describe() for e in coverage.uncovered], "- none")
    packet.lines += ["", "**Covered:**"]
    _bullets(packet, [e.describe() for e in coverage.covered], "- none")


def _tasks(packet: _Packet, plan: _Read) -> None:
    packet.section("Task breakdown", "Derived: implementation_plan.yaml")
    if _unavailable(packet, plan):
        return
    p = plan.value
    by_role = Counter(t.role for t in p.tasks)
    packet.lines.append(
        f"{len(p.tasks)} tasks: "
        + ", ".join(f"{role} {n}" for role, n in sorted(by_role.items()))
        + f". The plan's summary declares {p.summary.total_dev_tasks} development and "
        f"{p.summary.total_qa_tasks} QA tasks."
    )
    if not _qa(p):
        packet.lines.append("**No task of the plan writes the QA suite.**")
    packet.lines.append("")
    _bullets(
        packet,
        [f"{t.task_index}. {t.task_type} ({t.role}): {t.focus}"
         + (f" — after {', '.join(map(str, t.depends_on))}" if t.depends_on else "")
         for t in p.tasks],
        "- no task",
    )  # fmt: skip


def _authoring(packet: _Packet, merge: _Read) -> None:
    packet.section("How the plan was authored", "Derived: merge_decisions.yaml")
    if _unavailable(packet, merge):
        return
    m = merge.value
    mode = m.authoring_mode + (f" ({m.sole_author_reason})" if m.sole_author_reason else "")
    packet.lines += [
        f"- **Mode:** {mode}",
        f"- **Proposals:** {m.proposal_completeness}",
    ]
    packet.lines += [
        f"- **Missing proposal:** {p.role}: {p.failure_reason}" for p in m.missing_proposals
    ]
    actions = Counter(t.merge_action for t in m.canonical_tasks)
    if actions:
        packet.lines.append(
            "- **Merge actions:** " + ", ".join(f"{a} {n}" for a, n in sorted(actions.items()))
        )
    if m.brief_conflicts_disposition:
        packet.lines.append(f"- **Brief conflicts:** {len(m.brief_conflicts_disposition)}")
    if m.operator_notes.strip():
        packet.lines.append(f"- **Operator notes:** {m.operator_notes.strip()}")


def _decisions(packet: _Packet, manifest: _Read) -> None:
    packet.section("Decisions taken", "Authored: the manifest's design decisions "
                   "(interface_manifest.yaml)")  # fmt: skip
    if _unavailable(packet, manifest):
        return
    taken = [d for d in manifest.value.decisions if not d.unresolved]
    _bullets(
        packet,
        [f"**{d.id}:** {d.choice}" + (f" (warrant: {d.warrant})" if d.warrant else "")
         for d in taken],
        "The manifest records no decision.",
    )  # fmt: skip


def _open_questions(packet: _Packet, brief: _Read, manifest: _Read) -> None:
    packet.section(
        "Open questions and deferrals",
        "Authored: the brief's open questions and scope cuts, and the manifest's unresolved "
        "decisions",
    )
    items: list[str] = []
    if brief.value is not None:
        items += [f"(brief) {q}" for q in brief.value.open_questions]
        items += [f"(deferred, brief) {c}" for c in brief.value.scope_cuts]
    else:
        items.append(f"The brief couldn't be read: {brief.why_not}")
    if manifest.value is not None:
        items += [
            f"(manifest) {d.id}: {d.question}" for d in manifest.value.decisions if d.unresolved
        ]
    else:
        items.append(f"The manifest couldn't be read: {manifest.why_not}")
    _bullets(packet, items, "None stated.")


def _delta(packet: _Packet, inputs: PacketInputs, plan: _Read, manifest: _Read) -> None:
    packet.section("Delta from the previous revision", "Derived: this framing against the one it "
                   "replaced")  # fmt: skip
    if inputs.previous is None:
        packet.lines.append("This is the first framing of the cycle: there is nothing to compare.")
        return
    packet.lines.append(f"The previous revision was {inputs.previous_kind or 'replaced'}.")
    before_plan = _parse(inputs.previous.plan_yaml, "implementation_plan.yaml", _plan)
    before_manifest = _parse(inputs.previous.manifest_yaml, "interface_manifest.yaml", _manifest)
    rows: list[str] = []
    if plan.value is not None and before_plan.value is not None:
        rows.append(f"tasks {len(before_plan.value.tasks)} → {len(plan.value.tasks)}")
        rows.append(f"tasks writing the QA suite {_qa(before_plan.value)} → {_qa(plan.value)}")
    else:
        rows.append(f"tasks: not compared ({before_plan.why_not or plan.why_not})")
    if manifest.value is not None and before_manifest.value is not None:
        now = {f"{e.method} {e.path}" for e in manifest.value.api.endpoints}
        then = {f"{e.method} {e.path}" for e in before_manifest.value.api.endpoints}
        rows.append(f"endpoints {len(then)} → {len(now)}")
        rows += [f"endpoint added: `{e}`" for e in sorted(now - then)]
        rows += [f"endpoint removed: `{e}`" for e in sorted(then - now)]
        rows.append(
            f"covered endpoints {_covered(before_manifest.value)} → {_covered(manifest.value)}"
        )
    else:
        rows.append(f"interface: not compared ({before_manifest.why_not or manifest.why_not})")
    _bullets(packet, rows, "- no difference read")


def _qa(plan: Any) -> int:
    """The plan's tasks that write the QA suite (``TaskType.authors_qa_suite``)."""
    return sum(1 for t in plan.tasks if authors_qa_suite(t.task_type))


def _covered(manifest: Any) -> str:
    try:
        coverage = derive_scaffold_coverage(manifest)
    except Exception as e:  # noqa: BLE001 - said in the row, never read as zero
        return f"unread ({type(e).__name__})"
    return f"{len(coverage.covered)}/{coverage.declared}"


def authoring_facts(merge_decisions_yaml: str | None) -> dict[str, Any]:
    """How the plan was authored, as the plan gate's ``workload.plan_authored`` event carries it
    (SIP-0093 PR 93.4's metrics): its mode and, alone, why; its proposals' completeness and the
    roles whose proposal is missing; how many brief conflicts the merge disposed of; and, for a
    multi-role plan, whether a role other than development contributed a task development didn't
    propose (the M2→M3 gate's C1). ``authoring_mode`` is ``"unread"``, with why, where the merge
    decisions are missing or can't be read: never counted as either mode."""
    read = _parse(merge_decisions_yaml, "merge_decisions.yaml", _merge)
    if read.value is None:
        return {"authoring_mode": "unread", "why": read.why_not}
    m = read.value
    return {
        "authoring_mode": m.authoring_mode,
        "sole_author_reason": m.sole_author_reason,
        "proposal_completeness": m.proposal_completeness,
        "missing_roles": sorted(p.role for p in m.missing_proposals),
        "brief_conflicts": len(m.brief_conflicts_disposition),
        "non_development_contribution": m.authoring_mode == "multi_role"
        and any(t.proposed_by and "development" not in t.proposed_by for t in m.canonical_tasks),
    }
