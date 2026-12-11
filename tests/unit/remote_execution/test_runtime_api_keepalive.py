"""#3492: the worker never reuses a pooled connection the runtime may be closing."""

from __future__ import annotations

import inspect

import uvicorn

from adapters.remote_execution.runtime_api_calls import RuntimeApiCalls


async def test_an_idle_connection_is_dropped_before_the_runtime_closes_it():
    """Entered at the client the worker and the requester build. Bug caught: the pool keeping an
    idle connection as long as the runtime does (httpx's default and uvicorn's are both 5 s), so a
    call sent as the runtime closes it gets no answer: twice in 16 hours on the Mac, and on a
    claim or a result post it costs a play. Read against uvicorn's own default, so a change to
    either side fails here."""
    calls = RuntimeApiCalls("http://runtime", None, caller="worker", refused=RuntimeError)
    try:
        pool_expiry = calls._client._transport._pool._keepalive_expiry
    finally:
        await calls.close()
    server_keepalive = inspect.signature(uvicorn.Config).parameters["timeout_keep_alive"].default

    assert pool_expiry is not None
    assert pool_expiry <= server_keepalive / 2
