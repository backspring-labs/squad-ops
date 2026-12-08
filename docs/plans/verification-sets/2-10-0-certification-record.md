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
