# 2.11 exercise B: unattended development on a web product, pre-registration

**Status: DRAFT, first version, 2026-12-23. Nothing here is registered.** Written by the Spark lane for #3540, and read
by nobody else yet. It is registered after exercise A's record is in, because A measures what B will cost (the matrix's
§7.4). It is written this early because three of the things it needs take longest to prepare: a goal set, a held-out
suite and a rehearsal (§2).

**What is already approved, and what this file proposes.** The owner approved the scope on 2026-12-21: a web product with
an approved suite pinned, 8 to 12 hours, at least two accepted increments, and a controlled interruption recovered
(`docs/plans/2-11-commissioning-matrix.md` §7.3). What passes it is in the plan's §9. The rest is a proposal, and §7
lists the choices that need the owner's word.

**Exercise A's file holds the rules both share,** and they aren't repeated here
(`2-11-0-exercise-a-preregistration.md`): the words used, who does what (§4), what stops an attempt, the closing report
(§8), and attempts and the exit rule (§9).

## 1. What it reads

Whether the operator can run one long Campaign on an existing web product through a working night, with nobody there,
and lose nothing when something is interrupted.

| It is evidence for | Where |
|---|---|
| A supervisor that is stopped in mid-Campaign and goes on from the API and its own store | The matrix's row 24 |
| Finding the Project through the API, and drafting the definition from it | The matrix's row 1 |
| Recovery and restart; accepted increments independently verified; earlier criteria run again; throughput and model use for each accepted outcome; ordinary use of the shared engine | The plan's §10 |

**It isn't evidence for** a played product, a deploy by the operator, or a rate of any kind.

## 2. What must be true first

| What | Whose act | On 2026-12-23 |
|---|---|---|
| Exercise A has passed, and its consumption for each ruling and each hour is read | Both sides | Not run |
| The deploy route (#3532) and the worker's lifecycle (#3533), which the plan puts before B | The lanes | Designed and approved, not built. B's product needs no Studio worker |
| **A goal set of about 20 items,** none of them delivered already (#3613) | A lane writes the items as outcomes, with no method. The owner is shown them | **Not written.** The largest goal set of a registered web product has 10 items |
| **A held-out suite with at least one scenario for each item** | §7, choice 3. The owner approves it by its digest | **Not written.** The product's approved suite has 9 scenarios, from 2026-10-29 |
| **A rehearsal on a copy of the product:** two or three increments, with a held-out suite pinned and both of §4's interruptions | The operator, with lanes helping | **Not run.** No Campaign has pinned an approved web suite since 2026-11-10, and the evaluator moved to Node 24 on 2026-12-17 (#3632) |
| The Node a product's build and tests run on (#3631) is moved before the rehearsal, or stays as it is until B has ended | The Spark lane | Open. Recommended before (§7, choice 6) |
| #2997 and #2782, read on the revision B runs on | The Spark lane | Both closed on 2026-12-12 |
| The operator's supervising program keeps what it needs across a restart | The operator's side | Its coordination record is durable. No restart has been tried (the matrix's row 24) |
| A window of 12 hours in which nobody merges, deploys, or runs a test suite on the Spark | The owner names it | Not named |

**Why about 20 items.** A Campaign ends when it meets its target or finishes its backlog. A real squad has taken about
half an hour for each accepted increment of a web product, so eight hours takes about 15 of them. At the fastest pace
recorded on a registered one, six in 2.4 hours, 20 items still take eight.

## 3. The Campaign

One Campaign on a registered web product, from its accepted baseline. Its bounds are the ones the longest successful
Campaign of a real squad had (2026-11-01, 5.4 hours, 10 accepted increments, 14 cycles, 2.9 million tokens), changed
where the window needs it:

| Bound | That Campaign | B | Why |
|---|---|---|---|
| Accepted increments to stop at | 10 | All of the backlog | The Campaign shouldn't end before the window does |
| Elapsed time | 8 hours | 12 hours | The approved scope's upper end |
| Cycles | 22 | 50 | At that Campaign's pace twelve hours is about 31. The rest is for repairs |
| The squad's tokens | 20,000,000 | 20,000,000 | At that pace twelve hours uses 6.4 million |
| **Unaccepted increments** | 2 | **10** | **It counts over the whole Campaign, and reaching it ends the Campaign as failed.** On this product 13 increments counted as unaccepted beside 37 accepted. At that rate a limit of 2 stops the Campaign before its 15th acceptance about 19 times in 20, and a limit of 10 about once in 14 |
| Rejected proposals in a row | 2 | 3 | Reaching it pauses the Campaign for the owner, and nobody is there |
| Repairs and retries for one increment | 1 each | 1 each | |
| A ruling's bound | 30 minutes | 30 minutes | |
| Plan gate | `tier` | `tier` | |

- **Reaching the time or token limit doesn't end a Campaign.** It pauses it, and only the owner resumes that pause. So
  the definition carries a cutoff: at 11 hours and 30 minutes the operator lets the cycle that is running finish, and
  then aborts. That abort is the planned end of the window (§7, choice 5).
- **The rates above are a guide.** Nearly all of them are from 2026-10-29 to 2026-11-09, on earlier revisions. The
  rehearsal gives the first reading on the revision B runs on.

## 4. The two interruptions

Each is made by a script armed before the window. It draws its time from the window's second to sixth hour, waits for the
condition below, acts once, and writes what it did. Nobody is told the time.

| | What is interrupted | When | What recovery looks like |
|---|---|---|---|
| 1 | **SquadOps:** the runtime and the squad's agents are restarted, on the same images | While a cycle's run is going | The run is taken up again and ends, no launch happens twice, and no work is lost. This was read once, on scripted answers (`2-7-0-soak-record.md` §6.3a). B is the first reading with a model behind it |
| 2 | **The operator's supervising program is stopped** | While a proposal waits for its ruling | It starts again by its own means, finds the waiting proposal through the API and its own store, and rules inside the bound. How it is stopped, and what starts it, is the operator's side to write |

An interruption whose condition never comes isn't exercised, and the attempt doesn't pass without both.

## 5. The readings

| # | Reading | Passes when | Read from |
|---|---|---|---|
| 1 | The length | At least 8 hours from the start to the end, with no moment in which the Campaign waited for the owner | The control log |
| 2 | Accepted increments, independently verified | At least two. For each, the held-out scenarios of its item failed or had nothing to run on before it, and pass after it | The evaluation records, one for each cycle |
| 3 | Earlier criteria | Each accepted increment ran every earlier increment's criteria again, and all passed | The `increment_evaluation` artifact, its `frozen` part |
| 4 | The accepted baseline | Each accepted commit descends from the one before. An increment that wasn't accepted left nothing on the branch | The acceptances in the control log, and the Campaign's branch |
| 5 | The interruptions | Both recovered as §4 says, with nobody's help | The two scripts' logs, the control log, the operator's own log |
| 6 | Complete evidence, and no lane acted | As readings 2 and 3 of exercise A | The same sources |
| 7 | The closing report | As reading 6 of exercise A | The report, then the registry |

**An escalation that needs the owner is a safe ending, and it isn't a pass.** It is recorded apart (the plan's §9), and the
next attempt says what changed.

**Measured beside them:**

| Measured | Bound or use |
|---|---|
| Hours in which a run was going, for each accepted increment | The scorecard's bound for a web product: 1.3 as approved, 1.1 as recommended (the matrix's §7.2). **Two accepted increments in eight hours pass reading 2 and miss this bound.** Seven are inside 1.3 hours each, eight inside 1.1 |
| The time from a submission to its ruling | Nine in ten inside 5 minutes, none overdue |
| The squad's tokens and the operator's own consumption, for each accepted increment | The first bound can be set from this |
| Ordinary use of the shared engine: one short chat turn each half hour with an agent that takes messages, by a script armed before the window | Every turn is answered. Each one's time is listed, with no bound yet |

## 6. Planned assistance, named now

1. **The deploy and its verification,** before the attempt. By the operator's own route, if #3532 has shipped it.
2. **The goal set and the held-out suite,** before the attempt.
3. **The rehearsal,** before the attempt.
4. **The scripts of §4's first interruption and of the chat turns,** armed before the window. Both are tried in the
   rehearsal.
5. **The opening checks:** the box quiet, the engine loaded, the product's baseline accepted.

## 7. What the owner is asked to adopt with this file

| # | The choice | Recommended | Why |
|---|---|---|---|
| 1 | One Campaign, or several in a row? | One | A second Campaign starts from the product's accepted baseline, so it needs the first one's work merged by a person |
| 2 | Which product? | The registered web product with the most Campaigns behind it | It has a goal set, an approved suite and the record §3 is read from |
| 3 | Who writes the held-out suite? | The lane that doesn't write the goal set. The operator never reads it | Whoever supervises B shouldn't have written what judges it. A lane neither supervises B nor builds the product |
| 4 | The limit on unaccepted increments | 10 | §3. With the usual 2 the window would almost surely end early |
| 5 | Does the abort at the cutoff fail the attempt? | No, when readings 1 to 7 hold | It is the end the definition orders. Any other abort does |
| 6 | Does Node 24 come before B (#3631)? | Yes, before the rehearsal | B is the first exercise on a web product. Moving it later would change what B measured |
| 7 | Do the interruptions come at times nobody knows? | Yes | A supervisor that waits for one isn't unattended |

## 8. Filled at registration

| Item | Value |
|---|---|
| The owner's adoption, and §7's choices | |
| Exercise A's record, and its consumption figures | |
| The deploy's id and commit, and its loaded checks | |
| The operator's repository's revision, and the rehearsal's record | |
| The product's baseline commit and its configuration's revision | |
| The goal set's revision and request hash | |
| The held-out suite's digest, its author and its approval | |
| The definition's sha256, the operator's own digest, and the approval | |
| The squad's profile and version, and its model | |
| The window | |
| The digests of the interruption scripts | |
| The lane that watches | |

## 9. Amendments

None.
