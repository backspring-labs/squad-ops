# Where a diagnosis's evidence lives, and what serves it (#3536)

Every source a diagnosis of a cycle or a Campaign has read, and the route or command that serves
it. Read at `54d908e6` on 2026-12-10. A cycle's plays and tasks and a Campaign's model use were
added on 2026-12-21, and a Campaign's container logs on 2026-12-22. The scopes are
`squadops.auth.models`'; the read-only triage role holds `cycles:read`, `campaigns:read`,
`memory:read`, `scenarios:read` and `workers:read`.

**How to use it.** Find the question in section 1. If its source is in section 2, a route serves
it and a client with the scope reads it from any host. If it is in section 3, it needs a shell on
the box or on the worker's host today, and section 4 says what would close that.
**A shell on the box is the deploy account's,** with its container engine and its home directory. Another account's shell
there reaches neither.

## 1. The questions a diagnosis asks

| question | source | section |
|---|---|---|
| How did the cycle end, and why? | the cycle's assessment and its runs | 2 |
| What did a gate decide, and who decided? | the run, and the Campaign's ledger | 2 |
| What is the cycle running now, and since when? | the cycle's tasks | 2 |
| What did the Campaign cost in model calls and tokens? | its model use | 2 |
| What did each task produce, and what did its typed checks read? | the run's artifacts | 2 |
| What did the Campaign do, in order? | the control log | 2 |
| What was asked of the owner or the supervisor, and what was answered? | escalations, the ledger, the intervention ledger | 2 |
| Who held the box? | the box lease | 2 |
| What holds an agent, when a run pauses with `focus_lease_conflict`? | the box lease's reading | 2 |
| Is a worker attached, and to which place? | the worker readings | 2 |
| What was the squad shown from memory? | exposures, lessons, snapshots | 2 |
| Which skills was the squad given, word for word? | the cycle's record, and its artifacts | 2 |
| What did an agent emit, parse and decide, line by line? | the agent's container log | 2 for a Campaign's cycle, otherwise 3 |
| What did the runtime decide between tasks? | the runtime API's container log | 2 for a Campaign's cycle, otherwise 3 |
| What did a command of the product's own print, when no artifact holds it? | the sandbox's journal | 3 |
| What did a play return, and which worker ran it? | the cycle's remote operations | 2 |
| What happened on the worker's host? | the worker's own log | 3 |
| Which identity asked for something it may not have? | the security audit | 3 |
| What prompt was a task given, when it writes a proposal, a plan, code, tests or a repair? | the cycle's prompts | 2 |
| What prompt did any other call get? | the LLM observability service | 3 |
| What did a task log as it ran? | the workflow server's task logs | 3 |
| What did a verification set, an engine switch or a recovery diagnostic record? | the records under `var/` | 3 |

## 2. Served by a route

Each needs only the scope named. The triage role reads every row but those that need `scenarios:review`.

| evidence | route | scope |
|---|---|---|
| A project's cycles, one cycle with its runs and derived outcome | `GET /api/v1/projects/{project}/cycles`, `…/cycles/{cycle}` | `cycles:read` |
| A cycle's assessment: verdict, failed checks, attribution, correction movements | `GET /api/v1/projects/{project}/cycles/{cycle}/assessment` (`squadops cycles assess`) | `cycles:read` |
| A run: status, failure reason, gate decisions, binding holds, halt | `GET …/cycles/{cycle}/runs`, `…/runs/{run}` | `cycles:read` |
| A run's checkpoints | `GET …/runs/{run}/checkpoints` | `cycles:read` |
| A run's artifacts and their bytes, each task's typed-check evaluation among them | `GET …/runs/{run}/artifacts`, `GET /api/v1/artifacts/{id}`, `…/{id}/download` | `cycles:read` |
| Everything a cycle left, what no run of it wrote included: the text of each skill its squad was given (`skillset_content.json`), and the map of the place its proposal was shown (#3752) | `GET /api/v1/projects/{project}/cycles/{cycle}/artifacts` (`squadops artifacts list --project <project> --cycle <cycle>`) | `cycles:read` |
| A file of the product at the integrated commit | `GET /api/v1/projects/{project}/source-file?path=` | `cycles:read` |
| The Project's Development Configuration, baseline, derived profile, syncs and contributions | `GET /api/v1/projects/{project}/…` | `cycles:read` |
| The squad profiles and request profiles as they are now, and the model registry. What a cycle ran under is on its own record: its squad profile's id and hash, never the agents (#3686), and its resolved request | `GET /api/v1/squad-profiles`, `/cycle-request-profiles`, `/models` | `cycles:read` |
| A Campaign and its control log | `GET /api/v1/campaigns/{campaign}`, `…/control-log` | `campaigns:read` |
| A Campaign's proposal ledger, escalations, backlog and assessments | `GET /api/v1/campaigns/{campaign}/ledger`, `/escalations`, `/backlog`, `/assessments` | `campaigns:read` |
| A Campaign's model use so far, by task type and by cycle, naming each run it has no record of | `GET /api/v1/campaigns/{campaign}/model-use` | `campaigns:read` |
| A Campaign's evidence package: its identity and digest. After an abort, read it once the cancelled cycle has stopped: its end writes the package again | `GET /api/v1/campaigns/{campaign}/package` | `campaigns:read` |
| The intervention ledger | `GET /api/v1/intervention-ledgers/{campaign}` | `campaigns:read` |
| The box lease, its last handovers, and each agent held now, with the run that holds it: its cycle and its status. A run that has ended should hold none, and cancelling its cycle frees them | `GET /api/v1/box/lease` (`squadops box lease show`) | `campaigns:read` |
| Lessons, observations, a run's exposures, a unit's snapshot | `GET /api/v1/projects/{project}/lessons`, `/observations`, `/exposures?run_id=`, `/snapshots/…` | `memory:read` |
| Scenario suites, by summary: counts and digests | `GET /api/v1/scenario-suites`, `…/{digest}` | `scenarios:read` |
| A cycle's tasks, newest first: each one's type, agent, state, start and end | `GET /api/v1/projects/{project}/cycles/{cycle}/tasks` | `cycles:read` |
| A cycle's prompts, newest first, and one of them whole: its messages and the call's settings as they were sent. Kept for each task that writes a proposal, a plan, code, tests or a repair, since 2026-10-08. A re-ask inside a task isn't kept (SIP-0110 §5bb) | `GET /api/v1/projects/{project}/cycles/{cycle}/prompts`, `…/prompts/{prompt}` | `cycles:read` |
| A cycle's plays: each one's state, scenario, claims, refused results, and its result with each assertion's expected and observed value and the script errors | `GET /api/v1/projects/{project}/cycles/{cycle}/remote-operations`, `…/{operation}` | `cycles:read` |
| A play's evidence: its log, its console, its stages, its screenshots | `GET …/remote-operations/{operation}/evidence/{name}` | `cycles:read` |
| Live worker sessions | `GET /api/v1/workers`, `…/{worker}` | `workers:read` |
| The machine: memory, disk, temperature, the engine's loaded models, whether the box is quiet | `GET /health/host` | none |
| Each agent: health, posture, revision against the deploy's | `GET /health/agents`, `…/{agent}/runtime-state`, `…/activity` | none |
| The infrastructure components | `GET /health/infra` | none |
| A Campaign's container logs: the runtime API's and each agent's, for each of its cycles' windows, kept past a rebuild. The list names each cycle that has none | `GET /api/v1/campaigns/{campaign}/logs`, `…/logs/{cycle}/{container}` | `scenarios:review` |
| A suite's full content, held-out steps included | `GET /api/v1/scenario-suites/{digest}/content` | `scenarios:review` |
| A failed page scenario's evidence: screenshot, nodes, errors | `GET /api/v1/scenario-evaluations/{id}/evidence` | `scenarios:review` |
| Held-out play sets: each one's scenario ids and digests, and what it is approved for | `GET /api/v1/scenario-play-sets`, `…/{digest}` | `scenarios:review` |
| A reviewer's held-out evaluation: which scenarios ran, and what each found once the Campaign has ended | `GET /api/v1/scenario-evaluations?project_id=…`, `…/{evaluation_id}` | `scenarios:review` |
| What each held-out play recorded, and what it ran on | `GET /api/v1/scenario-evaluations/{evaluation_id}/plays` | `scenarios:review`, once the Campaign has ended; the owner at any time |

**A Campaign's logs hold its own lines only** (SIP-0109 §24fi). An entry that names other work is left out, and so is
one about a held-out evaluation. One that names nothing is kept only when no other cycle ran at that moment. The list
counts what was left out, by container. Every credential the deploy holds is replaced. While a cycle runs its logs are
read again every five minutes, where the archive runs (`CAMPAIGN_RUNBOOK.md` §1). Before you rely on a line that isn't
there, read three fields of the list: `complete` (nothing in the window changes any more), each log's `read_to` (how far
it goes), and `not_collected` (containers whose log couldn't be read, which is not a quiet one). A log that is `lost`
came from a container that a rebuild replaced, and has a gap.

**What needs `scenarios:review` is kept from the roles that build, on purpose.** The admin role and `outcome-reviewer`
hold it, and neither the supervisor's seat, the triage role nor an agent does. A reviewer whose
token also carries a role that implements is refused, and so is one that acted in the evaluation's Campaign
(SIP-0113 §10ah). Nothing on this page should be read as a gap there.
`HELD_OUT_REVIEW_RUNBOOK.md` gives a reviewer's commands, in order.

## 3. Not served by a route

| evidence | where it is | how it is read today |
|---|---|---|
| An agent's container log, for a cycle no Campaign launched: emission shape and parse, typed checks, self-evaluation, the suite line, an applied fault | the container, until the next rebuild | `docker logs squadops-<role>` on the box |
| The runtime API's container log, outside a Campaign's cycles: repair targets, refunds, patch verification, retries | the container, until the next rebuild | `docker logs squadops-runtime-api` on the box |
| A Campaign's container logs from before 2.11 | `var/campaigns/<campaign>/logs/<cycle>/` | a shell reads them. They hold whatever the containers wrote, so they aren't served |
| Each command the sandbox ran for a product with its own repository: its exit code, its findings and the end of its output. On 2026-12-23, 17 of 40 failed commands' output was in no other record | the sandbox's folder, `cycles/<workspace>/evidence/operations.jsonl`. A workspace's name holds its run's id. It is under `/tmp`, so a restart of the box empties it, and the system removes what is 30 days old | from a shell on the box: `docker exec squadops-sandbox-service sh -c 'cat "$SQUADOPS__SANDBOX__WORKSPACE_ROOT"/*<run>*/evidence/operations.jsonl'`. The folder itself is closed to every account but the service's (#3757) |
| The worker's own log | the worker's host | `STUDIO_WORKER_RUNBOOK.md` |
| The security audit's acts and refusals: all of the next row but the accepted tokens. An accepted request takes a line there, so that one keeps about four days, and none of those lines reaches this one (#3761) | `data/audit/runtime-api.acts.jsonl` on the box | a shell reads it, one JSON record a line |
| The security audit: each token accepted or rejected, and each caller refused for what it may not do (`auth.access_denied`: who, the method and path, and the missing scope or the refusal's code) | `data/audit/runtime-api.jsonl` on the box | a shell reads it, one JSON record a line |
| The prompt of a call that section 2 doesn't serve: a failure's analysis, a judgement, a re-ask | the LLM observability service, on the box | its own API and keys. It shows a prompt cut at 10,000 characters, and a longer one is kept whole in the generation's metadata: `scripts/dev/read_full_prompt.py <generation_id>` prints it |
| How a model call ended (`stop`, or `length` at its budget), and the output budget it was sent with | the same service | the generation's metadata, `termination` and `output_budget` (#3499). A call stored before that change has neither, and an engine that reports no ending leaves the first empty. `scripts/dev/output_budget_reading.py --since <date>` prints, for each model and task type, the tokens its calls used and how many were cut off |
| A task's log lines as it ran | the workflow server, on the box | its own UI and API (SIP-0087). Both need `SQUADOPS_PREFECT_API_KEY` from `.env` (#3642): a browser asks for it as the password, with any user name, and the API takes it as a bearer token |
| Verification-set rolls, shakeouts, windows and chains | `var/verification_sets/` | the driver writes them; a shell reads them |
| Engine switches, and a memory kill's restoration | `var/engine_switch/` | `engine_switch.py` writes them; a shell reads them |
| Recovery diagnostics and lease proofs for a Campaign | `var/campaigns/<campaign>/diagnostics/`, `…/proofs/` | their scripts write them; a shell reads them |
| Authoring replays | `var/replays/<experiment>/`, or the experiment's directory under a source-tree replay's `--records-dir` | `run_authoring_replay.py` writes them; a shell reads them |
| A play no cycle owns (a lane's measured set) | Postgres | SQL from a shell on the box |

**Seven scripts write under `var/`:** `verification_set_driver.py`, `engine_switch.py`,
`run_authoring_replay.py`, `campaign_recovery_diagnostics.py`, `campaign_log_archive.py`,
`campaign_lease_proof.py`, and `worktree_hygiene.py`, which moves a worktree's records into the
main checkout's `var/` before the worktree goes. Two more write where they are told, by
convention under `var/`: `convergence_replay/cli.py` and `engine_replay.py`.

**At a release cut the records leave the box:** `attach_release_records.py` puts the line's
verification sets, Campaign records and engine records on the Release, after scanning them.

## 4. What would close each gap

A log, a play's result and a prompt can each carry held-out detail, so which identity may read them was decided at the
2.11 gap-assessment gate, before a route was added. A Campaign's container logs are served now (section 2).

| gap | what closes it | waits for |
|---|---|---|
| The log of a cycle no Campaign launched | nothing planned: a reviewer is admitted for a Campaign, and such a cycle has none | nothing |
| The records under `var/` | no route. They leave the box with a line's Release. A recovery diagnostic or a lease proof takes a shell on the box to make, so whoever has one to read has that shell | nothing |
| The sandbox's journal | no route: what decided a run is in its artifacts | nothing |
| A play no cycle owns | no route: some are held out | nothing |
| The other prompts, and task logs | no route: each service has its own interface on the box. The page a diagnosis cites names the service and the observation or task-run id | nothing |
| The worker's log | the worker's host is its operator's: `STUDIO_WORKER_RUNBOOK.md` says what it holds | #3533 |

**Until then a diagnosis that needs section 3 needs a shell on the box,** and says so in its
record: which source it read, from where, and that no route served it.
