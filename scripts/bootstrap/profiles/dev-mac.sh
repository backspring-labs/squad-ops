#!/usr/bin/env bash
# Bootstrap profile: dev-mac (macOS dev workstation) — SIP-0081.
# Sourced by bootstrap.sh — not executed directly.
# This script hardcodes install steps matching config/profiles/bootstrap/dev-mac.yaml (R1).

run_bootstrap() {
    # ── System deps (fail-fast per R7) ─────────────────────────────
    info "=== System Dependencies ==="

    required_step "Homebrew" ensure_homebrew

    # A Mac that already has docker keeps the Docker it has: where Docker Desktop was installed by
    # hand, Homebrew refuses to put its own over it (#3707).
    required_step "Docker Desktop" brew_install_cask "docker" "true" "docker"  # confirm: true
    # docker-compose is bundled with Docker Desktop — no separate install
    required_step "Ollama" brew_install_package "ollama"
    # Homebrew's git beside Apple's: on the macOS this profile allows, Apple's can be 2.39, and the
    # tests that rebase a Campaign's branch need 2.40.
    required_step "git" brew_install_package "git"

    # ── Python (fail-fast per R7) ──────────────────────────────────
    info "=== Python Setup ==="

    required_step "Python 3.12" setup_pyenv "3.12"
    required_step "The virtual environment" create_venv "3.12"
    required_step "The Python packages" \
        install_python_deps "" "tests/requirements.txt" "ci-constraints.txt"

    # SIP-0118 R5.11 (#3334): Lune, for the harness's Luau tests. The installer pins the release
    # by sha256 and leaves a lune already at the pinned version alone. It runs on the venv's
    # Python, since macOS's own python3 may be older than the project's.
    run_or_dry .venv/bin/python scripts/dev/install_lune.py || warn "Lune wasn't installed: the harness's Luau tests will skip, and 'squadops doctor dev-mac' will name it"

    # ── Docker services ────────────────────────────────────────────
    info "=== Docker Services ==="

    # Docker Desktop is asked for before it is installed, and a Mac whose user declined has no
    # docker. Every step from here needs one, the first included: the credentials step asks docker
    # whether a deploy is already on the machine. The Python environment above is complete.
    if [[ "${DRY_RUN:-0}" != "1" ]] && ! check_command docker; then
        DOCKER_OK=0
        warn "docker isn't on this Mac: .env, the services and the models wait for a run that has it. The Python environment is ready."
        return 0
    fi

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

    pull_models_from_profile "config/profiles/bootstrap/dev-mac.yaml" \
        || warn "Some models weren't pulled: 'squadops doctor dev-mac --check models' names each one that is missing"
}
