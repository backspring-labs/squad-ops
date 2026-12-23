"""The reading of ordinary chat beside a long Campaign (#3540): whether each turn was answered, and when.

A turn is answered when text came and the stream said ``done``. Everything else is a turn somebody
got no answer to, and only the runtime being down is worth asking again."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from squadops.api.routes.chat.routes import agents_router, router
from squadops.config.schema import ChatConfig

_SPEC = importlib.util.spec_from_file_location(
    "chat_turns", Path(__file__).resolve().parents[3] / "scripts" / "dev" / "chat_turns.py"
)
chat = importlib.util.module_from_spec(_SPEC)
sys.modules["chat_turns"] = chat
_SPEC.loader.exec_module(chat)


class Clock:
    """Time that passes only when the script waits, or when the stand-in runtime takes a while."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Pieces(httpx.SyncByteStream):
    """A reply that arrives as (seconds it took, line or the error that broke it)."""

    def __init__(self, clock, pieces):
        self.clock, self.pieces = clock, pieces

    def __iter__(self):
        for seconds, piece in self.pieces:
            self.clock.now += seconds
            if isinstance(piece, Exception):
                raise piece
            yield f"data: {json.dumps(piece)}\n\n".encode()


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(chat, "time", clock)
    monkeypatch.setattr(chat, "_signed_in", lambda: clock.sleep(SIGN_IN_S) or {})
    monkeypatch.setenv("XDG_CONFIG_HOME", "as it was")
    return clock


@pytest.fixture
def run(clock, monkeypatch, tmp_path):
    """Runs the script against a runtime that answers these tries in order, and reads its file."""

    def go(*tries, hours="0.5"):
        left = list(tries)

        def runtime(request):
            if request.url.path.endswith("/messaging"):
                return httpx.Response(200, json=[{"agent_id": "comms"}])
            assert json.loads(request.content) == {"message": chat.QUESTION}
            said = left.pop(0)
            if isinstance(said, Exception):
                raise said
            if isinstance(said, int):
                return httpx.Response(said, text="nobody home")
            return httpx.Response(200, stream=Pieces(clock, said))

        client = httpx.Client(transport=httpx.MockTransport(runtime), base_url="http://runtime")
        monkeypatch.setattr(chat, "_client", lambda: client)
        out = tmp_path / "a folder" / "turns.jsonl"
        code = chat.main(["--agent", "comms", "--hours", hours, "--out", str(out)])
        assert left == []
        return code, [json.loads(line) for line in out.read_text().splitlines()]

    return go


#: A sign-in takes a while too, and isn't part of an answer's time.
SIGN_IN_S = 2
ANSWER = [(4.0, {"text": "I can "}), (2.5, {"text": "help."}), (0.0, {"done": True})]


def test_a_turn_is_asked_each_half_hour_and_its_times_are_read(run, clock, capsys):
    """Bug caught: a schedule that drifts by each answer's length, a first text timed at the end, or
    the sign-in's seconds counted as the agent's."""
    slow = [(130.0, {"text": "Yes."}), (0.0, {"done": True})]
    begun = clock.now

    code, turns = run(ANSWER, slow, ANSWER, hours="1.5")

    assert code == 0
    assert [(t["first_text_s"], t["whole_s"], t["text"]) for t in turns] == [
        (4.0, 6.5, "I can help."),
        (130.0, 130.0, "Yes."),
        (4.0, 6.5, "I can help."),
    ]
    assert clock.now == begun + SIGN_IN_S + 2 * 1800 + SIGN_IN_S + 6.5
    assert "3 of 3 turns answered" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ([(1.0, {"error": "I couldn't."})], "I couldn't."),
        ([(1.0, {"text": "I ca"}), (0.5, {"error": "I couldn't."})], "I couldn't."),
        ([(1.0, {"done": True})], "the stream ended with no answer"),
        ([(1.0, {"text": "I ca"})], "the stream ended with no answer"),
        ([(600.0, httpx.ReadTimeout("quiet"))], "nothing came for 600 seconds"),
        (500, "HTTP 500: nobody home"),
    ],
    ids=["an error", "an error partway", "no text", "cut short", "silence", "refused"],
)
def test_a_turn_with_no_answer_is_one_and_isnt_asked_again(said, why, run, capsys):
    """Bug caught: a failed turn read as answered since some text came, or a second try that hides
    the first."""
    code, [turn] = run(said)

    assert (code, turn["answered"], turn["why"]) == (1, False, why)
    out = capsys.readouterr().out
    assert (
        "0 of 1 turns answered" in out and f"NOT ANSWERED after {turn['whole_s']} s: {why}" in out
    )


@pytest.mark.parametrize(
    "gone",
    [httpx.ConnectError("refused"), [(3.0, httpx.RemoteProtocolError("cut off"))], 503],
    ids=["it is down", "it goes down partway", "a proxy says so"],
)
def test_a_turn_that_finds_the_runtime_down_is_asked_again(gone, run):
    """Bug caught: the exercise's own restart counted as a person nobody answered; or the seconds it
    took read as the answer's."""
    code, [turn] = run(gone, httpx.ConnectError("refused"), ANSWER)

    assert (code, turn["answered"], turn["first_text_s"]) == (0, True, 4.0)
    assert 14 <= turn["runtime_down_s"] <= 17


def test_a_runtime_that_stays_down_ends_the_turn(run):
    """Bug caught: a turn that asks for ever, so no later one is asked."""
    tries = chat.DOWN_S // (chat.AGAIN_S + SIGN_IN_S) + 2

    code, [turn] = run(*[httpx.ConnectError("refused")] * tries)

    assert (code, turn["answered"]) == (1, False)
    assert turn["why"] == "the runtime went away: ConnectError"


def test_a_refused_sign_in_costs_one_turn_and_not_the_night(run, monkeypatch):
    """Bug caught: the driver's sign-in ends the program that calls it, so one failure at 02:00 would
    have been the last turn."""
    asked = []

    def signed_in():
        asked.append(1)
        if len(asked) == 2:  # the first is the check of the agent's name
            raise SystemExit("FAILED: login")
        return {}

    monkeypatch.setattr(chat, "_signed_in", signed_in)

    code, turns = run(ANSWER, hours="1")

    assert code == 1
    assert [(t["answered"], t["why"]) for t in turns] == [
        (False, "SystemExit: FAILED: login"),
        (True, ""),
    ]


@pytest.mark.parametrize(
    ("listed", "said"),
    [
        (httpx.Response(200, json=[{"agent_id": "comms"}]), "These do: comms"),
        (httpx.Response(401, json={}), "whose .env names the realm"),
    ],
    ids=["a mistyped agent", "another realm's sign-in"],
)
def test_what_can_never_be_answered_is_refused_before_the_night(
    listed, said, clock, monkeypatch, tmp_path
):
    client = httpx.Client(transport=httpx.MockTransport(lambda _: listed), base_url="http://r")
    monkeypatch.setattr(chat, "_client", lambda: client)

    with pytest.raises(SystemExit) as refused:
        chat.main(["--agent", "coms", "--hours", "12", "--out", str(tmp_path / "turns.jsonl")])

    assert said in str(refused.value)


def test_it_reads_what_the_runtimes_own_route_sends(clock, monkeypatch, tmp_path):
    """Wiring: the real chat route on one side and the script's entry point on the other, with an
    agent stood in for. Bug caught: an event renamed there, and every turn read as unanswered here."""

    async def reply(_url, _message, **_):
        yield "I can "
        yield "help."

    app = FastAPI()
    app.include_router(router)
    app.include_router(agents_router)
    agent = {"id": "comms", "display_name": "C", "description": "d", "a2a_port": 1, "a2a_host": "h"}
    app.state.config = SimpleNamespace(comms=SimpleNamespace(chat=ChatConfig()))
    app.state.chat_repo = AsyncMock(get_session_messages=AsyncMock(return_value=[]))
    app.state.chat_cache = None
    app.state.a2a_client = SimpleNamespace(send_message_stream=reply)
    app.state.all_agents = app.state.messaging_agents = {"comms": agent}
    monkeypatch.setattr(chat, "_client", lambda: TestClient(app))
    out = tmp_path / "turns.jsonl"

    assert chat.main(["--agent", "comms", "--hours", "0.5", "--out", str(out)]) == 0

    [turn] = [json.loads(line) for line in out.read_text().splitlines()]
    assert (turn["answered"], turn["text"], bool(turn["session"])) == (True, "I can help.", True)
