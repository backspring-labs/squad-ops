# 2.10 Phase 0 — pre-registration of the engine comparison: TensorFold 1.3.7 against 0.6.6 on the 27B (the plan's §0.1, Arm B; 0D)

**Status: APPROVED by the owner, 2026-12-01, about 18:55 ET**, in the Spark session: "It can run when it's ready.
The full focus of this box is your work and coordinated activity with the MacBook session, so you can decided what
runs when. The goal is to get 2.10 phase 0 complete and not be pausing for my approval. We built a plan for this and
you should only ping me for critical surprises."
- **The quiet window** is the Spark lane's to name under that ruling. The MacBook lane is told before it starts, and
  nothing else runs on the Spark's engine until it ends.
- **The MacBook lane's read** was asked for on 2026-12-01 and hadn't come back when the owner approved. It's still
  wanted before the counted run, which follows about 4 h of tuning. A finding from it is taken before B1 starts.
- **Registered** when this file and its plan file (§2) are merged and their sha256 are posted on #3310, before the
  first counted call.
- **Still the owner's:** a bar that lands in its tradeoff band (§5), and the decision that ends Phase 0.
- **Not approved here:** Flash Next (Arm C), 4 and 8 streams (0C), and Group Run (0E). Each has its own
  pre-registration.

## 1. What it decides

Production serves TensorFold 0.6.6 with `candidates/qwen27b-nvfp4-parallel2.yaml`, which qualified at 1 and 2 streams
on 2026-11-30 (the qualification record). Arm B is TensorFold 1.3.7 serving the same checkpoint, drafter, context,
sampling and served id from its own native image (`candidates/qwen27b-nvfp4-tf137-parallel2.yaml`, #3389). Only the
engine changes.

**The question:** does 1.3.7 serve the squad at least as well as 0.6.6 does, at 1 and 2 streams? The plan holds Arm B to
Arm A's bars (§0.2, 0D): "No candidate goes on because it's faster alone."

**What it decides:**
- **Passing every bar:** 1.3.7's recipe is frozen and eligible. It goes on to G2 (the adapter, the registry and the
  live tier) and to Group Run (0E), and it's the engine Flash Next (Arm C) is measured on.
- **Passing with a tradeoff** (a bar in its tradeoff band, §5): the owner rules on it explicitly, with what 1.3.7 buys
  stated beside what it costs. Nothing is adopted by default.
- **Failing a bar:** the 27B on 1.3.7 (path A) isn't eligible on this recipe. The lanes bring the decision to the owner
  (the plan's §0.6). **Flash Next isn't decided by it:** it runs only on 1.x, so path B, Flash Next on 1.3.7, stays open
  and is read by Arm C. Path C, keeping 0.6.6 with the 27B, is a complete ending of Phase 0 if the owner chooses it.
- **B1 and B2 are Arm C's reference:** the plan holds Flash Next to Arm B's bars on Arm B's engine. If Arm C runs on this
  plan and this deploy, B1 and B2 are read against it without being run again.

**What it doesn't measure:** application quality (validity is emission validity, read by each task type's own
handler, as in 2.3 and the qualification), 4 and 8 streams, the supervisor's latency probe (0C's), or the squad's
delivery (0E).

## 2. The fixed parts

| what | value |
|---|---|
| the envelopes | **the unspent half of the 3310 split.** The qualification's plan (`2-10-phase-0-plan-3310.json`) took a seeded half of the split's 272 held-out envelopes and its 12-envelope panel. The other half, 128, has been read by no arm: build authoring 32, plan writing 68, repair 24, proposal writing 4 (read 2026-12-01). **Proposal writing is topped up to 20** with 16 envelopes from the qualification's half, by a seeded draw. Those 16 were read only to qualify Arm A's recipe, never to choose 1.3.7's, and they're named as reused in the record. That gives **144 held-out envelopes** |
| the plan | `2-10-phase-0-plan-3310-b.json`, sha256 `dd2bc37fd6dd6b1797094a655686c17e1bda17277b0af8ffa8455181f29e99ec`, written on 2026-12-01 before any call by `engine_replay.py plan --seed 3311 --seam-floor 20 --panel-per-cell 1 --excluding 2-10-phase-0-plan-3310.json` (§8). A second run wrote the same bytes. It names the 16 reused envelopes, all proposal writing, and the earlier plan's sha256. Its order is one seeded shuffle, with no envelope twice in a row. **The drift panel is 12** of the plan's held-out envelopes, one per seam and stack, drawn as the qualification's was. None was in the qualification's panel; 2 are among the 16 reused |
| generations | one per envelope per arm, seed 1001, as 2.3 ruled and the qualification ran |
| each call's settings | the envelope's own messages, `max_tokens` and reasoning, at the recipe's `parity_effort`, with production's sampling |
| a call's deadline | 1,800 s. A timeout enters at its deadline and counts as a failure |
| the validators | each task type's own handler on the deploy, through `engine_replay.py score`, with every arm's answers scored on one framework SHA |
| the deploy | one deploy for every arm, recorded by its deploy record, which names the engine's image and recipe (#3340). A rebuild between arms voids the arms after it |
| exclusivity | the second client stays off the engine for the counted run (§4) |

## 3. Tuning, uncounted, then freezing

The merged 1.3.7 recipe copies 0.6.6's flags. SIP-0111 §4 chooses a recipe on tuning envelopes only and then freezes
it. This is that step.

- **First, a wire check.** One tuning envelope goes through the replay to 1.3.7, and its raw stream is read before
  anything else runs:
  - the thinking deltas and the usage chunk arrive as the replay reads them;
  - the reply says the effort it rendered is the recipe's `medium`;
  - the drafting counts arrive in the stream. 1.3.7's `docs/api.md` documents them on a whole reply and doesn't say
    which chunk of a stream carries them. If none does, they're read from the engine's own per-request log line.

  A harness fault found here is fixed before any reading, and the check is run again.
- **The tuning subset:** 15 of the split's tuning envelopes, named in `2-10-phase-0-tuning-subset-3310-b.json`: from
  round 1's 35, a seeded draw (seed 3311) of 4 per seam, and all 3 of proposal writing's. They're never held-out.
  Each run is `engine_replay.py run <split> --part tuning --round 1 --only <the 15>`.
- **The matrix:** 0.6.6's recipe as the reference, the merged 1.3.7 recipe, then **at most three variants, each
  changing one setting from this closed list.** Which, and at what values, is decided by where the merged recipe's
  reading puts the gap: drafting, or the prompt.
  - **The checkpoint's own MTP head as the drafter,** in place of DFlash2: `--drafter` naming the checkpoint, with
    `--mtp-drafts` setting its depth (3 by default). Upstream's 27B recipe at v1.3.7 documents it for this
    checkpoint.
  - **The prompt cache's size** (`--prompt-cache-gib`).

  Both flags are in 1.3.7's `capabilities --json` for this box. By upstream's account neither changes a reply: its
  recipes report drafted replies equal to undrafted ones, and resumed prompts equal to fresh ones. Each variant is
  a recipe file and an engine switch.
- **Not in the matrix, and why:**
  - **Anything that changes the replies or their numerics:** `--thinking-budget`, `--kv-cache fp8` and
    `--prompt-precision int8`. Arm B changes the engine alone (§1). With one of these, a difference in validity
    could no longer be put down to the engine.
  - **The checkpoint.** Upstream's table has the MLX 4-bit 27B checkpoint decoding faster than NVFP4 on a GB10 (a
    later fix brought NVFP4's verify about level). Changing it would compare checkpoints. If tuning leaves a gap that
    only the checkpoint could close, it goes to the owner as a matched-checkpoint comparison (the plan's §0.1).
- **One side reading, never a candidate:** the merged recipe with `--thinking-budget 4096`, on the same 15.
  Upstream measured that budget with this model on one GB10 (GPQA Diamond, its issue 3323): correct answers went
  from 58.1% to 82.8% and the run finished 3.2 times sooner, because no reply was cut at its limit. The squad's
  envelopes rarely hit their cap (2 of 144 in the qualification), so the gain here may be small. It's read as
  orientation for a later recipe question, on whichever engine is kept, and it can't become Arm B's recipe.
- **The choice:** the variant with the lowest median paired wall-clock ratio against 0.6.6, among those losing no
  validity on the 15. It's then frozen: image, checkpoint and drafter revisions, every flag, and the sampling
  defaults. The recipe file's status says so, and its sha256 goes on #3310.
- **The stop before the counted run:** if the best variant's median ratio on the tuning subset is **above 1.25**, A1, A2,
  B1 and B2 don't start. The tuning readings go to the owner with paths B and C beside them: Flash Next on 1.3.7 is
  screened either way, and the owner chooses whether the 27B's counted run is still wanted as Arm C's reference. A
  counted run of about 20 h isn't spent on a candidate its own tuning already rules out, without the owner's word.
- **Its cost:** the wire check, then 6 runs of 15 calls (the reference, the merged recipe, three variants and the side
  reading): about 3.5 h.

## 4. The arms and the run

| arm | engine and recipe | streams |
|---|---|---|
| A1 | 0.6.6, `candidates/qwen27b-nvfp4-parallel2.yaml` (frozen) | 1 |
| A2 | the same recipe, from a fresh start | 2 |
| B1 | 1.3.7, the recipe frozen in §3 | 1 |
| B2 | the same recipe, from a fresh start | 2 |

1. **The quiet window.** The operator's second client stays off the engine for the run, about 20–21 h, or about
   24 h with tuning (§6). The Spark lane names it (the owner's ruling above). The engine's own request log is read
   after each part, against the part's calls. A part that holds a request the replay didn't send is run again, and
   recorded as a re-run.
2. **Every arm starts from an engine switch,** which empties the prompt cache. The 2-stream arms send the same
   envelopes as the 1-stream arms before them. 0.6.6 kept none of them across arms in the qualification (12 cache
   hits of 144 in both its arms), but 1.3.7 has an 8 GiB prompt-state cache that might, and that would hand B2 a
   start A2 doesn't get.
3. **A1:** the switch to 0.6.6's recipe and its healthy generation, then `panel-start`, `held-out` and `panel-end`.
4. **A2:** the switch again, then `panel-start`, `held-out --streams 2` and `panel-end`. Both panels run **at one
   stream**, recorded under the arm's own output directory, since a one-stream panel would otherwise land in A1's
   folder and read as already run. The qualification's C2 panel ran at two streams, which was its deviation; this
   one is written into the run.
5. **B1 and B2:** the same as A1 and A2, on 1.3.7's frozen recipe.
6. **Scoring:** `engine_replay.py score` on all four arms, on one framework SHA.
7. **Production after the run:** 0.6.6's parallel-2 recipe, by a switch, whatever the result. A change of production's
   engine is the owner's ruling (§1), never this run's. Then the second client is told it can resume.

The order is A then B. The two engines can't alternate per call, since only one is resident (S). Drift across the run
is read by each arm's panels.

**What stops it:**
- the memory watchdog's floors (16 GiB after load, and swap);
- three failed calls in a part (`THREE_FAILURES`), which stops the part and is reported;
- a thermal reading over the host's ceiling, or MemAvailable under 16 GiB during A2 or B2, which stops the arm and
  fails its memory bar.

## 5. The bars, the Spark lane's recommendation for the owner

Each speed bar has three bands. **Pass** means 1.3.7 costs nothing. **Tradeoff** means the owner rules on it, with what
it buys. **Fail** means it isn't eligible.

| reading | pass | tradeoff | fail | why |
|---|---|---|---|---|
| **1 stream, speed:** B1 over A1, the median paired wall-clock ratio, cache-free pairs | ≤ 1.00 | 1.00–1.10 | > 1.10 | an upgrade that's slower needs a reason. 1.10 is Arm A's own Q1 bar, the most serial work should give up |
| **1 stream, truncation:** B1's rate against A1's | no higher | — | higher | the same checkpoint and cap |
| **1 stream, validity:** paired net loss, B1 against A1 | ≤ max(1, ⌊0.05·n⌋), overall and each seam | — | above | Arm A's Q1 bar, `engine_arms.py compare --validity-margin 0.05` |
| **1 stream, first token:** the median TTFT ratio, B1 over A1, every pair | ≤ 1.10 | 1.10–1.25 | > 1.25 | a short supervisory request feels the first token. Cache hits count here, since a prompt cache that keeps less is a real cost |
| **2 streams, throughput:** B2's aggregate tokens per second over its span, against A2's | ≥ 1.00 | 0.90–1.00 | < 0.90 | today's two clients share the engine; 1.3.7 must carry them as well |
| **2 streams, latency:** B2's p90 per-call wall-clock against the same call in A2 | ≤ 1.00 | 1.00–1.10 | > 1.10 | the tail under sharing |
| **2 streams, 1.3.7's own sharing:** B2 against B1, by Arm A's Q2 bars | throughput ≥ 1.25; first token ≤ 2.0; fairness 0.35–0.65; failures and truncation no more than B1's; validity as above | — | any missed | Arm B is held to the bars Arm A passed |
| **2 streams, validity:** paired net loss, B2 against A2 | as at 1 stream | — | above | concurrency mustn't change what comes back |
| **memory:** MemAvailable during B2, sampled each minute | ≥ 16 GiB throughout | — | under | SIP-0111's floor after load |
| **the drift panel**, each arm, start against end | all but one reply identical, median wall-clock change within 10% | — | otherwise | 2.3's rule. An arm that drifts is re-run, not read |

**Across engines, replies are judged by the validators, never by identity.** The two engines' kernels differ, so a
reply differs at seed 1001 by numerics alone (§7).

**How the bars are read:**
- **Each bar is read at the point estimate,** with its interval where `engine_arms` bounds it.
- **Every bar is read and recorded,** whatever an earlier one showed.
- **No re-running a passed or failed arm.** An arm is re-run only for a drift or a stop, and a re-run is recorded as
  one.

**The mechanism predictions,** written now from the smoke reading (§7), so the result explains itself and isn't only
a rate:
1. **Time per drafting round** is the same on both engines, within 5%, at 1 stream.
2. **1.3.7 keeps fewer drafted tokens per round** than 0.6.6 on the untuned recipe. A speed gap, if there is one,
   comes from this and not from the round's cost. Tuning (§3) is aimed at it.
3. **1.3.7's prompt cache reuses fewer prefix tokens** on repeated prefixes, so its TTFT ratio on cache-eligible
   pairs is worse than on cache-free pairs.
4. **1.3.7 leaves about 7–8 GiB less MemAvailable** after load (its 8 GiB prompt cache is budgeted as host memory).
   B2's minimum stays above 16 GiB.
5. **Validity doesn't move:** the same checkpoint passes within the net-loss bar on both engines.

6. **1.3.7's prompt pass is the slower one,** added from the wire check (§7) before any tuning call: about 1,450
   tokens a second against 0.6.6's about 2,700 on prompts of 11,000 to 18,000 tokens. So its wall-clock ratio is
   worse on envelopes with long prompts and short replies than on the others, and its first-token ratio is above
   its wall-clock ratio. No flag on §3's list changes the prompt pass: upstream's CUDA guide says the native engine
   runs this checkpoint's prompts at full precision only.

A prediction that fails is recorded as failed. None is a bar.

## 6. The estimate

- **Tuning (§3):** about 3.5 h.
- **Each single-stream arm's held-out part:** 144 calls at about 2 minutes a call: about 5 h. Two of them, 10 h.
- **Each two-stream arm:** about 3 h. Two of them, 6 h.
- **The panels:** 8 panels of 12 calls, about 3.5 h.
- **The switches and scoring:** about 1 h.
- **In all:** about 20–21 h for the counted run, or about 24 h with tuning.

## 7. What's already been run, uncounted

**1.3.7's first serve (2026-12-01, `var/engine_replay/2026-12-01-tensorfold-1.3.7-first-serve/`).** The switch to 1.3.7
and back passed every step:
- the served id and the 65,536-token window were verified;
- `/tokenize` answered;
- the clients moved and generated through an agent's adapter.

It loaded in 64 s on its first start (0.6.6: 15 s), with 76.6 GiB MemAvailable after the load (0.6.6: about 84).

**One invented prompt, twice per engine,** at temperature 0 with 400 tokens:

| engine | tok/s | rounds | drafts accepted |
|---|---|---|---|
| 1.3.7 | 67–69 | 62–64 | 37% |
| 0.6.6 | 88–89 | 47 | 50% |

- Each engine repeated itself exactly. The two engines' outputs differed.
- Time per round was about 93 ms on both.
- 1.3.7's prompt cache kept nothing on the repeat; 0.6.6 reused 71 of 72 tokens.

This is orientation, not a reading. No bar was set from it. It shaped §3's matrix and §5's predictions.

**The wire check (2026-12-01, 19:00 ET, `var/engine_replay/2026-12-01-tf137-comparison/wire-check/`).** Two tuning
envelopes went through the replay to 1.3.7, one at `medium` and one with thinking off. It passed without a change
to the harness:
- the thinking deltas and the usage chunk were read;
- the engine reported the effort it rendered as `medium`, and accepted thinking off;
- the drafting counts arrive on the stream's finish chunk, and the rows carry them;
- the seed was honoured, and the engine's request count matched the calls.

It ran beside a checkpoint download, so its timings are orientation: the prompt pass at about 1,450 tokens a second
(0.6.6 read a prompt of the same size at about 2,700 an hour before), and the prompt cache keeping a state for each
prompt, which is why every arm starts from a fresh engine (§4).

## 8. What has to land first

1. **#3390:** the switch refuses a recipe it can't read before anything stops.
2. **`engine_replay.py plan --excluding`:** the held-out envelopes an earlier plan didn't run, and a seeded top-up of a
   thin seam from that plan, each named in the plan file. In #3392.
3. **The per-call drafting reading:** each call's rounds, drafted and accepted tokens and decode time, from the
   engine's own account, read by `engine_arms compare` as each arm's accepted share and median tokens and
   milliseconds a round. Predictions 1 and 2 need it. In #3392 and its fix, #3396. 1.3.7
   sends the account under other names than 0.6.6's (`speculative`, `seconds`), and #3392 read 0.6.6's only, so the
   1.3.7 arm would have read as no drafting. Where a 1.3.7 stream carries it is §3's wire check.
4. **A cross-engine throughput reading:** `engine_arms streams` refuses two engines by design, so `compare` reads each
   arm's completion tokens over its span and their ratio. In #3392.
5. **`engine_arms compare` across engines:** it already reads two arms on different images and names each identity.
6. **A tuning reading:** `compare` reads a plan's held-out part only. `engine_arms.py tuning` gives the same paired
   reading over a tuning round's envelopes that both arms ran. In #3397.
7. **A drift reading as a command:** the qualification read each arm's panels by hand, with `engine_gates.drift`.
   `engine_arms.py drift` takes the two panel folders. In #3397.
