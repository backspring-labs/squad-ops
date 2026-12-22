"""The deploy's Prefect key, for the scripts on the host that read Prefect (#3642).

The deploy's ``.env`` is its one home, and it is in the main checkout, whichever worktree runs the
script. A script that finds none stops here, naming what writes it: Prefect would refuse every
request it went on to make.
"""

from __future__ import annotations

from pathlib import Path

from checkouts import main_checkout

from squadops.bootstrap.setup.credentials import read_env

NAME = "SQUADOPS_PREFECT_API_KEY"


def prefect_key() -> str:
    env = main_checkout(Path(__file__).resolve().parents[2]) / ".env"
    if key := read_env(env).get(NAME):
        return key
    raise SystemExit(
        f"{env} holds no {NAME}, and Prefect answers nobody without it (#3642). "
        "Write it: python3 scripts/dev/ops/deploy_credentials.py ensure"
    )
