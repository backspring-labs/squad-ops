---
sip_uid: '17960878491057496'
sip_number: null
title: Execution Mechanics Port
status: proposed
author: jladd
approver: null
created_at: '2026-12-01T00:00:00Z'
updated_at: '2026-12-01T00:00:00Z'
original_filename: SIP-Execution-Mechanics-Port.md
---

# SIP: Execution Mechanics Port

**Status:** Proposed (revision 2, 2026-12-01, for the owner's review; revision 1 was drafted 2026-11-30 at the
owner's request)
**Revision 2 changed,** after a line-by-line check of revision 1 against the repository:
- §2.4 quotes the qualification's final readings, where revision 1 quoted provisional ones;
- §1 and §3.4 say plainly what the pipeline gains under today's two-lane recipe;
- §3.5 adds a sixth question to the trial, about the Prefect SDK in the runtime's image;
- §7 places Part D in 2.12, since a new adapter is a feature;
- §2.2's first row, a mislabelled reference to SIP-0086, and several line references are corrected.
**Target:** the executor's size ratchet in 2.11 (#3542). Every other part is deferred to 3.x, by the owner's
ruling of 2026-12-10 (the 2.11 plan's D6). §7's recommendation is what this draft proposed before that ruling, and
it is kept as the draft's reasoning.
**The ruling (2026-12-10).** The 2.11 plan is the last release the lanes lead, and the owner ruled on this proposal
in it:
- **Taken in 2.11:** the size ratchet on `dispatched_flow_executor.py` (§3.6), and nothing else.
- **Deferred to 3.x:** the dependency edges, the Prefect trial, the port and its adapters, the dev/QA pipeline and
  concurrent build items.
- **This document merges as proposed, and isn't accepted.** It is kept as architectural context for whoever
  plans 3.x: the reading of the executor (§2), the design (§3) and the reasons. No lane writes 3.x's plan, so
  nothing here places a part in a 3.x release.
**Authors:** jladd, drafted by the Spark lane

**The owner's direction (2026-11-30, in the Spark session).** This draft starts from four of the
owner's messages:
- "maybe spawning agent works in parallel for an agents tasks to be worked";
- "I'd also like the qa agent testing dev items as they are complete so the dev agent says you can
  start testing this feature while it starts working on the next item. Qa and dev then are on parallel
  tracks";
- "Can prefect be used as the execution substrate without making squad ops fully dependent on prefect.
  Could it be a pluggable adapter";
- on the task dependency graph Prefect can draw: "That dependency graph is exactly what I was hoping
  for".

## Intake check

Checked against `sips/PORTFOLIO.md` before this draft was recorded (CLAUDE.md, "SIP System"). The read
covered §1, §2, §3's clusters 8 and 9, and the intake log, plus the SIPs named below.

- **Overlaps:**
  - **SIP-0079 (implemented), §4.2.** §4.2 adopted a boundary from
    `docs/ideas/IDEA-prefect-cycle-event-bus-boundary.md`: **Prefect** "manages execution topology,
    retries, timeouts, cancellation, and durable flow state", and **SquadOps** manages the meaning. That
    boundary was never built (§2.1).
    - **The boundary:** this SIP builds §4.2's split with one narrowing. A **port** owns the mechanics,
      and Prefect is one adapter behind it, not a dependency.
    - **What SIP-0079 keeps:** the correction protocol, recovery strategy and append-only plan evolution
      (§4.4).
    - **Recorded in SIP-0079** by its amendment §19, in this PR.
  - **SIP-0097 (implemented), the executor's decomposition.** SIP-0097 set a residual of about 1,100
    lines and the rule that it "must shrink monotonically, never grow". The file is now 6,047 lines
    (§2.2).
    - **The boundary:** this SIP takes the run mechanics out of the executor (§3.2). The domain concerns
      that grew back stay SIP-0097's pattern, each moving to a collaborator named for it (§3.6).
    - **Recorded in SIP-0097** by its amendment §15, in this PR.
  - **SIP-0091 (accepted, deferred to 3.x), Temporal for Duty mode's durability.** Portfolio cluster 8
    already names "three workflow engines in play".
    - **The boundary:** SIP-0091 is a duty's long-lived timers, schedules and signals across cycles.
      This SIP is the mechanics *inside one run*.
    - **They meet at 3.0:** SIP-0091's engine is re-decided at 3.0's plan. This SIP's Prefect adapter,
      if built, is evidence for that decision, not a pre-emption of it.
    - **Recorded in SIP-0091** by a boundary note, in this PR.
  - **SIP-0109 (accepted), §9.3 "one owner of the Spark at a time".** No change.
    - Concurrent calls inside one run happen under the squad's ownership of the box.
    - The quiet-box check reads engines and GPU processes, not call counts, so it reads the same.
    - Two squads at once is **not** this SIP (§5).
  - **SIP-0096 (implemented), verification evidence integrity.** The fan-out path's evidence gap was
    closed by #1148, "before anyone reaches for parallelism"
    (the #1148 note in `src/squadops/execution/dispatched_flow_executor.py`, `_execute_fan_out`'s evidence path). The pipeline (§3.4) records per-item
    evidence through the same seam. The verdict-bearing reading stays the final full-suite pass on the
    finished tree.
  - **SIP-0086 (implemented), build decomposition.** This SIP's Part F (independent items concurrently)
    reads the plan's `depends_on_focus` links (`src/squadops/capabilities/handlers/_plan_merger.py`). It doesn't
    change how they're authored.
  - **The 2.10 plan** keeps "parallel orchestration" outside 2.10 (`docs/plans/2-10-0-plan.md`, "Kept
    outside 2.10").
    Nothing here asks to change that. Part A (§3.1) is observability, not orchestration.
- **Conflicts:** none found. §4.2 of SIP-0079 is narrowed, not contradicted: the port keeps Prefect
  where §4.2 put it, while making it replaceable.

The same finding goes into the portfolio's §2 table, §3 (cluster 8) and the intake log.

## Delivery ledger (current as of 2026-12-10, the 2.11 plan's adoption)

One row per part that ships separately. Statuses: *shipped*, *placed*, *unplaced*, *dropped* or
*deferred to N.x (ruled <date>)* (CLAUDE.md, "SIP System").

| part | status | where |
|---|---|---|
| A. Dependency edges on today's Prefect tracker (§3.1) | **deferred to 3.x** (ruled 2026-12-10) | the 2.11 plan's D6 |
| B. The trial: one real run's graph on Prefect 3 (§3.5) | **deferred to 3.x** (ruled 2026-12-10) | the 2.11 plan's D6 |
| C. The port, the in-process adapter, and the mechanics out of the executor (§3.2, §3.3) | **deferred to 3.x** (ruled 2026-12-10) | the 2.11 plan's D6 |
| D. The Prefect adapter and the contract suite (§3.3) | **deferred to 3.x** (ruled 2026-12-10) | the 2.11 plan's D6 |
| E. The dev/QA pipeline (§3.4) | **deferred to 3.x** (ruled 2026-12-10) | the 2.11 plan's D6 |
| F. Independent build items concurrently (§3.4) | **deferred to 3.x** (ruled 2026-12-10) | the 2.11 plan's D6 |
| G. The size ratchet on the executor (§3.6) | **shipped**: a test that holds the executor's code lines exactly (SIP-0097 §16) | 2.11, PR #3587, closes #3542 |

**What closes this SIP:** G shipped, and then A, C and E shipped. B shipped as a record (its verdict
decides D). D shipped or dropped by an amendment that cites B. F shipped or dropped. A to F wait for a
3.x plan to place them.

## 1. Summary

SquadOps runs every task of a cycle in one chain:
- QA starts only after every item is built;
- a squad sends the engine one call at a time, though the engine serves two (§2.4);
- the run's own engine (dispatch, ordering, timeouts, cancellation, restart checkpoints) is
  hand-maintained inside a 6,047-line executor;
- Prefect, already in the stack, is used only to display what already happened.

This SIP adds an **execution-mechanics port**, a task-graph runner:
- **What it does:** submit a task with its dependencies and a concurrency tag, await it, and cancel the
  run.
- **Two first-class adapters:** an in-process runner (the default, with no Prefect needed) and a Prefect
  runner.
- **What stays SquadOps':** the graph's meaning — what an outcome means, when to repair, the evidence,
  the box lease.

On that port it builds the owner's **dev/QA pipeline**: the developer hands each finished item to QA and
starts the next, so the two roles work in parallel. In Prefect's UI the run shows as the dependency
graph it really is.

**What that gains depends on the engine's lanes** (§3.4, point 5). Production's recipe serves two calls
at once, and the second lane is kept for the operator. Until a third lane is qualified, or the
operator's lane is given to the squad (§6, question 3), the pipeline delivers the hand-off order and the
graph, and QA's model calls wait their turn behind the developer's.

## 2. Motivation

### 2.1 Prefect is a display, against the boundary SIP-0079 adopted

- **How it's used:** `adapters/cycles/prefect_workflow_tracker.py` talks to a Prefect 2.x server
  (`docker-compose.yml:74`, `prefecthq/prefect:2.14-python3.11`) over REST. It creates a flow run and
  task runs and sets their states after SquadOps has decided them.
- **No Prefect SDK in the code:** no `@flow`, `@task` or `from prefect` anywhere under `src/` or
  `adapters/`.
- **Every mechanic §4.2 gave Prefect is SquadOps' own:**
  - dispatch over RabbitMQ (`src/squadops/execution/task_dispatcher.py:290`);
  - the per-task timeout (`:163`, `:573`);
  - cancellation (`:498`, `:618`);
  - delivery attempts bounded in Redis (#1977);
  - restart checkpoints and gate polling in the executor.
- **The outcome the IDEA predicted:** it warned that "Prefect could be reduced to a glorified execution
  log". It was.

**Prefect is already optional for display.** `adapters/cycles/noop_workflow_tracker.py` and
`workflow_tracker_factory.py` choose it by configuration. This SIP keeps that property for execution.

### 2.2 The executor regrew past its own decomposition

`src/squadops/execution/dispatched_flow_executor.py` (under `adapters/cycles/` until #1992):

| date | lines |
|---|---|
| SIP-0097 promoted, 2026-07-07 | 1,805, from 3,358 (target about 1,100) |
| 2026-08-15 | 4,106 |
| 2026-09-15 | 4,875 |
| 2026-11-15 | 5,813 |
| 2026-11-30 | 6,047, with 96 methods on the executor class |

**Most of the growth is domain concerns,** not mechanics:
- source delivery and its verification;
- patch acceptance routing;
- scaffold and manifest binding;
- proposals;
- wrap-up evidence;
- correction routing.

**The mechanics are a real but smaller share:** sequencing, fan-out, dispatch, cancellation, restart
checkpoints and gate polling. So the port alone doesn't fix the file. §3.6 says what does.

### 2.3 The work is sequential where it needn't be

- **A strict chain:** an implementation run is define done → develop → assemble (with a builder) → QA
  (`src/squadops/cycles/task_plan.py`: `IMPLEMENTATION_TASK_STEPS`, with `BUILDER_ASSEMBLY_TASK_STEPS`
  when the squad has a builder).
- **One task at a time:** each agent takes one (`prefetch_count=1`,
  `src/squadops/agents/entrypoint.py:623`), with one container per role.
- **A fan-out mode exists but isn't used.** `FlowMode.FAN_OUT_FAN_IN`
  (`src/squadops/cycles/models.py:49`) dispatches a step's tasks at once. No shipped profile uses it,
  and fanned-out tasks would queue again at a single-container role.

### 2.4 The engine has room for a second call

**2.10 Phase 0 qualified production's parallel-2 recipe** on 2026-11-30
(`docs/plans/verification-sets/2-10-phase-0-parallel2-qualification-record.md`). On the same 144 held-out
tasks, on one engine:
- **one stream:** 51.2 tokens/s in aggregate;
- **two streams:** **83.5 tokens/s** in aggregate, 1.63×;
- **what each call pays:** a median 1.21× its time alone, 1.27× at the 90th percentile, and 1.33× to its
  first token;
- **what comes back:** no task's validity was lost at two streams.

Phase 0C's 4- and 8-stream runs say how far it goes beyond two.

**What the second lane serves today:** it's held for the operator, who shares the engine. A squad
that fills both lanes competes with the operator. §3.4's lane cap answers that.

## 3. Design

### 3.1 Part A: dependency edges on today's tracker

**The field:** Prefect's task-run create body takes `task_inputs`, a map from an input name to the
upstream task runs it consumed, and Prefect's UI draws each as an edge. The tracker never sends it.

**The change:**
- `WorkflowTrackerPort.create_task_run` gains the upstream task-run ids;
- the dispatcher passes the run's real predecessors.

**What the graph would show:**
- **The chain:** each step depends on the one before it.
- **Each correction task:** it depends on the task whose failure it repairs.
- **Each retest:** it depends on the repair.

That makes a correction round visible as a branch.

**Not yet verified:**
- the field's exact shape on the 2.14 server's API (`TaskRunResult`, `input_type: "task_run"`);
- whether the UI's graph draws it.

Both are read first, against the running server. If either fails, Part A becomes the first thing Part B
checks on Prefect 3.

Part A changes no execution, so it's hardening, not a feature.

### 3.2 The port

`squadops.ports.cycles.run_mechanics.RunMechanicsPort` (the name is open). It runs a graph of **nodes**
for one run.

| operation | meaning |
|---|---|
| `open(run_id, required: frozenset[Capability])` | start the run's graph. It **refuses** when the adapter lacks a required capability. |
| `submit(node)` | add a node: `node_id`, `depends_on` (node ids), `lane` (a concurrency tag), `timeout_s` and `work` (an awaitable the domain supplies, `TaskDispatcher.dispatch_task`). |
| `completed()` | an async stream of `(node_id, result)` in completion order. |
| `cancel(run_id)` | cancel every pending and running node. Each running node's `work` receives the cancellation. |
| `capabilities()` | what this adapter guarantees (§3.3). |

**The rules:**
1. **Nodes can be added while the graph runs.** A correction appends tasks to the plan (SIP-0079 §4.4).
   `submit` after `open` is ordinary, not a special path.
2. **The port never retries `work`.** A retry decision is SquadOps':
   - mechanical redelivery stays #1977's bounded attempts;
   - semantic retries stay the correction protocol.

   An adapter's own retry setting is zero, so a re-dispatched LLM task is never duplicated by a second
   retry layer.
3. **The ledger is the authority.** The run's Postgres records decide what passed. An adapter's own
   state (Prefect's) is derived from the ledger and never read back to decide an outcome. Where the two
   disagree, the ledger wins and the adapter's view is corrected.
4. **Lane limits are required, not defaulted.** Each lane tag has a limit the run's configuration
   names. The `engine` lane's limit is read against the active deploy record's engine identity (#3340):
   its recipe's `--parallel`, less the lanes reserved for the operator. A run that names no limit
   is refused at `open`.
5. **The meaning stays outside.** The executor builds the graph and interprets each result: routing,
   corrections, evidence, gates. No domain type crosses into an adapter. `work` is opaque to it.

### 3.3 The adapters

| capability | in-process | Prefect |
|---|---|---|
| dependencies and lane limits | yes (asyncio, with a semaphore per lane) | yes (`wait_for`, concurrency limits by tag) |
| timeouts and cancellation | yes | yes |
| `graph_visible` (the dependency graph in a UI) | no | yes |
| `durable_resume` (a run survives a runtime restart) | no, deliberately (#1929, `begin_shutdown`) | possible; **refused for counted runs** until a ruling says how resumed evidence is read |

**Which adapter runs:**
- The **in-process adapter is the default.** Dev, tests and a deployment with no Prefect run it.
- The **Prefect adapter** is chosen by configuration, the way `workflow_tracker_factory.py` and the
  registry provider choose today. That's config-driven selection between two first-class adapters, not
  a flag-gated dual path.
- **Where Prefect is the adapter, the tracker port retires for it,** because Prefect then records the
  run itself. The tracker stays for the in-process adapter (no-op or Prefect display).

**One contract suite runs against both adapters in CI.** It covers ordering, lane limits, cancellation,
refusal on a missing capability, no retry of `work`, and nodes added while the graph runs.
- **Why:** #2031 deleted `adapters/cycles/in_process_flow_executor.py` among "four layers no
  composition root builds".
- **So both adapters are built by a composition root,** and both are held to the same tests, or one
  rots.

### 3.4 Part E: the dev/QA pipeline, and Part F: independent items

**Part E, the owner's parallel tracks.** For an implementation run whose plan has more than one build
item:

```
dev:  [item 1][item 2][item 3]
qa:          [test 1][test 2][test 3]   …then the full suite on the finished tree
```

1. **The hand-off.** When the developer's item *k* is accepted, a QA node for item *k* is submitted,
   depending on it. The developer's next item doesn't wait for QA.
   - **The order:** items are handed off in the plan's dependency order (`depends_on_focus`).
   - **What QA reads:** the accepted workspace at the hand-off, a snapshot. Only the developer writes
     source, so the two never edit the same file.
2. **Per-item QA is development evidence.** The verdict-bearing reading is a **final full-suite pass on
   the finished tree**. A test for item 1 can break once item 2 lands, and only the final pass sees the
   whole product.
3. **The typed-checks table.** CLAUDE.md's rule ("Typed checks") requires a table of every seam that
   evaluates a check and the tree each one sees. Here that's the per-item QA on a partial tree, the
   developer's repair, the verifier, the final pass and the retest. The table, and the outcome on a tree
   lacking a later item's file, are an acceptance criterion (§4).
4. **Repairs arrive mid-stream.** A QA failure on item 1 while the developer is on item 2 submits a
   repair node for item 1, which the developer takes after item 2. The correction protocol gains a
   per-item mode. Its decisions (repair, re-plan, escalate) are unchanged.
5. **The lane cap.** The pipeline makes two concurrent engine calls, one per role. Under today's
   parallel-2 recipe that takes both lanes, so the pipeline either:
   - needs a recipe with a third lane (Phase 0C's evidence), or
   - runs with the `engine` lane at 1 and gains only the hand-off ordering.

   Rule 4 of §3.2 makes this a configuration the run states, never a silent contention with the operator.
6. **Counted runs stay sequential** until a ruling says how pipelined evidence is read.

**Part F, independent items concurrently.** The developer works build items with no dependency link
between them and no file in common at the same time, up to the lane cap. This needs the developer's
container to take more than one task (`prefetch_count`), or a handler that splits one task. It's placed
after Phase 0C's readings and Part E's experience, since its collisions (shared interfaces, shared
files) are harder than Part E's.

### 3.5 Part B: the trial before the Prefect adapter

A time-boxed branch, not merged. One real implementation run's graph runs on Prefect 3 through a
prototype of the port, dispatching to the real agents over RabbitMQ. Its record answers six questions:

1. Do dispatch and await work with the agents unchanged? §3.2's `work` is an awaitable the runtime supplies,
   so the prototype runs the graph inside the runtime's own process, reporting to the Prefect server. No
   Prefect worker is introduced.
2. Does a cancellation reach a running agent's task?
3. Is a dispatch never duplicated, with the adapter's retries at zero and a forced mechanical failure?
4. Does the ledger stay the authority? A disagreement is injected and the ledger's outcome stands.
5. Does the UI draw the graph, with corrections as branches?
6. Does the Prefect 3 SDK install into the runtime's image beside its locked dependencies
   (`requirements/api.lock`) without moving a pinned package, and what does it add to the image? Today no
   Prefect package is installed anywhere: the tracker speaks REST.

**The decision:**
- **All six pass:** Part D is built.
- **Any fails:** an amendment records it, Part D is dropped or re-scoped, and the in-process adapter
  still delivers Parts C, E and F.

The upgrade from the 2.14 server to Prefect 3 is part of D, not of B.

### 3.6 The executor's size

- **A ratchet:** `dispatched_flow_executor.py` gets a size ratchet in CI, like
  `scripts/dev/mypy_ratchet.py`. It can't grow past its size when the ratchet lands, and the ratchet
  tightens as code leaves. It ships ahead of this SIP, as SIP-0097 §15 records.
- **Part C takes the mechanics out:** sequencing, fan-out, dispatch ordering, cancellation of unstarted
  tasks, restart checkpoints and gate polling (`_execute_sequential`, `_execute_task`,
  `_cancel_unstarted`, `_emergency_restart` and the checkpoint restores).
- **The domain concerns leave by SIP-0097's own pattern,** each to a module named for it, beside
  `correction_runner.py` and `patch_acceptance.py`. Part C lists them with their target modules. Each
  move is behaviour-preserving, one PR per concern, under SIP-0097 §7's rules.

## 4. Acceptance criteria

1. **Part A:** a run with one correction round shows, in Prefect's UI, the correction depending on the
   failed task and the retest on the correction. A wiring test enters at the dispatcher and asserts the
   upstream ids that reach the tracker.
2. **Part C:**
   - the executor holds no sequencing, dispatch-ordering, cancellation or checkpoint code;
   - the in-process adapter passes the contract suite;
   - a full regression and a replay of a recorded implementation run read the same as before the move;
   - the ratchet records the executor's new size.
3. **Part D:** the Prefect adapter passes the same contract suite in CI. A live run on it records the
   same ledger as on the in-process adapter.
4. **Part E:**
   - the typed-checks table is in the PR;
   - a run with three build items shows QA on item 1 while the developer is on item 2, in the ledger and
     in the graph;
   - the final full-suite pass carries the verdict;
   - an injected QA failure on item 1 is repaired after item 2 without losing item 2's work;
   - a run that names no lane limit is refused.
5. **Every part:** no run, counted or not, records a different verdict for the same work because of
   which adapter ran it.

## 5. Not in scope

- **Two squads at once.** It needs a lease per lane rather than per box (SIP-0109 §9.3) and a second
  set of agent containers. It's a separate decision after Phase 0C.
- **Campaign-level orchestration:** gates waiting on a human, escalations, multi-day Campaigns. These
  stay SIP-0109's. The port is one run's mechanics.
- **Duty mode's durability:** SIP-0091.
- **Moving any decision into Prefect:** what an outcome means, the evidence, the box lease.

## 6. Open questions for the owner

1. **The placement:** §7's recommendation, or otherwise.
2. **Part A in 2.10 as hardening.** It changes no execution, and the 2.10 plan keeps parallel
   orchestration out (`docs/plans/2-10-0-plan.md`, "Kept outside 2.10"), which Part A isn't.
3. **The pipeline's lane:** a third engine lane (a Phase 0C question), or the pipeline yielding to the
   operator by a priority rule.
4. **Durable resume:** wanted at all, given #1929's deliberate choice. If wanted, for which runs.

## 7. Recommended placement

| part | release | why |
|---|---|---|
| A | 2.10, as hardening | no execution change; the owner wants the graph |
| B | 2.11, first | its verdict decides D before C's port shape is frozen |
| C | 2.11 | a large structural refactor: odd releases exist for this (CLAUDE.md, "Versioning") |
| D | 2.12, if B's verdict builds it | a new adapter is a feature, and an odd release is feature-free (CLAUDE.md, "Versioning") |
| E | 2.12 | a feature, so an even release, built on C's seams rather than added to the executor |
| F | after E, on Phase 0C's evidence | |

## 8. Post-acceptance amendments

None yet.
