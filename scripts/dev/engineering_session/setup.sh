#!/usr/bin/env bash
# Platform: linux
#
# Engineering sessions on this host (SIP-0120 phase 2, #3913): a builder may run a throwaway SquadOps in a virtual
# machine that can't reach the real one. Read this file first: it is everything that is changed on the host.
# An administrator runs it with sudo, from a checkout of `main`, and may run it again after an update.
#
#   setup.sh install [--watchdog USER]     what is listed below. Nothing runs afterwards until a builder opens a session
#   setup.sh image                         builds the clean image, and puts it in place (about ten minutes)
#   setup.sh builder NAME KEY.pub          gives one builder the six commands
#   setup.sh builder NAME --remove         and takes them back
#   setup.sh runtime CLIENT_ID             stores the runtime client's secret, read from the terminal
#   setup.sh remove [--records]            undoes it all. The records stay unless --records is given
#
# What `install` changes:
#   packages    QEMU, its firmware and image tools, and cloud-init's disk tool, from Ubuntu
#   account     squadops-test: no password, no administrator's rights, not in the docker group
#   /opt/squadops-test-copy             the programs (root's)
#   /etc/squadops-test-copy             the settings, the network rules, the builders' public keys (root's)
#   /var/lib/squadops-test              the image and the records (root's), and work/ (the account's)
#   /etc/systemd/system                 one unit, squadops-test-session.service, which isn't enabled
#   /etc/polkit-1/rules.d               who may start and stop that one unit
#   the network rules                   a table of their own, loaded when a session opens
# It changes no other service, no other account, and nothing of the real deploy.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../../.." && pwd)"
FILES="$REPO_ROOT/infra/engineering-session"
ACCOUNT=squadops-test
OPT=/opt/squadops-test-copy
ETC=/etc/squadops-test-copy
HOME_DIR=/var/lib/squadops-test
UNIT=squadops-test-session.service
RULES=/etc/polkit-1/rules.d/50-squadops-test-session.rules

say() { printf '== %s\n' "$*"; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() { sed -n '/^# Engineering sessions/,/^# It changes/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2; }

not_while_open() {
  if systemctl is-active --quiet "$UNIT"; then fail "a session is open. Close it first"; fi
}

install_all() {
  watchdog="${SUDO_USER:-root}"
  if [ "${1:-}" = "--watchdog" ]; then watchdog="${2:?the account that runs the memory watchdog}"; fi
  id "$watchdog" >/dev/null || fail "no account is called $watchdog"
  not_while_open

  say "packages"
  case "$(uname -m)" in
    aarch64) qemu="qemu-system-arm qemu-efi-aarch64" ;;
    x86_64) qemu="qemu-system-x86" ;;
    *) fail "no machine is defined for $(uname -m)" ;;
  esac
  apt-get update -q
  # shellcheck disable=SC2086  # two packages
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
    $qemu qemu-utils cloud-image-utils ubuntu-keyring gpgv nftables openssh-server polkitd
  [ -e /dev/kvm ] || fail "this host has no /dev/kvm, so it can't run a virtual machine at speed"

  say "the account $ACCOUNT"
  id "$ACCOUNT" >/dev/null 2>&1 || useradd --system --home-dir "$HOME_DIR" --shell /bin/sh "$ACCOUNT"
  usermod -aG kvm "$ACCOUNT"
  case " $(id -nG "$ACCOUNT") " in
    *" docker "* | *" sudo "* | *" adm "*) fail "$ACCOUNT is in a group that gives it the host: $(id -nG "$ACCOUNT")" ;;
  esac

  say "the programs, the settings and the folders"
  install -d -m 0755 "$OPT" "$ETC" "$ETC/builders" "$HOME_DIR" "$HOME_DIR/image" "$HOME_DIR/records" "$HOME_DIR/.ssh"
  install -d -m 0700 -o "$ACCOUNT" -g "$ACCOUNT" "$HOME_DIR/work"
  install -m 0644 "$HERE"/*.py "$REPO_ROOT/scripts/dev/secret_patterns.py" "$OPT/"
  # A setting that was changed here stays. The rules and the unit are the repository's.
  [ -e "$ETC/config.toml" ] || install -m 0644 "$FILES/config.toml" "$ETC/"
  install -m 0644 "$FILES/network.nft" "$ETC/"
  git -C "$REPO_ROOT" -c safe.directory="$REPO_ROOT" rev-parse HEAD >"$ETC/installed_from"

  say "the unit, and who may start and stop it"
  install -m 0644 "$FILES/$UNIT" /etc/systemd/system/
  sed "s/__WATCHDOG__/$watchdog/g" "$FILES/50-squadops-test-session.rules" >"$RULES"
  chmod 0644 "$RULES"
  systemctl daemon-reload
  authorize
  say "installed. Next: image, runtime, and a builder"
}

build_image() {
  not_while_open
  work="$HOME_DIR/work/image"
  rm -rf "$work"
  say "the network rules"
  nft -f "$ETC/network.nft"
  say "building the clean image as $ACCOUNT, under a session's own limits"
  systemd-run --quiet --wait --pipe --collect --uid="$ACCOUNT" \
    -p SupplementaryGroups=kvm -p MemoryMax=14G -p MemorySwapMax=0 -p CPUQuota=600% -p CPUWeight=20 \
    -p LimitFSIZE=45G -p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes \
    -p ReadWritePaths="$HOME_DIR/work" -p RuntimeMaxSec=45min -p UMask=0077 \
    /usr/bin/python3 -I "$OPT/build_image.py"
  # Copied, and not moved, so that the file in place was never the account's to change.
  for part in clean.qcow2 image.json; do
    install -m 0644 -o root -g root "$work/$part" "$HOME_DIR/image/$part.new"
    mv "$HOME_DIR/image/$part.new" "$HOME_DIR/image/$part"
  done
  rm -rf "$work"
  say "in place: $(du -h "$HOME_DIR/image/clean.qcow2" | cut -f1)"
}

# The builders' keys, each tied to the gate with its builder's name. `restrict` refuses forwarding, a terminal,
# an agent and everything else that SSH offers. The file is root's: the account reads it and can't change it.
authorize() {
  new="$(mktemp)"
  for key in "$ETC"/builders/*.pub; do
    [ -e "$key" ] || continue
    printf 'restrict,command="/usr/bin/python3 -I %s/session_host.py gate %s" %s\n' \
      "$OPT" "$(basename "$key" .pub)" "$(cat "$key")" >>"$new"
  done
  install -m 0644 "$new" "$HOME_DIR/.ssh/authorized_keys"
  rm -f "$new"
}

builder() {
  name="${1:?a builder\'s name}"
  printf '%s' "$name" | grep -Eq '^[a-z][a-z0-9_-]{0,31}$' || fail "a name is small letters, digits, _ and -"
  if [ "${2:-}" = "--remove" ]; then
    rm -f "$ETC/builders/$name.pub"
  else
    [ "$(grep -c . "${2:?a public key\'s file}")" = 1 ] || fail "one public key, on one line"
    ssh-keygen -l -f "$2" >/dev/null || fail "$2 isn't a public key"
    # The key alone: options in front of it would become the gate's.
    awk '{print $1, $2}' "$2" | grep -E '^(ssh-ed25519|ecdsa-sha2-nistp256|ssh-rsa) ' >"$ETC/builders/$name.pub" ||
      { rm -f "$ETC/builders/$name.pub"; fail "the file has something before the key"; }
  fi
  authorize
  say "builders now: $(ls "$ETC/builders" | sed 's/\.pub$//' | tr '\n' ' ')"
}

runtime_client() {
  id="${1:?the runtime client\'s id}"
  printf 'The secret of %s: ' "$id" >&2
  read -rs secret
  printf '\n' >&2
  [ -n "$secret" ] || fail "no secret was given"
  ( umask 077
    CLIENT_ID="$id" CLIENT_SECRET="$secret" python3 -c \
      'import json, os; print(json.dumps({"client_id": os.environ["CLIENT_ID"], "client_secret": os.environ["CLIENT_SECRET"]}))' \
      >"$ETC/runtime.json" )
  say "stored in $ETC/runtime.json, which only root can read"
}

remove() {
  systemctl stop "$UNIT" 2>/dev/null || true
  rm -f "/etc/systemd/system/$UNIT" "$RULES"
  systemctl daemon-reload
  nft delete table inet squadops_test_copy 2>/dev/null || true
  rm -rf "$OPT" "$ETC" "$HOME_DIR/image" "$HOME_DIR/work" "$HOME_DIR/.ssh"
  if [ "${1:-}" = "--records" ]; then rm -rf "$HOME_DIR"; fi
  if id "$ACCOUNT" >/dev/null 2>&1; then userdel "$ACCOUNT"; fi
  say "removed. The packages stay. Left: $(ls -d "$HOME_DIR" 2>/dev/null || echo nothing)"
}

[ "$(id -u)" = 0 ] || fail "run it with sudo"
command="${1:-}"
[ -n "$command" ] || usage
shift
case "$command" in
  install) install_all "$@" ;;
  image) build_image ;;
  builder) builder "$@" ;;
  runtime) runtime_client "$@" ;;
  remove) remove "$@" ;;
  *) usage ;;
esac
