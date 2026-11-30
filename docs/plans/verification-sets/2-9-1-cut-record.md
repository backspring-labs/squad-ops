# 2.9.1 cut record: each item's done-when, read, and what the evidence doesn't cover

The 2.9.1 plan (`docs/plans/2-9-1-plan.md`, adopted 2026-11-28) is a patch on the 2.9 line: four items that 2.9's
certification window met. This record reads every item's **done when** and the plan's cut criteria (§3).

## 1. The deploys, and what the tag adds

| What | Where | Built from | Loaded |
|---|---|---|---|
| The runtime, with #3312 | the Spark, `dep_dfd72a11c9f6` | `fbf77469` | 321 / 0 |
| The Studio worker | the MacBook | 2.9.0's `de2009d8`, until it moves to the tag (§4) | — |

**What the tag adds beyond the Spark's deploy:** the three worker changes (#3319, #3320 and #3321), plus documents.
- **They run on the MacBook's worker, never on the Spark.** The runtime doesn't load them.
- **#3321 changes the `environment` a play names** (§4), and #3319 moves `harness.observe`'s digest.

## 2. Each item's done-when, read

| Item | Done when | Read | Evidence |
|---|---|---|---|
| 1. #3312 | the PR merged, with R5.38 and its ledger row | **met** | PR #3318 (`fbf77469`); SIP-0117 R5.38; the failing case posted on #3312 on main `4fd1a487`, and passing after |
| 2. #3298 | the route played, and the issue says whether it got through and, if not, at which action and why | **met, with one point read differently (below)** | PR #3319 (`def67bfe`); the four hand plays on #3298, 2026-11-28 |
| 3. #3303 | the PR merged | **met** | PR #3320 (`49cadbf7`); one test for each outcome: an activation, a refusal before the play and a stop during it |
| 4. #3313 | the PR merged, and the worker requalified | **met, with one point read differently (below)** | PR #3321 (`688a9cc9`); two plays with different reader digests name two environments |
| The cut: main's CI | green on the last item's merge | **met** | main's CI on `688a9cc9`: 12 of 12 jobs, 2026-11-29 |

### 2.1 Items 2 and 4: "on the requalified worker"

The plan's done-when for both items names a requalified worker. Building them showed that a qualification record doesn't
bind the harness or the console reader, so neither change requires one. The MacBook lane planned one qualification run
on main as a check, with the three worker changes merged together.

That run hasn't happened. The Mac locked itself after the window's keep-awake ended, and the qualification scenario
clicks, so under R5.37 it would be refused as `locked`. Neither lane unlocks the Mac. So the run is **not yet read**,
and it waits for the owner. Its result goes on #3298 and #3313.

**What stands in for it:**
- **For item 2:** four hand plays on the pinned place, on 2026-11-28 from 22:22 to 22:28 ET, from the fix's branch, with
  the worker stopped. Each is posted on #3298 in counts, with no product text.
  - The character's position reads a value; it read `absent` before the fix.
  - A `move_to` on flat ground arrives.
  - With its target's height measured, a `move_to` to the portal arrives, and the next screen opens.
  - The play then stopped at a control the product's own screen didn't show. That is a fact about the product's
    screen, which the 2.10 plan's item 3 maps. It isn't a defect in the reader.
- **For items 3 and 4:** the tests on main's CI, whose Python paths cover both changes.

**Ruled by:** the Spark lane, under the owner's 2.9.1 go-ahead of 2026-11-28. The cut doesn't wait for an unlock that
only the owner can give.

## 3. The plan's other cut criteria

- **No certification window.** None was run, as §3 of the plan says.
- **The existing stacks:** no shakeout pair, and none needed.
  - #3312's change is asked only on a remote operation's re-run (`_rerun_operation`, for a task that `runs_an_operation`).
    A web stack's cycle never reaches it.
  - #3319, #3320 and #3321 run only on the Studio worker.
- **#3309** moved to 2.10, in the 2.10 plan's revision (PR #3308).

## 4. What the evidence doesn't cover

- **No live run of #3312's rule.** No 2.9.1 Campaign ran. The tests enter where the live run enters (`_try_accept_patch`),
  and they reproduce case 1's shape from its readings. The rule is first played in the next window that meets a setup
  failure.
- **The three worker changes haven't been played together on main.** That is §2.1's run, still to come.
- **`environment` moves when the worker moves to the tag.**
  - A cycle whose baseline is read before the move and whose candidate is read after it fails R5.32's condition 2, so
    nothing is attributed.
  - So the worker moves between cycles, never during one. The release notes say so.
- **A scenario still can't reach a state behind the product's menu.** Item 2 makes `move_to` able to arrive. Reaching
  such a state needs the place's map, which is 2.10's item 3.
- **The game didn't improve.** 2.9.1 claims no product change.

## 6. Read after the tag (2026-11-29)

- **§2.1's qualification run is read, and it passed.** The owner unlocked the Mac at about 10:00 ET, and the MacBook lane
  played the qualification scenario once, on main at the tag (`36dc835f`), with all three worker changes:
  - it completed in 75.4 s, with 2 of 2 assertions passing and no script error named;
  - the front reading was permitted, not activated, with Studio in front;
  - `harness.observe` reads the digest the #3298 branch played;
  - the `environment` digest moved, with every harness digest the same, which is #3313's console reader.

  It's posted on #3298 and #3313, in structure and counts.
- **A shakeout pair ran after all, for the release package.** §3 said none was needed, but the package needs a cycle's
  evidence. So the pair ran on `dep_dd562984fb60`, built from the tag and loading 321 of 321 checks
  (`2-9-1-cut-shakeout-*.yaml`):
  - FastAPI + React `cyc_6714a9b3e405`: accepted, 21 of 21, boot audit PASS, no intervention, 22 min;
  - Next.js `cyc_a52a58ed17aa`: accepted, 20 of 20, boot audit PASS, no intervention, 30 min.

  Neither ran a correction round, and there's no seam finding. The web stacks are unchanged by 2.9.1, as §3 read.
