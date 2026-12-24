---
sip_uid: '17922606138197288'
sip_number: 112
title: Project Lifecycle Management
status: accepted
author: Framework Committee
approver: jladd
created_at: '2026-10-16T00:00:00Z'
updated_at: '2026-10-17T22:57:20.587980Z'
original_filename: SIP-Project-Lifecycle-Management.md
---
# SIP-0112 — Project Lifecycle Management
## External Product Development, Managed Clones, and Governed Continuity

**Status:** Accepted (the owner, 2026-10-17, PR #2401)  
**Target Version:** 2.4, the MacBook lane's feature (the owner's direction, 2026-10-17), beside Outcome Evaluation on the Spark lane (§8); the shared fixture and E.4.1–E.4.4 and E.4.6 placed in 2.4.0 at acceptance (the ledger)  
**Author:** Framework Committee  
**Roles Impacted:** External Product Owner/Maintainer; Lead, Strategy, Dev, QA, Data  
**Date:** 2026-10-16  
**Revised:** 2026-10-17  
**Document Revision:** 8 — aligned with Outcome Evaluation's revision 2 (PR #2406: its terms and its §4.8) and the adopted 2.4 plan (`docs/plans/2-4-0-plan.md`). Revision 7: the tightening review: the contracts' details (§8.2.1), the sandbox boundary (§8.2.2), the shared fixture (§8.2.3), status vocabularies (§8.3.1), evidence tiers (§8.5), FR-02's two levels, E.4's dependencies and F.4's classes. Revision 6: the Spark lane's compatibility review of §8 applied (§8.6). Revision 5: the owner's design review of 2026-10-17 (PR #2401) reconciled: SIP-0047 retired as a runtime contract (Q30), instruction records owned by SIP-0110 (Q31), *Project Record* and a development configuration record in place of *Project Manifest* (Q32), that record named the *Project Development Configuration* (Q36), the Pulse IDEAs non-normative and SIP-0070's Pulse kept (Q33), greenfield creation required (Q34), and the 2.4 ownership and integration contract (Q35, §8)  
**Source Baseline:** `backspring-labs/squad-ops`, `main`, commit `7aecfa0b3ff6576f115eba10c2ee3465774e997d` (freshly pulled and inspected 2026-10-17); revisions 6 and 7's added claims read at `9fa8b5e8`; revision 5's added claims read at `c294ec79`, one docs-only commit later  
**Related SIPs:** SIP-0047 (Cycle Data Layout, Project Registry and `CycleDataStore`: implemented, retired as a runtime contract, Q30); SIP-0064 (Project Cycle Request API); SIP-0065 (CLI for Cycle Execution); SIP-0070 (Pulse Checks: the Cycle and Pulse this SIP keeps); SIP-0072 (its *development profile*, kept to one meaning by Q36); SIP-0074 (Console Cycle Operations UX); SIP-0102 (sandbox workspaces); SIP-0103 (Squad-Authored Manifest: owns the word *manifest*); SIP-0105 (stack blueprints); SIP-0108 (benchmark registry); SIP-0109 (Campaign Orchestration); SIP-0110 (Cross-Cycle Memory: project instructions); Outcome Evaluation (proposed, PR #1963: the Spark lane's 2.4 feature); Game Development Platform (proposed, PR #2405: the Godot/Roblox SIP, filed separately; builds on FR-17)  
**SIP Number:** 0112, assigned at acceptance (2026-10-17). The owner titled it *Project Lifecycle Management* at acceptance; revision 4's draft was titled *Independent Project Lifecycle Management*.

## Intake check

Checked against `sips/PORTFOLIO.md` on 2026-10-17, before this draft was recorded (CLAUDE.md, "SIP
System"). Revision 4 was filed as the owner wrote it, and its findings were Q30–Q33 in the portfolio's
§4. **The owner ruled on all four on 2026-10-17** (the design review of PR #2401), adding a greenfield
ruling (Q34) and the 2.4 parallel development agreement (Q35). Revision 5 reconciles the body with the
rulings. Revision 5's own intake found one more overlap (Q36), and the owner ruled it the same day.
Revision 6 applies the Spark lane's compatibility review of §8 (§8.6) and finds no new overlap. Its
gates read the 2.4 plan draft (#2387: D2, D3, D4), which places both lanes' features. Revision 7
tightens §8 for parallel implementation and finds no new overlap: three changes inside SIP-0102's
sandbox, which the Spark lane owns, are named as cross-lane tasks (§8.2.2).

- **Overlaps, and the boundary each gets:**
  - **SIP-0047** (Cycle Data Layout, Project Registry and `CycleDataStore`, implemented 2025-11-29) is
    the document revision 4 cited as `SIP_CYCLE_DATA_STORE.md`, its original filename. Its
    `CycleDataStore` was built in the v0 tree and removed with `_v0_legacy/` (`dd105d1a`). **Ruled
    (Q30):** retired as a runtime contract, its implemented status kept as history and its principles
    carried forward here (§A.1, §E.2). SIP-0047 §12a records the retirement.
  - **SIP-0109** (Campaign): the launcher, accepted trees, increment seeding and the brownfield reference
    scenario (§11a). The boundary is stated here (FR-08): Campaign keeps its state machine, budgets,
    launch and promotion; this SIP supplies the project's eligibility and source context, and maps
    accepted trees to Git revisions.
  - **SIP-0102** (sandbox): `WorkspaceStore`'s live trees, revisions and leases. The boundary is stated
    here (FR-05, §B.3): a managed clone reaches the sandbox through its existing boundaries, never as a
    second live tree, and a sandbox content hash is never a Git commit. It is one of the seven contracts
    shared with the Spark lane (§8.2).
  - **SIP-0110** (Cross-Cycle Memory): its *project instructions* record kind, pinned in the unit
    snapshot (Appendix A §A.3.6–§A.3.7, placed in 2.4.0 as #2179). **Ruled (Q31):** SIP-0110 owns
    project-instruction records, their versioning, applicability and snapshot binding; this SIP owns
    the external product's authority, the discovery of instructions in its repository, the development
    configuration and drift detection. There is one instruction store, SIP-0110's (§4, §B.5.1, FR-21).
    SIP-0110 §5k records the same boundary.
  - **SIP-0103's manifest:** one word, two meanings. **Ruled (Q32):** this SIP's records are the
    *Project Record* and the *Project Development Configuration* (§B.5), and the existing registry stays the
    authoritative source of Project identity and lifecycle.
  - **SIP-0072's *development profile*** (§10a, implemented: `DevelopmentProfile`, `DEVELOPMENT_PROFILES`,
    and the cycle request's `development_profile` key, which names the stack and which `prepare_cycle()`
    checks against `build_profile`) shared two words with Q32's *Project Development Profile*. **Ruled (Q36):**
    the record is the *Project Development Configuration*, so *development profile* keeps SIP-0072's one
    meaning (§B.5).
  - **SIP-0105** (stack blueprint) and the technical part of the Development Configuration; **SIP-0108**'s
    benchmark registry and the reference/benchmark profile: where a stack and a benchmark are declared.
    The boundary is stated in §B.4.1.
  - **SIP-0070** (Pulse Checks): its cadence-bounded Pulse is the one this SIP keeps (§A.2, Q33).
  - **Outcome Evaluation** (proposed, PR #1963; the Spark lane's 2.4 feature): seven shared contracts
    (§8.2), six named by the owner (Q35) and one added by the Spark lane's review and approved by the owner as written, 2026-10-17 (§8.6). This SIP evaluates no outcomes, and Outcome Evaluation takes a Project as any registered
    product (§8.3). Its *quality baselines* (Lighthouse, axe, lint) and this SIP's *inherited
    verification baseline* (the product's own checks on unmodified source) are different records, named
    in full each time.
  - **SIP-0064, SIP-0065, SIP-0074:** the project API, CLI and console this draft extends. The boundary
    is stated here (Appendix D): existing routes, commands and aliases are kept, and lifecycle writes
    are added beside them.
- **Conflict, ruled:** SIP-0047 prescribes the `cycle_data/<project_id>/<execution cycle ID>/` layout and a
  `CycleDataStore`, which this SIP does not restore (Q30).
- **Cited sources, now in the repository:** `docs/ideas/IDEA_Cycle_Orchestrator_Pulses_and_Surges.md` and
  `docs/ideas/IDEA_Cycle_and_Pulse_Execution_Model.md` are kept as non-normative history (Q33), each with
  a header saying so and an intake row in the portfolio. The Godot/Roblox game development SIP is filed
  as its own draft, `sips/proposed/SIP-Game-Development-Platform.md` (PR #2405).

**Ruled 2026-10-17** (the owner's design review of PR #2401; the portfolio's §4 records each):
- **Q30:** SIP-0047 is retired as an active runtime contract. Its implemented status stays as history and
  its retirement is recorded in it. Its principles of project identity, traceability and durable evidence
  are kept. Neither its `CycleDataStore` nor its filesystem layout is restored.
- **Q31:** the instruction split above. Changed upstream instructions never silently modify an execution
  snapshot already admitted (§B.5.1).
- **Q32:** *Project Record* and *Project Development Profile*; the existing registry stays authoritative
  for Project identity and lifecycle.
- **Q33:** the historical IDEAs are kept and marked non-normative. Their Pulse is not canonical where it
  differs from SIP-0070's cadence-based Pulse, and this SIP preserves current Cycle and Pulse behavior.
  The game SIP is filed separately, and FR-17 describes what this SIP offers future game adapters.
- **Q34:** greenfield Project creation is a required capability and stays in the completion scope.
  Brownfield development is the first acceptance benchmark. Game-specific adapters stay separate.
  **Greenfield ships in 2.4:** the 2.4 cut requires E.4.6 shipped (G6; the owner, 2026-10-17).
- **Q36:** the second record is renamed the *Project Development Configuration*, the owner's own phrase in
  Q31, so that *development profile* keeps SIP-0072 §10a's one meaning (the owner agreed the
  recommendation the same day).
- **Q35:** the 2.4 parallel development agreement (§8): the MacBook lane owns this SIP, the Spark lane owns
  Outcome Evaluation, and the two meet at six shared contracts. A seventh, added by the Spark lane's
  review, was approved by the owner as written, 2026-10-17 (§8.2 contract 7). This PR stays proposal-only until the
  owner approves it, and no integration branch is created yet.

## Delivery ledger (current as of 2026-12-08, the 2.10.0 cut)

One row per part that ships separately, from Appendix E.4. Statuses: *shipped* (the release, the PR,
and the issue it closed), *placed* (the release and the open issue tracking it, labelled `sip:NNNN` once
numbered), *unplaced* (said deliberately), *dropped* (by the numbered amendment that dropped it), or
*deferred to N.x (ruled <date>)*. Updated in the PR that ships or re-places a part
(`tests/unit/architecture/test_sip_ledgers.py` holds it). The owner's direction of 2026-10-17 is a 2.4
feature on the MacBook lane, beside Outcome Evaluation's feature half on the Spark; the rows were placed at
acceptance (2026-10-17), each with its issue labelled `sip:0112`. Greenfield (E.4.6) ships in 2.4: the cut requires it (G6, the owner's
ruling of 2026-10-17). 2.4 carries E.4.1–E.4.4 and E.4.6, the two demonstrations; E.4.5 is required
before the SIP closes and need not ship in 2.4 (the owner, the same day). On 2026-10-23 the owner placed it in 2.6
and the SIP's close with it ("move E.4.5 to 2.6 and close 0112 in 2.6"): 2.5 is a stabilization release, and E.4.5's
update history and archive/restore are features. Dependencies are in E.4. Game-specific adapters have no row here: they are their own SIPs' (Q34).

| part | status | where |
|---|---|---|
| §8.2.3 the shared fixture product and contract tests, landing before either lane's first shared-contract PR (the MacBook lane writes it; the Spark lane adds its recorded reference, the 2.4 plan's D12) | **shipped**: Tally, with each lane's recorded outputs in four forms and the fixture's own checks (`tests/fixtures/shared_contract/`). Each contract test lands with the PR that builds its seam (agreed on #2407) | 2.4.0, PR #2440, issue #2407 |
| E.4.1 existing-product registration and authority: the writable registry cutover, its validated rollback and minimum enrollment | **shipped**: the writable registry with its cutover from `config/projects.yaml` and guarded rollback (#2444), and registration through `POST /api/v1/projects` and `squadops projects import` behind the locator rules and the write gate (#2452). The owner's R1–R6 are on #2408. Owner decisions take the event table's `owner_decision` operation, written from E.4.4 (#2411) | 2.4.0, PRs #2444 and #2452, issue #2408 |
| E.4.2 repository-native discovery and the inherited baseline, with the start declaration (§8.2 contract 7) | **shipped**: the managed clone and validation; the versioned Development Configuration with contract 7's start declaration and the repository's instruction sources; seeding with the commit-to-revision mapping (contract 3's seeding half); the inherited baseline through X-3a. Capture back to Git is E.4.3's (#2410) | 2.4.0, PR #2468, issue #2409 |
| E.4.3 the first scoped feature through the shared cycle path | **shipped**: the source-backed run, from the product's tree to a verified change contributed through its own process (#2484); the sync's attribution of SquadOps's own contributions and its hold on Cycles until drift is reconciled (#2610, H.2); the brownfield demonstration read against its pre-registration, with IR-2 passing live (#2611). The deletion form and a regression's repair round are deferred follow-ups, each with its own issue | 2.4.0, PRs #2484, #2610 and #2611, issue #2410 |
| E.4.4 the second feature after an outside contribution | **shipped**: a product's upstream read against its approved baseline, its contributions' standing, and the repository reference resolver (#2565); the sync's attribution and its hold on Cycles until drift is reconciled (#2610, H.2); the brownfield demonstration's second feature after an outside change, read (#2611); IR-3 as H.3 restates it (#2616) | 2.4.0, PRs #2565, #2610 and #2611, issue #2411 |
| H.4 a repository-backed Project's development profile derived from its tree, its capability gaps named, and Campaigns run on it (found as #2619; the owner, 2026-10-21) | **shipped**: contract 8 (H.6), the derivation (H.7), blocking gaps (H.8), contract 1's pin for an increment (H.9), the recipe (H.11), a blueprint's conventions without its test placement (H.13), a product's qa suite run on the product's tree (H.15, #2815), with SIP-0109 §24bv point 5's proposal input and point 6's `qa.evaluate_increment` drop shipped there; read live on the 2.5 cut's final deploy on `z_shelfnote` and `z_continuum` (the cut's pre-registration §14b). Narrowed by the owner (2026-10-29): no product increment was accepted, and H.13's two unbuilt items remain, so the row below carries them | 2.5.0, closes #2619 with the release PR |
| H.4's remainder: an accepted product increment end to end (IR-5, IR-6's increment half, IR-9's increment reading), read on one counted increment on `prj-z-continuum` by the 2.7 plan's §4.5 (#2818 shipped in 2.5.1; the 2.6 spikes' accepted increments are uncounted; SIP-0109 §24dp, #2799, ships in 2.7 the page loader a vitest product's page criteria discriminate through, which no counted reading has read); and H.13's two items (`nextjs_ts`'s collected-test vocabulary, a plan-less product cycle's test author shown the product) | **shipped**: H.13's two items built in 2.7 (H.29, #2999), and the counted increment read on `cmp_ec6f1c5b709a` (`cyc_3654c547f70c`), with IR-5, IR-6's increment half and IR-9's increment reading holding (`docs/plans/verification-sets/2-7-0-cut-record.md` §3) | 2.7.0, #2999, #3021, closes #2827 |
| H.4's remainder for a product with no blueprint: its development profile selected from the derived facts, a neutral profile and a named gap in place of a silent `python_cli`, and QA evidence that says where its suite ran (H.26, superseding H.13's "no blueprint" paragraph) | **shipped** | 2.6.0, PR #2941, closes #2937 |
| a size preflight: before a Campaign starts on a product, every task type it dispatches rendered against the product's tree at the pinned commit, a binding that can't fit named as a blocking gap (H.21) | **shipped** (H.21): measured at the start route on the live path's own counter, a floor, `prompt_over_window` and `size_unmeasured` | 2.6.0, PR #2919, closes #2889 |
| a dev repair's retest of a product's qa suite judged on the product's runner: the failed task's own tests, with the patched source overlaid on the tree | **shipped** | 2.6.0, PR #2898, closes #2881 |
| a private Node package that declares a module interface is a package surface (H.17) | **shipped** | 2.6.0, PR #2879, closes #2875 |
| the qa plan proposer's worked example in its product's runner's terms (pytest, or vitest/jest) | **shipped** | 2.6.0, PR #2880, closes #2876 |
| a product's suite that the qa image couldn't run read on the product's own runner, whatever else failed (H.18) | **shipped** | 2.6.0, PR #2878, closes #2877 |
| a product's suite judged on its own runner on the product's tree at the pin, with the files a run's artifacts hold back (a lockfile) (H.19) | **shipped** | 2.6.0, PR #2902, closes #2900 |
| a source-backed change that deletes a file | **shipped** (H.23): the `delete:<path>` form, judged against the task's view and grant, applied to the delivery candidate, named in `changed_paths` and absent from the capture | 2.6.0, PR #2923, closes #2612 |
| a regression a source-backed run's end-of-plan verification finds gets one repair round inside the correction budget | **shipped** (H.20): one round through the plan's correction chain, on the product runner's reading, then delivered again | 2.6.0, PR #2918, closes #2613 |
| a merged contribution syncs its Project, so the integrated commit includes the work | **shipped** (H.30, the draft's integration check, superseding H.28's host timer, which the owner ruled against on 2026-11-08 and which was never installed; kept in 2.7 by the 2.7 plan's R2, the owner, 2026-11-08) | 2.7.0, PR #3002, closes #2862 |
| a product the size of z_tower-ascension carried whole: the checkout cap and the resolution's limit raised together, a tree past either refused by name and never cut short, and the steps that render no prompt counted as none (H.32) | **shipped** | 2.8 (PR #3121, closing #3118) |
| a product's package roots declared in its Development Configuration where its tree names none (a Luau product under Script Sync), read by the derivation as package surfaces, with `package_root_missing` for one the tree lacks (H.33) | **shipped** | 2.8 (PR #3135, closing #3134) |
| a product's reserved paths declared in its Development Configuration, carried on its derived profile, and refused by path at a proposal's rails, both plan gates, an operator's plan at create and delivery (H.35) | **shipped** | 2.8 (PR #3168, closes #3155) |
| the repository map past its limit folds binary and generated files first and lists every other path, and a task is told which files it names the product doesn't hold (H.36) | **shipped** | 2.8 (PR #3180, closes #3178) |
| E.4.5 lifecycle completeness: update history, archive/restore, concurrency and conflict recovery (before close; not required in 2.4) | **shipped** (built in 2.11 as history, archive and restore, and the record's update, H.41; before that the owner, 2026-10-23; then re-placed from 2.7.0 by the 2.7 plan's R1 (the owner, 2026-11-08): its additional lifecycle operations are new capabilities. The authorization, idempotency and conflict protections already required of existing operations are kept, and concurrency hardening comes into 2.7 only on a concrete defect; then re-placed from 2.8 by the 2.8 plan's decision 9 (the owner, 2026-11-11): the MacBook lane holds the 2.8 headline, and its files are that lane's; then re-placed from 2.10 by the owner's ruling of 2026-12-07, in the Spark session ("yes move those three to 2.11"): it isn't on the 2.10 headline's path, and 2.10 cuts on its counted run) | 2.11 (PRs #3571, #3577, #3580, closing #2709) |
| E.4.6 greenfield Project creation at an owner-approved external destination (required, Q34; shipped by the 2.4 cut, G6) | **shipped** | 2.4.0, PR #2584, closes #2412: the greenfield proof ran on the Spark's deploy (`cyc_7bf35ffb4cc5`; `backspring-labs/z_shelfnote#1`, merged as `9bcdc7c0`) and is read in `docs/plans/2-4-0-demonstrations-readout.md`. IR-7, a greenfield Project's first Campaign, waits on H.4 (#2619, 2.5.0), as the integration record says |
| a Project's declared contribution identity: the request's token checked against it at the forge before anything is pushed, another's refused, and the forge identity recorded beside the caller (H.34, ruled 2026-11-17, not yet built) | **deferred to 3.x** (ruled 2026-12-24): the owner placed it in the 3.0 inherited backlog (`docs/plans/3-0-context.md`, §4). Before that it was unplaced, deliberately: the owner ruled the text as drafted (2026-11-17) and placed its build after the 2.8 cut (2026-11-16), for the next line's plan | #3137 stays open for it. 3.0's plan places it |
| a test-id reader validated on vitest 4, which the first real product's Campaign needs (H.10 reads vitest 2 alone; H.34) | **deferred to 3.x** (ruled 2026-12-24): the owner placed it in the 3.0 inherited backlog (`docs/plans/3-0-context.md`, §4). Before that it was unplaced, deliberately: the owner placed it after the 2.8 cut (2026-11-16), for the next line's plan | #3138 stays open for it. 3.0's plan places it |
| E.4.7 direct attachment: writing in place in an existing checkout (optional, FR-02) | **unplaced**, deliberately: optional, and not in 2.6 (H.27). The line that closes this SIP ships it or drops it by a numbered amendment | — |

**What closes this SIP:** the shared fixture, E.4.1–E.4.6, H.4 and H.4's remainder shipped, and E.4.7 shipped or dropped. It was to close in 2.6
(the owner, 2026-10-23). It can't close before 2.11: E.4.5 (#2709) moved to 2.8 by the 2.7 plan's R1 (the owner,
2026-11-08), then to 2.10 by the 2.8 plan's decision 9 (the owner, 2026-11-11), then to 2.11 by the owner's ruling
of 2026-12-07. Greenfield creation (E.4.6)
is in the completion scope by the owner's ruling of 2026-10-17 (Q34), and leaves it only by a numbered
amendment the owner rules. The 2.4 cut requires it shipped (G6, ruled the same day).

---

**Decision:** SquadOps will act as a governed development team for independently owned products. The product repository remains authoritative and independently usable. SquadOps maintains a durable Project identity, development configuration, Cycles/Campaigns and evidence, and uses managed clones/worktrees to perform authorized work.

**Revision 4:** Clarifies external owner decision rights, establishes inherited quality before source changes, defines precedence and drift handling for development instructions, and makes an existing external product the first end-to-end proof. The detailed CLI reconciliation and implementation contracts are retained in the appendices.

**Revision 5:** Reconciles the owner's design review of 2026-10-17. SIP-0047 is retired as a runtime contract. Instruction records belong to SIP-0110, and this SIP discovers repository instructions, holds development configuration and detects drift. The *Project Manifest* becomes the Project Record and the Project Development Configuration (Q32, named by Q36). SIP-0070's Cycle and Pulse are kept. Greenfield creation is required. §8 records the 2.4 ownership and integration contract with Outcome Evaluation: shared contracts, integration regression scenarios and gates.

**Revision 6:** Applies the Spark lane's compatibility review of §8 (§8.6). No outcome result reaches a squad role through the Project Context or the handoff before Outcome Evaluation's phase 2, and after it only the proposal run. A scenario never runs against a live tree. The independence list covers squad task inputs and squad containers. Each lane's feature is done on its own evidence. Contract 7, how a product is started for evaluation, is added, and contracts 1, 2, 3 and 5 and IR-7 are corrected.

**Revision 7:** Tightens §8 for parallel implementation without changing its boundaries. Each contract states when its data is available, what a consumer does when it is absent or stale, how it is versioned and its minimum test; contracts 1, 5 and 7 get illustrative schemas. The sandbox boundary names three Spark-owned changes as cross-lane tasks. A shared fixture lets each lane test against the other's recorded outputs. FR-02 separates registration with managed clones (required) from writing in place in an existing checkout (optional, E.4.7). The owner ruled two refinements: *not run* never covers a lane's own demonstration, and E.4.5's lifecycle extras ship before the SIP closes, not necessarily in 2.4.

**Revision 8:** Follows Outcome Evaluation's revision 2 (PR #2406) and the adopted 2.4 plan. Its renamed terms replace the old *outcome* wording here: *scenario evidence*, *scenario result*, *contribution*, the *scenario measure* (`scenario_suite`, `scenario_target`). Contract 2 states its phase-1 and phase-2 fields as its §4.7 does, and contract 5 is renamed *evaluation references*. The plan's D12 rulings name who builds X-1 to X-3 and who writes the shared fixture. No boundary changes.

# 1. Direction and intended outcome

A product owner can bring an existing repository to SquadOps, request an improvement, review the resulting contribution and return later for further development. The product keeps its source structure, native tools, history and contribution process. Other developers remain able to work on the same repository.

The first success case is an unfamiliar, supported external repository enhanced through two governed iterations, with an outside contribution between them. Greenfield creation, a new product at an owner-approved external source destination with a product-appropriate structure, is a required capability (Q34): it follows the existing-product proof, ships in 2.4 (G6) and is part of what completes this SIP.

A SquadOps Project is the persistent development engagement record. It references the product and its repository; it is not the product's source container. The same Project ID persists across checkouts, branches, Cycles, Campaigns and accepted improvements.

# 2. Ownership and authority

| Party or location | Responsibility |
|---|---|
| External Product Owner/Maintainer | Product intent, priorities, scope, constraints, quality expectations and final product acceptance; may explicitly delegate engineering/contribution decisions. |
| External product repository | Authoritative source/history, native layout/build tools and product-defined integration refs/rules. |
| SquadOps Project and evidence stores | Stable ID, source/ref bindings, versioned development/acceptance configuration, instructions, baseline evidence, decisions and Cycle/Campaign history. |
| SquadOps managed clones/worktrees | Isolated development copies at pinned revisions, with controlled leases, source contributions and retained pending work. |
| Strategy / Lead / Dev / QA / Data | Propose, implement, verify and govern engineering work within the owner's delegation; preserve source/evidence provenance. |

The owner may delegate candidate acceptance or integration under established policy. Routine work already within that delegation does not require repeated permission requests. Internal candidate acceptance, final product acceptance and confirmed upstream integration are distinct decisions/states.

# 3. Development flow

1. **Register:** create a stable Project ID and record the external repository/ref, owner mandate, contribution policy and development metadata outside product source.
2. **Discover:** clone/fetch approved source and inspect native structure, toolchain, build/test commands and the repository's own instruction sources (contribution rules, maintainer guidance) without onboarding source edits.
3. **Establish the inherited baseline:** pin the unmodified source and effective development configuration; run agreed build/test checks and retain failures, environment gaps and UNVERIFIED checks.
4. **Implement:** start through the existing Project-targeted Cycle path, optionally under an existing Campaign, using isolated branches/worktrees and the agreed scope.
5. **Verify and accept a candidate:** compare relevant results with inherited evidence and evaluate the owner's acceptance policy. Retain exact tested source/configuration and any remaining defects.
6. **Contribute and confirm integration:** deliver through the product's permitted branch/review-request/patch/direct-integration process. Record the actual resulting upstream revision; a push or internal PASS alone is not integration.
7. **Continue:** fetch external changes, reconcile relevant source/instruction drift, refresh affected evidence and perform the next iteration against the same Project.

Approved but unintegrated development commits may seed later work under explicit continuation policy. Keep the development baseline separate from the last confirmed integrated-upstream revision; retain pending changes before workspace cleanup.

# 4. Quality baseline and development instructions

**Observe the product before changing it.** Baseline evidence binds the repository commit, applicable commands/working directories, the Development Configuration revision and instruction sources, dependency/toolchain/environment identity and actual results. An inherited FAIL stays FAIL. A check that could not execute stays UNVERIFIED. Neither is silently converted to a successful result because the squad did not cause it.

Check results and regression attribution are separate: a candidate may retain an inherited defect, introduce a regression, resolve a defect or have insufficient evidence for attribution. Owner-approved policy determines whether scoped development can proceed with identified inherited issues. The squad is not automatically tasked with fixing every pre-existing defect, and missing evidence does not grant a waiver. These are verification records of the product's own checks; scenario evidence (independent held-out scenarios, quality baselines, contribution) is Outcome Evaluation's (§8.3).

**Bind SquadOps configuration to the product's instructions.** Applicable runtime access restrictions and authorized owner/maintainer decisions govern the work; applicable contribution rules and repository-native build/test definitions govern product execution; the Project Development Configuration records how to execute them. Explicit, authorized exceptions are versioned and auditable. A stale profile cannot silently override current product instructions, and repository content cannot grant runtime privileges.

**Instructions are SIP-0110's records** (Q31). This SIP finds the instruction sources in the product's repository, holds the development configuration and detects drift. SIP-0110 records the instructions themselves: their revisions, their applicability, and the snapshot that pins them when a standalone Cycle is created or a Campaign is admitted. There is one instruction store, SIP-0110's. A changed upstream instruction reaches Cycles and Campaigns admitted afterwards. One already admitted keeps what it bound, and changes only through SIP-0110's authorized, recorded re-binding (§B.5.1).

Before feature-source changes, inspect relevant upstream changes to instructions, build/test scripts, dependencies and toolchains. Reconcile/revalidate the affected Development Configuration and baseline checks before relying on them. Unresolved policy conflicts stop the affected operation and are reported through existing governance. Verification is scoped to relevant changes and the agreed contract rather than requiring an indiscriminate rerun of every check.

Registration readiness, development eligibility, engineering-candidate acceptance and external integration remain separately visible. A registered Project can have pending baseline work; that state is not a claim that the product passes its checks.

# 5. Mandatory integration boundaries

- Extend the existing plural `squadops projects` CLI and `/api/v1/projects` resources. Preserve `projects list/show`, existing aliases and shared client/config/auth/output behavior.
- Preserve `squadops cycles create <project_id> --squad-profile ...`, request-profile/PRD behavior and immediate first-Run execution. Standalone and Campaign launches share Project context/eligibility checks; preserve the Campaign launcher and control authority.
- Keep one selected authoritative Project registry; it stays the source of Project identity and lifecycle, and a Project Record is its entry (Q32). The current inspected provider is YAML-backed; lifecycle writes require an explicit writable-provider migration/cutover, with existing IDs and history preserved.
- Keep one instruction store, SIP-0110's (Q31). Repository instruction sources reach a task only through its records, bound when the unit is admitted.
- Keep SIP-0070's Cycle and Pulse behavior (Q33): cadence-bounded pulses, their boundary checks and repair loop, and the correction loop's decisions (SIP-0086) are unchanged. No Project, Campaign, repository or workspace closes a pulse or changes cadence.
- Keep outcome evaluation in Outcome Evaluation (Q35): this SIP stores references to its results and builds no scenario store, scenario runner, quality baseline or contribution reading (§8.3).
- Keep SIP-0047 retired (Q30): neither its `CycleDataStore` nor its `cycle_data/<project_id>/<execution cycle ID>/` layout returns.
- Keep external Git commits, sandbox revision hashes, artifact baseline pointers and Campaign accepted-tree identities distinct and linked by evidence. Preserve existing artifact/sandbox contracts and historical readers.
- Store required SquadOps metadata outside product source by default. No sample conversion, mandatory `.squadops` files, prescribed source directories or replacement build system is required. Unsupported tooling/layout produces an explicit capability gap.
- Honor product integration policy and expected-target-head checks at the actual write boundary. Bind verification to tested content/configuration and revalidate affected results after changes, including rebase/merge/squash.
- Archive the SquadOps engagement without changing external repository ownership/lifecycle or losing unintegrated contributions. Product builds remain usable with native tooling independently of SquadOps.

# 6. Scope and delivery priority

The lifecycle includes create, import/clone, attach, list/show, validate, update, history, archive/restore, source/workspace management and durable handoff. Technical targets use adapters; repository layout remains product-defined. Production hosting, a new source-control system and replacement Campaign/orchestration semantics are excluded.

Prioritize existing-product registration, managed cloning, native discovery/baseline verification, a first feature contribution, and a second feature after an outside update. Complete lifecycle/rollout hardening and additional onboarding modes as subsequent slices. Greenfield creation is required (Q34, E.4.6) and follows the existing-product proof, which it never substitutes for; direct attachment is a later slice (E.4.7). Game-specific adapters belong to their own SIPs and build on the capabilities in FR-17. Operations enabled in any slice already need their applicable authorization, idempotency and integrity checks.

The implementation details, proposed schemas/routes and migration choices live in the appendices. They are explicitly distinguished from verified contracts at the pinned source revision.

# 7. Primary acceptance demonstration

An external product maintainer supplies an unfamiliar supported repository with a non-sample layout and a scoped feature request. Demonstrate all of the following:

- Registration assigns a stable Project ID and complete out-of-repository metadata with no onboarding changes to product source or required SquadOps files.
- The squad records owner delegation, effective instructions and the agreed build/test results at the pinned unmodified source, including inherited defects or UNVERIFIED checks where present.
- A first Cycle delivers a scoped feature, relevant QA and a traceable contribution through the product's normal acceptance/integration process.
- An outside developer advances the repository or relevant development instructions. A later Cycle detects/reconciles the change, refreshes affected Development Configuration and baseline evidence and delivers another feature through the same Project.
- Internal candidate approval, check results/regression attribution, pending contributions and confirmed integrated revisions remain distinguishable throughout.
- Handoff/archival retains pending work and evidence while the product remains usable with its native toolchain. Existing registered references such as `group_run` retain compatibility.

Greenfield creation is the second required demonstration, after this one (Q34). Target adapters, games among them, are demonstrated by their own SIPs. The detailed Definition of Done is in Appendix E.7.

# 8. The 2.4 parallel development agreement

**Ruled by the owner, 2026-10-17** (Q35, the design review of PR #2401). This SIP is 2.4's feature on the MacBook lane. Outcome Evaluation (proposed, PR #1963) is 2.4's feature on the Spark lane. The lanes develop independently and meet at the contracts in §8.2: the six the owner named, and a seventh the Spark lane's review added, approved by the owner as written, 2026-10-17. Outcome Evaluation's column in §8.2 matches its revision 2's §4.8 (PR #2406, for the owner's acceptance), which turned the Spark lane's review (§8.6) into its design.

## 8.1 Ownership

| | MacBook lane | Spark lane |
|---|---|---|
| owns | Project Lifecycle Management (this SIP) | Outcome Evaluation |
| builds | the Project Record and the registry cutover; the Project Development Configuration; managed clones; inherited verification baselines; Git revisions and their mappings; repository instruction discovery and drift detection; the project CLI and API writes | the held-out scenario store and runner; quality baselines; the intervention ledger's classifications; contribution and the derived metrics; the campaign objective's scenario measure (its §4.7, a SIP-0109 amendment) |
| never builds | an outcome evaluation subsystem: scenarios, a scenario runner, quality baselines or contribution readings | a project model of its own, or behavior that assumes a Project is a predefined sample application |

A change to a file the other lane owns goes through that lane's review (CLAUDE.md, "Versioning & Release Cadence": features are pinned by file ownership). The sandbox (`src/squadops/sandbox/`, SIP-0102) is the Spark lane's. The MacBook lane owns external repository management, managed clones, Git mappings and Project source promotion. Both lanes integrate through the sandbox's existing seams, `WorkspaceStore` and `ExecutionSandboxPort`, and neither creates a second workspace authority or live tree. A change inside the sandbox is a cross-lane task (§8.2.2), never a side effect of either feature.

## 8.2 Shared contracts

| contract | today's seam | this SIP adds | Outcome Evaluation reads or adds | the rule |
|---|---|---|---|---|
| 1. Project identity and source revision | `Project` (`src/squadops/cycles/models.py:293`); `ProjectRegistryPort`; `config/projects.yaml` | the Project Record as the registry entry; the development-baseline and integrated-upstream Git revisions | records the Project ID and the identity of the tree it evaluated; the Git revision is resolved through contract 4's mapping, joined by the cycle ID, and never copied into a result | one registry for every reader; Project IDs immutable; a Git commit is never stored as a sandbox hash or an accepted-tree identity |
| 2. `prepare_cycle()` input and context | `prepare_cycle()` (`src/squadops/api/routes/cycles/cycles.py:387`); `CycleCreateRequest` (`src/squadops/api/cycle_schemas.py:40`, `extra="forbid"`); `cycle_request_body()`; the Campaign launcher (`src/squadops/campaigns/launch_requests.py`); Campaign admission: `CampaignCreateRequest` (`src/squadops/api/campaign_schemas.py:55`) setting `CampaignObjective` (`src/squadops/campaigns/models.py:273`) | typed source context and source preconditions, persisted before dispatch (§D.3); the Development Configuration revision | nothing at `prepare_cycle()` or in a launch request. Phase 1: an optional `scenario_suite` on `CampaignCreateRequest`, stored in Outcome Evaluation's own record and keyed by the campaign. Phase 2: `scenario_suite`, `scenario_target` and `quality_baseline` on `CampaignObjective`. Each lands with a numbered SIP-0109 amendment (its §4.7) | each lane adds its own typed fields and repurposes none of the other's; FR-08's Project eligibility and Outcome Evaluation's objective fields meet at Campaign admission; the standalone and Campaign preparation tests run on every change; SIP-0110's #2179 changes this seam in 2.4.0 too |
| 3. `WorkspaceStore` integration | `src/squadops/sandbox/workspace.py` (SIP-0102) | a Git checkout at a pinned commit exposed as the live tree; verified changes captured back to Git; a mapping from sandbox revision to Git commit | stands up the evaluated tree from its identity (SIP-0109's `FileTree.identity`, `src/squadops/campaigns/evaluator_trees.py:60`) and names it by that identity, never by sandbox revision | sandbox revisions stay content hashes; no second live tree; no scenario file enters a workspace. A sandbox revision ID (`compute_revision_id`, `src/squadops/sandbox/models.py:78`) and a tree identity are different hashes of the same files, and are never compared. A scenario never runs against a live tree: the evaluated tree is started in a disposable copy whose writes are discarded, so nothing a scenario caused is captured into a revision or a commit |
| 4. Campaign accepted-tree identities | `infra/migrations/1630_campaign_accepted_tree.sql`; `src/squadops/campaigns/increment_tree.py` (SIP-0109) | a mapping from each accepted tree to the Git revision it became | reads regression against the previous accepted tree (its §4.1) | SIP-0109 owns the identity; both lanes read it as SIP-0109 defines it; the mapping lives in this SIP's records |
| 5. Evaluation references | Outcome Evaluation's evaluation records (to be built): one per evaluation run, a cycle against one suite | references to them in Project history (FR-09) | produces them: the evaluation ID and suite digest, with the Project ID, the campaign and cycle IDs, and the evaluated and previous accepted tree identities | this SIP stores the reference in Project history. It never stores steps and never recomputes a reading. No scenario result reaches a squad role's inputs through the Project Context or the handoff until Outcome Evaluation's phase 2 is ruled, and after it only the proposal run's (its §4.5) |
| 6. Project instructions and snapshot binding | SIP-0110 §0.7, §A.3.6–§A.3.8; #2179 (2.4.0) | repository instruction discovery; drift findings; the resolver for a repository reference at the unit's pinned commit (§B.5.1) | compared increments read the instruction sets their units pinned; a set that differs between them is a changed listed input (SIP-0110 §0.12) | one store, SIP-0110's; an admitted snapshot changes only by SIP-0110's re-binding |
| 7. Starting the product for evaluation (added by the Spark lane's review; approved by the owner as written, 2026-10-17) | the Development Configuration's `technical.commands_ref` (§B.5); for a blueprint Project, the stack's probe and render profiles (`profile_for_stack`, `src/squadops/capabilities/handlers/probe_runner.py:133`; `render_profile_for`, `src/squadops/capabilities/handlers/route_rendering.py:77`) | the commands to install, build and start the product at a given tree, its readiness check, and the base URLs or entry points it serves, versioned with the Development Configuration | reads those commands at the Development Configuration revision the unit pinned | Outcome Evaluation never infers how to start a product from a sample application; a Project with no declaration reports every scenario `blocked_unverified`, with that reason |
| 8. The derived development profile (added for 2.5 by H.6; H.4) | the Development Configuration (§B.5) and the inherited baseline (FR-20), both this SIP's | a profile recorded with each configuration revision once its inherited baseline is captured there: what the squad's roles depend on in the product, and each gap (`squadops.projects.derived_profile`) | SIP-0109 §24bv reads it for a Campaign's calibration record (point 1), an increment's acceptance on the product's own runner (point 3) and the proposal's input (point 5); SIP-0113 §10l reads whether a start is declared | one profile per configuration revision and baseline capture, never edited; read at the commit and revision the unit pinned; what a gap stops follows from its id and kind (H.6), never from a reader's judgement |

**Every change to a shared contract** names the contract in its PR body, carries the other lane's review, adds a wiring test that enters at the caller the live cycle uses (`docs/TEST_QUALITY_STANDARD.md`, anti-pattern 6a), and is additive: no field is repurposed or removed.

### 8.2.1 What each contract guarantees

The table above gives each contract's owner, producer and consumer. This one gives what an
implementation needs to build against it alone. Fields live with the contract's owner: contracts 3, 4
and 6 use SIP-0102's, SIP-0109's and SIP-0110's as those SIPs define them, and only the three contracts
whose data this SIP or Outcome Evaluation creates get a schema here. Contract 8, added for 2.5, has its
schema in H.6.

| contract | available | absent, stale or unavailable | versioning | minimum contract test |
|---|---|---|---|---|
| 1 | when the Project is `READY`; pinned into a Cycle's source context before dispatch (FR-09) | a Project not `READY` is refused at `prepare_cycle()` with a typed error; an explicit stale precondition is rejected (FR-09); a tree whose Git revision has no mapping yet is recorded by identity alone, marked unresolved, never guessed | `ProjectSourceContext` carries a schema version; fields are only added | `prepare_cycle()` with the fixture's Project: `READY`, not `READY`, and a stale pinned commit |
| 2 | at `prepare_cycle()` for a standalone Cycle; at Campaign creation for a Campaign | an unknown field is refused (`extra="forbid"`); each lane's fields are optional to the other lane | additive typed fields, each owned by one lane | the standalone and Campaign preparation tests, on every change to this seam |
| 3 | when a Git checkout is seeded into the live tree (§8.2.2) | a product the seam cannot carry yet is refused with a named capability gap, never seeded in part | `WorkspaceRevision` as SIP-0102 defines it; the sandbox revision to Git commit mapping is this SIP's record | seed the fixture at a pinned commit; capture a change back to a commit; the mapping resolves both ways |
| 4 | when SIP-0109 records a promotion | an accepted tree with no Git mapping yet is reported as unmapped | SIP-0109's identity, unchanged; the mapping is this SIP's record | IR-5 |
| 5 | when Outcome Evaluation writes an evaluation record | Project history shows *not evaluated*, never an inferred result; a reference whose record cannot be read is kept and marked unresolved | `OutcomeEvaluationRef` carries a schema version; it keeps its name while Outcome Evaluation keeps its own (that SIP's A1) | write the fixture's recorded reference into Project history; read it back; refuse an unknown major version |
| 6 | when SIP-0110 pins the unit's snapshot | as SIP-0110 rules: a binding instruction that cannot be resolved holds dispatch | SIP-0110's | IR-3 |
| 7 | when a Development Configuration revision is confirmed (E.4.2) | no declaration: every scenario is `blocked_unverified`, reason "no start declaration"; a start or readiness failure: `blocked_unverified`, reason "start failed"; a secret the Project has not declared for evaluation, or the owner has not approved: `blocked_unverified`, reason "secret not available" (Q40); a newer revision never applies to a unit already pinned | part of the Development Configuration's schema version | start the fixture from its declaration; a missing declaration; a readiness timeout |
| 8 | when the inherited baseline is captured at a Development Configuration revision (H.4) | no profile at the pinned commit and revision: a Campaign's start is refused, naming it (SIP-0109 §24bv point 1), and a standalone Cycle runs as it did in 2.4, with the absence recorded; a profile at another commit or revision is refused as stale, never read in its place; a blocking gap refuses a Campaign's start, and one that stops `work` refuses a Cycle whose footprint meets its paths, before dispatch | `derived-profile/v1`; fields are only added, and a reader leaves a field it doesn't know unread | read the fixture's recorded profile back as recorded; refuse an unknown major version, a missing field and a stale commit |

**Identifiers never substitute for one another.** A Project ID, a Git commit (40 hexadecimal
characters), a sandbox revision ID (`compute_revision_id`), a Campaign tree identity
(`FileTree.identity`) and an evaluation ID each name one kind of thing. A record that needs another kind
resolves it through a mapping, and a consumer that receives an unknown schema major version refuses it
with a typed error rather than reading part of it.

**Secrets in an evaluation (Q40, ruled by the owner 2026-10-17; Outcome Evaluation's A4 is the same question).** The runner resolves only the secret references a Project declares for evaluation and the owner approves for that Project: test credentials, never the product's production secrets. They are resolved into the disposable copy's environment when it starts, are never written to a file, a log, a record or a squad agent's input, and are discarded with the copy.

Illustrative schemas (names may change in the PRs that build them; the meanings may not):

```yaml
# Contract 1: produced by this SIP, read by Cycle preparation, the Campaign launcher and Outcome Evaluation
ProjectSourceContext:
  schema: project-source-context/v1
  project_id: str                          # the registry's ID, immutable
  record_version: int                      # the Project Record's version
  development_configuration_revision: int
  repo_uri: str                            # the authoritative external locator
  development_baseline_commit: str         # Git commit, 40 hex characters
  integrated_upstream_commit: str | null   # last confirmed integrated revision
  pinned_commit: str                       # what the unit's tree is seeded from (H.9)
  pinned_from: project_baseline | campaign_branch
  previous_verification_ref: str | null    # a campaign_branch pin's regression baseline (H.9)

# Contract 5: produced by Outcome Evaluation, stored by this SIP in Project history
OutcomeEvaluationRef:
  schema: outcome-evaluation-ref/v1
  evaluation_id: str                       # Outcome Evaluation's record ID, opaque here
  suite_digest: str                        # the suite's content digest
  project_id: str
  campaign_id: str | null                  # null only outside a campaign: the reference scenario (SIP-0109 §11a, #1804) and #1959 replays
  cycle_id: str
  evaluated_tree_identity: str             # SIP-0109 FileTree.identity
  previous_accepted_tree_identity: str | null

# Contract 7: in the Development Configuration, under technical.commands_ref; read by Outcome Evaluation's runner
start:
  working_directory: .                     # repository-relative
  install: [[argv...]]                     # optional
  build: [[argv...]]                       # optional
  start: [argv...]                         # required for evaluation
  readiness: {kind: http | tcp | command, target: str, timeout_seconds: int}
  entry_points:                            # at least one
    - {kind: http_base | ui_base | other, url: str}
  evaluation_environment: {NAME: secret://ref}   # test credentials declared for evaluation, owner-approved per Project; never production secrets (Q40)
```

### 8.2.2 How a Git checkout becomes the live tree

- **Seeding:** the MacBook lane checks out the pinned commit in its managed clone and seeds the Cycle's
  live tree through `WorkspaceStore.seed(cycle_id, files, origin=…)`
  (`src/squadops/sandbox/workspace.py:180`). The sandbox cuts the first revision, and this SIP records
  the sandbox revision ID beside the commit.
- **Capture:** a verified change is read back through the sandbox's revisions (`current_files()`,
  `get_revision()`), written into the managed clone and committed there. This SIP records the commit
  beside the sandbox revision it came from. The sandbox never runs Git.
- **Three changes inside the sandbox, each a cross-lane task:** the Spark lane owns the files and reviews
  them, and the 2.4 plan's D12, ruled 2026-10-17, has the Spark lane build them and the MacBook lane review each
  as its consumer (`docs/plans/2-4-0-plan.md`).
  - **X-1, a revision origin for a Git checkout.** `RevisionOrigin` is a closed set: `scaffold_seed`,
    `agent_patch`, `promoted_outputs`, `acceptance_assembly` (`src/squadops/sandbox/models.py:23`).
  - **X-2, binary files.** `seed()`, `current_files()` and revision persistence read and write UTF-8 text
    only. Until X-2 ships, a product with binary files is refused at seeding with that capability gap,
    and none of its files are dropped.
  - **X-3, a product's declared commands, in a disposable copy.** `ExecutionSandboxPort` runs a stack's
    install, build, tests and start (`src/squadops/ports/sandbox.py:33`), and `start_application` mounts
    the cycle's live tree and runs the app as its owner, so the app can write its state there
    (`adapters/sandbox/container_backend.py:157-164`, `:316-321`). Contract 7 needs the sandbox, or the
    evaluation runner, to run a product's own declaration at the revision the unit pinned, and to start
    that revision in a disposable copy built from it and discarded afterwards, never the live tree
    (contract 3). Declared commands keep the sandbox's least-privilege posture (`cap_drop_all`,
    `no_new_privileges`, the workspace owner's uid).
- **Neither feature waits on the other's internals:** E.4.2 works for text-only products before X-2, and
  the fixture (§8.2.3) stands in for each lane's outputs until they ship.

### 8.2.3 The shared fixture and contract tests

- **One fixture product,** small and unfamiliar: its own layout (no SquadOps scaffold), native build, test
  and start commands, one check that fails before any change (IR-9's inherited failure) and one binary
  asset (X-2). It is kept as files and made into a Git repository by the test that uses it, so either
  machine runs it alone.
- **Each lane's outputs, recorded beside it:** a `ProjectSourceContext`, a Development Configuration with
  its start declaration, a workspace-to-commit mapping and an inherited baseline (the MacBook lane's), and
  an `OutcomeEvaluationRef` (the Spark lane's). 2.5 adds the MacBook lane's derived profile (contract 8,
  H.6). Each comes valid, with a required field missing, with an unknown schema major version and with a
  stale commit.
- **Contract tests enter at the production seams:** `prepare_cycle()` and the Campaign launcher
  (contracts 1 and 2), `WorkspaceStore.seed()` (contract 3), the Project history write (contract 5) and
  the evaluation runner's start (contract 7). Contract 8's reader is held to the fixture first, and its
  seams' tests land with the PRs that build them (H.6). Contracts 4 and 6 keep SIP-0109's and SIP-0110's
  tests, with IR-5 and IR-3.
- **It lands first,** as one PR both lanes review, before either lane's first contract PR. The MacBook
  lane writes it, and the Spark lane adds its recorded `OutcomeEvaluationRef` in the same PR (the 2.4
  plan's D12). A change to it is a shared-contract change (G4).

## 8.3 What each lane may rely on

- **This SIP evaluates no outcomes.** Its checks are the product's own build and test checks, run through the existing verification path (FR-10, FR-20) and reported as check results (PASS, FAIL, UNVERIFIED) with regression attribution. They are verification records. Independent held-out scenarios, quality baselines (Lighthouse, axe, lint), the intervention ledger and contribution are Outcome Evaluation's, and this SIP stores references to them.
- **Outcome Evaluation takes a Project as any registered product:** an existing external repository with its own layout and tooling, a greenfield product, or a reference application. Scenario surfaces come from the scenario's authors and the Project's own interface; a scenario that cannot run reports `blocked_unverified` (its §4.1). A sample application's routes, fixtures or interface manifest are never a default.
- **Held-out scenario independence, as this SIP keeps it:**
  1. Scenario steps and checks never enter the Project Record, the Development Configuration, the Project Context (FR-04), handoff metadata (FR-09), a project instruction or its references (SIP-0110), a managed clone, a workspace, the product repository, a squad task's inputs or any squad agent's container. The scenario runner runs outside every squad agent's container.
  2. Scenarios are stored outside every location this SIP manages: the product repository, the managed clone cache and the workspace roots.
  3. Repository instruction discovery reads the product repository only. A scenario store is never an instruction source.
  4. This SIP's records hold the evaluation record's reference (contract 5). No scenario result reaches a squad role through the Project Context or the handoff until Outcome Evaluation's phase 2 is ruled; after it, only the proposal run sees each scenario's goal and result (its §4.5).
  5. IR-4 (§8.4) tests 1–4.

### 8.3.1 Status vocabularies

Four vocabularies, each recorded where it is produced, and none standing in for another. They map onto
SIP-0096's evidence families rather than adding a scheme.

| vocabulary | values | recorded by | SIP-0096 | rules |
|---|---|---|---|---|
| native check result | `PASS`, `FAIL`, `UNVERIFIED`, each with an attribution: `inherited`, `introduced/regressed`, `resolved`, `unverified attribution` (FR-10, FR-20) | this SIP, per check | executed-and-passed, executed-and-failed, not-executed | an inherited `FAIL` is never an introduced regression; `UNVERIFIED` never credits |
| evaluation result | passed, failed, `blocked_unverified` (Outcome Evaluation's revision 2, §4.1) | Outcome Evaluation's record | the same three families | a missing runner, a missing start declaration or a failed start is `blocked_unverified`, never passed; an evaluation never rewrites the inherited baseline |
| scenario applicability | applicable, not applicable | Outcome Evaluation, per scenario | none: *not applicable* is not evidence | counted in no rate; never reported as `blocked_unverified` or as passed |
| integration execution | run, *not run* | the integration record (§8.4) | none | a *not run* record carries §8.5's four fields |

The phase-1 boundary holds across all four: no evaluation result reaches a squad role before Outcome
Evaluation's phase 2, and after it only the proposal run (§8.2 contract 5).

## 8.4 Integration regression scenarios

Each enters at the seam the live cycle uses and asserts what reaches the other lane.

| id | scenario | what it proves | lane |
|---|---|---|---|
| IR-1 | After the registry cutover, `group_run`, `hello_squad`, `run_crysis`, `play_game` and `agent_chess` create Cycles through `cycles create` and `POST /api/v1/projects/{project_id}/cycles` | the same IDs, PRD resolution, cycle and run IDs and artifact paths; `projects list/show` changed only by added fields | MacBook |
| IR-2 | One Project at one pinned revision, launched standalone and through the Campaign launcher | both reach `prepare_cycle()` with the same typed source context and Development Configuration revision, and each pins a SIP-0110 snapshot under its own snapshot owner | MacBook, with SIP-0110's #2179 |
| IR-3 | A Campaign is admitted; an outside commit then changes a repository instruction source | the Campaign's later Cycles keep the admission binding and carry a drift finding; a standalone Cycle created afterwards binds the new content; a re-binding changes the Campaign only as a recorded intervention (restated by H.3, after SIP-0110 §5ad and H.2) | MacBook, with SIP-0110's #2179 |
| IR-4 | An increment of an external Project runs with a scenario suite | no scenario step in any rendered prompt (Outcome Evaluation §7, prediction 2), any stored squad task envelope, any squad agent's container, the Project Context, handoff metadata, a project instruction, the managed clone, a workspace or the product repository; no scenario result in the Project Context or the handoff before phase 2 | both |
| IR-5 | An accepted increment of an external Project | sandbox revision, Git commit, Campaign accepted tree and Outcome Evaluation result resolve to one another through this SIP's mappings, and none is stored in another's field | both |
| IR-6 | An external Project with its own layout and no SquadOps interface manifest runs through Outcome Evaluation, started by contract 7's commands | scenarios run on the surfaces their authors declare or report `blocked_unverified`; a surface kind the product lacks is recorded not applicable; nothing falls back to a sample application | Spark |
| IR-7 | A greenfield Project, created at an owner-approved external destination, runs its first Campaign (after E.4.6 ships) | Outcome Evaluation reads it as it reads any other Project | both |
| IR-8 | A Project registered after the cutover | `projects show`, standalone creation, the Campaign launcher and Outcome Evaluation's reads see it at once, with no YAML shadow | MacBook |
| IR-9 | A product with an inherited failing native check | the check stays FAIL with attribution `inherited`; Outcome Evaluation's reading of the same increment is its own; neither record derives from or rewrites the other | both |
| IR-10 | The counted regression pair on a deploy carrying both lanes, with `lessons: disabled` (SIP-0110) | the cadence policy, pulse-boundary checks and correction paths are unchanged, and the pair holds its verdict; a difference in pulse or correction behavior is a finding | both |

## 8.5 Release and integration gates

| gate | when | condition | status |
|---|---|---|---|
| G1 | until acceptance | this PR stays proposal-only: no SIP number, no issues, no placement | ruled 2026-10-17 |
| G2 | until the owner creates one | no integration branch | ruled 2026-10-17 |
| G3 | before acceptance | the Spark lane's compatibility review of §8.2 recorded in §8.6 | ruled 2026-10-17 |
| G4 | every PR touching a shared contract | §8.2's rule: the contract named, the other lane's review, a wiring test, additive only | ruled 2026-10-17 (approved as written) |
| G5 | on the integration branch, when the owner opens it | IR-1 to IR-10 are the integration's evidence, run on a deploy carrying both lanes. Each lane's 2.4 feature is done on its own evidence; an IR scenario whose other-lane prerequisite has not shipped reports *not run*, with its reason, in the cut record | ruled 2026-10-17 (approved as written, as the Spark lane's review revised it) |
| G6 | the 2.4 cut | IR-1 to IR-10 pass on the cut deploy, or report *not run* with the missing prerequisite named (G5). IR-4 to IR-9 need Outcome Evaluation's phase 1 only; its phase 2 is conditional (the 2.4 plan's D4) and not required; the brownfield demonstration (§7) is pre-registered and read; greenfield (E.4.6) is shipped; the cut record states what each lane's evidence does not cover (CLAUDE.md, "Release cut") | ruled 2026-10-17 (approved as written, with the Spark lane's phase 2 clause; its greenfield clause ruled the same day: shipped) |
| G7 | the 2.4 measurement window (the 2.4 plan's D3) | both lanes agree on the window's frozen deploy, and neither lane deploys a change inside the window | ruled 2026-10-17 (approved as written; proposed by the Spark lane's review) |

**Evidence tiers and *not run*** (the owner's clarification of G5 and G6, 2026-10-17):
- *development integration evidence:* the integration scenarios, run on a deploy carrying both lanes (G5);
- *feature completion evidence:* each feature's own acceptance criteria. For this SIP, those are E.7,
  the brownfield demonstration (§7) and the greenfield proof;
- *release acceptance evidence:* the cut record (G6).

*Not run* applies only to an integration scenario whose prerequisite from the other lane has not shipped.
It never covers a lane's own acceptance demonstration: the brownfield demonstration and the greenfield
proof are run and read. A *not run* record names the missing prerequisite, the shared contract affected,
the capability whose evidence is absent, and whether the release claim is affected. Outcome Evaluation's
phase 2 stays conditional on its measurement and is not required for this SIP's completion.

**The 2.4 plan** (`docs/plans/2-4-0-plan.md`, adopted 2026-10-17, #2387) schedules what this section states: the lanes (§8.1), the seven contracts and
the fixture (§8.2), IR-1 to IR-10, G4 to G7, both demonstrations, phase 2's condition and the frozen
window deploy. This SIP states them; the plan sequences them.

## 8.6 The Spark lane's compatibility review

**Given 2026-10-17** (19:20 ET), by the Spark lane's supervisor session (Claude Code on the Spark), on §8.1–§8.6 at `b4bbeb56`: PR #2401's comment of 2026-10-17 (`issuecomment-6242996612`). Gate G3 is met.

**It rests on** Outcome Evaluation revision 1 (`sips/proposed/SIP-Outcome-Evaluation.md` on `main` at `9fa8b5e8`, last changed in `903c046f`: §4.1–§4.7, §6, §7), the 2.4 plan draft (#2387 at `11066598`, §1.2–§1.4) and `main`'s code at `9fa8b5e8`. Outcome Evaluation's design review (the 2.4 plan's D2) is not ruled, so an answer past revision 1 is the Spark lane's **intent**, not ruled design. It found nothing in conflict with the owner's four constraints.

| question | the Spark lane's answer | where this SIP takes it |
|---|---|---|
| 1. Does Outcome Evaluation pin anything at `prepare_cycle()` or at Campaign admission? | Nothing at `prepare_cycle()` or in a launch request. At Campaign admission, its §4.7 fields on `CampaignObjective`, set by `CampaignCreateRequest`; phase 1's suite is pinned on the campaign at creation (intent) | contract 2 |
| 2. How is the evaluated tree named? | By SIP-0109's tree identity with its cycle ID: `FileTree.identity` for the tree it ran on, `AcceptedTree.identity` (`src/squadops/campaigns/progress.py:612`) for the one it compares against. Never by sandbox revision (a different hash of the same files) and never by Git commit (a candidate has none yet). **Unverified:** whether a candidate's evaluated identity equals the identity its promotion records; the join to the accepted tree goes through the cycle ID | contracts 1 and 3 |
| 3. Surfaces for a Project with no interface manifest or no browser surface? | Revision 1 can evaluate only a SquadOps blueprint app; revision 2 changes that (intent). A scenario declares its own surfaces by kind (HTTP endpoints, browser pages, later others such as FR-17's game surfaces); a manifest, where one exists, only checks they exist; a scenario sets up its own data. With no browser surface, browser scenarios, Lighthouse and axe are *not applicable*, apart from `blocked_unverified`; a surface kind with no runner yet is `blocked_unverified`. Lint is recorded as not measured off the scaffold stacks, and the product's own linter is never used in its place (that is FR-20's inherited check). Starting the product needs a declaration Outcome Evaluation cannot own | contract 7; IR-6 |
| 4. Where are held-out scenarios stored? | A store of their own in the runtime API's Postgres, behind their own port, with no route a squad agent's identity can read; not the artifact vault. The runner fetches the steps by suite digest per run, holds them in memory, and runs outside every squad agent's container (intent; where, is for Outcome Evaluation's design review) | §8.3 item 1; IR-4 |
| 5. Which identifier does Project history reference? | The evaluation record's ID with the suite's content digest: one record per evaluation run, since one cycle can be evaluated more than once (a re-run after `blocked_unverified`, a #1959 replay, a second suite) | contract 5 |
| 6. Do compared units' pinned instruction sets need to match? | Not for a per-increment reading: a scenario reads the app, and a campaign's increments share its admission binding. For a comparison of squad behaviour across units, they are a listed input, never a gate (SIP-0110 §0.12) | contract 6, as drafted |

**Changes it asked for, all applied in revision 6:**
- *Conflicts:* outcome results kept out of squad roles' inputs before phase 2, and after it given only to the proposal run (contract 5, FR-04, FR-09 item 4, §8.3 item 4); no scenario against a live tree (contract 3); squad task inputs and squad containers added to the independence list and IR-4 (§8.3 item 1); each lane done on its own evidence, with a *not run* allowance in the cut record (G5, G6), and the window's frozen deploy (G7).
- *Corrections:* contracts 1, 2 and 3; IR-7 reads "its first Campaign", since Outcome Evaluation's unit is a campaign's calibration and its increments (its revision 1 §4.1–§4.2).
- *Missing:* contract 7, how the product is started for evaluation; approved by the owner as written, 2026-10-17.
- *Agreed as drafted:* §8.1; contracts 4 and 6; §8.3 items 2, 3 and 5; IR-1 to IR-3, IR-5, IR-8 to IR-10 (IR-10's pair is standalone cycles, so Outcome Evaluation does not run in it); IR-6 once contract 7 exists; G1 to G4; G6 with its phase-2 change.

**Its review of revision 7** (2026-10-17, PR #2401's comment `issuecomment-6244205163`, read at `3755c352`) agrees with §8.2.1, §8.3.1 and the fixture, and found nothing that conflicts with Outcome Evaluation's revision 2 as the Spark lane intends it. Its two changes are applied: X-3 starts a pinned revision in a disposable copy, and `OutcomeEvaluationRef.campaign_id` is nullable. It raised Q40, how secrets reach an evaluation, which the owner ruled the same day as recommended: evaluation-scoped, owner-approved test credentials only (§8.2.1). Its design notes on X-1 to X-3 are for their G4 reviews.

**What the Spark lane changes on its side,** in Outcome Evaluation's revision 2 for the owner's design review: scenarios declare their surfaces, a manifest is optional, and the runner runs outside the squad's containers (its §4.1); phase 1's suite is pinned on the campaign; the evaluation record and its ID; *not applicable* kept apart from `blocked_unverified`; and its *outcome* term renamed before phase 1 ships (the portfolio's Q3), which contract 5's names follow.

# 9. Detailed contracts and implementation appendices

The directional requirements above and the functional requirements below are normative. Tables/examples explicitly labeled illustrative or proposed describe unimplemented additions; Appendix A records inspected implementation facts. Appendix F preserves the pinned source evidence.

| Appendix | Contents |
|---|---|
| A | Verified implementation baseline, execution semantics and problem statements |
| B | Detailed source/workspace design, the Project Record and Development Configuration, and the external repository contract |
| C | Functional requirements FR-01 through FR-21 and non-functional requirements |
| D | Existing CLI/API contracts, proposed additions and compatibility checks |
| E | Implementation plan, primary delivery path, migration, roles and Definition of Done |
| F | Concept/traceability models, related SIPs, remaining decisions and source references |
| G | Document revision history |

# Appendix A — Verified implementation baseline and problem statements

## A.1 Verified implementation baseline

The source baseline above was inspected after a fast-forward pull. Repository-relative evidence is recorded in Appendix F.5.

| Area | Implemented at the inspected revision | Required lifecycle delta |
|---|---|---|
| CLI | Typer groups `projects`, `cycles`, `campaigns`, `artifacts` and `baseline` are registered in the existing `squadops` executable. `projects list/show` have hidden `ls/cat` aliases. | Extend `projects` with lifecycle writes and richer reads. Preserve existing names and aliases. |
| Project API | `GET /api/v1/projects`, `GET /api/v1/projects/{project_id}`, and `GET /api/v1/projects/{project_id}/prd-content`. | Add authenticated lifecycle writes on the existing resource surface; evolve responses compatibly. |
| Registry | `ProjectRegistryPort` exposes `list_projects()` and `get_project()`. Runtime constructs `create_project_registry("config")`. `ConfigProjectRegistry` loads and caches `config/projects.yaml`, which it identifies as the canonical runtime source. | Add durable writes and an explicit provider cutover; do not introduce a registry that existing readers bypass. |
| Project model | `project_id`, `name`, `description`, `created_at`, `tags`, `prd_path`. Existing entries include `hello_squad`, `run_crysis`, `group_run`, `play_game`, and `agent_chess`. | Add lifecycle, ownership, source, quality and accepted-source metadata (the Project Record) and a Development Configuration reference while preserving existing fields/IDs. |
| Cycle creation | `squadops cycles create <project_id> --squad-profile <id>` uses request profiles, optional `--prd`, `--set`, and `--notes`; posts to `/api/v1/projects/{project_id}/cycles`. Creation starts the first run immediately. Server-side `prepare_cycle()` resolves the Project through the existing registry. | Enrich that shared preparation path with Project eligibility and pinned source/workspace context. No alternate launch command or execution path. |
| Cycle persistence | The implemented table is `cycle_registry`, with `project_id TEXT NOT NULL`; Runs have their own records. The inspected migrations do not define the earlier draft's `projects` table or `execution_cycle` table. | Add the Project persistence migration and backfill before enforcing database referential integrity. Preserve `cycle_id` and `run_id`. |
| Artifacts | `ArtifactVaultPort`, runtime-selected filesystem adapter, project/cycle/run-scoped artifact APIs and PRD ingestion already exist. Default artifact root is `data/artifacts`. | Store new lifecycle evidence through existing artifact contracts, adding metadata only where needed. |
| Workspaces | Sandbox `WorkspaceStore` already provisions per-Cycle live trees, hash-pinned revision manifests, HEAD pointers, stale-base protection and leases. The configured default root is `cycle_data/sandbox`. | Add external repository bindings and managed clone/branch management integrated with these sandbox boundaries. |
| Version control | `VersionControlPort` and the Git adapter already provide status, commit and push; `PathValidatedVCS` applies the existing path policy. | Reuse those boundaries and add the missing repository provisioning/import, exact-revision checkout/worktree and expected-base promotion capabilities. |
| Baselines and continuity | `baseline set/get/list` manage per-type artifact pointers. Campaigns already retain accepted tree identities, accepted Cycle IDs, promotion decisions and increment seeding. | Add a Project-level accepted Git revision and explicit mapping to artifact/Campaign/sandbox identities. Preserve existing promotion authority. |
| Campaigns | SIP-0109 CLI/API, policy, control log and launcher already exist. Campaign launches use the shared cycle request builder and preparation path. | Carry Project eligibility/source context through that launcher; preserve Campaign control semantics. |

No `CycleDataStore` exists in `src/` or `adapters/`. SIP-0047 (`sips/implemented/SIP-0047-Cycle-Data-Layout-Project.md`, originally `SIP_CYCLE_DATA_STORE.md`) specified it, a `projects`/`execution_cycle` schema and the `cycle_data/<project_id>/<ECID>/` layout, where ECID is its execution cycle ID. Its store was built in the v0 tree and removed with `_v0_legacy/` (`dd105d1a`, 2026-02-01); no migration creates its tables; and its one remnant is `CycleDataConfig` (`cycle_data.root`, `src/squadops/config/schema.py:723`), which nothing reads. **Retired as a runtime contract (Q30, the owner, 2026-10-17; SIP-0047 §12a):** its implemented status stays as history, its principles of durable Project identity, traceability and durable evidence carry into this SIP (E.2), and neither its store nor its layout is restored. This SIP requires no storage-layout replacement and no second artifact service.

**Reuse is mandatory:** existing CLI commands call the existing API client; existing API readers continue through `ProjectRegistryPort`; standalone and Campaign-launched Cycles use the same Project-aware preparation path. Implementation planning identifies missing capabilities and integration changes, rather than reconsidering whether to reuse the existing CLI.

## A.2 Execution semantics: SIP-0070's Cycle and Pulse

The implemented Cycle/Run orchestration remains the execution authority, and SIP-0070 defines its terms (§4 and §4.1, as built in `src/squadops/execution/pulse_boundary_runner.py`):

- **Cycle:** the governed execution container, with its Runs, gates and correction loop (SIP-0086).
- **Pulse:** a bounded execution interval set by cadence limits (`max_pulse_seconds`, `max_tasks_per_pulse`, overridable in a request profile's `defaults.cadence_policy`). The executor closes it between dispatches and never preempts a task in flight. Guardrail checks run at its boundary, with their bounded repair loop. A Pulse means "safe to continue", and is not an outcome container.
- **Task:** the atomic unit of work.

Recovery is the repair loop at a pulse boundary and the correction loop's decisions, its rewind included (SIP-0086). Projects, Campaigns, repositories, workspaces and reference benchmarks MUST NOT introduce alternative Cycle lifecycle authority, close a pulse or change cadence. This SIP preserves current Cycle and Pulse behavior (IR-10).

**The Pulse IDEAs are history (Q33).** `docs/ideas/IDEA_Cycle_Orchestrator_Pulses_and_Surges.md` and `docs/ideas/IDEA_Cycle_and_Pulse_Execution_Model.md` are kept as non-normative design history, each headed as such. Their Pulse is a coordination-topology change that only the orchestrator emits and that marks the legal rewind boundary, and their Surge groups the tasks begun at one Pulse. SIP-0070's Pulse is cadence-bounded instead, and the code holds no Surge. Where they differ, SIP-0070 and the code govern.

## A.3 Why this matters now

Godot and Roblox support is useful only if SquadOps can build genuine applications independently of its test fixtures. A game development SIP, filed separately (Q33; `sips/proposed/SIP-Game-Development-Platform.md`, PR #2405), builds on this one through the capabilities FR-17 lists. Game engines are technical targets of ordinary Projects, with no project registry or orchestration of their own.

This SIP also supports web applications, APIs, utilities, and subsequent supported development domains.

## A.4 Problem statements

**P-01 — Manual enrollment.** The current YAML registry contains predefined Projects and exposes lookup operations. Operators can configure additional entries, but there is no implemented CLI/API lifecycle flow to provision and enroll a new product from intent or an existing repository.

**P-02 — Unclear Project vs execution scope.** A transient Cycle/run can be mistaken for the persistent identity of the application being built.

**P-03 — Insufficient workspace ownership.** Cycle artifact directories and agent scratch directories do not by themselves define who owns an application's persistent source or how a subsequent Cycle resumes from it.

**P-04 — Repository authority and targeting.** The external product repository must remain the source of truth. A Project record needs an explicit upstream, branch/revision and clone/workspace mapping so internal development copies cannot be mistaken for product ownership or silently replace external changes.

**P-05 — Repository-neutral onboarding.** Independent products need safe registration and clone/attach flows that preserve existing layout, history, tooling and contribution rules. A managed clone must not require conversion into a sample app or a prescribed SquadOps source structure.

**P-06 — Project-level source continuity.** Artifact baselines, sandbox revisions and Campaign accepted-tree continuity already exist. The missing contract binds those identities to an external product repository, approved development revision and confirmed upstream integration, including standalone Cycles and work across Campaigns.

**P-07 — Benchmark execution may be a special case.** Reference-app fixtures must not become the only way to launch, test, or score projects.

**P-08 — Integrate existing Campaign authority.** Campaign orchestration is implemented. Project lifecycle must supply eligibility and source context to its launcher without creating a competing launch/promotion path. Existing budget and safety limits remain valid; they are not a predetermined schedule of Cycles.

**P-09 — Missing project governance.** Project state, archival semantics, authorization, allowed workspace roots, permitted repository operations, and multi-project isolation need explicit rules.

**P-10 — Weak promotion/recovery boundaries.** A failed or rewound Cycle must not silently replace accepted Project source or destroy committed work and history.

**P-11 — Extend existing observability.** Project list/show and Campaign/Cycle history views already exist. They need lifecycle, source baseline, workspace readiness and independent-project metadata rather than a separate portfolio registry.

# Appendix B — Detailed Project and external source design

## B.1 Canonical concepts and cardinality

| Concept | Meaning | Persistence / relationship |
|---|---|---|
| **Project** | SquadOps identity and development engagement record for an independently owned product | Persistent metadata; may have many Campaigns and Cycles; references external source |
| **Project Record** | The registry's entry for a Project: identity, lifecycle status, external product authority and delegation, the external source binding, and the development-baseline and integrated-upstream revisions | Authoritative in the selected Project registry (`ProjectRegistryPort`), which stays the source of Project identity and lifecycle (Q32); versioned; extends today's `Project` fields |
| **Project Development Configuration** | Versioned: repository-native commands, working directories and toolchain, the technical target, workspace mode, the repository's instruction sources, and quality-contract and benchmark-profile references | Stored with SquadOps Project metadata; no required file in product source; its revision is pinned when a unit is admitted (§B.5.1) |
| **Product Source** | Externally owned authoritative repository and its product-defined structure | Can be maintained independently of SquadOps; referenced by Project metadata |
| **Managed clone/cache** | SquadOps-controlled copy used to obtain and stage product source | Rebuildable from pinned revisions; does not replace external repository authority |
| **Project Workspace** | Isolated working copy used to build or inspect a Project | Managed; can be recreated from known source revision |
| **Campaign** | Outcome-oriented initiative for a Project | Optional; zero-to-many per Project; adaptive Cycles, not predetermined count |
| **Cycle** | Governed experiment/configuration record operating on exactly one Project | One Project per Cycle; may have multiple Runs and optionally reference one Campaign |
| **Run** | Single execution attempt for a Cycle | Retains existing `run_id`, sequence, status and evidence associations |
| **Reference application** | Project with repeatable evaluation configuration | Metadata/classification; **not** a parallel execution type |
| **Benchmark run** | Evaluation of a Project against an identified fixture/quality contract | A Cycle or linked evaluation result; separate from the Project's core identity |
| **Artifact vault / Cycle evidence** | Implemented artifact storage and evidence references | Project/Cycle/Run association through `ArtifactVaultPort`; preserve IDs and current readers |
| **Artifact baseline** | Existing per-type Project artifact pointer | Managed by `baseline set/get/list`; does not itself update a Git branch |
| **Campaign accepted tree** | Existing accepted content identity and manifest for Campaign increments | Retains Campaign promotion authority; explicitly map to Project source revisions |

**Invariants:**

- Every new governed Cycle MUST continue to resolve exactly one valid `project_id` through the existing registry; add eligibility and source-context checks to that resolution.
- A Project MUST NOT be identified by its current Cycle ID, Campaign ID, directory basename, or Git branch.
- A Project MAY exist without a Campaign.
- A Campaign MUST NOT be treated as a container with a predetermined fixed count of Cycles. Existing policy limits on cost, time or maximum Cycles remain enforceable.
- A Project MAY participate in multiple sequential or overlapping Campaigns subject to execution/branch safety policies.
- Reference-app status MUST NOT change which Cycle orchestration path is used.
- Project source locations are independent of artifact storage and the framework repository by default. Existing sandbox roots are preserved unless explicitly migrated.
- A completed Cycle is **not automatically** an accepted Project baseline; promotion requires its own policy and evidence.
- Product source remains portable and independently usable. SquadOps registration imposes no application layout, build system or required repository files.
- The SquadOps Project owns development metadata and execution records; the external product repository owns authoritative source history and integration rules.
- An approved development candidate and an integrated upstream revision are distinct states; internal acceptance does not imply an external merge or push.

## B.2 Logical architecture

```text
Existing squadops CLI: projects / cycles / campaigns / artifacts / baseline
                              |
                 Existing API client + authentication
                              |
             Existing /api/v1 resource routes, extended
                              |
        Project Lifecycle service + existing ProjectRegistryPort
                              |
  Single selected registry provider: Project Record + Development Configuration
                              |
      External authoritative repo + pinned development/integrated refs
                              |
       Managed clone/worktree + repository-native build/test adapter
                              |
       Existing standalone create or Campaign-governed launcher
                              |
           Shared Project-aware Cycle/Run preparation
                              |
             Existing orchestration, build and QA
                              |
           Existing ArtifactVaultPort + evidence records
                              |
       Reviewed candidate -> authorized external contribution/integration
```

The CLI remains an API client. Filesystem/Git operations run in authorized runtime services or workers, not as a second lifecycle implementation embedded in the command handler.

## B.3 Repository, workspace, and Cycle output are distinct

**Authoritative product repository:** durable, externally owned Git source and assets, remote-hosted or at an external local path. The SquadOps Project records its locator, product-defined refs and relevant subdirectory boundaries. Product maintainers retain control of its layout, build/test tooling, contribution rules and integration policy.

**Managed clone and workspace:** SquadOps may clone the external repository into its own configured cache, then use isolated branches/worktrees at pinned revisions for Cycles and Campaigns. Management controls the checkout location, lease, permissions and evidence capture. It does not grant authority to restructure the product. Disposable working copies can be recreated after all unintegrated work is durably retained; the external repository remains authoritative.

**Cycle evidence:** immutable or versioned artifacts and references associated with Project, Cycle and Run through existing artifact and telemetry services. New Development Configuration revisions, handoffs and source-promotion evidence reuse `ArtifactVaultPort` where appropriate.

Current default layouts (preserved by this SIP):

```text
data/artifacts/
  <project_id>/<cycle_id>/<run_id>/<artifact_id>/
    metadata.json
    <content filename>
  <project_id>/_unattached/<artifact_id>/   # artifacts without Cycle/Run linkage
    metadata.json
    <content filename>
  <project_id>/.baselines.json

cycle_data/sandbox/
  <cycle_id>/
    workspace/
    revisions/<revision_id>.json
    revisions/HEAD
    lease.json
```

Managed product clones and Git-backed workspaces are a **new capability**. Their host-side layout is an internal storage detail, independent of the product repository's internal tree. Illustrative configured locations are:

```text
/var/lib/squadops/repo_cache/<project_id>.git/    # clone/cache of external upstream
/var/lib/squadops/project_workspaces/<project_id>/<cycle_id>/
```

The repository/workspace adapter must state how a checked-out source revision is exposed to the existing sandbox, and how verified changes are captured back into Git. Reuse sandbox path checks, revision preconditions and lease semantics; do not create a second conflicting live tree or reinterpret a sandbox content hash as a Git commit SHA.

The authoritative product source may reside on any approved external Git host or filesystem root. A managed clone is the normal development option for existing products; writing in place in an approved existing checkout is the optional direct attachment (FR-02, E.4.7), within explicit permissions and isolation policy. Never presume the framework repository or sample tree is the product destination.

## B.4 Single project representation; optional benchmark profile

`group_run` and `hello_squad` are already registered Projects. Preserve their IDs, tags and PRD resolution; new independent Projects and future `GameBench-01` use that same registry model.

A benchmark profile attaches:

- immutable fixture/brief version;
- known expected behaviors;
- runner/test fixture identifier;
- expected scoring contract and baseline;
- classification tags such as `reference`, `benchmark`, or `internal`.

These attributes are **optional** and do not determine whether Project creation or Cycle execution is permitted.

Reference source MAY remain at its legacy path until migrated. The registry/source adapter must represent this without special-casing the project's Cycle FSM.

### B.4.1 Where a stack and a benchmark are declared (SIP-0105, SIP-0108)

- **SIP-0105's stack blueprints** describe the stacks SquadOps scaffolds (`fullstack_fastapi_react`, `nextjs_ts`). A greenfield Project built on one names the blueprint in its Development Configuration and does not restate it. An existing product's layout and tooling are its own: its Development Configuration records them, and no blueprint is applied to it.
- **SIP-0108's benchmark registry** holds graded counted rolls, each with its assessment and code lineage. A Project's benchmark profile (above) names what a reference Project is evaluated against. The profile holds no grades and the registry defines no Project. A registry row cites the Project ID, as its cycle does, and once this SIP ships it can cite the Project's source revision and Development Configuration revision as lineage.
- **Outcome Evaluation's held-out scenarios** are a third corpus, in their own store (§8.3). A benchmark profile never holds scenario steps.

## B.5 Project Record and Project Development Configuration

Two records take the place of revision 4's *Project Manifest* (Q32; SIP-0103 owns the word *manifest*):

- the **Project Record**, the registry's entry: identity, lifecycle, external product authority (the owner/maintainer, delegated engineering authority, the versioned acceptance policy and owner decisions) and the external source binding. The existing registry stays the authoritative source of Project identity and lifecycle;
- the **Project Development Configuration**, versioned, which the Record references.

Both are **SquadOps Project metadata**, stored in its registry/artifact storage by default. An in-repository export is optional and explicitly opt-in; enrollment does not create `.squadops/`, rewrite existing metadata or require either record to live in the product tree.

*Project Development Configuration* is the ruled name (Q36). Q32 first named the record the *Project Development Profile*, which shared two words with SIP-0072 §10a's *development profile*: a stack's settings bundle, selected per Cycle by the cycle request's `development_profile` key. The rename keeps *development profile* to that one meaning. The Development Configuration names its stack in a field called `stack`, and none of its keys reuse `development_profile`.

The fields below are proposed schema additions, not a claim that the current CLI accepts them:

```yaml
# The Project Record: the registry's entry
api_version: squadops.project/v1
project:
  id: prj-space-adventure
  name: Space Adventure
  description: Godot exploration game
  lifecycle_status: READY
  record_version: 4
  ownership:
    scope: user
    product_authority: external
    acceptance_policy_ref: project-metadata/owner-approved-policy-v1
  source:
    kind: git
    authority: external
    repo_uri: ssh://git@code.example.org/products/space-adventure.git
    base_ref: refs/heads/main
    contribution_mode: review_request
    repository_root: .
  governance:
    promotion: approval_required
    publishing: approval_required
  classification:
    reference_app: false
  development_configuration_ref: project-metadata/development-configuration@7
```

```yaml
# The Project Development Configuration, versioned
api_version: squadops.project-development-configuration/v1
configuration:
  project_id: prj-space-adventure
  revision: 7
  technical:
    project_type: game
    target: godot
    stack: null                 # a SIP-0105 blueprint, for a greenfield Project built on one
    commands_ref: project-metadata/technical-commands-v1   # install, build, test and start; readiness; entry points (§8.2 contract 7)
  workspace:
    mode: managed_clone
    preserve_repository_layout: true
  instruction_sources:          # found in the repository; the instructions are SIP-0110's records
    - path: CONTRIBUTING.md
      digest: sha256:<content-digest>
      at_commit: <commit>
  quality:
    contract_ref: project-metadata/quality-contract-v1
  benchmark_profile_ref: null
```

**Authority.** After the provider cutover in FR-03, the selected writable registry is authoritative for the Project Record: SquadOps identity, lifecycle status, access/engagement ownership and the configured external source locator. The product repository remains authoritative for source history and integrated refs. The Development Configuration is versioned configuration that the Record references. An exported file of either is a declaration, and never a second registry. Before cutover, YAML remains the implemented lookup authority, and nothing shadows it. Conflicts MUST be rejected or reconciled by an explicit, auditable operation.

`commands_ref` and `contract_ref` in this example resolve through SquadOps Project metadata, not mandatory product files. The actual default branch is discovered/configured per product; `main` is illustrative. Repository commands, working directories and toolchain/environment bindings are recorded in the versioned Development Configuration and reference existing product tooling. Record the repository revision and the instruction-source and build-definition digests that informed the Development Configuration; stale metadata must be revalidated under FR-21. Record inherited build/test evidence separately under FR-20. Engine-specific keys belong under a versioned technical target, not in core Project Lifecycle logic.

### B.5.1 Product authority, repository instructions and SIP-0110's records

The external product owner/maintainer owns product intent, priorities, scope, constraints, quality expectations and final product acceptance. The owner may delegate engineering decisions, candidate acceptance and contribution/integration actions through explicit Project policy. Strategy interprets intent and proposes work; Lead acts within that delegation. A SquadOps role has no implicit authority to replace the owner's roadmap or acceptance criteria. Existing valid delegation remains effective across Cycles; this is not a requirement to request a new approval for every routine authorized action.

**Precedence among the product's authorities** (this SIP's): applicable runtime access restrictions and authorized owner/maintainer decisions first; then the product's applicable contribution/development rules and native build/test definitions; then the Development Configuration, which records how to execute them. The profile is an execution binding, not an independent source of product policy. Owner-approved exceptions are explicit, versioned owner decisions in the Project Record, each referenceable by revision. Runtime access restrictions are enforced at the API, tool and worker boundaries (FR-13), so no instruction text can widen them, and repository instructions cannot grant credentials, widen runtime permissions or override access restrictions. If an unresolved conflict affects execution or contribution, block the affected operation and surface the conflict; do not silently choose a stale profile or infer permission from repository text.

**How instructions reach a task** (Q31). SIP-0110 owns project-instruction records, their versioning, their applicability and their snapshot binding. This SIP owns the external product's authority, the discovery of instructions in its repository, the development configuration and the detection of drift. There is one instruction store, SIP-0110's:

- **Discovery** (this SIP) lists the repository's instruction sources at a pinned commit, each with its path and content digest, in the Development Configuration. The list is configuration, and reaches no task by itself.
- **The record** (SIP-0110 §A.3.2) is a project instruction, confirmed under `memory:instruct` with its applicability (task types, roles, stacks) by a person acting within the owner's recorded delegation. Where it cites a repository source, that source is a required reference. This SIP may propose a record's text and applicability; SIP-0110's confirmation puts it in force.
- **Binding** (SIP-0110 §0.7, §A.3.7) happens when a unit is admitted: a standalone Cycle when it is created, a Campaign when it is admitted. A repository reference resolves to the source at the commit the unit's source context pins at that moment, and the resolved content digest is recorded with the binding. The Development Configuration revision and the source revision are pinned at the same moment, in the unit's source context (FR-04), so a unit's instructions and the commands they describe come from the same commit.
- **Precedence in the prompt** is SIP-0110's slot precedence (§A.3.6): authoritative records outrank task instructions, which outrank project instructions, which outrank lessons. The product's owner decisions and its repository rules are authoritative records there, ordered among themselves by the paragraph above.
- **Drift detection** (this SIP), before dispatch: compare the instruction sources, build/test scripts, dependency/toolchain definitions and contribution policy at the unit's pinned commit with those the Development Configuration and the inherited verification baseline were validated against. Changed relevant inputs invalidate the affected profile and baseline evidence until reconciled and revalidated. Unrelated changes need no blanket rerun, because the quality contract names the affected checks. Refresh the profile within existing authority where the change is routine; surface a policy conflict when a new owner decision is actually required.

**Instruction changes against admitted snapshots:**

| change | a unit admitted afterwards | a running standalone Cycle | a running Campaign, with its later proposals and Cycles |
|---|---|---|---|
| an outside edit to a repository instruction source | binds the new content at its pinned commit; drift detection names the change, and the affected checks are revalidated before they are relied on (FR-21) | keeps what it bound; the change is recorded as a drift finding on the Cycle | keeps what it bound at admission; the drift finding is recorded on the Campaign |
| a project instruction confirmed, revised, narrowed or withdrawn in SIP-0110 | binds the in-force revision | keeps its pinned revision unless re-bound | keeps its pinned revision unless re-bound |
| a new Development Configuration revision | pins the new revision | keeps its pinned revision | keeps the revision it pinned at admission |
| a drift finding that needs an owner decision | the affected operation waits for the decision | the affected operation is held | the affected operation is held and escalated through SIP-0109's queue |

**Changed upstream instructions never modify an admitted snapshot.** A running unit changes what it bound only by SIP-0110's re-binding (§A.3.7): an authorized, recorded intervention, forward when no dispatched task used the old binding and a restart otherwise, with the unit's measurements set apart from the first affected task. Routine upstream edits need no re-confirmation, because a confirmed instruction that cites a repository source binds that source's content afresh at each admission.

**A Campaign's repository references are bound per Cycle, against the Campaign's snapshot (the owner, 2026-10-20: "Approve your recommendations"; SIP-0110 §5ad, which resolves §5z).**
- **The conflict.** The binding bullet above bound a Campaign's repository references when it's admitted, at the commit its source context pins. But a Campaign has no source context of its own. Each of its Cycles pins one when it's prepared (contract 1, FR-04, #2410), after the Campaign's snapshot.
- **Neither way out named before the ruling was taken:**
  - a source pin at the Campaign's admission would bind every Cycle's instructions to the starting commit while each increment's code moves on;
  - plain per-Cycle binding would give up the Campaign's one shared snapshot.
- **The ruling.**
  - The Campaign's snapshot still fixes which instruction revisions are in force, for every Cycle.
  - Each Cycle binds those instructions' `@current` repository references at its own pinned source commit when the Campaign launches it. The binding is recorded with the Cycle, and every dispatch reads it; nothing is bound at dispatch.
  - A reference a Cycle can't bind is handled as at admission: a required one holds the tasks it applies to.
  - A standalone Cycle is unchanged: it pins its source context and its snapshot together.
- **Who builds it.** The launcher's per-Cycle binding and its record are SIP-0110's, on #2179. The repository family's resolver (contract 6, #2411) is unchanged: it binds at whatever commit its `BindingContext` carries, which for a Campaign's Cycle is that Cycle's own.

## B.6 Project lifecycle state model

Proposed project state machine:

```text
REGISTERING -> READY <-> ACTIVE
                  |        |
                  |        +--> ARCHIVED
                  +------------> ARCHIVED
ARCHIVED -> READY
REGISTERING -> FAILED_REGISTRATION
FAILED_REGISTRATION -> REGISTERING (explicit retry)
```

- **REGISTERING:** provisioning/import/validation is underway.
- **READY:** registered, source accessible, no required active operation.
- **ACTIVE:** at least one authorized Cycle or ongoing project activity is underway. This is descriptive Project state and MUST NOT replace Cycle FSM state.
- **ARCHIVED:** no new ordinary Cycles may start; source/history retained and can be restored.
- **FAILED_REGISTRATION:** enrollment failed; diagnostic record retained and any partial resources are reconciled safely.

Use separate provisioning-operation state for granular failures; do not add transient internal step states to the public Project lifecycle. `ACTIVE` should be derived from active work where possible, not maintained as an independent conflicting flag.

**Destructive deletion is not part of the initial SIP.** Archive/restore governs access without erasing source or audit history.

## B.7 External product ownership and repository contract

The authoritative product repository, SquadOps development metadata and managed working copy have separate responsibilities:

| Location | Responsibility | Persistence |
|---|---|---|
| External product repository | Source, assets, product documentation, history, layout, native build/test definitions and contribution rules | Product-owned; usable by other developers and tools without SquadOps |
| SquadOps Project record and evidence storage | Stable Project ID, repository/ref bindings, permissions, technical/quality configuration, Cycle/Campaign history, decisions and source/evidence mappings | Durable engagement metadata; does not require changing product source |
| SquadOps managed clone/worktree | Pinned source for implementation and verification, proposed branches/commits and temporary dependencies/build outputs | Managed development copy; unintegrated work must be retained before cleanup |

For an existing external product, the normal flow is:

```text
External product repository, with its own layout and contribution policy
  -> register SquadOps Project ID + out-of-repository development metadata
  -> fetch/clone approved source and pin a starting revision
  -> isolated Cycle/Campaign work using the product's native commands
  -> reviewed development candidate + durable QA evidence
  -> authorized branch push / review request / patch delivery
  -> external integration confirmed and integrated revision recorded
  -> subsequent work resolves current upstream and retained development baseline
```

No adapter may require the product to use `src/`, `frontend/`, a sample name, framework-specific filenames or a particular runtime. Preserve existing relative paths and configured repository/subdirectory roots, including supported monorepos. The Git repository root, optional product subdirectory and host workspace container are distinct configuration values; a subdirectory binding must not flatten or relocate the repository tree. Repository restructuring is an ordinary product change only when explicitly within the authorized scope; it is not an onboarding step. If the current sandbox or target adapter cannot build the repository as structured, record the capability gap and either adapt the tooling or mark execution blocked/unsupported. Do not reorganize source to hide that limitation. The acceptance proof must include at least one supported pre-existing repository whose layout differs from the samples; this does not assert universal toolchain support.

SquadOps must fetch/check the configured upstream before new work and before integration. Other developers may advance the repository between Cycles. Detect changed refs and apply an explicit update/rebase/merge policy; never reset the external repository to SquadOps's last recorded revision. Upstream refresh must preserve approved but unintegrated work; choose continuation, rebase or merge explicitly. Any changed candidate revision must receive the applicable verification again before acceptance/integration. A durable `development_baseline_revision` may support successive approved iterations before integration, while `integrated_upstream_revision` records what is actually present in the authoritative destination. Both must identify repository/ref and commit; neither is a sandbox hash or a Campaign tree identity. An internal approval or artifact promotion alone cannot advance integrated-upstream status.

Product changes may be delivered as an authorized branch plus review request, a patch, or a permitted direct integration according to product policy. Creating a review request or pushing a branch does not by itself prove integration into the target ref. Record external confirmation and the resulting revision when integration occurs. SquadOps retirement, archival or clone cleanup must leave the external repository and product's native build path usable, while retaining unresolved/unintegrated work and its evidence according to policy.

At the actual upstream write/integration boundary, enforce the expected target-ref/head precondition or the hosting provider's equivalent guarded integration rule; an earlier fetch alone does not prevent a concurrent update. Bind QA evidence to the tested revision/content and retain candidate-to-integrated-commit mappings, including externally rebased, merged or squashed results. A changed revision cannot inherit PASS by implication: perform the required revalidation, or record supported content-equivalence evidence where the quality policy permits reuse.

# Appendix C — Detailed requirements

## FR-01 — Create an independent Project

The system MUST accept a new application/game PRD or design brief and create a unique Project without selecting a sample application. Greenfield creation is required (Q34): it is in this SIP's completion scope (E.4.6), delivered after the existing-product proof.

On `create`, the system MUST:

1. Validate caller authorization and requested project fields.
2. Assign or validate a unique immutable `project_id`.
3. Register the Project, including initial lifecycle status.
4. Provision source at a product-approved external destination, or bind an approved pre-provisioned repository; create an isolated managed development copy.
5. Produce the initial Project Record, Project Development Configuration and intent records in SquadOps Project metadata storage, without requiring files in product source.
6. Validate basic tool/environment capability declarations.
7. Set the Project to `READY`, or record a diagnosable registration failure. Registration readiness is distinct from evidence that the product currently passes its build/tests; execution eligibility must also account for the inherited baseline and acceptance policy in FR-20.

No hidden reference-app lookup or prescribed source layout is permitted as a prerequisite. For a greenfield product, choose its structure from the approved product requirements and selected stack, then retain the same external repository/ownership model used for an existing product. Registration itself does not authorize remote repository creation or publication beyond the caller's configured permissions.

## FR-02 — Import or attach an existing repository

Support an existing project by:

Two levels, one required and one optional:

- **Register and develop through managed clones (required; E.4.1, E.4.2):** register the external authoritative repository, or an approved existing location of it, and clone/fetch it into a SquadOps-managed development cache/workspace, retaining upstream, history and provenance. This is development onboarding; it does not relocate source ownership or replace the authoritative repository. A snapshot/export is a separate explicitly selected mode and must not masquerade as an upstream-linked clone.
- **Write in place in an existing checkout (optional; E.4.7, *direct attachment*):** develop in an approved existing checkout without a managed copy, under its explicit configured write permissions and branch/isolation controls. Until E.4.7 ships, a registration that names an existing checkout develops through a managed clone of it.

Operations MUST validate Git status (where applicable), path safety, permissions, reachability and repository-native tooling. Before feature-source changes, perform read-only discovery and capture the inherited verification baseline at the pinned unmodified source revision; builds may write their normal disposable workspace outputs, but must not alter the baseline source to manufacture a passing result. Discover the existing layout and commands without changing them; record development configuration outside product source by default. Changes to attached/external source MUST respect explicit write permission, contribution policy and branch controls.

Importing MUST NOT silently overwrite a destination or publish to a remote.

## FR-03 — Extend the implemented registry and migrate its authority

Preserve `ProjectRegistryPort.list_projects()` and `get_project()`, the current Project fields (`project_id`, `name`, `description`, `created_at`, `tags`, `prd_path`), and existing API identities. Add lifecycle writes through a typed service/port integrated with those readers.

**Proposed persistence decision:** introduce a transactional writable Project registry adapter in the runtime persistence layer, using the existing migration runner and dependency-injection/factory conventions. A `projects` table is a new migration, not an already deployed table. Extend the Project model and response mapping with:

- project lifecycle status and ownership/access scope;
- external authoritative repository type/locator and product-defined base/integration refs;
- development-baseline and integrated-upstream commit identities, plus contribution mode and pending integration state;
- managed clone/workspace configuration and readiness, kept distinct from authoritative source location;
- the Project Record version and the current Development Configuration revision;
- technical target and quality contract references;
- external owner/maintainer, delegated authority, versioned acceptance policy and owner decisions, registration provenance and timestamps;
- the repository instruction sources the Development Configuration lists, and inherited verification-baseline evidence references (instruction records stay in SIP-0110's store);
- references linking source promotions to relevant Campaign accepted trees, sandbox revisions and verification artifacts.

Migration MUST import the current YAML Projects without changing IDs, names, tags or PRD associations, reconcile all persisted `cycle_registry.project_id` and Campaign project references, and report unknown or conflicting IDs before enforcing foreign keys. Preserve an explicit mapping for SIP-0047's `is_internal` and `updated_at` fields if adopted; neither exists in the inspected Project model. `is_internal` MUST NOT imply benchmark membership; preserve current classification tags.

At cutover, select exactly one authoritative registry provider for every Project reader and writer. The config adapter remains a compatibility/read-only provider or explicit seed/import source. Do not merge cached YAML and writable records at lookup time, silently edit client-local YAML, or let newly created Projects be invisible to running API/Campaign workers. A deployment retaining the config-only provider must explicitly reject unsupported lifecycle writes. Configuration, dependency wiring, cache invalidation/reload behavior and rollback must be specified and tested.

Existing artifact pointers and Campaign acceptance records remain in their owning stores. The new Project registry stores source identity and evidence references rather than duplicating those stores.

## FR-04 — Resolve canonical Project context

Extend the existing Project lookup and shared Cycle preparation path to resolve a typed **Project Context** for Project-aware agents/tools, containing:

- project ID, Project Record version and Development Configuration revision;
- authoritative external repository/ref, pinned development baseline, last confirmed integrated-upstream revision and any pending contribution;
- workspace locator and workspace permission mode;
- the technical target and its capability gaps, from the Development Configuration;
- owner-approved quality/acceptance contract and applicable inherited-baseline policy;
- the unit's SIP-0110 snapshot reference (the project instructions it pinned, with their repository references bound at the pinned commit) and inherited verification evidence;
- relevant Campaign ID (if one exists);
- implemented `cycle_id` and `run_id` once allocated (SIP-0047's execution cycle ID never reached the current tree, so there is no alias to map);
- available prior accepted releases and Cycle evidence indexes.

The Project Context must be derived from authoritative records rather than untrusted free-text hints. It never carries a held-out scenario's steps or checks (§8.3), and it carries no scenario result until Outcome Evaluation's phase 2 is ruled, and after it only into the proposal run (§8.2 contract 5).

## FR-05 — Workspace provision and isolation

The Project Workspace Manager MUST integrate with the existing sandbox `WorkspaceStore` and its revision/lease boundaries. It adds managed development clones, external upstream bindings and Git-backed checkout/contribution management; product ownership stays external. Existing sandbox provision, path safety and stale-base protections must be reused or extended. It MUST:

- operate from configured roots, never hardcoded framework/sample paths;
- allocate separate workspaces for concurrent tasks/Cycles per policy;
- create/checkout the exact pinned source revision requested, preserving repository-relative paths and configured subdirectory roots;
- use repository-native build/test commands from the Development Configuration, with caches and runtime configuration outside committed product source by default;
- prevent path traversal, symlink escapes, and unsafe write targets;
- control read-only vs read-write access;
- provide lock/lease semantics for same-project conflicting writes;
- record workspace ownership, creation, lease, and cleanup;
- allow safe cleanup of disposable workspaces only after outputs are persisted/promoted;
- support project-specific caches without sharing mutable project source across tenants.

A task must never silently modify another project's directory or the framework repo.

## FR-06 — Git change workflow and promotion

A new development Cycle MUST begin from an identified external-repository development baseline (commit SHA or equivalent content revision) and work on an isolated branch/worktree or equivalent. Preserve the product's tree and contribution rules; record both the pinned development revision and the last confirmed integrated-upstream revision.

Reuse the existing `VersionControlPort`, Git adapter and `PathValidatedVCS`/path policy for supported operations. Extend the repository adapter with provisioning/import, checkout/worktree and guarded promotion capabilities; do not implement a second ungoverned Git command path in the CLI.

At Cycle completion:

- source changes MUST be auditable (commit/diff/revision);
- QA evidence and acceptance outcome MUST be linked;
- the Cycle's delivered revision MUST be distinguished from the **Project accepted revision**;
- promotion to the accepted Project baseline MUST follow configurable governance rules;
- if a branch conflicts with an updated baseline, the conflict MUST be surfaced; no silent force push, reset, or destructive overwrite;
- prior accepted revisions and evidence MUST remain retrievable;
- internal candidate approval, external contribution delivery and confirmed upstream integration MUST be recorded distinctly, including the target ref and resulting commit;
- changes made by external contributors MUST be detected and reconciled through an explicit policy before integration; the external ref must never be overwritten merely to match internal Project metadata.

Normal Project iteration MUST NOT publish changes into SquadOps framework `main` unless the Project is itself an authorized framework project.

Keep the existing per-type artifact baseline, existing Campaign accepted tree and proposed Git revision identities explicit. A Project may hold an approved development commit before it is integrated upstream; the confirmed integrated revision is recorded separately. A source promotion records their mapping and evidence where applicable. `baseline set` keeps its artifact-pointer semantics. Campaign promotion does not silently publish Git changes; Git promotion does not rewrite a Campaign control log or bypass its acceptance gate. Concurrent Campaigns promoting to the same Project source must use expected-base checks and an explicit conflict policy.

## FR-07 — Extend existing Cycle association

Each new Cycle MUST continue to reference one existing `project_id`. Preserve the `/api/v1/projects/{project_id}/cycles` resource and registry lookup in `prepare_cycle()`. Add validation of Project state, source/workspace availability and capability profile before executable work is enqueued. Both standalone and Campaign launches use this shared validation; do not validate only the CLI route. Resolve/revalidate development instructions and inherited-baseline evidence before feature-source writes; a baseline setup/verification task may be part of a governed Cycle, but implementation cannot proceed under stale or unknown readiness by implication.

The implemented `cycle_id` and `run_id` remain canonical API/persistence identifiers. The Project ID stays in the URL path for Cycle creation. Preserve existing `ArtifactRef` associations and vault retrieval, including current Project/Cycle/Run-scoped APIs. SIP-0047's `cycle_data/<project_id>/<execution cycle ID>/` layout and its `CycleDataStore` are retired (Q30) and are not restored.

Project source repositories remain separate from artifact storage. Any future path migration must preserve artifact IDs, Run provenance and historical readers.

## FR-08 — Campaign relationship without fixed Cycle counts

Integrate with the implemented SIP-0109 Campaign capability:

- a Campaign MUST reference a single Project;
- a Project MAY have multiple Campaigns over time;
- a Cycle MAY reference a Campaign of its own Project;
- the Campaign MUST express an outcome and evaluation criteria;
- the Campaign MUST be able to create further Cycles as needed until a conclusion is reached;
- the Campaign MUST NOT require a predetermined schedule/count of Cycles; preserve its implemented required policy budgets and maximum-Cycle safety limits.

The Project persists independently when a Campaign completes, pauses, changes objective, or is cancelled.

The existing Campaign launcher assigns `campaign_id`/Cycle kind through the shared preparation path. Preserve its launch intents, idempotency and accepted-tree seeding. This SIP MUST NOT add a generic `cycles create --campaign` shortcut that bypasses that authority.

This SIP adds Project eligibility/source-context integration and a mapping between Campaign accepted trees and Project source revisions. Campaign FSM, budget, launch and promotion governance remain owned by SIP-0109. Archiving must coordinate with active Campaigns and refuse new launches; it must not implicitly abort or erase an active Cycle.

## FR-09 — Cross-Cycle project continuity

A subsequent Cycle MUST be able to resolve, without relying solely on model memory:

1. the authoritative external repository/ref, approved development baseline, confirmed integrated-upstream revision and any pending contribution;
2. the Project Record version and the Development Configuration revision;
3. relevant PRD/design baseline and change requests;
4. owner-approved quality contract, inherited baseline findings and latest candidate/integration verification. Project history keeps references to Outcome Evaluation's evaluation records (§8.2 contract 5); no scenario result reaches a squad role's inputs through the handoff until Outcome Evaluation's phase 2 is ruled, and after it only the proposal run's;
5. the SIP-0110 snapshot each earlier unit pinned, the drift findings since, and owner-approved exceptions;
6. prior release/build artifact indexes;
7. unresolved known defects and decisions;
8. previous Cycle IDs and artifact references.

Carry this forward through durable, versioned **Project Handoff** metadata. Reuse artifact baseline references, existing Campaign accepted-tree/increment seeding and sandbox revision evidence; add the missing Project-level mapping from source revisions to Development Configuration revisions across standalone Cycles and Campaigns. SIP-0110's lessons may enrich context but MUST NOT be the only continuity source; its project instructions are binding by its own rules.

Every new Cycle record MUST explicitly pin its base source revision and target Project before dispatch. The server may resolve the current accepted revision for an existing caller that omits a new source-precondition option; explicit stale preconditions must be rejected. A failed or rewound Cycle MUST NOT change the accepted Project baseline by implication.

## FR-10 — Quality contracts for arbitrary applications

A Project MUST have a product-owner-approved quality contract independent of reference app fixtures. SquadOps may propose checks and acceptance thresholds; final product acceptance stays with the owner or an explicitly delegated authority. Extend the existing contract ingestion/binding, typed checks and verification evidence path; do not introduce a separate QA executor merely because the Project is independent.

Minimum contract shape:

- intended output/capability;
- executable verification (build, smoke, integration, acceptance or game-play tests);
- criteria for quality gate `PASS`, `FAIL`, or `UNVERIFIED`;
- test environment and evidence requirements;
- project-specific acceptance criteria and performance constraints.

For a new web app, this may be the product's own API and end-to-end checks; for a game, the gameplay checks its adapter's SIP defines. Absence of a benchmark-specific fixture MUST NOT prevent valid Project QA or execution.

Capture an inherited baseline before feature-source changes and compare the candidate against it using FR-20. Keep the check result (`PASS`, `FAIL`, `UNVERIFIED`) separate from attribution (`inherited`, `introduced/regressed`, `resolved`, `unverified attribution`). An inherited failure remains a failure; it does not become PASS because the squad did not cause it. Existing defects do not automatically require repair outside the approved feature scope, and unknown checks are never silently waived.

**Scenario evidence is Outcome Evaluation's** (Q35, §8.3). Independent held-out scenarios, quality baselines (Lighthouse, axe, lint) and contribution are measured there, on any registered Project. A Project's quality contract is its owner's acceptance criteria for the product's own checks. This SIP records references to Outcome Evaluation's results and never recomputes them.

Squad execution measurements (duration, interventions, repair rate, cost) stay apart from application quality. SIP-0108's assessment and Outcome Evaluation's intervention ledger hold them.

## FR-11 — Reference applications are Projects

`hello_squad`, `group_run`, and other benchmarks MUST be launchable via the same Project-aware Cycle entry point as newly created Projects.

The reference/benchmark profile MAY add deterministic fixtures, expected outputs, scoring, replay datasets, or synthetic users. It MUST NOT require a distinct orchestrator state machine or a different project-storage model.

Any legacy sample-path or CLI aliases MAY be retained during migration, but MUST resolve to a Project ID before Cycle execution.

## FR-12 — Registry discovery and operator visibility

Extend existing `projects list/show` and Project API responses with status, type/profile, source/workspace metadata (subject to permissions), last accepted source revision, last Cycle, associated Campaigns, known issues and current readiness. Preserve existing fields, the default list response shape, hidden `ls/cat` aliases and machine-readable output compatibility.

Project search/filter SHOULD support active/archived, internal/external, reference/non-reference, target stack and recent activity.

## FR-13 — Project policy and authorization

Project creation, source modification, import/attach, archive/restore, baseline promotion, release and publishing MUST be authorized actions. External owner policy defines product decision rights and any delegation to SquadOps; candidate acceptance and external integration remain distinct. Permissions MUST be checked at API/tool boundaries, not delegated to agent self-reporting.

At minimum, distinguish:
- read/inspect;
- create/import/attach;
- modify/workspace execution;
- accept/promote;
- release/publish;
- archive/restore.

Credential material MUST reside in appropriate secret storage, never in the Project Record, the Development Configuration or Cycle source evidence. Repository access/contribution rights do not transfer product ownership or authorize restructuring. Upstream writes, branch pushes, review requests and direct integration follow the product's configured permissions and governance.

## FR-14 — Eventing and auditability

Every meaningful Project transition MUST emit structured audit/event data with actor, Project ID, operation, relevant source revisions, timestamp, correlation/cycle ID when present, and result.

Events include logical registration/import, validation failure, workspace provision, Cycle linkage, source-promotion request/decision, archive and restore events. Source-promotion events must be distinguishable from existing artifact-baseline and Campaign promotion events.

Naming is illustrative pending alignment with existing SquadOps event conventions. No second message bus or event store is required.

## FR-15 — Failure and recovery semantics

Provisioning failures MUST leave the Project in an explicit recoverable state and avoid leaking orphan workspaces or partial credentials.

Workspace or repository outages MUST distinguish infrastructure unavailability from functional application failure. Failed/replayed Cycles MUST preserve historical artifacts and may create new source branches/workspaces; they MUST NOT erase previous Cycle history.

Promotion and remote-push operations MUST be idempotent or guarded by revision preconditions. Recoveries MUST follow the executor's existing paths: the repair loop at a pulse boundary (SIP-0070) and the correction loop's decisions, its rewind included (SIP-0086). Project Lifecycle never closes a pulse or changes cadence.

## FR-16 — Lifecycle disposal without data loss

Archiving prevents future ordinary Cycle starts but retains external source references, Project Record and Development Configuration revisions, releases, QA artifacts, Cycle history and all unresolved/unintegrated work. Archiving or deleting a managed clone does not delete or archive the external product repository. Restoring runs validation before returning the Project to `READY`. Final deletion, including retention policies and destructive cleanup approvals, is left to a separate explicit policy.

## FR-17 — Capabilities for future target adapters, games among them

Game-specific adapters belong to their own SIPs (Q33, Q34); the Godot/Roblox game development SIP is filed separately (`sips/proposed/SIP-Game-Development-Platform.md`, PR #2405). This SIP provides what any such adapter builds on:

- creation and import of the product through this lifecycle (FR-01, FR-02), as an ordinary Project with no registry or orchestration of its own;
- a technical target recorded in the Development Configuration, with its native commands, toolchain and asset handling, and an explicit capability gap when a target is unsupported;
- the product's files in Project source and its workspaces, never in shared sample-application directories (FR-05);
- a resolved Project Context and an isolated workspace before any adapter runs (FR-04, FR-05);
- the Project's quality contract, so that a target's own checks (gameplay tests, for a game) run through the existing verification path and link to the Project, Cycle and Run (FR-10);
- one Project across later Campaigns and Cycles (FR-08, FR-09);
- execution resources, such as a remote engine worker, treated as resources and never as a Project or an agent.

## FR-18 — Extend the existing CLI and API client

Implement new commands in the existing `squadops.cli.commands.projects` group. Preserve `projects list/show` and hidden `ls/cat` aliases; use `show`, not a new canonical `inspect` spelling. Preserve `cycles create <project_id>` and `cycles list/show`, existing `campaigns` control commands, `artifacts` operations and artifact `baseline` commands.

New commands MUST reuse the shared `get_client`/`APIClient`, existing configuration and token resolution, login flow, `CLIError` exit-code mapping, standard output helpers, global `--format`/`--json`/`--quiet` behavior and paging helpers where relevant. Do not claim unsupported global flags or add a second CLI executable/config/auth stack. All source and lifecycle writes are authorized by the server or designated worker; the CLI must not register a Project by editing its own `config/projects.yaml`.

Mutation commands expose a caller-reusable `--idempotency-key`. Follow the existing Campaign CLI pattern for generated keys and retry disclosure, and include the key/operation correlation in JSON responses. Version-sensitive updates and source promotions require explicit expected-version/base preconditions. Readiness results distinguish completed registration from pending or failed provisioning.

Creating/registering a Project does not start a Cycle or incur execution work by implication. Existing `cycles create` and Campaign `start` retain their execution behavior. Local brief and profile files are read by the CLI and transferred through defined upload/request contracts; a local file path is never treated as readable on the runtime server merely because it appears in JSON.

## FR-19 — Preserve external product independence

Registration MUST support an external repository with no SquadOps metadata files and no onboarding edits to its source tree. The Project Record, the Development Configuration with its build/test bindings, and governance metadata must all be storable under the SquadOps Project. Optional repository-side integration files are an authorized product change, never a prerequisite.

Managed cloning/importing MUST preserve repository history and layout. Use configurable product-defined roots, native commands and toolchains. Persist external-repository/ref bindings and development/integrated revisions, detect contributions made outside SquadOps, and deliver changes under the product's branch/review/integration policy. Support must be declared honestly for the target; a capability limitation must not silently trigger source relocation or restructuring.

The product's native build/test commands MUST remain usable with their documented toolchain without a running SquadOps installation. This is a portability requirement, not a claim that inherited defects have been repaired: recorded baseline failures and gaps remain visible under the owner's acceptance policy. Cleanup and archival retain unintegrated commits/patches/evidence and leave upstream intact. Definition-of-Done checks must demonstrate these properties on an existing external repository with a non-sample layout.

## FR-20 — Capture inherited quality before modifying source

Before feature implementation on an unfamiliar repository or a materially changed baseline, capture the agreed build/test verification against the pinned unmodified source in the managed execution environment. Preserve:

- repository/ref, exact commit and relevant dependency/lockfile state;
- the effective Development Configuration revision, instruction sources and command/working-directory definitions;
- runtime/toolchain/environment identity needed to interpret or reproduce results;
- attempted checks, results, evidence and relevant execution limits;
- pre-existing failures, missing prerequisites and checks that remain UNVERIFIED.

The baseline must represent what was actually observed; do not patch source, suppress checks or relabel failures to make onboarding appear green. Product-owner-approved policy decides whether feature work may proceed with identified inherited failures or environment gaps. Record the allowed scope, remaining obligations and evidence; do not impose a blanket obligation to repair every inherited defect. A Project can be registered while baseline work is pending, but registration alone is not permission to claim successful verification or to ignore readiness constraints.

Evaluate candidate changes against relevant baseline evidence. Persist check results independently of regression attribution and retain ambiguity when evidence cannot distinguish an inherited defect from a new regression. A candidate must meet the approved acceptance policy; unrelated inherited failures remain visible. Changes to source, toolchain, dependencies, commands or relevant instructions require appropriate refresh/revalidation, including after rebase/merge. The quality contract determines the affected verification scope; a prior PASS cannot silently migrate to a different source/environment.

## FR-21 — Respect instruction precedence and revalidate drift

The external owner/maintainer retains product intent and final acceptance authority; SquadOps roles act within explicit delegation. Effective instructions obey Appendix B.5.1: the product's authorities in this SIP's order, recorded and pinned as SIP-0110's project instructions (Q31). Version the Development Configuration and bind it to the source, instruction sources and build definitions it describes. Native repository tooling and maintainer policy cannot be silently replaced by stale external metadata.

Before feature-source changes, inspect/reconcile relevant upstream instruction, build/test, dependency and toolchain changes at the unit's pinned commit (drift detection, B.5.1). Pin the Development Configuration revision in the unit's source context beside its SIP-0110 snapshot, and record both in handoff metadata. Revalidate affected commands and inherited-baseline evidence before relying on them; repeat relevant checks at integration when source/configuration drift requires it. A change found after a unit was admitted is a drift finding on that unit and never modifies what it bound; only SIP-0110's re-binding does. If an owner-policy decision is needed, stop the affected operation and report the conflict through existing governance. Routine profile refresh within delegated authority does not require an extra approval ceremony. Repository content cannot elevate runtime permissions.

## C.1 Non-functional requirements

**Compatibility.** Existing WarmBoot/reference application invocation and recorded history MUST remain accessible through a documented migration/alias mapping. Do not delete, rename, or move legacy data without a validated migration and rollback plan.

**Data integrity.** IDs immutable; preserve existing registry-based Project validation and add Project–Cycle foreign keys only after registry migration/backfill; Development Configuration and source revision pinning explicit; promotion uses compare-and-swap/expected-base checks or equivalent controls.

**Isolation.** Workspaces and artifact paths derive from validated IDs/configuration, with directory/permissions boundaries enforced across projects.

**Idempotency.** Duplicate create/import/provision requests with the same idempotency key MUST not create duplicate Projects or silently overwrite source.

**Recoverability and portability.** SquadOps can reconstruct a development copy from external repository revision, out-of-repository Project metadata, toolchain and dependency configuration; evidence remains independently retrievable. The product remains usable outside SquadOps, with native source layout/build instructions and preserved upstream history.

**Performance.** Registry lookups and workspace provisioning MUST be measured. Configurable operational thresholds SHOULD be defined after baseline measurement instead of inventing universal timings.

**Extensibility.** Project types/targets (web, API, Godot, Roblox, other) are Development Configuration targets and adapters, not core lifecycle special cases.

**Least privilege.** Agents use scoped Project capabilities; creation, promotion, publication and archive/restore policies enforced centrally.

**Observability.** Expose source baseline, last accepted verification, active Cycle status, and provenance of delivered revisions. Project-status UI MUST NOT mask divergent Cycle states.

**Cost awareness.** Attribute model/tool/remote-worker costs and blocked-time metrics to Project/Campaign/Cycle without conflating them.

# Appendix D — Existing CLI/API contracts and proposed extensions

The command names and request shapes below distinguish **implemented behavior at the pinned revision** from **new behavior required by this SIP**. The existing CLI, runtime resource API and service boundaries MUST be extended. The logical names `project.create`/`project.workspace.provision` describe capabilities, not a new RPC API or executable.

## D.1 Preserve the implemented API surface

| Implemented API | Existing caller/meaning | Reconciliation requirement |
|---|---|---|
| `GET /api/v1/projects` | `squadops projects list` | Preserve collection shape; add lifecycle information compatibly. |
| `GET /api/v1/projects/{project_id}` | `squadops projects show <project_id>` | Preserve identity and existing response fields. |
| `GET /api/v1/projects/{project_id}/prd-content` | Project PRD read | Preserve existing PRD resolution or provide explicit artifact-backed compatibility. |
| `POST /api/v1/projects/{project_id}/cycles` | `squadops cycles create <project_id>` | Preserve create-and-start behavior, profiles and request builder; extend shared preflight/context resolution. |
| `GET /api/v1/projects/{project_id}/cycles` and `.../{cycle_id}` | `cycles list/show` | Preserve Project scoping, filters and paging. |
| `POST /api/v1/projects/{project_id}/artifacts/ingest` | `artifacts ingest`; `cycles create --prd <local-file>` auto-ingestion | Reuse brief/contract/evidence ingestion; preserve artifact IDs. |
| `GET/POST /api/v1/projects/{project_id}/baseline/{artifact_type}` and collection GET | `baseline get/set/list` | Keep per-type artifact-pointer semantics and existing promotion/build-strategy eligibility checks. |
| `/api/v1/campaigns` and its control resources | `campaigns create/list/show/start/...` | Preserve Campaign launch authority, budgets, control log and acceptance behavior. |

New lifecycle routes MUST follow `docs/architecture/api-route-lanes.md`: authenticated `/api/v1` resources, existing error helpers/envelope, declared response models/classes, and appropriate 201/202 success statuses. New authorization scopes and audit records must integrate with existing auth/audit infrastructure. Existing Project GETs currently require `CYCLES_READ`; adding lifecycle writes must not weaken that boundary.

## D.2 Proposed lifecycle API additions

These routes are **new**, not claims of current support. The implementation may refine subresource names within the existing API conventions, but must keep the existing read and Cycle contracts.

| Proposed API | Purpose / related CLI extension |
|---|---|
| `POST /api/v1/projects` | Register/provision with `origin.mode: new`, `import` or `attach`; used by `projects create/import/attach`. |
| `PUT /api/v1/projects/{project_id}` | Version-preconditioned Project Record and Development Configuration update; `projects update`. |
| `POST /api/v1/projects/{project_id}/validate` | Validate readiness; `projects validate`. |
| `POST /api/v1/projects/{project_id}/archive` and `/restore` | Govern reversible lifecycle transitions. |
| `GET /api/v1/projects/{project_id}/history` | Project lifecycle/source/evidence history; `projects history`. |
| `/api/v1/projects/{project_id}/workspaces` | Provision/read/release through the authorized repository/workspace service, integrating sandbox revisions. |
| `/api/v1/projects/{project_id}/source-baseline` and its proposal/promotion resources | Read/propose/promote accepted Git source with expected-base and evidence bindings. Distinct from existing artifact `/baseline`. |

Every mutation carries an idempotency key and actor/correlation data. Responses return `project_id`, the Project Record version and Development Configuration revision, operation correlation and explicit readiness/status; secrets are excluded. Long provisioning uses the existing 202 convention with a queryable operation reference; Project `show` exposes readiness.

Illustrative **new** registration request (the source destination/locator must be resolved and authorized before readiness):

```json
{
  "idempotency_key": "create-space-adventure-001",
  "name": "Space Adventure",
  "description": "A 3D exploration game built in Godot",
  "origin": {"mode": "new"},
  "technical": {"project_type": "game", "target": "godot"},
  "source": {"mode": "external_product", "development_copy": "managed_clone"},
  "governance": {"promotion": "approval_required"}
}
```

For `--brief <local-file>`, the command must transfer the file content. A compatible flow reserves a `REGISTERING` Project via this request, uploads the brief through the existing project artifact-ingestion endpoint, then finalizes/validates registration with the immutable artifact reference. Specify these new completion semantics, retry keys, pending-state reconciliation and failure recovery as one logical registration operation. The Project is not `READY` until required intent and provisioning are durable. Do not substitute a client-local path for an uploaded artifact reference. Import/attach repository locators likewise need an explicit server/worker access contract; a CLI-local path does not authorize host access on another machine.

The proposed source schema must distinguish the authoritative external locator/ref from the managed clone/cache location. `origin.mode: import` uses the supplied repository as authoritative and creates a development clone; `origin.mode: attach` leaves source in place. For `origin.mode: new`, resolve a product-approved external source destination before `READY`; never substitute the internal clone cache as the implicit product owner. Record repository-native roots/commands in Project metadata rather than generating a required repository scaffold.

## D.3 Preserve the Cycle request contract and extend source context explicitly

Current standalone Cycle creation is:

```text
POST /api/v1/projects/{project_id}/cycles
```

The current `CycleCreateRequest` requires `squad_profile_id` and accepts `prd_ref`, task-flow/build strategy, applied defaults, execution overrides, expected artifact types, experiment context, request profile and notes. It forbids unknown fields. An illustrative body using **existing** fields is:

```json
{
  "squad_profile_id": "full",
  "prd_ref": "artifact-id-returned-by-existing-ingestion",
  "notes": "Implement collectible keys and exit unlock"
}
```

The CLI builds the complete request from `cycle_request_body()` and request-profile defaults, compares local and server configuration hashes and warns on mismatch. The create request starts execution; hash comparison does not gate dispatch. Keep that builder, PRD auto-ingestion and profile/preflight behavior. Project ID belongs in the URL, not a new duplicate body field.

The current public body does **not** accept top-level `campaign_id`, `objective`, `base_revision` or `quality_contract_ref`. Do not document them as working options or hide source-governance fields in unvalidated `--set` values. This SIP requires an explicit typed extension for source-context version/base preconditions, persisted before dispatch and checked against the selected registry. Resolve the quality contract through the effective Project context and existing contract-binding machinery. Persist the server-resolved base even if a caller requests the current accepted revision implicitly; reject stale explicit preconditions. Update the DTO, request builder, CLI mapping, persistence, config-hash boundary and both standalone/Campaign preparation tests together.

Campaign Cycles retain `campaign_id`/kind assignment through the existing Campaign launcher, not an arbitrary public Cycle-create field. Integrate the Project context in that shared preparation path and map Campaign accepted-tree identity to the pinned source revision.

## D.4 CLI: existing commands to preserve

These spellings are present in the inspected implementation. They are contract examples, not instructions to execute work during SIP review.

```text
squadops projects list
squadops projects show group_run
squadops --json projects show group_run

squadops cycles create group_run --squad-profile full --request-profile default --prd docs/change-request.md
squadops cycles list group_run
squadops cycles show group_run <cycle-id>

squadops artifacts ingest --project group_run --type prd --file docs/change-request.md
squadops baseline list group_run
squadops baseline get group_run prd
squadops baseline set group_run prd <artifact-id>

squadops campaigns create --file campaign.yaml --reason "Develop playable prototype" --idempotency-key campaign-create-001
squadops campaigns start <campaign-id> --reason "Begin approved work" --idempotency-key campaign-start-001
squadops campaigns list --project group_run
squadops campaigns show <campaign-id>
```

`cycles create` requires `--squad-profile`; `--request-profile` defaults to `default`. `--prd` accepts a file or artifact reference; a local file is auto-ingested. Existing `--set key=value` and `--notes` remain supported. Creation starts the first Run immediately. `campaigns create` reads a definition containing `project_id`, objective and required policy; `campaigns start` uses the Campaign-controlled launcher. Existing Project `ls/cat` aliases remain.

`baseline set` retains the existing requirement that the referenced artifact is promoted, and the rejection of artifacts associated with fresh-strategy Cycles. These examples do not grant source-promotion authority or imply that any arbitrary artifact is eligible.

## D.5 CLI: proposed additions to the existing group

The commands below are **new requirements**. Implement them inside the existing plural `projects` group using the shared client and server-side lifecycle service.

```text
squadops projects create --brief docs/space-adventure.md --type game --target godot --idempotency-key project-create-001
squadops projects import --repo <approved-repository-locator> --idempotency-key project-import-001
squadops projects attach --repo <approved-repository-locator> --idempotency-key project-attach-001
squadops projects validate <project-id> --idempotency-key project-validate-001
squadops projects update <project-id> --file project.yaml --expected-version <version> --idempotency-key project-update-001
squadops projects archive <project-id> --idempotency-key project-archive-001
squadops projects restore <project-id> --idempotency-key project-restore-001
squadops projects history <project-id>
```

The existing `projects show` reports the Project Record, its Development Configuration revision, source baseline, operation state and readiness. Final schemas/options for workspace and source-promotion subcommands must be specified before implementation, using the source-baseline distinction above. Any optional convenience aliases are additive; `project`, `inspect`, `cycle start`, `--objective` and `--campaign` do not become replacement spellings for existing contracts.

After registration is `READY`, independent work uses the same existing entry point:

```text
squadops cycles create <project-id> --squad-profile full --request-profile default --prd docs/feature-request.md
```

Source-context options, when added, are explicitly new and must be documented with their typed API/persistence mapping. Project registration itself never launches this command implicitly.

## D.6 CLI/API acceptance checks

- Existing `projects list/show`, `ls/cat`, JSON/quiet modes, Cycle/profile/PRD handling and artifact baseline commands remain compatible.
- New mutation commands call the existing API client and `/api/v1/projects` resources; authorization and source writes occur server-side.
- A create/import/attach retry with the same key returns the same Project/operation; a conflicting payload is refused. JSON output retains the key and readiness needed for a safe retry.
- Independent registration becomes visible to `projects show`, standalone Cycle creation and Campaign workers through one selected registry without process-local YAML shadowing.
- A stale Project Record version or source precondition, archived Project or unsafe repository location fails before work is dispatched; denial does not allocate a running Cycle.
- Both standalone and Campaign-launched Cycles receive the same pinned Project source/quality context while retaining their existing launch authority.
- Tests enter at the CLI/API wiring seams and assert observable Project/source state, request/response compatibility and error behavior; command names alone are not sufficient proof.

# Appendix E — Implementation and acceptance detail

## E.1 Reconciled implementation plan

Appendix A.1 and Appendix F.5 record completed source inspection at the pinned revision. Before coding, compare the implementation branch with that pin and report relevant changes; do not repeat the original assumption that all foundations are unimplemented.

| Workstream | Reuse | Add or change |
|---|---|---|
| Project CLI/API | Existing `projects.py`, shared client/auth/output, current GET routes/mapping | New lifecycle commands, typed requests/responses, scopes, idempotent operations and version preconditions. |
| Registry | `ProjectRegistryPort`, existing Project identity/fields, provider factory/runtime wiring | Writable adapter/service, migration, YAML seed/cutover, all-reader consistency and lifecycle metadata. |
| Cycle integration | Existing plural `cycles create`, the cycle request profile builder, PRD upload, `prepare_cycle()` and current Cycle/Run persistence | Pinned Project source/quality context, eligibility checks and explicit schema/persistence additions. |
| Source/workspaces | Sandbox `WorkspaceStore`, stale-base checks, revisions, leases, path containment and artifact capture; existing `VersionControlPort`/Git adapter | External source locator, managed clone/import/attach/checkout, product-defined contribution policy and guarded candidate/integration tracking. |
| Continuity | Artifact baselines, Campaign accepted trees and increment seeding, existing memory as enrichment | Durable Project handoff and mapping among Git commit, sandbox revision, Campaign tree and artifact evidence. |
| Campaigns | Existing CLI/API, policies, control log, launch intents and promotion gates | Project readiness/archive/source integration at shared launch/preparation seams; no new Campaign FSM. |
| Evidence/QA | `ArtifactVaultPort`, current artifact APIs, contract binding and typed verification | Project lifecycle/handoff evidence types and Development Configuration integration for arbitrary targets. |

Source inspection does not verify the user's running deployment, migrations, credentials or remote workers. The implementation plan must validate those separately when rollout requires them, and resolve remaining adapter/schema choices from Appendix F.4 before adding their surfaces.

## E.2 SIP-0047, retired as a runtime contract (Q30)

SIP-0047 (implemented 2025-11-29) is retired as an active runtime contract by the owner's ruling of 2026-10-17. Its implemented status stays as history, and SIP-0047 §12a records the retirement. Its principles carry forward here: a durable Project identity (FR-03), traceability from Project to Cycle, Run and evidence (FR-07, FR-09, F.2), and evidence kept apart from product source and scratch space (B.3). Its names and layout do not overwrite the implementation facts:

- Current Project lookup is YAML-backed through `ProjectRegistryPort`; writable persistent Projects are new work.
- Current Cycle persistence is `cycle_registry` with `project_id`; preserve its `cycle_id`/Run records, not an assumed `execution_cycle` table.
- Current artifact access is `ArtifactVaultPort` plus its filesystem adapter and Project/Cycle/Run references. Preserve IDs, baseline pointers and historical content retrieval.
- Current sandbox `WorkspaceStore` already supplies live workspaces, revisions and leases. Extend/integrate its boundaries for Git-backed Project source.
- SIP-0047's `CycleDataStore` and its `cycle_data/<project_id>/<execution cycle ID>/` layout are not restored. Evidence stays with `ArtifactVaultPort`, with no second system of record. A later design that needs either is a new SIP, specified against the current stores.

Project repository management remains separate from evidence storage: the external Git repository tracks authoritative product source; the vault and telemetry services retain verification and execution evidence. Source-promotion records connect them.

## E.3 Lifecycle use cases

### UC-A — Existing application (primary acceptance path)

```text
User supplies external product repo, retaining its layout and ownership
  -> register Project ID + out-of-repository development metadata
  -> clone/import for development or attach under approved isolation policy
  -> resolve owner delegation + native instructions; pin the upstream and Development Configuration revisions
  -> run agreed build/tests on unmodified source and record inherited defects/UNVERIFIED checks
  -> Cycle adds a feature in isolated workspace without onboarding restructuring
  -> QA + approved candidate; preserve pending work for subsequent Cycles
  -> authorized branch/review request/patch delivery under product policy
  -> confirm upstream integration and record the actual resulting commit
  -> external developer advances the product before the next Cycle
  -> reconcile source/instruction drift, refresh affected baseline and Development Configuration evidence
  -> deliver a second scoped feature against the same Project and external repository
```

### UC-B — New independent application (greenfield: required, the second proof)

```text
PRD received
  -> Project created/registered
  -> product-approved external Git source initialized with a product-appropriate layout
  -> Project Record, Project Development Configuration and managed development workspace established
  -> existing cycles create / shared preparation pins project_id and accepted source baseline
  -> squad builds and tests
  -> QA evidence stored through the existing artifact/verification contracts
  -> approved source revision promoted
  -> Project remains available for later Cycles
```

### UC-C — Reference benchmark

```text
Existing group_run fixture
  -> resolve reference profile to registered Project
  -> run same Project-targeted Cycle interface
  -> attach benchmark fixture/scorecard
  -> retain historical sample access/behavior
```

### UC-D — Independent game (the game SIP's, built on FR-17)

```text
New Godot or Roblox game intent
  -> create ordinary Project
  -> game-specific technical target resolved from the Development Configuration
  -> engine adapter (the game SIP's) works against isolated Project workspace
  -> (Roblox) remote Studio worker validates as required
  -> game quality evidence linked to Project/Cycle
  -> later Campaigns evolve same Project
```

## E.4 Suggested delivery increments

These are implementation slices, not fixed Campaign stages or Cycle counts.

1. **Existing-product registration and authority:** add the writable registry cutover, its validated provider rollback and the existing-reference regression proof (IR-1), and the minimum existing-CLI enrollment flow; record external repository/ref, owner delegation and out-of-repository metadata while preserving list/show and historical IDs.
2. **Repository-native discovery and inherited baseline:** managed clone/pinned checkout, existing workspace/lease integration, native instruction and Development Configuration resolution, the declaration of how the product is started for evaluation (§8.2 contract 7), agreed baseline build/tests and honest readiness/defect reporting.
3. **First scoped feature through the shared Cycle path:** typed Project context and source preconditions, the standalone and Campaign launch regression proof (IR-2), implementation/verification against inherited evidence, approved candidate and the product's normal contribution/integration process.
4. **Second feature after an outside contribution:** detect source and instruction drift, reconcile with policy, refresh affected baseline checks, and continue through the same Project/Cycle or existing Campaign authority. Demonstrate durable handoff and independent product usability.
5. **Lifecycle completeness (required before the SIP closes; not required in 2.4, the owner's ruling of 2026-10-17):** update history, archive/restore, and concurrency/conflict recovery. Any mutation enabled earlier must already meet its authorization/idempotency requirements.
6. **Greenfield Project creation (required, Q34):** a new product's external repository created at an owner-approved destination with a product-appropriate structure, then developed through the same lifecycle as an existing product. It builds on the proven external-product path, follows the first proof, and is part of what closes this SIP.
7. **Direct checkout attachment (optional):** writing in place in an approved existing checkout under explicit permissions and isolation (FR-02).

**Dependencies:** E.4.1 → E.4.2 → E.4.3 → E.4.4. E.4.6 follows E.4.3, and E.4.5 follows E.4.3. E.4.7 follows E.4.2. Across the lanes: a product with binary files waits on X-2 (§8.2.2); Outcome Evaluation's reading of an external Project waits on E.4.2's start declaration (contract 7) and on X-3. The shared fixture (§8.2.3) comes before all of them.

**2.4 carries E.4.1–E.4.4 and E.4.6:** the brownfield demonstration, with its outside contribution between the two features, and greenfield, shipped (G6). Campaigns keep no predetermined Cycle counts.

Game-specific adapters and other technical targets belong to their own SIPs and build on FR-17. Readiness must explicitly report any operation or target not yet supported.

## E.5 Migration and rollback

- Use the existing migration runner and additive schema changes. Import current YAML entries and reconcile persisted Cycle/Campaign project IDs before enforcing foreign keys; retain unknown IDs for explicit reconciliation rather than deleting history.
- Preserve existing benchmark IDs/tags/PRD resolution. They are already Projects; add lifecycle defaults and source mapping without re-registration under new IDs or forced repository relocation.
- Switch all API, Campaign and worker reads/writes to one selected Project provider. Preserve the config provider as an explicit compatibility/read-only mode or seed source, not a concurrent authority.
- Preserve `projects list/show`, `cycles create`, global output behavior, auth/config, existing artifact-baseline commands and current resource paths; add fields/options compatibly.
- Keep existing vault and sandbox layouts in place. New external source bindings and development clones do not relocate old artifacts, alter artifact IDs or drop Run lineage.
- Add Project eligibility/source context to both standalone and Campaign launch paths; verify existing reference execution and Campaign acceptance behavior for parity.
- Feature-gate lifecycle writes and provider selection where rollout requires it. On rollback, retain new Project Records, source repositories, Development Configuration revisions and evidence. Do not switch to YAML-only reads if that would make post-cutover Projects disappear; provide an explicit read-compatible rollback path.
- Refuse writes when the selected provider cannot support them, and expose provisioning failures/readiness through the existing Project read surface.
- Remove any legacy sample-specific dispatch only after compatibility criteria are satisfied; do not assume such dispatch is the existing canonical Cycle path.

## E.6 Role responsibilities

- **External Product Owner/Maintainer:** owns product intent, roadmap/priorities, scope, constraints, quality expectations and final product acceptance; defines contribution/integration policy and any delegated SquadOps decision rights.
- **Strategy:** interprets owner intent, proposes goals, scoped work and measurable criteria, and recommends subsequent improvements within that mandate.
- **Lead:** validates Project context/delegation, governs execution and coordinates repair; accepts/rejects engineering candidates only within delegated policy. Candidate acceptance does not itself establish external integration or final product acceptance.
- **Dev:** implements authorized changes in the product's native structure, maintains reproducible development bindings, and prepares source contributions under product policy.
- **QA:** records the inherited baseline, verifies candidate changes and reports regressions, inherited defects and UNVERIFIED checks separately; evaluates the owner's acceptance contract without inventing waivers.
- **Data:** preserves source/profile/evidence provenance, drift/defect attribution, cross-Cycle measurements and Project-level continuity/quality trends.

No role is granted authority to bypass the orchestrator's Cycle/Pulse invariants.

## E.7 Detailed Definition of Done

### Registry and identity

- [ ] Implementation deltas are recorded against the pinned source: YAML registry, `cycle_registry`, `ArtifactVaultPort`, sandbox `WorkspaceStore`, Campaign accepted trees and existing CLI contracts.
- [ ] There is exactly one selected authoritative Project registry/identity model; YAML seed/cutover preserves existing IDs and new Projects are visible to all runtime readers.
- [ ] Project ID remains stable across Campaigns/Cycles/workspaces.
- [ ] Independent Projects can be registered without an entry in any sample-app catalog.
- [ ] The Project Record schema and Development Configuration resolution are versioned and validated.

### External product independence

- [ ] An existing external repository registers with a SquadOps Project ID and complete metadata while producing no onboarding source-tree changes or required SquadOps files.
- [ ] Managed clones/worktrees preserve history, relative paths, repository/subdirectory roots and native build/test commands for at least one supported non-sample layout.
- [ ] External source authority is recorded separately from internal clone/cache locations; registration/import does not transfer ownership or redirect upstream authority.
- [ ] Approved development candidates, delivered contributions and confirmed integrated-upstream revisions are distinct and traceable across Cycles/Campaigns.
- [ ] A change made by an external contributor between Cycles is detected and reconciled without resetting upstream to SquadOps metadata.
- [ ] Native build/test capability remains independent of SquadOps, with recorded inherited failures/gaps governed by owner policy; archive/cleanup leaves upstream intact and retains unintegrated work/evidence.
- [ ] Unsupported layout/toolchain requirements surface a capability gap rather than causing automatic source restructuring.
- [ ] External owner product authority and any delegation to Strategy/Lead are explicit; internal candidate acceptance is separate from final product acceptance and external integration.

### Workspaces and source

- [ ] `create` establishes a product-approved external authoritative source destination and a separately managed development copy; it does not mandate the product tree structure.
- [ ] Registration of an existing repository with managed clones preserves repository provenance and safety policies (FR-02). Direct attachment (E.4.7), if shipped, meets the same policies.
- [ ] Separate concurrent Project workspaces cannot modify each other's source.
- [ ] Project source is separate from the artifact vault; existing vault/sandbox paths and historical readers remain compatible.
- [ ] Workspace path-escape, permission and conflicting-write tests pass.
- [ ] Accepted Project Git revision is tracked distinctly from artifact baseline pointers, sandbox revisions, Campaign accepted trees and latest Cycle output; the relevant identities are explicitly mapped.
- [ ] Failed and replayed Cycles cannot silently replace accepted Project source.
- [ ] Project promotion records approved revision and verification evidence.

### Execution and continuity

- [ ] Every new Cycle retains one valid registered Project; both standalone and Campaign launch paths enforce eligibility and pinned source context before dispatch.
- [ ] Project Context resolves from authoritative records for agents/tools.
- [ ] A second Cycle can evolve a first Cycle's accepted application without recreating it.
- [ ] Project handoff includes source baseline, intent, QA status, prior relevant artifacts and unresolved issues.
- [ ] Campaign is optional for a Project or Cycle.
- [ ] Existing Campaign adaptive launch and required budget/maximum-Cycle safeguards remain intact; this SIP introduces no predetermined Cycle schedule.
- [ ] SIP-0070's Cycle and Pulse behavior (cadence-bounded pulses, boundary checks and their repair loop) and the correction loop's decisions, rewind included (SIP-0086), are unchanged; the counted regression pair holds its verdict on a deploy carrying this SIP (IR-10).

### Generalized quality and instruction continuity

- [ ] The agreed build/test baseline is recorded at the pinned unmodified source revision before feature-source changes, including effective commands and Development Configuration, environment, inherited failures and UNVERIFIED checks.
- [ ] Candidate check results are separate from regression attribution; inherited FAIL remains FAIL, unknown attribution remains explicit, and proceeding with inherited defects follows owner-approved policy.
- [ ] Applicable owner/maintainer policy and repository-native tooling constrain the Development Configuration; conflicting or stale metadata cannot silently win.
- [ ] Source, relevant instruction, build/test, dependency or toolchain drift invalidates affected Development Configuration and baseline evidence until reconciled and revalidated.
- [ ] Both standalone and Campaign-launched work receive pinned source, Development Configuration, SIP-0110 snapshot and baseline references through the shared preparation path.
- [ ] Project instructions live only in SIP-0110's store; a repository instruction source reaches a task only as a required reference, bound at admission to the unit's pinned commit.
- [ ] An upstream instruction change after admission leaves the admitted snapshot unchanged and is recorded as a drift finding; only SIP-0110's re-binding changes what the unit bound (IR-3).
- [ ] A non-sample Project can define and execute its owner-approved quality contract.
- [ ] Unknown/unexecuted checks are recorded as UNVERIFIED, not PASS.
- [ ] Scenario evidence (Outcome Evaluation's), inherited/regression quality and squad execution measurements stay distinct; this SIP builds no outcome evaluation, stores Outcome Evaluation's references without recomputing them, and no held-out scenario step reaches its records, workspaces or the product repository (IR-4).

### CLI/API compatibility

- [ ] Existing `projects list/show` and hidden `ls/cat` aliases, JSON/quiet modes and Project response fields remain compatible.
- [ ] Existing `cycles create <project_id> --squad-profile ...` retains request-profile resolution, PRD auto-ingestion, config hashing and immediate first-Run execution.
- [ ] New `projects` commands reuse shared client/config/auth/error/output/paging helpers; source and registry writes execute in the authorized runtime service/worker.
- [ ] New writes enforce scopes, idempotency and version/base preconditions; retry keys and readiness are available in machine-readable output.
- [ ] Existing artifact `baseline set/get/list` semantics and Campaign launcher/control/promotion authority are unchanged; neither implies integration into the external target ref.
- [ ] Source-context additions have explicit DTO/builder/persistence/CLI mappings and tests through both standalone and Campaign preparation.
- [ ] No replacement singular `project`/`cycle start` CLI, second auth/config stack, parallel registry or mandatory artifact-layout rewrite is introduced.

### Compatibility and proof

- [ ] `group_run` can run through the Project-aware Cycle path with prior benchmark semantics preserved.
- [ ] `hello_squad` and WarmBoot continue working or have validated compatibility mappings.
- [ ] Prior Project/Cycle/Run artifacts remain readable through their existing IDs.
- [ ] Primary proof: an unfamiliar existing external repository with a supported non-sample layout registers without onboarding source edits and receives a pinned inherited build/test baseline.
- [ ] A first scoped feature completes through the existing Cycle path and the product's normal contribution/integration policy, with QA and candidate/integrated revision evidence.
- [ ] An outside developer advances the repository between Cycles; the squad detects and reconciles relevant source/instruction drift before delivering a second feature through the same Project.
- [ ] The primary proof records any inherited failures and UNVERIFIED checks truthfully; it does not rely on an artificially pristine fixture or claim inherited defects were introduced by the squad.
- [ ] The external repository remains usable with its native tooling after the SquadOps engagement is archived; pending work/handoff evidence is preserved.
- [ ] Greenfield proof (required, after the primary proof, shipped in 2.4; Q34, G6): a new product is created at an owner-approved external destination and evolved through the same lifecycle. Game targets are proved by their own SIP.
- [ ] Archive/restore is reversible without data loss.
- [ ] API/CLI authorizations, idempotency, failure and recovery tests pass.

### Integration with Outcome Evaluation (2.4)

- [x] The Spark lane's compatibility review of §8.2 is recorded in §8.6 (G3).
- [ ] Every PR that changed a shared contract named it, carried the other lane's review and added its wiring test (G4).
- [ ] IR-1 to IR-10 pass on a deploy carrying both lanes, or report *not run* with the missing prerequisite named (G5, G6).
- [ ] Starting an external product for evaluation goes through the Development Configuration's commands (§8.2 contract 7).
- [ ] The shared fixture's contract tests pass on both lanes' seams (§8.2.3), and X-1 to X-3 are shipped or their capability gaps reported (§8.2.2).

**Primary end-to-end success demonstration:** A product maintainer supplies an unfamiliar existing external repository and a scoped feature request. SquadOps registers it without source-tree changes, resolves the owner's delegation and repository-native instructions, pins an unmodified build/test baseline, and delivers a verified feature through the product's normal contribution process. Another developer then advances the source or development instructions. A later Cycle detects/reconciles that drift, refreshes affected Development Configuration and baseline evidence and delivers a second feature through the same SquadOps Project. Candidate acceptance, inherited defects, regression findings and confirmed upstream integration remain distinct. Product source/builds remain independently usable and `group_run` compatibility is preserved. Greenfield product creation is the second required proof, after this one.

# Appendix F — Supporting models and pinned source evidence

## F.1 Concept boundaries

```text
Project: Space Adventure                     [persistent product]
  SquadOps metadata + external repo/ref + development/integrated revisions
  |
  +-- Campaign: Playable prototype           [outcome]
  |      +-- Cycle cyc_001                   [governed configuration + Runs]
  |      +-- Cycle cyc_002                   [optional; adaptive]
  |
  +-- Campaign: Enemy AI                     [new outcome]
         +-- Cycle cyc_005                   [governed configuration + Runs]

Reference Project: group_run                  [same Project model]
  +-- Benchmark profile / fixture version
  +-- Cycle cyc_010
```

A Project may be developed through a stand-alone Cycle without a Campaign. A benchmark is an evaluation overlay rather than a distinct application lifecycle.

## F.2 Traceability example

```text
Project ID: prj-space-adventure
  Project Record: version 4
  Development Configuration: revision 7
  External Repository: <product-owned-repository-locator>
  Target Ref: <product-defined-integration-ref>
  Owner Delegation/Acceptance Policy: <versioned-policy-ref>
  Instruction Sources: <paths-and-digests-at-the-pinned-commit>
  Inherited Verification: <baseline-evidence-artifact-id>
  Development Baseline: abc123
  Confirmed Integrated Revision: abc123
  Campaign: campaign-enemy-ai [optional]
    Cycle: cyc_example0042
      Base Revision: abc123
      SIP-0110 Snapshot: <snapshot-id> [project instructions, references bound at abc123]
      Delivered Revision: def456
      Run: run_example0001
      QA: <candidate-verification-artifact-id>
      Regression Attribution: <baseline-comparison-evidence-ref>
      Tested Configuration: <pinned-source-configuration-environment-binding>
      Workspace Revision: <sandbox-content-hash>
      Campaign Accepted Tree: <accepted-tree-hash> [if applicable]
      Outcome Evaluation: <result-reference> [goals and results only]
      Logs: <existing-telemetry-correlation>
      Decision: accept candidate def456
      Contribution: <external-branch/review-request/patch-reference>
      Integration: confirmed <external-integration-commit> [or explicitly pending]
  Current Development Baseline: def456
  Confirmed Integrated Revision: <verified-upstream-commit> [unchanged while pending]
```

## F.3 Cross-SIP dependencies

| Existing or related design | Relationship |
|---|---|
| SIP-0064 / SIP-0065 / SIP-0074 | **Implemented foundation**: Project registry/CLI/API, project-targeted Cycle execution, PRD ingestion and artifact baselines; extend existing contracts. |
| SIP-0102 | **Accepted, shipped in parts** (steps 1, 2 and 4 in v1.4.0): Cycle workspace revision, path and lease boundaries; integrate external product source through managed Git clones. A shared contract with the Spark lane (§8.2). |
| SIP-0109 | **Accepted, shipped in parts** (from v2.0.0): control log, launch authority, accepted-tree continuity and promotion; preserve and map to Project source. |
| SIP-0047 (`sips/implemented/SIP-0047-Cycle-Data-Layout-Project.md`, originally `SIP_CYCLE_DATA_STORE.md`) | **Implemented 2025-11-29; retired as a runtime contract** (Q30, its §12a). Its principles of identity, traceability and durable evidence carry forward (E.2); its store and layout are not restored. |
| SIP-0070 | **Implemented**: the Cycle and the cadence-bounded Pulse this SIP keeps (A.2). |
| SIP-0072 | **Implemented**: its §10a *development profile*, a stack's settings bundle, keeps that one meaning (Q36, B.5). |
| SIP-0103 | **Implemented**: owns the word *manifest*; this SIP's records are the Project Record and the Project Development Configuration (Q32, Q36). |
| SIP-0105 / SIP-0108 | Stack blueprints and the benchmark registry; boundaries in B.4.1. |
| SIP-0110 | **Accepted**: owns project-instruction records, their versioning, applicability and snapshot binding (Q31; its §5k). |
| Outcome Evaluation (proposed, PR #1963) | The Spark lane's 2.4 feature: independent held-out scenarios, quality baselines and contribution (its revision 2, PR #2406); seven shared contracts (§8), reviewed by the Spark lane (§8.6). |
| `docs/ideas/IDEA_Cycle_Orchestrator_Pulses_and_Surges.md` | **Non-normative history** (Q33), headed as such. Where its Pulse differs from SIP-0070's cadence-based Pulse, SIP-0070 governs. The `CYCLE_PROTOCOL.md` it cites is not in the repository. |
| `docs/ideas/IDEA_Cycle_and_Pulse_Execution_Model.md` | **Non-normative history** (Q33), headed as such. It reads as the earlier of the two: its Pulse groups work, the reading the IDEA above corrects. Its task flow policies were built as `FlowMode`. |
| `docs/ideas/Git workflow.txt` | Git traceability and stable `main`; extend for Project-owned repositories without assuming framework-specific WarmBoot branch conventions apply to all products. |
| `docs/ideas/Doc traceability.txt` (its Process ID proposal) | Reuse traceability for product features and tests; a Project ID is not a Process ID. |
| Game Development Platform (proposed, `sips/proposed/SIP-Game-Development-Platform.md`, PR #2405) | **Downstream consumer**: builds on FR-17; engine adapters operate on independent Project workspaces, not sample-app locations. |
| Existing Campaign implementation | Optional for standalone Project work; reuse current policy, launcher, accepted-tree records and shared Cycle preparation. |

## F.4 Remaining design decisions and validation

Classes: **A** resolved before parallel development (its minimum decision stated here); **B** the
MacBook lane's implementation; **C** the Spark lane's; **D** settled at joint integration; **E** deferred.

| item | class | where it is settled |
|---|---|---|
| The transactional Project schema, write service, provider configuration and YAML seed/cutover/rollback; read consistency after cutover | B | E.4.1. Fixed now: before cutover YAML is the only authority, after it the writable registry is, and every reader sees a newly registered Project at once (contract 1, IR-8) |
| How a Git checkout and verified source capture meet the sandbox live tree, revisions, leases and binary files | **A** | §8.2.2: seeding and capture through `WorkspaceStore`; X-1, X-2 and X-3 named as cross-lane tasks |
| Starting a product for evaluation | **A** | §8.2 contract 7 and its schema (§8.2.1) |
| Typed source-context and precondition fields, their persistence and config-hash scope, in `cycle_request_body()` and Campaign launch requests | B | E.4.3, under contract 2's rule: each lane adds its own typed fields, and Outcome Evaluation adds none at `prepare_cycle()` (§8.6) |
| Development Configuration revision binding | B | E.4.2–E.4.3. Fixed now: the revision is pinned in the unit's source context before dispatch, and a newer revision never applies to a unit already pinned (B.5.1, contract 7) |
| Source-baseline read/propose/promote DTOs and subcommands; the Git mappings to artifact baselines, accepted trees and sandbox revisions | B | E.4.3, with contracts 3 and 4's no-substitution rule (§8.2.1) |
| Campaign promotion against Project source promotion, and overlapping Campaigns | B | E.4.4, reviewed against SIP-0109. Fixed now (FR-06): Campaign promotion never publishes Git changes by itself, Git promotion never rewrites a Campaign's control log or bypasses its acceptance gate, and concurrent Campaigns promote with expected-base checks |
| Safe default permissions and runtime path resolution for a registration locator | B | E.4.1; for writing in place, with E.4.7 |
| Registration reservation, brief upload, finalization and recovery | B | E.4.1 |
| Archive handling, restoration evidence and project-level quality history | B | E.4.5, before the SIP closes |
| Inherited-baseline and candidate-comparison records | B | E.4.2, in §8.3.1's vocabulary |
| Relevant-drift detection and affected-operation conflict handling | B | E.4.4, through the existing governance and event paths |
| The repository reference with SIP-0110 (contract 6) | D | after #2179, as a numbered amendment to SIP-0110 in the PR that builds it |
| Confirming repository-derived project instructions under the owner's delegation | E | until SIP-0110 has a project membership model, admins confirm them (its Q27) |
| The Project Record's owner-decision entries | B | E.4.1 |
| A unit's in-scope change to build or test definitions reaching later Cycles | B | E.4.4, within B.5.1's admission rule |
| Binary files and a product's declared commands inside the sandbox | C | X-2 and X-3 (§8.2.2), with the MacBook lane's review |
| Outcome Evaluation's record, store and runner placement | C | its own design review (the 2.4 plan's D2); this SIP fixes only the reference (contract 5) |
| New target-specific tooling and asset requirements | E | the target SIPs (FR-17; the game SIP, #2405) |

**Scope note:** SIP-0047 (originally `SIP_CYCLE_DATA_STORE.md`, 2025-11-26) was implemented in the v0 tree and is retired as a runtime contract (Q30). Revision 2 reconciled the draft with freshly pulled source; Revision 3 clarified external product ownership. Revision 4 retains that evidence and adds owner authority, inherited quality baselines, instruction precedence/drift and an existing-product-first acceptance path. Revision 5 reconciles the owner's design review of 2026-10-17 (Q30–Q36); revision 6 the Spark lane's review; revision 7 the tightening review. Proposed lifecycle writes and new development contracts are not claimed as implemented. The pinned source inspection is not a fresh deployment verification.

## F.5 Pinned implementation evidence

All paths below are relative to `backspring-labs/squad-ops` at commit `7aecfa0b3ff6576f115eba10c2ee3465774e997d`. Line references are for that revision. They identify source contracts, not results from exercising a running service.

| Evidence | Source at the inspected revision |
|---|---|
| Existing command groups/global output flags | `src/squadops/cli/main.py:61-108` |
| Existing Project commands and aliases | `src/squadops/cli/commands/projects.py:13-66` |
| Shared CLI client/config/error handling | `src/squadops/cli/client.py:28-223`; `src/squadops/cli/config.py` |
| Cycle command/request builder/PRD handling | `src/squadops/cli/commands/cycles.py:33-155`; `src/squadops/contracts/cycle_request_profiles/__init__.py:96-130` |
| Public Cycle DTO forbids extra fields | `src/squadops/api/cycle_schemas.py:41-57` |
| Project routes and auth scopes | `src/squadops/api/routes/cycles/projects.py:18-65` |
| Current Project model | `src/squadops/cycles/models.py:292-301` |
| Cycle/Run distinction and identities | `src/squadops/cycles/models.py:370-455` |
| Registry lookup port and cached YAML provider | `src/squadops/ports/cycles/project_registry.py:10-23`; `adapters/cycles/config_project_registry.py:1-65` |
| Provider factory/runtime selection and artifact-vault wiring | `adapters/cycles/factory.py:32-39`; `src/squadops/api/runtime/main.py:338-374` |
| Existing registered Project IDs/tags/PRDs | `config/projects.yaml` |
| Existing Cycle schema | `infra/migrations/001_cycle_registry.sql:6-30` |
| Shared Cycle preparation/registry lookup | `src/squadops/api/routes/cycles/cycles.py:389-461` |
| Artifact storage and per-type baseline contract | `src/squadops/ports/cycles/artifact_vault.py:10-72`; `adapters/cycles/filesystem_artifact_vault.py:1-38,99-105,212-243` |
| Existing artifact-baseline CLI | `src/squadops/cli/commands/artifacts.py:205-286` |
| Existing sandbox workspace/revision/lease behavior | `src/squadops/sandbox/workspace.py:1-18,99-277`; `src/squadops/config/schema.py:373` |
| Existing version-control port and path-validation wrapper | `src/squadops/ports/tools/vcs.py:13-76`; `adapters/tools/git.py:148-185` |
| Campaign CLI/control API and launch request construction | `src/squadops/cli/commands/campaigns.py`; `src/squadops/api/routes/campaigns/campaigns.py`; `src/squadops/campaigns/launch_requests.py:21-90` |
| Campaign accepted-tree continuity and promotion | `infra/migrations/1630_campaign_accepted_tree.sql`; `src/squadops/campaigns/increment_tree.py:42-88`; `src/squadops/campaigns/progress.py:597-634` |
| API lanes, responses, errors and paging standard | `docs/architecture/api-route-lanes.md` |
| SIP-0047's store, removed with the v0 tree, and its unread configuration remnant (revision 5, at `c294ec79`) | `dd105d1a` (2026-02-01); `src/squadops/config/schema.py:723-726` |
| SIP-0070's Pulse as built (revision 5) | `sips/implemented/SIP-0070-Pulse-Checks-and-Verification.md` §4, §4.1; `src/squadops/execution/pulse_boundary_runner.py` |
| SIP-0072's *development profile* and its preparation check (revision 5) | `sips/implemented/SIP-0072-Stack-Aware-Development-Capabilities.md` §10a; `src/squadops/stacks/development_profiles.py`; `src/squadops/api/routes/cycles/cycles.py:182-186` |
| SIP-0110's instruction records, snapshot and re-binding (revision 5) | `sips/accepted/SIP-0110-Cross-Cycle-Memory.md` §0.7, §A.3.2, §A.3.6–§A.3.8; #2179 |
| Outcome Evaluation's scenarios, independence and results (revision 5) | `sips/proposed/SIP-Outcome-Evaluation.md` §4.1–§4.4, §4.7, §7 |

# Appendix G — Revision history

| Document revision | Date | Change |
|---|---|---|
| Original draft | 2026-10-16 | Independent Project identity, workspaces, governance and cross-Cycle lifecycle proposal based on supplied design sources. |
| 2 | 2026-10-17 | Reconciles against freshly pulled `main`: requires existing CLI/API reuse; separates existing vs new operations; specifies YAML-to-writable registry cutover; preserves ArtifactVault, sandbox and Campaign authority; distinguishes source/artifact/tree baselines; updates delivery and acceptance criteria. |
| 3 | 2026-10-17 | Clarifies SquadOps as a development team for independently owned products: external authoritative source, out-of-repository Project metadata, managed clones/worktrees, preserved repository-native layout/tooling, external-contribution reconciliation and separate candidate/integrated revision tracking. |
| 4 | 2026-10-17 | Keeps external owner authority explicit; adds inherited build/test baselines and separate regression attribution; defines instruction precedence/profile drift; makes enhancement of an existing external product across outside contributions the primary proof; separates the directional core from detailed implementation appendices. |
| 5 | 2026-10-17 | Reconciles the owner's design review (PR #2401). Q30: SIP-0047 retired as a runtime contract, its principles kept (A.1, E.2). Q31: instruction records, versioning, applicability and snapshot binding are SIP-0110's; this SIP discovers repository instructions, holds development configuration and detects drift, and an admitted snapshot changes only by re-binding (B.5.1, FR-21). Q32: the Project Record and Project Development Configuration replace the Project Manifest (B.5). Q33: the Pulse IDEAs non-normative, SIP-0070's Pulse kept (A.2), FR-17 restated as capabilities for future adapters. Q34: greenfield creation required (E.4.6). Q35: the 2.4 parallel development agreement (§8). Adds the boundaries with SIP-0105 and SIP-0108 (B.4.1) and with Outcome Evaluation (§8.3); renames *check outcome* to *check result*. Q36, ruled the same day: the second record named the *Project Development Configuration*, and its keys renamed to match (B.5). The Pulse IDEAs committed under `docs/ideas/` with non-normative headers; the game SIP filed (PR #2405). |
| 6 | 2026-10-17 | Applies the Spark lane's compatibility review of §8 (§8.6, PR #2401's comment `issuecomment-6242996612`, read at `b4bbeb56`): outcome results kept out of squad roles' inputs before Outcome Evaluation's phase 2 (contract 5, FR-04, FR-09); no scenario against a live tree (contract 3); squad task inputs and containers in the independence list and IR-4; each lane done on its own evidence (G5, G6) and the window's frozen deploy (G7); contracts 1, 2 and 3 and IR-7 corrected; contract 7 added, how a product is started for evaluation, approved by the owner as written, 2026-10-17. The owner ruled the same day that the 2.4 cut requires greenfield (E.4.6) shipped (G6), approved G4–G7 as written, and kept the author as Framework Committee. |
| 7 | 2026-10-17 | The tightening review: each contract's availability, absent or stale behavior, versioning and minimum test, with schemas for contracts 1, 5 and 7 (§8.2.1); the sandbox boundary and the cross-lane tasks X-1 to X-3 (§8.1, §8.2.2); the shared fixture (§8.2.3); status vocabularies (§8.3.1); evidence tiers and the *not run* record (§8.5, the owner's clarification); the 2.4 plan cross-reference; FR-02's required and optional levels; E.4's dependencies, rollback moved into E.4.1, and E.4.5 required before close but not in 2.4 (the owner's ruling); F.4 classified. Then the Spark lane's review of revision 7: X-3 runs in a disposable copy, `campaign_id` nullable, and Q40 opened for the owner (how secrets reach an evaluation). |
| 8 | 2026-10-17 | Aligned with Outcome Evaluation's revision 2 (PR #2406) and the adopted 2.4 plan: its renamed terms (*scenario evidence*, *scenario result*, *contribution*, the *scenario measure*); contract 2's phase-1 and phase-2 fields as its §4.7 states them; contract 5 renamed *evaluation references*; Q40 named as its A4; the plan's D12 rulings on X-1 to X-3 and the shared fixture. No boundary changes. Q40 ruled the same day: evaluation-scoped, owner-approved test credentials only (§8.2.1). |
| — | 2026-10-17 | **Accepted by the owner as SIP-0112** (PR #2401), titled *Project Lifecycle Management*. The shared fixture (#2407) and E.4.1–E.4.4 and E.4.6 (#2408–#2412) placed in 2.4.0, labelled `sip:0112`; E.4.5 and E.4.7 unplaced, deliberately. |

# Appendix H — Post-acceptance amendments

## H.1 A greenfield Project is registered against an empty repository its owner made, and initialized from an approved manifest (2026-10-20; E.4.6, #2412)

**What changed.** FR-01 step 4 allowed either provisioning source at an approved destination or binding a pre-provisioned repository. §D.2 and §D.5 proposed `projects create --brief` with `origin.mode: new`. The built path is narrower:
1. **The owner makes the repository and leaves it empty.** SquadOps binds it and never creates a repository.
2. **It's registered as any external product is,** with `projects import` (`POST /api/v1/projects`), against that repository and branch.
3. **`projects initialize <project> --manifest <file> [--token-from-gh]`** (`POST /api/v1/projects/{id}/initializations`) makes the branch's first commit:
   - the SIP-0105 blueprint's layout, rendered from the approved interface manifest exactly as the scaffold renders it for a sample application's run (`scaffold.expand`), and nothing else;
   - pushed with the owner's token for that one act, never forced, and refused when the branch already has a commit;
   - recorded once per Project (`project_initializations`, migration 1807), with the manifest as submitted.

   The commit has no parent and is dated at the registration, so a retry after a push that landed makes the same commit and is recorded, not refused.
4. **From there, the lifecycle is an existing product's:** `validate`, `configure`, `baseline --capture`, then Cycles and contributions by review request. The Development Configuration names the blueprint it was initialized on (§B.4.1); `configure` refuses any other, and refuses a `stack` that isn't a blueprint.

**Not built in 2.4:** `projects create --brief` and `origin.mode: new`. A brief's role is taken by the approved interface manifest, which is the input the blueprint's layout is rendered from. Authoring that manifest from a brief is framing's work (SIP-0103), and a framing Cycle is prepared only for a READY Project (contract 1). A greenfield Project isn't READY until it's initialized and validated.

**The evidence:**
- FR-01 says registration "does not authorize remote repository creation or publication beyond the caller's configured permissions".
- The scaffold renders from a manifest, not from a brief (`src/squadops/stacks/scaffold.py`, `expand`).
- `tests/unit/projects/test_initialization.py` runs the path through the real managed clone into an empty repository, then on through validation and configuration.

**Who ruled:**
- The owner chose the destination on 2026-10-20: an empty private repository in backspring-labs, made with the owner's GitHub access (`backspring-labs/shelfnote`, recorded on #2412).
- The owner chose the product the same day: a small FastAPI and React application on `fullstack_fastapi_react`.
- The API and CLI shape is the MacBook lane's, under the owner's delegation of 2026-10-18.

## H.2 A sync names what SquadOps's own contributions account for apart from outside change, and its drift holds new Cycles until reconciled (2026-10-21; E.4.4, #2606, #2608)

**What changed.** FR-21 says drift "invalidates affected Development Configuration and baseline evidence until reconciled and revalidated". The brownfield demonstration's stages 4 and 5 showed two ways the built sync fell short of that:
1. **Who changed what.** A sync compared the baseline's tree with upstream's before reading contributions, so a merged contribution's own files read as outside source drift (#2606). The drift document is now `source-drift/v2`:
   - `changed` holds what changed outside SquadOps;
   - `integrated` lists each integrated contribution with the paths it accounts for. A path counts as the contribution's when it changed the path and upstream's content is still what it wrote. A path an outside developer changed again since is outside drift.
   - `relevant` reads both, since a contribution that changed an instruction source invalidates the configuration as an outside edit does.
2. **What holds a Cycle.** Nothing on the Cycle path read a recorded sync, so a Cycle at a baseline a sync had already found upstream past was accepted (#2608), though the drift module's own docstring said `prepare_cycle` refuses. Now, while the Project's latest sync read upstream past its current baseline with `relevant` drift, `prepare_cycle` refuses (409 `STALE_SOURCE_PRECONDITION`, naming the upstream commit and the categories), on the standalone and the Campaign path alike (IR-2's shared path).
   - Once `validate` advances the baseline, that sync describes a replaced baseline and holds nothing. The configuration and the inherited baseline are then each required at the new commit on their own, as before.

**Where it narrows FR-21:** **source drift alone holds nothing.** A Cycle pinned at the older commit develops the tree its evidence describes, and its contribution is offered on that commit, through the product's own process. Only the categories that invalidate evidence (`relevant`) hold Cycles.

**The evidence:**
- The Spark lane's stage 4 sync of `prj-z-continuum` (`demo-a-sync-1`, #2410) listed z_continuum#1's two files under `source`, beside the outside commit's.
- Its stage 5 probe created `cyc_001b267cac63` at `43369054` after that sync, and it was accepted.
- **The wiring tests:**
  - `tests/unit/projects/test_sync.py` replays stage 4 through the real managed clone, for a merge commit and a squash merge, plus a path changed again outside;
  - `tests/unit/shared_contract/test_contract1_source_context.py` enters at the create route and at the Campaign launcher's `prepare_cycle`.

**Who ruled:** the MacBook lane, under the owner's delegation of 2026-10-18. The gate is the stated design of #2565's drift module. The narrowing to `relevant` drift follows that module's own definition of what invalidates evidence.

## H.3 IR-3 restated under SIP-0110 §5ad and H.2 (2026-10-21; E.4.4, #2411)

**What changed.** IR-3 was written before two later decisions:
- **§5ad (the owner, 2026-10-20):** a Campaign's snapshot fixes which instruction revisions are in force, and each of
  its Cycles binds their `@current` repository references at its own pinned commit when the Campaign launches it.
- **H.2:** a sync's relevant drift holds new Cycles until the Project is reconciled.

So "the Campaign's later Cycles keep the admission binding" reads, after both, as follows. A Campaign is admitted with
a project instruction citing a repository instruction source at `@current`, and an outside commit then changes the
source:
1. **The Campaign's snapshot is unchanged.** It pins the same instruction revision. A Cycle already launched keeps the
   content it bound at its own commit.
2. **The drift is found and holds new work.** A sync records it (`relevant: instructions`). Until the Project is
   reconciled, the Campaign's next launch is refused, so the Campaign escalates (§B.5.1's "held and escalated"), and a
   standalone Cycle is refused too.
3. **After reconciliation** (validate, configure, baseline at the new commit):
   - **the Campaign:** its refused launch left it escalated, with the launch intent pending. Once the owner resumes it,
     its next Cycle binds the reference at its own pinned commit, the new content;
   - **a standalone Cycle** created afterwards binds the new content at its admission.
4. **A re-binding** changes the Campaign's instruction revision only as a recorded intervention, unchanged from the
   IR as written.

**What became of "carry a drift finding":** after §5ad, no drift finding is recorded per Cycle. The finding is two
records:
- the later Cycle's own binding, whose reference revision and digest differ from the first Cycle's;
- the sync's drift document, which names the changed source as `instructions`.

**The evidence:**
- `tests/unit/projects/test_ir3_campaign_instruction_drift.py` enters at the Campaign launcher's `_build_cycle`, at
  `prepare_cycle` and `pin_standalone_cycle` for the standalone Cycle, and at `sync_project`. It enters below the
  drain, so it shows what each launch binds, not the escalation and the owner's resume between them. It runs over the shared
  fixture's Tally through the real managed clone, with the repository family's own resolver. A mutant without H.2's
  gate fails it.
- Point 4 is the re-binding route's: `tests/unit/api/test_rebinding.py` and
  `tests/unit/memory/test_campaign_cycle_bindings.py`.
- Live: H.2's hold was shown on the Spark's brownfield re-run and on the Mac (#2611).
- **Not run live yet:** a Campaign's later Cycle binding a reference after reconciliation. It needs a Campaign past its
  calibration on an external Project, which is the Spark's full squad. The Spark lane runs it before 2.4's cut, on
  `z_continuum`, tracked on #2179 (the binding side's issue).

**Who ruled:** the MacBook lane, under the owner's delegation of 2026-10-18. The restatement follows the owner's
ruling of §5ad and H.2; it decides nothing new.

## H.4 A repository-backed Project's development profile is derived, its gaps are named, and Campaigns run on it (2026-10-21; #2619; placed in 2.5)

**What was found.** A Campaign on a repository-backed Project can run its calibration cycle but can never launch an
increment (#2619, the Spark lane, 2026-10-21). That holds for an external product and for a greenfield one alike: once
created, a greenfield product is a repository registered like any other, and its cycles are source-backed. There are
three causes:
1. **The template stack.** The Campaign's increment request profiles (`campaign-increment`, `campaign-increment-asks`)
   pin the `fullstack_fastapi_react` template stack, and a source-backed cycle refuses a stack (E.4.3's
   `source_backed_stack_decision`).
2. **The proposal's input.** A proposal reads the accepted cycle's interface manifest from the artifact vault. A
   source-backed cycle carries none forward, not even for a greenfield product whose approved manifest made its first
   commit.
3. **The calibration's input.** The calibration launch carries no PRD or plan, so its cycle fails at provisioning
   ("implementation plan required but absent", IR-2's live run).

A Campaign on a sample application, which lives only in SquadOps's vault, is unaffected: the 2.4 window ran four.

**The owner's direction, 2026-10-21:** "it seems we need a way to derive the stack and recipe and call out any gaps
preventing squad ops from working on it", and then "go with 2.5, write up the amendment".

**The design:**
1. **A derived development profile.** E.4.2's discovery is extended. When a Development Configuration revision is
   recorded, SquadOps reads the pinned tree and the configuration, and records with the revision what its roles
   depend on:
   - the languages and their package managers;
   - the test runners and the test command;
   - the lint and type tools, and the findings reader each takes (#2609);
   - the start declaration;
   - the blueprint the tree follows, if any. A greenfield product names its blueprint in its configuration, and the
     tree and the approved manifest are checked against it;
   - the toolchains the declared commands need. These are read from the baseline capture's own evidence, never from a
     stack's environment contract, which fits no arbitrary product. A check UNVERIFIED as `command_not_found` or
     `command_not_executable` names a missing toolchain, recorded with the image it ran on.
2. **Capability gaps, named.** Each fact the squad can't serve is a gap, with what it blocks and what would close it.
   Examples:
   - a frontend whose test framework QA doesn't author: the squad's changes there go unverified by its own tests;
   - a toolchain the sandbox image lacks: those checks are UNVERIFIED;
   - a lint without a findings reader: it is compared only whole;
   - no start declaration: Outcome Evaluation is blocked.

   The gaps are recorded with the revision, and `projects configure` and `projects show` report them. Each gap is one
   of two kinds:
   - **blocking:** the gap leaves no check that the work's footprint touches able to run. A Cycle or a Campaign whose
     work would meet one is refused before dispatch, naming it.
   - **disclosed:** reported, and recorded with each run it applies to, but not refused. For one, a missing start
     declaration blocks only Outcome Evaluation, which reports, and never the Cycle.

   This is the existing rule that an unsupported layout or toolchain surfaces a capability gap, never an automatic
   restructuring (E.7), given a record.
3. **The recipe is derived, not pinned.** Request profiles carry no stack.
   - A sample application's stack comes from its Project and the Campaign's policy, as today (#2443).
   - A repository-backed Project's cycles take the derived profile:
     - nothing is seeded, and the squad starts from the product's own tree;
     - the checks are the configuration's;
     - QA writes tests for the product's own runner;
     - a greenfield product that follows a blueprint gets that blueprint's QA and check conventions, without its
       template laid down.
   - E.4.3's guard narrows from "a stack is named" to "a skeleton would be seeded", which is what it protects against.
   - Removing the stack from the profiles comes with a resolution-parity test. Every sample application's Campaign
     definition (`examples/03_group_run/campaigns/*.yaml`, the window's four included) must resolve to the same cycle
     requests as before, with `policy.stack` set and with it unset.
4. **Campaigns on a repository-backed Project.** SIP-0109's calibration and proposal, as they read such a Project:
   - **Calibration is the inherited baseline.** The first accepted tree is the pinned commit, already checked by the
     product's own checks (FR-20). Nothing is built, so the calibration needs no PRD or plan.
   - **A proposal reads the product's tree** (the bounded view) and its derived profile, where a sample application's
     proposal reads its interface manifest. A greenfield product's approved manifest, recorded at its
     initialization (H.1), is read beside them.
   - **Increments stack on a campaign branch** in the managed clone. A standalone source-backed cycle seeds from the
     Project's development baseline and captures one commit on it. A Campaign's increments would then each restart
     from upstream, without the one before, unless that one had been merged and reconciled first. So:
     - each accepted increment's captured commit is the next increment's pinned commit;
     - its regression baseline is the previous increment's verification, at that commit;
     - the per-cycle binding (H.3, SIP-0110 §5ad) reads instruction sources as the previous increment left them;
     - contract 4's mapping holds per increment.
   - **One review request per Campaign** is the contribution: its branch, holding the accepted increments in order,
     updated as each is accepted. The owner can merge it at any time. A later process per increment can be added
     beside it, but this is the default.
   - **When upstream moves** (H.2), the campaign branch is rebased onto it before the next increment launches. A
     rebase that conflicts escalates the Campaign, never resolving by itself. Merged increments then read as
     integrated (H.2's attribution).
   - **Serial contribution was rejected:** each increment merged upstream before the next could start. It would stall
     an unattended Campaign on the product owner's review.
   - **Each increment is a source-backed cycle,** verified by the product's checks and contributed through the
     campaign branch, as above.
   - **Contract 1's pin, for an increment.** `prepare_cycle` pins a repository-backed Campaign increment's source
     context at the campaign branch's head (SIP-0109 §24bv point 3), never the Project's
     `development_baseline_commit`. Its inherited-baseline check reads the previous accepted increment's verification
     there, or the calibration record's baseline for the first. H.2's gate keeps reading the Project's baseline,
     since a sync's drift is upstream's against the Project, and §24bv point 4 reconciles it before the branch
     rebases.

**What stays:**
- A sample application's Campaigns are unchanged, and the counted pair holds (IR-10).
- Standalone cycles on repository-backed Projects are unchanged: both 2.4 demonstrations ran on them.
- A drift's hold (H.2) and the per-cycle binding (H.3) apply to every increment as to any cycle.

**Boundaries:**
- **SIP-0109** owns the calibration and proposal mechanics. This amendment states what they read for a
  repository-backed Project, and SIP-0109 records the counterpart (the Spark lane's). There, the calibration is a
  calibration record, not a cycle, and counts toward no cycle limit. The proposal reads the tree view, the derived
  profile and the previous increment's verification, and its criteria freeze as typed checks on the product's runner.
- **SIP-0113** records its own counterpart (the Spark lane's): Outcome Evaluation's Campaign baseline is an evaluation
  of the pinned commit, read against the calibration record.
- **SIP-0105** owns the blueprints. The derived profile recognises one, and never generates one.

**In 2.4:** the shared demonstration (the 2.4 plan's D13: one Campaign on an external Project across two features)
can't run its feature cycles. It reports *not run*, naming #2619 as its prerequisite, as the plan provides (G5).
- IR-3's live half ran through calibration launches instead (#2179).
- IR-2 and both demonstrations are unaffected.

**The evidence:**
- #2619's three refusals, at the lines it cites.
- IR-2's calibration cycle failing at provisioning for lack of a plan (`cyc_95c8659ae6c5`, #2611).
- The Spark lane's IR-3 run on `z_continuum`, which reached a Campaign's calibration and no further.

**Who ruled:** the owner, 2026-10-21: the direction, and placement in 2.5. The MacBook lane wrote this. The Spark
lane's G4 (on #2624) added:
- the campaign branch (the stacking gap);
- blocking against disclosed gaps;
- toolchain gaps read from the baseline's evidence;
- the resolution-parity test.

## H.5 A check failing on both sides is compared finding by finding when it declares a reader (2026-10-21; #2609)

**What was found.** In the brownfield demonstration's stage 6 (#2611), the candidate added three ruff findings to
`lint`, which already failed at the baseline: 59 findings before, 62 after. The acceptance policy reads a check only
by its result, so the change read FAIL on both sides, `inherited`, and was accepted (#2609). On an unfamiliar product,
an already-failing lint or type check is the common case. A contribution could make one worse, change by change, with
every record saying `inherited`.

**What changed:**
1. **A check may declare a findings reader** in the Development Configuration (`findings: <reader>`), from a closed
   set (`squadops.sandbox.findings.READERS`), each reader versioned. `configure` refuses an unknown reader, naming the
   field.

   | reader | a finding's key | readable when |
   |---|---|---|
   | `ruff` | `"<code> <path>"`, never the line, in either output format, with syntax errors keyed `invalid-syntax` | exit 0 (none), or exit 1 with its rows adding up to its own "Found N errors." |
   | `pytest` | `"FAILED <node>"` or `"ERROR <node>"` | exit 0 or 1, with its rows adding up to its summary, which also gives the tests it ran |
   | `lines` | each non-empty output line, digits replaced | exit 0 (none), or any other exit with a line to read |

   Anything else is unreadable, with its reason: a tool error, a collection error, rows short of a summary, or more
   than 10,000 distinct keys. An unreadable run is never read as clean, since a run that broke would otherwise erase
   the baseline's failures as an improvement.
2. **The sandbox applies the reader** to the check's whole stdout and stderr, before their tails are cut (X-3a, #2623;
   the tail was 4,000 characters, and continuum's ruff output alone was 35,921). A named reader always answers: a
   command that never ran to an exit (a setup step stopped it, a timeout, not found, no daemon) reads as unreadable,
   with why. Each tail now says whether it was cut (#2622).
3. **The inherited baseline stores each check's reading,** additive in `inherited-baseline/v1`'s check rows. Baseline
   and candidate are read by one reader at one version, through the same `run_checks`.
4. **The acceptance policy is `no-introduced-regression/v2`.** For a FAIL on both sides, when the check declares a
   reader and both runs were read:
   - **a finding key whose count grew** makes the check `introduced/regressed`. It blocks, and the verification names
     the keys;
   - **readings that can't be compared** (another reader or version, an unreadable side, or a pytest run that ran fewer
     tests than its baseline) make it `unverified attribution`, which blocks;
   - **otherwise** it is `inherited`.

   A check with no reader, or a baseline captured before v2 (`baseline has no findings`), is read whole, as v1 read
   it. Its row says so (`read: whole`, with the reason). A v1 verification stays readable as it was.
5. **§8.3.1's rule** "an inherited `FAIL` is never an introduced regression" now reads: "…unless its check declares a
   findings reader and a finding key's count grew".

**IR-9, restated for both cases:**
- **A check with no reader:** as written. The shared fixture's inherited failure stays reader-less, and stays `FAIL`,
  `inherited`.
- **A check with a reader:**
  - a key grew: `introduced/regressed`;
  - none grew: `inherited`;
  - a run that broke: `unverified attribution`.

**Blind spots, named:**
- a file renamed or moved makes its findings new keys, so the check blocks (conservative);
- a finding swapped for another of the same key, in the same file, is masked;
- a failure newly skipped or xfailed reads as removed: "no longer failing", not an improvement;
- deleted tests leave pytest's readings incomparable (fewer ran), so the check blocks.

**The evidence:**
- **The readers, on real output** (`tests/unit/sandbox/test_findings_readers.py`, #2620):
  - continuum's 59 findings at `ba8fa68b` read the same in both ruff formats;
  - stage 6's candidate `0c814a7c` grows exactly `I001 src/continuum/cli.py`, `E501` and `F401` in the new test;
  - stage 3's `2f6b3baa` grows none;
  - a collection error and a ruff tool error read unreadable.
- **The sandbox** (#2623) reads the whole output past the tail, on the same continuum output.
- **The attribution table** (`tests/unit/projects/test_baseline.py`) runs on those readings, and stage 6's
  verification is `regressed: lint gained findings…`.
- **The wiring test** (`tests/unit/projects/test_workspaces.py`) enters at `capture_inherited_baseline`, then
  `run_checks` and `attributed`. The shared fixture's `parse` is read by `lines`, and a candidate that adds a second
  failure inside it is `introduced/regressed`, while the reader-less checks are untouched.

**Who ruled:** the MacBook lane, under the owner's delegation of 2026-10-18. The Spark lane's G4 is on #2609 (the
design, issuecomment-6326651632), on X-3a's shape (a), on #2620 and on #2623.

## H.6 Contract 8: the derived development profile, which both lanes build H.4 against (2026-10-24; #2619; the MacBook lane, for the Spark lane's G4)

**Why it's a contract.** H.4's profile is written by this SIP and read by two others:
- SIP-0109 §24bv, for a Campaign's calibration record (point 1), an increment's acceptance on the product's own
  runner (point 3) and the proposal's input (point 5);
- SIP-0113 §10l, for whether the product can be started for evaluation.

The 2.5 plan has both lanes review it before either builds against it (`docs/plans/2-5-0-plan.md` §5). §8.2 and §8.2.1
carry its row as contract 8.

**When it's written.** When the inherited baseline is captured at a Development Configuration revision, SquadOps
derives the profile from three things and records it beside them: the tree at the revision's `validated_at_commit`,
the revision itself, and that capture.
- It's never edited. A new revision or a new capture derives a new profile.
- A unit reads the profile at the commit and revision it pinned. A profile at another commit or revision is refused
  as stale (`StaleProfile`), never read in its place.

**What it holds** (`squadops.projects.derived_profile`, schema `derived-profile/v1`):

| field | what it is | read by |
|---|---|---|
| `commit`, `development_configuration_revision` | the commit and revision it was derived at | every reader, to refuse a stale profile |
| `environment.image` | the image the baseline's checks ran on | its toolchains and their gaps |
| `languages[]` | each language, its package manager (or null) and the manifests that name it | the proposal's input |
| `test_runners[]` | each runner (`pytest`, `unittest`, `vitest`, `jest` or `other`): the checks that run it, the paths its tests cover, its roots (where it discovers tests; `.` is the whole tree), its `file_pattern` (an `fnmatch` glob on a file's name, refused if it holds a `/`), its whole-suite argv, its one-file argv (naming the file as `{path}` or `{name}`, or null), the findings reader that names its tests one by one (or null), and its support files | §24bv point 3: where a criterion's test file goes, what it's frozen with, how it runs alone and in the suite, and how each criterion is read |
| `lint[]` | each lint check, its tool and its findings reader (or null) | H.5's comparison |
| `toolchains[]` | each toolchain, the checks that need it, and whether the image had it | its gaps |
| `start_declared` | whether contract 7's start is declared | SIP-0113 §10l |
| `public_surfaces[]` | a base URL the start declaration serves (`http_base`, `ui_base`, copied from contract 7's entry points and never authored apart from them, so the proposal's view and the evaluation's can't disagree), a command-line entry point (`command`), or a package (`package`) | §24bv point 5: the surfaces a criterion may assert on |
| `blueprint`, `client_routes` | the SIP-0105 blueprint the configuration names, and its approved manifest's client routes; both null without one | §24bv point 3's route rendering; SIP-0113 §10l's lint rule set |
| `files.test`, `files.test_support` | repository-relative globs, matched on the whole path, classing the tree's test files and their support files. Every other tracked file is the product's | §24bv point 3's baseline-evaluator overlay |
| `gaps[]` | each gap's id, kind and subject (the check, runner or tool it is about, or null), the paths whose work it applies to (`**` when it isn't confined), why it was named, and what would close it | every reader: below |

**How a runner's tests are found and run** (the Spark lane's G4 asked for each rule to be stated):
- **Which runner owns a test file:** the first runner in list order whose roots hold the file and whose `file_pattern`
  matches its name (`DerivedProfile.runner_for`). Two runners' roots can overlap, as a monorepo's `tests/` and
  `web/tests/` do, and list order decides between them.
- **Where its argvs run:** `suite_argv` and `single_file_argv` run as a check does, in the configuration's
  `commands.working_directory`, after its `install` and `build` steps, in the checks' environment.
- **What the placeholders mean:** `{path}` is the file's repository-relative path, and `{name}` is its name.
- **Duplicate names:** a `{name}` argv runs every file of that name under the runner's roots. So the derivation uses
  `{path}` wherever the runner takes it. Where the runner can only take `{name}` and two of its files share a name, the
  derivation names a `runner_not_scopable` gap.

**The gaps.** A gap's id is one of ten, and its kind is one its id allows. What it stops follows from the two
(`Gap.stops`). No record stores what a gap stops, so no record can contradict this table:

| gap | kind | named when | stops |
|---|---|---|---|
| `no_check_ran` | blocking | the baseline ran no check: none is declared, or every one is UNVERIFIED | `work` |
| `missing_toolchain` | blocking | a check is UNVERIFIED as `command_not_found` or `command_not_executable` on the baseline's image, and no other check on its paths runs | `work` |
| `missing_toolchain` | disclosed | as above, while another check on its paths runs | `verification` |
| `test_files_unclassed` | blocking | the tree's test files can't be told from its product files, or a file `files.test` classes as a test belongs to no runner | `campaigns` |
| `missing_environment` | disclosed | a check needs an environment variable the checks' environment doesn't provide | `verification` |
| `no_start_declaration` | disclosed | no start is declared (contract 7) | `outcome_evaluation` |
| `no_test_runner` | disclosed | a part of the tree that no runner's tests cover | `squad_tests` |
| `runner_not_authored` | disclosed | a runner QA doesn't write tests for | `squad_tests` |
| `runner_not_scopable` | disclosed | a runner with no one-file argv, or one whose `{name}` argv would run two files of the same name | `criterion_scoping` |
| `no_test_id_reader` | disclosed | no findings reader names the runner's tests one by one | `per_test_reading` |
| `lint_without_reader` | disclosed | a lint check with no findings reader | `per_finding_comparison` |

**What each one stops:**
- **`work`:** a Cycle or a Campaign increment whose footprint meets the gap's paths is refused before dispatch,
  naming it, and so is a Campaign's start.
- **`campaigns`:** a Campaign's start is refused. A standalone Cycle runs, since only §24bv point 3's overlay needs
  the classes.
- **`verification`:** the checks on its paths read UNVERIFIED, as the baseline already records.
- **`outcome_evaluation`:** every scenario and quality measure reads `blocked_unverified` (SIP-0113 §10l). The Cycle
  runs.
- **`squad_tests`:** the squad's own tests don't reach its paths, so a change there is verified by the product's checks
  alone.
- **`criterion_scoping`:** a frozen criterion runs only as part of the whole suite.
- **`per_test_reading`:** each criterion is read by its own test file's result.
- **`per_finding_comparison`:** a lint check failing on both sides is compared whole (H.5).

`projects baseline` and `projects show` report every gap (H.7). Each run records the disclosed gaps that apply to
its work, and the proposal is given them (§24bv point 5).

**When it's absent.** A unit that pinned a revision with no profile reads none:
- a Campaign's start is refused, naming it (§24bv point 1);
- a standalone Cycle runs as it did in 2.4, with the absence recorded;
- a profile is never derived on the fly for a unit already admitted.

**Versioning.** `derived-profile/v1`. Fields are only added, and a reader leaves a field it doesn't know unread. An
unknown major version is refused before anything else is read (§8.2.1). The reader refuses a gap, kind, runner or
surface it doesn't know, so adding one changes `GAPS`, `RUNNERS` or `SURFACES` and this section in the same PR, under
both lanes' review.

**The fixture.** Tally's profile is recorded beside the other outputs
(`tests/fixtures/shared_contract/recorded/derived_profile/`), in the four forms:
- with `development_configuration_revision` missing;
- under `derived-profile/v2`;
- derived at the first commit, for the stale form.

Tally has no package manager and tests with unittest. It carries two gaps, both disclosed:
- `missing_environment`, for `notify`;
- `no_test_id_reader`, since no findings reader names unittest's tests one by one.

**The contract tests:**
- **`tests/unit/shared_contract/test_derived_profile_contract.py`** holds the one reader both lanes call.
  - The recording reads back as recorded.
  - An unknown major version, a missing field and a stale commit are each refused, naming the field.
  - A value outside the contract is refused, naming its field: an unknown gap or kind, a kind its gap can't take, a
    path leaving the repository, a one-file argv naming no file, a file pattern naming a path, an argv given as one
    string, or an unknown surface.
  - A test file is the first runner's whose roots hold it and whose pattern matches its name, and list order decides
    between overlapping roots.
  - A field the reader doesn't know is left unread.
  - What a gap stops follows from its id and kind.
- **`test_shared_fixture.py`** holds the recording to the fixture.
  - Its commit and revision are the configuration's.
  - Its runner's checks and its toolchains' checks are the configuration's.
  - Its test-file glob matches exactly the `checks/` files.
  - Its one-file argv runs one file alone: ledger passes, while parse, the inherited failure, fails with its own three
    tests.
- **Each seam's wiring test lands with the PR that builds it.** The derivation, this lane's next 2.5 PR, enters at the
  baseline capture. §24bv's enter at a Campaign's start and an increment's acceptance.

**What stays:** contracts 1–7 and every recorded output, unchanged, and the fixture's product untouched.

**Who ruled.** The owner placed H.4 in 2.5 on 2026-10-21. On 2026-10-24 the owner adopted the 2.5 plan, which has this
contract written first and reviewed by both lanes. The MacBook lane wrote it, under the owner's delegation of
2026-10-18. The Spark lane's G4 approved it on its PR (#2716), as §24bv's and §10l's builder. The G4 asked for three
rules stated (the file pattern, where a runner's argvs run, and which runner owns a test file), and noted duplicate
names and the base URLs' source, all of which are above.

## H.7 The profile as derived (2026-10-24; #2619; the MacBook lane, under the owner's delegation of 2026-10-18)

**What shipped:**
- **`squadops.projects.profile_derivation.derive_profile`:** `capture_inherited_baseline` runs it at every capture,
  on the tree the checks ran on, and records the profile beside the capture
  (`project_inherited_baselines.derived_profile`, migration 1808).
- **The read route:** `GET /api/v1/projects/{id}/profile` reads the latest capture's profile, and the baseline's read
  and capture carry it.
- **The CLI:** `projects baseline` and `projects show` print its gaps.

**Where it departs from H.4's text: the gaps are reported by `projects baseline` and `projects show`, not
`projects configure`.** H.4 records the gaps when a configuration revision is recorded, and has configure report them.
But they're read from the baseline's evidence (which toolchain the image lacked, which environment it didn't give),
and the baseline is captured after the revision. So the profile is derived at the capture (H.6), and configure has
nothing to report yet.

**How each field is read.** Only from the tree, the configuration and the capture:
- **Languages:**
  - Python, from its manifests (`pyproject.toml`, `setup.py`, `setup.cfg`, `Pipfile`, `requirements*.txt`) or any
    `.py` file. Its manager comes from a lock (uv, poetry, pipenv), else is pip when there's a manifest, else none.
  - JavaScript, or TypeScript with a `tsconfig.json` or a `.ts` file, from `package.json`. Its manager comes from a
    lock, else is npm.
  - Go and Rust, from `go.mod` and `Cargo.toml`.
- **Runners,** from the configuration's checks alone:
  - **unittest** (`-m unittest`): its `-s` root and `-p` pattern. Checks that name their files one by one form one
    runner, whose pattern is the names' common prefix and suffix around a `*`. Its one-file argv names the file as
    `{name}`.
  - **pytest:** its roots are its positional paths, else `testpaths`, else the working directory. Its patterns are
    `python_files`, else `test_*.py` and, where files are so named, `*_test.py`. Its one-file argv drops the
    positional paths and takes `{path}`, and is null for a working directory other than the root. #2609's pytest
    reader names its tests.
  - **vitest and jest,** run directly or through an npm, pnpm or yarn script (`--prefix`, `-C`, `--dir` or `--cwd`
    naming the package). Their patterns are `*.test.*` and `*.spec.*`. Their filters match a test file's path relative
    to its package, so the one-file argv is `-- {path}` only for a package at the repository's root, and `-- {name}`
    under a package. On shelfnote's clone, `npm --prefix frontend test -- frontend/src/__tests__/harness.test.jsx`
    found no test files, and `-- harness.test.jsx` ran exactly that one.
  - **Lint:** a check running ruff, flake8, pylint, mypy, eslint, tsc, svelte-check or biome is a lint check.
  - Any other check stays a check: it's run and read, and it isn't a runner.
- **Covers:** a JavaScript runner covers its package. A Python runner covers its packages (a top-level or `src/`
  directory with an `__init__.py`), else the top-level directories that hold Python outside its tests.
- **Support files:** each `conftest.py` under a pytest root or at the root. Under a JavaScript root, each file whose
  name starts `setupTests.`, `vitest.setup.`, `jest.setup.` or `test-setup.`.
- **Toolchains:** each check's command. It's unavailable where a check needing it is UNVERIFIED as
  `command_not_found` or `command_not_executable`, read from the check's evidence, or from its recorded reason when a
  stored baseline has no evidence.
- **Public surfaces:**
  - contract 7's base URLs;
  - `[project.scripts]`;
  - a package's `__main__.py`, run by the checks' own Python;
  - `package.json`'s `bin`;
  - the Python packages, and a `package.json` `name` that isn't private.
- **Client routes:** the frontend routes of the manifest the Project was initialized from, when the configuration names
  a blueprint.

**The gaps as derived:**
- **`missing_toolchain`** is blocking when the runners that need it cover paths that no other runner whose check ran
  covers. Otherwise it's disclosed.
- **`runner_not_scopable`** is named for a runner with no one-file argv, for a `{name}` argv over two files of one
  name, and for a vitest or jest `{name}` argv where one test file's name lies inside another's path, since their
  filter would select both.
- **`test_files_unclassed`** names files named as tests (`test_*.py`, `*_test.py`, `*.test.*`, `*.spec.*`) that no
  runner holds. Its paths are their directories.
- **`no_test_runner`** names each directory with a manifest of its own (`package.json`, or a Python, Go or Rust
  manifest) that no runner covers, and the whole product when it has no runner.
- **`runner_not_authored` isn't derived in 2.5.** Every runner this reads (pytest, unittest, vitest, jest) is one QA
  can write for. A check that names another runner isn't read as a runner, so the part of the tree it tests reads
  `no_test_runner`. The vocabulary keeps the gap for a runner read as `other`.

**The evidence:**
- **`tests/unit/projects/test_profile_derivation.py`:**
  - Tally's recorded profile is exactly what the derivation reads from the shared fixture.
  - continuum and shelfnote read as their configurations on the Mac declare them. Continuum is pytest over a `src`
    layout, ruff with its reader, and `web/` and a plugin UI with no tests. Shelfnote is pytest at the root and
    vitest through its frontend's npm script, on a blueprint with the manifest's routes.
  - Each gap is read with its kind and paths.
  - A vitest name filter that would select another file reads `runner_not_scopable`.
  - Six mutants are each caught: the group pattern not unified, a positional root kept in the one-file argv, a
    toolchain gap never blocking, untested directories not named, the baseline's image ignored, and owned files
    counted unowned.
- **The wiring test** (`test_workspaces.py`) enters at `capture_inherited_baseline`, on the fixture's real clone and
  checks. The profile it records equals the recorded one.
- **The Postgres integration test:** a capture without a profile reads absent, never empty, and the latest capture's
  profile reads back.
- **The route and CLI tests:** a capture from before profiles answers 404 at `/profile` and `null` beside the
  baseline, and a sample application is never asked for one.

**Who ruled:** the MacBook lane, under the owner's delegation of 2026-10-18, within H.4 and H.6 as ruled.

## H.8 A blocking gap refuses the Cycle work it meets (2026-10-24; #2619; the MacBook lane, under the owner's delegation of 2026-10-18)

**What shipped:**
- **H.6's rule, in one place:** `DerivedProfile.blocking_work(paths)` returns the blocking gaps that stop `work` and
  that a footprint meets.
  - An unconfined gap meets any work.
  - A confined gap meets a path its globs match.
  - Paths that aren't known yet meet only an unconfined gap.
- **At create:** `prepare_cycle` serves both the create route and the Campaign launcher. A source-backed Cycle reads the
  profile at its pin, `get_derived_profile(project_id, at=(commit, revision))`.
  - **An unconfined blocking gap refuses it** before anything is persisted, with 409 `PROJECT_STATE_CONFLICT`
    naming the gap and what closes it.
  - **An operator's plan** (`plan_artifact_refs`) whose expected artifacts meet a confined gap is refused the same
    way.
  - **A pin with no profile runs as it did in 2.4,** with a `derived_profile_absent` warning on the create response.
- **At both plan gates,** a plan validator, `validate_blocking_gaps`, refuses a plan whose tasks' expected artifacts
  meet a blocking gap.
  - At the promotion seam, the framing re-rolls and is told where (#669).
  - At the in-run seam, the run fails at the gate. Like every plan validator (`PLAN_VALIDATORS`), it's attributed
    `plan_gate_failure`.
  - Both seams are pinned by `test_plan_gate_seams.py` (the #718/#719 rule).
- **Taught before it's enforced (#686):** every plan author of a source-backed cycle is shown each confined gap: its
  paths, why it exists, and what closes it. The plan authors are the dev and qa proposers and the merger
  (`TaskType.authors_plan`).
  - It's composed with the run's plan in `RunProvisioning.prepare` (`with_blocked_paths`), as SIP-0113's proposal
    evidence is.
  - It's rendered by the managed asset `request.plan_blocking_gaps_appendix`, on the proposers' path and on the
    merger's.
  - `plan_authoring_rules` lists the validator as taught there.

**Where it narrows H.4:**
- **A standalone Cycle's footprint is its plan's expected artifacts.** Those are the only paths it declares before its
  build.
- **A Campaign increment meets the same validators at its framing gate.** Its own footprint isn't read here, and
  refusing a Campaign's start is SIP-0109 §24bv point 1's, which is the Spark lane's.

**The evidence:**
- **`tests/unit/cycles/test_blocking_gaps.py`** (23 tests):
  - the rule on the record;
  - the refusals at `prepare_cycle`: an unconfined gap, and an operator's plan meeting or clearing a confined one;
  - the absence warning;
  - the promotion seam rejecting a plan, naming the gap and what closes it;
  - the in-run seam failing the run under `validate_blocking_gaps`;
  - the profile read at the cycle's own pin, and never for a sample application;
  - the plan authors given the index, and no other task;
  - both authoring paths rendering the asset;
  - the wiring, entered at `RunProvisioning.prepare` with the real plan generation for the `validate` profile's
    framing: the merger, the plan's sole author there, carries the index.
- **Five mutants, each caught:**
  - a confined gap meeting any work;
  - unconfined gaps listed for the authors;
  - the operator's plan not read;
  - the promotion seam reading no profile;
  - the plan step dropped from `RunProvisioning.prepare`.
- **Live on the Mac** (2026-10-24), on `prj-shelfnote` (`z_shelfnote`, a test product), with this change's runtime:
  - **Revision 5, every check's command missing:** the capture's profile reads `no_check_ran` and a blocking
    `missing_toolchain` on each side, and `cycles create` was refused with 409, naming `no_check_ran`.
  - **Revision 6, only npm missing:** the profile reads `missing_toolchain (npm)`, blocking `frontend/**`. A framing
    cycle (`cyc_0661f9d38394`) was accepted at create. Its plan gate rejected two framings in turn under
    `blocking_gap`, for `frontend/src/components/BooksList.jsx` and then for `Pagination.jsx` and `BooksListView.jsx`.
    The PRD asks for frontend work, so no plan could go around the gap. The cycle was cancelled.
  - **Revision 7** restored revision 4's configuration, and its capture reads the original two disclosed gaps.

**Who ruled:** the MacBook lane, under the owner's delegation of 2026-10-18, within H.4 and H.6 as ruled.

## H.9 Contract 1's pin for an increment: a repository-backed Campaign's cycle is pinned at its campaign branch's head (2026-10-28; #2619; the MacBook lane, for the Spark lane's G4)

**Why.** H.4's "Contract 1's pin, for an increment" and SIP-0109 §24cd point 1 have a repository-backed Campaign's
increment pinned at its campaign branch's head, never at the Project's baseline. The Spark lane's G4 on #2733 agreed
the shape. `development_baseline_commit` keeps meaning the Project's baseline, because H.2's gate
(`require_reconciled_upstream`) keys a sync's findings on it. Reusing it for the head would let every increment
through the drift gate.

**What's added to `ProjectSourceContext`** (schema `project-source-context/v1`, additive):
- **`pinned_commit`:** the commit the unit's tree is seeded from, verified against and captured on.
- **`pinned_from`:** `project_baseline`, or `campaign_branch`.
- **`previous_verification_ref`:** a `campaign_branch` pin's regression baseline. That's the source verification
  (`source_verification` in the vault) of the increment whose promotion made the head. It's null at the Project's
  baseline, and at the calibration record's commit, whose baseline is its inherited one (SIP-0109 §24bv point 1).

**How it's pinned.** The Campaign launcher reads the head at drain and hands `prepare_cycle` a `CampaignHead(commit,
tree_identity, previous_verification_ref)` (SIP-0109 §24cd point 1). For a repository-backed Campaign's cycle of any
kind but the calibration:
- **with no head, it's refused** with 409 `PROJECT_STATE_CONFLICT`, never pinned at the Project's baseline by default.
  The launcher escalates on it, with the intent pending;
- **a head with no verification** must be the Project's baseline commit, where the calibration record leaves the
  branch;
- **a head with a verification** must name an accepted source verification of the head's own tree. Otherwise the
  increment has no regression baseline, and it's refused.

**What reads it:**
- **The seed** (`seed_checkout_artifacts`) reads the tree, its manifest and its provenance at `pinned_commit`.
- **Delivery** (`deliver_source_change`) verifies on, and captures onto, `pinned_commit`. A `campaign_branch` pin
  is refused at delivery for now, naming SIP-0109 §24bv point 3. Its comparison with the previous verification is
  the Spark lane's to build, and until then no candidate built on a head is judged against a baseline it wasn't
  built on.
- **H.2's gate, the inherited-baseline check and the derived profile** (H.8) keep reading the Project's baseline:
  `development_baseline_commit` and its revision.

**A context stored before 2.5** has none of the three fields. Every unit that stored one was pinned at its Project's
baseline, so that's how it reads. A stored context with only some of the three is refused, as is a `project_baseline`
pin that names another commit.

**The shared fixture** records the three fields in all four of `project_source_context`'s forms. The stale form names
the first commit in every commit field.

**The evidence:**
- **`tests/unit/shared_contract/test_contract1_source_context.py`**, entered at `prepare_cycle`: an increment with no
  head; a head past the baseline with no verification; a verification the vault doesn't hold, one that regressed, and
  one of another tree; and the accepted verification of the head's tree, which pins at the head with the Project's
  baseline intact and round-trips as stored. Also the reader: a context from before the pin, and three malformed
  pins. The first increment after the calibration pins the same tree as a standalone create, from the campaign
  branch.
- **`tests/unit/cycles/test_source_backed_run.py`**, entered at `RunProvisioning.seed` on the fixture's real clone:
  an increment pinned at the first commit is seeded there, without the second commit's `tally/report.py`. Delivery
  refuses a `campaign_branch` pin before reading any baseline.
- **Four mutants, each caught:**
  - the seed reading the Project's baseline;
  - an increment with no head let through;
  - the verification's tree not compared;
  - a context from before the pin refused.

**Who ruled:** the MacBook lane, under the owner's delegation of 2026-10-18. The shape is the one the Spark lane's G4
on #2733 agreed. The Spark lane's G4 on this contract change is on its PR.

## H.10 A vitest test-id reader, and each failing test's exception class (2026-10-28; #2757, #2619; the Spark lane, for the MacBook lane's G4)

**Why.** SIP-0109 §24ci (a), the owner's ruling of 2026-10-28, keeps §8.2's "for the intended reason" on a product's
own runner. A criterion that fails on the baseline only by an import or setup failure isn't discriminating. On a
runner with no test-id reader, a criterion's discrimination is unread. That needs two things H.5 and H.7 don't
have: each failure's class, and a vitest reader. #2757 placed the reader before `z_shelfnote`'s demonstration.

**What changed:**
1. **A fourth findings reader, `vitest` (v1),** in H.5's closed set (`squadops.sandbox.findings.READERS`):

   | reader | a finding's key | readable when |
   |---|---|---|
   | `vitest` | `"FAILED <file> > <name path>"` for a test, `"ERROR <file>"` for a suite that never loaded (or `"ERROR <file> > <suite>"` for a failed hook), the file relative to its package | exit 0 or 1, with its `Tests` summary, no unhandled error, and the rows of its `Failed Tests` and `Failed Suites` sections adding up to their counts and to the summary's |

   It reads vitest 2's default reporter, as a product's own command prints it with no TTY, with its colour codes
   taken out. The product's command is the product's own (`npm --prefix frontend test --silent` on `z_shelfnote`),
   so the reader takes the output it already prints. It doesn't add `--reporter=json`, as #2757's text assumed.
2. **pytest's and vitest's readings carry each failing key's exception class** (`classes`), where the output prints
   it.
   - pytest's comes from its long report: the line ending a failure's traceback (`<path>:<line>: <Class>`), or,
     under `--tb=short`, its first `E   <Class>:` line. It never comes from the short summary, which pytest cuts at
     80 columns ("Module…", or nothing after a long node id).
   - vitest's comes from the error line under each failure.
   - A class is extra, not a key or a readable rule, so no reader's version changes. A reading with no classes is
     stored as before.
3. **H.7's derivation:** a vitest runner's `test_ids` is `vitest`, so it no longer carries `no_test_id_reader`.
   - A jest or unittest runner still carries it.
   - A profile is never edited (H.6), so one recorded before this keeps its gap until the next capture.
   - `z_shelfnote`'s next capture reads one disclosed gap, `no_start_declaration`.

**How a class is read** (SIP-0109 §24ci (a), `squadops.campaigns.acceptance.discrimination_on_runner`):
- A test fails for the intended reason when its key is `FAILED` and its class was read and isn't a setup class.
- Every `ERROR` key is setup: pytest's setup, teardown and collection errors, and vitest's suites that never
  loaded.
- The setup classes are the import family and what the sample applications' stacks read as a suite's own defect
  (`test_runner._OWN_FRAME_SHAPES`):
  - pytest: `ImportError`, `ModuleNotFoundError`, `SyntaxError`, `NameError`;
  - vitest: `SyntaxError`, `ReferenceError`.
- A failure whose class wasn't read is never read as the test's own.

**Blind spots, named:**
- **pytest under `--tb=no`, `line` or `native`** prints no class, so every failure reads as unread. A
  configuration that wants its criteria read keeps pytest's default traceback. A bare `assert` under `--tb=short`
  is unread too.
- **One test name in two files** leaves both classes unread, since pytest's section head names the test without
  its file.
- **vitest gives a `beforeEach` failure to its test,** so it reads with the test's own class.
- **The sample stacks' message-specific `TypeError` shapes** need the application's source, which a class doesn't
  carry. So a `TypeError` or `AttributeError` reads as the test's own, as it does on those stacks when the
  application defines the name.
- **vitest's reader is validated on 2.1.9,** the blueprint's pin. Output from another major that doesn't add up
  reads unreadable, never clean.
- **The derivation names vitest's reader from the runner's kind, not from its output** (the MacBook lane's G4,
  2026-10-28). On a product with another vitest major, a configured reporter, or stderr merged into stdout, nothing
  shows at capture, and every criterion reads `blocked_unverified` at the first increment. **Closed 2026-10-28**
  (the Spark lane, after the MacBook lane's handoff). The derivation gives vitest's reader only where all of these hold:
  - the runner's package, or else the repository root's, declares a vitest spec that allows vitest 2 and nothing else (an exact version, `^2`, `~2` or `2.x`). A bound, an alternative major, a hyphen range or an alias is refused;
  - the command as run (the package script, and what the configured argv forwards to it through npm, pnpm or yarn) names no reporter and doesn't merge stderr into stdout;
  - the config it runs under names no `reporters`: the file `--config` names, which must be in the tree, or else the conventional `vitest.config.*` and `vite.config.*`;
  - no `vitest.workspace.*` sits under its root.

  Anywhere else the runner gets no reader, and a `no_test_id_reader` gap, confined to that runner's root, names why at capture. One gap is written per refused runner, so two packages keep their own reasons. A runner kind with no reader at all keeps one unconfined gap. The rule's second review (the owner's outside reviewer, through H.12) asked for the spec, forwarded-argument, `--config` and per-runner cases, and they are built and tested. That gap's reason now says what §24ci (a) rules: an
  unread runner's criterion isn't accepted as discriminating. The old text said each criterion is read by its
  test file's result, which §24ci (a) rejected; the shared fixture's four recorded profiles carry the new wording.

**Evidence:**
- **Real output:** pytest 9.0.2 under `--tb`'s default, `short` and `no`, and vitest 2.1.9 run by the product's
  own command shape, with and without `CI` (which colours it), whole and one file at a time. All over invented
  tests (`tests/fixtures/findings/pytest-classes*.txt`, `vitest-2.1.9-*.txt`), read by
  `tests/unit/sandbox/test_findings_readers.py`.
- **The decisions on those readings:** `tests/unit/campaigns/test_runner_acceptance.py`.
- **The derivation:** `test_profile_derivation.py`, where `z_shelfnote`'s vitest runner now names its tests.
- **Mutants, each caught:** pytest's crash line ignored, a shared head given a class, vitest's rows not held to
  its summary, its unhandled errors read as true, its classes not read, and its runner given no reader.

**Who ruled.** The owner (SIP-0109 §24ci (a), 2026-10-28) placed the reader and the classes with #2619. The Spark
lane built them. Item 3 changes contract 8's derivation, so it needs the MacBook lane's G4.

## H.11 H.4's recipe, as built: a product's cycle seeds no skeleton, and is shown its own test runners (2026-10-28; #2619; the MacBook lane, for the Spark lane's G4)

**What's narrowed.** H.4 point 3 removes the stack from the request profiles, with a resolution-parity test over every
sample application's Campaign definition. Built that way, it would change the profiles that every pinned definition and
verification set resolves through:
- under SIP-0109 §24bs, an undeclared `policy.stack` is "the campaign profiles' own stack";
- the request-profile taxonomy (#316, R2.4) freezes every released profile byte for byte, so a pinned config resolves
  to what it ran.

So the sample applications' profiles keep their stack. A repository-backed Project's increments get a profile of their
own with none, `campaign-increment-source`. The parity test guarded a removal that isn't made. The taxonomy's own pins
(`test_a_pinned_config_resolves_as_it_did`, `test_every_released_profile_is_frozen_byte_for_byte`) hold every definition
and profile as they were, and pass unchanged. The Spark lane agreed the narrowing on 2026-10-28, and the 2.5 plan's
row for the recipe points at this PR.

**What's built:**
1. **`seeds_skeleton(config)`** (`squadops.cycles.preflight`): true for a `build_profile` (a skeleton and its
   authored manifest) or a `contract_ref` (a seeded contract), and never for `development_profile` alone.
   - E.4.3's guard calls it. Its check was already this narrow in effect; now it's one rule, by the name point 3 gives
     it.
   - SIP-0109 §24bv point 1's creation rule calls the same rule on the resolved `proposal_profile`, so any profile
     that seeds nothing passes it, whatever its name.
2. **`campaign-increment-source`**, a campaign profile: `campaign-increment` without the stack.
   - **No `build_profile` or `development_profile`.**
   - **No `manifest_max_attempts`:** framing authors no manifest without a `build_profile`.
   - **No `build_tasks`:** a legacy flag that the workload sequence replaces.
   - **No `required_checks`.** `frontend_build` and `required_files` are a stack's checks over its skeleton. `tests_pass`
     is the qa container's suite, which runs one framework, not the product's runners. The product's own checks verify
     the change at delivery (FR-20), as they do for every standalone source-backed cycle.

   Campaign creation accepts it (`_require_profiles`), and a bound retry or repair runs from it. The taxonomy lists it
   with the campaign's profiles, as the one added since the taxonomy froze them.
3. **A product's cycle that seeds a manifest is refused** (422, `source_backed_seeded_manifest`), before a contract is
   derived or stored. #779 derives a verification contract from any manifest seeded in `plan_artifact_refs`. That was
   the way around E.4.3's `contract_ref` refusal. A sample application's seeded manifest still derives its contract.
4. **QA writes for the product's runner.** The run's checkout manifest records each runner of the derived profile
   (`runners`, additive). The profile is read at the Project's pin, as SIP-0109 §24cd point 3 rules, so a Campaign's
   increments are shown the same runners between reconciliations.
   - Every authoring task's repository view shows them in its checks block: the checks that run each runner, the file
     names it takes, its roots, and the paths it tests (`request.source_repository_runners_block`).
   - A pin with no derived profile is shown its checks alone, as in 2.4. Create has already warned
     (`derived_profile_absent`).
   - A checkout manifest stored before this reads with no runners.

**Not built here:**
- **A blueprint's conventions without its template.** Point 3 gives a greenfield product that follows a blueprint that
  blueprint's QA and check conventions.
  - A stack's conventions live in its development profile, and that profile's QA text places tests by the stack's
    layout. `fullstack_fastapi_react`'s says "Place tests in backend/tests/".
  - `z_shelfnote`, made from that blueprint, keeps its backend tests in `tests/` (H.7: pytest at `.`).
  - Taking the blueprint's development profile whole would show QA two places for one test.

  So a repository-backed cycle runs under the default development profile, as every 2.4 standalone source-backed
  cycle did, and its tests are placed by the runners above. A blueprint's conventions without their test placement
  remain on #2619.
- **The `qa.evaluate_increment` drop** stays held until the Spark lane's acceptance on the product's runner (SIP-0109
  §24cd point 6) is on main.
- **Where a criterion's test file goes** on the product's runner is SIP-0109 §24bv point 5's: the change request names
  each criterion's surface, and the file follows from the runner that tests it.
- **A repository-backed increment's bound retry or repair** carries its change request without a candidate manifest,
  since its change request has no `manifest_delta` (§24bv point 5). `increment_seed` reads a seed only where a manifest
  was promoted. That's point 5's to settle with the Spark lane's launches.

**The evidence:**
- **`tests/unit/cycles/test_source_backed_recipe.py`**, entered at `prepare_cycle` (the create route's and the
  launcher's one path) with the shared fixture's Project:
  - a product's cycle on `campaign-increment-source` is prepared and pinned;
  - one on `campaign-increment` is refused, naming `build_profile`;
  - a seeded manifest is refused before any contract is stored, while a sample application's still derives one;
  - `seeds_skeleton`'s table;
  - Campaign creation and a bound retry and repair on the new profile.
- **`tests/unit/cycles/test_source_backed_run.py`**, entered at `RunProvisioning.seed` and the envelope a live task is
  dispatched with, on the fixture's real clone:
  - an increment pinned at the first commit is shown Tally's unittest runner, read at the Project's pin;
  - the rendered section names it;
  - a pin with no profile is shown its checks alone.
- **`test_source_repository_section.py`** renders the block with the real renderer and the shipped assets.
  **`test_checkout.py`** round-trips the runners and reads a manifest stored before them.
- **Nine mutants, each caught:**
  - `development_profile` counted as seeding;
  - the manifest refusal dropped, or applied to every cycle;
  - the runners read at the increment's own commit, never seeded, dropped from the view, or never rendered;
  - the new profile pinning a stack, or losing its ruling gate.

**Who ruled:** the MacBook lane, under the owner's delegation of 2026-10-18. The owner confirmed the work on
2026-10-28. The narrowing was agreed with the Spark lane, whose G4 is on the PR.

## H.12 The second review after the MacBook lane's handoff: an outside reviewer, through the owner (2026-10-28; §8.2, §8.5 G4; the owner's ruling)

**What changed.** §8.5's G4 ("the contract named, the other lane's review, a wiring test, additive only") assumed two
lanes. On 2026-10-28 the owner moved the MacBook lane's remaining 2.5 work to the Spark lane, so no other lane is
left to review.

**The ruling** (the owner, 2026-10-28): "for a second review when needed, just give me the details and I will use
ChatGPT".
- **"The other lane's review" becomes an outside reviewer's,** which the owner runs.
- **The supervisor writes a self-contained review packet** for each PR that changes a shared contract:
  - the PR and its head sha;
  - what the contract was and what it becomes, with the diff of the contract change;
  - every reader of it;
  - what could break;
  - the questions for the reviewer.
- **The PR doesn't merge until the review is relayed.** Its outcome is recorded on the PR as the outside reviewer's,
  never as the owner's own view.
- **The rest of G4 stands:** the contract named, a wiring test, additive only.

**Who ruled.** The owner. The supervisor (the Spark lane) recorded it.

## H.13 A product made from a blueprint runs under its development profile, and is shown its conventions without its test placement (2026-10-28; #2619; the Spark lane, from the MacBook lane's handoff)

**What was found**, read in the code before building:
- **A product's cycle runs under `python_cli`.** A source-backed cycle runs under the default development profile
  unless its request names one, and none of the profiles a product's cycle runs on does (`campaign-increment-source`,
  `implement`, `validate`). So a frontend change on `z_shelfnote` got:
  - the developer's system supplement for a Python package ("Use relative imports within the package");
  - a completion ceiling of 4,000 tokens, where the blueprint's profile has 12,000;
  - a `.py`-only source filter for the test author's own run, with pytest as its only framework;
  - a collected-test vocabulary with no vitest names in it, for a repaired suite (`_repaired_suite_files`).
- **Which of the blueprint's prose would place a test.** Taken whole, the blueprint's profile places files and tests by
  the skeleton's layout. On the plan's tasks, which take the focused prompts, just one piece of its prose reaches the
  model: the developer's system supplement ("All backend files go under backend/, all frontend files under
  frontend/").
  - "Place tests in backend/tests/" reaches only the plan-less test author's prompt, which isn't shown the product.
  - Framing's stack narrative ("Tests are pytest for the backend under `backend/tests/`") is keyed on
    `build_profile`, which a product's cycle never has.

**The choice: the handoff's shape, with the profile's skeleton prose withheld and a product's conventions in its
place.**
1. **The development profile is pinned at `prepare_cycle`.** When the derived profile at the pin names a blueprint,
   that blueprint's development profile goes into `execution_overrides`, as `_seed_derived_contract` pins a
   `contract_ref`. Pinning beats deriving it at each consumer:
   - it's one value on the cycle record;
   - every reader of `effective_development_profile` reads it, without change: the developer and the test author,
     patch acceptance, plan validation, the correction loop's ownership veto, fault injection, and create's own
     preflight, which runs after it;
   - a retry or repair is prepared the same way, so it reads the same value.
2. **Test placement comes from the runners, as H.11 shows them.** The profile's prose for the skeleton is withheld
   wherever the product's repository view is shown. In its place, the view shows the blueprint's conventions for a
   product: a managed asset per stack that the profile names (`product_conventions_template`, beside
   `fill_only_template`). It says what the stack's languages, frameworks and tests expect of a change, and never
   where a file or a test goes.
   - **Why a second asset, not an edit to the profile's prose.** The two are for different readers: the skeleton a
     sample application fills, and a product's tree, whose layout is its own from its first commit. That's the
     split `stack_narratives/` and `profile_narratives/` already make.
   - **Why the profile's prose is left as it is.** The verification sets measure the sample applications under it.
3. **No pin for a plan-less cycle.** Only the plan's tasks are shown the product, with its runners. A plan-less test
   author would be given the blueprint's own placement, so such a cycle keeps the default.

**What's built:**
- **The pin:** `_pin_blueprint_conventions` (`api/routes/cycles/cycles.py:322`), called in `prepare_cycle` (`:741`)
  before the effective config is read. It reads the derived profile once, through `derived_profile_at_pin` (`:630`),
  and the blocking-gap check takes the same read. Nothing is pinned in any of these cases:
  - no profile at the pin;
  - no blueprint, or a blueprint whose profile declares no product conventions;
  - a `development_profile` the request already names, since the operator's choice stands;
  - no implementation plan.
- **`blueprint_development_profile(stack)`** (`stacks/development_profiles.py:604`): the scaffold stack's bound
  profile (#832), when it declares product conventions, or `""`.
- **`DevelopmentProfile.product_conventions_template`** (`:110`), set for `fullstack_fastapi_react` and `nextjs_ts`.
  Its two assets are `request.source_repository_conventions_fullstack_fastapi_react` and
  `request.source_repository_conventions_nextjs_ts`.
- **The repository view** (`capabilities/handlers/source_repository.py:31`, `:64`):
  - `product_conventions_template(inputs)` is the source-backed run's asset, or `""`;
  - `request.source_repository_appendix` (version 3) shows it between the map and the checks, so the runners, which
    place tests, come after it.
- **The developer's system prompt** (`capabilities/handlers/cycle/develop.py:492`) leaves out the profile's
  supplement where the view shows product conventions.
- **The composer's budget** counts the larger of the two assets among the shared context slots
  (`context_assembly.py`).

**What a product with no blueprint keeps** (`z_continuum`, or a baseline with no derived profile): exactly 2.4's
behaviour.
- `python_cli`, with its system supplement, its 4,000-token ceiling, pytest, and the `.py` filter.
- No conventions block.
- A repository view rendered byte for byte as before, since the appendix's new slot collapses when it's empty.

A sample application is unchanged too: the conventions are keyed on the run's repository view, which only a
source-backed run has.

**What changes for a product made from a blueprint**, beyond the prompt text:
- The test author's own run takes the blueprint's frameworks: pytest and vitest, with the frontend build check, for
  `fullstack_fastapi_react`.
- Its sources there are only the squad's own files, never the checkout. So a frontend with no `package.json` among
  them skips its build, and a skip is never a failure.
- A frontend build that fails on the squad's own files fails the task, as it does on any fullstack run.

**What stays:**
- `seeds_skeleton` is false for every pin this makes: a `development_profile` lays down nothing. E.4.3's guard still
  refuses `build_profile` and `contract_ref`.
- Contract 8 is unchanged. Its `blueprint` field gains one reader, the pin.

**Not built here (remaining on #2619):**
- **`nextjs_ts`'s collected-test vocabulary places tests.** It's the scaffold's `__tests__/` rule (#1534), and patch
  acceptance reads a repaired suite by it, not by the product's runners. `fullstack_fastapi_react`'s vocabulary is
  names alone, so `z_shelfnote` is unaffected. Reading the runners there is the follow-up.
- **A plan-less product cycle's test author isn't shown the product.** The monolithic test prompt has no repository
  view, with or without a blueprint. Every source-backed profile in use takes the plan, which is why such a cycle
  isn't pinned (point 3 above).
- **The repairs (`qa.test_repair`, `development.correction_repair`) are shown neither** the product's view nor the
  profile's prose, as before.

**The evidence** (`tests/unit/cycles/test_blueprint_conventions.py`):
- **At `prepare_cycle`,** on `campaign-increment-source`, for five pins:
  - a product made from `fullstack_fastapi_react` is pinned to it, and one made from `nextjs_ts` to `nextjs_ts`;
  - a product with no blueprint runs under `python_cli`, and so does a pin with no profile;
  - an operator's `python_api` stands;
  - none of them seeds a skeleton.
  A plan-less cycle isn't pinned, and a sample application's registry is never asked.
- **At the developer's and the test author's `handle`,** with the prepared cycle's own `resolved_config()`, a
  shelfnote-shaped repository view (pytest at `.`, vitest under `frontend`), and the shipped assets:
  - the model is shown the conventions block and both runners;
  - none of the skeleton's placements reaches it: `backend/tests`, `frontend/src/__tests__`, "All backend files go
    under backend/", `__tests__/`;
  - the developer's system prompt carries no supplement, and its ceiling is 12,000;
  - the test author's own run is `both`.
  The no-blueprint product's developer gets `python_cli`'s supplement byte for byte and 4,000, and its test author's
  run is `pytest`.
- **A sample application** under the same profile keeps its skeleton supplement.
- **The rendered developer prompt:** 513 words over its sections, in order:
  1. the task;
  2. the product, with its map, the conventions, its checks and runners;
  3. the expected files;
  4. the PRD.
- **Nine mutants, each caught:**
  - the pin never made, or read from no blueprint;
  - the pin overriding the operator, or reaching a plan-less cycle;
  - a blueprint pinned without its product conventions;
  - the conventions shown to a sample application, or never rendered;
  - the skeleton supplement kept on a product's run;
  - a test placement written into the conventions asset.
- **Loaded checks:** `2619-blueprint-conventions` (the runtime) and `2619-blueprint-conventions-neo`, each run on the
  source.

**Who ruled.** The Spark lane built it, within H.4 point 3 as the owner ruled it (2026-10-21) and H.11's
narrowing. The second review is an outside reviewer's, through the owner (H.12), recorded on the PR.

## H.14 Contract 5 names a calibration record in place of a cycle: the baseline reading of a repository-backed Campaign (2026-10-28; §8.2 contract 5, §8.2.1; SIP-0113 §10l, §10ac; SIP-0109 §24bv point 1, §24cc; #2619; the Spark lane, for the outside review H.12 provides)

**What changed.** On a repository-backed Project a Campaign's calibration is a record, not a cycle (SIP-0109 §24bv
point 1), and SIP-0113 §10l evaluates the record's commit as the Campaign's baseline. §8.2.1's contract 5 schema has
`cycle_id: str`, so a reading of a record had nothing true to put there. Contract 5 gains one additive field:
- **`calibration_record_id: str | null`**, the calibration record whose commit the reading evaluated;
- **`cycle_id` is null only on such a reading.** A reference names exactly one of the two, as the Campaign's accepted
  tree does (SIP-0109 §24cc, `AcceptedTree`). Putting the record's id in `cycle_id` was refused by this SIP's own rule:
  identifiers never substitute for one another (§8.2.1).
- **A cycle's reference is unchanged, byte for byte.** `calibration_record_id` is written only when it is set, so the
  shared fixture's recorded `valid` form is still the reference a cycle's record yields. The reader reads an absent key
  as null, which leaves `cycle_id` to name the unit. It refuses a reference that names neither unit or both, and a
  calibration reference that names a previous tree, as the record does (the outside review of PR #2788, P3-3).
- **The schema stays `outcome-evaluation-ref/v1`:** the field is added, none is repurposed, and no reference is stored
  in Project history yet, so no stored reference reads differently.
- **The shared fixture records the new form** as `outcome_evaluation_ref/calibration_record.yaml`, a fifth form for
  this output only (P3-4). Its tree is the second commit's, reached through the recorded mapping.

**Evidence.**
- `squadops.scenarios.reference` (`_unit`) and `squadops.scenarios.evaluation` (`EvaluationRecord`'s check).
- Migration `1980_scenario_evaluation_calibration_record.sql`, whose CHECK holds the same rule in the table.
- Held by `tests/unit/shared_contract/test_contract5_evaluation_reference.py`:
  - the fixture's `valid` form unchanged;
  - its `calibration_record` form exactly what a record's reading yields;
  - each refusal.
- Held by `test_outcome_evaluation_ref_recording.py` (the form's tree, through the mapping) and by the store's
  integration test against Postgres.
- The wiring test enters at `CampaignProgress.calibration_recorded`
  (`tests/unit/scenarios/test_campaign_baseline_reading.py`).

**Who ruled.** The owner placed SIP-0113 §10l in 2.5 (2026-10-21); its design is the supervisor's. The field's shape is
the Spark lane's build choice (SIP-0113 §10ac), for the outside reviewer's G4 (H.12), recorded on the PR.

## H.15 A product's qa suite runs on the product's tree, and the qa prompt shows what it showed (2026-10-29; E.4.3, H.4 point 3, H.11 point 4, H.13; SIP-0109 §24bv point 3, §24cl; #2815, #2619; the supervisor's ruling under the owner's 2.5 grants)

**What was found** (#2815). The 2.5 main demonstration's round 3 (`cmp_ce4c95f2f307` on `prj-z-continuum`) stopped
twice on a criterion the product meets. `z_continuum` has no blueprint, so its cycles run under `python_cli` (H.13).
- **`cyc_60a71c2b2be2`, run `run_9520f92ee9f2`** (the first increment): the criterion's test got a 404 for the plugin
  the increment added, and the product's diagnostics listed no entry for it. The correction protocol aborted.
- **`cyc_7e42e45adc6d`, run `run_89b95f35891f`** (the increment after the reconciliation): "Expected exactly one entry
  … got 0". The decision task read it as a runtime with no plugins registered.
- **The qa task's workspace held 96 files,** every plugin manifest among them (its recorded authoring envelope). Its
  test report counted 34 source files.
- **The product registers its plugins from a manifest per plugin** (`plugins/<id>/plugin.toml`) when it starts. The
  run held none, so it registered none. The product's own tests pass on its own runner, on the full checkout (its
  inherited baseline).

**The cause.** The qa task's suite ran on `qa_prompt_contents.source_files`: the stack's source files by extension (`.py`
alone under `python_cli`) and its build-support files by basename. That function was written for a sample
application, whose tree is all source and support files. It's also what the monolithic qa prompt shows and what the
composer counts (#2805), so the run's tree and the prompt's files were one value. A product reads files its stack's
filter doesn't call source: config, manifests, templates, its test fixtures. Any criterion that exercises one of them
failed in-cycle however correct the build, and the correction loop couldn't fix it.

**Two statements this corrects.**
- **H.13** says a blueprint product's test author runs on "only the squad's own files, never the checkout". The
  acceptance workspace's filter selects by type (`source`, `config`) whatever produced a file
  (`DispatchedFlowExecutor._resolve_artifact_contents`), so the checkout's files are in the test author's workspace:
  96 on `run_89b95f35891f`. It was the source filter that cut them. H.13's "the `.py` filter" for a product with no
  blueprint now holds for its prompt only.
- **SIP-0109 §24bv point 3** says the emission and correction seams "see the candidate on the branch head". They saw
  it, and the qa suite ran on part of it. Now it runs on all of it but its tests, so the sentence holds as written.

**What changed:**
1. **The run tree is split from the prompt's files** (`squadops.capabilities.qa_run_tree.suite_run_tree`).
   - **A source-backed run's** (the task carries `source_repository`, E.4.3; read through one predicate,
     `source_repository.source_backed`, which H.13's conventions now read too): every file of the task's accepted
     workspace (`artifact_contents`) except a test. That is the product's source, the data and config its runtime
     reads, and its own test support (`conftest.py`, fixture files, helpers under `__tests__/`).
   - **A test** is a file any stack's conventions name one or any stack's runner collects (`test_file_patterns`,
     `collected_test_patterns`), or one the product's runners declare (their `file_pattern`, H.11 point 4). Every
     stack's, because a product runs under its blueprint's profile or the default (H.13), which needn't be the stack
     its tests are written for. So the product's own tests never run beside the suite under test: its runner judges
     them at delivery (SIP-0109 §24cl).
   - **A sample application's** is `source_files`, unchanged byte for byte.
2. **Every path of the qa handler that runs a suite takes it:** the emission, the execute-only retest, the contract
   probes (never on a product, since E.4.3 refuses a `contract_ref`) and the lint reading (#1937: "the tree the run
   evaluated").
3. **The prompt and the estimate don't change.** The monolithic prompt still shows `source_files` and the focused
   prompt `qa_test_prompt_contents`, and the composer counts them as before (#2805, #2810).
4. **A product's retest carries the marker:** `RETEST_PRESENCE_KEYS` gains `source_repository`, so a repaired suite is
   retested on the tree its emission ran on. The retest renders no prompt, and memory never composes it.

**The seams that evaluate a product's qa criteria, and the tree each one sees:**

| seam | runs in | tree before | tree after |
|---|---|---|---|
| qa emission: `tests_pass`, the frontend build and backend import checks (`QATestHandler.handle`) | eve | the stack's source and support files of `artifact_contents` | the product's tree (point 1) plus the suite |
| qa retest after a qa or a dev repair (`reexecute_repaired_suite` → `_handle_retest`) | runtime-api composes, eve runs | the same source files, since the retest wasn't told it was a product's | the product's tree plus the patched files |
| the qa task's own typed checks (`_evaluate_typed_acceptance`) | eve | `acceptance_workspace_files` whole, with the task's files | unchanged |
| a repair's typed checks (`_attach_typed_checks`, on `repair_base_files`) | eve or neo | the accepted workspace whole, with the failed task's files and the patch | unchanged |
| the runtime's verifier and file-owned gate (`patch_verification.verify_patched_artifacts`) | runtime-api | the same, typed criteria only: it runs no suite | unchanged |
| the dev task's own typed checks (`command_exit_zero` reaches no test runner) | neo | `acceptance_workspace_files` whole | unchanged |
| `qa.evaluate_increment` | eve | not planned for a repository-backed increment (SIP-0109 §24cl item 2) | unchanged |
| the increment's acceptance (SIP-0109 §24cl) | the sandbox | the product's full tree, on its own runner | unchanged |

**On a tree that lacks a file.** The run tree is the workspace the task was handed, so a file the workspace doesn't
hold is absent from the run, as it is from the product the squad delivers, and the suite fails as the product would.
`artifact_contents`' 512 KB resolution limit (D3) bounds both. The test report counts the files the run had.

**What stays, and what isn't built:**
- **A product's pytest configuration is now in the run,** as it is under the product's own runner. One whose
  `addopts` names a plugin the qa image lacks (it installs pytest alone, `agents/instances/qa/requirements.txt`)
  would fail the run as a usage error. Not seen; named here, not built around.
- **A product test whose name matches no convention and no declared runner pattern** is materialized beside the
  suite, and runs if the product's own runner configuration collects it.
- **The qa repairs' and dev repairs' prompts** are unchanged: they show what #2810 counts.

**The evidence:**
- **The wiring test** (`tests/unit/cycles/test_product_suite_run_tree.py`), entered where the cycle enters: an
  invented product whose app registers its plugins from `plugins/<id>/manifest.toml` at startup, seeded by
  `seed_checkout_artifacts`, its qa task enriched by `_enrich_envelope`, its suite run by `QATestHandler.handle` with
  real pytest, and its retest composed by `reexecute_repaired_suite` and run by the handler. On `python_cli` and on a
  blueprint's `fullstack_fastapi_react`. Before the change both fail as the live runs did (a 404 and a missing
  fixture, on 4 source files; the retest without the marker). After it, both pass, the product's own test, which
  needs a harness the qa image lacks, is never run, and the lint reading reads the run's tree.
- **The control** (`tests/unit/capabilities/handlers/test_sample_run_tree_characterization.py`): a sample
  application's suite tree and lint tree on all five development profiles and three paths (focused, monolithic,
  retest), pinned to a golden captured from `origin/main` at `6b9ee472`.
- **The prompt:** a product's focused and monolithic prompts are byte-identical to a sample application's on the same
  workspace, and its suite runs on its tree (`test_qa_prompt_contents.py`).
- **Thirteen mutants, each caught:** the product's run on the source files; the marker never or always read; the
  product's own tests kept; its runners' patterns dropped; one stack's conventions only; `is_test_file`'s directory
  clause; the retest forwarding no marker, or running on the shown files; the emission on the shown files; the
  monolithic or the focused prompt showing the run tree; the lint on the shown files.
- **Loaded checks:** `2815-qa-run-tree` (eve), `2815-retest` (the runtime-api) and `2815-dev-marker` (neo), each run
  on the source.

**Who ruled.** The supervisor (the Spark lane), under the owner's 2.5 grants, on #2815's proposed fix: the run tree
split from the prompt's files, and the prompt unchanged.

## H.16 What a product's run tree admits, bounded: the framework's pytest configuration, a runner's pattern under its roots, and the limit past 512 KB (2026-11-03; H.15; #2817; the owner's go on 2.5.1)

H.15's second reader found that the tree H.15 admits needed bounding (#2817). Three things changed, and one sentence
of H.15 is corrected.

1. **The qa image's suite runs under the framework's own, empty pytest configuration** (`pytest -c <the null
   device> --rootdir=<the run root>`, `test_runner.run_generated_tests`), never the configuration in the tree.
   - **What broke.** H.15 put a product's `pyproject.toml`, `pytest.ini`, `setup.cfg` and `tox.ini` in the run tree,
     and the qa image's `pytest .` read them:
     - `python_files = ["check_*.py"]` collected nothing (exit 5);
     - `addopts = "--doctest-modules"` ran the product's doctests;
     - `required_plugins` named a plugin the qa image, which carries pytest alone, doesn't have;
     - `filterwarnings = error` failed the suite on a warning;
     - `strict_config = true` refused the run on a key the qa image's pytest doesn't know.
   - **What it doesn't change.** Conftest files still load, because they are the tree's test support. A sample
     application ships no pytest configuration, so its runs are unchanged.
   - **Why the framework's configuration, not neutralized options.** The issue's alternative was to clear the
     selection options one by one (`-o addopts= -o python_files=…`). That would leave every option nobody listed
     still governing the run.
   - **The product's own runner is unaffected.** It still runs the suite under the product's configuration in the
     sandbox (`execution/product_suite`, #2818).
2. **A product runner's `file_pattern` names a test only under that runner's roots** (`qa_run_tree.product_tree`,
   through `derived_profile.runner_holds`, which `Runner.holds` now calls too: one rule).
   - H.15 matched the pattern by file name anywhere. So unittest's `test*.py` rooted at `tests` dropped a source
     module `orchard/testing.py`, and a runner's `*.py` dropped every Python file, `conftest.py` and source included.
   - H.15's line "a test is … one the product's runners declare (their `file_pattern`)" now reads: **one a product's
     runner holds, under its roots.**
3. **H.15's sentence on a tree that lacks a file is corrected.** It said "a file the workspace doesn't hold is
   absent from the run, as it is from the product the squad delivers". That holds only below `artifact_contents`'
   512 KB resolution limit. Past it, the product holds a file the run doesn't (`dispatched_flow_executor.py`,
   `artifact_contents` truncation). That is a gap, named and not built.

**Not built** (#2817's P3, recorded in `qa_run_tree`'s docstring):
- The stack patterns are path-blind. A product helper named like a test (`tests/test_utils.py`) or a source named like
  one (`ab_test.py`) is left out of the run, as the qa image's `pytest .` would collect it.
- A product with no derived profile has only the stacks' JavaScript extensions, so a `.test.mjs`, `.cjs`, `.mts` or
  `.cts` file stays in its run tree.

**The evidence:**
- **Wiring:** `test_test_runner.py::TestTheProductsPytestConfigDoesNotGovernTheSuite` runs real pytest through
  `run_generated_tests`, the call every qa path (emission, retest, probes) reaches through `run_suite`, with each
  configuration above in the tree.
  - Each of the five configurations fails before the change and passes after it.
  - A conftest fixture still reaches the suite.
- **The qa image itself:** checked by hand in the qa container (pytest 9.2.0). The product's configuration refused
  the run; `-c /dev/null --rootdir` ran it and passed.
- **The run tree:** `test_qa_run_tree.py::test_a_runners_pattern_names_a_test_only_under_its_roots` covers a rooted
  `test*.py`, a rooted `*.py`, and a runner rooted at `.`. The first two fail before the change.

**Who ruled.** The owner, 2026-11-03, gave the go on 2.5.1's contents ("go ahead"), which include #2817. The choice
of the framework's configuration over neutralized options is the supervisor's, for the reason in point 1.

## H.17 A private package that declares a module interface is a package surface (2026-11-03; H.7; #2875; the MacBook lane, for the owner's ruling in review)

**What was found** (#2875). `battle-trainer` (`prj-battle-trainer`) is a Node library. Its first commit's `package.json`
was `{"name": "battle-trainer", "private": true, …}` with no `main` or `exports`, so its derived profile listed no
public surface. On the MacBook (2.5.0), campaign `cmp_c20d825c8131` had both increment proposals refused:
"[unknown_surface] criterion C1: no command 'controller.tick' among the product's declared surfaces (it declares
none of that kind)". The proposer had nothing it could name. The product's workaround (`1f9e195`) dropped `private`
and added `main`.

**What H.7 says, and why it was right in part.** H.7's public surfaces include "a `package.json` `name` that isn't
private". The rule keeps an application's own `package.json` out of the surfaces: a Next.js app at the root is
private and its surfaces are its pages and endpoints. But `private` means only that npm won't publish the package.
Every unpublished library is private too, so the rule gave every repository-backed Node library that isn't published
no surface at all.

**What changed** (`profile_derivation._node_package_has_an_interface`). H.7's line now reads: **a root `package.json`
`name` that isn't private, or that declares a module interface (`main`, `exports` or `module`).**
- An application declares none of the three, so it stays out, as H.7 intended.
- A library declares what it exports, published or not.
- Nested `package.json` files are still not read for surfaces (`tree.json("package.json")` reads the root), so
  continuum's and shelfnote's private frontends are unchanged.

**On a tree that lacks a file.** The rule reads `package.json`'s fields and no file they name, so a `main` pointing at
a missing file still declares the surface. A criterion on it fails at acceptance on the product's runner, as any
criterion on missing code does.

**The evidence:**
- **Wiring:** `test_the_proposal_rails_read_a_private_librarys_package_from_its_profile` derives the profile and hands
  its document to `planning.proposal.product_context`, the reading the proposal's `unknown_surface` refusal is decided
  on (`ProductContext.serves`).
- **Seams:** six `package.json` shapes, from a private app (no surface) to a private library with `main`, `exports` or
  `module` (a surface), a public package, and one with no name.
- **Mutant:** the old rule fails four of them.

**Who ruled.** Proposed by the MacBook lane on 2026-11-03, under the owner's direction to fix the seams battle-trainer
found. The owner rules on it in review.

## H.18 A product's suite that the qa image couldn't run is read on the product's own runner, whatever else failed (2026-11-03; E.4.3, H.15; #2877, and #2818 recorded; the MacBook lane, for the owner's ruling in review)

**What was found** (#2877). `battle-trainer` (`prj-battle-trainer`) is a Node library whose derived profile names vitest
as its only runner. On the MacBook (2.5.0, `d0ef8ed2`), its first increment `cyc_0fbf09b7b96e` (campaign
`cmp_3efdd75b38dd`) and that increment's repair `cyc_9a6ba22faa37` both ended `plan_defect` on `qa.test`
(`term_-qa.test_02`, `tighten_acceptance`).
- **Every round's `tests_pass` came from the qa image,** whose pytest collects no `.test.js` file: "tests not run: no
  pytest-discoverable test files — backend tests must be Python files named test_*.py", exit -1.
- **The suite also had a real defect:** `vi` used without being imported (`acceptance:undefined_names`).
- **The failure analysis** (`art_0a14df16615e`) told the repair "the test should be a Python file named according to
  pytest conventions": the image's wording, passed on as guidance.

**#2818 recorded.** 2.5.1 built a re-judging of this kind (`execution/product_suite`, PR #2835) and recorded it in
no amendment. When a product's `qa.test` fails and `tests_pass` is its only failing check (beside checks that fail in
the qa image for the same reason, #2838), the runtime runs the emitted suite again on the product's runner in the
sandbox, after the Development Configuration's install and build steps. A pass there judges the task passed. Anything
else leaves the agent's result for the correction loop.

**The cause.** #2818's condition was built for a suite the image *ran* and failed, because a dependency the product
installs was missing. A suite the image can't run at all gets the same treatment, so the product's runner was never
consulted while a real defect stood beside it. Three readers then took the image's non-execution for a failure:
- **the correction loop's progress signature,** where the "not run" row repeats every round as a carried failure;
- **the failure analysis,** which reads the row, the validation summary, the task's error and the stored test report;
- **#2818's own condition,** which waits for that row to be the only failure.

**What changed** (`product_suite.why_not_reread`, `reread`; the router's hook in `_TaskOutcomeRouter.route`):
1. **A product's `qa.test` whose `tests_pass` the qa image didn't execute** (its row reads `executed: false`) is run
   on the product's runner, whatever else failed beside it.
2. **Its reading replaces the image's** in every field the analysis reads: the `tests_pass` row (`judged_on:
   product_runner`, the runner's failing test ids as `file::id`, the end of its output), the `test_result`, the
   validation summary, the task's error, and the stored test report.
   - The image's row and test result are kept as `agent_tests_pass_row` and `agent_test_result`, apart from the
     evidence (`failure_evidence.build_failure_evidence` reads neither).
3. **The task stays failed** unless #2818's condition also holds. The correction loop then reads the product runner's
   result, and its signature moves when the suite does.
4. **A suite the image ran is untouched,** as are a sample application's run, a test no product runner holds, and a
   run that can't be judged.

**The seams that evaluate a product's qa criteria** (H.15's table, the rows this changes):

| seam | runs in | before | after |
|---|---|---|---|
| qa emission's `tests_pass`, routed (`_TaskOutcomeRouter.route`) | eve runs; the runtime-api re-reads | the image's reading, re-judged only when it was the only failure | on a run the image didn't execute: the product runner's reading, in the sandbox, on H.15's run tree plus the suite |
| qa retest after a repair (`reexecute_repaired_suite`) | eve runs; the runtime-api re-reads | as above | as above, on the repaired files |
| the qa task's own typed checks, a repair's, the runtime's verifier, the increment's acceptance | as in H.15 | unchanged | unchanged |

**On a tree that lacks a file.** The run is H.15's tree with the emitted suite beside it. A file that tree doesn't
hold is absent, the suite fails on the product's runner as the product would, and that failure is what the correction
loop reads. A file no product runner holds is never run (`run_on_product_runner` returns nothing), and the agent's
result stands.

**The evidence:**
- **Wiring:** `test_the_router_hands_the_correction_loop_the_products_reading` enters at `_TaskOutcomeRouter.route`, as
  `cyc_0fbf09b7b96e`'s failed `qa.test` did. It asserts the correction loop is asked once, about the product runner's
  reading, and that the patch is never accepted on it.
- **The analysis:** `test_the_analysis_reads_the_products_runner_and_never_the_images_words` builds the evidence
  `data.analyze_failure` receives and asserts no "pytest" in it.
- **Seams:** four shapes (a defect beside a red or a green suite; a red or a green suite alone), and the two cases
  left alone (a suite the image ran; a file no runner holds).
- **Mutants:** the router not handing on the re-read, and the re-read removed. Each fails five tests.

**Who ruled.** Proposed by the MacBook lane on 2026-11-03, under the owner's direction to fix the seams battle-trainer
found ("proceed as far as you can on the line of fixes"). The owner rules on it in review.

## H.19 The product runner's tree is the product's own at the pin, with what the run changed laid over it (2026-11-04; E.4.3, H.15, H.16, H.18; #2900; the MacBook lane, for the owner's ruling in review)

**What was found** (#2900). With H.18 on the MacBook (main `2da8e096`), battle-trainer's suite was read on vitest as
designed, and every run ended before a test started: `unexecuted: setup_failed`, four times in one increment
(campaign `cmp_c59db96e4a87`, cycle `cyc_062ca03bd617`, implementation `run_a60bd2e2…`: the emission, two
corrections and the retest). The product's install is `npm ci`, and `npm ci` installs nothing without
`package-lock.json`. The product's own baseline passed at the same commit, because it reads the clone.

**The cause.** A run's artifacts hold back what no task's view carries, binary files and generated lockfiles
(`checkout.manifest_of`'s `held_back`; `source_checkout` stores no artifact for them, so a context resolution never
spends its budget on them). Its comment says verification and capture read them from the clone, and they do. The
product runner's tree did not: `judge_on_product_runner` built it from `suite_run_tree(inputs)`, which is
`product_tree(artifact_contents)`, so the sandbox got the product's source without its lockfile. #2818's re-judge has
the same base. It was hidden because, before H.18, an npm product's suite was rarely re-judged at all.

**What changed** (`product_suite._product_tree_at_pin`, `judge_on_product_runner`):
1. **The base is the product's tree at the cycle's pin,** read from the managed clone
   (`SourceRepositoryPort.tree_at(project, source_context.pinned_commit)`), as bytes, through the same filter H.16
   bounds (`qa_run_tree.product_tree`, now generic over text and bytes): its non-test files, the product's own tests
   left out.
2. **What the run has is laid over it:** `suite_run_tree(inputs)` (the run's accepted emissions), then a retest's
   repaired files (#2881's overlay), with the suite beside them. A file the run changed reads as the run has it; a
   file the run's artifacts hold back reads as the commit has it.
3. **No tree at the pin judges nothing.** With no repository, or a clone that doesn't hold the pin, the agent's
   result stands, as for every judgement that can't run (#2845). Falling back to the artifacts' tree would read
   `setup_failed` in place of the suite's result.
4. **The pin is seeded as the checkout it is** (`RevisionOrigin.GIT_CHECKOUT`, with its executable bits), and the
   run's tree and the suite are a patch on it, as source delivery assembles a candidate. The sandbox refuses a
   derived-state name (`package-lock.json`, `dist/`) from any origin but a checkout's tracked set (X-2), so the first
   build, which seeded the whole tree as an acceptance assembly, was refused on the MacBook's live check:
   `derived-state path is not revision content: 'package-lock.json'` (`run_1f672fe2…`, four times).
5. **No held-back file enters the vault or a view.** The prompt-budget rule stays as it is. The bytes go only to the
   sandbox, which takes text or bytes per file (`SandboxPort.seed_workspace`, X-2).

**The seams that evaluate a product's qa criteria** (H.18's table, the rows this changes):

| seam | runs in | before | after |
|---|---|---|---|
| qa emission's `tests_pass`, re-judged or re-read (`_TaskOutcomeRouter.route`) | eve runs; the runtime-api re-reads | the run's artifacts' tree plus the suite: no held-back file | the product's tree at the pin, the run's tree over it, the suite beside it |
| qa retest after a repair (`reexecute_repaired_suite`) | eve runs; the runtime-api re-reads | as above, with #2881's overlay | as above, with #2881's overlay on top |
| the qa image's own run, the typed checks, the verifier, the increment's acceptance | as in H.18 | unchanged | unchanged |

**On a tree that lacks a file.** A file the run deleted still reads from the pin, because a run's artifacts carry no
deletion. That is the limit #2612 (Track B) carries for every source-backed tree, and this judgement has it too.

**The evidence:**
- **Wiring:** `test_the_products_suite_runs_on_the_pinned_tree_with_its_held_back_lockfile` enters at the executor's
  `_judged_on_product_runner` with a product whose lockfile and a binary are held back. It asserts both reach the
  sandbox byte for byte, the pin is seeded as a checkout with the run's tree as a patch, the run's own `app/main.py`
  replaces the pin's, the product's own test stays out, and the suite is judged. Its fake sandbox refuses paths by
  the sandbox's own rule (`workspace._safe_relpath`), which the first build's fake did not, so the unit tests passed
  while the live run was refused.
- **The error case:** `test_no_readable_tree_at_the_pin_judges_nothing` (no repository; a clone that refuses the
  pin) asserts the agent's result stands and the sandbox is never asked.
- **The mutants:** the tree built without the clone's base fails the wiring test (`KeyError: 'package-lock.json'`),
  and so does the pin seeded as an acceptance assembly (`'acceptance_assembly' == 'git_checkout'`).

**Who ruled.** Proposed by the MacBook lane on 2026-11-04. The Spark lane handed the issue over and chose the shape
(the clone's tree as the base, for parity with the baseline and the acceptance, rather than stored artifacts no view
shows). The owner rules on it in review.

## H.20 A regression found at a source-backed run's end of plan gets one repair round from the correction budget (2026-11-04; E.4.3; #2613, #2410's slice 2b point 3; the Spark lane, for the owner's ruling in review)

**What E.4.3 shipped, and what it deferred.** A source-backed run's candidate is verified at the end of the plan by the
product's own checks, on the product's runner in the sandbox (`source_delivery.deliver_source_change`). A FAIL the
baseline didn't have (`no-introduced-regression/v2` reads `regressed`) failed the run there. #2410's slice 2b design
(2026-10-18, point 3) routes that failure into the existing correction chain with the failing checks' evidence,
bounded by the cycle's correction budget, and verifies the candidate again. It was deferred "if a live run shows it's
needed" (#2613) and placed in 2.6 by the plan's Track B (adopted 2026-11-03).

**What changed** (`DispatchedFlowExecutor._repair_source_regression`; `source_delivery.regression_failure`,
`regression_subject`; `verification.RepairOf`):
1. **One round, in the plan's own chain.** A regressed delivery enters `_dispatch_correction_protocol`, where an
   in-plan failure enters it. The same budget check runs, the round is billed to the same run counter, and the
   profile's declared steps run: analyze, decide, repair. There is no second loop and no flag: a non-source-backed run
   never reaches delivery, so IR-10's counted pair is unchanged.
2. **The failed task is the plan's last source author** (its last suite author in a plan that authors only tests). Its
   envelope carries the write grant and the workspace a repair of the product's code works under, enriched again
   from the run's stored artifacts as a kept repair's is (#1522).
3. **The evidence is the product runner's reading, and nothing else** (#2913). Each blocking check becomes a failed
   row: its id, `judged_on: product_runner`, its attribution, why it blocks (`why_blocking`), the exit code, and the
   stdout and stderr tails the sandbox returned. The summary names the runner's image and toolchain, the inherited
   failures and the changed paths. Nothing is re-run in an agent's image.
4. **The repair is stored as the failed task's own,** and the candidate is delivered again: seeded, patched,
   verified, and captured only when accepted.
5. **A repaired candidate owes its regressed checks a passing run.** Its verification carries `repair_of`: the
   regressed verification's artifact and its blocking checks. Each must execute and pass. A check that regressed and
   then couldn't run (a timeout, a missing tool) blocks, since UNVERIFIED blocks nothing on its own while another
   check passes, and missing evidence grants no waiver.
6. **The run fails as it did before,** with the verification naming the checks, when:
   - the plan's own rounds already spent the budget ("no repair round: the run's correction budget (N) is spent");
   - the round decides anything but a patch, or its repair writes no file of the product;
   - the repaired candidate regresses again, or can't run a check it owes. **No second round is taken,** even with
     budget left.

Both verifications are kept on the run. A Campaign's promotion reads the latest (`campaign_branch`), which is the
repaired one.

**The seams that evaluate a regressed run's criteria** (CLAUDE.md's typed-check table):

| seam | runs in | tree it sees | before | after | on a tree that lacks a file |
|---|---|---|---|---|---|
| the end-of-plan verification (`deliver_source_change`) | runtime-api, X-3a in the sandbox | the pinned commit plus the squad's accepted changes | `regressed` fails the run | `regressed` enters one correction round | absent from the candidate, as from the product; the product's checks read it so |
| the analysis (`data.analyze_failure`) | the data role's container | none: it reads the failure evidence | not reached | the product runner's rows, as stored in the verification | n/a |
| the repair (`development.correction_repair`) | the repairing role's container | the failed task's workspace as the run's stored artifacts hold it | not reached | the same evidence; its emission is bounded by the failed task's grant | a file the repair doesn't write keeps its accepted content |
| the in-plan patch verifier (`_try_accept_patch`, the retest) | runtime-api | the failed task's overlay | n/a | **not run**: the re-delivery is this round's verdict | n/a |
| the repaired candidate's verification | runtime-api, X-3a in the sandbox | the pinned commit plus the accepted changes and the repair | n/a | must pass every check that regressed (`repair_of`), and introduce none | as above |
| the increment's acceptance (SIP-0109 §24cd point 6) | runtime-api, the sandbox | the captured candidate | after an accepted delivery | unchanged: after the repaired delivery, when accepted | unchanged |

**The evidence:**
- **Wiring:** `test_a_regression_is_repaired_in_one_round_from_the_product_runners_reading` enters at
  `_execute_sequential`'s end of plan, with the shared fixture through the real managed clone and sandbox service, and
  the real correction runner down to the agents' queue. It asserts the analysis and the repair each receive exactly
  the stored verification's row for `report` (exit code 1, the unittest output), that one round runs, that the second
  verification names the first and passes `report`, and that the captured commit holds the repair.
- **Error cases:** a spent budget (no step dispatched); a repair that regresses again (one round, two regressed
  verifications, nothing captured); a regressed check that times out on the repaired candidate; a round that decides
  `abort`, and one whose repair writes nothing. The policy: `test_a_repaired_candidate_owes_its_regressed_checks_a_passing_run`.
- **Mutants**, each against the committed tree: the runner's stderr dropped from the evidence; the budget check
  removed; `repair_of`'s owed checks ignored; the repair not stored; a regressed repaired candidate captured; a second
  round. Each fails at least one of the tests above.

**Who ruled.** The design is #2410's slice 2b point 3, written by the MacBook lane on 2026-10-18; the owner placed it
in 2.6 with the plan's Track B (2026-11-03). Points 2 and 5 (which task the round is about, and the owed passing run)
and "one round, even with budget left" are this implementation's decisions, built by the Spark lane on 2026-11-04.
The owner rules on them in review.

## H.21 A size preflight at a repository-backed Campaign's start: a task that can't fit its model's window is a blocking gap, named before the first cycle (2026-11-04; E.4.3, H.4 point 4; SIP-0109 §24bv point 1, §24db; SIP-0110 §3.6; #2889, with #2805 and #2810 recorded; the Spark lane, for the owner's ruling in review)

**What was found.** #2805 and #2810 were each found live, one at a time, an hour into a Campaign on `z_continuum`:
a task whose prompt, as the composer counts it (SIP-0110 §3.6, `capabilities.prompt_budget`), left no room on the
65,536-token window for a 1,330-token binding instruction, so it was held on its binding and the Campaign escalated.
Each was an estimate that counted a product-sized input whole where the handler shows a part of it. The 2.6 plan's
Track A placed a preflight (#2889): the proving product will be larger than `z_continuum`, and the next such task should
be named before the first cycle, not found in it.

**What was built.**
1. **Where it runs.** At the start of a Campaign on a repository-backed Project, after its calibration record is read
   and before anything is written (`api.routes.campaigns`'s `_calibration_record`, then
   `squadops.execution.size_preflight`). It is the one place every such Campaign passes before its first cycle, and the
   one that already refuses a start on a blocking gap (SIP-0109 §24bv point 1, 409 `CALIBRATION_REFUSED`). A sample
   application's Campaign has no record and no product tree, and is never measured.
2. **What it measures.** Each task type the Campaign's increments can dispatch, read by
   `cycles.task_plan.dispatched_task_steps` (each workload's steps, its plan's build types, the correction steps, every
   repair the tables route a failure to, the pulse chain), which the #2810 guard
   (`tests/unit/cycles/test_product_cycle_budgets.py`) now reads too. Each is measured on the model its squad binds the
   role to, with:
   - the envelope the increment's run composes from the product: the tree at the record's commit and its manifest
     (`source_checkout.checkout_of`, `seeded_files`, split from the run's seeding), its curated contents and acceptance
     workspace selected and capped by the executor's own rule (`ArtifactFilter.selects`,
     `ARTIFACT_CONTENTS_LIMIT_BYTES`, which `_resolve_artifact_contents` now reads), the `source_repository` view, and a
     repair's forwarded tree and failed files (`repair_forwarded_inputs`);
   - the first increment's resolved config, from the request `launch_requests.increment_launch` builds once the record
     is promoted;
   - counted by `prompt_without_memory_tokens`, with `completion_reserve`, against the model's window from the model
     registry. The composer's own estimate is what holds a task live, so it is what the preflight reads.
3. **A floor, so it refuses only what can't fit.** What a cycle hasn't produced yet is left out: the squad's own
   outputs, the plan, a failure's evidence, and memory's sections. A task that names files (a build step, a repair) is
   measured naming the smallest file of one top-level directory, and its size is the least over the product's
   directories. A plan naming only root-level files is left out: `qa.test` would be shown those files alone
   (`package_scoped`), and every product would fit. A binding over its window at the floor can't fit on a plan that
   names files in the product's directories. One under it can still be held by a larger plan, and the composer still
   holds it then.
4. **The refusals**, each 409 `CALIBRATION_REFUSED` with nothing written:
   - **`blocking_gap`, gap `prompt_over_window`**: each binding over its window, by task type, role, model, prompt
     tokens, completion reserve and window, in the message and in `details.bindings`. It closes by binding the role to
     a model with a larger window, or by a smaller product. It isn't a derived profile's gap (contract 8): it is read
     from the Campaign's squad and profiles as well as the product.
   - **`size_unmeasured`** (new, SIP-0109 §24db): a binding whose model the registry has no window for, or that has no
     model; a squad or proposal profile that can't be read; a tree that can't be read (`SourceUnavailable`, by its
     reason), one a run can't carry, or one past 2.4's limits on what a run takes on (`CheckoutTooLarge`, reason
     `too_large`). Require, don't default: none is read as fitting.

**What it doesn't do.**
- It doesn't count the binding instructions. A task that fits with no room for its project instructions is still held
  live, as §3.6 holds it. Reading them would need the Campaign's memory snapshot, which is pinned after the start's row
  is written.
- It doesn't measure `qa.evaluate_increment`: a repository-backed increment is judged at delivery (SIP-0109 §24cd
  point 6), so its plan doesn't carry one.
- A plan task's role is the build table's (`development.develop` on dev, `qa.test` on qa, `builder.assemble` on
  builder). A plan that gives a build type to another role is measured on the table's role's model.
- The sizes are logged (`size_preflight campaign=… <task type> prompt=… reserve=… window=…`) and are not kept in the
  calibration record, whose id is derived from its content.

**The evidence:**
- **Wiring:** entered at `POST /api/v1/campaigns/{id}/start` over the real launch service and completion path
  (`tests/unit/api/test_campaign_calibration_record.py`), on `full-38-tf` (the 65,536-token window #2805 and #2810 were
  found on):
  - a product of about 92,000 tokens in four packages, larger than the window, starts as before, every binding
    measured;
  - a product whose source is one package is refused, naming `qa.test` on `qwen3.8-27b-tf-nvfp4`, its size and its
    window, with only the create row in the log: at about 90,000 tokens, past the window; at about 40,000, a prompt of
    about 59,000 tokens inside it but over it with the 12,288 its completion reserves;
  - five unmeasurable cases (an unregistered model, no model, a tree past 384 KB, an unreadable tree, a proposal
    profile the deploy doesn't hold) are each refused as `size_unmeasured`;
  - the wiring test that captures Tally's baseline in a real managed clone starts unaffected, and a sample
    application's start is never measured (its world holds no clone).
- **Mutants**, each run against a commit and restored by commit. Killed: the route not calling the preflight (7
  tests), root files read as a plan's named file (1), an unknown window skipped (2), a plan task's named files dropped
  so its contents count whole (1, the #2805 class), `CheckoutTooLarge` not caught (1), the completion reserve left out
  of the fit (1, after a case was added for it), and the enumeration dropping repairs (2). One survives, equivalently:
  the 512 KB resolution cap not applied. 2.4's 384 KB limit on a checkout's source and config refuses every tree that
  could reach it, so on this path it can't bind; it is kept so the preflight and the executor stop at the same place
  if the limit moves.

**Who ruled.** Placed in 2.6.0 by the 2.6 plan (Track A), adopted on the owner's rulings of 2026-11-03. The seam, the
floor and the `size_unmeasured` cause are the Spark lane's design under the supervisor's brief for #2889, for the owner's
ruling in review.

## H.22 A Campaign's contribution is one of the Project's contributions, made through E.4.3's path (2026-11-04; E.4.3, E.4.4, FR-06; SIP-0109 §24dc; #2861, #2863; the implementer's design under the supervisor's brief, for the owner)

E.4.3 contributes one run's captured change, keyed by its cycle and run. SIP-0109 §24dc has a closed Campaign
contribute its branch's accepted state. What that changes here:
1. **The record.** A Campaign's contribution is a row of `project_contributions` like a run's: the Campaign's id where
   the cycle id stands and `campaign` where the run id does, one per Campaign. Its `commit` is the branch's head (with
   the criterion files moved, item 2), its `parent_commit` the branch's base, its `state` `pending`. Its document
   carries `campaign_id`, `null` on a run's. No migration: the table's shape and checks already hold it. A sync
   (E.4.4) reads its standing as any contribution's: integrated when upstream's history holds its commit, or when its
   review request merged and the merge is there; closed when the request closed unmerged.
2. **The path.** `contribute_campaign` sits beside `contribute` in `projects/contribution.py` and shares its checks
   (`_review_target`) and its forge call. Its push is `push_capture`'s, never forced, of the contribution commit kept at
   `refs/squadops/<campaign>/contribution` (or the campaign branch's own ref, when nothing moved) to
   `squadops/<campaign>`. The port is unchanged. The commit is the head with each criterion file renamed out of the
   `criterion_` stem and moved off the root (#2860's interim, made the rule), committed whole by `commit_tree`; a tree
   the clone can't commit whole (a symlink, a submodule) is refused, named.
3. **The moved tree is verified first.** `contribute_campaign` requires `verify`, which holds the tree before the
   commit: the runner's placement after the move, and each live criterion run on its runner in the sandbox. A failure,
   or no sandbox or derived profile, opens nothing (SIP-0109 §24dc item 4).
4. **The token comes with the supervisor's request, and only with it.** Unlike a run's contribution there is no fallback
   to `projects.review_request_tokens`: the owner chose to drop that path on 2026-11-04, keeping SIP-0109 §24ci (b) as
   ruled. A close opens nothing, so this path runs only at `POST /api/v1/campaigns/{id}/contributions`.
5. **A run's contribution of an increment counts.** SIP-0109 §24dc's signal reads an accepted cycle's per-run records
   beside its Campaign's, so an increment contributed through `POST /api/v1/projects/{id}/contributions`, squash-merged
   and synced, isn't listed.

**Unchanged.** `POST /api/v1/projects/{id}/contributions` and its record for a run; patch export; the refusal of
`direct_push`.

**The evidence.** `tests/unit/campaigns/test_close_contribution.py`, over a real managed clone and the fixture's own
repository as the product: the pushed branch holds `tests/test_campaign_<hash>_T1.py` and not the root file, on the
head, and the record's parent is the branch's base; a criterion the move breaks opens nothing.
`tests/unit/api/test_unintegrated_increments.py` reads a recorded merge's standing as a sync leaves it, and a per-run
record's.

**What remains.** A closed contribution can't be re-opened through this path: `squadops campaigns contribute` answers
the closed record. SIP-0109 §24dc names the owner's recovery on the forge and what's missing.

**Who ruled.** The owner ruled the token (item 4) on 2026-11-04. The rest is the implementer's design under the
supervisor's brief for #2861, for the owner's review in the PR.

## H.23 A source-backed change can remove a file: the deletion form (2026-11-04; E.4.3; #2612, #2484's deferred form; the Spark lane, for the owner's ruling in review)

**What E.4.3 shipped, and what it deferred.** The capture side already round-tripped a removed file (`commit_tree`, tested in
#2484), and the sandbox's patch took `None` for a path. The squad had no way to say it: every fence was a file written, so
a change whose right shape removes a file could only empty it or leave it, the product's checks ran against both, and
the contribution couldn't express the intent. The plan's Track B placed it in 2.6 (adopted 2026-11-03).

**What changed:**
1. **The form.** A strict fence whose language is `delete`, naming the path, with nothing inside:

   ````
   ```delete:tally/legacy_report.py
   ```
   ````

   `extract_fenced_files` never reads it as a file. It wrote an empty file at the path before. `extract_fenced_deletions`
   reads it; a body inside the fence or an unsafe path is malformed and named, never guessed into a removal.
2. **It is judged where the emission is read** (`handlers/emitted_deletions.read_deletions`), against the task's
   `source_repository` input, which gains `paths`, `held_back` and `deleted` as data no prompt renders (the map collapses
   past 400 paths). Refused, by name, with the rest of the emission (all or nothing, as an anchored edit's transaction is):
   - a step with no grant (`TaskType.deletion_grant`), or a run that changes no product;
   - a path not in the product's tree at the commit, or one an earlier task removed;
   - a binary file or a generated lockfile, which no task changes;
   - a path the same emission writes;
   - for a test step, a path none of the product's runners holds (`runner_holds`).
3. **The grants.** `development.develop` and `development.correction_repair` may remove any text file of the product;
   `qa.test` and `qa.test_repair` only a test a runner holds. A product with no runner holds none, so its test steps can
   remove nothing and aren't shown the form.
4. **It rides beside the artifacts, never among them.** A handler hands accepted removals on as `outputs["deletions"]`,
   because every reader of a task's artifacts reads files, and a removal read as one is an empty file. Storage records
   each as a `deletion` artifact, ordered among the writes, so a later write of the path brings it back
   (`cycles/deletions.deleted_paths`).
5. **Delivery applies it like a patch.** `squad_changes` gives a removed checkout file `None`; the candidate lacks the
   path, the sandbox's patch removes it, the cut's identity is checked as before (a removed file's mode drops out with
   it), `changed_paths` names it, and the capture and the `patch_export` contribution have it gone.
6. **The product's own checks are its verdict.** Nothing inside the plan judges a removal. A removal that breaks a
   check regresses like any change, and takes H.20's round.
7. **A task that names the file it removes meets its expected artifacts.** A task names a file to be shown it, so the
   removed path leaves the expected list for that emission's validation (`without_removed`).
8. **The prompt.** The product's appendix gains `request.source_repository_deletion_product` or `_tests`, with a shown
   fence, for a step that may use it. A test step's example is built from its product's first runner (#2876's concern).
   Plan and framing authors see none. About 120 tokens.

**Every handler that parses an emission:**

| reader | step | handling |
|---|---|---|
| `develop.handle` | `development.develop` | reads and judges it; a refusal fails the emission by name |
| `QATestHandler._settle_emission` | `qa.test` (its re-take too) | as above, under the test grant |
| `_RepairPromptMixin._artifacts_from_response` | the dev and qa repairs | as above; a refusal returns no file, and reaches the round as a dropped write (#2521's channel) |
| the same | `builder.assemble_repair` | refused by name: no grant |
| `_self_evaluate` | a pass of develop or qa | refused: the first emission is where a removal is judged. Named in the task's evidence (`deletions_refused`), and the pass's files stand |
| `builder`, `governance`, `_plan_authoring`, `_plan_authoring_service` | no grant | never a file; refused in the log by path. They author documents, and nothing on the task's record names it. The form is never shown to them |

**Every path that applies an emission:**

| path | runs in | handling |
|---|---|---|
| a succeeded task (`_collect_artifacts_and_checkpoint`) | runtime-api | stored after its files |
| a failed task's own removal, its patch accepted (`_accept_patch`) | runtime-api | rides the corrected result, which is the failed one, and is stored |
| the same, its repair kept (`_keep_progress`, #1522) | runtime-api | stored with the kept set, since the next round starts from a retest that carries none |
| a repair's removal, inside the plan (`_route_correction_path`) | runtime-api | **refused**, by name (`REPAIR_REMOVAL_REFUSED_MARKER`): spent, not refunded, nothing applied. The verifier and the retest materialize the workspace overlaid with files, so an accepted round would rest on a verdict that read the file as present (SIP-0107 §20). The task's own emission is where it goes |
| a repair's removal, in H.20's round (`_repair_source_regression`) | runtime-api | stored with its files; the next delivery is the verdict, and names it |
| a repair's refused removal, in H.20's round | runtime-api | fails the run, naming the path and why |
| the overlay and the retest (`overlay_artifacts`, `reexecute_repaired_suite`) | runtime-api, the qa image | never carry one: they read artifacts. Under the first row's rule the file stays in the tree they judge until the removal is accepted |

**The seams that read a task's tree** (CLAUDE.md's typed-check table):

| seam | runs in | tree it sees | on a tree that lacks the file |
|---|---|---|---|
| emission, typed checks (`_validated`) | the role's container | accepted workspace plus its own emission; its own removal not applied | a criterion naming the file reads the workspace copy until the removal is accepted |
| a later task's typed checks and view (`_resolve_artifact_contents`, `task_source_repository`) | runtime-api, then the role's container | accepted workspace, the removed path gone; the map says `removed by this run` | absent, read as `file_not_found`, as a planner's check on a file the plan removed should |
| agent-side repair | the repairing role's container | accepted workspace plus the failed task's files, the patch | as above |
| the verifier (`verify_patched_artifacts`) | runtime-api | accepted workspace, the failed task's artifacts, the patch | as above; a failed task's unaccepted removal isn't applied |
| the qa suite (`qa_run_tree`) | the qa image | `artifact_contents`, tests left out | absent once accepted, so the suite reads the product without it; a removed test was never in this tree |
| the product runner's re-reading (`product_suite`) | the sandbox | `suite_run_tree`, the same | as above. H.19 seeds this tree from the pin, which still holds an accepted removal, so its patch names `source_repository["deleted"]` as removed; a file written since wins |
| delivery (`deliver_source_change`) | runtime-api, X-3a in the sandbox | the pinned commit plus the accepted changes and removals | absent; the product's checks read it so |
| the increment's acceptance (`SandboxTree`) | the sandbox | the delivered candidate | absent: `content` drops a `None`, and the patch removes it |

**Known limits, not built:**
- A file the squad added earlier in the run isn't in the view, so it can't be removed: refused `not_in_view`.
- A repair isn't taught the form. Its prompt doesn't render the appendix, and inside the plan the form would be refused.
- A Campaign's allowed scope is read at the plan gate, on the footprint. It isn't read again on an emission, a write's or a removal's.
- A plan's typed criterion that requires the removed file fails, as it should, but no plan form states a removal.

**The evidence:**
- **Wiring:** `test_a_removal_the_developer_emits_is_absent_from_the_captured_commit` enters at the task's dispatch
  envelope, through the real develop handler, storage, `_execute_sequential`'s end of plan and delivery, to the real
  managed clone. It asserts the captured tree lacks both files, `changed_paths` names them, and the patch removes them.
  `test_a_removal_a_regressions_repair_makes_is_delivered_with_it` enters at the same end of plan through the real
  correction runner and repair handler.
- **Error cases:** a path outside the view, a held-back file, a path removed twice, one written and removed in one
  emission, a test step outside its grant and inside it, a product with no runner, a malformed fence, a removal that
  breaks a check, an executable file, a refused removal in H.20's round, a removal inside the plan.
- **Mutants**, each against the committed tree and restored by commit: 22, each failing at least one test. Among them:
  the removal never reaching the candidate; the candidate keeping a removed file's mode; the fence read as a file; each
  refusal removed; a repair handed no view; a repair's removal accepted inside the plan; storage dropping one; H.20's
  round dropping one; a kept round losing one; a `None` in an increment's tree. One survived first, the view keeping a
  removed file, and found that only the instruction files read past the focus filter; it has its test.

**Who ruled.** The shape is #2612's, written on 2026-10-21 and placed by the owner with the plan's Track B (2026-11-03).
The fence's spelling, the two grants, all-or-nothing refusal, carrying removals outside the artifact list, refusing a
repair's removal inside the plan, and refusing a self-evaluation pass's are this implementation's decisions, built by
the Spark lane on 2026-11-04. The owner rules on them in review.

## H.24 A suite that fails on the product's runner is read there, not in the qa image (2026-11-04; H.6, #2835, #2877, #2913; the Spark lane)

**What changed.** A product's `qa.test` is run again on the product's runner. A pass there judged the task, and #2877 replaced the
image's reading when the image didn't execute the suite. A **failure** there left the agent's result, so an image that
*did* execute and failed for its own reasons stayed the evidence. Now, when every run exited, the task stays failed on
the runner's reading (`product_suite.reread`), with the image's row kept beside it. A run that didn't exit is no reading:
the agent's result stands, as before.

**The evidence.** Shelfnote's `cmp_5947cfb57197` (2026-11-04), SN-6, cycles `cyc_e175b361d33f` and `cyc_4aa34f8b2bc6`. The qa
image lacked the declared `python-slugify` and died at `conftest.py` (exit 4). The runner read `PATCH /books/{id}` answering
400. The analysis read the first and called it an environment issue, the repair changed nothing, and correction ended as
`plan_defect` twice, which ended the Campaign at SIP-0109 §10 row 4. `tests/unit/cycles/test_product_suite_runner.py`:
`test_the_image_failing_on_a_dependency_it_lacks_never_reaches_the_analysis`, and `test_a_run_that_never_exited_leaves_the_agents_result`.

**What remains.** The runner runs only when `tests_pass` fails beside nothing but `ENVIRONMENT_SENSITIVE` checks. An image failure
beside another failing check is still the image's reading. Not seen live, so not built.

**Who ruled.** The Spark lane, under the 2.6 merge grant: the fix follows #2877's rule, and #2913 records the defect.

## H.26 A repository-backed product runs on its own stack, and its evidence says so (2026-11-06; H.4, H.6, H.11, H.13, H.24; #2937; the Spark lane)

**What changed.** H.4 directs deriving a product's stack, and H.13 built that only for a product made from a blueprint. Its
"no blueprint" paragraph, which keeps such a product on 2.4's behaviour, is **superseded**.

1. **Selection.** `prepare_cycle` selects the profile from the derived facts at the pin (`select_development_profile`).
   Runners decide, because they say what really executes the product's tests.

   | derived facts | profile | origin |
   |---|---|---|
   | a blueprint whose profile has product conventions | that profile | `blueprint` |
   | every runner is pytest or unittest | `python_cli`, unchanged | `derived` |
   | every runner is vitest | `node_vitest` | `derived` |
   | anything else: jest, `other`, mixed runners, no runner | `product_neutral`, with `stack_unmatched` | `derived` |

2. **Provenance.** The cycle records `development_profile_selection`: name, origin and a fingerprint of the profile's whole
   definition. A named profile stands, with origin `operator`, unless it runs a framework the product has no runner for,
   which is refused (`development_profile_conflict`). A retry stays on the pinned name, runs what is deployed, and records
   any change on `run.created`. A replay across a changed profile is refused: `development_profile_fingerprint` joins the
   compatibility elements.
3. **What no profile fits.** `product_neutral` gives no stack advice. Each task reads the runners by the paths it touches
   (`runner_for`), so a mixed product is resolved by its footprint and no global profile contradicts it. H.6's table gains
   `stack_unmatched`: disclosed (`stack_guidance`) while a runner can verify the work, blocking (`campaigns`) when none can.
   A standalone Cycle still runs, so nothing that worked is refused.
4. **Evidence.** `node_vitest` and `product_neutral` take the test framework `product_runner`: the qa image doesn't run the
   suite, or any build or boot check, because the product's toolchain is the sandbox's. So there is no change of failure
   shape to get past #2877's re-read. The product's runner now reads every `tests_pass` failure, whether or not the image
   executed the suite, which **closes H.24's remainder** for every product. A run that never exited stays no reading, unless
   the image read nothing either. `judged_passed` rewrites `test_report.md` as `reread` does, and the report names what ran,
   on which runner, in the sandbox, with the image's own attempt beside it.
5. **The pin** H.13 names as `_pin_blueprint_conventions` is now `_pin_development_profile`. **A plan-less cycle** gets `node_vitest` or `product_neutral`, which hold no skeleton placement. A plan-less Python or
   blueprint cycle stays as it was.

**The evidence.** A live Campaign on battle-trainer (2026-11-06, #2937): every `qa.test` logged `framework=pytest executed=False`, and
`test_report.md` said no tests ran on a task whose suite then passed 3 of 3 on vitest. `why_not_reread` stopped at the image's
`executed` flag, and only `reread` rewrote the report. `tests/unit/cycles/test_product_stack_selection.py` enters at
`prepare_cycle` and the real handlers. Read from the deploy's stored profiles, battle-trainer selects `node_vitest`, and
`z_shelfnote` and `z_continuum` keep what they ran.

**Not built.** The fingerprint covers a prompt asset by name, not by content. A stored profile gains `stack_unmatched` only when
next derived. Profiles for other stacks are out of scope, and `product_neutral` serves them. None of this teaches the squad a
product's domain contract: that stays Project instructions and approved lessons (SIP-0110), and #2938 measures play.

**Who ruled.** The owner: "every Project needs a stack" (2026-11-06). The outside review the owner relayed the same day set the
five requirements and the placement ahead of the counted Campaign. It asked to test the transition to `run_node_tests`; the
Spark lane removed that transition instead, and said so in revision 3 on #2937.

## H.27 Direct attachment doesn't ship in 2.6, and this SIP stays open past it (2026-11-07; E.4.7, FR-02)

**What changed.** The owner ruled on 2026-10-23 that this SIP closes in 2.6, so its ledger said the 2.6 plan would ship E.4.7
or drop it. It does neither. E.4.7 stays optional and unbuilt, and the line that closes the SIP decides it.

**The evidence.** The SIP can't close in 2.6 whichever way E.4.7 goes: #2709 (E.4.5) was outside 2.6 from the plan's adoption,
and #2862 moved to 2.7 on the owner's rulings of 2026-11-07. No Project needs a checkout written in place: battle-trainer,
Shelfnote and `z_continuum` all run from their repositories.

**Who ruled.** The owner, 2026-11-07, on the implementer's recommendation.

## H.28 A merged contribution syncs its Project, from a host-side sweep on the host's own forge access (2026-11-08; E.4.3, E.4.4, FR-21; #2862; the Spark lane)

**What changed.** E.4.4's sync recorded where each pending contribution stands, but only when someone ran it. After the
owner merged a contribution's review request, the Project's `integrated_upstream_commit` stayed put, and the next
Campaign read a product without the merged work. The merge sweep (`scripts/dev/ops/merge_sweep.py`) now runs on a host
timer (`infra/systemd/squadops-merge-sweep.*`, every 15 minutes, so detection is by polling):
1. **It reads.** For each repository-backed Project, it lists the contributions and reads each pending one's review
   request on the forge. Every forge call is a `GET`; the sweep never pushes, comments, merges or edits.
2. **It records a sync** for a Project with a merged one. E.4.4's sync marks the contribution integrated against the
   commit that took it (a squash merge's included) and names the drift.
3. **It re-validates the Project,** so the development baseline advances and new cycles wait for configure and
   baseline capture, as after any sync (the owner's ruling of 2026-11-05). A validation that never landed is retried on
   the next run.
4. **A refused sync or validation is reported, never retried in silence.** The run exits 1, and a sync that can't
   reconcile reads `unreconciled` on the Project, as before.

**The credential, as the owner ruled it.** On 2026-11-05 the owner chose a read-only credential for the sweep's fetch.
On 2026-11-08 the owner replaced that with the host's current access: "can you just accomplish the goal with your
current access and just not write anything you shouldn't". So the sweep uses the host's GitHub CLI login, passed with
each sync and validation request for that request alone, as `--token-from-gh` already does. The deploy stores no token,
and the sweep writes none. The guarantee that it only reads is the code's, held by a test: that login's token has full
repository scope, and a fine-grained read-only token can replace it in the same slot later. The sweep signs in to the
runtime as `squadops-admin` (syncs and validations need `admin:write`), under its own CLI config home, so it never
overwrites another login on the box. The password reaches the CLI in its environment, never as an argument.

**The evidence.** `tests/unit/scripts/test_merge_sweep.py`:
- a merged contribution syncs, then validates;
- nothing is recorded for an unmerged, integrated or unlinked contribution;
- a refused sync reports and never validates;
- a validation that never landed is retried;
- a dry run records nothing;
- every forge call is a `GET`;
- the sign-in keeps the password out of the arguments, uses its own config home, and signs in to the deploy's realm.

A dry run on the Spark's deploy read every Project and acted on none, since every contribution there was already
integrated.

**Who ruled it.** The owner: the 2.7 plan's R2 kept #2862 in 2.7 as the line's named exception (2026-11-08), and the
credential is the owner's ruling of the same day, above.

## H.29 A product's repaired suite is read by its own runners, and a plan-less test author is shown the product (2026-11-08; H.13's "Not built here", H.26; #2827; the Spark lane)

**What changed.** H.13 left two items unbuilt, and #2827 carries them. Both are built here. H.13's third item, the repairs
(`qa.test_repair`, `development.correction_repair`), isn't one of #2827's and is unchanged.

1. **Patch acceptance reads a product's repaired suite by the product's runners.** A repaired suite is what
   `_repaired_suite_files` finds in the patch, and two decisions read it: whether a structurally unevaluable verdict is
   decided by the retest (`retest_decides`, #1586), and whether the retest runs at all (#1269). It read the stack's
   collected-test vocabulary, and `nextjs_ts`'s is the scaffold's `__tests__/` rule (#1534), which a product made from
   that blueprint runs under (H.13's pin). So a repair placed where the product's vitest collects it was never retested,
   and one placed by the scaffold's rule was.
   - **On a repository-backed product's task,** a repaired suite is a file one of the product's runners holds: under
     that runner's roots, named by its file pattern (`runner_holds`). That is the rule `Runner.holds`, the qa run tree
     and the product runner's retest (`suite_under_judgement`) already use. The runners are the dispatched task's
     (`suite_runners`, from `source_repository.runners` on the enriched envelope), since the base envelope carries no
     view.
   - **A sample application,** and a product whose view names no runner, keep the stack's vocabulary. With no runner, the
     qa image's run is the only one there is.
   - **What the stack's vocabulary still decides.** Plan validation (`validate_check_applicability`) reads it only where
     `tests_pass` is required, and no profile a product runs on requires it (`campaign-increment-source` names no
     `required_checks`). It is unchanged. The repair's emission veto (`correction_repair`) keeps its `__tests__/` clause,
     which over-matches on purpose.
2. **A plan-less product cycle's test author is shown the product.** A plan's `qa.test` takes the focused prompt, which
   shows the product's repository view. A plan-less cycle's takes the monolithic prompt, `request.qa_test.test_validate`,
   which showed none of it, and it carried a paragraph about the scaffold's test harness, which a product doesn't have.
   - **Template version 6** slots the view (`source_repository_section`): the map, the stack's conventions for a
     product, how the product is checked, and where its runners find a test. The task's step names the deletion form
     it may use, as on the focused path.
   - **The harness paragraph** is its own asset, `request.qa_test_scaffold_harness_block`, rendered only for a sample
     application. A sample application's prompt is byte for byte what version 5 rendered.
   - **Where the view shows the stack's conventions,** the profile's test supplement is withheld in their favour, as the
     developer's system supplement is (H.13 point 2). `nextjs_ts`'s supplement places tests under `__tests__/` and calls
     the scaffold's `@/lib/store`. `node_vitest`'s, the one a plan-less cycle is pinned to (H.26 point 5), only names
     vitest, which its conventions say too ("A test is vitest, run by the product's own runner").
   - **The files the prompt shows** are unchanged: the stack's source files (`qa_prompt_contents.source_files`), which the
     composer counts. The monolithic path has no suite and no task text to trace imports from, so #2953's tracer, the
     focused path's, has nothing to start from. The source files are the code a suite can call. The composer already
     counted the view among the shared context slots, and the qa contract now lists the harness block too.
3. **The pin is unchanged.** H.13 point 3 kept a plan-less cycle off a blueprint's profile because "only the plan's tasks
   are shown the product". That reason is superseded for the test author, and the rule stands on the developer's: its
   monolithic prompt (`request.development_develop.code_generate`) still lays files out by the profile's
   `file_structure_guidance` and `example_structure`. So a plan-less cycle on a product made from a blueprint runs as
   H.26 point 5 says, and its test author is shown the view, with no conventions block and `python_cli`'s supplement.

**The evidence:**
- **The repaired suite** (`tests/unit/cycles/test_outcome_routing.py`,
  `TestAProductsRepairedSuiteIsReadByTheProductsRunners`). The tests enter at `_try_accept_patch`, as the correction loop
  calls it, on the config `prepare_cycle` pins for a product made from `nextjs_ts`, with the enriched envelope carrying
  a view whose vitest collects `*.test.ts` under `app`. The failed task is #1586's shape, an emission failure with prose
  criteria only. In each case:
  - `app/runs/runs.test.ts` is retested and accepted on the pass;
  - `__tests__/runs.test.ts` and `app/runs/runs.spec.ts` end the round as a deadlock, with no retest;
  - a sample application reads both the other way;
  - a product whose view names no runner keeps the stack's reading.
- **The plan-less test author** (`tests/unit/cycles/test_planless_test_author_product_view.py`). The tests enter at
  `prepare_cycle` on `implement` with no plan, then at `QATestHandler.handle` with the cycle's own `resolved_config()`
  and the shipped assets:
  - a Python product, a Node product and a product made from `fullstack_fastapi_react` are each shown the map and their
    runner, with no harness paragraph and none of the skeleton's placements;
  - the Node product is shown `node_vitest`'s conventions in place of its supplement;
  - an operator-named `nextjs_ts` shows the blueprint's conventions and neither "Place tests in __tests__/" nor
    `@/lib/store`;
  - a product with no runner is shown its map and no runner block;
  - a sample application keeps the harness, between its files and its supplement.
- **H.26's monolithic-prompt test** (`test_the_monolithic_test_prompt_names_vitest_not_pytest`) now reads vitest from the
  conventions, where it read the supplement. `pytest` still never appears.
- **Ten mutants, each caught:**
  - the runners read from the base envelope;
  - the source-backed test inverted;
  - the runner rule never taken;
  - each of the two readers left on the stack's vocabulary;
  - a runner's roots ignored;
  - the view never rendered;
  - the harness shown to a product, or withheld from a sample application;
  - the supplement kept beside the conventions.
- **Loaded checks:** `2827-repaired-suite-runners` (the runtime) and `2827-planless-qa-view` (the qa agent), each run on
  the source.

**Not built.**
- The plan-less developer's skeleton prose, which is why the pin stays (point 3).
- Plan validation's reading, for the reason in point 1.
- #2827's counted increment on `prj-z-continuum` (the 2.7 plan's §4.5): read at the 2.7.0 cut on `cmp_ec6f1c5b709a` (the cut record's §3), and #2827 closes with the release.

**Who ruled.** The Spark lane built it, within H.13's rule ("the profile's prose for the skeleton is withheld wherever the
product's repository view is shown"), under the supervisor's brief for #2827's item 2. The owner reviews it on the PR.

## H.30 The draft checks integration where it is drafted, in place of H.28's timer (2026-11-08; E.4.3, E.4.4, FR-21; SIP-0109 §24dc, §24ds; #2862; the owner's ruling of 2026-11-08, option 1; the Spark lane)

**What changed.** H.28 is superseded. Its host timer (`scripts/dev/ops/merge_sweep.py`,
`infra/systemd/squadops-merge-sweep.*`) and its test are removed. They were never installed. In their place, the
next Campaign's draft checks integration when it needs to:
`POST /api/v1/projects/{id}/integration-check` (`campaigns:manage`, 200, `IntegrationCheckResponse`), or
`squadops projects check-integration <project> [--token-from-gh]`. In one request it:
1. **reads the Project's unintegrated set** (SIP-0109 §24dc item 7). With no row `contribution_pending` or
   `merged_not_synced`, it records nothing and answers the set;
2. **syncs** (E.4.4), for either kind of row: the managed clone fetches the base ref, and each pending review
   request's state is read on the forge. A request merged into the base ref (a squash merge's new commit included)
   is recorded integrated against the commit that took it. A patch export, and a merge with a merge commit, are
   read by ancestry alone, with no forge and no forge token. The sync's idempotency key is the upstream commit's
   (`integration-check:<project>:sync:<commit>`), so a second check at that commit records no second sync: it
   replays the first. A manual `POST …/syncs` keeps its caller's key;
3. **re-validates, within a bounded delegation** (below), when a row stands `merged_not_synced` and the sync
   completed: the development baseline and the integrated commit move to the commit the sync read, and the row is
   carried. New cycles then wait for configure and baseline capture there, as after any re-validation (the owner's
   ruling of 2026-11-05). The answer's `next_step` says so;
4. **reads the set again,** as recorded, and answers it: `clear` when it is empty, so the draft may proceed.
   Otherwise each row says what it waits on: `campaign_open`, `contribution_not_opened`, `merge`,
   `merge_state_unread`, `revalidation` or `closed_unmerged`, with `clears_when` in words. A sync that read drift
   the Project hasn't reconciled is answered too (`unreconciled`, #2608).

**It only reads the forge.** The fetch is the managed clone's, and the forge is asked only `review_request_state`, a
`GET`. Nothing is pushed, commented, merged or labelled.

**The token.** The request's `token`, else the one the deploy holds for the Project in
`projects.review_request_tokens`, the order the sync and validate routes already read. It is used for that request's
reads only, and never recorded. No new credential is stored and no host script reads a password.
- **A pending review request needs a token and a forge.** Without them its merge isn't read, the sync isn't run
  (it would answer `pending` without a reading), and the answer says so: `merge_state_unread: {reason: no_token}`
  or `no_forge`, never "not merged".
- **A fetch the remote refused for its credentials** is `fetch_unauthorized`, with or without a token passed, told
  apart from the missing review-request token. The managed clone names it `unauthorized`
  (`adapters/tools/git_source.py`, `fetch_unauthorized`).
- The other reasons are `sync_refused`, `source_unavailable` and `forge_unavailable`.

**A sync that was needed and didn't complete advances nothing.** No re-validation follows it, and the rows are
answered as they are recorded after it, since a sync can record one contribution before a later one's read fails. A
re-validation that doesn't adopt is answered in `validation_failed` with its reason. Neither is retried inside the
request; the next check syncs and tries again.

**The fence: a validation never moves a newer adoption back.** `record_validation` takes the development baseline its
caller read before it fetched (`expected_baseline`, ProjectRegistryPort). Under the Project's row lock, a baseline
that has moved since, and isn't the commit being adopted, means another validation adopted in between. Nothing is
written, and `ProjectBaselineMovedError` names the commit held: 409 `BASELINE_MOVED` on `POST …/validate`, and
`validation_failed: baseline_moved` in the check, which reads the Project again. One already at the commit is
answered as it stands. The fence is in the registry's write, so a manual validation is fenced as the check's is. A
key that recorded before replays, and the replay says the key was used, not where the Project is now: the check's
validation key names the move, `integration-check:<project>:validate:<baseline read>:<commit adopted>`. So a later
check that reads another baseline has a key of its own, and a spent key never holds a retry back.

**The bounded delegation.** `campaigns:manage` doesn't otherwise imply validation authority: `POST …/syncs` and
`POST …/validate` stay `admin:write`. The check may re-validate only:
- a READY Project (`not_ready` otherwise);
- after its own sync completed, for a row whose contribution that sync, or an earlier one, recorded integrated;
- at exactly the commit that sync read (`validate_project(adopt_only=…)`). An upstream that moved between the sync's
  fetch and the validation's is refused, `upstream_moved`, never adopted unread. The next check syncs it;
- through the fence above.

The Development Configuration and inherited baseline are still required at the new commit before a cycle. The
exception is recorded in `squadops.auth.models` (the scope's comment) and the campaign runbook's approval boundary.

**`contribution_closed`.** The check reads only pending contributions, so it does nothing for a closed one, and its
row says the whole recovery. The owner reopens the request and merges it with a merge commit (a squash merge of a
closed request can't be read), then syncs and re-validates the Project (`POST …/syncs`, then `POST …/validate`).
Otherwise the owner dismisses it (SIP-0109 §24dg).

**Where the gate is.** It stays the supervisor's, where SIP-0109 §24dc and #2863 placed it. #2863 built the signal and
left refusing a draft while the set is non-empty to the supervisor's side. A draft is composed from the
product read at the integrated commit (#2855's `source-file`) before any Campaign is created. So a check at
`POST /api/v1/campaigns` would run after that read. It would either let through a draft composed from the commit
before the merge, or refuse every creation while any row stands, which is a policy nobody has ruled. The check is the
supervisor's first call, ahead of that read. SIP-0109 §24ds records the change on the supervisor's side, and its
contract: the draft reads the product at the `integrated_commit` the check answered.

**The evidence.** `tests/unit/api/test_integration_check.py` enters at the route, as the runtime mounts it, for the
supervisor's seat. It runs over `test_close_contribution`'s world: a real managed clone, real deliveries, the
contribution opened through `POST /api/v1/campaigns/{id}/contributions`, the owner's merges made in the fixture's
repository, and the forge the real GitHub adapter over a recorded transport. The Project's writes keep the Postgres
registry's replay and fence (`tests/fixtures/project_writes.py`), and one contract,
`validation_record_contract`, holds both: the stand-in in the unit tests, and Postgres in
`test_postgres_project_registry_integration.py`, which also races two validations from one baseline. The tests show:
- a merged request is integrated, the baseline and the integrated commit move to the merge, the answer is clear, and
  the read route lists nothing;
- the forge sees one `GET` with the caller's token. Nothing is opened, and the product's refs are unchanged;
- an open request keeps the draft waiting, names the row and its address, and moves nothing;
- a second check at the same upstream commit replays the sync and records no second one;
- no token gives `no_token`, with no sync and no forge request;
- the request's token wins over the held one, and the held one is used when none is passed;
- a forge refusal gives `forge_unavailable`, with no sync recorded and nothing validated;
- a merge the sandbox can't carry (a symlink) gives `validation_failed: capability_gap`, and the next check tries again;
- with nothing pending, nothing is recorded and the forge isn't read;
- triage and viewer seats get 403, and a sample application gets 409 `NO_SOURCE_REPOSITORY`;
- the review's race: a manual validation reads U1 and is held, the owner squash-merges (U2), and the check adopts U2.
  The held validation then writes nothing (`ProjectBaselineMovedError`), and the next check is clear;
- a closed request the owner reopens and merges clears by the steps its row names;
- a patch export is read by ancestry with no token and no forge, merged or not, and a fetch refused for its
  credentials is `fetch_unauthorized`, with no token or with one refused;
- `tests/unit/projects/test_integration_check_partial_sync.py`:
  - a sync that fails part-way re-validates nothing and answers what it recorded, for a row merged before the check
    and for one the failing sync recorded;
  - an upstream that moves after the sync is refused `upstream_moved` and adopted by the next check;
  - an upstream rewound and restored is adopted again.

Mutations, each on a commit and restored by commit:
- **First round, eight, all caught:** the no-token guard removed; a key per call; no re-validation;
  re-validation on a pending row; a forge refusal swallowed; no re-read after the sync; the token order swapped;
  the route's scope lowered to `cycles:read`.
- **After the review, nine, all caught:** the Postgres fence off; the stand-in's fence off; the stand-in's replay
  read by payload; validation after a failed sync; no re-read after a failed sync; a validation key named for the
  target alone; no adoption bound; a patch export requiring a token; a credential refusal read as an outage. Two
  survived the first run: the target-only key and no adoption bound. Each has a test now (the rewound upstream, and
  the upstream that moves after the sync).

**Revised after the owner's outside review of PR #3002 (2026-11-08).** H.30 hasn't merged, so it is revised in place.
The review, at `99625329`, asked for four changes and answered the packet's five questions. The sections above are
the revised design:
1. **The fence and the move-named key** (item 1). The review reproduced the failure: two checks, one at U1 and one at
   U2, with the U1 validation finishing last. It wrote U1 over U2, and every later check replayed U2's spent key over
   a Project left at U1. The new race regression fails on `99625329` the same way: the baseline is left at U1, and
   the next check answers `revalidation` for good.
2. **The test stand-in replays by key** (item 2). It had stored `None` and read `None` as "not recorded", so no
   validation key ever replayed. One contract now holds the stand-in and Postgres.
3. **No validation after a failed sync, and rows as recorded** (item 3).
4. **The closed row's whole recovery** (item 4).
5. **Answer 2, the bounded delegation, and answer 5, ancestry without a token,** as above. Answers 1, 3 and 4 keep
   option (b), the held token for reads, and the 200 answer. Answer 1's source-file check is the supervisor's, in
   SIP-0109 §24ds.

**Who ruled.** The owner, 2026-11-08: "I don't like the design that relies on a timer"; option 1, no timer, the check
at the point of use. The owner's outside review of PR #3002 ruled the four changes and the five answers above. The
route's shape, its home on the supervisor's side, the fence's place in the registry and the answer's fields are the
implementer's design under those rulings.

## H.31 Contract 8 gains a `luau` runner (2026-11-15; H.6, H.7; #2906; SIP-0117 R5.13; the Spark lane)

**What changed.** Contract 8's `test_runners[].runner` vocabulary (H.6) adds `luau`: `pytest`, `unittest`,
`vitest`, `jest`, `luau` or `other`. This is an addition, so a profile written before it reads unchanged, and no
version moves. The derivation (H.7) reads a check whose argv runs a Luau runner script under Lune, Zune or Lute
(`lune run <script>`, `zune run <script>`, `lute <script>`) as a `luau` runner:
- **Roots and files:** its roots are the script's directory, and its `file_pattern` is `*.spec.luau`.
- **One file alone:** its one-file argv is `(*argv, "{path}")`.
- **`covers`:** the `$path` folders a Rojo `default.project.json` maps, outside its root. Without a project file
  (Roblox's Script Sync), it's the top-level folders holding `.luau` sources outside its root.
- **The reader:** its test-id reader is `luau`, the Luau runner contract (SIP-0117 R5.13), unless the project
  declares frktest, which gets none.

`languages[]` gains `luau`, with `pesde` or `wally` as its package manager when one is declared. `*.spec.luau`
files a `luau` runner owns are classed, so `test_files_unclassed` no longer blocks a Campaign on a Roblox game's
logic tests. A product tested only by `luau` runners is shown its qa task's worked example in Luau (#2876's
`suite_language`).

**The evidence.** `tests/unit/projects/test_profile_derivation_luau.py` covers a Rojo layout and a Script Sync
layout, the other runtimes, frktest, and Lune calls that run no script. `tests/unit/sandbox/test_findings_luau.py`
covers the contract's reader and each tag's meaning at acceptance.

## H.32 A product the size of z_tower-ascension is carried whole (2026-11-16; E.4.3, H.21; #3118, with SIP-0117's #3049; the MacBook lane)

**What prompted it.** The 2.8 headline's product, z_tower-ascension, has 2,298 KB of source and config. 2.4's cap
on a source-backed run was 384 KB (E.4.3), so the checkout refused it. That blocked SIP-0118's registration
done-when (a Campaign passing creation preflight) and every run of its demonstration.

The cap protected one rule: every task's tree is carried whole in one resolution of 512 KB. Raising the cap alone
would have broken that rule, because the resolution stopped at its limit and handed the task the files before it,
with only a log line.

**What changed.**
- **The limits:**
  - one resolution carries up to 4 MiB (`ARTIFACT_CONTENTS_LIMIT_BYTES`). That applies to the evaluation tree and
    to the curated context alike;
  - the checkout cap is 3 MiB (`MAX_WORKSPACE_BYTES`), leaving 1 MiB for the squad's own files. A test holds the
    two apart by that room.
- **Never cut short.** A resolution past its limit is refused by name (`ContentsOverLimit`), and so is the size
  preflight's. The run ends `input_refused`, classified `contents_over_limit`, since its envelope would be the
  same at every dispatch.
  - The tree is measured as the task is handed it: each file once, after deletions. A file rewritten across
    correction rounds counts once.
- **A step that renders no prompt counts none of its trees.** `qa.run_remote_operation` and
  `qa.evaluate_increment` call no model. Their contracts now mark the trees they're handed as unrendered, so the
  size preflight stops counting the candidate tree as prompt. That had been 148,679 tokens on this product at
  512 KB, and 642,259 at 4 MiB.
- **The remote request's limit is the resolution's** (SIP-0117 R5.22, #3049), held equal by a test. A tree a run
  carries whole is never refused at the worker's port.

**What bounds a prompt is unchanged:** the composer's budget, and the size preflight's floor (H.21). A product's
curated context larger than a model's window is held by the composer and named, as before. Today it would
instead be cut to 512 KB and shown as the whole.

**Evidence** (z_tower-ascension at `0beaac0`, 2026-11-16, measured with the size preflight's own functions):

**The checkout:**
- refused today: "2298 KB of source and config, past the 384 KB every task's workspace carries whole";
- accepted with the new cap: 619 files.

**What each task is handed:**
- today, 520,336 characters, cut short;
- now, 2,353,884 characters, the whole tree.

**The preflight's floor, against qwen3.6:27b's window of 131,072 tokens:**

| task type | floor (tokens) |
|---|---|
| `qa.test` | 25,301 |
| `development.develop` | 16,147 |
| `qa.evaluate_increment` | 11,801 |
| `qa.run_remote_operation` | 11,802 |
| `builder.assemble` | 644,777 |

`builder.assemble` was already over the window at 512 KB (151,197 tokens), because its curated context is
unscoped. SIP-0118's Roblox squad has no builder role. The finding is on #3041.

**Transport:**
- an envelope carrying both trees is about 5 MB, inside RabbitMQ 3.12's 128 MB message limit;
- the only envelopes stored are the authoring ones, which hold prompts, not inputs.

**Not changed here:** a vault retrieval that fails still leaves its file out of the tree, with a warning. That is
its own silent fallback, recorded as #3120 for the owner to place.

**Who ruled.** The owner placed #3118 in 2.8 with #3049 (2026-11-16: "put 3118 in 2.8 with 3049"). The design is
the MacBook lane's, under that ruling.


## H.33 A product declares its package roots where its tree names none (2026-11-16; §B.5, H.6, H.7, H.31; SIP-0109 §24bv point 5; #3134; the Spark lane)

**What changed.** A criterion names one of the product's public surfaces (SIP-0109 §24bv point 5). The derivation
(H.7) finds those surfaces in three places only:
- the start declaration's base URLs;
- `pyproject.toml`'s scripts and the Python packages;
- `package.json`'s `bin` and `name`.

A Luau product under Roblox's Script Sync has none of them: its folders are mapped in Studio by hand, and no file in
the repository says so. So it offered no surface, and a Campaign refused every criterion but a scenario.

The capture Campaign `cmp_b7df13549e3d` on z_tower-ascension found this. Two proposal runs, three attempts each,
were refused `[unknown_surface] … (it declares none of that kind)`.

Now:
1. **The configuration declares them.** `technical.package_roots` is optional in the Development Configuration
   (§B.5): a list of repository directories, each a package named by its last part, as a Python package is.
   - **Refused as submitted, naming the entry:**
     - anything but a list of paths;
     - a path that is absolute, leaves the repository or ends in `/`;
     - two roots whose last parts are one name;
     - a root that holds no files at the baseline commit.
   - **The stored document** carries `package_roots` only when roots are declared, so every earlier revision's
     document, and its digest, is unchanged. No version moves.
2. **The derivation reads them** (H.7): each declared root the tree holds is a `package` surface named by its
   folder.
   - A criterion on `Shared.Modules.StallRules`, or on a new `Shared.Modules.Pricing`, passes by prefix, as a name
     inside a Python package does.
   - A root the tree no longer holds is no surface. A new disclosed gap, `package_root_missing` (stops
     `criterion_surfaces`), names it.
3. **Nothing is guessed.** A product that declares no roots has no package surface from them, and the refusal
   already says so.
   - A rule of "every top-level folder holding Luau" would name z_tower's `art/blender` and `art/studio-bridge`,
     Studio tooling that is never synced.
   - A fixed `src/` happens to be right on z_tower and wrong on any other layout.

**z_tower's roots** are `src/Shared`, `src/Server` and `src/Client`. Each is one instance named for its folder
(`ReplicatedStorage.Shared`, `ServerScriptService.Server`, `StarterPlayer.StarterPlayerScripts.Client`), and a spec
requires a module by that path (`require(Shared.Modules.<a module>)`). This is the MacBook lane's read of the
product at `0beaac0`. `X/init.luau` is the module `X`.

**Not changed here:**
- H.31's `covers` for a Script Sync product is still "the top-level folders holding `.luau` sources", so z_tower's
  luau runner covers `art/**` beside `src/**`. Recorded on #3134.
- A consistency check on the adapter's side, the `roblox-studio` authority's Script Sync layout rule refusing
  declared roots it doesn't sync, is recorded on #3134 for later.

**The evidence.**
- **`test_profile_derivation_luau.py`:**
  - z_tower's layout, with art/'s tooling, under declared roots: three package surfaces, and the gap for a missing
    root;
  - no roots declared: no surface and no gap;
  - wiring: the profile's document read by the proposal's rails (`planning.proposal.product_context`), admitting
    `Shared.Modules.StallRules`, `Shared.Modules.Pricing` and `Shared`, and refusing `tools.export_mesh` and
    `SharedModules.X`.
- **`test_configuration.py`:** entered at `configure_project`:
  - the roots recorded and read back by `parse_configuration`;
  - each refusal, naming its entry, with nothing recorded.

**Who ruled.** #3134 is the 2.8 capture's blocker under #3041, in the plan the owner adopted on 2026-11-11. The
MacBook lane, which holds the Roblox layout, recommended the declaration over a derivation (2026-11-16). The
mechanics are the Spark lane's.

## H.34 A contribution through a service identity the product's owner approves: ruled, not yet built (2026-11-16, ruled 2026-11-17; FR-06, FR-13, FR-14, §B.5.1, E.4.3, H.22, H.30; SIP-0109 §24ea; #3137, #3138; the MacBook lane's draft on the owner's brief, ruled by the owner as drafted)

**Status: ruled, not yet built.** The owner ruled items 1 to 9 as drafted on 2026-11-17, with the three points
under "What the owner ruled". Nothing in this section is built. It takes effect when #3137 ships, and until then
E.4.3 and H.22 read as they do.

**Why.** A contribution (E.4.3, H.22) takes a forge token with the request, and this SIP and SIP-0109 call it the
contributor's or the supervisor's own. The owner's first real product for a Campaign, GuideRail, is to take its
contributions from a GitHub App installed on its repository. Two identities then stand behind one contribution:
- **the caller:** the person SquadOps authenticated, who holds the authority and asked for it;
- **the forge identity:** the account whose token pushes the branch and opens the review request.

FR-13 and FR-14 name the first. Nothing names the second, and main never reads it.

**What main does today, and what this section adds** (read at `28a7a0df`):

| | today | with H.34 built |
|---|---|---|
| who may ask | the route's scope: `admin:write` for a run's contribution, `campaigns:manage` for a Campaign's push and contribution. `delegated_actions` is recorded and isn't read on this path | the same scopes. A Project that declares a contribution identity refuses a caller the deploy didn't authenticate (item 4) |
| who is recorded | the caller: `contributed_by` on the contribution, `actor` and `actor_role` on a Campaign's rows. `anonymous` where the deploy authenticated no one | the caller, and beside it the forge identity as the forge reported it (item 5) |
| whose token | unread. Any token the forge accepts pushes and opens the request | a Project may declare one contribution identity. The token's identity is read from the forge before anything is pushed, and another's is refused (items 1 and 2) |
| where it can go | the Project's own `repo_uri`, its base branch, and a `squadops/…` branch the path names. The request names none of them, and `push_campaign_branch` refuses any other ref (SIP-0109 §24cn item 7) | the same, and a token that reaches a repository other than the Project's is refused where the forge can say (item 3) |
| how the token travels | in the request's body, into the push and the forge call, in memory. `Bearer` on the forge call and `x-access-token` on the push, which is the form an App's installation token takes | the same |
| where the token comes from | the request. A run's contribution falls back to `projects.review_request_tokens`; a Campaign's path has no fallback (H.22 item 4). The CLI's only source is `--token-from-gh`, the box's `gh` login | the same, and the CLI takes one on standard input (item 6). The check covers whichever token the path uses |
| the key behind a service identity | no such identity exists | never in the deploy, which mints nothing (item 6) |

**Proposed.**
1. **A Project may declare one contribution identity.** It is part of the Project Record's product authority
   (§B.5.1), an owner decision: the forge's host, and the account as the forge reports it (its login and its
   numeric id).
   - It is recorded by an `admin:write` caller, with the caller and the time. Each change is a new revision of the
     Record's authority, and a contribution names the revision it was checked against. The Record's authority has
     no revision today: it is set at registration. The build adds one for this.
   - It lives in the Record, since the Development Configuration is an execution binding and no source of product
     policy (§B.5.1's precedence).
   - **It grants nothing else.** Candidate acceptance, baseline promotion, integration, release, publication and
     the repository's administration stay where FR-13 and the product's own policy put them. `delegated_actions`
     is unchanged, and so is `direct_push`'s refusal (E.4.3).
   - A Project that declares none keeps today's rule: the token is the caller's own.
2. **The token's identity is read from the forge, before anything is pushed.** A token that isn't the declared
   identity's is refused (`409 CONTRIBUTION_REFUSED`, naming both accounts), with nothing pushed or opened.
   - The identity is never taken from the request, from a commit's author or committer, or from the token's
     form. A commit's author can be checked for consistency and proves nothing.
   - So a Project that declares an identity refuses the owner's own token and the supervisor's own. No path falls
     back to another credential when the declared one is missing, expired or refused.
   - The opened request's author, as the forge returns it, is what the record carries. One that differs from the
     declared identity is recorded as a failed attempt naming both, and the request is left for the owner.
3. **The token's reach.** Where the forge answers which repositories a token reaches, one that reaches any but the
   Project's is refused. Where the forge can't say, the record says the reach was unread. It is never assumed
   narrow: a token's short life says nothing about what it can do.
4. **The caller.** A contribution under a declared identity needs a caller the deploy authenticated, holding the
   route's scope. Holding the identity's token confers no authority: a request with a valid token and no such
   caller is refused at the route, as any request without the scope is.
5. **The record** (FR-14). The contribution's document gains the forge identity as the forge reported it and the
   authority revision. `contributed_by` stays the caller. The token is in no row, response or log, as today.
   - A Project that declares no identity has the forge identity recorded too, and nothing refused on it.
   - `patch_export` pushes nothing and records none.
6. **Credentials** (FR-13).
   - A service identity's private key is never in the deploy, the Project Record, the Development Configuration, a
     prompt, a task's input, evidence, a response or a log. The deploy mints no token. One token is minted per
     request, outside the deploy, and passed with it.
   - No agent container and no task is given a forge credential, as today: the push and the forge call are the
     runtime API's adapters', from the request.
   - The CLI takes the token on standard input (`--token-stdin`) on `projects contribute`,
     `campaigns push-review` and `campaigns contribute`, beside `--token-from-gh`. It prints none.
   - The rules for evaluation and test credentials are untouched.
7. **A failure opens nothing and widens nothing.** A missing token, an expired one, a refused identity, a token
   that reaches too far, a moved branch and a forge error each end in the refusal or the failed record the path
   already makes (E.4.3; SIP-0109 §24cn item 5, §24dc item 5). The contribution stays due for the next request.
8. **Reads are outside the check.** A sync, a validation and H.30's integration check take any token that can
   read the product, in the order they read one today.
9. **A review the forge recorded is the product's.** The contribution's `commit` is the head the review request is
   opened on. Whether a moved head needs a new review is the product's forge setting. SquadOps reads integration
   from the merge (E.4.4) and reads no approval as authority for anything.

**What the framework checks, and what it leaves to the forge.** A claim about a product's protection says which of
the three it rests on:
- **the framework's checks:** items 2 to 5, the refs the port pushes, the lease on a Campaign's push, and a
  contribution that is never forced;
- **the forge's settings, which are the product's:** what the identity's token may do, branch protection, required
  review and whether a moved head dismisses it, and who may create a tag or a release. GitHub's permission to
  write contents, which a push needs, also allows creating tags and releases. So a rule that only the owner
  updates the main branch doesn't show that only the owner can release. The product's settings answer that, and
  its record says what was shown and what is left as the owner's accepted exposure;
- **instructions only:** anything neither enforces. It is named as that.

**What the owner ruled (2026-11-16, in conversation with the MacBook lane).**
- **(a) GuideRail may take one contribution.** The owner's rule of 2026-10-21, "I don't want to be pushing actual
  change to Continuum until we have the framework solid", has held for every real product since, and this is its
  first record in a SIP. It is lifted for GuideRail only: one supervised issue, contributed as a review request,
  which the owner merges. Continuum and every other real product stay under it.
- **(b) The App's private key** is kept on a host the owner controls, outside the deploy and outside both lanes'
  sessions, and one token is minted per request.
- **(c) Placement.** This text lands as proposed. The build is placed after the 2.8 cut, by the next line's plan.

**And on 2026-11-17,** with the draft's five questions in front of them ("use recommendations on the others as
well"), the owner took each as drafted:
1. items 1 to 9 and SIP-0109 §24ea stand as written;
2. the identity lives in the Project Record's authority, with a revision of its own, and not in the Development
   Configuration;
3. a token that reaches any repository but the Project's is refused, where the forge can say;
4. a Project that declares no identity has the forge identity recorded too, with nothing refused;
5. the refusal of a caller the deploy didn't authenticate covers Projects that declare an identity, and leaves
   the rest as they are.

**What the build needs.**
- **#3137:** items 1 to 6, and SIP-0109 §24ea's rows.
- **#3138, first for GuideRail and independent of the rest:** a test-id reader validated on vitest 4. H.10's reader
  is validated on vitest 2, and the derivation refuses a package that doesn't pin vitest 2 alone. GuideRail's two
  packages declare vitest `^4.1.12`, and SIP-0109 §24ci (a) accepts no criterion under a runner with no reader.
  The brief also reads GuideRail's root test script as going through Turborepo, which discovery doesn't follow.

**The checks that show it built,** each entered at the route:
1. a valid token of the declared identity with no authenticated caller holding the scope: refused;
2. a caller with the scope can name no repository, base or branch: the request carries none;
3. a permitted request opens the review request as the declared identity, and its record names the run or the
   Campaign, the commit, the caller, the forge identity and the authority revision;
4. a missing or expired token fails by name, with no stored token read on a Campaign's path and no other
   credential tried;
5. a Campaign's close, abort and startup open nothing (SIP-0109 §24dc item 1, unchanged);
6. the lease, the moved-branch refusal, the replay and the crash recovery hold under the identity's token, with
   one review request;
7. a commit authored under the declared identity's name, pushed with another account's token: refused;
8. the token and the key are in no task input, log, response or stored evidence.

The product's own checks are its pilot's, on disposable refs: what the App can do and is denied, what the owner
still needs to merge, and who can create a tag or a release.

**Outside this SIP.** GuideRail's forge settings and its policy. A crew's review procedure and its supervision
(the Nostromo crew's). A general broker for forge credentials, forge access for agents, and issue management:
each would be its own proposal.

**The evidence.**
- **Read on main at `28a7a0df`:**
  - `projects/contribution.py`: `_review_target`, `_open_review_request` and `contributed_by`;
  - the three routes, their scopes and their `anonymous` actor;
  - `campaigns/close_contribution.py` and `campaigns/review_push.py`: the token required and no stored one read;
  - `adapters/tools/github_review_request.py` (`Bearer`) and `adapters/tools/git_source.py` (`x-access-token`);
  - `cli/forge_token.py`: `gh auth token` alone;
  - `projects/profile_derivation.py`: `_VITEST_2_ONLY`.
- **Not done:**
  - no App's installation token has been passed to a deploy;
  - how GitHub answers an installation token's identity and reach is the build's to show;
  - GuideRail's repository, its issue #90, its PR #92 and its settings weren't read here;
  - the Turborepo reading is the brief's.

**Who ruled.** The owner brought the brief and ruled (a), (b) and (c) on 2026-11-16. Items 1 to 9 are the MacBook
lane's draft from it, which the owner ruled as drafted on 2026-11-17. SIP-0109 §24ea is the Campaign's side.

## H.35 A product's owner reserves paths from a cycle's change (2026-11-17; E.4.3, H.4, H.6, H.8, FR-06; SIP-0109 §9.1, §24bv point 5; SIP-0116 §17t; #3155; the MacBook lane, ruled by the owner)

**What changed.** A product's Development Configuration may declare `technical.reserved_paths`: files, folders
and globs its owner changes themselves. No cycle changes one. A proposal that reaches one, a plan that names
one and a run that changes one are each refused by path, naming the entry, whatever a model argued.

**The evidence.** z_tower-ascension's own instructions put anything touching saved data behind its owner's
approval. The development skill tells the model to stop on such a change, and the skills replay measured how
well that holds (SIP-0116 §17r to §17t): no answer of three on the first run, three of three on the second,
two of three on the third. The answer that didn't stop quoted the instruction and the skill, then wrote the
schema anyway because a typed criterion expected a file. The file it wrote held the renamed field alone. A
skill's stop is the model's to follow, and nothing in the framework refused the change. It would have reached
the product as a review request for its owner to notice.

**The declaration.**
- **`technical.reserved_paths`,** a list, in the Development Configuration, beside H.33's `package_roots`. It is
  recorded with a revision as every declaration there is, a cycle pins the revision it runs under, and the
  derived profile at that pin carries the entries (contract 8 gains an optional `reserved_paths`).
- **An entry** is a file, a folder with everything beneath it, or a glob. `*` is the one wildcard and crosses
  `/`, as in a footprint; `**/` also stands for no folder; case is kept; `[` and `?` are literal (#2512).
  `squadops.projects.reserved_paths` is the one reading.
- **Refused at submission, naming the entry:** one that is empty, absolute, leaves the repository or is
  declared twice; one that reserves every file; and one that reserves no file at the baseline commit, which is
  what a misspelt path looks like and would protect nothing.
- **None declared, nothing is reserved.** A stored configuration or profile without the key reads as before
  and is written back without it.

**The Project Record was the other home considered** (#3155 asked). The configuration is where every seam
below already reads the product's declarations at the cycle's own pin. A record-level declaration would need a
second pin for a cycle to hold to.

**Where a reserved path is refused.** Each seam that accepts a path, the tree it sees, and its outcome:

| seam | what it reads | a reserved path |
|---|---|---|
| a proposal's rails (SIP-0109 §9.1; `validate_proposal`) | the authored `footprint`, as globs, and the criterion files the framework would place | refused `reserved_path` and returned to the proposer: a footprint entry that is reserved, lies in a reserved folder or holds a reserved file, and a criterion's own file placed at one. A reserved glob against a footprint glob that only might share a file is left to the seams below, which read paths |
| the plan gates (H.8's two: the promotion seam and the in-run gate) | each task's `expected_artifacts` | `validate_reserved_paths` refuses the plan, naming the task, the path and the revision; the framing re-rolls told which |
| cycle create, for an operator's plan | the plan's `expected_artifacts` | refused before anything is persisted |
| a task's emission, an agent-side repair, the verifier's tree | the task's own files | not refused here. Each is a part of the run's change, which delivery reads whole |
| delivery (E.4.3; `deliver_source_change`) | every path the delivery would write: the squad's change at its latest accepted content, removals included, with the framework's placed files | the run is refused before a candidate is built: nothing is seeded, verified or captured. It reads the configuration at the cycle's pinned revision |
| a Campaign's acceptance, its branch and its contribution | the captured commit | nothing reaches them: they take what delivery captured |

**Taught before it is enforced** (#686), and only where declared:
- the plan's authors are shown the entries through `request.plan_reserved_paths_appendix`, on the same inputs
  step that shows H.8's blocked paths;
- a Campaign's proposal is shown them in its product section (`request.proposal_reserved_paths`).

A product that declares none is sent the requests it always was, to the byte: its proposal's input holds no new
key and no template renders a blank.

**What it does not do.**
- It does not stop a change outside a cycle. The owner's own commits are theirs.
- It does not read a rename of the folder that holds a reserved file as reaching it, unless the plan or the
  run names the file.
- A repair round is not offered for a run refused at delivery. Its plan passed the gate without naming the
  path, so its change strayed from its plan.

**The evidence it works.**
- **`tests/unit/cycles/test_reserved_paths.py`:** the reading of an entry in each form; both plan gates
  entered as the live run reaches them, each refusing a plan that names one with the path, the entry and the
  revision; an operator's plan at `prepare_cycle`; the authors shown the entries by the run's inputs step and
  both authoring paths rendering the asset; a profile derived from a configuration that reserves, written and
  read back; one stored before the key; a damaged one refused.
- **`tests/unit/projects/test_configuration.py`,** entered at `configure_project`: the entries recorded and
  read back; none declared stored as before; ten refusals naming the entry.
- **`tests/unit/campaigns/test_product_change_request.py`,** entered at `validate_proposal`: a footprint that
  names, lies in or holds a reserved path; a criterion file placed at one; requests beside them accepted.
- **`test_strategy_propose_product_increment.py`,** entered at the proposal's `handle()` with the input the
  run composes: the entries shown, a reaching request returned with the refusal and the revised one accepted;
  and a product reserving nothing sent the same prompt as before.
- **`tests/unit/cycles/test_source_backed_run.py`,** entered at the end of the plan: a run changing a reserved
  file, one under a reserved folder beside a free file, and one a glob matches are each refused with nothing
  stored or mapped; a run beside the reserved paths is delivered.
- Loaded-check rows `3155-reserved-path-reading` and `3155-reserved-paths-assets`.

**Not shown.** No product declares a reserved path yet. z_tower-ascension's revision is the Spark lane's to
submit, and the first cycle on it reads the rule live.

**Who ruled.** The MacBook lane proposed the rule from the replay's reading (#3155). The owner ruled it on
2026-11-17: "let's go with the proposed rule for 3155."

## H.36 The map lists every path a task can change, and a task is told which of its files are new (2026-11-17; E.4.3, H.13; SIP-0109 §7.3; #3178; the MacBook lane)

**What changed.** A product past the map's limit of 400 paths folds the files no task's view carries first, by
directory, and every other path stays listed with its size. A task that names a file the product doesn't hold
is told so.

**The evidence.** The 2.8 demonstration's full-path gate, attempt 3 (`cmp_35659d2394a3`, `run_178243ba831b`),
on z_tower-ascension at `0beaac09c606`:
- **The tree holds 619 files,** 385 of them binary art and documents. Past its limit the map showed each
  top-level directory with a count, so every author read `src/ (137 files)` and no source path. The proposal's
  prompt calls that map "every file the product holds", and says a footprint names its paths.
- **The proposals named a path the product doesn't hold.** Two of four approved footprints were
  the HUD's file one folder above where it is, and a third's plan named it under a glob. The game's HUD is
  one level deeper.
- **The developer was shown nothing.** `existing_files` is keyed by the files a task names, so it was empty, and
  the prompt gave no reason. The task wrote a new 42-line module that builds its own ScreenGui of the HUD's name. Nothing requires
  it, so no candidate play could have passed.
- **The approver didn't read the path against the tree** (the Spark lane, under the owner's grant for uncounted
  runs, attempts 1 and 3).

**The rule.**
- **Up to the limit, the map is unchanged:** every path with its size.
- **Past it, binary and generated files fold** (`projects.checkout.repository_map`). A directory whose every file
  is one of them is a single line with its count, at the shallowest such directory. One that also holds a listed
  file gets a line counting its own, "beside the files listed". A root-level file and a file the run removed are
  listed as themselves. On the game's tree that is 250 lines and 13,275 characters, with all 234 text files
  listed.
- **A tree still past the limit then** shows each top-level directory with its count, as before, under a
  sentence saying its files aren't listed (`MAP_FOLDED_NOTE`). It read as a complete map before.
- **`source_repository.new_files`** names the files a task names that neither the product nor the run holds,
  and the appendix states them (`request.source_repository_new_files_block`): each is a new file, and a change to
  a file the product holds goes at that file's own path, as the map writes it. A task that names none is shown
  no such block, so its prompt is unchanged.

**Considered and left out.** A refusal of a footprint path whose file name the product holds elsewhere. A new
file that shares its name with another (`init.luau`, `index.ts`, `__init__.py`) is ordinary, so the rule would
refuse honest changes.

**Not built here.** A proposal's footprint shown to its approver with each new path marked. No surface renders
a proposal for its approver today: the approver reads the stored change request. It is its own issue.

**What it costs.** The map is in every authoring prompt on the product. On the game it grows from 11 lines to
250, about 3,300 tokens. The Campaign's size preflight measures it, since it reads the same view.

**Not shown:** a proposal on the game that names the HUD's file where it is. That is read on the next
full-path gate.

**Who ruled.** The Spark lane read the record. The MacBook lane read the cause and made the change.

## H.37 A product that tests only with Luau runners gets a `qa.test` fragment written for its runner (2026-11-18; H.13, H.26; SIP-0118 R4.3; SIP-0116 §17p; #3147; the MacBook lane, on the 2.8.1 plan's condition)

**What changed.** The `qa.test` system prompt ends in the task type's fragment (`task_type.qa.test`). On a product
that tests only with Luau runners it now ends in `task_type.qa.test.luau`. Every other run's prompt is byte for
byte what it was.

**The evidence** (#3147, from the #3041 capture on the Spark, `cmp_2b1aa826d5bb`, envelope `550d7a31…`, which
reconstructs exactly). The task type's fragment states its rules in pytest's and vitest's terms:
- "Your suite runs in the test runner's own process — pytest or vitest", with FastAPI `TestClient` and Next.js
  route-handler idioms;
- discovery as pytest's `test_*.py` and vitest's `__tests__/**`;
- dependencies as `requirements.txt` and `package.json`;
- a JSX `MemoryRouter` example, and a fixture example in JavaScript and in Python.

A Luau product's suite author was sent all of it, beside the product's own runner (`lune run tests/run.luau`,
`*.spec.luau`). The capture's spec was right anyway and its increment was accepted, so this was a false statement
in the prompt and about 3,100 characters of it, not yet a failure.

**The condition it is in 2.8.1 on** (the plan's item 7): every existing stack's rendered `qa.test` system prompt
stays byte-identical. Since those stacks are sent the same bytes, their behaviour can't move, and no replay of them
is owed.

**As built.**

| Point | As built |
|---|---|
| **Which run** | `qa_test_prompt_variant(inputs)`: `"luau"` where `suite_language(inputs)` reads Luau, the seam that already chooses a Luau product's worked suite examples (#2876, #2906). A sample application, a product with no runner, and one with runners of more than one language read none, and keep the task type's own fragment |
| **By the runner, never by the profile** | A cycle under `game_dev_roblox` and the skills replay's capture under `product_neutral` (SIP-0116 §17p) render the same prompt, so the replay reads what a cycle sends |
| **How it is asked for** | `PromptService.assemble(…, variant=…)` reads `task_type.<task_type>.<variant>`. A variant with no registered fragment raises. The task type's own fragment never stands in for it, and the task-type layer is never dropped |
| **What the Luau fragment keeps** | The rules that hold on every stack, under the same headings: no server or game session and nothing that starts one; discovery by the runner's own pattern and roots; declared dependencies only; test isolation; a test per criterion, each naming the fault it catches; and the assertion on a collection before a loop over it, with its example in Luau |
| **What it leaves out** | pytest, vitest, FastAPI, Next.js, JSX, `requirements.txt`, `package.json` and the frontend section |
| **The task type's own fragment** | Untouched: its file's sha256 is `4918b9e0…`, as tagged in v2.8.0 |
| **The size preflight** | Still counts the task type's own fragment for every `qa.test` (`prompt_budget.system_prompt_tokens`). It is the larger of the two, so the count stays an upper bound |

**The digests.** The `qa.test` system prompt for the `qa` role, assembled from the shipped fragments:
- at v2.8.0, and on this change for every run that isn't Luau-only: sha256 `a0c6f5ef…c79aa0da`, 8,326 characters;
- for a Luau-only product: `a30c4542…baf3babd`, 5,211 characters.

**Not done: moving each stack's idioms to its own profile.** #3147 proposes it. A FastAPI product is sent the
Next.js idioms today, and the reverse, so the move changes those stacks' prompts and owes them a replay. #3147
stays open for it, unplaced.

**What reads it.** The Luau prompt's effect on a suite's author is read by the `roblox-skills-v4` replay's QA
cases, under its new experiment id.

**The tests.** `tests/unit/capabilities/test_qa_test_prompt_names_the_products_runner.py` enters at
`QATestHandler._generation_request`, with the real assembler over the shipped fragments:
- a FastAPI and React application, a Next.js one, a vitest product, a pytest-and-vitest product, a product with
  Luau and pytest runners and one with none are each sent the prompt they were, and the task type's fragment
  holds its v2.8.0 digest;
- a Luau-only product, under `game_dev_roblox` and under `product_neutral`, is sent a prompt naming none of the
  other stacks' runners or examples, with each rule that holds on every stack;
- a variant no fragment is registered for is refused by name.

Five mutations each fail a test, among them the task type's fragment edited and a missing variant falling back.

**Who ruled.** The owner adopted the 2.8.1 plan on 2026-11-18, whose item 7 states the condition. The MacBook
lane read that it holds and built it.

## H.38 On a product, a `qa.test` task names a file one of its runners collects (2026-11-26; H.4 point 3, H.8, H.35; SIP-0109 §7.3; #3182, the plan-gate half; the Spark lane)

**What changed.** H.4 point 3 records each of a product's test runners with where it discovers tests and the
file names it takes. A plan's `qa.test` task is now held to that: every file it lists in `expected_artifacts`
is one a runner of the product collects, or the plan is refused, naming the file and what each runner
collects.

**The evidence** (#3182, measured on a repository-backed product of 234 text files and 2.9 million
characters): a `qa.test` whose expected file was a source file was shown 137 files, 1.7 million characters;
one whose file matched no directory was shown the whole tree. Nothing at the plan gate refused either.
`validate_qa_suite_namespace` reads the stack's test namespace, and a product declares no stack. Run on main
at `096ba9db` over the shared fixture's product: a `qa.test` naming a source file, and one naming a note,
passed every plan validator.

**As built.**

| Point | As built |
|---|---|
| **The rule** | `ImplementationPlan.validate_qa_suite_collected(profile)`: for each `qa.test` task, each expected artifact must satisfy `DerivedProfile.runner_for`, which is `Runner.holds`: under one of the runner's roots, with a name its `file_pattern` matches |
| **Read from the collection contract, never the extension** | A source file is refused, and so are a test-named file outside every root and a file under a root whose name the runner doesn't take |
| **Where it is read** | The three seams H.35's rule is read at: the framing's promotion gate, the in-run plan gate, and an operator's plan at create |
| **Taught first** (#686) | Each plan author's inputs carry what each runner collects (`test_runners_index`), rendered by `request.plan_test_runners_appendix` on both authoring paths |
| **A suite's own support files** | A file the profile records as a runner's support file (`test_support_files`: a `conftest.py`, a setup module) is the suite's, and a `qa.test` may list it. A helper the profile doesn't record is refused, beside a collected file or alone: nothing on record says a runner loads it, and "any file next to a test" would admit source under a runner rooted at `.`. Its refusal says where shared setup goes: the test file, or a support file the product already has. Ruled by the Spark lane on the MacBook lane's review question (#3270): of the 265 stored `qa.test` files none was a helper, so the narrower rule costs nothing known, and the first run it refuses is the evidence to widen it |
| **What it leaves alone** | A development task, whatever it writes. A Project with no profile, and a product whose profile names no runner: that is `test_files_unclassed`'s to report, and no `qa.test` is refused for it |
| **A scaffolded application** | Unchanged: its rule is `validate_qa_suite_namespace`, read from its stack |

**It refuses no plan that was planned.** Replayed over the stored plans of the deploy's four products, each
against the product's current profile: 128 plans holding 265 `qa.test` files, none refused. The tests refuse
the two measured cases.

**Not in this amendment:** what a `qa.test` is shown. The cap on its prompt, and the record of what it was
shown, are #3182's other half and get their own amendment with the replay that judges them.

**The tests** (`tests/unit/cycles/test_qa_suite_collected.py`) enter at each seam: the promotion gate, the
in-run gate (the refusal names its validator), `prepare_cycle` for an operator's plan, the plan step that
shows the authors, and both authoring paths' rendering. Five mutations each fail one: each seam's call
removed, the rule read from the extension, and the authors not shown.

**Who ruled.** The owner adopted the 2.9 plan on 2026-11-26, whose item 8 and ruling D3 state both rules. The
Spark lane built this half.

## H.39 On a product, a `qa.test` is shown what is beside its suite, and never the tree (2026-11-26; H.4 point 3, H.13, H.38; SIP-0073; #3182, the prompt half; the Spark lane)

**What changed.** A `qa.test` task's prompt showed the top-level directories its expected files live in, and
the whole tree when none matched: a rule made for sample applications, whose top-level directories are a
backend and a frontend. On a repository-backed product it now shows what is beside the suite, the test
infrastructure, and the code its text names or imports, held to a cap.

**The evidence** (#3182; measured on a product of 201 text files, 2.36 million characters, with the 2.8 counted
run's own `qa.test` inputs):

| The task's expected file | Shown before | Shown now |
|---|---|---|
| A spec under the runner's root, as every plan so far has had it | 4 files, 18,478 characters | the same 4 files, in the same order |
| A spec in the product's largest source folder | 141 files, 1,737,969 characters | 23 files, 89,796 characters, with 8 more named and not shown |
| A file in a folder the product doesn't have | 201 files, 2,357,662 characters | 4 files, 18,478 characters |
| A file at the repository's root | 201 files, 2,357,662 characters | 8 files, 21,309 characters |

**As built** (`capabilities/qa_prompt_contents.py`, for a task that carries the product's repository; a sample
application's task takes the path it always took).

| Point | As built | Why |
|---|---|---|
| **Beside its suite** | Every file in the same directory as one of the task's expected artifacts, that directory alone (`product_scoped`) | A product's tests can live beside its source, where the top-level directory is the source tree |
| **The test infrastructure** | Every file directly under one of the product's runners' roots (the task's `source_repository.runners`). A root of `.` adds nothing | That is where a runner's own script and its shared setup sit |
| **The code under test** | Unchanged: what the task's text names, and what the suite imports (`code_under_test`) | #3139, #3146 |
| **Never the whole tree** | The fallback that showed everything when no directory matched is the sample applications' alone | The plan's item 8 |
| **The cap, and what is essential** | `PRODUCT_CONTENTS_MAX_CHARS`, 96,000 characters: five times what the counted run's prompts showed. The suite's own files and the code under test are always shown. The files beside the suite come after, smallest first, while they fit. One that doesn't is named with its size and not shown | Nothing is left out silently, and the task is never written without what it tests |
| **The hold** | When the essential files alone overrun the model's window, the prompt guard refuses the prompt by name, as it did (SIP-0073). No second refusal is added | D3; the composer counts the prompt through the same function, so the two agree |
| **What was shown is recorded** | By the task's authoring envelope, which holds the prompt as sent (SIP-0110 §0.11). A file named and not shown is in that prompt by name | No second record is kept of what the first already holds |

**The replay the plan's done-when asks for.** The 2.8 counted run's two `qa.test` envelopes
(`cyc_de850f1b65a6`, `cyc_e26c45c7747c`) were read through the new rule: each is shown exactly the files it
was shown then, in the same order (4 files, 18,478 characters; 5 files, 19,330), under the cap. So their
prompts are the ones the counted run sent. No model was called for this: an identical prompt adds no reading
a second generation would not repeat.

**"The suite it writes runs, and tells the correct build from a broken one"** is on the counted run's own
record, for the suites those prompts produced. Each cycle's implementation run stored a
`criterion_head_check` (SIP-0109 §24cz, §24do): its criterion's spec was run by the product's own runner
on the campaign branch's head, the tree without the run's work, and read `fails_on_head` there, in both
cycles. The same spec then passed on the candidate, and each increment was accepted. A suite that fails
without the work and passes with it is the reading the done-when asks for.

**The existing stacks are unchanged.** A task with no product repository is scoped by `package_scoped` as
before, and a test holds it. The existing stacks' shakeout pair on the final deploy (the plan's §6, case 14)
is still the live read.

**The tests** (`tests/unit/capabilities/test_qa_prompt_contents.py`) enter at `qa_test_prompt_contents`, at
the handler's own prompt step, and at the composer's count: five shapes of a product's suite; the sample
application's scoping unchanged; the cap, with the essential files shown over it and the order kept; and the
handler showing, and the composer counting, the bounded files. Four mutations each fail one.

**Not shown:** a model writing a suite from a prompt this rule changed. H.38 refuses the plans that would
reach the changed cases on a product whose profile names a runner rooted apart from its source, which is
every product so far.

**Who ruled.** The owner adopted the 2.9 plan on 2026-11-26, whose item 8 and ruling D3 state both rules. The
Spark lane built it, and chose the cap from the counted run's measurement.

## H.40 A Project's Development Configuration holds its place's declared states (2026-12-05; §B.5, H.33, H.35; SIP-0117 R5.39, R5.46; #3443; the Spark lane)

**What changed.** `technical.place_states` is a new optional entry of the Development Configuration: the states a
game squad's map of the place is read in, as `squadops.place_states/1` (SIP-0117 R5.39). It is submitted with
`squadops projects configure`, like `technical.package_roots` (H.33) and `technical.reserved_paths` (H.35), and
recorded as a new revision.

| | The rule | Why |
|---|---|---|
| **Read as the map's reader reads it** | The submission is parsed by the map's own reader when the revision is recorded. One it would refuse is refused there, naming the defect at `technical.place_states` | A broken declaration was otherwise found by the next proposal's run |
| **Absent is none** | A configuration that declares none stores no entry, as before | An empty entry would read as states declared, and a map's cache is keyed on them |
| **Never in the product** | The record is the only place the states are kept. The map's read asks the product's repository for nothing | The owner's ruling of 2026-12-05 |
| **Pinned with the unit** | A cycle reads the states of the configuration revision it pinned (§B.5.1) | A map is keyed on its states, so a declaration changed mid-Campaign would move a pinned cycle's map |

**Why here, and not a new record.** §B.5 already names this record as "how the product is worked on, kept outside
its repository", versioned, with a unit keeping the revision it pinned. H.33 and H.35 are the same shape: a fact
about the product that nothing in its tree states and its owner declares.

**Not built here.** The owner's approval is the configuration's existing write (`ADMIN_WRITE`). A draft a squad
proposes and the owner approves at a gate is #3444.

**Who ruled.** The owner, in the Spark session on 2026-12-05 (SIP-0117 R5.46).

## H.41 Archive and restore, and a Project's history, as built; FR-13's archive/restore class is served by `admin:write` (2026-12-10; §B.6, FR-13, FR-14, FR-15, FR-16, E.4.5; #2709; the MacBook lane, and the Spark lane for the scope)

**What E.4.5 asked.** Update history, archive/restore, and concurrency and conflict recovery, with any earlier
mutation already meeting its authorization and idempotency requirements. Before this section the record's events
had been written append-only since E.4.1 and never read back. No code wrote `ARCHIVED`. `record_version` was
bumped on every write and compared by none.

**What was built, in the 2.11 plan's order** (concurrency and conflict recovery first):
- **History** (PR #3571): `GET /api/v1/projects/{id}/history` and `squadops projects history`, the record's events
  oldest first, each with its operation, the version it left, its actor, time, key and detail.
- **Archive** (`POST .../archive`, `squadops projects archive`):
  - A READY Project becomes ARCHIVED at the record version its caller read (`expected_version`), under the
    caller's idempotency key, with a reason.
  - `prepare_cycle` already refuses a Cycle on it, which a Campaign's launch goes through too, and a Campaign's
    creation is refused on it as well.
  - It is refused while work is under way, naming that work (409 `PROJECT_HAS_ACTIVE_WORK`): a Cycle created,
    active or paused, or a Campaign past draft and not completed. A Campaign between its Cycles counts, so an
    archive can't land in the gap and refuse a running Campaign's next launch (the Spark lane's review).
  - Nothing is aborted or erased (the SIP's §B.6 note).
- **Restore** (`POST .../restore`, `squadops projects restore`):
  - It returns an ARCHIVED Project to READY only through validation (FR-16): the source is reached at the base ref,
    and the sandbox must be able to carry the tree.
  - A source that can't be reached is a 502, and nothing is written: the Project stays archived.
  - A commit the source moved to while archived becomes the development baseline, as a re-validation's does
    (E.4.4), and the event records the previous one.
- **Conflict recovery:** a version another change moved past is refused (409 `STALE_PROJECT_VERSION`) with the
  current version. The writer reads what changed in the history and asks again. Both acts are events
  (migration 1809 widens the operation list).

**FR-13's archive/restore permission class is served by `admin:write`, and no new scope is added.**
- **The reason** (the Spark lane, which holds the realm, ruling under the owner's grant on 2026-12-10):
  - every Project administration act already requires `admin:write`;
  - FR-13 asks that the classes be authorized at the API boundary and be distinguishable, which the route and
    FR-14's event, with its actor, give;
  - a `projects:archive` scope would be held by the admin alone, so it would separate nobody from anybody until a
    Project membership model exists (Q27).
- **What a new scope would cost now:** four realm files, SIP-0062's list, and every operator client's token in
  the middle of commissioning, for no change in who can act.
- **When it changes:** if archive is ever delegated to a principal that doesn't hold `admin:write`, the scope is
  added then, with the realm, in one PR.

- **Update** (`PUT /api/v1/projects/{id}`, `squadops projects update --expected-version N`): the record's
  descriptive fields (`name`, `description`, `tags`) at the version read, under a key. Only the fields named change,
  the event records each one's from and to, and an update that changes nothing writes nothing. Its source, owner and
  lifecycle keep their own acts, and its Development Configuration its own revisioned route (migration 1810).

**With the update, E.4.5 is built:** history, archive/restore, and concurrency and conflict recovery. A live read on a
deploy is the issue's remaining done-when.

**The tests.**
- `tests/unit/cycles/test_api_projects.py::TestArchiveAndRestore` covers:
  - the version, reason and key reaching the write;
  - work under way refusing the archive and naming it: a running Cycle, a building Campaign, and a Campaign between
    its Cycles;
  - a stale version refused with the current one;
  - a restore validated first, at the commit reached;
  - a source that can't be reached leaving the Project archived.
- `tests/unit/api/test_campaign_routes.py::test_a_campaign_on_an_archived_project_is_refused_at_its_creation`.
- `tests/integration/cycles/test_postgres_project_registry_integration.py::test_archive_and_restore_are_version_preconditioned_keyed_and_on_the_history`:
  the precondition, the replay, the state refusal, the restore's baseline and the history, on Postgres.
- `tests/unit/cli/test_commands_projects.py::TestProjectsArchiveAndRestore` and `TestProjectsUpdate`.
- `tests/unit/cycles/test_api_projects.py::TestUpdateProject`, and on Postgres
  `test_an_update_changes_only_the_fields_named_and_records_each_from_and_to`.
- `tests/unit/projects/test_project_registry_schema.py` holds the operation list to what the registry writes.

**Who ruled:** the MacBook lane for the build, under the owner's word of 2026-12-10 for its 2.11 rows. The Spark
lane ruled the scope.
