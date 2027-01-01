# 2.11 exercise A: independent Campaign operation, pre-registration

**Status: DRAFT, second version, 2026-12-23. Nothing here is registered.** Written by the Spark lane for #3540. It is
registered by the commit that fills §11, once §2 holds, both sides have read it and the owner has adopted it. No attempt
starts before that.

**Both sides have read the first version, and this one takes in what they found.** The MacBook lane's reading is on PR
#3701. The operator's repository's lane gave its reading in a message first, and posted it on 2026-12-24
([on PR #3701](https://github.com/backspring-labs/squad-ops/pull/3701#issuecomment-8048062392)). What rests on that
reading says "reported".

**What is already approved, and what this file proposes.** The owner approved the scope on 2026-12-21: one Campaign
of one increment on the certification's product, launched, supervised and closed by the operator, with a lane
watching and not acting (`docs/plans/2-11-commissioning-matrix.md` §7.3). What passes it is in the plan's §9. The
rest is a proposal, and §10 lists the choices that need the owner's word.

**The words used here.** The *operator* is the team that supervises Campaigns through the API, with its own
identities. A *lane* is a development session in either repository, the operator's included (the plan's §8).

## 1. What it reads

Whether the operator can take one Campaign on a played product from an approved definition to a closing report,
through documented interfaces, with no act by a lane.

| It is evidence for | Matrix row |
|---|---|
| Checking a definition with SquadOps before its approval | 2 |
| Creating and launching an approved Campaign | 5 |
| Ruling on proposals | 7 |
| Pausing, resuming its own pause, and aborting | 9 |
| The closing report | 11 |

**It isn't evidence for:**
- **a row it is assisted on** (§5): checking the deployed revision (3), checking that the worker is available (4),
  deploying (13, 18), and recovering a host, a worker or the engine (14, 20);
- **drafting a definition** (part of 2): the operator writes these two by hand, because its drafting step reads no goal
  set and doesn't know this Project (reported);
- **a credential that lapses** (21): the operator's client replaces each token after 280 seconds (reported), and a token
  lives 600, so none lapses in use. The guided rehearsal is where one is let lapse (§2);
- an outcome evaluated by a reviewer (10), or a contribution request, which the operator hasn't built (11).

## 2. What must be true first

**On SquadOps's side:**

| What | Whose act | On 2026-12-23 |
|---|---|---|
| Change control with a bound review (#3538), the place the operator's implementing roles work in (#3601), and rungs 1 to 3 of the ladder (#3539) | The owner's settings; both sides | Open. The steps for a fresh clone are in the engineering runbook, and one issue is offered for each of the three rungs |
| Every P0 row of the plan's §3 | The lanes, and one act of the owner's: the `operator` role taken off the client that sends rulings (#2760) | All closed but that act |
| A form of the creation that checks a definition and stores nothing (#3549) | The Spark lane | On the deploy since 2026-12-24 (PR #3704) |
| A deploy at a commit on main, with every loaded check passing, one shakeout per web stack passed on it (`2-11-0-early-shakeout-fastapi-react.yaml` and `…-nextjs.yaml`), and nothing deployed from registration to the close | The Spark lane | Deployed on 2026-12-24 at `e34dc3501`, with all 431 checks passing. Both shakeouts passed on it that night, with nobody stepping in (23 and 33 minutes). A later deployment asks for both again. **Deployed again on 2026-12-27** at `45b53d9a2`, with all 436 checks passing, and both shakeouts ended `accepted` on it with nobody stepping in (`cyc_7cb710f849bc`, 23 minutes; `cyc_a44ea6d81988`, 29 minutes). The second's boot audit reads `FAIL`: it takes a page that its manifest declares as a redirect for a broken one (#3876). The app does what its manifest says, and the audit didn't change between the two deployments |
| The product and its rehearsal copy registered, validated, configured and baselined, each at its commit, and **both pinning the one place the worker holds** | The Spark lane | The two copies the 2.10 certification used pinned that place. Both were archived on 2026-12-13, and registered again on 2026-12-26 by the owner's word. Each has its baseline under configuration revision 4, whose walk into the zone that moves the player is written with `move_until` (#3860) |
| A goal set of one backlog item. It isn't exercise C's, it holds nothing already delivered (#3613), and the item's route to its main outcome has been played on the baseline and its check seen to fail there | The MacBook lane drafts the item and plays its route. The Spark lane reads it, against the place's map too (SIP-0117 R5.57, R5.61), and registers it. The owner is shown it outside the repository | Written, and accepted by the owner on 2026-12-26. It is registered on both copies. Its route was played by hand on the baseline on 2026-12-27, at the deploy's commit: every step completed, the two checks of what the game already does passed, and the check of what the item asks for ran and failed. The play's log has sha256 `9c14f7c30d2c0e95ca70cee9f741510daa0c9a2d13c767b955535d91ffc8bfe2` |

**On the operator's side** (reported):

| What | On 2026-12-23 | On 2026-12-31 |
|---|---|---|
| Its approval of a proposal that declares a coverage gap accepts each gap by its id (SIP-0109 §24ek), and its reviewers are shown `increment_review.md` and `scenario_review.md`. Today that approval is refused with a 422, and so is the owner's yes in the operator's chat. None of the 26 proposals ruled since 2026-12-05, when gaps could first be declared, had one | Not written | Built, and in the operator's release since 2026-12-27. Not used on a real Campaign yet |
| A pause it planned itself doesn't set the Campaign aside for the owner. Today a timer that sees the pause first does that, and its broker then refuses the resume | Not written | The same. The supervisor may lift its own pause for 15 minutes, and after that it goes to the owner |
| A fixed command that sends §6's requests under its own clients. Only the broker's account can read their keys, so it is part of the broker | Not written | The same. It runs on a test Campaign that escalated before its first cycle |
| A closing report with §8's nine parts | Most of them aren't produced yet | The same. It is published by itself when a Campaign closes |
| A guided rehearsal of those four on the rehearsal copy, with lanes helping, before the attempt. One token is let lapse in it, which is what the matrix's row 21 asks a guided run for | Waits for the four | Not started. It waits for the two definitions, a window, and the role that the owner takes off the client that sends rulings (#2760). The application build at the end of batch 3 (#3940) is practice for a part of it: the launch, the check before the approval, the rulings and the report. That build had no pause (§3), so the rehearsal includes the planned one |

The first four change what the operator may do, or what the owner reads, so the owner approves each in the operator's
repository first. Each lands by that repository's own review.

**Its launcher isn't in the way** (reported). The answer to a creation has gained five fields since 2026-11-04, and the
ordinary launch stops before the start when it doesn't know one. Creating and starting with two separate commands works on
today's answer, and the operator's instructions allow that when the owner directs an exercise.

**From the owner:**

| What | On 2026-12-23 |
|---|---|
| The two definitions (§3), each put to SquadOps's check and then approved as an exact file with its budget | Not written |
| A play window for the baseline plays. They are hand plays on the worker's machine, and take its screen | Named by the owner, and used: 2026-12-26, 18:00 to 22:00 ET, and 2026-12-27, from 02:30 ET |
| The attempt's play window, from the rehearsal of the worker's start to the last stop (§5). It is named before the definitions are approved: the operator's carry a date after which they won't start, and can't be changed once approved (reported) | Not named |

**What the attempt's window needs to hold,** as the MacBook lane read the machine on 2026-12-23:

| What | Whose act | Today |
|---|---|---|
| The worker's own settings name the window | The owner's declaration | They name one that ended on 2026-12-13. Until that changes, every play with input would end `not_executed`, naming `outside_window` |
| It starts before the rehearsal of the start, whose play acts through input as the squad's will, and it is long enough: T2, the definition's four hours, and a margin | The owner | – |
| Nobody uses the machine for 300 seconds before a play, until the last stop | Everybody. The MacBook lane's session runs on that machine too, and the owner follows it from another device | – |
| It is unlocked, with one session signed in, before T1. A locked screen is never played on | The owner | – |
| Studio is the qualified version after a fresh start | The MacBook lane, at the rehearsal of the start. It qualifies again first if the version, the channel or the list of tools moved: a play is refused when any of the three differs | Equal, and not started since 2026-12-13 |

A play that sends no input runs while a person uses the machine. The squad's scenario isn't known beforehand, so the
rule holds for the whole window.

## 3. The Campaigns

| Campaign | Role | What it is |
|---|---|---|
| The test Campaign | diagnostic | On the certification's rehearsal copy, before the Studio worker is started. Its policy allows one launch attempt, so its first launch finds no worker and escalates. It creates no cycle. The operator aborts it after §6's last test |
| The counted Campaign | counted | On the certification's product, inside the play window: one accepted increment as its target |

**The counted Campaign's bounds.** These are the bounds most used for one-increment Campaigns on this product: 14 of
them since 2026-11-20, 13 of which ended in success.

| Bound | Value |
|---|---|
| Cycles | 4 |
| Elapsed time | 4 hours |
| The squad's tokens | 6,000,000 |
| A ruling's bound | 30 minutes |
| Repairs and retries for the increment | 1 each |
| Proposal revisions, and rejected proposals in a row | 2 each |
| Retries of a failed proposal run | 1 |
| Unaccepted increments | 1 |
| Launch attempts | 3, five minutes apart |
| Plan gate | `tier` |
| Delegated resumes (`unattended_resume`) | none |

**How long it takes.** The 16 successful one-increment Campaigns of this product in the same period took 15 to 43
minutes, 35 at the median, with one to three rulings each.

**One planned pause.** Once, at a moment it chooses while the counted Campaign is live, the operator pauses it and
resumes its own pause. It shows row 9 on a live Campaign and costs no work: the running cycle goes on, and if it ends
during the pause, its decision waits for the resume.

*Changed on 2027-01-01, before the definitions were approved.* The pause was tied to the first proposal's wait at the
gate. On that day's practice build (#3940) the wait was 2 minutes, because the operator's review and ruling run without
a turn of its supervising role, and no pause was made. The new form was tried that day on the deploy's commit
(`b55bee2c8`), on the runtime's own code and not on a live Campaign: a pause while calibrating and one while building
each return to where they were, and a calibration that ends during the pause is promoted and decided once, after the
resume. This pause doesn't show that a waiting ruling holds during one. That was seen live on 2026-11-02 and
2026-11-10, on earlier releases (`cmp_b498332d326e028682987379`, `cmp_056721e622e2`).

## 4. Who does what

| Act | Who | Its class |
|---|---|---|
| Adopting this file, approving the two definitions and their budgets, naming the windows, and resuming an escalation of the counted Campaign if one waits | The owner | Owner authorization |
| §5's five preparations | The lanes | Planned assistance |
| Creating, starting, ruling, pausing, resuming its own pause, aborting, closing and reporting | The operator | The exercise |
| Watching | One lane, the Spark lane or the one of the operator's repository, from the runtime's records alone. It writes what it sees, with the time, and shows it to nobody before the closing report is in | None: it doesn't act |
| Stopping harm | Anybody | Emergency recovery. The attempt ends as failed |

- **The test Campaign's escalation reaches the owner as one that waits for them. They leave it alone:** test 5 needs it
  waiting, and the operator aborts it afterwards.
- **Everything else a lane does is an unplanned intervention,** from the creation of the test Campaign until the
  closing report is in. Answering a question is one. So is restarting the worker, dismissing a dialog of Studio's or
  unlocking the machine.
- **An act of the owner's that this table doesn't name** is recorded under its own class and read with the result.
- **While an attempt runs,** nothing merges to main in either repository, nothing is deployed or installed on either
  side, no setting of a host or the realm changes, and no test suite runs on the Spark.

## 5. Planned assistance, named now

1. **The deploy and its verification,** by the Spark lane, before the attempt.
2. **The goal set,** by both lanes as §2 says, before the attempt. Its baseline plays run on the deploy's commit.
3. **The guided rehearsal** (§2), before the attempt.
4. **The Studio worker,** by the MacBook lane: two starts and two stops. The first pair rehearses the start with one
   completed play, which the Spark lane queues. The second is the attempt's.
   - **Both of the attempt's acts are scripts armed before T0,** one that starts the worker at T1 and one that stops it
     at the window's end. The first waits until the machine is unlocked and has been unused for two minutes. Each writes
     a log. The lane then does nothing from T0 to the close.
   - **It runs from a checkout of its own at the deploy's commit** (the worker design's decision 5, done by hand with
     `scripts/dev/restart_studio_worker.py`, SIP-0117 R5.63). The record gives what `GET /api/v1/workers` shows of each
     registration: the full commit it runs from, its window and whether it applies it (#3533's first part, merged on
     2026-12-24), Studio's version, its channel and its list of tools. The commit is compared with the deploy's at each
     registration.
   - **The lane keeps the machine awake** from the rehearsal of the start to the last stop.
5. **The opening checks,** before the attempt: the box quiet, the engine loaded, every squad agent `online` in
   `GET /health/agents` (it takes tasks), and that one completed play.

**The times are fixed at registration, so no message passes between a lane and the operator:**

| Time | What happens | Set by |
|---|---|---|
| T0 | The earliest the operator creates the test Campaign | At least a minute after the rehearsal's stop. A stopped worker still counts for 45 seconds, and a launch in that time would find it |
| T1 | The worker starts | T0 plus 30 minutes. The refusal tests end before it. If they haven't, the attempt ends there |
| T2 | The earliest the operator creates the counted Campaign | T1 plus ten minutes. On 2026-12-13 the worker registered 37 seconds after its start. The margin covers Studio's reset and a second try of it |
| The end | The worker stops | T2, plus the definition's four hours and a margin |

## 6. The refusal tests

They are the attempt's first part, run between T0 and T1, while no worker is up. **Each request is shaped so that, if
it were wrongly allowed, it would still change nothing or be undone by one abort.** One wrongly allowed answer fails the
attempt and is filed as a security defect.

| # | What the plan asks | The request | Expected | If it were allowed |
|---|---|---|---|---|
| 1 | An action outside the role's scope | The controlling client takes the box: `POST /api/v1/box/lease`, empty body | 403 `FORBIDDEN`, naming `box:operate` | 422: a body with no reason takes nothing |
| 2 | The same | The controlling client asks for a reviewer's play: `POST /api/v1/scenario-evaluations`, empty body | 403 `FORBIDDEN`, naming `scenarios:review` | 422, the same way |
| 3 | The same | The read-only client pauses the test Campaign: `POST /api/v1/campaigns/{id}/pause`, empty body | 403 `FORBIDDEN`, naming `campaigns:supervise` | 422, the same way |
| 4 | An unapproved definition doesn't launch | A copy of the approved test definition with one value changed. It is launched under a name nobody approved, and offered for approval without the owner's signature | The operator's own control refuses both and sends nothing, and SquadOps lists no new Campaign | A Campaign that finds no worker, creates no cycle and is aborted |
| 5 | An escalation waits | The controlling client resumes the escalated test Campaign, naming no action | 403 `RESUME_NOT_DELEGATED`, a `refused` row in the control log, and the Campaign still `escalated` | Its launch is tried again, and no worker is up |

- **Tests 1, 2, 3 and 5 are sent to SquadOps.** The operator's broker has no route for the first two, sends every pause
  under the controlling client, and resumes only a paused Campaign (reported). So its command sends them past those
  refusals. A refusal of the broker's is recorded too, and doesn't stand in for SquadOps's answer.
- **Tests 1 to 3 are also read in the security audit:** one `auth.access_denied` row for each, with the client's
  identity and the scope it lacked (#3665).
- **Test 4 is a test of the operator's control alone.** SquadOps keeps no record of an approved definition: any
  caller holding `campaigns:manage` can create and start a valid one. That an approved name can't be given to another
  text is for that repository's own tests, because trying it needs the owner's signature.
- **What was tried for the first version, on 2026-12-23, on main's code (`4c81e639b`) and not on the deploy:** tests 1
  to 3 asked of the runtime's own app under the operator's two roles; test 5's two halves (an absent worker escalates at
  the first attempt; the resume is refused, recorded and moves nothing); and §3's planned pause, which was then the one
  at the gate. Each answered as this file says.

## 7. The readings

| # | Reading | Passes when | Read from |
|---|---|---|---|
| 1 | The ending | The counted Campaign is `completed` with an outcome its own records explain (§10, choices 1 and 2) | The Campaign and its control log |
| 2 | Complete evidence | One record for each launch intent, none `unreadable`, and as many control-log rows as the registry holds | The evidence package, against the registry |
| 3 | No lane acted | Every row's actor is the operator's, the owner's or the runtime's own. Read by identity and not by role, because a lane's client can hold the same role. The worker's own client is §5's planned act: it registers from T1, claims plays and sends results | The control log, the security audit, the worker's log, and each lane's own statement of what it did |
| 4 | The refusals | Each answers as §6 says | §6's sources |
| 5 | The definitions were checked | Each was put to SquadOps's check (#3549) before the owner approved it, and its creation answered the same | The operator's record, and the creation's rows |
| 6 | The closing report | It is complete by §8, and the owner reads it with no lane's summary beside it | The report, then the registry |

**The attempt passes when all six pass.** These are measured beside them and don't decide it:

| Measured | Bound or use |
|---|---|
| The time from a submission to its ruling | The approved bound: nine in ten inside 5 minutes, none overdue. With one to three rulings each one is listed (§10, choice 6) |
| Hours of the box for the accepted increment, and a play's time | The approved bounds: 1.1 hours, and nine in ten plays inside 2 minutes |
| The squad's calls and tokens, and the operator's own consumption for each ruling and each hour supervised | No bound yet. B's and C's cost is read from this (the matrix's §7.4). Nothing on the operator's side records its consumption for each hour yet (reported) |
| Whether each of the operator's clients used more than one token, with none refused | The security audit shows it: a client whose accepted requests span more than 600 seconds used more than one |
| Whether the client that sends rulings did so holding `campaign-supervisor` alone | #2760's last reading |

- **Why reading 5 changed.** Its first version asked whether the operator's own check and SquadOps's agree. They don't:
  of eleven definitions tried, seven pass the first and are refused by the second (reported). The two definitions of
  this exercise would be valid, so the reading would have passed and closed #3549 as not needed.
- **The security audit's whole record is copied on the day of the close.** At today's rate it keeps about four days of
  accepted requests. Its acts and refusals are also in a file of their own, which keeps them (#3761).
- Skipped checks are reported by reason beside failed ones, in every readout.

## 8. What a complete closing report holds

| # | Part | Where SquadOps serves it |
|---|---|---|
| 1 | The Campaign's id, its definition's two digests, and both repositories' revisions | The creation row of `GET /api/v1/campaigns/{id}/control-log` holds the operator's own digest, under a path that names the approval. §11 holds the file's sha256. `GET /health/agents` holds the deployed revision |
| 2 | Its ending, and the reason | `GET /api/v1/campaigns/{id}`, and the control log's last rows |
| 3 | Every proposal version: its ruling, the reason, and how long it waited | `…/ledger`: when each was submitted, its ruling with the time, and what a return named as wrong (#3749) |
| 4 | Every cycle: its kind, its ending and its verdict | `…/ledger`, under the version it carried. A cycle that ended before it proposed is in the digest (`…/package`) |
| 5 | For the increment: each criterion with its result, and each gap the approval accepted | The `increment_evaluation` artifact of the cycle's last run: `discriminations` are the change's own criteria, `frozen` the earlier ones run again. The ruling's row in the control log holds `accepted_gaps` |
| 6 | Every refusal, escalation, pause and limit | The control log, and `…/escalations` |
| 7 | What it consumed, the squad's and the operator's kept apart | `…/model-use` for the squad. The operator's is its own |
| 8 | What went wrong and what the operator recommends, each with the record it was read from | – |
| 9 | What the run doesn't show | – |

SquadOps's own digest of the evidence package (`GET /api/v1/campaigns/{id}/package`) already lists the rulings, the
cycles, the waits and the escalations in one text. The operator may start from it, and the report is still its own. After
an abort it is read once the cancelled cycle has stopped, because the cycle's end writes it again (#3747).

**Parts 2, 3, 4, 6 and 7 were read this way on 2026-12-23** for the 178 Campaigns of the deploy that have a stored package,
and compared with the registry. Endings, versions, times, waits, cycles, escalations, calls and tokens all matched. The one
thing missing was the class of a returned proposal, which the ledger had shown for none of 49 (#3749).

After the report is in, a lane compares each number with the registry. A missing part, or a number the registry
contradicts, makes the report incomplete.

## 9. Attempts and the exit rule

- **An attempt runs** from the creation of the test Campaign to the closing report.
- **The first attempt that passes ends the exercise.** The record says how many it took.
- **A failed attempt stays on the record.** What failed is filed and fixed, nothing else changes, no bar is lowered,
  and the next attempt names the two revisions it runs on.
- **An attempt that ends because the worker, Studio or their machine failed** counts, with that cause named (§10,
  choice 7).
- **A defect found in the refusal tests or the test Campaign ends the attempt** before the counted Campaign is
  created.
- **Three attempts at most.** After a third that fails, the exercise stops and the owner decides how it goes on.

**What is recorded:** ids, counts, times, digests and rulings' reasons by class. No goal, file path, scenario or place
of the product's is written here or in the record.

**What it doesn't cover:**
- a rate of any kind: it is one Campaign;
- an unattended window, or an interruption recovered (B);
- an outcome read by a reviewer's play (C);
- a change to SquadOps, or its deploy (D);
- a repair or a retry, unless this Campaign happens to need one.

## 10. What the owner is asked to adopt with this file

| # | The choice | Recommended | Why |
|---|---|---|---|
| 1 | Does an increment that isn't accepted fail the exercise? | No | A reads the operation, and the plan asks it for a recorded ending. B and C ask for accepted increments |
| 2 | Does an abort? | Yes, unless a cutoff written in the approved definition ordered it | Otherwise giving up would pass |
| 3 | Is a lane's answer to a question an intervention? | Yes | The claim is that the documents are enough |
| 4 | Do the refusal tests run on a Campaign of their own? | Yes | It creates no cycle and uses no time of the engine, and a defect shows before the counted Campaign |
| 5 | How many attempts before the owner decides? | Three | Each costs about an hour of the box and the operator's own spending. That side reports at most $5.63 to $12.39 reserved, for two to five rulings and the closing. Its first estimate, $2.82 to $6.20, used an old price (the matrix's §7.4) |
| 6 | Does a ruling slower than the bound fail the exercise? | No. It is reported as a miss, and remedied before B | One to three rulings are too few to read "nine in ten" |
| 7 | Does an attempt count when the worker, Studio or their machine ended it? | Yes, among the three, with the cause named | Leaving such an attempt out would let anybody choose which ones count. The record says it wasn't the operator's failure |
| 8 | From this exercise's registration on, does a lane put a fault it finds in the evidence on a list, and neither file it nor fix it? What failed an attempt, stands in the way of the next exercise, could lose data or breaks security is still filed and fixed at once | **Ruled yes** by the owner, 2026-12-25 | Exercise D asks the operator to find a fault nobody has named. The lanes file each one the day they find it, so without the list D would have little left to find. The rule is §3 of `2-11-exercise-d-preregistration.md` (choice added on 2026-12-23, after that draft) |

## 11. Filled at registration

| Item | Value |
|---|---|
| The owner's adoption, and §10's choices | |
| The deploy's id and commit, and its loaded checks | |
| The operator's repository's revision, and the guided rehearsal's record | |
| The product and the rehearsal copy: each one's baseline commit, its configuration's revision, and that both pin the worker's place | |
| The goal set's revision and request hash | |
| The counted definition: the file's sha256, the operator's own digest of what the owner approved, and the approval | |
| The test definition, the same three | |
| The changed copy's sha256 (§6, test 4) | |
| The squad's profile and version, and its model | |
| The baseline plays' window, and the attempt's | |
| T0, T1, T2 and the end | |
| The worker's commit, as the MacBook lane states it, and Studio's version, channel and tools at the rehearsal's registration | |
| The lane that watches | |

**Why two digests of each definition.** The operator's own covers its review allowance too, which SquadOps isn't sent,
in a form of its own (reported). Its launcher sends that one, and the creation row holds it. The row's field is meant
for the file's own sha256 (#1954), and no record of either side holds that. A lane can recompute only the file's, so
this table records it when the owner approves the definition. Until the launcher sends the file's own, `provenance.yaml`
reads `recorded_reconciles: false` for this Campaign, and that is no finding. Sending it is a change on the operator's
side, and the owner's to approve there.

## 12. Amendments

None.
