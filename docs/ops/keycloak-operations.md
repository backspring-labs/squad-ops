# The identity provider: what a realm holds, its backup, the way back, and its keys (SIP-0062, SIP-0063)

Keycloak signs in every person, agent, worker and client of a deploy. The acts on this page are the owner's. An operator
names what failed (`credential_lifetimes.md`), and a password or a client's secret changes by `credential_rotation.md`.

**Tried on 2026-12-23, not yet run on the deploy.** Sections 3 to 6 were followed on a throwaway Keycloak 24.0.5 and
Postgres 15, started as `docker-compose.yml` starts them.

## 1. The realms

| deployment profile | realm | its file, under `infra/auth/` | an access token lasts | a session ends |
|---|---|---|---|---|
| `dev` | `squadops-dev` | `squadops-realm.json` | 5 minutes | after 30 idle minutes, or 10 hours |
| `local` | `squadops-local` | `squadops-realm-local.json` | 10 minutes | after 30 idle minutes, or 8 hours |
| `lab`, `cloud` | – | theirs can't be imported yet (#3755) | – | – |

- **Neither realm asks for a second factor or for TLS,** and nothing limits which addresses reach the admin console. A
  profile's `auth.keycloak` settings name such limits, and nothing reads them (#3755).
- **The admin console** is `http://<the box>:8180/admin/`, for Keycloak's own `admin`, with `KEYCLOAK_ADMIN_PASSWORD` from
  `.env`. No account of a realm can administer it: the realm role `admin` is SquadOps's.

## 2. What a realm holds, and what brings each part back

| what | where it comes from | what brings it back |
|---|---|---|
| SquadOps's own clients, roles and accounts | The realm's file | The first start creates the realm from it. Every deploy adds what the file has gained (`scripts/dev/ops/keycloak_realm_sync.py`) |
| Their secrets and passwords | `.env` | Every deploy sets them |
| **A client or an account made by hand, and a role given by hand.** An operator's clients are among them | Keycloak's database alone | A dump of it, or making them again |
| The signing keys, and the record of sign-ins | Keycloak's database alone | A dump. Without one, every token in use is refused and new ones are taken |

**No backup runs for this database.** The nightly one holds `squadops` alone (`database_restore.md` §2).

**An account for a person,** made in the admin console: under the realm's **Users**, then **Add user**.
- **It needs an email, a first name and a last name,** as well as the user name.
- **Its password is set with "Temporary" off.** The form has it on.
- **Without any one of these it can't sign in** from the CLI: `Account is not fully set up`.
- **Its role is given under Role mapping.** `docs/architecture/route-access.md` says what each may do.

## 3. Back it up before any change by hand

```bash
( umask 077; docker exec squadops-postgres pg_dump -U squadops -d keycloak -Fc \
  > ~/squadops-backups/keycloak-$(date -u +%Y%m%dt%H%M%Sz).dump ); echo "exit $?"
```

- **The dump is a secret.** It holds password hashes, the clients' secrets and the signing keys. `umask 077` lets the
  deploy's account alone read it, and it never goes into a checkout.
- **It stays until somebody deletes it.** The nightly prune deletes only `squadops-*.dump`.
- **It brings back the administrator's password of its day.** So after `KEYCLOAK_ADMIN_PASSWORD` is replaced, make a new
  one and delete the older.

## 4. Put it back

**Nobody can sign in while this runs, and no token is renewed,** so not while a cycle is running.

```bash
docker compose stop squadops-keycloak
```

```bash
STAMP=$(date -u +%Y%m%dt%H%M%Sz)
DUMP=~/squadops-backups/keycloak-<the chosen time>.dump
docker exec squadops-postgres psql -v ON_ERROR_STOP=1 -U squadops -d postgres \
  -c "alter database keycloak rename to keycloak_before_restore_$STAMP" \
  -c "create database keycloak owner keycloak" &&
docker exec -i squadops-postgres pg_restore -U squadops -d keycloak < "$DUMP"; echo "exit $?"
```

**When it exits 0 with nothing on stderr:**

```bash
docker compose up -d squadops-keycloak
python3 scripts/dev/ops/keycloak_realm_sync.py infra/auth/squadops-realm.json infra/auth/squadops-realm-local.json
```

- **A refused rename ends the block, and nothing has changed.** Something is still connected (`database_restore.md` §4 says
  how to find it).
- **The sync sets today's secrets and passwords,** which a dump from before a rotation doesn't hold. It signs in as `admin`.
  If that password has changed since the dump, `credential_rotation.md` §4 sets it first, given the old one.
- **It is back when** `squadops login` works, `GET /health/agents` reads every agent online, and each client made by hand
  takes a token.
- **The database that was there is renamed, never dropped.** The way back is the two renames of `database_restore.md` §8,
  with `keycloak` for `squadops`.

**In the trial** a realm held 12 clients and 3 accounts, one of each made by hand. After section 5's import had removed
those two, this brought them back. Both signed in as before, and the signing keys were the same.

## 5. Never import a file over a realm that is in use

**`kc.sh import` replaces a realm that exists:** its `--override` is true by default. In the trial it left the file's own 11
clients and 2 accounts, and the two made by hand were gone. Until its restart, the running server listed no client at all.

- **To bring a realm what its file has gained, run the sync** (section 4's last command; every deploy runs it). It adds, and
  it changes no client that exists.
- **So a changed client doesn't reach a realm that already has it.** Change it in the admin console, and in the file for
  the next deploy that starts from it.
- **An export** (`kc.sh export`) holds the clients' secrets and the password hashes. Never write one into the checkout: git
  doesn't ignore it, and this repository is public.

## 6. A new signing key

Keycloak doesn't change its keys by itself. In the admin console, under the realm's settings, **Keys**, then **Providers**:

1. **Add a provider,** `rsa-generated`, with a higher priority than the one in use (100). New tokens are signed with it at
   once, and the old key still verifies the tokens it signed.
2. **Turn the old one's Active off.**
3. **Turn its Enabled off once the longest session has ended:** 8 hours on `local`, 10 on `dev`. Whatever it signed is
   refused from then on.

Nothing is restarted. The runtime reads the keys again when a token names one that it doesn't hold.

## 7. A newer Keycloak

The version is pinned in `docker-compose.yml`. A newer one changes the database at its first start, and the older one can't
run on it afterwards. **Not tried yet:**
1. Take a dump (section 3).
2. Start the new image on a throwaway server with that dump restored, and sign in.
3. Change the tag and start it. The way back is section 4, with the old tag.

## 8. The sign-in page's look

`infra/auth/keycloak-theme/squadops/login/` holds it, mounted read-only. It extends Keycloak's own theme with one file of
styles and changes no template, and each realm's file selects it (`"loginTheme": "squadops"`). A new major version may
rename the classes it styles, so section 7's trial looks at the page too.

## 9. When something fails

| what is seen | the cause | what to do |
|---|---|---|
| Tokens that were good are refused with `401` after a restore or a change of keys | They were signed with a key that the realm no longer serves | Take new ones: `squadops login`, and a client by its own grant |
| A client's token is refused for its audience | The client lacks the mapper `runtime-api-audience`, which every client in the realm's file has | Add it to the client in the admin console |
| `Invalid redirect_uri` at a sign-in | The address isn't in the client's list | Add it in the admin console, and in the realm's file |
| `squadops login` answers `Account is not fully set up` | The account has no email or no name, or its password is still temporary | Section 2's last part |
| `squadops login` succeeds, and every command after it is refused with `INVALID_TOKEN` | It signed in under another address or realm than the deploy's own. The runtime takes a token from those alone | `squadops login -u <account> --keycloak-url http://<SQUADOPS_HOST>:8180 --realm <SQUADOPS_REALM>`, with the two values in the deploy's `.env` |
| Every request is answered `503`, `AUTH_UNAVAILABLE`, and the runtime API's log says `jwks_unavailable` | The runtime API started while Keycloak was away, so it has no keys to check a token with. It reads them itself, within 5 seconds of Keycloak's answering | Nothing, once Keycloak is up. If it isn't, the next row |
| Nothing answers on port 8180 | Keycloak is stopped or still starting. A start took 9 to 13 seconds in the trial | `docker compose ps squadops-keycloak`, then its log |
