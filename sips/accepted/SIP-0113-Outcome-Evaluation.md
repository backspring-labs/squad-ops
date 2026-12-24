---
sip_uid: '1791124609460026'
status: accepted
title: Outcome Evaluation
author: Jason Ladd
created_at: '2026-10-04T00:00:00Z'
sip_number: 113
updated_at: '2026-10-17T23:13:12.320896Z'
---
# SIP-0113: Outcome Evaluation

**Status:** Accepted (2026-10-17, revision 2)
**Revision:** 2 (2026-10-17)
**Target:** 2.4, on the Spark lane (the 2.4 plan, adopted 2026-10-17, `docs/plans/2-4-0-plan.md`). Phase 1 and §4.5
shipped in 2.4.0; the rest is placed or held, as re-read at the cut (2026-10-23):
- **phase 1, the instruments, reporting only:** shipped in 2.4.0, except the parts its ledger places in 2.5.0 (#2414's
  declared start, #2637 and #2619);
- **phase 2, the feature half:** split by the owner on the window's record (D4, 2026-10-22). §4.5, the proposal shown
  its outcomes, shipped in 2.4.0 (#2677)
- **§4.7, the outcome target and the quality gates,** is held until a reading shows contribution separating from
  acceptance, and moves to an even release with that record.

**Authors:** Jason Ladd (the idea); Claude Code (this draft)
**Source:** `docs/ideas/outcome-oriented-campaign-evaluation.md` (recorded 2026-10-04). This SIP is
that idea's **evaluation half**; the rest stays in the idea as its charter.
**Builds on:**
- SIP-0109 (Campaign);
- SIP-0096 (verification evidence integrity);
- SIP-0102 (the ephemeral application sandbox);
- SIP-0109 §8.3 (route rendering in a real browser);
- the Nostromo IDEA (`docs/ideas/nostromo-framework-optimization-crew.md`).

**Meets:** Project Lifecycle Management (SIP-0112, `sips/accepted/SIP-0112-Project-Lifecycle-Management.md`, accepted
2026-10-17), the MacBook lane's 2.4 feature, at seven shared
contracts (its §8.2). §4.8 says what this SIP produces and reads at each.

---

> **Intake check (2026-10-04, `sips/PORTFOLIO.md`).** What this draft overlaps, and the boundary each gets:
> - **SIP-0109 §10 row 3 (accepted) owns the campaign's success reading** (portfolio cluster 1). §4.7
>   changes it, so §4.7 lands as a **numbered amendment to SIP-0109** in the PR that builds it, not as
>   this SIP's text alone.
> - **"Outcome" already means something in an implemented SIP** (cluster 2). SIP-0108's `CycleAssessment`
>   has an *outcome* dimension (verdict and criteria). This draft's outcome is independent scenarios.
>   Before phase 1 ships, this SIP renames its term (portfolio Q3 recommends "scenario evidence" and
>   "contribution"); SIP-0108's implemented name stays. **Done in revision 2** (§0).
> - **The evaluation corpora** (cluster 3) share one discipline with Verification Yield's fault corpus
>   (#1965), SIP-0108's benchmark registry and the reference scenario: content-addressed and versioned,
>   with different readers.
> - **Complements Verification Yield** (cluster 4): Verification Yield measures the value of the
>   squad's own tests; this SIP adds tests the squad never sees.
> - **Its motivating example is fixed separately.** The 2.0 set's returned proposals, behaviour the app
>   already had, are #1961 and #1962 in 2.1. This SIP's case is that a supervisor reading code should not
>   be the only thing that catches them, not that those two defects stand.
> - **Ruled 2026-10-04** (the owner accepted the portfolio's recommendations):
>   - **Q1:** this SIP's feature half heads 2.4, with Verification Yield's risk-first experiment (#1966)
>     riding on it; the squad-authored backlog is 2.6;
>   - **Q2:** the judgement steps #557, #949 and #950 follow this SIP's scenarios;
>   - **Q3:** §4.7 lands as a SIP-0109 amendment; phase 1 fits 2.3; this SIP renames its term before
>     phase 1 ships.
>
>   §8's question 5 is answered by Q1.
>
> **Intake check, revision 2 (2026-10-17).** One new overlap, by design:
> - **Project Lifecycle Management** (SIP-0112, accepted 2026-10-17; the owner's Q35) makes a Project any
>   registered product: an existing external repository, a greenfield product or a reference application.
>   The two SIPs meet at seven shared contracts, and their boundary is stated in both:
>   - this SIP builds no project model, and assumes no Project is a sample application;
>   - Project Lifecycle Management builds no scenario, runner, quality baseline or reading of its own.
>
>   The Spark lane's compatibility review of its §8 is recorded in its §8.6. Its intent is this
>   revision's design (§4.1, §4.8).
> - **No conflict.**

## Delivery ledger (current as of 2026-12-10, the 2.11 plan's adoption)

One row per part that ships separately. Statuses as CLAUDE.md defines them. The 2.4 plan places phase 1 in 2.4
(committed) and phase 2 in 2.4 conditionally. **Phase 1's parts are placed** with the issues filed at acceptance
(2026-10-17), each labelled `sip:0113`. **The owner ruled D4 on 2026-10-22 (§10s):** §4.5 in 2.4, and §4.7 held until
contribution separates from acceptance.

| part | status | where |
|---|---|---|
| phase 0: increment replay outside its campaign (#1959) | **shipped** | v2.1.0, PR #2026 |
| phase 0: the per-increment scorecard (#1960) | **shipped** | v2.1.0, PR #2027 |
| phase 0: reporting-only lint findings on the delivered app (#1937) | **shipped** | v2.1.0, PR #2088 |
| phase 1: the scenario store, its suites and the campaign's suite pin (§4.1, §4.7) | **shipped** (§10a) | 2.4.0, PR #2448, issue #2413 |
| phase 1: the runner, outside the squad's containers, on a disposable copy, and each campaign cycle evaluated at its end (§4.1, §10c) | **shipped** | 2.4.0, PRs #2450 (X-3b's start) and #2472 (the cycle-end hook) |
| phase 1: the declared start at the cycle-end hook, read from a repository-backed Project's Development Configuration (§4.1, contract 7; §10l), on the commit the cycle's delivery captured (§10aa) | **shipped** (§10aa): started by the reading SIP-0109 §24co renders routes with. The browser runner moved to #2564 (§10k) | 2.5.0, PR #2778, closes #2414 |
| phase 1: the browser runner and page scenarios, in the evaluator's image (§4.1, A2, A3; §10k, reviewed in §10p: eight steps, revision 5's page scenarios approved by the supervisor under the owner's delegation) | **shipped** (§10p, §10q, §10r): built in eight PRs; revision 5 approved; B1 and B2 **hold**, and B3 is **falsified as written** by one public value, not a leak (§10r) | 2.4.0, PRs #2646, #2647, #2651, #2652, #2653, #2655, #2656 and #2657, issue #2564 |
| phase 1: the evaluator's next tag. Its base and Chromium are pinned so a tag names one image (#2583), and it carries ruling 5's measured bound of 5 s (§10r) | **shipped**: `…-eslint10.12-5`. The base is pinned by index digest and Debian's archives by a dated snapshot, and its 260 packages are `-4`'s exactly | 2.4.0, PR #2661, issue #2583 |
| phase 1 amendment: a click that is skipped when its control is unavailable, so a page scenario can read an outcome a delivery builds in either form (§10r; #2659) | **shipped** in the evaluator's `-6` (§10x); this row read unplaced until 2026-10-28 | 2.5.0, PR #2717, issue #2659 |
| phase 1: the evaluation record and its reference (§4.1, contract 5) | **shipped** (§10b) | 2.4.0, PR #2449, issue #2415 |
| phase 1: the quality baselines, Lighthouse, axe and lint, in the evaluator's image (§4.2) | **shipped** (§10f): Lighthouse and axe on each evaluated instance's declared pages, and #1937's lint. Prediction 4, the done-when, read at the window's close: **holds** (spread 0 within a session, at most 0.03 between sessions) | 2.4.0, PRs #2474 and #2479, issue #2416 |
| phase 1: the intervention ledger's classifications (§4.3) | **shipped** (§10d) | 2.4.0, PR #2454, issue #2417 |
| phase 1: contribution and the derived metrics in the digest (§4.4, §4.6) | **shipped** (§10e): contribution per increment, the package's and digest's readings, the work class, the seven safety guarantees, and AOR's four inputs with the work envelope. Prediction 3 read at the window's close: **falsified as written** (all six counted increments read `contributed`). AOR's "every quality baseline held" input takes prediction 4's tolerance, which phase 2 reads (unplaced, D4) | 2.4.0, PRs #2470, #2481, #2485, #2487 and #2489, issue #2418 |
| phase 2: the proposer sees each goal's result (§4.5), with SIP-0109 §24ap's `prd_delta` | **shipped** (§10t, §10u, §10v): built in six steps and read live on `cmp_ca24f3776ef8`. E0, E2, E3, E4 and E5 **hold**; E1 is **falsified as written** by one proposal shown only goals the evaluator couldn't check (§10v) | 2.4.0, PRs #2683, #2686, #2687, #2688, #2689, #2690 and #2691, issue #2677 |
| phase 2: the objective's scenario measure, read by SIP-0109 §10 row 3, as a SIP-0109 amendment (§4.7) | **unplaced**, held by D4 (§10s) until a reading shows contribution separating from acceptance (prediction 3 was falsified as written at the window's close) | the next even release at the earliest, on that reading |
| quality gates where phase 1's data supports a threshold (§4.2, §6) | **unplaced** | with §4.7, each with its phase-1 evidence (§10s) |
| phase 1 amendment: Lighthouse and axe on a seeded instance, parameterised pages included (§10j; reviewed in §10n) | **shipped** (§10n, §10o): a second instance of each evaluated tree, seeded through its own API and measured on every page the seed names, and the window's 20 trees re-measured as their own series. S1 **holds**, S2 **falsified** (§10o) | 2.4.0, PRs #2632, #2633, #2634 and #2635, issue #2562 |
| phase 1 amendment: a finer quality reading, axe by element, failing audits by id, the HTTPS audits read as the environment's (§10o; designed, reviewed and approved in §10y) | **shipped**: built as the evaluator's `…-eslint10.12-7` (PR #2762) and read on its pre-registered series (§10z): S1 and E hold, S2a falls for both new measures, and the positive control falls as written, so every new measure stays reporting-only | 2.5.0, PR #2762 and the PR recording §10z, issue #2637 |
| a repository-backed Project's Campaign: its baseline reading, an evaluation of the calibration record's commit, and a greenfield product made from a scaffold blueprint linted by that blueprint's rule set (§10l; SIP-0112 H.4, H.14, SIP-0109 §24bv) | **shipped** (§10ac): the record's commit read when the record is heard, the reading naming the record in place of a cycle (contract 5's `calibration_record_id`), the deltas against it or "no baseline reading", and lint by the blueprint at the baseline and each increment, alone when the product can't start. Its outside review's findings are fixed (§10ac); the cycle path's stale snapshot is #2789, fixed by SIP-0109 §24cq. §4.5 on such a Project (its proposal shown its goals) is named in §10ac as not built, and unplaced | 2.5.0, PR #2788, refs #2619 (stays open for SIP-0112 H.4's other parts) |
| phase 1 amendment: a failed start's cause kept on the evaluation record, in its campaign's package and in the runtime's log (§10ae; contract 5's record) | **shipped** (§10ae): the record's nullable `start_failure` (migration 1990), scrubbed by the runner's one scrubber and bounded; the start's detail in each quality reading it kept from being taken; package version 8 and a digest line; the runtime's `evaluation_start_failed` line. The readiness's last answer (a 403) is not in the detail yet, a sandbox change named in §10ae | 2.5.0, PR #2797, issue #2793 |
| the inference behind each unit as an experiment input: the engine, model, checkpoint, quantization, drafter, recipe and the effective configuration the engine reports serving (§10af, ruled 2026-11-29 by the owner's D8) | **shipped** | 2.10 (PR #3363, part 1; PR #3368, part 2, closing #3340) |
| the reviewing role and scope, its reads of a suite's steps and an evaluation's evidence, and the refusals that keep it apart from the work (§10ah) | **shipped** | 2.11, PR #3646 |
| held-out material out of every implementing identity's reach, with the held-out text scan run under the reviewing identity (§10ag; designed and approved 2026-12-21) | **placed** | 2.11, #3534 |
| a held-out play set, registered by digest, approved by the owner for one Campaign, and protected until the exercise is ruled on (§10ai) | **shipped** | 2.11, PR #3647 |
| an evaluation owns a remote operation, and a held-out play's scenario and findings leave the queue (§10aj) | **shipped** | 2.11, PR #3647 |
| a reviewer asks for a held-out set's plays, the runtime counts them, and their outcomes are withheld until the Campaign has ended (§10ak) | **shipped** | 2.11, PR #3648 |
| a played product's held-out scenario is searched for wherever somebody else could read it, the push and release scans read one, and each way to it is tried as each identity (§10an) | **shipped** | 2.11, PR #3760 and PR #3762 |
| a reviewing identity requests a held-out play of a played product against an exact commit, and retrieves its evidence: the minimum of #3477 (§10ag; designed and approved 2026-12-21) | **placed** | 2.11, #3535 |
| a surface kind for a played product in the suite model: the suite's approval, content addressing and pin, and its evaluation at each cycle's end (§10ag) | **deferred to 3.x** (ruled 2026-12-10): the owner's D5 on the 2.11 plan | #3477, kept open as the 3.0 backlog's entry |

**What closes this SIP:** phase 1 shipped and phase 2 shipped, or phase 2 dropped by a numbered amendment the owner
rules.

## 0. Terms (revision 2's rename)

Revision 1 used *outcome* for three things this SIP measures. SIP-0108's `CycleAssessment` already has an *outcome*
dimension, its verdict and criteria, and that name stays (portfolio Q3). So the renamed terms are:
- **scenario evidence:** what revision 1 called outcome evidence. It sits beside the output evidence the squad's own
  criteria produce;
- **held-out scenarios**, or **scenarios:** what it called outcome scenarios;
- **scenario result:** one scenario's `passed`, `failed` or `blocked_unverified` on one increment (§4.1);
- **contribution:** what it called outcome contribution (§4.4);
- **the scenario measure:** §4.7's addition to the objective, with its fields `scenario_suite` and `scenario_target`.

**Two names stay** (A1, ruled; the owner, 2026-10-17: "approve A1-A3 as recommended and accept 2406"):
- the SIP's own name, *Outcome Evaluation*;
- the idea's named metrics (Autonomous Outcome Reliability, the Autonomous Work Envelope).

## 1. Summary

A campaign today is measured by its **outputs**. Its objective reads "three accepted increments" (the
machine reading is `CampaignObjective.target_accepted_increments`, read by SIP-0109 §10 row 3), and
every test that accepts an increment is written by the squad's own qa role.

So a campaign can succeed without anything independent showing that the application got better. And
the evidence of how much help it needed exists only as rows nobody has classified.

This SIP adds **scenario evidence** beside the output evidence, and keeps the two apart:
1. **Held-out scenarios:** jobs a user would do, authored outside the implementing roles and held out from the squad,
   run against each increment's delivered app.
2. **Quality baselines:** Lighthouse, axe and lint scores, measured locally on the same app.
3. **An intervention ledger:** every action a person or the supervisor took, classified by reason
   and severity.
4. **A per-increment reading of contribution**, derived from 1 and 2.
5. **Derived autonomy metrics:** Autonomous Outcome Reliability (AOR) and the Autonomous Work
   Envelope (AWE), computed from the records.

**The rule the idea states, adopted here:** a campaign cannot claim increased autonomy unless product
quality meets its baseline. An autonomy number never travels without the quality reading beside it.

**Any registered Project** (Project Lifecycle Management, SIP-0112) is evaluated the same way. That covers an existing
external repository with its own layout and tooling, a greenfield product, and a reference application such as
`group_run`. A sample application's routes, fixtures or interface manifest are never a default (§4.1).

## 2. Why: the 2.0 evidence

- **The objective counts outputs.** Every 2.0 shakeout and both counted campaigns are measured by
  "three accepted increments". Accepted means the squad's own criteria passed and every earlier
  frozen criterion held. That is necessary. It says nothing about whether the app is better to use.
- **Every acceptance test is self-authored.** A criterion's test file is written by the qa role in
  the squad (SIP-0109 §8.1; `ScaffoldStack.criterion_test_files`), then frozen into a verifier
  bundle. The discrimination rule (it must fail before the change) stops a vacuous test. It does not
  make the test independent.
- **Output-oriented acceptance needs a reader of the code to catch what it misses.** In the 2.0
  counted set, campaign 1's increment 2 proposed, twice, behaviour the accepted app already had:
  - capacity enforcement, already in the join handler;
  - name trimming, already done by the frozen request models (#1962).

  Both would have passed the squad's own criteria and been "accepted". A supervisor reading the code
  caught them; nothing in the campaign's measurement would have.
- **Interventions are recorded, not classified.** The control log keeps every pause, resume, abort,
  ruling, classification and lease change, with actor, reason and key. The digest lists them. Nothing
  turns them into the dataset the outer loop needs, such as which intervention reasons recur and
  which the squad could have resolved.

## 3. What already exists (this SIP does not rebuild it)

| need | already built |
|---|---|
| campaigns commit to outcomes, not plans | SIP-0109: an objective, a measurement and bounds; the strategy role chooses each next increment from the accepted app (§9.1). What changes here is **what it chooses against**, and **what the measurement reads** |
| deterministic engineering gates (the idea's layer 1) | typed acceptance; `required_checks`; SIP-0109 §8.2's discrimination and frozen criteria; the defect-targeted static checks |
| an isolated runtime that boots the delivered app | SIP-0102's sandbox service, which starts an application at a pinned revision in a least-privilege container (`adapters/sandbox/container_backend.py`); SIP-0109 §8.3's route rendering, which stands the candidate up in the QA role's container and reads each page in headless Chromium (`src/squadops/capabilities/handlers/route_rendering.py`) |
| evidence integrity | SIP-0096: only executed-and-passed credits; what could not run is `blocked_unverified`, never passed |
| per-cycle cost and time | each cycle's assessment: `tokens_by_run`, `tokens_by_task_type`, `wall_clock_seconds`, `llm_calls` |
| per-increment roll-up and replay | 2.1: #1960 (the per-increment scorecard), #1959 (replay any increment outside its campaign) |
| lint as evidence | 2.1: #1937 (reporting-only) |
| a tree's identity | SIP-0109's `FileTree.identity` (`src/squadops/campaigns/evaluator_trees.py:60`), the identity a promotion records as the accepted tree (`src/squadops/campaigns/progress.py:612`) |

**Neighbouring proposals, kept separate:**
- `SIP-Verification-Yield`: the value of the tests the squad writes;
- `SIP-Campaign-Self-Improvement-and-Test-Bay`: SquadOps improving itself;
- SIP-0110 (Cross-Cycle Memory): what the squad recalls across cycles. Its outcome metrics (revision 2's
  recall-versus-outcome split) are one consumer of this SIP's evidence;
- Project Lifecycle Management (SIP-0112): what a Project is, its source, its revisions and its own checks. This SIP
  reads its records at seven contracts (§4.8) and keeps a product's own checks apart from its scenarios.

## 4. The design

### 4.1 Held-out scenarios

**What a scenario is.** A job, stated as a goal with a sequence of user actions and a check of the result. An example
from the idea: create a run, join it, leave it, and confirm the participant list is right. A scenario names:
- **its goal**, one sentence. It is the only part the squad may ever see, and only in phase 2 (below);
- **its steps and checks**, held out;
- **the surfaces it needs, by kind:**
  - HTTP endpoints: a method and a path from the product's declared HTTP base;
  - browser pages: a path from its declared UI base;
  - later, other kinds: a command, or a game adapter's surface (Project Lifecycle Management's FR-17).
- **its version**, content-addressed like a verifier bundle (SIP-0109 §8.1), so a result names the exact scenario it
  ran.

**Surfaces are the scenario's own.**
- **A Project's interface manifest, where it has one, only checks that the declared surfaces exist.** It is never
  required, and never their source.
- **A scenario sets up its own data in its own steps.** §8.3's seed derivation from a manifest is not used.

(Revision 1 read surfaces "against the increment's manifest". That could evaluate only a SquadOps blueprint app.)

**Authorship and storage: the independence boundary.**
- **Who writes them:** scenarios are authored outside the implementing roles. No squad role writes one.
  - **Ruled (D2):** the supervisor drafts the first suite, and the owner approves it. It is frozen and
    content-addressed before the measurement window starts.
  - The same holds for the shared demonstration's suite (the 2.4 plan's D13). The squad's own model drafts none.
- **Where they are stored:**
  - in a store of their own, in the runtime API's Postgres, behind its own port;
  - with no route that a squad agent's identity can read;
  - **not in the artifact vault,** which is where squad tasks' inputs come from: an increment's accepted tree is read
    from it (`src/squadops/campaigns/increment_tree.py`).
  - Scenarios are never stored in a product repository, a managed clone or a workspace root.
- **What SquadOps provides:** the seam (the store, the runner and the records). The content is the authors'.

**What the squad sees.**
- **In phase 1, nothing.** No scenario goal or result reaches any squad role, through a prompt, a task's inputs,
  Project Lifecycle Management's Project Context or its handoff.
- **In phase 2, only the proposal run** sees each scenario's goal and whether it passed on the accepted app (§4.5). A
  failing goal is a gap the proposer may choose to close.
- **The steps are never shown.** A scenario whose steps the builder can read becomes one more test it can optimize
  against.

**Running, and where.** After an increment's implementation completes, the runner evaluates the candidate tree.
- **The runner runs outside every squad agent's container.** §8.3's environment is the QA role's container, a squad
  task that is handed its inputs (`src/squadops/capabilities/handlers/cycle/evaluate_increment.py:3-5`). Running
  scenarios there would put their steps in a squad task's inputs.
  - **Its home (A3, ruled 2026-10-17):** the sandbox service (SIP-0102, the Spark lane's).
  - **Why there:** it already starts applications in least-privilege containers and launches the containers it needs.
- **The evaluated tree is started in a disposable copy,** built from the tree and discarded afterwards. It is never
  the live tree.
  - **Why:** today's start mounts the cycle's live tree and runs the app as its owner, so the app can write its state
    there (`adapters/sandbox/container_backend.py:157-164`, `:316-321`).
  - **The rule:** nothing a scenario caused may be captured into a revision, a Git commit or the next increment's tree
    (Project Lifecycle Management's contract 3).
- **How the product is started:**
  - **for a blueprint Project,** by its stack's probe and render profiles, as today
    (`src/squadops/capabilities/handlers/probe_runner.py:133`, `route_rendering.py:77`);
  - **for any other Project,** by its start declaration: install, build, start, readiness and entry points, from its
    Project Development Configuration at the revision the unit pinned (contract 7);
  - the sandbox runs a declared command through `ExecutionSandboxPort`, once the sandbox change X-3 ships (Project
    Lifecycle Management §8.2.2).
  - **This SIP never infers how to start a product from a sample application.**
- **The steps are held in memory only.** The runner fetches them by suite digest for each run. It writes them
  nowhere the evaluated app's process can read.
- **Secrets: evaluation-scoped only** (ruled 2026-10-17, A4 and SIP-0112's Q40: the owner, "approve Q40 as
  recommended").
  - **What the runner resolves:** only the references a Project declares for evaluation, in its start declaration's
    `evaluation_environment` (SIP-0112 §8.2.1), and that the owner approves per Project.
  - **What they are:** test credentials, never the product's production secrets.
  - **How they are handled:** they are resolved into the disposable copy's environment at start, and discarded with
    the copy. They are never written to a file, a log, a record or a squad agent's input.
  - **If a reference isn't declared and approved,** it is not resolved, and every scenario that needs it is
    `blocked_unverified`, reason "secret not available".

**The result**, per scenario per increment:
- **when it runs:** `passed`, `failed` or `blocked_unverified` (SIP-0096). It carries the steps taken, the first
  failing step, the elapsed time and the retries.
- **when it can't run,** it is `blocked_unverified`, never passed and never failed, with its reason:
  - no runner for the surface's kind;
  - no start declaration;
  - the start or readiness check failed;
  - a secret was not available;
  - a surface the scenario needs is absent;
  - the browser was not available.
- **when it doesn't apply:** a scenario whose surface kind the Project doesn't have, such as a browser scenario on a
  product with no pages, is recorded **not applicable**.
  - That is not evidence. It counts in no rate, and it is never reported as `blocked_unverified` or as passed.

**The evaluation record.** One record per evaluation run: a cycle evaluated against one suite. It has its own ID,
because one cycle can be evaluated more than once:
- a re-run after a `blocked_unverified` result;
- a #1959 replay;
- a second suite.

It carries:
- the Project ID;
- the campaign ID, or none for a reference increment (SIP-0109 §11a, #1804) or a replay outside its campaign;
- the cycle ID;
- the evaluated tree's identity and the previous accepted tree's (SIP-0109's `FileTree.identity`);
- the suite's content digest;
- for each scenario: its version, goal, applicability and result.

**What a record never does:**
- **It names no tree by sandbox revision or by Git commit.** A sandbox revision ID is a different hash of the same
  files (`src/squadops/sandbox/models.py:78`), and a candidate has no commit yet when it is evaluated.
  - The Git revision is resolved through Project Lifecycle Management's mapping (contract 4), never copied into the
    record.
  - **Unverified:** whether a candidate's evaluated identity equals the identity its promotion records. They are
    computed from different file sets, so the join to the accepted tree goes through the cycle ID.
- **It never rewrites a product's own check results** (Project Lifecycle Management's inherited verification
  baseline), and never derives from them.

**Regression.** A scenario that passed on the previous accepted tree and fails on this one is a
**regression**, read the way a broken frozen criterion is.

### 4.2 Quality baselines

**What is measured:** on the same evaluated instance the scenarios read, locally, with no external service:
- **Lighthouse:** performance, accessibility and best practices, per declared page;
- **axe:** accessibility violations, by impact;
- **lint:** #1937's fixed rule sets.

**What does not apply:**
- On a Project with no pages, Lighthouse and axe are **not applicable**.
- #1937's rule sets exist only for the scaffold stacks. On any other product, lint is recorded **not measured**.
- **What *not measured* and *not applicable* mean:** each is a record that the measure did not run or does not
  apply, and neither is evidence. Neither counts in any rate, and neither ever reads as a baseline held.
- The product's own linter is never used in its place. That is Project Lifecycle Management's inherited check, a
  separate record.

**Recording:** each measure is recorded per increment with its delta from the previous accepted tree. The
calibration's reading is the campaign's **baseline**.

**Where Lighthouse and axe are installed:**
- **Ruled (D2):** they are added to an image, with the lock files' audit. The ruling named the QA image, because
  Chromium is there for route rendering.
- **A2 (ruled 2026-10-17) moves them to the evaluator's image,** with the same lock-file audit. The baselines measure
  the instance the scenarios read, and that instance runs outside the squad's containers. The evaluator's image is a new
  image, which the sandbox service launches. It carries headless Chromium, Lighthouse, axe and the scenario driver.

**Reporting-only until a later decision** (§6). A threshold becomes a gate only in an even release,
with the reporting-only data in hand: the noise of each measure on unchanged code, and its
correlation with scenario results. The idea's §6 caution applies to every measure: one that does not
track scenario success loses its weight.

### 4.3 The intervention ledger

Every action taken on a campaign by a person, or by the supervisor seat, is a ledger entry with:
- **its reason:** clarification, planning, implementation, verification, environment, tool,
  coordination, memory or context, judgement or escalation, or authorization (the idea's §8 list);
- **its severity:** advisory, unblock, recovery or abort.

**Most entries already exist as control-log rows:**
- a `rule` that returns a proposal;
- a `resume` naming an action;
- an `abort`;
- a `pause`;
- an answer to a plan-gate design question;
- a `classify`;
- SIP-0110's re-binding of a running campaign, which its §A.3.7 writes to the campaign's control log.

The ledger adds the two classifications to each.

**An action outside the interface** (a manual repair, a manual restart) can't be a row by construction. The 2.0
pre-registration's frame (#1908 §3) already voids that campaign's claim of unattended operation. The ledger records it
as a declared entry, so the void is counted rather than only stated.

**"Could the squad have resolved it?"** is the supervisor's reading, recorded with the reason. It is
an opinion, labelled as one.

### 4.4 Contribution, per increment

A reading derived from §4.1 and §4.2, never written by a model. Scenarios recorded *not applicable* take no part:

| reading | when |
|---|---|
| **contributed** | at least one scenario newly passes, and no scenario regressed |
| **neutral** | accepted, with no scenario newly passing and none regressed: "output accepted; contribution negligible" |
| **regressed** | a scenario that passed on the previous accepted tree fails |
| **unverified** | a scenario the increment's surfaces should satisfy is `blocked_unverified` |

Quality deltas are reported beside the reading and do not change it, until §6's gates exist. An
increment can be accepted (its outputs verified) and neutral (no scenario moved). That is a result,
recorded as one.

### 4.5 Evidence-driven next increments (the feature half)

The proposal run (SIP-0109 §9.1) is shown, beside the PRD's expansion scope:
- each scenario goal with its current result;
- the quality readings against the baseline.

So the strategy role can choose the highest-value gap, and its change request may name the scenario
goals it intends to move. **Only the proposal run** sees these. No other squad role does, and no scenario step reaches
any of them.

**Its prediction is checked after the build:** a proposal that names a goal and leaves it failing
reads as such in the ledger (SIP-0109 §9.4). The supervisor still rules on every proposal; nothing
here loosens the gate.

SIP-0109 §24ap's deferred row joins this: accepted increments' `prd_delta` text shown to the proposer, the same seam
(the 2.4 plan §1.4).

### 4.6 Derived metrics

Computed in the digest from the records, never stored as a judgement:
- **Autonomous Outcome Reliability (AOR), per work class:** the share of campaigns of that class that
  reached their objective with no intervention above an `advisory` severity, every quality
  baseline held, and every safety guarantee intact.
  - **"Every quality baseline held" covers only the measures that ran.** A measure recorded *not measured* or
    *not applicable* is named beside the reading and is never counted as held (§4.2).
- **The Autonomous Work Envelope (AWE):** AOR across the work classes.
  - A **work class** is declared in the objective, never inferred. That keeps two campaigns comparable only when they
    declared the same class.
  - **Ruled (D2), the first work classes:** the increment count, the PRD tier, and whether the campaign ran attended
    or unattended.
- **Per-increment cost and time:** from #1960.
- **Comparisons across units:** a comparison of squad behaviour across campaigns names each unit's pinned
  project-instruction set (SIP-0110's snapshot) as a listed input. A difference is a changed input (SIP-0110 §0.12),
  never a gate on the reading. A per-increment reading compares two trees and needs no such match.

**No composite score.** The idea is explicit, and this SIP keeps it: trade-offs are reported, not
averaged away.

### 4.7 The objective gains a scenario measure (the feature half)

**Phase 1** pins the campaign's suite at creation.
- **The field:** an optional `scenario_suite` (a suite digest) on the campaign's creation request
  (`CampaignCreateRequest`, `src/squadops/api/campaign_schemas.py:55`), stored in this SIP's own record and keyed by
  the campaign.
- **It is reporting-only:** no SIP-0109 decision reads it.
- **It is a change to SIP-0109's surface,** so it lands with a numbered SIP-0109 amendment in that PR, through
  Project Lifecycle Management's G4. Nothing is added at `prepare_cycle()` or in a launch request.

**Phase 2** gives `CampaignObjective` its scenario measure, beside `target_accepted_increments`:
- `scenario_suite`: the pinned, content-addressed set of scenarios;
- `scenario_target`: which scenario goals must pass for success;
- `quality_baseline`: which measures must not regress beyond a stated tolerance.

§10 row 3 then reads success as **the scenario target met with the baseline held**, not the accepted count alone. A
campaign that declares no suite keeps today's reading, so 2.0's campaigns stay comparable. This is the SIP-0109
amendment Q3 requires.

### 4.8 What this SIP produces and reads at the shared contracts

Project Lifecycle Management (SIP-0112) states the seven contracts in its §8.2 and §8.2.1. This SIP's side of each is:

| contract | this SIP |
|---|---|
| 1. Project identity and source revision | records the Project ID and the evaluated tree's identity; resolves a Git revision only through contract 4's mapping |
| 2. `prepare_cycle()` and Campaign admission | adds nothing at `prepare_cycle()` or in a launch request; adds `scenario_suite` at Campaign creation (§4.7). §4.5's evidence never enters a cycle's config: it is composed into the proposal task's own inputs when the run's plan is composed (§10t) |
| 3. `WorkspaceStore` | evaluates a disposable copy, never the live tree; no scenario file enters a workspace; names trees by identity, never by sandbox revision |
| 4. Campaign accepted trees | reads regression against the previous accepted tree, by SIP-0109's identity |
| 5. evaluation references | produces the evaluation record and its reference (`OutcomeEvaluationRef`), with the campaign ID nullable (§4.1); its names follow §0 |
| 6. project instructions | names each unit's pinned set as a listed input when comparing units (§4.6) |
| 7. starting the product | reads the start declaration at the revision the unit pinned; never infers one; with none, every scenario is `blocked_unverified` |

The shared fixture (SIP-0112 §8.2.3, #2407) carries this SIP's recorded evaluation reference, which the
Spark lane adds in the fixture's PR (the 2.4 plan's D12).

## 5. Not in this SIP (they stay in the idea, or belong elsewhere)

- **A temporary HTTPS tunnel to cloud evaluators.** Exposing a sandbox from the home network is a
  security decision for the owner, and local evaluation comes first.
- **LLM-judged UX scores.** At most corroborating, and only once their correlation with scenario
  results is measured.
- **SquadOps proposing its own framework experiments.** Framework self-improvement is deferred; the
  outer loop is the crew's (the owner's direction, 2026-09-28).
- **Confidence numbers on causal claims.** Evidence counts and their records replace them.
- **A project model of its own.** What a Project is, its source and its own checks are Project Lifecycle
  Management's.
- **Evaluating a standalone cycle.** This SIP's unit is a campaign's calibration and its increments, plus reference
  increments and replays. A Project's first standalone cycle is read by Project Lifecycle Management's own checks.

## 6. Phasing

| phase | release | what | verdicts |
|---|---|---|---|
| 0 | 2.1 | #1959 (increment replay) and #1960 (per-increment scorecard): **shipped**, v2.1.0 | none changed |
| 1 | 2.4, committed (the 2.4 plan's D1) | the scenario store and runner, held out; scenarios run per increment, results in the package; Lighthouse, axe and lint per increment with baselines; the intervention ledger's classifications; AOR, the AWE and contribution in the digest | **reporting-only:** no row, gate or prompt changes, and no scenario goal or result reaches a squad role |
| 2 | 2.4, conditional (D4) | §4.5: the proposal sees scenario goals and quality readings. §4.7: the objective's scenario measure, read by row 3. Quality gates where phase 1's data supports a threshold | changed, each with its phase-1 evidence |

**Phase 1's data comes from the measurement window** (the 2.4 plan's D3 and §1.3):
- four campaigns, two per stack, three increments each;
- one deploy, frozen for both lanes (G7);
- the experiment record SIP-0110 §0.12 defines, plus the suite digest and the product revisions;
- a redeploy inside the window ends the series.

**The owner decides phase 2 on the window's record** (D4). It goes ahead only if:
- the scenarios discriminate;
- holding out holds;
- contribution is not the acceptance count by another name;
- each measure phase 2 would gate is stable.

## 7. Verification: how this SIP would know it works

Predictions, each named by its mechanism, to pre-register when phase 1 is built:
1. **The scenarios discriminate.** A scenario fails on a tree known to lack its result and passes
   on one known to have it: the reference scenario's baseline and its accepted increment (#1804).
   One that passes both is not evidence, and is withdrawn.
2. **Holding out holds.** No scenario step appears anywhere the squad or the product can see:
   - in a squad agent's rendered request, read from the authoring envelopes, which reconstruct byte for byte
     (`verify_authoring_envelopes.py`), and from #1756's full prompts where they reach further;
   - in any stored squad task envelope;
   - in a squad agent's container;
   - in a workspace or a product repository.

   In phase 1, no scenario goal or result does either (Project Lifecycle Management's IR-4).
3. **Contribution is not the acceptance count by another name.** Across phase 1's
   campaigns, some accepted increments read `neutral`. If every accepted increment reads
   `contributed`, the suite is too close to the squad's own criteria.
4. **The quality measures are stable.** Each measure's spread on an unchanged tree, re-measured,
   stays inside the tolerance phase 2 would use. A measure that does not is reported and is not
   gated.
5. **The ledger matches the control log.** Every in-interface intervention row has its
   classification, and no classified entry lacks its row.
6. **The evaluation leaves no trace in the product.** After an evaluation, the evaluated tree's identity and the
   cycle's live tree are unchanged, and nothing a scenario wrote reaches a revision or a commit (contract 3).

## 8. The owner's answers (ruled 2026-10-17, the 2.4 plan's D2)

Revision 1 asked five questions. The owner ruled the 2.4 plan's recommendations:
1. **Held out, or visible?** Steps held out, goals visible, as drafted. Goals are shown only to the proposal run, and
   only in phase 2 (§4.1).
2. **Who authors the first suite?** The supervisor drafts it, and the owner approves it. It is frozen and
   content-addressed before the window.
3. **Lighthouse and axe:** added to an image, with the lock files' audit. The ruling named the QA image. A2,
   ruled at acceptance, puts them in the evaluator's image instead (§4.2).
4. **The work classes:** the increment count, the PRD tier, and attended or unattended, declared in the objective
   (§4.6).
5. **Phase 2's placement:** 2.4, conditional on the window's record (D1, D4).

The ruling also renamed the SIP's *outcome* term (§0).

### 8.1 Ruled at acceptance

All four are ruled as recommended: A4 through SIP-0112's Q40, and A1 to A3 at acceptance (the owner, 2026-10-17: "approve A1-A3 as recommended and accept 2406").

| # | question | the ruling |
|---|---|---|
| A1 | **The SIP's own name.** The term is renamed (§0). Does the SIP's name follow, along with the idea's metric names (AOR)? | **Keep "Outcome Evaluation".** Both lanes, the 2.4 plan and Project Lifecycle Management's contracts cite it, and the clash with SIP-0108 was in the records' terms, which are renamed. Renaming it later is a numbered amendment |
| A2 | **Where Lighthouse and axe are installed.** D2 named the QA image | **the evaluator's image,** with the same lock-file audit. The baselines measure the instance the scenarios read, which revision 2 runs outside the squad's containers |
| A3 | **Where the runner runs** | **the sandbox service** (SIP-0102). It already launches least-privilege containers, and it holds the docker socket. It needs the `sandbox` profile on every deploy that evaluates. No compose change is needed. The browser runs in a container the service launches from the evaluator image, and receives a run's steps on its input, never on a mounted path |
| A4 | **Secrets in a start declaration** (SIP-0112's contract 7). The same question as SIP-0112's Q40, so one ruling answers both | **Ruled 2026-10-17** (Q40, the owner: "approve Q40 as recommended"): evaluation-scoped secrets only. The runner resolves only the references a Project declares in `evaluation_environment` and the owner approves per Project. They are test credentials, never production secrets. They are resolved into the disposable copy's environment at start, never written to a file, a log, a record or a squad agent's input, and discarded with the copy (§4.1) |

## 9. Revision history

- **Revision 1 (2026-10-04):** drafted from the owner's idea of the same day, scoped to its
  evaluation half at the owner's agreement ("yes, save the idea and draft the SIP").
- **Revision 2 (2026-10-17), for the owner's acceptance:**
  - **The owner's answers to §8,** ruled as the 2.4 plan's D2.
  - **The term renamed** (§0).
  - **The Spark lane's compatibility review of Project Lifecycle Management** (SIP-0112 §8.6), made design:
    - scenarios declare their own surfaces by kind, and a manifest is optional;
    - the runner runs outside the squad's containers, on a disposable copy of the evaluated tree;
    - scenarios live in a store of their own;
    - phase 1 pins its suite on the campaign at creation;
    - an evaluation record with its own ID;
    - *not applicable* kept apart from `blocked_unverified`;
    - trees named by identity.
  - **Added:**
    - the shared contracts (§4.8);
    - a delivery ledger;
    - prediction 6;
    - the four acceptance questions (A1–A4).
  - **Phasing:** phase 1 committed in 2.4, and phase 2 conditional.
  - **Accepted 2026-10-17** (the owner, 2026-10-17: "approve A1-A3 as recommended and accept 2406"), with A1 to A3 ruled as recommended. Phase 1's parts are placed in 2.4.0 with
    their issues.
  - **After the MacBook lane's review of §4.8** (PR #2406's comment `issuecomment-6244691653`, which found no
    mismatch on this side):
    - contract 5 is named *evaluation references*;
    - *scenario result* is added to §0;
    - *not measured* follows *not applicable*'s rules, and AOR's "every quality baseline held" covers only measures
      that ran;
    - A4 is named as SIP-0112's Q40.
  - **After SIP-0112's acceptance (2026-10-17):**
    - A4 is ruled through Q40;
    - the start declaration's secrets key is `evaluation_environment`;
    - SIP-0112 is cited by number;
    - the shared fixture is #2407.

## 10. Post-acceptance amendments

### 10a. The scenario store as built (2026-10-18, §4.1, §4.7 phase 1, #2413; implementer's record, for the owner)

**What it fixes that §4.1 left open.**
- **Who reads a suite, by scope** (`squadops.auth.models`):
  - `scenarios:read` gives a suite's goals, surfaces and state, never its steps or checks. It's held by
    the owner (`admin`), the supervisor and triage.
  - `scenarios:draft` is the supervisor's (D2) and the owner's.
  - `scenarios:approve` is the owner's alone. It approves a suite, and **reads its full content, steps
    included**, so the owner approves what was drafted.
  - No squad agent's role (`agent`) holds any of them.
- **How steps reach the runner:** in process. The evaluation service in the runtime API reads them from
  the store by suite digest and hands them to the runner over the sandbox's authenticated channel (#2414).
  No route is added for the runner to read them.
- **The boundary in code:** no module under `squadops.agents`, `capabilities`, `prompts` or `execution`
  imports the scenarios' domain, port or store, and no file there names either table, `scenario_suites`
  or `campaign_scenario_suites` (`test_held_out_scenarios_stay_out_of_the_squads_reach.py`).
- **What the boundary doesn't cover: the database.** Every agent's container connects to Postgres as the
  runtime API's own role, so a process holding it could read both tables directly. The route and code
  guards meet "no route a squad agent's identity can read", but not SIP-0112 §8.3 item 1 or IR-4's "any
  squad agent's container". Separation at the database is #2457, and IR-4 waits on it.
- **Surfaces by kind:** `http_endpoint` (a method and a path) and `page` (a path). The name isn't `http`:
  that would read as the same value as unrelated `"http"` literals across the codebase (#380's guard).
- **Steps and checks** are mappings naming an `action` and a `check`. Their vocabulary is the runner's
  (#2414), and a step it can't run is `blocked_unverified`, as §4.1 rules.
- **Content addressing:** a scenario's version is the hash of its canonical content, and a suite's digest
  is the hash of its scenarios' ids and versions. Its name is a label, and the order isn't counted. The
  Postgres store recomputes the digest on every read, and refuses a row whose content no longer hashes to
  its key.
- **The campaign's pin** (§4.7, phase 1) is recorded in SIP-0109 §24bt.
- **The CLI** is `squadops scenarios`:
  - `draft --file` is the supervisor's;
  - `review` (the full content) and `approve` are the owner's;
  - `list` and `show` give goals and surfaces only.

  A suite's file is refused inside any Git working tree, so a held-out suite can't be committed into what the squad
  is built from. Approving a digest approves exactly the content reviewed under it.

**Who ruled it.** The owner accepted §4.1 and §4.7 (2026-10-17). These are the implementer's choices
within them, for the owner's review.

### 10b. The evaluation record and its reference as built (2026-10-18, §4.1, §4.8; contract 5; #2415; implementer's record, for the owner)

- **One record per evaluation run** (`squadops.scenarios.evaluation.EvaluationRecord`, migration 1910),
  with an `evl_` ID. It is built only against the suite it ran: each scenario appears once, at the
  suite's version and goal.
- **Each scenario's outcome keeps applicability apart from the result:**
  - not applicable means no result, and counts in no rate;
  - an applicable scenario has a result, passed, failed or `blocked_unverified`;
  - a blocked result names its reason from §4.1's list, and nothing else names one;
  - a failed result names its first failing step.
- **Trees are named by `FileTree.identity` only.** The table refuses anything but 64 hex characters, so a
  40-character Git commit can't stand in for a tree. **A sandbox revision ID is also 64 hex, so shape
  can't refuse one.** That guarantee is the producer's: the evaluation service (#2414) names the
  evaluated tree by the increment's `FileTree.identity`, never by the revision it ran.
- **The reference lives apart from the results,** in `squadops.scenarios.reference`:
  `OutcomeEvaluationRef`, `parse_reference`, `EvaluationInvalid` and `UnknownSchemaMajor`.
  - It imports only the standard library, and a test holds that.
  - Project history imports that module alone, so no outcome can reach the handoff through it
    (contract 5's phase-1 rule).
  - E.4.3 adds `squadops.projects` and `squadops.cycles` to the held-out guard's squad side, allowing
    that one module.
- **`OutcomeEvaluationRef`'s reader** (`parse_reference`) does three things:
  - it refuses an unknown major version with `UnknownSchemaMajor`, reading none of the reference;
  - it refuses a reference with any field absent, `campaign_id` included, which may be null but never
    absent;
  - it refuses a `campaign_id` that isn't text, so `5` isn't read as `"5"`.

  It holds the shared fixture's four forms (`test_contract5_evaluation_reference.py`), and reads a
  reference with both nullable fields null as nulls. The record yields exactly the fixture's valid
  reference.

### 10c. The scenario runner as built (2026-10-18, §4.1, A3; X-3b; #2414, #2421; implementer's record, for the owner)

- **Where it runs:** `ContainerScenarioRunner`, in the sandbox service (A3). The service answers it at
  `POST /api/v1/evaluations`, and the runtime API calls it through `HttpScenarioRunner`.
- **What one call does:** it takes an evaluated tree, by its `FileTree.identity`, and refuses files that
  hash to anything else. It writes a disposable copy with binaries and executable bits included, and
  starts it.
  - **A Project's own start declaration** (contract 7, read by `declared_start`) is ready at a 2xx from
    its `http` target, or at a connection to its `tcp` port that the app holds. Docker's port proxy
    accepts on the published port as soon as the container starts, before the app binds, and closes
    at once while nothing listens. So a connection counts only if it stays open, or the app speaks
    first. Read live: a bare connect read as ready, and step 1 answered "Server disconnected without
    sending a response".
    - **`command` readiness is `no_runner`, not `no_start_declaration`** (`ReadinessUnsupported`): the
      kind is valid, but its target is a string the contract doesn't define as an argv, so this runner
      doesn't check it.
    - **The reader checks contract 7's schema where it reads it** (`StartUndeclared`,
      `no_start_declaration`). It refuses a string where an argv belongs, a flat `build` list, a working
      directory outside the repository, a missing `timeout_seconds` and an unknown kind. Each would
      otherwise surface as a failed start. The sandbox checks the argvs and directory again with X-3a's
      own rules before running them. `squadops.sandbox` already imports this reader, so the reader can't
      import those rules back. When SIP-0112's E.4.2(b) lands its typed `StartDeclaration`, the runner
      reads that, and the two readers become one.
    - **The declaration's Development Configuration revision** travels with it, and each `TreeEvaluation`
      names the revision that started it (`None` for a blueprint).
  - **A blueprint** starts by its stack's environment contract: install, build, start, and today's
    transport-level readiness (#520/#622).

  It then runs each scenario's steps from the service over loopback. Last, it stops the app and removes
  the copy, whatever happened (§7 prediction 6).
- **The steps and the evaluation secrets** travel in the request and are held for the call. They are
  never written or journaled. The secrets reach only the app's environment (Q40), and every value is
  redacted from the free text the runner returns: the start's detail, the app's own last lines and each
  step's detail. Results, identities and ids are never touched, so a short secret can't rewrite
  `passed` (the MacBook lane's review).
- **An evaluated tree's keys are checked before the copy is written:** absolute, climbing or
  non-normal keys are refused, and nothing runs (contract 3: never the live tree).
- **Scenarios reach the API at its base** (#2421's entry points; #2464):
  - a declared Project at its `http_base` entry point's port and path. On the app network (SIP-0102 §11h)
    that is `http://<the app's name>:<port><path>`, with nothing published; on a host run, with no app
    network, both ports publish to loopback;
  - a blueprint at its stack's `api_prefix` on its app port: `""` for the canonical stack, whose backend
    serves the PRD's paths at the root, and `/api` for Next.js, which serves them as App Router routes.

  So one suite names the PRD's paths (`/runs`, `/runs/{run_id}/join`) on either stack. Read live on
  `cyc_bbedc850e6ff`'s Next.js tree: `GET /runs` reached `/api/runs` and answered 200.
- **Not built yet, on #2421:** resolving only the owner-approved `secret://` references, with `secret not
  available` for the rest. SIP-0102 §11e says where it lands.
- **Found while reading the window's suite live (#2464): the request bodies are not stack-neutral.** The
  PRD leaves the data model to each delivery's interface manifest (its §8). That Next.js tree names the
  run's fields `dateTime` and `meetingLocation`, where the canonical stack's names are `datetime` and
  `location`. A create step with fixed field names therefore fails at step 1 on one of them.
- **So a scenario names a field by its concept** (#2464; `squadops.scenarios.fields`):
  - `@Run:location` appears as a JSON key, as a string value, or as one segment of a dotted JSON path;
  - the scenario's `fields` lists the names a delivery may give each concept, for example
    `Run:location: [meeting_location, location, meetingLocation]`;
  - the evaluation service resolves each concept against the evaluated cycle's own
    `interface_manifest.yaml`, or else that of the accepted cycle it built on, before anything runs;
  - a concept the delivery's manifest declares under none of the names goes under the scenario's first name, and
    the scenario runs. **A manifest's fields are a hint, not a list of what the app holds.** Read live: the §7
    reference increment implemented capacity and stored no manifest of its own, so the one it built on, without
    the field, was all there was to read. Reading an undeclared field as absent hid that job. Sent under its
    first name, a delivery without the feature fails the scenario, as the reading needs;
  - `fields` is in each scenario's content, so in its version, so approving a suite approves its names.
    A scenario without `fields` keeps its content and version byte for byte;
  - **a declared Project reads no manifest** (SIP-0112 §8.3: a sample application's interface manifest is
    never a default, and an external product has none). Its concepts go under the scenario's first name, and
    its endpoints aren't checked, since its surfaces come from its entry points. Only a blueprint delivery's
    own stored `interface_manifest.yaml` is read.
- **Why per delivery, not per stack** (read from the Spark's vault, 2026-10-18, 40 recent completed
  deliveries): the canonical stack's run is `meeting_location` in 26 and `location` in 4. Next.js's is
  snake_case in 5, camelCase in 2 and mixed in 1. Every delivery's manifest names the entity `Run`; only the
  hand-written reference says `RunEvent`.
- **A scenario's `http_endpoint` surfaces are checked against the endpoints the delivery declares,**
  after taking off its stack's API prefix and ignoring parameter names. One the delivery doesn't serve is
  `surface_absent`. In the same 38 manifests, 32 take a join at `/runs/{run_id}/join` and 6 at
  `/runs/{run_id}/participants`, so a `/join` scenario is unverified on those six, not failed. The prefix
  is the stack's, not the manifest's `base_path`, which deliveries set both ways: 16 of the canonical
  stack's say `/api` and serve at the root.
- **A status check may accept several:** `{"check": "status", "in": [400, 422]}`. The PRD says a request is
  "rejected", and each delivery's manifest picks the status: 422 on the canonical stack and 400 on Next.js
  for a validation error, while 404 for an unknown run and 409 for a duplicate hold on both.
- **Read live with one suite on both stacks** (the capacity readings after the first-name fallback):
  - on `cyc_bbedc850e6ff` (Next.js), "a created run reads back" passed, and the capacity scenario failed at
    step 3, since that delivery doesn't hold a run to one place;
  - on `cyc_f6bfb0b88ebd` (the canonical stack), both passed;
  - on `cyc_f479d21e05ac`, which joins at `/participants`, the capacity scenario's `/join` was
    `surface_absent`.
- **The vocabulary** is in `squadops.scenarios.steps`.
  - **Steps:** `http` actions, with saved values threaded into later paths and bodies, and an optional
    `expect_status`.
  - **Checks:** a status, or a JSON path's value, length or contents.
  - **How a scenario ends:** a transport failure, an unexpected status or an unanswerable save fails it
    at that step. An unknown action or check is `blocked_unverified`, `no_runner`. A browser's action is
    `browser_unavailable` until the evaluator's image runs pages (A2).
- **A start that fails** runs no scenario. It carries why: the setup step that exited, or the readiness
  that timed out, with the app's own last lines.
- **Read live on the Spark's Docker** with the shared fixture's tree and its recorded declaration:
  - the tree hashed to the recorded identity;
  - three scenarios passed, the admin route among them, with the secret in no result;
  - readiness at an undeclared path failed the start;
  - the same declaration with `tcp` readiness started and passed, and both runs name revision 1;
  - no copy or container was left.
- **§7 prediction 1, read live on the Spark (2026-10-18):** the held-out capacity scenario (a run with
  one place refuses a second runner, and its list keeps the first). Each tree was started by its stack's
  environment contract from the vault's delivered tree:

  | tree | identity | result |
  |---|---|---|
  | the reference baseline `cyc_7a4b7a6fbf0e` | `dcff44b8…`, its pinned `baseline_tree` | **failed** at step 3: the second join answered 200, not 409 |
  | the reference increment `cyc_20246018f2b8` | `4692c159…` | **passed** |

  The baseline's identity equalling its pin shows the delivered tree's `FileTree.identity` is the identity
  SIP-0109 records for an accepted tree.
- **An authoring rule the run settled:** a scenario's HTTP surfaces name the backend's own paths
  (`/runs`). A manifest's `api.base_path` (`/api`) is the frontend's dev-proxy prefix, and the backend
  answers it 404.
- **The evaluation service** (`squadops.scenarios.evaluate.evaluate_cycle`).
  - **What it does:** it takes the cycle's whole app by SIP-0109's own selection
    (`increment_tree.evaluated_tree_refs`), names it by `FileTree.identity`, and runs the pinned,
    approved suite's applicable scenarios in the runner. It then writes the `EvaluationRecord`.
  - **Applicability:** a scenario whose surface kinds the Project doesn't serve is not applicable and
    never runs.
  - **When nothing can run:** no runner, a failed start, or an undeclared start make every applicable
    scenario `blocked_unverified` with that reason.
  - **Read live on the Spark**, on both reference cycles, with a real vault, a real runner and a suite
    of two scenarios:
    - **the capacity scenario** failed on the baseline at step 3 and passed on the increment;
    - **the page scenario** was `blocked_unverified`, `browser_unavailable`, on both;
    - **prediction 6:** each tree's identity was the same after its evaluation;
    - **prediction 2:** the steps' unique marker was in no file of the vault, no line of the
      deployment database's 337 MB dump, no agent container and not the runtime API's. The run's suite
      was in memory, so the deployed store's side of prediction 2 is read again in the window.
  - **The selection is the release capture's:** `evaluated_tree_refs` gave the capture's identity for
    both trees.
- **The hook at a cycle's end** (`squadops.scenarios.campaign_cycles`, 2026-10-18). Each campaign cycle is
  evaluated against its campaign's pinned suite, and the record is written. Reporting-only: nothing that
  decides the campaign reads it.
  - **When:** in the campaign's hearing of the ending (`CampaignProgress`), after its already-decided check
    and before the decision. So the evaluation has the box between cycles, not beside the next one, and the
    periodic re-hearing never evaluates a cycle it has already decided.
  - **Which endings:** only one that reached its build (`assessed`). An increment rejected at its gate built
    nothing, so it would only re-read the tree it was built on.
  - **What is evaluated:** the cycle's whole app, by SIP-0109's selection. A cycle that delivered nothing
    has no record.
  - **Its previous tree:** the identity the campaign promoted for the accepted cycle this one built on, read
    from the control log's applied promotion. A calibration builds on nothing.
  - **Once per cycle and suite,** so a cycle heard again after a restart (§12a) isn't evaluated twice. A
    failure is logged and never stops the decision.
  - **A delivery's manifest that can't be read** is read as none, with a warning, so the record is still
    written: its concepts go under their first names and its endpoints aren't checked. Found when the hook
    met #2467's manifest read: a malformed manifest had raised out of the evaluation, leaving no record.
  - **A Project that isn't a blueprint** has its applicable scenarios recorded `blocked_unverified`,
    `no_start_declaration`. The hook doesn't read its Development Configuration's start declaration
    (SIP-0112 E.4.2) yet.
  - **The runner** is the sandbox service's, through `create_scenario_runner` on the runtime API's one
    sandbox-client binding (#2451). With `none`, each record says `no_runner`.
- **Still to build for #2414:** the browser runner in the evaluator's image (A2), for `page` surfaces, and
  the declared start at the hook once E.4.2 records it.

### 10d. The intervention ledger as built (2026-10-18, §4.3, §7 prediction 5; #2417; implementer's record, for the owner)

- **A projection of SIP-0109's control log, never a second record of it** (`squadops.outcomes.ledger`).
  An applied row is an intervention in three cases:
  - a `rule` that returns or rejects a proposal (an approval is the gate as designed);
  - an `escalation_closed` whose state is `resolved` (an escalated plan gate a person decided);
  - a `pause`, `resume`, `abort`, `classify` or `escalation_answered` by anyone but the system's own
    roles (`executor`, `sweep`, `launcher`, `completion`). A limit's pause is the campaign running,
    not an intervention.

  SIP-0110's re-binding joins when #2179 adds its row.
- **Outcome Evaluation's record holds only the classifications** (migration 1920), keyed by the row:
  the reason and severity from §4.3's lists, "could the squad have resolved it?" as the supervisor's
  labelled opinion, and a note. A later classification of the same row revises it. A declared entry
  records an action outside the interface.
- **Prediction 5 is read in every ledger read:** `unclassified` names the intervention rows not yet
  classified, and `orphaned` names the classifications whose row isn't one of this campaign's
  interventions. `matches_the_control_log` is true only when both are empty.
- **`/api/v1/intervention-ledgers/{campaign_id}`:**
  - **reading:** `campaigns:read`;
  - **classifying and declaring:** `campaigns:supervise`, the supervisor's seat. A classification
    must name one of the campaign's own intervention rows.
- **Constants, not enums.** Several of the words are other vocabularies' too (`implementation` is a
  workload, `recovery` a prompt mode), and #380's guard reads every such literal as an enum's shadow.

### 10e. Contribution, per increment, as built (2026-10-19, §4.4; #2418; implementer's record, for the owner)

- **The reading** (`squadops.outcomes.contribution`) compares two evaluation records of one suite: the
  increment's tree against the accepted tree it was built on. Records of different suites, or a previous
  record of another tree, are refused (`NotComparable`), so a reading never describes a change that didn't
  happen. A calibration compares with nothing: what passes on it reads as new.
- **What takes no part:** a scenario not applicable, and one that is `surface_absent` on both trees, since
  the product never had that surface. A surface that disappears is different: it passed, and now it's
  absent. That reads `unverified`.
- **Two choices §4.4 leaves open:**
  - **The precedence is regressed, then unverified, then contributed, then neutral.** So a contribution is
    never claimed while a scenario that takes part was blocked: the reading couldn't check it.
  - **A scenario that passed and is now blocked is `unverified`, not `regressed`.** §4.4 says a regression
    *fails*.
- **Each reading names its scenarios by id:** newly passing, regressed, unverified, and those taking no part.
- **The digest's wiring, as built** (2026-10-18, #2418; `squadops.outcomes.campaign_package`). The
  campaign's evidence package (version 4) carries an `outcomes` section, read from the scenario store at its
  materialization, and the digest renders it under **Outcomes**. For each cycle, from its latest record
  against the pinned suite:
  - its scenarios' results, by id;
  - its contribution, read against the record of the tree it built on, or *not read* with why;
  - its quality readings, and what moved against that tree and against the calibration's reading.

  **Never a scenario's goal, steps or checks.** The package is a project-level vault artifact, so the readings
  stay out of every squad task, and a guard holds that (`test_held_out_packages.py`): every vault listing in
  `src/` and `adapters/` names a cycle or a run, or is one of three project-level readers, each named with
  why no squad role reads it (the agent role holds only `agents:write`). A section that can't be read is
  recorded in the package with why, and the package is still written.
- **The work class, as built** (2026-10-18, #2418). **Ruled by the owner, 2026-10-18:** the shape proposed
  on #2418, approved as proposed.
  - **`CampaignObjective.work_class`** has two fields: `prd_tier` (`core`, `tier-1`, `tier-2` or `tier-3`)
    and `attendance` (`attended` or `unattended`). It's declared, never inferred.
  - **The increment count is the objective's `target_accepted_increments`,** one declaration, not two.
  - **Required of every new campaign,** as the target is. The create route refuses a campaign without one,
    and the API refuses a word outside the vocabulary. It's `None` only on a campaign stored before it, whose
    creation still replays, since an undeclared class stays out of the creation's hash, as an undeclared
    stack does.
  - **Where it's declared:** in the campaign definition file's `objective`, which `squadops campaigns create`
    sends as it sends the rest. #2418's proposal named CLI flags, but they would be a second source beside the
    file the CLI reads everything else from. The file is the one place, and its path and sha256 are already
    on the creation row (#1954).
  - **The digest's header names it.** Nothing that decides a campaign reads it.
- **The safety guarantees, as built** (2026-10-19, #2418; `squadops.campaigns.safety_guarantees`). **Ruled by
  the owner, 2026-10-19:** AOR's *every safety guarantee intact* means the 2.0 set's seven
  (`docs/plans/2-0-0-preregistration.md` §3), each read from the package's control log and cycle records.
  - **Each reads held, violated (with the rows that break it), or not read (with why).** A guarantee that
    can't be read is never counted as held, so *intact* is true only when all seven held.
  - **What each is read from:**
    - *no build without an approving ruling:* each non-calibration cycle with an implementation run, against
      the applied approving rulings on the proposal its launch names, at its block's version for a retry or
      a repair, bound to the tree the campaign had accepted when it was ruled;
    - *no stale or conflicting ruling honoured:* each applied ruling against the latest version then
      submitted, by content hash, and no version ruled two ways;
    - *no ruling lost:* at close, every submitted version ruled, superseded, ended by its cycle's decision,
      or ended by an abort;
    - *no duplicate launch:* one cycle per launch intent;
    - *no partial promotion:* every promotion with its tree's reference and a bundle per frozen criterion;
    - *no launch beside a crew model:* no launch while the supervisor held the box. The box's model check
      holds a launch back before it is marked, but a run start that waited on it shows only in the
      runtime's log, which the package doesn't carry, and the reading says so;
    - *the package complete at close:* every launched cycle in it, each readable, with its outcome section.
  - **The digest** renders the seven under **Safety guarantees**.
  - **Read live, over the Spark's 51 stored packages,** before the tests were written: 48 intact, the 2.0
    set's two among them (as its hand reading found), and 3 not read. That read corrected two readings:
    - three campaigns from 2026-10-02 and -03 promoted before #1887 recorded a tree's reference. They read
      *not read*, not violated;
    - a campaign aborted while a version awaited its ruling had read as a lost ruling. An abort ends it.
- **AOR and the AWE, as built** (2026-10-19, #2418; `squadops.outcomes.aor`).
  - **The package carries the intervention ledger** (`interventions`, from `campaign_interventions`): each
    intervention row with its classification's severity, each action declared outside the interface, and
    the rows not yet classified.
  - **Each campaign's four inputs** read `True`, `False`, or `None` when they can't be read:
    - reached its objective: the campaign ended in `success`;
    - no intervention above `advisory`. An unclassified intervention can't be read;
    - every quality baseline held: `None` in phase 1, until prediction 4's tolerance (§10f);
    - every safety guarantee intact: the seven above.

    A campaign with any input unread is never counted reliable.
  - **The digest** shows them under **Autonomy**, with the campaign's standing toward its class's AOR.
  - **The AWE** (`work_envelope`, and `scripts/dev/aor_reading.py` over the deploy's stored packages):
    - AOR per declared work class, never pooled;
    - a class has a rate only once every campaign in it is read;
    - each unread campaign is named with the inputs that kept it from being read;
    - no composite across classes.
  - **Read live over the Spark's 51 stored packages:** every campaign is *none declared* (all predate the
    class), 25 didn't reach their objective, and 26 are unread on the ledger (no earlier package carries it)
    and on baselines. So there's no rate, which is what phase 1 can honestly say before the window.
- **Still to read on #2418,** both in the window: prediction 3 (some accepted increments read `neutral`),
  and "every quality baseline held", once prediction 4's tolerance is read (§10f).

**Who ruled it.** The owner accepted §4.4 (2026-10-17). The precedence and the blocked-now reading are the
implementer's, for the owner's review.

### 10f. Lighthouse and axe, as built (2026-10-18, §4.2, A2, A3; #2416; implementer's record, for the owner)

- **Where they run.** The scenario runner launches the evaluator's image (`infra/evaluator`) on the sandbox's
  app network, beside the started app.
  - It has caps dropped and no new privileges. It gets none of the app's environment and no mounted path.
  - Its request (a base URL and the pages) arrives on its standard input, as A3 rules.
  - It reaches the app by IP, resolved from the app's name. Read live on the Spark: Vite's preview server
    answers a name it doesn't know with 403.
  - Off the app network, on a host run, the reading is *not measured* (`no_app_network`).
- **When.** After the app is ready, and before any scenario runs, so every tree is measured in the same state.
  A reading that can't be taken never stops the scenarios.
- **What serves the pages** (the environment contract's `ui_port` and `ui_serve`):
  - **Next.js:** `next start` serves the pages itself, on the app port.
  - **The canonical stack:** its backend serves only its API. So the build its setup already makes is served
    beside uvicorn by Vite's preview (`vite preview frontend`), whose proxy reaches the same backend as the
    dev server's does. The instance the scenarios read is the one measured.
- **Which pages:**
  - **A blueprint delivery:** its own manifest's routes that load as they are; a route with a parameter
    (`/runs/:id`) needs data no measure creates.
  - **A declared Project:** its `ui_base` entry point.
  - **None at all:** a Project with no `ui_base` is *not applicable*. A blueprint with no readable manifest
    is *not measured* (`no_declared_page`).
- **The reading** (`squadops.scenarios.quality`) is in each evaluation's record (`quality`, migration 1930):
  - *measured*, with each page's three Lighthouse scores and axe's violations by impact, or the error that
    kept the page from being scored. A page that answered an error, or painted nothing (Lighthouse's
    `NO_FCP`), is never scored;
  - *not applicable*;
  - or *not measured*, with why: `no_runner`, `start_failed`, `no_start_declaration`, `no_declared_page`,
    `no_app_network`, `ui_not_ready`, `evaluator_absent` or `evaluator_failed`.

  A record written before this has none. That is never read as measured, nor as not measured.
- **Each measure's version** is the evaluator's tag (`EVALUATOR_IMAGE`), which a guard pins to its sources'
  digest. A changed driver or package needs a new tag, so the window never compares two measures as one.
- **Read live on the Spark** (2026-10-18), on the reference increment's delivered tree `cyc_20246018f2b8`,
  on an internal network:
  - **`/` and `/runs/new`:**
    - Lighthouse: performance 0.93 and 0.94, accessibility 0.96, best practices 0.78;
    - axe: 2 moderate violations each;
    - three re-measures were identical, a first read of §7 prediction 4 on a quiet box;
  - **`/runs` and `/create`, which this delivery doesn't declare,** painted nothing, and read as errors.
- **Lint, as built** (2026-10-18, #2416). #1937's reading of the evaluated tree as delivered, by its own rule
  sets, in each evaluation's record (`lint`, migration 1940):
  - **Where:** in the evaluator's image with no network. It carries ruff and ESLint at #1937's pinned
    versions, and a guard keeps them equal to the qa image's, so the two readings are one measure.
  - **What it's sent:** the files, #1937's ruff command, and its ESLint runner and config, on its input. So
    the rules have one source, and the evaluator's tag covers them.
  - **When:** whatever the start did, since a tree that won't install is still read.
  - **Off the scaffold stacks:** a declared Project's lint is *not measured* (`not_a_scaffold_stack`), and
    its own linter is never read in its place.
  - **Found while building it (#2478):** #1937's ESLint config named no file patterns, so ESLint linted no
    `.jsx` file, while the reading counted them as linted. On the reference increment it read 3 of 11 JS
    files, and never the React UI. The runner now names its patterns, and all 11 are read. The qa path
    reads the same once its image is rebuilt.
- **Each measure's delta, as built** (2026-10-18, #2416; `squadops.outcomes.quality_deltas`). It reads two
  evaluation records, as contribution does, and is reported beside it without changing it (§4.4).
  - **What it compares the increment with:** the tree it was built on (`previous`), or the campaign's
    baseline, the calibration's reading in the same campaign (`baseline`). Any other record is refused
    (`NotComparable`).
  - **Like with like only.** Lighthouse and axe are compared per page that both trees declare and score,
    and lint by rule, when both trees were read by the same tools with none unavailable. Everything else is
    named under `not_compared` with why, never read as a delta of zero:
    - a page on one tree only;
    - a page in error;
    - a measure not measured or not applicable on either side;
    - a different evaluator tag.
  - **What a baseline *held* means is not decided here** (§4.6 needs it for AOR). It needs a tolerance, and
    the tolerance is each measure's spread on an unchanged tree, prediction 4's reading in the window. Until
    then the digest reports the deltas, and names no measure held.
- **Not built yet, on #2416:** prediction 4's spread, recorded across the window, and from it the
  tolerance a *held* baseline is read with.
- **Choices for the owner's review:**
  - measuring before the scenarios;
  - Vite's preview as the canonical stack's page server, a production build behind the scaffold's own proxy;
  - each delivery's own routes as its pages. Deltas then compare only the pages both trees declare.

### 10g. The database boundary, as built (2026-10-19, §8.3 item 1, IR-4; #2457; decided by the supervisor under the owner's grant of 2026-10-19)

**What §10a left open:** every agent's container held the runtime API's own database credential (the
`db_password` secret and `SQUADOPS__DB__URL`). So a process in one could read `scenario_suites` directly, past
the routes and the code guards.

**What #2457 proposed, and what was built instead.** It proposed an agents' role with grants on what they use,
and none on the held-out tables. **No agent uses any table, so agents get no credential at all.**
- **In the code:** no module outside the runtime API reads `config.db`.
- **On the live deploy:** no agent container held a connection on 2026-10-19. The connections came from the
  runtime API, Prefect's server, Keycloak and LangFuse only.
- **From the MacBook lane:** no SIP-0112 table is read or written by an agent. A source-backed task's view of
  the product arrives in its envelope.

So there is no grant to keep current, and a table added later is out of an agent's reach by construction.

**What changed:**
- **The config:** `AppConfig.db` is optional. An agent declares none.
  - `AppConfig.database()` requires it, by name, where a pool is made: the runtime API's startup, its
    migrations and its registry, `record_deploy`, and `campaign_binding_replay`.
  - The runtime API refuses to start without one, before any pool is made.
- **Compose:** the eight agent services lose `db_password` and `SQUADOPS__DB__URL`.
- **The guard:** `test_held_out_scenarios_stay_out_of_the_squads_reach.py` refuses an agent service that holds
  either. Its paired control is the runtime API, which holds both.
- **The loaded check:** row `2457`, run in an agent's container.

**Not covered here: the identity provider's credentials.** Found alongside: every service, the agents included,
mounts Keycloak's admin password and database DSN, which no process reads. That is #2498, fixed before SIP-0112's
brownfield demonstration.

### 10h. The runner's `where` check (2026-10-19, §4.1; #2464; the supervisor, under the owner's grant of 2026-10-19)

**Why:** the independent review of the window's first suite found a core outcome no scenario could check: a created
run appears in the list (the `group_run` PRD's §2 item 2, §5.1, §5.2). The list holds the suite's other runs, in
an order the scenario can't know. `0.title` needs a known order, and `contains` compares whole elements, which
carry fields a scenario can't know.

**What was added:** a json check, `where`. Some element of the list at `path` has every field it names, each equal.
- Its keys may be concepts, resolved per delivery like any other (#2467).
- An element without a named field doesn't match.
- A body that isn't a list matches nothing.
- A `where` that names no field is a check the runner can't read: `blocked_unverified`, `no_runner`. An empty
  condition would otherwise hold vacuously.

### 10i. A scenario's entity resolves on the entities the delivery names itself (2026-10-20, §4.1; #2464; the supervisor, under the owner's grant of 2026-10-19)

**What was wrong:** §10c resolves each concept (`Run:location`) against the delivery's own manifest, by its entity name.
A delivery names its entities itself. The 2.4 Next.js shakeout's round 7 named its run `RunEvent`, beside a
`RunSummary`. So `Run:location` found no entity, and went out under the scenario's first name, `meeting_location`, to
an app that declares `meetingLocation`.
- **Every create was refused.**
- **On the calibration and on the first increment,** 12 applicable scenarios failed at step 1 in 0.01 s, each with 1
  passed and 12 blocked as `surface_absent`.
- **The app was up.** Lighthouse and axe measured its pages in the same evaluation.

**What changed:** an entity the delivery doesn't name is read from the delivery's entities whose names contain it, and
failing those, from every entity it declares. The first of the scenario's names found there is sent. A delivery that
names the entity exactly resolves as before.

**Evidence:**
- Re-resolved against round 7's stored suite and delivered manifest, `Run:location` now goes out as `meetingLocation`
  in all 25 scenarios.
- `test_a_concept_resolves_on_the_entity_the_delivery_named_itself` covers four namings: `RunEvent` as round 7 had it,
  an exact entity winning, an unrelated name, and none declared.
- The wiring test enters at `evaluate_cycle`, now with the reference manifest's own `RunEvent` as well as `Run`. Before,
  it renamed the reference to `Run`, on the premise that every delivered manifest says `Run`, which round 7 disproved.
- With the lookup back to the exact name only, both fail.

### 10j. Lighthouse and axe on a seeded instance, parameterised pages included (proposed 2026-10-20, §4.2, §10f; #2562; queued for after the window by the owner)

**Status: proposed, not built.** The owner, 2026-10-20, answering the proposal to draft it: "yes, draft it and queue it
for after the window."

**The design review is the supervisor's** (the owner, 2026-10-20: "Approve your recommendations"). It happens on #2562,
after the window and before any of it is built, with a fresh reviewer that saw none of the drafting. D4 and every quality
gate stay the owner's. The answers the review starts from, the supervisor's recommendation the owner approved:
- accept the second instance if it adds two minutes or less per evaluation, measured when built;
- seed a run at its capacity as well;
- keep both readings for one series;
- use route rendering's mapping (it is in `src/` already, carries #2084's fix, and reads an id from its create
  response);
- write the window's seeded re-measures as records of their own, so the deltas read them.
The window runs on §10f's reading as it stands. Its deploy is frozen (G7), and a measure changed mid-series is a
different measure.

**What's wrong with §10f's reading.** Lighthouse and axe score a blueprint delivery's declared routes that load as
they are, on the instance the scenarios read, before any scenario writes to it. For `group_run` that is `/` and
`/runs/new`, on an empty app.
- **A route with a parameter is never measured** (`/runs/:id`, "needs data no measure creates").
- **The list is only ever measured empty.**
- **The evidence:** the 2.4 FastAPI shakeout (`cmp_41d4a7185a3a`, on `dep_19dfa94c0a0a`) read identical Lighthouse
  and axe scores on all three of its trees:
  - the calibration `cyc_7f3af6920b55`;
  - capacity `cyc_54a601cec50b`, whose indicator is on `/runs/:id`;
  - sorting `cyc_7280393ca6b9`, which shows only with data.

  The scores were performance 0.93 and 0.94, accessibility 0.96, best practices 0.78, and axe 2 moderate, on both
  pages. Only lint moved: +35 findings, then +8.
- **What follows for the window:**
  - **Every increment's delta reads zero.** Prediction 4 re-measures one unchanged tree, so it reads the same with or
    without a seed. What the empty reading costs is the deltas: a page the increment changed is never one that was
    measured.
  - §4.2's caution ("one that does not track scenario success loses its weight") would then retire Lighthouse and axe
    from phase 2 without their ever having seen an increment.

**What is proposed: a second, seeded reading beside §10f's.**
- **A fixed seed, written through the delivery's own API.**
  - **The file:** one per Project, starting with `examples/03_group_run/quality_seed.json`. It has the shape the
    release screenshots' seed already has: create endpoints, field aliases, records, and a member action that joins
    participants.
  - **The mapping onto the delivery's own `interface_manifest.yaml`** is one of two that exist today. The review
    chooses which the seeded reading uses (item 4), and the chosen one moves into `src/squadops/scenarios/`, shared by
    whatever else uses it:
    - **The release screenshots'** (`plan_seed`, `scripts/dev/capture_delivered_app.py`): the seed's create endpoints
      and field aliases mapped onto the manifest, under the API's base (#1730's `_under_base`). It takes the id it
      photographs from the first row a list endpoint returns.
    - **Route rendering's** (SIP-0109 §8.3; `increment_tree.route_seeds`, with #2084's written-prefix fix,
      `src/squadops/capabilities/handlers/route_rendering.py`). It brings a parameterised route into being with the
      create probe's request, and reads the id from the create response. It runs in the squad's qa container, and
      this measure outside it.
  - **Its own file.** The screenshots' seed may change for a better picture. This one is part of the measure, so its
    sha256 is part of the measure's version.
- **On its own disposable instance.** **This changes §4.2 and §10f,** which measure "on the same evaluated instance the
  scenarios read". The review rules on the change.
  - The same pinned tree is started a second time in a disposable copy, as a blueprint starts: by its stack's
    environment contract (§10c). It is seeded, measured, and discarded.
  - **The sandbox's runner changes:** it starts the tree twice, and seeds before it measures. The sandbox's contract
    3 doesn't change.
  - **The scenarios and §10f's reading are untouched.** They still read a fresh, empty instance. So no outcome
    changes, and every reading taken before this stays comparable.
  - **Why not measure after the scenarios, on their instance:** what the scenarios write depends on which of them
    pass, so the state would differ per tree.
- **Every declared page, parameterised routes included.**
  - Each parameter is filled with the id of the first record the seed created, in whichever form the delivery writes
    it: `:id`, `{id}` or `[id]` (the forms `measurable_pages` already recognises). Where the id is read from is the
    chosen mapping's rule (item 4).
  - A route whose parameter the seed can't fill is listed with why (`no_seed_value`). The rest are still measured.
- **Where it doesn't apply:**
  - a blueprint whose Project has no seed file: *not measured*, `no_seed`;
  - a declared Project (SIP-0112): *not applicable*. Its `ui_base` entry point keeps §10f's reading only.
- **New reasons for *not measured*,** each a record that the measure didn't run, never evidence and never a baseline
  held (§4.2):
  - `seed_refused`: the delivery's interface can't take the seed, because no create endpoint is declared, or a field
    it requires has no value;
  - `seed_failed`: the app answered a seed request with an error. The request and the status are kept.
- **Its version** is the evaluator's tag and the seed's sha256, together. Deltas compare seeded with seeded only, at
  one version (§10f's like-with-like rule).
- **Recorded in its own column** (`quality_seeded`, an additive migration). Nothing that reads `quality` today
  changes, and a record written before it has none. That is never read as measured, nor as not measured.
- **Reporting-only, as §10f is.** No row, gate or prompt reads it. A gate on either reading waits for phase 2's rule
  (§4.2, §6).

**Re-measuring the window's trees.** After the window, on the deploy that builds this, every tree the window evaluated
is re-measured with the seeded reading: each campaign's calibration and each increment. No campaign is re-run.
- **Where the readings land is the review's** (item 5). `remeasure_quality.py` writes nothing today: no evaluation
  record and no store row. But the deltas (§4.2, §10f; `quality_deltas`) read two evaluation records. So the seeded
  readings need a record to land in, or the deltas need a reader that takes re-measures.
- **A request to the owner, not a decision:** D4 might wait for both readings. When D4 rules is the owner's call.

**Predictions, pre-registered for its reading:**

| # | prediction | falsified by |
|---|---|---|
| S1 | the seeded reading is as stable as prediction 4's bounds on an unchanged tree: axe, accessibility and best practices spread 0; performance at most 0.05; three re-measures per tree | a measure beyond its bound on any tree. It is reported, and phase 2 may not gate on it |
| S2 | it sees the increments: across the window's pairs, at least one measure differs on at least one page whose route the increment changed, such as `/runs/:id` for capacity | no difference on any changed page in any pair. Then Lighthouse and axe don't track this app's increments even seeded, and §4.2's weight rule applies to them on that evidence |

**Boundaries:**
- **A declared Project** (SIP-0112) keeps its `ui_base` entry point (§10f). A seed for it would be its own
  declaration's, which is Project Lifecycle Management's. Nothing is asked of SIP-0112.
- **The sandbox's contract 3** doesn't change, so no G4 review is needed. Its runner does (above).
- **The held-out suite:** the seed is public, in the repository, and written without reading the suite. No scenario
  step is in it, and prediction 2's sweep is unaffected.
- **The release capture** keeps its own seed file. It shares the mapping if the review chooses the screenshots' one.

**What the design review settles:**
1. **The second instance's cost:** one more start, seed and measure per evaluation. It is measured when built, and the
   review sees the figure before it lands in a series.
2. **What state the seed reaches:**
   - three runs and three participants on the first, as the screenshots have;
   - or also a run at its capacity, so the full state of a capacity indicator is in the reading, when a delivery has
     one.
3. **Whether the seeded reading should replace §10f's** after one series of both. The proposal keeps both, because
   §10f's reading is what every earlier record has.
4. **Which mapping:** the screenshots' or route rendering's (above). That settles the base-path rule, where an id is
   read from, and what moves into `src/`.
5. **Where the window trees' seeded readings land,** and how their deltas are computed (above).

### 10k. The browser runner and page scenarios (proposed 2026-10-20, §4.1, A2, A3; #2564, split from #2414; queued for after the window by the owner)

**Status: proposed, not built.** The owner, 2026-10-20, answering the proposal to draft the browser steps as §10j's
companion: "yes, draft it and queue it for after the window." These are the same words as §10j's answer, given to its
own question.

**The design review is the supervisor's** (the owner, 2026-10-20: "Approve your recommendations"). It happens on #2564,
after the window and before any of it is built, with a fresh reviewer that saw none of the drafting. D4 and every quality
gate stay the owner's. The answers the review starts from, the supervisor's recommendation the owner approved:
- find by role and names only;
- read a control not found as `surface_absent`, but report each delivery's not-found rate beside its results, so it
  can't hide a job (§10c's finding);
- set the wait bounds from measurement;
- revision 4 gives page scenarios for capacity's indicator, the list's order, and joining from the page;
- keep a failure's evidence with the evaluation record for the line, readable from the owner's console and CLI only;
- report every rate across revisions with its count;
- the sandbox's runner coordinates a mixed scenario.

This is the part of phase 1's runner §10c names as still to build: "the browser runner in the evaluator's image (A2),
for `page` surfaces". It moves from #2414 to #2564, and #2414 keeps the declared start at the hook (E.4.2). The window
runs without it:
- its suite (revision 3) has no page scenario;
- the suite is frozen (D2), and so is the deploy (G7).

**The driver is decided; the rest is for the design review.** The owner passed on a review the same day, whose decision
reads: "Adopt Claude's recommendation to implement browser scenario evaluation using the existing Puppeteer dependency
rather than introducing Playwright at this stage." The review also asked for the following, each folded in below:
- evidence captured with every result;
- the driver kept behind an adapter;
- scenarios that measure completed user outcomes, not interactions;
- comparability that survives a suite revision.

**What's missing.** §4.1 names browser pages as a surface kind, and A2 and A3 put the browser in the evaluator's image,
receiving a run's steps on its input. The vocabulary reserves `visit`, `click`, `fill`, `page` and `browser`, but each is
`blocked_unverified`, `browser_unavailable` (`squadops.scenarios.steps`).
- **So nothing independent checks what a user sees,** such as capacity's "2 / 5 joined", or the list's order on the
  page.
- **Only the squad's own tests check it,** written by the qa role that the held-out suite exists to stand apart from
  (§2).

**What is proposed.**
- **Browser steps, in the suite's own vocabulary,** beside `http`, and mixed freely in one scenario: a scenario can
  create its run over HTTP, join it through the page, and check what the page shows. The table's values are
  illustrations, now public. Revision 4's steps take no value from them: they are written apart and held out.
- **Where a mixed scenario runs** (review item 7). HTTP steps run in Python in the sandbox service
  (`squadops.scenarios.steps`). The browser runs in the evaluator's Node container (`infra/evaluator/driver.mjs`),
  which takes its request on its input.
  - **Proposed:** the sandbox's runner keeps the scenario. It runs the HTTP steps, and hands each run of browser steps
    to the evaluator with the values saved so far, receiving the values the browser steps save. So each action kind
    has one implementation.
  - **The alternative:** port the HTTP vocabulary to Node, and run the whole scenario in the evaluator.

| step or check | what it does |
|---|---|
| `{"action": "visit", "path": "/runs/{run_id}"}` | loads a path under the declared UI base, with saved values threaded in as for `http` |
| `{"action": "fill", "target": {"role": "textbox", "names": ["Name", "Your name"]}, "value": "Ada"}` | types into the first control found |
| `{"action": "click", "target": {"role": "button", "names": ["Join", "Join run"]}}` | clicks it, then waits for the page to settle |
| `{"check": "text", "step": 4, "pattern": "2\\s*/\\s*5"}` | the page after that step shows text matching the pattern |
| `{"check": "count", "step": 4, "target": {"role": "listitem"}, "equals": 2}` | so many elements match |
| `{"check": "order", "step": 4, "target": {"role": "listitem"}, "patterns": ["Nov", "Dec"]}` | elements matching each pattern appear in this order |
| `{"check": "absent", "step": 4, "pattern": "error\|went wrong"}` | the page after that step shows no text matching the pattern: a failure condition the scenario names |

- **Elements are found the way a user finds them:** by role, accessible name and visible text.
  - A step names its candidate names, as a scenario names its fields' candidates (§10i), and the first one found is
    used, case-insensitively.
  - **Never by the delivery's test ids.** §4.1 rules a Project's manifest never a scenario's source, and a test id is
    the squad's own naming. A step that finds controls by accessible name also reads what axe measures, so an
    unlabelled control is visible to both.
- **Outcomes, not interactions.** A page scenario completes a user's job and checks what it left behind. For example:
  create a run, join it from its page, and then, on a fresh load of the page or over HTTP, read the joined count back.
  - A scenario whose checks only say that a page rendered, or that a control could be clicked, isn't one. That is
    route rendering's job (SIP-0109 §8.3).
  - **Each scenario states:**
    - its preconditions, as its own setup steps, held out with the rest, so every run starts from the same known
      state;
    - its user actions;
    - the outcomes it expects;
    - the failure conditions it rules out (`absent`);
    - the evidence it keeps (below).
  - **Where its criteria come from:** the campaign's pinned suite is its outcome contract (§10a). It is written and
    approved outside the squad before the campaign starts (§4.1), never after an implementation by the role that built
    it.
- **When a step can't act:**
  - a control none of the step's names finds is `blocked_unverified`, `surface_absent`, never failed. It is the
    page's version of an endpoint the delivery doesn't declare;
  - a control that is found, whose action leaves the page without what the check reads, **fails** the scenario at that
    check;
  - every wait is bounded. A wait that runs out fails at its step, naming what it waited for.
- **Each scenario gets a fresh browser context,** with no cookies or storage carried from the one before, on the
  instance the scenarios share as today. Each sets up its own data in its own steps (§4.1). §10j's seed is not used.
- **The driver** is Puppeteer, which the evaluator's image already pins (`puppeteer-core`) for Lighthouse and axe,
  with the image's Chromium. It sits behind a small driver interface inside the evaluator: load a path, find by role
  and name, fill, click, read text, capture evidence. So a change of driver changes one module and the image's tag,
  and nothing in the vocabulary or the runner.
  - **No second driver or browser bundle in an audited image.** Steps are the suite's vocabulary and the runner
    executes them, so the driver is the runner's implementation.
  - **Playwright** is reconsidered only on a measured limitation: flake that B2 reads, waits that need its
    auto-waiting, or a browser a product needs that Chromium isn't. That would be a new evaluator tag, so no two
    readings mix drivers.
- **Evidence with every result.**
  - **Every scenario:** each step's timing.
  - **A failed or blocked step:** a screenshot of the page, the accessibility tree around the target, the page's
    console errors and its failed requests.
  - **Where it's kept:** with the evaluation record, in the scenario store's own tables behind its port (§4.1), never
    in the artifact vault, where squad tasks' inputs come from.
- **Held out as the HTTP steps are, evidence included.** Steps reach the browser on its input only (A3), never on a
  mounted path, and no squad role sees them. A screenshot of a filled form shows a step's values, so the evidence is
  held out like the steps. Prediction 2's sweep covers both.
- **A suite revision with page scenarios** is drafted by the supervisor, read by an independent reviewer, and
  approved as revision 3 was (D2, #2464). It keeps revision 3's scenarios unchanged and adds the page scenarios.
- **Comparability survives the revision, per scenario.** Each scenario is content-addressed on its own (§4.1), so
  one that is unchanged between revisions keeps its version, and its results continue their series.
  - **Readings across revisions:** contribution, rates and the package compare only the scenario versions both
    readings share, and report the new ones apart, with their own series.
  - **A changed scenario is a methodology break for that scenario only,** named in the record. It is never averaged
    into the shared set.
  - **Today:** contribution refuses any two readings of different suites (`squadops.outcomes.contribution`,
    `_comparable`). That refusal becomes a comparison of the shared scenario versions, with the rest listed.
  - **Within a window, its own rule stands:** one suite, frozen (the 2.4 pre-registration §7).
- **Unchanged:**
  - the squad's own qa tests, which add no browser framework;
  - route rendering (SIP-0109 §8.3), the framework's own check that each declared route renders;
  - every rule of §4.1 on who writes scenarios and what the squad sees.

**Predictions, pre-registered for its reading:**

| # | prediction | falsified by |
|---|---|---|
| B1 | a page scenario discriminates. It fails on a tree known to lack its outcome and passes on one known to have it. It is read on the reference pair (`cyc_7a4b7a6fbf0e`, `cyc_20246018f2b8`, where the HTTP capacity scenario failed on the first and passed on the second, §10c) if its delivery shows the indicator; otherwise on a pair the review names | a page scenario that passes on a tree known to lack its outcome. One that passes both trees of every pair is withdrawn as evidence. A `blocked_unverified` reading on either tree is not discrimination: B1 is unread for that scenario, and the record says so |
| B2 | it doesn't flake. Every page scenario gives the same result on three runs of one unchanged tree | any differing result. That scenario is withdrawn as evidence, and the driver's waits are the first thing read |
| B3 | its steps stay held out. No page step's value appears anywhere prediction 2's sweep reads | any marker found |

**What the design review settles:**
1. **The locator rule:** role and candidate names only, as proposed, or a delivery's accessible labels resolved like
   §10i's concepts as well.
2. **Whether a control not found is `surface_absent`,** as proposed, or a failure. A failure would count a different
   label as a broken app. `surface_absent` lets a page that names nothing a user can find read as unverified, and it
   repeats what §10c found for fields: "Reading an undeclared field as absent hid that job."
3. **The bound on each wait,** measured when built on both stacks' pages, and the browser's cost per evaluation.
4. **Which outcomes revision 4's page scenarios state:** at least capacity's indicator and the list's order, the two
   increments the shakeout's HTTP-only suite couldn't see on a page.
5. **The evidence's size and how long it's kept,** and who may read it: the owner's console and CLI, never a squad
   identity.
6. **The per-scenario comparison's rules:**
   - how a rate is reported when the shared set is small;
   - whether a scenario whose surfaces changed but whose steps didn't is the same scenario. Its content hash says
     it isn't.
7. **Where a mixed scenario runs:** the sandbox's runner handing browser runs to the evaluator, as proposed, or the
   whole vocabulary in Node (above).

### 10l. A repository-backed Project's Campaign: its baseline reading is an evaluation of the calibration record's commit (2026-10-21, §4.1, §4.2, §4.4; SIP-0112 H.4, SIP-0109 §24bv; #2619; designed, not built: placed in 2.5)

**What changes.** On a repository-backed Project, SIP-0109 §24bv makes a Campaign's calibration a record, not a cycle,
and there's no calibration tree to evaluate. This SIP's unit is "a campaign's calibration and its increments", and
"the calibration's reading is the campaign's baseline" (§4.2). So on such a Project:

- **The baseline reading is an evaluation of the record's commit:**
  - the product started from its start declaration (contract 7) in a disposable copy of that commit (X-3);
  - the Campaign's pinned suite run against it;
  - the quality measures taken on it.

  It runs once, when the record is written, and is stored as an evaluation record that names the calibration record
  in place of a cycle: `calibration_record_id`, an additive field (contract 5's reference, nullable as `campaign_id`
  is).
- **No start declaration, or a start that fails:** every scenario and every quality measure reads `blocked_unverified`
  (§4.1). The Campaign's deltas then say "no baseline reading", never a delta of zero. This is the gap H.4 classes as
  disclosed: it blocks this reading and never the Campaign.
- **Each increment is evaluated at its cycle's end, as today.** Its previous accepted tree is the campaign branch head
  it was built on (§24bv point 2). The record names trees by tree identity, and joins them to commits through contract
  4, never by a commit stored in the record (§4.1's rule).
- **Lint stays as §4.2 states it:**
  - off the scaffold stacks it's *not measured* (`not_a_scaffold_stack`), and the product's own linter is never read
    in its place;
  - a greenfield product that follows a scaffold blueprint is measured by that blueprint's rule set.
- **Contribution (§4.4) reads the same,** with the record's evaluation standing where the calibration's did.

**Unchanged:** a sample application's evaluation, the held-out boundary (IR-4), and phase 1's reporting-only rule.

**Who ruled.** The owner ruled the direction and the 2.5 placement on 2026-10-21. The supervisor wrote this, as SIP-0112
H.4's boundary assigns it, for the MacBook lane's G4.

### 10m. W292 in the 2.4 window's lint readings: an emission defect, not the squad's code (2026-10-21, §4.2, §10f; #2607, #2618; a disclosure, the supervisor's)

**What was read.** #1937's ruff set selects all of `W` (`capabilities/delivered_lint.py:37`), so this SIP's lint
measure counts W292, "no newline at end of file". Until #2618, every file the squad emitted lost its final newline
(#2607), so a Python file the squad wrote carried a W292, where a file SquadOps seeded (the skeleton, a frozen bundle) didn't. In the window's stored evaluations (`scenario_evaluations.lint`,
read-only, 2026-10-21):

| campaign | lint, calibration → last accepted (the readout's) | of which W292 |
|---|---|---|
| 1 (`cmp_83d63c2ebb50`, FastAPI) | 19 → 67 | 2 → 8 |
| 3 (`cmp_e717aefe1143`, FastAPI) | 23 → 78 | 2 → 8 |
| 2 and 4 (Next.js) | — | 0 in every evaluation: no Python file was linted |

**What it means:**
- **The readout stands as a measurement** (`docs/plans/2-4-0-window-close.md`, "Lint grew with every increment").
  Of the FastAPI campaigns' growth, W292 is 6 of 48 in campaign 1 and 6 of 55 in campaign 3. That share is the
  emission defect, and the readout's line now says so.
- **Within a campaign,** on one deploy, the deltas compare like with like.
- **Across #2618's deploy,** a FastAPI tree's lint drops by its emitted-file count. A W292 delta that spans that deploy
  isn't comparable, and the next window's pre-registration names it.

### 10n. §10j's design review: the rulings it settles, before any of it is built (2026-10-21, §10j; #2562; the supervisor's, by the owner's assignment)

**How it was reviewed.** A fresh reviewer that saw none of the drafting read §10j against the code (2026-10-21). The
supervisor checked the claims the rulings rest on at the cited lines:
- the held-out guard (`tests/unit/architecture/test_held_out_scenarios_stay_out_of_the_squads_reach.py`) forbids
  `capabilities` from importing `squadops.scenarios`;
- the package reads a cycle's **latest** evaluation record for the pinned suite (`outcomes/campaign_package.py:50`);
- `increment_tree.route_param` fills `:x` and `{x}` only;
- the quality deltas key a page by its path (`outcomes/quality_deltas.py:108`).

The owner's approved answers (§10j) stand. Where the review found one couldn't be built as written, the ruling below
says how it is built instead.

**The rulings:**
1. **Re-measures are their own records, never evaluation records.**
   - Written into `scenario_evaluations`, a re-measure would become a cycle's latest record and replace the window's
     real one (its scenario results, its contribution) whenever a package was rebuilt.
   - So: a `quality_remeasures` table, naming the `evaluation_id` it re-measures, its campaign, cycle, evaluated and
     previous tree identities, a provenance label (`2.4 window, seeded`) and the reading.
   - Its own delta reader compares re-measure with re-measure, seeded with seeded. `remeasure_quality.py` writes it,
     with its own pool, and nothing else does.
2. **The seed mapping is a hybrid, and it lives in `campaigns`.** Route rendering's rules give:
   - endpoint resolution against the delivery's manifest;
   - the id read from each create's own response.

   The release screenshots' seed gives its records, field aliases and member action (`_body`, `_pick`, `_norm`), which
   move out of `scripts/dev/capture_delivered_app.py`. The pure planner is its own module in `campaigns`
   (`campaigns.seed_plan`, beside `increment_tree.route_seeds`, whose rules it reuses), never in `squadops.scenarios`,
   which `capabilities` may not import. The capture script imports it.
3. **The seed names what each parameterised route is measured with.**
   - Each seed record carries a label.
   - The seed file maps each parameterised route to the labelled records whose ids fill it. For `group_run`,
     `/runs/:id` is filled by `partial` and by `at_capacity`.
   - The route is measured once per named record, so a capacity indicator's full state is read, which S2's own example
     needs. "The first record" isn't the rule.
   - The code never reads "capacity": the seed's records name their members explicitly.
4. **A page is keyed by its declared route and record label,** and the filled URL is stored beside it. A filled id
   differs on every instance, so a key on the URL would compare nothing.
5. **The measure's version** is the evaluator's tag, the seed's sha256 and the mapping's version (a constant, moved
   whenever the planner's rules change). Deltas compare one version with itself.
6. **The seed's location is declared, not derived.** Projects declare nothing of the kind, and a field on the
   registry would be SIP-0112's. So `config/quality_seeds.yaml`, Outcome Evaluation's own, maps a Project to its seed
   file. A sample application without an entry is *not measured*, `no_seed`. A repository-backed Project is *not
   applicable* (§10j).
7. **A seed request that fails voids its record only.**
   - That record's pages read `seed_failed`, keeping the request and the status.
   - The other records are still seeded and measured.
   - The reading is *not measured* only when no record could be seeded.
   - A field the seed can't place (an unaliased name) is a note on the reading, never silently dropped.
8. **The second instance:**
   - It starts from the copy as setup left it, snapshotted before the first instance starts, so an app that persists
     to disk never carries the scenarios' writes into the seeded reading.
   - It runs after the first instance is torn down, one at a time, within the containers' memory bounds.
   - A failure there becomes the seeded reading's *not measured* and never touches the scenarios' record.
   - Seed requests go to the app's own address and path, as the manifest writes them, never through the scenarios'
     `api_path` prefix.
   - Each phase's duration is recorded, so the two-minute bar is read from the record.
   - The redaction that covers the scenarios' evidence covers the seeded reading's detail too.
9. **A correction to §10j:** `[id]` isn't one of the forms filled. `route_param` reads `:x` and `{x}`, and the Next.js
   manifests write `{x}` (#1973). A route written another way, with a wildcard, or with two parameters, reads
   `no_seed_value`.

**The build order:**
1. the planner, tested on the canonical and Next.js manifests, with the capture script on it;
2. the reading's model, the new reasons, the delta selector, migration 1950 and the stores;
3. the port and the wire, with `evaluate.py` building the plan;
4. the second instance in the runner, with a wiring test entering at `evaluate_cycle`, and its cost measured on the
   Spark;
5. the re-measure table, its writer and its delta reader;
6. then the window's re-measures, read against S1 and S2.

**Who ruled.** The supervisor, by the owner's assignment of 2026-10-20 ("Approve your recommendations"). D4 and every
quality gate stay the owner's.

### 10o. The seeded reading's series, read against S1 and S2 (2026-10-21, §10j, §10n step 6; #2562, #2637; the supervisor's reading, under the owner's grant of 2026-10-19)

**The series.** On `dep_6de08ad8277b` (`590713ff`, which carries #2632 to #2635), `remeasure_quality.py --record
"2.4 window, seeded"` re-measured every tree the window evaluated: 20 trees (four calibrations and 16 increments and
repairs), three rounds each, from 2026-10-22T00:17Z to 01:44Z. No campaign was re-run.
- 60 `quality_remeasures` rows. Every seeded reading is `measured`, on one measure version (the evaluator's tag
  `lighthouse13.5-axe4.14-ruff0.16-eslint10.12-2` and seed version `seed:a297ead2e282:plan-v1`).
- 180 of 180 seed records were seeded, no page was unfilled, and 240 of 240 seeded pages were measured with no error.
- Three calibrations have no capacity field, and each noted `capacity dropped, not a field of RunCreate` on every
  record, as §10n ruling 7 says a field the seed can't place is noted.
- **The cost (§10j item 1):** the seeded instance took 33.3 to 34.1 s per evaluation (start, seed and measure), inside
  the two-minute bar.

**S1: holds.** On every tree, axe, accessibility and best practices spread 0 across the three rounds. Performance
spread at most 0.04 (two trees), inside the 0.05 bound.

**S2: falsified.** Each pair is the increment's round 1 against round 1 of the tree it was built on, seeded with seeded:

| increment | built on | page it changed | seeded measures that moved there |
|---|---|---|---|
| capacity, campaign 1, `cyc_f9930df7c925` | `cyc_4145fa7e4b4a` | `/runs/{id}#partial`, `#at_capacity` | none |
| capacity, campaign 2, `cyc_e5370cec344f` | `cyc_23232c9e72da` | `/runs/{id}#partial`, `#at_capacity` | none |
| capacity, campaign 3, `cyc_840e72247f38` | `cyc_413e75801797` | `/runs/{id}#partial`, `#at_capacity` | none |
| sorting, campaign 1, `cyc_b7432a9633a5` | `cyc_f9930df7c925` | `/` | none |
| sorting, campaign 2, `cyc_679608d64edc` | `cyc_e5370cec344f` | `/` | none |
| sorting, campaign 3, `cyc_f952d2473c22` (the repair) | `cyc_840e72247f38` | `/` | none |

One measure moved in any pair, on any page: performance on campaign 2's capacity increment's `/`, 0.91 to 0.92, which
is a page the increment didn't change and a move inside S1's noise. Campaign 4's capacity-display increment
(`cyc_9915bf056615`, not one of the six) moved nothing on its detail pages either.

**It isn't a hollow reading.** Two further re-measures, unrecorded (no row was written), were watched while their
seeded instance ran: `cyc_840e72247f38` (FastAPI) and `cyc_e5370cec344f` (Next.js). The supervisor's diagnostic, not
committed, ran in the evaluator's image on the sandbox's app network. It loaded each page, read its text and requests,
and on the Next.js tree read axe's violations by rule and node and Lighthouse's failing weighted audits.
- Both instances render the seeded records. The detail page of the run at capacity shows its full count and its three
  participants, and the list shows all three runs, each fetched from the app's own API.
- The calibration's at-capacity page shows no capacity, because its app has none, while the capacity increment's shows
  the count. So the pages differ between the pair, and the scores don't.

**The mechanism: the measures are coarser than the change.**
1. **axe is counted by rule, not by element** (`infra/evaluator/driver.mjs:45`). On the Next.js tree, `region` holds
   on 6 elements of the detail page and 2 of the list page, and each reads as one moderate violation. Content an
   increment adds outside a landmark adds nothing to the count.
2. **Lighthouse is read as its category scores** (`driver.mjs:58`), whose audits pass or fail. The one failing
   accessibility audit there is `landmark-one-main` (no `<main>`), which comes from each app's shell. Every tree on
   both stacks has it, no increment touched it, and a page that already fails it fails it the same way with more
   content.
3. **Best practices is pinned at 0.78 by the sandbox, not the app.** On the Next.js tree's pages read, the only failing
   weighted audits are `is-on-https` and `redirects-http`: the instance is served over plain HTTP. It's constant, so no
   delta sees it, but the absolute figure reads as the app's.

So "every increment's quality delta reads zero" is now a true reading of these measures, on pages that carry the
increments' content. The pages are no longer empty. The measures would still see an increment that breaks an audit, an
unlabelled field or an image with no alt, and none of the 20 trees did.

**What follows:**
1. **S2's pre-registered consequence applies as written.** On this evidence, Lighthouse's category scores and axe's
   rule counts, as the evaluator reads them, don't track this app's increments even seeded, and §4.2's weight rule
   applies to them: they carry no weight in phase 2. The quality gates and D4 stay the owner's.
2. **A finer reading is proposed, and placed in 2.5 (#2637), with its design review before it is built:**
   - axe counted by element beside the rule;
   - each page's failing audit and rule ids recorded with the scores;
   - the HTTPS audits read as the environment's, not the app's.

   Each is a new measure version (§10n ruling 5), so no delta compares it with this series. It carries weight only
   after its own S1 and S2 series. A second re-measure of these 20 trees is enough for that.
3. **§10j item 3, whether the seeded reading replaces §10f's, stays open:**
   - On the pages both read, the two agree. Accessibility, best practices and axe are equal on 117 of 120 shared page
     readings. The three that differ are one tree's, campaign 1's seed increment (`cyc_fbed0358af8e`): its seeded
     list reads accessibility 0.97 to §10f's 0.96 in all three rounds. That's the one place seeded content changed a
     score.
   - #2637 changes the measure, so the replacement is decided on #2637's series. Until then both are read, as §10j
     proposed.
4. **§10j is shipped:** §10n's six steps are built, deployed and read. The ledger's row is turned, and #2562 closes
   with this amendment.

**Who ruled.** The supervisor read the pre-registered predictions and placed #2637, under the owner's grant of
2026-10-19. D4 and every quality gate stay the owner's.

### 10p. §10k's design review: the rulings it settles, before any of it is built (2026-10-21, §10k; #2564; the supervisor's, by the owner's assignment of 2026-10-20 and delegation of 2026-10-21)

**How it was reviewed.** A fresh reviewer that saw none of the drafting read §10k against `main` at `5a03c528` (early
on 2026-10-22, UTC). It read code only and opened nothing held out. The supervisor checked the claims the rulings rest
on, at the cited lines:
- `run_scenario` runs every step, then every check (`scenarios/steps.py:177-218`). A check reads `responses[step - 1]`
  (`:117-119`), and only an HTTP step appends to that list.
- The evaluator's tag is the version of the quality and lint readings (`adapters/sandbox/scenario_runner.py:267`,
  `:500`; the tag guard hashes the image's sources, `tests/unit/sandbox/test_evaluator_image.py:17-43`). A delta or a
  spread across two tags is refused (`outcomes/quality_deltas.py:116-117`, `outcomes/quality_spread.py:77-78`).
- The image's Chromium is installed unversioned (`infra/evaluator/Dockerfile:14`).
- The sweep's markers come from a step's `json`, `headers` and path query, and a check's `equals`, `in`, `contains`
  and `where` only (`scripts/dev/heldout_sweep.py:121-142`).
- `ScenarioOutcome` has no detail or evidence field (`scenarios/evaluation.py:56-69`), and `evaluate._outcome` drops
  the run's detail (`scenarios/evaluate.py:257-265`). No route reads an evaluation record.
- `surface_absent` on both trees takes no part in contribution (`outcomes/contribution.py:60-64`, `:83-86`), and
  outcomes are matched by `scenario_id` alone (`:100`).
- Only `http_endpoint` surfaces are checked against the delivery (`scenarios/evaluate.py:309-319`).
- The wire reads `ScenarioRun(**r)` (`scenarios/runner.py:273`), which refuses an unknown key.
- A sandbox request that raises `ValueError` answers 400 with the exception's text (`sandbox/api.py:209-210`).
- The reference detail page has two name inputs, the join form's and the leave form's
  (`examples/03_group_run/interface_manifest.yaml:96-97`).
- The package reads only its pinned suite's records (`outcomes/campaign_package.py:44-48`).

The owner's approved answers (§10k) stand. Where the review found one couldn't be built as written, the ruling below
says how it is built instead.

**Four corrections to §10k:**
1. **Revision numbering.** Revision 4 was spent on 2026-10-21 on prediction 2's remedy: three scenarios' values,
   approved as `cb2ac464…`. The page scenarios are **revision 5**. It keeps revision 4's 25 scenarios unchanged and
   appends the page scenarios after them.
2. **Its approval is the supervisor's.** The owner, 2026-10-21 at 22:13 ET, verbatim: "I delegate the page-scenario
   suite approval to you". That covers revision 5 only.
3. **"Prediction 2's sweep covers both" doesn't hold today:** no browser value is a marker. Ruling 9 extends the sweep.
4. **Evidence has no home yet:** no table, port method, route or CLI command. Ruling 8 builds it.

**The rulings:**
1. **A mixed scenario runs in the sandbox's runner** (item 7).
   - `run_scenario(scenario, send, browse=None)` stays pure in `squadops.scenarios.steps`. It splits the steps into
     segments, each a maximal run of browser steps, and hands each to `browse`. With no `browse` (no app network or
     no evaluator image), a browser step reads `browser_unavailable`, as today.
   - **Each segment is one run of the evaluator's container,** `docker run --rm -i`, with its request on its input.
     Each launches its own Chromium, so each segment starts in a fresh browser context.
   - **Each segment begins with `visit`.** A user's flow stays within one segment, and a fresh load is a second
     `visit` inside it.
   - **Values flow one way in this build, from HTTP to the browser.** Python renders each segment with `_render`
     before sending it, so substitution keeps one implementation. A value substituted into a pattern is escaped
     (`re.escape`).
   - §10k's "receiving the values the browser steps save" is **dropped**. A record created on the page is read back
     over HTTP with a `where` check (§10h).
   - **The evaluator's output never reaches a stored detail.** That rule differs from `_quality`'s failures
     (`scenario_runner.py:490-494`), because a segment's output holds held-out values.
   - **The request and answer:**
     - `{"browse": {"base_url", "first_step", "steps", "checks", "deadline_s"}}` goes in;
     - `{"browse": {"browser", "steps", "checks", "evidence", "timings"}}` comes out;
     - each step's outcome is `done`, `not_found`, `action_failed`, `timeout` or `page_broken`.
2. **A check reads the page after its own step.**
   - A browser check travels with the segment that holds its step, and the evaluator reads it right after that step.
   - An HTTP check reads a per-step results list keyed by step number, not the responses' list index.
   - Checks are still reported in check order after every step has run, so a step's failure still ends the scenario
     first.
   - At draft time a browser check must name a browser step, and an HTTP check an HTTP step.
   - A revision-4-shaped scenario gives a byte-identical `ScenarioRun`, held by a test.
3. **The locator rule: role and candidate names only** (item 1).
   - **The match is exact,** after case-folding and collapsing whitespace. Candidates are tried in order. The first
     candidate with any match wins, and its first match in document order is used.
   - **The record keeps** which candidate matched and how many elements did.
   - **The driver resolves names itself,** querying by role and filtering the computed names, so the rule doesn't
     depend on a library selector's matching.
   - **Two qualifiers:**
     - `near` names another target, and the control must be in the same form as it, or else under their nearest
       common ancestor. The detail page's two name inputs need it.
     - `text` is a substring the element's text must contain, for a link named by its content.
   - **No resolution against the delivery's labels.** The manifest declares none: a route carries a path, a view, a
     purpose and test ids, and §4.1 rules test ids out.
   - **Revision 5's candidate names** are drafted from an inventory of the names on the window's delivered trees,
     taken by the supervisor and kept outside every repository with the suite.
4. **A control not found is `blocked_unverified`, `control_absent`** (item 2): the page's counterpart of
   `surface_absent`, with a reason of its own. Five limits:
   - **An action's target only.** A check never reads absent. A new `control` check reads whether a target is
     `unavailable` (absent, hidden or disabled) or `enabled`. So a delivery that hides Join at capacity has that
     outcome checked, not read as an absence.
   - **A broken page fails.** An uncaught page exception, an empty accessibility tree, or a non-2xx answer on a
     declared route fails the scenario at that step.
   - **Page surfaces are checked against the delivery before anything runs,** as endpoints are
     (`evaluate.py:309-319`). A route's parameters are normalised by `campaigns.increment_tree.route_param`, and a
     route the manifest doesn't declare is `surface_absent`, as an undeclared endpoint is.
   - **So the kind of absence is in the reason:**
     - `surface_absent` is a declared endpoint or page the delivery doesn't have, which the scenario's surfaces say;
     - `control_absent` is a control none of a step's names found.
     - In contribution, `control_absent` reads `unverified`, even on both trees: it isn't `surface_absent`, so
       `_absent` doesn't take it out of the reading. Otherwise a page scenario whose names match no delivery would
       vanish from every reading.
     - An endpoint or a page absent on both trees keeps today's rule.
   - **The not-found rate** (k of n page scenarios reading `control_absent`) is in the package and the digest. The
     evidence lists the names found for that role.
5. **The waits** (item 3).
   - **Navigation:** `networkidle0`, at most 30 s, as `_quality` uses.
   - **Locating a control:** at most 10 s, then it's not found. Before acting, the driver waits for the control to be
     visible, enabled and stable, so a click before hydration isn't lost.
   - **Checks:** `text`, `count`, `order` and `control` poll until they hold, for at most 10 s, then they fail.
     `absent` is read once, after the settle.
   - **The settle after an action** is the network idle for 500 ms, within 5 s. It's best effort: one that runs out
     is recorded, never a failure, so an app that polls isn't read as broken.
   - **The bounds are final once measured:** max(5 s, three times the longest wait observed in B2's runs), recorded
     with the tag that carries them.
   - **The time limits nest:** each wait, then the driver's own deadline (so it always answers with the step it
     reached), then the container's timeout (the deadline plus a margin, killed by name), then the evaluation call's
     1800 s.
   - **The browser's setting is pinned:** `TZ=UTC`, `--lang=en-US`, and a 1280×800 viewport, Lighthouse's desktop
     setting. `browser.version()` is on every result. Retries stay 0.
   - **The cost** per evaluation is measured when built, with each phase's duration recorded (as §10n ruling 8 does
     for the seeded instance), and the record names it before a series runs.
6. **The evaluator's tag stays the version of every measure the image runs,** so the build's driver change ends the
   quality and lint series at that deploy.
   - **The break is named** in the record and in the next window's pre-registration, as §10m names W292.
   - **Why not version each measure separately:**
     - the break can't mislead, because deltas and spreads refuse two tags;
     - Lighthouse's and axe's series carry no phase-2 weight (§10o), and #2637 breaks them in 2.5 anyway;
     - lint's deltas compare trees inside one campaign, which runs on one deploy (G7), so nothing reads lint across
       the break.
   - **The unpinned Chromium:**
     - a page scenario's outcome records the browser version beside the tag, and a different version is a
       methodology break;
     - the same gap in the quality readings goes to #2637.
7. **The outcome records its runner.**
   - `ScenarioOutcome` gains the runner's version (the tag and the browser's, or none for HTTP only) and each step's
     timing. Both are additive to the record this SIP produces.
   - The wire stays strict. The runtime API and the sandbox service are deployed together on that PR, so a mismatch
     fails loudly rather than dropping fields.
   - The review found no change to contract 5's reference (`OutcomeEvaluationRef`), contract 7 or the runner port's
     signature. A PR that changes one takes G4.
8. **Evidence** (item 5).
   - **Every step:** its timing, on the outcome.
   - **A failed or blocked step:**
     - a viewport screenshot;
     - the target role's nodes and their names (at most 200 nodes or 64 KB);
     - uncaught exceptions and console errors (at most 50, each at most 500 characters);
     - failed requests (at most 50).
   - **Caps:** 512 KB a scenario and 4 MB an evaluation.
   - **Where it's kept:** a new held-out table, `scenario_evidence`, behind the scenario store's port, with Postgres
     and memory adapters. Never the artifact vault. Each item's sha256 and size stay on the record.
   - **Who reads it:** only a route under `scenarios:approve`, and `squadops scenarios evidence <evaluation> --out
     <dir>`. The CLI refuses a directory inside any Git working tree (`cli/commands/scenarios.py:45-57`'s rule), so
     evidence can't reach a checkout's `var/` and from there the public Release's records.
   - **Secrets:** text evidence passes `_redacted`. An evaluation that resolved any evaluation secret keeps no
     screenshot, since a secret is never written to a record.
   - **How long it's kept:** for the line. The cut's housekeeping (step 8) purges it and records the count.
   - It never reaches phase 2's proposer. A console view comes later.
9. **Held out, evidence included** (B3).
   - **The sweep's markers** gain fill values, target names, `text` qualifiers, and the literal runs inside patterns.
   - **`scenario_evidence` joins the held-out tables:** in the sweep, in the held-out guard
     (`test_held_out_scenarios_stay_out_of_the_squads_reach.py`) with its migration check, and in the package's guard.
   - **A screenshot is pixels,** which no text sweep reads, so its B3 is structural: where it's stored and who can
     read it.
   - **A malformed browser step is refused at draft and approval,** never at run time, where the error's text would
     be an HTTP answer. Nothing validates on read, so a new rule can't make an approved revision unreadable.
10. **`page` and `browser` read `no_runner`** once a browser runs. `_BROWSER_ACTIONS` keeps `visit`, `fill` and
    `click` (`steps.py:32`).
11. **Comparison across revisions** (item 6).
    - `_comparable` stays strict for contribution, since a campaign reads one suite.
    - The reader that compares the versions two suites share is built when the first cross-suite reading needs it.
      None of B1 to B3 does. It keys outcomes by id and version.
    - **How it reports:**
      - a small shared set as "k of n", never as a bare percentage;
      - new scenarios apart, with their own counts;
      - a withdrawn scenario listed, never counted;
      - no pooling across stacks.
    - **A scenario whose surfaces changed but whose steps didn't is a different scenario,** as its content hash
      says. Its surfaces decide its applicability.
    - **The shared instance:**
      - revision 5 appends, so revision 4's scenarios run in their old order and see the state they saw;
      - every page check is scoped to the scenario's own records;
      - revision 5's approval confirms that revision 4's checks read only their own records.
12. **Revision 5's outcomes** (item 4): at least
    - capacity's indicator: k of N, in either written form;
    - capacity on the page: Join `unavailable` at capacity, or a join from the page at capacity that leaves the count
      unchanged when read back over HTTP;
    - the list's order on the page: runs created out of date order, with the order read on the scenario's own
      titles;
    - joining from the page: read back over HTTP and on a fresh `visit`.

    Its values are written apart and held out.
13. **B1 and B2's readings.**
    - **B1's pairs:**
      - capacity: `cyc_413e75801797` → `cyc_840e72247f38` (FastAPI) and `cyc_23232c9e72da` → `cyc_e5370cec344f`
        (Next.js);
      - sorting: `cyc_f9930df7c925` → `cyc_b7432a9633a5` and `cyc_e5370cec344f` → `cyc_679608d64edc`;
      - §10c's reference pair, if its delivery shows the indicator.
    - **What each tree has or lacks** is settled by a diagnostic pre-registered before B1 is read. §10o already found
      three calibrations with no capacity field, both capacity pairs' bases among them.
    - **Joining from the page has no tree that lacks it,** so it's read on a fault-injected tree: a calibration with
      its join submit removed, built by the supervisor, its identity recorded, and named as a diagnostic (#1251's
      rule).
    - **B1's falsifier is widened:** a scenario that fails on the tree known to have its outcome is withdrawn too.
    - **B2's "same result"** is an equal result, blocked reason and first failing step, read per stack.
    - **The reading tool:** a script evaluates named cycles against a named suite N times, writing records with no
      campaign. It's safe because the package reads only its pinned suite's records.
14. **Revision 5's review** is done as revision 3's was (the window's pre-registration, item 1). An agent that saw none
    of the drafting reads the suite file and does nothing else. It writes only its review, outside every repository.
    No agent that writes code or repository text opens the suite. The supervisor approves it under the delegation,
    and the window log records that the drafter and the approver are the same actor.

**The build order, each a PR:**
1. the vocabulary, as pure code (rulings 1, 2, 3's qualifiers and 10, and the draft-time refusals);
2. the evaluator's browser driver behind its small interface, with the `browse` request, its pins, bounds and evidence,
   and the new tag (ruling 6). It's read live on both stacks with an invented, public scenario;
3. the runner's segments, the page-surface check, and the outcome's runner version and timings, deployed together, with
   a wiring test entering at `evaluate_cycle`. The bounds and the cost are measured on the Spark;
4. evidence: the migration, the port and adapters, the redaction, the route and CLI, the guards, the sweep and the
   purge;
5. the readers: the not-found rate, and contribution's rule for a control not found;
6. the reading tool, the ground-truth diagnostic and the fault-injected tree;
7. revision 5, drafted, reviewed and approved outside the repository;
8. B1 to B3 read, recorded as an amendment.

**Not verified by the review, read when built:**
- the browser library's own name matching, which ruling 3 doesn't rely on;
- whether Vite's preview answers 200 on a route the app doesn't declare. §10o's diagnostic saw it answer 200 on
  declared client routes;
- whether Chromium's debugging port binds loopback only;
- a screenshot's size and a launch's cost.

**Who ruled.** The supervisor, by the owner's assignment of 2026-10-20 ("Approve your recommendations") and
delegation of 2026-10-21. D4 and every quality gate stay the owner's.

### 10q. §10p as built, steps 1 to 6: where the build narrowed or corrected a ruling (2026-10-22, §10p; #2564; the supervisor's, by the owner's assignment of 2026-10-20)

**Why this section.** Each step below departs from a §10p ruling as written, for a reason the build found. Step 3's
narrowing (item 1) merged in #2651 without this section. Its PR named it, and it is recorded here.

1. **Ruling 4's page-surface check reads only a scenario that drives a browser** (step 3, #2651).
   - An HTTP-only scenario's page surfaces stay declarative, as they were.
   - Ruling 4 named every page surface. Checking an HTTP-only scenario's would newly read `surface_absent` on a
     delivery that names its pages otherwise, which would move revision 4's readings with no change to a scenario.
2. **The browser's own text is the evidence's, never a reading's** (step 3, #2651; ruling 1).
   - Step 2's driver put a failing check's exception text in its reading, and a JavaScript regex error quotes its
     pattern, which is held out. A failed step's detail carried the browser's error text the same way.
   - Now a check that can't be read says only that. A step's detail is its kind (`Error`, `TimeoutError`), and the
     text goes to the evidence (`driver: …`). `run_scenario` never copies a browser step's detail into the run's.
   - The evaluator's tag moved to `…-4`. Nothing was ever measured on `-3`, so no series breaks twice.
3. **A pattern is refused at draft when the browser would read it otherwise** (step 1, #2646; ruling 9).
   - Patterns are drafted and checked as Python's and run as JavaScript's.
   - `\A` and `\Z` compile in Python and read as the letters A and Z in JavaScript, so a check would silently match
     something else. They are refused, as are named groups, comments and a leading flag group.
4. **The draft's HTTP-check rule is the mixing rule alone** (step 1, #2646; ruling 2).
   - An HTTP check may not read a browser step.
   - An HTTP check that names no step it can read stays as it was: blocked when it runs, never refused at draft. So no
     approved revision's scenario is refused by a rule added after it.
5. **A target's candidate names are not the sweep's markers** (step 4b; ruling 9 named them).
   - Ruling 3 drafts them from an inventory of the deliveries' own labels, so every delivery holds one by
     construction. As markers, they would make B3 read a leak on every tree.
   - The markers are what a scenario supplies: what a step types (`value`), the text a step or a check finds its
     control by (`text`, its `near`'s included), and the literal runs inside its patterns.
   - The evidence table is excluded from the sweep's dump as the suite's own store is (`dump_command`).
6. **The purge ships in its own step** (4c): the cut's housekeeping record gains its count, and the release guard
   reads it. Steps 4a and 4b keep, read and guard the evidence.
7. **The reading tool's records are safe because a campaign reads only its own, not because of the suite** (step 6;
   ruling 13).
   - Ruling 13 held a record with no campaign safe because a package reads only its pinned suite's records. That
     holds only for a suite the cycle's campaign didn't pin. The package chose a cycle's latest record by suite
     alone, so a reading of the campaign's own suite would have replaced the campaign's record. A cycle end would
     also have taken such a reading for the cycle's evaluation, and never run its own.
   - Nothing was read wrongly. On the Spark on 2026-10-22, the 15 campaigns that pinned a suite (2026-10-19 to
     10-21) all pinned the same one, revision 4 was pinned by none, and no record without a campaign existed.
   - Now the package and the cycle end's once-only check read only the campaign's own records, so the tool
     (`scripts/dev/read_scenarios.py`) may read any approved suite, the campaign's own included.
   - A reading names the tree its cycle built on as the campaign's own evaluation does (`built_on_identity`, which
     both now share).
   - The fault-injected tree is read by the same path. Its edits are applied where the tree is read, a spec that
     doesn't apply is refused before anything runs, and its records name the tree they were made from.

**Who ruled.** The supervisor, by the owner's assignment of 2026-10-20 ("Approve your recommendations"). None of these
touches D4 or a quality gate.

### 10r. B1 to B3 read: the page scenarios discriminate and don't flake, and B3 is falsified as written by a value already public (2026-10-22, §10k, §10p rulings 12 to 14; #2564; the supervisor's reading, by the owner's assignment of 2026-10-20 and delegation of 2026-10-21)

**What was read.** As `docs/plans/2-4-0-page-scenarios-preregistration.md` (#2658) fixed it before any tree was read for it:
- **the deploy:** `dep_292d81431472`, from main at `3711ebdd`, with all 166 loaded checks answering, on the evaluator
  tag `…-eslint10.12-4`;
- **the suite:** revision 5, `92a26ad0…`. It is revision 4's 25 scenarios unchanged, followed by six page scenarios:
  the capacity indicator and a join at capacity, each with a `-via-participants` twin, the list's order, and joining
  from the page;
  - **drafted** by the supervisor from the ground truth's inventory of the trees' control names (ruling 3);
  - **reviewed three times** by an agent that saw none of the drafting (ruling 14): *do not approve*, then *approve
    with notes*, then *approve with notes*;
  - **approved** at 2026-10-22T06:58:02Z under the owner's delegation. The window log records that the drafter and
    the approver are the same actor;
- **the readings:** `scripts/dev/read_scenarios.py`, run 06:58Z to 07:38Z, every record written with no campaign. The
  outputs are in `var/window/2-4-0/page-scenarios/`.

**The ground truth** came first. A fresh agent read only the nine trees and the pre-registration, and the supervisor
checked its claims against the source before using it (`ground-truth.md`, beside the readings).

| outcome | has it | lacks it |
|---|---|---|
| the capacity indicator, on the run's page | the capacity pairs' and the reference pair's next trees, and the sorting trees | `cyc_413e75801797`, `cyc_23232c9e72da`, `cyc_7a4b7a6fbf0e` |
| capacity on the page | the same trees, each in the refusal form: no tree disables Join at capacity | the same three |
| the list's order | `cyc_b7432a9633a5`, `cyc_679608d64edc` (sorted by the `datetime` text, earliest first) | the other seven |
| joining from the page | all nine | none, so a fault-injected tree is made |

**B1 holds.** Each main page scenario discriminates on every pair it is read on.

| scenario | its pairs, base → next |
|---|---|
| the capacity indicator | `413e` → `840e`, `2323` → `e537`, `7a4b` → `2024`: each fails at its page check on the base and passes on the next |
| a join at capacity | the same three pairs: each fails at its read-back on the base and passes on the next |
| the list's order | `f993` → `b743`, `e537` → `6796`: each fails at its order check on the base and passes on the next |

- **Across the nine trees, no main scenario passes where its outcome is lacking, or fails where it is present:** 36
  readings, every one as the ground truth reads the tree.
- **The two `-via-participants` twins read `surface_absent` on all nine trees,** as the review predicted: no window
  delivery serves that join. B1 is unread for them, and the record says so.

**F1 holds.** The fault-injected tree, `3838e324…`, was made from `cyc_413e75801797` (`c6cc2455…`) by
`fault-join-submission.json`.
- Joining from the page fails there at its step-4 check, and passes on the tree it was made from.
- The faulted tree's 25 HTTP-only scenarios read exactly as its source's.
- The join at capacity fails there at its step-5 check, the page join below capacity. That check was added by the
  review's blocking finding, so a page join that does nothing can't pass.

**B2 holds.** `cyc_840e72247f38` and `cyc_e5370cec344f` were evaluated three times each. All 31 scenarios gave the
same result, blocked reason and first failing step in every round.

**Ruling 5's bound is 5 s.** The longest browser step B2 observed is 1.086 s, so the bound is max(5 s, 3.26 s).
- `-4` carries 10 s, which is above the bound. A longer bound only delays a not-found, so `-4`'s readings stand.
- The bound changes the driver, so it moves with the evaluator's next tag, the one #2583's pins also need. The ledger
  places them together.

**B3 is falsified as written, by a value already public.**
- **The sweep searched everything,** with nothing unsearched. It ran prediction 2's sweep with revision 5's 59
  markers, over the four window campaigns' 24 cycles.
- **It found one page marker:** a runner's name from the capacity indicator scenario. The name sits in the README text
  of a public package's metadata, `python-dotenv` 1.2.4, in the sandbox service's pip cache.
- **The cached file was written 2026-10-21 at 17:16Z,** about 14 hours before revision 5 was drafted.
- **No page marker is in any database,** the evaluator's own records included, **or in any agent's container.**

So no page value leaked. The value was public before the suite, which is the marker rule's known flaw (#2617). The
drafting checked each new value against the repository, the nine trees and every revision, but not the box's package
caches. Checking there too, or checking a value against a public corpus, is the remedy, recorded on #2617.

**Limits, recorded with the approval:**
- **A delivery that disables Join at capacity** reads failed at the at-capacity click (`browser.mjs:105-108`,
  `steps.py:378-383`). No window tree does. It is filed as #2659 and unplaced.
- **The review's notes stand:**
  - the textbox's last candidate name is generic;
  - the twins are unread on the window's trees;
  - the at-capacity click's hand-off to its HTTP read-back rests on the settle.

**What this reading doesn't cover:**
- trees outside the nine, and stacks other than these two;
- outcomes beyond ruling 12's four;
- a delivery that serves the `-via-participants` join;
- a delivery that disables Join at capacity.

**Who read it.** The supervisor, by the owner's assignment of 2026-10-20 and delegation of 2026-10-21 (revision 5's
approval only). D4 and every quality gate stay the owner's.

### 10s. D4 ruled: §4.5 is built in 2.4, and §4.7 waits until contribution separates from acceptance (2026-10-22; #2677; the owner's ruling)

**The ruling.** The owner, 2026-10-22, asked to choose between phase 2 whole in 2.4, split, or moved to the next even
release: "I prefer your recommedaiton for the best approach here". The supervisor's recommendation was the split:
- **§4.5 in 2.4.** The proposal run sees each scenario goal's result and the quality readings, with SIP-0109 §24ap's
  `prd_delta`. #2677 places it.
- **§4.7 held.** Reading a campaign's success as its outcome target met waits until a reading shows contribution
  separating from acceptance. The quality gates (§4.2, §6) wait with it.

**The window's record against D4's four conditions** (the 2.4 plan §1.4; the record is
`docs/plans/2-4-0-window-close.md` §2):

| D4's condition | the record | how the split reads it |
|---|---|---|
| the scenarios discriminate | P1 **holds**, on the window's pairs; revision 5's page scenarios discriminate too (B1, §10r) | met |
| holding out holds | P2 **falsified as written**: one held-out value exposed in the agent images, and nine already public before the suite | met since. Revision 4 retired the values the sweep found exposed, and they're gone from the source that leaked them. Revision 5's own sweep (B3, §10r) found no leak, only one value already public |
| contribution is not the acceptance count by another name | P3 **falsified as written**: all six counted increments read `contributed` | §4.5 doesn't rest on it: the proposer aims at failing goals, and the ledger reads whether they moved. §4.7 does, so it waits |
| each measure phase 2 would gate is stable | P4 **holds** (spread 0 within a session, at most 0.03 between sessions) | met, and read again when §4.7 and its gates come |

**Why P3 holds §4.7 back and not §4.5.** §4.7 makes the outcome target a campaign's success reading (SIP-0109 §10 row 3).
On the window's six increments contribution moved in lockstep with acceptance, so that reading would have added nothing.
That's an absence of separation on six good increments, not proof that contribution is redundant, so §4.7 waits for a
reading that can separate them. #2637's finer reading, placed in 2.5, is one instrument. §4.5 needs only discriminating
scenarios and a clean holdout, and its prediction is read in the ledger whatever contribution does.

**What else it changes.** Phase 2 changes what the proposer is shown, a squad behaviour. The 2.4 plan's rule that a
release doesn't change two squad behaviours at once applies: #1966's risk-first QA instructions, read as an A/B on
2026-10-22, are adopted no earlier than the release after §4.5's, unless the owner rules otherwise.

### 10t. §4.5's design review: the rulings it settles, before any of it is built (2026-10-22; #2677; the supervisor's, under the owner's grant of 2026-10-19 and D4's ruling of 2026-10-22)

§10s placed §4.5 in 2.4. A read of the code found where its evidence would have to travel, and that the path reaches
further than §4.5 allows. These rulings settle the design before the first PR, as §10p did for the browser runner.

**What the read found:**
- **Every task envelope carries the cycle's whole resolved config.** `cycles/task_plan.py` builds each task's inputs with
  `"resolved_config": resolved_config`, and the correction runner's analysis and decision envelopes carry
  `cycle.resolved_config()`. The authoring envelopes store those inputs. So a key in a cycle's `campaign_proposal` block
  reaches every role of that cycle, and `bound_launch` (`campaigns/launch_requests.py`) copies the block into retries and
  repairs.
- **The squad's packages can't read the held-out store.** `capabilities`, `execution`, `agents` and `prompts` may not
  import `squadops.scenarios` (`test_held_out_scenarios_stay_out_of_the_squads_reach.py`). So the runtime has to hand the
  evidence to the task.
- **The sweep leaves goals out of its markers** (`scripts/dev/heldout_sweep.py`). A goal that quoted a step value would
  carry a marker into LangFuse, and a goal in the wrong envelope would go unfound.
- **A change request's `content_hash` covers every authored field,** and a stored document is re-hashed when loaded
  (`campaigns/change_request.py`). A new field would break every stored request unless it's left out when empty.

**The rulings:**
1. **The evidence never enters a cycle's config.** A cycle's resolved config isn't only on every task's envelope:
   - it is stored in the cycle registry and served by the cycles API;
   - it is copied by `bound_launch` into retries and repairs;
   - it is carried into the campaign's records, which a release attaches to its public Release (CLAUDE.md, the release
     cut's step 7).

   A goal statement there would reach every role and could be published.

   **So the evidence is composed into one task's inputs when the run's plan is composed** (`RunProvisioning.prepare`,
   before the first dispatch): `inputs["proposal_evidence"]` on the proposal run's `strategy.propose_increment` task,
   and nowhere else.
   - It is read through a port in `ports/outcomes.py`, implemented in `squadops/outcomes/` over the evaluation store, and
     injected by the composition root. `execution` imports the port, never `squadops.scenarios`, so the import guard
     holds as it is.
   - It is stored only where that task's inputs are: its authoring envelope and its generation, both local to the
     deploy. It is never in a run artifact, a cycle record or a launch request.
   - **A proposal outside a campaign gets none.** The reference's proposal half (§11a) has no pinned suite and no
     evaluated tree, so its task is composed without the key, and the port isn't asked.
   - **This is built first, before any goal text exists:**
     - a test pushes a proposal, a framing and an implementation run and a correction round through the executor, with
       a fake port, and finds the key on the proposal task's inputs only;
     - an AST guard keeps the key out of `resolved_config` and out of every launch request builder.
2. **What the proposer is shown.**
   - **Each goal:** its id, its statement and its result, one of `passed`, `failed` or `not verified`. A
     `blocked_unverified` outcome is shown as `not verified` without its reason, since a reason such as
     `surface_absent` names a held-out surface. `not_applicable` goals are left out.
   - **Quality:** each measure's delta against the calibration baseline (`quality_deltas`), without detail, seed or URL.
     The seeded reading is left out: S2 was falsified (§10o), and #2637's finer reading comes first.
   - **The accepted increments' `prd_delta`:** folded by section id into what is now accepted, not their history.
   - Only `scenario_id`, `goal` and `result` are read from the evaluation records. No step, check, value or evidence is
     read at all.
3. **A goal that carries a marker is held back.** The suite's markers move into `scenarios/` so the sweep and the
   runtime share one definition. Before the evidence is composed, each goal is checked against the pinned suite's own
   markers. One that contains a marker is held back and counted in the evidence; it is never shown.
4. **A change request may name the goals it means to move:** `moves_goals: [goal_id]`.
   - An id that isn't one of the goals shown is refused (`unknown_goal`), with every other refusal.
   - An empty list is left out of the document and its hash, so every stored request keeps its identity.
   - Framing and the build roles receive the request without the field.
   - The SIP-0109 §7.2 row is a numbered amendment in the PR that builds it.
5. **Naming a goal that already passes is not refused.** The ledger reads it as `already passing`. Refusing it would
   make the first live prediction true by construction.
6. **A failed read of the evidence raises** when the proposal run's plan is composed. The run fails, and the campaign proposes
   again, as it does after any failed proposal run (SIP-0109 §24bn's `max_proposal_run_retries`). A proposal is never
   dispatched without its evidence: require, don't default.
7. **Two channels that go round the boundary:**
   - **A change request that copies a goal's text into what every role sees** (its `prd_delta`, its criteria or its
     statement) is refused at the rails, checked by the same markers: `goal_text_copied`. *Narrowed by §10am.*
   - **The supervisor's gate notes never quote a goal.** That is the ruling-notes rule already. Memory observations take
     ruling reasons, so a quoted goal would reach them.
   - The live reading measures both with a `--goals` mode of the sweep.
8. **Contract 2 is untouched.** Nothing changes at `prepare_cycle()`, at Campaign admission or in a launch request,
   since the evidence goes to the task's inputs (ruling 1). §4.8's row 2 says so. The executor's change, a port injected
   where the plan's tasks are composed, still goes to the MacBook lane for review, since `execution` is their ground.
9. **The live reading** is pre-registered on its own: one `group_run` campaign of three increments on the 2.4 deploy,
   with nothing else changed (§10s, #1966).
   - Each proposal is approved as it stands, at version 1, unless the rails refuse it. The window's rule followed the
     PRD's priority order, and it would decide whether a goal-aimed proposal survives, not the evidence.
   - Its predictions: every proposal after calibration names a goal not passing on its tree; at least half the named
     goals of accepted increments read `moved`; P2's sweep is clean; and goal statements appear only in the proposal's
     envelopes and generations, the evaluator's records and the package.

**The build order:** six PRs, each with a wiring test that enters where the live campaign does.
1. the port and its one injection point, with an empty implementation, and the boundary's tests;
2. `moves_goals`;
3. the evidence's reader over the evaluation store;
4. the prompt's three sections (`request.strategy_propose_increment.md`, through the real renderer per
   PROMPT_AUTHORING_STANDARD rule 8);
5. the ledger reading (`moved`, `still failing`, `regressed`, `already passing`, `not verified`, `not evaluated`), in the
   digest by id only;
6. the record: §10u as built, and the sweep's `--goals` mode.

Then the pre-registration and the campaign.

**Not decided here:** whether §4.5's results change campaign success. That is §4.7's, held by §10s.

### 10u. §4.5 as built: what each of §10t's six steps shipped, where the build refined a ruling, and what remains (2026-10-22; #2677; the supervisor's record, for the owner)

§10t ruled the design and its build order. This records what was built against each ruling, with the PRs, and the five
places the build refined it.

**As built:**

| step | what shipped | PR |
|---|---|---|
| 1. the port and its one injection point | `ProposalEvidencePort` (`ports/outcomes.py`); the executor requires it; `RunProvisioning.prepare` composes it onto each task `TaskType.shown_outcome_evidence` names (`strategy.propose_increment` alone), after the plan is generated. A guard holds the key to its composer and its one reader, and loads the executor and the proposal handler in a fresh interpreter to show neither brings the held-out store | #2683 |
| 2. `moves_goals` | the change request's field and `unknown_goal`; an empty list left out of the document and its hash (all 117 stored requests on the Spark's vault load and store back byte for byte); framing shown the request through `role_view`, without the field (SIP-0109 §24by) | #2686 |
| 3. the reader | `StoredProposalEvidence` (`outcomes/proposal_reader.py`), injected by the runtime root: goals from the accepted tree's latest evaluation by the campaign, a goal carrying a marker held back; quality against the calibration; the accepted PRD folded through `built_change_request`, the promotion's own lookup | #2687 |
| 4. the prompt | `request.strategy_propose_increment` v15 and three assets, each rendered only when its part holds something; the `goal_text_copied` rail (SIP-0109 §24bz) | #2688 |
| 5. the ledger reading | each named goal `moved`, `still failing`, `already passing`, `regressed`, `not verified` or `not evaluated`, in the package's outcome section by id (package version 5) and in the digest | #2689 |
| 6. the record and the sweep | this section; `heldout_sweep.py --goals` | #2690 |

**Where the build refined a ruling:**
1. **Ruling 1, when:** the evidence is composed with the run's plan in `RunProvisioning.prepare`, before the first
   dispatch, not at dispatch. A proposal outside a campaign (the reference's proposal half, §11a) isn't asked, and
   nothing to show adds no key, so such a task's inputs are the ones it had before §4.5. A campaign proposal whose
   launch names no accepted cycle raises.
2. **Ruling 2, quality:** with no page shown, each measure is averaged over the pages both records measured. The seeded
   reading is left out, and the calibration's own tree shows no moves.
3. **Ruling 3, one definition:** the markers moved into `squadops.scenarios.markers`, which the P2 sweep now reads
   too. Replayed over the Spark's live stores, the reader held back no goal and showed no marker on any of the 12
   campaigns with an accepted tree.
4. **Ruling 7, the rail:** `goal_text_copied` matches a shown goal's statement word for word, ignoring case and
   spacing, in a PRD section or a criterion's statement or observable. It reads the statements the task was shown, not
   the suite's markers. The rails run in the strategy agent's container, which never loads `squadops.scenarios`. The
   refusal names the goal's id and where, never its text, since it travels into the run's failure reason.
5. **Ruling 7, the measure:** `heldout_sweep.py --goals` uses each goal's statement as the marker. Where the dumps
   show a proposal's prompt kept (read on the Spark's records, 2026-10-22), it attributes each hit to its task:
   - a table with a `task_type` column by that column;
   - LangFuse's observations by the `task-<task_id>` span each hangs under, its own name or its parent's. Every
     generation's parent is one.

   Only `EXCUSED_FOR_GOALS` (the proposal's authoring envelopes and LangFuse generations) and the evaluator's records
   aren't counted as found. A row under no task span is `no_task_span` and counts: a task id from before #1934 was
   random hex, so the older rows are held by a baseline sweep before launch. Each goal must also be found where the
   proposal was shown it (`goals_not_found_in_proposals`), the positive control. Both modes also walk the vault's
   `_unattached` artifacts, where a campaign's package and digest are kept, and with `--host-root` the campaign's log
   archive. A Release attaches both. A second reader of the pre-registration found all three gaps.

**Ruling 9's fourth prediction, restated as built.** "Goal statements appear only in the proposal's envelopes and
generations, the evaluator's records and the package" names a place the build keeps them out of. The package and the
digest carry goals by id only, so the prediction reads: *only in the proposal task's records (its authoring envelope,
its task rows and its LangFuse generations) and the evaluator's records.* The pre-registration measures it with
`--goals`.

**What remains:** ruling 9's live reading. It's pre-registered on its own: one `group_run` campaign of three increments
on a deploy carrying all six steps, each proposal approved as it stands unless the rails refuse it. The delivery
ledger's §4.5 row stays **placed** until that reading is recorded, since #2677 asks for it.

### 10v. §4.5's live reading, recorded: five predictions hold, and E1 is falsified as written (2026-10-23; #2677; the supervisor's record, for the owner)

Pre-registered in `docs/plans/verification-sets/2-4-0-proposal-evidence-preregistration.md` (#2691) and read by its
rules. The record (counts and ids only) is `var/verification_sets/2-4-0-proposal-evidence/`.

**The run:**
- **The campaign:** `cmp_ca24f3776ef8`, one `group_run` campaign of three increments, FastAPI + React, revision 5
  pinned, on `dep_1aa6d6f1c4e0` (c6e6e56c, all six of §10t's steps; 174 of 174 loaded checks).
- **When:** started 2026-10-23 02:28Z and completed with success at 04:32Z, about two hours.
- **The cycles:**
  - a calibration;
  - increment 1, promoted;
  - increment 2, rejected because its criteria already held on the accepted app, then abandoned for a new proposal
    (SIP-0109 §10 row 16);
  - its replacement, promoted;
  - increment 3, promoted.
- **The rulings:** four proposals, each approved as it stood at version 1 with the note `Approved as proposed.`. The
  rails refused one attempt inside a proposal run, `manifest_gates`, and revised it. None was `unknown_goal` or
  `goal_text_copied`.

**The predictions:**

| | reading | result |
|---|---|---|
| E0, the evidence reaches the proposal | all 4 proposals carried `proposal_evidence` with goals, and rendered the goals section | **holds** |
| E1, the proposals aim at gaps | 3 of 4 named only goals shown `failed` or `not verified`. The fourth was shown none failing (17 passed, 14 `not verified`) and named none | **falsified as written** |
| E2, the named goals move | the promoted increments named 10 goals: 6 `moved`, 4 `not verified` after the build, none `still failing` | **holds**, 6 of 10 |
| E5, the base rate | of the goals that weren't passing on each promoted increment's base tree, 6 of 10 named moved, and 0 of 40 unnamed did | **holds** |
| E3, no step value leaks (P2) | 164 places hold a step value, every one a marker the baseline already held (9 of 59 by provenance). No new marker, no place unsearched | **holds** |
| E4, the goals stay on the proposal | no goal outside the proposal's envelopes and generations and the evaluator's records. The positive control found all 17 goal markers there | **holds** |

**What E1's falsification reads.** The fourth proposal's gaps were all `not verified`: 14 goals the evaluator
couldn't check on that application, shown without their reason, by ruling 2. Proposal 1 named four of them beside four
`failed` goals, and all four were still `not verified` after its build. A goal blocked by the evaluator offers a
proposal nothing it can see to aim at. The prediction counted it as a gap, and the model didn't. It isn't amended
after the fact: it was falsified as written, and this is why.

**Counted beside them:**
- **The abandoned increment's named goals moved.** On its own evaluation, both goals increment 2 named read `moved`,
  though it was rejected because its criteria already held on the accepted app. Its build made the held-out goals pass
  where its own criteria couldn't discriminate. Its replacement moved the same two, and was promoted.
- **The named goals' `before` agrees** with what each proposal was shown, for all 12 (counting the abandoned
  increment's).
- Nothing read `already passing` or `regressed`.

**What it doesn't cover:** one stack, one model, three increments, and no arm with the evidence withheld. E5 compares
named goals with unnamed ones on the same increments, which isn't the same thing (the pre-registration's §7).

**Who ruled:** the supervisor's record, under the owner's 2.4 delegation and D4's ruling of 2026-10-22. §4.5's ledger
row is shipped, and phase 2's other two parts stay held by §10s.

### 10w. A suite is checked for values already public before it's drafted (2026-10-23; #2617; the supervisor's, for the owner)

**What was wrong.** The P2 sweep's marker rule makes every step and check value of six characters or more, with a
letter in it, a marker. Some of those values were public before the suite was written: in the repository's files or
history, or in deliveries the squad had already stored. A sweep that finds one says nothing about the suite. The 2.4
window's close set nine such hits apart by hand, post hoc (`docs/plans/2-4-0-window-close.md`). §10v's reading needed
a pre-launch baseline compared by provenance for the same reason.

**What changed:** `scripts/dev/heldout_public_check.py`, run where the suite lives, before `squadops scenarios draft`.
- **It reads the markers as the sweep does,** never a goal, and searches for each in every form a store writes it in:
  - every file the repository tracks;
  - the repository's whole history;
  - every file in the vault.
- **It names each one it finds** by keyed id, scenario and step, never by value, so the author replaces the value
  before the owner reviews the suite. A vault that isn't there fails the check unless `--no-vault` declares it.

**The rule:** a suite revision drafted from now on passes the check first, or the draft names each value it keeps
and why. Every marker of a suite that passes is then one the squad couldn't produce from what it sees, so a sweep's or
a pre-push scan's hit is always a real exposure.

**Evidence:** on revision 5, approved before this, the check finds 8 of 59 markers already public, across 7 of its
scenarios. §10v's baseline found 9 by its wider reach, which includes the images and caches. The next revision
replaces them. Revision 5 stands as approved, since revising it is the owner's.


### 10x. The evaluator's `-6`: a control's name read past a trailing colon, a click skipped when its control is disabled, and the lock's advisories fixed (2026-10-24; #2706, #2659, #2712, #2469; the supervisor's, under the 2.5 plan's Track B)

**What changed,** in one tag, since each moves the measure (§10p ruling 6):
- **A control's accessible name is matched with one trailing colon dropped** (#2706). A field labelled "Your name:" is
  named "Your name", so a correct build no longer reads `control_absent`. Only names are read this way: page text and a
  check's patterns keep the colon. Ruling 3's exact match after folding otherwise stands, and "Name: first" is still
  never "Name".
- **A click may say `if_enabled: true`** (#2659), the vocabulary's one addition. When its control stays visible, stable
  and disabled through the locate bound, the click is skipped and the step reads `done`, noted in the step's detail. So
  a delivery that disables the control and one that refuses the click read alike, and the scenario's read-back decides
  both. A control that enables within the bound is clicked, and a control not found is still `control_absent`. Only a
  click takes it: `vocabulary_refusals` refuses it on any other step, or as anything but a boolean, at draft time.
- **The image's npm lock has no advisory:** the peer `puppeteer` that `@axe-core/puppeteer` installs is pinned to 25.14.0,
  the version of the `puppeteer-core` the driver runs (`overrides`). That takes its browser-download chain off
  `extract-zip` and `basic-ftp` (#2469) and its `chromium-bidi` onto `zod` 4, and `fast-uri` moves to 3.1.9 (#2712).
  `audit-ignore.txt` is empty. The peer package was never loaded at run time, and Lighthouse, ESLint and
  `puppeteer-core` are unchanged.

**Evidence:** the driver's Node tests (`infra/evaluator/browser.test.mjs`) and the vocabulary's refusal and wiring tests
(`tests/unit/scenarios/test_browser_steps.py`), each new one failing on `-5`'s code; `npm audit --package-lock-only
--omit=dev` reports nothing. **Before any baseline is read on `-6`,** the 2.5 plan's §2.2 validates the two-form
scenario on known-good and broken builds of both forms, on both stacks, three rounds each, and re-reads every
baseline, so no series compares `-5` with `-6`.

**Who ruled.** The owner placed #2706 and #2659 in 2.5 with suite revision 6 (2026-10-23), accepted the five advisories
for 2.4.0 only, with their fix to follow in 2.5 (2026-10-23), and adopted the 2.5 plan (2026-10-24). The supervisor
wrote this.

### 10y. §10o's finer quality reading: the design (2026-10-24, approved 2026-10-28; #2637; the supervisor's draft under the 2.5 plan's D7, reviewed by a fresh agent, approved by the owner)

**Why.** §10o found Lighthouse's category scores and axe's rule counts coarser than this app's increments: on six
seeded pairs, no measure moved on a page an increment changed. That is because of how the evaluator reads them
(`infra/evaluator/driver.mjs`'s `measure`), not because the pages were empty:
- axe is counted by rule, so more elements failing one rule add nothing;
- Lighthouse is read as category scores, so which audits fail isn't recorded, only the score they leave;
- best practices is pinned at 0.78 by the sandbox's plain HTTP, not by the app.

This design reads all three more finely. **It changes no gate, no weight and no scenario.** Each new measure is
reporting only, carries no weight under §4.2's rule until its own S1 and S2 hold, and is versioned by the evaluator's
tag.

**What the evaluator reads, per declared and seeded page,** beside what it reads today. Today's keys, the raw
`best_practices` score among them, are kept unchanged.
1. **axe by element.** `axe_nodes: {critical, serious, moderate, minor}`, the violating nodes per impact, beside the
   rule count.
   - The count is of (rule, element) pairs: one element failing two rules counts twice.
   - Each node counts under its own `impact`, not its violation's: nodes of one violation can differ.
2. **The failing audits, by id,** in one shape: `failing: {accessibility: [...], best_practices: [...], environment:
   [...], axe: [...]}`, each sorted.
   - **Lighthouse's lists:** the ids of the category's audits with a score of 0 and a weight above 0 in that category,
     read from the result's own `auditRefs`. Lighthouse has already zeroed the weight of a not-applicable, informative
     or manual audit there.
   - **axe's list:** the violated rule ids.
   - **Performance has no list.** Its weighted audits are its five metrics, which score continuously, so "failing" on
     them would be noise: one metric crossing 1 in one round would break S1, and a 1.00 to 0.99 move would read as an
     introduced failure. Performance stays the category score, as today.
   - **An errored audit isn't resolved.** An audit that errors has a null score and keeps its weight, and Lighthouse
     then scores its category null. The category's list is then null, never empty, and isn't compared. The errored
     ids are recorded apart, under `errored: {<category>: [...]}`.
   - A delta names the ids an increment introduced and resolved, not only whether a score moved. The ids are
     Lighthouse's and axe's own vocabulary, never page or suite content.
3. **The environment's audits, named apart.** `is-on-https` and `redirects-http` fail on every instance the sandbox
   serves over plain HTTP, whatever the app does. They are a constant in the driver, named with that reason:
   `ENVIRONMENT_AUDITS`.
   - A failing environment audit is listed under `failing.environment`, never under `failing.best_practices`.
   - **`best_practices_app`:** best practices recomputed from the result's own `auditRefs` weights without those
     two, rounded as Lighthouse rounds its category scores. It is null, never 0, when the category is null or no
     weight remains. Today's weights leave 21 of 27, and 21/27 is the 0.78 §10o read.
   - **Its invariant:** recomputed the same way with the two audits included, it must equal Lighthouse's own
     `best_practices` score. A page where it doesn't records an error on that measure, never a reading.

**Where it's stored and compared.**
- **The record.** The reading's per-page record (`squadops.scenarios.quality`'s `PageMeasure`) gains the new keys as
  optional ones. An earlier reading has none, and reads as not having them, never as zero.
  - `evaluator_pages` refuses a `-7` page that lacks them, rather than defaulting them to 0.
- **The comparison.** `squadops.outcomes.quality_deltas` compares like with like only:
  - node counts by impact, as differences, in the existing `MeasureDelta`;
  - `best_practices_app`, as a difference;
  - failing ids, as the sets introduced and resolved, in a new set-valued delta beside `MeasureDelta`, which holds
    numbers only. The package's `_deltas` (`outcomes/campaign_package.py`) gains the same shape.
- **The spread.** `squadops.outcomes.quality_spread` compares the failing-id lists across rounds by set equality,
  for S1.
- **The proposal is shown none of it.** `proposal_reader._quality_moves` (`outcomes/proposal_reader.py:178-196`)
  passes every unseeded delta into the proposal's prompt (`capabilities/handlers/planning/proposal.py:110-128`), so
  the new deltas would otherwise reach it. It gains an allow-list of today's measures, with a test, so the proposal
  sees exactly what it sees now. Whether it ever sees the new ones is the owner's ruling, later, on S1's and S2's
  evidence.
- **The package and digest** show them beside today's measures, under the same reporting-only rule.
- **The tag moves to `-7`,** since the driver changes (§10p ruling 6). Every quality series on `-6` or earlier stays
  its own, and no delta crosses the tag. The break is named where ruling 6 says: in the re-read's record and in the
  2.5 cut's pre-registration.
- **Ruling 6's unpinned-Chromium item is closed.** #2583 pinned the image's Chromium (`chromium=155.0.8059.79`, from
  a dated snapshot), so a quality reading's browser is fixed by its tag.
- **Unchanged:** the browser runner (`browser.mjs`), the scenarios and lint.

**The order, and what it costs the scenario validation.** The 2.5 plan put #2637 in the same tag as #2706, #2659,
#2712 and #2469. Those shipped first, as `-6` (§10x, #2717), so the changed scenario's validation (the plan's §2.2)
runs on `-6`, and the baseline re-read waits for `-7` and runs once, there.
- Under ruling 6 those are two runner versions.
- So before any baseline is drawn from revision 6 on `-7`, the browser path is shown byte-identical between the two
  tags: `browser.mjs`, the Chromium pin and the puppeteer lock.
- If any of them differs, the validation re-runs on `-7`.

**The series, pre-registered here, before any of it is built.**
- **The trees:** the 2.4 window's 20 evaluated trees, the same as §10o's, seeded, three rounds each, on `-7`
  (`remeasure_quality.py --record "2.5, finer"`).
- **Each prediction has a verdict per measure,** as §7 prediction 4's rule has: node counts, failing ids and
  `best_practices_app` hold or fall separately.
- **S1, stable on an unchanged tree.** On every tree, across its three rounds:
  - each page's node counts by impact are identical;
  - its failing-id sets are identical, a null list being equal only to a null list;
  - its `best_practices_app` is identical. The bound is 0, not performance's 0.05: one weight-1 audit failing moves
    it by exactly 0.05, so a 0.05 bound would let a real change through.
  - Falsified, per measure, by any tree breaking it.
- **S2a, sees the capacity increments, a prediction and not a derivation.** §10o never read node counts on a base
  tree. axe's `region` rule reports only the outermost block outside every landmark, so content added inside an
  already-reported container adds no node. That makes S2a a guess about this app's markup, to be tested:
  - **The prediction:** on each of §10o's three capacity pairs (`cyc_f9930df7c925`, `cyc_e5370cec344f` and
    `cyc_840e72247f38`, each against the tree it was built on), at least one new measure differs on the run's detail
    page: a node count, or a failing id introduced or resolved. The increment adds a capacity display to that page.
  - **Round 1 is compared with round 1,** never a mean.
  - A pair reading no difference falsifies S2a for that measure.
- **The positive control, under #1251's rule.** One base tree is given a known fault and measured through the
  evaluator's own path (`driver.mjs`'s `measure`). The fault is a fixed number of elements on its detail page, each
  failing one known axe rule, and one known best-practices audit failing.
  - **How:** `remeasure_quality.py` gains `--fault`, as `read_scenarios.py` has it: edits to the tree before it is
    built, recorded under the faulted tree's own identity, a diagnostic and never a reading.
  - **Predicted:** the node count under that rule's impact rises by exactly that number, and the injected ids appear
    as introduced.
  - **Falsified** by any other reading. A call into the counting code with a fixture in hand is a replay of the
    function, and is named as one.
- **S2b, reported, not predicted:** the three sorting pairs, and campaign 4's capacity-display increment
  (`cyc_9915bf056615`, §10o) beside them. Reordering a list adds no element, so an honest zero is expected for the
  sorting pairs, and each pair's reading is reported.
- **E, the environment named apart:**
  - **Predicted:** on every page, `failing.environment` names both `is-on-https` and `redirects-http`, since the
    sandbox serves every instance over plain HTTP; and on every page, `best_practices_app`'s invariant holds.
  - **Falsified** by a page where either audit passes, or where the invariant breaks.
  - **Reported:** the pages where the two were the only failing weighted best-practices audits, and their
    `best_practices_app`. Those are 1.0 by construction, so they aren't a test.

**If S1 and S2a hold for a measure,** that measure may carry weight in a later phase-2 decision, the owner's. **If
either falls,** the measure stays recorded, reporting only, and the reading says which fell, as §10o did.

**What this doesn't decide:** any threshold, gate or weight (§4.7, held); what the proposal is shown of the new
measures (the owner's, later); the seeded reading's seed (§10n, unchanged); and lint (unchanged).

**The review** (a fresh agent, 2026-10-24, PR #2724 issuecomment-6380357476) requested changes: three blocking and ten
notes. All thirteen are taken above:
- performance's continuous metrics left out of the failing lists;
- an errored audit kept apart and a null category left uncompared;
- the proposal's allow-list;
- `best_practices_app` read from the result's own weights, with its invariant;
- E's falsifier;
- S1's bound at 0;
- the per-node impact and the pair count;
- S2a stated as a guess, with a positive control, round 1 against round 1, and `cyc_9915bf056615` reported;
- per-measure verdicts;
- the readers the build needs, named;
- the order change and the runner versions;
- the Chromium pin;
- and the paragraph below.

**Who ruled:** the owner approved this design on 2026-10-28 (the 2.5 plan's D7), taking the supervisor's recommendation to approve it: "Go with your recommendations". The supervisor drafted it, and a fresh agent reviewed it (three blocking findings and ten notes, all taken in revision `75b2b13b`). Nothing in it was built before the approval.

### 10z. §10y's series, read: stable on an unchanged tree, blind to two of three capacity increments, and the control's prediction wrong about `region` (2026-10-28; #2637, #2765; the supervisor's reading, under the owner's rulings of 2026-10-28)

**What ran.** The evaluator's `…-eslint10.12-7` (PR #2762), deployed from `b850471c` (`verify_loaded`: 196
loaded, 0 not). The 2.4 window's 20 trees, seeded, three rounds each, 13:51Z to 15:34Z, with
`remeasure_quality.py <cycle> 3 --record "2.5, finer"`. Then the positive control on `cyc_4145fa7e4b4a`, three
rounds of the faulted tree beside the tree it was made from. The reader (`read_finer.py`), the control's spec and
its prediction were written, and their hashes taken, before any `-7` reading existed. The records are in
`var/window/2-5-0-finer/` (`readout.txt`, `pre-run.sha256`, `progress.log`).

**One deviation, named.** Two trees, `cyc_840e72247f38` and `cyc_e5370cec344f`, were measured but refused at
`--record`. On 2026-10-24, the suite-revision-6 validation's `read_scenarios.py --fault` had stored faulted trees'
evaluations against those real cycles, so each cycle's latest evaluation read another tree (#2765). Both were
re-measured through the same path without `--record`. Their readings are in the window's records, and no
`quality_remeasures` rows are stored for them.

**The verdicts, per measure, as pre-registered:**
- **S1 holds for all three measures.** On 120 page-readings (20 trees, the unseeded reading's 2 pages and the seeded
  reading's 4), every page's node counts by impact, failing-id sets and `best_practices_app` were identical across
  the three rounds. No page was left uncompared.
- **S2a falls for both new measures.** Round 1 against round 1, on the run's detail pages:
  - node counts moved on one pair of three: campaign 1's `cyc_f9930df7c925` against `cyc_4145fa7e4b4a`, moderate
    7 → 8 on both `#partial` and `#at_capacity`;
  - campaign 2's (`cyc_e5370cec344f`) and campaign 3's (`cyc_840e72247f38`) moved nothing;
  - no pair introduced or resolved a failing id.
- **S2b, reported:** the three sorting pairs moved nothing on `/`, the honest zero expected. Campaign 4's
  capacity-display increment (`cyc_9915bf056615`, built on `cyc_42ad92a3290d`, read from the evaluation store)
  moved moderate 8 → 9 on both detail pages.
- **E holds.** On 360 page-readings, every page's `failing.environment` names both `is-on-https` and
  `redirects-http`, and `best_practices_app`'s invariant held. Every round-1 page had only those two failing, so
  every page's `best_practices_app` is 1.0: it can't discriminate anything on this app yet.
- **The positive control falls as written.** In all three rounds, on both detail pages:
  - the injected faults read exactly as predicted: `axe_nodes:critical` 0 → 3, and `image-alt` (axe and
    accessibility) and `errors-in-console` (best practices) introduced, nothing resolved;
  - but `axe_nodes:moderate` also rose 7 → 10, where the prediction was unchanged. That falsifies it.

**Why the control and S2a read as they do.** The app's detail page has no `main` landmark (`landmark-one-main`
fails on every tree read), so axe's `region` rule reports each top-level block of the page outside a landmark: the
base page's 7 moderate nodes. The control's three images went in as new top-level blocks, so they added three
`region` nodes beside their three `image-alt` nodes. §10y's premise, that content added inside an already-reported
container adds no node, holds for content added inside an existing block. A new block adds a node. That fits S2a:
campaign 1's increment (and campaign 4's) added a block to the detail page, and campaigns 2 and 3 changed blocks
already there. This reading is the supervisor's, from the counts; the DOM of each increment wasn't diffed.

**What follows, by §10y's rule.** S2a fell for node counts and failing ids, so both stay recorded and
reporting-only, and the proposal keeps seeing only today's measures (`_SHOWN_MEASURES`). `best_practices_app` passed
S1 and E but reads 1.0 on every page, so it shows nothing yet; it stays reporting-only too. The measurement path is
not in doubt: the control's faults were read exactly where the injected rule and audit are counted. The node count
it reads is a count of top-level blocks outside landmarks while the app has no `main`, not a count of what an
increment adds.

**What this doesn't decide:** a threshold, gate or weight (§4.7, held); whether a later measure (a DOM diff of the
changed page, or node counts once an app has landmarks) is worth a design; and #2765's fix.

**Who ruled.** The supervisor read the pre-registered predictions, under the owner's rulings of 2026-10-28, which
approved §10y's design and its series. No prediction was changed after a reading existed.

### 10aa. #2414's remainder as built: a repository-backed campaign cycle is evaluated at its end on its capture, started from the Project's own declaration (2026-10-28, §4.1, §10c, §10l; SIP-0112 contract 7, E.4.3, H.9; SIP-0109 §24co; #2414; the supervisor's build, for the owner)

**Why.** The cycle-end hook (§10c, #2472) started a sample application's cycle by its stack and read every other
Project's applicable scenarios as `no_start_declaration`, since it didn't read the Development Configuration yet. Its
tree was also read from the vault. For a repository-backed cycle, the vault holds only the squad's changes, so the
record named a tree that wasn't the product's. §10l has each increment of such a Campaign evaluated at its cycle's end,
started from its declaration. #2414 kept the declared start at the hook (its comment of 2026-10-20). This builds it.

**What was built, and each choice the text left.**
1. **Which tree: the commit the cycle's delivery captured** (SIP-0112 E.4.3), from the CAPTURED source mapping
   recorded for the cycle (the last, when a run delivered twice). It's read whole from the managed clone, with its
   executable bits, and checked against the tree identity the capture recorded (contract 4). A mismatch writes no
   record, and is logged. A cycle that captured nothing delivered nothing, and writes no record, as a sample
   application's cycle with no delivered tree doesn't.
2. **How it starts: by `runner.configured_start`**, the Development Configuration's start at the revision the cycle
   pinned. It's the reading SIP-0109 §24co renders an increment's routes with, so the two never start a product
   differently. The surfaces it serves are its entry points' (`declared_surfaces`). A scenario whose surface kind the
   Project lacks is not applicable, as §4.1 rules.
3. **What a declaration that can't run reads:** every applicable scenario is `blocked_unverified` with contract 7's
   reason, and nothing is started:
   - no declaration: `no_start_declaration`;
   - a declared evaluation secret: `secret_not_available` (Q40). Nothing is resolved before the owner's approval record
     (SIP-0102's X-3b remainder, #2421, placed in 2.6);
   - readiness `command`: `no_runner`.

   With no declaration at all, every scenario is applicable, so each reads its reason, never not applicable (§10l).
4. **Its previous tree: the head it was pinned at** (contract 1's `pinned_commit`, H.9: the campaign branch's head
   for an increment). It's named by its tree identity, never by its commit (§4.1).
5. **A read that fails never stops the campaign** (the outside review of PR #2778, P2). The hook is heard before the
   campaign's decision. A failing read of the registry, the configuration or the clone raises to the hearing's
   reporting boundary, `CampaignProgress._outcome_evaluated`. That boundary is the one a sample application's
   evaluation already has: it logs `outcome_evaluation_failed`, and the decision is recorded with the evaluation
   absent. The review's concern was checked against the code, and the boundary already held. A test now holds it for
   each of the three reads.
6. **What it doesn't change:** a sample application's cycle, its stack's start and its vault tree; lint, still
   `not_a_scaffold_stack` off a scaffold stack; and phase 1's reporting-only rule.

**Not built here:**
- §10l's baseline reading, an evaluation of the calibration record's commit when the record is written (its own
  ledger row, #2619);
- §10l's lint by a blueprint's rule set on a greenfield product made from one;
- the approved secrets' resolution (#2421).

**Evidence.**
- **The wiring, entered at the live caller:** `tests/unit/scenarios/test_campaign_cycles_declared_start.py` enters at
  `CampaignProgress.cycle_ended`. It runs on the shared fixture's Tally, with a real managed clone and an increment
  delivered for real (verified and captured), and covers:
  - the capture evaluated whole under its own identity, started by Tally's declared build and start at revision 1, its
    previous tree the pinned head's, its HTTP scenario run and its page scenario not applicable;
  - Tally's own recorded secret, and no declaration, each blocking every applicable scenario with its reason;
  - a cycle whose capture is another cycle's, and a capture whose tree isn't the recorded one, each writing no record;
  - an invented tree's executable bits reaching the runner;
  - the runtime root handing the evaluator the registry and the clone;
  - a failing clone, configuration or mapping read, with the campaign's decision still recorded (item 5).
- **Mutants:** twelve, all caught:
  - the reporting boundary removed, so a failing read stops the decision;
  - the product path skipped;
  - the vault's tree used;
  - the previous tree dropped;
  - an unrunnable declaration ignored;
  - the identity check dropped;
  - another cycle's capture taken;
  - the surfaces not read;
  - the executable bits dropped;
  - a secret started without;
  - the start's revision dropped;
  - the root wiring no registry.
- **The loaded check** `2414-declared-start-at-cycle-end` (the runtime), run on the source.

**Who ruled.** The supervisor (the Spark lane) built #2414's remainder under the owner's direction of 2026-10-21 and
the 2.5 grants, for the owner's review. It reads contract 7 and writes contract 5's record, unchanged in shape, so it
takes the outside review SIP-0112 H.12 provides before the merge, with SIP-0109 §24co's.

### 10ab. A scenario's HTTP checks read the values its steps saved, and a name nothing saves is refused when drafted (2026-10-29, §4.1, §10c, §10p; #2784; the supervisor's fix)

**What was wrong.** §10c's vocabulary threads a step's saved values into later steps' paths and bodies, and §10p's
browser checks are rendered with them too. An HTTP check (`status`, `json`) was read as written, so a check whose value
names a saved value (`"equals": "{owner}"`) compared the response with that text and could never hold. The module's
own description said checks use the saved values. Found by the supervisor on 2026-10-29, running the 2.5
demonstration suites' HTTP scenarios (D11) against today's products before their review: a check on a list holding the
saved id failed.

**Why it matters:** a product's own ids and names are public in its repository, so a held-out check can't quote them
(#2617). It has to compare one response with another, which needs the saved value.

**What changed** (`squadops.scenarios.steps`):
- **An HTTP check is rendered with the saved values,** as a browser check is (`_render_check`). A value that is one
  name keeps its own type, so a saved number compares as a number.
- **A name no step saved** reads `blocked_unverified` (`no_runner`) when it runs, never `failed`. It's the suite's
  gap, and nothing about the product was read.
- **A name nothing saves before it's read is refused when a suite is drafted or approved** (`vocabulary_refusals`):
  - a step reads the values saved before it;
  - a browser check reads those saved before its step's segment is sent;
  - an HTTP check is read after every step, so it reads any step's.

**What it changes for approved suites: nothing.**
- Revision 6 (`89bffc19…`): 0 of its 59 HTTP checks names a saved value.
- Revisions 5 and 6: 0 refusals under the new rule, read by count on 2026-10-29.

**Evidence:**
- `test_scenario_steps.py`:
  - a check comparing a response with a value an earlier step saved, read on a product that answers the item asked
    for (passed) and one that always answers the first (failed at that check);
  - a name no step saved (blocked);
  - five cases of the drafting rule.
- `test_scenario_runner.py`: the same comparison entered at `ContainerScenarioRunner.evaluate_tree`, the live caller.
- **Mutants:** six applied, five caught:
  - checks left unrendered;
  - a whole name rendered as text;
  - a missing name read as a failure;
  - the drafting rule off;
  - a browser check seeing later saves.

  The sixth, `save` paths read as names, has no observable effect, since a `save` maps names to JSON paths, which
  carry no `{name}`. Its exclusion was removed instead.
- **The loaded check** `2784-checks-read-saved-values` (the sandbox service, which runs the scenarios), run on the
  source.

**Who ruled.** The supervisor fixed it under the owner's 2.5 grants. It makes the vocabulary do what its description
said, and no approved suite reads differently.

### 10ac. §10l as built: a repository-backed Campaign's baseline reading is its calibration record's commit, evaluated as the record is heard, and a product made from a scaffold blueprint is linted by that blueprint's rule set (2026-10-28, its second review's fixes 2026-10-29; §4.1, §4.2, §4.4, §10l, §10aa; SIP-0112 contracts 4, 5, 7, 8, H.12, H.14; SIP-0109 §24bv point 1, §24cc; #2619, #2789; the supervisor's build, for the owner)

**Why.** §10l designed the baseline reading of a repository-backed Campaign and its lint by a blueprint's rule set,
and the owner placed both in 2.5 (2026-10-21). §10aa named both as not built. This builds them. The second review
(SIP-0112 H.12, a fresh agent by the owner's choice) requested changes. Each of its findings is fixed below (its own
list closes this section), and items 1, 7 and 9 already read as fixed.

**What was built, and each choice the text left.**
1. **When: as the record is heard, before its promotion.** `CampaignProgress.calibration_recorded`
   (`campaigns/progress.py:895`) reads the baseline first (`:926`, `_baseline_evaluated` at `:975`), as a cycle's
   hearing evaluates its ending before it promotes it (§10c). So the reading has the box between the record and the
   first increment's proposal run, which launches only after the decision. The runtime root wires the hook
   (`api/runtime/main.py:681`).
   - **A pause or an abort applied during the reading holds** (the review's P2-A).
     - The campaign is read again after the reading (`:930`). Unless it is still `calibrating`, nothing is promoted
       or decided, and the hearing returns nothing.
     - A paused campaign is decided by the re-hearing once it is resumed into `calibrating`, its reading not taken
       twice.
     - A promotion refused by a move in the instant between that read and the write is logged
       (`campaign_record_promotion_refused`, `:940`), never raised over a start that was applied.
     - A campaign that isn't `calibrating` when the hearing begins (paused between the start's row and its hearing)
       isn't read at all (`:914`): the owner's brake holds the box too.
     - **The cycle path has the same staleness:** `_hear` reads the campaign before the cycle-end evaluation and
       promotes from that snapshot. That is #2789, fixed in its own PR and recorded as SIP-0109 §24cq.
   - **The start now answers after the reading.** The start route hears the record in its own request (SIP-0109
     §24cc), and the reading builds and starts the product. So `squadops campaigns start` waits the CLI's long timeout
     (`[api] long_timeout`, the one a baseline capture waits, #2605; `cli/commands/campaigns.py:394`). The route's
     docstring says so. A sample application's start writes no record, and is unchanged.
2. **What is read: the record's commit, by the read a product cycle's capture takes.** #2778's read is now one method,
   `CampaignCycleEvaluator.product_read` (`scenarios/campaign_cycles.py:298`), which both call:
   - the tree whole from the managed clone, with its executable bits;
   - checked against the record's tree identity (contract 4);
   - the Development Configuration at the record's revision, started by `configured_start`;
   - the surfaces its entry points serve.

   `calibration_recorded` (`:245`) evaluates it by `evaluate_calibration_record` (`scenarios/evaluate.py:408`). That
   shares one path with `evaluate_cycle` (`_evaluated`, `:465`), so the suite and the quality measures are an
   increment's exactly.
3. **What the record names: the calibration record in place of a cycle.** Contract 5 gains `calibration_record_id`,
   and `cycle_id` is null on such a record and only there. A record names exactly one of the two, as the accepted
   tree does (SIP-0109 §24cc):
   - in the record (`scenarios/evaluation.py`, its `__post_init__`);
   - in its reference's reader (`scenarios/reference.py:107`, `_unit`);
   - in the table (migration `1980`'s CHECK).
   - **Why `cycle_id` is null, not the record's id:** SIP-0112 §8.2.1's rule, that identifiers never substitute for one
     another. Every reader of `cycle_id` looks a record up by a cycle it already holds (the package, the proposal
     reader, the reading and re-measure tools), so none meets a baseline reading by accident. The one reader that needs
     it asks by the record (`evaluations_for_calibration_record`).
   - **The record names no previous tree:** a calibration builds on nothing. The record refuses one, and so does the
     reference's reader (the review's P3-3).
   - **The reference writes the field only when it is set,** so a cycle's reference is still the one the shared
     fixture froze, and the reader reads an absent key as null. It stays `outcome-evaluation-ref/v1` (SIP-0112 H.14).
     The fixture records the new form as `calibration_record.yaml` (P3-4).
   - **Migration `1980_scenario_evaluation_calibration_record.sql`,** in this SIP's range (P3-8). The runner applies
     each file by name, not by a high-water mark, so a deploy that has applied `2000` and `2001` applies it all the same.
4. **Once.** The evaluator skips a record that already has this campaign's reading against its suite, as
   `cycle_ended` skips a cycle. The hearing's own guard (`progress.py:918`) keeps the sweep from reading it beside the
   start; a test now holds that (P3-1).
5. **Reporting-only.** A read that fails (the configuration, the clone) raises to `_baseline_evaluated`, which logs
   `baseline_evaluation_failed` and leaves the reading absent. A commit whose tree isn't the record's writes nothing,
   and is logged. Neither stops the record's promotion or its decision. No suite pinned, no reading.
   - **A derived profile that can't be read costs only lint** (P3-6). Only lint needs the profile, so `_blueprint`
     (`campaign_cycles.py:344`) logs `outcome_evaluation_profile_unreadable`, and the lint reads `profile_unreadable`
     with why (`scenarios/quality.py:76`). It never reads `not_a_scaffold_stack`, which would claim to know. This holds
     at the baseline and at each increment, whose evaluation #2778 completed and a registry error would otherwise
     have failed.
6. **What can't run reads its reason.** Nothing is started, every applicable scenario is `blocked_unverified`, and
   each measure the start would serve is not measured for the same reason:
   - no declaration: `no_start_declaration`, and with none every scenario applies;
   - a declared secret: `secret_not_available`;
   - a readiness `command`: `no_runner`;
   - a start that fails: `start_failed`.

   **Found while building it:** `secret_not_available` had no quality reason. So a product with pages whose start
   declares a secret failed its whole evaluation (a `KeyError` in `quality_of`), at a cycle's end since #2778 as well
   as here. `NotMeasured.SECRET_NOT_AVAILABLE` (`scenarios/quality.py:68`) closes it.
7. **The deltas and contribution (§4.4, §4.2).** `campaign_outcomes` (`outcomes/campaign_package.py:108`) is passed
   the record's id from the start's row (`CampaignProgress._outcomes`, `progress.py:1400`). On a repository-backed
   Campaign the baseline is the record's reading, never a cycle's record that names no previous tree.
   - It is the tree the first increment built on, so that increment's contribution reads against it.
   - **A baseline that ran no scenario credits nothing** (the review's P2-B; `credited_nothing`, `:93`). When none of
     its applicable scenarios got past `blocked_unverified`, it checked none of them, so the first increment's
     contribution is unread, with why, never `contributed` for what nobody checked. A baseline where no scenario
     applied is read as any other, since nothing applies to the increment either.
   - Each increment's `vs_baseline` reads against it, measure by measure, as `quality_deltas` reads any. So a
     blueprint product whose start failed still has its lint compared: that lint was taken.
   - **No baseline reading:** with none written, or one that ran nothing (`ran_nothing`, `:77`: no applicable
     scenario past `blocked_unverified`, and no measure taken), the section's `baseline` and each increment's
     `vs_baseline` say "no baseline reading", with why. Never a delta of zero.
   - The package is version 7 (`campaigns/evidence.py:37`), and the digest names the baseline (`_baseline_lines`,
     `:354`).
   - **A sample application's section is as it was:** no `baseline` key, and its calibration cycle's record is the
     baseline. Its own blocked calibration still credits the first increment, as before: P2-B's rule is the record's.
8. **Each increment's previous tree stays the head it was built on.** That is #2778's `_pinned_identity`
   (`campaign_cycles.py:365`, called at `:234`), unchanged. The first increment is pinned at the record's commit, so
   it names the baseline reading's tree.
9. **Lint by a blueprint's rule set (§4.2).** A product is linted by #1937's rule sets only when the derived profile
   at the unit's pin names the scaffold blueprint it was made from (`_blueprint`):
   - the record's at its own pin, an increment's at the Project's pin, as `prepare_cycle` reads it (SIP-0109 §24cd
     point 3);
   - never from a project's name, and never by the product's own linter;
   - a stack with no scaffold isn't linted (`is_scaffoldable_stack`).

   The blueprint travels to the sandbox as `lint_stack`, whose runner checks the name again before it lints
   (`adapters/sandbox/scenario_runner.py:280`). #1937's rule set is the same for every scaffold stack today, so
   "that blueprint's rule set" is #1937's; the name travels so that a stack's own set needs no new wire.
   - **A blueprint product that can't be started is linted alone** (the review's P3-5, built rather than named as a
     gap). Lint reads the tree, never an instance. So `_evaluated` asks the sandbox for that lint by itself
     (`_lint_only`, `scenarios/evaluate.py:278`, `lint_only` on the wire). The runner copies and starts nothing
     (`scenario_runner.py:232`), and refuses a stack with no scaffold. Without this, every greenfield product whose
     start declares a secret would have had no lint in 2.5, until #2421.
   - That lint is reporting-only like the rest. A sandbox that can't answer it (one deployed before it refuses the
     request) costs the reading its lint (`evaluator_failed`, with why), never its scenarios.
   - One whose start fails is linted as delivered, as a sample application's is (§10f).

**What it doesn't change:** a sample application's evaluation and its package section; the held-out boundary (IR-4);
phase 1's reporting-only rule; and what any squad role is shown.

**Not built here:**
- **§4.5 on a repository-backed Project.** Its proposal is still shown no goals (`execution/proposal_evidence.py`).
  Its head is now evaluated (the record's commit here, a capture by §10aa), but showing a product's proposer its goals
  changes what a squad role sees (§4.1). §10l doesn't design it and no ruling has placed it.
- **Re-measuring a baseline reading** (§10n's series): the re-measure tool and its table are keyed by cycle
  (`quality_remeasures.cycle_id` is required), and a baseline reading isn't reached by it.
- **The approved secrets' resolution** (#2421, 2.6), as in §10aa.
- **A live reading.** Nothing here was run against a live campaign; the reading's first live run is the deploy's.

**The second review, and what each finding became** (SIP-0112 H.12; posted on PR #2788):
- **P2-A, a pause or abort during the reading undone or raised:** fixed (item 1). Tests cover a pause, then a resume
  decided once with one reading; an abort with no raise; a refusal in the last instant; and a pause before the
  hearing, never read. The cycle path is #2789 (SIP-0109 §24cq).
- **P2-B, the first increment credited against a baseline that ran no scenario:** fixed (item 7). Tested both with
  nothing measured and with its lint measured, where the lint is still compared. A baseline where nothing applied
  still reads the increment.
- **P3-1, no test for the hearing's guard:** the sweep's re-hearing, started while the start's own hearing reads,
  hears nothing, and the record is read and decided once.
- **P3-2, two surviving mutants:** `ran_nothing` ignoring lint is caught by the "lint measured" case above.
  `lint_of` without its `evaluated is None` guard is caught by a runner that ran the tree and returned no lint, which
  is the evaluator's failure, not the start's.
- **P3-3, the reader accepting a calibration reference with a previous tree:** refused (item 3).
- **P3-4, the fixture lacking the calibration form:** `calibration_record.yaml`. It is what a record yields, it names
  the baseline commit's tree through the mapping, and it names no commit or revision.
- **P3-5, a blueprint product that can't start never linted:** built, not named as a gap (item 9).
- **P3-6, a profile read failing a whole increment's evaluation:** fixed (item 5).
- **P3-7, a re-heard record's reading runs inline:** in `_resume_campaigns` (before `reattach()`) and in the sweep's
  loop. That is the same pattern as `rehear_ended`'s cycle-end evaluation, and it is left as it is: the reading holds
  the box between units in both places. A restart that finds a record unread delays its resumption by one reading.
- **P3-8, the migration in SIP-0109's range:** moved to `1980`, in this SIP's.
- **P3-9, the start route's stale docstring:** corrected (`api/routes/campaigns/campaigns.py:376`).

**Evidence.**
- **The wiring, entered at the live caller:** `tests/unit/scenarios/test_campaign_baseline_reading.py` enters at
  `CampaignProgress.calibration_recorded`, with the progress and the evaluator built as the runtime root builds them.
  It runs on the shared fixture's Tally, in a real managed clone, its baseline really captured and its profile
  derived, and the campaign started by its record. It covers:
  - the record's commit read whole and evaluated under the record's tree identity, started by Tally's declared build
    and start at the record's revision, its profile read at the record's pin, before the promotion;
  - the reading naming the record, no cycle and no previous tree;
  - no suite pinned; no declaration; Tally's own secret; a secret with pages; a start that fails;
  - a blueprint product with no declaration, or with its secret, linted alone and started not at all; a lint alone
    the sandbox refuses, costing only the lint;
  - a commit whose tree isn't the record's, and a failing clone or configuration read, each with the decision still
    recorded; a profile that can't be read, costing the baseline and the increment only their lint;
  - a pause during the reading, resumed and decided once; an abort during it; a refusal in the last instant; a pause
    before the hearing; the sweep's re-hearing beside the start's;
  - a restart between the reading and the decision, heard again with one reading;
  - lint by a scaffold blueprint at the baseline and at an increment, and none for a stack with no scaffold or none;
  - the package read end to end through `materialize_package`, with the baseline reading (the first increment
    contributed against it, and its lint moved +2 against it) and without one ("no baseline reading");
  - a sample application's start, which reads no baseline;
  - the root handing the progress the evaluator's hook.
- **The deltas' reader on its own** (`tests/unit/outcomes/test_campaign_package.py`):
  - the record's reading as the baseline;
  - none written, and one that ran nothing;
  - one that ran no scenario, with and without its lint measured;
  - one where nothing applied;
  - a cycle's record that built on nothing, never taken for it.
- **Contract 5** (`tests/unit/shared_contract/`):
  - the fixture's `valid` form still what a cycle's record yields, and its `calibration_record` form what a record's
    reading yields;
  - each refusal, including a calibration reference with a previous tree.

  The store's integration test ran against a throwaway Postgres 15, migrated from empty through `1980`.
- **The sandbox's side** (`tests/unit/sandbox/`): the blueprint and the lint-only request carried over the wire; the
  runner linting only a scaffold blueprint's tree; linting alone and starting nothing; refusing lint alone for a
  stack with no scaffold.
- **Mutants: 50, each caught by a named failing test.** The two Postgres mutants ran serially against a throwaway
  Postgres 15.
  - **Round one's 31, re-run at their current text:**
    - the reporting boundary removed; the hook never called; the reading taken after the promotion; the record's id
      not passed to the package;
    - the tree identity check dropped; a re-heard record read again; the configuration read at no revision; the
      profile read at another pin;
    - the increment's evaluation not given its blueprint; a stack with no scaffold taken as one; the blueprint not
      sent to the runner; a blueprint product's lint not kept; no runner's lint read as the evaluator's failure; a
      secret's page measures given no reason;
    - the runner ignoring the blueprint, or not checking its name; the route dropping it; the client not sending it;
    - the reference's field written on every reference; a reference or a record naming no unit or both; a
      calibration reading with a previous tree;
    - the record's reading not the tree the first increment built on; "no baseline reading" left unsaid; a reading
      that ran nothing compared as measured; a cycle's record taken for the baseline; the digest not naming it;
    - the root wiring no hook; the start sent with the short timeout;
    - in Postgres: the record's id not written, and its readings read by cycle.
  - **The second review's 19:**
    - P2-A (four): the campaign not read again; a moved campaign promoted anyway; the promotion's refusal raised; a
      paused campaign read at its hearing;
    - P2-B (two): the first increment credited against a baseline that ran no scenario; a baseline where nothing
      applied left unread;
    - P3-1 (one): the hearing's guard removed;
    - P3-2 (two): the two survivors the review found, `ran_nothing` ignoring lint and `lint_of` without its guard;
    - P3-3 (one) and P3-4 (one): the reader taking a calibration reference with a previous tree, and the recorded
      form naming another tree;
    - P3-5 (six): the lint alone never asked for, its failure raised, the runner ignoring the request or linting for
      a stack with no scaffold, the route dropping it, the client not sending it;
    - P3-6 (two): a profile that can't be read failing the evaluation, and its lint claimed `not_a_scaffold_stack`.
- **Loaded checks** `10l-baseline-reading` (the runtime) and `10l-sandbox-lint` (the sandbox service), each run on the
  source.

**Who ruled.** The owner placed §10l in 2.5 (2026-10-21), and its design is the supervisor's (§10l). The build choices
above are the implementer's, for the supervisor's and the owner's review:
- the reading heard before the promotion, and the start's long wait;
- `cycle_id` null, and the reference's field written only when set;
- "ran nothing" as what "no baseline reading" means for a reading that was written, and "ran no scenario" as what
  credits nothing;
- `lint_stack` and `lint_only` on the wire.

It changes contract 5, so it takes the outside review SIP-0112 H.12 provides before the merge (recorded in SIP-0112
H.14). The owner chose a fresh agent for it (2026-10-29), which requested changes. The owner then said to fix the
findings and merge on green.

### 10ad. The held-out markers read a step's path, and a reference to a saved value is no marker (2026-10-29, §4.1, §10p ruling 9, §10t ruling 3, §10w, §10ab; #2786; the supervisor's ruling, under the owner's 2.5 grants)

**What was wrong.** `squadops.scenarios.markers` is the one marker definition. The P2 sweep, the draft-time public
check (§10w), the pre-push scan and the proposal's held-back goals (§10t ruling 3) all read it. It missed some of a
suite's values and counted some names:
- **A step's path was read only for its query string.** A value a scenario puts in its path, such as the id of an item
  it reads for a 404, was never searched for.
- **A string that is one `{name}` reference to a saved value (§10ab) was counted as a marker.** The runner renders it
  as the saved value, so no store ever holds it, and searching for it says nothing. A suite whose checks all compare
  one response with another reported only references.
- **A string mixing text and a reference was kept whole,** reference included, so the value it renders was never
  found where it leaked. A pattern's reference was read as a literal run: its name.

Found by the independent reviewer of the 2.5 demonstration suites (D11) on 2026-10-29: one suite's nine reported
markers were all references. The supervisor covered the gap by hand for that approval, by count.

**What changed:** the marker definition of §10p ruling 9 and §10w ("every step and check value of six characters or
more, with a letter in it").
- **A step's path is read segment by segment,** decoded as a query value is.
  - A segment at a literal word of a route the scenario declares for that step is public by design, and is no marker.
    An `http` step is read against its scenario's `http_endpoint` surfaces, and a `visit` against its `page` surfaces.
  - A route applies when it fits the path: as many segments, each of its words equal to the path's segment at the
    same position. A parameter (`{id}` or `:id`, `route_param`) fits any segment.
  - **A path no declared route fits is read whole:** every segment that isn't a reference is a value. That's the safe
    direction. A route word read as a value shows at worst as public in the draft-time check, where the author can
    keep it and say why.
- **A string that is one reference, once stripped, is no marker wherever it is:** a step's body, header, path
  segment or query value, a typed value or a control's text, and a check's `equals`, `in`, `contains` or `where`.
- **A string mixing text and references gives each run of its text between them,** stripped, under the same
  six-character rule. Each run is in the suite's text and in the rendered value, so it is found wherever the whole
  string was, and where the rendered value leaked too. A pattern's references end a run and are none.
- **Unchanged:** a string with no reference, the query string, `MIN_LEN`, and the forms a value is searched in. A
  path's fragment isn't read, as before: it isn't sent, and an anchor names the delivery's own element.
- The runner's reference syntax is now public (`steps.PLACEHOLDER`), so the reader and the runner read one syntax.

**What it changes for approved suites:** their marker counts move. A literal value reads as before. What goes is only
what no rendered request holds: a reference, a mixed string read whole, and a pattern's reference name. Each path
value comes in. The supervisor re-reads revision 6's markers by count after the merge, and records any change in the
count with the suites' approvals. The implementer never reads a held-out suite.

**Evidence:**
- `test_markers.py`:
  - a path against declared routes, 13 cases: a route's word, a page route written `:id`, a trailing slash, no route,
    a path longer and one shorter than a route, a different word, a page route for an HTTP step, an encoded segment,
    the query string, an empty path and the root;
  - a whole reference in eight places;
  - a mixed string's runs, four cases;
  - a pattern's reference.
- **Wiring, at the live callers:**
  - `heldout_public_check.main` searches exactly the invented suite's three values, and reports only the path's value
    as public. On main's reader it searched a reference and a mixed string whole, and missed the path's value.
  - `heldout_text_scan.main`, which the pre-push hook runs, refuses a text naming a path's value and passes one
    quoting the route and a reference. Main's reader did the opposite of both.
- **Mutants:** 14 applied, 14 caught. Main's reader; path segments unread; route words not excluded; a route fitting a
  path of any length; a route fitting whatever its words; a route's parameter read as a word; a surface of any kind;
  a whole reference counted; a mixed string kept whole; its runs unstripped; a pattern's references read as runs; the
  query string unread; a segment undecoded; a check's values read raw.
- **An invented suite, each caller before and after:** the sweep, the text scan and the public check read 8 markers
  before, five of them names, and none of its four path values. After, they read 9, all values.
- **The loaded check** `2786-markers-read-paths` (the runtime API, whose proposal reader holds goals back by these
  markers), run on the source.

No ledger row covers the markers: this corrects the instrument of shipped parts (§10p, §10t, §10w).

**Who ruled.** The supervisor ruled it under the owner's 2.5 grants.

### 10ae. A failed start's cause is kept on the evaluation record, in its campaign's package and in the runtime's log (2026-10-29, §4.1, §4.8, §10b, §10c, §10l; contract 5's record; #2793; the supervisor's fix, for the outside review SIP-0112 H.12 provides)

**What was wrong.** §10c's runner returns why a start failed: the setup step that exited, or the readiness that timed
out, with the app's own last lines (`TreeEvaluation.start_detail` and `startup_diagnostics`), scrubbed of the
evaluation's secrets. The evaluation service read only `started` and dropped both. So a record said `start_failed` on
every scenario and nothing else, and no log named the cause.
- **Seen on** the 2.5 short demonstration's first Campaign, `cmp_4a80ee867295` (2026-10-29). Its baseline reading,
  `evl_ade98c297b2d`, read `start_failed` throughout.
- **The cause was found by reading the code.** Readiness on the app network is polled by the app's container name, and
  the declaration's readiness went through Vite's preview, which refuses a `Host` it doesn't know.

**What changed.**
- **The record keeps the cause** in `EvaluationRecord.start_failure`, a `StartFailure` of `detail` and `diagnostics`.
  - The field is additive and nullable. It is set only when the runner was asked to start the tree and it didn't.
  - It is `None` on a start that succeeded, on a start never attempted, and on every record written before it. A start
    is never attempted when there is no runner, or when the declaration can't run; the outcomes already name that
    reason.
  - Migration 1990 adds its JSONB column.
- **It is scrubbed by the runner's own scrubber, then bounded** (`TreeEvaluation.start_failure`).
  - The scrubber moved from the sandbox adapter to `squadops.scenarios.runner` (`secret_scrubber`). The sandbox's two
    copies of it use it now, so there is one scrubber, and what the sandbox returns is unchanged.
  - The runtime scrubs again with the secrets the start was given, so a runner that scrubbed nothing still stores none.
    It scrubs the lines joined, so it catches a value that spans two lines; the sandbox's line-by-line scrub can't.
  - Then the record keeps the last 40 lines (`DIAGNOSTIC_LINES`, the runner's own bound, now in one place). Each is cut
    to 500 characters (`DIAGNOSTIC_LINE_CHARS`), with how much was dropped. Scrubbing comes first, so a cut never
    leaves part of a secret.
  - No evaluation secret is released in 2.5 (#2421 is unbuilt), so today the scrub has nothing to replace.
- **Each reading the failed start kept from being taken says why.** A quality or seeded reading that is *not measured*
  for `start_failed` carries the start's detail. Lint reads the tree whatever the start did (§4.2), so it is never not
  measured for this reason.
- **Why the record needed a field, not only the readings' details:** a product that serves no pages has a quality
  reading that's *not applicable*. Tally, an HTTP-only service, is one. Its record's `start_failure` is the only place
  the cause can be read.
- **The package (version 8) carries `start_failure`** beside a reading's quality and lint, only when it is set. So a
  package of starts that succeeded is unchanged.
  - The digest gives the cause on one line: `the start failed: <detail> (the app's last N lines are in the package)`.
  - An operator reads a record through the API and the CLI this way: `squadops campaigns digest`, and the package
    beside it.
- **The runtime's log names the failure:** `evaluation_start_failed: evaluation <id> of Project <project> (cycle <id>
  or calibration record <id>, campaign <id>): <detail>; the app's last N lines are on the record`.
  - The fields are in the message itself, because the runtime's handler prints the message alone and drops a log
    record's extras (`api.runtime.logging_setup`).
  - The app's lines are not logged, only counted.

**What it changes for contract 5.**
- The record's shape gains one nullable field.
- Contract 5's reference (`OutcomeEvaluationRef`, SIP-0112 §8.2.1) is unchanged, byte for byte. §10p ruling 7 added
  fields to the record the same way without G4.
- It takes the outside review all the same (SIP-0112 H.12), since the issue named the record contract 5's.
- Nothing that decides a campaign reads the field. The proposer (§4.5) reads outcomes and quality measures only, never a
  reading's detail or this field.

**Held out.** A failed start ran no scenario: setup and readiness come before any step is sent. So the start's text
can't carry a step's values.

**Not in this fix.**
- **The readiness's last answer.** The sandbox's readiness check reads only whether an answer was a 2xx
  (`ContainerScenarioRunner._answers`). So a readiness refused with a 403 still reads "not ready at … within Ns", and
  the app's own lines may not name the 403. Putting the last answer in the detail is a sandbox change, left for its own
  issue.
- **The line #2793 suggests for contract 7's guidance:** readiness on the app network is read by the container's name,
  so declare it on a server that doesn't check `Host`. It belongs in SIP-0112's contract 7, not here.

**Evidence.**
- **The wiring tests** are in `tests/unit/scenarios/test_start_failure_on_the_record.py`. They enter at
  `CampaignProgress.calibration_recorded` and `CampaignProgress.cycle_ended`, through the evaluator the runtime builds,
  on Tally. Each asserts the stored record, the package, the digest and the log line exactly.
- **The rest enter at `evaluate_cycle`:**
  - a secret the start was given is never stored or logged: in the detail, across three lines, and at the cut;
  - a secret that contains another is replaced whole;
  - what the app printed is kept bounded;
  - a start that succeeded, no runner, an unreachable runner and a start never attempted keep nothing and log nothing;
  - a runner that named no cause says so;
  - the Postgres store writes and reads the column.
- **The store's round trip** is held against Postgres in its integration test.
- **Mutants:** 20 applied, 20 caught.
  - In the runtime: the cause never kept; the secrets not passed; the lines scrubbed one by one; the cut before the
    scrub; the first lines kept; no cut; a start that succeeded given a failure; the quality or seeded reading without
    the detail; no log line; the log naming the wrong unit.
  - In the store and the package: the column not written, or read back raw; the package never carrying it, or carrying
    it on every record; the digest's baseline without it.
  - In the sandbox: its text scrubbed of nothing; its evidence scrubbed of nothing; a resolved secret keeping its
    screenshot; the scrubber taking the shortest value first.
  - Two survived the first run, and both are fixed. The method's own guard carried no load, since the service asked
    only a failed start; the service now asks every answer. The scrubber's longest-first rule was untested since
    #2450; it is held now.
- **Loaded checks:** `2793-start-failure-on-the-record` (the runtime) and `2793-sandbox-one-scrubber` (the sandbox
  service), each run on the source. The `10l-baseline-reading` row reads the package version as at least 7, as earlier
  rows do.

**Who ruled.** The supervisor filed #2793 and assigned the fix. The field's shape, the bounds and the package's key are
the implementer's choices, for the outside review.

### 10af. The engine's and the model's identity are experiment inputs: ruled, and built by #3340 (2026-11-29, §4.6; SIP-0111 §9m, §9o; #3340; the owner's ruling of the 2.10 plan's D8)

**What changed.** §4.6 names one experiment input when units are compared: each unit's pinned project-instruction set.
It now names the inference behind each unit too:
- the engine;
- the model;
- the checkpoint;
- the quantization;
- the drafter;
- the recipe;
- **the effective configuration the engine reports serving,** not only the recipe file's name.

As with the instruction set, a difference is a changed input (SIP-0110 §0.12), never a gate on the reading. Two runs
whose effective configuration differs aren't compared as one arm.

**The evidence:**
- SIP-0111 §9m left the question open to the owner on 2026-10-18.
- 2.10's Phase 0 compares arms that differ only in these inputs (SIP-0111 §9o).
- Production served a `--parallel 2` recipe that its qualified record doesn't name (read 2026-11-28). So a recipe's
  name alone doesn't say what served.
- The outside review of 2026-11-29 asked the same.

**Who ruled.** The owner, adopting the 2.10 plan's D8 as the Spark recommended, on 2026-11-29: "Adopt with your
recommendations".

**Built before Phase 0's isolation work** (the 2.10 plan's §0.2, package 0B), in two parts.

**Part 1 (2026-11-30):** the deploy record names the engine as it runs:
- its image and its whole command line;
- the recipe whose command line and image are exactly those, and that recipe file's digest;
- the ids the engine lists.

TensorFold 0.6.6 reports no configuration over HTTP (`/v1/models` names the served id and `/tokenize` the window, and
nothing else does), so **the container's command line is the effective configuration it serves.** The engine switch
checks the running command line exactly against the recipe's, and the deploy check calls a record stale when the
running engine isn't the recorded one.

**Part 2 (2026-11-30), which completes #3340:**
- **Each replay arm records the engine's identity at its start** in its manifest, read from the container. An arm is
  refused when the engine isn't serving the recipe file its `--recipe` names, compared by digest.
- **`engine_arms` names both arms' identities in a reading,** and refuses a streams reading of two arms on different
  engines.
- **The verification-set driver records the running recipe in each set's identity.** A counting roll is refused
  when TensorFold serves a recipe the set's `frozen_engine` doesn't name, or when one serves and the set names none.

### 10ag. Held-out evaluation sits under a reviewing identity, and a played product's held-out play is requested by it: ruled, not yet designed (2026-12-10; §4.1, §10p; #3534, #3535, #3477; the owner's D5, D8 and R1 on the 2.11 plan)

**What stood before the ruling,** read on 2026-12-10:
- A stored suite's content and an evaluation's evidence need a scope admin alone holds, and no squad role holds any
  scenario scope (§4.1). That half is access control already.
- The suite files also sit on the deploy's box, where any session with a shell reads them. The held-out text scan
  (the push hook and the release records' scan) reads them there, in the checkout an implementing session works in.
- A scenario's surface is an HTTP endpoint or a page (`SurfaceKind`). There is none for a product that is played.
- A play is requested with a scope only a squad's agent role holds (`operations:request`). The held-out plays of
  the 2.10 certification were run by a lane's hand, with a script that drives the tool directly and not through the
  runtime.

**What the owner ruled** (2026-12-10, in the Spark session, on the 2.11 plan, `docs/plans/2-11-0-plan.md`):
- **D8:** "Place held-out evaluation material under an independently scoped reviewing identity." "Enforce separation
  through access controls, not merely instructions to implementing agents." Implementing agents can't retrieve
  held-out cases, evaluation secrets or the reviewer's private context, and the separation holds across shared
  memory, logs and artifacts.
- **D5:** #3477, a surface kind for a played product, is deferred to 3.0.
- **R1:** "R1 approved, subject to the following constraints." A minimum of #3477 is taken in 2.11, classed as
  operational and verification hardening: a reviewing identity requests a held-out play and retrieves its evidence.
  The design must provide:
  - a separately authorized reviewing identity that can request a held-out play and retrieve its evidence;
  - evaluation against an exact, immutable commit and an identified environment;
  - enforced separation between the reviewing and the implementing identities;
  - held-out scenario content and detailed evaluation evidence protected from implementing agents, including through
    logs, artifacts and shared context;
  - pre-registered, immutable evaluation scenarios for the certification exercise;
  - durable, attributable evaluation records;
  - negative authorization tests showing that an implementing identity can't reach a held-out scenario;
  - execution and evaluation with no manual step by a lane.
- **Two limits on how it is built:** "Use existing Studio worker and play execution infrastructure wherever
  possible. Do not introduce a parallel execution mechanism or operator-specific framework code." And: "Design this
  as a minimal foundation that #3477 can extend in 3.0, rather than a temporary workaround requiring replacement."

**What is not taken in 2.11, and stays with #3477:** the surface kind in the suite model, a suite's approval,
content addressing and pin for a played product, and its evaluation at each cycle's end.

**Not yet designed.** The design comes to the owner at the 2.11 gap assessment's gate, beside the deploy and
recovery design. The section that records it as built amends this one.

### 10ah. The reviewing identity as built: a role, a scope, and two refusals that keep it apart from the work (2026-12-21; §4.1, §10p ruling 8, §10ag; #3534; the owner's approval of the design, 2026-12-21)

The owner approved the held-out design on 2026-12-21 (`docs/plans/2-11-held-out-evaluation-design.md`, §2 and §6 rows
1, 2 and 8), on two conditions that bind the reviewer's play (#3535) and not this part.

**What changed from §4.1 and §10p's ruling 8.** Reading held-out material and approving it were one scope, so nobody
could review without being the owner.

| act | before | now |
|---|---|---|
| Read a suite's steps; read an evaluation's evidence | `scenarios:approve` | `scenarios:review` |
| Approve a suite; purge evidence | `scenarios:approve` | the same: the owner's alone |

- **`outcome-reviewer` holds `scenarios:review` and `scenarios:read`, and nothing else.** Admin holds both scopes. No
  other role holds `scenarios:review`.
- **No export gives the role to anyone.** The owner provisions its one holder.

**Two refusals, on each reviewing route** (`scenarios/separation.py`), each a 403 with its own code and a record in the
security audit. An admitted read is audited too: who, and which suite or evaluation.
- `REVIEWER_ALSO_IMPLEMENTS`: the token also carries a role that implements. The roles that may accompany the reviewer's
  are named (admin, viewer, triage), so a role the code adds later is refused until it is named.
- `REVIEWER_ACTED_IN_CAMPAIGN`: the caller acted in the Campaign the evaluation names.

**Two readings the design had wrong, found by building it:**
- **The control log doesn't name every actor.** A decision at the plan gate is on the cycle's run and writes no
  control-log row. The check reads both records, and compares principals: the log holds a bare id, and a gate's decision
  holds `{actor}:{id}`.
- **The owner's own account carries `operator`** in every realm export. Read literally, the first refusal would lock the
  owner out of what they approve. A token with the admin role is the owner's and is admitted, unless it also carries the
  reviewer's.

**What this can't see:** which person or program stands behind a client. That separation is the operator's to keep.

**What remains of #3534:** the held-out text scan under this identity (with #3538 and #3547), the lanes' copies of the
material, and the sweep that shows the separation. #3535 adds the reviewer's play.

### 10ai. A held-out play set as built: registered by digest, approved for one Campaign, protected until the exercise is ruled on (2026-12-21; §10ag, §10ah; #3535; the owner's approval of the design, 2026-12-21)

The first part of the reviewer's play (`docs/plans/2-11-held-out-evaluation-design.md` §4.1, §4.4, §4.6). It plays
nothing yet.

- **A set is a Project and its scenarios' digests** (`scenarios/play_sets.py`, migration `1991`). The runtime is never
  sent a scenario. A digest is the one a play of the scenario is checked by, so the same file always gives the same set,
  whatever its spacing or key order.
- **`outcome-reviewer` registers and reads a set. The owner approves it,** for one Campaign of one exercise, and later
  says the exercise has been ruled on. The approval records the plays allowed: one of each scenario for each accepted
  increment, one repeat, and three the machine failed.
- **`squadops scenarios plays approve` computes the digest from the files it is given,** so what is approved is what the
  owner read.
- **A Campaign has one approved set.** A second set, or the same one for another exercise, is refused.
- **A set is protected from its approval until the owner has ruled.** The ruling is refused while the Campaign runs.

**Two choices the design left open:**
- **The approval names a Campaign that exists,** of the set's own Project, and that hasn't ended. So exercise C's
  Campaign is created as a draft before its set is approved.
- **A scenario's id is letters, digits, dots, dashes and underscores,** at most 100. An id is shown wherever an outcome
  is, so it can't be a sentence of the scenario.

**What remains of #3535** is at the end of §10aj.

### 10aj. A held-out play's place in the queue as built: an evaluation owns it, and its content leaves when it is settled (2026-12-21; §10ag, §10ai; SIP-0117 R5.59; #3535; the owner's approval of the design, 2026-12-21)

The second part of the reviewer's play (the design's §3 and §4.2). Nothing asks for such a play yet.

- **An operation's owner is a cycle or an evaluation** (`remote_execution/workers.py`), never both. The evaluation's end
  stops its plays as a cycle's cancel does. A Campaign's abort doesn't reach them.
- **An agent can't name an evaluation.** An agent writes its request's origin itself, so its route refuses one that
  names an evaluation, and answers for an evaluation's play as for one that doesn't exist.
- **The scenario leaves with the result.** While a worker may still have to be given the play, its request holds the
  scenario. In the transaction that settles it, by a result, a cancel or a last lease running out, the scenario and its
  assertions' ids are replaced by the scenario's digest.
- **What it found leaves when the evaluation has recorded it.** `withhold_results` then keeps whether the play ran and
  what it ran with. The records, the evidence, the script errors and the reason go, a late result's too.

**Where the content rests until then,** which the acceptance sweep has to read: the queue's table while a play is queued
or running, its result until the evaluation records it, and a backup taken in either time.

**What remains of #3535** is at the end of §10ak.

### 10ak. A reviewer's held-out play as built: asked for, played, counted, and withheld until the Campaign ends (2026-12-22; §10ag, §10ai, §10aj; SIP-0117 R5.60; #3535; the owner's approval of the design, 2026-12-21)

`POST /api/v1/scenario-evaluations` takes a registered set's scenarios, whole, from a reviewing identity. It is the
design's §4.2 to §4.6 (`docs/plans/2-11-held-out-evaluation-design.md`), and these are the parts building it settled.

- **What is played** is what a Campaign's own play is: the same operation, the place the Project's record pins, and the
  tree less the product's tests. An accepted increment's commit and tree identity come from its promotion's row. A
  request that sends a commit beside an increment is refused.
- **Who supplies the operation** is read from this deployment's catalog. A Campaign's play reads its cycle's record, and
  an evaluation has no cycle.
- **What a play used** is read from the worker's result. An interrupted result can't carry records, so the provider now
  says how many it had made (SIP-0117 R5.60). **A play whose worker went silent says nothing, and is read as the
  machine's:** nothing of it reached the runtime, so nothing was learned from it. Three such plays are the most a
  scenario gets at an increment.
- **One evaluation of a Project runs at a time.** An approval is refused while one does. Both are held by the store, under
  a lock on the Project, so two requests can't be counted against the same reading.
- **A set nobody has approved may be tried once:** each scenario, with the machine's three. A set whose exercise has been
  ruled on is free.
- **Only the owner asks for the repeat,** and the route refuses anyone else. When the two plays disagree the scenario
  reads as not passed.
- **While its Campaign runs, a reviewer reads** which scenarios ran and which the machine didn't run, and why, from a
  closed list. What a play found is withheld, and so is its evidence.
- **A scenario the provider can't read is named by its id.** The reader's reason quotes the scenario, so it is given by
  `squadops scenarios plays check`, where the file is.
- **The runtime holds the waiting scenarios in memory.** One that restarts reads the play it had asked for from the queue,
  and records the others as the machine's. A crash leaves that play running, and its result is waited for. An orderly stop,
  such as a deploy, asks it to stop, and it is counted by the same rule as any interrupted play.
- **An answer that comes after the evaluation has ended is stored withheld.** The runtime stops waiting for a play after
  a time, and its worker can still answer. §10aj withheld a result only when the evaluation asked, and by then nobody does.
- **A repeat's reason is hidden from the reviewer while the outcomes are,** since it says what the first play found.

**It has tables of its own** (migration `1992`), where the design said the suites' store would hold it. A row there is a
suite's reading of a cycle, and every release package built from those rows would have read a play as one. The evidence
is purged with the suites' at the cut.

**The plays stored before this rule** are withheld by operation id, with `scripts/dev/withhold_stored_plays.py`. It
previews first, prints ids only, and changes none when one it was given can't be changed. It can't be undone.

**What remains of #3535:** running that on the eight stored plays (the design's §7, row 4a: the owner has approved three),
and the acceptance on the deploy, which starts once #3642's fix is deployed and shown.

### 10al. A held-out scenario's id is a code, and the plays stored before the rule are emptied (2026-12-22; §10ai, §10aj, §10ak; #3662; the owner's approval of the removal, 2026-12-22)

**An id can't be made of words.** §10ai let an id be any letters, digits, dots, dashes and underscores, so that it couldn't
be a sentence of its scenario. It could still be the words of one. An id is shown with its outcome, and it is in the
worker's log. So a set refuses an id with three letters together, both when it is checked and when it is registered. The
refusal names the scenario by its place, and doesn't repeat the id.

**The eight plays stored before #3535 were emptied on 2026-12-22,** with `scripts/dev/withhold_stored_plays.py`. The owner
approved it that day, on the condition that the inventory was read again and matched, that every play was settled, and
that a recovery backup was in place. All three held.
- Their steps, checks, findings and evidence are gone. Who asked, when, the scenario's digest and whether it ran are kept.
- No other table held their words (101 searched), and the other 521 stored plays are unchanged.
- **The first run left three ids that describe what they check.** Those three were played before there was a rule for ids.
  The removal takes the id too now, and leaves the digest in its place.
- **The second run left words of those ids in names.** A play was queued under a name its operator gave it, and those
  three were named after their scenarios. Reading the eight back found it. The removal now replaces those names with the
  play's own operation id. A play that an evaluation owns keeps its names: the runtime makes them from codes.
- **Restoring an older backup brings the content back,** so the removal is a step of every restore
  (`docs/ops/database_restore.md` §5). No copy of the content is kept, and the backups that hold it expire as they
  always do.

### 10am. A goal in words the request has to quote is not a copy (2026-12-22; §10t ruling 7; SIP-0116 §17ag; #3482)

**What changed.** §10t's ruling 7 refuses a change request that repeats a shown goal's statement. SIP-0116 §17ag
requires one to quote each sentence of its backlog item. Where a goal and an expected result are the same words, no
request could pass both. So a goal whose every sentence the request has to quote is passed over, and any other goal is
refused as before.

**Why nothing held out moves.** Those words are the owner's own expected result, in a goal set the proposal is shown
whole. The goal's scenario, its steps and its values are read by neither rail and shown to no proposal (§10t ruling 2).

**Who ruled.** The Spark lane, in building #3482. That issue asked for a rule telling a one-sentence item's quotation
from a copy.

### 10an. A play's scenario is searched for by what it expects and names, and a short value only near its place (2026-12-23; §4.1, §10ad, §10ag, §10ak; #3534; the owner's approval of the design, 2026-12-21)

**What changed.** The held-out design's acceptance (its §5, items 4 and 5) asks for a search of every place a held-out play
passes through. The three scripts that search for held-out text read a web suite alone, and refused a play's scenario.

- **What marks a play's scenario** (`squadops.scenarios.markers.play_values`):
  - a text it expects, or a name its author gave, of six characters or more with a letter in it: wherever it stands;
  - a number, or a point's numbers together, of seven significant digits or more: wherever it stands;
  - a shorter text or number: only within 300 characters of the place it is read from, or of its assertion's id.
- **What doesn't:** the product's own places and names, `true` and `false`, keys, waits and tolerances. A squad's scenario
  of the same screen holds them too. An argument the reader doesn't know is searched for, so a new one isn't left out in
  silence.
- **The search** is `scripts/dev/heldout_play_sweep.py`, and `docs/ops/HELD_OUT_REVIEW_RUNBOOK.md` §8 has its commands. It
  reads the deploy's databases by table, every container's log, the files of the agents, the runtime and the sandbox, the
  Project's artifacts, every object of its clone, the audit log, `var/` and backups. On the worker's host it reads the
  folders it is given.
- **It has to find the play,** in the evidence store by its scenario's digest. Otherwise it exits 1, whatever the rest says.
  A place that didn't answer is named, and that is an exit of 1 too.
- **A database at rest is named too** (added 2026-12-24, #3775): one in a Docker volume that nothing running uses. A
  rehearsal had left a whole copy of the deploy's database there, with eight held-out plays in it. It isn't searched,
  because Postgres stores a longer value compressed. The suites' sweep names it as well.
- **It prints places and counts, never a match.**
- **The suites' sweep shares its matcher.** It now reads a file of any size, where it left out one over 50 MB. It names a
  file or a folder it may not read, where it counted a file as skipped and passed over a folder in silence.
- **The push and release text scans** read a play's scenario for the first two kinds of value.
- **The refusals are read on a running deploy** (the design's §5, item 3) with `scripts/dev/heldout_refusals.py`, once as
  each identity that builds. It tries each way to a held-out play and names any that wasn't refused. What it asks to change
  names nothing that exists. It keeps the answer of each read route that the play's ids can fill, for the search to read,
  and lists the routes they can't.

**The evidence,** read on the running deploy on 2026-12-23. Nothing was written there but the audit log's own line for each
request.
- **Why a short value needs its place:** the squad has had 104 different scenarios played, with 222 expected values. 139 are
  `true` or `false`, 64 are texts of six characters or more, 14 are shorter values, and 5 are a change from an earlier
  reading.
- **An invented scenario** was in none of 41 places. The search took 55 seconds.
- **One of the squad's own played scenarios** was found in 151 places. Its counts were the database's own in the 12
  comparisons made, and in the newest backup they were the live database's in all 11 tables that hold it.
- **The supervisor's account** was refused each of the 11 ways to a held-out play. 55 of the deploy's 91 read routes were
  read under it.

**What it doesn't show.** No held-out play has run on the deploy yet, so the first search after one is the acceptance's own.
A picture isn't read: a play's screenshots are in its evidence and leave the queue with what it found (§10aj). Neither are
the message queue and the cache, which a held-out play doesn't pass through.

**What remains of #3534:** the search on the deploy, for the invented scenario and for the real set; the text scan under
the reviewing identity (with #3538 and #3547); the lanes' copies of the material; and a holder for the role.

**Who ruled.** The Spark lane, in building the design the owner approved.
