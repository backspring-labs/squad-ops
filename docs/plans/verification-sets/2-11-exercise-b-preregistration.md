# 2.11 exercise B: unattended development on a web product, pre-registration

**Status: DRAFT, first version, 2026-12-23. Nothing here is registered.** Written by the Spark lane for #3540. The
operator's side has read what it asks of the operator, and tried it. What only that side can know is marked "reported": its
reading was posted on 2026-12-24 ([on PR #3732](https://github.com/backspring-labs/squad-ops/pull/3732#issuecomment-8048062696)).
It is registered after exercise A's record is in, because A measures what B will cost (the matrix's §7.4). It is written
this early because three of the things it needs take longest to prepare: a goal set, a held-out suite and a rehearsal
(§2).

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

**It isn't evidence for** a played product, a web product's pages (§2.1), a deploy by the operator, or a rate of any kind.

## 2. What must be true first

| What | Whose act | On 2026-12-23 |
|---|---|---|
| Exercise A has passed, and its consumption for each ruling and each hour is read | Both sides | Not run |
| The deploy route (#3532), which the plan puts before B | The lanes | Designed and approved, not built. The worker's lifecycle (#3533) isn't a condition any more: its parts 1 to 3 are built, and the rest left 2.11 on 2026-12-24 (SIP-0117 R5.65). B's product needs no Studio worker |
| **A goal set of about 20 items,** none of them delivered already (#3613) | A lane writes the items as outcomes, with no method. The owner is shown them | **Drafted, not registered** (§2.1). The owner hasn't been shown it yet |
| **A held-out suite with at least one scenario for each item** | §7, choice 3. The owner approves it by its digest | **Not written.** The product's approved suite has 9 scenarios, from 2026-10-29 |
| **A rehearsal on a copy of the product:** three increments (their goals are drafted, §2.1), with a held-out suite pinned and both of §4's interruptions | The operator, with lanes helping | **Not run.** No Campaign has pinned an approved web suite since 2026-11-10, and the evaluator moved to Node 24 on 2026-12-17 (#3632) |
| The Node a product's build and tests run on (#3631) is moved before the rehearsal, or stays as it is until B has ended | The Spark lane | Open. Recommended before (§7, choice 6) |
| #2997 and #2782, read on the revision B runs on | The Spark lane | Both closed on 2026-12-12 |
| The operator's supervising program keeps what it needs across a restart | The operator's side | Its coordination record is durable. A restart recovers except while a review call is out (reported, below) |
| A window of 12 hours in which nobody merges, deploys, or runs a test suite on the Spark | The owner names it | Not named |

**On the operator's side** (reported, tried on 2026-12-23 with its code of that day). As it stands the operator can't get
through B. Each change alters what its reviewers see or when it pauses a Campaign, so the owner decides it there first.

| What B needs | What the operator does today |
|---|---|
| **15 to 22 rulings in one Campaign** | About five. Each review request carries a summary of every earlier cycle, so it grows by 7 to 11 KB with each increment, and it may hold 64 KB. With every proposal approved at once the sixth is refused, and the Campaign is paused for the owner. So is the closing analysis after the fourth accepted increment |
| Reviews paid for through the whole window | The allowance covers 10 or 11 rulings. The price check that was overdue was made on 2026-12-24, and the price had risen. With the new price and shorter review requests, both in pull requests of the operator's, it covers 17 to 19 |
| A proposal that comes in the last 15 minutes before the cutoff doesn't stop the Campaign | It isn't ruled, and the Campaign is paused for the owner. At 1.85 rulings an hour that is about one attempt in three. **Nothing has to be built for it** if the owner takes choice 5 of §7 |
| §4's second interruption, at any moment | Stopped before a review call, the program goes on and rules. Stopped while one of the two calls is out, it never repeats it, and after 15 minutes it pauses the Campaign for the owner |
| §4's first interruption, at any moment | The program looks at the Campaign every 30 seconds. If the runtime goes away in the middle of a look, it pauses the Campaign once the runtime is back. That takes an unlucky moment |

**Why about 20 items.** A Campaign ends when it meets its target or finishes its backlog. The longest Campaign of a real
squad on this product accepted ten increments, at 28 minutes each. Evaluating one takes about nine seconds more for each
criterion accepted before it: 77 seconds at the first of the ten, 481 at the last. With that growth eight hours takes
about 15 items, and the twentieth ends after about ten and a half. At the fastest pace recorded on a registered product,
six in 2.4 hours, 20 items still take eight.

**Twenty items fit the model's window.** The test author's prompt is the one that grows. It reached 39,135 tokens of
65,536 at the tenth increment, on the revision of that day. Since #3182 it shows about 99,000 characters of the product
at most, however many tests there are: tried on that Campaign's last tree with three times its tests.

**A package registry that doesn't answer can end the attempt** (#3740). Each criterion's run installs the product from the
network. The install failed in 4 of the 764 runs recorded on this product, all in one evaluation. The Campaign then
repaired a change with nothing wrong, in ten minutes. An outage that outlasts that repair escalates to the owner. #3740
would bring an evaluation's installs from about a hundred to two. It is recommended for after exercises B and C, because
it changes how acceptance's evidence is made. The rehearsal says whether the network holds for a window.

**What the box does by itself in such a window,** as its timers stood on 2026-12-23. None of it stops a Campaign, and none
of it is an outside act:
- **The nightly backup, at about 04:00,** takes two and a half minutes. Beside a Campaign its proof can read as failed
  though the backup is good, about one night in four at a real Campaign's pace (#3741). PR #3735 corrects that, and has to
  be on the deploy before the window.
- **On a Sunday, the Docker reclaim at 04:30.** It deletes only unused images and build layers.
- **No package is installed or upgraded.** The package lists are refreshed, and nothing more.

### 2.1 The goals, first draft

**20 items, 47 sentences, each an outcome with no method.** The product is private, so the goals are kept outside the
repository and the owner is shown them there. This draft's digest is
`62337a2acc6465ca8a4f83e35abfb83884b565f32fdd9f035ecdce5c8498b28f`. They were written by these rules:

| | Rule | What it rests on |
|---|---|---|
| 1 | **No sentence holds already** | On the product's accepted baseline 0 of the 47 hold, read by one probe for each. In the Campaign the 2.7 line recorded on this product (2026-11-09, `2-7-0-cut-record.md` §4) two of ten items did. The proposals for them asked for another shape of answer, which the product's own tests refused, and neither was accepted |
| 2 | **Each item has one result of its own,** on a route or a parameter of its own | In that Campaign an item shared an earlier one's result and route. Its build broke the earlier one's tests, and it wasn't accepted |
| 3 | **The result names the route, and the names a reader sends or gets** | The held-out scenarios are written before the squad chooses. One that asks for a route the delivery doesn't declare reads as unverified, neither passed nor failed. A result says nothing of how anything is built |
| 4 | **One sentence says one thing that can be seen there** | A sentence can then be a criterion, and a scenario |
| 5 | **No item needs another first** | One that isn't accepted holds nothing else up |
| 6 | **The two that change what the product does today come first** | Every later item is then built, and judged, on the behaviour that stays |
| 7 | **No item is about a page** | The product's registered goal set keeps its pages out of scope, and all three are empty (§7, choice 8) |
| 8 | **No item is left out, or placed later, for looking hard** | Exercise C's sixth rule, for the same reason |

- **They can be met together.** A private build of the product meets all 47, and the product's own 58 tests still pass on
  it. It is never shown to a squad or to the operator. It can be offered to whoever writes the held-out suite, as a build
  that suite should pass.
- **Seven of the 20 aren't new.** Earlier Campaigns on this product were asked for them, and none of that work is on the
  baseline. B reads whether a Campaign runs unattended, and not whether a squad can do something for the first time.
- **What the draft doesn't show** is how hard the items are for a squad. The rehearsal uses three that aren't among
  them. They are drafted by the same rules: three items, five sentences, none held by the baseline today, all five met by
  a private build. Their digest is `2231f4c339267bbbc612c984b6d1bbc533e5820ad3d56129aa22e43374a49844`.
- **Each digest** is the SHA-256 of the goal set as SquadOps reads it (`parse_goal_set(…).to_document()`), written as
  JSON with sorted keys and no spaces. So a comment in the file or its layout doesn't change it.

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
  the definition carries a cutoff: at 11 hours and 30 minutes the operator aborts, which cancels the cycle that is
  running. That abort is the planned end of the window (§7, choice 5).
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

**The first one's script is written:** `scripts/dev/campaign_recovery_diagnostics.py next:<project> restart-squad:1-6`.
- It is armed for the Project's next Campaign before that exists, and counts the hours from the Campaign's start.
- It restarts the runtime and the six agents at once. It prints its moment only after it has acted.
- Its record says whether the interrupted run was taken up and completed, whether any task it had finished was asked for
  again, and whether every service came back healthy on the image it had.
- It has been tried on a stand-in Campaign, and on no live one. The rehearsal is its first.

## 5. The readings

| # | Reading | Passes when | Read from |
|---|---|---|---|
| 1 | The length | At least 8 hours from the start to the end, with no moment in which the Campaign waited for the owner, the last 15 minutes before the cutoff aside (§7, choice 5) | The control log |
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
| Ordinary use of the shared engine: one short chat turn each half hour with an agent that takes messages, by `scripts/dev/chat_turns.py`, armed before the window | Every turn is answered. Each one's time is listed, with no bound yet. A turn that finds the runtime down, as the first interruption makes it, is asked again when it is back, and says so. On today's deploy no chat turn can be answered (#3680), and one that fails reads as an answer (#3737). B needs both fixes deployed |

## 6. Planned assistance, named now

1. **The deploy and its verification,** before the attempt. By the operator's own route, if #3532 has shipped it.
2. **The goal set and the held-out suite,** before the attempt.
3. **The rehearsal,** before the attempt.
4. **The scripts of §4's first interruption and of the chat turns,** armed before the window. Both are written, and are
   tried in the rehearsal.
5. **The opening checks:** the box quiet, the engine loaded, every squad agent `online` in `GET /health/agents` (it
   takes tasks), the product's baseline accepted.

## 7. What the owner is asked to adopt with this file

| # | The choice | Recommended | Why |
|---|---|---|---|
| 1 | One Campaign, or several in a row? | One | A second Campaign starts from the product's accepted baseline, so it needs the first one's work merged by a person |
| 2 | Which product? | The registered web product with the most Campaigns behind it | It has a goal set, an approved suite and the record §3 is read from |
| 3 | Who writes the held-out suite? | The lane that doesn't write the goal set. The operator never reads it | Whoever supervises B shouldn't have written what judges it. A lane neither supervises B nor builds the product |
| 4 | The limit on unaccepted increments | 10 | §3. With the usual 2 the window would almost surely end early |
| 5 | Does the abort at the cutoff fail the attempt, or a pause for a proposal that comes in the 15 minutes before it? | No, when readings 1 to 7 hold | The abort is the end the definition orders. The operator starts no ruling it couldn't see through by then, so it pauses the Campaign instead. Any other abort or pause for the owner does fail it |
| 6 | Does Node 24 come before B (#3631)? | Yes, before the rehearsal | B is the first exercise on a web product. Moving it later would change what B measured |
| 7 | Do the interruptions come at times nobody knows? | Yes | A supervisor that waits for one isn't unattended |
| 8 | Do the product's pages stay out of B? | Yes | The product's registered goal set keeps them out of scope, and they are empty today. B then reads the product's API alone, and says so. Pages were read on a copy on 2026-12-13 (`2-11-0-inherited-pages-demonstration-record.md`) |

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
