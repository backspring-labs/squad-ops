"""The remote-execution worker's entrypoint (SIP-0117 R3.3, R5.5).

Composition root: reads the worker's own ``SQUADOPS__WORKER__*`` section, binds the runtime
API and the provider's runner through their factories, and serves.

Config note: as the sandbox service does, the worker reads only its own section and never
``load_config()``. The layered loader resolves every ``secret://`` reference in the platform
config, and the worker's machine holds one secret: its own client's.

It runs on the machine that hosts the tool, and connects outward. Nothing connects to it::

    SQUADOPS__WORKER__WORKER_ID=macbook \\
    SQUADOPS__WORKER__RUNTIME_API_URL=http://<the runtime's host>:8001 \\
    SQUADOPS__WORKER__TOKEN_ENDPOINT=http://<the identity provider>/realms/<realm>/protocol/openid-connect/token \\
    SQUADOPS__WORKER__CLIENT_ID=squadops-worker \\
    SQUADOPS__WORKER__CLIENT_SECRET=<the deploy's SQUADOPS_WORKER_CLIENT_SECRET> \\
    SQUADOPS__WORKER__STATUS_FILE=<where the worker records its status> \\
    SQUADOPS__WORKER__PROVIDER=fixture \\
    python -m squadops.remote_execution.worker_main

On the MacBook it runs as a per-user service (``scripts/dev/worker_service.py``, #3046).

**What started it says which commit it runs from** (SIP-0117 R5.62), in ``SQUADOPS_GIT_SHA``:
the full commit of the checkout it prepared. The worker registers it. It is a fact about the
start and no setting, so it isn't in the worker's section, and a worker started without it
registers none. Anything there but a full commit is refused at the start.

**Two ways to stop it** (R5.62). SIGTERM and SIGINT stop it at once: a claim it holds is
abandoned, and its lease runs out. SIGUSR1 drains it: it finishes the claim it holds, submits
it, and stops. Either way its last heartbeat tells the runtime which.

**A launcher that started it can leave it something to say** (R5.64): the file that
``SQUADOPS_REFUSED_REVISION_FILE`` names holds the revision the launcher last refused, and the
worker's next heartbeat carries it. A worker started without a launcher is given none.

A provider with settings of its own takes them in the same section, each required for it and
refused for any other. ``schema.PROVIDER_SETTINGS`` lists them, and its ``WorkerConfig`` fields
describe them. Its runner is created by its own package (``create_operation_runner`` finds it).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import signal
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from squadops._version import GIT_SHA_ENV, resolve_git_sha
from squadops.auth.client_credentials import ServiceTokenClient
from squadops.config.env_section import section_from_env
from squadops.config.schema import WorkerConfig
from squadops.core.secrets import SecretManager
from squadops.remote_execution.host_service import REFUSED_REVISION_ENV, read_refused_revision
from squadops.remote_execution.serving import Worker
from squadops.remote_execution.workers import (
    RefusedRevision,
    RuntimeAnswerUnreadable,
    StopReason,
    WorkerRefused,
    WorkerStatus,
    is_full_commit,
)

_ENV_PREFIX = "SQUADOPS__WORKER__"

logger = logging.getLogger(__name__)


def worker_config_from_env() -> WorkerConfig:
    """The worker's section from its variables. A missing field, an unknown one and a provider
    outside the vocabulary each raise, naming it."""
    return WorkerConfig.model_validate(section_from_env(_ENV_PREFIX, WorkerConfig.model_fields))


def client_secret(config: WorkerConfig, secret_manager: SecretManager | None) -> str:
    """The client's secret, with a ``secret://`` reference resolved. A reference with no
    secrets provider to resolve it is refused: sent as it is, it would be a wrong password."""
    secret = config.client_secret
    if not secret.startswith("secret://"):
        return secret
    if secret_manager is None:
        raise ValueError(
            "SQUADOPS__WORKER__CLIENT_SECRET is a secret:// reference, and no secrets provider "
            "is configured to resolve it (set SQUADOPS__SECRETS__PROVIDER)"
        )
    return secret_manager.resolve(secret)


def worker_revision() -> str | None:
    """The full commit this worker runs from, as whatever started it states it
    (``SQUADOPS_GIT_SHA``), or ``None`` when it states none. A value that isn't a full commit
    is refused: registered, it would read as a revision nothing can be compared with."""
    stated = resolve_git_sha()
    if stated is None:
        return None
    if not is_full_commit(stated):
        raise ValueError(
            f"{GIT_SHA_ENV} is {stated!r}, and the worker registers a full commit id (40 "
            "lowercase hexadecimal characters) or none: unset it, or set it to the commit of "
            "the checkout the worker runs from"
        )
    return stated


def refused_revision_reader() -> Callable[[], RefusedRevision | None]:
    """Reads the revision this worker's launcher last refused (R5.64), from the file the
    launcher named at the start. With no launcher there is none."""
    named = os.environ.get(REFUSED_REVISION_ENV)
    if not named:
        return lambda: None
    return lambda: read_refused_revision(Path(named))


def status_writer(path: Path) -> Callable[[WorkerStatus], None]:
    """Writes the worker's status to ``path`` whole, so a reader never sees half of one. The
    file is the worker's own: readable by its user alone."""

    def write(status: WorkerStatus) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.write_text(json.dumps(status.to_document(), indent=2) + "\n", encoding="utf-8")
        os.chmod(partial, 0o600)
        os.replace(partial, path)

    return write


def build_worker(
    config: WorkerConfig, secret_manager: SecretManager | None
) -> tuple[Worker, Callable[[], Awaitable[None]]]:
    """The worker, and the call that releases its connections."""
    # Composition root: the one place the worker meets its adapters.
    from adapters.remote_execution.factory import create_operation_runner, create_worker_api

    tokens = ServiceTokenClient(
        token_endpoint=config.token_endpoint,
        client_id=config.client_id,
        client_secret=client_secret(config, secret_manager),
    )
    api = create_worker_api(config.runtime_api_url, tokens.get_token)
    runner = create_operation_runner(config.provider, config.provider_settings())
    worker = Worker(
        api,
        runner,
        worker_id=config.worker_id,
        platform=f"{platform.system().lower()}-{platform.machine().lower()}",
        runtime_api_url=config.runtime_api_url,
        report=status_writer(Path(config.status_file).expanduser()),
        revision=worker_revision(),
        refused_revision=refused_revision_reader(),
    )

    async def close() -> None:
        await api.close()
        await tokens.close()

    return worker, close


async def run() -> None:
    """Serve until the process is told to stop."""
    # deferred (pair): bootstrap's package imports the sandbox, and every root imports bootstrap
    from squadops.bootstrap.secrets import secret_manager_from_env

    worker, close = build_worker(worker_config_from_env(), secret_manager_from_env())
    try:
        await serve_until_stopped(worker)
    finally:
        await close()


async def serve_until_stopped(worker: Worker) -> None:
    """Serve until a signal stops the worker, and have it say so (SIP-0117 R5.62).

    SIGINT and SIGTERM stop it at once, and its last heartbeat says ``signal``. SIGUSR1 asks it
    to drain: it finishes and submits the claim it holds, and says ``drained`` itself."""
    serving = asyncio.ensure_future(worker.serve())
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, serving.cancel)
    loop.add_signal_handler(signal.SIGUSR1, worker.drain)
    try:
        await serving
    except asyncio.CancelledError:
        logger.info("the worker was stopped")
        await worker.say_stopping(StopReason.SIGNAL)
    else:
        logger.info("the worker drained")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # The client logs every request at INFO, and an idle worker asks for work every few
    # seconds. What the worker does is logged by its loop.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        asyncio.run(run())
    except (WorkerRefused, RuntimeAnswerUnreadable) as e:
        logger.error("the worker stopped: %s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
