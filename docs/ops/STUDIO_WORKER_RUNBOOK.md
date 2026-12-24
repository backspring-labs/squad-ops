# The Studio worker on a Mac: starting, stopping, and a dedicated window

The `roblox-studio` worker plays scenarios in Roblox Studio on a Mac a person also uses (SIP-0117 R3.6). This
runbook says how it starts and stops, and how its owner declares a window in which the worker may bring Studio
to the front itself (R5.33, #3193). The worker's setup is `scripts/dev/worker_service.py`; its settings are the
`SQUADOPS__WORKER__*` lines of `~/.config/squadops/worker.env`.

## How it starts and stops

**It starts by hand, for a window the owner names, and is stopped afterwards** (the owner, 2026-12-24; SIP-0117 R5.65).
Nothing on the owner's Mac starts it at login or after a restart. Start it with the command of the next section.

**A worker opens Studio as it starts,** before it registers and whatever its window says. So nothing that starts it at login
is installed on that Mac without the owner's word:

- `worker_service.py install` makes the worker a per-user LaunchAgent, which launchd starts at once, at each login, and
  again whenever it exits.
- **Its file alone is enough.** `launchctl bootout gui/$(id -u)/xyz.backspring.squadops.worker` stops the service until the
  next login, and launchd then loads it again. `worker_service.py uninstall` removes it.

**A running worker stops in one of two ways, and tells the runtime which** (SIP-0117 R5.62):

- **At once:** `kill <pid>`, or `launchctl bootout` above when its service is loaded (SIGTERM; Ctrl-C when it runs
  in a terminal). A play in flight is abandoned, and its lease runs out before it is queued again. The worker's last
  heartbeat says `signal`.
- **Drained:** `kill -USR1 <pid>`. It takes no new play, finishes the one it holds, submits it, says `drained` in
  its last heartbeat and exits. Under the LaunchAgent, launchd then starts it again, so a drain there is a restart
  that loses no play.

The last heartbeat waits ten seconds at most. When the runtime doesn't answer in that time the worker stops
anyway and its log says the runtime wasn't told, so the runtime reads that stop as silence.

## Restarting it by hand, onto a commit (R5.63)

The worker starts, and moves to a deploy's commit, by hand, in a play window its owner has named. One command does
both, run from the checkout the worker runs from:

```bash
python scripts/dev/restart_studio_worker.py \
    --commit <the deploy's full commit> --env-file ~/.config/squadops/worker.env
```

**Run it with `--dry-run` first.** That reads everything below and changes nothing.

What it does, in this order:

1. **It reads, and refuses by name before anything changes** (exit 2):
   - the commit isn't a full id, or isn't on `origin/main`;
   - the checkout isn't on `main`, has a tracked change, or isn't at the commit or behind it (an untracked file is
     left alone);
   - the worker's service is loaded: launchd restarts that worker itself (see above);
   - the env file isn't a worker's settings, or the checkout has no `.venv/bin/python`;
   - more than one worker runs;
   - the commit changes what `pyproject.toml` declares to install, or a file under `requirements/`. The script
     installs nothing. Install it, then run again with `--deps-installed`.
2. **It waits until the Mac is free:** unlocked, its session on the console, and untouched for `--idle-seconds`
   (120). The worker opens Studio when it starts. A Mac that isn't free within `--wait-minutes` (60) is refused,
   and so is one whose state can't be read.
3. **It stops the running worker,** before the checkout moves under it.
   - `--stop drained`, the default: `kill -USR1`, then up to `--drain-minutes` (30) for the play it holds to be
     submitted. Only a worker this script started, from a commit that drains, is drained. Any other is refused,
     since the signal would end it at once with no word to the runtime.
   - `--stop at-once`: SIGTERM. A play in flight is abandoned.
4. **It moves the checkout to the commit,** forward only.
5. **It starts the worker** with the env file's settings and the commit as `SQUADOPS_GIT_SHA`, so the worker
   registers the commit it runs from. No variable of your shell reaches it. It logs to
   `~/Library/Logs/squadops/worker.log`.
6. **It waits up to `--start-seconds` (300) for the worker's own status file to say it registered.**

It exits 1 when it stopped part-way, and says what runs now:

- **The worker outlasted its stop.** It still runs, the checkout wasn't moved and no worker was started. A
  draining worker exits by itself once its play is submitted: run the command again then.
- **The new worker exited before it registered.** Its last log lines are printed. No worker runs.
- **The new worker runs and hasn't registered.** It is left running, and what its status file says is printed.

What it leaves to you:

- **Going back.** It never moves a checkout back. Put the checkout at the earlier commit yourself, then run the
  command with that commit: a checkout already at the commit is restarted where it stands.
- **Installing.** See step 1.
- **Keeping the Mac awake.** `worker_service.py run-window` is still its own step.
- **Ending a process by force.** It never does.

Afterwards, `squadops workers show <worker id>` on the runtime reads the commit as the worker's `revision`.

## The launcher: the worker's service, once it is installed (R5.64)

**It isn't installed, and it isn't to be on the owner's Mac for now:** it starts at login (SIP-0117 R5.65).

The launcher runs the worker as its child, prepares each revision you name, and switches to it by itself. Installing it is
yours, as below. While it is loaded the hand restart above refuses, and `worker_service.py install` refuses while it is
installed.

**Name a revision:** a full commit of main that the runtime is already on.

```bash
python scripts/dev/worker_launcher.py name <full commit>
python scripts/dev/worker_launcher.py status
```

- It is prepared in a few seconds to a few minutes, while the running worker serves on.
- The switch waits until the Mac is unlocked and untouched for the window's idle threshold (120 seconds when no window
  applies). `status` says what it waits for.
- The new worker has five minutes to be heard by the runtime, not counting time the Mac sleeps. When it isn't, the revision before it runs again, and
  `status` and `squadops workers show` name the refusal. **Name the commit again to try it again.**

| the refusal | what it says |
|---|---|
| `not_on_main` | The commit isn't on the main the launcher fetched |
| `failed_to_prepare at fetch` | Main couldn't be fetched |
| `failed_to_prepare at drain_unknown` | The commit is from before a worker could drain (`a7210b61e`) |
| `failed_to_prepare at source` or `environment` | Its files or its packages couldn't be put in place, or don't import |
| `failed_to_prepare at settings` | That revision doesn't read this Mac's settings |
| `failed_to_start at exited` | Its worker ended before it was heard |
| `failed_to_start at not_registered` | Its worker ran for five minutes and wasn't heard |

The cause is in `~/Library/Logs/squadops/worker-launcher.log`, with the worker's last lines. The worker's own log is
`worker.log` beside it.

**It looks after the rest:**
- A worker that exited is started again after 30 seconds.
- Your settings are read again each minute. When they changed, the worker finishes the play it holds and is started on
  the new ones, so a changed window needs no restart from you.
- The Mac is kept awake while the window is open and only then, so `worker_service.py run-window` isn't needed.
- Outside the window the worker claims no play. One that was already queued waits until the window opens or its requester
  stops waiting.
- When the disk is full, the worker goes on. The launcher's log says what couldn't be written, and it is written once
  there is room.

**What it takes from the Mac,** measured on 2026-12-24 without Studio or plays: about 36 MB of memory for the launcher and
63 MB for the worker, and 0.02 s of processor time in 45 s for the two. On disk, about 220 MB for the launcher, 100 MB
for each of the two revisions it keeps, and 100 MB for its copy of main.

**Install it, or change it to another commit:**

```bash
python scripts/dev/worker_launcher.py install --commit <full commit> --env-file ~/.config/squadops/worker.env --dry-run
python scripts/dev/worker_launcher.py install --commit <full commit> --env-file ~/.config/squadops/worker.env
```

- Run it as yourself. It builds the launcher first, then asks for your password to copy it into `/Library`. With
  `--dry-run` it builds and installs nothing.
- Name the worker's revision before the first install, and the install waits up to 15 minutes for that worker to be
  heard. The Mac has to be left alone meanwhile, since the worker starts only on a free Mac.
- When the new launcher's worker isn't heard, the launcher that was there is loaded again, with no password, and the
  install says so.
- `worker_launcher.py uninstall` unloads it, stops its worker and removes its agent. What it prepared stays.

**Stop the worker** with `launchctl bootout gui/$(id -u)/xyz.backspring.squadops.worker`. A worker ended with `kill` is
started again.

## Studio in front

A scenario that clicks, types or moves acts through Studio's input, which acts only on a Studio in front
(R5.18). A worker that finds another app in front refuses such a play, and the Campaign retries it (R5.28).
That is still what happens unless you declare a dedicated window. Whether dedicated or not, the worker reads the
lock and the console session before every such play, and the lock again before each input action: a locked screen
is never played on (R5.37).

## A dedicated window (R5.33)

Inside a window you declare, the worker may bring the running Studio to the front itself, once per operation,
when nobody has used the Mac for a while. Four lines in the env file declare it:

```
SQUADOPS__WORKER__ROBLOX_STUDIO_DEDICATED=true
SQUADOPS__WORKER__ROBLOX_STUDIO_WINDOW_START=2026-11-27T22:00:00-05:00
SQUADOPS__WORKER__ROBLOX_STUDIO_WINDOW_END=2026-11-28T07:00:00-05:00
SQUADOPS__WORKER__ROBLOX_STUDIO_IDLE_THRESHOLD_S=300
```

- **Write them yourself.** No lane writes them, and the code ships with none. Without all four the worker isn't
  dedicated, and nothing is defaulted.
- **The start and end carry a UTC offset** (`-05:00` above). One without an offset, one that doesn't parse, or an
  end at or before its start is refused at each check as a setting that can't be read.
- **The threshold is at least 60 seconds.** It is how long the Mac must have had no keyboard, mouse or trackpad
  input. A lower value is refused as a setting.
- **Nights only, for a period: add daily hours** (SIP-0117 R5.48). A fifth line keeps the window to those hours of
  each day between the start and the end, so one restart covers the period:

  ```
  SQUADOPS__WORKER__ROBLOX_STUDIO_WINDOW_DAILY=23:00-07:00
  ```

  The hours are read in the start's UTC offset, and hours past midnight wrap. Without the line the window is the one
  span from start to end. A value that isn't two different times written `HH:MM-HH:MM` is refused like a start
  that can't be read. **After a change of the clocks, write a new start** with the new offset, or the hours move
  by one.
- **A value the worker can't read stops every play that clicks, types or moves,** not only the bringing forward:
  a start or end without an offset or that doesn't parse, an end before its start, daily hours that don't read,
  or a threshold under 60 or not a whole number. Each such play is refused as the Mac's, with Studio in front or not, until the line is fixed
  and the worker restarted. Leaving a line out instead makes the worker not dedicated, and it plays as before.
- **Restart the worker after changing them** (the two `launchctl` lines above).

What the worker reads before every play that clicks, types or moves, whether or not Studio is already in front
(R5.37):
1. the window, against the Mac's clock;
2. that it still holds the operation's lease;
3. the idle counter, at or over the threshold;
4. the screen unlocked, and exactly one console session on the console and logged in;
5. the idle counter again;
6. that a proved Studio is running, and, if it is behind, the clock again before it brings that Studio forward
   by its process id.

Then, immediately before the first input action, the lease, the window and the idle counter again; and before
each input action after it, and as soon as a held key ends, the lock and the idle counter.

If any of them doesn't hold, or can't be read, nothing more is sent, and the play is refused as the Mac's, never
as the work's. It never starts Studio (it brings forward only the running process the proof read), never
unlocks the screen, answers no dialog and sends no input of its own. If you touch the Mac during the activation
or during the play, nothing more is played, and the front isn't moved again. Your keyboard and mouse are what
the idle counter reads: measured on this Mac, a scenario's own clicks and held keys don't move it.

Each play that clicks, types or moves records what happened, in `ran_with`: `front.input` (`permitted` or
`refused`), `front.activated` (`false` when Studio was already in front), `front.was` (`studio`, `other`,
`none` or `unread`), `front.idle_s`, and `front.refused` with one of the rule's reasons. It never records which
app was in front or what you were doing. The worker's log carries one line for each of these readings, in the same words:
`front before the play (dispatch <id>, scenario <id>): input permitted, activated true, was other, in 0.412 s`,
or `… refused locked, in …` (#3303). The dispatch and scenario tie each line to its play, and the time is that
attempt's `front_s` (#3324).

## What the runtime reads of the worker (R5.62)

`squadops workers show <worker id>` reads `GET /api/v1/workers/<worker id>` on the runtime, and says what the
worker reported of itself:

| line | what it says |
|---|---|
| `window` | Whether the worker applies your window, then the four settings as you wrote them. `applied`, or `not applied` with what is wrong with the declaration: `not_dedicated`, `window_unreadable` or `threshold_too_low`, the words a play is refused with. A window that covers a run means nothing on a worker that doesn't apply it |
| `revision` | The full commit the worker runs from, as whatever started it stated it in `SQUADOPS_GIT_SHA`, or `not stated`. The worker never reads its checkout for it, and the LaunchAgent states none |
| `health` | The health, and beside it why Studio isn't simply ready: `tool_unreachable` (Studio's tool server didn't answer), `tool_not_ready` (it answered, and no Studio is connected, several are, the place is saved to the cloud, or Studio isn't in Edit mode) or `tool_not_reset` (the worker's last reset of Studio failed, and is tried again at the next play). Outside a window the worker applies it reads `offline (outside_window)`, and Studio isn't asked (R5.64) |
| `last gap` | The last stretch in which the worker's calls got no answer: how many, from when to when, what didn't answer last (`runtime_no_answer`, `runtime_server_error`, `identity_provider_no_answer` or `identity_provider_server_error`) and when the runtime received it. The first heartbeat that gets through carries it, and the runtime's log keeps each one |
| `refused revision` | The revision the launcher last refused: its commit, why, at which step, and when. It stays until another is refused, or the worker registers again with nothing refused (R5.64) |
| `stopping` | That the worker said it was stopping, why (`drained` or `signal`) and when. It reads `offline` from that heartbeat, and a play asked of it meanwhile is refused with that reason |

A stop the worker couldn't announce (a crash, a Mac asleep, power or the network lost) still reads as silence:
`offline` 45 seconds after its last heartbeat, with nothing beside `stopping`. Every reason is from a closed list,
and none carries what Studio or the network raised. That text stays in the worker's own log on the Mac.

**The runtime is deployed before the worker moves to a newer commit.** A runtime built before R5.62 refuses
such a worker when it registers (HTTP 422), and the worker stops and says so in its log. One built before R5.64
refuses `outside_window` and a refused revision the same way. A worker built before
R5.62 still registers with a newer runtime, and reads `window -` and `revision not stated`.

## What stays a person's

The worker's design names these, so nothing waits on them unseen (SIP-0117 R5.62; the design's §2.6, with the
sixth by the owner's ruling of 2026-12-24):

- **Logging in after a reboot.** FileVault asks for the password at startup, and only a person types it.
- **A Studio update, and the re-qualification that follows it.**
- **Setting a window.** You write the window's settings.
- **Installing the worker's launcher, which loads its service.** Loading it is a host setting, and the launcher's files
  belong to root.
- **Keeping the Mac free during a window.** The idle threshold refuses a play when a person is using the Mac. It
  doesn't keep them off it.
- **Mains power, with the lid open.** Nothing in the worker reads the power source or the lid. A Mac kept awake
  for a window stays awake on battery too, until the battery ends, and a Mac that sleeps or runs down stops the
  worker with no word to the runtime.

## Before you give the Mac over

- On mains power, with the lid open.
- No automatic update that restarts it during the window.
- Studio signed in, and the place open.
- The worker's qualification current (`scripts/dev/studio_requalify.py`). Studio's tool list can change at any
  launch.

## The place a Project plays on (R5.49)

A worker holds one place and refuses a play for any other. Each Project that plays on Studio names its place in its
place states, `squadops.place_states/2`, as `place`: the same non-script baseline digest the worker's settings pin
(`SQUADOPS__WORKER__ROBLOX_STUDIO_BASELINE_DIGEST`). The owner registers it, as the states themselves are registered
(R5.46). A Project with no `/2` place states is refused when a cycle is created on it (`place_pinned`), and a play
whose Project names another place is refused on the worker as `tool_unready`, before Studio is touched.

To move the worker to another Project's place, change its place file, baseline file and both baseline pins together,
then restart it, as for a window. That Project's place states must name the new digest.
