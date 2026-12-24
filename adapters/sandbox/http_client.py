"""HTTP client adapter for the sandbox service (SIP-0102 — 102.1 slice d).

Implements ``ExecutionSandboxPort`` over the service's narrow API, so callers
(the 102.3 relocations) are transport-blind: same port, whether backed by the
NoOp default, an in-process service, or the remote service. Results are
rehydrated into their concrete semantic types via the journal's
``result_type`` tag.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

import httpx

from squadops.core.absence import GIVE_UP_SECONDS, Service, asked_through_an_absence
from squadops.ports.sandbox import (
    ExecutionSandboxPort,
    SandboxFault,
    SandboxRequestCut,
    SandboxUnreachable,
)
from squadops.ports.scenarios import ScenarioRunnerPort
from squadops.sandbox.models import (
    BuildResult,
    CommandResult,
    DiagnosticsResult,
    FileContent,
    InstallResult,
    OperationName,
    OperationResult,
    PatchResult,
    ProbeResult,
    RevisionContent,
    RevisionOrigin,
    StartResult,
    StopResult,
    TestRunResult,
    WorkspaceRevision,
    decode_binary,
    wire_files,
)
from squadops.scenarios.runner import (
    DeclaredStart,
    RouteRequest,
    RunnerNotReached,
    RunnerUnavailable,
    TreeEvaluation,
)

_RESULT_TYPES: dict[str, type[OperationResult]] = {
    cls.__name__: cls
    for cls in (
        InstallResult,
        BuildResult,
        TestRunResult,
        StartResult,
        StopResult,
        ProbeResult,
        PatchResult,
        DiagnosticsResult,
        CommandResult,
    )
}


#: What a request waits beyond the service's own bounds: the copy, the journal and the answer.
_MARGIN_SECONDS = 60.0

_SANDBOX = Service(
    name="sandbox",
    unreachable=SandboxUnreachable,
    cut=SandboxRequestCut,
    stayed_away=lambda said, waited: SandboxUnreachable(f"{said}, away for {waited:.0f} s"),
)


class SandboxServiceError(Exception):
    """The sandbox service rejected or failed a request."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"sandbox service returned {status_code}: {message}")
        self.status_code = status_code


class SandboxServiceFailed(SandboxServiceError, SandboxFault):
    """The service failed by itself (a 5xx), or refused the runtime's token (401): the deploy's
    fault, and no reading of what was asked (#3803)."""


class ScenarioRunnerNotReached(RunnerNotReached, SandboxFault):
    """One failure, read by two that don't know each other: an evaluation records that its runner
    wasn't reached, and a run ends on the sandbox's fault. The executor imports nothing of the
    held-out scenarios (SIP-0113 §4.1)."""

    def __init__(self, fault: SandboxFault) -> None:
        super().__init__(str(fault))
        self.kind = fault.kind


def _told(exc: Exception) -> str:
    """httpx gives some of its errors no text, and the name alone says which."""
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def _rehydrate(payload: dict) -> OperationResult:
    cls = _RESULT_TYPES.get(payload.get("result_type", ""))
    if cls is None:
        raise SandboxServiceError(200, f"unknown result_type: {payload.get('result_type')!r}")
    kwargs = {}
    for field in dataclasses.fields(cls):
        if field.name in payload:
            value = payload[field.name]
            # JSON turned the frozen models' tuples into lists; restore them.
            kwargs[field.name] = tuple(value) if isinstance(value, list) else value
    return cls(**kwargs)


class HttpExecutionSandbox(ExecutionSandboxPort):
    """Port implementation over the sandbox service HTTP API."""

    def __init__(
        self,
        *,
        base_url: str,
        service_token: str,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        command_timeout_seconds: float = 600.0,
        waits: bool = False,
    ) -> None:
        """``waits`` is for a caller that nobody waits on, a cycle or a Campaign's step: a request
        waits while the service is away, and one the service took with it is made again, once
        (#3803). A person's request is refused at once."""
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {service_token}"}
        self._http_client_factory = http_client_factory or (lambda: httpx.AsyncClient(timeout=30.0))
        self._command_timeout = command_timeout_seconds
        self._waits = waits
        #: A request waited its whole time out, and none has been answered since. The next ones,
        #: a failed delivery's clean-up among them, ask once.
        self._stayed_away = False

    async def _sent(
        self, method: str, path: str, *, again: bool = True, **request: Any
    ) -> httpx.Response:
        """The service's response, or :class:`SandboxFault` when there is none to read."""

        async def send() -> httpx.Response:
            try:
                async with self._http_client_factory() as client:
                    return await client.request(
                        method, f"{self._base_url}{path}", headers=self._headers, **request
                    )
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                raise SandboxUnreachable(f"the sandbox service is unreachable: {_told(e)}") from e
            except (httpx.NetworkError, httpx.RemoteProtocolError) as e:
                raise SandboxRequestCut(
                    f"the sandbox service went away with a request in hand: {_told(e)}"
                ) from e
            except httpx.TimeoutException as e:
                raise SandboxFault(f"the sandbox service didn't answer in time: {_told(e)}") from e

        if not self._waits:
            return await send()
        try:
            response, _ = await asked_through_an_absence(
                send,
                _SANDBOX,
                who=f"{method} {path}",
                patience=0.0 if self._stayed_away else GIVE_UP_SECONDS,
                again=again,
            )
        except SandboxUnreachable:
            self._stayed_away = True
            raise
        self._stayed_away = False
        return response

    async def _post(
        self, path: str, payload: dict, *, wait: float | None = None, again: bool = True
    ) -> dict:
        """``wait`` replaces the client's own bound for a request the service may take longer to
        answer, so the client never gives up before the service's own bound does (#2586).
        ``again`` is false for one that isn't safe to make twice."""
        # As the scenario runner's long call does: a dead service is still found at connect.
        timeout = httpx.USE_CLIENT_DEFAULT if wait is None else httpx.Timeout(wait, connect=10.0)
        return self._answer(
            await self._sent("POST", path, again=again, json=payload, timeout=timeout)
        )

    async def _get(self, path: str) -> dict:
        return self._answer(await self._sent("GET", path))

    async def _delete(self, path: str) -> None:
        response = await self._sent("DELETE", path)
        if response.status_code >= 400:
            self._answer(response)

    @staticmethod
    def _answer(response: httpx.Response) -> dict:
        if response.status_code >= 400:
            try:
                message = response.json()["error"]["message"]
            except (KeyError, ValueError):
                message = response.text
            deploys = response.status_code >= 500 or response.status_code == 401
            raise (SandboxServiceFailed if deploys else SandboxServiceError)(
                response.status_code, message
            )
        return response.json()

    async def _operate(
        self,
        revision: WorkspaceRevision,
        operation: str,
        params: dict,
        *,
        wait: float | None = None,
        again: bool = True,
    ) -> dict:
        return await self._post(
            f"/api/v1/workspaces/{revision.cycle_id}/operations",
            {"operation": operation, "revision": revision.to_dict(), "params": params},
            wait=wait,
            again=again,
        )

    # -- service-level workspace lifecycle -----------------------------------

    async def seed_workspace(
        self,
        cycle_id: str,
        files: Mapping[str, FileContent],
        *,
        origin: str = RevisionOrigin.SCAFFOLD_SEED,
        executable: Collection[str] = (),
        created_at: str | None = None,
    ) -> WorkspaceRevision:
        modes = {"executable": sorted(executable)} if executable else {}
        payload = await self._post(
            f"/api/v1/workspaces/{cycle_id}/seed",
            {**wire_files(files), **modes, "origin": origin, "created_at": created_at},
        )
        return WorkspaceRevision.from_dict(payload)

    async def release_workspace(self, cycle_id: str) -> None:
        await self._delete(f"/api/v1/workspaces/{cycle_id}")

    # -- typed operations -----------------------------------------------------

    async def read_workspace_revision(self, revision: WorkspaceRevision) -> RevisionContent:
        payload = await self._get(
            f"/api/v1/workspaces/{revision.cycle_id}/revisions/{revision.revision_id}"
        )
        text = payload.get("files", {})
        return RevisionContent(
            revision=WorkspaceRevision.from_dict(payload["revision"]),
            files={**text, **decode_binary(payload.get("binary_files", {}), alongside=text)},
            executable=frozenset(payload.get("executable", ())),
        )

    async def install_dependencies(self, *, revision: WorkspaceRevision) -> InstallResult:
        payload = await self._operate(revision, OperationName.INSTALL_DEPENDENCIES, {})
        return _rehydrate(payload)

    async def build_frontend(self, *, revision: WorkspaceRevision) -> BuildResult:
        payload = await self._operate(revision, OperationName.BUILD_FRONTEND, {})
        return _rehydrate(payload)

    async def run_backend_tests(self, *, revision: WorkspaceRevision) -> TestRunResult:
        payload = await self._operate(revision, OperationName.RUN_BACKEND_TESTS, {})
        return _rehydrate(payload)

    async def start_application(self, *, revision: WorkspaceRevision) -> StartResult:
        payload = await self._operate(revision, OperationName.START_APPLICATION, {})
        return _rehydrate(payload)

    async def stop_application(
        self, *, revision: WorkspaceRevision, cleanup_handle: str
    ) -> StopResult:
        payload = await self._operate(
            revision, OperationName.STOP_APPLICATION, {"cleanup_handle": cleanup_handle}
        )
        return _rehydrate(payload)

    async def probe_http_endpoint(
        self,
        *,
        revision: WorkspaceRevision,
        probe_id: str,
        method: str,
        path: str,
        expected_status: int | None = None,
    ) -> ProbeResult:
        payload = await self._operate(
            revision,
            OperationName.PROBE_HTTP_ENDPOINT,
            {
                "probe_id": probe_id,
                "method": method,
                "path": path,
                "expected_status": expected_status,
            },
        )
        return _rehydrate(payload)

    async def run_declared_command(
        self,
        *,
        revision: WorkspaceRevision,
        command: tuple[str, ...],
        working_dir: str = ".",
        setup: tuple[tuple[str, ...], ...] = (),
        timeout_seconds: float | None = None,
        findings_reader: str | None = None,
    ) -> CommandResult:
        # #2586: the service bounds each setup step and the command apart, so the request waits
        # for all of them, with one bound sent so both sides use the same.
        bound = self._command_timeout if timeout_seconds is None else timeout_seconds
        payload = await self._operate(
            revision,
            OperationName.RUN_DECLARED_COMMAND,
            {
                "command": list(command),
                "working_dir": working_dir,
                "setup": [list(step) for step in setup],
                "timeout_seconds": bound,
                "findings_reader": findings_reader,
            },
            wait=(len(setup) + 1) * bound + _MARGIN_SECONDS,
        )
        result = _rehydrate(payload)
        if not isinstance(result, CommandResult):
            raise SandboxServiceError(200, f"expected a CommandResult, got {type(result).__name__}")
        return result

    async def read_build_diagnostics(self, *, revision: WorkspaceRevision) -> DiagnosticsResult:
        payload = await self._operate(revision, OperationName.READ_BUILD_DIAGNOSTICS, {})
        return _rehydrate(payload)

    async def apply_workspace_patch(
        self,
        *,
        base: WorkspaceRevision,
        files: Mapping[str, FileContent | None],
        origin: str = RevisionOrigin.AGENT_PATCH,
    ) -> PatchResult:
        payload = await self._operate(
            base,
            OperationName.APPLY_WORKSPACE_PATCH,
            {**wire_files(files), "origin": origin},
            again=False,  # one that was applied has moved the tree, and is refused the second time
        )
        return _rehydrate(payload)


class HttpScenarioRunner(ScenarioRunnerPort):
    """SIP-0113's runner over the sandbox service's API (#2414). The runtime API calls it with the
    evaluated tree and the suite's scenarios, so the steps travel in the request, in memory. An
    evaluation installs, builds and starts the tree before any scenario runs, hence the long
    timeout. Only a cycle's acceptance and a Campaign's steps ask it, so it waits while the service
    is away, and an evaluation, which carries its whole tree, is safe to ask twice (#3803)."""

    def __init__(
        self,
        *,
        base_url: str,
        service_token: str,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._sandbox = HttpExecutionSandbox(
            base_url=base_url,
            service_token=service_token,
            http_client_factory=http_client_factory
            or (lambda: httpx.AsyncClient(timeout=httpx.Timeout(1800.0, connect=10.0))),
            waits=True,
        )

    async def evaluate_tree(
        self,
        *,
        tree: Mapping[str, bytes | str],
        tree_identity: str,
        executable: Collection[str],
        stack: str | None,
        declared: DeclaredStart | None,
        scenarios: Sequence[Mapping[str, Any]],
        environment: Mapping[str, str],
        pages: Sequence[str],
        seed: Any = None,
        routes: Sequence[RouteRequest] = (),
        lint_stack: str | None = None,
        lint_only: bool = False,
    ) -> TreeEvaluation:
        wire = wire_files(tree)
        try:
            payload = await self._post_evaluation(
                wire, tree_identity, executable, stack, declared, scenarios, environment, pages,
                seed, routes, lint_stack, lint_only,
            )  # fmt: skip
        except SandboxServiceError as e:
            if e.status_code == 503:
                raise RunnerUnavailable(str(e)) from e
            if isinstance(e, SandboxFault):
                raise ScenarioRunnerNotReached(e) from e
            raise
        except SandboxFault as e:
            raise ScenarioRunnerNotReached(e) from e
        return TreeEvaluation.from_dict(payload)

    async def _post_evaluation(
        self, wire, tree_identity, executable, stack, declared, scenarios, environment, pages, seed,
        routes, lint_stack, lint_only,
    ) -> dict:  # fmt: skip
        return await self._sandbox._post(
            "/api/v1/evaluations",
            {
                "tree": wire["files"],
                "binary_tree": wire.get("binary_files", {}),
                "executable": sorted(executable),
                "tree_identity": tree_identity,
                "stack": stack,
                "declared": declared.as_dict() if declared else None,
                "scenarios": [dict(s) for s in scenarios],
                "environment": dict(environment),
                "pages": list(pages),
                "seed": seed.as_dict() if seed is not None else None,
                "routes": [r.as_dict() for r in routes],
                # SIP-0113 §10l: the scaffold blueprint a declared product was made from, and
                # whether its lint alone is asked for (a product that can't be started).
                "lint_stack": lint_stack,
                "lint_only": lint_only,
            },
        )
