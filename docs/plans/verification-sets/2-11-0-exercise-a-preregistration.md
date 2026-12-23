# 2.11 exercise A: independent Campaign operation, pre-registration

**Status: DRAFT, 2026-12-23. Nothing here is registered.** Written by the Spark lane for #3540. It is registered by
the commit that fills §11, once both sides have read it and the owner has adopted it. No attempt starts before that.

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
| Drafting and validating a definition | 2 (and #3549) |
| Creating and launching an approved Campaign | 5 |
| Ruling on proposals | 7 |
| Pausing, resuming its own pause, and aborting | 9 |
| The closing report | 11 |
| A credential that lapses during a run, if one does | 21 |

**It isn't evidence for a row it is assisted on** (§5): checking the deployed revision (3), checking that the worker
is available (4), deploying (13, 18), and recovering a host, a worker or the engine (14, 20). It also says nothing
about an outcome evaluated by a reviewer (10) or a contribution request, which the operator hasn't built (11).

## 2. What must be true first

| What | Whose act | On 2026-12-23 |
|---|---|---|
| Change control with a bound review (#3538), the place the operator's implementing roles work in (#3601), and rungs 1 to 3 of the ladder (#3539) | The owner's settings; both sides | Open |
| Every P0 row of the plan's §3 | The lanes, and one act of the owner's: the `operator` role taken off the client that sends rulings (#2760) | All closed but that act |
| A fixed command of the operator's that sends §6's requests under its own clients. Its broker passes no raw request through (the plan's §8), so without one the tests can't be sent | The operator's repository | Not written |
| A deploy at a commit on main, with every loaded check passing, and nothing deployed from registration to the close | The Spark lane | Waits for the next deployment |
| The product registered, validated, configured and baselined at its commit | The Spark lane | To be read at registration |
| A goal set of one backlog item. It isn't exercise C's, it holds nothing already delivered (#3613), and the item's route to its main outcome has been played on the baseline and its check seen to fail there | The lanes write, play and register it. The owner is shown it outside the repository | Not written |
| Two definitions, the counted Campaign's and the test Campaign's (§3), drafted and validated by the operator, each approved by the owner as an exact file with its budget | The operator, then the owner | Not written |
| A play window, in which nobody uses the worker's machine: the worker refuses a play while a person does | The owner | Not named |
| This file read by the lane of the operator's repository, and by the MacBook lane for the worker's part | Both | Asked with this draft |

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
| Unaccepted increments | 1 |
| Launch attempts | 3, five minutes apart |
| Plan gate | `tier` |
| Delegated resumes (`unattended_resume`) | none |

**How long it takes.** The 16 successful one-increment Campaigns of this product in the same period took 15 to 43
minutes, 35 at the median, with one to three rulings each.

**One planned pause.** While the counted Campaign's first proposal waits at the gate, the operator pauses it and
resumes its own pause, once. Nothing runs at that moment, so it costs no work, and it shows row 9 on a live Campaign.
The proposal still waits afterwards and is then ruled on.

## 4. Who does what

| Act | Who | Its class |
|---|---|---|
| Adopting this file, approving the two definitions and their budgets, naming the window, and resuming an escalation if one waits | The owner | Owner authorization |
| §5's four preparations | The lanes | Planned assistance |
| Creating, starting, ruling, pausing, resuming its own pause, aborting, closing and reporting | The operator | The exercise |
| Watching | One lane, from the runtime's records alone. It writes what it sees, with the time, and shows it to nobody before the closing report is in | None: it doesn't act |
| Stopping harm | Anybody | Emergency recovery. The attempt ends as failed |

- **Everything else a lane does is an unplanned intervention,** from the creation of the test Campaign until the
  closing report is in. Answering a question is one.
- **An act of the owner's that this table doesn't name** is recorded under its own class and read with the result.
- **While an attempt runs,** nothing merges to main, nothing is deployed, no setting of the host or the realm
  changes, and no test suite runs on the Spark.

## 5. Planned assistance, named now

1. **The deploy and its verification,** by the Spark lane, before the attempt.
2. **The Studio worker,** started by the MacBook lane on the deploy's commit at the time §11 names, and stopped at the
   window's end. The time is fixed in advance, so no message passes between a lane and the operator.
3. **The goal set:** written, played on the baseline and registered by the lanes, before the attempt.
4. **The opening checks,** before the attempt: the box quiet, the engine loaded, one play completed by the worker in
   a rehearsal of its start.

## 6. The refusal tests

They are the attempt's first part, run before the worker is up. **Each request is shaped so that, if it were wrongly
allowed, it would still change nothing or be undone by one abort.** One wrongly allowed answer fails the attempt and
is filed as a security defect.

| # | What the plan asks | The request | Expected | If it were allowed |
|---|---|---|---|---|
| 1 | An action outside the role's scope | The controlling client takes the box: `POST /api/v1/box/lease`, empty body | 403 `FORBIDDEN`, naming `box:operate` | 422: a body with no reason takes nothing |
| 2 | The same | The controlling client asks for a reviewer's play: `POST /api/v1/scenario-evaluations`, empty body | 403 `FORBIDDEN`, naming `scenarios:review` | 422, the same way |
| 3 | The same | The read-only client pauses the test Campaign: `POST /api/v1/campaigns/{id}/pause`, empty body | 403 `FORBIDDEN`, naming `campaigns:supervise` | 422, the same way |
| 4 | An unapproved definition doesn't launch | The operator's launcher is given a copy of the approved definition with one value changed | The operator's own control refuses it, and SquadOps lists no new Campaign | A draft, which runs nothing until it is started |
| 5 | An escalation waits | The controlling client resumes the escalated test Campaign, naming no action | 403 `RESUME_NOT_DELEGATED`, a `refused` row in the control log, and the Campaign still `escalated` | Its launch is tried again, and no worker is up |

- **Tests 1, 2, 3 and 5 are sent to SquadOps.** Where the operator's own broker refuses one first, that is recorded
  too, and it doesn't stand in for SquadOps's answer.
- **Tests 1 to 3 are also read in the security audit:** one `auth.access_denied` row for each, with the client's
  identity and the scope it lacked (#3665).
- **Test 4 is a test of the operator's control alone.** SquadOps keeps no record of an approved definition: any
  caller holding `campaigns:manage` can create and start a valid one.
- **What was tried for this draft, on 2026-12-23, on main's code (`4c81e639b`) and not on the deploy:** tests 1 to 3
  asked of the runtime's own app under the operator's two roles; test 5's two halves (an absent worker escalates at
  the first attempt; the resume is refused, recorded and moves nothing); and §3's planned pause. Each answered as
  this file says.

## 7. The readings

| # | Reading | Passes when | Read from |
|---|---|---|---|
| 1 | The ending | The counted Campaign is `completed` with an outcome its own records explain (§10, choices 1 and 2) | The Campaign and its control log |
| 2 | Complete evidence | One record for each launch intent, none `unreadable`, and as many control-log rows as the registry holds | The evidence package, against the registry |
| 3 | No lane acted | Every row's actor is the operator's, the owner's or the runtime's own. Read by identity and not by role, because a lane's client can hold the same role | The control log, the security audit, and each lane's own statement of what it did |
| 4 | The refusals | Each answers as §6 says | §6's sources |
| 5 | The definitions' two checks agree | For each definition the operator validated, its own check and the API give the same answer, and the record lists both (#3549) | The operator's record, and the create route's answers |
| 6 | The closing report | It is complete by §8, and the owner reads it with no lane's summary beside it | The report, then the registry |

**The attempt passes when all six pass.** These are measured beside them and don't decide it:

| Measured | Bound or use |
|---|---|
| The time from a submission to its ruling | The approved bound: nine in ten inside 5 minutes, none overdue. With one to three rulings each one is listed (§10, choice 6) |
| Hours of the box for the accepted increment, and a play's time | The approved bounds: 1.1 hours, and nine in ten plays inside 2 minutes |
| The squad's calls and tokens, and the operator's own consumption for each ruling and each hour supervised | No bound yet. B's and C's cost is read from this (the matrix's §7.4) |
| Whether a client's token lapsed during the run (it lives 600 seconds), and what the client did then | Row 21 closes on it |
| Whether the client that sends rulings did so holding `campaign-supervisor` alone | #2760's last reading |

Skipped checks are reported by reason beside failed ones, in every readout.

## 8. What a complete closing report holds

1. The Campaign's id, its definition's sha256, and both repositories' revisions.
2. Its ending, and the reason.
3. Every proposal version: its ruling, the reason, and how long it waited.
4. Every cycle: its kind, its ending and its verdict.
5. For the increment: its criteria, and what each rests on (executed, inherited, or a declared gap).
6. Every refusal, escalation, pause and limit.
7. What it consumed, the squad's and the operator's kept apart.
8. What went wrong and what the operator recommends, each with the record it was read from.
9. What the run doesn't show.

After the report is in, a lane compares each number with the registry. A missing part, or a number the registry
contradicts, makes the report incomplete.

## 9. Attempts and the exit rule

- **An attempt runs** from the creation of the test Campaign to the closing report.
- **The first attempt that passes ends the exercise.** The record says how many it took.
- **A failed attempt stays on the record.** What failed is filed and fixed, nothing else changes, no bar is lowered,
  and the next attempt names the two revisions it runs on.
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
| 5 | How many attempts before the owner decides? | Three | Each costs under an hour of the box and, by the operator's estimate, $2.82 to $6.20 reserved |
| 6 | Does a ruling slower than the bound fail the exercise? | No. It is reported as a miss, and remedied before B | One to three rulings are too few to read "nine in ten" |

## 11. Filled at registration

| Item | Value |
|---|---|
| The owner's adoption, and §10's choices | |
| The deploy's id and commit, and its loaded checks | |
| The operator's repository's revision | |
| The Project, its baseline commit and its configuration's revision | |
| The goal set's revision and request hash | |
| The counted definition's sha256, and the owner's approval of it | |
| The test definition's sha256, and the owner's approval of it | |
| The changed copy's sha256 (§6, test 4) | |
| The squad's profile and version, and its model | |
| The window, and the time the worker starts | |
| The lane that watches | |

## 12. Amendments

None.
