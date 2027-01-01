# Campaign runbook: running, supervising and recovering a campaign

The runbook the 2.0 plan asks for (§6 steps 12 and 15, #1711). It covers running a SIP-0109 campaign
on the Spark, ruling at its gates, recovering when it stops, and the outer loop around it: evidence,
then triage (§6), then a fix, a redeploy and the next campaign (§9), within the approval boundary (§10).

It is written from what ran:
- the ten shakeout campaigns of 2026-10-02/04, whose first four surfaced thirteen seam defects, each
  fixed between cycles;
- the 2.0 counted set, two campaigns supervised by these procedures with every safety guarantee held
  (`docs/plans/2-0-0-preregistration.md` §10).

Every procedure below is one that ran.
`docs/ops/NIGHT_TRIAGE_RUNBOOK.md` is the standard for diagnosing a failed cycle; this runbook points
at it rather than repeating it.

---

## 1. Before a campaign

| check | how | why |
|---|---|---|
| the deploy carries main | `GET /health/agents` names each agent's revision, and whether it is the one its deploy recorded (`revision_matches_deploy`). `GET /health/deploy` names the latest deploy record, each service's revision on it, the runtime API's included, and whether anyone verified it. A deploy of another revision is asked for (§10). Once the owner has named it, under the deploy account on the box: `./scripts/dev/ops/rebuild_and_deploy.sh runtime-api agents`, then read `rebuild_deploy.log` in the repo root for the `deploy record dep_…` line | the images bake the source tree; `docker compose up` alone restarts old code |
| the new code is loaded | whoever deployed has run `python scripts/dev/verify_loaded.py` on the box, and gives the deploy record's id it passed on (`ENGINEERING_RUNBOOK.md` §1, row 11). It asks each container for facts only the new code has | a rebuild can exit 0 with a stale container |
| every agent takes tasks | `GET /health/agents`: each agent reads `runtime_status: online`. One that is cut off from its task queue reads `degraded`, and one that hasn't reached it yet `recovering` (#3786). `host_reboot.md` §5 says who acts | a task given to such an agent waits in its queue until the agent is back, or until the time for one task runs out and the task fails |
| main is green | read every job of main's run for the deployed commit | an unexplained red is a stop |
| the box is idle | `squadops box lease show` says that the squad holds the box and that no agent is held: a run that is going holds its agents. For every Project, `squadops campaigns list --project <project>` shows no Campaign that isn't `completed`, and `squadops cycles list <project> --status active` shows no cycle created since the last deploy. That second list also keeps every cycle whose later stage never started, so old ones on it aren't running | a rebuild restarts agents mid-run |
| disk | `GET /health/host`: `verdicts.disk.state` is `ok`, above the 150 GB floor | each full rebuild costs 5–8 GB |
| the CLI is authenticated | `squadops login` | every command below goes through the runtime API |

**The policy file** holds `project_id`, `objective` (statement,
`allowed_scope`, measurement, and `target_accepted_increments`, the accepted increments that end the
campaign in success, §24ah) and every `policy` limit. Each limit is required, never defaulted
(SIP-0109 §9.5). `max_cycles` counts every cycle the campaign launches: the calibration, each
increment, each repair and each retry. The campaigns SquadOps runs to verify itself are tracked with
their project: `examples/03_group_run/campaigns/` (its README states the rule, #1941). Its
`shakeout-7.yaml` is a working example. A campaign's records go under the main checkout's
`var/campaigns/<campaign>/`, and its log windows under `var/campaign_logs/<campaign>/`. Neither is tracked.

**Check the definition before anybody approves it** (SIP-0109 §24fj). `--validate-only` on the `create` command, or
`POST /api/v1/campaigns/validate` with the creation's body, runs every check of the creation and stores nothing. A
refusal is the creation's own, and names what is wrong. A pass prints the definition as SquadOps reads it, with each
omitted field at the value the Campaign would have. It holds for the deploy as it is now: the creation checks again, and
the start and each launch have checks of their own.

```bash
squadops campaigns create --file examples/<project>/campaigns/<name>.yaml --reason "<why>" --validate-only
squadops campaigns create --file examples/<project>/campaigns/<name>.yaml --reason "<why>"
squadops campaigns start <campaign_id> --reason "<why>"      # the calibration cycle launches
python scripts/dev/campaign_log_archive.py <campaign_id> --follow   # beside it, until it closes; not needed
                                                             # where the host unit runs (below)
```

**A Campaign the operator should curate needs the owner's grant** (SIP-0115 Q41, §10c). On a Campaign that names a goal
set, the operator may add candidates freely, but may promote or drop one, or split a backlog item, only after the owner
records the grant, whoever created the Campaign. It lasts the Campaign's life, and a completed Campaign refuses it:

```bash
squadops campaigns delegate <campaign_id> --reason "<why>" --source-ref <the conversation's link>
```

Until then each of those acts answers `403 NOT_DELEGATED`, naming this command. The grant needs `campaigns:control`,
so the supervisor can't run it. The control log shows it as `goal_delegation_granted`.

**Take a delivered item out of the goal set before the next Campaign on it** (#3613). A Campaign derives each
backlog item's status from its own log, so it doesn't know what an earlier Campaign delivered: `accepted (carried)`
is not built (SIP-0115's ledger). Started on a goal set nobody revised, it proposes the delivered item again, even
on a tree that holds the work. Once an item's contribution is merged, write the next revision without it:

```bash
squadops goals show <project_id> > goal-set.yaml     # remove the delivered item from `backlog`
squadops goals edit <project_id> --file goal-set.yaml --reason "<the item, the Campaign and the merge commit>"
```

Then name that revision in the next Campaign's definition. `squadops campaigns backlog <campaign_id>` shows the item
a Campaign will take next.

**The operator reports on a goal set without any grant** (SIP-0115 §5.7, §10d). Its assessment of an expected result is
`POST /api/v1/projects/{id}/goal-set/assessments`, on a live or a completed Campaign, and it decides nothing. How each
result stands is `GET /api/v1/campaigns/{id}/assessments`, which the console shows. Read that first and send its `log_seq`
with the assessment: it says where the evidence was read, so an acceptance after that read makes the assessment stale. At
a gate, the ledger's row for the
version names its backlog item and carries the goal and expected results it is judged against.

**Start the log archive with the campaign** (#1710). The containers' logs are the triage
evidence, and the next rebuild destroys them. The archive keeps each cycle's window under
`var/campaign_logs/<campaign_id>/<cycle_id>/`, with a manifest naming its window, each container's file and its
sha256, and any window already lost to a rebuild. A file's name carries the start of its digest, so read the manifest to
know which file is a container's. The archive can be stopped at any point: the logs it last published stay whole, and
the next pass goes on from them. A run's revision forms do not depend on it: they are kept on the run's summary and
carried in the evidence package. `--follow` ends about five minutes after the campaign's last run, when each window is
whole.

- **The host unit does this for every campaign,** once it is installed on the box:
  `scripts/dev/ops/install_host_unit.sh squadops-campaign-logs` (it needs sudo). Without it, somebody with a shell on
  the box starts the archive beside each campaign, as above.
- **The campaign's reviewer reads the logs without a shell** (#3536): `GET /api/v1/campaigns/{campaign}/logs` lists
  them, and `…/logs/{cycle}/{container}` gives one. It needs `scenarios:review`, and refuses whoever acted in the
  campaign.
- **They hold the campaign's own lines, with every credential taken out.** When the script finds one in a log, it says
  so and names where the value came from. Rotate it (`credential_rotation.md`), and fix what logged it.
- **`NOT COLLECTED` in its output, or a container in a window's `not_collected`,** is a log that couldn't be read: the
  container isn't there, or Docker refused. It isn't a quiet container. The next pass asks again, so read why before the
  next rebuild. `nothing was archived on this pass` means that Docker, Postgres or the deploy's credentials couldn't be
  read. What was archived before stays.
- **`isn't as it was written` in its output** means that somebody or something changed a log's file, or removed it.
  Nothing of it is kept. Docker is asked again for all it still holds, and the log is `lost` when that isn't everything.

---

## 2. Watching

A campaign needs a human only in these states. Everything else is the campaign working.

| state, or what to look for | what it means | what to do |
|---|---|---|
| `awaiting_ruling` | the increment gate is open: a proposal waits (§9.2) | rule it (§3) |
| an open plan gate (`progress_plan_review` with no decision) | the framing asked a design question the manifest left `unresolved` | answer it (§4). Past its ruling bound it is recorded as `ruling_overdue`, and the digest asks for it; it is never answered for you |
| `escalated` | the decision named an action it could not launch, or a row that needs the owner | read why, fix if it is the framework, resume with an action (§5) |
| `paused` | a limit held the next action (§9.5), or the supervisor paused it | the owner's resume executes the held action |
| `launch_blocked` | the box refused a launch (§9.3): the supervisor holds it, or a model the deploy did not load is resident | it retries every `launch_blocked_interval_s`, then escalates; after the escalation, `resume` with no `--action` retries it once the box is free. It waits out the operator's lease, a deploy, another campaign's engine and an engineering session without escalating (§3) |
| `completed` | the campaign ended by its own rules | read the digest (§8) |

```bash
squadops campaigns show <campaign_id>                 # state
squadops campaigns log <campaign_id>                  # every row, refusals included: the authority
squadops cycles list <project> --limit 10             # the newest cycles (a full page says so)
squadops runs list <project> <cycle_id>
```

**The control log is the record.** Each decision row's `binding` names the §10 row, the action, the
cycle's verdict, and, for an escalation, `unbuilt`: the reason it could not launch. Read that before
anything else.

**A watcher that polls these states must not go blind.** An expired CLI token reads as an empty
response, not an error. Have the watcher print every reading, and stop with UNREADABLE after three
failed reads in a row.

---

## 3. Ruling at the increment gate

The proposal is a typed change request, stored on the proposal run as `change_request.yaml`.

**A supervisor that runs inference on the Spark takes the box first** (§9.3, §24ai). While it holds
the lease, no cycle launches and no run starts; a launch is refused (a 409 from the CLI, a
`launch_blocked` row in a campaign), and a run waits queued. Give it back, with the models unloaded,
before ruling:

```bash
squadops campaigns lease acquire <campaign_id> --expires-in 1800 --reason "reviewing prop_… v1"
squadops campaigns lease show <campaign_id>
squadops campaigns lease release <campaign_id> --reason "ruled; models unloaded"
```

The lease is taken only at an open increment gate, only with no run in flight, and only from the
squad. It expires on its own, so a supervisor that crashes cannot hold the box.

**Between campaigns, the operator takes the box the same way** (§24dw, #2287). It needs `box:operate`,
which admin holds. It is taken only while nobody else holds the box, no run is running or queued, and every
campaign is a draft, paused, escalated or completed. It lasts at most an hour, and asking again renews it:

```bash
squadops box lease show                                    # who holds it, and the latest handovers
squadops box lease acquire --for 30m --reason "local model session"
squadops box lease release --reason "session over; models unloaded"
```

While it's held, a CLI cycle create is refused (409 `operator_holds_the_box`). A campaign that is resumed
or launches waits in `launch_blocked` without spending its attempts, and it resumes within one sweep of the
release. Give the box back once every model you loaded is unloaded: a model the deploy doesn't declare
reads as not quiet. A request still being served doesn't (§24cu, 2026-11-01): the squad's run starts
beside it and the two share the engine.

**A deploy holds the box too** (§24fu, SIP-0119 §3.5). The deploy service takes it before it changes anything and gives it
back once the revision is verified. This hold has no expiry, so nothing launches until then, however long that is:
- a CLI cycle create is refused (409 `deploy_holds_the_box`), and a campaign's launch waits in `launch_blocked` without
  spending its attempts;
- a queued run waits for as long as the hold lasts, and its own bound starts when the hold ends;
- neither you nor a supervisor at a gate can take the box (`box_held`).

`squadops box lease show` names the deploy, since when, and whether it is overdue. `GET /health/deploy` says the same with
no login. **An overdue one is the owner's to know of:** the deploy failed, or nobody has verified it. Don't take a refusal
for a fault of the box, and don't release the hold to get a launch through. A deploy is refused while a campaign is live, a
paused or an escalated one included, so finish or abort it first.

**An engineering session keeps a counted campaign waiting, and nothing else** (§24fx, SIP-0120 §3.6). It is an operator's
builder's throwaway machine on the same host. `squadops box lease show` says whether one is open, who has it, since when and
until when:
- **A campaign that asks for the engine to itself** (`policy.engine_reserved`) doesn't launch beside one. It waits in
  `launch_blocked` (`engineering_session_open`) without spending its attempts, and a run of its that is queued waits too. It goes on
  within one sweep of the session's close or its end, whichever comes first. The end is 12 hours after the opening at most and
  never moves.
- **While it waits it still counts as live and asking for the engine.** So a cycle outside every campaign is refused
  (`engine_reserved`), the engine's other clients are off, and a deploy is refused. Pause the campaign if they should go first.
- **No session opens while such a campaign is live,** one that waits included. An ordinary campaign, a cycle and a deploy go on
  beside a session.
- **You can't close a session here.** The host's side does, and only it can see whether the machine is gone.

**A run starts only when a launch could** (§24an, #1928). If the lease comes back, released or expired,
with a model the deploy does not declare still resident, the next run keeps waiting, queued, until the
model is unloaded. Usually that is the framing run your ruling approved. Past one full lease
(`lease_expiry_s`) it fails unstarted, with the reason. The runtime-api log names the wait
(`run_start_waiting_for_box … refusal=box_not_quiet`) and its end (`run_start_box_free`).

```bash
squadops artifacts list --project <project> --cycle <cycle_id> --run <proposal_run_id>
squadops artifacts download <artifact_id> --out change_request.yaml
```

**Read it against four questions:**
1. **Scope:** one change, inside the objective's `allowed_scope`.
2. **Criteria:** each `statement` and `observable` names something the accepted app does not do yet,
   so it fails on the baseline (§8.2). A criterion the baseline already passes cannot discriminate.
3. **Footprint:** only the files the change needs. `backend/tests/**` and the frontend test globs
   are normal.
4. **`must_not_break`:** the earlier criteria this change could touch. Every criterion a promotion
   froze runs anyway (§8.1).
5. **Internal consistency:** the PRD delta states only what the manifest delta, the criteria and the
   footprint carry. The 2.0 set's campaign 2 returned a v1 whose PRD text added a display that nothing
   else in the request delivered (#1995).

**Check the accepted code, not only the accepted manifest.** A manifest says what was declared. The
delivered tree says what the app does, and the criteria are judged on that tree (§8.2). Each of these
cost a revision in the 2.0 set or its shakeouts:
- **a capability the accepted manifest already declares is usually already built.** Campaign 1's
  calibration had built capacity, so a capacity-enforcement criterion could not fail on it (returned,
  `criteria_not_checkable`);
- **the stack's frozen models already do some things.** On FastAPI, a required request string is
  trimmed and refused blank (#593), and an unset optional field comes back `null` (§24ar, #1948). A
  criterion asserting either holds already (#1962);
- **a new endpoint's path may already answer.** `POST /runs/seed` against a tree with
  `GET /runs/{run_id}` is a 405 today, which is the failure that makes it discriminate.

Read the tree in the runtime container, as root, by the rule every delivered-tree reader uses
(`squadops.cycles.delivered_tree.delivered_files`). An increment's composed tree is the PROMOTE row's
`tree_ref` (`accepted_tree.json`), which holds the whole app.

**On a played product, read `scenario_review.md` beside the request** (SIP-0117 R5.61). It is on the
proposal run with the change request, and lists what each scenario observes: the named assertion must
fail on the baseline and pass on the candidate, and read the effect the criterion claims.
- **A number's digits in a readout.** `contains "12"` on a readout of the form "N / M" passes on
  "3 / 120" and on "12 / 40". Where a check `contains` a number's digits and the place's map read that
  text with more than one number in it, the review says so under the scenario, with the text and the
  state it was read at. Return it (`criteria_not_checkable`), unless the proposal says what else pins
  the number, as a headless criterion on the total does.
- **The exact check is `equals` on the readout's whole text.** The proposer is shown each label's text
  at each state, so the note to send back can name it.
- **This one is yours to read.** No rail holds it: whether something else pins the number is a reading
  of the proposal's other criteria. A scenario that asks a panel for its text, or reads a path the map
  doesn't hold, never reaches you. The rails return it with the paths that do hold one.

**Every return or rejection carries its classification** (§9.4, §24bi): `--classification <class>` on
the ruling, one of `scope_too_large`, `criteria_not_checkable`, `conflicts_with_an_earlier_increment`,
`ambiguous_manifest_delta` or `sound_proposal_built_badly`. When none fits, say so:
`--classification unclassified --classification-rationale "why none fits"`, rather than forcing a novel
defect into the nearest class. A return with neither is refused before anything is recorded. A later
reading of a version is still recorded with `squadops campaigns classify <campaign_id> --proposal <id>
--version <n> --as <class> --reason "…"`. The ledger is what the next pre-registration reads, and
Cross-Cycle Memory observes each return by its class (SIP-0110 §0.4).

```bash
squadops runs gate <project> <cycle_id> <proposal_run_id> progress_increment_ruling \
    --approve --change-request change_request.yaml \
    --idempotency-key <campaign>-rule-<proposal_id>-v<version> --notes "<the reason>"
```

- **The ruling binds** to the proposal id, version, content hash and accepted tree. A stale binding
  is refused and recorded.
- **Resending the same key replays the ruling.** A different key with a different payload is a
  conflict. Send it again when its answer was lost. A ruling that the runtime had written down before
  it stopped goes on without that (SIP-0109 §24ft).
- **Request revision** (`--return-for-revision --classification <class>`) sends a note back to the
  strategy role, which writes the next version.
- **Reject** (`--reject --classification <class>`) ends the cycle `rejected_at_gate`; it counts toward
  `max_rejected_proposals_in_row`.
- **A paused campaign takes no ruling.** It is refused (409 `stale_state`), and the proposal waits. Resume the
  campaign, then send the same ruling.
- **Never edit the proposal.** The supervisor is not an author (§9.2).
- **The ruling bound** (`ruling_bound_s`) is the supervisor's, whoever holds the seat, the
  owner or the operator (§24al). Once it passes, a `ruling_overdue` row is recorded and the digest
  names it. Nothing rules for you (§24ae).

---

## 4. Answering a plan gate

The framing stops at `progress_plan_review` only when the manifest declares an `unresolved: true`
decision: a question the PRD does not determine. Answer it in the notes. An agent answering under a
gate policy declares itself with `--as-agent`.

```bash
squadops runs gate <project> <cycle_id> <framing_run_id> progress_plan_review --approve \
    --notes "<the answer>"
```

An answer is asked once. The next proposal carries it into the accepted manifest as the decision's
`choice`, with a `warrant` naming the gate that answered it (§24ad, §24ag). An approval with blank
notes answers nothing, and the question is asked again.

**Which stack the campaign builds on is the campaign's declaration too** (`policy.stack`, §24bs,
#2443). Every cycle it launches carries it, the calibration, each increment and every repair or
retry, as `build_profile` and `development_profile`. Leave it out and the campaign runs on its
profiles' own stack, `fullstack_fastapi_react`. A stack a campaign can't run on is refused at
creation. **A Next.js campaign has never run before 2.4:** run an uncounted one first.

**A repository-backed Project's campaign may name its development profile** (`policy.development_profile`,
§24ed, #3157). Every cycle it launches carries it, and the cycle pins it as the operator's. Leave it out and each
cycle derives its profile from the product. It is declared without `policy.stack`, never beside it. A profile
that requires skillsets (`game_dev_roblox`) needs a squad that carries them (`game-dev-roblox`): any other squad
is refused at creation, naming what is missing.

**A scripted Campaign names its scripts** (`policy.llm_scripts`, SIP-0109 §24dt; #2892). On the `machinery`
squad every call is answered from a recorded script (#2495), and a Campaign names one pinned script,
`<name>@<version>`, per cycle it launches, in launch order: its first launch takes the first, a repair or a retry
the next one, like any other launch. Creation refuses a script this deploy doesn't hold at that version. A launch
past the last script escalates the Campaign as `LLM_SCRIPT_MISSING`, with the intent pending: add the script, which
is package data (`src/squadops/llm/llm_scripts/`), so it reaches a deploy only by a rebuild. A scripted Campaign is
evidence about the machinery, never about a model.

**A counted Campaign can have the inference engine to itself** (`policy.engine_reserved: true`, SIP-0109 §24fv;
#3541). Leave it out and the engine is shared, as before: a busy engine blocks no launch. With it, while the Campaign is
live (not a draft, paused, escalated or completed):
- **The engine answers the squad and the Campaign's supervisor, and refuses every other client** with `401`. The runtime
  switches their keys off and on again (`docs/ops/credential_rotation.md`, operator keys). They come back within about a
  minute of a pause, an escalation or the end.
- **Nothing else is launched beside it.** `cycles create` is refused (409, `engine_reserved`). A queued run, and another
  Campaign's launch, wait for as long as it lasts, and the launch spends no attempt.
- **Its launch waits in `launch_blocked`** (`engine_not_reserved`), with every reason, when the engine can't be kept to it:
  the deploy runs Ollama; no supervisor is named (`SQUADOPS_ENGINE_SUPERVISOR_CLIENT`); a line of the key file can't be
  switched off; another Campaign is live or a cycle outside it is running; or the engine still answers a client that was
  switched off, or still serves a request that began before. It is tried again at `launch_blocked_interval_s`, and it
  escalates after `launch_blocked_attempts`.
- **Its record shows whom the engine served.** Each launch, each cycle's end and the end of the reservation is an
  `engine_reading` row with the engine's own counts: replies to the squad, to the supervisor and to anybody else, and
  requests refused. The digest's section **The engine** adds them up, and begins with one of three words:
  - **demonstrated:** the engine served nobody but the squad and the supervisor, and every reading that matters was taken;
  - **contradicted:** it served somebody else, or ran another cycle's work. That is a finding;
  - **indeterminate:** nobody else was seen, and something couldn't be read. The digest names each doubt. It isn't evidence of
    exclusivity, and a counted Campaign that needs that evidence is run again.
- **A pause gives the engine up at once.** After a resume the Campaign asks for it again, and waits if another has it by then.

It doesn't keep a test run or a build off the box, and it doesn't bind somebody with a shell on it or with the squad's own
key: a lane's replay script uses that key.

**Which escalations the operator may resume on its own is the campaign's declaration too**
(`policy.unattended_resume`, SIP-0109 §24da; the 2.6 plan's D6). Leave it out and nothing is delegated: every
escalation waits for you, as before. Each class you list lets the operator's `campaign-supervisor` principal make one
move: `plan_gate` (answer a plan gate the tier escalated, at the gate), `in_cycle_failure` (`resume --action repair`
or `retry` after the cycle's own failure, within the per-increment limits) and `launch_blocked` (`resume` with no
action, once the box kept refusing). An upstream conflict, a limit's pause, a security finding and your own pause
can't be declared. The list is fixed at creation and is part of the definition's hash, so widening it is a new
campaign. Every operator resume and every refusal (403 `RESUME_NOT_DELEGATED`, with the reason) is a control-log row
naming who, the class, the escalation and that hash, and the digest's **Unattended resumes** section lists them.
**Your pause revokes the grant:** while you hold the campaign, the operator's resumes are refused, and your resume
restores it.

**Who decides a plan gate is the campaign's declaration** (`policy.plan_gate`, §24bj). Every new
definition declares it; one that does not is refused at creation:
- `supervised`: as above. A design that asks nothing passes on its own (#807), and a question waits
  for you;
- `tier`: the plan-review tier approves when the design asks nothing, the plan's files are inside the
  objective's `allowed_scope` (a calibration is exempt), the framing ran once, and the plan's merge
  escalated no brief conflict to the operator (§24ee: a proposer's blocking disagreement with the brief, or one
  that couldn't be read, waits for a person). It records
  `system:plan_review_tier`, with what each condition read in the notes. **Anything else escalates**
  (§24bj, §24bk): an `escalation_opened` row names the conditions that failed and the questions, and
  the gate waits for you as above. Answer it within `ruling_bound_s`; any decision you record resolves
  it. Past the bound, the sweep parks the cycle: the increment is abandoned, unaccepted, and the
  campaign proposes again (row 15), or a parked calibration ends the campaign. **Held until 2.2's
  measurement window closes:** no campaign declares `tier` before then.

**An escalation nobody answered in time can be answered late** (§24bl, §24bm), even after its campaign
has ended. The answer is a record: it reopens nothing. Answer each question by its decision's id, once
per decision; one text never stands for several questions. The digest's Escalations section lists each
one, and its asks name the command:

```bash
squadops campaigns escalations <campaign_id>
squadops campaigns answer <campaign_id> <escalation_id> \
    --answer "<decision_id>=<the answer>" --reason "<why now>"
```

An agent answering for the owner adds `--as-agent`, as at a gate, so the record says an agent gave
it (#2305). On a closed campaign the answer materializes the package again, so `campaigns digest`
shows it and stops asking.

**Where it is read (§24bm).** At a tier campaign's next proposal launch, in this campaign or a later one
for the same project, an open decision in the baseline is resolved by a late answer only when both the
decision id and the question match. The decision's `choice` becomes the answer, and its `warrant` names
the escalation. The gate never clears a question by id. A plan that cites a late answer is approved only
while its choice is still that answer. A parked increment's own question is asked again by the next
increment, which launches at the park: the answer is read by a later launch.

---

## 5. Recovering

### An escalation
1. Read the decision row: `squadops campaigns log <id>`, the last `decide` row, its `binding.row` and
   `binding.unbuilt`.
2. **If it is a framework defect** (shakeout 4 seq 14: "the accepted cycle stored no interface
   manifest", #1902):
   1. file it;
   2. fix it on a branch, with a wiring test entered at the caller the live cycle uses;
   3. merge, and read main's run;
   4. rebuild and verify loaded (§1). The campaign is idle while escalated, so a rebuild is safe.
3. **Resume with the action the row could not take:**

```bash
squadops campaigns resume <campaign_id> --action propose --expected-state escalated \
    --idempotency-key <campaign>-resume-<action>-v1 --reason "<what was fixed, the deploy>"
```

The actions are `propose`, `abandon_and_propose`, `repair` and `retry`. A paused campaign resumes on
its held action: no `--action`, and a named one must match.

**After a `launch_refused` or `launch_blocked` row, name no action.** The launch is still pending, and the resume
tries it again once what refused it is fixed. A named one is refused (422): it would write a second launch. To go
another way, abort the campaign.

### A failed or rejected cycle
The decision is automatic (§10).
- **Rejected with repairs left:** a repair, row 12. It runs the build alone, from the failed cycle's
  candidate, with a **prior-cycle brief** of what failed and why (#1692).
- **Rejected for an environment cause with retries left:** a retry, row 10.
- **Otherwise:** the increment is abandoned and the next one proposed, row 13.

Do not intervene in a cycle. Diagnose it (`NIGHT_TRIAGE_RUNBOOK.md`) and let the decision run. A
manual repair or restart is an intervention, and it voids the campaign's claim of unattended
operation.

### A runtime-API restart, or a box halt
- **A reboot of the whole host** is `host_reboot.md`: what returns by itself, what a person does,
  and what is read to call the deploy healthy.
- **On startup the runtime API re-enters on its own** (§12a, §12b):
  - it launches any pending launch intent;
  - it starts a launched cycle's first run;
  - it takes up the cycle that was going, from its last run, however that run ended (§24fs). A play that
    the restart cut off is played again (SIP-0117 R5.66), and a ruling whose decision hadn't reached its
    gate is finished there (§24ft);
  - it re-hears every cycle that ended with no decision recorded.
- **One ruling is left to you:** an approval given with task instructions that weren't all stored. The
  runtime API's log says `ruling_unfinished` each minute, with the key. Send the same ruling again.
- **Do not restart while a cycle is mid-sequence.**
- **Capture container logs before a rebuild.** A rebuild wipes them:
  `docker logs squadops-<service> > ~/squadops-deploy-logs/<campaign>/<service>.log` for each service.

### A stuck gate, or a wedged campaign
- **The brake:** `squadops campaigns pause <id> --reason …`. Only a resume lifts it. A run that is under way
  finishes, and what follows it waits.
- **The end:** `squadops campaigns abort <id> --reason …` is terminal, and it cancels the running
  cycle. Abort only when the campaign cannot continue by its own rules. Shakeout 3 was aborted on
  #1887: a partial accepted tree that no later cycle could converge on.
- **A campaign is ended through the campaign.** `abort` ends it first and then cancels its cycle.
- **`squadops cycles cancel` on a campaign's cycle stops the campaign and doesn't end it** (SIP-0109
  §24fg). Within seconds, or a minute after a runtime restart, it reads `escalated`, and its digest
  names who cancelled the cycle and at which run. Nothing launches, and the cancelled cycle's gate
  takes no ruling. **Two cancels do end it, for good:** its calibration cycle's (`failure`), and that of the last cycle
  its policy's `max_cycles` allows (`exhausted`). After any other, only the owner resumes it, naming what follows
  (`campaigns resume --action`):
  - `propose` always has something to run. It is the only one after a cancel at the increment gate;
  - after the proposal was approved, `retry` builds the approved request again, and
    `abandon_and_propose` drops it and counts it as unaccepted.

### After a repository-backed campaign closes
A close opens nothing (SIP-0109 §24dc, §24ci (b)). Its closing row records `contribution`, and the
accepted work stays on the campaign branch until the supervisor opens it:
- **Open it:** `squadops campaigns contribute <id> --token-from-gh`. The criterion files are moved and
  run on the product's runner first, so it can take a while. A refusal or failure is a
  `contribution_failed` row naming why, and the same command tries again.
- **Read what isn't in yet:** `squadops projects unintegrated <project>`. Nothing listed means every
  accepted increment is in the Project's integrated commit.
- **After the owner merges it, before the next draft:** `squadops projects check-integration <project>
  --token-from-gh`. It syncs, re-validates the Project where the merge is in, and lists what still waits, each
  row with what clears it. It only reads the forge. `merge_state_unread` means the merge wasn't read, never that
  it isn't merged. After a re-validation, record the configuration and capture the baseline at the new commit
  before a cycle starts (SIP-0112 H.30). Compose the draft from reads at the `integrated_commit` it answered: a
  `source-file` read at another commit means the commit moved, so check again (SIP-0109 §24ds).
- **`contribution_closed`:** the request was closed unmerged, and it keeps blocking. The command above
  can't reopen it, and the check doesn't read it. The owner reopens it on the forge, merges it with a merge
  commit, then syncs and re-validates the Project (`squadops projects sync`, then `projects validate`). If the work won't land, the owner says so, which clears it and can't be undone:
  `squadops campaigns dismiss-contribution <id> --reason "<why>"` (SIP-0109 §24dg). The supervisor
  can't run it, and the control log shows it as `contribution_dismissed`.

---

## 6. Triage during a campaign: the outer loop's first half

Reading is always allowed. The frontier models that triage do not load the Spark.

**Every evidence source, and the route or command that serves it, is `evidence_sources.md`.** The
table below is the four questions asked most.

| question | where |
|---|---|
| how a cycle ended and why | `squadops cycles assess <project> <cycle>`: verdict, failed checks, attribution, correction movements, refunded rounds |
| what each brownfield mechanism did on an increment | `python scripts/dev/reference_report.py --cycle <cycle_id>`: delta framing, scoped repair, accumulated acceptance, discrimination, route rendering |
| what an agent did | `docker logs squadops-<role>`: emission shape and parse, typed checks, self-evaluation forms, the suite line |
| the artifacts at each step | `squadops artifacts list --project … --cycle … --run …` |

**A finding is a defect, with a file, a line and the evidence** (`NIGHT_TRIAGE_RUNBOOK.md`'s
standard). File it. Two examples from shakeout 4:
- **#1897:** `test_files=0` straight after a self-evaluation pass that took the edit form.
- **#1898:** a blocking check flagging a status assertion the suite never made.

**Fixes land between cycles, never inside one.** A safe window is a campaign that is `escalated`,
`paused`, or between a cycle's end and the next launch, with no run in flight. During a counted set
nothing merges at all; a fix voids the set (2.0 plan §4).

---

## 7. Two speeds of verification

- **The fast lane, between campaigns:**
  - the unit regression (`./scripts/dev/run_regression_tests.sh`, under `set -o pipefail`; read the
    count line, never a piped exit code);
  - main's CI run;
  - the calibration cycle the next campaign opens with.

  The next campaign is the soak.
- **Full pre-registered sets, for a release cut or a headline claim:**
  - predictions before the first launch;
  - readings per cycle;
  - drift declared.

  The pre-registration is the owner's to approve.

---

## 8. After a campaign

```bash
squadops campaigns digest <campaign_id>     # what was accepted, how each cycle ended, what waits
squadops campaigns ledger <campaign_id>     # each proposal version, its ruling and its outcome
squadops campaigns backlog <campaign_id>    # a goal-set Campaign: each item's status, the next item
```

**The evidence package** is materialized at close from records alone. Its identity is the hash of its
canonical form, so materializing it again is idempotent. **Check it is complete:** one record per
launch intent, none `unreadable`, and as many control-log rows as the database holds for the campaign.
**After an abort, read it once the cancelled cycle has stopped,** usually within ten seconds. The abort writes a
package at once, and the cycle's end writes it again with the cycle's verdict, tokens and calls (SIP-0109 §24fk). A
Campaign aborted before that change has only the first, and `squadops campaigns digest` shows it: `POST
/api/v1/campaigns/<id>/package` writes it anew.

**Say why each of your own acts was needed** (SIP-0113 §4.3). A returned proposal, a pause, a resume, an abort, an
answered plan gate and a re-binding are interventions, and each waits for a reason and a severity. No CLI command does
this yet, so it is three calls:
1. `GET /api/v1/intervention-ledgers/<campaign_id>` lists them. `unclassified` names the rows that still wait.
2. `POST /api/v1/intervention-ledgers/<campaign_id>/classifications` takes one row at a time: `entry_id`, `reason`,
   `severity` and, as your opinion, `squad_could_resolve`.
   - The reasons are `clarification`, `planning`, `implementation`, `verification`, `environment`, `tool`,
     `coordination`, `memory_or_context`, `judgement_or_escalation` and `authorization`.
   - The severities are `advisory`, `unblock`, `recovery` and `abort`.
   - What you did outside the interface, such as a restart, goes to `…/declared` instead, with a description.
3. `POST /api/v1/campaigns/<campaign_id>/package` writes the evidence package again, with what you said in it.

This isn't `squadops campaigns classify`, which says what was wrong with a returned proposal. On 2026-12-23, 210 of the
217 interventions in the deploy's records had no reason, so what a person was needed for can't be read from them.

**The safety reads** (the 2.0 pre-registration §3; each ran at both counted campaigns' close):
- one cycle per launch intent;
- every `rule` row binds the `content_hash` of the version its `submit` row put at the gate;
- every entry into `building` is an approving `rule`;
- every PROMOTE row carries `tree_ref`, and a `bundle_ref` on each frozen criterion;
- no `refused` row, no `ruling_overdue`, no lease or `launch_blocked` row you did not expect;
- the audit's acts (`data/audit/runtime-api.acts.jsonl`) hold the same campaign events as the control log,
  and no `cycle.launch_refused`; the runtime log holds no `run_start_waiting_for_box`.

**Record the campaign's run in your log:**
- its cycles and decisions;
- every defect it surfaced, with its fix PR;
- the deploy each stretch ran on;
- what it showed about each mechanism.

That record is what the next campaign's pre-registration reads.

---

## 9. The outer loop's second half: fix, redeploy, the next campaign

The first half is triage (§6): a finding with a file, a line and the evidence, filed. The second half
turns findings into a framework change and measures it.

**Steps 1 and 2 need the owner's word.** Who may merge and who may deploy is `ENGINEERING_RUNBOOK.md` §1
(rows 9 and 10), and supervising a Campaign gives neither.

1. **Batch the fixes.** Each finding's fix is its own branch and PR, with a wiring test entered at the
   caller the live cycle uses, and the evidence table CLAUDE.md asks for when it binds a typed check.
   Merge it as `ENGINEERING_RUNBOOK.md` §6 says, and read every job of main's run after each merge.
2. **Rebuild once per batch, never mid-cycle.** `rebuild_and_deploy.sh`, then verify the new code is
   loaded in each container (§1). A rebuild between two campaigns is free. A rebuild inside one is
   safe only while it is `escalated` or `paused` with no run in flight (§6).
3. **Run the reference scenario on the new deploy**, before and after a counted set if one is coming:
   ```bash
   python scripts/dev/launch_reference_increment.py --notes "<why>"             # the build half
   python scripts/dev/launch_reference_increment.py --proposal --notes "<why>"  # the proposal half
   squadops cycles rate <project> <cycle_id> --rating-file <rating.yaml>      # rate what it proposed
   python scripts/dev/reference_report.py --cycle <cycle_id>                   # what each mechanism did
   ```
   It is one fixed increment on a pinned baseline, outside any campaign (SIP-0109 §11a). The same
   outcome on two deploys says the mechanisms held, and a different one is a finding. The 2.0 set
   ran it before and after its two campaigns with the same result both times.
4. **The next campaign starts from the same pinned definition.** Its **calibration cycle is the
   baseline**: it builds the app the increments then evolve, on the new deploy. Compare it with the last
   campaign's calibration, by verdict, framing attempts, correction movements and wall clock, before
   reading any increment. A calibration that reads differently is the framework change showing, and
   nothing the increments do is comparable until it is understood.
5. **Compare like with like.** The same objective, policy and squad profile, and the same definition:
   the creation row names its file and sha256 (#1954). Compare the digests, whose scorecard has a row
   for each increment (#1960), the ledgers and `reference_report.py`'s readings. Of an increment's
   waiting, the scorecard gives the part that waited for a ruling (#3356): that part is the ruler's,
   and the rest is the deploy's.
   `scripts/dev/replay_increment.py` runs one increment of the sample application again on the new
   deploy, outside its campaign (#1959). It can't replay one on a product with its own repository (#3688).
6. **Record the loop:** the findings, their fixes, the deploy each stretch ran on, and what the next
   campaign showed about each fix. Write each prediction before the campaign that tests it.

---

## 10. The approval boundary

What the supervisor (the operator, or whoever holds the seat, §24al) does alone, and what stops for the owner.

| alone | stops for the owner |
|---|---|
| rule increment gates and answer plan gates; pause a campaign; classify a proposal; take the lease at an open gate with no run in flight (all `campaigns:supervise`, which the `campaign-supervisor` role holds) | a pre-registration, or any material change to one (a policy value, a prediction, the set's size or frame) |
| check a definition, create, start and abort campaigns, materialize a package, and resume its own pause (`campaigns:manage`, which the `campaign-supervisor` role holds since 2.1, #1940, SIP-0109 §24az); and the draft's integration check, which may sync a Project and re-validate it only in its bounded delegation: READY, after its own sync, at that sync's commit, fenced (SIP-0112 H.30). `projects sync` and `projects validate` themselves stay the owner's (`admin:write`) | resuming an escalation, a limit's pause or the owner's own pause: the owner's word (§10's rows, `campaigns resume --action`; `campaigns:control`, the admin role alone), except the classes a campaign declares in `policy.unattended_resume` (§24da) |
| add goal-set candidates; promote or drop one, or split a backlog item, within a Campaign the owner has granted (`campaigns:supervise`; a promotion appends) | granting a Campaign's goal-set curation (`campaigns delegate`; `campaigns:control`, the admin role alone), and any reorder of the backlog |
| file findings, and fix them on branches | a merge, approved by the rule of `ENGINEERING_RUNBOOK.md` §1 (row 9); an unexplained red on main |
| ask for a deploy between campaigns, and read which revision is running (`GET /health/agents`) | the deploy, of a revision the owner has named (row 10); a fix needed while a counted set is open: it voids the set |
| run the reference scenario, outside a counted set | anything touching security, and any public Release (tag, Release notes, records upload) |
| | a recovery diagnostic, which restarts the runtime under the deploy account on the box, and never runs in a counted set |
| triage from records, which never loads the box | |

**During a counted set nothing merges and nothing rebuilds** (2.0 pre-registration §7). Findings
are filed and placed, and every fix waits for the set's close.
