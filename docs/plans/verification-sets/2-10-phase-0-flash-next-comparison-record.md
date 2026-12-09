# 2.10 Phase 0 — the model comparison's counted run: record (Flash Next on TensorFold 1.3.7 against the 27B)

**What it found:** Flash Next on TensorFold 1.3.7 isn't eligible on its frozen recipe. By the pre-registration's §1, a
failed bar ends path B (1.x with Flash Next) on this recipe, and the decision goes to the owner with the other paths'
evidence.

- **It ran out of tokens thinking.** 13 of its 144 answers were cut at the cap, against 1 for the 27B on 0.6.6, and
  11 of the 13 had spent every token on thinking. The cuts are spread over all four seams.
- **It passed fewer first answers:** 110 of 144 against 118. The net loss is 8 where 7 are allowed, and three of the
  four seams are outside their own allowance. Nine of the 14 answers it lost were ones cut at the cap.
- **It isn't faster on the squad's work.** It decodes 32% faster and thinks 40% longer, so the median call takes the
  same time: a ratio of 1.003 at one stream. At two streams the same 144 envelopes took 25% longer.
- **Its first token is 1.36 times slower** than 0.6.6's, where the bar fails above 1.25. It's faster than the 27B on
  the same engine (0.74 of its time).
- **The selection guide prefers the 27B** on each of its three conditions (§4).
- **The 27B on 0.6.6, production, is the only arm of the six with no failed bar.**

**The references:**
- **Pre-registration:** `2-10-phase-0-flash-next-comparison-preregistration.md`, registered on #3310 on 2026-12-01.
  Its screening and tuning stage is in `2-10-phase-0-flash-next-comparison-tuning-record.md`, and the frozen recipe's
  sha256 was posted on #3310 before the first counted call.
- **The reference arms:** `2-10-phase-0-tf137-comparison-record.md` (A1 and A2, the 27B on 0.6.6; B1 and B2, the 27B
  on 1.3.7).
- **Records:** `var/engine_replay/2026-12-02-flash-next-comparison/counted/` on the Spark: each arm's rows and raw
  streams, `run.log`, `host-samples.log`, the engine's log for each arm, `scores.jsonl` and `readings/`.

## 1. What ran

From 15:20 to 23:41 ET on 2026-12-02, with the Spark's engine exclusive to it (main at e1115614, the deploy at
24a02100):

| arm | engine and recipe | streams | when (ET) | held-out part |
|---|---|---|---|---|
| A1's reuse panel | 0.6.6, production's `qwen27b-nvfp4-parallel2.yaml` (sha256 `2fc31669…`) | 1 | 15:20–15:41 | — |
| B1's reuse panel | 1.3.7, `qwen27b-nvfp4-tf137-parallel2.yaml` (sha256 `cbb62fee…02ad`) | 1 | 15:41–16:00 | — |
| C1 | 1.3.7, `flash-next-mlx4mtp-tf137-parallel2.yaml`, frozen (sha256 `15d95a26…0aee`) | 1 | 16:00–20:13 | 3 h 25 min |
| C2 | the same recipe, from a fresh start | 2 | 20:13–23:41 | 2 h 41 min |

- **The reference arms were reused** (the pre-registration's §4 item 1). Each reference's recipe was served again
  and the 12-envelope panel run at one stream against that arm's own `panel-start` of 2026-12-01:
  - **0.6.6:** 12 of 12 replies identical, median wall-clock change +0.8%;
  - **the 27B on 1.3.7:** 12 of 12 identical, +0.9%.

  The deploy, the plan, the seed and the validators' revision were the reference run's. So no reference arm was run
  again.
- **The plan:** `2-10-phase-0-plan-3310-b.json` (its sha256 field `dd2bc37f…99ec`): 144 held-out envelopes, and a
  12-envelope panel before and after each arm's held-out part, at one stream.
- **Every call ran:** 168 calls an arm, none failed, and no arm was resumed.
- **The quiet window held at every part:** the engine's own count of finished requests equalled the part's calls
  plus the switch's (13, then 157, then 169 in each of Flash Next's arms, whose measure-only switch sends 1; 14 in
  each reuse panel).
- **No stop condition was reached** (§6).
- **Scoring:** every answer on one framework revision (24a02100c), the reference arms' own (§7).
- **Production's recipe is serving again:** the switch back ended at 23:41 ET.

## 2. The arms

| | A1 | A2 | B1 | B2 | C1 | C2 |
|---|---|---|---|---|---|---|
| model and engine | the 27B, 0.6.6 | | the 27B, 1.3.7 | | Flash Next, 1.3.7 | |
| streams | 1 | 2 | 1 | 2 | 1 | 2 |
| first answers passed, of 144 | 118 | 118 | 120 | 120 | 110 | 110 |
| cut at the cap | 1 | 1 | 5 | 5 | 13 | 13 |
| of those, every token spent on thinking | 1 | 1 | 3 | 3 | 11 | 11 |
| completion tokens | 619,562 | 619,562 | 627,936 | 627,936 | 790,010 | 790,010 |
| of those, thinking | 417,480 | 417,480 | 422,497 | 422,497 | 585,852 | 585,852 |
| wall-clock of the part | 12,604 s | 7,708 s | 12,842 s | 8,193 s | 12,286 s | 9,643 s |
| tokens a second over the part | 49.2 | 80.4 | 48.9 | 76.6 | 64.3 | 81.9 |
| median first token | 4.43 s | 5.98 s | 8.17 s | 8.54 s | 6.50 s | 6.85 s |
| median per-call wall-clock | 83.2 s | 104.0 s | 81.7 s | 106.4 s | 74.7 s | 113.6 s |
| 90th-percentile per-call wall-clock | 157.4 s | 187.9 s | 160.8 s | 197.7 s | 182.2 s | 289.9 s |

- **Flash Next gave the same 144 replies at one stream and at two,** as each engine did with the 27B. So its
  validity, truncation and token counts are the same in both of its arms.
- **Its visible output is the 27B's size, and its thinking isn't.** Outside thinking it wrote 204,158 tokens against
  the 27B's 202,082 on 0.6.6. Its thinking is 1.40 times the 27B's in total, and 1.24 times at the median of the
  127 envelopes where both thought. It thought past 8,000 tokens on 24 envelopes, where the 27B did on 5.
- **How it decodes:** a median 68.0 tokens a second against 51.4 on 0.6.6 (1.32 times). Its drafting keeps 61.8% of
  drafted tokens, 3.24 tokens a round in 46.4 ms; the 27B's keeps 28.9%, 5.33 tokens a round in 102.3 ms.
- **Its prompt pass** runs at a median 1,950 tokens a second on uncached prompts of 4,000 tokens or more: 0.6.6
  reads 2,732 and the 27B on 1.3.7 reads 1,469.
- **Its prompt cache hit on 42 of the 144 calls** (50,425 tokens reused), against 4 on 0.6.6 and 6 for the 27B on
  1.3.7. So 98 pairs are cache-free against A1, where the engine comparison had 134.

## 3. The bars

Every bar is read against production's arms, A1 and A2, as registered.

| bar (§5 of the pre-registration) | reading | verdict |
|---|---|---|
| **1 stream, speed:** C1 over A1, median paired wall-clock ratio, cache-free pairs; pass ≤ 1.00, fail > 1.10 | **1.003** (95% interval 0.920–1.094) on 98 pairs | **tradeoff,** by 0.003 |
| **1 stream, validity:** paired net loss ≤ max(1, ⌊0.05·n⌋), overall and each seam | **overall 8 of 7 allowed.** Plan writing 4 of 3, repair 3 of 1, proposal writing 2 of 1, build authoring −1 of 1 (a gain) | **fail,** overall and in three seams |
| **1 stream, truncation and runaway thinking:** C1's counts no higher than A1's | cut at the cap: **13 against 1.** Runaway thinking: **11 against 1** | **fail,** both |
| **1 stream, first token:** median ratio, every pair; pass ≤ 1.10, fail > 1.25 | **1.357** (1.345–1.375) | **fail** |
| **2 streams, throughput:** C2's tokens a second over its span against A2's; pass ≥ 1.00, fail < 0.90 | 81.9 against 80.4: **1.019** | **pass** as registered (see below) |
| **2 streams, latency:** C2's p90 per-call wall-clock against the same call in A2; pass ≤ 1.00, fail > 1.10 | **2.13,** the 90th percentile of the per-call ratios | **fail** |
| **2 streams, its own sharing:** C2 against C1 | throughput 1.274 (bar ≥ 1.25); first token 1.041 (≤ 2.0); the streams' token shares 0.50 and 0.50 (0.35–0.65); no failed call; truncation and validity the same | **pass** |
| **2 streams, validity:** C2 against A2 | the same replies as at one stream, so the same reading | **fail** |
| **memory:** MemAvailable ≥ 16 GiB throughout, and swap not climbing | 22.7 GiB at C1's lowest and 20.2 GiB at C2's. Swap climbed 0.23 GiB through C1's first two and a half hours, then stopped | **the floor held; fail as registered,** on the swap half |
| **the drift panel,** each arm | 12 of 12 replies identical in both arms; median wall-clock change −0.9% and +0.4% | **pass,** both |

**How firm each reading is:**
- **Truncation is firm.**
  - Twelve answers that stopped on 0.6.6 ran to the cap on Flash Next, and none went the other way. The thirteenth
    was cut on both.
  - Every cut was at the 12,288-token cap those task types carry in production: repair 4 of 24, plan writing 3 of
    68, build authoring 3 of 32, proposal writing 3 of 20.
  - The difference in truncation rate is 8.3 points, with an interval of 4.2 to 13.2: it doesn't reach zero.
  - It has a measured cause, the longer thinking in §2.
- **Validity follows truncation.**
  - Against 0.6.6 Flash Next lost 14 answers and gained 6. Nine of the 14 lost were cut at the cap.
  - The other five lost are three in plan writing, one in repair and one in build authoring.
  - The overall miss is by one answer, and the interval on the pass-rate difference (−11.8 to +0.7 points) reaches
    zero. So the overall reading alone couldn't be told from seed-to-seed variation. What makes it more than that
    is that nine of the losses are the cut answers.
  - Against the 27B on the same engine (B1), recorded without a bar: 11 lost and 1 gained, a net loss of 10.
- **First token is firm.** 129 of the 144 pairs are above 1.25. In seconds: a median 6.5 s against 4.4 s, and 11.5 s
  against 8.8 s on the 23 prompts over 20,000 tokens.
- **Speed is level, not a tradeoff worth weighing.** The ratio's interval spans the pass line. Per completion token
  Flash Next takes 0.79 of the 27B's time, and its replies are 1.19 times as long at the median, thinking included.
  By seam: plan writing 0.885, build authoring 1.000, proposal writing 1.22, repair 1.34.
- **The two-stream throughput bar passes on tokens, and the work took longer.** Flash Next produced 81.9 tokens a
  second against 80.4, but it wrote 27.5% more tokens for the same 144 envelopes. Its two-stream part took 9,643 s
  against 0.6.6's 7,708 s, 1.25 times as long. The bar was registered on tokens a second, so it's recorded as
  passed, and this is what it doesn't show.
- **The two-stream tail fails on every reading of it.** Besides the reader's 2.13: the 90th percentile of the ratio
  per completion token is 1.22, and the arms' own 90th-percentile wall-clocks are 289.9 s against 187.9 s, a ratio
  of 1.54. The median per-call ratio is 1.13.
- **The swap half of the memory bar fails on a small rise that stopped.** Swap was 1.15 GiB when Flash Next loaded
  at 16:00, 1.28 at 16:30, 1.36 at 18:00 and 1.39 at 18:30. From there it was flat through the rest of C1, and
  through C2 it fell slightly, from 1.38 to 1.37. The 27B's arms on either engine left swap flat throughout.

**The same readings against the 27B on 1.3.7** (B1 and B2), recorded without a bar, so the model's effect is seen on
one engine:

| reading | Flash Next against the 27B, both on 1.3.7 |
|---|---|
| 1 stream, median paired wall-clock ratio, 98 cache-free pairs | 0.956 (0.887–1.063) |
| 1 stream, first token | 0.741 |
| 1 stream, cut at the cap; runaway thinking | 13 against 5; 11 against 3 |
| 1 stream, first answers passed | 110 against 120 |
| 2 streams, tokens a second | 81.9 against 76.6: 1.069 |
| 2 streams, 90th percentile of the per-call ratios | 1.81 |

**The 12-envelope panel,** which isn't a bar: Flash Next passed 6 of 12, the same at each arm's start and end.
0.6.6 passed 9 and the 27B on 1.3.7 passed 7.

## 4. The selection guide

SIP-0111 §9a item 6: the 27B is preferred unless Flash Next's median paired wall-clock ratio is at least 0.15
lower, its pass rate is at least the 27B's on every seam, and its truncation and runaway counts are no higher.

| condition | against production (the 27B on 0.6.6) | against the 27B on 1.3.7 |
|---|---|---|
| a ratio at least 0.15 lower | 1.003, where 0.85 or under is needed | 1.003 against B1's 1.037: 0.034 lower |
| a pass rate at least the 27B's on every seam | lower in three of four: plan writing 58 against 62, repair 19 against 22, proposal writing 8 against 10; build authoring 25 against 24 | lower in three and level in one: 58 against 64, 19 against 22, 25 against 26; proposal writing 8 against 8 |
| truncation and runaway no higher | 13 and 11 against 1 and 1 | 13 and 11 against 5 and 3 |

**The guide prefers the 27B against both.** No condition is met against either.

## 5. The mechanism predictions

| prediction (§5 of the pre-registration) | result |
|---|---|
| 1. Its decode rate on prompts over 8,000 tokens is at least 1.4 times the 27B's on 0.6.6 | **failed, short:** 67.9 against 51.1 tokens a second on 101 envelopes, 1.33 times |
| 2. Its prompt pass is about 1,800 tokens a second, so its first-token ratio is above 1.25 and that bar fails | **held:** 1,950 tokens a second, a ratio of 1.357 |
| 3. Its wall-clock ratio against A1 falls between 0.85 and 1.05, so the guide doesn't prefer it on speed | **held:** 1.003. The reason differs from the one predicted: its prompt pass costs it on long prompts with short replies (1.33 on 18 pairs, 0.94 on the other 80), and its longer thinking costs the rest |
| 4. C2 over C1 is between 1.25 and 1.5, and C2 against A2 is then under 1.00 | **the first half held** (1.274, where the 27B reads 1.63 on 0.6.6 and 1.57 on 1.3.7). **The second failed:** 1.019 in tokens a second, because it writes more tokens |
| 5. MemAvailable stays above 20 GiB, with no swap | **the first half held, by 0.2 GiB** (20.19 GiB at its lowest, in C2). **The second failed:** swap rose 0.23 GiB |
| 6. The prompt pass in the last third of C1's held-out part is within 10% of its first third | **held:** 1,966, 1,950 and 1,932 tokens a second by thirds, 1.7% lower at the end. Decode was 68.0, 67.3 and 68.9 |
| 7. Validity: no prediction | 110 of 144 against 118 (§3) |

**So what Flash Next costs on this recipe is its thinking.** It decodes a third faster and its prompt pass is faster
than the 27B's on the same engine. It spends that, and more on some envelopes, thinking: where the 27B finishes
inside the cap, Flash Next more often doesn't. The screening saw one such answer in 35 tuning envelopes and the
held-out set saw 11 in 144.

## 6. The host through the run

| | C1 | C2 | A1's reuse panel | B1's reuse panel |
|---|---|---|---|---|
| MemAvailable, lowest | 22.7 GiB | 20.2 GiB | 77.7 GiB | 66.7 GiB |
| swap used, first to last sample | 1.15 to 1.38 GiB | 1.38 to 1.37 GiB | 1.15 GiB | 1.15 GiB |
| hottest thermal zone, highest | 86.7 °C | 86.9 °C | 79.8 °C | 84.0 °C |
| GPU, highest | 79 °C | 78 °C | 63 °C | 74 °C |
| GPU power, mean of the samples | 42 W | 43 W | 33 W | 48 W |

- **The thermal stop is 100 °C on two samples running.** No sample reached 87 °C.
- **Flash Next ran no hotter than 0.6.6 did** (86 °C, 39 to 43 W in the engine comparison). The 27B on 1.3.7 had
  read 92.7 to 94.0 °C and 54 to 66 W. So that heat belongs to the 27B's checkpoint on 1.3.7, not to the engine.
- **The memory floor's stop wasn't reached.** C2's lowest sample left 4.2 GiB above it.
- **Swap stood at 1.15 GiB before the run,** left by the tuning stage (the tuning record's §3). The memory bar reads
  the change from there.
- **The memory watchdog** was started by the run and wrote nothing: it had nothing to act on.

## 7. Differences from the run as registered

- **It took 8 h 21 min** from the first reuse panel to the switch back. The pre-registration estimated 11–12 h with
  the screening and tuning stage, which ran from 12:19 to 14:55 ET the same day.
- **The reference arms weren't run again, and their scores are their own run's.** The reuse panels passed (§1), and
  Arm C was scored on the framework revision the references were scored on (24a02100c). The four reference arms
  were then scored again after the run and compared with their own scores (`readings/reference-rescore.jsonl`):
  all 624 verdicts are the same.
- **The two-stream arm's panels are scored apart,** as in the engine comparison: they run at one stream, so they
  carry the one-stream arm's name.
- **The tools the run used didn't change during it.** The main checkout stayed at e1115614 until the run ended; the
  replay tool's sha256 was `b393c7f4…` at the start. Main's one merge during the run (#3407, the engine switch's
  restart-loop fix) was pulled after the switch back.
- **The host sampler's arm label lags during a switch:** it names the previous arm while the next one loads. §6's
  figures are read by each arm's times from `run.log`.
- **The figures in §2 to §5 beyond the readers' own** (the first-token interval, thinking and drafting, the
  predictions, the readings by thirds) come from one script over the arms' rows, kept with the records as
  `readings/side-readings.json` and `readings/side-readings.txt`.

## 8. What this leaves for the decision

| path | where it stands |
|---|---|
| **A, TensorFold 1.x with the 27B** | **not eligible** on its frozen recipe (the engine comparison's record). First token 1.84 times slower, about 4% slower overall, and nothing measured read better |
| **B, TensorFold 1.x with Flash Next** | **not eligible** on its frozen recipe (this record). 13 answers cut at the cap against 1, a net 8 first answers lost, first token 1.36 times slower, and no gain in wall-clock |
| **C, keeping 0.6.6 with the 27B** | the only path with no failed bar, and a complete ending of Phase 0 if the owner chooses it |

- **What this run doesn't say about Flash Next.** It was read on one recipe, at production's caps and the `medium`
  reasoning mapping. A recipe that bounds its thinking is a different recipe and would need its own registration.
  The one side reading taken, a 4,096-token thinking budget on 15 tuning envelopes, passed 9 where the candidate
  passed 11 (the tuning record's §5).
- **What 1.3.7 itself showed.** Its prompt pass on the 27B's checkpoint is about half of 0.6.6's speed, and that is
  the whole of path A's cost. Flash Next's checkpoint doesn't have that cost on the same engine.
- **The decision is the owner's** (the 2.10 plan's §0.6). Both comparisons are now read, so it's brought with this
  record.
