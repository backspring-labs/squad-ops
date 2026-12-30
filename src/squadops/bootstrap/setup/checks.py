"""Bootstrap doctor checks (SIP-0081).

Each check function validates one aspect of the bootstrap profile contract
and returns a CheckResult with pass/fail, fix guidance, and heuristic flag.
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from squadops.bootstrap.database_isolation import (
    DEPLOYMENT_DB_NAME,
    SQLSTATE_INSUFFICIENT_PRIVILEGE,
    TEST_DB_NAME,
    TEST_DB_PASSWORD_ENV,
    TEST_DB_ROLE,
    test_role_dsn,
)
from squadops.bootstrap.secrets import secret_manager_from_env
from squadops.bootstrap.setup.credentials import (
    REPO,
    load_registry,
    problems,
    read_env,
    readable_by_others,
)
from squadops.bootstrap.setup.leftovers import READERS as LEFTOVER_READERS
from squadops.bootstrap.setup.profile import (
    BootstrapProfile,
    DiskFloor,
    DockerService,
    MemoryContainment,
    OllamaModelAlternative,
    OllamaModelExact,
    SystemDep,
)
from squadops.campaigns.box import DISK_FLOOR_BYTES
from squadops.cycles.check_registry import FRAMEWORK_CHECKS
from squadops.cycles.check_tooling import resolve_provisioned_tooling
from squadops.cycles.models import ProfileNotFoundError
from squadops.cycles.preflight import model_availability_decision
from squadops.remote_execution.host_service import (
    LABEL,
    ServicePaths,
    installed_settings,
    worker_config,
)
from squadops.remote_execution.registry import cadence
from squadops.sandbox.environment import get_environment_contract
from squadops.sandbox.preflight import sandbox_environment_decision

# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    """Outcome of a single doctor check."""

    name: str
    category: str
    passed: bool
    message: str
    detail: str | None = None
    fix_command: str | None = None
    auto_fixable: bool = False
    heuristic: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Python checks
# ---------------------------------------------------------------------------


def check_python_version(profile: BootstrapProfile) -> CheckResult:
    """Check that the running Python major.minor >= the profile minimum."""
    expected = profile.python.version
    actual = f"{sys.version_info.major}.{sys.version_info.minor}"
    expected_tuple = tuple(int(x) for x in expected.split("."))
    actual_tuple = (sys.version_info.major, sys.version_info.minor)
    if actual_tuple >= expected_tuple:
        manager = profile.python.manager
        return CheckResult(
            name="python_version",
            category="python",
            passed=True,
            message=f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} via {manager}",
        )
    fix = (
        f"pyenv install {expected}"
        if profile.python.manager == "pyenv"
        else f"Install Python {expected}+ via your system package manager"
    )
    return CheckResult(
        name="python_version",
        category="python",
        passed=False,
        message=f"Expected Python >={expected}, found {actual}",
        detail=f"Running: {sys.executable}",
        fix_command=fix,
        auto_fixable=profile.python.manager == "pyenv",
    )


def check_venv_exists(profile: BootstrapProfile) -> CheckResult:
    """Check that .venv exists and has squadops installed (R4: required for all profiles)."""
    venv_path = Path.cwd() / ".venv"
    if not venv_path.is_dir():
        return CheckResult(
            name="venv_exists",
            category="python",
            passed=False,
            message=".venv directory not found",
            detail=f"Expected at {venv_path}",
            fix_command=f"python{profile.python.version} -m venv .venv && .venv/bin/pip install -e .",
            auto_fixable=True,
        )
    # Check that squadops is installed in the venv
    pip_exe = venv_path / "bin" / "pip"
    if not pip_exe.exists():
        pip_exe = venv_path / "Scripts" / "pip.exe"  # Windows fallback
    if pip_exe.exists():
        try:
            result = subprocess.run(
                [str(pip_exe), "show", "squadops"],
                capture_output=True,
                timeout=10,
            )
            if result.returncode != 0:
                return CheckResult(
                    name="venv_exists",
                    category="python",
                    passed=False,
                    message=".venv exists but squadops is not installed",
                    fix_command=".venv/bin/pip install -e .",
                    auto_fixable=True,
                )
        except (subprocess.TimeoutExpired, OSError):
            pass  # Fall through to pass — can't verify, but venv exists
    return CheckResult(
        name="venv_exists",
        category="python",
        passed=True,
        message=f".venv present at {venv_path}",
    )


# ---------------------------------------------------------------------------
# Platform checks
# ---------------------------------------------------------------------------


def check_platform(profile: BootstrapProfile) -> CheckResult:
    """Check OS, version, and distro match the profile."""
    current_os = "darwin" if sys.platform == "darwin" else "linux"
    expected_os = profile.platform.os

    if current_os != expected_os:
        return CheckResult(
            name="platform",
            category="platform",
            passed=False,
            message=f"Expected OS '{expected_os}', running on '{current_os}'",
            fix_command=f"Use a machine running {expected_os}",
        )

    # macOS version check
    if expected_os == "darwin" and profile.platform.min_version:
        mac_ver = platform.mac_ver()[0]
        if mac_ver and _version_lt(mac_ver, profile.platform.min_version):
            return CheckResult(
                name="platform",
                category="platform",
                passed=False,
                message=f"macOS {mac_ver} < required {profile.platform.min_version}",
                fix_command="Update macOS via System Settings > Software Update",
            )

    # Linux distro check
    if expected_os == "linux":
        distro_id, distro_version = _detect_linux_distro()
        if profile.platform.distro and distro_id != profile.platform.distro:
            return CheckResult(
                name="platform",
                category="platform",
                passed=False,
                message=f"Expected distro '{profile.platform.distro}', found '{distro_id}'",
                fix_command=f"Use a machine running {profile.platform.distro}",
            )
        if profile.platform.distro_min_version and distro_version:
            if _version_lt(distro_version, profile.platform.distro_min_version):
                return CheckResult(
                    name="platform",
                    category="platform",
                    passed=False,
                    message=(
                        f"{distro_id} {distro_version} < "
                        f"required {profile.platform.distro_min_version}"
                    ),
                    fix_command=f"Upgrade {distro_id} to >= {profile.platform.distro_min_version}",
                )

    version_str = platform.mac_ver()[0] if current_os == "darwin" else ""
    return CheckResult(
        name="platform",
        category="platform",
        passed=True,
        message=f"{current_os} {version_str}".strip(),
    )


def _detect_linux_distro() -> tuple[str, str]:
    """Read /etc/os-release to detect distro ID and VERSION_ID."""
    try:
        text = Path("/etc/os-release").read_text()
        info: dict[str, str] = {}
        for line in text.splitlines():
            if "=" in line:
                key, _, val = line.partition("=")
                info[key] = val.strip('"')
        return info.get("ID", "unknown"), info.get("VERSION_ID", "")
    except OSError:
        return "unknown", ""


def _version_lt(actual: str, minimum: str) -> bool:
    """Compare dotted version strings. Returns True if actual < minimum."""
    try:
        actual_parts = [int(x) for x in actual.split(".")]
        min_parts = [int(x) for x in minimum.split(".")]
        return actual_parts < min_parts
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# System dependency checks
# ---------------------------------------------------------------------------


def check_system_dep(dep: SystemDep) -> CheckResult:
    """Check that a system dependency is available via its check command."""
    if not dep.check:
        # install: none without a check command — nothing to verify
        return CheckResult(
            name=f"tool:{dep.name}",
            category="tools",
            passed=True,
            message=f"{dep.name} (no check command, skipped)",
        )
    if shutil.which(dep.check.split()[0]) is None and dep.install != "none":
        # Command not on PATH — faster than running subprocess
        fix = _fix_for_dep(dep)
        return CheckResult(
            name=f"tool:{dep.name}",
            category="tools",
            passed=False,
            message=f"{dep.name}: '{dep.check.split()[0]}' not found on PATH",
            fix_command=fix,
            auto_fixable=dep.install in ("brew", "apt"),
        )
    try:
        ran = subprocess.run(
            dep.check,
            shell=True,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        return CheckResult(
            name=f"tool:{dep.name}",
            category="tools",
            passed=False,
            message=f"{dep.name}: check command timed out",
            detail=f"Command: {dep.check}",
            fix_command=_fix_for_dep(dep),
        )
    except OSError as exc:
        return CheckResult(
            name=f"tool:{dep.name}",
            category="tools",
            passed=False,
            message=f"{dep.name}: check failed ({exc})",
            fix_command=_fix_for_dep(dep),
        )
    if ran.returncode != 0:
        # The command has to answer. Its first word on PATH isn't enough: with docker installed and
        # no Compose, `docker compose version` read as "docker-compose found" (#3707).
        said = (ran.stderr or ran.stdout).strip().splitlines()
        return CheckResult(
            name=f"tool:{dep.name}",
            category="tools",
            passed=False,
            message=f"{dep.name}: '{dep.check}' failed (exit {ran.returncode})",
            detail=said[0] if said else None,
            fix_command=_fix_for_dep(dep),
            auto_fixable=dep.install in ("brew", "apt"),
        )
    return CheckResult(
        name=f"tool:{dep.name}",
        category="tools",
        passed=True,
        message=f"{dep.name} found",
    )


def _fix_for_dep(dep: SystemDep) -> str:
    """Build a fix command string for a missing system dependency."""
    if dep.install == "brew":
        if dep.cask:
            return f"brew install --cask {dep.package}"
        return f"brew install {dep.package}"
    if dep.install == "apt":
        return f"sudo apt install {dep.package}"
    if dep.install == "script":
        return f"See installation docs for {dep.name}"
    if dep.install == "manual":
        return f"Manually install {dep.name}"
    return f"Install {dep.name}"


# ---------------------------------------------------------------------------
# Docker service checks
# ---------------------------------------------------------------------------


def check_docker_service(svc: DockerService) -> CheckResult:
    """Check that a Docker service is healthy via its declared healthcheck."""
    if svc.healthcheck == "http":
        return _check_http(svc)
    if svc.healthcheck == "tcp":
        return _check_tcp(svc)
    if svc.healthcheck == "docker_health":
        return _check_docker_health(svc)
    return CheckResult(
        name=f"docker:{svc.name}",
        category="docker",
        passed=False,
        message=f"Unknown healthcheck type '{svc.healthcheck}'",
    )


def _check_http(svc: DockerService) -> CheckResult:
    """Check HTTP endpoint returns a 2xx status."""
    try:
        import urllib.request

        req = urllib.request.Request(svc.endpoint, method="GET")
        with urllib.request.urlopen(req, timeout=svc.timeout_seconds) as resp:
            if 200 <= resp.status < 300:
                return CheckResult(
                    name=f"docker:{svc.name}",
                    category="docker",
                    passed=True,
                    message=f"{svc.name} healthy ({svc.endpoint})",
                )
            return CheckResult(
                name=f"docker:{svc.name}",
                category="docker",
                passed=False,
                message=f"{svc.name} returned HTTP {resp.status}",
                detail=f"Endpoint: {svc.endpoint}",
                fix_command=f"docker-compose up -d {svc.name}",
                auto_fixable=True,
            )
    except Exception as exc:
        return CheckResult(
            name=f"docker:{svc.name}",
            category="docker",
            passed=False,
            message=f"{svc.name} unreachable at {svc.endpoint}",
            detail=str(exc),
            fix_command=f"docker-compose up -d {svc.name}",
            auto_fixable=True,
        )


def _check_tcp(svc: DockerService) -> CheckResult:
    """Check that a TCP port is open."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(svc.timeout_seconds)
        result = sock.connect_ex(("localhost", svc.port))
        sock.close()
        if result == 0:
            return CheckResult(
                name=f"docker:{svc.name}",
                category="docker",
                passed=True,
                message=f"{svc.name} listening on port {svc.port}",
            )
        return CheckResult(
            name=f"docker:{svc.name}",
            category="docker",
            passed=False,
            message=f"{svc.name} not listening on port {svc.port}",
            fix_command=f"docker-compose up -d {svc.name}",
            auto_fixable=True,
        )
    except OSError as exc:
        return CheckResult(
            name=f"docker:{svc.name}",
            category="docker",
            passed=False,
            message=f"{svc.name} port {svc.port} check failed",
            detail=str(exc),
            fix_command=f"docker-compose up -d {svc.name}",
            auto_fixable=True,
        )


def _check_docker_health(svc: DockerService) -> CheckResult:
    """Check container health via docker inspect."""
    try:
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", svc.name],
            capture_output=True,
            text=True,
            timeout=10,
        )
        status = result.stdout.strip()
        if status == "healthy":
            return CheckResult(
                name=f"docker:{svc.name}",
                category="docker",
                passed=True,
                message=f"{svc.name} container healthy",
            )
        return CheckResult(
            name=f"docker:{svc.name}",
            category="docker",
            passed=False,
            message=f"{svc.name} container status: {status or 'not found'}",
            fix_command=f"docker-compose up -d {svc.name}",
            auto_fixable=True,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return CheckResult(
            name=f"docker:{svc.name}",
            category="docker",
            passed=False,
            message=f"{svc.name} docker inspect failed",
            detail=str(exc),
            fix_command="docker-compose up -d",
            auto_fixable=True,
        )


# ---------------------------------------------------------------------------
# Database isolation check (#1180)
# ---------------------------------------------------------------------------

#: What the deploy and bootstrap paths run; offered as the fix, never as the mechanism.
_PROVISION_TEST_DATABASE = "./scripts/dev/ops/ensure_test_database.sh"

#: SQLSTATEs the server answers a connection attempt with. Strings at the boundary,
#: named here so the decision below reads as what it is.
_SQLSTATE_INVALID_PASSWORD = "28P01"
_SQLSTATE_INVALID_AUTHORIZATION = "28000"
_SQLSTATE_UNKNOWN_DATABASE = "3D000"


@dataclass(frozen=True)
class ConnectionProbe:
    """What one connection attempt came back with — the server's answer, not ours."""

    connected: bool
    sqlstate: str | None = None  # the server refused, with this SQLSTATE
    error: str | None = None  # text of whatever refused it
    unreachable: bool = False  # nothing answered at all (socket error, timeout)


def _probe_connection(dsn: str) -> ConnectionProbe:
    """Open a connection and close it at once; report what happened."""
    import asyncpg

    async def _attempt() -> ConnectionProbe:
        try:
            conn = await asyncpg.connect(dsn, timeout=5)
        except asyncpg.PostgresError as exc:
            return ConnectionProbe(connected=False, sqlstate=exc.sqlstate, error=str(exc))
        except (OSError, TimeoutError) as exc:
            return ConnectionProbe(connected=False, error=str(exc), unreachable=True)
        await conn.close()
        return ConnectionProbe(connected=True)

    return asyncio.run(_attempt())


def check_test_database_isolation(
    *,
    port: int,
    password: str | None,
    probe: Callable[[str], ConnectionProbe] | None = None,
) -> CheckResult:
    """The integration-test role authenticates on its own database AND is refused by the
    deployment database with a permission error (#1180).

    The negative is the check. A probe that only proved the test database reachable would
    have passed throughout the 2026-08-30 incident; a refusal for any reason other than
    ``42501`` (wrong password, no such database) is not evidence of the grant and fails
    too. The first probe is the paired control: without it, "refused" could be a role that
    does not exist. Unverifiable (no password, no server) warns heuristically — the broker
    pattern; the ``docker`` category already reports a down Postgres in red.
    """
    # Resolved at call time, not bound as a default, so the module attribute is the seam
    # a test patches and the collector never reaches a real server by accident.
    probe = probe or _probe_connection
    name = "database:test-role-isolation"
    if not password:
        return CheckResult(
            name=name,
            category="database",
            passed=False,
            heuristic=True,
            message=f"{TEST_DB_PASSWORD_ENV} is not set — test-role isolation not verified",
            detail=(
                "The bootstrap and deploy paths write it to .env (from .env.example) and "
                "the CLI loads .env; an older .env gets it on the next deploy."
            ),
            fix_command=_PROVISION_TEST_DATABASE,
        )

    own = probe(test_role_dsn(password, port=port, database=TEST_DB_NAME))
    if own.unreachable:
        return CheckResult(
            name=name,
            category="database",
            passed=False,
            heuristic=True,
            message=f"Postgres unreachable on localhost:{port} — test-role isolation not verified",
            detail=own.error,
        )
    if not own.connected:
        if own.sqlstate in (_SQLSTATE_INVALID_PASSWORD, _SQLSTATE_INVALID_AUTHORIZATION):
            message = (
                f"test role {TEST_DB_ROLE!r} cannot authenticate on {TEST_DB_NAME!r} — "
                f"the role is missing, or its password is not {TEST_DB_PASSWORD_ENV}"
            )
        elif own.sqlstate == _SQLSTATE_UNKNOWN_DATABASE:
            message = f"test database {TEST_DB_NAME!r} does not exist"
        else:
            message = f"test role {TEST_DB_ROLE!r} refused by {TEST_DB_NAME!r} ({own.sqlstate})"
        return CheckResult(
            name=name,
            category="database",
            passed=False,
            message=message,
            detail=own.error,
            fix_command=_PROVISION_TEST_DATABASE,
        )

    deployment = probe(test_role_dsn(password, port=port, database=DEPLOYMENT_DB_NAME))
    if deployment.connected:
        return CheckResult(
            name=name,
            category="database",
            passed=False,
            message=(
                f"{TEST_DB_ROLE!r} CAN connect to the deployment database "
                f"{DEPLOYMENT_DB_NAME!r} — REVOKE CONNECT ON DATABASE {DEPLOYMENT_DB_NAME} "
                f"FROM PUBLIC is not applied"
            ),
            detail="The integration suite could reach live cycle data (#1180, #1099).",
            fix_command=_PROVISION_TEST_DATABASE,
        )
    if deployment.sqlstate == SQLSTATE_INSUFFICIENT_PRIVILEGE:
        return CheckResult(
            name=name,
            category="database",
            passed=True,
            message=(
                f"{TEST_DB_ROLE!r} authenticates on {TEST_DB_NAME!r} and is refused by "
                f"{DEPLOYMENT_DB_NAME!r} (permission denied)"
            ),
        )
    if deployment.unreachable:
        return CheckResult(
            name=name,
            category="database",
            passed=False,
            heuristic=True,
            message=f"Postgres stopped answering on localhost:{port} between probes",
            detail=deployment.error,
        )
    return CheckResult(
        name=name,
        category="database",
        passed=False,
        message=(
            f"{DEPLOYMENT_DB_NAME!r} refused {TEST_DB_ROLE!r} with {deployment.sqlstate}, "
            f"not a permission error — a refusal for another reason is not isolation"
        ),
        detail=deployment.error,
        fix_command=_PROVISION_TEST_DATABASE,
    )


# ---------------------------------------------------------------------------
# Ollama model checks
# ---------------------------------------------------------------------------


#: Where Ollama answers on the host, however it runs: the Mac's and the PC's host service, or the
#: Spark's container, published on the host's loopback (#2249). The doctor reads its HTTP API, so it
#: needs no host ``ollama`` binary, which a Spark no longer has.
OLLAMA_HOST_URL = "http://localhost:11434"

#: The Spark's Ollama (``docker-compose.ollama.yml``).
OLLAMA_CONTAINER = "squadops-ollama"
#: TensorFold's, as ``engine_switch.py`` names it.
TENSORFOLD_CONTAINER = "squadops-tensorfold"
#: The compose overlay a deploy on TensorFold records in its ``.env``, named there too.
TENSORFOLD_OVERLAY = "docker-compose.tensorfold.yml"


def _ollama_api(path: str) -> dict | None:
    """``GET`` an Ollama API path on the host, or ``None`` when it can't be read."""
    import urllib.request

    try:
        with urllib.request.urlopen(f"{OLLAMA_HOST_URL}{path}", timeout=15) as resp:
            body = json.loads(resp.read())
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def _query_ollama_models() -> set[str] | None:
    """Installed Ollama model names, or ``None`` if the backend can't be queried.

    ``None`` (unreachable, or an answer that is not a model list) is deliberately
    distinct from an empty set (reachable, nothing pulled): callers that
    warn-and-allow on *unverifiable* availability (SIP-0095 §6.3) need that
    distinction, or they'd wrongly block whenever the backend hiccups.
    """
    body = _ollama_api("/api/tags")
    if body is None or not isinstance(body.get("models"), list):
        return None
    return {m["name"] for m in body["models"] if isinstance(m, dict) and m.get("name")}


def _serves_on_tensorfold(profile: BootstrapProfile) -> bool:
    return profile.inference_engine is not None and profile.inference_engine.engine == "tensorfold"


def _engine_models(profile: BootstrapProfile) -> set[str] | None:
    """The models the deploy's engine serves, for the squad check. Ollama's are read from Ollama.
    A TensorFold deploy serves exactly its frozen recipe's ``served_id`` (SIP-0111 §5.3), and
    Ollama is stopped beside it, so reading Ollama there would warn on every check (#2229)."""
    engine = profile.inference_engine
    if engine is not None and _serves_on_tensorfold(profile):
        return {engine.served_id} if engine.served_id else None
    return _query_ollama_models()


def _ollama_pull(model: str) -> str:
    """How this machine pulls a model: with its own ``ollama``, or inside the container (#2249)."""
    ollama = "ollama" if shutil.which("ollama") else f"docker exec {OLLAMA_CONTAINER} ollama"
    return f"{ollama} pull {model}"


def _ollama_models_unread(profile: BootstrapProfile) -> CheckResult:
    """The one answer when Ollama can't be asked what it holds. Nothing was read, so no model is
    "not found", and pulling one can't help. Beside TensorFold, Ollama is stopped on purpose and
    kept as the rollback (SIP-0111 §5.6), so it warns there. Elsewhere the squad has no engine."""
    kept = len(profile.ollama_models)
    if _serves_on_tensorfold(profile):
        return CheckResult(
            name="models:ollama",
            category="models",
            passed=False,
            heuristic=True,
            message=(
                "Ollama is stopped while the deploy serves on TensorFold, so the "
                f"{kept} models kept for a switch back to it weren't read"
            ),
        )
    return CheckResult(
        name="models:ollama",
        category="models",
        passed=False,
        message=f"Ollama doesn't answer at {OLLAMA_HOST_URL}, so its models weren't read",
        detail=f"The profile names {kept}. Start Ollama, then run this check again.",
    )


def check_ollama_model_exact(model: OllamaModelExact, installed: set[str]) -> CheckResult:
    """Check that an exact model is installed."""
    if model.name in installed:
        return CheckResult(
            name=f"model:{model.name}",
            category="models",
            passed=True,
            message=f"{model.name} installed",
        )
    return CheckResult(
        name=f"model:{model.name}",
        category="models",
        passed=not model.required,
        message=f"{model.name} not found" + ("" if model.required else " (optional)"),
        fix_command=_ollama_pull(model.name),
        auto_fixable=True,
    )


def check_ollama_model_alternative(
    model: OllamaModelAlternative, installed: set[str]
) -> CheckResult:
    """Check that at least one model from required_one_of is installed (R9)."""
    found = [m for m in model.required_one_of if m in installed]
    if found:
        return CheckResult(
            name=f"model:{'|'.join(model.required_one_of)}",
            category="models",
            passed=True,
            message=f"{found[0]} installed (from tier: {model.tier or 'unspecified'})",
        )
    tier_label = f" (tier: {model.tier})" if model.tier else ""
    return CheckResult(
        name=f"model:{'|'.join(model.required_one_of)}",
        category="models",
        passed=False,
        message=(
            f"Missing required model{tier_label}: "
            f"expected one of {model.required_one_of}; none found"
        ),
        fix_command=_ollama_pull(model.required_one_of[0]),
        auto_fixable=True,
    )


# ---------------------------------------------------------------------------
# GPU checks (R10)
# ---------------------------------------------------------------------------


def check_nvidia_gpu() -> list[CheckResult]:
    """Run GPU checks: hard checks + heuristic probe."""
    results = []

    # Hard check: nvidia-smi
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            proc = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=10)
            if proc.returncode == 0:
                results.append(
                    CheckResult(
                        name="gpu:nvidia-smi",
                        category="gpu",
                        passed=True,
                        message="nvidia-smi available",
                    )
                )
            else:
                results.append(
                    CheckResult(
                        name="gpu:nvidia-smi",
                        category="gpu",
                        passed=False,
                        message="nvidia-smi failed",
                        detail=proc.stderr.strip(),
                        fix_command="Install NVIDIA drivers",
                    )
                )
        except (subprocess.TimeoutExpired, OSError):
            results.append(
                CheckResult(
                    name="gpu:nvidia-smi",
                    category="gpu",
                    passed=False,
                    message="nvidia-smi execution failed",
                    fix_command="Install NVIDIA drivers",
                )
            )
    else:
        results.append(
            CheckResult(
                name="gpu:nvidia-smi",
                category="gpu",
                passed=False,
                message="nvidia-smi not found",
                fix_command="Install NVIDIA drivers",
            )
        )

    # Hard check: nvidia-container-toolkit
    nct = shutil.which("nvidia-container-toolkit")
    if nct:
        results.append(
            CheckResult(
                name="gpu:nvidia-container-toolkit",
                category="gpu",
                passed=True,
                message="nvidia-container-toolkit found",
            )
        )
    else:
        results.append(
            CheckResult(
                name="gpu:nvidia-container-toolkit",
                category="gpu",
                passed=False,
                message="nvidia-container-toolkit not found",
                fix_command="sudo apt install nvidia-container-toolkit",
            )
        )

    # Heuristic: Ollama GPU access probe. A loaded model holding GPU memory (``size_vram``) is
    # GPU access; nothing loaded reads as not detected, as ``ollama ps`` did (#2249).
    running = _ollama_api("/api/ps")
    if running is None or not isinstance(running.get("models"), list):
        results.append(
            CheckResult(
                name="gpu:ollama-access",
                category="gpu",
                passed=False,
                message="Could not probe Ollama GPU access",
                heuristic=True,
            )
        )
    else:
        gpu_detected = any(
            isinstance(m, dict) and (m.get("size_vram") or 0) > 0 for m in running["models"]
        )
        results.append(
            CheckResult(
                name="gpu:ollama-access",
                category="gpu",
                passed=gpu_detected,
                message="Ollama GPU access detected"
                if gpu_detected
                else "Ollama GPU access not detected",
                heuristic=True,
            )
        )

    return results


# ---------------------------------------------------------------------------
# Auth check
# ---------------------------------------------------------------------------


def check_auth_token() -> CheckResult:
    """Check that a cached auth token exists and is not expired."""
    try:
        # deferred (probe): the import is the check, and ImportError its answer
        from squadops.cli.auth import is_expired, load_cached_token

        token = load_cached_token()
        if token is None:
            return CheckResult(
                name="auth_token",
                category="auth",
                passed=False,
                message="No cached auth token found",
                fix_command="squadops login",
                auto_fixable=True,
            )
        if is_expired(token):
            return CheckResult(
                name="auth_token",
                category="auth",
                passed=False,
                message="Auth token is expired",
                fix_command="squadops login",
                auto_fixable=True,
            )
        remaining = token.expires_at - time.time()
        minutes = int(remaining / 60)
        return CheckResult(
            name="auth_token",
            category="auth",
            passed=True,
            message=f"Token valid ({minutes}m remaining)",
        )
    except ImportError:
        return CheckResult(
            name="auth_token",
            category="auth",
            passed=False,
            message="Auth module not available",
            detail="squadops CLI may not be installed",
            fix_command=".venv/bin/pip install -e .",
        )


# ---------------------------------------------------------------------------
# Broker hygiene checks (#328)
# ---------------------------------------------------------------------------

# Queue-name prefixes retired by SIP-0094 (per-run cycle_results_{run_id} reply
# queues, replaced by durable per-agent {agent_id}_replies). Any surviving queue
# with one of these prefixes is orphaned residue, not a live path.
_RETIRED_QUEUE_PREFIXES = ("cycle_results",)


def _query_broker_queues(service: str = "rabbitmq") -> list[dict] | None:
    """Per-queue ``{name, messages, consumers}`` via ``rabbitmqctl list_queues``
    run inside the broker container.

    The container is resolved from the compose *service* name (``docker compose
    ps -q``) rather than a hardcoded container name, and rabbitmqctl runs as the
    broker admin so no credentials are needed — the same host-side access path
    ``rebuild_and_deploy.sh`` uses. Returns ``None`` when the broker can't be
    queried (docker absent, container down, rabbitmqctl error); callers warn
    heuristically rather than hard-fail on an unqueryable broker.
    """
    try:
        cid_proc = subprocess.run(
            ["docker", "compose", "ps", "-q", service],
            capture_output=True,
            text=True,
            timeout=10,
        )
        container_id = cid_proc.stdout.strip()
        if cid_proc.returncode != 0 or not container_id:
            return None
        proc = subprocess.run(
            [
                "docker",
                "exec",
                container_id,
                "rabbitmqctl",
                "list_queues",
                "name",
                "messages",
                "consumers",
                "--formatter",
                "json",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return None
        data = json.loads(proc.stdout)
        return [
            {
                "name": q.get("name", ""),
                "messages": int(q.get("messages", 0) or 0),
                "consumers": int(q.get("consumers", 0) or 0),
            }
            for q in data
        ]
    except (subprocess.TimeoutExpired, OSError, ValueError, json.JSONDecodeError):
        return None


def check_broker_hygiene(service: str = "rabbitmq") -> list[CheckResult]:
    """Flag broker cruft: queues on a retired naming scheme, and any queue
    holding messages with no consumer (undrained backlog). Both are the residue
    the SIP-0094 migration left and the #323 consumer churn would have shown
    (#328). An unqueryable broker warns (~) rather than failing.
    """
    queues = _query_broker_queues(service)
    if queues is None:
        return [
            CheckResult(
                name="broker:queues",
                category="broker",
                passed=False,
                heuristic=True,
                message="Broker not queryable — skipped queue hygiene",
                detail=(
                    "Could not run `rabbitmqctl list_queues` in the broker container "
                    "(docker unavailable or broker not running)."
                ),
            )
        ]

    results: list[CheckResult] = []

    retired = sorted(
        q["name"] for q in queues if any(q["name"].startswith(p) for p in _RETIRED_QUEUE_PREFIXES)
    )
    if retired:
        preview = ", ".join(retired[:5]) + (" …" if len(retired) > 5 else "")
        results.append(
            CheckResult(
                name="broker:retired-queues",
                category="broker",
                passed=False,
                message=(
                    f"{len(retired)} queue(s) use a retired naming scheme "
                    "(pre-SIP-0094 cycle_results_*)"
                ),
                detail=f"Orphaned by the SIP-0094 per-agent reply-queue migration: {preview}",
                fix_command=(
                    "Delete after confirming the backlog is dead history, e.g. "
                    "`docker compose exec rabbitmq rabbitmqctl delete_queue <name>`"
                ),
            )
        )

    undrained = sorted(
        (q for q in queues if q["messages"] > 0 and q["consumers"] == 0),
        key=lambda q: -q["messages"],
    )
    if undrained:
        preview = ", ".join(f"{q['name']} ({q['messages']} msg)" for q in undrained[:5])
        results.append(
            CheckResult(
                name="broker:undrained-queues",
                category="broker",
                passed=False,
                message=f"{len(undrained)} queue(s) hold messages with no consumer",
                detail=f"Undrained backlog — results produced but nothing draining: {preview}",
                fix_command=(
                    "Investigate the missing consumer; drain or delete the queue "
                    "once the backlog is confirmed dead."
                ),
            )
        )

    if not results:
        results.append(
            CheckResult(
                name="broker:queues",
                category="broker",
                passed=True,
                message=(
                    f"{len(queues)} broker queue(s) healthy — no retired schemes, "
                    "no undrained backlogs"
                ),
            )
        )
    return results


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def _collect_python_checks(profile: BootstrapProfile) -> list[CheckResult]:
    return [check_python_version(profile), check_venv_exists(profile)]


def _collect_platform_checks(profile: BootstrapProfile) -> list[CheckResult]:
    return [check_platform(profile)]


def _collect_tools_checks(profile: BootstrapProfile) -> list[CheckResult]:
    return [check_system_dep(dep) for dep in profile.system_deps]


def _collect_docker_checks(profile: BootstrapProfile) -> list[CheckResult]:
    results = [check_docker_service(svc) for svc in profile.docker_services]
    if profile.docker_live_restore:
        results.extend(check_docker_daemon())
    return results


def _collect_database_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """Test-role isolation, only when the profile declares the postgres service — the
    broker pattern. The port is the profile's; the password is the CLI's ``.env`` load."""
    pg = next((svc for svc in profile.docker_services if svc.name == "postgres"), None)
    if pg is None:
        return []
    return [
        check_test_database_isolation(
            port=pg.port or 5432,  # every profile declares it; 5432 is Postgres's own default
            password=os.environ.get(TEST_DB_PASSWORD_ENV),
        )
    ]


def _collect_models_checks(profile: BootstrapProfile) -> list[CheckResult]:
    if not profile.ollama_models:
        return []
    installed_models = _query_ollama_models()
    if installed_models is None:
        return [_ollama_models_unread(profile)]
    results: list[CheckResult] = []
    for model in profile.ollama_models:
        if isinstance(model, OllamaModelExact):
            results.append(check_ollama_model_exact(model, installed_models))
        elif isinstance(model, OllamaModelAlternative):
            results.append(check_ollama_model_alternative(model, installed_models))
    return results


def _collect_squad_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """Model-availability for the box's squad profile, via the SHARED create-time
    decision (SIP-0095 §8, #224) — so ``doctor`` and cycle-create agree on what
    "available" means. Blocks name a definitively-missing model; an unreachable
    backend warns (heuristic ``~``) rather than fails, per warn-and-allow (§6.3).
    """
    if not profile.squad_profile:
        return []

    # Local imports: only doctor's `squad` category needs these, and this confines
    # the adapter import to the bootstrap-wiring layer (#154).
    from adapters.cycles.config_squad_profile import ConfigSquadProfile

    pid = profile.squad_profile
    try:
        squad = asyncio.run(ConfigSquadProfile().get_profile(pid))
    except ProfileNotFoundError:
        return [
            CheckResult(
                name=f"squad profile `{pid}`",
                category="squad",
                passed=False,
                message=f"squad profile `{pid}` is not defined in config/squad-profiles.yaml",
            )
        ]

    decision = model_availability_decision(squad, _engine_models(profile))
    if not decision.blocking and not decision.warnings:
        count = len({a.model for a in squad.agents if a.enabled and a.model})
        return [
            CheckResult(
                name=f"squad `{pid}` models",
                category="squad",
                passed=True,
                message=f"all {count} model(s) for squad `{pid}` are available",
            )
        ]

    results = [
        CheckResult(name=f"squad `{pid}` model", category="squad", passed=False, message=f.message)
        for f in decision.blocking
    ]
    results.extend(
        # unverifiable → warn (~), not a hard fail (warn-and-allow)
        CheckResult(
            name=f"squad `{pid}` model",
            category="squad",
            passed=False,
            heuristic=True,
            message=f.message,
        )
        for f in decision.warnings
    )
    return results


#: Where Docker reads the GPU's CDI spec, and the drop-in that regenerates it at the daemon's
#: start (#3251). The bootstrap installs the drop-in from ``GPU_CDI_DROPIN_SOURCE``.
GPU_CDI_SPEC = Path("/etc/cdi/nvidia.yaml")
GPU_CDI_DROPIN = Path("/etc/systemd/system/docker.service.d/10-nvidia-cdi.conf")
GPU_CDI_DROPIN_SOURCE = REPO / "scripts" / "bootstrap" / "host" / "docker-nvidia-cdi.conf"
_GPU_CDI_FIX = (
    "./scripts/bootstrap/bootstrap.sh local-spark  (rewrites the spec, installs the drop-in)"
)


def check_gpu_cdi(
    spec: Path = GPU_CDI_SPEC,
    dropin: Path = GPU_CDI_DROPIN,
    shipped: Path = GPU_CDI_DROPIN_SOURCE,
) -> list[CheckResult]:
    """A box that hands containers its GPU by CDI (#3251): every device node its spec names
    exists, and the spec is regenerated whenever Docker starts.

    The spec names the GPU's ``/dev/dri`` card by number, which a boot can change. A spec naming
    a node that isn't there fails every container that takes the GPU, while the daemon starts,
    and Docker doesn't retry such a start. Nothing is checked on a box with no spec: it doesn't
    hand out its GPU this way."""
    if not spec.exists():
        return []
    results = []
    try:
        named = _cdi_device_nodes(yaml.safe_load(spec.read_text()))
    except (OSError, yaml.YAMLError, ValueError) as e:
        results.append(
            CheckResult(
                name="gpu:cdi-device-nodes",
                category="gpu",
                passed=False,
                message=f"{spec} can't be read as a CDI spec",
                detail=f"{type(e).__name__}: {e}",
                fix_command=_GPU_CDI_FIX,
            )
        )
    else:
        missing = sorted(node for node in named if not Path(node).exists())
        results.append(
            CheckResult(
                name="gpu:cdi-device-nodes",
                category="gpu",
                passed=not missing,
                message=(
                    f"every device node {spec} names exists ({len(named)})"
                    if not missing
                    else f"{spec} names device nodes that don't exist: {', '.join(missing)}"
                ),
                detail=(
                    None
                    if not missing
                    else "containers that take the GPU fail to start until the spec is "
                    "regenerated: sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml"
                ),
                fix_command=None if not missing else _GPU_CDI_FIX,
            )
        )
    # Held to its directives, not its comments: a copy installed before a comment was reworded
    # does the same thing, and needs no sudo to say so.
    installed = dropin.read_text() if dropin.is_file() else None
    current = (
        installed is not None
        and shipped.is_file()
        and _unit_directives(installed) == _unit_directives(shipped.read_text())
    )
    results.append(
        CheckResult(
            name="gpu:cdi-refresh-at-docker-start",
            category="gpu",
            passed=current,
            message=(
                "the CDI spec is regenerated whenever Docker starts"
                if current
                else f"{dropin} is not installed, so a boot that renumbers the GPU's card "
                "leaves its containers down"
                if installed is None
                else f"{dropin} differs from the one this checkout ships"
            ),
            fix_command=None if current else _GPU_CDI_FIX,
        )
    )
    return results


def _unit_directives(text: str) -> list[str]:
    """A systemd unit file's lines that do something: every one that isn't blank or a comment."""
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", ";"))
    ]


def _cdi_device_nodes(document: Any) -> set[str]:
    """Every host device node a CDI spec names: each ``deviceNodes`` entry's ``hostPath``, or
    its ``path`` when it gives no other, at the top level and under each device."""
    if not isinstance(document, dict) or not isinstance(document.get("devices"), list):
        raise ValueError("a CDI spec is an object with a `devices` list")
    edits = [
        document.get("containerEdits"),
        *(d.get("containerEdits") for d in document["devices"]),
    ]
    nodes = set()
    for edit in edits:
        for node in (edit or {}).get("deviceNodes") or []:
            path = node.get("hostPath") or node.get("path")
            if not isinstance(path, str) or not path:
                raise ValueError(f"a device node names no path: {node!r}")
            nodes.add(path)
    return nodes


def _collect_gpu_checks(profile: BootstrapProfile) -> list[CheckResult]:
    has_nvidia = any("nvidia" in dep.name for dep in profile.system_deps)
    return [*check_nvidia_gpu(), *check_gpu_cdi()] if has_nvidia else []


#: systemd's own unit-state word, named rather than compared as a literal: "active" also
#: spells a CycleStatus/FlowState value, and the #380 enum-shadow guard is right to refuse
#: a bare comparison — these are two unrelated vocabularies that happen to share a string.
_SYSTEMD_ACTIVE = "active"
#: ``systemctl is-active``'s exit status for a unit that isn't installed (read on the Spark,
#: systemd 255, 2026-12-10); an installed unit that isn't running answers 3.
_SYSTEMD_NO_SUCH_UNIT = 4


def _systemctl(*args: str) -> tuple[int, str]:
    """Run systemctl, returning ``(returncode, stdout)``; a missing systemctl is rc 127."""
    try:
        proc = subprocess.run(
            ["systemctl", *args], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return proc.returncode, proc.stdout.strip()


def _effective_command(daemon: str) -> str:
    """The daemon's command line **as the kernel has it**, not as the unit declares it.

    #1178 follow-up: ``systemctl show -p ExecStart`` returns the unit's *declared* command,
    and Debian's earlyoom unit declares ``/usr/bin/earlyoom $EARLYOOM_ARGS`` — systemd
    expands that from an ``EnvironmentFile`` at start, so the declaration never contains
    the thresholds. Reading it made the check report "free-swap threshold is unset" against
    a daemon running with exactly the right ones: a readout that could not see what it was
    asking about, reporting a real-looking failure. That is the class this check exists to
    catch, so it must not be the class this check is.

    ``/proc/<MainPID>/cmdline`` is what the process actually got, after every expansion,
    drop-in and override. Falls back to the declared ExecStart when the pid is unreadable,
    which is honest: it is the only thing left to read.
    """
    _, main_pid = _systemctl("show", "-p", "MainPID", "--value", daemon)
    if main_pid.isdigit() and main_pid != "0":
        try:
            raw = Path(f"/proc/{main_pid}/cmdline").read_bytes()
        except OSError:
            raw = b""
        if raw:
            return " ".join(raw.decode("utf-8", "replace").split("\x00")).strip()
    _, exec_start = _systemctl("show", "-p", "ExecStart", "--value", daemon)
    return exec_start


def _earlyoom_thresholds(exec_start: str) -> tuple[int | None, int | None]:
    """The ``-m`` and ``-s`` percentages off the daemon's effective command line.

    Values may be written ``-m 10`` or ``-m10``, and a ``PERCENT[,KILL_PERCENT]`` pair
    takes the first number.
    """
    memory = swap = None
    tokens = exec_start.replace("=", " ").split()
    for i, token in enumerate(tokens):
        for flag, name in (("-m", "memory"), ("-s", "swap")):
            if not token.startswith(flag):
                continue
            raw = token[len(flag) :] or (tokens[i + 1] if i + 1 < len(tokens) else "")
            head = raw.split(",")[0].strip().rstrip("%")
            if not head.isdigit():
                continue
            if name == "memory":
                memory = int(head)
            else:
                swap = int(head)
    return memory, swap


def check_memory_containment(containment: MemoryContainment) -> list[CheckResult]:
    """Is a memory runaway bounded to one process, or does it take the box? (#1178)

    Three findings, because "installed" is not the property that matters. The
    2026-08-29 livelock ran with 23% of swap free the whole time, so an earlyoom at its
    stock ``-s 10`` would have watched the box die without firing — a check that stopped
    at "the daemon is active" would have passed throughout the outage it exists to
    prevent.
    """
    results: list[CheckResult] = []
    daemon = containment.daemon

    rc, state = _systemctl("is-active", daemon)
    active = rc == 0 and state == _SYSTEMD_ACTIVE
    if rc == 127:
        return [
            CheckResult(
                name=f"memory:{daemon}",
                category="memory",
                passed=False,
                heuristic=True,
                message="systemctl unavailable — memory containment cannot be verified here",
            )
        ]
    results.append(
        CheckResult(
            name=f"memory:{daemon}",
            category="memory",
            passed=active,
            message=(
                f"{daemon} is active — a memory runaway is bounded to one process"
                if active
                else f"{daemon} is {state or 'not installed'}: a memory runaway takes the box"
            ),
            fix_command=None if active else f"sudo apt install {containment.package}",
        )
    )

    if active:
        exec_start = _effective_command(daemon)
        memory, swap = _earlyoom_thresholds(exec_start)
        # THE check. Swap must not be able to veto the kill on this box.
        swap_ok = swap is not None and swap >= containment.free_swap_percent
        results.append(
            CheckResult(
                name=f"memory:{daemon} swap threshold",
                category="memory",
                passed=swap_ok,
                message=(
                    f"free-swap threshold {swap}% cannot veto a kill "
                    f"(declared >= {containment.free_swap_percent}%)"
                    if swap_ok
                    else f"free-swap threshold is {swap if swap is not None else 'unset'}%, "
                    f"below the declared {containment.free_swap_percent}% — swap can veto "
                    f"the kill, which is why the 2026-08-29 livelock ran to a power cycle "
                    f"with 23% of swap still free"
                ),
                detail=exec_start or None,
                fix_command=(
                    None
                    if swap_ok
                    else f"set -s {containment.free_swap_percent} in /etc/default/{daemon} "
                    f"and `sudo systemctl restart {daemon}`"
                ),
            )
        )
        if memory is not None and memory != containment.free_memory_percent:
            results.append(
                CheckResult(
                    name=f"memory:{daemon} memory threshold",
                    category="memory",
                    passed=False,
                    heuristic=True,
                    message=(
                        f"free-memory threshold is {memory}%, profile declares "
                        f"{containment.free_memory_percent}%"
                    ),
                )
            )

    if containment.swappiness is not None:
        try:
            proc = subprocess.run(
                ["sysctl", "-n", "vm.swappiness"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            current = proc.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            current = ""
        matches = current.isdigit() and int(current) <= containment.swappiness
        results.append(
            CheckResult(
                name="memory:swappiness",
                category="memory",
                passed=matches,
                heuristic=True,  # mitigation, not containment — never a hard fail
                message=(
                    f"vm.swappiness={current} — the box prefers reclaiming to swapping"
                    if matches
                    else f"vm.swappiness={current or 'unknown'}, declared "
                    f"{containment.swappiness} — swapping is preferred longer, which "
                    f"lengthens a thrash before containment fires"
                ),
                fix_command=(
                    None if matches else f"sudo sysctl -w vm.swappiness={containment.swappiness}"
                ),
            )
        )
    return results


_LIVE_RESTORE_FIX = "./scripts/dev/ops/docker_live_restore.py on"


def check_docker_daemon() -> list[CheckResult]:
    """Does a crash of the Docker daemon leave the deploy running, and has there been one? (#3887)

    Without live-restore, the daemon systemd starts after a crash stops every container that
    outlived it, and ``restart: unless-stopped`` doesn't start those again. On 2026-12-27 that was
    the whole deploy. The running daemon is asked, not its file, which it may not have loaded.
    """
    results: list[CheckResult] = []
    name = "docker:live-restore"
    try:
        proc = subprocess.run(
            ["docker", "info", "--format", "{{.LiveRestoreEnabled}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        answer = proc.stdout.strip() if proc.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        answer = ""
    if answer not in ("true", "false"):
        results.append(
            CheckResult(
                name=name,
                category="docker",
                passed=False,
                heuristic=True,
                message="the Docker daemon doesn't answer, so its live-restore can't be read",
            )
        )
    else:
        on = answer == "true"
        results.append(
            CheckResult(
                name=name,
                category="docker",
                passed=on,
                message=(
                    "live-restore is on: the containers keep running if the Docker daemon crashes"
                    if on
                    else "live-restore is off: a crash of the Docker daemon stops every container, "
                    "and nothing starts them again"
                ),
                fix_command=None if on else _LIVE_RESTORE_FIX,
            )
        )

    rc, restarts = _systemctl("show", "docker.service", "--property=NRestarts", "--value")
    if rc == 0 and restarts.isdigit() and int(restarts) > 0:
        times = "once" if restarts == "1" else f"{restarts} times"
        results.append(
            CheckResult(
                name="docker:daemon-crashes",
                category="docker",
                passed=False,
                heuristic=True,  # it is over; what it left is what the other checks read
                message=(
                    f"the Docker daemon has ended by itself {times} since it was last started by "
                    "the boot or by hand"
                ),
                detail="journalctl -u docker | grep -E 'panic|Failed with result'",
            )
        )
    return results


#: The memory watchdog's host unit (``infra/systemd/``), installed by ``install_host_unit.sh``.
MEMORY_WATCHDOG_UNIT = "squadops-memory-watchdog"


def _main_checkout() -> Path:
    """The checkout the deploy is composed from, also when the doctor runs from a worktree."""
    main = REPO
    try:
        proc = subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            main = Path(proc.stdout.strip()).parent
    except (OSError, subprocess.TimeoutExpired):
        pass  # no git: this checkout itself
    return main


def _watchdog_records() -> Path:
    """Where the watchdog writes."""
    return _main_checkout() / "var" / "engine_switch"


def _deploy_records_ollama() -> bool:
    """Whether the deploy's ``.env`` names Ollama as its engine, read as ``engine_switch.py``
    reads it. A ``.env`` that isn't there or can't be read names nothing: ``False``."""
    try:
        lines = (_main_checkout() / ".env").read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    files = next(
        (line.split("=", 1)[1] for line in lines if line.startswith("COMPOSE_FILE=")),
        "docker-compose.yml",
    )
    return TENSORFOLD_OVERLAY not in files.strip().strip("'\"").split(":")


def _nothing_left_to_bring_back() -> bool:
    """``engine_switch.py restore``'s own test: TensorFold runs, or Ollama serves a deploy that
    records it. A running Ollama alone can be what a switch left behind when it failed to move
    the clients."""
    return _container_running(TENSORFOLD_CONTAINER) or (
        _container_running(OLLAMA_CONTAINER) and _deploy_records_ollama()
    )


def _container_running(name: str) -> bool:
    """A docker that can't be asked answers ``False``."""
    try:
        proc = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", name],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _engine_left_stopped() -> dict[str, Any] | None:
    """The watchdog's ``left_stopped`` line, while it still holds (SIP-0111 §9zd): nothing it
    recorded since says the engine was restored, and there is still something to bring back."""
    for record in sorted(_watchdog_records().glob("*-watchdog.jsonl"), reverse=True):
        try:
            lines = record.read_text().splitlines()
        except OSError:
            continue
        for text in reversed(lines):
            try:
                line = json.loads(text)
                event = line["event"]
            except (ValueError, KeyError, TypeError):
                continue
            if event in ("restored", "restored_not_recorded"):
                return None
            if event == "left_stopped":
                return None if _nothing_left_to_bring_back() else line
    return None


def check_memory_watchdog() -> CheckResult:
    """Is the memory watchdog running beside TensorFold, and has it left the engine stopped?
    (#3578, #3910)

    It kills TensorFold under memory pressure and then starts it again on the same recipe, once
    an hour at most (SIP-0111 §9zd). When it doesn't bring it back, this fails with the reason
    and the command that starts it; when it did and the deploy isn't recorded, with the command
    that records it. Its install needs sudo once, so it is a deliberate step and not bootstrap's,
    and nothing read the result: the Spark served on TensorFold from 2026-10-13 to 2026-12-10
    with the unit never installed, while the runbook said it was always on.
    """
    unit = f"{MEMORY_WATCHDOG_UNIT}.service"
    name = f"memory:{MEMORY_WATCHDOG_UNIT}"
    stopped = _engine_left_stopped()
    if stopped is not None:
        recipe = stopped.get("recipe") or "infra/tensorfold/recipes/<recipe>.yaml"
        return CheckResult(
            name=name,
            category="memory",
            passed=False,
            message=(
                "the memory watchdog left TensorFold stopped "
                f"({stopped.get('reason', 'no reason recorded')}, at {stopped.get('at', '?')})"
            ),
            fix_command=f"./scripts/dev/ops/engine_switch.py to-tensorfold {recipe}",
        )
    unrecorded = _watchdog_records() / "deploy_unrecorded"
    if unrecorded.is_file():
        return CheckResult(
            name=name,
            category="memory",
            passed=False,
            message=(
                "TensorFold was started again after the memory watchdog's kill, and the deploy "
                f"was not recorded (at {unrecorded.read_text().strip() or '?'})"
            ),
            fix_command="./scripts/dev/ops/record_deploy.sh",
        )
    rc, state = _systemctl("is-active", unit)
    if rc == 127:
        return CheckResult(
            name=name,
            category="memory",
            passed=False,
            heuristic=True,
            message="systemctl unavailable — the memory watchdog cannot be verified here",
        )
    active = rc == 0 and state == _SYSTEMD_ACTIVE
    # systemctl answers a unit it has never heard of "inactive" too, with its own exit status.
    found = "not installed" if rc == _SYSTEMD_NO_SUCH_UNIT else (state or "in an unknown state")
    return CheckResult(
        name=name,
        category="memory",
        passed=active,
        message=(
            "the memory watchdog is active — TensorFold is killed under memory pressure and "
            "started again"
            if active
            else f"the memory watchdog is {found} while the deploy serves on TensorFold: "
            "nothing kills it under memory pressure or starts it again"
        ),
        fix_command=(
            None if active else f"./scripts/dev/ops/install_host_unit.sh {MEMORY_WATCHDOG_UNIT}"
        ),
    )


def _collect_memory_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """Only for a profile that declares containment — mirrors how the GPU checks gate on
    an nvidia dependency. A laptop profile makes no claim and is asked nothing. The watchdog
    is asked of a profile that serves on TensorFold, the one engine it acts on (#3578)."""
    results: list[CheckResult] = []
    if profile.memory_containment is not None:
        results.extend(check_memory_containment(profile.memory_containment))
    if _serves_on_tensorfold(profile):
        results.append(check_memory_watchdog())
    return results


#: How long one holder's measurement may take. A directory of model checkpoints is a few large
#: files and reads in well under a second; a slow one is reported as unmeasured, never waited on.
_HOLDER_MEASURE_TIMEOUT_S = 20


def _directory_bytes(path: Path) -> int | None:
    """A directory's size as ``du`` reads it, or ``None`` when it can't be read in time. ``-sk``
    is the form BSD and GNU share (#2402)."""
    try:
        done = subprocess.run(
            ["du", "-sk", str(path)],
            capture_output=True,
            text=True,
            timeout=_HOLDER_MEASURE_TIMEOUT_S,
        )
        # du exits non-zero when one entry inside was unreadable, and still prints its total.
        return int(done.stdout.split()[0]) * 1024
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None


def _gb(size: int) -> str:
    return f"{size / 10**9:.0f} GB"


def check_disk_floor(
    floor: DiskFloor,
    *,
    free_bytes: Callable[[str], int] | None = None,
) -> CheckResult:
    """Is the box above its disk floor? (#3581)

    ``/health/host`` reported the Spark ``below_floor`` and nothing read it: the launch gate,
    the doctor and the loaded checks all passed. This is the reader. Under the floor it names
    what holds the space, largest first, because the weekly Docker reclaim no longer restores
    the floor and the rest is a person's to remove.
    """
    name = "disk:floor"
    try:
        free = free_bytes(floor.path) if free_bytes else shutil.disk_usage(floor.path).free
    except OSError as exc:
        return CheckResult(
            name=name,
            category="disk",
            passed=False,
            message=f"the free space of {floor.path} couldn't be read ({exc})",
        )
    if free >= DISK_FLOOR_BYTES:
        return CheckResult(
            name=name,
            category="disk",
            passed=True,
            message=f"{_gb(free)} free on {floor.path}, above the {_gb(DISK_FLOOR_BYTES)} floor",
        )
    sizes = {holder: _directory_bytes(Path(holder).expanduser()) for holder in floor.holders}
    measured = sorted(
        ((size, holder) for holder, size in sizes.items() if size is not None), reverse=True
    )
    held = [f"{holder} {_gb(size)}" for size, holder in measured]
    held += [f"{holder} unmeasured" for holder, size in sizes.items() if size is None]
    return CheckResult(
        name=name,
        category="disk",
        passed=False,
        message=(
            f"{_gb(free)} free on {floor.path}, under the {_gb(DISK_FLOOR_BYTES)} floor by "
            f"{_gb(DISK_FLOOR_BYTES - free)}. What holds the space: {'; '.join(held)}"
        ),
        fix_command="./scripts/dev/ops/prune_docker.sh  # then docs/ops/host_disk.md",
    )


def _collect_disk_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """Only for a profile whose box runs under the floor (the Spark's)."""
    return [check_disk_floor(profile.disk_floor)] if profile.disk_floor is not None else []


def _collect_leftovers_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """What finished work left here (#3881). Each is a warning and never a failure: a leftover
    breaks nothing, and whether it goes is a person's decision."""
    results = []
    for what, read in LEFTOVER_READERS.items():
        found = read(REPO)
        results.append(
            CheckResult(
                name=f"leftovers:{what.replace(' ', '-')}",
                category="leftovers",
                passed=found is None,
                message=found.message if found else f"no leftover {what}",
                detail=f"Look: {found.look}" if found else None,
                heuristic=True,
            )
        )
    return results


def _collect_auth_checks(profile: BootstrapProfile) -> list[CheckResult]:
    return [check_auth_token()]


def _collect_broker_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """Broker hygiene, only when the profile declares the rabbitmq service —
    mirrors how the GPU checks gate on an nvidia dependency."""
    broker_svc = next((svc for svc in profile.docker_services if svc.name == "rabbitmq"), None)
    if broker_svc is None:
        return []
    return check_broker_hygiene(broker_svc.name)


def _collect_verification_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """SIP-0096 §8: report which tooling-backed framework checks can execute here.

    Deployment-scoped (not per cycle-request profile): for each framework check
    that needs external tooling, is that tooling provisioned in this deployment
    (``agents/instances/*/pinned-tools.txt``)? This is the same resolution the
    create-time preflight parity uses, so doctor's report agrees with the runtime
    reject (§8 parity). Checks with no external tooling are always executable and
    reported only implicitly (nothing to verify). Unresolvable provisioning →
    heuristic pass (never red when it cannot verify — the broker pattern)."""

    provisioned = resolve_provisioned_tooling()
    results: list[CheckResult] = []
    for check in FRAMEWORK_CHECKS.values():
        if not check.required_tooling:
            continue
        needs = ", ".join(check.required_tooling)
        if provisioned is None:
            results.append(
                CheckResult(
                    name=f"check_tooling:{check.check_id}",
                    category="verification",
                    passed=True,
                    heuristic=True,
                    message=f"{check.check_id} needs {needs} — provisioning could not be resolved",
                )
            )
            continue
        missing = [t for t in check.required_tooling if t not in provisioned]
        if missing:
            results.append(
                CheckResult(
                    name=f"check_tooling:{check.check_id}",
                    category="verification",
                    passed=False,
                    message=(
                        f"{check.check_id} requires {', '.join(missing)}, not provisioned — "
                        f"a profile requiring it is rejected at create-time preflight"
                    ),
                    detail="Provisioned via agents/instances/<role>/pinned-tools.txt",
                    fix_command="Name the tool in the role's pinned-tools.txt and rebuild",
                )
            )
        else:
            results.append(
                CheckResult(
                    name=f"check_tooling:{check.check_id}",
                    category="verification",
                    passed=True,
                    message=f"{check.check_id} tooling provisioned ({needs})",
                )
            )
    return results


# ---------------------------------------------------------------------------
# Sandbox checks (SIP-0102 phase 102.2c)
# ---------------------------------------------------------------------------


def _fetch_sandbox_report(service_url: str) -> dict | None:
    """Best-effort GET of the sandbox service's /health environment block;
    None ⇒ unverifiable (the decision warns, never blocks on missing
    evidence)."""
    import httpx

    try:
        response = httpx.get(f"{service_url.rstrip('/')}/health", timeout=2.0)
        if response.status_code == 200:
            return response.json().get("environment")
    except (httpx.HTTPError, ValueError):
        pass
    return None


def _collect_sandbox_checks(profile: BootstrapProfile) -> list[CheckResult]:
    """Sandbox environment reconciliation — the SAME decision the cycle-create
    preflight applies (SIP-0102 102.2c), rendered as doctor results, so
    doctor and create-time never disagree."""
    # deferred (optional): loads fastapi, which the base install lacks
    from squadops.sandbox.main import sandbox_config_from_env

    try:
        cfg = sandbox_config_from_env()
    except ValueError as exc:
        return [
            CheckResult(
                name="sandbox_config",
                category="sandbox",
                passed=False,
                message=f"sandbox configuration is invalid: {exc}",
            )
        ]
    if cfg.provider != "docker":
        return [
            CheckResult(
                name="sandbox_dormant",
                category="sandbox",
                passed=True,
                message="sandbox provider is 'noop' (dormant) — nothing to verify",
            )
        ]
    try:
        expected: str | None = get_environment_contract(cfg.environment).contract_id()
    except ValueError:
        expected = None
    decision = sandbox_environment_decision(
        provider=cfg.provider,
        expected_contract_id=expected,
        report=_fetch_sandbox_report(cfg.service_url),
    )
    results = [
        CheckResult(
            name=f.code,
            category="sandbox",
            passed=False,
            message=f.message,
            fix_command=(
                "./scripts/dev/build_sandbox_env_image.sh"
                if f.code == "sandbox_image_missing"
                else None
            ),
        )
        for f in decision.blocking
    ]
    results += [
        CheckResult(
            name=f.code,
            category="sandbox",
            passed=False,
            message=f.message,
            heuristic=True,  # warn-and-allow parity with create-time preflight
        )
        for f in decision.warnings
    ]
    if not results:
        results.append(
            CheckResult(
                name="sandbox_environment",
                category="sandbox",
                passed=True,
                message=(
                    f"sandbox environment verified (contract {expected[:12]}…, image present)"
                ),
            )
        )
    return results


def check_deploy_credentials(env_path: Path | None = None) -> CheckResult:
    """#2006: every credential the deploy holds is its own. Fails naming each one that is missing
    from ``.env`` or holds a value the repository has committed: the same on every deploy, and
    readable by anyone who can read the repository. Fails first on a ``.env`` that another account
    on the host can read, since it holds every one of them."""

    path = env_path or REPO / ".env"
    found = problems(load_registry(), read_env(path))
    mode = readable_by_others(path)
    if mode is not None:
        return CheckResult(
            name="deploy_credentials",
            category="credentials",
            passed=False,
            message=f".env is readable by accounts other than its owner (mode {mode:o})"
            + (f"; {len(found)} credential(s) are not the deploy's own" if found else ""),
            detail="\n".join(found),
            fix_command=f"chmod 600 {path}",
        )
    if not found:
        return CheckResult(
            name="deploy_credentials",
            category="credentials",
            passed=True,
            message="every credential is the deploy's own",
        )
    return CheckResult(
        name="deploy_credentials",
        category="credentials",
        passed=False,
        message=f"{len(found)} credential(s) are not the deploy's own",
        detail="\n".join(found),
        fix_command="see docs/ops/credential_rotation.md",
    )


def _collect_credentials_checks(profile: BootstrapProfile) -> list[CheckResult]:
    return [check_deploy_credentials()]


# ---------------------------------------------------------------------------
# The remote-execution worker as a service (SIP-0117 R5.7; #3046)
# ---------------------------------------------------------------------------

_WORKER_FIX = (
    "python scripts/dev/worker_service.py install --env-file ~/.config/squadops/worker.env"
)


def _worker_result(name: str, passed: bool, message: str, fix: str | None = None) -> CheckResult:
    return CheckResult(
        name=f"worker:{name}",
        category="worker",
        passed=passed,
        message=message,
        fix_command=None if passed else fix,
    )


#: launchd's own word for a job whose process is up, named for the reason ``_SYSTEMD_ACTIVE`` is:
#: "running" also spells run and task statuses, an unrelated vocabulary (#380).
_LAUNCHD_RUNNING = "running"


def check_worker_service(
    home: Path | None = None, library: Path = Path("/Library")
) -> list[CheckResult]:
    """The worker's service, on a Mac that installed it (#3046). A Mac that didn't is asked
    nothing, as a profile with no memory containment is. Reads only what is on this Mac: the
    agent, its settings, the provider's own checks of its tool, and the status the worker
    records. The runtime is never called from here: the worker connects outward, and its host
    reads what the worker says the runtime last answered."""
    paths = ServicePaths(home or Path.home(), library)
    try:
        settings = installed_settings(paths)
    except (OSError, ValueError) as e:
        return [_worker_result("service", False, f"the agent can't be read: {e}", _WORKER_FIX)]
    if settings is None:
        return []
    results = [_worker_service_state(LABEL)]
    config = _worker_config(settings)
    if isinstance(config, CheckResult):
        return [*results, config]
    results.append(
        _worker_result("config", True, f"worker {config.worker_id} serves {config.provider}")
    )
    results.extend(_worker_provider_checks(config))
    results.append(_worker_registered(config))
    return results


def _worker_service_state(label: str) -> CheckResult:
    try:
        proc = subprocess.run(
            ["launchctl", "print", f"gui/{os.getuid()}/{label}"],
            capture_output=True, text=True, timeout=10, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as e:
        return _worker_result("service", False, f"launchctl can't be asked: {e}")
    if proc.returncode != 0:
        return _worker_result("service", False, f"{label} isn't loaded", _WORKER_FIX)
    fields = dict(
        line.strip().split(" = ", 1)
        for line in proc.stdout.splitlines()
        if " = " in line and line.startswith("\t") and not line.startswith("\t\t")
    )
    state, pid = fields.get("state", "unknown"), fields.get("pid")
    if state != _LAUNCHD_RUNNING:
        why = fields.get("last exit code", "unknown")
        return _worker_result(
            "service", False, f"{label} is {state}, and its last exit was {why}", _WORKER_FIX
        )
    return _worker_result("service", True, f"{label} is running (pid {pid})")


def _worker_config(settings: dict[str, str]):
    """The worker's config as the agent will start it, its secret's reference resolved (the
    value is never kept), or the failed check."""
    try:
        config = worker_config(settings)
    except ValueError as e:
        return _worker_result("config", False, str(e), _WORKER_FIX)
    try:
        manager = secret_manager_from_env(settings)
        if manager is None or not manager.resolve(config.client_secret):
            return _worker_result(
                "config", False, "the client's secret reference resolves to nothing", _WORKER_FIX
            )
    except Exception as e:  # noqa: BLE001 - whichever way the reference fails is the finding
        return _worker_result(
            "config", False, f"the client's secret reference doesn't resolve: {e}", _WORKER_FIX
        )
    return config


def _worker_provider_checks(config) -> list[CheckResult]:
    from adapters.remote_execution.factory import provider_host_checks

    try:
        checks = provider_host_checks(config.provider, config.provider_settings())
    except ValueError as e:
        return [_worker_result("provider", False, str(e))]
    return [_worker_result(c.name, c.passed, c.message) for c in checks]


def _worker_registered(config, now: datetime | None = None) -> CheckResult:
    """Registered with the runtime, and answered by it within one lease: the worker's own
    record of both."""
    path = Path(config.status_file).expanduser()
    try:
        status = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _worker_result("registered", False, f"the worker has recorded no status at {path}")
    except (OSError, ValueError) as e:
        return _worker_result("registered", False, f"its status at {path} can't be read: {e}")
    if status.get("tool_ready") is False:
        return _worker_result(
            "registered", False, f"the worker's tool couldn't be reset: {status['tool_note']}"
        )
    if not status.get("session_id"):
        why = status.get("last_unreachable") or "it hasn't registered yet"
        return _worker_result(
            "registered", False, f"not registered with {status.get('runtime_api_url')}: {why}"
        )
    _heartbeat, lease = cadence()
    now = now or datetime.now(UTC)
    answered = datetime.fromisoformat(status["last_answer_at"])
    unreachable = status.get("last_unreachable_at")
    if unreachable and datetime.fromisoformat(unreachable) > answered:
        return _worker_result(
            "registered",
            False,
            f"{status['runtime_api_url']} hasn't answered since "
            f"{answered.isoformat(timespec='seconds')}: {status['last_unreachable']}",
        )
    if now - answered > lease:
        return _worker_result(
            "registered",
            False,
            f"the worker last heard from {status['runtime_api_url']} at "
            f"{answered.isoformat(timespec='seconds')}, more than a lease ago: is it running?",
        )
    return _worker_result(
        "registered",
        True,
        f"session {status['session_id']} with {status['runtime_api_url']}, answered at "
        f"{answered.isoformat(timespec='seconds')}",
    )


def _collect_worker_checks(profile: BootstrapProfile) -> list[CheckResult]:
    return check_worker_service()


_CHECK_REGISTRY: list[tuple[str, Callable[[BootstrapProfile], list[CheckResult]]]] = [
    ("python", _collect_python_checks),
    ("platform", _collect_platform_checks),
    ("tools", _collect_tools_checks),
    ("docker", _collect_docker_checks),
    ("database", _collect_database_checks),
    ("models", _collect_models_checks),
    ("squad", _collect_squad_checks),
    ("gpu", _collect_gpu_checks),
    ("memory", _collect_memory_checks),
    ("disk", _collect_disk_checks),
    ("leftovers", _collect_leftovers_checks),
    ("auth", _collect_auth_checks),
    ("broker", _collect_broker_checks),
    ("verification", _collect_verification_checks),
    ("sandbox", _collect_sandbox_checks),
    ("credentials", _collect_credentials_checks),
    ("worker", _collect_worker_checks),
]

VALID_CATEGORIES = tuple(category for category, _collect in _CHECK_REGISTRY)


def _collected(
    category: str,
    collect: Callable[[BootstrapProfile], list[CheckResult]],
    profile: BootstrapProfile,
) -> list[CheckResult]:
    """A category's results. One that raises is a failed check naming the error, and the
    categories after it still answer (#3724)."""
    try:
        return collect(profile)
    except Exception as e:  # noqa: BLE001 - whatever a check raises is what this box has to show
        # The line of the check, not of the library call under it.
        where = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == __file__][-1]
        return [
            CheckResult(
                name=f"{category}:stopped",
                category=category,
                passed=False,
                message=f"the {category} checks stopped on an error: {type(e).__name__}: {e}",
                detail=f"in {where.name}, {where.filename}:{where.lineno}",
            )
        ]


def run_checks(
    profile: BootstrapProfile,
    *,
    category: str | None = None,
) -> list[CheckResult]:
    """Run all applicable checks for a profile.

    Args:
        profile: The bootstrap profile to validate against.
        category: If set, only run checks in this category.

    Returns:
        List of CheckResult in execution order.
    """
    results: list[CheckResult] = []
    for cat, collect_fn in _CHECK_REGISTRY:
        if category is None or category == cat:
            results.extend(_collected(cat, collect_fn, profile))
    return results
