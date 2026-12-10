# 2.10 cut record: what shipped, the claim's disposition, and what the evidence doesn't cover

This record reads the 2.10 plan (`docs/plans/2-10-0-plan.md`, adopted 2026-11-29 at revision 3) at the cut of
`v2.10.0`, 2026-12-08. The certification's own record is `2-10-0-certification-record.md`, and this file cites it
rather than repeating it.

**2.10.0 ships with its claim not met.** The line built what a squad needs to propose, verify and repair a gameplay
change to a Roblox game, and all twelve headline items shipped. The certification did not show a supervised Campaign
making three consecutive improvements: the counted Campaign accepted none of one attempted, and a second attempt
stopped at rehearsal by a rule stated before its last round.

**The cut is the owner's decision** (2026-12-08, in the Spark session: "Ok let's cut 2.10"), taken with the claim's
disposition in front of them and on the Spark lane's recommendation. That recommendation named the certification as a
separate run after the cut, which is the other branch of the plan's D2. The first pre-registration's §16 leaves the
cut's decision to the owner when a line of the claim is not met.

## 1. The deploys, and what the tag adds

| what | deploy | built from | loaded |
|---|---|---|---|
| the final deploy, on which no Campaign ran | `dep_617e78c0274f` | `78476a01` | 340 / 0 |
| the counted Campaign (2026-12-07) | `dep_7d7ffa33f805` | `51ad3371` | 334 / 0 |
| the second attempt's rehearsal, round 1 | `dep_b6bb7e1ef1d8` | `75942ff2` | read before the round |
| round 2 | `dep_38e4d946bd35` | `7b0447ef` | read before the round |
| round 3 | `dep_e4fd4ac1577c` | `982ba5f2` | read before the round |

**The worker** is a plain process on the MacBook, restarted onto each deploy's commit before that deploy's plays.

**What the tag adds beyond round 3's deploy:**
- **#3510, behavioural and small:** in a scope entry and a footprint, `**/` is zero or more directories (SIP-0109
  §24ex). It is read by its tests and its loaded check on the final deploy. No Campaign ran on it.
- **Documents:** the second attempt's pre-registration and record (#3501), this record and the release commit.

**Main's CI** on the last merge (`78476a01`): 12 of 12 jobs.

## 2. The claim, line by line

The dispositions are the certification record's §1, unchanged by the second attempt (§10 there).

| Line of the claim | Disposition | Evidence |
|---|---|---|
| Three consecutive useful improvements | **Not met** | The counted Campaign `cmp_a1250871ef6b`: 0 accepted of 1 attempted. It paused at its own limit and was closed on the owner's word |
| At least two change gameplay, and one extends an earlier one | **Not shown** | No proposal was approved, so no increment was classed |
| Each verified by play and replayed against the earlier criteria | **Not shown** | No play was due in the counted Campaign |
| A seeded gameplay defect recovered through the intended path | **Not shown** | The seeded-defect Campaign was not run |
| Everything on the record | **Met** | The certification record |

**Why, in two parts** (the certification record's §3 to §5, and §10):
- **The first attempt** failed on preparation, the lanes' own. No item of the counted goal set could be proved by a
  scripted play from a declared state, and neither lane checked that before the set was registered.
- **The second attempt** failed on the squad's change and its repair. A change that adds a new interaction to the
  game was built with a different fault in each of three rehearsal rounds, and a build and up to two repair cycles
  didn't find any of them. No failure analysis named a file (#3521), and a played failure gets in effect one in-run
  repair (#3520).

**The uncounted runs stand as uncounted.** On the rehearsal goal set, the first attempt's rehearsal accepted two
increments and its seeded-defect rehearsal one. Neither is a line of the claim.

## 3. Phase 0

| what | read |
|---|---|
| The production recipe qualified before it is the reference | **Met:** `2-10-phase-0-parallel2-qualification-record.md` (2026-12-01) |
| The engine comparison, TensorFold 1.3.7 against 0.6.6 on the 27B | **Read:** `2-10-phase-0-tf137-comparison-record.md` |
| The model comparison, Flash Next against the 27B | **Read:** `2-10-phase-0-flash-next-comparison-record.md` |
| The decision | **Made 2026-12-03:** neither candidate was eligible on its frozen recipe, and the owner kept the 27B on TensorFold 0.6.6 at two streams ("let's stick with 27b on 0.6.6; we can revisit later"; SIP-0111 §9z) |
| Each agent's binding read on the live path (#3261) | **Met:** PRs #3343 and #3346 |
| The engine's and model's identity as experiment inputs (D8, #3340) | **Met:** PRs #3363 and #3368 (SIP-0113 §10af) |
| The gap assessment's five largest gaps | #3351, #3352, #3353 and #3355 closed. **#3354 and #3356 are open:** each arm starting equal, and per-call telemetry. Phase 0 ended at its decision without them |

## 4. The headline's twelve items

Every item shipped by its SIP's delivery ledger. "Read live" names a reading in a Campaign or on the deploy; where
none is on record, the item stands on its PR's tests.

| item | shipped by | read live |
|---|---|---|
| 1. A move to a named place or state (#3330) | PR #3360, SIP-0117 R5.40; a walk that stops short is asked again (R5.50, #3509) | Of the 26 plays of 2026-12-08, none ended on a walk that didn't arrive |
| 2. Readings compared across steps (#3331) | PR #3364, R5.41 | Not read apart |
| 3. A map of the place for the proposer (#3332) | PRs #3342, #3347, #3350, R5.39 | Three place-state reads in the counted Campaign and three in round 1, all completed |
| 4. Screenshots tied to their play (#3333) | PR #3371, R5.43 | Not read apart |
| 5. A headless harness for client scripts (#3334) | SIP-0118 R5.11 to R5.21 (the last parts are PRs #3454 to #3463); Lune runs in CI | **Shipped at what is built** (the owner's ruling of 2026-12-06, R5.21): the framework's own harness modules are tested, and the runner for a client spec is called by nothing in a cycle yet. **Its remainder is open:** the `dev-pc` profile's Lune (#3464), handed to the PC lane by the owner and re-placed to 2.11 at this cut |
| 6. Declared coverage gaps (#3335) | PR #3367, SIP-0109 §24ek | Not read apart |
| 7. Multiplayer, marked unverified (#3336) | PR #3367, R5.42 | Not read apart |
| 8. Gameplay increments in the skills (#3337) | PR #3372, SIP-0118 R5.10 | **The skill text didn't ship; the replay's instrument did.** Three replay pairs; closed by the owner's ruling of 2026-12-04 |
| 9. A lesson replay over the API (#3205) | PRs #3413 to #3417 and #3421, SIP-0110 §5at to §5az | The first live replay completed on the Spark's deploy (2026-12-04) |
| 10. Mechanical checks at the proposal seam (#3338) | PR #3358 | The rails refused five change requests in the counted Campaign |
| 11. A compile check before any play (#3339, with #3272 and #3309) | PR #3431, SIP-0118 R5.13; #3309 is SIP-0117 R5.44 | Its loaded checks pass on the final deploy. #3272's played proof was not taken |
| 12. The supplied lesson corrected (#3297) | PR #3374, SIP-0110 §5as | **#3297 stays open** for its first ask: a lesson text's literal values checked against the open items |

**Also shipped on the line:** the footprint's paths shown to the approver (#3181, PR #3381); a Project pins the place
it plays on and a worker registers the place it holds (R5.49, PRs #3478 and #3485); a worker's window can repeat daily
(R5.48, #3467); a contribution carries no scenario file into the product (PR #3476); a skill's stop holds the launch
and is recorded by name (§24ev, §24ew); and the two seam fixes the second attempt found (R5.51, #3512; R5.52, #3516).

**Moved off the line by the owner's rulings:** #2709, #950, #2781 and #2421's remainder, to 2.11 (2026-12-06 and
2026-12-07); #3147's web split, #3169, #2782, #2723, #2997 and #3377, to the 2.11 plan's intake.

## 5. Not run

- **A counted Campaign that develops an increment.** The one that ran ended before any development.
- **The seeded-defect Campaign and the R5.38 diagnostic.**
- **The held-out scenarios' plays and the independent review.** Two of the second attempt's three held-out scenarios
  were frozen and none was played. Their values stay out of every record.
- **The sitting,** by the owner's ruling of 2026-12-07.
- **The second game.** It doesn't gate this cut, by the owner's ruling of 2026-12-06.

## 6. Findings, and where each goes

None of these is placed. The 2.11 plan places them, and each takes its `sip:` label and ledger row there.

| issue | what |
|---|---|
| #3521 | The failure analysis of a failed play names no file: it isn't shown the candidate's changed code |
| #3520 | A played failure gets one in-run repair: the decision's plan-change field ends the loop as a plan defect |
| #3517 | A script error keeps only its raising frame, so a changed caller can't be attributed |
| #3513, #3514 | A plan that doesn't parse is read as naming no file; a re-plan is shown only the latest refusal |
| #3518, #3519 | The worker's log lacks a refusal's reason; a re-run can fall back to the plan's envelope |
| #3496 | An item whose main outcome no play can reach leaves the proposal author no valid move |
| #3494, #3499 | The author's output budget spent on reasoning; budgets per task from measured calls |
| #3491 | The seeded rule-number fault is caught by a headless criterion before any play reads it |
| #3492 | A worker heartbeat missed with the worker online |
| #3480, #3482 | A place map carries each label's value at each state; the rails hold a proposal to its own coverage rule |
| #3488, #3489, #3504 | A dev repair's dispute matches no failing row; the prompt budget's count for a dev repair; a changed squad profile doesn't reach a seeded registry |
| #3297, #3265, #3354, #3356, #3464 | Open from the plan itself (§3, §4 above; #3265 is a cancel between workloads recording no ending) |

**A rule of preparation, applied to the next goal set** (the certification record's §3): for each item, name the
declared state and the scripted route to its main outcome, and play that route on the baseline, where the outcome's
check should fail.

## 7. What the evidence doesn't cover

- **Whether a squad can deliver a gameplay increment under supervision.** No counted Campaign developed one. Three
  rehearsal rounds failed on one kind of change with three different faults, which is a small number and says the
  repair path didn't find them, not that the squad can't make the change.
- **The items marked "not read apart" in §4** stand on their tests. No Campaign's record was read for them at the cut.
- **The platform refused what didn't work:** none of the 17 plays of a candidate in the second attempt passed its
  named assertion, and nothing was accepted on an unverified reading. That is evidence about the gate, not the game.
- **One game, one stack.** Every run was on a private copy of one Roblox game, on the 27B on TensorFold 0.6.6, with
  Studio `0.749.0.7491426` on the last day.
- **Unchanged from the earlier cut records:** feel and visuals; multiplayer; parts, models or UI built in Studio; and
  effects outside the scenario vocabulary.
