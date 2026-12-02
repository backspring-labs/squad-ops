# 2.10 Phase 0: the parallel-2 recipe's qualification, the record

**The verdict: qualified.** Production's parallel-2 recipe
(`infra/tensorfold/recipes/candidates/qwen27b-nvfp4-parallel2.yaml`) passes every bar of
`2-10-phase-0-parallel2-qualification-preregistration.md`, at one stream and at two. By the
pre-registration's §1:
- it's frozen and qualified;
- the bootstrap pins it (#3353);
- it's Arm A's reference for the rest of Phase 0.

The single-stream recipe (`qwen27b-nvfp4.yaml`) stays frozen as the control.

**One deviation, in the drift reading.** It's set out under "The drift panel" below, with how it was
read. Nothing else departed from the pre-registration.

## The run

| | |
|---|---|
| the plan | `2-10-phase-0-plan-3310.json`, sha256 `af892b5c25fb96c329a958d885d08314974691db7d9291cd58ae60f1f4a8d057`: 144 held-out envelopes (plan writing 68, build authoring 32, repair 24, proposal writing 20) and a 12-call panel |
| the engine | TensorFold 0.6.6, `squadops-tensorfold:0.6.6-cb2ebf05` (`sha256:b62567b8…`); each arm's manifest names its recipe from the container's command line (#3340) |
| R1 | `qwen27b-nvfp4.yaml`, one stream: panel-start 11:41–11:57, held-out 11:57–15:16, panel-end 15:16–15:32 ET, 2026-11-30 |
| C1 | `candidates/qwen27b-nvfp4-parallel2.yaml`, one stream: the switch at 15:32 ET; panel-start 15:33–15:50, held-out 15:50–19:13, panel-end 19:13–19:30 |
| C2 | the same engine process, no restart, two streams: held-out 19:30–21:34; panel-end; the readings written 21:59 ET |
| the records | `var/engine_replay/2026-11-30-parallel2-qualification/` on the Spark: each arm's summaries and manifests, `scores.jsonl` (492 scored answers), `q1-c1-vs-r1.json`, `q2-c2-vs-c1.json`, `q2-c2-vs-r1.json`, `q2-streams.json`, `c2-memavailable-kib.log` and `run.log` |

**Two disclosures from the run log:**
- **11:37:** the first switch was refused because an escalated Campaign held the box. The failure path
  then restored Ollama (fixed by #3380). The owner had the Campaign aborted, and the run started again
  at 11:40.
- **About 11:41–11:43:** a local unit regression ran on the Spark during R1's panel-start, and was
  stopped. R1's drift reading below shows no effect.

## The bars

**Q1: C1 against R1, at one stream.**

| bar | reading | bar | |
|---|---|---|---|
| median wall-clock ratio | **1.007** (interval 1.006–1.009); p90 1.057 | ≤ 1.10 | pass |
| paired net loss, overall | **0** of an allowed 7; pass rate 82.6% in both arms | ≤ max(1, ⌊0.05n⌋) | pass |
| paired net loss, by seam | plan writing 0/3, build authoring 0/1, repair 0/1, proposal writing 0/1 | the same, per seam | pass |
| truncation | 2 in each arm; difference 0 | no worse | pass |

**Q2: C2 against C1, at two streams.**

| bar | reading | bar | |
|---|---|---|---|
| aggregate throughput | **83.5 tok/s against 51.2, 1.63×** | ≥ 1.25 | pass |
| per-call latency | median **1.21**, p90 **1.27** | median ≤ 1.75; p90 ≤ 2.25 | pass |
| time to first token, median | **1.33** | ≤ 2.0 | pass |
| validity | net loss **0** overall and in every seam; pass rate identical | as Q1 | pass |
| fairness | each stream's share of completion tokens **0.49 / 0.51** | 0.35–0.65 | pass |
| failures | **0** failed or not run, as in C1 | no more than C1 | pass |
| truncation | 2, as in C1 | no worse | pass |
| memory | MemAvailable at least **76.6 GiB** across 136 one-minute samples | ≥ 16 GiB throughout | pass |
| **C2 against R1,** p90 | **1.31** | ≤ 2.5 | pass |

## The drift panel

| arm | start against end | reading |
|---|---|---|
| R1 | 12 of 12 replies identical; median wall change −0.2% | pass |
| C1 | 12 of 12 identical; 0.0% | pass |
| C2, as run | 12 of 12 identical; **+19.9%** | not a drift reading (below) |
| C2, the one-stream panel | 12 of 12 identical with C1's panel-start and panel-end; **+0.01%** and **+0.03%** | pass |

**The deviation.** The run script passed `--streams 2` to C2's `panel-end` as well as its held-out
part. The pre-registration's drift panel reads "repeatability within an arm" (§5). C2 has no
panel-start of its own, so its start is C1's panel-end, which ran at one stream. So the panel as run
compared one stream with two:
- **What it measured:** its +19.9% is the second stream's per-call cost, the same as C2's held-out
  median ratio of 1.205. It isn't a change in the engine.
- **The replies:** all 12 were identical, so the engine's answers didn't drift.

**How it was read.** The drift question was asked properly on 2026-12-01 at 08:02–08:19 ET. The same
12 calls ran at one stream on the **same engine process**:
- **The engine was untouched:** started 2026-11-30 20:32:46Z with 0 restarts, and no runs in flight.
- **Where the records are:** `c2-drift-1stream/`, beside the arm's own records, which weren't
  overwritten.
- **The result:** against C1's start and end panels, every reply is identical and the median wall
  change is within 0.03%. So the engine didn't drift across C1 and C2.

The arm wasn't re-run, because there was no drift to re-run for (§5: "an arm is re-run only for a drift
or a stop").

**This is the Spark lane's reading of its own deviation, recorded for the owner and the MacBook lane.**
A reader who holds that the panel as run is the reading would have C2 re-run under §5. All of the
records to decide that are kept.

**A gap in the timing.** The readings were written at 21:59 ET on 2026-11-30, and the recheck ran
about 10 hours later. No waiter was armed on the detached run, so nothing read its end until the
morning. The engine process stayed the same throughout, which the container's start time and restart
count show.

## What follows

1. **#3353:** the parallel-2 recipe is frozen in place and the Spark's bootstrap pins it (SIP-0111
   §9s). It stays under `candidates/`, because every deploy record since 2026-10 names that path.
   #3353's remaining part is the live rollback demonstration: a switch to a candidate, made to fail,
   restoring this recipe.
2. **Phase 0 continues on this reference:**
   - 0B, TensorFold 1.3.7 against 0.6.6 on the 27B;
   - 0C's 4- and 8-stream runs;
   - Flash Next against the 27B.

   Each gets its own pre-registration.
3. **For the next run script:** a drift panel runs at its arm's reference conditions, one stream,
   whatever the arm's held-out part uses.
