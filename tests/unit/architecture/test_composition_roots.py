"""Composition roots — the guard docs/architecture/composition-roots.md §6.6 specifies.

This module carries **assertion 1, import purity (R3)**. Assertions 2–4 — factory-only
construction, expected bindings present, selectors required — become true with #301 and land
with it; a guard asserting them before the queue/A2A/filesystem factories exist would be
red on main for the whole of §3.3, which is a guard nobody reads.

The root list is ``test_forbidden_imports.COMPOSITION_ROOTS`` — imported, not duplicated,
so a root added there is asserted here the same day (the ``_COUNTING_SETS`` lesson). Each
root maps to the module a process actually imports to start it.

Bug class guarded: a composition root that does work at import. #286 is the instance —
``squadops.api.runtime.main`` called ``load_config()`` at module scope, so a bare import
resolved secrets, validated the deployment profile and failed with
``ConfigValidationError: secret:// references found`` in any environment but the deployed
one. Every consumer that only needed a symbol (the CLI integration tests) grew a
``sys.modules``-and-env workaround, and #637's lock-and-import job could not exist.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.architecture.test_forbidden_imports import COMPOSITION_ROOTS

_CHECKOUT = Path(__file__).resolve().parents[3]

pytestmark = [pytest.mark.unit]

#: The module a process imports to start each root. A root in COMPOSITION_ROOTS with no
#: entry here fails the completeness test below rather than silently going unasserted.
_ENTRY_MODULE = {
    "squadops.api.runtime": "squadops.api.runtime.main",
    "squadops.agents.entrypoint": "squadops.agents.entrypoint",
    "squadops.sandbox.main": "squadops.sandbox.main",
    "squadops.remote_execution.worker_main": "squadops.remote_execution.worker_main",
    "squadops.remote_execution.launcher_main": "squadops.remote_execution.launcher_main",
    "squadops.deploy.main": "squadops.deploy.main",
    "squadops.bootstrap": "squadops.bootstrap",
}


def test_every_root_has_an_entry_module():
    assert set(_ENTRY_MODULE) == set(COMPOSITION_ROOTS), (
        "COMPOSITION_ROOTS and _ENTRY_MODULE disagree — a root was added to one and not the other"
    )


@pytest.mark.parametrize("module", sorted(_ENTRY_MODULE.values()))
def test_a_bare_import_reads_no_environment(module):
    """A subprocess with an EMPTY environment — no ``SQUADOPS__*``, no ``.env`` — must import
    the root and exit 0. Same interpreter, so site-packages resolve; nothing else.

    The interpreter's own path finds the checkout the package is installed from, which in a second
    worktree is another revision. With no environment to say otherwise, the program says which."""
    here = [str(_CHECKOUT / "src"), str(_CHECKOUT)]
    program = f"import sys; sys.path[:0] = {here!r}; import {module} as m; print(m.__file__)"
    proc = subprocess.run(  # noqa: S603 — fixed argv, our own interpreter
        [sys.executable, "-c", program],
        env={},
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert proc.returncode == 0, (
        f"`import {module}` with an empty environment failed — the root does work at import:\n"
        f"{proc.stderr[-1500:]}"
    )
    read = proc.stdout.strip().splitlines()[-1]
    assert Path(read).is_relative_to(_CHECKOUT), f"another checkout's {module} was read: {read}"


# --------------------------------------------------------------------------- #
# §6.6 assertions 2–4 — land with #301, which makes them true
# --------------------------------------------------------------------------- #

import ast  # noqa: E402

from tests.unit.architecture.test_forbidden_imports import SRC, _iter_py  # noqa: E402

#: The five sites #301 closed, kept BY PATTERN the way `test_the_two_named_leaks_are_closed`
#: keeps #154's — a general allowlist must never readmit them. Line numbers are not used
#: because #286 moved them; the vendor construction is the invariant.
_CLOSED_VENDOR_CONSTRUCTIONS = (
    "RabbitMQAdapter(",
    "A2AClientAdapter(",
    "A2AServerAdapter(",
    "LocalFileSystemAdapter(",
)


@pytest.mark.parametrize("root", sorted(_ENTRY_MODULE))
def test_the_five_named_vendor_constructions_stay_closed(root):
    for py in _iter_py(_root_dir(root)):
        text = py.read_text(encoding="utf-8")
        for vendor in _CLOSED_VENDOR_CONSTRUCTIONS:
            assert vendor not in text, (
                f"{py.relative_to(SRC.parent)} constructs {vendor} — #301 closed this"
            )


def _root_dir(root: str):
    rel = root.split(".")[1:]
    path = SRC.joinpath(*rel)
    return (
        path
        if path.is_dir()
        else path.with_suffix(".py").parent
        if not path.with_suffix(".py").exists()
        else path.with_suffix(".py")
    )


def _iter_root_modules(root: str):
    p = _root_dir(root)
    return [p] if p.is_file() else list(_iter_py(p))


def _adapter_class_constructions(py) -> list[tuple[int, str, str]]:
    """(line, callee, imported-from) for every call to a NAME imported from a non-factory
    `adapters.<pkg>.<module>` — assertion 2's technique: construction of an adapter class
    outside its factory. Factory-function imports (`create_*`, `build_*`, `resolve_*`) and
    imports from a package's own `factory` module are not violations by definition."""
    tree = ast.parse(py.read_text(encoding="utf-8"))
    origin: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("adapters."):
            parts = node.module.split(".")
            if parts[-1] == "factory":
                continue
            for a in node.names:
                name = a.asname or a.name
                if name.startswith(("create_", "build_", "resolve_")):
                    continue
                origin[name] = node.module
    hits = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in origin
        ):
            if node.func.id[:1].isupper():  # a class, by naming — the technique, not the rule
                hits.append((node.lineno, node.func.id, origin[node.func.id]))
    return hits


#: Assertion 2's named exceptions, built from the first run's 24 findings rather than from
#: expectation (#1217), each with its composition-roots.md §3 category and reason. Adding an
#: entry is a deliberate decision recorded here — the COMPOSITION_ROOTS precedent.
_SUBSTRATE = "substrate-bound: stateless over a pool/client the root already built through its factory (#577)"
_READER = "bootstrap/config reader: reads config/squad-profiles.yaml; no vendor behind it"
_COMPOSER = "root-internal composer: assembles ports the root already holds"
_NOOP = "always-inject NoOp fallback (CLAUDE.md key pattern): the absent-binding case, not a vendor"
_CONSTRUCTION_EXCEPTIONS: dict[str, str] = {
    "PostgresAssignment": _SUBSTRATE,
    "PostgresRuntimeActivity": _SUBSTRATE,
    "PostgresFocusLease": _SUBSTRATE,
    "PostgresRuntimeState": _SUBSTRATE,
    "PostgresRuntimeTransaction": _SUBSTRATE,
    "ChatRepository": _SUBSTRATE,
    "ChatSessionCache": _SUBSTRATE + " (Redis)",
    "ConfigSquadProfile": _READER,
    # SIP-0112 FR-03 (#2408): the cutover seeds the writable registry from config/projects.yaml.
    "ConfigProjectRegistry": "bootstrap/config reader: reads config/projects.yaml to seed the "
    "writable registry; no vendor behind it",
    "ChatAgentExecutor": _COMPOSER + " (the A2A executor over the agent, SIP-0085)",
    "AgentCardConfig": "a config dataclass, not an adapter — the CamelCase technique over-matches it",
    "LoggingRuntimeEventPublisher": _NOOP + " (logging sink)",
    "NoOpWorkflowTracker": _NOOP,
    # The one entry that is a factory-shaped gap rather than a category: a vendor (httpx)
    # reporter built directly inside the root's _create_heartbeat_reporter. Tabled so #301
    # closes on its four bindings, and named on the PR as the follow-on it is.
    "HealthCheckHttpReporter": _COMPOSER
    + " — CANDIDATE FOLLOW-ON: deserves adapters/observability/factory",
}


def _all_constructions() -> list[tuple[str, str]]:
    return [
        (callee, f"{py.relative_to(SRC.parent)}:{line}")
        for root in _ENTRY_MODULE
        for py in _iter_root_modules(root)
        for line, callee, _mod in _adapter_class_constructions(py)
    ]


def test_no_adapter_is_constructed_outside_its_factory_except_the_named_ones():
    """Assertion 2 (R1). A class imported from a non-factory `adapters.<pkg>.<module>` and
    called inside a root is a vendor binding bypassing its factory — the #301 shape — unless
    it is in the table above with a category. A NEW class fails here by name."""
    untabled = sorted(
        {
            f"{c} at {where}"
            for c, where in _all_constructions()
            if c not in _CONSTRUCTION_EXCEPTIONS
        }
    )
    assert not untabled, (
        "adapter constructed outside its factory and not in the exception table:\n  "
        + "\n  ".join(untabled)
    )


def test_every_named_exception_is_still_real():
    """The other direction: an exception nobody constructs any more is a stale allowlist that
    would readmit a future bypass under an old name (the _COUNTING_SETS lesson)."""
    live = {c for c, _ in _all_constructions()}
    stale = sorted(set(_CONSTRUCTION_EXCEPTIONS) - live)
    assert not stale, f"exception entries no root constructs any more — delete them: {stale}"


#: Assertion 3 — the bindings each root is EXPECTED to perform, per §6.6, transcribed from the
#: standard rather than from grep, so a binding that vanishes fails as surely as one that
#: bypasses its factory.
_EXPECTED_FACTORY_CALLS: dict[str, dict[str, int]] = {
    # #1720: ``record_deploy`` is this root's second process — the deploy step's one-off — and
    # binds the deploy registry, the squad profile and the LLM through the same factories and
    # selectors as ``main``. Hence the second LLM call, the third squad-profile call (``main``'s
    # two are an if/else over one selector) and the two deploy-registry calls.
    "squadops.api.runtime": {
        "create_llm_provider": 2,
        # #2495: each LLM binding serves the scripted model beside its engine.
        "with_scripted_model": 2,
        "create_queue_adapter": 1,
        "create_a2a_client": 1,
        "create_project_registry": 1,
        # #3795: one that a request reads, and one that the executor waits on.
        "create_cycle_registry": 2,
        "create_deploy_registry": 2,
        "create_squad_profile_port": 3,
        "create_artifact_vault": 1,
        "create_workflow_tracker": 1,
        "create_cycle_event_bus": 1,
        "create_llm_observability_provider": 1,
        "create_flow_executor": 1,
        "create_auth_provider": 1,
        "create_sandbox_client": 2,  # #2451: the requests' and the executor's (#3803)
    },
    "squadops.agents.entrypoint": {
        "create_llm_provider": 1,
        "with_scripted_model": 1,
        "create_queue_adapter": 1,
        "create_filesystem_provider": 1,
        "create_remote_execution": 1,  # SIP-0117 R5.6
        "create_prompt_repository": 1,
        "create_prompt_asset_source": 2,
        "create_telemetry_provider": 1,
        "create_llm_observability_provider": 1,
        "create_a2a_server": 1,
    },
    "squadops.sandbox.main": {"create_sandbox_service": 1},
    # SIP-0117 R5.5: the worker's way to the runtime, and the runner its provider selects.
    "squadops.remote_execution.worker_main": {
        "create_worker_api": 1,
        "create_operation_runner": 1,
    },
    # SIP-0117 R5.64: the machine the worker's launcher runs on.
    "squadops.remote_execution.launcher_main": {"create_launcher_host": 1},
    # SIP-0119 §3.1: the host, the journal's file, and the realm whose tokens it takes.
    "squadops.deploy.main": {
        "create_deploy_host": 1,
        "create_deploy_journal": 1,
        "create_auth_provider": 1,
    },
    # secret_provider_for is DEFINED here and called by the other roots; the binding this
    # package performs is the secrets adapter, through adapters.secrets.factory.
    "squadops.bootstrap": {"create_provider": 1},
}


def _factory_call_counts(root: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for py in _iter_root_modules(root):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                counts[node.func.id] = counts.get(node.func.id, 0) + 1
    return counts


@pytest.mark.parametrize("root", sorted(_EXPECTED_FACTORY_CALLS))
def test_every_expected_binding_enters_through_its_factory(root):
    """Positive presence (R1): 'no direct construction' also passes when a binding is deleted
    outright. Counts are CALL SITES; a 2 is a documented if/else over one selector."""
    counts = _factory_call_counts(root)
    missing = {f: n for f, n in _EXPECTED_FACTORY_CALLS[root].items() if counts.get(f, 0) != n}
    actual = {k: counts.get(k, 0) for k in missing}
    assert not missing, (
        f"{root}: factory call sites differ from the declared bindings — "
        f"declared {missing}, actual {actual}"
    )


#: Assertion 4 — every selector a root's factory reads is REQUIRED in the schema (R2), with the
#: env key a deploy surface writes it on. #1568 added the last six: "defaults have been toxic".
_SELECTORS = (
    ("LLMConfig", "provider", "SQUADOPS__LLM__PROVIDER"),
    ("QueueConfig", "provider", "SQUADOPS__COMMS__QUEUE__PROVIDER"),
    ("A2AConfig", "provider", "SQUADOPS__COMMS__A2A__PROVIDER"),
    ("FilesystemToolConfig", "provider", "SQUADOPS__TOOLS__FILESYSTEM__PROVIDER"),
    ("AuthConfig", "provider", "SQUADOPS__AUTH__PROVIDER"),
    ("CyclesConfig", "registry_provider", "SQUADOPS__CYCLES__REGISTRY_PROVIDER"),
    ("CyclesConfig", "squad_profile_provider", "SQUADOPS__CYCLES__SQUAD_PROFILE_PROVIDER"),
    ("CyclesConfig", "project_registry_provider", "SQUADOPS__CYCLES__PROJECT_REGISTRY_PROVIDER"),
    ("PromptsConfig", "asset_source_provider", "SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER"),
    ("TelemetryConfig", "backend", "SQUADOPS__TELEMETRY__BACKEND"),
    ("SandboxConfig", "provider", "SQUADOPS__SANDBOX__PROVIDER"),
    ("RemoteExecutionConfig", "provider", "SQUADOPS__REMOTE_EXECUTION__PROVIDER"),  # SIP-0117 R5.3
)

#: The deploy service's own (SIP-0119 §3.1). It runs on the host and in no compose service, and
#: ``DeployServiceConfig`` is read by nothing else.
_HOST_SELECTORS = (("DeployServiceConfig", "provider", "SQUADOPS__DEPLOY__PROVIDER"),)

#: Selectors one root reads, in a section no other loader carries, with the compose service that
#: names them (#2451). The runtime API's sandbox client carries the sandbox service's token, so
#: the seven agents never load it: the section is optional in ``AppConfig`` and required where it
#: is read, its selector without a default and the absent section refused by the root's factory.
_ONE_ROOT_SELECTORS = (
    ("SandboxClientConfig", "provider", "SQUADOPS__SANDBOX_CLIENT__PROVIDER", "runtime-api"),
)
_ALL_SELECTORS = _SELECTORS + _HOST_SELECTORS + tuple(row[:3] for row in _ONE_ROOT_SELECTORS)


@pytest.mark.parametrize(("model", "field", "env_key"), _ALL_SELECTORS)
def test_every_selector_is_required_not_defaulted(model, field, env_key):
    from squadops.config import schema

    assert getattr(schema, model).model_fields[field].is_required(), (
        f"{model}.{field} has a default — a defaulted selector is a masking fallback (R2)"
    )


def _valid_value(annotation) -> str:
    import typing

    args = typing.get_args(annotation)
    return args[0] if typing.get_origin(annotation) is typing.Literal else "x"


@pytest.mark.parametrize("bad", ["", "typo"], ids=["blank", "misspelled"])
@pytest.mark.parametrize(("model", "field", "env_key"), _ALL_SELECTORS)
def test_a_blank_or_misspelled_selector_is_refused_at_config_load(model, field, env_key, bad):
    """Bug caught: an unset compose variable interpolated to "" and accepted as a provider name,
    or a misspelled one (``langfuze``) that loads and then fails somewhere a broad ``except``
    turns it into a degraded service — the agent's renderer ran with no templates (#1568)."""
    from pydantic import ValidationError

    from squadops.config import schema

    cls = getattr(schema, model)
    others = {
        name: _valid_value(info.annotation)
        for name, info in cls.model_fields.items()
        if info.is_required() and name != field
    }
    with pytest.raises(ValidationError, match=field):
        cls(**others, **{field: bad})


#: Every selector carries its vocabulary in the schema (R2: "the vocabulary lives in the config
#: schema as a ``Literal``"); ``llm.provider`` joined in #1568.
@pytest.mark.parametrize(("model", "field", "env_key"), _ALL_SELECTORS)
def test_each_selector_names_its_vocabulary_in_the_schema(model, field, env_key):
    """Bug caught: a selector reverted to ``str``, so a misspelled provider loads and reaches a
    root instead of failing at config load."""
    import typing

    from squadops.config import schema

    annotation = getattr(schema, model).model_fields[field].annotation
    assert typing.get_origin(annotation) is typing.Literal


#: The compose services that load ``AppConfig`` (they carry ``SQUADOPS_PROFILE``) must each name
#: every selector; the sandbox service loads only the sandbox section.
def _compose_services() -> dict:
    import pathlib

    import yaml

    path = pathlib.Path(__file__).resolve().parents[3] / "docker-compose.yml"
    return yaml.safe_load(path.read_text())["services"]


def test_every_compose_service_that_loads_config_names_every_selector_without_a_fallback():
    """#1568 at the deploy surface. Bug caught: a service that loads ``AppConfig`` missing a
    selector key (a start-up refusal in the deployed stack, found only at deploy), or a
    ``${VAR:-default}`` fallback — the default removed from the schema, restored one layer out,
    as ``${SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER:-filesystem}`` was on seven agents."""
    keys = [env_key for _, _, env_key in _SELECTORS]
    problems = []
    loaders = 0
    for name, service in _compose_services().items():
        env = service.get("environment") or {}
        if not isinstance(env, dict):
            continue
        if "SQUADOPS_PROFILE" in env:
            loaders += 1
            problems += [f"{name}: no {key}" for key in keys if key not in env]
        elif name == "sandbox-service" and "SQUADOPS__SANDBOX__PROVIDER" not in env:
            problems.append(f"{name}: no SQUADOPS__SANDBOX__PROVIDER")
        problems += [
            f"{name}: {key} falls back to a default"
            for key in keys
            if isinstance(env.get(key), str) and ":-" in env[key]
        ]

    assert loaders >= 8, "the runtime API and the seven agents load AppConfig"
    assert problems == []


def test_a_one_root_section_is_named_by_its_own_service_alone():
    """#2451. Bug caught: the runtime API's sandbox client dropped from its compose service (the
    runtime API then refuses to start, found only at deploy) or given a ``:-`` fallback; or the
    section named on another service, which then carries the sandbox service's token for
    nothing."""
    problems = []
    for _, _, env_key, owner in _ONE_ROOT_SELECTORS:
        section = env_key.rsplit("__", 1)[0] + "__"
        for name, service in _compose_services().items():
            env = service.get("environment") or {}
            if not isinstance(env, dict):
                continue
            if name == owner:
                if env_key not in env:
                    problems.append(f"{name}: no {env_key}")
                elif ":-" in str(env[env_key]):
                    problems.append(f"{name}: {env_key} falls back to a default")
            else:
                problems += [f"{name}: carries {key}" for key in env if key.startswith(section)]

    assert problems == []


#: Assertion 5 — every factory selector PARAMETER is required, not only the config it is read
#: from (#1449). One row per selector as each factory module converts; #1449's table is the
#: full list, and a module leaves it when its PR lands here.
_FACTORY_SELECTORS = (
    ("adapters.telemetry.factory", "create_metrics_provider", "provider"),
    ("adapters.telemetry.factory", "create_event_provider", "provider"),
    ("adapters.telemetry.factory", "create_telemetry_provider", "provider"),
    ("adapters.telemetry.factory", "create_llm_observability_provider", "provider"),
    ("adapters.telemetry.factory", "create_llm_observability_provider", "prompt_asset_provider"),
    ("adapters.tools.factory", "create_filesystem_provider", "provider"),
    ("adapters.tools.factory", "create_container_provider", "provider"),
    ("adapters.tools.factory", "create_vcs_provider", "provider"),
    ("adapters.audit.factory", "create_audit_provider", "provider"),
    ("adapters.capabilities.factory", "create_capability_repository", "provider"),
    ("adapters.cycles.factory", "create_project_registry", "provider"),
    ("adapters.cycles.factory", "create_cycle_registry", "provider"),
    ("adapters.cycles.factory", "create_squad_profile_port", "provider"),
    ("adapters.cycles.factory", "create_artifact_vault", "provider"),
    ("adapters.cycles.factory", "create_flow_executor", "provider"),
    ("adapters.events.factory", "create_cycle_event_bus", "provider"),
    ("adapters.prompts.factory", "create_prompt_repository", "provider"),
    ("adapters.prompts.factory", "create_prompt_asset_source", "provider"),
    # #1568: the auth middleware's provider, a constructor keyword the runtime root names.
    ("squadops.api.middleware.auth", "AuthMiddleware", "provider"),
)


@pytest.mark.parametrize(("module", "factory", "selector"), _FACTORY_SELECTORS)
def test_every_factory_selector_parameter_is_required(module, factory, selector):
    """Bug caught: a selector default restored on a factory — a script, a test harness or a new
    root then binds a provider nobody chose, which both roots were doing for LLM observability
    until #1449."""
    import importlib
    import inspect

    parameter = inspect.signature(getattr(importlib.import_module(module), factory)).parameters[
        selector
    ]

    assert parameter.default is inspect.Parameter.empty, (
        f"{module}.{factory}({selector}=…) has a default — a defaulted selector is a masking "
        "fallback (R2)"
    )


def _selector_misses(root: str) -> list[str]:
    """Each root call of a factory in ``_FACTORY_SELECTORS`` that names its selector neither
    positionally nor by the factory's own keyword."""
    import importlib
    import inspect

    selectors: dict[str, list[str]] = {}
    for module, factory, selector in _FACTORY_SELECTORS:
        selectors.setdefault(factory, []).append(selector)
    misses = []
    for py in _iter_root_modules(root):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            wanted = selectors.get(node.func.id)
            if not wanted:
                continue
            module = next(m for m, f, _ in _FACTORY_SELECTORS if f == node.func.id)
            params = list(
                inspect.signature(getattr(importlib.import_module(module), node.func.id)).parameters
            )
            keywords = {k.arg for k in node.keywords}
            for selector in wanted:
                if params.index(selector) >= len(node.args) and selector not in keywords:
                    misses.append(f"{py.name}:{node.lineno} {node.func.id} names no {selector}")
    return misses


@pytest.mark.parametrize("root", sorted(_EXPECTED_FACTORY_CALLS))
def test_every_root_names_each_factory_selector_by_the_factorys_own_parameter(root):
    """Bug caught: a root passing its selector under a keyword the factory does not have. The
    agent root called ``create_memory_provider(provider_type="lancedb")``: the keyword fell into
    ``**config`` and the factory's default decided (#1449). With the default gone that is a
    start-up ``TypeError``; this names it in CI instead."""
    assert _selector_misses(root) == []
