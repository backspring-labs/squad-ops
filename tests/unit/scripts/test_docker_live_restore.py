"""Docker's live-restore turned on and off (#3887), run against a stand-in daemon.

What bugs would these catch? Docker's other settings lost when the key is written; `off` removing
the key, which a reload ignores, so the daemon stays on; a file Docker refuses put where the next
start reads it, which leaves the box with no daemon; and a setting reported as on that the running
daemon never took.
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts/dev/ops/docker_live_restore.py"
_spec = importlib.util.spec_from_file_location("docker_live_restore", _SCRIPT)
tool = importlib.util.module_from_spec(_spec)
sys.modules["docker_live_restore"] = tool
_spec.loader.exec_module(tool)

pytestmark = [pytest.mark.domain_cli]

#: Nobody is root here, so a file's owner is left out.
SUDO = """#!/bin/sh
echo "$*" >> "$BOX/sudo.log"
for word; do
    shift
    case "$word" in -o|-g|root) continue ;; esac
    set -- "$@" "$word"
done
exec "$@"
"""
#: The daemon's own setting is a file here: `docker info` reads it, and a reload writes it.
DOCKER = """#!/bin/sh
[ -f "$BOX/daemon" ] || { echo "Cannot connect to the Docker daemon" >&2; exit 1; }
cat "$BOX/daemon"
"""
#: What `daemon/reload.go` does (29.1.3): a key the file doesn't have changes nothing.
SYSTEMCTL = """#!/bin/sh
[ ! -f "$BOX/deaf" ] || exit 0
grep -q '"live-restore": true' "$BOX/daemon.json" && echo true > "$BOX/daemon"
grep -q '"live-restore": false' "$BOX/daemon.json" && echo false > "$BOX/daemon"
exit 0
"""
#: `dockerd --validate --config-file <file>`, for one key it doesn't know.
DOCKERD = """#!/bin/sh
! grep -q '"no-such-key"' "$3" || { echo "the following directives don't match: no-such-key" >&2; exit 1; }
"""


class Box:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.config = root / "daemon.json"
        (root / "bin").mkdir()
        for name, text in {
            "sudo": SUDO,
            "docker": DOCKER,
            "systemctl": SYSTEMCTL,
            "dockerd": DOCKERD,
        }.items():
            (root / "bin" / name).write_text(text)
            (root / "bin" / name).chmod(0o755)
        self.daemon("false")

    def daemon(self, setting: str) -> None:
        (self.root / "daemon").write_text(f"{setting}\n")

    @property
    def has(self) -> str:
        return (self.root / "daemon").read_text().strip()

    @property
    def sudo(self) -> list[str]:
        log = self.root / "sudo.log"
        return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def box(tmp_path, monkeypatch) -> Box:
    box = Box(tmp_path)
    monkeypatch.setenv("BOX", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(tool, "CONFIG", box.config)
    monkeypatch.setattr(tool, "RELOAD_WAIT_S", 0)
    return box


def test_a_box_with_no_config_file_gets_one_and_the_daemon_is_reloaded_not_restarted(box, capsys):
    assert tool.main(["on"]) == 0

    assert json.loads(box.config.read_text()) == {"live-restore": True}
    assert stat.S_IMODE(box.config.stat().st_mode) == 0o644
    assert box.has == "true"
    assert [x for x in box.sudo if x.startswith("systemctl")] == ["systemctl reload docker"]
    assert "live-restore is on, and no container was stopped" in capsys.readouterr().out


@pytest.mark.parametrize(("setting", "written"), [("on", True), ("off", False)])
def test_the_other_settings_are_kept_and_off_is_written_out(box, setting, written):
    """Bug caught, for ``off``: the key removed. The reload ignores what isn't there, so a planned
    reboot would go ahead with the setting still on."""
    others = {"default-ulimits": {"nofile": {"Soft": 1024}}, "log-level": "warn"}
    box.config.write_text(json.dumps({**others, "live-restore": not written}))
    box.daemon("false" if written else "true")

    assert tool.main([setting]) == 0

    assert json.loads(box.config.read_text()) == {**others, "live-restore": written}
    assert box.has == str(written).lower()


@pytest.mark.parametrize(
    ("held", "said"),
    [
        ('{"log-level": "warn",}', "isn't valid JSON"),
        ('["live-restore"]', "doesn't hold a JSON object"),
        ('{"no-such-key": 1}', "Docker refuses the file"),
    ],
)
def test_a_file_that_cannot_be_used_is_left_as_it_is(box, capsys, held, said):
    """Bug caught: a file the daemon can't start from. It would show at the next start."""
    box.config.write_text(held)

    assert tool.main(["on"]) == 1

    assert said in capsys.readouterr().err
    assert (box.config.read_text(), box.sudo, box.has) == (held, [], "false")


def test_a_daemon_that_did_not_take_it_is_not_reported_as_on(box, capsys):
    (box.root / "deaf").touch()

    assert tool.main(["on"]) == 1

    assert "says on and the daemon doesn't" in capsys.readouterr().err


def test_a_daemon_that_does_not_answer_is_an_error_and_nothing_is_written(box, capsys):
    (box.root / "daemon").unlink()

    assert tool.main(["on"]) == 1

    assert "the Docker daemon doesn't answer" in capsys.readouterr().err
    assert (box.config.exists(), box.sudo) == (False, [])


def test_a_setting_that_is_already_there_asks_for_no_password(box, capsys):
    """The bootstrap runs this each time. And its counterpart: a daemon that has the setting with
    no file behind it would lose it at the next start, so the file is still written."""
    box.daemon("true")
    assert tool.main(["on"]) == 0
    first = box.sudo
    assert json.loads(box.config.read_text()) == {"live-restore": True}
    capsys.readouterr()

    assert tool.main(["on"]) == 0

    assert (first != [], box.sudo) == (True, first)
    assert "already on" in capsys.readouterr().out
