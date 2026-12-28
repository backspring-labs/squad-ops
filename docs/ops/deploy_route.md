# The deploy route: a revision put in service, verified and rolled back by a service (SIP-0119)

A small service on the deploy's host takes a revision and an action, and never a command. The design,
with its reasons, is `sips/accepted/SIP-0119-Deploy-Route.md`. How to recover is `deploy_recovery.md`,
which the service serves too. This page is how it is put on a box, and how it is asked.

**Not in service yet.** It is installed on a box by the owner's word, after the steps of section 1.

## 1. Putting it on a box

Each step is made once. Steps 2, 5 and 6 change the box or the deploy, so each is the owner's word.

1. **A clone of its own,** apart from the deploy's directory, which a deploy moves:

   ```bash
   mkdir -m 700 ~/squadops-deployer
   git clone https://github.com/backspring-labs/squad-ops ~/squadops-deployer/clone
   cd ~/squadops-deployer/clone && python3.12 -m venv .venv
   .venv/bin/pip install -r requirements/api.lock && .venv/bin/pip install --no-deps -e .
   ```

   The lock is what the runtime's own image installs. The package alone has no web server in it.

2. **One full deploy by hand** of a revision that holds the runtime's side of the route: the deploy's hold
   on the box, the realm's roles, and the service's client, whose secret the deploy writes into its own
   `.env`. The route has nothing to return to before that revision.
3. **Nobody works in the deploy's directory any more.** It sits detached at the revision in service. A
   deploy is refused (`tree_dirty`) while its files differ from that revision.
4. **Its settings:** `infra/systemd/deployer.env.example`, copied to `.env.deployer` in the clone with
   mode 0600, and changed to this box. `ISSUER_URL` is the address that the realm's tokens name and the
   runtime accepts (`http://$SQUADOPS_HOST:8180/realms/$SQUADOPS_REALM`). The realm names itself by the
   address it is asked at, so another address gives tokens that the runtime refuses.
5. **The unit:** `scripts/dev/ops/install_host_unit.sh squadops-deployer`, from the clone. It needs `sudo`.
6. **Its role in the database** is made at its first use: `squadops_recovery`, a superuser with no
   password, which the network refuses and only the database container's own socket lets in.
7. **What is in service is verified.** Ask for a deploy of a revision that the owner has authorized. It is refused
   (`in_service_unverified`), and the refusal names the record of what was found. A verifier has it read. When it
   matches, the route begins. Without an authorization the refusal is `not_authorized`, and nothing is found.

**The demonstration that accepts the route** (SIP-0119 §4) is made one act at a time with
`scripts/dev/deploy_route_demonstration.py`. It starts with `status --folder <a new folder>`, which names the next act.

**It listens on this box only,** at port 8010. From another machine, use an SSH tunnel:
`ssh -L 8010:127.0.0.1:8010 <the box>`.

**Moving the service itself to another revision** is a person's act: `git -C ~/squadops-deployer/clone
checkout <revision>`, its requirements installed again, and `sudo systemctl restart squadops-deployer`,
with no request running.

## 2. Who asks for what

| who | the realm's role | may |
|---|---|---|
| The deployer | `deployer` | Ask for a rehearsal, a deploy or a rollback |
| The verifier | `deploy-verifier` | Have a record read against its commit. Never one it asked for: not the same person, and not the same client |
| The owner | `admin` | Authorize a revision, or a restore. Fetch a release's records file |
| Whoever prepares a release | `release-preparer` | Have a release's records file scanned, and fetch it. Nothing of a deploy |
| The reviewer | `outcome-reviewer` | Fetch that file, to read it for held-out text |

## 3. Asking

The CLI reads the service's address from `SQUADOPS_DEPLOYER_URL`, or from `base_url` in the `[deployer]` table of
`~/.config/squadops/config.toml`. It is `http://localhost:8010` when neither says.

```bash
squadops deploys current                                       # in service, known good, and whether to act
squadops deploys authorize deploy <revision> --hours 8         # a preview: what the revision changes
squadops deploys authorize deploy <revision> --hours 8 --apply # the owner's word
squadops deploys request rehearse <revision>                   # apart from the deploy
squadops deploys request deploy <revision>
squadops deploys show <record>                                 # its steps, and what was read
squadops deploys verify <record>                               # by another client than the deployer's
squadops deploys request rollback <revision>                   # the revision `current` names, and no other
```

- **The revision is the full commit,** and main or `next` must hold it (SIP-0119 §6.7).
- **A request answers as it begins.** `show` says how it goes on.
- **A request sent again with its key gives the same record.** The CLI prints the key that it made.
- **The box stays the deploy's until a verification reads `matched`.** No cycle starts before that.
- **Only the newest record can be verified.** One that something came after is refused.
- **Rehearse only a revision that somebody you trust has reviewed.** Its build has a network (SIP-0119 §6.4).
- **A deploy whose migration says `-- rollback: restore`** stops everything that writes, before its backup.
- **A migration may change no table.** It can say only that a stored document changed its shape, and whether the
  revision before still reads it. A rollback over one that says `restore` needs your word too (SIP-0119 §6.6).

**A release's records file** (SIP-0119 §6.5) is scanned here for the deploy's secrets:

```bash
squadops release-files submit records.tar.gz    # each finding by file and line, or the kept file's sha256
squadops release-files show <sha256>            # what it holds, and what it was scanned for
squadops release-files fetch <sha256> --out records.tar.gz
```

- **It scans nothing while a credential may be unknown** (503). The answer names the source to put right: `.env`, a file
  under `secrets/`, the containers, or a live credential that main publishes.
- **One file at a time, and 12 an hour for each caller** (429, with when to come back).
- **Who sent what, and what came of it,** is in `release-file-submissions.jsonl`, for you to read. Many refusals from one
  caller are worth a question.

The release's own steps are `ENGINEERING_RUNBOOK.md` section 8.

## 4. What it keeps, and where

Everything is in the state directory, which only the service's account may enter.

| what | where |
|---|---|
| The journal: every request, refusal, step and verification, one line each | `journal.jsonl` |
| Each submission of a records file, two lines each: it was sent, and what came of it | `release-file-submissions.jsonl` |
| Each script's own output | `logs/<record>/` |
| The backups a rollback could need | `backups/` |
| The realm's public keys, for a start while the realm is down | `realm-keys.json` |
| The last 20 release files that held no secret | `release-files/` |

The images of the two verified revisions are kept under the tags
`squadops-kept/<compose project>/<service>:known-good-<revision>`. The service removes only tags of that form, for its
own project.
A database that a restore replaced is kept as `squadops_before_restore_<time>`. Nothing removes one by
itself: it is dropped by the owner's word, once nothing in it is wanted.
