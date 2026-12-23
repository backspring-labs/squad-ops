# SquadOps – Agent Squad Framework

## Overview
**SquadOps** is an AI agent collaboration framework for software development. The system implements a role-based agent architecture where specialized agents handle different aspects of development tasks, from requirements analysis to application deployment.

**Current Status**: v2.10.0 — what a squad needs to propose, verify and repair a gameplay change to a Roblox game: play actions that reach a named place or state, readings compared across steps, a map of the place for the proposer, screenshots tied to their play, declared coverage gaps, mechanical checks before a person reads a proposal, a compile check before any play, and a lesson replay an API client can run. **Its claim isn't met:** no supervised Campaign has yet made three consecutive improvements to the game. The counted Campaign accepted none of one attempted, and a second attempt stopped at rehearsal; the certification is a separate run after the cut. The inference stack was measured against two candidates and kept. v2.9.1 — the 2.9 line's first patch: a setup failure the run named and repaired stays repaired, a scenario's `move_to` can arrive, and the Studio worker's record says when it acted and which console reader it read with. v2.9.0 — stabilization, feature-free: the evidence of a supervised Roblox Campaign can be trusted, an unattended worker is safe, and plays are 22% faster. A candidate's own setup failure is named at its file and line and repaired in the run; an abort stops the operations it owns; every view of a cycle reads one ending; a dedicated worker brings Studio forward only when nobody's input is at risk. It changed the machinery, not the game: 2.10 is where gameplay comes in. v2.8.1 — the 2.8 line's first patch: the Roblox scenario-writing skill carries the rules the increment gate applies, the runtime no longer stalls a worker after a gate, a Studio that changed release channel runs nothing until re-qualified, a cycle's recorded ending decides its status, and the Campaign-level repair of a blocked candidate is proved on a played product. v2.8.0 — a squad builds and plays an existing Roblox game: on the counted run's first attempt it took two consecutive increments of a private copy of Tower Ascension from design to accepted source, each proved in a real play session in Roblox Studio (SIP-0117, SIP-0118), with agents carrying replay-tested skillsets (SIP-0116). v2.7.0 — the 2.6 line's debts closed (stabilization, feature-free): a verdict says what happened, a run survives a power loss, a reboot or a redelivered task, and an unattended scripted Campaign ran 10 h 52 min through a pause, a token expiry, an upstream push and a restart. v2.6.1 — the 2.6 line's first patch: a rebuilt console plugin reaches the browser, the selected model engine comes back after a reboot, and a deploy runs the Caddyfile it pulled. v2.6.0 — a Project's goal set: an owner-ordered backlog of goals drives a Campaign one item at a time, what's learned returns to the goal set as a new revision, and the record shows it (SIP-0115). The claim is the machinery; how well a Project's product improves is an operator's work on the released line.

---

## Mission
- **Learn**
- **Build**
- **Experiment**

*repeat.*

---

## Core Components

### Architecture
- **Hexagonal Architecture** – Ports & adapters pattern with clean domain/infrastructure separation
- **Dependency Injection** – Constructor-injected dependencies for testability
- **Unified Agent Build** – Single multi-stage Dockerfile for all agent roles
- **Distributed Execution** – RabbitMQ-based task dispatch across 6 agent containers

### Agent Framework
- **Agent Squad** – 6 agents: Max (Lead), Neo (Dev), Nat (Strategy), Bob (Builder), Eve (QA), Data (Analytics)
- **BaseAgent** – DI-enabled base class with full port injection (LLM, memory, queue, telemetry, filesystem)
- **Capability Contracts** – Declarative delivery expectations with acceptance checks (SIP-0058)

### Cycle Execution Pipeline (SIP-0064/0066/0068/0076–0080/0083)
- **Cycle API** – Create, monitor, and manage execution cycles via REST API
- **Task Planning** – Automatic task plan generation from PRD references
- **Dispatched Flow Executor** – Sequential task dispatch to agent containers via RabbitMQ
- **Gate Decisions** – Human-in-the-loop approval gates between pipeline stages
- **Artifact Management** – Typed artifact ingestion and retrieval per run with promotion model
- **Build Capabilities** – Agents produce executable source code, tests, and config from plans (SIP-0068)
- **Pulse Verification** – Cadence-bounded checks at pipeline boundaries with bounded repair loops (SIP-0070)
- **Assembly** – CLI command to assemble build artifacts into a runnable project directory
- **Workload Protocols** – Planning, implementation, and wrapup lifecycle with structured handoffs (SIP-0078/0079/0080)
- **Event System** – 25-event taxonomy with lifecycle bus and bridge subscribers (SIP-0077)
- **Correction Protocol** – Detect → RCA → decide → repair with durable checkpoint/resume (SIP-0079)

### Infrastructure Adapters
- **Secrets** – Pluggable providers (env, file, docker_secret) with `secret://` URI resolution
- **Persistence** – PostgresRuntime with connection pooling, SSL, and health checks
- **Cycle Registry** – Postgres-backed durable cycle/run/gate storage (SIP-0067)
- **Comms** – RabbitMQ adapter for inter-agent messaging
- **Telemetry** – OpenTelemetry + LangFuse LLM observability (SIP-0061)
- **Auth** – Keycloak OIDC with JWT validation and audit logging (SIP-0062)

### Services
- **Runtime API** – FastAPI service with cycle execution, auth middleware, and Postgres migrations (SIP-0048)
- **CLI** – Typer-based CLI for cycle management (`squadops cycles create/show/list`, `squadops runs gate`) (SIP-0065)
- **PostgreSQL** – Cycle registry, task logging, and state persistence
- **Redis** – Caching and performance optimization
- **RabbitMQ** – Inter-agent message queue
- **Keycloak** – OIDC identity provider with realm auto-provisioning
- **LangFuse** – LLM observability with cross-process trace linking
- **Prefect** – Workflow orchestration and DAG visibility
- **Ollama** – Local LLM inference (runs natively)
- **Console** – Control-plane UI with Continuum plugin shell (SIP-0069)
- **Caddy** – Reverse proxy for console and API
- **Docker Compose** – 17-service development environment

---

## Documentation
Comprehensive documentation and protocols are available in `/docs/`:

- **SIPs (SquadOps Improvement Proposals)** – ~98 protocol specifications in `sips/` directory (63 implemented, 8 accepted, 20 deprecated; drafts in `sips/proposed/`)
- **IDEA Documents** – 79 strategic ideas including Reasoning Telemetry Sharing, Squad Memory Pool, Observer Governance
- **Architecture Documents** – Design guides for agent implementations and handoff templates
- **Book Chapters** – 9 chapters covering methodology, implementation, and operations
- **Plans** – Implementation plans for major SIPs in `docs/plans/`
- **Retrospectives** – Run analyses and lessons learned (2025 WarmBoot era → cycle era; distilled in `docs/book/WARMBOOT_ERA_LESSONS.md`)
- **Protocols** – Testing, data governance, communication patterns

**Total Documentation**: ~84,000 lines across 260+ markdown files

---

## Repo Structure
```
/src/squadops/        # Core framework (hexagonal architecture)
├── ports/            # Abstract interfaces (secrets, db, comms, cycles, auth, telemetry)
├── agents/           # BaseAgent with DI, entrypoint, role definitions
├── capabilities/     # Capability contracts & workload runner (SIP-0058)
│   └── handlers/     # Cycle task handlers (strategy, dev, QA, data, governance, build, wrapup)
├── orchestration/    # AgentOrchestrator, HandlerExecutor
├── cycles/           # Cycle models, lifecycle state machine, task planning
├── auth/             # Auth models, JWT validation, middleware
├── cli/              # Typer CLI commands and CRP contract packs
├── api/              # FastAPI runtime API service (SIP-0048)
│   └── runtime/      # Routes, DTOs, DI wiring, migrations
├── telemetry/        # LLM observability models and NoOp adapter
├── memory/           # Cross-Cycle Memory: lessons, typed records, recall (SIP-0110)
├── llm/              # LLM router abstraction with dynamic provider registry
├── config/           # Configuration loading (SQUADOPS__* env vars)
├── tasks/            # TaskEnvelope, TaskResult models (A2A message format)
├── events/           # Cycle event bus, event types, bridge subscribers (SIP-0077)
└── core/             # Core utilities (SecretManager)
/adapters/            # Concrete implementations
├── secrets/          # env, file, docker_secret providers
├── comms/            # RabbitMQ adapter
├── persistence/      # PostgreSQL runtime
├── cycles/           # DispatchedFlowExecutor, MemoryCycleRegistry, PostgresCycleRegistry
├── telemetry/        # LangFuse adapter with buffering, flush, redaction
├── auth/             # Keycloak adapter, JWT middleware
├── capabilities/     # Filesystem repository, ACI executor
└── llm/              # Ollama adapter
/agents/              # Agent definitions and Dockerfile
├── Dockerfile        # Unified multi-stage agent build
└── instances/        # Agent instance configurations
/sips/                # SquadOps Improvement Proposals
├── proposals/        # Unnumbered drafts
├── accepted/         # Numbered, approved
├── implemented/      # Matched to code
└── registry.yaml     # Canonical index
/tests/               # Test suite (5,500+ tests)
├── unit/             # Unit tests (mocked deps)
├── integration/      # Integration tests (real services)
└── conftest.py       # Global fixtures
/docs/                # Documentation and protocols
/scripts/             # Development and maintainer scripts
/infra/               # Database migrations and DDL
docker-compose.yml    # 17-service development environment
```

---

## Reference Applications
- **play_game** – Tic-Tac-Toe game built end-to-end by the agent squad (plan + build + test)
- **hello_squad** – Minimal CLI greeting script (simplest build-capable example)
- **group_run** – Multi-module running activity logger (multi-file build example)

Each ships with a PRD (`examples/<project>/prd.md`) and a cycle request profile.

```bash
# Run a full plan-then-build cycle
squadops cycles create play_game --squad-profile full --request-profile build
squadops cycles show play_game <cycle-id>
squadops runs gate play_game <cycle-id> <run-id> plan-review --approve
squadops runs assemble play_game <cycle-id> <run-id> --out ./output
```

---

## Getting Started

Bootstrap a fresh machine with one command using a [bootstrap profile](docs/GETTING_STARTED.md):

```bash
./scripts/bootstrap/bootstrap.sh dev-mac      # macOS
./scripts/bootstrap/bootstrap.sh dev-pc       # WSL2 / Ubuntu
./scripts/bootstrap/bootstrap.sh local-spark  # DGX Spark (GPU)
```

Then verify and start working:

```bash
squadops doctor dev-mac                       # Validate environment
squadops login                                # Authenticate via Keycloak
squadops cycles create play_game --squad-profile full --request-profile smoke
```

See [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) for full setup instructions, profile details, and troubleshooting

---

## Development Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md) for the full release timeline.

**Current**: v2.10.0 — a supervised Campaign's tools for gameplay (the 2.10 plan; cut record `docs/plans/verification-sets/2-10-0-cut-record.md`): a move to a named instance or state with its arrival read (SIP-0117 R5.40, R5.50), cross-step readings (R5.41), the place map and its check at the proposal seam (R5.39), screenshots per play step (R5.43), declared coverage gaps and the seam's mechanical checks (SIP-0109 §24ek), a compile check of changed client scripts (SIP-0118 R5.13), a Project's pinned place (R5.49), and a lesson replay over the API (SIP-0110 §5at to §5az). Phase 0 measured TensorFold 1.3.7 and Flash Next and kept the 27B on 0.6.6 (SIP-0111 §9z). **The certification claim is not met** (`2-10-0-certification-record.md`): 0 increments accepted of 1 attempted, and the second attempt stopped at rehearsal. v2.9.1 — the 2.9 line's first patch (the 2.9.1 plan; cut record `docs/plans/verification-sets/2-9-1-cut-record.md`): a setup-failure correction kept when it fixes its error (SIP-0117 R5.38), `move_to` able to arrive (#3298), the worker logging each front reading (#3303), and `environment` naming the console reader (#3313). Move the worker between cycles. v2.9.0 — stabilization (the 2.9 plan; cut record `docs/plans/verification-sets/2-9-0-cut-record.md`): a candidate's setup failure attributed and repaired in the run (SIP-0117 R5.32), an abort that governs its remote operations (R5.30, R5.34, R5.35), one ending in every view of a cycle, a dedicated worker that brings Studio forward safely (R5.33, R5.37), plays 22.52% faster on a matched set (R5.36), a bounded `qa.test`, and the FastAPI, aio-pika and ruff moves. The certification window passed on the final deploy with nobody at the Mac. v2.8.1 — the 2.8 line's first patch: the scenario-writing skill's six rules and self-review (replayed, and played on broken builds), the vault off the event loop (no worker request over 2 s across 32 gate entries), Studio's release channel in the worker's proof, a cycle's ending read from its end record, an answered escalation that reads answered, a Luau product's own `qa.test` prompt, and §10 row 8 proved on a played product. v2.8.0 — **game development (SIP-0117, SIP-0118):** a worker serves Roblox Studio to the squad's cycles; a change request freezes a play scenario that fails on the accepted game and must pass on the candidate; a Campaign accepts an increment on revision-bound Studio evidence and replays every earlier increment's scenario. Agents carry versioned skillsets, replay-tested before use (SIP-0116). The counted run took two increments of Tower Ascension on its first attempt, and the repair diagnostic proved the correction route on a played product. v2.7.0 — stabilization: the 2.6 line's debts closed. A verdict says what happened (D1, the page and criterion readers); a run survives a power loss, a reboot or a redelivered task; a scripted squad answers every call from a recorded script, and the overnight soak on it held for 10 h 52 min; a product increment was accepted end to end on a Project SquadOps didn't build; and the Project reads what merged at the point a draft needs it. v2.6.1 — the 2.6 line's first patch (console plugins cached by version, the engine back after a reboot, a deploy that restarts Caddy on a Caddyfile change, Home's Create Cycle, a Signal view that no longer stalls the API, and qa briefs against criterion tests that assert nothing). v2.6.0 — **Project Goals and Backlog (SIP-0115):** a Project keeps a goal set of goals, expected results and an ordered backlog; a Campaign proposes the next eligible item of the revision it reads, runs it through its cycles to a named ending, and reads a new revision without being interrupted. Candidates, assessments and promotions return learning to the goal set, and an operator reaches all of it through scoped principals. A product runs on its own stack, and the console gains a read-only Campaigns view. Read on battle-trainer; the unattended overnight claim moved to 2.7.

---

## Current Status
**Framework Version**: 2.10.0
**Development Status**: Verified canonical app build (SIP-0098/0099/0100/0102 golden-path arc: contract-owned acceptance, deterministic scaffolding, frozen-file enforcement, sandbox audit) with complete verification-evidence integrity (SIP-0096: earned verdicts, disclosed waivers, inert detection) on stabilized multi-agent orchestration (post-SIP-0097 decomposition, extended by the 1.5 extraction of context assembly, planning, and typed-check governance into declared registries) with the Agent Runtime State platform (SIP-0089: runtime modes, duty scheduler, FocusLease, RuntimeActivity), console UI, distributed cycle execution, multi-run cycle orchestration, workload protocols (planning → implementation → wrapup), cycle event system, correction protocol with checkpoint/resume, maintainer-only cycle replay (SIP-0101 minimum slice), agent build capabilities, Prefect task-scoped log streaming, durable persistence, authentication, CLI tooling, profile-driven bootstrap, test quality enforcement, and full observability stack.

### Project Statistics
*As of 2026-09-01 (v1.7.0):*
- **~61,000 lines** of Python source code (src + adapters)
- **~88,000 lines** of test code
- **~119,000 lines** of documentation
- **7,900+ tests** passing in regression suite
- **~98 SIPs** (64 implemented, 7 accepted, 20 deprecated; proposals/drafts in `sips/proposed/`)

### Functional Components
- 6 Agents: Max (Lead), Neo (Dev), Nat (Strategy), Bob (Builder), Eve (QA), Data (Analytics)
- Cycle Execution API with runs, gates, and artifact management (SIP-0064)
- Distributed flow execution via RabbitMQ (SIP-0066)
- Postgres-backed cycle registry with migrations (SIP-0067)
- Workload protocols: planning, implementation, and wrapup lifecycle (SIP-0078/0079/0080)
- Cycle event system with 25-event taxonomy and bridge subscribers (SIP-0077)
- Correction protocol: detect → RCA → decide → repair with checkpoint/resume (SIP-0079)
- Multi-run cycle orchestration with auto-gate and workload forwarding (SIP-0083)
- Workload & gate canon with artifact promotion model (SIP-0076)
- LangFuse LLM observability with cross-process trace linking (SIP-0061)
- Keycloak OIDC authentication with JWT middleware and audit logging (SIP-0062)
- CLI for cycle management with cycle request profile contract packs (SIP-0065)
- Capability contracts with declarative acceptance checks (SIP-0058)
- Task planning with automatic task flow generation (plan + build modes)
- Agent build capabilities: source code, tests, and config generation (SIP-0068)
- Builder role: dedicated product builder agent (SIP-0071)
- Stack-aware development capabilities with file classification (SIP-0072)
- LLM budget and timeout controls with prompt guard (SIP-0073)
- Pulse verification at pipeline boundaries with bounded repair loops (SIP-0070)
- Assembly CLI command for extracting build artifacts into runnable projects
- LLM router abstraction with Ollama adapter
- Cross-Cycle Memory: approved lessons and typed records in Postgres (SIP-0110)
- OpenTelemetry with trace correlation
- Console Control-Plane UI with Continuum plugin shell and auth BFF (SIP-0069)
- Profile-driven bootstrap with doctor validation (SIP-0081)
- Time budget awareness across cycle execution (SIP-0082)
- Prompt registry integration for versioned prompt management (SIP-0084)
- Console messaging capability for operator ↔ squad communication (SIP-0085)
- Test quality enforcement: AST linter blocking in regression suite
- Docker build system with deterministic multi-stage builds
- 17-service Docker Compose development environment

---

## Docker Build Process

SquadOps uses a **build-time assembly approach** for creating agent containers:

### Build Script
The `scripts/dev/build_agent.py` script:
- Reads agent `config.yaml` to resolve dependencies automatically
- Assembles only required files into `dist/agents/{role}/`
- Generates build artifacts (`manifest.json`, `agent_info.json`)
- Creates deterministic builds with SHA256 build hash

### Usage
```bash
# Build agent package locally (required before Docker build)
python scripts/dev/build_agent.py <role>

# Rebuild and deploy all agents
./scripts/dev/ops/rebuild_and_deploy.sh agents

# Rebuild runtime-api only
./scripts/dev/ops/rebuild_and_deploy.sh runtime-api

# Rebuild everything
./scripts/dev/ops/rebuild_and_deploy.sh all
```
