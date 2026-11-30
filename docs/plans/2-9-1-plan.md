# 2.9.1 plan — what the 2.9 certification window met, fixed small

**Status: ADOPTED (2026-11-28).** The MacBook lane recommended the scope after the 2.9.0 cut, and the owner approved it
in that session: "go ahead with 2.9.1 as you recommended". In the Spark lane's session the same evening (22:16 ET), the
owner confirmed that the Spark lane takes its part. They also confirmed that 2.9's cut rule carries over (§3).

**What 2.9.1 is.** A patch on the 2.9 line (CLAUDE.md, #281: urgent or small fixes, either lane). Each item is something
the 2.9 certification window met, and each is a fix to a seam a 2.9 item built. None changes a design beyond the numbered
SIP-0117 amendment it names. Nothing here makes the game better; gameplay is 2.10's (`2-10-0-plan.md`, PR #3308).

**The claim it makes:**

> **A setup failure the run named and repaired stays repaired, a scenario's route through the portal is played or its
> failure named, and the worker's record says when it acted and which reader it read with.**

---

## 1. The items

Every fix starts from a failing case on main, posted on its issue, and ships in its own PR through `safe_merge.sh`.

### 1. A setup-failure correction is judged by what it was sent to fix (#3312) — the Spark lane

- **The defect:** the window's case 1. R5.32 named a changed script that didn't compile, and the run's correction was
  dispatched. The repair fixed it, and its re-run executed every assertion. One assertion then failed on a separate
  defect, and the repair was refused. The run replayed the unrepaired tree for the same error, and a second task re-made
  the same repair.
- **The fix:** the repaired tree's re-run is kept when three things hold:
  - the round was R5.32's;
  - every assertion executed;
  - no attributed error still raises.

  What the newly executed assertions show is then the next round's failure (SIP-0117 R5.38).
- **Verified by:** tests entering at `_try_accept_patch`:
  - the case-1 shape is kept;
  - three refusals stand: an assertion still not executed, the attributed error still raised, and an executed
    failure's repair.
- **Done when:** the PR is merged, with R5.38 and its ledger row.

### 2. A scenario's route through the portal (#3298) — the MacBook lane

- **The question:** whether a frozen scenario can take the player through the portal, so that a played criterion can read
  a state that only holds past it. The certification rehearsal's rulings read such a state headless, because no scenario
  had played that route.
- **The defect found reading it:** `move_to`'s arrival. The harness's `observe` step resolves the player's character
  through the player's property.
- **The fix:** in that step. It moves `harness.observe`, so the worker is requalified.
- **Verified by:** the harness's tests, the requalification record, and one live play of the route on the requalified
  worker. Its result goes on the issue in the reader's vocabulary and in counts, with no product path or text.
- **Done when:** the route has been played on the requalified worker, and the issue says whether it got through and,
  if not, at which action and why.

### 3. The worker logs each activation and front refusal (#3303) — the MacBook lane

- **The gap:** the worker writes no log line when it brings Studio to the front, or refuses to (R5.33, R5.37). In
  rehearsal 2's case 2, "brought forward exactly once" had to be read from the result's timing, the unchanged Studio
  process and the code's single call.
- **The fix:** one log line per activation and per refusal, in the worker's front check. It gives the operation, the
  outcome, `front.was` and the activation's duration, and never names the app in front. No `harness.*` digest moves.
- **Verified by:** tests at the front check, one for each outcome.
- **Done when:** the PR is merged.

### 4. `environment` names the console reader (#3313) — the MacBook lane

- **The gap:** a play's `environment` (R5.32) doesn't name the worker's console reader. #3306 changed what the reader
  names, while no `harness.*` digest moved and `environment` stayed the same. So two worker checkouts with different
  readers name one `environment`, and 2.9's records had to name the worker's commit for every play.
- **The fix:** the reader's identity becomes part of what `environment` names, as the harness modules are. It moves what
  every later play names, so the PR says so and the worker is requalified, as for item 2.
- **Verified by:** a test showing two readings by different readers don't share an `environment`.
- **Done when:** the PR is merged and the worker is requalified.

### Moved to 2.10: #3309

A correction that emits nothing is still retested on an unchanged tree. Its fix belongs with #3272, the row-8 repair's
prompt that lacks the script error, and with item 11 of `2-10-0-plan.md`. It goes into that plan's revision (PR #3308).

---

## 2. The ledger

Each item is a part of SIP-0117. Its row goes into SIP-0117's delivery ledger as **shipped** in the PR that builds it,
naming that PR and the issue it closes.

No row is placed ahead of its fix. A placed row needs its issue labelled `sip:0117` in `sips/open-issues.json`, and only
the maintainer scripts write that. A shipped row needs neither.

---

## 3. The cut

- **The criteria:**
  - items 1–4 each meet their **done when**;
  - main's CI is green on the release commit.
- **No certification window.** Each item is verified by its own tests, and item 2 also by its live play. A patch needs no
  window. The 2.10 plan's Phase 0 is where the next window opens.
- **The procedure** is CLAUDE.md's release cut.
  - **The maintainer scripts** (the bump, `refresh_open_issues.py`, `sip_sweep.py`, `attach_release_records.py`) need
    the owner's OK in the session that runs them.
  - **The release PR's merge and the tag:** the Spark lane pings the owner and waits five minutes, read from the clock.
    If there's no answer, it merges through `safe_merge.sh` and pushes the tag. That is 2.9's rule (amendment 13h of
    the 2.9 pre-registration), and the owner carried it over on 2026-11-28.
- **The package's records:** a record that quotes the private product's facts is withheld with its reason, as at
  2.9.0.

## 4. What 2.9.1 doesn't claim

- **That a named, attributed error always ends repaired.** Item 1 keeps a repair that fixed its error. A correction
  that emits nothing (#3309), and a row-8 repair that isn't told the error (#3272), are 2.10's.
- **That the game improved.**
- **Cases 3 and 3b.** They weren't run at 2.9.0, by the owner's ruling, and aren't run here.
