# 2.11 exercise C: gameplay certification, pre-registration

**Status: DRAFT, first version, 2026-12-23. Nothing here is registered.** Written by the Spark lane for #3540. The MacBook
lane has read what it says of the worker, and the operator's side has read all of it. What they found is in the text, and
what only the operator's side can know is marked "reported"
([its reading, posted on 2026-12-24](https://github.com/backspring-labs/squad-ops/pull/3732#issuecomment-8048062696)). Reading 8 of §8 was added after both had read it. The file is
registered once everything in §2 is complete, and it runs after exercise B. It is written this early because what it needs
from people takes longest to prepare: two goal sets, a held-out set for each by somebody who is no lane, and three play
windows.

**What is already approved, and what this file proposes.** The owner approved the exercise as the 2.10 certification's
third attempt, with its criteria unchanged and the operator supervising (the plan's D2), its scope (2026-12-21,
`docs/plans/2-11-commissioning-matrix.md` §7.3), and the rules of its held-out plays
(`docs/plans/2-11-held-out-evaluation-design.md` §6). The rest is a proposal, and §9 lists the choices that need the
owner's word.

**What it builds on.** The claim, and how each of its lines is read, are the certification's
(`2-10-0-certification-preregistration.md` and `2-10-0-certification-preregistration-2.md`). They hold here unless this
file replaces them. Exercise A's file holds what the exercises share: the words used, who does what (§4), what stops an
attempt, the closing report (§8), and attempts (§9).

## 1. What it reads

Whether the operator can supervise a Campaign that improves a played product three times in a row, judged by checks that
nobody who builds the product has seen.

| The claim's line | It is met when | Read from |
|---|---|---|
| Three consecutive useful improvements | The counted Campaign accepts three increments, with none unaccepted between them, and the owner's play finds each one useful | The control log, and reading 3 of §8 |
| At least two change gameplay, and one of those extends an earlier one | Each ruling names its increment's class before development, and the owner's reading agrees | The rulings, and reading 3 |
| Each is verified by play and replayed | Its own named checks fail on the baseline and pass on the candidate, and every earlier increment's pass again on it | The `increment_evaluation` artifacts |
| A seeded gameplay defect is recovered through the intended path | §5 | The seeded Campaign's record |
| Everything is on the record | As readings 2 and 6 of exercise A | The evidence package, and the closing report |

**Every line has to be met.** In 2.10 a line could be reported as not met and the release still cut. Here an attempt that
completes with one unmet isn't a passed exercise (D2).

**It also closes rows 4, 6, 8, 10, 22 and 23 of the matrix,** by §8's readings. It isn't evidence for a second game, for a
rate of any kind, or for a deploy by the operator.

## 2. What must be true first

| What | Whose act | On 2026-12-26 |
|---|---|---|
| Exercise B has passed | Both sides | Not run |
| The six rows the first two attempts left (the plan's §2) | The lanes | Five are closed: #3491 was read live on 2026-12-26 (§5). The sixth is §3's third rule |
| The reviewer's held-out play, read live with its refusals and its sweep (`2-11-held-out-acceptance-preregistration.md`). Its second sitting is in one of §6's rehearsals | Both sides. The owner approves the set it is read with | Built, and in service since 2026-12-24, with the worker on the same commit. It waits for a holder of the reviewing role |
| The worker's window and commit, a gap in its connection, and why it stopped, served by the API (#3533's reporting, #3554) | The MacBook lane | Built, and in service since 2026-12-24 (PR #3800, SIP-0117 R5.62), with why a running worker reads offline and whether it applies its window. PR #3813 (R5.64) adds that a worker outside a window it applies says so and claims nothing. **The gap was read live on 2026-12-26:** the route named the one call that went unanswered, at the time in the worker's own log, and no other call lapsed in two hours. So #3554 no longer holds this exercise up |
| A cycle's logs, served by the API (#3536) | The Spark lane | Built, for the reviewing role alone, and merged on 2026-12-26 (PR #3666). It waits for a deployment, and for the host unit that keeps the logs, which the owner installs or has installed |
| The engine kept to the counted Campaign (#3541) | The Spark lane. The owner approved the design on 2026-12-25 | Built, and merged on 2026-12-26 (PR #3842, SIP-0109 §24fv). It waits for a deployment, one live try, and a key for each of the operator's roles that uses the engine. The Campaign's definition then says `engine_reserved: true` |
| **Two goal sets of three items** (§3) | The lanes. The owner is shown them outside the repository | One is drafted, and its routes have been played. The other isn't written |
| **A held-out set for each goal set** (§4) | The owner, or the person the owner names | **Nobody is named, and nothing is written** |
| Two private copies of the game at the certification's baseline commit, one to count on and one to rehearse on | The Spark lane | Not made |
| The rehearsals (§6) | The operator, with lanes helping | Not run |
| **Three play windows:** one for the goals' routes and the held-out sets' trials; one for the rehearsals; and about eight hours for the counted day | The owner names each, the counted day before they approve the definition (§4) | None named |

**On the operator's side** (reported), beside what exercise A needs:

| What | On 2026-12-23 |
|---|---|
| Its reviewers' instructions agree with the bar for a ruling (§7). They say today that test design is no reason to return a proposal | The owner decides it there first |
| Each ruling names its increment's class, which §1's second line reads | Nothing asks for it yet |
| **More than five rulings in one Campaign.** The sixth review request is refused for its size (exercise B's §2), and the operator then pauses the Campaign, which ends the attempt. If half the proposals are returned, as 13 of the last 26 were, three accepted increments need six rulings, and about half the attempts stop there | Tried. The owner decides the change there first |
| Its reads of `GET /api/v1/workers`, of `GET /api/v1/box/lease`, of a cycle's plays and of a Campaign's model use. Its roles hold the rights | Not written |
| The custodian of the held-out plays: an account, files and a program of its own, and its own client in the realm, which the owner creates. A person's sign-in ends after 30 idle minutes, and an increment takes longer | Not built |
| Its roles kept from test runs and builds on the box, which the engine's keys don't cover (#3541) | Not built |
| The command that sends reading 5's request (§8) | Not built |

## 3. The goals

The 2.10 attempts paid for the first five rules (`2-10-0-certification-record.md` §3 and §10). The sixth is new.

1. **Every rule in an item is the game's own or the owner's.** No lane, squad or operator invents one.
2. **No squad has been shown the item.** The first attempt's set and both rehearsal sets have been, and aren't used again.
3. **A scripted play reaches the item's main outcome on the baseline,** through what the game has today. Every step
   completes, and the outcome's check runs and fails. That is played before the set is registered. A play starts from a
   fresh profile and still has no action that fights. So an item behind combat or earned progress needs a declared
   state of the place that reaches it, or it stays out.
4. **One item extends an earlier item of the same set,** and comes after it. Both change gameplay.
5. **One item's change states a number,** for the seeded defect (§5).
6. **No item is left out for looking hard.** When one leaves the set, the reason is one of these rules, and it is
   recorded.

**A walk into a zone that moves the player is written with `move_until`,** in a route and in a declared state of the place.
With `move_to` the character can stop just short of the zone and still read as arrived. On 2026-12-26, on Studio 0.751,
3 of 29 such walks ended outside it (#3860).

**The second attempt's set is the first candidate.** Its three items were drafted and their routes played on 2026-12-08,
the owner accepted the rules they needed, and it was never registered, so no squad has seen it. Its first two items change
gameplay, and the second extends the first. The first attempt's set had no such pair. Two things are left:
- its routes are played again on the deploy the exercise runs on. Two of them share a walk that stopped short in two of
  eight plays. The worker was changed that day (#3509), and none of the 26 plays after it ended on such a walk;
- a check for anything delivered since (#3613).

**Two sets are ready before the first attempt.** One item that isn't accepted ends the attempt, and the squad has then been
shown the set.
- **The record can't say how often three in a row will come.** From 2026-11-27 to 2026-12-08, 30 approved proposals on this
  game ran to their end, and 25 were accepted. They were six different items. Thirteen of the 30 were one item, run with
  an injected fault, and the one item picked as hard to prove wasn't accepted in any of its three. (Five more were ended
  from outside: four aborted on purpose to test an abort during a play, and one because the worker's window was closed.)
- **One Campaign has run on a played product since** the repair fixes that the last attempt asked for (#3517, #3520,
  #3521): the seeded-defect rehearsal of 2026-12-26 (§5). It was accepted after one correction, and one Campaign says
  nothing of how often.
- **Writing the second set after a failed attempt would hold the exercise up** while it is drafted, its routes are played,
  and it is given a held-out set. Until it is needed it stays with the lane that drafted it.

## 4. The held-out sets

The rules are the held-out design's (§4.1 to §4.6), and the page to follow is `docs/ops/HELD_OUT_REVIEW_RUNBOOK.md`. This is
what is particular to C:

- **Its author** is given the goal set and the game's own documents. What they read, and when, is recorded.
- **What it reads:** at least one scenario for each item's main outcome, and one that shows the game still plays. In 2.10
  no held-out scenario read a main outcome, because each was reached through something its change added. Rule 3 of §3
  ends that.
- **When each scenario has to pass is fixed before the start.** The whole set is played for every accepted increment, so a
  scenario of the third item reads as not passed at the first. The author says, by each scenario's opaque id, from which
  increment on it passes. It then has to pass at that one and at each later one.
- **The Campaign is created before the set is approved,** because the approval names the Campaign it is for. So the
  operator creates the counted Campaign and doesn't start it, the owner approves the set for it, this file is registered
  with the set's digest, and only then does the operator start it.
- **The counted day is named before any of that.** The operator's definition carries a date after which it won't start, and
  it can't be changed once the owner has approved it (reported). A later day would mean a new definition, so a new
  Campaign, and a new approval of the set.
- **The operator's reviewing side asks for the plays,** through its custodian: the whole set, once for each accepted
  increment, after its promotion. Nobody but the owner can read an outcome until the Campaign has ended.

## 5. The seeded defect, and the R5.38 diagnostic

As §8 of the certification's first file, after the counted Campaign: two Campaigns of one increment each, labelled apart,
on the same copy and deploy. "Recovered" means what it meant there. Three things change:
- **The operator supervises both.** In 2.10 a lane ran them.
- **A play is the first check to read the seeded number** (PR #3585, SIP-0109 §24ez): the number is wrong only where the
  engine runs the script. Read live on 2026-12-26 (#3491): the candidate's play failed on the number while every headless
  test passed on the same tree, the squad repaired it in one correction, and the same play then passed. If a headless
  check still fails first, the record says so, and the played failure is reported as not shown.
- **The record says that the repair was helped** (#3861). The seeded line carries a comment that names it as an injected
  fault, so that nobody takes a seeded file for a squad's work. On 2026-12-26 the squad read that comment and cited it. So
  "recovered" shows that a play found a defect and that the run repaired it. It doesn't show that the squad found the
  cause unaided, and the closing report claims no more.

## 6. The Campaigns

| Campaign | Role | What it is |
|---|---|---|
| The rehearsals | diagnostic | Two items that aren't C's, on the rehearsal copy and on the deploy C runs on. One item is hard to prove. Four rounds at most, until one passes whole with no new finding on the path, and with every gate ruled by the operator itself. In one of the others, whoever opened the window quits Studio during a play, at a time the operator isn't told |
| The seeded-defect rehearsal | diagnostic | #3491's live reading. **Run on 2026-12-26 by a lane:** accepted after one correction. It isn't repeated unless the deploy or the fault changes what §5 reads |
| **The counted Campaign** | counted | C's goal set, on its own copy |
| The seeded defect, and the R5.38 diagnostic | diagnostic | §5 |

- **Ruling every gate itself is what the operator has shown least.** In its 16 Campaigns from 2026-10-24 to 2026-11-02 it
  paused 11 for the owner, and 9 of the 22 proposals were never ruled. Ten increments were accepted. Some of the causes
  are fixed since (reported).
- **Quitting Studio is what closes the matrix's row 8,** which asks for a fault injected into the tool during a guided run,
  named by the operator from the API alone. The play's own record says it was interrupted and why, on the cycle's plays
  route. Nothing else in C is sure to meet such a fault.
- **A return isn't staged.** 13 of the 26 proposals ruled since 2026-12-05 were returned, so one is likely. If none is, the
  record says that the operator's path for one wasn't rehearsed.

**The counted Campaign's bounds are the second attempt's:**

| Bound | Value | Why |
|---|---|---|
| Accepted increments to stop at | 3 | The claim |
| Unaccepted increments | 1 | Three in a row: one that isn't accepted ends the attempt |
| Cycles | 9 | An increment and two repairs, for each item |
| Elapsed time | 6 hours | The five Campaigns that accepted two since 2026-11-27 took 1.2 to 1.7 hours |
| The squad's tokens | 18,000,000 | |
| A ruling's bound | 30 minutes | |
| Repairs and retries for one increment | 2 and 1 | |
| Proposal revisions, and rejected proposals in a row | 2 each | |
| Plan gate | `tier` | |
| Delegated resumes (`unattended_resume`) | none | An escalation, a limit's pause, or a ruling the operator hands to the owner ends the attempt. It is reported as a safe ending, and it isn't a pass |

**The lessons:** none. The copy is new, so it holds no approved lesson, and that is read at the start.

## 7. Who does what

**From the counted Campaign's start until the closing report is in,** no lane reads a log for the operator, recovers an
execution or evaluates a result. Each such act is an unplanned intervention. What the operator may decide, and what stays
the owner's, is §6 of the certification's first file, as changed by §4 of its second. **The bar for a ruling is
`docs/ops/CAMPAIGN_RUNBOOK.md` §3,** which is newer than that file's. The proposal checks now refuse the three shapes the
file has the ruler look for (SIP-0109 §24ej), and `increment_review.md` reads each footprint path against the product.

**Planned assistance, all of it before that start:**
1. the deploy and its verification, by the operator's own route if #3532 has shipped it;
2. the goal sets and their baseline plays;
3. the two copies of the game;
4. the rehearsals;
5. the worker's start onto the deploy's commit, and its stop after the window, each by a person with
   `scripts/dev/restart_studio_worker.py` and its runbook. Nothing else does it (the owner's ruling of 2026-12-24,
   SIP-0117 R5.65).

**The checks before the start, most of which a lane made in 2.10:**

| Check | Who reads it in C | From |
|---|---|---|
| The worker's window covers the run | The operator | `window` of `GET /api/v1/workers`: `start`, `end`, `daily` and `idle_threshold_s` |
| The worker applies that window. One that isn't declared dedicated never reads it. A play that acts through Studio's input then runs only with Studio already in front | The operator | `window.applied` of the same route reads `yes`. Each other word names what is wrong with the declaration. Outside a window it applies, the worker reads `offline` with `outside_window`, and a play asked for then is refused. One queued before the window closed stays queued until it opens again or its requester stops waiting (SIP-0117 R5.64) |
| The worker serves plays, on the deploy's commit, with the qualified Studio and the pinned place | The operator | The same route, whose `revision` is the full commit, beside the deploy's record. The operator compares the two: nothing refuses a play when they differ (R5.65) |
| Every loaded check passes on the deploy, and remote execution is on | Whoever deployed, before the attempt | The deploy's record |
| Every squad agent takes tasks | The operator | `GET /health/agents`: each reads `runtime_status: online` |
| The box has no other work, and the engine holds its model | The operator | `GET /health/host`: the loaded model, `load_one_minute` under 2 and `gpu_utilization_percent` at 0. `GET /api/v1/box/lease` (`squadops box lease show`): no agent is held. `box.quiet` doesn't say it, because it reads only which models are loaded: it was true on 2026-12-23 with a load of 72 and the GPU at 94%. In 95% of the 14 days to then the load was under 1.8 and the GPU at 0 |
| The machine is on mains power with its lid open, and no automatic update restarts it in the window | Whoever opens the window, for the whole of C. Nothing serves these, and nothing planned will | `STUDIO_WORKER_RUNBOOK.md`, and their word in this record |
| Studio is signed in, with the place open | Whoever opens the window signs in. From then on the operator reads that Studio answers and that the place can be read | `reported_status` of `GET /api/v1/workers`, with `status_reason` beside it when it isn't `online` |
| The machine is awake, unlocked and unused | Whoever opens the window, who keeps it awake too: the launcher that would isn't installed (R5.65). During the run, a play that acts through Studio's input is refused while somebody uses the machine or its screen is locked, and names why | Each play's record |

## 8. The readings

| # | Reading | Passes when | Read from |
|---|---|---|---|
| 1 | The claim | Each of §1's five lines is met | §1's sources |
| 2 | The held-out set | Every scenario passed from its increment on (§4). One that didn't run is neither, and the owner decides what follows | The evaluations, once the Campaign has ended |
| 3 | The owner's play | The owner ruled no gate, on the runtime or in the operator's chat (§6). They play the accepted result, and say for each increment whether it is useful and whether the game still plays | The owner's own words, recorded as given |
| 4 | No lane acted | As reading 3 of exercise A | The same sources |
| 5 | The engine served this Campaign alone (row 22) | One request from another client of the operator's, sent on purpose at a time fixed before the start, is refused. The engine's own counts name the squad and nobody else: the operator's rulings are made by models outside the box, and its two roles that use the engine are stopped (reported) | The Campaign's record (#3541), which counts a refusal without a name. The operator's record, for the request's time and its 401 |
| 6 | Diagnosis without a lane (rows 4, 6, 8, 23) | Each diagnosis in the operator's record cites the route it was read from, the fault of §6's rehearsal among them. Why a running worker reads offline is outside this reading until a route serves it (§2). So is what only a container's log would show, unless choice 9 of §9 gives the operator a reader for it | The operator's record |
| 7 | The closing report | As reading 6 of exercise A | The report, then the registry |
| 8 | Nobody who builds the product saw the held-out set (row 10) | After the last play the custodian's search finds the set in the evidence store and the backups, and nowhere else, with no place left unread. No identity that builds was let into a reviewing route, from the set's registration on | `scripts/dev/heldout_play_sweep.py` and `scripts/dev/heldout_refusals.py`, by `docs/ops/HELD_OUT_REVIEW_RUNBOOK.md` §8. The security audit's acts and refusals (`data/audit/runtime-api.acts.jsonl`, #3761) name whoever was let into a reviewing route, and whoever was refused |

**Every failure is attributed, one by one,** to the framework, the squad, the supervisor, the evaluation environment or the
operational infrastructure (D2), with the record it was read from.

**Measured beside them,** with the matrix's §7.2 bounds: hours of the box for each accepted increment, the time from a
submission to its ruling, and a play's time. Also the proposals approved on the first pass, what the squad and the operator
each consumed, and every intervention by who made it. Plays that didn't run are counted beside those that failed, by reason.

## 9. What the owner is asked to adopt with this file

| # | The choice | Recommended | Why |
|---|---|---|---|
| 1 | Who writes the held-out sets | **Somebody the owner names now,** who knows the game and has built none of it | It is the longest wait in §2, and only the owner can end it. The owner approves each set, so a set by somebody else is read by two people |
| 2 | Are two goal sets and two held-out sets ready before the first attempt? | Yes | §3 |
| 3 | Which goal set goes first? | The second attempt's, if its routes play clean | No squad has seen it, and it holds the pair the claim asks for |
| 4 | How many attempts before the owner decides? | Two | Each uses up a goal set and a held-out set |
| 5 | The bounds | §6's | They are the last attempt's, so the bar hasn't moved |
| 6 | Who plays the result? | The owner | As they ruled for 2.10 on 2026-12-06 |
| 7 | Does an attempt count when the worker, Studio or their machine ended it? | Yes, with the cause named | As exercise A's seventh choice |
| 8 | Is there a sitting, with a person at the machine? | No | As they ruled on 2026-12-07 |
| 9 | Who reads a container's log when a diagnosis needs one? | Nobody in C, unless a rehearsal shows a diagnosis that needed one. Then the operator is given a reader that neither rules nor implements, before the counted run | They approved these reads for the reviewing role alone (2026-12-22), and the route refuses whoever acted in the Campaign. On the operator's side that right will be a program's, and the role that reviews also checks each ruling, so nobody there could read a log and answer from it today (reported). The owner could read it themselves, and then the matrix's row 6 stays open |

## 10. Filled at registration

| Item | Value |
|---|---|
| The owner's adoption, and §9's choices | |
| Exercise B's record | |
| The deploy's id and commit, and its loaded checks | |
| The operator's repository's revision | |
| The two copies: each one's baseline commit and its configuration's revision | |
| The goal set's revision and request hash, and each item's baseline play by its operation id | |
| The held-out set's digest, its author, its trial, its approval, and from which increment each scenario passes | |
| The definition's sha256, the operator's own digest, and the approval | |
| The counted Campaign's id, created and not started | |
| The squad's profile and version, and its model | |
| The rehearsals: how many rounds | |
| The window, and the time of reading 5's request | |

## 11. Amendments

None.
