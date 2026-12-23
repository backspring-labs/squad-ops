#!/usr/bin/env bash
# Bootstrap entry point for SquadOps (SIP-0081).
#
# Usage: ./scripts/bootstrap/bootstrap.sh <profile> [options]
#
# Profiles: dev-mac, dev-pc, local-spark
# Options:
#   --host <name>   Hostname for browser access (default: localhost)
#   --skip-docker   Skip Docker service startup
#   --skip-models   Skip Ollama model pulls
#   --dry-run       Print commands without executing
#   --yes / -y      Skip confirmation prompts
#   --with-worker   dev-mac only: install the remote-execution worker as a service, from
#                   ~/.config/squadops/worker.env (SIP-0117 R5.7, #3046)
#
# Example (DGX Spark accessed via Tailscale):
#   ./scripts/bootstrap/bootstrap.sh local-spark --host spark
#
# NOTE: This script dispatches by profile NAME (R1 — no YAML parsing in shell).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

# Save full script path and args so ensure_docker_group can re-exec via sg.
export SQUADOPS_BOOTSTRAP_SCRIPT
SQUADOPS_BOOTSTRAP_SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
export SQUADOPS_BOOTSTRAP_ARGS="$*"

# ---------------------------------------------------------------------------
# Parse arguments
# ---------------------------------------------------------------------------
PROFILE=""
export DRY_RUN=0
export SKIP_DOCKER=0
export SKIP_MODELS=0
export SQUADOPS_HOST="localhost"
export SQUADOPS_BOOTSTRAP_YES="${SQUADOPS_BOOTSTRAP_YES:-0}"
WITH_WORKER=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --skip-docker) SKIP_DOCKER=1; shift ;;
        --skip-models) SKIP_MODELS=1; shift ;;
        --dry-run)     DRY_RUN=1; shift ;;
        --yes|-y)      SQUADOPS_BOOTSTRAP_YES=1; shift ;;
        --with-worker) WITH_WORKER=1; shift ;;
        --host)        SQUADOPS_HOST="$2"; shift 2 ;;
        --host=*)      SQUADOPS_HOST="${1#*=}"; shift ;;
        -*)            echo "Unknown option: $1" >&2; exit 1 ;;
        *)
            if [[ -z "$PROFILE" ]]; then
                PROFILE="$1"
            else
                echo "Unexpected argument: $1" >&2; exit 1
            fi
            shift ;;
    esac
done

if [[ -z "$PROFILE" ]]; then
    echo "Usage: $0 <profile> [--skip-docker] [--skip-models] [--dry-run] [--yes] [--host <hostname>]"
    echo "Profiles: dev-mac, dev-pc, local-spark"
    exit 1
fi

# The worker service is a LaunchAgent: the MacBook's, and no other profile's (#3046).
if [[ "$WITH_WORKER" == "1" && "$PROFILE" != "dev-mac" ]]; then
    echo "--with-worker is dev-mac's: the worker service is a per-user LaunchAgent" >&2
    exit 1
fi

# ---------------------------------------------------------------------------
# Source library scripts
# ---------------------------------------------------------------------------
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=lib/python_setup.sh
source "${SCRIPT_DIR}/lib/python_setup.sh"
# shellcheck source=lib/brew_install.sh
source "${SCRIPT_DIR}/lib/brew_install.sh"
# shellcheck source=lib/apt_install.sh
source "${SCRIPT_DIR}/lib/apt_install.sh"
# shellcheck source=lib/memory_containment.sh
source "${SCRIPT_DIR}/lib/memory_containment.sh"
# shellcheck source=lib/docker_setup.sh
source "${SCRIPT_DIR}/lib/docker_setup.sh"
# shellcheck source=lib/ollama_setup.sh
source "${SCRIPT_DIR}/lib/ollama_setup.sh"
# shellcheck source=lib/tensorfold_setup.sh
source "${SCRIPT_DIR}/lib/tensorfold_setup.sh"
# shellcheck source=lib/langfuse_setup.sh
source "${SCRIPT_DIR}/lib/langfuse_setup.sh"

# ---------------------------------------------------------------------------
# Validate and source profile script
# ---------------------------------------------------------------------------
PROFILE_SCRIPT="${SCRIPT_DIR}/profiles/${PROFILE}.sh"

if [[ ! -f "$PROFILE_SCRIPT" ]]; then
    error "Unknown profile: ${PROFILE}"
    error "Expected profile script at: ${PROFILE_SCRIPT}"
    echo "Available profiles:"
    for f in "${SCRIPT_DIR}"/profiles/*.sh; do
        [[ -f "$f" ]] && echo "  $(basename "$f" .sh)"
    done
    exit 1
fi

# shellcheck source=/dev/null
source "$PROFILE_SCRIPT"

# ---------------------------------------------------------------------------
# Run bootstrap
# ---------------------------------------------------------------------------
cd "$PROJECT_ROOT"

info "Bootstrapping SquadOps with profile: ${PROFILE}"
[[ "$DRY_RUN" == "1" ]] && info "(dry-run mode — no changes will be made)"
echo ""

# Profile script must define run_bootstrap()
if ! type run_bootstrap &>/dev/null; then
    error "Profile script ${PROFILE_SCRIPT} does not define run_bootstrap()"
    exit 1
fi

DOCKER_OK=1
run_bootstrap || {
    # run_bootstrap may set DOCKER_OK=0 on docker failure, and the doctor below names what is
    # missing. The left side of `||` runs without errexit, so a step that must stop the bootstrap
    # (R7: system deps, Python) says so itself: `required_step` in lib/common.sh (#3707).
    true
}

# ---------------------------------------------------------------------------
# Integration-test database isolation (#1180)
# ---------------------------------------------------------------------------
# The squadops_test role and database, and the grant that keeps the test role out of the
# deployment database. The compose init script provisions them only on a fresh volume;
# this runs the same script against the running container, so a box bootstrapped before
# the role existed gets it too. Single-sourced with rebuild_and_deploy.sh (the #371
# shape). Non-fatal but loud — the doctor below reports the negative.
if [[ "$SKIP_DOCKER" != "1" && "$DOCKER_OK" == "1" ]]; then
    info "Provisioning the integration-test database role..."
    run_or_dry bash "${PROJECT_ROOT}/scripts/dev/ops/ensure_test_database.sh" \
        || warn "Test-database provisioning failed — 'squadops doctor ${PROFILE} --check database' will say what is missing (#1180)"
fi

# ---------------------------------------------------------------------------
# The remote-execution worker as a service (dev-mac, --with-worker; #3046)
# ---------------------------------------------------------------------------
# Optional, and only when asked. install refuses a settings file it can't run whole, so a
# failure here names what is wrong and leaves no agent half-installed.
if [[ "$WITH_WORKER" == "1" ]]; then
    info "Installing the remote-execution worker as a service..."
    run_or_dry .venv/bin/python scripts/dev/worker_service.py install \
        --env-file "${HOME}/.config/squadops/worker.env" \
        || warn "The worker service was not installed — see above; 'squadops doctor dev-mac --check worker' says what is missing"
fi

# ---------------------------------------------------------------------------
# Extensibility hook — source user-local customizations if present
# ---------------------------------------------------------------------------
if [[ -f "${HOME}/.squadops/bootstrap.local" ]]; then
    info "Sourcing ~/.squadops/bootstrap.local..."
    # shellcheck source=/dev/null
    source "${HOME}/.squadops/bootstrap.local"
fi

# ---------------------------------------------------------------------------
# Auto-run doctor if Python is available (R7)
# ---------------------------------------------------------------------------
echo ""
if [[ -f ".venv/bin/python" ]] && .venv/bin/python -c "import squadops" 2>/dev/null; then
    info "Running doctor validation..."
    .venv/bin/python -m squadops.cli.main doctor "$PROFILE" || true
else
    warn "Python environment not ready — run 'squadops doctor ${PROFILE}' manually after resolving the issue above."
fi

echo ""
success "Bootstrap complete for profile: ${PROFILE}"

echo ""
info "Next step: authenticate with Keycloak"
info "  source .venv/bin/activate && set -a && source .env && set +a"
info '  SQUADOPS_PASSWORD="$SQUADOPS_ADMIN_PASSWORD" squadops login -u squadops-admin   # the deploy'"'"'s own, in .env (#2079, #2291)'
