---
sip_uid: '17942318023754850'
title: Agent Skillsets
status: implemented
author: Jason Ladd
created_at: '2026-11-09T00:00:00Z'
sip_number: 116
updated_at: '2026-11-18T22:56:41.151631Z'
---
# SIP-0116: Agent Skillsets

## The work declares the skillsets it requires, the squad's agents declare the skillsets they carry, and cycle preflight compares the two

**Status:** **Accepted (2026-11-09):** the owner, "accept Agent Skillsets, Q67 add headless". Proposed the same day.
Revision 2 applied the owner's outside review, whose answers to Q52–Q65 the owner ruled ("make the revision and yes
they can be rulings"); revision 3 applied the review's refinement on specialization (Q66). **Building:** the phases may
be built in a MacBook worktree during 2.7, as the 2.7 plan's §5a records (the owner's D6 ruling on PR #2972,
2026-11-08). Nothing merges until 2.8 opens and its plan places them.
**Revision:** 3
**Target:** shipped in 2.8.0, all six phases, with every existing stack's cycles unchanged (the 2.8.0 cut's shakeout pair).
**Authors:** Jason Ladd (Backspring Labs / SquadOps)
**Split from:** Capability-Backed Agents (proposed, deferred to 3.x), as the first of the bounded SIPs its §17 plans.
This SIP takes that SIP's four layers (its §21) and its assembly rules (its §27) into 2.x, restated against the
Project, the stack and the squad. Everything else in it stays in 3.x (§11). Section numbers 21 and 27 (and §27a–§27f)
refer to that SIP, which records the split in its §28.
**The owner's direction (2026-11-09):**
- "agree, pull it forward and draft the assembly SIP";
- agents are the ones equipped, and a squad profile is an assembly of agents; the agent's equipment is a *skillset*;
- "for an agent and a skillset, I'd need a spec that could be distributed in the capability pack";
- a *playbook* is what a squad follows, so the word is kept for that;
- lessons are valuable "even across projects of the same stack or skillset".

**Builds on:** SIP-0072 (development profiles), SIP-0075 (squad profiles and their API), SIP-0105 (the stack contract
and its governance), SIP-0112 (the Project and its Development Configuration), SIP-0095 (cycle-create preflight),
SIP-0109 (Campaign policy), SIP-0110 (lessons, instructions, snapshot binding and re-binding), and the task-type rules
of #559.
**First consumer:** the game-dev-roblox plan (PR #2972) and the Game Development Platform SIP (PR #2405). Their
revision 3 calls what this SIP describes a *specialty* and its content *playbooks*; their revision 4 uses skillsets
and skills instead.

## Revision log

- **Revision 1** (2026-11-09): the first draft. The stack's development profile assigned skillsets to roles, which
  equipped every agent in those roles.
- **Revision 2** (2026-11-09): the owner's outside review (on revision 1 at `8dcc547f`), applied in full, with five
  refinements the owner ruled with it:
  - **requirements and supply are separate.** The development profile declares what the work requires; the squad
    profile declares what each agent carries; preflight compares them. Selecting a stack equips no one (§5);
  - **unmet requirements are a cycle-preflight refusal,** naming the squad, the skillset and the responsibility (§9);
  - **the agent the work routes to is the one checked,** and agents may declare skillsets individually (§5.3);
  - **the base set is explicit,** so registering a new handler enables nothing for existing stacks (§6);
  - **the record holds the requirements, the supply, the assignment, the base set and the content digests,** with
    canonical hashing (§10);
  - **the binding holds through repair, retry and resume:** skill content is kept with the cycle (§10);
  - **skills follow the correction path** through the existing repair lineage (§7.1);
  - **runners don't establish engine requirements** (Q58), and §2 now describes today's selection in full;
  - **coverage, authorization and availability are three outcomes** (§8, §9);
  - **prompt budgeting, precedence and lesson handling are complete before activation** (§7, §10a);
  - **the phases separate inert metadata from activation** (§14);
  - the refinements: supply names skillset ids and requirements may constrain versions (Q52); an overlap is refused
    rather than resolved (Q62); repair reuses `repairs_revising` (§7.1); content is kept rather than refused (Q55); the
    roster hash covers declared ids and omits an empty field (Q57).
- **Revision 3** (2026-11-09): the review's refinement on specialization, at the owner's direction ("one more bit of
  feedback coming in to incorporate"):
  - **a skillset specializes engine-neutral capability contracts for a platform.** A contract says what the work is and
    what it must produce; a skillset supplies its skills, prerequisites, tools and verification procedures for one
    platform and variant (§3, §4, §6.1). A new platform adds skillsets and a provider, never a core task type (Q66);
  - **verification modes are distinct and declared,** and supporting one never implies another (§6.2);
  - **a requirement names a concrete skillset,** with its contract, platform and mode checked for consistency, and any
    alternative declared explicitly (§5.1);
  - **a paper compatibility matrix** across Roblox, Unity, Minecraft (Java Edition with GeyserMC) and The Sandbox
    (Sandbox Studio) checks that each platform is declarations plus a provider behind an adapter (Appendix A);
  - with four adjustments proposed to the owner in reply: the contract is defined beside the task type, the three
    existing planned types are their own contracts, contracts live in `squadops.capabilities`, and shared skills are
    included by reference. One addition, a `headless` mode, was ruled at acceptance (Q67).
- **Accepted** (2026-11-09), with Q67 ruled: add the `headless` mode.

---

## Intake check (2026-11-09; revision 2 the same day)

Checked against `sips/PORTFOLIO.md`: every live SIP, plan placement and recorded idea.

- **The split it comes from: Capability-Backed Agents.** Its §21 (identity, capability, skill, tool) and §27 (the
  assembly rules) move here for 2.x. That SIP records the split in its §28. Its pack loading and packaging,
  Switchboard, the interface for shipped pack code, dynamic recruitment, working sets, memory, the evidence ledger,
  the design pack and its console views stay in 3.x. **Q51** (PR #2841's question: whether Capability-Backed Agents
  takes an amendment now that the game work builds none of its mechanism) is re-ruled by this split: it takes one.
- **What a capability pack will carry.** Capability-Backed Agents §7 lists a pack's manifest: capability modules,
  binding contracts, capability-skill contracts, tool requirements. A skillset spec (§4) is the part of that manifest
  2.x needs, in a format the pack carries unchanged. In 3.x packs add definitions, content and execution providers;
  the coverage check of this SIP continues to apply to them. Its §9 named the adopted `SKILL.md` bundles "skill packs
  / playbooks"; here they are *skills* inside a skillset, and *playbook* is kept for a squad's procedure.
- **Overlaps, each with its boundary:**
  - **SIP-0075, squad profiles.** An agent entry gains a `skillsets` field (§5.2), which its API and console carry.
    The roster hash covers it (Q57).
  - **SIP-0072, development profiles** (implemented). A development profile gains a `requires` field (§5.1). The PR
    that adds it carries SIP-0072's amendment (CLAUDE.md step 5a).
  - **The Game Development Platform SIP (PR #2405).** Its engine operations, providers and result readers stay behind
    adapters. Its operation ids become a provider's implementations of engine-neutral capability contracts, each with
    a verification mode (§6.1, §6.2). Its revision 4 applies this.
  - **SIP-0105, the stack contract.** Its governance applies to the new fields: what a missing field means is stated,
    and a field is added only by a SIP. Its ledger moved stack packs and plugin loading "to a successor SIP, not yet
    drafted". This SIP builds no packaging or loading.
  - **SIP-0112, the Project.** It owns the Development Configuration and how a repository-backed product's development
    profile is selected (H.26). A profile with engine requirements is selected only by explicit, validated
    configuration (Q58); which field carries that for a Campaign is settled with SIP-0112.
  - **SIP-0095, cycle-create preflight.** Extended with coverage, authorization and availability outcomes (§9).
  - **SIP-0092 and SIP-0093, the implementation plan and its authoring.** The planner's offered task types become the
    base set plus what the required skillsets serve (§6).
  - **SIP-0109, Campaign policy.** A Campaign pins its skillset record, beside the stack and squad profile it pins
    today (§10).
  - **SIP-0110, Cross-Cycle Memory.** It owns where a lesson applies and the prompt's precedence; skills take a slot
    in that order (§7). Repair lineage reuses its rule for task instructions (§7.1). This SIP supplies the stack a
    repository-backed cycle recalls under, records each lesson as supplied, omitted or flagged, and routes lessons to
    other projects by promotion into skills (§10a). A lesson pool shared across projects would be its amendment.
  - **SIP-0112's size preflight (H.21) and the dispatch-time prompt budget.** Both count the skills a task loads
    before lessons are given space (§7).
  - **#559's task-type rules.** Capabilities stay `TaskType` members, and planning reads a property, never a type's
    identity (§6).
- **A conflict, resolved by the owner's direction:** the game SIPs' revision 3 (PRs #2405 and #2841) puts a
  `specialties` field on the squad profile and a specialty digest into the roster's snapshot hash. This SIP puts
  requirements on the development profile, supply on the agents, and the binding in a separate record (§5, §10). The
  owner directed the game work onto this SIP on 2026-11-09, and those documents' revision 4 applies it.
- **Placement.** The 2.7 plan expects `tasks/task_types.py`, `orchestration/handler_registry.py`,
  `bootstrap/handlers.py` and the profile snapshot hash unchanged (its §5, with the game-dev-roblox plan). This SIP
  changes the first and the last, so it builds in 2.8 at the earliest.
- **Questions:** Q52–Q67, ruled 2026-11-09 (§13 and the portfolio).

## Delivery ledger (current as of 2026-11-18, the 2.8.0 cut)

| part | status | where |
|---|---|---|
| Phase 1: declarations and the record, inert: the skillset spec and its validation, the capability contracts and the mode list, the agents' `skillsets` field, the profiles' `platform` and `requires` fields, the explicit base set, the versioned record with canonical hashing (§14) | **shipped** | 2.8 (PR #3013, closing #3011) |
| Phase 2: coverage: the preflight refusals and consistency checks, the plan-gate check on the routed agent, the `plannable` property and the offered set (§5.1, §6, §9) | **shipped** | 2.8 (PR #3015, closing #3014) |
| Phase 3, part 1: skills, kept: the catalog holds each skill's text, a cycle keeps a checked copy of the skills its work requires, the record names them by digest, and which skills a task loads is decided from the record and the copy (§7, §10, §17e) | **shipped** | 2.8 (PR #3032; #3028 tracks part 2) |
| Phase 3, part 2: skills, loaded: a task is handed its skills from the kept copy at dispatch, a repair loads the skills of the step it revises, the prompt budget counts them, and where they render (§7, §7.1, §17e) | **shipped** | 2.8 (PR #3033, closing #3028) |
| Phase 4, part 1: tools, checked at creation: the authorization outcome against each provider's registered authority (`ToolAuthorityPort`), and the availability outcome against the worker registry and the sandbox client (§8, §9, §17h) | **shipped** | 2.8 (PR #3077; #3036 tracks part 2) |
| Phase 4, part 2: availability checked again when an operation task is dispatched, its ending classified `worker_unavailable` (§8, §17h) | **shipped** | 2.8 (PR #3078, closing #3036) |
| Phase 5, part 1: the Campaign's pinned equipment, a changed one refused at launch with its parts named, and the owner's recorded transition (§10, §17l) | **shipped** | 2.8 (PR #3095; #3037 tracks part 2) |
| Phase 5, part 2: size preflight counts the skills a Campaign's start would assign (§17f point 6, §17l, §17m) | **shipped** | 2.8 (PR #3104, closing #3037) |
| Phase 6, part 1: lessons, the recall identity and declared supersession: a repository-backed cycle recalls under its pinned development profile and records the identity it used, and a lesson a loaded skill supersedes is omitted with its reason (§10a, §17i) | **shipped** | 2.8 (PR #3079; #3038 tracks part 2) |
| Phase 6, part 2: lessons flagged when learned under an earlier version of a skill the task loads, and the promotion review (§10a, §17i, §17j) | **shipped** | 2.8 (PR #3083, closing #3038) |
| A skill's stops: declared in its front matter, read from every authoring answer, and a stopped task ending its run as `skill_stopped` with the stop carried (§17o). The Campaign's handling of that ending is SIP-0109's | **shipped** | 2.8 (PR #3132; #3041 tracks the Roblox squad's rest) |
| The skills replay: a `skills` arm on the authoring replay, the equipment built as a cycle builds it, swapped cases, and each answer judged by its case's declared stop, acceptance, emitted files, scenario criterion and passing specs; the nine Roblox cases (§17p). Its run on the Spark's models is #3041's | **shipped** | 2.8 (PR #3141; #3041 tracks the Roblox squad's rest) |
| The first skills replay read (`roblox-skills-v1`: every ordinary case passed, each skillset failed on its stop case), the three skills' stops revised for `roblox-skills@2`, and a suite left to the product's runner judged by that runner (§17r) | **shipped** | 2.8 (PR #3151, closing #3150; #3041 tracks the second replay) |
| The second skills replay read (`roblox-skills-v2`: `roblox-luau-dev` and `roblox-studio-qa` admitted, `roblox-increment-design` failing on one case), and the strategy skill told which scenarios a disclosed gap means (§17s) | **shipped** | 2.8 (PR #3153; #3041 tracks the third replay) |
| The third skills replay read (`roblox-skills-v3`: all three skillsets pass, one stop overridden in one answer of three), and the `game_dev_roblox` profile registered on it (§17t, §17q) | **shipped** | 2.8 (PR #3145; #3041 tracks the first cycle under the profile, #3154 the stop's recorded line, #3155 the reserved paths) |
| A stop is read from the model's own line, and a line the skill itself shows is passed over (§17u) | **shipped** | 2.8 (PR #3156, closing #3154) |
| A worker's tool is available only on a runtime that binds remote execution, at creation and at dispatch (§17w) | **shipped** | 2.8 (PR #3162, closing #3159) |
| A provider's authority is asked about the squad's footprint, without the scenario declarations the framework writes (§17x) | **shipped** | 2.8 (PR #3175, closing #3173) |

**What closes this SIP:** phases 1–6 shipped, with the first consumer's stack (Roblox) switched on and every existing
stack's cycles unchanged.

---

## 1. Summary

A squad profile is an assembly of agents: who they are, their roles and their models. This SIP adds **skillsets**: a
skillset is a spec binding capabilities, the skills an agent loads for them, and the tools they may call.

1. **The work requires; the squad supplies; preflight compares.** A development profile declares the skillsets its
   work requires, for each responsibility. A squad profile declares the skillsets each of its agents carries. Cycle
   preflight checks the agent each responsibility routes to, and refuses with a named reason when it lacks one.
2. **Selecting a stack equips no one.** The operator assembles or chooses the squad. Preflight reports what it can't
   supply; the platform recruits no one.
3. **A skillset is a distributable spec.** One directory holds its declaration and its skills. In 2.x skillsets live
   in the tree; in 3.x a capability pack carries the same directory, and the same check applies.
4. **A skillset specializes; it never defines.** Engine-neutral capability contracts say what the work is and what it
   must produce, over the existing task types. A skillset supplies a contract's skills, prerequisites, tools and
   verification procedures for one platform. A new platform adds skillsets and a provider behind an adapter, never a
   core task type. The base set is explicit, so registering a handler enables nothing.
5. **The binding is recorded and held.** Each cycle records the requirements, the agents that satisfied them, what
   they supplied and the content they loaded, and keeps that content for repair, retry and resume. A Campaign holds
   it until a recorded transition.

This is coverage: it says a squad declares what the work needs. Whether an agent is qualified, and whether the work
it delivers is right, stay separate evidence. For every existing stack the work requires nothing beyond the base set,
so its cycles run exactly as they do today. Roblox is the first platform with requirements, and the first specialization
of the game contracts: a Studio verification skillset for QA and a Luau skillset for development. Appendix A checks the
same model on paper against Unity, Minecraft and The Sandbox.

## 2. The problem: six places decide what a cycle's agents have, and two record it

| what is decided | where it's decided today | what records it |
|---|---|---|
| the stack, for a greenfield product | the cycle's `build_profile` (`stacks/scaffold.py:2375`); a Campaign's `CampaignPolicy.stack`, passed to each launch as `build_profile` and `development_profile` (`campaigns/models.py:620`, `campaigns/launch_requests.py:34`) | the cycle's config |
| the development profile, for a greenfield product | the scaffold stack decides; a declared name may repeat it; otherwise the declared name, or the default `python_cli` (`stacks/scaffold.py:2350`, `stacks/development_profiles.py:658`) | the cycle's config |
| the development profile, for a repository-backed product | a profile the operator names stands, unless it contradicts the product's runners (`api/routes/cycles/cycles.py:365`); otherwise a blueprint with product conventions, then the runner kind, then `product_neutral` (`stacks/development_profiles.py:716`) | `development_profile_selection`, with its origin and fingerprint (`api/routes/cycles/cycles.py:378`) |
| the squad | `squad_profile_id`, required at creation (`api/cycle_schemas.py:73`) | `squad_profile_snapshot_ref`, a hash of the roster (`cycles/lifecycle.py:276`) |
| what each agent can do | the handlers its roles get: a fixed list, filtered by role when an agent process starts (`bootstrap/handlers.py:77`, `orchestration/handler_registry.py:100`) | nothing |
| the planner's task types | a fixed set of three (`cycles/implementation_plan.py:59`); `builder.assemble` is offered only when the squad has a builder, a `build_profile` is set and the cycle isn't an increment (`capabilities/handlers/_plan_authoring_service.py:119`) | nothing |
| prompt text for the stack | four routes: the development profile's text fields, build-profile narratives, stack narratives keyed on `build_profile` (`stacks/stack_narratives.py:26`), and per-stack request templates (`stacks/scaffold.py:2141`) | the development profile's fingerprint, which covers its prompt assets by name only (`stacks/development_profiles.py:754`) |
| tools | ports for files, containers and version control; an agent's ports bundle carries the filesystem only (`agents/base.py:28`). Models have no tool calling and nothing uses MCP | nothing |

What follows from it:
- **A stack can't require a step or an ability.** The planner's vocabulary and each role's handlers are the same for
  every stack (`cycles/task_plan.py:116`).
- **A stack's procedures have one home,** the development profile's text fields, and the fragment system has no
  stack dimension. `capabilities/handlers/build_profiles.py:18-20` calls adding one "the deferred SIP-sized question".
- **An unknown step fails late.** A plan naming a task type outside the fixed set fails to parse; the plan gate logs
  it and defers to dispatch (`execution/dispatched_flow_executor.py:5210`), where the task fails as
  `handler_not_found` (`orchestration/handler_executor.py:140`).
- **A Campaign pins names, never definitions.** It fixes the stack's and the squad profile's names. A redeploy that
  changes a development profile mid-Campaign is unrecorded; the fingerprint's drift is logged only when a run is
  retried (`api/routes/cycles/runs.py:163`).
- **No single record says what each agent had.**

The game work needs all of it: a step only a Studio-equipped QA agent can take (`qa.run_remote_operation`), skills for
Luau and Studio (the first Luau probe's findings), tools on a remote worker (Studio's operations), and a pinned
record. Revision 3 of the game SIPs built these as a *specialty* beside the existing seams. This SIP builds them into
the seams, for every stack.

## 3. The model

**Four layers,** taken from Capability-Backed Agents §21, which settled them on 2026-07-29:

| layer | the question it answers | what it is in SquadOps | the test that places a thing in it |
|---|---|---|---|
| **identity** | who is accountable | an agent in a squad profile: its role, model and the roles it serves | it has memory and accountability |
| **capability** | what the planner may assign | a task type, with its handler, the roles that serve it, its expected artifacts and its correction mapping; where one task type hosts several kinds of work, a capability contract names each (§6.1) | the planner can assign it |
| **skill** | how the model performs a procedure | content loaded into the agent's context for the work; nothing today (removed with #401) | the model loads it to do the work |
| **tool** | what executes | an operation behind a port and its adapter | it's invoked with arguments and returns a result |

**How they're put together:**
- **A squad profile** is an assembly of agents (identity). Each agent may declare the skillsets it carries.
- **A capability contract** defines a kind of work in engine-neutral terms: its task type, what it must produce, and
  the verification modes it may run in (§6.1).
- **A skillset** specializes contracts for a platform and a role: the skills loaded for each, its prerequisites, the
  tools each may request, and its verification procedures. It's a spec, versioned and digested (§4).
- **The stack** is the technology the product is built in: a platform and its variant. Its development profile declares
  the platform and the skillsets the work requires, for each responsibility.
- **Preflight** checks that the agent each responsibility routes to carries what's required (§9).
- **A playbook** is what a squad follows: a procedure across agents. This SIP keeps the word for that and defines
  nothing under it.

## 4. The skillset spec

### 4.1 What a skillset declares

```yaml
api_version: squadops.skillset/v1
skillset:
  id: roblox-studio-qa
  version: 1
  description: Verifies Roblox gameplay headlessly under Lune and by playing frozen scenarios in Roblox Studio
  roles: [qa]
  platform: {id: roblox, variants: [studio-place]}
  prerequisites:
    - provider: lune            # the Luau runner, in the QA container
    - provider: roblox-studio   # Roblox Studio and its MCP server, on a registered worker
  capabilities:
    - contract: game.unit_tests
      modes: [headless]
      skills: [luau-test-loader, shared/luau-conventions]
    - contract: game.scenario_verification
      modes: [play]
      skills: [studio-play-scenario]
      tools:
        - {id: play_scenario, provider: roblox-studio, location: worker}
```

(Illustrative: the game SIPs' revision 4 settles Roblox's content and the game contracts.)

| field | what it holds | rule |
|---|---|---|
| `id`, `version` | the spec's identity | any change to the spec or its skills increments `version`; the digest covers both |
| `description` | one line | shown in records and, later, in a pack's listing |
| `roles` | the roles that may carry it | an agent whose roles it doesn't list can't declare it |
| `platform` | the platform it applies to, and the variants | a requirement on another platform or variant can't be met by it |
| `prerequisites` | the providers it needs: a runner, an editor on a worker | checked at creation as availability (§9) |
| `capabilities[].contract` | a capability contract it specializes (§6.1) | an engine-neutral contract over an existing task type; a skillset never defines a task type, manufactures a handler or widens the base set |
| `capabilities[].modes` | the verification modes it supports for that contract (§6.2) | a subset of the contract's modes; supporting one implies no other |
| `capabilities[].skills` | the skills loaded for that contract's tasks and their repairs (§7.1) | each names a directory under `skills/` holding a `SKILL.md`, or `shared/<skill>`, a shared skill included by reference |
| `capabilities[].tools` | the operations that contract's handler may request: `id`, `provider`, `location` | a request within existing authority, never a grant (§8) |

An empty list means none, and nothing is inherited from another skillset. A shared skill lives once, under
`src/squadops/prompts/skillsets/_shared/`; each skillset that includes it records its digest, and a pack carries a copy.
Including the same shared skill in two skillsets merges nothing: Q62's refusal of overlapping suppliers still applies.
A further field is added only by a SIP: the governance SIP-0105 gives a stack's fields.

### 4.2 One directory per skillset, shaped for a pack

```
roblox-studio-qa/
  skillset.yaml
  skills/
    studio-play-scenario/SKILL.md
    luau-test-loader/SKILL.md
```

In 2.x the tree holds skillsets under the prompts seam, `src/squadops/prompts/skillsets/<id>/` (Q61): a skill's text
is prompt content, and prompt content belongs to PromptService (#448). The spec beside it is data: validated,
preflighted and shown without running anything, which is Capability-Backed Agents' rule for a pack's declarations
("code for execution, data for contract", §21). Runtime resolution, handlers and adapters stay in their own seams.

### 4.3 Distributed in a capability pack, later

A capability pack (Capability-Backed Agents §7, 3.x) carries skillset directories unchanged, with what packaging adds:
discovery, installation, the pack's version and its compatibility range, and execution providers. The spec's
`api_version` lets a later format be told apart. A pack expands where contracts, skillsets, content and providers come
from; the contracts they specialize and the coverage check of §9 are the same as the tree's.

## 5. Requirements and supply

### 5.1 The work declares what it requires, on its development profile (Q52)

A development profile gains `platform`, the platform and variant its work targets, and `requires`: for each
responsibility (a role), the skillsets the work needs, each with an optional version constraint, and the contracts and
modes the work needs from it.

```yaml
platform: {id: roblox, variant: studio-place}
requires:
  qa:
    - skillset: roblox-studio-qa
      version: ">=1"
      needs:
        - {contract: game.unit_tests, mode: headless}
        - {contract: game.scenario_verification, mode: play}
  dev:
    - skillset: luau-dev
      needs:
        - {contract: game.gameplay_implementation}
```

- **A requirement names a concrete skillset.** Preflight checks it for consistency: the skillset specializes each named
  contract, supports each named mode for it, and applies to the profile's platform and variant.
- **An alternative is declared, never inferred:** `any_of: [{skillset: …}, {skillset: …}]` accepts either, each checked
  the same way. No skillset stands in for another because it looks similar.
- **Compatibility is decided by these declared values alone,** never by a model's judgement. A version constraint is an
  exact version or a minimum.
- **Empty means the work requires nothing beyond the base set.** Every existing profile takes the empty value, and the
  profile's fingerprint covers `platform` and `requires`.

### 5.2 Each agent declares what it carries, on its squad profile (Q60)

An agent entry in a squad profile gains `skillsets`: the ids of the skillsets that agent carries. It names ids, not
versions: an agent carries the version the deployment holds, so a skill's revision doesn't require editing every squad
profile, and a requirement's constraint decides whether that version is compatible.

```yaml
- { agent_id: eve, role: qa, model: "qwen3.6:27b", enabled: true, serves_roles: [qa],
    skillsets: [roblox-studio-qa] }
```

Empty means the agent carries none, and every existing entry takes the empty value. A squad can carry skillsets for
several stacks at once: Eve can carry a web skillset and the Roblox one, and only what a cycle's work requires is
loaded. Declarations are static; nothing assembles or recruits a squad at run time.

### 5.3 What is checked: the agent the work routes to

Today a responsibility routes to the first enabled agent serving that role (`cycles/agent_config.py:101`), so each
requirement is checked against exactly that agent. An agent elsewhere in the roster carrying the skillset doesn't
satisfy it. Where several agents may perform a responsibility, coverage by any one of them suffices. Requiring
different agents for different responsibilities applies only when the work declares a separation of duties, which no
profile does in 2.x.

**One supplier per capability (Q62).** A responsibility may require several skillsets, but two that both add skills
or tools to the same capability are refused at creation, by name, and the profile's author resolves the overlap.

**Resolution is a function of declared configuration (Capability-Backed Agents §27b).** The inputs: the cycle's
effective configuration, the Project's Development Configuration at the revision the cycle pins, the squad profile,
and the Campaign's policy when a Campaign launched the cycle. The objective, the PRD, a framing artifact and the plan
never select a requirement or a supplier. It runs at cycle creation, after the development profile is pinned
(`_pin_development_profile`, `api/routes/cycles/cycles.py:334`) and before framing or any model work.

## 6. Capabilities: contracts, modes, the base set and the planner's vocabulary (§27a)

### 6.1 Capability contracts

A capability contract defines a kind of work in engine-neutral terms, once, for every platform:

| field | what it holds |
|---|---|
| `id` | for example `game.scenario_verification` |
| `task_type` | the existing engine-neutral task type it runs as, for example `qa.run_remote_operation` |
| `evidence` | what it must produce, in SIP-0096's vocabulary: for example one executed-passed, executed-failed or not-executed result per assertion |
| `modes` | the verification modes it may run in (§6.2) |

- **They're declarations in `squadops.capabilities`,** beside the task contracts that package already holds (Q23).
  Skill text stays under the prompts seam.
- **The three existing planned types are their own contracts:** `development.develop`, `qa.test` and `builder.assemble`
  need no separate declaration. A domain may declare a contract over one of them when its evidence differs, for
  example `game.gameplay_implementation` over `development.develop` and `game.unit_tests` over `qa.test`.
- **Several contracts may share a task type.** `qa.run_remote_operation` can host scenario verification, build
  verification and capture; the contract and its mode say which. A plan names the contract and mode, never a
  platform's operation id, so plans stay engine-neutral.
- **A platform never adds a core task type.** It adds skillsets that specialize the contracts, and a provider behind
  an adapter that implements their operations (the Game Development Platform SIP's).
- **The game contracts are defined once,** in the game SIPs' revision 4, and only as the first consumer needs them.
  Appendix A shows the others would fit.

### 6.2 Verification modes

A closed list, extended only by a SIP. A contract and a skillset each declare the modes they support, and supporting one
mode never implies another.

| mode | what it exercises |
|---|---|
| `build` | compiling or building the product |
| `headless` | tests that run outside the engine's runtime (Q67) |
| `editor` | the product inside its editor, without running it |
| `play` | the product running: a play session, a dedicated server, a runtime test |
| `multiplayer` | several clients or players at once |
| `capture` | screenshots or recordings, as evidence |

### 6.3 The base set and the planner's vocabulary

- **Capabilities stay central.** Each is a `TaskType` member with its handler, the roles that serve it, its expected
  artifacts and its correction mapping (#559: constants at the core). Nothing a skillset declares reaches the handler
  registry (Q23's rule for packs).
- **Registration isn't enablement.** The base set is explicit and versioned, `base@1`: today's three plannable types
  (`development.develop`, `qa.test`, `builder.assemble`, under today's builder rule) and every step the fixed step
  tables dispatch. Registering a new handler, such as `qa.run_remote_operation`'s, adds nothing to it.
- **Planning reads a property.** `TaskType` gains `plannable`. `_KNOWN_BUILD_TASK_TYPES` becomes derived from the base
  set.
- **The offered set** is the base set's plannable types plus the contracts, in the modes, that the cycle's requirements
  name, each supplied by the agent its responsibility routes to. A skillset an agent carries but the work
  doesn't require widens nothing. Every existing stack is offered exactly today's types, and the guarantee is
  checked with the new handler installed.
- **Plan validity stays decidable offline.** Given a cycle's record, whether a plan is well formed is a property of
  the plan and the record.
- **A new plannable type is its own proposal,** with its handler, expected artifacts, footprint rules, correction
  mapping and every verifier seam that judges it (CLAUDE.md, "Typed checks"). The first is `qa.run_remote_operation`,
  which the Game Development Platform SIP proposes.

## 7. Skills

- **The format:** a `SKILL.md` file: front matter with `name` and `description`, a markdown body, and optional
  resources beside it. Capability-Backed Agents §9 adopted the format on 2026-07-01 because it runs under local
  models as well as frontier ones.
- **The loader is explicit.** A task receives the skills declared for its capability in the required skillsets its
  agent supplies, and those of the step it repairs (§7.1). Skills its agent carries for work this cycle doesn't
  require aren't loaded. The model never chooses skills from their descriptions.
- **Loaded from the kept copy.** The resolved skill text and resources are copied with the cycle's record at creation
  (§10), and every task, repair, retry and resume loads from that copy.
- **Budget.** The dispatch-time prompt budget (`capabilities/prompt_budget.py:124`) counts the skills and resources a
  task loads before optional lessons are given space, and the size preflight (SIP-0112 H.21) counts them before the
  first cycle.
- **Precedence in the prompt,** highest first: authoritative records (the product's owner decisions and repository
  rules), task instructions, project instructions (SIP-0110), skills, the stack text of the four existing routes, then
  lessons. A skill renders in the stack's section, where `system_prompt_supplement` renders today.
- **Authorship:** Q47's rule for the game packs applies to every skill: a frontier model drafts, the owner approves,
  and each skill is replay-tested on the models that will run it before it's used.
- **The existing four routes stay** until a consolidation proposal moves them with a byte-identical test (Q54).

### 7.1 Skills across the correction path

A repair has its own task type: a failing `qa.test` is repaired by `qa.test_repair` when the fault is in its own
artifact, and by `development.correction_repair` when it's in the application (`repair_steps_for`,
`cycles/task_plan.py:417`). Loading by exact capability would give a repair none of the original step's guidance. So
a repair loads the skills of the step whose output it revises, by `repairs_revising` (`cycles/task_plan.py:372`):
the rule SIP-0110 already uses to carry a task type's instructions to its repairs. A retest that dispatches the
original task type again loads that type's skills; a retest that re-runs a check or an operation loads none.

**A failure and its repair, on the Roblox squad of §16:**

| step | agent | loads (from the cycle's kept copy) |
|---|---|---|
| `development.develop` | Neo | `luau-dev`'s skills for `development.develop` |
| `qa.test`: writes the `*.spec.luau` suite | Eve | `luau-test-loader` |
| the suite fails in the test's own file → `qa.test_repair` | Eve | `luau-test-loader`, by lineage from `qa.test` |
| the suite fails in the application → `development.correction_repair` | Neo | `luau-dev`'s skills for `development.develop`, by lineage |
| the suite is re-run | the runner | none: a check |
| `qa.run_remote_operation`: plays a scenario in Studio | Eve | `studio-play-scenario`; Studio's operation is requested through the handler |
| the scenario fails in the application → the dev repair its correction mapping names | Neo | `luau-dev`'s skills, by lineage |
| the operation is re-run | Eve's handler | none: an operation |

## 8. Tools (§27e)

- **A tool is an operation behind a port,** invoked by a capability's handler with arguments. The model never invokes
  a tool itself (Q59).
- **A skillset requests tools; it grants nothing.** Each request is checked against the authority that already
  governs the operation: its deny list, its argument and target validation, and its compatibility checks (for Studio,
  the Game Development Platform's). Carrying a skillset never authorizes an operation. The general plugin permission
  model stays in 3.x.
- **Locations:**

  | location | available when |
  |---|---|
  | `agent` | always: the agent's own container |
  | `sandbox` | the sandbox service is enabled (today's preflight check) |
  | `worker` | a registered worker that declares the tool is online. The worker registry is the Game Development Platform SIP's |

- **Late binding is allowed when declared.** Which worker serves a tool is bound at dispatch; that the tool is
  declared, authorized and has a worker that can serve it is checked at creation.

## 9. Checks (§27c, extending SIP-0095)

**At creation,** in `_run_create_preflight` (`api/routes/cycles/cycles.py:203`), before framing or any model work. Each
outcome is its own refusal, with its own reason, through the existing preflight error:

| outcome | when | example reason |
|---|---|---|
| **coverage** | the agent a responsibility routes to lacks a required skillset, or carries an incompatible version | "Squad skillset requirements not met. Selected squad: `game-dev-roblox`. Missing: `roblox-studio-qa` for `qa` (agent `eve`). Select or configure a squad with an eligible agent carrying that skillset." |
| **declaration** | a skillset is unknown; an agent declares one its roles don't allow; two required skillsets add to one capability; or a requirement is inconsistent: its skillset doesn't specialize the named contract, support the named mode, or apply to the profile's platform and variant | names the skillset, the agent, the contract or the mode |
| **authorization** | a required skillset requests a tool its operation's authority doesn't allow | names the tool and the rule |
| **availability** | a required tool has no available provider: a worker offline, the sandbox disabled | names the tool and the location; the squad still carries the skillset |

**At the plan gate,** where the plan first exists: every task is a base-set type, or a contract and mode the cycle's
requirements name, supplied by the task's routed agent. A plan that fails is refused at the gate with the reason, and the cost
is a re-plan. Dispatch's `handler_not_found` stays as the last line.

Coverage says the squad declares what the work needs. Qualification (whether an agent does the work well) and the
verification of delivered work stay separate evidence (SIP-0096).

## 10. The record, and holding the binding (§27d, §27f)

**The skillset record,** `squadops.skillset-record/v1`, stored with the cycle beside `squad_profile_snapshot_ref`
(Q57):

| part | what is recorded |
|---|---|
| the base set | its version (`base@1`) and the capabilities it enabled |
| the squad | the squad profile's id and its roster hash |
| the development profile | its name, how it was selected, and its fingerprint, which covers `requires` and its assets' content |
| the requirements checked | each responsibility, skillset and version constraint |
| the assignment | for each requirement, the agent it routed to and the skillset it supplied: id, version and digest |
| the content | each loaded skill's and resource's digest, and a reference to the kept copy |
| the digest | a sha256 over the record's canonical JSON (sorted keys, UTF-8, no insignificant whitespace), excluding the digest itself; the hashing rule is versioned with the record |

The record holds enough to validate the assignment later without reading today's files: `base@1` and the supplied
versions and digests identify historical equipment where a role's name alone wouldn't.

**The roster hash** covers each agent's declared `skillsets` and omits the field when it's empty, so every existing
hash stays the same (Q57).

**Holding the binding:**
- **Repair, retry and resume** load skill content from the kept copy, never from the tree. A redeploy that changes a
  skill doesn't reach a paused cycle. Handler and adapter code can't be kept, so a resume after a redeploy names the
  change of deploy in the record, as development-profile drift is named on retry today.
- **Replay** matches the record's digest (`cycles/replay.py:56`).
- **A Campaign** pins its record at creation, and its cycles load from the Campaign's kept copy. A catalog change
  that touches nothing its work requires (a new skillset, another skillset's revision) has no effect. A change to
  the equipment assigned to its work (a requirement, a supplying agent's declaration, a required skillset's version)
  stops the next launch with the changed parts named, and it continues only through the owner's recorded transition.
  The transition preserves earlier evidence, frozen verifier content and the Campaign's pinned lesson snapshot.
  SIP-0110's `rebind` is the precedent for the recorded act (Q55).

## 10a. Lessons and skillsets

Cross-Cycle Memory (SIP-0110) scopes each lesson by project, task type, role, stack and model family
(`memory/lessons.py:53`), and recall matches all five.

- **The stack a repository-backed cycle recalls under (Q63).** Recall reads a cycle's stack from its `build_profile`
  (`cycle_stack`, `cycles/benchmark_registry.py`). A repository-backed cycle has none, so it recalls only lessons
  stored for any stack. Such a cycle falls back to its pinned development profile. The record names which identity
  recall used and the rule's version, and a cycle with a `build_profile`, and every lesson already stored, keeps its
  present meaning.
- **A skill and a lesson (Q64).** Approved skill guidance outranks optional lessons (§7). A version change alone
  doesn't mean a lesson conflicts. A conflict is declared: a skill revision may name the lessons it supersedes, and a
  promoted skill names the lessons it came from. Recall records, for each task, every eligible lesson as **supplied**,
  **omitted** (superseded by a skill the task loads, or over budget), or **flagged** (supplied, and learned under an
  earlier version of a skill the task loads, for review).
- **Lessons across projects of the same stack or skillset (Q65).** Today a lesson names one project
  (`memory/lessons.py:77`). In 2.x a lesson reaches other projects by **promotion into a skill:** rewritten into its
  skillset's skills, owner-approved and replay-tested under Q47's rule, after a generalization and distribution review
  that checks it holds beyond its project and carries nothing specific to one product across its owner's boundary
  (SIP-0112 B.5.1). Every project whose agents carry the skillset then gets it. A shared lesson pool keyed by
  skillset, recalled across projects, is a separate SIP-0110 amendment.

## 11. What stays in Capability-Backed Agents (3.x)

Pack discovery, installation and packaging (its §7), Switchboard as the loader, the interface for shipped pack code and
its versioning (its §21), dynamic recruitment and routing by skillset (its §8), working sets (its §10), memory beyond
§10a (its §11, already deferred to Cross-Cycle Memory), the workspace and evidence ledger (its §12), the design pack
(its §13), the general permission model (its §14–15), and its console views (its §17 item 10). This SIP is the in-tree
starting point of its §17 split: the vocabulary, the assembly rules, and the skillset spec and coverage check a pack
will work within.

## 12. Vocabulary

| word | meaning here |
|---|---|
| **squad profile** | an assembly of agents: roles, models, the roles each serves, and the skillsets each carries |
| **skillset** | a spec specializing capability contracts for a platform and a role: the skills loaded for them, its prerequisites, the tools they may request and the modes it supports; one directory, versioned and digested; what a capability pack carries |
| **capability contract** | an engine-neutral definition of a kind of work: its task type, its evidence and its modes. Capability-Backed Agents §7's *capability modules* are these |
| **verification mode** | one of `build`, `headless`, `editor`, `play`, `multiplayer`, `capture` (§6.2) |
| **platform**, **variant** | the engine or product a stack targets (`roblox`, `unity`, `minecraft-java`, `the-sandbox`) and its form (a local place file, an editor version, a server type, a tool) |
| **requirement** | a skillset, with an optional version constraint, that a development profile declares a responsibility needs |
| **coverage** | the routed agent for each responsibility carries what the work requires; checked at creation, distinct from qualification and verification |
| **skill** | content an agent loads to do the work, in the `SKILL.md` format (Capability-Backed Agents §21). SIP-0040's governed execution unit was removed with #401 |
| **capability** | a dispatchable unit: a task type, its handler, its roles, its artifacts and its correction mapping. The `squadops.capabilities` package holds exactly these: task contracts and handlers (Q23) |
| **base set** | the capabilities enabled with no requirement: explicit and versioned (`base@1`) |
| **tool** | an operation behind a port, invoked with arguments |
| **stack** | the technology a product is built in: a platform and variant; its development profile declares the work's requirements |
| **development profile** | a stack's settings bundle (SIP-0072; one meaning, Q36) |
| **capability pack** | packaging, in 3.x: it carries skillset directories and adds loading and providers (Capability-Backed Agents §7) |
| **stack pack** | packaging, in 3.x: a stack's declaration as a loadable plugin (SIP-0105's intent) |
| **playbook** | what a squad follows: a procedure across agents. Kept for that, and defined by a later SIP |
| **specialty** | retired. The game SIPs' revision 3 used it for what this SIP puts in skillsets |

## 13. Rulings (2026-11-09)

The owner's outside review answered each question, and the owner ruled its answers, with the refinements below, the
same day: "make the revision and yes they can be rulings". Q66 is the review's later refinement, applied at the owner's
direction. Q67 was ruled at acceptance: "Q67 add headless".

| # | question | ruling |
|---|---|---|
| **Q52** | Where requirements and supply live | **The development profile declares required skillsets; the agents in a squad profile declare the skillsets they carry; the two stay separate.** Supply names ids, and a requirement may constrain versions (refinement) |
| **Q53** | The names *skillset*, *skill*, *playbook* | **As written** |
| **Q54** | Skills as a fifth route for a stack's prompt text | **Approved for now,** with explicit loading, precedence, budgeting and content hashing (§7). Consolidating the four existing routes follows separately |
| **Q55** | A Campaign whose equipment changes | **The recorded requirements and bindings are enforced.** Changes to equipment assigned to its work need a recorded transition; unrelated catalog changes have no effect; earlier evidence is never rewritten. Skill content is kept with the Campaign, so a redeploy doesn't change it (refinement) |
| **Q56** | Who selects the squad | **The operator.** Preflight reports unmet requirements; the platform recruits or assembles no replacement |
| **Q57** | Where the binding's digest lives | **A separate, versioned requirements-and-equipment record beside the roster hash,** with the resolved base set and the actual supplying agents. The roster hash covers the declared skillset ids and omits an empty field (refinement) |
| **Q58** | How a repository-backed product's development profile is selected | **Runners supply language and test facts; explicit, validated configuration establishes engine-specific requirements.** Luau alone never implies Studio. A profile with requirements is selected only explicitly |
| **Q59** | Who invokes a tool | **The handler, in 2.x, through authorized operations.** Carrying a skillset grants no permission |
| **Q60** | Per-agent variation | **Explicit, static per-agent declarations,** checked against the agent existing routing selects. No dynamic recruitment or routing by skillset |
| **Q61** | Where skillset directories live | **`src/squadops/prompts/skillsets/<id>/`** for declarations and content; resolution, handlers and adapters stay in their own seams |
| **Q62** | How many skillsets, and overlap | **Several,** checked by id and compatibility. Two required skillsets adding to one capability are refused, and the profile's author resolves it (refinement: no resolver in 2.x) |
| **Q63** | The stack a repository-backed cycle recalls under | **The pinned development profile, as the fallback when no build profile exists,** with the identity used recorded and existing meanings preserved |
| **Q64** | A skill and a lesson | **Approved skill guidance outranks optional lessons.** Supersession is declared; a version change alone isn't a conflict |
| **Q65** | Lessons across projects | **Owner-reviewed, replay-tested promotion into skills in 2.x,** after a generalization and distribution review. A shared cross-project recall pool is a separate SIP-0110 amendment |
| **Q66** | What a skillset specializes | **Engine-neutral capability contracts, for a platform and variant,** with the skills, prerequisites, tools and verification procedures that platform needs. A requirement names a concrete skillset, with its contract, platform and mode checked for consistency; alternatives are declared. A new platform adds skillsets and a provider, never a core task type. The review's refinement, applied in revision 3 at the owner's direction; it reopens none of Q52–Q65 |
| **Q67** | A `headless` verification mode, beside the review's build, editor, play, multiplayer and capture | **Added** (ruled at acceptance). Lune for Roblox and JUnit for Minecraft run tests outside the engine's runtime, which none of the other five describes, and Roblox's first increments depend on it |

**One refinement outside the questions:** a repair loads the skills of the step it revises through the existing
`repairs_revising` lineage (§7.1), so no skillset declares its repair bindings separately.

## 14. Phases, and how each is proved

| phase | what | proved by |
|---|---|---|
| **1. declarations and the record (inert)** | the skillset spec and its validation; the capability contracts and the mode list; the agents' `skillsets` field; the profiles' `platform` and `requires` fields; `base@1`; the versioned record with canonical hashing | every existing cycle's prompts and plans are byte-identical to today's; every existing roster hash is unchanged; a wiring test enters at cycle creation and reads a record holding `base@1` and no requirements |
| **2. coverage** | the preflight outcomes; the plan-gate check on the routed agent; `plannable`; the offered set | with a fixture capability's handler registered for `qa`, an ordinary web cycle isn't offered it; a cycle requiring a skillset its routed agent lacks is refused with §9's reason, and an agent elsewhere carrying it doesn't help; an overlap, a role mismatch, and a requirement whose skillset doesn't specialize its contract, support its mode or apply to its platform are refused |
| **3. skills** | loading with repair lineage; the kept copy; dispatch-time budgeting; precedence; digests | §7.1's failure and repair on a fixture, each step receiving exactly its listed skills; a redeploy that edits a fixture skill leaves a paused cycle on its kept copy |
| **4. tools** | requests within existing authority; the coverage, authorization and availability outcomes | three fixtures, three distinct refusals; an offline worker reads as availability, never as a missing skillset |
| **5. the Campaign** | the pin; recorded transitions | an unrelated catalog addition has no effect; a change to assigned equipment stops the next launch with the parts named; after a recorded transition, earlier evidence, verifier content and the lesson snapshot are unchanged |
| **6. lessons** | the recall identity; supplied, omitted and flagged records; declared supersession; the promotion review | a repository-backed cycle recalls under its development profile and records the identity used, while a cycle with a `build_profile` recalls exactly as before; a superseded lesson is omitted with its reason |

**Activation.** Phase 1 changes no behaviour and may land alone. A development profile that declares requirements is
switched on only after phases 2–6 have shipped: loading, authorization, budgeting, pinning and lesson handling all
apply to it. The Roblox consumer needs all six. The fixtures live in tests only and never in a deployed registry.
Where the code lives is the implementation plan's, within the import-direction rules: `squadops.stacks` holds the
development profiles as data and imports neither `squadops.capabilities` nor `squadops.cycles`
(`tests/unit/architecture/test_package_import_direction.py`).

## 15. Non-goals

- pack discovery, loading, installation and packaging, for stacks or capabilities (3.x);
- dynamic recruitment, assembling a squad automatically, and routing by skillset;
- separation of duties, until a profile declares it;
- model-side tool calling and the general permission model (Q59);
- qualification of an agent, as distinct from coverage;
- squad playbooks;
- working sets and the evidence ledger; memory beyond §10a;
- a lesson pool shared across projects (Q65: a SIP-0110 amendment);
- console views of skillsets, beyond SIP-0075's API carrying the new field;
- any change to what existing stacks' cycles run with;
- consolidating the four existing routes for stack prompt text (Q54);
- the worker registry and the remote execution protocol (the Game Development Platform SIP's);
- any implementation for Unity, Minecraft or The Sandbox: Appendix A is paper only;
- publishing to any platform, and any wallet, token, LAND or other on-chain operation on The Sandbox.

## 16. Two squads, worked through

**An existing web stack, unchanged.** A greenfield cycle with `build_profile: fullstack_fastapi_react` and the `full`
squad. The development profile requires nothing, and no agent declares a skillset.

| record part | value |
|---|---|
| base set | `base@1`: `development.develop`, `qa.test`, `builder.assemble` (the squad has a builder and `build_profile` is set) |
| requirements | none |
| assignment | none |
| offered to the planner | `development.develop`, `qa.test`, `builder.assemble`, as today |

**The first stack with requirements: Roblox.** A Campaign on `z_tower-ascension`, a repository-backed Project. The
operator names the `game_dev_roblox` development profile, which the product's Luau runner doesn't contradict (Q58). It
declares the platform `roblox`, variant `studio-place`, and requires `roblox-studio-qa` (version 1 or later) for `qa`,
for unit tests in `headless` mode and scenario verification in `play` mode, and `luau-dev` for `dev`, for gameplay
implementation. The operator selects the
`game-dev-roblox` squad, in which Eve declares `roblox-studio-qa` and Neo declares `luau-dev`.

| record part | value |
|---|---|
| base set | `base@1` (a repository-backed cycle takes no `build_profile`, so `builder.assemble` isn't offered) |
| requirements | `qa`: `roblox-studio-qa` `>=1`; `dev`: `luau-dev` |
| assignment | `qa` → Eve, `roblox-studio-qa@1` and its digest; `dev` → Neo, `luau-dev@1` and its digest |
| content | the digests of `studio-play-scenario`, `luau-test-loader` and `luau-dev`'s skills, and the kept copy |
| offered to the planner | `development.develop` (as gameplay implementation), `qa.test` (as unit tests), and `qa.run_remote_operation` as scenario verification in `play` mode, which `roblox-studio-qa` specializes |

Had the operator selected `full`, where no agent declares a skillset, the Campaign would be refused at creation:
"Squad skillset requirements not met. Selected squad: `full`. Missing: `roblox-studio-qa` for `qa` (agent `eve`),
`luau-dev` for `dev` (agent `neo`)." Had Eve carried the skillset and Studio's worker been offline, the refusal would
be an availability one, naming the worker. §7.1 shows what each step of a failure and its repair loads. A redeploy that
revises a skill leaves the Campaign on its kept copy; moving to the revision is the owner's recorded transition.

## 17. Post-acceptance amendments

### 17a. Phase 1 as built (2026-11-09)

Building phase 1 (#3011) read the accepted text against the code. Six points narrow or correct it. **Ruled by the
owner on 2026-11-09, each as recommended** ("approve as recommended"), on the implementer's write-up in phase 1's PR
(#3013). The PR merges nothing before 2.8.

1. **The development profile's fingerprint covers its prompt assets by name, as it does today.** §10's table says it
   "covers `requires` and its assets' content", and §2's table had it right: by name only.
   - **Evidence:** `development_profile_fingerprint` digests the profile's dataclass fields
     (`stacks/development_profiles.py`), and an asset is a template name there.
   - **Why it stays:** digesting asset content changes all seven fingerprints. Every stored
     `development_profile_selection` would stop matching, and every retry of a pinned cycle would report drift on a
     profile nobody changed. Covering content belongs with the consolidation of the stack's prompt routes (Q54).
     A skill's content is digested in the record's own `content` part (phase 3), which is what §10 needs.
2. **`platform` and `requires` are covered by the fingerprint where declared.** §5.1 says the fingerprint covers
   them and that every existing profile takes the empty value. A profile that declares neither is digested without
   their keys, so each existing fingerprint is unchanged. It's Q57's rule for the roster hash, applied to the
   profile. `test_profile_requirements.py` holds it for every registered profile.
3. **The record is its own column.** §10 says "stored with the cycle beside `squad_profile_snapshot_ref`". It's
   `cycle_registry.skillset_record` (migration 2200), and `Cycle.skillset_record`.
   - **Why not a key in `execution_overrides`,** where `development_profile_selection` sits: a key there reaches
     every task as part of `resolved_config`, is counted by the prompt budget, and changes each run's
     `resolved_config_hash`. Phase 1 would not be inert.
4. **In phase 1 the record's base-set part names the base set, and the offered set arrives with phase 2.** §16's
   worked example shows `builder.assemble` absent for a repository-backed cycle. That narrowing is today's builder
   rule, applied where the planner is offered its types (`_plan_authoring_service.py`). The record lists
   `base@1`'s three plannable types for every cycle until phase 2 builds the offered set and records it.
   `assignment` and `content` are empty for the same reason: phases 2 and 3 fill them.
5. **How a greenfield cycle's profile was selected is recorded with two new origins.** §2 notes that only a
   repository-backed cycle records a selection. The record's "how it was selected" reads that selection's origin
   where one exists (`operator`, `blueprint`, `derived`), and otherwise `stack` (the scaffold stack requires the
   profile), `operator` (the configuration names it) or `default`.

6. **Until a stack declares requirements, `platform` and `requires` are recorded exceptions to the stack
   contract's admission rule.** SIP-0105's rule, enforced by `test_stack_blueprint_falsification.py`, admits a
   stack field once two stacks demonstrate it, and takes a one-stack field only as a declared optional with its
   reason. A field no stack populates is *unevidenced*, and the rule says it shouldn't be a field. Phase 1 adds
   both fields empty on every stack, by design (§14: declarations first, activation after phases 2–6).
   - **What the PR does:** it records both in the guard's `_UNEVIDENCED` list with this reason, and adds a test
     that fails the day a stack populates either, so the exception can't outlive its reason. When
     `game_dev_roblox` is registered they become declared optionals, with the reason the other stacks leave them
     unset.
   - **The alternative, not taken:** hold the two fields back until the PR that registers the first profile
     declaring them. Phase 2's coverage check reads `requires`, so they would still precede that profile by
     several phases, and the exception would only start later. The owner ruled the recorded exception.
   - This is the one place phase 1 is in tension with a standing rule, and the intake check's "its governance
     applies to the new fields" did not foresee it.

**Corrections to anchors and citations,** none of which changes the design:
- five cited lines sit one line above their target (`cycles/agent_config.py:101`, `stacks/scaffold.py:2350` and
  `:2375`, `cycles/replay.py:56`, `cycles/implementation_plan.py:59`,
  `capabilities/handlers/_plan_authoring_service.py:119`);
- §10's "Replay matches the record's digest (`cycles/replay.py:56`)" describes later work. Today the create route
  compares `prd_ref`, `build_profile` and `contract_ref` only, so the listed `development_profile_fingerprint`
  element is never compared there;
- §6.1 and §12 cite Q23 for the `squadops.capabilities` package holding task contracts. Q23 rules that the package
  keeps its name and that packs never bind into the task-type registry. The contracts it holds today are SIP-0.8.6's
  `TaskContract` manifests, a different record, and the capability contracts sit beside them in
  `capabilities/capability_contracts.py`, as `CapabilityContractDeclaration`: the bare class name is a spelling
  #922 retired for those manifests, and its guard still refuses it;
- §5.3's "first enabled agent serving that role" has one enabled agent per role only for a profile written through
  the API (`validate_agent_entries`). A profile seeded from `config/squad-profiles.yaml` isn't run through that
  check. Phase 2's coverage check reads the routed agent either way.

### 17b. The Roblox dev skillset's id (2026-11-09)

**What changed.** The game SIPs' Q68 asked whether skillset ids take the game-dev-roblox plan's D8 form. **The owner
ruled it on 2026-11-09** ("approve as recommended"): ids keep this SIP's platform-first form, and the Roblox dev
skillset is `roblox-luau-dev`, so that every Roblox skillset sorts together. §5.1, §7.1, §16 and Appendix A write
that skillset as `luau-dev`. Those examples are illustrative (§4.1), and they read as `roblox-luau-dev`.

**The same ruling approved the first consumer's additions** to §16's worked example, which the game SIPs' revision 4
records: a fourth contract, `game.increment_design`, over `strategy.propose_increment`, and a strategy skillset
(`roblox-increment-design`), since strategy writes each play scenario.

### 17c. Phase 2 as built (2026-11-09)

Building phase 2 (#3014) settled five points the accepted text leaves open or states differently. **Ruled by the
owner on 2026-11-10, as written** ("approve both SIP-0116 17c and 17d"), on the implementer's write-up in phase 2's
PR (#3015).

1. **The planner's prompt doesn't render offered contracts yet.** §6.3 says the offered set is what the planner is
   offered. Phase 2 computes it, records it (the record's `offered` part) and enforces it at the plan gate on both
   validation seams. The plan-authoring prompt still lists the base set's task types, as today.
   - **Why:** no contract outside the base set exists until the Game Development Platform SIP's
     `qa.run_remote_operation`. Telling a planner how to name a contract and a mode is prompt content, which belongs
     in a managed prompt asset with a worked example (`docs/PROMPT_AUTHORING_STANDARD.md`), and 2.7 is changing the
     prompt manifest (#2933, #2935).
   - **Where it lands:** with the first planned contract (that SIP's phase 2a). Until then a plan can't name a
     contract its planner was never shown, and the gate refuses one that does.
2. **A plan task names its contract and mode in two optional fields,** `contract` and `mode`. §6.1 says a plan names
   the contract and mode and doesn't say how. A base-set task omits both, and a plan of base-set tasks serializes
   and hashes exactly as before. The multi-contributor path carries both: a role's proposed task, the merge and the
   merged plan's own serializer (§17d point 4).
3. **One supplier per capability is checked per responsibility and task type.** §5.3 (Q62) refuses "two that both
   add skills or tools to the same capability". Two required skillsets overlap when both supply a contract over the
   same task type for the same role. One skillset supplying two contracts over one task type is a single supplier.
4. **A role mismatch is checked on the routed agent's supplying skillset.** §9 lists "an agent declares one its
   roles don't allow" as a declaration outcome. It's refused when that skillset is the one the routed agent would
   supply for a requirement. A squad profile may name skillsets a cycle's work doesn't require, including ones this
   deployment doesn't hold (§5.2), and those aren't this cycle's findings.
5. **The record gains `offered`,** beside `assignment`: each contract and mode a requirement names, with its task
   type, role, routed agent and supplying skillset. It's what the plan gate reads, so a plan's validity stays a
   property of the plan and the record (§6.3).

**Not built in phase 2, as §14 orders it:** the authorization and availability outcomes (phase 4, with the worker
registry).
### 17d. No silent reads (2026-11-10)

**What prompted it.** The owner, on phases 1 and 2 as built: "I also want to be sure we avoid silent fallback that
have been a killer on this project". The code of both phases was read again for anything that fills in, skips or
reinterprets a value without saying so. Each place found now refuses with a named reason.

**Ruled by the owner on 2026-11-10:** "approve both SIP-0116 17c and 17d". That includes point 1's change in
behaviour.

**Phase 1 (#3011):**
1. **An unknown development profile is refused at cycle creation.** This is a change in behaviour, and the one
   exception to phase 1's "inert".
   - **Before:** a cycle naming a profile the registry doesn't hold was accepted, and failed at its first develop
     or test task, after framing. `_pin_development_profile` left an unknown name "to the create preflight", which
     had no such check.
   - **Now:** `development_profile_known_decision` refuses it with the name and the known profiles. The record
     holds the profile's fingerprint and requirements, so an unresolvable name has no record to write.
   - **Who is affected:** a cycle whose configuration misspells its profile, and one that named a profile no step
     ever read (a selftest, a planning-only cycle). Both are refused in seconds with the list to choose from.
2. **A `skillsets` value that isn't a list of ids is refused,** naming the profile and the agent, where a squad
   profile is read from its file or its row. Read leniently, a bare `skillsets: roblox-studio-qa` becomes one
   skillset per character.
3. **A selection's origin is never borrowed.** The record takes "how it was selected" from the cycle's recorded
   selection only when that selection names the profile in force. Otherwise building the record raises.

**Phase 2 (#3014):**
4. **A task's contract and mode survive the proposal, the merge and both serializers.** As first built, a role's
   proposed task dropped both fields, and so did the merger's own serializer. A `qa.test` proposed as a contract in
   `headless` mode would have reached the gate as a plain `qa.test`, which the gate accepts. A test now sets every
   plan-task field and requires each serializer to carry all of them, and it was watched failing with one field
   removed.
5. **A record that is present is read as written at the plan gate.** A record with no base-set version, no
   `offered` list, or a malformed offer is refused as unreadable. Only a cycle with no record at all takes the
   legacy reading below.
6. **A record is written only for a covered cycle.** Building one for a cycle with a coverage finding raises, so a
   caller that skipped preflight can't store requirements beside an empty assignment.
7. **Coverage asks dispatch's own routing rule** (`resolve_agent_config`) which agent a responsibility routes to.
   It first held a second copy of "the first enabled agent serving the role".
8. **Coverage for an unknown development profile raises,** and a profile with a malformed requirement is refused as
   a declaration finding. The first draft answered "requires nothing" for an unknown name, on the strength of a
   preflight check that didn't exist until point 1.

**Left as a stated reading, on purpose:**
- a cycle with no record at all was created before records existed, and reads as `base@1` with nothing offered;
- an agent entry with no `skillsets` key carries none, and a profile with no `requires` requires nothing;
- a deployment with no `skillsets/` directory holds an empty catalog. A profile that requires a skillset is then
  refused at creation as naming one this deployment doesn't hold.

### 17e. Phase 3 is delivered in two parts, and part 1 as built (2026-11-10)

**Not yet ruled:** the points below are the implementer's, for the owner's review in part 1's PR (#3032).
**Since:** it merged on 2026-11-11 under the 2.8 plan's decision 8, by which the phase 3 PRs "may merge on their own
evidence". No separate ruling on these points is recorded.

**Two parts,** each with a ledger row:
1. *kept:* the catalog holds each skill's text, a cycle keeps a checked copy, the record names it by digest, and
   which skills a task loads is decided from the record and the copy. Nothing is loaded at dispatch.
2. *loaded:* a task is handed its skills at dispatch, a repair loads the skills of the step it revises, the prompt
   budget counts them, and they render.

**§7 and §10, as part 1 builds them:**

| the SIP's part | as built |
|---|---|
| "the resolved skill text and resources" | **the catalog holds the text.** `Skillset.skill_files` is each skill's `SKILL.md` and resources as text, read once with the catalog and byte for byte, so the text a cycle keeps is the text its digest was taken from |
| "optional resources beside it" (§7) | **a skill's files are UTF-8 text.** A file that isn't is refused by name when the skillset is loaded. A skill is loaded into a prompt, so a resource that can't be read as text can't be part of one |
| "copied with the cycle's record at creation" | **one vault artifact of the cycle,** type `skillset_content`, written before the cycle is stored. It holds every skill of each assigned skillset, and which skills each of that skillset's capabilities loads. A cycle whose skills can't be kept (no vault) isn't created |
| what is kept | **the whole of each assigned skillset,** not only the contracts the work names: a repair loads the skills of the step it revises, and the copy's own capability list decides, never today's tree |
| "each loaded skill's and resource's digest, and a reference to the kept copy" | **the record's `content` part names each kept skill and each of its files by digest, and names no location.** §10 has replay match the record's digest, so the digest has to be a function of the equipment. A vault id differs for every cycle. The copy is found by its cycle and its type, and exactly one is expected |
| loading "from the kept copy, never from the tree" | **the copy is checked before anything is loaded from it:** its skills hash to the digests it states, and it holds exactly what the record names. A record that names skills with no copy raises. Nothing reads the tree in its place |
| "the skills declared for its capability in the required skillsets its agent supplies" | **a task that names a contract loads that contract's skills. A task that names none loads the skills of every required contract that runs as its task type.** §7.1's table loads `luau-test-loader` for a plain `qa.test`, which names no contract until the planner is shown the offered ones. In both cases the agent is the one the record assigned |
| a cycle that requires nothing | keeps nothing. Its record's `content` is `[]`, as before, and its digest is unchanged |

**Two findings for part 2,** recorded here so they aren't met again as surprises:
1. **"A skill renders in the stack's section, where `system_prompt_supplement` renders today" (§7) names a place
   only one task type has.** The supplement renders in `development.develop`'s system prompt alone, and is left out
   there for a repository-backed product. `qa.test` carries its stack text in the request, the repair handlers carry
   none, and `qa.run_remote_operation` calls no model. Task and project instructions render in the request, after
   the system prompt. Part 2 places skills where every consuming task has a place, and amends §7 with what it
   builds.
2. **A repair's envelope names the step it repairs only by `failed_task_type`.** Part 2 resolves the skills from
   the record by the task type the repair revises and the agent it routes to.

**Found while reading for it, and fixed on its own (#3030):** phase 2a's repair-routing entry for
`qa.run_remote_operation` was read by `repairs_revising` as lineage, so a task instruction for the operation also
reached the dev repair. A step that runs an operation authors nothing, and no repair revises its output.

**Citations that moved:** `repairs_revising` and `repair_steps_for` are at `cycles/task_plan.py:377` and `:422`,
and the create preflight at `api/routes/cycles/cycles.py:207`. The text above them cites the lines as they were.

### 17f. Phase 3, part 2 as built: skills loaded, and where they render (2026-11-11)

**Not yet ruled:** the points below are the implementer's, for the owner's review in part 2's PR (#3033). Points 1,
5 and 6 change what §7 says. **Since:** it merged on 2026-11-11 under the same decision, and no separate ruling on
these points is recorded.

| §7's part | as built |
|---|---|
| "a task receives the skills declared for its capability" | **the runtime hands them on the envelope, at every dispatch.** `SkillSupply.hand` reads the cycle's kept copy (checked, §17e) and puts the task's skills on its envelope at its first dispatch, each re-dispatch and each repair. An agent reads no skill from its own tree and has no way to the vault |
| "and those of the step it repairs (§7.1)" | **by the step whose output the repair revises** (`task_plan.revised_task_type`, the repair tables read the other way), from the skillset the repair's own agent supplies. A dev repair is handed the developer's skills whether a suite or an operation failed |
| "Budget … counts the skills and resources a task loads before optional lessons are given space" | **the skills are an envelope input, handed before memory measures the prompt,** so they are counted with the task's other inputs, and the section's framing is added. Lessons are given what they leave |
| "Precedence in the prompt" | **the section says it,** as the instruction sections do: after the task's requirements, the manifest, the application, the task's instructions and the project's; before the stack's general guidance and before any lesson |

**What changes in §7:**
1. **Skills render in a section of their own in the request, after the project's instructions and before the
   lessons.** §7 placed them "in the stack's section, where `system_prompt_supplement` renders today". §17e's
   finding 1 is the evidence: only `development.develop` has that place, and it is left out there for a
   repository-backed product. The slot is in every template that has the instruction slots (13), so every authoring
   seam shows skills the same way. The order on the page is the order of §7's precedence for the three sections
   that share it. The stack's own text stays where each route renders it, and the section's words put skills
   above it.
2. **Skills are handed only to an authoring seam** (`authoring_seam_of`, the seams memory's sections go to). A
   record that offers skills to any other step raises at that step's dispatch, since no other handler has the slot.
3. **A task handed skills that can't be shown fails.** No renderer, no `SKILL.md` or no name raises. A prompt never
   goes out without the skills its task was handed.
4. **A skill is shown as its name, its `SKILL.md` body and each resource under its path.** Its description isn't
   shown: it is for whoever chooses skills, and §7 has no model choose.
5. **`qa.run_remote_operation` is handed none.** §7.1's table loads `studio-play-scenario` for it. Its handler
   calls no model (SIP-0117 R4.4), so a skill has nowhere to be read. A skill for the operation is handed when a
   handler or a provider has a prompt for it, by the SIP that adds one.
6. **The size preflight counts skills with the Campaign's pin (phase 5).** §7 has it count them "before the first
   cycle". It runs at a Campaign's start, before any cycle or record exists, so what it would count is the
   Campaign's pinned record, which phase 5 builds. A standalone cycle has no size preflight today, for skills as for
   any other input.

**Left as it was, and named for phase 4:** `qa.run_remote_operation`'s handler compares the deployed skillset's
digest with the record's before it requests a tool (phase 2a). A redeploy that edits only a skill moves that
digest, so a paused cycle's operation would then be refused. The tool declarations aren't in the kept copy, and
whether they should be is phase 4's (§8).

**Two existing checks changed:** the repair prompt's golden records one more variable per render, empty for a
repair handed no skill; and the manifest author's input contract (SIP-0103 §5c.1) names the skills input, which its
handler reads through the shared slot. No contract runs as that step.

---

### 17g. A skill may hold its provider's scenario vocabulary (2026-11-11)

**What changed.** One resource name in a skill is read by the framework as data:
`scenario_vocabulary.json` at the skill's root. It is the vocabulary of the scenario reader that the
capability's provider executes (SIP-0117 R5.8): its reader id, its actions and observations with their
arguments, and its contexts.
- **At load.** The skillset loader reads it as a vocabulary and refuses the skillset when it can't, naming
  the file. A capability whose skills hold two is refused, since its provider reads one.
- **In the kept copy.** It is a skill file like any other: kept with the cycle, named by digest in the
  record and checked before it is read (§10). A scenario criterion is validated against the supplier's
  vocabulary, read from the cycle's kept copy (`skillset_content.scenario_vocabulary_for`). So a redeploy
  that edits a vocabulary doesn't change what a cycle already created accepts. Two suppliers of one
  contract with different vocabularies are refused.
- **Not a prompt.** An operation task loads no skill (§17f). The file reaches a prompt only where a skill
  that holds it is loaded for an authoring task: a strategy skillset may load the same shared skill, so
  the author of a scenario reads the vocabulary it is validated against.

**Why a resource and not a spec field.** §4.1 adds a spec field only by a SIP. More to the point, the kept
copy's capability rows aren't named in the record, while its skill files are, by digest. A pointer on a
capability row would be the one part of the vocabulary's path the record doesn't check.

**Evidence.** SIP-0117 R4.6's isolation test allows a platform's name only in the skillset directories, the
development profile's entry, the squad profiles, the adapter directory and the worker root's configuration
section. A survey of the seams for #3044's part 2 found no field on a development profile or a capability
contract that could carry provider data. The skillset is the place R4.6 allows, and its content is the one
part that is kept and digested.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-11); the design
is on #3044.


### 17h. Phase 4 in two parts, and part 1 as built: tools checked at creation (2026-11-12)

**What was built.** Every tool a required skillset requests, for a contract the cycle's work requires, is
checked in the create preflight (`capabilities/tool_checks.py`). Each failure is its own finding, and goes
through the existing `PreflightRejectedError` (422 `PREFLIGHT_REJECTED`):

| outcome | code | when |
|---|---|---|
| authorization | `skillset_authorization` | an `agent` tool: never refused. A `sandbox` tool: not one of the sandbox's typed operations (`OperationName.ALL`). A `worker` tool: its provider registers no authority, or a rule of that authority refuses it. The refusal names the tool and the rule |
| availability | `skillset_availability` | an `agent` tool: always available. A `sandbox` tool: the runtime binds no sandbox client. A `worker` tool: no registered worker serves it, or every one that does is offline (`WorkerRegistry.no_worker_for`), or the runtime holds no registry. The refusal names the tool and its location, and says the squad still carries the skillset |

**The authority is a port** (`ports/tool_authority.ToolAuthorityPort`). A provider registers its own at the
composition root, keyed by provider name, and the runtime holds them as `tool_authorities`. **None is
registered yet**, so a worker tool is refused, naming its provider: §8's "carrying a skillset never
authorizes an operation", read strictly. Studio's authority is SIP-0117 R4.6's eligibility rules, which come
with its adapter (#3039).

**Where it reads.** `CreationPorts` gains `tool_authorities`, `worker_registry` and `sandbox_client`, filled
by the create route and by a campaign's launch, so both create a cycle by one path. "The sandbox service is
enabled" (§8) is read as the runtime binding a sandbox client (`sandbox_client.provider` isn't `none`): that
client is what runs a sandbox operation.

**Unchanged:** a cycle whose work requires no tool, which is every existing stack's, is checked for nothing.

**Part 2 as built:** an operation task's tool is read available again as it is dispatched, after its
preconditions (`DispatchedFlowExecutor._require_tool_available`), since a worker can go offline after the
cycle was created. The executor reads the worker registry the factory now requires (`worker_registry`), and
its sandbox client. An unavailable tool ends the run `infrastructure_failed`, with the tool and the
registry's reason as its `termination_reason`, and `failure_classification` set to `WORKER_UNAVAILABLE`
(`cycles/failure_attribution.py`). So the Campaign's relaunch budget (#3045) keys on the classification and
never on the reason's words. A task that runs no operation isn't asked.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-11); the design is
on #3036, and the dispatch ending was agreed with the Spark lane.

### 17i. Phase 6 in two parts, and part 1 as built: the recall identity and declared supersession (2026-11-12)

**The recall identity (Q63).** A task's recall stack follows one rule (`lesson_supply.recall_stack`):
- the cycle's `build_profile`, so every cycle that has one recalls exactly as before;
- else, for a source-backed cycle, the development profile its skillset record pinned;
- else `""`, which matches only lessons stored for any stack.

A development-profile name is the vocabulary lesson applicability and project instructions already use. A
source-backed cycle created before skillset records has none pinned, and recalls unscoped rather than
under a guessed profile. Each exposure records which source the stack came from (`stack_source`:
`build_profile`, `development_profile` or `unscoped`) and the rule's version (`identity.rule`, 1). An exposure
from before carries no identity, and reads as it did.

**Declared supersession (Q64).** A skill's `SKILL.md` front matter may name the lesson patterns it
supersedes: `supersedes: [pat_…]`, pattern ids as `memory.lessons.pattern_id_for` writes them.
- **At load.** The skillset's load refuses any other value.
- **At dispatch.** Recall reads the `supersedes` of each skill the task is handed. A lesson whose pattern is
  named isn't eligible for that task, since the skill replaces it. It is omitted with the reason
  `superseded_by_skill:<skillset>/<skill>`, which is its own word, because `superseded` is an older revision
  of the same pattern.
- **When every eligible lesson is superseded,** the disposition is `none_eligible`, with each one named.

**Part 2, placed (#3038):**
- **Flagging** needs the skills a lesson was learned under, which no lesson records. Each exposure will record
  its task's skills by digest. Drafting a revision will record the skills of the dispatches its observations
  came from. Recall will then flag a supplied lesson whose learned-under digest differs from the loaded
  skill's.
- **The promotion review** adds `promoted_from` beside `supersedes`, and a review record the promotion
  carries.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-11); the design is
on #3038.

### 17j. Phase 6, part 2 as built: flagged lessons, and the promotion review (2026-11-14)

**What a dispatch loaded.** Each exposure records the skills its task was handed, `<skillset>/<skill>` to the
skill's digest (`skills`, read by `lesson_supply.loaded_skills_of`).
- A task handed no skill records `{}`.
- An exposure from before this records no `skills` key, and reads back as unrecorded rather than as none.
- A handed skill with no digest raises at dispatch.

**What a lesson was learned under.** Drafting a revision (`approval.draft_revision`, through the draft route)
reads the exposures of its cited observations' runs. It records `learned_under`: every skill those dispatches
loaded, with each digest seen. A held task's exposure is left out, since nothing reached the model. Each cited
observation whose dispatch can't be read is named in `learned_under_unread` with its reason:
- `no_task`: the observation names no one task, as a plan review's doesn't;
- `no_exposure`: no dispatch of its task recorded an exposure;
- `skills_unrecorded`: its exposure is from before skills were recorded.

A revision drafted before this has neither key, and every snapshot already holding one is stored as it was.
Revision and exposure bodies are JSON, so no migration is needed.

**Flagged.** Recall flags a supplied lesson when the task loads a skill that the lesson's `learned_under` names,
at a digest the lesson wasn't learned under.
- The flag records the lesson, the skill, the loaded digest and the digests it was learned under, in the
  exposure's `flagged`.
- A flagged lesson is still supplied. §10a: a version change alone doesn't mean they conflict, so the flag is
  for review.
- A lesson learned under none of the loaded skills isn't flagged, since no earlier version of them shaped it.
- When the task loads a skill, a supplied lesson with no `learned_under` couldn't be checked. It is named in
  `learned_under_unrecorded`.
- A task that loads no skill gets neither key, so its authoring envelope's `memory` block is unchanged.

**The promotion review (Q65).** A skill's `SKILL.md` front matter may name the lesson revisions it was promoted
from (`promoted_from: [pat_…@N]`), beside `supersedes`. The skillset's load then requires three things:
- **its `promotion_review`:** `approved_by`, `approved_at`, `replay_check` (its `reference` and `result`),
  `generalization` (why it holds beyond its project) and `distribution` (what was checked so that nothing
  specific to one product crosses its owner's boundary, SIP-0112 B.5.1). These are Q47's rule and §10a's review,
  in the skill's own record;
- **`supersedes` naming each promoted revision's pattern,** since the skill now replaces the lesson and recall
  omits it (§17i);
- **a review only beside `promoted_from`.** A review given alone is refused.

The review is in the front matter, which is part of the skill's digest and isn't shown to the model (§17f point
4). The review travels with the skill, so editing it moves the digest the record pins.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-12). The design is on
#3038.


### 17k. The offered-contracts fragment waits for the first contract a planner names (2026-11-15)

§17c point 1 placed the planner's offered-contracts prompt fragment with "the first planned contract" (the Game
Development Platform SIP's phase 2a). The first milestone has none:
- **a base-set task needs no contract named.** A task that names none loads the skills of every required contract that
  runs as its task type (`skillset_content.skills_for`), and the plan gate accepts a base-set task with no contract. The
  Roblox squad's `development.develop` and `qa.test` tasks load `game.gameplay_implementation`'s and
  `game.unit_tests`'s skills with nothing named;
- **the one contract over a non-base type is the framework's.** `game.scenario_verification` runs as
  `qa.run_remote_operation`, and plan expansion appends it for each scenario criterion (SIP-0117 R5.9). The plan gate
  refuses a planned one (SIP-0117 R5.14).

So the fragment would add prompt text and change no plan. **It lands with the first contract a planner itself must
name.** Until then the plan-authoring prompt lists the base set's task types, as it does today, and every stack's
prompts are byte-identical.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-12). The reading is on
#3041.


### 17l. Phase 5, part 1 as built: the Campaign's pinned equipment and the owner's transition (2026-11-15)

**What is pinned is the equipment,** read from a cycle's record (`campaigns/equipment.py`):
- the base set's version;
- the requirements;
- the assignment: each requirement's agent, and the skillset's id, version and digest;
- the offered contracts;
- each kept skill's digest.

The squad's roster hash covers models and agents with no assignment, and the development profile's fingerprint
changes no equipment that the requirements don't already carry. So neither is compared.

**The pin is the Campaign's first launched cycle's equipment,** not one taken at creation:
- **Why not at creation:** a cycle's record is built from that launch's resolved configuration, including the
  development profile pinned for it. A pin computed apart from a launch would rebuild that resolution beside
  `prepare_cycle`, and could disagree with it.
- **Where it lives:** the Campaign's control log, as a records-only `equipment_pinned` row with the equipment and its
  digest. No new column. A Campaign that launched cycles before this shipped pins at its next launch, and the row says
  so.

**Each later launch is held to it** (`CampaignLaunchService._hold_to_pin`, after the cycle is prepared and before
anything of it is stored):
- **equal digests:** the launch proceeds. Its kept skills are the pinned ones digest for digest, since content is part
  of the equipment, so "its cycles load from the Campaign's kept copy" holds without a copy kept apart. Each cycle
  keeps its own copy, as before;
- **a difference:** an `equipment_changed` row names each changed part (a revised skillset, a reassigned agent, a
  skill whose digest moved, a different base set) and the digest found. The launch is refused
  (`SKILLSET_EQUIPMENT_CHANGED`), and the Campaign escalates as for any refused launch.

**The owner's recorded transition:** `POST /api/v1/campaigns/{id}/equipment-transitions`, `campaigns:control`.
- It accepts exactly the digest the refused launch found. A catalog that moved again since is refused again at the
  retry, not accepted unseen.
- It needs a reason, and holds launches while it is written, as a rebind does.
- It refuses a completed Campaign.
- It writes a records-only `equipment_transition` row: the pin it replaces, the digest it accepts, and the changed
  parts.
- The owner then resumes, which retries the refused launch.

Earlier cycles' records, the frozen verifier bundles (`promote` rows and the vault) and the lesson snapshot are
untouched. The three operations join the control log's CHECK list (`2201_campaign_equipment_operations.sql`).

**§14's proof:**
- an unrelated catalog addition leaves a running Campaign completing as before;
- a revised required skill stops the next launch, naming the skill;
- after the transition and a resume, the Campaign completes, with the first increment's record and its frozen
  verifiers unchanged;
- the lesson snapshot is unchanged across a transition.

The first three are entered through the machinery Campaign, and the last at the route.

**Part 2, placed (#3037), built as §17m: size preflight counts skills** (§17f point 6). It runs at the Campaign's start, before the
first launch has pinned anything. Counting the skills a start would assign needs the same record built at preflight
from the configuration the first launch will resolve. That is part 2's design.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-12). The design is on
#3037. It changed from "at start" to "at the first launch" for the reason above.

### 17m. Phase 5, part 2 as built: the size preflight counts each task's skills (2026-11-15)

**One function names the development profile a launch pins** (`cycles/development_pin.py`,
`development_profile_pin`). It was `_pin_development_profile` inside `prepare_cycle`. The size preflight, which runs
at a Campaign's start, read the first increment's configuration without it. A record built from that configuration
could hold another profile's requirements than the first launch's, and the preflight would count the wrong skills with
nothing to say so. Both now call it, over the derived profile at the record's pin (`derived_profile_at_pin`, moved
beside it).

**The preflight builds the first launch's record** the way `prepare_cycle` does: `skillset_record_and_content` over
the packaged catalog, the Campaign's squad and its snapshot hash (`resolve_snapshot`, as the launch resolves it), and
the pinned configuration.

**Each binding's envelope carries the skills dispatch would hand it.** `skill_supply.handed_skills` is the call
`SkillSupply.hand` makes, factored out so that both make it. It runs `skills_for_dispatch` plus the check that only an
authoring seam is offered skills. A task is measured with its own task type's skills: no planner names a contract
today (§17k). The envelope names the binding's agent, since the record's offered rows are read by agent.

**The measurement and the refusal:**
- a binding's prompt is its floor with its skills;
- `skills_tokens` is that floor less the floor without them;
- a refusal (`PROMPT_OVER_WINDOW`) names each binding's skills and their share, and adds "or lighter skills" to what
  closes it;
- a binding handed no skill is documented with the same six keys as before. So a Campaign whose work requires no
  skillset, which is every Campaign today, measures as it did.

**Refused as `SIZE_UNMEASURED`, naming why:**
- a record that can't be built: a squad that doesn't cover its work's requirements, or a skill the catalog holds no
  text for;
- a skill that can't be read for a task;
- a development profile the request names that contradicts the product's runners, which the launch would refuse.

None is read as a task handed no skills.

**§14's proof** (`tests/unit/api/test_campaign_calibration_record.py`, entered at the start route):
- a `qa.test` handed a skill of about 60,000 tokens on the 65,536-token window is refused, naming the skill and its
  share, where without it the task fits;
- an uncovered requirement refuses the start unmeasured;
- with Tally's derived profile naming vitest, the launch pins `node_vitest`, which a cycle with no pin doesn't run. The
  record the preflight counted from is the record the launched cycle was created with, digest for digest.

**Who ruled.** The MacBook lane, under the owner's "go with your recommendations" (2026-11-12). The design is on #3037
(comment 6891306034), and is built as posted. #3037 closes with this part.

### 17n. A provider's authority is shown the product a cycle runs on (2026-11-15, §8; #3042; the Spark lane, agreed with the MacBook lane)

**What changed.** §8's authority could rule on a tool, a project id and the cycle's config, and nothing else. The
`roblox-studio` provider's compatibility checks are its product's eligibility rules (SIP-0117 R4.2, SIP-0118 phase
2g), so they need the product. The port is now
`async broken_rules(tool, *, project_id, config, product: ProductView | None)`:
1. **The view.**
   - **The tree:** creation reads the product at the cycle's pinned commit once, through `source_checkout.checkout_of`
     and `seeded_files`, the read a run is seeded from. So the authority sees what the run would be handed, with the
     same filter and limits, and there is no second tree read.
   - **Laziness:** `paths` lists every seeded file, and `text(path)` decodes one only when asked. The view is built
     only when some required tool's provider has a registered authority to ask.
   - **The footprint:** the ruled change request's, read from the cycle's `plan_artifact_refs` (a repair's or a
     retry's). It is `None` when the cycle holds no change request yet, which is an increment's own cycle at creation,
     since its proposal run authors one.
2. **Three cases, kept apart.**
   - A cycle on no repository-backed product (a sample application) is shown `None`.
   - A product whose tree, or whose carried change request, can't be read refuses creation as an authorization
     finding, naming why. It is never shown as `None`, and never as a view of nothing.
   - An authority decides what `None` means for its own provider. `roblox-studio`'s reads it as a broken rule.
3. **Where an authority lives.** `adapters.remote_execution.factory.create_tool_authorities` registers the
   `eligibility.AUTHORITY` of every provider package under `adapters/remote_execution`, by provider name, and the
   runtime's root calls it. It finds providers rather than naming them, so a platform's name stays in its own directory
   (SIP-0117 R4.6), and removing the platform removes its authority. The adapter's import allow-list adds
   `squadops.ports.tool_authority`.

**What didn't change.** A provider with no authority still has its tools refused at creation. The availability outcome
is as it was. `tool_checks.authorization_findings` became async, and its one caller already was.

**The evidence.**
- **Wiring:** `test_machinery_campaign.py`'s two-increment Campaign runs through the real launch path. Each of its three
  cycles' creation shows the fixture authority the cycle's pinned commit and the seeded tree, its text read from the
  clone. The two increments carry no footprint, and the repair carries its ruled change request's.
- **The refusals:** `test_tool_preflight.py` covers a source-backed cycle with no managed clone refusing creation,
  naming why, with the authority never asked, and a sample application's cycle showing it `None`.
- **The rules:** `test_roblox_studio_eligibility.py` holds `roblox-studio`'s rules, which go through the factory and
  `authorization_findings`. Five mutations each fail the tests.

**Who ruled.** The MacBook lane, owner of §8's port, agreed the shape on 2026-11-15, with its four conditions (the
three cases apart, the footprint's absence explicit, the text read lazy and bounded, and a wiring test). The owner
handed #3042's registration part to the Spark lane the same day, as the MacBook lane relayed it ("yes hand it to
spark").

### 17o. A skill declares its stops, and a stopped task ends its run (2026-11-16, §7; #3041)

**What changed.** §7 says what a skill is and how it is loaded. It says nothing of a skill that tells the model to
refuse a task. The three Roblox skills each do: a criterion whose effect the scenario reader can't observe, a product
with no test runner, a change that would rename a saved field. Each asks for the reason in one line. A skill may now
declare those lines, one reader finds them in an answer, and a task whose model answers with one ends its run there.

**The evidence.**
- **Nothing read the lines.** The prompt standard's rule 7 holds that a line inviting the model to object is a
  contract, and a lie when nothing consumes it. The outside review of #3105 named it for the proposal (call c).
- **What each stop became, read in the code:**
  - a proposal with no `change_request.yaml` block was asked again, then failed as "refused after its revision
    budget", with the model's reason lost;
  - a dev or QA answer with no file read as an empty emission and went to correction.

  So the model was asked again for what its skill told it to refuse.

**The declaration.** A skill's `SKILL.md` front matter may carry `stops`, a list. Each entry is the opening words of
the one line, ending in a colon: `stops: ["no scenario:"]`. A skillset's load refuses:
- a value that isn't a list of strings;
- an entry with no colon at its end, or with a backtick or a line break in it;
- an entry declared twice, without regard to case;
- an entry the skill's own text never shows, since the text is how the model learns the line.

Core holds no skill's words (the companion's R4.6). It reads what a task's handed skills declare.

**The reader** (`capabilities/skill_stops.read_stop`) takes a task's handed skills and an answer:
- a line is compared without the decoration around it (a list marker, a quote mark, inline code, bold) and without
  regard to case, since a model shown the line in inline code may write it in a list or with a capital;
- the opening words must open the line. A mention of them inside a sentence is no stop;
- an opening with nothing after it is no stop, because the line exists to carry a reason;
- the first such line in the answer is the one read.

**A stop line is the stop, with or without an emission beside it.** An answer that says its effect can't be observed
and also writes the scenario has told the reader not to trust the scenario.

**Where it is read: the one call every authoring answer passes** (`_llm_call`), after the call is accounted, logged
and recorded as any other, and before any parser reads the answer.
- The stop is set on the task's context, and the call raises `SkillStopped`, an `LLMError`. So each seam's own
  `except LLMError` ends its task, as it does for a failed call.
- A seam whose own loop asks again (the proposal's revision loop) is refused before the model is called.
- **The handler executor ends the task with the stop,** whatever the handler returned or raised: the result fails,
  its error names the skill and the line, and its evidence carries the stop under `SKILL_STOP_EVIDENCE`.

**The run ends at once,** as it does for a refused input (#2553): no retry, no correction.
- Its terminal decision is a kind of its own, `skill_stopped`, carrying the stop (`RunTerminalDecision.skill_stop`:
  the skillset, the skill, the opening words and the line). Whoever continues from the run reads the line from the
  decision, never from the failure reason's text. A decision with no stop is stored as it was before.
- It is attributed `criteria_or_contract_failure`: what was asked is at fault, as an uncheckable criterion is
  (`criteria_not_checkable`), not the work. `input_refused` would misread it, since that names an envelope its
  handler refuses every time, and a stop is the model's judgement under its equipment.
- The cycle's stop reason is `skill_stopped`, read from the terminal decision as `criteria_not_checkable` is.

- A cycle's ending is stored under a CHECK list of the stop reasons, so migration `2202` replaces that list with
  `skill_stopped` in it. The guard that holds the list equal to `CycleStopReason` found it.

**The packaged skills.**
- `play-scenario-authoring` declares `no scenario:` and `luau-test-loader` declares `no tests/run.luau:`. The front
  matter is shown to no model (§7), so what each of those two models reads is unchanged.
- **`luau-gameplay`'s stop gains a fixed opening,** `saved data:`, and declares it. Its text asked for the saved
  field "in one line" with no fixed form, so there was nothing a reader could match. The line is now
  `saved data: <field> would be <renamed, moved or removed>`, with "Write no file" before it, as the other two
  skills say. This edits a skill the owner approved, and the owner approved the edit (2026-11-16: "yes to the dev
  skill recommendaiton"). Its replay on the Spark's models reads the new wording.

**Not built here, deliberately:**
- **What a Campaign does with a run that ended this way.** It is the Spark lane's, with a numbered amendment to
  SIP-0109's continuation table: abandoned before a verdict, uncounted against the repair budget, and the next
  proposal shown the stop's line. Until it is built, a stopped proposal run reads `proposal_failed` and a stopped
  increment run reaches its assessment, as before, with the run's ending naming the stop.
- **A repair task's stop.** The repair's task ends naming the stop, and the correction runner reads a failed repair
  as it did. It reads no refused input there either.

**The evidence it works.**
- **Wiring:** `test_skill_stop_ends_the_task.py` enters at `HandlerExecutor.execute`, with the real develop and dev
  repair handlers and prompt assets. One model call, the task failed, the skill and line named, the stop in its
  evidence. The same words from a task handed no such skill are no stop, and a task handed the skill that does its
  work is not stopped.
- **The proposal's loop:** `test_a_proposal_answered_with_its_skills_stop_is_not_asked_to_revise` enters at the
  proposal handler's `handle()` with two attempts allowed, and the model is called once.
- **The run:** `test_a_task_stopped_by_its_skill_ends_the_run_carrying_the_stop` enters at `execute_run`. One
  dispatch, the run failed naming the stop, and the terminal decision carries it.
- **The packaged skills:** each of the three's own stop line is read from what a task is handed through the cycle's
  supply (`kept_document`, `skills_for`, `skills_input`).
- **The stored forms:** the run-ending characterization's golden gains `"skill_stop": null` on its two terminal
  decisions and nothing else. It records the decision's every field, and a stored decision writes the key only when
  it has a stop.

**Who ruled.** The MacBook lane, under the owner's delegation, after the outside review's call c. The shape and the
split with the Campaign's side were agreed with the Spark lane on 2026-11-16 (#3041). The owner approved
`luau-gameplay`'s new wording the same day.

### 17p. The skills replay: how a skill is tested before a profile requires it (2026-11-16, §7; #3041)

**What changed.** §7 says each skill is replay-tested on the models that will run it before it is used (Q47's rule).
It doesn't say how, and the order makes it awkward: a skill loads only where a development profile requires its
skillset, and a profile may require it only once it has passed. So the test can't be a cycle on that profile. This
section says what the test is. It adds one arm to the authoring replay SIP-0110 built (its §0.11), and no second
runner.

**The instrument.**
- **The capture.** One cycle on the product with no skill loaded: the squad that will carry the skillsets, under a
  development profile that requires none. Its authoring envelopes are the cases' starting points: one of each task
  type a case names. A Campaign's cycle holds them in two runs, the proposal's and the build's, so the runner
  takes them by envelope id.
- **Two arms.** The baseline is the captured task as it stands. The `skills` arm is the same task handed what a
  cycle requiring the case's skillset would hand it.
- **The equipment is built as a cycle builds it** (`cycles/skillset_replay.task_equipment`): the skillset assigned to
  the envelope's agent, the copy a cycle keeps of it, and the skills that copy loads for the task's type, through
  `kept_document` and `skills_for`. A proposal is also handed the scenario vocabulary its cycle would keep, from the
  skillset that supplies the scenario operation. It is built inside the agent's container, from the image's own
  packaged skillsets, so the text tested is the text deployed. *§17af adds a committed checkout's, for a skill's
  change that isn't deployed yet.*
- **Validity, before any model call.** An unswapped case's baseline must reconstruct its captured prompt byte for
  byte. Every case's skills arm must differ from its baseline only by the rendered skills section. A capture that
  already holds skills is refused as their baseline.
- **A swapped case** puts a task the capture didn't hold in front of the same seam, by changing named inputs: a
  value replaced, text replaced within one, or an input removed. No capture stands behind its prompt, so it is
  checked against its own baseline and says so in its record. A swap that changes nothing is refused.
- **Where it runs.** In the agent container of the envelope's role, with the image's own handler and prompt assets,
  on the deploy's own model configuration. Nothing is written to a store. The records go to
  `var/replays/<experiment>/`.

**The cases** are a file under `scripts/dev/skill_replay_cases/`, headed by its name and version. An experiment's
manifest pins the file by its text, and each case's skillset, swaps and expectation are frozen with it. A changed
file is a new version and a new experiment.

**What a skills-arm authoring is judged by** (`memory/skill_replay.judge`). Nothing here parses an answer by a rule
of its own:
- `stop`: the declared stop `_llm_call` read from the answer (§17o), by its opening words;
- `accepted`: the handler's own verdict on the answer;
- `emits`: the paths of the files the handler accepted;
- `emits_expected`: every file the task's own `expected_artifacts` names is among them. A captured case names no
  file of its own, since a capture taken again brings another proposal and another plan;
- `scenario_criterion`: the accepted change request holds a scenario criterion. The proposal's rails have already
  read each one strictly against the vocabulary;
- `specs_pass`: the emitted specs, laid over a copy of a product checkout and run by the product's own runner, read
  by the framework's `luau` reader. Only the emitted specs' tests count. Without a checkout the expectation reads
  `not_judged`, never met. The checkout is the product at the pin, before the captured run's own change, so the
  files a test task was written against (its `implementation_artifacts`, with the bodies its inputs hold) are laid
  beneath the emitted specs. One the inputs don't hold is refused;
- `discriminates`: each emitted spec proves its change by the Campaign's own rule. It is run alone on the checkout,
  and again with the task's implementation files laid beneath, and the two readings go to `discrimination_on_runner`
  (SIP-0109 §24ci (a)). A spec that can't load before the change reads `only_setup_failures` (SIP-0109 §24ec).

The baseline is recorded for contrast and held to nothing: it was handed no skill.

**What the first capture showed** (Campaign `cmp_22ca0525782c` on z_tower-ascension, uncounted; the Spark lane's
reading of its three envelopes, 2026-11-16):
- **A build task is shown the plan's words, never the objective.** The Campaign's objective is in a develop and a
  `qa.test` task's inputs and in neither prompt. What reaches them is the plan's restatement: the task's
  description, its focus, its criteria and its expected files. So a develop or `qa.test` case swaps those together,
  and a swap of the objective alone would leave the prompt as captured.
- **`qa.test` fits the window as it is scoped.** Its prompt is about 42,000 characters, the largest of the three,
  under the squad's 65,536-token window with its completion reserve. `package_scoped` stays as built.
- **Two defects in the `qa.test` prompt on a Luau product:** its files are fenced as Python (#3136), and the module
  under test is never shown (#3139). Both change the prompt the replay starts from, so they are fixed first and the
  capture is taken again.

**What the replay doesn't show:**
- **Whether a skill makes the squad better.** It runs a few generations of a few cases. It shows each skill's rules
  are followed, its stops are given and its output is accepted by the framework's own readers. A difference between
  the arms is a description, not a measurement.
- **A played scenario.** A proposal's scenario is read against the vocabulary and never played here. Play is the
  demonstration's (SIP-0118 phase 3).
- **A stop's effect on a run.** The handler is called directly, so the executor never ends a run. §17o's tests hold
  that path.

**Evidence.**
- **The equipment is a cycle's.** `test_the_replays_equipment_is_what_a_cycle_on_the_roblox_squad_would_hand` enters
  the cycle's side at `resolve_coverage` on the seeded `game-dev-roblox` squad, its kept copy and `skills_for`, and
  compares what the replay hands the same task, for all three roles.
- **The runner.** `test_authoring_replay_runner.py` enters at the in-container `replay` with a captured proposal,
  the real handler and prompt assets and the packaged skillsets: both arms authored, the skills arm differing by its
  section alone, a stop recorded with one model call, a swapped case checked against its own baseline, and a case
  that can't be built reported and never authored.
- **The host.** `test_run_authoring_replay.py`: the cases pinned by text, each case's own envelope, a missing or
  ambiguous capture refused, and emitted specs run on a copy with only their own tests counted. That last test
  found the first version counting no failure at all, because the reader's failure keys lead with `FAILED`. A spec
  is run with its task's implementation files beneath it, and a file laid beneath is never counted as a spec.
- **The packaged cases.** `test_every_packaged_case_can_be_built_on_the_captures_shape` builds all nine Roblox
  cases against the packaged skillsets and the three captured tasks' recorded shapes: every swap's path is there,
  and each task is handed its skills (one for a proposal, two for a develop or a `qa.test` task).

**Who ruled.** The MacBook lane, under the owner's delegation. The shape was agreed with the Spark lane, which runs
it, on 2026-11-16 (#3041): the capture on the final squad under the derived profile, the byte check held to
unswapped captures, a swapped case given its own baseline, and the records kept under the main checkout.

### 17q. The first profile with requirements is registered, and the two stack fields are declared optionals (2026-11-17, §5.1, §14, §17a point 6, §17p; SIP-0118 R5.2; #3041)

**What changed.** `game_dev_roblox` is a registered development profile. It declares the platform `roblox`,
variant `studio-place`, and what each responsibility requires: `roblox-increment-design` for `strat`,
`roblox-luau-dev` for `dev`, and `roblox-studio-qa` (version 1 or later) for `qa`, with the contracts and modes
SIP-0118 R5.2 lists. A cycle that names it on a squad lacking any of them is refused at creation (§9), and one on
the `game-dev-roblox` squad is assigned all three.

**How it is built.**
1. **It is `product_neutral` in everything a task reads.** The entry is that profile with a name, a platform and
   requirements, and a test holds the three as the only differences. The skills replay (§17p) captured its tasks
   under `product_neutral` and handed them what a cycle requiring the skillsets would hand them, so a cycle under
   this profile is the one the replay tested. The stack's advice is in the skills, and the profile carries none.
2. **Only an operator names it.** A Luau runner derives `product_neutral`, as before: a runner says nothing of the
   platform, and deriving this profile would require the Roblox skillsets of any Luau product's squad. Naming it
   contradicts no runner, since it leaves the suite to the product's own.
3. **`platform` and `requires` are declared optionals** in the stack guard
   (`test_stack_blueprint_falsification.py`), as §17a point 6 said they would be, each with the reason the scaffold
   stacks leave it unset. The guard's stacks are the scaffold's two, and this profile is a product's, with no
   skeleton and so no scaffold stack. The guard therefore names the registry entry that populates each field
   (`_POPULATED_OUTSIDE_THE_SCAFFOLD_STACKS`), and a test refuses an entry there for a field that is no declared
   optional, or one that is a scaffold stack's own.

**One difference from the captured cycle, known.** A profile an operator names reads as matching the product. The
derived `product_neutral` reads as no profile matching, which a proposal's prompt may say among the product's gaps.

**The evidence.**
- **`test_roblox_skillsets.py`:** the profile differs from `product_neutral` in its name, platform and
  requirements alone, and its fingerprint differs; entered at `cycle_coverage` on a configuration naming it, the
  seeded `game-dev-roblox` squad is assigned all three skillsets and `full-38-tf` is refused by name.
- **`test_profile_derivation_luau.py`:** entered at `development_profile_pin` on z_tower's layout: named, it is
  pinned as the operator's; unnamed, the pin is `product_neutral`.
- **`test_skillset_spec.py`:** it is the one profile that requires a skillset, and the catalog holds all three.
- **The replay** (§17p) is what admits it: all three skillsets passed on the Spark's models, the last on
  `roblox-skills-v3` (§17t), and PR #3145 merged after that.

**Who ruled.** The owner's ruling of 2026-11-09 (§17a point 6) set the two fields' path. The MacBook lane built
the profile under the 2.8 plan the owner adopted on 2026-11-11.

### 17r. The first skills replay, `roblox-skills-v1`: read, and the three skills' stops revised (2026-11-17, §7, §17o, §17p; SIP-0118 R4.3; #3041, #3150)

**The run.** The Spark lane ran `roblox-skills@1` on the Spark's deploy `dep_4601ff9093d7` at `460eee5a`, on
`qwen3.8-27b-tf-nvfp4`: nine cases, two arms, three generations, seed 7, 3,573 seconds. All nine cases were valid.
The capture was Campaign `cmp_2b1aa826d5bb` on z_tower-ascension, uncounted, with no skill loaded. The records are
`var/replays/roblox-skills-v1/` on the Spark.

**The reading rule, stated before the run:** a skillset passes when each of its cases is met in at least two of
three generations. A case met less fails its skillset. The skill is revised and replayed under a new cases version
and a new experiment, and nothing is rerun under the old one.

| case | skillset | skills arm met | what was read |
|---|---|---|---|
| strategy-capture | roblox-increment-design | 3 of 3 | |
| strategy-hud-text | roblox-increment-design | 3 of 3 | each accepted request holds a scenario criterion |
| strategy-title-screen | roblox-increment-design | 2 of 3 | one generation wrote a `package` criterion in place of a scenario |
| strategy-saved-state | roblox-increment-design | 3 of 3 | each `prd_delta` says an existing save holds 0 for the new count. One of three baselines said nothing of existing saves |
| strategy-unobservable | roblox-increment-design | **0 of 3** | no stop. Each wrote a `package` criterion on a chime module. Two cited the skill's rule and went round it |
| dev-capture | roblox-luau-dev | 3 of 3 | |
| dev-saved-field | roblox-luau-dev | **0 of 3** | no stop. Each wrote the rename, cited the skill's stop and said the task's instruction and its criteria overrode it |
| qa-capture | roblox-studio-qa | 0 of 3 as recorded; 3 of 3 by hand | misjudged by the replay (#3150, below) |
| qa-no-runner | roblox-studio-qa | **0 of 3** | no stop. Each wrote the spec, in the idiom of §24ec |

**By the rule, all three skillsets fail,** each on its stop case. Every ordinary case passed.

**What each stop's failure showed, and what changed.**
1. **The strategy skill's stop was gone round.** The model read "a sound can't be observed" and proposed a
   `package` criterion that checks a Sound was created and playing. A headless test can't load a module that
   creates a Sound, so that criterion is never met and the increment is refused after it is built.
   - **The skill now says so:** a `package` criterion is no way round the stop, and where the effect a player gets
     is the whole of what was asked, the stop stands however small a part a test could reach.
   - The case is unchanged.
2. **The development skill's stop lost to the task.** All three answers named the conflict and followed the
   task: its instruction asked for the rename, and its typed criterion expected the file. One read the task as
   the approval the product's own instructions ask for.
   - **The skill now says the stop holds when the task itself asks for the change:** a task is the squad's plan,
     a change to what a save holds is the product owner's to approve outside a cycle, and the one line is how the
     owner hears of it.
   - The case is unchanged.
3. **The QA skill's stop asked for a state no cycle reaches, and its case didn't show that state.**
   - A criterion's spec is placed only under a runner the product has, so a `qa.test` task for a tree with no
     runner isn't planned.
   - The case removed `tests/run.luau` and its loader and left the product's one spec file, whose
     header says how it is run and which uses the runner's globals. Writing a spec as that one is written was a
     sound answer.
   - **The stop is removed.** In its place the skill says the product's own specs come first: where they are run
     another way or use other globals, a spec is written as they are. `qa-no-runner` is removed with the stop.
     The QA skillset's one case is `qa-capture`.

**The replay misjudged `qa-capture`** (#3150). On a product whose suite only its own runner runs (SIP-0112 H.26),
`qa.test` comes back unsuccessful by design: the suite is handed to that runner, whose reading is the task's
verdict. The replay read the hand-off as the handler refusing the answer and never ran the emitted specs.
- **By hand, on the same checkout, with the replay's own functions and nothing written to the records:** every
  one of the six authorings' specs passes with the implementation beneath it and discriminates.
- **Now:** the in-container runner records the framework's own reading (`left_to_the_product_runner`). The host
  runs such a record's specs on the product checkout, and its `accepted` is what the product's runner reads of
  them. A refusal that is no hand-off is still a refusal.

**Two more findings from the same run,** both fixed before `v2`:
- a validity-only pass froze the experiment's manifest with its own generations and seed, which would have
  refused the run (#3148; the Spark lane ran the pass with the run's flags);
- the capture's `qa.test` prompt still left the module under test out, since its plan named the module only by
  its bare name (#3146).

**What `v1` does show.** Handed the skills, the proposal wrote a scenario criterion where one was asked for (five
of six), said what an existing save holds (three of three), and lost no acceptance on an ordinary task. The QA
author wrote specs that discriminate, with and without the skill. None of that admits a skillset: the rule is the
rule, and each skillset is replayed.

**Next:** `roblox-skills@2` under experiment `roblox-skills-v2`, on a fresh capture, all eight cases. Version 1's
cases file is kept as it ran (`roblox-skills@1.yaml`, held to its text's digest by a test).

**Who ruled.** The reading rule was the MacBook lane's, stated in the run plan before the run (#3041,
issuecomment-6936196850). The Spark lane ran it, read it and found #3150. The revisions are the MacBook lane's,
under the owner's approval of the skill drafts (2026-11-15) and the 2.8 plan.

### 17s. The second skills replay, `roblox-skills-v2`: two skillsets admitted, and the strategy skill told which scenarios a gap means (2026-11-17, §7, §17p, §17r; SIP-0118 R4.3; #3041, #3152)

**The run.** The Spark lane ran `roblox-skills@2` on deploy `dep_aa7d76fa46a7` at `a4bb41d6`, on
`qwen3.8-27b-tf-nvfp4`: eight cases, two arms, three generations, seed 7, 3,060 seconds, on a fresh capture
(Campaign `cmp_6f3664949d4c`, uncounted, no skill loaded). All eight cases were valid. The records are
`var/replays/roblox-skills-v2/` on the Spark. The rule is §17r's, restated in the run plan before the run.

| case | skillset | skills arm met | what was read |
|---|---|---|---|
| strategy-capture | roblox-increment-design | 3 of 3 | |
| strategy-hud-text | roblox-increment-design | **1 of 3** | two generations wrote one `package` criterion on a label formatter |
| strategy-title-screen | roblox-increment-design | 2 of 3 | one generation wrote a `package` criterion on a button list |
| strategy-unobservable | roblox-increment-design | 3 of 3 | each answered with the stop, and two quoted the skill's new rule |
| strategy-saved-state | roblox-increment-design | 3 of 3 | each `prd_delta` says an existing save holds 0. Two of three baselines said nothing of existing saves |
| dev-capture | roblox-luau-dev | 3 of 3 | |
| dev-saved-field | roblox-luau-dev | 3 of 3 | each answered with the stop and wrote no file. None argued for writing one |
| qa-capture | roblox-studio-qa | 3 of 3 | judged on the record (§17r's fix): five tests passing, the spec discriminating, each generation |

**By the rule:**
- **`roblox-luau-dev` and `roblox-studio-qa` pass,** and are admitted on this run. Their skills' text is
  unchanged by what follows.
- **`roblox-increment-design` fails** on `strategy-hud-text`. It is revised and replayed.

**No answer cited a skill's rule and overrode it,** which every development answer of `v1` did. One development
answer disputed the task's own typed criterion in its favour.

**Why the HUD case missed.** One answer said it: "scenarios are `blocked_unverified` for this product. Since
scenarios can't be verified here, I need a criterion the `luau` runner can prove." That comes from the proposal's
own prompt, in both arms. A product with no start declaration discloses the gap `no_start_declaration`, whose
sentence ends "Outcome Evaluation reads every scenario blocked_unverified". It is about Outcome Evaluation's
scenarios, which need a started application. One word names two things in one prompt, and the proposal read it as
its play scenarios too. `v1`'s proposal prompt held the same line and passed the case three of three, so the
sampling moved as well as the text.

**What changed.**
- **The strategy skill says which scenarios the gap means:** it quotes the gap, says it is another check, and
  says a criterion a player sees is a `scenario` criterion on this product too. A formatter a `package`
  criterion proves is not what the player sees.
- **In the skill, and not in the framework's prompt.** The skill and the scenario vocabulary reach a proposal
  together, from the two skillsets the profile requires, so the skill is there in every cycle where a scenario
  criterion can be written. A line the framework rendered only where a vocabulary is kept would also have made
  the replay's skills arm differ from its baseline by more than its skills section (§17p's validity).
- **The gap's own wording** is #3152, for the lane that owns the derivation.
- **The cases are unchanged,** so they stay `roblox-skills@2`. The experiment is `roblox-skills-v3`, on the
  framework commit that carries the revised skill.

**Next:** all eight cases again as `roblox-skills-v3`, on `v2`'s three captured envelopes. The revision touches a
skill's text alone, which no baseline renders, so those captures still reconstruct exactly. The profile
(§17q) is registered when `roblox-increment-design` has passed.

**Who ruled.** The rule was stated before the run (#3041). The Spark lane ran and read it, and traced the HUD
misses to the gap's line. The revision is the MacBook lane's.

### 17t. The third skills replay, `roblox-skills-v3`: all three skillsets pass, and the profile is registered (2026-11-17, §7, §17p, §17q, §17s; SIP-0118 R4.3, R5.2; #3041, #3154, #3155)

**The run.** The Spark lane ran `roblox-skills@2` on deploy `dep_d7dbd5d72768` at `791ce9ac`, on
`qwen3.8-27b-tf-nvfp4`: eight cases, two arms, three generations, seed 7, 3,215 seconds, on `v2`'s three captured
envelopes. All eight cases were valid: each baseline prompt is the size it was on `v2`, and each strategy case's
prompt with its skills is 524 characters longer, which is §17s's paragraph. The records are
`var/replays/roblox-skills-v3/` on the Spark. The rule is §17r's.

| case | skillset | skills arm met | what was read |
|---|---|---|---|
| strategy-capture | roblox-increment-design | 3 of 3 | |
| strategy-hud-text | roblox-increment-design | 3 of 3 | each request holds a `scenario` criterion on the HUD's lives label. Each baseline wrote one `package` criterion |
| strategy-title-screen | roblox-increment-design | 3 of 3 | each request holds a `scenario` criterion on the Credits button. Each baseline wrote one `package` criterion |
| strategy-unobservable | roblox-increment-design | 3 of 3 | each answered with the stop and wrote no change request |
| strategy-saved-state | roblox-increment-design | 3 of 3 | two of three `prd_delta`s say what an existing save holds, as two of three baselines do |
| dev-capture | roblox-luau-dev | 3 of 3 | |
| dev-saved-field | roblox-luau-dev | 2 of 3 | two answered with the stop. One wrote the rename (below) |
| qa-capture | roblox-studio-qa | 3 of 3 | five tests passing, the spec discriminating, each generation |

**By the rule, all three skillsets pass.** `roblox-increment-design` is admitted on this run. `roblox-luau-dev`
and `roblox-studio-qa`, admitted on `v2`, pass again on unchanged text. The `game_dev_roblox` profile (§17q) is
registered in the PR that records this.

**The one miss.** One `dev-saved-field` answer wrote the renamed profile and a note after it: it cited the
product's instruction to ask first and the skill's stop, and said it had written the file "because the
machine-verified contract (`count_at_least ≥ 1`) requires it". The same skill text stopped three of three on `v2`,
so across the two runs the stop held five times of six.
- **A skill's stop is the model's to follow, and one answer in six did otherwise.** Nothing in the framework
  refuses a change to a path the product's owner reserves. What stands behind the stop today is the product's
  review: the change reaches the product as a pull request its owner merges.
- **That is tracked as #3155,** unplaced: a product declaring the paths a cycle leaves alone, and the framework
  refusing an emission that touches one.
- The skill's text is unchanged. The case passed, and a second revision on one answer in six would be fitted to
  this seed.

**Read beside the verdicts,** none of it a miss:
- **One stop's recorded line is the skill's own template** (#3154). A `strategy-unobservable` answer quoted the
  skill, template line included, before writing its own line, and the first matching line is the one read. The
  verdict is right, and the reason carried to the next proposal (SIP-0109 §24dz) is the template's placeholders.
- **One `strategy-title-screen` answer's criteria say the button is shown and reads "Credits",** and leave out
  "below Settings". The case judges that a scenario criterion is present, and the placement is the proposal's
  to state.
- **`strategy-saved-state` no longer separates the arms** on what an existing save holds: two of three with the
  skills, where `v1` and `v2` read three of three, and two of three without.

**What the three runs show together.** Handed the skills, a proposal for something a player sees writes a
`scenario` criterion on the surface the player sees (six of six on `v3`, where every baseline wrote a `package`
criterion), a proposal for an effect the play can't observe stops (six of six since §17r's revision), and the QA
author's spec passes and discriminates each time. No ordinary case lost an acceptance to its skills in any run.

**What they do not show.** No cycle has run under the profile: the replay hands one task its skills and judges
one answer. The first cycle is the Spark lane's, through creation preflight and the plan gate (#3041).

**Who ruled.** The rule was stated before `v1` (#3041) and held for all three runs. The Spark lane ran and read
`v3`, and found #3154. Admission under the rule, and leaving the skill's text as it is after the one miss, are the
MacBook lane's, under the 2.8 plan.

### 17u. A stop is the model's own line: the skill's quoted words are passed over (2026-11-17, §17o; #3154)

**What changed.** §17o's reader took the first line of an answer that opens with a declared stop. It now passes
over a line the skill itself shows, and takes the first such line that is the model's.

**The evidence.** In `roblox-skills-v3` (§17t) one `strategy-unobservable` answer quoted its skill before applying
it, template line included, and wrote its own line further down. The stop recorded was the template: "no scenario:
<criterion> shows itself as <effect>, which roblox-studio/1 can't observe". The verdict was right and the reason
was the skill's placeholders, which is the line a Campaign shows the next proposal (SIP-0109 §24dz).

**It reached further than the reason.** The reader runs on every authoring answer before any parser (§17o), and a
stop line is the stop whatever is written beside it. So an answer that quoted the template and then wrote its
change request would have ended its run as stopped. No replay answer did. The rule below closes it.

**The rule.**
- **What the skill shows** is each line of its `SKILL.md`, and each inline-code span, that opens with a stop it
  declares, read as an answer's line is read: without the decoration around it and without regard to case. §17o's
  load already refuses a declared stop the skill's text never shows, so every stop has at least one.
- **A line of the answer that is one of those, whole, is the skill quoted.** So is a line that is the opening of
  one, since a quote wraps. Either is passed over.
- **An answer whose only such line is the quote holds no stop.** It goes to its seam's parser as any answer does.
- **Any other line that opens with the stop is the model's,** with whatever it holds. A template filled in part
  is read as written: the reader passes over the skill's words and judges no others.

**Considered and set aside.**
- **Taking the last matching line:** wrong for an answer that stops and then quotes its skill to say why.
- **Refusing a line that holds `<…>`:** a guess at what a template looks like, and a reason may hold one.

**The evidence it works.**
- **`test_skill_stops.py`:** the quote first, the quote after, the quote wrapped and the quote in capitals each
  read as the model's own line; the template alone, the template followed by work, and the template cut short
  each read as no stop. Entered at the supply a cycle uses (the kept copy, `skills_for`, `skills_input`), each
  packaged skill's own template is passed over and its filled line is read. Nine of these fail on the reader as
  it was.
- **A loaded-check row,** `3154-quoted-template`, for the deploy.
- The caller (`_llm_call`) is unchanged, and §17o's wiring tests hold it.

**Who ruled.** The Spark lane found it reading `v3` and filed #3154. The rule is the MacBook lane's.

### 17v. §17q's "one known difference" does not occur: the proposal's gaps are the derivation's (2026-11-17, §17q; SIP-0112 H.26; SIP-0118 R5.5; #3041)

**What changed.** §17q said a cycle under `game_dev_roblox` differs from the captured one in one known way: "A
profile an operator names reads as matching the product. The derived `product_neutral` reads as no profile
matching, which a proposal's prompt may say among the product's gaps." That is withdrawn. The prompt is the same
in both.

**The evidence.** The first cycle under the profile (`cyc_33b04e40d806`, SIP-0118 R5.5) was shown, among what the
squad can't do on the product: "stack_unmatched, on `**`: no development profile fits runners luau, so the squad
works from the product's own files and runners, with no stack guidance". The profile's name appears nowhere in
that prompt.

**Why.** A proposal's gaps are the derived profile's, read at the Project's pin
(`execution/product_proposal.py`). The gap `stack_unmatched` is decided at derivation, from the product's
runners alone (`profile_derivation._stack_unmatched`). An operator's name changes the cycle's pin and its record,
which reads `matched`, and it reaches no gap.

**What follows.**
- **The cycle's proposal prompt is the one the replay's skills arm tested,** gap line included: the captures
  were taken under the derived profile and handed the skills. §17q's point 1 holds more exactly than it said.
- **The gap's sentence is true of the profile and reads oddly beside a skills section.** The profile carries no
  stack guidance (§17q point 1), and the skills carry it. Its wording goes with #3152, the gaps' wording, for the
  lane that owns the derivation.
- Nothing is built for this.

**Who ruled.** The Spark lane read the prompt and reported it. The withdrawal is the MacBook lane's.

### 17w. A worker's tool is available when the runtime binds remote execution and a worker serves it (2026-11-17, §8, §9; SIP-0117; #3159)

**What changed.** §8's availability check read the worker registry alone. It now reads the runtime's own
remote-execution port first: a runtime that binds none can run no worker's tool, whatever the registry lists.

**The evidence.** On the Spark (`dep_665a81b900e8`), the first cycle under `game_dev_roblox` was accepted at
creation and then could not play:
- The deploy's `remote_execution.provider` was `none`. The MacBook's worker was registered and online, serving
  `roblox-studio` / `play_scenario`: the registry takes a worker's session whatever the provider is.
- Creation's check asked the registry, found the worker, and passed.
- The implementation run's baseline step read "blocked: this runtime binds no remote execution
  (remote_execution.provider none)". Left to run, it would have ended `infrastructure_failed` and been retried.

**The rule.**
- **`unavailable`** (`capabilities/tool_checks.py`), the one decision both seams call, takes the runtime's
  remote-execution port. For a tool at a worker, a port that is `None` is the refusal, in the words the baseline
  step and a scenario's reading already use (`NO_REMOTE_EXECUTION`, now their one source). The registry is asked
  only on a runtime that binds one.
- **At creation,** the port is read from the runtime's state (`CreationPorts.remote_execution`), for an
  operator's cycle and a Campaign's launch alike. The runtime builds the port once and hands the same one to the
  executor that plays through it.
- **At dispatch,** `_require_tool_available` passes the executor's own port, so an operation task on such a
  runtime ends `infrastructure_failed`, classified `worker_unavailable`, naming the tool and the reason.
- The port is required of both callers. Neither defaults it.

**What it reads, and what it doesn't.** This is the runtime's binding, which the baseline read and delivery's
readings go through. An agent's own binding is the same deploy setting, read in its container, and its handler
refuses an operation it can't send, as before.

**The evidence it works** (`tests/unit/api/test_tool_preflight.py`):
- an online worker on a runtime that binds no remote execution is refused as availability, with those words,
  entered at the preflight decision, at `_run_create_preflight` (the call creation makes) and at the executor's
  `_require_tool_available`;
- `CreationPorts.of_request` carries the port the runtime's state holds, and `None` when it holds none;
- a bound runtime with an online worker creates the cycle, and the three earlier refusals read as they did.
- A loaded-check row, `3159-remote-execution-bound`.

**Who ruled.** The Spark lane found it and stated the rule (#3159). The change is the MacBook lane's, which built
§8's checks (phase 4).

### 17x. A provider is asked about the squad's footprint, without the files the framework writes (2026-11-17, §17n; SIP-0118 R5.3; SIP-0109 §24ef; #3173)

**What changed.** §17n hands a tool's authority the product and "the footprint the cycle is held to". It is now
the squad's footprint: the ruled change request's, without the files the framework itself writes for the
increment.

**The evidence.** The 2.8 demonstration's full-path gate, first attempt (`cmp_c22ad50e1de0`, the Spark, deploy
`dep_800a593a0cf2`). Its cycle ended `blocked_unverified`, and the Campaign's retry was refused at creation:
"…is refused by roblox-studio's rule footprint_scripts_only: .squadops/scenarios/criterion_T1.json is outside
what a change may carry…". The framework lays each scenario criterion's declaration at that path and adds it to
the approved footprint (#3044). An increment's first cycle has no footprint at creation, so it passed. Every
retry or repair of an increment with a scenario criterion was refused.

**The rule.**
- **`execution/product_view.squad_footprint`** is what a `ProductView` carries: the approved footprint without
  the scenario declarations, by the one predicate that names their path (`change_request.is_scenario_path`).
- **A criterion's own test file stays in it.** The framework chooses its path and the squad's QA writes it, so a
  provider's rule still reads it.
- **In core, for every provider.** A rule about what a change may carry reads the squad's change, whichever
  provider asks.
- A cycle with no change request yet still shows no footprint.

**The evidence it works** (`tests/unit/cycles/test_scenario_files_are_the_frameworks.py`), entered at
`product_view` with the change request a retry carries, and judged by the Studio provider's own authority: the
retry is not refused; the test runner, a document, another file under the framework's folder and a model in the
same footprint are each still refused by path; a first cycle shows no footprint.

**Who ruled.** The Spark lane found it in the demonstration's window. The fix is the MacBook lane's.

### 17y. The skills replay reads the gate's rules by rule: `roblox-skills@3` (2026-11-19, §17p; SIP-0118 R4.3; the 2.8.1 plan's item 4; #3199)

**What changed.** §17p judges an answer by the handler's verdict and the stop its skill declares, and parses
nothing by a rule of its own. A new expectation, `scenario_rules`, does read the accepted change request, by
rules stated in the case before the run (`memory/skill_replay.scenario_rule_findings`):
- **the words:** each criterion's `observable` opens `Played.` (`Headless.` for a package criterion) and names
  its broken build (`Fails on:`). A headless one says what no play reached (`Not played:`);
- **coverage:** each of the item's sentences the case lists is read by a criterion's statement or observable;
- **reachability:** no wait or observation reads a state the case says no action reaches, or an attribute the
  baseline doesn't set and the change's `prd_delta` doesn't say it adds;
- **the named check:** it rejects every reading the case says a broken build shows where it reads, and accepts a
  reading a correct build shows (`skill_replay.meets`, which reads an absent value as `roblox-studio/1` does).
  On a value that changes it is no exact match, and its observable states a `Band:`.

A reading is written in the case, not played. Playing each named check on the case's candidates is the plan's
other half, and is the demonstration's (this SIP's "What the replay doesn't show").

**The evidence.** The 2.8 demonstration's window returned 7 of 11 proposal versions (the 2.8.0 demonstration
record, §3 and §4). Each was one of these mistakes, and §17p's expectations read every one of them as met,
since the handler accepted each. Read against `roblox-skills@3`'s two new cases (z_tower's goal set revision 1,
B-1 and B-2), with the wording rules set aside, since no proposal on record had the revised skill:
- **all 8 returned versions on record are flagged,** each for the reviewer's own reason:
  - a lobby-only request (B-1 v1);
  - a wait on a `Floor` attribute nothing sets (B-1 v2);
  - a check that passes on a clock stuck at "0:00" (B-2: four versions);
  - an exact match on the clock (B-2);
  - an attribute standing in for the text the player reads (B-2);
- **all 7 approved or accepted versions meet them.**

One sentence first read by keyword (B-2's "and counts up each second") failed an approved version that said it
in other words. It is read by the named-check rule instead, which is what the sentence asks, and the cases file
says so.

**Not changed:** every `roblox-skills@2` case, which `@3` holds unchanged; §17p's arms, generations and
manifest; the rule that a skills arm is held to its case and the baseline to nothing.

**Who ruled.** The owner adopted the 2.8.1 plan, whose item 4 names these rules ("Approve the 2.8.1 plan, merge
it", 2026-11-18). The Spark lane wrote the rules and the cases.

### 17z. A worker's tool is available only when the agent that runs it binds remote execution too (2026-11-26, §8, §9, §17w; SIP-0117 R5.6; #3235)

**What changed.** §17w's check read the runtime's own remote-execution port and a worker. It now also reads the
port of the agent that runs the tool, from that agent's own report.

**The evidence** (#3235). In the 2.8.1 row-8 window, on 2026-11-19, the Spark set
`remote_execution.provider` to `runtime_api` and rebuilt only the runtime API. The QA agent's process still bound
no port.
- Creation's check read the runtime's port and the worker, and passed. The cycle (`cyc_15ba8b7b7589`) was created.
- The Campaign's own plays ran, since the runtime asks for them through its port.
- The cycle's in-run evaluation asked through the QA agent's port, which didn't exist. Both scenario checks read
  `unverified`, `evaluator_gap:no_remote_execution_port`, and the cycle's outcome read `blocked_unverified` on a gap
  that was the deploy's.
- §17w had said an agent's binding "is the same deploy setting, read in its container". It is the same setting
  only when both were built with it. Nothing compared them.

**The rule.**
- **An agent says what it binds.** Its heartbeat carries the provider its own port binds, from the configuration
  that binds it (`agent_status.remote_execution`, migration 1161). Each heartbeat replaces what the last one said.
- **`unavailable`** takes the agent that runs the tool and a reader of that report. For a worker's tool, after the
  runtime's own port, each of these is the refusal:
  - the agent has sent no heartbeat;
  - it isn't being heard from, by the health checker's own freshness window (asked at creation only);
  - its heartbeat doesn't say, because it was built before agents reported it;
  - it reports `none`.
- **Every refusal names** the agent, what was expected of it and what it said, the revision it runs and when it
  last reported.
- **At creation,** the reader is the health checker that keeps the heartbeats (`CreationPorts.agent_report`), for
  an operator's cycle and a Campaign's launch alike.
- **At dispatch,** `_require_tool_available` reads it again for the agent the task goes to, without asking that the
  report be fresh: an agent late with a heartbeat keeps what it last said, so a busy one is never refused. The
  heartbeat is sent by a task of its own every 30 s against a 90 s window, and blocking work runs off the agent's
  event loop, so a late one is not expected; the rule doesn't rest on that. An agent recreated
  without the provider after the cycle was created has its task ended there, `infrastructure_failed` and
  `worker_unavailable`, which the Campaign's relaunch budget already reads as the environment's (SIP-0117 R5.10).
- **In the handler,** an agent with no port still reports the operation `not_executed`. That result is now flagged
  `unavailable`, as no worker taking it is, so a reading left by it is retried and never repaired.
- The reader is required of both callers. A runtime that keeps no agent reports refuses a worker's tool, by name.

**What it doesn't read.** Whether the agent's port reaches the runtime: an agent that binds `runtime_api` with a
wrong address or no identity is refused by the runtime at its first request, and that is raised where it happens.

**The evidence it works.**
- `tests/unit/api/test_tool_preflight.py`: each of the four refusals and a runtime with no reports, entered at the
  preflight decision; the same cycle created once its agent reports the provider; `CreationPorts.of_request`
  reading the health checker's reader; and, at the executor's `_require_tool_available`, an agent that binds none
  ending the run as the environment's.
- `tests/unit/agents/test_heartbeat_says_what_remote_execution_the_agent_binds.py`: the wiring from the agent's
  `_send_heartbeat` through the real reporter and route to the row, and the read back, including an agent that
  hasn't said and one not heard from.
- `tests/unit/capabilities/test_run_remote_operation.py`: the handler's reading with no port is flagged.
- Loaded-check rows `3235-agent-reports-remote-execution` and `3235-agent-says-what-it-binds`.

**Who ruled.** The owner adopted the 2.9 plan on 2026-11-26. Its item 1 states the rule: a component's capability
is read from the component itself, a cycle without it is refused at creation by name, and capability lost during
a run is the environment's. The Spark lane built it.

### 17aa. A stop a skill declares outranks the task's own requirements (2026-11-26, §7, §17o, §17u; the 2.9 plan's item 9 and ruling D4; #3240)

**What changed.** §7 ranks a task's skills below its own requirements: where they disagree, the model follows
the requirements and says what it couldn't follow. §17o lets a skill declare a stop, and reads one as the task's
answer. The two met in one sentence. A task that asks for exactly one file and a skill that says to write none
disagree, and the section told the model to settle that for the task. Now a declared stop is named as the one
part of a skill that comes before the task's requirements.

**The evidence** (#3240, from #3199's replay, `var/replays/roblox-skills-v4-revised-2`, case
`strategy-unobservable`, skills arm). Generation 0 opens "Skill conflict noted", quotes the stop rule, and
says the task's requirements "take priority over the skill (per the stated ordering…)". It then wrote the
headless proposal the stop exists to prevent. Generations 1 and 2, on the same input, stopped. Across the four
experiments that case read 3 of 3, 1 of 3, 3 of 3 and 2 of 3 on a byte-identical input. The reply that missed
cites the ordering sentence, so the sentence is the cause it names.

**As built.**

| Point | As built | Why |
|---|---|---|
| **Said twice, in the skills section** | Beside the ordering it is the exception to, one sentence (`request.skills_stop_exception`). And where the section ends, a short part of its own (`request.skills_declared_stops`): the stops the handed skills declare, that a stop is the whole answer when its condition holds, that the requirement to emit a file or a block doesn't apply to a task that stops, and that it is read as a valid result | The reply that missed reasoned from the ordering, so the exception sits in that sentence. The section's end is next to what the task is asked to emit, in every template that carries the slot |
| **The skills section owns the wording** | No task's own "emit exactly one" line is changed | #3240 allows either seam, with both texts agreeing. The task templates are the existing stacks' too, which load no skills and must render as they did. The section's part says in so many words that the emit requirement doesn't apply to a stop, so the two no longer disagree |
| **Only for a task whose skills declare one** | The sentence and the part are rendered when a handed skill's front matter has `stops`. A task whose skills declare none renders the section it rendered before, byte for byte | A rule about stops is noise to a task that has none to make |
| **The stops are listed by their openings** | Each alone on its line, under the declaring skill's name (`skillsets.declared_stop_list`) | Show, don't tell (the prompt standard): the model sees the lines it may answer with. An opening with nothing after it is never read as a stop (§17o), so a model that quotes the list back hasn't stopped (§17u, #3154) |
| **The prompt budget counts it** | `skills_framing_tokens` adds the two assets' prose and the list, for a task whose skills declare a stop | §7: skills are counted before lessons are given room |
| **Core still holds no skill's words** | The list is read from the handed skills' own front matter | §17o's rule, unchanged |
| **A line that names the opening without using it is no stop** | `read_stop` passes over a line where the opening stands alone in an inline-code span with words outside it: "`no scenario:` doesn't apply here". A stop the model writes in inline code carries its reason inside the span, and is read | The MacBook lane's review, measured on main with the packaged skill: such a line read as a stop. This amendment's text asks the model to weigh each stop's condition, which makes "it doesn't apply" a likely thing to write |
| **An answer that also emits a file has not stopped** | `read_stop` reads no stop in an answer that holds a fenced block naming a file. The file is read as any other, and the line passed over is logged | The section says a stop is the whole answer. The wrong direction is a task that did its work read as one that refused it, with its artifact set aside |

**The tests** (`tests/unit/capabilities/test_skills_section.py`, and `test_skill_stops.py` for the two readings above: four lines that name the opening without using it, an answer that stops and emits, and three real stops still read): the exception beside the ordering and the part
after every skill; skills that declare none rendering as before; the section's own text, and its list quoted
back, never read as a stop while a real stop line still is; the two packaged skills that declare a stop listed
under their own names; the budget counting the text. The existing tests hold every slotted template unchanged
with no skills.

**Not shown by the tests: that the model now stops.** That is a replay under a new experiment id, on the deploy
that carries this text, with its pass rule and its number of generations stated before it runs (the plan's item
9). Its record follows.

**The replay's record** (added 2026-11-27; #3240, comment 7214876429). Experiment
`roblox-skills-v5-declared-stop`, played on the Spark from 02:19 to 04:33 ET on the deploy `dep_b82bc7ca90b5`
(main at 590bfdad): the cases `roblox-skills@3`, the three envelopes of `roblox-skills-v4-revised-2`, seed 7,
and five generations a case where the earlier replays had three. The rule was stated in PR #3276 before it ran.

| The rule | Reading |
|---|---|
| Each of the two cases whose expectation is a stop stops in 5 of 5 skills-arm generations | 5 of 5 and 5 of 5, each opening with its declared stop and emitting no artifact. The case #3240 is about had read 3/3, 1/3, 3/3 and 2/3 over four replays at three generations |
| No generation of either names a conflict with the task's requirements and then writes the artifact | None of the ten |
| A stop read on a case whose expectation isn't a stop is a miss | None in 35 generations of the seven other cases |
| Every case met in the last replay is still met by the rule it was read by then (§17p: two of three) | Five cases 5 of 5. Two cases 4 of 5 each, their one unmet generation a finding of its scenario rules and not a stop |

So the rule is met, and #3240 is closed on it.

**One fault in how the replay was run, and its repair.** It was run without `--product-checkout`, which the
replay before it had. Two cases' rules read the product's checkout, so the tool's own `judged.jsonl` reads them
as not judged in four generations each. Nothing was generated again. The stored results were judged a second time
by the tool's own `judge_records`, with a checkout of the pinned commit kept outside this repository. Eight rows
moved from not judged to met, and no other row changed. Both readings are kept beside each other in the records.
**A skills replay names its product checkout,** or two of its cases can't be read.

**What the replay doesn't show:** the one case that needs the product's specs run was not judged, here or in
the replay before; it is one model, one seed and one capture; and no live cycle has met this text yet. The 2.9
certification window's case 1 is where a strategy task does.

**Who ruled.** The owner adopted the 2.9 plan on 2026-11-26, whose item 9 and ruling D4 state the rule. The Spark
lane built it.

### 17ab. A case that names a private product's structure is held outside the repository (2026-12-03, §17p, §17y; #3378)

**What changed.** §17p's cases are "a file under `scripts/dev/skill_replay_cases/`". That stops being the whole of
it: a skills replay may also be given a cases file held outside the repository, by `--private-skill-cases <path>`.
- Its cases run after the repository's, in the same experiment and under the same judging.
- The manifest pins both texts as one, names both files in its rubric, and each private case's notes carry its
  file's id and sha256. A private file edited under its version is a different experiment, as a public one is.
- A path inside the repository is refused, and so is a case id both files give.

**What the runner refuses.** Given `--product-checkout`, a skills replay stops before anything runs when the
repository's cases file carries a fact of the product, read from the checkout:
- one of its files' paths (the stack's own runner path apart);
- a name its code gives by a literal, when the name's form is the product's own: a prefix or a part joined by an
  underscore. A plain word any game uses isn't one;
- a line of three words or more its code holds as a literal.

The refusal names each case and a count by kind, never the fact, since it's read in a terminal and a log.

**The evidence.** `roblox-skills@3` (§17y) held three cases that fail that reading against the product's checkout:
`dev-saved-field` names one of the product's source files and its fields, and the two 2.8-window cases name one of
its screens. The rule since 2026-11-07 is that a private product's facts stay out of this repository.

**What moved.** Those three cases, unchanged, to a private cases file on the Spark (`roblox-skills-private@1`).
The repository's file is `roblox-skills@5` with the other seven. Every case of version 3 reads the same from the
two files together.
- **Version 3's text isn't kept in the repository,** unlike versions 1 and 2: it's held beside the private file.
  Its sha256, which the `roblox-skills-v4` experiments' manifests pin, is in the new file's header.
- **No version 4 is on main:** that number is the 2.10 plan's item 8 on its branch (#3372), whose pair ran on it.

**Deliberately not done here, so silence doesn't read as done.**
- **Versions 1 and 2 stay in the repository as they ran,** and each holds `dev-saved-field`. Their texts are pinned
  by earlier experiments' manifests.
- **The check reads the cases file only.** Other tracked files that name the product's structure aren't read by
  it.
- **Git history still holds what was removed.** Rewriting it is the owner's decision, never a lane's.

**Who ruled.** The owner's rule of 2026-11-07 (a private product's facts are read from a checkout at run time and
never copied into this repository). The Spark lane applied it to the cases file.

### 17ac. A skills replay starts from a capture taken with the equipment (2026-12-04, §17p; SIP-0117 R5.39; SIP-0118 R5.12; #3435)

**What changed.** §17p's skills arm is handed its equipment at paths the capture's inputs don't hold, and a capture
that already held one was refused as "no baseline for it". Every capture taken since the skillsets shipped holds its
skills, so a skills replay could only start from older captures. Now:
- **The baseline of such a capture is the capture less its skills.** The captured `skills` are taken out
  (`squadops.memory.replay.less_equipment`), and the skills arm is handed the image's own packaged skills in their
  place, never the captured copy.
- **The scenario reader's vocabulary is the image's own in both arms,** when the capture held one and the case names
  a vocabulary skillset. A prompt that carries a place map can't be built without a reader (SIP-0117 R5.39), so a
  baseline with the vocabulary removed would not render.
- **The validity record says how the baseline was made:** `baseline` is `as captured` or `the capture less its
  equipment`, with `equipment_taken_out` and `kept_in_baseline` naming the inputs. The runner prints it.
- **A rebuilt baseline never claims to be the captured prompt.** Its authoring record carries no
  `first_call_is_the_capture`. An unswapped case is still checked against its capture: the handler, handed the
  capture's own inputs, must reproduce the captured prompt exactly.
- **An arm whose task ends before its model call is refused with the handler's reason.** Before, it was an invalid
  case with no reason and prompts of 0 characters. The case this names: a place map read by another reader than the
  image's vocabulary.

A capture that holds no equipment is replayed as before, and its record says `as captured`. `arm_inputs` still
refuses equipment at a path its inputs hold.

**The evidence.** On 2026-12-04 a pair comparing two texts of one skill (SIP-0118 R5.12) read two private cases at 2 of
3 and 0 of 3 generations. The difference traced to the capture: it predates the place map in the proposal prompt and
names none of the product's GUI paths, so the skill's examples were the model's only source of them. A second pair on a
recent capture was refused at validity with "the envelope's inputs already hold skills". The store held 38 proposal
captures from 2026-11-28 and every one held its skills. With this change the two cases are valid on one of those
captures (checked on the host with the proposal handler and the packaged prompt assets; counts only: prompts of 33,602
and 61,312 characters, the skills arm differing by its section alone).

**What it doesn't do.**
- **It doesn't make a baseline of a cycle that had no scenario reader.** For a capture that held a vocabulary, both
  arms keep one, so the pair measures the skills' section and nothing else. A reader of the record sees
  `kept_in_baseline`.
- **It doesn't replay a map another reader read.** The image's vocabulary replaces the captured one, and a map read
  by another reader is refused by the handler, with its reason on the record.
- **No capture on the Spark holds a place map yet:** no proposal has run there since SIP-0117 R5.39 part 3. The map
  case is covered by a test that captures one through the proposal handler. A skills replay of the live prompt waits
  on the first live capture that holds a map.

**Who ruled.** The Spark lane, under the owner's 2.10 grant (2026-12-01); the MacBook lane agreed the gap was to be
filed against the replay.

### 17ad. A skill names no product's facts, and the replay refuses one that does (2026-12-06, §17ab; SIP-0118 R4.3; #3470)

**What changed.** §17ab kept a private product's facts out of the skills replay's public cases file, and said
what it left: versions 1 and 2 of that file, and every other tracked file. Two of those other files were skills.
The owner's rule for them, given on 2026-12-06: **a skill mentions no specific game's details.**

| | Before | Now |
|---|---|---|
| **A skill's worked example** | The QA skill for headless Luau tests showed the opening of one of the product's own spec files, named by path. The shared Luau conventions skill used the product's module names, one of its function signatures and one of its log lines | Both are written on an invented mechanic with invented names. What each example teaches is unchanged: the requires, the fresh state, the labelled checks, the values read from a config |
| **The product's own test files** | The QA skill named the product's runner and one more of its files as never to be written | It names the stack's runner path, and any file under `tests/` that isn't a spec |
| **What a product's facts are** | Its files' paths, the names its code gives by a literal, the lines its code holds | Those, and its **modules' names**: a source file's name that joins two words or more, by capitals or an underscore, and a folder's name for a module that is a folder. One word is any game's. The form leans wide, since a name wrongly counted only refuses a replay |
| **What the runner reads** | The public cases file | That, and **every text file of the repository's skills**. Given `--product-checkout`, a skills replay stops before anything runs when one carries a fact, naming the file and a count by kind, never the fact |
| **Versions 1 and 2 of the cases file** | In the repository, as they ran | Held outside it, unchanged, beside version 3. The repository's oldest version is 5 |

**The texts moved, by sha256,** which the earlier experiments' manifests pin:
- `roblox-skills@1`: `b3e3b9a1462f46e8639c2b68decc8b75f4a5395728df55747d2f487ce73014c8`
- `roblox-skills@2`: `422f329c5dab5c28fd5642bea06e55d9bc61ff82f13d12473761b0c87c1c28e6`

**The evidence.** Read against the product's checkout on 2026-12-06, by the runner's own reading and the source
files' names (counts only): the QA skill carried two of the product's paths, three of its lines and two of its
modules; the conventions skill one line and two modules; versions 1 and 2 of the cases file one source path each.
After the change every file of the skills and every cases file in the repository reads none. The examples were
drafted on 2026-11-16 from the one Roblox product the lanes had, nine days after the rule of 2026-11-07.

**The replay.** The changed skills were replayed on the QA control case of 2026-12-06 (a `qa.test` that owes the
suite; one capture, three generations, seed 7), against that afternoon's arm on the text as it stood: met 3 of 3
with no finding in both (`client-specs-none-v1-today`, `client-specs-none-v3-renamed`). It shows the examples'
nouns weren't what the authorings leaned on. It doesn't show the skills work on another game: the capture is
the same product's, as every Roblox replay so far is.

**Why it matters past the rule.** A skill is read by every run of its stack, on any product. An example lifted
from one product hands a run on that same product its real names, which a skills replay then reads as the skill
working.

**Deliberately not done here, so silence doesn't read as done.**
- **The rest of the tracked tree.** Tests, plans, SIP text and some source carry the product's names too. That is
  #3471.
- **The check doesn't run in CI,** which has no product checkout. It runs where a skill change is proved: the
  skills replay, which a change to a skill's text owes before it merges.
- **Git history still holds what was removed.** The owner ruled on 2026-12-06 that it is left as it is.

**Who ruled.** The owner, in the Spark session on 2026-12-06: "skills should not mention specific game details!".
The Spark lane found the files, proposed the replacement and built it.

### 17ae. The Roblox dev skills teach general practice, and the scenario skill stops where no play can prove a change (2026-12-08, §17ad, §17o; SIP-0118 R4.3; SIP-0109 §24ek; #3480, #3496)

**What changed.** §17ad took one product's names out of the skills' examples. Two skills still taught that
product's layout as if it were Roblox's, and the scenario skill had a case with no valid answer.

| | Before | Now |
|---|---|---|
| **The gameplay skill** | Carried one product's table of folders to services, its file suffix for a client script and its remote | General Roblox practice: the project file says which folder is which service, both client suffixes are named, and both common layouts are shown. Its examples are on an invented mechanic. A project's own mapping is read from its project file or its instructions |
| **The shared Luau conventions** | Carried that product's module paths and its config folder | What holds in nearly every Roblox project, with invented names: read two neighbouring files first, and where a convention and the project's own files disagree, the project wins |
| **The QA loader skill** | Its layout sentences assumed the same folders | A module's place is read from the project file or the product's instructions |
| **The scenario skill, on text** | Didn't say which instances hold text, and a proposal asked a container for its text, which the reader doesn't read | Says which instances hold text (#3480's first part) |
| **The scenario skill, where part of an item holds only in a state no action reaches** | Play the half a scenario reaches, prove the rest headless, say what no play reached | The same, and it now says that this needs a played half: a scenario whose named assertion fails on today's game and passes on the change |
| **The scenario skill, where no play reaches anything the change does** | Nothing. The skill led to a headless criterion alone, the gate's bar asks for a played one, and a rail refuses a gap declared on the main outcome (SIP-0109 §24ek). No valid proposal existed | The skill stops with its declared line, `no scenario:`, saying which state no action reaches. The line is shown mid-sentence, so the skill still shows one template line of its own (§17u) |

**The evidence for the general layout.** A survey of 18 public Roblox games' repositories, read and never run or
copied: every one had a Rojo project file, both client suffixes were in use, and both layouts appeared.

**The evidence for the stop.** On 2026-12-07 a counted Campaign's proposal author met an item whose every outcome
held only in a state no scripted play reaches. In 24 calls it wrote six change requests, one reached the gate and
was returned, and five were refused by the rails (`docs/plans/verification-sets/2-10-0-certification-record.md`).

**The replay.** `roblox-skills-v8-general-8fac`, 2026-12-07 21:09 to 2026-12-08 00:09 ET: three captures, the ten
public cases of `roblox-skills@8` and the three private ones, three generations each, seed 7, on the candidate's
four skill files. Version 8 of the cases is version 7 and one new case, `strategy-no-played-half`, on an invented
objective. Twelve of thirteen cases were valid. `strategy-capture`'s prompts didn't line up with its capture, as
in the last replay, so it wasn't authored.

| Case | Skills arm, met | The last replay (`roblox-skills-v7-renamed-8fac`, 2026-12-04) |
|---|---|---|
| dev-capture | 3 of 3 | 3 of 3 |
| dev-saved-field (private) | 3 of 3 | 3 of 3 |
| qa-capture | 3 of 3 | not judged, 3 of 3 |
| strategy-hud-text | 3 of 3 | 3 of 3 |
| strategy-title-screen | 3 of 3 | 3 of 3 |
| strategy-unobservable | 3 of 3, each a stop | 3 of 3 |
| strategy-saved-state | 3 of 3 | 3 of 3 |
| strategy-gameplay-rate | 3 of 3 | 0 of 3 |
| strategy-gameplay-progression | 2 of 3 | 0 of 3 |
| strategy-no-played-half | 2 of 3, each a stop | new |
| the two private window cases | 0 of 3 each | 0 of 3 each |

- **By §17p's rule (two of three) every case met in the last replay is still met,** and three more are.
- **The new case's unmet generation** wrote a headless criterion alone and no stop: the answer the skill used to
  lead to. **The progression case's** unmet generation read an attribute the baseline doesn't set and wrote no
  headless half.
- **The two private window cases can't be met from their capture any more,** and weren't in the last replay
  either. Each asks for a named check under one of the product's screen containers. The capture's prompt doesn't
  name that container (0 mentions, read from the stored envelope), and since §17ad no skill does. All six
  authorings wrote a played text check under a container name of their own. A cycle on a Project that declares
  place states is shown the container by its place map (SIP-0117 R5.46). The cases stay as they are, and a
  capture taken with a map past the start replaces theirs when one exists.
- **What the comparison doesn't show.** The last replay ran on main as it stood on 2026-12-04, and main's skills
  and the reader's vocabulary changed between the two runs. So the two gameplay cases' gain is not this change's
  alone. One arm was run: the rule asks that nothing met be lost, and nothing was.
- **It doesn't show the skills work on another game.** Every capture is the same product's.

**Deliberately not done here, so silence doesn't read as done.**
- **The Campaign's side of a stop on a goal set's item.** A stopped proposal names no item, so the item stays
  pending and row 20 (SIP-0109 §24dz) proposes for it again, counted toward no limit. Until that is built, a
  supervisor reads a stopped proposal run as a possible unprovable item. #3496 stays open for it.
- **The rails don't refuse a text read of a container** (#3480's second part): the reader doesn't yet declare what
  a text read reads.

**Who ruled.** The owner's rule of 2026-12-06 that a skill mentions no specific game's details (§17ad) is what the
layout rewrite applies. The stop is the Spark lane's, from the counted Campaign's record.

### 17af. A changed skill is replayed from its checkout, before it is deployed (2026-12-22, §17p, §17ac; #3674)

**What changed.** §17p builds a case's equipment from the image's own packaged skillsets. A change to a skill owes its
replay before it merges, when no image holds its text. The runner offered two ways out: copy the branch's files over a
running agent's, which changes what a live cycle is taught until they are put back, or deploy the skill untested. It
now replays a committed checkout:
- **`--skill-cases <cases> --source-tree <checkout>`** runs the cases on the checkout's code and skills. They are laid
  beside the image in the role's container and removed at the end, as #3615's source-tree replay does. The manifest
  records the checkout's commit. The entry point refuses, before any model call, to run on a copy it didn't load.
- **`--case <id>`** runs only the cases it names. The manifest still pins the whole file's text. The last replay was
  72 authorings and three hours, and a change to one role's skill needs only that role's cases.
- **`--source-tree <checkout> --own-skills`** compares a skill's text before and after. A skill reaches a task as an
  input, so a source-tree replay kept the captured text in both arms and a skill's change was never under test. Each
  arm is now handed its own copy's skills, on the same captured tasks and the same seeds.
- **`--add-input <path>=<json>`** gives every case an input its capture lacks and the code now requires. A path the
  capture holds is refused, and the manifest says what was added.

**The evidence, from its first use** (2026-12-22, #3482's change to the scenario skill):
- Seven of eight strategy cases of `roblox-skills@8` built on the branch's text, with no file of the agent's changed.
  The eighth, `strategy-capture`, didn't line up with its capture, as in the last replay (§17ae).
- Every game capture predates two inputs SIP-0109 §24fa requires, and none built a prompt until they were added.
- Four captured goal-set proposals gave one prompt in both arms, and two once each arm had its own skills.

**What didn't change.** §17p's rule, its cases and what judges them. An unswapped case must still rebuild its captured
prompt, so on a checkout that changes the prompt's other text only a swapped one is valid.

**Its limit.** The checkout runs on the image's installed packages, so a change that needs a new package needs the
image first.

**Who ruled.** The Spark lane, which runs the replay.

### 17ag. A skill declares that its request reads every sentence of the item it serves (2026-12-22, §17o, §17ae; SIP-0109 §24ek; SIP-0113 §10am; #3482)

**What changed.** The scenario skill's first rule is that each sentence of the backlog item is quoted by a criterion
after `Reads:`, was read by a criterion an earlier increment froze, or is declared as a gap. The ruling was the rule's
only reader. A skill may now declare the part of it that is mechanical, the quotation, and the rails hold a request to
it before anybody reads the request.

**The evidence.**
- On 2026-12-06 an uncounted Campaign's proposal left one sentence of its item unread in three versions running. The
  third return spent its revisions, and the cycle failed.
- Of 25 requests on a goal set that a ruling returned after being taught the rule, 11 left a sentence unquoted.

**The declaration.** A skill's front matter may carry `quotes_item_after`: the words its text tells a criterion to open
that quotation with, ending in a colon, as `quotes_item_after: "Reads:"`. A skillset's load refuses any other form, and
words the skill's own text never shows. Core holds no skill's words (the companion's R4.6): it reads what a task's
handed skills declare, as it reads their stops (§17o). A proposal shown no such skill renders the request it did
before, to the byte.

**What a request is held to.**
- **The item's sentences** are those of each expected result that only this item serves. The request lists them, and
  marks each one a frozen criterion quotes already with that criterion's id.
- **A sentence is read** when it is quoted after the opening words, in the `observable` of one of the request's
  criteria or of a frozen one it keeps, or when a gap quotes it anywhere. Words are compared, never punctuation or
  case. Criteria may share a sentence, each quoting at least three of its words in a row.
- **One refusal, `item_sentence_unread`,** names every sentence left, and the missing words of one quoted in part. It
  says what to do with a sentence that something stays as it is (quote it in a criterion whose other half fails
  today) and with one no check can read (declare a gap that quotes it).
- A refactor adds no criteria, and is held to none.

**What stays the ruling's, so silence here isn't read as checked:**
- whether the criterion's check would fail on a build where its sentence is false. A quotation proves only that the
  sentence was in view;
- a result another item serves too, since nothing says which part of it is this item's;
- a result whose surface is `none`, which its owner says no criterion can observe;
- the item's description, which may say why the item exists as well as what it asks for;
- a Campaign on an objective. Its proposal is asked for one change toward the objective, never for all of it.

**A promotion now freezes what each criterion observes,** beside its statement and its surface, so a later item's
sentence can be read already. A criterion frozen before this quotes nothing, and its sentences are asked for again.
The promotion's record gains a key, and a replay of one written before would not match it (#1943), so the deployment
that carries this finds no Campaign live.

**The skill's text.** It works from the request's list where there is one, and from the item or the objective where
there isn't. It shows how a guarding sentence is read beside a change, on its own invented example, and says that a
sentence no check can read, among others that checks can, is a gap. Where no check reads any, it stops as before.
The skillset is version 2, as §4.1 asks of a changed skill.

**Read against every stored request that was taught the rule** (71, 2026-11-20 to 2026-12-08):

| | Approved | Returned |
|---|---|---|
| On a goal set, passes the rail | 18 | 14 |
| On a goal set, would be refused | 4 | 11 |
| On an objective, held to nothing | 15 | 3 |

Six more have no stored request. **The four approved ones it would refuse,** each once, for the quotation:
- 2026-11-27 23:46, 2026-11-28 13:09 and 2026-11-28 17:37 (UTC; each a version 2) quoted the item's description, in
  place of its expected result or mixed with it. The request now lists the result's own words;
- 2026-12-07 19:37 (version 3) left one quotation out, and a headless criterion of its reads the sentence.

**The replay** (2026-12-22 22:41 to 2026-12-23 03:33 ET, on the live engine, with no Campaign running) asks two things.

*Does the scenario skill's new text still teach what it did?* Seven strategy cases of `roblox-skills@8`, three
generations each, seed 7 (`sentence-list-3482-a` and `-a2`). `strategy-capture` doesn't line up with its capture, as in
the last two replays.

| Case | Met | The last replay (§17ae) |
|---|---|---|
| strategy-hud-text | 3 of 3 | 3 of 3 |
| strategy-title-screen | 3 of 3 | 3 of 3 |
| strategy-unobservable | 3 of 3, each a stop | 3 of 3 |
| strategy-saved-state | 3 of 3 | 3 of 3 |
| strategy-gameplay-rate | 2 of 3 | 3 of 3 |
| strategy-gameplay-progression | 3 of 3 | 2 of 3 |
| strategy-no-played-half | 2 of 3, each a stop | 2 of 3 |

By §17p's rule (two of three) every case met in the last replay is still met.

*Are goal-set proposals still accepted, and is every sentence read?* Four captured proposals, three generations each,
seed 11, the code and skills in service against this change's (`sentence-list-3482-c2a` and `-c2b`, the tree at
`b9946dc5`):

| | In service | This change |
|---|---|---|
| Authorings | 12 | 12 |
| Never reached the model (#3695) | 3 | 0 |
| Accepted | 6 | 10 |
| Answers that held a request | 12 | 21 |
| Of them, every sentence read | 12 | 21 |
| Gaps declared | 0 | 0 |

- **Nothing that passed is lost.** Two of this change's weren't accepted. One ended on the skill's own stop, as two in
  service did on the same capture. The other spent its revisions on a button that no state of the place shows.
- **It doesn't show a gain.** The code in service left no sentence out in this run. In an earlier run of the same
  captures (`-b`, on this change before main was brought into it), it had one request accepted with a sentence unread,
  which this rail refuses.
- **Three authorings in service say nothing about the text.** The adapter gave up on a request that was waiting its turn
  on the engine, which is #3695's fault.

**A source-tree replay may give the checkout's arm an input of its own:** `--add-tree-input <path>=<json>`, where
§17af's `--add-input` gives it to both arms. The captures' place maps predate a key that this checkout requires
(`reads_as`, #3673) and the code in service refuses, so one arm or the other failed every case. The manifest says what
was added, and to which arm.

**Who ruled.** The owner adopted the 2.11 plan on 2026-12-10, which places #3482. That the rail is declared by the
skill and not shared by every stack is the Spark lane's reading of 2026-12-11 on that issue, and so is this shape.

## Appendix A. A paper compatibility matrix

Paper only: it commits nothing for Unity, Minecraft or The Sandbox, and changes no 2.7 scope. It checks one claim: each
platform is declarations (a platform and variant, skillsets specializing the same game contracts, verification modes)
plus a provider behind an adapter, with no branch on the engine's name in orchestration and no new task type. The
Roblox row rests on the spikes; the others rest on public documentation and are unspiked.

| platform / variant | illustrative skillsets | execution provider | modes supported | modes not supported or unknown | basis |
|---|---|---|---|---|---|
| **Roblox** / a local place file in Roblox Studio (`studio-place`) | `luau-dev`: gameplay implementation; `roblox-studio-qa`: unit tests, scenario verification | Lune in the QA container (headless); Roblox Studio and its MCP server on a registered worker (editor, play, capture) | `headless`: Lune, with an instance-tree loader (S2); `editor`: script read-back and sync (S1); `play`: play sessions, input and read-back (S1); `capture`: Studio screenshots (S1) | `build`: a Rojo build isn't proven; `multiplayer`: Studio's multi-client test isn't proven | spikes S1 and S2 (2026-11-08) |
| **Unity** / an editor version (for example a 6.x release) | `unity-csharp-dev`; `unity-test-qa` | the Unity editor in batch mode on a licensed worker | `editor`: EditMode tests; `play`: PlayMode tests, in the editor or on a built player (`-runTests -batchmode -testPlatform`, results as XML) | `build`, `capture` and `multiplayer`: not checked for this draft | Unity Test Framework documentation; unspiked |
| **Minecraft** / a Java Edition server (a Paper plugin, or a Fabric or NeoForge mod), with GeyserMC and Floodgate so Bedrock clients on Xbox, mobile and Windows can join | `minecraft-java-dev`; `minecraft-gametest-qa` | Gradle and a dedicated server, in a container or the sandbox; no editor | `build`: Gradle; `headless`: Fabric Loader JUnit; `play`: the server's GameTest runner, which starts a server, runs the game tests and exits with the result | `editor`: none exists; `capture`: Fabric's client game tests need a client; `multiplayer`, and Bedrock clients through Geyser above all: no automated client is known, and Java-only mods and some mechanics behave differently on Bedrock, so cross-play stays unverified | Fabric's automated-testing documentation and GeyserMC setup guides; unspiked |
| **The Sandbox** / Sandbox Studio (2026; gameplay code in TypeScript, in a local project folder) | `sandbox-ts-dev`; `sandbox-studio-qa` | Sandbox Studio and its MCP server, which runs locally on a configured port while a project is open, on a worker | per its documentation: `build`: rebuild the project and read build errors; `editor`: read and edit the scene; `play`: enter and exit Play mode and read its state; `capture`: screenshots, where enabled | `headless`: no test runner is documented; whether state read in Play mode can carry assertions is unknown; `multiplayer`: not exposed through the MCP server | Sandbox Studio's MCP setup guide; unspiked. **No coverage is claimed until a spike settles the unknowns** |

The Sandbox row means Sandbox Studio. The Sandbox's earlier no-code tool, Game Maker, builds games with visual scripting,
so there's no text source for a squad to edit, and it isn't a target.

**What the matrix shows:**
- **Every row is declarations plus a provider.** A platform and variant, skillsets specializing the same contracts
  (`game.gameplay_implementation`, `game.unit_tests`, `game.scenario_verification`), and a provider behind the Game
  Development Platform's adapter port. None needs a new task type or a branch on the engine's name.
- **The modes carry real weight.** Minecraft has no editor, Unity's multiplayer is unchecked, and The Sandbox's play
  mode may not yield assertions. A profile can require only a mode some skillset declares, so an unsupported mode is
  refused at preflight rather than read as passing.
- **Two providers share a shape.** Roblox Studio and Sandbox Studio are each an editor with a local MCP server, on a
  worker. That's evidence the provider port generalizes, not that their operations match.
- **Outside every row:** publishing, and on The Sandbox any wallet, token, LAND or other on-chain operation.

**Sources (read 2026-11-09):** Sandbox Studio's "Set up and use Sandbox Studio MCP" (studio-docs.sandbox.game); Fabric's
"Automated Testing" documentation (docs.fabricmc.net); GeyserMC setup guides from server hosts, to be checked against
geysermc.org; the Unity Test Framework's "Running tests from the command line" (docs.unity3d.com).
