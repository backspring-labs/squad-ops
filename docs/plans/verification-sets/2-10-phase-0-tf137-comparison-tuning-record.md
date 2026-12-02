# 2.10 Phase 0 — the engine comparison's tuning stage: record (the pre-registration's §3)

**What it decided:** Arm B's recipe is `infra/tensorfold/recipes/candidates/qwen27b-nvfp4-tf137-parallel2.yaml`, the
merged 1.3.7 recipe, with no flag changed. It's frozen in the PR that adds this record. The stop before the counted
run wasn't reached, so all four counted arms run.

- **Pre-registration:** `2-10-phase-0-tf137-comparison-preregistration.md`, registered on #3310 on 2026-12-01.
- **Uncounted:** nothing here is a bar reading. The tuning envelopes are never held-out.
- **Records:** `var/engine_replay/2026-12-01-tf137-comparison/` on the Spark: `wire-check/` and `tuning/` (each
  arm's rows and raw streams, `scores.jsonl`, and a `reading-*.json` per recipe).

## 1. What ran

On 2026-12-01, with the Spark's engine exclusive to it (main at b334437c, the deploy at 24a02100):

| when (ET) | what |
|---|---|
| 19:00–19:01 | the wire check: two tuning envelopes through the replay on 1.3.7 |
| 20:10–20:27 | 0.6.6, production's recipe: the reference |
| 20:27–20:44 | 1.3.7, the merged recipe |
| 20:45–21:12 | 1.3.7, the checkpoint's own MTP head as the drafter, depth 3 |
| 21:13–21:30 | 1.3.7, no prompt cache |
| 21:30–21:46 | 1.3.7, a thinking budget of 4,096: the side reading |
| 21:47–21:49 | production's recipe back; every arm scored on one framework revision |

Each ran the 15 envelopes of `2-10-phase-0-tuning-subset-3310-b.json` at seed 1001, from a fresh engine start. No
call failed and none was cut at its cap. After each arm the engine had finished 17 requests: the arm's 15 and the
switch's 2. Nothing else used the engine.

## 2. The readings, each against 0.6.6 on the same 15 envelopes

| recipe | median wall-clock ratio | median first-token ratio | first answers passed | net validity loss | total wall-clock | accepted drafts | tokens a round | ms a round |
|---|---|---|---|---|---|---|---|---|
| 0.6.6, production's (the reference) | 1.000 | 1.000 | 12 of 15 | | 1,007 s | 28.5% | 5.36 | 100.4 |
| 1.3.7, the merged recipe | **1.050** | 1.817 | 13 of 15 | −1 | 1,007 s | 29.1% | 5.44 | 101.5 |
| 1.3.7, no prompt cache | 1.051 | 1.817 | 13 of 15 | −1 | 1,009 s | 29.1% | 5.44 | 101.6 |
| 1.3.7, the MTP head as the drafter | 1.714 | 1.863 | 13 of 15 | −1 | 1,608 s | 26.7% | 3.17 | 101.1 |
| 1.3.7, a thinking budget of 4,096 (side reading) | 1.030 | 1.832 | 13 of 15 | −1 | 947 s | 29.5% | 5.44 | 101.7 |

- **The wall-clock ratio** is the median over the 14 pairs with no prompt-cache hit on either side.
- **A net loss of −1** is a gain: 1.3.7 passed one envelope 0.6.6 didn't, and lost none.
- **The two engines' replies differ at one seed,** so a pair's ratio also carries the difference in reply length.
  The merged recipe's 15 ratios run from 0.66 to 1.79. The totals are the steadier figure: 1,007 seconds on each.

## 3. The choice, by §3's rule

> the variant with the lowest median paired wall-clock ratio against 0.6.6, among those losing no validity on the 15

- **The merged recipe: 1.050.** No variant is lower. Without a prompt cache it reads the same to two places, and the
  MTP drafter is 1.714. None lost validity.
- **Only two variants ran,** of the three §3 allowed. Its closed list has two settings, and the merged recipe's
  reading put the gap in neither: drafting matched 0.6.6's, and the gap is the prompt pass, which no listed flag
  changes. A second depth for a drafter that took 71% longer at its default depth wasn't worth a run.
- **The side reading** (a thinking budget of 4,096) passed the same 13. Against the merged recipe it wrote 5.5%
  fewer tokens in 6% less time.
  It can't be Arm B's recipe, by §3. It's a candidate for a later recipe question on whichever engine is kept.

## 4. The stop before the counted run

§3 stops the counted run when the best variant's median ratio is above 1.25. It's 1.050, so the counted run goes
ahead.

## 5. The mechanism predictions, as far as 15 envelopes show them

These are the pre-registration's §5 predictions. The counted run decides each; this is the early reading.

| prediction | on tuning |
|---|---|
| 1. A drafting round costs the same on both engines, within 5% | holds: 101.5 ms against 100.4 |
| 2. 1.3.7 keeps fewer drafted tokens a round | doesn't hold: 5.44 against 5.36. The gap on the first serve's one invented prompt didn't appear on the squad's envelopes |
| 6. 1.3.7's prompt pass is the slower one, so its first-token ratio is above its wall-clock ratio | holds: first token 1.82 times, wall-clock 1.05 times |

**What it means for the counted run's bars.** The first-token bar passes at 1.10 or under and fails above 1.25. At
1.82 on tuning, 1.3.7 is likely to fail it. The bar was registered before this reading, and it stands.

## 6. Differences from §3 as registered

- **It took 1 h 40 min,** not the 3.5 h estimated: the 15 envelopes ran in about 17 minutes an arm.
- **Two variants, not three** (§3 above).
- **The wire check ran beside a checkpoint download.** It's a check of the harness, not a timing. Every tuning arm
  ran after the download had ended, with nothing else on the box.

## 7. A finding outside the comparison: the memory watchdog isn't installed

The pre-registration's stop conditions name the memory watchdog (SIP-0111 §5.6), which is to run always as the host
service `squadops-memory-watchdog`. On 2026-12-01 the unit wasn't installed on the Spark: systemd has no such unit,
and the last watchdog record is 2026-10-14. Installing it needs sudo, which is the owner's. The counted run starts
`scripts/dev/ops/memory_watchdog.py` itself and stops it at its end, so the stop condition holds for the run. The
tuning stage ran without it; MemAvailable was 75 GiB or more after each of its loads.
