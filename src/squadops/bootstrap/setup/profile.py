"""Bootstrap profile schema and loading (SIP-0081).

Defines the BootstrapProfile frozen dataclass and strict v1 schema validation.
Profile YAML is the authoritative source of environment requirements (R1/R3 in plan).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 1

VALID_INSTALL_METHODS = frozenset({"brew", "apt", "bundled", "script", "manual", "none"})
VALID_HEALTHCHECK_TYPES = frozenset({"http", "tcp", "docker_health"})
VALID_PYTHON_MANAGERS = frozenset({"pyenv", "system"})
VALID_PLATFORMS = frozenset({"darwin", "linux"})
VALID_ENGINES = frozenset({"ollama", "tensorfold"})

_BOOTSTRAP_PROFILES_DIR = Path(__file__).resolve().parents[4] / "config" / "profiles" / "bootstrap"

# Top-level keys allowed in v1 schema (unknown fields are rejected).
_ALLOWED_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "name",
        "description",
        "platform",
        "python",
        "system_deps",
        "docker_services",
        "ollama_models",
        "deployment_profile",
        "squad_profile",
        "memory_containment",
        "inference_engine",
        "disk_floor",
        "docker_live_restore",
    }
)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class BootstrapProfileError(Exception):
    """Raised when a bootstrap profile fails validation."""


# ---------------------------------------------------------------------------
# Domain models (frozen dataclasses)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlatformSpec:
    os: str
    min_version: str | None = None
    distro: str | None = None
    distro_min_version: str | None = None


@dataclass(frozen=True)
class PythonSpec:
    version: str
    manager: str
    extras: list[str] = field(default_factory=list)
    test_deps: str | None = None


@dataclass(frozen=True)
class SystemDep:
    name: str
    install: str
    check: str | None = None
    package: str | None = None
    cask: bool = False
    required: bool = True
    confirm: bool = False


@dataclass(frozen=True)
class DockerService:
    name: str
    healthcheck: str
    port: int | None = None
    endpoint: str | None = None
    timeout_seconds: int = 30


@dataclass(frozen=True)
class OllamaModelExact:
    name: str
    required: bool = True


@dataclass(frozen=True)
class OllamaModelAlternative:
    required_one_of: list[str]
    tier: str | None = None


OllamaModel = OllamaModelExact | OllamaModelAlternative


@dataclass(frozen=True)
class InferenceEngine:
    """The engine the deploy serves its models with (SIP-0111, G4).

    Absent means Ollama, as every profile ran before the cutover. ``tensorfold`` names the frozen
    recipe bootstrap installs (``tensorfold_install.py``) and switches to once the services are up
    (``engine_switch.py to-tensorfold``). Ollama stays installed beside it, stopped: it is the
    rollback, and the switch back needs nothing installed.

    ``served_id`` is the recipe's: the one model a TensorFold deploy serves, since the adapter
    refuses any other (SIP-0111 §5.3). Doctor's squad check reads it (#2229)."""

    engine: str
    recipe: str | None = None
    served_id: str | None = None


@dataclass(frozen=True)
class DiskFloor:
    """The box runs under a disk floor, and these are the directories that hold its space (#3581).

    The floor itself is ``squadops.campaigns.box.DISK_FLOOR_BYTES``, the one number
    ``/health/host`` reports against. A profile declares only that its box runs under it, where
    it is read, and what to show a person when the box is under it: on 2026-12-10 the Spark sat
    under its floor straight after a full Docker reclaim, because the growth was model
    checkpoints, which no reclaim touches and nothing named.
    """

    #: The filesystem whose free space is read.
    path: str
    #: Directories measured when the box is under its floor, ``~`` expanded.
    holders: tuple[str, ...]


@dataclass(frozen=True)
class MemoryContainment:
    """What stops a memory runaway from taking the whole box (#1178).

    The kernel's OOM killer does not fire during thrash, because swap is technically
    still available — so an oversized allocation does not produce one dead process and a
    live box, it produces a box that pages in and out indefinitely and answers nothing.
    On 2026-08-29 that was 95 minutes unreachable, ~800 MB free the entire time, ended by
    a power cycle.

    ``free_swap_percent`` is the field that incident forced. A userspace OOM daemon
    normally kills only when available memory AND free swap are both under their
    thresholds; the livelock ran with **23% of swap still free from the cliff to the
    power cycle**, so a swap-gated threshold would never have fired. Declaring it at 100
    makes swap unable to veto the kill, which is what this box needs and what a default
    install does not do.
    """

    daemon: str
    package: str
    free_memory_percent: int
    free_swap_percent: int
    swappiness: int | None = None


@dataclass(frozen=True)
class BootstrapProfile:
    schema_version: int
    name: str
    description: str
    platform: PlatformSpec
    python: PythonSpec
    system_deps: list[SystemDep] = field(default_factory=list)
    docker_services: list[DockerService] = field(default_factory=list)
    ollama_models: list[OllamaModel] = field(default_factory=list)
    deployment_profile: str | None = None
    squad_profile: str | None = None
    memory_containment: MemoryContainment | None = None
    disk_floor: DiskFloor | None = None
    inference_engine: InferenceEngine | None = None
    #: The Docker daemon keeps its containers running when it crashes (#3887). False makes no claim.
    docker_live_restore: bool = False


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _validate_system_dep(dep_data: dict, index: int) -> SystemDep:
    """Validate and construct a SystemDep from raw YAML dict."""
    name = dep_data.get("name")
    if not name:
        raise BootstrapProfileError(f"system_deps[{index}]: 'name' is required")

    install = dep_data.get("install")
    if not install:
        raise BootstrapProfileError(f"system_deps[{index}] ({name}): 'install' is required")
    if install not in VALID_INSTALL_METHODS:
        raise BootstrapProfileError(
            f"system_deps[{index}] ({name}): invalid install method '{install}', "
            f"must be one of {sorted(VALID_INSTALL_METHODS)}"
        )

    cask = dep_data.get("cask", False)
    if cask and install != "brew":
        raise BootstrapProfileError(
            f"system_deps[{index}] ({name}): 'cask: true' is only valid with 'install: brew'"
        )

    package = dep_data.get("package")
    if install in ("brew", "apt") and not package:
        raise BootstrapProfileError(
            f"system_deps[{index}] ({name}): 'package' is required when install is '{install}'"
        )

    check = dep_data.get("check")
    if install != "none" and not check:
        raise BootstrapProfileError(
            f"system_deps[{index}] ({name}): 'check' is required when install is not 'none'"
        )

    return SystemDep(
        name=name,
        install=install,
        check=check,
        package=package,
        cask=cask,
        required=dep_data.get("required", True),
        confirm=dep_data.get("confirm", False),
    )


def _validate_inference_engine(raw: dict | None) -> InferenceEngine | None:
    """Validate the optional ``inference_engine`` block (SIP-0111). TensorFold needs its recipe,
    a frozen one in the repository: bootstrap installs exactly what it pins, and an unfrozen
    recipe is one no gate measured."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BootstrapProfileError("inference_engine: must be a mapping")
    engine = raw.get("engine")
    if engine not in VALID_ENGINES:
        raise BootstrapProfileError(
            f"inference_engine: 'engine' must be one of {sorted(VALID_ENGINES)}, got {engine!r}"
        )
    recipe = raw.get("recipe")
    if engine == "ollama":
        if recipe is not None:
            raise BootstrapProfileError("inference_engine: Ollama takes no 'recipe'")
        return InferenceEngine(engine)
    if not recipe:
        raise BootstrapProfileError("inference_engine: TensorFold needs its 'recipe'")
    path = _BOOTSTRAP_PROFILES_DIR.parents[2] / str(recipe)
    if not path.is_file():
        raise BootstrapProfileError(f"inference_engine: recipe {recipe} does not exist")
    doc = yaml.safe_load(path.read_text()) or {}
    if not str(doc.get("status", "")).startswith("frozen"):
        raise BootstrapProfileError(f"inference_engine: recipe {recipe} is not frozen")
    if not doc.get("served_id"):
        raise BootstrapProfileError(f"inference_engine: recipe {recipe} names no served_id")
    return InferenceEngine(engine, str(recipe), str(doc["served_id"]))


def _validate_disk_floor(raw: dict | None) -> DiskFloor | None:
    """Validate the optional ``disk_floor`` block (#3581). Absent means the profile's box runs
    under no floor, and the doctor asks nothing."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BootstrapProfileError("disk_floor: must be a mapping")
    unknown = sorted(set(raw) - {"path", "holders"})
    if unknown:
        raise BootstrapProfileError(f"disk_floor: unknown keys {unknown}")
    path, holders = raw.get("path"), raw.get("holders")
    if not isinstance(path, str) or not path:
        raise BootstrapProfileError("disk_floor: 'path' is required")
    if not isinstance(holders, list) or not holders:
        raise BootstrapProfileError(
            "disk_floor: 'holders' is required: the directories a person is shown when the "
            "box is under its floor"
        )
    for holder in holders:
        if not isinstance(holder, str) or not holder:
            raise BootstrapProfileError(f"disk_floor: a holder must be a path, got {holder!r}")
    return DiskFloor(path=path, holders=tuple(holders))


def _validate_memory_containment(raw: dict | None) -> MemoryContainment | None:
    """Validate the optional ``memory_containment`` block (#1178).

    Absent means the profile makes no claim, and the doctor asks nothing — a laptop
    profile has no business declaring an OOM daemon. Present means every field is
    required: a partial declaration would let a threshold default silently, and the
    thresholds are the whole point (see :class:`MemoryContainment`).
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BootstrapProfileError("memory_containment: must be a mapping")

    required = ("daemon", "package", "free_memory_percent", "free_swap_percent")
    for key in required:
        if raw.get(key) in (None, ""):
            raise BootstrapProfileError(f"memory_containment: '{key}' is required")

    for key in ("free_memory_percent", "free_swap_percent", "swappiness"):
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100:
            raise BootstrapProfileError(
                f"memory_containment: '{key}' must be an integer percentage 0-100, got {value!r}"
            )

    return MemoryContainment(
        daemon=str(raw["daemon"]),
        package=str(raw["package"]),
        free_memory_percent=int(raw["free_memory_percent"]),
        free_swap_percent=int(raw["free_swap_percent"]),
        swappiness=raw.get("swappiness"),
    )


def _validate_docker_live_restore(raw: object) -> bool:
    """``docker_live_restore`` is a yes or a no: ``"false"`` in quotes would read as a yes."""
    if not isinstance(raw, bool):
        raise BootstrapProfileError(f"docker_live_restore: must be true or false, got {raw!r}")
    return raw


def _validate_docker_service(svc_data: dict, index: int) -> DockerService:
    """Validate and construct a DockerService from raw YAML dict."""
    name = svc_data.get("name")
    if not name:
        raise BootstrapProfileError(f"docker_services[{index}]: 'name' is required")

    healthcheck = svc_data.get("healthcheck")
    if not healthcheck:
        raise BootstrapProfileError(f"docker_services[{index}] ({name}): 'healthcheck' is required")
    if healthcheck not in VALID_HEALTHCHECK_TYPES:
        raise BootstrapProfileError(
            f"docker_services[{index}] ({name}): invalid healthcheck '{healthcheck}', "
            f"must be one of {sorted(VALID_HEALTHCHECK_TYPES)}"
        )

    endpoint = svc_data.get("endpoint")
    if healthcheck == "http" and not endpoint:
        raise BootstrapProfileError(
            f"docker_services[{index}] ({name}): 'endpoint' is required for healthcheck 'http'"
        )

    port = svc_data.get("port")
    if healthcheck == "tcp" and port is None:
        raise BootstrapProfileError(
            f"docker_services[{index}] ({name}): 'port' is required for healthcheck 'tcp'"
        )

    return DockerService(
        name=name,
        healthcheck=healthcheck,
        port=port,
        endpoint=endpoint,
        timeout_seconds=svc_data.get("timeout_seconds", 30),
    )


def _validate_ollama_model(model_data: dict, index: int) -> OllamaModel:
    """Validate and construct an OllamaModel from raw YAML dict."""
    if "required_one_of" in model_data:
        alternatives = model_data["required_one_of"]
        if not isinstance(alternatives, list) or len(alternatives) == 0:
            raise BootstrapProfileError(
                f"ollama_models[{index}]: 'required_one_of' must be a non-empty list"
            )
        return OllamaModelAlternative(
            required_one_of=alternatives,
            tier=model_data.get("tier"),
        )

    name = model_data.get("name")
    if not name:
        raise BootstrapProfileError(
            f"ollama_models[{index}]: 'name' is required for exact model requirements"
        )
    return OllamaModelExact(
        name=name,
        required=model_data.get("required", True),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _parse_platform_spec(name: str, raw: dict) -> PlatformSpec:
    """Parse and validate the platform section of a bootstrap profile."""
    platform_raw = raw.get("platform")
    if not platform_raw or not isinstance(platform_raw, dict):
        raise BootstrapProfileError(f"Profile '{name}': 'platform' mapping is required")

    platform_os = platform_raw.get("os")
    if not platform_os:
        raise BootstrapProfileError(f"Profile '{name}': 'platform.os' is required")
    if platform_os not in VALID_PLATFORMS:
        raise BootstrapProfileError(
            f"Profile '{name}': invalid platform.os '{platform_os}', "
            f"must be one of {sorted(VALID_PLATFORMS)}"
        )

    return PlatformSpec(
        os=platform_os,
        min_version=platform_raw.get("min_version"),
        distro=platform_raw.get("distro"),
        distro_min_version=platform_raw.get("distro_min_version"),
    )


def _parse_python_spec(name: str, raw: dict) -> PythonSpec:
    """Parse and validate the python section of a bootstrap profile."""
    python_raw = raw.get("python")
    if not python_raw or not isinstance(python_raw, dict):
        raise BootstrapProfileError(f"Profile '{name}': 'python' mapping is required")

    python_version = python_raw.get("version")
    if not python_version:
        raise BootstrapProfileError(f"Profile '{name}': 'python.version' is required")

    python_manager = python_raw.get("manager")
    if not python_manager:
        raise BootstrapProfileError(f"Profile '{name}': 'python.manager' is required")
    if python_manager not in VALID_PYTHON_MANAGERS:
        raise BootstrapProfileError(
            f"Profile '{name}': invalid python.manager '{python_manager}', "
            f"must be one of {sorted(VALID_PYTHON_MANAGERS)}"
        )

    return PythonSpec(
        version=python_version,
        manager=python_manager,
        extras=python_raw.get("extras", []),
        test_deps=python_raw.get("test_deps"),
    )


def load_bootstrap_profile(name: str, *, profiles_dir: Path | None = None) -> BootstrapProfile:
    """Load and validate a bootstrap profile from YAML.

    Args:
        name: Profile name (e.g. 'dev-mac'). Loaded from
              ``config/profiles/bootstrap/<name>.yaml``.
        profiles_dir: Override the profiles directory (for testing).

    Returns:
        A validated BootstrapProfile.

    Raises:
        BootstrapProfileError: If the profile is missing, malformed, or fails
            schema validation.
    """
    base_dir = profiles_dir or _BOOTSTRAP_PROFILES_DIR
    profile_path = base_dir / f"{name}.yaml"

    if not profile_path.exists():
        available = list_bootstrap_profiles(profiles_dir=base_dir)
        raise BootstrapProfileError(
            f"Bootstrap profile '{name}' not found at {profile_path}. "
            f"Available profiles: {available}"
        )

    try:
        with open(profile_path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        raise BootstrapProfileError(f"Failed to parse {profile_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise BootstrapProfileError(f"Profile '{name}' must be a YAML mapping, got {type(raw)}")

    # ── Schema version ──────────────────────────────────────────────────
    schema_version = raw.get("schema_version")
    if schema_version is None:
        raise BootstrapProfileError(
            f"Profile '{name}': 'schema_version' is required. Add 'schema_version: 1'."
        )
    if schema_version != SCHEMA_VERSION:
        raise BootstrapProfileError(
            f"Profile '{name}': unsupported schema_version {schema_version} "
            f"(this version supports schema_version {SCHEMA_VERSION})"
        )

    # ── Reject unknown top-level keys ───────────────────────────────────
    unknown_keys = set(raw.keys()) - _ALLOWED_TOP_LEVEL_KEYS
    if unknown_keys:
        raise BootstrapProfileError(
            f"Profile '{name}': unknown top-level fields {sorted(unknown_keys)}. "
            f"Allowed fields: {sorted(_ALLOWED_TOP_LEVEL_KEYS)}"
        )

    # ── Required fields ─────────────────────────────────────────────────
    profile_name = raw.get("name")
    if not profile_name:
        raise BootstrapProfileError(f"Profile '{name}': 'name' is required")

    description = raw.get("description", "")

    platform = _parse_platform_spec(name, raw)
    python_spec = _parse_python_spec(name, raw)

    # ── System deps ─────────────────────────────────────────────────────
    system_deps = [_validate_system_dep(dep, i) for i, dep in enumerate(raw.get("system_deps", []))]

    # ── Docker services ─────────────────────────────────────────────────
    docker_services = [
        _validate_docker_service(svc, i) for i, svc in enumerate(raw.get("docker_services", []))
    ]

    # ── Ollama models ───────────────────────────────────────────────────
    ollama_models = [
        _validate_ollama_model(model, i) for i, model in enumerate(raw.get("ollama_models", []))
    ]

    return BootstrapProfile(
        schema_version=schema_version,
        name=profile_name,
        description=description,
        platform=platform,
        python=python_spec,
        system_deps=system_deps,
        docker_services=docker_services,
        ollama_models=ollama_models,
        deployment_profile=raw.get("deployment_profile"),
        squad_profile=raw.get("squad_profile"),
        memory_containment=_validate_memory_containment(raw.get("memory_containment")),
        disk_floor=_validate_disk_floor(raw.get("disk_floor")),
        inference_engine=_validate_inference_engine(raw.get("inference_engine")),
        docker_live_restore=_validate_docker_live_restore(raw.get("docker_live_restore", False)),
    )


def list_bootstrap_profiles(*, profiles_dir: Path | None = None) -> list[str]:
    """Return sorted names of available bootstrap profiles.

    Args:
        profiles_dir: Override the profiles directory (for testing).
    """
    base_dir = profiles_dir or _BOOTSTRAP_PROFILES_DIR
    if not base_dir.exists():
        return []
    return sorted(p.stem for p in base_dir.glob("*.yaml"))
