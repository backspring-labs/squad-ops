# Engineering sessions: a throwaway SquadOps that a builder may break (#3913)

A builder opens a small virtual machine on the deploy's host, puts a commit in it, runs a complete SquadOps there, breaks
it, corrects it, and throws it away. Nobody approves that, because the machine can't reach the real SquadOps. The design is
`sips/accepted/SIP-0120-Test-Copy.md`.

**It works only on a host where the owner had it installed.** Without that, every pull request into `next` still runs a test
copy on GitHub by itself.

## 1. For a builder

Two settings, which the host's administrator gives with your key:

```bash
export SQUADOPS_TEST_SESSION_HOST=squadops-test@127.0.0.1    # or the host's name, from another computer
export SQUADOPS_TEST_SESSION_KEY=~/.ssh/<your key for it>
```

| command (`python3 scripts/dev/test_session.py …`) | what it does |
|---|---|
| `open [--hours N]` | A clean machine and the way in to it. Four hours unless you say, and twelve at most |
| `send [COMMIT]` | Puts a commit of your checkout in the machine, as the branch `sent/<its first 12 characters>`. It needn't be on GitHub |
| `status` | Who has a session, until when, what was sent, the last command and whether it ended, and what the machine says of itself |
| `reset` | Keeps the evidence and gives you a clean machine in the same session |
| `hand-over BUILDER` | Another builder goes on with this machine as it is, and you are shut out |
| `close` | Keeps the evidence, deletes the machine, and says what was kept and where |

**Everything else you do in the machine,** as its administrator. `var/test_session/ssh_config` is written by `open`:

```bash
M="ssh -F var/test_session/ssh_config machine"
python3 scripts/dev/test_session.py send HEAD
$M 'cd squad-ops && git checkout -q <commit> && systemd-run --user --unit=try -p WorkingDirectory=$PWD \
      python3 scripts/dev/test_copy.py'
$M 'journalctl --user -u try -n 20 --no-pager'         # how far it is
```

- **Start a try as above, and not in the foreground.** It goes on when your connection or your turn ends, and `status` names
  the step it is at. Start the next one under another name that begins with `try`.
- **A first try builds everything.** After a correction, `test_copy.py --again` goes on with the same copy: what changed is
  rebuilt, and the data that shows the fault stays. An upgrade is tried in the same way: an earlier commit first, then
  the new one with `--again`.
- **One service alone:** `docker compose --profile sandbox build <service>`, then `up -d --no-deps <service>`, as anywhere.
- **The integration suite** runs there as `ENGINEERING_RUNBOOK.md` §5 says. Its ports are the machine's own.
- **Write `notes.md` beside the evidence** (`var/test_copy/<commit>/`): what you expected, what you saw, what failed, and what
  you corrected.
- **The last evidence for a change comes from a clean machine:** `reset`, `send`, and one try without `--again`.
- **In the pull request, one line:** "Tried in a test copy at `<commit>`, clean, levels 1 to 3: `<what was done and seen>`."

**What it can't show:** anything about a model or a prompt (the answers are recorded), speed, the dashboards, and the host's
own services.

**When a command is refused,** its answer says why. The usual ones: somebody has a session, a Campaign that needs the host to itself
is live, a deployment holds it, or too little memory or disk is free.

## 2. What is kept

`/var/lib/squadops-test/records/<session>/` on the host, which anybody there may read and only root may write:

- **`record.json`** is the host's own word: who had the session and when, each commit that was sent, each machine, why it ended,
  the most memory and disk it used, and what was left behind, which has to be nothing.
- **`evidence/`** is the machine's word. The code under test had every right in there, so nothing in it is run or trusted. Each file
  has its checksum in the record, and a note when something in it looks like a credential. Read that note before you publish one:
  `null` there means that the search wasn't done in time, so read the file yourself.
- **`went_wrong`** in the record is empty. Anything in it is a step of the clean-up that failed, for the administrator.

Nothing deletes them. A session keeps at most 300 MB and 1,000 files, however often it was reset, and its folder may be removed once
nobody cites it. A reset may use half of what is left, so the last try always has room.

## 3. For the host's administrator

`scripts/dev/engineering_session/setup.sh` is all that changes the host. Its head lists every change, and `remove` undoes them.
It needs an explicit yes of the owner's (SIP-0120 §7, decision 4). From a checkout of the commit that is deployed:

```bash
sudo scripts/dev/engineering_session/setup.sh install --watchdog <the account that runs the memory watchdog>
sudo scripts/dev/engineering_session/setup.sh image                  # two minutes and a download
sudo scripts/dev/engineering_session/setup.sh runtime <client id> http://<the box's name>:8180/realms/<realm>
sudo scripts/dev/engineering_session/setup.sh builder <name> <their public key's file>
sudo python3 scripts/dev/prove_engineering_sessions.py --load --endings \
     --private <the deploy's checkout> --private <its backups> --neighbour <another computer>:<an open port> \
     --neighbour <the router's public address>:443
```

- **Two accounts, and neither has a right on the host.** Builders' keys sign in to `squadops-test`, which passes their words on. The
  machine is `squadops-test-vm`'s, which nobody signs in to and which runs nothing outside a session or the building of the image.
- **The router's public address** is one that the network rules can't know. Some routers show their own pages there to computers
  inside the network. If the proof reaches it, add it to `not_public` in `network.nft`.

- **The runtime client** is a service account with the realm role `engineering-host` and nothing else.
- **Sockets without a file** stay in view of code that breaks out of a machine. The proof lists them (`sockets_without_a_file`). Switch
  off what the host doesn't use, such as `multipathd` and `iscsid`.
- **QEMU is the wall around the machine, and nothing else updates it.** Run `setup.sh install` again for that, when no session is
  open. It updates no other package that is there already, unless QEMU needs it newer, and it has Ubuntu restart no service.
- **The proof has to hold before a builder gets a key,** and again after a change to the setup or to the host's network. It writes
  `records/proof-<time>.json`.
- **The limits** are in `/etc/squadops-test-copy/config.toml`. The account's own (`infra/engineering-session/the-account.conf`) have to
  be at least as big: 2 GiB more memory than the machine.
- **The machine's Ubuntu is kept current** by building the image again. Nothing else updates it.
- **To end a session from outside:** `sudo systemctl stop squadops-test-session.service`. The evidence is still taken.
- **The memory watchdog ends a session first** when the host runs short, without its evidence, and then the engine if that wasn't
  enough.
- **What one printed:** `journalctl -u squadops-test-session.service`.
