---
title: v2.9.0
---

# v2.9.0

**Released 2026-11-28** · [tag `v2.9.0`](https://github.com/backspring-labs/squad-ops/releases/tag/v2.9.0)

### Changed
- **The three dependency moves capped on 2026-11-15 are taken** (#3101, the 2.9 plan's item 14): FastAPI 0.135 to
  0.165 with Starlette 1.6 to 1.10, aio-pika 10.0 to 10.2 with aiormq 7.0 to 7.2, and ruff 0.16.6 to 0.17.5.
  httpx moves to 0.29 and uvicorn to 0.54 with them. The locks were resolved by the `deps refresh` workflow.
  - **Routes:** from FastAPI 0.136 an included router is one entry in `app.routes`. No runtime code walked the
    table: the access log's quieted routes are a declared set. The three tests that walked it now read through
    FastAPI's own `iter_route_contexts` (`tests/unit/api/served_routes.py`).
  - **The publisher:** on a live broker, aio-pika 10.2's returned publish names `NO_ROUTE` and its routing key as
    before, and the adapter retries it and raises `QueueError`. The failing test had built the error without its
    frame, which aiormq 7.2 reads to describe it. The adapter now names any failure whose own text can't be
    built by its type and arguments, so such an error can't replace the publish's failure.
  - **The evaluator image is cut as `…ruff0.17-eslint10.12-9`.** Lighthouse, axe, ESLint, the driver and the
    Chromium pin are -8's. A lint reading on -8 or earlier stays its own series.
  - ruff 0.17.5 reformats no file in the repository.
- **The Mac's quiet reading counts the worker and Studio by their executables** (#3292): a process whose command
  line merely named the worker's module, such as the shell taking the reading, was counted as a second worker,
  with its CPU and memory moved out of "other", which the certification window's host bar reads. The worker is
  now a Python whose arguments run its module, and Studio, Docker and Ollama are read from the executable.

- **A Studio play reads the place's state twice, not three times** (#3250, the 2.9 plan's item 13; SIP-0117
  R5.36): the read after the sync is gone. The sync writes only the synced folders, which the state read leaves out,
  so that read saw nothing the read after play doesn't. The pin check's own reading is the play's "before".
  - The before set measured the three reads at 67.8 s of a 98.3 s median play; this removes one, about 22.6 s.
  - A change made while the sync ran, and left in place, is now refused; one undone before play ends passes, which
    is what is lost. Either is the work's refusal, as before.
  - A place without a synced root the request writes into is refused by name before anything is written, as the
    Mac's: the sync would create it, and no play's state could then match its pin.

- **A new loaded check goes in a file of its own** (#3268): `scripts/dev/loaded_checks.d/<issue>.yaml`, read
  with `loaded_checks.yaml` as one set by `verify_loaded.py`, the verification-set driver and the test that
  runs each row on the source (`scripts/dev/loaded_check_rows.py`). While every row was appended to the one
  file's end, any two open pull requests conflicted there, and each merge put every other one in conflict:
  on 2026-11-26 one pull request was resolved three times, each a push and a full CI run. An id held in two
  files is refused, and a test refuses a row appended to the old file.
### Added
- **A Studio play names the script error its console shows, and its environment** (#3200's Studio half; SIP-0117
  R5.32): the provider fact the six conditions read. Before it, no Studio play could be attributed.
  - The first error with a stack raised in a staged script is reported as that file, its line and Studio's
    message, redacted. A failed module load's follow-ons, a probe's own command, a stack with no frame, an error
    with no stack, and an infinite-yield warning are never reported.
  - The console is read before play, just after it starts and at the scenario's end, since Studio clears it when
    play starts. Only this play's lines are read, by exact prefixes. One whose window can't be read names no
    error and no environment.
  - `environment` is a digest of the provider, the pinned place, the qualified Studio and the harness, named only
    when the window was read.

- **Each stage of a Studio play is timed, and the worker's Mac can be read for how busy it is** (#3250, the 2.9
  plan's item 13, the instrument only): the certification window's matched sets need to know where a play's
  ~100 s goes before anything is cut.
  - A completed play's result carries `stages.json`: the time of each of the transaction's stages, in the order they
    run, and of each wait the scenario made. A stage that raised is timed to where it stopped and named.
  - Read live on 2026-11-27: of a 97.2 s play, the three reads of the place's non-script state took 22.5 s each,
    the sync 14.1 s and the scripts' read-back 7.1 s; the scenario itself took 1.8 s.
  - `scripts/dev/host_quiet_reading.py` prints the Mac's load, memory, loaded models, Docker and the CPU and memory
    of Studio and the worker, with every other process as a count and a total, never by name.

- **A dedicated worker brings Studio to the front, inside its declared window** (#3193; SIP-0117 R5.33; the 2.9
  plan's item 12): a scenario that clicks acts only on a Studio in front, and a worker that found another app in
  front refused the play. On a worker its owner declares dedicated, inside the window its owner declares, the
  runner may now bring the running Studio forward itself, once per operation.
  - Only when every condition holds: the window, the operation's lease by the serving loop's own record, no
    keyboard or mouse input for the threshold (at least 60 s), the screen unlocked and the session available,
    the idle counter and the clock read again immediately before, and a proved Studio running.
  - After it, Studio must read in front and the idle counter must show nobody arrived. Anything else, or anything
    unread, is R5.18's refusal as before, flagged `tool_unready`.
  - Each result records `front.activated`, `front.was`, `front.idle_s` and `front.refused`, never which app was in
    front. The four settings are the owner's; the code ships with none, and without them nothing changes.
  - R5.18's check now runs after the session opens and the running Studio is held to its proof.
  - The runbook is `docs/ops/STUDIO_WORKER_RUNBOOK.md`.
  - `scripts/dev/studio_worker_proof.py` passes the four settings, and names an owner for each round, which the
    registry has required since R5.30 (#3282): on main the proof raised before its first round.
- **Two diagnostics for the 2.9 certification window** (#3284; the pre-registration's cases 9 and 10). Neither is a
  capability: a cycle that declares a fault is never counted.
  - `campaign-increment-source-client-stops-corrected`: #3222's client-stops fault with in-run correction on, for
    the setup failure SIP-0117 R5.32 attributes and repairs in the run.
  - `luau_client_stalls_at_start`, declared by `campaign-increment-source-client-stalls`: the candidate's first
    client script never finishes where the engine loads it and raises nothing, for the setup failure R5.32 must not
    attribute. A Campaign's repair cycle is built without it.
- **A measured set of Studio plays is played and read by one tool** (#3250, the Spark lane's half of the 2.9
  plan's item 13; the certification pre-registration's amendment 13a). `scripts/dev/measured_play_set.py`:
  - `play` queues one frozen scenario on the pinned baseline through the runtime's own worker registry, one play
    at a time, and writes the set's record: each play's claim-to-completion time from the runtime's record of
    the operation, each stage from the worker's `stages.json`, and the median, the p95 and plays per hour;
  - `compare` reads a before set and an after set, says whether they are a matched pair and why not, names each
    play whose outcomes differ, and reads the median's cut against the 20% target;
  - `host-bar` reads a `host_quiet_reading.py` document against the bar a set's start and end must meet. An
    unread reading misses it.
- **The measured sets' quiet bar reads this Mac with Studio idling** (#3250; the certification pre-registration's
  amendment 13d, the owner's ruling of 2026-11-27): `measured_play_set.py host-bar start` holds the 1-minute load
  under 2.5, where it held it under 2.0. The 2.0 came from a reading with Studio closed, and a set can only start
  with it open. Each miss now states the bar it missed from the bar itself.
- **Isolation between Studio plays is read by a sequence played through the runtime** (#3250; the certification
  pre-registration's amendment 13b, its case 12). `scripts/dev/play_isolation_sequence.py` builds three trees
  from the pinned commit (the baseline, one whose scripts leave seven marks, one that reports each mark as
  present or absent) and plays ten plays of them: after a completed play, after one whose setup failed, after one
  cancelled while it ran, and two queued together. A marked play must read every mark present, or absent
  elsewhere proves nothing. The marks exist only in a play's staged tree.

### Fixed
- **A stop a skill declares outranks the task's own requirements** (#3240; SIP-0116 §17aa; the 2.9 plan's
  item 9): the skills section ranked every part of a skill below the task's requirements, so a task asked for
  exactly one file could settle a skill's stop against itself and write the artifact the stop exists to
  prevent. One replay generation in three did, and cited that sentence.
  - The section now names a declared stop as the exception, beside the ordering and again where it ends, with
    the stops the task's skills declare listed by their opening lines.
  - A task whose skills declare none, and every task with no skills, renders the prompt it rendered before.
  - Still to come under #3240: the replay that shows the model stops.
- **A candidate's script that doesn't compile is named by the Studio console reader** (#3304; SIP-0117 R5.32,
  amended): Studio writes a parse error as one stackless line naming the script and line, and the reader skipped
  every stackless line, so a candidate's own syntax error read as no error and its in-run correction was never
  dispatched (found in the certification's rehearsal 2). The line is now named when its script is a staged one;
  the follow-ons stay skipped.
- **The worker's checks guard every play that acts through Studio's input, not only an activation** (#3300;
  SIP-0117 R5.37, the outside review's findings): with Studio already in front, the worker read no lock, idle
  counter, console session or lease, and played; after its start-up reset that was the usual path.
  - Every input play now reads them: on a dedicated worker R5.33's conditions 1 to 5, on any worker the lock and
    the console session. The front is read once, with four outcomes, and a failed read refuses with nothing else
    read.
  - The activation brings forward the proved Studio by its process id (AppKit through `osascript`), which can't
    start an app as `open -a` could. It is bounded by the lease's time left, and it runs off the serving loop's
    event loop.
  - Immediately before the first input action the lease, the window and the idle counter are read again, and
    before each later one, and as a held key ends, the lock and the counter. A lock or a person's input stops
    the play as the Mac's (`locked_during_play`, `input_during_play`), never as a failed criterion.
  - The console session is read entry by entry, so two sessions can't answer for one. Every input play records
    `front.input`, `permitted` or `refused`.
- **On a product, a plan's `qa.test` names a file one of its runners collects** (#3182, the plan-gate half;
  SIP-0112 H.38; the 2.9 plan's item 8): a `qa.test` naming a source file or a note passed every plan gate,
  and its task was then shown most or all of the product to write a suite nothing runs.
  - `validate_qa_suite_collected` reads each `qa.test` file against the product runners' roots and file-name
    patterns, never its extension, at the framing's gate, the in-run gate and an operator's plan at create.
  - The plan's authors are shown what each runner collects first (`request.plan_test_runners_appendix`).
  - Replayed over 128 stored plans of four products, it refuses none.
  - Still to come under #3182: the cap on what a `qa.test` is shown, with its replay.
- **On a product, a `qa.test` is shown what is beside its suite, and never the tree** (#3182, the prompt half;
  SIP-0112 H.39; the 2.9 plan's item 8): a suite whose file sat in a source folder was shown that whole
  top-level directory, and one whose folder matched nothing was shown the whole tree: 141 files and 201 files
  on the product measured.
  - It is now shown the files in its own folder, the files directly under the product runners' roots, and the
    code its text names or imports, held to 96,000 characters. A file beside the suite that doesn't fit is
    named with its size and not shown.
  - The 2.8 counted run's two `qa.test` prompts are shown exactly what they were shown then.
  - A sample application's suite is scoped as before.
- **A cancelled play names what it had run on** (#3236's MacBook half; SIP-0117 R5.34; the 2.9 plan's item 2). The
  worker answers a cancelled run, and a tool that raised, with an `interrupted` of its own, and that result carried
  an empty `ran_with`. So a play cancelled part way named no Studio, place or harness.
  - The runner port gains `running_with()`: what the run in progress has established, each fact once it has been
    read. The worker reads it after stopping the run and before resetting the tool, and puts it on that result.
  - The Studio runner keeps one record per run, which a completed play's `ran_with` is built from too, so a cancel
    and a return can't disagree. A cancel before the proof names no Studio, and one before the place was read
    names no place.
  - A runner that can't say is still answered, with a reason that says so.
- **A candidate's own setup failure gets one correction in the run** (#3200, the core; SIP-0117 R5.32; the 2.9
  plan's item 7): a candidate whose client raised as it started read `setup_failed` on every play, which is
  not executed, so the run made no correction and ended blocked on a fault its first play's log had named.
  - A play's result now names the script errors its provider read (`script_errors`), the registry writes who
    served each result (`ran_with["served_by"]`), and a provider names a play's environment.
  - Before such a play is accepted as unverified, six conditions are read from the cycle's records
    (`remote_execution/setup_attribution.py`). All six holding spends one correction, with the error in its
    evidence. Any other reading keeps the routing it had, and the reading is kept beside the play's evidence
    either way.
  - No unexecuted assertion becomes an executed failure, and with in-run correction off nothing is refused,
    so the Campaign's repair is still reached.
  - Still to come under #3200: the Studio provider's half (the MacBook lane), and the played diagnostic.
- **An accepted QA hand-off reads accepted everywhere** (#3000; SIP-0077 §24a; the 2.9 plan's item 5): a
  product's `qa.test` whose suite the qa image leaves to the product's own runner replied as a failed task, and
  three signals were set from that reply before the runner was asked: the Prefect task run read `Failed`, the
  agent's activity failed with "left to the product's runner", and `task.failed` was emitted and counted in
  `tasks_failed_total`. An accepted run showed a red QA bar.
  - A hand-off's reply now ends nothing. A new event, `task.handed_off`, records the attempt, and the task run is
    named `HandedOff` while the product's runner reads the suite.
  - The task then ends on the verdict, in all four places alike: `Completed`, a completed activity and
    `task.succeeded` for an accepted pass; `Failed`, a failed activity and `task.failed` for anything else.
  - The verdict is read before the attempt is routed, so a rejected hand-off's task run is failed before its
    correction starts.
  - A suite the image ran and failed, which the runner may overrule (#2818), is still a failed attempt.
    `dispatch_with_retry` takes a required `hand_off`; `dispatch_task` is unchanged.
- **Three deploy checks read the version their image's lock pins** (found at the 2.9 interim deploy, 2026-11-27):
  the two delivered-lint rows expected `ruff 0.16.6` and the agent's delivery row expected `redis 8.1.0`, each
  written as a literal, and the dependency move of 2026-11-26 (#3101) took both past them. `verify_loaded.py` read
  3 rows as not loaded on a deploy that was right. Each row now compares what runs with the image's own
  `requirements/agent.lock`, and prints both on a mismatch.
- **A requalification names a tool whose definition changed** (#3230; SIP-0117 R5.31; the 2.9 plan's item 11):
  a qualification record held one digest for Studio's whole tool list, so a tool redescribed under the same name
  read `tools added [], removed []`. On 2026-11-20 two such changes were found only by diffing dumps by hand.
  - The record (schema `squadops.studio-qualification/3`) holds each tool's own digest and `tools_changed`.
  - The worker's refusal names the tools that differ: `(changed script_read)`, with added and removed beside it.
  - A pin written under `/2` still pins. Against it the comparison reads unavailable, and the record that
    replaces it holds `tools_changed: null`, never an empty list.
- **An agent's remote operation is owned by the cycle the runtime holds, and by that cycle's Campaign** (#3236;
  SIP-0117 R5.35): the agent's create route took the owning cycle on the body's word. It now reads the cycle,
  refuses one the runtime doesn't hold (`REMOTE_OPERATION_OWNER_UNKNOWN`), and writes the cycle's own Campaign
  onto the operation, so a Campaign's abort reaches it directly.
- **Every view of a cycle reads the same status and names the same ending** (#3224, #3244; the 2.9 plan's
  item 3):
  - **The list's status filter reads what the cycle's own row reads** (#3224). It read the latest run alone,
    so `squadops cycles list --status completed` returned a cycle whose gate had rejected its plan and whose
    row read `failed`, and left out of `--status active` a cycle waiting between workloads. Both registries
    now filter by the one reading, `lifecycle.cycle_reading`: the recorded ending first, then the runs and the
    workload progress. A batch still costs a fixed number of reads.
  - **A one-workload cycle names its ending** (#3244). A Campaign's repair or retry cycle ends
    `single_workload_ended`, and its row read `recorded_ending: null`, so an ended repair cycle couldn't be told
    from one never ended. The row now names it, with the status of the run it names. A run cancelled on a cycle
    not itself marked cancelled read `created`; it reads `cancelled`.
  - The workload-progress alignment and the reading moved from the API's mapping into `cycles/lifecycle.py`,
    so the route, the list and the registries share one definition.
- **A hand play's log carries `ran_with`** (#3243; the 2.9 plan's item 10): `scripts/dev/studio_play_scenario.py`
  printed a play's status, its assertions and its evidence, and dropped the result's `ran_with`. So a hand play's
  log named neither the Studio it ran on nor the qualification it was held to, and the identity of the 32 hand
  plays of 2026-11-20 had to be read another way.
  - The script prints every `ran_with` entry: the qualified and played identities, `qualified_by`, the place
    baseline, the source revision and the harness digests.
  - It says whether the play ran on the qualified Studio, and names the parts that differ when it didn't
    (`runner.identity_difference`). A result with no `ran_with`, or with no Studio identity in it, says so.
- **A recorded artifact the vault can't return ends the run by name** (#3128, the 2.9 plan's item 4): the
  executor's reads inside a run caught a failed retrieval, logged it and went on. The run then continued without
  its plan, its skeleton, a checkpoint's file or a seed, and a PRD that couldn't be read was handed to every
  handler as its own artifact id.
  - Eleven reads now go through `retrieve_recorded` (`cycles/vault_reads.py`): the builder's notes, the forwarded
    plan and interface manifest, the manifest a run authors and its derived contract, a checkpoint's artifacts,
    a run's seeds, the PRD (as text and on disk), the plan at the gate, and a source-backed task's checkout
    manifest and current files.
  - The run ends `infrastructure_failed`, classified `artifact_missing`, `artifact_unreadable` or
    `artifact_unretrieved`, and its reason names the artifact and what it was to the run.
  - An input is optional when the run's record holds none of it, which is decided before any read. A plan or
    manifest that is read and doesn't parse is decided as before.
  - The same rule at delivery and proposal: the run's files and the verification a campaign branch's head names
    (`source_delivery`), the requirements source a Campaign names by artifact (`product_proposal`), the head
    check's criterion files, and an increment's stored baseline readings. An unreadable verification read as
    "the vault holds no source verification there", and an unreadable requirements artifact as "no artifact the
    vault holds"; both now end the run naming the artifact. Each is still said of an artifact that was read and
    is another kind.
  - The vault's own `ArtifactNotFoundError` and `ArtifactUnreadableError`, raised by a read in another package
    that a run reaches, end the run `infrastructure_failed` with the same classifications. They ended it `other`.
  - A guard, `tests/unit/architecture/test_executor_vault_reads_are_declared.py`, refuses a bare
    `vault.retrieve` or a `retrieve_or_absent` in `squadops.execution`.
- **The Spark's GPU containers come back after a reboot that renumbers the GPU's card** (#3251): the
  `local-spark` bootstrap wrote the CDI spec once, and the spec names the GPU's `/dev/dri` card by number. On
  2026-11-23 the GPU came up under another number, and the squad's LLM server and the GPU exporter stayed down.
  - The bootstrap now installs a `docker.service` drop-in that regenerates the spec whenever Docker starts
    (`scripts/bootstrap/host/docker-nvidia-cdi.conf`). A failure keeps the old spec and never blocks Docker.
  - `squadops doctor` checks that every device node the spec names exists, and that the drop-in is installed.
- **A gate that can't read its recorded input ends the cycle as the environment's** (#3128; SIP-0109 §24ei;
  the 2.9 plan's item 4): five reads at the gate between workloads read an artifact the vault couldn't return as
  one that wasn't there. The gate then found "no plan" or "no manifest", rejected the plan, and the squad re-rolled
  its framing for the vault's fault.
  - The cycle now ends `gate_input_unavailable`, status `failed`, and its recorded ending names the artifact
    (`cycle_ends.detail`, migration 2203). Any other raise at the gate still ends `gate_failed`.
  - A Campaign reads it on §10's rows 10 and 11, as it reads a cycle held on the store: retried while retry
    cycles remain, then escalated, and counted toward no limit. The decision's row carries `ending_detail`.
  - The five reads: the framing gate's scan of the run's artifacts, the manifest a run authored, the seeded
    manifest, the run's merge decisions, and the contract the cycle is bound to. One that is read and doesn't
    parse is decided as before. The gate's error for a seeded contract now says it "doesn't parse".
  - Nine plan-gate tests had fixtures naming artifacts their fake vault never held, the bound contract among
    them, so they ran in bind mode without one. Each fixture now holds what its refs name.

## Merged pull requests (48)

| PR | Title | Closes |
|---|---|---|
| [#3315](https://github.com/backspring-labs/squad-ops/pull/3315) | chore(release): 2.9.0 — evidence a supervised Roblox Campaign can trust, a safe unattended worker, faster plays | — |
| [#3314](https://github.com/backspring-labs/squad-ops/pull/3314) | docs(verification-sets): the 2.9 cut record, each item's done-when read and the certification window | — |
| [#3311](https://github.com/backspring-labs/squad-ops/pull/3311) | docs(plans): amendment 13h registers rehearsal 3's reading, the owner's rulings for the window and the cut, and a band-margin rule | — |
| [#3307](https://github.com/backspring-labs/squad-ops/pull/3307) | docs(plans): amendment 13g registers rehearsal 2, the parse-error finding, a third rehearsal and the stand-ins | — |
| [#3306](https://github.com/backspring-labs/squad-ops/pull/3306) | fix(remote-execution): a staged script that doesn't compile is named by the Studio console reader (SIP-0117 R5.32) | [#3304](https://github.com/backspring-labs/squad-ops/issues/3304) |
| [#3302](https://github.com/backspring-labs/squad-ops/pull/3302) | fix(remote-execution): the worker's checks guard every play that acts through Studio's input (SIP-0117 R5.37) | [#3300](https://github.com/backspring-labs/squad-ops/issues/3300) |
| [#3301](https://github.com/backspring-labs/squad-ops/pull/3301) | docs: SIP-0117 R5.37 and amendment 13f take the outside review before the certification window | — |
| [#3299](https://github.com/backspring-labs/squad-ops/pull/3299) | docs(plans): amendment 13e registers rehearsal 1's reading and how the window runs cases 2 to 6, 8 and 14 | — |
| [#3296](https://github.com/backspring-labs/squad-ops/pull/3296) | fix(scripts): the measured sets' quiet bar reads the Mac with Studio idling, by the owner's ruling (amendment 13d) | — |
| [#3293](https://github.com/backspring-labs/squad-ops/pull/3293) | fix(scripts): the Mac's quiet reading counts the worker and Studio by their executables | [#3292](https://github.com/backspring-labs/squad-ops/issues/3292) |
| [#3295](https://github.com/backspring-labs/squad-ops/pull/3295) | docs(sips): SIP-0116 §17aa carries the record of the replay it was waiting on | — |
| [#3294](https://github.com/backspring-labs/squad-ops/pull/3294) | docs(plans): the definitions of the certification window's cases 1, 9, 10 and 14, named in amendment 13c | — |
| [#3291](https://github.com/backspring-labs/squad-ops/pull/3291) | feat(scripts): isolation between Studio plays is read by a sequence played through the runtime, and amendment 13b names case 12's tests | — |
| [#3290](https://github.com/backspring-labs/squad-ops/pull/3290) | perf(remote-execution): a Studio play reads the place's state twice, at its pin check and after play (SIP-0117 R5.36) | — |
| [#3289](https://github.com/backspring-labs/squad-ops/pull/3289) | fix(deploy-checks): three loaded checks read the version their image's lock pins, not one written into the row | — |
| [#3287](https://github.com/backspring-labs/squad-ops/pull/3287) | feat(scripts): a measured set of Studio plays is played through the runtime and read, and the pre-registration's amendment 13a freezes how | — |
| [#3288](https://github.com/backspring-labs/squad-ops/pull/3288) | feat(remote-execution): a Studio play names the script error its console shows, and its environment (SIP-0117 R5.32's Studio half) | — |
| [#3275](https://github.com/backspring-labs/squad-ops/pull/3275) | fix(execution): a candidate's own setup failure gets one correction in the run (SIP-0117 R5.32, the core) | — |
| [#3286](https://github.com/backspring-labs/squad-ops/pull/3286) | feat(remote-execution): each stage of a Studio play is timed, and the worker's Mac can be read for how busy it is (the 2.9 plan's item 13, the instrument) | — |
| [#3279](https://github.com/backspring-labs/squad-ops/pull/3279) | fix(bootstrap): the local-spark bootstrap installs the GPU spec's refresh at Docker's start, and the doctor checks it | [#3251](https://github.com/backspring-labs/squad-ops/issues/3251) |
| [#3269](https://github.com/backspring-labs/squad-ops/pull/3269) | feat(remote-execution): a dedicated worker brings Studio to the front, inside its declared window (#3193, SIP-0117 R5.33) | [#3193](https://github.com/backspring-labs/squad-ops/issues/3193) [#3282](https://github.com/backspring-labs/squad-ops/issues/3282) |
| [#3278](https://github.com/backspring-labs/squad-ops/pull/3278) | fix(api): an agent's remote operation is owned by the cycle the runtime holds, and by that cycle's Campaign (SIP-0117 R5.35) | — |
| [#3280](https://github.com/backspring-labs/squad-ops/pull/3280) | fix(qa): on a product, a qa.test is shown what is beside its suite and never the tree (SIP-0112 H.39) | [#3182](https://github.com/backspring-labs/squad-ops/issues/3182) |
| [#3285](https://github.com/backspring-labs/squad-ops/pull/3285) | feat(diagnostics): the 2.9 certification window's two diagnostics: client-stops with in-run correction on, and a client that stalls and raises nothing | — |
| [#3267](https://github.com/backspring-labs/squad-ops/pull/3267) | fix(scripts): a hand play's log carries ran_with, and says whether the Studios match (#3243) | [#3243](https://github.com/backspring-labs/squad-ops/issues/3243) |
| [#3283](https://github.com/backspring-labs/squad-ops/pull/3283) | docs(plans): the 2.9 certification window's pre-registration | — |
| [#3276](https://github.com/backspring-labs/squad-ops/pull/3276) | fix(prompts): a stop a skill declares outranks the task's own requirements (SIP-0116 §17aa) | — |
| [#3273](https://github.com/backspring-labs/squad-ops/pull/3273) | fix(cycles): every view of a cycle reads the same status and names the same ending (the 2.9 plan's item 3) | [#3224](https://github.com/backspring-labs/squad-ops/issues/3224) [#3244](https://github.com/backspring-labs/squad-ops/issues/3244) |
| [#3277](https://github.com/backspring-labs/squad-ops/pull/3277) | fix(remote-execution): a result the worker builds itself names what its run had established (SIP-0117 R5.34) | — |
| [#3281](https://github.com/backspring-labs/squad-ops/pull/3281) | docs(plans): the 2.9 plan places the five issues filed while the line was built | — |
| [#3260](https://github.com/backspring-labs/squad-ops/pull/3260) | fix(cycles): a cycle that needs a worker is created only when its own agent binds remote execution (SIP-0116 §17z) | [#3235](https://github.com/backspring-labs/squad-ops/issues/3235) |
| [#3263](https://github.com/backspring-labs/squad-ops/pull/3263) | deps: take FastAPI 0.165, aio-pika 10.2 and ruff 0.17, with the route readers and the publisher on the new versions | [#3101](https://github.com/backspring-labs/squad-ops/issues/3101) |
| [#3262](https://github.com/backspring-labs/squad-ops/pull/3262) | fix(remote-execution): a requalification names a tool whose definition changed (#3230, SIP-0117 R5.31) | [#3230](https://github.com/backspring-labs/squad-ops/issues/3230) |
| [#3270](https://github.com/backspring-labs/squad-ops/pull/3270) | fix(cycles): on a product, a plan's qa.test names a file one of its runners collects (SIP-0112 H.38) | — |
| [#3271](https://github.com/backspring-labs/squad-ops/pull/3271) | chore(dev): a new loaded check goes in a file of its own, read with the tracked file as one set | [#3268](https://github.com/backspring-labs/squad-ops/issues/3268) |
| [#3256](https://github.com/backspring-labs/squad-ops/pull/3256) | fix(remote-execution): a cycle's cancel and a Campaign's abort stop the remote operations they own (SIP-0117 R5.30) | — |
| [#3264](https://github.com/backspring-labs/squad-ops/pull/3264) | feat(dev): read_cycle_views.py reads every view of a project's Campaign cycles and names where they differ | — |
| [#3259](https://github.com/backspring-labs/squad-ops/pull/3259) | fix(execution): an accepted qa hand-off reads accepted everywhere (#3000, SIP-0077 §24a) | [#3000](https://github.com/backspring-labs/squad-ops/issues/3000) |
| [#3258](https://github.com/backspring-labs/squad-ops/pull/3258) | fix(execution): a gate that can't read its recorded input ends the cycle as the environment's (#3128, SIP-0109 §24ei) | [#3128](https://github.com/backspring-labs/squad-ops/issues/3128) |
| [#3257](https://github.com/backspring-labs/squad-ops/pull/3257) | fix(execution): delivery, the proposal and the head check fail by name on an unreadable artifact, and a guard holds the rule (#3128, the rest of a run's reads) | — |
| [#3255](https://github.com/backspring-labs/squad-ops/pull/3255) | fix(dev): safe_merge.sh holds a merge lock, so two waiters released together don't merge into each other | — |
| [#3127](https://github.com/backspring-labs/squad-ops/pull/3127) | test(remote-execution): the path's _until asks at every turn, so a cut-off worker's case is decided by its lease | [#3110](https://github.com/backspring-labs/squad-ops/issues/3110) |
| [#3254](https://github.com/backspring-labs/squad-ops/pull/3254) | docs(plans): the 2.9 plan's adoption — SIP-0117's two placed rows, the portfolio and the ROADMAP row | — |
| [#3253](https://github.com/backspring-labs/squad-ops/pull/3253) | fix(execution): a recorded artifact the vault can't return ends the run by name (#3128, the run-level reads) | — |
| [#3252](https://github.com/backspring-labs/squad-ops/pull/3252) | feat(dev): safe_merge.sh, the merge check both lanes merge through | — |
| [#3249](https://github.com/backspring-labs/squad-ops/pull/3249) | docs(plans): the 2.9 plan, revision 3, adopted — the two lanes coordinated | — |
| [#3248](https://github.com/backspring-labs/squad-ops/pull/3248) | docs(plans): the 2.9 plan draft, revision 1 — what the 2.8.1 cut settled and placed | — |
| [#3247](https://github.com/backspring-labs/squad-ops/pull/3247) | docs(release): the v2.8.1 package — the cut's evidence, a screenshot, the records on the Release, and the cut's housekeeping | — |

## Improvement proposals amended in place

No lifecycle change — each was edited under the status it already had (a post-acceptance amendment, CLAUDE.md step 5a).

| Proposal | Status |
|---|---|
| [SIP-0077-Cycle-Event-System](../../design/sips/SIP-0077-Cycle-Event-System.md) | implemented |
| [SIP-0088-Agent-Runtime-Modes](../../design/sips/SIP-0088-Agent-Runtime-Modes.md) | accepted |
| [SIP-0090-Agent-Embodiment-Substrate](../../design/sips/SIP-0090-Agent-Embodiment-Substrate.md) | accepted |
| [SIP-0091-Duty-Durability-via-Temporal](../../design/sips/SIP-0091-Duty-Durability-via-Temporal.md) | accepted |
| [SIP-0092-Implementation-Plan-Improvement](../../design/sips/SIP-0092-Implementation-Plan-Improvement.md) | accepted |
| [SIP-0093-Multi-Role-Plan-Authoring](../../design/sips/SIP-0093-Multi-Role-Plan-Authoring.md) | accepted |
| [SIP-0101-Cycle-Replay-Harness](../../design/sips/SIP-0101-Cycle-Replay-Harness.md) | accepted |
| [SIP-0102-Ephemeral-Application-Sandbox](../../design/sips/SIP-0102-Ephemeral-Application-Sandbox.md) | accepted |
| [SIP-0105-Stack-Blueprint-Contract](../../design/sips/SIP-0105-Stack-Blueprint-Contract.md) | accepted |
| [SIP-0109-Campaign-Orchestration](../../design/sips/SIP-0109-Campaign-Orchestration.md) | accepted |
| [SIP-0110-Cross-Cycle-Memory](../../design/sips/SIP-0110-Cross-Cycle-Memory.md) | accepted |
| [SIP-0111-TensorFold-Provider-Adapter](../../design/sips/SIP-0111-TensorFold-Provider-Adapter.md) | accepted |
| [SIP-0112-Project-Lifecycle-Management](../../design/sips/SIP-0112-Project-Lifecycle-Management.md) | accepted |
| [SIP-0113-Outcome-Evaluation](../../design/sips/SIP-0113-Outcome-Evaluation.md) | accepted |
| [SIP-0115-Project-Goals-Backlog](../../design/sips/SIP-0115-Project-Goals-Backlog.md) | accepted |
| [SIP-0116-Agent-Skillsets](../../design/sips/SIP-0116-Agent-Skillsets.md) | implemented |
| [SIP-0117-Game-Development-Platform](../../design/sips/SIP-0117-Game-Development-Platform.md) | accepted |
| [SIP-0118-Game-Development-Capability](../../design/sips/SIP-0118-Game-Development-Capability.md) | accepted |
| [SIP-Agent-Comms-Delivery-Guarantees](../../design/sips/SIP-Agent-Comms-Delivery-Guarantees.md) | proposed |

## Cycle evidence

### `cyc_16ab654b904d`

**Verdict:** `accepted` · **Runs:** 4 · **Role:** counted

| | Checks |
|---|---|
| Verified | acceptance:count_at_least, acceptance_criteria_prose, expected_artifacts, no_self_mocking_tests, no_stub_fallback_tests, non_stub_files, scenario:S1:hint-visible, scenario:S1:hud-shown, scenario:S2:hint-text, scenario:S2:hud-shown, tests_pass |
| Failed | — |
| Required unmet | — |
| Never executed | — |

### `cyc_314e06cf7986`

**Verdict:** `blocked_unverified` · **Runs:** 4 · **Role:** counted

| | Checks |
|---|---|
| Verified | acceptance_criteria_prose, expected_artifacts, no_self_mocking_tests, no_stub_fallback_tests, non_stub_files, scenario:S4:clock-counting, scenario:S4:hud-shown, tests_pass |
| Failed | — |
| Required unmet | scenario:S3:hud-shown, scenario:S3:clock-visible |
| Never executed | scenario:S3:hud-shown, scenario:S3:clock-visible |

### `cyc_d3c5a3a2a31c`

**Verdict:** `accepted` · **Runs:** 1 · **Role:** counted

| | Checks |
|---|---|
| Verified | acceptance_criteria_prose, expected_artifacts, no_self_mocking_tests, no_stub_fallback_tests, non_stub_files, scenario:S3:clock-visible, scenario:S3:hud-shown, scenario:S4:clock-counting, scenario:S4:hud-shown, tests_pass |
| Failed | — |
| Required unmet | — |
| Never executed | — |

### `cyc_9c9153fc7648`

**Verdict:** `blocked_unverified` · **Cycle status:** `cancelled` · **Runs:** 4 · **Role:** diagnostic — fault-injected, non-counting: its verdict is not a verdict about the squad (#1251)

| | Checks |
|---|---|
| Verified | acceptance:count_at_least, acceptance_criteria_prose, expected_artifacts, no_self_mocking_tests, no_stub_fallback_tests, non_stub_files, scenario:S1:hint-text, scenario:S1:hud-enabled, tests_pass |
| Failed | — |
| Required unmet | — |
| Never executed | — |

### `cyc_acaa85ee4f01`

**Verdict:** `accepted` · **Runs:** 4 · **Role:** diagnostic — fault-injected, non-counting: its verdict is not a verdict about the squad (#1251)

| | Checks |
|---|---|
| Verified | acceptance_criteria_prose, expected_artifacts, non_stub_files, scenario:S1:hud-enabled, scenario:S1:lobby-text, scenario:S2:hud-enabled, scenario:S2:lobby-visible |
| Failed | — |
| Required unmet | — |
| Never executed | — |

### `cyc_359e79de8c36`

**Verdict:** `blocked_unverified` · **Runs:** 3 · **Role:** diagnostic — fault-injected, non-counting: its verdict is not a verdict about the squad (#1251)

| | Checks |
|---|---|
| Verified | acceptance_criteria_prose, expected_artifacts, non_stub_files |
| Failed | — |
| Required unmet | scenario:S1:hud-enabled, scenario:S1:lobby-text, scenario:S2:hud-enabled, scenario:S2:lobby-visible |
| Never executed | scenario:S1:hud-enabled, scenario:S1:lobby-text, scenario:S2:hud-enabled, scenario:S2:lobby-visible |

### `cyc_ef63a0ae8abf`

**Verdict:** `accepted` · **Runs:** 1 · **Role:** diagnostic — fault-injected, non-counting: its verdict is not a verdict about the squad (#1251)

| | Checks |
|---|---|
| Verified | acceptance_criteria_prose, expected_artifacts, non_stub_files, scenario:S1:hud-enabled, scenario:S1:lobby-text, scenario:S2:hud-enabled, scenario:S2:lobby-visible |
| Failed | — |
| Required unmet | — |
| Never executed | — |

### `cyc_98ce4f307810`

**Verdict:** `blocked_unverified` · **Runs:** 3 · **Role:** diagnostic — fault-injected, non-counting: its verdict is not a verdict about the squad (#1251)

| | Checks |
|---|---|
| Verified | acceptance_criteria_prose, expected_artifacts, non_stub_files |
| Failed | — |
| Required unmet | scenario:S1:hud-shown, scenario:S1:lobby-text, scenario:S2:hud-shown, scenario:S2:label-visible |
| Never executed | scenario:S1:hud-shown, scenario:S1:lobby-text, scenario:S2:hud-shown, scenario:S2:label-visible |

### `cyc_5521be52cb1e`

**Verdict:** `accepted` · **Runs:** 1 · **Role:** diagnostic — fault-injected, non-counting: its verdict is not a verdict about the squad (#1251)

| | Checks |
|---|---|
| Verified | acceptance_criteria_prose, expected_artifacts, non_stub_files, scenario:S1:hud-shown, scenario:S1:lobby-text, scenario:S2:hud-shown, scenario:S2:label-visible |
| Failed | — |
| Required unmet | — |
| Never executed | — |

## Screenshots

Of cycle `cyc_acaa85ee4f01` (diagnostic) — the 2.9 line's new proof is a candidate's own setup failure named at its file and line and repaired inside the run (SIP-0117 R5.32): this is the certification window's case 9, whose injected throw every play named and attributed on all six conditions, with one correction dispatched and the retest accepted. One task title naming a label of the private product is covered.

![prefect flow run a setup failure named in the run corrected and accepted](assets/prefect-flow-run-a-setup-failure-named-in-the-run-corrected-and-accepted.png)
*prefect flow run a setup failure named in the run corrected and accepted*
