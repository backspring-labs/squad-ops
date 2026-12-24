"""Application logging configuration for the runtime-api process (#427).

The runtime-api container runs the ``DispatchedFlowExecutor`` in-process but emitted
only uvicorn access logs: the ``squadops``/``adapters`` application loggers had no
handler, so a run's terminal exception (logged by the executor) never reached stdout
and every failure had to be reconstructed by hand — the run was a black box.

uvicorn configures only its own loggers (``uvicorn`` / ``uvicorn.error`` /
``uvicorn.access``) and leaves the root logger untouched — its ``LOGGING_CONFIG`` has
no ``root`` key and ``disable_existing_loggers=False`` (verified empirically) — so a
root stdout handler installed at import time survives uvicorn's startup ``dictConfig``
and captures every application logger, before and after boot.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Iterable

# Marks our handler so a re-import (or a second call under test) re-uses it rather
# than stacking duplicates on the root logger.
_HANDLER_NAME = "squadops-stdout"
_DEFAULT_LEVEL = "INFO"
_ENV_LEVEL = "SQUADOPS_LOG_LEVEL"

#: #560: the audit records (SIP-0062, a compliance surface — nothing here reduces what is
#: recorded) leave the application stream. ``squadops.audit`` gets its own handler and
#: stops propagating to the root stdout handler; with the path set (the compose mounts
#: ``./data/audit`` and sets it), records land in a rotating JSONL file; unset, they keep
#: going to stdout as before and boot says so once — a deploy pipeline that forgot the
#: sink loses nothing, it just keeps the noise.
AUDIT_LOGGER_NAME = "squadops.audit"
_AUDIT_HANDLER_NAME = "squadops-audit-sink"
_ENV_AUDIT_PATH = "SQUADOPS_AUDIT_LOG_PATH"
_AUDIT_ROTATE_BYTES = 50 * 1024 * 1024
_AUDIT_ROTATE_COUNT = 5

#: #3761: an accepted token takes a line for every request, and turned the whole sink over in four
#: days, each refusal and reviewing act with it. So everything else is also written to a file beside
#: it, ``<name>.acts.jsonl``, which only acts and refusals can fill.
_AUDIT_ACTS_HANDLER_NAME = "squadops-audit-acts"
_AUDIT_ROUTINE_ACTION = "auth.token_validated"

#: #560: third-party chatter demoted below INFO — httpx logs a line per Prefect POST
#: (``/api/logs/``, ``/api/task_runs/``, ``set_state``), three per task-state transition.
_QUIET_LOGGERS = {"httpx": logging.WARNING, "httpcore": logging.WARNING}

ACCESS_LOGGER_NAME = "uvicorn.access"


class RoutineSuccessFilter(logging.Filter):
    """Drops uvicorn's access record for a routine request answered 2xx (#2425).

    A routine request is one whose success is recorded elsewhere, so its access line has no
    reader. A non-2xx answer is still logged, and at DEBUG every line comes back. uvicorn logs
    each request as ``'%s - "%s %s HTTP/%s" %d'`` with ``(client, method, path, http_version,
    status)``; a record of any other shape passes untouched.
    """

    def __init__(self, routine: Iterable[tuple[str, str]]) -> None:
        super().__init__()
        self.routine = frozenset(routine)

    def filter(self, record: logging.LogRecord) -> bool:
        if logging.getLogger().isEnabledFor(logging.DEBUG):
            return True
        args = record.args
        if not isinstance(args, tuple) or len(args) < 5:
            return True
        method, path, status = args[1], args[2], args[4]
        routine = (method, path) in self.routine
        return not (routine and isinstance(status, int) and 200 <= status < 300)


def quiet_routine_successes(routine: Iterable[tuple[str, str]]) -> None:
    """Drop the access line of each ``(method, path)`` answered 2xx (#2425). The caller names the
    routes from their own declarations. Idempotent: a second call replaces the set.

    On the logger, not a handler: uvicorn's startup dictConfig replaces the access logger's
    handlers and keeps its filters.
    """
    access = logging.getLogger(ACCESS_LOGGER_NAME)
    existing = next((f for f in access.filters if isinstance(f, RoutineSuccessFilter)), None)
    if existing is not None:
        existing.routine = frozenset(routine)
        return
    access.addFilter(RoutineSuccessFilter(routine))


def _resolve_level(level: str | None) -> int:
    """Resolve a level name (arg → ``SQUADOPS_LOG_LEVEL`` → INFO) to a logging int.

    An unknown name falls back to INFO rather than raising — a bad env value must
    never crash the process at import, and silently dropping to no logging would
    reintroduce exactly the swallow this fixes.
    """
    name = (level or os.getenv(_ENV_LEVEL) or _DEFAULT_LEVEL).upper()
    resolved = logging.getLevelName(name)
    return resolved if isinstance(resolved, int) else logging.INFO


def configure_logging(level: str | None = None) -> None:
    """Attach a stdout handler to the root logger so ``squadops``/``adapters``
    application logs reach ``docker logs`` alongside uvicorn's (#427).

    Idempotent: a second call re-uses the existing named handler and only updates the
    level, so re-import under test (or a startup re-assert) never stacks duplicates.
    Level comes from ``level``, else ``SQUADOPS_LOG_LEVEL``, else ``INFO``.
    """
    root = logging.getLogger()
    resolved = _resolve_level(level)
    root.setLevel(resolved)

    existing = next((h for h in root.handlers if getattr(h, "name", None) == _HANDLER_NAME), None)
    if existing is not None:
        existing.setLevel(resolved)
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.set_name(_HANDLER_NAME)
    handler.setLevel(resolved)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    for name, quiet_level in _QUIET_LOGGERS.items():
        logging.getLogger(name).setLevel(quiet_level)
    configure_audit_sink(os.getenv(_ENV_AUDIT_PATH))


def _is_an_act_or_a_refusal(record: logging.LogRecord) -> bool:
    """Whether an audit record is anything but an accepted token. One that doesn't say is kept."""
    return getattr(record, "audit_action", None) != _AUDIT_ROUTINE_ACTION


def _audit_file(name: str, path: str) -> logging.Handler:
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        path, maxBytes=_AUDIT_ROTATE_BYTES, backupCount=_AUDIT_ROTATE_COUNT, encoding="utf-8"
    )
    handler.set_name(name)
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter("%(message)s"))  # the record IS the JSON line
    return handler


def configure_audit_sink(path: str | None) -> logging.Handler | None:
    """Route ``squadops.audit`` to its own sink (#560). Returns the handler of the whole record, or
    None when no path is configured (records keep propagating to stdout, unchanged). The acts and
    refusals go to their own file too (#3761).

    Idempotent like ``configure_logging``: a second call with the same path re-uses the
    named handlers; with a different path it replaces them.
    """
    audit = logging.getLogger(AUDIT_LOGGER_NAME)
    existing = next(
        (h for h in audit.handlers if getattr(h, "name", None) == _AUDIT_HANDLER_NAME), None
    )
    if not path:
        if existing is None:
            logging.getLogger(__name__).warning(
                "audit records share the application stream — set %s to give them their "
                "own sink (#560)",
                _ENV_AUDIT_PATH,
            )
        return existing
    if existing is not None and getattr(existing, "baseFilename", None) == os.path.abspath(path):
        return existing
    for old in list(audit.handlers):
        if getattr(old, "name", None) in (_AUDIT_HANDLER_NAME, _AUDIT_ACTS_HANDLER_NAME):
            audit.removeHandler(old)
            old.close()
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    handler = _audit_file(_AUDIT_HANDLER_NAME, path)
    acts = _audit_file(_AUDIT_ACTS_HANDLER_NAME, f"{os.path.splitext(path)[0]}.acts.jsonl")
    acts.addFilter(_is_an_act_or_a_refusal)
    audit.addHandler(handler)
    audit.addHandler(acts)
    audit.setLevel(logging.INFO)
    audit.propagate = False
    return handler
