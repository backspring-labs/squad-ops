"""The engine's key file, read and switched (SIP-0109 §24fv; #3541).

A mistake here refuses the squad or lets a revoked key back in, so each rule is tried on the file.
"""

from __future__ import annotations

import pytest

from adapters.llm.engine_clients import TensorFoldClients, create_engine_clients
from squadops.ports.llm.engine_clients import EngineClientsError
from tests.unit.campaigns.fake_engine import KEY_FILE, OTHER, SQUAD, FakeEngine

pytestmark = [pytest.mark.domain_capabilities]


def _clients(path, url="http://unused") -> TensorFoldClients:
    return TensorFoldClients(url, SQUAD, path)


async def test_switching_changes_one_byte_of_each_line_and_back_leaves_the_file_as_it_was(tmp_path):
    """Bugs caught: a file written again whole, which refuses the squad for the moment it is half
    there; a new file put in its place, which the engine never sees; and the squad's own line
    switched off with the rest."""
    path = tmp_path / "keys"
    path.write_text(KEY_FILE.replace("squadops", " \tsquadops"))
    before, inode = path.read_bytes(), path.stat().st_ino

    assert await _clients(path).answer_only(("seer",)) == (3,)

    off = path.read_bytes()
    changed = [i for i, (a, b) in enumerate(zip(before, off, strict=True)) if a != b]
    assert [off[i : i + 7] for i in changed] == [b"#\tgull:"]
    assert await _clients(path).answer_only(("seer",)) == ()  # nothing left to change
    assert await _clients(path).answer_only(()) == (2,)
    assert await _clients(path).answer_only(None) == (2, 3)
    assert (path.read_bytes(), path.stat().st_ino) == (before, inode)


async def test_a_line_a_person_commented_out_is_never_switched_on_again(tmp_path):
    """Bug caught: a key somebody revoked let back in by the next sweep."""
    path = tmp_path / "keys"
    revoked = "#gone: k-1\n# gone: k-2\n# \tgone: k-3\n#gone\n##\tgone: k-4\n #\tgone: k-5\n"
    path.write_text(KEY_FILE + revoked)

    assert await _clients(path).answer_only(None) == ()
    assert path.read_text() == KEY_FILE + revoked
    assert [c.line for c in await _clients(path).clients()] == [1, 2, 3]


@pytest.mark.parametrize(
    ("line", "why"),
    [
        (b"gull k-3", "line 4 is neither a key nor a label and a key"),
        (b"gull: k\xff", "UnicodeDecodeError"),
    ],
    ids=["no-colon", "not-text"],
)
async def test_a_file_the_engine_has_closed_on_is_an_error_and_no_shorter_list(tmp_path, line, why):
    """Bug caught: the line passed over, so the squad is told that the others are switched off while
    the engine answers nobody."""
    path = tmp_path / "keys"
    path.write_bytes(KEY_FILE.encode() + line + b"\n")
    before = path.read_bytes()
    for ask in (_clients(path).clients(), _clients(path).answer_only(())):
        with pytest.raises(EngineClientsError) as failed:
            await ask
        assert why in str(failed.value)
        assert "k-" not in str(failed.value)
    assert path.read_bytes() == before


async def test_a_clients_key_is_the_one_the_engine_reads_however_its_line_is_spaced(tmp_path):
    """Bug caught: the squad's own line, with no space after its label, taken for another client's."""
    path = tmp_path / "keys"
    path.write_text(f"squadops:{SQUAD}\n \tgull:{OTHER}\n{'k-0' * 9}\n")
    held = await _clients(path).clients()
    assert [(c.line, c.label, c.own, c.on, c.switchable) for c in held] == [
        (1, "squadops", True, True, False),
        (2, "gull", False, True, True),
        (3, None, False, True, False),
    ]


async def test_a_file_changed_while_it_is_switched_is_left_alone(tmp_path):
    """Bug caught: the byte written where the line used to be, in the middle of another key."""
    path = tmp_path / "keys"
    path.write_text(KEY_FILE)
    clients = _clients(path)
    read = clients._lines
    moved = "# a person's own note\n" + KEY_FILE

    def then_a_person_edits():
        lines = read()
        path.write_text(moved)
        return lines

    clients._lines = then_a_person_edits
    with pytest.raises(EngineClientsError, match="changed while line 3"):
        await clients.answer_only(("seer",))
    assert path.read_text() == moved


async def test_the_counts_are_read_by_label_and_only_a_refused_key_is_a_refusal(tmp_path):
    """Bugs caught: the health route's replies, which need no key and are counted under the same
    name, read as refusals; the vLLM-named twin of a gauge counted twice; and a client's requests
    lost because one of them failed."""
    path = tmp_path / "keys"
    path.write_text(KEY_FILE)
    engine = FakeEngine(path)
    try:
        engine.in_flight, engine.generated = 2, 40
        engine.ask("k-nobody", "/health")
        engine.ask("k-nobody")
        engine.ask(OTHER)
        engine.replies[("gull", 400)] = 3
        clients = _clients(path, engine.url)

        counts = await clients.counts()

        assert counts.replies == {"gull": 4}
        assert (counts.refused, counts.in_flight, counts.generated) == (1, 2, 40)
        assert not await clients.refused(3)
        await clients.answer_only(())
        assert await clients.refused(3)
    finally:
        engine.close()


@pytest.mark.parametrize(
    ("ask", "why"),
    [
        (lambda c: c.counts(), "can't be reached"),
        (lambda c: c.refused(2), "can't be reached"),
        (lambda c: c.refused(9), "no longer has a client on line 9"),
    ],
    ids=["counts", "a-client", "a-line-that-went"],
)
async def test_what_cant_be_read_is_an_error_that_holds_no_key(tmp_path, ask, why):
    path = tmp_path / "keys"
    path.write_text(KEY_FILE)
    with pytest.raises(EngineClientsError, match=why) as failed:
        await ask(_clients(path, "http://127.0.0.1:1"))
    assert "k-" not in str(failed.value)


@pytest.mark.parametrize(
    ("provider", "key_file", "why"),
    [
        ("ollama", "k", "ollama"),
        ("vllm", "k", "vllm"),
        ("tensorfold", None, "SQUADOPS__LLM__CLIENTS_FILE"),
        ("tensorfold", "k", None),
    ],
)
def test_only_an_engine_with_a_key_per_client_and_its_file_can_be_reserved(
    tmp_path, provider, key_file, why
):
    made = create_engine_clients(
        provider,
        base_url="http://e",
        api_key="k",
        key_file=tmp_path / key_file if key_file else None,
    )
    assert made.unsupported is None if why is None else why in made.unsupported
