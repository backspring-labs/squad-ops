"""``ensure_test_database.sh`` run whole, with the init script it gives Postgres (#1180, #3770).

What bug would this catch? The databases' passwords on a command line, where every account on the box
can read them, at each deploy. Or, once they travel out of sight, a name spelled two ways between
the two scripts: the role would keep its old password, and the service that uses it would be refused.

``docker`` is a stand-in. It runs what it is asked to in an environment that holds only the names it was
given, as a container's is, and ``psql`` in there writes down what reached it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT, INIT = "scripts/dev/ops/ensure_test_database.sh", "infra/00-create-databases.sh"
PASSWORDS = {
    "POSTGRES_TEST_PASSWORD": "invented-for-the-tests",
    "KEYCLOAK_DB_PASSWORD": "invented-for-sign-in",
    "LANGFUSE_DB_PASSWORD": "invented-for-traces",
}
#: The role each one belongs to.
ROLES = {
    "POSTGRES_TEST_PASSWORD": "squadops_test",
    "KEYCLOAK_DB_PASSWORD": "keycloak",
    "LANGFUSE_DB_PASSWORD": "langfuse",
}

DOCKER = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path

box, arguments = Path(__file__).parent, sys.argv[1:]
with (box / "calls").open("a") as calls:
    calls.write(json.dumps(["docker", *arguments]) + "\\n")
if arguments[0] == "inspect":
    print("true")
if arguments[-2:] == ["bash", "-s"]:
    held = {{"PATH": f"{{box}}/container:{{os.environ['PATH']}}"}}
    held |= {{"POSTGRES_USER": "squadops", "POSTGRES_DB": "squadops"}}
    for flag, name in zip(arguments, arguments[1:]):
        if flag == "-e":
            name, given, value = name.partition("=")
            held[name] = value if given else os.environ[name]
    os.execvpe("bash", ["bash", "-s"], held)
"""
PSQL = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path

box = Path(__file__).parents[1]
with (box / "calls").open("a") as calls:
    calls.write(json.dumps(["psql", *sys.argv[1:]]) + "\\n")
given = {{"arguments": sys.argv[1:], "environment": dict(os.environ), "sql": sys.stdin.read()}}
(box / "psql.json").write_text(json.dumps(given))
"""


class Box:
    def __init__(self, root: Path, passwords: dict[str, str]) -> None:
        self.root = root
        for name in (SCRIPT, INIT):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, root / name)
        (root / ".env").write_text("".join(f"{k}={v}\n" for k, v in passwords.items()))
        (root / "bin/container").mkdir(parents=True)
        for name, text in {"docker": DOCKER, "container/psql": PSQL}.items():
            (root / "bin" / name).write_text(text)
            (root / "bin" / name).chmod(0o755)

    def run(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.root / SCRIPT)],
            env={"PATH": f"{self.root}/bin:/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
        )

    @property
    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in (self.root / "bin/calls").read_text().splitlines()]

    def passwords_set(self) -> dict[str, set[str | None]]:
        """Each role with what it is given as its password, the SQL read as psql reads it: line by line,
        the branch taken alone, and a variable holding nothing until its ``\\getenv``."""
        psql = json.loads((self.root / "bin/psql.json").read_text())
        flags = zip(psql["arguments"], psql["arguments"][1:], strict=False)
        held = dict(word.split("=", 1) for flag, word in flags if flag == "-v")
        given: dict[str, set[str | None]] = {}
        taken = [True]
        for line in psql["sql"].splitlines():
            words = line.partition("--")[0].split()
            role = re.search(r"(?:CREATE|ALTER) ROLE (\w+) .*PASSWORD %L', :'(\w+)'", line)
            if words[:1] == ["\\if"]:
                taken.append(held[words[1].lstrip(":")] == "1")
            elif words == ["\\else"]:
                taken[-1] = not taken[-1]
            elif words == ["\\endif"]:
                taken.pop()
            elif all(taken) and words[:1] == ["\\getenv"]:
                held[words[1]] = psql["environment"][words[2]]
            elif all(taken) and words and role:
                given.setdefault(role[1], set()).add(held.get(role[2]))
        return given


def test_each_role_gets_its_password_and_no_program_has_one_as_an_argument(tmp_path):
    box = Box(tmp_path, PASSWORDS)

    done = box.run()

    assert done.returncode == 0, done.stderr
    assert box.passwords_set() == {ROLES[name]: {value} for name, value in PASSWORDS.items()}
    assert {call[0] for call in box.calls} == {"docker", "psql"}
    on_a_command_line = [c for c in box.calls if any(p in w for p in PASSWORDS.values() for w in c)]
    assert on_a_command_line == []


@pytest.mark.parametrize("absent", ["KEYCLOAK_DB_PASSWORD", "LANGFUSE_DB_PASSWORD"])
def test_a_service_with_no_password_in_the_env_file_keeps_the_one_its_role_has(tmp_path, absent):
    """CI's database runs neither service. Bug caught: the role given an empty password, or the step
    stopping on a name that has no value."""
    box = Box(tmp_path, {name: value for name, value in PASSWORDS.items() if name != absent})

    done = box.run()

    assert done.returncode == 0, done.stderr
    others = {name: value for name, value in PASSWORDS.items() if name != absent}
    assert box.passwords_set() == {ROLES[name]: {value} for name, value in others.items()}


def test_without_the_tests_password_it_stops_and_says_what_writes_it(tmp_path):
    box = Box(tmp_path, {})

    done = box.run()

    assert done.returncode == 1
    assert (
        "POSTGRES_TEST_PASSWORD is not set: run scripts/dev/ops/deploy_credentials.py"
        in done.stderr
    )
