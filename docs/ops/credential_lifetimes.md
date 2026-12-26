# Credentials: how long each lasts, what renews it, and what a client sees when it has lapsed

Every credential a deploy and its clients hold, in one place (#3546). `credential_rotation.md` says
how a stored value is changed. This page says which credentials end by themselves, what renews
each, who may, and the exact answer a client gets when one has lapsed.

Two kinds of credential behave differently:

- **An issued token** ends by the clock. Something renews it, or a person signs in again.
- **A stored value** (a password, a client secret, a key) has no lifetime. It lasts until the owner
  rotates it, and a holder that still has the old value is refused from then on.

`tests/unit/architecture/test_credential_documents.py` holds this page to the credential registry
(`infra/deploy_credentials.json`) and to the realm exports' lifetimes, so a credential can't be
added, or a lifetime changed, without a row here.

## 1. Issued tokens

The lifetimes are the realm's, set in the exports under `infra/auth/`. The local and lab exports
give an access token 600 seconds, and the cloud export 300 seconds. Every export ends a session
after 1800 seconds idle and after 28800 seconds whatever its activity. The realm sync never
changes a realm's lifetimes once the realm exists, so a running realm is read at its own console
when the two might differ.

| token | lasts | what renews it | who may | what its holder sees when it has lapsed |
|---|---|---|---|---|
| A person's access token (the CLI, signed in by `squadops login`) | 600 seconds | The CLI, with the refresh token in its cache: before a command when the token has under 30 seconds left, and once during a command when the API refuses the token | The CLI itself | Nothing, while the session lasts: the command goes on. The API's own answer to an expired token is `401`, code `TOKEN_EXPIRED`, "The access token has expired: take a new one and send the request again", with a `WWW-Authenticate` header naming `invalid_token` |
| A person's session (the refresh token) | 1800 seconds idle, 28800 seconds at most | Nothing: `squadops login` again | The person, with the realm password | A command started after the limit sends no token and ends `Error: authentication failed — NOT_AUTHENTICATED: Missing or invalid Authorization header`, exit code 11. A command running across the limit ends `Error: authentication failed — TOKEN_EXPIRED: The access token has expired: take a new one and send the request again`, exit code 11 |
| A token named by `--token` or `SQUADOPS_TOKEN` | 600 seconds | Nothing: the CLI never replaces a token it was handed | Whoever issued it | The API's `401 TOKEN_EXPIRED` above, as `Error: authentication failed — …`, exit code 11 |
| The console's access token | 600 seconds | The console, by `POST /auth/refresh` with its session cookie, when a request is answered `401` | The console itself | Nothing, while the session lasts. After it, the browser is sent to the sign-in page |
| A service client's token (`squadops-agent`, `squadops-worker`, `squadops-deploy-service`) | 600 seconds | The service, by a new client-credentials grant with its client secret, 30 seconds before the token ends (`squadops.auth.client_credentials`). There is no session and no refresh token, so no idle or maximum limit applies | The service itself | Nothing. A grant the identity provider refuses is a stale client secret: section 2 |
| An operator's client token (section 3) | 600 seconds | The operator's client, by a new client-credentials grant | The client itself | Nothing: section 3 |

**Any other refused token** is answered `401`, code `INVALID_TOKEN`, "Invalid token": a signature
no realm key verifies, a wrong audience or issuer, a token that isn't one. A client stops on it.
Until #3546 an expired token and an invalid one were both answered `INVALID_TOKEN`, "Invalid or
expired token".

**A token the runtime couldn't check** is answered `503`, code `AUTH_UNAVAILABLE`, "The sign-in
server's keys can't be read, so the token wasn't checked: send the request again" (#3804). The runtime
has no keys of the realm yet, or the token names a key it doesn't hold, and Keycloak can't be asked. It
says nothing about the token, so a client keeps it.

**A request with no token** is answered `401`, code `NOT_AUTHENTICATED`.

**A token whose identity lacks the route's scope** is answered `403`. A new token of the same
identity lacks it too, so no client renews on a `403`.

## 2. Stored values

None of these ends by itself. Each lasts until the owner rotates it by `credential_rotation.md`,
and each rotation is the owner's to run or approve. The last column is what a holder of the old
value gets after a rotation that missed it.

| value in `.env` | who holds it | what a holder of a stale value sees |
|---|---|---|
| `POSTGRES_PASSWORD` | Every service that opens the deployment database | Postgres refuses the connection: `password authentication failed for user "squadops"`. The service doesn't start, or fails its health check |
| `POSTGRES_TEST_PASSWORD` | The integration suite | The same refusal, for `squadops_test`; the suite errors at its first connection |
| `KEYCLOAK_DB_PASSWORD` | Keycloak | The same refusal, for `keycloak`; Keycloak doesn't start, and every sign-in and every grant fails with it |
| `LANGFUSE_DB_PASSWORD` | Langfuse | The same refusal, for `langfuse`; Langfuse doesn't start, and traces stop arriving |
| `RABBITMQ_PASSWORD` | The runtime API and every agent | RabbitMQ refuses the login (`ACCESS_REFUSED`). An agent that starts with it ends at once, and its container starts again and again. One at work goes on until its connection ends. Then it takes no task: `GET /health/agents` reads it `degraded` within two minutes, and its container turns `unhealthy` a minute or two later (#3786). Its log names the refusal every five seconds |
| `REDIS_PASSWORD` | Redis, the runtime API, every agent and the console | Redis refuses the login (`WRONGPASS`). An agent can't read a task's delivery record, so it fails a redelivered task unrun. The console keeps its sessions in memory, and its log says so. The platform's health reads Redis `offline` |
| `SQUADOPS_PREFECT_API_KEY` | Prefect, the runtime API and every agent. A person needs it to open Prefect's page | Prefect answers `401`. Runs go on, and Prefect's page and task logs stop filling. The platform's health reads Prefect `offline`, "Prefect refused this deploy's key" |
| `KEYCLOAK_ADMIN_PASSWORD` | The realm sync and the rotation's own steps | Keycloak answers the sign-in `401 invalid_grant`; the sync stops and says so |
| `SQUADOPS_AGENT_CLIENT_SECRET` | Every agent container | The identity provider answers the agent's grant `401 unauthorized_client`. Its heartbeats go on until the token it has ends. `GET /health/agents` then reads it `offline` within three minutes, and its log names each one that failed (`heartbeat_send_failed`). Its container goes on reading `healthy` |
| `SQUADOPS_RUNTIME_CLIENT_SECRET` | Nobody: no service signs in as `squadops-runtime`, whose name the deploy's tokens carry as their audience | Nothing |
| `SQUADOPS_WORKER_CLIENT_SECRET` | The remote-execution worker, on its own host (section 4) | The same refusal of the worker's grant. The worker stops: it treats any answer but success on its session call as a refusal, and doesn't try again by itself |
| `SQUADOPS_DEPLOY_SERVICE_CLIENT_SECRET` | The deploy service (SIP-0119 §3.3), in a file only its own account reads | The same refusal of the service's grant. It can neither take the box nor give it back, and a deploy's hold stays until it can |
| `SQUADOPS_ADMIN_PASSWORD` | The owner, and the scripts that sign in as `squadops-admin` (the release capture, the verification-set driver) | Keycloak answers `squadops login` `401 invalid_grant`, "Invalid user credentials" |
| `SQUADOPS_SUPERVISOR_PASSWORD` | Whoever signs in as `squadops-supervisor` | The same answer |
| `LANGFUSE_NEXTAUTH_SECRET` | Langfuse | Every Langfuse UI session ends; people sign in to the UI again |
| `LANGFUSE_SALT` | Langfuse | Every Langfuse API key stops verifying. New keys are minted (the rotation's step 9) |
| `LANGFUSE_ADMIN_PASSWORD` | Whoever signs in to the Langfuse UI | The UI refuses the sign-in |
| `SQUADOPS__LANGFUSE__PUBLIC_KEY`, `SQUADOPS__LANGFUSE__SECRET_KEY` | The runtime API and the agents, to send traces. Langfuse mints them, so the registry doesn't list them | Langfuse answers the ingestion `401`, and traces stop arriving |
| `GRAFANA_ADMIN_PASSWORD` | Whoever signs in to Grafana as its admin | Grafana refuses the sign-in |
| `SQUADOPS_SANDBOX_SERVICE_TOKEN` | The runtime API, to call the sandbox service, and the service itself | The sandbox service answers `401`, code `UNAUTHENTICATED`, "valid service bearer token required" |
| `SQUADOPS_TENSORFOLD_API_KEY` | Every model client | TensorFold answers `401`, and the client raises "TensorFold refused the API key (401): set SQUADOPS__LLM__API_KEY to the key the server was started with". The launch gate reads the engine as unread and refuses a launch |

## 3. An operator's clients

An operator who supervises Campaigns from outside the deploy does it through clients of its own in
the realm. They aren't in the realm exports: the operator's own provisioning creates them, and
their definitions and keys are the operator's to keep. One row per role, as the operator's
repository reads them (2026-12-10):

| client, by what it does | realm roles | how it authenticates | lasts | what renews it | who may replace its key | when a grant is refused |
|---|---|---|---|---|---|---|
| Creates and controls Campaigns | `campaign-supervisor` | A client-credentials grant from an assertion its private key signs. It holds no password and no client secret | The realm's 600 seconds; the client stops using a token well before that and holds it in memory only | The client, by a new grant. No refresh token and no session, so no idle or maximum limit applies | The owner, by the operator's provisioning, which refuses to replace a registered key silently | The operation fails and says to have the owner check the provisioning. No retry loop, no other credential tried, and a write is never taken to have succeeded |
| Sends gate rulings | `campaign-supervisor` (see below) | The same | The same | The same | The same | The same. A ruling answered with any `4xx`, a `401` included, is taken as final: the Campaign goes back on hold and the ruling isn't sent again by itself |
| Reads Campaign evidence | `campaign-triage` | The same | The same | The same | The same | The same |

- **A client that reviews held-out work is a fourth, and doesn't exist yet.** Its role is `outcome-reviewer`
  (SIP-0113 §10ah), alone on its token: beside a role that creates, rules, builds or serves, every reviewing route
  refuses it. The owner provisions it. `HELD_OUT_REVIEW_RUNBOOK.md` is the page its holder follows.
- **These clients act on a `401`'s status alone.** None reads the code or the message.
- **The client that sends rulings also holds `operator`** on the running deploy. No call it makes
  has needed that role since #2837, and removing it is the owner's act in the realm (#2760).
- **A realm rebuilt from the exports has none of these clients.** The operator's provisioning, run
  again with the same keys, restores them. The keys exist on the operator's own box only.

## 4. The worker's client secret on the worker's host

The remote-execution worker runs on another machine and holds one secret, its own client's.

- **Where the value comes from:** `SQUADOPS_WORKER_CLIENT_SECRET` in the deploy's `.env`. The realm
  sync sets the `squadops-worker` client's secret from it on every deploy.
- **How it reaches the worker's host:** the owner copies it, by hand, into a file on that host
  that only the worker's user can read (mode `0600`). Nothing in the deploy sends it.
- **How the worker reads it:** `SQUADOPS__WORKER__CLIENT_SECRET` in the worker's env file is a
  `secret://` reference to that file, never the value. The worker resolves it once, at start
  (`worker_main.client_secret`), and its service definition refuses a value that isn't a reference,
  so the value is in no process listing and no service file.
- **After a rotation of the value:** the copy on the worker's host is stale until the owner copies
  the new one and restarts the worker. Until then the worker's grant is refused and the worker
  stops (section 2). `STUDIO_WORKER_RUNBOOK.md` says how it is started again.

## 5. Prefect and Redis from another machine

Neither encrypts its traffic, so a credential sent to one over an open network can be read on the way (#3642).

- **Redis can't be reached from another machine.** Its port is published on the box's loopback address only, and the
  deploy's services reach it on their own network.
- **Prefect can, and only over an encrypted private network.** A browser sends `SQUADOPS_PREFECT_API_KEY` with every
  request, in plain HTTP. Whoever reads it can read every task's log lines and change a run's state. Use one of:
  - a VPN that both machines are on, at the box's address in it;
  - an SSH tunnel: `ssh -L 4200:127.0.0.1:4200 <the box>`, then `http://localhost:4200`.

This is a rule for the person opening it. Nothing in the deploy refuses a key that arrives over an open network.
