# Rotating a deploy's credentials

A deploy's credentials are its own (#2006). `infra/deploy_credentials.json` names every one, `.env`
holds each, and the `secrets/` files are derived from `.env`. A new deploy generates them at
bootstrap. A deploy that predates #2006 **adopted the values it already ran with**, which are the
values the repository commits. `squadops doctor <profile> --check credentials` names each one still
holding a committed value. This runbook replaces them on a running deploy.

**This is the owner's to run or approve** (the 2.1.0 plan's ruling on #2006: a backup first, and
the exact commands brought to the owner). Every command below is read before it runs.

**No command here gives a password to a program as an argument.** Every account on the box can read a
running program's arguments, a container's included. Each password goes in on the program's input or in
its environment (#3770). Langfuse's image doesn't do that: its own start gives a program the address of
its database, password included. So `LANGFUSE_DB_PASSWORD` can be read whenever that container starts.

Each service learns a credential in its own way, so a new value in `.env` reaches it by a different
step. The order matters. The Keycloak admin password changes before the realm sync signs in with it.
The database roles change last, right before the services that use them restart (step 7 says why).

| credential | how the running service learns the new value |
|---|---|
| `POSTGRES_PASSWORD` | `ALTER ROLE squadops` (step 7), then every service recreated (step 8) |
| `KEYCLOAK_DB_PASSWORD`, `LANGFUSE_DB_PASSWORD` | `ensure_test_database.sh` sets each role from `.env` (step 7), and **then Keycloak and Langfuse are recreated (step 8's first line).** Until that, each goes on with the connections it already has, so nothing looks wrong. Once those end, Langfuse has no database and Keycloak fails at every write. Compose recreates Postgres too, which is given both values, so the database restarts. The runtime API and the workflow server stay up and reconnect by themselves |
| `POSTGRES_TEST_PASSWORD` | `ensure_test_database.sh` sets the role from `.env` (step 7). Only the integration tests and the doctor read it, each time they run |
| `RABBITMQ_PASSWORD` | `rabbitmqctl change_password` (step 3). Step 8 then makes its container again, which starts with an empty task queue (#3781). On an idle box nothing waits in it |
| `REDIS_PASSWORD` | Redis takes it at start, and so does everything that calls it: step 8 recreates Redis, then the console, the runtime API and the agents. Redis saves its data as it stops |
| `SQUADOPS_PREFECT_API_KEY` | Prefect reads it from its file at start: step 8 recreates Prefect, the runtime API and the agents. A browser that had the old value asks again |
| `KEYCLOAK_ADMIN_PASSWORD` | the realm sync signs in with the old one and sets the new (step 4) |
| `SQUADOPS_AGENT_CLIENT_SECRET` | the realm sync sets the `squadops-agent` client's secret from `.env` (step 5). The agents read it at start, so step 8's third line recreates them |
| `SQUADOPS_RUNTIME_CLIENT_SECRET` | the realm sync sets the `squadops-runtime` client's secret from `.env` (step 5). No service signs in with it |
| `SQUADOPS_WORKER_CLIENT_SECRET` | the realm sync sets the `squadops-worker` client's secret from `.env` (step 5). **The worker runs on another host and isn't told:** the owner copies the new value to that host and restarts the worker (`credential_lifetimes.md` §4). Until then its grant is refused and it stops |
| `SQUADOPS_DEPLOY_SERVICE_CLIENT_SECRET` | the realm sync sets the `squadops-deploy-service` client's secret from `.env` (step 5). **The deploy service isn't one of the deploy's containers and isn't told:** the owner gives its account the new value and restarts it. Until then its grant is refused: it can't take the box, so it refuses a new deploy, and it can't give back a hold it has |
| `SQUADOPS_ADMIN_PASSWORD` | the realm sync sets `squadops-admin`'s password from `.env` in every synced realm (step 5, #2079). **It is how the owner and the scripts sign in:** after rotating it, `squadops login` takes the new value |
| `SQUADOPS_SUPERVISOR_PASSWORD` | the realm sync creates `squadops-supervisor` in a realm that lacks it, with only `campaign-supervisor`, and sets its password from `.env` (step 5, #2464). It is how the supervisor signs in to draft a held-out suite, which it can never approve |
| `GRAFANA_ADMIN_PASSWORD` | `grafana cli admin reset-admin-password` (step 6) |
| `LANGFUSE_NEXTAUTH_SECRET`, `LANGFUSE_SALT` | compose recreates Langfuse with them (step 8). **A new `SALT` invalidates every Langfuse API key**: step 9 mints new ones |
| `LANGFUSE_ADMIN_PASSWORD` | the Langfuse UI user's password, changed in the UI (step 9) |
| `SQUADOPS_SANDBOX_SERVICE_TOKEN` | compose recreates the sandbox service with it (step 8) |
| `SQUADOPS_TENSORFOLD_API_KEY` | while TensorFold serves, it takes the new value within about a second of step 2, and refuses the model clients until they are recreated with it: by step 8, or by `engine_switch.py to-ollama` then `to-tensorfold` when this is the only one rotated. While Ollama serves, nothing reads it until the next switch. Only the `squadops` line is rewritten: an operator's key on the same file is kept (see "Operator keys on TensorFold") |

All commands run from the repository root.

**How long each credential lasts, what renews it and what a client sees when it has lapsed** is
`credential_lifetimes.md` (#3546). Two values in `.env` aren't in the table above because Langfuse
mints them and the rotation's step 9 replaces them: `SQUADOPS__LANGFUSE__PUBLIC_KEY` and
`SQUADOPS__LANGFUSE__SECRET_KEY`.

## 0. Preconditions

- The box is idle: no run `running`, `queued` or `paused` in `cycle_runs`, and no campaign live.
- Main is green, and the deploy carries the #2006 change (`rebuild_and_deploy.sh` ran on it).
- **All of it runs in one new shell, and `.env` is never loaded into it** (`set -a; source .env`). Compose and the
  scripts take a shell's value before `.env`'s, so a shell that has the old ones puts them back. `rotate` and `ensure`
  refuse to run in one.
- The steps use `B` and `val`, which steps 1 and 2 set. In another shell, set both again first, `B` to the folder that
  step 1 made.

## 1. Write a backup

```bash
B=~/squadops-backups/pre-credential-rotation-$(date -u +%Y%m%dT%H%M%SZ); mkdir -m 700 -p "$B"
docker exec squadops-postgres pg_dumpall -U squadops > "$B/postgres.sql"    # squadops, keycloak, langfuse, the test DB
cp -p .env "$B/env" && cp -rp secrets "$B/secrets"
docker exec squadops-rabbitmq rabbitmqctl export_definitions /tmp/rabbitmq-definitions.json \
  && docker cp squadops-rabbitmq:/tmp/rabbitmq-definitions.json "$B/"
docker cp squadops-grafana:/var/lib/grafana/grafana.db "$B/"
ls -la "$B" && head -c 300 "$B/postgres.sql"
```

Read it back before going on: the dump is non-empty and starts with a `pg_dumpall` header, and the
`env` copy, the `secrets` folder, the RabbitMQ definitions and Grafana's database are there.
Keycloak's and Langfuse's data are in the same Postgres cluster, so the dump holds them.

**`$B/env` holds the values that are running,** and step 4 and the undo read them there. So write it once, before step 2.

## 2. New values into `.env`

```bash
val() { grep "^$1=" "${2:-.env}" | tail -1 | cut -d= -f2-; }
python3 scripts/dev/ops/deploy_credentials.py rotate --only NAME NAME --dry-run    # prints names, never values
```

```bash
python3 scripts/dev/ops/deploy_credentials.py rotate --only NAME NAME &&
python3 scripts/dev/ops/deploy_credentials.py ensure                    # secrets/ from the new .env
```

**Write the credentials' names in, from the table,** and take the steps that it gives for those. As printed, neither
block changes anything.

**Without `--only`, `rotate` replaces each credential that still holds a value the repository commits.** The doctor names
them. `--keep LANGFUSE_SALT` then keeps the salt and its API keys. A deploy that has its own values holds none, so
`rotate` changes nothing and says so.

`rotate` changes `.env` only. Nothing running has the new values yet. If `REDIS_PASSWORD` is one of
them, Redis turns `unhealthy` about two minutes from here and stays so until step 8: its health
check reads the new file, and the running server still has the old password. The services hold
the old one too, so they go on working.

**`SQUADOPS_TENSORFOLD_API_KEY` is the exception, while TensorFold serves.** `ensure` rewrites the key
file in place, and TensorFold re-reads it (see "Operator keys on TensorFold"). So within about a second
the engine answers only the new key, and every model client still has the old one: each call ends in
`401`, and no cycle starts, until the clients are recreated (the table says how).

## 3. RabbitMQ

```bash
val RABBITMQ_PASSWORD | docker exec -i squadops-rabbitmq rabbitmqctl change_password squadops
```

## 4. Keycloak's admin

```bash
val KEYCLOAK_ADMIN_PASSWORD "$B/env" | python3 scripts/dev/ops/keycloak_realm_sync.py --replace-admin-password
```

It prints `master/admin: password set from .env`, and it has signed in with the new password by then. Run again, it
prints `password already .env's`.

**Not with Keycloak's own `kcadm.sh`.** With a password on its input it can stop reading when the input ends, and then
it waits forever. On 24.0.5 that was 17 of 40 sign-ins, eight at a time. Its other way is the password as an argument.

## 5. The clients' secrets

```bash
python3 scripts/dev/ops/keycloak_realm_sync.py infra/auth/squadops-realm.json infra/auth/squadops-realm-local.json
```

Each client prints `secret set from .env`, and `squadops-admin` prints `password set from .env`
(#2079). It ends 1 when Keycloak still refuses something after a minute, and that line says what. It signs in with the new
admin password from `secrets/keycloak_admin_password.txt`, which step 2's `ensure` wrote. Then sign
the CLI in with the new realm password:
`SQUADOPS_PASSWORD="$(val SQUADOPS_ADMIN_PASSWORD)" .venv/bin/squadops login -u squadops-admin`,
the password in the environment rather than an argument `ps` shows (#2291). The
verification-set driver and the release capture read it from `.env` themselves.

## 6. Grafana's admin

```bash
val GRAFANA_ADMIN_PASSWORD | docker exec -i squadops-grafana grafana cli admin reset-admin-password \
  --password-from-stdin
```

## 7. Postgres roles

**These change last, and step 8 follows at once.** From here Postgres refuses the old password at every new connection.
Keycloak goes on with the ones it has, and a request that needs one more fails. So everything that Keycloak has to save
is done before this step. Until 2026-12-24 this page had the roles first. On throwaway servers, with eight clients asking
Keycloak for tokens meanwhile, some of them then got errors in five runs of five. With the roles here, none did in five.

```bash
bash scripts/dev/ops/ensure_test_database.sh &&                         # squadops_test, keycloak, langfuse from .env
( export NEW="$(val POSTGRES_PASSWORD)"; [ "$NEW" ] &&                  # an empty one would leave the role with none
  docker exec -i -e NEW squadops-postgres psql -v ON_ERROR_STOP=1 -U squadops -d squadops ) <<'SQL'
\getenv pw NEW
ALTER ROLE squadops PASSWORD :'pw';
SQL
```

The last line it prints is `ALTER ROLE`. With an error there instead, don't go on: step 8 would give every service a
password that the database refuses.

## 8. Recreate every service that reads one

```bash
docker compose up -d --wait postgres rabbitmq squadops-keycloak langfuse grafana   # what the new .env changes
docker compose up -d --force-recreate redis prefect-server              # they read theirs at start
docker compose up -d --force-recreate runtime-api squadops-console max neo nat bob eve data han joi   # secrets are read at start, and the console asks Redis only then
docker compose --profile sandbox up -d sandbox-service                  # when the sandbox profile is in use
```

**Each line names its services.** A start that names none starts them all. On a deploy that runs on
TensorFold, that includes Ollama, which is there as the fallback and stopped (`inference_engine.md`).

## 9. Langfuse (if `LANGFUSE_SALT` was rotated, or its API keys are to be replaced)

After a new salt the old API keys no longer verify. Sign in to the Langfuse UI (`http://localhost:3001`) as
`admin@squadops.local` with the old `LANGFUSE_ADMIN_PASSWORD` from `$B/env`, and:
- change the user's password to the new `LANGFUSE_ADMIN_PASSWORD`;
- create a new API key pair in the `squadops` project, and put it in `.env` as
  `SQUADOPS__LANGFUSE__PUBLIC_KEY` and `SQUADOPS__LANGFUSE__SECRET_KEY`;
- then `docker compose up -d --force-recreate runtime-api max neo nat bob eve data han joi` again.

**To replace the API keys alone,** because somebody may have seen the secret one, leave the salt and the user's
password as they are. Sign in with the password the user has now, and take the last two of these steps. Then delete
the old pair in the project's settings. It works until it is deleted.

## 10. Verify

```bash
.venv/bin/squadops doctor local-spark --check credentials               # every credential the deploy's own
.venv/bin/squadops doctor local-spark                                   # the rest of the deploy
```

**Then the agents, three minutes after step 8.** `GET /health/agents` reads each one `online`, and each one's queue has a
consumer:

```bash
docker exec squadops-rabbitmq rabbitmqctl -q list_queues name consumers | grep _comms
```

**A container that says `healthy` doesn't show that its agent can sign in.** An agent whose own sign-in is refused goes on
saying it, and reads `offline`. One that RabbitMQ refuses reads `degraded`, and its container turns `unhealthy` a minute or
two later (#3786).

Then one smoke cycle, read to its end. The doctor doesn't see a refused Redis password or Prefect key.
`GET /health/infra` does: it reads that service `offline` and says why (#3642).

**If the worker's secret changed, the worker on the other host is stopped** until the owner copies the new value there and
restarts it (`credential_lifetimes.md` §4).

**Then delete what the rotation kept:** the folder `$B`, and each `.env.pre-rotation-…` file. The folder holds every
database of the deploy in the clear, a held-out play's evidence among them. The nightly backups run out by themselves,
and this one stays until somebody deletes it.

**A dump of Keycloak's database from before this** (`keycloak-operations.md` §3) brings back the administrator's old
password too, and with those files the last copy of that is gone. So make a new dump, and delete the older ones.

## Operator keys on TensorFold (#2286)

`secrets/tensorfold_api_key.txt` is the file TensorFold reads at `--api-key-file`. It takes one
`label: key` per line, and this deploy owns the `squadops` line alone. A second client on the box, such
as an operator's local-model client, gets a line of its own. That makes its key revocable on its own,
attributable by its label on TensorFold's side, and untouched by the deploy key's rotation.

**What SquadOps already does with the other lines:**
- **It reads only its own.** `engine_switch.api_key()` and the bootstrap's credential reader
  (`value_from_secret_file`) take the `squadops` line by its label. A file with more lines works. A
  second `squadops` line is refused, with no value printed.
- **Rotation keeps the other lines.** `rotate` and `ensure` rewrite the `squadops` line in place
  (`merge_key_file`), so `rotate --only SQUADOPS_TENSORFOLD_API_KEY` changes that line and nothing
  else (`e4a3d20d`).

**Adding, rotating or removing an operator key** is done by hand, with the file kept at mode 0600 and
no key on a command line, in a log or in a commit. This writes `LABEL`'s line and prints nothing. The
client reads its key from the file. The second word says what to do: `new` writes a new key, in place of
the one it had if it had one; `keep` writes the key it has again, in the form below; `remove` takes it out.

```bash
python3 - LABEL new <<'PY'
import re, secrets, sys

label, do, path = sys.argv[1], sys.argv[2], "secrets/tensorfold_api_key.txt"
assert re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", label) and label != "squadops", "not a label to write"
assert do in ("new", "keep", "remove"), "new, keep or remove"
with open(path, "r+b", buffering=0) as keys:  # this file, never another put in its place
    held, at, had = keys.read(), 0, []
    for old in held.splitlines(keepends=True):
        if re.match(rb"(#\t|[ \t]*)" + re.escape(label.encode()) + rb"[ \t]*:", old):
            had.append((at, old))
        at += len(old)
    assert had or do == "new", "no line with that label"
    if do != "remove":
        key = had[-1][1].partition(b":")[2].strip() if do == "keep" else secrets.token_urlsafe(32).encode()
        line = b" \t" + label.encode() + b": " + key + b"\n"
        keys.write(line if held.endswith(b"\n") else b"\n" + line)
    for at, old in had:
        keys.seek(at)
        keys.write(b"#" * len(old.rstrip()))  # the line it had becomes a comment, its key gone
PY
```

**An operator's line starts with a space and a tab** (#3541, SIP-0109 §24fv). TensorFold strips both. While a counted
Campaign has the engine to itself, the runtime switches each such line off by writing `#` over the space, and on again by
writing the space back. `keep` gives a line written before this its new form, with the same key. What to know:
- **A line without them can't be switched off,** so a Campaign that asks for the engine waits in `launch_blocked`, and the
  reason names the line by its number.
- **The supervisor's line stays on.** `SQUADOPS_ENGINE_SUPERVISOR_CLIENT` in `.env` names its label, and the runtime reads
  it when its container is created.
- **To take a key away, use `remove`,** or write over the key. A `#` put in front of a line by hand stays: the runtime
  switches on only a line that starts with `#` and a tab, which is what its own switch leaves.
- **A line left switched off** (its runtime is gone, or was moved back to a revision before this) is put back by `keep`.
- **Don't add, rotate or remove a key while a counted Campaign runs.** A new line is answered until the next sweep, up to a
  minute, and the Campaign's record then says that its exclusivity is contradicted.
- **The runtime administers the engine through this file** (SIP-0109 §24fv). Its container can read every client's key here,
  and change whom the engine answers. So whoever controls the runtime can do both. No other service is given the file. It is
  an explicit delegation for the commissioning, until the engine has a narrower control for this. After a compromise of the
  runtime's container, rotate every key in the file, and not the deploy's alone.
- **The runtime is the one program that may write it by itself.** A second one isn't safe beside it: the runtime checks a line
  and then writes it, in two steps.

**A change takes effect in about a second, with no restart,** and no other client's request is
refused meanwhile. TensorFold looks at the file at most once a second, when a request arrives
(0.6.6, its `server/authentication.py`). What that means here, each tried on 2026-12-22 with the
engine's own code, in a throwaway container:
- **Write the file in place.** The engine's container has this one file mounted. A program that
  writes a new file and renames it over this one changes nothing the engine sees until the container
  starts again. This page's own program did that, so it said until 2026-12-22 that TensorFold reads
  the file only when it starts.
- **A line it can't read closes the engine to every client,** the deploy included, until the file is
  right again. So the program refuses a label TensorFold would (letters, digits, dots, underscores
  and hyphens, up to 64).
- **Removing a key doesn't stop a reply already being served.** It runs to its end. Every later
  request with that key gets `401`, on a connection already open too.

Ask the engine whether it took the change. This prints `200` for a key it accepts and `401` for one it
doesn't, and puts no key on a command line. For a removed key, ask with the copy the client holds:

```bash
sed -n 's/^[[:space:]]*LABEL: */Authorization: Bearer /p' secrets/tensorfold_api_key.txt \
  | curl -s -o /dev/null -w '%{http_code}\n' -H @- http://127.0.0.1:8090/v1/models
```

`GET /metrics` with the deploy's key counts the engine's replies since it started, by label and status
(`tensorfold:requests_total`). A refused request is counted under `unauthenticated`.

**A request on an operator key doesn't hold a Campaign's run,** unless the Campaign asked for the engine to itself
(`policy.engine_reserved`): then that request is refused with `401` for as long as the Campaign is live, and the client
waits and asks again. For every other Campaign, the launch gate reads the engine's
requests in flight and reports them, and since the owner's ruling of 2026-11-01 (SIP-0109 §24cu) a
busy engine is still a quiet box. So while the operator's client is generating, a Campaign's next
run starts and the two share the engine. Until that ruling the run waited
(`run_start_waiting_for_box … refusal=box_not_quiet`), and this page said so until 2026-12-10. The
gate still refuses when the engine can't be read with the deploy's key, when it holds a model the
deploy record doesn't declare, or when a supervisor or an operator holds the box's lease.

A managed form of these keys, listed in `.env` and written by `rotate`, isn't built. Nothing on the
box needed more than the hand path above.

## Undo

The way back is the same steps with the old values, in another order. This keeps the new ones first: Keycloak's
administrator may have the new password by now, and then nothing else signs in to change it.

```bash
[ -e "${B:?}/env.undone" ] || cp -p .env "$B/env.undone"
cp -p "${B:?}/env" .env && python3 scripts/dev/ops/deploy_credentials.py ensure &&
docker compose up -d --wait postgres                                    # a restart that was cut short leaves it down
```

**Then, wherever the rotation stopped, take these in order:** step 7, the first line of step 8, step 3, this in place of
step 4, step 5, step 6, and all of step 8.

```bash
val KEYCLOAK_ADMIN_PASSWORD "$B/env.undone" | python3 scripts/dev/ops/keycloak_realm_sync.py --replace-admin-password
```

- **Keycloak has to reach its database before it can change anything.** So the roles and the restart come first.
- **The box is idle for this too** (section 0), unless the rotation stopped halfway: step 8 empties the task queue (#3781).
- **It puts back the whole file.** A line of `.env` that changed after the rotation goes back too. `$B/env.undone` keeps it.
- A value that was never changed is found in place, and each step can be taken again.
- **After a restart that you ended yourself, wait half a minute first.** Docker finishes what it was stopping, and until
  then the next start takes it for running.
- If the worker's new secret is on its host already, the owner puts the old one back there.
- To rotate again, begin at step 1. As a last resort, `psql` the dump into a fresh volume.
