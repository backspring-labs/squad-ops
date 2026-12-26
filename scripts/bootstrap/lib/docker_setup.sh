#!/usr/bin/env bash
# Docker setup functions for bootstrap (SIP-0081).
# Sourced by bootstrap.sh — not executed directly.

# Shared credential provisioning (#371, #2006) — single-sourced with the
# rebuild/deploy path so the two cannot drift.
source "$(dirname "${BASH_SOURCE[0]}")/../../dev/ops/secrets.sh"

# Set KEY=VALUE in .env: replace the line, uncomment a commented one, or append it.
set_env_value() {
    local key="$1" value="$2" env_file=".env"
    if [[ "${DRY_RUN:-0}" == "1" ]]; then
        info "[dry-run] set ${key} in .env"
        return 0
    fi
    if grep -q "^${key}=" "$env_file"; then
        sed_in_place "s|^${key}=.*|${key}=${value}|" "$env_file"
    elif grep -q "^# *${key}=" "$env_file"; then
        sed_in_place "s|^# *${key}=.*|${key}=${value}|" "$env_file"
    else
        echo "${key}=${value}" >> "$env_file"
    fi
}

# Whether this machine has what the credentials step reads with: docker, and a python3 with
# datetime.UTC, which came with 3.11. A dry run installs neither, and a clean machine has no docker
# and may have an older python3 (macOS 3.9, Ubuntu 22.04 3.10) or none (#3707).
_credentials_can_be_read() {
    check_command docker && python3 -c 'from datetime import UTC' &>/dev/null
}

# Ensure .env and .env.console exist for Docker Compose.
# Copies .env from .env.example, then generates the deploy's credentials into it (#2006).
# Generates .env.console from console lock file if missing.
ensure_env_file() {
    local env_file=".env"
    local env_example=".env.example"

    if [[ -f "$env_file" ]]; then
        success ".env file already exists"
    elif [[ ! -f "$env_example" ]]; then
        warn "No .env.example found — cannot generate .env"
        return 1
    else
        info "Creating .env from .env.example..."
        # Owner-only from the start: ensure writes every credential into it (#2006).
        run_or_dry install -m 600 "$env_example" "$env_file"
        [[ "${DRY_RUN:-0}" != "1" ]] && success ".env created"
    fi

    # Set SQUADOPS_PROFILE and SQUADOPS_REALM from bootstrap profile's deployment_profile.
    # SQUADOPS_PROFILE drives the config loader; SQUADOPS_REALM selects the Keycloak realm.
    if [[ -n "${DEPLOYMENT_PROFILE:-}" ]] && [[ -f "$env_file" ]] && [[ "${DRY_RUN:-0}" != "1" ]]; then
        local realm="squadops-${DEPLOYMENT_PROFILE}"

        if grep -q '^# *SQUADOPS_PROFILE=' "$env_file"; then
            sed_in_place "s|^# *SQUADOPS_PROFILE=.*|SQUADOPS_PROFILE=${DEPLOYMENT_PROFILE}|" "$env_file"
            success "Set SQUADOPS_PROFILE=${DEPLOYMENT_PROFILE} in .env"
        elif grep -q '^SQUADOPS_PROFILE=' "$env_file"; then
            sed_in_place "s|^SQUADOPS_PROFILE=.*|SQUADOPS_PROFILE=${DEPLOYMENT_PROFILE}|" "$env_file"
            success "Updated SQUADOPS_PROFILE=${DEPLOYMENT_PROFILE} in .env"
        else
            echo "SQUADOPS_PROFILE=${DEPLOYMENT_PROFILE}" >> "$env_file"
            success "Added SQUADOPS_PROFILE=${DEPLOYMENT_PROFILE} to .env"
        fi

        if grep -q '^SQUADOPS_REALM=' "$env_file"; then
            sed_in_place "s|^SQUADOPS_REALM=.*|SQUADOPS_REALM=${realm}|" "$env_file"
            success "Updated SQUADOPS_REALM=${realm} in .env"
        else
            echo "SQUADOPS_REALM=${realm}" >> "$env_file"
            success "Added SQUADOPS_REALM=${realm} to .env"
        fi

        local host="${SQUADOPS_HOST:-localhost}"
        if grep -q '^SQUADOPS_HOST=' "$env_file"; then
            sed_in_place "s|^SQUADOPS_HOST=.*|SQUADOPS_HOST=${host}|" "$env_file"
        elif grep -q '^# *SQUADOPS_HOST=' "$env_file"; then
            sed_in_place "s|^# *SQUADOPS_HOST=.*|SQUADOPS_HOST=${host}|" "$env_file"
        else
            echo "SQUADOPS_HOST=${host}" >> "$env_file"
        fi
        success "Set SQUADOPS_HOST=${host} in .env"
    fi

    # #2006: the deploy's own credentials into .env, and secrets/ derived from it. Never
    # .env.example's values: it holds placeholders, and its old values were the same on
    # every deploy.
    if [[ "${DRY_RUN:-0}" == "1" ]] && ! _credentials_can_be_read; then
        info "[dry-run] write the deploy's credentials into .env and secrets/ (listing them needs Docker and Python 3.11, and this machine doesn't have both yet)"
    elif [[ -f "$env_file" || "${DRY_RUN:-0}" == "1" ]]; then
        if ensure_deploy_credentials; then
            success "Deploy credentials in .env and secrets/"
        else
            warn "Could not ensure the deploy's credentials"
            return 1
        fi
    fi

    # Generate .env.console and append to .env so docker compose auto-loads them.
    local gen_console="scripts/dev/gen_console_env.sh"
    if [[ -f "$gen_console" ]]; then
        if [[ -f ".env.console" ]]; then
            success ".env.console already exists"
        else
            info "Generating .env.console from console lock file..."
            run_or_dry bash "$gen_console"
        fi
        # Append console vars to .env if not already present
        if [[ "${DRY_RUN:-0}" != "1" ]] && [[ -f ".env.console" ]] && [[ -f "$env_file" ]]; then
            if ! grep -q 'CONTINUUM_GIT_URL' "$env_file" 2>/dev/null; then
                echo "" >> "$env_file"
                cat .env.console >> "$env_file"
                success "Console vars appended to .env"
            fi
        fi
    fi
}

# Enable Docker daemon on boot and ensure it is running (systemd only).
enable_docker_on_boot() {
    if [[ "${SKIP_DOCKER:-0}" == "1" ]]; then
        return 0
    fi
    if ! check_command systemctl; then
        return 0
    fi
    if systemctl is-enabled docker &>/dev/null; then
        success "Docker already enabled on boot"
    elif confirm_install "Docker auto-start on boot (systemctl enable docker)"; then
        run_or_dry sudo systemctl enable docker
        success "Docker enabled on boot"
    else
        warn "Skipping Docker on boot — services won't auto-start after reboot"
    fi

    # Ensure the daemon is actually running
    if ! systemctl is-active docker &>/dev/null; then
        info "Starting Docker daemon..."
        run_or_dry sudo systemctl start docker
    fi
}

# Ensure current user is in the docker group (Linux only).
ensure_docker_group() {
    if [[ "${SKIP_DOCKER:-0}" == "1" ]]; then
        return 0
    fi
    # macOS Docker Desktop doesn't use group permissions
    if [[ "$(uname -s)" != "Linux" ]]; then
        return 0
    fi
    # Check if the *running process* has docker group (not just the user database).
    # `id -nG` queries /etc/group; `groups` shows the active session's groups.
    if grep -qw docker <<<"$(groups)"; then
        success "User $USER has active docker group"
        return 0
    fi
    # User may be in /etc/group but session doesn't have the credential yet.
    if grep -qw docker <<<"$(id -nG "$USER")"; then
        info "User $USER is in docker group but session lacks credential — re-executing with sg"
        exec sg docker -c "'${SQUADOPS_BOOTSTRAP_SCRIPT}' ${SQUADOPS_BOOTSTRAP_ARGS}"
    fi
    info "Adding $USER to docker group..."
    run_or_dry sudo usermod -aG docker "$USER"
    if [[ "${DRY_RUN:-0}" != "1" ]]; then
        success "User $USER added to docker group — re-executing bootstrap with new group"
        exec sg docker -c "'${SQUADOPS_BOOTSTRAP_SCRIPT}' ${SQUADOPS_BOOTSTRAP_ARGS}"
    fi
}

# The GPU's CDI spec (#2204). Docker hands a container the GPU by the name `nvidia.com/gpu=all`
# (the compose `gpu` profile's dcgm-exporter) only when /etc/cdi describes it. nvidia-ctk writes it
# from the installed driver, so it is rewritten on every run: a driver upgrade changes the device
# nodes, and a stale spec fails every GPU container.
#
# A boot can change them too (#3251): the spec names the GPU's /dev/dri card by number, and the
# kernel may number it differently next time. So a docker.service drop-in is installed beside the
# spec, which regenerates it each time the daemon starts, before any container does. Docker isn't
# restarted here: the drop-in acts from the daemon's next start, and `squadops doctor` checks it.
GPU_CDI_DROPIN_SOURCE="scripts/bootstrap/host/docker-nvidia-cdi.conf"
GPU_CDI_DROPIN="/etc/systemd/system/docker.service.d/10-nvidia-cdi.conf"

ensure_gpu_cdi_spec() {
    if [[ "${SKIP_DOCKER:-0}" == "1" ]]; then
        return 0
    fi
    if ! check_command nvidia-ctk; then
        error "nvidia-ctk not found — the NVIDIA Container Toolkit writes the GPU's CDI spec"
        exit 1
    fi
    info "Writing the GPU's CDI spec (/etc/cdi/nvidia.yaml)..."
    run_or_dry sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml || return 1
    success "GPU CDI spec written"
    if [[ ! -f "$GPU_CDI_DROPIN_SOURCE" ]]; then
        error "$GPU_CDI_DROPIN_SOURCE not found — run the bootstrap from the repository's root"
        exit 1
    fi
    info "Installing the spec's refresh at Docker's start ($GPU_CDI_DROPIN)..."
    # Its directory is made first: `install -D` would make it, and only GNU's install has that flag
    # (#2402). `-m` gives a directory this makes its mode whatever the caller's umask, since the
    # doctor reads the drop-in without sudo. One that is already there is left as it is.
    run_or_dry sudo mkdir -p -m 755 "$(dirname "$GPU_CDI_DROPIN")" || return 1
    run_or_dry sudo install -m 644 -o root -g root "$GPU_CDI_DROPIN_SOURCE" "$GPU_CDI_DROPIN" || return 1
    run_or_dry sudo systemctl daemon-reload || return 1
    success "GPU CDI spec is refreshed whenever Docker starts"
}

# Start Docker Compose services.
# Returns 0 on success, 1 on failure, 2 when skipped via --skip-docker.
start_docker_services() {
    if [[ "${SKIP_DOCKER:-0}" == "1" ]]; then
        warn "Skipping Docker services (--skip-docker)"
        return 2
    fi

    # A dry run has only said that it would install it.
    if [[ "${DRY_RUN:-0}" != "1" ]] && ! check_command docker; then
        error "Docker not found — install Docker first"
        return 1
    fi

    # Export .env.console vars so Compose can interpolate build args
    if [[ -f ".env.console" ]]; then
        set -a
        # shellcheck disable=SC1091
        source .env.console
        set +a
    fi

    info "Starting Docker Compose services..."
    if [[ "${DRY_RUN:-0}" == "1" ]]; then
        info "[dry-run] docker compose up -d"
    else
        # #3536: mounted read-only by the runtime API. Docker makes a missing one as root, and the
        # host's log archive then can't write to it.
        mkdir -p var/campaign_logs
        docker compose up -d
    fi
}

# Wait for services to become healthy.
wait_for_services() {
    if [[ "${DRY_RUN:-0}" == "1" ]]; then
        info "[dry-run] wait_for_services ${1:-60}"
        return 0
    fi

    local timeout="${1:-60}"
    info "Waiting up to ${timeout}s for services to become healthy..."

    local elapsed=0
    local interval=5
    while [[ $elapsed -lt $timeout ]]; do
        # Check if all services are running. BSD's wc pads its count with spaces, which the line
        # below would print.
        local running
        running=$(docker compose ps --services --filter "status=running" 2>/dev/null | wc -l | tr -d ' ')
        local total
        total=$(docker compose ps --services 2>/dev/null | wc -l | tr -d ' ')

        if [[ "$running" == "$total" ]] && [[ "$total" -gt 0 ]]; then
            success "All ${total} services running"
            return 0
        fi

        sleep "$interval"
        elapsed=$((elapsed + interval))
    done

    warn "Timeout waiting for services (${elapsed}s elapsed)"
    return 1
}
