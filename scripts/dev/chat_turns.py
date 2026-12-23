#!/usr/bin/env python3
"""Ask an agent that takes messages one short question every half hour, and list how long each
answer took (#3540).

A long Campaign holds the engine for hours. This reads what a person who asks something in the middle
of it gets: whether they're answered, and when. Start it before the window, detached, from the
deploy's own checkout, and read its file when the window ends::

    setsid nohup python scripts/dev/chat_turns.py --agent <agent> --hours 12 --out <file> > <a log> 2>&1 &
    python scripts/dev/chat_turns.py --read <file>

Each turn opens a session of its own, so all are the same size and their times compare. The file holds
one line for each: when it was asked, the seconds to its first text and to its end, what was said, and
why it wasn't answered when it wasn't.

- **A turn that finds the runtime down is asked again** until it answers, and its line says how long
  that took (``runtime_down_s``): an exercise restarts the runtime on purpose.
- **Nothing else is asked again.** Somebody who got no answer got none, whatever a second try says.

It signs in for each turn as the verification driver's user (``SQUADOPS_DRIVER_USER``), and keeps that
sign-in to itself: the CLI's own may be somebody else's.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checkouts import main_checkout  # noqa: E402
from verification_set_driver import login  # noqa: E402

from squadops.cli.auth import load_cached_token  # noqa: E402
from squadops.cli.config import load_config  # noqa: E402

SQUADOPS = main_checkout(Path(__file__).resolve().parents[2]) / ".venv" / "bin" / "squadops"
QUESTION = "In one sentence, what can you help me with?"
#: The longest silence a turn waits through, before its first text or between two pieces of it.
SILENCE_S = 600
#: How long a turn goes on asking a runtime that is down, and how often.
DOWN_S, AGAIN_S = 900, 5
#: How much of an answer the file keeps: enough to see that it is one.
KEPT = 400
#: What a proxy answers for a runtime that isn't there.
_NOT_THERE = frozenset({502, 503, 504})


def _client() -> httpx.Client:
    return httpx.Client(base_url=load_config().base_url, timeout=httpx.Timeout(30, read=SILENCE_S))


def _signed_in() -> dict[str, str]:
    """The header of a fresh sign-in, kept in a folder of its own (``XDG_CONFIG_HOME``, below)."""
    login(str(SQUADOPS))
    return {"Authorization": f"Bearer {load_cached_token().access_token}"}


def _events(reply: httpx.Response) -> Iterator[dict]:
    for line in reply.iter_lines():
        if line.startswith("data:"):
            yield json.loads(line.removeprefix("data:"))


def ask(client: httpx.Client, agent: str) -> tuple[dict, bool]:
    """One try: what came of it, and whether the runtime was down.

    An answer is text and then the stream's own ``done``. A stream that ends any other way has said
    nothing a person can rely on."""
    begun = time.monotonic()
    text, first_text_s, session = "", None, None

    def left(why: str, *, answered: bool = False, down: bool = False) -> tuple[dict, bool]:
        return {
            "answered": answered,
            "first_text_s": first_text_s,
            "whole_s": round(time.monotonic() - begun, 1),
            "why": why,
            "text": text[:KEPT],
            "session": session,
        }, down

    try:
        headers = _signed_in()
        begun = time.monotonic()
        url, body = f"/api/v1/chat/{agent}", {"message": QUESTION}
        with client.stream("POST", url, json=body, headers=headers) as reply:
            session = reply.headers.get("x-session-id")
            if reply.status_code != httpx.codes.OK:
                reply.read()
                down = reply.status_code in _NOT_THERE
                return left(f"HTTP {reply.status_code}: {reply.text[:200]}", down=down)
            for event in _events(reply):
                if "error" in event:
                    return left(event["error"])
                if piece := event.get("text"):
                    if not text:
                        first_text_s = round(time.monotonic() - begun, 1)
                    text += piece
                if event.get("done") and text:
                    return left("", answered=True)
    except httpx.TimeoutException:
        return left(f"nothing came for {SILENCE_S} seconds")
    except httpx.TransportError as e:
        return left(f"the runtime went away: {type(e).__name__}", down=True)
    except (SystemExit, ValueError) as e:  # the driver's sign-in exits, by name, when it's refused
        return left(f"{type(e).__name__}: {str(e)[:200]}")
    return left("the stream ended with no answer")


def turn(client: httpx.Client, agent: str) -> dict:
    """One turn: asked, and asked again only while the runtime is down."""
    asked, begun = datetime.now(UTC), time.monotonic()
    down_s = 0.0
    while True:
        said, down = ask(client, agent)
        if not down or time.monotonic() - begun > DOWN_S:
            break
        time.sleep(AGAIN_S)
        down_s = round(time.monotonic() - begun, 1)
    return {"asked": f"{asked:%Y-%m-%dT%H:%M:%SZ}", "runtime_down_s": down_s, **said}


def reading(turns: Sequence[dict]) -> tuple[list[str], bool]:
    """The turns, one line each, with the answered ones' times, and whether every turn was answered."""
    lines = []
    for t in turns:
        got = (
            f"answered: first text after {t['first_text_s']} s, all of it after {t['whole_s']} s"
            if t["answered"]
            else f"NOT ANSWERED after {t['whole_s']} s: {t['why']}"
        )
        down = f" (the runtime was down for {t['runtime_down_s']} s first)"
        lines.append(f"{t['asked']}  {got}{down if t['runtime_down_s'] else ''}")
    answered = [t for t in turns if t["answered"]]
    lines.append(f"{len(answered)} of {len(turns)} turns answered")
    for what, key in (("the first text", "first_text_s"), ("the whole answer", "whole_s")):
        if times := [t[key] for t in answered]:
            lines.append(
                f"{what}: {statistics.median(times)} s at the median, {max(times)} s at most"
            )
    return lines, bool(turns) and len(answered) == len(turns)


def _takes_messages(client: httpx.Client, agent: str) -> None:
    """Refuse a mistyped agent now, and not twelve hours of turns later."""
    listed = client.get("/api/v1/agents/messaging", headers=_signed_in())
    if listed.status_code != httpx.codes.OK:
        raise SystemExit(
            f"the runtime answered HTTP {listed.status_code}. A 401 here is usually another realm's "
            "sign-in: run this from the deploy's checkout, whose .env names the realm"
        )
    ids = [a["agent_id"] for a in listed.json()]
    if agent not in ids:
        raise SystemExit(f"{agent!r} takes no messages here. These do: {', '.join(ids) or 'none'}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--read", type=Path, metavar="FILE", help="print the turns a file holds")
    parser.add_argument("--agent", help="an agent that takes messages")
    parser.add_argument("--hours", type=float, help="how long to go on for")
    parser.add_argument("--every-minutes", type=float, default=30)
    parser.add_argument("--out", type=Path, metavar="FILE", help="a line is added for each turn")
    args = parser.parse_args(argv)
    if args.read:
        turns = [json.loads(line) for line in args.read.read_text().splitlines()]
        lines, whole = reading(turns)
        print("\n".join(lines))
        return 0 if whole else 1
    if not (args.agent and args.hours and args.out):
        parser.error("name the agent, the hours and the file, or a file to --read")
    client = _client()
    with tempfile.TemporaryDirectory() as own:
        os.environ["XDG_CONFIG_HOME"] = own
        _takes_messages(client, args.agent)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        begun = time.monotonic()
        for number in range(max(1, int(args.hours * 60 / args.every_minutes))):
            time.sleep(max(0.0, begun + number * args.every_minutes * 60 - time.monotonic()))
            line = json.dumps(turn(client, args.agent))
            with args.out.open("a") as out:
                out.write(line + "\n")
            print(line, flush=True)
    return main(["--read", str(args.out)])


if __name__ == "__main__":
    sys.exit(main())
