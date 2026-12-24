# SquadOps Development Roadmap

Living document tracking the implementation progression from initial prototype to production framework.

## Versioning Convention

Semver with an **even/odd minor** overlay (parity gates *features*, not hardening — #281): **even minors (1.2, 1.4, …) are feature releases** (led by a headline feature SIP; hardening rides along), **odd minors (1.3, 1.5, …) are feature-free stabilization releases** (the big risky refactors + debt paydown), and **patches ship urgent fixes any time, either lane.** Hardening lands wherever it's ready. See `docs/plans/1-2-0-release-plan.md` and CLAUDE.md.

## Forward Cadence (planned)

Version labels per the even/odd remap in `docs/plans/2-0-roadmap-reconciliation.md` (Findings 2 + 4):

- **v1.3 — shipped 2026-07-08** (first stabilization minor; see Release Timeline).
- **v1.4 — shipped 2026-07-31** — **the Verified Canonical App Build**: the dual-lane golden-path pair — Contract-First Build Scaffolding (**SIP-0099**, Lane M headline) + Ephemeral Application Sandbox 1.4 floor (**SIP-0102**, Lane S headline — floor shipped: sandbox service + canonical env image + post-hoc delivered-app audit; the SIP itself STAYS ACCEPTED, SIP-0090-Phase-1 precedent, until migration steps 3–7 land: in-cycle typed-op routing, clean-room verdicts at finalization, #306 qa-Node retirement, golden-path live validation) — with **SIP-0098** Verification Contracts and **SIP-0100** Scaffolded Test Harness/Frozen-File Enforcement as the arc, and three windows of fix packages as hardening. **Cut-gate supersession (owner decision 2026-07-28, executed at cut):** the original gate here ("≥3 consecutive golden-benchmark runs, squad-authored-manifest mode only") was replaced by the pre-registered **Functional App Yield** fixed-budget measurement (`docs/plans/functional-app-yield-measurement.md`) in **seeded-manifest (bind) mode** — exit number **FAY 6/6 (100%), greens 5/6, five consecutive**, on frozen deploy `9522ef4d`. What this honestly demonstrates: given a PRD **and a fully specified interface manifest**, the squad implements, verifies, and delivers a working app. **What remains unmeasured — by the original gate's own correct reasoning — is squad-authored-manifest mode; that rung moves to v1.6 as a headline.** SIP-0101 Cycle Replay Harness stays accepted (deferral condition now spent). Plan: `docs/plans/1-4-evidence-arc-plan.md`.
- **v1.5 — shipped 2026-08-07** — **Finish the Promises, Extract the Proven** (see Release Timeline): SIP-0096 verification integrity completed and implemented, qa on the typed-acceptance seam (#670), correction evidence + progress-aware termination (#687/#431/#435), and the structural quarantine's extractions (#663 context assembly, #331 planning package, #730/#504 typed-check governance, #481, #734) plus SIP-0101's minimum replay slice. Feature-free verified at the cut; contract v9 / manifest v4 byte-stable. Original slate, for the record: serious hardening on the 1.4 machinery. On the slate from earned evidence: executor context-assembly extraction (#663, the #186 strangler lineage), curated typed-check menu, workspace-revision unification, **qa typed-check enforcement (#670 — owner-ruled fork 1, 2026-08-04)**: `qa.test` joins the typed-acceptance seam, so authored checks AND framework injections both reach qa emissions. Ruled buildable because #671 (v1.4.1) disarmed the loaded gun it was blocked on — a nonexistent `import_present` module is now rejected at the gate — and because leaving it out silently excludes qa from every framework check, measured on shk-3 where #689 never reached the qa suite emission, the **"show the author the contract" package** (the #629/#627 family; its #686 authoring-rules-render item pulled forward to the 1.4.2 patch plan, PR #692), plus accumulated debt; scope finalized at freeze-exit per the odd-minor convention (substance gates the cut, not the clock). Plan: `docs/plans/1-5-0-stabilization-plan.md`.
- **v1.6** — **the Authorship release** (reshuffled 2026-08-03, `docs/plans/post-1-4-roadmap-reconciliation.md`): **Squad-Authored Interface Manifest** (Lane M headline — the authorship rung moves up the ladder: from filling a given design to authoring the design from the PRD, under the same gate discipline — manifest-authoring framing task, schema + winnability gates in-cycle, manifest review gate, measured in its own FAY-style window; this IS the 1.4 gate's deferred squad-authored-manifest condition; **SIP-0103**, accepted 2026-08-07, `sips/accepted/SIP-0103-Squad-Authored-Manifest.md` — accepted with its §5a/§5b/§5c design-review rounds in force, including the scope correction that mechanical contract derivation enters scope) + **Generalized Build Capability** (Lane S headline — pluginized blueprints via the Stack Blueprint contract, second stack; scope includes the QA-decomposition anchor's structural derivation: tasks declare produce-vs-verify and `expected_artifacts` derive from the blueprint's ownership map, making the shk-1 dual-claim class inexpressible). Riding: SIP-0091 duty durability, SIP-0090 Phase 2, SIP-0102 migration steps 3–7, **SIP-0093 completion** (93.4 + §5.8 merge rules, amended so merge-time plan validation revises *before* the gate — the shift-left that turns a framing re-roll into an in-task retry), agent-comms delivery guarantees (hardening). Gated on **Functional App Yield repeatably > 0 in authored-manifest mode**, banked as the authored-mode baseline. (Campaign moved out → v1.8: automating relaunch over authored-mode cycles requires the authored-mode baseline to exist first.)
- **v1.7** — stabilization (feature-free by rule): **every port is actually a port** (identity assigned 2026-08-07, `docs/plans/post-1-5-roadmap-reconciliation.md`). Where 1.5 extracted structure *inside* the machinery, 1.7 fixes where the machinery meets the outside world — hexagonal architecture enforced rather than aspirational. Load-bearing for two consumers: the Atlas provider migration cannot happen safely while a vendor's status vocabulary lives in domain objects and the composition root bypasses the factories, and 1.8's scorecard grades over seams that must be stable first. Pool, classified in the 1.5 plan's capacity roll and re-verified at the post-cut sweep: **boundary/vocabulary leaks** (#377 Prefect `State` in domain objects, #381 its `TaskResult.status` twin, #305 Part B, #559's residual `task_type ==` sites, **#922 three meanings of "capability"** — `capability_id` is the task type, `dev_capability` is a stack settings bundle, and the capability-packs SIP needs the word for bindable agent competence; **must land before packs publish against it**, since the name would then be frozen in a distribution format), the **composition-root cluster** (#301/#154/#286 — **design gate before code**; these alter runtime initialization), **provider neutrality / Atlas groundwork** (#313 + the LLM-port characterization suite, #707's allowlist inventory and precedence ruling, #410's observability half), **wide infrastructure mechanics** (#576 error-envelope handlers, #577 asyncpg pool + JSONB codec — must not overlap each other), and **pure extractions** (#567, #574, #575, #579). Plus the API-convention pair (#218/#219), the packaging-fidelity cluster (#198/#582/#637), 1.6's deferrals, and the standing ops-rider quota. Substance gates the cut.
- **v1.8 — shipped 2026-09-17** — **the Judgement release** (row rewritten 2026-09-12 on the owner's ruling, recorded in `docs/plans/1-8-0-plan.md` §8; previously "the Automation + Learning release" with the Cycle Evaluation Scorecard and the Campaign mechanic co-headlining, billed 2026-08-07 in `docs/plans/post-1-5-roadmap-reconciliation.md`). **Dual-lane headlines: Scoped Code Revision** (Lane M — SIP-0107, accepted at design review 2026-09-13 on PR #1325; ruled 1.8's by the owner 2026-09-09: for an existing artifact the agent describes the smallest reliable revision and the framework realizes it under an explicit write grant, preserving every byte outside the accepted range and verifying exactly the tree it persists; subsumes #1213; #1444's `handle()` split is its first extraction; steps 1–6 ship in 1.8.0 and the default flip is **1.8.1's by design**, landed on the N the 1.8.0 set measures) **+ the Cycle Evaluation Scorecard's 1.8 slice** (Lane S — SIP-0108, accepted at design review 2026-09-13: `CycleAssessment` as a projection over the `CycleOutcome` seam, **one** failure-attribution registry of evidence classes over the vocabularies the code already has, a benchmark registry over the stored counted rolls, and a system-level comparison — the squad against one generalist agent on the same deterministic substrate, cost measured — with one pre-registered window, **re-placed to v1.8.1 by the owner's ruling 2026-09-14** (plan rev 7: the generalist arm changes role routing and the correction path, which deploy B freezes); the console page is SIP-0069's, later). **Rails:** the one cycle-lineage seam (extracted from inert detection; Campaign's objective envelope replaces its implementation in 2.0) and the pre-memory rejection baseline (B1) emitted — thirteen records in the vault, none since 2026-08-23; a zero that says the original Phase-1 proving workload is dormant, not that memory has no value. **Moved off this row by the owner's ruling:** Campaign Orchestration → **v2.0's headline**; Cross-Cycle Memory → **v2.2**, its inert integration rail (the recall port, a NoOp that answers empty, the call site) → **v2.1**, not here. The ordering rule that produced the move stands: grade definitions land before continuation policy — without `CycleAssessment` a continuation policy must invent a stopping rule out of raw checks, and a campaign whose stopping rule reduces to "the cycle completed" runs the false-green class unattended at scale. Gates cleared: SIP-0096 implemented (2026-08-06); the authored-mode baseline banked (1.6.0 4/6, 1.7.3–1.7.5 at 7–8 of 9).
- **v1.9 — shipped 2026-10-01** — stabilization (feature-free by rule): **the close of the 1.x line.** The executor's completion boundary extracted under the 1.7.5 map's rules — `execute_cycle`, `execute_run`, `_reject_invalid_plan_before_workload_gate` (#1507; the seam Campaign lands through in 2.0) — plus the debts the 1.8 plan re-placed by name: #567 (the fenced parser, after Scoped Code Revision settles what a repair emits), #353 (the manifest hash stamped at build), #1031 (the manifest-authoring primer). **2.0's entry condition, and this line's exit criterion:** one named, extracted cycle-completion boundary through which Campaign observes terminal state and requests continuation — Campaign does not begin by decomposing the executor. Substance gates the cut; the 1.9 plan names the rest.
- **v2.0** — **Campaign Orchestration as the headline: the inner of two loops** (row rewritten 2026-09-28 on the owner's direction, recorded in `docs/plans/post-1-8-2-roadmap-reconciliation.md`; rewritten before that on 2026-09-12: "solidify the 1.x codeline to make campaigns the 2.0 headline"; originally "compound on the shipped 1.8 scorecard" with Capability-Backed Agents, Campaign capability-augmentation and Self-Improvement + Test Bay as the pillars). **The inner loop:** a campaign of about ten hours in which the squad evolves an app — group_run first — across successive cycles: a cycle starts from the previous accepted app plus a change request (#1705), `strat` proposes the next increment within the objective's allowed scope (#1706), acceptance accumulates across increments (#1707), unattended cycles follow a gate policy (#1708), a fixed calibration cycle opens every campaign as the yardstick across framework changes (#1709), a durable evidence package and morning digest close it (#1710), and a repair or retry cycle is briefed on the one before (#1692). Its mechanics are the objective envelope + continuation policy (`sips/accepted/SIP-0109-Campaign-Orchestration.md`, **accepted as SIP-0109 on 2026-10-01**, with the 2.0 plan `docs/plans/2-0-0-plan.md` adopted the same day; its revision 6 carries these), consuming 1.8's shipped `CycleAssessment` as its stopping signal — never raw checks — and landing through the completion boundary 1.9 extracts; #316 (the request-profile taxonomy) moves with it; the 1.8 lineage seam is the stable contract whose derivation its objective envelope enriches — no second lineage concept, no consumer migration. **The outer loop is a process, not a framework feature:** frontier models — today the owner with Claude Code sessions, Nostromo's cloud roles as the crew commissions — evolve the framework from how campaigns perform, with a fast verification lane between campaigns and full pre-registered sets kept for cuts and claims (#1711). **Out of 2.0 by that direction:** the squad recommending its own framework improvements (the Self-Improvement SIP's framework targets) — a goal that stands, unscheduled; Test Bay stays, as the outer loop's instrument. **Behind it, sequenced by the 2.0 plan rather than by this row:** Capability-Backed Agents (what an agent *is*). **v2.2 — Cross-Cycle Memory** (`sips/accepted/SIP-0110-Cross-Cycle-Memory.md`; Phase 1 and then Phase 2, the scoped-memory substrate Capability-Backed Agents consumes; its inert integration rail — the recall port, a NoOp that answers empty, the call site through `plan_rejection_context` — ships in **v2.1**, which also re-reads Phase 1's proving workload against the recurrence evidence of that day).

Each even-minor consumer sits strictly behind the release that earns its trust: author over honest evidence (1.6 behind 1.4); grade over the authored baseline (1.8 behind 1.6); run on its own over trustworthy grades (2.0 behind 1.8 — the boundary between the major versions, ruled 2026-09-12). Odd minors (1.5, 1.7, 1.9) are the stabilization tails between — and they are not junk drawers: 1.5 shipped a named claim, and 1.7 has one (above). The ladder in one line: **1.6 teaches the squad to design, 1.7 makes the seams hold, 1.8 teaches it to judge — and only then, at 2.0, to run on its own.**

## Release Timeline

### v2.10.0 (2026-12-08) — Current — a squad's tools for gameplay changes, with the certification claim not met

**v2.10.0, a feature release** (`docs/plans/2-10-0-plan.md`, adopted 2026-11-29; the cut record is
`docs/plans/verification-sets/2-10-0-cut-record.md`):
- **the claim is not met.** No supervised Campaign made three consecutive improvements to the game. The counted
  Campaign accepted none of one attempted: no item of its goal set could be proved by a scripted play, which the lanes
  hadn't checked. A second attempt stopped at rehearsal: a change adding a new interaction was built with a different
  fault in each of three rounds, and the repair path found none of them (`2-10-0-certification-record.md`). The owner
  cut the line with that on the record, and the certification is a separate run after the cut;
- **all twelve headline items shipped:** a move to a named place or state with its arrival read (SIP-0117 R5.40),
  readings compared across steps (R5.41), a map of the place for the proposer (R5.39), screenshots tied to their play
  (R5.43), a headless harness for the framework's client modules (SIP-0118), declared coverage gaps and mechanical
  checks at the proposal seam (SIP-0109 §24ek), a compile check before any play (SIP-0118 R5.13), a lesson replay an
  API client can run (#3205) and the supplied lesson's correction (SIP-0110 §5as);
- **Phase 0 measured and kept the stack:** TensorFold 1.3.7 and Flash Next were each compared with the 27B on
  TensorFold 0.6.6, neither was eligible on its frozen recipe, and the owner kept the current stack (SIP-0111 §9z).
  The production recipe at two streams was qualified first;
- **a Project pins the place it plays on,** and a worker counts only for the place it holds (R5.49);
- **what the certification attempts fixed:** a walk that stops short is asked again (R5.50), a play re-run carries its
  place (R5.51), and the failure analysis is shown a failed play's outcome and script errors (R5.52);
- **what it isn't:** evidence that a squad can deliver a gameplay increment under supervision. That is still to be
  shown.

### v2.9.1 (2026-11-29) — what the 2.9 certification window met, fixed small

**v2.9.1, the 2.9 line's first patch** (`docs/plans/2-9-1-plan.md`, adopted 2026-11-28; the cut record is
`docs/plans/verification-sets/2-9-1-cut-record.md`):
- **a setup-failure correction that fixes its error is kept** (#3312, SIP-0117 R5.38): the 2.9 window's case 1, where a
  repaired compile error was thrown away because a newly executed assertion then failed;
- **a scenario's `move_to` can arrive** (#3298): the harness now reads a player's character as its property;
- **the Studio worker logs each front reading** (#3303), and **a play's `environment` names the console reader** (#3313),
  so the worker moves between cycles, never during one;
- **#3309 moved to 2.10.** The qualification run of the three worker changes together on main waits for the Mac's unlock.

### v2.9.0 (2026-11-28) — evidence a supervised Roblox Campaign can trust, a safe unattended worker, faster plays

**v2.9.0, stabilization, feature-free by rule** (`docs/plans/2-9-0-plan.md`, adopted 2026-11-26; the cut record is
`docs/plans/verification-sets/2-9-0-cut-record.md`):
- **the certification window passed** on the final deploy with nobody at the Mac (2026-11-28): cases 1, 2 and 5–13 pass
  (7 a diagnostic), and 14's shakeout pair stands. Cases 3 and 3b weren't run, by the owner's ruling; 4 is shown by tests,
  and 4b passed on its stand-in. It took three rehearsals, each one's finding fixed;
- **a candidate's own setup failure is named and repaired in the run** (#3200, SIP-0117 R5.32, with #3306 naming a
  script that doesn't compile). One seam finding is placed after the tag (#3312);
- **an abort governs its remote operations** (#3236, R5.30, R5.34, R5.35), and **every view of a cycle reads one
  ending** (#3224, #3244): 63 of 63 Roblox cycles agree;
- **a dedicated worker brings Studio forward only when nobody's input is at risk** (#3193, R5.33, R5.37);
- **plays are 22.52% faster** on the matched set (#3250, R5.36; interval 21.97–22.83%);
- **a bounded `qa.test`** (#3182), **a skill's declared stop outranks the task** (#3240), and the FastAPI 0.165, aio-pika
  10.2 and ruff 0.17 moves (#3101);
- **what it isn't:** the game didn't improve. Every certified increment is a HUD text-and-visibility change; gameplay is
  2.10's.

### v2.8.1 (2026-11-20) — what the 2.8 windows met, fixed

**v2.8.1, the 2.8 line's first patch** (`docs/plans/2-8-1-plan.md`, adopted 2026-11-18; the cut record is
`docs/plans/verification-sets/2-8-1-cut-record.md`):
- **the scenario-writing skill carries the gate's rules** (#3199, SIP-0118 R5.8): six rules with worked examples and
  a self-review. Its third text held the replay's predictions, and the MacBook lane's 32 plays and 16 headless runs
  on the counted run's trees and their broken builds matched every frozen prediction;
- **the runtime no longer stalls a worker after a gate** (#3218): the vault's index is kept in memory, with its file
  IO off the event loop. In the closing window, no worker request took over 2 s across 32 gate entries;
- **the Campaign-level repair of a blocked candidate, proved on a played product** (§10 row 8): D1–D4 hold;
- **Studio's release channel is part of the worker's proof** (#3206, SIP-0117 R5.29), **a cycle's recorded ending
  decides its status** (#3201), **an answered escalation reads answered** (#3174), and **a Luau product's suite
  author is sent its own runner's rules** (#3147, SIP-0112 H.37);
- **the existing stacks are unchanged:** one shakeout pair, both accepted.

### v2.8.0 (2026-11-18) — a squad builds and plays an existing Roblox game

**v2.8.0, a feature release** (`docs/plans/2-8-0-plan.md`, adopted 2026-11-11; the cut record is
`docs/plans/verification-sets/2-8-0-cut-record.md`, the demonstration's record `2-8-0-demonstration-record.md`):
- **the headline holds:** a squad on the Spark took two consecutive increments of Tower Ascension, a private copy of
  an existing Roblox game, from design to accepted source, each proved in a real play session in Roblox Studio. It
  held on the counted run's first attempt (`cmp_7ec826c9ec22`): the lobby hint and the session clock (SIP-0118,
  #3043);
- **game development on the platform** (SIP-0117): remote execution on a worker that serves Studio, the Luau runner,
  Studio sync, read-back, reset and play, frozen play scenarios read through a closed vocabulary, Campaign delivery
  on revision-bound Studio evidence, and re-qualification when Studio changes;
- **agent skillsets** (SIP-0116, implemented): a squad's agents carry versioned skillsets, replay-tested on the
  models that run them, and a cycle keeps and loads the skills its work requires;
- **the correction route on a played product:** the repair diagnostic passed D1–D4 on its second attempt, after its
  first found the seeded fault cutting the wrong text (#3208, #3210);
- **the existing stacks are unchanged:** the shakeout pair took one round, both stacks accepted.

The evidence doesn't cover feel, visuals, multiplayer, parts built in Studio, effects outside the scenario
vocabulary, or the Campaign-level repair on a played product (the cut record's §5).

### v2.7.0 (2026-11-10) — the 2.6 line's debts closed

**v2.7.0, stabilization, feature-free by rule** (`docs/plans/2-7-0-plan.md`, adopted 2026-11-08; the cut record is
`docs/plans/verification-sets/2-7-0-cut-record.md`):
- **a verdict says what happened:** a first-emission pass on the head is refused to qa, not abandoned (D1); a page
  criterion loads its view through the framework's page loader (#2799); a change request can't reuse an earlier
  increment's page anchor (#2783); a suite handed to the product's runner is banked handed off (#2949);
- **a run survives what happens to the box:** the vault's writes are crash-consistent (#2931), and a redelivered task
  is answered once, its stale reply dropped (#2932);
- **the overnight soak, a release gate:** a scripted squad answers every call from a recorded script (#2495); a
  scripted Campaign on `z_shelfnote` ran 10 h 52 min and 8 increments through a pause, a token expiry, an upstream push
  and a rebase. The restart and the session's maximum lifetime were read on a separate diagnostic, disclosed (#2892);
- **a product increment end to end:** accepted and promoted on `z_continuum`, with IR-5, IR-6 and IR-9 read (#2827);
- **the Project reads what merged** at the draft's integration check, with no timer (#2862).

The shakeout took one pair. #3020, a replay's stored failure reason, is placed in 2.7.1.

### v2.6.1 (2026-11-07) — what an operator meets first on 2.6.0, fixed small

**v2.6.1, the 2.6 line's first patch** (`docs/plans/2-6-1-plan.md`, placed by the owner after the 2.6.0 cut):
- **a rebuilt console plugin reaches the browser on a normal reload:** Continuum 1.0.3 versions each bundle's URL by
  its content, caches the current one for good and revalidates the rest (#2958, #2959, backspring-labs/continuum#4);
- **the selected model engine comes back after a reboot,** and a stopped or killed one stays down (#2932, ask 1);
- **a deploy runs the Caddyfile it pulled,** restarting Caddy when the file it reads differs (#2960);
- **Home's Create Cycle opens the Cycles create form** (#2909);
- **the qa briefs show a criterion test that asserts on what it made sure is there,** and a repair that keeps the
  suite's fixture (#2933's prompt work);
- **the console's Signal view no longer holds the runtime API for seconds** (#2921, added by the owner).

The owner moved two parts to 2.7: a hand-off to the product's runner reading as handed off (#2949), and D1, a
first-emission pass on the head refused to qa rather than abandoned at row 19 (#2933). The cut's run is one
uncounted `group_run` shakeout on the final deploy.

### v2.6.0 (2026-11-07) — a Project's goal set drives its Campaigns

**v2.6.0, a feature release led by SIP-0115.** A Project keeps a goal set: its goal, expected results and an ordered
backlog. On it:
- **a Campaign works the backlog one item at a time,** proposing the next eligible item of the revision it reads, and
  every increment reaches a named ending at a §10 row (SIP-0115 slices 1 and 2, SIP-0109 §24cy);
- **learning returns to the goal set:** candidates and assessments are recorded, a promotion makes a new revision, a
  running Campaign reads it uninterrupted, and a product's own reading reaches the next proposal (slice 3, §24dj, §24dk);
- **an operator reaches it through scoped principals,** with the goal set in each gate's evidence (slice 5, §24df);
- **a product runs on its own stack,** and a qa suite sees the code it calls (SIP-0112 H.26, #2952);
- **the console gains a goals panel and a read-only Campaigns view** (slice 4, #2834).

**What the cut rests on, and what it doesn't.** The owner narrowed the claim on 2026-11-07 to the machinery, read on
battle-trainer: `docs/plans/verification-sets/2-6-0-cut-record.md`. It doesn't claim tanks play better, a backlog
finished, or an unattended overnight run: the soak and the sealed play claim moved to 2.7, and improving the product
is an operator's work on this line. SIP-0115 stays accepted: its close needs three accepted items in one Campaign, read by an operator.

### v2.5.1 (2026-11-03) — the fixes a Campaign on a product needed to accept increments

**v2.5.1, the 2.5 line's first patch** (the 2.6 plan's §0, §0a and §1a, D11). It carries what the 2.6 plan's two
spikes found on `prj-shelfnote`, and the 2.5 cut's open defects on a Campaign's path:
- **a product's suite judged on its own runner** when the qa image fails it (#2818, #2838, #2845);
- **a revised proposal's repair or retry** binds its approved version (#2824);
- **the campaign supervisor answers a Campaign cycle's plan gate,** and a product's plan gate reads its approved change
  request (#2837, #2796);
- **an already-met criterion is kept as a preservation check,** and row 16's abandonment counts toward no limit (#2849);
- **a busy engine serving only declared models is a quiet box** (#2851);
- **an increment approval's notes reach its framing** (#2854);
- **a criterion file is placed beside its runner's tests,** never under a file name the product already holds (#2858,
  #2860);
- **a product's qa run is bounded:** the framework's own pytest configuration, and a runner's pattern under its roots
  (#2817);
- **tree-sitter pinned below 0.26,** whose trees for long JS/TS files were corrupt (#2814);
- **typed-check subjects resolved as their evaluators read them** (#2804), **the qa monolithic prompt counted as shown**
  (#2809), **a repair's call guarded against its window** (#2813);
- **the release records attach scans for held-out content** (#2830).

**One addition, on the owner's decision** (2026-11-03, "option 1"): the read-only product-file route the crew drafts
from (#2855). 2.5 is feature-free by rule; the tag is cut from the tree the spikes ran on, and this names it.

**Validated:** each fix's tests, failing on the code before it; the regression suite on every merge; and, on the
deploy `dep_9b2e46f055c7` (`ab996e9b`), all 247 loaded checks answering and #2814, #2817 and #2813 read in the live
containers. The spikes' fixes were read live by their Campaigns (`var/verification_sets/2-6-0-spike/readings.md`),
the overnight run accepting 10 of 10 in 5 h 21 min.

**Validated before the tag, on that deploy** (pre-registered; `var/verification_sets/2-5-1-validation/`):
- **An uncounted regression pair, accepted on both stacks:** FastAPI + React 21/21 with one correction round, Next.js
  21/21 with two. Its three anchored JSX/TSX repairs were accepted (#2814, #2813).
- **A 3-increment Campaign on `prj-shelfnote`:** it accepted 1 of 3 and ended `failure` by its unaccepted-increment
  limit.
  - Each rejection was a criterion test failing on the product's own runner, so #2817's bounded run and #2818's
    judgement were read live.
  - It found #2881, which predates 2.5.1.

**Not covered:** these were read only by their tests and the PR-time live probes:
- #2804 and #2809, which triggered in no run;
- the repair guard's refusal and truncation, and the criterion basename-clash refusal, which no run reached;
- a hostile product pytest configuration, which Shelfnote doesn't have.

**What it moves on:** #2798, #2765 and #2402 to a later patch; #2839 to 2.6's Track A; #2861–#2863 and #2881 for
2.6's placement.

**Upgrade from 2.5.0:** no migration and no configuration change. Rebuild the runtime API and the agents. The records
attach now requires `SQUADOPS_HELDOUT_SUITES`.

### v2.5.0 (2026-10-30) — a Campaign on a product SquadOps doesn't own, and the yardstick re-cut once

**v2.5.0, a stabilization release, feature-free by rule** (plan `docs/plans/2-5-0-plan.md`). It finishes what 2.4
shipped apart, and fixes what the 2.4 line found weak:
- **a Campaign on a repository-backed Project** (#2619; SIP-0112 H.4, SIP-0109 §24bv, SIP-0113 §10l): its start writes a
  calibration record; its accepted tree is a campaign branch in the managed clone; each increment is pinned at the
  branch's head, proposed from the product's own tree, accepted on the product's own runner in the sandbox, and
  rebased when upstream is reconciled; the supervisor pushes its review request; and Outcome Evaluation reads the
  product's captured commit, started from its own declaration;
- **the yardstick, re-cut once** (SIP-0113 §10x, §10y): the evaluator's `-6` fixes the browser driver's two misreads
  and clears its lock of advisories; its `-7` adds the finer quality reading, reporting only; held-out suite revision
  6 replaces the step values already public, and its re-read kept 2.4's always-pass sets, id for id;
- **the checks and the correction loop:** #2297's declared routes, #2664's `slot_subject_dropped`, #2521's spent
  rounds, #2553's `input_contract_failure`, and D12's note on every QA first call (#2253);
- **an increment's own identity** (#2578): `increment_id`, flow-run tags, and the ledger's cycles;
- **operations:** the legacy per-agent LanceDB store retired (#2184), the host exporters started and alerted on
  (#2433), a token refreshed after a host sleep (#2493), and TensorFold's served weights recorded (#2561).

**The claim is narrowed** (the owner, 2026-10-29: "Narrow the claim, go to cut"): a Campaign on a repository-backed
Project works through its record, proposal, binding, launch, reconciliation and evaluation. An accepted increment on a
product whose in-cycle tests need its own dependencies is not claimed (#2818). IR-5, IR-6's increment half and IR-9's
increment reading were not exercised.

**The cut's evidence** (`docs/plans/2-5-0-cut-preregistration.md`, registered in #2822 and #2825, read in its §15), on the final deploy `dep_eb111413d45d` (`f69ce0e2`) on the frozen TensorFold recipe:
- **the counted set:** 4 of 4 regression rolls accepted, two per stack, with memory disabled. Every criterion was verified (21, 21, 21, 18), every boot audit passed, and the rolls took 2, 2, 0 and 0 correction rounds;
- **P1, P2, P3, P5, Q2, Q6 and Q7 held:** every model call was the frozen recipe's, with no other caller's load in any window; all 247 tracked loaded checks answered in every roll; memory stayed inert (45 exposures, 45 envelopes byte-exact); D12's note reached every QA first call and nothing else; no plan asked the list's order (#2557);
- **Q1, the no-loss reading on suite revision 6, was falsified on one tree:** FastAPI + React roll 1 lost two always-pass scenarios. Its own manifest declared `GET /runs` as a wrapper object, and its join form is labelled differently. That is build variance the PRD leaves open, not a 2.5 change. The owner chose "Cut with it recorded", and a stack convention for a collection endpoint's shape is placed in 2.6 (#2826);
- **the shakeout** met its exit rule in round 1 of 3, and **the repeats** on the final deploy held IR-2, IR-3 (a)–(e), IR-4 as a leak test, IR-6's calibration half, IR-7, IR-8 and #2780's anchored page. The `z_continuum` repeat found #2824, placed beside #2818 in 2.5.x or 2.6;
- **beside the set:** IR-1 and IR-8's registry half passed.

**Not in this release:** #2818 and the product-path findings the demonstrations filed (#2799 among them), placed first
in 2.6 or a 2.5.x patch; #2824, beside it; #2826. Deferred to 2.6: suite revision 7 (#2723), the box lease (#2287),
the scripted squad (#2495), #1469, #2286's remainder, #2421's remainder, and the TensorFold 1.x upgrade (#2230, D5).
The judgement steps (#557, #949, #950), Test-First's greenfield gate (#1978) and SIP-0112's lifecycle completeness
(E.4.5) are features, so each waits for 2.6's plan.

**Upgrade from 2.4.0:**
- **no new `.env` setting;**
- **the runtime API applies migrations 1697–1699, 1808, 1980, 1990, 2000 and 2001 at startup,** each by name;
- **rebuild everything, together** (`rebuild_and_deploy.sh all`), not while a Campaign's increment framing is in
  flight (#2802). A deploy builds the evaluator's `…-eslint10.12-7` image when the tag is absent, and
  `verify_loaded.py` reads 247 tracked rows;
- **the eight `*_memory_data` volumes** are no longer declared, and stay on the box unmounted until someone removes
  them (#2735);
- **the frozen TensorFold recipe** (`infra/tensorfold/recipes/qwen27b-nvfp4.yaml`) is the one the cut ran on. The
  two-lane candidate is opt-in (#2742).

### v2.4.0 (2026-10-23) — the yardstick, and products SquadOps doesn't own

**v2.4.0, a feature release with one headline per lane** (plan `docs/plans/2-4-0-plan.md`):
- **Project Lifecycle Management** (SIP-0112, the MacBook lane, the headline): an existing product is registered,
  mirrored into a managed clone and given an inherited baseline of its own checks; a source-backed cycle changes it,
  verified by those checks, and the owner contributes the change through the product's own review process; a sync
  reads its upstream against the approved baseline; and a greenfield product is created at an owner-approved
  destination. Both demonstrations ran and were read on the Spark;
- **Outcome Evaluation's phase 1** (SIP-0113, the Spark lane, the yardstick, reporting only): a held-out scenario
  store only the owner approves, a runner outside every squad container, quality baselines in the evaluator's image, a
  browser runner for page scenarios, and each increment's contribution in the campaign's package. Its measurement
  window and its seeded and page-scenario readings were each pre-registered and read;
- **the proposal is shown its outcomes** (SIP-0113 §4.5, the owner's split of phase 2 on 2026-10-22): the pinned suite's
  goals, the quality measures and the accepted PRD sections, on the proposal task's own inputs. The outcome target is
  held;
- **memory's entry points** (SIP-0110 Appendix A): typed records, task instructions that reach only the tasks they
  name, project instructions pinned at admission, references bound per family, and chat on the same records;
- **QA's risk-first test instructions** (#1966's QA half), adopted on 2026-10-23 with a revert rule the cut read;
- **request profiles named by what the operator asks for** (SIP-0114), with every old name still resolving.

**The cut's evidence: PASS** (`docs/plans/2-4-0-cut-preregistration.md` §13), on `dep_d7ff50b9b39c` (`b3acbc82`):
- 4 of 4 regression rolls accepted on TensorFold, two per stack, with memory disabled: every criterion verified (22,
  17, 21, 19), every boot audit passing, and 0–2 correction rounds a roll;
- all 80 model calls were TensorFold's, all 179 tracked loaded checks answered in every roll, and all 45 captured
  envelopes reconstruct byte for byte;
- **#1966's no-loss checks held:** no always-pass held-out scenario was lost on either stack, and no roll had more than
  one QA repair whose retest passed;
- the shakeout campaign met its exit rule in its second round, with the tier deciding every plan gate and no step
  value or goal reaching a squad role.

**Beside the set, on the same deploy:** IR-1, IR-2 and IR-8's registry half passed
(`docs/plans/2-4-0-integration-record.md`, "At the cut"), and #2183's memory acceptance matrix passed, T1–T17, with T12
and T6's campaign half run there. Outcome Evaluation of an external Project (IR-4 to IR-7, and the evaluation halves of
IR-8 and IR-9) is not run, waiting on #2619 in 2.5.

**Not in this release:** a Campaign on a repository-backed Project (#2619, SIP-0112 H.4), in 2.5 with the declared start
at the cycle-end hook; the outcome target and quality gates (SIP-0113 §4.7), held; the finer seeded reading (#2637)
and two browser-driver fixes with suite revision 6 (#2659, #2706), in 2.5; #2297, #2664 and #2578's parts 2–4, placed
in 2.5 by the owner on 2026-10-23; SIP-0112's lifecycle completeness (E.4.5), in 2.6 with the SIP's close. Re-read at
the cut, as the plan ruled (D10): the judgement steps (#557, #949, #950) and Test-First's greenfield gate (#1978) are
features, so none goes to 2.5, a stabilization release; each waits for 2.6's plan.

**Upgrade from 2.3.1:**
- **`.env` must name three selectors:** `SQUADOPS__CYCLES__PROJECT_REGISTRY_PROVIDER`,
  `SQUADOPS__SANDBOX_CLIENT__PROVIDER` and `SQUADOPS_SANDBOX_SERVICE_PROVIDER` (`.env.example` carries each);
  `deploy_credentials.py ensure` generates `SQUADOPS_SUPERVISOR_PASSWORD`;
- **the runtime API applies migrations 1780–1970 at startup;** the move to the writable Project registry is
  `docs/ops/project_registry_cutover.md`;
- **rebuild everything.** A deploy builds the evaluator's and the sandbox environment's pinned images when their
  tags are absent.

### v2.3.1 (2026-10-17) — what a campaign's records and checks say is what happened

**v2.3.1, the 2.3 line's first patch** (plan `docs/plans/2-3-1-plan.md`). It fixes what the 2.3 cut found, and two
defects its own verification found, each ruled in by the owner:
- **a late answer on a closed campaign reaches the stored digest,** and records who gave it (#2305);
- **a correct handler for an added query parameter is not refused,** the smaller fix (#2378);
- **a failed cycle does not read `accepted`** (#2384, D2);
- **a check that ran and passed is not recorded as skipped** (#2381);
- **a Next.js suite that renders a page reaches its own assertions** (#2394, D4, from the pair's first round);
- **a detail page spelled apart from its API collection is read,** and a page no seed reaches is recorded as never
  read (#2398, D5, from the first shakeout);
- **the runtime API holds no AMQP connection of its own** (#2322).

**Validated** on `dep_d35eb75c759b` (7aecfa0b), with all 127 loaded checks answering:
- the third round of the uncounted regression pair. FastAPI + React was accepted, 21 of 21. Next.js was rejected,
  16 of 17, on #2395 (placed in 2.4), with its boot audit passing; the owner counted the round (D6);
- the second shakeout campaign, which closed `success` with both increments accepted on their first cycle.

**What it moves on:** #2395 (page tests the Next.js stack can't run), #2297 and #2378's proper fix, to 2.4.

**Upgrade from 2.3.0:** no migration and no configuration change. Rebuild the runtime API and the agents.

### v2.3.0 (2026-10-16) — TensorFold, and the structure moved under it

**v2.3.0, a stabilization release** (feature-free by rule; plan `docs/plans/2-3-0-plan.md`). It changed the engine
first, and then moved the structure on it:
- **TensorFold serves the squad** (SIP-0111). The owner adopted it at G4 on 2026-10-13: the same 27B model on
  TensorFold's frozen NVFP4 recipe took 0.45 of Ollama's median cycle time on FastAPI+React and 0.61 on Next.js.
  Ollama stays beside it, stopped, as the rollback, and every call carries a seed;
- **the structure moved, and didn't change:** the cycle orchestration left `adapters/cycles` for `squadops.execution`
  (#1992), the stacks became their own package (#1993), 389 deferred imports were hoisted (#2062), and the five largest
  units were split into named steps, each move checked against a recording of the unit taken before it (#1994);
- **hardening:** every error body is the standard envelope and every route declares its response (#1976); the comms
  path retries what is safe and bounds a task by its own attempts (#1977); the campaign's plan-review tier's timeout
  half was read live (#2279), and a repair or the next proposal is told why the increment's evaluation rejected it
  (#2318, found by the cut's shakeout);
- **output quality:** a declared list order and a declared error message are held to by derived probes, and a failing
  contract probe now enters correction (#2202, #2205, #2308);
- **monitoring:** the agents' and the runtime's metrics reach Prometheus, the host and GPU are scraped, and Grafana is
  provisioned from the repo (#2203, #2204, #2371).

**The cut's evidence: PASS, on the second counted set** (`docs/plans/2-3-0-cut-preregistration.md` §10):
- 4 of 4 regression rolls were accepted on TensorFold, two per stack: every criterion verified, every boot audit
  passing, and no correction round;
- all 66 model calls were TensorFold's, and all 115 tracked loaded checks answered in every roll;
- the shakeout campaign was clean in its third round.

The first set failed on its fourth roll, on #2379: a kept repair's file lost its writer at storage, latent since 1.9.0.
#2380 fixed it, and the set restarted on a new deploy after a shakeout.

**Not in this release:** the request-profile taxonomy (#316) and Outcome Evaluation's instruments moved to 2.4 by the
owner on 2026-10-15, each needing its SIP accepted first; the second TensorFold candidate (#2230) is in 2.4.

**Upgrade from 2.2.1:**
- **`.env` must name `SQUADOPS__LLM__URL`;** `.env.example` carries the host-Ollama value. A deploy without it fails at
  `docker compose`, naming the key.
- **On the Spark, install the memory watchdog once,** with sudo:
  `./scripts/dev/ops/install_host_unit.sh squadops-memory-watchdog`.
- **No database migration.**

### v2.2.1 (2026-10-11) — a failed proposal and an abort end with a record

**v2.2.1, the 2.2 line's first patch** (plan `docs/plans/2-2-1-plan.md`). It fixes the three defects the 2.2 cut's tier
diagnostic found, and a security fix the owner added:
- **a refused proposal fails its run** instead of entering the build correction loop (#2212);
- **a proposal run completes only with its change request,** and a gate that raises ends the cycle through the
  completion boundary, recorded (#2213);
- **an abort cancels a cycle waiting between workloads** (#2214);
- **the deploy's `.env` is owner-only** (GHSA-wrfh-h7jx-w578, #2233).

**Validated lean, by the owner's ruling:**
- wiring tests, each failing without its fix;
- a runtime-only rebuild (`dba4f0c2`, `dep_b0c134405d55`) with every loaded check answering;
- one diagnostic campaign whose rails refuse every proposal. It closed itself at its cycle cap with no correction loop
  and no unretrieved exception.

**What it moves on:**
- **The tier's timeout half,** read live, moves to 2.3 by the owner's ruling. It had been placed here with the 2.2.0
  entry.
- **#2231,** the diagnostic's one finding, is placed in 2.3.

**Upgrade from 2.2.0:**
- **Migration 1696** is applied at the runtime's next start.
- **The next `deploy_credentials.py ensure`,** which every deploy runs, makes `.env` owner-only. Or run `chmod 600 .env`
  now.

### v2.2.0 (2026-10-11) — Cross-Cycle Memory, Phase 1

**v2.2.0, a feature release** (plan `docs/plans/2-2-0-plan.md`). Its headline is Cross-Cycle Memory's Phase 1
(SIP-0110), with the cycle as memory's unit:
- **every eligible cycle is observed:** rejected plans, failed correction rounds and returned proposals, with a
  failure-shape sorter and a repeat report;
- **a reviewed lesson can be supplied** at plan writing, build authoring, repair and proposal writing. It is pinned
  per cycle or per campaign, and is inert until the owner approves it;
- **every authoring seam's input is captured,** and replays byte for byte. The authoring replay compares arms that
  differ only by the lesson.

**The window's finding: no demonstrated useful benefit** (SIP-0110 §5h). The one lesson, on proposal writing, improved
1 of 5 cases and worsened none. The owner disabled it at the cut and kept the mechanism. No lesson is approved in
2.2.0.

**Beside it, #1708's plan-review tier** (SIP-0109 §24bj–§24bm). A campaign that declares `plan_gate: tier` has its plan
gates approved when the plan asks nothing, stays inside scope and was framed once. Anything else escalates to a
bounded queue.

**Validated on the window's deploy** (`ed540e1b`):
- a 4-of-4 counted set on both stacks with memory disabled, every exposure `memory_disabled` and every envelope
  reconstructing;
- a shakeout campaign clean in one round, with the tier deciding all 3 plan gates.

Records: `docs/plans/2-2-0-cut-preregistration.md` §10. The tier diagnostic's three defects are placed in 2.2.1 (#2212,
#2213, #2214), and with them the live reading of the tier's timeout half.

**Upgrade from 2.1.0:**
- **Migrations:** the runtime applies ten new migrations (1700–1770) at startup: the authoring envelopes, memory's
  tables and the escalation queue.
- **The realm admin's password:** the next deploy adopts the password `squadops-admin` already signs in with as the
  deploy's own (#2079). Nothing changes until a rotation (`docs/ops/credential_rotation.md`), and until then the
  doctor names it as a committed value.
- **New volumes:** nat, eve and han each get a volume of their own for their memory store (#2172). What they held
  before was lost whenever the container was recreated.

### v2.1.0 (2026-10-07) — hardening after Campaign

**v2.1.0, the 2.x line's first stabilization release** (feature-free by rule; plan `docs/plans/2-1-0-plan.md`). It closes the
debt 2.0 deferred:
- the 2.0 set's findings (#1884's rule for qa authors, the proposer's conventions and rails);
- the optimization crew's enablers (#1940, #1956, #1959, #1960);
- the structure audit's defects and ground-clearing (#1982–#1991), with one refactor per rebuild: the package roots
  (#1985), the priority reserve (#414);
- recovery that holds on its own terms (#1934, #2007, #2042, #1824's infrastructure retry, #2094, #2101);
- per-deploy credentials (#2006), and the console acting as its caller (#2068);
- the evidence records: failed checks' reasons (#2028, #2086), and reporting-only lint findings (#1937).

**Validated on the final deploy** (`fcc7ce04`): a 4-of-4 counted set on both stacks, a shakeout campaign clean in one
round, and the recovery diagnostics, all PASS (`docs/plans/2-1-0-preregistration.md` §10). Cross-Cycle Memory is
accepted as SIP-0110, with 2.2's plan.

**Upgrade from 2.0.1:** the next deploy adopts each credential the deploy already runs with, because `ensure` runs
before compose on every deploy (#2006). Nothing changes until a rotation (`docs/ops/credential_rotation.md`).

### v2.0.1 (2026-10-04) — a security patch

**v2.0.1**, the 2.0 line's first patch: **an artifact is written inside its own directory, whatever
filename or id it carries** (advisory GHSA-3rw2-35gr-mvh3, #2003).
- **The defect:** the ingest route wrote a client-supplied filename into the vault unvalidated.
- **The fix:** one rule (relative, no `..`, not blank, no NUL), enforced by the route (`422`) and by
  the vault for every caller.
- **Also:** the release capture rebuilds a campaign increment from its accepted tree (#2000), and
  SIP-0107 is promoted to implemented (#2002).

**Upgrade from 2.0.0.**

### v2.0.0 (2026-10-04) — Campaign

**v2.0.0 — Campaign** (SIP-0109), the 2.x line's headline: the inner of two loops. A campaign opens
with a calibration cycle, then evolves that app increment by increment:
- the strategy role proposes a typed change request;
- a supervisor rules it at one gate;
- the increment is framed and built from the accepted tree, then evaluated;
- an accepted increment is promoted with its criteria frozen, and every later increment must pass them.

Repair and retry cycles are briefed on the cycle before. A restart takes up the cycle it died inside.
A durable evidence package and a morning digest close the campaign.

**Measured on rebuild 22 (`b09883c9`): PASS.** Two pre-registered campaigns each ran a calibration and
three accepted increments, with every earlier frozen criterion passing on each. Both packages were
complete at close, there was no owner action, and every safety guarantee held:
- no build without a bound approving ruling;
- no stale or lost ruling;
- one cycle per launch;
- every promotion whole;
- no launch beside a crew model.

**Predictions:** P1, P2, P3, P6 and P7 held; P4, P5 and P8 were not exercised. **P9 is falsified:**
two criterion files frozen at promotion add rules no approved request stated. The reference scenario
read the same before and after the campaigns.

**Not landed, stated:**
- **#1884** (P9's finding) and the set's other findings (#1961, #1962, #1995) are **2.1.0**;
- **#1708's auto tier and escalation queue** are **2.2.0**;
- **#1710's squad first pass** waits on the owner's question of who writes it.

SIP-0104 is promoted at this cut. SIP-0109 stays accepted, with its 2.1 parts placed (§24at).

Record: `docs/plans/2-0-0-preregistration.md` §10.

### v1.9.0 (2026-10-01) — the completion-boundary release

**v1.9.0 — the completion-boundary release**, the close of the 1.x line. The executor's run spine
is extracted behind one named completion boundary, `CycleCompletion`, which every way a cycle ends
reaches. It is 2.0's entry condition: Campaign observes terminal state and requests continuation
there, not inside the executor (#1507: #1748, #1749, #1750). A repair's round ids are unique within
its run (#1697), and each deploy records what it put in service, with every cycle referencing it
(#1720).

**Behaviour held equal, measured on the 1.9 deploy (`1abe3666`):**
- the diagnostics read as on 1.8.2, and the `unattended-chain` read YES on every row;
- round identity held: no repair id repeated across the set;
- L1 held on all six counted rolls;
- **functional yield four of six** against the registered six (React 2 of 4, Next.js 2 of 2).
  It is recorded as unmet by its letter, and the owner ruled the cut on it (pre-registration
  §11e). Both rejections had one root cause: a React view threw under jsdom, and nothing read the
  error vitest printed. The evidence fix is in this release (#1784), and the prevention is 2.0's
  (#1785).

After the set, a repair that makes progress is kept (#1522), and the dev-lane fault reaches its seam
on both stacks (#1774). Both changes ran on a post-set deploy (`8a058dc3`) across two diagnostics and
one counted roll, all accepted. #1522 and #1784 were silent there: their cases did not occur.

**Not landed, stated:**
- **SIP-0107's flip:** N was read a fourth time as texture. On the set both dev cells are zero;
  after it, both are supplied (§46r). Step 7 is a 2.0 decision.
- **To 2.0:** #414, #1785, #567, #1031, #1469, and #1039's remainder.

Record: `docs/plans/1-9-0-preregistration.md` §10–§13 (cut record in §13).

### v1.8.2 (2026-09-29) — the unattended release

**v1.8.2 — the unattended release**: a cycle you can leave running. On deploy A′ (`8e2c2e87`), the
`unattended-chain` diagnostic ran four React cycles back to back, with an injected cancel, a killed
agent and a hung handler, and read **YES on every row**:
- every run terminal within its bound;
- the cancel ended its wait in 6 s (#1699; deploy A held it 30 minutes and was voided);
- the crash contained and the hang ended as typed facts;
- a quiet box before each launch.

**All six counted rolls were accepted, with L1 held,** and **no 1.8.3 opens** (plan §3.10).

The seams:
- a cancel reaches the agent holding the task (#1683);
- the per-task wait is declared on both sides (#1675, #1678);
- a native parse fault is contained in a worker (#1679);
- a budget-exhausting call is asked again with the fact (#1681).

Capability: the self-evaluation compile loop (SIP-0086 §12a changes 1–3) and the contested result
(SIP-0096 §17a, #1581). Evidence infrastructure: records in one home, worktree hygiene, records
attached to the Release, a secret scan over every change.

**Not landed, stated:**
- **SIP-0107's flip:** N unmet a third time, with dev × Next.js empty (§46q); step 7 is a 2.0
  decision.
- **To 1.9:** item 12 (the convergence replay), #1039 and the ops rider.

Record: `docs/plans/1-8-2-deploy-a-preregistration.md` §10 (cut record included).

### v1.8.1 (2026-09-24) — the comparison release

**v1.8.1 — the comparison release**: SIP-0108 (d), the squad against **Solo** (one generalist
process, "Han", serving every role on the same deterministic substrate), measured as six
interleaved pairs on frozen deploy B″ (`3faab510`). **Squad / Solo / ties 0 / 0 / 6**, criterion
**neither**, closed complete, all 12 rolls accepted-functional, and cost within about 2% (76,490
against 75,070 completion tokens per roll). Stated as built: with the task plan held equal, the
arms differ in the identity fragment and the correction protocol, and neither changed the outcome
on this PRD, model and deploy. The organized pipeline against an agent without it is Free-Solo's
question (§10j). **SIP-0108 implemented**; **Solo stays as a declared mode** (§10o), the first
topology variant for the placement experiments.

Building Solo fixed role assignment for every squad:
- a declared role → agent map replaces a silent fallback that dispatched to queues nothing
  consumed (#1611)
- a process serves its declared roles (#1615)
- correction steps are declared by the request profile (#1614)
- the identity layer reads the process's role; every container used to default to "lead" (#1641)

The line also shipped the comparison apparatus (the arm axis #1620, the paired window runner
#1638, the assessment reader #1613 and #1618) and fixed a redelivered task running twice (#1626)
and a contentless round ending a chain as `plan_defect` (#1658).

**Not landed, stated:** SIP-0107's flip, since deploy A's N read 4 of 6 with qa × Next.js empty
for the second line; step 7 open, 1.8.2's decision 1. The ops rider is re-placed to 1.8.2.
Records: `docs/plans/1-8-1-verification-set-preregistration.md` §10 and
`docs/plans/1-8-1-window-preregistration.md` §10 (cut record §10f).

### v1.8.0 (2026-09-17) — the Judgement release

**v1.8.0 — the Judgement release**: **Scoped Code Revision** (SIP-0107, steps 1–6 — a repair of
an existing artifact is a transaction with an identity, realized by exact anchored edit or by
entity under a write grant, verified as the tree it persists; the default flip, step 7, is
1.8.1's by design) and **the Cycle Evaluation Scorecard's 1.8 slice** (SIP-0108 (a)–(c) — the
per-run summary row, one failure-attribution registry, the pure four-dimension assessment, and 79
historical rolls re-graded; the comparison window with its Solo and Free-Solo arms and the
placement thesis are 1.8.1's, §10g–§10j). Evidence: a pre-registered two-arm set on frozen deploy
`969cd44e`, zero drift under `src/` and `adapters/` to the tag — eight diagnostics reaching their
seams, **FastAPI+React 6 of 6, Next.js+TS 2 of 3, functional 8 of 9**, L1 held on every counted
roll. Stated at the cut: SIP-0107 §39.8's N read **5 of 6** with the qa × Next.js cell empty, and
the owner ruled the line closes with the gap named. The deploy-E set that preceded it found seven
latent seams in one night and fixed six before the measurement (#1586–#1589, #1594, #1596). Plan:
`docs/plans/1-8-0-plan.md` (rev 11). Record: `docs/plans/1-8-0-verification-set-preregistration.md` §10.

### v1.7.5 (2026-09-12) — the three closures

**v1.7.5 — the three closures**, the fifth patch line of 1.7 and the close of the line: the runtime API composed from a config value rather than at import (#286), every comms and filesystem binding entering through its factory with its selector required (#301), CI importing what each composition root *composes at startup* under the lock its image installs (#637), seventeen LLM call sites collapsed to one recording seam (#929, #1206), and the accepted-patch path, outcome router, correction protocol and repair half extracted from the executor into `PatchAcceptance` and `CorrectionRepair` with every golden byte-identical (#1152). Evidence: a pre-registered two-arm set on frozen deploy `8fd30eb8`, **zero drift under `src/` or `adapters/` to the tag**, one image set across all nine rolls — **FastAPI+React 4 of 6, Next.js+TS 3 of 3, functional 7 of 9**, 159/161 criteria, boot audit PASS 9/9, P0 9/9, zero framing re-rolls, and the bar held at **zero contentless emissions across 167**. The shakeout loop exited at round 1 where deploy A took four. Stated at the cut: the experimental gate was **not met as written** — four of five diagnostics reached their seam, `contentless-builder` did not because #1372's aimed retry recovers the builder before correction, the owner ruled the line closes anyway (plan §3.9a), and **F1 (#1374) is therefore unexercised on any deploy carrying #1372**. Record: `docs/plans/1-7-5-verification-set-record.md`.

### v1.7.4 (2026-09-09) — the recovery half

**The fourth patch line of 1.7: the recovery path, and the request that feeds it.** Ten pack rows
land on the loop that runs after something fails — the retired handoff leaves the framework and,
in #1430, the request as well, finishing SIP-0098 §6.7 seven references at a time; framework rows
are owed by contract not by task (#1374); the builder retries a contentless emission with its fact
(#1372); a rewind is not a repair (#994); the locus classifier answers by task-type property
(#1054); an accepted repair is not disputed by the classifier before it (#936/#933); and a
capability with two output shapes declares one reasoning level per shape (#1285).

Evidence: a pre-registered two-set run on frozen deploy `dfe9a6f2`, zero image drift across nine
rolls — **FastAPI+React 4 of 6, Next.js+TS 3 of 3, Functional App Yield 7 of 9 with zero human
interventions**. The bar was amended *before* the set opened: L1 blocks on an unrecovered
contentless emission and tracks the rest, and the one roll that breached it (7 of 35) recovered
through five correction rounds to accepted and functional. Named at the cut rather than implied:
the diagnostics were **not** re-run on the pinned deploy, so L2/L4/L7/L8 and A1 rest on earlier
deploys — R1 and D1, the invariants the pack touched, have live pinned-deploy readings. Record:
`docs/plans/1-7-4-verification-set-record.md`.

### v1.7.3 (2026-09-07) — Boundaries

**The third patch line of 1.7, and the one that staffs the list.** Sixteen boundary items every 1.7
plan had scheduled and no line had taken: the identifier renamed for what it is (#922, #559 —
strings at the boundary, constants at the core, properties over identity, tables over chains),
one status vocabulary inward of the Prefect adapter (#377, #381), the dead executor gone (#1241),
the hexagonal boundary guarded for every package with declared composition roots (#154), the
runtime-api URL surface owned by one standard and enforced by one test (#218, #219), the heartbeat
verdict computed rather than stored (#305), the comms agent named (#225), the qa fill's evidence
persisted (#999), the qa author handed root tables only (#1087/#1112) — plus three added under
the line's delegation because each was a known way for a counted roll to fail on the harness
rather than the squad: the router restore re-homes the paths it strips (#1351), the kind gate
reads `typeof` by its value (#1359), and a contentless builder attempt's accepted patch gets its
spine row (#1364).

**Validated by the 1.7.2 set re-registered with no new pack** (`docs/plans/1-7-3-verification-set-record.md`):
frozen deploy `933aed95`, HEAD `dcf69d3e`, zero code drift to the tag. FastAPI+React **5 of 6**
functional, Next.js+TS **3 of 3**; the line's bar held — 0 contentless qa first attempts
across 163 emissions. **Nothing the set found traces to the list.** Seven harness and
instrument defects were found and fixed on the line (#1347, #1350, #1352, #1351, #1359, #1364,
#1362's readout), two of which the previous line had misread; one counted roll was void on #1364
before the set restarted, by the 1.7.2 precedent. Every diagnostic seam was reached on the pinned
deploy's predecessor — L7 on a pytest suite for the first time. Next: 1.7.4, Loop Honesty's
second half (#1312 with #1254 leading; the builder's short first emission on two of six counted
React rolls is its evidence), then 1.7.5 closes the 1.7 line with Composition Root.

### v1.7.2 (2026-09-06) — Loop Honesty

**The second patch line of 1.7.** The pack is the recovery path: what the loop does *after* a
failure, and whether its own record of that is true. The line opens with **#1268** — on the 1.7.0
tree the qa role's first attempt had become a sentence of intent and nothing else, and that one
shape was reaching four pre-existing recovery seams for the first time. Fixing it exposes them:
a passing qa task hands its evidence to the ledger (#1271), the retest is keyed on what the patch
contains (#1269), a prose-only repair is refunded and the termination names which absence
(#1273), the failing cases reach the model on the re-dispatch and at all (#1260, #1289), the
repairer reads the traceback (#788), the fence example names the task's own file (#1272), and the
own-frame detector becomes a per-runner declaration because the vitest side had none (#1270) —
which only bites once the fullstack merge stops discarding every `suite_defect` (#1305). Two
defects were found by the set itself: an accepted patch that superseded nothing because the
ledger's identity had gained a criterion the patch row never carried (#1318, which voided a
counted roll), and a rejects-blank probe that was unwinnable on stack 1 whenever a manifest
declared 400 (#1321). The instrument gains fault injection (#1251), so a recovery-path prediction
can be exercised rather than waited for.

**The evidence** (`docs/plans/1-7-2-verification-set-record.md`): a pre-registered two-set run on
frozen deploy `d95af712`, HEAD pinned at `b5e8fe12`, **zero code drift between the deploy and the
tag** — **FastAPI+React 5 of 6** and **Next.js+TS 3 of 3**, the delivered app passing the boot
audit on eight of nine rolls. **The line's bar was L1 and it held: 0 contentless qa first attempts
across 172 emissions**, against three of five React rolls and both Next.js rolls on 1.7.1.

**Stated at the cut, not implied.** **Five of the eight predictions never fired** — no
absent-suite repair, no re-dispatched suite, no app runtime error, no qa-owned failure and no
path-prefix emission arose in nine rolls, so L2, L5, L6, L7 and L8 are held only by injected
diagnostics. The shakeout loop is reported as two numbers: **five rounds against a budget of
three, and zero attributable to the pack** — twelve instrument defects, none in the items being
measured, because three releases' worth of diagnostic machinery had never been run end to end.
The one rejection is an application defect (join and leave returned a response missing the Run
body), not a seam. Open at the cut and named rather than carried silently: a builder's
unrequested source file is admitted because the failed-emission storage route performs no write
authorization, and the repair that fixes it is dropped (#1323); the boot audit discards the
response it judged (#1324); `qa_handoff.md` remains required, multiply-verified and read by
nothing (#1312); nine unit-test directories sit outside the regression gate (#1316). Next: 1.7.3
— the Boundaries list as the line's subject.

### v1.7.1 (2026-09-03) — Stack Seams

**The first patch line of 1.7, above the Reasoning line.** The pack is the seam between what a check declares and where it can run: typed checks execute in the producing role's agent container at emission and at repair (rule B, #1229), each image provisioning its toolchain as data (#1239); `undefined_names` reads `.ts`/`.tsx`/`.js`/`.jsx` through `tsc` (#939); the free-authored-assertion class the 1.6.6 record named gets its gates — assertion kinds (#1153), DOM anchors (#668), additive-suite containment (#1022) — and the qa repair is scoped to the failing cases (#1123); a qa-owned own-frame defect routes to the qa role (#1130); the emitted container's packaging is read, reporting-only (#598); stack #1 moves behind the stack seam and SIP-0105 harvests its rationale (#1131, #1149). Six shakeout deploys found and fixed five seam defects latent in the pack's own PRs (#1250, #1252, #1255, #1256, #1259, #1261, #1264), which is why the test standard now demands a wiring test and the cut record counts the deploys.

**The evidence** (`docs/plans/1-7-1-verification-set-record.md`): a pre-registered two-set run on frozen deploy `f85de47a`, HEAD pinned at `8b58061c`, **zero code drift between the deploy and the tag** — **FastAPI+React 3 of 5** (rolls 1, 3, 4 accepted; the sixth withheld by the early-stop rule when R2 falsified on roll 4) and **Next.js+TS 0 of 2**; the delivered app passed the boot audit on **all seven** rolls. Rule B ran on every one of the eleven repairs; the kind gate refused three contradicting repairs; additive containment rejected a suite that invoked nothing; no undefined name reached execution.

**Stated at the cut, not implied.** R2 is falsified on the JavaScript own-frame shape — #1130's detector is pytest-shaped (#1270). The Next.js arm validated the gates, not delivery: **the qa role's first-attempt emission became a sentence of intent and nothing else** — nine of eleven attempts there, five on React — a shape first seen on the 1.7.0 tree on 2026-08-31 and absent from 1.6.6's eight rolls; not introduced by this pack, mechanism unread, and **the top of 1.7.2 (#1268)**. Every other non-green is a pre-existing recovery-path seam that a contentless emission reached for the first time: the retest skipped when the failed result carries no `test_result` (#1269), a re-dispatched task's passing rows never recorded (#1271), the refund path re-briefed from the empty emission with prose counted as content (#1273); and the fence-template placeholder copied literally (#1272). Carried, not built: #1251, #1254, #1260, #1087/#1112. Next: 1.7.2 — Loop Honesty, opening with #1268.

### v1.7.0 (2026-09-01) — the Reasoning line opens

**The odd minor above 1.6's Authorship release, and the first of five 1.7.x lines — not the last.** The measured pack is **Reasoning**: the model's thinking channel stops being a paid-for side effect and becomes declared, observable and controllable. A per-capability reasoning level on the port with a cycle-level override (#927); the thinking text captured and emitted on all three adapters (#410) and — after the roll that proved it was still invisible — on the *streaming* path every handler actually calls (#1194); the emission log reporting the reasoning split so #924's two failure modes stop looking identical, with a character fallback where Ollama reports no token count (#1195); an unregistered model failing loudly on all three paths (#1145); a boot log that names a fallback as a fallback (#930).

**The CI-truth rider closes the ground beneath it.** The deployed images and CI had been resolving dependencies independently since March and June respectively — two frozen snapshots taken three months apart, 42 packages disagreeing, including numpy 1.26 against 2.4 and lancedb 0.8 against 0.33 under the memory system. The locks now compile *against* `ci-constraints.txt`, so the deployed set is a subset of the tested set by construction: **42 divergences down to 2, both documented with their reasons** (#1041). Every container moves to Python 3.12 (#237). Also in the rider: `top_p` reaches the provider so temperature stops being half a documented pair (#901), the dead `LLMRouter` is gone (#944), the release package stops crediting `Closes #N` inside code spans (#1135), and the integration lane stops rotting unnoticed (#1099, #242).

**The evidence** (`docs/plans/1-7-0-cut-record.md`): a two-stack shakeout pair on frozen deploy `bbf42f8d` with **zero code drift between the deploy and the tag** — Next.js+TS `cyc_2a88dabad94b` **15/15** and FastAPI+React `cyc_cb49b16c2fa6` **15/15**, both accepted, **zero correction rounds**, both boot audits PASS, P0 held on both.

**It took six rolls to get there, and that is the more useful record.** Rolls 3–5 produced five rejections across four distinct causes, every one a real defect the shakeouts surfaced: an import gate that refused valid Python (#1211), a crashed app that left an empty boot reason because its container was `--rm` (#1214), a test importing an undeclared npm package (#1217), a probe failure that rejected a run and asked nobody to fix it (#1223), and a dev repair that could never be verified being retried until the budget ran out (#1221). Three of the four original causes were emission defects a check should have caught, and **all three sat on the JS/TS side** — which is why a coverage gap is now declared with its reason or CI fails (#1216), and why 1.7.1's Stack Seams pack leads with #939.

**Stated at the cut, not implied:** `.ts` emissions still have no unresolved-name guard (#939 — declared in `docs/architecture/typed-check-menu.md`); dev repairs on `nextjs_ts` still cannot be *verified* where their toolchain is absent, only failed fast (#1221 option C); LangFuse holds roughly three-quarters of generations (#1206, folded into #929); and prompts are not replayable from telemetry, ~70% discarded at storage. **Atlas is not adopted** — the A/B returned a negative (0 accepted plans of 44 emissions across 14 configurations) and SIP-0106 stayed `accepted` at this cut with its open phases named rather than promoted. **Superseded 2026-09-08:** its last two open children closed, their dispositions became SIP-0106 §1.2e/§1.2f, and the SIP was promoted to `implemented` — the design landed; Atlas is still not adopted.

### v1.6.6 (2026-08-28) — the React-arm patch line

**Six fixes, every one built from a 1.6.5 FastAPI+React rejection, patched in place (the structural extraction is 1.7's #1131).** A manifest `default: null` froze a non-nullable field and 500'd POST /runs on five of six rolls (#1125); the frozen React test harness never unmounted between tests (#1127); the passing retest's report was overwritten by the failed one and misdirected the next analysis (#1111); the self-mocking check defined "invokes the app" as a Next.js `app/api/` import and failed a green React suite (#1126 — each stack now declares its own definition); a repair patch refused by verification counted as a round and ended two rolls after zero applied repairs (#1129); an entity-typed `request:` got an empty probe body (#1128 — one resolver, and a synthesized body model).

**The evidence** (`docs/plans/1-6-6-verification-set-record.md`): two pre-registered sets on frozen deploy `e14a6ad4`, sized by the owner — six rolls where the fixes came from, two where they were not supposed to reach — launched only from `main` under delegation. **Eight counted rolls, no voids, no resets, every prediction held wherever exercised, zero code drift.** FastAPI+React **4 of 6 (95% CI 30–90%)** against 2 of 6 — texture, no significance claim; two greens clean, **two by repair, none by re-dispatch**. Next.js+TS **2 of 2**, zero correction rounds.

**Stated at the cut:** the two rejections are one class and not a pack item — a free-authored qa suite asserting something the contract never said (a declared boolean is a name; a fetch spy must see one URL), a correct dev repair rejected by it, and no route to the qa file; roll 6's application passed every contract probe. Filed as #1153 (reject an assertion that contradicts the declared field kind at emission) with #1130 and #1123 evidenced; all three sit in the 1.7 plan's Stack Seams pack. The owner's architectural assessment of this tree produced #1147–#1152 the same night, also placed in 1.7.

**Scope:** `full-38` (qwen3.8:27b) on `group_run`; `full` remains the canonical squad. No SIP promotions; SIP-0104 stays accepted with stack-#1 parity open (#1122). Next: **v1.7 stabilization** — every port is actually a port — per `docs/plans/1-7-0-plan.md`.

### v1.6.5 (2026-08-27) — the qa-emission patch line

**One mechanism, five faces, then measured on two stacks.** The qa author's primary emission hit the 8,192-token completion cap on three of the 1.6.4 set's eight rolls and the loop recovered those rolls by fallback, not by repair. 1.6.5 makes the cut rarer and cheaper: the fill-mode brief says fills first, so a cut lands on the additive file the self-eval already repairs (A); the suite runs on the file set the task will store (B, #1109); the self-eval's fills merge through the same gate as the primary (C, #947); an own-artifact qa repair can reach a fill (D, #970/#969); and `full-38`'s qa role carries a 12,288-token budget of its own (E, #998). Alongside: the success-status default has one home (#772), a qa-side failure never empties the dev repair target (#1120), and the verification-set driver is promoted with its parameters as data.

**The evidence** (`docs/plans/1-6-5-verification-set-record.md`): two pre-registered six-roll sets on frozen deploy `7ebdb00e`, registered before roll 1 and unchanged, executed overnight under delegation. **Twelve counted rolls, no voids, no resets, every prediction held on both sets, zero code drift between the deploy and the tag.** Next.js+TS: **6 of 6 functional (95% CI 61.0–100%), zero correction rounds, zero framing re-rolls, zero cap hits** — 0 of 7 qa primaries against 3 of 8 under the old cap, fills first on every emission, every criterion credited. FastAPI+React: **2 of 6 (95% CI 9.7–70.0%)**, the stack's first authored-mode baseline with no bar — both greens by repair, none by re-dispatch, #1120 held 6 of 6.

**What the React arm found, stated at the cut:** one scaffold defect under five of six rolls' round 0 (#1125 — a manifest `default: null` freezes a non-nullable field; the dev repair landed it twice and was refused twice); a refused repair patch counted as a correction round and ended two rolls after zero applied repairs (#1129); a green re-dispatch discarded by a check whose definition of "invokes the app" is the Next.js in-process model (#1126) after a harness gap (#1127); an unsatisfiable contract from an entity-typed `request:` (#1128); a qa-owned test defect never routed to qa (#1130). The structural cause — the "generic" scaffold *is* stack #1 — is #1131 for 1.7. Three of the seven are about that stack; four are shared loop code that only a red roll exposes, and the Next.js set gave none. C and D were not exercised live, which is not passed.

**Scope:** `full-38` (qwen3.8:27b) on `group_run`, `nextjs_ts` overrides and `validated-fullstack` defaults; `full` remains the canonical squad. No SIP promotions; SIP-0104 stays accepted with stack-#1 parity open (#1122). Next: 1.6.6 (docs/plans/1-6-6-plan.md) — the React fixes ranked by rolls flipped — then v1.7 stabilization.

### v1.6.4 (2026-08-26) — the self-consistency patch line

Every fix in this line is one shape: **the framework derived the same declared fact twice and the two renderings disagreed.** The frozen `lib/models.ts` typed every entity-typed field as `string` while the response floor asserted objects (#1096 — the exact case behind all three 1.6.3 rejections); the store exported a table handle for every declared entity, including shapes and projections no correct app writes (#1087); contract probes carried no `json_has`, so the boot audit certified status codes and never a body (#1079 producer half — the pair is now closed); the final-state ledger keyed on `(check_id, subject)`, so a subtask's per-file compile criteria superseded each other and read as unevidenced (#1021); a qa fill could contradict the element kind the floor pins and reject a correct repair (#1094); and the repair target was the entire application in 18 of 18 rounds of the reds (#1015 part A — ownership now rides the contract as data, an in-suite probe failure indicts its slot, and the analyzer's implicated files are verified before use). #998 gives an empty emission a name — `cap_exhausted`, `empty`, `unextractable` — and the generic repair path, which had attached no marker at all, now does.

**The evidence** (`docs/plans/1-6-4-verification-set-record.md`): a pre-registered eight-roll set on frozen deploy `5a697dfa`, registered before roll 1 and unchanged, executed overnight under delegation. **No voids, no resets, zero manual intervention. 8 of 8 functional (100%, 95% CI 63.1–100%)** against 1.6.3's 5 of 8 on the same protocol — intervals overlap, no significance claimed on the rate. **14 of 14 criteria credited on every roll** where every prior roll read 8/14–13/15. **Zero framing re-rolls**, eighteen consecutive first-attempt framings. **Every prediction the pack made about its own mechanisms held on every roll that exercised it** — P0 8/8, coverage 8/8, P2 8/8, P4 1/1 — and P1/P3/P5 were not exercised, which is not passed.

**Mechanism versus luck, stated at the cut (record §1.1):** the frozen-tree, ledger and probe fixes are deterministic and were read on the seeded files before the squad ran; those could not have gone the other way. **The correction loop repaired neither of the two rolls that entered it** — roll 6 recovered by the executor re-dispatching `qa.test`, roll 8 because the self-eval had already fixed the file — and the cause behind both is systematic: **three of eight qa primary emissions hit the 8,192-token completion cap.** Two safety nets held at N=2; had either failed the set is 6/8. That, with the `qa.test` self-eval-versus-suite ordering gap and #947/#969/#970 observed live, is 1.6.5's plan.

**Scope:** `full-38` (qwen3.8:27b), `nextjs_ts`, `group_run`; `full` remains the canonical squad. **Code drift between the tagged tree and the validated deploy: zero.** Pinned fixtures moved once and deliberately (generator 8, contract v10 beside v9). No SIP promotions; SIP-0104 stays accepted with its §9 extraction and stack #1 parity open. Next: 1.6.5 (`docs/plans/1-6-5-plan.md`), then v1.7 stabilization.

### v1.6.3 (2026-08-25) — the measurement patch line

1.6.2 merged roughly twenty fixes and none had been measured. This line ships three and, for the first time, **a rate**.

**The evidence** (`docs/plans/1-6-3-repeatability-set-record.md`): a pre-registered eight-roll set on a frozen deploy, in force from roll 1 and unchanged throughout. **No voids, no resets**, every gate decided by `system:no_open_questions` — zero manual intervention literally true rather than true-by-ruling. **5 of 8 functional (62.5%, 95% CI 30.6–86.3%)**, 8 of 8 applications booted, and **zero framing re-rolls across all eight**: ten consecutive cycles now frame on the first attempt against three framing runs for the pre-1.6.2 green roll, which is 1.6.2's success-status single-sourcing (#1067/#1070A) measured rather than asserted.

**The finding that outranks the rate — corrected 2026-08-25 (record §6):** the cut-time reading was that two of the three failures were the framework wrongly rejecting a working application (#1087). The stored per-round test reports say otherwise: **all three rejected applications failed the frozen response floor of the join probe at every round** (`participants` returned as bare strings or a required field missing where the manifest declares `list[Participant]`), and the phantom-table assertion was a second failure in two of them, never the only one. The loss mode is the repair round not acting on a correct round-0 diagnosis — wrong file emitted, nothing emitted, or a correct repair discarded by a contract-violating fill. #1087 stands as a defect; its yield on this set was zero rolls.

**Fixed:** failed-task emissions persist for triage (#971 — 44/48/11/48/11 banked across the set; roll 1's root cause was traced by reading artifacts that previously would not have existed); a truncated emission is caught at the task that wrote it (#1082 — validated across all 4,513 banked source artifacts, 8 flags all genuine, zero false positives, with two FPs found *during* validation driving real fixes rather than a threshold); the boot-audit oracle judges a contract with the same code as the in-cycle runner (#1079 parity half); the release package captures cycle evidence instead of reporting that it did (#1076).

**Named, not fixed:** #1087 (moves the generator hash — deliberate 1.6.4 work); #1079's producer half, which is why **contract probes do not verify response bodies** and the audit certifies *boots and answers with the right status codes*, not *answers correctly*; #1021, still unsettled across eight same-configuration rolls; #1089, found during this cut.

**Scope:** `full-38` (qwen3.8:27b) with the nextjs_ts overrides on `group_run`. `full` (qwen3.6) remains the canonical squad and the meaning of every historical record. **Code drift between the tagged tree and the validated deploy: zero** — the freeze held from roll 1 to the tag. Next: 1.6.4 fixes what the set found and re-measures against this baseline.

### v1.6.2 (2026-08-24) — the information-flow patch line
Every fix in this line is one shape: **a fact the system already holds, not reaching the agent judged against it.** The developer is shown the success-body floor its shells assert (#1029) and the declared success status (#1042); the repair receives *every* manifest surface the initial author does (#1060 — three were missing, and two had renderers producing empty output since the day they were written); the detector's inspected-file inventory reaches the record (#1002). **Correction-loop integrity:** an emission containing nothing stops being billed as an attempt (#1053 — a prior roll spent two of three rounds on zero-byte files while holding a correct, stable diagnosis), the `tests_pass` signature stops collapsing where the runner emits no machine report (#761), the re-roll promise is on by default (#1030), and `runs retry` works (#880). **Evidence integrity:** a contract criterion with no result row is named rather than silently absent (#1021), and containment findings for additive suites and insert-as-update land banked-not-enforced (#1022, #1055) — #1049, this line's own repair of a gate whose premise had gone stale and was costing re-rolls on every cycle, is the argument for that posture. **Scaffold:** the frozen store gains the `update` seam it never had (#1055 — its whole write surface was append-only, so persisting a change had no correct form and two independent authorings on two models both stored duplicates).

**Cut evidence — the first green roll of the 1.6 line with an independent oracle agreeing.** `cyc_79eebcb82205` / `run_9c879ff5458e` on qwen3.8:27b: verdict `accepted`, zero failed checks, 5/5 contract probes verified, and the delivered application independently **installs, builds, boots, answers every contract probe over real HTTP, and its UI reaches every path it requests**. Coverage reads 12/14 with the shortfall *named* rather than silent (`criteria_unevidenced`, #1021 reporting from production on its own cut roll). **The success status stops being authored three times** (#1067, #1070 part A): a declared status contradicting the derived default must now carry a warranting `decisions[]` entry, and the plan-authoring rule that *instructed* the second copy is retired — `cyc_79eebcb82205` was rejected twice, on two differently-named endpoints, for two documents disagreeing about an integer neither needed to decide. **Not exercised by the cut evidence, stated plainly:** the green roll ran on `98eb805e`, and three changes ride this tag without it having tested them — #1064 (the store `update` seam, additive) and #1067/#1070 part A (both authoring-facing). They are green in CI; the first roll of 1.6.3 is what covers them. **Known and named, not fixed:** #1021's underlying mechanism, #1054 (3.6-only repair misroute), #1070 part B (the manifest field stays authorable where the rule decides — blocked on the reference-manifest question). Next: v1.7 stabilization (every port is actually a port).

### v1.6.1 (2026-08-22) — the correction-loop and framing-information patch line
Six fixes in one line, every one earned by the V38 window's evidence and validated live before the cut. **Correction-loop integrity:** a failed retest's `test_report.md` now persists (#1017 — four banked reports made every triage of the validation night instant), a foreign-role repair can no longer land the failed task's own artifacts (#1014, the emission-side completion of #884), and the registry completion clamp rides the base chat path (#1011 — observed BINDING at exactly 8,192 twice). **Framing information:** the manifest↔plan consistency + completeness gate (#1013 — caught a real contradiction on the first live framing it ever saw, at the cost of a free re-roll instead of a dead roll), the error-envelope authority settled with root-contradicting shape declarations unrepresentable at M2 (#795, generator v5), and the error envelope pinned in the frozen shell spine (#913, generator v6 — sandbox-proven to have teeth and only teeth). **Cut evidence:** a red confirmation shakedown that organically exercised the correction-path fixes, then a full green roll on the integrated deploy (`cyc_3095fe4bdb83`: accepted 23/23, boot audit PASS, three honest qa-side repair rounds on the one class deliberately deferred). Filed at the cut: #1029 (success-body shape pinning — the deferred class, now the top yield lever), #1030 (`framing_max_rerolls` defaults the #522 re-roll promise off; first live #1013 rejection exposed it), #1031 (manifest-authoring design primer). Next: the 1.6.2 yield batch per `docs/plans/issue-sweep-2026-08-21.md`.

### v1.6.0 (2026-08-21) — the Authorship release
The rung above 1.4: from *filling* a given interface design to **authoring the design from the PRD**, under the same gate discipline. Dual-lane headlines: **SIP-0103 Squad-Authored Manifest** (Lane M — the authoring stage with schema/winnability gates in-cycle, the question-gated manifest review, revision loop, and authoring provenance; **implemented at this cut**) and **Generalized Build Capability** (Lane S — the five per-stack surfaces collapsed into a single `ScaffoldStack` registration and a second real stack, `nextjs_ts`, landed 2026-08-10; **SIP-0105 Stack Blueprint Contract accepted 2026-08-17 with its unbuilt parts named** — it stays accepted, SIP-0102-at-1.4 precedent). Release gate — **authored-mode Functional App Yield repeatably > 0 — MET and banked as the authored-mode baseline**: the pre-registered V7 window closed **amended 4/6 functional (dual record: 3/6 under the pre-registered instrument / 4/6 corrected, #1004/#1005, both always reported)**, zero manual interventions, frozen deploy — and the follow-on V38 comparison window re-exercised the full authored path under a second model (qwen3.8:27b) at **4/6**, equal yield at roughly half the wall-clock, with its §6 synthesis recording the failure-class shift (framing-rooted, contract-violating deliveries — the classes no current gate checks). Records: `docs/plans/1-6-0-v7-fay-window-record.md`, `docs/plans/1-6-0-v38-window-record.md`. **Cut basis:** the deploy the windows validated IS the cut — zero code drift between frozen deploy `f7a5e0a2` and main at the cut (docs only), full regression 7,615 passed, Guard 1a/1b architecture+equivalence tests green. Riding: SIP-0093 completion (§5.8 merge rules, shift-left revision), M-ladder fixes through #811/#812, Track S S1–S2. **Deliberately not in this cut (post-window queue → 1.6.1+):** #1014 emission-side ownership veto, #1011 repair clamp parity, the #1012 retest-evidence code read (byte-verified reproducer banked), #1013 manifest↔plan consistency gate, #1015 repair-loop focus, compile-credit bookkeeping. Plan: `docs/plans/1-6-0-authorship-plan.md`.

### v1.5.0 (2026-08-07) — Finish the Promises, Extract the Proven (stabilization)
The odd-minor stabilization release: the 1.4 machinery's normative promises get finished, and the structure that survived five patch lines gets extracted while nothing else is moving. Feature-free by rule and verified as such at the cut — no new contract fields, manifest fields, request-profile capabilities, or squad-facing handler/workflow surfaces; **contract v9 (`art_4f368ea08799`) and manifest v4 (`art_8becd104e9fc`) byte-stable line-wide**; every behavior change traces to an accepted design or a ruled defect. 34 PRs, one per issue, across three gates. Plan: `docs/plans/1-5-0-stabilization-plan.md`.
- **Promises finished (Track A + SIP-0096 completion).** **SIP-0096 is implemented, not just promoted** — its three normative items landed first: **#682** gate waivers as additive schema + CLI `--waive/--waiver-reason`, where a waived check is recorded and disclosed but the verdict itself is never rewritten (PR #742, migration 1030); **#683** wrap-up consumes the `CycleOutcome` seam and *clamps* over-claiming closeout prose to the evidence it cites (PR #743); **#684** inert-cycle detection derived on read over persisted summaries — a squad that stops producing evidence is detected, not read as passing (PR #744). Then the promotion itself (PR #749), which caught its own premise delta: the audit's fourth normative item (pulse SKIP-only ≠ pass) had been dropped from the plan and was implemented in the promotion PR rather than waved through. **#670** brings `qa.test` onto the typed-acceptance seam, so authored checks *and* framework injections reach both authoring surfaces (PR #738 — the gap shk-3 found). **#687** captures the application's real traceback from the probe runner's spool delta and hoists it into `build_failure_evidence` (PR #739); **#431** makes emission accounting explicit at four producer seams so extraction loss is *named* rather than silently truncated (PR #740) — together, the correction loop's long-standing diagnosis blindness. **#435** makes correction termination progress-aware: a moving chain is never cut short, a repeating one never burns the budget (PR #741). **#629** makes a test suite whose assertions contradict the frozen contract a blocking failure, with the prose half deliberately advisory (PR #745). **#506** returns full task lifecycle ownership to the transport, fixing retry attempts that never re-entered RUNNING (PR #746). **#724** sweeps ~20 config reads through `resolved_config`, closing the class #426 opened (PR #748). **#452** moves the last live-path prompt prose into managed assets with byte-equivalence pinned by test (PR #747).
- **Structure extracted (Track B — the quarantine).** **#663** replaces the executor's five context tables and three branches with a declared `ContextAssemblyContract` per task type, landed in three golden-first slices — 19 goldens captured *before* each refactor and byte-identical through (PRs #751–#753). **#331** splits the 1,887-line planning handler into a package by authoring stage, a pure move AST-verified 20/20 names with every pre-split test passing unmodified through the shim (PR #754). **#730 + #504** give every typed check its own governance metadata in one registry — required, no-default fields, so a new check *cannot* be added without declaring who owns its failures and whether it replays — with a generated menu pinned by drift tests, and promote the fill-slot report to the blocking `fill_slot_signature` check (PRs #757–#758). **#481** adds stranded-cycle detection as the fourth startup sweep, read-only, emitting the exact recovery command (PR #755). **#734** stamps a workspace revision id at every acceptance surface, so every verdict names the tree it measured (PR #756). **SIP-0101**'s minimum slice ships the maintainer-only cycle replay harness, rails before mechanism (PRs #735–#737, migration 1020).
- **Verified as a line.** Two confirmation shakedowns, both green on integrated deploys: the **Gate-2 exit** (`cyc_ea0b82cfbd17` — accepted, 17/17 checks, zero corrections) plus a live replay demonstration (`cyc_cfe6962e8fc8` — a 5-task prefix restored from a retained boundary, 33 min against ~2.5 h), a waiver end-to-end probe (`cyc_e2e9cfd0a0c4` — three waived checks recorded, verdict unchanged, undisclosed-check waiver refused), and a 3-workload wrap-up green; and the **cut shakedown** (`cyc_b07183b3cf5c` on deploy `df29d45c` — accepted, 36 checks executed / 36 passed, 15/15 contract criteria, zero corrections, zero unreleased leases, zero machinery defects), which also discharged `fill_slot_signature`'s surveillance disposition on its first natural bind-mode outing. Plus a replay zero-diff over the stored green corpus: all 9 registry-replayable evaluation rows re-evaluate identically post-change, the 5 non-replayable rows excluded by the registry's own attribute.
- **Found by the line, not by the tests**: #481's first live boot surfaced **2 genuinely stranded cycles** (framing complete, gate approved, successor never created) that had been invisible for weeks — cancelled by owner ruling so the boot warning stays meaningful. The Gate-2 shakedown's own launch bug (a bind-mode contract with sole-author framing is a guaranteed plan rejection) became **#762**; its coarse `tests_pass` correction signature became **#761**.
- **Filed forward**: #761, #762, #668's suite half, #707, `package_builds` (declared-unbuilt, with its trigger recorded in the registry), SIP-0102 migration steps 3–7, SIP-0092's M3, and the #557 post-retest governance review (SIP drafted, `sips/proposed/SIP-Post-Retest-Governance-Acceptance-Review.md`) → v1.6+.

### v1.4.4 (2026-08-05) — No False Verdicts (verification integrity)
Every verdict is earned: greens are enforced, reds are explained, budgets are honored. Seven premise-verified fixes, one PR each: **#427** terminal failure reason persisted on the run row + surfaced by `runs show`/report (PR #717 — migration 1010, the line's only one; the logging half had already shipped), **#426** builder offer and gate net both key off configured build_profile via the new single-source `Cycle.resolved_config()` (PR #718), **#715** plan-time check-applicability — a qa.test task whose declared artifacts can never satisfy required `tests_pass` is rejected at authoring, on BOTH gate seams (PR #719, which also closed #718's workload-seam gap), **#423** skip-cause split — an authored check the evaluator cannot run is an evidence gap (`evaluator_gap:` disclosure, required-level when contract-bound) and never `passed: true` (PR #720), **#424** plan-authoring collapse → gate rejection + dispatch backstop, never a silent static-step fallback (PR #721), **#511** the time budget gates correction-chain dispatch at the runner's single choke point (PR #722), **#571** LanceDB prefilter + explicit cosine metric, revert-checked against a real store (PR #723).
- **Verified as a line** (2026-08-05 overnight, integration deploy of all seven): migration 1010 applied at boot; in-container replays — the deployed #715 validator rejects the STORED shk-4 plan, #423's `.tsx` exhibit row reads honest, #571 proven on the agent image's pinned lancedb 0.8.2; designed-failure probe `cyc_c110af382480` budget-killed at the first boundary with `failure_reason` persisted and surfaced (#427+#511 live); **confirmation shk-5 `cyc_07ae691af9d6` green — verdict `accepted`, zero corrections, all 17 checks verified**, new nets silent on a well-formed roll (no false reds); lifecycle hygiene 9/9 leases released, zero residue; contract v9 / manifest v4 untouched.
- **Filed forward**: #724 (`time_budget_seconds` read from applied_defaults, bypassing `resolved_config` — the #426 class, sighted while building #511) → 1.4.5+.

### v1.4.3 (2026-08-04) — Lifecycle Hygiene (the loop can't strand or hide)
A cycle can neither strand the next one nor fail silently. Seven hash-stable fixes — five planned plus two found *by the deploy window itself* — one PR each: **#373+#529** focus-lease reaper (PR #704 — cancel routes, executor finalize, and startup sweep all drive the coordinator so mode and lease release as one unit; `cancel_cycle` also transitions in-flight runs), **#561** activity self-heal (PR #705 — a D9 one-active-row conflict supersedes the stale row and retries instead of failing the new task; cancel teardown + widened startup reap), **#498** interpreter resolution (PR #706 — bare `python` resolves to `sys.executable` at spawn, strictly after the safelist gate; riders: the #605 registry-wide skip pin and the pyflakes load-bearing declaration), **#572** queue capability honesty (PR #708 — `delay` and `priority` declared False; a non-zero delay raises NotImplementedError instead of laundering into a transient-looking QueueError), **#573** redaction char-class overrun (PR #709 — the literal `|` in `[A-Z|a-z]` made the email pattern swallow adjacent pipe-delimited log fields), **#710** stranded-mode sweep (PR #711 — startup returns lease-less `cycle`-mode agents to ambient), **#712** owner-checked release (PR #713 — ambient entry refuses to release a lease owned by a different `owner_ref`: `focus_lease_held_by_other_owner`).
- **Found by the window, not the tests**: **#710** — pre-deploy state capture showed 6 agents in `cycle` mode with zero held leases; focus arbitration had been silently inert for 64 cycles over two weeks (the #288 same-mode branch finds no conflicting lease → idempotent-skip → admitted without acquiring → finalize releases nothing). **#712** — pre-deploy code review: cancel detection is a dispatch-boundary poll, so a cancelled run's finalize fires minutes late and would have stripped the *relaunched* run's focus; unreachable before this patch only because #529's leak was an accidental guard.
- **Deploy verification**: first-boot mode reap returned exactly the 6 stranded agents to ambient (lease and activity reaps 0, matching banked pre-state). Cancel probe (`cyc_df79b68c94b3`): recruitment acquired 5 leases — the first acquisitions in 64 cycles — then cancel released all 5 and aborted the running activity within 15s, **no restart**; relaunch re-acquired within a minute; the cancelled run's stale finalize then fired 5m48s late and was refused on all 5 agents — #712 demonstrated in production shape on the first try. Contract v9 / manifest v4 untouched (no migrations; rollback = image swap).
- **Confirmation (shk-4, `cyc_c3413e8ed3c3`, unscored)**: **green — verdict `accepted`, zero failed, zero unverified, 2 runs, 3 correction rounds.** The 1.4.3 surfaces were clean end-to-end: leases acquired at recruitment in both workloads and every one released at finalize (9/9), zero unreleased leases / zero active activities / all agents ambient at terminal, no restart at any point; the only `focus_lease.rejected` events in the window are the five #712 refusals. All three correction rounds trace to *plan-planted* defects, not 1.4.3 regressions: round 0 repaired a plan-asserted field absent from the frozen model (`created_at`); rounds 1–2 chased a plan task whose declared test artifact (`backend/tests/test_integration.js`) can never satisfy pytest-based `tests_pass` — the loop escaped only by emitting a placeholder `.js` stub plus an undeclared `.py` twin carrying the real tests (~2h and three rounds for a defect visible statically at plan time, with the planned Vite-proxy smoke silently narrowed to TestClient coverage).
- **Filed forward**: #707 (dual command allowlists disagree both ways; made deterministic, not created, by #498) → v1.5; the shk-4 unwinnable-plan class (plan-time check-applicability validation) + fresh #426/#427 evidence → v1.4.4.

### v1.4.2 (2026-08-04) — Correction Aim + Authoring Prevention
The correction chain aims true, and known authoring classes can't be authored. Every fix traces to shk-2's diagnosed loss chain (`cyc_88162ecfd895`), where a one-line defect survived two correction attempts. Four fixes, hash-stable, one PR each: **#688** repair targeting (PR #695 — failed probe → endpoint → contract's endpoint→slot map → the owning fill slot, which now LEADS the target; plus a package→language scoping fallback, because pf-24's package anchor silently matched nothing whenever the suite was authored outside the source package), **#691** frozen-file handling (PR #696 — scaffold-frozen paths excluded from interface-drift detection, and frozen emissions dropped-with-disclosure instead of restored-and-stored), **#689** `undefined_names` (PR #697 — pyflakes F821, framework-injected at emission acceptance on `.py` fill slots; the call-time NameError class every prior gate missed), **#686** plan-shape rules rendered into the four authoring prompts (PR #698 — validator rules stated up front, bound to the validator family by a classification table + test).
- **Corrected premises, recorded**: #691's filing blamed an unauthorized dev write; provenance showed the artifacts were `scaffold.expand`-seeded and hash-identical to the contract's frozen entries. The real defect was drift detection reporting the scaffold's own `GET /health` probe as producer drift — a permanent false positive on every bind-mode cycle that corrects. The issue was rewritten before it was built.
- **Confirmation (shk-3, `cyc_74a741292539`, unscored)**: **green — verdict `accepted`, zero failed, zero unverified, zero corrections.** #686 confirmed at framing in its strongest form: a compliant plan on the FIRST roll (zero dual claims; the verification-only `expected_artifacts: []` form the new asset teaches), where shk-1 needed a #673 rejection plus a re-roll — with `request.planning_task_base v3` in the prompt provenance. #689 confirmed live on the dev surface: one injection on `backend/routes.py` (passed), correctly none on the three `.jsx` views. #688/#691 never fired (zero corrections), so their evidence remains the stored-artifact replays — a green cycle never credits an unfired fix. #672 silent; leases/activities clean without a restart; contract v9 / manifest v4 untouched.
- **Found by the confirmation, not by the tests**: #689 stops at the `qa.test` boundary, which overrides `_validate_output` and never joins the typed-acceptance seam. That is #670, now owner-ruled fork 1 → v1.5, with scope widened to bringing qa onto the seam so authored checks and framework injections both reach it.

### v1.4.1 (2026-08-03) — Hardening Patch (the 1.4 known-open ledger)
The five hash-stable fixes filed at the 1.4.0 cut, one PR per issue: **#672** runtime_activities reaper (PR #676 — startup + finalize sweeps through the abort choke point), **#671** module-existence validation (PR #677 — closed-surface proof; entry_modules exempt by design), **#673** duplicate expected_artifacts net (PR #678 — first plan-wide cross-task rule), **#667** repair-envelope testid threading (PR #679 — surface re-derived from the manifest at repair-input construction), **#669** framing re-roll rejection context (PR #680 — re-rolls revise instead of re-dicing; `framing_max_rerolls` becomes a revision budget). Contract v9 / manifest v4 unchanged (hash-stable by construction); #668/#670 deliberately out (next window).
- **Deploy verification**: startup reap ended exactly the 4 stranded activity rows; in-container replay of the real fay-16..19 plans against contract v9 (trip/clean exactly as pinned); loaded-module checks across runtime-api + all four authoring agents.
- **Confirmation (unscored shakedowns by pre-declaration)**: **shk-1 green** — framing-1 authored a real dual-claim, #673 auto-rejected it (live true positive), #669 threaded the rejection into a surgically-revised re-roll (tasks identical except the flagged claim), implementation cleared all 14 criteria with zero corrections; full-cycle #672 silence; leases/activities clean. **shk-2** fired #667's trigger live (repair envelopes built by the new path), then surfaced a **pre-existing** correction-chain loss mode diagnosed to root cause (unimported symbol → call-time NameError → 500; analyzer guessed causes without the traceback, repairs mis-aimed at drift-named files) — filed **#687/#688/#689**, cycle cancelled after confirmation evidence was complete (recorded rationale; zero defects in the five fixes under test).

### v1.4.0 (2026-07-31) — the Verified Canonical App Build
First dual-lane-headline feature release: **SIP-0099** Contract-First Build Scaffolding (Lane M) + the **SIP-0102** Ephemeral Application Sandbox 1.4 floor (Lane S — floor shipped, SIP stays accepted pending in-cycle integration, steps 3–7 of its migration plan), with **SIP-0098** Verification Contracts (14-criteria v9 contract, per-criterion evidence) and **SIP-0100** Scaffolded Test Harness + Frozen-File Enforcement completing the arc.
- **Exit evidence (pre-registered):** Functional App Yield window 3 — **6/6 functional (100%), 5/6 green, five consecutive greens** (fay-15..19), unfiltered, frozen deploy `9522ef4d`, seeded-manifest mode; bar was ≥4/6. Full record: `docs/plans/functional-app-yield-measurement.md`. Cut-gate supersession + the deliberately unmeasured authored-manifest rung (→ v1.6) recorded in the version-labels entry above.
- **Hardening riding the release** (three window fix packages): #645 plan-validator rules, #648 frontend_compiles at view acceptance, #649 builder write-authorization, #650 repair-provenance targeting, #651 contract v8 chained probes, #657 proposer context threading, #658 frozen-claim net, #659 DOM testid contract, #597 dev success evidence, #665 missing-suite repair locus — plus the #643 acceptance-workspace fix and #626 runner-owned suite-health verdicts from the window-1 deploy.
- **Known-open ledger at cut** (filed, queued 1.4.1+): #667 repair-envelope testid threading, #668 DOM/client-contract enforcement, #669 framing re-roll context, #670 qa typed-check enforcement fork, #671 module-existence validation, #672 runtime_activities reaper, #673 duplicate expected_artifacts net; packaging determinism #598 (Stack Blueprint); machinery ruling: the #670 render-only gap is constant/pre-existing and taints no measured datum (owner-ratified at cut).

### v1.3.1 (2026-07-08) — Hardening Patch
Post-1.3.0 batch from the 2026-07-04 independent health assessment (Macbook lane while Spark offline). All fixes, no feature SIPs — patches ride either lane anytime, independent of even/odd feature parity (#281). Every runtime-affecting change live-validated before merge.
- **#326 (security):** agent-status writes moved off the unauthenticated `/health` lane (any client could write) to `POST/PUT /api/v1/agents/status` behind `agents:write`; `/health/*` is GET-only and the middleware allowlist is method-scoped so a future `/health` write fails closed. Agents authenticate heartbeats via a new `squadops-agent` service identity (client credentials, `agent` role ⇒ `agents:write`).
- **#288 (concurrency):** concurrent same-agent cycles no longer bypass FocusLease arbitration — a same-mode recruit from a *different* lease owner now rejects with `focus_lease_conflict` (the run defers) instead of free-riding the incumbent's lease and losing the agent mid-run.
- **#306 (inert check):** the QA image now has Node.js, so the frontend build check (#290) + vitest actually run instead of silently skipping on "npm not found". Node ships in the qa image only, via a config-driven per-role `system-packages.txt` (no role name hardcoded).
- **#328 (broker hygiene):** new `broker` category in `squadops doctor` flags retired-scheme (`cycle_results_*`) queues + undrained backlogs (messages, no consumer); the orphaned pre-SIP-0094 queues (one with 48 undrained messages) were swept.
- **Docs/SIP:** filed the Externalized Build Sandbox proposal (the principled exit to toolchain-bundling that #306 works around near-term); stays `proposed`.

### v1.3.0 (2026-07-08) — First Stabilization Release (feature-free)
First **odd-minor stabilization release** (#281): the big structural refactors quarantined out of feature releases, plus debt paydown. Entire core scope landed from the Macbook lane (Spark offline); every structural change live-validated before merge.
- **SIP-0097 executor decomposition (#186, #295):** `DispatchedFlowExecutor` 3,358→1,805 lines across 6 sliced PRs; five injected collaborators (pure hoists, `RunLedger`+`RunCompletion` — zero per-run mutable state, the SIP-0096 §6.4 seam — `CorrectionRunner`, `PulseBoundaryRunner`, `TaskDispatcher`); slice 6 = the #295 plan-review gate check. SIP-0097 promoted → implemented.
- **#152:** `cycle_tasks.py` (3,276 lines) → `capabilities/handlers/cycle/` package behind a compat shim (after the #332 helper hoist).
- **#323:** agent comms poll→push — persistent `subscribe()` consumer, prefetch 1; kills consumer churn, up-to-1s pickup latency, and the `aio_pika` log flood (obsoleted #329).
- **#234:** dead sqlalchemy `DbRuntime` backend removed — `ports/` is vendor-type-free; asyncpg everywhere.
- **Fixed:** #327 prompt-registry drift (deploy re-sync + manifest hard-fail), #342 resume insta-fail (live pause→resume→complete verified, closed #258), #345 color-env test flakiness.
- **Docs/CI:** #335 hygiene pass (this file's stats/tables un-froze) + #336 docs-drift guards in the regression gate (version markers, SIP target parity, doc-ref existence).
- **Deferred:** #331/#333 (→ 1.5). (#288, originally eyed for the 1.4 window, shipped in the 1.3.1 hardening patch above.)

### v1.2.0 (2026-07-04) — First Feature Release (even/odd cadence)
First **even-minor feature release** (#281). Three feature SIPs, on a hardening base:
- **SIP-0090 Agent Embodiment Substrate — Phase 1:** the internal embodiment model — lifecycle state machine (single-active-per-agent, enforced in code + a Postgres partial unique index), resource budget primitives (non-silent exhaustion), `EmbodimentStatePort` + Postgres persistence, `EmbodimentCoordinator`. No adapter yet (#312, #317).
- **SIP-0095 Cycle Create Preflight:** create-time fail-fast (422 `PREFLIGHT_REJECTED`) on unsatisfiable roles / unpulled models; unreachable backend warns-and-allows; doctor parity; warnings on response + CLI (#298, #309, #311, #315, #321).
- **SIP-0089 runtime-arc completion:** recruitment via coordinator + FocusLease (#233); single-transaction coordinator UoW (#244).
- **#231** health signal → single source of truth (`runtime_status` always-populated); **#173** profiles → smoke/lite/full; **#158** operational hardening; **#319/#320** CLI error-message fix.
- **Deferred:** #295 (materialized-plan gate check → rides #186); SIP-0090 budget persistence/wiring (→ Phase 2).

### v1.1.1 (2026-06-28) — Runtime Lane Hardening
- **Live-validated the runtime lane (SIP-0089) end-to-end** after 1.1.0, which surfaced two regressions the unit suites couldn't catch:
  - **#270** cycle API routes 403'd every authenticated user — #150's `cycles:*` scope checks didn't account for the role-centric Keycloak realm (issues roles, not scopes); fixed with a role→scope bridge in `resolve_identity`.
  - **#272** duty windows never auto-opened under the default `missed_window_policy="skip"` — poll-cadence lag was misread as a missed window; fixed with an on-time grace of one poll interval.
- **Resume reliability:** duty-deferred runs now actually re-execute on resume (#222); mid-sequence runs resume at the correct workload index (#257).
- **Reliability:** bounded RabbitMQ publish retry/backoff (#245); `runs retry` actually executes (#133, #205); strip `<think>` before fenced parsing (#130); OTel provider test leak fixed (#239).
- **Additive (backward-compatible):** per-role Prefect task names (#94); agent `mode` + `runtime_status` on the agent list / console (#230, #231).
- **Internal:** `establish_contract` → `define_done` rename (#79); regression suite parallelized via pytest-xdist (#216); SIP-status script rewrites the body status line (#253).

### v1.1.0 (2026-06-28) — Agent Runtime State + 1.0.x Hardening
- **SIP-0089** Agent Runtime State (Phases 1–4): runtime modes (ambient/cycle/duty) with a single-writer coordinator + in-process duty scheduler, assignments & duty windows, FocusLease arbitration, RuntimeActivity observability. Migrations 1100–1130.
- **1.0.x hardening foundation** landed: CI-trust arc (declared deps, dev+CI on Python 3.12, ruff-format gate, adapters in the gate) + reliability fixes (#146 channel recovery, #155 frozen-result mutation, #77 cancel→Prefect, #209 integration config) + **#150 cycle-route scope enforcement (security)**.
- The remaining build-reliability work is re-baselined as the **1.1.x hardening plan** (`docs/plans/1-1-x-hardening-plan.md`) — it no longer gates the version. (Gate read as foundational-hardening completeness; joint Spark/Mac decision 2026-06-28.)
- **SIP-0088** (Agent Runtime Modes umbrella) stays **accepted** — its v1.2 pieces (embodiment, recruitment-driven leases) are future; promoting the umbrella would overstate it.

### v1.0.6 (2026-06-21) — Per-Agent Reply Queues
- **SIP-0094** Per-Agent Reply Queues + Long-Lived Subscription Model
  - Replaces the leaky per-run `cycle_results_{run_id}` reply queues — which lost replies in the consumer-tag churn window and leaked one orphan queue per run — with durable per-agent `{agent_id}_replies` queues
  - `ReplyRouter` holds one long-lived subscription per agent and resolves replies by `task_id`; new `QueuePort.subscribe()` primitive backed by a reconnecting RabbitMQ iterator (resubscribe surfaced in `health()`)
  - `TaskResult.from_dict` hardened to drop unknown keys (forward-compat across rolling agent deploys)
  - Substrate precondition for the 1.0.x build-reliability hardening line

### v1.0.5 (2026-04-24) — Prefect Task Log Streaming
- **SIP-0087** Prefect Task-Scoped Log Streaming
  - Per-task log forwarding to the Prefect UI with heartbeats

### v1.0.4 (2026-04-19) — Build Convergence Loop
- **SIP-0086** Build Convergence Loop
  - Dynamic task decomposition, output validation, and correction activation

### v1.0.3 (2026-04) — Post-1.0 Hardening
Post-1.0 patch line. Docs hygiene, complexity tightening (C901 threshold 15→12), streaming LLM chat path (`chat_stream_with_usage()`).

### v1.0.2 (2026-03-15) — Console Messaging
- **SIP-0085** Console Messaging Capability for Live Agents via A2A
  - Joi agent routes operator messages to the live squad via the A2A protocol
  - Modal-overlay UI approach with phase audit gates
- Continuum (console UI component) pinned to v1.0.2

### v1.0.1 (2026-03-13) — Prompt Registry
- **SIP-0084** Prompt Registry Integration
  - Versioned prompt management for handler prompts

### v1.0.0 (2026-03-10) — Architecture Complete
Release milestone, not a new SIP. 13 SIPs landed between v0.9.0 and v1.0.0 (auth → LangFuse → cycles → workload protocols → correction → wrap-up → bootstrap → multi-run). 3,032 tests passing at release. See the v1.0 Progression section below for the retrospective.

### v0.9.19 (2026-03-07) — Multi-Run Orchestration & Bootstrap
- **SIP-0083** Multi-Run Cycle Orchestration
  - `execute_cycle()` loops over `workload_sequence`, creating a Run per workload
  - `"auto"` gate sentinel for workload-to-workload handoffs without HITL
  - `_build_forwarding_overrides()` passes promoted artifacts and `impl_run_id` between workloads
  - Multi-phase cycle request profile (1 HITL gate + 1 auto gate)
- **SIP-0082** Time Budget Awareness in Planning Prompts
  - `time_budget_seconds` coerced from string at CRP load time
  - Budget awareness injected into planning prompt fragments
- **SIP-0081** Profile-Driven Bootstrap
  - Three-layer architecture: profile YAML → shell scripts → doctor validation
  - Three profiles: `dev-mac`, `dev-pc`, `local-spark`
  - `squadops bootstrap <profile>` and `squadops doctor <profile>` commands
  - State file at `.squadops/bootstrap/<profile>.json`

### v0.9.18 (2026-03-06) — Wrap-Up Workload Protocol & Test Quality Enforcement
- **SIP-0080** Wrap-Up Workload Protocol
  - Domain models: ConfidenceClassification, CloseoutRecommendation, UnresolvedIssueType/Severity, NextCycleRecommendation
  - 5 wrap-up handlers (gather_evidence, assess_outcomes, classify_unresolved, closeout_decision, publish_handoff)
  - YAML frontmatter validation for structured closeout/handoff decisions
  - wrapup.yaml cycle request profile with 3 milestone pulse check suites
  - WRAPUP_TASK_STEPS and REQUIRED_WRAPUP_ROLES validation
- **Test Quality Enforcement**
  - AST linter made blocking in regression script (was non-blocking)
  - 235 tautological tests removed across 77 files (attribute-only, sole isinstance, issubclass-only)
  - Linter false-positive fix: gate isinstance/is-not-None on has_calls
  - Codebase fully ruff-clean (4 pre-existing violations fixed)

### v0.9.17 (2026-03-05) — Implementation Run Contract & Correction Protocol
- **SIP-0079** Implementation Run Contract & Correction Protocol
  - Domain models: RunContract, RunCheckpoint, PlanDelta, TaskOutcome, FailureClassification
  - Checkpoint persistence in both registry adapters, FAILED→RUNNING FSM transition
  - Implementation/correction/repair task steps with deterministic IDs
  - 6 bounded execution CRP schema keys (`max_task_retries`, `max_task_seconds`, `max_consecutive_failures`, `max_correction_attempts`, `time_budget_seconds`, `implementation_pulse_checks`)
  - Executor checkpoint/resume, time budget enforcement, `_PausedError`
  - Correction protocol handlers (analyze_failure, correction_decision, define_done, repair handlers)
  - Outcome routing with `outcome_class` on TaskResult
  - Resume and checkpoints API routes (`POST /{run_id}/resume`, `GET /{run_id}/checkpoints`)
  - Resume and checkpoints CLI commands (`squadops runs resume`, `squadops runs checkpoints`)
  - Implementation cycle request profile with milestone + cadence pulse check suites
  - MetricsBridge correction counters, PrefectBridge RUN_RESUMED state mapping
  - AST-based test quality linter with Claude Code PostToolUse hook

### v0.9.16 (2026-03-03) — Planning Workload Protocol
- **SIP-0078** Planning Workload Protocol
  - `PLANNING_TASK_STEPS` (5 steps) and `REFINEMENT_TASK_STEPS` (2 steps) with workload-type branching
  - `UnknownClassification` constants (5 classification levels)
  - 7 planning/refinement handlers with `_PlanningTaskHandler` base (task_type prompt assembly)
  - `GovernanceAssessReadinessHandler` structural validation (YAML frontmatter, readiness, sufficiency_score)
  - `GovernanceIncorporateFeedbackHandler` D17 fail-fast and differentiated companion artifact
  - 7 task_type prompt fragments with manifest integrity
  - Planning cycle request profile with `progress_plan_review` gate, 2 pulse check suites, cadence policy
  - `REQUIRED_REFINEMENT_ROLES` validation for refinement runs

### v0.9.15 (2026-03-01) — Cycle Event System
- **SIP-0077** Cycle Event System
  - `CycleEventBusPort` with 20-event taxonomy across 6 entity types
  - `InProcessCycleEventBus` adapter with per-run monotonic sequences
  - Bridge subscribers: LangFuseBridge, PrefectBridge, MetricsBridge
  - 25 emission points (19 executor + 6 API routes)
  - Dual-emit alongside existing telemetry (v0 scope)
  - Drift detection tests for registry/event parity

### v0.9.14 (2026-02-28) — Workload & Gate Canon
- **SIP-0076** Workload & Gate Canon
  - `WorkloadType` and `PromotionStatus` constants, DDL migration
  - Artifact promotion (one-way, idempotent, route-level baseline check)
  - `workload_type` filter on list_runs, gate name prefix validation
  - CRP `workload_sequence` key, CLI gate flags with mutual exclusion

### v0.9.13 (2026-02-26) — LLM Budget & Timeout Controls
- **SIP-0073** LLM Budget & Timeout Controls
  - `chat()` budget/timeout params, model registry, prompt guard
  - Capability-level `max_completion_tokens` and `test_timeout_seconds`
  - Handler wiring for Dev, QA, and test runner budgets

### v0.9.12 (2026-02-24) — Stack-Aware Development Capabilities
- **SIP-0072** Stack-Aware Development Capabilities
  - `DevelopmentCapability` registry with file classification
  - Handler stack awareness (dev, QA, builder)
  - Node test runner, fullstack build profile

### v0.9.11 (2026-02-22) — Builder Role
- **SIP-0071** Builder Role (Dedicated Product Builder Agent)

### v0.9.10 (2026-02-20) — Squad Configuration Perspective
- **SIP-0075** Squad Configuration Perspective (console plugin, icon distribution)

### v0.9.9 (2026-02-18) — Pulse Checks and Verification
- **SIP-0070** Pulse Checks and Verification Framework
  - Milestone and cadence-based pulse checks in the cycle execution pipeline
  - Repair loops with acceptance engine integration
  - Verification record persistence (memory + Postgres)
  - Pulse check cycle request profiles (pulse-check, pulse-check-build)
- CLI `--prd` accepts file paths (auto-ingest) in addition to artifact IDs
- Fix: PRD content resolution in executor (artifact ID → full text)
- BuildKit cache mounts for all Dockerfiles

### v0.9.8 (2026-02-16) — Console Control-Plane UI
- **SIP-0069** Console Control-Plane UI via Continuum Plugins
  - SvelteKit shell with 7 plugins (home, agents, cycles, projects, artifacts, observability, system)
  - Auth BFF with PKCE flow, session store (Redis/memory), token refresh
  - Same-origin API proxy for runtime-api (eliminates cross-origin issues)
  - Cycle command handlers (create, cancel, gate approve/reject)
  - API-backed dashboard widgets: run activity, build artifacts, gate decisions, cycle stats

### v0.9.7 (2026-02-14) — Agent Build Capabilities
- **SIP-0068** Enhanced Agent Build Capabilities
  - Fenced code parser, build handlers (development, QA)
  - Task plan generator with BUILD_TASK_STEPS
  - Assembly CLI command (`runs assemble`) for extracting build artifacts
  - Reference apps: hello_squad, group_run

### v0.9.6 (2026-02-12) — Durable Persistence + Observability
- **SIP-0067** Postgres Cycle Registry (durable cycle/run/gate persistence with migrations)
- **SIP-0066** Distributed Cycle Execution Pipeline (RabbitMQ dispatch, Prefect DAG, LangFuse cross-process traces)
- **SIP-0065** CLI for Cycle Execution (Typer CLI with cycle request profile contract packs)

### v0.9.3 (2026-02-08) — Cycle Execution API
- **SIP-0064** Project Cycle Request API (cycles, runs, gates, artifacts via REST)

### v0.9.2 (2026-02-08) — Keycloak Hardening
- **SIP-0063** Keycloak Production Hardening (config, realms, console auth)

### v0.9.1 (2026-02-07) — Auth Boundary
- **SIP-0062** Auth Boundary (Keycloak OIDC, JWT middleware, service identities, audit logging)

### v0.9.0 (2026-02-06) — LLM Observability
- **SIP-0061** LangFuse LLM Observability Foundation (buffered trace/span/generation recording)

### v0.8.9 (2026-02-01) — Legacy Retirement
- **SIP-0060** Agent Migration to Hexagonal Application Layer
- **SIP-0059** Infrastructure Ports Migration
- Removal of `_v0_legacy/` directory

### v0.8.8 (2026-02-01) — Hexagonal Completion
- **SIP-0058** Capability Contracts + Reference Workloads

### v0.8.5 (2026-01-29) — Hexagonal Middleware
- **SIP-0057** Hexagonal Layered Prompt System
- **SIP-0056** Hexagonal Queue Transport Layer

### v0.8.3 (2026-01-24) — Hexagonal Foundation
- **SIP-0055** DB Deployment Profile (Postgres portability)

### v0.8.2 (2026-01-10) — Secrets Management
- **SIP-0052** Secrets Management (env, file, docker_secret providers)

### v0.8.0 (2025-12-13) — ACI v0.8
- **SIP-0050** Agent Container Interface (ACI)
- **SIP-0048** CDS Baseline + Runtime API with FastAPI
- **SIP-0049** Agent Lifecycle & Health Check Integration

### v0.6.x (2025-11) — Skills + Memory
- **SIP-0040** Capability System & Loader (v0.6.0)
- **SIP-042** LanceDB Semantic Memory (v0.5.0)

### v0.4.0 (2025-11-03) — Orchestration
- **SIP-0041** Naming & Correlation (cycle/pulse/channel)
- **SIP-0031** Internal A2A Envelope Standard

### v0.2.0 (2025-10-11) — Test Coverage Milestone
- **SIP-0026** Testing Framework and Philosophy

### v0.1.x (2025-10) — Genesis
- First end-to-end AI agent collaboration (2025-10-07)
- WarmBoot runs 001–006 proving real agent work
- Initial 5-agent squad (Max, Neo, Nat, Eve, Data)
- Initial repo structure (2025-09-20)

---

## v1.0 Progression (Retrospective — 1.0 shipped 2026-03-10)

1.0 was organized around one concrete objective: **the first trustworthy long-running DGX Spark cycle**. Every SIP was prioritized by how directly it contributed to that objective.

**What actually shipped in 1.0**: all five Spark-critical SIPs (SIP-0076/77/78/79/80) landed between v0.9.14 and v0.9.18, followed by multi-run orchestration and bootstrap tooling in v0.9.19. The 1.0.0 release tag on 2026-03-10 marked architecture completion.

**What did not ship in 1.0**: the two originally-scoped "1.0 Hardening" SIPs (API Contract Hardening, Cycle Evaluation Scorecard) remain in the proposed backlog. They are now post-1.0 work tracked separately. If they become blocking, they get numbered and promoted — but 1.0 did not gate on them.

### Cross-Cutting Dependency: Canonical Artifact Flow

Multiple SIPs depend on a shared artifact contract. The following artifact types must have a consistent identity, storage, and promotion model across the platform:

- **Planning artifact** — durable handoff from planning to implementation
- **Plan refinement artifact** — structured deltas from human review
- **Implementation outputs** — code, tests, build results
- **QA findings** — defect reports, verification evidence
- **Plan deltas** — correction records during implementation
- **Closeout artifact** — wrap-up adjudication and evidence
- **Next-cycle handoff artifact** — carry-forward for the next planning phase

The Workload & Gate Canon SIP defines the artifact promotion model (working vs promoted). All pipeline SIPs produce or consume these artifacts. This dependency should be treated as a first-order integration concern, not an afterthought.

### Spark-Critical — Execution Readiness

These SIPs must land before the first DGX Spark validation run. They are sequenced by dependency.

| Order | SIP | Focus | Status |
|-------|-----|-------|--------|
| 1 | **SIP-0076** Workload & Gate Canon | `workload_type` on Run, gate outcome expansion, artifact promotion, Pulse vs Gate semantics | **Implemented (v0.9.14)** |
| 2 | **SIP-0077** Cycle Event System (v0) | Canonical lifecycle event bus, 20-event taxonomy, bridge adapters. v0 scope only — emit + bridge. Full rewire (v1) and event-first (v2) follow later. | **Implemented (v0.9.15)** |
| 3 | **SIP-0078** Planning Workload Protocol | Planning contract, durable planning artifact, QA-first test strategy, proto validation, unknown classification, readiness decision | **Implemented (v0.9.16)** |
| 4 | **SIP-0079** Implementation Run Contract | Run contract, correction protocol (detect → RCA → decide → plan delta → resume), **durable checkpoint/resume**, bounded retry/timebox | **Implemented (v0.9.17)** |
| 5 | **SIP-0080** Wrap-Up Workload Protocol | Closeout artifact, planned-vs-actual comparison, confidence classification, structured unresolved issues, next-cycle handoff | **Implemented (v0.9.18)** |

**Why this order**: Workload Canon defines the execution vocabulary. Event System provides lifecycle facts. The three pipeline protocols (Planning → Implementation → Wrap-Up) build on both. Implementation Run Contract is the single most important Spark-readiness SIP — without durable checkpoint/resume, a long run is fragile regardless of how clean the architecture is. Wrap-up is execution safety, not reporting polish — it is what makes memory, evaluation, and next-cycle readiness trustworthy.

### Milestone Stage 1: Local Validation (MacBook)

All Spark-critical SIPs are developed, tested, and validated locally on MacBook before the DGX Spark is available. The protocols are duration-agnostic — if they don't work reliably on a 1-hour MacBook cycle, they won't work on an 8-hour Spark cycle. Duration amplifies problems; it doesn't create them.

**Target**: One bounded Cycle on MacBook (1–2 hours) using the existing Docker Compose stack and Ollama with:
- 1 approved planning workload (15–30 min, timeboxed to local model speed)
- 1–2 bounded implementation workloads
- Pulse Checks active throughout execution
- At least one correction path exercised (simulated failure or real)
- Mandatory wrap-up artifact generation
- Checkpoint/resume tested (interrupt and resume a short cycle cleanly)

**Preflight Checklist** (required before local validation):
- [ ] Deployed platform version includes all Spark-critical SIPs
- [ ] Reference workload/app selected and cycle request profile defined
- [ ] Role capability readiness verified (Lead, Dev, QA, Data, Builder)
- [ ] Model budgets and timeouts configured for local Ollama models
- [ ] Checkpoint/resume tested on a trivial cycle (e.g., selftest profile)
- [ ] Event emission visible in LangFuse / Prefect
- [ ] Artifact persistence verified (create, retrieve, promote)
- [ ] Wrap-up path verified (closeout artifact emitted on both success and failure)
- [ ] Restart/redeploy confidence confirmed (services recover cleanly)
- [ ] Operator can monitor cycle health via console or Prefect UI

**Success Criteria** (same for both stages):
- Cycle completes or terminates cleanly (no orphaned state)
- Closeout artifact is produced with confidence classification
- Planned-vs-actual comparison is present and accurate
- Next-cycle handoff artifact is usable
- Operator can reconstruct what happened without reading raw logs

**Acceptable Failure Classes** (not a milestone failure):
- Partial completion with honest confidence classification
- Correction protocol triggered and executed cleanly
- Model limitations identified and attributed correctly (expected on smaller local models)

**Milestone Failure** (requires investigation before retry):
- Orphaned or inconsistent run state
- Missing or corrupted artifacts
- Checkpoint/resume fails silently
- Wrap-up does not execute or produces false confidence
- Events missing or out of order

### Milestone Stage 2: DGX Spark Validation Run

Once local validation passes, the same protocols are exercised at longer duration on DGX Spark. The Spark run proves the protocols hold under sustained execution with stronger models — it should not be the first time they are tested.

**Target**: One bounded Cycle on DGX Spark (4–8 hours) with:
- 1 approved planning workload (60–90 min)
- 2–4 bounded implementation workloads
- Pulse Checks active throughout execution
- At least one supported correction path exercised or verified
- Mandatory wrap-up artifact generation
- Checkpoint/resume tested (at minimum: verified that a resumed run recovers cleanly)

**Additional Spark-specific checks**:
- [ ] Model budgets and timeouts reconfigured for Spark-class models
- [ ] Longer execution does not introduce state drift, memory pressure, or artifact corruption
- [ ] Wrap-up quality does not degrade with larger evidence volume
- [ ] Correction protocol handles real (not simulated) mid-run issues

### Post-1.0 Hardening (Originally Scoped for 1.0 — Deferred)

These SIPs were originally scoped as "1.0 Hardening" but did not land before the 1.0.0 release. They remain in the proposed backlog.

| SIP | Focus |
|-----|-------|
| API Contract Hardening | Pagination, error shapes, OpenAPI response models, status codes, gate identity, artifact validation, DB retry |
| Cycle Evaluation Scorecard | Four-dimension evaluation (outcome, quality, coordination, efficiency), failure attribution, benchmarking, Scorecard console page |

**API Contract Hardening** was kept out of 1.0 because the Spark validation path did not expose execution-safety-blocking API issues. It is sequenced whenever a consumer (console, external integrator) surfaces a specific contract pain point.

**Cycle Evaluation Scorecard** is now slotted as the **v1.8** grading release — gated on SIP-0096 Verification Evidence Integrity implemented, consuming the `CycleOutcome` roll-up rather than raw checks. Scorecard sophistication improves learning *after* runs; it does not improve the success of any individual run, which is exactly why it sits behind honest evidence (1.4) and trusted automation (1.6). See `docs/plans/1-4-evidence-arc-plan.md`.

### Critical Path

```
Workload & Gate Canon ─── Planning Workload Protocol ──────────────┐
          │                                                         │
          │            Implementation Run Contract ─────────────────┤
          │                                                         │
          │            Wrap-Up Workload Protocol ───────────────────┤
          │                                                         │
Cycle Event System (v0) ───────────────────────────────────────────┤
                                                                    │
                    ┌── LOCAL VALIDATION (MacBook) ──┐              │
                    │   1-2 hour bounded cycle       │              │
                    └────────────────────────────────┘              │
                                  │                                 │
                    ┌── SPARK VALIDATION ────────────┐              │
                    │   4-8 hour long run            │              │
                    └────────────────────────────────┘              │
                                                                    │
          API Contract Hardening ───────────────────────────────────┼── v1.0
                                                                    │
          Cycle Evaluation Scorecard ──────────────────────────────┘
```

### Post-1.0 Horizon

The following areas are identified for future work but do not block 1.0 readiness:

- **WebSocket / Realtime Channels** — live event streaming to the console, real-time chat protocol between operators and agents. Depends on the Cycle Event System. See `docs/ideas/IDEA-WebSocket-*` and `docs/ideas/IDEA-Realtime-Chat-*`.
- **Cycle Event System v1/v2** — rewire call sites (v1), event-first architecture (v2).
- **Retrieval-enriched planning memory** — LanceDB integration for planning phases.
- **Cross-cycle learning** — historical comparison, scored memory, trend analysis.
- **Autonomous improvement proposals** — agent-driven suggestions based on repeated failure patterns.
- **Advanced benchmarking** — rule-based recommendations on top of the scorecard framework.

---

## Accepted (Next Up)

*Each accepted SIP now carries a `Delivery ledger` (2026-10-04), and `sips/PORTFOLIO.md` is the cross-SIP view: what shipped, what remains and where it is placed, the overlaps, and the owner's reconciliation queue.*

*Re-read 2026-09-12 with the 1.8 plan (`docs/plans/1-8-0-plan.md` §6); none of these but SIP-0107 and SIP-0108 is 1.8 work, and the 1.7.5 cut's sweep left every earlier one `accepted` with its gap named. SIP-0107 and SIP-0108 were accepted 2026-09-13.*

| SIP | Title | State, and where it goes next |
|-----|-------|--------|
| **SIP-0088** | Agent Runtime Modes (umbrella; runtime arc shipped 1.1–1.2) | stays accepted — children 0090 Phases 2–4 and 0091 untouched since the 2026-08-03 audit (`docs/plans/sip-promotion-audit-2026-08-03.md`); the Embodiment Runtime direction is drafted as `sips/proposed/SIP-Agent-Embodiment-Runtime.md` (2026-08-18). Neither the 1.9 nor the 2.0 plan set a target, so it is unplaced, pending the owner's decision on the runtime-mode family and duty work (`sips/PORTFOLIO.md` Q7, Q8) |
| **SIP-0090** | Agent Embodiment Substrate (Phase 1 shipped 1.2.0) | Phases 2+ — as above |
| **SIP-0091** | Duty Durability via Temporal | zero code — as above |
| **SIP-0092** | Implementation Plan Improvement — Typed Acceptance, Separated Authoring, and Plan Changes | stays accepted (M1 landed; M2 partial on 93.4; M3 unimplemented); **#1444 executes its `handle()` decomposition direction in 1.8**, re-authored against main |
| **SIP-0093** | Multi-Role Plan Authoring | stays accepted (93.4 + §5.8 merge rules 2–5 + two required tests remain); #194/#949/#950 at design review |
| **SIP-0101** | Cycle Replay Harness | stays accepted (minimum slice shipped in 1.5); its records are an input to the 1.8 scorecard's benchmark registry — a consumer, not a completion |
| **SIP-0102** | Ephemeral Application Sandbox (1.4 floor shipped as the v1.4.0 S-lane headline) | migration steps 3–7 open (in-cycle routing, clean-room verdicts, #306 retirement, golden-path validation); **#598's rendered packaging is a §4.2 consequence landing in 1.8's prelude**; step 5 is named absent by SIP-0108, whose clean-room indicators are unaskable until it lands |
| **SIP-0105** | Stack Blueprint Contract | stays accepted — the blueprint rewrite after #1131 open; **amended by #598 in 1.8** (the Dockerfile and nginx config become a rendering of the stack declaration) |
| **SIP-0109** | Campaign Orchestration | **the 2.0 headline**: accepted 2026-10-01 (rev 6); §18 steps 1–8 built; the 2.0 counted set registered 2026-10-04 (#1908). Its delivery ledger is in the SIP. Promotion at or after the 2.0 cut (`sips/PORTFOLIO.md` Q17) |
| **SIP-0110** | Cross-Cycle Memory | **the 2.2 headline**: accepted 2026-10-06 with revision 4, which moves Phase 1's proving workload to the campaign's proposal gate (§5b, #2096); its 2.1 part (the inert recall port) shipped as #2058. **Revision 6 (PR #2111) restores the cycle as Phase 1's unit:** every eligible cycle is observed, memory is supplied at four authoring seams (plan writing, build authoring, repair, proposal writing), and the proposal gate is where it is measured first, not its scope. **Phase 1 shipped in 2.2.0** (slices 1–4). The window's finding is no demonstrated useful benefit (§5h). At the cut the owner disabled the lesson, kept the mechanism and kept Phase 2 unplaced and gated. The next build-side experiment is the 2.3 plan's to place, and the memory entry points are placed in 2.3–2.5 (§5g). Its delivery ledger is in the SIP |

## Horizon: 2.x and 3.x (ruled 2026-10-04)

*The owner, 2026-10-04: the runtime-mode family and duty work "should go to a 3.x. We have a lot in the 2.x with cross-cycle memory, campaign self-write of features, etc." Each SIP named below records its placement in its own delivery ledger, and `sips/PORTFOLIO.md` is the cross-SIP view.*

**2.x: the squad evolves software autonomously, and is measured doing it.**

| release | headline | carries |
|---|---|---|
| 2.0 | Campaign (SIP-0109) | the counted set, registered 2026-10-04 (#1908) |
| 2.1 | stabilization, **shipped 2026-10-07** | the 2.0 set's findings; the optimization crew's enablers (#1940, #1956, #1959, #1960); the structure audit's defects and ground-clearing (#1982–#1991); the plan is PR #1955 |
| 2.2 | Cross-Cycle Memory (SIP-0110), **shipped 2026-10-11** | the line's **only** change to squad behaviour, beside #1708's auto tier and escalation queue; the plan is `docs/plans/2-2-0-plan.md` |
| 2.3 | stabilization; **the plan is `docs/plans/2-3-0-plan.md` (adopted 2026-10-11): TensorFold first, carried to the owner's G4 decision (#2229), with Qwen3.8-Flash-Next as a second candidate (#2230), then stabilization on the engine that ships** | the comms (#1977) and API contract (#1976) hardening; the structure audit's batch: orchestration out of `adapters/cycles` (#1992), a `stacks` package (#1993), the largest units split (#1994); **placed, dark (the owner's waiver):** SIP-0111's TensorFold v0.6.6 trial (S, G0 and G1, #2199) and, only if those gates pass, its adapter (#2200); **placed (SIP-0110 §5g, Q25):** the legacy agent store made dormant with its failures visible (#2174), chat's history reaching the agent, with session ownership checked (#2175), and the context-assembly port, inert (#2176) |
| 2.3.1 | patch: what the 2.3 cut found, fixed small, **shipped 2026-10-17** (`docs/plans/2-3-1-plan.md`) | **placed by the owner after the 2.3.0 cut:** the runtime's unused AMQP connection removed (#2322); a late answer updates the stored digest and can be an agent's (#2305, SIP-0109); the signature check accepts a declared query parameter, the smaller fix (#2378); two reads first, each fixed in 2.3.1 only where the read points: QA's view of the leave endpoint (#2297, moved to 2.4) and a patch-verification skip replacing a pass (#2381, fixed). **Ruled in:** a failed cycle no longer rolls up `accepted` (#2384, D2); the Next.js vitest config compiles a page's JSX (#2394, D4); a detail page spelled apart from its API is seeded by its parameter (#2398, D5) |
| 2.4 | two features, one per lane, **shipped 2026-10-23** (`docs/plans/2-4-0-cut-preregistration.md` §13): **Outcome Evaluation** (SIP-0113, accepted 2026-10-17) on the Spark lane and **Project Lifecycle Management** (SIP-0112, accepted 2026-10-17) on the MacBook lane (the owner's direction of 2026-10-17, PR #2401, §8). The plan, adopted 2026-10-17 (D1–D14 ruled), is `docs/plans/2-4-0-plan.md`: Outcome Evaluation's instruments first, its phase 2 conditional on their data, and if it moves, Project Lifecycle Management is the headline (D14); Project Lifecycle's brownfield and greenfield demonstrations, greenfield shipped at the cut (its G6) | **moved from 2.3 (2026-10-15, the owner):** Outcome Evaluation's reporting-only instruments and the request-profile taxonomy (#316), each after its SIP's design review; Verification Yield's risk-first instructions (#1966); the judgement steps it measures (#557, #949, #950) are not in 2.4, re-read at its cut (D10); **placed (SIP-0110 §5g, Q25):** memory entry points for chat and task assignment beside it (SIP-0110 Appendix A, epic #2173, #2177–#2183); **Project Lifecycle Management (proposed, PR #2401):** existing-product registration, discovery and the inherited baseline, two features across an outside contribution, and greenfield creation (its E.4.1–E.4.4 and E.4.6), meeting Outcome Evaluation at seven shared contracts; **placed by the owner on the 2.3 line:** #2395 (a Next.js plan's page-state tests the stack's vitest can't run, before the window) and #2297 (QA's empty-name case against a name in the path) |
| 2.5 | stabilization, **shipped 2026-10-30** (`docs/plans/2-5-0-cut-preregistration.md`), **2.5.1 shipped 2026-11-03** (the 2.6 plan's §0–§1a fixes); **the plan, adopted 2026-10-24** (D1–D11 ruled, D12 on 2026-10-28; one lane from 2026-10-28), is `docs/plans/2-5-0-plan.md`: a Campaign on a repository-backed Project (#2619), the yardstick re-cut once, and the hardening the 2.4 line found. **The claim narrowed by the owner on 2026-10-29:** not an accepted increment on a product whose in-cycle tests need its own dependencies (#2818) | **placed (SIP-0110 §5g):** the legacy per-agent LanceDB store retired, after a re-inventory, once its replacement ships and passes acceptance (#2184; its volumes are a compose change, made on the owner's OK), **shipped** (#2735) |
| 2.6 | **Project Goals and Backlog** (SIP-0115, the headline), **shipped 2026-11-07** | **the plan, adopted 2026-11-03,** is `docs/plans/2-6-0-plan.md`. It asks whether a multi-hour Campaign can run on a product the owner wants built. The proving Project is **battle-trainer** (D2, the owner, 2026-11-03), a Node product tested with vitest. A Project's goals and ordered backlog become records the crew and the owner work through, off the terminal (slices 1–5). The floor is SIP-0109's and SIP-0112's completion: an increment accepted on a product (Track A), recovery past a failure (B), unattended hours (C). The claim is a ladder of three rungs (§4). The strategy role ordering its own features waits for a later line (D5). Test-First's greenfield gate (#1978) is not in 2.6. **The TensorFold 1.x upgrade (#2230) is deferred to 3.x consideration** (the owner, 2026-10-30) |
| 2.6.1 | patch: what an operator meets first on 2.6.0, fixed small, **shipped 2026-11-07** (`docs/plans/2-6-1-plan.md`) | **placed by the owner after the 2.6.0 cut (2026-11-07):** console plugins cached by version (Continuum 1.0.3; #2958, #2959); the selected model engine comes back after a reboot (#2932, ask 1); a merged Caddyfile change takes effect on deploy (#2960); a criterion test that asserts nothing is shown against (#2933's prompt work); Home's "New Cycle" button works (#2909); the Signal view no longer stalls the runtime API (#2921, added by the owner). The owner moved #2949's remainder and D1 (a first-emission head pass refused to qa rather than abandoned at row 19) to 2.7 |
| 2.7 | stabilization, feature-free by rule, **shipped 2026-11-10** (the cut record: `docs/plans/verification-sets/2-7-0-cut-record.md`); **the plan, adopted 2026-11-08** (R1–R9 ruled by the owner), is `docs/plans/2-7-0-plan.md`: the 2.6 line's debts closed. A verdict says what happened (D1, #2933, and the page and criterion readers); a run survives a power loss, a reboot or a redelivered task (#2931, #2932); the overnight soak, scripted on `z_shelfnote`, is a release gate (#2495, #2892); an accepted product increment read end to end on `z_continuum` (#2827) | **one named exception (R2):** a merged contribution syncs its Project (#2862). **Moved to 2.8 (R1, R2):** #2287, #2421, #950, #2781, #2709's lifecycle operations and #2954, so SIP-0112 stays open. **Deferred (R5):** #2782, to the next evaluator cut. Expected: 25 of the 44 issues open at the plan, 20 by work and 5 administrative |
| 2.8 | **Game development: a squad develops and tests a Roblox game** (SIP-0116 Agent Skillsets, SIP-0117 Game Development Platform, SIP-0118 Game Development Capability Packs; the headline), **shipped 2026-11-18** | **the plan, adopted 2026-11-11** (#3051, after an outside review; the nine decisions ruled and the lanes reconciled), is `docs/plans/2-8-0-plan.md`. **The claim:** two consecutive increments of a private copy of Tower Ascension accepted on Studio play evidence, each criterion's named assertion executed and failing on the baseline and passing on the candidate, with a repair diagnostic labelled apart. A go, narrow or stop gate on the Studio adapter, each with its own cut evidence. **Rides along:** #2954, #2287, #2421. **Moved to 2.10 (decision 9):** #2709, #950, #2781 |
| 2.9 | **Stabilization, feature-free by rule: execution evidence a supervised Roblox Campaign can trust, an unattended worker that is safe, and faster plays**, **shipped 2026-11-28** (the cut record: `docs/plans/verification-sets/2-9-0-cut-record.md`) | **the plan, adopted 2026-11-26** (#3249, revision 3, after the owner's outside review of revision 1; rulings D1–D16), is `docs/plans/2-9-0-plan.md`. **The claim:** a recorded result says what ran, what failed and why; an abort, a cancel and a recovery behave deterministically; a dedicated worker plays with nobody at the Mac and never overrides a person; the median play is at least 20% faster on a matched set, or the record says why not. What a squad can be asked to build is unchanged. **Operational truth:** #3235, #3236, #3224, #3244, #3128, #3000, #3110. **Candidate evaluation:** #3200, #3182, #3240, #3243, #3230. **Unattended running and speed:** #3193, #3250. **Dependencies:** #3101, landed before the first live window. **Two lanes,** the Spark and the MacBook, split by host (the plan's §11). **To 2.10:** the game-development capabilities and the certification Campaign |
| 2.10 | **A supervised Campaign improves a playable Roblox game** (SIP-0117, SIP-0118, SIP-0109 and SIP-0110 amendments; the headline), **shipped 2026-12-08 with its claim not met** (the cut record: `docs/plans/verification-sets/2-10-0-cut-record.md`) | **the plan, adopted 2026-11-29** (#3308, revision 3, after the owner's outside review of revision 2; D1–D8 ruled as recommended), is `docs/plans/2-10-0-plan.md`. **Phase 0 opens the line:** the inference stack is qualified and compared (TensorFold 1.3.7 against 0.6.6 on the 27B, and Flash Next against the 27B on it; SIP-0111 §9o, #3310), and it ends at the decision on the engine and the model, which may keep the current stack. **Phase 0 ended on 2026-12-03:** neither candidate was eligible on its frozen recipe, and the owner kept the 27B on TensorFold 0.6.6 ("let's stick with 27b on 0.6.6; we can revisit later"; SIP-0111 §9z). The rest of the line runs on that stack. The MacBook lane builds the headline beside it. **The claim:** a supervised Campaign makes three consecutive useful improvements to a private copy of a Roblox game, at least two changing gameplay and one extending an earlier increment, each verified by play and replayed against the earlier increments' frozen criteria, with a seeded gameplay defect recovered and every attempt, return, repair, escalation and intervention on the record |
| 2.11 | **Stabilization, feature-free by rule, and the last release the lanes lead: the operator's crew is commissioned to run SquadOps and to build it**, **in progress** | **the plan, adopted 2026-12-10** (#3523, revision 8, after the owner's review of revision 5; D1–D11 and R1 ruled), is `docs/plans/2-11-0-plan.md`. **The claim:** the operator's crew operates SquadOps, improves it, verifies its improvements, recovers from failures and prepares the next release, and none of it needs a session led by a lane. **Three separate milestones:** the 2.11.0 release floor; commissioning complete; and the owner's authorization for the crew to lead 3.0. **It opens with a gap assessment** (#3531): one commissioning matrix across both repositories, ending at the owner's gate. The gate was passed on 2026-12-22. **Carried from 2.10:** the certification's third attempt, supervised by the crew, after the repair fixes (#3521, #3520, #3517, #3496, #3491). **Ruled hardening, an exception to the feature-free rule:** a deploy and rollback route that isn't a shell (#3532), the worker's lifecycle (#3533; its parts 4 to 6 left 2.11 by the owner's ruling of 2026-12-24), held-out material under a reviewing identity (#3534) and a reviewer's held-out play of a played product (#3535). **The groundwork for building SquadOps:** evidence readable without a shell (#3536), the engineering rules in the repository (#3537), an independent review bound to the exact commit (#3538) and a four-rung engineering ladder (#3539). **Shown by** exercises A to D and a final integrated demonstration (#3540), read against a graduation scorecard, and closed by a handover record (#3544). **Deferred to 3.x:** #3477's surface kind, #3462, and the Execution Mechanics Port beyond its size ratchet (#3542). **No further minor is led by the lanes:** a failed commissioning is remediated inside 2.11 |

**3.x: agents running continuously in the world (duty mode).** Deferred here by ruling, and placed by 3.0's plan:
- SIP-0088 Agent Runtime Modes (umbrella);
- SIP-0090 Embodiment, Phases 2–4;
- SIP-0091 Duty Durability (its engine re-decided at 3.0);
- Agent Embodiment Runtime;
- Capability-Backed Agents;
- the Duty Continuity ledger;
- the Continuum console's duty view;
- Edge Deployment;
- the duty-gated half of Comms Delivery Guarantees;
- the Nostromo idea's cross-domain phase.

## Proposals (Backlog)

### Post-1.0 Hardening (Deferred from 1.0 Scope)

| SIP | Title |
|-----|-------|
| (unnumbered) | API Contract Hardening |

### Unnumbered Drafts (filed, awaiting design review)

| SIP | Title |
|-----|-------|
| (unnumbered) | Verification Yield and Test Value (partly shipped in 2.0; delivery ledger in the SIP) |
| (unnumbered) | Campaign Self-Improvement and Test Bay Requirements (2.0 vision anchor) |
| (unnumbered) | Agent Comms Delivery Guarantees (was a "Campaign gate"; 2.0 shipped without it, on a Postgres outbox and sweep. Its trigger is to be restated: `sips/PORTFOLIO.md` Q9) |
| (unnumbered) | Edge Deployment Profile |
| (unnumbered) | Experiment Queue and Cycle Assessment |

### Legacy Proposals

| SIP | Title |
|-----|-------|
| SIP-0012 | Pattern-First Development Escalation Protocol |
| SIP-0013 | Extensibility & Customization Protocol |
| SIP-0016 | Human-Agent Hybrid Squad Operations |
| SIP-0018 | Enterprise Process CoE Enablement |
| SIP-0018-v2 | Squad Context Protocol |
| SIP-0023 | Domain Expert Architecture for Product Strategy |
| SIP-0028 | Hybrid Deployment Model (Multi-Environment) |

---

## Stats

*As of 2026-12-08 (v2.10.0):*

- **Framework version**: 2.10.0
- **SIPs** (2026-12-08, after the 2.10.0 sweep, which promoted none; unchanged since the 2.8.0 sweep, which promoted SIP-0116): 71 implemented, 16 accepted (SIP-0088, 0090–0093, 0101, 0102, 0105, 0109–0113, 0115, 0117, 0118), 34 deprecated, plus the unnumbered proposals indexed in `sips/PORTFOLIO.md`
- **Tests**: 10,000+ passing in the regression suite (all of `tests/unit`, #1316)
- **Python source**: ~109,000 lines measured 2026-09-17 (`src/` ~84,000 + `adapters/` ~25,000; ~168,000 test lines; ~144,000 lines of Markdown under `docs/` and `sips/`)
- **~6 months** from initial repo (2025-09-20) to 1.0.0 release (2026-03-10)
