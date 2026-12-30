"""Doctor check function tests (SIP-0081).

Each test answers: "What bug would this catch?"
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import squadops.bootstrap.setup.checks as checks_mod
from squadops.bootstrap.database_isolation import (
    DEPLOYMENT_DB_NAME,
    TEST_DB_NAME,
    TEST_DB_PASSWORD_ENV,
    TEST_DB_ROLE,
    database_name_of,
    with_database,
)
from squadops.bootstrap.setup.checks import (
    CheckResult,
    ConnectionProbe,
    check_auth_token,
    check_disk_floor,
    check_docker_service,
    check_nvidia_gpu,
    check_ollama_model_alternative,
    check_ollama_model_exact,
    check_platform,
    check_python_version,
    check_system_dep,
    check_test_database_isolation,
    check_venv_exists,
    run_checks,
)
from squadops.bootstrap.setup.profile import (
    BootstrapProfile,
    DiskFloor,
    DockerService,
    InferenceEngine,
    OllamaModelAlternative,
    OllamaModelExact,
    PlatformSpec,
    PythonSpec,
    SystemDep,
    load_bootstrap_profile,
)
from squadops.cycles.models import AgentProfileEntry, ProfileNotFoundError, SquadProfile

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _profile(
    *,
    os: str = "darwin",
    min_version: str | None = None,
    distro: str | None = None,
    distro_min_version: str | None = None,
    python_version: str = "3.11",
    python_manager: str = "pyenv",
    system_deps: list | None = None,
    docker_services: list | None = None,
    ollama_models: list | None = None,
    disk_floor: DiskFloor | None = None,
) -> BootstrapProfile:
    return BootstrapProfile(
        schema_version=1,
        name="test",
        description="test profile",
        platform=PlatformSpec(
            os=os,
            min_version=min_version,
            distro=distro,
            distro_min_version=distro_min_version,
        ),
        python=PythonSpec(version=python_version, manager=python_manager),
        system_deps=system_deps or [],
        docker_services=docker_services or [],
        ollama_models=ollama_models or [],
        disk_floor=disk_floor,
    )


# ---------------------------------------------------------------------------
# Python version checks
# ---------------------------------------------------------------------------


class TestPythonVersion:
    def test_pass(self):
        """Correct version detected — prevents false negatives."""
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        profile = _profile(python_version=version)
        result = check_python_version(profile)
        assert result.passed is True
        assert result.category == "python"
        assert version in result.message

    def test_pass_higher_version(self):
        """Running a higher Python than the minimum still passes."""
        # Use a version lower than current to verify >= semantics
        profile = _profile(python_version="3.10")
        result = check_python_version(profile)
        assert result.passed is True

    def test_fail(self):
        """Version below minimum returns failure with fix command."""
        profile = _profile(python_version="99.0")
        result = check_python_version(profile)
        assert result.passed is False
        assert "99.0" in result.message
        assert result.fix_command is not None

    def test_fail_pyenv_fix(self):
        """pyenv manager provides specific fix command."""
        profile = _profile(python_version="99.0", python_manager="pyenv")
        result = check_python_version(profile)
        assert "pyenv install" in result.fix_command

    def test_fail_system_fix(self):
        """system manager provides generic fix message."""
        profile = _profile(python_version="99.0", python_manager="system")
        result = check_python_version(profile)
        assert "system package manager" in result.fix_command


# ---------------------------------------------------------------------------
# Venv checks
# ---------------------------------------------------------------------------


class TestVenvExists:
    def test_venv_present(self, tmp_path, monkeypatch):
        """Pass when .venv exists with squadops installed."""
        venv_dir = tmp_path / ".venv"
        venv_dir.mkdir()
        pip_bin = venv_dir / "bin"
        pip_bin.mkdir()
        pip_exe = pip_bin / "pip"
        pip_exe.write_text("#!/bin/sh\n")
        pip_exe.chmod(0o755)
        monkeypatch.chdir(tmp_path)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0)
            result = check_venv_exists(_profile())
        assert result.passed is True

    def test_venv_missing(self, tmp_path, monkeypatch):
        """.venv missing returns failure with creation command."""
        monkeypatch.chdir(tmp_path)
        result = check_venv_exists(_profile())
        assert result.passed is False
        assert ".venv" in result.message
        assert result.fix_command is not None
        assert "venv" in result.fix_command

    def test_venv_required_for_system_python(self, tmp_path, monkeypatch):
        """.venv check runs even for manager: system profiles (R4)."""
        monkeypatch.chdir(tmp_path)
        profile = _profile(python_manager="system")
        result = check_venv_exists(profile)
        assert result.passed is False  # No .venv exists

    def test_venv_exists_but_squadops_not_installed(self, tmp_path, monkeypatch):
        """Catches missing editable install inside existing venv."""
        venv_dir = tmp_path / ".venv"
        venv_dir.mkdir()
        pip_bin = venv_dir / "bin"
        pip_bin.mkdir()
        pip_exe = pip_bin / "pip"
        pip_exe.write_text("#!/bin/sh\n")
        pip_exe.chmod(0o755)
        monkeypatch.chdir(tmp_path)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=1)  # pip show fails
            result = check_venv_exists(profile=_profile())
        assert result.passed is False
        assert "not installed" in result.message


# ---------------------------------------------------------------------------
# Platform checks
# ---------------------------------------------------------------------------


class TestPlatform:
    def test_darwin_pass(self, monkeypatch):
        """macOS detected correctly when profile expects darwin."""
        monkeypatch.setattr(sys, "platform", "darwin")
        profile = _profile(os="darwin")
        result = check_platform(profile)
        assert result.passed is True

    def test_wrong_os(self, monkeypatch):
        """Wrong OS detected and reported with fix guidance."""
        monkeypatch.setattr(sys, "platform", "linux")
        profile = _profile(os="darwin")
        result = check_platform(profile)
        assert result.passed is False
        assert "darwin" in result.message

    @patch("squadops.bootstrap.setup.checks.platform")
    def test_darwin_version_too_low(self, mock_platform, monkeypatch):
        """macOS version below minimum is caught."""
        monkeypatch.setattr(sys, "platform", "darwin")
        mock_platform.mac_ver.return_value = ("13.0", ("", "", ""), "")
        profile = _profile(os="darwin", min_version="14.0")
        result = check_platform(profile)
        assert result.passed is False
        assert "13.0" in result.message

    def test_linux_distro_mismatch(self, monkeypatch):
        """Wrong distro detected and reported."""
        monkeypatch.setattr(sys, "platform", "linux")
        with patch(
            "squadops.bootstrap.setup.checks._detect_linux_distro",
            return_value=("fedora", "39"),
        ):
            profile = _profile(os="linux", distro="ubuntu")
            result = check_platform(profile)
        assert result.passed is False
        assert "ubuntu" in result.message
        assert "fedora" in result.message

    def test_linux_distro_version_too_low(self, monkeypatch):
        """Distro version below minimum is caught."""
        monkeypatch.setattr(sys, "platform", "linux")
        with patch(
            "squadops.bootstrap.setup.checks._detect_linux_distro",
            return_value=("ubuntu", "20.04"),
        ):
            profile = _profile(os="linux", distro="ubuntu", distro_min_version="22.04")
            result = check_platform(profile)
        assert result.passed is False
        assert "20.04" in result.message


# ---------------------------------------------------------------------------
# System dependency checks
# ---------------------------------------------------------------------------


class TestSystemDep:
    def test_found(self):
        """check command exits 0 -> pass."""
        dep = SystemDep(name="git", install="brew", check="git --version", package="git")
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0)
            with patch("shutil.which", return_value="/usr/bin/git"):
                result = check_system_dep(dep)
        assert result.passed is True
        assert result.category == "tools"

    def test_missing_brew(self):
        """Missing brew dep returns brew install command as fix."""
        dep = SystemDep(name="ollama", install="brew", check="ollama --version", package="ollama")
        with patch("shutil.which", return_value=None):
            result = check_system_dep(dep)
        assert result.passed is False
        assert result.fix_command == "brew install ollama"
        assert result.auto_fixable is True

    def test_missing_apt(self):
        """Missing apt dep returns apt install command as fix."""
        dep = SystemDep(name="curl", install="apt", check="curl --version", package="curl")
        with patch("shutil.which", return_value=None):
            result = check_system_dep(dep)
        assert result.passed is False
        assert result.fix_command == "sudo apt install curl"

    def test_missing_cask(self):
        """Missing cask dep uses --cask flag in fix."""
        dep = SystemDep(
            name="docker",
            install="brew",
            check="docker --version",
            package="docker",
            cask=True,
        )
        with patch("shutil.which", return_value=None):
            result = check_system_dep(dep)
        assert result.fix_command == "brew install --cask docker"

    def test_a_command_that_answers_with_a_failure_is_not_found(self, tmp_path, monkeypatch):
        """Bug caught: `docker compose version` read as "docker-compose found" on a machine that has
        docker and no Compose, because the first word was on PATH (#3707). Run, not mocked."""
        docker = tmp_path / "docker"
        docker.write_text(
            "#!/bin/sh\necho \"docker: 'compose' is not a docker command.\" >&2\nexit 1\n"
        )
        docker.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
        dep = SystemDep(
            name="docker-compose",
            install="apt",
            check="docker compose version",
            package="docker-compose-v2",
        )

        result = check_system_dep(dep)

        assert result.passed is False
        assert result.message == "docker-compose: 'docker compose version' failed (exit 1)"
        assert result.detail == "docker: 'compose' is not a docker command."
        assert result.fix_command == "sudo apt install docker-compose-v2"

    def test_no_check_command(self):
        """Dep with install: none and no check command is skipped."""
        dep = SystemDep(name="nvidia-smi", install="none")
        result = check_system_dep(dep)
        assert result.passed is True
        assert "skipped" in result.message

    def test_timeout(self):
        """Check command timeout returns failure."""
        dep = SystemDep(name="slow", install="manual", check="sleep 999")
        with patch("shutil.which", return_value="/usr/bin/sleep"):
            with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("sleep", 10)):
                result = check_system_dep(dep)
        assert result.passed is False
        assert "timed out" in result.message


# ---------------------------------------------------------------------------
# Docker service checks
# ---------------------------------------------------------------------------


class TestDockerService:
    def test_http_healthy(self):
        """HTTP endpoint returns 200 -> pass."""
        svc = DockerService(
            name="runtime-api",
            healthcheck="http",
            endpoint="http://localhost:8001/health",
        )
        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_resp.__enter__ = lambda s: mock_resp
            mock_resp.__exit__ = MagicMock(return_value=False)
            mock_urlopen.return_value = mock_resp
            result = check_docker_service(svc)
        assert result.passed is True
        assert result.category == "docker"

    def test_http_down(self):
        """HTTP endpoint unreachable -> fail with endpoint in message."""
        svc = DockerService(
            name="runtime-api",
            healthcheck="http",
            endpoint="http://localhost:8001/health",
        )
        with patch("urllib.request.urlopen", side_effect=ConnectionRefusedError("refused")):
            result = check_docker_service(svc)
        assert result.passed is False
        assert "8001" in result.message or "runtime-api" in result.message
        assert result.fix_command is not None

    def test_tcp_healthy(self):
        """TCP port open -> pass."""
        svc = DockerService(name="postgres", healthcheck="tcp", port=5432)
        with patch("socket.socket") as mock_socket:
            mock_sock = MagicMock()
            mock_sock.connect_ex.return_value = 0
            mock_socket.return_value = mock_sock
            result = check_docker_service(svc)
        assert result.passed is True
        assert "5432" in result.message

    def test_tcp_down(self):
        """TCP port closed -> fail with port in message."""
        svc = DockerService(name="postgres", healthcheck="tcp", port=5432)
        with patch("socket.socket") as mock_socket:
            mock_sock = MagicMock()
            mock_sock.connect_ex.return_value = 111  # Connection refused
            mock_socket.return_value = mock_sock
            result = check_docker_service(svc)
        assert result.passed is False
        assert "5432" in result.message
        assert result.fix_command is not None

    def test_docker_health_healthy(self):
        """docker inspect shows healthy -> pass."""
        svc = DockerService(name="redis", healthcheck="docker_health")
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(stdout="healthy\n", returncode=0)
            result = check_docker_service(svc)
        assert result.passed is True


# ---------------------------------------------------------------------------
# Ollama model checks
# ---------------------------------------------------------------------------


class TestOllamaModels:
    def test_exact_model_present(self):
        """Model in installed set -> pass."""
        model = OllamaModelExact(name="qwen2.5:7b")
        result = check_ollama_model_exact(model, {"qwen2.5:7b", "llama3:8b"})
        assert result.passed is True

    def test_exact_model_missing(self, monkeypatch):
        """Model absent -> fail with pull command as fix."""
        monkeypatch.setattr(checks_mod.shutil, "which", lambda name: f"/usr/local/bin/{name}")
        model = OllamaModelExact(name="qwen2.5:7b")
        result = check_ollama_model_exact(model, set())
        assert result.passed is False
        assert result.fix_command == "ollama pull qwen2.5:7b"

    def test_exact_model_optional_missing(self):
        """Optional model missing -> still passes."""
        model = OllamaModelExact(name="qwen2.5:7b", required=False)
        result = check_ollama_model_exact(model, set())
        assert result.passed is True
        assert "optional" in result.message

    def test_alternative_one_present(self):
        """One of required_one_of found -> pass (R9)."""
        model = OllamaModelAlternative(required_one_of=["qwen2.5:72b", "qwen2.5:32b"], tier="large")
        result = check_ollama_model_alternative(model, {"qwen2.5:72b"})
        assert result.passed is True
        assert "large" in result.message

    def test_alternative_none_present(self, monkeypatch):
        """None found -> fail listing alternatives + tier (R9)."""
        monkeypatch.setattr(checks_mod.shutil, "which", lambda name: f"/usr/local/bin/{name}")
        model = OllamaModelAlternative(required_one_of=["qwen2.5:72b", "qwen2.5:32b"], tier="large")
        result = check_ollama_model_alternative(model, set())
        assert result.passed is False
        assert "large" in result.message
        assert "qwen2.5:72b" in result.message
        assert result.fix_command == "ollama pull qwen2.5:72b"


class TestTheModelsCheckAsksOllama:
    """Entered at ``run_checks``, as ``squadops doctor <profile> --check models`` does, on the
    shipped profiles. Only what Ollama's HTTP API answers is stood in."""

    @staticmethod
    def _run(monkeypatch, profile, answer):
        monkeypatch.setattr(checks_mod, "_ollama_api", lambda path: answer)
        return run_checks(profile, category="models")

    def test_beside_tensorfold_a_stopped_ollama_is_one_warning(self, monkeypatch):
        """Bug caught: the Spark serves on TensorFold with Ollama stopped on purpose, and every
        doctor run there failed three models as "not found" and said to pull them."""
        profile = load_bootstrap_profile("local-spark")
        assert profile.inference_engine.engine == "tensorfold"

        (r,) = self._run(monkeypatch, profile, None)

        assert (r.passed, r.heuristic, r.fix_command) == (False, True, None)
        assert f"the {len(profile.ollama_models)} models" in r.message
        assert "not found" not in r.message

    def test_where_ollama_serves_no_answer_is_one_failure(self, monkeypatch):
        """Bug caught: a warning in place of a failure on a machine whose squad has no other engine,
        or a model called missing when none was read."""
        (r,) = self._run(monkeypatch, load_bootstrap_profile("dev-pc"), None)

        assert (r.passed, r.heuristic, r.fix_command) == (False, False, None)
        assert "doesn't answer at http://localhost:11434" in r.message

    @pytest.mark.parametrize(
        ("on_path", "pull"),
        [
            ("/usr/local/bin/ollama", "ollama pull"),
            (None, "docker exec squadops-ollama ollama pull"),
        ],
        ids=["the machine's own", "in the container alone"],
    )
    def test_an_ollama_that_holds_none_fails_each_with_a_pull_this_machine_can_run(
        self, monkeypatch, on_path, pull
    ):
        """Bug caught: an empty Ollama read as one that didn't answer, or a fix that names a program
        a Spark set up from nothing doesn't have."""
        monkeypatch.setattr(checks_mod.shutil, "which", lambda name: on_path)
        profile = load_bootstrap_profile("local-spark")

        results = self._run(monkeypatch, profile, {"models": []})

        assert [(r.passed, r.heuristic, r.fix_command) for r in results] == [
            (False, False, f"{pull} {model.name}") for model in profile.ollama_models
        ]

    def test_a_profile_that_names_no_model_is_asked_nothing(self, monkeypatch):
        profile = dataclasses.replace(load_bootstrap_profile("dev-pc"), ollama_models=[])

        assert self._run(monkeypatch, profile, None) == []


# ---------------------------------------------------------------------------
# GPU checks (R10)
# ---------------------------------------------------------------------------


class TestGpuChecks:
    def test_nvidia_smi_missing_hard_fail(self):
        """nvidia-smi not found -> hard fail, heuristic=False (R10)."""
        with patch("shutil.which", return_value=None):
            with patch("subprocess.run") as mock_run:
                # ollama ps for heuristic
                mock_run.return_value = MagicMock(returncode=1, stdout="")
                results = check_nvidia_gpu()
        smi_result = next(r for r in results if r.name == "gpu:nvidia-smi")
        assert smi_result.passed is False
        assert smi_result.heuristic is False

    @pytest.mark.parametrize(
        ("running", "passed", "message"),
        [
            ({"models": [{"name": "qwen3.8:27b", "size_vram": 17_000_000_000}]}, True, "detected"),
            ({"models": []}, False, "not detected"),
            ({"models": [{"name": "qwen3.8:27b", "size_vram": 0}]}, False, "not detected"),
            (None, False, "Could not probe"),
        ],
        ids=["loaded-on-gpu", "nothing-loaded", "loaded-on-cpu", "unreachable"],
    )
    def test_ollama_gpu_access_is_read_from_the_http_api(self, running, passed, message):
        """#2249. Heuristic-only, never a hard failure (R10). Bugs caught: a Spark, whose Ollama
        is a container with no host binary, reading as "could not probe"; or a model held off
        the GPU read as GPU access."""
        with patch("shutil.which", return_value="/usr/bin/nvidia-smi"):
            with patch("subprocess.run", return_value=MagicMock(returncode=0)):
                with patch.object(checks_mod, "_ollama_api", return_value=running) as api:
                    results = check_nvidia_gpu()
        ollama_result = next(r for r in results if r.name == "gpu:ollama-access")
        assert (ollama_result.passed, ollama_result.heuristic) == (passed, True)
        assert message in ollama_result.message
        api.assert_called_once_with("/api/ps")


# ---------------------------------------------------------------------------
# Auth check
# ---------------------------------------------------------------------------


class TestAuthToken:
    def test_no_token(self):
        """Missing token file -> fail with login command."""
        with patch("squadops.cli.auth.load_cached_token", return_value=None):
            result = check_auth_token()
        assert result.passed is False
        assert "squadops login" in result.fix_command

    def test_expired_token(self):
        """Expired token -> fail."""
        mock_token = MagicMock()
        with patch("squadops.cli.auth.load_cached_token", return_value=mock_token):
            with patch("squadops.cli.auth.is_expired", return_value=True):
                result = check_auth_token()
        assert result.passed is False
        assert "expired" in result.message

    def test_valid_token(self):
        """Valid token -> pass with remaining time."""
        import time

        mock_token = MagicMock()
        mock_token.expires_at = time.time() + 3600
        with patch("squadops.cli.auth.load_cached_token", return_value=mock_token):
            with patch("squadops.cli.auth.is_expired", return_value=False):
                result = check_auth_token()
        assert result.passed is True
        assert "remaining" in result.message


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


class TestRunChecks:
    def test_skips_gpu_for_non_spark(self):
        """dev-mac profile doesn't run GPU checks (no nvidia deps)."""
        profile = _profile(
            system_deps=[
                SystemDep(name="git", install="brew", check="git --version", package="git"),
            ]
        )
        with (
            patch("squadops.bootstrap.setup.checks.check_python_version") as mock_py,
            patch("squadops.bootstrap.setup.checks.check_venv_exists") as mock_venv,
            patch("squadops.bootstrap.setup.checks.check_platform") as mock_plat,
            patch("squadops.bootstrap.setup.checks.check_system_dep") as mock_dep,
            patch("squadops.bootstrap.setup.checks.check_nvidia_gpu") as mock_gpu,
            patch("squadops.bootstrap.setup.checks.check_auth_token") as mock_auth,
        ):
            mock_py.return_value = CheckResult("py", "python", True, "ok")
            mock_venv.return_value = CheckResult("venv", "python", True, "ok")
            mock_plat.return_value = CheckResult("plat", "platform", True, "ok")
            mock_dep.return_value = CheckResult("dep", "tools", True, "ok")
            mock_auth.return_value = CheckResult("auth", "auth", True, "ok")
            run_checks(profile)
            mock_gpu.assert_not_called()

    def test_runs_gpu_for_nvidia_profile(self):
        """Profile with nvidia deps triggers GPU checks."""
        profile = _profile(
            system_deps=[
                SystemDep(name="nvidia-smi", install="none", check="nvidia-smi"),
            ]
        )
        with (
            patch("squadops.bootstrap.setup.checks.check_python_version") as mock_py,
            patch("squadops.bootstrap.setup.checks.check_venv_exists") as mock_venv,
            patch("squadops.bootstrap.setup.checks.check_platform") as mock_plat,
            patch("squadops.bootstrap.setup.checks.check_system_dep") as mock_dep,
            patch("squadops.bootstrap.setup.checks.check_nvidia_gpu") as mock_gpu,
            patch("squadops.bootstrap.setup.checks.check_auth_token") as mock_auth,
        ):
            mock_py.return_value = CheckResult("py", "python", True, "ok")
            mock_venv.return_value = CheckResult("venv", "python", True, "ok")
            mock_plat.return_value = CheckResult("plat", "platform", True, "ok")
            mock_dep.return_value = CheckResult("dep", "tools", True, "ok")
            mock_gpu.return_value = [CheckResult("gpu", "gpu", True, "ok")]
            mock_auth.return_value = CheckResult("auth", "auth", True, "ok")
            run_checks(profile)
            mock_gpu.assert_called_once()

    def test_category_filter(self):
        """--check category filters to only that category."""
        profile = _profile()
        with (
            patch("squadops.bootstrap.setup.checks.check_python_version") as mock_py,
            patch("squadops.bootstrap.setup.checks.check_venv_exists") as mock_venv,
            patch("squadops.bootstrap.setup.checks.check_platform") as mock_plat,
            patch("squadops.bootstrap.setup.checks.check_auth_token") as mock_auth,
        ):
            mock_py.return_value = CheckResult("py", "python", True, "ok")
            mock_venv.return_value = CheckResult("venv", "python", True, "ok")
            results = run_checks(profile, category="python")
            mock_plat.assert_not_called()
            mock_auth.assert_not_called()
            assert len(results) == 2

    def test_fix_command_present_on_failures(self):
        """Every hard failure has a non-None fix_command."""
        # Use real check functions with mocked externals
        dep = SystemDep(name="missing", install="brew", check="missing_tool", package="missing")
        with patch("shutil.which", return_value=None):
            result = check_system_dep(dep)
        assert result.passed is False
        assert result.fix_command is not None


# ---------------------------------------------------------------------------
# Squad model-availability check (#224 doctor parity — shares the create-time
# decision so `doctor` and cycle-create can't drift on "is the model available").
# ---------------------------------------------------------------------------


def _squad_profile(models, *, pid="full"):
    agents = tuple(
        AgentProfileEntry(
            agent_id=f"a{i}", role=f"r{i}", model=m, enabled=True, serves_roles=(f"r{i}",)
        )
        for i, m in enumerate(models)
    )
    return SquadProfile(
        profile_id=pid,
        name="X",
        description="",
        version=1,
        agents=agents,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


class TestSquadModelChecks:
    """`_collect_squad_checks` maps the shared model-availability decision to doctor
    CheckResults: available→pass(✓), missing→hard fail(✗), unreachable→warn(~)."""

    def _run(
        self,
        monkeypatch,
        *,
        installed,
        squad=None,
        squad_profile="full",
        not_found=False,
        engine=None,
    ):
        class _FakeCSP:
            def __init__(self, *a, **k):
                pass

            async def get_profile(self, pid):
                if not_found:
                    raise ProfileNotFoundError(pid)
                return squad

        monkeypatch.setattr("adapters.cycles.config_squad_profile.ConfigSquadProfile", _FakeCSP)
        monkeypatch.setattr(checks_mod, "_query_ollama_models", lambda: installed)
        return checks_mod._collect_squad_checks(
            SimpleNamespace(squad_profile=squad_profile, inference_engine=engine)
        )

    def test_all_models_available_passes(self, monkeypatch):
        results = self._run(
            monkeypatch, squad=_squad_profile(["qwen3.6:27b"]), installed={"qwen3.6:27b", "x:1b"}
        )
        assert len(results) == 1
        assert results[0].passed is True
        assert results[0].category == "squad"

    def test_missing_model_is_hard_fail(self, monkeypatch):
        results = self._run(
            monkeypatch, squad=_squad_profile(["qwen3.6:27b"]), installed={"qwen2.5:7b"}
        )
        (r,) = results
        assert r.passed is False and r.heuristic is False  # ✗ hard fail
        assert "qwen3.6:27b" in r.message

    def test_unreachable_backend_warns_not_fails(self, monkeypatch):
        """installed=None (ollama unreachable) → heuristic warn (~), never a hard fail."""
        results = self._run(monkeypatch, squad=_squad_profile(["qwen3.6:27b"]), installed=None)
        (r,) = results
        assert r.passed is False and r.heuristic is True  # ~ warn-and-allow

    def test_empty_backend_is_hard_fail_not_warn(self, monkeypatch):
        """Reachable-but-empty (set(), not None) is verifiable → hard fail, not warn."""
        results = self._run(monkeypatch, squad=_squad_profile(["qwen3.6:27b"]), installed=set())
        (r,) = results
        assert r.passed is False and r.heuristic is False

    @pytest.mark.parametrize(
        ("model", "passed", "said"),
        [
            ("qwen3.8-27b-tf-nvfp4", True, "are available"),
            ("qwen3.8:27b", False, "requires model `qwen3.8:27b`, but the LLM backend has"),
        ],
        ids=["the recipe's served id", "an Ollama model"],
    )
    def test_on_tensorfold_the_squad_is_checked_against_the_recipes_served_id(
        self, monkeypatch, model, passed, said
    ):
        """#2229. Bug caught: a TensorFold deploy's squad checked against Ollama, which is stopped
        beside it, so every doctor run warns and a squad on a model TensorFold does not serve
        passes unseen."""
        engine = InferenceEngine("tensorfold", "r.yaml", "qwen3.8-27b-tf-nvfp4")
        results = self._run(
            monkeypatch, squad=_squad_profile([model]), installed={"qwen3.8:27b"}, engine=engine
        )
        (r,) = results
        assert (r.passed, r.heuristic) == (passed, False)
        assert said in r.message

    def test_no_squad_profile_yields_no_checks(self, monkeypatch):
        assert self._run(monkeypatch, installed=set(), squad_profile=None) == []

    def test_unknown_squad_profile_is_reported(self, monkeypatch):
        results = self._run(monkeypatch, installed=set(), not_found=True)
        (r,) = results
        assert r.passed is False
        assert "not defined" in r.message


class TestBrokerHygiene:
    """#328: doctor flags retired-scheme queues and undrained backlogs.

    Each test patches _query_broker_queues (the docker/rabbitmqctl boundary) so
    the hygiene logic is exercised without a live broker.
    """

    _Q = "squadops.bootstrap.setup.checks._query_broker_queues"

    def test_retired_scheme_queues_hard_fail(self):
        with patch(
            self._Q,
            return_value=[
                {"name": "max_replies", "messages": 0, "consumers": 1},
                {"name": "cycle_results_run_abc", "messages": 0, "consumers": 0},
                {"name": "cycle_results_run_def", "messages": 0, "consumers": 0},
            ],
        ):
            results = checks_mod.check_broker_hygiene()
        retired = [r for r in results if r.name == "broker:retired-queues"]
        assert len(retired) == 1
        r = retired[0]
        assert r.passed is False and r.heuristic is False
        assert "2 queue(s)" in r.message
        assert r.fix_command is not None

    def test_undrained_backlog_hard_fail(self):
        """A queue with messages and no consumer is flagged even if its name is
        the current SIP-0094 scheme — the general hygiene signal, not just cruft."""
        with patch(
            self._Q,
            return_value=[
                {"name": "eve_replies", "messages": 7, "consumers": 0},
                {"name": "max_replies", "messages": 0, "consumers": 1},
            ],
        ):
            results = checks_mod.check_broker_hygiene()
        undrained = [r for r in results if r.name == "broker:undrained-queues"]
        assert len(undrained) == 1
        assert undrained[0].passed is False and undrained[0].heuristic is False
        assert "eve_replies (7 msg)" in undrained[0].detail

    def test_a_consumed_queue_with_messages_is_not_flagged(self):
        """messages>0 WITH a consumer is normal in-flight work, not a backlog."""
        with patch(
            self._Q,
            return_value=[{"name": "max_comms", "messages": 3, "consumers": 1}],
        ):
            results = checks_mod.check_broker_hygiene()
        assert [r.name for r in results] == ["broker:queues"]
        assert results[0].passed is True

    def test_retired_and_undrained_both_reported(self):
        with patch(
            self._Q,
            return_value=[
                {"name": "cycle_results_run_abc", "messages": 48, "consumers": 0},
            ],
        ):
            results = checks_mod.check_broker_hygiene()
        names = {r.name for r in results}
        # The one retired queue is both wrong-scheme AND an undrained backlog.
        assert names == {"broker:retired-queues", "broker:undrained-queues"}
        assert all(r.passed is False for r in results)

    def test_clean_broker_passes(self):
        with patch(
            self._Q,
            return_value=[
                {"name": "max_replies", "messages": 0, "consumers": 1},
                {"name": "eve_replies", "messages": 0, "consumers": 1},
            ],
        ):
            results = checks_mod.check_broker_hygiene()
        assert len(results) == 1
        assert results[0].passed is True
        assert "2 broker queue(s) healthy" in results[0].message

    def test_unqueryable_broker_warns_not_fails(self):
        """docker down / broker unreachable → heuristic warn (~), never a hard
        fail — doctor must not go red just because the broker isn't up."""
        with patch(self._Q, return_value=None):
            results = checks_mod.check_broker_hygiene()
        assert len(results) == 1
        assert results[0].passed is False
        assert results[0].heuristic is True

    def test_collect_gates_on_rabbitmq_service_present(self):
        """Broker checks run only when the profile declares the rabbitmq service
        (mirrors GPU gating on an nvidia dep)."""
        with_broker = _profile(
            docker_services=[DockerService(name="rabbitmq", healthcheck="tcp", port=5672)]
        )
        without_broker = _profile(
            docker_services=[DockerService(name="postgres", healthcheck="tcp", port=5432)]
        )
        with patch(self._Q, return_value=[]) as mock_q:
            assert checks_mod._collect_broker_checks(without_broker) == []
            mock_q.assert_not_called()
            checks_mod._collect_broker_checks(with_broker)
            mock_q.assert_called_once()


class TestVerificationChecks:
    """SIP-0096 §8 doctor verification category: does the deployment provision the
    tooling each tooling-backed framework check needs? (create-time-preflight parity)."""

    _R = "squadops.bootstrap.setup.checks.resolve_provisioned_tooling"

    def test_provisioned_tooling_passes(self):
        with patch(self._R, return_value=frozenset({"node"})):
            results = checks_mod._collect_verification_checks(_profile())
        frontend = next(r for r in results if r.name == "check_tooling:frontend_build")
        assert frontend.passed is True and frontend.category == "verification"

    def test_absent_tooling_fails_with_fix(self):
        """No Node provisioned → the frontend check is non-executable; doctor flags
        it (and preflight would reject a profile requiring it) with a fix."""
        with patch(self._R, return_value=frozenset()):
            results = checks_mod._collect_verification_checks(_profile())
        frontend = next(r for r in results if r.name == "check_tooling:frontend_build")
        assert frontend.passed is False
        assert frontend.fix_command and "pinned-tools.txt" in frontend.fix_command

    def test_unresolved_provisioning_is_heuristic_pass_not_red(self):
        """Can't resolve provisioning → heuristic pass, never a false red (the
        broker pattern) — doctor must not fail when it cannot verify."""
        with patch(self._R, return_value=None):
            results = checks_mod._collect_verification_checks(_profile())
        frontend = next(r for r in results if r.name == "check_tooling:frontend_build")
        assert frontend.passed is True and frontend.heuristic is True

    def test_verification_category_is_runnable_and_registered(self):
        with patch(self._R, return_value=frozenset({"node"})):
            results = run_checks(_profile(), category="verification")
        assert results and all(r.category == "verification" for r in results)


class TestMemoryContainment:
    """#1178. The kernel's OOM killer does not fire during thrash — swap is technically
    still available — so a memory runaway on the Spark does not produce one dead process
    and a live box, it produces a box that answers nothing. 2026-08-29: 95 minutes
    unreachable, ~800 MB free throughout, ended by a power cycle.
    """

    def _containment(self, **kw):
        from squadops.bootstrap.setup.profile import MemoryContainment

        base = dict(
            daemon="earlyoom",
            package="earlyoom",
            free_memory_percent=10,
            free_swap_percent=100,
            swappiness=10,
        )
        base.update(kw)
        return MemoryContainment(**base)

    def _systemctl(self, *, state: str, exec_start: str = ""):
        """MainPID reads 0 so `_effective_command` falls back to the declared ExecStart —
        the fallback path, which is what these cases are about."""

        def fake(*args: str):
            if args[:1] == ("is-active",):
                return (0 if state == "active" else 3), state
            if args[:3] == ("show", "-p", "MainPID"):
                return 0, "0"
            if args[0] == "show":
                return 0, exec_start
            return 0, ""

        return fake

    @pytest.mark.parametrize(
        ("exec_start", "expected"),
        [
            ("/usr/bin/earlyoom -m 10 -s 100", (10, 100)),
            ("/usr/bin/earlyoom -m10 -s100", (10, 100)),
            ("/usr/bin/earlyoom -m 5,2 -s 10,5", (5, 10)),
            ("/usr/bin/earlyoom -m 10%", (10, None)),
            ("/usr/bin/earlyoom", (None, None)),
        ],
        ids=["spaced", "joined", "kill-pair", "percent-suffix", "no-flags"],
    )
    def test_thresholds_are_read_off_the_units_actual_command(self, exec_start, expected):
        """Read from what the unit RUNS, not from /etc/default: a drop-in or a hand-edited
        unit changes the former and leaves the latter looking right. Bug caught: a parser
        that only handles one of the spellings and silently reports no threshold."""
        assert checks_mod._earlyoom_thresholds(exec_start) == expected

    def test_an_inactive_daemon_fails(self, monkeypatch):
        """The box's state today. Bug caught: a doctor that reports the gap as fine."""
        monkeypatch.setattr(checks_mod, "_systemctl", self._systemctl(state="inactive"))
        monkeypatch.setattr(checks_mod.subprocess, "run", MagicMock(side_effect=OSError))

        results = checks_mod.check_memory_containment(self._containment())

        daemon = next(r for r in results if r.name == "memory:earlyoom")
        assert daemon.passed is False and daemon.heuristic is False
        assert "takes the box" in daemon.message
        assert "apt install earlyoom" in daemon.fix_command

    def test_the_thresholds_are_read_from_the_running_process_not_the_declared_unit(
        self, monkeypatch, tmp_path
    ):
        """The defect this check shipped with, caught the first time it ran on the box.

        Debian's earlyoom unit declares `/usr/bin/earlyoom $EARLYOOM_ARGS` and systemd
        expands that from an EnvironmentFile at start, so `systemctl show -p ExecStart`
        NEVER contains the thresholds. Reading it reported "free-swap threshold is unset"
        against a daemon running with exactly the right ones — a readout that could not see
        what it was asking about, reporting a real-looking failure. Which is the class this
        check exists to catch, so it must not be the class this check is.
        """
        cmdline = tmp_path / "cmdline"
        cmdline.write_bytes(b"/usr/bin/earlyoom\x00-m\x0010\x00-s\x00100\x00")

        def fake_systemctl(*args: str):
            if args[:1] == ("is-active",):
                return 0, "active"
            if args[:3] == ("show", "-p", "MainPID"):
                return 0, "4242"
            if args[:3] == ("show", "-p", "ExecStart"):
                # what systemd really returns: the UNEXPANDED declaration
                return 0, "{ path=/usr/bin/earlyoom ; argv[]=/usr/bin/earlyoom $EARLYOOM_ARGS }"
            return 0, ""

        monkeypatch.setattr(checks_mod, "_systemctl", fake_systemctl)
        monkeypatch.setattr(
            checks_mod, "Path", lambda p: cmdline if p == "/proc/4242/cmdline" else Path(p)
        )
        monkeypatch.setattr(checks_mod.subprocess, "run", MagicMock(side_effect=OSError))

        results = checks_mod.check_memory_containment(self._containment())

        swap = next(r for r in results if "swap threshold" in r.name)
        assert swap.passed is True, swap.message

    def test_an_active_daemon_whose_swap_threshold_can_veto_the_kill_fails(self, monkeypatch):
        """THE check, and the reason "installed" is not the property that matters.

        earlyoom kills only when available memory AND free swap are both under threshold.
        The 2026-08-29 livelock ran with 23% of swap free from the cliff to the power
        cycle, so a stock `-s 10` would have watched the box die without ever firing. A
        check that stopped at "the daemon is active" would have passed throughout the
        outage it exists to prevent.
        """
        monkeypatch.setattr(
            checks_mod,
            "_systemctl",
            self._systemctl(state="active", exec_start="/usr/bin/earlyoom -m 10 -s 10"),
        )
        monkeypatch.setattr(checks_mod.subprocess, "run", MagicMock(side_effect=OSError))

        results = checks_mod.check_memory_containment(self._containment())

        assert next(r for r in results if r.name == "memory:earlyoom").passed is True
        swap = next(r for r in results if "swap threshold" in r.name)
        assert swap.passed is False and swap.heuristic is False
        assert "23% of swap still free" in swap.message
        assert "-s 100" in swap.fix_command

    def test_a_correctly_configured_daemon_passes(self, monkeypatch):
        """The over-rejection control: containment that CAN fire is not reported as a gap."""
        monkeypatch.setattr(
            checks_mod,
            "_systemctl",
            self._systemctl(state="active", exec_start="/usr/bin/earlyoom -m 10 -s 100"),
        )
        monkeypatch.setattr(
            checks_mod.subprocess,
            "run",
            MagicMock(return_value=SimpleNamespace(stdout="10\n", returncode=0)),
        )

        results = checks_mod.check_memory_containment(self._containment())

        assert all(r.passed for r in results), [r.message for r in results if not r.passed]

    def test_swappiness_is_a_warning_never_a_hard_fail(self, monkeypatch):
        """Lowering swappiness lengthens the runway before thrash; it bounds nothing. It is
        mitigation, so it discloses without failing the box. Bug caught: a mitigation
        promoted to containment, which would make a doctor red for the wrong reason."""
        monkeypatch.setattr(
            checks_mod,
            "_systemctl",
            self._systemctl(state="active", exec_start="/usr/bin/earlyoom -m 10 -s 100"),
        )
        monkeypatch.setattr(
            checks_mod.subprocess,
            "run",
            MagicMock(return_value=SimpleNamespace(stdout="60\n", returncode=0)),
        )

        results = checks_mod.check_memory_containment(self._containment())

        swappiness = next(r for r in results if r.name == "memory:swappiness")
        assert swappiness.passed is False
        assert swappiness.heuristic is True, "a mitigation must not hard-fail the box"
        assert "60" in swappiness.message

    def test_no_systemctl_is_unverifiable_not_a_failure(self, monkeypatch):
        """On a box without systemd the question cannot be asked. Reporting it as a
        containment failure would be the "could not be asked read as an answer" defect."""
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (127, ""))

        results = checks_mod.check_memory_containment(self._containment())

        assert len(results) == 1
        assert results[0].heuristic is True and "cannot be verified" in results[0].message

    def test_a_profile_declaring_no_containment_is_asked_nothing(self):
        """Mirrors how the GPU checks gate on an nvidia dependency: a laptop profile makes
        no claim, so the doctor makes no complaint. Bug caught: dev-mac going red for a
        daemon it never wanted."""
        assert checks_mod._collect_memory_checks(load_bootstrap_profile("dev-mac")) == []
        assert checks_mod._collect_memory_checks(load_bootstrap_profile("dev-pc")) == []

    def test_the_spark_profile_declares_containment_that_swap_cannot_veto(self):
        """The declaration itself is the fix's contract — the bootstrap writes these
        thresholds and the doctor verifies them, so a drift between the two is a test
        failure rather than a live incident."""
        containment = load_bootstrap_profile("local-spark").memory_containment

        assert containment is not None
        assert containment.daemon == "earlyoom"
        assert containment.free_swap_percent == 100, (
            "at anything less, free swap can veto the kill — which is why the 2026-08-29 "
            "livelock ran to a power cycle"
        )
        assert checks_mod._collect_memory_checks(load_bootstrap_profile("local-spark"))


class TestDockerDaemon:
    """#3887: the Docker daemon crashed on 2026-12-27, the next one stopped every container of the
    deploy, and nothing on the box said that the setting which prevents it was off."""

    _FIX = "./scripts/dev/ops/docker_live_restore.py on"

    def _rows(self, monkeypatch, profile: str, info: tuple[int, str], restarts: str) -> dict:
        """The docker category as the doctor runs it, with the daemon and systemd answering."""
        monkeypatch.setattr(
            checks_mod,
            "check_docker_service",
            lambda svc: checks_mod.CheckResult(svc.name, "docker", True, "up"),
        )
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (0, restarts))

        def run(command, **kwargs):
            assert command[:2] == ["docker", "info"]
            return MagicMock(returncode=info[0], stdout=info[1])

        monkeypatch.setattr(checks_mod.subprocess, "run", run)
        rows = checks_mod.run_checks(load_bootstrap_profile(profile), category="docker")
        return {row.name: row for row in rows if row.name.startswith("docker:")}

    @pytest.mark.parametrize(
        ("info", "passed", "heuristic", "said", "fix"),
        [
            ((0, "true\n"), True, False, "live-restore is on", None),
            ((0, "false\n"), False, False, "nothing starts them again", _FIX),
            # `docker info` prints its template's zero value when the daemon is away, and exits 1.
            ((1, "false\n"), False, True, "the Docker daemon doesn't answer", None),
        ],
        ids=["on", "off", "no-daemon"],
    )
    def test_the_running_daemon_is_asked(self, monkeypatch, info, passed, heuristic, said, fix):
        rows = self._rows(monkeypatch, "local-spark", info, "0")

        assert list(rows) == ["docker:live-restore"]
        row = rows["docker:live-restore"]
        assert (row.passed, row.heuristic, row.fix_command) == (passed, heuristic, fix)
        assert said in row.message

    @pytest.mark.parametrize(("restarts", "said"), [("1", "by itself once"), ("3", "3 times")])
    def test_a_crash_since_the_last_start_is_a_warning_and_not_a_failure(
        self, monkeypatch, restarts, said
    ):
        row = self._rows(monkeypatch, "local-spark", (0, "true"), restarts)["docker:daemon-crashes"]

        assert (row.passed, row.heuristic) == (False, True)
        assert said in row.message

    def test_a_profile_that_makes_no_claim_is_asked_nothing(self, monkeypatch):
        """Docker Desktop has no systemd and no such setting to answer for."""
        assert self._rows(monkeypatch, "dev-mac", (0, "false"), "1") == {}


_REAL_MAIN_CHECKOUT = checks_mod._main_checkout


class TestMemoryWatchdog:
    """#3578: the Spark served on TensorFold for two months with the watchdog's unit never
    installed, and the doctor had nothing to say about it."""

    _INSTALL = "./scripts/dev/ops/install_host_unit.sh squadops-memory-watchdog"
    _START = "./scripts/dev/ops/engine_switch.py to-tensorfold"

    @pytest.fixture(autouse=True)
    def running(self, monkeypatch, tmp_path) -> set[str]:
        """No watchdog record and no engine container but what a test puts there, so the
        host's own are never read."""
        containers: set[str] = set()
        monkeypatch.setattr(checks_mod, "_watchdog_records", lambda: tmp_path)
        monkeypatch.setattr(checks_mod, "_main_checkout", lambda: tmp_path)
        monkeypatch.setattr(checks_mod, "_container_running", containers.__contains__)
        return containers

    @staticmethod
    def _record(tmp_path, stamp: str, *events: dict) -> None:
        lines = "".join(json.dumps(event) + "\n" for event in events)
        (tmp_path / f"{stamp}-watchdog.jsonl").write_text(lines, encoding="utf-8")

    @staticmethod
    def _left(reason: str, recipe: str | None = "infra/tensorfold/recipes/r.yaml") -> dict:
        return {"event": "left_stopped", "reason": reason, "recipe": recipe, "at": "T1"}

    @pytest.mark.parametrize(
        ("recipe", "named"),
        [
            ("infra/tensorfold/recipes/r.yaml", "infra/tensorfold/recipes/r.yaml"),
            (None, "infra/tensorfold/recipes/<recipe>.yaml"),
        ],
        ids=["recipe-known", "recipe-unknown"],
    )
    def test_an_engine_left_stopped_fails_and_names_the_command(
        self, monkeypatch, tmp_path, recipe, named
    ):
        """SIP-0111 §9zd rule 6, entered at ``run_checks``. Bug caught: the watchdog's own
        unit is active, so the doctor passes a box whose engine it left stopped."""
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (0, "active"))
        self._record(tmp_path, "20261229T100000Z", {"event": "kill"}, self._left("why", recipe))

        rows = checks_mod.run_checks(load_bootstrap_profile("local-spark"), category="memory")

        [row] = [r for r in rows if r.name == "memory:squadops-memory-watchdog"]
        assert (row.passed, row.heuristic) == (False, False)
        assert row.message == "the memory watchdog left TensorFold stopped (why, at T1)"
        assert row.fix_command == f"{self._START} {named}"

    def test_a_later_record_with_no_word_of_the_engine_does_not_clear_it(
        self, monkeypatch, tmp_path
    ):
        """A restarted watchdog writes a new record; a half-written line is not a restore."""
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (0, "active"))
        self._record(tmp_path, "20261229T100000Z", self._left("why"))
        self._record(tmp_path, "20261229T110000Z", {"event": "watching"})
        (tmp_path / "20261229T120000Z-watchdog.jsonl").write_text('{"eve', encoding="utf-8")

        assert checks_mod.check_memory_watchdog().passed is False

    @pytest.mark.parametrize("event", ["restored", "restored_not_recorded"])
    def test_a_later_restoration_clears_it(self, monkeypatch, tmp_path, event):
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (0, "active"))
        self._record(tmp_path, "20261229T100000Z", self._left("why"))
        self._record(tmp_path, "20261229T110000Z", {"event": event})

        assert checks_mod.check_memory_watchdog().passed is True

    _ON_TENSORFOLD = "COMPOSE_FILE=docker-compose.yml:docker-compose.tensorfold.yml\n"
    _ON_OLLAMA = "COMPOSE_FILE=docker-compose.yml\n"

    @pytest.mark.parametrize(
        ("containers", "env", "passed"),
        [
            (("squadops-tensorfold",), _ON_TENSORFOLD, True),
            (("squadops-ollama",), _ON_OLLAMA, True),
            (("squadops-ollama",), "POSTGRES_USER=squadops\n", True),
            (("squadops-ollama",), _ON_TENSORFOLD, False),
            ((), _ON_TENSORFOLD, False),
            ((), _ON_OLLAMA, False),
            (("squadops-ollama",), None, False),
            (("squadops-ollama",), b"\xff\xfe", False),
        ],
        ids=[
            "tensorfold-back",
            "switched-to-ollama",
            "env-names-no-compose-file",
            "ollama-up-deploy-on-tensorfold",
            "nothing-runs-deploy-on-tensorfold",
            "nothing-runs-deploy-on-ollama",
            "no-env",
            "env-not-text",
        ],
    )
    def test_it_fails_until_there_is_nothing_left_to_bring_back(
        self, monkeypatch, tmp_path, running, containers, env, passed
    ):
        """#3910, entered at ``run_checks``. Bug caught: a switch to Ollama that failed to move
        the clients leaves Ollama up and the deploy on TensorFold, and the doctor passed it."""
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (0, "active"))
        self._record(tmp_path, "20261229T100000Z", self._left("why"))
        running.update(containers)
        if env is not None:
            (tmp_path / ".env").write_bytes(env if isinstance(env, bytes) else env.encode())

        rows = checks_mod.run_checks(load_bootstrap_profile("local-spark"), category="memory")

        [row] = [r for r in rows if r.name == "memory:squadops-memory-watchdog"]
        assert row.passed is passed
        if not passed:
            assert row.message == "the memory watchdog left TensorFold stopped (why, at T1)"
            assert row.fix_command == f"{self._START} infra/tensorfold/recipes/r.yaml"

    def test_from_a_worktree_the_deploys_env_is_the_main_checkouts(
        self, monkeypatch, tmp_path, running
    ):
        """Bug caught: the worktree's own ``.env`` read, which is not what the deploy runs."""
        main, worktree = tmp_path / "main", tmp_path / "worktree"
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C"]
        subprocess.run(["git", "init", "-q", str(main)], check=True)
        subprocess.run(
            [*git, str(main), "commit", "-q", "--allow-empty", "--no-verify", "-m", "x"],
            check=True,
        )
        subprocess.run([*git, str(main), "worktree", "add", "-q", str(worktree)], check=True)
        (main / ".env").write_text(self._ON_TENSORFOLD, encoding="utf-8")
        (worktree / ".env").write_text(self._ON_OLLAMA, encoding="utf-8")
        monkeypatch.setattr(checks_mod, "_main_checkout", _REAL_MAIN_CHECKOUT)
        monkeypatch.setattr(checks_mod, "REPO", worktree)
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (0, "active"))
        self._record(tmp_path, "20261229T100000Z", self._left("why"))
        running.add("squadops-ollama")

        assert checks_mod.check_memory_watchdog().passed is False

    def test_a_restored_engine_with_no_deploy_record_fails_until_one_is_made(
        self, monkeypatch, tmp_path
    ):
        """SIP-0111 §9zd rule 3, entered at ``run_checks``. Bug caught: the engine is back and
        the watchdog's unit active, so the doctor passes a box whose deploy record is stale."""
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (0, "active"))
        self._record(tmp_path, "20261229T100000Z", {"event": "restored_not_recorded"})
        mark = tmp_path / "deploy_unrecorded"
        mark.write_text("T1\n", encoding="utf-8")

        rows = checks_mod.run_checks(load_bootstrap_profile("local-spark"), category="memory")

        [row] = [r for r in rows if r.name == "memory:squadops-memory-watchdog"]
        assert (row.passed, row.fix_command) == (False, "./scripts/dev/ops/record_deploy.sh")
        assert "the deploy was not recorded (at T1)" in row.message
        mark.unlink()  # record_deploy.sh succeeded
        assert checks_mod.check_memory_watchdog().passed is True

    def test_the_names_the_check_asks_for_are_the_switchs(self):
        """Bug caught: the switch's container or overlay renamed, so a running engine reads as
        stopped, or a deploy on TensorFold reads as one on Ollama."""
        switch = _REPO_ROOT / "scripts" / "dev" / "ops" / "engine_switch.py"

        source = switch.read_text(encoding="utf-8")
        assert f'TF_CONTAINER = "{checks_mod.TENSORFOLD_CONTAINER}"' in source
        assert f'TF_OVERLAY = "{checks_mod.TENSORFOLD_OVERLAY}"' in source

    @pytest.mark.parametrize(
        ("answer", "passed", "said", "fix"),
        [
            ((0, "active"), True, "is active", None),
            # What systemctl answers on the Spark for a unit that isn't there: "inactive", rc 4.
            ((4, "inactive"), False, "is not installed while the deploy serves", _INSTALL),
            ((3, "inactive"), False, "is inactive while the deploy serves", _INSTALL),
            ((3, "failed"), False, "is failed while the deploy serves", _INSTALL),
            ((3, ""), False, "is in an unknown state while", _INSTALL),
        ],
        ids=["active", "never-installed", "stopped", "failed", "no-word"],
    )
    def test_the_units_state_is_the_finding(self, monkeypatch, answer, passed, said, fix):
        asked: list[tuple[str, ...]] = []
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: asked.append(a) or answer)

        result = checks_mod.check_memory_watchdog()

        assert asked == [("is-active", "squadops-memory-watchdog.service")]
        assert (result.passed, result.fix_command) == (passed, fix)
        assert said in result.message
        assert (result.name, result.category) == ("memory:squadops-memory-watchdog", "memory")

    def test_no_systemctl_is_unverifiable_not_a_missing_watchdog(self, monkeypatch):
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (127, ""))

        result = checks_mod.check_memory_watchdog()

        assert (result.passed, result.heuristic, result.fix_command) == (False, True, None)
        assert "cannot be verified" in result.message

    def test_the_doctor_asks_it_of_the_profile_that_serves_on_tensorfold_and_no_other(
        self, monkeypatch
    ):
        """The wiring test: enters at ``run_checks``, the doctor's own entry, with each real
        profile and systemctl answering as the Spark's did. Bug caught: the check written and
        never collected, or asked of a laptop that has no TensorFold to guard."""
        monkeypatch.setattr(checks_mod, "_systemctl", lambda *a: (4, "inactive"))

        def watchdog_rows(profile: str) -> list:
            rows = checks_mod.run_checks(load_bootstrap_profile(profile), category="memory")
            return [r for r in rows if r.name == "memory:squadops-memory-watchdog"]

        [row] = watchdog_rows("local-spark")
        assert (row.passed, row.fix_command) == (False, self._INSTALL)
        assert watchdog_rows("dev-mac") == [] and watchdog_rows("dev-pc") == []

    def test_the_unit_the_check_names_is_the_one_the_installer_installs(self):
        """Bug caught: the unit renamed in ``infra/systemd`` while the doctor goes on asking
        for the old name, which reads "not installed" on every box for ever."""
        unit = _REPO_ROOT / "infra" / "systemd" / f"{checks_mod.MEMORY_WATCHDOG_UNIT}.service"

        assert unit.is_file()
        assert "memory_watchdog.py" in unit.read_text(encoding="utf-8")


def test_the_doctor_reads_where_the_watchdog_writes():
    """Outside the class, whose fixture fakes this. Bug caught: the doctor reading a worktree's
    own ``var`` while the watchdog writes in the main checkout's, so it never sees a line."""
    source = _REPO_ROOT / "scripts" / "dev" / "checkouts.py"
    spec = importlib.util.spec_from_file_location("checkouts_for_checks", source)
    checkouts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checkouts)

    main = checkouts.main_checkout(_REPO_ROOT)

    assert checks_mod._watchdog_records() == main / "var" / "engine_switch"


# ---------------------------------------------------------------------------
# Database isolation check (#1180): the integration-test role authenticates on its own
# database AND is refused by the deployment database with the permission error.
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[4]
_PORT = 5432


def _probe_by_database(answers: dict[str, ConnectionProbe]):
    """A probe that answers per database name — what the server said, keyed by which
    database the DSN asked for — and records the DSNs it was handed."""
    asked: list[str] = []

    def probe(dsn: str) -> ConnectionProbe:
        asked.append(dsn)
        return answers[database_name_of(dsn)]

    probe.asked = asked  # type: ignore[attr-defined]
    return probe


_ACCEPTED = ConnectionProbe(connected=True)
_PERMISSION_DENIED = ConnectionProbe(
    connected=False, sqlstate="42501", error='permission denied for database "squadops"'
)
_BAD_PASSWORD = ConnectionProbe(
    connected=False,
    sqlstate="28P01",
    error='password authentication failed for user "squadops_test"',
)
_NO_SUCH_DATABASE = ConnectionProbe(
    connected=False, sqlstate="3D000", error='database "squadops" does not exist'
)
_UNREACHABLE = ConnectionProbe(connected=False, error="connection refused", unreachable=True)


class TestDatabaseIsolation:
    def test_refused_with_permission_error_passes(self):
        """The one shape that is evidence: accepted by its own database, refused by the
        deployment database with 42501."""
        probe = _probe_by_database(
            {TEST_DB_NAME: _ACCEPTED, DEPLOYMENT_DB_NAME: _PERMISSION_DENIED}
        )
        result = check_test_database_isolation(port=_PORT, password="pw", probe=probe)
        assert result.passed is True and result.category == "database"
        assert TEST_DB_ROLE in result.message and DEPLOYMENT_DB_NAME in result.message
        # Both probes went out as the test role, in that order, on the profile's port.
        assert [database_name_of(d) for d in probe.asked] == [TEST_DB_NAME, DEPLOYMENT_DB_NAME]
        prefix = f"postgresql://{TEST_DB_ROLE}:pw@localhost:{_PORT}/"
        assert all(d.startswith(prefix) for d in probe.asked)

    def test_role_that_can_connect_to_the_deployment_database_fails_hard(self):
        """The incident shape. A check that only proved the test database reachable
        would pass here; this one must go red and name the missing grant."""
        probe = _probe_by_database({TEST_DB_NAME: _ACCEPTED, DEPLOYMENT_DB_NAME: _ACCEPTED})
        result = check_test_database_isolation(port=_PORT, password="pw", probe=probe)
        assert result.passed is False and result.heuristic is False
        assert "CAN connect" in result.message
        assert f"REVOKE CONNECT ON DATABASE {DEPLOYMENT_DB_NAME} FROM PUBLIC" in result.message
        assert result.fix_command is not None

    def test_missing_role_fails_hard_and_never_probes_the_deployment_database(self):
        """Role absent (Postgres answers 28P01 for a nonexistent role too) → hard fail
        with the fix. The negative is not attempted: a refusal by the deployment database
        for the same reason would read as a false pass."""
        probe = _probe_by_database({TEST_DB_NAME: _BAD_PASSWORD, DEPLOYMENT_DB_NAME: _ACCEPTED})
        result = check_test_database_isolation(port=_PORT, password="pw", probe=probe)
        assert result.passed is False and result.heuristic is False
        assert "cannot authenticate" in result.message
        assert TEST_DB_PASSWORD_ENV in result.message
        assert result.fix_command is not None
        assert [database_name_of(d) for d in probe.asked] == [TEST_DB_NAME]

    @pytest.mark.parametrize(
        "deployment_answer, sqlstate",
        [(_NO_SUCH_DATABASE, "3D000"), (_BAD_PASSWORD, "28P01")],
    )
    def test_refusal_for_another_reason_is_not_isolation(self, deployment_answer, sqlstate):
        """Refused, but not by the grant → hard fail. A missing deployment database or a
        password mismatch between the two probes is not evidence the grant exists."""
        probe = _probe_by_database({TEST_DB_NAME: _ACCEPTED, DEPLOYMENT_DB_NAME: deployment_answer})
        result = check_test_database_isolation(port=_PORT, password="pw", probe=probe)
        assert result.passed is False and result.heuristic is False
        assert sqlstate in result.message and "not a permission error" in result.message

    def test_missing_test_database_names_it(self):
        probe = _probe_by_database({TEST_DB_NAME: _NO_SUCH_DATABASE})
        result = check_test_database_isolation(port=_PORT, password="pw", probe=probe)
        assert result.passed is False and result.heuristic is False
        assert f"test database {TEST_DB_NAME!r} does not exist" in result.message

    @pytest.mark.parametrize("password", [None, ""])
    def test_unset_password_warns_not_fails(self, password):
        """No POSTGRES_TEST_PASSWORD → unverifiable → heuristic warn (the broker pattern),
        naming the variable; nothing is probed."""
        probe = _probe_by_database({})
        result = check_test_database_isolation(port=_PORT, password=password, probe=probe)
        assert result.passed is False and result.heuristic is True
        assert TEST_DB_PASSWORD_ENV in result.message
        assert probe.asked == []

    def test_unreachable_server_warns_not_fails(self):
        """Postgres down is the docker category's red; here it is a warning, not a
        second red for the same cause."""
        probe = _probe_by_database({TEST_DB_NAME: _UNREACHABLE})
        result = check_test_database_isolation(port=_PORT, password="pw", probe=probe)
        assert result.passed is False and result.heuristic is True
        assert f"localhost:{_PORT}" in result.message

    def test_collect_gates_on_postgres_service_and_uses_its_port(self, monkeypatch):
        """Runs only when the profile declares postgres (the broker/GPU gating), on the
        port the profile declares, with the password the CLI's .env load put in the
        environment."""
        monkeypatch.setenv(TEST_DB_PASSWORD_ENV, "from-env")
        with_pg = _profile(
            docker_services=[DockerService(name="postgres", healthcheck="tcp", port=6543)]
        )
        without_pg = _profile(
            docker_services=[DockerService(name="redis", healthcheck="tcp", port=6379)]
        )
        with patch(
            "squadops.bootstrap.setup.checks.check_test_database_isolation",
            return_value=CheckResult("database:test-role-isolation", "database", True, "ok"),
        ) as mock_check:
            assert checks_mod._collect_database_checks(without_pg) == []
            mock_check.assert_not_called()
            results = checks_mod._collect_database_checks(with_pg)
        assert len(results) == 1
        mock_check.assert_called_once_with(port=6543, password="from-env")

    def test_database_category_is_registered_and_runnable(self):
        probe = _probe_by_database(
            {TEST_DB_NAME: _ACCEPTED, DEPLOYMENT_DB_NAME: _PERMISSION_DENIED}
        )
        profile = _profile(
            docker_services=[DockerService(name="postgres", healthcheck="tcp", port=_PORT)]
        )
        with (
            patch("squadops.bootstrap.setup.checks._probe_connection", probe),
            patch.dict("os.environ", {TEST_DB_PASSWORD_ENV: "pw"}),
        ):
            results = run_checks(profile, category="database")
        assert [r.category for r in results] == ["database"] and results[0].passed is True


class TestProvisioningNamesTheSameRole:
    """The shell that provisions the role, the CI job that proves the grant, the compose
    file that names the deployment database, and the doctor that verifies the negative
    must all spell the same names — a rename in one place is the bug this catches."""

    def test_compose_init_script_provisions_what_the_doctor_verifies(self):
        script = (_REPO_ROOT / "infra" / "00-create-databases.sh").read_text()
        assert f"CREATE ROLE {TEST_DB_ROLE} LOGIN PASSWORD" in script
        assert f"CREATE DATABASE {TEST_DB_NAME} OWNER {TEST_DB_ROLE}" in script
        assert "REVOKE CONNECT ON DATABASE" in script and "FROM PUBLIC" in script
        assert TEST_DB_PASSWORD_ENV in script
        # No password literal: the value arrives in the environment or not at all.
        assert "squadops-test" not in script

    def test_deploy_helper_reads_the_same_variable_and_carries_no_password(self):
        helper = (_REPO_ROOT / "scripts" / "dev" / "ops" / "ensure_test_database.sh").read_text()
        assert f'PASSWORD_VAR="{TEST_DB_PASSWORD_ENV}"' in helper
        assert "infra/00-create-databases.sh" in helper
        assert "squadops-test" not in helper

    def test_env_example_seeds_the_variable(self):
        env_example = (_REPO_ROOT / ".env.example").read_text()
        assert f"\n{TEST_DB_PASSWORD_ENV}=" in env_example

    def test_compose_deployment_database_is_the_one_the_doctor_guards(self):
        compose = (_REPO_ROOT / "docker-compose.yml").read_text()
        assert f"POSTGRES_DB: {DEPLOYMENT_DB_NAME}\n" in compose

    def test_ci_runs_the_suite_as_the_test_role_on_the_test_database(self):
        ci = (_REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text()
        assert f"POSTGRES_URL: postgresql://{TEST_DB_ROLE}:" in ci
        # #2560: the job's postgres is started by its services script, not a `services:` block,
        # so the deployment database it creates is read there, through the job's call to it.
        assert "./scripts/dev/ci_integration_services.sh" in ci
        services = (_REPO_ROOT / "scripts" / "dev" / "ci_integration_services.sh").read_text()
        assert f"-e POSTGRES_DB={DEPLOYMENT_DB_NAME} " in services
        assert "scripts/dev/ops/ensure_test_database.sh" in ci

    def test_with_database_keeps_role_host_and_port(self):
        dsn = with_database(
            "postgresql://squadops_test:pw@db.local:6543/squadops_test?sslmode=disable",
            "squadops",
        )
        assert dsn == "postgresql://squadops_test:pw@db.local:6543/squadops?sslmode=disable"


class TestOllamaModelsOverHttp:
    """#2249: the doctor reads Ollama's models from its HTTP API on the host's loopback, which
    answers for the Mac's and the PC's host service and for the Spark's container alike."""

    @pytest.mark.parametrize(
        ("body", "expected"),
        [
            (
                {"models": [{"name": "qwen3.8:27b"}, {"name": "qwen2.5:7b"}]},
                {"qwen3.8:27b", "qwen2.5:7b"},
            ),
            ({"models": []}, set()),
            (None, None),
            ({"error": "boom"}, None),
        ],
        ids=["models", "reachable-empty", "unreachable", "not-a-model-list"],
    )
    def test_the_models_are_read_from_the_tags_api(self, body, expected):
        """Bugs caught: an unreachable Ollama read as one with nothing pulled (it would block a
        launch SIP-0095 §6.3 only warns on), or an error body read as an empty model list."""
        with patch.object(checks_mod, "_ollama_api", return_value=body) as api:
            assert checks_mod._query_ollama_models() == expected
        api.assert_called_once_with("/api/tags")

    def test_an_unreachable_host_reads_as_unknown(self):
        """Bug caught: a refused connection raised out of the doctor instead of reading as
        unknown."""
        import urllib.error

        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("refused")):
            assert checks_mod._ollama_api("/api/tags") is None


# ---------------------------------------------------------------------------
# The GPU's CDI spec (#3251)
# ---------------------------------------------------------------------------


class TestGpuCdi:
    """A box that hands containers its GPU by CDI. Seen 2026-11-23: after a reboot the spec named
    a card number the GPU no longer had, and every container that takes the GPU stayed down."""

    SHIPPED = "[Service]\nExecStartPre=-/bin/sh -c 'regenerate the spec'\n"

    def _world(self, tmp_path, *, nodes, dropin):
        import yaml

        present = tmp_path / "dev"
        present.mkdir()
        for name in ("gpu0", "card0"):
            (present / name).write_text("")
        spec = tmp_path / "nvidia.yaml"
        spec.write_text(
            yaml.safe_dump(
                {
                    "kind": "nvidia.com/gpu",
                    "containerEdits": {"deviceNodes": [{"path": str(present / "gpu0")}]},
                    "devices": [
                        {
                            "name": "all",
                            "containerEdits": {
                                "deviceNodes": [{"path": str(present / n)} for n in nodes]
                            },
                        }
                    ],
                }
            )
        )
        shipped = tmp_path / "shipped.conf"
        shipped.write_text(self.SHIPPED)
        installed = tmp_path / "installed.conf"
        if dropin is not None:
            installed.write_text(dropin)
        return spec, installed, shipped

    def _read(self, tmp_path, **world):
        from squadops.bootstrap.setup.checks import check_gpu_cdi

        return {r.name: r for r in check_gpu_cdi(*self._world(tmp_path, **world))}

    def test_a_spec_whose_nodes_exist_with_the_refresh_installed_passes_both(self, tmp_path):
        read = self._read(tmp_path, nodes=["card0"], dropin=self.SHIPPED)

        assert [(name, r.passed) for name, r in read.items()] == [
            ("gpu:cdi-device-nodes", True),
            ("gpu:cdi-refresh-at-docker-start", True),
        ]
        assert "names exists (2)" in read["gpu:cdi-device-nodes"].message

    def test_a_card_the_boot_renumbered_is_named_with_what_it_costs(self, tmp_path):
        """Bug caught: the doctor passing a box whose GPU containers can't start, which is how
        it read on 2026-11-23 until the deploy record's check named the two services."""
        read = self._read(tmp_path, nodes=["card0", "card1"], dropin=self.SHIPPED)

        nodes = read["gpu:cdi-device-nodes"]
        assert nodes.passed is False
        assert nodes.message.endswith(f"names device nodes that don't exist: {tmp_path}/dev/card1")
        assert "nvidia-ctk cdi generate" in nodes.detail
        assert "bootstrap.sh local-spark" in nodes.fix_command

    def test_a_copy_that_differs_only_in_its_comments_is_the_same_drop_in(self, tmp_path):
        """Bug caught: a box told to reinstall with sudo because a comment was reworded since
        its owner installed the file."""
        earlier = "# an earlier wording\n\n" + self.SHIPPED
        read = self._read(tmp_path, nodes=["card0"], dropin=earlier)

        assert read["gpu:cdi-refresh-at-docker-start"].passed is True

    @pytest.mark.parametrize(
        ("dropin", "says"),
        [
            (None, "is not installed, so a boot that renumbers the GPU's card"),
            ("[Service]\nExecStartPre=-/bin/true\n", "differs from the one this checkout ships"),
        ],
        ids=["not installed", "an older copy"],
    )
    def test_a_box_whose_spec_isnt_refreshed_at_dockers_start_fails_by_name(
        self, tmp_path, dropin, says
    ):
        """Bug caught: a spec that is right today passing, on a box where the next boot can
        leave it wrong with nothing to rewrite it."""
        read = self._read(tmp_path, nodes=["card0"], dropin=dropin)

        refresh = read["gpu:cdi-refresh-at-docker-start"]
        assert (refresh.passed, read["gpu:cdi-device-nodes"].passed) == (False, True)
        assert says in refresh.message

    @pytest.mark.parametrize(
        "content",
        [
            "not: [yaml",
            "kind: nvidia.com/gpu\n",
            "devices:\n  - containerEdits:\n      deviceNodes:\n        - {}\n",
        ],
        ids=["not YAML", "no devices", "a node with no path"],
    )
    def test_a_spec_that_cant_be_read_is_never_read_as_naming_nothing(self, tmp_path, content):
        """Bug caught: a damaged spec read as an empty one, whose every node "exists"."""
        spec, installed, shipped = self._world(tmp_path, nodes=["card0"], dropin=self.SHIPPED)
        spec.write_text(content)
        from squadops.bootstrap.setup.checks import check_gpu_cdi

        nodes = next(r for r in check_gpu_cdi(spec, installed, shipped) if "nodes" in r.name)

        assert nodes.passed is False
        assert nodes.message == f"{spec} can't be read as a CDI spec"

    def test_a_box_with_no_cdi_spec_is_not_checked(self, tmp_path):
        """A box that doesn't hand out its GPU this way: nothing to say."""
        from squadops.bootstrap.setup.checks import check_gpu_cdi

        assert check_gpu_cdi(tmp_path / "none.yaml", tmp_path / "d.conf", tmp_path / "s.conf") == []

    def test_the_shipped_drop_in_regenerates_under_run_and_never_blocks_docker(self):
        """The file the bootstrap installs. Bugs caught, each met while it was first written: a
        temporary spec left in /etc/cdi, which Docker reads as a second spec; and a failure that
        stops the daemon."""
        from squadops.bootstrap.setup.checks import GPU_CDI_DROPIN_SOURCE

        [start] = [
            line
            for line in GPU_CDI_DROPIN_SOURCE.read_text().splitlines()
            if line.startswith("ExecStartPre=")
        ]

        assert start.startswith("ExecStartPre=-")
        assert "--output=/run/nvidia-cdi-new.yaml" in start
        assert "mv -f /run/nvidia-cdi-new.yaml /etc/cdi/nvidia.yaml" in start
        assert "/usr/bin/timeout 60 " in start
        assert "--output=/etc/cdi" not in start


def test_the_bootstrap_installs_the_refresh_where_it_writes_the_spec():
    """Wiring, entered at the function the local-spark profile calls, in dry-run. Bug caught:
    the spec written once and the drop-in left for an operator to find out about, which is how
    the box stood until 2026-11-26."""
    import subprocess

    from squadops.bootstrap.setup.checks import GPU_CDI_DROPIN, REPO

    done = subprocess.run(
        [
            "bash",
            "-c",
            "set -e; source scripts/bootstrap/lib/common.sh; "
            "source scripts/bootstrap/lib/docker_setup.sh; check_command() { return 0; }; "
            "ensure_gpu_cdi_spec",
        ],
        cwd=REPO,
        env={"DRY_RUN": "1", "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )

    said = [
        line.split("[dry-run] ", 1)[1] for line in done.stdout.splitlines() if "[dry-run]" in line
    ]
    assert said == [
        "sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml",
        f"sudo mkdir -p -m 755 {GPU_CDI_DROPIN.parent}",
        "sudo install -m 644 -o root -g root scripts/bootstrap/host/docker-nvidia-cdi.conf "
        f"{GPU_CDI_DROPIN}",
        "sudo systemctl daemon-reload",
    ]
    assert "ensure_gpu_cdi_spec" in (REPO / "scripts/bootstrap/profiles/local-spark.sh").read_text()


class TestDiskFloor:
    """#3581: ``/health/host`` said ``below_floor`` and nothing read it. Entered at ``run_checks``,
    which ``squadops doctor`` calls, with the free space and the directory sizes given."""

    FLOOR = checks_mod.DISK_FLOOR_BYTES
    DECLARED = DiskFloor(path="/", holders=("~/checkpoints", "/srv/logs", "/srv/gone"))

    def _run(self, monkeypatch, free, sizes=None):
        measured: list[Path] = []

        def measure(path: Path):
            measured.append(path)
            return (sizes or {}).get(path.name)

        monkeypatch.setattr(checks_mod.shutil, "disk_usage", lambda p: SimpleNamespace(free=free))
        monkeypatch.setattr(checks_mod, "_directory_bytes", measure)
        results = run_checks(_profile(disk_floor=self.DECLARED), category="disk")
        return results, measured

    def test_under_the_floor_fails_and_names_what_holds_the_space_largest_first(self, monkeypatch):
        """Bugs caught: a box under its floor passing; the holders in the profile's order, so
        the largest isn't the first a person reads; an unreadable directory dropped from the
        list, as if it held nothing; ``~`` measured as a literal directory."""
        results, measured = self._run(
            monkeypatch,
            self.FLOOR - 11 * 10**9,
            {"checkpoints": 265 * 10**9, "logs": 31 * 10**9},
        )

        [floor] = results
        assert (floor.name, floor.category, floor.passed) == ("disk:floor", "disk", False)
        assert floor.message == (
            "139 GB free on /, under the 150 GB floor by 11 GB. What holds the space: "
            "~/checkpoints 265 GB; /srv/logs 31 GB; /srv/gone unmeasured"
        )
        assert floor.fix_command.startswith("./scripts/dev/ops/prune_docker.sh")
        assert measured[0] == Path.home() / "checkpoints"

    @pytest.mark.parametrize("over", [0, 10**9], ids=["exactly-at-the-floor", "above-it"])
    def test_at_or_above_the_floor_passes_and_measures_nothing(self, monkeypatch, over):
        """Bug caught: every doctor run walking hundreds of gigabytes to report a healthy box."""
        results, measured = self._run(monkeypatch, self.FLOOR + over)

        [floor] = results
        assert floor.passed
        assert floor.message.endswith("above the 150 GB floor")
        assert measured == []

    def test_free_space_that_cant_be_read_fails_rather_than_passing(self, monkeypatch):
        def unreadable(path):
            raise FileNotFoundError(path)

        result = check_disk_floor(self.DECLARED, free_bytes=unreadable)

        assert not result.passed
        assert "couldn't be read" in result.message

    def test_a_profile_that_declares_no_floor_is_asked_nothing(self):
        assert run_checks(_profile(), category="disk") == []

    def test_a_directorys_size_is_read_from_du_and_a_failed_read_is_none(self, tmp_path):
        """The real ``du -sk``, the form BSD and GNU share. Bugs caught: kilobytes returned as
        bytes; a missing directory read as empty (0) where it is unmeasured."""
        (tmp_path / "blob").write_bytes(b"x" * 300_000)

        size = checks_mod._directory_bytes(tmp_path)

        assert size is not None and 300_000 <= size < 2_000_000
        assert checks_mod._directory_bytes(tmp_path / "absent") is None
