# 2.10 Phase 0 — the model comparison's screening and tuning: record (the pre-registration's §3)

**What it decided:** Arm C's recipe is `infra/tensorfold/recipes/candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`,
the candidate recipe, with no flag changed. It's frozen in the PR that adds this record. The screening bar passed, so
Flash Next's counted run goes ahead.

- **Pre-registration:** `2-10-phase-0-flash-next-comparison-preregistration.md`, registered on #3310 on 2026-12-01.
- **Uncounted:** nothing here is a bar reading of the counted run. The tuning envelopes are never held-out.
- **Records:** `var/engine_replay/2026-12-02-flash-next-comparison/tuning/` on the Spark: each arm's rows and raw
  streams, `scores.jsonl`, a `reading-*.json` per recipe, and the engine's and the switches' logs.

## 1. What ran

On 2026-12-02, with the Spark's engine exclusive to it (the deploy at 24a02100; main at c9e9ef08 for the screening and
at 7a006d56 from 13:54, a merge of documents only):

| when (ET) | what |
|---|---|
| 12:19–12:55 | 0.6.6, production's recipe: the reference's other 20 tuning envelopes (its 15 from the engine comparison's tuning stage stand) |
| 12:55–13:46 | Flash Next's candidate recipe on all 35: the screening replay |
| 13:46–13:48 | production's recipe back; both arms scored on one framework revision |
| 13:54–14:34 | the draft-depth variant: the engine refused it, and no call was sent (§4) |
| 14:34–14:52 | a thinking budget of 4,096 on the 15-envelope subset: the side reading |
| 14:52–14:55 | production's recipe back; every arm scored again on one framework revision |

Every call ran at seed 1001 from a fresh engine start. No call failed. After each Flash Next arm the engine had
finished its calls plus one: a measure-only switch sends one generation, since the squad's clients stay where they
are. Nothing else used the engine.

## 2. The screening replay, on all 35 tuning envelopes

**The bar (§3):** on the 17 plan-writing envelopes, a paired net validity loss against the reference of at most 1,
and no more answers cut at the cap or lost to runaway thinking than the reference's.

| reading, plan writing (17) | Flash Next | the 27B on 0.6.6 | the bar | |
|---|---|---|---|---|
| first answers passed | 16 | 15 | a net loss of at most 1 | **passes** (a net loss of −1: one gained, none lost) |
| cut at the cap | 0 | 0 | no more than the reference's | **passes** |
| runaway thinking | 0 | 0 | no more than the reference's | **passes** |

**All 35, recorded beside it:**

| seam | pairs | Flash Next passed | the 27B on 0.6.6 passed |
|---|---|---|---|
| plan writing | 17 | 16 | 15 |
| build authoring | 8 | 5 | 6 |
| repair | 7 | 5 | 5 |
| proposal writing | 3 | 2 | 2 |
| **all** | **35** | **28** | **28** |

| reading, all 35 | Flash Next | the 27B on 0.6.6 |
|---|---|---|
| median paired wall-clock ratio (24 pairs with no prompt-cache hit) | 0.919 | 1.000 |
| median first-token ratio | 1.368 | 1.000 |
| total wall-clock | 2,793 s | 3,145 s |
| decode rate | 66.8 tok/s | 51.2 tok/s |
| prompt pass | 1,973 tok/s | 2,721 tok/s |
| tokens written | 179,163 | 158,080 |
| of them thinking | 125,949 | 99,513 |
| cut at the cap | 1 | 2 |
| runaway thinking | 1 | 0 |
| drafted tokens accepted | 61.8% | 29.6% |
| tokens a drafting round, and its cost | 3.13 in 46.8 ms | 5.30 in 100.7 ms |

- **The one runaway is outside the bar's scope, and it's the reference's near-runaway too.** It's a QA repair
  envelope with a 12,288-token cap. Flash Next spent all 12,288 on thinking and wrote nothing. The 27B spent 12,021
  of its 12,288 on thinking and was cut at the cap as well, with 891 characters written. Neither answer passed.
- **Flash Next writes more:** 13% more tokens and 27% more thinking, which takes back part of its faster decode.
- **Its drafting is its own.** The checkpoint's MTP head drafts natively, with no separate drafter: rounds half as
  long as the 27B's, with twice the share accepted and fewer tokens in each.
- **Build authoring lost one of 8.** Two of Flash Next's answers failed where the 27B's passed (a test suite that
  failed when run, and an assembly answer with no fenced code block), and one passed where the 27B's was cut at the
  cap.

## 3. Memory

- **The engine's plan at startup:** "model 76.62 GiB; 2 streams at once, 2.26 GiB each at a 65536-token window, of
  7.9 GiB left after a 20.0 GiB reserve", with a 3.4 GiB prompt cache. It loaded in 234.5 s.
- **MemAvailable** was 27.0 GiB after the load and 24.9 GiB at the end of the 47-minute screening. On the side
  reading's serve it was 28.8 GiB after the load and 23.7 GiB at its end. The counted run's floor is 16 GiB.
- **Swap climbed while Flash Next served.** It read 0.01 GiB before the screening's load and 1.13 GiB at its end,
  then 0.82 GiB once production's recipe was back. On the side reading's serve it went from 0.82 to 1.15 GiB.
  The 27B's arms on either engine left swap flat.
- **The prompt cache** filled its 3.4 GiB within the first ten calls and evicted from then on (12 hits, 25 misses
  and 53 evictions over the screening).

**What it means for the counted run.** Its memory bar is MemAvailable at 16 GiB or more throughout "and swap not
climbing", and prediction 5 says "no swap". On this reading the floor holds and the swap half is likely to fail. The
bar was registered before this reading, and it stands.

## 4. The variants

§3 allows at most two variants, each changing one setting from a closed list, and runs one only when the
candidate's reading points at it.

- **The MTP head's draft depth: the engine refuses it for this checkpoint.** The candidate's reading pointed at
  it: 38% of drafted tokens are rejected, and the checkpoint's model card measured a depth of 3 where the engine's
  own chain drafted a median of 3.6 tokens a round. The variant's start failed:

  > `--mtp-drafts: this CUDA family's drafts are not tunable; serve it without --mtp-drafts or --mtp-confidence`

  So the setting isn't in the matrix on this engine, and `candidates/flash-next-mlx4mtp-tf137-mtp3-parallel2.yaml`
  is removed in this PR: a recipe the engine can't serve. No call was sent on it.
- **The prompt cache's size: not run.** The cache gets hits, the wall-clock ratio is read on pairs with no cache hit,
  and the floor holds with it. Swap climbs with 24 GiB still available, so the cache's 3.4 GiB isn't what's short.

## 5. The choice, by §3's rule

> the variant with the lowest median paired wall-clock ratio against the reference, among those losing no validity
> on the 15

**The candidate recipe is the only one in the matrix,** so it's Arm C's recipe.

| on the 15-envelope subset | median wall-clock ratio | median first-token ratio | first answers passed | total wall-clock |
|---|---|---|---|---|
| the 27B on 0.6.6 (the reference) | 1.000 | 1.000 | 12 of 15 | 1,007 s |
| Flash Next, the candidate recipe | 0.886 (11 pairs with no cache hit) | 1.384 | 11 of 15 | 950 s |
| Flash Next, a thinking budget of 4,096 (side reading) | 0.872 (10 pairs) | 1.451 | 9 of 15 | 798 s |

- **On the 15 the candidate recipe is a net one answer down on the reference** (build authoring 2 of 4 against 4 of
  4, plan writing 4 of 4 against 3 of 4), and level with it on all 35. The rule's validity condition chooses among
  variants of one model, and there is no other variant here. What decides whether Arm C runs is the screening bar,
  which passed, and §3's "no stop on speed".
- **The side reading can't be the recipe, by §3, and it lost validity.** The budget changed 4 of the 15 replies (the
  other 11 were the candidate's to the character, from another engine start). Both proposal-writing answers it
  changed went from passed to asked again. It wrote 17% fewer tokens in 16% less time.

## 6. Differences from §3 as registered

- **One variant was refused by the engine and none ran** (§4). The stage's matrix is the candidate recipe alone.
- **The refused start cost 40 minutes.** The engine exited at once and Docker restarted it in a loop, which the
  switch's ready wait read as still starting until its 2,400-second deadline. Production's recipe was down for those
  minutes, and the switch's restoration then brought it back. #3405 has the fix.
- **It took 2 h 36 min,** against the 2.5 h estimated.

## 7. The mechanism predictions, as far as tuning shows them

These are the pre-registration's §5 predictions. The counted run decides each; this is the early reading.

| prediction | on tuning |
|---|---|
| 2. Its prompt pass is slower, about 1,800 tokens a second, so its first-token ratio is above 1.25 | holds: 1,973 tokens a second against 2,721, and a first-token ratio of 1.37 |
| 3. Its wall-clock ratio against the reference falls between 0.85 and 1.05 | holds: 0.919 on the 35 and 0.886 on the 15 |
| 5. Memory holds: MemAvailable above 20 GiB, with no swap | the first half holds (23.7 GiB at its lowest); the second doesn't (§3) |

**What it means for the counted run's bars.** The first-token bar fails above 1.25, and Flash Next read 1.37 on
tuning, so it's likely to fail that bar as the 27B on 1.3.7 did. The selection guide prefers Flash Next over
production only at a ratio of 0.85 or under; tuning read 0.92. Both were registered before these readings, and both
stand.
