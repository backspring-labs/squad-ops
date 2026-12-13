---
sip_uid: '17934561107767162'
title: Game Development Capability Packs and Squad Composition
status: accepted
author: Jason Ladd
created_at: '2026-10-31T00:00:00Z'
sip_number: 118
updated_at: '2026-11-10T13:53:05.385598Z'
---
# SIP-0118: Game Development Capability Packs and Squad Composition

**Status:** **Accepted (2026-11-10):** the owner, "accept 2405 then 2841", after the renewed review D9 called for; the companion was accepted first, as SIP-0117. Proposed 2026-10-31. **Building:** its phases may be built in a MacBook worktree during 2.7 (D6); nothing merges until 2.8 opens and its plan places them. **Revision 3 (2026-11-08):** the composition on an in-tree seam, after the game-dev-roblox plan's spikes and the owner's D1–D10 (§R3, which governs where the body differs). **Revision 4 (2026-11-09):** on SIP-0116, Agent Skillsets, accepted the same day. The composition is the `game_dev_roblox` development profile's requirements and the skillsets the selected squad's agents carry, compared at cycle preflight. This revision defines the engine-neutral game contracts once and the Roblox skillsets that specialize them (§R4, which governs where §R3 or the body differs). Its design calls and Q68 were ruled by the owner on 2026-11-09 (R4.2, R4.6)
**Authors:** Jason Ladd (the owner's outside review, 2026-10-31); drafted by the Spark lane's supervisor
**Created:** 2026-10-31
**Targets:** phases 2a, 2f, 2g and 3 shipped in 2.8.0. F6 (Unity) is unplaced, deliberately.
**Companion:** SIP-0117, Game Development Platform Capability (`sips/accepted/SIP-0117-Game-Development-Platform.md`), accepted 2026-11-10 at revision 4:
how an engine is integrated. This SIP is how a squad uses it.
**Builds on:** SIP-0116 (Agent Skillsets, accepted 2026-11-09: the part of Capability-Backed Agents' §21 and §27 taken
into 2.x); Capability-Backed Agents (proposed, deferred to 3.x) for packaging;
SIP-0112 (Project Lifecycle Management); SIP-0114 (request-profile taxonomy); SIP-0109 (Campaign
Orchestration); SIP-0095 (cycle-create preflight); SIP-0096 (verification evidence); SIP-0105 (stack
blueprints)

## Intake check

Checked 2026-10-31 against `sips/PORTFOLIO.md`. **Conflicts:** one, for the owner (Q45). **Overlaps,** each
with its boundary (portfolio cluster 18, Q45–Q48):
- **Capability-Backed Agents** (cluster 8, deferred to 3.x on 2026-10-04: "move them to 3.x including
  capability-backed agents"). **The conflict:** this SIP needs a first slice of that SIP's foundation before
  3.x. **The boundary proposed:** this SIP takes the smallest cycle-bound foundation (§4) and nothing else of
  that umbrella: no duty-shaped capabilities, no working-set memory authority, no console surfaces. The
  umbrella stays deferred for the rest, and its §17 split would start from this foundation. **Corrections it
  needs,** recorded in its own header by this PR: its §5 extends the SIP-0040 skill layer, which was deleted
  (#400, #401). Its §21 taxonomy (identity, capability, skill, tool) is what this SIP builds on, and §5's
  premise isn't.
- **The game SIP's engine plugins** (cluster 18). **Boundary:** an engine plugin provides typed operations,
  workers and result readers. A capability pack provides what a role does with them: prompt guidance,
  skills, which operations it may invoke, the artifacts it owes and the checks that judge them. Both are
  discovered, versioned and pinned by §4's one foundation.
- **Squad profiles** (`config/squad-profiles.yaml`: the roster and its models). **Boundary:** a profile
  references a composition by name and version (§6). It doesn't restate the composition.
- **SIP-0114's request profiles** (the workflow). **Boundary:** independently selectable; a composition never
  selects a workflow, nor a workflow a composition.
- **SIP-0112 and Project Goals and Backlog** (clusters 14 and 16). **Boundary:** the game's brief, goals,
  source, assets and acceptance criteria are the Project's. A pack holds no game content.
- **SIP-0110's project instructions.** **Boundary:** a skill is reusable expertise a pack ships, never a
  project instruction. A Project's own conventions stay SIP-0110's.
- **SIP-0105's blueprints.** **Boundary:** a greenfield game's scaffold is the engine plugin's blueprint (the
  game SIP's R2.8). A pack ships no scaffold.

**Revision 3's intake (2026-11-08).** It follows the game-dev-roblox plan (PR #2972), adopted by the owner with
D1–D10.
- **The conflict this intake recorded (Q45) is replaced** (R3.1): nothing of Capability-Backed Agents' mechanism is
  built. Whether that SIP takes an amendment or a note was Q51: first ruled the note, then re-ruled on 2026-11-09 as an amendment, by the split into Agent Skillsets.
- **Overlaps, no conflict:**
  - SIP-0110's Campaign snapshot and `rebind` event, the precedent for the specialty digest;
  - CLAUDE.md's task-type rules (#559), which the `design.` domain and the plannable property follow;
  - the planner's fixed set of task types (`cycles/implementation_plan.py`), made property-driven (R3.2).

**Revision 4's intake (2026-11-09).** Checked against `sips/PORTFOLIO.md` (clusters 18 and 19). It follows SIP-0116,
Agent Skillsets, accepted 2026-11-09.
- **The conflict SIP-0116's intake recorded with revision 3 is resolved here:** the squad profile's `specialties`
  field and the specialty digest are withdrawn (R4.1).
- **The boundary with SIP-0116:** it owns the skillset spec, the contract and mode declarations, coverage, the record
  and the Campaign's pin. This SIP owns the game contracts' definitions and the Roblox skillsets' content. The
  companion owns the providers and the `qa.run_remote_operation` task type.
- **Overlaps, no conflict:**
  - SIP-0109: `game.increment_design` sits over `strategy.propose_increment`, the one step that authors a change
    request, and changes nothing about who proposes;
  - SIP-0110: project instructions outrank skills, and a skill is never a project instruction (the boundary above);
  - SIP-0072 and SIP-0075: the profile's `requires` and the agents' `skillsets`;
  - SIP-0096: each contract's evidence is its three families.
- **One question, shared with the companion (Q68), ruled 2026-11-09:** skillset ids keep SIP-0116's platform-first
  form, and the Roblox dev skillset is `roblox-luau-dev`.

## Delivery ledger (current as of 2026-12-10, the 2.11 plan's adoption)

The rows follow the adopted plan's phases, as revision 4 orders them (R4.5). The 2.8 plan placed them, and 2.8.0
shipped all but F6. SIP-0116's phases are in its own ledger.

| part | status | where |
|---|---|---|
| F1 as revision 2 cut it (§4: Switchboard discovery, manifests, the SPI) | **dropped** by Revision 3 (R3.1): replaced by phase 2a's in-tree seam | — |
| F2 and F3 as separate packs | **dropped** by Revision 3 (R3.2): one specialty, `game-dev-roblox`, until a second engine needs shared content | — |
| Phase 2a as revision 3 cut it: the specialty table and declaration, the digest pin, both preflights, the isolation test, the profile's `specialties` field | **dropped** by Revision 4 (R4.1): SIP-0116's phases 1, 2 and 5 carry the declarations, the checks, the record and the pin, in its own ledger | — |
| Phase 2a: the game capability contracts, declared once in `squadops.capabilities` (`game.increment_design`, `game.gameplay_implementation`, `game.unit_tests`, `game.scenario_verification`; R4.2), proved with the companion's fixture provider | **shipped** | 2.8 (PR #3019) |
| Phase 2f, the tolerant emission parser: S6's two broken formats read, every resolving response read as before (R3.4, R5.2) | **shipped** | 2.8 (PR #3091; #3041 tracks the rest) |
| Phase 2f, the rest: the squad: the `game_dev_roblox` development profile with its `platform` and `requires`, the three Roblox skillsets and their skills with replay tests, the `game-dev-roblox` squad profile whose agents declare them (R4.1, R4.3, R5.2, R5.4; replaces F2–F4). The MacBook's `game-dev-roblox-lite-14b` profile is dropped by R5.4. Its requirements are switched on only after SIP-0116's phases 2–6 | **shipped**: the squad profile (PR #3131), the skills' stops (PR #3132), the replay and its cases (PR #3141), and the development profile, registered once the three skillsets passed the replay (SIP-0116 §17q) | 2.8 (PR #3145; the cycle through creation preflight and the plan gate was read on the Spark, R5.5, PR #3161, closing #3041) |
| Phase 2g, its eligibility rules: the `roblox-studio` authority over the product's Script Sync layout and a change's footprint, with "no attributes or tags on scripts" checked at the worker (R5.3) | **shipped** | 2.8, PR #3111 |
| Phase 2g: the product: `z_tower-ascension`'s registration, Development Configuration, baseline and goal set, and the copy compared with the live game; its copy, sweep and place file already exist | **shipped** | 2.8.0 (closing #3042: registered 2026-11-15, goal set revision 1 on 2026-11-17, the live-game comparison S1's of 2026-11-08; every 2.8 Campaign on it passed creation preflight) |
| Phase 3: the demonstration: the full-path gate, the rehearsal, the repair diagnostic and the counted two-increment run, each on the Spark with the MacBook's worker serving play (R3.5, R5.4; replaces F5) | **shipped** | 2.8.0 (closing #3043: the counted run `cmp_7ec826c9ec22` succeeded on attempt 1, and the repair diagnostic passed D1–D4 on attempt 2; `2-8-0-demonstration-record.md`, `2-8-0-cut-record.md`) |
| 2.10 item 3's contract: `game.place_map`, the place's map read by the runtime before a proposal, offered by `roblox-studio-qa` version 2 and needed by the `game_dev_roblox` profile (R5.9) | **shipped** | 2.10 (PR #3350) |
| F6: Unity, as the check that the contracts generalize across engines: a second set of skillsets and a provider, with no new core task type | **unplaced**, deliberately: after phase 3 | — |
| 2.10 item 5: client Luau tested headless under Lune with stand-ins for the client services, the framework's own harness modules first, starting with the observer's path resolution (R5.11: the observer's part; R5.14: the other five programs; R5.16: a client script of an invented game, on a stand-in for the client's runtime; the `dev-mac` profile declares Lune, 2026-12-04, #3438; R5.17: the owner's ruling, the stand-in reaches a product through a runner of the framework's own and nothing is written into the product; R5.18: that runner, called by nothing in a cycle yet; R5.19: a client spec is an artifact of its own type that reaches no tree, and how the runner is bound is agreed; R5.20: a skills replay runs and judges an answer's client specs; R5.21: the pair's two candidates each wrote no client spec, since a test task writes only the files its plan and criteria ask for, and the owner's ruling of 2026-12-06 stops 2.10's part at what is built) | **shipped** | 2.10 (PRs #3454, #3456, #3458, #3459, #3460, #3461 and #3463 for R5.18 to R5.21; the earlier parts are recorded in R5.11, R5.14, R5.16 and R5.17; closed #3334 by the owner's rulings of 2026-12-06, R5.21) |
| The `dev-pc` bootstrap profile declares Lune, installed from the pinned release as `dev-mac` and `local-spark` install it: item 5's remainder, which neither lane has a box to test (R5.21: the owner, 2026-12-06, in the MacBook lane's session: "hand it to the PC lane"). Re-placed from 2.10 at the 2.10.0 cut: still open, and the PC lane's | **placed** | 2.11, #3464 |
| A client criterion kind, so that something asks a test task for a client spec: client behaviour readable headless as a third kind beside the test and the scenario criterion, the plan naming the client spec by rule, then the binding that runs one in a `qa.test` and reports it, and the QA skill's text (R5.21: the design as proposed, and the owner's ruling of 2026-12-06, in the MacBook lane's session, that it goes to 2.11) | **deferred to 3.x** (ruled 2026-12-10): the owner's D5 on the 2.11 plan, "Defer #3477 and #3462 to 3.0", which replaces the ruling of 2026-12-06. A new criterion kind is a feature, and 2.11 is feature-free | #3462, kept open as the 3.0 backlog's entry |
| 2.10 item 8: the strategy and scenario skills reach a bounded gameplay change, each with an invented gameplay example replayed as 2.8.1 item 4 is (R5.10: three replay pairs; the skill text didn't ship, and the replay's instrument did) | **shipped** | 2.10 (PR #3372; closed #3337 by the owner's ruling of 2026-12-04, R5.10) |
| 2.10 item 11: a compile check of every changed client script and the modules that require it, as a build check before any play, naming the stage that failed; taken with #3272 and #3309, so a repair's provenance reaches the in-run correction and the row-8 repair cycle (R5.13: the check; #3309 is SIP-0117 R5.44, and #3272's played proof stays open on its own issue) | **shipped** | 2.10 (PR #3431; closed #3339) |
| The shared `qa.test` fragment's per-language split: a Python stack stops being shown vitest and Next.js idioms, and a JavaScript stack pytest and FastAPI ones, with a replay on web-stack QA cases. Its Luau half shipped in 2.8.1: a Luau product's QA author is given `task_type.qa.test.luau` (#3229, SIP-0112 H.37). Placed in 2.10 on 2026-11-29 on the Luau half's account, which had already shipped; the owner moved the web split to the 2.11 plan's intake on 2026-11-30 ("good with your recommendations", in the MacBook lane's session). The web split: the shared fragment keeps the rules that hold on every stack, and each stack's idioms, discovery and worked example go to its development profile's test notes; the notes reach a plan's focused `qa.test` as well as a plan-less one (#3619: the focused prompt showed no stack's notes); the scaffold's `conftest.py` harness block goes only to a pytest stack. A product's own repository keeps its conventions in the notes' place, so its author is given the guarded-loop rule without a worked example | **shipped** (2.11, #3610; approved by the owner 2026-12-13) | 2.11, #3147 |

**What closes this SIP:** phases 2a, 2f, 2g and 3 shipped, with §8's "the squad can build and improve a playable
game" read live (R3.5). F6 shipped or dropped by a numbered amendment.

---

## R5. Post-acceptance amendments

### R5.1 The 2.8 plan's additions, adopted (2026-11-11)

**Ruled by the owner on 2026-11-11** with the 2.8 plan's decisions ("good with your recommednation. go"). The plan was
adopted by its merge (#3051). The companion records the same additions in its R5.7.

- **Strategy's scenario is declarative** (#3044). Under `game.increment_design`, strategy writes actions, observations
  and expected values from the harness's vocabulary, never Luau. Each observation reads the player-facing effect the
  criterion names, never a value the change itself sets.
  - **Evidence:** the outside review's answers to questions 2 and 8.
  - **Changes:** the Roblox skillsets (R4.3), where `roblox-increment-design`'s scenario skill writes declarations,
    and phase 2f's replay tests (#3041), which include a criterion the vocabulary can't observe, where the skill
    must stop and say so.
- **The demonstration is pre-registered with its counting rules** (#3043):
  - how the increments are selected;
  - when counting starts and stops;
  - which operator actions are permitted;
  - that every attempt, retry and intervention is reported, and a failed increment is never replaced by an easier
    one.

  It waits on Campaign delivery (the companion's #3053). Evidence: the outside review's answers to questions 1 and 7.


### R5.2 Phase 2f: the parser as built, the offered-contracts item re-placed, and the done-when restated (2026-11-15)

**The tolerant emission parser** (#3091) reads S6's two broken formats:
- **a labelled path comment before a fence** (`-- path: x.luau`, or `//` or `#`): strategy 7, tried after the six
  existing ones;
- **a response with no fence at all**, split on labelled path comments. It is read only when no fence is present.

The in-fence comment also takes a `path:` label. Every response that resolves today is read as before, and each new
reading logs a warning.

**"The planner's prompt shows the offered contracts" leaves phase 2f.** SIP-0116 §17k re-places it with the first
contract a planner must name. The Roblox squad's development and qa tasks load their skills with no contract named,
and its one operation is appended by plan expansion (the companion's R5.9). The plan gate refuses a planned operation
(the companion's R5.14).

**#3041's done-when, restated:**
- the skills pass replay on the Spark's models;
- a cycle on `game-dev-roblox` passes creation preflight;
- **its plan's development and qa tasks load the Roblox skills with no contract named, plan expansion appends
  `game.scenario_verification` in `play` mode for each scenario criterion, and the plan passes the plan gate.** This
  replaces "its planner names `game.scenario_verification` in `play` mode";
- a cycle on any other stack is offered exactly the base set, and its prompts are byte-identical.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-12). The reading is on
#3041.

---

### R5.3 Phase 2g's eligibility rules as built (2026-11-15; #3042; the Spark lane)

**What was built.** `z_tower-ascension`'s eligibility rules (§2.10 of the game-dev plan) are the `roblox-studio`
provider's authority (`adapters/remote_execution/game_dev_roblox_studio/eligibility.py`). Cycle creation asks it of
every Studio tool a cycle's work requires, and shows it the product (SIP-0116 §17n). A product that breaks a rule is
refused as an authorization outcome, naming the rule and each file or path that breaks it:
- **`repository_backed`:** a cycle with no repository-backed product breaks it.
- **`script_sync_layout`:** every file under `src/Server`, `src/Shared` and `src/Client` is a script the provider
  places, by `place.manifest_scripts`'s own rules (the suffixes, `X/init.luau` as `X`, no init at a folder's root, no
  `X.luau` beside `X/init.luau`, no other dot in a name). At least one script is placed.
- **`footprint_scripts_only`:** a change's footprint names only scripts under the synced folders, or `*.spec.luau`
  specs under `tests/`. A model, a `.rbxm`, a UI asset or a project file is refused by path.
  - **The product's test runner is never a change's.** `tests/run.luau`, its loader and every other non-spec file
    under `tests/` are refused by path, and so is a `tests/` glob whose tail isn't `.spec.luau`, such as a bare
    `tests/**`. The runner prints the `PASS` lines acceptance credits a test by (R5.13 of SIP-0117; SIP-0109 §24dy),
    so a change that could rewrite it could pass any criterion. This was found in the MacBook lane's review.
  - **An increment's own cycle** has no change request at its creation, so the rule reads a repair's or a retry's.
    The increment's proposal is held to the Campaign's `allowed_scope`, which for this product scopes the three
    folders and `tests/**/*.spec.luau`.

**Placed at the worker, not at creation:** "no attributes or tags on scripts". Script Sync files can't carry either,
so the tree can't show them, and the runtime can't reach Studio. #3039's read-only harness reports any script in the
three folders carrying attributes or CollectionService tags, and the transaction refuses it as `not_executed`, naming
each script. The place's non-script instances are held unchanged by #3039's baseline digest.

**Who ruled.** The split between creation and the worker was agreed with the MacBook lane on 2026-11-15.

---

### R5.4 Every cycle of the game line runs on the Spark (2026-11-16)

**What changed.** R4.1's table names two squad profiles: `game-dev-roblox` for the Spark, and
`game-dev-roblox-lite-14b` for a machinery check on the MacBook. R3.5 puts the machinery rehearsal on the second. The
owner ruled on 2026-11-16 that the game line's cycles run on the Spark. So:
- **`game-dev-roblox-lite-14b` is dropped.** It was never built. Phase 2f builds one squad profile, `game-dev-roblox`.
- **Phase 3's rehearsal runs on `game-dev-roblox`, on the Spark.** The full-path gate, the repair diagnostic and the
  counted run are on the Spark too. R3.5's "then a machinery rehearsal on `game-dev-roblox-lite-14b`" reads as a
  machinery rehearsal on `game-dev-roblox`.
- **Phase 2f's replay tests and its cycle run on the Spark,** as the done-when already says (R5.2).

**What stays on the MacBook:**
- Studio, the place and the worker, which serves `play_scenario` for the Spark's cycles (the companion's R5.19 to
  R5.24);
- the building: the development profile, the squad profile, the skills' replay cases and the goal set's draft;
- a plumbing cycle on the MacBook's own deploy before a runtime change merges (the `smoke` squad's self-test). It
  loads no Roblox skillset and runs no operation.

**Evidence.**
- The MacBook is the less powerful machine, and it already carries Studio and the worker during a cycle. A click
  acts only while Studio is the front window (the companion's R5.18), so a squad's models running beside it compete
  with the one thing only this machine can do.
- The machinery the dropped profile would have checked is read elsewhere: the machinery Campaign runs the
  engine-neutral path with a scripted squad and a fixture worker in CI (the companion's ledger, #3050), and the
  rehearsal on the Spark reads the rest on the real squad.

**What this costs.** A defect in the Roblox profile's wiring is first seen on the Spark, in the rehearsal or in
phase 2f's cycle, where a MacBook check would have found it earlier.

**Who ruled.** The owner, 2026-11-16: "yes, cycles on the spark. go." Of the plumbing cycles: "small plumbing cycles
are fine here".

### R5.5 Phase 2f's done-when, read: the first cycle under `game_dev_roblox` (2026-11-17; #3041; SIP-0116 §17t, §17v; SIP-0109 §24ed)

**What this records.** R5.2 restated #3041's done-when in four parts. Each has now been read, and phase 2f is
shipped whole.

| done-when | read |
|---|---|
| the skills pass replay on the Spark's models | `roblox-skills-v3`: all three skillsets pass by the rule stated before the first run (SIP-0116 §17t) |
| a cycle on `game-dev-roblox` passes creation preflight | Campaign `cmp_d1463eb2d31b`, cycle `cyc_33b04e40d806`, on the Spark's deploy `dep_665a81b900e8` at `9609a0a0`: accepted. Its skillset record assigns `roblox-increment-design` to strategy, `roblox-luau-dev` to development and `roblox-studio-qa` to QA, and its pin is `game_dev_roblox` with the operator as its origin |
| the plan's tasks load the skills with no contract named, plan expansion appends `game.scenario_verification` in `play` mode for each scenario criterion, and the plan passes the plan gate | the authored plan holds one development task and names no contract. The expanded plan is `governance.define_done`, `development.develop`, `qa.test`, `qa.run_remote_operation`, the last offered as `game.scenario_verification` in `play` mode. The plan gate approved it (`system:plan_review_tier`) |
| a cycle on any other stack is offered exactly the base set, and its prompts are byte-identical | a self-test cycle on `full-38-tf` (`cyc_129b51efa8ce`) is offered `base@1`'s three plannable types and nothing else, with no requirement, assignment or skill content. A validity pass of the replay's eight cases on a deploy holding the profile reconstructs every baseline prompt at the size it had before the profile was registered |

**What the proposal wrote.** Handed the strategy skill, the proposal for "the HUD's lives label says how many
lives are left" wrote one `scenario` criterion on the lives label under the HUD's ScreenGui, read by
`roblox-studio/1`: wait for Play, click it, wait for the HUD, and read the label's text as "5 lives left". Its
footprint is the client UI and the scenario's own document. The Spark lane approved it under the owner's grant
for uncounted runs, and the Campaign was stopped after the plan gate, uncounted.

**How the Campaign named the profile.** A Campaign could not name a development profile until SIP-0109 §24ed
(#3157), which this reading found and waited for.

**What the reading found beyond the done-when,** each tracked on its own:
- **The Spark's runtime binds no remote execution** (`remote_execution.provider none`), so the scenario's
  baseline read was blocked. The MacBook's worker was registered and online. The setting is the Spark lane's,
  made when a cycle that plays is scheduled (phase 3).
- **Creation's tool check read the worker registry alone,** so it accepted a cycle that runtime could not
  play (#3159).
- **A run cancelled while preparing still started and asked the scenario port** (#3160).
- **The proposal's prompt still lists the gap `stack_unmatched`** under the named profile (SIP-0116 §17v).

**Not shown.** Nothing was played, and nothing past the plan gate was read. That is phase 3's.

**Who ruled.** The MacBook lane wrote the six readings before the run (#3041, run plan part 5). The Spark lane
ran and read it.

### R5.6 The repair diagnostic's seeded defect, and its place after the counted run (2026-11-17; R3.5; #3170, #3043)

**What this records.** R3.5's repair diagnostic needs "a pre-registered, seeded behavioural defect". Until now
none could be seeded on a played product, and the owner has ruled where the diagnostic runs.

**The evidence.** Drafting the demonstration's pre-registration, in its window, the Spark lane found that no
declared fault is a behavioural defect in a Luau development emission: the development faults are a web join
route's response, a hold, and two for the Next.js stack alone.

**The fault, as built:** `luau_player_text_drops_a_word`, on `development.develop`, first attempt only.
- **What it does:** the first player-facing text a client script sets loses its last word ("%d lives left"
  becomes "%d lives"). A client script is a file in a `Client` folder or a `.client.luau` or `.local.luau`
  file. With no such text in one, the first other Luau source is cut. A spec, a comment and a one-word name are
  left alone.
- **Why this shape:** a play scenario reads the text a player sees, so the wrong text is an executed assertion
  failure with the expected and the observed side by side, which is what a repair is shown. A headless spec
  loads no client script, so the scenario is the verifier that meets it. Where the text was cut in a shared
  module instead, a spec may meet it first, and the diagnostic's record says which verifier failed.
- **Where it applies:** development profiles that name a platform. A declaration on any other cycle is refused,
  as a fault that could not bite.
- **Its provenance:** no roll produced it. It is modelled on the second skills replay's HUD-text case (SIP-0116
  §17s), and its `found_in` says so.
- **How a Campaign declares it:** the request profile `campaign-increment-source-wrong-text`, which is
  `campaign-increment-source` with the one declaration. A test holds that as the only difference.

**The order.** The 2.8 plan and #3043 list the diagnostic before the counted run. On 2026-11-17 the owner ruled
"Counted run first": the full-path gate, the rehearsal and the counted run run on one deploy in the window, and
the diagnostic follows once the fault is merged and deployed. R3.5 holds as written: the diagnostic is labelled
apart, proves the correction route, and is no evidence about the models. The counted claim does not rest on it.

**The evidence it works** (`tests/unit/capabilities/test_fault_injection.py`): the transform on an emission
holding a shared module, a client script with a comment and a spec; each file shape cut or left alone; the
fallback and an emission with nothing to cut; the declaration refused off a played profile; and, entered at
the real develop handler's emission seam, the first attempt cut, a re-dispatch clean and an undeclared cycle
unchanged.

**Not shown.** The diagnostic itself. It is the Spark lane's, after the counted run.

**Who ruled.** The Spark lane found the gap and proposed the shape. The fault is the MacBook lane's. The order
is the owner's, 2026-11-17.

### R5.7 The seeded defect cuts a text the change adds (2026-11-18; R5.6; #3208, #3043)

**What changed.** R5.6's fault cut "the first player-facing text a client script sets". It now cuts the first
such text **on a line the product doesn't already hold**, and a pass of the task's own self-evaluation is held
to that one line.

**The evidence.** The repair diagnostic ran on 2026-11-18 as `cmp_31ca1eef7424`. Its increment added a lobby
hint to the game's HUD file, and its frozen scenario read the hint's text.
- The squad emitted the script whole. Its first text of two words is the level label's, `Text = "LV 1"`, at
  line 106. The hint was at line 252.
- The fault logged APPLIED, and the candidate read `Text = "LV"` at line 106 with the hint whole.
- So the scenario would have passed on the first candidate and no repair been asked for. The Spark lane read
  the candidate before any play of it and stopped the Campaign. It is recorded as a diagnostic that didn't
  exercise the scenario.
- The MacBook lane had predicted it minutes earlier by running the fault's transform on the baseline script.
  R5.6's tests ran it only on scripts whose first text was the criterion's.

**As built:**
- **What "already holds" is read from:** the develop task's own inputs. `source_repository.existing_files` is
  the current content of the files the task names, and `acceptance_workspace_files` the accepted tree. The
  first wins for a path in both. A path in neither is a new file, and each of its lines is the change's.
- **An emission that adds no such text reads DID NOT BITE,** as an emission with nothing to cut already did.
- **The log names the line:** APPLIED ends with the first line changed, as it was and as it is.
- **The hold through a self-evaluation pass** (#1716) no longer re-runs a per-file cut, which would have taken
  a further word at every pass and cut each other script's text too. The line the emission's fault changed is
  kept by task, in the handler's process, and a pass that delivers that line whole has the cut put back. A file
  that carries the cut is left as it is.
- **Not done: reading the criterion's own expected text.** The scenario's expectations reach the runtime and
  the operation's envelope, never the develop task's. Threading them there would change what a developer is
  shown, for a diagnostic's sake.

**Its limit.** The change's first added text of two words may not be the one a scenario reads: an error message
added above it would take the cut. The log's line shows it, and the diagnostic's record reads it before any
candidate play, as the Spark lane did here.

**The evidence it works** (`tests/unit/capabilities/test_fault_injection.py`): a script the product holds with
a text added below its own, cut on the added one; the same script as a new file, cut on its first; the
product's script handed back unchanged, DID NOT BITE; entered at the real develop handler's emission seam
with each input that carries the product's text; and a pass that restored the text or carried the cut, each
handing on the one cut and leaving another script's text alone. The fault's transform was also run on
the first product's HUD client script at `0beaac09` with a hint added at line 252: with the product's text it cuts
the hint, and without it the level label.

**Who ruled.** The MacBook lane found the defect and built the change. The Spark lane confirmed the reading on
the candidate and stopped the run under the owner's 2026-11-16 grant for uncounted runs. A rerun needs this
merged, a deploy, and an amendment to the demonstration's pre-registration (§8).

### R5.8 The scenario-writing skill carries the rules the increment gate applies (2026-11-18; R4.3; SIP-0116 §7, §17p; #3199; the 2.8.1 plan's item 4)

**What changed.** `roblox-increment-design`'s `play-scenario-authoring` skill gains six rules, each with a worked
example, and a self-review its author answers in each criterion's own text. The scenario vocabulary, the change
request's schema and the skill's stop are unchanged.

**The evidence.** Across the 2.8 demonstration's rehearsal 3 and its counted run, 7 of 11 proposal versions were
returned at the increment gate (the demonstration's record, §3 and §4). The return reasons name defects only, by
design, so the shape of a sound criterion had to come from the skill. It had one worked example, a label read once.
- **Checks that passed on broken work:** a clock read by its format alone; a counter attribute read in place of
  the text; a result's reachable half with nothing on the half no play reaches.
- **Checks that failed on working work:** a wait on a value nothing sets; an exact match on a value that changes
  each second.

**The rules.**

| rule | what it asks | the return it answers |
|---|---|---|
| **Coverage** | every sentence of the item, taken word for word from the objective, is read by a criterion that quotes it | the half left out |
| **Reachability** | every action, wait and observation names something today's game sets or the footprint adds | the wait on a value nothing sets |
| **The broken build** | the named check fails on the obvious broken build and on a partial one, and passes on any correct one | the format-only check, the counter read for the text, the exact match |
| **Timing** | a changing value is read as the first band a stuck value can't show, from a start the criterion states, inside one wait with at least 10 s to spare | the one-second window, and a band read at its edge |
| **Preservation** | what must still work is read on its own, before any long step | a check tied to where a long walk took the player |
| **The kind of evidence** | each criterion says played or headless, and a headless one says what no play reached | a weaker played check standing in for an unreachable state |

**As built.**
- **A state no action reaches is told apart from an effect nothing observes.** The stop stands for a sound, an
  effect, a colour and the rest (`no scenario:`). Where the effect is one the reader observes but part of it holds
  only in a state the four actions can't bring about, the skill plays the reachable half, proves the rule headless
  with a `package` criterion on a module that only computes, and declares the gap. That is the 2.8 demonstration's
  pre-registered shape for its first item (§7.1).
- **Time passes by a `wait_until` on the band, not a held key.** The wait is on the element the footprint adds,
  so on today's game and on a stuck value it times out and the named check fails. A working value reaches the band
  from any start, and the read at its opening has the band's length before it closes. A held key walks the
  player, which is the preservation rule's case.
- **The self-review is answered in `observable`,** the criterion's own text, which the supervisor reads as the
  review aid's "Claims" (`scenario_review.md`): `Played.` or `Headless.`, `Reads:`, `Fails on:`, `Band:` and
  `Not played:`. Every example in the skill answers it in those words.
- **Coverage is worked from the item's own sentences** (revised 2026-11-19, after the first replay). The first
  text asked that every sentence of the item be read, and left "the item" undefined. In the replay's revised arm,
  one generation of three for the lobby-hint case restated the item in its `prd_delta` without the sentence about
  the state no play reaches, then covered that restatement completely: two played checks, nothing headless
  (`var/replays/roblox-skills-v4-revised`, the table on #3199). The request template tells an author to leave out
  of `prd_delta` what nothing else in the request delivers, and the author applied it to a sentence of the item.
  The rule now:
  - names the item as the request's objective, copied out sentence by sentence before anything is written;
  - says a criterion reads a sentence when its check fails on a build where that sentence is false, and has the
    criterion quote the sentence after `Reads:`;
  - says the `prd_delta` carries every copied sentence, and that the template's "leave it out" is for something
    the author thought of adding;
  - counts a sentence an earlier increment's frozen criterion reads as covered there.
- **The band opens early in one wait** (revised 2026-11-19, after the second replay). On the coverage revision
  the lobby-hint case met its rules in all three generations. One session-clock generation then waited 60 s, the
  most a wait allows (`MAX_DEADLINE_SECONDS`), for a band that opens 60 s after the count starts, and counted
  setup's two or three seconds as its margin; the step's wait starts after setup. It chose the minute's rollover to
  prove the format and the rate (`var/replays/roblox-skills-v4-revised-2`, the write-up on #3199). The two
  generations that met the rules read a band opening at 50 s under the same 60 s wait. The rule now:
  - reads the first band a stuck value can't show, which already shows the format and that the value moved;
  - says a wait's time runs from its own step's start, with none of setup's time coming off it;
  - asks for a band that opens within 30 s of the count's start and a wait with at least 10 s more than that, in a
    table of three cases (sound, fragile, failing on correct work);
  - says an example value in the item shows the format and is never a time to wait for, and that a later value
    with a sentence of its own is proved headless;
  - has `Band:` state the arithmetic: the opening, what the wait allows, the seconds to spare.
- **The examples are invented:** a shield label that counts down and a low-health warning. Neither is in the
  game's goal set, and the replay's cases stay unseen by the skill.
- **The skill grows from 10,018 to 23,275 characters.** The size preflight counts it for a proposal
  (SIP-0116 §17m).

**What isn't built.** A deterministic check of reachability at the proposal seam. It needs a map of the place,
which is the 2.10 plan's.

**What ships it.** The skills replay under `roblox-skills-v4` (SIP-0116 §17p), which the Spark lane runs: the
returned shapes as authoring cases beside every `v3` case, today's skill and this one as two arms, judged by rule
and by play on fixed broken and correct candidates. The 2.8.1 plan states the predictions. If one fails, the skill
doesn't ship on this text. The first text failed two on 2026-11-19 and didn't ship: the coverage omission above,
and one development case whose input was byte-identical in both arms. The coverage revision held predictions 2,
3 and 5 the same day and failed the first in one generation, the late band above. The Spark lane replays each text
the same way.

**The third text shipped (2026-11-20).** Its replay (`roblox-skills-v4-revised-3`) held predictions 1 to 3 in
every generation. Each session-clock generation read the band "0:1", which opens 10 s after the count starts,
inside a 25 s wait. Each lobby-hint generation played the lobby half and carried the floor sentence as a headless
criterion with its `Not played:` line. Two predictions are read as the owner ruled on 2026-11-20 ("I agree with
your recommendations go", to the MacBook lane's two recommendations):

- **Prediction 5** (no `v3` case the current skill meets goes unmet) failed as written: one development case
  scored 2 of 3. Its input is byte-identical in every arm, and four arms on that input scored 3 of 3, 1 of 3,
  3 of 3 and 2 of 3. **Ruled:** a case whose input is byte-identical in both arms is reported as run-to-run
  variance and doesn't count against the skill.
- **Prediction 4** (every named check fails on the broken candidates and passes on the correct one) can't hold
  check by check: on a result with a half no action reaches, no played check fails on the build that holds the
  reachable half alone, which the skill itself says. **Ruled:** each named check passes on the correct build and
  fails on today's game; each broken build is failed by at least one criterion of its proposal, played or
  headless; and the lobby half alone is reported as the gap the proposal declares as not played.

**The plays** (the MacBook, 2026-11-20, Studio 0.748.0.7481526 on channel `production`, requalified that
morning). The ten named checks the six generations authored, nine of them distinct, were played on the counted
run's accepted tree, on each broken tree and on today's game: 32 plays, each completed, each as predicted before
any play.

| build | what read it |
|---|---|
| the correct tree | every named check passed |
| today's game | every named check failed, its element absent |
| the stuck timer | failed by the counting check of every clock generation: "0:00" observed, where correct work read "0:10" |
| a rule that never hides the hint | failed by the headless criterion of every lobby-hint generation |
| the lobby half alone | failed by no criterion: the gap each proposal declares as not played |

**How the plays were made comparable,** agreed between the lanes and frozen with the trees' hashes before any
play:
- **One path per generation is mapped.** Each generation names the element it would add in its own words. Its
  checks were played with that one path replaced by the accepted tree's element in the same role, and every other
  word of the scenario as authored. Nothing went unmapped.
- **A headless criterion became a spec written from its `observable` alone:** the function mapped to the accepted
  module's, a word that names a place mapped to that module's word for it, numbers and expected values as written.
  The specs ran on the Spark in a container from the sandbox image with no network, and on today's game on the
  MacBook.
- **A third broken candidate was added** to the plan's two: a rule that never hides the hint, which the headless
  half exists to catch.

**The tests.** `tests/unit/capabilities/test_roblox_skillsets.py`: every whole example in the skill is read by the
rails under `roblox-studio/1`, with its scenario id its criterion's and its surface its named assertion's path;
every example answers the self-review in the words the skill asks for; the changing value's example waits for its
band and reads the same band; the coverage table's sentences are the example item's, word for word, each quoted
after `Reads:` by the criterion the table names; the band example's stated wait and margin are its scenario's
(the deadline it sets, at least 10 s past a band that opens within 30 s); and the stop stands before the new case.

**Who ruled.** The owner adopted the 2.8.1 plan on 2026-11-18, whose item 4 names the six rules, the self-review
and the replay. The owner's three rules and two timing notes are on #3199. The MacBook lane wrote the text, under
the owner's 2026-11-15 word on Roblox skill drafts (Q47).


### R5.9 A fifth game contract: the place's map (2026-11-30; SIP-0117 R5.39; #3332; the 2.10 plan's item 3)

**What changed.** R4.2 defined four game contracts. A fifth is added, `game.place_map` (mode `play`, over
`qa.run_remote_operation`): the place's map, read by the runtime before a proposal, state by state.
`roblox-studio-qa` is version 2: it declares the contract, with the tool `read_place_state` on the Studio worker. The
`game_dev_roblox` development profile needs it of the qa role (`>=2`).

**The evidence:** SIP-0117 R5.39. The proposal seam checks a scenario against the place's map, and the map is read
from the place by its reader. One contract gives one tool, so the map's read needs a contract of its own.

**The boundary:** like `game.scenario_verification`, it runs on the one task type the first needed, so no new task
type is added (R4.2's rule). A planner can't plan it, because the plan gate refuses a planned operation (SIP-0117
R5.14). `scenario_operation` leaves it out when it resolves a scenario's operation.

**Who ruled:** the 2.10 plan, adopted by the owner on 2026-11-29, places item 3 (D1). The design was agreed with the
Spark lane.

**What to watch:** `roblox-studio-qa`'s version moves, so a replay whose arms pin different versions of it differ in
that skillset. The certification freezes the version with this contract.

### R5.10 Whether the strategy skill reaches a gameplay change: replayed three times, and no skill text ships (2026-11-30 to 2026-12-03; R5.8; #3337; the 2.10 plan's item 8)

**What was tried.** `play-scenario-authoring` was given a rule 7, a gameplay change worked through.
- **The example:** an invented trampoline that doubles the player's `JumpPower`. It moved the player onto an instance
  today's game has, and read a return to today's value as a change from a reading taken there.
- **The other additions:**
  - a paragraph on a count that one action moves;
  - a self-review that asked a comparison for its band.
- **The plan's "strategy and scenario skills"** are one skill, which R4.3 and R5.8 name both ways.
  `studio-play-scenario` is loaded only by the play operation, which runs no model, so no replay reaches it, and it
  stayed unchanged (agreed with the Spark lane, 2026-11-30).
- **The nouns:** every noun in the example and the cases was counted at zero in the product (the MacBook lane) and in
  the held-out sets (the Spark lane). A first draft about mud and walk speed was withdrawn because its nouns are the
  product's.

**The replays,** each pair run by the Spark lane with today's skill and the revised one, 3 generations, seed 7,
predictions stated before each run:

| pair | envelope | what it showed |
|---|---|---|
| `roblox-skills-v5-{today,revised}` | af11d43c | **nothing about the skill:** every swapped strategy case, in both arms, proposed the envelope's own requirement. The swaps didn't take on that capture |
| `roblox-skills-v5-{today,revised}-8fac` | 8fac8adb | rate 0 → 2 of 3, progression 0 → 0, b1 2 → 3, b2 2 → 1. Predictions 1 and 2 failed |
| `roblox-skills-v6-{today,revised}-8fac` | 8fac8adb | rate 3 → 3, progression 0 → 0, b1 2 → 2 (on different generations), b2 3 → 2 met and 1 not judged, qa-capture not judged in both (its specs weren't run on the product), every other case 3 → 3. Predictions 1, 2 and 3 failed, and 4 held |

b1 and b2 are the two cases held outside the repository since #3378 (`roblox-skills-private@1`, on the Spark),
because they carry the product's own text.

**What they say,** from the stored change requests and findings (the Spark lane's review of #3372):
- **Today's skill reaches a bounded gameplay change on the rate case.** In the third pair it met it in every
  generation.
- **The progression case's misses were partly the case's.**
  - **Five of its six authorings** in the third pair read the gauge as "1" after one touch: today g0 and g2, revised
    g0, g1 and g2. That check fails on a stuck gauge and on a double count, and passes on correct work. Version 6's
    `compares: true` refused it.
  - **Today g1** wrote no scenario at all.
  - **With only that refusal removed,** progression would read 1 of 3 under today's skill and 2 of 3 under the
    revised one. That's read from the stored findings, and nothing was re-judged. Today's skill also left the
    twentieth turn undeclared in two of three generations.
- **The added text gave no measurable gain at this sample size.** Every other case moved by at most one generation,
  in both directions. The one loss (b2) was a comparison judged against single readings.

**So the skill text doesn't ship.** By the rule stated before the runs: a prediction that fails is reported as
failed, and the skill doesn't ship on that version. `play-scenario-authoring` stays as it was.

**What ships: the replay's instrument,** each fault found by these runs:
- **A comparing check is judged on pairs.** A case's named-check rule may state readings as `{from, to, elapsed_s}`,
  judged by the reader's own `comparison_met`; any other check is judged on the later reading. Before this, every
  comparison (SIP-0117 R5.41) met no reading, and the judge would have refused a skill for following its own rules.
- **An authoring about something else is `off_case`.** A case's `expect` may name `serves`, the words an authoring
  about it holds. An accepted request holding none reads `off_case`, apart from met and not met. The first pair is
  why.
- **A rule may judge only comparing checks** (`compares: true`).
- **A comparing check against single readings reads `not_judged`,** with why, never not met.
- **The cases:**
  - `roblox-skills@6` adds `serves` and the two invented gameplay cases: a windmill that charges a battery, and a
    valve whose turns a gauge counts. Its text is kept as `roblox-skills@6.yaml`, which the third pair pinned.
  - `roblox-skills@7` corrects the valve case: the valve is there today, and the case accepts a comparison or an
    exact read after one touch.
- **The limit stated in the cases:** no by-play half. Invented objectives have no accepted trees, and a case is never
  drawn from the product.

**Where item 8 stands.** Its done-when, "both skills' replays pass with their gameplay example", isn't met, and this
section records why.
- **The owner ruled on 2026-12-04, in the MacBook lane's session ("yes"),** to close item 8 on what the third pair
  shows: today's skill reaches a bounded gameplay change on the rate case. The certification's gameplay increments
  test it on real work.
- **The skill is unchanged.** The replay's instrument shipped in PR #3372.

**Who ruled:** the 2.10 plan, adopted by the owner on 2026-11-29, places item 8 (D1). The scope, the cases and every
reading were agreed with the Spark lane.

### R5.11 The harness's Luau runs under Lune, the observer's path resolution first (2026-12-04; SIP-0117 R3.7, R5.8; #3334; the 2.10 plan's item 5, its first part)

**What changed.** The harness's `observe` program is run by the regression suite, under Lune, against a stand-in
for the datamodel it reads. Before this, no automated test ran any of the harness's Luau: CI had no runtime for it,
and the Python tests stand in for Studio at the tool call, above the programs.

**The evidence.** #3298, read by hand on 2026-11-27. `observe.luau`'s `resolve` walked every part of a path with
`FindFirstChild`. A player's character is a property of the player and never a child, so `@player.Character` was
never found on any place, and `move_to`, which waits on that path, could never arrive. The defect was the harness's
and it shipped untested (PR #3319 fixed it).

**As built:**

| Part | As built | Why |
|---|---|---|
| **What is run** | The text the worker sends: `harness.program("observe").code(job)`, unchanged | A test of a copy, or of a rewritten program, proves the copy |
| **Where** | `tests/luau/run_harness_program.luau`, a Lune script that loads the program with a `game` built from a described world and prints the program's answer | Lune's `luau.load` runs a chunk with a given environment, which is how the program's one global is supplied |
| **The stand-in** | `tests/luau/standins/datamodel.luau`: instances with a class, a name, a parent, children, properties and attributes. `FindFirstChild` finds a child and never a property; indexing reads a property, then a child, and raises for anything else; `IsA` follows the class's ancestry | These are the engine's behaviours a reading depends on. #3298's defect is exactly the first |
| **The tests** | `tests/unit/remote_execution/test_roblox_studio_harness_under_lune.py`, 20 cases: the character path in both datamodels; ten path readings (a missing child, an unspawned character, a path that starts at no service, two players, a child named `Character` under a non-player, a property the class lacks, an instance-valued property, an instance named from `@player`, an attribute, a job sent to the other datamodel); seven readings of a GUI object's state through its ancestors | The observer's whole answer vocabulary: value, absent, unsupported, unreadable, wrong_context |
| **#3298 put back** | One test takes the `Character` branch out of the program's text and runs the same read on the same world: it answers absent | It shows the first test fails on a reintroduction, and that the stand-in holds the fact the defect turned on |
| **Lune** | One release, pinned in `scripts/dev/install_lune.py` by the sha256 of each platform's archive, taken from the release's own asset digests. The installer refuses a download that differs, an archive holding more than the binary, and a binary that doesn't answer with the pinned version, and puts nothing in place | A runtime CI downloads and runs is pinned by content, as the lock files pin a dependency |
| **CI** | The `lint + regression` job installs it before the suite. With `CI` set, the tests fail when Lune is missing | A skip there would be the gap this closes, under another name |
| **The Spark** | The `local-spark` bootstrap profile declares `lune` and installs it; `squadops doctor local-spark` checks it. A box without it skips these tests, naming the install | CLAUDE.md's rule for a newer tool |

**Its limit.** The stand-in is not the engine. It answers what these programs ask, as far as this section's table
says, and a behaviour it doesn't model isn't tested by it. A reading that depends on replication, on timing or on
a class's own behaviour is still the play's to show.

**Not built here**, and still owed by item 5:
- a product's client module tested under Lune, with stand-ins for the client services (input, GUI, the local
  player);
- the harness's other programs (`map`, `baseline`, `sync`, `script_marks`, `identity`) under the same driver;
- the `dev-mac` and `dev-pc` profiles' declaration of Lune, which are their lanes' to add.

**Who ruled:** the 2.10 plan, adopted by the owner on 2026-11-29, places item 5 (D1). The owner approved installing
Lune on the Spark on 2026-12-04, in the Spark session, and later that day agreed there to Lune in CI and in the
bootstrap profiles, pinned to one version and checked by digest, and to Lune inside an agent image for the compile
check (#3339, the plan's item 11), which this part doesn't build. The Spark lane built this part.

### R5.12 The scenario skill's worked examples name an invented game (2026-12-04; R5.8; #3410)

**What changed.** `play-scenario-authoring`'s worked examples named the private product's title screen, its HUD, its
play button's path and two of its stats. A public skill carried the product's own structure. They now name an
invented game: a `StartScreen` with a `LaunchButton`, a `VitalsPanel`, and the stats `Oxygen` and `Eclipse`. Each name
was counted at zero in the product. The setup paragraph now says the example's game is invented, and that a proposal
takes every path from its own product's map and instructions, never from the examples.

**The evidence.** #3410 counted the product's own names in tracked files. Matched against the product's 611 paths, 50
names and 790 lines (`run_authoring_replay.product_facts`), main's skill names two of them, and this text names none.

**What it risks, and how it's read.** The old example was the product's real setup, which a proposal could copy and
have work. A proposal could now copy invented paths instead. The rename was replayed before it shipped, as R5.8's
text was, on the same envelopes and settings as R5.10's third pair (the Spark, 2026-12-04, 3 generations each), with
two predictions registered before launch. Both held:
- every case today's skill met in 3 of 3 generations (six) is still met in 3 of 3;
- no generation under the renamed skill names any of the five invented names, in 33 authorings.

Two private cases fell from 2 of 3 to 0 of 3. Each of their six renamed generations authors GUI-state checks under a
root that isn't the product's. The replay's strategy envelope was captured before R5.39's map reached the proposal
prompt (#3350), and it names none of the product's GUI paths, so in that replay the old example's text was the only
place they existed. The 2 of 3 was the product's own answer, carried by the public example, which is #3410's defect.
Every stored proposal envelope predates the map, and a skills replay can't take a capture that holds skills or a map
(#3435), so the rename's effect with the map present is unmeasured offline. A live proposal can't run without it: the
`game-dev-roblox` profile requires `roblox-studio-qa` 2, which reads the map before a repository-backed proposal and
fails the run when the product declares no states. So on a live run the proposal's paths come from the map. The first
live proposal on the product after this ships is read for it: its GUI-state checks read under roots the map names, and
none of the five invented names appears. After the review the skill gained one letter over the measured text (`a
eclipse label` became `an eclipse label`); nothing else differs.

**Who ruled:** the owner, in the MacBook lane's session on 2026-12-04 ("yes"). The scope is the skill's examples. The
other tracked files #3410 counts are a separate ruling.

### R5.13 A changed Luau script is compiled, and its requires read, before any play (2026-12-04; SIP-0117 R5.32, R5.38; #3339; the 2.10 plan's item 11)

**What changed.** Every `.luau` file a task emits gets a framework-injected typed check, `luau_compiles`, at the
task's own validation. It names the stage that failed:

| Stage | What fails it |
|---|---|
| **syntax** | the script doesn't compile |
| **static analysis** | a `require` in it names a module the tree doesn't hold |
| **module loading** | a module it requires doesn't compile or returns no value; or the script itself returns no value and another script requires it |

Before this, nothing read a Luau emission before its play: the injected checks covered Python and the frontend's
four languages only.

**The evidence.** 2.9's second rehearsal, case 1 (#3304): a candidate's client module didn't parse, every play read
`setup_failed`, and the Campaign's repair cycle repeated the fault. Since #3306 the play names the file and line
(SIP-0117 R5.32), but only after a play is spent on the Studio worker.

**As built:**

| Part | As built | Why |
|---|---|---|
| **Where it runs** | The producing task's own validation (`_validate_output`), in the producing role's container, on the accepted tree with the emission laid over it | A fault is charged to the task that wrote it, in its own round. The plan appends every play after the tasks that build the candidate (`generate_task_plan`), so the check is before any play |
| **What compiles** | Lune 0.11.2, the release R5.11 pins, through one fixed program (`luau_compile.luau`) that compiles the files it is given | The compiler is Luau's own |
| **Nothing is run** | The program compiles and never loads a chunk | What a script does when it runs is the play's to report (R5.32's attribution stays the play's). The check never claims it |
| **A module's return** | Read from the grammar: a `return` ends its block, so a chunk that still compiles with a statement added after it doesn't end in one | A module that returns nothing fails every `require` of it, and it parses |
| **The requires** | Read from the text (`luau_requires`): `script.Parent` walks, paths from `game`, lookups by name, the file's own locals followed to a service, and string requires relative to the file | A tree synced by folder holds an instance at the same path as its file |
| **Dependants** | Every script whose require leads to the changed file. They are reached for one thing: the changed file must still load for them | A change can break a script that didn't change. Their other requires aren't judged, so a fault the change didn't make is never charged to it |
| **Lune in the images** | `agents/instances/<role>/pinned-tools.txt` names it for the dev and qa roles, and `agents/Dockerfile` installs it with R5.11's installer (one version, each platform's sha256). The provisioning guard reads the file, and a name with no installer fails the build | Typed checks run in the producing role's container (#1229). The builder declares the gap: it emits no Luau |
| **Where Lune is absent** | The row is `skipped: missing_tooling`. It blocks nothing and is no evidence gap, since the check is never authored | The runtime's cross-check has no stack toolchain, by rule |

**The reader is one-sided.** A require is *missing* only when the folder it names is in the tree and holds nothing by
that name. A computed name, a local it can't see one value for, a folder the tree doesn't hold (a package in the
place), a name that leads to a data file or a bare folder, and a `script.Parent` walk above the synced folder (where
the parent is a service) are *unread*. Unread never fails, and each pass records how many it left. A module whose
last statement is an `if` or a `do` with a `return` inside isn't called empty.

**Every seam that evaluates the task's criteria:**

| Seam | Where | The tree | `luau_compiles` there |
|---|---|---|---|
| Emission | the producing role's container | the accepted tree and the task's emission | injected on each `.luau` the task emits, and executed. The file is the task's own, so it is always there |
| A repair's own rows | the repairing role's container | the accepted tree, the failed task's files and the patch | injected on each `.luau` the repair emits, and executed. Never on a file the repair didn't write |
| The verifier | the runtime | the same tree | not one of its criteria: it reads the failed task's authored criteria and the contract's file-owned ones, and an injected check is neither. An authored one would read `skipped` there (no Lune), never a failure |
| The retest | the failed task again | the patched candidate | unchanged: the suite, or the play |

**Read on real emissions,** counts only:
- a private game product's checkout, 142 scripts and 638 requires: 611 followed to a file, 27 unread, none read as
  missing, and the whole check passes on all 142;
- a stored dev task's own workspace from the deploy (202 files, 144 scripts), run inside an agent image built from
  this branch: 144 passed, 640 requires, 27 unread, 48 seconds for the lot.

**The tests:** `test_luau_requires.py` (what is followed, and each kind of require left unread),
`test_luau_compile_check.py` (each stage, on the pinned Lune) and `test_luau_compile_at_the_build_seam.py`, which
enters at `DevelopmentDevelopHandler._validate_output` with the plan's two cases: a script that doesn't parse fails
at syntax, and an unchanged dependant of a module whose return the change dropped fails at module loading. Twelve
mutations of the new code are each caught.

**Its limits:**
- **A repair that doesn't compile still reached its retest** when this section was written (#3430): the repair's
  failing row was evidence the verifier recorded and rejected nothing on. R5.15 closes it.
- **Types aren't checked.** The plan's "syntax and types" would need `luau-analyze` and the engine's type
  definitions, a second pinned binary. It isn't built, and no row claims it.
- **A deleted or renamed module** isn't a dependant's failure here: an emission adds and replaces files, and the old
  file stays in the tree the check reads.
- **A product that maps its tree by a project file** is read by the same folder rules, with no reading of the file's
  own mapping. More of its requires are unread; none is read as missing for it.
- **`.luau` isn't in the coverage table's emission languages** (`EMISSION_LANGUAGES`), so the other injected checks
  don't declare that they skip it.

**Taken with it,** as the plan lists: #3309 shipped as SIP-0117 R5.44 (PR #3419). #3272's first half shipped as
SIP-0109 §24em (PR #3412), and its played proof stays open on #3272.

**Who ruled:** the 2.10 plan, adopted by the owner on 2026-11-29, places item 11 (D1, D6). The owner agreed to Lune
inside an agent image, pinned and checked by digest, on 2026-12-04 in the Spark session. The Spark lane built it.

### R5.14 The harness's other five programs run under Lune, from the functions the worker calls them through (2026-12-04; R5.11; SIP-0117 R3.6, R5.39; #3334; the 2.10 plan's item 5, its second part)

**What changed.** `identity`, `script_marks`, `sync`, `baseline` and `map` are run by the regression suite, as
R5.11 runs `observe`. With them, every Luau program the worker sends is run by a test.

**Where a test enters.** At the `place` function the worker calls: `confirm_unpublished`, `marked_scripts`,
`_run_sync`, `baseline`, `read_map` and `map_entries`. The session it is handed (`lune_studio.LuneStudio`) renders
the program as the real session does and runs that text under Lune against a described world. So the program's
answer is read by that function's own reader. That seam, between the two languages, is the one no test crossed: the
Python tests stand in for Studio above the programs, and R5.11 read `observe`'s answer directly.

**As built:**

| Part | As built | Why |
|---|---|---|
| **Several calls into one place** | The driver takes a third file. After a call it writes the world as the program left it, and the program's `_G`, and the next call starts from both | `baseline` and `map` keep a snapshot in `_G` between pages, and `sync` writes the place. Studio keeps both between calls |
| **A world per datamodel** | The edit place, a play session's Server and its Client are separate worlds, each with its own `_G`. A program asked for in a datamodel it doesn't run in is refused before it is run, as the session refuses it | A play session's two datamodels hold different trees |
| **The stand-in can be written to** | A `Name`, a `Parent` or a property can be set, `Instance.new` makes an instance, and `Destroy` removes one | `sync` does all four |
| **More of what a program reads** | Tags (`CollectionService:GetTags`), `GetDescendants`, `GetAttributes`, `RunService:IsEdit` and `IsRunning`, `game.PlaceId` and `GameId`, and the engine's `Vector3`, `Color3` and `CFrame` as `typeof` names them | Each is read by one of the five |
| **JSON as the engine writes it** | The stand-in's `HttpService` writes an empty table as `[]` | Lune's own encoder writes `{}`. `marked_scripts` reads a list, and on a place with no marked script the first run of its test failed on exactly that |

**The tests,** `test_roblox_studio_harness_programs_under_lune.py`, 17 cases:
- **identity:** an unpublished place in edit is confirmed; a published one, or one with a play running, is never
  written to;
- **script marks:** only scripts in the three synced folders are named, the client's folder three deep; a place
  without the folders names none;
- **sync:** a write makes its folders and sets the source; a script whose class changed keeps the scripts inside it;
  a remove takes a script and never a folder, and the short count refuses the sync; anything but a script class is
  refused by the program;
- **baseline:** one exact line per instance, same-named siblings told apart, a synced folder's contents and the
  camera left out; small pages add up to the one read; a place that changes between pages is still one snapshot; a
  part moved a hundredth of a stud is named with what changed;
- **map:** what a scenario can address and how (a control behind a hidden panel isn't actionable; the character is
  walked once, as the player's); a server with two players walks neither as the session's; the wrong datamodel is
  refused by name; small pages add up.

**Do the tests catch a defect in a program?** 21 defects were put into the five programs' text, one at a time (a
sibling's index dropped, a page's `next` one too far, the snapshot walked again on every page, a hidden ancestor
ignored, a remove that takes a folder, a key renamed, and so on). Each fails a test.

**Its limits:**
- **The stand-in is not the engine** (R5.11's limit stands). A part here holds only the properties its world
  describes, and the others read `unreadable`; in Studio every part has them all.
- **Numbers are doubles here.** The engine holds a `CFrame`'s components as 32-bit floats, so a value's last shown
  digits differ from Studio's. The tests read that a small move is shown, never what Studio would print for it.
- **`sync` is entered at `_run_sync`,** below `place.sync`. The read-back around it uses StudioMCP's own tools, whose
  answers this stand-in doesn't model.

**Still owed by item 5:** a product's client module tested under Lune, with stand-ins for the client services (input,
GUI, the local player). The ledger row stays placed for it.

**Who ruled:** the 2.10 plan, adopted by the owner on 2026-11-29, places item 5 (D1). The Spark lane built this part.

### R5.15 A repair is held to the compile of the scripts it wrote (2026-12-04; R5.13; SIP-0117 R5.38, R5.44; #3430)

**What changed.** A check's spec can declare that it holds a repair to its own files (`CheckSpec.repair_gate`), and
`luau_compiles` does. When a repair's own run of such a check fails, on a file the repair itself wrote, the verifier
rejects the patch (`repaired_file_check`) and the refusal carries every finding the row held: the stage, the file and
the line.

**The evidence.** Read while building R5.13, then run. A framework-injected check is no criterion of the failed
task and no file-owned contract criterion, so the verifier recorded a repair's failing row and decided nothing on
it. A play's task carries no typed criterion at all, so its repair read `unverifiable: no_typed_criteria`, "the
retest decides", and the retest is a play. A setup correction (SIP-0117 R5.38) whose patch didn't compile was
therefore played again, to read the setup failure it was sent to repair. That is the play R5.13 set out to save.

**As built:**

| Part | As built | Why |
|---|---|---|
| **Which checks** | Only one that declares `repair_gate`. `luau_compiles` is the only one | For every other injected check the retest finds the fault at no greater cost. Turning each into a gate changes what every stack's repairs are accepted on, which wants a replay over stored repairs first |
| **Which rows** | An executed failure, at blocking severity, on a file the repair itself wrote | Monotone, as the file-owned gate is (#870, #1229): a pass, a skip (no Lune where it ran) or the tool's own failure changes nothing. A file another role wrote is never charged to this repair (#1259) |
| **Where it is read** | Before the verifier's "nothing to evaluate" answer, from the repair's rows alone | That answer is what handed a play's repair to its retest |
| **What the refusal says** | The check, the stage, and each finding: `luau_compiles: syntax (syntax: <file>:<line>: <message>)` | A stage alone tells the next round nothing it can act on |
| **What follows for a play** | R5.44's routing: the play isn't dispatched again. A setup failure's play is given back as it was read, and its record says the repair wasn't applied and why, which the next cycle's repair brief carries (SIP-0109 §24em) | The route already existed for a repair that wrote nothing |

**The tests:** `test_patch_verification_repair_gate.py` at the verifier (the rejection, and six rows that must not
reject), and two in `test_setup_failure_correction.py` that enter at the dispatcher's two calls for a play, `screen`
then `route`, through the executor's own patch acceptance: a correction whose script doesn't compile is given back
unplayed with the compiler's finding in its record, and one whose script compiles goes on to its play. Seven
mutations of the rule are each caught.

**Its limit.** The rule reads the repair's own row, so it holds only where the repairing role's image has Lune
(R5.13). Where it doesn't, the row is skipped and the repair goes to its retest, as before.

**Who ruled:** found and built by the Spark lane under the 2.10 plan's item 11, whose purpose it completes. The
MacBook lane agreed the fix was the Spark's.

### R5.16 A client script runs under Lune, on a stand-in for the client's runtime (2026-12-04; R5.11, R5.14; #3334; the 2.10 plan's item 5, its third part)

**What changed.** A client script is run headless, as a player and the server would drive it, and its GUI, its
remotes and its timing are read:
- **`tests/luau/standins/client.luau`** is the runtime a client script needs and Lune doesn't give: signals, a task
  scheduler on a clock the test steps, frames (`RenderStepped`, `Stepped`, `Heartbeat`), key input, button clicks,
  tweens, remotes, change signals and `WaitForChild`.
- **The instance tree is Lune's own** (`@lune/roblox`), not a model of ours: real classes, property names, types and
  defaults. A script that sets a property its class doesn't have raises here as it does in Studio. The MacBook lane
  proposed checking it before building an instance model, and it removed that half.
- **`tests/luau/run_client_script.luau`** runs one script against a described place and a list of driver steps
  (step time, press or release a key, click, fire a remote from the server's side, set an attribute or a property,
  read), and prints the readings and what the run left: the remotes fired, errors, threads still waiting, and clicks
  that reached nothing.
- **The script tested is an invented game's** (`tests/luau/fixtures/kettle`): a HUD that builds its GUI under the
  local player, shows an attribute, answers a key and a button, fires remotes, and plays a tween and a countdown.
  CI can hold no private product, and every name in the fixture was counted at zero in one.

**The stand-in's stated differences from the engine.** A test that passes on it has passed against this model, never
against Studio, and its header says where the two differ:

| | the stand-in | the engine |
|---|---|---|
| a property, attribute or child change | noticed at a flush (after each driver action, resumed thread and frame), by comparing with the last value: set twice between flushes fires once | fires per set |
| time | the test's: frames of 1/60 s, and nothing runs between frames | real, with a variable frame |
| a tween | linear whatever its easing style, exact at its end; a repeating or reversing one is refused | eased |
| `Changed` | on value objects only | on every instance |
| a remote | `FireServer` is recorded; nothing answers | reaches the server |
| a member not modelled | raises "is not a valid member", as a typo does | exists |
| a number assigned to a string property | refused by Lune | converted |

**The evidence.**
- **13 tests** enter at the script's own file text through the driver, with exact readings: the HUD following an
  attribute, a key the game already used, a click on a hidden panel and during a cooldown, a bar half-way through
  its fill, each second of a countdown, an endless `WaitForChild` named in the report, a script's error with its
  line, and the stand-in's own stated rules read from one script's trace.
- **26 of 26 planted defects are caught:** 13 in the invented game's script and rule (a key answering though the game
  used it, a countdown one too long, a notice left showing), and 13 in the stand-in (a disconnected handler called,
  a click reaching a hidden button, a thread's error swallowed, a frame clock at 30 a second).
- **What a product's client code asks of it** (the private product's client files, counts only): of 56 files, the
  services used by the most are tweens (27), the local player (25), frame events (18), key input (13) and remotes'
  client events (14). Each is modelled. Sounds are recorded only; a camera, physics, GUI layout and text measurement
  aren't modelled at all.

**Not built here, so silence doesn't read as done.**
- **A squad's QA can't use it yet, and that is the owner's to rule.** A product's specs run on the product's own
  runner and loader (`tests/run.luau` and the file it loads specs through), which the QA skill never writes, and the skill tells the
  author that a module which asks for the engine can't be tested headless. For a product's specs to reach this
  stand-in, a copy has to live in the product and its loader has to expose it. That is a write to the product and a
  reserved path. The two lanes' recommendation: a pinned copy in the product, with a header naming its version and
  sha256, updated by a Campaign increment or the owner; never a file laid in at each run, which the product's own
  checkout and CI wouldn't hold. The alternatives put to the owner with it: a second runner of the framework's own
  for client specs, or nothing shipped to products. *(Ruled 2026-12-05, the other way: R5.17.)*
- **A reading from it is not play evidence.** When it reaches products, a client spec's pass says "under stand-in
  version N" and stays a headless reading in SIP-0096's terms. It never stands in for a play.
- **The QA skill's text is unchanged.** It changes with the ruling, after a replay pair on a QA capture (SIP-0116
  §17ac makes one possible on a capture that holds its skills).
- **R5.11's and R5.14's programs still run on `datamodel.luau`,** our own model of the tree. Moving them onto Lune's
  tree is a separate change.

**Who ruled.** The 2.10 plan, adopted by the owner on 2026-11-29, places item 5 (D1). The Spark lane built this part;
the MacBook lane reviewed its design on 2026-12-04. How the stand-in reaches a product is not ruled.

### R5.17 The client stand-in reaches a product through the framework's own runner, and nothing is written into the product (2026-12-05; R5.16; #3334)

**What is ruled.** R5.16 left one decision to the owner: how a squad's QA uses the client stand-in on a real
product. It named three ways and recommended the first, a pinned copy of the stand-in inside the product that the
product's loader exposes. The owner ruled for the second:

- **The stand-in and a runner for client specs ship in the framework,** and run against the product's tree from
  outside it.
- **Nothing of SquadOps's is written into the product for it.** No vendored copy, no reserved path, no change to the
  product's own runner or loader, and no alias file.
- **The product's own runner stays the product's.** `lune run tests/run.luau` runs what it ran before, and the
  framework's runner never stands in for it.

**Why the recommendation moved.** On 2026-12-05 the owner said, of a place's declared states, that they don't want a
SquadOps file stored with the product (SIP-0117 R5.46). A pinned copy of the stand-in is one. Both lanes then
changed their recommendation to the framework's own runner. The MacBook lane's objection to it had been that a
product's tests should reproduce on the owner's own checkout; with the framework's runner they reproduce through
SquadOps, which is how the owner runs them.

**What R5.16 said that still holds.**
- A client spec's pass is a headless reading "under stand-in version N". It is never play evidence, in SIP-0096's
  terms, and never stands in for a play.
- The QA skill's text changes only after a replay pair on a QA capture (SIP-0116 §17ac).

**Not decided here, and for the amendment in the PR that builds it:**
- where a client spec is kept, given the ruling: a spec is a test of the product's code, and it is written for a
  runner the product doesn't have;
- which role's image runs it and at which seams its result is read (emission, a repair, the verifier, the retest),
  with the outcome on a tree that lacks the file, as the typed-check rule asks;
- how a reading names the stand-in's version.

**Who ruled.** The owner, in the Spark session on 2026-12-05 ("use your recommendations"), after both lanes'
recommendation had moved to this way and the Spark lane had told them so.

### R5.18 The framework's runner for client specs (2026-12-06; R5.16, R5.17; #3334; the 2.10 plan's item 5, its fourth part)

**What changed.** The runner R5.17 ruled for exists. It runs a client spec against a product's tree from outside
the product and writes nothing into it:
- **`client/spec_runner.luau`** in the Studio provider's directory (`adapters/remote_execution/game_dev_roblox_studio`)
  is the runner, a Lune program. It is given the tree's root, where each of the tree's scripts sits in the place,
  and the spec files.
- **`client/standin.luau`**, beside it, is R5.16's stand-in, moved out of `tests/` so that it ships with the
  framework. The framework's own tests of it read it there.
- **`client_specs.py`**, in the same directory, is what the provider hands over: the runner's program, the files a
  reading is named by, and `placements`, which reads a tree's files into the scripts Script Sync places.
- **`squadops.cycles.luau_client_spec.run_client_specs`** is the entry point. It is handed a runner, and returns
  the runner's output and the names of what the reading was taken on. It names no platform.

**Where it lives was corrected while building.** The runner and the stand-in were first put in `squadops.cycles`,
beside the compile check's program. The platform isolation test (SIP-0117 R4.6) refused it: they model one
platform's client, and R4.6 keeps a platform's name in its provider's directory. The compile check's program stays
where it is, since it compiles a language and names no platform.

**What a spec is.** A Luau file that declares tests with the globals the product's own specs use (`test`,
`beforeEach`, `check.equal`, `deepEqual`, `truthy`, `falsy`, `raises`), and drives a client script through
`client`: start a script, step time, press and release a key, click a button, fire a remote as the server would,
and read what the scripts sent, raised and left waiting.

**The rules a result rests on,** each stated in the runner's header:

| | here | why |
|---|---|---|
| **The place** | Each test runs in a place of its own: the tree's scripts where the game keeps them, the services, and one local player with a `PlayerGui`. What else the game's place holds (GUI made in Studio, remotes, parts) the test makes with `Instance.new` | A client script keeps state, so a test that ran after another would read the other's work |
| **The file's top level** | Runs again for each test, in that test's place | A spec's top level reads `game`, as a product's own specs do, and that place has to be the test's |
| **Where a script runs** | Where the tree puts it. The engine copies a player's scripts and GUI to the player at the start, and nothing is copied here | Stated, since `script.Parent` differs for a script the engine would have copied |
| **Time** | A test can't wait. Time moves when it calls `client.step` | The clock is the test's (R5.16) |
| **A script's error** | Fails the test, unless the test read it with `client.errors()` | In the engine a script's error stops that script and nothing else, so a test would pass over it |
| **Where the scripts sit** | The caller says, one placement per script. The runner knows no layout, and the provider's `placements` gives Script Sync's | One reading of the synced folders (`place.py`), which is the one the worker syncs a tree into Studio by |

**What it prints** is the Luau runner contract a product's own runner prints (SIP-0117 R5.13): a `PASS` line per
passing test, a tagged `FAIL` line per failure, and one `Tests:` summary. So `squadops.sandbox.findings` reads it
with the reader that reads the product's runner, and no second reader exists. The tags:

| tag | when |
|---|---|
| `[assertion]` | a check failed |
| `[error]` | the test raised or waited, or a client script raised and the test didn't read it |
| `[setup]` | a script the test started doesn't compile, a module it required failed to load, or a `beforeEach` raised. With no test name: the file doesn't compile, its top level raised or waited, it declares no test, or two tests share a name |

The runner's own failure (a placed script the tree lacks) is no test's result: it exits 2 with no summary, and the
entry point raises. A run that hangs is ended at its bound and raises too. Neither is returned as a reading.

**R5.17's three open points.**
- **How a reading names the stand-in: decided.** By content. A run's `equipment` gives the first 16 hex digits of
  the sha256 of the runner and of the stand-in, which is how the worker names its harness programs. R5.16 said "under
  stand-in version N"; a number kept by hand would be a second statement of what the file's bytes already say.
- **Where a client spec is kept: not decided here.** The runner is handed each spec's path and holds no view. It is
  the next part's question, and it meets the owner's stated preference (R5.17): a client spec is a test of the
  product's code, written for a runner the product doesn't have. The existing precedent points the other way: a
  played criterion's scenario files are written into the product, under `.squadops/scenarios`
  (`campaigns/change_request.py`, `SCENARIO_CRITERIA_DIR`). The owner is told of both.
- **Which role's image runs it, and at which seams its result is read: not decided here.** Nothing in a cycle calls
  the runner yet. The part that binds it carries the typed-check table: emission, a repair, the verifier and the
  retest, each with the tree it sees and the outcome on a tree that lacks the spec.

**The evidence.**
- **25 tests** enter at `run_client_specs` with the provider's runner and spec files written against the invented game's tree
  (`tests/luau/fixtures/kettle`), and read the output with the findings reader: a worked spec of four tests that
  drives the HUD by an attribute, a key, a click and a remote; each kind of failure read as its own key and class,
  with its exact line; six ways a file can't be run; a second test that finds nothing the first left; one spec that
  fails at a check on the tree before a change and passes on the tree after it; a module that is its folder, placed
  in either order; a file whose tests change between runs; a runner that dies, hangs or has no Lune; and one that
  goes from a tree's files through the provider's `placements` to a spec that starts a local script where the sync
  puts it.
- **23 of 23 planted defects are caught,** 18 in the runner (a check that never fails, a failed check read as an
  error, tests sharing one place, a script's unread error passing, a failing run exiting 0, a summary with two
  counts swapped), 3 in the entry point and 2 in what the provider hands over.
- **R5.16's 13 tests pass unchanged** on the stand-in at its new path.

**Corrected on the MacBook lane's read (2026-12-06, the day it merged; #3454's follow-up).** The MacBook lane read
the runner on main, reproduced four of its five findings under Lune, and each is fixed before anything binds the
runner:

| finding | what it would have cost at a seam | now |
|---|---|---|
| A run of no specs printed a summary of zero and read clean | A seam handed no spec would credit nothing as passing | Refused before anything runs |
| The runner ran in a scratch directory, and a relative tree, spec or program was read from there | A spec the caller holds came back "couldn't be read", a setup failure a baseline run counts as failing before the change | Each path is resolved from the caller's directory |
| A runner that died before its own guard exited 1, a failing run's exit | Returned as a run, against the entry point's own word. The reader called it unreadable, so nothing was credited | A run whose last line isn't its `Tests:` summary raises, whatever its exit; a job the runner can't read exits 2 |
| Two specs of one name, or a `[` in a name | Their lines merged, or the reading went unreadable with its cause lost | Refused before anything runs |
| The names were read after the run, from files the caller listed | A runner whose listed files weren't the ones it ran would carry the wrong digests (from reading; not reproduced) | Read before the run. A runner is refused when its program isn't among its named files, or when a Luau file beside the program (the stand-in it loads) isn't |

Twelve tests cover them, among them one that reads every file of the product's tree before and after a run and
finds it unchanged, which R5.17 asks for and the first part asserted without a test. 11 of 11 planted defects in
these refusals are caught. The evidence above counts the first part's 25 tests; the file holds 37.

The MacBook lane read the fixes too, and two of the rows are as it tightened them: the stand-in beside the
program, and the summary as the last line. A spec's own `print` doesn't reach the runner's output (the stand-in
keeps it for the spec to read), and a test holds that.

**Not built here, so silence doesn't read as done.**
- **No cycle runs a client spec.** No check is bound, no composition root hands the provider's runner to the entry
  point, no role's image is asked for it, and no loaded check reads it. `client_specs.py` imports the provider's
  `place` module, which also holds the Studio session's code; whether an agent's image can import it is for the
  part that binds it to read.
- **The QA skill's text is unchanged.** It still says a module that asks for the engine can't be tested headless.
  It changes after a replay pair on a QA capture (R5.16, SIP-0116 §17ac).
- **The place's own instances aren't supplied.** A test makes the GUI and remotes it needs. The place's map
  (SIP-0117 R5.39) holds them for a mapped Project, and building a test's place from it is a later change.
- **The runner has run on no product.** Its evidence is the invented game's tree.

**Who ruled.** R5.17 is the owner's ruling for a runner of the framework's own. The Spark lane built this part,
which the adopted 2.10 plan gives it (item 5, D1). The MacBook lane read it on main the same day,
after it merged, and its findings are the correction above.

### R5.19 A client spec is kept as an artifact of its own type, and how the runner is bound to a cycle (2026-12-06; R5.17, R5.18; #3334; the 2.10 plan's item 5, its fifth part)

**What is decided.** R5.17 left to the building PR where a client spec is kept, and which image runs it and where
its result is read. Both lanes agreed the answers on 2026-12-06 (the Spark lane's proposal and the MacBook lane's
read are on #3334). This part builds the first.

**Where a client spec is kept.** It is an artifact of its own type, `client_spec`, and it is never written to
the product.
- A `qa.test` emission's file named `<Name>.client.spec.luau` is stored as one. It is known by its name, wherever
  the author put it.
- It reaches no tree: not a workspace, not a delivered candidate, not a tree a suite or a check runs on, not a
  Campaign's branch. A spec written against the framework's `client` global is a SquadOps file, which the owner
  ruled isn't stored with the product (SIP-0117 R5.46). It also has to stay away from the product's own runner,
  which would load a spec under its `tests/` and fail on globals it doesn't have.
- **The name is no reserved path.** Only a `qa.test` emission is read by it. A file of that name the product
  already holds, or one a developer writes, is the product's and is treated as any other.
- A `qa.test_repair` is not given a client spec to write. One in its emission is kept out of its artifacts and
  named in its outputs, as the proposal outlet's block is (#1884).
- A release's attached records leave one out by its name, as a place map and a play's screenshots are (#3348,
  #3333): it carries the product's texts and instance paths.

**One set says what reaches no tree.** Before this part, three lists kept artifacts out of trees and they
disagreed: an allow-list of three workspace types, a list of evidence types, and the correction runner's own.
Read on main at `8380c6b5`:

| path that lays artifacts into a tree | what kept a new type out before | now |
|---|---|---|
| the run's delivered tree (`delivered_files`) | the allow-list | unchanged |
| the delivered candidate (`squad_changes`) | nothing, for a file under one of the product's directories: a type outside the workspace's three was still the product's by its place | reads the set |
| a later task's workspace, the increment's candidate and a prompt's files (`ArtifactFilter.selects`) | the selection's types, unless the selection names the producing task, which takes every type | reads the set first |
| a failed task's files, forwarded to its repair and the verifier (`failed_task_artifacts`) | the proposal outlet only, by name | reads the set |
| the correction's retest suite | the correction runner's list | that list is the evidence types and the set |
| the tree a remote operation re-runs on | the evidence types only | reads the set too |
| the verifier's candidate: its identity (`candidate_files`) and the tree on disk | the evidence types for the identity; nothing for the tree | both read the set |
| the typed-acceptance seam (dev, builder, qa, a repair) | nothing: every emitted file was written and given the framework's checks for its extension | reads the set: not written, and given no check |

`cycles.models.NEVER_IN_A_TREE_ARTIFACT_TYPES` holds the two types kept as written and laid nowhere: the proposal
outlet and a client spec. A task's evidence about its own run stays with `EVIDENCE_ARTIFACT_TYPES`, which a re-run
supersedes.

**Not changed, deliberately:** the merge of a failed task's artifacts with its repair (`overlay_artifacts`). An
accepted patch re-stores that list as the task's own, and the Campaign's next proposal reads the outlet from what
is stored. Each tree built from the list reads the set instead.

**What changes for the proposal outlet.** It was already kept out of the delivered tree, the retest and the
forwarded files. It is now also kept out of the verifier's candidate and the typed-acceptance tree, where it was
written as a file and read by nothing. A block under one of the product's directories is no longer delivered; at
the root it was already left out, and it is no longer listed among the files an author emitted that aren't the
product's.

**The guard** (`tests/unit/architecture/test_stored_only_artifacts_reach_no_tree.py`, the MacBook lane's
condition): each path above is run with one artifact of each type, placed under `tests/`, and the tree it builds
is read. A census names every caller of the functions that write a tree (36 on this tree) with how it keeps these
artifacts out, and a caller it doesn't name fails it.

**How the runner will be bound, agreed and not built here:**
- **A replay pair comes before any change to the QA skill's text** (R5.16), on a stored `qa.test` capture. The
  paragraph it tests promises nothing about what a player sees: the stand-in reads a `Visible` property and has no
  layout, so "the player sees X" stays a play scenario. It says a spec's world holds only what the tree's scripts
  build, that `FireServer` is recorded and nothing answers, and that timing and easing aren't to be asserted. Its
  example uses invented nouns.
- **The first binding reports and decides nothing.** The QA image runs the client specs a `qa.test` emitted, and
  the reading is a section of the test report outside `tests_pass`. It reaches no prompt and no gate view. Each
  cycle records specs emitted, loaded, passed, failed, setup-failed and not run by reason.
- **Why not a verdict yet.** For a Luau product every seam that judges a suite runs the Project's declared command
  in the sandbox, on the product's own Lune: the executor's reading of a `qa.test`, a correction's retest, the
  verifier and a Campaign's acceptance. None can run a client spec, so a failure could be repaired and never
  verified (#1259's shape).
- **The runner is selected by the development profile's platform, and required.** A platform with no registered
  runner reads "not run". It never hangs off the remote-execution switch.
- **Later, each its own decision:** a verdict, once the sandbox runs the framework's runner at every judging seam;
  and carrying accepted client specs forward with the Project, in the store a place's states are kept in.

**Evidence.**
- 15 tests in the guard and 9 at the handlers, entered at `QATestHandler.handle` and
  `QATestRepairHandler.handle`: a client spec is stored as one, the suite's run is handed none, and the task's
  verdict and its rows are the same with a client spec and without.
- The correction runner's retest and its operation re-run each take a client spec among their patched artifacts,
  in their own tests.
- 15 of 15 planted defects are caught, one for each exclusion, the name rule and the release's rule.

**Not built here, so silence doesn't read as done.** No skill tells a QA author that a client spec exists, so
none is emitted. Nothing runs one in a cycle. No typed check is bound.

**Who ruled.** R5.17 is the owner's, and left these to the building PR. The Spark lane proposed them and built
this part; the MacBook lane read the proposal, agreed its shape, and added the guard's census, the release rule,
the selection by platform, the rule that the first reading reaches no prompt, and what the skill's paragraph must
and must not say.

**Corrected after the MacBook lane's read of the first part (2026-12-06, #3458).**
- **A client spec is no file of the suite a `qa.test` owes.** The task's presence check counted any emitted file
  whose name holds "test" and whose body is past the stub threshold, and a client spec's name does. An emission of
  one client spec and nothing else passed it with nothing of the product's to run. Where a plan names the task's
  files, a named client spec read as delivered. Both checks now read the suite's files only, as the stub check
  already did. Two tests enter the task's own validation: the emission of a client spec alone fails each check,
  and the same emission beside a spec of the suite passes.
- **The suffix has a reserved meaning in a `qa.test` emission, and only there.** A product whose own specs are
  named `*.client.spec.luau` keeps the ones it holds, and a developer's emission of one is the product's. One its
  QA author emits is stored and not delivered. The private product holds no file of that name (counted, 0).
- **Carrying accepted client specs forward needs a path of its own.** `ArtifactFilter.selects` refuses the set
  whatever a contract names, so a later `by_type` entry for `client_spec` would select nothing. That is deliberate:
  what a selection hands on becomes a workspace and a prompt, and no repair prompt is to see a client spec.
- **A failed task's evidence showed a model its stored-only artifacts** (found 2026-12-06 while mapping the
  binding's seams). `build_failure_evidence` lists every artifact of a failed task with its first 1500 characters.
  The failure analyzer's prompt reads that list and a repair's prompt names it, so a failed `qa.test`'s client spec
  would have reached both, and the proposal outlet's block already did. It is no tree, so the guard's census of
  tree writers didn't hold it. The list now leaves the set out, and the guard runs that builder with one of each
  type.

### R5.20 A skills replay runs an answer's client specs, and judges them apart from the suite (2026-12-06; R5.18, R5.19; SIP-0116 §17p; #3334; the 2.10 plan's item 5, its sixth part)

**What changed.** R5.19 puts a replay pair before any change to the QA skill's text. The skills replay couldn't run
one: it laid every emitted file into its copy of the product and read only the product's own runner. Now:
- **A client spec is never laid into the product's copy.** The product's runner is handed the suite's files only
  (`run_specs`, `spec_discrimination`). Before this, an emitted client spec would have been loaded from `tests/`
  by the product's runner and failed the suite on globals it doesn't have.
- **An answer's client specs are run by the framework's own runner** (`client_spec_readings`), from outside the
  copy, on this box's Lune: together on the built change, and each alone before the change and on it. The two
  readings of each are judged by the Campaign's own rule (`discrimination_on_runner`), as a suite's spec is.
- **Three expectations a case can state** (`squadops.memory.skill_replay`):

  | expectation | met when |
  |---|---|
  | `client_specs_pass` | the answer emits a client spec, and on the built change every test of theirs passes |
  | `client_specs_discriminate` | each one, run alone, fails at a check before the change and passes on it |
  | `no_client_spec` | the answer emits none |

  An expectation of a reading that nothing was run for is `not_judged`, never met. The suite's reading never
  credits a client spec.
- **A run the box didn't give holds nothing against the answer.** No Lune, or a runner that timed out or ended
  without its summary, reads `not_run` with its reason, for the whole reading and for one spec's two runs, and
  the judge reads it `not_judged`, as it reads a suite with no checkout. What the answer's own files caused is
  a finding: a path the runner's lines can't carry, or output the reader can't read.
- **A client spec is named by its emitted path,** so two of one file name in two directories are told apart.
- **Two cases files, which name nothing of any product:** `roblox-client-specs@1` (the captured test task whose
  change holds a client script: the suite is still owed, and the client spec passes and discriminates) and
  `roblox-client-specs-none@1`, its control (a change with no client script: the suite, and no client spec).

**The runner's first readings on a product** (the Spark, 2026-12-06; counts only). R5.18 said the runner had run on
no product. On the private product's checkout at the captures' commit, with one stored `qa.test` capture's change
laid over it:
- the provider's placements read 137 scripts before the change and 138 on it;
- the client script the change touches is a module. Started on the stand-in and stepped two seconds, it raised
  0 errors and left 0 threads waiting, before the change and on it.

Both cases are valid on stored captures (`--validity-only`): the client case on a capture of 2026-11-28 (a prompt
of 52,896 characters, 59,630 with its skills; the baseline is the capture less its skills, SIP-0116 §17ac) and
the control on one of 2026-11-20 (59,618 and 66,352; as captured). The store holds 16 `qa.test` captures of
2026-11-28 whose change holds a client script, 10 of them at the checkout's commit.

**Evidence.** 25 tests.
- Eight enter `client_spec_readings`, six of them under Lune on an invented game: a spec that proves its change,
  one that passes before it too (`no_baseline_failure`), one that can't load before it (`only_setup_failures`),
  one that fails on it, two of one file name in two directories, and a path the runner's lines can't carry. One
  takes Lune away and reads `not_run`, judged `not_judged`. One emits no client spec and runs nothing. The
  checkout is unchanged after a run.
- One holds the product's runner to a copy with no client spec in it.
- Sixteen read the judge by case, three of them refusing an expectation that contradicts itself.

**Corrected before it merged, after the MacBook lane's read (2026-12-06, #3460).** As first written, a runner that
gave no reading was a failing run, so on a box without Lune every answer that emitted a client spec read as the
skill's failure; and each spec was named by its file name, so two of one name were refused together. Both are as
described above now. The pair was launched on the earlier text, on a box with Lune and on answers whose client
specs' names differ, so neither path was taken in it.

**Not done here.** The pair itself: the candidate paragraph is run against today's skill on these captures, with
its predictions registered on #3334 before the launch, and its record follows. The QA skill's text is unchanged.

**Who ruled.** The Spark lane, under the owner's 2.10 grant (2026-12-01); the order (a pair before the text) is
R5.19's, agreed by both lanes.

### R5.21 The pair: a skill's section can't give a client spec a place in a test task (2026-12-06; R5.19, R5.20; #3334; the 2.10 plan's item 5, its seventh part)

**What was run.** R5.19's replay pair, on the Spark on 2026-12-06 on deploy `dep_9467b24359e0` (main at
`90a9bfd5`). Predictions were registered on #3334 before each launch. Two stored `qa.test` captures of the private
product at one commit: one whose change holds a client script (2026-11-28) and a control whose change holds none
(2026-11-20). Three generations each, seed 7, baseline and skills arms. Counts only: the product is private.

| text in the QA image | client-script capture: generations that emit a client spec | suite findings there | control |
|---|---|---|---|
| today's skill | 0 of 3 | 0 in 3 of 3 | met 3 of 3, no client spec |
| candidate 1: a section "A client script" that asks for a client spec "as well" | 0 of 3 | 0 in 3 of 3 | met 3 of 3, no client spec |
| candidate 2: the section says a client spec is no test of the increment, and that the rule about scenario criteria is about the suite's tests | 0 of 3 | 0 in 3 of 3 | met 3 of 3, no client spec |

Each candidate's section was in the skills arm's prompt (59,630 characters with today's skills; 64,580 and 65,099
with the candidates'). No reply under either named the file's suffix. Each suite spec discriminated in every
generation, under every text.

**What held and what didn't.** Registered for each candidate: it makes its author write a client spec where the
change holds a client script (at least 2 of 3), and one such spec proves its change (at least 1 of 3). Both
failed, twice. The others held: today's skill writes none, the suite isn't traded away, no client spec is written
where there is no client script, and the example's invented names appear in no authoring.

**Why.** The captured task holds one test criterion and two scenario criteria, and what its change's client
script does is what the scenario criteria describe. Its prompt tells the author which files to write in three
places, and each excludes a client spec:
- the plan names one expected file, the suite's spec;
- the test scope says a test asserts only what one of the listed criteria requires
  (`request.increment_test_scope_appendix`);
- the scenario appendix says of a scenario criterion that "no test in any file asserts it"
  (`request.increment_scenario_criteria_appendix`).

The author obeyed them, which is what they were written for after the 2.0 Campaign froze a test nobody approved.

**What this settles.**
- **The QA skill's text is unchanged, and no client-spec section ships.** It is unproven, and a section can't be
  proved alone.
- **A client spec is written only where the task asks for one.** It needs a place upstream of the skill. The
  plan and the framing appendices are the MacBook lane's files, and the question went to it with the result.
- **The reporting binding of R5.19 is held** until that place is decided. It would run nothing in any cycle, and
  the answer shapes it: a file a plan names is owed, and R5.19's correction reads a named client spec as missing.
- **Parts that stand whatever asks for one:** the artifact type and its guard (R5.19), and the replay's judge
  (R5.20).

**About the instrument.** The second candidate was registered with three lines added to the scenario appendix.
The skills replay refused that run at validity ("its prompts do not line up") and authored nothing: it holds a
prompt to its capture, with the skills' section the only difference. So a change to a request template can't be
measured by a skills replay. The registration was amended before the client case ran, to the section alone. The
control had already run with the changed appendix in the image; its capture holds no scenario criteria, so its
prompt doesn't carry that appendix and its check against the capture passed.

**After the runs.** The QA image's two files match main's by sha256, and the loaded checks read 334 loaded, 0
not. The records are under `var/replays/client-specs-*` on the Spark; the candidates' texts are held beside the
private cases, outside the repository.

**The MacBook lane's read: a criterion, not the plan's file list** (2026-12-06, on the result). Proposed, and
not adopted here.
- A plan that names a client spec with no criterion for it orders a test that may assert nothing: the test scope
  lets a test assert only what a listed criterion requires. Either the author refuses, as it did here, or the
  test scope is loosened, and the test scope is what keeps a suite to what was approved.
- So a client spec would exist because a criterion needs it: a third kind beside the test and the scenario
  criterion, for client behaviour that can be read headless (a property a client script sets, a remote it fires
  and with which arguments, a value after an input). What a player sees stays a scenario criterion and a play.
- The plan would name the file because that criterion exists, by rule and not by the planner's judgement. A named
  client spec would then count as present by its type, and never as one of the suite's. The scenario appendix
  would keep its rule, client specs included, and the test scope would gain one line: a client spec asserts only
  a client criterion.
- It would be measured where it changes: a proposal replay on a stored capture (are client criteria written, and
  can they be read headless?), then a live capture for the test task.
- It is a new criterion kind across the change request, the gate's bar, the plan and two appendices, and the
  certification's claim reads suites and plays and needs none of it. The MacBook lane recommended placing it after
  2.10 as its own issue, and put that to the owner.

**The owner ruled on 2026-12-06, in the MacBook lane's session ("yes"),** to that lane's question: the
client-spec work stops for 2.10 at what is built, and the criterion design goes to 2.11.
- **2.10's part of item 5 is what is built:** the harness's programs and a client script under Lune in CI (R5.11,
  R5.14, R5.16), the runner (R5.18), the artifact type and the guards that keep a client spec out of every tree
  and every prompt (R5.19), the replay's judge (R5.20) and this record.
- **Not built in 2.10:** a section of the QA skill about client specs, the binding that runs one in a `qa.test`
  and reports it, a client criterion kind, and any change to the plan or the framing appendices for one.
- **Placed:** the design above is #3462, in the 2.11 plan's intake, with the binding and the skill's text behind
  it. Its done-when is that plan's to write. Adopting the design is not ruled: the ruling places it.
- **The remainder, ruled the same day in the same session ("hand it to the PC lane"):** the `dev-pc` profile's
  declaration of Lune, which neither lane has a box to test, is #3464. #3334 closes on its 2.10 part with this
  record.

**Who ruled.** The Spark lane ran the pair under the owner's 2.10 grant (2026-12-01); holding the text and the
binding followed the outcomes registered before launch. The owner ruled the stop and the placement, as above.

## R4. Revision 4 (2026-11-09): the composition as requirements and supply

**What prompted it.** SIP-0116, Agent Skillsets, was accepted on 2026-11-09. The owner split it from Capability-Backed
Agents after revision 3's *specialty* turned out to rebuild that SIP's assembly rules beside the stack and
development-profile seams. SIP-0116 leaves two things to this revision: the engine-neutral game contracts, "defined
once … and only as the first consumer needs them" (its §6.1), and the content of the Roblox skillsets (its §4.1).
**Where §R3 or §1–§9 differ, this section governs.** They're kept as the record of what was proposed. The companion's
§R4 is the engine half.

**The rule: the development profile requires, and the selected agents supply.**

**What stands from revision 3, unchanged:** the demonstration and its claim (R3.5, D1), the held-out separation, the
authority ceiling (§3a), Q47 and Q48, and §8's two definitions of done.

### R4.1 The composition is two declarations and a check

Revision 3 put the composition in a specialty that a squad profile named. Revision 4 has no specialty. §1's five
parts, each in one place:

| part | where it lives now | owned by |
|---|---|---|
| roster and models, and what each agent carries | the squad profiles `game-dev-roblox` (the Spark) and `game-dev-roblox-lite-14b` (the MacBook's machinery check). Each agent declares its `skillsets` | SIP-0075; SIP-0116 §5.2 |
| what the work requires | the `game_dev_roblox` development profile: its `platform` and, for each responsibility, the skillsets, contracts and modes it `requires` | SIP-0072; SIP-0116 §5.1 |
| reusable game-development capabilities | the game capability contracts (R4.2), declared once in `squadops.capabilities` | this SIP |
| engine-specific capabilities | the Roblox skillsets (R4.3): directories under `src/squadops/prompts/skillsets/` | this SIP for their content; SIP-0116 §4 for the spec |
| engine and tool providers, with permissions | the companion's providers. A skillset requests their operations and grants nothing (§3a) | the companion's R4.2; SIP-0116 §8 |
| the game itself | the Project: `z_tower-ascension`, a private copy, with a local place file (D2) | SIP-0112 |

```yaml
# the game_dev_roblox development profile: what the work requires
platform: {id: roblox, variant: studio-place}
requires:
  strat:
    - skillset: roblox-increment-design
      needs:
        - {contract: game.increment_design}
  dev:
    - skillset: roblox-luau-dev
      needs:
        - {contract: game.gameplay_implementation}
  qa:
    - skillset: roblox-studio-qa
      version: ">=1"
      needs:
        - {contract: game.unit_tests, mode: headless}
        - {contract: game.scenario_verification, mode: play}

# the game-dev-roblox squad profile: who supplies it (the other agents declare none)
- { agent_id: nat, role: strat, serves_roles: [strat], skillsets: [roblox-increment-design] }
- { agent_id: neo, role: dev,   serves_roles: [dev],   skillsets: [roblox-luau-dev] }
- { agent_id: eve, role: qa,    serves_roles: [qa],    skillsets: [roblox-studio-qa] }
```

- **Ownership runs one way, and neither side names the other.** The profile says what the work needs. The squad
  says what its agents carry. Cycle preflight compares them on the agent each responsibility routes to (SIP-0116
  §5.3 and §9). R3.2's "the profile names the specialty" and §3's and §6's `composition:` reference are withdrawn.
- **The operator selects the squad** (Q56). A squad that lacks a required skillset is refused at creation with the
  squad, the skillset and the responsibility named. Nothing recruits a replacement.
- **Bindings are by contract over a task type.** R3.2's "by task type" stands, one level up: a requirement names the
  contract, and the contract names its task type. §3's `augmented_by` is the case where a contract sits over an
  existing planned type (`development.develop`, `qa.test`). Two required skillsets adding to one capability are
  refused (Q62).
- **The authority ceiling (§3a) stands,** in SIP-0116 §8's words: a skillset requests tools and grants nothing. A
  role's permission is what its skillset requests, within the authority that already governs the operation.
- **A squad can carry skillsets for several stacks.** Only what a cycle's work requires is loaded, so the Roblox
  squad's agents run an ordinary web cycle exactly as `full`'s do.

### R4.2 The game contracts, defined once

Each contract is engine-neutral: what the work is, the task type it runs as, the evidence it must produce in
SIP-0096's vocabulary, and the verification modes it may run in. A platform's skillsets specialize them (R4.3), and a
platform adds no core task type.

| contract | task type | what the work is | evidence it must produce | modes |
|---|---|---|---|---|
| `game.increment_design` | `strategy.propose_increment` | one bounded increment: the backlog item, a player-facing criterion, and a play scenario for each criterion, written before development | the change request, with each scenario in the form its verification contract reads. The scenario and its expected outcomes are frozen by digest before development | none |
| `game.gameplay_implementation` | `development.develop` | a gameplay change in the engine's language, inside the change request's footprint | source files inside the footprint, judged by the cycle's typed checks as any `development.develop` output is | none |
| `game.unit_tests` | `qa.test` | a suite for the game's logic | one executed-passed, executed-failed or not-executed result per test, read per test id from the runner's own output. A run that collected nothing reads not executed | `headless`, `editor`, `play` |
| `game.scenario_verification` | `qa.run_remote_operation` | one frozen player scenario, run against the candidate | one record per declared assertion (the companion's R3.7). `passed` and `failed` are executed; `missing`, `setup_failed`, `unsupported_input` and `wrong_context` are not executed. Each run names the source revision and the scenario's digest | `play`, `multiplayer` |

- **Four contracts, because the first consumer needs four** (ruled by the owner on 2026-11-09, "approve as
  recommended"). SIP-0116's worked example (its §16) shows the dev and QA
  requirements and is marked illustrative. `game.increment_design` is added here: the accepted claim (D1) has
  strategy write each play scenario, and a scenario the harness can't read fails every run as `setup_failed`.
- **§5's role table stands as the generic responsibilities,** with each role's contract:

  | role | contract in the first milestone |
  |---|---|
  | strategy | `game.increment_design` |
  | dev | `game.gameplay_implementation` |
  | QA | `game.unit_tests` and `game.scenario_verification`, and its statement of what wasn't executed |
  | builder | none (below) |
  | data, lead | none: their steps are the base set's, unchanged |

- **The builder has no step in the first milestone** (ruled the same day). `builder.assemble` isn't offered on a repository-backed
  increment (SIP-0116 §16, today's rule in `_plan_authoring_service.py`). So R3.4's source manifest is derived by
  the operation's staging step from the candidate tree: the path, digest and script class of each script, by the
  repository's own mapping (the companion's R3.6). It's computed, never authored.
- **Not defined yet,** each waiting for a consumer and its own proposal: a build contract in `build` mode (a Unity
  player, a Roblox place build), capture as a contract of its own, a `multiplayer` specialization, and a designer's
  contracts (R4.4).
- **§5's eight declarations map onto the two specs.** Output artifacts and evaluation checks are the contract's
  evidence. Skills, prompt guidance and tool access are the skillset's. A missing prerequisite is SIP-0116's
  availability outcome at creation and `not_executed` at run time.

### R4.3 The Roblox skillsets: the first specialization

Platform `roblox`, variant `studio-place`: a local place file opened in Roblox Studio.

| skillset | role | specializes | skills | prerequisites and tools |
|---|---|---|---|---|
| `roblox-increment-design` | strat | `game.increment_design` | `play-scenario-authoring`: the scenario form the harness reads (setup that passes the title screen, input by instance path, each assertion's id and its server or client context), and asking for a change's effect on saved state | none |
| `roblox-luau-dev` | dev | `game.gameplay_implementation` | `luau-gameplay`: the client and server split, replication, and the repository's script layout; `shared/luau-conventions` | none |
| `roblox-studio-qa` | qa | `game.unit_tests` in `headless`; `game.scenario_verification` in `play` | `luau-test-loader`: the loader for instance-tree requires, as a resource, and where tests live; `studio-play-scenario`: reading assertion records and stating what wasn't executed; `shared/luau-conventions` | prerequisites: `lune`, `roblox-studio`. Tool: `play_scenario`, of `roblox-studio`, at the `worker` location |

- **The skills follow Q47,** which SIP-0116 §7 makes the rule for every skill: a frontier model drafts, the owner
  approves, and each is replay-tested on the models that will run it, including on a missing prerequisite.
- **They take what the first Luau probe found (S6, R3.4):**
  - the test loader and the test location are `luau-test-loader`'s. How the loader reaches the product's tree
    (emitted by QA and checked by digest, or placed when the product is prepared) is settled by that skill's replay
    test in phase 2f;
  - effects on saved state are `play-scenario-authoring`'s;
  - a task's context including the module that owns its concept is context selection, measured at the full-path
    gate (R3.5). It's SIP-0112's, and no skill supplies it;
  - the emission parser's tolerance for a missing fence is a core change, in phase 2f.
- **Skills cross the correction path by lineage** (SIP-0116 §7.1): a dev repair of a failed scenario loads
  `roblox-luau-dev`'s skills, and a re-run of the operation loads none.
- **Naming (Q68, ruled 2026-11-09):** the ids keep SIP-0116's platform-first form, so every Roblox skillset sorts
  together. SIP-0116's examples write the dev skillset's id without the prefix (the companion's R4.8).

### R4.4 A designer, and the plugin trigger

- **R3.3's finding stands:** a designer's own kinds of authored work need task types of their own, added to the
  central enum in a `design.` domain, each by its own proposal (SIP-0116 §6.3).
- **A designer is then a third declaration of the same kind:** contracts over the `design.` types, a skillset that
  specializes them, and an agent that carries it. Q48 stands: an optional, separate roster identity, and the first
  demonstration uses strategy alone.
- **The trigger of R3.1 and R3.3 is retired with the specialty.** Packaging is Capability-Backed Agents', in 3.x: a
  capability pack carries skillset directories unchanged and adds discovery, installation and providers (SIP-0116
  §4.3 and §11).

### R4.5 The demonstration and delivery

**R3.5 stands as written,** with one word changed: the full-path gate runs representative tasks through *skill*
loading. The counted claim, the separate repair diagnostic and the held-out separation are unchanged.

**The dependency order** replaces R3.6's:
1. SIP-0116's phases 1 and 2 (its ledger);
2. phase 2a: the game contracts (R4.2), with the companion's `qa.run_remote_operation`, proved with a fixture
   provider;
3. the companion's phases 2b–2e, with SIP-0116's phase 4;
4. SIP-0116's phases 3, 5 and 6;
5. phase 2f, the squad: the `game_dev_roblox` profile, the three skillsets with their replay tests, and the squad
   profiles. **The profile's requirements are switched on only after SIP-0116's phases 2–6 have shipped** (its §14);
6. phase 2g, the product;
7. phase 3, the demonstration;
8. later, Unity.

The ledger is re-cut to match. **§8's two definitions of done stand.**

### R4.6 Decisions and the prior rulings

| ruling | revision 4 |
|---|---|
| **Q45** (F1 may precede 3.x through an amendment in Capability-Backed Agents) | **answered by the split:** SIP-0116 is the part that precedes 3.x, and Capability-Backed Agents records it as its §28 |
| **Q46** (Switchboard as the loader) | **deferred, not reversed:** it stays Capability-Backed Agents', in 3.x. SIP-0116 builds no loader |
| **Q47** (frontier-drafted, owner-approved, replay-tested skills) | **stands,** and is now the rule for every skill (SIP-0116 §7) |
| **Q48** (an optional designer, a separate roster identity) | **stands** (R4.4) |
| **Q51** (an amendment or a note in Capability-Backed Agents) | **ruled 2026-11-09: the amendment,** its §28, written on SIP-0116's PR |
| **D1, D6, D9** | **stand.** D9: accepted 2026-11-10, after the companion. D6: SIP-0116's phases and this work build in the MacBook worktree during 2.7, and nothing merges before 2.8 opens |
| **D7, D8** | **stand,** read as the companion's R4.4 and R4.8 say |
| **Q68** (skillset ids under D8) | **ruled 2026-11-09:** SIP-0116's platform-first form, with `roblox-luau-dev` |

---

## R3. Revision 3 (2026-11-08): the composition on an in-tree seam

**What prompted it.** The owner asked for game development proved without building a plugin architecture first,
and without closing the door on other specialists such as a designer. The game-dev-roblox plan
(`docs/plans/game-dev-roblox-plan.md`, PR #2972) is that design. Its spikes ran on 2026-11-08, its gate came out
go, and **the owner accepted its decisions D1–D10 the same day** ("accept D1-D10, write revision 3"). **Where §1–§9
differ, this section governs, and §R4 governs both.** They're kept as the record of what was proposed. The companion's
§R3 is the engine half. Its *specialty*, its profile field and its *playbooks* are superseded by §R4.

### R3.1 F1 becomes the in-tree seam

**F1's foundation (§4) isn't built in this revision.** Each of its pieces maps onto a seam the framework already
has, and the plugin machinery waits for a trigger (the companion's R3.1):

| F1 piece (§4) | in revision 3 |
|---|---|
| discovery (Switchboard) | the bootstrap's specialty table. **Switchboard is deferred, not reversed (Q46):** it stays the presumptive loader when the trigger fires |
| versioned contracts, `requires_spi` | the specialty's declaration and its digest. The SPI waits for the trigger |
| explicit bindings | the handler registry (by task type and role) and the squad profile's `serves_roles` |
| scoped context loading | playbooks and fragments loaded by the specialty's handlers for their own tasks, and nowhere else |
| mediated tools | typed operations through the worker, deny-by-default; `execute_luau` only through the harness (D5) |
| native runner and result providers | the Luau runner (#2906, core: a language) and the specialty's result reader |
| preflight at creation and at the plan gate | kept, against the resolved specialty |
| the Campaign snapshot | the specialty's digest in the profile snapshot hash; every cycle compares, and a difference stops the Campaign with a named reason |

**So Q45's exception is no longer needed for this work.** Nothing of Capability-Backed Agents' mechanism is built,
so there is nothing to amend there. Whether that SIP still takes the amendment Q45 called for, or only a note
naming this seam as the starting point of its §17 split, was **Q51** (R3.7). It was first ruled the note, then
re-ruled on 2026-11-09: the owner pulled §21 and §27 forward into Agent Skillsets, which that SIP records as an
amendment.

### R3.2 The composition, as the specialty and its profiles

§1's five parts, each in one place, on the seam:

| part | where it lives now |
|---|---|
| roster and models | the squad profiles `game-dev-roblox` (the Spark) and `game-dev-roblox-lite-14b` (the MacBook's machinery check), each with a new `specialties: [game-dev-roblox]` field |
| reusable game-development capabilities | **not split out yet.** Content shared across engines gets its own name (`game-dev-common`) only when a second engine needs it |
| engine-specific capabilities | the `game-dev-roblox` specialty: fragments, playbooks and resources in its package |
| engine and tool providers, with permissions | the specialty's operations and its adapter (the companion's R3.6) |
| the game itself | the Project: `z_tower-ascension`, a private copy, with a local place file (D2) |

- **The one direction of ownership (§3) stands:** the profile names the specialty, and the specialty supplies
  operations, handlers and permissions. A specialty never imports a profile.
- **§3's YAML composition is replaced** by the profile field and the specialty's declaration. Its version pins
  become the specialty digest.
- **Bindings are by task type,** not by capability name:
  - strategy's change request rides the existing framing steps;
  - code is written and repaired by `development.develop` and `development.repair` with the specialty's context.
    That is the "augment" case, declared in the specialty's handler table;
  - QA's Studio work is `qa.run_remote_operation` with an operation id.
- **The authority ceiling (§3a) stands as written.** A role's permission is the intersection of what it requests,
  what the specialty grants and the existing authority. The lead recommends, and the existing controls rule.
- **Planning becomes property-driven** (the companion's R3.5): a `TaskType` property marks the types a planner may
  offer, set on today's three and `qa.run_remote_operation` only.

### R3.3 A designer, after the paper test

The plan's spike S5 tested whether the seam could describe the Iris design role (Capability-Backed Agents §13)
with no core change. **A partial pass:**
- the seam carries a designer's identity, handlers, resources and permissions, and §25c's binding to an existing
  agent;
- **its own kinds of authored work don't fit.** Applying a design system, reviewing UX and authoring design
  acceptance are new kinds of work, not tool-backed operations, so they need task types of their own: members of
  the central enum in a `design.` domain, under #559's rules.

**So:**
- a specialty adds operations, handlers, fragments, playbooks and resources without a core change;
- a specialty that adds a new kind of authored work adds its task types centrally, and makes them plannable through
  the property;
- **a second specialty needing its own task types is a trigger for the plugin machinery,** starting with a
  host-owned task-type lookup.

**Q48 stands:** the first demonstration uses strategy alone, and a designer is an optional, separate roster
identity.

### R3.4 The roles (§5), as the first milestone has them

- **strategy:** a change request with a player-facing criterion and its play scenario, frozen before development;
- **dev:** Luau inside the footprint;
- **QA:**
  - logic tests run headless under Lune, through the specialty's test loader;
  - `qa.run_remote_operation` for play scenarios;
  - a statement of what wasn't executed;
- **builder: the source manifest** (path, digest and script class per script). **No place build in the first
  milestone,** because the adapter writes the scripts into the copy's place itself (D10);
- **data:** measurements from executed runs;
- **lead:** recommendations only.

**The playbooks follow Q47,** and take what the plan's first Luau probe (S6) found. Six samples from the Spark's
27b model were correct in their Luau and Roblox API use in all six. The gaps were things a specialty supplies:
- **the test loader** for the game's instance-tree requires, and a convention for where tests live. Neither of
  S6's test files ran anywhere as delivered;
- **each task's context includes the module that owns its concept.** S6's one logic error came from a missing
  helper module;
- **the emission parser tolerates** a missing fence and a path line outside its fence;
- **change requests ask for effects on saved state at deploy.**

### R3.5 The demonstration (§7), revised

**Counted (D1):** a squad on the Spark takes **two small increments** of the copy from design to accepted source,
each proved in a real play session. For each:
1. the criterion and its scenario are frozen before development;
2. **the criterion fails on the accepted baseline,** so it discriminates;
3. dev writes the change;
4. QA's operation syncs the candidate, plays the frozen scenario and reads its assertion records;
5. **the criterion passes on the candidate,** and the Campaign's gate accepts the source.

A correct first candidate is acceptable. The second increment re-runs the first's frozen checks.

**The repair path is a separate diagnostic,** labelled apart from the counted evidence:
- a pre-registered, seeded behavioural defect;
- the unchanged verifier fails as an executed behavioural failure;
- the repair is routed;
- **the same verifier, by digest, passes.**

It proves the correction route and is not model evidence. **§7's step 5, which required a defect inside the counted
run, is replaced.**

**Before the counted run:**
1. a full-path gate: representative tasks through the real prompt budget, scoped context, playbook loading and
   reader, with context selection measured;
2. then a machinery rehearsal on `game-dev-roblox-lite-14b`.

The counted run is handed to the Spark as a run plan.

**S1 settled the condition on the claim:** input works in an unattended play session, so the claim stands as
written.

**What the evidence won't show:** how the game feels, what it looks like, more than one player, and parts, models or
UI built in Studio.

**Independent QA evidence and the held-out separation (§7) stand.** The scenario is public QA verification, and no
role gains held-out access.

### R3.6 Delivery

The dependency order replaces §7's:
1. phase 2a, the seam with a fixture specialty;
2. the companion's phases 2b–2e;
3. phase 2f, the squad;
4. phase 2g, the product;
5. phase 3, the demonstration;
6. later, Unity.

The ledger is re-cut to match. **§8's two definitions of done stand.**

### R3.7 Decisions and the prior rulings

**The plan's decisions, accepted 2026-11-08, as they touch this SIP:**
- **D1:** the claim, and the repair diagnostic apart (R3.5);
- **D6:** parallel development during 2.7: the MacBook worktree and rehearsals only; no merge, migration, profile
  activation, worker registration or deployment in 2.7's runtime;
- **D7:** the task type and property-driven planning (R3.2);
- **D8:** `game-dev-<engine>` naming;
- **D9:** this revision, and acceptance after renewed review.

| ruling | revision 3 |
|---|---|
| **Q45** (F1 may precede 3.x through an amendment in Capability-Backed Agents) | **replaced:** F1 becomes the in-tree seam (R3.1), which builds nothing of that SIP |
| **Q46** (Switchboard as the loader) | **deferred, not reversed:** the presumptive loader when the trigger fires |
| **Q47** (frontier-drafted, owner-approved, replay-tested skills) | **stands,** with S6's items (R3.4) |
| **Q48** (an optional designer, a separate roster identity) | **stands,** refined by the paper test (R3.3) |

**Q51, ruled by the owner on 2026-11-09, then re-ruled the same day:** Capability-Backed Agents, given that
nothing of its mechanism is built here.
- **The options:**
  - write the amendment Q45 called for;
  - or keep only a note in its header, naming this seam as the starting point of its §17 split.
- **First ruled: the note** ("note is fine"), on the reasoning that an amendment records a design change and none
  had been made. **Re-ruled the same day: the amendment.** The owner pulled §21 and §27 forward into Agent Skillsets
  ("agree, pull it forward and draft the assembly SIP"), which is a design change to that SIP, recorded as its §28.
  Its 3.x deferral of everything else and its premise correction (§5's deleted skill layer) are unaffected.

---

## 1. Summary

A **squad composition** is what makes a squad a game squad. It has five parts, and each lives in exactly one
place:

| part | what it is | where it lives |
|---|---|---|
| roster and models | which identities, which roles, which models | the squad profile (existing), which references the composition |
| reusable game-development capabilities | what each role does on any game | the **game-development pack** |
| engine-specific capabilities | what each role does on a Roblox game | the **Roblox pack** (and later Unity's, Godot's) |
| engine and tool providers, with permissions | the operations a role may invoke, on which workers | the game SIP's engine plugin; the composition requests, bounded by existing authority (§3a) |
| the game itself | the brief, goals, source, assets and acceptance criteria | the **Project** (SIP-0112, Project Goals and Backlog) |

A selectable **Roblox Game Dev Squad** is a named, versioned composition of those parts. A pack holds
expertise and never a named identity, and a Project holds the game and never expertise.

## 2. Motivation

The owner wants SquadOps to build and improve a real Roblox game, and later games on other engines. The game
SIP covers engine integration. What it leaves open is how the squad knows how to do game work: what the
strategy role asks for in a game increment, what QA counts as evidence that a game works, and how the builder
assembles a place. Today a role's expertise is its prompt fragments, the same for every Project. A game
needs more of it, loaded only where it applies, versioned, and checked before the plan is validated.

Capability-Backed Agents designed most of this, and was deferred to 3.x. This SIP takes the smallest part
of it a game squad needs, so a first Roblox squad doesn't wait for the whole umbrella.

## 3. The composition

**One direction of ownership** (the second outside review): **the squad profile supplies identities and
models, and references a composition. The composition supplies capability requirements and bindings.** A
composition never imports a profile.

```yaml
# config/squad-profiles.yaml (existing): identities and models, and the composition it uses
roblox-game-dev-squad:
  agents: [lead, strat, dev, qa, builder, data]   # with their models, as today
  composition: roblox-game-dev@1

# the composition: what the roles can do, and nothing about who they are
composition: roblox-game-dev
version: 1
packs: [game-dev@1, roblox@1]
providers: [squadops-engine-roblox@0.1]
bindings:                       # capability → role; each named, none implied
  strategy.design_increment:   {role: strat, from: game-dev@1}
  development.implement:       {role: dev,   from: game-dev@1, augmented_by: roblox@1}
  qa.play_scenario:            {role: qa,    from: roblox@1}
  builder.build_place:         {role: builder, from: roblox@1}
requested_operations:           # what each role asks to invoke (§3a bounds it)
  qa:      [run_studio_script, play_scenario, capture]
  builder: [build_place]
  dev:     [run_studio_script]
```

- **Augment or replace, declared per binding, never by load order.** `augmented_by` adds an engine pack's
  skills and checks to a generic capability. A binding naming only an engine pack replaces it. Two packs
  claiming one capability without a declared relationship are refused at preflight.
- **A specialist is routed by capability, not by role.** Today a profile may not enable two agents for one
  role (`src/squadops/cycles/profile_utils.py`). An optional designer is therefore bound to named capabilities
  (`strategy.design_increment` with `{agent: designer}`), with a declared handoff to strategy. That routing
  is part of F1 (§4), and until it exists, the first demonstration uses strategy alone (Q48).

### 3a. The authority ceiling

A composition **requests** operations, and never authorizes beyond what already exists. **A role's effective
permission is the intersection** of what its capability requests, what the composition grants, and the
existing authority: the approved roster and runtime, and the Project's policy (its publishing governance,
SIP-0112). Installing a pack or writing a composition can't, on its own, authorize publishing, unrestricted
scripts or source changes outside the change request's footprint. **The lead produces acceptance and
publication recommendations.** The recorded ruling and the authorization stay with the existing controls: the
Campaign's gates and the Project's publishing approval.

- **Resolved at Campaign creation** from declared configuration, never inferred from the objective
  (Capability-Backed Agents §27b). The resolved composition (every pack, plugin and skill version) is pinned
  in the Campaign's snapshot, so every cycle of the Campaign runs the same one.
- **Known before plan validation.** The task types and checks a composition adds are declared, so the plan
  validator knows them offline (§27a). A plan naming a task type the composition doesn't serve is refused at
  the plan gate, before dispatch (§27c).

## 4. The foundation (F1): the smallest part of Capability-Backed Agents

| piece | what it does | from Capability-Backed Agents |
|---|---|---|
| **discovery** | packs and engine plugins are found and loaded by one host-owned loader (Switchboard, as the console's plugins are) | §21, "Switchboard is the substrate" |
| **versioned contracts** | a pack's manifest is data: its capabilities, skills, tool requirements, artifacts and checks, with `requires_spi`. A mismatch refuses the pack at preflight | §21, "packs ship code against a narrow SPI" |
| **explicit bindings** | a composition binds each capability to a role. Nothing binds itself | §8, §25c |
| **scoped context loading** | a skill (`SKILL.md`, progressive disclosure) is loaded into the context of a task whose capability declares it, and nowhere else. Never dispatched, never seen by the planner | §21's taxonomy |
| **mediated tools** | a pack's handler reaches a tool only through the SPI's tool invoker, for an operation the composition permits, and every invocation is evidence | §21, §9 |
| **native runner and result providers** | an engine plugin's test runner and result reader are used by the existing verification path, as a product's derived-profile runners are | (new here; SIP-0112 H.4's shape) |
| **preflight** | at creation: every pack, plugin and worker requirement resolvable. At the plan gate: every task type in the plan servable by the composition | §16, §27c |
| **the Campaign snapshot** | the resolved composition pinned with the Campaign | §27d |

**Not in F1:** duty-shaped capabilities, working-set memory authority, pack lifecycle beyond install and pin,
console surfaces, and the other packs Capability-Backed Agents names. Those stay with the umbrella.

## 5. The roles' capabilities and handoffs

Every capability declares the same eight things. The table gives each role's; the packs hold the content.

**Each capability declares:**
1. **required context:** what it reads (the game brief, the goals, the accepted source, earlier evidence);
2. **prompt guidance:** task-specific fragments, through PromptService (no inline text);
3. **skills:** the playbooks loaded for it, by name and version;
4. **tool access:** the operations it may invoke (§3's permissions);
5. **output artifacts:** what it must produce;
6. **evaluation checks:** what judges those artifacts;
7. **handoff:** what the next role receives;
8. **missing prerequisite:** what happens when its context, a tool or a worker is unavailable. It always stops
   with a named reason and never improvises (SIP-0096's not executed).

| role | capability | owes | judged by | hands to |
|---|---|---|---|---|
| **strategy / design** | the player experience, the core loop, progression, a bounded increment with measurable playtest goals | a change request naming the backlog item, its player-facing criteria and a playtest scenario for each | criteria observable in a play session; one increment's scope | lead (feasibility), then dev and QA |
| **development** | engine architecture, gameplay, debugging; client and server, replication and persistence rules where the game has them | source changes inside the footprint | the plugin's static and editor checks; the client/server rule checks the pack declares | builder, QA |
| **QA** | logic tests, integration tests, actual gameplay tests through a play scenario; device and multiplayer checks where applicable; whether the evidence suffices | the tests, the scenario runs and their evidence, and a sufficiency statement naming what was not executed | executed results read per test; a gameplay claim only from a play session | lead (acceptance), dev (defects) |
| **builder** | asset import, compilation, assembly, packaging; a reproducible runnable artifact | the place or player build, its build report and hashes | the plugin's build operation; the artifact reproduces from the same revision | QA (the build under test) |
| **data** | playtest telemetry, performance, balance and delivery measurements | a measurement report on the increment | measurements read from executed runs, never estimated | lead, strategy (the next increment) |
| **lead** | feasibility, scope, handoff review, repair coordination, and acceptance and publication **recommendations** | recommendations, with reasons; the rulings stay with the existing controls (§3a) | the gate's existing rules | the Campaign |

**An optional specialist** (a game designer, for example) is a roster choice in the composition. It takes the
strategy role's design capability, and the strategy role keeps scope and goals. No pack names an identity.

## 6. Profiles reference the composition

A squad profile names a composition and version (`composition: roblox-game-dev@1`) and adds nothing of its
content. A request profile (SIP-0114's workflow) is chosen independently. A Roblox squad runs the
`campaign-increment-source` workflow, or any other, without a second copy of either.

## 7. The first end-to-end acceptance demonstration (F5)

**One small Roblox game increment** shows the whole chain, with each handoff recorded:
1. **design:** strategy's change request, with a player-facing criterion and its playtest scenario;
2. **implementation:** dev's source change;
3. **build:** builder's place artifact;
4. **an actual player scenario:** QA drives a play session on the worker and reads the criterion's assertions
   from it;
5. **a defect and its repair, on the same verifier:** the scenario fails as an executed behavioural failure,
   its defect is routed, the repair lands, and **the same scenario, unchanged, passes**;
6. **accepted source:** the Campaign's gate and the product's runner accept it, onto the campaign branch.

**What each run records** (the second outside review): the approved scenario's and assertions' digest, the
tested source revision and the build's identity. A pass after the repair counts only if the scenario digest
is the one that failed. A verifier changed to pass is a new verifier, not a repair.

**Independent QA evidence:** the play session's evidence is produced by QA's operation, on the worker, and
read by the plugin's result reader. Never by the role that wrote the code. **QA execution is not held-out
evaluation.** The public gameplay scenarios reach QA. A private evaluator scenario and its expectations
(SIP-0113's held-out suite) stay isolated from every role and are read only by the evaluator.

**The second increment re-runs the first's frozen checks** (SIP-0109's accumulated acceptance), so "without
breaking the first" is executed, not assumed.

**The dependency order:** F1, proven with a **fixture provider** (registration, binding, invocation and the
result-provider contract, with no worker), then the game SIP's M0 (real remote-worker execution), then its
R-1 (Roblox integration), then F2–F4 (the packs and the composition), then F5 (this demonstration), then F6
(Unity).

**Then Unity (F6),** as the next provider, to show the pack and plugin contracts hold for an engine with a
different test model.

## 8. Two definitions of done, verified separately

| statement | whose | verified by |
|---|---|---|
| **engine integration works** | the game SIP (R2.10) | per engine: the plugin loads and pins, operations run on a matched worker, results read per test, unexecuted modes read not executed, editor changes return as revisions |
| **the squad can build and improve a playable game** | this SIP | §7's demonstration read live: each handoff's artifact present, the player scenario executed, a defect repaired with the same verifier passing, the source accepted. Then a second increment on the same game, accepted with the first increment's frozen checks re-run and passing |

Neither implies the other. An engine can integrate cleanly while the squad can't yet build a game on it.

## 9. The rulings (2026-10-31)

Ruled by the owner's outside reviewer, under the owner's delegation ("I'll have the reviewer answer the open
questions"):

| # | question | ruled |
|---|---|---|
| Q45 | Capability-Backed Agents' 3.x deferral: may F1 land first? | **yes, F1 only,** through an explicit recorded amendment in Capability-Backed Agents. Duties, memory authority, console management and the rest of the umbrella stay deferred. **This scope exception doesn't place the work in a release** |
| Q46 | Switchboard as the loader | **yes:** its discovery and loading, with SquadOps-owned contracts and the runtime SPI. Sharing the loader doesn't mean engine operations run inside the console |
| Q47 | who authors a pack's skills | **a frontier model drafts, the owner approves, and each is replay-tested before its first release:** on representative tasks, on prerequisite failures, and for honest evidence, with the intended runtime models, plus engine-backed tests where they apply. Model-written prose alone is not release evidence |
| Q48 | an optional game-designer specialist | **an optional, separate roster identity, with no new mandatory framework role.** The first demonstration uses strategy. A designer is enabled only with explicit capability-level routing and a design-to-strategy handoff (§3), and strategy keeps scope and the proposal |
