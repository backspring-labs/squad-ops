---
sip_uid: '17922784453538440'
sip_number: 117
title: Game Development Platform Capability
revision: 4
status: accepted
author: Framework Committee
approver: null
created_at: '2026-10-16T00:00:00Z'
updated_at: '2026-11-10T13:51:38.893678Z'
original_filename: SIP-Game-Development-Platform.md
---
# SIP-0117 — Game Development Platform Capability
## Engine integration plugins (Roblox, Godot, Unity) and Remote Tool Execution

**Status:** **Accepted (2026-11-10):** the owner, "accept 2405 then 2841", after the renewed review D9 called for. Filed 2026-10-17 as the owner's draft. **Building:** its phases may be built in a MacBook worktree during 2.7 (D6); nothing merges until 2.8 opens and its plan places them.  
**Revision 4 (2026-11-09):** on SIP-0116, Agent Skillsets, accepted the same day. Roblox integration is a development profile that requires skillsets, agents that carry them, and a provider behind the remote-execution adapter (§R4, which governs where §R3, §R2 or the body differs). Its design calls and Q68 were ruled by the owner on 2026-11-09 (R4.8).  
**Target Version:** TBD  
**Author:** Framework Committee  
**Roles Impacted:** Lead, Strategy, Dev, QA, Data  
**Date:** 2026-10-16  
**Document Revision:** 4 (2026-11-09) — Roblox as skillsets, a provider and a development profile, on SIP-0116: operations implement engine-neutral capability contracts, each in a declared verification mode, and `qa.run_remote_operation` is proposed as the first new plannable type (§R4, which governs). Revision 3 (2026-11-08): the in-tree `game-dev-roblox` specialty, the spikes' evidence and the owner's decisions D1–D10 (§R3, which governs where §R2 or the body differs). Revision 2 (2026-10-31): the owner's outside review applied: engine integration as versioned plugins, Unity as a third provider, the remote-execution contract apart from game operations, per-adapter verification modes, editor changes through the revision boundary, greenfield blueprints apart from existing repositories, one delivery milestone per engine, and tailored squads (§R2, which governs where the body below differs). Revision 1: the owner's draft, filed as written  
**Related SIPs:** SIP-0112 (Project Lifecycle Management, accepted 2026-10-17: its FR-17 is what this SIP builds on); SIP-0070 (Pulse Checks); SIP-0071 (Builder Role); SIP-0072 (stack development profiles); SIP-0086 (Build Convergence Loop); SIP-0096 (Verification Evidence Integrity); SIP-0103 (owns the word *manifest*); SIP-0105 (stack blueprints); SIP-0108 (Cycle Evaluation Scorecard); SIP-0113 (Outcome Evaluation, accepted 2026-10-17); SIP-0116 (Agent Skillsets, accepted 2026-11-09: this SIP is its first consumer); Edge Deployment Profile (proposed, deferred to 3.x)  
**Companion:** SIP-0118, Game Development Capability Packs and Squad Composition (`sips/accepted/SIP-0118-Game-Development-Capability.md`, accepted 2026-11-10): what a game squad is composed of. This SIP is how engines are integrated; that one is how a squad uses them.  
**Scope:** SquadOps framework capability; no new agent role required; tailored squad configurations of the existing roles are supported (§R2.9)

## Intake check

Checked against `sips/PORTFOLIO.md` on 2026-10-17, before this draft was recorded (CLAUDE.md, "SIP
System"). The owner's direction on PR #2401 was to file this SIP separately (Q33), with Project Lifecycle
Management's FR-17 describing the capabilities it offers future game adapters. The body below is the
owner's text, unchanged. The findings wait for its first revision, and three wait for the owner (Q37–Q39
in the portfolio's §4).

- **Builds on, and the boundary:** **SIP-0112, Project Lifecycle Management** (accepted 2026-10-17, PR
  #2401; the MacBook lane's 2.4 feature). Its FR-17 lists what a target adapter builds on, and its UC-D is this SIP's flow. A
  game is an ordinary Project, with no registry or orchestration of its own:
  - its identity is the registry's Project Record (Q32: the registry stays authoritative), so the Game
    Project Contract's `game.id` (§5.2) reads as a reference to the registered `project_id`, never a
    second identity;
  - its engine, engine version, native commands and toolchain are the technical target in its *Project
    Development Configuration* (Q36);
  - the Game Project Contract carries what is particular to a game: mechanics, controls, success and
    failure paths, verification modes and benchmark scenarios;
  - its `publishing.mode` reads under the Project Record's `governance.publishing`, and publish
    credentials stay in secret storage (Project Lifecycle FR-13);
  - the remote worker is an execution resource, never a Project or an agent (FR-17's last item, and this
    SIP's §5.4).
- **Overlaps, and the boundary each gets:**
  - **SIP-0070 and SIP-0086, read under Q33.** The body's Cycle → Pulse → Surge → Task semantics come from
    `docs/ideas/IDEA_Cycle_Orchestrator_Pulses_and_Surges.md`, which Appendix D cites as an uploaded file.
    SIP-0112's PR (#2401) committed it with a non-normative header. By Q33, SIP-0070's cadence-bounded Pulse governs
    where the two differ, and the code has no Surge. The body's own rule stands: this SIP changes no Cycle
    or Pulse semantics. FR-13's "non-gating repair Surges" read as repair through the existing paths,
    SIP-0070's repair loop at a pulse boundary and SIP-0086's correction loop, and FR-08's rule that a
    worker never rewinds a Cycle or emits a Pulse reads against the same paths.
  - **SIP-0072, SIP-0105 and SIP-0071: where a stack is declared.** A Godot or Roblox target is a new
    stack: a SIP-0072 §10a *development profile*, selected by the cycle request's `development_profile`
    key and checked against SIP-0071's `build_profile` in `prepare_cycle()`, and a SIP-0105 blueprint
    for what a greenfield game scaffolds. The first revision states which of §5.3's operations the stack
    declares and which the adapter adds.
  - **SIP-0071's builder role.** The `full` and `lite` squads carry a builder, which produces the
    runnable artifacts; Appendix B gives building to Dev and names no builder. "Dev" here reads as the
    role the task plan assigns the build step, and no role changes (the body's §4).
  - **SIP-0096: verification evidence.** FR-09, FR-10 and FR-12's PASS, FAIL and UNVERIFIED are SIP-0096's
    three evidence families: executed-and-passed, executed-and-failed and not-executed, with
    `blocked_unverified` as a run verdict. Game checks report through that vocabulary and its roll-up,
    and only executed-and-passed credits.
  - **SIP-0108 and Outcome Evaluation: benchmarking.** GameBench-01 (Appendix A) is a reference Project
    with a benchmark profile (Project Lifecycle B.4 and B.4.1), graded in SIP-0108's benchmark registry.
    FR-15's squad measures (duration, cost, attempts, interventions) are SIP-0108's scorecard and
    Outcome Evaluation's intervention ledger, with no parallel scorecard. The squad's own game tests
    (QA's, FR-12) and any held-out scenarios are separate corpora (the portfolio's clusters 3 and 5).
    Held-out scenarios stay out of every Project record, workspace and repository (Project Lifecycle
    §8.3).
  - **Remote Tool Execution, the Edge Deployment Profile and SIP-0102.** FR-05's worker registry (identity,
    capabilities, health) has the shape of the Edge Deployment Profile's `EdgeNodeRegistryPort`, which is
    deferred to 3.x (Q8), and the portfolio's cluster 12 gives remote nodes to Edge "if kept" (Q38).
    SIP-0102's sandbox keeps the live tree: a worker receives staged, checksummed inputs and returns
    evidence (FR-06, FR-07), and holds no second live tree.
  - **`play_game` and `agent_chess`** are registered sample projects (`config/projects.yaml`), with no
    engine target. Outcome Evaluation assumes no sample application (Project Lifecycle §8.3), and
    GameBench-01 enters as a Project through Project Lifecycle.
  - **`docs/ideas/IDEA-Governed-Outputs-Beyond-Apps.md`** names verification vocabulary as each output
    family's bottleneck. FR-10's three verification modes are this family's vocabulary. It complements
    this SIP.
  - **The two 2.4 lanes.** The MacBook in this draft is a runtime execution worker, and the MacBook *lane*
    (CLAUDE.md, "Versioning") is a development lane. By file ownership the remote execution, engine checks
    and worker deployment are the Spark lane's surfaces (test runner, build check, deploy infrastructure),
    and the target adapters' handler and framing parts are the MacBook lane's. Placement decides.
- **Conflict, for the owner (Q37):** §5.2 requires every game project to contain `game_project.yaml` and
  `GAME_DESIGN.md`, and FR-11 suggests a `game/` tree. Project Lifecycle FR-19 registers an existing
  repository "with no SquadOps metadata files and no onboarding edits to its source tree", and keeps its
  records as SquadOps Project metadata, with any in-repository export opt-in (B.5). **Recommended:** the
  Game Project Contract is SquadOps Project metadata by default, referenced from the Development
  Configuration. A greenfield game the squad creates may carry it in its repository as product content,
  and an existing game is never required to.
- **For the owner (Q38): one registry of remote execution resources.** **Recommended:** this SIP's worker
  registry is that registry, and Edge, if revived at 3.0, registers its nodes there. Worker health uses
  the canonical status vocabulary (`docs/agent-runtime-status-model.md`: `online`, `degraded`,
  `recovering`, `offline`), the precedent the 2026-10-04 ruling set for Edge, and *busy* is a lease on the
  worker's concurrency, apart from its health.
- **For the owner (Q39): the draft's vocabulary.** **Recommended,** for the first revision:
  - *manifest*: SIP-0103 owns the word, and Q32 renamed Project Lifecycle's for that reason. The "game
    project manifest" (§4) becomes the *Game Project Contract*, the body's own §5.2 name, and
    `ASSET_MANIFEST.json` (FR-11) becomes an *asset register*.
  - *outcome*: FR-15's *game outcome* and *squad outcome* would add two meanings to the word (cluster 2;
    Q3 keeps SIP-0108's, and SIP-0113, Outcome Evaluation, renamed its own to *scenario evidence*). They become *game quality* and *squad delivery*, each read through SIP-0108's
    scorecard dimensions.
  - *gate*: FR-12's QG-1 to QG-9 are checks, and a Cycle's gate is a decided workload gate (`Gate`,
    `GateDecision`). They become the *game checks*.
- **Revision 2's intake (2026-10-31):**
  - **The companion, *Game Development Capability Packs and Squad Composition*,** filed beside this revision:
    this SIP integrates engines, and it composes the squad that uses them. Both register through its plugin
    foundation, so there is one extension mechanism.
  - **Capability-Backed Agents** (proposed, deferred to 3.x, portfolio cluster 8): R2.3's manifest, SPI and
    pinning take its §21 taxonomy and pack mechanics as the starting point. The companion reconciles its
    deferral (its Q45).
  - **SIP-0102:** R2.7 returns editor changes as workspace patches, so the sandbox keeps the live tree.
  - **Project Goals and Backlog** (proposed): a game's goals and backlog are the Project's, as any product's.
- **Revision 3's intake (2026-11-08):** checked against `sips/PORTFOLIO.md` (cluster 18).
  - **The plan this revision follows:** the game-dev-roblox plan (`docs/plans/game-dev-roblox-plan.md`, PR #2972),
    adopted by the owner on 2026-11-08 with D1–D10, and its spike record beside it.
  - **Overlaps, no conflict:**
    - SIP-0110's Campaign snapshot and its `rebind` event (Appendix A §3.7), the precedent R3.4's digest pin follows;
    - SIP-0112's size preflight (H.21), which applies to the copy's 1.7 MB of Luau;
    - #2906, the 2.6 Roblox spike's gaps: a Luau runner kind, a language and so core (R3.2);
    - 2.7's dispatch identity (#2932) and the vault's durability (#2931), which R3.3's protocol builds on;
    - CLAUDE.md's task-type rules (#559), which R3.5's task type and planning change follow.
  - **Changes recorded rather than conflicts:**
    - R2.3's plugin registration is deferred to a trigger;
    - the body's inbound SSH transport is replaced by a worker that connects outward;
    - the body's Studio command-line `RunScript` mode is replaced by Studio's MCP server, which S1 proved;
    - the test universe is replaced by a local place file.

  Each is stated in §R3 with its evidence.
- **Revision 4's intake (2026-11-09):** checked against `sips/PORTFOLIO.md` (clusters 18 and 19).
  - **What this revision follows:** SIP-0116, Agent Skillsets, accepted 2026-11-09. Its intake recorded one conflict
    with this SIP's revision 3, resolved by the owner's direction: revision 3 put a `specialties` field on the squad
    profile and a specialty digest into the roster's hash. Revision 4 applies the resolution (R4.1).
  - **The boundary with SIP-0116:**
    - it owns the skillset spec, the capability-contract and verification-mode declarations, coverage at preflight
      and at the plan gate, the record, and the Campaign's pin;
    - this SIP owns the providers behind the remote-execution adapter, their operations and result readers, the
      worker registry, and the `qa.run_remote_operation` task type;
    - the companion owns the game contracts and the Roblox skillsets' content.
  - **Overlaps, no conflict:**
    - SIP-0072: the `game_dev_roblox` development profile is an ordinary profile with `platform` and `requires`;
    - SIP-0075: the squad profiles carry each agent's `skillsets`;
    - SIP-0112: how a profile with requirements is selected for a Campaign (Q58), settled by its amendment in the
      building PR;
    - SIP-0096: the contracts' evidence is its three families.
  - **One question (Q68), ruled 2026-11-09:** skillset ids keep SIP-0116's platform-first form, and the Roblox dev
    skillset is `roblox-luau-dev` (R4.8).
- **Sources Appendix D cites:** the IDEA above, now `docs/ideas/IDEA_Cycle_Orchestrator_Pulses_and_Surges.md`
  (non-normative, Q33); the testing, task-logging and documentation-traceability protocols, kept as
  `docs/ideas/Testing protocol.txt`, `docs/ideas/Task logging and metrics.txt` and
  `docs/ideas/Doc traceability.txt`; the repository's SIP template, `sips/TEMPLATE.md`.

## Delivery ledger (current as of 2026-12-10, the 2.11 plan's adoption)

One row per part that ships separately. Statuses: *shipped* (the release, the PR, and the issue it closed),
*placed* (the release and the open issue tracking it, labelled `sip:NNNN` once numbered), *unplaced* (said
deliberately), *dropped* (by the numbered amendment that dropped it), or *deferred to N.x (ruled <date>)*. Updated in
the PR that ships or re-places a part (`tests/unit/architecture/test_sip_ledgers.py` holds it). The rows follow the
adopted plan's phases, as revision 4 orders them (R4.7), and the 2.8 plan placed them. SIP-0116's phases are in its own
ledger.

| part | status | where |
|---|---|---|
| Slices A–E of revision 1 (§9.5) | **dropped** by Revision 2 (R2.10): restructured into milestones. None was placed | — |
| M0 as revision 2 cut it, on the companion's plugin foundation | **dropped** by Revision 3 (R3.9): re-cut as phase 2b on the in-tree seam | — |
| Phase 2a, part 1: `qa.run_remote_operation`: the task type, the engine-neutral request, result and assertion records, the remote-execution port, the handler and its evidence rows, the plan checks and the envelope, proved with a fixture provider (R4.4, R5.1) | **shipped** | 2.8 (PR #3019, closing #3017 and #3018) |
| Phase 2a, part 2: the correction route for a remote operation: a dev repair aimed at the implementation, the operation re-run on the repaired tree as the repair's deciding evidence, and the repaired source delivered (R4.4's correction mapping, R5.2) | **shipped** | 2.8 (PR #3019, closing #3017 and #3018) |
| Phase 2b, part 1: the runtime's side of remote execution: the worker registry and its migration, the claim, lease and fence rules, `/api/v1/workers`, and the worker's own identity (R3.3, R5.3, R5.4) | **shipped** | 2.8 (PR #3024) |
| Phase 2b, part 2: the worker: its composition root, the claim loop, and a fixture adapter (R3.3, R5.4) | **shipped** | 2.8 (PR #3027) |
| Phase 2b, part 3: the squad's side: the adapter behind the remote-execution port, its selector on every service that loads the configuration, and how an agent's request reaches the queue (R3.3, R5.3, R5.4, R5.6) | **shipped** | 2.8 (PR #3052, closing #3023) |
| Phase 2c: the Luau runner (#2906; core, R3.2), built by the Spark lane (the 2.8 plan's decision 4) | **shipped** | 2.8 (PR #3090, closing #2906; R5.13) |
| Phase 2d, the first slice: the Studio adapter's read side (the session, the tool check, identity as far as reading allows, paged read-back) and the isolation test (R3.6, R4.6, R5.11) | **shipped** | 2.8 (PR #3088; #3039 tracks the rest) |
| Phase 2d, the sync: the harness's fixed programs (identity and sync), `PlaceId` 0 confirmed before any write, and the adapter's own sync with its whole read-back (R3.6, D5, D10, R5.15) | **shipped** | 2.8 (PR #3107; #3039 tracks the rest) |
| Phase 2d, the place's state: the non-script baseline held through play, the synced scripts checked for attributes and tags, and play started and stopped (R3.6, R5.16) | **shipped** | 2.8 (PR #3112; #3039 tracks the rest) |
| Phase 2d, the reset: the place restored from its pinned baseline file and Studio reopened with no person involved, the reopened place confirmed unpublished and holding the pinned non-script baseline (R3.6, R5.17) | **shipped** | 2.8 (PR #3113; #3039 tracks the rest) |
| Phase 2d, the worker's side: the provider's settings in the worker's section, the runner found in its package, each claim held to the Studio it was proved on and the place's pinned baseline (a drifted place reset once), scripts held through play, and `play_scenario` the one operation served (R3.6, R4.3, R5.19) | **shipped** | 2.8 (PR #3116; #3039 tracks the rest) |
| Phase 2d, the rest: `play_scenario` proved on the worker's own loop against the real Studio, including after a Studio restart with no person involved (R2.4, R5.19, R5.20) | **shipped** | 2.8 (PR #3117, closing #3039) |
| Phase 2e: the assertion harness and reader: the harness executes a declarative scenario (R3.7, R5.7, R5.18) | **shipped** | 2.8 (PR #3115, #3040) |
| The frozen scenario, part 1: the declaration read strictly against a vocabulary handed in, its digest, the request carrying its text, the provider's check, one reading shape, the baseline rule, and the fixture's declared-scenario operation (R5.8) | **shipped** | 2.8 (PR #3058; #3044 tracks part 2) |
| The frozen scenario, part 2: the change request's scenario criterion and its placement, the operation task at plan expansion, and the named assertion executed and failing on the accepted baseline before development starts (R5.7, R5.8) | **shipped** | 2.8 (PRs #3063, #3066, #3067, #3068, #3070, #3073 and #3075, closing #3044) |
| A Campaign whose worker is unavailable: it waits in `launch_blocked` before launch, and an availability-only gap is relaunched within a budget persisted per logical increment, then escalated (R5.7) | **shipped** | 2.8 (PRs #3086 and #3087, closing #3045; R5.10 and R5.12) |
| The worker as a service on the MacBook: a per-user LaunchAgent started at login and again on exit, its tool reset (Studio opened on the place) before it registers, its own status recorded, a recorded run window, `doctor dev-mac`'s worker checks and an optional bootstrap step (R5.7, R5.23) | **shipped** | 2.8 (PR #3123; #3046 tracks the rest) |
| The worker service, the rest: registered with the Spark's runtime, and back after a restart of the MacBook and the owner's login, read once on 2026-11-16 and closed on the owner's ruling (R5.23, R5.24) | **shipped** | 2.8 (PR #3130, closing #3046) |
| The operator's read surface: a read-only workers route and `squadops workers list` and `show` (R5.7) | **shipped** | 2.8 (PR #3059, closing #3047) |
| Re-qualification after a Studio update: a recorded run moves the pin, never a hand edit (R5.7, R5.21) | **shipped** | 2.8 (PR #3119, closing #3048) |
| Payload limits: request and evidence sizes measured on the real tree, then explicit limits; captures outside 2.8's acceptance evidence (R5.7, R5.22) | **shipped** | 2.8 (PR #3121, closing #3049) |
| The end-to-end machinery Campaign: two increments, the scripted squad and the fixture worker, from a fixture change request through plan, claim, verdict, repair, re-run and delivery, with six faults injected, in CI (R5.7) | **shipped** | 2.8 (PRs #3074, #3080 and #3084, closing #3050). The faults are read on the remote-execution path, on Postgres in the integration job (#3074). The two-increment Campaign runs in the unit regression job, as it needs no service (#3084) |
| Campaign delivery: a scenario criterion accepted on evidence bound to the candidate's revision, and every earlier increment's scenario replayed on the same candidate (R5.7) | **shipped** | 2.8 (PRs #3057, #3061, #3064, #3069, #3072 and #3076, closing #3053) |
| The reader reads a screen's visibility: `gui_state` `visible` of a `ScreenGui` is its `Enabled`, with the provider's version moved and the worker requalified (R5.25) | **shipped** | 2.8 (PR #3175, closing #3176) |
| The worker's lease: a renewal carries the health read before the claim and never probes a running tool, and an operation that ended while a renewal was out submits its result and isn't reset (R5.26) | **shipped** | 2.8 (PR #3186, closing #3185) |
| The reset names a Studio update: Studio's version is read before the quit and after the reopening, a Studio that isn't the proved version is refused before anything is touched, and every reset's outcome goes on the worker's status (R5.27) | **shipped** | 2.8 (PR #3188, closing #3184) |
| A worker whose tool isn't ready is read as an absent one: `tool_unready` on a `not_executed` the worker returns for its own environment, so an increment blocked only by it is retried, never repaired (R5.28) | **shipped** | 2.8 (PR #3195, closing #3192) |
| Studio's qualification identity includes its release channel: read from the running Studio's startup log, held to the proof at every claim and across every reset, recorded in the qualification record and in each result's `ran_with` beside the proof's (R5.29) | **shipped** | 2.8.1 (PR #3220, closing #3206) |
| An owner's cancel: a cycle's cancel and a Campaign's abort stop the remote operations they own, a result that arrives after the cancel is kept as the late result and is no evidence, and nothing new is queued for a cancelled owner (R5.30) | **shipped** | 2.9 (PR #3256; #3236 tracks the MacBook lane's half) |
| A qualification names each tool whose definition changed: each tool's own digest in the record (schema `/3`), `tools_changed` beside the added and removed, the worker's refusal naming the tools that differ, and a comparison against an earlier record read as unavailable, never as no change (R5.31) | **shipped** | 2.9 (PR #3262, closing #3230) |
| A result the worker builds itself names what its run had established: the cancel's and a raise's `interrupted` carry the runner's `running_with()`, read before the reset (R5.34) | **shipped** | 2.9 (PR #3277; #3236 tracks the live cancel round on real Studio) |
| A play reads the place's non-script state twice, at its pin check and after play, the second held to the first; a place without a synced root its scripts go into is refused by name (R5.36) | **shipped** | 2.9 (PR #3290) |
| `move_to` can arrive: a path through `@player.Character` reads the player's character, which is a property and never a child, so the action's arrival wait can be met (R5.8; found by the 2.9 certification's portal hand play) | **shipped** | 2.9.1 (PR #3319, closing #3298) |
| The checks that guard a person hold for every input play: R5.33's conditions read whether or not Studio is in front, the lock and session on any worker, the front read once, the activation by the proved process's id, the lease and window read again before the first input, the lock and counter during the play, the session entry by entry, `front.input` on every input play (R5.37) | **shipped** | 2.9 (PR #3302, closing #3300) |
| The Studio worker logs each R5.37 reading: whether the input was permitted, whether Studio was brought forward, and why it was refused, in the record's own words (R5.37) | **shipped** | 2.9.1 (PR #3320, closing #3303) |
| A candidate's own setup failure, the core: a play's result names the script errors its provider read, the registry writes who served it, and six conditions read from the cycle's records attribute a setup failure to the candidate, which then gets one correction in the run; the reading is kept either way, and anything else keeps its routing, not executed (R5.32) | **shipped** | 2.9 (PR #3275) |
| A candidate's own setup failure, on Studio: the provider reads its console for script errors and names its environment (the MacBook lane; R5.32's Studio half) | **shipped** | 2.9 (PR #3288) |
| A Studio play's `environment` names its console reader's digest, so two checkouts that read consoles differently don't name one environment (R5.32, amended 2026-11-28) | **shipped** | 2.9.1 (PR #3321, closing #3313) |
| A candidate's own setup failure, on Studio: a staged script that doesn't compile is named from its stackless line (R5.32, amended 2026-11-27) | **shipped** | 2.9 (PR #3306, closing #3304) |
| A candidate's own setup failure, played: the diagnostic goes from baseline to attributed failure to repair to the same frozen scenarios passing (R5.32; the certification window's case 9) | **shipped** (the window's cases 9, 10 and 11 passed, 2026-11-28; the cut record, PR #3314) | 2.9, #3200 |
| A setup-failure correction is judged by what it was sent to fix: the repair kept when its re-run establishes the setup and its attributed error no longer raises, and what then fails is the next round's failure (R5.38) | **shipped** | 2.9.1 (PR #3318, closing #3312) |
| A dedicated worker brings Studio to the front: inside its declared window, after the idle threshold and a fresh read of human input, each activation and refusal recorded in `ran_with`, and anything uncertain a refusal (R5.33; the Spark lane wrote the rule and the MacBook lane built it) | **shipped** | 2.9 (PR #3269, closing #3193) |
| G-1: Godot integration works | **unplaced**, deliberately | — |
| U-1: Unity integration works: EditMode, PlayMode and player tests apart, results read per test, metadata kept, a worker matched by capability (R2.5); the check that the engine boundary generalizes | **unplaced**, deliberately: after Roblox | — |
| B-1: GameBench-01 on more than one engine, and governed publishing | **unplaced**, deliberately: later and optional, never a prerequisite for Roblox (R2.10) | — |
| 2.10 item 1: a play action that moves to a named instance or a declared gameplay state, its arrival read within a stated tolerance in three dimensions and recorded, a transition waited out by a declared reading, and a non-arrival failing the setup by name (R5.40) | **shipped** | 2.10 (PR #3360; closed #3330) |
| 2.10 item 2: a reading compared with an earlier step's reading (changed, unchanged, or moved by an amount within a band), carrying both readings' session, each one's age and the elapsed time measured between them (R5.41) | **shipped** | 2.10 (PR #3364; closed #3331) |
| 2.10 item 3: a map of the place for the proposer, with gameplay states, existence, visibility and actionability kept apart, and value types, read by a check at the proposal seam (R5.39) | **shipped** | 2.10 (PRs #3342, #3347, #3350; closed #3332) |
| 2.10 item 4: one screenshot per play step, tied to its play's source revision, place pin, scenario and session; never an assertion (R5.43) | **shipped** | 2.10 (PR #3371; closed #3333) |
| 2.10 item 7: a criterion whose effect needs more than one client is a declared gap until a multi-client path exists; that path isn't built in 2.10 (R5.42) | **shipped** | 2.10 (PR #3367; closed #3336) |
| A private product's place map, declared states and state reads are left out of a Release's records by type, named with their reason, whatever a withhold list says (R5.39's evidence; `attach_release_records.py`) | **shipped** | 2.10 (PR #3349, closing #3348) |
| A place map's start read may be a scenario that asserts nothing; a play's may not (R5.47) | **shipped** | 2.10 (PR #3445, closing #3442) |
| A dedicated worker's window can repeat daily inside its span (R5.48) | **shipped** | 2.10 (PR #3467, closing #3466) |
| A Project pins the place it plays on, every play's request carries it, and a worker refuses a request that pins another place or none (R5.49) | **shipped** | 2.10 (PR #3478, closing #3475) |
| A worker registers the place it holds, and creation, dispatch and the queue count only a worker holding the Project's place (R5.49, part 2) | **shipped** | 2.10 (PR #3485, closing #3481) |
| A walk that stops short of its target is asked again from where it stands, inside its deadline (R5.50) | **shipped** | 2.10 (PR #3509, closing #3508) |
| A play re-run inside a run carries the place its first dispatch pinned (R5.51) | **shipped** | 2.10 (PR #3512, closing #3511) |
| The failure analysis is shown a failed play's reading with its outcome first and without its provenance (R5.52) | **shipped** | 2.10 (PR #3516, closing #3515) |
| A script error keeps the staged calls below it, and is attributed through a changed caller (R5.55) | **shipped** | 2.11 (PR #3559, closing #3517) |
| The analysis of a failed play is shown the candidate's source, the files the evidence names first, and an operation's console without its repeats (R5.53) | **shipped** | 2.11 (PR #3555, closing #3521) |
| A played failure that repeats is repaired again until the attempt cap, not ended as a plan defect (R5.54) | **shipped** | 2.11 (PR #3556, closing #3520) |
| A refused play repair's own play is stored, and shown to the next round (R5.56) | **shipped** | 2.11 (PR #3561, closing #3557) |
| A text value carries what it read at each state, redacted for the player's account and display names, and shown to the proposer by state (R5.57; #3480's first part) | **shipped** | 2.11 (PR #3616; read by a live Campaign's proposal on 2026-12-26, #3480) |
| The reader says which observation reads a listed value, a container asked for its text is refused from the map with the labels under it named, and the ruler is shown a `contains` on a number's digits in a readout that holds more than one (R5.61; #3480's second and third parts) | **shipped** | 2.11 (PR #3673, #3480) |
| A cycle's plays are readable by a person and by the triage role: a list, one play with its result and every claim of it, and each evidence item (R5.58; #3536's first part) | **shipped** | 2.11 (PR #3644; #3536 stays open for the logs) |
| A worker says of itself what the runtime's reader needs: its window and whether it applies it, the commit it runs from, why it isn't ready, a connection gap, and that it is stopping (R5.62; #3533's first part, and the reporting half of #3554) | **shipped** | 2.11 (PR #3800; read live on 2026-12-26, #3554; #3533 stays open for its parts 4 to 6) |
| The Studio worker is restarted by hand with one command, onto a named commit of main that the worker then registers: refused by name before anything changes, the worker stopped before its checkout moves, drained where it is known to drain (R5.63; #3533's second part) | **shipped** | 2.11 (PR #3806; #3533 stays open for its parts 3 to 6) |
| The Studio worker runs under a launcher that no deploy replaces, on a revision named by hand: prepared while the old one serves, switched when the Mac is free, and put back by itself when it doesn't come to serve; the Mac kept awake exactly while its window is open, and the worker `outside_window` when it isn't (R5.64; #3533's third part) | **shipped** | 2.11 (PR #3813; #3533 stays open for its parts 4 to 6) |
| The launcher follows a deploy's signed decision, Studio work is refused while the revisions differ, and the whole is tested as its host is actually used: locked, after a reboot, and while a person uses it (the 2.11 plan's D7, the owner, 2026-12-10; R5.62 carries the approved design; its parts 4 to 6) | **unplaced**, deliberately: it left 2.11 by the owner's ruling of 2026-12-24, and it returns when the game development capability is built (R5.65) | #3533 |
| A play's screenshots name the player's view, which Studio requires since 0.751 (R5.67) | **shipped** | 2.11 (PR #3878; #3859 stays open for the live reading: pictures from a play on the qualified Studio) |
| A held-out play requested by a reviewing identity runs through the worker and the play execution as built, with no second execution path (SIP-0113 §10ag; the 2.11 plan's R1, the owner, 2026-12-10) | **placed** | 2.11, #3535 |

**What closes this SIP:** phases 2a–2e and R5.7's rows shipped (Roblox integration works), the 2.9 plan's rows
shipped, then G-1 and U-1 shipped or dropped by a numbered amendment. B-1 is optional. "The squad can build and improve a playable game" is the companion's to close
(R2.10).

---

# R5. Post-acceptance amendments

## R5.1 Phase 2a is delivered in two parts, and part 1 as built (2026-11-10)

**Ruled by the owner on 2026-11-10:** "approve R5.1 and build part 2 next", on the implementer's write-up in part 1's
PR (#3019).

**What changed.** R4.4 lists the type's correction mapping and verifier seams as part of phase 2a. Building it showed
the correction loop can't yet serve this type, so phase 2a is delivered in two parts and the ledger has a row for
each.

**The evidence** (the correction loop as it stands, read on 2026-11-10):
- a failed task's repair defaults to the dev repair, aimed at the failed task's own expected artifacts. For this type
  those are evidence files;
- the retest after a repair re-runs a test suite. Nothing re-runs an operation, so a repaired run would end on the
  original failed assertions or as a deadlock;
- a patch accepted from a failure is stored under the failed task's type, and delivery leaves out a producer that
  authors neither source nor a suite. The repaired source would be missing from the delivered change;
- no task outcome means "not executed: no repair, and don't stop the run".

**Part 1** builds everything the framework owns before correction, and holds the type out of the loop:
- **A failed assertion leaves the run `rejected`,** with the assertion, the observed value and the expected value
  named. No repair is attempted.
- **A failed task of this type ends the run** (`TaskType.fails_without_correction`), so nothing reaches a repair
  aimed at evidence.
- **Part 2** adds the route R4.4 describes. It changes the correction runner, patch acceptance and delivery. The 2.7
  changes to those files (#2932, #2949) are merged, so it can be built next.

**R4.4, as part 1 builds it:**

| R4.4's part | as built |
|---|---|
| the type | `TaskType.QA_RUN_REMOTE_OPERATION`, `plannable`, outside `base@1`. Its handler is registered for `qa` on every stack and offered to none |
| the handler | reads the contract, mode and supplying skillset from the task's inputs, which the plan step takes from the cycle's skillset record. It refuses when the deployment doesn't hold that skillset, when its digest isn't the recorded one, or when the skillset requests no single tool for the contract. **One tool per contract** is the operation it runs |
| the port | `squadops.ports.remote_execution.RemoteExecutionPort`, one method. It is an optional field of the agent's ports bundle, and no adapter binds it yet: the adapter, its factory and its configuration selector are phase 2b's. With no port bound, the operation is reported as not executed, with that reason |
| a result is checked before it's believed | a stale echo, a record for an assertion the scenario doesn't declare, two records for one assertion, or a non-completion with no reason credits nothing. Every declared assertion then reads not executed |
| expected artifacts | the handler's own: `operation_assertions.json` and the provider's evidence items. **A plan task of this type declares no `expected_artifacts`** (`validate_operation_tasks`), which also keeps it out of an increment's footprint check |
| `not_executed`, `interrupted`, and an assertion that didn't execute | each is a not-executed row marked as a criterion the run couldn't verify (SIP-0096's evidence-gap rule, #423). The run's verdict is `blocked_unverified`, and takes precedence over a failure |
| the scenario | required on the task's inputs as `operation_scenario` (its id, digest and declared assertions), and refused when absent. Nothing supplies it in a live cycle yet: phases 2e and 2f take it from the change request |
| the wire | the request carries the task's id as its identity and the result must echo it. #2932's dispatch identity (merged, `793bb7ba`) is the transport's: it rides in the message's metadata and isn't handed to a handler. Phase 2b's protocol adds the durable token R3.3 calls for |
| verifier seams | the table is in part 1's PR. No seam evaluates this task's criteria on a container's tree: its evidence comes from the provider |

## R5.2 Phase 2a, part 2 as built: the correction route (2026-11-10)

**Ruled by the owner on 2026-11-10, as written** ("approve all as recommended"). The owner had ruled the split and
asked for part 2 ("approve R5.1 and build part 2 next"); this records how it was built.

**What changed from R5.1.** Part 1 held the type out of the correction loop. Part 2 lets it in for one kind of
failure and builds the route R4.4 describes.

| R4.4's correction mapping | as built |
|---|---|
| an executed failure in the application routes to the dev repair | a failed assertion fails the task, and the loop runs. `repair_steps_for` holds an explicit row for the type: the dev repair, for every locus |
| `not_executed` and `interrupted` route to no repair | `TaskType.corrects_only_executed_failures`: a failure of this type with no executed failed row ends the run, named. That covers an operation that never ran, a supplier the deployment can't vouch for, and a provider that raised. A run whose assertions only didn't execute isn't a failed task at all: it succeeds with its unverified rows and reads `blocked_unverified` (R5.1) |
| where the repair is aimed | the plan's implementation: the source the plan's development tasks author, carried on the operation's envelope. It is narrowed to the files the analyzer named when those are files of the plan. It is never the operation's own artifacts, which are evidence. A plan that runs an operation and authors no source is refused (`validate_operation_tasks`) |
| a re-run after a repair is an operation | `CorrectionRunner.reexecute_operation` dispatches the same task type to the same role with the same contract, supplier and frozen scenario, on the candidate tree with the repair's files laid over it. The tree's revision id is cut from exactly that mapping. No model is called and no skill is loaded |
| what accepts the repair | the re-run alone. The operation's task carries no typed criterion, so nothing else could decide. **Every declared assertion must execute and pass.** A re-run that still fails, that leaves any assertion unexecuted, or that didn't run refuses the repair, and the next round is told which |
| the evidence | the re-run's assertion records and provider evidence replace the failed run's on acceptance (both artifact types join `EVIDENCE_ARTIFACT_TYPES`). The task's check rows are the re-run's |
| delivery | an accepted repair is re-stored as the failed task's own, as every accepted patch is. Delivery now takes source from a task that runs an operation, and leaves its evidence out by type |

**Two things the first reading of the correction loop got right, and one it got wrong** (R5.1's evidence list):
- the repair default would have been aimed at evidence, and nothing re-ran an operation: both are fixed above;
- delivery left the repaired source out: fixed above;
- **a later task's workspace does include the repaired source.** The workspace filter selects by artifact type as
  well as by producer, so a source file stored under the operation is read by the tasks after it. No change was
  needed, and the operation's evidence types are selected by neither rule.

**Not built, and why:**
- **Keeping a partial improvement.** A suite retest that clears some failures and breaks nothing is kept for the
  next round (#1522). An operation's re-run is refused unless it passes whole. Whether a partly better scenario run
  should be kept is a question for the first real provider's evidence.
- **The verifier's typed checks for the repaired files.** Where a cycle has an interface manifest, the criteria that
  own the repaired files are still evaluated on the patch before the re-run, as for any repair. An operation's own
  task adds none.

## R5.3 Phase 2b: three decisions, ruled before it is built (2026-11-10)

Phase 2b (R3.3: the port's transport, the worker registry and its migration, `/api/v1/workers`) touches three things
that are the owner's to decide. **Ruled by the owner on 2026-11-10, each as recommended** ("approve all as
recommended"):

| decision | ruling |
|---|---|
| editing `docker-compose.yml`, which CLAUDE.md reserves | **approved:** one selector literal for the remote-execution adapter on each service that loads the configuration, as the composition-root rule requires (R2). It merges with 2.8 |
| a new required `.env` key on every deploy | **approved,** with a value that means "no remote execution" shipped in `.env.example` and written by the bootstrap. A deploy that runs no worker, the Spark's included, needs that one line, at 2.8. The Spark session is told when the PR opens |
| the worker's service account (D3) | **approved:** a new client-credentials client in the realm exports, with one scope for the workers API, and its secret generated per deploy into `.env` as the agent client's is |

## R5.4 Phase 2b: the transport re-examined and kept, three parts, and part 1 as built (2026-11-10)

**Ruled by the owner on 2026-11-10:** "yes resume part 1", after the transport was re-examined at the owner's
question. **Not yet ruled:** the points of part 1 as built, in the table below. They are the implementer's, for the
owner's review in part 1's PR.

**The transport (R3.3), re-examined.** The owner asked why anything on the MacBook calls the runtime, having expected
the Spark to connect to the tool's host. The evidence, gathered the same day:
- **Roblox's documentation:** the Studio MCP server "runs as a local process on your machine and communicates with
  the AI client using `stdio` transport". It names no other transport.
- **The proxy** (`StudioMCP` 1.0.0, in the Studio application): its options are verbose logging, help, version and a
  stdio flag its own help calls a no-op. It has no option for an address or a port.
- **Observed with Studio open:** the proxy hosts a WebSocket on `127.0.0.1:13469`, and Studio connects to it. Studio
  listens on no port. The link is token-checked (the proxy's log: "WS authentication mode: Enforce"), with the token
  in a file only the signed-in user can read.
- **So Studio is reached from another machine in two ways only:** by carrying the proxy's stdio over a sign-in to its
  host, or by a process on its host that connects outward.
- **The owner's two constraints:** no remote sign-in on the MacBook ("I'm not crazy about opening this macbook to
  remote login even over tailnet"); and the PC is to become a Bazzite Linux machine. Studio has no Linux build. On
  Linux it runs only through Vinegar, a community project over Wine, which is reported to break for days after a
  Studio update and is unproven for Studio's MCP server.
- **The result:** the MacBook is the one supported Studio host, and it accepts no connection in. The worker connects
  outward, as R3.3 says, and the body's SSH transport stays replaced.

Two things recorded for later:
- **The worker runs on whichever machine hosts the tool.** If Vinegar proves sound on the Bazzite machine, the same
  worker serves it as a second host. That is a spike of its own, after the machine is installed.
- **The proxy's cache listed 33 tools,** and S1 recorded 38. Phase 2d counts again against a live `tools/list` before
  its allow-list is written.

**Three parts.** Phase 2b is delivered in three PRs, each provable alone, and the ledger has a row for each:
1. the runtime's side: the registry, the rules, the routes and the worker's identity;
2. the worker: its composition root, its claim loop and a fixture adapter;
3. the squad's side: the adapter behind the port, its selector, and how an agent's request reaches the queue. The
   agent's service account holds one scope today, so that last point needs the owner's ruling before it is built.

**R3.3, as part 1 builds it:**

| R3.3's part | as built |
|---|---|
| "assignment" | **named the operation and its attempt.** `assignment` is SIP-0089's (`agent_assignments`, `/api/v1/assignments`). R3.3's assignment id is the operation id |
| the registry | `squadops.remote_execution.registry.WorkerRegistry` applies the rules to rows behind `WorkerRegistryStorePort`, each call in one exclusive transaction. The rules are pure decisions in `squadops.remote_execution.leasing`. One contract suite runs over the memory store and over Postgres |
| where it is kept | chosen by `cycles.registry_provider`, as the scenario store and the campaign registry are. Part 1 adds no selector. The remote-execution selector R5.3 approved is part 3's |
| the migration | `2300_remote_execution.sql`, in the next free range (2300–2399) |
| "a durable token of its own" | **the lease is the operation's own row:** the operation, attempt, session and lease ids. A registry built after a restart accepts the held claim's heartbeat and its result |
| the fence | all four ids are the current ones and the lease has not run out. Otherwise the result is refused with one of seven named reasons, and the refusal is kept in `remote_operation_refusals` |
| a result after its lease ran out | **refused, even when no newer claim exists.** R3.3 says expiry frees the assignment. A worker that stopped renewing is one whose state the runtime can no longer vouch for. The cost is a second run when a result arrives just late |
| when expiry is seen | when the operation is next touched: a claim, a heartbeat, a result or a read. Part 1 has no background sweep |
| attempts | the requester sets how many. A lease that runs out with an attempt left queues the operation again, and the next claim advances the number. On the last attempt it settles as `interrupted`: a worker held it, so it may have started |
| cancel | a queued operation settles as `not_executed`. A claimed one is marked, and its worker sees that at its next heartbeat |
| a repeated submission | the same claim submitting the result it already had accepted is answered as accepted, and nothing is stored again |
| a worker that registers again | has restarted: its earlier session ends with the attempt it held, and its next claim is told to reconcile and reset first |
| health | the canonical vocabulary. A session silent for 45 seconds reads `offline`. The heartbeat interval (15 seconds) and the lease's length (60 seconds) are told to the worker when it registers |
| the routes | four, under `/api/v1/workers`: register a session, heartbeat, claim, submit a result. A refused result is a 409 carrying its reason |
| the worker's identity (R5.3) | the role `worker` and one scope, `workers:serve`, which no other role holds. The client `squadops-worker` is in all four realm exports **with no secret committed**; its per-deploy value is `SQUADOPS_WORKER_CLIENT_SECRET`, generated by the deploy |
| one identity for every worker | every worker signs in as that one client, so a session is not tied to its caller's identity. What protects a claim is its lease id. An identity per worker waits for a second worker |

**Not in part 1:** a route for a person to read the registry, a background sweep for expired leases, and anything
that queues an operation in a live cycle (part 3).

## R5.5 Phase 2b, part 2 as built: the worker (2026-11-10)

**Not yet ruled:** the points below are the implementer's, for the owner's review in part 2's PR. Part 2 changes no
ruling of R5.3 or R5.4.

**What part 2 is.** The worker is a process on the machine that hosts a tool. It registers, claims one operation,
runs it, renews its lease while it runs, and submits the result. It connects outward and listens on nothing.

| part | as built |
|---|---|
| the process | `python -m squadops.remote_execution.worker_main`, a fifth composition root. It reads its own section, `SQUADOPS__WORKER__*`, and never the platform configuration, as the sandbox service does: the worker's machine holds one secret, its own client's |
| its configuration | six fields, each required: the worker's id, the runtime API's address, the identity provider's token endpoint, the client's id and secret (a `secret://` reference is resolved; one with no secrets provider is refused), and `provider`, a `Literal` whose one value today is `fixture` |
| its two ports | `WorkerApiPort`, the runtime as the worker calls it, and `OperationRunnerPort`, the tool. The loop (`squadops.remote_execution.serving`) knows neither HTTP nor any tool |
| the way to the runtime | HTTP, with the worker client's token. Every answer is read strictly. A 404 is "no such session" only when it carries the route's own code, so a worker pointed at an address that isn't the runtime stops with what it received |
| three ways a call fails | *unreachable* (no answer, or a server failure): tried again. *Refused* (credentials, scope, a request the runtime can't read) and *unreadable* (an answer that isn't this version's document): the worker stops, exit code 1, with the reason |
| the fixture provider | one operation, `fixture/staged_files`. Each assertion names a path, and passes when the request stages a file with content there. Its evidence is a manifest of the staged paths and their digests. A staged `.fixture/hold_seconds` makes it wait, so a rehearsal sees a lease renewed and a cancel arrive. It drives no tool |

**What the worker does with each thing that can happen while it holds a claim:**

| what happens | what the worker does |
|---|---|
| the operation ends | submits the result. While the runtime can't be reached it submits again, renewing the lease, for one lease's length at most |
| a cancel, seen at a renewal | stops the tool, resets it, and submits `interrupted` (R3.3) |
| a renewal is refused | stops the tool and resets it. It submits nothing: the runtime would refuse it |
| the runtime can't be reached | the operation runs on and the renewal is tried at each interval, until the lease's last known expiry. Then it stops the tool and resets it |
| the runtime no longer knows the session | stops the tool, resets it, and registers again |
| the tool raises | submits `interrupted` with what it raised, and resets the tool |
| the worker is stopped | stops the tool and submits nothing |

**For the owner's review:**
1. **A stopped worker submits nothing.** The lease runs out and the operation is queued again while it has an
   attempt left. Submitting `interrupted` would settle it, and a restart of the worker would then cost the requester
   its operation.
2. **What the tool raises is `interrupted`, and it settles the operation.** It had started. The requester decides
   whether to ask again.
3. **The tool is reset after any ending but a returned result,** and once per ending: a reset made when the claim
   was lost is not made again when the next claim says "reconcile first". **A tool that can't be reset runs
   nothing.** The next operation is answered `not_executed` with why, and the reset is tried again at the claim
   after.
4. **A result is tried for one lease's length.** A worker whose submissions alone keep failing would otherwise hold
   its claim for ever.
5. **The worker asks for work every 3 seconds.** That number is the worker's. The heartbeat interval and the lease's
   length stay the runtime's, told at registration.
6. **The worker has no time limit of its own on an operation.** The requester cancels (part 3).

**Changed in part 1's files:** the two error codes a worker acts on are named once, in
`squadops.remote_execution.wire`, and the route uses them. The reading of one configuration section from the
environment, and of the secrets provider's selection, moved from the sandbox root to shared homes
(`squadops.config.env_section`, `squadops.bootstrap.secrets`), since the worker is their second user.

**Found while building it:** the worker read its own stop request as its tool's, and served on. A test holds it.

**Not in part 2:** running the worker as a service on its machine, the Studio provider (phase 2d), and anything that
queues an operation in a live cycle (part 3).

## R5.6 Phase 2b, part 3 as built: the squad's side (2026-11-11)

**Ruled by the owner on 2026-11-11, in two steps.**
- First: "approve part 3 as recommended", on the recommendation in R5.4's third part. An
  agent's request reaches the queue under the agent's own service identity, which gains one
  scope.
- Then: the 2.8 plan's decision 2 (`docs/plans/2-8-0-plan.md` §8, after its outside review),
  with "decision 2 governs" over the first ruling where the two differ (§11.2). An agent's
  calls are scoped to the send of its task the runtime is waiting on, one operation is queued
  per send, and a newer send stops the older sends' operations.

The plan proposed accepting points 1–5 and 8 below as built, and it was adopted when it merged
(#3051). Points 6 and 7 are answered by decision 2, as built below.

**What part 3 is.** The handler of `qa.run_remote_operation` runs in an agent, and the worker
that runs its operation is on another machine. Part 3 joins them: the handler's port now has an
adapter, the adapter queues the operation through the runtime API, and a deploy says with one
required setting whether it runs remote execution.

| part | as built |
|---|---|
| the scope | `operations:request`, held by the `agent` role alone. A scope is implied by a role (#270), so no realm export changes and no deploy re-imports a realm. A worker's role doesn't hold it, so a worker can't queue work for itself; no person's role does |
| the requester's routes | three, under `/api/v1/remote-operations`: **create** queues an operation (201), **read** returns it as it stands with its result once it has one, and **cancel** asks for it to stop |
| the request's send | the request names its task and the send of it: the dispatch id the runtime minted for that dispatch (#2932), which the agent's envelope carries. The handler executor puts it on the handler's context, and the handler sends it. A task that came in no named send asks for nothing and fails with the reason; the task id is never sent in its place |
| only the current send | every route answers only while the request's send is the one the runtime's reply router waits on for its task. Otherwise 403 `REMOTE_OPERATION_SEND_NOT_CURRENT`. One client identity serves all the squad's agents, so the send is what tells one requester from another. A send that isn't current would have its reply dropped as stale, so nothing is done under it |
| one operation per send | create is keyed on the task and the send, unique in Postgres (migration 2301). A send that asks again is answered 200 with the operation it asked for, whether or not a worker is heard from now. The same send asking with a different request is refused, 409 `REMOTE_OPERATION_SEND_CONFLICT`, and the first stands |
| a newer send | create stops every operation an older send of the task asked for that has no result yet: a queued one settles with the reason that it was superseded, and a claimed one is marked for its worker to stop. This holds when no worker can run the newer send's operation, and after a runtime restart, since it reads the stored operations |
| with no worker to run it | create queues nothing and answers 409 with the registry's reason: no registered worker serves the operation, or the ones that do are offline, named |
| who asked | the operation's origin is the agent's id, from the adapter, and `requested_by`, which the route writes from the identity the call was made under. The task and the send are the request's |
| the adapter | `RuntimeApiRemoteExecution`, behind `RemoteExecutionPort`. It queues the operation, reads it every 2 seconds until it has its result, and returns the result |
| the selector | `remote_execution.provider`, required, with no default: `none` or `runtime_api`. It is on the runtime API and all eight agents in `docker-compose.yml`, read from `.env` (R5.3), and `.env.example` ships `none` |
| `none` | binds no port. The handler reports the operation as not executed, saying no port is bound, as it did before part 3 |
| the agent's identity | its existing service client (#326), through one token client per process, shared with the heartbeats. With no identity configured the calls carry no token, as the heartbeats' do: a runtime that authenticates refuses them, and that is raised |
| two tunables | `remote_execution.wait_seconds` (900) and `remote_execution.max_attempts` (2), each with a default, as tunables have (the composition-root rules' R5) |

**How each thing that can happen to an operation is told to the handler.** The port's rule
stands: an operation that didn't run is `not_executed`, one that may have started and has no
result is `interrupted`, and neither is a pass or a failure.

| what happens | the result |
|---|---|
| no worker serves the operation, or none is being heard from | `not_executed`, with the registry's reason |
| the runtime gives no answer to the request to queue | the adapter asks again every 2 seconds, within the same wait. Asking again is safe: the runtime keeps one operation per send |
| the runtime gives no answer to any request to queue within the wait | `interrupted`: the operation may be queued, and whether it ran is unknown. The task's next send stops it |
| the send is no longer the task's current one, at any call | `interrupted`: the task was sent again, or the runtime restarted and waits on no send of it. Its reply would be dropped as stale, and an operation may be queued under the send. The task's next send stops it |
| the operation settles | its result, as the worker or the registry wrote it |
| no result within the wait | the adapter cancels. A queued operation settles `not_executed`. A claimed one's worker answers `interrupted`, or its lease runs out. Either happens within one lease's length, which every answer tells the adapter |
| still unsettled one lease after the cancel | `interrupted`, naming its state |
| a result that crosses the cancel | stands as it was submitted |
| the runtime is briefly unreachable during the wait | the adapter reads again, and names each read that got no answer |
| the runtime restarts during the wait | its reply router is new and waits on no send, so the next read is refused as not current: `interrupted`, as above. The operation and its lease are in Postgres (R5.4), and the resumed run's send of the task stops it (found in review by the Spark session) |
| the runtime can't be reached when the wait ends | `interrupted`: it was queued, and whether it ran is unknown |
| the runtime no longer knows the operation | `interrupted`, likewise |
| the runtime refuses the agent, or its answer can't be read | **raised.** The task fails with the reason and the run ends on it (R5.2: a failure with no executed failed row). A deploy's defect is never read as an operation that didn't run |

**Two rules of part 1 changed.** The registry's contract suite holds both over memory and
Postgres.
- **A claimed operation that is cancelled, and whose lease then runs out, settles as
  `interrupted`,** whatever attempts it had left. Part 1 queued it again while an attempt was
  left, still marked cancelled: no worker could claim it and nothing settled it. Part 1 had no
  requester to wait on it.
- **A queued operation whose earlier attempt's lease ran out settles as `interrupted` when it
  is stopped,** naming that attempt. Part 1 settled it `not_executed`, "cancelled before a
  worker claimed it", though the earlier attempt had begun in the tool and may have run there.
  A cancel and a supersession both reach this rule.

**The points reviewed with the plan (1–5 and 8 accepted as built; 6 and 7 answered by
decision 2):**
1. **`none` binds no port.** The alternative was an adapter that answers `not_executed`. The
   handler already names an unbound port, and a port that exists is one a later caller might
   trust.
2. **With no worker being heard from, nothing is queued.** A worker that registers a minute
   later is not waited for. The cycle reads `blocked_unverified` with the reason, and is run
   again.
3. **The wait is 900 seconds.** It must stay under the deploy's task timeout (1,800 seconds
   on both deploys), so a long operation ends with its own named ending and not as a hung
   agent. The first real provider's timings may move it.
4. **Two attempts.** The second is for a worker that restarted. A tool that fails the same
   way twice costs two runs.
5. **A refusal raises.** A scope the agent lacks, credentials the identity provider refuses,
   and an answer this version can't read each fail the task and end the run with the reason.
6. **Every agent signs in as the one agent client.** As first built, any agent could read or
   cancel any operation whose id it knew. **Now:** only the task's current send may, by the
   send the request names. An identity per agent still waits for a second reason, as an
   identity per worker does (R5.4).
7. **An agent that dies while it waits.** As first built, its operation was left to run, read
   by nobody. **Now:** the runtime sends the task again under a new send (a retry, or a
   resumed run), and that send's create stops the older operation. An agent stopped in order
   still asks for its operation to stop, and names it when that fails.
8. **The agent reads its operation every 2 seconds.** That number is the adapter's.

**Changed in parts 1 and 2's files:** the HTTP calls to the runtime API and the strict reading
of its answers moved from the worker's adapter to a shared module, since the requester's
adapter is their second user. The worker's adapter behaves as it did, and its tests pass
unchanged.

**What a deploy needs at 2.8.** One line in its `.env`:
`SQUADOPS__REMOTE_EXECUTION__PROVIDER=none`. Without it every compose command stops and names
the key. A fresh bootstrap copies it from `.env.example`. The MacBook's deploy sets
`runtime_api` when it runs a worker.

**Rows of the earlier shape.** The request now carries `task_id`, which it lacked. An operation
queued before this change has none: no send matches it, and reading its request raises. Only
rehearsal rows on the MacBook's deploy are of that shape, since no other deploy had the create
route.

**Not in part 3:**
- **A live cycle that queues an operation.** Nothing supplies a scenario yet (R5.1): phases 2e
  and 2f do.
- **The preflight at cycle creation** that a registered worker serves the plan's operations
  (R3.4). The create route's refusal says the same thing at dispatch.
- **A route for a person to read the registry, and a background sweep for expired leases.**
  An expired lease is ended when its operation is next read, and a waiting requester reads it
  every 2 seconds.
- **The worker as a service on its machine, and the Studio provider** (phase 2d).

## R5.7 The 2.8 plan's additions, adopted (2026-11-11)

**Ruled by the owner on 2026-11-11:**
- the 2.8 plan's nine decisions (`docs/plans/2-8-0-plan.md` §8), after an outside review of its revision 1: "good with your recommednation. go";
- its lanes and the order of the two rulings on the request path: "approve both lanes to spark, decision 2 governs";
- the Studio first slice: "confirm the studio first slice, merge 3051".

The plan was adopted by its merge (#3051).

**What changed, with the evidence for each:**

| addition | evidence | issue |
|---|---|---|
| **the frozen scenario is declarative.** Strategy declares actions, observations and expected values. The harness validates them against its own vocabulary and executes them, and nothing an assignment supplies runs as Luau. The game-dev-roblox plan's "the frozen scenario" among the harness's fixed programs (§2.6) reads as the harness's scenario executor over a validated declaration | the outside review's answer to question 8: freezing a file establishes its identity, not what it may do under the owner's Studio login. Revision 1 of the plan had called the scenario an authored Luau program | #3044 |
| **the baseline must execute and fail.** The named assertion executes and fails on the accepted baseline before development starts, and anything unread (no record, `setup_failed`, no worker) blocks the increment. The reader is frozen with the scenario | the outside review's answer to question 2. The existing pass-on-head check proceeds where it can't run (`execution/criterion_head_check.py:16-20`) | #3044 |
| **Campaign delivery reads scenario evidence.** A scenario criterion is accepted on evidence bound to the candidate's revision, and every earlier increment's scenario is replayed on the same candidate | the outside review's answer to question 7. Campaign acceptance runs criteria as files on the product's runner (`campaigns/runner_acceptance.py`), and nothing under `campaigns/` read an operation's evidence | #3053 |
| **an unavailable worker is waited for, within a budget.** `launch_blocked` before launch, and an availability-only gap relaunched within a budget persisted per logical increment, then escalated. The in-cycle wait, cancel and outcomes are R5.6's | the outside review's answer to question 4. `launch_blocked` counts attempts per episode, and an unblock ends the episode (`campaigns/launch_blocking.py`) | #3045 |
| **the machinery Campaign** proves the path with no model and no MacBook, through two increments and six injected faults, including a dropped create response and a superseded send | the outside review's answer to question 5; CLAUDE.md's wiring-test rule | #3050 |
| **the worker as a service, the operator's read surface, re-qualification after a Studio update, payload limits** | R5.4 and R5.5 left the first two out on purpose. A pin with no recorded way to move it blocks every run after a Studio update. The request carries the whole tree inline | #3046–#3049 |
| **the isolation test** (R4.6) is a committed design that no row carried. It ships with the Studio adapter | — | #3039 |
| **one credential per host before a second worker.** One worker credential is accepted for one trusted MacBook | the outside review's answer to question 8; R5.4 shares one client identity across workers | — (a condition, no work in 2.8) |
| **the Studio first slice,** an early read on the plan's Studio gate: read-only, `z_tower-ascension` only, nothing published, built after R5.6's changes | confirmed by the owner, 2026-11-11 | #3039 |

**R5.6's request path** is decision 2's: an agent's calls are scoped to its task's current send, there is one operation per send, and a newer send stops the older sends' operations. It is recorded in R5.6, as built in PR #3052.


## R5.8 The frozen scenario, part 1 as built: the declaration, its digest, the wire and the baseline rule (2026-11-11)

**Ruled:** the shape was posted on #3044 (2026-11-11) and agreed with the Spark lane, which builds Campaign
delivery against it (#3053). The owner's word was "go with your recommendations and merge as you need". #3044 is
built in two parts. This is part 1.

**What changed, with the evidence for each:**

| change | evidence |
|---|---|
| **A scenario is a declaration**, schema `squadops.scenario/1`: `reader`, `setup`, `steps`, `assertions` (each an observation in a context and an expectation) and `named_assertion`. A key outside the schema, or a kind or argument outside the reader's vocabulary, is refused with every defect named (`remote_execution.scenario`) | R5.7's first row: nothing an assignment supplies runs as code |
| **Core holds no vocabulary.** The validator takes a `ScenarioVocabulary` value, and a provider ships its own as data. The fixture's reader is `fixture/1`. `roblox-studio/1` ships with the development profile (#3041) and the Studio adapter (#3039) | R4.6's isolation test allows a platform's name only in the skillset directories, the development profile's entry, the squad profiles, the adapter directory and the worker root's configuration section. #3044's first post put the vocabulary beside the capability contracts, which that test refuses |
| **The digest** is `sha256:` over the declaration's canonical text (sorted keys, no whitespace, UTF-8, NaN refused, and a repeated key refused rather than kept). The text names the reader, the setup, the steps and the expected values, so one digest freezes all four, as R3.7 asks | — |
| **The request carries the declaration.** `Scenario` gains `named_assertion` and `document`, and the wire requires both. A provider digests the text it was handed and refuses a difference, another reader, or a declaration it can't read, as `not_executed` (`handed_scenario_defects`). The handler reads the text from the candidate tree at the path the scenario was placed, so an edit made to the file after freezing reads `not_executed` at the provider | #3044's done-when: "A scenario edited after freezing is refused by the provider as `not_executed`" |
| **The request's revision is that of exactly what it stages**: `staged_revision(source_files)`, with no executable bit, since the wire carries text only. The handler took the workspace's revision id until now, which on a baseline overlay names another tree | the Spark lane's review of #3044's shape, point 2, and its correction |
| **One reading shape.** `models.records_document` writes the assertion-records artifact for every lane: the `side` (`baseline` or `candidate`), the revision, the paths left out of staging (`not_staged`), the scenario with its digest, named assertion and text, and one record per declared assertion. The handler stages text files and names every other path there | the Spark lane's review: a pass on a tree without its binary files must be visible to whoever reads it. Whether a non-empty `not_staged` blocks credit is #3039's to decide |
| **The baseline rule is one function**, `baseline_verdict`. It judges in this order: a gap blocks; then a named assertion that passes is refused to its author; then a precondition that fails is refused; else development may start. Campaign acceptance (#3053) calls the same function | the Spark lane's review, point 1 |
| **An observation of an instance that isn't there executes.** It observes `absent`, a value of its own, and is compared like any other. Only a setup that isn't established reads `setup_failed` | without it, every feature not yet built would read not executed on the baseline, and block, instead of failing |
| **The fixture provider runs `fixture/declared_scenario`**, which reads a staged `.fixture/world.json`, in place of `fixture/staged_files`. Its hold for the lease rehearsal stays | every scenario is now a declaration, which `staged_files`' paths-as-assertions were not. Nothing outside the tests named it |

**Rows of the earlier shape.** A stored request without `named_assertion` and `document` raises when it is read
back, as R5.6 records for `task_id`. Only rehearsal rows are of that shape, all settled, on the MacBook's deploy and
the Spark's.

**Part 2, still to build:**
- the change request's scenario criterion (`Criterion.scenario`, `SurfaceKind.scenario`), validated when it is
  stored, and placed at `.squadops/scenarios/<criterion>.json`;
- `operation_scenario` at plan expansion, with one operation task per scenario criterion;
- the baseline step before development, which keeps its reading as a cycle artifact;
- the plan gate's view of each assertion's observation.


## R5.9 The frozen scenario, part 2: the vocabulary's source and the scenario criterion (2026-11-11)

**Ruled:** part 2's design was posted on #3044 (2026-11-11, comment 6806301917) after a survey of the seams, under
the owner's "go with your recommendations and merge as you need". Part 2 ships in several PRs, and this
section grows with them.

**What changed, with the evidence for each:**

| change | evidence |
|---|---|
| **The vocabulary a scenario is frozen against is the supplier's kept one.** It is a skill's `scenario_vocabulary.json` (SIP-0116 §17g), read from the cycle's kept copy for the skillset its record names as a remote operation's supplier. The runtime puts it on the proposal's input (`scenario_vocabulary`), and the rails read it from there. Two operation suppliers with different vocabularies are refused | R5.8 left the vocabulary's source to part 2. No development-profile or contract field can carry provider data, and R4.6 allows a platform's name in a skillset directory |
| **A scenario criterion** is `surface_kind: scenario`, with its declaration in `scenario`. Its surface is the path its named assertion observes, and its declaration's `scenario_id` is the criterion's id. It exists only on a repository-backed increment | the plan gate shows a reviewer the surface as the criterion's observed effect (R5.7's first row) |
| **Refusals.** A scenario criterion is refused as `scenario_unverifiable` when the cycle keeps no vocabulary. It is refused as `scenario_outside_vocabulary` when the reader can't run its declaration, when it names another criterion's id, or when its surface isn't its named assertion's path | — |
| **It is placed by the framework** at `.squadops/scenarios/criterion_<id>.json`. No runner places it, since none runs it. Its file is named for its criterion, as every placed criterion file is (§24cj). The load-time placement check refuses a scenario anywhere else, or anything else at that path | R5.8 named the file `<criterion>.json`. The placement rule names each criterion's file by its id |
| **One resolver names the operation a scenario runs under**: `capabilities.operation_supply.scenario_operation(record, catalog)`. It reads the one contract the cycle's record offers that runs an operation in `play` mode, with its supplier, and that supplier's one tool from the catalog, checked against the recorded digest. None or more than one is refused, never chosen between. Plan expansion's step, the baseline step, the handler and Campaign delivery each call it (#3067) | the Spark lane's review: three seams each resolving a scenario's tool could disagree about which provider runs it |
| **The declaration is the framework's file.** It is derived from the approved change request wherever it is needed (`placed_scenarios`), as page loaders are (#2799). It is laid over the squad's change at delivery (`placed_framework_files`), so the candidate Campaign acceptance reads holds it as frozen. It is left out of everything that holds a qa suite to a file: the planner's criterion index, the gate's criterion-file rule and the head check (`suite_criterion_files`). It is also left out of the footprint a planner is shown. A task that names it is refused at the plan gate (`validate_increment_scenario_files`) | a squad's copy would be discarded at delivery unread; a qa task held to writing it would block every plan |
| **Plan expansion appends one operation step per scenario criterion** (`task_plan.ScenarioOperationStep`), after the plan's body has built the candidate. It runs under the operation `scenario_operation` names, with the criterion's `operation_scenario` (its id, digest, declared assertions, named assertion, placed path and canonical text) and the plan's implementation surface for a repair. A request whose scenarios no supplier can run stops plan expansion by name | the planner model authors plan tasks, and nothing would make it write exactly one operation task per criterion |
| **The step's workspace holds the framework's declaration.** At dispatch, the operation's tree has the declaration laid in from its `operation_scenario` over whatever the vault holds at that path, and its revision is cut after that | the vault holds only the squad's files, and a squad's copy at that path is never the frozen one |
| **The baseline step** (`execution/scenario_baseline.py`) runs before an increment's implementation run dispatches anything, and a resumed run skips it. Each scenario its plan plays is read on the baseline-evaluator overlay delivery's acceptance judges (`baseline_scenario_overlay`, #3072). The read goes through the runtime's port under `acceptance_task_id(..., BASELINE)`, and the reading is kept as the cycle's `remote_operation_assertions` (side `baseline`) | R5.7's second row: the named assertion must execute and fail on the accepted baseline before development starts. One overlay for both lanes, so delivery can credit the reading (#3053) |
| **The step's endings** use what the Campaign already reads. `may_start` for every scenario dispatches development. A named assertion that already passes, or a failed precondition, ends the run `criteria_not_checkable`: the Campaign abandons the increment for a new proposal (row 19), so the scenario is refused to its author. Anything not read ends it `infrastructure_failed` with the reason, and it is retried until #3045's relaunch budget takes it over. A refusal outranks a gap. A pass isn't recorded as met | the owner's §24do ruling: a criterion passing where the work hasn't been done says it proved nothing about the work, never that the behaviour exists |
| **The reviewer's view.** A proposal whose request names scenarios also emits `scenario_review.md` (`change_request.scenario_review`): for each scenario criterion, its claim, its reader, setup and steps, and a table of each assertion's observation, context and expectation, with the named one marked. It is derived from the request and never stored in it, so the ruled document and its hash are unchanged | #3044: what a scenario observes is reviewed when the increment is ruled on. An observation must read the player-facing effect, and the stored YAML doesn't make that reviewable at a glance |

**Part 2 is complete with this row,** and #3044 closes. Every item of its done-when list is met: the wiring test at plan expansion (#3070), a pass on the baseline refused to its author and an unread baseline holding development (#3073), an edited scenario refused by the provider (#3058), and a scenario outside the vocabulary refused when frozen (#3066).

**For #3041.** A planner isn't offered a remote operation until the offered-contracts prompt asset exists
(SIP-0116 §17c). When #3041 writes that asset, it says that a scenario criterion's operation is the
framework's step, so a planner writes none.

Campaign acceptance's runner side is the Spark lane's (#3053).

**No proposal can carry a scenario criterion yet:** no skillset ships a vocabulary, so every one is refused as
unverifiable until those land.

## R5.10 An increment blocked only for want of a worker is retried, never repaired: #3045, part A as built (2026-11-15)

**What changed.** A delivery that can't read a scenario because no worker took its operation used to read
`blocked_unverified` like any other unread gap. The Campaign then repaired it (SIP-0109 §10 row 8), rebuilding a
candidate nothing had faulted and spending the increment's repairs on an outage. Now:

| Point | As built | Why |
|---|---|---|
| **Availability is a fact on the result, never prose.** `RemoteOperationResult.unavailable` means no worker took the operation. It is set only by a requester, from three structured facts: the registry's `NoWorker` (`RegistryRemoteExecution`); the route's `ERROR_NO_WORKER` (`RuntimeApiRemoteExecution`); and the requester's own wait, when its cancel settled an operation no worker had claimed (`waiting.await_result`). It is never set on a result a worker returned | the decision a hearing takes on it must not rest on a reason's words |
| **Left out on purpose: a worker that claimed the operation and went silent.** Its lease lapsing reads `interrupted`, whether it ran is unknown, and it isn't flagged. So it still goes to repair. It is an outage too, but a different fact, and the conservative choice is to leave it with the work's routing | the MacBook lane's review of the plan, point 2 |
| **Every reading's document carries the key** (`records_document`), so "not flagged" is read, not inferred. A reading kept before the key reads as not flagged (`reading_unavailable`), and keeps the routing it had then | the MacBook lane's review, point 1 |
| **Delivery records one fact for the hearing.** A scenario's `Discrimination` or `FrozenResult` is flagged when it is unread only because a side's reading was taken by no worker. The evaluation's `blocked_only_by_availability` is true when it is `blocked_unverified` and every gap that blocks it is so flagged. A missing bundle, a route not rendered, or a runner with no test-id reader beside the outage leaves it false. A failure beside the outage rejects, as before | the shortcut is taken only when building again can change nothing |
| **The hearing retries it** (`EndedCycle.blocked_only_by_availability`, read from the stored evaluation; absent reads false). It takes rows 10 and 11, the rows of a run that failed outside the work: a retry while `max_retry_cycles_per_increment` lasts, then escalation. The retries are counted on the increment across its launches (`derive_counters`), so nothing resets them | #3045's budget, persisted per logical increment. SIP-0109 §10's rows are unchanged; the input that reaches rows 10 and 11 is widened |
| **At dispatch nothing changes.** #3036's `worker_unavailable` ends the run `infrastructure_failed`, which reads as the environment, so rows 10 and 11 already apply. So does the baseline step's blocked ending | |

**The evidence.** `test_machinery_campaign`: a worker that is there at every launch and gone at every reading. The
Campaign takes rows 5, 10 and 11, launches an increment and one retry, no repair, and escalates. Both evaluations
read `blocked_only_by_availability`. Making the hearing ignore the flag, or the requester not set it, fails that
test. The decisions on mixed gaps are `test_retry_for_want_of_a_worker`.

**Who ruled it.** The shape was agreed with the MacBook lane on 2026-11-12 (relaunch only when every gap is
availability, never read from prose). It was reviewed again on 2026-11-15, with the three points above.

**What remained for #3045 (part B)** is R5.12.

## R5.11 The Studio first slice as built: the adapter's read side, and the isolation test (2026-11-14)

The 2.8 plan §5 confirmed the first slice: read-only, on `z_tower-ascension` only, with nothing published, as an early
read on the Studio gate. Its scope was posted on #3039 before the build.

**What Studio 0.747 showed (read on `ta-copy.rbxl`, 2026-11-14):**
- **The live `tools/list` has 38 tools,** as S1 recorded. 18 are marked read-only. `http_get` and `search_asset` are
  among them, and both reach outside Studio, so the allow-list is named, never derived from the marks.
- **`search_game_tree` stops three levels down by default** and summarizes the rest (`unexploredChildCount`).
- **`inspect_instance` answers a miss as a success** (`isError: false`, text `Error: …`).
- **`PlaceId` is out of the read-only tools' reach:** the DataModel can't be inspected through them.
- **`script_read` returns the source exactly:** its numbered lines, rejoined with newlines, are the file byte for
  byte. A range past the end carries a note giving the length, and a range starting past it is an error.

**As built** (`adapters/remote_execution/game_dev_roblox_studio/`):

| R3.6 / §2.6 says | the first slice |
|---|---|
| a deadline on every call | every JSON-RPC call to `StudioMCP` has one, and the adapter starts that program itself |
| deny-by-default tools, counted against a live `tools/list` | the allow-list is `list_roblox_studios`, `get_studio_state`, `search_game_tree`, `script_read` and `get_console_output`. Each must be offered and marked read-only, and any other tool is refused before it is sent. An answer that is an error, however it is marked, raises |
| exactly one connected Studio, `PlaceId` 0, its baseline digest matching the pin | **narrowed for reading:** exactly one Studio, in Edit mode, holding a place never saved to the cloud (`persistedToCloud: false`). `PlaceId` 0 and the baseline digest take `execute_luau`, which is the harness's (#3040) |
| paged read-back of the three folders, pages under 90,000 characters, a truncated page refused | every script in `ServerScriptService.Server`, `ReplicatedStorage.Shared` and `StarterPlayer.StarterPlayerScripts.Client`. A tree read with anything unexplored, or that fills its limit, is refused. Pages are read in line ranges; one that reaches 90,000 characters is read again in halves, and a single line that does is refused. The comparison with a manifest names each missing, extra, re-classed or changed script, and each file under a synced folder the provider doesn't place |
| the worker registers its provider version, its Studio version and its tool-schema digest | `tool_versions`: `roblox-studio` 1, Studio's version from the app bundle `StudioMCP` sits in, and `studio_tools` as the count and the schema digest |
| the four operations | **none is served yet.** Each is served once it is proved on the worker (§R2.4), so `run` answers `not_executed` and says so |

**The suffixes are the product's.** `z_tower-ascension` writes `.server.luau` for a Script, `.local.luau` for a
LocalScript and `.luau` for a ModuleScript. A file with any other suffix under a synced folder is named, not placed.

**The worker's configuration waits for the first served operation.** The registry refuses a worker that serves
nothing (`leasing.registration_errors`), so `provider: roblox-studio` is added to `WorkerConfig` and the factory with
the first operation. Until then the read side runs from `scripts/dev/studio_read_back.py`. The factory's line will be
the composition point, which R4.6's list doesn't name; that addition is recorded when it lands.

**The isolation test** (`tests/unit/architecture/test_platform_isolation.py`):
- **The names it confines** are `roblox` and `studiomcp`, in any case, across `src/`, `adapters/` and `config/`.
  `luau` is a language, so it isn't one of them.
- **They may appear only in R4.6's five places,** each named in the test with its reason. Three existing mentions
  were prose examples, and were rephrased neutrally.
- **The adapter's imports:** beyond the standard library and itself, it may import only:
  - its port (`squadops.ports.remote_execution`);
  - the types the port speaks: `squadops.remote_execution.models`, `squadops.remote_execution.workers` and
    `squadops.runtime.models`.

  That is R4.6's first draft of a capability pack provider's interface.

**The early read:** on the MacBook, against `ta-copy.rbxl`.
- Identity held, and Studio 0.747.0.7471481 registered with 38 tools.
- All 137 scripts read back in about 5 seconds, and match `z_tower-ascension`'s `src/` byte for byte.
- A manifest changed five ways had each change named.

**Left for the adapter's next parts:** the transaction under one lease; sync writes; play and capture; the baseline
digest; reset from the read-only file, and reopening Studio; `PlaceId` through the harness; serving the four
operations; the worker's configuration; and whether a non-empty `not_staged` blocks credit (R5.8).

**Who ruled.** The owner confirmed the slice (2026-11-11). Its as-built narrowing is the MacBook lane's, under the
owner's "go with your recommendations" (2026-11-12).

## R5.12 A launch refused only for want of a worker waits in `launch_blocked`: #3045, part B as built (2026-11-15)

**What changed.** A Campaign's launch whose cycle the create path refused because no worker could run a tool its
work requires escalated at once, like any other create refusal (SIP-0109 §24e item 5, #1971). That refusal is the
one a create can outgrow: the MacBook sleeps, and wakes. Now it waits, as a busy box does, and escalates only at the
policy's count:

| Point | As built | Why |
|---|---|---|
| **The refusal is read from codes, never the message.** `PreflightRejectedError` carries its blocking findings' codes (`codes`). The launch reads a refusal as availability-only when every code is `skillset_availability` (`AVAILABILITY_REFUSAL`, single-sourced beside the finding kinds in `skillset_coverage`). It raises `LaunchUnavailable`, a `LaunchRefused`. Any other code beside it keeps the immediate escalation | the same rule as R5.10: the decision rests on a structured fact |
| **The campaign waits in `launch_blocked`** with the intent pending. The row is the box's row shape, with refusal `worker_unavailable` (`LaunchRefusal.WORKER_UNAVAILABLE`), and its reason names the create path and the tool. The sweep's due attempt unblocks it, and the drain creates the cycle again, which reads the worker afresh through the create path's own availability check | no second reading of the registry beside the one creation already makes |
| **Its attempts are counted on the launch, not the episode** (`launch_blocking.unavailable_launch`). Each attempt unblocks the campaign before the create that refuses it, which ends the box's episode, so an episode's count would restart at every attempt and never escalate. So every such row for the launch since the owner last resumed counts. The attempt that reaches `launch_blocked_attempts` escalates, and the owner's resume starts the count afresh | the issue's own warning: a count an unblock resets never escalates |

The plan said each retry would re-read the worker through `no_worker_for`. As built, the create path's availability
check (#3036) is that read, made at each attempt's create, so the launcher reads no registry of its own.

**The evidence.** `test_machinery_campaign`, entered at the calibration record and the runtime's sweep
(`CampaignLaunchService.retry_blocked`):
- **A worker offline throughout:** attempts 1 and 2 wait in `launch_blocked`, attempt 3 escalates, and no cycle is
  created, nothing is dispatched, and no `launch_refused` row is written. After the owner's resume, the next attempt
  is 1 again.
- **A worker that comes back during the wait:** the next attempt creates the cycle, and the increment is accepted.

**These mutations fail those tests:** the launch escalating at once; the attempts counted per episode; the resume
not resetting the count.

**#3045 closes with this part.** Its done-when: a worker offline at launch waits in `launch_blocked` and escalates
with no increment spent (here). An operation no worker claims within its limit ends `not_executed`, and one
interrupted after play began ends `interrupted` (R5.6, with R5.10's flag). A worker there at every launch and gone
at every reading spends the retries and escalates (R5.10). No other gap is relaunched by this rule (R5.10).

## R5.13 Phase 2c as built: the `luau` runner and the Luau runner contract (#2906, 2026-11-15)

**What it is.** A Roblox game's headless Luau tests are run by a runner script in the product's own tree,
under Lune, Zune or Lute: `lune run tests/run.luau`. Run with one spec file's path after the script, it runs
that file alone. The derived profile reads such a check as a `luau` runner (contract 8, SIP-0112 H.31). Its
output is read by the `luau` findings reader, which reads **the Luau runner contract** below, so any Luau
product can conform.

**The runner and its loader are the product's,** not a skillset's. A skillset's files are shown to the model
(SIP-0116 §17f point 4), and the check must run the same with or without SquadOps. `z_tower-ascension` is synced
by Roblox's Script Sync, not Rojo, with `src/Server`, `src/Shared` and `src/Client` and the suffixes
`.server.luau`, `.local.luau` and `.luau`. #3042 adds its `tests/run.luau` and the instance-tree loader that maps
those folders for `require(script.Parent.X)`. #3041's `test-loader` skill teaches the squad to write tests
against that runner, as text. This replaces R4's table row that put the test loader in the skillset.

**The contract**, one line each, matched on the whole line:

| Line | Means | Read as |
|---|---|---|
| `PASS <file> > <name>` | the test ran and passed | counted. The summary's `passed` must equal the number of these lines |
| `FAIL <file> > <name> [assertion] <message>` | the test's own assert failed | key `FAILED <file> > <name>`, class `assertion`: the test's own failure |
| `FAIL <file> > <name> [error] <message>` | the test ran and something raised, the product's own code included | key `FAILED <file> > <name>`, class `error`: the test's own failure |
| `FAIL <file> > <name> [setup] <message>` | loading what it tests failed: a require of the module under test, or a before hook | key `ERROR <file> > <name>`, class `setup`, a setup class: it never discriminates |
| `FAIL <file> [setup] <message>` | the spec file itself failed to load | key `ERROR <file>`. None of its tests prints `PASS` |
| `Tests: <p> passed, <f> failed, <e> errored, <s> setup, <t> total` | the summary, exactly one | `collected` = t, `passed` = p |

- **Readable** at exit 0 and 1 when:
  - the `PASS` lines and the `[assertion]`, `[error]` and `[setup]` lines equal p, f, e and s;
  - p + f + e + s = t;
  - the exit is 1 exactly when something failed.
- **Anything else is unreadable, never clean.**
- **A line the contract doesn't name is left unread.** A test mustn't print a line shaped like one of these.
- **How a loader tells the three tags apart:** its `require` shim `pcall`s each module load and rethrows a
  failure as `error({kind = "setup", …})`, as do a spec file's own load and any before hook. The assert helper
  raises `{kind = "assertion", …}`. The runner `pcall`s each test: a table with a `kind` keeps it, and a string
  error is `error`. Luau keeps an error table intact through `pcall`, under Lune too.
- **`[error]` is the test's own failure,** as a non-setup exception is for pytest. A regression that makes the
  product's code raise must discriminate, so only `[setup]` is a setup class (`SETUP_CLASSES["luau"]`).

**What a `PASS` line does and doesn't give.** It makes the passed count honest: a summary whose passes no lines
name is unreadable. It doesn't make acceptance credit a pass by its id. As for pytest and vitest, a reading keeps
its failures by key and its counts, a criterion's test that fails on the baseline is credited on the candidate
by its absence from the candidate's failures, and `ran_every_test` requires the candidate's passes and failures
to cover every test it collected.

**frktest** names neither a failure's kind nor a passing test. So a project that declares it, in `pesde.toml`,
`wally.toml` or `.luaurc`, gets no reader. Its `no_test_id_reader` gap is disclosed, closed by a runner script
that prints this contract.

**Not built:** `lute check` and `lute lint` as a lint check with a findings reader (#2906's optional item 4).
Nothing reads engine behaviour headless. That stays with the worker (R3.6).

**Who ruled.** The contract was agreed between the lanes on 2026-11-15. The Spark lane proposed two tags. The
MacBook lane added `setup` as the third, so product code raising still discriminates, and required the `PASS`
lines. The placement is the 2.8 plan's decision 4.


## R5.14 In the first milestone an operation is the framework's step, and the plan gate refuses a planned one (2026-11-15)

**What changed.** `ImplementationPlan.validate_operation_tasks` refuses every plan task whose type runs an operation,
naming it: "runs an operation, which is the framework's step in this milestone: plan expansion appends one for each
scenario criterion, with its frozen scenario (SIP-0117 R5.9). Plan none". Both plan-gate seams already call it. It
replaces R4.4's two checks on a planned operation: no expected artifacts, and some task authoring source.

**Evidence.** R5.9 made a scenario criterion's operation the framework's step: plan expansion appends it with the
frozen scenario it plays. R4.3 says `sync_source`, `read_console` and `capture` aren't planned on their own in the
first milestone. A planned operation would reach dispatch with no scenario to play. Nothing planned one: the Spark
lane's harnesses use only the appended step (its reply, 2026-11-15). And no planner is shown an operation, since
SIP-0116 §17k re-places the offered-contracts fragment.

**When it changes again:** with the first milestone that plans an operation, together with the fragment that teaches
a planner its shape.

**Who ruled.** The MacBook lane, with the Spark lane's agreement (2026-11-15), under the owner's "go with your
recommendations" (2026-11-12).


## R5.15 Phase 2d, the sync as built: the harness's fixed programs, and the adapter's own sync (#3039, 2026-11-15)

**The harness's programs are files,** `adapters/remote_execution/game_dev_roblox_studio/harness/*.luau`, each named
by its digest (`harness.digests()`). D5 holds: `execute_luau` is never on the session's allow-list, and a session
opened for the harness reaches it only through `run_program`, which sends one of those files in the Edit datamodel.
- **Input is data, never code.** A program that takes input holds one `{{PAYLOAD}}` token. A call puts its input
  there as hex-encoded JSON, so the code sent is the file's text with only `0-9a-f` where the token was. A source
  file holding `]]`, a quote or Luau is written as text.
- **`identity`** reads `PlaceId`, `GameId`, Edit and running. R5.11 left `PlaceId` 0 to the harness, and this is
  it: a sync refuses before writing unless `PlaceId` and `GameId` are 0, Studio is in Edit, and no play is running.
- **`sync`** writes scripts with their classes and removes scripts. A script whose class changed becomes a new
  instance of the new class and keeps its children. A missing folder is made.

**The adapter's sync** (`place.sync`, `RobloxStudioRunner.sync`, D10):
- **What it writes:** only what differs from a read of the place: a missing script, changed text, or a changed class.
- **What it removes:** every script in the three folders the manifest doesn't hold.
- **Ordering:** writes go parents first and removes children first, in calls of at most 200,000 bytes of source.
- **Refused before anything is written:**
  - a manifest that drops a script it keeps a script inside;
  - a file under a synced folder the provider can't place;
  - a place that isn't a local one in Edit.
- **Confirmed by reading the place back whole.** A sync is done only when the read-back matches the manifest, and
  any difference is named. The program's own count is checked, and never taken as the confirmation.
- **Script Sync's `X/init.luau`** is the script `X`, and the other files in `X/` are its children. R5.11's mapping
  placed it as a script named `init` inside a folder `X`, where the game's `require(script.Parent.X)` would find a
  Folder. `X.luau` beside `X/init.luau` is two scripts with one name, and is refused.

**Evidence on the real place** (Studio 0.747, `ta-copy.rbxl`, `scripts/dev/studio_sync.py --round-trip`):
- **Identity** read `PlaceId` 0 and `GameId` 0, in Edit.
- **A changed tree** was synced in 12.0 s: one Shared module edited, one added (with `é`, `]]` and backslashes in its
  text), and one client module removed. It wrote 2, removed 1, and matched on read-back.
- **The repository's own `src/`** was synced back in 12.9 s, and `studio_read_back.py` then read 137 scripts with 0
  differences.

Nothing was saved and nothing was published.

**Not served yet.** `serves()` is still empty: `sync_source` is served once it is proved on the worker, a Studio
restart included (R2.4). The transaction, the non-script baseline, reset and reopening Studio, and play are #3039's
rest. The owner approved writing into the local `ta-copy.rbxl` on 2026-11-15.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-12) and their approval of
writes to the local copy (2026-11-15).

## R5.16 Phase 2d, the place's state as built: the baseline, the script marks and the frame around play (#3039, 2026-11-15)

**The non-script baseline is the harness's `baseline` program.** It reads only.
- **The lines:** it walks the place's services and writes one line per instance: its path, its class, its attributes,
  its CollectionService tags, and the properties a stated set names for the classes it is. Examples are a part's
  `CFrame`, `Size` and `Material`; a light's `Brightness`; a joint's `Part0` and `Part1` as paths; a `ValueBase`'s
  `Value`; a GUI object's layout; and a sound's id. Numbers are written to nine significant digits.
- **Exclusions,** each for its reason:
  - Scripts outside the three synced folders carry their whole source.
  - The synced folders' contents are left to the script read-back, which covers them whole.
  - Camera instances are left out, because Studio moves the camera with the viewport.
  - Terrain's voxels are left out, because no property reads them.
- **Pages:** the lines are sorted, kept in `_G` under a snapshot id, and paged back in pages of at most 40,000
  characters. The worker digests them. A total that moves between pages, or a page that doesn't advance, is
  refused. The snapshot is released however the read ends.
- **`baseline_changes`** names each instance that appeared, went or changed, with each changed field's old and new
  value. "The place changed" alone isn't enough to act on.

**The script marks are the harness's `script_marks` program.** It names every script in the three synced folders
that carries attributes or tags. This is #3042's eligibility rule, placed at the worker: Script Sync's files can't
carry either, so the tree read at creation can't show them (SIP-0118 R5.3).

**Play:**
- `start_stop_play` is a control tool, not marked read-only. So it is named in the session's `CONTROL_TOOLS` and
  allowed only to a session opened for the harness. A harness session requires both it and `execute_luau` offered.
- Each start and stop waits, under a deadline, until Studio reports Play or Edit.

**`RobloxStudioRunner.play_round`** is the frame `play_scenario` will run inside:
1. Confirm an unpublished local place in Edit.
2. Refuse marked scripts before play.
3. Take the baseline.
4. Start play, then stop it.
5. Take the baseline again.
6. Refuse any change, naming it.

**Evidence on the real place** (Studio 0.747, `ta-copy.rbxl`):
- **Stable:** the baseline read 22,852 instances (S1 counted 22,840) and 10.5 million characters, in 266 pages of
  about 19 s. Two reads gave the same digest, and no property was unreadable.
- **Sensitive:** a scratch program moved `Workspace/Baseplate` by 0.01 studs. The comparison named that one instance
  and its `CFrame`. Moving it back restored the original baseline exactly.
- **A whole round held:** `scripts/dev/studio_play_round.py` started play (about 4 s), stopped it, and held 22,852
  instances with one digest before and after. It took 42.8 s.

Nothing was saved and nothing was published.

**Still #3039's:**
- the transaction under one lease;
- reset from `ta-copy.pristine.rbxl` with Studio reopened and no person involved;
- the four operations served, once each is proved across a Studio restart;
- editor edits returned as a revision;
- the worker's configuration, with its provider found the way the runtime finds `eligibility.AUTHORITY` (R4.6).

**Who ruled.** The MacBook lane, under the owner's "go ahead with #3039" (2026-11-15) and their approval of writes to
the local copy.

## R5.17 Phase 2d, the reset as built: the place restored, and Studio reopened with no person involved (#3039, 2026-11-15)

**`RobloxStudioRunner.reset()`** answers R3.6's open item: "reopening Studio on that file without a person is phase
2d's to prove". The worker is configured with `PlaceFiles`:
- the place file Studio opens;
- the read-only baseline file;
- the baseline file's pinned sha256;
- the pinned non-script baseline digest (R5.16) the reopened place must hold.

**The steps, each refusing when it can't be done safely:**
1. **The baseline file must match its pin,** or nothing is touched.
2. **Only its own Studio is quit.** That means exactly one Studio process, whose MCP server reports exactly the place
   file. More than one, a Studio holding another file, or one whose server doesn't answer is refused, and a person is
   needed. A Studio showing a save prompt ignores a quit, so the reset asks first and kills only when it won't go.
3. **Studio's lock is removed only when the process it names is gone.** A lock held by a running process, or one
   naming no process, is refused, since opening the place twice would let one save overwrite the other.
4. **The baseline is copied in whole:** staged, made writable for Studio, and renamed into place, then checked against
   its pin.
5. **Studio is reopened** (`open -a`). The reopened place must come back as the place file, as an unpublished local
   place in Edit, holding the pinned non-script baseline.

**A runner given no place files refuses to reset.** The first slice's reset only confirmed identity, a no-op the
worker would have read as a place ready for the next transaction.

**`StudioApp`** is what the reset asks of the Mac: process ids, liveness, quit or kill, and open. `MacStudioApp`
(`pgrep -x`, a signal, `open -a`) is the real one, and a test stands in for it. The module is `studio_app.py`, marked
`# Platform: dev-mac`.

**Found live, and fixed:** `StudioMCP` lists no Studio for its first seconds. A reset that read the first answer
refused to quit the Studio it was resetting. `place.connected_studios` now polls, as `identity` did, and both use it.

**Evidence on the real place** (Studio 0.747, with the owner's approval of 2026-11-15):
- **The first live reset was done by hand:** SIGTERM was ignored, so it took SIGKILL. A stale lock was removed, the
  pristine file copied in and Studio reopened. MCP saw the place in Edit within 2 s under a new Studio id, and no
  dialog appeared.
- **The adapter's reset:**
  - **Setup:** the Baseplate was first moved 0.01 studs, so the baseline read `3ccc8c0f…`.
  - **The run:** `scripts/dev/studio_reset.py` quit Studio, restored the file and reopened it, holding the pinned
    `354636ad…`, in 27.0 s.
- **On the restarted Studio:**
  - the tool list was unchanged (38 tools, schema digest `1ba499d8…`);
  - a read-back gave 0 differences against `src/`;
  - a sync round trip wrote 2 and removed 1, then restored them;
  - a play round held 22,852 instances.

The place file overwritten by the first reset was kept: it was last saved during S1, and its sha256 is `afebe669…`.

**Still #3039's:**
- the transaction under one lease;
- the four operations served, each with its worker configuration. The provider will be found the way the runtime finds
  `eligibility.AUTHORITY` (R4.6);
- editor edits returned as a revision.

`play_scenario` serves once #3040's harness executes a scenario.

**Who ruled.** The owner approved the force-quit and reopening on 2026-11-15 ("Yes, now"). The design is the
MacBook lane's, under "go ahead with #3039".

## R5.18 Phase 2e as built: the scenario executor, its records, and Studio in front (#3040, 2026-11-15)

**`RobloxStudioRunner.run` serves `roblox-studio/play_scenario`** as one transaction:
1. the handed scenario checked against its frozen digest and the `roblox-studio/1` vocabulary;
2. every candidate file checked as one the adapter places;
3. Studio checked as the app in front;
4. identity, sync and the script-marks check;
5. the non-script baseline;
6. play started, then the scenario's setup, steps and assertions;
7. play stopped in a `finally`;
8. the baseline read again.

Anything before play ends `not_executed` with its reason, and so does a place whose non-script state moved through
play. A session that fails after play began ends `interrupted`.

**Where R3.7 is narrowed or changed, with the evidence:**

| R3.7 says | As built | Evidence |
|---|---|---|
| the harness emits one structured record per assertion, and S1 showed the console as its channel | **The channel is the `observe` program's answer, never the console.** Each observation runs the fixed `observe` program (R5.15's mechanism, with a hex payload) in the context's datamodel, Server or Client. It answers exactly one of `value`, `absent`, `unsupported`, `unreadable` or `wrong_context`. The adapter builds the record from that answer. Console text is kept as evidence and never read for an outcome, so a line from an earlier session can't be read either | a value returned by a call can't be confused with another session's line. Printing and parsing console lines would add a channel and a nonce for nothing |
| each record carries the play-session id and the source revision | **Each record carries its assertion id, outcome, observed and expected values, and context.** The play-session id (a fresh one per transaction) and the source revision are on the result's `ran_with` and in `play_log.json`, once per run | one transaction is one session and one revision |
| the execution context: server or client, and which client | **One client:** `@player` names the session's one player, `LocalPlayer` on the client and the only player on the server. More than one player reads `missing` | Studio's play session has one client |
| `wrong_context` | **The program checks `RunService` against the context it was sent for.** No correct declaration produces `wrong_context`, since the adapter maps each context to its datamodel. It is the guard against that mapping going wrong | produced live by swapping the two datamodels on the real path (below) |
| a game with a title screen passes it in every scenario's setup | **The scenario's author declares it,** with `wait_until` and `click_gui`, and the reviewer sees it in `scenario_review.md` (R5.9). A setup that can't pass it makes every assertion read `setup_failed`. The executor doesn't require it of a scenario, since a game with no title screen has none | The first played product's scenarios pass its title screen this way |
| — | **The vocabulary as executed:** `click_gui` moves the mouse to the object and presses and releases it, in one call, after checking that the object is shown. `hold_key` holds a key down for its seconds. `move_to` navigates and waits until the character is within 1 stud. `wait_until` polls. A setup that can't be done, or a setup `wait_until` that isn't met, makes every assertion `setup_failed`. A step that can't be done does too. A step's `wait_until` that isn't met doesn't stop the scenario | Studio's one-step click never answered. A hidden button takes a click and does nothing, which would read as done |
| — | **Studio must be the app in front.** A scenario with any input action (`click_gui`, `hold_key`, `move_to`) is refused before anything syncs unless a Studio process is in front (`StudioApp.frontmost`, `lsappinfo` on the Mac). The refusal also covers no app in front, and a front that can't be read | **found live:** with Terminal in front, the click hung three times at 60 s. With Studio clicked to the front, it passed at once, twice running. Keys and navigation answered with Studio behind, and whether they took effect wasn't established, so they're held to the same rule |
| — | **The session player's account name is never returned.** It is read once per run and replaced by `@player` in every record and in the evidence. When it can't be read, the run ends `interrupted` with no records and no evidence | whoever is signed in to Studio is the player, and the console names them. The evidence goes into Releases |

**Evidence on the real game.** Studio 0.747, `z_tower-ascension` at `0beaac09`, Studio in front, about 55 s per run
(`scripts/dev/studio_play_scenario.py`):
- **passed:** the title gone, Energy 50 on the server and the HUD shown on the client all passed, on two separate runs.
- **failed:** the same scenario expecting Energy 49 failed only that assertion, observing 50.
- **missing:** an assertion on `Nowhere.Thing`, a path that starts at no service.
- **unsupported_input:** an assertion on `Player.NoSuchProperty`.
- **setup_failed:** a click on a button that isn't there made all three assertions `setup_failed`, and the log names
  the setup action.
- **wrong_context:** every assertion, with the two datamodels swapped after setup on the real path.
- **refused before play:** a `teleport` action was refused as outside `roblox-studio/1`, and Studio wasn't touched.

No run printed the player's name. Each one left the place's non-script baseline unchanged.

**Still to do:**
- **R5.9's vocabulary source:** the vocabulary file ships as a skill's `scenario_vocabulary.json` in #3041's QA
  skillset (#3105), held equal to the adapter's;
- **#3039:** the worker's configuration, the provider found by discovery, and the run on the Mac's worker, where
  Studio in front is part of the run window (#3046).

**Who ruled.** The MacBook lane built it under the owner's "go ahead with #3040" (2026-11-15). The owner brought Studio
to the front for the live check.

## R5.19 Phase 2d, the worker's side as built: settings, discovery, the proved-on pins and one operation (#3039, 2026-11-15)

**The worker creates the `roblox-studio` runner from its own section.** `WorkerConfig` takes `provider:
roblox-studio` and the provider's seven settings, `SQUADOPS__WORKER__ROBLOX_STUDIO_*`:
- `MCP`, `PLACE_FILE` and `BASELINE_FILE`;
- `BASELINE_SHA256` and `BASELINE_DIGEST` (R5.17's pins);
- `PROVED_VERSION` and `PROVED_TOOLS`.

Each is required for that provider and refused for any other (`PROVIDER_SETTINGS`), so a setting the worker would
ignore can't read as configured. A file that isn't there stops the worker before it registers.

**The provider is found, never named, outside its directory (R4.6).** `create_operation_runner` takes the provider
and its settings, and finds the one provider package whose `worker.PROVIDER` matches. That package's
`worker.create_runner(settings)` builds the runner. This is the way `create_tool_authorities` finds
`eligibility.AUTHORITY`. None, or two, is refused, naming the providers found. A test holds the adapter's list of
settings equal to the schema's.

**What each claim confirms, beyond R5.18's transaction:**

| check | as built | why |
|---|---|---|
| **the Studio it was proved on (R2.4)** | Studio's version and its tool list (`<count>:<schema digest>`) are held to `PROVED_VERSION` and `PROVED_TOOLS`. Another reads `not_executed` before any write. A runner given no pins runs nothing | Studio updates itself unasked. `ToolCheck` was built for this comparison, and nothing made it until now |
| **the place's pinned baseline (R3.6's bindings)** | before sync, the place's non-script baseline is read and held to its pin. A place that drifted is reset (R5.17) and the transaction begun again once, with every check run again, Studio in front included. A reset that fails, or a place still drifted, reads `not_executed` with both reasons | the worker resets its tool only after an `interrupted` run or an unknown state. Without this, a drifted place would refuse every claim until a person stepped in |
| **the scripts after play (R3.6)** | after stop, the synced folders are read back and held to the manifest. A script changed in Studio during the run fails it as `not_executed`, naming the script | "a script that changes during a QA transaction fails it" |

**The lease.** The worker's loop already holds one lease across the runner's `run` and renews it while the call runs
(R5.5). A cancel stops the call, play is stopped in the transaction's `finally`, and the tool is reset. So the
transaction is under one lease because it is one call.

**One operation is served: `play_scenario`.** This narrows R3.6's four typed operations and withdraws R5.15's "`sync_source`
is served once it is proved":
- **`sync_source` and `read_console` are steps of `play_scenario`** (R4.3), and every request carries a scenario;
- **nothing dispatches an operation on its own** in the first milestone: R5.14's plan gate refuses a planned one;
- **`capture`** is supplementary evidence (R3.6), and #3049 keeps captures out of 2.8's acceptance evidence.

Serving an operation nothing can ask for would register a mode with no proof behind it. **When it changes:** with the
first milestone that plans an operation of its own (R5.14).

**Editor edits returned as a revision (R2.7) wait for an operation that edits.** In this milestone `execute_luau` runs
only the harness's fixed programs, so nothing SquadOps runs makes an editor edit. Any edit found is someone else's,
and it fails the run (above). Returning edits as revision B, through `apply_workspace_patch`, belongs with the first
operation that edits in Studio.

**R3.6's "unattended, including with Studio behind other windows" is narrowed** by R5.18. Observations, sync and
play run with Studio behind other windows. Studio's input tools act only on a Studio in front.

**Evidence on the real Studio** (0.747.0.7471481, `z_tower-ascension`, the runner built from the worker's settings by
`scripts/dev/studio_play_scenario.py`):
- a click scenario with another app in front was refused in 0.0 s, naming the process in front;
- an input-free scenario passed both its assertions, through the proof check, the pinned baseline and the read-back
  after play, in 78 s;
- a wrong `PROVED_VERSION` was refused in 0.5 s, before any write.

**Still #3039's:** the live run on the Mac's worker, registered with the Spark and claiming `play_scenario`,
including after a Studio restart with no person involved (its done-when).

**Who ruled.** The MacBook lane, under the owner's "go ahead with #3039" and their "yes" to this piece (2026-11-15).

## R5.20 Phase 2d proved on the worker, across a Studio restart with no person involved (#3039, 2026-11-16)

**What changed.** #3039's done-when ("each operation is proved on the worker, including after a Studio restart with no
person involved", R2.4) is met for the one operation R5.19 serves, `play_scenario`. The worker's registration with the
Spark's runtime moves to #3046, the worker as a service on the MacBook, which already registers with the target
runtime as its done-when.

**The proof:** `scripts/dev/studio_worker_proof.py`.
- **The worker's own loop** (`Worker.serve`, the call `worker_main` makes) runs the runner its package creates from the
  worker's settings (`SQUADOPS__WORKER__ROBLOX_STUDIO_*`).
- **The runtime** is the real `WorkerRegistry` over its memory store, in the same process. It is called as the worker's
  HTTP client calls the routes, so the enqueue, claim, lease, cancel and fenced submit are the registry's own.

**Evidence on the real Studio** (0.747.0.7471481, `z_tower-ascension`, 2026-11-16). The scenario clicks the title
screen's Play button, then reads three assertions: the title gone (client), Energy 50 (server) and the HUD shown
(client).
- **Registration:** the worker registered `roblox-studio/play_scenario`, its Studio version and its tool-list digest.
- **Round 1:** the operation was claimed in 2 s and completed in 85 s, and each of the three assertions passed.
- **Round 2:** the operation was cancelled after 20 s of play.
  - The worker saw the cancel at its next lease renewal, 30 s after the claim. It stopped the run and reset its tool.
    Studio was quit, the place restored from its baseline file and Studio reopened, in 32 s, with no person involved.
  - The operation was submitted `interrupted` and accepted.
  - Studio's process changed from 31620 to 87522, and the place file's sha256 equals the baseline's again.
- **Round 3, on the reopened Studio:** the operation was claimed in 3 s and completed in 82 s, and each of the three
  assertions passed.
  - The reopened Studio came to the front by itself, so the click's front check (R5.18) passed with nobody at the Mac.

**What this evidence leaves to other rows:**
- **#3046:** the worker against the Spark's runtime, over its HTTP client and the tailnet. PR #3027's wiring test runs
  the same loop over HTTP against the real routes, on one machine.
- **#3041 and #3105:** an operation queued by a cycle. Only an agent's own task can queue one
  (`operations:request`), so it needs a cycle on the Roblox development profile with a scenario criterion.
- **#3046:** the worker running as a service.

**Who ruled.** The MacBook lane, under the owner's "go ahead with #3039" and their go-ahead for this proof, including
the Studio restart (2026-11-15).

## R5.21 Re-qualification after a Studio update as built: the record is the pin (#3048, 2026-11-16)

**What changed.** R5.19 pinned the worker to the Studio it was proved on with two settings, `PROVED_VERSION` and
`PROVED_TOOLS`. Studio updates itself, so after an update every claim read `not_executed` (R2.4) until someone edited
those settings by hand. R5.7 rules that a recorded run moves the pin, never a hand edit. So the two settings are
replaced by one, `SQUADOPS__WORKER__ROBLOX_STUDIO_QUALIFICATIONS`: the directory of the worker's qualification
records.

**The run** (`scripts/dev/studio_requalify.py`, `qualification.requalify`), on the Studio the Mac runs now:
1. The live Studio's version and its tool list are read.
2. The qualification scenario is played with Studio held to exactly those.
3. The place is reset: Studio is quit, the place restored and Studio reopened (R5.17).
4. The scenario is played again.

It passes when both plays complete with every assertion passed and the reset succeeds. A step that fails ends the run.

**The record** is one JSON document per run, passed or failed. It names:
- the Studio version, the tool list (`<count>:<schema digest>`) and the tool names;
- the record it would replace, and the tools added and removed since then;
- the scenario's digest and the source revision played;
- each step's outcome, and the first failing step by name.

Records carry assertion ids and outcomes only, so the player's account appears in none.

**The pin.**
- **Which record:** the newest passing record for this provider version. A failed run leaves the pin where it was.
- **When it's read:** at each claim, so the claim after a passing re-qualification runs with no restart.
- **Recorded with each result:** each result's `ran_with` names the record (`qualified_by`).

**What is refused, by name, before any tool is called:**
- no passing record;
- a record that can't be read. Skipping it could pin an older record over a newer one;
- a record whose body doesn't match its own digest, because it was edited after it was recorded.

**Studio is used by one process at a time.** A re-qualification holds a lock file in the same directory for its
whole run.
- **A claim that finds it held** reads `not_executed`.
- **A worker's reset that finds it held** raises, and the worker tries again at its next claim (R5.5).
- **A re-qualification started during a claim** is refused, and nothing is recorded.

**R5.7's "the provider's four operations" is read as the operation R5.19 serves:** `play_scenario`, whose transaction
includes the sync and the console read, plus the reset.

**Evidence on the real Studio** (0.747.0.7471481, `z_tower-ascension`, 2026-11-16, with an input-free scenario while
the Mac was locked):
- **No record yet:** a play was refused in 0.0 s: "no passing qualification of roblox-studio 1 is recorded …
  re-qualify".
- **The re-qualification passed in 191 s.** Both plays passed both assertions. The reset quit and reopened Studio,
  and its process changed from 87522 to 4514. The record pins `38:1ba499d8…`, the tool list R5.19 was proved on.
- **The next play read its pin from that record** and passed both assertions, in 76.5 s.

**What it doesn't show live.** Studio didn't update during the run, so the version-mismatch refusal after an update
is shown by the tests over the stand-in. R5.19 showed that refusal live, for a wrong pinned version, in 0.5 s.

**Who ruled.** The MacBook lane, under the owner's "go on 3049 and 3048" (2026-11-16).

## R5.22 Payload limits as built: measured on the real tree, and set with the product's own (#3049, 2026-11-16)

**What prompted the change in plan.** Measuring for #3049 found that a source-backed run refuses z_tower-ascension
at checkout, before any request is built: 2,298 KB of source and config against a 384 KB cap (#3118). A request
limit set below whatever cap replaced it would refuse at the worker's port a tree the run carries whole. The owner
placed #3118 in 2.8 with #3049 (2026-11-16: "put 3118 in 2.8 with 3049"). SIP-0112 H.32 records the cap and the
resolution's limit.

**The measurements** (z_tower-ascension at `0beaac0`, 2026-11-16):

| what | size |
|---|---|
| the whole tree as staged: 234 text files, as a request on the wire | 3,059,816 bytes |
| the same request stored as JSONB in Postgres, after compression | 1,255,666 bytes |
| `src/` alone: 137 files, as a request on the wire | 1,855,801 bytes |
| `src/` alone, stored in Postgres | 696,552 bytes |

The registry rewrites an operation's row, request included, at each lease renewal (every 15 s).

On the real Studio, a play's evidence items were 197 bytes (`play_log.json`) and 6,936 bytes (`console.txt`), and
the whole result 8,216 bytes on the wire. The runner keeps at most 20,000 characters of console.

**The limits:**
- **The request:** its staged tree may hold up to 4 MiB in UTF-8 (`REQUEST_TREE_LIMIT_BYTES`). That is the
  resolution's limit, held equal by a test. The executor holds the tree it stages, with the scenario's file in it,
  to the same limit, so a tree it passes is never refused at the port.
- **Each evidence item:** up to 256 KiB (`EVIDENCE_ITEM_LIMIT_BYTES`), about three times the console's largest
  possible tail.

**Refused by name, and nothing truncated:**
- **At the port.** Both ports refuse a request past the limit before anything is queued or sent. It reads
  `not_executed` with its size, the limit and its three largest files, and it isn't flagged as no worker being
  available.
- **At the worker.** A result with an item past the limit is settled `not_executed`, naming the item. Its
  records aren't returned without the evidence they rest on, and the item never reaches the operation's row.
- **When the handler reads a result,** `result_defects` names an item past the limit, for a provider that isn't
  this worker's.

**Captures stay outside 2.8's acceptance evidence**, as ruled. No binary evidence path is built.

**Not measured here:** a claim's time over the tailnet. That needs the worker registered with the Spark, which is
#3046's.

**Who ruled.** The owner: "go on 3049 and 3048", then "put 3118 in 2.8 with 3049" (2026-11-16). The limits are the
MacBook lane's, from the measurements.

## R5.23 The worker as a service on the MacBook as built, and what a restart needs (#3046, 2026-11-16)

**The service.** The worker runs as the per-user LaunchAgent `xyz.backspring.squadops.worker`, named to the owner
before it was installed. It is a user agent, not a system daemon, because Studio needs the user's session.
- **When it runs:** launchd starts it at login, and again 30 s after it exits.
- **The network:** it connects outward only and opens no listener.
- **Installing it:** `scripts/dev/worker_service.py install --env-file <file>` reads the worker's settings from one
  env file, strictly. It refuses:
  - a setting outside the worker's section and the secrets provider's;
  - a key given twice;
  - a quoted value;
  - a client secret written in, since the agent's document is plain text under `~/Library/LaunchAgents`;
  - any secrets provider but `file`;
  - a secret file others can read;
  - a reference that doesn't resolve;
  - a provider setting naming a file that isn't there.

  Only then is the agent written and loaded.
- **The other commands:**
  - `status` reports the agent's state, the worker's status and any run window;
  - `run-window --hours N` holds `caffeinate -d -i` for that long, so a click scenario finds Studio unlocked and in
    front, and records the window;
  - `uninstall` removes the agent.
- **`bootstrap dev-mac --with-worker`** runs the install. Every other profile refuses the flag.

**The worker resets its tool before it registers.** What an earlier process left in the tool is unknown, and a
worker whose tool is closed reads offline, so no request would be queued for it.
- For Studio, the reset is R5.17's: quit, restore, reopen. So Studio opens on the place by itself when the service
  starts, with no step of its own.
- A reset that fails leaves the worker registered, with each claim answered `not_executed` and the reset tried
  again, as after any unknown state (R5.5).

**The worker records its own status** in `SQUADOPS__WORKER__STATUS_FILE`, a new required setting, written whole and
readable by its user alone. It holds:
- whether the tool reset at start, and why not;
- the session it registered as;
- when the runtime last answered a registration, heartbeat or renewal;
- when it last couldn't be reached, and why.

The Mac never calls the runtime itself (the owner's rule of 2026-11-10), so its doctor reads this instead.

**`squadops doctor dev-mac`'s `worker` checks** run only on a Mac with the agent installed. Each is named:
- `service`: running, from launchctl;
- `config`: valid, with its secret reference resolving;
- the provider's own checks, found in its package as `worker.host_checks` (R4.6). For Studio:
  - `studio`: installed, with a version that reads;
  - `studio_mcp`: present and executable;
  - `place`: the place file there, and the baseline equal to its pin;
  - `qualified`: a passing re-qualification of the Studio installed now;
- `registered`: a session, and the runtime answering within one lease.

**What a restart needs: the owner's login.** This MacBook has FileVault on and no automatic login. After a restart,
nothing of the user's runs until the password is typed at startup, and a LaunchAgent can't start before then.

#3046's done-when ("after a reboot of the MacBook, the worker registers and serves … with no person involved") can't
be met on this Mac without turning FileVault off. That is a security setting, and the owner's alone, and FileVault
stays on. So the done-when is read, as the owner ruled (2026-11-16), as **after a restart and the owner's login, the
worker comes back and serves with nothing more to do.** That holds for 2.8's counted run, which is attended
(decision 7).

An unattended overnight run needs no change for this, as long as the Mac doesn't restart: a run window keeps it
awake. A restart during one, such as a macOS update, leaves the worker offline until the owner next logs in, and no
request is queued for an offline worker (R5.10, R5.12).

**Also narrowed: "serves a fixture operation".** That was written before the Studio provider existed. A
`roblox-studio` worker serves `play_scenario` only (R5.19), so the check after a restart is an input-free
`play_scenario`.

**Evidence on the MacBook** (2026-11-16). The worker is registered with this Mac's own deploy, standing in for the
Spark's until the owner carries the worker's secret across.
- **Install:**
  - the agent loaded, and the worker started;
  - Studio was quit, the place restored and Studio reopened, in 32 s;
  - the worker registered and recorded its session.
- **`doctor dev-mac --check worker`:** 7 of 7, each named.
- **The worker killed:** launchd started it again (`runs = 2`). It reset Studio again and registered as a new session,
  32 s after the kill.
- **A run window of 36 s:** held both assertions, and `status` and its record showed it.
- **The Spark, read from the Mac:** `spark` resolves by MagicDNS to its tailnet address, and its runtime answers
  `/health`.
  - The Spark session confirmed the `squadops-worker` client issues tokens with the `worker` role.
  - The token endpoint must be addressed as `http://spark:8180/...`, because the runtime accepts only that issuer.

**Registered with the Spark's runtime** (2026-11-16, 15:46 UTC). The owner carried the worker's secret to the Mac by
hand. The service, reinstalled from the main checkout at `912a922b`:
- reset Studio and registered as session `wks-c4655eb7…`;
- has its heartbeats answered;
- reads 7 of 7 in `doctor`.

The Spark session's `squadops workers list` shows `macbook` online, serving `roblox-studio/play_scenario`, with Studio
0.747.0.7471481 and the tool-list digest it was qualified on.

#3124 fixed a race this reinstall found: `launchctl bootout` returns before the old agent is gone.

**Still #3046's:** the check after a restart and the owner's login.

**Found here:** `python -m squadops.cli.main` ran no command, so the doctor run that ends every bootstrap checked
nothing (#3122, fixed in the same PR).

**Who ruled.** The owner: "go ahead with #3046" (2026-11-16), after the service's label was named. The reading of
the done-when for FileVault is the owner's too, the same day ("I'm good with your recommendations").

## R5.24 The worker service after a restart: read once, and closed on the owner's ruling (#3046, 2026-11-16)

**What changed.** R5.23 left one check: after a restart of the MacBook and the owner's login, the worker comes back
and serves with nothing more to do. It was read once, on 2026-11-16. The worker came back by itself. Its
registration waited on the MacBook's tailnet connection, which the owner started by hand. The owner then set the
connection to start at login and ruled that the check is not repeated. #3046 closes on that ruling, and the ledger
row is shipped.

**The reading** (the MacBook restarted and the owner logged in at about 18:00 UTC):
- **The service:** launchd started the worker at 18:00:21 (`runs = 1`, never exited).
- **The tool:** the reset at start succeeded at 18:00:45. Studio was reopened on the place, and the worker's status
  reads `tool_ready: true` with an empty note.
- **Registration:** from 18:00:46 to 18:06:20 each attempt, one every 3 s, failed at the token endpoint, because
  `spark` resolves only on the tailnet and the MacBook's Tailscale had come up stopped. None of those attempts reached
  the Spark. The owner started Tailscale, and the next attempt registered, at 18:06:23, as session `wks-5a21e237…`.
  The worker was not restarted.
- **`doctor dev-mac --check worker`** at 18:15: 7 of 7 (`service`, `config`, `studio`, `studio_mcp`, `place`,
  `qualified`, `registered`).
- **The Spark's side:** the old session was last heard at 17:55:22. The new one is online, serving
  `roblox-studio/play_scenario` on Studio 0.747.0.7471481 with the tool list it was qualified on, its heartbeats
  answered and no refusals.
- **One claims poll failed** at 18:06:47 with an empty read error. The Spark's log shows claims paused from 18:06:41
  to 18:06:50 and resumed on a new connection. The session was kept.

**What needed a person, and what was done about it.** Tailscale was not a login item on the MacBook, so after the
restart the app was not running. The owner added it as a macOS login item the same day. It is a setting on the
owner's machine, outside the repository, and `bootstrap dev-mac --with-worker` does not set it.

**What this reading leaves unshown:**
- **Tailscale connecting by itself after it launches at login.** The owner ruled that no second restart is run for it.
  If it fails, the worker's status file and its log name the cause, as they did here, and the worker registers once
  the name resolves.
- **A `play_scenario` claimed from the Spark's runtime by this worker.** R5.23 named an input-free `play_scenario` as
  the check after a restart. The runtime queues an operation only for a cycle's task (R5.6), and no cycle requests
  one until the `game_dev_roblox` profile exists (#3041). The reading above is registration, heartbeats, `doctor` and
  the worker's status. The first operation claimed from the Spark's runtime is read in #3041's cycle on the Spark,
  and that reading is recorded there. `play_scenario` on the worker's own loop against the real Studio is R5.20's.

**A restart during a run window** now has two conditions before the worker is back: the owner's login (R5.23) and
the tailnet connection. No request is queued for an offline worker (R5.10, R5.12).

**Who ruled.** The owner, 2026-11-16: "we don't need another restart test", after adding the login item, and "go" on
the MacBook lane's proposal to close #3046 on that ruling.
---

## R5.25 The reader reads a screen's visibility (#3176, 2026-11-17; R5.9; SIP-0118 R5.5)

**What changed.** `gui_state` `visible` reads a screen (a `ScreenGui`, any `LayerCollector`) as enabled. The
harness read `gui_state` of a GUI object alone and refused a screen as unsupported.

**The evidence.** The 2.8 demonstration's full-path gate, second attempt (`cmp_1afaeaaacd46`): both baseline
plays ran in Studio and stopped at the scenario's third setup action, "…[the HUD's ScreenGui] can't be observed (…is a
ScreenGui, not a GUI object)". The setup stopped, no assertion executed, and the baseline read was blocked. The
strategy skill's worked example observes the HUD with `property` `Enabled`, which works. The proposals wrote
`gui_state visible` on the screen in three of three (#3041's part 5 and both attempts of this gate).

**The rule.**
- **`visible` of a screen is its `Enabled`,** which is what the harness already read of the screen a GUI object
  sits in (`harness/observe.luau`, `shown`).
- **`text` of a screen stays unsupported,** naming its class: a screen has none.
- **Additive.** No scenario that executed before reads differently, and the vocabulary's declaration
  (`scenario_vocabulary.json`) is unchanged, so the reader is still `roblox-studio/1` and no skill's copy moves.
- **The provider's version is 2.** A qualification pins the version it was proved under, so the worker refuses
  to play until it is requalified on its Studio (`scripts/dev/studio_requalify.py`).

**The evidence it works.** The harness's observation script runs only inside Studio, so no unit test executes
it. It is read live: the requalification on the MacBook's Studio plays a scenario that waits on a screen's
visibility, and its record is named in the PR. The adapter's tests hold the version and the refusal a worker
with no record of it gives.

**Who ruled.** The Spark lane read the plays. The change is the MacBook lane's, which owns the Studio adapter.

---

## R5.26 A renewal doesn't wait on the tool, and a result that ended behind one is submitted (#3185, 2026-11-17; R5.5, R3.3)

**What changed.** Three things in the worker's loop (`squadops.remote_execution.serving`):
1. **A renewal carries the health read before the claim.** The tool is probed only between claims. R5.5's loop
   probed it at every renewal, while it ran the operation.
2. **An operation that ended while a renewal was out submits its result,** whatever the renewal answered. R5.5's
   table read a refused renewal as "stops the tool and resets it. It submits nothing".
3. **A tool whose last run returned a result isn't reset when the next claim says "reconcile first".** R5.5's rule 3
   already said the tool is reset after any ending but a returned result. The loop reset it on that claim anyway.

**The evidence.** The 2.8 demonstration's first rehearsal (`cmp_85f97e001320`, 2026-11-17), B-1's first candidate
play, `rop-847b84b405ce4ec6bc7610f4b730bfc7`:
- **The runtime's side:** renewals arrived every 15 seconds up to 19:27:26.5 UTC, and the next at 19:28:41.6. The
  60-second lease ended at 19:28:27.47 as `expired`, and the late renewal was answered `not_claimed`. No result
  was posted for the attempt.
- **The worker's side:** Studio's log shows the play begin and stop on the same offsets as the two baseline plays
  before it, and the operation's connection to Studio close 76 seconds after the claim, where both baseline plays
  completed. A second connection then held for sixty seconds. That was the renewal's probe
  (`RobloxStudioRunner.health` opens a session of its own), started as the operation's session was closing.
- **What followed:** the worker read the refusal as a running operation, reset the tool, and the reset's relaunch
  of Studio met a pending update (#3184). The worker had no proof for the new version and the window ended.

**The rule.**
- **`OperationRunnerPort.health` is asked only of an idle tool.** It asks whether the tool can run an operation
  now. A tool that is running one can't answer without being reached into, and for Studio the probe is a second
  session beside the operation's own.
- **Nothing the tool does holds a renewal back.** The lease is the runtime's only sign that the operation is
  still held, so a renewal is sent at its interval with what the worker already knows.
- **A finished operation's result is what the worker says next.** A claim the runtime had given up refuses the
  result and records the refusal (R3.3: "a late completion never satisfies a newer attempt"). That record is how
  an operator learns a finished result arrived late. Before, the only trace was a line in the worker's own log.
- **The reset follows what the worker knows of its tool.** A tool that returned a result left a known state. It
  isn't stopped, and it isn't reset then or at the next claim. Every other ending resets as R5.5 has it: a
  cancel, a refused renewal or an ended lease while the tool still runs, an ended session, a tool that raises or
  reports `interrupted`, and a worker that has just started.

**Not changed.** The lease's length (60 seconds) and the renewal's interval (15). A renewal the runtime answers
late can still outlast the lease. What changes is what the worker does then: it submits the result it holds and
keeps its tool as it is.
- **The heartbeat between claims still waits on its probe.** A probe that answers late there delays the next
  claim and holds no lease. It is left as it is. The claim and heartbeat timeouts seen near a run's start may be
  the same stall, which is unconfirmed.
- **Each claim renews with the reading made just before it.** The probe is made after a claim ends and before
  the next is asked for, so a renewal's reading is as old as its operation is long.

**The tests.** Both enter at `Worker.serve()` over the real registry
(`tests/unit/remote_execution/test_worker_serving.py`): a tool that answers a probe after 90 seconds while it
runs keeps its lease through a 150-second operation and is never probed; and an operation that ends inside a
70-second renewal has its result refused and recorded, with no stop and no reset, and the second attempt runs.

**Who ruled.** The Spark lane read the runtime's side and filed #3185. The change is the MacBook lane's, which
built the worker.

---

## R5.27 The reset names a Studio update (#3184, 2026-11-17; R3.6, R5.17, R5.21)

**What changed.** The reset (R5.17: Studio quit, the place restored from its baseline file, Studio reopened)
reads Studio's installed version, and the worker's status records every reset.
1. **Before anything is touched,** a Studio that isn't the version the worker's proof names is refused, with both
   versions and the re-qualification it needs. So is a bundle whose version can't be read.
2. **After the reopening,** the version is read again. A Studio that changed across the reopening is named with
   both versions, whatever the reopened Studio then read, and whether or not the place came back.
3. **The worker's status** (`worker-status.json`: `tool_ready`, `tool_note`) is written at every reset, held or
   failed. It was written at the reset made at the worker's start alone.

**The evidence.** The 2.8 demonstration's first rehearsal (`cmp_85f97e001320`, 2026-11-17, times ET), after the
worker lost a claim (R5.26):
- 14:28:44 the reset quit Studio 0.747.0.7471481, which had run since 10:31 and played every operation of the day.
- 14:28:48 the reset's open of the place file started Studio. It logged "Latest version 0.748.0.7481526", launched
  its installer with launch intent `None` and exited.
- 14:29:08 the installer replaced the application, and at 14:29:09 started Studio 0.748 holding no place.
- 14:29:13 the reset failed with "the place in Studio (None) is saved to the cloud, or doesn't say".
- 14:29:17 the next claim's reset failed with "the running Studio holds [None], not ta-copy.rbxl; the reset
  doesn't quit it". That is the reason the runtime recorded.
- The worker's status file read `tool_ready: true` with no note throughout, while the runtime's row read offline.
- Neither message named the update, the versions, or the re-qualification. The cause was read from Studio's and
  the installer's own logs.

**The rule.**
- **The reset's reopening is a launch, and Studio updates itself at a launch.** The reset reads the installed
  version on both sides of it. This is the one point where the worker itself causes the version to move.
- **A version the worker has no proof for is said first.** An updated Studio comes back holding no place, and
  "holds no place" is the least of what happened. The first refusal is the version, and what the reopened Studio
  read follows it.
- **The remedy is in the message:** re-qualify on the new version with the place open in it
  (`scripts/dev/studio_requalify.py`, R5.21). The installer starts Studio with no place, so a person opens the
  place file first.
- **A re-qualification's own reset is held to the same rule.** Its runner is pinned to the live version, so an
  update that lands at its reset fails the run by name, and the run is made again on the new version.
- **With no proof at all** the reset has nothing to hold Studio to and compares only across its reopening. Every
  play is already refused by name then (R2.4).
- **The version read is the installed bundle's,** as a play's own check reads it (R5.19). Studio's installer
  ends every running Studio before it replaces the bundle (its log, 14:29:06: "Terminating apps with bundleId
  com.Roblox.RobloxStudio", then the move). So the bundle and a running Studio differ only while a replacement is
  under way, and a reset that meets one refuses. That is the intended failure: the running Studio is about to end.

**Deliberately not built: holding an update back.**
- **What was read:** Roblox's Studio setup page and its developer forum (2026-11-17). They describe no setting
  that stops Studio updating at launch, and a forum request for one is open. Studio's own log shows the check
  made at each start, before any place is opened.
- **So a waiting update lands at the next launch, whoever makes it.** A reset that refused to relaunch would
  leave the place in an unknown state on a Studio nothing can restore, and the update would still land at the
  next launch.
- **What keeps it out of a run is when the pin is read.** A measured run starts with a fresh launch of Studio
  and a reading of its version against the pin, with a re-qualification first when it moved. That is the run's
  procedure (the 2.8 demonstration's pre-registration), and the reset's part is to say so when it happens anyway.

**The tests.** `tests/unit/remote_execution/test_roblox_studio_reset.py`, entered at `RobloxStudioRunner.reset`:
an update at the reopening that leaves no place, one where the place reopens, and a bundle unreadable
mid-replacement, each named; a Studio that isn't the proved version, and one whose version can't be read, each
refused with nothing touched. The wiring test enters at `Worker.serve()` with the real runner over the real
registry and asserts the reason the runtime records and the worker's status.
`tests/unit/remote_execution/test_worker_serving.py` holds the status through a reset that fails at a claim and
one that then holds.

**Who ruled.** The MacBook lane read the Mac's logs and owns the Studio adapter. The Spark lane read the
runtime's side.

## R5.28 A worker whose tool isn't ready is read as R5.10 reads an absent one (#3192, 2026-11-17; R5.10, R5.18)

**What changed.** R5.10 retries an increment that is blocked only because no worker took its scenarios, and
leaves anything a worker returned to the work's routing. A worker that took a scenario and refused it because its
own tool couldn't run it then fell on the work's side. The Campaign read it as a gap in the candidate and repaired
it (SIP-0109 §10 row 8), rebuilding a candidate nothing had faulted. Now:

| Point | As built | Why |
|---|---|---|
| **The worker says so, as a fact on the result.** `RemoteOperationResult.tool_unready` means a worker took the operation and its tool wasn't ready to run it, for a reason of the worker's own environment. It is set only by a worker, only on `not_executed`, and never read from a reason's words. The wire refuses it on any other status | the routing must not rest on prose (R5.10's first point) |
| **Where the Studio provider sets it:** another app in front of Studio (R5.18); Studio not the version the worker was proved on, or busy (R2.4); no place files or pins given; a drifted place the reset couldn't restore, or still drifted after it; and, before play, a session that won't open or a place it can't read. The serving loop sets it on the `not_executed` it answers when its tool couldn't be reset | each is this Mac's state, and building the candidate again changes none of them |
| **Where it doesn't:** a scenario outside the vocabulary or changed after it was frozen, a script the provider can't place, a sync refused, a place whose state play changed, and scripts changed in Studio during the run | each could be the request's or the candidate's. Left with the work's routing, as R5.10 left a worker that went silent |
| **Every reading's document carries the key** (`records_document`), and every result on the wire (`result_to_wire`). A result or reading stored before the key reads as not flagged: the routing it had then. On the wire the key is the one optional one, since every settled row is read back through `result_from_wire` | R5.10's third point |
| **Delivery reads the two facts together** (`reading_for_want_of_a_worker`, in `runner_acceptance`). A scenario unread because no worker took it, or because the one that took it wasn't ready, is flagged as R5.10 flags it. So the evaluation's `blocked_only_by_availability` and the hearing's rows 10 and 11 apply unchanged | SIP-0109 §10's rows are unchanged; the input that reaches rows 10 and 11 is widened again |

**The evidence.** The 2.8 demonstration's rehearsal 2 (`cmp_66aab9993dc8`, 2026-11-17, times ET). Between 20:02:18
and 20:02:57 five plays were refused with "the scenario acts through Studio's input, which acts only on a Studio in
front, and process 1124 is in front": the run's two scenario plays, and the Campaign's candidate plays of S3, S4 and
the frozen S1. Process 1124 was Terminal; the owner had clicked into it ("yes I clicked terminal"). The cycle
ended at row 8 (repair), and the Campaign's elapsed-time pause stopped the repair before it launched.

**The tests.** `tests/unit/campaigns/test_machinery_campaign.py` enters at the Campaign's start, with the worker
taking every operation over HTTP and refusing each candidate reading for its tool. The Campaign takes rows 5, 10 and
11, launches an increment and one retry, no repair, and escalates. Taking the flag out of delivery, or out of the
wire, gives rows 5, 8 and 9. `test_wire.py` holds the key across the wire, a result stored before it, and the
refusals. The Studio provider's tests hold the flag on an app in front and a place the reset couldn't restore, and
off on a request's own defect. `test_worker_serving.py` holds it on a reset that failed at a claim.

**Who ruled.** The owner, 2026-11-17: "go ahead and fix 3192". The Spark lane built it. Whether the provider should
bring Studio to the front itself is #3193, for the owner's ruling, and isn't this.

## R5.29 Studio's qualification identity includes its release channel (#3206, 2026-11-18; R2.4, R5.19, R5.21, R5.27, R5.28)

**What changed.** The Studio a worker is proved on was its version and its tool list (R5.19, R5.21). It is now its
version, its release channel and its tool list.

| Point | As built |
|---|---|
| **Where the channel is read** | From the startup log the running Studio holds open (`[FLog::ClientRunInfo] The channel is …`), found through `lsof` on Studio's one process. So it is the channel of the Studio a play would run on, never of an earlier launch whose log is in the same directory |
| **When it's compared** | At every claim, before any tool is called, with the version and the tool list (`_held_to_proof`). At a reset, before anything is touched and again after the reopening (R5.27's two readings). A claim replayed after a reset is checked again |
| **A channel that differs** | The claim reads `not_executed`, naming both channels, and is flagged `tool_unready` (R5.28). So the increment is retried and the candidate never repaired |
| **A channel that can't be read** | Refused the same way, naming why: no Studio running, more than one, no startup log held open or more than one, a log naming no channel, or `lsof` failing. No channel is assumed |
| **A proof that names no channel** | The newest passing record is the pin (R5.21). One made before this amendment names no channel, and the worker runs nothing on it. An older record that does name one is never used in its place |
| **The record** | Schema `squadops.studio-qualification/2` adds `studio_channel`. A `/1` record is still read as the run it was, with the digest it was written with, so the directory stays readable and a re-qualification can say what it replaces |
| **Each result** | `ran_with` carries the proof's identity (`qualified.studio_version`, `qualified.studio_channel`, `qualified.studio_tools`) and the identity the play ran on (`played.…`), beside `qualified_by` |
| **The worker's registration** | `tool_versions` gains `studio_channel`. A worker registers before its Studio is up when its first reset fails (R5.23), so a channel not read then registers as `unread`. Each claim reads it again |
| **`squadops doctor`** | The `qualified` check names the pin's channel, fails a pin that names none, and fails when a running Studio is on another channel or doesn't say its channel. With no Studio running it has no channel to compare, and says so |

**The evidence.**
- **The move that prompted it** (#3206): on 2026-11-18, after the 2.8 demonstration's window closed, Studio on the
  worker's Mac restarted through its installer. Its version (`0.748.0.7481526`) and tool list (`38:1ba499d8…`) were
  unchanged, and its channel went from `production` to `zluauordereddensehashmapcontrol`. Every check the worker made
  passed. The channel was read by hand, and the worker re-qualified before it played again.
- **It wasn't the first.** The Mac's kept startup logs (44 launches, 2026-10-29 to 2026-11-18) name five channels.
  At `0.747.0.7471481` alone Studio launched on three:

  | launches (UTC) | version | channel |
  |---|---|---|
  | 2026-11-10 (2 launches) | `0.747.0.7471481` | `production` |
  | 2026-11-14 to 2026-11-16 (11 launches) | `0.747.0.7471481` | `zmimalloc747control` |
  | 2026-11-17, 15:13 and 15:31 | `0.747.0.7471481` | `zliveforbeta` |
  | 2026-11-17 19:28 | `0.747.0.7471481` | `production` |
  | 2026-11-17 19:29 to 2026-11-18 13:06 (9 launches) | `0.748.0.7481526` | `production` |
  | 2026-11-18 18:36 onward | `0.748.0.7481526` | `zluauordereddensehashmapcontrol` |

  Read against the qualification records' times, no play of the 2.8 line ran on a channel other than its
  record's. One launch did differ: 2026-11-17 19:28, on `production` under a record made on `zliveforbeta`. It
  exited into the 0.748 update before it played (R5.27). Nothing recorded any of this, and nothing would have
  refused a play had a move fallen between a record and a run.
- **Every kept log names its channel once,** on the same line, within the first second of the launch.

**The rules.**
- **A channel move is a change of the proved Studio,** as an update is. A channel can carry another build or flag
  set at one version number. Only a recorded re-qualification moves the pin (R5.21).
- **Missing evidence refuses.** The owner's ruling against silent fallbacks: an unread channel, and a proof that
  names none, each run nothing and say so.
- **The reset's reopening is a launch, and Roblox's updater moves channels at a launch.** R5.27's rule for a
  version is applied to the channel:
  - a running Studio on a channel the proof doesn't name is refused before anything is touched, with the
    re-qualification it needs;
  - a Studio that comes back on another channel is named with both, whether or not the place came back. On
    2026-11-18 the moved Studio came back holding no place, as an updated one does;
  - a reopened Studio that doesn't say its channel is refused.
- **The Studio a reset is about to quit may not say its channel,** and that stops nothing. It is being reset
  because its state is unknown, and the reopened Studio is the one a play would run on.
- **With no proof at all** (the reset run by hand) the channel is compared across the reopening alone, as the
  version is.
- **The provider's version stays 2.** What the harness reads of a game is unchanged. A re-qualification is forced
  by the pin naming no channel, which the refusal says, and a version move would have said less.

**What isn't known.** Whether any of these channels' builds behaves differently from `production`'s at the same
version. Nothing compared them. The rule doesn't rest on it.

**Its limits.**
- **The read is the Mac's.** `lsof` and Studio's log naming are behind `StudioApp.channel()`, and another platform's
  worker supplies its own.
- **Studio's log format is Roblox's.** A Studio that stops writing the line, or renames its log, reads as a channel
  that can't be read, and every claim is refused by name until the reader is changed.

**The tests.**
- `tests/unit/remote_execution/test_roblox_studio_play_scenario.py`, entered at `RobloxStudioRunner.run`, each on a
  Studio at the proved version: another channel, a channel that can't be read and a proof naming no channel each
  run nothing, flagged, with no tool called; a Studio that comes back from the reset's relaunch on another channel,
  or not saying its channel, runs nothing. A completed play's `ran_with` carries both identities.
- `test_roblox_studio_requalification.py`: a Studio that moved channel runs nothing, a failed re-qualification on
  the new channel leaves the pin and the worker refusing, and a passed one moves it and the plays run. A
  re-qualification on a Studio that doesn't say its channel fails at its tool check. The 2.8 worker's own record,
  byte for byte, is read with its digest, is refused as a pin, and no older record stands in. The wiring test
  enters at `Worker.serve()` with the runner as `create_runner` builds it, over the real registry, and reads the
  reason and the flag the runtime stores, for a pin from 2.8 and for a Studio on another channel.
- `test_roblox_studio_reset.py`, entered at `RobloxStudioRunner.reset`: a move at the reopening with the place
  back, with no place, and with no proof; a reopened Studio that doesn't say its channel; a running Studio on
  another channel refused with nothing touched; and a Studio that doesn't say its channel before the quit, reset.
- `test_roblox_studio_channel.py`, entered at `MacStudioApp.channel` with `pgrep` and `lsof` answered as the Mac's
  answered: the running Studio's log among another launch's, a log open on two descriptors, a line a game script
  printed, and each way of not reading it.
- Fifteen mutations of these rules each fail at least one test.

**Who ruled.** The owner adopted the 2.8.1 plan on 2026-11-18, whose item 3 states the identity, the comparisons,
the refusal and the record. The MacBook lane built it and owns the Studio adapter.

## R5.30 A cycle's cancel and a Campaign's abort stop the operations they own (#3236, 2026-11-26; R3.3, R5.4, R5.5, R5.6)

**What changed.** A remote operation was stopped only by its own requester: at the end of its wait, or when the
requester itself was stopped (R5.6). It is now also stopped by the cancel of the cycle it verifies for, and by the
abort of that cycle's Campaign.

| Point | As built |
|---|---|
| **Whose an operation is** | Every request for one names its owner: the cycle, and the Campaign when the cycle is one's and the asker knows it (`OperationOwner`). It is a required argument of the port's `run_operation`, and it is stored in the operation's `origin` beside who asked. The agent's route refuses a request whose origin names no cycle (`REMOTE_OPERATION_OWNER_MISSING`), and the registry raises for one |
| **A cycle's cancel** | The one cancel path asks every operation the cycle owns that has no result yet to stop (`WorkerRegistry.cancel_owned`), and records the cycle as cancelled. A Campaign's abort reaches it through each cycle it cancels |
| **A Campaign's abort** | After its cycles' cancels, it asks every operation that names the Campaign to stop, whatever cycle asked for it. A cycle that had ended is cancelled by nothing, and a play it left out is reached here |
| **A run's cancel** | Asks the cycle's operations to stop, since a cycle runs one workload at a time. It doesn't record the cycle as cancelled: the cycle may go on to another run |
| **A queued operation** | Settled at once: `not_executed`, or `interrupted` when an earlier attempt had begun. Its reason says what ended its owner |
| **A claimed operation** | Marked, as a requester's cancel marks it. Its worker is told at its next renewal, stops its tool, resets it and answers `interrupted`. When its worker goes silent, its lease ends it as `interrupted` and it is never queued again. Both are unchanged (R5.5) |
| **A result that arrives after the cancel** | Taken in and kept as the operation's `late_result`. The operation's own result reads `interrupted`, with a reason that says a result arrived after the cancel. The attempt closes `cancelled`. The worker is answered as for any accepted result, and a repeat is answered as a repeat |
| **A result that came first** | Stands. The operation had its result when the cancel arrived, and the cancel doesn't touch it |
| **Nothing new for a cancelled owner** | A request for an operation whose cycle was cancelled, or whose Campaign was aborted, queues nothing and reads `not_executed` with the reason (`REMOTE_OPERATION_OWNER_CANCELLED` at the route). A send that had already asked still reads the operation it asked for |
| **The answers** | A cycle's and a run's cancel answer `remote_operations_cancelled`. An abort's answer counts the operations that named the Campaign and were still out after its cycles' cancels. A count of 0 says none were out; a null count, with `remote_operations_cancel_failure`, says they couldn't be asked |
| **The store** | Migration 2302: `late_result`, two partial indexes that read the owner from `origin`, the cancelled owners, and `cancelled` among an attempt's outcomes |

**The evidence** (#3236). In the 2.8.1 row-8 window, on 2026-11-19, Campaign `cmp_ab3a75290809` was aborted at
12:34:18 ET and its repair cycle `cyc_bd5078b22c8e` was cancelled.
- The cycle's baseline play, `rop-dacb6e57…`, had been created at 12:33:42 and claimed at 12:33:44.
- It was played to its end. It settled `completed`, its attempt `accepted`, at 12:35:23, and its
  `cancel_requested` read `false`.
- Read on main at `5c93b8ba`:
  - nothing in the cycle's cancel path or the abort route called the registry;
  - an operation recorded its task and send and no cycle, so the store couldn't be asked for a cycle's operations;
  - a result under a valid fence was settled as the operation's result, whether or not a cancel had been asked.

**The rules.**
- **The registry's order decides a race, and the rows say which came first.** Each call is one exclusive
  transaction (R5.4). A result settled before the cancel is the operation's result. A cancel recorded before the
  result makes the result late.
- **A late result is no evidence.** It is kept because it is what ran. No reader is asked to notice a flag: the
  operation's own result reads `interrupted`, which every reader already treats as nothing verified.
- **A worker's own `interrupted` is the operation's result,** cancel or not: the worker saw the cancel and stopped.
- **The owner is the caller's to name, never inferred.**
  - The runtime's own plays name the cycle and its Campaign.
  - A task's handler names its cycle, which is all its context holds. A Campaign's abort reaches that operation
    through the cycle's cancel.
- **A cancel is safe to repeat.** Nothing settled changes, a marked operation stays marked, and the time an owner
  was cancelled at is the first.
- **A failure to reach the registry never blocks the cancel it serves, and is never read as "none were out".** The
  cancel's answer then carries a null count and names the failure, where 0 says none were out. Each operation's
  lease and its requester's wait still end it, and its result is then an ordinary one.

**What isn't changed.** The worker, its serve loop and the Studio runner (R5.5, R5.26). What a worker does at a
cancel was already built. It wasn't reached, because nothing asked.

**Its limits.**
- **A worker hears a cancel at its next renewal.** A claimed play runs for up to one heartbeat (15 s) after the
  cancel, and then its tool is reset.
- **An operation queued before this amendment names no owner.** No owner's cancel finds it, and it ends as it
  always did.
- **An agent's operation names no Campaign.** One still out after its cycle had ended without a cancel wouldn't be
  found by the abort. A task's operation ends with its task, and none is known to outlive its cycle.
- **`ran_with` on a result the worker builds itself,** such as an abandoned play's `interrupted`, isn't here. It is
  the MacBook lane's half of #3236, with the live cancel round on the real runner. It is R5.34.

**The tests.**
- `tests/unit/remote_execution/registry_contract.py`, run on the memory store and on Postgres:
  - an owner's cancel settles its queued operation, marks its claimed one and touches no other cycle's;
  - a result after the cancel is kept as the late one, and a repeat of it is answered as a repeat;
  - a result settled first stands;
  - a cancelled operation whose worker never answers is never run again, whether the worker went silent before the
    cancel or after it;
  - a cancelled cycle and an aborted Campaign are asked nothing new, and a run's cancel leaves its cycle open;
  - an abort reaches a play whose cycle had ended;
  - a repeated cancel changes nothing;
  - an operation with no owner is refused.
- `remote_path.py`, from the agent's port over HTTP to the worker's tool: a cycle cancelled during a play stops the
  worker's tool, which is reset once, the requester reads `interrupted`, and its next request runs nothing.
- `tests/unit/api/test_remote_operation_routes.py`: the route refuses an origin that names no owner, and a request
  for a cancelled cycle.
- **The wiring,** each entered where a live cancel enters:
  - the cycle's cancel route and the run's (`tests/unit/cycles/test_api_cycles.py`, `test_api_runs.py`);
  - the abort route, with a play of the running cycle and one of a cycle that had ended
    (`tests/unit/api/test_campaign_routes.py`);
  - the task's handler, whose operation is read at the registry with its cycle and stopped by that cycle's cancel
    (`tests/unit/capabilities/test_run_remote_operation.py`).
- Loaded-check rows `3236-owner-cancel` and `3236-handler-names-its-cycle`.
- `test_migration_vocabularies.py` holds each column's CHECK list to its vocabulary across the registry's
  migrations. It failed on the new attempt outcome until migration 2302 declared it.

**Who ruled.** The owner adopted the 2.9 plan on 2026-11-26. Its item 2 states the rule: an abort or a cancel asks
every operation it owns to stop, a result after the cancel is kept and is no evidence, and a race has one stated
precedence. The Spark lane built the runtime's half. The MacBook lane, which owns the worker and the Studio
adapter, agreed the seam on 2026-11-26: the serve loop and the runner are unchanged.

## R5.31 A qualification names each tool whose definition changed (#3230, 2026-11-26; R2.4, R5.21, R5.29; the 2.9 plan's item 11, adopted by the owner)

**What changed.** A qualification record held one digest for Studio's whole tool list, and the names (R5.21). It
now also holds each tool's own definition digest, and names the tools whose definition changed since the pin it
replaces. The worker's refusal of a Studio whose tool list differs names the tools too.

| Point | As built |
|---|---|
| **Each tool's digest** | The sha256 of the tool's definition as Studio's `tools/list` gives it, with sorted keys (`session.tool_check`, `ToolCheck.digests`). The list's digest is unchanged, and is still what holds Studio to the proof |
| **The record** | Schema `squadops.studio-qualification/3` adds `tool_digests` (name to digest) and `tools_changed` beside `tools_added` and `tools_removed`. A `/2` and a `/1` record are still read as the runs they were, with the digests they were written with |
| **A `/2` record as the pin** | Still pins. The list's digest holds Studio to it as before, so no worker needs a re-qualification because this shipped |
| **The comparison, when the replaced pin holds no per-tool digests** | `tools_changed` is `null`, and the summary says it can't be said. It is never an empty list, which would read as a comparison that found nothing |
| **The first qualification** | Replaces nothing, so `tools_changed` is empty |
| **The worker's refusal** | `Studio's tools read …, and the operation was proved on … (changed script_read)`, with `added` and `removed` beside it when there are any. Against a pin with no per-tool digests it says the tools that differ can't be named and the comparison is unavailable |
| **What isn't narrowed** | The proof. The whole list stays the identity (R5.21): a change to a tool the adapter never calls still refuses the play, and is now named |

**The evidence** (#3230).
- **2026-11-19, the requalification for #3206:** play 1 completed on a Studio whose list read `38:1ba499d8…`. The
  reset reopened Studio, and play 2 read `not_executed`: the list read `38:3d29f729…`. The version, the channel and
  the 38 names were the same on both sides. Both records read `tools added [], removed []`.
- **2026-11-20, a fresh launch before the #3199 plays:** the channel read `production` and the list `39:b7cd2a22…`,
  with three tools added and two removed. Two changed descriptions among the tools that kept their names were
  found only by diffing two dumps of the list by hand.

**Who ruled it.** The 2.9 plan's item 11 and its D4, adopted by the owner on 2026-11-26. The MacBook lane built it.

**The tests.** `tests/unit/remote_execution/test_roblox_studio_requalification.py` enters at `requalify` and at
`RobloxStudioRunner.run` with the worker's pins read from its records, over the stand-in `StudioMCP`:
- a tool redescribed under the same name, at one Studio version: the claim is refused naming it, the
  re-qualification's record names it in `tools_changed` with nothing added or removed, and the next claim runs;
- a pin written under `/2`: it still pins, a refusal against it says the comparison is unavailable, and the
  record that replaces it holds `tools_changed: null` and every tool's digest;
- a `/3` record missing its per-tool keys is refused by name, as any record with the wrong keys is.

The live runs on the Mac's Studio are in the PR.

## R5.32 A candidate's own setup failure gets one correction in the run (#3200, 2026-11-26; R3.7, R4.4, R5.1, R5.7, R5.28, R5.29; SIP-0096)

**What changed.** A play whose scenario's world wasn't established reads `setup_failed` for every assertion.
That is *not executed*, and it stays so: nothing is credited and nothing failed. One thing is added. Before
such a play is accepted as unverified, the run reads whether the failure is the candidate's own, by six
conditions, each read from a record. When all six hold, the run spends one correction on the candidate, with
the error its provider named in the correction's evidence. When any doesn't, the routing is what it was.

**The evidence.** The 2.8 demonstration's rehearsal 3 (`cmp_83836022543d`, 2026-11-18), cycle
`cyc_4c0ec08c327d`. The candidate set a property its screen object doesn't have, so its client raised as it
started and the title screen never appeared. All six candidate plays read `setup_failed`, and each play's
console named the error and its line. Both baselines had met the same setup minutes earlier. The run made no
correction, the cycle ended `blocked_unverified`, and about 12 minutes of plays were spent on a fault the
first play's console had already named.

**The six conditions** (`remote_execution/setup_attribution.py`, pure: it reads two reading documents and what
the caller knows of the candidate's tree).

| # | Condition | Read from |
|---|---|---|
| 1 | The same frozen scenario's setup was met on the baseline, in this cycle | The cycle's stored baseline reading of the criterion (R5.7): the same scenario digest, completed, every assertion executed |
| 2 | Both plays ran in one environment, served by one worker | `ran_with["environment"]`, which the provider names, and `ran_with["served_by"]`, which the registry writes. Both present and equal on both readings |
| 3 | The candidate's provider named an error in a file the candidate changed, inside its approved footprint | The candidate reading's `script_errors`; the staged tree against the pinned checkout; the approved change request's footprint |
| 4 | The error was logged before the setup's first unmet wait ran out | Every assertion of the candidate's play reads `setup_failed`: the play stopped at its setup, which is where its provider reads the log |
| 5 | The baseline's play named no such error | The baseline reading's `script_errors`. A reading kept before readings carried the key can't say it had none, and fails this. So does one whose list can't be read: a value that isn't a list, or any entry that isn't a path, a line and a message. Nothing is dropped and read around, on either side |
| 6 | Neither play was refused for the worker's own environment | `tool_unready` and `unavailable` false on both, and both completed, so each was held to its proof (R5.28, R5.29) |

**As built.**

| Point | As built | Why |
|---|---|---|
| **The provider reports facts; core attributes** | `RemoteOperationResult.script_errors`: each a staged path, a line and the tool's message. A provider sets it, only on `completed`. The wire carries it as an optional key, and every reading's document carries it. A result naming an error in a file the request didn't stage is refused whole (`result_defects`) | A console is engine prose, and R3.7 has core read no prose. The provider owns mapping its tool's name for a script back to the staged file |
| **What a provider reports** | Only an error with a stack, whose raising frame is a staged file, and the first such block: an error raised by the provider's own probe, an engine or network error with no stack, and the follow-on errors a failed module load raises in each requirer up the chain are not reported | The MacBook lane's reading of Studio's own logs (2026-11-26): about 200 stackless engine errors a day on the place. And the six candidate consoles the vault holds (three cycles, 2026-11-18 and 11-19): a module that fails to load writes its own block and then one follow-on block for each requirer above it, two in the 2.8.1 diagnostic's plays; no line carries a level prefix; and each console holds one play's output |
| **Who served a play is the registry's word** | `ran_with["served_by"]` is written at acceptance, from the session that submitted the result. A worker's own value under that key is dropped first, whatever follows, and a late result kept after a cancel (R5.30) is stamped the same way. A session the store can't return at an accepted fence is a defect, and raises: nothing settles without the name | Two readings can then be told to share a worker without believing either one's own name for itself |
| **The environment is one value, the provider's** | `ran_with["environment"]`: equal for two plays only when everything the provider holds fixed between them is equal (for Studio: the pinned place, the qualified identity and the harness). A provider that can't say leaves it out, and condition 2 then fails | Core compares one value and names no engine's keys |
| **"Before the setup's first unmet wait" is read as "in the log when the setup stopped"** | Condition 4, above | The console carries no timestamps, and the provider reads it once, after the scenario stops at its first unmet setup wait. An error that arrived before the wait began can't be told from one that arrived during it. Read strictly, the condition would fail on the case this amendment exists for, since the client raised as the wait began. Ruled by the Spark lane under the owner's grant of 2026-11-26, and named here because it narrows the plan's wording |
| **Where it is read** | `execution/setup_failure_correction.py`, at the executor's last word on an attempt an agent reported succeeded (`_TaskOutcomeRouter.screen`), for a task that runs an operation | The same seam SIP-0109 §24do uses to refuse a suite that passes on the head: the one place a succeeded result becomes a failure the correction loop routes |
| **The reading is always kept** | `setup_attribution.json`, beside the play's evidence: all six conditions, held or not, each with its evidence, the errors, the baseline reading's artifact id, and whether a correction was dispatched and why not | The plan's item 7: the evidence for each condition is kept and linked from the attribution |
| **One correction, when there is one to spend** | Once per task. None when the run has no correction left: `max_correction_attempts` 0, or its corrections spent. The reading then says `not_dispatched` and why, and the play goes on as unverified | With in-run correction off, the cycle still ends `blocked_unverified` and the Campaign routes §10 row 8, as the 2.8.1 diagnostic's profile needs. A refusal there would end the run on an exhausted budget instead |
| **No unexecuted assertion becomes an executed failure** | The refused result keeps the play's own check rows, every one not executed. The correction's gate, which admits a played task only for an executed failure (R5.1), admits this one more case by the attribution on the result | SIP-0096: only executed-and-passed credits, and only executed-and-failed fails |
| **The repair** | The existing correction for a played task (R4.4): a development repair aimed at the plan's implementation, then the operation re-run on the repaired tree. The error's file, line and message are in the failure it is handed | Nothing new is built to repair with |

**The tests.**
- `tests/unit/remote_execution/test_setup_attribution.py`: an attributable fault; each condition failing alone,
  eleven ways; a play that went past its setup; a baseline that can't say; a record that isn't one.
- `tests/unit/cycles/test_setup_failure_correction.py` enters at `_TaskOutcomeRouter.screen`, which the
  dispatcher is handed as `screen_success`, and then at the executor's classification of what it returns: an
  attributed failure refused with the error, its rows untouched, and let on to correction; three ways of not
  being attributed, each keeping today's routing with the reading kept; the newest baseline reading read; no
  correction to spend, three ways; a pin that can't be read. Five mutations each fail one.
- The wire, the registry's stamp and the fixture provider's stand-in for a tool's log each have their own.

**The Studio provider's half, as built** (the MacBook lane, 2026-11-27; `game_dev_roblox_studio/console_errors.py`,
the runner's transaction).

| Point | As built | Why |
|---|---|---|
| **The block** | The line before `Stack Begin` is the message, as Studio wrote it, and the first `Script '<path>', Line N[ - function f]` frame after it is where it was raised. No line is keyed on a level | Studio's console tool writes no `Error:`, `Info:` or `Warning:` prefix: 0 of about 580 lines across six stored consoles (2026-11-26), and none in tonight's reads on the Mac |
| **What is skipped** | A block whose message is a failed module load's follow-on (`Requested module experienced an error while loading`), at every step up the require chain; one raised in the command a probe ran (`AssistantCommand`); one with no frame before `Stack End`; an error with no stack; and an engine warning with a stack, `Infinite yield possible on …` | The follow-ons name scripts that only required the faulty one. A warning isn't an error raised (ruled with the Spark lane, 2026-11-26) |
| **What is reported** | The first block whose raising frame is a script the request staged, and only that one. A client script runs as the player's copy (`Players.<player>.PlayerScripts.…`), which is read as the script under `StarterPlayer.StarterPlayerScripts.…`. The script's path in Studio is read back to the staged file it came from (`place.script_files`), and a frame that maps to no staged file isn't reported | Core compares by staged file, so a path it can't hold is never guessed |
| **Redacted** | The message passes through the session's player-name redaction before it is put on the result, as every record and log of the play does | A message names the runtime path, which names the player |
| **This play's lines** | The console is read three times: before play starts, just after, and when the scenario has ended. If the read just after play started begins with the one before, the console wasn't cleared, and this play's lines are what follows it. Otherwise Studio cleared it at the start, and the last read is this play's whole console when it begins with the read just after the start. Anything else, such as a console that rolled past the play's start, is unestablished, and so is a read just after the start that begins with whole lines the read before ended with: a capped console that kept its tail reads like a cleared one, with an earlier play's lines at its start (the Spark lane's review). An empty read just after the start is a cleared console. Only exact prefixes are compared | Read on the Mac on 2026-11-26: Studio clears its console when play starts, and a play's console begins with the game's own start-up lines, which repeat play to play. A match on runs of lines could cut a play's start, where its start-up errors are |
| **Unestablished** | No script error is named and **no `environment`**, so condition 2 fails for that reading on either side | The Spark lane's hardening: a window that can't be read never reads as "looked and found none" |
| **`environment`** | A 16-hex digest of the provider and its reader, the pinned place's baseline digest, the qualified Studio's version, channel and tools, and the harness's digests. Named only on a play whose console window was established | An older worker names none, so its readings are never comparable, and its empty `script_errors` can't make condition 5 hold |
| **`console_window`** | `ran_with` names how the window was read: `cleared`, `appended` or `unestablished` | So a reading with no `environment` says why |
| **A console that can't be read before play** | Nothing is played, and the refusal is the Mac's (`tool_unready`), as a session that won't open is | The window needs the read |

**Its tests** (`tests/unit/remote_execution/test_roblox_studio_console_errors.py`, entered at `RobloxStudioRunner.run`
over the stand-in `StudioMCP`, which now models a console that play's start clears and one that rolls):
- a console that names a staged script's error reports it as the staged file, redacted, and an earlier play's error in
  the edit-mode log is never read as this one's;
- a play with no staged error names none and names its environment, the same for two plays on one pin;
- an error raised outside the staged tree, and each of the five skips, are never reported;
- a console that rolled past the play's start names no error and no environment;
- **end to end:** a baseline play and a candidate play whose setup failed with an error in the file it changed, read as
  core keeps them, hold all six conditions, and the fault is attributed to that file.

Five mutations each fail a test: the errors left off the result, the message unredacted, Studio's path kept, the
edit-mode log read as the play's, and the environment named without a window.

**Amended 2026-11-27: a staged script that doesn't compile is named** (#3304; the MacBook lane's build, found by the
Spark lane in the certification's rehearsal 2). The rows "What is skipped" and "What is reported" above now read
with one change: **a stackless line `<script>:<line>: <message>` whose script, read as the place holds it, is a staged
file is reported**, as that file, line and line of text, redacted. It is read in console order with the stacked
blocks, so the first error still wins.
- **The evidence.** Case 1's second increment in rehearsal 2 (`cmp_76f9ecb61c0e`, 2026-11-27): the candidate's client
  module didn't parse. Studio wrote one stackless line naming the module and its line, then a follow-on block for
  each requirer. The reader skipped the line as stackless and the follow-ons as follow-ons, so every candidate play
  read `setup_failed` with no script error named, condition 3 failed, and the run's correction wasn't dispatched;
  the cycle went to the Campaign's repair. Nothing was credited wrongly.
- **Why the old rule didn't reach it.** The stackless skip rested on the place's engine and network errors, which
  name no staged script, and the consoles read for the shapes held only runtime throws. A compile error is the one
  stackless line that names a staged script and its line in its own text.
- **What stands.** The follow-ons are still skipped: they name the requirers, not the faulty module, and their
  stacks are never borrowed. An engine line, or a compile error in a script the request didn't stage or in Studio's
  own code, is still not reported. A line with the same prefix followed by `Stack Begin` is a stacked block's
  message, read from its frame as before. No harness program changed, so no `harness.*` digest moved, and
  `environment` doesn't change; it doesn't name the console reader, so a comparison across worker checkouts names
  the commit.
- **Its tests,** in the same file: the rehearsal's shape (redacted) names the module and line; an unstaged compile
  error, Studio's own, and a follow-on carrying a script prefix aren't named; console order decides across the two
  kinds; and, entered at `RobloxStudioRunner.run` through `_script_errors`, a staged script that doesn't compile is
  named as its staged file. Four mutations each fail a test: compile errors not read, a stacked block's message read
  as one, an unstaged one named, and a follow-on with a prefix named.
- **Who ruled.** The Spark lane read it as a seam finding by §6 of the certification's registration; whether it
  resets rehearsal 2's exit rule is the owner's, and the worker's checkout moves to it only on that ruling.

**Amended 2026-11-28: `environment` names the console reader** (#3313, 2.9.1). The row "`environment`" above now
reads with one addition: the digest also holds the console reader's own source digest (`console_errors.reader_digest()`).
Through 2.9's certification it didn't, so two worker checkouts with different readers named one environment, and
the cut record named the worker's commit for every play instead. A change to how a console is read now moves the
environment two readings are compared on. Its test runs two plays, the second with a changed reader digest, and
reads two environments.

**Not in this amendment.**
- **The played diagnostic** of the plan's item 7 (baseline, attributed failure, repair, the same frozen
  scenarios passing), which needs both halves.
- **A row-8 repair cycle's evidence** (#3272): the Campaign's repair is still sent no script error.

**Who ruled.** The owner adopted the 2.9 plan on 2026-11-26, whose item 7 and ruling D2 state the six
conditions. The Spark lane built the core, and ruled condition 4's reading as said above.

## R5.33 A dedicated worker brings Studio to the front, inside its declared window (#3193, 2026-11-26; R5.18, R5.28, R5.29; the 2.9 plan's item 12, D1, D7, D12)

**What changes.** R5.18 refuses a scenario that acts through Studio's input unless Studio is the app in front, and R5.28 reads that refusal as the worker's own. Both stand. This adds one thing: on a worker its owner has declared dedicated, inside the window its owner has declared, the runner may bring Studio to the front itself, once per operation, before R5.18's refusal. It does so only when every condition below holds at the moment it is read. Anything else, and anything it can't read, is R5.18's refusal as before.

**The conditions.** All of them, each read by the runner, none assumed.

| # | Condition | How it is read | When it doesn't hold |
|---|---|---|---|
| 1 | **The worker is declared dedicated, and the time is inside its declared window** | The worker's own settings: a dedicated flag, the window's start and its end. Each carries a UTC offset. The time is the system clock's, read in the runner. Inside means start ≤ now < end | Refused. A missing flag, start or end is "not dedicated": nothing is defaulted. A start or end without an offset, one that doesn't parse, or an end at or before its start is refused as a setting that can't be read |
| 2 | **The worker holds the operation's lease** | Read from the serving loop's own record of the lease: its last renewal was accepted and its expiry is ahead of the worker's clock. Read explicitly, and never taken from "the runner only runs under a claim" | Refused. A lease the loop can't vouch for is not held |
| 3 | **Nobody has used the Mac for at least the threshold** | The system's idle counter, which needs no permission. The threshold is in the worker's settings, in seconds | Refused. A threshold under 60 seconds is refused as a setting, whatever the counter reads: "dedicated" never means taking the front from someone at the keyboard |
| 4 | **The Mac is unlocked and its session is available** | Read from the system | Refused. A locked screen is never unlocked, dismissed or worked around |
| 5 | **Nobody has touched it since** | The idle counter is read again **immediately before** the activation. It must still be at or over the threshold, and no lower than condition 3's reading. The clock is read again too, and must still be inside the window | Refused. A lower reading means input arrived between the reads |
| 6 | **A proved Studio is already running** | R2.4's and R5.29's checks, which run before this as they do today | Refused as today. The activation never starts Studio |

**The activation.** One call that brings the running Studio to the front, and nothing else. It closes, hides and quits nothing, answers no dialog, and sends no key or click of its own: the only input a play sends is its scenario's. It is tried once per operation. Studio's process ids are read immediately before and after it, and a set that changed is a refusal: the call starts an app that isn't running (the review's change 1).

**Measured** (the MacBook, 2026-11-26, 17:15 ET): bringing a running app forward with `open -a` leaves the idle counter rising. It read 1193.2 s, then 1194.9 s after a 1.7 s activation, so the read after the activation tells a person's input from the activation itself.

**After it.** Two reads, and both must hold before anything is played:
- Studio is the app in front, by the same read R5.18 uses. If it isn't, the result is a refusal; there is no second try.
- The idle counter is read once more. A reading lower than condition 5's means a person arrived during the activation. (The rule's text first held it to the time since condition 5's read; the review of the build held it to the reading itself, which leaves no gap between the two reads and needs no clock.) Then nothing is played and no input is sent. The runner does not move the front again, since it can't know whose it now is.

**Every refusal here is R5.18's:** `not_executed`, flagged `tool_unready` (R5.28). So the increment is retried by rows 10 and 11 and never repaired, and no criterion ever reads failed for it. A read that raises, times out or returns something unexpected is a refusal: there is no path on which an unread condition counts as held.

**The record.** Whenever R5.18's check finds Studio behind, the result's `ran_with` says what happened, on a refusal as on a play:

| Key | Value |
|---|---|
| `front.activated` | `true` or `false` |
| `front.was` | `studio`, `other`, `none` or `unread`. **Never** an app's name, a window's title or anything else about what the person was doing: these records are attached to a public Release |
| `front.idle_s` | The idle counter at condition 5's read, in whole seconds; absent when it wasn't reached |
| `front.refused` | Absent on an activation. Otherwise one of: `not_dedicated`, `window_unreadable`, `outside_window`, `lease_not_held`, `threshold_too_low`, `idle_below_threshold`, `locked`, `session_unavailable`, `input_before_activation`, `outside_window_at_activation`, `activation_failed`, `input_during_activation`, `read_failed` |

The refusal's `reason` says the same in a sentence. It may name the pid in front, as R5.18's does today, and no app.

**What is not added.** No reservation service and no new authority. The window, the flag and the threshold are written by the person who owns the Mac, in the worker's settings. No lane writes them, and code ships with none.

**Who ruled.** The owner, by adopting the 2.9 plan on 2026-11-26 (D1, D7, D12). The text is the Spark lane's; the build is the MacBook lane's.

**As built.**

| Point | As built |
|---|---|
| **The check** | `game_dev_roblox_studio/front.py`: `bring_studio_forward`, a pure function of the app, the declaration, the lease record and the clock. It never raises: every way a read fails is `read_failed` |
| **Where it sits** | `RobloxStudioRunner._transaction`, after the session opens and R2.4 and R5.29 hold the running Studio to its proof, and before anything is synced or played. R5.18's check used to come first; condition 6 needs the proof to come before it. A Studio that isn't running, or isn't the proved one, is refused as before, and no condition is read |
| **The lease** | `squadops.remote_execution.held_lease`: the serving loop's record, set for the one run it starts and kept at every renewal. The claim accepts it, a renewal that doesn't reach the runtime leaves it unaccepted, and a refused one or an expiry ends it. Outside a serving loop there is none, which reads not held |
| **The readings** | `StudioApp.idle_seconds`, `locked` and `session_available`, from `ioreg`, which needs no macOS permission |
| **The activation** | `open -a`, which starts an app that isn't running. Studio's process ids are read immediately before and after: none before, or a different set after, is `activation_failed` |
| **The third read** | Held to condition 5's reading: lower than it is input since |
| **The settings** | Four optional worker settings, `SQUADOPS__WORKER__ROBLOX_STUDIO_DEDICATED`, `_WINDOW_START`, `_WINDOW_END`, `_IDLE_THRESHOLD_S`, read as written and checked at each activation, so a value that can't be read refuses that activation and never stops the worker from serving |
| **A threshold not written, or not a whole number** | Not written is `not_dedicated`, as a missing start or end is. One that isn't a whole number of seconds is `threshold_too_low`, with the reason saying it isn't a whole number of at least 60. The closed list has no reason for an unreadable threshold, and this is the nearest; the Spark lane's review accepted it as built (2026-11-26) |
| **The runbook** | `docs/ops/STUDIO_WORKER_RUNBOOK.md`: how the worker starts and stops, and how its owner declares the window |
| **The proof script** | `scripts/dev/studio_worker_proof.py` builds its runner from the same settings the worker reads, with the four optional ones when written (`worker_settings`), and names an owner for each round (#3282) |
| **Read live** (the MacBook, 2026-11-26, 22:28–22:31 ET, on the requalified Studio, record `edcbf9c1…`) | Through `Worker.serve()` over the real registry, another app in front after the worker's start-up reset, a window of 21 minutes and a 60 s threshold in that run's own environment: `front.activated` `true`, `front.was` `other`, `front.idle_s` `1345`, the play `completed` in 99.2 s with both assertions passed. The run before it, with the four settings not reaching the runner, read `not_executed`, `tool_unready`, `front.refused` `not_dedicated`, `front.was` `other`: R5.18's refusal as before |

**The tests the rule requires**, as the Spark lane wrote them, and where each is:

Entered at the runner's transaction, where R5.18's check sits, with the app, the clock, the idle counter, the lock and the activation as fakes. Each asserts the result's status, `tool_unready`, the `front.*` keys, and **whether the activation was called**. None may end as a failed criterion.

1. **The front lost and recovered:** every condition holds, the activation is called exactly once, Studio reads in front, the scenario plays, and `front.activated` is `true` with `front.was` `other`.
2. **Each condition failing alone,** parametrized, the activation never called, each with its own `front.refused`:
   - no dedicated flag; a flag with no start, and with no end;
   - a start or end with no offset, one that doesn't parse, and an end at or before its start;
   - the time before the start, exactly at the end, and after it;
   - the lease's last renewal refused, and its expiry passed;
   - the idle counter under the threshold; a threshold of 59 with the counter far over it;
   - a locked screen; a session that isn't available.
3. **Each read failing:** the clock, the idle counter (first, second and third read), the lock and the front, each raising in turn. Each is `read_failed`, and nothing is played.
4. **Input between the two reads:** the second idle reading is lower than the first. No activation.
5. **The window closing between the two reads:** inside at condition 1, past the end at condition 5. No activation.
6. **Input during the activation:** the third idle reading is lower than the second (as the review changed it). The activation was called once, nothing is played, no input is sent, and the front is not moved again.
7. **An activation that fails:** the call raises, and separately it returns with Studio still behind. Both read `tool_unready` with `activation_failed`, and the call was made once.
8. **Studio not running, and a Studio that isn't the proved one:** refused as today, with no activation. The second is run twice: after a Studio restart and after a worker restart, so the qualification checks are shown to come first each time.
9. **A scenario with no input action** never reads a condition and never activates: R5.18's scope is unchanged.
10. **`front.was` carries no name:** with a named app in front, the whole result (its `ran_with`, its reason, its evidence) holds neither the app's name nor a window title.
11. **Wiring, from the serving loop:** an operation claimed and then run after its renewal was refused reaches the runner with a lease that reads not held, and no activation is made. This is the test that shows condition 2 is read and not assumed.
12. **A worker with no dedicated setting at all** behaves exactly as today, byte for byte in its refusal's status and flag, with `front.refused` `not_dedicated`.

Mutation checks for the PR's evidence: each condition's check removed in turn must fail a test in 2 or 3 to 6.

**Where each test is:** `tests/unit/remote_execution/test_roblox_studio_front.py`. Tests 1 to 10 and 12 enter at
`RobloxStudioRunner.run` over the stand-in `StudioMCP`; test 11 enters at `Worker.serve()` with the registry in
process. Each of `front.py`'s twelve checks removed in turn fails a test, and so does removing either of
the serving loop's updates to the lease record.

## R5.34 A result the worker builds itself names what its run had established (#3236, 2026-11-26; R5.30, R5.5, R5.29)

**What changed.** R5.30 left one part to the MacBook lane. A worker answers some results itself: the `interrupted`
it sends after stopping a cancelled run, and the one it sends for a tool that raised. Those carried an empty
`ran_with`. So a play cancelled part way named no Studio, no place and no harness, and what had run wasn't on the
record. They now carry what the run had established when it stopped.

**The evidence** (#3236, run on main at `54011a70` on 2026-11-26). `Worker.serve()` ran over the real registry with
`RobloxStudioRunner` over the stand-in `StudioMCP`, and the cycle was cancelled while the setup's click was out.
The proof, the sync and the place's baseline had all been read. The stored result read `interrupted | cancelled
while the operation was running | ran_with {} | evidence 0`.

**The seam**, agreed with the Spark lane on 2026-11-26 before either built it (the 2.9 plan's item 2):

| Point | As built |
|---|---|
| **The port** | `OperationRunnerPort.running_with()`, required, with no default: a copy of the `ran_with` the run in progress has established. A fact goes in only once it has been read, and the copy is empty before a run begins |
| **The serve loop** | Reads it after the run has stopped and before the tool is reset, and puts it on the `interrupted` it builds for a cancel (`_cancelled`) and for a tool that raised (`_result_of`). It adds no key of its own, since the status and the reason say who ended the run. `served_by` stays the registry's, written at acceptance (R5.32) |
| **A tool that can't say** | When `running_with()` raises, the worker still answers. The result carries no `ran_with`, and its reason says why, ending "what it ran with couldn't be read: …" |
| **The Studio runner** | Keeps one record per run, starting fresh at each run and at each reset. The run's own facts go in once the request reads as its own: the provider, the reader, the harness and the source revision. Then each fact is added as it is read: `qualified.*`, `played.*` and `qualified_by` once the running Studio is held to its proof; `place_baseline` after the sync; `play_session` once the scenario has ended. A completed play's `ran_with` is that record, so the record a cancel leaves and the one a return leaves can't disagree. Each attempt at the transaction starts from the run's own facts, so after R5.17's reset nothing read of the Studio the reset quit is carried into the next attempt |
| **The fixture provider** | Its identity (the version and the reader) once a run of its own operation has begun |
| **Not changed** | The runner's own refusals, and the `not_executed` a worker answers for a tool it couldn't reset, since nothing ran |

**The tests.**
- `tests/unit/remote_execution/test_roblox_studio_cancel.py` enters at `Worker.serve()` with the real runner over the
  stand-in. Each case holds the play's own session at one step and cancels its cycle there:
  - before the session opened, the play names the run's own facts and no Studio;
  - after the proof and before the place was found, it names the Studio and no place;
  - at the setup's click, it names the place's baseline and no play session;
  - a play after one that completed names none of the first's facts;
  - a second attempt after a drifted place names none of the first attempt's facts.
- `test_worker_serving.py`: a cancel's and a raise's `interrupted` carry what the run established, read before the
  reset (the harness's reset clears it). A `running_with()` that raises is still answered, and says so.
- `remote_path.py`: a cancelled play's facts reach the requester over the wire.
- Five mutations each fail a test: the loop reading after the reset, the cancel's answer dropping the record, the
  proof recorded before it is read, a run that doesn't start a fresh record, and an attempt that doesn't start from
  the run's facts.

**What remains** (#3236): the live cancel round on real Studio, after the worker is requalified.

**Who ruled.** The owner adopted the 2.9 plan on 2026-11-26, whose item 2 splits #3236 by host. The Spark lane
agreed the seam, and the MacBook lane built it.

## R5.35 An agent's operation is owned by the cycle the runtime holds, and by that cycle's Campaign (#3236, 2026-11-26; R5.30)

**What changed.** R5.30 has every operation name its owner, and has a task's handler name its cycle, "which is
all its context holds". The agent's create route took that name on the body's word. Now it reads the cycle
from the runtime's own record:

| Point | As built | Why |
|---|---|---|
| **A cycle the runtime doesn't hold is refused** | 422 `REMOTE_OPERATION_OWNER_UNKNOWN`, naming the cycle id. Nothing is queued | No cycle's cancel and no Campaign's abort could reach an operation queued under it, so it would run until its requester's wait ran out: the gap R5.30 closed, by another door |
| **The Campaign is the cycle's own** | `origin["campaign_id"]` is written from the cycle's record, over whatever the body said under that key, and removed for a cycle in no Campaign | R5.30 reached an agent's operation from a Campaign's abort only through the cycle's cancel. With the Campaign on the operation, the abort reaches it directly, as it reaches the runtime's own plays. And a body can't put an operation under a Campaign its cycle isn't in, where that Campaign's abort would stop another's work |
| **The handler is unchanged** | It still names its cycle alone (`OperationOwner(context.cycle_id)`) | The route holds the record; the task's context doesn't |

**The evidence.** Recorded on #3236 when R5.30 shipped (PR #3256), as the follow-up its review left: the route
read the owner's shape and never whether the cycle existed.

**The tests** (`tests/unit/api/test_remote_operation_routes.py`) enter at the agent's create: an unknown cycle
refused with nothing for a worker to claim; the cycle's Campaign added, written over a forged one, and left
out for a cycle in none; and a Campaign's `cancel_owned` reaching an operation an agent asked for.

**Who ruled.** The Spark lane, under the owner's grant of 2026-11-26, as a completion of R5.30 inside the 2.9
plan's item 2.

## R5.36 A play reads the place's state twice, at its pin check and after play (#3250, 2026-11-27; R3.6, R5.17, R5.34; the 2.9 plan's item 13)

**What changed.** A play read the place's non-script state three times: at the pin check before the sync, again
after the sync and before play, and after play stopped. The read after play was compared with the read after the
sync. Now the read after the sync is gone. The pin check's own reading is the play's "before", and the read after
play is held to it.

**The evidence** (#3250, comment 7213635288: the before set, 20 plays of the matched scenario on the pin
`edcbf9c1…`, 2026-11-27 02:56–03:30 ET). Median claim to completion was 98.339 s, and the three reads took 67.8 s
of it (`place_state_s` 22.577, `baseline_before_s` 22.610, `baseline_after_s` 22.596). The target is a cut of 20%,
19.67 s. On every play the read after the sync gave the pin's own digest (`place_baseline` `354636ad417cda41`).

**Why the read after the sync could go.** The sync writes only inside the three synced folders, and the state read
leaves their contents out: the scripts' read-back covers them. So that read could see nothing the sync did. It
differed from the pin check only if something else changed the place in the sync's 14 seconds, and the read after
play sees that change too.

**What moves, in both directions** (the Spark lane's review):
- **Stricter.** A change made during the sync and left in place was credited before, since the two later reads
  agreed on it. It is refused now.
- **Looser, in one corner.** A change made during the sync and undone before play ends was refused before. It
  passes now. It takes something acting on the place twice inside one play. That is what is lost.
- **Whose refusal it is, unchanged.** A changed place is `not_executed`, with no `tool_unready`, and read as the
  work's. The window it covers grows by the sync's 14 seconds, so a person or a tool touching Studio during the sync
  now ends as the work's refusal, where before it went unseen. In a dedicated window that is rare, and it fails toward
  not crediting. The reason reads "changed between its pin check and the end of play", with `baseline_changes`'
  list of what changed.

**A place without a synced root.** The state read holds each synced root as a line. The sync creates any missing
folder on a write's path, the root included. So a place lacking a root its scripts go into would read differently
from its pin after every play. So right after the pin check, before anything is written, each synced root the request
writes into, and each folder above it below its service, must have its line in the pin check's reading. A missing
one is `not_executed` with `tool_unready`, naming the folder: it is the place's setup, the Mac's, and is retried,
never repaired. On the product in use every root is there.

**`place_baseline`** is the pin check's own reading, established right after it, never the pinned constant copied in.
So a play cancelled during the sync names it now (R5.34), which is earlier than before.

**`stages.json`** carries no `baseline_before_s`: a stage that didn't run is absent (amendment 13a's point 1).

**The tests** (`tests/unit/remote_execution/test_roblox_studio_state_reads.py`, entered at `RobloxStudioRunner.run`
over the stand-in, whose sync can now change the state, `baseline_after_sync`):
- a change made while the sync ran, and left in place, is refused as the work's, naming the window and the change;
- a play reads the state twice and records the pin check's own digest;
- a place without the synced root its scripts go into is refused by name, with nothing synced.

Each fails on main's runner before this change: the change is credited, the state is read three times, and the
rootless place plays. A play cancelled during the sync names `place_baseline`
(`test_roblox_studio_cancel.py`). The changes through play and the drift before the sync are refused as before, by
their existing tests.

**Who ruled.** The two lanes, under the owner's grant of 2026-11-26 for the 2.9 line: the Spark lane froze the
matched set and read the design, and the MacBook lane built it. It narrows no done-when and changes no claim.

## R5.37 The checks that guard a person hold for every input play, not only for an activation (#3300, 2026-11-27; R5.18, R5.28, R5.29, R5.33; the 2.9 plan's D14)

**What changed.** R5.33 read its conditions only when Studio was behind and the runner meant to bring it forward.
When Studio was already in front, nothing was read: not the lock, not the idle counter, not the console session,
not the lease. After the worker's start-up reset, Studio is in front, so that was the common path. And nothing was
read after the checks, so a person who arrived, or a screen that locked, during a play didn't stop its input.
R5.33's guarantee was a guarantee about the activation; what the person needs is a guarantee about the input.
This rule moves the checks from the activation to the input. R5.33's conditions, its activation and its record
stand, except where a point below changes them.

**The evidence.** The outside review of #3269 (D14, read 2026-11-27), each finding confirmed by the Spark lane in
the code at `8e586529` before it was written here:
- `RobloxStudioRunner._in_front` returns as soon as Studio is in front, before any condition is read
  (`runner.py:573-575`);
- the activation is `open -a`, which starts an app that isn't running (`studio_app.py:183`). The read after it
  refuses the play, but the launch has happened;
- a failed read of the front became a reason, and `bring_studio_forward` was then called with a second read;
- the lease was read once, before the activation;
- `session_available_in` asked whether any session was on the console and whether any session had finished logging
  in (`studio_app.py:206`), which two different sessions can answer;
- a play with Studio already in front carried no `front.*` key.

**The rule.**

1. **Every play with an input action reads the conditions, whether or not Studio is in front.**
   - *On a dedicated worker:* R5.33's conditions 1 to 5 are read in their order for every play whose scenario has
     an input action (`click_gui`, `hold_key`, `move_to`). The conditions are the window, the lease, the idle
     counter, the lock and the session, then the idle counter again. Studio already in front skips the activation,
     and only the activation.
   - *On a worker that isn't dedicated:* R5.18 is unchanged, except that the lock and the console session are read
     for every input play. A locked screen is never played on, dedicated or not. The idle counter isn't held to a
     threshold there, because a worker that isn't dedicated runs attended by its definition.
2. **The front is read once, with four outcomes:** Studio, another app, none, or a read that failed. A failed read
   refuses with `read_failed`, and nothing after it is read. No later read authorizes a play that an earlier read
   couldn't.
3. **The activation can't start an app.** It brings forward the running Studio that R2.4 and R5.29 proved, by that
   process's id, through a call that acts on a running process and has no path that launches one. Studio's process
   ids are still read before and after it, and a changed set still refuses. *If no such call exists on the Mac
   without a change to its settings or permissions* (the owner's standing ruling: no host setting beyond the
   worker's own), the activation stays `open -a` with the reads either side. R5.33's "the activation never starts
   Studio" then reads "an activation that started Studio is refused", and the cut record says so. The MacBook lane
   reports which, and the as-built table below names it.
4. **Authority is read again before input.** Immediately before the first input action, after the activation or
   after the already-in-front check, the lease and the window are read again. Either one not holding refuses, as
   condition 2 or 1 refuses. The activation's own call is bounded by the lease's remaining time, and a cancel that
   arrives during it is the cancel's (R5.30), never an activation's refusal.
5. **The console session is read entry by entry.** The system's list of console users is read as entries. The
   session is available only when exactly one entry is on the console and that same entry has finished logging in.
   No entry, two on the console, or a contradiction within one entry is `session_unavailable`.
6. **During the play.** Immediately before each input action after the first, the lock and the idle counter are
   read. A locked screen stops the play: nothing more is sent, and the result is `not_executed` with `tool_unready`
   and `front.refused` `locked_during_play`. A counter lower than the runner's previous reading means a person's
   input, and stops the play the same way, with `input_during_play`.
   - *What this needs first:* the scenario's own input mustn't move the counter. The MacBook lane measures whether
     a `click_gui` and a `hold_key` reset macOS's idle counter. If they don't, the rule is as written. If they do,
     only the lock is read during the play, input during a play is not detected, and the cut record says so. The
     measurement goes in the as-built table either way.
   - *A held key* is read before the hold starts and as soon as it ends. A person arriving during a hold is seen at
     its end, at most the hold's length later (20 s in the window's scenarios), and nothing after it is sent.
   - *What a stop is:* the assertions already read are not evidence. A play stopped by either reading is the
     worker's refusal, retried by rows 10 and 11 (R5.28), and never a criterion read as failed.
7. **Every input play records why it was allowed.** `ran_with` carries the `front.*` keys on every play with an
   input action, not only when Studio was behind:
   - `front.input`, either `permitted` or `refused`;
   - `front.activated`, which is `false` when Studio was already in front;
   - `front.was`;
   - `front.idle_s`, on a dedicated worker;
   - `front.refused`, on a refusal.

   The closed list of refusals gains `locked_during_play`, `input_during_play` and, from point 4,
   `lease_not_held_before_input` and `outside_window_before_input`. Still no app's name, window title or anything
   about what the person was doing.

**What is not added.** No new authority, no new setting, and no change to the scenario vocabulary. The four
settings are still the owner's to write.

**Who ruled.** The owner, on 2026-11-27, on the outside review and the Spark lane's assessment of it: "Yes, go
ahead with the fixes and 13f." The text is the Spark lane's, written before the build, so the lane that takes the
front doesn't write its own safety rule. The build is the MacBook lane's.

**The tests the rule requires,** entered at `RobloxStudioRunner.run` over the stand-in, with the app, clock,
counter, lock, session and activation as fakes. Each asserts the status, `tool_unready`, the `front.*` keys,
whether the activation was called and whether any input was sent:

1. Studio already in front with the screen locked: no input, `locked`.
2. Studio already in front with the counter under the threshold: no input, `idle_below_threshold`.
3. Studio already in front, idle, unlocked, inside the window: the play runs, `front.input` `permitted`,
   `front.activated` `false`.
4. The counter dropping between the activation and the first input action: no input, `input_before_activation`
   (the check before input re-reads it).
5. A lock read before the second input action: the first action was sent, the second wasn't, `locked_during_play`.
6. The lock or the session unreadable, with Studio in front: `read_failed`, no input.
7. A worker that isn't dedicated, Studio in front, the screen locked: no input, `locked`. And the same worker
   unlocked: the play runs as today.
8. A failure injected into the first front read: `read_failed`, no activation, no input, and no second read.
9. Studio gone before the activation: no launch call made. The process set changing during it: refused. Studio
   running: exactly one activation call. An activation that fails: no retry and no other call.
10. Two Studios running: only the proved one is brought forward, or the play is refused.
11. The lease's expiry passing during the activation, and the window closing during it: refused before input with
    point 4's refusal. A cancel during the activation: the cancel's `interrupted`.
12. A synthetic console-user list with two users, one on the console and the other logged in: `session_unavailable`.
13. Wiring, through `Worker.serve()` with the registry in process: a play claimed with Studio already in front and
    the screen locked sends no input and is answered `tool_unready`.
14. If point 6's measurement shows the counter is moved by the scenario's own input: a test that the counter isn't
    read during the play, so the play can't refuse itself.

Each check removed in turn fails a test.

**R5.37 as built** (the MacBook lane, 2026-11-27; PR #3302, closing #3300). The two readings the rule asked for, both
taken by hand on the MacBook with the worker stopped and nothing claimed, on Studio 0.748.0.7481526 and Darwin 25.5,
with the owner's go-ahead in the MacBook session:

| Point | Reading | So |
|---|---|---|
| 3, the activation | 12:57–12:58 ET. Three rounds of another app brought to the front, then `MacStudioApp.activate(pid)`: AppKit's `NSRunningApplication.runningApplicationWithProcessIdentifier(pid).activateWithOptions(…)` through `osascript -l JavaScript`. Each answered in 0.06–0.09 s with Studio's process the same before and after and the proved Studio read in front. No prompt, and no setting or permission changed. A process id that isn't running answered `gone`, and no Studio started | **Built as written.** The activation acts on the running process and has no path that launches one; `open -a` is no longer called to bring Studio forward |
| 6, the idle counter | 12:58–13:00 ET. A hand play of the qualification setup (its `click_gui`) then a 10 s `hold_key`, with macOS's idle counter sampled every 0.25 s: 190 samples over 88 s, rising from 152.7 s to 240.9 s and never lower than the sample before. The activation rounds above didn't move it either | **Built as written.** The counter is the person's alone, so it is read during the play, `input_during_play` is detected, and test 14's conditional branch fell away |

**What the build settled where the rule left it open:**
- **A worker that isn't dedicated reads only the lock during the play,** as well as the lock and the session before
  it. It holds no idle threshold (point 1), so its counter isn't read at all.
- **The lock is read before the first input action too,** not only before each one after it.
- **A declaration that is present but can't be read refuses every input play,** with Studio in front too: a window
  start or end with no UTC offset, or one that doesn't parse, or an end at or before its start
  (`window_unreadable`), and a threshold under 60 s or not a whole number (`threshold_too_low`). Before, it
  mattered only when Studio was behind. A declaration with the flag missing, or the flag set and a start, end or
  threshold missing, is not dedicated, as R5.33 says, and plays as any worker that isn't dedicated: R5.18's front,
  with the lock and the session read.
- **Point 4's read is one read,** immediately before the first input action, after the activation or the in-front
  check: the lease, the window and the idle counter. A counter lower there than the check's last reading is
  `input_before_activation` (test 4).
- **The proved Studio** is the one process running when the proof read Studio's channel (which reads exactly one).
  Two, none, or a read that fails is no proved process, so nothing is brought forward, and another Studio in front
  reads as another app.
- **Off the serving loop's event loop.** The runner runs on the serving loop's own loop
  (`serving.Worker._serve_claim`: `asyncio.ensure_future(self._runner.run(request))`), and every read here is a
  process the Mac answers. So the check and each read around an input action run through `asyncio.to_thread`, and
  the lease goes on renewing during them. A cancel during the activation is the cancel's: the run raises
  `CancelledError`, and nothing after it is sent (test 11).
- **The activation's own call** is bounded by the lease's time left, at most 30 s, and isn't made with under a
  second of it left (`lease_not_held`).
- **One line on the worker's log for each reading** (added 2026-11-28, #3303, 2.9.1): whether the input was
  permitted, whether Studio was brought forward, what was in front and why it was refused, in the record's own
  closed vocabulary. 2.9's certification read "brought forward once" from the record alone; this puts it on the log. **Amended 2026-11-29 (#3324):** each line names the play it belongs to, by its dispatch id and
  scenario id, and the line before the play gives the reading's own time, its attempt's `front_s` (`PlayStages.last`;
  `stages.json` still sums a play's attempts). An outside review of 2.9.1, brought in by the owner, found the line
  couldn't be tied to its play, and #3303 had asked for the operation and the activation's duration.

**The tests** are R5.37's, numbered as the rule numbers them, in `tests/unit/remote_execution/test_roblox_studio_front.py`:
1 to 12 at `RobloxStudioRunner.run`, 13 through `Worker.serve()`, and in test 14's place an `input_during_play` test
whose held key is the scenario's last input. R5.33's conditions, each failing alone, run with Studio behind and
with it in front. **Mutations,** each check removed in turn, all failing a test (16): the conditions skipped with
Studio in front; no lock or session on a worker that isn't dedicated; a failed front read going on; any Studio taken
for the proved one; the proved process unchecked; the process set not compared after; the timeout unbounded; no
floor on the lease left; the guard skipping the lease and window; the guard reading no lock; no counter during the
play; a held key's end not read; the runner passing no guard; any session's "on the console" paired with any's
"logged in"; a contradictory entry read as available; no record with Studio in front.

## R5.38 A setup-failure correction is judged by what it was sent to fix (#3312, 2026-11-28; R5.1, R5.32; SIP-0086's #1522)

**What changed.** R5.32 sends a play whose setup failed to correction, for the error it attributed. Before this,
the repaired tree's re-run was judged as any operation's repair is (R4.4): accepted only when it executes every
assertion and passes them all, and refused otherwise. A setup-failure repair that fixed its error was refused
whenever an assertion it let execute for the first time then failed. Now such a re-run is kept as progress, and
what it shows is the next round's failure.

**The evidence.** The 2.9 certification window's case 1, 2026-11-28. A changed client script didn't compile.
R5.32 named it, the attribution held, and the correction was dispatched. The repaired tree's re-run established
the setup and executed every assertion, and one then failed on a separate defect. The re-run read
`failing=1 unexecuted=0`, and the repair was refused. The run replayed the unrepaired tree for the same compile
error, and a second task on that tree spent its correction re-making the same repair. Both lanes read it the same
way. The failing case was posted on #3312 on main `4fd1a487`.

**The gap.** #1522's progress rule keeps a suite repair whose retest cleared what its round failed and broke
nothing (`retest_reduction`). The operation path never asked it. It couldn't have credited this repair either:
a setup failure has no executed failure to clear, so an assertion executing for the first time and failing reads
as one the repair broke. R5.32 was the first path to send a failure with no executed failure to correction, and it
didn't say how that correction is judged.

**As built** (`setup_failure_correction.setup_correction_progress`, asked by `PatchAcceptance._rerun_operation`
before a re-run short of a whole pass is refused):

| Point | As built | Why |
|---|---|---|
| **Whose re-run** | Only a round R5.32 refused: its outputs carry an attribution that held. An executed failure's repair is judged as before | The rule is about what a setup-failure correction was sent to fix, and only R5.32's round says what that was |
| **The setup established** | Every assertion's row executed (none `skipped`), and the re-run's reading isn't a setup failure | One still unexecuted leaves the repair unverified, as R4.4 refuses it |
| **The attributed error gone** | None of the attributed errors is in the re-run reading's `script_errors`, compared by file and message | The line moves with the repair, so it isn't compared |
| **The same assertions** (added 2026-11-29, after an outside review) | The re-run's rows are the round's assertions, each once: none missing, repeated or added | A provider's duplicate or undeclared record is refused upstream (`result_defects`), and a missing one reads `missing`. This holds the rows this seam reads to the round's, so a re-run that answers a different question isn't progress |
| **What is kept** | The repair, as #1522 keeps one (`KEEP_PROGRESS`): the candidate becomes accepted state, and the re-run, under the failed task's id, is the next round's failure | What the newly executed assertions show is judged on its own: an executed failure, which R5.1 repairs like any other while the run has a correction left |
| **What the next round is told** | That the setup-failure repair established the setup and is kept, with the re-run's failing rows | The carry names the rows a repair must now fix |

**Not changed.** R5.32's six conditions, its one correction per task, and the run's correction budget. Every
round still draws on the budget, so a kept repair ends when a round accepts, discards or runs out. #3309, a
correction that emits nothing and is still retested, is placed in 2.10.

**The tests**, in `tests/unit/cycles/test_outcome_routing.py`, enter at `_try_accept_patch`, as the outcome router
does:
- the case-1 shape is kept, with its re-run as the next failure under the task's id;
- six refusals stand: an assertion still not executed, the attributed error still raised, an executed
  failure's repair, and a re-run whose assertions are missing one, repeat one or add one.

## R5.39 A map of the place, shown to the proposer and read by a check at the proposal seam (#3332, 2026-11-29; R5.8, R5.25; the 2.10 plan's item 3, D1)

**What changed.** A Campaign's proposal on a place now has a map to read, and the seam reads it too:
- **what the map holds,** for each of the place's declared gameplay states:
  - each instance a play holds, in the context it was read in;
  - whether each is shown and whether a player can act on it, kept apart from whether it exists;
  - each value the read lists, by the observation that reads it, with its type (`number`, `text`, `boolean` or
    `other`).
- **what the seam refuses,** before a person reads the proposal:
  - a path an observation reads, in its context, that no state holds and the proposal doesn't add
    (`path_unmapped`);
  - a click on a path that no state holds (`path_unmapped`);
  - a click on a control that no state lets a player act on (`not_actionable`);
  - a comparison with a value of another type than the map's (`value_mistyped`);
  - `greater_than` or `less_than` on a value that isn't a number, or `contains` on one that isn't text
    (`value_mistyped`);
  - an addition the map already holds (`adds_what_is_there`).
- **What a change adds:** a proposal declares it in a new field, `adds`. It names an instance by its path, and a
  value by the observation that reads it, with its type. Item 10's checks read the same field.

Each refusal is returned to the proposer with every other refusal, as each of the seam's rails is. The refusal
names the map's nearest paths when the path is close to one. When the map holds the path in another context, it
names that context.

**The evidence.** 2.8.1 item 4 wrote the reachability rule into the scenario skill as text, and said a
deterministic check at the proposal seam needs a map of the place. 2.9's rehearsals showed what text leaves to a
person:
- **A mistyped key:** in both rehearsals of the certification Campaign, a criterion keyed a rule on strings where
  the game holds a number. A person caught it by reading the source, and no play did.
- **A menu that exists but isn't shown:** in 2.9.1's hand plays, the route's move arrived, and the menu it expected
  wasn't shown in that state: its step's wait timed out, which doesn't stop a scenario. The next click, on a control
  inside that menu, was refused because the control wasn't shown. #3298's live-proof comment first read this as the
  menu opening and one of its controls being hidden. The play's log says otherwise, and the comment was corrected on
  2026-11-29. A hand play on main that day read the same: the move arrived, and the menu wasn't shown after 30 s.
  The map records exactly this: an instance that exists, and whether it's shown, per state.
- **Unmapped paths:** the 2.9 certification's pre-registration had its ruler read each literal path against the
  baseline tree, by hand.

**Who ruled:** the 2.10 plan, adopted by the owner on 2026-11-29. Its D1 places the map in this SIP.

**As built** (`squadops.remote_execution.place_map`; the seam is `change_request._scenario_refusals`):

| Point | As built | Why |
|---|---|---|
| **The document** | `squadops.place_map/1`, which names the reader that read it, the tree it was read on, its provenance, and the observation kinds it lists whole (`enumerates`). Its states come first at the play's start, with no reading and no route. Every other state names the reading that says a play is in it and its route from the start, in the reader's vocabulary | A state is bounded and declared, so the map says which states it read and how each was reached |
| **Engine-neutral** | Core reads an observation's or an action's `path` argument as an instance path, and its `name` argument as a value's name, whatever the reader | As the scenario is (R5.8): the reader's vocabulary is data, and so is its map |
| **Versioned against the baseline** | A map read on another tree, or by another reader than the one that runs the cycle's scenarios, fails the proposal task before the model is asked, naming both | A map of another tree describes another place. Refusing the proposer for the framework's stale input would ask it to fix what it can't |
| **What's checked** | Every setup and step action's target, every `wait_until`'s observation, and every assertion | A wait on an unmapped path fails the setup on every tree, as an assertion on one does |
| **Context** | A path is looked up in the context the observation names. An action's target is looked up in any context, since the vocabulary's actions name none | A path the client holds may be absent from the server, and the reverse: the R5.18 `wrong_context` reading, caught before a play |
| **Which actions need a control** | The map names the reader's actions that act on a control (`controls`; Roblox's is `click_gui`). Only their targets must be actionable in some state. Every other action that names a path needs only the path to be there (added after the Spark's review, 2026-11-29) | A move to a part (item 1, #3330) acts on nothing, and a part's `actionable` doesn't apply, so holding it to one refuses every such move |
| **Values the read doesn't list** | Of a kind the map `enumerates`, a value it doesn't list is unmapped. Of any other kind, such as a property outside the read's stated set, it's left to the play | A map can list every attribute it read, and can't list every property a class has |
| **An added instance** | What it holds is added with it, so a child of an added panel is reachable | A scenario that clicks a button on a panel the change adds names the panel once |
| **An addition's context** | An addition may name the one context it's added in. Without one it's added in every context. `adds_what_is_there` reads the map in that context, so an addition the map holds only in another context is accepted, and reads there (added after the Spark's review) | Without it, a value the map holds in the server and the change adds in the client could be neither added nor read |
| **The proposer's view** | `request.proposal_place_map`: each state with its reading and route; each instance once, with its class, its context, and what it is in each state where that differs; each value with its type; and how to write `adds`. It goes on the product tree's line, so a product given no map renders the request it always did | The proposer is shown what the check reads, so the check refuses only what the proposer could have seen |
| **An empty `adds`** | It's left out of the document and its hash, as `moves_goals` is | Every change request stored before this keeps its identity: a test pins one's hash from main |

**Not built in this part, and placed under #3332:**
- **Part 2, the read itself:** built, below.
- **Part 3, the map per baseline:** built, below. A cycle whose squad reads a map is given one, or fails before
  its proposal is generated.
- **A state-aware check:** the check asks whether a clicked control is actionable in some state, not in the state
  the play has reached at that step. The proposer is shown each state's readings, and a person still rules on the
  route.

**Part 2 as built: the read** (2026-11-29, #3332):

| Point | As built | Why |
|---|---|---|
| **The operation** | A second served operation, `roblox-studio/read_place_state`. Its scenario is the state's: the setup waits for the play to start, takes the state's route and waits for its reading, its one assertion is that reading, and it takes no steps. After the setup, the harness's `map` program reads the session in the server and then the client, and the result carries `place_state.json`. The stage is timed as `map_s` | The same transaction as a play: the place's pins, Studio in front, the place's state read before and after, the reset. A map of a state is read only once that state's reading holds |
| **The program** (`harness/map.luau`) | It walks Workspace, ReplicatedStorage and Lighting in both contexts, ServerStorage and Teams on the server, and `@player`, with the character walked as `@player.Character`. It records each instance's class; whether a GUI object or screen is shown, as `observe.luau` reads `visible`; and whether a player can act on it: a shown, active button or text box, an enabled prompt, or a click detector with a reach. It lists every attribute and every ValueBase's value with its type, and a stated property set. Scripts and cameras are left out, and so is every player's character under Workspace (after the Spark's review): on a server with more than one player there's no session player, and none is walked. A name holding a dot is named as skipped | A character's model under Workspace carries its account's name, which a map never names |
| **The states** | Declared as `squadops.place_states/1`: the reading that says a play has started, and each state with its reading and a non-empty route. Core builds each state's scenario and assembles the map from the reads, then reads the map back before it's written | A state is the product owner's declaration, and the read proves it: one whose reading doesn't hold after its route writes no map |
| **The evidence** | A state read is redacted, then gzipped and base64-encoded, in as many parts as the evidence limit needs (`place_state.<n>-of-<total>.gz.b64`, each under 255 KiB). Core reassembles it and refuses a part missing, repeated, or from a read of another count | A whole place's state is about 4 MB as JSON, and `result_defects` refuses any evidence item past 256 KiB (#3049). The first build returned one JSON item, which worked only by hand. A test of a 20,000-instance read through the runner now holds the result to `result_defects`. Packed, Tower Ascension's state is about 200 KiB |
| **The version** | `PROVIDER_VERSION` stays 2, since `play_scenario` reads exactly what it did. A state read is named by its operation, and its `ran_with` names the `map` program's digest | Moving the version would requalify the worker's Studio for a play that didn't change |
| **By hand** | `scripts/dev/studio_read_place_map.py <repo> <states> <out>` names the map by the identity of every file committed at the repository's head, as a Campaign names a baseline. It refuses a repository with an uncommitted change, and a map written inside the repository. It prints counts only | The map names the product's structure, so it's kept beside the place, outside the repository |

**The live read** (2026-11-29, on the Mac's pinned Studio, the test place and Tower Ascension's baseline `83efdfe467e8`): three
states, the start and two the declaration names, each of about 13,300 to 13,500 instances and 17,100 to 17,600 values, and no path
the vocabulary can't address. Read against that map:
- the qualification scenario has no finding;
- the 2.9.1 hand play's route is refused at its third step, a click, as `not_actionable`. That's the click the play
  failed on, so the check catches before any play what that play spent itself to find.

The first live read refused one declared state: its reading didn't hold after its route. The declaration was wrong
about where that route leads on the test place. So the state is declared as where it does lead, and its reading
holds. That's the read refusing a state that isn't one, as designed.

**What part 3 owes the proposer's view:** a map of this size can't be shown whole, so the proposer will get a reduced
view, and the check keeps the whole map:
- it lists the GUI, the player, everything actionable and every value, with plain parts counted by their container;
- it says what it leaves out;
- a test pins its size on a map this large;
- an addition the view leaves out and the map holds is refused naming the full map.

**Part 3 as built: a map per baseline, and the proposer's view** (2026-11-30, #3332; with SIP-0118 R5.9). Part 3's
design was agreed with the Spark lane before it was built, after five points of its review:

| Point | As built | Why |
|---|---|---|
| **The contract** | `game.place_map` (mode `play`, over `qa.run_remote_operation`). `roblox-studio-qa` version 2 declares it, with the tool `read_place_state`, and the Roblox development profile needs it of the qa role (SIP-0118 R5.9). `scenario_operation` leaves it out, and `map_operation` resolves it | One contract gives one tool (`tool_request`). Both contracts run an operation in `play` mode, so without the exclusion every Roblox scenario read two suppliers and was refused. A test on the record the deploy's squad gets pins both |
| **Required at creation** | Creation's tool check reads every offered contract's tools, so a Roblox cycle whose worker can't serve `read_place_state` is refused at creation | A proposal now depends on the worker being online, and a missing worker must be found at creation, not 75 s into a read |
| **The states** | *(Superseded by R5.46: the states are kept with the Project, and none declared is the start of a play.)* The product's declaration, `.squadops/place_states.json` at the pinned commit. Its owner can reserve the path from a cycle's change. A cycle whose record offers the map, on a product that declares none, fails at provisioning, before the proposal's generation | A refusal at validation would spend a whole generation to refuse every scenario criterion |
| **Where it's read** | `product_proposal_input`, at `RunProvisioning.prepare`, through the runtime's own port (`RegistryRemoteExecution`). The read is owned by the cycle and its Campaign, as a baseline's play is, so a cancel stops it | Before the proposal is composed, so the map reaches its input |
| **The cache** | A map is stored in the vault (`place_map`) under (project, tree, the states' digest, the digest of the serving worker's tools), and is reused only on all four. When the live workers that serve the read hold different tools, the map is read fresh and never reused. The map's provenance carries the key | A changed states file, or a harness fix that moves the worker's tools, would otherwise reuse a map nobody read on them (the Spark's review) |
| **A state not reached** | A read that doesn't complete, that the requester can't read, or whose reading didn't hold after its route fails the run as infrastructure (`INFRASTRUCTURE_FAILED`). Nothing is stored | A setup wait that times out doesn't stop a scenario, so without the check a map labelled with one state could hold another. Infrastructure, so the certification's record counts it apart from the squad's attempts |
| **The reader's declarations** | Each state read carries the kinds its read lists whole and its actions that act on a control. The map takes them from the read | Core names no engine, so the reader says which of its kinds and actions these are |
| **The proposer's view** | `map_view`: within 30,000 characters it lists the controls a player can act on, then the screens, then each value of a kind the map lists whole (the client's first), then the rest of the GUI, then other values, then the rest. What it leaves out is counted by container, the largest first, and the prompt says it's a selection and that the check reads the whole map. An addition the view leaves out and the map holds is refused naming the whole map | A whole place's map is about 13,000 instances a state. Shown whole, it would be far past a request's room. On Tower Ascension's map the view lists 138 instances and 103 values and counts the rest in 41 lines |

**Its tests:**
- **The wiring:** `test_a_proposal_on_a_mapped_place_is_given_its_map`, entered at `RunProvisioning.prepare` on the real
  clone at the record's head.
- **The read:** `tests/unit/cycles/test_place_map_read.py` covers each state being read, owned and keyed; the cache's
  four keys; workers with different tools; a state not read or not reached; no declared states; a squad that reads no
  map; and no vocabulary.
- **The view:** its size on a map of 13,000 instances, its tier order under a tight budget, its container sums, and a
  small map shown whole.

**Not built:**
- **A state-aware check:** a click is held to actionable in some state, not in the state the play has reached at that
  step.
- **The certification copy's states file:** the Spark lane drafts it from the MacBook lane's declaration, and the
  owner rules on it, as the goal set was ruled.

**Its limit.** A scenario that passes the check reads only what is there. That doesn't make it sound: the ruling
still reads it. A headless criterion's test is written by the build, after the proposal, so the seam can't read
the types in it. Its type mistakes stay the ruling's to catch, and the map shows the proposer each value's type.

**The tests:**
- **The seam,** in `tests/unit/capabilities/test_strategy_propose_product_increment.py`, entered at the proposal
  handler's `handle()`:
  - an unmapped click is returned by name and revised with `adds`, which is stored with the request;
  - a key written as text where the place holds a number is returned by name;
  - a map read on another tree fails the task before the model is asked.
- **The check,** in `tests/unit/remote_execution/test_place_map.py`: each way a scenario reaches past the map, the
  map document's refusals, and the identity of a request that adds nothing.

## R5.40 A move to a named instance, arriving within a tolerance or by a declared reading (#3330, 2026-11-30; R5.8, R5.39; the 2.10 plan's item 1, D1)

**What changed.** `roblox-studio/1` gains two actions. Each fails the setup, naming its target, when it doesn't
arrive:
- **`move_to_instance {path, tolerance, deadline_s}`** walks the character to a named part or model, and arrives
  when the character's root is within `tolerance` studs of it in three dimensions.
  - **The target's position** is read from the place: a part's `Position`, or a model's `WorldPivot`, never typed by
    the scenario.
  - **The play log records** the target, its position, where the character ended and the distance.
  - **A walk that stands still short of the target** for 3 s reads as stopped short, apart from a deadline. That's a
    blocked path, or the engine giving its move up. Motion under 0.1 stud is standing still, since a character
    idling under physics jitters by hundredths (after the Spark's review). Since R5.50 a stopped walk is asked
    again from where it stands, twice at most, before it fails.
- **`move_until {path, observe, expect, deadline_s}`** walks the character to a named instance, and arrives when the
  declared reading holds.
  - **What it's for:** a target behind a gameplay transition, such as a teleport that freezes the character, is
    waited out by its reading, never by a fixed sleep.
  - **The play log records** where the character stood when the reading first held. That's the transition's
    evidence: a teleport puts it far from the instance walked to.
  - **A reading that already holds before the walk** fails the setup: it can't show the arrival, and a criterion
    meant to show a transition would pass on a play where none happened (after the Spark's review).

**The reader keeps its id.** The two actions are additive: no existing action reads differently, and every frozen
`roblox-studio/1` scenario stays valid. A cycle's kept vocabulary copy without them refuses a scenario that uses
them when it's frozen, by name. D1's "the vocabulary's next version" is recorded as the vocabulary's content digest:
- each play's `ran_with` names it (`vocabulary`), beside the reader's id;
- a frozen criterion names it through its supplier skillset's digest, which covers the kept vocabulary file.

The Spark lane agreed both, 2026-11-30. Items 2 and 7 move the digest the same way.

**The evidence.**
- **Why:** #3298's live proof had to type the portal's point, with its height corrected by hand.
- **Read live on 2026-11-30,** on the Mac's pinned Studio, the local test place and Tower Ascension's baseline, from
  this branch:
  - **A walk to a part** (tolerance 5) arrived 1.9 studs from it.
  - **A `move_until` to an instance behind a teleport** held its reading, and the character then stood several
    hundred studs from the target: a teleport, not a walk. The scenario's assertion passed.
  - **A walk with a 0.1-stud tolerance** stopped short 2.6 studs from its target and stood still. The setup failed,
    naming the target and the distance.

**Where it reaches:** the place map's check (R5.39) treats both as actions that name a path, so only the path must
be on the map; neither acts on a control. `play-scenario-authoring` lists both, and prefers `move_to_instance` to a
typed point.

**The tests** are in `tests/unit/remote_execution/test_roblox_studio_move_to_instance.py`, entered at
`RobloxStudioRunner.run`:
- an arrival at a part and at a model, with what the log records;
- a walk that stops short;
- a target that isn't there;
- a transition's reading holding, with where it held;
- a reading that never holds.

## R5.41 Readings compared across steps (#3331, 2026-11-30; R5.8, R5.39; the 2.10 plan's item 2, D1)

**What changed.** An assertion can compare an observation with an earlier step's reading, not only with a
constant. It's for timers, counters, health and rewards.
- **The schema (`squadops.scenario/1`, engine-neutral):**
  - **`take_reading {name, observe}`** takes a named reading. It's the framework's action, as the comparisons are,
    so a reader that supports comparisons declares it in its vocabulary.
  - **Three ops name a reading in `from`:**
    - `changed` and `unchanged`: equality with the reading, for any scalar;
    - `changed_by {band: [lo, hi]}`: the change from the reading lies within the band. `per_second: true` divides
      the change by the measured elapsed time.
  - **`changed_by` needs numbers.** A text value is numbered only as `as` declares: `number`, or `clock` (`M:SS` or
    `H:MM:SS`, in seconds). It's never inferred from the text's shape, since a `1:05` might be a score (the Spark
    lane's review).
  - **What a declaration may say:** a comparison is an assertion's, never a wait's. Each `from` names a reading the
    setup or the steps take, and no reading name repeats. Old scenarios keep their digest, since the new keys are
    absent from them.
- **The Studio executor:**
  - **A reading** records its value, its play session, and when it was asked for and answered.
  - **A comparing assertion** reads the later value. The elapsed time is measured between the two reads' midpoints,
    never the declared hold, and its error bound is half the sum of the two reads' durations.
  - **The play log carries** both readings, the elapsed time, its bound and the verdict, as numbers, for each
    comparison. The verdict is decided at the point estimate.
  - **Two play sessions are never compared:** a reading from another session reads `missing`. It can't happen
    today, since a play's readings live in its own log. The guard is there for a reading carried across plays.
  - **The record:** its `observed` names both values, the elapsed time with its bound, and the change. Its
    `expected` names the op, the reading, the band and the numbering.
- **The seam:**
  - **The place map's check (R5.39)** reads `take_reading`'s observation as one in its own right. It types
    `changed_by` at both ends, so a boolean, or text without `as`, is `value_mistyped`.
  - **§24ej's shapes** gain `unchanged_on_added`: absent at both reads is unchanged, so it passes on the baseline.
- **The vocabulary** gains `take_reading`, additively. The reader stays `roblox-studio/1`, and its digest moves
  (R5.40).
- **The skill:** `play-scenario-authoring` teaches readings and comparisons, and leaves room for the play's own
  overhead. A text clock read `as: clock` is a second coarse at each read, so its band widens by that second at
  each end (the Spark lane's review).

**The evidence.** 2.9 recorded two limits of a single read at a fixed time:
- a value stuck inside a band passes it;
- the band's margin is thin, because the value's zero and the hold's start are offset by the play's setup.

Two readings compared with each other are independent of both.

**Read live on 2026-11-30,** on the Mac's pinned Studio, the local test place and Tower Ascension's baseline, from
this branch, on two engine properties:
- **The game's clock** (`Workspace.DistributedGameTime`), compared across a hold declared as 3 s. The time measured
  was 3.29 s (±0.08), and the clock changed by 1.0005 a second, inside the band [0.8, 1.2]: passed.
- **A constant** (`Workspace.Gravity`) read with `changed` didn't change: failed, as a stuck value must.

**The tests:**
- `tests/unit/remote_execution/test_scenario_comparisons.py`: the schema's reads and refusals, each op's verdict, and
  the numbering;
- `test_roblox_studio_comparisons.py`, entered at the runner:
  - a clock across a two-second hold, judged on the measured time;
  - a stuck value failing;
  - a reading from another session refused;
- `test_place_map.py`: a comparison checked at both its ends.
## R5.42 A multi-client effect is a declared gap (#3336, 2026-11-30; SIP-0109 §24ek; the 2.10 plan's item 7, D1)

**What changed.**
- **A criterion names how many clients its effect needs,** as `players`, 1 by default.
- **Above 1 is refused at the seam** (`multi_client_criterion`). No vocabulary plays a second client yet, so such an
  effect can only be declared as a coverage gap (SIP-0109 §24ek), which the ruling accepts by its id.
- **The multi-client path itself isn't built in 2.10.**

**Why a field and not the text:** matching the words would refuse a correct criterion about "the player's party",
and pass one that names a second client in a way the match misses (the Spark lane's review). A multi-client effect
written as single-client fails its play, or is caught by the ruler. The seam can't catch that.

**Who ruled:** the 2.10 plan, adopted by the owner on 2026-11-29.

**The tests:** `test_strategy_propose_product_increment.py`, at `handle()`: a criterion with `players: 2` is
returned by name. `play-scenario-authoring` says a criterion that needs another player sets `players`, and is
declared as a gap.

## R5.43 One screenshot per play step, tied to its play (#3333, 2026-11-30; R5.18, R5.36; the 2.10 plan's item 4, D1)

**What changed.** After each setup and step action, the Studio executor takes a screenshot.
- **The capture:** it uses StudioMCP's `screen_capture`, which Studio marks read-only and which answers Studio's own
  view, never the Mac's desktop. It's called with no camera arguments, so the view never moves. It's re-encoded by
  macOS `sips` to 1,280 px at quality 60 (about 450 KB raw to under 100 KB) to fit the evidence limit.
- **The evidence:** each screenshot is an evidence item, `play_screenshot.<n>.jpg` (a base64 JPEG). Beside them is
  an index, `play_screenshots.json` (`squadops.play_screenshots/1`). Each entry names its phase, step and action,
  its play's source revision, place baseline, scenario digest and play session, and the image's sha256.
- **The check:** `screenshot_defects` joins `result_defects`. It refuses a screenshot whose identifiers aren't its
  play's, one whose bytes aren't its digest, one the index lists that's missing, and one with no index at all.
- **A capture that fails** is named on its step's log entry (`not taken: …`) and never fails the play. A screenshot
  is evidence for a visual review, never an assertion.

**What it can't prove.** A visual review reads the screenshots and says what they can't show. Nothing passes or
fails on them.

**A screenshot is private evidence.** The HUD a play shows can carry the session player's account name. An image
can't be redacted as text is (R5.18). So screenshots stay in the run's evidence:
- a Release's records withhold them by their names and the index's schema (#3348, extended by the Spark lane);
- they're never posted to a pull request or an issue.

**The evidence.**
- **Why screenshots:** a scenario's assertions read values. What a player sees (a menu hidden for a state, a HUD
  laid out wrong) had no record of its own, which 2.9.1's hand plays showed.
- **Read live on 2026-11-30,** on the Mac's pinned Studio and the local test place, from this branch:
  - the qualification scenario's three setup steps each left a screenshot, taken during play, with the player's
    GUI on screen;
  - the index tied each to the play, and `result_defects` read none;
  - the three were about 46 to 96 KB as base64.

**The tests,** in `tests/unit/remote_execution/test_roblox_studio_screenshots.py`, entered at the runner:
- a screenshot per step, each naming its play;
- a failed capture named on its step, with the play going on;
- four refusals: another session, another scenario, changed bytes and a missing image;
- an image with no index.

## R5.44 A correction that leaves the candidate as it was isn't followed by a replay (#3309, 2026-12-03; R4.4, R5.1, R5.32, R5.38; the 2.10 plan's item 11, taken with it)

**What changed.** A played task is no longer dispatched again by a correction round. When a round's repair isn't
in the candidate's tree, the reading in hand is routed as a replay's would have been, and the candidate isn't
played a second time on the same tree.

**The evidence.** The 2.9 certification window's case 1, 2026-11-28, read again on the deploy's records on
2026-12-03:
- two played tasks of one run each had a setup failure that R5.32 attributed, and each got its one correction;
- each repair wrote no file. The first was `cap_exhausted` on its call and on its one retry, and the second read
  `empty`. Every completion token of the three calls was reasoning;
- each round was refunded as an empty emission, and the route answered "continue", which re-dispatches the failed
  task. The run's four `play_scenario` operations are two per task, and each task's second followed its empty
  repair;
- each replay's screen then read "this task's one setup-failure correction was already spent" and accepted the play
  unverified. So the replay could change nothing, and the record of the repair said only that one was dispatched.

**The gap.** "Continue" is right for a task that authors its own work: its re-dispatch writes something new. A
step that runs an operation authors nothing (R4.4). The tree it would read changes only when a repair is accepted
or kept, and each of those comes with its own re-run (R4.4, R5.38). So every "continue" a correction round answers
for a played task replays a tree that has already been read. An empty repair is the plainest case. A refused
re-run, a repair whose files were dropped and a failed repair step are the same.

**As built** (`dispatched_flow_executor.NOT_REPLAYED`, answered by `_handle_task_outcome` and taken by
`_TaskOutcomeRouter.route`; `setup_failure_correction.unrepaired_reading`):

| Point | As built | Why |
|---|---|---|
| **Which rounds** | Every correction round of a task that runs an operation whose answer was "continue": an empty repair, a refused or failed one, and a re-run short of what keeps it | None of them changed the tree a replay would read |
| **Which tasks** | Only a task that runs an operation (`TaskType.runs_an_operation`). A task that authors a suite or source is re-dispatched as before | Its re-dispatch is a new authoring, which is what the refund is for |
| **A retry before any correction** | Unchanged: a play that returned no reading is dispatched again | Nothing was read, so nothing would be repeated |
| **A setup failure's round** (R5.32) | The refused play is given back as it was before the refusal: succeeded, every assertion not executed, no row touched. It is what the replay's screen returned | R5.32 spends one correction per task, and this was it |
| **What its record says** | The kept `setup_attribution.json` gains `repair_not_applied`, the round's own sentence: for an empty repair, that it emitted no content, with its signature | Before, the record said a repair was dispatched and nothing of what became of it |
| **An executed failure's round** (R5.1) | The same failed reading goes to the next round, which is told what became of the last repair. The budget and the refund allowance end it, as before | A replay would have failed the same way and reached the same round |
| **What the repair cycle is told** | SIP-0109 §24em's brief adds, for an attributed play whose own correction left the candidate as it was, that its files are as they were, and the sentence the run recorded | Item 11's "a repair's provenance reaches the row-8 repair cycle": the successor can tell a failure nobody repaired from one whose repair never reached the tree |

**Not changed.** R5.32's six conditions and its one correction per task, the correction budget, the refund's
allowance, and what a refunded round hands back to the run. No repair is recorded as accepted for a play given back.

**Not built.**
- **A larger completion budget for a repair that ran out.** The issue's second option names it. The handler
  already retries a `cap_exhausted` call once with the fact (`_cap_exhausted_fact`). A budget sized to the file is a
  change to the repair's own call, and it isn't made here.
- **A second sample of a flaky play.** A replay on an unchanged tree was also a second reading of the same tree.
  No rule read it as one, and a provider's own attempts are where a play that didn't settle is tried again.

**The tests**, in `tests/unit/cycles/test_setup_failure_correction.py`, enter at the two calls the dispatcher makes
for a play, `screen` then `route`, over real run state, with only the correction protocol's answer supplied:
- a setup failure whose repair wrote nothing is given back without a "continue", with its rows untouched, the
  attribution saying what became of the repair, no repair recorded as accepted and the round refunded;
- an executed failure whose repair wrote nothing goes to its next round on the same reading and ends as exhausted
  after one refund;
- a task that authors a suite is still re-dispatched after an empty repair;
- a play given back with no sentence recorded still says its repair wasn't applied.

The first two fail on main `b0ee87c1`, where the route goes on to the re-dispatch's supply.
`tests/unit/campaigns/test_prior_cycle.py` holds the brief's sentence.

**Who ruled.** The 2.10 plan, adopted by the owner on 2026-11-29: "#3309, a correction that emits nothing is not
retested", taken with item 11. The Spark lane, which owns this code, widened it from an empty repair to every round
that leaves the tree as it was, for the reason in "The gap".

# R4. Revision 4 (2026-11-09): Roblox as skillsets, a provider and a development profile

**What prompted it.** SIP-0116, Agent Skillsets, was accepted on 2026-11-09. The owner split it from Capability-Backed
Agents after revision 3's *specialty* turned out to rebuild that SIP's assembly rules beside the stack and
development-profile seams. SIP-0116 names this SIP as its first consumer and leaves three things to this revision:
- the engine operations as a provider's implementations of engine-neutral capability contracts, each with a
  verification mode (its §6.1 and §6.2);
- the proposal for `qa.run_remote_operation` as a plannable task type (its §6.3);
- the worker registry its `worker` tool location relies on (its §8).

**Where §R3, §R2 or the body differs, this section governs.** They're kept as the record of what was proposed.

**The rule: the development profile requires, the selected agents supply, and the provider executes.**

**What stands from revision 3, unchanged:**
- the remote-execution contract (R3.3);
- Roblox as proven, and the Studio transaction (R3.6);
- the assertion protocol (R3.7);
- the product and publishing (R3.8);
- the owner's decisions D2–D5, D9 and D10. D7 and D8 are read as R4.4 and R4.8 say.

## R5.45 The worker's proof covers the tools it calls, and every tool's name (#3425, 2026-12-04; R2.4, R5.21, R5.29)

**What changed.** The tool digest that pins the Studio worker's proof (`studio_tools`, the count and a digest) covers two
things:
- every tool's **name**, so a tool added or removed still unproves the worker;
- the whole definitions of only the tools the worker **sends** (`CALLED_TOOLS`): its read-only allow-list,
  `execute_luau`, the play controls and `screen_capture`.

A definition change in a tool it never sends no longer moves the pin. Each tool's own digest (#3230) still names
every change, in the qualification record's `tools_changed` and in a refusal.
- **What a sendable tool needs:** a session refuses, at construction, a tool it could send outside `CALLED_TOOLS`,
  so the set is the one place one is named. A new send path (as `screen_capture` once was) has to add its tool there
  first (the Spark lane's review).
- **Every earlier proof reads `NotProved` once after this ships.** It was written in the old digest. The refusal then
  says the tools were proved on another digest "(no tool was added, removed or changed)", because the per-tool digests
  and names all match. That is the change of digest, and one requalification per worker writes the new one.

**The evidence.** Studio updated itself to 0.749.0.7491426. Requalifying the Mac's worker on it (2026-12-04, the
owner's "go"), play 1 completed with both assertions passing. Play 2 then read `not_executed: NotProved`: the reset
had relaunched Studio, and `open_cloud_invoke`, `generate_mesh`, `generate_scene` and `generate_texture` came back
with other definitions, with nothing installed. The worker calls none of them. Digesting the whole list meant any
launch could unprove the worker, and a requalification couldn't pass across its own reset. The 2.8 notes record the
same churn.

**The tests:** `test_roblox_studio_tool_digest.py`. An unused tool changing leaves the pin. A called tool changing,
or a tool added or removed, moves it. A play runs at the runner after an unused tool was rewritten.

**What it doesn't cover:** an unused tool's change that alters Studio's behaviour through a tool the worker does call.
The called tools' definitions and the qualification's two plays are what prove that.

## R5.46 A place's states are kept with the Project, and a Project that declares none is mapped at the start of a play (#3443, 2026-12-05; R5.39; SIP-0112 H.40)

**What changed.** R5.39 read a place's declared states from the product's own repository,
`.squadops/place_states.json` at the pinned commit, and failed the run when the product declared none. Now:

| | Before | Now |
|---|---|---|
| **Where the states are declared** | A file in the product's repository | The Project's Development Configuration, `technical.place_states` (SIP-0112 H.40), registered with `squadops projects configure`. The map's read takes them at the configuration revision the cycle pinned |
| **The product's repository** | Read for the file at the pinned commit; its owner could reserve the path | Not read for states at all. There is no fallback to the file, and nothing to reserve |
| **A broken declaration** | Found when a proposal's run read it | Refused when it is recorded, naming the defect, and read strictly again at the map's read |
| **No declaration** | The run failed before the proposal's generation | The states are the start of a play and nothing past it. The map's cache keys them as `start-only/1`, a value of its own |
| **`ready`** | Required: the reading that says a play has started | Optional. Where none is declared, the provider's own start of a play is the condition, and each declared state's setup is its route and its reading's wait |

**The start of states with no `ready` asserts nothing.** Its scenario has no setup and declares no assertion, which
R5.47 lets through for the map's read alone. A play that didn't start doesn't complete, and that already fails the
run as infrastructure. A completed read is the start reached, and no record is asked for. A record that didn't pass
still fails it, and every declared reading still needs its passed record.

**The map says how its start was known.** Its provenance carries `started_by`: the declared ready reading, or the
provider's own start of a play.

**The limit of an undeclared start, stated so a reader of a map knows which moment it shows.** The provider's start
of a play is the session's player having a character on the client. A game with a title or loading screen may not
have built its GUI at that moment, so a start-only map can hold less than a play sees a second later. A Project
whose owner declares a `ready` reading is mapped when that reading holds.

**The evidence.**
- A Roblox product on the Spark declared no states on any branch, so from 2026-11-30 no proposal on it could run.
  Nothing named that before a run: it was found on 2026-12-04, when a diagnostic's Campaign was about to launch.
- The same day a skills replay showed what a proposer does with no source for a place's real paths: in six of six
  generations its scenarios read under a GUI root the product doesn't have (SIP-0118 R5.12). So the map is kept, and
  only its hard requirement goes.
- No live proposal had run with a map on either lane's box before this.

**Not built here, so silence doesn't read as done.**
- **The squad drafting a place's states for the owner's approval** (#3444). Until then states past the start are
  written by the owner, in the reader's vocabulary.
- **A declared state whose route broke** still fails the run as infrastructure, naming the state. Nothing redrafts it.
- **No migration of a declaration from a product.** No product held the file: the one live declaration is the
  MacBook lane's, held outside every repository, and reaches a Project only when its owner registers it.

**Who ruled.** The owner, in the Spark session on 2026-12-05: asked whether the states have to be in the product,
then for the approach's costs and alternatives, they chose the recommended one and said they don't want a SquadOps
file stored with the product. The Spark lane built this part; the MacBook lane reviewed the design, chose how an
undeclared start is let through, and built that half (R5.47).
## R5.47 A place map's start read may assert nothing; a play still may not (#3442, 2026-12-05; R5.8, R5.39)

**What changed.** A scenario that asserts nothing is admitted only when its caller says so:
`read_declaration`, `frozen_scenario` and `handed_scenario_defects` take `may_assert_nothing`, default False.
- **Who passes it:** the Studio provider, for `read_place_state` only, and R5.46's start read, for a place with no
  declared `ready`. Its condition is the provider's own start wait: the session's player has a character on the
  client, which a play that didn't start never passes, so it reads `interrupted` or `not_executed` as before.
- **A play's scenario that asserts nothing is still refused,** before Studio is touched, with the text it always
  had ("a scenario that asserts nothing verifies nothing"). A play verifies a criterion, and an empty one would
  complete with nothing judged.
- **The result check:** `result_defects` checks the request's named assertion against the declared ones only when
  the scenario declares some. A scenario with none names no criterion's assertion, and its `named_assertion` is read
  as text only.
- **Only an empty list is admitted.** A value that isn't a list, or an assertion that's malformed, is refused as
  before.
- **A provider that serves `read_place_state` passes the flag, or a place with no declared states gets no map.**
  Once R5.46 ships, a start read that asserts nothing is the default for every provider that serves the map. Today
  only `roblox-studio` serves it. The fixture runner calls `handed_scenario_defects` without the flag, and no fixture
  skillset offers `game.place_map`, so no machinery Campaign reaches a start read. A second provider's author adds the
  flag with the operation, or every undeclared start is refused as asserting nothing.

**Why this shape.** R5.46 reads a start-only map when a product declares no states, with no `ready` reading to
assert. Two shapes were weighed with the Spark lane on 2026-12-05:
- **This one:** a scoped rule beside the one `read_place_state` already has (it takes no steps).
- **The reader's vocabulary gaining a `started` reading for core to assert:** it would put reader data in core's
  default, and core's operators can't say "present" (`absent` is the only presence test). Adding one would move the
  vocabulary digest every play's facts carry.

R5.46 owns the start-only states and how their read is judged. This section owns only the parse, the provider and the
result check.

**The tests:** `test_roblox_studio_place_map_read.py`, entered at the runner with a request taken off the wire:
- a start read that asserts nothing completes, with no records and no result defects, and its map read;
- a play of the same scenario is refused before Studio is touched;
- a named assertion its scenario doesn't declare is still a defect when the scenario declares some.

`test_scenario.py`: only an empty list is admitted, and without the flag an empty one is refused at both entry
points. Eight planted defects were caught.

**Who ruled:** the owner chose, in the Spark lane's session on 2026-12-04, not to store a SquadOps file with the
product. That ruling is R5.46's. The split and this shape were agreed between the lanes, and the MacBook lane built it.

## R5.48 A dedicated worker's window can repeat daily inside its span (#3466, 2026-12-06; R5.33, R5.37)

**What changed.** R5.33's condition 1 read one span, start ≤ now < end, and the runbook said to write a new one for
each period. An optional fifth setting, `ROBLOX_STUDIO_WINDOW_DAILY`, written `HH:MM-HH:MM`, now narrows the span to
those hours of each day:

| | Before | Now |
|---|---|---|
| **The window** | start ≤ now < end | The same, and, when daily hours are written, the time of day inside them |
| **Whose clock** | The system's, against two instants with offsets | The same. The time of day is read in the **start's** UTC offset, so a clock in UTC reads the same hours |
| **Hours past midnight** | — | Wrap: `23:00-07:00` holds from 23:00 to 06:59:59 the next morning. The end is outside, as the span's is |
| **A value that can't be read** | — | Refused at each check as `window_unreadable`, as a broken start or end is: not two times `HH:MM-HH:MM`, an hour past 23 or a minute past 59, the same time twice, or a line written empty. Nothing is defaulted |
| **Absent** | — | The span alone, as before |

Every read of the window uses the one check: condition 1, the clock again before the activation, and the guard's
read before the first input action (R5.37 point 4). The refusals keep their names (`outside_window`,
`outside_window_at_activation`, `outside_window_before_input`), so a record doesn't say whether the span or the hours
closed it.

**The limit, stated.** The hours are read in the start's fixed offset. A period that crosses a change of the clocks
keeps the old offset, so its hours move by one against the wall clock. The runbook says to write a new start after
one.

**Why.** The 2.10 certification runs its rehearsals and its counted Campaign on nights the Mac's owner gives over,
through the cut. With one span, each night needed the file edited and the worker restarted, and a restart needs an
unlocked, idle Mac and resets Studio, so one missed evening lost the night. With daily hours, one restart covers the
period.

**The values stay the owner's** (D16, #3193): the code ships with none, and no lane writes them.

**The tests:** `test_roblox_studio_front.py`, entered at the runner with a request off the wire. It covers:
- hours past midnight, read before and after it, and on a clock in UTC;
- a play outside the hours inside the span, at the hours' end, inside the hours past the span, and at an hour that
  is inside them only in UTC: each refused, with nothing sent;
- the hours ending between condition 1 and the activation, and between the activation and the first input;
- each unreadable value.

`test_worker_main.py` enters at `build_worker` from the environment and reads the hours on the runner's policy.
Nine planted defects were caught. A tenth, the clock before the activation reading the span alone, survived until
its test was added.

**Who ruled.** The owner, in the MacBook session on 2026-12-06: a nightly window until the cut, and this setting
built. The MacBook lane built it.

## R5.49 A Project pins the place it plays on, and a worker refuses any other (#3475, 2026-12-06; R5.17, R5.46)

**What was wrong.** A Studio worker holds one place: its settings pin one place file and its non-script baseline
digest, and R5.17 checks the place against that pin before each play. Nothing said which place a request's Project
plays on. Once a second Roblox Project exists, a play for it sent while the worker holds the first one's place would
sync its scripts into that place, play it, and report a result on a world the Project never runs in. It was found by
reading the adapter for a second Project, before one existed. No play ran on a wrong place.

**What changed.**
- **The pin is the place states' (R5.46).** `squadops.place_states/2` adds `place`: the non-script baseline digest of
  the place the Project plays on, as the harness's baseline program reads it, 64 lowercase hex characters. `/1` is
  still read and pins none. One owner-registered document says both what states the place has and which place it is.
  `DevelopmentConfiguration.pinned_place` reads it.
- **Every play's request carries it.** `RemoteOperationRequest.place` is required of every caller, never defaulted,
  so the type check names a builder that forgot it. On the wire it is sent only when set, so a stored request that
  pins none reads as it did. One function reads it from the configuration revision the cycle pins, never the
  Project's newest (`source_checkout.pinned_place`), for:
  - the place map's state reads (`place_map_read`);
  - delivery's and the baseline step's scenario plays (`scenario_runs_for`);
  - the in-cycle operation, through the input `operation_place`, which the executor lays in at dispatch.
- **The dev tools pin a place too.** A tool run by hand on the Mac pins the place its worker settings hold
  (`held_place`). One that takes `--project` pins the place the Project's current configuration names, and stops
  if it names none.
- **The worker refuses before anything touches Studio.** A request that pins another place, or none, is
  `not_executed` and `tool_unready`, and the reason's words say which. Neither is the candidate's fault, and the
  mark is what keeps a blocked increment from a repair cycle (row 8): with it, the increment is retried and then
  escalated (rows 10 and 11). A request that pins none reaches a worker only by a bug, since creation refuses its
  Project.
- **Where the pinned revision can't be read:**
  - at creation, it refuses the cycle, naming why;
  - at dispatch, it ends the run as infrastructure;
  - at delivery, each reading is absent with the reason.
- **A Project that pins no place is refused at cycle creation.** The Studio authority's rule `place_pinned` reads the
  place from the product view, built from the cycle's pinned revision, so no proposal or build is spent on a cycle
  whose every play would be refused.

**How a Campaign reads each refusal** (each seam that plays):

| Seam | Pins another place | Pins none |
|---|---|---|
| Cycle creation | — | refused by `place_pinned`, as an authorization finding |
| The place map's read, before a proposal | the state read doesn't complete, and the run fails as infrastructure (R5.39) | as for another place |
| The in-cycle operation | its checks are not executed, and the run is blocked, never failed. No in-run correction takes it up: the setup-failure correction needs a completed reading with no environment refusal | as for another place |
| The baseline step, and delivery's plays | the reading is for want of a worker (`tool_unready`), so the increment is retried (row 10) and then escalated (row 11), never repaired | as for another place |

**What it needs before a play.** Each Project that plays on Studio registers its place states as `/2` with its
place's digest, on its owner's word (R5.46). The worker is deployed before the runtime: a worker built before this
refuses `place` as an unknown key, and a runtime built before it sends none, which this worker refuses.

**The tests:** the runner refuses both cases before a session opens; through `Worker.serve()`, a request for another
place is refused and the next for the held place plays; the wire carries the place and leaves it out when there is
none; creation reads the place from the pinned revision and the authority refuses none; the dispatch, delivery and
map reads each pin the revision's place. Seven planted defects in the check and the wire were caught.

**Part 2: the worker registers the place it holds** (#3481).
- **What travels:** the Studio worker's `tool_versions` carries `place`, the baseline digest it holds
  (`PLACE_FACT`). A place is no tool's version. It travels there because that map already crosses registration, the
  session store, the route and `workers list` with no schema change, and because a place map is keyed on what it was
  read with. `WorkerSession.place` reads it, and nothing else spells the key. `workers show` names it on its own line.
- **Who reads it:** `no_worker_for` takes the Project's place, and counts only a worker that registered it. A worker
  that registered none is never assumed to hold it. Three callers pass it, each refusing in the same words (no
  worker holds the place, and each serving worker's place named):
  - cycle creation, from the product view, as an availability finding, so a Campaign waits and never escalates;
  - dispatch, from the cycle's pinned revision, ending the run `worker_unavailable`;
  - the queue, from the request: `not_executed`, taken by no worker, retried and never repaired.
- **The worker's own check stays the authority.** The registered place is what the worker held when it registered.
  An operation that reaches a worker holding another place is still refused there.
- **Intended:** the place map's cache key is a digest of the serving workers' `tool_versions`. So every Project's map
  is read once more after this deploys, and from then on a map read on one place is never reused for a worker that
  holds another.

**Who ruled:** the owner said "Yes go" in the MacBook lane's session on 2026-12-06 to building it. The pin's place
in the place states, and refusing at creation, were agreed with the Spark lane the same day. It merges after the
2.10 counted run, so the worker that is certified is the one that was rehearsed.

## R5.50 A walk that stops short is asked again from where it stands (#3508, 2026-12-08; R5.40)

**What was wrong.** `move_to_instance` asked the engine's navigation once. A walk that stood still short of its
target for 3 s failed the step, and a play's setup with it. On 2026-12-08, in baseline route plays for the 2.10
certification's second set, one target was reached in four walks of six from the same scenario setup, target,
tolerance and deadline. The other two stood still short of it, below a step of about two studs at a doorway. A walk
whose outcome depends on where the character happened to start is a flaky play. A squad's own scenarios meet it too,
and a stall on a candidate's play reads as `setup_failed`, which is attributed to the candidate.

**What changed.**
- **A stall is asked again.** After a walk stops short, the navigation is asked again to the same target from where
  the character stands, up to `WALK_ASKED_AGAIN` (2) times.
- **One deadline.** The asks share the walk's own `deadline_s`; asking again never extends it.
- **The play log records each ask:** where the character stood and how far it was from the target. A walk that
  arrives after asking again reads as arrived, with its asks listed, so a rescued walk is told apart from a clean one.
- **A walk that stalls on every ask fails as before,** and its reason says how often it was asked again.
- **What it leaves alone:** `move_to` to a point, whose walk may end in a teleport, and `move_until`, which arrives by
  its reading. Neither reads a stall.

**The tests:** `test_roblox_studio_move_to_instance.py`, entered at the runner over the stand-in `StudioMCP`, whose
navigation can stop short on given asks (`navigation_stops`). A walk that stops short once and then arrives; one that
stops short on every ask. Four planted defects were caught: no ask again, the ask sent to where the character stood
rather than to the target, the asks not recorded, and asking without a bound.

**Who ruled:** the Spark lane recommended it on 2026-12-08 from the measured stall rate, for the 2.10 certification's
final deploy, so the squad's own walks are covered as well as the routes the lanes wrote. The MacBook lane built it
as a fix to its own worker. No owner ruling was asked, since it changes no rule a scenario or a criterion is written
to. It changes no scenario's vocabulary, so the vocabulary's digest is unchanged.

## R4.1 What takes the specialty's place

Revision 3 gathered Roblox integration into one unit, the `game-dev-roblox` specialty. Revision 4 has no such unit.
Each of its parts is a declaration in a seam that owns it:

| revision 3 | revision 4 | owned by |
|---|---|---|
| the specialty and the bootstrap's specialty table | four kinds of declared thing: the `game_dev_roblox` development profile, the skillsets `roblox-increment-design`, `roblox-luau-dev` and `roblox-studio-qa` (the companion's R4.3), the `roblox-studio` provider, and a squad profile whose agents carry the skillsets | SIP-0072 and SIP-0116 §5.1; SIP-0116 §4; this SIP (R4.2); SIP-0075 and SIP-0116 §5.2 |
| the squad profile's `specialties` field | each agent's `skillsets` field. Selecting the stack equips no one | SIP-0116 §5.2 |
| the core package `src/squadops/specialties/game_dev_roblox/` | not built. The skillsets are directories under `src/squadops/prompts/skillsets/`, the game contracts are declarations in `squadops.capabilities`, and the development profile is data in `squadops.stacks` | SIP-0116 §4.2 and §6.1; the companion's R4.2 |
| *playbooks* | skills: `SKILL.md` files inside the skillsets. *Playbook* is kept for what a squad follows | SIP-0116 §7 |
| fragments under `prompts/fragments/game-dev-roblox/` | the skills, and the development profile's own text fields | SIP-0116 §7 (Q54) |
| an operation id named in a plan (`game-dev-roblox.play_scenario`) | a plan names a contract and a mode. The provider maps them to its operation (R4.3) | SIP-0116 §6.1 |
| the specialty's digest in the profile snapshot hash, re-resolved by every cycle | the skillset record beside the roster hash, the kept copy of skill content, and the Campaign's pin with its recorded transition | SIP-0116 §10 |
| preflight against the resolved specialty | the coverage, declaration, authorization and availability outcomes at creation, and the plan gate's check on the routed agent | SIP-0116 §9 |
| the trigger for plugin machinery (R3.1) | a capability pack, in 3.x, carries the skillset directories unchanged and adds the provider's packaging | SIP-0116 §4.3 and §11 |

## R4.2 The provider, which is what this SIP owns

- **`roblox-studio` is the execution provider.** Its adapter is `adapters/remote_execution/game_dev_roblox_studio/`,
  behind `ports/remote_execution/`. It owns the Studio transaction, the harness, its operations and their result
  readers, the deny list and its compatibility checks (R3.6). It runs on a registered worker.
- **`lune` is the headless provider:** the Luau runner in the QA container (#2906). A language is core, as R3.2 says.
- **A skillset names providers; it holds none.** `roblox-studio-qa` lists both under `prerequisites` and requests
  `roblox-studio`'s operation under `tools`, at the `worker` location. The worker registry of R3.3 says which worker
  serves a provider.
- **R2.1's table stands,** with "a provider and the skillsets that use it" in place of "an engine integration
  plugin". Core runs operations, and a provider declares them and reads their results.
- **No engine name in core** (R3.2 stands). The game contracts are engine-neutral, and orchestration reads `TaskType`
  properties and the cycle's skillset record.

## R4.3 Operations implement contracts

The companion defines the game contracts once (its R4.2). Roblox's providers implement them:

| contract | task type | mode | provider and operation | basis |
|---|---|---|---|---|
| `game.increment_design` | `strategy.propose_increment` | none | none: an authored change request, whose play scenarios the harness reads | R3.7 |
| `game.gameplay_implementation` | `development.develop` | none | none: authored source | S6 |
| `game.unit_tests` | `qa.test` | `headless` | `lune`: the `luau` runner kind, with the skillset's test loader | S2: the game's modules need the loader; phase 2c |
| `game.scenario_verification` | `qa.run_remote_operation` | `play` | `roblox-studio`: `play_scenario` | S1: play, input and read-back proven |

- **A plan never names an operation id.** It names the contract and the mode. The handler reads the cycle's skillset
  record for the supplying skillset, takes that skillset's tool request, and resolves it in the provider's operation
  table: the argument schema, the required worker capability and the result reader.
- **Refusals:** a contract or mode the cycle's requirements don't name is refused at the plan gate (SIP-0116 §9). A
  duplicate operation registration is refused at bootstrap.
- **An operation is qualified by its provider,** so R3.6's ids drop the `game-dev-roblox.` prefix: `play_scenario`,
  `sync_source`, `read_console` and `capture`, of `roblox-studio`.
- **Three of the four run inside the transaction.** `play_scenario` is the whole transaction for one frozen scenario.
  It uses `sync_source` before play, `read_console` to collect the session's records, and `capture` for
  supplementary evidence. None of those three is planned by itself in the first milestone.

## R4.4 `qa.run_remote_operation`, the first new plannable type

SIP-0116 §6.3 makes each new plannable type its own proposal and names this one as the first. The proposal:

| part | what it is |
|---|---|
| the type | a member of the central enum, served by the `qa` role. It carries a contract, a mode and its frozen inputs by artifact reference |
| planning | `plannable`, and outside `base@1`. It's offered only where a cycle's requirements name a contract over it and the routed QA agent supplies that contract. A cycle on any existing stack is offered today's types |
| the handler | engine-neutral. It requests the tool, stages inputs from the vault, waits for the fenced result and passes it to the provider's reader |
| expected artifacts | the assertion records of R3.7, and the evidence bundle: the console, the source manifest, the baseline digests, and the provider, worker and tool versions |
| footprint | it authors no source. An edit made in the editor returns as a new revision through `apply_workspace_patch` (R3.6) |
| correction mapping | an executed failure in the application routes to the dev repair, which loads the dev skillset's skills by lineage (SIP-0116 §7.1). `not_executed` and `interrupted` route to no repair, and the run reads `blocked_unverified`. A re-run after a repair is an operation and loads no skills |
| verifier seams | the PR that builds it carries the table CLAUDE.md's "Typed checks" asks for: each seam that evaluates the task's criteria, the tree it sees, and its outcome when the worker's evidence is absent |
| the wire | it carries 2.7's dispatch identity (#2932) |

- **D7 stands, read this way:** the operation ids are the provider's, and "planning made property-driven" is
  SIP-0116's `plannable` property and offered set, built in its phase 2. `_KNOWN_BUILD_TASK_TYPES` becomes derived
  from the base set there.
- **It's proved with a fixture provider first,** with no Studio and no worker (phase 2a).

## R4.5 Verification modes

R2.4's modes take SIP-0116 §6.2's names, a closed list: `build` (R2.4's static / build), `headless` (new, Q67),
`editor`, `play` (runtime / play), `multiplayer` and `capture` (graphical capture). **Supporting one mode implies no
other.** R2.4's rule stands: a check that didn't run reads not executed.

| mode | Roblox, on the evidence | declared by `roblox-studio-qa` in the first milestone |
|---|---|---|
| `build` | S2 built a place with Rojo, and all 137 files mapped. No check reads a build result, and no build runs on the worker | no |
| `headless` | Lune runs pure-Luau tests (the 2.6 spike). The game's instance-tree requires need the loader (S2) | **yes,** for `game.unit_tests` |
| `editor` | proven in S1: `execute_luau` in the edit place reads and writes scripts and instances. The transaction uses it for sync and read-back | no: no contract in the first milestone runs in it |
| `play` | proven in S1, unattended, with input | **yes,** for `game.scenario_verification` |
| `multiplayer` | not proven | no |
| `capture` | works in S1, as supplementary evidence | no: no criterion depends on it |

- **A profile can require only a mode a skillset declares.** So a requirement for an undeclared mode is refused at
  creation as a declaration outcome, and nothing unproven reads as passing.
- **SIP-0116's Appendix A lists what the platform can support** (`headless`, `editor`, `play`, `capture`). This table
  is what the first skillset declares. A later contract that needs `editor` or `capture` adds the mode with its
  proof. Appendix A's "a Rojo build isn't proven" reads as this table's `build` row: S2 built a place, and `build`
  as a verification mode is unproven.
- **R2.4's Godot and Unity columns** stand as claims to prove, under the new names. Unity's EditMode tests are
  `editor`, and its PlayMode and built-player tests are `play` (R2.5 keeps the three apart as separate operations).

## R4.6 The guarantees, and what holds the boundary

R3.4's guarantees are kept, and SIP-0116 now supplies them:
- **Checked at creation and at the plan gate** (its §9), on the agent each responsibility routes to.
- **Recorded and held** (its §10): the skillset record, the kept copy of skill content, and the Campaign's pin. A
  change to the equipment assigned to a Campaign's work stops its next launch with the changed parts named.
- **Provider and reader code can't be kept with a cycle.** So the worker registers its provider version, its Studio
  version and the digest of its tool schemas, and each operation's evidence records them. An operation is pinned to
  what it was proved on and reads `not_executed` on a mismatch. A resume after a redeploy names the change of deploy
  in the record (SIP-0116 §10).
- **The product's eligibility rules (R3.8) are the provider's compatibility checks.** SIP-0116 §8 checks each tool
  request against them at creation. A product that fails one is refused as an authorization outcome, naming the tool
  and the rule.
- **The development profile is selected explicitly** (Q58). A Luau runner in the product's derived profile never
  selects `game_dev_roblox` and never implies Studio. Which field carries the selection for a Campaign is settled
  with SIP-0112, by its amendment in the PR that builds it.

**The isolation test** (R3.1's, re-cut) holds the boundary:
- a platform's or provider's name appears only in the skillset directories, the development profile's entry, the
  squad profiles, the adapter directory and the worker root's configuration section;
- the adapter imports only its port and an allowed list. That list is the first draft of the interface a capability
  pack's provider will be written against.

## R4.7 Delivery

**The dependency order** replaces R3.9's:
1. SIP-0116's phases 1 and 2: the declarations, the record and coverage (its ledger);
2. phase 2a: `qa.run_remote_operation` (R4.4) and the companion's game contracts, proved with a fixture provider;
3. phase 2b: remote execution. SIP-0116's phase 4 (tools) builds with its worker registry;
4. phases 2c–2e: the Luau runner, the Studio adapter and the assertion harness;
5. SIP-0116's phases 3, 5 and 6: skills, the Campaign's pin and lessons;
6. phase 2f: the companion's squad. The `game_dev_roblox` profile's requirements are switched on only after
   SIP-0116's phases 2–6 have shipped;
7. phase 3: the demonstration.

The ledger is re-cut to match. Godot, Unity and GameBench-01 are unchanged, each after Roblox.

**R2.10's two definitions of done stand:** "engine integration works" is this SIP's, for phases 2a–2e, and "the squad
can build and improve a playable game" is the companion's.

## R4.8 Decisions and questions

The plan's D1–D10 stand as the owner accepted them on 2026-11-08. Two are read against SIP-0116:

| # | decision | in revision 4 |
|---|---|---|
| D7 | one engine-neutral task type with operation ids; planning property-driven | stands. The type is R4.4's. The operation ids are the provider's, and a plan names a contract and mode. The property is SIP-0116's `plannable` |
| D8 | `game-dev-<engine>` naming for specialty identifiers | stands for the development profile (`game_dev_roblox`), the squad profiles, the adapter directory, the plans, the branches and the issue label. Skillset and provider ids are in SIP-0116's platform-first form (`roblox-increment-design`, `roblox-luau-dev`, `roblox-studio-qa`; `roblox-studio`, `lune`), by **Q68** |

**Q68, ruled by the owner on 2026-11-09 ("approve as recommended"):** skillset ids keep SIP-0116's platform-first
form, and the Roblox dev skillset is `roblox-luau-dev`, so that every Roblox skillset sorts together. D8 named the
*specialty's* identifiers for that purpose, before skillset ids existed. SIP-0116's examples write the id as
`luau-dev`; they're marked illustrative, and its §17b records the name.

**Ruled the same day, with the same words,** revision 4's design calls:
- the product's eligibility rules are the provider's compatibility checks, refused at creation as an authorization
  outcome (R4.6);
- the first Roblox skillset declares `headless` and `play` only (R4.5);
- the companion's fourth contract, `game.increment_design`, with a strategy skillset, and its builder with no step in
  the first milestone (its R4.2).

**Accepted by the owner on 2026-11-10** ("accept 2405 then 2841"), as SIP-0117, with the companion accepted after it.

---

# R3. Revision 3 (2026-11-08): an in-tree specialty, and what the spikes proved

**What prompted it.** The owner asked for game development proved without building a plugin architecture first,
and without closing the door on other specialists such as a designer. The game-dev-roblox plan
(`docs/plans/game-dev-roblox-plan.md`, PR #2972) is that design. Its spikes ran on 2026-11-08 against a private copy
of Tower Ascension, its gate came out go, and **the owner accepted its decisions D1–D10 the same day** ("accept
D1-D10, write revision 3"). **Where §R2 or the body differs, this section governs, and §R4 governs all three.** §R2
and the body are kept as the record of what was proposed. Its *specialty* and *playbooks* are superseded by §R4.

**The boundary with the companion is unchanged:** this SIP is how an engine is integrated, and the companion is how
a squad uses it. What changes is the mechanism both register through.

## R3.1 The specialty, in-tree, with a boundary shaped like a plugin

- **The plugin machinery waits for a trigger.** That means discovery, installation, external packaging, the
  manifest validated without running plugin code, a versioned SPI and the plugin lifecycle (R2.3). It's built when:
  - a second specialty duplicates the bootstrap wiring;
  - or a specialty must ship on its own cadence;
  - or someone outside the team writes one;
  - or a second specialty needs task types of its own. Then the host-owned task-type lookup is the first piece to
    build (the companion's designer test).
- **Until then, Roblox integration is the `game-dev-roblox` specialty,** built in-tree on seams that already exist:

  | need | the existing seam |
  |---|---|
  | route a step to a role | the handler registry and the squad profile's `serves_roles` |
  | a roster and its models | a squad profile |
  | prompt text | PromptService fragments, under a directory of the specialty's name |
  | treat game steps differently | `TaskType` properties and lookup tables, never a check on an engine's name |
  | evidence | SIP-0096's executed-passed, executed-failed and not executed |
  | I/O | a port, an adapter behind it, and a composition root that binds it |

- **The extraction boundary is four named places:**
  - the core package (`src/squadops/specialties/game_dev_roblox/`);
  - the adapter (`adapters/remote_execution/game_dev_roblox_studio/`);
  - the fragments (`src/squadops/prompts/fragments/game-dev-roblox/`);
  - the worker root's configuration section.

  An isolation test holds them: only the bootstrap's specialty table and the worker's composition root reach in,
  and the specialty imports core only from an allowed list. **That list is the plugin interface's first draft,**
  written from what the specialty actually uses.
- **Naming:** every engine-specific identifier is `game-dev-<engine>` (`game-dev-unity` would be next), and shared
  execution infrastructure keeps generic names (`ports/remote_execution/`, `/api/v1/workers`).

## R3.2 What core owns, and what the specialty owns

R2.1's table stands with "the specialty" in place of "an engine integration plugin", and two refinements:
- **A language is core, an engine is a specialty.** The Luau runner (#2906) is a language in the derived profile,
  like Python or JavaScript. Studio, play sessions and the place are `game-dev-roblox`.
- **No engine name in core.** Orchestration consults `TaskType` properties and tables (CLAUDE.md's task-type rules
  3 and 4). Engine specifics stay behind operation ids (R3.5).

## R3.3 The remote-execution contract, specified (R2.2 kept)

- **The worker connects outward.** Studio has no Linux build, and its MCP server is reached only through a local
  stdio proxy, so the squad on the Spark reaches Studio through a worker on the MacBook. **The body's inbound
  SSH transport (§5.4, FR-06, §9.2) is replaced:** the worker connects outward to the runtime API over Tailscale, so
  no port opens on the MacBook. The spike proved the path (S4: `/health` in 14 ms, no credentials).
- **Delivery is pull, claim and result:**

  | step | what happens |
  |---|---|
  | register | the worker session registers its identity, platform, tool versions and the operations it serves |
  | claim | at most one assignment, with an assignment id, an attempt number, a lease id and an expiry |
  | heartbeat | renews the lease while the transaction runs |
  | result | fenced by assignment, attempt, worker-session and lease ids. A result whose ids aren't current is refused and recorded, so a late completion never satisfies a newer attempt |
  | cancel | seen at the next heartbeat; the worker stops, resets and submits `interrupted` |
  | expiry | frees the assignment for a new attempt; the next claim on that worker begins with reconcile-and-reset |

- **It reuses 2.7's contracts:**
  - #2932's echo convention for fencing, with a durable token of its own, because a lease outlives a runtime
    restart;
  - the vault's `store()` with #2931's durability for the worker's evidence.
- **`not_executed` and `interrupted` are kept apart,** before and after the play session starts, and neither reads
  as a failure or a pass.
- **The worker's authority is the assignment's:** it reads only its inputs, writes only its result and evidence,
  and has a service account scoped to those calls (D3).
- **Health** is the canonical vocabulary, with *busy* as a lease (R2.2 and Q38 stand).

## R3.4 Registration, deferred (R2.3), and the guarantees kept without it

R2.3's manifest, `requires_spi` and provider pins wait for the trigger (R3.1). The runtime guarantees they gave
are kept another way:
- **Resolved once, pinned for the Campaign:** at creation, the squad profile's `specialties` field resolves to the
  specialty's declaration, operations, handlers, readers, playbooks and permissions. Its digest enters the profile
  snapshot hash (`compute_profile_snapshot_hash`, stamped as each cycle's `squad_profile_snapshot_ref`). SIP-0110's
  `rebind` event is the precedent for a recorded re-binding.
- **Detected, since in-tree code can't be replayed:** every cycle re-resolves and compares digests. A difference
  stops the Campaign with a named reason.
- **Preflight at creation:** the specialty resolves, its operations name a registered worker that serves them, and
  the product meets its eligibility rules. **At the plan gate:** every task and operation in the plan is one the
  resolved specialty serves.
- **The provider and reader pins become the specialty's digest,** recorded in the evidence.

## R3.5 Task types and planning

- **One engine-neutral task type, `qa.run_remote_operation`,** a member of the central enum, carries an operation
  id (`game-dev-roblox.play_scenario`) as its argument. The enum's properties, routing and correction tables work
  unchanged. Code is written and repaired by `development.develop` and `development.repair`, with the specialty's
  context. A specialty enum was rejected: `task_types._member_or_none` reads any value outside the central enum as
  `None`, so its types would read `False` on every property, silently.
- **The operation id resolves through the specialty table:** argument schema, provider, required worker
  capability and result reader. An unknown id is refused at the plan gate, and a duplicate at bootstrap.
- **Planning becomes property-driven.** Today the planner offers, and the plan parser accepts, a fixed set of three
  task types (`_KNOWN_BUILD_TASK_TYPES` in `cycles/implementation_plan.py`), so `qa.run_remote_operation` couldn't
  reach a plan. A `TaskType` property marks the plannable types instead, and the prompt's list and the parser's
  check read it. **Scope (agreed 2026-11-08):** set on today's three and `qa.run_remote_operation` only. Every
  further plannable type is its own proposal, with its handler, expected artifacts, footprint rules, correction
  mapping and verifier seams.

## R3.6 Roblox, as proven (R2.4's Roblox column, R2.6 and R2.7)

**The spike (S1) ran against Studio's MCP server through its stdio proxy, on a local copy of the game.**

| mode (R2.4) | Roblox, after S1 |
|---|---|
| static / build | **a Rojo build proven** (S2): one sync rule gives `.local.luau` the `LocalScript` class Studio assigns, and all 137 files map. Luau analysis isn't proven |
| editor | **proven through MCP's `execute_luau` in the edit place,** which reads and writes scripts and instances. **It replaces the body's Studio command-line `RunScript` (FR-10, §9.3),** which nothing tested and the plan doesn't use |
| runtime / play | **proven, unattended,** including with Studio behind other windows. The server and client are each scriptable, and input works: a click on a UI element by instance path, held keys, and character navigation (to within 0.7 studs) |
| multiplayer | **not proven, and not in the plan** |
| graphical capture | **works, as supplementary evidence only.** No criterion depends on it |

**The tool facts the adapter is built on:**
- **38 tools.** Some write to Roblox's servers: `open_cloud_invoke`, `upload_image`, `insert_asset`, `create_skill`,
  `edit_skill` and the `generate_*` family. The deny-by-default allow-list refuses them.
- **`execute_luau` takes a required `datamodel_type`:** `Edit`, or `Server` or `Client` during play.
- **A result is capped at 100,000 characters** and reports success when truncated, so readers page and refuse a
  truncated page.
- **A blocking call has no timeout** (`PreloadAsync` hung the tool twice), so every call has a deadline and the
  harness makes no unbounded blocking call.
- **`_G` persists between calls,** so the harness clears its own state.
- **A restarted Studio has a new id,** so the worker confirms Studio by identity (R3.6's bindings), not by id.

**The transaction (strengthens R2.6 and R2.7):**
- **The lease covers the whole transaction:** stage → sync → verify the tested state → play → collect → stop and
  reset.
- **Bound to:** the Studio confirmed by `PlaceId` 0 and its baseline digest, the place file and its baseline file,
  the source manifest (path, digest and class per script), and the scenario's digest.
- **The adapter owns sync (D10).** It writes the manifest's scripts into Studio through a fixed harness program,
  with the class from the repository's mapping, and removes what the manifest drops. **The worker's Studio has no
  Script Sync link:** S1 found that links on a local place are lost on every Studio restart, and that a live link
  writes Studio's edits straight to disk. Script Sync stays the game owners' own workflow.
- **The tested state is confirmed inside Studio:** every script read back (137 scripts, about 1.7 MB, in 1.6 s),
  and the non-script baseline digested in full before play and after stop (22,840 instances in 7.0 s; it caught a
  part moved 0.01 studs). The baseline covers a stated property set, not every property.
- **Reset:** play state resets on stop. The edit place resets from a read-only baseline file. Reopening Studio on
  that file without a person is phase 2d's to prove; until then a mismatch reads not executed.
- **Editor changes return as a revision (R2.7 kept):** with no Script Sync link, an edit made in Studio is found at
  read-back and returned as a file, through `apply_workspace_patch`, as revision B. A pass on A never accepts B, and
  a script that changes during a QA transaction fails it.
- **Typed operations:** `game-dev-roblox.sync_source`, `.play_scenario`, `.read_console` and `.capture`.
  `execute_luau` runs only the harness's fixed programs (sync, read-back, baseline and the frozen scenario).

## R3.7 The assertion protocol

- **Frozen before development:** the scenario, its fixtures, the expected outcomes and the reader, each by digest.
- **The harness** emits one structured record per assertion (its id, the observed and expected values, the result,
  the server or client context, the play-session id and the source revision). The reader reads only those
  records. Console prose never establishes a pass.
- **Outcomes kept apart:** `passed` and `failed` (executed), `missing`, `setup_failed`, `unsupported_input` and
  `wrong_context`. Only `failed` is an executed behavioural failure.
- **S1 showed the channel:** a structured line printed by the server came back through the console with its nonce.
  A game that opens on a title screen passes it in every scenario's setup.

## R3.8 The product, and publishing

- **The first game is a private copy:** `backspring-labs/z_tower-ascension`. Its integrations were swept: the
  Discord update-log workflow and two asset-upload scripts were removed.
- **Its place is a local, disconnected file (D2), not a test universe.** `PlaceId` reads 0, the game turns saving
  off without DataStore access, and the read-only baseline file is the reset point. Assets load under the owner's
  Studio login. **This replaces revision 2's test universe and place.**
- **Publishing is out of the first milestone.** FR-04's Open Cloud publishing and FR-14 stand as the design for a
  later milestone, with their own spike, scoped credentials and the owner's explicit authorization (D4). Nothing in
  this revision writes to a real game or its repository.
- **Eligibility, checked at preflight:**
  - the Script Sync layout as it is (R2.8);
  - no attributes or tags on scripts;
  - a footprint of scripts and runtime-created instances only.

## R3.9 Delivery

**The dependency order** replaces R2.10's:
1. phase 2a: the companion's seam, proved with a fixture;
2. phase 2b: remote execution;
3. phases 2c–2e: the Luau runner, the Studio adapter and the assertion harness;
4. phase 2f: the companion's squad;
5. phase 3: the demonstration.

Revision 2's M0 is re-cut as phase 2b, and R-1 as phases 2c–2e (the ledger). Godot, Unity and GameBench-01 are
unchanged, each after Roblox.

**R2.10's two definitions of done stand:**
- "engine integration works" is this SIP's, for Roblox phases 2b–2e;
- "the squad can build and improve a playable game" is the companion's.

## R3.10 Decisions (2026-11-08)

The plan's D1–D10, accepted by the owner on 2026-11-08, as they touch this SIP:

| # | decision | where |
|---|---|---|
| D2 | a local, disconnected place file; no test universe | R3.8 |
| D3 | a worker-only service account, scoped to its assignment | R3.3 |
| D4 | Open Cloud out of this milestone | R3.8 |
| D5 | typed, deny-by-default operations; `execute_luau` only through the harness | R3.6 |
| D7 | one engine-neutral task type with operation ids; planning property-driven | R3.5 |
| D8 | `game-dev-<engine>` naming | R3.1 |
| D9 | the two-document split kept; acceptance after renewed review | this revision; accepted 2026-11-10 |
| D10 | the adapter owns sync | R3.6 |

D1 (the claim) and D6 (parallel development) are the companion's and the plan's.

---

# R2. Revision 2 (2026-10-31): engine integration plugins

**What prompted it.** The owner's outside review of this draft asked for engine integration as versioned
plugins, Unity beside Roblox and Godot, the reusable remote-execution contract apart from game operations,
per-adapter verification modes, editor changes returned through the revision boundary, greenfield
blueprints apart from existing repositories, one delivery milestone per engine, and tailored squads. **Where
the body (§1–§12) differs, this section governs, and §R3 governs both.** The body is kept as the owner's draft, edited only where
it contradicted this section (§1, §4, §9.5, §10, §11).

**The boundary with the companion proposal.** This SIP is how an engine is integrated: the plugin, its
operations, its workers and its evidence. *Game Development Capability Packs and Squad Composition*
(`SIP-Game-Capability-Packs.md`) is how a squad uses it: which roles, which capabilities, which skills, and
the Project's own game content. Both register through one plugin foundation, defined there (its §4), so
there is one extension mechanism, not two.

## R2.1 What core owns, and what a plugin owns

| SquadOps core (no engine knowledge) | an engine integration plugin (versioned) |
|---|---|
| Cycle and Campaign orchestration, gates, the correction loop | the Game Project Contract's engine section and its schema version |
| plugin discovery, binding and pinning (the companion's foundation) | the engine adapter: the typed operations of R2.3 |
| permissions: which role may invoke which operation | scaffolding: the greenfield blueprint for its engine (R2.8) |
| worker registry, capability matching and scheduling (R2.2) | engine-specific checks and their result readers |
| source revisions, the live tree (SIP-0102), artifacts (the vault), verification (SIP-0096) | the verification modes it supports (R2.4), with worker requirements |
| evidence aggregation and the run's verdict | compatibility: engine versions, worker platforms, other plugins |

A plugin never orchestrates, never decides a gate and never writes a revision. It declares operations and
reads results. Core runs them.

## R2.2 The remote-execution contract, apart from game operations

The reusable part is engine-free:
- **A worker** registers its identity, platform, installed tools with versions, and capabilities (named,
  versioned strings such as `unity.editor.batchmode@6000.0`), and reports health in the canonical vocabulary
  (`online`, `degraded`, `recovering`, `offline`). *Busy* is a lease on its concurrency, not a health state
  (Q38's recommendation).
- **An operation** is a typed request: the operation name a plugin declared, its inputs by artifact
  reference (never a live tree), a timeout and an idempotency key. It returns a typed result, its evidence
  by artifact reference, and the worker and tool versions it ran with.
- **Scheduling** matches an operation's declared requirement to a worker that holds it, leases the worker,
  and reports `blocked_unverified` with the reason when none can (asleep, offline, missing the capability).
- **Inputs, outputs and verdicts reuse what exists.** Inputs are staged from the artifact vault, outputs are
  stored in it, and results enter SIP-0096's verification as executed-passed, executed-failed or not executed.
  The live tree stays the sandbox's (SIP-0102). **No parallel artifact, sandbox or verification path.**

Game operations (`build_place`, `run_editmode_tests`, `play_scenario`, …) are what a plugin declares on top
of it. Nothing game-specific is in the contract.

## R2.3 How a plugin registers, declares and exposes

A plugin is an installable package discovered by the companion's foundation (Switchboard, the host-owned
loader the console already uses; Capability-Backed Agents §21). Its manifest is **data the host validates
without executing plugin code**:

```yaml
plugin: squadops-engine-unity
version: 0.1.0
requires_spi: "1"
provides:
  engine: unity
  contract_schema: game-project-contract/unity@1
  blueprints: [unity-urp-3d-starter@1]
compatibility:
  engine_versions: [">=6000.0,<6001"]
  worker_platforms: [macos, windows, linux]   # each per operation below
depends_on: []
operations:
  - name: run_editmode_tests
    mode: editor
    requires: [unity.editor.batchmode]
    inputs: {source: revision, test_filter: string?}
    result: unity-test-results@1        # read by the plugin's result reader
  - name: run_playmode_tests
    mode: runtime_play
    requires: [unity.editor.batchmode]
    result: unity-test-results@1
  - name: build_player
    mode: static_build
    requires: [unity.editor.batchmode, unity.build_target.<target>]
    result: unity-build-report@1
  - name: run_player_tests
    mode: runtime_play
    requires: [unity.player.<target>]
    result: unity-test-results@1
```

- **Each operation maps, in full, to code the plugin supplies** (the second outside review, 2026-10-31):

  | operation + argument schema | → versioned provider | → required worker capability | → result schema and reader |
  |---|---|---|---|
  | `run_editmode_tests {source: revision, test_filter?}` | `unity-testrunner@0.1.0`, the plugin's executor for the operation | `unity.editor.batchmode` | `unity-test-results@1`, read by the plugin's reader |

  The **provider** is the plugin's executable side: the engine-specific command construction, staging and
  output collection for one operation on one worker platform. **Core schedules, enforces policy and runs the
  provider on the matched worker. It never constructs an engine command itself,** so engine logic can't
  migrate into core. The provider's version is pinned in the execution evidence beside the reader's.
- **Registration** is the manifest plus that code (providers and result readers), against a narrow,
  versioned SPI (Capability-Backed Agents §21: "packs ship code against a narrow SPI").
  A `requires_spi` mismatch refuses the plugin at preflight. It never loads with a warning.
- **An adapter directory is not the mechanism.** Discovery, the manifest, the SPI and the pin are.
- **Compatibility is checked at preflight**: the Project's engine version against the plugin's range, and each
  operation's requirement against a registered worker. A gap is a blocking or disclosed gap, as SIP-0112 H.4
  names a product's.
- **The bound plugin versions are pinned** in the Cycle's and the Campaign's snapshot, so evidence names the
  `plugin@version` that produced it.

## R2.4 Verification modes, per adapter

Each operation declares one mode. A check the adapter can't run, or didn't, reads **not executed**
(SIP-0096), never passed.

| mode | what it can show | Roblox | Godot | Unity |
|---|---|---|---|---|
| static / build | the project builds and its static checks hold | Rojo build of the place; Luau analysis | `--headless` import and export | batchmode compile; player build |
| editor | scripts and objects as the editor sees them | Studio `RunScript` (FR-10) | headless editor scripts | EditMode tests |
| runtime / play | the game running, driven by a scenario | Studio play controls and input simulation through Studio MCP (R2.6) | headless run with scripted input | PlayMode tests in the editor; tests in a built player |
| multiplayer | several clients and a server | Studio's local server test (to be proven on the worker) | per project | per project |
| graphical capture | what a player would see | Studio MCP capture (R2.6) | a rendering run (needs a GPU or software renderer) | built-player capture |

**Every cell is a claim to prove on the configured worker before it's relied on.** Until it is, the mode is
declared and its checks read not executed. This draft records no cell as proven.

## R2.5 Unity

- **Three kinds of test, never merged:** EditMode tests (in the editor, no play loop), PlayMode tests (in the
  editor's play mode) and tests in a built player. Each is its own operation and its own evidence.
- **Results are read from the test run's own results file,** not from the exit code. Unity's test runner is
  run in batchmode with its test platform and a results path, and the plugin's reader parses that file into
  per-test outcomes, so a run that collected nothing reads not executed. *The exact flags and the results
  format are verified on the worker before the reader is written.*
- **Scene, prefab and asset metadata are preserved:** `.unity`, `.prefab` and `.asset` files, and each asset's
  `.meta` file with its GUID (narrowed on the second outside review). **Allowed:** an intentional deletion or
  move of an asset together with its `.meta`, and a valid new `.meta` for a new asset. **A failed check:** a
  surviving asset whose `.meta` is missing, or whose GUID changed. References break silently on either.
- **The worker is chosen by capability.** The Unity editor isn't assumed to run on the Spark: licensing, the
  editor build for the platform, and GPU needs decide it, and an operation is scheduled on a worker that
  declares the editor version and build target it needs.

## R2.6 Roblox: the tool inventory, updated

FR-04 and FR-10 stand, with Studio MCP's current tools added as operations, **each validated on the
configured worker before any check relies on it**:
- **play controls:** start and stop a play session (play solo; a local server with clients, if available);
- **input simulation:** drive a character or UI with scripted input inside a play session;
- **capture:** screenshots of a play session, as evidence.

They are the runtime/play, multiplayer and capture modes of R2.4. MCP inspection is still never presented as
gameplay unless a play session ran and its scenario's assertions were read (FR-10's rule). *Which of these
the installed Studio MCP exposes, and under which names, is unverified here.* The worker's registration
records what it actually offers.

## R2.7 Editor-created changes return through the revision boundary

A change made in an editor (a Studio edit, a Unity scene or prefab saved, a Godot resource) never commits
itself. The worker returns the changed files as artifacts: Rojo-synced sources, serialized scenes and
prefabs, `.meta` files, resources. Core applies them as a workspace patch, a new revision of the live tree
(SIP-0102 `apply_workspace_patch`). They then go through the same acceptance as any change: the squad's
checks, the product's runner and the Campaign's gate. A change the worker can't return as files is not a
change SquadOps made.

## R2.8 Greenfield blueprints, and existing game repositories

- **A greenfield game** is created from an engine plugin's blueprint (SIP-0105's model). It may carry its Game
  Project Contract in its repository as product content.
- **An existing game keeps its conventions.** It is registered as SIP-0112 registers any product, with no
  mandatory onboarding edits. Its derived profile is read from its tree (SIP-0112 H.4), and its Game Project
  Contract is SquadOps Project metadata. This is Q37's recommendation, now the design.

## R2.9 Tailored squads

The body's "not … a separate game-specific squad" is replaced. **A tailored squad configuration of the
existing roles is supported:** a roster, models, capability packs and tool permissions composed for game
work. An optional specialist, such as a game designer, is a roster choice. The companion proposal defines the
composition, and this SIP adds no role.

## R2.10 Delivery: one milestone per engine, and two definitions of done

**Two things, verified separately:**
- **"Engine integration works"** (this SIP): the plugin loads and pins, its operations run on a matched worker,
  its results are read per test into SIP-0096's evidence, its unexecuted modes read not executed, and editor
  changes come back as revisions.
- **"The squad can build and improve a playable game"** (the companion): a tailored squad takes a small game
  increment from design to accepted source, with an actual player scenario and independent QA evidence.

**The dependency order** (the second outside review):
**F1** (the companion's foundation, proven with a fixture provider: registration, binding, invocation and
the result-provider contract, no worker) → **M0** (real remote-worker execution) → **R-1** (Roblox engine
integration) → the companion's Roblox pack and composition (F2–F4) → **F5** (the playable-game demonstration)
→ **U-1** (Unity, the generalization). F1 needs no worker, so neither waits on the other.

**One milestone per engine, each standing alone.** Roblox first. Godot and Unity follow, and Unity is the
check that the plugin contract generalizes. **No cross-engine benchmark is a prerequisite** for the first
useful Roblox squad. GameBench-01 on several engines (Appendix A) becomes a later, optional milestone.

## R2.11 The rulings (2026-10-31)

Ruled by the owner's outside reviewer, under the owner's delegation ("I'll have the reviewer answer the open
questions"):
- **Q37, where the Game Project Contract lives:** Project metadata by default, with no mandatory onboarding
  edits (R2.8). An optional copy in the repository declares its relationship to the record, export or
  authority. The game's goals stay in the Project's goal records.
- **Q38, the worker registry:** one generic, host-owned registry. Plugins declare requirements, and core
  matches and schedules workers. Health uses the canonical states, and *busy* is a concurrency lease (R2.2).
- **Q39, vocabulary:** *Game Project Contract*, *asset register*, *game quality*, *squad delivery* and
  *game checks* are adopted. The qualified term *plugin manifest* is kept for installable package metadata.
  The body's older terms (`game_project.yaml` as a requirement, *quality gates*, *game outcome*) are
  replaced when this SIP is accepted.

---

# 1. Purpose and Intent

Enable SquadOps squads to autonomously design, implement, validate, package, and iteratively improve playable games, initially targeting **Godot 4.x (GDScript)** and **Roblox (Luau)**.

This SIP is a *platform capability*, not an implementation plan for one game. Tailored squad configurations of the existing roles are supported (R2.9; the companion proposal composes them). It adds:

1. A target-neutral Game Project Contract.
2. Godot and Roblox target adapters.
3. Game-specific automated verification and evidence.
4. Asset tracking and governed packaging/publishing.
5. A reusable **Remote Tool Execution** capability for tools that cannot run on the squad's primary Linux host.
6. A controlled cross-platform GameBench reference game and performance measurements.

The primary operating model is **agents on DGX Spark (Linux)**. For Roblox Studio validation, the **MacBook (macOS)** serves as an on-demand **remote execution worker** reachable over the approved Tailscale/SSH path. The MacBook is **not** an agent, a separate squad, or a second orchestration authority.

Normal **Cycle → Pulse → Surge → Task** semantics remain unchanged: Cycle owns execution truth and recovery; the Cycle Orchestrator alone emits coordination pulses; Surges group related tasks without gating execution; tasks carry throughput.

**Outcome:** A squad takes game intent through verified, playable, reproducible output, including when verification requires a remote GUI-capable machine, while retaining traceability and measurement of both game quality and squad autonomy.

# 2. Background

SquadOps already coordinates specialized roles, task dependencies, artifact production, QA, and metrics. Game development requires additional concepts: worlds/scenes, player input, physics, collisions, game states, rendering, asset provenance, multiplayer and persistence (when requested), performance, and—critically—**playability**.

**Godot** supports a CLI/headless build-and-test workflow suitable for local Linux execution.

**Roblox** development can be represented as Git-tracked Luau plus Rojo project files and built into Roblox place artifacts. However, **Roblox Studio runs on macOS or Windows, not Linux**, so reliable Studio-dependent validation should execute on a supported remote host. The documented macOS executable is:

`/Applications/RobloxStudio.app/Contents/MacOS/RobloxStudio`

Roblox Studio documents `--task RunScript`, `--runScriptFile`, `--outputFile`, and `--quitAfterExecution`, which provide an automation entry point for scripted checks. Studio also exposes a separate MCP integration through:

`/Applications/RobloxStudio.app/Contents/MacOS/StudioMCP`

**Important distinction:** Studio CLI script execution, Studio MCP interaction, Rojo filesystem/build workflows, and Open Cloud publishing are separate mechanisms. None, individually, proves a completely unattended, display-free Roblox game-playtest solution. The adapter must report what was actually verified and what requires a GUI session or human involvement.

This SIP adopts the current SIP authoring standard: architectural intent and context first, testable requirements, implementation notes, executive summary, and explicit Definition of Done. It does not assign an unverified SIP number or roadmap version.

# 3. Problem Statements

1. No engine-neutral representation of game intent, playable behaviors, project metadata, or target capability requirements.
2. No standard Godot/Roblox bootstrap, build, run, test, export, or packaging operation.
3. No reliable game-specific QA that distinguishes a *compiling project* from a *working gameplay loop*.
4. No traceable game assets or game runtime evidence.
5. No cross-platform execution abstraction for workloads requiring macOS/Windows or a desktop session.
6. Risk of embedding MacBook-specific SSH logic in the Roblox adapter or granting squad agents broad remote shell access.
7. No worker discovery, availability/capability negotiation, timeout/cancellation, result transfer, or recovery protocol.
8. No distinction between a CLI script check, Studio edit-mode inspection, and a genuine simulated player/playtest.
9. No governed publishing boundary for Roblox Open Cloud or distributable Godot builds.
10. No repeatable cross-engine reference benchmark to assess progress in the game's quality *and* the framework's autonomy, quality, speed, and cost.

# 4. Scope

## Included

- Game project manifest and design artifacts.
- Godot 4.x / GDScript adapter with Linux-friendly headless execution and export.
- Roblox / Luau adapter using Rojo-compatible filesystem projects.
- Roblox Studio-based test and validation workflow on a registered macOS execution worker.
- Target-neutral capability requests and structured operation results.
- Remote worker discovery, authorization, task dispatch, staging, lifecycle, evidence collection, timeouts, cancellation, audit, and recovery.
- Game tests, quality gates, smoke tests, performance criteria, and runtime evidence.
- Source/asset provenance and governed publication.
- GameBench-01 implemented and scored against both engines.

## Explicit boundaries

- No new Game Developer agent role; existing roles are extended by capabilities and context, and composed into tailored squads (R2.9).
- No change to Cycle/Pulse/Surge/task coordination semantics.
- No assumption that Roblox Studio can run on Spark/Linux.
- No assertion that Studio GUI/player simulation can always run unattended in a login-free environment.
- No requirement for advanced 3D asset generation or AAA-quality content.
- Multiplayer, online persistence, storefront submission, marketplace moderation, and public launch are optional project requirements, not mandatory in GameBench-01.
- No unrestricted general-purpose remote shell API exposed to model agents.

# 5. Design Overview

## 5.1 Logical architecture

```text
Game Intent / GAME_DESIGN.md
             |
     Game Project Contract
             |
     SquadOps Cycle Orchestrator
     (sole coordination authority)
             |
   Tasks / non-gating Surges
             |
       Game Capability Port
          /       \
       Godot      Roblox
       Adapter    Adapter
         |          |
   Spark/Linux   Rojo + Luau
   Godot CLI          |
         |       Remote Tool Execution Port
         |          |
         |     Approved worker transport
         |       Tailscale + SSH
         |          |
         |     MacBook / macOS worker
         |     Roblox Studio CLI / MCP
         |          |
         +----------+
             |
    Build / Test / Evidence Results
             |
  QA Gates + Cycle Artifact Ledger
             |
      Benchmark / Outcomes
```

**Remote Tool Execution** is platform-neutral and reusable for other tools (e.g., future creative software) with a dedicated target adapter. The engine adapter declares a capability requirement; core infrastructure resolves an authorized worker and executes a bounded operation.

## 5.2 Game Project Contract

Each project MUST contain a machine-readable `game_project.yaml` and a human-readable `GAME_DESIGN.md`. Minimum dimensions:

- project ID, title, engine target and compatible version;
- game dimension, supported player counts/platforms;
- gameplay objective, required mechanics, player actions and controls;
- explicit win, failure, reset/replay paths;
- optional multiplayer, data persistence, physics, audio and visual requirements;
- QA quality gates and benchmark scenarios;
- output/package expectations and publishing policy.

Illustrative example (schema to be finalized during implementation):

```yaml
game:
  id: gamebench-01
  title: Collect & Escape
  target: roblox
  engine_version: current-supported
  dimension: 3d
  players: {min: 1, max: 1}
  gameplay:
    objective: collect five keys then reach the exit
    success_conditions: [all_keys_collected, exit_reached]
    failure_conditions: [hazard_triggered]
  verification:
    boot: true
    core_loop: true
    evidence_required: true
  publishing:
    mode: approval_required
```

## 5.3 Adapter contract

The target-neutral adapter MUST implement the logical lifecycle:

```text
detect
validate_environment
bootstrap
validate_project
build
run
test
capture_evidence
package
publish
```

Operations MUST return structured status, duration, failure classification, artifact/evidence references, engine/worker version, and correlation to task/Cycle identifiers. If unavailable or unsupported, results MUST say so explicitly rather than claiming a pass.

## 5.4 Remote Tool Execution: distributed worker, not agent

The MacBook is an **execution resource**. It must not make Cycle decisions, emit Pulses, assign tasks, adjudicate QA outcomes, or act autonomously as an agent. Its responsibilities are to stage validated inputs, invoke allowlisted local operations, stream/persist diagnostics, and return structured results/evidence.

An initial worker can be a narrow SSH-invoked executor rather than a continuously running control-plane service, provided it still meets capability discovery, identity, idempotency, status, cancellation, timeouts, and artifact contracts. Later implementations may use a persistent worker daemon without changing the port contract.

The worker is registered by logical ID and capabilities, not hardcoded hostnames in game logic:

```yaml
worker:
  id: macbook-studio-01
  platform: macos
  transport: ssh
  network: tailscale
  capabilities:
    - roblox.studio.cli.run_script
    - roblox.studio.cli.api_dump
    - roblox.studio.mcp  # optional, verified at registration
  concurrency: 1
  status: available
```

This is an example declaration, **not** evidence that all capabilities are configured or operational.

# 6. Functional Requirements

## FR-01 — Game intent and traceability

Strategy MUST define mechanics, controls, levels, player success/failure states, testable acceptance criteria, supported target(s), and a minimal game design brief. Gameplay behavior MUST be linked to existing SquadOps task/artifact and applicable PID/Use Case traceability.

## FR-02 — Target discovery

A Cycle selects `godot` or `roblox`; adapters advertise required tools/versions and supported operations. Unsupported requirements MUST fail validation before implementation tasks begin or generate explicit blocked conditions.

## FR-03 — Godot adapter

The Godot adapter MUST:

- discover and pin a compatible Godot version;
- bootstrap `project.godot`, scenes, resources, GDScript, UI, and basic physics/game state;
- validate import and project load;
- execute smoke/runtime checks through documented CLI/headless operations where supported;
- report script/runtime errors, test outputs and evidence;
- export configured platform builds and record export profile, hashes, and logs;
- avoid committing sensitive export credentials.

## FR-04 — Roblox adapter

The Roblox adapter MUST:

- bootstrap a Rojo-compatible Luau project;
- create script/world/service structure from source-controlled assets;
- build a `.rbxl`/`.rbxlx` place artifact where supported by the pinned Rojo version;
- use the MacBook Studio worker for Studio-required validation;
- invoke documented Studio CLI script execution with output files and appropriate exit behavior;
- optionally use Studio MCP for supported interactive inspection/edit operations, with separately reported capabilities;
- distinguish editor/script validation from actual play simulation;
- use Open Cloud for approved publishing where supported, recording place/universe IDs and returned version/result;
- surface constructs not fully represented by Rojo instead of silently discarding them.

## FR-05 — Worker registration and capability discovery

Remote execution MUST support:

- logical worker identity, OS/architecture, capability names and versions;
- configured transport and approved network reachability;
- availability/health probe (on demand or heartbeat);
- worker status: `available`, `busy`, `unavailable`, `degraded`;
- capability-specific preflight: installed Studio, CLI behavior, Rojo/project files, session availability where GUI operations are requested;
- explicit results when a worker is offline, sleeping, disconnected, unconfigured, or lacks a required session.

Worker requirements MUST be resolved by the infrastructure/capability layer, never by hardcoded `ssh macbook ...` strings inside agent prompts.

## FR-06 — Secure remote execution

The executor MUST:

- authenticate with scoped, key-based or equivalent approved transport over Tailscale/private network;
- run as a dedicated least-privileged local account where practical;
- accept **allowlisted named operations** with validated typed arguments, not arbitrary shell commands from agents;
- use per-Cycle/per-task isolated workspaces;
- verify staged input paths and artifact checksums;
- limit filesystem, secrets, and network access;
- prevent sensitive credentials from entering logs or source artifacts;
- enforce publishing authorization separately from ordinary build/test rights;
- record worker identity, caller, operation, request, timestamps, and result for audit;
- provide configurable CPU/time/concurrency limits where supported.

## FR-07 — Remote execution lifecycle

The dispatcher/executor MUST support:

1. `requested`: operation and correlation IDs recorded.
2. `preflight`: host and capability validated.
3. `staging`: immutable source/build inputs transferred or pulled.
4. `running`: named operation launched, with process tracking.
5. `collecting`: logs and evidence finalized.
6. terminal result: `succeeded`, `failed`, `timed_out`, `cancelled`, or `unavailable`.

Repeated delivery of the same execution request MUST be idempotent or explicitly deduplicated. Distinguish a transport disconnect from an engine test failure. Do not silently retry publishing or other non-idempotent actions.

## FR-08 — Timeouts, cancellation, and recovery

The executor MUST implement operation timeouts, best-effort cancellation and child-process cleanup, and bounded retries only for safe operations. If the MacBook sleeps or becomes unreachable, the associated Task MUST remain auditable, with a structured transient/infrastructure failure classification. Recovery and replay MUST follow ordinary Cycle authority; a remote worker MUST NOT rewind a Cycle or emit a Pulse.

## FR-09 — Evidence return and provenance

Every remote operation MUST return or register:

- Cycle ID, Pulse/Surge/task IDs where relevant;
- worker ID, engine and adapter version;
- command/operation descriptor (with sensitive fields redacted);
- start/end timestamps, exit code and normalized state;
- stdout/stderr/log file references and script-result JSON;
- requested screenshots/video/frame captures when actually supported and produced;
- checksum, build/source revision, and artifact provenance.

Evidence MUST be associated with the initiating Cycle and QA contract. A missing screenshot or unavailable full play simulation MUST be shown as unverified, not replaced by a generic success result.

## FR-10 — Roblox Studio automation modes

Support three distinct verification modes with truthful reporting:

| Mode | Mechanism | What it can prove |
|---|---|---|
| Static/build | Rojo + Luau checks | filesystem/build correctness and static constraints |
| Studio script | Studio `RunScript` CLI | script assertions and inspected Studio/game objects at the invoked privilege/context |
| Interactive/play | supported Studio session, MCP and/or a project-specific play harness | only the actual behaviors exercised and evidenced |

The implementation MUST prove CLI behavior on the configured MacBook. GUI session startup, play-mode control and screenshots are environment-dependent and MUST be tested explicitly before any unattended claim. MCP integration MUST NOT be presented as equivalent to gameplay simulation.

## FR-11 — Assets and project structure

Asset manifests MUST record source, licensing/provenance, hash, target path, import status, and revision. Primitive placeholders are permitted where gameplay criteria can be validated.

Suggested repo structure:

```text
game/
  game_project.yaml
  GAME_DESIGN.md
  ASSET_MANIFEST.json
  project/                 # engine-native source/project
  testing/
    GAME_TEST_PLAN.md
    automated/
    evidence/
  build/
  metrics/
```

Actual placement SHALL honor existing DDD/hexagonal architecture and repository conventions.

## FR-12 — Automated game quality gates

Mandatory gates:

- **QG-1** Project integrity and load/import.
- **QG-2** Successful build/compilation.
- **QG-3** Boot/initial playable state.
- **QG-4** Core player action and primary mechanic.
- **QG-5** Defined success path.
- **QG-6** No unexpected fatal errors in the tested path.
- **QG-7** Performance within explicitly defined project thresholds.
- **QG-8** Platform/device/input/multiplayer/persistence behavior where required.
- **QG-9** Inspectable evidence and explicit verification provenance.

A successful Rojo build or `RunScript` result MUST NOT automatically satisfy a full gameplay or frame-rate gate.

## FR-13 — QA repair loop

Failed gates MUST produce structured defects with expected/actual values and evidence references. Lead MAY issue repair tasks or non-gating repair Surges through standard Cycle coordination. The worker must not choose governance transitions.

## FR-14 — Publishing controls

The default mode is `approval_required`. Publishing MUST be separated from local staging/testing and require explicit authorization according to configured policy. Roblox publish credentials must be narrowly scoped and kept out of project files. Godot export/publish artifacts must record hashes, export profile, and target. Automatic publishing, if ever enabled, requires a separately approved policy.

## FR-15 — Benchmarking and learning

A run MUST record both:

**Game outcome:** passed gates, core-loop completion, stability, performance, and evidence coverage.

**Squad outcome:** Cycle duration, cost/tokens, model/agent execution time, build attempts, QA iterations, defects, repair rate, time-to-first-playable, human interventions, time blocked on remote worker, and reuse of validated prior patterns.

Measure remote infrastructure wait time separately from agent reasoning and engine execution time to avoid misleading optimization conclusions.

# 7. Non-Functional Requirements

- **Portability:** Godot runs on eligible local workers; Roblox Studio operations can be dispatched to an available supported OS host without agent relocation.
- **Security:** No unrestricted remote shell; least-privilege scoped credentials; Tailscale/private transport; sensitive fields redacted; isolated workspaces.
- **Reproducibility:** Source SHA, engine version, tool/adapter versions, build arguments, assets, worker environment, and test scripts recorded.
- **Resilience:** Offline/sleeping MacBook yields an explicit blocked/unavailable result; retry policy and cancellation are deterministic and recorded.
- **Observability:** Correlation IDs and linked evidence survive transport failures; partial logs retained where safely possible.
- **Concurrency:** Initial Roblox Studio worker MAY use `concurrency: 1` to avoid conflicting GUI sessions.
- **Compatibility:** Existing non-game Cycles and adapters unaffected.
- **Extensibility:** Future target engines or remote workers require no Cycle FSM changes.
- **Performance targets:** Operation-specific timeouts and project FPS/load criteria are configured per environment and game; no universal FPS threshold is assumed.

# 8. API Surface

Logical capability interface (not a claim of existing endpoints):

```text
game.environment.validate
game.project.bootstrap
game.project.validate
game.build
game.run
game.test
game.evidence.capture
game.package
game.publish

remote.worker.register
remote.worker.capabilities
remote.worker.health
remote.operation.submit
remote.operation.status
remote.operation.cancel
remote.operation.artifacts
```

Example execution request (illustrative schema):

```json
{
  "request_id": "remote-op-0001",
  "cycle_id": "cycle-001",
  "task_id": "task-qa-010",
  "target": "roblox",
  "required_capability": "roblox.studio.cli.run_script",
  "operation": "studio.run_script",
  "input_artifacts": ["build/gamebench-01.rbxlx", "testing/automated/smoke.luau"],
  "timeout_seconds": 300,
  "publication_authorized": false
}
```

Example result:

```json
{
  "request_id": "remote-op-0001",
  "worker_id": "macbook-studio-01",
  "status": "succeeded",
  "verification_mode": "studio_script",
  "exit_code": 0,
  "duration_ms": 47120,
  "artifacts": [
    "testing/evidence/studio-smoke.log",
    "testing/evidence/studio-smoke-result.json"
  ],
  "claims": ["studio_script_assertions_passed"],
  "not_verified": ["interactive_player_playthrough"]
}
```

Implementation MAY use existing SquadOps APIs/messages where appropriate; do not proliferate endpoints when the capability can be expressed through an existing invocation port. All schema changes MUST be versioned and validated.

# 9. Implementation Considerations

## 9.1 Preferred ownership split

| Responsibility | Execution location |
|---|---|
| Lead/Strategy/Dev/QA/Data agent reasoning | DGX Spark / SquadOps |
| Luau authoring and Rojo build | Spark (subject to tool compatibility) |
| Godot CLI/headless tests | Spark or eligible local worker |
| Roblox Studio CLI script execution | MacBook macOS worker |
| Studio MCP interaction | MacBook worker, optional and separately validated |
| Game evidence and QA scorecard | Stored in SquadOps Cycle artifacts |
| Roblox Open Cloud publishing | Governed operation with approved credentials; does not require an agent on MacBook |

## 9.2 MacBook worker setup

Prerequisites:

1. Tailscale installed and connectivity to Spark proven.
2. SSH remote login restricted to an approved key/account (or equivalent approved transport).
3. Roblox Studio installed and executable discovered.
4. Studio CLI `RunScript` verified with a harmless probe and an output file.
5. Rojo integration and artifact transfer path configured.
6. A macOS user/desktop session available where a requested operation needs one.
7. Local workspace, cleanup policy, log/artifact staging, and concurrency limit configured.
8. Worker capability profile registered and preflightable.
9. Credential access rules and publishing approval flow verified.

**Operational constraint:** MacBook must be powered, reachable, and capable of running Studio for Studio-required tasks. A sleeping/offline MacBook does not block unrelated Spark game development; only the specific remote-dependent tasks are blocked.

## 9.3 CLI and MCP strategy

**MVP:** Use Studio's documented CLI script operation for bounded smoke assertions and diagnostics. Prefer this over GUI click automation for predictable automation.

**Extension:** Evaluate official Studio MCP for environment inspection/editing, but place it behind a validated optional capability with explicit session requirements. Add automated in-game play simulation only after proving that it executes the intended game state and records reliable evidence.

## 9.4 Proposed package boundaries

```text
game_capability/
  contracts/
  adapters/
    godot/
    roblox/
  testing/
  evidence/

remote_execution/
  ports/
  dispatcher/
  transports/
    ssh/
  worker/
    macos/
  security/
```

Adapt names and placement to actual `squadops`/`continuum`/`switchboard` repository boundaries after codebase inspection. The **logical interfaces** are normative; this directory suggestion is not.

## 9.5 Implementation slices (not fixed Cycle counts)

- **Slice A:** Game contract, engine-neutral results, Godot bootstrap/test/export.
- **Slice B:** Rojo project/build and Studio-required capability declaration.
- **Slice C:** Generic remote execution port, MacBook registration, preflight, secure script execution, artifact return.
- **Slice D:** Game QA contracts, defect/repair loop, evidence and outcomes.
- **Slice E:** Dual-engine GameBench-01, performance measurement, governed publishing verification.

These are capability increments, **not** hardcoded Campaign or Pulse stages. A Campaign can continue through as many Cycles as outcomes require.

**Superseded by Revision 2:** the slices are now one milestone per engine, on a shared remote-execution
contract (R2.10 and the delivery ledger).

# 10. Executive Summary — What Must Be Built

1. Game Project Contract, design brief, and asset manifest schema.
2. Target-neutral Game Target Adapter interface.
3. Godot 4.x/GDScript adapter with validated build, runtime test, export and evidence.
4. Roblox/Luau/Rojo adapter with place build, Studio validation, and governed publishing.
5. Reusable Remote Tool Execution port and secure dispatcher.
6. MacBook/macOS Roblox Studio execution-worker implementation using Tailscale/SSH or equivalent approved transport.
7. Worker discovery/capabilities/preflight, operation lifecycle, timeout/cancellation, artifacts, and audit.
8. Strict distinction between Studio CLI, MCP, and real playtesting evidence.
9. Game-specific QA gates and structured repair outcomes.
10. GameBench-01 on more than one engine, as a later optional milestone, never a prerequisite for the first Roblox squad (R2.10).
11. Comparative game quality and squad autonomy/efficiency scorecards.
12. Documentation for operating the MacBook worker and extending to future targets/workers.

# 11. Definition of Done

**Revision 2:** the checklist below is split by R2.10 into "engine integration works" (this SIP, per engine)
and "the squad can build and improve a playable game" (the companion). The engine milestones are independent;
where an item below names both engines together, read it per engine.

## Capability and architecture
- [ ] Game project schema and design artifacts validate.
- [ ] Godot and Roblox target adapters implement the common contract.
- [ ] No engine-/MacBook-specific logic is embedded in Cycle orchestration.
- [ ] Existing Cycle/Pulse/Surge/task semantics remain unchanged.

## Godot
- [ ] Squad bootstraps and edits Godot source/project without manual code authoring.
- [ ] Headless validation and executable smoke tests produce structured results.
- [ ] A configured export is produced with traceable metadata.

## Roblox
- [ ] Squad bootstraps Luau/Rojo project and produces a place artifact.
- [ ] Registered MacBook worker reports Roblox Studio CLI availability.
- [ ] Squad dispatches a Studio `RunScript` smoke test over the approved transport.
- [ ] Captured output and explicit test assertions return to the originating Cycle.
- [ ] Unsupported GUI/interactive checks are explicitly marked unverified until proven.
- [ ] Optional Studio MCP integration, if enabled, passes its own capability test.

## Remote tool execution
- [ ] Worker health and capabilities are discoverable without direct agent SSH.
- [ ] Missing/sleeping/unreachable MacBook yields truthful blocked/unavailable reporting.
- [ ] Only allowlisted typed operations can run.
- [ ] Workspace separation, input validation, least privilege and audit are enforced.
- [ ] Operation timeout, cancellation, duplicate-delivery handling and safe retry are tested.
- [ ] Logs, checksums, version data and artifacts are linked to Cycle/task IDs.
- [ ] Remote worker cannot emit Pulses, modify Cycle governance or publish without authorization.

## QA, outcomes and publishing
- [ ] Mandatory game gates produce PASS/FAIL/UNVERIFIED with evidence.
- [ ] Failure findings can generate traceable repair tasks.
- [ ] Publishing is independently gated and secrets remain outside source control.
- [ ] GameBench-01, when its optional milestone is taken, succeeds per engine on objectively testable scoped criteria.
- [ ] Engine limitations and manual interventions are reported rather than hidden.
- [ ] Benchmark dashboard/report distinguishes game outcome from squad outcome and isolates remote wait time.

# 12. Appendix

## A. GameBench-01: Collect & Escape

A minimal, identical behavior specification for both engines:

- one player and a bounded 3D world;
- movement and camera control;
- five collectibles;
- one hazard;
- HUD counter;
- locked exit that unlocks once all collectibles are obtained;
- success screen when the player reaches the exit;
- reset/replay behavior.

A test plan MUST identify which checks are static, Studio script, interactive play, or manually observed, with no false equivalence between verification modes.

## B. Authority and roles

- **Strategy:** defines game loop, scope, desired player outcome and acceptance criteria.
- **Lead:** authorizes coordination and repair work; governs publishing.
- **Dev:** builds engine projects through target adapters.
- **QA:** owns test cases, executable acceptance gates and evidence sufficiency.
- **Data:** tracks quality, cost, duration, remote blocking and learning trends.
- **Remote worker:** executes bounded tasks and returns evidence; **not an agent**.

## C. Remote flow example

```text
QA Task on Spark
    -> resolve capability roblox.studio.cli.run_script
    -> registered MacBook worker selected
    -> preflight (reachable, Studio installed, session requirements)
    -> stage version-pinned .rbxlx and smoke.luau
    -> execute Studio CLI RunScript with log output
    -> return exit code, assertions, logs, checksums
    -> QA evaluates actual claims, records missing evidence
    -> Lead coordinates any repairs
```

## D. Sources and implementation references

- SquadOps SIP Template v1 (uploaded project file): intent-preserved 12-section structure, impersonal role names.
- SquadOps IDEA: Cycle Orchestrator, Pulses and Surges (uploaded): only orchestrator emits pulses, surges never gate.
- SquadOps testing protocol, task logging, documentation traceability (uploaded): quality and provenance expectations.
- Roblox official Studio CLI documentation: https://create.roblox.com/docs/studio/command-line-interface
- Roblox official Studio MCP documentation: https://create.roblox.com/docs/studio/mcp
- Roblox Creator Cloud documentation: https://create.roblox.com/docs/cloud
- Rojo documentation: https://rojo.space/docs/
- Godot CLI documentation: https://docs.godotengine.org/en/stable/tutorials/editor/command_line_tutorial.html

**Source distinction:** SquadOps architectural semantics and SIP structure come from the supplied project files. Engine CLI/MCP/Open Cloud/Rojo mechanisms are from external vendor documentation. The proposed remote worker contracts, verification taxonomy and GameBench metrics are *design requirements in this draft*, not claims that they already exist.

## R5.51 A play re-run inside a run carries the place its first dispatch pinned (#3511, 2026-12-08; R5.49, R4.4, R5.38)

**What was wrong.** R5.49 has every play's request carry the place its cycle's configuration pins, and a worker
refuse a request that pins another place or none. One dispatch didn't carry it: the re-run of a failed play inside
a run, after a repair. `CorrectionRunner.reexecute_operation` builds that envelope from a fixed list of the failed
dispatch's inputs, and the place wasn't in the list. #3478's seam table didn't list the re-run.

**The evidence.** The 2.10 certification's second rehearsal, 2026-12-08, on `dep_b6bb7e1ef1d8`. A candidate's first
play failed its setup on a script error in a file the change touched. The run corrected it and re-ran the play. The
worker refused the re-run 54 ms after claiming it: "the request pins no place, and this worker holds place …". The
task's first play and the Campaign's baseline and candidate plays, in the same run, carried the place.

**What it cost.** With a worker that holds a place, no in-run repair of a play could be shown to work. The
verifier's re-run and the re-run after a setup-failure correction (R5.38) both go through this builder.

**What changed.** The re-run carries `operation_place` forward with the rest of what the operation is
(`OPERATION_RERUN_KEYS`): the contract, the scenario, the place and the surface. A cycle that pins no place still
sends none.

**Every dispatch of a play, and where its place comes from:**

| Dispatch | Where the place is laid in | Before this section |
|---|---|---|
| A play task's first dispatch | `_enrich_envelope`, from the cycle's pinned configuration revision | carried |
| A play re-run inside the run, after a repair or a setup-failure correction | `reexecute_operation`, from the failed dispatch's inputs | **missing** |
| A Campaign's baseline and candidate plays | `campaigns/scenario_runs` | carried |
| Delivery's plays and the product's acceptance | `execution/product_acceptance` | carried |
| The place map's read | `execution/product_view` | carried |
| The worker check at cycle creation and at a tool check | `api/routes/cycles`, `capabilities/tool_checks` | carried |

**The tests.**
- `tests/unit/capabilities/test_run_remote_operation.py::test_a_rerun_after_a_repair_asks_for_the_place_the_first_dispatch_pinned`
  enters at the correction runner's re-run, hands its envelope to the handler, and reads the request the provider
  receives.
- `tests/unit/cycles/test_operation_correction.py::test_the_rerun_pins_the_place_the_failed_dispatch_pinned`: a
  cycle that pins a place, and one that pins none.
- With the key taken out of the list, both fail.

**Who ruled:** the Spark lane, under the 2.10 grant, as a correction to R5.49 found on the rehearsal. The MacBook
lane, which built R5.49, read the worker's side and the fix.

## R5.52 The failure analysis is shown a failed play's reading, outcome first and without provenance (#3515, 2026-12-08; R5.32, R5.37)

**What was wrong.** When a play fails, the failure analysis is shown the first 1500 characters of each of the
task's artifacts. For the play's assertion records that was the head of the stored document, whose keys are
sorted. Two things followed:
- **The play's provenance was inside the window.** `ran_with` holds the tool's versions, a dozen digests and the
  provider's own readings of its environment. One of them (R5.37) says whether the provider had to bring its
  editor to the front, and reads `false` on a healthy play where the editor already was.
- **What a diagnosis needs was outside it.** `status`, `reason` and `script_errors` sort after `ran_with`, past
  the cut. R5.32's script errors never reached the analysis from this document.

**The evidence.** The 2.10 certification's second rehearsal, round 2, 2026-12-08. A candidate's play met its
setup and failed its named assertion. The analysis wrote that the field reading `false` "may prevent key input
from being delivered", the correction decision asked for acceptance to require it `true`, and the run ended as a
plan defect. The cause was in the candidate's own code. On that play's stored reading (3,744 characters) the
window held ten keys, `ran_with` among them, and neither `status` nor `script_errors`. With this section it holds
`status`, `reason`, the script errors, the named assertion and every assertion, and no provenance.

**What changed.** The analysis is shown a play's reading through `reading_for_diagnosis`: how the play ended, its
script errors and then its assertions, then the rest in its stored order, without `ran_with` and without the
stored text's indentation. The script errors come before the assertions because they are short and usually
explain every failed assertion after them; a play with five assertions would otherwise fill the window before
its one script error (the MacBook lane's review of the PR). The stored record is unchanged and whole. The size
the evidence reports is the record's.

**What didn't.**
- The record keeps every field; the worker, its reader's digest and the qualification fingerprint don't move.
- A play its environment refused still says so, in `status` and `reason`.
- No provider's field is named in shared code: all of `ran_with` is left out, as provenance.
- Other artifacts are shown as before. The rule is keyed by artifact type, not by what the content looks like.

**The tests.**
- `tests/unit/capabilities/test_run_remote_operation.py::test_the_failure_analysis_is_shown_a_failed_play_without_its_provenance`
  enters at the play task's handler with a provider's result and reads the evidence the correction runner builds.
- `tests/unit/cycles/test_failure_evidence.py::TestAPlaysReadingAsADiagnosisIsShownIt`: the order, a script
  error inside the window of a play with five long assertions, a document that can't be read, and another
  artifact type left alone.

**Who ruled:** the Spark lane, under the 2.10 grant. The MacBook lane, which owns the worker's record, ruled
that the record's fields stay as they are and the fix belongs on this side.


## R5.53 The analysis of a failed play is shown the candidate's source, and the console without its repeats (#3521, 2026-12-10; R4.4, R5.52)

**What was wrong.** When a play fails its assertion, the repair is aimed at the plan's implementation (R4.4): a
play authors nothing, so the cause is in the application. The failure analysis that steers that repair was shown
the play's reading (R5.52), the play log, and the console, and nothing of the application's code.
- **No file.** A played assertion that reads `false` with no script error leaves the analysis nothing to reason
  from but the code, and it wasn't given the code. It named no file, and described the failure in general terms.
- **The wrong end of the console.** Each artifact was shown by its first 1500 characters. A play's console is the
  tool's whole log, kept by its end, and its first 1500 characters are the tool's start-up lines. The lines the
  candidate's own code wrote are at the end.

**The evidence.** The 2.10 certification's second attempt, all three rehearsal rounds (2026-12-08; the
certification record's §10). A change that adds an interaction to a game failed its played criterion nine times,
for three different causes in the candidate's own code. `implicated_files` was empty every time, and each repair
rewrote around the fault and kept it. In round 3 the candidate's own console line named the cause, and the
analysis wrote that the console held no related warning.

**What changed.**
- **The analysis of a failed operation is shown the candidate's implementation:** the plan's implementation files,
  read from the candidate tree the operation ran on, the same files the repair is aimed at, in their own block after
  the Failure Evidence, up to 48,000 characters in all.
  - **The files the evidence names come first,** by path or by the file's stem as a whole word, and then the
    rest, each group smallest first. A budget filled in path order showed two files of four on the replay of round B, and the analysis
    named one of the two it hadn't been shown.
  - **A file that doesn't fit whole is shown cut,** under how much of it is shown, when at least 4,000 characters
    are left; otherwise it is named, and its block says it wasn't read and isn't to be described or named as the
    cause unless the evidence names it. A file the plan names that the tree doesn't hold is named as missing.
- **Only the analysis is shown them.** The decision reads the analysis, and the repair is handed the files by
  its own route, so neither prompt grows.
- **An operation's plain-text evidence (its console) is shown with its repeated lines collapsed:** a line whose
  form, its numbers and long hex runs masked, occurs three times or more is kept once with how many more there were.
  What is left is shown whole within 3,000 characters, or as its head and its tail of 1,500 each with how much
  between them isn't shown. On the replay's two rounds the last 1,500 characters of the console were the tool's
  asset-fetch refusals, one line repeated with different ids, and the candidate's own lines sat between them. Its
  JSON evidence (the play log, the stage timings, the setup attribution) is shown by its head, as before.
- **Encoded evidence is named, not shown:** a screenshot (an image) or anything stored as base64 reaches the
  analysis as its media type and size. Every analysis of a failed play in the 2.10 certification was shown 1500
  characters of base64 per screenshot, one to five of them (#3557's second finding).
- **Which play and which tree a later round reads.** The analysis reads the play from the result the executor
  routes and the source from the envelope it routes with it. After a repair the operation's re-run refused, that is
  the play before the repair and the tree without it. After a repair kept as progress (#1522), it is the re-run and
  the kept tree. The refused re-run's own play isn't shown to the next round: that is #3557.
- **The prompt asks for the line:** find the line that makes the assertion come out as the evidence shows, name
  its file, quote it, and quote a console line the candidate wrote where it decides the cause.

**What didn't.** No stored record changes, and the worker doesn't change. A task that authors its own files (a
qa suite, a build) is shown nothing new: its emission is already in its evidence.

**The proof before a Campaign is spent on it** (the 2.11 plan's §2): `scripts/dev/replay_play_analysis.py`
rebuilds a stored round's analysis as this section gives it and sends it once through the real handler. It runs
on the box that holds the rounds and prints what the analysis names now beside what it named then, how many files it
was shown whole, cut and not at all, and any file it named that it wasn't shown (`named_unread`). Its output is
recorded on #3521 before the issue closes. Its first run, on the head before this section's file order and console
rule, didn't pass: those two rules are what it found.

**The tests.**
- `tests/unit/cycles/test_operation_correction.py::test_the_analysis_of_a_failed_operation_is_shown_the_candidates_implementation`
  enters at the step dispatch the live round calls, and checks that the decision isn't shown the source.
- `tests/unit/capabilities/test_analysis_sees_candidate_source.py` enters at the analysis handler on the real
  templates.
- `tests/unit/cycles/test_operation_correction.py`: the files the evidence names come first, by path and by stem,
  each group smallest first; a file that doesn't fit is cut under its size, or named as unread; a missing file is
  named; the console's repeated lines collapse while two frames of one script stay, a long console is shown by its
  head and its tail, its JSON by its head, and an image not at all; a task that authors its files is shown nothing
  new.
- `tests/unit/scripts/test_replay_play_analysis.py`: the replay rebuilds a round's inputs as the change does.

**Who ruled:** the MacBook lane, under the owner's word of 2026-12-10 for its 2.11 rows. The issue and its
proof by replay are the adopted 2.11 plan's (§2).

## R5.54 A played failure that repeats is repaired again, not ended as a plan defect (#3520, 2026-12-10; R4.4)

**What was wrong.** The correction loop ends a chain as `plan_defect` when a failure is carried from one round to the
next and both rounds' decisions name a structural plan-change candidate (SIP-0108's A4.3 rule). The decision prompt
asks for that candidate as a diagnostic, and tells the model to name the change it would make if plan changes were
available. For a played failure the model named one every time (`tighten_acceptance` or `add_task`), and the
same assertion failing after one repair is a carried failure, so in-run repair of a played failure was in effect one
attempt.

**The evidence.** The 2.10 certification's second attempt, rehearsal rounds 2 and 3 (2026-12-08; the certification
record's §10). A candidate's play met its setup and failed its named assertion. The run repaired it once, the
re-run failed the same assertion, and the run ended `plan_defect`. That happened in every implementation run of both
rounds (five runs), and in each the cause was in the candidate's own code while the plan was sound. Each attempt
then cost a whole repair cycle, about 20 minutes, instead of a second in-run repair.

**What changed.** The rule takes `criteria_frozen`. It is True when the failed task runs an operation: an operation's
assertions are the approved change's criteria, fixed before development, and the operation authors nothing of them
(R4.4). A repeat of such a failure is never read as a plan defect, with or without a declared decision, and the
attempt cap bounds the repairs. The runner logs each round where the rule would otherwise have been asked.

**What didn't.** The decision prompt is unchanged, and its candidate is still recorded on the plan delta. A task that
authors its own files (a suite, a build) is held to the rule as before. A repair patch verification refused still
isn't counted as a round (#1129).

**The proof before a Campaign is spent on it** (the 2.11 plan's §2): `scripts/dev/replay_plan_defect_rule.py`
reads each stored `correction_termination.json` through the rule as it is now and prints whether it fires. Run on the
rounds' records on the box that holds them, it is recorded on #3520 before the issue closes.

**The tests.**
- `tests/unit/cycles/test_correction_runner.py::TestProgressAwareTermination::test_a_played_failure_that_repeats_is_repaired_again_whatever_its_candidate`
  enters at `run_correction_protocol` with three rounds of the same played failure and both candidates named. On
  main's code it ends at round 1 with the issue's own message. Its control is the test before it: the same repeat on a
  suite still terminates.
- `tests/unit/cycles/test_correction_signature.py::TestTerminationRule::test_a_frozen_criteria_repeat_never_fires`,
  with and without a declared decision.
- `tests/unit/scripts/test_replay_plan_defect_rule.py`: the replay reads a record's type and carried failures as the
  executor wrote them.

**Who ruled:** the MacBook lane, under the owner's word of 2026-12-10 for its 2.11 rows. Of the issue's two options it
takes the rule's, which is deterministic and touches no other stack. The prompt's option would change what every
stack's decision is asked.

## R5.55 A script error keeps the staged calls below it, and is attributed through a changed caller (#3517, 2026-12-10; R5.32)

**What was wrong.** R5.32's provider fact is a script error: the staged file that raised it, its line, and what the
tool said. The Studio provider read a stacked error from its raising frame only, and dropped the frames below it.
Condition 3 of the setup attribution reads the error's own file. A candidate whose new code makes an unchanged module
raise, a shared signal or service module say, has a raising frame in a file it didn't change, so the error was never
attributed, even when the next frame down was the candidate's changed file.

**The evidence.** The 2.10 certification's second rehearsal (2026-12-08). The repair cycle's error was raised inside
an unchanged module by the squad's new code, attribution declined, and the Campaign escalated.

**What changed.**
- **The provider keeps the calls below the raising frame** that are scripts of the staged tree, each mapped to its
  staged file, in the stack's order: `ScriptError.frames`, a tuple of `ScriptFrame(path, line)`. A frame in the
  tool's own code, or the provider's probe, isn't kept. A compile error has no stack and keeps none.
- **On the wire and in a reading,** `frames` is written only when an error has any, so an error with none reads as it
  did, and a worker built before this, or a stored reading, names none. A frame in a file the request didn't stage
  is a result defect, as an error's own file is.
- **Condition 3 admits an error raised in a file the candidate left alone** when a call below it is in a file the
  candidate changed inside its footprint: the first such call is the one it is attributed through. The condition's
  evidence names both: "raised in X line N, called from Y line M, changed and inside the footprint".
- **The attributed error keeps the file that raised it.** A repair's re-run is judged on whether that file still
  raises it (R5.32, #3312), and condition 5 compares the baseline's errors by the raising file. Re-keying the error to
  its caller would read a re-run that still raises it as a repair that fixed it. The attribution's document adds
  `called_from` with the changed call, and the repair is told where the error was raised and the changed call it came
  from.

**What didn't.** An error raised in a changed footprint file is attributed as before. The console reader's digest
moves, so a play's `environment` moves with this deploy (R5.32's design, #3313): a cycle's baseline is read on its
own deploy, so condition 2 compares like with like. The qualification doesn't read the console reader, and no
requalification is needed.

**The tests.**
- `tests/unit/remote_execution/test_roblox_studio_console_errors.py::test_an_error_raised_in_a_module_the_candidate_left_alone_is_its_through_its_caller`
  enters at the Studio runner with a console whose module raises from the candidate's file, with a frame of the tool's
  own between them, and reads the result through `records_document` and `attribute`. On main's code the same reading
  fails condition 3 ("src/Log.luau (unchanged by the candidate)").
- `test_setup_attribution.py`: attributed through the changed caller, with the raising file kept; not attributed when
  no caller changed, when the changed caller is outside the footprint, or when the baseline raised the same error.
- `test_wire.py`: frames cross the wire, an error with none is the document it was, and a frame without a line is
  refused by name.

**Who ruled:** the MacBook lane, under the owner's word of 2026-12-10 for its 2.11 rows.
## R5.56 A refused play repair's own play is stored, and shown to the next round (#3557, 2026-12-10; R4.4, R5.54)

**What was wrong.** A repair of a failed play is accepted only when the operation, re-run on the repaired tree, passes
(R4.4). When the re-run didn't pass, the repair was refused, and the next round was routed the play in hand: the one
before the repair (#3309, since the task authors nothing and a replay would read the same tree). Three things
followed:
- **The next analysis read the earlier play again,** and never the repaired candidate's play. Its only word of the
  refused repair was a one-line carry.
- **The re-run's records and console weren't stored.** A failed protocol step kept only `test_report` artifacts
  (#1017), and a play's evidence is of other types.
- **The plan-defect terminal counted the round.** Its signature repeated by construction, as the evidence was the
  same play's, and `repair_not_applied_in_round` (#1129) didn't recognise a refused operation repair.

**The evidence.** The Spark lane's reading of the 2.10 certification's second rehearsal, from the stored artifacts'
sizes (#3557). In the second run, the repaired candidate's play at 18:53:39 was stored, and the analysis at 18:54:11
was shown the 18:49:04 play's three artifacts by their sizes; the run then ended as a plan defect. The first run had
the same shape, and one of its plays (about 17:06) left no evidence in the vault.

**What changed.**
- **A failed protocol step keeps every evidence type** (`EVIDENCE_ARTIFACT_TYPES`): a test report, a typed check's
  evaluation, a play's records and evidence. Workspace files still aren't kept.
- **The runner keeps each operation's last re-run.** When the next round's carry says that round's repair was
  refused, its evidence carries `refused_repair_play`: the round, the files the repair changed, the re-run's error,
  its rows, and its artifacts as the analysis is shown any. The round's own play and the tree its source is read from
  stay the ones without the repair, since the repair was refused. A re-run kept as progress (#1522, #3312) is the
  round's own result already, and isn't shown twice.
- **The refusal's carry line carries `OPERATION_REPAIR_REFUSED_MARKER`,** and the plan-defect terminal counts such a
  round as a repair never applied. Since R5.54 an operation's repeat doesn't end a run as a plan defect anyway; the
  movement record no longer reads a repeat that wasn't one, either.

**The tests.**
- `tests/unit/cycles/test_operation_correction.py::test_the_round_after_a_refused_repair_is_shown_that_repairs_own_play`
  enters at the two calls the live loop makes: `reexecute_operation` on the repaired tree, then the next round's
  `run_correction_protocol` with the play before the repair, as the route loop hands it. On main's code nothing of the
  re-run is stored. Its control is a kept re-run, which isn't shown again.
- `tests/unit/cycles/test_outcome_routing.py::test_a_repair_is_refused_unless_the_rerun_passes_whole_and_the_next_round_is_told_why`:
  each refusal's carry line is one the terminal counts as not applied.

**Who ruled:** the MacBook lane, under the owner's word of 2026-12-10 for its 2.11 rows. The Spark lane found and
filed it, and agreed it is the MacBook lane's file.

## R5.57 A text value carries what it read at each state, redacted (#3480 part 1, 2026-12-13; R5.39)

**What was found (#3480, 2026-12-06).** An uncounted Campaign's first proposal wrote a scenario whose named check read
the wrong one of two text labels in one panel. The label it chose holds words and no number. The proposer is shown
the map's names and types, never a screen's source, and the map held no values, so it could only guess. Two later
readings came from the same gap. The revised proposal named a container's text. And a `contains` on a readout's
digits passes on a wrong total, where `equals` on its whole text needs the readout's form.

**What changes.**
- **The map program carries a text value's text** (`harness/map.luau`): each stated text property (`TextLabel`,
  `TextButton` and `TextBox` `Text`, `ProximityPrompt` `ActionText`) as read at the state. A text over 200 characters
  is cut on a character boundary and marked with how many characters it held (`x`, `xc`).
- **The map holds it beside the value** (`squadops.place_map/1`'s optional `text` and `text_chars`, read strictly: a
  text that isn't text, a cut with no text, or a cut no longer than its text is refused). A value of another type
  carries none.
- **The proposer is shown it** (`value_lines`, the view): each text value's line ends with what it read, once where
  every state read the same, or at each state in order, and a cut one says "its first 200 of N characters". The map's
  request asset (v3) says a readout is checked by its whole text, as it reads after the change.
- **What a shown label reads is listed with the screens** (`map_view`'s second tier). Read on the played product's live
  map, the view's budget went to a whole place's attributes and listed no label's text at all. A text value whose
  instance is shown in some state now ranks before every value of a kind the map lists whole. A hidden label's text
  ranks with the other values.
- **Guard 1: a person's name.** A state read already passes through the runner's redactor (#3347). The redactor now
  also replaces the player's display name, which a label shows more often than the account's, and the longer name is
  replaced first. Both are read in every play, and a play whose either name can't be read returns nothing, as one
  whose account name can't. The JSON the redactor reads keeps characters outside ASCII as written, so a name with
  one is matched.
- **Guard 2: a value that moves.** The text is what the state showed, never the value's identity: the map's entries
  are keyed without it, its check (`place_findings`) never reads it, and the cache's key (the tree, the states, the
  tools) holds none of it. Two reads of one tree with a running clock are one value and one key.
- **Guard 3: size.** Each text is capped at 200 characters and marked when cut, so a text adds at most that much to its
  line. The view's budget (`VIEW_CHARS`) still holds every line, a text's included.

**What doesn't change.** The map's cache key moves with the harness's program digest (`harness.map`, a tool version),
so a map stored before this is read again once a worker serving this program registers.

**Deliberately not built here.**
- *#3480's second part* (the reader declares which observation reads which listed value, and the check refuses a text
  read of a container, naming the text-bearing instances under it) and *its third* (the supervisor's bar on `contains`
  over a readout's digits). #3480 stays open for them; the scenario-authoring skill says where text is read from.
- *#3482* (the rails hold a proposal to its own coverage rule) is the Spark lane's.

**The live read (2026-12-13).** The played product's map, read from this branch on the Mac's Studio (0.750) in its
three declared states:
- each state held about 910 text values, 575 of them stated text properties carrying their text;
- 2 per state were cut;
- 1 per state showed the player's name, and it read `@player`.

Before the ranking, the proposer's view listed none of them. After it, the view lists the 69 shown labels' texts,
within its budget. The map itself is the product's and stays on the Mac.

**Tests.**
- `tests/unit/remote_execution/test_roblox_studio_harness_programs_under_lune.py`: the map program, run under Lune,
  carries a label's text and a prompt's, cuts a 250-character text at 200 on a character boundary and marks it, and
  gives no other type a text.
- `tests/unit/remote_execution/test_roblox_studio_place_map_read.py`, entered at `RobloxStudioRunner.run`: a label
  showing the display name (outside ASCII) or the account's name reads `@player`. A state read whose either name
  can't be read returns nothing.
- `tests/unit/remote_execution/test_place_map.py`: the view's per-state and same-everywhere texts and the cut marker; a
  shown label's text listed before a whole place's attributes, and a hidden one's not; a moving text keyed and
  checked as one value; a malformed text refused.
- `tests/unit/capabilities/test_strategy_propose_product_increment.py`, entered at `handle()`: the proposer is shown
  what each label reads at each state.

**Who ruled.** The owner: #3480's placement in the 2.11 plan (§3, P1, adopted 2026-12-10), and the build (2026-12-13, in
the MacBook lane's session).

## R5.58 A cycle's plays are readable without a shell (#3536 part 1, 2026-12-21; R5.6, R5.7)

**What was found (the 2.11 gap assessment, rows 6 and 23).** What a play returned was served to the agent that waits
on it, and only while it waits (R5.6). R5.7's read surface shows a worker and what it holds. So every diagnosis of a
failed or stalled play read the operation's row from a shell on the deploy's box.

**What changes.** Three reads under the cycle, `GET /api/v1/projects/{project}/cycles/{cycle}/remote-operations`:
- **the list**, newest first and paged, each play with its state, status, reason and how many assertions had each
  outcome;
- **one play** (`/{operation_id}`): its scenario, every claim of it and by which worker, every refused result, and its
  result: each assertion's expected and observed value, the script errors, and its evidence by name, size and digest;
- **one evidence item** (`/{operation_id}/evidence/{name}`), as bytes. A screenshot is served as the picture.

They need `cycles:read`, as the cycle's artifacts do. R5.6's routes and their scope are unchanged.

**Held-out plays stay out of reach.** The cycle is read first, under its Project, and a play another owner asked for is
not found. An owner's name is no authority: 131 of the 529 plays stored on 2026-12-21 were queued by a lane's tool
under a name no cycle has, held-out ones among them. A held-out evaluation belongs to no cycle (SIP-0113 §10ag), so
none is reachable here, in the list or by its id. The candidate's files, the lease and the session ids aren't served.

**Read against the stored plays (2026-12-21).** For each of the 58 cycles the runtime holds with a play, the list was
compared with the whole rows: 313 plays, none different. The slowest list took 0.08 seconds, under the registry's lock.

**Tests.** `tests/unit/api/test_play_reading_routes.py` enters at the routes, as the triage role.
`tests/unit/remote_execution/registry_contract.py` holds the memory and Postgres stores to one answer.

**Not built here:** a container's log. #3536 stays open for it.

## R5.59 A remote operation may be a reviewer's evaluation's, and the queue doesn't keep what that holds (#3535, 2026-12-21; R3.7, R5.6, R5.30; SIP-0113 §10aj)

**Under the owner's approval of the held-out design (2026-12-21),** `docs/plans/2-11-held-out-evaluation-design.md`.

**What changed.** R5.30 made an operation's owner its cycle, and a Campaign when the cycle is one's. A reviewer's
evaluation has no cycle, so an owner is now a cycle or an evaluation (migration `2303`). The queue, the claim, the lease,
the fence and the worker are the same for both, and the worker isn't told whose play it runs.

**What the queue keeps differs.** A cycle's play keeps its request and result whole, as R5.58 serves them. An
evaluation's keeps neither its scenario once it is settled nor its findings once they are recorded.

**The evidence.** The registry's contract suite, over the memory store and a real Postgres: each way a play ends leaves
no scenario, a second attempt is still given it whole, and another owner's result isn't touched. Postgres keeps a saved
operation's request as it was queued, so the redaction replaces the request in a write of its own.

## R5.60 A play that ends without completing says how many assertions it had recorded (#3535, 2026-12-22; R3.7, R5.30; SIP-0113 §10ak)

**Under the owner's approval of the held-out design (2026-12-21),** which lets a held-out play be asked for again only
when it was interrupted before any assertion was recorded.

**The evidence.** A result that didn't complete can't carry records: `result_defects` refuses one that does, and the
Studio provider drops them. So nothing in the result told a play stopped before its first assertion from one stopped after
its last. The provider also reads `not_executed` when the place or a script changed during play, and by then every
assertion had been recorded.

**What changed.** `ran_with` names `assertions_recorded`: `0` when play begins, and one more as each is recorded. It is
on every result of a play that began, a cancelled one's too. No status, record or wire shape changes, and a worker built
before it leaves the fact out. No requalification is needed: the provider's version and its harness are the same.

## R5.61 The reader says which observation reads a listed value, and a container's text is refused from the map (#3480's second and third parts, 2026-12-22; R5.39, R5.57)

**What was found (#3480, 2026-12-06 and 2026-12-07).** Two readings beside R5.57's, on uncounted Campaigns. Each cost a
gate ruling and a revision.
- **A container asked for its text.** A revised proposal named a panel and asked for its text. The reader answers that
  a panel has none, so the check never ran. The map listed the panel by its class, and a text-typed property at the
  label one level below it, so the seam held what it needed to refuse the scenario. It couldn't use it: the label's
  text is listed as the `property` `Text`, the scenario read it as `gui_state` with `state: text`, and shared code
  names no observation kind (R5.39).
- **A number's digits in a readout.** A play check was `contains` a number's digits on a readout of the form "N / M".
  That also passes on a total ten times too high. The proposal was approved because a headless criterion pinned the
  total.

**What changes.**
- **The map carries a third declaration of its reader's, `reads_as`** (`squadops.place_map/1`), beside `enumerates`
  and `controls`: each observation that reads a value the map lists under another. An entry holds the observation as
  the vocabulary writes it, with no path and no context (`observe`), and the listed value's `kind` and `name`
  (`value`). The reader's statement is that its read lists that value at every instance such an observation can read.
  The key is required. A reader that has none writes an empty list. Refused by name: an entry that names a path or a
  context, an observation kind the read lists whole, and two entries one observation could match.
- **The Studio reader declares one** (`place.MAP_READS_AS`): `gui_state` with `state: text` reads the `property`
  `Text`. `harness/observe.luau` reads a GUI object's `Text`, and `harness/map.luau` lists `Text` for every class that
  has one. Neither program changes, so no program's digest moves and no requalification is needed.
- **The check reads such an observation as the value it reads** (`place_findings`). At a mapped path where no state
  lists the value and the proposal adds none, the scenario is refused as `path_unmapped`. The refusal says what the
  observation reads, the class the map holds the path as, and the paths under it that hold one: the nearest first,
  six at most, with the count when there are more. The comparison is typed by the listed value, so a label's text
  compared with a number is refused as `value_mistyped`.
- **A value of a kind listed whole gets the same hint.** An attribute read one level too high is told where it is.
- **`adds` names an added text either way:** as the observation that reads it, or as the map would list it.
- **The proposer is told before it writes** (the map's request asset, v4): a section names each declared reading, and
  says a path that lists no such value has nothing to read.
- **A state read's evidence carries the declaration,** beside `enumerates` and `controls`. A read without it is
  refused as infrastructure, and the refusal names the key it lacks. Reads that disagree are refused the same way.
- **A stored map the rules no longer read is read again** (`place_map_read._cached`). A map is read back before it is
  stored, so a stored one the rules refuse was stored before one of them. The runtime logs
  `place_map_stored_before_a_rule` with the artifact and reads the place. The key is unchanged, since no tool changed.

**The supervisor's bar on `contains` stays the ruling's (#3480's third part).** The bar, from 2026-12-07: a play check
that `contains` a number's digits on a readout holding more than one number is returned, unless the proposal says what
else pins the number. No rail holds it, for two reasons:
- **Its exception is a reading of the proposal's other criteria.** On 2026-12-07 a headless criterion pinned the
  total. The seam can't read whether a test that isn't written yet pins a number.
- **Without the exception, a rail refuses that proposal.** No operator of the reader's anchors an end of a text. So a
  readout whose other number moves during a play has no play check such a rail would accept.

What is mechanical is shown to the ruler. `scenario_review.md` names each such check under its scenario
(`digits_in_a_readout`): the assertion, the digits, the text the map read, the state it read it at, and how many
numbers that text holds. A number written with a separator (`1,200`, `0:42`) is one number. A `gui_state` text is read
through the reader's declaration. It refuses nothing, and it says nothing where the place has no map or the value has
no text in it. The exact check is `equals` on the readout's whole text, which R5.57 lets a proposer write. The bar is
written for the ruler in `docs/ops/CAMPAIGN_RUNBOOK.md` §3.

**Deploying it.** The worker and the runtime take it together. A runtime that has it refuses a state read from a worker
built before it, naming `reads_as`, and a runtime built before it refuses the read of a worker that has it. Neither is
read as a reader that declares nothing.

**Not read live.** No play was run for this: neither harness program changed, and the two are held to the declaration
under Lune. A live proposal shown a stored map is #3480's remaining item. It needs a Campaign on the played product,
which needs the owner's word.

**Tests.**
- `tests/unit/capabilities/test_strategy_propose_product_increment.py`, entered at `handle()`: a scenario that reads a
  panel's text is returned naming the labels under it, and its revision, which reads the label, is accepted. The
  first prompt names the declared reading. On main the first proposal was accepted (read on `edca814bb`). A second
  test: a `contains` on a number's digits is accepted, and the review aid names it with the text the map read.
- `tests/unit/remote_execution/test_roblox_studio_harness_programs_under_lune.py`: each instance the map program lists
  is asked for its text by the observe program. It reads a value exactly where the map lists a `Text`, and answers
  `unsupported` everywhere else.
- `tests/unit/remote_execution/test_roblox_studio_place_map_read.py`, entered at `RobloxStudioRunner.run`: the worker's
  state read carries the declaration, and the map assembled from it refuses a panel's text and passes the label's.
- `tests/unit/cycles/test_place_map_read.py`, entered at `place_map_input`: the declaration reaches the map the proposal
  is given and the stored one; a read from a worker built before it, and reads that disagree, fail as infrastructure; a
  map stored before the rule is read again, once.
- `tests/unit/remote_execution/test_place_map.py`: the refusal's text, the typing, each way a proposal adds a text, the
  hint's count, a reader that declares none, two readings of one kind, each malformed declaration, and the reading of
  a `contains` on a readout.

**Who ruled.** The owner: #3480's placement in the 2.11 plan (§3, P1, adopted 2026-12-10) and the build of the lane's
P1 rows (2026-12-13). The MacBook lane, under that word: that the bar on `contains` stays the ruling's, for the two
reasons above. A rail would need the request to name the criterion that pins the number, which is a change to
SIP-0109's change request.

## R5.62 The Studio worker's lifecycle as designed, and what a worker says of itself as built (#3533's first part, 2026-12-24; the 2.11 plan's D7; R3.3, R5.4, R5.33)

**What this amendment is.** The permanent record of the worker lifecycle design the owner approved at the 2.11 gate, and
of its first part as built. The gate's copy is `docs/plans/2-11-worker-lifecycle-design.md`, revision 4, written by the
Spark lane. A plan is superseded at its cut, so the design is carried here, as its own decision 1 says. The section
numbers §2.1 to §2.7 and §3 to §5 in this amendment are that document's, kept so the issues and plans that cite them
still resolve. Where this amendment adds to the gate's copy or differs from it, it says so and gives the ruling.

**What was found** (the gap assessment, #3531; the commissioning matrix's rows 4, 8, 14 and 20; read on the MacBook on
2026-12-20, and on #3533 on 2026-12-23):
- **The worker was started by hand,** in the MacBook lane's session, from a script in that session's scratch directory.
  It ran from the checkout the lane also works in. Its service definition (#3046) was installed and never loaded.
- **Nothing followed a deploy.** A deploy's commit reached the worker when the lane restarted it, in a play window the
  owner had named.
- **The runtime's reading of a worker showed neither its window nor the code it ran.** `GET /api/v1/workers` couldn't
  say when a worker accepts plays.
- **Outside its window the worker stayed registered and `online`.** A play queued to it that acts through Studio's input
  was refused only once it was claimed.
- **A stop reached the runtime as silence:** `health: offline` beside `reported_status: online`.
- **A connection that failed was only in a log on the worker's host.** #3554's week, 504 calls to the identity provider
  unanswered while the Mac slept, never reached the runtime.
- **Why the worker's own probe read `offline` reached nobody.** A Studio that didn't answer, a place that couldn't be
  read and a failed reset read alike.
- **Nothing read the power source or the lid.** #3554's first cause was a host asleep, closed and on battery.

**Who ruled, and when.**
- **2026-12-10, the 2.11 plan's D7.** The worker's lifecycle is built in 2.11 as hardening. It and the deploy route
  "remove operational dependencies rather than extend product capabilities".
- **2026-12-21, at the gap assessment's gate.** The owner approved the design's thirteen decisions (§5) as recommended,
  with one correction to decision 6: "Immediately before activating a prepared revision, obtain and validate a fresh
  signed deployment decision. Discard any superseded decision."
- **2026-12-22, revision 4.** For up to ten seconds after the last signed answer a rollback can still be missed, so a
  superseded worker can start. The owner accepted that for 2.11 "provided a superseded worker cannot claim or execute
  Studio work, including already queued work, and promptly converges to the current decision."
- **2026-12-24, in the MacBook lane's session.** The owner took two additions to §2.4 and a sixth line for §2.6. They
  were put on #3533 on 2026-12-23, and the design's author read them the same day and saw no reason against. The owner
  also had parts 1 to 3 built ahead of the 2.11.0 cut ("go ahead", on the lane's question that named them). Parts 4 to
  6 keep the 2.11 plan's step 6, and part 6 keeps its own word from the owner.

**A launcher that no deploy replaces, with the worker as its child (§2.1).** The service runs one small program, the
launcher, and the launcher runs the worker as its child. The launcher decides which revision runs, prepares it, starts
it and recovers from it, and it isn't part of any revision it runs. A deploy moves the worker and never the launcher.
- **Where it is:** its own directory and its own virtual environment, outside every checkout, installed by hand from a
  commit the owner names. Its files and its service definition belong to root, so no revision it runs can rewrite the
  rule that picks what runs next.
- **What it holds:** the deploy service's public key, the last sequence number it accepted, and which revisions it has
  prepared. It keeps the running revision and the one before it.
- **Why the worker, or a supervisor deployed with it, doesn't decide** (revision 1's design). A replaced supervisor
  that starts and then fails takes its own recovery with it. And a revision that carries the rule for accepting
  revisions can change it.
- **How the launcher itself is changed:** by the owner's hand, rarely, from a named commit. The install keeps the
  launcher that was there. It starts the new one and waits for its first reading of a decision and its worker's first
  heartbeat. When either doesn't come in time, it puts the old one back by itself and says so.
- **When the launcher exits,** launchd starts the same one again.

**Following a deploy (§2.2).**
- **What it reads:** the deploy service's signed decision (`GET /health/decision`, the deploy route's §3.9), every 60
  seconds, with a fresh nonce each time. It doesn't read the runtime for this. The runtime's `/health/deploy` is
  unauthenticated, and the runtime is itself what a deploy replaces.
- **What it accepts:** a decision signed by the key it holds and carrying the nonce it just sent; whose sequence number
  isn't lower than the last one it accepted; and that names a full commit on `origin/main`, read with the launcher's
  own fetch from GitHub.

| the decision | what the launcher does |
|---|---|
| `matched`, and the commit runs already | Nothing |
| `matched`, a `deploy` of a commit that comes after the running one on `main` | Prepares it, then switches |
| `matched`, a commit that comes before the running one | Follows it only when the action is `rollback` and its sequence number is higher than that of the decision the running revision came from. Otherwise refuses it (`older_without_rollback`) and reports it |
| `pending` | Waits, and reads it again at the next poll |
| `not_matched` | Doesn't follow it, and reports it |
| Not signed, a wrong nonce, a lower sequence number, or not on `main` | Refuses it and reports it. The worker goes on as it is |

- **A decision is judged by its sequence number and its verification together, never by its commit alone.** Revision 1
  refused a deploy that wasn't verified yet, and didn't try again until the commit changed. The commit doesn't change
  when a deploy is verified, so that deploy would never have been followed.
- **What the launcher remembers is never enough to act on.** After a restart it may hold a prepared revision, and it
  asks for the decision again and judges it from the start. An older commit is compared with the decision the running
  revision came from, and not with the last one read, so a rollback read before a restart is still followed after it.
- **A revision that failed to prepare or to start isn't tried again on the same decision.** A new decision, for the
  same commit or another, is a new try. Verifying the deploy again makes one.
- **Preparing it:** a checkout at exactly that commit in the launcher's directory for revisions, with its own virtual
  environment installed from that commit's locks, while the old worker still serves. When preparing fails, the old
  worker goes on serving.

The switch, and the way back:
1. The launcher waits for the Mac unlocked and idle at or over the worker's idle threshold. The old worker keeps
   running meanwhile. This can take hours.
2. It asks the worker to drain (SIGUSR1). The worker finishes the claim it holds, submits it, sends its last heartbeat
   (§2.4) and exits. When the Mac has been used since, the launcher waits again.
3. **As the last thing before the start, it asks for the decision again,** with a new nonce, and starts the prepared
   revision only when the answer is signed, fresh, `matched`, and has the same sequence number and commit as the one it
   was prepared for. The answer is used within ten seconds, counted from when it was asked for until the worker's
   process exists, or it is asked for again.
   - **Any other valid answer supersedes the one it prepared for.** The prepared revision isn't started, the reading
     says so, and the new decision is judged from the start by the table above.
   - **No answer, or one that isn't valid,** starts nothing new.
   - In both cases the worker that was running starts again. It takes no work that needs Studio while the revisions
     differ (§2.7).
4. **The new worker has to register and have a heartbeat accepted** inside a bound, five minutes to begin with. When it
   doesn't, or exits first, the launcher stops it and starts the revision before it, and reports `failed_to_start` with
   the worker's last lines.
5. A worker that was put back runs an older revision than the deploy, so it takes no work that needs Studio (§2.7), and
   the reading says why. Nobody finds out from a silence.

- **SIGTERM stays a stop:** the claim in flight is abandoned, and the last heartbeat says so.
- **What the last answer leaves open.** The service can record a rollback just after it signed that answer, and the
  launcher can't know. For up to ten seconds it can still start the revision that was just superseded. The design holds
  what such a worker can do, and for how long:
  - **It gets no work.** The runtime gives a claim only to a worker on the revision in service, and gives none at all
    while a deploy holds the box. That covers work already queued (§2.7). A rollback's decision can be read only once
    its hold is on, or the runtime is shown stopped (the deploy route's §3.9), so a superseded worker never finds a
    runtime that would give it work.
  - **It leaves Studio alone.** A worker resets the tool before it registers (`Worker.serve`): it quits Studio and
    reopens it on the baseline. Under the launcher it registers first, as not ready, with the commit it runs from. It
    resets Studio only once the runtime has answered that it may take work.
  - **It is gone within about a minute.** The launcher asks again as soon as the worker's process exists, and every 60
    seconds after that. The first answer that supersedes the one the worker started on stops it at once, a `pending`
    one included. It holds no claim and has left Studio alone, so this doesn't wait for the Mac to be idle.
  - **While the deploy service can't be reached,** the superseded worker stays up, and the runtime still gives it
    nothing.
- A play already under way when a rollback begins was claimed by a worker that was current then. It goes on until its
  lease runs out, a minute at most after the runtime is stopped, and is then stopped too.

**The window, as one declaration (§2.3).**
- **The window keeps the Mac awake.** The launcher holds a `caffeinate -d -i` assertion exactly while the clock is
  inside the declared window, including its daily hours, and releases it outside. `run-window` stays as a manual step
  for a window the owner wants without changing the settings.
- **Outside the window the worker reads unready.** Its health probe reports `offline` with the reason
  `outside_window`, so nothing is queued to it only to be refused. This holds for a play without input too: the window
  is when the owner lends the Mac, whatever the play does.
- **The settings stay the owner's.** The launcher reads them and never writes them, and it re-reads them each minute,
  so a changed window needs no restart.

**What reaches the runtime (§2.4), with the two additions of 2026-12-24.**

| what | how | before this amendment |
|---|---|---|
| The window | The registration carries the four settings as written, beside the tool versions. `GET /api/v1/workers` shows them | Absent |
| **Whether the worker applies its window** (added 2026-12-24) | The registration carries, beside the four settings, the worker's own reading of its declaration: a yes, or the name a play is already refused with (`not_dedicated`, `window_unreadable`, `threshold_too_low`). The worker builds its policy once at its start, so the answer holds for the session | Absent. The reading could show a window that covers a run on a worker that doesn't apply it |
| A connection gap | The first heartbeat that gets through carries the gap: when the first failure was, when the last was, how many, and the last error's kind | Only in the Mac's log |
| **Why the reported status isn't simply ready** (added 2026-12-24) | Each heartbeat carries a reason beside its status, from a closed list, in the one field §2.3's `outside_window` uses. It never carries what the tool raised, since the triage role reads that route | Absent |
| A decision superseded | The next heartbeat carries the prepared revision that was discarded, and the sequence number of the decision that replaced it | Absent |
| A stop | A last heartbeat with `stopping` and its reason: `deploy_moved` (to which commit), `drained`, `signal` or `window_ended` | Silence |
| A decision refused | The next heartbeat carries its sequence number, its commit and why: not signed, not fresh, out of sequence, older without a rollback, not on main, not verified, failed to prepare (with the step that failed) or failed to start | Absent |
| The running revision | The registration carries the full commit the worker runs from, and the last sequence number accepted | Absent |
| A play refused while a person uses the Mac | Unchanged: `not_executed` with `idle_below_threshold` | Reaches the runtime |

The heartbeat's fields are additive on the existing route (`POST /api/v1/workers/sessions/{id}/heartbeats`), and the
reading adds them to `GET /api/v1/workers`. No route is added. This is #3554's second half.

**Tested on the Mac as it is used (§2.5).** Each is a recorded reading on the MacBook, with the runtime's reading of the
worker beside the Mac's own log. Nothing is assumed.

| condition | what the record must show |
|---|---|
| The screen locks during a window | Plays are refused `locked` and the refusal reaches the runtime. The worker stays registered. Once the screen is unlocked, the next play runs |
| A reboot | After a person logs in, the service starts the worker on its own. The record gives the time to the first heartbeat and the revision it runs |
| A person using the Mac | A play inside the window is refused `idle_below_threshold`, and the refusal is in the runtime's record |
| The deploy moves while a play runs | The play finishes and is submitted. The switch waits for it, then for the Mac unlocked and idle. The last heartbeat names the new commit |
| A revision not on main, and one that fails to prepare | The old worker keeps serving, and the runtime's reading carries the refusal with its reason |
| A decision with a wrong signature, one replayed with an old nonce, and one with a lower sequence number | Each is refused by name, and the worker goes on as it is |
| An older commit named by a `deploy`, then by a `rollback` | The first is refused (`older_without_rollback`), the second is followed |
| A deploy read as `pending`, then verified with the same commit | It is followed once it reads `matched` |
| A revision whose worker exits at once, and one that starts and never registers | The revision before it serves again inside the bound, with nobody at the Mac, and the reading says `failed_to_start` |
| The Mac in use, a revision prepared and waiting, and the deploy rolls back. Then the Mac falls idle | The last answer reads the rollback, so the prepared revision isn't started. It is reported superseded, and the worker runs the revision the rollback returned to |
| The same, with the launcher restarted while it waits: once before the rollback, and once after it | The same. Nothing is started from what the launcher remembered |
| The same, with the rollback not yet verified when the Mac falls idle | The prepared revision isn't started. The rollback is followed once it reads `matched` |
| A rollback recorded in the last ten seconds: the launcher is held after the signed answer and before the worker's process exists, and the deploy rolls back then | The superseded worker may start. It registers, gets no claim and leaves Studio as it was, read from Studio's own log and process. A play queued before the rollback and one asked for after it both go to the revision the rollback returned to, and never to it. The record gives the time from the rollback to its end |
| The launcher restarted between preparing a revision and starting it: once before the last answer, and once between that answer and the start. Each is done with the decision unchanged, and with a rollback meanwhile | It asks again every time, with a new nonce. With the decision unchanged the prepared revision starts. With a rollback it isn't started |
| The deploy service unreachable when the Mac falls idle | Nothing new starts, and the worker that was running serves on |
| A launcher replaced by one that can't start | The install puts the old launcher back by itself |
| A play asked for while the worker is on another revision than the deploy | It is refused `worker_revision_mismatch`, and a cycle that needs no Studio launches in the same minute |
| The Mac asleep outside the window | The worker reads `offline` and the reading shows the window, so the silence is expected |
| The network lost for a while | The first heartbeat after it carries the gap |
| Starting while the screen is locked | Read, not assumed: whether the tool's reset at start works under a lock. If it doesn't, the launcher waits for an unlocked screen before every start, not only after a deploy |

**What stays a person's (§2.6), with the sixth of 2026-12-24.** The design names these so nothing waits on them unseen,
and the worker's runbook lists them (`docs/ops/STUDIO_WORKER_RUNBOOK.md`):
- **Logging in after a reboot.** FileVault asks for the password at startup, and only a person types it.
- **A Studio update, and the re-qualification that follows it.**
- **Setting a window.** The owner writes the window's settings.
- **Installing the launcher and loading its service.** Its files belong to root, so it takes the owner's password, once
  and at each change of the launcher. The deploy service's public key is put in place then.
- **Keeping the Mac free during a window.** The idle threshold refuses a play when a person is using the Mac. It doesn't
  keep them off it.
- **Mains power, with the lid open** (added 2026-12-24). Nothing in the design or the code reads the power source or the
  lid. The awake assertion holds on battery too, until the battery ends.

**While the worker and the deploy are on different revisions (§2.7).** A deploy gives the box back once it is verified.
The worker switches later, when the Mac is unlocked and idle. In between, a play would be run by one revision's worker
for another revision's runtime.
- **Work that needs Studio is refused** (`worker_revision_mismatch`) while no worker that serves it runs the deployed
  revision. That covers a cycle's launch that needs the tool, a play asked for, and a claim of one already queued.
- **The claim itself is where it's decided,** in the transaction that would grant it (`WorkerRegistry.claim`). It is
  granted only when all three hold: the worker registered the runtime's own full commit, the deploy's record in
  service reads `matched`, and no deploy holds the box. A worker that registered no commit is refused too. Otherwise
  the work stays queued for a worker that is current.
- **The worker is told.** The runtime's answers to a registration and to each heartbeat say whether it may take work,
  and why not. Until one says that it may, the worker doesn't touch Studio (§2.2).
- **Nothing else is held.** A cycle that needs no Studio launches as usual.
- **It is the rule a missing worker already follows,** with one more reason. `leasing.no_worker_for` already narrows the
  workers that serve an operation to those that hold the right place, and says which don't, and `leasing.claimable_by`
  decides a claim. Both take the revision the same way. A Campaign's launch then waits and escalates as it does when
  no worker is there.
- **Full commits are compared.** The runtime knew nine characters of its own (`SOURCE_HASH`), so its image is given the
  full id.
- **It ships with following a deploy, and not before.** Until then the worker moves by hand, and this rule would refuse
  every play from a deploy until someone moved it.

**What following a deploy trusts (§3).** A worker that follows a deploy runs, under the owner's login on the Mac, the
code of whichever commit the deploy names. So whoever can get a commit onto main and deployed can run code on that Mac.
Before this design the same was true, except that a lane's session picked the moment.
- **The design binds it to the deploy's authorization.** The launcher follows only a signed decision for a verified
  deploy of a commit on main, and the owner authorizes each revision until graduation (the deploy route's §5 row 4).
- **Something on the network path can't choose the revision.** It can't sign, it can't replay, and it can't name an
  older commit. It can keep the launcher from hearing anything, and then the worker stays where it is and stops
  matching the deploy, which is refused and seen (§2.7).
- **What remains at risk:**
  - **The signing key is on the deploy's box,** under the account the lanes share there until the handover. Whoever
    has that shell can sign a decision. They still can't name a commit off `main`.
  - **The launcher and the worker run as the owner's user,** because Studio needs a person's login session. The
    launcher's files are out of the worker's reach. What the launcher remembers and its process aren't, so a hostile
    revision could stop it or make it forget. The nonce still keeps an old decision from being played back.
- **Until the deploy route is built,** the launcher follows nothing: it runs a revision named by hand. The hand script
  moves into `scripts/dev/` and the runbook, so the lane's restart is in the repository and repeatable.

**The thirteen decisions (§5),** approved by the owner on 2026-12-21 as recommended, with the correction to row 6:

| # | decision | approved |
|---|---|---|
| 1 | Where the design is recorded | A numbered amendment to SIP-0117, in the pull request that builds part 1. This one |
| 2 | What runs under the service | A launcher that no deploy replaces, installed by the owner and owned by root, with the worker as its child (§2.1) |
| 3 | What the worker follows | The deploy service's signed decision for a verified deploy of a commit on main, fresh and in sequence (§2.2) |
| 4 | When it follows an older revision | Only on a rollback's own decision, newer than the one the running revision came from (§2.2) |
| 5 | Where a revision runs from | Its own directory and virtual environment in the launcher's directory. The lane's checkouts are never the worker's |
| 6 | When a switch happens, and what if it fails | After the claim in flight is submitted, with the Mac unlocked and idle at or over its threshold, and on a decision read again at that moment. A worker that doesn't register inside the bound is replaced by the revision before it |
| 7 | While the worker and the deploy differ | Work that needs Studio is refused, and nothing else is (§2.7) |
| 8 | What keeps the Mac awake | The declared window, held by the launcher. `run-window` stays for a one-off |
| 9 | The worker outside its window | `offline`, with the reason `outside_window` |
| 10 | What the runtime is told | §2.4's additions, on the existing registration and heartbeat routes |
| 11 | Until the deploy route is built | The launcher runs a revision named by hand. The hand script and its runbook are in the repository |
| 12 | What is tested, and how | §2.5's conditions, each a recorded reading on the MacBook as it is used |
| 13 | What stays a person's | §2.6's five, named in the runbook. Six since 2026-12-24 |

Loading the service changes a host setting, so that step waits for the owner's word, as every host setting does. No
credential is added: the worker keeps its one client secret.

**In what order it is built (§4), and what each part carries.**
1. **The reporting** (§2.4). Built here.
2. **The hand restart script** in `scripts/dev/`, and the worker's runbook under `docs/ops/`.
3. **The launcher, its recovery and the window's awake assertion** (§2.1, §2.3), running a revision named by hand.
4. **Following a deploy, and refusing Studio work on a mismatch** (§2.2, §2.7), after the deploy route verifies its
   deploys and signs its decisions (#3532).
5. **The readings on the Mac** (§2.5), each recorded.
6. **Loading the service:** on the owner's word.

**A field ships with its sender.** §4 gives part 1 "the window and revision in the registration, the gap, the last
heartbeat and the refused revision". Part 1 carries what a worker knows by itself. What only the launcher knows comes
with the launcher, so the refused revision moves to parts 3 and 4. A field with no sender would be a column nothing
writes and a reading that always says nothing.

| §2.4's row | part 1 carries | comes later, with what sends it |
|---|---|---|
| The window, and whether the worker applies it | All of it | |
| A connection gap | All of it | |
| Why the status isn't simply ready | `tool_unreachable`, `tool_not_ready`, `tool_not_reset` | `outside_window`, with part 3 (§2.3) |
| A stop | `drained`, `signal` | `window_ended`, with part 3. `deploy_moved` and its commit, with part 4 |
| The running revision | The full commit | The last sequence number accepted, with part 4 |
| A decision refused | | `failed_to_prepare` and `failed_to_start`, with part 3: a revision named by hand can fail both. The signed decision's refusals, with part 4 |
| A decision superseded | | Part 4 |

**Part 1 as built: the wire.** Each key is optional, and a body without it means what it meant before.
- **A registration** (`POST /api/v1/workers/sessions`) carries two more keys:
  - `window`: `start`, `end`, `daily` and `idle_threshold_s` as the owner wrote them, each a text of 64 characters at
    most or null where nothing is written, and `applied`: `yes`, `not_dedicated`, `window_unreadable` or
    `threshold_too_low`. A tool that declares no window sends null. A setting that can't be read as a time is
    registered as written, and `applied` says so.
  - `revision`: the full commit the worker runs from, 40 lowercase hexadecimal characters, or null.
  - A value outside `applied`'s list, a setting over 64 characters or a revision of another form is refused
    (`WORKER_REGISTRATION_INVALID`, 422), with every defect named.
- **A heartbeat** (`POST /api/v1/workers/sessions/{id}/heartbeats`) carries three more keys:
  - `status_reason`, from `workers.StatusReason`. `tool_unreachable`: the tool didn't answer the worker's probe.
    `tool_not_ready`: it answered, and it isn't in a state an operation runs in. `tool_not_reset`: the worker's last
    reset of the tool failed.
  - `gap`: `first_failure_at`, `last_failure_at`, `failures` and `last_error`, from `workers.UnreachableKind`
    (`runtime_no_answer`, `runtime_server_error`, `identity_provider_no_answer`, `identity_provider_server_error`).
  - `stopping`, from `workers.StopReason`: `drained` or `signal`.
  - A word outside its list, a gap's time with no zone, a gap that ends before it starts or one with no failure is
    refused (`WORKER_REPORT_INVALID`, 422), with every defect named. Nothing of a refused heartbeat is applied
    (`leasing.worker_report`).
- **The reading** (`GET /api/v1/workers` and `GET /api/v1/workers/{worker_id}`) adds `status_reason`, `window`,
  `revision`, `last_gap` with when the runtime received it, and `stopping` with its reason and when. `squadops workers
  list` shows a stop or a reason beside the health, and `squadops workers show` adds a line for each.

**Part 1 as built: the runtime.**
- **The session keeps what the worker said** (`WorkerRegistry.report`): its reason and its stop as each heartbeat gave
  them, so a heartbeat that gives neither clears both, and the last gap with when it was received, until the next.
  The row holds one gap, so each gap and each stop is also logged (`remote_worker_connection_gap`,
  `remote_worker_stopping`).
- **A session whose worker said it is stopping reads `offline` from that heartbeat** (`leasing.health`), whatever
  status came with it. It stays the worker's live session until the worker registers again, so the reading goes on
  showing the stop. A play asked of it meanwhile is refused with the stop named: "macbook serves
  fixture-editor/play_scenario and is offline (last heard from at <time>; macbook said it was stopping: drained)"
  (`leasing.no_worker_for`).
- **Migration 2304** adds seven columns to `remote_worker_sessions`, each nullable with no default
  (`declared_window`, `revision`, `status_reason`, `last_gap`, `last_gap_reported_at`, `stopping`,
  `stopping_reported_at`), and four constraints: the two closed lists, and a gap or a stop held with when it arrived.
- **A session's reported words are read as stored.** The closed lists are held where a worker's word enters (the
  route, and the table's constraints), and never where a session is read. A stored window or gap must hold every key
  this version reads, and is refused by name when one is missing. A key beside them is a later version's and is left,
  as a later version's column is.

**Part 1 as built: the worker.**
- **The window** is the provider's to declare (`OperationRunnerPort.window`). The Studio runner answers from the
  policy it built at its start (`front.declared_window`), by the reading every input play gets, so the registered
  word and a play's refusal can't differ. A tool with no window answers none.
- **The commit** is stated by whatever starts the worker, in `SQUADOPS_GIT_SHA` (`worker_main.worker_revision`). The
  worker never reads its own checkout for it: a checkout's head says nothing of what its files hold. Started without
  one it registers none. Anything there but a full commit stops the worker before it registers.
- **The probe says which of two things is wrong** (`RobloxStudioRunner.health`): Studio's tool server didn't answer,
  or it answered and no Studio is connected, several are, the place is saved to the cloud, or Studio isn't in Edit
  mode. A failed reset is the reason whatever the probe read, until a reset holds. The status itself is still the
  probe's, so which worker is given work is unchanged by this part.
- **Every call that gets no answer is counted** (`Worker._unreachable`): a registration, a heartbeat, a claim, a
  renewal and a result. Each heartbeat and each renewal carries the gap until one that carried it is answered, so a
  heartbeat that is itself lost loses nothing. The worker's own status file is unchanged.
- **Two ways to stop** (`worker_main.serve_until_stopped`). SIGTERM and SIGINT stop the worker at once, and its last
  heartbeat says `signal`. SIGUSR1 drains it (`Worker.drain`): it takes no new claim, finishes and submits the one it
  holds, says `drained` and exits. A drain before it ever registered ends with no session to say so in.
- **The last heartbeat is sent once and waits ten seconds at most** (`Worker.say_stopping`). When the runtime doesn't
  answer in that time, can't be reached or no longer knows the session, the worker's log says the runtime wasn't told,
  and the worker stops. The runtime then reads the stop as silence, which is what it saw.

**Where part 1 differs from the approved text, or settles what it left open.** Each is the MacBook lane's, under the
owner's word to build the part (2026-12-24), for the reason given.
1. **The refused revision moves from part 1 to parts 3 and 4** (the table above). §4 lists it under part 1. Nothing
   in part 1 can refuse a revision.
2. **A stop reads `offline` at once.** §2.4 gives a stop a last heartbeat and doesn't say how the session reads
   afterwards. The rule holds whatever status comes with the stop, so no worker's wording of its last heartbeat
   decides whether a stopped worker is given the next play.
3. **The commit is stated to the worker, never found by it.** §2.4 says the registration carries "the full commit the
   worker runs from" and not where the worker learns it. The hand script (part 2) and the launcher (part 3) prepare
   the checkout, so they state it. The per-user agent of #3046 states none, so a worker under it reads `revision: not
   stated` until part 3.
4. **The last heartbeat isn't retried.** §2.2 says the worker "sends its last heartbeat (§2.4) and exits". A stop
   that waited for an unreachable runtime would hold the Mac's switch for as long as the network was away.
5. **A session's reported words are read as stored,** where the registry's protocol states (`OperationState`,
   `AttemptOutcome`, `FenceRefusal`) are read through their lists. A protocol state this version doesn't know can't
   be acted on, and raising is right. A worker's word about itself is only shown. Every registry call reads the live
   sessions, and nothing ends a session but its worker's next registration, which is one of those calls. Read
   through this version's lists, one word a later part added would stop every registration, claim and reading on a
   runtime rolled back across that part, until the row was repaired by hand.
6. **"With the worker's last lines"** (§2.2's step 4, for `failed_to_start`). The addition of 2026-12-24 keeps what a
   tool or a process raised out of this reading. Part 3 builds that report, and its amendment says how the two are
   held together.

**Deploying it.** The runtime is deployed before a worker is moved to this part.
- **A runtime with this part and a worker built before it:** the worker registers and heartbeats as before. Its
  reading shows no window and no revision.
- **A worker with this part and a runtime built before it:** the worker's registration always names `window` and
  `revision`, null when it has none. The older runtime refuses a body with a key it doesn't know, so the worker is
  refused when it registers (422) and stops with its reason in its log, and never hours later at its first heartbeat
  that has a gap to carry. Under the per-user agent, launchd would start it again every 30 seconds, and each start
  resets Studio first. So the order is kept.
- **The way back across this part.** The columns stay, and the older code never selects them. A worker with this part
  is refused when it registers again, and one already registered is refused at its first heartbeat that carries a
  reason, a gap or a stop, and stops. So the worker is stopped before the runtime is rolled back.
- **The way back across a later part** that adds to what a worker says: the sessions it wrote are read as stored
  (item 5), and shown with that part's words.
- **For a later part.** A word added to a closed list is added to its `StrEnum` and to the table's constraint in a new
  migration named `23NN_remote_*.sql`, which `test_migration_vocabularies.py` holds to each other. A stored window or
  gap may gain a key. It never loses or renames one that an earlier version reads.

**Not read live.** Nothing here was run against a deployed runtime, the Mac's worker or Studio. The worker starts only
in a play window the owner names, and none was open. The Studio runner's window and probe are held by unit tests over
the runner with Studio's session stood in for. The live reading is #3554's remaining item and part 5's.

**Tests.**
- `tests/unit/remote_execution/test_worker_reporting.py`, entered at `Worker.serve()` and at
  `worker_main.serve_until_stopped`, the two callers the worker's process uses:
  - over HTTP, through the real routes and registry, to `GET /api/v1/workers` as an operator: the window, the
    commit, `tool_not_ready`, a gap with its exact times, count and kind carried by exactly one heartbeat, and the
    stop;
  - a gap while an operation runs is carried by the renewal that gets through; a failed reset is the reason until a
    reset holds; a drained worker finishes its claim and takes no other; a drain before the runtime ever answered;
    each signal stops the process its own way; a stop the runtime can't be told of, away or hanging, still stops.
- `tests/unit/remote_execution/registry_contract.py`, over the memory store and, in the integration suite, over
  Postgres: what a worker registers and reports is kept as it said it; a worker that states no window or commit; a
  worker that said it is stopping is offline at once and named as stopped.
- `tests/integration/remote_execution/test_postgres_worker_registry_integration.py`: the way back. The table's lists
  are widened as a later part's migration would, a session is left holding that part's words, and this version's
  registry reads it, rules on it, takes the worker's next registration and grants its claim.
- `tests/unit/remote_execution/test_worker_session_rows.py`, entered at the row reader: a later version's row is read
  as stored, and a stored document without a key this version reads is refused by name.
- `tests/unit/api/test_worker_routes.py`: a heartbeat or a registration outside the lists is refused whole with every
  defect named, and a window written unreadably is registered as written.
- `tests/unit/api/test_worker_readings.py`, through the routes and the CLI: a reason, a gap, a window, a commit and a
  stop as an operator reads them; a window the worker doesn't apply; a worker built before this part; a session a
  later version wrote.
- `tests/unit/remote_execution/test_http_worker_api.py`: each kind of call that got no answer, and the body a worker
  with nothing to state still sends.
- `tests/unit/remote_execution/test_roblox_studio_front.py` and `test_roblox_studio_read_side.py`: the window as
  written and whether it is applied, a play refused under the word the worker registered, every refusal of the
  declaration being a word the runtime accepts, and the probe's two reasons.
- `tests/unit/remote_execution/test_worker_main.py`: the commit the starter states or none, and a stated commit that
  isn't a full one stopping the worker before it registers.
- Fifteen bugs were put back one at a time, and each was caught by a test named above.

**Who ruled.** The owner: the design (2026-12-21 and 2026-12-22), the two additions and the sixth line, and the build
of parts 1 to 3 ahead of the cut (2026-12-24). The MacBook lane, under that word: the six items above. The Spark lane
wrote the design and read the additions, and neither lane's reading is an approval.

## R5.63 The worker's restart by hand, as one command (#3533's second part, 2026-12-24; R5.62's §4 item 2 and decision 11)

**What this amendment is.** Part 2 of the worker's lifecycle as built: `scripts/dev/restart_studio_worker.py`, and its
section of `docs/ops/STUDIO_WORKER_RUNBOOK.md`. Until the launcher of part 3 is installed, the worker moves to a
deploy's commit by hand, and R5.62's decision 11 puts that hand restart in the repository. The script the lane used
until now was in a session's scratch directory and is gone, so this one is written from the design's description of
it (§1: "waits for the Mac unlocked and idle for at least 120 seconds, fast-forwards the main checkout to one named
commit of main, stops the running worker and starts the new one").

**What it does, in order.**
1. **It reads, and refuses by name before anything changes.** The commit is a full id on `origin/main`. The
   checkout is on `main`, has no tracked change, and is at the commit or behind it. The worker's service isn't
   loaded. The env file is a worker's settings. At most one worker runs. The commit installs nothing the
   environment lacks, or the person has said it is installed.
2. **It waits until the Mac is free:** unlocked, its session on the console, untouched for the idle time. It reads
   them with the Studio adapter's own readers (R5.37), and a state that can't be read is refused.
3. **It stops the running worker.**
4. **It moves the checkout to the commit,** forward only.
5. **It starts the worker,** stating the commit as `SQUADOPS_GIT_SHA`.
6. **It waits for the worker's own status file to say it registered.**

It exits 0 when the worker registered, 2 when it refused and changed nothing, and 1 when it stopped part-way, saying
what runs now.

**Where it differs from the design's description, and why.** The design describes the lane's script in one sentence.
Each of these is a choice that sentence leaves open or that building it changed.
1. **The worker is stopped before the checkout moves.** The sentence names the fast-forward first. A worker imports
   its modules as it goes, so a checkout moved under a running worker would run two revisions at once.
2. **A drain is the default stop, and only a worker known to drain is drained.** R5.62 gave the worker its drain
   (SIGUSR1). A worker from before it has no handler for that signal and ends at once with no word to the runtime.
   The script records the worker it starts (its process id and commit, in
   `~/Library/Logs/squadops/worker-hand-start.json`), and drains a running worker only when that record names it
   and its commit is R5.62's merge or later. Any other is refused until the person asks for `--stop at-once`.
3. **A stop that outlasts its time ends the restart there.** The worker is never ended by force. The checkout isn't
   moved and no second worker is started beside one still finishing its play.
4. **The commit is stated, so the worker registers it** (R5.62's third item). The lane's script stated none.
5. **A loaded service refuses the hand restart.** launchd restarts that worker itself, and a worker started beside
   it would be a second one under the same id.
6. **A commit that changes what the environment is installed from is refused until the person says it is
   installed.** The script installs nothing: the checkout's environment is the lane's too. What it compares is the
   lock files and what `pyproject.toml` declares to install. A version or a tool's settings in that file install
   nothing, and a first dry run on the Mac was refused for a lint rule. The launcher of part 3 prepares an
   environment per revision, and this refusal goes with the hand restart.
7. **It moves a checkout forward only.** The way back is the person's: they put the checkout at the earlier commit
   and name it, and a checkout already at the commit is restarted where it stands.
8. **The start is confirmed from the worker's own status file,** written since the start. An earlier worker's status
   isn't read as the new one's. A worker that exited is reported with its last log lines. One that runs and hasn't
   registered is left running, since it may still be opening Studio, and what its status says is printed.
9. **The worker is started with the service's environment:** the env file's settings and the search path launchd
   gives an agent, and no variable of the shell that ran the script. What starts by hand then starts under the
   service.
10. **What was read before the wait is read again after it.** The wait can be an hour. A worker that came or went,
    or a checkout that moved or was edited meanwhile, refuses the restart before anything is stopped.

**What it doesn't do.** It doesn't keep the Mac awake (`worker_service.py run-window` stays its own step until part
3's assertion), follow a deploy (part 4), or install. It is run in a play window the owner names, as every restart of
the worker is.

**Not run live.** The script hasn't restarted the worker: that takes a play window. On the Mac it has only read:
- its host readings, on the real machine: the service not loaded, no worker running, the screen unlocked, the
  session on the console, and "touched 0 s ago" refused at the idle time;
- a dry run against the main checkout, which named the commit it would move to and what it would do;
- a dry run from a worktree on another branch, refused by name.

**Tests.** `tests/unit/scripts/test_restart_studio_worker.py`, entered at the script's `main` over a real git checkout
with an origin behind it, and a stand-in for the Mac:
- the whole restart: the drain is asked while the checkout is still at the old commit, the worker is started at the
  new one with the commit stated, the env file's settings, the service's search path and no variable of the shell,
  an untracked file is left alone, and the start is recorded;
- nineteen refusals that change nothing, each by name;
- the wait for the Mac; a worker or a checkout that changed during it;
- a worker that outlasts its drain or its stop; one that exits at its start; one that doesn't register, and an
  earlier worker's status still in the file;
- a dependency change once the environment is said installed; a checkout already at the commit; a dry run;
- which processes in `ps`'s output are this user's workers.

Twenty-seven bugs were put back one at a time, and each was caught. Two defects were found by the tests before any
of that: a status file path read as a path when the setting is text, and a changed file's name printed without its
first letter.

**Who ruled.** The owner: the build of parts 1 to 3 ahead of the cut (2026-12-24). The MacBook lane, under that
word: the ten items above.

## R5.64 The worker's launcher, on a revision named by hand (#3533's third part, 2026-12-24; R5.62's §2.1, §2.3 and decision 11)

**What this amendment is.** Part 3 of the worker's lifecycle as built: the launcher, its recovery and the window's awake
assertion. It runs a revision named by hand until the deploy route signs its decisions (part 4). It is built and tested,
and it isn't installed: installing it loads a service on the Mac, which is part 6 and the owner's word.

**Where it is.**
- The rules are `src/squadops/remote_execution/launcher.py`. What they do on a Mac is
  `adapters/remote_execution/launcher_host.py`, behind `LauncherHost`. The composition root is
  `squadops.remote_execution.launcher_main`.
- `scripts/dev/worker_launcher.py` has `name <commit>`, `status`, `install` and `uninstall`.
- Installed, its programs are in `/Library/SquadOps/worker-launcher/<commit>` and its agent is
  `/Library/LaunchAgents/xyz.backspring.squadops.worker.plist`, all of it root's. What it remembers, and the revisions
  it prepares, are the user's, in `~/.local/state/squadops/worker-launcher`.
- The label is the worker's own service's (#3046), so launchd can't run both. Each installer refuses while the other's
  agent is there, and `squadops doctor` fails when it finds two.

**What it runs.** A *naming* is one full commit and an id of its own. Each naming is decided once: its revision comes to
serve, or it is refused. Naming the same commit again is a new naming and a new try, as a new decision is in §2.2.
1. **It prepares the revision while the worker that runs serves on.** It fetches main into a repository of its own. It
   refuses a commit that isn't on main (`not_on_main`). It exports the commit's files, makes an environment from that
   commit's `requirements/base.lock` with wheels only, imports what the worker imports, and has that revision read this
   Mac's settings. A marker written last says it is prepared.
2. **It waits until the Mac is free,** by the declaration every play is held to: unlocked, the session on the console,
   and untouched for the window's idle threshold, or for 120 seconds when no window applies. A state it can't read isn't
   free.
3. **It drains the worker** (SIGUSR1), waits again until the Mac is free, and starts the prepared revision with the
   commit in `SQUADOPS_GIT_SHA`.
4. **The new worker has five minutes to register and have a heartbeat accepted after that,** read from the status file
   it writes and counted in time the Mac is awake. The registration alone doesn't count. When it exits first, or hasn't
   by then, it is stopped, its naming is refused as `failed_to_start`, and the revision before it starts at once. A
   worker told to drain before it was heard keeps the same five minutes.

**What else it does.**
- **A worker that exits by itself** is started again after 30 seconds, on its own revision, whether or not another
  revision is waiting for the Mac.
- **The owner's settings are read again each minute and never written.** A worker that runs on changed settings is
  drained at once, so a window that was closed isn't played in, and it is started on the new ones when the Mac is free.
  Settings that can't be read twice running drain it the same way, and nothing starts until they can be read.
- **The Mac is kept awake exactly while its window is open** (`caffeinate -d -i`, tied to the launcher's process),
  daily hours included, whether or not a worker runs. A window the worker doesn't apply keeps nothing awake.
- **A worker the launcher didn't start is waited for and never signalled.**
- **A failure of the launcher's own work never stops a worker that serves.** A file it can't write is said in its log and
  written at a later look. A look that fails is followed by the next. Any failure to prepare is a refusal of that naming.
- **A worker that served and was told to drain is waited for without a bound,** since it may hold a play. `status` says
  that it is being waited for. A play has its own bound, and a worker that hangs is `offline` at the runtime.

**What reaches the runtime.** Migration 2305.
- **`outside_window`.** Outside a window its worker applies, the Studio worker's probe reads `offline` with that reason
  and doesn't ask Studio. It is the reason given even when the last reset failed. A play asked for then is refused with
  it: "macbook serves … and is offline (last heard from at <time>; macbook reported outside_window)". A window that is
  undeclared or unreadable changes nothing here.
- **Outside that window the worker claims nothing.** A play queued before the window closed stays queued, until the
  window opens or its requester stops waiting. The worker's reading is one heartbeat old at most (15 seconds).
- **The refused revision.** `refused_revision` in a heartbeat: the commit, `reason`, `step` and `refused_at`. The reasons
  and steps are closed lists: `not_on_main`; `failed_to_prepare` at `fetch`, `drain_unknown`, `source`, `environment` or
  `settings`; `failed_to_start` at `exited` or `not_registered`. The session keeps the last one, `GET /api/v1/workers` and
  `squadops workers show` read it, and the runtime logs each (`remote_worker_refused_revision`).
- **The launcher holds no credential and calls nothing,** so its worker carries that word. The launcher leaves it in a
  file it names to the worker (`SQUADOPS_REFUSED_REVISION_FILE`). The worker reads the file before each heartbeat and
  says it once in each session. A file it can't read is logged and not sent.

**Where it differs from the approved text, or settles what it left open.**
1. **A revision's source is an export of the commit's files** (`git archive`), where §2.2 says a checkout. No git state
   can then move under a running worker.
2. **"With the worker's last lines"** (§2.2's step 4) are kept in the launcher's log on the Mac. The runtime gets the
   closed reason and step alone. This settles R5.62's item 6: what a process raised can name a path or an app, and the
   reading's rule is that none does.
3. **A commit from before a worker drained is refused** (`drain_unknown`; R5.62's merge, `a7210b61e`). SIGUSR1 ends such a
   worker at once with no word to the runtime, so the launcher could start it and never switch away from it cleanly.
4. **The revision before starts at once,** without waiting for the Mac to be free. The Mac was free when the switch
   began, and waiting would leave it with no worker for as long as a person used it.
5. **`window_ended` isn't built.** R5.62's table gave it to this part. Outside its window the worker stays registered and
   says `outside_window` (§2.3), so nothing stops because a window ended.
6. **Settings that change drain the worker.** §2.3 says "a changed window needs no restart". A worker reads its settings
   once, at its start, so the launcher restarts it and the owner doesn't have to.
7. **Naming a revision is this user's.** The file that names one is in the user's own directory. It can name only a
   commit of main, and part 4 replaces it with the signed decision.

**The install, and what it asks.** The owner runs it as themselves. It builds the launcher in their own directory: a copy
of the interpreter with every library that interpreter took from outside the system copied beside it and signed again,
its packages from the lock file, and the source of the commit named. Then it asks for the password. Only the system's own
tools run as root, and none of this repository's code does. The launcher that was there is kept. The new one is loaded
from its own directory and has 15 minutes for its worker's heartbeat to be accepted. Only then does its agent replace the
one that starts at login. When it isn't heard, or the install is interrupted, the old one is loaded again and the install
says so. Going back takes no password, since nobody may be at the terminal by then. The first install on a Mac with
nothing named yet waits for the launcher's own word instead. **What this leaves open:** the install trusts the account it
is run from at that moment, since that account builds what root then owns.

An agent in the machine's library starts for every user who logs in. The launcher is told whose it is and ends cleanly
for anyone else, and launchd starts it again after any other end.

**Deploying it.** The runtime goes first, as for R5.62: a runtime without migration 2305 refuses `outside_window` and
`refused_revision` (422), and the worker stops. For the same reason the worker goes back before the runtime does.

**Run on the Mac, 2026-12-24,** in a scratch directory with the fixture provider and a runtime's worker routes on the
loopback. Studio, launchd and the deployed worker weren't touched.

| what was done | what happened |
|---|---|
| The launcher built to stand alone, then moved | Built in 29 s, 223 MB. It ran with 891 libraries loaded, none from outside the system and itself |
| A first revision named (`c3ba6eae2`) | Prepared in 10 s, and it served |
| A second revision named | Prepared, the first drained, the second started 5 s later and served |
| A revision whose worker exits at once | `failed_to_start` at `exited`; the one before started in the same step, and the operator's reading showed the refusal |
| The worker killed | Started again after 30 s. Its new session said the refusal again |
| A setting changed | The worker was drained and started on the new one |
| The launcher stopped (SIGTERM) | It ended in 2 s with its worker, whose last heartbeat said `signal` |

**Not run live.** The install itself, launchd, the real worker and Studio, a reboot, a lock and a person at the Mac. Those
are parts 5 and 6.

**Tests.**
- `tests/unit/remote_execution/test_worker_launcher.py`: the rules, entered at `Launcher.step` and `Launcher.run` over a
  host that keeps time: each way a start fails, the waits, the restarts, the settings and the window.
- `tests/unit/remote_execution/test_launcher_host.py`: the host over a real git repository, real environments and real
  processes: each step a revision is refused at, a half-written revision, the drain, and the assertion's process.
- `tests/unit/scripts/test_worker_launcher_command.py`: an install on a scripted Mac and each way it is put back, what
  runs as root, and what is refused before anything changes.
- `tests/unit/remote_execution/test_worker_reporting.py`: the wiring, from the file a launcher leaves, through the
  worker's loop, HTTP, the routes and the registry, to the line `squadops workers show` prints.
- `registry_contract.py`, over memory and Postgres: a refused revision is kept until another, and a play refused outside
  the window says so. The Postgres suite reads a later part's reason as stored.
- Fifty bugs were put back one at a time. Forty-seven were caught at once, and the other three after a test was made
  stricter: a registration taken for a heartbeat, the way back waiting for a person, and a prepared revision fetched
  again.

**What an independent review found** (2026-12-24, before the merge: a second reader with the code and no account of it).
Six defects, each fixed with a test that fails without the fix.

| what it found | what it does now |
|---|---|
| A fetch from a server that goes silent wasn't ended at the step's 15 minutes. git leaves the connection to a process of its own, which held the output open, and the launcher's loop could wait on it | The step's output goes to a file, and the process is ended with everything it started |
| A second interrupt during an install stopped the way back. A shell that closes can send two | The first one starts the way back, and the rest are ignored |
| A full disk ended the launcher, and with it a worker that might hold a play | The three rules on the launcher's own failures, above |
| A play queued before the window closed was still claimed outside it | Nothing is claimed outside the window |
| Time the Mac slept counted against the five minutes, so waking it refused a revision that had time left | The bound counts time awake |
| A worker told to drain before it was heard had no bound | It keeps the five minutes |

**Who ruled.** The owner: the build of parts 1 to 3 ahead of the cut (2026-12-24). The MacBook lane, under that word: the
seven items above.

## R5.65 Studio doesn't start at login, and the rest of the worker's lifecycle leaves 2.11 (2026-12-24; R5.62, R5.64, the 2.11 plan's D7)

**What was ruled.** The owner, in the MacBook lane's session on 2026-12-24: "I just don't want Roblox fired up everytime I
log into this mac. Testing roblox is a short term patch while we get the game dev capability built out". Then "yes", to
the lane's question whether to move #3533's three remaining parts out of 2.11, to wait until the game development
capability is built, and to have the commissioning checks updated to match.

**What changes.**
- **Parts 4 to 6 of the approved design leave 2.11:** following a deploy's signed decision and refusing Studio work while
  the revisions differ, the readings on the Mac as it is used, and loading the service. They return when the game
  development capability is built. R5.62 stays the approved design for them, except for the point below.
- **A person starts the worker for each window the owner names, and stops it afterwards**
  (`scripts/dev/restart_studio_worker.py`, R5.63). Nothing on the Mac starts it at login or after a reboot.
- **The launcher (R5.64) stays built and isn't installed.** Its agent starts at login, as R5.62's design has it. That is
  what the owner ruled out, so whoever takes these parts up settles it with the owner first.

**The evidence.** The worker's own service (R5.23) was recorded as "installed and not loaded". launchd loads a file in
`~/Library/LaunchAgents` at the next login when it says `RunAtLoad`, as this one did. The Mac restarted at 12:56 on
2026-11-16, and at 13:00 the worker had started by itself. A worker resets Studio as it starts, before it registers and
whatever its window says, so Studio opened too. The service was removed on 2026-12-24 (`worker_service.py uninstall`). Its
settings are all in the worker's own settings file.

**What whoever takes them up settles, beside the start at login:** a worker that starts outside its window opens Studio
today. R5.62's design has it register first and reset Studio only once the runtime says that it may take work, which is
part 4's.

**What stays.** Parts 1 to 3 as built: the worker's reporting, the restart by hand, and the launcher's code. Outside its
window a worker claims nothing.

**What it costs.** Nothing brings the worker back after its host restarts or after it exits. No rule refuses a play when
the worker and the runtime are on different commits: `GET /api/v1/workers` shows the worker's commit, and a person
compares the two.

**Who ruled.** The owner, 2026-12-24, both points.

## R5.66 A play that a restart interrupts is played again (2026-12-24; R5.6, #3829; implementer's record, for the owner)

**What was wrong.** An agent answers a restarted runtime that asks for a finished task again with the reply it had sent
(#1929), so that no task is run twice. A play asks the runtime for its operation all the time it runs, so a restart ends
it: the new runtime waits on no send of it, and the agent's reply says `interrupted`. The restarted runtime then asked
again, and was answered with that reply. The candidate read `blocked_unverified`, and the Campaign spent its repair on
work that nothing had found fault with.

**What changes.** A reply that says no more than that the task was interrupted is sent and not kept. So the runtime that
asks again gets a play. Its send is a new one, so the operation left from the send before is superseded (R5.6). Every
other reply is kept as before, a play that failed among them.

**What stays.** An interruption with no restart is still the play's answer, and reads not verified: a worker that was
stopped, or one that was asked to stop. A worker's own second claim of an operation is the registry's, by its attempts.

**The evidence.** A scripted Campaign plays three times. Its runtime was stopped right after each play was sent and
started again, four times for each play. On main a stop in the first or the third play ended the Campaign escalated, 8 of
8, and a stop in the second changed nothing, 4 of 4. With this all 12 end as undisturbed. The tests enter at the agent's
queue callback (`tests/unit/agents/test_entrypoint_task.py`).

**Who ruled it.** The implementer, for the owner's review.

## R5.67 A screenshot names the player's view (#3859, 2026-12-27; R5.43, R5.45)

**What was wrong.** Studio updated itself to 0.751.0.7511605 on 2026-12-26, and its `screen_capture` then required an
argument, `datamodel_type`. The harness didn't send it, so Studio refused every capture with "datamodel_type is required".
Each play completed and its assertions were read, and each step's log entry said `not taken: …`, as R5.43 has it. So no
play on that Studio carried a picture, and the re-qualification passed.

**What changes.** The harness asks for `Client`. The tool's own definition offers two views: `Edit`, "the edit-time
viewport", and `Client`, "what the player sees in a running playtest". A play's screenshots are taken only while it runs,
so the view is fixed in the session and isn't a caller's choice.

**What stays.**
- It sends no camera arguments, a failed capture never fails the play, and the evidence and its check are R5.43's.
- **The provider's version stays 2,** so the fix needs no re-qualification: no assertion reads a picture.
- **A re-qualification still passes when every screenshot is refused.** The log names each one, and nothing reads the log for
  it.

**The evidence.**
- **The definition was read** from the qualified Studio on 2026-12-27 with `tools/list` alone. Its digest is the one the
  passing qualification record holds for `screen_capture` (`63d157e9…`).
- **On main at `45b53d9a2`,** a hand play on 2026-12-27 was refused all seven of its captures.
- **The tests** enter at `RobloxStudioRunner.run`. The stand-in refuses a call that names no view, in Studio's words. Seven
  of the file's eight tests fail on the call as it was, and pass with this
  (`tests/unit/remote_execution/test_roblox_studio_screenshots.py`).
- **Not read yet:** a picture from a play on the real Studio. It needs a play window on the worker's Mac, and #3859 stays
  open for it.

**Who ruled it.** The owner placed #3859 in 2.11 on 2026-12-27, in the MacBook lane's session ("yes"), with its build and
its merge. The view is the implementer's, from the tool's own definition.
