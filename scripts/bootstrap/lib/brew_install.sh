#!/usr/bin/env bash
# Homebrew install functions for bootstrap (SIP-0081).
# Sourced by bootstrap.sh — not executed directly.

HOMEBREW_INSTALLER="https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"
# Where Homebrew's installer puts it: /opt/homebrew on Apple silicon, /usr/local on Intel.
_HOMEBREW_PREFIXES=(/opt/homebrew /usr/local)

# Puts a Homebrew that is installed on this shell's PATH. Its installer leaves PATH to the user's
# next shell, and a shell opened before it ran doesn't search /opt/homebrew (#3707).
_homebrew_onto_path() {
    local prefix
    for prefix in "${_HOMEBREW_PREFIXES[@]}"; do
        if [[ -x "${prefix}/bin/brew" ]]; then
            export PATH="${prefix}/bin:${PATH}"
            return 0
        fi
    done
    return 1
}

# Install Homebrew if not present. Returns 1 when there is no brew to run after it.
ensure_homebrew() {
    if check_command brew; then
        success "Homebrew already installed"
        return 0
    fi
    # A first run installed it, and this shell was opened before that.
    if _homebrew_onto_path; then
        success "Homebrew already installed ($(command -v brew))"
        return 0
    fi
    info "Installing Homebrew..."
    if [[ "${DRY_RUN:-0}" == "1" ]]; then
        # Printed whole. Handed to run_or_dry, the command substitution downloads the installer
        # before anything decides not to run it.
        info "[dry-run] /bin/bash -c \"\$(curl -fsSL ${HOMEBREW_INSTALLER})\""
        return 0
    fi
    local installer
    if ! installer="$(curl -fsSL "$HOMEBREW_INSTALLER")"; then
        error "Homebrew's installer could not be downloaded"
        return 1
    fi
    /bin/bash -c "$installer" || return 1
    if ! check_command brew && ! _homebrew_onto_path; then
        error "Homebrew's installer ended, and no brew is on PATH or under ${_HOMEBREW_PREFIXES[*]}"
        return 1
    fi
}

# Install a brew package if not present.
brew_install_package() {
    local package="$1"
    if brew list --formula "$package" &>/dev/null; then
        success "${package} already installed (brew)"
        return 0
    fi
    info "Installing ${package} via brew..."
    run_or_dry brew install "$package"
}

# Install a brew cask if not present.
# Usage: brew_install_cask <cask> [confirm] [command_to_check]
# If command_to_check is given, skip the install when that command exists. Homebrew refuses to put
# a cask's app over one that was installed by hand, as Docker Desktop often is (#3707).
brew_install_cask() {
    local cask="$1"
    local confirm="${2:-false}"
    local check_cmd="${3:-}"
    if [[ -n "$check_cmd" ]] && check_command "$check_cmd"; then
        success "${cask} already satisfied (${check_cmd} found)"
        return 0
    fi
    if brew list --cask "$cask" &>/dev/null; then
        success "${cask} already installed (brew cask)"
        return 0
    fi
    if [[ "$confirm" == "true" ]]; then
        if ! confirm_install "${cask} (cask)"; then
            warn "Skipping ${cask} (user declined)"
            return 0
        fi
    fi
    info "Installing ${cask} via brew cask..."
    run_or_dry brew install --cask "$cask"
}
