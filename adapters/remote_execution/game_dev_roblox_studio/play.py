"""The scenario executor (SIP-0117 R3.7, R5.8; #3040): a frozen scenario's setup, steps and
assertions run in a play session under the ``roblox-studio/1`` vocabulary (``vocabulary``).

Each observation is the harness's ``observe`` program, read in the session's Server or Client
datamodel. Each action is Studio's own input, through its MCP tools:
- **``click_gui``** is the mouse moved to the object's path, then pressed and released in the
  same call. Studio's single-step click never answered, and the position doesn't carry across
  calls. The object must be visible first: a click on a hidden object would do nothing, and
  read as done.
- **``hold_key``** is a key down, a wait and a key up.
- **``move_to``** is the character navigated to the point, then waited on until it is within
  ``ARRIVED_STUDS``.
- **``wait_until``** polls its observation until its expectation is met.

Studio's input tools act only on a Studio in front of the Mac's desktop: with another app in
front, a click never answered (found live), so the runner refuses a scenario with any of
``STUDIO_INPUT_ACTIONS`` before it syncs anything, unless Studio is in front.

**One record per declared assertion,** whatever happened:
- A setup action that couldn't be done, or a setup ``wait_until`` that timed out, means the
  scenario's world wasn't established. Every assertion then reads ``setup_failed``.
- So does a step that couldn't be done (a missing or hidden object to click, a key Studio
  refuses), since the scenario didn't run as declared.
- A step's ``wait_until`` that times out doesn't stop the scenario: its assertions read what
  happened.
- An assertion's observation reads ``passed`` or ``failed`` against its expectation, and an
  absent instance executes like any value. It reads ``unsupported_input`` for an observation
  the harness doesn't read, ``missing`` when reading it failed, and ``wrong_context`` when the
  harness ran somewhere other than the context the assertion names.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import subprocess
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adapters.remote_execution.game_dev_roblox_studio.session import (
    StudioMcpSession,
    StudioSessionError,
)
from adapters.remote_execution.game_dev_roblox_studio.vocabulary import ARRIVED_STUDS, VOCABULARY
from squadops.remote_execution.models import AssertionOutcome, AssertionRecord
from squadops.remote_execution.scenario import (
    ABSENT,
    COMPARISONS,
    READING_ACTION,
    Action,
    Expectation,
    ExpectOp,
    Observation,
    ScenarioDeclaration,
    comparison_met,
    expectation_met,
)

#: The datamodel each of the vocabulary's contexts is read in.
DATAMODEL = {"server": "Server", "client": "Client"}
#: The actions done through Studio's input tools, which act only on a Studio in front.
STUDIO_INPUT_ACTIONS = frozenset(
    {"click_gui", "hold_key", "move_to", "move_to_instance", "move_until"}
)
#: What Studio's input tools answer when they did what was asked.
STUDIO_INPUT_DONE = "Success"
#: How often a wait polls its observation.
POLL_SECONDS = 0.25
#: How long the session's player may take to appear on the client before setup can run.
READY_SECONDS = 30.0
_NUMBER = r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?"
_POSITION = re.compile(rf"^\s*({_NUMBER}),\s*({_NUMBER}),\s*({_NUMBER})\s*$")


class ActionFailed(RuntimeError):
    """An action couldn't be done as declared; the message says why."""


@dataclass(frozen=True)
class Observed:
    """One observation's answer: a value (a JSON scalar or ``ABSENT``), or why there is none."""

    value: Any = None
    unsupported: str = ""
    unreadable: str = ""
    wrong_context: str = ""

    @property
    def read(self) -> bool:
        return not (self.unsupported or self.unreadable or self.wrong_context)


@dataclass
class PlayLog:
    """What the executor did, for the operation's evidence."""

    setup: list[dict[str, Any]] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    stopped: str = ""
    #: R5.41: each comparison an assertion made, with both readings and the elapsed time.
    comparisons: list[dict[str, Any]] = field(default_factory=list)
    #: R5.43 (#3333): each step's screenshot, as (phase, its index in the phase, the action,
    #: the image's bytes): evidence for a visual review, never an assertion.
    screenshots: list[tuple[str, int, str, bytes]] = field(default_factory=list)

    #: This play session's id: each transaction's own, so a log is never read as another's.
    session_id: str = ""
    #: When the play's scenario began, on the executor's clock: readings are timed from it.
    started: float = 0.0

    def to_document(self) -> dict[str, Any]:
        return {"reader": VOCABULARY.reader, "play_session": self.session_id,
                "setup": self.setup, "steps": self.steps, "stopped": self.stopped,
                **({"comparisons": self.comparisons} if self.comparisons else {})}  # fmt: skip


async def observe(session: StudioMcpSession, studio_id: str, observation: Observation) -> Observed:
    """One observation, read by the harness in its context's datamodel."""
    payload = {"kind": observation.kind, "context": observation.context, **observation.arguments}
    answer = await session.run_program(
        "observe", studio_id, payload, datamodel=DATAMODEL[observation.context]
    )
    if not isinstance(answer, dict):
        return Observed(unreadable=f"the observe program answered {answer!r:.200}")
    if answer.get("absent") is True:
        return Observed(ABSENT)
    if "unsupported" in answer:
        return Observed(unsupported=str(answer["unsupported"]))
    if "unreadable" in answer:
        return Observed(unreadable=str(answer["unreadable"]))
    if "wrong_context" in answer:
        return Observed(wrong_context=str(answer["wrong_context"]))
    if "value" in answer:
        return Observed(answer["value"])
    return Observed(unreadable=f"the observe program answered {answer!r:.200}")


async def run_scenario(
    session: StudioMcpSession,
    studio_id: str,
    declaration: ScenarioDeclaration,
    *,
    timed: Callable[[str, float], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    before_input: Callable[[str], Awaitable[None]] | None = None,
    after_input: Callable[[str], Awaitable[None]] | None = None,
    recorded: Callable[[int], None] | None = None,
) -> tuple[tuple[AssertionRecord, ...], PlayLog]:
    """The declaration run in the play session that is running now: its records and its log.
    ``timed`` is told each action's name and how long it took (#3250), whether it held or not.

    ``before_input`` is awaited immediately before each input action, and ``after_input`` as
    soon as a held key ends (R5.37). Whatever they raise stops the scenario and is raised from
    here: nothing more is sent, and no record is made.

    ``recorded`` is told how many assertions have been recorded, as each one is (#3535)."""
    log = PlayLog(session_id=uuid.uuid4().hex, started=clock())
    readings: dict[str, _Reading] = {}
    stopped = await _ready(session, studio_id)
    for phase, actions in (("setup", declaration.setup), ("steps", declaration.steps)):
        if stopped:
            break
        for index, action in enumerate(actions):
            entry: dict[str, Any] = {"action": action.action}
            getattr(log, phase).append(entry)
            try:
                if action.action == READING_ACTION:
                    # R5.41: a named reading, taken now, for a comparison to read later.
                    taken = await _take_reading(session, studio_id, action, log, clock)
                    readings[taken.name] = taken
                    entry.update(taken.to_document(log.started))
                    continue
                met = await _guarded_action(
                    session, studio_id, action, entry, timed, clock, before_input, after_input
                )
            except (ActionFailed, StudioSessionError) as e:
                entry["failed"] = str(e)
                stopped = f"{phase} {index + 1} ({action.action}) couldn't be done: {e}"
                break
            await _screenshot(session, studio_id, log, phase, index + 1, action.action, entry)
            if phase == "setup" and met is False:
                stopped = f"setup {index + 1} (wait_until) wasn't met within its deadline"
                break
    if stopped:
        log.stopped = stopped
        if recorded is not None:
            recorded(len(declaration.assertions))
        return tuple(
            AssertionRecord(
                a.assertion_id,
                AssertionOutcome.SETUP_FAILED,
                observed=stopped,
                expected=_expected(a.expect),
                context=a.observe.context,
            )
            for a in declaration.assertions
        ), log
    return (
        await _assertions(session, studio_id, declaration, readings, log, clock, recorded),
        log,
    )


#: R5.43: a screenshot is re-encoded to fit the evidence limit: its longest side and quality.
SCREENSHOT_PIXELS = 1280
SCREENSHOT_QUALITY = 60


async def _screenshot(
    session: StudioMcpSession,
    studio_id: str,
    log: PlayLog,
    phase: str,
    index: int,
    action: str,
    entry: dict[str, Any],
) -> None:
    """R5.43 (#3333): Studio's view once a step has been taken, kept on the log. A capture that
    can't be taken is named on the step's entry and never fails the play: a screenshot is
    evidence for a visual review, never an assertion."""
    try:
        raw = await session.capture(studio_id, f"ScreenCapture_{phase}_{index}")
        image = await asyncio.to_thread(_reencoded, raw)
    except (StudioSessionError, OSError, subprocess.SubprocessError) as e:
        entry["screenshot"] = f"not taken: {e}"
        return
    log.screenshots.append((phase, index, action, image))
    entry["screenshot"] = len(log.screenshots)


def _reencoded(raw: bytes) -> bytes:
    """``raw`` as a JPEG whose longest side is ``SCREENSHOT_PIXELS``, at
    ``SCREENSHOT_QUALITY``, by macOS's own ``sips``: Studio's capture is about 450 KB, past the
    evidence limit, and this is about 120 KB."""
    with tempfile.TemporaryDirectory() as directory:
        source, target = Path(directory) / "capture.jpg", Path(directory) / "smaller.jpg"
        source.write_bytes(raw)
        subprocess.run(
            ["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(SCREENSHOT_QUALITY),
             "-Z", str(SCREENSHOT_PIXELS), str(source), "--out", str(target)],
            capture_output=True, check=True, timeout=30,
        )  # fmt: skip
        return target.read_bytes()


@dataclass(frozen=True)
class _Reading:
    """A named reading (R5.41): its value, its play session, and when it was asked for and
    answered, on the executor's clock. Its midpoint is when it was read; half its duration is
    how far off that may be."""

    name: str
    value: Any
    session_id: str
    asked: float
    answered: float
    unread: str = ""

    @property
    def at(self) -> float:
        return (self.asked + self.answered) / 2

    @property
    def error(self) -> float:
        return (self.answered - self.asked) / 2

    def to_document(self, started: float) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": _shown(self.value) if not self.unread else self.unread,
            "play_session": self.session_id,
            "at_s": round(self.at - started, 3),
            "read_s": round(self.answered - self.asked, 3),
        }


async def _take_reading(
    session: StudioMcpSession, studio_id: str, action: Action, log: PlayLog, clock
) -> _Reading:
    spec = action.arguments["observe"]
    observation = Observation(
        spec["kind"],
        spec["context"],
        {k: v for k, v in spec.items() if k not in ("kind", "context")},
    )
    asked = clock()
    seen = await observe(session, studio_id, observation)
    answered = clock()
    return _Reading(
        str(action.arguments["name"]), seen.value if seen.read else None, log.session_id,
        asked, answered, "" if seen.read else why_not(seen),
    )  # fmt: skip


async def _compared(
    session: StudioMcpSession,
    studio_id: str,
    declared: Any,
    readings: dict[str, _Reading],
    log: PlayLog,
    clock,
) -> AssertionRecord:
    """A comparing assertion (R5.41): the later value read now, judged against the reading it
    names, over the elapsed time measured between the two reads' midpoints, never a declared
    hold. Two play sessions are never compared. The log carries both readings, the elapsed time
    and its error bound as numbers."""
    expect = declared.expect
    earlier = readings.get(expect.reading)
    expected = _expected(expect)
    context = declared.observe.context

    def record(outcome: AssertionOutcome, observed: str) -> AssertionRecord:
        return AssertionRecord(declared.assertion_id, outcome, observed=observed,
                               expected=expected, context=context)  # fmt: skip

    if earlier is None or earlier.unread:
        why = earlier.unread if earlier is not None else "it wasn't taken"
        return record(AssertionOutcome.MISSING, f"reading {expect.reading!r} can't be read: {why}")
    if earlier.session_id != log.session_id:
        return record(
            AssertionOutcome.MISSING,
            f"reading {expect.reading!r} was taken in another play session, and two sessions "
            "are never compared",
        )
    asked = clock()
    seen = await observe(session, studio_id, declared.observe)
    answered = clock()
    if seen.wrong_context:
        return record(AssertionOutcome.WRONG_CONTEXT, seen.wrong_context)
    if seen.unsupported:
        return record(AssertionOutcome.UNSUPPORTED_INPUT, seen.unsupported)
    if seen.unreadable:
        return record(AssertionOutcome.MISSING, seen.unreadable)
    later = _Reading(declared.assertion_id, seen.value, log.session_id, asked, answered)
    elapsed = later.at - earlier.at
    bound = earlier.error + later.error
    met, change = comparison_met(expect, earlier.value, later.value, elapsed)
    log.comparisons.append({
        "assertion": declared.assertion_id,
        "from": earlier.to_document(log.started),
        "later": later.to_document(log.started),
        "elapsed_s": round(elapsed, 3),
        "elapsed_error_s": round(bound, 3),
        "change": change,
        "met": met,
    })  # fmt: skip
    shown = (
        f"{_shown(later.value)}, {elapsed:.2f} s (±{bound:.2f}) after reading "
        f"{expect.reading!r} read {_shown(earlier.value)}: {change}"
    )
    return record(AssertionOutcome.PASSED if met else AssertionOutcome.FAILED, shown)


async def _assertions(
    session: StudioMcpSession,
    studio_id: str,
    declaration: ScenarioDeclaration,
    readings: dict[str, _Reading],
    log: PlayLog,
    clock: Callable[[], float],
    recorded: Callable[[int], None] | None,
) -> tuple[AssertionRecord, ...]:
    """Each declared assertion read now, a comparison against its reading (R5.41)."""
    records: list[AssertionRecord] = []
    for declared in declaration.assertions:
        if records and recorded is not None:
            recorded(len(records))
        if declared.expect.op in COMPARISONS:
            records.append(await _compared(session, studio_id, declared, readings, log, clock))
            continue
        seen = await observe(session, studio_id, declared.observe)
        if seen.wrong_context:
            outcome, shown = AssertionOutcome.WRONG_CONTEXT, seen.wrong_context
        elif seen.unsupported:
            outcome, shown = AssertionOutcome.UNSUPPORTED_INPUT, seen.unsupported
        elif seen.unreadable:
            outcome, shown = AssertionOutcome.MISSING, seen.unreadable
        else:
            met = expectation_met(declared.expect, seen.value)
            outcome = AssertionOutcome.PASSED if met else AssertionOutcome.FAILED
            shown = _shown(seen.value)
        records.append(
            AssertionRecord(
                declared.assertion_id,
                outcome,
                observed=shown,
                expected=_expected(declared.expect),
                context=declared.observe.context,
            )
        )
    if recorded is not None:
        recorded(len(records))
    return tuple(records)


async def _ready(session: StudioMcpSession, studio_id: str) -> str:
    """``""`` once the session's player is on the client with a character, or why not."""
    character = Observation("property", "client", {"path": "@player", "name": "Character"})
    deadline = asyncio.get_running_loop().time() + READY_SECONDS
    while True:
        seen = await observe(session, studio_id, character)
        if seen.read and seen.value is not ABSENT:
            return ""
        if asyncio.get_running_loop().time() >= deadline:
            return f"the session's player had no character on the client within {READY_SECONDS:g}s"
        await asyncio.sleep(POLL_SECONDS)


async def _do(
    session: StudioMcpSession, studio_id: str, action: Action, entry: dict[str, Any]
) -> bool | None:
    """Do one action. ``wait_until`` answers whether it was met; the others answer ``None``, or
    raise :class:`ActionFailed`."""
    args = action.arguments
    if action.action == "click_gui":
        path = args["path"]
        visible = await observe(
            session,
            studio_id,
            Observation("gui_state", "client", {"path": path, "state": "visible"}),
        )
        if not visible.read or visible.value is not True:
            raise ActionFailed(f"{path} isn't a visible GUI object ({why_not(visible)})")
        await _input(session, studio_id, "user_mouse_input", {"actions": [
            {"action": "moveTo", "instance_path": _studio_path(path)},
            {"action": "wait", "wait_time_ms": 200},
            {"action": "mouseButtonDown", "mouse_button": "left"},
            {"action": "wait", "wait_time_ms": 100},
            {"action": "mouseButtonUp", "mouse_button": "left"},
        ]})  # fmt: skip
        return None
    if action.action == "hold_key":
        held_ms = int(args["seconds"] * 1000)
        waits = [{"action": "wait", "wait_time_ms": min(10_000, held_ms - start)}
                 for start in range(0, held_ms, 10_000)]  # fmt: skip
        await _input(session, studio_id, "user_keyboard_input", {"actions": [
            {"action": "keyDown", "key_code": args["key"]}, *waits,
            {"action": "keyUp", "key_code": args["key"]},
        ]})  # fmt: skip
        return None
    if action.action == "move_to":
        x, y, z = args["point"]
        await _input(session, studio_id, "character_navigation", {"x": x, "y": y, "z": z})
        arrived = await _until(
            session,
            studio_id,
            Observation(
                "property",
                "client",
                {"path": "@player.Character.HumanoidRootPart", "name": "Position"},
            ),
            lambda value: _within(value, (x, y, z)),
            args["deadline_s"],
        )
        entry["arrived"] = arrived
        if not arrived:
            raise ActionFailed(
                f"the character didn't reach {list(args['point'])} within {args['deadline_s']:g}s"
            )
        return None
    if action.action in ("move_to_instance", "move_until"):
        await _move_to_instance(session, studio_id, action, entry)
        return None
    if action.action == "wait_until":
        spec = args["observe"]
        observation = Observation(
            spec["kind"],
            spec["context"],
            {k: v for k, v in spec.items() if k not in ("kind", "context")},
        )
        expect = Expectation(ExpectOp(args["expect"]["op"]), args["expect"].get("value"))
        met = await _until(
            session,
            studio_id,
            observation,
            lambda value: expectation_met(expect, value),
            args["deadline_s"],
        )
        entry["met"] = met
        return met
    raise ActionFailed(f"the harness runs no action {action.action!r}")  # read declarations can't


async def _guarded_action(
    session: StudioMcpSession,
    studio_id: str,
    action: Any,
    entry: dict[str, Any],
    timed: Callable[[str, float], None] | None,
    clock: Callable[[], float],
    before_input: Callable[[str], Awaitable[None]] | None,
    after_input: Callable[[str], Awaitable[None]] | None,
):
    """One action, with R5.37's reads around it when it is an input action. What a read raises
    is raised before the action is sent, or as soon as a held key ends."""
    if action.action in STUDIO_INPUT_ACTIONS and before_input is not None:
        await before_input(action.action)
    met = await _timed(session, studio_id, action, entry, timed, clock)
    if action.action == "hold_key" and after_input is not None:
        await after_input(action.action)
    return met


async def _timed(
    session: StudioMcpSession,
    studio_id: str,
    action: Any,
    entry: dict[str, Any],
    timed: Callable[[str, float], None] | None,
    clock: Callable[[], float],
):
    """``_do``, with how long the action took told to ``timed``, whether it held or raised."""
    began = clock()
    try:
        return await _do(session, studio_id, action, entry)
    finally:
        if timed is not None:
            timed(action.action, clock() - began)


async def _until(
    session: StudioMcpSession, studio_id: str, observation: Observation, met, seconds: float
) -> bool:
    """Poll ``observation`` until ``met`` holds of its value, or ``seconds`` pass. An observation
    that can't be read fails the action rather than waiting it out."""
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        seen = await observe(session, studio_id, observation)
        if not seen.read:
            raise ActionFailed(
                f"{observation.arguments.get('path')} can't be observed ({why_not(seen)})"
            )
        if met(seen.value):
            return True
        if asyncio.get_running_loop().time() >= deadline:
            return False
        await asyncio.sleep(POLL_SECONDS)


async def _input(session: StudioMcpSession, studio_id: str, tool: str, arguments: dict) -> None:
    answer = await session.call(
        tool, {"studio_id": studio_id, "datamodel_type": "Client", **arguments}
    )
    if answer.strip() != STUDIO_INPUT_DONE:
        raise ActionFailed(f"{tool} answered {answer!r:.200}")


def _studio_path(path: str) -> str:
    """A vocabulary path as Studio's input tools take it: ``@player`` is their ``LocalPlayer``,
    and a service path starts at ``game``."""
    if path == "@player" or path.startswith("@player."):
        return "LocalPlayer" + path[len("@player") :]
    return path if path.startswith("game.") else f"game.{path}"


#: Where the character stands, as the vocabulary reads it.
_ROOT = Observation(
    "property", "client", {"path": "@player.Character.HumanoidRootPart", "name": "Position"}
)


async def _move_to_instance(
    session: StudioMcpSession, studio_id: str, action: Action, entry: dict[str, Any]
) -> None:
    """SIP-0117 R5.40 (#3330): walk the character to a named instance. ``move_to_instance``
    arrives when the character is within ``tolerance`` studs of it in three dimensions;
    ``move_until`` arrives when its declared reading holds, for a target behind a gameplay
    transition (a teleport that freezes the character), which is waited out by that reading and
    never by a fixed sleep. The play log records the target, its position and the arrival; one
    that doesn't arrive fails the setup naming the target."""
    args = action.arguments
    path = args["path"]
    target = await _position_of(session, studio_id, path)
    entry["target"] = path
    if action.action == "move_until":
        # A reading that already holds can't show the arrival: the move would pass without the
        # transition it's meant to prove (the Spark's review).
        spec = args["observe"]
        reading = Observation(
            spec["kind"],
            spec["context"],
            {k: v for k, v in spec.items() if k not in ("kind", "context")},
        )
        expect = Expectation(ExpectOp(args["expect"]["op"]), args["expect"].get("value"))
        before = await observe(session, studio_id, reading)
        entry["held_at_start"] = bool(before.read and expectation_met(expect, before.value))
        if entry["held_at_start"]:
            raise ActionFailed(
                f"the arrival reading for {path} ({spec['kind']} {spec.get('path')} "
                f"{_expected(expect)}) held before the walk, so it can't show the arrival"
            )
    entry["target_position"] = [round(c, 3) for c in target]
    await _input(session, studio_id, "character_navigation", dict(zip("xyz", target, strict=True)))
    if action.action == "move_to_instance":
        tolerance = float(args["tolerance"])
        loop = asyncio.get_running_loop()
        deadline = loop.time() + float(args["deadline_s"])
        asked_again: list[dict[str, Any]] = []
        while True:
            arrived, stalled, ended = await _walk(
                session, studio_id, target, tolerance, max(0.0, deadline - loop.time())
            )
            if arrived or not stalled or len(asked_again) >= WALK_ASKED_AGAIN:
                break
            # #3508: the navigation gave up short of the target. It's asked again from where the
            # character stands, inside the walk's one deadline, and each ask is recorded.
            asked_again.append(
                {"from": _shown(ended), "distance": round(_distance(ended, target), 3)}
            )
            await _input(
                session, studio_id, "character_navigation", dict(zip("xyz", target, strict=True))
            )
        distance = _distance(ended, target)
        entry.update(arrived=arrived, ended_at=_shown(ended), distance=round(distance, 3))
        if asked_again:
            entry["asked_again"] = asked_again
        if stalled:
            entry["stopped_short"] = True
        if not arrived:
            again = (
                f", after asking again {len(asked_again)} time{'' if len(asked_again) == 1 else 's'}"
                if asked_again
                else ""
            )
            how = (
                f"it stopped short, {distance:.1f} studs from it, and stood still{again}"
                if stalled
                else f"it was {distance:.1f} studs from it at the deadline{again}"
            )
            raise ActionFailed(
                f"the character didn't reach {path} within {tolerance:g} studs in "
                f"{args['deadline_s']:g}s: {how}"
            )
        return None
    spec = args["observe"]
    reading = Observation(
        spec["kind"],
        spec["context"],
        {k: v for k, v in spec.items() if k not in ("kind", "context")},
    )
    expect = Expectation(ExpectOp(args["expect"]["op"]), args["expect"].get("value"))
    met = await _until(
        session, studio_id, reading, lambda value: expectation_met(expect, value),
        args["deadline_s"],
    )  # fmt: skip
    entry["arrived"] = met
    if met:
        # Where the reading first held: a teleport's evidence, told apart from walking into it.
        where = await observe(session, studio_id, _ROOT)
        entry["position_when_met"] = _shown(where.value) if where.read else why_not(where)
    if not met:
        raise ActionFailed(
            f"the character was walked to {path}, and its arrival reading ({spec['kind']} "
            f"{spec.get('path')} {_expected(expect)}) didn't hold within {args['deadline_s']:g}s"
        )
    return None


#: How long the character may stand still short of its target before the walk reads as stopped,
#: and how far it may drift and still be standing still (physics jitter, the Spark's review).
STALL_SECONDS = 3.0
STILL_STUDS = 0.1
#: How many times a walk that stopped short is asked again from where it stands, inside its own
#: deadline, before it fails (#3508). On 2026-12-08 one target was reached in four walks of six
#: from the same setup; the two others stood still short of it.
WALK_ASKED_AGAIN = 2


async def _walk(
    session: StudioMcpSession,
    studio_id: str,
    target: tuple[float, float, float],
    tolerance: float,
    seconds: float,
) -> tuple[bool, bool, Any]:
    """Poll the character until it's within ``tolerance`` of ``target``, the deadline passes, or
    it stands still short of it for ``STALL_SECONDS`` (the navigation gave up: a blocked path, or
    the engine's own move timeout). Answers (arrived, stopped short, where it ended)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    last, still_since = None, loop.time()
    while True:
        seen = await observe(session, studio_id, _ROOT)
        if not seen.read:
            raise ActionFailed(f"the character can't be observed ({why_not(seen)})")
        if _distance(seen.value, target) <= tolerance:
            return True, False, seen.value
        if last is None or _distance(seen.value, _point(last) or target) > STILL_STUDS:
            # Motion under STILL_STUDS is physics jitter, read as standing still.
            last, still_since = seen.value, loop.time()
        elif loop.time() - still_since >= STALL_SECONDS:
            return False, True, seen.value
        if loop.time() >= deadline:
            return False, False, seen.value
        await asyncio.sleep(POLL_SECONDS)


async def _position_of(
    session: StudioMcpSession, studio_id: str, path: str
) -> tuple[float, float, float]:
    """A named instance's position: a part's ``Position``, or a model's ``WorldPivot``. Raises
    :class:`ActionFailed` naming why it has none: absent under both is an instance that isn't
    there; read under neither is one with no position."""
    absent = 0
    for name in ("Position", "WorldPivot"):
        seen = await observe(
            session, studio_id, Observation("property", "client", {"path": path, "name": name})
        )
        if not seen.read:
            continue
        if seen.value is ABSENT:
            absent += 1
            continue
        point = _point(seen.value)
        if point is not None:
            return point
    if absent == 2:
        raise ActionFailed(f"{path} isn't there to walk to")
    raise ActionFailed(f"{path} has no position to walk to (no Position or WorldPivot)")


#: A CFrame read as text: its position, then the nine numbers of its rotation (a model's pivot).
_CFRAME = re.compile(rf"^\s*({_NUMBER}),\s*({_NUMBER}),\s*({_NUMBER})(?:,\s*{_NUMBER}){{9}}\s*$")


def _point(value: Any) -> tuple[float, float, float] | None:
    """A position read as text (``x, y, z``), or a CFrame's position."""
    text = value if isinstance(value, str) else ""
    match = _POSITION.match(text) or _CFRAME.match(text)
    if match is None:
        return None
    x, y, z = (float(g) for g in match.groups())
    return (x, y, z)


def _distance(value: Any, point: tuple[float, float, float]) -> float:
    at = _point(value)
    return math.inf if at is None else math.dist(at, point)


def _within(value: Any, point: tuple[float, float, float]) -> bool:
    match = _POSITION.match(value) if isinstance(value, str) else None
    if match is None:
        return False
    return math.dist([float(g) for g in match.groups()], point) <= ARRIVED_STUDS


def why_not(seen: Observed) -> str:
    if not seen.read:
        return seen.unsupported or seen.unreadable or seen.wrong_context
    return "absent" if seen.value is ABSENT else f"it reads {_shown(seen.value)}"


def _shown(value: Any) -> str:
    return repr(ABSENT) if value is ABSENT else json.dumps(value)


def _expected(expect: Expectation) -> str:
    if expect.op in COMPARISONS:
        # R5.41: the op, the reading it compares with, and a changed_by's band and numbering.
        text = f"{expect.op.value} from {expect.reading!r}"
        if expect.band is not None:
            lo, hi = expect.band
            text += f" by [{lo:g}, {hi:g}]{' a second' if expect.per_second else ''}"
        return text + (f" as {expect.numbering}" if expect.numbering else "")
    return expect.op.value if expect.value is None else f"{expect.op.value} {_shown(expect.value)}"
