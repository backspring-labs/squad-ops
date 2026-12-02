# 2.10 Phase 0 — pre-registration of the model comparison: Flash Next on TensorFold 1.3.7 against the 27B (the plan's §0.1, Arm C; 0D)

**Status: written by the Spark lane under the owner's ruling of 2026-12-01** ("It can run when it's ready… you
can decided what runs when. The goal is to get 2.10 phase 0 complete and not be pausing for my approval… only ping me
for critical surprises").
- **Registered** when this file is merged and its sha256 is posted on #3310, before Flash Next's first counted call.
- **The owner's ruling on Flash Next, the same day:** "With the test of 1.3.7 dont drop flash next based on its
  performance on 0.6.6." So nothing read on 0.6.6, and no result of the 27B on 1.3.7, decides Flash Next. Its own
  counted run on 1.3.7 does.
- **Still the owner's:** a bar that lands in its tradeoff band (§5), a screening miss (§3), and the decision that
  ends Phase 0.

## 1. What it decides

Flash Next runs only on TensorFold 1.x. Arm C is Flash Next on 1.3.7:
`infra/tensorfold/recipes/candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`, the MLX 4-bit checkpoint with its MTP
head (SIP-0111 §9u), at production's context, streams and sampling.

**The question:** does Flash Next on 1.3.7 serve the squad at least as well as the 27B does, at 1 and 2 streams, and
is it enough faster to be worth a model change?

**The references** are the engine comparison's four arms, on the same 144 envelopes
(`2-10-phase-0-tf137-comparison-preregistration.md`):
- **A1 and A2:** the 27B on 0.6.6, production. Every bar here is read against these.
- **B1 and B2:** the 27B on 1.3.7. Each reading is also taken against these, so the model's effect is seen apart
  from the engine's.

**What it decides:**
- **Passing every bar, and preferred by the selection guide** (§5): Flash Next's recipe is eligible as path B, 1.x
  with Flash Next.
- **Passing every bar, but not preferred by the guide:** it's eligible, and SIP-0111's written guide prefers the
  27B. The owner's choice may depart from the guide, with the reason recorded.
- **A bar in its tradeoff band:** the owner rules on it, with what Flash Next buys beside what it costs.
- **Failing a bar:** Flash Next isn't eligible on this recipe. It's recorded and brought to the owner with the other
  paths' evidence.

**What it doesn't measure:** application quality beyond emission validity, 4 and 8 streams, the supervisor's
latency probe, the squad's delivery (0E), or the adapter and registry work a selected recipe needs (G2).

## 2. The fixed parts

| what | value |
|---|---|
| the envelopes and the plan | the engine comparison's: `2-10-phase-0-plan-3310-b.json`, sha256 `dd2bc37fd6dd6b1797094a655686c17e1bda17277b0af8ffa8455181f29e99ec`, 144 held-out envelopes and its 12-envelope panel. Flash Next reads them for the first time here, after its recipe is frozen on tuning envelopes |
| generations, settings, deadline | as the engine comparison's §2: one generation at seed 1001, each envelope's own messages, cap and reasoning, a 1,800 s deadline |
| the reasoning mapping | the recipe's `parity_effort: medium`. Flash Next's chat template names the same levels as the 27B's (`xhigh`, the default; `medium`; `low`), read from the checkpoint's `chat_template.jinja` on 2026-12-01. The first serve's replies reported the effort rendered as `medium`, and thinking off as off |
| the validators | each task type's own handler on the deploy, with every arm's answers scored on one framework revision |
| the deploy | the one the reference arms ran on. A rebuild between them and Arm C voids the reuse (§4) |
| exclusivity | the engine is the run's alone. The engine's own request count is read after each part, against the part's calls |

## 3. Screening and tuning, uncounted, then freezing

- **The tuning envelopes** are the 3310 split's round 1: 35 envelopes, never held-out. Plan writing has 17, build
  authoring 8, repair 7 and proposal writing 3. The engine comparison's tuning subset is 15 of them.
- **The reference:** 0.6.6, production's recipe, on all 35. Its 15 from the engine comparison's tuning stage stand;
  the other 20 are run before Flash Next's.
- **The screening replay** (SIP-0111 §9a item 5, "#1408's gate"): Flash Next's candidate recipe on all 35.
  - **The bar:** on the 17 plan-writing envelopes, a paired net validity loss against the reference of at most 1,
    and no more answers cut at the cap or lost to runaway thinking than the reference's.
  - **A miss** stops Arm C before its counted run. It goes to the owner with the readings: by §9a item 6 a failed
    gate parks a candidate, and parking Flash Next is the owner's call, not this run's.
- **The matrix:** the candidate recipe, then **at most two variants, each changing one setting from this closed
  list,** on the engine comparison's 15-envelope subset:
  - **the MTP head's draft depth** (`--mtp-drafts`);
  - **the prompt cache's size** (`--prompt-cache-gib`). The engine's startup plan gives it 3.9 GiB at this window,
    with two streams.

  By upstream's account neither changes a reply. A variant is run only when the candidate's reading points at it.
- **Not in the matrix:** anything that changes the replies (`--thinking-budget`), the context window and the stream
  count (production's), and the memory reserve (§5.6's). A thinking budget of 4,096 is one side reading on the 15,
  as in the engine comparison, and can't become the recipe.
- **The choice:** the variant with the lowest median paired wall-clock ratio against the reference, among those
  losing no validity on the 15. It's then frozen, and its sha256 goes on #3310 before its first counted call.
- **No stop on speed.** The owner's ruling keeps Flash Next's counted run whatever its tuning speed reads.
- **Its cost:** about 2.5 h. Flash Next takes about 3.5 minutes to load at each engine start.

## 4. The arms and the run

| arm | engine and recipe | streams |
|---|---|---|
| C1 | 1.3.7, Flash Next's recipe frozen in §3 | 1 |
| C2 | the same recipe, from a fresh start | 2 |

1. **Reusing the reference arms** (SIP-0111 §9a item 3). A1, A2, B1 and B2 are reused when nothing they depend on
   has changed: the deploy, the plan, the seed, the validators' revision. **Each reference's drift panel must pass
   again at reuse time:** its recipe is served again and the 12-envelope panel run at one stream, against that
   arm's own `panel-start`. A reference whose panel doesn't pass is run again beside Arm C.
2. **C1:** the switch (measure-only: the adapter serves no unfrozen id, and a counted arm goes through the replay),
   then `panel-start`, `held-out` and `panel-end`.
3. **C2:** the switch again, then `panel-start`, `held-out --streams 2` and `panel-end`, with both panels at one
   stream under the arm's own output directory.
4. **Scoring:** `engine_replay.py score` on Arm C with the reference arms, on one framework revision.
5. **Production after the run:** 0.6.6's parallel-2 recipe, by a switch, whatever the result.

**What stops it:**
- the memory watchdog (SIP-0111 §5.6), started by the run itself, since its host service isn't installed on the
  Spark (§9v);
- MemAvailable under 16 GiB at a one-minute sample, which stops the arm and fails its memory bar;
- three failed calls in a part;
- the hottest thermal zone at 100 °C or more on two samples running (the zones' only trip point is 104 °C).

## 5. The bars

**Arm C is held to Arm B's bars** (the 2.10 plan's 0D): the same readings, against production's arms A1 and A2,
at the same thresholds. Each is also read against B1 and B2 and recorded without a bar, so the model's effect is
seen on one engine.

| reading | pass | tradeoff | fail | why |
|---|---|---|---|---|
| **1 stream, speed:** C1 over A1, the median paired wall-clock ratio, cache-free pairs | ≤ 1.00 | 1.00–1.10 | > 1.10 | the engine comparison's bar |
| **1 stream, validity:** paired net loss, C1 against A1 | ≤ max(1, ⌊0.05·n⌋), overall and each seam | — | above | the engine comparison's bar. A model change is where validity would move |
| **1 stream, truncation and runaway thinking:** C1's counts against A1's | each no higher | — | either higher | the selection guide. Runaway thinking is a reply cut at its cap with every token spent on thinking (SIP-0111 §4) |
| **1 stream, first token:** the median TTFT ratio, C1 over A1, every pair | ≤ 1.10 | 1.10–1.25 | > 1.25 | the engine comparison's bar |
| **2 streams, throughput:** C2's aggregate tokens per second over its span, against A2's | ≥ 1.00 | 0.90–1.00 | < 0.90 | the engine comparison's bar |
| **2 streams, latency:** C2's p90 per-call wall-clock against the same call in A2 | ≤ 1.00 | 1.00–1.10 | > 1.10 | the engine comparison's bar |
| **2 streams, its own sharing:** C2 against C1, by Arm A's Q2 bars | throughput ≥ 1.25; first token ≤ 2.0; fairness 0.35–0.65; failures and truncation no more than C1's | — | any missed | the bars production's recipe passed |
| **2 streams, validity:** paired net loss, C2 against A2 | as at 1 stream | — | above | |
| **memory:** MemAvailable through C1 and C2, sampled each minute | ≥ 16 GiB throughout, and swap not climbing | — | otherwise | §5.6's floor. The first serve left 24.3 GiB at its lowest |
| **the drift panel**, each arm, start against end | all but one reply identical, median wall-clock change within 10% | — | otherwise | 2.3's rule |

**The selection guide** (SIP-0111 §9a item 6, fixed before either candidate's held-out run was read): the 27B is
preferred **unless** Flash Next's median paired wall-clock ratio is at least 0.15 lower, its pass rate is at least
the 27B's on every seam, and its truncation and runaway counts are no higher.
- **Against production (path C):** the 27B's ratio is 1.00, so Flash Next is preferred at C1 over A1 ≤ 0.85.
- **Against the 27B on 1.3.7 (path A):** Flash Next is preferred when its ratio is at least 0.15 under B1 over A1.
- **The guide is read and recorded.** The choice among the paths is the owner's.

**Replies are judged by the validators, never by identity:** this is another model.

**How the bars are read:** as the engine comparison's §5. Each at its point estimate with its interval, every bar
read whatever an earlier one showed, and no re-running a passed or failed arm.

**The mechanism predictions,** from the first serve (§7):
1. **Flash Next decodes faster after a long prompt:** its decode rate on envelopes with prompts over 8,000 tokens is
   at least 1.4 times the 27B's on 0.6.6.
2. **Its prompt pass is slower:** about 1,800 tokens a second against 0.6.6's 2,200 to 2,800, so its first-token
   ratio is above 1.25 and that bar fails.
3. **Its wall-clock ratio against A1 falls between 0.85 and 1.05:** the faster decode and the slower prompt pass
   about cancel. The guide then doesn't prefer it on speed.
4. **Its second stream gains less than the 27B's:** C2 over C1 between 1.25 and 1.5 in aggregate throughput, where
   the 27B read 1.63 in the qualification. C2 against A2 is then under 1.00.
5. **Memory holds:** MemAvailable stays above 20 GiB, with no swap.
6. **The mapped n-gram tables don't slow a long run:** the prompt pass in the last third of C1's held-out part is
   within 10% of its first third.
7. **Validity:** unknown, and the reading this comparison most exists for. No prediction.

A prediction that fails is recorded as failed. None is a bar.

## 6. The estimate

- **Screening and tuning (§3):** about 2.5 h.
- **The reference arms' reuse panels:** two engine starts and 24 calls, about 45 minutes.
- **C1's held-out part:** 144 calls, about 3.5 h. **C2's:** about 2.5 h.
- **The panels:** 4 panels of 12 calls, about 1.2 h.
- **The switches and scoring:** about 45 minutes.
- **In all:** about 11–12 h.

## 7. What's already been run, uncounted

**Flash Next's first serve** (2026-12-01, 20:03 ET, `var/engine_replay/2026-12-01-flash-next-first-serve/`), by a
measure-only switch:
- **Memory:** the engine's plan was "model 76.62 GiB; 2 streams at once, 2.26 GiB each at a 65536-token window, of
  8.4 GiB left after a 20.0 GiB reserve", with a 3.9 GiB prompt cache. MemAvailable was 28.3 GiB after the load and
  24.3 at its lowest.
- **One prompt of each kind, sent as the replay sends it,** against the 27B on 0.6.6 an hour earlier:

| call | Flash Next | the 27B on 0.6.6 |
|---|---|---|
| a 30-token prompt, 600 tokens, thinking `medium`: decode | 81–87 tok/s | 91 tok/s |
| an 11,502-token prompt, 300 tokens: first token, then decode | 6.3 s, 62 tok/s | 4.2 s, 35 tok/s |
| a 47,502-token prompt, 300 tokens: first token, then decode | 26.2 s, 56 tok/s | 21.3 s, 33 tok/s |
| two short calls at once: aggregate | 119 tok/s | 152 tok/s |

This is orientation, not a reading. No bar was set from it. It shaped §5's predictions.

## 8. What has to land first

1. **The engine comparison's counted run,** which is this run's reference: started 2026-12-01 at 21:50 ET.
2. **A reading of runaway thinking:** `engine_arms.py compare` reports truncations. The count of replies cut at the
   cap with every token spent on thinking is added beside it, for §5's bar. Not built yet.
3. **A run script for Arm C,** from the engine comparison's: the reuse panels, the measure-only switch, and the
   same stop conditions.
