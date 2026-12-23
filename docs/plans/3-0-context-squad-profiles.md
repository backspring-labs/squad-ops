# 3.0 context: squad profiles outside the repository

**What this is.** Context for the 3.0 plan, written by the development lanes on 2026-12-23 for #3543, as the 2.11 plan's
§11 asks. It says what exists, what constrains it, what works, what is missing and what nobody has decided. It isn't a
design: it recommends nothing, orders nothing and places nothing in a release. The five pillars are a proposal and "not a
ratified scope", and the 3.0 plan is the work of the team that starts that line.

**How it was made.** It was read from the code, the SIPs, the records and the issues at main `0d5bfe029`. Line numbers hold
at that commit: `git show 0d5bfe029:<path>`. Nothing was run unless a line says so. The other four documents and the list
of what 3.0 inherits are in `docs/plans/3-0-context.md`.

**Short names.** *The file* is `config/squad-profiles.yaml`. *The registry* is the Postgres table `squad_profiles`. *The
registry adapter* is `adapters/cycles/postgres_squad_profile.py`. *The routes* are
`src/squadops/api/routes/cycles/profiles.py`. A *ref* is `squad_profile_snapshot_ref`, the hash in §1.1.

**In short:**

1. **A squad profile says who works a cycle:** each agent, its model, its limits, the roles it serves and the skillsets it
   carries. Ten are written in one file, `config/squad-profiles.yaml`. A deployment keeps them in its own database, where
   the API, the CLI and the console create and edit them.
2. **The file is still the source.** It is part of the runtime's image, and each start applies its changes to every
   profile nobody edited in the database. Three checks after each deploy hold the database to it.
3. **A cycle keeps its profile's id and a hash, not its agents,** and each of its runs reads the profile again. So an edit
   reaches a cycle or a Campaign that is already running, with no refusal and no record (#3686).
4. **A profile stands on four other things in the repository:** the agents' own entries and services, the packaged
   skillsets, the model registry, and the engine's names for its models. One roster is written three times, once for each
   engine's name for the same model.
5. **What it lacks for a life outside:** a way to export or import one with its id and version, a history of its edits,
   and a provider for each member.
6. **Undecided:** which store is the authority once the file leaves the repository, and what a fresh deployment starts with.

## 1. What exists today

### 1.1 The record
- `SquadProfile`: id, name, description, version, agents, creation time (`src/squadops/cycles/models.py:750-758`).
- `AgentProfileEntry`: `agent_id`, `role`, `model`, `enabled`, `config_overrides`, `serves_roles`, `skillsets` (`src/squadops/cycles/models.py:725-746`). There is no provider field. `skillsets` holds ids, never versions.
- `config_overrides` takes five keys: `temperature`, `top_p`, `max_completion_tokens`, `timeout_seconds`, `reasoning` (`src/squadops/cycles/models.py:336-347`).
- A role goes to the first enabled agent that serves it. A role nobody serves is an error (`src/squadops/cycles/agent_config.py:101-127`).
- The ref is a SHA-256 over the id, the version and the agents. The name and description aren't in it (`src/squadops/cycles/lifecycle.py:513-561`).

### 1.2 Where profiles are kept

| place | what it holds | where |
|---|---|---|
| the file | ten profiles and `active_profile: smoke` | `config/squad-profiles.yaml:9-154` |
| `squad_profiles` | the registry: a row a profile, its agents as JSONB, at most one active | `infra/migrations/003_squad_profiles.sql` |
| `squad_profiles_seed_log` | each id ever seeded, and the agents the file last gave it | `003_squad_profiles.sql`, `1053_squad_profile_seed_agents.sql` |
| `SquadProfilePort` | eleven methods, `seed_profiles` among them | `src/squadops/ports/cycles/squad_profile.py` |
| `ConfigSquadProfile` | reads the file. Create, update, delete, activate and seed are refused; set-active changes memory only | `adapters/cycles/config_squad_profile.py:43-149` |
| `PostgresSquadProfile` | the registry adapter | `adapters/cycles/postgres_squad_profile.py:52` |

- The ten: `smoke`, `lite`, `lite-14b`, `full`, `full-38`, `full-38-tf`, `full-38-atlas`, `game-dev-roblox`, `machinery` (answers from a recorded script, no model) and `solo` (one agent serving every role).
- `cycles.squad_profile_provider` is `config` or `postgres`, and is required (`src/squadops/config/schema.py:825-827`; the factory is `adapters/cycles/factory.py:127`). Compose sets `postgres` (`docker-compose.yml:259` and eight more).

### 1.3 How the file reaches the registry
1. The runtime API's image copies `config/` (`src/squadops/api/runtime/Dockerfile:61`), and the service mounts no configuration folder (`docker-compose.yml:275-278`). So a change to the file needs a new image and a start.
2. At each start the runtime API reads the file and calls `seed_profiles` (`src/squadops/api/runtime/main.py:587-614`).
3. A profile never seeded is inserted with the file's version. One seeded earlier is compared with the agents the file last gave it (registry adapter `:181-286`; `file_change`, `src/squadops/cycles/profile_utils.py:206-248`):
   - nobody edited it in the registry: the file's agents are applied, and the registry's version goes up by one;
   - somebody edited it, or it was seeded before that record was kept: it is left, and a warning names the differences;
   - it was deleted from the registry: it stays deleted.
4. Only agents are followed. A seeded row never takes the file's later name, description or version (registry adapter `:273-279`).
5. The file's active id is used only when a profile was newly seeded and none is active (registry adapter `:232-245`).
6. A failed seed is a warning in the log, and the API serves (`main.py:613-614`).

### 1.4 Reading and changing a profile
- **API,** `/api/v1/squad-profiles` (the routes): list 103, active 112, set active 120, create 130, update 151, clone 176, delete 201, activate 210, show 218. Reads need `cycles:read` and writes `cycles:write`. The admin and operator roles hold `cycles:write`. The Campaign supervisor's role doesn't (`src/squadops/auth/models.py:121-195`).
- Create and clone make the id from the name and start at version 1 (the routes, `:133-142`, `:185-196`). Each update adds one to the version (registry adapter `:129`).
- **CLI,** `squadops squad-profiles` (`src/squadops/cli/commands/profiles.py`): `list`, `show`, `active`, `set-active`, `create --file`, `update --file`, `clone`, `activate`, `delete`. `update` also takes the seed file and picks the entry by id (`:173-188`).
- **Console:** the `squadops.squad` plugin lists, creates, edits, activates and deletes (`console/continuum-plugins/squadops.squad/ui/src/SquadProfilesTab.svelte`, `ProfileEditForm.svelte`). Until PR #3685 its form sent what the routes refuse (#3681). The `squadops.projects` plugin lists, shows and sets active by a command (`console/app/main.py:275-280`).
- **The active profile** is pre-selected in the console's cycle dialog (`console/continuum-plugins/squadops.cycles/ui/src/CycleCreateModal.svelte:205-210`) and marked in the models listing (`src/squadops/api/routes/cycles/models.py:97-106`). No launch path reads it. The API and the CLI require an id (`src/squadops/api/cycle_schemas.py:73`, `src/squadops/cli/commands/cycles.py:120`).

### 1.5 From a profile to a cycle's work
1. Cycle creation resolves the profile and its ref (`src/squadops/api/routes/cycles/cycles.py:909`).
2. Preflight compares it with the request (`src/squadops/cycles/preflight.py`): required roles (114), skillsets (146), a registered model (441, warns), a model the backend lists (495, blocks), a model the agent's own engine lists (554, blocks; an agent never heard from only warns), a scripted squad (679).
3. The cycle stores the id and the ref (`cycles.py:998-999`), its skillset record (`:976-991`) and the latest deploy record's id (`:1013`). **It doesn't store the agents.**
4. **Each run reads the profile again by its id and drops the ref:** `profile, _ = await self._squad_profile.resolve_snapshot(profile_id)` (`src/squadops/execution/run_provisioning.py:121`). A cycle of several workloads has a run for each (`src/squadops/execution/dispatched_flow_executor.py:1607-1619`, `:1752`). Retry and resume pass the stored id (`src/squadops/api/routes/cycles/runs.py:195-200`, `:765-770`). This is #3686.
5. Each task carries its agent's model and overrides in its inputs (`src/squadops/cycles/task_plan.py:1860-1861`) and goes to the queue `{agent_id}_comms` (`src/squadops/execution/task_dispatcher.py:567`).
6. The agent uses the task's model. A call that names none takes the one the deployment sets (`SQUADOPS__LLM__MODEL`), else the agent's own from `agents/instances/instances.yaml` (`src/squadops/agents/entrypoint.py:503-522`; #3680).
7. A plan naming a role the profile doesn't serve is refused (`src/squadops/cycles/implementation_plan.py:401-415`, called at `task_plan.py:2251` and `dispatched_flow_executor.py:5722`). The planner is told the rule in `src/squadops/prompts/request_templates/request.plan_authoring_rules_appendix.md:74`.

### 1.6 From a profile to a Campaign
- The policy names one squad profile, required, by name (`src/squadops/campaigns/models.py:632`, `:692-697`). Nothing changes it after creation (the only update of the table: `adapters/cycles/postgres_campaign_registry.py:501`).
- Creation checks the squad's skillsets only when the policy names a development profile (`src/squadops/api/routes/campaigns/campaigns.py:1407-1425`).
- For a repository-backed Project, the start measures each task against the window of the model the profile binds (`campaigns.py:645-663`; `src/squadops/execution/size_preflight.py:197`, `:238-247`).
- The first launch pins the Campaign's *equipment*: requirements, assigned agents, skillset versions and digests. A later launch whose equipment differs is refused, and goes on only through the owner's recorded transition (`src/squadops/api/campaign_launch.py:264-317`; `campaigns.py:1080`).
- The pin leaves out the roster's hash, "which covers models and unassigned agents" (`src/squadops/campaigns/equipment.py:3-7`). So **a changed model or budget in a running Campaign's profile is used at its next run. The pin doesn't refuse it and the control log gets no row.** Only the next cycle's own ref shows it (#3686).

### 1.7 What assumes the file is in the repository
- **The start and the image** (§1.3), and the port itself, whose `seed_profiles` takes the file's profiles.
- **Three checks after every deploy** (`scripts/dev/loaded_checks.d/3504.yaml`). The first compares the registry's agents with the image's file. A profile edited in the registry on purpose fails it "until the file says the same, which is where a squad's change is made" (`:5-7`).
- **The doctor** looks the machine's squad up in the file, never in the registry (`src/squadops/bootstrap/setup/checks.py:1070-1094`).
- **Bootstrap profiles** name a squad: `lite` (`config/profiles/bootstrap/dev-mac.yaml:91`, `dev-pc.yaml:89`) and `full-38-tf` (`local-spark.yaml:160`). `local-spark`'s model list is kept in step with the file by hand (`:96-99`, #285).
- **Tests:** 23 files under `tests/` name the file or its reader, and 17 of them read the real file (§2 has the main ones).
- **Migrations:** `1000_consolidate_squad_profile_names.sql` renames, deletes and activates profiles by id (#173). `1510_squad_profile_serves_roles.sql` fills a key in every stored agent.
- **Ids by name:** 43 Campaign definitions in `examples/03_group_run/campaigns/` name `full-38` or `full-38-tf`. Three scripts default to `full-38` (`scripts/dev/replay_increment.py:121`, `launch_reference_increment.py:81`, `campaign_lease_proof.py:122`).
- The file isn't in the Python package's data (`pyproject.toml:85-92`). Its reader uses a path relative to the working folder (`config_squad_profile.py:40`), and a missing file gives a warning and no profiles (`:55-58`).

### 1.8 What else in the repository a profile stands on

| what | where | the tie |
|---|---|---|
| agent instances | `agents/instances/instances.yaml`; one service an agent in `docker-compose.yml`; extra image packages for three roles under `agents/instances/` | an agent without an entry doesn't start (`entrypoint.py:255-260`). The entry declares `serves_roles` too (`:1464-1493`) |
| skillsets | `src/squadops/prompts/skillsets/` (three, all for one platform) | a profile names their ids, and the deployment holds the content |
| the model registry | `src/squadops/llm/model_registry.py` | a model with no entry loses the context-window guard (`preflight.py:440-491`) |
| the engine's model names | `SQUADOPS__LLM__PROVIDER`, set for the deploy (`docker-compose.yml:254`, `docker-compose.tensorfold.yml:21`) | one roster is written three times: `full-38`, `full-38-tf`, `full-38-atlas` |

### 1.9 The other things called a profile

| kind | what it settles | where it lives |
|---|---|---|
| cycle request profile | a cycle's workloads and defaults | 32 YAML files in `src/squadops/contracts/cycle_request_profiles/profiles/`; seven are an operator's (`src/squadops/contracts/cycle_request_profiles/__init__.py:23`). Read only: `/api/v1/cycle-request-profiles`, `squadops request-profiles`. SIP-0065, 0074, 0114 |
| build profile | what the builder must emit for a stack | `BUILD_PROFILES`, five, `src/squadops/capabilities/handlers/build_profiles.py:183`; text in `src/squadops/prompts/profile_narratives/`. SIP-0071 |
| development profile | how a stack is developed, and the skillsets its work requires | `DEVELOPMENT_PROFILES`, eight, `src/squadops/stacks/development_profiles.py:221`, `:740`. SIP-0072 §10a, SIP-0116 §5.1 |
| a Project's derived profile | facts read from a product's tree at a commit | `src/squadops/projects/derived_profile.py`; table in `1808_project_derived_profiles.sql`. SIP-0112 H.4 |
| deployment profile | a deployment's sign-in settings | `config/profiles/{cloud,dev,lab,local}.yaml`, chosen by `SQUADOPS_PROFILE` (`src/squadops/config/loader.py:262-273`). SIP-0063 |
| bootstrap profile | what a machine needs installed | `config/profiles/bootstrap/`, three; `src/squadops/bootstrap/setup/profile.py:173`. SIP-0081 |

## 2. Constraints

### Held by tests

| test | what it holds |
|---|---|
| `tests/unit/cycles/test_squad_profile_builder.py:71`, `:103-126`, `:129`, `:146` | the file's ten ids exactly; one budget on every member of `full-38`, none on `full` (#1619); `game-dev-roblox`'s budgets (#3494); `lite-14b` equal to `lite` but for the model (#2435) |
| `tests/unit/cycles/test_solo_profiles.py:23` | `solo` serves `full-38`'s roles with its model and budget |
| `tests/unit/cycles/test_squad_profile_port.py:139` | every profile in the file keeps its ref through the Postgres row |
| `tests/unit/config/test_tensorfold_overlay.py:67` | `full-38-tf` equals `full-38` but for the model, which is the id the overlay serves |
| `tests/unit/llm/test_model_registry.py:198` | every model the file names has a registry entry (#2427) |
| `tests/unit/architecture/test_platform_isolation.py:33-40`, `:75` | a game platform's name appears only in listed places, the file among them (SIP-0117 R4.6) |
| `tests/unit/architecture/test_composition_roots.py:145`, `:156`, `:306` | the file's reader is a named exception; the provider setting has no default |
| `tests/unit/cycles/test_profile_utils.py:355` | what a start does with a seeded profile |
| `tests/unit/api/test_route_lanes.py` | the routes' lane and declared responses |

### Rules in code
- A profile written through the API needs distinct agent ids, a model each, known override keys, `serves_roles` on each enabled agent, one enabled agent a role, and distinct skillset ids (`profile_utils.py:108-166`). The file's reader checks `serves_roles` and the shape of `skillsets` only (`config_squad_profile.py:23-37`, `:72-73`; SIP-0116 §17a).
- The active profile can't be deleted (registry adapter `:153-154`).

### Ruled
- A provider and a role map are required, never defaulted (2026-09-14: `agent_config.py:10-17`; #1568; SIP-0108 §10i).
- The work declares the skillsets it requires, and a profile's agents declare what they carry, by id (portfolio Q52, Q60). The ref covers declared ids and leaves out an empty list (Q57). Skillset content lives in `src/squadops/prompts/skillsets/` (Q61).
- The operator selects the squad, and preflight recruits no one (Q56). A Campaign's changed equipment needs a recorded transition (Q55; SIP-0116 §10, §17l).
- A game squad's id has the form `game-dev-<engine>` (Q68). `solo` stays as a declared mode (SIP-0108 §10o, 2026-09-24).
- Capability-Backed Agents is 3.x's, "its premise corrected before 3.0's plan" (Q5).
- The 2.10 plan kept "distributing squad profiles" out of 2.10 (`docs/plans/2-10-0-plan.md:527-530`). The 3.0 pillars are proposed, "not a ratified scope" (`docs/plans/2-11-0-plan.md:589`).
- #3499 records a budget per role as decided against.

## 3. Dependencies
- **A profile depends on** §1.8's four, the database and the scopes in §1.4.
- **Nine places read the port:** cycle creation (`cycles.py:909`); each run's start (`run_provisioning.py:121`); the routes; the models listing (`src/squadops/api/routes/cycles/models.py:100`); a Campaign's creation (`campaigns.py:1415`) and start (`size_preflight.py:241`); the deploy record (`src/squadops/api/runtime/record_deploy.py:85`); the runtime API's start (`main.py:591`); the doctor (`checks.py:1085`).
- **The deploy record** declares the models of every enabled agent of every registered profile (`record_deploy.py:85-91`) and each profile's id, version and ref (`:113-116`). A cycle's creation and a Campaign's launch are refused while an engine holds a model the record doesn't declare (`src/squadops/campaigns/box.py:110-129`; `cycles.py:1043-1062`; SIP-0109 §9.3, §24bx).
- **A benchmark series** is keyed on the Project, the squad profile's id and the request profile (`src/squadops/cycles/lineage.py:38-53`).
- **A counted verification set** is frozen on a ref, and its driver refuses to launch on another (`scripts/dev/verification_set_driver.py:1734-1757`).
- **Lesson recall** takes its scope from the cycle, its squad profile and its configuration (`src/squadops/memory/recall.py:3-5`). A lesson's replay reads no squad profile (SIP-0110 §5ay).
- **Neighbours among the pillars** (`docs/plans/2-11-0-plan.md:589-591`): Specialties outside the repository (SIP-0116 §4.3) and more than one model provider (SIP-0108 §10h).
- **The same kind of move was made for Projects:** `config/projects.yaml` seeds a writable registry, and the runtime API refuses to serve when a Project would be missing (`main.py:383-416`; SIP-0112 FR-03; 2.4.0, PR #2444).

## 4. What works today, with its evidence

| what works | evidence | first release |
|---|---|---|
| Profiles in Postgres, with API, CLI and console views | SIP-0075; `docs/ROADMAP.md:955-956` | 0.9.10 |
| A required provider setting, with deploys on the registry | #1568, PR #1570 | 1.8.0 |
| The declared role map | PR #1611; `CHANGELOG.md:3447-3448` | 1.8.1 |
| An edit through the API on a deploy | `full-38`, version 1 to 2 on 2026-09-20 (SIP-0108 §10l, l.1108) | 1.8.1's line |
| One agent serving every role | PR #1642; six valid pairs of rolls (SIP-0108 §10o) | 1.8.1 |
| A squad on TensorFold's served model id | PR #2270; SIP-0111 l.927, l.965-967 | 2.3.0 |
| A squad answered from a recorded script | #2495, PR #2984 | 2.7.0 |
| Skillsets on agents: checked at creation and at the plan gate, loaded at dispatch | PRs #3013, #3015, #3032, #3033 | 2.8.0 |
| A Campaign's pinned equipment; skills counted at its start | PRs #3095, #3104; `tests/unit/campaigns/test_campaign_equipment_pin.py` | 2.8.0 |
| `game-dev-roblox` (PR #3131) in a counted Campaign, ended `completed`, `success` on 2026-11-18 | `cmp_7ec826c9ec22`, `docs/plans/verification-sets/2-8-0-demonstration-record.md:7` | 2.8.0 |
| A profile's model checked against each agent's own engine | #3261; `CHANGELOG.md:963` | 2.10.0 |
| A check after each deploy that the registry's agents are the file's | PR #3505; read ok on the deploy of 2026-12-08 (comment on #3504) | 2.10.0 |
| A start applies the file's change, and `squad-profiles update` | PR #3593; five tests on real Postgres, `tests/integration/cycles/test_postgres_squad_profile_seed_integration.py:98-169` | unreleased |
| A deploy record names each profile's version and ref | PR #3594; `CHANGELOG.md:400-403` | unreleased |

## 5. Known deficiencies

### Open issues
- #3543 "The 3.0 backlog's context: one document per pillar, and a disposition for every inherited item (2.11)". This work.
- #3499 "Output budgets per task type, derived from measured calls: the count at a close shipped, and the budgets wait for calls that weren't cut off". Each member has one flat budget today.
- #3532 "An approved revision is deployed and rolled back by an authorized route that isn't a shell, with a durable record (2.11, D7)". No route serves the deploy record, which holds the profiles' versions (`docs/plans/2-11-commissioning-matrix.md:178`).
- #2834 "Console CLI parity (SIP-0069 D7): the Campaign controls, the Project lifecycle and five scenarios commands have no console surface (the Campaign reads shipped in 2.6)". Its list of what remains doesn't name the squad-profile commands.

### Found by reading (2026-12-22)
Items 1 to 4 are #3686's. No open issue was found for the others.

1. **What a cycle ran on.** The cycle keeps the id and the ref, not the agents (§1.5). The model a call used is kept elsewhere: for four kinds of authoring task in the table `authoring_envelopes` (`src/squadops/memory/authoring_envelope.py:89-120`), and in the LLM observability service (`adapters/telemetry/langfuse/adapter.py:438`).
2. A run keeps neither the id nor the ref (`src/squadops/cycles/models.py:658-679`). Nothing in `src/` or `adapters/` compares the live profile with the stored ref. Two development scripts do (`verification_set_driver.py:6341`, `scripts/dev/convergence_replay/bundle.py:164-166`).
3. A retry records a changed development profile, not a changed squad profile (`runs.py:165-169`).
4. A running Campaign takes a changed model or budget with no row in its control log (§1.6).
5. **The registry.** There is no history. An edit overwrites the row, and SIP-0075 §4 (l.71) defers a "Full audit log of profile changes". The audit event holds the actor and the path, not the change (`src/squadops/api/middleware/auth.py:136-147`, `:233-238`).
6. An update reads the row and then writes it, with no transaction and no expected version (registry adapter `:119-142`).
7. A failed seed is a line in the log (`main.py:610-611`).
8. **Moving a profile.** No route or command exports or imports one with its id and version. Create makes the id from the name: `full-38`'s entry, named "Full Squad (qwen3.8)", would get `full-squad-qwen3-8` (`profile_utils.py:24-37`).
9. The version counts one registry's edits (`src/squadops/cycles/deploy_record.py:81-82`), and the ref covers it. So the same agents can have different refs on two deployments.
10. The API returns no ref for a profile (`cycle_schemas.py:1037-1046`; `src/squadops/api/routes/cycles/mapping.py:371-400`). The set driver rebuilds the profile from the response to compute the ref (`verification_set_driver.py:1694-1731`).
11. `show --format json` isn't a file `update` takes: its agents hold `role_label` and `display_name`, which the request refuses (`cycle_schemas.py:164-179`, `:1018-1034`).
12. **What a profile names.** An agent id isn't checked when a profile is written. Cycle creation only warns about an agent that has sent no heartbeat (`preflight.py:569-583`, `:605-607`).
13. `serves_roles` is declared in the profile and in the instances file. A mismatch appears at dispatch as `HandlerNotFoundError` (`src/squadops/orchestration/handler_registry.py:21-39`).
14. A profile may name a skillset the deployment doesn't hold (`profile_utils.py:113-115`). It is refused only when a cycle's work requires it (SIP-0116 §17c point 4).
15. There is no provider per member (SIP-0108 §10h, l.940-946). SIP-0106 left provider-aware routing to "a successor SIP", and there is none (portfolio l.67).
16. A model added to a profile after the last deploy record isn't declared until the next one. Once an engine has it loaded, the next cycle or Campaign launch is refused (§3; read, not run).
17. **The console.** Its form keeps an agent's skillsets and shows them, and doesn't edit them (PR #3685; `tests/unit/console/test_squad_profile_form.py`).

### Ledger rows
- SIP-0118 l.93, F6 (a second engine's skillsets and provider): **unplaced**, deliberately.
- SIP-0075, 0064, 0095, 0106, 0108 and 0081 have no delivery ledger, nor has Capability-Backed Agents.

## 6. The SIPs and their ledger rows

| SIP | status | what it says here |
|---|---|---|
| 0075 Squad Configuration Perspective | implemented; no ledger | The registry, API and console. §4 leaves out provisioning an agent, more than one Ollama, and version history. §10 lists templates, a diff view and per-agent engines as later ideas. Two amendments: §11a (`skillsets`) and §11b (a start applies the file's change) |
| 0064 Project Cycle Request API; 0095 Cycle-Create Preflight | implemented; no ledger | 0064 §5.3–§5.5, §10.3: the ref, and a changed execution parameter is a new Cycle. 0095 §4: creation's checks read the resolved profile |
| 0069 and 0074, the console | implemented | 0069 l.427-448: the Projects plugin's profile list and set-active. 0074 l.130: the cycle dialog's profile choice |
| 0108 Cycle Evaluation Scorecard | implemented; no ledger | §10h a provider per member, not built; §10i the role map, shipped; §10l one flat cap; §10o `solo` kept |
| 0116 Agent Skillsets | implemented; every row **shipped** in 2.8 (l.130-151) | §5.2 what an agent carries; §10, §17l the record and the pin; §4.3, §11 packs stay in 3.x |
| 0118 Game Development Capability | accepted | l.88: the `game-dev-roblox` squad, **shipped** in 2.8. l.93: F6, **unplaced** |
| 0109 Campaign Orchestration | accepted | §24e point 2 (l.1111): the policy names the squad. §24bx (l.3922): the deploy declares agents' own models. §24ed point 5: a squad that lacks what the profile requires is refused at creation. No row names squad profiles |
| 0111 TensorFold; 0106 Atlas | accepted; implemented | 0111 §5.3: a model's name belongs to its provider. 0106 l.139: provider-aware routing, left to a successor |
| 0112 Project Lifecycle Management | accepted | E.4.1 (l.124): the Project registry's move from a file, **shipped** in 2.4. H.4 (l.128): the derived profile, **shipped** |
| 0101 Cycle Replay Harness | accepted | §3.5 listed the squad profile in what a replay must match. That slice is **dropped** (l.26, §11a), and the create route's gate doesn't compare it (`cycles.py:542-551`) |
| 0081 Profile-Driven Bootstrap | implemented; no ledger | l.147: a bootstrap profile names a squad profile |
| Capability-Backed Agents | proposed; deferred to 3.x (Q5) | §8 the roster is the authority for bindings; §25c a pack may suggest a binding, never an identity; §26 install, configure, activate, and one artifact with three editors; §26d requirements in place of model names; §27d, §27f the assembly in the snapshot, one hash a Campaign. §28: SIP-0116 governs §27 for 2.x |
| Edge Deployment Profile | proposed; 3.x (Q8) | l.182: an edge node has no squad profile |
| Campaign Self-Improvement and Test Bay | proposed; to be deprecated (Q6) | l.168: a Campaign may change its squad profile as it goes. §9.7: a Campaign that compares squads |

## 7. Overlaps as `sips/PORTFOLIO.md` records them
- No row, cluster or question names squad profiles outside the repository. The 2.11 plan asks for each pillar's intake check when its context is written (`docs/plans/2-11-0-plan.md:598`).
- l.72 groups SIP-0075 with 0085, 0077, 0074 and 0048: "console and event v1 deferrals, all low priority", placed "nothing". l.92 defers Capability-Backed Agents to 3.x, "premise to correct (#400/#401)".
- Cluster 19 (l.140), what each agent is equipped with, lists SIP-0075's squad profiles. Packaging stays in 3.x.
- Cluster 11 (l.132): renaming a (request) profile moves the outer loop's baseline (Q13). Cluster 12 (l.133): SIP-0081 owns environment profiles. Cluster 14 (l.135): *development profile* keeps one meaning (Q36). Cluster 18 (l.139): game targets.
- Questions: Q5 (l.158), Q6 (159), Q13 (166), Q36 (219), Q46 (243: Switchboard is the one loader for packs), Q48 (245: a game designer would be a new, optional roster identity), Q52 (280), Q55–Q57 (283–285), Q60 (288), Q61 (289), Q68 (305). Intake rows: l.379, l.382, l.383.

## 8. Questions left open
1. Which store is the authority once the file leaves the repository? Capability-Backed Agents §26h question 15 asks it of a pack's configuration (tracked in a repository, a configuration folder, or the database), and says it must be the only one.
2. What does a fresh deployment start with when it carries no file, and what do the tests, the doctor, the post-deploy checks and the bootstrap profiles read in its place?
3. Should a cycle's later runs use the profile as it was at creation, or as the registry has it now? (#3686)
4. Does a Campaign pin its assigned equipment only (SIP-0116 §17l), or its whole composition (Capability-Backed Agents §27f)?
5. Does a profile moved to another deployment keep its id and version, which the ref covers?
6. Do agent instances, their `serves_roles`, skillsets and model-registry entries move with a profile, or must the receiving deployment hold them?
7. Does a profile name a model, or requirements the deployment resolves (§26d, proposed for packs)?
8. Does a provider per member (SIP-0108 §10h) belong in a profile's entry?
9. Does an agent's binding name a skillset by id only (SIP-0116 §5.2), or pin a version or a range (Capability-Backed Agents, open question 13)? Is a pack's suggested binding versioned with the pack (§26h question 16)?
10. Who may write or import a profile? Today it is whoever holds `cycles:write`.
11. Where does a profile's history belong?
12. How do a task type's budget (#3499) and a profile's override combine?
13. Do the comparison and machinery squads (`full-38-atlas`, `solo`, `machinery`) belong to the framework or to a deployment?

## 9. Not verified, and where code and documents disagree

### Not verified
- **The console's form on a deploy.** A test runs its module against the real routes (PR #3685). Nobody has read it in a browser yet.
- **A launch refused on an undeclared model** (§5 item 16) is read, not run.
- **#3593 and #3594 on a deploy.** No recorded live reading was found. PR #3593 says the registry and the file agreed on the deploy that day, so the first start after it would only write each profile's record.
- **A profile edited under a running cycle.** Between a Campaign's cycles, the production deploy's records show none: 177 Campaigns have cycles, and no two cycles of one Campaign hold different refs for the same profile (read 2026-12-22). Inside one cycle nothing records it.
- **That no open issue covers an item** of §5 rests on word searches.

### The document and the code

| the document says | the code does |
|---|---|
| SIP-0075 l.117, l.138, l.505: a cycle keeps a snapshot of the profile from its creation and goes on with it | It keeps the id and the ref, and each run reads the live profile (`run_provisioning.py:121`) |
| SIP-0095 §4 (l.54): preflight reads the snapshot kept with the cycle, "so a concurrent profile edit cannot produce a create/dispatch mismatch" | The same line |
| SIP-0064 §5.4 (l.173-174): every Run MUST reference the ref | `Run` has no such field (`src/squadops/cycles/models.py:658-679`). The Cycle has it, as §10.3 (l.568) says |
| SIP-0075 §5.2 (l.126): "Postgres is authoritative after first seed". `docker-compose.yml:259`: "profiles are data, edited through the API" | A start applies the file's change to a profile nobody edited (#3504), as SIP-0075 §11b now records |
| SIP-0075 §5.3 (l.200) and AC-10 (l.488): an agent id not in the instances file is refused (#3693) | There is no such check (`profile_utils.py:108-166`) |
| SIP-0075 §5.3 (l.175): create may take a `profile_id`. Its plan (l.15) says it may not | The request refuses it (`cycle_schemas.py:182-189`) |
| SIP-0075 §5.5 (l.294-301): a request profile's defaults override a squad profile's overrides | No reader was found. The handlers take the squad's overrides, then the model's entry (`src/squadops/capabilities/handlers/cycle/base.py:582-621`) |
| SIP-0075 §5.6 (l.321-341): the comparison shows each agent's model, from the cycle's snapshot | It shows the profile's id and the request's defaults (`CompareTab.svelte:74-86`, `:173-174`) |
| SIP-0075 §5.2 reads a folder, `config/squad-profiles/`. §5.5.1 lists three override keys | One file, and five keys (`src/squadops/cycles/models.py:336-347`) |
| SIP-0075 l.138: the active profile is the CLI's default. SIP-0110 l.4179 says the same of a cycle that names none | The CLI and the API require an id (§1.4) |
| SIP-0075 l.109 lists clone in the console, and §5.3.1 shows warnings | There is no clone button, and the form doesn't read `warnings` |
| SIP-0069 l.446: setting the active profile is a confirmed command | The Projects plugin confirms. The Squad tab sends it at one click (`SquadProfilesTab.svelte`) |
| SIP-0116 §10: a Campaign pins at its creation | It pins at its first launch, as §17l records |
