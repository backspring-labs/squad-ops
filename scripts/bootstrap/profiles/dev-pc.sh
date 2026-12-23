#!/usr/bin/env bash
# Bootstrap profile: dev-pc (WSL2/Ubuntu dev workstation) — SIP-0081.
# Sourced by bootstrap.sh — not executed directly.
# This script hardcodes install steps matching config/profiles/bootstrap/dev-pc.yaml (R1).

run_bootstrap() {
    # ── Sudo access (fail fast if not available) ───────────────────
    ensure_sudo

    # ── WSL2 check ─────────────────────────────────────────────────
    if grep -qi microsoft /proc/version 2>/dev/null; then
        success "Running inside WSL2"
    else
        warn "Not running inside WSL2 — this profile is designed for WSL2/Ubuntu"
    fi

    # ── System deps (fail-fast per R7) ─────────────────────────────
    info "=== System Dependencies ==="

    required_step "Docker" apt_install_package "docker.io" "docker"
    required_step "Docker Compose" apt_install_docker_compose
    required_step "git" apt_install_package "git"
    required_step "curl" apt_install_package "curl"
    # Ollama's installer unpacks its download with zstd, and stops without it (#3707).
    required_step "zstd" apt_install_package "zstd"
    required_step "Ollama" install_ollama
    required_step "Ollama's address for the containers" configure_ollama_host_binding

    # ── Python (fail-fast per R7) ──────────────────────────────────
    info "=== Python Setup ==="

    # pyenv builds Python from its source, so it needs a compiler and the headers of the libraries
    # the standard library uses (#3707).
    local package
    for package in build-essential libbz2-dev libffi-dev liblzma-dev libncurses-dev \
        libreadline-dev libsqlite3-dev libssl-dev xz-utils zlib1g-dev; do
        required_step "${package}, for building Python" apt_install_package "$package"
    done
    required_step "Python 3.12" setup_pyenv "3.12"
    required_step "The virtual environment" create_venv "3.12"
    required_step "The Python packages" \
        install_python_deps "" "tests/requirements.txt" "ci-constraints.txt"

    # ── Docker services ────────────────────────────────────────────
    info "=== Docker Services ==="

    ensure_docker_group
    enable_docker_on_boot
    DEPLOYMENT_PROFILE=dev
    required_step ".env and the deploy's credentials" ensure_env_file

    local docker_rc=0
    start_docker_services || docker_rc=$?
    if [[ "$docker_rc" == "1" ]]; then
        DOCKER_OK=0
        warn "Docker startup failed — skipping model pulls"
        return 0
    elif [[ "$docker_rc" == "2" ]]; then
        return 0  # --skip-docker
    fi
    wait_for_services 60 || warn "Some services may not be ready"
    sync_keycloak_realms || warn "Keycloak realm sync failed — agents cannot authenticate until it runs (#2006)"

    # ── Ollama models ──────────────────────────────────────────────
    info "=== Ollama Models ==="

    pull_models_from_profile "config/profiles/bootstrap/dev-pc.yaml"
}
