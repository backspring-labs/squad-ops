# 2.10 certification record: the counted Campaign ended at its limit with no increment accepted

The record that `2-10-0-certification-preregistration.md` §12 names, for the counted Campaign of 2026-12-07. Times
are ET. The product is private, so this gives counts, ids, times and digests, and names none of its paths, texts or
values. Each reading names where it was read.

## 1. The result

**The claim is not met.** The counted Campaign `cmp_a1250871ef6b` attempted one increment and accepted none. It
paused at its own limit, `failed_proposals_in_row`, 1 h 41 min after launch, and was closed 56 minutes later on the
owner's word. No play ran. The pre-registration's §16 applies: a Campaign that ends early at its limits isn't run
again in the window, and a second counted Campaign is a new pre-registration.

| Line of the claim | Disposition | Evidence |
|---|---|---|
| Three consecutive useful improvements | **Not met** | 0 accepted of 1 attempted; the Campaign's control log, entries 1 to 12 |
| At least two change gameplay, and one extends an earlier one | **Not shown** | No proposal was approved, so no increment was classed |
| Each verified by play and replayed against the earlier criteria | **Not shown** | No play was due and none ran |
| A seeded gameplay defect recovered through the intended path | **Not shown** | §8's Campaign was not run (§6 below). The seeded-defect rehearsal is uncounted, and the pre-registration's §11 reports it |
| Everything on the record | **Met** | This file |

**The main cause is the lanes', not the squad's.** No item of the goal set could be proved by a scripted play, and
neither lane checked that before the set was registered (§3). Three findings in the framework and one miss by the
supervisor are beside it (§4, §5).

## 2. What ran

**The deploy:** `dep_7d7ffa33f805`, built from `51ad3371`, 334 checks loaded and 0 not (read 17:12:40). The worker ran
on the same commit, session `wks-cea691f764ff466da402152177891e30`. The pre-registration registered at `f96f274d` at
17:21:15, on the owner's "Approved go".

**The opening checks,** read 17:09 to 17:13, all seven as §4 lists them. The qualification-scenario play on the final
deploy (`rop-74a148f556164dfbba5cb7421a0007c9`) completed in 77.2 s with 2 of 2 assertions passed and no script
error. One worker heartbeat was missed at 17:13:10 with the worker online throughout (#3492).

**The Campaign,** from its control log, its two cycles' run records and the strategy agent's log:

| Time | What happened |
|---|---|
| 17:21:31 | Launched. Cycle 1 (`cyc_9c871ee1dc29`) opened with a proposal run for the goal set's first item |
| 17:21:32 to 17:26:45 | Three place-state reads reached the worker. Each completed |
| 17:34:51 | Version 1 of the proposal reached the increment gate |
| 17:36:22 | The supervisor returned it for revision, 1 min 31 s after it arrived, classed `criteria_not_checkable` (§4.1) |
| 17:36:24 to 18:20:12 | The revision run failed: refused after its revision budget. Cycle 1 ended `proposal_failed`, and the Campaign proposed again by its own rule (row 6) |
| 18:20:13 to 19:02:29 | Cycle 2 (`cyc_731dd975fb99`): a fresh proposal run failed the same way |
| 19:02:29 | Row 6 again, with the guard `paused` by `failed_proposals_in_row`. The Campaign paused |
| 19:58:58 | The supervisor aborted the paused Campaign, on the owner's word in the Spark session. State `completed`, outcome `aborted` |

**The counts:**

| What | Count |
|---|---|
| Increments attempted, accepted | 1, 0 |
| Cycles used of 9 | 2 |
| Proposal runs | 3: one reached the gate, two failed |
| Proposals approved on the first pass | 0 of 1 |
| Rulings, and the longest | 1, at 1 min 31 s of the 30 minutes allowed |
| Returns, rejections, escalations, timeouts | 1, 0, 0, 0 |
| Plays: baseline, candidate, acceptance | 0. None was due, so none failed to execute |
| Worker operations | 3 place-state reads, all completed |
| Repairs, retries, regressions | 0 |
| The proposal author's calls | 24, about 262 thousand completion tokens |
| Interventions: the supervisor's, a lane's, a person's | 1, 0, 0 |

**The intervention:** the abort at 19:58:58, by the Spark lane's supervisor session, on the owner's word ("don't wait
until 23:21, close it now and merge"). No cycle was running. It closed a Campaign that had already stopped and
changed no result. Resuming a limit's pause is the owner's (§6 of the pre-registration), and both lanes recommended
against it.

## 3. The goal set could not be proved by play

The MacBook lane drafted the set and the Spark lane read and registered it, as §14 of the pre-registration records.
After the pause the MacBook lane read the game's source at the baseline commit, and reported:

- **Every play starts from a fresh profile.** The test place has no saved data, so each play loads the default
  profile.
- **Each item's main outcome holds only in a state that follows combat or earned progress,** which a fresh profile
  doesn't have.
- **The scripted vocabulary has no action that fights,** and the Project declares two place states, neither of which
  is such a state.

So no proposal for any of the three could hold a play that reads its main outcome. The Spark lane confirmed the two
framework facts: the vocabulary's seven actions, and the two declared states. The rest is the MacBook lane's reading
of the private source.

**What neither lane did:** check, before registering the set, that each item's main outcome can be reached by a
scripted play from a declared state. The rehearsal goal set's items could be, so the rehearsals didn't meet this.

**The rule for the next set,** agreed by both lanes: for each item, name the declared state and the scripted route to
its main outcome, and play that route on the baseline, where the outcome's check should fail. An item that fails
either step gets an owner-registered state that reaches it, or leaves the set.

## 4. What the squad and the framework did with an item that had no proof

### 4.1 The first proposal, and its return

Version 1 held one criterion: a headless test of functions the change would add, with a line saying no play reaches
the outcome. It held no play scenario and declared no gap. The supervisor returned it by the registered bar: a
headless test of new functions passes on a build that never calls them. The ruling's note told the author to read
each sentence where the game does it, or to declare what no criterion can read as a gap.

### 4.2 The author had no valid move (#3496)

Three rules met on this item:

1. The squad's play-scenario skill sends a state no action reaches to a headless criterion. Version 1 followed it.
2. The registered bar returns a check that would pass on broken work. The return followed it.
3. The request template and the `gap_on_main_outcome` rail refuse a gap on an item's main outcome. Their advice is
   to split the change or wait, which an author on a goal set's fixed order can't do.

The pre-registration's §6 has the supervisor escalate "a declared coverage gap that covers an increment's main
player outcome". That could never fire: the rail refuses such a proposal before it reaches the gate. The Spark lane
wrote that line without reading the rail.

### 4.3 The author's calls (#3494)

From the strategy agent's log, the 24 calls on this item:

| How the call ended | Calls |
|---|---|
| At the 12,288-token output budget, every token in reasoning, nothing written | 18 |
| Wrote a change request that reached the gate | 1 |
| Wrote a change request the rails refused | 5: `main_outcome_not_the_item` twice, and `authored_derived_field`, `out_of_scope` and `empty_prd_delta` once each |

Ten exhausted calls were asked again with the same budget, and two of those re-asks wrote something. The same count
on the day's uncounted Campaigns, all on the rehearsal goal set: 1 of 21, 1 of 16 and 1 of 12 calls ended at the
budget.

**A replay after the pause,** on the stored prompt of cycle 2's fresh proposal, against the deployed model server:

| Setting | Calls | Ended by itself | What it wrote |
|---|---|---|---|
| Budget 24,576, the same reasoning level | 2 | 2, on 22,902 and 18,898 tokens | One wrote nothing. One wrote a headless criterion with two declared gaps on the main outcome, which the rail refuses |
| Budget 12,288, reasoning off | 3 | 3 | Three change requests, each scripting a play of an outcome no play reaches. By the supervisor's reading none is approvable; none was played |

So the budget kept the author from finishing its reasoning, and a larger one would not have changed the result.

### 4.4 A revision was refused for lines the framework added (#3493)

The revision run was shown the stored change request, which carries the fields the framework derives and the
criterion test file it places in the footprint. The two change requests that run wrote kept those lines and were
refused for them. This cost the run its last two attempts. The day's first rehearsal showed its revisions the same
document, and they weren't refused.

## 5. The supervisor's miss

Version 1 said its outcome couldn't be played. The supervisor returned it without checking that claim against the
game's source. Checked, the item would have been escalated to the owner at 17:36 and not found at 19:05. The
Campaign's result would have been the same: one unaccepted increment ends it.

## 6. Not run under this pre-registration

- **The seeded-defect Campaign and the R5.38 diagnostic (§8).** Both run on the counted copy from a goal-set item
  that changes a rule, and the set holds none a play can prove. The owner then ordered the fixes merged, which
  supersedes the registered deploy.
- **The held-out scenarios' plays (§10).** There is no accepted commit to play them on. The three scenarios stay
  approved and unplayed, and their values stay out of every record.
- **The independent review (§10).** There is no result to review.
- **The sitting (§9).** Not held, by the owner's ruling of 2026-12-07, as the pre-registration records.

## 7. Findings, and where each stands

| Finding | Issue | State on 2026-12-07 |
|---|---|---|
| A goal set whose items no play can prove was registered | none: a rule of set preparation (§3) | Applied to the next set |
| An item whose main outcome no play reaches leaves the author no valid move | #3496 | Open. The skill's stop is the path that exists; the skill change waits for a skills replay |
| The author's output budget was spent on reasoning | #3494 | The author's budget goes to 24,576, the owner's decision (#3497). A re-ask after a spent budget gets twice as much (#3498). Budgets per task from measured calls are #3499, for 2.11 |
| A revision is shown lines the framework added, and refused for keeping them | #3493 | Fixed by #3495. What `**/` means in a scope entry stays open |
| The seeded rule-number fault is caught by a headless criterion before any play reads it | #3491 | Open, from the seeded-defect rehearsal |
| A worker heartbeat missed with the worker online | #3492 | Open, the MacBook lane's |

## 8. What this evidence does and doesn't say

- **It says nothing about whether the squad can deliver three gameplay increments.** The run ended before any
  development, on an item with no valid proposal.
- **It shows the limits held.** The Campaign stopped itself after two failed proposal runs, spent 2 of its 9 cycles,
  and proceeded on nothing unapproved.
- **It shows one gap in what the rehearsals cover.** No rehearsal carried an item that is hard, or impossible, to
  prove. The next rehearsal carries one.
- **The uncounted runs stand as uncounted.** Rehearsal 1 accepted two increments and the seeded-defect rehearsal one,
  on the rehearsal goal set (the pre-registration's §11). Neither is a line of the claim.

## 9. Who did what

- **The owner** adopted the pre-registration and approved the held-out scenarios ("Approved go"), decided the
  author's budget, and ordered the paused Campaign closed and the fixes merged.
- **The Spark lane** operated the deploy, supervised the Campaign, ruled its one gate, aborted it on the owner's
  word, ran the replay, and wrote this record.
- **The MacBook lane** operated the worker, read the game's source for the three items, and drafted the candidate
  list for a next set.

The cut's decision, and whether a second counted Campaign is pre-registered, are the owner's (§16).

## 10. The second attempt: stopped at rehearsal, 2026-12-08

**The claim is not met, and the second attempt did not reach a counted Campaign.** Its pre-registration
(`2-10-0-certification-preregistration-2.md`) requires one rehearsal on the final deploy that passes whole with no
new seam finding. Three rounds ran on 2026-12-08 and none accepted an increment. The third ended at a stop stated
before it (that file's amendment 4): if the rehearsal's hard item failed again on the candidate's own defect,
rehearsing would end. It did. §1's table stands as it is for every line.

**What "not reached" says, and what it doesn't.** The item is reachable and the play path works: the walk to the
item's place arrives, a held key reaches the game, and all 19 plays of the last two rounds were claimed and played.
The squad's build and repair of a change that adds a new interaction to the game did not converge in a build and
two repair cycles. That is the finding.

### 10.1 The three rounds

Each round is a Campaign on the rehearsal copy, with two items and the hard one first. Times are ET.

| | Round 1 | Round 2 | Round 3 |
|---|---|---|---|
| Campaign | `cmp_022b2bc0599a` | `cmp_be8e4cb8de37` | `cmp_e82d919dfb21` |
| Deploy, main | `dep_b6bb7e1ef1d8`, `75942ff2` | `dep_38e4d946bd35`, `7b0447ef` | `dep_e4fd4ac1577c`, `982ba5f2` |
| Ran | 09:38 to 11:16 | 11:30 to 12:45 | 13:19 to 14:47 |
| How it ended | Aborted by the supervisor at its §10 row 9 escalation | Completed, failure (§10 row 4) | Completed, failure (§10 row 4) |
| Repair cycles allowed, used | 1, 1 | 2, 2 | 2, 2 |
| Proposal at the increment gate | Returned once, then approved | Returned once, then approved (3 min) | Approved on the first pass |
| Framing runs for the plan | 4 (54 min), two plan-gate escalations ruled | 1 (11 min) | 1 (11 min) |
| Plays asked of the worker | 7: 6 played, 1 refused (and 3 place-map reads) | 10, all played | 9, all played |
| The author's calls | 8, all ended by themselves | 5, all ended by themselves | 3, all ended by themselves |
| Increments accepted | 0 | 0 | 0 |

**Why the item wasn't accepted, by round.** Each is a fact about the candidate, read from the plays' records and
the candidate's tree; the product's paths and names are not given.
- **Round 1.** The build's play failed its setup on a script error in a file the change touched. The in-run
  repair's re-run was refused by the worker (the seam finding below), so the repair was dropped as unverified.
  The repair cycle cleared that error and met another, raised inside a module the change didn't touch by the
  change's own code. The setup-failure rule attributes an error by the file that raised it, so no in-run repair
  was tried.
- **Round 2.** Every candidate met the scenario's setup and failed its named assertion. The change adds an
  instance and measures the player's distance to it, and never places the instance where the item is. The build
  and both repairs had the same fault.
- **Round 3.** Every candidate met the scenario's setup and failed its named assertion. The change connects to an
  instance that no code creates, and the candidate's own console line says it wasn't found. The build and both
  repairs had the same fault.

**No failure analysis named a file in any round.** The analysis classed each failure as the work product's and
described it in general terms. In-run repair of a played failure was in effect one attempt: both correction
decisions named a structural plan change, and with the failure repeated the loop ended the run as a plan defect.
That is the correction policy as built, and is recorded here as what it cost.

### 10.2 What the rounds found in the framework

| Finding | Round | Where it stands |
|---|---|---|
| A play re-run inside a run pinned no place, so a worker holding a place refused it | 1 | Fixed: #3512 (SIP-0117 R5.51). Ran live in rounds 2 and 3: six re-runs played, none refused |
| The failure analysis was shown a play's provenance, and not its status or script errors | 2 | Fixed: #3516 (SIP-0117 R5.52). Ran live in round 3: no analysis named a provenance field |
| A plan that doesn't parse is read as naming no file, and goes to the supervisor | 1 | Open: #3513 |
| A re-plan is shown only the latest refusal, so an earlier fault comes back | 1 | Open: #3514 |
| A script error keeps only its raising frame, so a changed caller can't be attributed | 1 | Open: #3517 |
| The worker's log says an operation wasn't executed without the refusal's reason | 1 | Open: #3518 |
| An operation's re-run can fall back to the plan's envelope and lose what dispatch laid in | 1 (by reading #3512) | Open: #3519 |

**One limit was changed between rounds,** before the rounds it changed: two repair cycles an increment, where the
first pre-registration allowed one (the second file's amendment 3).

**What ran live for the first time and held:** a return and its revision at the increment gate (#3495), in rounds
1 and 2; the author's doubled budget, 16 of 16 calls ended by themselves; R5.38's attribution and repair dispatch,
in round 1; R5.50's walk: of the day's 26 plays, none ended on a walk that didn't arrive.

### 10.3 Not run under the second pre-registration

- **The counted Campaign,** and with it the counted goal set's second revision, which was not registered.
- **The seeded-defect Campaign and the R5.38 diagnostic** of that file's §6.
- **The held-out plays, the independent review and the sitting** of its §7. Two of the three held-out scenarios
  were frozen; the third was not.

### 10.4 What this evidence does and doesn't say

- **It says** the platform refused every candidate that didn't work: none of the 17 plays of a candidate passed
  its named assertion, and nothing was accepted on an unverified reading.
- **It says** the proposal, planning and play path ran without a seam finding in the last round.
- **It doesn't say** the squad can't make this kind of change: three rounds is a small number, and each round's
  fault was a different one. It says the repair path didn't find any of the three.
- **It doesn't say** anything about the counted goal set, which no Campaign ran.

### 10.5 Who did what

- **The Spark lane** ran the three rounds, ruled their gates as the supervisor, built #3512 and #3516, and stated
  and took the stop.
- **The MacBook lane** restarted the worker onto each deploy, read both fixes before they merged (its review
  changed #3516's order), and filed the worker's findings.
- **The owner** was told of the repair-cycle limit and of the stop before the rounds they governed, and holds the
  cut's decision.

