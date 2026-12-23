# The runtime-api URL surface — lanes, versioning, and the rule for new routes

**Status:** the owning standard for the runtime-api HTTP surface (#218). `CLAUDE.md`'s
"API Conventions" summarises it; this document is the full statement, the audit of the
current surface against it, and the record of the decisions the audit forced.
**Enforced** by `tests/unit/api/test_route_lanes.py`, which enumerates every router the
runtime API registers and asserts each route sits in a lane.

## Why a standard

By 1.1 the surface carried four URL-prefix conventions, each chosen per SIP in isolation:
`/api/v1/*` (SIP-0064/74/75), unversioned `/api/chat` + `/api/agents` (SIP-0085, one
commit, no rationale), `/health/*` (SIP-0069/0089) and `/auth/*` (SIP-0062). Nothing owned
the surface as a whole; one document claimed it was already consistent; and the SIP-0089
assignment API needed a rule for where a new resource goes and found none. A prefix is
not a neighbourhood decision — it is a statement about auth, stability and who may call.

## The lanes — classified by the nature of the endpoint, not by which SIP added it

| lane | prefix | auth | what belongs | rule |
|---|---|---|---|---|
| **Resource API** | `/api/v1/<resource>` | required (`AuthMiddleware`) | every authenticated, managed REST resource: projects, cycles, runs, gates, artifacts, squad profiles, cycle-request profiles, models, assignments, agent status writes, chat sessions | **the default home for anything new** |
| **Operational probes** | `/health/*` | **none** for GET/HEAD — the only no-auth lane | read-only liveness, infra probes, agent status and runtime-state *projections* | never a writable business resource; any non-GET method under `/health` requires a token like everything else (#326) |
| **Identity** | `/auth/*` | mixed | userinfo and the token surface; the rest of `/auth/*` is the console BFF | identity only |

Documentation (`/docs`, `/openapi.json`, `/redoc`) is exposed only when
`expose_docs=True` and is not a lane.

### Rules

1. **Read the whole surface before adding or moving a route.** Conform to a lane; if no
   lane covers the case, surface the gap and propose it *before* adding. "It doesn't
   collide" and "it's easy" are not justifications — they are how four conventions
   happened.
2. **No `/api/v2`.** Extend v1. The framework's declared OpenAPI `version` is the
   framework version, not an API contract version, and the API is not yet stable enough to
   version by prefix (the proposed `SIP-API-Contract-Hardening` stance: get v1 right first).
3. **`/health` is read-only and unauthenticated.** A writable resource there is a security
   regression. Heartbeat and status *ingest* are writes and live on `/api/v1/agents`
   (#326 moved them off `/health`).
4. **Split by nature, not by feature.** SIP-0089 is the worked example: `runtime-state` is a
   read-only status projection and stays under `/health`; `assignments` are a managed
   resource and live under `/api/v1`. One feature, two lanes, correctly.
5. **Error bodies** on every lane, the auth middleware's refusals included, are the standard
   `{"error": {"code", "message", "details"}}` envelope, built by `squadops.api.errors`. A
   server failure gives what failed and the request id, never the exception's text, which is
   logged with it (#1976). `test_route_lanes.py` refuses a plain-string body.
   - **The framework's own refusals get the same body** (#3703). A request its route can't read (a
     missing, misspelled or mistyped field, or a body that isn't JSON) is 422 `VALIDATION_ERROR`:
     each wrong field and its problem are in the message and in `details.fields`, and no value that
     was sent is repeated. A path the API doesn't have is 404 `ROUTE_NOT_FOUND`, which no route
     answers for a record that isn't there, and a method it doesn't take is 405
     `METHOD_NOT_ALLOWED`. `test_unreadable_request.py` holds all three.
6. **Every route declares its response, and its success status says what happened** (#1976; the
   owner's ruling of 2026-10-14):
   - **A JSON body is a model,** a list of one or a map of one: the route's return annotation, which
     FastAPI reads as its `response_model`. A body that isn't JSON (a download, a stream, plain text)
     declares its `response_class` instead.
   - **A model written over a dict a producer builds** (the health checker's readings, a memory
     record's `to_dict()`) mirrors it with `extra="allow"`, so a field the producer gains first still
     reaches the client. A test holds each model to its producer.
   - **A create answers 201,** a job started in the background 202, and **a delete 204 with no
     body.** The CLI reads a 204 as done.

   `test_route_lanes.py` refuses an undeclared body and a delete that doesn't answer 204.
7. **Every resource route asks for a scope** (#3679). The middleware asks for a token and no more, so
   a route that names none is open to every account the deploy knows, an agent's own included. Take
   the narrowest scope whose holders should have the route: an existing one's holders may be too many
   (`agents:write` is every agent's own account). A route whose answer depends on the thing it is
   about (a chat session's owner, a memory record's kind, a gate) reads it in the route, and is on
   the test's list with what it checks.

   `test_route_lanes.py` refuses a route that names no scope and isn't on that list.

   **`route-access.md` lists who may call each route** (#3719). It is generated, and the same test holds it
   to the code, so a change of access always shows on that page. Read a change there as one of access.

## Audit of the surface — 2026-09-06

Every router registered in `src/squadops/api/runtime/main.py`:

| router | prefix | lane | conforms |
|---|---|---|---|
| projects, cycles, runs, artifacts, squad-profiles, cycle-request-profiles, models | `/api/v1/…` | resource | yes |
| assignments (SIP-0089 §2.7) | `/api/v1/…` | resource | yes |
| agent status writes (`POST /status`, `PUT /status/{id}`) | `/api/v1/agents` | resource | yes (#326) |
| platform health: `/infra`, `/agents`, `/agents/status/{id}`, `/agents/{id}/runtime-state`, `/agents/{id}/activity` | `/health` | probe | yes — all GET |
| auth (`/userinfo`) | `/auth` | identity | yes |
| chat (`POST /chat/{agent_id}`, `GET /chat/sessions/{sid}/messages`, `GET /chat/{agent_id}/sessions`) and `GET /agents/messaging` — SIP-0085 | `/api/v1/chat`, `/api/v1/agents` | resource | yes — since #219 (they were unversioned `/api/chat`, `/api/agents`) |

**Decisions the audit forced:**

- **The chat routes moved to `/api/v1`** (#219): `/api/v1/chat/*` and
  `/api/v1/agents/messaging`. They are authenticated managed resources — sessions and
  messages — and the streaming transport (SSE) is a response shape, not a reason for a
  separate prefix. The blast radius was one browser consumer (browser → Caddy → console BFF →
  runtime-api), moved in lockstep; the chat surface still rides the console BFF for auth and
  SSE, and Caddy's longer `/api/v1/chat/*` matcher wins over `/api/v1/*` by its own ordering
  rule. The lane test's recorded-deviation list is empty.
- **`runtime-state` stays under `/health`** — a read-only projection, the probe lane's
  purpose; the writes it reflects are on `/api/v1/agents`.
- **An OpenAPI snapshot contract test is not added now.** The lane test pins the prefix
  taxonomy and the auth boundary, which is what drifted; a full schema snapshot pins
  response shapes, which the DTO tests already cover per resource. Revisit with
  `SIP-API-Contract-Hardening`.
- `docs/ideas/pre_1_0_hardening.md` claimed the `/api/v1/` prefix was "consistent"; corrected
  to point here.

## Paging a list (#1891)

A list route that can outgrow one response takes `limit` (a stated default and a maximum) and
`offset`, and returns its page in the list's stated order. That is newest first for a time-ordered
list, and in sequence for a list whose items form one (a cycle's runs, in run order). A filter
applies **before** the page: `?status=failed` is the newest failed cycles, never the failed ones
among the newest `limit`. A full page means there may be more, so ask again from `offset + limit`.
The response stays the bare list; no total is returned, because a derived filter would have to read
the whole history to count it.

The lists on this convention, each with default 50 and maximum 500 (`squadops.api.paging`):
- **the cycles list** (#1891, the first), newest first;
- **a cycle's runs**, in run order (#1976);
- **the artifact lists** (a project's, a cycle's, a run's), newest first by `created_at`, then by
  id, so a page is stable (#1976);
- **a project's campaigns**, newest first (#1976).

Only a route pages. A port's list method takes `limit=None` for every item, which an internal
reader needs. A default of 50 on `list_runs` once cut every internal reader at 50 without a word.
The CLI says when a page is full (`squadops.cli.paging`). A console view that needs a whole list
pages through it (`console/continuum-plugins/shared/paging.js`), and
`tests/unit/console/test_paged_lists.py` refuses a bare fetch of one.

## Adding a route — the checklist

1. Which lane? If you cannot answer from the table, stop and propose.
2. Resource API: `/api/v1/<resource>`, authenticated, a scope of its own, `{"error": {...}}` envelope.
3. Probe: GET only, no side effects, no auth, nothing a client would write.
4. Add the route; `tests/unit/api/test_route_lanes.py` will tell you if it is off-lane.
5. Regenerate `route-access.md` with the command at its top, and read the line it adds.
