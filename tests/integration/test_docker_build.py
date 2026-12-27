"""
Integration tests for Docker build process.

These tests verify that:
1. Docker builds succeed with the unified agent Dockerfile
2. Built containers have correct file structure
3. Agents can start in containers
4. Build args are propagated correctly
"""

import subprocess
from pathlib import Path

import pytest


def _why(result: subprocess.CompletedProcess) -> str:
    """A failed build's stderr, by its tail (#2790): BuildKit writes its progress first and its
    error last, so the head shows a build starting and never why it failed."""
    err = result.stderr or ""
    return f"({len(err)} characters of stderr, the last 3,000 shown)\n{err[-3000:]}"


@pytest.fixture(scope="module")
def project_root():
    """Get the project root directory."""
    return Path(__file__).parent.parent.parent


@pytest.fixture(scope="module")
def build(project_root):
    """Build an agent's image under a name. Each image that was built is removed at the end (#3881)."""
    built = []

    def _build(name, role, *more):
        result = subprocess.run(
            ["docker", "build", "-t", name, "--build-arg", f"AGENT_ROLE={role}", *more]
            + ["-f", "agents/Dockerfile", "."],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if result.returncode == 0:
            built.append(name)
        return result

    yield _build
    if built:
        removed = subprocess.run(
            ["docker", "rmi", *dict.fromkeys(built)], capture_output=True, text=True, timeout=120
        )
        assert removed.returncode == 0, removed.stderr


@pytest.fixture(scope="module")
def build_qa_image(build):
    """Build QA agent Docker image for tests."""
    result = build("squadops/eve:test", "qa")
    if result.returncode != 0:
        pytest.skip(f"Docker build failed: {_why(result)}")
    return "squadops/eve:test"


@pytest.mark.integration
def test_qa_docker_build_succeeds(build):
    """Test that QA agent Docker build succeeds."""
    result = build("squadops/eve:test", "qa")

    assert result.returncode == 0, f"Docker build failed: {_why(result)}"


@pytest.mark.integration
def test_dev_docker_build_succeeds(build):
    """Test that Dev agent Docker build succeeds."""
    result = build("squadops/neo:test", "dev")

    assert result.returncode == 0, f"Docker build failed: {_why(result)}"


@pytest.mark.integration
def test_built_container_has_correct_structure(build_qa_image):
    """Test that built container has correct file structure."""
    result = subprocess.run(
        ["docker", "run", "--rm", build_qa_image, "ls", "-la", "/app"],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, f"Container check failed: {result.stderr}"
    output = result.stdout

    # Check for expected directories
    assert "src" in output, "Expected src/ directory in container"
    assert "adapters" in output, "Expected adapters/ directory in container"


@pytest.mark.integration
def test_built_container_has_squadops_package(build_qa_image):
    """Test that squadops package is installed in container."""
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            build_qa_image,
            "python",
            "-c",
            "import squadops; print(squadops.__version__)",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, f"Package import failed: {result.stderr}"
    # A hardcoded "0.8"/"0.9" prefix asserted a version the project left behind — it was
    # failing against 1.6.6 (#1099). The real invariant is that the image ships the same
    # version as the source tree it was built from; that catches a stale image, which a
    # prefix match never did.
    from squadops import __version__ as source_version

    assert result.stdout.strip() == source_version, (
        f"image ships {result.stdout.strip()!r}, source tree is {source_version!r} — stale image?"
    )


@pytest.mark.integration
def test_built_container_has_instances_yaml(build_qa_image):
    """Test that instances.yaml is present in container."""
    result = subprocess.run(
        ["docker", "run", "--rm", build_qa_image, "cat", "/app/agents/instances/instances.yaml"],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, f"instances.yaml not found: {result.stderr}"
    assert "instances:" in result.stdout, "Invalid instances.yaml content"


@pytest.mark.integration
def test_agent_can_start_in_container(build_qa_image):
    """Test that agent entry point can be loaded (doesn't require full startup)."""
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-e",
            "SQUADOPS__AGENT__ID=eve",
            build_qa_image,
            "python",
            "-c",
            "from squadops.agents.entrypoint import AgentRunner; print('Entry point loadable')",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, f"Agent entry point failed to load: {result.stderr}"
    assert "Entry point loadable" in result.stdout


@pytest.mark.integration
def test_build_hash_propagation(build):
    """Test that build hash is propagated to container labels."""
    test_hash = "test-hash-12345"

    result = build("squadops/hash-test:latest", "qa", "--build-arg", f"BUILD_HASH={test_hash}")

    assert result.returncode == 0, f"Docker build failed: {_why(result)}"

    # Check label was applied
    inspect_result = subprocess.run(
        [
            "docker",
            "inspect",
            "--format",
            '{{index .Config.Labels "squadops.build_hash"}}',
            "squadops/hash-test:latest",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert test_hash in inspect_result.stdout, f"Build hash not in labels: {inspect_result.stdout}"
