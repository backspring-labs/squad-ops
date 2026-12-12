"""The cycles a campaign launches, as launch requests (SIP-0109 §12b).

A launch intent carries the whole cycle-create request, built here from the campaign's policy
when the deciding row is written, so a launch re-drained after a restart creates the cycle the
decision named, not one rebuilt from whatever the profiles say by then.

One thing is bound at drain instead: a repository-backed increment's tree, the campaign branch's
head, which can move after the decision (SIP-0109 §24cd point 1, ``bound_at_head``).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from squadops.campaigns.calibration_record import BINDING_KEY, CalibrationRecord
from squadops.campaigns.change_request import IncrementBasis
from squadops.campaigns.inherited_pages import InheritedPages
from squadops.campaigns.models import (
    Campaign,
    CampaignState,
    CampaignTransition,
    ControlOperation,
    CycleKind,
    LaunchRequest,
)
from squadops.campaigns.product_routes import (
    ACCEPTED_PAGES,
    INHERITED_PAGES,
    INHERITED_PAGES_UNRECORDED,
)
from squadops.capabilities.handlers.fault_injection import DECLARATION_KEY, bound_cycle_faults
from squadops.contracts.cycle_request_profiles import cycle_request_body, load_profile
from squadops.llm.script import LLM_SCRIPT_KEY

if TYPE_CHECKING:
    from squadops.campaigns.campaign_branch import CampaignHead


def _profile_values(campaign: Campaign) -> dict:
    """What the campaign's policy declares of the stack, as every launch carries it:

    - **its stack** (§24bs, #2443): both of a cycle's stack keys, which #832 holds in agreement;
    - **its development profile** (§24ed, #3157): that key alone, so a repository-backed
      Project's cycle pins the operator's profile and seeds nothing;
    - **neither:** nothing, and the profiles' own stack, or the product's derived profile, stands.

    A policy declares at most one of the two (``CampaignPolicy``)."""
    policy = campaign.policy
    if policy.stack:
        return {"build_profile": policy.stack, "development_profile": policy.stack}
    if policy.development_profile:
        return {"development_profile": policy.development_profile}
    return {}


def calibration_launch(campaign: Campaign) -> LaunchRequest:
    """The calibration cycle (§11): the policy's calibration profile, run by its squad, on the
    campaign's project. Its accepted tree becomes the first baseline."""
    policy = campaign.policy
    return LaunchRequest(
        CycleKind.CALIBRATION,
        {
            "body": cycle_request_body(
                policy.calibration_profile,
                squad_profile_id=policy.squad_profile,
                user_values=_profile_values(campaign),
                notes=f"campaign {campaign.campaign_id}: calibration (SIP-0109 §11)",
            )
        },
    )


def start_transition(
    campaign: Campaign,
    *,
    actor: str,
    actor_role: str,
    reason: str,
    idempotency_key: str,
    record: CalibrationRecord | None = None,
) -> CampaignTransition:
    """The owner's start: a draft campaign moves to calibrating. Acted on the draft only.

    - A sample application's: its calibration cycle's launch intent is written in the same
      transaction (§12b).
    - A repository-backed Project's (§24bv point 1): ``record`` is its calibration record, written
      in this row's binding, and nothing is launched. Its promotion and decision follow
      (``CampaignProgress.calibration_recorded``)."""
    return CampaignTransition(
        operation=ControlOperation.START,
        actor=actor,
        actor_role=actor_role,
        reason=reason,
        idempotency_key=idempotency_key,
        next_state=CampaignState.CALIBRATING,
        expected_state=CampaignState.DRAFT,
        binding={BINDING_KEY: record.to_binding()} if record is not None else {},
        launch=calibration_launch(campaign) if record is None else None,
    )


def increment_launch(
    campaign: Campaign,
    baseline_manifest: str | None,
    frozen: tuple[dict, ...] = (),
    abandoned: dict | None = None,
    qa_proposed: list[dict] | None = None,
    unapproved: list[dict] | None = None,
    *,
    accepted_pages: tuple[dict, ...] = (),
) -> LaunchRequest:
    """An increment cycle (§7.3): the policy's proposal profile, run by its squad, proposing
    against the accepted tree. The ``campaign_proposal`` block carries what the proposal run
    reads — the accepted tree's identity and its manifest's text (the agent has no vault, #1821),
    the objective — and the campaign's revision budget, which the increment gate spends (§9.5).

    ``frozen`` is every criterion earlier increments froze (§8.1), each with its own test file and
    its verifier bundle's artifact: pinned at launch, so the proposal knows the ids it may not
    reuse and the evaluation runs exactly these bundles, whatever is promoted meanwhile.

    ``abandoned`` is the brief of the increment this one replaces (row 13), when there is one.

    ``qa_proposed`` is what the qa authors proposed instead of testing (#1884), when anything.

    ``unapproved`` is each proposal the campaign ruled on and never approved, by its last ruling
    (#2593), when there is any.

    ``accepted_pages`` is the accepted-page inventory (§24dq): every page a repository-backed
    campaign's accepted increments added, with the test ids acceptance held it by. Pinned at
    launch as ``frozen`` is, so the proposal's rails and the increment's acceptance read the same
    pages. Written on every repository-backed increment's block, an empty list for none (§24dr
    item 4). A sample application's pages are its manifest's, so its block carries none.

    What other Campaigns of the product added is not written here (§24fa): it is read against
    the branch's base, which a rebase moves with the head, so the launcher binds it at drain too
    (``with_inherited_pages``).

    **A repository-backed increment's intent binds no tree** (§24cd point 1). Its accepted tree is
    the campaign branch's head, which a rebase can move between this decision and the drain
    (§24bv point 4), so the launcher binds the head it reads at drain (``bound_at_head``). A
    sample application's tree is the vault's, never moves but by promotion, and is bound here.

    **A repository-backed increment** (§24bv point 5) proposes on the campaign branch, whose
    accepted tree is a commit, not a vault tree with a manifest. Its block names that basis
    (``basis: campaign_branch``), the one marker every increment seam reads, and carries no
    manifest and no accepted cycle: what its proposal reads of the product is composed at its run,
    at the head its cycle pins (``execution.product_proposal``). Its objective carries its
    requirements source, or its goal set (SIP-0115 §5.1).

    Raises ``ValueError`` for a sample application's campaign whose accepted tree is no cycle's,
    or one given no manifest: every seam downstream reads ``accepted_cycle_id`` as the cycle the
    increment builds on, and its manifest as the tree it changes, so neither is written empty.
    And for a manifest given to a campaign branch's, which has none to change."""
    policy = campaign.policy
    accepted = campaign.accepted
    on_branch = accepted is not None and accepted.commit is not None
    if accepted is None or (not on_branch and accepted.cycle_id is None):
        raise ValueError(
            f"campaign {campaign.campaign_id}'s accepted tree names no cycle to propose on: "
            + (
                f"it is calibration record {accepted.calibration_record_id}'s"
                if accepted is not None
                else "it has none"
            )
        )
    if on_branch == (baseline_manifest is not None):
        raise ValueError(
            f"campaign {campaign.campaign_id}'s increment is proposed on "
            + (
                "its campaign branch, which has no interface manifest to be given"
                if on_branch
                else "its accepted cycle's tree, and is given no manifest of it"
            )
        )
    tree: dict = (
        # §24cd point 1: bound at drain (``bound_at_head``). §24bv point 5: no manifest.
        {"basis": str(IncrementBasis.CAMPAIGN_BRANCH)}
        if on_branch
        else {
            "baseline_tree": accepted.identity,
            # The cycle whose delivered files the increment builds on (§7.1).
            "accepted_cycle_id": accepted.cycle_id,
            "baseline_manifest": baseline_manifest,
        }
    )
    requirements = campaign.objective.requirements
    # SIP-0115 §5.1: or its goal set, which the proposal's run reads at the revision it binds.
    goals = campaign.objective.goals
    return LaunchRequest(
        CycleKind.INCREMENT,
        {
            "body": cycle_request_body(
                policy.proposal_profile,
                squad_profile_id=policy.squad_profile,
                user_values={
                    **_profile_values(campaign),
                    "campaign_proposal": {
                        "proposal_id": f"prop_{uuid.uuid4().hex[:12]}",
                        "version": 1,
                        **tree,
                        "objective": {
                            "statement": campaign.objective.statement,
                            "allowed_scope": list(campaign.objective.allowed_scope),
                            "measurement": campaign.objective.measurement,
                            **({"requirements": requirements} if requirements else {}),
                            **(
                                {"goals": {"goal_set": goals.goal_set, "revision": goals.revision}}
                                if goals
                                else {}
                            ),
                        },
                        "prior_criteria": [f["criterion_id"] for f in frozen],
                        "frozen_criteria": [dict(f) for f in frozen],
                        # §24dq: on every repository-backed increment's, empty for none (§24dr
                        # item 4), so a block without it is one written before §24dq, which the
                        # proposal and acceptance refuse. A sample application's carries none.
                        **(
                            {ACCEPTED_PAGES: [dict(p) for p in accepted_pages]} if on_branch else {}
                        ),
                        "max_revisions": policy.max_proposal_revisions,
                        # Row 13 (#1692): why the increment this one replaces was abandoned. Its
                        # own key, read by the proposal alone — never ``prior_cycle``, which tells
                        # every author the increment was attempted before.
                        **({"abandoned_increment": dict(abandoned)} if abandoned else {}),
                        # #1884: behaviour a qa author judged desirable that nothing accepted
                        # required, returned as a proposal rather than a test.
                        **({"qa_proposed_behaviours": list(qa_proposed)} if qa_proposed else {}),
                        # #2593: each proposal the campaign never approved, with the ruling's
                        # reason. A revision is shown its note; a rejection's fresh successor was
                        # shown nothing, and proposed the rejected change again.
                        **({"unapproved_proposals": list(unapproved)} if unapproved else {}),
                    },
                },
                notes=f"campaign {campaign.campaign_id}: increment (SIP-0109 §7.3)",
            )
        },
    )


#: What a repair or a retry carries of the increment it continues (§10a): the binding, and what
#: every increment seam reads of it, as ``increment_launch`` wrote them. A continuation's block is
#: built from this list and its own lineage (``continues``, ``repair_of``, ``prior_cycle``), never by
#: copying the failed cycle's block and deleting from it: #2558 and #2576 were lineage keys of one
#: cycle carried into the next that way, and a key added later would have leaked by default (#2578).
#: What only a proposal reads (``abandoned_increment``, ``qa_proposed_behaviours``,
#: ``unapproved_proposals``, a revision's note) stays with the proposal: a continuation runs none.
CONTINUED_KEYS = (
    "proposal_id",
    "version",
    "baseline_tree",
    # §24bv point 5: a repository-backed increment's continuation is one too.
    "basis",
    "accepted_cycle_id",
    "baseline_manifest",
    "objective",
    "prior_criteria",
    "frozen_criteria",
    # §24dq: a repair's or retry's acceptance judges the pages its increment's launch pinned.
    ACCEPTED_PAGES,
    "max_revisions",
)


def increment_id_of(kind: CycleKind, cycle_request: dict) -> str | None:
    """#2578 part 2: the increment a launch's cycle belongs to, its proposal's id, read from the
    launch's own ``campaign_proposal`` block: ``increment_launch`` wrote it, and ``CONTINUED_KEYS``
    carries it into a repair's or retry's. Never from the predecessor's row, which is the
    copy-then-delete class part 1 closed. ``None`` for a calibration, which belongs to no increment.

    Raises ``ValueError`` for an increment, repair or retry whose block names no proposal: its
    cycle would read as belonging to none, and is refused rather than defaulted."""
    if kind is CycleKind.CALIBRATION:
        return None
    body = cycle_request.get("body") or {}
    block = (body.get("execution_overrides") or {}).get("campaign_proposal") or {}
    proposal_id = block.get("proposal_id") if isinstance(block, dict) else None
    if not (isinstance(proposal_id, str) and proposal_id.strip()):
        raise ValueError(f"a {kind} launch's campaign_proposal block names no proposal_id")
    return proposal_id


def bound_at_head(kind: CycleKind, cycle_request: dict, head: CampaignHead | None) -> dict:
    """§24cd point 1: the cycle request a repository-backed launch is built from, bound at the
    campaign branch's head the launcher read at drain. ``head`` is ``None`` for a sample
    application (its tree names no commit), and its request is returned as it was written.

    - **An increment** binds no tree in its intent (``increment_launch``), so the head's tree
      is bound here: its proposal is given, and its ruling binds to, the tree it is built on.
    - **A repair or a retry** continues a candidate built on the tree its block names
      (``CONTINUED_KEYS``), so that tree must still be the head. One the head has moved past
      was built on another tree, and nothing it built can follow the head (§24bv point 2).
    - **A calibration** carries no block, and is returned as it was written.

    Raises ``ValueError`` for an increment whose intent names a tree other than the head, or a
    continuation whose tree is not the head or that names none: refused, never re-bound."""
    if head is None:
        return cycle_request
    body = cycle_request.get("body") or {}
    overrides = body.get("execution_overrides") or {}
    block = overrides.get("campaign_proposal")
    if not isinstance(block, dict):
        return cycle_request
    named = block.get("baseline_tree")
    if named is None and kind is CycleKind.INCREMENT:
        block = {**block, "baseline_tree": head.tree_identity}
    elif named != head.tree_identity:
        raise ValueError(
            f"the {kind} is bound to tree {str(named)[:12]}, and the campaign branch's head is "
            f"{head.commit[:12]}, tree {head.tree_identity[:12]}: a launch is built on the head "
            "(SIP-0109 §24cd point 1)"
        )
    return {
        **cycle_request,
        "body": {**body, "execution_overrides": {**overrides, "campaign_proposal": block}},
    }


def with_inherited_pages(cycle_request: dict, inherited: InheritedPages) -> dict:
    """§24fa (#2997): the cycle request of a repository-backed increment, with what other
    Campaigns of its product added bound into its ``campaign_proposal`` block: each page, and how
    many carried promotions record none. Bound at drain, from the log the head was read from, so
    the pages are the ones the tree the proposal is built on carries: a rebase between the
    decision and the drain moves the branch's base, and what the old base carried says nothing
    of the new one. Whatever the intent wrote under these keys is replaced. A request with no
    block is returned as it was written."""
    body = cycle_request.get("body") or {}
    overrides = body.get("execution_overrides") or {}
    block = overrides.get("campaign_proposal")
    if not isinstance(block, dict):
        return cycle_request
    block = {
        **block,
        INHERITED_PAGES: [dict(p) for p in inherited.pages],
        INHERITED_PAGES_UNRECORDED: inherited.unrecorded,
    }
    return {
        **cycle_request,
        "body": {**body, "execution_overrides": {**overrides, "campaign_proposal": block}},
    }


def scripted_launch(campaign: Campaign, cycle_request: dict, launched_before: int) -> dict:
    """§24dt (#2892): the cycle request a scripted campaign's launch is built from, naming the
    script for its place in the campaign's launch order. ``launched_before`` is how many of the
    campaign's launches already have their cycle: the first launch takes the policy's first
    script, the second its second, and so on, whatever kind each is (a calibration, an increment,
    a repair or a retry). A campaign that names no script returns the request as it was written.

    Bound at drain, as the head is (``bound_at_head``), from the control log's own count, so a
    restart re-drains the same launch onto the same script, and no process remembers it.

    Raises ``ValueError`` for a launch past the policy's last script, naming which launch it is
    and how many scripts the campaign names: it is refused, never answered from another script or
    by a model."""
    scripts = campaign.policy.llm_scripts
    if not scripts:
        return cycle_request
    if launched_before >= len(scripts):
        raise ValueError(
            f"campaign {campaign.campaign_id}'s launch {launched_before + 1} has no script: its "
            f"llm_scripts names {len(scripts)}, one per cycle it launches. Add the script for "
            "this launch; a scripted cycle is never answered by a model instead"
        )
    body = cycle_request.get("body") or {}
    overrides = body.get("execution_overrides") or {}
    return {
        **cycle_request,
        "body": {
            **body,
            "execution_overrides": {**overrides, LLM_SCRIPT_KEY: scripts[launched_before]},
        },
    }


#: The workloads each bound cycle runs (§10a): a retry frames afresh and builds; a repair builds
#: only, under the failed cycle's approved plan.
BOUND_WORKLOADS = {
    CycleKind.RETRY: ("framing", "implementation"),
    CycleKind.REPAIR: ("implementation",),
}


def bound_launch(
    campaign: Campaign,
    kind: CycleKind,
    block: dict,
    plan_artifact_refs: list[str],
    contract_ref: str | None,
) -> LaunchRequest:
    """A cycle that reuses an increment's bound change request, ruling, baseline and footprint
    (§10a): the policy's proposal profile — so the stack is the campaign's — keeping only the
    kind's workloads (``BOUND_WORKLOADS``): no proposal is run and no ruling is asked, and a
    repair runs the build alone. It carries the increment's
    ``campaign_proposal`` block and the approved seeds, so every increment seam reads it as the
    increment it continues."""

    policy = campaign.policy
    keep = BOUND_WORKLOADS[kind]
    defaults = load_profile(policy.proposal_profile).defaults
    sequence = [dict(w) for w in defaults["workload_sequence"] if w.get("type") in keep]
    if [w["type"] for w in sequence] != list(keep):
        raise ValueError(
            f"profile {policy.proposal_profile!r} cannot run a {kind}: it does not hold the "
            f"workloads {list(keep)}"
        )
    user_values: dict = {
        **_profile_values(campaign),
        "campaign_proposal": dict(block),
        "plan_artifact_refs": list(plan_artifact_refs),
        "workload_sequence": sequence,
    }
    if contract_ref:
        user_values["contract_ref"] = contract_ref
    # #3222: a fault meant for the increment's first candidate stays out of its repair and retry,
    # stated on the cycle so its record shows what it ran without.
    if defaults.get(DECLARATION_KEY):
        user_values[DECLARATION_KEY] = bound_cycle_faults(defaults[DECLARATION_KEY])
    return LaunchRequest(
        kind,
        {
            "body": cycle_request_body(
                policy.proposal_profile,
                squad_profile_id=policy.squad_profile,
                user_values=user_values,
                notes=f"campaign {campaign.campaign_id}: {kind} of {block.get('proposal_id')} "
                "(SIP-0109 §10a)",
            )
        },
    )
