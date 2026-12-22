"""A deploy makes a running service read the checkout's file (#2960, #3642).

Compose mounts some files singly, so a pulled change never reached the container: Caddy's reload
re-read the old Caddyfile and reported success, and a change to Prefect's credential check would
have left the older check running.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "mounted_file", REPO / "scripts" / "dev" / "ops" / "mounted_file.py"
)
mf = importlib.util.module_from_spec(_spec)
sys.modules["mounted_file"] = mf
_spec.loader.exec_module(mf)

NEW = b":4040 {\n\theader /x y\n}\n"
OLD = b":4040 {\n}\n"


class Box:
    """A service as the deploy reaches it: what it reads now, and what a restart makes it read."""

    container, source = "squadops-caddy", "console/Caddyfile"

    def __init__(self, reads, after_restart=None, restart_ok=True):
        self.reads = list(reads)
        self.after_restart = after_restart
        self.restart_ok = restart_ok
        self.restarts = 0

    def read(self):
        return self.reads.pop(0) if self.reads else None

    def restart(self):
        self.restarts += 1
        if self.after_restart is not None:
            self.reads = list(self.after_restart)
        return self.restart_ok


@pytest.mark.parametrize(
    ("running", "state"),
    [(NEW, mf.MATCH), (OLD, mf.DIFFERS), (None, mf.UNREADABLE), (b"", mf.DIFFERS)],
    ids=["same", "older", "unreadable", "empty"],
)
def test_only_the_same_bytes_are_a_match(running, state):
    assert mf.compare(NEW, running) == state


def test_an_older_file_is_replaced_by_a_restart_not_a_reload():
    """The 11-07 case: after a pull Caddy still read the older file; a restart remounts it."""
    box = Box([OLD], after_restart=[None, NEW])

    assert mf.ensure(box, NEW, sleep=lambda s: None) == 0
    assert box.restarts == 1


def test_a_matching_file_restarts_nothing():
    box = Box([NEW])

    assert mf.ensure(box, NEW, sleep=lambda s: None) == 0
    assert box.restarts == 0


@pytest.mark.parametrize(
    ("box", "restarts"),
    [
        (Box([None]), 0),
        (Box([OLD], after_restart=[OLD]), 1),
        (Box([OLD], restart_ok=False), 1),
    ],
    ids=["not running", "still old after restart", "restart failed"],
)
def test_a_file_the_service_doesnt_read_fails_the_deploy(box, restarts):
    """An unreadable file is reported, never taken as a match, and a restart that didn't take fails."""
    assert mf.ensure(box, NEW, sleep=lambda s: None) == 1
    assert box.restarts == restarts


@pytest.mark.parametrize("service", sorted(mf.MOUNTED_FILES))
def test_each_file_is_the_one_compose_mounts(service):
    """Bug caught: compose moves a mount and the deploy goes on comparing the old path. Unreadable
    fails the deploy, but a path the image itself holds would read as an older file every time."""
    file = mf.MOUNTED_FILES[service]
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"][service]

    assert compose["container_name"] == file.container
    assert f"./{file.source}:{file.mounted}:ro" in compose["volumes"]
    assert file.checkout() == (REPO / file.source).read_bytes()


def test_a_service_with_no_such_file_is_refused():
    with pytest.raises(SystemExit):
        mf.main(["postgres"])
