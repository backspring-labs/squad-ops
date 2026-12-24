"""The sandbox client while its service is away (#3803), against the real service over ASGI.

What bugs would these catch? A finished build discarded, and its run recorded as the squad's failure,
because the service restarted during a check. A patch asked twice, which the service refuses, so a
change that was applied reads as one built on a stale tree. A person's request left hanging for
fifteen minutes. A refusal of the work read as the deploy's fault, so a Campaign tries it again.
"""

from __future__ import annotations

import httpx
import pytest

from adapters.sandbox.factory import create_scenario_runner
from adapters.sandbox.http_client import HttpExecutionSandbox, SandboxServiceError
from squadops.config.schema import SandboxClientConfig
from squadops.core import absence
from squadops.ports.sandbox import SandboxFault, SandboxRequestCut, SandboxUnreachable
from squadops.sandbox.api import create_app
from squadops.sandbox.evidence import OperationEvidenceJournal
from squadops.sandbox.service import SandboxService
from squadops.sandbox.workspace import WorkspaceStore
from squadops.scenarios.runner import RunnerNotReached, RunnerUnavailable

REFUSED, GONE, LATE = (
    httpx.ConnectError("refused"),
    httpx.RemoteProtocolError("gone"),
    httpx.ReadTimeout("late"),
)
_DONE = "carried out"  # and then the connection is lost


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(absence, "ASK_AGAIN_SECONDS", 0.001)
    monkeypatch.setattr("adapters.sandbox.http_client.GIVE_UP_SECONDS", 0.05)


class _Wire(httpx.AsyncBaseTransport):
    """Each request in turn meets the next of ``meets``: an error, a status, ``_DONE``, or, once
    they are spent, the service."""

    def __init__(self, app, *meets) -> None:
        self.meets, self.asked = list(meets), 0
        self.service = httpx.ASGITransport(app=app)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.asked += 1
        met = self.meets.pop(0) if self.meets else None
        if isinstance(met, Exception):
            raise met
        if isinstance(met, int):
            return httpx.Response(met, text="said so", request=request)
        response = await self.service.handle_async_request(request)
        if met == _DONE:
            raise GONE
        return response


def _client(tmp_path, *meets, waits: bool = True) -> tuple[HttpExecutionSandbox, _Wire]:
    root = tmp_path / "cycles"
    app = create_app(
        SandboxService(store=WorkspaceStore(root), journal=OperationEvidenceJournal(root)),
        service_token="t",
    )
    wire = _Wire(app, *meets)
    return HttpExecutionSandbox(
        base_url="http://sandbox",
        service_token="t",
        http_client_factory=lambda: httpx.AsyncClient(transport=wire),
        waits=waits,
    ), wire


async def _seeded(sandbox):
    return await sandbox.seed_workspace("cyc_1", {"a.py": "a = 1\n"}, created_at="2026-12-24")


_OPERATIONS = {
    "seed": lambda s, r: _seeded(s),
    "release": lambda s, r: s.release_workspace("cyc_1"),
    "read": lambda s, r: s.read_workspace_revision(r),
    "command": lambda s, r: s.run_declared_command(revision=r, command=("true",)),
}


@pytest.mark.parametrize("operation", _OPERATIONS)
async def test_a_request_the_service_took_with_it_is_asked_again_and_changes_nothing(
    tmp_path, operation
):
    """Each was carried out, and its answer lost, by a service that then stayed away for a while."""
    sandbox, wire = _client(tmp_path)
    revision = await _seeded(sandbox)
    once = await _OPERATIONS[operation](sandbox, revision)
    if operation == "release":
        await _seeded(sandbox)
    wire.meets, wire.asked = [_DONE, REFUSED, REFUSED], 0

    again = await _OPERATIONS[operation](sandbox, revision)

    assert again == once
    assert wire.asked == 4


async def test_a_patch_waits_for_an_absent_service_and_one_cut_off_is_never_asked_again(tmp_path):
    sandbox, wire = _client(tmp_path)
    base = await _seeded(sandbox)
    wire.meets = [REFUSED]
    patched = await sandbox.apply_workspace_patch(base=base, files={"a.py": "a = 2\n"})
    head = (await sandbox.read_workspace_revision(base.__class__(patched.new_revision_id, "cyc_1", "agent_patch"))).revision  # fmt: skip
    wire.meets, wire.asked = [_DONE], 0

    with pytest.raises(SandboxRequestCut, match="request in hand: RemoteProtocolError: gone"):
        await sandbox.apply_workspace_patch(base=head, files={"a.py": "a = 3\n"})

    assert wire.asked == 1


async def test_a_service_that_stays_away_is_said_so_and_the_clean_up_asks_once(tmp_path):
    """The clean-up after a failed delivery would wait the whole time again."""
    sandbox, wire = _client(tmp_path, *[REFUSED] * 1000)
    with pytest.raises(SandboxUnreachable, match=r"ConnectError: refused, away for \d+ s"):
        await _seeded(sandbox)
    wire.asked = 0

    with pytest.raises(SandboxUnreachable):
        await sandbox.release_workspace("cyc_1")
    assert wire.asked == 1

    wire.meets = []
    await sandbox.release_workspace("cyc_1")  # back: from here a request waits again
    wire.meets, wire.asked = [REFUSED, REFUSED], 0
    await sandbox.release_workspace("cyc_1")
    assert wire.asked == 3


@pytest.mark.parametrize(
    ("met", "raised"),
    [
        (REFUSED, SandboxUnreachable),
        (httpx.ConnectTimeout(""), SandboxUnreachable),
        (GONE, SandboxRequestCut),
        (LATE, SandboxFault),
    ],
    ids=lambda v: type(v).__name__ if isinstance(v, Exception) else v.__name__,
)
async def test_a_persons_request_is_told_at_once(tmp_path, met, raised):
    sandbox, wire = _client(tmp_path, met, waits=False)

    with pytest.raises(SandboxFault) as told:
        await _seeded(sandbox)

    assert type(told.value) is raised
    assert type(met).__name__ in str(told.value)
    assert wire.asked == 1


async def test_a_service_that_gives_no_answer_in_time_is_not_asked_again(tmp_path):
    """It holds the request, and a check may run for minutes: asked again, it would run beside."""
    sandbox, wire = _client(tmp_path, LATE)

    with pytest.raises(SandboxFault, match="didn't answer in time") as told:
        await _seeded(sandbox)

    assert not isinstance(told.value, (SandboxUnreachable, SandboxRequestCut))
    assert wire.asked == 1


@pytest.mark.parametrize(
    ("status", "the_deploys"),
    [(500, True), (502, True), (401, True), (400, False), (404, False), (409, False)],
)
async def test_the_services_own_failure_is_told_from_its_refusal_of_the_work(
    tmp_path, status, the_deploys
):
    """401 is the runtime's own token refused, as after a rotation that reached one side."""
    sandbox, wire = _client(tmp_path, status)

    with pytest.raises(SandboxServiceError, match=str(status)) as told:
        await _seeded(sandbox)

    assert isinstance(told.value, SandboxFault) is the_deploys
    assert wire.asked == 1


@pytest.mark.parametrize(
    ("meets", "asked", "raised", "kind"),
    [
        ([REFUSED] * 1000, None, RunnerNotReached, "sandbox_away"),
        ([GONE, GONE], 2, RunnerNotReached, "sandbox_request_cut"),
        ([LATE], 1, RunnerNotReached, "sandbox_failed"),
        ([500], 1, RunnerNotReached, "sandbox_failed"),
        ([], 1, RunnerUnavailable, None),
    ],
    ids=["away", "cut twice", "late", "failed", "a service with no runner"],
)
async def test_an_evaluation_tells_a_runner_it_couldnt_ask_from_none(
    tmp_path, monkeypatch, meets, asked, raised, kind
):
    """Entered at the runtime's own factory. An evaluation reads each as no runner, and only one it
    couldn't ask ends a run, as the sandbox's fault: the executor knows no scenario runner."""
    _, wire = _client(tmp_path, *meets)
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kw: real(transport=wire))
    runner = create_scenario_runner(
        SandboxClientConfig(provider="http", service_url="http://sandbox", service_token="t")
    )

    with pytest.raises(RunnerUnavailable) as told:
        await runner.evaluate_tree(
            tree={"a.py": "a = 1\n"}, tree_identity="c" * 64, executable=(), stack=None,
            declared=None, scenarios=[], environment={}, pages=(),
        )  # fmt: skip

    assert isinstance(told.value, raised)
    assert isinstance(told.value, SandboxFault) is (kind is not None)
    assert getattr(told.value, "kind", None) == kind
    assert asked is None or wire.asked == asked
