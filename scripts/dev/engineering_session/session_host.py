#!/usr/bin/env python3
"""The host's side of an engineering session: a throwaway machine for one builder (SIP-0120 phase 2, #3913).

``setup.sh`` installs this folder as ``/opt/squadops-test-copy``, root's own. It is started eight ways:

    session_host.py before        by systemd, as root: lets a session open, or refuses it
    session_host.py run           by systemd, as squadops-test-vm: the running session
    session_host.py after         by systemd, as root: however it ended, keeps the record and clears up
    session_host.py before-image  by systemd, as root: lets a clean image be built, unless a session is open
    session_host.py keep-image    by systemd, as root: puts a clean image that was built in its place
    session_host.py gate BUILDER  by sshd, as squadops-test: one command of one builder's
    session_host.py hand-out|look FOLDER      by `after`, as squadops-test-vm: reads the evidence for root
    session_host.py runtime CLIENT_ID ISSUER  by setup.sh, as root: stores the runtime's client

Standard library only, with the host's own Python. ``docs/ops/engineering_sessions.md`` says how it is used.
"""
# Platform: linux

import sys
from pathlib import Path

# Started with -I, which leaves this folder out.
sys.path.insert(0, str(Path(__file__).resolve().parent))


def main(argv: list[str]) -> int:
    match argv:
        case ["before"]:
            import root_steps

            return root_steps.before()
        case ["after"]:
            import root_steps

            return root_steps.after()
        case ["before-image"]:
            import root_steps

            return root_steps.before_image()
        case ["keep-image"]:
            import root_steps

            return root_steps.keep_image()
        case ["runtime", client_id, issuer]:
            import root_steps

            return root_steps.store_runtime_client(client_id, issuer)
        case ["run"]:
            import session

            return session.main()
        case ["hand-out" | "look" as what, folder]:
            import hand_out

            return hand_out.main(what, folder)
        case ["gate", builder]:
            import gate

            return gate.main(builder)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
