# 3.0 context: persistent runtime modes

**What this is.** Context for the 3.0 plan, written by the development lanes on 2026-12-23 for #3543, as the 2.11 plan's
§11 asks. It says what exists, what constrains it, what works, what is missing and what nobody has decided. It isn't a
design: it recommends nothing, orders nothing and places nothing in a release. The five pillars are a proposal and "not a
ratified scope", and the 3.0 plan is the work of the team that starts that line.

**How it was made.** It was read from the code, the SIPs, the records and the issues at main `0d5bfe029`. Line numbers hold
at that commit: `git show 0d5bfe029:<path>`. Nothing was run unless a line says so. The other four documents and the list
of what 3.0 inherits are in `docs/plans/3-0-context.md`.

**Four words.** A *mode* is an agent's posture. An *assignment* is a duty window that may claim an agent. A *lease*, or
focus lease, says who owns an agent's attention. An *activity* is the record of what an agent is doing now.

**Paths.** A short file name is one an earlier line gives in full. Those of the runtime domain are in
`src/squadops/runtime/`, and `main.py` is `src/squadops/api/runtime/main.py`. A bare number in parentheses is a line of the
file or SIP named last.

**In short:**

1. **An agent has a mode:** `duty`, `cycle` or `ambient`. Modes, duty windows, leases and activities are kept in
   Postgres. One component writes the mode, and a scheduler opens and closes the windows.
2. **Opening a window changes two fields and nothing else.** No code gives an agent work because it is on duty, or
   ambient.
3. **An agent works only when a message reaches its queue or its chat server.** It holds no database, and it can't read
   its own mode.
4. **A hard window keeps a new run off its agents.** One that opens during a cycle takes the agent at once, and the run
   isn't told (#3687).
5. **Built, and called by nothing:** embodiment's first phase, the budgets and the rule for what an ambient agent may do.
6. **Deferred to 3.x:** duty's durable engine, duty work and the rest of embodiment. The choice of engine is open again.

## 1. What exists today

### 1.1 Components
- **`src/squadops/runtime/`** is the domain, on ports only. `models.py` holds the mode (24), an agent's state (30–46), the window (68–80), the assignment (84–115), the lease (205–228) and the activity (301–337).
- **`runtime/coordinator.py`** is the only writer of the mode (5–7). **`runtime/scheduler.py`** is a poll loop that asks the coordinator to open and close windows (1–25, 208–214).
- **`runtime/recruitment.py`** keeps a cycle off an agent in or near a hard window (46–86). **`runtime/admission.py`** takes a run's agents into `cycle` (65–110) and returns them to `ambient` (113–141). **`focus_reaper.py`** and **`activity_reaper.py`** clear the rows a dead or cancelled run left.
- **`runtime/policy.py`, `budgets.py`, `embodiment.py`, `embodiment_coordinator.py`** are built, and no production code calls them (§5.3).
- **`src/squadops/ports/runtime/`** and **`adapters/persistence/runtime/`** are the ports and their Postgres adapters. **`adapters/events/runtime_event_publisher.py`** writes mode, lease and activity events as log lines, and nowhere else.
- **The runtime API** (`src/squadops/api/runtime/`): `scheduler_bootstrap.py` builds the one coordinator (45–84) and the scheduler (87–142). `startup_reaps.py` sweeps at each start. `health_checker.py` copies heartbeats into the state row (414–436) and marks silent agents offline (451–500).
- **The agent process** (`src/squadops/agents/entrypoint.py`) is given no database and no runtime-state port (474–700), and no agent code asks for its own mode.

### 1.2 How a duty window opens and closes
1. `POST /api/v1/assignments`, or `squadops assignment create`, writes one row (`src/squadops/api/routes/assignments.py:218–231`; `src/squadops/cli/commands/assignment.py:102, 173`). Nothing else creates one.
2. At each poll the scheduler reads the active assignments and passes over any that isn't `duty` (`scheduler.py:88–90`).
3. For an active window it asks for `duty`. The assignment is the owner, and the window's start is the key that stops a repeat (136–145).
4. A window seen later than one poll plus two seconds follows its missed-window policy (48–51, 72–77, 147–156).
5. The coordinator refuses a request with no reason code, an unknown mode, an offline agent asked into duty, or a lease another owner holds (`coordinator.py:201, 235–263, 491–502`).
6. In one transaction it takes the lease, ends an activity of another mode and writes the state (311–336). It changes two fields, `mode` and `current_assignment_ref` (306–310).
7. When the window ends, the scheduler asks for `ambient` (158–167). A second pass closes windows that already left the active list (94–100; #226).

**Nothing else follows an open window.** No message goes to the agent, no activity starts and no task is made (`scheduler.py` and `coordinator.py`, read in full).

### 1.3 How a cycle takes agents
1. A run waits for the box (`src/squadops/execution/run_admission.py:58–110`).
2. It checks its agents against hard windows at that moment, then asks for `cycle` for each, as owner `run_id` (137–173).
3. A refusal pauses the run (`src/squadops/execution/execution_errors.py:37–48`; `src/squadops/execution/run_completion.py:109–123`). Only the resume route (`src/squadops/api/routes/cycles/runs.py:692`) or its command restarts it. A Campaign isn't told, because a pause isn't an ending (`src/squadops/campaigns/progress.py:179–181, 796–803`).
4. The runtime API, not the agent, opens and ends one activity per task (`src/squadops/execution/task_dispatcher.py:420–468`). It is the only caller that starts one.
5. When the run ends, each agent it took goes to `ambient` (`run_admission.py:175–198`; `admission.py:113–141`).

### 1.4 How work reaches an agent
| way | path | what it leaves |
|---|---|---|
| A cycle's task | `comms.task` on `{agent}_comms`, from `task_dispatcher.py:566–604` | a lease, an activity, the run's rows |
| A lesson's replay (#3205) | the same queue, from the runtime API outside any run: `src/squadops/execution/replay_runner.py:153–171`, `main.py:1128–1144` | a `memory_replays` row |
| A chat turn | HTTP to a server inside the agent process: `src/squadops/api/routes/chat/routes.py:172–249`, `adapters/comms/a2a_server.py:120–142` | `chat_sessions` and `chat_messages` rows |

- A replay and a chat turn take no lease, change no mode and open no activity. A replay puts its own id in the envelope's `cycle_id` (`replay_runner.py:160`).
- Only the communications role has chat on (`agents/instances/instances.yaml:97`). A chat turn runs beside the queue's consumer. Chat can't start a cycle or a task (SIP-0085, non-goal 3, line 43).
- The queue also accepts `comms.chat` (`entrypoint.py:826`). Nothing sends it.

### 1.5 Tables
| table | migration | note |
|---|---|---|
| `agent_runtime_state` | 1100 | one row per agent. Nothing writes `focus`, `interruptibility` or `current_runtime_activity_id` after their defaults, and the state route answers the current activity from its own table (#3682) |
| `agent_assignments` | 1110 | one absolute window per row, no recurrence |
| `focus_leases` | 1120 | one active per agent, by unique index (39–40) |
| `runtime_activities` | 1130 | one active per agent, by unique index (48–50); source kinds 26–28 |
| `embodiments` | 1140 | one active per agent (41–43); nothing writes it |
| `agent_status` | `infra/init.sql`, 1150, 1160–1162 | heartbeat telemetry |
| `run_checkpoints` | 005, 1020 | keyed to a run |
| `memory_replays` | 1795 | a replay's request, state and records |
| `chat_sessions`, `chat_messages`, `chat_exposures` | 006, 1781 | chat, with no cycle or run |
| `box_lease`, `box_lease_log` | 1690, 2005 | one lease row for the box |

Ended leases and activities stay as rows. No table holds a mode's history, a duty log, a skipped window or a budget.

### 1.6 Routes, commands, configuration, prompts, console
- **Assignments:** `GET /api/v1/agents/{agent_id}/assignments`, `GET /api/v1/assignments/{id}`, `POST /api/v1/assignments` (`assignments.py:192, 204, 218`). Creating one asks for `admin:write`, and reading for `agents:read` (#3679). The create is marked "EXPERIMENTAL/INTERNAL" (121, 225). Posting an existing id updates it, `active` included (`adapters/persistence/runtime/assignments_postgres.py:102–146`).
- **Reads, with no login:** `/health/agents`, `/health/agents/status/{id}`, `/health/agents/{id}/runtime-state`, `/health/agents/{id}/activity` (`src/squadops/api/routes/platform_health.py:137, 144, 207, 228`). The heartbeat is `POST /api/v1/agents/status` (`src/squadops/api/routes/agent_status.py:81`).
- **Commands:** `squadops agent state`, `agent activity` (`src/squadops/cli/commands/agent.py:29, 57`); `assignment list`, `show`, `create` (`assignment.py:35, 77, 102`). No route or command changes a mode, recalls an assignment or deletes one.
- **Configuration:** `runtime.scheduler.enabled` (default false) and `poll_interval_seconds` (30) (`src/squadops/config/schema.py:900–928`). Compose sets `true` and 10 (`docker-compose.yml:270–274`), so a compose deploy runs the scheduler.
- **Prompts:** no prompt asset mentions duty or ambient (search of `src/squadops/prompts`, `config`, `agents`). **Console:** the agents page shows the mode as a chip (`console/continuum-plugins/squadops.agents/ui/src/AgentsStatus.svelte:52–57`). There is no duty view.

### 1.7 The box, and the engine a cycle runs on
- The box has one lease row. Its holder is the squad, a Campaign's supervisor, or the operator for its own inference (`src/squadops/campaigns/box.py:37–41`). The last two leases expire (44–61). The operator can't take it while a run is in flight or a Campaign is live (346–353).
- The lease refuses a cycle's launch and a run's start, and nothing else (154–170; `run_admission.py:58–110`). Chat, replays and the duty scheduler don't read it (for replays, SIP-0110 §5av, 4085–4086).
- A launch also needs a quiet box: every loaded model is one the deploy record declares. An engine busy with declared models is quiet (90–96, 110–129; SIP-0109 §24cu).
- A run's mechanics live in the runtime API's process. Prefect is a display: "Execution never blocks on Prefect failures" (`adapters/cycles/prefect_workflow_tracker.py:1–8`).
- A run's durable state is its rows and checkpoints. A Campaign's is a Postgres control log, a launch outbox and a sweep (SIP-0091:33).
- After a restart, a Campaign's interrupted run is taken up from its checkpoint (`src/squadops/api/campaign_launch.py:608–622`). A run outside a Campaign keeps its status (`focus_reaper.py:122–125`). A replay ends `interrupted` (`main.py:725–727`).
- The runtime API's timers are loops in its process: agent health 45 s (`schema.py:1025–1027`), the duty scheduler, Campaigns 60 s (`main.py:1218–1271`), memory 300 s (1172–1196). Nothing imports Temporal.

### 1.8 Memory, and who may write it
- An agent process holds no store (`src/squadops/agents/base.py:28–51`; `docs/architecture/overview.md:46–47`). The runtime API assembles what a chat turn is given (`src/squadops/api/routes/chat/context.py:36–112`), and the agent shows it (`adapters/comms/chat_executor.py:9–12`).
- A record is a note, a preference or an instruction, for a user, a project or a task (`src/squadops/memory/records.py:35–57`). There is no agent scope.
- A write needs the owner's own identity, or a memory, cycle or Campaign scope (`records.py:297–326`). The agents' role holds none of these (`src/squadops/auth/models.py:171–176`).
- A lesson's recall names a cycle or a Campaign. One that names neither is answered as failed (`src/squadops/memory/recall.py:21–34`).

### 1.9 What assumes an agent is idle between tasks
**In the agent process**
- It consumes one delivery at a time, then waits for shutdown (`entrypoint.py:622–625, 702–753`; `adapters/comms/rabbitmq.py:429–433`). It has no work loop of its own.
- It knows `comms.task` and `comms.chat`, and drops any other action (`entrypoint.py:822–832`). It tracks one running task (137–180). Its control queue carries one notice, a cancelled run (`src/squadops/comms/run_cancellation.py:21–24`).
- It reports `STARTING` and `READY`, never `WORKING`, and names no current task (`entrypoint.py:246, 322, 1349–1367`).
- The hooks on `BaseAgent` are for start, stop, cycles and pulses (`base.py:175–231`). Nothing in `src/` or `adapters/` calls them or subclasses it.
- All agents share one service identity (`docker-compose.yml:325, 387`; #326). Its role holds `agents:write` and `operations:request` (`auth/models.py:171–176`), and creating a cycle needs `cycles:write` (`src/squadops/api/routes/cycles/cycles.py:1037`).

**In the runtime API**
- A task envelope requires a `cycle_id` and a `pulse_id` (`src/squadops/tasks/models.py:47–52`), and a handler's context a `cycle_id` (`src/squadops/capabilities/handlers/context.py:43–47`).
- The dispatcher reads neither the mode nor the lease before it sends (`task_dispatcher.py:291–418`). It waits one configured bound for every task's reply (671–691; `schema.py:947–955`).
- Starting an activity ends any other active one of that agent (`adapters/persistence/runtime/activity_postgres.py:105–146`).
- Each start ends every active activity, "a duty/ambient row" with no cycle included (`startup_reaps.py:152–177`). An agent's duty mode and lease are left (`focus_reaper.py:45–48, 77–79`).
- A run's end sends its agents to `ambient`, never back to a duty they left (`admission.py:113–141`).

**Around them**
- An engine switch counts runs, open Campaigns, a box lease and replays as work. It doesn't count duty or chat (`scripts/dev/ops/engine_switch.py:212–237`).
- The verification driver won't launch while any focus lease is held (`scripts/dev/verification_set_driver.py:1280–1282`), so a duty lease would refuse it.
- `squadops agent state` says "busy" while an activity is open (#3682), and else "idle". An agent doing only a chat turn, a replay or a duty window opens none, so it reads "idle", and the activity route answers 404 (`platform_health.py:232`).
- The broker adapter has no delay and no priority (`rabbitmq.py:595–610`), so the queue can hold no timer and no ranking.

## 2. Constraints

### 2.1 Held by tests
- The runtime layer imports no adapter, CLI or event bridge, and handlers and the CLI import no runtime persistence: `tests/unit/architecture/test_forbidden_imports.py:61, 82, 95, 117, 134`. Only composition roots import adapters: 180.
- The scheduler never writes state, and opens a window once: `tests/unit/runtime/test_scheduler.py:199, 357`.
- A transition needs a reason code, and an offline agent can't enter duty: `tests/unit/runtime/test_coordinator.py:171, 151`. A failed mode write rolls the lease and activity back: `tests/integration/runtime/test_coordinator_transaction_integration.py:85`.
- Duty takes the lease from a cycle: `tests/unit/runtime/test_coordinator_with_lease.py:246`. Another owner can neither share nor release a lease: 431, 478, 297, 323.
- A hard window refuses recruitment from its reserve buffer on, and a soft one doesn't: `tests/unit/runtime/test_recruitment.py:56, 67, 97`.
- The sweeps leave duty leases and duty agents alone: `tests/unit/runtime/test_focus_reaper.py:228, 479`. Startup ends an activity with no cycle: `tests/unit/api/test_startup_reaps.py:252`.
- The ambient rule fails closed: `tests/unit/runtime/test_ambient_policy.py:75, 88`. No agent mounts a memory store: `tests/unit/architecture/test_agent_memory_volumes.py:96`. A task type is declared in one module: `tests/unit/architecture/test_task_type_literals_live_at_the_boundary.py:59, 73`.
- Every route is in a lane, and `/health` is read-only: `tests/unit/api/test_route_lanes.py:126, 145`. Every accepted SIP keeps a ledger, and a placed part has an open issue: `tests/unit/architecture/test_sip_ledgers.py:75, 101`.

### 2.2 Ruled by the owner
- Runtime modes and duty work are 3.x, placed by 3.0's plan (2026-10-04): `sips/PORTFOLIO.md` Q7, Q8 (160–161); `docs/ROADMAP.md:1210, 1231`.
- The engine behind durable duty is decided again at 3.0's plan: SIP-0091's ledger (26–33).
- The pillars are "not a ratified scope": `docs/plans/2-11-0-plan.md` §11 (589).
- One owner of the box at a time: SIP-0109 §9.3 (487–504), §24dw (7120–7179). A busy engine with declared models is quiet: §24cu (5710–5730).
- Chat beyond the communications role isn't required: Q28 (`PORTFOLIO.md:201`). Conversations don't expire by themselves: Q29 (202). Comms delivery is split, its duty-gated parts to 3.x: Q9 (162).

### 2.3 Set by an accepted SIP or its plan
- Three modes, one at a time. Talking to an agent isn't a fourth: SIP-0088 (99–107, 210–213).
- Mode, assignment, lease, activity, embodiment and durability stay separate concepts: SIP-0088 (64–77).
- The package does not introduce "always-on autonomous entities": SIP-0088 (48). A cycle isn't a service loop, duty isn't a generic background task runner, and ambient isn't unsupervised autonomy: it does nothing irreversible without a lease and an activity (128–130; `policy.py:75–89`).
- One writer of the mode (D16), heartbeats don't write it (D17), the scheduler only asks (D21), one active activity (D9), no queued lease (D20), one transaction (D25): `docs/plans/SIP-0089-agent-runtime-state-plan.md:174–190`.
- Health is `runtime_status` and posture is `mode`: `docs/agent-runtime-status-model.md:21–46`.
- A Campaign never holds agents between cycles and adds no mode: SIP-0109 (278), §12 (660–669).
- An agent writes no lesson (SIP-0110 §A.7, 5266), and a memory born in duty or ambient stays a candidate until promoted (§6, 4323–4334).
- Admission pauses a run and never fails it: `docs/architecture/defended-bespoke-decisions.md` §55 (586–592).
- Migrations 1200–1299 are reserved for SIP-0090 and 1300–1399 for SIP-0091: `infra/migrations/README.md:16–17`.
- "an agent is a serial actor by design", one delivery at a time: `sips/proposed/SIP-Agent-Comms-Delivery-Guarantees.md` §6 (238), a proposal. Its duty gate: implemented "before any squad does paid external duty/Campaign work over this transport" (19).

## 3. Dependencies
**This depends on:**
- Postgres. Without a pool there is no coordinator, scheduler or guard (`scheduler_bootstrap.py:58–59, 109–111`; `main.py:667–703`).
- One runtime API process. There is no leader election (`scheduler_bootstrap.py:24–29`; `docker-compose.yml:270–272`).
- Heartbeats, every 30 s and stale after 90 s (`src/squadops/agents/readiness.py:29`; `schema.py:1022–1024`). RabbitMQ and the model engine, for any work an agent does. A restart keeps what waits in RabbitMQ. A container that is made again, for a new password or image, starts empty (#3781).

**What depends on it:**
- Every run's admission and release, Campaigns' runs included (`run_admission.py:137–198`; SIP-0109 §12).
- Cancelling a run: the agents to tell are found by open activity and lease (`src/squadops/api/routes/cycles/cancellation.py:121–150`).
- The agent list, the console's agents page and the verification driver's preflight (§1.6, §1.9).
- The designs built on it: SIP-0090, SIP-0091, the Embodiment Runtime, the Duty ledger, the console's duty view, SIP-0110 §6.

## 4. What works today, with its evidence
- **State, windows, leases and activities:** v1.1.0 (2026-06-28), PRs #147, #221, #235, #248. Recruitment through the coordinator and one transaction: v1.2.0, PRs #287 (#233), #293 (#244).
- **A window opens and closes:** live on the development stack, PR #227 (2026-06-27), which also fixed #226. Under the default policy no window opened until PR #273 (#272, v1.1.1).
- **A hard window pauses a run, and a resume completes it:** live 2026-07-07, `cyc_5134f354acca`, `run_748a4aa88329` (#258), after PR #343.
- **Two runs can't share an agent:** v1.3.1, PR #363 (#288). **An offline agent is seen:** PR #228 (#159). **Mode and health on the agent list:** v1.1.1 (#230, #231).
- **Leases, modes and activities are cleared on cancel, at a run's end and at start:** v1.4.1 (PR #676) and v1.4.3 (PRs #704, #705, #711, #713). Live: a cancel released 5 leases within 15 s (`cyc_df79b68c94b3`), and a full cycle released 9 of 9 (`cyc_c3413e8ed3c3`): `docs/ROADMAP.md:777–778`.
- **A failed delivery is retried within a bound, then set aside:** 2.3.0, PRs #2324 (#1977), #2334 (#2333).
- **Agent work outside any run:** a lesson's replay, live 2026-12-04, `rpl_fbf562297e124502`, 1 minute 57 seconds: SIP-0110 §5az (4203–4230).
- **Chat with project memory:** 2.4.0 (#2180). A chat turn leaves the box quiet: #2676, PR #2679. **The operator's box lease:** 2.8.0, PRs #3099, #3100 (#2287): SIP-0109 §24dw, §24dx.
- **Embodiment Phase 1:** v1.2.0, PRs #312, #317. Tests only: nothing constructs it in a deploy (SIP-0090 §18a, 451–458).

## 5. Known deficiencies

### 5.1 Issues
- **#3687** A duty window that opens during a cycle takes the agent at once, and the run isn't told. No other open issue's title names duty, ambient, a runtime activity or a focus lease (2026-12-22), and none carries the label of SIP-0085, 0088, 0089, 0090 or 0091.
- Open and nearby: #3543 "The 3.0 backlog's context: one document per pillar…"; #3532 "An approved revision is deployed and rolled back by an authorized route that isn't a shell…". #3568, closed on 2026-12-23: a Campaign whose cycle is cancelled from outside now stops, names who cancelled, and waits for its owner (SIP-0109 §24fg).

### 5.2 What comments and documents say is missing
- "In v1.1 this gate has **no real callers**" (`policy.py:11`). `LeaseQueued` is "deliberately absent" (`models.py:269–270`).
- Repeat keys are in memory: "durable persistence is a refinement for the SIP-0091 Temporal adapter" (`coordinator.py:185–187`).
- "ambient/duty-handler activities are not yet instrumented" (`CHANGELOG.md:5404–5405`).
- "nothing hands a duty agent a request or returns its answer" (`docs/ideas/IDEA-Reselling-Squad-Back-Office.md:189–192`).

### 5.3 What the code shows is missing
- **No handler.** `duty_handler`, `ambient_observation` and `embodied_action` appear only in `models.py:280` and migration 1130 (27).
- **Seams no production code calls:** `AmbientPolicy`, `EmbodimentCoordinator`, `PostgresEmbodimentState`, the budgets, `renew_lease`, `list_claimable_windows`.
- **Fields no decision reads:** an assignment's `priority`, `recall_policy` and `allowed_off_window_modes`; an activity's `can_pause` and `can_abort`. A lease is taken with defaults whatever the assignment says (`coordinator.py:476`; `adapters/persistence/runtime/focus_lease_postgres.py:61–66`).
- **Strictness counts at recruitment only** (`recruitment.py:73`), not when a window opens.
- **Leases don't expire.** Nothing sets `expires_at`, and the current lease is read without it (`focus_lease_postgres.py:186–191`).
- **No recurrence** (`models.py:68–80`), and no row for a skipped window, which is logged again each poll (`scheduler.py:175–191`).
- **No recall and no override.** SIP-0088's `recall_requested` and `operator_override` (256, 259) aren't in `reasons.py`. Setting `active` to false leaves an agent on duty until its window ends (`assignments_postgres.py:59–68, 84–99`).
- **Ambient can't act.** The ambient rule needs a lease (`policy.py:84–89`), and the coordinator never grants an ambient agent one (`coordinator.py:125–131`).

## 6. The SIPs and their ledger rows
| SIP | part | status |
|---|---|---|
| SIP-0088, modes umbrella (accepted) | SIP-0089; SIP-0090 Phase 1 | shipped v1.1.0; v1.2.0 |
| | SIP-0090 Phases 2–4; SIP-0091; acceptance criteria 5–6 | deferred to 3.x (ruled 2026-10-04) |
| | duty and cycle composition (Patterns B, D, E); several embodiments; queued leases | unplaced, deliberately |
| SIP-0089, runtime state (implemented) | the `queued` lease | not built, deferred to 3.x (470–476) |
| SIP-0090, embodiment (accepted) | Phase 1 | shipped v1.2.0 |
| | budget persistence; wiring; Phases 2, 3, 4 | deferred to 3.x |
| SIP-0091, duty durability (accepted) | Phases 1–4 | deferred to 3.x, no code; the engine is reopened |
| SIP-0109, Campaigns (accepted) | reading the GPU's compute processes | unplaced, deliberately (line 127) |
| SIP-0110, memory (accepted) | Phase 2: consolidation and promotion | unplaced (line 80) |
| Agent Embodiment Runtime; Duty Continuity and Handoff Ledger; Edge Deployment Profile (proposed) | all | deferred to 3.x |
| Continuum Runtime Console (proposed) | duty view | deferred to 3.x; the rest partly absorbed |
| Agent Comms Delivery Guarantees (proposed) | §5.1–§5.3 | shipped 2.3.0 (PRs #2323, #2324, #2334) |
| | §5.4 deferred redelivery; §5.5 observability | unplaced, deliberately |
| | duty-gated parts | deferred to 3.x |
| Capability-Backed Agents (proposed) | all but the part split to SIP-0116 | deferred to 3.x |
| Execution Mechanics Port (proposed) | A–F; G, the executor's size ratchet | A–F deferred to 3.x (the 2.11 plan's D6); G shipped in 2.11, PR #3587 (#3542) |
| SIP-0119, Deploy Route (accepted) | the deploy service, with its hold on the box | placed, 2.11, #3532 |

## 7. Overlaps (`sips/PORTFOLIO.md`)
- **Cluster 8 (129), the agent model, runtime and duty:** SIP-0088, 0090, 0091, Capability-Backed Agents, the Embodiment Runtime, the Duty ledger, the console and Edge. "three workflow engines in play (Prefect; Temporal planned; n8n proposed)". Answered by Q7 and Q8 (160–161).
- **Cluster 7 (128), memory:** SIP-0110 owns scopes and lifecycle. The Embodiment Runtime and the Duty ledger defer or become payloads (Q4, 157). **Cluster 12 (133), deployment and transport:** Edge, comms delivery. One registry of remote nodes (Q38, 233).
- **Cluster 19 (140), what an agent is equipped with:** Capability-Backed Agents. Q5 (158): 3.x, its premise corrected first. Q23 (177): it takes a package name of its own.
- **Cluster 20 (141), one run's mechanics:** a duty's durability stays SIP-0091's, and the box lease is unchanged.
- **Rows:** 38–40 (the accepted SIPs), 62 (the `queued` lease; Q22, 175), 72 (SIP-0085's deferrals, tracked by "nothing"), 92 and 94–98 (the proposals), 105 (comms).
- **Intake:** 354 (an `Assignment` is a duty window, so memory's record is a *task instruction*), 397 (Execution Mechanics Port), 401 (Deploy Route and the box lease).

## 8. Questions left open
- Which engine holds duty's timers and signals? (SIP-0091:26–33.) Does it run in the runtime's process or its own container? (§16, 442)
- Does a hard duty refuse a recall, or honour it with more grace? (SIP-0091 §16, 445) What shows a duty's status? (444) How long is its idempotency log kept? (446)
- When duty work needs a cycle, does the on-duty agent join it, hand the duty over, or stay out? (SIP-0088, Patterns B, D, E, 315–353) Which real workloads decide that? (357–367)
- Is `hard | soft` enough? One activity at a time, or several? (SIP-0089 §18, 453, 457)
- Does an embodiment use the agent's lease or one of its own? (SIP-0090 §16, 432) Are budgets per role? (433)
- Is an activity's record authoritative or advisory, and which writer owns it? (`docs/agent-runtime-status-model.md`, "What stays undecided")
- Is a duty log's entry a row or a projection of events? Who writes it? Who is a handoff addressed to? May an escalation start a cycle by itself? How long is it kept? (Duty Continuity §11, 225–231)
- What evidence promotes a duty- or ambient-born memory into a cycle's recall? (SIP-0110 §13, 4512–4516) Does memory for a role come before Phase 2? (4509–4511)
- Is a gap in duplicate detection after a Redis restart acceptable? One dead-letter queue or one per agent? Who may replay from it? (Comms Delivery §8, 255–258)
- Is durable resume of a run wanted, and for which runs? (Execution Mechanics Port §6, 406) Would two squads at once need a lease per lane? (§5, 392–393)
- What fields does a duty board show? Who computes "needs attention"? Is mode history in its first version? (Continuum Runtime Console §15, 235–239)
- What does a steward's published version owe its consumers? (Capability-Backed Agents §25b, 435)
- No document that answers these was found. What gives an agent on duty, or an ambient one, its work? Does that work take or wait for the box's lease? What happens to a run whose agent a window takes (#3687)? With what identity would an agent start work itself?

## 9. Not verified

### 9.1 Code and a document disagree
- **Cycle to duty (#3687).** SIP-0089 §11.3 (299) requires the duty's priority to beat the cycle's policy, and an activity that can pause or abort. §12 (335) lets a hard duty preempt a cycle only if the cycle accepted that when it recruited. The code checks only that duty outranks cycle (`models.py:191–201`) and revokes the lease at once (`coordinator.py:481–489`). `models.py:258` says the caller "must honor `preemption_grace`".
- **Soft duty (#3687).** SIP-0089 §12 (338–343) has it reclaim focus by its recall policy. In code a cycle takes the agent at once (`coordinator.py:491–500`), the run's end leaves it `ambient`, and the window's key stops a reopening in that process (211–221, 389–391).
- **Talking to an agent.** SIP-0088 (111–118) and SIP-0089 §12 give each mode its own answer. The chat routes and the chat executor never read the mode (search of `api/routes/chat/`, `adapters/comms/`).
- **What chat knows.** SIP-0085 (37) and the role's prompt (`src/squadops/prompts/fragments/roles/comms/identity.md:17`) have it answer from injected status summaries. None is injected: a turn holds its history and memory's records (`src/squadops/memory/chat.py:58–63`).
- **Attention.** SIP-0088 (218) lets no activity begin without a compatible lease. The dispatcher starts one without reading the lease (`task_dispatcher.py:420–448`).
- **Missed windows.** SIP-0091 §8.2 (293) makes `start_late_within_grace` the default. The route's default is `skip` (`assignments.py:140`). The SIP-0089 plan (421) has a review wait for an `operator_override` from the CLI. There is none.
- **Names.** SIP-0088's reason codes and event names (241–272) aren't the code's: `cycle_recruitment_rejected_upcoming_duty` against `upcoming_hard_duty_window` (`reasons.py:35`). **Pattern A:** SIP-0088 (369) calls a duty handler that starts a cycle "implementable today". There is no duty handler.
- **Prefect.** SIP-0079 §4.2 (78–86) gives it retries, timeouts, cancellation and durable state. The code uses it as a display. `sips/proposed/SIP-Execution-Mechanics-Port.md` §2.1 (142–156) records this.
- **Memory.** SIP-0110 §6 (4289–4295) puts `origin_mode` and `agent_id` on every entry. `origin_mode` is nowhere in the code (search of `src/`, `adapters/`, `infra/`), and no record or lesson has an `agent_id`; an exposure does (`src/squadops/memory/exposures.py:54`).
- **Status.** SIP-0049 (92–94) has agents report `WORKING` and `BLOCKED`. None does (§1.9).
- **Drafts.** The console's draft (94) says no route lists assignments; one does, per agent (`assignments.py:192`). Edge builds on a `BaseAgent` subclass (115–118); no running agent is one.

### 9.2 Read from the code, never seen live
- **A window that opens during a cycle (#3687)** takes the lease at once, hard or soft. The run isn't told, and its tasks keep going to an agent whose row says `duty`. The run's release is then refused, because the duty owns the lease (`coordinator.py:464–467`).
- **Two windows back to back on one agent.** A poll opens before it closes (`scheduler.py:88–100`), and the second request is refused while the first holds the lease (`coordinator.py:235–241`). By the next poll the second can be late enough for its missed-window policy to apply.
- **A window that passes while the runtime is down.** With the default buffer of 0 it has left the active list (`assignments_postgres.py:59–69`), so no skip is logged. `test_scheduler.py:340` hands the scheduler its list.

### 9.3 Couldn't confirm
- Whether a duty window has opened on any deploy since 2026-07-07 (#258). No record was found. The production deploy holds no assignment and no duty lease, all its activities since 2026-06-28 are `cycle` ones, and its eight agents are `ambient` (read 2026-12-22).
- Whether anything bounds a Campaign's wait on a run paused for duty. Nothing in `src/squadops/campaigns/` was found that does.
- What a chat turn costs a task running in the same agent process. No measurement was found.
