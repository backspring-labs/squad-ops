"""Bootstrap profile schema validation tests (SIP-0081).

Each test answers: "What bug would this catch?"
"""

from __future__ import annotations

import re

import pytest
import yaml

import squadops.bootstrap.setup.profile as profile_mod
from squadops.bootstrap.setup.profile import (
    BootstrapProfile,
    BootstrapProfileError,
    DockerService,
    OllamaModelAlternative,
    OllamaModelExact,
    PlatformSpec,
    PythonSpec,
    SystemDep,
    list_bootstrap_profiles,
    load_bootstrap_profile,
)

# ---------------------------------------------------------------------------
# Happy path — valid profiles load correctly
# ---------------------------------------------------------------------------


class TestLoadValidProfile:
    """Verify that well-formed profiles are loaded with all fields intact."""

    def test_load_full_profile(self, tmp_profile_dir, write_profile, valid_profile_data):
        """All fields round-trip correctly through YAML → dataclass."""
        write_profile("test-profile", valid_profile_data)
        profile = load_bootstrap_profile("test-profile", profiles_dir=tmp_profile_dir)

        assert isinstance(profile, BootstrapProfile)
        assert profile.schema_version == 1
        assert profile.name == "test-profile"
        assert profile.description == "A test profile"
        assert profile.deployment_profile == "dev"
        assert profile.squad_profile == "full"

        # Platform
        assert profile.platform == PlatformSpec(os="darwin", min_version="14.0")

        # Python
        assert profile.python == PythonSpec(
            version="3.11", manager="pyenv", extras=[], test_deps="tests/requirements.txt"
        )

        # System deps
        assert len(profile.system_deps) == 1
        assert profile.system_deps[0] == SystemDep(
            name="git", install="brew", check="git --version", package="git"
        )

        # Docker services
        assert len(profile.docker_services) == 1
        assert profile.docker_services[0] == DockerService(
            name="postgres", healthcheck="tcp", port=5432, timeout_seconds=30
        )

        # Ollama models
        assert len(profile.ollama_models) == 1
        assert profile.ollama_models[0] == OllamaModelExact(name="qwen2.5:7b", required=True)

    def test_load_minimal_profile(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """Defaults for optional fields (empty lists, None) are applied correctly."""
        write_profile("minimal", minimal_profile_data)
        profile = load_bootstrap_profile("minimal", profiles_dir=tmp_profile_dir)

        assert profile.name == "minimal"
        assert profile.description == ""
        assert profile.system_deps == []
        assert profile.docker_services == []
        assert profile.ollama_models == []
        assert profile.deployment_profile is None
        assert profile.squad_profile is None
        assert profile.python.extras == []
        assert profile.python.test_deps is None

    def test_system_dep_defaults(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """SystemDep optional fields default correctly."""
        minimal_profile_data["system_deps"] = [
            {"name": "git", "check": "git --version", "install": "apt", "package": "git"}
        ]
        write_profile("dep-defaults", minimal_profile_data)
        profile = load_bootstrap_profile("dep-defaults", profiles_dir=tmp_profile_dir)

        dep = profile.system_deps[0]
        assert dep.cask is False
        assert dep.required is True
        assert dep.confirm is False

    def test_docker_service_timeout_default(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """DockerService timeout_seconds defaults to 30."""
        minimal_profile_data["docker_services"] = [
            {"name": "redis", "healthcheck": "tcp", "port": 6379}
        ]
        write_profile("svc-defaults", minimal_profile_data)
        profile = load_bootstrap_profile("svc-defaults", profiles_dir=tmp_profile_dir)

        assert profile.docker_services[0].timeout_seconds == 30


# ---------------------------------------------------------------------------
# Schema version validation
# ---------------------------------------------------------------------------


class TestSchemaVersion:
    """Catch schema version mismatches before any other validation runs."""

    def test_reject_missing_schema_version(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """Missing schema_version must fail with a clear message."""
        del minimal_profile_data["schema_version"]
        write_profile("no-version", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="schema_version.*required"):
            load_bootstrap_profile("no-version", profiles_dir=tmp_profile_dir)

    def test_reject_wrong_schema_version(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """Unsupported schema_version rejected with version-specific message."""
        minimal_profile_data["schema_version"] = 2
        write_profile("v2", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="unsupported schema_version 2"):
            load_bootstrap_profile("v2", profiles_dir=tmp_profile_dir)


# ---------------------------------------------------------------------------
# Unknown fields — prevent YAML drift
# ---------------------------------------------------------------------------


class TestUnknownFields:
    """Catch accidental extra keys that silently accumulate in profiles."""

    def test_reject_unknown_top_level_fields(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """Extra top-level keys are rejected to prevent mystery drift."""
        minimal_profile_data["magic_setting"] = True
        write_profile("extra-key", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="unknown top-level.*magic_setting"):
            load_bootstrap_profile("extra-key", profiles_dir=tmp_profile_dir)


# ---------------------------------------------------------------------------
# Required fields
# ---------------------------------------------------------------------------


class TestRequiredFields:
    """Catch profiles missing mandatory fields before they cause runtime errors."""

    @pytest.mark.parametrize(
        "missing_field",
        ["name", "platform", "python"],
    )
    def test_reject_missing_required_field(
        self, tmp_profile_dir, write_profile, minimal_profile_data, missing_field
    ):
        """Each required top-level field must cause a clear error when missing."""
        del minimal_profile_data[missing_field]
        write_profile("missing", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match=f"'{missing_field}'.*required"):
            load_bootstrap_profile("missing", profiles_dir=tmp_profile_dir)

    def test_reject_missing_platform_os(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """platform.os is required."""
        minimal_profile_data["platform"] = {"min_version": "14.0"}
        write_profile("no-os", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="platform.os.*required"):
            load_bootstrap_profile("no-os", profiles_dir=tmp_profile_dir)

    def test_reject_invalid_platform_os(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """Invalid platform.os value is rejected."""
        minimal_profile_data["platform"]["os"] = "windows"
        write_profile("bad-os", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="invalid platform.os 'windows'"):
            load_bootstrap_profile("bad-os", profiles_dir=tmp_profile_dir)


# ---------------------------------------------------------------------------
# System deps validation
# ---------------------------------------------------------------------------


class TestSystemDepsValidation:
    """Catch install method, package, and check field misconfigurations."""

    def test_reject_invalid_install_method(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """Typos in install method are caught (e.g., 'yum')."""
        minimal_profile_data["system_deps"] = [
            {"name": "foo", "check": "foo --version", "install": "yum"}
        ]
        write_profile("bad-install", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="invalid install method 'yum'"):
            load_bootstrap_profile("bad-install", profiles_dir=tmp_profile_dir)

    def test_reject_cask_without_brew(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """cask: true only makes sense with install: brew."""
        minimal_profile_data["system_deps"] = [
            {"name": "foo", "check": "foo", "install": "apt", "package": "foo", "cask": True}
        ]
        write_profile("cask-apt", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="cask.*only valid with.*brew"):
            load_bootstrap_profile("cask-apt", profiles_dir=tmp_profile_dir)

    def test_reject_missing_package_for_brew(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """install: brew requires a package name."""
        minimal_profile_data["system_deps"] = [{"name": "foo", "check": "foo", "install": "brew"}]
        write_profile("brew-no-pkg", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="package.*required.*brew"):
            load_bootstrap_profile("brew-no-pkg", profiles_dir=tmp_profile_dir)

    def test_reject_missing_package_for_apt(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """install: apt requires a package name."""
        minimal_profile_data["system_deps"] = [{"name": "foo", "check": "foo", "install": "apt"}]
        write_profile("apt-no-pkg", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="package.*required.*apt"):
            load_bootstrap_profile("apt-no-pkg", profiles_dir=tmp_profile_dir)

    def test_reject_missing_check_for_non_none(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """install != none requires a check command to verify presence."""
        minimal_profile_data["system_deps"] = [{"name": "foo", "install": "brew", "package": "foo"}]
        write_profile("no-check", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="check.*required.*not 'none'"):
            load_bootstrap_profile("no-check", profiles_dir=tmp_profile_dir)

    def test_allow_missing_check_for_none(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """install: none does not require a check command."""
        minimal_profile_data["system_deps"] = [{"name": "nvidia-smi", "install": "none"}]
        write_profile("none-no-check", minimal_profile_data)

        profile = load_bootstrap_profile("none-no-check", profiles_dir=tmp_profile_dir)
        assert profile.system_deps[0].check is None

    @pytest.mark.parametrize("method", ["brew", "apt", "bundled", "script", "manual", "none"])
    def test_all_valid_install_methods_accepted(
        self, tmp_profile_dir, write_profile, minimal_profile_data, method
    ):
        """Every documented install method loads without error."""
        dep = {"name": "foo", "install": method}
        if method in ("brew", "apt"):
            dep["package"] = "foo-pkg"
        if method != "none":
            dep["check"] = "foo --version"
        minimal_profile_data["system_deps"] = [dep]
        write_profile(f"method-{method}", minimal_profile_data)

        profile = load_bootstrap_profile(f"method-{method}", profiles_dir=tmp_profile_dir)
        assert profile.system_deps[0].install == method


# ---------------------------------------------------------------------------
# Docker service validation
# ---------------------------------------------------------------------------


class TestDockerServiceValidation:
    """Catch healthcheck type and required field misconfigurations."""

    def test_reject_invalid_healthcheck(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """Invalid healthcheck type is caught (e.g., 'ping')."""
        minimal_profile_data["docker_services"] = [{"name": "db", "healthcheck": "ping"}]
        write_profile("bad-hc", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="invalid healthcheck 'ping'"):
            load_bootstrap_profile("bad-hc", profiles_dir=tmp_profile_dir)

    def test_reject_http_without_endpoint(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """healthcheck: http requires an endpoint URL."""
        minimal_profile_data["docker_services"] = [{"name": "api", "healthcheck": "http"}]
        write_profile("http-no-ep", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="endpoint.*required.*http"):
            load_bootstrap_profile("http-no-ep", profiles_dir=tmp_profile_dir)

    def test_reject_tcp_without_port(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """healthcheck: tcp requires a port number."""
        minimal_profile_data["docker_services"] = [{"name": "db", "healthcheck": "tcp"}]
        write_profile("tcp-no-port", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="port.*required.*tcp"):
            load_bootstrap_profile("tcp-no-port", profiles_dir=tmp_profile_dir)


# ---------------------------------------------------------------------------
# Ollama model validation
# ---------------------------------------------------------------------------


class TestOllamaModelValidation:
    """Catch model requirement schema errors."""

    def test_exact_model_requirement(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """Exact model parsed as OllamaModelExact with correct fields."""
        minimal_profile_data["ollama_models"] = [{"name": "qwen2.5:7b", "required": True}]
        write_profile("exact-model", minimal_profile_data)
        profile = load_bootstrap_profile("exact-model", profiles_dir=tmp_profile_dir)

        model = profile.ollama_models[0]
        assert isinstance(model, OllamaModelExact)
        assert model.name == "qwen2.5:7b"
        assert model.required is True

    def test_required_one_of_model(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """Alternative model set parsed as OllamaModelAlternative."""
        minimal_profile_data["ollama_models"] = [
            {"required_one_of": ["qwen2.5:72b", "qwen2.5:32b"], "tier": "large"}
        ]
        write_profile("alt-model", minimal_profile_data)
        profile = load_bootstrap_profile("alt-model", profiles_dir=tmp_profile_dir)

        model = profile.ollama_models[0]
        assert isinstance(model, OllamaModelAlternative)
        assert model.required_one_of == ["qwen2.5:72b", "qwen2.5:32b"]
        assert model.tier == "large"

    def test_reject_model_without_name_or_alternatives(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """Model entry with neither name nor required_one_of is rejected."""
        minimal_profile_data["ollama_models"] = [{"required": True}]
        write_profile("no-model-id", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="name.*required"):
            load_bootstrap_profile("no-model-id", profiles_dir=tmp_profile_dir)

    def test_reject_empty_required_one_of(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """required_one_of must be a non-empty list."""
        minimal_profile_data["ollama_models"] = [{"required_one_of": []}]
        write_profile("empty-alt", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="required_one_of.*non-empty"):
            load_bootstrap_profile("empty-alt", profiles_dir=tmp_profile_dir)


# ---------------------------------------------------------------------------
# Profile listing
# ---------------------------------------------------------------------------


class TestListProfiles:
    """Catch missing or incorrectly discovered profile files."""

    def test_list_profiles(self, tmp_profile_dir, write_profile, minimal_profile_data):
        """Returns sorted names of YAML files in the profiles directory."""
        write_profile("beta", minimal_profile_data)
        write_profile("alpha", minimal_profile_data)

        profiles = list_bootstrap_profiles(profiles_dir=tmp_profile_dir)
        assert profiles == ["alpha", "beta"]

    def test_list_profiles_empty_dir(self, tmp_path):
        """Returns empty list for a directory with no YAML files."""
        empty = tmp_path / "empty"
        empty.mkdir()
        assert list_bootstrap_profiles(profiles_dir=empty) == []

    def test_list_profiles_nonexistent_dir(self, tmp_path):
        """Returns empty list when directory does not exist."""
        assert list_bootstrap_profiles(profiles_dir=tmp_path / "nope") == []


# ---------------------------------------------------------------------------
# Profile not found
# ---------------------------------------------------------------------------


class TestProfileNotFound:
    """Catch clear error when profile YAML file is missing."""

    def test_nonexistent_profile(self, tmp_profile_dir):
        """Missing profile gives a clear error with available alternatives."""
        with pytest.raises(BootstrapProfileError, match="not found"):
            load_bootstrap_profile("nonexistent", profiles_dir=tmp_profile_dir)


# ---------------------------------------------------------------------------
# Real profile loading — validates the shipped YAML files
# ---------------------------------------------------------------------------


class TestRealProfiles:
    """Catch regressions in the three shipped bootstrap profile YAML files."""

    def test_load_dev_mac_profile(self):
        """dev-mac.yaml loads without error and has expected structure."""
        profile = load_bootstrap_profile("dev-mac")
        assert profile.name == "dev-mac"
        assert profile.platform.os == "darwin"
        assert profile.python.manager == "pyenv"
        assert len(profile.system_deps) >= 4
        assert len(profile.docker_services) >= 6
        assert len(profile.ollama_models) >= 3
        assert profile.deployment_profile == "dev"

    def test_load_dev_pc_profile(self):
        """dev-pc.yaml loads without error and has expected structure."""
        profile = load_bootstrap_profile("dev-pc")
        assert profile.name == "dev-pc"
        assert profile.platform.os == "linux"
        assert profile.platform.distro == "ubuntu"
        assert profile.python.manager == "pyenv"
        assert profile.deployment_profile == "dev"

    def test_load_local_spark_profile(self):
        """local-spark.yaml loads without error and has expected structure."""
        profile = load_bootstrap_profile("local-spark")
        assert profile.name == "local-spark"
        assert profile.platform.os == "linux"
        assert profile.platform.distro_min_version == "24.04"
        assert profile.python.manager == "system"
        assert profile.deployment_profile == "local"

        # Spark has GPU deps
        gpu_deps = [d for d in profile.system_deps if "nvidia" in d.name]
        assert len(gpu_deps) == 2
        assert all(d.install == "none" for d in gpu_deps)

        # Spark runs the `full` squad, so it must pull `full`'s 27b model — plus
        # `lite` (7b) and `smoke` (3b) so any validation profile is runnable (#285).
        model_names = {m.name for m in profile.ollama_models}
        assert "qwen3.6:27b" in model_names  # `full` — the #285 gap this guards
        assert "qwen2.5:7b" in model_names  # `lite`
        assert "qwen2.5:3b-instruct" in model_names  # `smoke`


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Catch malformed YAML and type errors."""

    def test_reject_non_mapping_yaml(self, tmp_profile_dir):
        """YAML that parses to a list/string instead of dict is rejected."""
        path = tmp_profile_dir / "bad.yaml"
        path.write_text("- item1\n- item2\n", encoding="utf-8")

        with pytest.raises(BootstrapProfileError, match="must be a YAML mapping"):
            load_bootstrap_profile("bad", profiles_dir=tmp_profile_dir)

    def test_reject_invalid_yaml_syntax(self, tmp_profile_dir):
        """Malformed YAML is caught with a parse error."""
        path = tmp_profile_dir / "broken.yaml"
        path.write_text("name: [unclosed", encoding="utf-8")

        with pytest.raises(BootstrapProfileError, match="Failed to parse"):
            load_bootstrap_profile("broken", profiles_dir=tmp_profile_dir)

    def test_reject_invalid_python_manager(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        """Invalid python.manager value is rejected."""
        minimal_profile_data["python"]["manager"] = "conda"
        write_profile("bad-mgr", minimal_profile_data)

        with pytest.raises(BootstrapProfileError, match="invalid python.manager 'conda'"):
            load_bootstrap_profile("bad-mgr", profiles_dir=tmp_profile_dir)

    def test_frozen_dataclass(self):
        """BootstrapProfile is immutable."""
        profile = load_bootstrap_profile("dev-mac")
        with pytest.raises(AttributeError):
            profile.name = "changed"


class TestDiskFloorDeclaration:
    """#3581: the profile says its box runs under the disk floor and what to measure under it."""

    def test_the_sparks_own_profile_declares_the_floor_and_its_holders(self):
        """The committed profile through the real loader. Bug caught: the block misspelt or
        dropped, so the doctor asks the Spark nothing and reports no disk check at all."""
        floor = load_bootstrap_profile("local-spark").disk_floor

        assert floor is not None and floor.path == "/"
        assert "~/tensorfold/hf" in floor.holders

    def test_absent_means_the_profile_runs_under_no_floor(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        write_profile("no-floor", minimal_profile_data)

        assert load_bootstrap_profile("no-floor", profiles_dir=tmp_profile_dir).disk_floor is None

    @pytest.mark.parametrize(
        ("block", "refusal"),
        [
            ("not a mapping", "must be a mapping"),
            ({"holders": ["~/a"]}, "'path' is required"),
            ({"path": "/"}, "'holders' is required"),
            ({"path": "/", "holders": []}, "'holders' is required"),
            ({"path": "/", "holders": ["~/a", 7]}, "a holder must be a path"),
            ({"path": "/", "holders": ["~/a"], "floor_gb": 10}, "unknown keys ['floor_gb']"),
        ],
        ids=["a-string", "no-path", "no-holders", "empty-holders", "a-number", "its-own-floor"],
    )
    def test_a_partial_or_mistaken_declaration_fails_at_load(
        self, tmp_profile_dir, write_profile, minimal_profile_data, block, refusal
    ):
        """The last case is the one that matters: a profile may not carry its own floor, since
        the number ``/health/host`` reports against is the only one."""
        write_profile("bad-floor", {**minimal_profile_data, "disk_floor": block})

        with pytest.raises(BootstrapProfileError, match=re.escape(refusal)):
            load_bootstrap_profile("bad-floor", profiles_dir=tmp_profile_dir)


class TestDockerLiveRestoreDeclaration:
    """#3887: the profile says whether the bootstrap turns live-restore on and the doctor asks."""

    @pytest.mark.parametrize("value", ["false", "yes", 1, None])
    def test_anything_but_true_or_false_is_refused(
        self, tmp_profile_dir, write_profile, minimal_profile_data, value
    ):
        """Bug caught: ``"false"`` in quotes, a string, read as a yes."""
        write_profile("quoted", {**minimal_profile_data, "docker_live_restore": value})

        with pytest.raises(BootstrapProfileError, match="docker_live_restore"):
            load_bootstrap_profile("quoted", profiles_dir=tmp_profile_dir)

    def test_a_profile_that_leaves_it_out_makes_no_claim(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        write_profile("silent", minimal_profile_data)

        profile = load_bootstrap_profile("silent", profiles_dir=tmp_profile_dir)

        assert profile.docker_live_restore is False


class TestMemoryContainmentDeclaration:
    """#1178: the profile is the one home for the thresholds the bootstrap writes and the
    doctor verifies, so a partial or out-of-range declaration must fail at load."""

    def _data(self, minimal_profile_data, containment):
        data = dict(minimal_profile_data)
        if containment is not None:
            data["memory_containment"] = containment
        return data

    def test_absent_means_the_profile_makes_no_claim(
        self, tmp_profile_dir, write_profile, minimal_profile_data
    ):
        write_profile("no-containment", minimal_profile_data)
        profile = load_bootstrap_profile("no-containment", profiles_dir=tmp_profile_dir)

        assert profile.memory_containment is None

    def test_a_full_declaration_loads(self, tmp_profile_dir, write_profile, minimal_profile_data):
        write_profile(
            "with-containment",
            self._data(
                minimal_profile_data,
                {
                    "daemon": "earlyoom",
                    "package": "earlyoom",
                    "free_memory_percent": 10,
                    "free_swap_percent": 100,
                    "swappiness": 10,
                },
            ),
        )
        containment = load_bootstrap_profile(
            "with-containment", profiles_dir=tmp_profile_dir
        ).memory_containment

        assert containment.daemon == "earlyoom"
        assert (containment.free_memory_percent, containment.free_swap_percent) == (10, 100)
        assert containment.swappiness == 10

    @pytest.mark.parametrize(
        "missing", ["daemon", "package", "free_memory_percent", "free_swap_percent"]
    )
    def test_a_partial_declaration_is_refused(
        self, tmp_profile_dir, write_profile, minimal_profile_data, missing
    ):
        """Bug caught: a threshold defaulting silently. The thresholds are the whole point —
        an earlyoom at its stock swap threshold would not have fired during the 2026-08-29
        livelock at all."""
        containment = {
            "daemon": "earlyoom",
            "package": "earlyoom",
            "free_memory_percent": 10,
            "free_swap_percent": 100,
        }
        del containment[missing]
        write_profile("partial", self._data(minimal_profile_data, containment))

        with pytest.raises(BootstrapProfileError, match=missing):
            load_bootstrap_profile("partial", profiles_dir=tmp_profile_dir)

    @pytest.mark.parametrize(
        "value", [-1, 101, "100", True], ids=["negative", "over-100", "string", "bool"]
    )
    def test_a_threshold_that_is_not_a_percentage_is_refused(
        self, tmp_profile_dir, write_profile, minimal_profile_data, value
    ):
        """Bug caught: `free_swap_percent: "100"` loading fine and the doctor comparing a
        string to an int forever after."""
        write_profile(
            "bad-threshold",
            self._data(
                minimal_profile_data,
                {
                    "daemon": "earlyoom",
                    "package": "earlyoom",
                    "free_memory_percent": 10,
                    "free_swap_percent": value,
                },
            ),
        )

        with pytest.raises(BootstrapProfileError, match="free_swap_percent"):
            load_bootstrap_profile("bad-threshold", profiles_dir=tmp_profile_dir)


_FROZEN = "infra/tensorfold/recipes/qwen27b-nvfp4.yaml"
_PROVISIONAL = "infra/tensorfold/recipes/qwen27b-mlx4.yaml"


@pytest.mark.parametrize(
    ("block", "read"),
    [
        (None, None),
        ({"engine": "ollama"}, ("ollama", None, None)),
        (
            {"engine": "tensorfold", "recipe": _FROZEN},
            ("tensorfold", _FROZEN, "qwen3.8-27b-tf-nvfp4"),
        ),
    ],
    ids=["absent: Ollama as before", "ollama", "tensorfold on a frozen recipe"],
)
def test_the_inference_engine_is_read_from_the_profile(
    tmp_profile_dir, write_profile, minimal_profile_data, block, read
):
    """The served id is the recipe's own, which doctor's squad check reads (#2229)."""
    if block is not None:
        minimal_profile_data["inference_engine"] = block
    write_profile("engine", minimal_profile_data)

    declared = load_bootstrap_profile("engine", profiles_dir=tmp_profile_dir).inference_engine

    assert (declared and (declared.engine, declared.recipe, declared.served_id)) == read


def test_a_frozen_recipe_that_names_no_served_id_is_refused(
    tmp_path, minimal_profile_data, monkeypatch
):
    """Bug caught: a TensorFold profile accepted with no served id, so doctor checks the squad
    against nothing and every model reads as missing, or as available."""
    profiles = tmp_path / "config" / "profiles" / "bootstrap"
    recipes = tmp_path / "infra" / "tensorfold" / "recipes"
    profiles.mkdir(parents=True)
    recipes.mkdir(parents=True)
    (recipes / "bare.yaml").write_text("status: frozen 2026-10-13\nname: bare\n")
    monkeypatch.setattr(profile_mod, "_BOOTSTRAP_PROFILES_DIR", profiles)
    minimal_profile_data["inference_engine"] = {
        "engine": "tensorfold",
        "recipe": "infra/tensorfold/recipes/bare.yaml",
    }
    (profiles / "engine.yaml").write_text(yaml.safe_dump(minimal_profile_data))

    with pytest.raises(BootstrapProfileError, match="names no served_id"):
        load_bootstrap_profile("engine", profiles_dir=profiles)


@pytest.mark.parametrize(
    ("block", "said"),
    [
        ({"engine": "vllm"}, "must be one of"),
        ({"engine": "tensorfold"}, "needs its 'recipe'"),
        (
            {"engine": "tensorfold", "recipe": "infra/tensorfold/recipes/none.yaml"},
            "does not exist",
        ),
        ({"engine": "tensorfold", "recipe": _PROVISIONAL}, "is not frozen"),
        ({"engine": "ollama", "recipe": _FROZEN}, "takes no 'recipe'"),
    ],
    ids=[
        "an unknown engine",
        "no recipe",
        "a missing recipe",
        "an unfrozen recipe",
        "ollama with a recipe",
    ],
)
def test_an_engine_bootstrap_could_not_install_as_measured_is_refused(
    tmp_profile_dir, write_profile, minimal_profile_data, block, said
):
    """SIP-0111: bootstrap installs exactly what the recipe pins. Bugs caught: a fresh box set up on
    a recipe no gate measured (a provisional one), or a typo that silently ran Ollama."""
    minimal_profile_data["inference_engine"] = block
    write_profile("engine", minimal_profile_data)

    with pytest.raises(BootstrapProfileError, match=said):
        load_bootstrap_profile("engine", profiles_dir=tmp_profile_dir)
