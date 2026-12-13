"""The plan gate's review packet (#950; SIP-0093 §15a, PR 93.4).

Built from the 1.x authored framing's own artifacts (``tests/fixtures/authored_v4``), the merge
tests' brief, and merge decisions the merger itself writes. The packet is what a reviewer reads at
the plan gate; the gate's wiring is in ``test_plan_review_tier_wiring.py``.

What bugs would these catch? A fact that changes a reviewer's vote stated nowhere (an endpoint no
probe reaches, a plan with no task writing the QA suite, a plan one role wrote because every
proposal failed); a derived section empty where it couldn't be computed, so a reviewer reads "no
coverage gap" off a manifest nobody could read; an authored claim presented as a fact; the gate
package's primary artifacts mixed with the intermediate evidence.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from squadops.cycles.plan_review_packet import (
    PacketArtifact,
    PacketInputs,
    PacketRevision,
    build_plan_review_packet,
)
from tests.fixtures.merge_decisions import merge_decisions_yaml, sole_author_merge_decisions_yaml
from tests.unit.capabilities.test_merge_plan_handler import _BRIEF_YAML

pytestmark = [pytest.mark.domain_orchestration]

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "authored_v4"
PLAN = (_FIXTURES / "implementation_plan.yaml").read_text()
MANIFEST = (_FIXTURES / "interface_manifest.yaml").read_text()
ARTIFACTS = (
    PacketArtifact("technical_design.md", "art_td", "document"),
    PacketArtifact("merge_decisions.yaml", "art_merge", "merge_decisions"),
    PacketArtifact("implementation_plan.yaml", "art_plan", "control_implementation_plan"),
    PacketArtifact("plan_authoring_brief.yaml", "art_brief", "plan_authoring_brief"),
)


def _packet(current: PacketRevision, **inputs):
    return build_plan_review_packet(
        PacketInputs("cyc_1", "run_2", "progress_plan_review", current, ARTIFACTS, **inputs)
    )


def _section(markdown: str, title: str) -> str:
    """One section's body, from its heading to the next."""
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", markdown, re.M | re.S)
    assert match, title
    return match.group(1)


_WHOLE = PacketRevision(PLAN, MANIFEST, merge_decisions_yaml(), _BRIEF_YAML)


def test_the_packet_states_what_a_reviewer_votes_on_each_from_where_it_comes():
    """#950's measured roll: the probes, the endpoints none reaches, the QA tasks and the plan's
    authoring were each found by hand. Each is now a section, derived or authored, saying which."""
    packet = _packet(_WHOLE)
    md = packet.markdown

    assert packet.warnings == ()
    assert "*Authored: the brief's objective summary" in md
    assert "User-CRUD API with duplicate-join 409 handling." in _section(md, "What is being built")
    package = _section(md, "The gate package")
    # primary first, in the reading order, then the rest as intermediate evidence
    assert (
        package.index("`implementation_plan.yaml`: art_plan")
        < package.index("`merge_decisions.yaml`: art_merge")
        < package.index("`plan_authoring_brief.yaml`: art_brief")
        < package.index("**Intermediate evidence:**\n- `technical_design.md`: art_td")
    )
    interface = _section(md, "Interface at a glance")
    assert "**Endpoints (5):**" in interface and "`POST /runs/{run_id}/leave`" in interface
    coverage = _section(md, "Verification coverage")
    assert "5 of 5 declared endpoints are covered." in coverage
    assert "- POST /runs/{run_id}/join: 1 slot(s), 1 probe(s)" in coverage
    tasks = _section(md, "Task breakdown")
    assert "12 tasks: dev 9, qa 3." in tasks
    assert "- 9. qa.test (qa): backend test suite verification — after 8" in tasks
    assert "- **Mode:** multi_role" in _section(md, "How the plan was authored")
    assert "- **leave-behavior:**" in _section(md, "Decisions taken")
    assert "None stated." in _section(md, "Open questions and deferrals")
    assert "the first framing of the cycle" in _section(md, "Delta from the previous revision")


def test_an_endpoint_no_probe_or_slot_reaches_is_named_uncovered():
    """The #948 gap at the gate: an endpoint with no deterministic coverage. Bug caught: coverage
    stated as a count, so "4 of 5, close enough" hides that the one left out is the feature."""
    leave = '{ method: POST, path: "/runs/{run_id}/leave"'
    assert leave in MANIFEST
    manifest = MANIFEST.replace(leave, '{ method: PATCH, path: "/runs/{run_id}/archive"')

    coverage = _section(_packet(PacketRevision(PLAN, manifest)).markdown, "Verification coverage")

    uncovered = coverage.split("**Uncovered:**")[1].split("**Covered:**")[0]
    assert "PATCH /runs/{run_id}/archive: NO deterministic coverage" in uncovered


def test_a_plan_every_proposal_failed_for_opens_with_an_operator_warning():
    """SIP-0093 §9 item 9 and PR 93.4: the degraded sole-author mode is distinct from the
    configured one, and the operator is warned at the gate. Bugs caught: a plan one role wrote
    because the others failed presented as a plan the squad wrote; the failures not named; the
    configured mode (no contributors) warned about as though it were degraded."""
    failed = sole_author_merge_decisions_yaml(
        "all_proposals_failed", PLAN, ("development", "llm_error"), ("qa", "timeout")
    )
    configured = sole_author_merge_decisions_yaml("no_contributors_configured", PLAN)

    degraded = _packet(PacketRevision(PLAN, MANIFEST, failed, _BRIEF_YAML))
    chosen = _packet(PacketRevision(PLAN, MANIFEST, configured, _BRIEF_YAML))

    [warning] = degraded.warnings
    assert "every role's proposal failed" in warning.lower()
    assert "development (llm_error), qa (timeout)" in warning
    assert degraded.markdown.index("## Operator warnings") < degraded.markdown.index(
        "## What is being built"
    )
    authored = _section(degraded.markdown, "How the plan was authored")
    assert "- **Mode:** sole_author (all_proposals_failed)" in authored
    assert "- **Missing proposal:** qa: timeout" in authored
    assert chosen.warnings == () and "## Operator warnings" not in chosen.markdown
    assert "- **Mode:** sole_author (no_contributors_configured)" in chosen.markdown


@pytest.mark.parametrize(
    ("current", "section", "says"),
    [
        (PacketRevision(PLAN, None, None, None), "Interface at a glance",
         "Not computed: the framing run wrote no interface_manifest.yaml."),
        (PacketRevision(PLAN, "api: [", None, None), "Verification coverage",
         "Not computed: interface_manifest.yaml couldn't be read:"),
        (PacketRevision("tasks: 3", MANIFEST, None, None), "Task breakdown",
         "Not computed: implementation_plan.yaml couldn't be read:"),
        (PacketRevision(PLAN, MANIFEST, None, None), "How the plan was authored",
         "Not computed: the framing run wrote no merge_decisions.yaml."),
    ],
    ids=["no-manifest", "an-unreadable-manifest", "an-unreadable-plan", "no-merge-decisions"],
)  # fmt: skip
def test_a_section_that_cant_be_computed_says_why_and_never_renders_empty(current, section, says):
    """#950's open question 3. Bug caught: a coverage section with nothing in it read as "no
    gap", when the manifest couldn't be read."""
    assert says in _section(_packet(current).markdown, section)


def test_the_delta_names_what_changed_from_the_revision_it_replaced():
    """#950's second payoff: roll 1 against roll 2 was an investigation, and with a stable schema
    it is read off the packet. Bug caught: an endpoint a revision dropped (or added) unstated."""
    before = MANIFEST.replace("/runs/{run_id}/leave", "/runs/{run_id}/quit")

    delta = _section(
        _packet(_WHOLE, previous=PacketRevision(PLAN, before), previous_kind="returned for revision")
        .markdown,
        "Delta from the previous revision",
    )  # fmt: skip

    assert "The previous revision was returned for revision." in delta
    assert "- endpoint added: `POST /runs/{run_id}/leave`" in delta
    assert "- endpoint removed: `POST /runs/{run_id}/quit`" in delta
    assert "- tasks 12 → 12" in delta


def test_the_same_framing_gives_the_same_packet():
    """A packet is diffable only if it is stable. Bug caught: anything read from a clock or a
    set's order in the packet, so two packets of one framing differ."""
    assert _packet(_WHOLE).markdown == _packet(_WHOLE).markdown


def test_the_authoring_facts_are_read_from_the_merge_decisions():
    """What the plan gate's ``workload.plan_authored`` event carries (SIP-0093 PR 93.4). Bugs
    caught: a degraded plan read as configured; the missing roles lost; C1 read true on a plan no
    role but development contributed to, or on a sole-author plan; merge decisions that couldn't
    be read reported as a mode."""
    from squadops.cycles.plan_review_packet import authoring_facts

    degraded = authoring_facts(
        sole_author_merge_decisions_yaml("all_proposals_failed", PLAN, ("qa", "timeout"))
    )
    merged = authoring_facts(merge_decisions_yaml())

    assert degraded == {
        "authoring_mode": "sole_author",
        "sole_author_reason": "all_proposals_failed",
        "proposal_completeness": degraded["proposal_completeness"],
        "missing_roles": ["qa"],
        "brief_conflicts": 0,
        "non_development_contribution": False,
    }
    # the merge tests' plan: development's proposal alone, so no other role contributed
    assert (merged["authoring_mode"], merged["non_development_contribution"]) == (
        "multi_role",
        False,
    )
    unread = authoring_facts(None)
    assert unread["authoring_mode"] == "unread" and "wrote no merge_decisions.yaml" in unread["why"]
    assert authoring_facts("authoring_mode: [")["authoring_mode"] == "unread"


_PLANNING = """---
readiness: go
sufficiency_score: 4
blocker_unknowns: 0
---

## What is being built

A group-run board: create, list, join and leave.

## Why this decomposition

Join and leave share one endpoint because the PRD treats them as one membership change.

## Deferred and open

Capacity limits are deferred to tier 2.

## Consolidated Plan

(the plan)
"""


@pytest.mark.parametrize(
    ("planning", "says"),
    [
        (_PLANNING, ["**Readiness:** readiness go, sufficiency_score 4, blocker_unknowns 0",
                     "### Why this decomposition\n\nJoin and leave share one endpoint",
                     "### Deferred and open\n\nCapacity limits are deferred to tier 2."]),
        (_PLANNING.replace("## Deferred and open", "## Later"),
         ["Not written: the lead's review has no `## Deferred and open` section."]),
        (_PLANNING.split("---\n", 2)[2],
         ["### What is being built\n\nA group-run board"]),
        (None, ["Not computed: the framing run wrote no planning_artifact.md."]),
    ],
    ids=["whole", "a-section-missing", "no-frontmatter", "no-review"],
)  # fmt: skip
def test_the_lead_synthesis_is_quoted_from_its_review_and_a_missing_part_named(planning, says):
    """#950: the synthesis is the lead's (why this decomposition, what was deferred), and the
    schema the framework's. Bugs caught: the lead's judgment absent from the packet a reviewer
    reads; a section the lead didn't write rendered empty, so a reviewer can't tell it from
    "nothing deferred"; the consolidated plan's body pasted in as if it were the synthesis."""
    current = PacketRevision(PLAN, MANIFEST, merge_decisions_yaml(), _BRIEF_YAML, planning)

    lead = _section(_packet(current).markdown, "The lead's synthesis")

    assert [s for s in says if s not in lead] == []
    assert "(the plan)" not in lead
