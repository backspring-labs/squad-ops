# 3.0 context: the Factory as a proving ground

**What this is.** Context for the 3.0 plan, written by the development lanes on 2026-12-23 for #3543, as the 2.11 plan's
§11 asks. It says what exists, what constrains it, what works, what is missing and what nobody has decided. It isn't a
design: it recommends nothing, orders nothing and places nothing in a release. The five pillars are a proposal and "not a
ratified scope", and the 3.0 plan is the work of the team that starts that line.

**How it was made.** It was read from the code, the SIPs, the records and the issues at main `0d5bfe029`. Line numbers hold
at that commit: `git show 0d5bfe029:<path>`. Nothing was run unless a line says so. The other four documents and the list
of what 3.0 inherits are in `docs/plans/3-0-context.md`.

**Short names.** `PLAN` is `docs/plans/2-11-0-plan.md`. `P210` is `docs/plans/2-10-0-plan.md`. `MATRIX` is
`docs/plans/2-11-commissioning-matrix.md`. `VS/` is `docs/plans/verification-sets/`. `DRIVER` is
`scripts/dev/verification_set_driver.py`. `RUNBOOK` is `docs/ops/CAMPAIGN_RUNBOOK.md`. `PORTFOLIO` is `sips/PORTFOLIO.md`.
`SIP-0113:98` is line 98 of that SIP's file, and a bare `:98` is a line of the file named just before it. "The operator" is
the outside party that supervises Campaigns. "A lane" is a maintainer's session.

**In short:**

1. **No document says what the Factory includes.** The 2.11 plan says it carries meaningful real workloads and isn't
   only a synthetic benchmark of models.
2. **SquadOps already measures itself in twelve ways,** from the replay of one model call to a counted Campaign.
3. **What has been compared:** engines, recipes, models on single cycles, the squad against one agent, a lesson, a prompt
   and two fixes. No model or engine has been compared by the increments a Campaign got accepted.
4. **What keeps a Campaign counted, alone and undisturbed is procedure, not code.** A design that would enforce part of
   it waits for the owner (#3541).
5. **Much of the evidence is only on the deploy's box,** and reading it needs a shell there. An increment on a product
   with its own repository can't be replayed outside its Campaign (#3688).
6. **No Campaign can be read as reliable yet,** because one of the rate's four inputs is always unread.

**What the words mean today.**
- "The Factory" is one of five pillars the plan keeps "as the review proposes them and not a ratified scope" (`PLAN:589-591`). It "carries meaningful real workloads" and "isn't treated only as a synthetic benchmark of models" (`PLAN:593`).
- This reading found no document that defines it further. The 2.10 plan names it twice, as out of scope (`P210:207`, `P210:528`). In the code a "factory" is an adapter factory (`docs/architecture/composition-roots.md:82`).
- "Proving ground" is also the Test Bay proposal's phrase, for a separate GitHub-backed environment that is "not scheduled" (`sips/proposed/SIP-Campaign-Self-Improvement-and-Test-Bay-Requirements.md:26-47`).
- **The idea is older than the word.** On 2026-09-28 the owner named two loops. In the inner one the squad evolves an application. In the outer one the framework is changed from what those Campaigns show (`docs/plans/post-1-8-2-roadmap-reconciliation.md:27-36`). An idea document of 2026-10-01 calls 2.0's Campaign its "initial proving ground", and ranks the framework's improvement first and the application's delivery second (its header and §1; it is listed at `SIP-0113:31`). Another, of 2026-10-04, became SIP-0113 in part, and the rest of it stands as that SIP's charter (`docs/ideas/outcome-oriented-campaign-evaluation.md:3-13`).

## 1. What exists today
### 1.1 The ways a workload runs as a measurement
| what runs | tool | what it compares |
|---|---|---|
| Verification set: standalone cycles on one frozen deploy | `DRIVER` `shakeout`, `roll` (`DRIVER:7287`) | one deploy with its registered predictions |
| Comparison window: interleaved pairs of cycles | `DRIVER` `window` (`DRIVER:7316-7327`) | the squad with the solo arm, and nothing else (`DRIVER:1564-1603`) |
| Chain: cycles back to back, no person between them | `DRIVER` `chain` (`DRIVER:7328-7335`) | recovery under placed faults (`VS/README.md:149-177`) |
| Campaign: counted, rehearsal or diagnostic | `squadops campaigns` (`src/squadops/cli/commands/campaigns.py:83`) | each increment with the Campaign's own calibration |
| Reference increment: one pinned change request | `scripts/dev/launch_reference_increment.py:1-21` | one deploy with another |
| Increment replay, outside its Campaign | `scripts/dev/replay_increment.py:1-26` | one deploy with another |
| Authoring replay: one stored task input | `scripts/dev/run_authoring_replay.py:1-87` | lessons, skills, or two copies of the code |
| Engine replay: stored model calls | `scripts/dev/engine_replay.py:1-47`, `scripts/dev/engine_arms.py:1-44` | two recipes, or one at two stream counts |
| Replay of stored failures | `scripts/dev/convergence_replay/cli.py:1-11`; `scripts/dev/replay_plan_defect_rule.py`, `replay_play_analysis.py`, `replay_script_error_attribution.py` | a changed function with the stored outcome |
| Scripted run, no model | squad `machinery` (`config/squad-profiles.yaml:115-120`) | the machinery alone |
| Matched play set, no cycle | `scripts/dev/measured_play_set.py:1-41` | play times before and after a change |
| Held-out reading of a built tree | the evaluator (`src/squadops/scenarios/evaluate.py:369`), `scripts/dev/read_scenarios.py:1-33` | the tree with scenarios the squad never saw |

### 1.2 The components
- `src/squadops/scenarios/`: held-out scenarios, suites and pins, the evaluation of a tree (`evaluate.py:369`), a reviewer's play sets (`play_sets.py:52-103`) and their evaluations (`held_out_evaluations.py:108`). A scenario's surface is an HTTP endpoint or a page (`src/squadops/scenarios/models.py:25-30`).
- `src/squadops/outcomes/`: what is read from those records: contribution per increment (`contribution.py:33-41`), quality changes (`quality_deltas.py:253`), the intervention ledger (`ledger.py:1-11`), reliability by work class (`aor.py:97-116`).
- `src/squadops/campaigns/`: the evidence package and digest (`evidence.py:88-198`), the per-increment scorecard (`scorecard.py:1-16`), proposals approved at first ruling (`first_pass.py:46`), the reference increment's pins and report (`reference.py:56-186`), seven safety guarantees (`safety_guarantees.py:42-49`), model use (`model_use.py:50`), the quiet-box decision (`src/squadops/campaigns/box.py:110-129`).
- `src/squadops/cycles/`: `deploy_record.py:55-101` (images, model digests, the engine's command line and recipe, squad-profile versions), `cycle_assessment.py` (one cycle's scorecard), `benchmark_registry.py` (the committed rolls).
- `src/squadops/memory/`: a stored authoring input (`authoring_envelope.py:90-118`), its replay (`replay.py`, `replay_plan.py`, `replay_runs.py`, `skill_replay.py`), a pair's validity (`pairs.py:1`).
- `src/squadops/capabilities/handlers/fault_injection.py:1-30`: named faults a cycle declares so that it fails on purpose. `src/squadops/llm/script.py`: recorded answers for a squad with no model.
- `scripts/dev/`: the tools of 1.1, and `campaign_watch.py`, `campaign_log_archive.py`, `campaign_first_pass.py`, `aor_reading.py`, `reference_report.py`, `remeasure_quality.py`, `audit_delivered_app.py`, `regrade_benchmark.py`, `verify_loaded.py`. `scripts/maintainer/`: `build_release_package.py`, `attach_release_records.py`.

### 1.3 How each flows
**A roll.**
1. A pre-registration fixes parameters, predictions, readouts and the gate's notes before roll 1, by commit hash (`VS/README.md:11-14`). A set config states them as data (`VS/README.md:15-21`, `DRIVER:656-744`).
2. Preflight refuses the launch on a failed loaded check, an open lease, any run in flight or a dirty tree. For a counted roll it also refuses a declared fault, a changed image or squad snapshot, framework code that differs from the deploy's, an engine the set doesn't name, and a moved HEAD (`DRIVER:1269-1333`).
3. The driver creates one standalone cycle through the CLI (`DRIVER:1773-1785`) and approves the plan gate with constant notes (`DRIVER:1856-1889`).
4. It reads the assessment, boots the delivered app, checks the seeded tree, and writes a record under the main checkout's `var/verification_sets/` (`DRIVER:722-727`, `DRIVER:2461-2478`).
5. A person calls the roll counted, void or reset (`VS/README.md:27-28`).

**A Campaign read as a measurement.**
1. A definition file holds the objective and policy. Its path and sha256 go on the creation row (`src/squadops/campaigns/models.py:361-381`). A product with its own repository is worked from a requirements source or a goal set (`:536-543`). A web suite is pinned by digest at creation (`src/squadops/api/campaign_schemas.py:125`).
2. The first reading is the yardstick: a calibration cycle for a product built from nothing (`SIP-0109:640-644`), or a calibration record of the product's own checks when it has a repository (`SIP-0113:102`).
3. At each cycle's end the pinned suite runs on that cycle's tree and a record is written (`src/squadops/scenarios/campaign_cycles.py:120-185`).
4. Each act by a person or the supervisor is an entry in the ledger, read from the control log and then classified. An act outside the interface is declared by hand (`src/squadops/outcomes/ledger.py:1-11`, `src/squadops/api/routes/outcomes.py:125`, `:154`).
5. At the close the package is built from stored records alone, and its identity is the hash of its canonical form (`src/squadops/campaigns/evidence.py:1-13`, `:147-151`).

**A change to SquadOps, measured.** The written loop has twelve steps, from a Campaign's outcome to a measured one (`docs/ops/ENGINEERING_RUNBOOK.md:21-36`). The fix is read "where it was found: a replay on the stored evidence, then a cycle or a Campaign" (`:36`). The Campaign runbook adds the reference increment on the new deploy, then a Campaign from the same definition, whose calibration is the baseline (`RUNBOOK:470-504`). The 2.1 plan gave each approved change three steps: a prediction written first, a replay of the same increments, and the two scorecards compared (`docs/plans/2-1-0-plan.md:104-107`).

**A held-out reading.**
- **For a web product** a suite is drafted, approved by the owner and pinned (`src/squadops/scenarios/suites.py:49`, `:61`, `:94`). A value that is already public is refused at draft time (`scripts/dev/heldout_public_check.py:1-28`). After the window a sweep searches the databases, the vault and the containers for the suite's values (`scripts/dev/heldout_sweep.py:1-44`).
- **For a played product** a reviewer registers a set by digest, the owner approves it for one Campaign, and the reviewer asks for its plays at a commit. The runtime plays and counts them, and withholds outcomes until the Campaign ends (`src/squadops/scenarios/play_sets.py:52-103`, `src/squadops/api/routes/scenario_play_evaluations.py:79-157`).

### 1.4 Configuration, tables, routes, commands, prompts
- **Request profiles** (`src/squadops/contracts/cycle_request_profiles/profiles/`): `validated-fullstack` and its solo twin, which differ in the correction steps alone (`validated-fullstack-solo.yaml:3-14`); `campaign-reference`; `campaign-increment-source` with its fault variants.
- **`experiment_context`** is stored on a cycle (`src/squadops/cycles/models.py:537`) and set by the `benchmark` profile (`benchmark.yaml:19-20`). When a cycle runs, only the builder's task tags read it (`src/squadops/capabilities/handlers/cycle/builder.py:105-115`).
- **Squad profiles:** the same six roles on three builds of one 27B model, one per engine (`config/squad-profiles.yaml:45`, `:62`, `:74`); `solo` (`:138`), which names the Ollama build alone (`:145`); `machinery` (`:120`).
- **Faults:** 18 (`src/squadops/capabilities/handlers/fault_injection.py:932-1150`), each declared on the cycle and applied to a task's first attempt (`:14-30`).
- **A Campaign's policy** requires every limit and names one squad profile, one calibration profile and one proposal profile (`src/squadops/campaigns/models.py:604-656`). Its **work class** is declared, and no decision reads it (`:404-412`).
- **Stored inputs:** `examples/03_group_run/` (PRD, reference scenario, seeds, Campaign definitions, `provenance.yaml`), `docs/benchmark/rolls.yaml`, `scripts/dev/skill_replay_cases/`, `src/squadops/memory/replay_rubrics/`, 30 recorded scripts in `src/squadops/llm/llm_scripts/`.
- **Tables** (`infra/migrations/`): deploy records 1050 to 1054 (a cycle's `deploy_id` is 1051), Campaigns 1600 to 1760, authoring envelopes 1700, memory replays 1795, suites and evaluations 1900 to 1990, the ledger 1920, play sets 1991, play evaluations 1992, goal-set assessments 2103.
- **Routes** (`src/squadops/api/routes/`): `/api/v1/campaigns…` (`campaigns/campaigns.py:188`; package `:1558-1576`, model use `:1526`), `/api/v1/scenario-suites…` (`src/squadops/api/routes/scenarios.py:41`), `/api/v1/scenario-play-sets…` (`scenario_play_sets.py:37`), `/api/v1/scenario-evaluations…` (`scenario_play_evaluations.py:79-157`), `/api/v1/intervention-ledgers/{campaign}` (`outcomes.py:92`), a Project's `/replays` (`memory/replays.py:44`), `/api/v1/box/lease` (`src/squadops/api/routes/box.py:49-86`), a cycle's `/remote-operations` (`cycles/plays.py:147-193`).
- **Commands:** `squadops campaigns …`, `squadops scenarios …` with `plays …` (`src/squadops/cli/commands/scenarios.py:113-380`), `squadops cycles assess` and `cycles rate`.
- **Prompts** (`src/squadops/prompts/request_templates/`): the proposal is shown goals and readings, never a step: `request.proposal_outcome_goals.md`, `request.proposal_quality_moves.md`, `request.proposal_latest_readings.md`; rendered in `src/squadops/capabilities/handlers/planning/proposal.py:286-343`.

### 1.5 The kinds of product that have run
- **A public sample web application, built from nothing,** on two stacks (`examples/03_group_run/`). All 173 set configs that name a project name this one (`project:` in `VS/*.yaml`). The five samples each ran one selftest cycle in 2.4 (`docs/plans/2-4-0-integration-record.md:74-80`).
- **A product made from a blueprint,** then kept in its own repository; and **an imported service SquadOps didn't build,** with its own layout, no interface manifest and an inherited failing check (2.5, `VS/2-5-0-demonstrations-preregistration.md:12-17`).
- **A product played by a deterministic simulator** (2.6, `VS/2-6-0-sealed-play-preregistration.md:11-29`).
- **An existing game,** on a private copy, played in Roblox Studio on a worker Mac (2.8 to 2.10, `VS/2-8-0-demonstration-record.md:7-14`).
- **A repository-backed web product over two counted Campaigns** (2.11, `VS/2-11-0-inherited-pages-demonstration-record.md:12-20`).

### 1.6 What evidence is kept, and where
- **Served by a route:** assessments, artifacts, the control log, the ledger, model use, plays, the package (`docs/ops/evidence_sources.md:35-73`).
- **On the deploy's box only:** container logs, verification-set records, engine switches, recovery diagnostics, authoring replays, the security audit (`docs/ops/evidence_sources.md:75-98`). A rebuild destroys container logs unless the archive ran (`RUNBOOK:76`).
- **At a release cut** the package is captured from the running deploy and committed (`CLAUDE.md`, "Release cut", step 7). The line's records go on the Release as one tarball, scanned for secrets and held-out values (`scripts/maintainer/attach_release_records.py:1-66`). Every release since v1.8.2 has one, v2.0.1 excepted (`records:` in `site/content/releases/*/package.yaml`). Held-out page evidence is purged at each cut (step 8).

## 2. Constraints
### Enforced by a test or a guard
- Squad-side code imports no scenario package and names no held-out table, and no agent container holds a database credential (`tests/unit/architecture/test_held_out_scenarios_stay_out_of_the_squads_reach.py:59`, `:78`, `:129`).
- Every vault listing names a cycle, a run or a project-level reader (`tests/unit/architecture/test_held_out_packages.py:62`). Only the proposal is shown its Campaign's outcomes (`tests/unit/architecture/test_proposal_evidence_stays_on_its_task.py:94`).
- The product names no outside supervisor (`tests/unit/architecture/test_no_named_supervisor.py:53`).
- A committed Campaign definition is one the API takes (`tests/unit/campaigns/test_committed_campaign_definitions.py:31`). The reference increment refuses an input off its pin (`tests/unit/campaigns/test_reference_scenario.py:74`).
- In `tests/unit/cycles/test_verification_set_driver.py`: counted sets are fully pinned (`:500`, `:526`); a counted roll with a fault is refused (`:1194`); every fault has a readout (`:1613`); the instrument may not judge with code the deploy never ran (`:3322`); evidence is observed, asked with nothing found, or unaskable (`:3414`); arms are held equal (`:3729`); a solo roll proves what didn't run (`:3961`).
- An unknown, unwired or off-stack fault refuses the cycle's creation (`src/squadops/capabilities/handlers/fault_injection.py:1189-1214`).
- Every TensorFold call carries its own seed or a fresh one, so two rolls on one prompt are two draws (`tests/unit/llm/test_tensorfold_adapter.py:588`, §9j, `SIP-0111:945-968`).
- A release with no package, timeline entry or housekeeping record turns main red (`scripts/dev/check_release_packages.py:18-45`).

### Enforced by a tool when it runs
- An engine reading counts every planned call, failed ones included, and no bar has a default (`scripts/dev/engine_arms.py:15`, `:42-43`).
- A replay's manifest is frozen (`scripts/dev/run_authoring_replay.py:15-18`). A source-tree replay needs a committed checkout, and skips a case whose prompt is the same in both arms (`:58-64`).
- A fault diagnostic of a scenario reading is never stored as the cycle's reading (`scripts/dev/read_scenarios.py:10-18`).

### Held by procedure only
- **That a Campaign is counted.** "What keeps them apart is the profile and the label, and nothing else" (`VS/2-10-0-certification-preregistration.md:253-256`).
- **That the engine serves one Campaign in a counted window** (`MATRIX:479`, #3541), and that nothing merges or rebuilds during a counted set (`RUNBOOK:416-417`, `:522`).
- **The shakeout's exit rule:** a pair on one deploy with no new seam finding, with a budget stated first (`VS/README.md:40-47`).
- **That a readout counts what didn't run beside what failed** (`VS/README.md:85-98`), and that few runs predict a mechanism and not a rate (`docs/ops/ENGINEERING_RUNBOOK.md:43-44`).

### What the 2.11 exercises are held to
- **Each is pre-registered.** A failed attempt stays on the record and is followed by a new one. "No bar is relaxed between attempts" (`PLAN:514-516`).
- **Every act from outside the operator is one of four classes, never merged** (`PLAN:518-525`). An attempt isn't evidence for a capability it was assisted on (`PLAN:527-528`).
- **Bounds approved 2026-12-21** (`MATRIX:716-727`): 1.1 h of the box per accepted increment for a played product and 1.3 h for a web one; nine in ten rulings inside 5 minutes and plays inside 2 minutes. Model consumption has no bound yet (`:726`).

### Ruled by the owner
- The squad doesn't improve the framework. The operator's side proposes and the owner ratifies (`PORTFOLIO:127`, cluster 6; `SIP-0113:465-466`).
- One Campaign execution authority, SquadOps's, and no second control plane (`PLAN:458-459`, D3). No lane writes the 3.0 execution plan (`PLAN:608`).
- No composite score (`SIP-0113:420-421`, `PORTFOLIO:123`).
- A Campaign's success isn't read from held-out outcomes until contribution separates from acceptance (D4, §10s, `SIP-0113:1907-1930`).
- The engine, model, checkpoint, quantization, drafter, recipe and effective configuration are experiment inputs. A difference is a changed input, never a gate (§10af, `SIP-0113:2891-2904`).
- Held-out material sits under a reviewing identity, by access control (D8, `PLAN:649`). The suite model's surface for a played product is deferred to 3.x (D5, `PLAN:645`, `SIP-0113:111`).
- For the 2.10 comparison: one Campaign per eligible arm and no matched repeat (`P210:215`). The solo arm stays as a declared mode (§10o, `SIP-0108:1216-1224`).
- An item's failing case is run on main before it is built (`PLAN:177-178`). Each certification fix is proved by replay before a Campaign is spent on it (`PLAN:160-161`). Each item's route to its outcome is played on the baseline first (`PLAN:158`).
- A pre-registration, and a material change to one, is the owner's to approve (`RUNBOOK:435`, `:514`).
- Pinned definitions keep resolving. Greenfield changes land between Campaigns, with a calibration before and after (Q13, `PORTFOLIO:166`, `:132`).
- A product's own readings are report-only (§24dj, `SIP-0109:6435-6463`).
- An engine busy with declared models counts as quiet. "Exclusive inference for counted verification is not this check's job" (§24cu, `SIP-0109:5710-5730`).
- Production stays the 27B on TensorFold 0.6.6 at two streams. The 1.x upgrade is unplaced (§9z, `SIP-0111:1544-1585`).

## 3. Dependencies
**This pillar depends on:**
- One inference engine on one box. The driver refuses any run in flight: "the GPU is not shareable" (`DRIVER:1283-1285`). An engine change is a deploy-level switch (`scripts/dev/ops/engine_switch.py`, `src/squadops/cycles/deploy_record.py:97-99`). The box lease and the quiet check stand before a launch (`src/squadops/api/routes/box.py:49-86`, `src/squadops/campaigns/box.py:110-129`).
- A supervisor who rules the gates through the API (`PLAN:469-478`), and a worker on a Mac for a played product (SIP-0117, `docs/ops/STUDIO_WORKER_RUNBOOK.md`).
- Postgres and the artifact vault, from which replays rebuild their inputs (`scripts/dev/replay_increment.py:6-17`, `:36`).
- The sandbox service, which runs the scenarios, and the evaluator's image (`adapters/sandbox/scenario_runner.py:1-23`, `SIP-0113:90-91`).
- Project records, start declarations and delivered commits (SIP-0112, `SIP-0113:454`); goal sets (SIP-0115).
- Memory's pins and declarations (`src/squadops/memory/pinning.py`, `src/squadops/memory/declarations.py:1-35`). Every driver launch declares memory disabled (`DRIVER:1238-1266`).
- Container logs, the workflow server and the LLM observability service, for what no route serves (`docs/ops/evidence_sources.md:77-90`).

**What depends on it:**
- Every release cut (`CLAUDE.md`, "Release cut"), the 2.11 exercises and the graduation scorecard (`PLAN:530-538`, `PLAN:557-577`).
- Engine and model selection (`SIP-0111:116-127`).
- The approval of a skill (`SIP-0116:145`, §17p) and of a lesson (SIP-0110 §0.11).

## 4. What works today, with its evidence
### 4.1 The comparisons that have run
| what was compared | where | reading, and its stated limit |
|---|---|---|
| Two models, six cycles each (1.6.0) | `docs/plans/1-6-0-v38-window-record.md:529-613` | 4 of 6 functional in each arm. The inference server differed too. No ranking or yield-superiority claim is supported |
| Atlas against Ollama (1.7.0) | `docs/plans/1-7-0-atlas-ab-record.md:3-88` | No counted cycle: one arm never passed a shakeout. 0 of 44 plans accepted on one replayed prompt |
| vLLM against Ollama (1.7.0) | `SIP-0106:262-328` | 0 of 3 plans against 5 of 5 on one prompt. No cycle ran |
| TensorFold against Ollama, eight cycles (2.3) | `VS/2-3-0-tensorfold-g3-record.md:7-16`, `:47-71` | All accepted. Median cycle 0.45 and 0.61 of Ollama's. One planning draw per stack, not two, before the seed fix |
| Recipes and a second model, 144 stored calls (2.10) | `SIP-0111:1557-1562`, `VS/2-10-phase-0-parallel2-qualification-record.md:1-9` | The two-stream recipe qualified and neither candidate did. Delivery wasn't measured |
| The squad against the solo arm, six pairs (1.8.1) | `SIP-0108:1226-1238` | Six ties, 12 of 12 accepted. The arms differ in the identity text and the correction steps alone |
| A supplied lesson, five stored cases (2.2) | `SIP-0110:1512-1528` | 1 better, 0 worse, 4 ties: "no demonstrated useful benefit" |
| Two framework fixes, one Campaign per arm (2.3) | `VS/2-3-0-list-order-comparison-preregistration.md:148-195`, `VS/2-3-0-error-message-comparison-preregistration.md:154-174` | Each fix's path ran and held. One reading wasn't exercised. A change in the proposer's choice can't be attributed with one Campaign per arm |
| A changed QA prompt, four replayed increments per arm (2.4) | #1966, `VS/2-4-0-risk-first-qa-ab-preregistration.md:108-114` | No held-out scenario or criterion lost. QA wrote fewer tests of its own on two increments, where three were predicted. Adopted (PR #2700). Four per arm show "a direction and a loss, not a rate" |
| A product's play before and after a Campaign, ten sealed games (2.6) | `VS/2-6-0-cut-record.md:38-42` | 4 wins against 3. The second sealed set, which carries the claim, was unopened at the cut |
| Play times before and after (2.9) | `VS/2-9-0-cut-record.md:117` | Median down 22.52%. The two workers differed by three changes, not one |

### 4.2 The instruments shown on a live deploy
- **Outcome Evaluation's window** (2.4): four Campaigns on one frozen deploy. Scenarios discriminate, quality measures are stable, the ledger matches the control log, an evaluation leaves no trace. Two predictions were falsified as written: one held-out value was exposed, and all six counted increments read `contributed` (`docs/plans/2-4-0-window-close.md:34-42`).
- **The proposal shown its Campaign's outcomes:** read live on `cmp_ca24f3776ef8`, one of six expectations falsified (`SIP-0113:97`).
- **The reference increment** ran before and after 2.0's two Campaigns with the same result (`RUNBOOK:488-490`).
- **A scripted Campaign of 10 h 52 min** (2.7): 8 increments ended, 6 accepted, no model (`VS/2-7-0-soak-record.md:20-26`).
- **Fixes proved on stored rounds** before a Campaign (2.11): #3520, #3521, #3517, all closed.
- **A lesson replay by API,** first live on 2026-12-04 (`VS/2-10-0-cut-record.md:86`). A changed skill is replayed from a committed checkout before it is deployed (`SIP-0116:2149`, §17af, PR #3676).
- **A game's two consecutive increments accepted** (2.8): one run, the squad's fourth attempt (`VS/2-8-0-demonstration-record.md:7-14`). **Both web stacks accepted** on 2.9.0's final deploy, 21/21 and 20/20 (`VS/2-9-0-cut-record.md:119`).
- **A cycle names its deploy,** and a deploy record names its engine as it ran (`src/squadops/api/routes/cycles/cycles.py:1013`, `src/squadops/cycles/deploy_record.py:55-73`).

### 4.3 Baselines read from the deploy's records (`MATRIX:540-604`; "None is a bound")
- **Rulings:** nine in ten inside 104 to 172 s (`:547-551`). **A play:** nine in ten inside 98 s (`:579`).
- **Successful Campaigns since 2026-10-24:** 0.55 h per accepted increment for a played product and 0.54 h for a web one; 270 k and 282 k tokens. The matrix's revision 13 (2026-12-23) corrected the web figures. At the commit above they read 0.67 h and 193 k (`:562-569`, `:584-591`), because two scripted Campaigns were counted.
- **Aborted ones** mostly waited. A run was going for 2.1 h per accepted increment played and 1.0 h web, of 12.1 h and 3.1 h elapsed (the same revision). No Campaign of a played product accepted more than three increments (`:571`).

## 5. Known deficiencies
### 5.1 What the code and the records say is missing
- **No model or engine has been compared by a Campaign's accepted increments.** One comparison was designed for 2.10: one application, three brownfield increments, one Campaign per arm (`P210:196-216`). It didn't run, since no candidate qualified (`SIP-0111:1576-1577`). Its frozen baseline wasn't made (`docs/plans/2-10-phase-0-gap-assessment.md:89`). This reading found no record of another.
- **The driver's `window` refuses two models or two engines** as arms (`DRIVER:1593-1602`). Its seeded-tree check is registered for two stacks and reads any other as refused (`DRIVER:2455-2470`). The delivered-app audit knows the same two (`scripts/dev/audit_delivered_app.py:80-83`, `:345-349`).
- **The increment replay takes a sample application's increment only.** It needs an accepted cycle, a promoted manifest and a promoted contract (`scripts/dev/replay_increment.py:38-58`, `:82-83`). An increment on a product with its own repository has none of the three (`src/squadops/campaigns/launch_requests.py:144-149`, `src/squadops/execution/workload_gate.py:1041-1047`). This is #3688.
- **A Campaign has no field that says it is counted, or names an arm or an experiment** (`src/squadops/campaigns/models.py:520-546`, `:604-656`, `:853-870`). `exercise` is a text field on the owner's approval of a play set, and not on a Campaign (`src/squadops/scenarios/play_sets.py:94`). A Campaign's package names no deploy (`src/squadops/campaigns/evidence.py:112-133`).
- **No Campaign can be read as reliable yet.** One of the rate's four inputs, that every quality baseline held, is always unread (`src/squadops/outcomes/aor.py:31-32`, `:86`). It waits for a tolerance that is unplaced (`SIP-0113:96`). A work class has no rate while any Campaign in it is unread (`src/squadops/outcomes/aor.py:107-113`).
- **Smaller gaps.** The scorecard tells the wait for a ruling from the rest since #3356, and the rest is still one figure (the box, dispatch and a gate nobody decided). Clean-room indicators are unaskable until SIP-0102's step 5 (`src/squadops/cycles/cycle_assessment.py:322-326`). A declared evaluation secret is never resolved (`src/squadops/scenarios/runner.py:77-83`). The benchmark registry stops at 1.7.5 (`docs/benchmark/rolls.yaml:1-3`).
- **No Release after v2.7.0 carries a Campaign's records** (`campaigns: []`, e.g. `site/content/releases/v2.10.0/package.yaml:1640`). Only Campaigns a tracked `provenance.yaml` names are taken (`scripts/maintainer/attach_release_records.py:19-24`), and the last it names is of 2026-11-10 (`examples/03_group_run/campaigns/provenance.yaml:1884`). The Campaigns of the 2.8 to 2.10 lines were on private products, so nothing is missing from those Releases. Three of 2.11's were on public ones, and are to be added at its cut. The 2.7 soak's driver script isn't in the repository (`VS/2-7-0-soak-record.md:16-18`).
- **The 2.10 certification accepted none of one attempted.** No item of its goal set could be proved by a scripted play (`VS/2-10-0-certification-record.md:9-22`).

### 5.2 Open issues
- **Comparing:** #3354 A multi-arm comparison's arms start equal (nothing built). #3356 Per-call time to first token and queue time, and the critical path (built, not read on the live engine). #3625 A plan-review prompt change can't be replayed (26 of 39 task types aren't captured).
- **Isolation and access:** #3541 A counted Campaign's resources are isolated by something that enforces it (a design on the engine's per-client keys waits for the owner). #3536 What a diagnosis needs is readable without a shell. #3547 The captures, the package and the records can only be made from a shell on the deploy's box (a design waits for the owner). A definition is checked without creating its Campaign since #3549, which closed on 2026-12-23. #3627 The artifact vault has no backup.
- **Held-out:** #3534 Held-out material sits under a reviewing identity. #3535 A reviewing identity requests a held-out play of a played product (deployed; no held-out play has run there yet, and nobody holds the reviewing role on it). #3477 No surface kind for a played product (deferred to 3.0). #2421 An owner-approved evaluation secret. #2723 The two-form page reading's two limits. #3642 The workflow server and Redis answer a caller with no credential (the fix is deployed; open for the sweep). Three found on 2026-12-23 come before the first held-out set: #3757 another account on the box can read what a play makes a web application save, #3770 a deploy and a release give programs secrets as arguments, and #3775 a restore rehearsal left a copy of the database.
- **The exercises:** #3540 Exercises A to D and the final demonstration (each has a draft pre-registration on main since 2026-12-23, and none has run). #3491 The seeded rule-number fault reaches a play before a headless criterion catches it (built, not read live). #3499 Output budgets per task type (a stored call carries its budget and how it ended since 2026-12-23, and the budgets wait for such calls).
- **What a workload meets:** #3613 A later Campaign proposes an item an earlier one delivered. A place map carries each label's value at each state, and a live Campaign's proposal used it on 2026-12-26 (#3480, delivered). A proposal can be held to every sentence of its backlog item since #3482, and no live Campaign has run under that rule. #2781 A change request can't add a parameterized page. #3462 A client criterion kind (deferred to 3.0). #3297 A lesson's approval and retention.
- **A proving Project:** #2847 Project environments, with the draft PR #2848: a plan for a product of a fictional organization. The plan isn't on main and nothing is provisioned.
- **The framework's own tests:** #1965 test-value audit, fault corpus and deletion experiment (nothing run).

## 6. The SIPs and their ledger rows
Here a bare `:98` is a line of the SIP the bullet names.
- **SIP-0113 Outcome Evaluation (accepted).** Shipped: `:84-97`, `:100-105`, `:107-109`. Placed in 2.11: `:106` (#3534), `:110` (#3535). Unplaced: `:98` (the objective's scenario measure, §4.7), `:99` (quality gates). Deferred to 3.x: `:111` (#3477).
- **SIP-0109 Campaign Orchestration (accepted).** Shipped: instruments `:108`, scorecard `:109`, increment replay `:110`, repository-backed increment `:151`, scripted Campaign `:155`. Placed: `:145` (#2781). Unplaced: packaging change `:125`, GPU processes in the quiet reading `:127`, retiring a page `:149`, re-opening `:188`. Deferred to 3.x since 2026-12-24: contribution identity `:187` (#3137).
- **SIP-0108 Cycle Evaluation Scorecard (implemented, no ledger).** Benchmark registry §4.3, comparison harness §4.4. Not built: the placement axis (§10h, `:911-956`) and the Free-Solo arm (§10j, `:1007-1039`).
- **SIP-0110 Cross-Cycle Memory (accepted).** The replay instrument shipped (§0.11). The next build-side experiment `:78` and phase 2 `:80` are unplaced.
- **SIP-0111 TensorFold (accepted).** S and G0 to G4 shipped `:118-124`. The 1.x upgrade is unplaced `:127`.
- **SIP-0101 Cycle Replay (accepted).** Slices 1 to 3 shipped `:22-24`. Slice 4 dropped `:26`. Slice 5 `:27` and 1.9's finding `:29` unplaced: a replay restores only checkpoints before any correction, and the driver can't launch or read one.
- **SIP-0102 Sandbox (accepted).** The clean-room audit shipped `:72`. Steps 3, 5, 6 and 7 are unplaced, deliberately `:74-77`.
- **SIP-0112 Project Lifecycle (accepted).** Deferred to 3.x since 2026-12-24: contribution identity `:146` (#3137), a vitest 4 reader `:147` (#3138). Unplaced: direct attachment `:148`.
- **SIP-0115 Goals and Backlog (accepted).** Slices 1 to 5 shipped `:66`, `:67`, `:69`, `:71`, `:72`. Unplaced: `accepted (carried)` `:68`, squad and system candidates `:70`, export `:77`. Automatic re-proposal dropped `:76`.
- **SIP-0117 and SIP-0118, games (accepted).** The play path shipped, 2.8 to 2.11. One reference game on more than one engine is unplaced (`SIP-0117:217`). A client criterion kind is deferred to 3.x (`SIP-0118:96`, #3462).
- **SIP-0116 Skillsets (implemented).** A Campaign's equipment is pinned `:140` (PR #3095), and skills are replayed before they are required `:145` (PR #3141).
- **Battle Training Squad Harness (proposed).** Every part deferred to 3.x by D11 (`sips/proposed/SIP-Battle-Training-Squad-Harness.md:102-109`), a single agent against the squad among them (`:108`) and an experiment cycle (`:109`). "Champion and challenger, paired statistics, a promotion gate" are absent (`:55`).
- **Test Bay (proposed).** "Deprecation ruled, after re-homing" (`sips/proposed/SIP-Campaign-Self-Improvement-and-Test-Bay-Requirements.md:10-15`).
- **Verification Yield (proposed)** (`sips/proposed/SIP-Verification-Yield.md`). Shipped: cost reporting `:64`, the QA half `:67`. Unplaced: churn `:65`, the audit `:66`, the builder half `:68`, automation `:70`.

## 7. Overlaps recorded in `sips/PORTFOLIO.md`
- **Cluster 1, the objective's measurement** (`:122`): SIP-0109 owns the decision table, SIP-0113 extends it by an amendment there, SIP-0108 stays per cycle.
- **Cluster 2, "outcome" and composite scores** (`:123`): no composite anywhere. **Cluster 3, curated evaluation corpora** (`:124`): one content-addressed discipline, different readers.
- **Cluster 5, independence of verification** (`:126`): held-out scenarios are the shared escape detector.
- **Cluster 6, framework self-improvement** (`:127`): ruled. Test Bay's L6 conflicts if kept (Q6).
- **Cluster 17, what an increment's play shows** (`:138`): development evidence is #2938's and sealed cases are SIP-0113's.
- **Also:** cluster 11, profiles and the calibration yardstick (`:132`); 14 and 15, the project and the shared contracts (`:135-136`); 16, goals (`:137`); 18, game targets (`:139`); 19, equipment (`:140`).
- **Questions ruled:** Q3 `:156`, Q6 `:159`, Q13 `:166`, Q20 `:173`, Q35 `:218`, Q40 `:220`. **Open:** Q49 `:315`, which is a conflict; Q50 `:316`, Q69 `:317`, Q70 `:318`, Q73 to Q75 `:321-323`. **Closed otherwise:** Q71 `:319` lapsed, Q72 `:320` answered, Q76 `:324` superseded.
- **Rows:** SIP-0108's open items `:66`, Verification Yield `:87`, Test Bay `:91`, the harness `:99`, and an earlier experiment-queue draft, deprecated as superseded by SIP-0108 and SIP-0109 `:109`; intake `:382` and `:404`.

## 8. Questions left open
1. What does the Factory include? `PLAN:589-593` names it and gives no boundary.
2. Which outcome measurements and which proving Campaigns does 3.0 define? (`PLAN:605`)
3. What reading would show contribution separating from acceptance? (`SIP-0113:98`, §10s)
4. Who runs a sealed simulation: the squad's QA role, or SIP-0113's runner under the reviewing identity? (Q49)
5. How does a held-out suite reach a product that is a simulation, or a game? (Q50, #3477)
6. What makes two arms start equal, and which comparison places it? (#3354)
7. What enforces a counted Campaign's isolation, and on which side? (#3541, whose design isn't ruled)
8. When is the comparison of engines and models revisited, and does the 2.10 design stand? (§9z, `P210:196-216`)
9. What bound holds model consumption per accepted outcome? (`MATRIX:726`)
10. What tolerance reads a quality baseline as held? (`SIP-0113:96`, `:99`)
11. May a task type be captured for replay without being a memory seam? (#3625)
12. Is a product's declared environment an amendment or a SIP, and is the proving Project placed with it? (#2847, #2848)
13. Is `accepted (carried)` placed or dropped? (#3613)
14. Who schedules the audit of the framework's own tests? (#1965)
15. Where do the Free-Solo arm, the topology window and the placement axis go? (`PORTFOLIO:66`)
16. When may an increment run without framing, may its plan be derived with no model call, and may a check's output be kept as evidence? (Q73, Q74, Q75)
17. Which of Test Bay's thirteen open questions (its §24) outlive its deprecation?

## 9. Not verified, and disagreements
- **The list of evidence sources.** `PLAN:291` says no document lists them. `docs/ops/evidence_sources.md` now does (PR #3586).
- **An evaluation on demand.** `PLAN:248` and `docs/plans/2-4-0-window-close.md:46-47` say no route runs one. `POST /api/v1/scenario-evaluations` now does, for a registered play set (PR #3648), and no live play by it is recorded (#3535). A web suite's reading on demand is still a script (`scripts/dev/read_scenarios.py`).
- **Test Bay's status.** Q6 deprecates it once #1968 lands (`PORTFOLIO:159`). #1968 is closed and the SIP is still in `sips/proposed/`.
- **The one long successful Campaign, settled on 2026-12-23.** `MATRIX:573-574` counts one of 10.9 h with six accepted. It is the scripted soak (`VS/2-7-0-soak-record.md:20-26`), and the matrix's revision 13 takes the scripted Campaigns out of its tables. A real squad's longest success is 5.4 h, with ten accepted.
- **What isolation needs.** `MATRIX:481` says a role granted `box:operate`. #3541's state of 2026-12-22 says its design needs no such grant.
- **Exclusive inference.** §24cu leaves it to the operator's exclusive window. `PLAN:255-256` and `MATRIX:479` say neither side enforces one.
- **Sealed cohorts.** The harness's intake says one is "ruled, and not built" for a product that isn't web (`sips/proposed/SIP-Battle-Training-Squad-Harness.md:54`). A reviewer's play of a played product has been built since (PR #3648). No step runs a simulation (Q50).
- **The window as a harness.** SIP-0108 §10o says its apparatus "is the harness the placement experiments reuse" (`SIP-0108:1248-1250`). It refuses arms whose model differs (`DRIVER:1593-1602`).
- **Not read:** the records under `var/`, any database, any private repository. Figures here are the cited documents' own.
