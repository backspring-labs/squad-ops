# 2.10 Phase 0 — pre-registration of the parallel-2 recipe's qualification (the plan's §0.1, Arm A; 0C; deliverable 12)

**Status: APPROVED by the owner, 2026-11-30, about 08:30 ET**, in the Spark session: "Approved. Start when the setup
is done". The bars (§5), the run (§3, §4) and the decision rule (§1) are approved as revised on the MacBook lane's read.
- **The quiet window:** today, from the end of setup (about 09:30 ET) until the run ends. Nothing else runs on the
  Spark, and the operator's crew stays off the engine. The engine's own counters show no crew key has made a request
  since it last started (2026-11-26).
- **Registered** when this file, the split and the plan are merged and their sha256 are posted on #3310, before the
  first counted call.
- **Not approved here:** the TensorFold 1.3.7 image build and the upgrade comparison, which are each their own.

## 1. What it decides

Production serves `infra/tensorfold/recipes/candidates/qwen27b-nvfp4-parallel2.yaml`: the qualified 27B recipe with
`--parallel 2`, switched in by hand on 2026-10-30.
- **The gap:** it has served without a qualification of its own. Its status says so: "candidate … requires
  post-cycle long-context/memory/overlap validation before use".
- **Why it comes first:** the plan qualifies it before it's the reference for shared inference.
- **The rule if it fails** (the plan's §0.1): "If it fails a bar, production goes back to the single-stream qualified
  recipe, and that becomes the reference."

**The two questions:**
1. **At one stream:** does the parallel-2 recipe cost anything against the qualified recipe, in speed or validity?
2. **At two streams:** does it give useful aggregate throughput, at a per-call latency and validity a squad can work
   with?

**What it decides:**
- **Passing both:** the parallel-2 recipe is frozen and qualified, the bootstrap pins it (#3353), and it's Arm A's
  shared-inference reference.
- **Failing either:** production goes back to `infra/tensorfold/recipes/qwen27b-nvfp4.yaml`, which the bootstrap
  already pins, and that's the reference.

**What it doesn't measure:**
- 4 and 8 streams (0C's evaluated and exploratory runs, under their own stop conditions);
- the engine and model comparison (0D);
- Group Run (0E);
- application quality. Validity is emission validity, read by each task type's own handler, as in 2.3.

## 2. The fixed parts

| what | value |
|---|---|
| the envelopes | a fresh stratified selection, by seam and stack, from envelopes captured **after** the 2.3 split (2026-10-12). The 2.3 sets are spent: tuning shaped 2.3's recipe, and its held-out set was 2.3's counted run. 4,637 are stored, about 4,200 of them since then: build authoring 2,137, plan writing 1,508, repair 287, proposal writing 270 (read 2026-11-30) |
| the split | `2-10-phase-0-split-3310.json`, sha256 `c5270684213127dcd4a62f4ec80297dc0c33a6cb1aff306ec3d7a9d42a7442b8`: `engine_replay.py select --seed 3310 --captured-after 2026-10-12 --seam-floor 20` (#3368). Strata are task type × stack (35), each giving 2 tuning and 8 held-out envelopes (272 held-out) |
| the plan | `2-10-phase-0-plan-3310.json`, sha256 `af892b5c25fb96c329a958d885d08314974691db7d9291cd58ae60f1f4a8d057`: `engine_replay.py plan --seed 3310 --keep 0.5 --seam-floor 20 --panel-per-cell 1`. **A seeded half of the split, by the owner's ruling of 2026-11-30**, taken before any call: half of each stratum, each seam topped back up to 20. That gives **144 held-out envelopes**: plan writing 68, build authoring 32, repair 24, proposal writing 20. The order is one seeded shuffle, with no envelope twice in a row. **The drift panel is 12**, one per seam and stack |
| generations | one per envelope per arm, seed 1001, as 2.3 ruled |
| each call's settings | the envelope's own messages, `max_tokens` and reasoning, at the recipe's `parity_effort`, with production's sampling |
| a call's deadline | 1,800 s. A timeout enters at its deadline and counts as a failure |
| the validators | each task type's own handler on the deploy, through `engine_replay.py score`. Their revision is the containers' framework SHA |
| the deploy | one deploy for every arm, recorded by its deploy record, which names the engine's recipe from its command line (#3340). A rebuild between arms voids the arms after it |

## 3. The arms

| arm | recipe | streams | what it answers |
|---|---|---|---|
| R1, the reference | `qwen27b-nvfp4.yaml` (qualified, single-stream) | 1 | the baseline |
| C1 | `candidates/qwen27b-nvfp4-parallel2.yaml` | 1 | question 1, against R1 |
| C2 | `candidates/qwen27b-nvfp4-parallel2.yaml` | 2 | question 2, against C1 |

- **Each arm starts from an engine switch** (`engine_switch.py to-tensorfold <recipe>`). The restart is the cache
  reset, and it's recorded (#3354). C2 follows C1 on the same engine with no restart between them, and its prefix
  cache is left out of the speed median by `engine_arms`' cache rule.
- **The order is fixed:** R1, C1, C2, with each arm's drift panel at its start and its end.

## 4. The run

1. **The second client's quiet window.** The operator's second client stops sending to the engine for the run, about
   15–17 h (§6), so the measured streams are the replay's own. The window is the owner's to name. The run doesn't
   start without it.
2. **R1:** the switch to the qualified recipe, its healthy generation, then `panel-start`, `held-out` and
   `panel-end`.
3. **C1:** the switch to the parallel-2 recipe, then the same three parts.
4. **C2:** `held-out --streams 2`, then `panel-end`.
5. **Scoring:** `engine_replay.py score` on all three arms.
6. **The readings** (§5):
   - `engine_arms.py compare` with R1 as the reference and C1 as the candidate;
   - `engine_arms.py compare` with C1 as the reference and C2 as the candidate, for validity;
   - `engine_arms.py compare` with R1 as the reference and C2 as the candidate, for C2's p90 against today;
   - `engine_arms.py streams` with C1 as the single-stream arm and C2 as the two-stream arm.
7. **Production after the run:** the parallel-2 recipe if it passed, the qualified one if it failed, by a switch.
   Then the second client is told it can resume.

**What stops it:**
- the memory watchdog's floors (16 GiB after load, and swap);
- three failed calls in a part (`THREE_FAILURES`), which stops the part and is reported;
- a thermal reading over the host's ceiling, or MemAvailable under 16 GiB during C2, which stops C2 and fails its
  memory bar.

## 5. The bars, the Spark lane's recommendation for the owner

| reading | bar | why this value |
|---|---|---|
| **Q1 speed:** C1 over R1, the median paired wall-clock ratio (cache-free pairs) | **≤ 1.10**, at a truncation rate no worse than R1's | `--parallel 2` reserves a second lane's KV cache. A single stream may pay something, and a tenth is the most a squad's serial work should give up |
| **Q1 validity:** paired, on the same envelopes at the same seed. The **net loss** is the envelopes R1 passed and C1 failed, less the reverse | **net loss ≤ max(1, ⌊0.05·n⌋)**, overall and in each seam (`engine_arms.py compare --validity-margin 0.05`) | the same model and checkpoint. A margin read as a rate fails a 20-envelope seam on one flip, and a paired count reads the same evidence without that noise |
| **Q2 throughput:** C2's aggregate tokens per second over its span, against C1's | **≥ 1.25** | below that, a second lane doesn't pay for its memory. The uncounted dry run of 2026-11-30 read 1.43 on four tuning envelopes (#3362) |
| **Q2 latency:** C2's per-call wall-clock against the same call in C1 | **median ≤ 1.75, p90 ≤ 2.25** | each call shares the GPU, so it's slower. A single-stream engine with a second client queues the squad's call behind the other's, up to about 2× for long calls, so these say sharing is no worse than queueing. **The median bar doesn't bind:** with both streams busy, throughput ≈ 2 ÷ the median slowdown, so Q2's throughput bar already holds the median to about 1.6. It's recorded, not tested. The dry run read 1.41, p90 1.48 |
| **Q2 latency against today:** C2's p90 per-call wall-clock against the same call in R1 | **≤ 2.5** | R1 is what a squad gets today when it's alone. This is the honest baseline for the critical path |
| **Q2 truncation:** C2's truncation rate against C1's | **no higher** | two lanes share the KV budget, so a long generation under contention is where truncation would rise |
| **Q2 first token:** the median TTFT ratio, C2 over C1 | **≤ 2.0** | a supervisor's short request reads its first token first. The dry run read 1.64 |
| **Q2 validity:** C2 against C1, paired as Q1 is | the same net-loss bars as Q1 | concurrency must not change what comes back |
| **Q2 fairness:** each stream's share of C2's completion tokens | **between 0.35 and 0.65** | one stream starving the other is the shared-inference failure. The dry run read 0.56 and 0.44 |
| **Q2 failures:** calls failed or not run in C2 | **no more than C1's** | concurrency must not add failures |
| **Q2 memory:** MemAvailable during C2, sampled each minute | **≥ 16 GiB throughout** | SIP-0111's floor after load, with two lanes' KV caches |
| **The drift panel**, each arm, start against end | all but one reply identical, median wall-clock change within 10% | 2.3's rule. An arm that drifts is re-run, not read |

**Across arms, replies are judged by the validators, never by identity.** C1 may run another batching kernel than R1
even at one stream, so a reply can differ at seed 1001 by numerics alone. The drift panel reads repeatability within
an arm, not across arms.

**How the bars are read:**
- **Each bar is read at the point estimate** and recorded with its interval where `engine_arms` bounds it.
- **Passing:** passing every bar is a qualification.
- **Failing:** failing any bar is a failure of that question, and §1 decides.
- **No re-running a passed or failed arm:** an arm is re-run only for a drift or a stop, and a re-run is recorded as
  one.

**The supervisor's latency objective** is 0C's too: a short supervisory request, made during long development
generation, answers within a tail-latency bound. It needs a probe the replay doesn't have yet: a short envelope sent at
a fixed point inside a long one. It's filed as a prerequisite of 0C's full reading, not of this qualification. This
qualification's TTFT bar is its nearest reading.

## 6. The estimate

- **Each single-stream arm's held-out part:** 144 calls at about 2 minutes a call (2.3's TensorFold pace): about 5 h.
- **C2:** about 3 h.
- **The panels:** 12 calls at each arm's start and end, about 2 h in all.
- **The switches and scoring:** under 1 h.
- **In all:** about 15–17 h.
- **Why it isn't the whole split:** the full split of 272 would have taken about 30 h. The owner chose the seeded half
  on 2026-11-30, before any call, to keep the window to one day and night.

## 7. What's already been run, uncounted

- **#3362's dry run (2026-11-30):** four tuning envelopes from the 2.3 split, on the parallel-2 recipe at 1 and 2
  streams, each capped at 2,048 tokens. It showed the tools produce both readings. Its figures are quoted beside the
  bars only as orientation. They're not a reading, and no bar was set from them alone.

## 8. What has to land first

1. **#3359:** the adapter's release check on a shared engine. Without it, a cancelled call on the shared engine fails the
   next for nothing.
2. **#3362 (merged):** the replay at N streams and `engine_arms`. **#3368:** the paired net-loss reading, the seam
   floor and the date filter in `select`, and each arm's engine identity. The C2-against-R1 p90 is `compare`'s `p90_ratio`
   with R1 as the reference and C2 as the candidate. A streams reading refuses two recipes' arms.
3. **#3363 and #3340's part 2:** the deploy record names the engine's recipe, and each arm's manifest records the
   engine's identity at its start. `engine_arms` refuses arms that differ in anything but the recipe or the stream
   count compared.
4. **#3353's rollback part:** a failed switch restores the recipe that was serving.
