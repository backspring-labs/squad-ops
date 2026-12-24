---
title: Multi-Role Plan Authoring
status: accepted
author: SquadOps Architecture
created_at: '2026-04-30T00:00:00Z'
sip_number: 93
updated_at: '2026-05-07T00:00:00Z'
---
# SIP-0093: Multi-Role Plan Authoring

**Status:** Accepted
**Authors:** SquadOps Architecture
**Created:** 2026-04-30
**Revision:** 3

**Relationship:** This SIP **is** the implementation path for SIP-0092 M2. The M1→M2 gate evaluation (`docs/plans/SIP-0092-gate-M1-evaluation.md`, merged in PR #117 on 2026-05-05) selected the multi-role authoring path; SIP-0093 supplants M2-as-originally-written. The original single-author `_produce_plan` body is retained only as the implementation of `PlanAuthoringService` — the function the merger calls when there are no proposals to merge (either by config or by all-proposals-failed). It is not a separate runtime route. SIP-0092 M1 (typed acceptance) and M3 (plan changes) are orthogonal to plan authorship and stand unchanged.

## Delivery ledger (current as of 2026-12-08, the 2.10.0 cut)

Kept by the rule in CLAUDE.md ("SIP System"): one row per part, updated in the PR that ships or re-places it, read at each release cut. Built from the read-only SIP-portfolio audit of 2026-10-04; `sips/PORTFOLIO.md` indexes it.

| part | status | where |
|---|---|---|
| 93.0 `PlanAuthoringService` + brief | **shipped** | v1.1.0 (PR #139) |
| 93.1 proposal and merge schemas | **shipped** | v1.1.0 |
| 93.2 role proposers | **shipped** | v1.1.0 |
| 93.3 merger + cutover | **shipped** | v1.1.0 |
| 93.4 gate package and degraded-sole-author surfacing: the plan gate's review packet (§15e) | **shipped** | 2.11 (PR #3617; refs #950) |
| 93.4 telemetry: the authoring metrics (§15f) | **shipped** | 2.11 (PR #3620; refs #950) |
| 93.4 console hooks: the gate card shows a run's gates, pending ones included, with the plan gate's review packet and warnings (§15g) | **shipped** | 2.11 (PR #3622; closes #3621, refs #950) |
| #950's synthesis: the plan gate's review packet quotes the lead's own sections (what is built, why this decomposition, what is deferred and open), which the lead's review is asked for (§15h) | **shipped** | 2.11 (PR #3624; refs #950) |
| §15i: a plan whose every proposal failed waits for a person at the plan gate, whatever the tier or #807's pass-through would decide | **shipped** | 2.11 (PR #3626; closes #3618) |
| #950's rendering addendum: the review packet as PDF, with diagrams derived from the manifest (§15j) | **deferred to 3.x** (ruled 2026-12-24): the owner placed it in the 3.0 inherited backlog (`docs/plans/3-0-context.md`, §4). Before that it was unplaced: the owner, 2026-12-13, kept it out of 2.11 (it adds a rendering dependency) | #950 stays open for it. 3.0's plan places it, or drops it by an amendment |
| §5.8 merge rules 2–5 (compatible-criteria merge, strictest-wins, `rejected_tasks`, conflicts block the gate) | **dropped** (§15a) | re-proposed on evidence |
| §10 required tests (sole-author handler, gate package) | **shipped** (§15e) | 2.11 (PR #3617; refs #950) |
| §5.11 parallel fan-out | **dropped** by §15a: built sequential | `task_plan.py:147-149` |
| §15b: an increment's criterion file that a development task and a qa task both claim is the qa task's at the merge | **shipped** | 2.5.0, PR #2802, closes #2795 |
| §15d: a brief conflict that can't be read is escalated with what was written, and both task proposers are shown the entry's shape | **shipped** | 2.8.0, PR #3165, closes #3163 |

**What closes this SIP:** #950's rendering addendum, shipped or dropped (§15j). Every other row is shipped or dropped: 93.4 and its tests shipped through #950 in 2.11, rules 2–5 are dropped, and the fan-out is sequential (§15a, ruled 2026-10-04).

## 1. Abstract

The implementation plan (SIP-0092) decomposes a build into role-typed subtasks. Today (M1 substrate) one agent — Max, the lead — both produces and approves the plan. SIP-0092 M2 calls for separating the proposer from the reviewer. SIP-0093 implements that separation as **shared brief → parallel domain proposals → governed merge**: a lead-authored brief frames the problem, each contributing role independently proposes plan content for its own domain against the brief, and the lead merges those contributions into the canonical implementation plan.

This is not parallel independent planning. The shared brief pins stack, scope, and constraints before fan-out so proposers operate from the same worldview. Each proposer is domain-scoped (no proposer authors a complete plan). The merger is auditable through a structured `merge_decisions.yaml`. Final task indices are assigned only by the merger.

## 2. Problem Statement

Both M1 (Max sole broker) and M2-as-originally-written (Neo sole broker) have the same structural property: **one agent synthesizes the entire plan from the framing-phase outputs of all roles.** That single agent reads research, frame, design plan, and test strategy as `prior_outputs`, then writes the decomposition.

Three concerns with sole-broker authoring:

- **Single-perspective bias.** The sole author's role colors the decomposition. Max biases toward governance concerns; Neo biases toward implementation framing. QA's view of how the build should decompose to maximize testability never enters the plan directly — only via the prior `qa.define_test_strategy` output that the sole author chooses to interpret.
- **Cross-cutting coverage gaps.** A plan decomposition that doesn't aggregate role expertise can miss the integration points where roles collide: testability of dev components, security review of risky paths, performance benchmarks, infrastructure provisioning. Today these only enter the plan if the sole author thinks to include them.
- **Coupling to current task vocabulary.** The "Neo authors" choice in M2-as-originally-written is plausible *because* the Rev 1 task vocabulary is mostly `development.develop` + `qa.test`. The moment we add task types — security review, performance benchmark, infra setup — the dev-only authoring model strains.

The 1.0.x hardening plan's broader theme is "the squad stays coherent over a long cycle." Sole-broker plan authoring is a coherence single-point-of-failure that compounds with cycle length: the longer the cycle, the more the sole author's bias has time to amplify into wrong-shape work.

## 3. Goals

1. **Distribute plan authorship across roles** so each role's expertise directly shapes the part of the plan it best understands.
2. **Preserve a single canonical implementation plan artifact** — operators and the executor still consume *one* plan, not N proposals.
3. **Establish a shared worldview before fan-out** via a lead-authored `plan_authoring_brief.yaml` so role proposers don't each invent a different interpretation of the framing outputs.
4. **Keep the lead agent in the broker / merger position** so cross-role conflicts have an explicit resolver, matching real-world planning patterns (sprint planning with PM, design, engineering, QA participation).
5. **Bound coordination cost** — the propose-merge pattern must not balloon framing-phase LLM call counts beyond what long cycles can afford. See §6.
6. **Compose with SIP-0092 M1's typed acceptance** — each role's contribution carries its own typed acceptance criteria for the tasks it proposes.
7. **Compose with SIP-0092 M3 plan changes** — multi-role authoring applies at framing time; in-cycle plan changes (M3) remain governed by the correction protocol and are unaffected by who originally authored each task.
8. **Preserve the M2→M3 diagnostic signal** — the non-operative `structural_plan_change_candidate` field on `governance.correction_decision` continues to be elicited so the M2→M3 gate has the evidence it needs.

## 4. Non-Goals

- Replacing the framing sequence (`data.research → strategy.frame → development.design_plan → qa.define_test_strategy → ...`). Those steps are still the framing scaffolding; this SIP only changes who authors the plan within them.
- Distributing review or gate decisions. The merger / lead still owns the gate-readiness call.
- Implementing per-role plan-change authoring at correction time. SIP-0092 M3's correction-driven plan changes stay autonomous-correction-only.
- **Per-role proposals as primary operator artifacts.** Per-role `proposed_plan_tasks.yaml` files are intermediate evidence, not gate artifacts. The operator receives one canonical `implementation_plan.yaml`, plus `plan_authoring_brief.yaml` and `merge_decisions.yaml` summarizing accepted, rejected, merged, missing, and gap-filled role contributions.
- Independent plan generation. Each proposer operates from the same `plan_authoring_brief.yaml` and proposes only domain-scoped contributions. The canonical plan exists only after `governance.merge_plan`.

## 5. Approach

### 5.1 Shared plan-authoring brief

A new lead task, `governance.prepare_plan_authoring_brief`, runs after the framing artifacts (`data.research`, `strategy.frame`, `development.design_plan`, `qa.define_test_strategy`) and before any role proposer. Its output, `plan_authoring_brief.yaml`, is the single shared frame all proposers read.

The brief is intentionally tight: scope-framing only, not plan content. It does not assign task indices. It does not list subtasks. It does not replace role proposals.

**Required fields (Rev 1):**

```yaml
# plan_authoring_brief.yaml (Rev 1 required set)
version: 1
brief_id: <uuid>
source_artifact_refs: [...]              # framing artifacts the brief was derived from
objective_summary: |                     # one-paragraph statement of what the cycle must produce
  ...
accepted_stack:                          # frozen stack/runtime decisions for this cycle
  language: python
  framework: fastapi
  persistence: in_memory_repository
must_cover_requirements:                 # bullet list of PRD must-haves the plan must address
  - ...
scope_cuts:                              # what is explicitly out of scope for this cycle
  - ...
risk_areas:                              # cross-role concerns flagged for proposer attention
  - ...
```

**Recommended optional fields** (may be populated when the lead has signal for them; not required for Rev 1):
`major_components`, `dependency_assumptions`, `time_budget_guidance`, `task_granularity_guidance`, `artifact_naming_conventions`, `open_questions`.

**Why limit Rev 1 to six required fields:** the longer the brief, the closer it slides to "the brief *is* the plan and proposers are typing exercises." The six required fields cover the dimensions proposers must agree on (objective, stack, requirements, scope, risk) without pre-deciding decomposition. Optional fields earn promotion to required only after real cycles show they are load-bearing.

**The brief author is still Max.** This trades "Max sole plan broker" for "Max sole brief broker." That is a meaningful softening — briefs are smaller-surface than plans, so a brief-authoring bias affects fewer downstream decisions — but it does not eliminate sole-broker concern. It is acceptable because the brief contains decisions (stack, scope) that genuinely should be lead-owned and because the brief is auditable (proposers can disagree via §5.5 conflict reports).

### 5.2 Domain-scoped role proposals

**Invariant:** multi-role plan authoring is not independent plan generation. Each proposer operates from the same `plan_authoring_brief.yaml` and proposes only domain-scoped contributions. The canonical implementation plan exists only after `governance.merge_plan`.

**Domain ownership (Rev 1):**

| Role | Owns proposals for |
|------|--------------------|
| Development (Neo) | Implementation/component tasks, dev-side typed acceptance, dependency edges among dev tasks |
| QA (Eve) | Test, acceptance, validation, evidence tasks; qa-side typed acceptance over dev artifacts |
| Strategy (Nat) | Cross-cutting *guidance*: ordering, priority, risk, scope, time-budget — **not** task content (see §5.3) |
| Build (Bob, optional) | Packaging, app startup, integration wiring, build-system glue, runnable commands, deployment scripts (only when builder role is enabled — see §5.12) |

**Rule:** no proposer assigns final `task_index` values. Final indices are produced only by the merger (§5.6).

### 5.3 Per-role propose tasks

Each contributing role gets a propose task type:

| Role | Task type | Output artifact |
|------|-----------|-----------------|
| Development | `development.propose_plan_tasks` | `proposed_plan_tasks.yaml` |
| QA | `qa.propose_plan_tasks` | `proposed_plan_tasks.yaml` |
| Strategy | `strategy.propose_plan_guidance` | `plan_guidance.yaml` |
| Build (optional) | `build.propose_plan_tasks` | `proposed_plan_tasks.yaml` |

**Why strategy is `propose_plan_guidance`, not `propose_plan_tasks`:** strategy's value is priority, ordering, and tradeoff framing, not task decomposition. Forcing strategy into `PlanTask` shape would produce fake implementation tasks and merge noise. The merger applies guidance to dev/qa/build tasks during merge.

`data.research` does not contribute plan tasks directly — its role is upstream context for the brief, and asking Data to propose subtasks risks scope creep.

### 5.4 Proposal artifact schemas

#### 5.4.1 `proposed_plan_tasks.yaml` (dev / qa / build)

**Required fields (Rev 1):**

```yaml
version: 1
proposal_id: <uuid>
source_brief_id: <brief_id>              # MUST match the upstream brief
proposing_role: development | qa | build
scope_statement: |                        # one-paragraph self-assessment of what this proposal covers
  ...
tasks:                                   # list of proposed plan tasks (see below)
  - ...
brief_conflicts: []                       # see §5.5 — empty list if no conflicts
```

**Recommended optional fields** (Rev 1 best-effort, not required to parse):
`source_artifact_refs`, `assumptions`, `risks`, `gaps_not_covered`, `confidence`.

**Per-proposed-task fields:**

```yaml
- proposal_task_id: dev.api.routes        # symbolic ID, role-namespaced (see §5.4.3)
  proposed_task_type: development.develop
  proposed_role: development
  focus: |
    Implement POST /runs/{id}/join with 409 on duplicate-join.
  description: |
    ...
  expected_artifacts: [backend/routes.py]
  acceptance_criteria:                    # M1 typed checks (RC-9..RC-12)
    - check: endpoint_defined
      file: backend/routes.py
      methods_paths: [[POST, /runs/{id}/join]]
      severity: error
  symbolic_depends_on: []                 # see §5.4.3
  rationale: |
    ...
  priority_hint: high | medium | low      # optional
```

**Why a tight required set:** `assumptions`, `risks`, `gaps_not_covered`, and `confidence` are LLM-output fields that populate inconsistently even when required. Mark them recommended; let the merger record actual gaps in `merge_decisions.yaml` rather than relying on proposers to self-report them reliably.

#### 5.4.2 `plan_guidance.yaml` (strategy)

```yaml
version: 1
guidance_id: <uuid>
source_brief_id: <brief_id>
proposing_role: strategy
priority_guidance:                        # which areas should run first / deepest
  - area: backend_api
    priority: high
    rationale: |
      ...
ordering_guidance:                        # ordering hints across symbolic IDs
  - before: dev.repository
    after: dev.api.routes
    rationale: |
      ...
risk_guidance:                            # risk callouts per symbolic ID or area
  - target: dev.api.routes
    risk: |
      ...
time_budget_guidance:                     # rough percentage allocations
  - area: backend_api
    budget_pct: 30
scope_cut_guidance: []                    # additional cuts beyond brief scope_cuts
must_not_skip: []                         # essential items that must survive merge
defer_if_time_constrained: []             # items the merger may drop under budget pressure
confidence: low | medium | high           # optional
```

Strategy's artifact is not a `PlanTask` list. The merger reads it as overlay guidance and applies it during merge.

#### 5.4.3 Symbolic dependencies

Final numeric task indices are merger-only. Cross-proposal dependencies (e.g., qa-proposed test depending on a dev-proposed component) use **loose symbolic tags** the merger resolves at integration time.

**Convention:** `<role>.<area>[.<subarea>]` — examples: `dev.api.routes`, `dev.repository`, `qa.backend.endpoint_tests`, `qa.frontend.smoke_tests`, `build.startup`.

**Rule:** the proposal parser rejects final numeric task indices in `symbolic_depends_on`. This forces proposers to use symbolic tags and lets the merger handle integration without proposers needing visibility into each other's numbering.

**Why loose symbolic, not pre-declared namespace:** pre-declaring the symbolic namespace in the brief makes the brief heavier and pre-decides decomposition. Loose tags ("Eve says her tests need dev's API implementation") let the merger match against whatever `dev.api.*` tasks actually appeared in Neo's proposal.

### 5.5 Brief conflict handling

If a proposer disagrees with the shared brief, it must not silently diverge. Each `proposed_plan_tasks.yaml` may include a `brief_conflicts` list:

```yaml
brief_conflicts:
  - brief_field: accepted_stack
    proposed_change: Use SQLite instead of in-memory repository
    reason: PRD requires persistence across app restart
    severity: warning | blocking
    affected_proposal_task_ids: [dev.repository, qa.persistence_tests]
```

`governance.merge_plan` must accept, reject, or escalate each conflict and record the disposition in `merge_decisions.yaml`.

**Severity rule:**

- **`warning`** — merger may resolve unilaterally and record the decision. Example: one proposer suggests a slightly stricter naming convention.
- **`blocking`** — merger **escalates to operator** at gate. The merger does not have standing to override a blocking conflict because blocking conflicts are typically *correctness* claims about the spec the brief author missed (the SQLite example above is one — Eve is asserting the brief contradicts the PRD). The canonical plan still emits, with the blocking conflict surfaced as an `operator_notes` entry the operator must address before approving.

This keeps the shared brief authoritative without making it authoritarian.

### 5.6 Merger task: `governance.merge_plan`

Max receives `plan_authoring_brief.yaml`, all `proposed_plan_tasks.yaml` artifacts, and `plan_guidance.yaml` as inputs. The merger produces:

1. **`implementation_plan.yaml`** — the canonical SIP-0092 M1 plan (no schema change). Tasks in 0..N order with merger-assigned indices.
2. **`merge_decisions.yaml`** — structured audit of how the canonical plan was assembled (§5.7).

The merger:

1. **Resolves brief conflicts** — accept/reject/escalate per §5.5.
2. **Deduplicates** overlapping tasks across role proposals (e.g., Neo proposes "tests for endpoints"; Eve proposes the same — Eve wins because it's qa-domain).
3. **Merges acceptance criteria** — combine compatible criteria from different roles on the same canonical task (§5.8 rule 2).
4. **Resolves dependency edges** — convert symbolic dependencies to final numeric `depends_on` indices.
5. **Applies strategy guidance** — ordering, priority, time-budget, risk callouts.
6. **Fills gaps** — if Eve's proposal references a dev component Neo didn't propose, the merger flags it and either adds the component or escalates.
7. **Assigns final task indices** producing the canonical 0..N sequence.

The output `implementation_plan.yaml` validates against the SIP-0092 M1 schema with no format change.

### 5.7 `merge_decisions.yaml`

The merger must be auditable. Otherwise Max becomes the new opaque sole broker.

**Required fields (Rev 1):**

```yaml
version: 1
target_plan_id: <plan_id>
brief_id: <brief_id>
proposal_ids: [<dev_proposal_id>, <qa_proposal_id>, <build_proposal_id?>]
guidance_ids: [<strategy_guidance_id>]
authoring_mode: multi_role | sole_author                 # see §5.9
sole_author_reason: no_contributors_configured | all_proposals_failed | null  # required when authoring_mode == sole_author
proposal_completeness: complete | partial | sole_author  # see §5.9
missing_proposals: []                     # role IDs whose proposal was missing or failed
canonical_tasks:
  - task_index: 0
    source_proposal_task_ids: [dev.api.routes]
    proposed_by: [development]
    merge_action: accepted | merged | modified | gap_filled
    reason: |
      ...
brief_conflicts_disposition:              # one entry per conflict raised in §5.5
  - brief_field: accepted_stack
    severity: blocking
    disposition: escalated_to_operator | accepted | rejected
    reason: |
      ...
operator_notes: |                         # free-text surfaced at gate
  ...
```

**Recommended optional fields** (Rev 2): `merge_quality_check`, `final_ordering_rationale`, `merge_confidence`, separate accepted/merged/deduplicated/rejected breakdown lists. Rev 1 collapses these into the per-task `merge_action` enum (`accepted | merged | modified | gap_filled`) plus the `rejected_tasks` flat list.

**Why this is tight:** every additional required field is another thing the LLM can mess up and another schema surface tests must exercise. The Rev 1 required set is exactly what the M2→M3 gate's "multi-role contribution non-redundancy rate" criterion needs to evaluate; further detail can land in Rev 2 after real cycles show what's load-bearing.

### 5.8 Deterministic merge policy

Conflict resolution is not an open question. Rev 1 policy:

1. **Domain-owner wins for task ownership.**
   - Development tasks: Neo (or Bob, when builder is enabled, for build/assembly tasks).
   - QA tasks: Eve.
   - Strategy never owns tasks; it influences priority, ordering, and scope.

2. **Compatible acceptance criteria are merged.** Dev criteria and QA criteria can both survive on the canonical task when they test different surfaces. Two criteria are *compatible* when they target the same surface in non-contradictory ways.

3. **Strictest compatible criterion wins** when criteria are on a strictness ordering (e.g., `count_min: 5` vs `count_min: 3` — `count_min: 5` is strictly stronger). Most typed checks are not on a strictness ordering — they test different things — and in that case both criteria are preserved on the same canonical task.

4. **Incompatible task proposals** are resolved by one of:
   - **Split into separate tasks** when the proposals address distinguishable surfaces (e.g., Neo proposes a single `dev.api.routes` covering 5 endpoints; Eve proposes test tasks split per endpoint — the merger may split Neo's into 5 dev tasks).
   - **Domain-owner version wins** with the rejected alternative recorded in `merge_decisions.yaml` `rejected_tasks`.
   - **Structured merge conflict** surfaced in `merge_decisions.yaml` and escalated to operator if the conflict affects required scope, dependency validity, or acceptance coverage.

5. **Merge conflicts block gate** only when they affect required scope, dependency validity, or acceptance coverage. Style-level conflicts (naming, ordering nuances) record but do not block.

**Worked example.**

> Neo proposes:
> ```yaml
> - proposal_task_id: dev.api.join
>   proposed_task_type: development.develop
>   acceptance_criteria:
>     - {check: endpoint_defined, file: backend/routes.py, methods_paths: [[POST, /runs/{id}/join]], severity: error}
> ```
>
> Eve proposes:
> ```yaml
> - proposal_task_id: qa.backend.join_tests
>   proposed_task_type: qa.test
>   acceptance_criteria:
>     - {check: regex_match, file: tests/test_backend.py, pattern: "status_code\\s*=\\s*409", count_min: 1, severity: error}
>   symbolic_depends_on: [dev.api.join]
> ```
>
> **Merger result:**
> - Two canonical tasks emitted (different domain owners, different surfaces — non-overlapping).
> - `dev.api.join` becomes `task_index: 1` owned by `development`. Acceptance carries Neo's `endpoint_defined`.
> - `qa.backend.join_tests` becomes `task_index: 2` owned by `qa`. Acceptance carries Eve's `regex_match`. `depends_on: [1]` (resolved from `symbolic_depends_on: [dev.api.join]`).
> - `merge_decisions.yaml` records both as `merge_action: accepted` with `proposed_by` set correctly.

### 5.9 Authoring mode and proposal completeness

The merger emits two required fields on `merge_decisions.yaml`: `authoring_mode` (which path produced the canonical plan) and `proposal_completeness` (how the configured contributors performed).

**`authoring_mode: multi_role | sole_author`**

- **`multi_role`** — at least one role proposal arrived and parsed; the merger ran deterministic merge over the surviving proposals.
- **`sole_author`** — no proposals were merged; the merger called `PlanAuthoringService.produce_plan(...)` directly to author the canonical plan from the brief and framing artifacts. Required sub-field:
  - `sole_author_reason: no_contributors_configured` — `plan_authoring_contributors: []`. Intentional, e.g., selftest profiles where multi-role framing cost is unjustified.
  - `sole_author_reason: all_proposals_failed` — contributors were configured but every proposal failed (LLM error, timeout, malformed YAML, mismatched `source_brief_id`). Unintentional; tracked as a stability signal (see M2→M3 gate criterion C2).

**`proposal_completeness: complete | partial | sole_author`**

- **`complete`** — every configured contributor produced a parseable proposal/guidance artifact.
- **`partial`** — at least one configured contributor's artifact was missing or failed to parse, but at least one survived. Merger continues with surviving proposals (`authoring_mode: multi_role`).
- **`sole_author`** — no proposals were merged (mirrors `authoring_mode: sole_author`).

**Required warnings recorded in `merge_decisions.yaml` operator_notes:**
- Missing QA proposal → "QA coverage warning: plan was authored without qa-domain input."
- Missing dev proposal → "Implementation decomposition warning: plan was authored without dev-domain input."
- Missing strategy guidance → "Ordering/priority warning: plan ordering was assigned without strategy guidance."
- Missing build proposal (when builder enabled) → "Build/assembly warning: plan was authored without build-domain input."
- `sole_author_reason: all_proposals_failed` → "Multi-role authoring degraded to sole-author: every configured proposer failed." (Operator-facing degradation signal.)
- `sole_author_reason: no_contributors_configured` → no warning; this is the configured mode for the cycle.

The gate evaluation slices on which roles were missing and on `sole_author_reason` — those signals matter differently. Richer breakdown lives in `missing_proposals` and operator notes.

### 5.10 Sole-author mode (configured) and degraded-to-sole-author (failure)

The merger always emits a canonical `implementation_plan.yaml`; when no proposals are available to merge, it calls `PlanAuthoringService.produce_plan(...)` directly. Two cases produce this:

**Configured (no contributors).** When `plan_authoring_contributors: []`, the framing sequence skips proposer steps entirely. The merger receives only the brief and framing artifacts, runs `PlanAuthoringService`, and emits `merge_decisions.yaml` with:

- `authoring_mode: sole_author`
- `sole_author_reason: no_contributors_configured`
- `proposal_completeness: sole_author`
- `missing_proposals: []`

Selftest and other short-cycle profiles use this mode to skip the framing-tail cost of multi-role authoring (§6).

**Degraded (all proposals failed).** When contributors are configured but every proposal fails, the merger emits:

- `authoring_mode: sole_author`
- `sole_author_reason: all_proposals_failed`
- `proposal_completeness: sole_author`
- `missing_proposals: [development, qa, strategy, ...]` — every configured role with its failure reason.

This is a degradation signal, not a configured mode. Operators must see it at gate. Degraded-sole-author frequency is a tracked gate metric (M2→M3 gate criterion C2: rate must stay <20% per `docs/plans/SIP-0092-implementation-plan-improvement-plan.md` Gate M2→M3). Cycles configured as sole-author (`no_contributors_configured`) do **not** count toward C2.

The system must not silently mark a degraded cycle as `multi_role`.

### 5.11 Framing sequence under this SIP

```
data.research
  → strategy.frame
    → development.design_plan
      → qa.define_test_strategy
        → governance.prepare_plan_authoring_brief        (NEW — produces plan_authoring_brief.yaml)
          → development.propose_plan_tasks    ┐
          → qa.propose_plan_tasks             ├─ in parallel
          → strategy.propose_plan_guidance    │
          → build.propose_plan_tasks          ┘  (only when builder role enabled)
            → governance.merge_plan                       (NEW — produces implementation_plan.yaml + merge_decisions.yaml)
              → governance.review_plan                    (sign-off only — see §5.6 ownership of gate-readiness)
                → [GATE]
```

The propose-tasks fan out in parallel (no inter-dependencies) so wall-clock cost grows additively with the slowest proposer, not the sum of all proposers.

### 5.12 Builder / Bob behavior

Bob (builder role, SIP-0071) is profile-gated:

- **5-agent squad (no builder):** Neo owns build/assembly proposals via `development.propose_plan_tasks`. No `build.propose_plan_tasks` runs.
- **6-agent squad (builder enabled):** Bob contributes `build.propose_plan_tasks` covering packaging, app startup, integration wiring, build-system glue, runnable commands, and deployment/start scripts. Neo's scope shrinks correspondingly to component implementation.

Bob is **optional and not required for Rev 1.** Rev 1 ships with the three-role contributor set (development, qa, strategy). The builder hook is a Rev 2 extension once the multi-role backbone has shown stability. This avoids overfitting the base SIP to the 6-agent squad while preserving the extension point.

Implementation note: agent proper names ("Neo", "Eve", "Bob") appear in this SIP body for design-doc readability. Handler/task IDs use role identifiers (`development`, `qa`, `build`); per repo convention, source code does not embed proper names.

### 5.13 M3 diagnostic preservation

Replacing M2-as-originally-written must not drop the evidence the M2→M3 gate needs.

The non-operative `structural_plan_change_candidate` field on `governance.correction_decision` (allowed values `none | add_task | tighten_acceptance | other`) continues to be elicited by the correction LLM. It is not affected by SIP-0093 — `governance.correction_decision` is a build-phase handler, orthogonal to plan authorship. The diagnostic was added in the SIP-0093-prep cluster (commit `9657449`) and remains in place.

The M2→M3 gate criteria amended in PR #135 explicitly note this criterion as "unchanged from the original gate." See `docs/plans/SIP-0092-implementation-plan-improvement-plan.md` §"Gate M2 → M3."

## 6. Cost analysis

Multi-role authoring adds LLM calls to the framing tail.

| Authoring model | Framing-tail LLM calls | Critical-path calls |
|----|----|----|
| M1 substrate (today) | 1 (sole authoring inside `review_plan`) | 1 |
| SIP-0093 (this SIP) | N+2 (brief + N parallel proposers + merger) | 3 (brief, then slowest proposer, then merger) |

Where N is the number of contributing role proposers (3 in Rev 1: dev, qa, strategy; 4 if builder is enabled).

**Wall-clock cost depends on hardware throughput.** For Spark-class hardware (per `reference_spark_gpu.md`: ~16 tps at 27B, ~68 tps at 7B):

- Brief at 32B: ~30–60s for a 600–1200 token output.
- Each proposer at 32B: ~2–4 min for typical proposal sizes.
- Merger at 32B: ~2–4 min.
- **Critical-path estimate:** ~5–9 minutes vs ~2–4 minutes for the M1 substrate's single call. Roughly 2–3× framing-tail cost.

**Why this is acceptable:**
- Long cycles (≥2h budgets per the validation profile) absorb a ~5-minute increase in framing tail without meaningfully shifting the build budget.
- The cost is paid once per cycle, not per task.
- Short cycles can opt into sole-author mode (`plan_authoring_contributors: []`) and pay only brief + sole-author cost (~3–5 min), reverting close to M1-substrate framing-tail cost.

**Why not free:**
- The brief author (Max at 32B) is a serial dependency before the parallel fan-out; if the brief takes longer than expected, the whole framing tail slows.
- Even sole-author mode incurs a small cost increase over today (brief is always produced) — accepted as the price of one path.

**Telemetry:** PR 93.4 ships authoring duration metrics so the cost model is observable, not hypothesized.

## 7. Configuration

**One config knob. No master flag. No dual runtime path.** Per the no-dual-path-flags principle, the framing pipeline is unconditional; the `plan_authoring_contributors` list controls *who participates*, not *which path runs*. An empty list yields sole-author mode through the same handler chain.

| Key | Type | Default | Purpose |
|----|----|----|----|
| `plan_authoring_contributors` | `list[str]` | `["development", "qa", "strategy"]` | Which role proposers fan out. `[]` skips proposer steps and yields sole-author mode (§5.10). Omitting one role (e.g., qa) runs the others (`proposal_completeness: partial`). Adding `build` enables the builder hook (§5.12) when the squad has it. |

**Removed flags** (no longer relevant):
- `multi_role_plan_authoring` — never shipped; the propose/merge pipeline is unconditional and `plan_authoring_contributors: []` is the documented way to disable proposer fan-out.
- `split_implementation_planning` — original M2 flag, never shipped.
- `max_planning_revisions` — there is no revision loop in SIP-0093.

**Always-true behavior** (not configurable, to prevent broken configurations):
- The merger always emits a canonical `implementation_plan.yaml` and `merge_decisions.yaml`. When no proposals are available to merge (configured empty list, or all proposals failed), the merger calls `PlanAuthoringService.produce_plan(...)` directly. Auditability is not optional.
- Brief production runs unconditionally so the gate package always contains the same artifact set.

## 8. Implementation PR sequence

Five PRs. Independently reviewable. **93.0–93.2 are inert additions** (new modules + handlers registered, not yet in `PLANNING_TASK_STEPS`); the inline `_produce_plan` body inside `governance.review_plan` keeps running unchanged. **93.3 is the cutover**: it adds the merger, rewires `PLANNING_TASK_STEPS` to the propose/merge pipeline, and removes inline plan authoring from `governance.review_plan` (now sign-off only). After 93.3 there is one runtime route. **93.4** delivers gate-package surfacing and observability.

### PR 93.0 — `PlanAuthoringService` extraction + brief schema and handler

Pure refactor + dormant additions. No behavior change.

**Deliver:**
- Extract `_produce_plan` body from `planning_tasks.py:432` into `PlanAuthoringService.produce_plan(...)` (function-style module). The current `governance.review_plan` handler now calls the service inline; output is byte-identical to today.
- `plan_authoring_brief.yaml` schema with the six required Rev 1 fields.
- `PlanAuthoringBrief` frozen dataclass + `from_yaml()` parser.
- `GovernancePreparePlanAuthoringBriefHandler` task type — registered in the capability registry but **not** yet in `PLANNING_TASK_STEPS`.
- Verbatim-equivalence regression test: `PlanAuthoringService.produce_plan(...)` produces the same `ImplementationPlan` as `_produce_plan` for identical seeded LLM responses.
- Integration test: brief handler produces a parseable brief from seeded framing inputs (handler tested in isolation).

### PR 93.1 — Proposal and merge schemas

Pure schema work. No new handlers, no behavior change.

**Deliver:**
- `ProposedPlanTasks` (extending `src/squadops/cycles/proposed_role_tasks.py` from PR #125 — schema per §5.4.1).
- `PlanGuidance` for strategy artifacts (§5.4.2).
- `MergeDecisions` for §5.7, with `authoring_mode` / `sole_author_reason` / `proposal_completeness` taxonomy from §5.9.
- Symbolic-dependency convention enforced by parser (rejects final numeric indices in `symbolic_depends_on`).
- `brief_conflicts` model (§5.5).
- Per-canonical-task provenance model.

### PR 93.2 — Role proposer handlers

Adds proposer handlers, registered but **not** yet in `PLANNING_TASK_STEPS`. No behavior change.

**Deliver:**
- `development.propose_plan_tasks` handler.
- `qa.propose_plan_tasks` handler.
- `strategy.propose_plan_guidance` handler.
- Proposal failure shape (structured failure record, not exception) per §5.10 partial-completeness path. Tested in isolation.
- Brief-id validation: handlers reject proposals whose `source_brief_id` does not match the upstream brief.

### PR 93.3 — `governance.merge_plan` + cutover

The single PR where the runtime route changes. Lands the merger and rewires `PLANNING_TASK_STEPS` atomically. After 93.3, the pre-SIP-0093 inline-authoring path in `governance.review_plan` is gone.

**Deliver:**
- `governance.merge_plan` handler.
- Deterministic merge policy (§5.8) including the worked-example test case.
- Canonical `implementation_plan.yaml` output with merger-assigned indices.
- `merge_decisions.yaml` output with per-canonical-task provenance and `authoring_mode` / `sole_author_reason` / `proposal_completeness` per §5.9.
- Sole-author handling (§5.10): if `plan_authoring_contributors: []` or all proposals fail, merger calls `PlanAuthoringService.produce_plan(...)` directly.
- Symbolic-to-numeric dependency resolution.
- **`PLANNING_TASK_STEPS` rewired**: brief → (proposer steps from `plan_authoring_contributors`) → merger → review_plan(sign-off).
- **`GovernanceReviewPlanHandler` cutover**: removes inline `_produce_plan` invocation; handler is now sign-off only, consuming the canonical plan from upstream merger.
- **Eve-proposes-omitted-qa-task integration test** (the central regression anchor; see §10).
- **Sole-author cycle integration test** with `plan_authoring_contributors: []` — produces canonical plan + `merge_decisions.yaml` with `sole_author_reason: no_contributors_configured`; no proposer steps in the cycle.

### PR 93.4 — Gate package, observability, degraded-sole-author surfacing

**Deliver:**
- Gate-package wiring: canonical plan + `merge_decisions.yaml` + `plan_authoring_brief.yaml` surfaced as primary; per-role proposals and `plan_guidance.yaml` remain available as intermediate evidence.
- All-proposals-failed integration test: explicit `sole_author_reason: all_proposals_failed`; operator warning rendered at gate.
- Authoring duration, proposal completeness, merge conflict, and degraded-sole-author frequency metrics.
- Operator console hooks for the new gate artifacts.

## 9. Acceptance criteria (structural)

These are the structural criteria for the SIP itself. Per-PR acceptance criteria and gate-evaluation criteria live in the implementation plan doc (`docs/plans/SIP-0093-multi-role-plan-authoring-plan.md`, to be drafted).

1. The framing pipeline is unconditional (one runtime route); `plan_authoring_contributors` controls participation, not path selection. Empty list → sole-author mode through the same handler chain.
2. A shared `plan_authoring_brief.yaml` is produced before proposal fan-out and consumed by every proposer.
3. Proposals are domain-scoped; no proposer authors a complete plan; no proposer assigns final task indices.
4. Strategy contributes guidance, not fake tasks (`plan_guidance.yaml`, not `proposed_plan_tasks.yaml`).
5. Cross-proposal dependencies use symbolic IDs, not final numeric indices.
6. The merger produces one canonical `implementation_plan.yaml` validating against the SIP-0092 M1 schema.
7. The merger emits `merge_decisions.yaml` recording per-canonical-task provenance and brief-conflict dispositions.
8. Proposal failures degrade gracefully and are recorded; partial completeness is visible at gate.
9. Sole-author mode (no contributors configured, or all proposals failed) is explicitly marked in `merge_decisions.yaml` (`authoring_mode: sole_author` with `sole_author_reason: no_contributors_configured | all_proposals_failed`). The two reasons are operationally distinct: the first is a configured mode for short cycles, the second is a degradation signal that contributes to the M2→M3 gate's stability criterion.
10. The `structural_plan_change_candidate` diagnostic on `governance.correction_decision` remains emitted.
11. Final task indices are assigned only by the merger.
12. Typed acceptance criteria from proposals survive merge.

## 10. Tests

The full test inventory lives in the implementation plan doc. Critical tests called out here:

**The single most important test in the suite:** "Eve proposes a QA task Neo omitted; merged plan includes it." This is the test that proves the multi-role architecture is doing real work, not just adding LLM calls. **Required gate criterion** — if this scenario can't be reproduced in regression, SIP-0093 isn't done.

**Other essential tests:**

- Brief parser rejects malformed brief; proposers reject proposals with mismatched `source_brief_id`.
- Proposal parser rejects final numeric task indices in `symbolic_depends_on`.
- Strategy guidance parser does not require `PlanTask` shape.
- Domain-owner conflict policy (§5.8 rule 1) behaves deterministically — same inputs produce same canonical plan.
- Compatible acceptance criteria from dev and qa survive merge on the same canonical task.
- Missing proposal is recorded in `merge_decisions.yaml` with `proposal_completeness: partial` and the specific role flagged.
- All-proposals-failed triggers `authoring_mode: sole_author` with `sole_author_reason: all_proposals_failed` and emits a `merge_decisions.yaml` recording every failure reason.
- Empty `plan_authoring_contributors` triggers `authoring_mode: sole_author` with `sole_author_reason: no_contributors_configured`; no proposer steps run; merger calls `PlanAuthoringService` directly.
- Final canonical plan has valid contiguous task indices.
- Brief conflicts (warning vs blocking) are accepted/rejected/escalated and recorded.
- Gate package includes `implementation_plan.yaml`, `merge_decisions.yaml`, and `plan_authoring_brief.yaml` (operator-visible artifacts).
- Worked-example merge from §5.8 passes deterministically.

Per `docs/TEST_QUALITY_STANDARD.md`: every assertion on absence/presence is paired with a content assertion (e.g., "missing proposal is recorded" must assert *what* is recorded, not just that something is).

## 11. Relationship to SIP-0092

SIP-0093 is the M2 implementation path for SIP-0092. SIP-0092 §6.2 describes Capability M2 — Separated Plan Authoring; SIP-0093 implements that capability via shared brief → parallel domain proposals → governed merge.

SIP-0092 M1 (typed acceptance) is the substrate SIP-0093 builds on: every proposed task carries M1 typed acceptance criteria, merged criteria validate against M1's schema, and the merger's canonical plan validates against the M1 `ImplementationPlan` schema unchanged.

SIP-0092 M3 (plan changes) is orthogonal to plan authorship. SIP-0093 changes who authors the original plan; M3 governs how that plan can evolve in-cycle. The `structural_plan_change_candidate` diagnostic that bridges M2 to M3 is preserved (§5.13).

The SIP-0092 §6.2 spec was rewritten to describe the SIP-0093 design as the M2 implementation, replacing the original Neo-authors / Max-reviews design. The original M2 design lives in git history.

## 12. Future Work

- **Per-role plan-change authoring at correction time.** Once SIP-0092 M3 ships, an aggregate equivalent for plan changes (each role can propose a `tighten_acceptance` or `add_task` plan change in their domain; merger integrates).
- **Proposer competition.** Run two proposers per role with different prompts; merger picks the better proposal per task. Hedge against single-LLM bad-day failures.
- **Operator-visible per-role contribution surface.** Console UI shows which role proposed each plan task; operator can override or revert per-role contributions at gate.
- **Adaptive proposer selection.** Once telemetry exists (cycle scorecard), enable/disable proposers per cycle based on proposal acceptance rate.
- **Builder role contributor (`build.propose_plan_tasks`)** — Rev 2 extension once multi-role backbone is stable.
- **Brief revision loop.** A single-pass brief-conflict-resolution loop where blocking conflicts trigger a brief revision before merge. Rev 1 escalates to operator instead.

## 13. References

- `sips/accepted/SIP-0092-Implementation-Plan-Improvement.md` — parent design; SIP-0093 is the M2 implementation path per §6.2.
- `sips/implemented/SIP-0086-Build-Convergence-Loop-Dynamic.md` — original implementation plan introduction (the artifact this SIP modifies authorship of).
- `docs/plans/1-0-x-build-reliability-hardening-plan.md` — broader context: long-cycle coherence is the hardening axis.
- `docs/plans/SIP-0092-implementation-plan-improvement-plan.md` — Gate M2→M3 criteria (PR #135 amendment) measure SIP-0093's behavior directly.
- `docs/plans/SIP-0092-gate-M1-evaluation.md` — the M1→M2 gate evaluation that selected the multi-role authoring path.
- `examples/03_group_run/prd.md` — the canonical reference PRD this SIP would author plan tasks for.

## 14. Revision History

- **Rev 3 (2026-05-09):** Removed the `multi_role_plan_authoring` feature flag before any code shipped. Pre-implementation refactor to a single runtime route per the no-dual-path-flags principle.
  - §5.9–§5.10: replaced "fallback" terminology with `authoring_mode: multi_role | sole_author` and a `sole_author_reason` sub-field (`no_contributors_configured` | `all_proposals_failed`). Sole-author is now a configured mode for short cycles, not just a failure recovery; degraded-sole-author remains a tracked stability signal.
  - §6: cost analysis recomputed without the flag-default-off assumption. Short cycles opt out via `plan_authoring_contributors: []`.
  - §7: dropped `multi_role_plan_authoring` from the config table; `plan_authoring_contributors` is the only knob. Empty list yields sole-author through the same handler chain.
  - §8: restructured the five-PR sequence so 93.0–93.2 are inert additions and **93.3 is the cutover** that rewires `PLANNING_TASK_STEPS` and removes inline authoring from `governance.review_plan`. After 93.3 there is exactly one runtime route for plan production.
  - §9: acceptance criterion #1 reframed from "config-gated by master flag" to "framing pipeline is unconditional; participation, not path, is configurable."
  - §5.7 `merge_decisions.yaml` schema: `authoring_mode` enum updated and `sole_author_reason` field added.
- **Rev 2 (2026-05-05):** Tightening before acceptance — domain-ownership invariants, brief immutability, parser invariants. Original review feedback bundle. (No flag changes.)
- **Rev 1 (2026-04-30):** Initial proposal.

## 15. Post-acceptance amendments

### 15a. Fan-out is sequential; 93.4 folds into the plan-gate review packet; merge rules 2–5 are dropped (2026-10-04)

**What changed.**
- **§5.11's parallel fan-out is sequential.** The proposers run one after another (`src/squadops/cycles/task_plan.py:147-149`, "parallel fan-out deferred"). It was recorded only in a plan-doc amendment, and CLAUDE.md step 5a needs it here. On the single-GPU Spark, parallel inference gives no wall-clock gain.
- **93.4 (the gate package, telemetry, degraded-sole-author surfacing, console hooks) and the §10 tests it needs fold into #950,** the framework-owned review packet at the plan gate. They serve the same reader at the same gate. #950 is placed after Outcome Evaluation (2.4 or later), by the same day's ruling on 2.2's load.
- **§5.8 merge rules 2–5 are dropped:** compatible criteria merging, strictest-wins, `rejected_tasks`, and conflicts blocking the gate. The merger has run with `accepted` and `gap_filled` only (`_plan_merger.py:268,333`) since v1.1.0, and no failure since has been traced to their absence. They are re-proposed if one is.

**Evidence.** The read-only SIP-portfolio audit of 2026-10-04.

**Who ruled it.** the owner's rulings of 2026-10-04 on the SIP-portfolio audit (`sips/PORTFOLIO.md`): "yes, move them to 3.x including capability-backed agents. I accept all your other recommendations to keep SIPs current, reflecting what gets delivered, and where the work is targeted". The supervisor's reading of the ruling assigns 93.4 to #950 and drops rules 2–5. The recommendation offered either path for both, and the owner was told this split when it was recorded.

### 15b. An increment's criterion file that a development task and a qa task both claim is the qa task's (2026-10-29, §5.6 step 2, §5.7, §5.8 rule 1; SIP-0109 §8.1, §24m, §24cr; #2795)

**What was found.** §5.8 rule 1 decides a task's owner by its type, never by the files it names, and no rule covers one file named by tasks from two proposals. An increment's framing (SIP-0109 §8.1) has such files: each new criterion's own test file, which SIP-0109 §24m gives to the qa role ("a file only a dev task names does not count"). The criterion appendix told every proposer to plan "a qa task whose `expected_artifacts` include each of these files". A development proposal can't hold a qa task, since rule 1 drops it, so the development proposer wrote the files into its develop tasks. The qa proposer wrote them into its qa tasks, the merge kept both claims, and the plan validator refused the dual claim (#673), as it should: there is no legitimate dual claim.

On the 2.5 short demonstration's Campaign `cmp_73535ccef891` (increment cycle `cyc_7cbdae00b2ed`, contributors development, qa and strategy), on 2026-10-29:
- **Framing run 2** (`run_bbd39e53bd5f`) was refused by `system:plan_validation` at 11:28Z. Two pairs of tasks both declared the increment's five criterion files.
- **Framing run 3** (`run_ab5d242a1264`) was refused at 11:44Z for the same files, despite the re-roll's rejection appendix.
- **Its `merge_decisions.yaml`** (`art_5ed9aed4b0e9`) recorded both pairs' tasks as "accepted via domain-owner rule". The development proposal (`art_77d5c5817c81`) wrote the files into two develop tasks, one of which named nothing else. The qa proposal (`art_f14cd9fbcd00`) wrote them into two qa tasks.

The re-rolls are spent with no build, the cycle stops at its plan gate, and two such cycles fail a Campaign with `max_unaccepted_increments: 2` before its squad's build is ever judged.

**What changed** (`src/squadops/capabilities/handlers/_plan_merger.py`, `_criterion_files_to_qa`):
1. **The merge is handed the criterion files.** `governance.merge_plan` declares a new context-contract property, `increment_criterion_files`. On an increment's framing the plan composer hands it the criterion files as data (`task_plan._criterion_file_inputs`), in the rows the evaluation is handed (`increment_tree.criterion_file_rows`). A cycle that isn't an increment carries none, and an increment with no new criterion carries an empty list. The merge requires the list on an increment's multi-role merge (`merge.py`, `_increment_criterion_paths`): without it the handler fails, naming the input, and doesn't merge a dual claim the gate would refuse. `merge_proposals` takes the files as a required argument, with no default.
2. **A criterion file a development-side task and a qa task both claim is the qa task's.** It leaves the development task's `expected_artifacts`. So do the task's typed checks that read it (`acceptance_check_spec.check_subject_paths`: a check's path params, and a safelisted command's file). The task no longer writes the file, and a check on a file the task's own tree lacks fails at its evaluation (`file_not_found`) whatever its code does. The task's provenance becomes `modified`, and its reason names each file and the qa task that writes it.
   - **What evidence goes.** Those checks are discarded, not carried to the qa task: each was the development task's row on a criterion file (a `py_compile`, a `function_defined`, a `frontend_compiles`). Their readers were the development task's own acceptance verdict and, on a failure, its correction loop (the analyzer's evidence and the runtime's verifier). The qa task keeps the checks its own proposer wrote on the file, and the criterion tests themselves still run at the increment's evaluation (SIP-0109 §8; for a repository-backed increment, at its delivery, §24cl), which is what judges each criterion.
   - **A known limit, since lifted by §15c:** `check_subject_paths` read paths as written, so it missed a command run from a `cwd` with a relative path and a glob over the criterion directory, and it dropped a `frontend_compiles` on a criterion file, which builds the whole project (#2804).
3. **A development task left with nothing to write is dropped.** Its whole deliverable is the qa tasks'.
   - **Its record.** Each qa task that took its place records it as `merged`: the dropped task's key joins its `source_proposal_task_keys`, its role joins `proposed_by`, and the reason names the files. An operator note names the dropped task's focus.
   - **What is discarded with it:** its description, its prose criteria and its `criteria_refs`. None is carried to the qa task. So if the task described product work beside its criterion files (a view, say, under a task whose `expected_artifacts` named only the view's criterion test), nothing writes that work, and the operator note says so at the gate. Before this rule that plan was refused and cheaply re-rolled; now it passes the gate and the missing work fails at the increment's evaluation.
   - **Its edges.** A dependency on the dropped task is re-pointed to the dropped task's own dependencies (`_through_dropped`), followed through any of them the merge dropped too. The proposal's order is acyclic and authored (#578), so the dependent already came after everything the dropped task needed, and the re-pointed edge keeps both properties. A note is kept only for a dependency of the dropped task that names no task. Moving the edge onto the qa task that took the files would not work: qa tasks follow every development task, so a development dependent would come before its new dependency, which #578's order check refuses, and a qa dependent that is the taker itself would depend on itself.
4. **A criterion file no qa task claims stays where it is,** so no criterion file is left unclaimed (the validator's `validate_increment_criterion_files` still refuses a plan that leaves one to a develop task alone).

**What it doesn't change:**
- a dual claim on any other file, or on a criterion file two qa tasks claim, which the validator still refuses: nothing establishes an owner for those;
- a cycle that isn't an increment, and an increment with no dual claim on a criterion file, whose merge is byte for byte what it was (`test_an_increment_with_no_dual_claim_merges_byte_for_byte_as_with_no_criterion_files`; on `origin/main`'s merger and this one, the worked example and #2795's shape with no criterion files emit the same two documents);
- the sole-author path (§5.10), whose one author writes both kinds of task and is shown the qa wording, which is right for it;
- prose acceptance criteria and a task's description, which the merge doesn't rewrite. A development task's description may still mention a criterion file; its `expected_artifacts` no longer name it.

**How this sits with §15a.** §15a dropped rules 2–5, to be re-proposed if a failure is traced to their absence. This is narrower than any of them: one file rule, on #2795's evidence, using §5.7's `modified` and `merged` actions. It doesn't bring back criteria merging, strictest-wins or `rejected_tasks`.

**The prompt half** is SIP-0109 §24cr: the development proposer is told the files are the qa tasks', and not to list them.

**Evidence.**
- **The wiring:** `tests/unit/capabilities/test_criterion_file_ownership.py` enters at `generate_task_plan` (framing, on `campaign-increment-source`'s defaults), runs `GovernanceMergePlanHandler.handle` on the merge envelope's inputs and an invented pair shaped like #2795's, and puts the merged plan through the framing gate (`_reject_invalid_plan_before_workload_gate`). The canonical `expected_artifacts`, the develop task's remaining checks, every provenance entry and the dropped task's operator note are asserted exactly, and the gate refuses nothing. Its control merges the same pair with no criterion files and the gate refuses all three dual claims.
- **The edges:** no qa proposal (the develop tasks keep every file); a qa proposal that misses one (the develop task keeps it, with its check on it); a dual claim on a product file (still refused); no dual claim (byte for byte); an edge to a dropped task, re-pointed to its own dependency (a qa task that depended on it ends depending on the backend task it depended on, and a develop task that depended on it, on nothing; a chain of dropped tasks is followed through; an edge is never re-pointed onto the task itself; the plan parses, and the only notes are the dropped tasks'); a dependency that names no task, of the dropped task or of a dropped task it depended on (noted on the task whose edge was re-pointed); an increment's merge with no list, or an unreadable one (refused), and a non-increment's or a criterion-less increment's (merged).

**Who ruled.** The supervisor placed #2795's fix in 2.5 under the owner's 2.5 grants, since it refuses a running demonstration Campaign's framings. The issue proposed the rule and the drop's record. The build choices beyond it (the typed checks' drop, the emptied task's drop and its `merged` record, and requiring the list) are the implementer's, for the supervisor's review. #2802's second review, by a fresh agent, approved with notes. The supervisor sent four of them back to the PR: the dropped task's operator note, the statement of what evidence goes, edges re-pointed rather than dropped, and the numbering. The fifth, the subject paths' limits, is #2804.

### 15c. A check's subject is resolved the way its evaluator reads it, and a whole-project check is re-pointed, not dropped (2026-11-03, §15b rule 2; #2804; the owner's go on 2.5.1)

§15b rule 2 named a known limit: the subject of a check was read as written. Three shapes were read wrong. Each is
resolved now as its evaluator reads it.
- **A command run from a `cwd`.** A safelisted command's file is joined to its `cwd` before it is compared
  (`acceptance_check_spec.check_subject_paths`). So `py_compile check_criterion_R1.py` run in `checks` reads
  `checks/check_criterion_R1.py`, and the merge drops that check from a develop task that no longer writes the file.
- **A glob.** A glob param (`count_at_least`) reads every file it matches (`paths_read`). The match is an
  over-approximation of `Path.glob`, since `*` may cross a `/`. That errs toward reading the file.
- **A whole-project check.** `frontend_compiles` runs the whole project's build. Its `file` only says where a failure
  is blamed. A spec now declares such params (`CheckSpec.anchor_params`).
  - When such a check names a given file only as its anchor, the merge keeps it and re-points the anchor to the first
    file the task keeps that the check applies to (`repointed_anchor`).
  - When no kept file qualifies, the check is dropped, as before.
  - Dropping it, as §15b did, could remove the task's only bundler check.

The provenance reason names both counts: the checks dropped, and the whole-project checks re-pointed.

**Evidence:**
- `test_criterion_file_ownership.py::test_each_check_shape_on_a_criterion_file_is_resolved_as_its_evaluator_reads_it`
  runs the three shapes through `merge_proposals`, the merge handler's call. It asserts the exact checks kept and the
  reason.
- `…::test_a_whole_project_check_with_no_file_to_anchor_on_is_dropped` is the edge case.
- The subject-paths table gains the `cwd` row.
- All three fail on §15b's reading. §15b's wiring test, through `GovernanceMergePlanHandler.handle` and the framing
  gate, is unchanged and passes.

**Who ruled.** The owner, 2026-11-03, gave the go on 2.5.1's contents ("go ahead"), which include #2804. The fixes
are the issue's.

### 15d. A brief conflict that can't be read is escalated, and the proposers are shown the entry (2026-11-17, §5.5, §5.8 rule 1; #3163)

**What changed.**
1. **A `brief_conflicts` entry the proposer wrote in a shape that can't be read is escalated to the operator,**
   with why it couldn't be read and what was written. It was dropped at the parse (#187's tolerant parsing), with
   a log line and a name in `degraded_sections` that nothing read.
2. **Both task proposers' output examples show one worked entry,** with the four field names and the two
   severities. They showed `brief_conflicts: []` and a pointer to §5.5.
3. **An advisory section dropped at the parse** (assumptions, risks, the two others) is named in
   `operator_notes`.

**The evidence.** The first cycle under `game_dev_roblox` (`cyc_33b04e40d806`, the Spark, #3041 run plan part 5).
The development proposer raised a disagreement with the brief as a `brief_conflicts` entry, in field names of
its own: `requirement: "M5"`, `issue`, `proposed_resolution`. The parser dropped it twice, at the proposer and
at the merger's read ("skipping malformed brief_conflicts[0] — missing required field: brief_field").
`merge_decisions.yaml` held no disposition and empty `operator_notes`, and the plan gate approved. On its
substance the conflict looks moot. Nobody was in a position to say so.

**The rule.**
- **The parse keeps what it couldn't read** (`ProposedRoleTasks.unread_brief_conflicts`): the section, the
  reason, and the entry as written, whole up to 2,000 characters and cut with the count beyond that. The
  proposal's tasks are kept, as #187 wanted.
- **The merger records each as a disposition** (§5.7): `brief_field` "unread: brief_conflicts[i]",
  `escalated_to_operator`, with the reason and the text. Its severity is unread, so it is held to the stricter
  of the two. `operator_notes` carries it, as it carries every escalation.
- **The shape is one asset** (`request.plan_proposal_brief_conflicts_shape`) rendered into both proposers'
  examples: the empty list, and in comments one entry in the parser's field names. A test parses the shown
  entry with the proposal's own parser, so the asset can't show a field the parser doesn't read.
- The strategy proposer writes guidance, which holds no such list, and is shown nothing.

**What it does not change.** What the plan-review tier approves on. Under `plan_gate: tier` an escalated
conflict, read or unread, is on the record and the tier still approves. That is #3164, for the owner: §24bj's
conditions are the owner's ruling (SIP-0109), and §15a dropped "conflicts block the gate" for merge conflicts
until a failure was traced to its absence.

**The evidence it works.**
- **`test_merge_plan_handler.py`,** entered at `GovernanceMergePlanHandler.handle`: the entry as that cycle
  raised it, a severity outside the two, and prose in place of the list are each one escalated disposition
  holding the reason and the text, with the plan still merged. A dropped advisory section is named.
- **`test_propose_plan_tasks.py`,** entered at each task proposer's `handle` with the real renderer: the prompt
  sent holds the shape, and its shown entry parses to a conflict with nothing unread.
- Two loaded-check rows, `3163-unread-conflict-escalated` and `3163-conflict-shape-asset`.

**Who ruled.** The Spark lane found it and proposed both halves (#3163). The change is the MacBook lane's, under
the owner's standing rule against silent fallbacks (2026-11-10).

### 15e. The plan gate's review packet: 93.4's gate package and its degraded-sole-author warning, as built (2026-12-13, §9 item 9, §10, §15a; #950, the 2.11 plan's §3, P1; the MacBook lane)

**What changes.** At the plan gate, once plan validation has passed and before the tier, the pass-through or a person
decides, the gate assembles one review packet (`cycles.plan_review_packet`, a pure builder in `run_report_builder`'s
shape). It stores the packet for the cycle as `plan_review_packet.md`.
- **Its schema is the framework's,** and each section names where it comes from.
  - **Derived sections, read as facts:** the interface at a glance; the verification coverage by endpoint, covered and
    uncovered (`stacks.scaffold_coverage`, #951's derivation); the task breakdown; how the plan was authored; the delta
    from the revision this framing replaced.
  - **Authored sections, read as claims:** what is built (the brief's objective summary); the decisions taken (the
    manifest's); the open questions and deferrals (the brief's and the manifest's unresolved decisions).
  - A section that can't be computed says why, and never renders empty.
- **93.4's gate package:** the canonical plan, `merge_decisions.yaml` and `plan_authoring_brief.yaml` are named first, as
  primary, each with its artifact id. The rest of the framing run's artifacts follow as intermediate evidence.
- **93.4's degraded-sole-author surfacing (§9 item 9):** a plan whose every proposal failed
  (`sole_author_reason: all_proposals_failed`) opens with an operator warning naming each failed role and its reason.
  The configured mode (`no_contributors_configured`) has no warning. The warning goes on the gate's
  `WORKLOAD_GATE_AWAITING` event (`operator_warnings`), beside the packet's id (`review_packet`), and on the log.
- **The packet is stored against the cycle, never on the run's artifacts.** Every promoted artifact of a framing run is
  handed to the next workload, and the packet is for the reviewer, never for an agent. Its type is
  `plan_review_packet`, and its metadata names the run and the gate.
- **The delta's previous revision:** the run a reviewer returned (`framing_revision_source`), read whole. Or the plan and
  manifest a re-roll after plan validation carries.

**§10's required tests, as built.**
- *The gate package:* `tests/unit/cycles/test_plan_review_tier_wiring.py::test_the_person_a_plan_waits_for_is_handed_its_review_packet`
  enters at `WorkloadGate.decide`. The packet is stored for the cycle, off the run, names the primary artifacts and
  opens with the warning, and the awaiting event carries both.
- *The sole-author handler:* `tests/unit/capabilities/test_merge_plan_handler.py::test_a_plan_authored_alone_records_why_and_every_failure`
  enters at `handle()`. `all_proposals_failed` records each failed role's reason, and empty contributors read
  `no_contributors_configured` with no proposer read.
- *The packet:* `tests/unit/cycles/test_plan_review_packet.py`, built from the authored framing's own artifacts. It
  covers each section, an uncovered endpoint named, both sole-author modes, a section that can't be computed, the
  delta, and stable bytes.

**Not built here, and still #950's.**
- 93.4's authoring telemetry (durations, proposal completeness, merge conflicts, the degraded mode's frequency).
- Its console hooks (the gate card showing the packet and its warnings).
- The lead's synthesis as sections of their own (`governance.review_plan` writes one free-form `planning_artifact.md`).
- A packet rendered to PDF, with diagrams derived from the manifest (#950's rendering addendum).

**What this leaves open for a ruling.** The tier (SIP-0109 §24bj) and #807's pass-through approve a plan whose every
proposal failed when their conditions hold, so the warning then reaches the packet and the log and no person. Whether a
degraded plan must wait for a person is a change to who decides the gate, and is put to the owner rather than made
here.

**Who ruled.** The owner: 93.4's fold into #950 (§15a, 2026-10-04), its placement in the 2.11 plan (§3, P1, adopted
2026-12-10), and the build (2026-12-13, in the MacBook lane's session).

### 15f. 93.4's authoring telemetry, as built (2026-12-13, §15e; the 93.4 plan's "Metrics (M2→M3 gate criteria support)"; #950; the MacBook lane)

**What changes.**
- **The plan gate says how the plan was authored.** When it stores the review packet (§15e), the gate emits
  `workload.plan_authored`, read from `merge_decisions.yaml` (`plan_review_packet.authoring_facts`). It carries:
  - the authoring mode and, alone, why;
  - the proposals' completeness and the roles whose proposal is missing;
  - how many brief conflicts the merge disposed of;
  - for a multi-role plan, whether a role other than development contributed a task.

  Merge decisions that are missing, or can't be read, give `authoring_mode: unread` with why, and are never counted
  as either mode.
- **The metrics bridge counts it** (`events.bridges.metrics`):
  - `plan_authoring_total{authoring_mode, sole_author_reason, proposal_completeness}` gives C2, the degraded
    sole-author rate: `sole_author_reason="all_proposals_failed"` over every plan except the configured
    `no_contributors_configured` ones;
  - `plan_proposals_missing_total{role}`;
  - `plan_brief_conflicts_total`;
  - `plan_multi_role_total{non_development_contribution}` gives C1's sample and numerator.
- **Authoring duration, per step:** `plan_authoring_duration_ms{task_type}` for the steps that author the plan
  (`TaskType.authors_plan`: the development and QA proposers and the merger); the total is their sum. A task's
  success event now carries its handler's run time (`TaskResult.success_payload`, from the handler's evidence), which
  it never did. So `task_duration_ms`, which the bridge has recorded from that payload since SIP-0077, now has values
  too.

**What it doesn't change.** C3 (structural-change candidates) and C4 (plan quality) are already emitted, as the 93.4 plan
says. No dashboard is added here: the counters are Prometheus's, and a panel is the operator's.

**Not built here, and still #950's.** 93.4's console hooks (the gate card showing the packet and its warnings); the
lead's synthesis as sections of their own; and the packet rendered to PDF with derived diagrams.

**Tests.**
- `tests/unit/cycles/test_plan_review_tier_wiring.py::test_the_person_a_plan_waits_for_is_handed_its_review_packet`
  enters at `WorkloadGate.decide`. The gate emits `workload.plan_authored` once, beside the packet's id, with the
  degraded mode and its missing roles.
- `tests/unit/cycles/test_task_dispatcher.py::test_a_success_carries_the_handlers_duration_to_the_authoring_metrics`
  enters at `dispatch_with_retry` with the real metrics bridge listening. A merge step's run time reaches
  `plan_authoring_duration_ms`, and a result without a number records none.
- `tests/unit/events/bridges/test_metrics_bridge.py`: each authoring mode, the unread case, and the duration histogram
  by step.
- `tests/unit/cycles/test_plan_review_packet.py::test_the_authoring_facts_are_read_from_the_merge_decisions`.

### 15g. 93.4's console hooks, as built (2026-12-13, §15e; #3621, #950; the MacBook lane)

**What was found.** The console's run views rendered gate cards from a run's `gates`, which the run API never served
(`RunResponse` carries `gate_decisions`). So no gate card rendered, decided or pending, and a pending inter-workload
gate, the plan gate, had no decision to show and no card to decide it from (#3621).

**What changes.**
- **The run API serves a run's gates** (`RunResponse.gates`, `RunGateResponse`, from both run routes). There is one entry per
  gate the run's workload holds:
  - **decided:** at its latest decision, with decided_by, decided_at and notes;
  - **pending:** the gate its workload's entry in the cycle's `workload_sequence` declares, while the run is completed
    and no decision is recorded for it.

  Each names the plan gate's review packet stored for that run and gate, and the operator warnings it opens with,
  which the gate now keeps in the packet's metadata.
- **The gate card** (`GateDecisionCard.svelte`):
  - decides a `pending` gate as it decides a mid-run gate while the run is waiting;
  - shows the operator warnings above its buttons;
  - shows the review packet on request, read from the artifact's download.
- **The card reads `notes`, which a decision carries.** It used to read `reason`, which no response ever carried.

**Guarded** by `tests/unit/console/test_gate_card_reads_what_the_run_api_serves.py`: every field the card reads off a
gate is one `RunGateResponse` serves, and the run views' `gates` is one `RunResponse` serves.

**Tests.** `tests/unit/cycles/test_api_runs.py::test_a_runs_gates_are_served_for_the_gate_card`, entered at the run
route. It covers three cases:
- a framing run waiting at the plan gate has its pending gate, packet and warnings, and another run's packet isn't
  named;
- a decided gate reads decided;
- a gate isn't offered while its workload still runs.

**Not built here, and still #950's.** The lead's synthesis as sections of their own, and the packet rendered to PDF with
diagrams derived from the manifest.

**Who ruled.** The owner: 93.4's fold into #950 (§15a), its placement in the 2.11 plan (§3, P1), and the build
(2026-12-13, in the MacBook lane's session).

### 15h. The review packet quotes the lead's synthesis (2026-12-13, §15e; #950; the MacBook lane)

**What #950 asked.** The lead owns the synthesis: what matters about the plan, why this decomposition over the
alternatives, and what was deferred and on what reasoning. The framework owns the schema, so that leaving a section
out reads differently from having nothing to report. The lead's review (`governance.review_plan`, `planning_artifact.md`)
wrote one free-form "Consolidated Plan", and the packet quoted none of it.

**What changes.**
- **The lead's review is asked for its synthesis first,** in three sections before the consolidated plan
  (`task_type.governance.review_plan` v0.9.17):
  - `## What is being built`;
  - `## Why this decomposition`;
  - `## Deferred and open`.

  They are its judgment, for the person who rules at the gate, read beside facts the framework derives itself.
- **The packet quotes them** under "The lead's synthesis", with the review's readiness, sufficiency score and blocker
  count from its frontmatter, as authored claims. A section the review didn't write reads "Not written: the lead's
  review has no `## …` section", and a framing with no review says so. The headings are one tuple
  (`plan_review_packet.LEAD_SECTIONS`), which a test holds the prompt to.
- **Nothing refuses a review that leaves a section out.** The handler's validation is unchanged, so this adds no failure
  mode to the plan gate; the packet names the gap.

**Before merge: a replay.** This changes the lead's prompt, so its review is replayed on stored `governance.review_plan`
envelopes (main's prompt against this one). The bar:
- the frontmatter still validates;
- the consolidated plan is still written;
- the three sections are written.

**Not built here.** The packet rendered to PDF with diagrams derived from the manifest (#950's rendering addendum) adds a
rendering dependency, and is put to the owner rather than built.

**Tests.**
- `tests/unit/cycles/test_plan_review_tier_wiring.py::test_the_person_a_plan_waits_for_is_handed_its_review_packet`
  enters at `WorkloadGate.decide`. The gate reads the run's `planning_artifact.md`, and the packet quotes its readiness
  and sections and names the one it lacks.
- `tests/unit/cycles/test_plan_review_packet.py::test_the_lead_synthesis_is_quoted_from_its_review_and_a_missing_part_named`.
- `tests/unit/prompts/test_planning_fragments.py::test_the_lead_is_asked_for_its_synthesis_first_in_the_sections_the_packet_reads`.

**Who ruled.** The owner: #950's design (the synthesis is the lead's, the schema the framework's), its placement in the
2.11 plan (§3, P1), and the build (2026-12-13, in the MacBook lane's session).

### 15i. A plan whose every proposal failed waits for a person at the plan gate (2026-12-13, §9 item 9, §15e; SIP-0109 §24ff; #3618; the owner's ruling)

**What §15e left open.** A plan whose every role's proposal failed is authored by one role alone
(`sole_author_reason: all_proposals_failed`), and §9 item 9 calls that mode a degradation signal. Two deciders approved
such a plan whenever their own conditions held, and neither read how it was authored:
- the plan-review tier (SIP-0109 §24bj);
- #807's pass-through, when the design asks no question.

When either approved, no awaiting event was emitted, so the packet's warning reached the stored packet and the log, and
no person.

**The ruling.** The owner, 2026-12-13, in the MacBook lane's session ("Good with your recommendations", answering #3618's
recommendation): such a plan always waits for a person, whatever the tier or the pass-through would decide. The
configured mode, `no_contributors_configured`, is unaffected: a squad that configures no proposer has its lead author
alone by design.

**What changes.**
- **The tier gains a fifth condition,** `squad_authored`: the squad's proposers authored the plan
  (`plan_review_tier.authorship_check`). Every proposal failing fails it, and the reading names each failed role and
  why. Merge decisions that are absent or can't be read fail it too, since they establish nothing about who wrote the
  plan. The escalation carries the reading to whoever rules the gate.
- **The pass-through skips such a plan.** On a framing gate, the gate reads the run's merge decisions
  (`plan_review_tier.every_proposal_failed`). A plan every proposal failed for waits for a person even when its design
  asks nothing. The awaiting event carries why (`authored_alone`) beside the packet's warnings.
- **Merge decisions the pass-through can't read** leave it as it was. It never read them, and the gate's
  `workload.plan_authored` event (§15f) and the packet already name them unread.
- **One source for the reason:** `merge_decisions.ALL_PROPOSALS_FAILED`, with `MergeDecisions.every_proposal_failed`
  and `failed_proposers()`. The packet's warning and the tier's reading both use it.

**What it costs.** A Campaign whose proposers all fail pauses at the plan gate rather than building. Before, it built a
plan one role wrote.

**Tests.**
- `tests/unit/cycles/test_plan_review_tier_wiring.py::test_a_plan_every_proposal_failed_for_waits_for_a_person_whoever_would_decide`
  enters at `WorkloadGate.decide` with a design that asks nothing, under the tier and under a supervised campaign's
  pass-through. On main, the tier approved and the pass-through approved.
- `…::test_a_plan_one_role_wrote_as_configured_is_decided_as_before`, the configured mode under both.
- `tests/unit/campaigns/test_plan_review_tier.py::test_a_plan_one_role_wrote_because_every_proposal_failed_is_not_the_tiers`:
  every proposal failed, no proposer configured, multi-role, none written, and partial.

**Who ruled.** The owner, 2026-12-13, as above.

### 15j. #950's rendering addendum is unplaced, and §15h's evidence as it was taken (2026-12-13, §15e, §15h; #950; the owner's ruling)

**The rendering addendum is out of 2.11.** The packet rendered to PDF, with diagrams derived from the manifest, adds a
rendering dependency. The owner, 2026-12-13, in the MacBook lane's session ("Good with your recommendations", answering
the recommendation to defer it): not in 2.11. The ledger records it as unplaced, naming #950, which stays open for it.
Every other part of #950 shipped in 2.11 (§15e–§15h). The next plan that wants the packet as a document places it.

**§15h's replay didn't run as written.** The store captures no `governance.review_plan` envelope: capture is per
authoring seam, and the lead's review isn't one. So the evidence is three live framings of the sample application, run
after merge on the Spark's deploy (a2d4c417), each rejected at its plan gate. It is read against the same bar and against
main's last 20 stored reviews. The rule was stated before any reading:
- revert #3624 if any review fails its task or writes no consolidated plan;
- keep it, and strengthen the prompt in a follow-up, if the three sections are written in fewer than 2 of 3.

**Who ruled.** The owner, 2026-12-13, for the deferral. The evidence's shape is the MacBook lane's, under the build's
approval.
