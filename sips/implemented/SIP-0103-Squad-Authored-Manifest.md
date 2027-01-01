---
title: Squad-Authored Manifest
status: implemented
author: jladd
created_at: '2026-08-03T00:00:00Z'
sip_number: 103
updated_at: '2026-08-21T08:51:59.477680Z'
---
# SIP-0103: Squad-Authored Manifest

**Status:** Implemented (2026-08-21, at the v1.6.0 cut — authored mode delivered and measured:
V7 authored-mode FAY window closed amended 4/6, bar met, and the V38 comparison window
re-exercised the full path under a second model; accepted 2026-08-07 as the design
commitment on main per the CLAUDE.md contributor workflow)

**Author:** Jason Ladd
**Created:** 2026-08-03
**Targets:** v1.6 (Lane M headline — the Authorship release, per
`docs/plans/post-1-4-roadmap-reconciliation.md`, with the 1.7/1.8 rows amended by
`docs/plans/post-1-5-roadmap-reconciliation.md`). Accepted **with §5a/§5b/§5c in
force** — the design-review rounds are part of the commitment, notably §5b Correction 1
(mechanical contract derivation enters scope: contract v9 is hand-authored today and no
`derive_contract(manifest)` exists, so authoring the manifest alone would leave the
contract as the remaining hand-wired seed).
**Builds on:** SIP-0099 (Contract-First Build Scaffolding — the expander this feeds),
SIP-0098 (Verification Contracts — derived from the manifest, so authoring the manifest
authors the ground truth the contract expands from), SIP-0093 (Multi-Role Plan
Authoring — the authoring-task family this extends), the #494/#496 bind-mode gate, and
the plan-validation family (#658/#671/#673 — the authoring-time closed-surface-proof
precedent this SIP lifts one level up).
**This IS the 1.4 cut gate's deferred condition.** Recorded at the cut: seeded-manifest
FAY 6/6 demonstrates that *given* a PRD and a fully specified interface manifest, the
squad delivers a working app. What remained unmeasured — by the original gate's own
correct reasoning — is whether the squad can *author* that manifest from the PRD.

---

## 1. Summary

Move the authorship rung up the ladder: from **filling a given design** (1.4,
seeded-manifest bind mode) to **authoring the design from the PRD**, under the same
gate discipline that made 1.4's number honest.

A new manifest-authoring stage in the framing workload produces
`interface_manifest.yaml` from the PRD alone. It passes a **schema gate**
(parses, structurally complete), a **winnability gate** (the manifest it authored can
actually be won: the expander accepts it, the derived verification contract is
satisfiable by construction, fill slots enumerate, testids cover the promised views),
and a **manifest review gate** (human, HITL — the operator approves the *design* before
implementation spends budget on it). Downstream, the existing pipeline consumes the
authored manifest exactly as it consumes a seeded one — bind mode, expander, contract
derivation, and enforcement machinery all unchanged.

Exit is measured, not asserted: an authored-mode FAY window, pre-registered N, gate
**FAY repeatably > 0 in authored-manifest mode**, banked as the authored-mode baseline
(the referent v1.8's memory and campaign work measure against).

## 2. Motivation

1.4's cut-gate supersession was honest about what it measured: the squad implements,
verifies, and delivers against a *hand-authored* manifest (the Phase-0.5 reference
instance, authored from prd.md alone under the contamination discipline). The manifest
is the single remaining hand-wired seed in the golden path — the design intelligence is
still human. Until the squad authors it, SquadOps demonstrates *implementation*
capability, not *engineering* capability.

The 1.4 arc also produced the exact toolkit this rung needs: the manifest is a schema'd,
versioned, closed surface (SIP-0098 derives 14 criteria from it mechanically); the
plan-validation family proved that authoring-time closed-surface proofs (#671's
module-existence, #673's dual-claim net) reject doomed authoring *before* budget burns;
and the FAY methodology gives the measurement shape.

## 3. Design sketch (normative surface for review; implementation design is Lane M's)

1. **Authoring stage.** A manifest-authoring task (or task family) opens the framing
   workload when the cycle runs in authored mode: inputs are the PRD and the stack's
   scaffold surface (the Stack Blueprint's closed vocabulary — what roots, slots, and
   conventions exist to design *with*); output is `interface_manifest.yaml`. Role
   assignment and single- vs multi-role decomposition follow the SIP-0093 authoring
   pattern (proposers + merger) — exact shape is design-review input, informed by the
   Phase-0.5 spike rider ("merger authors manifest cold").
2. **Schema gate (deterministic).** `InterfaceManifest.from_yaml` parses; required
   sections present; every entry cites its PRD derivation per the reference instance's
   discipline. Failures re-roll with rejection context (#669 machinery, already live).
3. **Winnability gate (deterministic — the new validator family).** The authored
   manifest must be provably winnable before anything downstream spends on it:
   - the expander accepts it and the skeleton it implies is expressible (fill slots
     enumerate, paths live under scaffold roots — the pf-26 wrong-root class, one level
     up);
   - the derived verification contract is satisfiable by construction (no
     contradictory-by-construction checks — the #671 class, authored rather than
     inherited);
   - interface self-consistency: endpoints/params/testids the manifest promises are
     mutually coherent and cover the PRD's promised surface (the #565 `{id}`/`{run_id}`
     naming-prior class becomes an authoring-time check instead of a live-roll loss).
4. **Manifest review gate (HITL).** A named gate between manifest acceptance and
   implementation: the operator approves the authored design the way
   `progress_plan_review` approves the plan. Design is cheap to reject here and
   expensive to reject later — this is the budget argument that justifies a second
   human gate in the cycle.
5. **Downstream unchanged.** Post-approval, the authored manifest enters
   `plan_artifact_refs` exactly as a seeded one does; expander, contract derivation,
   bind-mode plan validation, and all 1.4 enforcement machinery operate identically.
   Authored mode is a *mode of manifest provenance*, not a second pipeline.

## 4. Measurement (the gate)

- Authored-mode FAY window: pre-registered N, unfiltered, frozen deploy, same PRD and
  scoring discipline as the 1.4 windows. Release gate: **FAY repeatably > 0**; the
  window's number is banked as the authored-mode baseline.
- The hand-authored reference manifest is **excluded from squad inputs** in authored
  mode (contamination discipline). Whether it serves as an evaluation referent
  (design-diff grading) or only functional outcome counts is an open question (§6).

## 5. Non-goals

- A second stack (Generalized Build, the 1.6 S-lane headline, is a sibling — this SIP
  authors against one blueprint's closed vocabulary).
- Objective→PRD authoring (the rung above; separate future direction) and prototype/
  desirability gates.
- Any change to seeded-manifest mode — it remains the control configuration and the
  replay/regression referent.
- Manifest *revision* mid-implementation (drift between authored manifest and built app
  is caught by the existing contract machinery; in-cycle manifest renegotiation is
  explicitly out).

## 5a. Amendments from the 1.5 boundary (2026-08-07)

Recorded at the 1.5 cut boundary, after the stabilization line landed machinery this
draft predates. Three recommendations for design review plus an updated foundation
inventory.

### Recommendation on Q1 — single author, multi-reviewer (not co-authoring)

The proposer-merge pattern (SIP-0093) works for *task lists* because merging them is
deterministic set arithmetic. A manifest is one coherent interface: two agents
co-authoring entities and routes produce collisions that are **semantic, not
positional** — the `proposed_plan_tasks.yaml` filename-collision class, relocated into
the type system, with no deterministic merge to save it. Recommended Phase-1 shape:

- **Dev authors**, at the `development.design_plan` stage — the manifest is an
  architecture artifact (entities, API surface, view surface) and that stage already
  authors the technical design; it is the best-informed placement (today's author-mode
  emission sits with the lead at plan-authoring/review, the *least*-informed moment).
  Strategy's frame constrains scope from above.
- **QA reviews for verifiability** — every view declares its anchors, every endpoint a
  probe-able status contract. QA signs the surface it will later be held to testing.
- **Governance gates** (schema → winnability → HITL review), unchanged from §3.

Collaboration through *review*, not co-authoring. The multi-role dice question (Q1's
other branch) can be revisited with evidence if single-author quality disappoints —
the reverse migration (merging co-authored fragments) has no such fallback.

### The chaos-containment frame (supporting §3, for the design review's risk row)

Authoring the manifest does not make the *system* generative — it confines generation
to **one authoring window with a hard exit**. Three bounds, in order:

1. **Blueprint grammar in** — the author can only declare what the expander can expand
   (the Stack Blueprint's closed vocabulary; unknown surface is rejected, not
   improvised).
2. **Deterministic gates + free re-roll** — schema and winnability failures die at a
   framing re-roll (system rejection, the #522 free-re-roll class), never at
   implementation.
3. **Freeze at approval** — the instant the HITL gate approves, the manifest
   hash-freezes and the contract derives; everything downstream runs on exactly the
   rails the 1.4/1.5 arcs hardened. Post-freeze determinism is identical to seeded
   mode by construction (§3.5's claim, stated as the containment property it is).

### Recommendation on Q5 — seeded mode stays, permanently

Comparability requires frozen hashes: the golden benchmark works *because* the manifest
is byte-stable across cycles. Authored mode should bank its own baseline series;
seeded mode remains the permanent measurement rig and regression referent, not a
transitional configuration. (Replacing it would trade the ability to attribute a
regression to machinery vs authoring — the exact attribution discipline the odd-minor
convention exists to protect.)

### Foundation inventory update (what 1.5 banked for this SIP)

- **The enforcement chain is now fully manifest-rooted and *declared*.** Scaffold
  expansion, fill slots, `fill_slot_signature` (#730 D1), testid surfaces (#659), the
  criteria index (98.3), and the typed-check governance registry (#730) all derive
  mechanically from the manifest — an authored manifest propagates into the entire
  verification stack with **zero new plumbing**.
- **SIP-0099's validation net is live** and is deliberately the manifest's only net —
  the seam the winnability gate (§3.3) extends rather than invents.
- **Workspace-revision provenance (#734)** means every acceptance verdict in an
  authored-mode experiment names the tree it measured — authored-vs-seeded evidence
  stays attributable.
- **Replay (SIP-0101) + stranded-cycle detection (#481)** make authored-mode FAY
  windows cheap to interrupt and crash-tolerant — relevant because §4's window is the
  most compute-expensive measurement the project has scheduled.

## 5b. Deep review against main (`df29d45c`, 2026-08-07) — corrections and answers

Premise-verification pass at the 1.5 cut boundary; every claim below checked against
code, the v9 contract / v4 manifest pair, and the live pipeline.

### Correction 1 — the contract is NOT derived today, and that under-scopes this SIP

The Motivation's "SIP-0098 derives 14 criteria from it mechanically" and §3.5's
"contract derivation … operate[s] identically" overstate current mechanics: **contract
v9 is a hand-authored artifact** (ingested as `art_4f368ea08799`), *bound* to the
manifest by hash — no `derive_contract(manifest)` exists anywhere in the pipeline.
Consequence: squad-authoring the manifest alone leaves the contract as the remaining
hand-wired seed, and bind mode without a contract is just author mode. The SIP must
scope this explicitly. **Recommendation: add mechanical contract derivation to scope**,
split by derivability (verified against the v9/v4 pair):

- **Fully derivable:** the interface layer — `endpoint_defined` per fill slot from
  `api.endpoints`, `field_present` from `entities`, `import_present`/`module_imports`
  from the skeleton; `fill_slot_signature`'s surface already derives (#730 D1 proved
  the pattern end-to-end).
- **Largely derivable:** probe skeletons — the manifest declares per-endpoint semantic
  error codes (`errors: [validation_error]`, 4/5 endpoints in v4) and `success_status`
  (1/5 in v4 — see Correction 2); method/path/status expectations derive; probe
  *payloads* and `json_has` fields carry product intent → derive the shape, author the
  values in the same authoring stage.
- **Authored residue:** suite/coverage expectations — stays with the authoring stage,
  not derivation.

The alternative (squad authors *both* artifacts freehand) doubles the chaos surface to
hand-write what is mostly mechanical — rejected.

### Correction 2 — schema tightening the derivation needs

`success_status` is optional and sparsely used (1/5 endpoints in v4); derivation and
the winnability gate both want it required-per-endpoint. Cheap schema change, and the
scaffold already emits the declared status (pf-40's whole arc), so the field is
load-bearing today in all but name.

### Correction 3 — "every entry cites its PRD derivation" is coarser in the schema

The citation discipline exists but at *decision* granularity, not per-entry:
`source_prd` plus `decisions[].warrant` (section-cited, e.g. "§5.4 validation — …").
Per-entry citation fields do not exist. **Recommendation: keep decision-granularity**
(per-entry citations would bloat authoring for little gate value) and reword §3.2's
schema-gate bullet to match.

### Correction 4 — the HITL manifest gate needs zero new machinery (good news)

§3.4 reads as if a new gate mechanism is needed. It isn't: `task_flow_policy.gates`
entries key on `after_task_types`, and the mid-run gate wait already pauses/resumes on
recorded decisions — the same seam `progress_plan_review` uses. The manifest review
gate is a policy entry naming the authoring task type, plus CRP defaults. Similarly
§3.2's schema gate is **partially built**: `InterfaceManifest.lint()` already rejects
the parses-but-unexpandable class (no endpoints, undeclared request shapes,
route-without-view, unknown stack) at the SIP-0099 net.

### Q2 answered — winnability depth for Phase 1

Deterministic closed-surface proofs only, all buildable from existing seams:
`lint()` (exists) · expander dry-run (`expand()` succeeds and `fill_slot_paths()` is
non-empty — pure and cheap) · derived-contract dry-run (once Correction 1's derivation
lands: every derived check passes `CHECK_SPECS` validation, #671 module-existence holds
against the implied skeleton, and no check is dead-on-arrival per
`is_check_applicable`) · testid coverage (every route declares ≥ 1 testid — the schema
field exists) · status completeness (per Correction 2). **Deferred:** semantic PRD
coverage — the `decisions[].warrant` discipline plus the HITL gate carry that judgment
in Phase 1; a mechanical coverage proof is not a Phase-1 blocker.

### Q3 answered — evaluation referent

Functional outcome gates the window (unchanged). Add a **deterministic manifest-diff
against the reference as a non-gating diagnostic**: the manifest is a typed, canonical
surface, so the diff is cheap and mechanical — but it stays out of the gate and out of
squad inputs (contamination discipline intact). Design-diff *grading* by a model is not
needed; the structural diff already answers "how far from the human design did the
squad land."

### Q4 answered — the re-roll budget already exists

`manifest_max_attempts` is live today (`PlanAuthoringService`, default 2,
profile-configurable — the validated profiles run 4): the in-stage authoring retry
budget, with corrective feedback per attempt. `framing_max_rerolls` governs
whole-framing re-rolls after gate rejections. **Keep both, at their existing seams** —
the authoring stage inherits `manifest_max_attempts` as its revision budget; gate
rejections spend `framing_max_rerolls`. Nothing to invent; the SIP should name the
two seams so design review doesn't reinvent them.

## 5c. Design-review feedback round (owner, 2026-08-07) — dispositions

Ten points raised; each dispositioned here so the design review inherits positions,
not open threads.

1. **Authoring input contract (ACCEPT — new normative requirement).** The draft never
   defines what the authoring stage may consume beyond "the PRD" and the blueprint.
   That gap turns every future improvement into apparent contamination. Phase 1 must
   carry an **enumerated input contract**: the PRD, the Stack Blueprint's closed
   vocabulary, in-cycle rejection context (#669), and *nothing else* — with the
   reference manifest explicitly excluded (§4) and a declared extension point where
   cross-cycle memory recalls plug in later **with provenance** (see 9). Undeclared
   inputs are contamination by definition; declared ones are capability.
2. **Design-quality heuristics (ACCEPT WITH SHAPE — advisory lane only).** Winnability
   proves internal consistency, not good design — true. But *blocking* design
   heuristics (complexity ceilings, cohesion scores) are the style-lottery class the
   plan-validation family exists to reject (#464's lesson, A6's determinism rule).
   Disposition: quality heuristics may enter as **advisory-lane checks with their own
   identity** (the `plan_prose_contract_divergence` pattern — visible, non-gating,
   never laundering into blocking), promotable only with a deterministic
   representation. Phase 1's design-quality authority is the HITL gate plus
   measurement, stated as such.
3. **Manifest as abstraction vs artifact (ANSWERED — blueprint-owned).** Authored mode
   binds to *the blueprint's declared design artifact(s)*. Today's blueprint declares
   one manifest; a future multi-context stack would declare its own design-artifact
   set in its blueprint, and authored mode inherits that declaration. The coupling is
   to the blueprint contract, not to "one YAML file" — stated as a design principle so
   Generalized Build doesn't fork authored mode.
4. **Derivable vs judgment boundary (ACCEPT — the `decisions[]` rule).** §5b split
   contract derivability; this is the level above: what the *manifest* can express vs
   what is engineering judgment (pagination, authz boundaries, idempotency, caching —
   mostly outside today's schema). Disposition: **every judgment call the schema
   cannot express mechanically must land in `decisions[]` with a PRD warrant** — the
   field already exists and v4 already uses it exactly this way (the duplicate-name
   uniqueness decision). Judgment is thereby explicit, reviewable at the HITL gate,
   and auditable later; schema growth that promotes a judgment class to a mechanical
   field is a blueprint-version change, not silent drift.
5. **Provenance as first-class (ACCEPT — stamp it into the manifest).** The #734
   pattern applied one level up: a `provenance` block on the manifest itself
   (authored-vs-seeded mode, authoring task/cycle, attempt count, and — after any
   operator edit at the gate — the edit's own record). Immutability is already
   mechanical: the gate approves *bytes*, `content_hash` freezes them, and an
   operator edit is a **new manifest version with a new hash**, never an in-place
   mutation. Replay, regression, and memory all read provenance from the artifact,
   not from cycle-history archaeology.
6. **Iterative review (ANSWERED — the vocabulary exists; bind it).** The gate is not
   binary: `RETURNED_FOR_REVISION` is a live third state (#466) and rejection-context
   injection (#669) already threads reviewer notes into the next attempt. Disposition:
   the manifest gate adopts exactly this — revision returns the manifest **with the
   prior artifact and the reviewer's notes as authoring context** (revise, don't
   re-roll: the fay-6 new-dice lesson argues against from-scratch regeneration), spending
   `manifest_max_attempts`. Partial approval is deliberately NOT introduced — approval
   stays whole-artifact because the contract derives from the whole.
7. **Authoring-specific measurement (ACCEPT WITH SHAPE — diagnostics, not gates).**
   FAY stays the gate (functional truth). Added as non-gating observables per window:
   structural diff vs the reference (§5b Q3), revision/attempt counts, gate-rejection
   reason taxonomy, and manifest size/surface counts. "Maintainability/elegance"
   metrics are declined — no deterministic representation exists, and an LLM-graded
   elegance score is the evidence-quality laundering A6 forbids.
8. **Freeze asymmetry (ANSWERED — attribution is the why; named trigger for
   evolution).** The freeze is what makes verdicts attributable: every check, probe,
   and repair in the cycle measures against one hash — a mid-cycle moving target is
   the #494 stale-binding class systemically. Implementation discoveries that indict
   the *design* are already representable: the A4 taxonomy terminates such chains as
   `plan_defect`, and those termination records are the **evidence stream that would
   justify controlled manifest evolution** in a future release (trigger: a measured
   rate of plan_defect terminations whose root cause names an authoring-unknowable
   constraint). Until that evidence exists, evolution stays out.
9. **Cross-cycle learning (ANSWERED — intentionally stateless, successor named).**
   Phase 1 authoring is stateless beyond in-cycle rejection context, deliberately: the
   Cross-Cycle Memory SIP owns the learning channel (its Phase-1 seed corpus is
   rejection classes — including manifest-gate rejections once this SIP lands), and
   point 1's input contract is where its recalls plug in *with provenance*. Stating
   this here keeps "authored mode got smarter across cycles" an intended integration
   rather than unexplained drift.
10. **PRD insufficiency representation (ACCEPT — formalize what v4 already does).**
    The manifest schema's `decisions[]` is already an ambiguity-resolution record
    (choice + PRD warrant). Disposition: extend it with an explicit
    `unresolved: true` form — the author surfaces a design question it declines to
    resolve, and any unresolved-critical entry lands in the HITL gate note as a
    question rather than silently defaulting. Clarification round-trips to the
    operator mid-authoring stay out of Phase 1 (async human latency inside a task);
    the gate is the clarification point.

## 5d. Post-acceptance amendments (2026-08-09)

Everything above §5d was written **before** acceptance on 2026-08-07. This section records
what changed after it, and it exists because the changes had been recorded only in
`docs/plans/1-6-0-authorship-plan.md` — a document superseded at the release cut, after which
this SIP would have been the sole surviving description of a design it no longer matched.
SIP-0093's Phase-1 successor and the Cross-Cycle Memory SIP both read this document (§5c.9
hands the learning channel to the latter explicitly), so a stale §3 is a live defect and not
an untidiness.

The mechanism is not new: §5a, §5b and §5c are themselves amendment rounds. It simply stopped
being used at the moment acceptance made it matter. CLAUDE.md's contributor workflow now
carries step 5a so the next implementer amends in the diverging PR rather than in a plan.

### A. Premises falsified after acceptance

**A1 — §5b Correction 1 is wrong in both halves.** It states *"contract v9 is a hand-authored
artifact … no `derive_contract(manifest)` exists anywhere in the pipeline."* Measured
2026-08-07 against the live artifacts: the deriver **does** exist
(`capabilities/scaffold_contract.py::emit_contract_dict`, shipped as SIP-0098 phase 98.2), and
`emit_contract_dict(manifest v4 art_8becd104e9fc)` equals contract v9 (`art_4f368ea08799`)
**exactly** — all six sections, 4 `fill_files`, 5 probes. Contract v9 is a *pinned emission*,
not a hand-authored artifact.

*Consequence:* the SIP's headline scope addition — "add mechanical contract derivation to
scope" — was already satisfied before work started. It collapsed to a standing equivalence
guard (M0a, #777) plus derive-at-seed wiring (M0b, #779). Pinned by
`tests/unit/capabilities/test_contract_derivation_reference.py`.

**A2 — §5b Correction 1's derivability split is wrong in detail.** It lists as "fully
derivable" the interface layer, *"`endpoint_defined` **per fill slot** from `api.endpoints`,
`field_present` from `entities`."* Measured: `endpoint_defined` is emitted **once**, on the
routes slot only (1 occurrence across 4 `fill_files`), and **`field_present` is not emitted at
all**. The deriver's entire emitted vocabulary is `command_exit_zero`, `endpoint_defined`,
`frontend_build`, `frontend_compiles`, `import_present`, `module_imports`, `tests_pass`.

**A3 — §5a's foundation inventory overstates readiness, and this is the costly one.** It
claims an authored manifest *"propagates into the entire verification stack with **zero new
plumbing**."* The opposite held: framing→implementation forwarding filtered promoted artifacts
to `{document, control_implementation_plan}` and **dropped `interface_manifest`**, so an
authored manifest was stored, gate-validated, promoted, and then silently not carried.
**Authored mode was dead on arrival** and V4 roll 1 failed on it — the plan hit 0 of 9 fill
slots. Fixed as #796. The claim was invisible because every cycle since SIP-0099 99.2 ran bind
mode, where the manifest rides `plan_artifact_refs` from creation (#496).

### B. Design narrowed by owner ruling

**B1 — §3.4's manifest review gate is question-gated, not mandatory.** §3.4 specifies *"a named
gate between manifest acceptance and implementation: the operator approves the authored design
the way `progress_plan_review` approves the plan."* **Every authored manifest is no longer
reviewed.** The gate now stops the cycle **only** when the design declares an
`unresolved: true` decision — the author saying the PRD does not determine something and
declining to guess.

*Ruled by:* the owner, 2026-08-08, on V4 evidence. V4 roll 2's framing bundle went through
`progress_plan_review` and a human approved it; the approval note discussed fill slots and
criteria counts, facts the deterministic gates had already proven. Meanwhile the manifest
carried one genuinely unresolved question (`expansion-gating`) and **nothing surfaced it to the
reviewer.** The design then implemented with 15/15 criteria verified and zero corrections. A
gate that is rubber-stamped manufactures the appearance of review, and a later reader cannot
tell a considered approval from a reflex.

*Consistency with this SIP:* §5c.10 already required an unresolved-critical entry to *"land in
the HITL gate note as a question rather than silently defaulting."* B1 promotes that from a
passenger on a mandatory review to the trigger itself — a narrowing of §3.4, not a
contradiction of §5c.10.

*Coded at:* `cycles/manifest_authoring.py::open_questions` (the firing rule),
`adapters/cycles/dispatched_flow_executor.py` (the gate branch), and
`GATE_DECIDED_BY_NO_QUESTIONS = "system:no_open_questions"` (the audit trail, kept distinct
from a human's approval on purpose). The machine pass-through runs through the **same**
exhaustive dispatch a human's answer does. Keyed on the design, never on who wrote it, so a
seeded manifest carrying an open question stops the cycle exactly as an authored one does
(Guard 1a). #807 / PR #808.

### C. Dispositions not implemented

Recorded because silence reads as "shipped."

| § | Disposition | Status |
|---|---|---|
| **5c.7** | structural manifest diff vs the reference; manifest size/surface counts | **built** (2026-08-09, `43754d6d`) — `cycles/manifest_diagnostics.py`; see below |
| 5c.7 | revision/attempt counts; gate-rejection reason taxonomy | built (M5 #803, M6 #785) |
| **5c.5** | *"after any operator edit at the gate — the edit's own record"* | **not built, and neither is the path.** `Provenance` carries `mode`, `cycle_id`, `task_id`, `attempts`, `revisions`; no operator-edit code path exists anywhere. The immutability rule it states ("an operator edit is a new manifest version with a new hash") therefore describes an act the system cannot currently perform |
| **5c.3** | manifest is **blueprint-owned** — *"the coupling is to the blueprint contract, not to 'one YAML file'"* | **not built.** One universal `InterfaceManifest` schema is still assumed, and its domain half (`persistence`, `entities`, `api`, `frontend`) is FastAPI+React-shaped. Deferred to **1.7**, deliberately: generalising the schema from one stack would produce the FastAPI manifest with generic field names, the exact failure the Stack Blueprint SIP declines acceptance over. The second stack's bend register is the evidence it should be written from |
| **3.3** (3rd bullet) | interface self-consistency — the `{id}`/`{run_id}` naming-prior class as an authoring-time check | **not built.** Deferred to 1.7 with named triggers → **#820** |

**On §5c.7 specifically, because a control was removed citing it.** B1's argument for dropping
the mandatory review was that design quality moves to *sampling, not gating*, carried by four
diagnostics this SIP "already requires." Two of the four — revision/attempt counts (M5) and the
gate-rejection taxonomy (M6) — were built with M4. **The other two were not, so B1's
justification was half-funded when the control was removed**, which made it the one item in
this section where the delivered system was weaker than the ruling authorized.

**Closed 2026-08-09** (`43754d6d`, same day this section was written), ahead of the
pre-registered measurement window — the one place nothing may be fixed mid-flight.
`cycles/manifest_diagnostics.py` supplies both: `surface_counts()` over a deliberately named
`SURFACE_KEYS` tuple (introspection would let a count appear mid-window and make two rolls
incomparable), and `structural_diff()`/`render()` against the human reference. Non-gating
structurally — nothing wires it into a handler, capability, or the executor, and the reference
manifest stays excluded from squad inputs per §4/§5c.1; an operator reads it after a window,
never a cycle during one. Pinned by `tests/unit/cycles/test_manifest_diagnostics.py`, whose
`test_the_flattened_entity_that_went_green_is_detected` reproduces the case that motivated it:
V4 roll 2 flattened the reference's typed `Participant` entity into an untyped list and still
went green, because FAY is structurally blind to a design regression the app happens to
survive.

*Consequence for the promotion decision:* B1's justification is now fully funded. The §5c.5,
§5c.3 and §3.3 rows below are unchanged, and the §4 measurement remains unrun — this closes the
funding gap in B1's argument, not the SIP's gate.

### D. What this section does not change

The measurement (§4), the input contract (§5c.1), the freeze rule (§5c.8), the stateless-Phase-1
ruling (§5c.9, extension point declared as `INPUT_CONTRACT_EXTENSION_POINTS`), and the
`decisions[]` discipline (§5c.4/§5c.10) all stand as accepted and are implemented.

## 6. Open questions for design review

1. Authoring decomposition: single merger-authored manifest (spike-rider shape) vs the
   full #657-style proposer set — does design authoring benefit from multi-role dice
   the way plan authoring did, or is a single strong author + review gate the right
   Phase-1 shape?
2. Winnability depth: which self-consistency proofs are Phase 1 (closed-surface,
   deterministic) vs deferred (semantic coverage of the PRD — harder than path/schema
   proofs)?
3. Evaluation referent: functional-outcome-only, or design-diff against the reference
   manifest as a *non-gating* diagnostic?
4. Re-roll budget: does manifest authoring share `framing_max_rerolls` or carry its own
   revision budget?
5. Does authored mode enter the golden benchmark as a second measured configuration
   permanently, or does it *replace* seeded mode as the canonical measurement once its
   baseline is banked?

## Post-implementation amendment (2026-10-04): the record corrected

**§3.3's third bullet** (interface self-consistency as an authoring-time check) says "not built … → #820". **It was built:** #820 closed as completed on 2026-09-09, through PR #1457 (the interface-coherence proof). **§5c.5** (the operator edit's own record) and **§5c.3** (the blueprint-owned manifest) remain not built, and are **unplaced, deliberately**. §5c.3 overlaps SIP-0105's blueprint contract, where it would land if it returns.

**Evidence.** The read-only SIP-portfolio audit of 2026-10-04.

**Who ruled it.** the owner's rulings of 2026-10-04 on the SIP-portfolio audit (`sips/PORTFOLIO.md` Q22): "I accept all your other recommendations to keep SIPs current".

## Post-implementation amendment (2026-10-13): a list's order is declared on its endpoint (#2202)

**What changed.** §5c.4 made `decisions[]` the place for every judgment the schema could not express, ordering among them. Ordering is now structure. A GET collection endpoint may declare `order: { field, direction }`:
- **The verification contract derives a probe from it** (SIP-0098 §13), and the route stubs on both stacks state it.
- **The authoring gate refuses an order the probe could not check:**
  - one that isn't on a GET with no path parameters and a `list[Entity]` response;
  - a field that isn't a required string or number field of that entity;
  - a direction other than `asc` or `desc`;
  - a path with no `POST` to create elements from.
- **It is in the canonical projection only when declared,** so every manifest written before it keeps its hash and its bound contract.
- **A decision may still carry the warrant.** The rules appendix and the proposal prompt now say that a decision is a reason, not a behaviour.

**What it leaves alone.** §5c.4 still governs every judgment the schema cannot check. Pagination, authorization and idempotency stay prose. The first checkable judgment moved here is ordering, because its choice tests directly.

**Not changed: the worked example.** `request.development_author_manifest.md`'s example still records `item-ordering: newest first` as a decision only. The owner pinned it on 2026-08-15 as a held-constant condition of the authored-mode yield measurement (`test_the_manifest_example_is_pinned_for_the_measurement_window`). The owner ruled on 2026-10-14 to keep the pin, with the rules appendix teaching the order.

**Evidence.** Campaign 3's calibration cycle in the 2.2 window (`cyc_03b6f8ef0749`, campaign `cmp_d4181c169653`) declared `datetime-list-sorting` as a decision. Its delivered `GET /runs` returned insertion order, and the cycle was accepted. Two replays against its manifest with the order declared:
- **The delivered `backend/routes.py`:** the five existing probes pass, and `vc-probe-runs-ordered` fails, reading back `['2026-08-01T08:00:00', '2026-08-03T08:00:00', '2026-08-01T09:00:00', '2026-08-02T08:00:00']`.
- **The same file sorting by `datetime`:** all six pass.

The window's replay (pre-registration §12, PR #2207) also showed the cost on the proposal side. A proposer read the decision as built and proposed other scope.

**Who ruled it.** The owner placed #2202 in the adopted 2.3 plan (§2, output quality, phase 8). The design is the issue's first remedy, posted on #2202 on 2026-10-13. The owner rules it by approving this PR.

## Post-implementation amendment (2026-10-14): an error's message is declared on its code (#2205)

**What changed.** An error code in `error_contract.codes` may declare its message text: `duplicate_participant: { http:
409, message: "A participant with this name has already joined this run." }`. Before this, the manifest had no element
for an error's wording, so a change to it mapped to no file and couldn't be built (#2205, gap 3).
- **The frozen error module renders a declared message word for word,** whatever message the raise passes, on both
  stacks. On FastAPI it also does so for the validation handler's `validation_error`. A code that declares none keeps the
  raise's own message.
- **The derived rejection probes assert it** (`error_message` beside `error_code`, SIP-0098 §14), so every cycle derived
  from the manifest holds the build to it, and every later increment keeps it until a change declares another.
- **A change to an error's wording** is a `modify` of its `error_code`. The scaffold regenerates the frozen module from
  the candidate manifest, so the change is built there, and an endpoint criterion on a code the change rewrites is not
  refused for its serving file (SIP-0109 §24bo).
- **A repair is shown the declared messages** with the error seam's instructions, so it never rewords one.
- **It is in the canonical projection only when declared,** so every manifest written before it keeps its hash, and
  each stack's generated module is byte for byte what it was.

**What it leaves alone.** The envelope's shape is still the blueprint's (#795). A message is declared per code, not per
endpoint: one code's wording is the same wherever it is raised. A situation that needs different wording needs its own
code.

**Evidence.** The 2.2 window's campaign 4 proposal (`prop_5af48f5f739c` v1) asked for three exact messages and put
them under `messages:` in three endpoint definitions, a key the manifest didn't define. With the messages declared on
the codes instead, the same proposal passes the rails, and its footprint holds `backend/errors.py`
(`test_the_windows_messages_declared_on_their_codes_are_built_by_the_error_module`). The generated FastAPI module,
behind a real app, returns the declared message for a raise that passes other wording
(`test_the_fastapi_module_renders_a_declared_message_whatever_the_raise_passes`).

**Who ruled it.** The owner, 2026-10-14, choosing (a) of #2205's gap 3: "the error contract carries the message, which
every later increment must then keep word for word". The rest is the implementer's, in PR #2275.

## Post-implementation amendment (2026-10-22): an endpoint's query inputs are declared on it (#2378)

**What changed.** An endpoint may declare the inputs it reads from its query string:
`query: { name: string }`, or `{ page: { type: integer, required: false } }` for an optional one.
- **The FastAPI stub seeds each one as the handler's argument:** `name: str = Query(...)`, or
  `page: int | None = Query(None)`. The fill-slot signature check (`declared_route_signatures`) then pins it with the
  path's parameters: a handler that drops it diverges.
- **The Next.js route stub names it** in its contract comments (`// query: name=<string>`, #2522's place).
- **QA is shown it** in the contract's endpoint list (`DELETE /runs/{run_id}/participants?name=<string>`).
- **The authoring gate refuses a query no handler could take:**
  - a name that isn't an identifier;
  - a name that is also a path parameter or a request body field;
  - a type other than string, integer, number or boolean.
- **It is in the canonical projection only when declared,** so every manifest written before it keeps its hash, and each
  stack's generated module is byte for byte what it was.
- **It's an endpoint key** (`MANIFEST_ELEMENT_KEYS`, derived from `Endpoint`), so a change request may add one.

**What it leaves alone.** No probe is derived for an endpoint because it declares a query. The derived probes cover a
create's `POST` and its child actions, and a `DELETE` gets none today, with or without a query. #2390's smaller fix (2.3.1)
stays: a parameter read from neither the path nor the body is still set aside when undeclared.

**Evidence.** #2378's own cycle, `cyc_281f3978c9bd`. Its stored manifest (`art_7e46bc0b027f`) declares
`DELETE /runs/{run_id}/participants`, "Leave a run by participant name (query param name)". Replayed through the scaffold
and the signature check on this branch:
- **As authored, the query in prose,** the scaffold seeds `(run_id)`. All three handlers pass:
  - the developer's `name: str = ""` (`art_0d22498894d0`);
  - the developer's `Query("")` (`art_be78c5f12d7a`);
  - the accepted repair, which reads the name through a context variable (`art_cc3aaf15ae8a`).

  #2390 stopped the refusal, but it can't tell the workaround from the handler.
- **With `query: { name: string }` declared,** the scaffold seeds `(run_id, name)`. Both of the developer's handlers pass,
  and the accepted repair is refused: "scaffold-owned parameters ['run_id', 'name'] emitted as ['run_id']".

**How often.** Of the 404 manifests in the vault since 2026-09-15, one put an input in the query string. Others chose
against it in their decisions. So the change is the contract stating what an application reads, which is design
completeness rather than a rate a measurement could show. It was placed with 2.4's output-quality work (the plan's
D8), and the replay above is its reading.

**Who ruled it.** The owner placed #2378's proper fix in 2.4 (D8, ruled 2026-10-17), as the issue's option 1. The
supervisor builds it under the owner's grant of 2026-10-19.

## Post-implementation amendment (2026-12-31): a route can declare that it redirects (#3876)

**What changed.** A route may name the route it sends the visitor to:

```yaml
- path: /
  view: RootRedirect
  purpose: Send the visitor to the runs list
  redirects_to: /runs
```

- **The authoring gate refuses:**
  - a target that no route of the manifest declares, or the route itself;
  - a target that redirects in turn;
  - a target with a parameter in its path, since nothing would fill it;
  - `testids` on a redirecting route.
- **A redirecting route declares no `testids`.** The rule that every route declares at least one doesn't apply to it: it
  has no page of its own to anchor.
- **Its view is seeded as a working redirect,** on both web stacks. It stays a file the squad fills.
- **The planner is told when to declare it,** and when not to: a form that goes to another page after a save doesn't
  redirect.
- **It is in the canonical projection only when declared,** so every manifest written before it keeps its hash, and each
  stack's generated files are byte for byte what they were.

**What it leaves alone.** A redirect written only in `purpose` declares nothing. How a redirecting route is judged is
SIP-0109 §24fw.

**Evidence.** `cyc_a44ea6d81988` (`nextjs_ts`, 2026-12-27). Its manifest had no way to say that `/` redirects, so the
planner wrote "Redirect to /runs" in `purpose` and gave the page an anchor, `root-redirect`, that is gone by the time the
page is read. 17 of the 717 `group_run` manifests in that deploy's vault have a purpose that says "redirect to /runs";
not all of those pages only redirect.

**Who ruled it.** The owner approved #3876's scope with batch 3 (#3940, 2026-12-31). The field and what the gate refuses
are the technical lead's design, on the issue.
