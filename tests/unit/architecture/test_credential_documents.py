"""The two credential runbooks are held to the registry, the services and the realm's lifetimes (#3546).

`docs/ops/credential_rotation.md` listed 12 of the deploy's credentials while the registry held 17:
the worker's client secret was in the registry and in neither document. And no page said how long
a token lasts, so the lifetimes lived in the realm exports and in nobody's runbook.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from squadops.api.middleware.auth import token_refusal
from squadops.auth.models import TokenExpiredError, TokenValidationError

_REPO = Path(__file__).resolve().parents[3]
_REGISTRY = _REPO / "infra" / "deploy_credentials.json"
_ROTATION = _REPO / "docs" / "ops" / "credential_rotation.md"
_LIFETIMES = _REPO / "docs" / "ops" / "credential_lifetimes.md"
#: The exports a deploy's realm is made from. The base export sets no lifetime of its own.
_EXPORTS = ("squadops-realm-local.json", "squadops-realm-lab.json", "squadops-realm-cloud.json")


def _registered() -> list[str]:
    return [c["env"] for c in json.loads(_REGISTRY.read_text(encoding="utf-8"))["credentials"]]


def table_rows_naming(text: str, name: str) -> list[str]:
    """The table rows of ``text`` whose first cell names ``name`` in backticks."""
    return [
        line
        for line in text.splitlines()
        if line.startswith("|") and f"`{name}`" in line.split("|")[1]
    ]


def test_a_row_is_found_by_its_first_cell_only():
    """The helper's own edge: a credential named in another row's prose isn't that row."""
    text = "| `A_KEY`, `B_KEY` | sets it |\n| `C_KEY` | recreated after `A_KEY` |\nprose `C_KEY`\n"

    assert table_rows_naming(text, "A_KEY") == ["| `A_KEY`, `B_KEY` | sets it |"]
    assert table_rows_naming(text, "C_KEY") == ["| `C_KEY` | recreated after `A_KEY` |"]
    assert table_rows_naming(text, "D_KEY") == []


@pytest.mark.parametrize("document", [_ROTATION, _LIFETIMES], ids=lambda p: p.name)
def test_every_registered_credential_has_one_row_in_each_document(document):
    """Bug caught: a credential added to the registry and to neither runbook, as the worker's
    client secret was, so its rotation and its holder were written nowhere."""
    text = document.read_text(encoding="utf-8")

    rows = {name: len(table_rows_naming(text, name)) for name in _registered()}

    assert len(rows) >= 17
    assert {name: count for name, count in rows.items() if count != 1} == {}


def _started(text: str) -> list[set[str]]:
    """The services each ``docker compose ... up -d`` of ``text`` names."""
    commands = re.findall(r"docker compose(?: --\S+ \S+)* up (-[^`#\n]*)", text)
    return [{word for word in c.split() if not word.startswith("-")} for c in commands]


def test_the_rotation_recreates_every_service_that_holds_a_credential():
    """Bug caught: a service that is given a credential and isn't in step 8. It goes on with the old
    one until something else restarts it."""
    credentials = json.loads(_REGISTRY.read_text(encoding="utf-8"))["credentials"]
    compose = yaml.safe_load((_REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    files = {c["secret_file"] for c in credentials if c.get("secret_file")}
    secrets = {n for n, s in compose["secrets"].items() if s["file"].removeprefix("./") in files}
    given = re.compile("|".join(rf"\$\{{{name}\b" for name in _registered()))
    holders = {
        name
        for name, service in compose["services"].items()
        if given.search(json.dumps(service)) or secrets & set(service.get("secrets", []))
    }
    step = _ROTATION.read_text(encoding="utf-8").partition("## 8. ")[2].partition("\n## ")[0]

    assert {"postgres", "redis", "squadops-keycloak", "runtime-api", "joi"} <= holders
    assert holders - set().union(*_started(step)) == set()


def _step_that_runs(command: str) -> int:
    """The number of the rotation page's one step whose commands hold ``command``."""
    steps = re.findall(r"^## (\d+)\. .*?\n(.*?)(?=^## )", _ROTATION.read_text("utf-8"), re.S | re.M)
    [step] = [
        int(n)
        for n, body in steps
        if command in "".join(re.findall(r"```bash\n(.*?)```", body, re.S))
    ]
    return step


def test_the_database_roles_change_after_keycloaks_steps_and_right_before_the_restart():
    """Bug caught: the roles' step put first, as the page had it until 2026-12-24. Postgres then
    refuses Keycloak's next connection while it still has every secret to save, and the clients that
    ask it for a token meanwhile are answered with errors."""
    roles = _step_that_runs("ALTER ROLE squadops")

    assert _step_that_runs("ensure_test_database.sh") == roles
    assert (
        _step_that_runs("--replace-admin-password") < _step_that_runs("squadops-realm.json") < roles
    )
    assert _step_that_runs("up -d --force-recreate redis") == roles + 1


def test_the_undo_goes_back_and_keeps_the_values_it_replaces(tmp_path):
    """The page's own commands, run in a checkout of their own. Bug caught: the undo put the old
    ``.env`` over the new one, as the page had it until 2026-12-24. Keycloak's administrator may have
    the new password by then, nothing else signs in to change it back, and its one copy is gone."""
    for name in (
        "scripts/dev/ops/deploy_credentials.py",
        "src/squadops/bootstrap/setup/credentials.py",
        "infra/deploy_credentials.json",
    ):
        (tmp_path / name).parent.mkdir(parents=True)
        shutil.copy(_REPO / name, tmp_path / name)
    (tmp_path / "docker").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "docker").chmod(0o755)
    (tmp_path / ".env").write_text("")
    page = _ROTATION.read_text(encoding="utf-8")
    [which] = re.findall(r"^OLD=\$\(ls .*$", page, re.M)
    [val] = re.findall(r"^val\(\) .*$", page, re.M)
    undo = re.search(r"^## Undo\n.*?```bash\n(.*?)```", page, re.S | re.M).group(1)
    script = f"""set -e
        tool() {{ python3 scripts/dev/ops/deploy_credentials.py "$@" > /dev/null; }}
        {val}
        both() {{ val KEYCLOAK_ADMIN_PASSWORD; cat secrets/keycloak_admin_password.txt; echo; }}
        tool ensure; both
        tool rotate --only KEYCLOAK_ADMIN_PASSWORD; tool ensure; both
        {which}
        {{
        {undo}
        }} > /dev/null
        both; val KEYCLOAK_ADMIN_PASSWORD "$OLD"; git check-ignore -q "$OLD" || echo "git sees $OLD"
        """
    shutil.copy(_REPO / ".gitignore", tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
    )

    assert ran.returncode == 0, ran.stderr
    printed = ran.stdout.splitlines()
    first, _, new, *_ = printed
    assert first != new
    assert printed == [first, first, new, new, first, first, new]


@pytest.mark.parametrize("page", sorted(_ROTATION.parent.rglob("*.md")), ids=lambda p: p.name)
def test_a_page_names_the_services_it_starts(page):
    """Bug caught: ``docker compose up -d`` with no name, which two pages gave. It starts every
    service, and a deploy that runs on TensorFold has Ollama among them, stopped. The box has the
    memory for one model server's model, not for two."""
    assert set() not in _started(page.read_text(encoding="utf-8"))


def test_the_lifetimes_page_states_the_exports_own_numbers():
    """Bug caught: a realm's token or session lifetime changed in an export while the page an
    operator reads still gives the old one."""
    text = _LIFETIMES.read_text(encoding="utf-8")
    stated = set()
    for name in _EXPORTS:
        export = json.loads((_REPO / "infra" / "auth" / name).read_text(encoding="utf-8"))
        stated |= {
            export["accessTokenLifespan"],
            export["ssoSessionIdleTimeout"],
            export["ssoSessionMaxLifespan"],
        }

    assert stated == {300, 600, 1800, 28800}
    assert [n for n in sorted(stated) if f"{n} seconds" not in text] == []
    # And no other figure in seconds is on the page but the clients' 30-second renewal margin.
    assert {int(n) for n in re.findall(r"(\d+) seconds", text)} - stated == {30}


@pytest.mark.parametrize(
    "raised",
    [TokenExpiredError("Token has expired"), TokenValidationError("bad signature")],
    ids=["expired", "invalid"],
)
def test_the_lifetimes_page_quotes_the_apis_own_answers(raised):
    """The page tells a client's author the exact code and message. They are read from the
    middleware here, so the page can't keep an answer the API stopped giving."""
    code, message, _headers = token_refusal(raised)
    text = _LIFETIMES.read_text(encoding="utf-8")

    assert f"`{code}`" in text
    assert f'"{message}"' in text


# ---------------------------------------------------- the page's program for an engine key (#3541)


def _engine_key_program() -> str:
    """The program the page gives for an operator's key, as a person pastes it."""
    section = _ROTATION.read_text(encoding="utf-8").partition("## Operator keys on TensorFold")[2]
    return re.search(r"python3 - LABEL <<'PY'\n(.*?\n)PY\n", section, re.S).group(1)


def _keys_the_engine_reads(text: str) -> list[tuple[str, str]]:
    """TensorFold 0.6.6's reading of the file: a ``#`` line is nothing, any other is a key."""
    lines = [line.strip() for line in text.splitlines()]
    return [
        (label.strip(), key.strip())
        for label, _, key in (li.partition(":") for li in lines if li and not li.startswith("#"))
    ]


def _run_on(tmp_path: Path, held: str, label: str, program: str):
    """The program run beside a key file holding ``held``: the file, its inode before, the run."""
    keys = tmp_path / "secrets" / "tensorfold_api_key.txt"
    keys.parent.mkdir()
    keys.write_text(held)
    keys.chmod(0o600)
    inode = keys.stat().st_ino
    ran = subprocess.run(
        [sys.executable, "-", label], input=program, cwd=tmp_path, text=True, capture_output=True
    )
    return keys, inode, ran


@pytest.mark.parametrize(
    "held",
    [
        "squadops: the-deploys\nother: kept\n",
        "# a note: with a colon\nsquadops: the-deploys\nguest: its-old-one\nother: kept\n",
        "squadops: the-deploys\nguest : its-old-one\nother: kept",
    ],
    ids=["a new label", "a label it has", "as `ensure` leaves the file, with no last newline"],
)
def test_the_pages_program_writes_a_key_into_the_file_the_engine_has(tmp_path, held):
    """Bug caught: the program wrote a new file and renamed it over the old one. The engine's
    container has the old one mounted, so a key added, or withdrawn, wasn't until a restart."""
    keys, inode, ran = _run_on(tmp_path, held, "guest", _engine_key_program())

    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
    assert keys.stat().st_ino == inode
    assert oct(keys.stat().st_mode & 0o777) == "0o600"
    read = _keys_the_engine_reads(keys.read_text())
    assert read[:2] == [("squadops", "the-deploys"), ("other", "kept")]
    [(label, written)] = read[2:]
    assert label == "guest"
    assert len(written) >= 43 and written not in held


def test_without_its_first_write_the_pages_program_withdraws_the_key(tmp_path):
    """The page's own instruction for removing one, followed to the letter."""
    program = _engine_key_program().splitlines(keepends=True)
    first = next(i for i, line in enumerate(program) if "keys.write" in line)
    del program[first]
    held = "squadops: the-deploys\nguest: withdrawn\nother: kept\n"

    keys, inode, ran = _run_on(tmp_path, held, "guest", "".join(program))

    assert ran.returncode == 0
    assert keys.stat().st_ino == inode
    assert _keys_the_engine_reads(keys.read_text()) == [
        ("squadops", "the-deploys"),
        ("other", "kept"),
    ]
    assert "withdrawn" not in keys.read_text()


@pytest.mark.parametrize("label", ["squadops", "", "two words", "a:b", "x" * 65, "guest\n"])
def test_the_pages_program_refuses_a_label_before_it_writes(tmp_path, label):
    """Bug caught: a label TensorFold can't read makes the whole file unreadable to it, and it
    then refuses every client, the deploy's own included. And ``squadops`` is the deploy's line."""
    held = "squadops: the-deploys\nother: kept\n"

    keys, _, ran = _run_on(tmp_path, held, label, _engine_key_program())

    assert ran.returncode != 0
    assert "not a label to write" in ran.stderr
    assert keys.read_text() == held
