---
title: v2.10.0
---

# v2.10.0

**Released 2026-12-08** · [tag `v2.10.0`](https://github.com/backspring-labs/squad-ops/releases/tag/v2.10.0)

### Security
- **ws and minimatch in the evaluator's lock** (GHSA-37g9-w4hg-h9qr, high; GHSA-cf2h-pxjq-68xw, high;
  GHSA-c859-jr93-m5j4, moderate): ws 7.5.13 → 7.5.14 and 8.22.0 → 8.23.1, and the `minimatch` override 11.0.1 →
  11.0.10 in `infra/evaluator/package.json`. The audit failed every pull request on 2026-12-01 when they were
  published. Fixed versions exist, so the lock moves rather than the advisories being accepted; the update used the
  image's own pinned Node. The evaluator's tag moves to `…-eslint10.12-11`, with nothing else in the image changed.
- **cross-spawn 7.0.6 → 7.1.2 in the evaluator's lock** (GHSA-ghv9-86vm-4v8m, critical, published 2026-12-01): a
  command injection when spawning batch files on Windows. It's a development dependency of eslint in
  `infra/evaluator/package-lock.json`, and the image is Linux, so nothing here was exposed. The lock is updated rather
  than the advisory accepted, because a fixed version exists. The update used the image's own pinned Node. The evaluator's tag moves to
  `…-eslint10.12-10`, with nothing else in the image changed.
- **An outside account's comment lure is hidden** (#3328): `.github/workflows/comment-moderation.yml` hides, as
  spam, an issue or pull request comment from an account with no connection to the repository when it links to a file
  host, a link shortener, or an archive or executable, and labels the issue `moderation: hidden comment`. It reads the
  comment from the event payload and opens no link. `CLAUDE.md` now says how the lanes treat an outside account's text:
  as data, with no link followed and nothing it suggests run, reported to the owner. This follows a malware lure posted
  on #3324.

### Added

- **A dedicated Studio worker's window can repeat daily** (#3466; SIP-0117 R5.48): an optional
  `SQUADOPS__WORKER__ROBLOX_STUDIO_WINDOW_DAILY`, written `HH:MM-HH:MM`, keeps the window to those hours of each day
  inside its start and end, read in the start's UTC offset; hours past midnight wrap. One restart now covers a period
  of nights. A value that can't be read is refused as `window_unreadable`, and without it the window is the span
  alone, as before.
- **A skills replay runs an answer's client specs** (#3334; SIP-0118 R5.20): `run_authoring_replay.py` never lays
  a client spec into its copy of the product, and runs each on the framework's own runner, on the built change and
  before it. A case can expect `client_specs_pass`, `client_specs_discriminate` or `no_client_spec`. Two cases files
  (`roblox-client-specs@1` and its control) name nothing of any product.
- **A client spec is an artifact of its own type, and reaches no tree** (#3334; SIP-0118 R5.19): a `qa.test`
  emission's `<Name>.client.spec.luau` is stored as `client_spec` and is never written to a workspace, a candidate,
  a tree a suite or a check runs on, or a Campaign's branch. One set
  (`cycles.models.NEVER_IN_A_TREE_ARTIFACT_TYPES`, with the proposal outlet) replaces three lists that disagreed:
  before it, a file of a new type under one of the product's directories would have been delivered. A guard runs
  each path with one and names every caller that writes a tree. A release's records leave a client spec out by
  name. Nothing emits or runs one yet.
- **The framework's runner for a product's client specs** (#3334; SIP-0118 R5.18): `run_client_specs` runs a spec
  against a product's tree from outside the product, on the stand-in for the client's runtime, and writes nothing
  into it. Each test has a place of its own, and the output is the Luau runner contract the findings reader already
  reads. A reading names the runner and the stand-in by digest. The runner and the stand-in live in the Studio
  provider's directory (`client/`), which hands them to the entry point with Script Sync's placements; the stand-in
  moves there from `tests/luau/standins`. Nothing in a cycle calls it yet: binding it at a cycle's seams, where a
  spec is kept and the QA skill's text remain.
  Corrected the same day on the MacBook lane's read: a run of no specs, two specs of one name and a runner outside
  its named files are refused; relative paths are read from the caller's directory; and a run that ends without its
  summary raises instead of coming back as a run.
- **A seeded gameplay defect for the certification** (#3452; SIP-0109 §24ep): the `luau_rule_number_off_by_one` fault
  raises by one the first rule's number a played product's change adds, in its first development emission, and the
  `campaign-increment-source-wrong-rule` request profile declares it with in-run correction on. It passes over what is
  only shown, and leaves an emission with no rule's number unchanged. A diagnostic: it runs as a Campaign of its own.
- **The instrument for #3272's played proof** (SIP-0109 §24en): the diagnostic's thrown client error carries its
  run's own mark, and `scripts/dev/repair_prompt_proof.py` reads whether a repair run's developer prompt holds that
  mark, the error's file and its line, from the stored plays and prompts.
- **A changed Luau script is compiled, and its requires read, before any play** (#3339; SIP-0118 R5.13; the 2.10
  plan's item 11): `luau_compiles` is injected on every `.luau` file a task emits and names the stage that failed:
  syntax, static analysis (a require names a module the tree doesn't hold) or module loading (a module it requires,
  or the script itself when another requires it, doesn't compile or returns nothing). Lune compiles and nothing is
  run. The dev and qa agent images install the pinned Lune from a per-role `pinned-tools.txt`. A require the reader
  can't follow is left unread and never fails.
- **The `dev-mac` profile declares Lune** (#3334; SIP-0118 R5.11): the bootstrap installs the pinned release with
  `scripts/dev/install_lune.py`, and `squadops doctor dev-mac` checks it, so the harness's Luau tests run on a Mac
  instead of skipping. A test holds every profile that runs the installer to declaring Lune, and the reverse.
- **A client script runs headless under Lune** (#3334; SIP-0118 R5.16; the 2.10 plan's item 5, its third part): a
  stand-in for the client's runtime (signals, a stepped task scheduler, frames, input, tweens, remotes) over Lune's
  own instance tree, with an invented game's HUD script driven through it in CI. A squad's QA can't use it on a
  product yet: how it reaches a product's own loader is the owner's ruling.
- **The harness's other five programs run under Lune** (#3334; SIP-0118 R5.14; the 2.10 plan's item 5, its second
  part): `identity`, `script_marks`, `sync`, `baseline` and `map` are run by the regression suite, entered at the
  `place` functions the worker calls them through, so each program's answer is read by its own reader. The stand-in
  datamodel can be written to and keeps a place, and its `_G`, between calls.
- **The harness's observe program is run under Lune by the regression suite** (SIP-0118 R5.11; #3334, the 2.10
  plan's item 5, its first part). The text the worker sends to Studio is run unchanged against a stand-in
  datamodel (`tests/luau/`), in 20 cases over the observer's whole answer vocabulary. One case puts #3298's defect
  back, a player's character walked as a child, and shows the read goes absent. Lune is one release pinned by
  sha256 in `scripts/dev/install_lune.py`; CI installs it and fails without it, and the `local-spark` profile
  declares it.
- **A lesson's replay check runs over the API** (SIP-0110 §5aw; #3205's fourth slice, the 2.10 plan's item 9):
  `POST /api/v1/projects/{project_id}/replays` starts one from envelope ids, lesson revision ids, a held rubric and
  the generations, and `GET …/replays` and `GET …/replays/{replay_id}` read them. A new scope, `memory:replay`,
  guards all three; the admin and campaign-supervisor roles hold it. It drafts no lesson and approves none:
  promoting a lesson stays `memory:approve`, the owner's alone.
- **The runtime can run a lesson's replay itself** (SIP-0110 §5av; #3205's third slice, the 2.10 plan's item 9). A
  request names its cases by envelope id, its lessons by revision id, a held rubric and its generations; the lesson
  texts and their evidence are read from the store. The runtime plans it by evidence time, records it, and sends
  each scheduled authoring as a `memory.replay_authoring` task to the agent of the case's role, which runs it on its
  own handlers. It settles `completed`, `interrupted` (an agent stopped answering, or the runtime stopped or
  restarted) or `failed`. The rubrics are now package data. No route starts a replay yet.
- **A store for replays an API client asks for** (SIP-0110 §5au; #3205's second slice, the 2.10 plan's item 9):
  `memory_replays` (migration `1795`) and five methods on the memory store's port. A replay keeps its frozen
  manifest, who asked, its records and how it ended: `completed`, `interrupted` (the runtime restarted or the agent
  was recreated: never the model's answer) or `failed`. It settles once, so a late answer can't overwrite an
  interruption. Nothing writes one yet: the dispatched run and the routes follow.
- **Engine-arm readings count thinking runaways, and a tuning round is read by seam** (2.10 Phase 0, #3310):
  `engine_arms.py compare` reports each arm's truncations and its runaways (a reply cut at its cap with every token
  spent on thinking, SIP-0111 §4), which the Flash Next selection guide compares. `engine_arms.py tuning` reports
  each seam's pairs, net validity loss, truncations and runaways, for the model comparison's plan-writing screen.
- **Three tuning recipes for TensorFold 1.3.7 on the 27B** (2.10 Phase 0, Arm B's tuning stage): each changes one
  setting of `candidates/qwen27b-nvfp4-tf137-parallel2.yaml`. `…-mtp3-…` drafts with the checkpoint's own MTP head,
  `…-cache0-…` turns the prompt cache off, and `…-think4096-…` sets a thinking budget, as a side reading only. None
  is frozen, and no counted run serves one.
- **Three tuning recipes for Flash Next on TensorFold 1.3.7** (2.10 Phase 0, Arm C's tuning stage): each changes one
  setting of `candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`. `…-mtp3-…` sets the MTP head's draft depth to 3,
  `…-cache0-…` turns the prompt cache off, and `…-think4096-…` sets a thinking budget, as a side reading only. None
  is frozen, and no counted run serves one.
- **A tuning reading and a drift reading for engine arms** (2.10 Phase 0, #3310): `engine_arms.py tuning` reads a
  tuning round across two arms, paired over the envelopes both ran: the median wall-clock and first-token ratios,
  truncations, failures, and validity when every pair was scored. An envelope only one arm ran is named.
  `engine_arms.py drift` reads one arm's panel, start against end, from its two folders. The qualification read its
  drift by hand.
- **The engine comparison's readings** (2.10 Phase 0, #3310, #3392): `engine_replay.py plan --excluding` plans the
  held-out envelopes an earlier plan didn't run and names any it reuses. Each TensorFold row keeps the engine's own
  drafting account, and `engine_arms.py compare` reads each arm's accepted share, tokens and milliseconds per round,
  and two engines' aggregate rates. The account is read in both engine lines' shapes: 0.6.6 sends one `tensorfold`
  object, and 1.x sends its counts as `speculative` and its times as `seconds` and `prefill_seconds`. As first
  merged, the reader knew 0.6.6's names only, so a 1.x arm would have read as no drafting at all.
- **Flash Next's candidate recipe** (2.10 Phase 0, Arm C; SIP-0111 §9u):
  `infra/tensorfold/recipes/candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`, the MLX 4-bit checkpoint with its MTP
  head on TensorFold 1.3.7, served id `flash-next-tf-mlx4`. It's upstream's measured native-CUDA path on a GB10, at
  75.8 GiB. It's a candidate, screened by a measure-only switch.
- **A measure-only engine switch** (2.10 Phase 0, SIP-0111 §5.6): `engine_switch.py to-tensorfold RECIPE --measure-only`
  holds the box, stops the old engine, then starts and verifies the candidate: its served id, window, command line
  and a healthy generation. The clients aren't moved, so it skips step 7's generation through an agent's adapter.
  The adapter refuses an unfrozen candidate's served id, so step 7 would fail Flash Next's screening for being
  unfrozen, not for how it serves. The record says `clients_held`. A failure restores the recipe that served, clients
  and all, and the switch back moves the clients as usual.
- **A native TensorFold image can be installed beside the qualified one** (2.10 Phase 0, #3310): a recipe naming
  `native: {version, source}` is built from upstream's own Dockerfile at its pinned commit. That build installs the
  signed 1.x release archive and stops on any checksum or signature mismatch. The recipe's `fetch_image` fetches the
  checkpoint, since the native image has no Python. The first such recipe,
  `candidates/qwen27b-nvfp4-tf137-parallel2.yaml`, mirrors production's except for the engine and one flag,
  `--no-update-check` (SIP-0111 §9t).
- **A held-out plan can run a seeded share of its split** (2.10 Phase 0): `engine_replay.py plan --keep 0.5 --seam-floor 20
  --panel-per-cell 1` keeps a seeded share of each stratum, tops each seam back up to its floor, and sizes the drift
  panel. All of it is recorded in the plan, whose sha256 is posted before the first call. It's the owner's seeded-half
  ruling for the parallel-2 qualification.
- **An experiment's arms and a verification set name the engine they ran on** (#3340, part 2; SIP-0113 §10af):
  - **The replay arm:** `engine_replay.py run` records the TensorFold container's identity in each arm's manifest, and
    refuses when the engine isn't serving the recipe its `--recipe` names.
  - **The reader:** `engine_arms.py` names both arms' identities, refuses a streams reading across two engines, and
    reads validity paired: the net loss is at most `max(1, ⌊margin · n⌋)`, overall and in each seam.
  - **The split:** `select` gains `--captured-after` and `--seam-floor`.
  - **The driver:** the verification-set driver records the running recipe, and a counting roll's preflight refuses
    an engine its set's `frozen_engine` doesn't name.
- **The proposal seam reads a map of the place** (#3332, part 1; SIP-0117 R5.39; the 2.10 plan's item 3): a Campaign
  proposal given a place's map is shown it: each declared state, each instance with whether it's shown and
  actionable there, and each value with its type. Its scenarios are checked against it before a person reads
  them. A path no state holds in the observation's context, a click on a control no state lets a player act on,
  and a comparison of another type than the value's are each returned to the proposer by name. A proposal names
  what its footprint adds in a new `adds` field. A map read on another tree fails the task. The read that writes
  the map (part 2) and a Campaign obtaining one per baseline (part 3) follow.
- **The Studio worker reads a state of the place's map** (#3332, part 2; SIP-0117 R5.39): `read_place_state` plays
  a declared state's route as its scenario's setup, then reads the session in the server and the client. It records
  each instance, whether it's shown and actionable, and each value's type. `scripts/dev/studio_read_place_map.py`
  reads a place's states by hand into a map named by its committed tree. Read live on Tower Ascension's baseline,
  the map holds about 13,000 instances in each of three states. Against it, #3298's hand play's failed click is
  refused before any play.
- **A proposal on a mapped place is given its map** (#3332, part 3; SIP-0117 R5.39, SIP-0118 R5.9): a new game
  contract, `game.place_map`, which `roblox-studio-qa` version 2 offers and the Roblox development profile needs.
  At provisioning, the product's declared states (`.squadops/place_states.json`) are read through the runtime's own
  port. A stored map is reused only on the same tree, states and worker tools. A state not reached fails the run as
  infrastructure, and a product that declares no states fails it before the proposal is generated. The proposer is
  shown a selection of a whole place's map, within 30,000 characters, and told what it leaves out. The check still
  reads the whole map.

- **The proposal seam refuses the shapes 2.9's rulings returned by hand** (#3338; SIP-0109 §24ej; the 2.10 plan's
  item 10). Each is returned to the proposer by name, before a person reads the proposal:
  - a feature with an empty `prd_delta`;
  - on an element the footprint adds, a `not_equals`, a setup action that needs it, or a precondition on it;
  - a named reading that repeats its own wait after a held key.
- **Held-out replay at N concurrent streams, and a reading of one engine arm against another** (#3352, 2.10 Phase 0):
  - **`engine_replay.py run --streams N`** sends the plan's calls N at a time, each stream taking the next in order. Each
    row records its stream and its span on the arm's clock.
  - **`scripts/dev/engine_arms.py compare`** reads a candidate TensorFold recipe against a reference: speed and validity,
    under `engine_gates`' rules (every planned call, cache hits left out of the speed median, intervals by envelope).
  - **`engine_arms.py streams`** reads an N-stream arm against the same calls at one stream: aggregate throughput over the
    arm's span, each call's latency ratio, time to first token, and each stream's token share.
  - Every bar is an argument with no default, because the pre-registration sets it. `engine_gates.py` is unchanged, as
    2.3's reader.

- **A scenario can compare a reading with an earlier one** (#3331; SIP-0117 R5.41; the 2.10 plan's item 2):
  - `take_reading` keeps a named reading;
  - an assertion compares with it as `changed`, `unchanged`, or `changed_by` within a band, per second of the
    measured elapsed time if asked;
  - text is numbered only as `as` declares;
  - the record names both readings, and the elapsed time with its error bound;
  - two play sessions are never compared.

  A stuck value fails, where a single read at a fixed time passed it.
- **A scenario can walk the character to a named instance** (#3330; SIP-0117 R5.40; the 2.10 plan's item 1):
  - `move_to_instance` arrives within a stated tolerance in three dimensions, recording the target, where the
    character ended and the distance. A walk that stops short is told apart from a deadline;
  - `move_until` arrives when a declared reading holds, for a target behind a transition such as a teleport, and
    records where the character stood when it held;
  - either fails the setup naming its target. The reader stays `roblox-studio/1`, and each play names the
    vocabulary's content digest.

- **A proposal marks its main outcome, declares what it can't check, and the ruling accepts each gap**
  (#3335, #3336; SIP-0109 §24ek, SIP-0117 R5.42; the 2.10 plan's items 6 and 7):
  - a feature marks one requirement as its main outcome, which on a goal set names the request's own backlog item;
  - effects the checks can't prove are declared as `gaps`, never checked weakly, and a gap on the main outcome is
    refused;
  - an approval accepts each gap by id (`--accept-gap`), and the ruler reads the main outcome first;
  - a criterion that needs more than one player is refused, since no check plays a second client yet.

- **A play keeps a screenshot after each step, tied to its play** (#3333; SIP-0117 R5.43; the 2.10 plan's item 4):
  - Studio's own view is captured, with the player's GUI, and re-encoded to fit the evidence limit;
  - an index names each screenshot's source revision, place baseline, scenario, play session and digest, and a
    screenshot that isn't its play's is refused;
  - a failed capture never fails the play;
  - screenshots are private evidence, withheld from Release records.

- **A Campaign's first-pass figure leaves out every proposal a lesson would contaminate, and names it** (#3297;
  SIP-0110 §5as; the 2.10 plan's item 12):
  - a lesson counts as contaminating when it was drafted from the proposal's item, replay-checked on it, drafted from
    or checked on cases no record vouches for, or never evaluated on another item;
  - `scripts/dev/campaign_first_pass.py <campaign>` prints the figure, its `n`, the all-in count (never the claim)
    and each exclusion;
  - an approval's replay check names the runs its cases came from.

- **The increment's ruler reads each footprint path against the product** (#3181; SIP-0109 §24el): a literal path
  reads held or new, and a glob reads the count of files it matches. A new file isn't refused. A new path names the
  held files that share its file name (#3382).

### Changed
- **The Roblox squad's proposal author has an output budget of 24,576 tokens** (#3494; the owner's decision of 2026-12-07). Every role on `game-dev-roblox` had 12,288, and on this model reasoning counts against it. In the 2.10 certification's counted Campaign, 18 of the author's 24 calls on one backlog item spent the whole budget reasoning and wrote nothing; replayed at 24,576, both calls finished. The other roles keep 12,288, and the prompt keeps 40,960 tokens of the window.
- **A call that spends its whole output budget reasoning is asked again with twice the budget** (#3494). The re-ask repeated the same call with a note to reason less; in the 2.10 certification's counted Campaign that second call wrote something 2 times in 10, and replayed at twice the budget both calls finished. The larger budget is bounded by what the model's window leaves after the prompt, and is given only where the provider reports how a generation ended; elsewhere the re-ask is as it was. The re-ask's fact names the budget it has. Every role gets it, so two squads on one model are still asked under one rule.
- **An approval that cites a stored replay is checked against it** (SIP-0110 §5ax; #3205's last slice, the 2.10
  plan's item 9): a replay check whose reference is `replay:<id>` is refused unless that replay is the project's,
  completed, ran the revision being approved and authored at least once with the lesson handed in. An interrupted
  or failed replay can't stand as the check. Any other reference is free text, as before.
- **The authoring replay's agent-side code is the framework's** (SIP-0110 §5at; #3205's first slice, the 2.10 plan's
  item 9): `squadops.capabilities.handlers.authoring_replay` and `authoring_reconstruct`, in every agent image, where
  it was two scripts copied into the container. The scripts stay as the host tools' entry points and import the
  framework's functions, so they need an image built from this commit or later. No behaviour changes.
- **2.10's Phase 0 ended at the owner's decision: production keeps the 27B on TensorFold 0.6.6** (SIP-0111 §9z,
  ruled 2026-12-03: "let's stick with 27b on 0.6.6; we can revisit later"). Neither candidate was eligible on its
  frozen recipe (§9w, §9y). The upgrade to TensorFold 1.x is unplaced on SIP-0111's ledger, and the 2.10 plan, the
  portfolio and the ROADMAP say so. Nothing is switched: production served throughout. 4 and 8 streams and the Group
  Run comparison didn't run.
- **The model comparison's counted run is recorded: Flash Next on TensorFold 1.3.7 isn't eligible on its frozen
  recipe** (2.10 Phase 0, Arm C; SIP-0111 §9y). On 144 held-out envelopes against the 27B on 0.6.6: 13 answers cut
  at the cap against 1 (11 of them with every token spent on thinking), 110 first answers passed against 118, a
  first token 1.36 times slower, and a median wall-clock ratio of 1.003. The selection guide prefers the 27B.
  Production is unchanged, and the choice among the three paths is the owner's. The record is
  `docs/plans/verification-sets/2-10-phase-0-flash-next-comparison-record.md`.
- **Flash Next's recipe is frozen for the model comparison's counted run** (2.10 Phase 0, Arm C; SIP-0111 §9x):
  `candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`, with no flag changed. Its plan-writing screening passed (16
  of 17 against the 27B's 15 on 0.6.6). On all 35 tuning envelopes it passed the same 28, at a median wall-clock
  ratio of 0.919 and a first token 1.37 times slower. The draft-depth variant's recipe is removed: 1.3.7 refuses
  `--mtp-drafts` for this checkpoint family. It isn't production's recipe, and the adapter doesn't serve its id. The
  record is `docs/plans/verification-sets/2-10-phase-0-flash-next-comparison-tuning-record.md`.
- **The engine comparison's counted run is recorded: the 27B on TensorFold 1.3.7 isn't eligible on its frozen
  recipe** (2.10 Phase 0, Arm B; SIP-0111 §9w). On 144 held-out envelopes against 0.6.6, its first token is 1.84
  times slower, which fails that bar; it's 1.037 times at one stream and 0.953 of the throughput at two, both
  tradeoffs; and three more bars failed as registered, each on a handful of answers. Its sharing, memory and
  drift panels passed. Production is unchanged, and Flash Next is read by its own run. The record is
  `docs/plans/verification-sets/2-10-phase-0-tf137-comparison-record.md`.
- **TensorFold 1.3.7's recipe for the 27B is frozen for the engine comparison's counted run** (2.10 Phase 0, Arm B;
  SIP-0111 §9v): `candidates/qwen27b-nvfp4-tf137-parallel2.yaml`, with no flag changed. On 15 tuning envelopes it
  took the same total time as 0.6.6 (a median ratio of 1.050) and lost no validity; a prompt-cache variant read the
  same and an MTP-drafter variant was 1.7 times slower. It isn't production's recipe. The tuning record is
  `docs/plans/verification-sets/2-10-phase-0-tf137-comparison-tuning-record.md`.
- **Production's parallel-2 recipe is qualified, frozen and pinned** (2.10 Phase 0, #3353): it passed every bar of
  the approved pre-registration at one stream and at two. At one stream it was 1.007× the single-stream recipe's
  median time with no task lost. At two streams it gave 1.63× the aggregate throughput, at 1.21× each call's median
  time, with no task lost, an even split between streams and at least 76.6 GiB free. The record is
  `docs/plans/verification-sets/2-10-phase-0-parallel2-qualification-record.md`, including one deviation in the
  drift panel and how it was read. `candidates/qwen27b-nvfp4-parallel2.yaml` is frozen in place, and the Spark's
  bootstrap now pins it, so a re-bootstrap no longer moves production back to one stream. The single-stream recipe
  stays frozen as the control (SIP-0111 §9s).

- **The skill replay's judge reads what the gameplay replays needed** (#3337; SIP-0118 R5.10; the 2.10 plan's item 8):
  - a check that compares two readings is judged on before-and-after pairs, and one compared against single readings
    reads not judged, with why;
  - an authoring about something other than its case reads `off_case`;
  - the cases `roblox-skills@6` and `@7` add two invented gameplay cases;
  - three replays found the strategy skill's proposed gameplay text gave no measurable gain, so the skill is
    unchanged.

### Fixed
- **The failure analysis is shown a failed play's outcome and script errors, and not its provenance**
  (SIP-0117 R5.52, #3515). It was shown the head of the play's stored reading: the tool's versions and digests
  were inside its 1500-character window, and the play's status and the errors its scripts raised were past the
  cut. In the 2.10 certification's second rehearsal the analysis took a provenance field for the cause of a
  failure and the run ended as a plan defect. The stored record is unchanged.
- **A play re-run inside a run carries the place its first dispatch pinned** (SIP-0117 R5.51, #3511). After a
  repair, a failed play is re-run on the repaired tree. That re-run's request pinned no place, so a worker that
  holds a place refused it before the editor was touched, and no in-run repair of a play could be shown to work.
  The 2.10 certification's second rehearsal found it. The re-run now carries the place with the rest of what the
  operation is.
- **A Studio walk that stops short of its target is asked again from where it stands** (SIP-0117 R5.50, #3508).
  `move_to_instance` asked the engine's navigation once, and failed the play's setup at the first stall. One target
  was reached in four walks of six from the same setup. A stopped walk is now asked again up to twice inside its own
  deadline, and the play log lists each ask. A walk that stalls on every ask fails as before, saying so.
- **A Campaign paused on skill stops says which skill stopped its proposals, and on what line** (SIP-0109 §24ew,
  #3496). §24ev pauses a Campaign at the second proposal in a row that a skill stopped, and the pause named only
  the limit. The line saying what was refused was on each run's loop summary.
  - A cycle that ends `skill_stopped` records `<skillset>/<skill>: <the line>` as its ending's detail, read from the
    run's terminal decision at the completion boundary.
  - The decision row carries it as `ending_detail`, and the pause's question quotes it and says the backlog's next
    item is the one the stopped proposals were written for.
  - Still open in #3496: the backlog's view says nothing of the stop, and the pause doesn't abandon the item.
- **A scope or footprint entry with `**/` covers the folder's own files** (SIP-0109 §24ex, #3493). `**/` now
  stands for zero or more directories, as in gitignore and a shell's globstar: `tests/**/*.spec.luau` covers
  `tests/a.spec.luau` as well as `tests/unit/a.spec.luau`. The match was `fnmatch`, which needs at least one
  directory there, so a scope written to cover every test file under a folder refused the ones directly in it.
  A product's reserved paths and an acceptance check's glob already read it this way; the three now agree. No
  entry is narrowed.
- **The Roblox dev skills teach general practice, and the scenario skill stops where no play can prove a change**
  (SIP-0116 §17ae; #3480, #3496). The gameplay skill, the shared Luau conventions and the QA loader skill no longer
  carry one product's folder layout, file suffix or module paths: a project's mapping is read from its project file
  or its instructions.
  The scenario skill says which instances hold text. Where everything a change does holds only in a state no
  scripted action reaches, it stops with `no scenario:` and its reason; it used to lead to a headless criterion
  alone, which no rail accepts on a main outcome. Replayed as `roblox-skills-v8-general-8fac` on cases version 8:
  every case met in the last replay is still met.
- **A deploy says when a registered squad profile isn't the config file's** (#3504). A registry seeds each
  profile from `config/squad-profiles.yaml` once and never reads it again, so a merged change to a profile's agents
  didn't reach a box that had seeded it: on 2026-12-08 a deploy left the Roblox squad's proposal author on its old
  output budget with every loaded check passing. `verify_loaded.py` now compares each declared profile's agents
  with the registry's and names the differences by agent and field. The change itself is still applied by a
  person, through the API.
- **A Campaign pauses when a skill stops its cycles twice in a row** (SIP-0109 §24ev; #3496). A cycle a skill stopped
  goes to a new proposal shown the skill's line, counted toward no limit. A stopped proposal names no backlog item,
  so on a goal set the same item was asked for again, and an item the skill's rule refuses would have been proposed
  until the cycles ran out. The first stop still gets its proposal. The next stop in a row, past the retries a
  failed proposal gets, holds the launch, paused by `skill_stops_in_row`, for the owner's word.
- **A Studio worker registers the place it holds** (#3481, SIP-0117 R5.49 part 2). Cycle creation, dispatch and the
  queue count only a worker holding the Project's place, so a Project whose place no worker holds waits for one,
  before any proposal is spent. The worker's own check stays the authority, and `squadops workers show` names the
  place.
- **A Studio worker refuses a play for a place it doesn't hold** (#3475, SIP-0117 R5.49). A Project's place states
  (`squadops.place_states/2`) name the place it plays on; every play's request carries it from the configuration
  revision the cycle pins; the worker refuses a request that pins another place, or none, before Studio is touched;
  and a Project that pins none is refused at cycle creation. Before this, a second Roblox Project's play could run on
  the first one's place and report a result.
- **A `qa.test` prompt and its repair show the file the task names, whatever its size** (#3486). A suite's prompt showed a file its task named only up to 16,000 characters, the cap set for a file a suite imports; past that it gave the file's name and size. A plan named one config file of 26,529 characters for a spec that asserts nineteen of its values, so the values were invented on the first writing and on each of three repairs, and the 2.10 shakeout of 2026-12-06 ended with nothing delivered. The files a task names are now shown whole while together they fit half of what a prompt shows of a product (48,000 characters), smallest first; one that doesn't fit is named with its size. A file reached only by an import keeps the 16,000 cap. A qa repair is shown the same files by the same rule: it carries the plan's sources for the failed task, which it didn't before, and reads the task's words.
- **A revised proposal is shown its change request as it was authored** (SIP-0109 §24eu, #3493). A revision was shown the stored request, which carries the fields the framework derives and, on a product, each criterion's own test file at the end of the footprint. An author that kept those lines was refused for them, twice in one run of the 2.10 certification's counted Campaign, and the run failed. A revision is now shown the request without them, and a footprint that names a criterion test file the framework places is accepted as the request without it. The scope refusal now says to leave a criterion's own test file out.
- **A fresh proposal is shown what a returned proposal observed** (#3483). After a proposal's revisions are spent, the next proposal was shown each unapproved proposal's ruling and its criteria's statements, and nothing of where a criterion looked. Each criterion is now shown with its surface, and a scenario criterion with what its named check read. Found on the 2.10 shakeout of 2026-12-06: a returned version's scenario read the right instance, and the fresh proposal after it read the wrong one again.
- **Two Roblox skills no longer carry a private product's own names** (#3470; SIP-0116 §17ad). The QA skill's
  worked example was the opening of one of the product's spec files, and the shared Luau conventions skill used its
  module names and one of its log lines. Both are rewritten on an invented mechanic. Versions 1 and 2 of the skills
  replay's cases file, which each named one of its source files, are held outside the repository with version 3.
  Given `--product-checkout`, a skills replay now also reads every file of the repository's skills, counts a
  product's module names as its facts, and stops before anything runs when a skill carries one.
- **A scenario's declaration is no longer written into the product's tree** (SIP-0109 §24es, #3468): delivery
  wrote each scenario criterion's declaration into the candidate, so an accepted increment's commit, and the review
  request pushed from it, would have stored a SquadOps file with the product. Acceptance now reads the declaration
  from the approved change request, and a squad's write under the scenario directory is left out and named. The
  live reading on a Campaign's branch is owed at the certification's first rehearsal.
- **CI installs Lune for a prose-only pull request too** (SIP-0118 R5.20's follow-up): the prose lane selects whole
  test files by what they name, and #3460 put tests that run Luau in one it selects. The install ran only for a
  diff that holds code, so every prose-only pull request after #3460 failed at those tests' setup. A guard now
  holds the install to both lanes.
- **A failed task's evidence no longer shows a model an artifact that reaches no tree** (#3334; SIP-0118 R5.19):
  the list of a failed task's artifacts, which the failure analyzer's prompt reads and a repair's prompt names,
  leaves out a client spec and the proposal outlet's block. Neither is a file of the suite, and neither was judged.
- **A `qa.test` that emits only a client spec no longer passes as having a suite** (#3334; SIP-0118 R5.19): the
  task's presence check, and its check of the files a plan names, read the suite's files only. A client spec's name
  holds "test", so one alone counted as the suite's test file. Found by the MacBook lane's read of #3458.
- **The repair-prompt proof's reader finds a run by the id its tasks carry** (#3272; SIP-0109 §24eq): it worked out
  the run's mark and selected the failed run's plays from the whole run id, where a task's id holds its first
  twelve characters. On the proof's second launch it counted no play and exited 1 on records that held the error
  in every play. The proof's pre-registration records the correction as amendment 7c.
- **A place's states are kept with the Project, and a Project that declares none can be proposed on** (#3443;
  SIP-0117 R5.46; SIP-0112 H.40): the states a place's map is read in were a file in the product's repository, and a
  product without it failed every proposal before its generation. They are now `technical.place_states` in the
  Project's Development Configuration, refused when recorded if the map's read would refuse them, and nothing is read
  from the product. With none declared the map is read at the start of a play, and says so.
- **A skills replay starts from a capture taken with its skills** (#3435; SIP-0116 §17ac): every capture since the
  skillsets shipped holds its skills, and the replay refused each as "no baseline", so a skill could only be
  replayed on older prompts. The baseline is now the capture less its skills, the skills arm is handed the image's
  own, and the validity record says how the baseline was made. An arm whose task ends before its model call is
  refused with the handler's reason.

- **A place map's start read may assert nothing; a play still may not** (#3442; SIP-0117 R5.47): a scenario with no
  assertions is admitted only when its caller says so, and the Studio provider says so for `read_place_state` alone,
  whose start read's condition is the play's own start wait. A play's scenario that asserts nothing is refused before
  Studio is touched, and the result check reads a named assertion only when the scenario declares some.

- **The scenario skill's worked examples name an invented game** (#3410; SIP-0118 R5.12): a public skill named the
  private product's screens and stats. It now uses invented names, and tells a proposal to take every path from its
  own product's map.

- **The Lune installer says when its destination isn't on PATH** (SIP-0118 R5.11): it installs into `~/.local/bin`,
  which a stock macOS shell doesn't search and Ubuntu's adds only at the next login. A fresh bootstrap then left `lune`
  unfound with nothing said: the doctor failed a required tool and the Luau tests skipped. The message names the
  shell's start-up file and the line to add, and the bootstrap shows it.
- **A correction whose script doesn't compile is no longer retested by a play** (#3430; SIP-0118 R5.15): the
  verifier recorded a repair's failing injected check and rejected nothing on it, and a play's task has no typed
  criterion, so the retest decided. A check can now declare that it holds a repair to its own files, and
  `luau_compiles` does: the patch is refused with the stage, file and line, and the play isn't dispatched again.

- **A Studio relaunch no longer unproves the worker over tools it never calls** (#3425; SIP-0117 R5.45): the proof's
  tool digest covers every tool's name and the definitions of the tools the worker sends. On 0.749 four unused tools
  changed between two launches, with nothing installed.
- **A lesson's replay goes to the agent that captured its case** (SIP-0110 §5ay; #3205, the 2.10 plan's item 9).
  The first live replay through the route was refused, "no agent serves role strat": the runner asked the deploy's
  squad profile for the role's agent, was handed the squad-profile store in its place, and no one profile would
  have been right anyway, since each cycle names its own. Each role's cases now go to the agent their envelopes
  name, and an envelope that names none is refused at planning.
- **A correction that leaves a played candidate as it was isn't followed by a replay** (#3309; SIP-0117 R5.44; the
  2.10 plan's item 11, taken with it). A correction round used to answer "continue" for a played task, which
  dispatches the play again on the same tree. In the 2.9 window's case 1, two repairs wrote no file and each was
  followed by a replay that read the same error. Now a setup failure's play is given back unverified, with
  `repair_not_applied` in its kept `setup_attribution.json`, and an executed failure goes to its next round on the
  reading in hand. The Campaign's repair cycle is told when the run's own correction left the candidate as it was. A task that
  authors its own work is re-dispatched as before.
- **The skills replay's public cases file no longer names the private product's structure** (#3378; SIP-0116
  §17ab). Three cases that name one of the product's source files or one of its screens moved, unchanged, to a
  cases file held outside the repository, run with `--private-skill-cases <path>` and pinned in the manifest by its
  text. The repository's file is `roblox-skills@5`. Given `--product-checkout`, the runner now stops before anything
  runs when the repository's cases file carries one of the product's file paths, a name its code gives by a
  literal, or a line its code holds, and names the cases by count, never the fact. Git history still holds what
  was removed.
- **A repair cycle is shown what stopped the failed cycle's plays at setup** (#3272; SIP-0109 §24em). Its brief said
  only that those checks were unverified (`evaluator_gap:setup_failed`). It now carries, for each play that stopped
  at setup, every script error the play's reading named, with file and line, and what the run's attribution read:
  held, or each condition that didn't. An attribution that didn't hold is shown as not holding, never as the
  change's fault. The played proof, a repair fixing a fault left in its own candidate, hasn't been run.
- **The engine switch fails at once when the engine refuses its command line** (#3405): Docker reports a container
  in a restart loop as running, so on 2026-12-02 a recipe whose flag TensorFold 1.3.7 refused held the switch for its
  whole 2,400-second ready timeout, with production's engine down. The ready wait now reads the container's restart
  count, fails on the first poll, and puts the engine's own last lines in the failure.
- **A resumed replay arm's throughput is read over each run's own clock** (2.10 Phase 0, #3310): a call's times are
  on its run's clock, which starts again when an arm is stopped and resumed. `engine_arms.py` read the span as the
  last end less the first start across all rows, so a resumed arm's tokens were divided by one run's span and its
  throughput overstated. Runs are now told apart by where their clock began, and each run's span is summed. A
  reading says how many runs each arm had, and how many planned calls each never ran. No recorded arm was
  resumed: the parallel-2 qualification's readings are unchanged.
- **An engine switch to a recipe it can't read changes nothing** (SIP-0111 §9q): a recipe that is missing, isn't
  YAML or lacks a pin is now refused before anything stops. Before, the failure path restored the recipe that was
  serving, stopping and restarting a healthy engine. That happened on 2026-12-01, from a checkout one merge behind.
- **An engine switch refused for a busy box changes nothing** (SIP-0111 §9q): the refusal is now recorded as `refused`,
  with nothing stopped or restored. Before, its failure path fell back to Ollama and stopped the TensorFold that was
  serving. That happened on 2026-11-30, when an escalated Campaign held the box.

- **A run cancelled while a hand-off's verdict is read ends the task cancelled, not failed** (#3266):
  - its task run reads `Cancelled`;
  - its activity is aborted with the cancel sweep's reason;
  - no `task.failed` is emitted, so `tasks_failed_total` no longer counts a cancel as a failure;
  - the cancellation still propagates.
- **A checkpoint pull or an engine image build can't fill the disk** (#3355, SIP-0111 §9r):
  - **The floor:** `tensorfold_install.py` refuses a download or a build that would leave its filesystem under 50 GiB
    free.
  - **The size:** a download's size is read from Hugging Face at the recipe's revision before anything is fetched, and
    a build is taken as 40 GiB.
  - **The refusal** names the figures, and nothing is removed to make room.
- **A private product's play screenshots never reach a Release's records** (#3333, beside #3348): the attach step
  leaves out, by type, any `play_screenshot.<n>.jpg` and any record holding a `squadops.play_screenshots/1` index. A
  screenshot shows the product as a player sees it. A web product's own JPEGs aren't matched by their media type, so
  they stay.
- **A failed engine switch restores the TensorFold recipe that was serving** (#3353, SIP-0111 §9q): the switch reads
  the running container's recipe from its own command line before it stops anything, and restores it when a switch
  to another recipe fails. Ollama is restored only when no recipe was serving, or when that restoration fails too.
  Production has served on TensorFold since the G4 cutover, so a failed candidate had left it on Ollama.
- **A deploy record names the inference engine as it runs** (#3340, SIP-0113 §10af, part 1):
  - **What's recorded:** the TensorFold container's image, its whole command line, the recipe whose command line and
    image are exactly those, that recipe file's digest, and the ids the engine lists.
  - **Why the command line:** TensorFold 0.6.6 reports no configuration of its own, so the command line is what it
    serves. Production's single-stream recipe and its `--parallel 2` candidate share a served id and an image, and a
    record of images alone couldn't tell them apart.
  - **The switch's check is exact:** it now requires exactly the recipe's command line. The old subset check took one
    recipe's flags for the other's.
  - **The deploy check:** a record whose engine isn't the one running is stale.
  - Migration `1052` adds `deploy_records.engine`.
- **An abandoned TensorFold request is confirmed released on a shared engine** (#3351, SIP-0111 §9p): the adapter
  waited for the engine's in-flight count to return to its value before the abandoned call. That count includes every
  client's requests, so on an engine shared with the operator's second client the next call could fail as "state
  unknown" for nothing. A drop below the highest count seen since the abandonment now confirms the release too, and a
  request still running on an engine with no other client is still refused as unknown.
- **A private product's structure never reaches a Release's records** (#3348, SIP-0117 R5.39): the attach step
  (`scripts/maintainer/attach_release_records.py`) leaves out, by type, any record holding a place map, a place's
  declared states, or a state read's packed evidence (`place_state.<n>-of-<total>.gz.b64`). Each lists a product's
  whole structure, which neither the credential scan nor the held-out scan can recognise. Each is named in the preview
  and recorded in the package with its reason, and a withhold list can't put one back.
- **A cycle's model check reads each agent's own LLM port** (#3261, SIP-0095 §15a): each agent's heartbeat now says
  which LLM its own port binds (the provider and the endpoint, without credentials) and the models that port lists,
  and a cycle's creation and a Campaign's launch check each enabled agent's model against that agent's own listing.
  Before, only the runtime's port was asked, so an agent built or recreated with another endpoint, or left on an old
  one after an engine switch, passed creation and failed at its first generation. A listing that lacks the model
  blocks, naming the agent, its endpoint, its build and when it said so. An agent that hasn't reported, isn't being
  heard from, or couldn't list its models warns and allows, as an unreachable backend always has. The listing is
  asked at most every two minutes, within five seconds. Migration `1162` adds `agent_status.llm`, stored as a JSONB object: the first deploy stored it as a JSON string, read back correctly by the check but not by SQL, and its follow-up passes the object to the pool's codec. This is 2.10
  Phase 0's prerequisite: the provider each agent binds is read on the live path before anything counts.
- **A setup-failure correction is kept only on a re-run of the same assertions** (SIP-0117 R5.38, after an outside
  review): the re-run's rows must be the round's assertions, each once. A re-run that lost, repeated or added one
  is refused, as any other re-run short of a whole pass is.
- **The Studio worker's front log line names its play** (#3324; SIP-0117 R5.37): each line gives the request's
  dispatch id and the scenario's id. The line before the play also gives how long the reading and any activation took,
  which is that attempt's `front_s`. Before, it gave only the outcome, so two plays close together couldn't be told
  apart on the log (the remainder of #3303).

## Merged pull requests (129)

| PR | Title | Closes |
|---|---|---|
| [#3522](https://github.com/backspring-labs/squad-ops/pull/3522) | chore(release): 2.10.0 — a squad's tools for gameplay changes, with the certification claim not met | — |
| [#3510](https://github.com/backspring-labs/squad-ops/pull/3510) | fix(campaigns): in a scope entry and a footprint, a double-star directory is zero or more directories (SIP-0109 §24ex) | [#3493](https://github.com/backspring-labs/squad-ops/issues/3493) |
| [#3501](https://github.com/backspring-labs/squad-ops/pull/3501) | docs(plans): the 2.10 certification's second attempt stopped at rehearsal: its pre-registration and the record | — |
| [#3516](https://github.com/backspring-labs/squad-ops/pull/3516) | fix(cycles): the failure analysis is shown a failed play's outcome and script errors, not its provenance (SIP-0117 R5.52) | [#3515](https://github.com/backspring-labs/squad-ops/issues/3515) |
| [#3512](https://github.com/backspring-labs/squad-ops/pull/3512) | fix(remote): a play re-run inside a run carries the place its first dispatch pinned (SIP-0117 R5.51) | [#3511](https://github.com/backspring-labs/squad-ops/issues/3511) |
| [#3509](https://github.com/backspring-labs/squad-ops/pull/3509) | fix(remote): a Studio walk that stops short is asked again from where it stands (SIP-0117 R5.50) | [#3508](https://github.com/backspring-labs/squad-ops/issues/3508) |
| [#3507](https://github.com/backspring-labs/squad-ops/pull/3507) | fix(campaigns): a pause on skill stops says which skill stopped the proposals, and on what line (SIP-0109 §24ew) | — |
| [#3506](https://github.com/backspring-labs/squad-ops/pull/3506) | fix(campaigns): skill stops in a row hold the launch for the owner (SIP-0109 §24ev) | — |
| [#3505](https://github.com/backspring-labs/squad-ops/pull/3505) | fix(deploy): a loaded check names a registered squad profile whose agents aren't the config file's | — |
| [#3503](https://github.com/backspring-labs/squad-ops/pull/3503) | fix(skillsets): the Roblox skills teach general practice, and the scenario skill stops where no play can prove a change (SIP-0116 §17ae) | — |
| [#3467](https://github.com/backspring-labs/squad-ops/pull/3467) | feat(studio-worker): a dedicated window can repeat daily inside its span (SIP-0117 R5.48) | [#3466](https://github.com/backspring-labs/squad-ops/issues/3466) |
| [#3485](https://github.com/backspring-labs/squad-ops/pull/3485) | fix(remote): a Studio worker registers the place it holds, and creation, dispatch and the queue count only one holding the Project's (SIP-0117 R5.49 part 2) | [#3481](https://github.com/backspring-labs/squad-ops/issues/3481) |
| [#3478](https://github.com/backspring-labs/squad-ops/pull/3478) | fix(remote): a Studio worker refuses a play for a place it doesn't hold, and a Project names its place (SIP-0117 R5.49) | [#3475](https://github.com/backspring-labs/squad-ops/issues/3475) |
| [#3502](https://github.com/backspring-labs/squad-ops/pull/3502) | docs(sips): SIP-0109's ledger records the scenario-file row as shipped, with the rehearsal's two readings | [#3468](https://github.com/backspring-labs/squad-ops/issues/3468) |
| [#3498](https://github.com/backspring-labs/squad-ops/pull/3498) | fix(capabilities): a call that spends its whole output budget reasoning is asked again with twice the budget | — |
| [#3497](https://github.com/backspring-labs/squad-ops/pull/3497) | feat(config): the Roblox squad's proposal author has an output budget of 24576 tokens | — |
| [#3500](https://github.com/backspring-labs/squad-ops/pull/3500) | docs(plans): the 2.10 certification's record: the counted Campaign ended at its limit with no increment accepted | — |
| [#3495](https://github.com/backspring-labs/squad-ops/pull/3495) | fix(campaigns): a revision is shown its change request as authored, and a footprint may name a placed criterion file (SIP-0109 §24eu) | — |
| [#3451](https://github.com/backspring-labs/squad-ops/pull/3451) | docs(plans): a draft of the 2.10 certification's pre-registration | — |
| [#3490](https://github.com/backspring-labs/squad-ops/pull/3490) | fix(capabilities): a qa.test prompt and its repair show the file the task names, whatever its size | [#3486](https://github.com/backspring-labs/squad-ops/issues/3486) |
| [#3487](https://github.com/backspring-labs/squad-ops/pull/3487) | docs(sips): three of the 2.10 plan's placed items move to 2.11 by the owner's ruling | — |
| [#3484](https://github.com/backspring-labs/squad-ops/pull/3484) | fix(campaigns): a fresh proposal is shown what each unapproved criterion observed (SIP-0109 §24et) | [#3483](https://github.com/backspring-labs/squad-ops/issues/3483) |
| [#3479](https://github.com/backspring-labs/squad-ops/pull/3479) | chore: tests, comments and records carry no private product's module names, paths or goal set | — |
| [#3476](https://github.com/backspring-labs/squad-ops/pull/3476) | fix(campaigns): a scenario's declaration is the change request's, and no tree of the product holds it (SIP-0109 §24es) | — |
| [#3472](https://github.com/backspring-labs/squad-ops/pull/3472) | fix(skillsets): two Roblox skills name no product's own files, and a skills replay refuses a skill that does (SIP-0116 §17ad) | [#3470](https://github.com/backspring-labs/squad-ops/issues/3470) |
| [#3469](https://github.com/backspring-labs/squad-ops/pull/3469) | docs(sips): SIP-0109's ledger: the parameterized-page seed moves to 2.11, and a contribution without SquadOps scenario files is placed in 2.10 | — |
| [#3463](https://github.com/backspring-labs/squad-ops/pull/3463) | docs(sips): SIP-0118 R5.21: the replay pair's record, and the owner's ruling that follows it | [#3334](https://github.com/backspring-labs/squad-ops/issues/3334) |
| [#3465](https://github.com/backspring-labs/squad-ops/pull/3465) | fix(ci): Lune is installed for the prose lane too, which selects a file that runs Luau | — |
| [#3461](https://github.com/backspring-labs/squad-ops/pull/3461) | fix(cycles): a failed task's evidence shows a model no artifact that reaches no tree (SIP-0118 R5.19) | — |
| [#3460](https://github.com/backspring-labs/squad-ops/pull/3460) | feat(replay): a skills replay runs an answer's client specs, and judges them apart from the suite (SIP-0118 R5.20) | — |
| [#3459](https://github.com/backspring-labs/squad-ops/pull/3459) | fix(qa): a client spec is no file of the suite a qa.test owes (SIP-0118 R5.19) | — |
| [#3458](https://github.com/backspring-labs/squad-ops/pull/3458) | feat(cycles): a client spec is an artifact of its own type and reaches no tree (SIP-0118 R5.19) | — |
| [#3457](https://github.com/backspring-labs/squad-ops/pull/3457) | docs(plans): the repair-prompt proof's record: its four predictions hold on the second launch (SIP-0109 §24er) | [#3272](https://github.com/backspring-labs/squad-ops/issues/3272) |
| [#3456](https://github.com/backspring-labs/squad-ops/pull/3456) | fix(luau): the client spec runner refuses a request no reading could come from, and a run without its summary (SIP-0118 R5.18) | — |
| [#3455](https://github.com/backspring-labs/squad-ops/pull/3455) | fix(diagnostics): the repair-prompt proof's reader finds a run by the id its tasks carry (SIP-0109 §24eq) | — |
| [#3454](https://github.com/backspring-labs/squad-ops/pull/3454) | feat(luau): a product's client specs run on the framework's own runner, from outside the product (SIP-0118 R5.18) | — |
| [#3453](https://github.com/backspring-labs/squad-ops/pull/3453) | feat(fault-injection): a seeded gameplay defect for the certification: a rule's number raised in the first development emission (SIP-0109 §24ep) | — |
| [#3450](https://github.com/backspring-labs/squad-ops/pull/3450) | docs(plans): the repair-prompt proof's first launch is recorded, and a launch reads the worker's window (amendment 7b) | — |
| [#3449](https://github.com/backspring-labs/squad-ops/pull/3449) | docs(plans): the repair-prompt proof needs no states declared, and reads the first mapped proposal (amendment 7a) | — |
| [#3448](https://github.com/backspring-labs/squad-ops/pull/3448) | docs(plans): D5 is ruled: the supervisor's authority in the 2.10 certification | — |
| [#3447](https://github.com/backspring-labs/squad-ops/pull/3447) | feat(execution): a place's states are kept with the Project, and none declared is the start of a play (SIP-0117 R5.46; SIP-0112 H.40) | — |
| [#3446](https://github.com/backspring-labs/squad-ops/pull/3446) | docs(sips): the client stand-in reaches a product through the framework's own runner (SIP-0118 R5.17) | — |
| [#3445](https://github.com/backspring-labs/squad-ops/pull/3445) | fix(remote-execution): a place map's start read may assert nothing; a play still may not (SIP-0117 R5.47) | [#3442](https://github.com/backspring-labs/squad-ops/issues/3442) |
| [#3441](https://github.com/backspring-labs/squad-ops/pull/3441) | docs(sips): #3272's done-when is its first clause, and its played proof is pre-registered (SIP-0109 §24eo) | — |
| [#3440](https://github.com/backspring-labs/squad-ops/pull/3440) | fix(tests): a call that follows an abandoned TensorFold request isn't held to the abandoned call's 0.2 s deadline | — |
| [#3439](https://github.com/backspring-labs/squad-ops/pull/3439) | fix(bootstrap): the Lune installer says when its destination isn't on PATH (SIP-0118 R5.11) | — |
| [#3438](https://github.com/backspring-labs/squad-ops/pull/3438) | feat(bootstrap): the dev-mac profile declares Lune, installed from the pinned release (SIP-0118 R5.11) | — |
| [#3437](https://github.com/backspring-labs/squad-ops/pull/3437) | feat(luau): a client script runs headless under Lune, on a stand-in for the client's runtime (SIP-0118 R5.16) | — |
| [#3436](https://github.com/backspring-labs/squad-ops/pull/3436) | fix(replay): a skills replay starts from a capture taken with its skills (SIP-0116 §17ac) | [#3435](https://github.com/backspring-labs/squad-ops/issues/3435) |
| [#3424](https://github.com/backspring-labs/squad-ops/pull/3424) | fix(skills): the scenario skill's worked examples name an invented game, never the product's | — |
| [#3434](https://github.com/backspring-labs/squad-ops/pull/3434) | feat(diagnostics): the thrown client error carries its run's own mark, and a reader checks a repair's prompt for it (SIP-0109 §24en) | — |
| [#3433](https://github.com/backspring-labs/squad-ops/pull/3433) | fix(correction): a repair is held to the compile of the scripts it wrote, so one that doesn't compile isn't retested by a play (SIP-0118 R5.15) | [#3430](https://github.com/backspring-labs/squad-ops/issues/3430) |
| [#3432](https://github.com/backspring-labs/squad-ops/pull/3432) | test(harness): the other five harness programs run under Lune, from the functions the worker calls them through (SIP-0118 R5.14; the 2.10 plan's item 5, its second part) | — |
| [#3431](https://github.com/backspring-labs/squad-ops/pull/3431) | feat(checks): a changed Luau script is compiled, and its requires and dependants read, before any play (SIP-0118 R5.13; the 2.10 plan's item 11) | [#3339](https://github.com/backspring-labs/squad-ops/issues/3339) |
| [#3426](https://github.com/backspring-labs/squad-ops/pull/3426) | docs(plans): the scaffold lockfile issue goes to the 2.11 plan's intake, by the owner's ruling | — |
| [#3420](https://github.com/backspring-labs/squad-ops/pull/3420) | feat(harness): the observe program is run under Lune, with #3298's defect put back as a test (SIP-0118 R5.11; the 2.10 plan's item 5, its first part) | — |
| [#3427](https://github.com/backspring-labs/squad-ops/pull/3427) | fix(remote-execution): the worker's proof digests the tools it calls and every tool's name | [#3425](https://github.com/backspring-labs/squad-ops/issues/3425) |
| [#3429](https://github.com/backspring-labs/squad-ops/pull/3429) | ci: the console's next-fastapi job holds opentelemetry-api under 1.46, whose get_logger FastAPI's telemetry calls by position | — |
| [#3423](https://github.com/backspring-labs/squad-ops/pull/3423) | docs(sips): the 2.10 plan's item 8 closes by the owner's ruling | [#3337](https://github.com/backspring-labs/squad-ops/issues/3337) |
| [#3422](https://github.com/backspring-labs/squad-ops/pull/3422) | docs(sips): item 9 shipped: the first live replay through the route completed (SIP-0110 §5az) | [#3205](https://github.com/backspring-labs/squad-ops/issues/3205) |
| [#3421](https://github.com/backspring-labs/squad-ops/pull/3421) | fix(memory): a case is replayed on the agent that captured it; the replay reads no squad profile (SIP-0110 §5ay; the 2.10 plan's item 9) | — |
| [#3372](https://github.com/backspring-labs/squad-ops/pull/3372) | feat(replay): the skill replay's judge reads comparisons, off-case authorings and unjudged checks; the gameplay skill text doesn't ship (SIP-0118 R5.10, the 2.10 plan's item 8) | — |
| [#3417](https://github.com/backspring-labs/squad-ops/pull/3417) | feat(api): a lesson's replay is started and read over the API, under memory:replay (SIP-0110 §5aw; the 2.10 plan's item 9, slice 4) | — |
| [#3419](https://github.com/backspring-labs/squad-ops/pull/3419) | fix(correction): a correction that leaves a played candidate as it was isn't followed by a replay (SIP-0117 R5.44) | [#3309](https://github.com/backspring-labs/squad-ops/issues/3309) |
| [#3416](https://github.com/backspring-labs/squad-ops/pull/3416) | feat(memory): an approval that cites a stored replay by id is checked against it (SIP-0110 §5ax; the 2.10 plan's item 9, slice 5) | — |
| [#3415](https://github.com/backspring-labs/squad-ops/pull/3415) | feat(memory): the runtime runs a lesson's replay on the role's agent and settles it (SIP-0110 §5av; the 2.10 plan's item 9, slice 3) | — |
| [#3411](https://github.com/backspring-labs/squad-ops/pull/3411) | fix(replay): a skills-replay case that names a private product's structure is held outside the repository (SIP-0116 §17ab) | [#3378](https://github.com/backspring-labs/squad-ops/issues/3378) |
| [#3414](https://github.com/backspring-labs/squad-ops/pull/3414) | feat(memory): a store for replays an API client asks for (SIP-0110 §5au; the 2.10 plan's item 9, slice 2) | — |
| [#3413](https://github.com/backspring-labs/squad-ops/pull/3413) | refactor(memory): the authoring replay's agent-side code moves into the package (SIP-0110 §5at; the 2.10 plan's item 9, slice 1) | — |
| [#3412](https://github.com/backspring-labs/squad-ops/pull/3412) | fix(campaigns): a repair's brief carries the script errors that stopped the failed cycle's plays at setup (SIP-0109 §24em) | — |
| [#3409](https://github.com/backspring-labs/squad-ops/pull/3409) | docs(sips): Phase 0's decision: production keeps the 27B on TensorFold 0.6.6, and the 1.x upgrade is unplaced (SIP-0111 §9z) | [#3310](https://github.com/backspring-labs/squad-ops/issues/3310) |
| [#3408](https://github.com/backspring-labs/squad-ops/pull/3408) | docs(plans): the model comparison's counted record: Flash Next on TensorFold 1.3.7 isn't eligible on its frozen recipe (2.10 Phase 0, Arm C; SIP-0111 §9y) | — |
| [#3407](https://github.com/backspring-labs/squad-ops/pull/3407) | fix(engine): the engine switch fails at once when the engine refuses its command line and restart-loops | [#3405](https://github.com/backspring-labs/squad-ops/issues/3405) |
| [#3406](https://github.com/backspring-labs/squad-ops/pull/3406) | feat(engine): Flash Next's recipe is frozen for the model comparison's counted run, with its screening and tuning record (2.10 Phase 0, Arm C; SIP-0111 §9x) | — |
| [#3404](https://github.com/backspring-labs/squad-ops/pull/3404) | docs(plans): the engine comparison's counted record: the 27B on TensorFold 1.3.7 isn't eligible on its frozen recipe (2.10 Phase 0, Arm B; SIP-0111 §9w) | — |
| [#3403](https://github.com/backspring-labs/squad-ops/pull/3403) | feat(engine): three tuning recipes for Flash Next on TensorFold 1.3.7, one setting changed in each (2.10 Phase 0) | — |
| [#3402](https://github.com/backspring-labs/squad-ops/pull/3402) | feat(engine): engine-arm readings count thinking runaways, and a tuning round is read by seam (2.10 Phase 0) | — |
| [#3401](https://github.com/backspring-labs/squad-ops/pull/3401) | docs(plans): pre-registration of the model comparison, Flash Next on TensorFold 1.3.7 against the 27B (2.10 Phase 0, Arm C) | — |
| [#3400](https://github.com/backspring-labs/squad-ops/pull/3400) | feat(engine): TensorFold 1.3.7's recipe for the 27B is frozen for the engine comparison's counted run, with its tuning record (2.10 Phase 0) | — |
| [#3399](https://github.com/backspring-labs/squad-ops/pull/3399) | fix(engine): a resumed replay arm's throughput is read over each run's own clock, and a reading says what each arm never ran (2.10 Phase 0) | — |
| [#3398](https://github.com/backspring-labs/squad-ops/pull/3398) | feat(engine): three tuning recipes for TensorFold 1.3.7 on the 27B, one setting changed in each (2.10 Phase 0) | — |
| [#3391](https://github.com/backspring-labs/squad-ops/pull/3391) | docs(plans): pre-registration of TensorFold 1.3.7 against 0.6.6 on the 27B (2.10 Phase 0, Arm B), approved by the owner | — |
| [#3397](https://github.com/backspring-labs/squad-ops/pull/3397) | feat(engine): a tuning reading and a drift reading for engine arms, as commands (2.10 Phase 0) | — |
| [#3396](https://github.com/backspring-labs/squad-ops/pull/3396) | fix(engine): the replay reads a 1.x engine's drafting account, which arrives under other names than 0.6.6's (2.10 Phase 0) | — |
| [#3395](https://github.com/backspring-labs/squad-ops/pull/3395) | feat(engine): Flash Next's candidate recipe on the MLX-4bit-MTP checkpoint, and SIP-0111 §9u's record of the corrected memory reading (2.10 Phase 0, Arm C) | — |
| [#3394](https://github.com/backspring-labs/squad-ops/pull/3394) | feat(engine): a measure-only switch serves and verifies a candidate and leaves the clients (2.10 Phase 0) | — |
| [#3392](https://github.com/backspring-labs/squad-ops/pull/3392) | feat(engine): the engine comparison's readings: the rest of a split, each call's drafting account, two engines' aggregate rates (2.10 Phase 0) | — |
| [#3390](https://github.com/backspring-labs/squad-ops/pull/3390) | fix(engine): a switch to a recipe it can't read is refused before anything stops (SIP-0111 §9q) | — |
| [#3393](https://github.com/backspring-labs/squad-ops/pull/3393) | fix(security): ws and minimatch in the evaluator's lock (GHSA-37g9-w4hg-h9qr, GHSA-cf2h-pxjq-68xw, GHSA-c859-jr93-m5j4); evaluator tag -11 | — |
| [#3389](https://github.com/backspring-labs/squad-ops/pull/3389) | feat(engine): a native TensorFold image is installed beside the qualified one; 1.3.7's recipe is a candidate (2.10 Phase 0) | — |
| [#3387](https://github.com/backspring-labs/squad-ops/pull/3387) | feat(engine): production's parallel-2 recipe is qualified, frozen and pinned by the Spark's bootstrap (2.10 Phase 0) | — |
| [#3388](https://github.com/backspring-labs/squad-ops/pull/3388) | fix(security): cross-spawn 7.1.2 in the evaluator's lock (GHSA-ghv9-86vm-4v8m) | — |
| [#3384](https://github.com/backspring-labs/squad-ops/pull/3384) | docs(plans): #3147's web-stack split leaves 2.10 for the 2.11 plan's intake | — |
| [#3383](https://github.com/backspring-labs/squad-ops/pull/3383) | feat(campaigns): a new footprint path names the held files that share its name | [#3382](https://github.com/backspring-labs/squad-ops/issues/3382) |
| [#3376](https://github.com/backspring-labs/squad-ops/pull/3376) | test(cycles): a skeleton check that doesn't pass names what the runner recorded | [#3375](https://github.com/backspring-labs/squad-ops/issues/3375) |
| [#3381](https://github.com/backspring-labs/squad-ops/pull/3381) | feat(campaigns): the ruler reads each footprint path against the paths the product holds | [#3181](https://github.com/backspring-labs/squad-ops/issues/3181) |
| [#3380](https://github.com/backspring-labs/squad-ops/pull/3380) | fix(engine): a switch refused for a busy box stops nothing and restores nothing (SIP-0111 §9q) | — |
| [#3365](https://github.com/backspring-labs/squad-ops/pull/3365) | docs(plans): 2.10 Phase 0's first pre-registration, approved — the parallel-2 recipe's qualification at 1 and 2 streams | — |
| [#3379](https://github.com/backspring-labs/squad-ops/pull/3379) | feat(dev): a held-out plan can run a seeded share of its split, each seam topped to a floor | — |
| [#3370](https://github.com/backspring-labs/squad-ops/pull/3370) | fix(release): a private product's play screenshots are left out of a Release's records by type | — |
| [#3374](https://github.com/backspring-labs/squad-ops/pull/3374) | feat(memory): the first-pass figure leaves out every proposal a lesson would contaminate, and names it (SIP-0110 §5as, the 2.10 plan's item 12) | — |
| [#3373](https://github.com/backspring-labs/squad-ops/pull/3373) | fix(execution): a run cancelled while a hand-off's verdict is read ends the task cancelled, not failed | [#3266](https://github.com/backspring-labs/squad-ops/issues/3266) |
| [#3371](https://github.com/backspring-labs/squad-ops/pull/3371) | feat(remote-execution): a screenshot after each play step, tied to its play (SIP-0117 R5.43, the 2.10 plan's item 4) | [#3333](https://github.com/backspring-labs/squad-ops/issues/3333) |
| [#3369](https://github.com/backspring-labs/squad-ops/pull/3369) | fix(engine): a disk floor before a checkpoint is pulled or an engine image built (SIP-0111 §9r) | [#3355](https://github.com/backspring-labs/squad-ops/issues/3355) |
| [#3367](https://github.com/backspring-labs/squad-ops/pull/3367) | feat(campaigns): a proposal's main outcome and declared coverage gaps, accepted by id in the ruling (SIP-0109 §24ek, SIP-0117 R5.42) | [#3335](https://github.com/backspring-labs/squad-ops/issues/3335) [#3336](https://github.com/backspring-labs/squad-ops/issues/3336) |
| [#3368](https://github.com/backspring-labs/squad-ops/pull/3368) | feat(engine): replay arms, readings and verification sets name the engine they ran on; paired validity; a seam floor | [#3340](https://github.com/backspring-labs/squad-ops/issues/3340) |
| [#3366](https://github.com/backspring-labs/squad-ops/pull/3366) | fix(engine): a failed switch restores the TensorFold recipe that was serving, before Ollama (SIP-0111 §9q) | — |
| [#3363](https://github.com/backspring-labs/squad-ops/pull/3363) | feat(engine): a deploy record names the inference engine as it runs, its recipe read from its own command line | — |
| [#3362](https://github.com/backspring-labs/squad-ops/pull/3362) | feat(dev): held-out replay at N concurrent streams, and a reading of one engine arm against another | [#3352](https://github.com/backspring-labs/squad-ops/issues/3352) |
| [#3364](https://github.com/backspring-labs/squad-ops/pull/3364) | feat(remote-execution): readings compared across steps (SIP-0117 R5.41, the 2.10 plan's item 2) | [#3331](https://github.com/backspring-labs/squad-ops/issues/3331) |
| [#3360](https://github.com/backspring-labs/squad-ops/pull/3360) | feat(remote-execution): a scenario walks the character to a named instance (SIP-0117 R5.40, the 2.10 plan's item 1) | [#3330](https://github.com/backspring-labs/squad-ops/issues/3330) |
| [#3361](https://github.com/backspring-labs/squad-ops/pull/3361) | docs(sips): SIP-0117 R5.39's evidence names no product structure | — |
| [#3359](https://github.com/backspring-labs/squad-ops/pull/3359) | fix(llm): an abandoned TensorFold request is confirmed released on a shared engine (SIP-0111 §9p) | [#3351](https://github.com/backspring-labs/squad-ops/issues/3351) |
| [#3358](https://github.com/backspring-labs/squad-ops/pull/3358) | feat(campaigns): the proposal seam refuses the shapes 2.9's rulings returned by hand (SIP-0109 §24ej, the 2.10 plan's item 10) | [#3338](https://github.com/backspring-labs/squad-ops/issues/3338) |
| [#3357](https://github.com/backspring-labs/squad-ops/pull/3357) | docs(plans): 2.10 Phase 0's gap assessment — what exists, what's missing, and what blocks the first measurement | — |
| [#3350](https://github.com/backspring-labs/squad-ops/pull/3350) | feat(execution): a proposal on a mapped place is given its map, and the proposer a selection of it (SIP-0117 R5.39, part 3) | [#3332](https://github.com/backspring-labs/squad-ops/issues/3332) |
| [#3349](https://github.com/backspring-labs/squad-ops/pull/3349) | fix(release): a private product's place map and state reads are left out of a Release's records by type | [#3348](https://github.com/backspring-labs/squad-ops/issues/3348) |
| [#3347](https://github.com/backspring-labs/squad-ops/pull/3347) | feat(remote-execution): the Studio worker reads a state of the place's map (SIP-0117 R5.39, part 2) | — |
| [#3346](https://github.com/backspring-labs/squad-ops/pull/3346) | fix(api): an agent's LLM report is stored as a JSONB object, not a JSON string (#3261's follow-up) | — |
| [#3345](https://github.com/backspring-labs/squad-ops/pull/3345) | docs(plans): #3147 and #3181 placed in 2.10, and the other six of 2.9's proposed intake left for later lines | — |
| [#3342](https://github.com/backspring-labs/squad-ops/pull/3342) | feat(campaigns): the place's map, shown to the proposer and read by a check at the proposal seam (SIP-0117 R5.39, part 1) | — |
| [#3343](https://github.com/backspring-labs/squad-ops/pull/3343) | fix(cycles): a cycle's model check reads each agent's own LLM port (SIP-0095 §15a) | [#3261](https://github.com/backspring-labs/squad-ops/issues/3261) |
| [#3344](https://github.com/backspring-labs/squad-ops/pull/3344) | docs(plans): 2.10 item 3's evidence corrected — the route arrived and the menu didn't show | — |
| [#3341](https://github.com/backspring-labs/squad-ops/pull/3341) | docs(plans): the 2.10 plan's placement — the headline's ledger rows, SIP-0111's Phase 0 amendment, D8's SIP-0113 ruling, the portfolio and the ROADMAP row | — |
| [#3308](https://github.com/backspring-labs/squad-ops/pull/3308) | docs(plans): the 2.10 plan, revision 3, adopted — Phase 0 qualifies the inference stack first, then a supervised Campaign improves a playable Roblox game | — |
| [#3329](https://github.com/backspring-labs/squad-ops/pull/3329) | fix(security): hide an outside account's comment lure, and tell the lanes how to treat one | [#3328](https://github.com/backspring-labs/squad-ops/issues/3328) |
| [#3326](https://github.com/backspring-labs/squad-ops/pull/3326) | fix(remote-execution): the Studio worker's front log line names its play (SIP-0117 R5.37) | [#3324](https://github.com/backspring-labs/squad-ops/issues/3324) |
| [#3325](https://github.com/backspring-labs/squad-ops/pull/3325) | fix(execution): a setup-failure correction is kept only on a re-run of the same assertions (SIP-0117 R5.38) | — |
| [#3327](https://github.com/backspring-labs/squad-ops/pull/3327) | docs(release): the v2.9.1 package — a shakeout pair on the tag, a screenshot, the records on the Release, and the cut's housekeeping | — |

## Improvement proposals amended in place

No lifecycle change — each was edited under the status it already had (a post-acceptance amendment, CLAUDE.md step 5a).

| Proposal | Status |
|---|---|
| [SIP-0088-Agent-Runtime-Modes](../../design/sips/SIP-0088-Agent-Runtime-Modes.md) | accepted |
| [SIP-0090-Agent-Embodiment-Substrate](../../design/sips/SIP-0090-Agent-Embodiment-Substrate.md) | accepted |
| [SIP-0091-Duty-Durability-via-Temporal](../../design/sips/SIP-0091-Duty-Durability-via-Temporal.md) | accepted |
| [SIP-0092-Implementation-Plan-Improvement](../../design/sips/SIP-0092-Implementation-Plan-Improvement.md) | accepted |
| [SIP-0093-Multi-Role-Plan-Authoring](../../design/sips/SIP-0093-Multi-Role-Plan-Authoring.md) | accepted |
| [SIP-0095-Cycle-Create-Preflight](../../design/sips/SIP-0095-Cycle-Create-Preflight.md) | implemented |
| [SIP-0101-Cycle-Replay-Harness](../../design/sips/SIP-0101-Cycle-Replay-Harness.md) | accepted |
| [SIP-0102-Ephemeral-Application-Sandbox](../../design/sips/SIP-0102-Ephemeral-Application-Sandbox.md) | accepted |
| [SIP-0105-Stack-Blueprint-Contract](../../design/sips/SIP-0105-Stack-Blueprint-Contract.md) | accepted |
| [SIP-0109-Campaign-Orchestration](../../design/sips/SIP-0109-Campaign-Orchestration.md) | accepted |
| [SIP-0110-Cross-Cycle-Memory](../../design/sips/SIP-0110-Cross-Cycle-Memory.md) | accepted |
| [SIP-0111-TensorFold-Provider-Adapter](../../design/sips/SIP-0111-TensorFold-Provider-Adapter.md) | accepted |
| [SIP-0112-Project-Lifecycle-Management](../../design/sips/SIP-0112-Project-Lifecycle-Management.md) | accepted |
| [SIP-0113-Outcome-Evaluation](../../design/sips/SIP-0113-Outcome-Evaluation.md) | accepted |
| [SIP-0115-Project-Goals-Backlog](../../design/sips/SIP-0115-Project-Goals-Backlog.md) | accepted |
| [SIP-0116-Agent-Skillsets](../../design/sips/SIP-0116-Agent-Skillsets.md) | implemented |
| [SIP-0117-Game-Development-Platform](../../design/sips/SIP-0117-Game-Development-Platform.md) | accepted |
| [SIP-0118-Game-Development-Capability](../../design/sips/SIP-0118-Game-Development-Capability.md) | accepted |
| [SIP-Agent-Comms-Delivery-Guarantees](../../design/sips/SIP-Agent-Comms-Delivery-Guarantees.md) | proposed |

## Cycle evidence

### `cyc_9c871ee1dc29`

**Verdict:** `blocked_unverified` · **Cycle status:** `failed` · **Runs:** 2 · **Role:** counted

| | Checks |
|---|---|
| Verified | — |
| Failed | — |
| Required unmet | — |
| Never executed | — |

### `cyc_731dd975fb99`

**Verdict:** `blocked_unverified` · **Cycle status:** `failed` · **Runs:** 1 · **Role:** counted

| | Checks |
|---|---|
| Verified | — |
| Failed | — |
| Required unmet | — |
| Never executed | — |

## Screenshots

Of cycle `cyc_9c871ee1dc29` (counted) — the line's one counted Campaign ended here: its first proposal was returned at the increment gate and the revision run shown was refused after its budget, so no increment was accepted and the claim is not met. No cleaner run is shown because none was counted.

![prefect flow run the counted campaigns revision run refused after its budget](assets/prefect-flow-run-the-counted-campaigns-revision-run-refused-after-its-budget.png)
*prefect flow run the counted campaigns revision run refused after its budget*
