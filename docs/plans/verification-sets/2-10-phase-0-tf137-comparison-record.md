# 2.10 Phase 0 — the engine comparison's counted run: record (TensorFold 1.3.7 against 0.6.6 on the 27B)

**What it found:** the 27B on TensorFold 1.3.7 isn't eligible on its frozen recipe. By the pre-registration's §1, a
failed bar ends path A (1.x with the 27B) on this recipe, and the decision goes to the owner with the other paths'
evidence.

- **It failed the first-token bar outright:** 1.84 times 0.6.6's, where the bar fails above 1.25. 138 of the 144
  pairs are above 1.25.
- **It's a little slower, not faster:** 1.037 times at one stream and 0.953 of the throughput at two. Both are in
  their tradeoff bands.
- **Three more bars failed as registered, each on a handful of answers** (§3): truncation, validity in one seam, and
  the two-stream tail.
- **Nothing measured read better than 0.6.6.** What 1.3.7 offers is that it's the only engine that serves Flash Next.
- **Flash Next isn't decided by this** (the owner, 2026-12-01). Its own counted run on 1.3.7 decides it, with these
  four arms as its reference.

**The references:**
- **Pre-registration:** `2-10-phase-0-tf137-comparison-preregistration.md`, registered on #3310 on 2026-12-01. Its
  tuning stage is in `2-10-phase-0-tf137-comparison-tuning-record.md`.
- **Records:** `var/engine_replay/2026-12-01-tf137-comparison/counted/` on the Spark: each arm's rows and raw
  streams, `run.log`, `host-samples.log`, the engine's log for each arm, `scores.jsonl` and `readings/`.

## 1. What ran

From 2026-12-01 21:50 ET to 2026-12-02 11:56 ET, with the Spark's engine exclusive to it (main at b334437c, the
deploy at 24a02100):

| arm | engine and recipe | streams | when (ET) | held-out part |
|---|---|---|---|---|
| A1 | 0.6.6, production's `qwen27b-nvfp4-parallel2.yaml` (sha256 `2fc31669…`) | 1 | 21:50–02:01 | 3 h 30 min |
| A2 | the same recipe, from a fresh start | 2 | 02:01–04:50 | 2 h 08 min |
| B1 | 1.3.7, `qwen27b-nvfp4-tf137-parallel2.yaml`, frozen (sha256 `cbb62fee…02ad`) | 1 | 04:50–09:01 | 3 h 34 min |
| B2 | the same recipe, from a fresh start | 2 | 09:01–11:55 | 2 h 17 min |

- **The plan:** `2-10-phase-0-plan-3310-b.json` (its sha256 field `dd2bc37f…99ec`): 144 held-out envelopes, and a
  12-envelope panel before and after each arm's held-out part, at one stream.
- **Every call ran:** 168 calls an arm, none failed, and no arm was resumed.
- **The quiet window held at every part:** the engine's own count of finished requests equalled the part's calls
  plus the switch's 2 (14, then 158, then 170 in each arm).
- **No stop condition was reached** (§5).
- **Scoring:** every answer on one framework revision (24a02100). The two-stream arms' one-stream panels were
  scored in their own calls, because they carry the one-stream arm's name (§6).
- **Production's recipe is serving again:** the switch back ended at 11:56 ET.

## 2. The four arms

| | A1 | A2 | B1 | B2 |
|---|---|---|---|---|
| first answers passed, of 144 | 118 | 118 | 120 | 120 |
| cut at the cap | 1 | 1 | 5 | 5 |
| of those, every token spent on thinking | 1 | 1 | 3 | 3 |
| completion tokens | 619,562 | 619,562 | 627,936 | 627,936 |
| wall-clock of the part | 12,604 s | 7,708 s | 12,842 s | 8,193 s |
| tokens a second over the part | 49.2 | 80.4 | 48.9 | 76.6 |
| median first token | 4.43 s | 5.98 s | 8.17 s | 8.54 s |
| median per-call wall-clock | 83.2 s | 104.0 s | 81.7 s | 106.4 s |
| 90th-percentile per-call wall-clock | 157.4 s | 187.9 s | 160.8 s | 197.7 s |

- **Each engine gave the same 144 replies at one stream and at two.** So an engine's validity, truncation and token
  counts are the same in both of its arms.
- **Across engines, 4 of the 144 replies are identical.** The two engines' kernels differ, so at one seed the
  replies differ as they would at another seed. Every paired ratio below carries that difference in reply length.

## 3. The bars

| bar (§5 of the pre-registration) | reading | verdict |
|---|---|---|
| **1 stream, speed:** B1 over A1, median paired wall-clock ratio, cache-free pairs; pass ≤ 1.00, fail > 1.10 | **1.037** (95% interval 0.987–1.091) on 134 pairs | **tradeoff** |
| **1 stream, truncation:** B1's rate no higher than A1's | 5 of 144 against 1 of 144 | **fail** |
| **1 stream, validity:** paired net loss ≤ max(1, ⌊0.05·n⌋), overall and each seam | overall −2 of 7 allowed (a gain). Plan writing −2 of 3, build authoring −2 of 1, repair 0 of 1, **proposal writing +2 of 1** | **fail,** in one seam |
| **1 stream, first token:** median ratio, every pair; pass ≤ 1.10, fail > 1.25 | **1.835** (1.829–1.840) | **fail** |
| **2 streams, throughput:** B2 against A2; pass ≥ 1.00, fail < 0.90 | 76.6 against 80.4 tokens a second: **0.953** | **tradeoff** |
| **2 streams, latency:** B2's p90 per-call wall-clock against the same call in A2; pass ≤ 1.00, fail > 1.10 | **1.50,** the 90th percentile of the per-call ratios | **fail** as registered |
| **2 streams, 1.3.7's own sharing:** B2 against B1 | throughput 1.567 (bar ≥ 1.25); first token 1.048 (≤ 2.0); the streams' token shares 0.52 and 0.48 (0.35–0.65); no failed call; truncation and validity the same | **pass** |
| **2 streams, validity:** B2 against A2 | the same replies as at one stream, so the same reading | **fail,** in one seam |
| **memory:** MemAvailable ≥ 16 GiB through B2 | 46.9 GiB at its lowest; swap flat at 7 MiB | **pass** |
| **the drift panel,** each arm | 12 of 12 replies identical in all four arms; median wall-clock change +0.1%, +0.1%, −0.6%, −0.6% | **pass,** all four |

**How firm each failed bar is:**
- **First token is firm.** The ratio is 1.81 to 1.85 at every prompt size, and it has a measured cause: 1.3.7's
  prompt pass runs at 1,469 tokens a second against 0.6.6's 2,732 (the median over uncached prompts of 4,000 tokens
  or more). At two streams the ratio is 1.43, still above the bar. In seconds: a median 8.2 s to the first token
  against 4.4 s, and 16.0 s against 8.8 s on the 23 prompts over 20,000 tokens.
- **Truncation rests on four answers.**
  - Four answers that stopped on 0.6.6 after 5,100 to 10,300 thinking tokens ran to the 12,288 cap on 1.3.7. None
    went the other way. The fifth was cut on both engines.
  - Three of those four hadn't passed on 0.6.6 either.
  - Total thinking tokens differ by 1.2%, so 1.3.7 doesn't think longer in general.
- **Proposal-writing validity rests on two answers.** That seam lost 3 and gained 1 of its 20, from 10 passed to 8.
  None of the three lost was cut at the cap. Across the whole plan 6 were lost and 8 gained.
- **Neither of those two can be told from seed-to-seed variation by this run.** No arm measured 0.6.6 against
  itself at a second seed, so there's no reading of how many answers flip from that alone. They're recorded as
  failed because the bars were registered that way.
- **The two-stream tail fails as registered, and that reading is mostly reply length.** The reader's p90 is taken
  over per-call ratios, and the two engines' replies differ in length. The same ratios' 10th percentile is 0.76.
  Two other readings of the tail, taken after the result and so not the bar:
  - the 90th percentile of the ratio per completion token is 1.34;
  - the arms' own 90th-percentile wall-clocks are 197.7 s against 187.9 s, a ratio of 1.052.

  Each is above 1.00, so the bar doesn't pass on any of them.

**The 12-envelope panel,** which isn't a bar: 0.6.6 passed 9 of 12 and 1.3.7 passed 7 of 12, the same at each
arm's start and end.

## 4. The mechanism predictions

| prediction (§5) | result |
|---|---|
| 1. A drafting round costs the same on both engines, within 5%, at one stream | **held:** 102.4 ms against 101.2 |
| 2. 1.3.7 keeps fewer drafted tokens a round | **failed:** 5.39 against 5.26, with 29.2% of drafted tokens accepted against 28.9%. Drafting isn't where the gap is |
| 3. 1.3.7's prompt cache reuses fewer prefix tokens, so its first-token ratio is worse on cache pairs | **failed, the other way:** on the 10 pairs with a cache hit the ratio is 0.71, against 1.84 on the rest. 1.3.7 had 6 hits of 4,096 to 12,288 tokens; 0.6.6 had 4 hits of 1,529 each |
| 4. 1.3.7 leaves about 7–8 GiB less MemAvailable after load, and B2 stays above 16 GiB | **the size failed, the floor held.** It was 6.5 GiB less just after load (74.4 GiB against 80.9). But its prompt cache is 27.3 GiB at this window, not 8, and it filled in the first hour: from then MemAvailable sat at 47 to 48 GiB against 0.6.6's 78 |
| 5. Validity doesn't move | **held overall** (120 passed against 118), with one seam outside its bar (§3) |
| 6. The prompt pass is the slower one, so the ratio is worse on long prompts with short replies, and the first-token ratio is above the wall-clock ratio | **held:** the 22 pairs with a prompt of 8,000 tokens or more and a reply of 2,000 or fewer read 1.39, the other 112 read 1.004; first token 1.84 against wall-clock 1.04 |

**So the cost of 1.3.7 on this checkpoint is its prompt pass, and nothing else.** Decoding is level (a median 52.3
tokens a second against 51.4), and a call's cost grows with its prompt. Upstream's CUDA guide says the native engine
runs this checkpoint's prompts at full precision only, and no flag on the tuning list changes it.

## 5. The host through the run

| | A1 | A2 | B1 | B2 |
|---|---|---|---|---|
| MemAvailable, lowest | 75.2 GiB | 74.0 GiB | 47.2 GiB | 46.9 GiB |
| swap used | 7 MiB | 7 MiB | 7 MiB | 7 MiB |
| hottest thermal zone, highest | 86.1 °C | 85.9 °C | 92.7 °C | 94.0 °C |
| GPU, highest | 77 °C | 77 °C | 80 °C | 83 °C |
| GPU power, mean of the samples | 39 W | 43 W | 54 W | 66 W |

- **The thermal stop is 100 °C on two samples running.** No sample reached 95 °C.
- **1.3.7's arms ran 7 to 8 °C hotter and drew more power.** They also ran in the morning and 0.6.6's ran overnight,
  so the room's part in that isn't separated. It matters for Flash Next's run, which loads a larger model on the
  same engine: its samples are read for the same thing.
- **The memory watchdog** was started by the run and wrote nothing: it had nothing to act on.

## 6. Differences from the run as registered

- **It took 14 h 06 min,** not the 20–21 h estimated: a call took about 88 seconds at one stream, not 2 minutes.
- **The two-stream arms' panels are scored apart.** They run at one stream, so they carry the one-stream arm's name,
  and `engine_replay.py score` refuses two folders whose answers share a key. They were scored in their own calls,
  on the same framework revision. The drift reading needs no scores: it compares replies and times.
- **Main moved during the run,** from b334437c to c9e9ef08, by merges that changed the readers and documents. The
  replay tool the arms ran was the same file at the start and the end (sha256 `b393c7f4…`), and the deploy wasn't
  rebuilt.
- **The first-token and tail figures in §3 beyond the reader's own** (the interval, the split by prompt size, the
  two other tail readings) come from one script over the arms' rows, kept with the records as
  `readings/side-readings.json`.

## 7. What this leaves for the decision

- **Path A, 1.x with the 27B:** not eligible on this recipe, by §1 of the pre-registration. It costs a first token
  1.84 times slower and about 4% in speed, and it buys nothing on this checkpoint.
- **Path B, 1.x with Flash Next:** open. Arm C reads it against A1 and A2 (the bars) and B1 and B2 (recorded), per
  `2-10-phase-0-flash-next-comparison-preregistration.md`. Its screening started at 12:19 ET on 2026-12-02.
- **Path C, keeping 0.6.6 with the 27B:** a complete ending of Phase 0 if the owner chooses it.
- **The decision is the owner's** (the 2.10 plan's §0.6), and it's brought once Arm C has been read.
