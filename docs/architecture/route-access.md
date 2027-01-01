# Who may call each route

**Generated from the code. Don't edit it by hand:** `UPDATE_ROUTE_ACCESS=1 pytest tests/unit/api/test_route_lanes.py`.

A test holds this page to the code (#3719), so a change to who may call a route always
changes it. Read that change as a change of access.

- **Asks for** is the scope the route declares. A caller without it is refused.
- **And in its code** is each scope the route's own code asks for after that, for some
  callers or some states. A check that isn't of a scope isn't listed: whose chat session
  it is, or whether a reviewer acted in the Campaign.
- `/health/*` asks for no sign-in and only reads. `/auth/*` answers about the caller.

## The roles that hold each scope

| scope | roles |
|---|---|
| admin:write | admin |
| agents:read | admin, operator, viewer |
| agents:write | admin, agent |
| box:deploy | admin, deploy-service |
| box:engineering | engineering-host |
| box:operate | admin |
| campaigns:control | admin |
| campaigns:manage | admin, campaign-supervisor |
| campaigns:read | admin, campaign-supervisor, campaign-triage, operator, viewer |
| campaigns:supervise | admin, campaign-supervisor |
| cycles:read | admin, campaign-supervisor, campaign-triage, operator, viewer |
| cycles:write | admin, operator |
| deploys:authorize | admin |
| deploys:execute | deployer |
| deploys:read | admin, deploy-verifier, deployer |
| deploys:verify | deploy-verifier |
| memory:approve | admin |
| memory:draft | admin |
| memory:instruct | admin |
| memory:note | admin |
| memory:read | admin, campaign-supervisor, campaign-triage, operator, viewer |
| memory:replay | admin, campaign-supervisor |
| operations:request | agent |
| release-files:read | admin, outcome-reviewer, release-preparer |
| release-files:submit | release-preparer |
| scenarios:approve | admin |
| scenarios:draft | admin, campaign-supervisor |
| scenarios:read | admin, campaign-supervisor, campaign-triage, outcome-reviewer |
| scenarios:review | admin, outcome-reviewer |
| tasks:read | admin, operator, viewer |
| tasks:write | admin, operator |
| workers:read | admin, campaign-supervisor, campaign-triage, operator, viewer |
| workers:serve | worker |

## The routes

| method | route | asks for | and in its code |
|---|---|---|---|
| GET | `/api/v1/agents/messaging` | none: whoever is signed in may see which agents answer a message |  |
| POST | `/api/v1/agents/status` | agents:write |  |
| PUT | `/api/v1/agents/status/{agent_id}` | agents:write |  |
| GET | `/api/v1/agents/{agent_id}/assignments` | agents:read |  |
| GET | `/api/v1/artifacts/{artifact_id}` | cycles:read |  |
| GET | `/api/v1/artifacts/{artifact_id}/download` | cycles:read |  |
| POST | `/api/v1/artifacts/{artifact_id}/promote` | cycles:write |  |
| POST | `/api/v1/assignments` | admin:write |  |
| GET | `/api/v1/assignments/{assignment_id}` | agents:read |  |
| POST | `/api/v1/box/deploy-hold` | box:deploy |  |
| POST | `/api/v1/box/deploy-hold/release` | box:deploy |  |
| POST | `/api/v1/box/engineering-session` | box:engineering |  |
| POST | `/api/v1/box/engineering-session/close` | box:engineering |  |
| GET | `/api/v1/box/lease` | campaigns:read |  |
| POST | `/api/v1/box/lease` | box:operate |  |
| POST | `/api/v1/box/lease/release` | box:operate |  |
| GET | `/api/v1/campaigns` | campaigns:read |  |
| POST | `/api/v1/campaigns` | campaigns:manage |  |
| POST | `/api/v1/campaigns/validate` | campaigns:manage |  |
| GET | `/api/v1/campaigns/{campaign_id}` | campaigns:read |  |
| POST | `/api/v1/campaigns/{campaign_id}/abort` | campaigns:manage |  |
| GET | `/api/v1/campaigns/{campaign_id}/assessments` | campaigns:read |  |
| GET | `/api/v1/campaigns/{campaign_id}/backlog` | campaigns:read |  |
| POST | `/api/v1/campaigns/{campaign_id}/classifications` | campaigns:supervise |  |
| POST | `/api/v1/campaigns/{campaign_id}/contribution-dismissal` | campaigns:control |  |
| POST | `/api/v1/campaigns/{campaign_id}/contributions` | campaigns:manage |  |
| GET | `/api/v1/campaigns/{campaign_id}/control-log` | campaigns:read |  |
| POST | `/api/v1/campaigns/{campaign_id}/equipment-transitions` | campaigns:control |  |
| GET | `/api/v1/campaigns/{campaign_id}/escalations` | campaigns:read |  |
| POST | `/api/v1/campaigns/{campaign_id}/escalations/{escalation_id}/answer` | campaigns:supervise |  |
| POST | `/api/v1/campaigns/{campaign_id}/goal-delegation` | campaigns:control |  |
| GET | `/api/v1/campaigns/{campaign_id}/lease` | campaigns:read |  |
| POST | `/api/v1/campaigns/{campaign_id}/lease` | campaigns:supervise |  |
| POST | `/api/v1/campaigns/{campaign_id}/lease/release` | campaigns:supervise |  |
| GET | `/api/v1/campaigns/{campaign_id}/ledger` | campaigns:read |  |
| GET | `/api/v1/campaigns/{campaign_id}/logs` | scenarios:review |  |
| GET | `/api/v1/campaigns/{campaign_id}/logs/{cycle_id}/{service}` | scenarios:review |  |
| GET | `/api/v1/campaigns/{campaign_id}/model-use` | campaigns:read |  |
| GET | `/api/v1/campaigns/{campaign_id}/package` | campaigns:read |  |
| POST | `/api/v1/campaigns/{campaign_id}/package` | campaigns:manage |  |
| POST | `/api/v1/campaigns/{campaign_id}/pause` | campaigns:supervise |  |
| POST | `/api/v1/campaigns/{campaign_id}/resume` | campaigns:manage | campaigns:control, campaigns:supervise |
| POST | `/api/v1/campaigns/{campaign_id}/review-pushes` | campaigns:manage |  |
| POST | `/api/v1/campaigns/{campaign_id}/start` | campaigns:manage |  |
| DELETE | `/api/v1/chat/sessions/{session_id}` | none: a chat session is its owner's (`_owned_session`) |  |
| GET | `/api/v1/chat/sessions/{session_id}/capture-choices` | none: a chat session is its owner's (`_owned_session`) |  |
| POST | `/api/v1/chat/sessions/{session_id}/captures` | none: a chat session is its owner's (`_owned_session`) |  |
| GET | `/api/v1/chat/sessions/{session_id}/messages` | none: a chat session is its owner's (`_owned_session`) |  |
| POST | `/api/v1/chat/{agent_id}` | none: a chat session is its owner's (`_owned_session`) |  |
| GET | `/api/v1/chat/{agent_id}/sessions` | none: a chat session is its owner's (`_owned_session`) |  |
| GET | `/api/v1/cycle-request-profiles` | cycles:read |  |
| GET | `/api/v1/cycle-request-profiles/{profile_name}` | cycles:read |  |
| POST | `/api/v1/cycle-request-profiles/{profile_name}/resolve` | cycles:read |  |
| POST | `/api/v1/deploy-records/{deploy_id}/verifications` | box:deploy |  |
| GET | `/api/v1/intervention-ledgers/{campaign_id}` | campaigns:read |  |
| POST | `/api/v1/intervention-ledgers/{campaign_id}/classifications` | campaigns:supervise |  |
| POST | `/api/v1/intervention-ledgers/{campaign_id}/declared` | campaigns:supervise |  |
| GET | `/api/v1/memory-records` | none: a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3) |  |
| POST | `/api/v1/memory-records` | none: a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3) |  |
| GET | `/api/v1/memory-records/{record_id}` | none: a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3) |  |
| POST | `/api/v1/memory-records/{record_id}/revisions` | none: a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3) |  |
| GET | `/api/v1/memory-records/{record_id}/revisions/{number}/source` | none: a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3) |  |
| GET | `/api/v1/memory-records/{record_id}/uses` | none: a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3) |  |
| POST | `/api/v1/memory-records/{record_id}/withdrawal` | none: a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3) |  |
| GET | `/api/v1/models` | cycles:read |  |
| POST | `/api/v1/models/pull` | cycles:write |  |
| GET | `/api/v1/models/pull/{pull_id}/status` | cycles:read |  |
| GET | `/api/v1/models/pulled` | cycles:read |  |
| DELETE | `/api/v1/models/{model_name:path}` | cycles:write |  |
| GET | `/api/v1/projects` | cycles:read |  |
| POST | `/api/v1/projects` | admin:write |  |
| GET | `/api/v1/projects/{project_id}` | cycles:read |  |
| PUT | `/api/v1/projects/{project_id}` | admin:write |  |
| POST | `/api/v1/projects/{project_id}/annotations/{annotation_id}/review` | memory:approve |  |
| POST | `/api/v1/projects/{project_id}/approvals/{approval_id}/revocation` | memory:approve |  |
| POST | `/api/v1/projects/{project_id}/archive` | admin:write |  |
| GET | `/api/v1/projects/{project_id}/artifacts` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/artifacts/ingest` | cycles:write |  |
| GET | `/api/v1/projects/{project_id}/baseline` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/baseline` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/baseline/{artifact_type}` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/baseline/{artifact_type}` | cycles:write |  |
| POST | `/api/v1/projects/{project_id}/baselines` | admin:write |  |
| GET | `/api/v1/projects/{project_id}/contributions` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/contributions` | admin:write |  |
| GET | `/api/v1/projects/{project_id}/cycles` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/cycles` | cycles:write |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/artifacts` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/assessment` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/cycles/{cycle_id}/cancel` | cycles:write |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/prompts` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/prompts/{prompt_id}` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/cycles/{cycle_id}/proposal-rating` | campaigns:supervise |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/remote-operations` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/remote-operations/{operation_id}` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/remote-operations/{operation_id}/evidence/{name}` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs` | cycles:write |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/artifacts` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/cancel` | cycles:write |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/checkpoints` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/gates/{gate_name}` | none: the gate decides the scope (`_gate_scopes`) | campaigns:control, campaigns:supervise, cycles:write |
| POST | `/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/resume` | cycles:write |  |
| GET | `/api/v1/projects/{project_id}/cycles/{cycle_id}/tasks` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/development-configuration` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/development-configurations` | admin:write |  |
| GET | `/api/v1/projects/{project_id}/development-configurations/{revision}` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/exposures` | memory:read |  |
| POST | `/api/v1/projects/{project_id}/exposures/{exposure_id}/assessments` | memory:draft |  |
| GET | `/api/v1/projects/{project_id}/goal-set` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/goal-set/assessments` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/goal-set/assessments` | cycles:read | admin:write, campaigns:supervise |
| POST | `/api/v1/projects/{project_id}/goal-set/backlog/{item_id}/split` | cycles:read | admin:write, campaigns:supervise |
| POST | `/api/v1/projects/{project_id}/goal-set/candidates` | cycles:read | admin:write, campaigns:supervise |
| POST | `/api/v1/projects/{project_id}/goal-set/candidates/{candidate_id}/drop` | cycles:read | admin:write, campaigns:supervise |
| POST | `/api/v1/projects/{project_id}/goal-set/candidates/{candidate_id}/promote` | cycles:read | admin:write, campaigns:supervise |
| GET | `/api/v1/projects/{project_id}/goal-set/revisions` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/goal-set/revisions` | admin:write |  |
| GET | `/api/v1/projects/{project_id}/goal-set/revisions/{revision}` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/history` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/initializations` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/initializations` | admin:write |  |
| POST | `/api/v1/projects/{project_id}/integration-check` | campaigns:manage |  |
| GET | `/api/v1/projects/{project_id}/lessons` | memory:read |  |
| POST | `/api/v1/projects/{project_id}/lessons` | memory:draft |  |
| GET | `/api/v1/projects/{project_id}/lessons/absence-rates` | memory:read |  |
| POST | `/api/v1/projects/{project_id}/lessons/{revision_id}/approvals` | memory:approve |  |
| GET | `/api/v1/projects/{project_id}/lessons/{revision_id}/supplied-together` | memory:read |  |
| GET | `/api/v1/projects/{project_id}/observations` | memory:read |  |
| POST | `/api/v1/projects/{project_id}/observations/{source_id}/annotations` | memory:draft |  |
| GET | `/api/v1/projects/{project_id}/prd-content` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/profile` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/replays` | memory:replay |  |
| POST | `/api/v1/projects/{project_id}/replays` | memory:replay |  |
| GET | `/api/v1/projects/{project_id}/replays/{replay_id}` | memory:replay |  |
| POST | `/api/v1/projects/{project_id}/restore` | admin:write |  |
| GET | `/api/v1/projects/{project_id}/snapshots/{unit_kind}/{unit_id}` | memory:read |  |
| POST | `/api/v1/projects/{project_id}/snapshots/{unit_kind}/{unit_id}/rebindings` | memory:instruct |  |
| GET | `/api/v1/projects/{project_id}/source-file` | cycles:read |  |
| GET | `/api/v1/projects/{project_id}/syncs` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/syncs` | admin:write |  |
| GET | `/api/v1/projects/{project_id}/unintegrated-increments` | cycles:read |  |
| POST | `/api/v1/projects/{project_id}/validate` | admin:write |  |
| POST | `/api/v1/remote-operations` | operations:request |  |
| GET | `/api/v1/remote-operations/{operation_id}` | operations:request |  |
| POST | `/api/v1/remote-operations/{operation_id}/cancel` | operations:request |  |
| GET | `/api/v1/scenario-evaluations` | scenarios:review |  |
| POST | `/api/v1/scenario-evaluations` | scenarios:review |  |
| POST | `/api/v1/scenario-evaluations/evidence/purge` | scenarios:approve |  |
| GET | `/api/v1/scenario-evaluations/{evaluation_id}` | scenarios:review |  |
| GET | `/api/v1/scenario-evaluations/{evaluation_id}/evidence` | scenarios:review |  |
| GET | `/api/v1/scenario-evaluations/{evaluation_id}/plays` | scenarios:review |  |
| GET | `/api/v1/scenario-play-sets` | scenarios:review |  |
| POST | `/api/v1/scenario-play-sets` | scenarios:review |  |
| GET | `/api/v1/scenario-play-sets/{digest}` | scenarios:review |  |
| POST | `/api/v1/scenario-play-sets/{digest}/approvals` | scenarios:approve |  |
| POST | `/api/v1/scenario-play-sets/{digest}/approvals/{campaign_id}/ruling` | scenarios:approve |  |
| GET | `/api/v1/scenario-suites` | scenarios:read |  |
| POST | `/api/v1/scenario-suites` | scenarios:draft |  |
| GET | `/api/v1/scenario-suites/{digest}` | scenarios:read |  |
| POST | `/api/v1/scenario-suites/{digest}/approval` | scenarios:approve |  |
| GET | `/api/v1/scenario-suites/{digest}/content` | scenarios:review |  |
| GET | `/api/v1/squad-profiles` | cycles:read |  |
| POST | `/api/v1/squad-profiles` | cycles:write |  |
| GET | `/api/v1/squad-profiles/active` | cycles:read |  |
| POST | `/api/v1/squad-profiles/active` | cycles:write |  |
| DELETE | `/api/v1/squad-profiles/{profile_id}` | cycles:write |  |
| GET | `/api/v1/squad-profiles/{profile_id}` | cycles:read |  |
| PUT | `/api/v1/squad-profiles/{profile_id}` | cycles:write |  |
| POST | `/api/v1/squad-profiles/{profile_id}/activate` | cycles:write |  |
| POST | `/api/v1/squad-profiles/{profile_id}/clone` | cycles:write |  |
| GET | `/api/v1/workers` | workers:read |  |
| POST | `/api/v1/workers/sessions` | workers:serve |  |
| POST | `/api/v1/workers/sessions/{session_id}/claims` | workers:serve |  |
| POST | `/api/v1/workers/sessions/{session_id}/heartbeats` | workers:serve |  |
| POST | `/api/v1/workers/sessions/{session_id}/results` | workers:serve |  |
| GET | `/api/v1/workers/{worker_id}` | workers:read |  |
