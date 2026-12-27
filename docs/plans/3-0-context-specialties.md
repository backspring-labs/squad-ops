# 3.0 context: Specialties outside the repository

**What this is.** Context for the 3.0 plan, written by the development lanes on 2026-12-23 for #3543, as the 2.11 plan's
§11 asks. It says what exists, what constrains it, what works, what is missing and what nobody has decided. It isn't a
design: it recommends nothing, orders nothing and places nothing in a release. The five pillars are a proposal and "not a
ratified scope", and the 3.0 plan is the work of the team that starts that line.

**How it was made.** It was read from the code, the SIPs, the records and the issues at main `0d5bfe029`. Line numbers hold
at that commit: `git show 0d5bfe029:<path>`. Nothing was run unless a line says so. The other four documents and the list
of what 3.0 inherits are in `docs/plans/3-0-context.md`.

**The word.** SIP-0116 §12 (L593) retired "Specialty": "The game SIPs' revision 3 used it for what this SIP puts in
skillsets". SIP-0117 R4.1 (L2965-2980) says what took each part's place. The 2.11 plan (`docs/plans/2-11-0-plan.md:589-592`)
and #3543 still use it for this pillar. The plan adds that "the marketplace stays the longer direction for Specialties, and
isn't required of 3.0" (L592).

**Paths.** A code path with no root is under `src/squadops/`.

**In short:**

1. **"Specialty" is the plan's word, and the code's word is *skillset*:** declarations and text, with no code in it. An
   agent carries one, and a development profile requires it. Three are packaged, all for Roblox.
2. **A cycle keeps what it was created with.** It is refused at creation when its squad lacks a skillset its work
   requires. It stores the full text of the skills it loads, and every task, repair and retry reads that copy. A Campaign
   pins its skillsets at its first launch.
3. **The skillsets are part of every image.** Their place is a constant, a process reads them once, and eleven files of
   the code read them.
4. **What a skillset names is code:** the contracts and modes, the development profiles that require it, and the one
   provider with its worker.
5. **Packs, their loader and their installation are deferred to 3.x,** in Capability-Backed Agents, a proposal whose
   premise is to be corrected before 3.0's plan.
6. **A skill's text is approved by the owner and replayed on the model that will run it, by procedure.** No packaged
   skill records its approval, and a skillset's declared prerequisites are never checked (#3689). Its version follows its
   text only since 2026-12-23 (#3690).

## 1. What exists today

### 1.1 The packaged skillsets

Three, all for platform `roblox`, variant `studio-place`. Each is a directory under `prompts/skillsets/` with a `skillset.yaml` and its skills.

| skillset and version | role and contracts | skills and tools |
|---|---|---|
| `roblox-increment-design`, 2 (`skillset.yaml:3-12`) | strategy: `game.increment_design` | `play-scenario-authoring`; no tool |
| `roblox-luau-dev`, 2 (`skillset.yaml:3-12`) | development: `game.gameplay_implementation` | `luau-gameplay`, `shared/luau-conventions`; no tool |
| `roblox-studio-qa`, 3 (`skillset.yaml:3-26`) | QA: `game.unit_tests` (headless), `game.scenario_verification` (play), `game.place_map` (play) | `luau-test-loader`, `shared/luau-conventions`, `studio-play-scenario`; tools `play_scenario` and `read_place_state` of provider `roblox-studio`, at the `worker` |

- A shared skill lives once, under `prompts/skillsets/_shared/` (`capabilities/skillsets.py:51-52, 122-126`).
- The web stacks have no skillset. Their guidance is in four older prompt routes, which stay until a consolidation proposal (SIP-0116 §7 L447; Q54, L605).

### 1.2 What a skillset may say
- It holds declarations and text, and no code (SIP-0116 §4.2 L293-296).
- Its spec is `squadops.skillset/v1`: id, version, description, roles, platform, prerequisites, capabilities (`capabilities/skillsets.py:43, 60-64`). An unknown field is refused (L267-270).
- A capability names a contract that core declares, with its modes, skills and tools. An undeclared contract is refused (L384-402).
- A tool is a request: `{id, provider, location}`. The location is `agent`, `sandbox` or `worker` (L54, L405-434).
- A skill is a directory with a `SKILL.md` that gives `name` and `description` (L437-462). Every file in it is UTF-8 text (L201-207).
- Front matter may also declare `stops`, `supersedes`, `promoted_from` and `promotion_review` (L452-462, L469-584).
- One resource is read as data: `scenario_vocabulary.json`, what the provider's scenario reader accepts (L55-58, L211-225; SIP-0116 §17g L936-964).

### 1.3 The components

| path | role |
|---|---|
| `prompts/skillsets/` | the packaged catalog |
| `capabilities/skillsets.py` | reads and validates a skillset; holds the catalog for the life of a process (L318-322) |
| `capabilities/capability_contracts.py` | the five contracts (L65-114) and the closed list of six modes (L29-38) |
| `stacks/requirements.py`, `stacks/development_profiles.py` | what a development profile requires |
| `cycles/skillset_coverage.py` | compares what is required with what the routed agents carry |
| `cycles/skillset_record.py`, `cycles/skillset_content.py` | the cycle's record, its kept copy, and which skills a task loads |
| `execution/skill_supply.py`, `capabilities/handlers/skills.py` | hand each dispatch its skills from the kept copy, and render them into the prompt |
| `capabilities/skill_stops.py` | reads a declared stop in a model's answer |
| `capabilities/tool_checks.py`, `ports/tool_authority.py` | whether a requested tool is allowed, and can run now |
| `capabilities/operation_supply.py` | which skillset and which tool run an operation |
| `campaigns/equipment.py` | a Campaign's pinned equipment and its transition |
| `cycles/skillset_replay.py`, `capabilities/handlers/authoring_replay.py`, `memory/skill_replay.py`, `scripts/dev/run_authoring_replay.py` | the skills replay |
| `adapters/remote_execution/game_dev_roblox_studio/` | the one platform provider: runner, authority, vocabulary, harness programs |

### 1.4 How a request flows
1. **Demand.** A development profile declares a platform and, for each responsibility, a skillset, a version constraint, and the contracts and modes needed. An alternative is declared, never inferred (`stacks/requirements.py:31-57`). `game_dev_roblox` is the only profile that requires any (`stacks/development_profiles.py:734-777`). Only an operator names it; no runner derives it (L737-738).
2. **Supply.** Each agent of a squad profile lists the skillset ids it carries (`cycles/models.py:742-746`; `config/squad-profiles.yaml:86-101`). It gives ids, never versions: an agent carries the version the deployment holds (SIP-0116 §5.2 L337-350).
3. **Creation.** Preflight compares the two on the agent that dispatch would route to (`api/routes/cycles/cycles.py:379`; `cycles/skillset_coverage.py:105-225`). It then checks each requested tool's authority and availability (`cycles.py:271-311`; `capabilities/tool_checks.py:69-115, 182-256`). A failure refuses the cycle as coverage, declaration, authorization or availability (`skillset_coverage.py:48-58`).
4. **Record and copy.** Both are written before the cycle is stored (`cycles.py:976-991, 1019`).
5. **Plan gate.** Each task is a base-set type, or a contract and mode the record offers (`cycles/implementation_plan.py:501-560`; `execution/dispatched_flow_executor.py:5734-5740`).
6. **Dispatch.** The runtime puts a task's skills on its envelope at every dispatch, re-dispatch and repair. A repair gets the skills of the step it revises. An operation step gets none, since it calls no model (`execution/skill_supply.py:1-23, 49-64, 95-122`).
7. **Prompt.** The handler renders one section, in the 13 request templates that hold the slot `{{skills_section}}` (`capabilities/handlers/skills.py:18-71`).
8. **Stop.** An answer that is a declared stop ends its task and its run (`capabilities/skill_stops.py:98-156`; SIP-0116 §17o L1246-1336).
9. **Operation.** Plan expansion adds one `qa.run_remote_operation` step per scenario criterion (`cycles/task_plan.py:1607-1666`). The tool is looked up in the deployed catalog by the executor (`dispatched_flow_executor.py:3555`) and again in the QA agent's process (`capabilities/handlers/cycle/run_remote_operation.py:142`). A registered worker runs it.

### 1.5 Configuration, tables, routes, commands and prompt assets
- **Configuration:** `config/squad-profiles.yaml:86-101` (the squad `game-dev-roblox`). The catalog's path is a constant, not a setting (`skillsets.py:47, 308`).
- **Tables:** `cycle_registry.skillset_record` (`infra/migrations/2200_cycle_skillset_record.sql`); the Campaign control log's `equipment_pinned`, `equipment_changed` and `equipment_transition` (`2201_campaign_equipment_operations.sql`); the ending `skill_stopped` (`2202_cycle_ends_skill_stopped.sql`).
- **Vault:** one artifact per cycle, type `skillset_content` (`cycles/skillset_content.py:51-53`).
- **Routes:** squad-profile routes carry `skillsets` (`api/cycle_schemas.py:177, 1034`); a cycle's response carries its record (L907); `POST /api/v1/campaigns/{id}/equipment-transitions` (`api/routes/campaigns/campaigns.py:1080-1126`).
- **CLI:** `squadops scenarios plays check` reads the catalog of the CLI's own install (`cli/commands/scenarios.py:321-338`). **No route or command lists the skillsets a deployment holds:** the readers in 1.6 item 4 are the only ones under `api/` and `cli/`.
- **Prompt assets** (`prompts/request_templates/`): `request.skills_section`, `request.skill`, `request.skill_resource`, `request.skills_stop_exception`, `request.skills_declared_stops`, `request.proposal_stopped_by_skill`.

### 1.6 What assumes the skillsets are packaged in the image
1. **The path.** The catalog is the directory beside the installed `squadops.prompts` package (`skillsets.py:47`).
2. **One reading per process.** The catalog is "fixed for the life of the process" (L318-322).
3. **A copy in every image.** The runtime and agent images each copy `src/` and `adapters/` (`api/runtime/Dockerfile:58-59`; the root's `agents/Dockerfile:129-130`). A wheel carries them as package data (`pyproject.toml:85-92`).
4. **Many readers of that copy:** `api/routes/cycles/cycles.py:278, 379, 983`; `api/routes/campaigns/campaigns.py:1419`; `api/runtime/main.py:1115`; `cli/commands/scenarios.py:325`; `capabilities/handlers/authoring_replay.py:261`; `capabilities/handlers/cycle/run_remote_operation.py:142`; `execution/product_acceptance.py:320`; `execution/place_map_read.py:86`; `execution/size_preflight.py:301`; `execution/dispatched_flow_executor.py:3555`; `cycles/task_plan.py:1632`.
5. **One bad skillset fails the whole catalog** (`skillsets.py:300-315`). The runtime reads the catalog as it starts (`api/runtime/main.py:887, 1093, 1105-1116`) and at every cycle creation, whatever the profile (`cycles.py:379`).
6. **Two images must agree.** An agent authors from the skills on its envelope and reads none from its own tree (`execution/skill_supply.py:3-5`). But an operation is refused when the QA agent's own catalog doesn't hold the digest the record names (`capabilities/operation_supply.py:134-149`).
7. **A skillset's directory isn't complete alone.** A shared skill is resolved at `<root>/_shared/<skill>` (`skillsets.py:122-126`). SIP-0116 §4.1 says a pack carries a copy (L278-279).
8. **Core declares what a skillset names:** contracts and modes (`capability_contracts.py:29-38, 65-114`), task types (`tasks/task_types.py:216-226`), the base set (`tasks/base_set.py:17-28`), and one game contract by name (`MAP_CONTRACT`, `operation_supply.py:30`).
9. **Development profiles are code:** a Python dictionary (`stacks/development_profiles.py:221`). A required skillset the deployment lacks is refused as "unknown to this deployment" (`skillset_coverage.py:258-260`).
10. **Providers are found inside the repository,** by scanning the subpackages of `adapters.remote_execution` for a runner and an authority (`adapters/remote_execution/factory.py:99-172`). A worker's tool with no registered authority is refused (`tool_checks.py:94-104`).
11. **The worker is one more install:** its service runs the package from a checkout on its own machine (`remote_execution/host_service.py:121-137`; `scripts/dev/worker_service.py:99`).
12. **The vocabulary has three copies:** two in skills, one in the provider, held equal by a unit test (`tests/unit/capabilities/test_roblox_skillsets.py:49-71`). The provider reads a scenario under its own copy and refuses one it can't read (`remote_execution/scenario.py:365-385`). It records that copy's digest (`runner.py:336, 391` in its package). No code was found that compares the digest with the cycle's kept copy.
13. **A held-out play reads the whole catalog.** It has no cycle, so its operation is the one play-mode operation contract the deployment holds (`operation_supply.py:91-112`; SIP-0113 §10ak L3063-3064). More than one supplier is refused (`operation_supply.py:82-87`; `scenarios/held_out_evaluations.py:246-249`).
14. **The replay reads one tree's skills:** the image's own, or those of a committed checkout laid beside it (SIP-0116 §17p, §17af; `capabilities/handlers/authoring_replay.py`). It scans a fixed path of that tree for product facts (`scripts/dev/run_authoring_replay.py:424-426`).
15. **The prompt registry doesn't serve skills.** Fragments and request templates can come from Langfuse (`ports/prompts/asset_source.py:36-57`; `config/schema.py:1100`; SIP-0084). The port has no call for a skill, and the upload reads fragments and templates only (`scripts/maintainer/upload_prompts_to_langfuse.py:250-252`). The image's prompt stamp covers fragments only (`prompts/fragment_stamp.py:11-17, 35-36`).
16. **Tests hold a skill's words to core's code in one tree:** the strategy skill quotes a gap's sentence as the derivation writes it (`tests/unit/projects/test_profile_derivation_luau.py:211-228`), its examples pass the proposal's checks (`test_roblox_skillsets.py:133`), and the QA skill's example is one the reader credits (`tests/unit/cycles/test_added_module_test_luau.py:99-111`). The isolation test computes the catalog's place relative to the repository (`tests/unit/architecture/test_platform_isolation.py:35`).

### 1.7 What is bound to a digest or a version

| what | bound by | where |
|---|---|---|
| a skillset | an integer `version`, and a sha256 over its spec and its skills' digests. `prompts/skillsets/versions.yaml` lists the two together, and a test refuses a text that changed under a listed version (#3690) | `skillsets.py:239, 277-280` |
| a skill, and each of its files | sha256 | `skillsets.py:129-150, 208` |
| a requirement | an exact version or a minimum. It reads the version, never the digest | `stacks/requirements.py:19-20, 60-76`; `skillset_coverage.py:222` |
| a cycle's record | a sha256 over its canonical JSON | `cycles/skillset_record.py:39-44` |
| the kept copy | each skill's digest, held to the record before anything is loaded | `cycles/skillset_content.py:209-249` |
| a Campaign's equipment | one digest over base set, requirements, assignment, offered contracts and content | `campaigns/equipment.py:42, 68-69` |
| the development profile | a 16-character fingerprint that covers its prompt assets by name, not by content | `development_profiles.py:929-941`; SIP-0116 §17a (L699-706) |
| the squad | a roster hash that covers skillset ids where an agent declares any | `cycles/lifecycle.py:534-555` |
| a replay | the cases file's text and each case's skillset, in the experiment's manifest | SIP-0116 §17p (L1369-1371) |

### 1.8 Who approves a skill's text today
- **The rule (Q47):** a frontier model drafts, the owner approves, and each skill is replay-tested on the models that will run it before it's used (SIP-0116 §7 L445-446; `sips/PORTFOLIO.md:244`).
- **In practice:** the owner approved the first drafts on 2026-11-15 (SIP-0116 §17r L1547; PR #3105) and some later edits by name (§17o L1335-1336; SIP-0118 R5.12 L635). Other revisions, and the reading that the three skillsets passed, were a development lane's under that approval or an adopted plan (§17r L1541-1543; §17s L1595-1596; §17t L1651-1653; §17ae L2142-2143; SIP-0118 R5.8 L470-472).
- **Replay and merge.** A changed text owes a replay before it merges (§17ad L2072-2073). The first revisions were merged, then replayed on the deploy that held them (§17s L1547; §17t L1600). The strategy skill's additions of 2026-11-30 (PRs #3360, #3364, #3367) name no replay. No workflow under `.github/workflows/`, nor `scripts/dev/check_pr_closure.sh`, mentions a skill.
- **No packaged skill records its approval.** The five front matters hold a name, a description and, on two, `stops`. The loader requires a review record (`approved_by`, `approved_at`, `replay_check`, `generalization`, `distribution`) only for a skill promoted from lessons (`skillsets.py:592-630`; SIP-0116 §17j L1065-1076).
- **The model is told each skill was "approved by the project's owner"** (`prompts/request_templates/request.skills_section.md:14`).

### 1.9 What a cycle keeps, so a later change can't alter it
- **The record:** base set, squad id and roster hash, development profile with its origin and fingerprint, requirements, assignment (agent, skillset, version, digest), offered contracts, and each kept skill's digests (`cycles/skillset_record.py:62-107`). It is written once, at creation.
- **The copy:** the full text of every skill of each assigned skillset, and which skills each capability loads (`cycles/skillset_content.py:88-133`). Every task, repair, retry and resume loads from it. A copy that differs from the record is refused, and the tree is never read in its place (L1-14).
- **A Campaign** pins the equipment of its first launch. A later difference refuses the launch until the owner records a transition (`api/campaign_launch.py:264-317`; SIP-0116 §17l L1102-1157).
- **Not kept:** handler and adapter code (SIP-0116 §10 L531-533), and the tool a skillset requests (`operation_supply.py:11-13`). So a redeploy that edits only a skill refuses a paused cycle's operation (SIP-0116 §17f L925-928; `operation_supply.py:144-149`).

### 1.10 The skills replay
- It takes a captured task from the deploy's database and authors it twice in the role's running container: without skills, and with the packaged skills of the image or of a checkout (SIP-0116 §17p L1346-1367; §17ac L1995-2015; §17af).
- Cases are files under `scripts/dev/skill_replay_cases/`. A case that names a private product is held outside the repository (§17ab L1952-1959).
- The rule used so far: a skillset passes when each of its cases is met in at least two of three generations (§17r L1476-1478).
- The runner refuses a skill or a public cases file that carries a fact of the product's checkout (§17ab L1961-1968; §17ad L2045-2046).
- `studio-play-scenario` is loaded only by the play operation, which runs no model, so no replay reaches it (SIP-0118 R5.10 L504-505).
- Records go to `var/replays/<experiment>/` on the box that ran it (§17p L1361-1363).

## 2. Constraints

### Rules that tests enforce
- **A platform's name stays in named places:** `tests/unit/architecture/test_platform_isolation.py` (L27-40). The provider imports core only from a list (L46-61), called there the first draft of the interface a pack's provider will be written against (L7-9).
- **The spec and the catalog:** `tests/unit/capabilities/test_skillset_spec.py` (:125 any content change moves the digest, :157 a file that isn't text is refused, :307 one invalid skillset fails the catalog, :316 one profile requires skillsets).
- **The packaged content:** `test_roblox_skillsets.py` (:44, :128; :234 the profile differs from the neutral one only in name, platform and requirements; :256 the squad covers it).
- **The kept copy:** `tests/unit/cycles/test_skillset_content.py` (:174 a redeploy that revises a skill doesn't reach a created cycle).
- **Coverage, record, gate and dispatch:** in `tests/unit/cycles/`, `test_skillset_coverage.py`, `test_skillset_record.py`, `test_plan_offered_contracts.py`, `test_agent_skillsets_field.py` and `test_skill_supply.py`.
- **Tools and the Campaign's pin:** `tests/unit/api/test_tool_preflight.py`, `tests/unit/capabilities/test_operation_supply.py`, `tests/unit/campaigns/test_campaign_equipment_pin.py`, `tests/unit/api/test_equipment_transition_route.py`.
- **Development profiles stay data:** `squadops.stacks` imports neither `squadops.capabilities` nor `squadops.cycles` (`tests/unit/architecture/test_package_import_direction.py`; SIP-0116 §14 L637-639).

### Decisions the owner has ruled (Q47 is in 1.8)
- **Q5, Q23** (`sips/PORTFOLIO.md:158, 177`): Capability-Backed Agents is 3.x, "its premise corrected before 3.0's plan". It takes a package other than `squadops.capabilities`, and "packs never bind into the task-type registry".
- **Q46** (`sips/PORTFOLIO.md:243, 247-249`): Switchboard, a peer library, is the loader for packs; deferred, not reversed.
- **Q52, Q56, Q58, Q60** (SIP-0116 L603, L607, L609, L611): the development profile declares what is required, agents declare what they carry, the operator selects the squad, and nothing recruits one. A profile with requirements is selected only explicitly.
- **Q55** (L606): a change to a Campaign's assigned equipment needs a recorded transition.
- **Q59, Q62** (L610, L613): the handler invokes a tool, and a skillset grants no permission. Two required skillsets that add to one capability are refused, with no resolver in 2.x.
- **Q61** (L612) and **Q68** (`sips/PORTFOLIO.md:305`): skillset directories live at `src/squadops/prompts/skillsets/<id>/`, and ids put the platform first.
- **Q65** (L616): a lesson reaches other projects by owner-reviewed, replay-tested promotion into a skill.
- **Q66** (L617): a skillset specializes engine-neutral contracts. A new platform adds skillsets and a provider, never a core task type.
- **A skill mentions no specific game's details** (2026-12-06; SIP-0116 §17ad L2043, L2080).
- **The earlier triggers for plugin machinery are retired.** Packaging is Capability-Backed Agents', in 3.x (SIP-0117 R4.1 L2980; SIP-0118 R4.4 L1405-1407).
- **A pack** (Capability-Backed Agents §21, L331-385): code runs only against a narrow versioned interface; declarations are data the host validates without running pack code; an interface mismatch is refused at preflight; first-party packs only, with hostile-code isolation a named non-goal that no design may foreclose. The SIP itself is still proposed. It also writes that installing a pack grants nothing and binds nothing (§7 L134, §22 L389, §26a L520-535).

## 3. Dependencies

**This pillar depends on:**
- squad profiles (SIP-0075) and development profiles (SIP-0072), which hold supply and demand;
- `TaskType`, the handler registry and the correction path, which contracts and repairs run on (SIP-0116 §6, §7.1 L449-469);
- remote execution: the worker registry, the provider and its authority (SIP-0117; `adapters/remote_execution/factory.py:99-172`);
- the artifact vault and Postgres, for the copy and the record (1.5), and the prompt renderer, its templates and the prompt budget (SIP-0116 §7 L439-444);
- the model a skill was replayed on: replays v1 to v3 ran on `qwen3.8-27b-tf-nvfp4` (SIP-0116 L1476, L1552, L1605).

**These depend on it:**
- cycle creation, the plan gate, plan expansion and every authoring dispatch (1.4);
- Campaign creation, launch and size preflight, and a Campaign's handling of a stopped or tool-less cycle (SIP-0109 §24dv, §24dz, §24ed, §24ev, §24ew; SIP-0116 §17l, §17m);
- the proposal's scenario check, which reads the vocabulary from the kept copy (`execution/product_proposal.py:215-240`);
- held-out plays and product acceptance (SIP-0113 §10ak; `execution/product_acceptance.py:320`);
- memory recall: a skill can supersede a lesson, and a lesson records the skills it was learned under (SIP-0116 §17i, §17j);
- the deploy's loaded checks (`scripts/dev/loaded_checks.yaml:2625-2661, 2899-2908`; `loaded_checks.d/3240.yaml`, `3535.yaml`).

## 4. What works today, with its evidence
- **All six phases of SIP-0116 shipped in 2.8.0** (its ledger, L130-151).
- **The three skillsets passed the replay** `roblox-skills-v3` on 2026-11-17, by a rule stated before the first run (§17t L1598-1619). The first replay had failed all three, each on its stop case (§17r L1492).
- **The first cycle under the profile** (`cyc_33b04e40d806`) was accepted with all three skillsets assigned, and its plan passed the gate. A cycle on another stack was offered `base@1` and no skill content (SIP-0118 R5.5 L219-229).
- **A counted run held:** Campaign `cmp_7ec826c9ec22`, 2026-11-18, two increments accepted, each proved in a play session. The record calls it "one run, not a rate", and the squad's fourth attempt at those items (`docs/plans/verification-sets/2-8-0-demonstration-record.md:7, 12-14`). Skills loading in live runs is read in `2-8-0-demonstration-preregistration.md:563, 578`.
- **A declared stop is followed:** 5 of 5 generations on each of two cases (SIP-0116 §17aa L1928-1940).
- **The latest replay,** `roblox-skills-v8-general-8fac` (2026-12-07 to 12-08): every case met in the previous replay is still met. Of thirteen cases, two were met in neither and one couldn't be authored (§17ae L2100-2128).
- **What the evidence doesn't show:** whether a skill makes the squad better (§17p L1401-1404); that the skills work on another game, since "every capture is the same product's" (§17ae L2133); any platform but Roblox (SIP-0116 §15 L655). Release 2.10, a supervised Campaign on this stack, shipped "with its claim not met" (`docs/ROADMAP.md:1228`).

## 5. Known deficiencies

**Open issues:**
- **#3474** The Luau runner contract names what a runner prints, not what a spec is given, so the QA skill teaches one product's test functions.
- **#3462** A client criterion kind, so something asks a test task for a client spec (deferred to 3.0).
- **#3477** Outcome Evaluation has no surface kind for a played product in the suite model (deferred to 3.0).
- A place map carries each text label's value at each state (#3480, delivered). **#3444** The squad drafts a place's states, and the owner approves them at a gate. A skill can now hold a proposal to every sentence of its backlog item (#3482, SIP-0116 §17ag).
- **#3471** A private product's names in the tracked tree. A release cut looks for them since PR #3677, and three rulings are the owner's. **#3464** The `dev-pc` bootstrap profile declares Lune.

**Left out by SIP-0116 (§11 L564-571, §15 L641-656):** pack discovery, loading, installation and packaging; the interface for shipped pack code; recruitment and routing by skillset; the general permission model; console views; any implementation for another engine.

**Ledger rows unplaced or deferred:** Unity as the second engine (SIP-0118 F6, L93); Godot, Unity and the multi-engine benchmark (SIP-0117 G-1, U-1, B-1, L215-217); the client criterion kind (SIP-0118 L96).

**Said to be missing elsewhere:**
- The planner isn't shown the offered contracts; the fragment waits for the first contract a planner must name (SIP-0116 §17k L1082-1099).
- The console's profile form shows an agent's skillsets and doesn't edit them (SIP-0075 §11a L535; PR #3685).
- A stop is the model's to follow, and one answer in six went past it (SIP-0116 §17t L1625-1632).
- The product-facts check doesn't run in CI, which has no product checkout (§17ad L2072).
- A stack is "still registered in-tree, not loaded as a pack" (SIP-0105 L249).

## 6. The SIPs and their ledger rows

| SIP | status | rows this pillar touches |
|---|---|---|
| 0116 Agent Skillsets | implemented, 2.8.0 | all rows shipped (L130-151) |
| 0117 Game Development Platform | accepted | shipped: 2a to 2e, the frozen scenario, the place map; dropped: the plugin foundation (L172); unplaced: G-1, U-1, B-1, and the rest of the Studio worker's lifecycle (#3533; ruled 2026-12-24); placed in 2.11: #3535 |
| 0118 Game Development Capability | accepted | shipped: 2a, 2f, 2g, phase 3 (L86-91); dropped: F1, F2 and F3 as packs (L83-85); unplaced: F6 (L93); placed: #3464 (L95); deferred to 3.x: #3462 (L96) |
| Capability-Backed Agents | proposed, deferred to 3.x (L27-31) | packs, loader, interface, lifecycle; its §21 and §27 were split into SIP-0116 (§28 L752-794) |
| 0105 Stack Blueprint Contract | accepted | "packs / plugin loading" dropped, moved to a successor SIP that isn't drafted (L38, L770) |
| 0072, 0075 | implemented | amended with the profile's `platform` and `requires` (0072 §10c L603-615) and the agent's `skillsets` (0075 §11a L525-538) |
| 0084 Prompt registry | implemented | the port that serves fragments and templates, and no skill |
| 0109, 0112, 0113 | accepted | 0109 §24dv, §24dz, §24ed, §24ev; 0112 H.26; 0113 §10ak and #3477's row (L111) |
| Skill Layer for Capabilities | deprecated | absorbed into Capability-Backed Agents §21 (`sips/PORTFOLIO.md:111`) |

## 7. Overlaps, as `sips/PORTFOLIO.md` records them
- **Cluster 19, what each agent is equipped with (L140).** SIP-0116 owns the spec, the contracts, the modes, the comparison, the base set and the record. SIP-0072 holds requirements, SIP-0075 supply, SIP-0112 the profile's selection, SIP-0110 where a lesson applies. "Packaging stays in 3.x, where a capability pack carries skillset directories and the same check applies".
- **Cluster 18, game targets and remote execution (L139).** SIP-0117 keeps the providers, operations, readers and worker registry. SIP-0118 keeps the game contracts and the Roblox skillsets' content.
- **Cluster 8, the agent model, runtime and duty (L129).** Capability-Backed Agents is a member.
- **Rows:** SIP-0105 (L45, packs to a successor), Capability-Backed Agents (L92), SIP-0116 (L53, L93), SIP-0117 (L54), SIP-0118 (L55). **Questions:** Q5, Q23, Q45 to Q48, Q51, Q52 to Q67, Q68 (L158, L177, L242-249, L259, L274-295, L305). The structure audit's conflict on the word *capability* is at L350.
- **No row names this pillar.** The 2.11 plan asks for each pillar's intake check when its context is written (`docs/plans/2-11-0-plan.md:598`).

## 8. Questions left open

**Raised by Capability-Backed Agents (§20 L261-289, §26h L657-666):**
1. What format does a pack's manifest take, and how is a pack discovered? Switchboard is named as presumptive. (Q2, Q3)
2. Which missing-context cases block, and which warn? (Q6)
3. Does a pack declare a required model class, or is model fit advisory? (Q12)
4. Is a binding pinned to an exact version or to a range, and is a pack's suggested binding versioned with the pack? (Q13, Q16)
5. Where does a pack's configuration live? (Q15)

**Not answered by any document read:**

6. Which parts leave the repository: skillsets alone, or also contracts, development profiles, squad profiles, providers and worker programs? SIP-0116 §4.3 (L298-303) names discovery, installation, versioning and providers. Capability-Backed Agents §28 (L769-770) adds contracts. Neither places the development profile, or says whether the three packaged skillsets move out or stay.
7. Does a development profile that requires skillsets travel in a capability pack, or in the stack pack of SIP-0105's undrafted successor?
8. Who approves the text of a skillset kept elsewhere, and where is the approval recorded?
9. Is `version` or the digest what a requirement relies on? In this repository the version has followed the text since #3690. A skillset kept outside it has no such test, and an older version here named several texts.
10. How does a skillset that isn't in the image reach every process that reads the catalog (1.6 items 4, 6 and 11)?
11. What happens to a paused cycle or a running Campaign when the deployment no longer holds the recorded digest?
12. Which operation does a held-out play run under when a deployment holds two platforms?
13. How is a skillset outside the image replayed, and on whose captures when the product is another one?
14. How are a shared skill and the vocabulary's copies kept equal across repositories?
15. Does the first-party-only trust scope hold for 3.0?
16. When is Capability-Backed Agents' premise corrected, as its header asks before 3.0's plan (L27-31)?

## 9. Not verified, and where code and documents disagree

**Read from the code, not run:** that an invalid packaged skillset would stop the runtime API's start (1.6 item 5), and that a second platform's play skillset would leave held-out plays with no operation (1.6 item 13).
**Not confirmed:** the replays' and Campaigns' results are read from the SIPs and the records, not from the stored evidence.

**Disagreements:**
- **Version (#3690).** SIP-0116 §4.1 (L268): any change to the spec or its skills increments `version`. `roblox-increment-design` was version 1 through nine changes to its files, until #3482 made it 2. `roblox-luau-dev` was still 1 after three, and `roblox-studio-qa` moved once, to 2, and its text changed after that. Since #3690 the three are at 2, 2 and 3, and a test ties each version to its digest. An earlier version named several texts, and only a cycle's record, which holds the digest, tells them apart.
- **Prerequisites (#3689).** §4.1 (L272): checked at creation as availability. The code parses the field (`skillsets.py:190, 339-354`) and nothing else reads it. Only tools are checked. SIP-0117 R4.2 (L2988) says the QA skillset lists two providers there; its `skillset.yaml:8-12` lists one, and says why.
- **Description.** §4.1 (L269): shown in records. The record doesn't hold it (`cycles/skillset_record.py:84-105`).
- **SIP-0116's ledger** ends at 2.8.0 (L130), and its later amendments, §17y on (L1794), have no row.
- **Superseded text.** SIP-0116 §17q (L1438) and SIP-0118 R4.1 (L1310) require QA skillset version 1 or later. The profile requires `>=2` since SIP-0118 R5.9 (L479-480; `development_profiles.py:766-767`).
- **No mention.** SIP-0110 says nothing of skillsets, though SIP-0116 §10a, §17i and §17j changed recall and what a lesson records.
