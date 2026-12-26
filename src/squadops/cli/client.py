"""
Synchronous httpx API client for the SquadOps CLI (SIP-0065 §6, D1, D10).

Thin wrapper with error-to-exit-code mapping. Accepts an optional injected
httpx.Client for testability (D10).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx

from squadops import __version__
from squadops.cli import exit_codes
from squadops.cli.config import (
    CLIConfig,
    load_config,
    renewed_cached_token,
    resolve_token,
    token_is_the_cached_one,
)


class CLIError(Exception):
    """CLI error with exit code for structured error reporting."""

    def __init__(self, message: str, exit_code: int, detail: dict | None = None):
        super().__init__(message)
        self.exit_code = exit_code
        self.detail = detail


def named_refusal(code: str | None, message: str | None) -> str:
    """``CODE: message``, as a refusal is printed: the code is what the pages that explain a refusal
    go by (#3764)."""
    return ": ".join(part for part in (code, message) if part)


class APIClient:
    """Synchronous API client for the SquadOps runtime-api.

    Args:
        config: CLI configuration.
        client: Optional injected httpx.Client (D10). If None, creates one.
        token_flag: Explicit --token flag value for D4 auth hierarchy.
        renew_token: What gives a new access token when the API refuses the one in use (#3546).
            Defaults to the cached token's refresh when the client resolved its token from the
            cache, and to nothing for a flag, an env var or an injected client.
    """

    def __init__(
        self,
        config: CLIConfig,
        client: httpx.Client | None = None,
        token_flag: str | None = None,
        renew_token: Callable[[], str | None] | None = None,
    ):
        self._config = config
        self._renew_token = renew_token
        if client is not None:
            self._client = client
        else:
            if renew_token is None and token_is_the_cached_one(config, token_flag):
                self._renew_token = renewed_cached_token
            headers = {"User-Agent": f"squadops-cli/{__version__}"}
            token = resolve_token(config, token_flag)
            if token:
                headers["Authorization"] = f"Bearer {token}"
            self._client = httpx.Client(
                base_url=config.base_url,
                timeout=config.timeout,
                verify=config.tls_verify,
                headers=headers,
            )

    def get(self, path: str, params: dict | None = None) -> dict:
        """Send GET request, return parsed JSON."""
        return self._request("GET", path, params=params)

    @property
    def long_timeout(self) -> int:
        """The bound for a request that runs work on the server before it answers (#2605)."""
        return self._config.long_timeout

    def post(self, path: str, json: dict | None = None, *, timeout: float | None = None) -> dict:
        """Send POST request with JSON body, return parsed JSON. ``timeout`` replaces the
        configured bound for this request alone (#2605)."""
        return self._request("POST", path, json=json, timeout=timeout)

    def put(self, path: str, json: dict | None = None) -> dict:
        """Send PUT request with JSON body, return parsed JSON."""
        return self._request("PUT", path, json=json)

    def delete(self, path: str) -> dict:
        """Send DELETE request, return parsed JSON."""
        return self._request("DELETE", path)

    def upload(self, path: str, file_path: Path, fields: dict) -> dict:
        """Send multipart POST with file upload."""
        try:

            def send() -> httpx.Response:
                with open(file_path, "rb") as f:
                    files = {"file": (file_path.name, f)}
                    return self._client.post(path, files=files, data=fields)

            response = self._send(send)
        except httpx.ConnectError:
            raise CLIError(
                f"Error: cannot reach {self._config.base_url} — connection refused",
                exit_codes.NETWORK_ERROR,
            ) from None
        except httpx.TimeoutException:
            raise CLIError(
                f"Error: request to {self._config.base_url} timed out after {self._config.timeout}s",
                exit_codes.NETWORK_ERROR,
            ) from None
        return self._handle_response(response)

    def send(self, path: str, content: bytes, *, media_type: str) -> dict:
        """POST a file as the body itself, and return parsed JSON. It may take as long as a request
        that runs work on the server (``long_timeout``)."""
        try:
            response = self._send(
                lambda: self._client.post(
                    path,
                    content=content,
                    headers={"Content-Type": media_type},
                    timeout=self._config.long_timeout,
                )
            )
        except httpx.ConnectError:
            raise CLIError(
                f"Error: cannot reach {self._config.base_url} — connection refused",
                exit_codes.NETWORK_ERROR,
            ) from None
        except httpx.TimeoutException:
            raise CLIError(
                self._timed_out(self._config.long_timeout, None), exit_codes.NETWORK_ERROR
            ) from None
        return self._handle_response(response)

    def download(self, path: str) -> tuple[bytes, str]:
        """Download binary content. Returns (content, filename)."""
        try:
            response = self._send(lambda: self._client.get(path))
        except httpx.ConnectError:
            raise CLIError(
                f"Error: cannot reach {self._config.base_url} — connection refused",
                exit_codes.NETWORK_ERROR,
            ) from None
        except httpx.TimeoutException:
            raise CLIError(
                f"Error: request to {self._config.base_url} timed out after {self._config.timeout}s",
                exit_codes.NETWORK_ERROR,
            ) from None
        if response.status_code >= 400:
            self._handle_error_status(response)
        # Extract filename from content-disposition or use fallback
        cd = response.headers.get("content-disposition", "")
        filename = "download"
        if "filename=" in cd:
            filename = cd.split("filename=")[-1].strip('"')
        return response.content, filename

    def close(self):
        """Close the underlying httpx client."""
        self._client.close()

    def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        json: dict | None = None,
        timeout: float | None = None,
    ) -> dict:
        """Core request method with error handling."""
        try:
            response = self._send(
                lambda: self._client.request(
                    method,
                    path,
                    params=params,
                    json=json,
                    timeout=httpx.USE_CLIENT_DEFAULT if timeout is None else timeout,
                )
            )
        except httpx.ConnectError:
            raise CLIError(
                f"Error: cannot reach {self._config.base_url} — connection refused",
                exit_codes.NETWORK_ERROR,
            ) from None
        except httpx.TimeoutException:
            raise CLIError(
                self._timed_out(self._config.timeout if timeout is None else timeout, json),
                exit_codes.NETWORK_ERROR,
            ) from None
        return self._handle_response(response)

    def _send(self, send: Callable[[], httpx.Response]) -> httpx.Response:
        """Send, and when the API refuses the token (a 401), renew it once and send again (#3546).

        An access token lasts minutes and a command can run longer: before this, a command that
        outlived its token ended "authentication failed" with a refresh token unused beside it.
        The API answers a 401 before the route runs, so the second send is the request's first.
        A token that can't be renewed leaves the 401 as the answer."""
        response = send()
        if response.status_code != 401 or self._renew_token is None:
            return response
        token = self._renew_token()
        if not token:
            return response
        self._client.headers["Authorization"] = f"Bearer {token}"
        return send()

    def _timed_out(self, bound: float, body: dict | None) -> str:
        """A timeout, said as what it is (#2605): the CLI stopped waiting, which isn't the server
        failing. A keyed request may still complete there, and resending its key replays it."""
        message = f"Error: request to {self._config.base_url} timed out after {bound}s"
        key = (body or {}).get("idempotency_key")
        if key:
            message += (
                f": it may still complete on the server. Resend it with --idempotency-key {key} "
                "to read its outcome"
            )
        return message

    def _handle_response(self, response: httpx.Response) -> dict:
        """Parse JSON response or raise CLIError for error status codes."""
        if response.status_code >= 400:
            self._handle_error_status(response)
        if response.status_code == 204:
            return {}  # a delete answers 204 with no body (#1976)
        try:
            return response.json()
        except Exception:
            raise CLIError(
                f"Error: unexpected response (HTTP {response.status_code}) — {response.text[:200]}",
                exit_codes.GENERAL_ERROR,
            ) from None

    def _handle_error_status(self, response: httpx.Response) -> None:
        """Map HTTP error status to CLIError with appropriate exit code."""
        status = response.status_code
        request_id = response.headers.get("x-request-id", "")

        try:
            body = response.json()
            # Every route nests the {"error": {...}} envelope under FastAPI's `detail`
            # ({"detail": {"error": {...}}}); a server from before #1976 answered its health and
            # auth routes with {"detail": "<string>"}.
            # Unwrap `detail` first, then read the error envelope — falling back to the
            # top level for an un-wrapped body (#319).
            inner = body.get("detail", body) if isinstance(body, dict) else body
            error_obj = inner.get("error") if isinstance(inner, dict) else None
            if isinstance(error_obj, dict):
                error_msg = named_refusal(error_obj.get("code"), error_obj.get("message"))
                detail = error_obj.get("details")
            elif isinstance(inner, str):
                error_msg, detail = inner, None
            else:
                error_msg, detail = (str(inner)[:200] if inner else ""), None
        except Exception:
            error_msg = response.text[:200]
            detail = None

        suffix = f" [request_id={request_id}]" if request_id else ""

        if status in (401, 403):
            raise CLIError(
                f"Error: authentication failed — {error_msg}{suffix}",
                exit_codes.AUTH_ERROR,
                detail=detail,
            )
        elif status == 404:
            raise CLIError(
                f"Error: not found — {error_msg}{suffix}",
                exit_codes.NOT_FOUND,
                detail=detail,
            )
        elif status == 409:
            raise CLIError(
                f"Error: conflict — {error_msg}{suffix}",
                exit_codes.CONFLICT,
                detail=detail,
            )
        elif status == 422:
            raise CLIError(
                f"Error: validation failed — {error_msg}{suffix}",
                exit_codes.VALIDATION_ERROR,
                detail=detail,
            )
        elif status == 413:
            raise CLIError(
                f"Error: file too large{f' — {error_msg}' if error_msg else ''}{suffix}",
                exit_codes.VALIDATION_ERROR,
            )
        else:
            raise CLIError(
                f"Error: unexpected response (HTTP {status}) — {error_msg}{suffix}",
                exit_codes.GENERAL_ERROR,
                detail=detail,
            )


def get_client(ctx: object = None) -> APIClient:
    """The API client a command talks through, from the CLI's config (#1990: one body, where ten
    command modules each defined it). Each module imports it as ``_get_client``, which is the
    seam its tests patch."""
    return APIClient(load_config())
