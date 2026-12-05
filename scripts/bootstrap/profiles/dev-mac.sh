#!/usr/bin/env bash
# Bootstrap profile: dev-mac (macOS dev workstation) — SIP-0081.
# Sourced by bootstrap.sh — not executed directly.
# This script hardcodes install steps matching config/profiles/bootstrap/dev-mac.yaml (R1).

run_bootstrap() {
    # ── System deps (fail-fast per R7) ─────────────────────────────
    info "=== System Dependencies ==="

    ensure_homebrew

    brew_install_cask "docker" "true"  # confirm: true
    # docker-compose is bundled with Docker Desktop — no separate install
    brew_install_package "ollama"
    brew_install_package "git"

    # ── Python (fail-fast per R7) ──────────────────────────────────
    info "=== Python Setup ==="

    setup_pyenv "3.12"
    create_venv "3.12"
    install_python_deps "" "tests/requirements.txt"

    # SIP-0118 R5.11 (#3334): Lune, for the harness's Luau tests. The installer pins the release
    # by sha256 and leaves a lune already at the pinned version alone. It runs on the venv's
    # Python, since macOS's own python3 may be older than the project's.
    .venv/bin/python scripts/dev/install_lune.py || warn "Lune wasn't installed: the harness's Luau tests will skip, and 'squadops doctor dev-mac' will name it"

    # ── Docker services ────────────────────────────────────────────
    info "=== Docker Services ==="

    DEPLOYMENT_PROFILE=dev
    ensure_env_file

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

    pull_models_from_profile "config/profiles/bootstrap/dev-mac.yaml"
}
