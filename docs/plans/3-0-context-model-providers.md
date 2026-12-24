# 3.0 context: more than one model provider, with outcome-aware routing

**What this is.** Context for the 3.0 plan, written by the development lanes on 2026-12-23 for #3543, as the 2.11 plan's
§11 asks. It says what exists, what constrains it, what works, what is missing and what nobody has decided. It isn't a
design: it recommends nothing, orders nothing and places nothing in a release. The five pillars are a proposal and "not a
ratified scope", and the 3.0 plan is the work of the team that starts that line.

**How it was made.** It was read from the code, the SIPs, the records and the issues at main `0d5bfe029`. Line numbers hold
at that commit: `git show 0d5bfe029:<path>`. Nothing was run unless a line says so. The other four documents and the list
of what 3.0 inherits are in `docs/plans/3-0-context.md`.

**Two words.** "Provider" is the configured name (`SQUADOPS__LLM__PROVIDER`). "Engine" is the server that answers a call.
In the code they are the same string (`src/squadops/ports/llm/provider.py:55-66`; `tests/unit/llm/test_factory.py:35`).

**Short forms.** A short file name is the file given in full before it. A bare number in parentheses is a line of the file
or SIP last named. `…/` is `docs/plans/verification-sets/`.

**In short:**

1. **One port hides the engine.** Four adapters stand behind it, each for a server we host: Ollama, vLLM, Atlas and
   TensorFold. A process builds one of them, once, at its start.
2. **A squad profile chooses the model, one name for each agent.** Nothing in the code sends a call elsewhere by its task,
   its role or a measured result. Two SIPs leave the design of that to a successor, and there is none.
3. **The box serves one engine at a time.** Production is a 27B on TensorFold 0.6.6, two requests at once. A switch of
   engine moves every client together, as a deploy.
4. **One case of two destinations in one process exists:** a scripted squad's calls go to recorded answers, by the
   model's name.
5. **Each call's metrics name its engine, and no outcome does.** A cycle's, an increment's or a Campaign's record reaches
   it only through its deploy's record, which no route serves. No price is held anywhere.
6. **No adapter serves a hosted provider.** Credentials, the egress of source, billing and rate limits were left out by
   name when the port was designed.

## 1. What exists today
### 1.1 Components
| path | role |
|---|---|
| `src/squadops/ports/llm/provider.py:40` | `LLMPort`: four generation methods, listings, health, declared capabilities, a required `engine` name |
| `src/squadops/llm/models.py:75-167` | What a reply carries: text, tokens, rate, prefill and load seconds, reasoning tokens, how it ended. No engine and no seed |
| `src/squadops/llm/model_registry.py:33-240` | Each model name's window, default completion, reasoning dial and family |
| `adapters/llm/factory.py:30-122` | Builds one adapter from a provider name, one URL, one key and one default model |
| `adapters/llm/ollama.py`, `vllm.py`, `atlas.py`, `tensorfold.py` | One adapter per engine, each for a self-hosted server |
| `adapters/llm/scripted.py:198-334` | `ScriptedModelRouter`: the model name `scripted` goes to recorded answers, every other name to the one engine |
| `src/squadops/capabilities/handlers/cycle/base.py:1465-1667` | `_llm_call`: the seam every cycle handler calls a model through |
| `src/squadops/capabilities/prompt_budget.py:91-142` | The completion reserve and the prompt budget |
| `src/squadops/telemetry/llm_metrics.py:71-104` | Each call's metrics, labelled by engine |
| `src/squadops/cycles/llm_usage.py:39-247` | Each run's calls and tokens, by task type |
| `src/squadops/cycles/deploy_record.py:42-160` | A deploy's models, their weights, and one engine's identity |
| `src/squadops/campaigns/box_reading.py:41-131` | Each engine's resident models, read before a launch |
| `scripts/dev/ops/engine_switch.py`; `infra/tensorfold/recipes/` | Moves a deploy from one engine to the other; the production engine's recipes |

### 1.2 How a model call is made
1. Each process builds one engine adapter at its start, from its own `llm` configuration: the runtime API (`src/squadops/api/runtime/main.py:903-912`) and each agent (`src/squadops/agents/entrypoint.py:524-535`). The choice is made once per process, and there is no per-cycle setting (SIP-0106 §6.1a, 1174-1178).
2. A squad profile names one model for each agent (`src/squadops/cycles/models.py:724-746`; `config/squad-profiles.yaml`).
3. Creating a cycle checks that the models are listed and registered (`src/squadops/api/routes/cycles/cycles.py:338-421`).
4. The task plan resolves each step's role to one agent, and writes that agent's model and overrides into the task's inputs (`src/squadops/cycles/agent_config.py:101-127`; `src/squadops/cycles/task_plan.py:2063-2095`). Correction, pulse and size-preflight tasks do the same (in `src/squadops/execution/`: `correction_repair.py:1165-1168`, `correction_runner.py:1547-1550`, `pulse_boundary_runner.py:601-608`, `size_preflight.py:420-424`).
5. The handler builds the call: model, token budget, temperature, timeout and reasoning level (`base.py:570-622`).
6. The port is called, and the wrapper picks the script or the engine by the model's name (`base.py:1546-1548`; `adapters/llm/scripted.py:222-223`).
7. The adapter puts the call in its engine's dialect. The port's reasoning level becomes a switch or an effort there (`vllm.py:87-111`, `atlas.py:71-76`, `tensorfold.py:355-364`).
8. The reply is recorded (1.6).

- **Two chat paths call a model outside a cycle.** Neither names a model, so the port's default answers (`entrypoint.py:1019-1021`; `adapters/comms/chat_executor.py:241`).
- **What each adapter declares differs,** and code asks with `supports()` (`provider.py:234-285`). Ollama alone manages models (`ollama.py:124`). TensorFold alone reports its requests in flight and takes a thinking budget (`tensorfold.py:302-304`). Atlas takes no seed (`atlas.py:165`). vLLM's list is at `vllm.py:193-208`. A seed or thinking budget sent to an adapter that doesn't declare it is refused, not dropped (`provider.py:287-297`).

### 1.3 How the model is chosen, and a model that isn't served
- The squad profile's model wins (`base.py:527-528`). The port's default serves a call that names none. An agent's default is the one its deployment configures, `SQUADOPS__LLM__MODEL`, and else its instance's, which it can't start without (`src/squadops/agents/entrypoint.py`, `agents/instances/instances.yaml`; #3680). The TensorFold, Atlas and vLLM overlays configure it, and the base compose file doesn't. The runtime API's is `SQUADOPS__LLM__MODEL` (`main.py:907`).
- A profile may override temperature, top_p, the completion cap, the timeout and the reasoning level (`src/squadops/cycles/models.py:336-347`). It can't name a provider.
- Every shipped profile gives all its agents one model (`config/squad-profiles.yaml:15-145`). The same 27B has a profile per engine: `full-38` (50-60), `full-38-tf` (62-72), `full-38-atlas` (74-84).
- **At creation, a model the runtime's port doesn't list is refused** (`model_unavailable`, `src/squadops/cycles/preflight.py:494-550`). So is one that the agent's own last heartbeat doesn't list (`agent_model_unavailable`, 554-603). A list that can't be read warns and allows. A model with no registry entry only warns, and its window guard is off (440-491).
- Saving a profile asks the runtime's port too, and only warns (`src/squadops/api/routes/cycles/profiles.py:76-100`).
- **At the call,** each adapter raises `LLMModelNotFoundError` for a model its server lacks (`ollama.py:358`, `vllm.py:274`, `atlas.py:233`, `tensorfold.py:386-387`). TensorFold's also refuses an id with no frozen recipe (331-336), and a registry window larger than the served one (489-512). No code tries another model or another engine (grep: none).
- A prompt over the served window holds the task as an infrastructure block, with no retry (`src/squadops/llm/exceptions.py:38-60`; `base.py:1553-1556`). Only TensorFold's adapter raises it (`tensorfold.py:379-380`).

### 1.4 Windows, budgets and reservations
- The registry is keyed by the exact model name (`model_registry.py:227-233`). The 27B has three entries, one for each engine's name: a 262,144-token window on Ollama (114-120), 65,536 on Atlas (121-139) and 65,536 on TensorFold (140-152). They share only the family.
- A call reserves its capability's ceiling, held to the model's default completion, plus room for thinking: 0, 1,024, 2,048 or 6,144 tokens by level (`prompt_budget.py:91-123`; `model_registry.py:192-224`). A model whose thinking is only on or off, as the 27B's is, gets 6,144 at any level but none (218-223). A profile's completion cap replaces the whole reserve.
- The prompt's budget is the window less that reserve, the system prompt, the templates and the task's inputs. It is -1 for an unregistered model (`prompt_budget.py:126-142`). Prompts are measured at four characters a token, for every model (`src/squadops/capabilities/handlers/prompt_guard.py:15-26`; `src/squadops/memory/lessons.py:538-540`; `src/squadops/comms/chat_history.py:24-26`).
- A call that spends its budget and writes nothing, or is cut inside a file block, is asked again once (`base.py:1570-1583`). The second budget is larger only where the engine reports how the call ended (1911-1936). Ollama's adapter doesn't report it (grep `termination` in `ollama.py`: none).
- A Campaign's token budget is one count over every call, with no weight by model or provider (`src/squadops/campaigns/models.py:612`; `src/squadops/campaigns/continuation.py:439`; SIP-0109 §9.5).

### 1.5 The engine in service
- The box serves one engine at a time, Ollama or TensorFold (`docs/ops/inference_engine.md:3-5`). Production is a 27B on TensorFold 0.6.6 (SIP-0111 §9z), on the recipe `infra/tensorfold/recipes/candidates/qwen27b-nvfp4-parallel2.yaml`: a 65,536-token window (22) and two requests at a time (27-28).
- **Nothing in the framework limits concurrent calls per engine** (grep `Semaphore` in `src/` and `adapters/`: none). The server's two lanes do. An agent takes one task at a time (`entrypoint.py:622-625`), and a run dispatches one at a time (`src/squadops/execution/dispatched_flow_executor.py:1303-1304, 2320-2334`). One flow mode sends all of a run's tasks at once (1316-1317), and no shipped request profile names it.
- The second lane is held for the operator, who shares the engine (SIP-Execution-Mechanics-Port §2.4, 208-209).
- **A call that waits for a lane** gets a role frame at once and then nothing until its turn. The adapter doesn't count that silence against the server while the server says requests wait, so the call's own deadline bounds it (SIP-0111 §9za; #3695).
- **Keys.** TensorFold takes one key per client, on labelled lines of one file. This deploy owns the `squadops` line, which the runtime and every agent share (`docs/ops/credential_rotation.md:157-160`; SIP-0111 §9p). A change takes effect in about a second (195-197). The engine counts its replies by label and status (217-218).
- **The switch** stops one engine, confirms its memory is released, starts the other, recreates every running model client on it, runs one generation and records the deploy (`engine_switch.py:16-39, 654-682`). It took 27 s one way and 48 s back on 2026-10-13 (`inference_engine.md:49`).

### 1.6 What a call records
| record | what it holds | what it lacks |
|---|---|---|
| Metrics (`llm_metrics.py:84-104`), kept 15 days (`docker-compose.yml:957`) | role, task type, model, engine; decode rate, prompt and completion tokens, prefill, load and call seconds, time to first token, and the wait for the engine where the engine times its own prefill (SIP-0109 §24fh) | the recipe, the stream count, the cycle. One gauge, set by the runtime, names the engine, the recipe and how many calls it serves at once |
| LangFuse generation (`src/squadops/telemetry/models.py:141-187`; `adapters/telemetry/langfuse/adapter.py:435-476, 560-581`) | cycle, task and agent; model, tokens, latency, rate, reasoning level and text, attempt, prompt version, the last message sent, in full (compressed past 10,000 characters); since #3499's instrument, its output budget and how it ended | the engine, the seed, reasoning tokens, a price |
| Run summary (`llm_usage.py:178-212`; migration `1500`) | calls, failed calls, tokens, duration, calls that ended at their budget, by task type | the model, the engine, the agent |
| Authoring envelope (`src/squadops/memory/authoring_envelope.py:89-118`; migrations `1700`, `1701`) | the messages and settings sent, model included, for a task's first call at four seams (36-42) | the engine, the deploy, the seed |

- **Seeds.** Every TensorFold call has one. When the caller gives none, the adapter draws it and only logs it (`tensorfold.py:348-350, 680-690`; SIP-0111 §9j). Cycle handlers give none (`base.py:570-622`). The replay tools do, and record it (`scripts/dev/authoring_tree_replay.py:39-41, 92-97`, #3615; `scripts/dev/engine_replay.py`).
- **The rate isn't one measure.** It is decode-only on Ollama (`ollama.py:51-60`) and TensorFold (`tensorfold.py:222-225`), Atlas's own figure where it gives one (`atlas.py:96-110`), and wall-clock with prefill and queueing on vLLM (`vllm.py:24-29, 69-80`).
- **The recorded call time isn't the call's.** Metrics and LangFuse time from the handler's start, and a second ask includes the first (`base.py:1502-1504, 1632`). The run summary times each call alone (1544-1561).
- The chat paths write to LangFuse only, with no metrics and no run usage (`chat_executor.py:314-321`; `entrypoint.py:1025-1040`).
- No field or table names the engine that served a run. A cycle stores its squad profile's hash and its deploy's id (`src/squadops/cycles/models.py:526-527, 553`).

### 1.7 What an outcome records
- **Cycle assessment** (`src/squadops/cycles/cycle_assessment.py:128-196, 472-576`): outcome, quality, coordination and efficiency, with tokens by run and by task type. It reads no model, engine or deploy.
- **Increment scorecard** (`src/squadops/campaigns/scorecard.py:185-281`): outcome, elapsed, executing and waiting time, tokens, calls, correction rounds. Its "role" is the task type's prefix (245-247). It changes no decision (8). **Campaign model use** (`src/squadops/campaigns/model_use.py:1-71`): calls and tokens by cycle and task type.
- **`src/squadops/outcomes/`:** Autonomous Outcome Reliability by declared work class (`aor.py:1-13, 53-57`), contribution, and quality deltas read only within one evaluator version (`quality_deltas.py:1-27`). No field names a model, an engine, a deploy or tokens (grep).
- **The unit compared** is project, squad profile and request profile (`src/squadops/cycles/lineage.py:38-53`). **The benchmark registry** stores the deploy's id, images and model digests, and not its engine (`src/squadops/cycles/benchmark_registry.py:331-338`).
- **So an outcome reaches a provider only through its cycle's `deploy_id`** and the deploy record's `models` and `engine` (`deploy_record.py:87-101`). No route serves that record (#3532).

### 1.8 Configuration, tables, routes, commands and prompt assets
- **Configuration:** one `llm` section with `provider` (required, one of four names), `url` (required), `api_key`, `model` and `timeout` (`src/squadops/config/schema.py:983-1010, 1239`). `config/profiles/` holds none of it; each service's environment does (`docker-compose.yml:254-255, 328-329`; `.env.example:90-93, 124-132`).
- **Overlays:** `docker-compose.{ollama,tensorfold,atlas,vllm}.yml`. **Bootstrap:** one `inference_engine` with one recipe (`src/squadops/bootstrap/setup/profile.py:114-127`; `config/profiles/bootstrap/local-spark.yaml:154-156`).
- **Tables:** `agent_status.llm` (migration `1162`), `deploy_records` and its `engine` (`1050`, `1052`), a cycle's `deploy_id` (`1051`), `run_loop_summaries` (`1500`), `authoring_envelopes` (`1700`, `1701`).
- **Routes:** `/api/v1/models` with `/pulled`, `/pull` and delete (`src/squadops/api/routes/cycles/models.py:42-191`), `GET /api/v1/campaigns/{id}/model-use` (`src/squadops/api/routes/campaigns/campaigns.py:1526-1551`), `…/cycles/{id}/assessment` (`cycles.py:1233-1249`), `GET /health/host`, which lists each engine and its loaded models (`src/squadops/api/routes/platform_health.py:68-134`).
- **Commands:** `squadops models list`, `pulled`, `pull` (`src/squadops/cli/commands/models.py:19-89`). **Console:** the models tab and profile form (`console/continuum-plugins/squadops.squad/ui/src/`). **Dashboard:** `infra/grafana/dashboards/Squad/squad-model-calls.json`, by engine, model and role.
- **Prompt assets,** under `src/squadops/prompts/request_templates/`: `request.cycle_cap_truncated_retry.md`, `request.cycle_cap_exhausted_retry.md`, `request.keep_reasoning_short.md`.

### 1.9 Which parts carry the provider or the engine, and which assume one
**Carry it as data:**
- the port's `engine` and `engine_for(model)` (`provider.py:55-72`), and the name-based router (`scripted.py:217-223`);
- the per-call metrics' `engine` label (`base.py:1991-2001`) and the dashboard;
- each agent's heartbeat: its provider, endpoint and listed models (`entrypoint.py:1321-1347`; `src/squadops/cycles/agent_llm.py:14-37`), and the check that reads it (`preflight.py:553-602`);
- the deploy record's `engine` and `models` (`deploy_record.py:42-101`);
- the box reader, which loops over a map of engines (`box_reading.py:41-65`). The runtime gives it a map of one (`main.py:922-928`);
- each service's own environment, so two agents could name two providers (`docker-compose.yml:328, 390, 473, 538, 600, 664, 726, 792`). All name one today;
- replay arms and verification sets, which name the engine they ran on (`scripts/dev/verification_set_driver.py:678-681, 1072-1107`; #3340).

**Assume one:**
- `LLMConfig`, one object with one URL and one key (`schema.py:983-1010`), and one factory call per process (1.2);
- the overlay and the switch, which move every client together (`docker-compose.tensorfold.yml:10-24`; `engine_switch.py:654-682`);
- the creation check and the profile check, which ask the runtime's one port (`cycles.py:385`; `profiles.py:76-100`). A model only an agent's engine lists is refused. The `/api/v1/models` routes, the CLI and the console tab ask it too (`src/squadops/api/routes/cycles/models.py:42-191`);
- the registry, which holds no provider (`model_registry.py:33-44`), and lessons, which apply by model family (`src/squadops/memory/lessons.py:97, 118`; `src/squadops/capabilities/lesson_supply.py:243`);
- a profile's agent entry, a resolved agent and a task's inputs, which hold a model name alone (`src/squadops/cycles/models.py:724-746`; `agent_config.py:54-60`; `task_plan.py:2079-2095`);
- dispatch, which goes by role to one agent (`agent_config.py:130-142`; `src/squadops/cycles/profile_utils.py:155-164`);
- LangFuse, the run summary, the token budget, assessments, scorecards, the series, the benchmark registry and the outcome readings, none of which hold an engine (1.4, 1.6, 1.7);
- the deploy record, which holds one engine, and none on Ollama (`deploy_record.py:97-99`);
- the tag rule, Ollama's, applied to every provider's names (`preflight.py:431-437`), and the doctor, which reads one engine's models (`src/squadops/bootstrap/setup/checks.py:662-669`).

## 2. Constraints
### 2.1 Rules tests and guards hold
- A provider is required and never defaulted, in the schema, the factory and compose (`tests/unit/architecture/test_composition_roots.py:306, 323, 366, 444`; `tests/unit/llm/test_factory.py:21`; rule R2, `docs/architecture/composition-roots.md:91-119`). An unknown one raises and never falls back (`test_factory.py:52`).
- Each root's calls to the LLM factory are counted exactly (`test_composition_roots.py:209-253, 266`): two in the runtime API's package, one in the agent's.
- Every adapter in `tests/unit/llm/conformance.py:577` passes one suite (`tests/unit/llm/test_llm_port_conformance.py:40`). A declared capability works. An undeclared one raises (339-384, 420), except a reasoning level, which is accepted and dropped (386-413).
- Every model a shipped squad profile names has a registry entry (`tests/unit/llm/test_model_registry.py:198`).
- Every model client moves to TensorFold with its provider, URL, key and model together (`tests/unit/config/test_tensorfold_overlay.py:40`; `tests/unit/scripts/test_engine_switch.py:474`).
- A recipe is recognised only by its exact command line and image (`tests/unit/llm/test_tensorfold_recipe.py:32, 49, 71`). A counted roll is refused when the engine isn't on the recipe its set is frozen on (`tests/unit/cycles/test_verification_set_driver.py:7862`).
- A script never falls back to a model (`tests/unit/llm/test_scripted_provider.py:172`), and a squad can't mix scripted and model agents (`preflight.py:717-724`).
- An engine that can't be read is never quiet (`tests/unit/campaigns/test_box_reading.py:71`).
- A generation record is built only through its one builder (`tests/unit/architecture/test_generation_record_construction.py:37`).
- No role is served by two enabled agents (`profile_utils.py:155-164`).

### 2.2 Decisions ruled
- No domain or API code names a provider, branches on an adapter type or assumes an undeclared capability (SIP-0106 §1, 51-54).
- **Routing by provider is deferred, not rejected.** It needs two working providers first, and its seam is designed afresh (SIP-0106 §7, 1254-1258; §1.2d, 247-252; the owner, 2026-08-31).
- **The placement thesis** (SIP-0108 §10h, 911-956; the owner, 2026-09-17): the question is "outcome per unit of cost across placements". The compared arm becomes, per member, "provider, model, reasoning level and completion cap". Cost is "a first-class dimension": tokens per provider on the run summary, and a price where a provider has one. §10j (1033-1039) leaves all of that beyond the model to a successor.
- No composite score and no grades (SIP-0108 §3.2). An unknown is never a zero (§3.3). Total cost is "measured, not equalized" (§4.4, 336-340).
- The engine, model, checkpoint, quantization, drafter, recipe and effective configuration are experiment inputs. Two runs that differ in them aren't one arm (SIP-0113 §10af, 2893-2904; the owner, 2026-11-29). SIP-0106 names the risk that goes with it: a change of engine moves the base under every measurement taken before it (§8, 1288-1296).
- Production stays on the 27B and TensorFold 0.6.6 (SIP-0111 §9z; the owner, 2026-12-03). Atlas isn't adopted (SIP-0106 §1.2a) and vLLM is parked (§1.2e), both by the owner. Atlas's licence is re-read before any hosted or commercial use (Ruling 5, 111-113).
- Engines never overlap on the box, with 90 GiB free before a load and 16 GiB after (SIP-0111 §5.6). A production model's name is never an alias on another engine (§5.3).
- A busy engine that serves only declared models doesn't hold a launch (SIP-0109 §24cu; SIP-0111 §9n; the owner, 2026-11-01).
- The operator selects the squad, and nothing recruits or routes by skillset (`sips/PORTFOLIO.md`, Q56, Q60).
- The 3.0 plan is the next team's own (`docs/plans/2-11-0-plan.md:600-608`).

## 3. Dependencies
**This pillar stands on:**
- the composition roots and the `llm` configuration (`docs/architecture/composition-roots.md`), and squad profiles, which carry each agent's model (another pillar moves them out of the repository, `2-11-0-plan.md:589-591`);
- the deploy record and the engine switch, for what is serving, and the box's lease and floors (`src/squadops/campaigns/box.py:28-34, 154-170`);
- telemetry: metrics through Prometheus, generations through LangFuse (SIP-0061).

**These stand on it:**
- cycle creation and a Campaign's launch, through the model checks (`cycles.py:385-393`; `main.py:932-951`), and the Campaign's token budget (`continuation.py:439`);
- Cross-Cycle Memory: a lesson's model families, the prompt budget and the replay envelopes (`lesson_supply.py:232-250`);
- the correction path, which reads how a call ended (`base.py:1558-1583`);
- verification sets, the benchmark registry and every engine comparison (SIP-0113 §10af), and the console's models tab and profile form.

## 4. What works today, with its evidence
- **Four engines sit behind one port,** chosen by configuration: Ollama; vLLM, made selectable, and Atlas in 1.7.0 (`CHANGELOG.md:4213-4243`; #1157, #1159); TensorFold in 2.3.0 (PR #2269). The live conformance tier passed for vLLM, 14 of 14 (SIP-0106 §1.2e, 273), and for TensorFold on 2026-10-13 (SIP-0111's ledger, G2).
- **Production serves on TensorFold since 2026-10-13** (SIP-0111 §9k; PR #2285). Every call of the 2.3.0 and 2.4.0 counted sets was TensorFold's, 66 of 66 and 80 of 80, read from the per-call metrics (`CHANGELOG.md:2677, 2276`).
- **A failed switch restores the recipe that served.** One failed on 2026-12-02 and was restored (#3353, closing comment; SIP-0111 §9q; `test_engine_switch.py:274`).
- **Two destinations in one process, picked by model name:** a scripted squad and a model squad run on one deploy (2.7.0, #2495, `CHANGELOG.md:1681-1690`; `test_scripted_provider.py:202`).
- **Each agent's own provider is checked before a cycle** (2.10.0, #3261, `CHANGELOG.md:963-971`; `tests/unit/cycles/test_agent_model_preflight.py:51`).
- **The deploy record names the engine as it runs** (2.10.0, PR #3363; `tests/unit/api/test_record_deploy.py:509`), and so do replay arms and verification sets (PR #3368).
- **Per-call metrics by engine** (2.3.0, #2203, PR #2263, `CHANGELOG.md:2787-2788`; `tests/unit/telemetry/test_llm_metrics.py:45`). **A Campaign's model use is served** (PR #3644, unreleased, `CHANGELOG.md:18-22`).

**What has been measured, each time one engine or model for the whole squad.** Records named `…/` are under `docs/plans/verification-sets/`.

| comparison | result | record |
|---|---|---|
| TensorFold 0.6.6 against Ollama, whole cycles | median cycle 0.45 and 0.61 of Ollama's on two stacks; decode 54.7 against 26.8 tokens a second; every roll accepted | `…/2-3-0-tensorfold-g3-record.md:8-11, 66-86` |
| the same, held-out calls | median 0.438 of Ollama's time; 109 of 132 valid against 107 | SIP-0111 §9e |
| two requests at once against one | 83.5 against 51.2 tokens a second in all; each call's median time 1.21×, first token 1.33×; no validity lost | `…/2-10-phase-0-parallel2-qualification-record.md:45-53`; SIP-0111 §9s |
| the 27B on TensorFold 1.3.7 against 0.6.6 | not eligible: first token 1.84× | `…/2-10-phase-0-tf137-comparison-record.md:3, 71, 116` |
| Flash Next on TensorFold 1.3.7 against the 27B | not eligible: 13 answers cut at the cap against 1, thinking 1.40× | `…/2-10-phase-0-flash-next-comparison-record.md:3, 76, 93`; SIP-0111 §9y |
| Atlas against Ollama | 0 of 44 plans accepted; decode 12–14 against 28.8–29.2 | `docs/plans/1-7-0-atlas-ab-record.md:79, 92`; SIP-0106 §1.2a |
| vLLM against Ollama | 0 of 3 plans against 5 of 5; decode 7.8 and 10.8 against 23.6–36.8 | SIP-0106 §1.2e, 284-312 |

## 5. Known deficiencies
**Routing:**
- Nothing routes a call by task type, by role or by a measured result. The class that once held the idea, `LLMRouter`, was never used in production and was deleted (SIP-0106 §1.2d; #944). The successor SIP that two SIPs defer to doesn't exist, and nothing tracks it (`sips/PORTFOLIO.md:67`).
- No adapter serves a hosted provider. SIP-0106 (461-467) says its design left out credentials, the egress of PRDs and source, per-token billing and rate-limit backoff. `LLMRateLimitError` is defined and raised nowhere (`exceptions.py:32`; grep).
- No model's price exists in `src/` or `adapters/` (grep). "Not measurable today: provider-billed cost reconciled to the work; … cost per accepted outcome" (`docs/plans/2-11-commissioning-matrix.md:787-788`). Its row for model consumption per accepted outcome reads "No bound yet" (726).
- No record was found of SIP-0108 §10h's first placement windows.

**Measurement (open issues, and code that says so):**
- **#3356** Per-call time to first token and queue time in production telemetry, and the critical path apart from summed concurrent durations. Built (SIP-0109 §24fh); a reading on the live engine remains. The wait is derived, because no engine here reports it: the first token's time less the prefill and the load. vLLM and Atlas time no prefill, so they give a first token and no wait. It names this pillar as its reader.
- **#3354** A multi-arm comparison's arms start equal. Observations are still written under every memory declaration, and only an engine restart resets the engine's caches. It names this pillar as the first place such a comparison is likely.
- **#3499** Output budgets per task type, derived from measured calls. 94 of 2,727 stored calls ended at their budget. A stored call now carries its budget and how it ended; the budgets wait for calls that weren't cut off.
- **#3625** A plan-review prompt change can't be replayed: the lead's review is not a captured task type.
- **#3536** What a diagnosis needs is readable without a shell. The prompt a model was given has no route (`docs/ops/evidence_sources.md`, section 3). **#3532** An approved revision is deployed and rolled back by an authorized route. Its record would name the model and the engine.
- One of the four inputs of Autonomous Outcome Reliability is never read, so no Campaign can count as reliable (`aor.py:31-32, 86`). The increment scorecard tells the wait for a ruling from the rest since #3356, and doesn't split the rest.

**The engine (open issues, ledger rows and code):**
- **#3541** A counted Campaign's resources are isolated by something that enforces it. Nothing keeps another client off the engine. A design of 2026-12-22 waits for the owner's approval.
- **#3578** The memory watchdog isn't installed on the box. **#3652** Prometheus and the telemetry collector answer any caller on the network. **#3655** `stale_engine` holds an unreachable copy of itself.
- **#3680** The chat agent asked for its instance's model, an Ollama name, so TensorFold's adapter refused every chat turn from 2026-10-13. PR #3684 fixed it, and it takes effect at the next deployment. The switch's own check names the served model (`engine_switch.py:571-577, 671`), so it never met this.
- **#3695** A call that waited more than two minutes for a lane was failed as a silent server's, and so were the calls after it. PR #3696 fixed it, and it takes effect at the next deployment.
- The engine's gauges can't name a request, and every squad agent shares one key (SIP-0111 §9p, 1222-1225). The port's `thinking_budget` has no route from a deploy's configuration (§9f). 4 and 8 requests at once were never measured (§9z, 1573-1574).
- The box check doesn't read GPU processes, so an engine it isn't told of is invisible: unplaced, deliberately (SIP-0109's ledger, line 127). Two engines resident at once took the box down for 95 minutes (SIP-0106 §1.2c).
- A managed form of the operator's keys isn't built (`credential_rotation.md`, "Operator keys on TensorFold").

## 6. The SIPs and their ledger rows
| SIP | status | what it holds for this pillar |
|---|---|---|
| 0106 Atlas Provider Adapter | implemented; no ledger | The provider seam. Defers provider-aware routing, a durable per-generation throughput record, structured output and a per-provider registry (§1.1, 132-147) |
| 0108 Cycle Evaluation Scorecard | implemented; no ledger | The scorecard. §10h's placement axis and per-provider cost are "a successor's criteria" (§10j) |
| 0111 TensorFold Provider Adapter | accepted | S, G0, G1, G2, G3, the seed, G4 and the watchdog **shipped** in 2.3.0. The upgrade to 1.x **unplaced, deliberately** (§9z; #3310 closed) |
| 0113 Outcome Evaluation | accepted | Inference as an experiment input (§10af) **shipped**, 2.10, PRs #3363, #3368 (ledger, 104) |
| 0109 Campaign Orchestration | accepted | The token limit (§9.5), the box (§24an, §24cu), blank answers and budget counts (§24fd, **shipped** 2.11, PR #3597). Reading GPU processes **unplaced, deliberately** (127) |
| 0110 Cross-Cycle Memory | accepted | The experiment manifest names the model settings (§0.12, 540-545). The replay envelopes (§0.11, **shipped** 2.2.0) |
| 0061 LangFuse Integration; 0073 LLM Budget and Timeout; 0095 Cycle Create Preflight | implemented | The generation record. The registry and the guard; an exact tokenizer per provider is out of scope (0073, 66). Each agent's model checked against its own port (0095 §15a) |
| 0075 Squad Configuration | implemented | A model per agent. Agents on different servers and cost estimates are named as future (70, 514, 516) |
| 0118 Game Development Capability | accepted | A specialist routed by capability, not by role (1678-1681; Q48) |
| LLM Emission Contracts | proposed | Structured output per provider, P1 and P2 **unplaced, deliberately** (11) |
| Execution Mechanics Port | proposed | Lane limits per engine, read from the deploy record (263-266). Parts A to F **deferred to 3.x**, G **shipped**, PR #3587 (100-108) |
| Agent Embodiment Runtime | proposed, 3.x | Token pools per provider (320-341) |
| Campaign Self-Improvement and Test Bay | proposed, to be deprecated (Q6) | "Cost and Model Routing" (421-432, 565-571) |

## 7. Overlaps the portfolio records
- **Line 67,** SIP-0106: "provider-aware routing and a per-generation throughput record, to "a successor SIP" (none)", tracked by "nothing". **Line 48,** SIP-0111's upgrade, unplaced. **Line 66,** SIP-0108's open items.
- **Cluster 2 (123):** one word, "outcome", with two meanings, and no composite anywhere (Q3). **Cluster 3 (124):** where versioned evaluation assets live and who reads them.
- **Cluster 6 (127):** who changes the framework. Test Bay holds the routing campaign (Q6, 159). **Cluster 10 (131):** who types a model's response (Q10, 163).
- **Cluster 8 (129):** the agent model, runtime and duty, 3.x (Q5, Q7, Q8; 158, 160, 161). **Cluster 20 (141):** a run's execution mechanics, and which engine runs them.
- **Cluster 19 (140):** what each agent is equipped with (Q56, 284; Q60, 288). **Q48 (245):** an optional designer, bound to a capability.

## 8. Questions left open
1. Which document designs the routing seam? SIP-0106 §7 and SIP-0108 §10j each name a successor, and neither exists. Are they one document?
2. What is routed: a member (SIP-0108 §10h), a task type (SIP-0106 §7), a task class (Test Bay, 430), or a capability (SIP-0118, Q48)? Is it fixed per process, as now, or per cycle (SIP-0106 §6.1a, 1216-1219)?
3. Where does a durable per-generation record live (SIP-0106 §1.1, 144-145)?
4. How is a provider's price carried, and who reads it (SIP-0108 §10h; the matrix, 787-788)?
5. How do credentials, egress, billing and rate limits enter for a hosted provider (SIP-0106 §2.0, 461-467)?
6. Can two engines be resident on this box at all, and under what floor (SIP-0111 §5.6; SIP-0106 §1.2c)?
7. Which line revisits TensorFold 1.x (SIP-0111 §9z)?
8. What reopens vLLM, now that its gate is closed as not scheduled (SIP-0106 §1.2e; #1408)? Was Atlas's failure the engine's or the model's (#1412, closed the same way)?
9. How does a run get the engine to itself (#3541), and how is an abandoned request confirmed on a shared one (SIP-0111 §9p)?
10. Who gets the second lane, or a third (SIP-Execution-Mechanics-Port §6, question 3)?
11. How do a comparison's arms start equal (#3354)?
12. Which tier of structured output does each provider have (SIP-LLM-Emission-Contracts §3.2)?

## 9. Not verified
**Read and not confirmed:**
- The live box: what serves now and which key labels exist. Read from documents and issues only.
- A chat turn answered on TensorFold (#3680): the fix wasn't deployed when this was written. The chat acceptance run was on Ollama (SIP-0109 §24bx).
- Every measured figure is quoted from its record. None was re-run.
- No record was found of a deploy with two providers in service at once.

**Where a document and the code, or two documents, disagree:**
- SIP-0106 (35, 1262, 1285) says the provider defaults to `ollama`. Ruling 3 (99-104) and `schema.py:993-995` require it.
- SIP-0106 §3.4 (693) gives `ModelSpec` an `aliases` field. The code has none (`model_registry.py:33-44`), and SIP-0111 §5.3 rules aliases out.
- SIP-0106 (51-54) says the factory refuses a provider that doesn't pass the conformance suite. `factory.py:60-94` returns any of four names, and no test found ties the suite's cases to them.
- SIP-0106 §1.2e (320-325) names #1408 as vLLM's gate. It was closed on 2026-09-29 as not scheduled, and never run.
- SIP-0108 §10h says "the LLM router has a provider registry" (944). It was deleted before that date (SIP-0106 §1.2d). It also puts `full` on `qwen3.8:27b` (943); `config/squad-profiles.yaml:108-113` has `qwen3.6:27b`.
- `scripts/dev/ops/engine_switch.py:32-34` says a failed switch restores Ollama. The code restores the recipe that served first (842-863; SIP-0111 §9q). SIP-0111 §9s (1304-1306) says a live rollback remains to be shown; #3353 closed on one.
- SIP-0111 §5.5 (487) says only an idle engine is safe to launch on. `src/squadops/campaigns/box.py:110-129` and §9n say a busy one is.
- The Atlas and vLLM overlays name seven agents, and TensorFold's names eight (`docker-compose.atlas.yml`, `docker-compose.vllm.yml`, `docker-compose.tensorfold.yml:34-73`). The generalist agent is the one left out.
