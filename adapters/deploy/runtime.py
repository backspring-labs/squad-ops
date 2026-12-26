"""The runtime API, as the deploy service calls it (SIP-0119 §3.3, §3.5, §6.2)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

import httpx

from squadops.deploy.models import Caller
from squadops.deploy.readings import HoldAnswer, RuntimeDeploy
from squadops.ports.deploy import DeployHostError, RuntimeUnreachable

_TIMEOUT_S = 10.0
#: A token is asked for again when this little of its life is left.
_EARLY_S = 30.0


class RuntimeClient:
    """The service's own client on the runtime: it holds ``box:deploy`` and nothing else."""

    def __init__(
        self,
        *,
        base_url: str,
        token_url: str,
        client_id: str,
        client_secret: Callable[[], str],
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(timeout=_TIMEOUT_S, transport=transport)
        self._base, self._token_url = base_url.rstrip("/"), token_url
        self._client_id, self._client_secret = client_id, client_secret
        self._token: tuple[str, float] | None = None

    def _bearer(self) -> str:
        if self._token is None or self._token[1] < time.monotonic():
            try:
                answer = self._http.post(
                    self._token_url,
                    data={
                        "grant_type": "client_credentials",
                        "client_id": self._client_id,
                        "client_secret": self._client_secret(),
                    },
                )
            except httpx.HTTPError as failure:
                raise RuntimeUnreachable(
                    f"the realm gave the service no token: {type(failure).__name__}"
                ) from None
            if answer.status_code != 200:
                raise RuntimeUnreachable(
                    f"the realm gave the service no token: it answered {answer.status_code}"
                )
            body = answer.json()
            until = time.monotonic() + body["expires_in"] - _EARLY_S
            self._token = (body["access_token"], until)
        return self._token[0]

    def _get(self, path: str) -> Any:
        try:
            answer = self._http.get(self._base + path)
        except httpx.HTTPError as failure:
            raise RuntimeUnreachable(
                f"the runtime doesn't answer: {type(failure).__name__}"
            ) from None
        return self._read(answer, path)

    def _post(self, path: str, body: Mapping[str, Any]) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._bearer()}"}
        try:
            return self._http.post(self._base + path, json=dict(body), headers=headers)
        except httpx.HTTPError as failure:
            raise RuntimeUnreachable(
                f"the runtime doesn't answer: {type(failure).__name__}"
            ) from None

    @staticmethod
    def _read(answer: httpx.Response, path: str) -> Any:
        if answer.status_code >= 500:
            raise RuntimeUnreachable(f"the runtime answered {answer.status_code} on {path}")
        if answer.status_code >= 400:
            raise DeployHostError(f"the runtime refused {path}: {answer.status_code}")
        return answer.json()

    def _hold(self, path: str, body: Mapping[str, Any]) -> HoldAnswer:
        """The key is made for each request: every one asks for what is so now, and asking twice
        is a move."""
        answer = self._post(path, {**body, "idempotency_key": uuid.uuid4().hex})
        if answer.status_code == 409:
            details = answer.json()["detail"]["error"]["details"] or {}
            return HoldAnswer(False, details.get("refusal"), tuple(details.get("reasons") or ()))
        self._read(answer, path)
        return HoldAnswer(True)

    def take_hold(
        self, record_id: str, *, overdue_at: datetime, reason: str, supersedes: str | None
    ) -> HoldAnswer:
        return self._hold(
            "/api/v1/box/deploy-hold",
            {
                "deploy_id": record_id,
                "overdue_at": overdue_at.isoformat(),
                "reason": reason,
                "supersedes": supersedes,
            },
        )

    def release_hold(self, record_id: str, *, reason: str) -> HoldAnswer:
        body = {"deploy_id": record_id, "reason": reason}
        return self._hold("/api/v1/box/deploy-hold/release", body)

    def deploy(self) -> RuntimeDeploy:
        body = self._get("/health/deploy")
        hold = body.get("hold") or {}
        return RuntimeDeploy(body.get("deploy_id"), body.get("revision"), hold.get("deploy_id"))

    def agent_revisions(self) -> dict[str, str | None]:
        return {a["agent_id"]: a.get("revision") for a in self._get("/health/agents")}

    def tell_verification(
        self, runtime_deploy_id: str, *, record_id: str, result: str, by: Caller, at: datetime
    ) -> None:
        path = f"/api/v1/deploy-records/{runtime_deploy_id}/verifications"
        answer = self._post(
            path,
            {
                "result": result,
                "verifier": by.name,
                "verifier_role": by.role,
                "verified_at": at.isoformat(),
                "record": record_id,
                # One verification of one record: telling it twice tells it once, and a later
                # reading that says the same is another.
                "idempotency_key": f"{record_id}-{result}-{at.timestamp():.6f}",
            },
        )
        self._read(answer, path)
