# 2.10 Phase 0: the gap assessment

**Deliverable 1 of the 2.10 plan's §0.7**, written 2026-11-30 by the Spark lane. It's read against main at `7ffb3068`.

It says, for each thing Phase 0's work packages need (the plan's §0.1 to §0.3), what the repository already holds and what's missing, so nothing built is rebuilt. Each claim cites the code it rests on. A row marked *unverified* rests on nothing found.

**How it was read:** a read-only survey of the repository, then each of the five largest gaps checked by hand against the code it cites.

## What blocks the first measurement

Phase 0's first measurement qualifies production's `--parallel 2` recipe at the 1- and 2-stream bars, before it's the reference for shared inference (the plan's §0.1, Arm A). Five gaps stand in its way. Each is now an issue on the Spark lane.

| # | The gap | Issue |
|---|---|---|
| 1 | **Replay can't run concurrent streams, and the gates compare TensorFold only with Ollama.** `scripts/dev/engine_replay.py` replays one envelope at a time (`:577-649`). `scripts/dev/engine_gates.py` reads one fixed question: TensorFold over Ollama at a 0.75 wall-clock ratio. There's no reading of one recipe against another. | #3352 |
| 2 | **An arm's identity isn't recorded.** Both of Arm A's recipes share a served id and an image. The deploy record names images only (`scripts/dev/ops/deploy_facts.py:61-72`), `RECIPES` is keyed by served id, and the switch checks the container's flags as a subset of the recipe's. The verification-set driver doesn't read the engine at all. | #3340 (D8), with the specifics added |
| 3 | **The adapter's release check breaks on a shared engine.** After an abandoned request, the next call waits until the in-flight count is back at its value before that request (`adapters/llm/tensorfold.py:405-427`, `:461`, `:496`). Another client's requests count too, so the call can fail as "state unknown" for nothing. | #3351 (a live defect, not only Phase 0's) |
| 4 | **The tracked configuration doesn't describe production, and a rollback doesn't restore Arm A.** The bootstrap pins the single-stream recipe and refuses a candidate (`config/profiles/bootstrap/local-spark.yaml:135`; `src/squadops/bootstrap/setup/profile.py:243-244`). Production runs parallel-2, switched in by hand. A failed switch restores Ollama (`engine_switch.py:782-789`). | #3353 |
| 5 | **Isolation and the instruments.** Observations still flow into project memory (`src/squadops/memory/declarations.py:9`). Nothing resets the engine's prefix or drafting caches. Production telemetry has no per-call TTFT or queue time, and no critical path. | #3354, #3356 |

A sixth, outside the first measurement's path: **no disk floor** is checked before a checkpoint is pulled or an image built (#3355). Flash Next's two checkpoints need about 215 GB.

## What exists, and what's missing

### Runtime and infrastructure (package 0A)

| Capability | Status | Where | What's missing |
|---|---|---|---|
| Engine switching with the exclusivity guard (S, SIP-0111 §5.6) | exists | `scripts/dev/ops/engine_switch.py:94-118` (host lock), `:169` (GPU process check), `:195` (box work), `:701-712` (what's resident is stopped first) | — |
| A rollback to Arm A shown | partial | a failed switch restores Ollama (`engine_switch.py:665-698`, `:782-789`) | The switch doesn't name the previous TensorFold recipe to restore (#3353) |
| A pinned native image beside the qualified one | partial | the image tag is the recipe's (`engine_switch.py:353`). `infra/tensorfold/Dockerfile:6-11` installs TensorFold from a commit on NVIDIA's PyTorch image, and `scripts/dev/ops/tensorfold_install.py:79-94` builds only that | **No native CUDA build for 1.3.7.** The container name, cache mount and serve command line are 0.6.6's (`engine_switch.py:68`, `:73`, `:310-368`). Whether 1.3.7's command line and `/tokenize` match is *unverified* |
| Recipe selection, pinning and recording | partial | the recipes (`infra/tensorfold/recipes/`); the bootstrap's pin (`local-spark.yaml:135`) | The pin and production disagree (#3353), and a recipe isn't recorded (#3340) |
| Memory floors and the watchdog | exists | `engine_switch.py:89-91`, `:456-459`, `:477-481`; `scripts/dev/ops/memory_watchdog.py`; `infra/systemd/squadops-memory-watchdog.service` | The floors are read once, at load. Long-context memory under two streams has never been recorded |
| Disk floors | missing | — | #3355 |
| Start-up, shutdown and recovery | exists | `engine_switch.py:434-461`, `:318-323` | Exercised only on 0.6.6 |

### Provider integration (package 0B)

| Capability | Status | Where | What's missing |
|---|---|---|---|
| The adapter and its `RECIPES` registry | partial | `adapters/llm/tensorfold.py:88-97`, held to the recipe files by `tests/unit/llm/test_tensorfold_adapter.py:332-337` | It's keyed by served id, so Arm A's two recipes are one entry, and Flash Next has none |
| Registry and family definitions | partial | `src/squadops/llm/model_registry.py:146-151` (the 27B, family `qwen3.8`) | No Flash Next model spec or family (SIP-0111 §9m) |
| Streaming | exists | `adapters/llm/tensorfold.py:327-330`, `:456-496` | — |
| Structured output | partial | read after the fact by the production validators (G1) | Nothing sends a response format on the wire |
| Thinking budgets | partial | the port's field and capability (`src/squadops/ports/llm/provider.py:28`, `:102`); the adapter (`tensorfold.py:351-352`) | No recipe or deploy sets one |
| Context and token accounting | exists | `tensorfold.py:429-452`, `:206-227` | — |
| Seeds | exists | `tensorfold.py:334-336` | — |
| Truncation, timeout and error attribution | exists | `tensorfold.py:226`, `:378-387`, `:560-563`; `src/squadops/cycles/failure_attribution.py` | — |
| Cancellation and retries | partial | the release check (`tensorfold.py:405-427`) | It fails on a shared engine (#3351), and it's never been read under two streams |
| The provider each agent binds (#3261) | exists | `src/squadops/cycles/agent_llm.py`; read at creation (`src/squadops/api/routes/cycles/cycles.py`); #3343, #3346, read live on `dep_78a93dcdcde4` | — |
| The effective configuration the engine reports (D8) | missing | only a subset check of the container's args (`engine_switch.py:472-476`) | #3340 |

### Experiment readiness (package 0B)

| Capability | Status | Where | What's missing |
|---|---|---|---|
| Authoring-envelope capture and held-out replay | partial | `scripts/dev/engine_replay.py` (seeded and streamed, TTFT at `:406`, cached tokens at `:333`, the recipe hashed at `:550-551`); the 2.3 split and plan under `docs/plans/verification-sets/` | One stream only, and the engines are `ollama` or `tensorfold` (#3352) |
| Gates G0 and G1 | partial | `scripts/dev/engine_gates.py` | Only TensorFold over Ollama (#3352) |
| Attributing callers on a shared engine | exists | `scripts/dev/engine_callers.py`; labelled keys (`engine_switch.py:377-383`) | — |
| The verification-set driver | partial | `scripts/dev/verification_set_driver.py` (it pins image ids) | It doesn't freeze the engine (#3340) |
| Campaign definitions and provenance | exists | `examples/03_group_run/campaigns/provenance.yaml`; `scripts/dev/campaign_definition_provenance.py` | Phase 0's definitions aren't written |
| The reference-scenario launcher; replaying an increment | exists | `scripts/dev/launch_reference_increment.py`; `scripts/dev/replay_increment.py` | — |
| Snapshots and accepted trees | exists | `replay_increment.py`; `src/squadops/memory/pinning.py` | — |
| Outcome Evaluation (SIP-0113) | exists | `src/squadops/scenarios/evaluate.py`; Group Run's held-out suites, outside the repository | A held-out suite for Phase 0's increments isn't written |

### Isolation (package 0B)

| Capability | Status | Where | What's missing |
|---|---|---|---|
| Lessons held equal per arm, and none entering production | partial | the pinned snapshot (`pinning.py`); `memory: disabled` (`src/squadops/memory/declarations.py`, `task_instructions.py:150-168`) | Observations are still recorded to the project (#3354) |
| The engine's prefix and drafting caches | missing | cache hits are left out only when read (`engine_gates.py:55-60`) | #3354 |
| The supervising client's knowledge of an earlier arm | missing | — | A limit to name in each pre-registration (#3354) |

### Observability (package 0B)

| Capability | Status | Where | What's missing |
|---|---|---|---|
| Prefill, generation, tokens, call time | exists | `src/squadops/telemetry/llm_metrics.py:20-29`, `:67-91` | No recipe or stream-count label (#3356) |
| Queue time and TTFT in production | partial | engine gauges only (`tensorfold.py:400-403`) | #3356 |
| Task execution, verification, waiting, interventions | partial | `src/squadops/campaigns/scorecard.py`; `src/squadops/campaigns/evidence.py` | Waiting isn't split from execution (#3356). Tool and rework timing are *unverified* |
| The critical path apart from summed concurrent durations | missing | — | #3356 |
| Thermals, power and GPU | exists | the DCGM exporter (`docker-compose.yml`) | The stop conditions read it in 0C |

### The Group Run comparison (§0.3)

| Capability | Status | Where | What's missing |
|---|---|---|---|
| The PRD and the reference workload | exists | `examples/03_group_run/prd.md`; `examples/03_group_run/reference_scenario.yaml` | — |
| A frozen common baseline, and a check that the increments are new | missing | the reference baseline is the 1.9 tree (`reference_scenario.yaml:7-12`). Later trees exist only as test fixtures | Deliverables 10 and 11 of §0.7 |

## What follows from it

- **The order of the Spark lane's Phase 0 work:**
  1. #3351, a defect on the shared engine today;
  2. #3352, replay at two streams and an arm-against-arm reading;
  3. #3340, the arm's identity;
  4. #3353, the pin and the rollback.

  Then the qualification's pre-registration (deliverable 12) can be written for the parallel-2 recipe, and its reading run. #3354, #3355 and #3356 come before the arms that need them: the counted arms (#3354), Flash Next's screening (#3355) and the Group Run comparison (#3356).
- **Not changed by this:** the plan's scope. Every gap here is inside the work packages §0.2 already names.
- **TensorFold 1.3.7's claims stay unverified** until 0A reads them on the Spark (the plan's §0, "What upstream says"). This assessment reads only the repository.
