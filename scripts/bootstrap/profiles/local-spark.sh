#!/usr/bin/env bash
# Bootstrap profile: local-spark (DGX Spark with GPU) — SIP-0081.
# Sourced by bootstrap.sh — not executed directly.
# This script hardcodes install steps matching config/profiles/bootstrap/local-spark.yaml (R1).

run_bootstrap() {
    # ── Sudo access (fail fast if not available) ───────────────────
    ensure_sudo

    # ── GPU validation (hard checks only per R10) ──────────────────
    info "=== GPU Validation ==="

    if check_command nvidia-smi; then
        success "nvidia-smi found"
        run_or_dry nvidia-smi --query-gpu=name,driver_version --format=csv,noheader
    else
        error "nvidia-smi not found — NVIDIA drivers required for local-spark profile"
        exit 1
    fi

    if check_command nvidia-container-toolkit; then
        success "nvidia-container-toolkit found"
    else
        error "nvidia-container-toolkit not found — required for GPU containers"
        exit 1
    fi
    required_step "The GPU's device spec" ensure_gpu_cdi_spec

    # ── System deps (fail-fast per R7) ─────────────────────────────
    info "=== System Dependencies ==="

    required_step "Docker" apt_install_package "docker.io" "docker"
    required_step "Docker Compose" apt_install_docker_compose
    required_step "git" apt_install_package "git"
    required_step "curl" apt_install_package "curl"

    # ── Python (R5: system Python, R4: still uses .venv) ───────────
    info "=== Python Setup ==="

    required_step "Python 3.12" setup_system_python "3.12"
    required_step "The virtual environment" create_venv "3.12"
    required_step "The Python packages" \
        install_python_deps "" "tests/requirements.txt" "ci-constraints.txt"

    # ── Memory containment (#1178) ─────────────────────────────────
    # Before the services start: a box with no containment is one oversized allocation
    # away from a livelock that no amount of later configuration can interrupt.
    # After Python: the profile's declaration is read with .venv (#3707).
    required_step "The memory containment" \
        configure_memory_containment "config/profiles/bootstrap/local-spark.yaml"

    # SIP-0118 R5.11 (#3334): Lune, for the harness's Luau tests. The installer pins the release
    # by sha256 and leaves a lune already at the pinned version alone.
    run_or_dry python3 scripts/dev/install_lune.py || warn "Lune wasn't installed: the harness's Luau tests will skip, and 'squadops doctor local-spark' will name it"

    # ── Docker services ────────────────────────────────────────────
    info "=== Docker Services ==="

    ensure_docker_group
    enable_docker_on_boot
    # #3887: a crash of the Docker daemon leaves the containers running. Reloaded, never restarted.
    if [[ "${SKIP_DOCKER:-0}" != "1" ]]; then
        run_or_dry python3 scripts/dev/ops/docker_live_restore.py on \
            || warn "Docker's live-restore wasn't turned on: a crash of the Docker daemon would stop the whole deploy, and 'squadops doctor local-spark' will name it"
    fi
    DEPLOYMENT_PROFILE=local
    required_step ".env and the deploy's credentials" ensure_env_file
    # Ollama in a container, and the `gpu` profile's services (the DCGM exporter, #2204), start
    # with the rest: .env names the overlay and the profile (#2249).
    configure_ollama_container
    # SIP-0111: when the profile serves with TensorFold, its recipe is installed before anything
    # starts (the image, the checkpoint and the drafter), and the switch runs at the end.
    install_inference_engine "config/profiles/bootstrap/local-spark.yaml" \
        || warn "The inference engine wasn't installed — the squad stays on Ollama until this bootstrap runs again and it is"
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

    # ── LangFuse provisioning (user, project, keys, prompts) ────────
    info "=== LangFuse Setup ==="

    provision_langfuse || warn "LangFuse provisioning failed — agents will use filesystem prompts"

    # ── Ollama models (large models for DGX Spark) ─────────────────
    info "=== Ollama Models ==="

    pull_models_from_profile "config/profiles/bootstrap/local-spark.yaml" \
        || warn "Some models weren't pulled: the output above says which, and running this bootstrap again tries them again"

    # ── The inference engine (SIP-0111) ─────────────────────────────
    # Last, with every service up and the Ollama models pulled: Ollama is the rollback.
    select_inference_engine "config/profiles/bootstrap/local-spark.yaml" \
        || warn "The switch to TensorFold did not complete cleanly (it restores Ollama on failure) — see var/engine_switch/"
}
